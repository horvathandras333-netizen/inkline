"""Inkline without a window, for tests: `python -m inkline --headless`.

It answers the phone like the real app, and keeps the drawing and the state. It
listens on this PC only, so a phone reaches it through `adb reverse`. With `--lan`
it also listens where the real app would, which needs the firewall's rule. Commands
come from standard input, one in each line, and `help` lists them. What
they change is a change "made on the PC". `pair` opens pairing. The code comes
as an event then, and `allow` or `deny` stands for the buttons of the window.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import queue
import sys
import threading
import time
from collections.abc import Callable, Sequence

from PySide6.QtCore import QLockFile

from inkline import config, protocol
from inkline.document import Document
from inkline.ghosts import Ghosts, PcTime
from inkline.identity import Identity, Phones, pc_name
from inkline.inbox import Inbox
from inkline.kept_actions import KeptActions
from inkline.latency import Latency
from inkline.message_log import MessageLog
from inkline.protocol import SAMPLES_QUEUED, Hello, Message, Mode, Samples, Stats
from inkline.server import Link, PairingView, Server
from inkline.session import Session

ASPECT = 16 / 9


class NoScreen:
    """Takes the place of the windows. `aspect` can be changed by a command."""

    def __init__(self, settings: config.Config) -> None:
        self._document = Document()
        self._ghosts = Ghosts(self._document, settings.ghost.seconds)
        self.latency = Latency(settings.latency.samples)
        self.aspect = ASPECT
        self.png_works = True

    @property
    def document(self) -> Document:
        self._ghosts.step()  # There is no picture that has to follow it all the time.
        return self._document

    def receive(self, message: Message, to_pc_time: PcTime | None) -> None:
        if not self._document.apply(message):
            return
        self._ghosts.take_in(message, to_pc_time)
        if (
            to_pc_time is not None
            and isinstance(message, Samples)
            and not message.flags & SAMPLES_QUEUED
        ):
            # Here nothing is painted, so both figures are the time until now.
            self.latency.repaint_requested([to_pc_time(s.t_ns) for s in message.samples])
            self.latency.repaint_done()

    def changed(self, message: Message) -> None:
        pass

    def emptied(self) -> None:
        self._ghosts.forget()

    def show(self, session: Session) -> None:
        say("state", mode=session.mode.name, overlay=session.overlay_shown, ghost=session.ghost,
            hud=session.hud)  # fmt: skip

    def show_stats(self, stats: Stats | None) -> None:
        pass

    def save_png(self, done: Callable[[bool], None]) -> None:
        done(self.png_works)


class Headless:
    """The owner of the drawing when there is no window."""

    def __init__(self, settings: config.Config, folder) -> None:
        self._calls: queue.SimpleQueue[Callable[[], None]] = queue.SimpleQueue()
        inbox = Inbox(lambda: self._calls.put(inbox.run))
        name = pc_name(settings.connection.name)
        self.screen = NoScreen(settings)
        self.session = Session(settings, self.screen, name)
        self.session.goes_on_from(KeptActions(folder))
        self.phones = Phones(folder)
        self.server = Server(settings, Identity(folder), self.phones, name, self, inbox)
        self._every_s = settings.hud.every_s
        self._running = True

    def run(self, commands: Sequence[str] | None = None) -> None:
        """Until `quit` or the end of standard input."""
        self.server.start()
        say("listening", port=self.server.port, phones=len(self.phones.all()))
        threading.Thread(target=self._read, args=(commands or sys.stdin,), daemon=True).start()
        next_figures = time.monotonic() + self._every_s
        while self._running:
            try:
                self._calls.get(timeout=max(next_figures - time.monotonic(), 0.0))()
            except queue.Empty:
                self.session.tell_stats()
                next_figures += self._every_s
        self.server.stop()

    def _read(self, lines) -> None:
        for line in lines:
            if words := line.split():
                self._calls.put(lambda words=words: self._do(words))
        self._calls.put(lambda: self._do(["quit"]))

    def _do(self, words: list[str]) -> None:
        name, *rest = words
        session = self.session
        on = rest[:1] == ["on"]
        commands = {
            "undo": session.undo,
            "redo": session.redo,
            "clear": session.clear,
            "overlay": lambda: session.show_overlay(on),
            "board": lambda: session.set_mode(Mode.BOARD if on else Mode.OVERLAY),
            "ghost": lambda: session.set_ghost(on),
            "hud": lambda: session.show_hud(on),
            "png": lambda: setattr(self.screen, "png_works", on),
            "aspect": lambda: self._aspect(float(rest[0])),
            "drawing": lambda: say("drawing", **describe(session)),
            "stats": self._stats,
            "pair": self.server.open_pairing,
            "allow": lambda: self.server.decide(True),
            "deny": lambda: self.server.decide(False),
            "quit": self._quit,
        }
        if name in commands:
            try:
                commands[name]()
            except (IndexError, ValueError) as error:
                say("error", command=" ".join(words), problem=str(error))
        else:
            say("help", commands=sorted(commands), switches="on or off after the name")

    def _aspect(self, aspect: float) -> None:
        self.screen.aspect = aspect
        self.session.target_changed()

    def _stats(self) -> None:
        figures = self.screen.latency.to_request()
        link = self.session.link
        say(
            "stats",
            **(figures._asdict() if figures else {"count": 0}),
            clock_error_ms=link.clock.error_ns / 1e6 if link else None,
        )

    def _quit(self) -> None:
        self._running = False

    # --- what the server reports

    def phone_connected(self, link: Link, hello: Hello) -> None:
        self.session.phone_connected(link, hello)
        say("connected", phone=link.name)

    def phone_said(self, link: Link, message: Message) -> None:
        self.session.phone_said(link, message)

    def phone_left(self, link: Link) -> None:
        self.session.phone_left(link)
        say("left", phone=link.name)

    def pairing_changed(self, view: PairingView) -> None:
        say("pairing", open=view.seconds_left > 0, code=view.code, matched=view.matched)

    def phone_paired(self, name: str) -> None:
        say("paired", phone=name)

    def phones_changed(self) -> None:
        pass

    def server_stopped(self) -> None:
        say("stopped")

    def listening_on(self, addresses: Sequence[str]) -> None:
        say("lan", addresses=len(addresses))


def describe(session: Session) -> dict:
    """The drawing in a few words. Two equal drawings have the same `sha256`."""
    strokes = [
        [hex(s.begin.stroke_id), len(s.samples), s.complete] for s in session.document.visible()
    ]
    digest = hashlib.sha256()
    for stroke in session.document.visible():
        digest.update(protocol.encode(stroke.begin))
        for sample in stroke.samples:
            digest.update(repr(tuple(sample)).encode())
    return {
        "drawing_id": hex(session.drawing_id),
        "last_seq": session.last_seq,
        "strokes": strokes,
        "sha256": digest.hexdigest(),
    }


def say(event: str, **facts: object) -> None:
    print(json.dumps({"event": event, **facts}), flush=True)


def main(chosen: argparse.Namespace) -> int:
    from inkline.app import LOCK_NAME, with_options

    folder = config.data_dir()
    folder.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(folder / LOCK_NAME))
    lock.setStaleLockTime(0)
    if not lock.tryLock(0):
        print("Another copy of Inkline uses this data folder.", file=sys.stderr)
        return 1
    settings, warnings = config.load()
    for warning in warnings:
        print(warning, file=sys.stderr)
    headless = Headless(with_options(settings, chosen), folder)
    if chosen.log_messages:
        headless.session.log = MessageLog(chosen.log_messages)
    try:
        headless.run()
    except OSError as error:
        print(f"The server can't start: {error}", file=sys.stderr)
        return 1
    finally:
        lock.unlock()
    return 0
