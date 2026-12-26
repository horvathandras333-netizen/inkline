"""Which monitors there are, and which one the user chose.

A monitor is known by its device path and its maker and model, never by its
number: Windows renumbers displays when one is switched off or a virtual one
appears (D4).
"""

from __future__ import annotations

import ctypes
from collections.abc import Sequence
from ctypes import wintypes
from typing import NamedTuple

from inkline import config
from inkline.winapi import PixelRect, user32

_shcore = ctypes.WinDLL("shcore")

_QDC_ONLY_ACTIVE_PATHS = 0x2
_GET_SOURCE_NAME = 1
_GET_TARGET_NAME = 2
_EDID_IDS_VALID = 0x4
_ERROR_INSUFFICIENT_BUFFER = 122
_MONITORINFOF_PRIMARY = 0x1
_MDT_EFFECTIVE_DPI = 0
_PER_MONITOR_AWARE_V2 = -4
_DPI_AT_100_PERCENT = 96
_ATTEMPTS = 5


class MonitorId(NamedTuple):
    """What is remembered about the chosen monitor."""

    path: str
    """Its device path: this very monitor on this very socket."""
    model: str
    """Maker and product code, such as AUS27F2. Empty if it reports none."""
    name: str


class Monitor(NamedTuple):
    id: MonitorId
    rect: PixelRect
    scale: float
    """1.5 at 150 % scaling."""
    primary: bool

    @property
    def name(self) -> str:
        return self.id.name or f"Monitor {self.rect.width} × {self.rect.height}"


class Choice(NamedTuple):
    monitor: Monitor | None
    """None if no monitor is on at all."""
    as_wanted: bool
    """False if the saved monitor is missing and this one stands in for it."""


def saved(settings: config.Monitor) -> MonitorId | None:
    """The monitor the user picked, or None if there never was a pick."""
    chosen = MonitorId(settings.path, settings.model, settings.name)
    return chosen if any(chosen) else None


def choose(saved: MonitorId | None, monitors: Sequence[Monitor]) -> Choice:
    """The saved monitor if it can be recognised, or else the primary one.

    First this very monitor on this very socket, then the only one of that
    model, then the only one of that name.
    """
    for field in MonitorId._fields if saved else ():
        wanted = getattr(saved, field).casefold()
        found = [m for m in monitors if wanted and getattr(m.id, field).casefold() == wanted]
        if len(found) == 1:
            return Choice(found[0], True)
    primary = next((m for m in monitors if m.primary), monitors[0] if monitors else None)
    return Choice(primary, saved is None)


def labels(monitors: Sequence[Monitor]) -> list[str]:
    """Names for a menu. Monitors of the same name also get their size and place."""
    names = [monitor.name for monitor in monitors]
    return [
        name
        if names.count(name) == 1
        else f"{name}, {m.rect.width} × {m.rect.height} at {m.rect.x}, {m.rect.y}"
        for name, m in zip(names, monitors, strict=True)
    ]


def connected() -> list[Monitor]:
    """The monitors that are on now, from left to right."""
    # Without this a program that isn't aware of scaling gets scaled sizes.
    before = user32.SetThreadDpiAwarenessContext(_PER_MONITOR_AWARE_V2)
    try:
        places = _places()
    finally:
        user32.SetThreadDpiAwarenessContext(before)
    found = []
    for device, monitor_id in _identities():
        if device in places:
            found.append(Monitor(monitor_id, *places[device]))
    return sorted(found, key=lambda monitor: (monitor.rect.x, monitor.rect.y))


class _Luid(ctypes.Structure):
    _fields_ = (("low", wintypes.DWORD), ("high", wintypes.LONG))


class _Source(ctypes.Structure):
    _fields_ = (
        ("adapter", _Luid),
        ("id", ctypes.c_uint32),
        ("mode", ctypes.c_uint32),
        ("status", ctypes.c_uint32),
    )


class _Target(ctypes.Structure):
    _fields_ = (
        ("adapter", _Luid),
        ("id", ctypes.c_uint32),
        ("mode", ctypes.c_uint32),
        ("output_technology", ctypes.c_uint32),
        ("rotation", ctypes.c_uint32),
        ("scaling", ctypes.c_uint32),
        ("refresh_rate", ctypes.c_uint32 * 2),
        ("scan_line_ordering", ctypes.c_uint32),
        ("available", wintypes.BOOL),
        ("status", ctypes.c_uint32),
    )


class _Path(ctypes.Structure):
    _fields_ = (("source", _Source), ("target", _Target), ("flags", ctypes.c_uint32))


class _Mode(ctypes.Structure):
    _fields_ = (("unused", ctypes.c_uint64 * 8),)


