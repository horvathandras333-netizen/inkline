"""`.ink` recordings, as PROTOCOL.md section 6 defines them.

The phone writes them (`record/InkFile.kt`), the PC replays them.
"""

from __future__ import annotations

import math
import struct
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

from inkline.protocol import (
    MAX_MESSAGE_BYTES,
    PROTOCOL_VERSION,
    Message,
    ProtocolError,
    decode,
    encode,
)

MAGIC = b"INKL"
_HEADER = struct.Struct("<4sHHfqq")
_RECORD = struct.Struct("<Iq")


class InkFileError(ValueError):
    """The file can't be replayed at all. The message says why."""


class InkHeader(NamedTuple):
    aspect: float
    start_t_ns: int
    start_unix_ms: int
    version: int = PROTOCOL_VERSION


class InkRecord(NamedTuple):
    t_ns: int
    message: Message


@dataclass(frozen=True, slots=True)
class InkRecording:
    header: InkHeader
    records: tuple[InkRecord, ...]
    problem: str | None = None
    """Why reading stopped before the end of the file, or None if it didn't."""


def to_bytes(header: InkHeader, records: Iterable[InkRecord]) -> bytes:
    parts = [
        _HEADER.pack(
            MAGIC, header.version, 0, header.aspect, header.start_t_ns, header.start_unix_ms
        )
    ]
    for record in records:
        data = encode(record.message)
        parts += [_RECORD.pack(len(data), record.t_ns), data]
    return b"".join(parts)


def from_bytes(data: bytes) -> InkRecording:
    """Everything up to the first damaged or cut-off record."""
    if data[: len(MAGIC)] != MAGIC:
        raise InkFileError("This is not an Inkline recording.")
    if len(data) < _HEADER.size:
        raise InkFileError("This recording is cut off before its first stroke.")
    _, version, _, aspect, start_t_ns, start_unix_ms = _HEADER.unpack_from(data)
    if version > PROTOCOL_VERSION:
        raise InkFileError(
            f"This recording was made by a newer version of Inkline (format {version}, "
            f"this one reads up to {PROTOCOL_VERSION}). Update Inkline on this PC."
        )
    if not (math.isfinite(aspect) and aspect > 0.0):
        raise InkFileError("This recording has no valid screen shape.")

    records: list[InkRecord] = []
    problem = None
    offset = _HEADER.size
    while offset < len(data):
        if offset + _RECORD.size > len(data):
            problem = f"cut off at byte {offset}"
            break
        length, t_ns = _RECORD.unpack_from(data, offset)
        body = offset + _RECORD.size
        if not 0 < length <= MAX_MESSAGE_BYTES:
            problem = f"damaged at byte {offset}: a message of {length} bytes"
            break
        if body + length > len(data):
            problem = f"cut off at byte {offset}"
            break
        try:
            message = decode(data[body : body + length])
        except ProtocolError as error:
            problem = f"damaged at byte {offset}: {error}"
            break
        records.append(InkRecord(t_ns, message))
        offset = body + length
    header = InkHeader(aspect, start_t_ns, start_unix_ms, version)
    return InkRecording(header, tuple(records), problem)


def read(path: Path) -> InkRecording:
    return from_bytes(path.read_bytes())
