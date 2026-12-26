"""What the phone and the PC know of each other: the drawing and the state.

All of it runs in the thread that owns the drawing. The tray app shows it in
windows, `headless.py` in none.
"""

from __future__ import annotations

import secrets
from collections.abc import Callable
from typing import NamedTuple, Protocol

from inkline.config import Config
from inkline.document import Document
from inkline.ghosts import PcTime
from inkline.kept_actions import KeptActions
from inkline.latency import Latency
from inkline.protocol import (
    PROTOCOL_VERSION,
    Ack,
    ActionStates,
    Clear,
    Erase,
    Ghost,
    Hello,
    Hover,
    HoverExit,
    Hud,
    Message,
    Mode,
    Redo,
    Samples,
    SavePng,
    SaveStep,
    SetMode,
    ShowOverlay,
    State,
    Stats,
    StrokeBegin,
    StrokeEnd,
    Target,
    ToolState,
    Undo,
    Welcome,
)
from inkline.server import Link

# How many messages with a seq the PC takes in before it answers with ACK (10.3).
ACK_AFTER = 32


class Screen(Protocol):
    """Where the drawing is shown."""

    document: Document
    latency: Latency

    @property
    def aspect(self) -> float:
        """Width divided by height of what the drawing is shown on."""

    def receive(self, message: Message, to_pc_time: PcTime | None) -> None:
        """Take in ink, hover or an action from the phone."""

    def changed(self, message: Message) -> None:
        """The document has taken in an action made here."""

    def emptied(self) -> None:
        """The document was emptied."""

    def show(self, session: Session) -> None:
        """Mode, overlay, ghost ink or HUD may have changed."""

    def show_stats(self, stats: Stats | None) -> None:
        """New figures for the HUD. None: there is no phone."""

    def save_png(self, done: Callable[[bool], None]) -> None:
        """Save a picture and call `done` with whether that worked."""


class Switches(NamedTuple):
    """What the tray menu and the phone switch."""

    mode: Mode
    overlay_shown: bool
    ghost: bool
    hud: bool


