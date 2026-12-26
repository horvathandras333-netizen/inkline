r"""Whether Windows starts Inkline. Off until somebody ticks it in the settings.

The value in the registry's Run key is the only place that knows. `Inkline.exe` alone can
be started this way, so without it the setting can't be chosen.
"""

from __future__ import annotations

import contextlib
import sys
import winreg
from pathlib import Path

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE = "Inkline"


def program() -> Path | None:
    """The packaged app, or None when Python runs the source."""
    return Path(sys.executable) if getattr(sys, "frozen", False) else None


def is_on(exe: Path) -> bool:
    """Whether Windows starts this very copy. One in another folder doesn't count."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            return str(winreg.QueryValueEx(key, VALUE)[0]).casefold() == _command(exe).casefold()
    except FileNotFoundError:
        return False


def switch(on: bool, exe: Path) -> None:
    """Raises OSError if Windows refuses."""
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if on:
            winreg.SetValueEx(key, VALUE, 0, winreg.REG_SZ, _command(exe))
        else:
            with contextlib.suppress(FileNotFoundError):
                winreg.DeleteValue(key, VALUE)


def _command(exe: Path) -> str:
    return f'"{exe}"'
