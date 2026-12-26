"""The PC's settings.

`pc/config.toml` holds every setting with its default and ships with the app.
The user's own file, `config.toml` in `data_dir()`, wins setting by setting
. To add a setting: put it in `pc/config.toml`, in its section class
below, and its limits in `_LIMITS` (or in `_COLOURS`). All of [hotkeys] is
checked by its form.
"""

from __future__ import annotations

import itertools
import math
import os
import re
import tomllib
from dataclasses import dataclass, fields
from pathlib import Path

import tomlkit
import tomlkit.exceptions

DEFAULTS_PATH = Path(__file__).resolve().parent.parent / "config.toml"
DATA_DIR_VARIABLE = "INKLINE_DATA_DIR"
FILE_NAME = "config.toml"


class ConfigError(ValueError):
    """The shipped defaults or a value to save are wrong."""


@dataclass(frozen=True, slots=True)
class Ink:
    max_width_small: float
    max_width_medium: float
    max_width_large: float
    min_width_ratio: float
    pressure_curve: float


@dataclass(frozen=True, slots=True)
class Smoothing:
    min_cutoff_hz: float
    beta: float
    d_cutoff_hz: float


@dataclass(frozen=True, slots=True)
class Monitor:
    path: str
    model: str
    name: str
    settle_ms: int


@dataclass(frozen=True, slots=True)
class Hover:
    ring_size: float
    line_width: float
    colour: str
    erasing_size: float
    erasing_colour: str
    edge_width: float
    edge_colour: str
    hide_after_s: float


@dataclass(frozen=True, slots=True)
class Latency:
    samples: int


@dataclass(frozen=True, slots=True)
class Memory:
    tidy_after_s: float


@dataclass(frozen=True, slots=True)
class Connection:
    port: int
    name: str
    lan: bool
    discovery: bool
    network_check_s: float
    strangers: int
    strangers_in_all: int
    first_message_s: float
    close_s: float
    silence_s: float
    ping_every_s: float
    pings_at_start: int
    clock_window_s: float


@dataclass(frozen=True, slots=True)
class Pairing:
    open_s: float
    codes: int
    reveal_s: float


@dataclass(frozen=True, slots=True)
class Usb:
    enabled: bool
    adb: str
    only: str
    retry_s: float
    check_s: float
    answer_s: float
    goodbye_s: float


@dataclass(frozen=True, slots=True)
class Ghost:
    seconds: float
    steps_per_s: int


@dataclass(frozen=True, slots=True)
class Board:
    colour: str
    least_contrast: float
    instead: str
    width: int
    height: int
    min_width: int
    min_height: int
    settle_ms: int


@dataclass(frozen=True, slots=True)
class Png:
    folder: str


@dataclass(frozen=True, slots=True)
class Hotkeys:
    overlay: str
    clear: str
    undo: str
    redo: str
    ghost: str
    mode: str
    next_monitor: str
    save_png: str
    hud: str


@dataclass(frozen=True, slots=True)
class Hud:
    every_s: float
    text_size: float
    margin: float
    text_colour: str
    ground_colour: str
    good_p95_ms: float
    slow_colour: str


@dataclass(frozen=True, slots=True)
class Replay:
    hold_s: float


@dataclass(frozen=True, slots=True)
class Config:
    ink: Ink
    smoothing: Smoothing
    monitor: Monitor
    hover: Hover
    latency: Latency
    memory: Memory
    replay: Replay
    connection: Connection
    pairing: Pairing
    usb: Usb
    ghost: Ghost
    hud: Hud
    board: Board
    png: Png
    hotkeys: Hotkeys


