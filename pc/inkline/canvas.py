"""The drawing as pixels, kept up to date message by message.

Finished strokes are painted once into a picture and stay there. Only the
stroke under the pen is drawn again, and `changed` says which pixels to show
anew. Finished ghost ink changes all the time until it is gone, so each stroke
of it has its own small picture, above the finished strokes. The overlay and the
board each have one canvas for the same `Document`, at their own size. No window
is needed.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QImage, QPainter

from inkline.document import Document, Stroke
from inkline.protocol import STROKE_GHOST, Colour, Message, Sample, Samples, StrokeEnd
from inkline.renderer import Run, blank_image, curve_of, draw_curve, draw_stroke, runs_of
from inkline.smoothing import CurvePoint, StrokeSmoother

# Anti-aliasing reaches this far beyond the edge of a line.
EDGE_PX = 1
# Farther than this from the target nothing is worked out. Qt's rectangles hold no larger
# numbers than about 2,000 million.
FAR_PX = 10**8
# While a line is live, a run ends after this many pieces at the latest and is
# then painted for good. A message so costs the same however long the line is.
LIVE_RUN = 64
# A finished line with more points than this keeps its short runs. One path with
# thousands of points takes long to fill: over a second for a scribble of 20 s.
LONG_LINE = 1500


@dataclass(slots=True)
class _Line:
    """A stroke that lies in the picture of finished strokes."""

    points: list[CurvePoint]
    bounds: QRect
    runs: list[tuple[Run, QRect]] | None = None
    """Of a long line: its runs, each with the pixels it can touch."""
    whole: bool = True
    """False if the stroke had not ended when its points were worked out."""


@dataclass(slots=True)
class _Ghost:
    """A stroke of ghost ink that is getting paler."""

    picture: QImage
    bounds: QRect
    left: float


class Canvas:
    def __init__(self, document: Document, width_px: int, height_px: int) -> None:
        self.document = document
        self.width_px = width_px
        self.height_px = height_px
        self.colour_of: Callable[[Colour], Colour] = lambda colour: colour
        """How a stroke's colour is shown here."""
        self._finished = blank_image(width_px, height_px, None)
        self._shown: list[int] = []
        """The strokes in `_finished`, bottom first."""
        self._lines: dict[int, _Line] = {}
        """Also those of hidden strokes, because an undo can bring them back."""
        self._ghosts: dict[int, _Ghost] = {}
        self._live: _LiveLine | None = None
        self._live_layer = blank_image(width_px, height_px, None)
        self._sync()

    @property
    def area(self) -> QRect:
        return QRect(0, 0, self.width_px, self.height_px)

    def resize(self, width_px: int, height_px: int) -> None:
        """Draw everything again for a target of another size."""
        if (width_px, height_px) == (self.width_px, self.height_px):
            return
        same_shape = width_px * self.height_px == height_px * self.width_px
        self.width_px, self.height_px = width_px, height_px
        self._finished = blank_image(width_px, height_px, None)
        self._live_layer = blank_image(width_px, height_px, None)
        self._shown, self._ghosts, self._live = [], {}, None
        if same_shape:  # Points are in target heights, so the lines are the same.
            for line in self._lines.values():
                line.bounds, line.runs = self._bounds(line.points), None
        else:
            self._lines.clear()
        self._sync()

    def changed(self, message: Message) -> QRect:
        """Take in a message that `document.apply` said changed something.

        Returns the pixels that look different now. Call it once for each such
        message, in the same order.
        """
        if not isinstance(message, Samples | StrokeEnd):
            return self._sync()
        live = self._live
        if live is not None and live.stroke.begin.stroke_id == message.stroke_id:
            if isinstance(message, StrokeEnd):
                return self._settle(live)
            return live.add(message.samples)
        # Not the stroke on top: it is hidden, or another one began before it ended.
        stale = self._lines.pop(message.stroke_id, None)
        if ghost := self._ghosts.pop(message.stroke_id, None):
            return ghost.bounds.united(self._sync())
        if message.stroke_id not in self._shown:
            return QRect()
        fresh = self._line(self.document.strokes[message.stroke_id])
        return self._repaint(fresh.bounds.united(stale.bounds) if stale else fresh.bounds)

    def refresh(self) -> QRect:
        """The document was emptied, or a stroke in it went out of sight or came back.

        Returns the pixels that look different now.
        """
        return self._sync()

    def fade(self) -> list[QRect]:
        """`document.left` has changed. Returns the places that look different now."""
        dirty = []
        for stroke_id, ghost in list(self._ghosts.items()):
            left = self.document.left.get(stroke_id, 1.0)
            if left != ghost.left:
                ghost.left = left
                dirty.append(ghost.bounds)
            if left == 0.0:
                del self._ghosts[stroke_id], self._lines[stroke_id]
        return dirty

    def catch_up(self) -> None:
        """The document has gone on without this canvas."""
        if self._live is not None:
            self._live.clear()
            self._live = None
        grown = [stroke_id for stroke_id, line in self._lines.items() if not line.whole]
        for stroke_id in grown:
            del self._lines[stroke_id]
            self._ghosts.pop(stroke_id, None)
        if not set(grown).isdisjoint(self._shown):
            self._shown = []
            clear(self._finished, self.area)
        self._sync()

    def paint(self, painter: QPainter, rect: QRect) -> None:
        """Draw this part of the drawing over what is there, one pixel to one pixel."""
        rect = rect.intersected(self.area)
        if rect.isEmpty():
            return
        painter.drawImage(rect.topLeft(), self._finished, rect)
        for ghost in self._ghosts.values():
            part = ghost.bounds.intersected(rect)
            if not part.isEmpty():
                painter.setOpacity(ghost.left)
                inside = part.translated(-ghost.bounds.topLeft())
                painter.drawImage(part.topLeft(), ghost.picture, inside)
                painter.setOpacity(1.0)
        if self._live is not None:
            self._live.paint(painter, rect)

    def _sync(self) -> QRect:
        """Bring the picture in line with what is visible in the document now."""
        visible = self.document.visible()
        growing = visible.pop() if visible and visible[-1].end is None else None
        dirty = QRect()
        live = self._live
        if live is not None and live.stroke is not growing:
            dirty = live.clear()
            self._live = None
        dirty = dirty.united(self._sync_ghosts([s for s in visible if is_ghost(s)]))
        visible = [s for s in visible if not is_ghost(s)]

        shown = [stroke.begin.stroke_id for stroke in visible]
        before = len(self._shown)
        if shown[:before] == self._shown:
            self._shown = shown
            dirty = dirty.united(self._paint_finished(visible[before:]))
        else:
            moved = QRect()
            for stroke_id in set(shown) ^ set(self._shown):
                stroke = self.document.strokes.get(stroke_id)
                line = self._lines.get(stroke_id) or (stroke and self._line(stroke))
                moved = moved.united(line.bounds) if line else self.area
            self._shown = shown
            dirty = dirty.united(self._repaint(moved))
        for stroke_id in self._lines.keys() - self.document.strokes.keys():
            del self._lines[stroke_id]

        if growing is not None and self._live is None:
            self._live = _LiveLine(self, growing)
            dirty = dirty.united(self._live.add(growing.samples))
        return dirty.intersected(self.area)

    def _sync_ghosts(self, strokes: Sequence[Stroke]) -> QRect:
        before, self._ghosts = self._ghosts, {}
        dirty = QRect()
        for stroke in strokes:
            stroke_id = stroke.begin.stroke_id
            ghost = before.pop(stroke_id, None)
            if ghost is None:
                ghost = self._ghost(stroke)
                dirty = dirty.united(ghost.bounds)
            self._ghosts[stroke_id] = ghost
        for gone in before.values():
            dirty = dirty.united(gone.bounds)
        return dirty

    def _ghost(self, stroke: Stroke) -> _Ghost:
        bounds = self._line(stroke).bounds
        picture = blank_image(max(bounds.width(), 1), max(bounds.height(), 1), None)
        painter = QPainter(picture)
        painter.translate(-bounds.topLeft())
        self._draw(painter, [stroke], bounds)
        painter.end()
        return _Ghost(picture, bounds, self.document.left.get(stroke.begin.stroke_id, 1.0))

    def _settle(self, live: _LiveLine) -> QRect:
        """The pen was lifted: the live line moves into the picture."""
        dirty = live.finish()
        points = live.points
        stroke_id = live.stroke.begin.stroke_id
        self._lines[stroke_id] = _Line(points, dirty)
        if is_ghost(live.stroke):
            self._ghosts[stroke_id] = self._ghost(live.stroke)
        elif len(points) > LONG_LINE:
            self._shown.append(stroke_id)
            painter = QPainter(self._finished)
            live.paint(painter, dirty)
            painter.end()
        else:
            self._shown.append(stroke_id)
            self._paint_finished([live.stroke])
        live.clear()
        self._live = None
        return dirty

    def _repaint(self, rect: QRect) -> QRect:
        """Draw every finished stroke in `rect` again, in the right order."""
        rect = rect.intersected(self.area)
        if not rect.isEmpty():
            strokes = [self.document.strokes[stroke_id] for stroke_id in self._shown]
            touched = [s for s in strokes if self._line(s).bounds.intersects(rect)]
            clear(self._finished, rect)
            self._paint_finished(touched, rect)
        return rect

    def _paint_finished(self, strokes: Iterable[Stroke], clip: QRect | None = None) -> QRect:
        painter = QPainter(self._finished)
        painted = self._draw(painter, strokes, clip)
        painter.end()
        return painted

    def _draw(self, painter: QPainter, strokes: Iterable[Stroke], clip: QRect | None) -> QRect:
        painted = QRect()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if clip is not None:
            painter.setClipRect(clip)
        for stroke in strokes:
            line = self._line(stroke)
            painted = painted.united(line.bounds)
            colour = self.colour_of(stroke.begin.colour)
            if len(line.points) > LONG_LINE and colour.alpha == 255:
                near = line.bounds if clip is None else clip
                draw_curve(
                    painter, line.points, QColor(*colour), self.height_px, self._runs(line, near)
                )
            else:
                draw_stroke(painter, line.points, colour, self.width_px, self.height_px)
        return painted

    def _line(self, stroke: Stroke) -> _Line:
        line = self._lines.get(stroke.begin.stroke_id)
        if line is None:
            points = curve_of(stroke, self.width_px / self.height_px)
            line = _Line(points, self._bounds(points), whole=stroke.end is not None)
            self._lines[stroke.begin.stroke_id] = line
        return line

    def _runs(self, line: _Line, near: QRect) -> list[Run]:
        """The runs of a long line that can touch `near`."""
        if line.runs is None:
            line.runs = [
                (run, self._bounds(line.points[run.first : run.last + 1]))
                for run in runs_of(line.points, self.height_px, LIVE_RUN)
            ]
        return [run for run, bounds in line.runs if bounds.intersects(near)]

    def _bounds(self, points: Sequence[CurvePoint]) -> QRect:
        return bounds_of(points, self.height_px).intersected(self.area)


