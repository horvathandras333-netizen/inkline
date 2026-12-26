"""The canvas shows the drawing as `render` does, and repaints no more than it must."""

import math
import random

import numpy as np
import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QImage, QPainter

import golden
from inkline import inkfile
from inkline.canvas import Canvas, bounds_of, clear
from inkline.document import Document
from inkline.protocol import Colour, Erase, Sample, Samples, StrokeBegin, StrokeEnd
from inkline.renderer import blank_image, curve_of, render, runs_of

WIDTH, HEIGHT = 640, 360
STEP_NS = 4_166_667
# A live line is put together from short pieces. Where it touches itself its edges
# are a shade heavier than those of one path. A gap would give 255 levels.
LIVE_LEVELS = 96
STRONG_LEVELS = 48
STRONG_SHARE = 0.05
# Two ways to the same pixel: through the live layer or straight into the picture.
ROUNDING_LEVELS = 3

GOOD = [path for path in golden.files("ink") if "error" not in golden.load(path)]


def pixels(image: QImage) -> np.ndarray:
    data = np.frombuffer(image.constBits(), np.uint8)
    return data.reshape(image.height(), image.width(), 4).astype(int)


class Screen:
    """Shows a canvas the way a window does: only what `changed` names is repainted."""

    def __init__(self, width: int = WIDTH, height: int = HEIGHT) -> None:
        self.document = Document()
        self.canvas = Canvas(self.document, width, height)
        self.image = blank_image(width, height, None)

    def receive(self, message) -> QRect:
        if not self.document.apply(message):
            return QRect()
        dirty = self.canvas.changed(message)
        self.show(self.image, dirty)
        return dirty

    def show(self, image: QImage, rect: QRect) -> None:
        clear(image, rect)
        painter = QPainter(image)
        self.canvas.paint(painter, rect)
        painter.end()

    def whole(self) -> np.ndarray:
        image = blank_image(self.canvas.width_px, self.canvas.height_px, None)
        self.show(image, self.canvas.area)
        return pixels(image)

    def rendered(self) -> np.ndarray:
        return pixels(render(self.document, self.canvas.width_px, self.canvas.height_px))


def stroke(stroke_id, points, *, colour=(242, 240, 234, 255), pressure=0.6, ended=True):
    """The messages of a stroke through `points`, two samples in each."""
    yield StrokeBegin(1, stroke_id, 0, Colour(*colour), 0.005, 0.02, 0.7, 3.0, 30.0, 10.0)
    samples = [
        Sample(i * STEP_NS, x, y, pressure(i) if callable(pressure) else pressure, 0.0, 0.0)
        for i, (x, y) in enumerate(points)
    ]
    for start in range(0, len(samples), 2):
        yield Samples(2 + start, stroke_id, 0, tuple(samples[start : start + 2]))
    if ended:
        yield StrokeEnd(2 + len(samples), stroke_id, len(samples), samples[-1].t_ns)


def line(x0, y0, x1, y1, count=40):
    steps = [i / (count - 1) for i in range(count)]
    return [(x0 + (x1 - x0) * u, y0 + (y1 - y0) * u) for u in steps]


def scribble(seed, count=80):
    """A wavy line. One of 80 samples is short, one of 400 is a "long line"."""
    r = random.Random(seed)
    x, y = r.uniform(0.3, 0.7), r.uniform(0.3, 0.7)
    a, b = r.uniform(4, 7) * count / 80, r.uniform(4, 7) * count / 80
    return [
        (x + 0.2 * math.sin(a * i / count), y + 0.3 * math.cos(b * i / count)) for i in range(count)
    ]


