"""The real desktop, for tests and evidence: only the ASUS, only our own windows.

The mouse click lives here and never in `inkline/`: the app itself must not send
input.
"""

from __future__ import annotations

import ctypes
import faulthandler
import time
from collections.abc import Callable
from contextlib import contextmanager
from ctypes import wintypes

import mss
import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QGuiApplication, QMouseEvent, QPainter, QPaintEvent
from PySide6.QtWidgets import QApplication, QWidget

from inkline import monitors, winapi
from inkline.monitors import Monitor
from inkline.winapi import PixelRect

ASUS = "XG27AQDMG"  # The only monitor tests may draw on. Never the LG.
BACKDROP = "#404040"
# Room for the rounding when Windows blends the overlay over the backdrop.
BLEND_LEVELS = 4
PATIENCE_S = 5.0

user32 = ctypes.WinDLL("user32", use_last_error=True)
_shell32 = ctypes.WinDLL("shell32")
user32.WindowFromPoint.argtypes = (wintypes.POINT,)
user32.WindowFromPoint.restype = wintypes.HWND
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
user32.GetWindow.argtypes = (wintypes.HWND, wintypes.UINT)
user32.GetWindow.restype = wintypes.HWND
user32.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
user32.OpenInputDesktop.restype = wintypes.HANDLE
user32.CloseDesktop.argtypes = (wintypes.HANDLE,)
user32.GetUserObjectInformationW.argtypes = (
    wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
)  # fmt: skip
user32.EnumDisplaySettingsExW.argtypes = (
    wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
)  # fmt: skip
user32.GetWindowDpiAwarenessContext.argtypes = (wintypes.HWND,)
user32.GetWindowDpiAwarenessContext.restype = wintypes.HANDLE
user32.GetAwarenessFromDpiAwarenessContext.argtypes = (wintypes.HANDLE,)

_gdi32 = ctypes.WinDLL("gdi32")
user32.GetDC.argtypes = (wintypes.HWND,)
user32.GetDC.restype = wintypes.HDC
user32.ReleaseDC.argtypes = (wintypes.HWND, wintypes.HDC)
user32.PrintWindow.argtypes = (wintypes.HWND, wintypes.HDC, wintypes.UINT)
_gdi32.CreateCompatibleDC.argtypes = (wintypes.HDC,)
_gdi32.CreateCompatibleDC.restype = wintypes.HDC
_gdi32.DeleteDC.argtypes = (wintypes.HDC,)
_gdi32.SelectObject.argtypes = (wintypes.HDC, wintypes.HGDIOBJ)
_gdi32.SelectObject.restype = wintypes.HGDIOBJ
_gdi32.DeleteObject.argtypes = (wintypes.HGDIOBJ,)
_gdi32.CreateDIBSection.argtypes = (
    wintypes.HDC, ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p),
    wintypes.HANDLE, wintypes.DWORD,
)  # fmt: skip
_gdi32.CreateDIBSection.restype = wintypes.HBITMAP
_gdi32.BitBlt.argtypes = (
    wintypes.HDC, *(ctypes.c_int,) * 4, wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.DWORD,
)  # fmt: skip

_kernel32 = ctypes.WinDLL("kernel32")
_kernel32.GlobalAlloc.argtypes = (wintypes.UINT, ctypes.c_size_t)
_kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
_kernel32.GlobalLock.argtypes = _kernel32.GlobalUnlock.argtypes = (wintypes.HGLOBAL,)
_kernel32.GlobalLock.restype = ctypes.c_void_p
_kernel32.GlobalSize.argtypes = (wintypes.HGLOBAL,)
_kernel32.GlobalSize.restype = ctypes.c_size_t
user32.OpenClipboard.argtypes = (wintypes.HWND,)
user32.GetClipboardData.argtypes = (wintypes.UINT,)
user32.GetClipboardData.restype = wintypes.HANDLE
user32.SetClipboardData.argtypes = (wintypes.UINT, wintypes.HANDLE)
user32.SetClipboardData.restype = wintypes.HANDLE
user32.CreateWindowExW.argtypes = (
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, *(ctypes.c_int,) * 4,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
)  # fmt: skip
user32.CreateWindowExW.restype = wintypes.HWND
user32.DestroyWindow.argtypes = (wintypes.HWND,)

