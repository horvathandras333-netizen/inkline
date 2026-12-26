"""How long a pen sample takes to reach the screen (brief item 16).

Two figures for each sample, both from the moment the pen was there: until the
window was asked to repaint, which the targets in the brief are about, and
until that repaint was handed to Windows.
"""

from __future__ import annotations

import math
import time
from collections import deque
from collections.abc import Iterable
from typing import NamedTuple

NS_PER_MS = 1e6


class Figures(NamedTuple):
    count: int
    p50_ms: float
    p95_ms: float


class Latency:
    def __init__(self, samples: int) -> None:
        self._requested: deque[int] = deque(maxlen=samples)
        self._painted: deque[int] = deque(maxlen=samples)
        self._waiting: list[int] = []

    def repaint_requested(self, sampled_at_ns: Iterable[int | None]) -> None:
        """Call right after `update()`. Times are those of `time.perf_counter_ns`.

        None stands for a time that can't be told yet, and isn't counted.
        """
        now = time.perf_counter_ns()
        times = [at for at in sampled_at_ns if at is not None]
        self._requested.extend(now - at for at in times)
        self._waiting += times

    def repaint_done(self) -> None:
        if self._waiting:
            now = time.perf_counter_ns()
            self._painted.extend(now - at for at in self._waiting)
            self._waiting.clear()

    def clear(self) -> None:
        for times in (self._requested, self._painted, self._waiting):
            times.clear()

    def to_request(self) -> Figures | None:
        return figures(self._requested)

    def to_paint(self) -> Figures | None:
        return figures(self._painted)


def figures(times_ns: Iterable[int]) -> Figures | None:
    """The middle and the 95th percentile, or None without any times."""
    ordered = sorted(times_ns)
    if not ordered:
        return None

    def at(share: float) -> float:
        return ordered[max(math.ceil(share * len(ordered)) - 1, 0)] / NS_PER_MS

    return Figures(len(ordered), at(0.50), at(0.95))
