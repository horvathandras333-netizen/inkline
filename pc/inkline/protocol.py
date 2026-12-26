"""Inkline's wire format, as PROTOCOL.md defines it.

`encode` turns a message into the bytes of one WebSocket frame, `decode` turns
them back. The phone's twin is `protocol/Protocol.kt`; both are tested against
`fixtures/messages/`.
"""

from __future__ import annotations

import math
import struct
from collections.abc import Callable
from dataclasses import dataclass, field, fields
from enum import IntEnum
from functools import partial
from typing import ClassVar, NamedTuple

PROTOCOL_VERSION = 1
DEFAULT_PORT = 47_800
MAX_SAMPLES = 256
MAX_ERASED = 256
MAX_STATES = 1024
MAX_TEXT_BYTES = 64
MAX_MESSAGE_BYTES = 65536

STROKE_GHOST = 0x01
SAMPLES_QUEUED = 0x01
HOVER_ERASING = 0x01
SAMPLE_PEN_DOWN = 0x01
SAMPLE_PEN_UP = 0x02
SAMPLE_SIDE_BUTTON = 0x04


class ProtocolError(ValueError):
    """A frame that breaks PROTOCOL.md. The message says how."""


class Sample(NamedTuple):
    t_ns: int
    x: float
    y: float
    pressure: float
    tilt: float
    orientation: float
    flags: int = 0


class Colour(NamedTuple):
    red: int
    green: int
    blue: int
    alpha: int = 255


@dataclass(frozen=True, slots=True)
class StrokeBegin:
    TYPE: ClassVar[int] = 0x01
    seq: int
    stroke_id: int
    flags: int
    colour: Colour
    min_width: float
    max_width: float
    pressure_curve: float
    min_cutoff_hz: float
    beta: float
    d_cutoff_hz: float


@dataclass(frozen=True, slots=True)
class Samples:
    TYPE: ClassVar[int] = 0x02
    seq: int
    stroke_id: int
    flags: int
    samples: tuple[Sample, ...]


@dataclass(frozen=True, slots=True)
class StrokeEnd:
    TYPE: ClassVar[int] = 0x03
    seq: int
    stroke_id: int
    sample_count: int
    t_ns: int


@dataclass(frozen=True, slots=True)
class Hover:
    TYPE: ClassVar[int] = 0x04
    t_ns: int
    x: float
    y: float
    flags: int


@dataclass(frozen=True, slots=True)
class HoverExit:
    TYPE: ClassVar[int] = 0x05
    t_ns: int


@dataclass(frozen=True, slots=True)
class Erase:
    TYPE: ClassVar[int] = 0x20
    seq: int
    action_id: int
    stroke_ids: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class Undo:
    TYPE: ClassVar[int] = 0x21
    LAYOUT: ClassVar[str] = "u32 u64 u32"
    seq: int
    action_id: int
    revision: int


@dataclass(frozen=True, slots=True)
class Redo:
    TYPE: ClassVar[int] = 0x22
    LAYOUT: ClassVar[str] = "u32 u64 u32"
    seq: int
    action_id: int
    revision: int


@dataclass(frozen=True, slots=True)
class Clear:
    TYPE: ClassVar[int] = 0x23
    seq: int
    action_id: int
    stroke_ids: tuple[int, ...]


class ActionState(NamedTuple):
    action_id: int
    revision: int
    undone: bool


@dataclass(frozen=True, slots=True)
class ActionStates:
    TYPE: ClassVar[int] = 0x24
    states: tuple[ActionState, ...]


# --- Tools and state (section 9)


class Mode(IntEnum):
    OVERLAY = 0
    BOARD = 1


class SaveStep(IntEnum):
    PLEASE = 0
    SAVED = 1
    FAILED = 2


@dataclass(frozen=True, slots=True)
class ToolState:
    TYPE: ClassVar[int] = 0x40
    LAYOUT: ClassVar[str] = "u8 colour"
    size: int
    colour: Colour


@dataclass(frozen=True, slots=True)
class Ghost:
    TYPE: ClassVar[int] = 0x41
    LAYOUT: ClassVar[str] = "flag"
    on: bool


@dataclass(frozen=True, slots=True)
class SetMode:
    TYPE: ClassVar[int] = 0x42
    LAYOUT: ClassVar[str] = "u8"
    mode: int


