"""A phone made of Python: it speaks the protocol over a real TLS connection.

It holds the same `Document` as the PC, and queues like the app: every message
of its own stays in `sent` and goes out again from where the PC says.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import secrets
import socket
import ssl
import threading
import time
import weakref

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

from inkline import protocol
from inkline.document import Document
from inkline.pairing import code_of, commitment
from inkline.protocol import (
    PROTOCOL_VERSION,
    SAMPLES_QUEUED,
    ActionStates,
    Clear,
    Colour,
    Erase,
    Hello,
    Message,
    PairConfirm,
    PairNonce,
    PairResult,
    PairReveal,
    PairStart,
    Ping,
    Pong,
    Redo,
    Sample,
    Samples,
    StrokeBegin,
    StrokeEnd,
    Undo,
    Welcome,
)

PATIENCE_S = 10.0
LOOK = (Colour(135, 150, 255), 0.00125, 0.005, 0.7, 3.0, 30.0, 10.0)


class Wire:
    """One connection. Its loop has a thread of its own, so that tests can simply wait.

    Not `websockets.sync`: that reads and writes in two threads at once, which TLS in
    Python 3.12 doesn't allow. About one connection in a hundred stood still for ever.
    """

    def __init__(self, address: str, **options) -> None:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE  # The app compares the fingerprint instead.
        self._loop = asyncio.SelectorEventLoop()
        self._thread = threading.Thread(target=self._loop.run_forever, daemon=True)
        self._thread.start()
        weakref.finalize(self, self._loop.call_soon_threadsafe, self._loop.stop)

        async def open_it():
            connection = await connect(
                address,
                ssl=context,
                compression=None,
                ping_interval=None,
                max_queue=None,
                **options,
            )
            wire = connection.transport.get_extra_info("socket")
            wire.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            return connection

        self._connection = self._do(open_it())
        tls = self._connection.transport.get_extra_info("ssl_object")
        self.certificate: bytes = tls.getpeercert(binary_form=True)

    def _do(self, work, timeout: float = PATIENCE_S):
        waiting = asyncio.run_coroutine_threadsafe(work, self._loop)
        try:
            return waiting.result(timeout)
        except TimeoutError:
            waiting.cancel()
            raise

    def send(self, data: bytes | str) -> None:
        self._do(self._connection.send(data))

    def recv(self, timeout: float) -> bytes | str:
        return self._do(self._connection.recv(), timeout)

    def close(self) -> None:
        self._do(self._connection.close())

    def drop(self) -> None:
        self._loop.call_soon_threadsafe(self._connection.transport.abort)
        self._do(self._connection.wait_closed())


class Phone:
    def __init__(self, port: int, name: str = "Test phone") -> None:
        self.port = port
        self.name = name
        self.phone_id = secrets.token_hex(16)
        self.token = secrets.token_hex(32)
        self.drawing_id = secrets.randbits(64) or 1
        self.document = Document(on_pc=False)
        self.sent: list[Message] = []
        self.seq = 0
        self.heard: list[Message] = []
        self.socket: Wire | None = None
        self.cert_fp = ""
        self.answers_ping = True
        self.clock_offset_ns = 0
        self.late_ns = 0
        """How long ago it is drawing, as seen from the PC."""

    # --- the connection

    def open(self, address: str = "127.0.0.1", **options) -> None:
        if self.socket is not None:
            self.cut()
        self.socket = Wire(f"wss://{address}:{self.port}/", **options)
        self.cert_fp = hashlib.sha256(self.socket.certificate).hexdigest()

    def say(self, message: Message) -> None:
        self.socket.send(protocol.encode(message))

    def next(self, timeout: float = PATIENCE_S) -> Message | None:
        """The next message, with PING answered on the way. None once the PC has closed."""
        until = time.monotonic() + timeout  # A PING comes every second and is no answer.
        while True:
            try:
                message = protocol.decode(self.socket.recv(max(until - time.monotonic(), 0)))
            except ConnectionClosed:
                return None
            if isinstance(message, Ping):
                if self.answers_ping:
                    now = time.perf_counter_ns() + self.clock_offset_ns
                    with contextlib.suppress(ConnectionClosed):  # What came before still counts.
                        self.say(Pong(message.ping_id, message.sent_ns, now, now))
                continue
            self.heard.append(message)
            if isinstance(message, Undo | Redo | Clear | ActionStates):
                self.document.apply(message, from_pc=True)
            return message

    def wait_for(self, kind: type[Message]) -> Message:
        until = time.monotonic() + PATIENCE_S  # With the HUD on, STATS never stop coming.
        while not isinstance(message := self.next(max(until - time.monotonic(), 0)), kind):
            assert message is not None, f"the PC closed the connection before {kind.__name__}"
        return message

    def hello(self) -> Welcome:
        """Connect as a paired phone, and send what the PC has missed."""
        self.open()
        self.say(Hello(PROTOCOL_VERSION, self.phone_id, self.token, self.drawing_id, self.name))
        welcome = self.wait_for(Welcome)
        for message in self.document.told_again():
            self.say(message)
        for message in self.sent:
            if not welcome.known or message.seq > welcome.last_seq:
                self.say(as_queued(message))
        return welcome

    def cut(self) -> None:
        """Out of range: no goodbye."""
        self.socket.drop()
        self.socket = None

    # --- drawing. Without a connection it only queues.

    def do(self, message: Message) -> None:
        message = protocol.decode(protocol.encode(message))  # Positions are f32 on the wire.
        self.document.apply(message)
        self.keep(message)

    def keep(self, message: Message | None) -> None:
        self.sent.append(message)
        if self.socket is not None:
            self.say(message)

    def next_seq(self) -> int:
        self.seq += 1
        return self.seq

    def begin(self, flags: int = 0) -> int:
        stroke_id = secrets.randbits(64) or 1
        self.do(StrokeBegin(self.next_seq(), stroke_id, flags, *LOOK))
        return stroke_id

    def now_ns(self) -> int:
        """`t_ns` on this phone, which lives `late_ns` in the past."""
        return time.perf_counter_ns() + self.clock_offset_ns - self.late_ns

    def samples(self, stroke_id: int, count: int = 4) -> None:
        now = self.now_ns()
        done = len(self.document.strokes[stroke_id].samples)
        points = tuple(
            Sample(now + i, 0.1 + 0.01 * (done + i), 0.5, 0.5, 0.0, 0.0) for i in range(count)
        )
        self.do(Samples(self.next_seq(), stroke_id, 0, points))

    def end(self, stroke_id: int) -> None:
        count = len(self.document.strokes[stroke_id].samples)
        self.do(StrokeEnd(self.next_seq(), stroke_id, count, self.now_ns()))

    def stroke(self, messages: int = 3, flags: int = 0) -> int:
        stroke_id = self.begin(flags)
        for _ in range(messages):
            self.samples(stroke_id)
        self.end(stroke_id)
        return stroke_id

    def erase(self, *stroke_ids: int) -> None:
        self.do(Erase(self.next_seq(), secrets.randbits(64) or 1, stroke_ids))

    def undo(self) -> None:
        self.keep(self.document.undo(self.next_seq))

    def redo(self) -> None:
        self.keep(self.document.redo(self.next_seq))

    def clear(self) -> None:
        for message in self.document.clear(secrets.randbits(64) or 1, self.next_seq):
            self.keep(message)

    # --- pairing

    def ask_to_pair(self) -> str:
        """Up to the moment the PC shows a code. Returns the phone's own code."""
        self.open()
        nonce_a = secrets.token_hex(16)
        commit = commitment(self.phone_id, nonce_a)
        self.say(PairStart(PROTOCOL_VERSION, self.phone_id, commit, self.name))
        answer = self.next()
        assert isinstance(answer, PairNonce), answer
        self.say(PairReveal(nonce_a))
        return code_of(self.phone_id, self.cert_fp, nonce_a, answer.nonce)

    def confirm(self) -> None:
        self.say(PairConfirm())

    def take_token(self) -> None:
        self.token = self.wait_for(PairResult).token
        self.socket.close()


def as_queued(message: Message) -> Message:
    if isinstance(message, Samples):
        return Samples(message.seq, message.stroke_id, SAMPLES_QUEUED, message.samples)
    return message