class _LiveLine:
    """The stroke under the pen.

    Runs that can't change any more go into the canvas's live layer. The rest,
    `_open` and the smoother's tail, is drawn each time.
    """

    def __init__(self, canvas: Canvas, stroke: Stroke) -> None:
        self.stroke = stroke
        self._canvas = canvas
        self._layer = canvas._live_layer
        self._height_px = canvas.height_px
        self._smoother = StrokeSmoother(stroke.begin, canvas.width_px / canvas.height_px)
        self._colour = QColor(*canvas.colour_of(stroke.begin.colour)[:3])
        self._taken = 0
        self._open: list[CurvePoint] = []
        self._loose: list[CurvePoint] = []
        """`_open` and the tail: what `paint` draws on top of the layer."""
        self._loose_bounds = QRect()
        self._everything = QRect()

    @property
    def points(self) -> list[CurvePoint]:
        """The part of the line that can't change any more."""
        return self._smoother.points

    def add(self, samples: Iterable[Sample]) -> QRect:
        """Returns the pixels that look different now."""
        self._smoother.add(samples)
        return self._take()

    def finish(self) -> QRect:
        """No more samples: the last piece is final. Returns every pixel it touches."""
        self._smoother.finish()
        self._take()
        return self._everything

    def _take(self) -> QRect:
        self._open.extend(self.points[self._taken :])
        self._taken = len(self.points)
        self._loose = self._open + self._smoother.tail()
        # Includes the runs that move to the layer below.
        dirty = self._loose_bounds.united(self._canvas._bounds(self._loose))
        self._close_runs()
        self._loose_bounds = self._canvas._bounds(self._loose)
        self._everything = self._everything.united(dirty)
        return dirty

    def paint(self, painter: QPainter, rect: QRect) -> None:
        if not self._everything.intersects(rect):
            return
        alpha = self.stroke.begin.colour.alpha
        if alpha == 255:
            painter.drawImage(rect.topLeft(), self._layer, rect)
            self._draw_loose(painter, rect)
            return
        # Solid first, then see-through as a whole, so it doesn't darken itself.
        solid = self._layer.copy(rect)
        on_solid = QPainter(solid)
        on_solid.translate(-rect.topLeft())
        self._draw_loose(on_solid, rect)
        on_solid.end()
        painter.setOpacity(alpha / 255.0)
        painter.drawImage(rect.topLeft(), solid)
        painter.setOpacity(1.0)

    def clear(self) -> QRect:
        """Leave the layer empty for the next stroke."""
        if not self._everything.isEmpty():
            clear(self._layer, self._everything)
        return self._everything

    def _draw_loose(self, painter: QPainter, rect: QRect) -> None:
        if len(self._loose) == 1 and self._taken > 1:
            return  # Only the end of the last run is left. It would be drawn as a dot.
        painter.save()
        painter.setClipRect(rect)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        runs = runs_of(self._loose, self._height_px, LIVE_RUN)
        draw_curve(painter, self._loose, self._colour, self._height_px, runs)
        painter.restore()

    def _close_runs(self) -> None:
        """Paint the runs that can't grow any more into the layer."""
        *closed, last = [*runs_of(self._open, self._height_px, LIVE_RUN)] or [None]
        if last is not None and last.last - last.first == LIVE_RUN:
            closed.append(last)
        if not closed:
            return
        painter = QPainter(self._layer)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        draw_curve(painter, self._open, self._colour, self._height_px, closed)
        painter.end()
        del self._open[: closed[-1].last]
        self._loose = self._open + self._smoother.tail()


def is_ghost(stroke: Stroke) -> bool:
    return bool(stroke.begin.flags & STROKE_GHOST)


def bounds_of(points: Sequence[CurvePoint], height_px: float) -> QRect:
    """The pixels a line can touch."""
    if not points:
        return QRect()
    left = min(p.x - p.width / 2.0 for p in points) * height_px
    right = max(p.x + p.width / 2.0 for p in points) * height_px
    top = min(p.y - p.width / 2.0 for p in points) * height_px
    bottom = max(p.y + p.width / 2.0 for p in points) * height_px
    left, right, top, bottom = (min(max(px, -FAR_PX), FAR_PX) for px in (left, right, top, bottom))
    x, y = math.floor(left) - EDGE_PX, math.floor(top) - EDGE_PX
    return QRect(x, y, math.ceil(right) + EDGE_PX - x, math.ceil(bottom) + EDGE_PX - y)


def clear(image: QImage, rect: QRect) -> None:
    painter = QPainter(image)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
    painter.fillRect(rect, Qt.GlobalColor.transparent)
    painter.end()
