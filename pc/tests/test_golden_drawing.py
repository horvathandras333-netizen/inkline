"""The shared scenarios for the drawing and for the smoothed line."""

import random
from dataclasses import replace

import pytest

import golden
from inkline.document import Document
from inkline.protocol import ActionStates, Sample, Samples, StrokeBegin, StrokeEnd
from inkline.smoothing import StrokeSmoother, smooth

TOLERANCE = 1e-9


def play(document: Document, step: dict) -> bool:
    """One step of a scenario (PROTOCOL.md 8). True if it checked something."""

    def ids(name):
        return [golden.ident(i) for i in step[name]]

    def done(message):
        return None if message is None else hex(message.action_id)

    if "visible" in step:
        assert [stroke.begin.stroke_id for stroke in document.visible()] == ids("visible")
    elif "complete" in step:
        assert {s.begin.stroke_id for s in document.visible() if s.complete} == set(ids("complete"))
    elif "states" in step:
        told = [m for m in document.told_again() if isinstance(m, ActionStates)]
        states = sorted([hex(i), *rest] for m in told for i, *rest in m.states)
        assert states == sorted(step["states"])
    elif "undo" in step:
        assert document.can_undo() == (step["undo"] is not None)
        assert done(document.undo(lambda: 1)) == step["undo"]
    elif "redo" in step:
        assert document.can_redo() == (step["redo"] is not None)
        assert done(document.redo(lambda: 1)) == step["redo"]
    elif "clear" in step:
        cleared = document.clear(golden.ident(step["action_id"]), lambda: 1)
        assert [i for m in cleared for i in m.stroke_ids] == ids("clear")
    elif "faded" in step:
        document.left |= dict.fromkeys(ids("faded"), 0.0)
        return False
    else:
        message, from_pc = golden.message(step), step.get("from") == "pc"
        document.apply(message, from_pc)
        assert not document.apply(message, from_pc), "a repeated message changed something"
        return False
    return True


@pytest.mark.parametrize("path", golden.files("document"), ids=golden.name)
def test_document(path):
    steps = golden.load(path)
    side = steps.pop(0)["side"] if "side" in steps[0] else "pc"
    document = Document(on_pc=side == "pc")
    assert any([play(document, step) for step in steps])


def test_both_sides_agree_whatever_the_order():
    """Undo, redo and clear made on both sides at the same time, told in any order."""
    pick = random.Random(4)
    begin = golden.message(golden.load(golden.FIXTURES / "messages/stroke_begin.json"))
    for _ in range(200):
        pc, phone = Document(on_pc=True), Document(on_pc=False)
        for document in (pc, phone):
            for i in range(1, 6):
                document.apply(replace(begin, seq=2 * i, stroke_id=i))
                document.apply(StrokeEnd(2 * i + 1, i, 0, 0))
        clears_on_phone = []
        for step in range(8):  # Neither side hears of the other in between.
            document = pick.choice((pc, phone))
            match pick.choice(("undo", "redo", "clear")):
                case "undo":
                    document.undo(lambda: 1)
                case "redo":
                    document.redo(lambda: 1)
                case "clear":
                    made = document.clear(100 + step, lambda: 1)
                    clears_on_phone += made if document is phone else []
        to_pc = [*clears_on_phone, *phone.told_again()]
        for message in pick.sample(to_pc, len(to_pc)):
            pc.apply(message)
        to_phone = pc.told_again()
        for message in pick.sample(to_phone, len(to_phone)):
            phone.apply(message, from_pc=True)
        assert pc.visible() == phone.visible()
        assert pc._states == phone._states


@pytest.mark.parametrize("path", golden.files("smoothing"), ids=golden.name)
def test_smoothing(path):
    note = golden.load(path)
    begin = golden.message({"message": "STROKE_BEGIN", "fields": note["begin"]})
    samples = [golden.sample(row) for row in note["samples"]]
    expected = note["points"]

    points = smooth(begin, samples, note["aspect"])
    assert len(points) == len(expected)
    for point, row in zip(points, expected, strict=True):
        assert point == pytest.approx(row, abs=TOLERANCE)

    # One by one gives the same line, and what was final never changes.
    smoother = StrokeSmoother(begin, note["aspect"])
    for sample in samples:
        before = list(smoother.points)
        smoother.add([sample])
        assert smoother.points[: len(before)] == before
        assert smoother.points + smoother.tail()
    smoother.finish()
    smoother.finish()
    assert smoother.points == points
    assert smoother.tail() == []


def test_smoothing_trails_the_pen_by_at_most_8_ms():
    """At one target height a second, sideways and downwards alike."""
    from inkline import config

    settings, _ = config.load(golden.FIXTURES / "no such file")
    numbers = (settings.smoothing.min_cutoff_hz, settings.smoothing.beta)
    begin = StrokeBegin(
        1, 1, 0, (0, 0, 0, 255), 0.001, 0.005, 0.7, *numbers, settings.smoothing.d_cutoff_hz
    )
    step_ns, aspect = 4_166_667, 16 / 9
    for along_x in (True, False):
        samples = []
        for i in range(240):
            way = i * step_ns * 1e-9
            x, y = (way / aspect, 0.0) if along_x else (0.0, way)
            samples.append(Sample(i * step_ns, x, y, 0.5, 0.0, 0.0))
        smoother = StrokeSmoother(begin, aspect)
        smoother.add(samples)
        newest = smoother.tail()[-1]
        trail = 239 * step_ns * 1e-9 - (newest.x if along_x else newest.y)
        assert 0.0 < trail <= 0.008


def test_repeated_samples_are_not_added_twice():
    begin = golden.message(golden.load(golden.FIXTURES / "messages" / "stroke_begin.json"))
    sample = Sample(1, 0.5, 0.5, 0.5, 0.0, 0.0)
    document = Document()
    for message in (
        begin,
        Samples(2, begin.stroke_id, 0, (sample,)),
        Samples(3, begin.stroke_id, 0, (sample, sample)),
        Samples(2, begin.stroke_id, 1, (sample,)),
        Samples(3, begin.stroke_id, 1, (sample, sample)),
        StrokeEnd(4, begin.stroke_id, 3, 9),
    ):
        document.apply(message)
    assert len(document.visible()[0].samples) == 3
    assert document.visible()[0].complete
