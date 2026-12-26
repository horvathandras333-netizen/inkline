"""Draws strokes with QPainter. Needs no window and no QApplication."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence
from typing import NamedTuple

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen

from inkline.document import Document, Stroke
from inkline.protocol import Colour
from inkline.smoothing import CurvePoint, StrokeSmoother

# Neighbouring segments are stroked as one path while their width differs by
# less than this. One path has clean edges; overlapping round ends don't.
WIDTH_TOLERANCE_PX = 0.25


class Run(NamedTuple):
    """The points from `first` to `last`, drawn as one path of one width."""

    first: int
    last: int
    width_px: float


def curve_of(stroke: Stroke, aspect: float) -> list[CurvePoint]:
    """The line of a stroke. One that hasn't ended is drawn up to its newest sample.

    Smooths the whole stroke again. For a stroke that is still growing, keep one
    StrokeSmoother and add each message to it.
    """
    smoother = StrokeSmoother(stroke.begin, aspect)
    smoother.add(stroke.samples)
    if stroke.end is not None:
        smoother.finish()
    return smoother.points + smoother.tail()


def draw_curve(
    painter: QPainter,
    points: Sequence[CurvePoint],
    colour: QColor,
    height_px: float,
    runs: Iterable[Run] | None = None,
) -> None:
    """Draw a line on a target `height_px` high whose top left is the origin.

    All of it, or only the given runs of it.
    """
    if not points:
        return
    if len(points) == 1:
        radius = points[0].width * height_px / 2.0
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(colour)
        painter.drawEllipse(_to_pixels(points[0], height_px), radius, radius)
        return

    pen = QPen(colour)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    for run in runs_of(points, height_px) if runs is None else runs:
        if run.width_px > 0.0:  # Qt draws a pen of width 0 as a line one pixel wide.
            path = QPainterPath(_to_pixels(points[run.first], height_px))
            for index in range(run.first + 1, run.last + 1):
                path.lineTo(_to_pixels(points[index], height_px))
            pen.setWidthF(run.width_px)
            painter.strokePath(path, pen)


def runs_of(
    points: Sequence[CurvePoint], height_px: float, longest: int | None = None
) -> Iterator[Run]:
    """Split a line into runs of nearly equal width (PROTOCOL.md 7, "Painting").

    With `longest`, a run also ends after that many pieces. Where a line crosses
    or touches itself its edges are then a shade heavier than as one path.
    """
    index, last = 0, len(points) - 1
    while index < last:
        first = index
        first_width = _segment_width(points, first, height_px)
        total = 0.0
        while index < last:
            width = _segment_width(points, index, height_px)
            if abs(width - first_width) > WIDTH_TOLERANCE_PX or index - first == longest:
                break
            total += width
            index += 1
        yield Run(first, index, total / (index - first))


def draw_stroke(
    painter: QPainter,
    curve: Sequence[CurvePoint],
    colour: Colour,
    width_px: int,
    height_px: int,
    left: float = 1.0,
) -> None:
    """Draw a whole stroke in its own colour, see-through ones evenly.

    `left` is how much of its strength ghost ink still has.
    """
    if colour.alpha == 255 and left == 1.0:
        draw_curve(painter, curve, QColor(*colour), height_px)
    else:
        painter.setOpacity(colour.alpha / 255.0 * left)
        painter.drawImage(0, 0, _opaque_layer(curve, colour, width_px, height_px))
        painter.setOpacity(1.0)


def render(
    document: Document, width_px: int, height_px: int, background: QColor | None = None
) -> QImage:
    """The visible drawing as an image, on `background` or transparent."""
    image = blank_image(width_px, height_px, background)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    for stroke in document.visible():
        curve = curve_of(stroke, width_px / height_px)
        left = document.left.get(stroke.begin.stroke_id, 1.0)
        draw_stroke(painter, curve, stroke.begin.colour, width_px, height_px, left)
    painter.end()
    return image


def _opaque_layer(
    curve: Sequence[CurvePoint], colour: Colour, width_px: int, height_px: int
) -> QImage:
    """A see-through stroke is drawn solid first, so that it doesn't darken itself."""
    layer = blank_image(width_px, height_px, None)
    painter = QPainter(layer)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    draw_curve(painter, curve, QColor(*colour[:3]), height_px)
    painter.end()
    return layer


def blank_image(width_px: int, height_px: int, background: QColor | None) -> QImage:
    image = QImage(width_px, height_px, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent if background is None else background)
    return image


def _to_pixels(point: CurvePoint, height_px: float) -> QPointF:
    return QPointF(point.x * height_px, point.y * height_px)


def _segment_width(points: Sequence[CurvePoint], index: int, height_px: float) -> float:
    return (points[index].width + points[index + 1].width) / 2.0 * height_px
