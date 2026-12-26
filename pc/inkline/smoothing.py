"""Raw pen samples in, drawable curve points out.

PROTOCOL.md section 7 is the definition. The phone runs the same steps in
`ink/Smoothing.kt`, and both are tested against `fixtures/smoothing/`.

All lengths are in target heights: x is multiplied by the aspect ratio, y is
used as it is. A width of 0.01 is one hundredth of the target's height.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from typing import NamedTuple

from inkline.protocol import Sample, StrokeBegin

# Part of the protocol (PROTOCOL.md 7), not settings: a different value on one
# side would make the phone and the PC draw different lines.
MIN_DT_S = 1e-4
MIN_STEP = 2e-4
CURVE_STEP = 2e-3
MAX_SUBDIVISIONS = 32

_TWO_PI = 2.0 * math.pi


class CurvePoint(NamedTuple):
    """A point of the finished line, in target heights."""

    x: float
    y: float
    width: float


class _OneEuro:
    """One-euro filter for a vector whose axes share one cutoff frequency."""

    def __init__(self, min_cutoff_hz: float, beta: float, d_cutoff_hz: float) -> None:
        self._min_cutoff = min_cutoff_hz
        self._beta = beta
        self._d_cutoff = d_cutoff_hz
        self._raw: tuple[float, ...] | None = None
        self._speed: tuple[float, ...] = ()
        self._value: tuple[float, ...] = ()

    def step(self, dt: float, raw: tuple[float, ...]) -> tuple[float, ...]:
        if self._raw is None:
            self._speed = tuple(0.0 for _ in raw)
            self._value = raw
        else:
            blend = _alpha(dt, self._d_cutoff)
            self._speed = tuple(
                s + blend * ((r - p) / dt - s)
                for s, r, p in zip(self._speed, raw, self._raw, strict=True)
            )
            magnitude = math.sqrt(sum(s * s for s in self._speed))
            blend = _alpha(dt, self._min_cutoff + self._beta * magnitude)
            self._value = tuple(v + blend * (r - v) for v, r in zip(self._value, raw, strict=True))
        self._raw = raw
        return self._value


def _alpha(dt: float, cutoff_hz: float) -> float:
    return dt / (dt + 1.0 / (_TWO_PI * cutoff_hz))


class StrokeSmoother:
    """Turns the samples of one stroke into curve points, as they arrive.

    `points` only ever grows, and what is in it never changes again, so a
    front buffer can draw it at once. `tail()` is the rest of the line up to
    the newest sample, which the next sample may still change.
    """

    def __init__(self, begin: StrokeBegin, aspect: float) -> None:
        self._aspect = aspect
        self._min_width = begin.min_width
        self._max_width = begin.max_width
        self._curve = begin.pressure_curve
        filter_args = (begin.min_cutoff_hz, begin.beta, begin.d_cutoff_hz)
        self._position = _OneEuro(*filter_args)
        self._pressure = _OneEuro(*filter_args)
        self._last: Sample | None = None
        self._knots: list[CurvePoint] = []
        self._finished = False
        self.points: list[CurvePoint] = []

    def add(self, samples: Iterable[Sample]) -> None:
        for sample in samples:
            dt = MIN_DT_S
            if self._last is not None:
                dt = max((sample.t_ns - self._last.t_ns) * 1e-9, MIN_DT_S)
            x, y = self._position.step(dt, (sample.x * self._aspect, sample.y))
            (pressure,) = self._pressure.step(dt, (sample.pressure,))
            self._last = sample
            self._add_knot(CurvePoint(x, y, self._width(pressure)))

    def finish(self) -> None:
        """End the line at the last raw sample. Calling it again does nothing."""
        if self._finished or self._last is None:
            self._finished = True
            return
        self._add_knot(self._end_knot())
        self.points.extend(self._open_segments(self._knots))
        self._finished = True

    def tail(self) -> list[CurvePoint]:
        """Points after `points` that may still change. Empty once finished."""
        return [] if self._finished else self._open_segments(self._knots)

    def _width(self, pressure: float) -> float:
        clamped = min(max(pressure, 0.0), 1.0)
        return self._min_width + (self._max_width - self._min_width) * clamped**self._curve

    def _end_knot(self) -> CurvePoint:
        assert self._last is not None
        return CurvePoint(self._last.x * self._aspect, self._last.y, self._knots[-1].width)

    def _add_knot(self, knot: CurvePoint) -> None:
        knots = self._knots
        if knots and _distance(knots[-1], knot) < MIN_STEP:
            knots[-1] = knots[-1]._replace(width=max(knots[-1].width, knot.width))
            return
        knots.append(knot)
        count = len(knots)
        if count >= 3:
            # The segment that ends at the last knot but one has all four of
            # its control knots now, so it is final.
            first = count - 3
            if first == 0:
                self.points.append(knots[0])
            self.points.extend(_segment(knots, first))

    def _open_segments(self, knots: list[CurvePoint]) -> list[CurvePoint]:
        if not knots:
            return []
        if len(knots) == 1:
            return [knots[0]]
        opening = [knots[0]] if len(knots) == 2 else []
        return opening + _segment(knots, len(knots) - 2)


def _distance(a: CurvePoint, b: CurvePoint) -> float:
    dx, dy = b.x - a.x, b.y - a.y
    return math.sqrt(dx * dx + dy * dy)


def _segment(knots: list[CurvePoint], index: int) -> list[CurvePoint]:
    """Centripetal Catmull-Rom from knot `index` to the next, without its start."""
    p1, p2 = knots[index], knots[index + 1]
    if index > 0:
        p0 = knots[index - 1]
    else:
        p0 = CurvePoint(2.0 * p1.x - p2.x, 2.0 * p1.y - p2.y, p1.width)
    if index + 2 < len(knots):
        p3 = knots[index + 2]
    else:
        p3 = CurvePoint(2.0 * p2.x - p1.x, 2.0 * p2.y - p1.y, p2.width)

    chord = _distance(p1, p2)
    d0, d1, d2 = math.sqrt(_distance(p0, p1)), math.sqrt(chord), math.sqrt(_distance(p2, p3))
    count = min(max(math.ceil(chord / CURVE_STEP), 1), MAX_SUBDIVISIONS)

    ax, bx, cx, dx = _cubic(p0.x, p1.x, p2.x, p3.x, d0, d1, d2)
    ay, by, cy, dy = _cubic(p0.y, p1.y, p2.y, p3.y, d0, d1, d2)
    out = []
    for i in range(1, count):
        u = i / count
        out.append(
            CurvePoint(
                ((ax * u + bx) * u + cx) * u + dx,
                ((ay * u + by) * u + cy) * u + dy,
                p1.width + (p2.width - p1.width) * u,
            )
        )
    out.append(p2)
    return out


def _cubic(
    v0: float, v1: float, v2: float, v3: float, d0: float, d1: float, d2: float
) -> tuple[float, float, float, float]:
    m1 = d1 * ((v1 - v0) / d0 - (v2 - v0) / (d0 + d1) + (v2 - v1) / d1)
    m2 = d1 * ((v2 - v1) / d1 - (v3 - v1) / (d1 + d2) + (v3 - v2) / d2)
    return 2.0 * v1 - 2.0 * v2 + m1 + m2, -3.0 * v1 + 3.0 * v2 - 2.0 * m1 - m2, m1, v1


def smooth(begin: StrokeBegin, samples: Iterable[Sample], aspect: float) -> list[CurvePoint]:
    """The finished line of a whole stroke."""
    smoother = StrokeSmoother(begin, aspect)
    smoother.add(samples)
    smoother.finish()
    return smoother.points
