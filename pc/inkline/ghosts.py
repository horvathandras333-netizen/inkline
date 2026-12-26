"""Ghost ink: a stroke gets paler from the moment the pen is lifted, until it is gone.

Keeps `Document.left` up to date for every ghost stroke. It needs no
window, so that headless mode does the same. The caller asks for each step.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass

from inkline.document import Document
from inkline.protocol import SAMPLES_QUEUED, STROKE_GHOST, Message, Samples, StrokeEnd

NS_PER_S = 1e9
OTHER_CLOCK_NS = 1e9
"""The phone's clock begins again when the phone does. Late ink from further in the
future than this is from before that, so it is old. A wrong clock is off by far less."""
PcTime = Callable[[int], int | None]
"""The PC's time at a moment of the phone's clock. None while that isn't known yet."""


@dataclass(slots=True)
class _Fading:
    lifted: bool
    since_ns: int
    """On the phone's clock: when the pen was lifted. Before that, the newest sample."""
    from_ns: int
    """The same on the PC's clock. Until it can be told, when the message arrived."""
    late: bool
    """It was drawn while there was no connection, so it may be old."""
    to_pc_time: PcTime | None
    """None once `from_ns` is right."""


class Ghosts:
    def __init__(
        self, document: Document, seconds: float, now: Callable[[], int] = time.perf_counter_ns
    ) -> None:
        self._document = document
        self._lasts_ns = seconds * NS_PER_S
        self._now = now
        self._fading: dict[int, _Fading] = {}

    @property
    def fading(self) -> bool:
        """Whether `step` still has something to do."""
        return any(each.lifted for each in self._fading.values())

    def take_in(self, message: Message, to_pc_time: PcTime | None) -> bool:
        """Call it after each message that changed the document.

        True if the stroke went out of sight or came back, which the message
        itself doesn't say. Without `to_pc_time` the moment of arrival counts.
        """
        if not isinstance(message, Samples | StrokeEnd):
            return False
        stroke_id = message.stroke_id
        if not self._document.strokes[stroke_id].begin.flags & STROKE_GHOST:
            return False
        if isinstance(message, StrokeEnd):
            before = self._fading.get(stroke_id)
            lifted, late, since_ns = True, before is not None and before.late, message.t_ns
        elif not message.samples:
            return False
        elif message.flags & SAMPLES_QUEUED:
            lifted, late, since_ns = False, True, message.samples[-1].t_ns
        else:
            self._fading.pop(stroke_id, None)  # The pen is on the glass now.
            return self._set(stroke_id, 1.0)
        fading = _Fading(lifted, since_ns, self._now(), late, to_pc_time)
        self._fading[stroke_id] = fading
        return self._set(stroke_id, self._left(fading))

    def step(self) -> bool:
        """Bring every ghost stroke up to date. True if one came into sight."""
        came = False
        for stroke_id, fading in list(self._fading.items()):
            left = self._left(fading)
            came |= self._set(stroke_id, left) and left > 0.0
            if fading.lifted and self._now() - fading.from_ns >= self._lasts_ns:
                del self._fading[stroke_id]
                self._document.strokes[stroke_id].samples.clear()  # Nobody needs them again.
        return came

    def forget(self) -> None:
        """The document was emptied."""
        self._fading.clear()

    def _left(self, fading: _Fading) -> float:
        if fading.to_pc_time is not None:
            known = fading.to_pc_time(fading.since_ns)
            if known is not None:
                if fading.late and known > fading.from_ns + OTHER_CLOCK_NS:
                    known = fading.from_ns - self._lasts_ns
                fading.from_ns, fading.to_pc_time = min(known, fading.from_ns), None
            elif fading.late:
                return 0.0  # Not shown before it is clear how old it is.
        left = 1.0 - (self._now() - fading.from_ns) / self._lasts_ns
        if fading.lifted:
            return min(max(left, 0.0), 1.0)
        return 1.0 if left > 0.0 else 0.0

    def _set(self, stroke_id: int, left: float) -> bool:
        before = self._document.left.get(stroke_id, 1.0)
        self._document.left[stroke_id] = left
        return (before > 0.0) != (left > 0.0)