# Lowest and highest value allowed, by section and setting. A setting that is
# not a number has no entry here and is checked by its type, a colour also by
# its form (`_COLOURS`).
_LIMITS: dict[tuple[str, str], tuple[float, float]] = {
    ("ink", "max_width_small"): (0.0005, 0.1),
    ("ink", "max_width_medium"): (0.0005, 0.1),
    ("ink", "max_width_large"): (0.0005, 0.1),
    ("ink", "min_width_ratio"): (0.0, 1.0),
    ("ink", "pressure_curve"): (0.1, 5.0),
    ("smoothing", "min_cutoff_hz"): (0.1, 1000.0),
    ("smoothing", "beta"): (0.0, 1000.0),
    ("smoothing", "d_cutoff_hz"): (0.1, 1000.0),
    ("monitor", "settle_ms"): (0, 60_000),
    ("hover", "ring_size"): (4.0, 400.0),
    ("hover", "line_width"): (0.5, 40.0),
    ("hover", "erasing_size"): (4.0, 400.0),
    ("hover", "edge_width"): (0.0, 40.0),
    ("hover", "hide_after_s"): (0.05, 60.0),
    ("latency", "samples"): (1, 1_000_000),
    ("memory", "tidy_after_s"): (0.1, 3600.0),
    ("replay", "hold_s"): (0.0, 3600.0),
    ("connection", "port"): (1, 65_535),
    ("connection", "network_check_s"): (1.0, 3600.0),
    ("connection", "strangers"): (1, 100),
    ("connection", "strangers_in_all"): (1, 1000),
    ("connection", "first_message_s"): (0.1, 60.0),
    ("connection", "close_s"): (0.1, 60.0),
    ("connection", "silence_s"): (0.2, 60.0),
    ("connection", "ping_every_s"): (0.05, 2.0),
    ("connection", "pings_at_start"): (1, 100),
    ("connection", "clock_window_s"): (1.0, 3600.0),
    ("pairing", "open_s"): (1.0, 600.0),
    ("pairing", "codes"): (1, 20),
    ("pairing", "reveal_s"): (0.1, 60.0),
    ("usb", "retry_s"): (0.1, 600.0),
    ("usb", "check_s"): (1.0, 3600.0),
    ("usb", "answer_s"): (1.0, 120.0),
    ("usb", "goodbye_s"): (0.1, 60.0),
    ("ghost", "seconds"): (0.1, 600.0),
    ("ghost", "steps_per_s"): (1, 240),
    ("board", "least_contrast"): (1.0, 21.0),
    ("board", "width"): (100, 10_000),
    ("board", "height"): (100, 10_000),
    ("board", "min_width"): (100, 10_000),
    ("board", "min_height"): (100, 10_000),
    ("board", "settle_ms"): (0, 5000),
    ("hud", "every_s"): (0.1, 60.0),
    ("hud", "text_size"): (6.0, 100.0),
    ("hud", "margin"): (0.0, 500.0),
    ("hud", "good_p95_ms"): (1.0, 1000.0),
}
# Settings that hold a colour such as #8796FF.
_COLOURS = {
    ("hover", "colour"),
    ("hover", "erasing_colour"),
    ("hover", "edge_colour"),
    ("hud", "text_colour"),
    ("hud", "ground_colour"),
    ("hud", "slow_colour"),
    ("board", "colour"),
    ("board", "instead"),
}
_COLOUR = re.compile(r"#[0-9A-Fa-f]{6}")
_HOTKEY = re.compile(
    r"(?!(shift\+)+[a-z0-9]$)((ctrl|alt|shift|win)\+)+([a-z0-9]|f([1-9]|1[0-9]|2[0-4]))",
    re.IGNORECASE,
)
"""Shift and a letter alone would take every such capital away from all programs."""
_ENCODING = "utf-8-sig"
"""Notepad and PowerShell can put an invisible mark at the beginning of a file."""
_SECTIONS = {
    "ink": Ink,
    "smoothing": Smoothing,
    "monitor": Monitor,
    "hover": Hover,
    "latency": Latency,
    "memory": Memory,
    "replay": Replay,
    "connection": Connection,
    "pairing": Pairing,
    "usb": Usb,
    "ghost": Ghost,
    "hud": Hud,
    "board": Board,
    "png": Png,
    "hotkeys": Hotkeys,
}


def data_dir() -> Path:
    """Where the user's settings live. Tests move it with INKLINE_DATA_DIR."""
    moved = os.environ.get(DATA_DIR_VARIABLE)
    return Path(moved) if moved else Path(os.environ["APPDATA"]) / "Inkline"


def load(user_file: Path | None = None) -> tuple[Config, list[str]]:
    """The settings, and a message for each of the user's values that is not used."""
    path = data_dir() / FILE_NAME if user_file is None else user_file
    defaults = tomllib.loads(DEFAULTS_PATH.read_text(encoding="utf-8"))
    values = _checked_defaults(defaults)
    connection = values["connection"]
    usual = dict(connection)
    warnings: list[str] = []
    for section, settings in _read_user_file(path, warnings).items():
        if section not in _SECTIONS or not isinstance(settings, dict):
            warnings.append(f"{path}: [{section}] is not a section Inkline knows. It is ignored.")
            continue
        for name, value in settings.items():
            if name not in values[section]:
                warnings.append(
                    f"{path}: {section}.{name} is not a setting Inkline knows. It is ignored."
                )
                continue
            default = values[section][name]
            problem = _problem(section, name, value, default)
            if problem:
                warnings.append(
                    f"{path}: {section}.{name} {problem}. The default, {default}, is used."
                )
            else:
                values[section][name] = type(default)(value)
    if connection["silence_s"] < 2 * connection["ping_every_s"]:
        for name in ("silence_s", "ping_every_s"):
            connection[name] = usual[name]
        warnings.append(
            f"{path}: connection.silence_s must be at least twice connection.ping_every_s, or "
            "no connection lasts. The defaults of both are used."
        )
    sections = {name: cls(**values[name]) for name, cls in _SECTIONS.items()}
    return Config(**sections), warnings


