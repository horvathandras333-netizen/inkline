"""Ghost ink fades on time, and what has faded doesn't come back."""

from dataclasses import replace

import numpy as np
import pytest
from PySide6.QtGui import QPainter
from test_canvas import ROUNDING_LEVELS, Screen, line, pixels, stroke

from inkline.canvas import Canvas, clear
from inkline.document import Document
from inkline.ghosts import Ghosts
from inkline.protocol import (
    SAMPLES_QUEUED,
    STROKE_GHOST,
    Colour,
    Erase,
    Sample,
    Samples,
    StrokeBegin,
    StrokeEnd,
)

S = 1_000_000_000
FADE_S = 4.0


class Clock:
    """Both sides' time in seconds. The phone's clock is 100 s ahead."""

    def __init__(self) -> None:
        self.now = 50.0
        self.known = True

    def __call__(self) -> int:
        return round(self.now * S)

    def to_pc(self, phone_ns: int) -> int | None:
        return phone_ns - 100 * S if self.known else None


class Pc:
    """A document whose ghost ink fades by a clock that the test moves."""

    def __init__(self) -> None:
        self.clock = Clock()
        self.document = Document()
        self.ghosts = Ghosts(self.document, FADE_S, self.clock)

    def draw(self, stroke_id: int, at: float, *, ended=True, queued=False, link=True, flags=1):
        """One sample at that time, and the pen lifted at the same moment."""
        phone_ns = round((at + 100) * S)
        begin = StrokeBegin(1, stroke_id, flags, Colour(255, 255, 255), 0.01, 0.02, 1, 3, 30, 10)
        sample = Sample(phone_ns, 0.5, 0.5, 1.0, 0.0, 0.0)
        said = [begin, Samples(2, stroke_id, SAMPLES_QUEUED * queued, (sample,))]
        if ended:
            said.append(StrokeEnd(3, stroke_id, 1, phone_ns))
        for message in said:
            self.take_in(message, link)
            yield self.seen()

    def take_in(self, message, link=True) -> None:
        assert self.document.apply(message)
        self.ghosts.take_in(message, self.clock.to_pc if link else None)

    def seen(self) -> dict[int, float]:
        """How strong each stroke is that can be seen."""
        self.ghosts.step()
        left = self.document.left
        ids = [s.begin.stroke_id for s in self.document.visible()]
        return {stroke_id: pytest.approx(left.get(stroke_id, 1.0)) for stroke_id in ids}

    def at(self, now: float) -> dict[int, float]:
        self.clock.now = now
        return self.seen()


def test_ghost_ink_fades_from_the_moment_the_pen_was_lifted():
    pc = Pc()
    assert list(pc.draw(1, 50.0, flags=0))[-1] == {1: 1.0}
    pc.clock.now = 51.0  # It took a second to arrive.
    assert list(pc.draw(2, 50.0)) == [{1: 1.0, 2: 1.0}, {1: 1.0, 2: 1.0}, {1: 1.0, 2: 0.75}]
    assert pc.at(52.0) == {1: 1.0, 2: 0.5}
    list(pc.draw(3, 52.0, link=False))  # From a recording: what counts is when it came.
    assert pc.at(53.0) == {1: 1.0, 2: 0.25, 3: 0.75}
    assert pc.at(54.0) == {1: 1.0, 3: 0.5}
    assert pc.ghosts.fading
    assert pc.at(56.0) == {1: 1.0}
    assert not pc.ghosts.fading, "the timer can stop"

    # While the pen is down nothing fades, however long that takes.
    list(pc.draw(4, 56.0, ended=False))
    assert pc.at(90.0) == {1: 1.0, 4: 1.0}


def test_what_has_faded_does_not_come_back():
    pc = Pc()
    seq = iter(range(100, 200)).__next__
    list(pc.draw(1, 50.0, flags=0))
    for stroke_id in (2, 3, 4):
        list(pc.draw(stroke_id, 50.0))
    pc.take_in(Erase(9, 77, (3,)))
    pc.document.undo(seq)
    assert set(pc.seen()) == {1, 2, 3, 4}, "the erase was taken back"
    pc.document.undo(seq)
    assert set(pc.seen()) == {1, 2, 3}, "an undo of ghost ink works while it can be seen"

    assert pc.at(54.0) == {1: 1.0}
    assert not pc.document.can_redo(), "of an erase and a stroke that are about nothing now"
    assert pc.document.undo(seq).action_id == 1, "the ghosts on top are skipped"
    assert pc.document.undo(seq) is None
    pc.document.redo(seq)
    assert pc.document.clear(5, seq)[0].stroke_ids == (1,)
    pc.document.undo(seq)
    assert pc.seen() == {1: 1.0}


