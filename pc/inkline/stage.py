"""The drawing and the windows that show it: the `Screen` of `session.py`.

Everything that arrives, from the phone or from a recording, goes through
`receive`, in the Qt thread. The overlay and the board show the same drawing.
Only the one in use hears of each message, so that a sample costs no more than
with one window. The other catches up when it is its turn.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QImage, QPainter

from inkline import picture
from inkline.board import Board
from inkline.config import Config
from inkline.document import Document
from inkline.ghosts import Ghosts, PcTime
from inkline.latency import Latency
from inkline.overlay import Overlay
from inkline.protocol import (
    SAMPLES_QUEUED,
    Hover,
    HoverExit,
    Message,
    Mode,
    Samples,
    Stats,
    StrokeBegin,
)
from inkline.renderer import blank_image
from inkline.view import InkView

if TYPE_CHECKING:
    from inkline.session import Session


class Stage(QObject):
    received = Signal()
    """After every message, for what has to wait until the pen rests."""
    state_changed = Signal()
    """The mode, the overlay, ghost ink or the HUD."""
    picture_failed = Signal(str)
    """The phone asked for a picture. What to tell the user on the PC."""

    def __init__(self, settings: Config, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.document = Document()
        self.latency = Latency(settings.latency.samples)
        self.overlay = Overlay(self.document, settings.hover, self.latency, settings.hud)
        self.board = Board(
            self.document, settings.hover, self.latency, settings.hud, settings.board
        )
        self.mode = Mode.OVERLAY
        self._folder = settings.png.folder
        self._ghosts = Ghosts(self.document, settings.ghost.seconds)
        self._fading = QTimer(self)
        self._fading.setTimerType(Qt.TimerType.PreciseTimer)
        self._fading.setInterval(round(1000 / settings.ghost.steps_per_s))
        self._fading.timeout.connect(self._fade)

    @property
    def view(self) -> InkView:
        """The window that shows the drawing in this mode."""
        return self.board if self.mode is Mode.BOARD else self.overlay

    @property
    def aspect(self) -> float:
        width, height = self.view.target_size()
        return width / height

    def receive(self, message: Message, to_pc_time: PcTime | None = None) -> None:
        """Take in one message and ask for the repaint it needs.

        `to_pc_time` turns the time of a sample into that of `perf_counter_ns`.
        Without it the message is left out of the latency figures.
        """
        view = self.view
        if isinstance(message, Hover):
            if view.ring is None:
                view.pen_arrived()
            view.show_ring(message)
        elif isinstance(message, HoverExit):
            view.hide_ring()
        elif self.document.apply(message):
            if isinstance(message, StrokeBegin):
                view.pen_arrived()
            if self._ghosts.take_in(message, to_pc_time):
                view.look_again()
            else:
                view.drawing_changed(message)
            if (
                to_pc_time is not None
                and isinstance(message, Samples)
                and not message.flags & SAMPLES_QUEUED
                and view.isVisible()
                and not view.isMinimized()
            ):
                self.latency.repaint_requested([to_pc_time(s.t_ns) for s in message.samples])
            if not self._fading.isActive() and self._ghosts.fading:
                self._fading.start()
        self.received.emit()

    def changed(self, message: Message) -> None:
        self.view.drawing_changed(message)

    def emptied(self) -> None:
        self._ghosts.forget()
        self.view.look_again()

    def show(self, session: Session) -> None:
        if session.mode is not self.mode:
            self.view.hide_ring()
            self.view.show_hud(False)
            self.mode = session.mode
            self.view.catch_up()
        if not session.hud:
            self.view.show_hud(False)
        self.state_changed.emit()

    def show_stats(self, stats: Stats | None) -> None:
        self.view.show_hud(True, stats)

    def picture(self) -> QImage:
        """The drawing as it looks now, without the pen's ring and the HUD."""
        canvas = self.view.canvas
        image = blank_image(canvas.width_px, canvas.height_px, self.view.background)
        painter = QPainter(image)
        canvas.paint(painter, canvas.area)
        painter.end()
        return image

    def save_picture(self) -> str:
        """Returns what to tell the user. Raises OSError if there is no picture."""
        image = self.picture()
        path = picture.save(image, self._folder)
        if picture.copy(image):
            return f"{path.name} is on the clipboard and in {path.parent}."
        return f"{path.name} is in {path.parent}. It couldn't be put on the clipboard."

    def save_png(self, done: Callable[[bool], None]) -> None:
        try:
            self.save_picture()
        except OSError as error:
            self.picture_failed.emit(picture.problem(error))
            done(False)
        else:
            done(True)

    def _fade(self) -> None:
        if self._ghosts.step():
            self.view.look_again()
        self.view.fade()
        if not self._ghosts.fading:
            self._fading.stop()
