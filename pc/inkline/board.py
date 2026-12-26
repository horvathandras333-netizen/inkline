"""Board mode: the drawing in a normal window with a plain background.

It can be moved, resized and minimised, and OBS captures it like any other
window. The phone takes on its shape.
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QCloseEvent, QColor, QGuiApplication, QPainter, QPaintEvent

from inkline import config
from inkline.document import Document
from inkline.latency import Latency
from inkline.monitors import Monitor
from inkline.protocol import Colour
from inkline.view import InkView

TITLE = "Inkline Board"


def contrast(one: Colour, other: Colour) -> float:
    """From 1 for the same colour to 21 for black and white, as WCAG 2 defines it."""

    def luminance(colour: Colour) -> float:
        parts = (part / 255 for part in colour[:3])
        linear = [p / 12.92 if p <= 0.04045 else ((p + 0.055) / 1.055) ** 2.4 for p in parts]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

    dark, light = sorted((luminance(one), luminance(other)))
    return (light + 0.05) / (dark + 0.05)


class Board(InkView):
    reshaped = Signal()
    """The window has had another size for a moment, and the drawing fits it now."""
    closed_by_user = Signal()

    def __init__(
        self,
        document: Document,
        hover: config.Hover,
        latency: Latency,
        hud: config.Hud,
        settings: config.Board,
    ) -> None:
        self._settling: QTimer | None = None
        super().__init__(document, hover, latency, hud)
        self.background = QColor(settings.colour)
        self._instead = Colour(*QColor(settings.instead).getRgb())
        self._least_contrast = settings.least_contrast
        self.canvas.colour_of = self._legible
        self.setWindowTitle(TITLE)
        # The phone or a hotkey may open it while the user works in another program.
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setMinimumSize(settings.min_width, settings.min_height)
        self.resize(settings.width, settings.height)
        self.fit()
        self._settling = QTimer(self)
        self._settling.setSingleShot(True)
        self._settling.setInterval(settings.settle_ms)
        self._settling.timeout.connect(self._settled)

    def move_to(self, monitor: Monitor) -> None:
        """To the middle of this monitor."""
        corner = QPoint(monitor.rect.x, monitor.rect.y)
        for screen in QGuiApplication.screens():
            # Qt keeps the real position of a screen and scales only its size.
            if screen.geometry().topLeft() == corner:
                place = QRect(QPoint(), self.frameGeometry().size())
                place.moveCenter(screen.availableGeometry().center())
                self.move(place.topLeft())

    def setVisible(self, visible: bool) -> None:
        if visible and not self.isVisible():
            self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        super().setVisible(visible)

    def _legible(self, colour: Colour) -> Colour:
        """The phone shows such ink in another colour too (`SHOWN_AS` in `Config.kt`)."""
        board = Colour(*self.background.getRgb())
        if contrast(colour, board) >= self._least_contrast:
            return colour
        return self._instead._replace(alpha=colour.alpha)

    # --- while the size changes

    @property
    def stretched(self) -> bool:
        """The drawing was worked out for another size than the window has now."""
        return self.target_size() != (self.canvas.width_px, self.canvas.height_px)

    def fit(self) -> None:
        # Smoothing a large drawing again takes longer than a frame, and dragging
        # an edge changes the size many times a second.
        if self._settling is None:
            super().fit()
        elif self.stretched:
            self._settling.start()
            self.update()

    def _settled(self) -> None:
        super().fit()
        self.reshaped.emit()

    def _show_again(self, rect: QRect) -> None:
        if self.stretched:
            self.update()
        else:
            super()._show_again(rect)

    # --- Qt

    def paintEvent(self, event: QPaintEvent) -> None:
        if not self.stretched:
            super().paintEvent(event)
            return
        painter = QPainter(self)
        painter.fillRect(self.rect(), self.background)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.scale(self.width() / self.canvas.width_px, self.height() / self.canvas.height_px)
        self.canvas.paint(painter, self.canvas.area)
        painter.end()

    def closeEvent(self, event: QCloseEvent) -> None:
        super().closeEvent(event)
        if event.spontaneous():
            self.closed_by_user.emit()