class _Header(ctypes.Structure):
    _fields_ = (
        ("type", ctypes.c_uint32),
        ("size", ctypes.c_uint32),
        ("adapter", _Luid),
        ("id", ctypes.c_uint32),
    )


class _SourceName(ctypes.Structure):
    _fields_ = (("header", _Header), ("device", ctypes.c_wchar * 32))


class _TargetName(ctypes.Structure):
    _fields_ = (
        ("header", _Header),
        ("flags", ctypes.c_uint32),
        ("output_technology", ctypes.c_uint32),
        ("maker", ctypes.c_uint16),
        ("product", ctypes.c_uint16),
        ("connector", ctypes.c_uint32),
        ("name", ctypes.c_wchar * 64),
        ("path", ctypes.c_wchar * 128),
    )


class _MonitorInfo(ctypes.Structure):
    _fields_ = (
        ("size", wintypes.DWORD),
        ("rect", wintypes.RECT),
        ("work", wintypes.RECT),
        ("flags", wintypes.DWORD),
        ("device", ctypes.c_wchar * 32),
    )


_EnumProc = ctypes.WINFUNCTYPE(
    wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM
)
user32.EnumDisplayMonitors.argtypes = (
    wintypes.HDC, ctypes.POINTER(wintypes.RECT), _EnumProc, wintypes.LPARAM,
)  # fmt: skip
user32.GetMonitorInfoW.argtypes = (wintypes.HMONITOR, ctypes.POINTER(_MonitorInfo))
user32.SetThreadDpiAwarenessContext.argtypes = (wintypes.HANDLE,)
user32.SetThreadDpiAwarenessContext.restype = wintypes.HANDLE
_shcore.GetDpiForMonitor.argtypes = (
    wintypes.HMONITOR, ctypes.c_int, ctypes.POINTER(wintypes.UINT), ctypes.POINTER(wintypes.UINT),
)  # fmt: skip


def _places() -> dict[str, tuple[PixelRect, float, bool]]:
    """Position, scaling and "is primary" by the number Windows gives today."""
    places = {}

    @_EnumProc
    def add(handle, _context, _rect, _data) -> bool:
        info = _MonitorInfo(size=ctypes.sizeof(_MonitorInfo))
        if user32.GetMonitorInfoW(handle, ctypes.byref(info)):
            dpi = wintypes.UINT(_DPI_AT_100_PERCENT)
            _shcore.GetDpiForMonitor(
                handle, _MDT_EFFECTIVE_DPI, ctypes.byref(dpi), ctypes.byref(wintypes.UINT())
            )
            places[info.device] = (
                PixelRect.of(info.rect),
                dpi.value / _DPI_AT_100_PERCENT,
                bool(info.flags & _MONITORINFOF_PRIMARY),
            )
        return True

    user32.EnumDisplayMonitors(None, None, add, 0)
    return places


def _identities() -> list[tuple[str, MonitorId]]:
    """Today's number and the lasting identity of each monitor. Only reads."""
    found = []
    for path in _active_paths():
        source = _SourceName()
        target = _TargetName()
        if _ask(source, _GET_SOURCE_NAME, path.source) and _ask(
            target, _GET_TARGET_NAME, path.target
        ):
            model = ""
            if target.flags & _EDID_IDS_VALID:
                model = _maker(target.maker) + f"{target.product:04X}"
            found.append((source.device, MonitorId(target.path, model, target.name)))
    return found


def _active_paths() -> list[_Path]:
    paths, modes = ctypes.c_uint32(), ctypes.c_uint32()
    # The number of monitors can change between the two calls.
    for _ in range(_ATTEMPTS):
        if user32.GetDisplayConfigBufferSizes(
            _QDC_ONLY_ACTIVE_PATHS, ctypes.byref(paths), ctypes.byref(modes)
        ):
            return []
        path_list, mode_list = (_Path * paths.value)(), (_Mode * modes.value)()
        error = user32.QueryDisplayConfig(
            _QDC_ONLY_ACTIVE_PATHS,
            ctypes.byref(paths), path_list, ctypes.byref(modes), mode_list, None,
        )  # fmt: skip
        if error == 0:
            return list(path_list[: paths.value])
        if error != _ERROR_INSUFFICIENT_BUFFER:
            break
    return []


def _ask(answer: _SourceName | _TargetName, kind: int, end: _Source | _Target) -> bool:
    answer.header = _Header(kind, ctypes.sizeof(answer), end.adapter, end.id)
    return user32.DisplayConfigGetDeviceInfo(ctypes.byref(answer)) == 0


def _maker(code: int) -> str:
    """Three letters of five bits each, the high byte first."""
    code = (code & 0xFF) << 8 | code >> 8
    return "".join(chr(ord("A") - 1 + (code >> shift & 0x1F)) for shift in (10, 5, 0))
