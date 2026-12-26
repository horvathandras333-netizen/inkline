"""A window that shows the drawing and the pen's hover ring.

The overlay and the board are built on it. It works in the real
pixels of its target, whatever scaling the monitor has: Qt's own units only
appear at the edge, in `update` and `paintEvent`.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QEvent, QPointF, QRect, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPaintEvent, QPen, QResizeEvent
from PySide6.QtWidgets import QWidget

from inkline import config
from inkline.canvas import EDGE_PX, Canvas
from inkline.document import Document
from inkline.hud import Hud
from inkline.latency import Latency
from inkline.protocol import HOVER_ERASING, Hover, Message, Stats


class InkView(QWidget):
    background = QColor(Qt.GlobalColor.transparent)

    def __init__(
        self,
        document: Document,
        hover: config.Hover,
        latency: Latency,
        hud: config.Hud,
        flags: Qt.WindowType = Qt.WindowType.Window,
    ) -> None:
        super().__init__(None, flags)
        self.canvas = Canvas(document, *self.target_size())
        self._latency = latency
        self._hover = hover
        self._hud = Hud(hud)
        self._ring: Hover | None = None
        self._ring_timer = QTimer(self)
        self._ring_timer.setSingleShot(True)
        self._ring_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._ring_timer.setInterval(round(hover.hide_after_s * 1000))
        self._ring_timer.timeout.connect(self.hide_ring)

    # --- what the messages ask for

    def drawing_changed(self, message: Message) -> None:
        """Call it for each message that changed the document, in order."""
        self._show_again(self.canvas.changed(message))

    def look_again(self) -> None:
        """The document was emptied, or a stroke in it went out of sight or came back."""
        self._show_again(self.canvas.refresh())

    def fade(self) -> None:
        """Ghost ink has got paler."""
        for rect in self.canvas.fade():
            self._show_again(rect)

    def catch_up(self) -> None:
        """The drawing has gone on while another view showed it."""
        self.canvas.catch_up()
        self.update()

    def show_hud(self, shown: bool, stats: Stats | None = None) -> None:
        """The latency HUD. Without figures it says that there is no phone."""
        scale = self.devicePixelRatioF()
        before = self._hud.area(scale)
        self._hud.shown, self._hud.stats = shown, stats
        self._show_again(before.united(self._hud.area(scale)))

    @property
    def ring(self) -> Hover | None:
        return self._ring

    def show_ring(self, hover: Hover) -> None:
        before = self._ring_area()
        self._ring = hover
        self._ring_timer.start()
        self._show_again(before.united(self._ring_area()))

    def hide_ring(self) -> None:
        before = self._ring_area()
        self._ring = None
        self._ring_timer.stop()
        self._show_again(before)

    def pen_arrived(self) -> None:
        """The pen came into range or touched down."""

    # --- pixels

    def target_size(self) -> tuple[int, int]:
        """What x = 1 and y = 1 mean here, in real pixels."""
        scale = self.devicePixelRatioF()
        return max(1, round(self.width() * scale)), max(1, round(self.height() * scale))

    def fit(self) -> None:
        """Draw for the size the window has now."""
        self.canvas.resize(*self.target_size())
        self.update()

    def _show_again(self, rect: QRect) -> None:
        if not rect.isEmpty():
            self.update(to_window_units(rect, self.devicePixelRatioF()))

    def _ring_look(self, ring: Hover) -> tuple[QPointF, float, QColor]:
        """Centre, radius and colour, in real pixels."""
        erasing = ring.flags & HOVER_ERASING
        size = self._hover.erasing_size if erasing else self._hover.ring_size
        colour = self._hover.erasing_colour if erasing else self._hover.colour
        centre = QPointF(ring.x * self.canvas.width_px, ring.y * self.canvas.height_px)
        return centre, size / 2.0 * self.devicePixelRatioF(), QColor(colour)

    def _ring_area(self) -> QRect:
        if self._ring is None:
            return QRect()
        centre, radius, _ = self._ring_look(self._ring)
        line = self._hover.line_width / 2.0 + self._hover.edge_width
        reach = math.ceil(radius + line * self.devicePixelRatioF()) + EDGE_PX
        side = 2 * reach + 1
        area = QRect(math.floor(centre.x()) - reach, math.floor(centre.y()) - reach, side, side)
        return area.intersected(self.canvas.area)

    def _draw_ring(self, painter: QPainter, ring: Hover) -> None:
        centre, radius, colour = self._ring_look(ring)
        scale = self.devicePixelRatioF()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        edge = self._hover.line_width + 2.0 * self._hover.edge_width
        for look, width in (
            (QColor(self._hover.edge_colour), edge),
            (colour, self._hover.line_width),
        ):
            painter.setPen(QPen(look, width * scale))
            painter.drawEllipse(centre, radius, radius)

    # --- Qt

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self.fit()

    def event(self, event: QEvent) -> bool:
        handled = super().event(event)
        if event.type() == QEvent.Type.UpdateRequest:
            # Qt paints and hands the pixels to Windows inside this event.
            self._latency.repaint_done()
        elif event.type() == QEvent.Type.DevicePixelRatioChange:
            self.fit()
        return handled

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        scale = self.devicePixelRatioF()
        painter.scale(1.0 / scale, 1.0 / scale)
        ring_area = self._ring_area()
        for part in event.region():
            rect = to_pixels(part, scale)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            painter.fillRect(rect, self.background)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
            self.canvas.paint(painter, rect)
        if self._ring is not None and event.region().intersects(to_window_units(ring_area, scale)):
            self._draw_ring(painter, self._ring)
        hud_area = self._hud.area(scale)
        if event.region().intersects(to_window_units(hud_area, scale)):
            self._hud.draw(painter, scale)
        painter.end()


def to_window_units(rect: QRect, scale: float) -> QRect:
    """The smallest rectangle in Qt's units that covers these real pixels."""
    left, top = math.floor(rect.left() / scale), math.floor(rect.top() / scale)
    right = math.ceil((rect.left() + rect.width()) / scale)
    bottom = math.ceil((rect.top() + rect.height()) / scale)
    return QRect(left, top, right - left, bottom - top)


def to_pixels(rect: QRect, scale: float) -> QRect:
    """The smallest rectangle of real pixels that covers these Qt units."""
    return to_window_units(rect, 1.0 / scale)
