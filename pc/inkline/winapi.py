"""The few Windows calls Inkline needs that Qt doesn't offer.

Each library is loaded for this module alone, so that the argument types set
here can't disturb other users of `ctypes.windll`.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from typing import NamedTuple

user32 = ctypes.WinDLL("user32", use_last_error=True)

WS_EX_TOPMOST = 0x00000008
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000

WM_HOTKEY = 0x0312
MOD_ALT, MOD_CTRL, MOD_SHIFT, MOD_WIN = 0x0001, 0x0002, 0x0004, 0x0008
VK_F1 = 0x70
_MOD_NOREPEAT = 0x4000

_GWL_EXSTYLE = -20
_HWND_TOPMOST = -1
_SWP_NOSIZE = 0x0001
_SWP_NOMOVE = 0x0002
_SWP_NOACTIVATE = 0x0010
_SWP_NOOWNERZORDER = 0x0200
# Microsoft's own name, from the page about ITaskbarList2::MarkFullscreenWindow.
_NOT_FULL_SCREEN = "NonRudeHWND"

user32.GetWindowLongPtrW.argtypes = (wintypes.HWND, ctypes.c_int)
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = (wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t)
user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowPos.argtypes = (
    wintypes.HWND, wintypes.HWND, *(ctypes.c_int,) * 4, wintypes.UINT,
)  # fmt: skip
user32.GetWindowRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
user32.GetWindowDisplayAffinity.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
user32.SetPropW.argtypes = (wintypes.HWND, wintypes.LPCWSTR, wintypes.HANDLE)
user32.GetPropW.argtypes = (wintypes.HWND, wintypes.LPCWSTR)
user32.GetPropW.restype = wintypes.HANDLE
user32.RegisterHotKey.argtypes = (wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT)
user32.UnregisterHotKey.argtypes = (wintypes.HWND, ctypes.c_int)


class PixelRect(NamedTuple):
    """A place on the desktop in real pixels, whatever the monitor's scaling."""

    x: int
    y: int
    width: int
    height: int

    @classmethod
    def of(cls, rect: wintypes.RECT) -> PixelRect:
        return cls(rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top)

    def covers(self, other: PixelRect) -> bool:
        """Starts at the same corner and is at least as large."""
        return (
            (self.x, self.y) == (other.x, other.y)
            and self.width >= other.width
            and self.height >= other.height
        )


def ex_style(window: int) -> int:
    return user32.GetWindowLongPtrW(window, _GWL_EXSTYLE)


def add_ex_style(window: int, wanted: int) -> bool:
    """Set the styles that are missing. False if there were none."""
    there = ex_style(window)
    if there & wanted == wanted:
        return False
    user32.SetWindowLongPtrW(window, _GWL_EXSTYLE, there | wanted)
    return True


def window_rect(window: int) -> PixelRect:
    rect = wintypes.RECT()
    if not user32.GetWindowRect(window, ctypes.byref(rect)):
        raise ctypes.WinError(ctypes.get_last_error())
    return PixelRect.of(rect)


def place(window: int, rect: PixelRect) -> None:
    """Move and resize without activating."""
    flags = _SWP_NOACTIVATE | _SWP_NOOWNERZORDER
    if not user32.SetWindowPos(window, _HWND_TOPMOST, *rect, flags):
        raise ctypes.WinError(ctypes.get_last_error())


def bring_to_top(window: int) -> None:
    """Above the other windows that are always on top, without activating."""
    flags = _SWP_NOACTIVATE | _SWP_NOOWNERZORDER | _SWP_NOMOVE | _SWP_NOSIZE
    user32.SetWindowPos(window, _HWND_TOPMOST, 0, 0, 0, 0, flags)


def is_not_a_full_screen_app(window: int) -> None:
    """Tell Windows that a window as large as the monitor is not a full-screen app.

    Without this, Windows holds back notifications and takes the taskbar off the
    top for as long as the overlay is shown. Has to be set before it is shown.
    """
    user32.SetPropW(window, _NOT_FULL_SCREEN, 1)


def marked_not_full_screen(window: int) -> bool:
    return bool(user32.GetPropW(window, _NOT_FULL_SCREEN))


def register_hotkey(window: int, number: int, modifiers: int, key: int) -> bool:
    """Ask Windows to send `window` WM_HOTKEY with this number. False if it is taken.

    Windows itself recognises the combination. Inkline hears of no other key.
    """
    return bool(user32.RegisterHotKey(window, number, modifiers | _MOD_NOREPEAT, key))


def release_hotkey(window: int, number: int) -> None:
    user32.UnregisterHotKey(window, number)


def hidden_from_capture(window: int) -> bool:
    """Whether screen recorders such as OBS are kept from seeing the window."""
    affinity = wintypes.DWORD()
    if not user32.GetWindowDisplayAffinity(window, ctypes.byref(affinity)):
        raise ctypes.WinError(ctypes.get_last_error())
    return affinity.value != 0
