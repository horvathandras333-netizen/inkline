"""The tray icon and its menu. It only shows state and reports clicks."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, Signal, SignalInstance
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QColor,
    QIcon,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from inkline.identity import Phone
from inkline.monitors import Monitor, labels
from inkline.problems import ATTENTION, NOT_CONNECTING
from inkline.protocol import Mode
from inkline.session import Session

NAME = "Inkline"
ICON_SIZES = (16, 20, 24, 32, 48, 64, 256)

# The brand's colours, by what they are for. The windows take them from here.
BUTTON, BUTTON_TEXT = "#0A2EE8", "#FFFFFF"
GROUND, CARD, BORDER = "#0E0F13", "#1B1D24", "#2A2D36"
TEXT, SECOND_TEXT, MUTED_TEXT = "#F2F0EA", "#C8CBD2", "#8A8E98"
HIGHLIGHT = "#8796FF"
SIGNAL = "#FF5B35"


class Tray(QObject):
    monitor_picked = Signal(object)
    mode_wanted = Signal(object)
    overlay_wanted = Signal(bool)
    ghost_wanted = Signal(bool)
    clear_wanted = Signal()
    picture_wanted = Signal()
    hud_wanted = Signal(bool)
    problems_wanted = Signal()
    settings_wanted = Signal()
    pairing_wanted = Signal()
    help_wanted = Signal()
    phone_forgotten = Signal(str)
    quit_wanted = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.menu = QMenu()
        self._monitors = self.menu.addMenu("Monitor")
        self._monitor_group = QActionGroup(self)
        self._phones = self.menu.addMenu("Phone")
        self._modes = {}
        modes = self.menu.addMenu("Mode")
        group = QActionGroup(self)
        for mode, name in ((Mode.OVERLAY, "Overlay"), (Mode.BOARD, "Board")):
            action = self._modes[mode] = QAction(name, group, checkable=True)
            action.triggered.connect(lambda _=False, m=mode: self.mode_wanted.emit(m))
            modes.addAction(action)
        self.menu.addSeparator()
        self._overlay = self._switch("Show overlay", self.overlay_wanted)
        self._ghost = self._switch("Ghost ink", self.ghost_wanted)
        self._hud = self._switch("Latency HUD", self.hud_wanted)
        self.menu.addSeparator()
        self.menu.addAction("Clear", self.clear_wanted.emit)
        self.menu.addAction("Save PNG", self.picture_wanted.emit)
        self.menu.addSeparator()
        self._problems = self.menu.addAction(ATTENTION, self.problems_wanted.emit)
        self._problems.setVisible(False)
        self.menu.addAction("Settings", self.settings_wanted.emit)
        leave = QAction("Quit Inkline", self)
        leave.triggered.connect(lambda: self.quit_wanted.emit())
        self.menu.addAction(leave)

        self._icon = QSystemTrayIcon(app_icon(), self)
        self._icon.setToolTip(NAME)
        self._icon.setContextMenu(self.menu)

    def _switch(self, name: str, wanted: SignalInstance) -> QAction:
        action = QAction(name, self, checkable=True)
        action.triggered.connect(wanted)
        self.menu.addAction(action)
        return action

    def show(self) -> None:
        self._icon.show()

    def hide(self) -> None:
        self._icon.hide()

    def tell(self, text: str) -> None:
        """A message from the tray icon."""
        self._icon.showMessage(NAME, text, app_icon())

    def show_problems(self, there_are_some: bool) -> None:
        self._problems.setVisible(there_are_some)

    def show_monitors(self, monitors: Sequence[Monitor], current: Monitor | None) -> None:
        self._monitors.clear()
        for action in self._monitor_group.actions():
            self._monitor_group.removeAction(action)
        for label, monitor in zip(labels(monitors), monitors, strict=True):
            action = QAction(_plain(label), self._monitors, checkable=True)
            action.setChecked(monitor == current)
            action.triggered.connect(lambda _=False, m=monitor: self.monitor_picked.emit(m))
            self._monitor_group.addAction(action)
            self._monitors.addAction(action)
        self._monitors.setEnabled(bool(monitors))

    def show_state(self, session: Session) -> None:
        self._modes[session.mode].setChecked(True)
        self._overlay.setChecked(session.overlay_shown)
        self._ghost.setChecked(session.ghost)
        self._hud.setChecked(session.hud)

    def show_phones(
        self, phones: Sequence[Phone], connected: str | None, addresses: Sequence[str] = ()
    ) -> None:
        self._phones.clear()
        status = f"{connected} is connected" if connected else "No phone is connected"
        self._phones.addAction(_plain(status)).setEnabled(False)
        for address in addresses:
            self._phones.addAction(f"This PC's address is {address}").setEnabled(False)
        self._phones.addSeparator()
        self._phones.addAction("Pair a phone", self.pairing_wanted.emit)
        self._phones.addAction(NOT_CONNECTING, self.help_wanted.emit)
        for phone in phones:
            forget = self._phones.addAction(_plain(f"Forget {phone.name}"))
            forget.triggered.connect(lambda _=False, i=phone.phone_id: self.phone_forgotten.emit(i))
        self._icon.setToolTip(f"{NAME}: {status}")


def _plain(text: str) -> str:
    """A single & would underline the next letter."""
    return text.replace("&", "&&")


def app_icon() -> QIcon:
    """A pen line on ultramarine, drawn here so that no size is a blurred copy."""
    icon = QIcon()
    for size in ICON_SIZES:
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(size, size)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(BUTTON))
        painter.drawRoundedRect(QRectF(0, 0, 1, 1), 0.125, 0.125)
        line = QPainterPath(QPointF(0.22, 0.66))
        line.cubicTo(QPointF(0.34, 0.16), QPointF(0.52, 0.24), QPointF(0.48, 0.50))
        line.cubicTo(QPointF(0.44, 0.80), QPointF(0.62, 0.84), QPointF(0.78, 0.36))
        painter.strokePath(
            line,
            QPen(
                QColor(BUTTON_TEXT), 0.13, Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin,
            ),
        )  # fmt: skip
        painter.end()
        icon.addPixmap(pixmap)
    return icon