def test_a_stroke_from_far_outside_does_no_harm():
    """No phone sends that, unless it is broken. Nothing of it would be on the screen."""
    screen = Screen()
    for message in stroke(1, [(1e7, -1e7), (1e30, 1e30), (0.5, 0.5)]):
        screen.receive(message)
    for message in stroke(2, line(0.2, 0.2, 0.8, 0.8)):
        screen.receive(message)
    assert screen.whole()[HEIGHT // 2, WIDTH // 2].min() > 200


def assert_looks_like(live: np.ndarray, finished: np.ndarray) -> None:
    difference = np.abs(live - finished).max(axis=2)
    assert difference.max() <= LIVE_LEVELS
    ink = max(1, (finished[:, :, 3] > 0).sum())
    assert (difference > STRONG_LEVELS).sum() <= STRONG_SHARE * ink


@pytest.mark.parametrize("path", GOOD, ids=lambda path: path.stem)
def test_every_step_repaints_enough_and_ends_like_the_picture(path):
    recording = inkfile.read(path.with_suffix(".ink"))
    height = golden.load(path)["height"]
    screen = Screen(round(recording.header.aspect * height), height)
    for number, record in enumerate(recording.records):
        screen.receive(record.message)
        if number % 7 == 0:
            assert (pixels(screen.image) == screen.whole()).all(), "a changed pixel was left out"
        if number % 23 == 0:
            assert_looks_like(screen.whole(), screen.rendered())
    assert (pixels(screen.image) == screen.whole()).all()
    if all(s.end for s in screen.document.visible()):
        assert (screen.whole() == screen.rendered()).all()


@pytest.mark.parametrize("alpha", [255, 120])
def test_there_is_no_gap_when_live_ink_becomes_finished_ink(alpha):
    screen = Screen()
    colour = (255, 91, 53, alpha)
    *growing, end = stroke(
        1, scribble(3), colour=colour, pressure=lambda i: 0.5 + 0.4 * math.sin(i / 9)
    )
    for message in growing:
        screen.receive(message)
    before = pixels(screen.image)
    screen.receive(end)
    after = pixels(screen.image)
    assert (after == screen.rendered()).all()
    # The end itself is new: the line now reaches the last raw sample.
    last = growing[-1].samples[-1]
    near = np.hypot(
        np.arange(WIDTH)[None, :] - last.x * WIDTH, np.arange(HEIGHT)[:, None] - last.y * HEIGHT
    )
    assert np.abs(after - before)[near > 0.04 * HEIGHT].max() <= LIVE_LEVELS
    assert (before[:, :, 3] > alpha / 2).sum() > 300


def test_a_message_repaints_only_what_is_near_the_pen():
    screen = Screen(2560, 1440)
    for message in stroke(1, line(0.05, 0.1, 0.95, 0.9)):
        screen.receive(message)
    dirty = [screen.receive(message) for message in stroke(2, line(0.05, 0.5, 0.95, 0.5, 480))]
    during = [rect.width() * rect.height() for rect in dirty[1:-1]]
    assert max(during) < 0.01 * 2560 * 1440
    # Pen-up repaints the one stroke and not the whole target.
    assert dirty[-1].height() < 60


def test_finished_strokes_are_not_painted_again(monkeypatch):
    from inkline import canvas as module

    screen = Screen()
    painted = []
    original = module.draw_stroke
    monkeypatch.setattr(
        module, "draw_stroke", lambda *args: (painted.append(args[1]), original(*args))
    )
    for stroke_id in range(1, 6):
        for message in stroke(stroke_id, scribble(stroke_id)):
            screen.receive(message)
    assert len(painted) == 5, "each finished stroke goes into the picture once"


def test_erasing_restores_what_was_below():
    screen = Screen()
    colours = [(255, 91, 53, 255), (61, 214, 140, 255), (135, 150, 255, 140), (242, 240, 234, 255)]
    for number in range(12):
        for message in stroke(number + 1, scribble(number), colour=colours[number % 4]):
            screen.receive(message)
    for seq, gone in enumerate([(5,), (1, 12), (99,), (3, 8, 9)]):
        screen.receive(Erase(seq, 1000 + seq, gone))
        assert (pixels(screen.image) == screen.whole()).all()
        assert (screen.whole() == screen.rendered()).all()


def test_a_stroke_erased_while_it_is_drawn_disappears_and_stays_away():
    screen = Screen()
    messages = list(stroke(1, line(0.2, 0.5, 0.8, 0.5)))
    for message in messages[:10]:
        screen.receive(message)
    assert screen.whole().any()
    screen.receive(Erase(99, 7, (1,)))
    assert not pixels(screen.image).any()
    for message in messages[10:]:
        screen.receive(message)
    assert not pixels(screen.image).any()
    assert not screen.whole().any()


def test_a_stroke_that_never_ended_stays_below_the_next_ones():
    """Its last samples can also arrive late. The order is that of STROKE_BEGIN."""
    screen = Screen()
    *first, first_end = stroke(1, line(0.1, 0.5, 0.9, 0.5), colour=(255, 0, 0, 255))
    second = list(stroke(2, line(0.5, 0.1, 0.5, 0.9), colour=(0, 255, 0, 255)))
    for message in first[:8] + second[:6] + first[8:12] + second[6:] + first[12:]:
        screen.receive(message)
    assert (pixels(screen.image) == screen.whole()).all()
    assert tuple(screen.whole()[HEIGHT // 2, WIDTH // 2]) == (0, 255, 0, 255)
    screen.receive(first_end)
    assert (screen.whole() == screen.rendered()).all()


@pytest.mark.parametrize("size", [(1280, 720), (320, 180), (700, 300), (300, 500)])
def test_the_drawing_survives_another_target_size(size):
    """The same strokes on another monitor or in the board window."""
    screen = Screen()
    for number in range(4):
        for message in stroke(number + 1, scribble(number), ended=number < 3):
            screen.receive(message)
    screen.canvas.resize(*size)
    fresh = Canvas(screen.document, *size)
    images = []
    for canvas in (screen.canvas, fresh):
        image = blank_image(*size, None)
        painter = QPainter(image)
        canvas.paint(painter, canvas.area)
        painter.end()
        images.append(pixels(image))
    assert (images[0] == images[1]).all()
    assert images[0].any()
    # A point of the drawing stays at the same share of the target.
    x, y = scribble(0)[40]
    column, row = int(x * size[0]), int(y * size[1])
    assert images[0][row - 4 : row + 5, column - 4 : column + 5].any()


def test_a_long_line_is_not_drawn_again_when_the_pen_lifts(monkeypatch):
    """One path of a long scribble took over a second to fill, with the screen frozen."""
    from inkline import canvas as module

    screen = Screen()
    *growing, end = stroke(1, scribble(5, 400), pressure=lambda i: 0.5 + 0.4 * math.sin(i / 9))
    for message in growing:
        screen.receive(message)
    pieces = []
    original = module.draw_curve
    monkeypatch.setattr(
        module,
        "draw_curve",
        lambda *args: (pieces.append(sum(1 for _ in args[4])), original(*args[:4], args[4])),
    )
    monkeypatch.setattr(module, "draw_stroke", None)
    monkeypatch.setattr(module, "runs_of", lambda *args: list(runs_of(*args)))
    screen.receive(end)
    assert sum(pieces) < 10
    monkeypatch.undo()
    assert len(screen.canvas._line(screen.document.strokes[1]).points) > module.LONG_LINE

    # Later redraws, whole or in part, give the same pixels and stay close to one path.
    assert (pixels(screen.image) == screen.whole()).all()
    fresh = Canvas(screen.document, WIDTH, HEIGHT)
    image = blank_image(WIDTH, HEIGHT, None)
    painter = QPainter(image)
    fresh.paint(painter, fresh.area)
    painter.end()
    assert np.abs(pixels(image) - screen.whole()).max() <= ROUNDING_LEVELS
    for message in stroke(2, scribble(6)):
        screen.receive(message)
    screen.receive(Erase(1, 9, (2,)))
    assert (pixels(screen.image) == screen.whole()).all()
    assert np.abs(pixels(image) - screen.whole()).max() <= ROUNDING_LEVELS
    assert_looks_like(screen.whole(), screen.rendered())


def test_bounds_hold_every_painted_pixel():
    screen = Screen()
    for message in stroke(1, scribble(11)):
        screen.receive(message)
    rows, columns = np.nonzero(screen.whole()[:, :, 3])
    curve = curve_of(screen.document.visible()[0], WIDTH / HEIGHT)
    box = bounds_of(curve, HEIGHT)
    assert box.left() <= columns.min()
    assert columns.max() <= box.right()
    assert box.top() <= rows.min()
    assert rows.max() <= box.bottom()
    assert bounds_of([], HEIGHT).isEmpty()
