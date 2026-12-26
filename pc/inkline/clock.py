"""How far apart the phone's clock and the PC's are (PROTOCOL.md 10.4)."""

from __future__ import annotations

from collections import deque
from typing import NamedTuple


class _Answer(NamedTuple):
    at_ns: int
    round_trip_ns: int
    offset_ns: int


class Clock:
    """Times of the PC are those of `time.perf_counter_ns`, handed in by the caller."""

    def __init__(self, window_s: float) -> None:
        self._window_ns = round(window_s * 1e9)
        self._answers: deque[_Answer] = deque()
        self._best: _Answer | None = None

    def answered(self, sent_ns: int, received_ns: int, answered_ns: int, now_ns: int) -> None:
        """A PONG arrived."""
        round_trip = (now_ns - sent_ns) - (answered_ns - received_ns)
        if round_trip < 0 or answered_ns < received_ns:
            return  # The phone's clock was read wrongly.
        offset = ((received_ns - sent_ns) + (answered_ns - now_ns)) // 2
        self._answers.append(_Answer(now_ns, round_trip, offset))
        while self._answers[0].at_ns < now_ns - self._window_ns:
            self._answers.popleft()
        self._best = min(self._answers, key=lambda answer: answer.round_trip_ns)

    @property
    def is_set(self) -> bool:
        return self._best is not None

    @property
    def error_ns(self) -> int:
        """The offset is wrong by at most this much. 0 before the first answer."""
        return self._best.round_trip_ns // 2 if self._best else 0

    def to_pc_if_set(self, phone_ns: int) -> int | None:
        return self.to_pc(phone_ns) if self.is_set else None

    def to_pc(self, phone_ns: int) -> int:
        """The PC's time at a moment of the phone's clock."""
        return phone_ns - (self._best.offset_ns if self._best else 0)
