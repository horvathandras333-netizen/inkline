"""`--log-messages FILE`: one line of JSON for each message, for tests.

HELLO and PAIR_RESULT, which hold a token, never get here, and a field that
`repr` leaves out is left out here too.
"""

from __future__ import annotations

import json
import time
from dataclasses import fields
from pathlib import Path

from inkline.protocol import Message, Samples


class MessageLog:
    def __init__(self, path: Path) -> None:
        self._file = path.open("a", encoding="utf-8", buffering=1)

    def __call__(self, sender: str, message: Message) -> None:
        line = {"at_ns": time.perf_counter_ns(), "from": sender, "message": type(message).__name__}
        for field in fields(message):
            if field.repr:
                line[field.name] = _readable(field.name, getattr(message, field.name))
        if isinstance(message, Samples):
            line["samples"] = len(message.samples)
        self._file.write(json.dumps(line) + "\n")


def _readable(name: str, value: object) -> object:
    """IDs as in the golden files, and an unknown message as hexadecimal bytes."""
    if name.endswith("_id") and isinstance(value, int) and name != "ping_id":
        return hex(value)
    if name == "stroke_ids":
        return [hex(i) for i in value]
    if name == "states":
        return [[hex(i), *rest] for i, *rest in value]
    return value.hex() if isinstance(value, bytes) else value