@dataclass(frozen=True, slots=True)
class ShowOverlay:
    TYPE: ClassVar[int] = 0x43
    LAYOUT: ClassVar[str] = "flag"
    shown: bool


@dataclass(frozen=True, slots=True)
class SavePng:
    TYPE: ClassVar[int] = 0x44
    LAYOUT: ClassVar[str] = "u8"
    step: int


@dataclass(frozen=True, slots=True)
class Hud:
    TYPE: ClassVar[int] = 0x45
    LAYOUT: ClassVar[str] = "flag"
    on: bool


@dataclass(frozen=True, slots=True)
class Target:
    TYPE: ClassVar[int] = 0x46
    LAYOUT: ClassVar[str] = "f32"
    aspect: float


@dataclass(frozen=True, slots=True)
class State:
    TYPE: ClassVar[int] = 0x47
    LAYOUT: ClassVar[str] = "u8 flag flag flag f32 f32 f32 f32 f32 f32 f32 f32 f32"
    mode: int
    overlay_shown: bool
    ghost: bool
    hud: bool
    ghost_seconds: float
    max_width_small: float
    max_width_medium: float
    max_width_large: float
    min_width_ratio: float
    pressure_curve: float
    min_cutoff_hz: float
    beta: float
    d_cutoff_hz: float


# --- The connection (section 10)


@dataclass(frozen=True, slots=True)
class Hello:
    TYPE: ClassVar[int] = 0x60
    LAYOUT: ClassVar[str] = "u16 hex16 hex32 u64 text"
    version: int
    phone_id: str
    token: str = field(repr=False)
    drawing_id: int
    name: str


@dataclass(frozen=True, slots=True)
class Welcome:
    TYPE: ClassVar[int] = 0x61
    LAYOUT: ClassVar[str] = "u16 flag u32 text"
    version: int
    known: bool
    last_seq: int
    name: str


class Reason(IntEnum):
    NOT_PAIRED = 1
    VERSION = 2
    REPLACED = 3
    PAIRING_CLOSED = 4
    PAIRING_BUSY = 5
    PAIRING_FAILED = 6
    PAIRING_DENIED = 7
    TOO_MANY_CODES = 8


@dataclass(frozen=True, slots=True)
class Refused:
    TYPE: ClassVar[int] = 0x62
    LAYOUT: ClassVar[str] = "u8 u16"
    reason: int
    version: int = PROTOCOL_VERSION


@dataclass(frozen=True, slots=True)
class Ack:
    TYPE: ClassVar[int] = 0x63
    LAYOUT: ClassVar[str] = "u32"
    seq: int


@dataclass(frozen=True, slots=True)
class Ping:
    TYPE: ClassVar[int] = 0x64
    LAYOUT: ClassVar[str] = "u32 i64"
    ping_id: int
    sent_ns: int


@dataclass(frozen=True, slots=True)
class Pong:
    TYPE: ClassVar[int] = 0x65
    LAYOUT: ClassVar[str] = "u32 i64 i64 i64"
    ping_id: int
    sent_ns: int
    received_ns: int
    answered_ns: int


@dataclass(frozen=True, slots=True)
class Stats:
    TYPE: ClassVar[int] = 0x66
    LAYOUT: ClassVar[str] = "u32 f32 f32 f32 f32 f32"
    count: int
    request_p50: float
    request_p95: float
    paint_p50: float
    paint_p95: float
    clock_error: float


# --- Pairing (section 11)


@dataclass(frozen=True, slots=True)
class PairStart:
    TYPE: ClassVar[int] = 0x80
    LAYOUT: ClassVar[str] = "u16 hex16 hex32 text"
    version: int
    phone_id: str
    commit: str
    name: str


@dataclass(frozen=True, slots=True)
class PairNonce:
    TYPE: ClassVar[int] = 0x81
    LAYOUT: ClassVar[str] = "hex16"
    nonce: str


@dataclass(frozen=True, slots=True)
class PairReveal:
    TYPE: ClassVar[int] = 0x82
    LAYOUT: ClassVar[str] = "hex16"
    nonce: str


@dataclass(frozen=True, slots=True)
class PairConfirm:
    TYPE: ClassVar[int] = 0x83
    LAYOUT: ClassVar[str] = ""


@dataclass(frozen=True, slots=True)
class PairResult:
    TYPE: ClassVar[int] = 0x84
    LAYOUT: ClassVar[str] = "hex32 text"
    token: str = field(repr=False)
    name: str