_DESKTOP_READOBJECTS = 0x0001
_UOI_NAME = 2
_GW_HWNDNEXT = 2
_ENUM_CURRENT_SETTINGS = 0xFFFFFFFF
_DEVMODE_BYTES = 220
_SRCCOPY = 0x00CC0020
_PW_RENDERFULLCONTENT = 2
WM_CLOSE = 0x0010
_HWND_MESSAGE = -3
_GMEM_MOVEABLE = 0x0002
_DIBS = {8, 17}  # Pictures as plain memory.
_DRAWN = {2, 3, 9, 14}  # Bitmap, metafile, palette and enhanced metafile: not plain memory.
_MADE_BY_OLE = {"DataObject", "Ole Private Data"}
_MOUSE_LEFT_DOWN, _MOUSE_LEFT_UP = 0x0002, 0x0004


def asus() -> Monitor:
    """Raises before any window is opened if the ASUS isn't there."""
    found = [monitor for monitor in monitors.connected() if monitor.name == ASUS]
    assert len(found) == 1, f"no {ASUS} among {[m.name for m in monitors.connected()]}"
    return found[0]


def out_of_reach() -> str | None:
    """Why nothing can be shown and photographed now, or None."""
    desktop = user32.OpenInputDesktop(0, False, _DESKTOP_READOBJECTS)
    if not desktop:
        return "the PC is locked"
    name = ctypes.create_unicode_buffer(64)
    user32.GetUserObjectInformationW(desktop, _UOI_NAME, name, ctypes.sizeof(name), None)
    user32.CloseDesktop(desktop)
    return None if name.value == "Default" else f"the desktop in front is {name.value!r}"


class Backdrop(QWidget):
    """A plain window of our own, so that nothing private is in a screenshot.

    It never takes the focus. `presses` holds where it was clicked, in real pixels.
    """

    def __init__(self, rect: PixelRect, colour: str = BACKDROP) -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setWindowTitle("Inkline test")
        self.colour = QColor(colour)
        self.presses: list[tuple[int, int]] = []
        self._rect = rect
        self.window = int(self.winId())
        winapi.is_not_a_full_screen_app(self.window)

    def setVisible(self, visible: bool) -> None:
        super().setVisible(visible)
        if visible:  # Qt shows it at its own size first.
            winapi.place(self.window, self._rect)

    def paintEvent(self, event: QPaintEvent) -> None:
        QPainter(self).fillRect(event.rect(), self.colour)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        scale = self.devicePixelRatioF()
        self.presses.append(
            (round(event.position().x() * scale), round(event.position().y() * scale))
        )


@contextmanager
def backdrop(rect: PixelRect, colour: str = BACKDROP):
    window = Backdrop(rect, colour)
    try:
        window.show()
        pump(0.1)
        yield window
    finally:
        window.close()
        window.deleteLater()
        pump(0.02)


def pump(seconds: float) -> None:
    """Let Qt work for a while. Windows then needs a frame to show the result."""
    until = time.perf_counter() + seconds
    while time.perf_counter() < until:
        QApplication.processEvents()
        time.sleep(0.002)


@contextmanager
def time_limit(seconds: float):
    """For a script that shows windows or holds hotkeys. After this time the program ends
    with an error and says where it stood. Windows then takes back all that it held."""
    faulthandler.dump_traceback_later(seconds, exit=True)
    try:
        yield
    finally:
        faulthandler.cancel_dump_traceback_later()


def wait_until(done: Callable[[], object]) -> bool:
    """For anything that a timer does. A busy PC can be late."""
    until = time.perf_counter() + PATIENCE_S
    while not done() and time.perf_counter() < until:
        pump(0.01)
    return bool(done())


def grab(rect: PixelRect) -> np.ndarray:
    """What is on the screen there, as rows of red, green, blue."""
    with mss.MSS() as camera:
        shot = camera.grab(
            {"left": rect.x, "top": rect.y, "width": rect.width, "height": rect.height}
        )
    return np.asarray(shot)[:, :, 2::-1].astype(int)


