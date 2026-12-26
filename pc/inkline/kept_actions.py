"""What was undone or cleared on the PC, kept when Inkline ends.

The PC doesn't keep the drawing: the phone sends it again. But the phone can't know
what was cleared here while it was away, and would bring that ink back.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from pathlib import Path

from inkline.protocol import Message, decode, encode

log = logging.getLogger(__name__)
NAME = "kept-actions.json"


class KeptActions:
    """The messages that `Document.told_again` gives, with the ID of their drawing."""

    def __init__(self, folder: Path) -> None:
        self._file = folder / NAME

    def read(self) -> tuple[int, list[Message]]:
        """0 and nothing if there are none, or if the file is damaged."""
        try:
            kept = json.loads(self._file.read_text("utf-8"))
            messages = [decode(bytes.fromhex(each)) for each in kept["messages"]]
            return int(kept["drawing_id"], 16), messages
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError) as error:
            log.warning("what was cleared on this PC before can't be read: %s", error)
        return 0, []

    def write(self, drawing_id: int, messages: Sequence[Message]) -> None:
        kept = {
            "drawing_id": f"{drawing_id:016x}",
            "messages": [encode(each).hex() for each in messages],
        }
        unfinished = self._file.with_suffix(".tmp")
        try:
            unfinished.write_text(json.dumps(kept), "utf-8")
            unfinished.replace(self._file)
        except OSError as error:
            log.warning("what was cleared on this PC can't be kept: %s", error)
