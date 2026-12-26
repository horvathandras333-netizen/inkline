"""The WebSocket server the phone connects to, in a thread of its own.

It knows who may connect and keeps the connection alive. What the messages mean
is the business of `session.py`, in the thread that owns the drawing.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import ssl
import threading
import time
from collections import Counter
from collections.abc import Callable, Coroutine, Sequence
from concurrent.futures import Future
from dataclasses import dataclass
from socket import IPPROTO_TCP, TCP_NODELAY
from typing import Protocol

from websockets.asyncio.server import Server as Listener
from websockets.asyncio.server import ServerConnection, serve
from websockets.exceptions import ConnectionClosed
from websockets.frames import CloseCode

from inkline import adapters, protocol
from inkline.adapters import LOOPBACK
from inkline.clock import Clock
from inkline.config import Config
from inkline.discovery import Discovery
from inkline.identity import Identity, Phones, short_name
from inkline.inbox import Inbox
from inkline.pairing import Attempt, Pairing, Refusal, Step
from inkline.protocol import (
    PROTOCOL_VERSION,
    Hello,
    Message,
    PairConfirm,
    PairResult,
    PairReveal,
    PairStart,
    Ping,
    Pong,
    ProtocolError,
    Reason,
    Refused,
)

log = logging.getLogger(__name__)
LARGEST_MESSAGE = 65_536
ASLEEP = 3
"""So many times `network_check_s` between two looks at the network mean that the PC slept."""


@dataclass(frozen=True, slots=True)
class PairingView:
    """What a window shows about pairing."""

    seconds_left: float
    """How long a phone can still start. 0 when pairing is closed."""
    out_of_codes: bool = False
    phone: str = ""
    code: str = ""
    matched: bool = False
    """The phone says that the code is right."""
    problem: str = ""
    """Why the phone that was allowed could not be saved."""


class Owner(Protocol):
    """Hears from the server, through the inbox and so in its own thread."""

    def phone_connected(self, link: Link, hello: Hello) -> None: ...
    def phone_said(self, link: Link, message: Message) -> None: ...
    def phone_left(self, link: Link) -> None: ...
    def pairing_changed(self, view: PairingView) -> None: ...
    def phone_paired(self, name: str) -> None: ...
    def phones_changed(self) -> None: ...
    def listening_on(self, addresses: Sequence[str]) -> None: ...
    def server_stopped(self) -> None: ...


class Link:
    """The connection of one paired phone. Any thread may use it."""

    def __init__(self, socket: ServerConnection, hello: Hello, clock: Clock) -> None:
        self.phone_id = hello.phone_id
        self.name = short_name(hello.name) or "Phone"
        self.clock = clock
        self._socket = socket
        self._loop = asyncio.get_running_loop()
        self._to_send: asyncio.Queue[bytes] = asyncio.Queue()
        self.welcomed = asyncio.Event()
        self.heard_at = time.monotonic()

    def send(self, message: Message) -> None:
        data = protocol.encode(message)
        with contextlib.suppress(RuntimeError):  # The server has stopped.
            self._loop.call_soon_threadsafe(self._to_send.put_nowait, data)

    async def write(self) -> None:
        with contextlib.suppress(ConnectionClosed):
            while True:
                await self._socket.send(await self._to_send.get())
                self.welcomed.set()  # WELCOME is always the first.


class Server:
    """`list_addresses` can be replaced, so that tests can pass in made-up ones."""

    def __init__(
        self,
        settings: Config,
        identity: Identity,
        phones: Phones,
        name: str,
        owner: Owner,
        inbox: Inbox,
        list_addresses: Callable[[], Sequence[str]] = lambda: adapters.allowed(
            adapters.connected()
        ),
        make_discovery: Callable[[str, str], Discovery] = Discovery,
    ) -> None:
        self._settings = settings.connection
        self._identity = identity
        self._phones = phones
        self._name = name
        self._owner = owner
        self._inbox = inbox
        self._list_addresses = list_addresses
        self._discovery = make_discovery(name, identity.fingerprint)
        self._pairing = Pairing(settings.pairing, identity.fingerprint)
        self._decision: asyncio.Future[bool] | None = None
        self._not_saved = ""
        self._listeners: dict[str, Listener] = {}
        self._link: tuple[Link, ServerConnection] | None = None
        self._strangers: Counter[str] = Counter()
        """Connections that haven't said who they are, by address."""
        self._tasks: set[asyncio.Task] = set()
        self._ready: Future[int] = Future()
        self._thread = threading.Thread(target=self._run, name="inkline-server", daemon=True)
        self.port = settings.connection.port

    # --- any thread

    def start(self) -> None:
        """Returns once phones on a cable can connect. OSError if the port is taken."""
        self._thread.start()
        self.port = self._ready.result()

    def stop(self) -> None:
        if self._thread.is_alive():
            self._loop.call_soon_threadsafe(self._stopping.set)
            self._thread.join()

    def open_pairing(self) -> None:
        self._soon(self._open_pairing)

    def close_pairing(self) -> None:
        """Nothing is paired any more, also not the phone that shows a code right now."""
        self._soon(self._close_pairing)

    def decide(self, allow: bool) -> None:
        """Allow or Deny was chosen."""
        self._soon(self._decide, allow)

    def forget(self, phone_id: str) -> None:
        self._soon(self._forget, phone_id)

    def _soon(self, call: Callable, *arguments: object) -> None:
        with contextlib.suppress(RuntimeError):  # The server has stopped.
            self._loop.call_soon_threadsafe(call, *arguments)

    # --- the server's own thread, from here on

    def _run(self) -> None:
        # Not Windows' usual loop: when a phone breaks off, that one can lose track of
        # the connection, and then the server never finishes stopping.
        try:
            asyncio.run(self._main(), loop_factory=asyncio.SelectorEventLoop)
        except BaseException as error:
            if self._ready.done():
                log.exception("the server has stopped")
                self._tell(self._owner.server_stopped)
            else:
                self._ready.set_exception(error)

    async def _main(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._stopping = asyncio.Event()
        self._tls = self._identity.tls()
        self.port = await self._listen(LOOPBACK, self._settings.port)
        self._ready.set_result(self.port)
        if self._settings.lan:
            self._start(self._follow_network())
        await self._stopping.wait()
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        await self._discovery.stop()
        for listener in self._listeners.values():
            listener.close()
        await asyncio.gather(*(each.wait_closed() for each in self._listeners.values()))

    def _start(self, work: Coroutine) -> asyncio.Task:
        task = asyncio.create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def _listen(self, address: str, port: int) -> int:
        listener = await serve(
            self._serve,
            address,
            port,
            ssl=self._tls,
            compression=None,
            max_size=LARGEST_MESSAGE,
            ping_interval=None,  # PING of our own protocol does it, and measures the clock.
            open_timeout=self._settings.first_message_s,
            close_timeout=self._settings.close_s,
            origins=[None],  # A web page always names its origin. The app doesn't.
            server_header=None,
            logger=log,
        )
        self._listeners[address] = listener
        return next(iter(listener.sockets)).getsockname()[1]

    async def _follow_network(self) -> None:
        """Listen on the addresses that are allowed now, and announce those. Whatever goes
        wrong is tried again the next time round."""
        announced: list[str] | None = None
        looked_at = time.monotonic()
        while True:
            before, looked_at = looked_at, time.monotonic()
            if looked_at - before > ASLEEP * self._settings.network_check_s:
                announced = None  # The PC was asleep. Phones may have forgotten it.
            open_now = await self._listen_where_allowed()
            if open_now != announced:
                announced = open_now
                self._tell(self._owner.listening_on, open_now)
                if self._settings.discovery:
                    try:
                        await self._discovery.announce(open_now, self.port)
                    except Exception as error:  # Without it the address can be typed in.
                        log.warning("can't announce this PC on the LAN: %r", error)
                        announced = None
            await asyncio.sleep(self._settings.network_check_s)

    async def _listen_where_allowed(self) -> list[str]:
        """Returns the addresses of the LAN where phones can connect now."""
        try:
            wanted = list(await asyncio.to_thread(self._list_addresses))
        except Exception as error:
            log.warning("the network adapters can't be read: %r", error)
            wanted = []
        for address in self._listeners.keys() - {LOOPBACK, *wanted}:
            self._listeners.pop(address).close()
        for address in wanted:
            if address not in self._listeners:
                try:
                    await self._listen(address, self.port)
                except Exception as error:
                    log.warning("can't listen on a LAN address: %s", type(error).__name__)
        return [address for address in wanted if address in self._listeners]

    def _tell(self, method: Callable, *arguments: object) -> None:
        self._inbox.put(method, *arguments)

    # --- one connection

    async def _serve(self, socket: ServerConnection) -> None:
        address = str((socket.remote_address or [""])[0])
        limits = self._settings
        if (
            self._strangers[address] >= limits.strangers
            or self._strangers.total() >= limits.strangers_in_all
        ):
            await socket.close(CloseCode.TRY_AGAIN_LATER)
            return
        self._strangers[address] += 1
        known = False
        # asyncio does this only for sockets that name their protocol, and these don't.
        wire = socket.transport.get_extra_info("socket")
        wire.setsockopt(IPPROTO_TCP, TCP_NODELAY, 1)
        try:
            async with asyncio.timeout(self._settings.first_message_s):
                first = _decode(await socket.recv())
            if not isinstance(first, Hello | PairStart):
                raise ProtocolError("the first message must be HELLO or PAIR_START")
            if first.version != PROTOCOL_VERSION:
                raise Refusal(Reason.VERSION)
            if isinstance(first, PairStart):
                await self._pair(socket, first)
                return
            if not self._phones.knows(first.phone_id, first.token):
                raise Refusal(Reason.NOT_PAIRED)
            self._known_now(address)
            known = True
            await self._talk(socket, first)
        except Refusal as refusal:
            await _refuse(socket, refusal.reason)
        except ProtocolError as error:
            log.warning("a phone sent something wrong: %s", error)
            await socket.close(CloseCode.PROTOCOL_ERROR)
        except (ConnectionClosed, TimeoutError):
            pass  # `serve` closes what is still open.
        finally:
            if not known:
                self._known_now(address)

    def _known_now(self, address: str) -> None:
        """Or gone."""
        self._strangers[address] -= 1
        if not self._strangers[address]:
            del self._strangers[address]

    async def _talk(self, socket: ServerConnection, hello: Hello) -> None:
        link = Link(socket, hello, Clock(self._settings.clock_window_s))
        if self._link is not None:
            # In a task of its own: the old connection may be dead and never answer.
            self._start(_refuse(self._link[1], Reason.REPLACED))
        self._link = link, socket
        self._tell(self._owner.phone_connected, link, hello)
        helpers = [self._start(link.write()), self._start(self._keep_alive(link, socket))]
        try:
            async for data in socket:
                link.heard_at = time.monotonic()
                message = _decode(data)
                if isinstance(message, Pong):
                    link.clock.answered(
                        message.sent_ns,
                        message.received_ns,
                        message.answered_ns,
                        time.perf_counter_ns(),
                    )
                elif self._link is not None and self._link[0] is link:
                    self._tell(self._owner.phone_said, link, message)
        finally:
            for helper in helpers:
                helper.cancel()
            if self._link is not None and self._link[0] is link:
                self._link = None
            self._tell(self._owner.phone_left, link)

    async def _keep_alive(self, link: Link, socket: ServerConnection) -> None:
        number = 0

        async def ping() -> None:
            nonlocal number
            number += 1
            await socket.send(protocol.encode(Ping(number, time.perf_counter_ns())))

        await link.welcomed.wait()
        with contextlib.suppress(ConnectionClosed):
            for _ in range(self._settings.pings_at_start):
                await ping()
            while True:
                await asyncio.sleep(self._settings.ping_every_s)
                if time.monotonic() - link.heard_at > self._settings.silence_s:
                    socket.transport.abort()
                    return
                await ping()

    # --- pairing

    def _open_pairing(self) -> None:
        self._not_saved = ""
        self._pairing.open()
        self._show_pairing()

    def _close_pairing(self) -> None:
        self._pairing.close()
        self._decide(False)
        self._show_pairing()

    def _decide(self, allow: bool) -> None:
        if self._decision is None or self._decision.done():
            return
        if allow and self._pairing.attempt.step is not Step.MATCHED:
            return  # The phone hasn't said yet that the codes are the same.
        self._decision.set_result(allow)

    def _show_pairing(self) -> None:
        attempt = self._pairing.attempt
        seconds, out_of_codes = self._pairing.seconds_left, self._pairing.out_of_codes
        view = PairingView(seconds, out_of_codes, problem=self._not_saved)
        if attempt is not None and attempt.code:
            matched = attempt.step is Step.MATCHED
            view = PairingView(seconds, out_of_codes, attempt.name, attempt.code, matched)
        self._tell(self._owner.pairing_changed, view)

    async def _pair(self, socket: ServerConnection, start: PairStart) -> None:
        attempt, nonce = self._pairing.start(start)
        self._not_saved = ""
        self._decision = asyncio.get_running_loop().create_future()
        try:
            await socket.send(protocol.encode(nonce))
            self._pairing.reveal(attempt, await self._next(socket, attempt, PairReveal))
            self._show_pairing()
            await self._next(socket, attempt, PairConfirm)
            self._pairing.confirm(attempt)
            self._show_pairing()
            token = await self._wait_for_allow(socket, attempt)
            try:
                self._phones.add(attempt.phone_id, attempt.name, token)
            except OSError as error:
                log.error("the phone can't be saved: %s", error)
                self._not_saved = error.strerror or str(error)
                raise Refusal(Reason.PAIRING_FAILED) from error
            await socket.send(protocol.encode(PairResult(token, self._name)))
            self._tell(self._owner.phone_paired, attempt.name)
            async with asyncio.timeout(self._settings.first_message_s):
                await socket.wait_closed()  # The phone goes, and comes back with HELLO.
        finally:
            self._pairing.over(attempt)
            self._decision = None
            self._show_pairing()

    async def _next(
        self, socket: ServerConnection, attempt: Attempt, kind: type[Message]
    ) -> Message:
        """The next message. Pairing is over if it is another one, or comes too late."""
        decided = self._decision
        reading = asyncio.ensure_future(socket.recv())
        try:
            await asyncio.wait(
                {reading, decided},
                timeout=self._pairing.seconds_to_answer(attempt),
                return_when=asyncio.FIRST_COMPLETED,
            )
            if decided.done() and not decided.result():
                raise Refusal(Reason.PAIRING_DENIED)
            if not reading.done():
                raise Refusal(self._pairing.late())
            message = _decode(reading.result())
        finally:
            reading.cancel()
        if not isinstance(message, kind):
            raise Refusal(Reason.PAIRING_FAILED)
        return message

    async def _wait_for_allow(self, socket: ServerConnection, attempt: Attempt) -> str:
        """Until the user has chosen. The phone has nothing to say in the meantime."""
        allowed = self._decision
        reading = asyncio.ensure_future(socket.recv())
        try:
            await asyncio.wait(
                {reading, allowed},
                timeout=self._pairing.seconds_to_answer(attempt),
                return_when=asyncio.FIRST_COMPLETED,
            )
            if reading.done():
                reading.result()  # Raises if the phone has gone.
                raise Refusal(Reason.PAIRING_FAILED)
            if not allowed.done():
                raise Refusal(self._pairing.late())
            if not allowed.result():
                raise Refusal(Reason.PAIRING_DENIED)
            return self._pairing.allow(attempt)
        finally:
            reading.cancel()

    def _forget(self, phone_id: str) -> None:
        try:
            self._phones.remove(phone_id)
        except OSError as error:
            log.error("the phone can't be removed: %s", error)
            return
        self._tell(self._owner.phones_changed)
        if self._link is not None and self._link[0].phone_id == phone_id:
            self._start(_refuse(self._link[1], Reason.NOT_PAIRED))


def _decode(data: bytes | str) -> Message:
    if isinstance(data, str):
        raise ProtocolError("a text frame")
    return protocol.decode(data)


async def _refuse(socket: ServerConnection, reason: Reason) -> None:
    with contextlib.suppress(ConnectionClosed, ssl.SSLError, OSError):
        await socket.send(protocol.encode(Refused(reason)))
        await socket.close(CloseCode.POLICY_VIOLATION, reason.name)