def capture(window: int, width: int, height: int, *, whole: bool = False) -> np.ndarray:
    """What a recorder gets that captures this one window, also while the PC is locked.

    The inside of the window is copied the way OBS does it. `whole` adds the frame and
    has Windows draw it.
    """
    screen = user32.GetDC(None)
    copy = _gdi32.CreateCompatibleDC(screen)
    head = (ctypes.c_int32 * 10)(40, width, -height, 32 << 16 | 1)
    bits = ctypes.c_void_p()
    bitmap = _gdi32.CreateDIBSection(copy, head, 0, ctypes.byref(bits), None, 0)
    before = _gdi32.SelectObject(copy, bitmap)
    if whole:
        done = user32.PrintWindow(window, copy, _PW_RENDERFULLCONTENT)
    else:
        source = user32.GetDC(window)
        done = _gdi32.BitBlt(copy, 0, 0, width, height, source, 0, 0, _SRCCOPY)
        user32.ReleaseDC(window, source)
    data = ctypes.string_at(bits, width * height * 4)
    _gdi32.SelectObject(copy, before)
    _gdi32.DeleteObject(bitmap)
    _gdi32.DeleteDC(copy)
    user32.ReleaseDC(None, screen)
    assert done, "Windows gave no picture of the window"
    return np.frombuffer(data, np.uint8).reshape(height, width, 4)[:, :, 2::-1].astype(int)


def difference(rect: PixelRect, wanted: np.ndarray, within_s: float = PATIENCE_S) -> int:
    """How far the screen there is from `wanted`, in levels, once it matches.

    On a busy PC a picture can take long to reach the screen, so it looks again until
    the two match or the time is up.
    """
    until = time.perf_counter() + within_s
    while True:
        off = int(np.abs(grab(rect) - wanted).max())
        if off <= BLEND_LEVELS or time.perf_counter() > until:
            return off
        pump(0.05)


def backdrop_hidden(rect: PixelRect) -> str | None:
    """Why the corner of our test window can't be seen there, or None."""
    wanted = np.array(QColor(BACKDROP).getRgb()[:3])
    corner = PixelRect(rect.x, rect.y, 4, 4)
    if difference(corner, wanted) <= BLEND_LEVELS:
        return None
    return f"the ASUS shows {grab(corner)[0, 0].tolist()} instead of our test window"


def grab_when_changed(rect: PixelRect, before: np.ndarray) -> np.ndarray:
    """The picture there once it is no longer `before`."""
    until = time.perf_counter() + PATIENCE_S
    while np.abs((now := grab(rect)) - before).max() <= BLEND_LEVELS:
        assert time.perf_counter() < until, "nothing changed on the screen"
        pump(0.02)
    return now


class CanNotBeKept(Exception):
    """The clipboard holds something that couldn't be put back exactly."""


@contextmanager
def clipboard_kept():
    """Gives back what was on the clipboard, which is never printed or written anywhere.

    Byte for byte, because Qt changes HTML on the way. If another program has put
    something there meanwhile, that is newer and stays.
    """
    kept = _clipboard_content()
    try:
        yield
    finally:
        if QGuiApplication.clipboard().ownsClipboard():
            _put_back(kept)


@contextmanager
def _clipboard_open(window: int | None = None):
    until = time.perf_counter() + PATIENCE_S
    while not user32.OpenClipboard(window):  # Another program is using it at this moment.
        assert time.perf_counter() < until, "another program keeps the clipboard to itself"
        time.sleep(0.01)
    try:
        yield
    finally:
        user32.CloseClipboard()