@dataclass(frozen=True, slots=True)
class Unknown:
    """A type this version doesn't know. The receiver skips it."""

    type: int
    data: bytes


# These are packed by their LAYOUT, whose words are the types of PROTOCOL.md 2.
_PLAIN = (
    *(Undo, Redo, ToolState, Ghost, SetMode, ShowOverlay, SavePng, Hud, Target, State),
    *(Hello, Welcome, Refused, Ack, Ping, Pong, Stats),
    *(PairStart, PairNonce, PairReveal, PairConfirm, PairResult),
)
Action = Erase | Undo | Redo | Clear
Ink = StrokeBegin | Samples | StrokeEnd
Request = Ghost | SetMode | ShowOverlay | Hud
Message = (
    Ink | Hover | HoverExit | Action | ActionStates | Request | ToolState | SavePng | Target | State
    | Hello | Welcome | Refused | Ack | Ping | Pong | Stats
    | PairStart | PairNonce | PairReveal | PairConfirm | PairResult | Unknown
)  # fmt: skip

_STROKE_BEGIN = struct.Struct("<BIQB4B6f")
_SAMPLES_HEAD = struct.Struct("<BIBQH")
_SAMPLE = struct.Struct("<q5fB")
_STROKE_END = struct.Struct("<BIQIq")
_HOVER = struct.Struct("<Bq2fB")
_HOVER_EXIT = struct.Struct("<Bq")
_ERASE_HEAD = struct.Struct("<BIQH")
_STATES_HEAD = struct.Struct("<BH")
_STATE = struct.Struct("<QIB")


def encode(message: Message) -> bytes:
    """The bytes of one frame. Raises ProtocolError if a value can't be sent."""
    if isinstance(message, Unknown):
        return message.data
    encoder, _ = _CODECS[message.TYPE]
    try:
        data = encoder(message)
    except (struct.error, OverflowError, ValueError) as error:
        raise ProtocolError(
            f"{type(message).__name__} has a value out of range: {error}"
        ) from error
    decode(data)  # Only here are the numbers what the receiver gets: a tiny width is 0 as f32.
    return data


def decode(data: bytes) -> Message:
    """One frame. Raises ProtocolError if it is malformed."""
    if not data:
        raise ProtocolError("empty frame")
    codec = _CODECS.get(data[0])
    if codec is None:
        return Unknown(data[0], bytes(data))
    message = codec[1](data)
    _validate(message)
    return message


def _unpack(layout: struct.Struct, data: bytes) -> tuple:
    if len(data) != layout.size:
        raise ProtocolError(f"type 0x{data[0]:02x} needs {layout.size} bytes, got {len(data)}")
    return layout.unpack(data)


def _unpack_list(head: struct.Struct, item_size: int, limit: int, data: bytes) -> tuple:
    """The head of a message that ends in a list. The count is the last field."""
    if len(data) < head.size:
        raise ProtocolError(f"type 0x{data[0]:02x} is cut off after {len(data)} bytes")
    fields = head.unpack_from(data)
    count = fields[-1]
    if count > limit:
        raise ProtocolError(f"type 0x{data[0]:02x} has {count} items, the limit is {limit}")
    expected = head.size + count * item_size
    if len(data) != expected:
        raise ProtocolError(f"type 0x{data[0]:02x} needs {expected} bytes, got {len(data)}")
    return fields


def _encode_begin(m: StrokeBegin) -> bytes:
    return _STROKE_BEGIN.pack(
        m.TYPE, m.seq, m.stroke_id, m.flags, *m.colour,
        m.min_width, m.max_width, m.pressure_curve, m.min_cutoff_hz, m.beta, m.d_cutoff_hz,
    )  # fmt: skip


def _decode_begin(data: bytes) -> StrokeBegin:
    _, seq, stroke_id, flags, red, green, blue, alpha, *numbers = _unpack(_STROKE_BEGIN, data)
    return StrokeBegin(seq, stroke_id, flags, Colour(red, green, blue, alpha), *numbers)


def _encode_samples(m: Samples) -> bytes:
    head = _SAMPLES_HEAD.pack(m.TYPE, m.seq, m.flags, m.stroke_id, len(m.samples))
    return head + b"".join([_SAMPLE.pack(*sample) for sample in m.samples])