class Session:
    def __init__(self, settings: Config, screen: Screen, name: str) -> None:
        self._settings = settings
        self._screen = screen
        self._name = name
        self.link: Link | None = None
        self.mode = Mode.OVERLAY
        self.overlay_shown = True
        self.ghost = False
        self.hud = False
        self.tool: ToolState | None = None
        """The colour and size chosen on the phone."""
        self.drawing_id = 0
        self.last_seq = 0
        """Everything up to here has been taken in."""
        self._not_acked = 0
        self._seq = 0
        self._kept: KeptActions | None = None
        self.log: Callable[[str, Message], None] = lambda sender, message: None
        """Hears of every message after WELCOME, with "phone" or "pc"."""

    @property
    def document(self) -> Document:
        return self._screen.document

    @property
    def switches(self) -> Switches:
        return Switches(self.mode, self.overlay_shown, self.ghost, self.hud)

    def go_on_with(self, before: Switches) -> None:
        self.mode, self.overlay_shown, self.ghost, self.hud = before
        self._screen.show(self)

    def goes_on_from(self, kept: KeptActions) -> None:
        """Call it before a phone can connect. Then what was undone or cleared here while the
        phone was away stays so, also when Inkline begins again before the phone is back."""
        self._kept = kept
        self.drawing_id, messages = kept.read()
        for message in messages:
            self.document.apply(message, from_pc=True)

    # --- the server

    def phone_connected(self, link: Link, hello: Hello) -> None:
        self.link = link
        known = hello.drawing_id == self.drawing_id
        if not known:
            self.document.empty()
            self._screen.emptied()
            self.drawing_id = hello.drawing_id
            self.last_seq = self._seq = 0
        self._not_acked = 0
        self._screen.latency.clear()  # The other phone, or the other way here, had its own.
        self._send(Welcome(PROTOCOL_VERSION, known, self.last_seq, self._name))
        for message in self.document.told_again():
            self._send(message)
        self.target_changed()
        self._send_state()

    def phone_left(self, link: Link) -> None:
        if link is self.link:
            self.link = None
            self._screen.receive(HoverExit(0), None)
            if self.hud:
                self._screen.show_stats(None)

    def phone_said(self, link: Link, message: Message) -> None:
        if link is not self.link:
            return  # Sent before a newer connection took over.
        self.log("phone", message)
        match message:
            case StrokeBegin() | Samples() | StrokeEnd() | Erase() | Undo() | Redo() | Clear():
                self._take_in(message, link)
            case ActionStates() | Hover() | HoverExit():
                self._screen.receive(message, None)
            case ToolState():
                self.tool = message
            case Ghost():
                self.set_ghost(message.on)
            case SetMode():
                self.set_mode(message.mode)
            case ShowOverlay():
                self.show_overlay(message.shown)
            case Hud():
                self.show_hud(message.on)
            case SavePng(SaveStep.PLEASE):
                self._screen.save_png(self._picture_saved)
            case _:
                pass  # A newer phone may know more than this PC.

    def _take_in(self, message: Message, link: Link) -> None:
        if message.seq:
            if message.seq <= self.last_seq:
                return
            self.last_seq = message.seq
        self._screen.receive(message, link.clock.to_pc_if_set)
        self._not_acked += 1
        if not isinstance(message, StrokeBegin | Samples) or self._not_acked >= ACK_AFTER:
            self._not_acked = 0
            self._send(Ack(self.last_seq))

    def _picture_saved(self, worked: bool) -> None:
        self._send(SavePng(SaveStep.SAVED if worked else SaveStep.FAILED))

    # --- what the user does on the PC, and the phone's requests

    def undo(self) -> None:
        self._tell_action(self.document.undo(self._next_seq))

    def redo(self) -> None:
        self._tell_action(self.document.redo(self._next_seq))

    def clear(self) -> None:
        action_id = secrets.randbits(64) or 1
        for message in self.document.clear(action_id, self._next_seq):
            self._tell_action(message)

    def set_mode(self, mode: Mode) -> None:
        self.mode = Mode(mode)
        self._screen.show(self)
        self.target_changed()
        self._send_state()
        self.tell_stats()  # For the HUD of the other window.

    def show_overlay(self, shown: bool) -> None:
        self.overlay_shown = shown
        self._state_changed()

    def set_ghost(self, on: bool) -> None:
        self.ghost = on
        self._state_changed()

    def show_hud(self, on: bool) -> None:
        self.hud = on
        self._state_changed()
        self.tell_stats()

    def target_changed(self) -> None:
        """Another monitor, or the board has another shape."""
        self._send(Target(self._screen.aspect))

    def tell_stats(self) -> None:
        """Call it every `hud.every_s` seconds. The phone always shows them, the PC with its HUD."""
        stats = None
        if self.link is not None:
            request, paint = self._screen.latency.to_request(), self._screen.latency.to_paint()
            stats = Stats(
                request.count if request else 0,
                *((request.p50_ms, request.p95_ms) if request else (0.0, 0.0)),
                *((paint.p50_ms, paint.p95_ms) if paint else (0.0, 0.0)),
                self.link.clock.error_ns / 1e6,
            )
            self._send(stats)
        if self.hud:
            self._screen.show_stats(stats)

    # ---

    def _tell_action(self, message: Undo | Redo | Clear | None) -> None:
        if message is not None:
            self._screen.changed(message)
            self._send(message)
            if self._kept is not None:
                self._kept.write(self.drawing_id, self.document.told_again())

    def _state_changed(self) -> None:
        self._screen.show(self)
        self._send_state()

    def _send_state(self) -> None:
        ink, smoothing = self._settings.ink, self._settings.smoothing
        self._send(
            State(
                mode=self.mode,
                overlay_shown=self.overlay_shown,
                ghost=self.ghost,
                hud=self.hud,
                ghost_seconds=self._settings.ghost.seconds,
                max_width_small=ink.max_width_small,
                max_width_medium=ink.max_width_medium,
                max_width_large=ink.max_width_large,
                min_width_ratio=ink.min_width_ratio,
                pressure_curve=ink.pressure_curve,
                min_cutoff_hz=smoothing.min_cutoff_hz,
                beta=smoothing.beta,
                d_cutoff_hz=smoothing.d_cutoff_hz,
            )
        )

    def _next_seq(self) -> int:
        self._seq += 1
        return self._seq

    def _send(self, message: Message) -> None:
        if self.link is not None:
            self.log("pc", message)
            self.link.send(message)
