"""Overlay mode: a see-through window over one monitor that nothing can touch.

It never takes the focus, and clicks and keys go to what is below.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QEvent, QPoint, QRect, Qt, QTimer
from PySide6.QtGui import QGuiApplication

from inkline import config, winapi
from inkline.document import Document
from inkline.latency import Latency
from inkline.monitors import Monitor
from inkline.view import InkView

STYLES = (
    winapi.WS_EX_LAYERED
    | winapi.WS_EX_TRANSPARENT
    | winapi.WS_EX_TOOLWINDOW
    | winapi.WS_EX_NOACTIVATE
)
TITLE = "Inkline overlay"


class Overlay(InkView):
    def __init__(
        self, document: Document, hover: config.Hover, latency: Latency, hud: config.Hud
    ) -> None:
        self._place: winapi.PixelRect | None = None
        super().__init__(
            document,
            hover,
            latency,
            hud,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setWindowTitle(TITLE)

    def cover(self, monitor: Monitor) -> None:
        """Lie over the whole of this monitor. Call it again when monitors have changed."""
        self._place = monitor.rect
        corner = QPoint(monitor.rect.x, monitor.rect.y)
        for screen in QGuiApplication.screens():
            # Qt keeps the real position of a screen and scales only its size.
            if screen.geometry().topLeft() == corner:
                self.setScreen(screen)
                self.setGeometry(cover_in_window_units(monitor.rect, screen.devicePixelRatio()))
        self._hold()
        self.fit()

    def target_size(self) -> tuple[int, int]:
        if self._place is None:
            return super().target_size()
        return self._place.width, self._place.height

    def pen_arrived(self) -> None:
        # Another window that is always on top may have come up since.
        winapi.bring_to_top(int(self.winId()))

    def setVisible(self, visible: bool) -> None:
        if visible:
            winapi.is_not_a_full_screen_app(int(self.winId()))
        super().setVisible(visible)
        if visible:
            self._hold()

    def event(self, event: QEvent) -> bool:
        handled = super().event(event)
        if event.type() in (QEvent.Type.DevicePixelRatioChange, QEvent.Type.WinIdChange):
            # Qt still has to resize the window for the new scaling, or to finish the
            # new window, once this event is over.
            QTimer.singleShot(0, self, self._hold)
        return handled

    def _hold(self) -> None:
        """Make sure of the styles and of the place."""
        window = int(self.winId())
        winapi.is_not_a_full_screen_app(window)
        winapi.add_ex_style(window, STYLES)
        if self._place is not None and not winapi.window_rect(window).covers(self._place):
            winapi.place(window, self._place)


def cover_in_window_units(rect: winapi.PixelRect, scale: float) -> QRect:
    """The place of a monitor in Qt's units, rounded up.

    2560 pixels at 150 % are 1706.7 units. The window gets 1707, so it reaches one
    pixel beyond the monitor. That pixel is never drawn on.
    """
    return QRect(rect.x, rect.y, math.ceil(rect.width / scale), math.ceil(rect.height / scale))