def _decode_samples(data: bytes) -> Samples:
    _, seq, flags, stroke_id, _ = _unpack_list(_SAMPLES_HEAD, _SAMPLE.size, MAX_SAMPLES, data)
    body = memoryview(data)[_SAMPLES_HEAD.size :]
    return Samples(seq, stroke_id, flags, tuple(map(Sample._make, _SAMPLE.iter_unpack(body))))


def _encode_end(m: StrokeEnd) -> bytes:
    return _STROKE_END.pack(m.TYPE, m.seq, m.stroke_id, m.sample_count, m.t_ns)


def _decode_end(data: bytes) -> StrokeEnd:
    return StrokeEnd(*_unpack(_STROKE_END, data)[1:])


def _encode_hover(m: Hover) -> bytes:
    return _HOVER.pack(m.TYPE, m.t_ns, m.x, m.y, m.flags)


def _decode_hover(data: bytes) -> Hover:
    return Hover(*_unpack(_HOVER, data)[1:])


def _encode_hover_exit(m: HoverExit) -> bytes:
    return _HOVER_EXIT.pack(m.TYPE, m.t_ns)


def _decode_hover_exit(data: bytes) -> HoverExit:
    return HoverExit(*_unpack(_HOVER_EXIT, data)[1:])


def _encode_ids(m: Erase | Clear) -> bytes:
    head = _ERASE_HEAD.pack(m.TYPE, m.seq, m.action_id, len(m.stroke_ids))
    return head + struct.pack(f"<{len(m.stroke_ids)}Q", *m.stroke_ids)


def _decode_ids(kind: type, data: bytes) -> Erase | Clear:
    _, seq, action_id, count = _unpack_list(_ERASE_HEAD, 8, MAX_ERASED, data)
    return kind(seq, action_id, struct.unpack_from(f"<{count}Q", data, _ERASE_HEAD.size))


def _encode_states(m: ActionStates) -> bytes:
    head = _STATES_HEAD.pack(m.TYPE, len(m.states))
    return head + b"".join([_STATE.pack(*state) for state in m.states])


def _decode_states(data: bytes) -> ActionStates:
    _unpack_list(_STATES_HEAD, _STATE.size, MAX_STATES, data)
    rows = _STATE.iter_unpack(memoryview(data)[_STATES_HEAD.size :])
    return ActionStates(tuple(ActionState(i, revision, _flag(f)) for i, revision, f in rows))


def _flag(value: int) -> bool:
    if value > 1:
        raise ProtocolError(f"a flag is {value}, not 0 or 1")
    return bool(value)


def _hex(value: str, size: int) -> bytes:
    data = bytes.fromhex(value)
    if data.hex() != value or len(data) != size:
        raise ProtocolError(f"not {size} bytes in lowercase hexadecimal")
    return data


def _text(value: str) -> bytes:
    data = value.encode()
    if len(data) > MAX_TEXT_BYTES:
        raise ProtocolError(f"a text of {len(data)} bytes, the limit is {MAX_TEXT_BYTES}")
    return bytes([len(data)]) + data


class _Kind(NamedTuple):
    code: str
    to_wire: Callable
    from_wire: Callable


def _same(value):
    return value


_KINDS = {
    **{
        name: _Kind(code, _same, _same)
        for name, code in {"u8": "B", "u16": "H", "u32": "I", "u64": "Q"}.items()
    },
    "i64": _Kind("q", _same, _same),
    "f32": _Kind("f", _same, _same),
    "flag": _Kind("B", _same, _flag),
    "colour": _Kind("4s", bytes, lambda data: Colour(*data)),
    "hex16": _Kind("16s", lambda value: _hex(value, 16), bytes.hex),
    "hex32": _Kind("32s", lambda value: _hex(value, 32), bytes.hex),
}