def _clipboard_content() -> dict[int, bytes]:
    kept = {}
    with _clipboard_open():
        kinds = [0]
        while kind := user32.EnumClipboardFormats(kinds[-1]):
            kinds.append(kind)
        for kind in kinds[1:]:
            name = ctypes.create_unicode_buffer(64)
            user32.GetClipboardFormatNameW(kind, name, len(name))
            if name.value in _MADE_BY_OLE or (kind in _DRAWN and not _DIBS.isdisjoint(kinds)):
                continue  # Windows makes it again from the others.
            in_memory = kind not in _DRAWN and not 0x80 <= kind < 0x400
            handle = user32.GetClipboardData(kind) if in_memory else None
            size = _kernel32.GlobalSize(handle) if handle else 0
            if not size:
                raise CanNotBeKept("the clipboard holds something that can't be put back exactly")
            kept[kind] = ctypes.string_at(_kernel32.GlobalLock(handle), size)
            _kernel32.GlobalUnlock(handle)
    return kept


def _put_back(kept: dict[int, bytes]) -> None:
    # Windows wants an owner. This kind of window can never be on a screen.
    owner = user32.CreateWindowExW(
        0, "STATIC", None, 0, 0, 0, 0, 0, _HWND_MESSAGE, None, None, None
    )
    try:
        with _clipboard_open(owner):
            user32.EmptyClipboard()
            for kind, data in kept.items():
                memory = _kernel32.GlobalAlloc(_GMEM_MOVEABLE, len(data))
                ctypes.memmove(_kernel32.GlobalLock(memory), data, len(data))
                _kernel32.GlobalUnlock(memory)
                assert user32.SetClipboardData(kind, memory), "the clipboard wasn't put back"
    finally:
        user32.DestroyWindow(owner)
    now = _clipboard_content()
    same = all(now.get(kind, b"")[: len(data)] == data for kind, data in kept.items())
    assert same, "the clipboard wasn't put back"
    assert kept or not now, "the clipboard wasn't emptied"


def window_at(x: int, y: int) -> int:
    return user32.WindowFromPoint(wintypes.POINT(x, y)) or 0


def foreground() -> int:
    return user32.GetForegroundWindow() or 0


def is_above(upper: int, lower: int) -> bool:
    window = upper
    while window := user32.GetWindow(window, _GW_HWNDNEXT):
        if window == lower:
            return True
    return False


def notifications_state() -> int:
    """2 means that Windows holds notifications back for a full-screen app."""
    state = ctypes.c_int()
    _shell32.SHQueryUserNotificationState(ctypes.byref(state))
    return state.value


def dpi_awareness(window: int) -> int:
    """2 is "per monitor"."""
    return user32.GetAwarenessFromDpiAwarenessContext(user32.GetWindowDpiAwarenessContext(window))


class NoClick(Exception):
    """Windows lets no program click now."""


def click(x: int, y: int, only_on: int) -> None:
    """A real left click, but only if our own window `only_on` would get it."""
    before, now = wintypes.POINT(), wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(before))
    try:
        user32.SetCursorPos(x, y)
        user32.GetCursorPos(ctypes.byref(now))
        # Without this look, the click would go to whatever the mouse is over.
        if (now.x, now.y) != (x, y):
            raise NoClick(
                "Windows refuses clicks, as when a program run as administrator is in front"
            )
        assert window_at(x, y) == only_on, "another window is in the way, nothing was clicked"
        user32.mouse_event(_MOUSE_LEFT_DOWN, 0, 0, 0, 0)
        user32.mouse_event(_MOUSE_LEFT_UP, 0, 0, 0, 0)
        pump(0.1)
    finally:
        user32.SetCursorPos(before.x, before.y)


def display_settings() -> list[object]:
    """Everything about the displays that Inkline must leave alone (D9)."""
    found: list[object] = list(monitors.connected())
    for path in monitors._active_paths():
        found.append(bytes(path))
        source = monitors._SourceName()
        monitors._ask(source, monitors._GET_SOURCE_NAME, path.source)
        mode = ctypes.create_string_buffer(_DEVMODE_BYTES)
        ctypes.memmove(ctypes.byref(mode, 68), _DEVMODE_BYTES.to_bytes(2, "little"), 2)
        assert user32.EnumDisplaySettingsExW(source.device, _ENUM_CURRENT_SETTINGS, mode, 0)
        found.append((source.device, mode.raw))
    return found