def save_setting(
    section: str, name: str, value: float | int | bool | str, user_file: Path | None = None
) -> None:
    """Write one of the user's settings and leave the rest of the file as it is."""
    save_settings(section, {name: value}, user_file)


def save_settings(
    section: str, changes: dict[str, float | int | bool | str], user_file: Path | None = None
) -> None:
    save({section: changes}, user_file)


def save(
    changes: dict[str, dict[str, float | int | bool | str]], user_file: Path | None = None
) -> None:
    """Write settings of any sections together: all of them, or none if one is wrong or if
    the file can't be written."""
    path = data_dir() / FILE_NAME if user_file is None else user_file
    values = _checked_defaults(tomllib.loads(DEFAULTS_PATH.read_text(encoding="utf-8")))
    for section, some in changes.items():
        for name, value in some.items():
            if section not in values or name not in values[section]:
                raise ConfigError(f"{section}.{name} is not a setting")
            problem = _problem(section, name, value, values[section][name])
            if problem:
                raise ConfigError(f"{section}.{name} {problem}")
    try:
        document = tomlkit.parse(path.read_text(encoding=_ENCODING))
    except FileNotFoundError:
        document = tomlkit.document()
    except (UnicodeDecodeError, tomlkit.exceptions.ParseError):
        # Never overwrite a file the user broke while editing it by hand.
        path.replace(_free_name(path))
        document = tomlkit.document()
    for section, some in changes.items():
        if not isinstance(document.get(section), dict):
            document[section] = tomlkit.table()
        for name, value in some.items():
            document[section][name] = value
    path.parent.mkdir(parents=True, exist_ok=True)
    unfinished = path.with_suffix(".tmp")
    unfinished.write_text(tomlkit.dumps(document), encoding="utf-8")
    unfinished.replace(path)


def _free_name(path: Path) -> Path:
    """For a broken file. One that was put aside earlier stays as well."""
    names = (
        path.with_suffix(f".broken{n}.toml") for n in itertools.chain([""], itertools.count(2))
    )
    return next(name for name in names if not name.exists())


def problem(section: str, name: str, value: object, factor: float = 1.0) -> str | None:
    """What is wrong with a value for this setting, or None. A window that shows the value
    times `factor` gets the limits in the same form."""
    defaults = _checked_defaults(tomllib.loads(DEFAULTS_PATH.read_text(encoding="utf-8")))
    return _problem(section, name, value, defaults[section][name], factor)


def _read_user_file(path: Path, warnings: list[str]) -> dict:
    try:
        return tomllib.loads(path.read_text(encoding=_ENCODING))
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        warnings.append(
            f"{path} can't be read ({error}). The defaults are used. The next change in Settings "
            f"starts a new file and keeps this one as {_free_name(path).name}."
        )
        return {}


def _checked_defaults(defaults: dict) -> dict[str, dict]:
    if set(defaults) != set(_SECTIONS):
        raise ConfigError(f"{DEFAULTS_PATH} must have exactly the sections {sorted(_SECTIONS)}")
    for section, cls in _SECTIONS.items():
        expected = {field.name for field in fields(cls)}
        if set(defaults[section]) != expected:
            raise ConfigError(f"{DEFAULTS_PATH}: [{section}] must set exactly {sorted(expected)}")
        for name, value in defaults[section].items():
            problem = _problem(section, name, value, value)
            if problem:
                raise ConfigError(f"{DEFAULTS_PATH}: {section}.{name} {problem}")
    return defaults


def _problem(
    section: str, name: str, value: object, default: object, factor: float = 1.0
) -> str | None:
    """What is wrong with a value, or None."""
    if isinstance(default, bool) or isinstance(value, bool):
        right_type = isinstance(default, bool) and isinstance(value, bool)
    elif isinstance(default, float):
        right_type = isinstance(value, int | float)
    else:
        right_type = isinstance(value, type(default))
    if not right_type:
        kinds = {bool: "true or false", str: "text in quotes", int: "a whole number"}
        return f"must be {kinds.get(type(default), 'a number')}, not {value!r}"
    limits = _LIMITS.get((section, name))
    if limits and not (math.isfinite(value) and limits[0] <= value <= limits[1]):
        low, high = (f"{limit * factor:g}" for limit in limits)
        return f"must be from {low} to {high}, not {value * factor:g}"
    if (section, name) in _COLOURS and not _COLOUR.fullmatch(value):
        return f'must be a colour such as "#8796FF", not {value!r}'
    if (section, name) == ("png", "folder") and not Path(os.path.expandvars(value)).is_absolute():
        return f"must be the whole path of a folder, such as 'C:\\Pictures', not {value!r}"
    if section == "hotkeys" and value and not _HOTKEY.fullmatch(value):
        return f'must be a hotkey such as "Ctrl+Alt+Shift+H", or "" for none, not {value!r}'
    return None