def _plain_codec(kind: type) -> tuple[Callable, Callable]:
    """Encoder and decoder of a message whose fields simply follow each other."""
    names = [field.name for field in fields(kind)]
    words = kind.LAYOUT.split()
    has_text = words[-1:] == ["text"]
    kinds = [_KINDS[word] for word in (words[:-1] if has_text else words)]
    layout = struct.Struct("<B" + "".join(k.code for k in kinds))

    def encoder(message) -> bytes:
        values = [getattr(message, name) for name in names]
        parts = [k.to_wire(value) for k, value in zip(kinds, values, strict=False)]
        data = layout.pack(kind.TYPE, *parts)
        return data + _text(values[-1]) if has_text else data

    def decoder(data: bytes):
        if has_text:
            _, *parts, _ = _unpack_list(text_layout, 1, MAX_TEXT_BYTES, data)
        else:
            _, *parts = _unpack(layout, data)
        values = [k.from_wire(part) for k, part in zip(kinds, parts, strict=True)]
        if has_text:
            try:
                values.append(data[text_layout.size :].decode())
            except UnicodeDecodeError as error:
                raise ProtocolError("a text is not UTF-8") from error
        return kind(*values)

    text_layout = struct.Struct(layout.format + "B")
    return encoder, decoder


_CODECS: dict[int, tuple[Callable, Callable]] = {
    StrokeBegin.TYPE: (_encode_begin, _decode_begin),
    Samples.TYPE: (_encode_samples, _decode_samples),
    StrokeEnd.TYPE: (_encode_end, _decode_end),
    Hover.TYPE: (_encode_hover, _decode_hover),
    HoverExit.TYPE: (_encode_hover_exit, _decode_hover_exit),
    Erase.TYPE: (_encode_ids, partial(_decode_ids, Erase)),
    Clear.TYPE: (_encode_ids, partial(_decode_ids, Clear)),
    ActionStates.TYPE: (_encode_states, _decode_states),
    **{kind.TYPE: _plain_codec(kind) for kind in _PLAIN},
}
KNOWN_TYPES = frozenset(_CODECS)


def _validate(message: Message) -> None:
    """The value rules of PROTOCOL.md 3, as the receiver sees the numbers."""
    if isinstance(message, StrokeBegin):
        m = message
        _require_finite(
            m.min_width, m.max_width, m.pressure_curve, m.min_cutoff_hz, m.beta, m.d_cutoff_hz
        )
        if not 0.0 <= m.min_width <= m.max_width or m.max_width <= 0.0:
            raise ProtocolError(f"bad widths: minimum {m.min_width}, maximum {m.max_width}")
        if min(m.pressure_curve, m.min_cutoff_hz, m.d_cutoff_hz) <= 0.0 or m.beta < 0.0:
            raise ProtocolError("pressure curve and smoothing numbers must be above 0")
    elif isinstance(message, Samples):
        if len(message.samples) > MAX_SAMPLES:
            raise ProtocolError(f"{len(message.samples)} samples, the limit is {MAX_SAMPLES}")
        for s in message.samples:
            _require_finite(s.x, s.y, s.pressure, s.tilt, s.orientation)
    elif isinstance(message, Hover):
        _require_finite(message.x, message.y)
    elif isinstance(message, Undo | Redo):
        _require(message.revision > 0, "a revision starts at 1")
    elif isinstance(message, ToolState):
        _require(message.size <= 2, f"size {message.size} is not 0, 1 or 2")
    elif isinstance(message, SetMode):
        _require(message.mode in list(Mode), f"mode {message.mode} is not 0 or 1")
    elif isinstance(message, SavePng):
        _require(message.step in list(SaveStep), f"step {message.step} is not 0, 1 or 2")
    elif isinstance(message, Target):
        _require_finite(message.aspect)
        _require(message.aspect > 0, "the aspect must be above 0")
    elif isinstance(message, State):
        m = message
        widths = (m.max_width_small, m.max_width_medium, m.max_width_large)
        above = (*widths, m.pressure_curve, m.min_cutoff_hz, m.d_cutoff_hz)
        _require_finite(m.ghost_seconds, m.min_width_ratio, m.beta, *above)
        _require(m.mode in list(Mode), f"mode {m.mode} is not 0 or 1")
        _require(min(above) > 0, "widths, curve and cutoffs must be above 0")
        _require(m.ghost_seconds >= 0 and m.beta >= 0, "a number is below 0")
        _require(0 <= m.min_width_ratio <= 1, "the minimum width is a share, 0 to 1")
    elif isinstance(message, Stats):
        m = message
        _require_finite(m.request_p50, m.request_p95, m.paint_p50, m.paint_p95, m.clock_error)


def _require(good: bool, problem: str) -> None:
    if not good:
        raise ProtocolError(problem)


def _require_finite(*values: float) -> None:
    if not all(map(math.isfinite, values)):
        raise ProtocolError("a number is not finite")