def test_late_ghost_ink_is_shown_only_if_it_still_has_time():
    pc = Pc()
    assert not any(list(pc.draw(1, 45.0, queued=True))[1:]), "past its time from the first sample"
    assert list(pc.draw(2, 48.0, queued=True))[1:] == [{2: 1.0}, {2: 0.5}]

    # The queue is there before the first PONG, so nobody knows yet how old it is.
    pc.clock.known = False
    assert list(pc.draw(3, 45.0, queued=True))[1:] == [{2: 0.5}, {2: 0.5}]
    assert list(pc.draw(4, 49.0, queued=True))[1:] == [{2: 0.5}, {2: 0.5}]
    pc.clock.known = True
    assert pc.seen() == {2: 0.5, 4: 0.75}

    # From before the phone was started again: its clock was further on then.
    assert list(pc.draw(7, 4000.0, queued=True))[1:] == [{2: 0.5, 4: 0.75}] * 2

    # The connection came back in the middle of a stroke that began long ago.
    list(pc.draw(5, 40.0, queued=True, ended=False))
    assert 5 not in pc.seen()
    pc.take_in(Samples(3, 5, 0, (Sample(150 * S, 0.6, 0.5, 1.0, 0.0, 0.0),)))
    assert pc.seen()[5] == 1.0
    pc.take_in(StrokeEnd(4, 5, 2, 150 * S))
    assert pc.at(52.0) == {4: 0.25, 5: 0.5}
    # Without any answer to a PING it is gone when it must be, whenever it was drawn.
    pc.clock.known = False
    list(pc.draw(6, 51.0, queued=True))
    assert pc.at(56.0) == {}
    assert not pc.ghosts.fading


def test_the_picture_of_ghost_ink_gets_paler():
    screen = Screen()
    for stroke_id, flags, y in ((1, 0, 0.5), (2, STROKE_GHOST, 0.52), (3, STROKE_GHOST, 0.9)):
        begin, *rest = stroke(stroke_id, line(0.1, y, 0.9, y, 40), colour=(200, 90, 40, 255))
        for message in (replace(begin, flags=flags), *rest):
            screen.receive(message)
        assert np.abs(screen.whole() - screen.rendered()).max() <= ROUNDING_LEVELS
    whole = screen.whole()
    screen.document.left |= {2: 0.5, 3: 0.25}
    dirty = screen.canvas.fade()
    assert len(dirty) == 2, "two small places, not everything between them"
    for rect in dirty:
        screen.show(screen.image, rect)
    now = screen.whole()
    assert (pixels(screen.image) == now).all(), "`fade` names every pixel that has changed"
    assert np.abs(now - screen.rendered()).max() <= ROUNDING_LEVELS
    assert now[324, 320, 3] == pytest.approx(whole[324, 320, 3] / 4, abs=1)
    assert screen.canvas.fade() == []

    screen.document.left[2] = 0.0
    for rect in screen.canvas.fade():
        screen.show(screen.image, rect)
    screen.receive(Erase(9, 9, (3,)))
    alone = Screen()
    for message in stroke(1, line(0.1, 0.5, 0.9, 0.5, 40), colour=(200, 90, 40, 255)):
        alone.receive(message)
    assert (pixels(screen.image) == alone.whole()).all(), "nothing is left behind"


def test_another_window_catches_up():
    """The one that isn't in use hears nothing until the mode is switched."""
    screen = Screen()
    other = Canvas(screen.document, 320, 240)
    growing = list(stroke(1, line(0.1, 0.1, 0.9, 0.9, 60)))
    crossing = list(stroke(2, line(0.1, 0.9, 0.9, 0.1, 40), colour=(255, 91, 53, 128)))
    for message in (*growing[:9], *crossing[:5]):
        screen.receive(message)
    other.catch_up()  # In the middle of two strokes at once.
    for message in (*growing[9:], *crossing[5:], Erase(9, 9, (7,))):
        screen.receive(message)
    other.catch_up()

    fresh = Canvas(screen.document, 320, 240)
    images = []
    for canvas in (other, fresh):
        image = Screen(320, 240).image
        clear(image, canvas.area)
        painter = QPainter(image)
        canvas.paint(painter, canvas.area)
        painter.end()
        images.append(pixels(image))
    assert (images[0] == images[1]).all()
    assert images[0].any()
