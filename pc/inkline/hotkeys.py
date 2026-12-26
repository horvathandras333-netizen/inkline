"""Hotkeys that work whatever program is in front.

Windows does all the listening (`RegisterHotKey`) and tells one window that is
never shown. Inkline sees no other key, and that is what anti-cheat software in
games minds.
"""

from __future__ import annotations

from ctypes import wintypes
from dataclasses import asdict

from PySide6.QtCore import QByteArray, Signal
from PySide6.QtGui import QWindow

from inkline import config, winapi

MODIFIERS = {
    "CTRL": winapi.MOD_CTRL,
    "ALT": winapi.MOD_ALT,
    "SHIFT": winapi.MOD_SHIFT,
    "WIN": winapi.MOD_WIN,
}
# What each one does, for the warning. The names are those in the config.
PURPOSES = {
    "overlay": "show or hide the overlay",
    "clear": "clear",
    "undo": "undo",
    "redo": "redo",
    "ghost": "Ghost ink",
    "mode": "switch between Overlay and Board",
    "next_monitor": "next monitor",
    "save_png": "save a PNG",
    "hud": "latency HUD",
}


class Hotkeys(QWindow):
    pressed = Signal(str)
    """The name of the hotkey in the config."""

    def __init__(self) -> None:
        super().__init__()
        self._window = int(self.winId())  # Without a parent, so that Windows sends to it.
        self._taken: dict[int, str] = {}

    def take(self, hotkeys: config.Hotkeys) -> list[str]:
        """Start to listen. Returns those that another program has, with what they are for."""
        self.release()
        refused = []
        for number, (name, combination) in enumerate(asdict(hotkeys).items(), start=1):
            if not combination:
                continue
            if winapi.register_hotkey(self._window, number, *parse(combination)):
                self._taken[number] = name
            else:
                refused.append(f"{combination} ({PURPOSES[name]})")
        return refused

    def release(self) -> None:
        for number in self._taken:
            winapi.release_hotkey(self._window, number)
        self._taken.clear()

    def nativeEvent(self, kind: QByteArray, message: int) -> tuple[bool, int]:
        heard = wintypes.MSG.from_address(int(message))
        if heard.message != winapi.WM_HOTKEY or heard.wParam not in self._taken:
            return False, 0
        self.pressed.emit(self._taken[heard.wParam])
        return True, 0


def parse(combination: str) -> tuple[int, int]:
    """The modifiers and the key as Windows wants them. `config` has checked the form."""
    *modifiers, key = combination.upper().split("+")
    flags = 0
    for modifier in modifiers:
        flags |= MODIFIERS[modifier]
    # The codes of letters and digits are those of their characters.
    return flags, ord(key) if len(key) == 1 else winapi.VK_F1 + int(key[1:]) - 1
