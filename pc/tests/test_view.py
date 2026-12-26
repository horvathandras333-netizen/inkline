"""The window's side of the drawing, without showing a window."""

from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QImage, QRegion

from inkline import stage as stage_module
from inkline.latency import Latency, figures
from inkline.overlay import cover_in_window_units
from inkline.protocol import (
    HOVER_ERASING,
    SAMPLES_QUEUED,
    Colour,
    Hover,
    HoverExit,
    Mode,
    Sample,
    Samples,
    Stats,
    StrokeBegin,
    StrokeEnd,
)
from inkline.stage import Stage
from inkline.view import to_pixels, to_window_units
from inkline.winapi import PixelRect


@pytest.fixture
def stage(app, settings):
    """A stage whose overlay is 640 x 360 and never shown."""
    stage = Stage(settings)
    stage.overlay.resize(640, 360)
    stage.overlay.fit()
    yield stage
    stage.overlay.deleteLater()


def shown(stage) -> np.ndarray:
    image = QImage(640, 360, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    stage.overlay.render(image, QPoint(), QRegion(), stage.overlay.RenderFlag(0))
    data = np.frombuffer(image.constBits(), np.uint8)
    return data.reshape(360, 640, 4).astype(int)


def dot(stroke_id=1, x=0.5, y=0.5, flags=0):
    yield StrokeBegin(1, stroke_id, 0, Colour(242, 240, 234), 0.05, 0.1, 0.7, 3.0, 30.0, 10.0)
    yield Samples(2, stroke_id, flags, (Sample(0, x, y, 1.0, 0.0, 0.0),))
    yield StrokeEnd(3, stroke_id, 1, 1)


@pytest.mark.parametrize("scale", [1.0, 1.25, 1.5, 1.75, 2.0, 2.25])
def test_no_pixel_is_lost_between_qt_units_and_real_pixels(scale):
    for rect in (QRect(0, 0, 1, 1), QRect(101, 57, 3, 200), QRect(-6656, -31, 4097, 2159)):
        units = to_window_units(rect, scale)
        assert to_pixels(units, scale).contains(rect)
        # And no more than one unit too many on each side.
        assert units.width() <= rect.width() / scale + 2
        assert units.height() <= rect.height() / scale + 2


@pytest.mark.parametrize("scale", [1.0, 1.25, 1.5, 1.75, 2.0, 3.0])
@pytest.mark.parametrize(
    "rect", [PixelRect(-6656, 0, 4096, 2160), PixelRect(-2560, -1440, 2560, 1440)]
)
def test_the_overlay_covers_a_monitor_at_any_scaling(rect, scale):
    """Also one to the left of or above the primary monitor."""
    units = cover_in_window_units(rect, scale)
    assert (units.x(), units.y()) == (rect.x, rect.y)
    for size, wanted in ((units.width(), rect.width), (units.height(), rect.height)):
        assert wanted <= size * scale < wanted + scale


def test_the_ring_shows_moves_and_says_when_the_pen_erases(stage, settings):
    stage.receive(Hover(1, 0.25, 0.5, 0))
    first = shown(stage)
    rows, columns = np.nonzero(first[:, :, 3])
    assert (columns.min() + columns.max()) / 2 == pytest.approx(160, abs=1)
    assert (rows.min() + rows.max()) / 2 == pytest.approx(180, abs=1)
    size = settings.hover.ring_size + settings.hover.line_width + 2 * settings.hover.edge_width
    assert columns.max() - columns.min() + 1 == pytest.approx(size, abs=2)
    assert not first[178:182, 158:162].any(), "the middle has to stay clear"

    stage.receive(Hover(2, 0.75, 0.5, HOVER_ERASING))
    second = shown(stage)
    assert not second[:, :320].any()
    columns = np.nonzero(second[:, :, 3])[1]
    assert columns.max() - columns.min() + 1 > size + 8

    stage.receive(HoverExit(3))
    assert not shown(stage).any()
    assert stage.overlay.ring is None


def test_the_ring_is_not_part_of_the_drawing(stage):
    for message in dot():
        stage.receive(message)
    without = shown(stage)
    stage.receive(Hover(1, 0.5, 0.5, 0))
    assert (shown(stage) != without).any()
    stage.receive(HoverExit(2))
    assert (shown(stage) == without).all()
    # Outside the target there is nothing to see, and nothing breaks.
    stage.receive(Hover(3, -0.4, 1.7, 0))
    assert (shown(stage) == without).all()


def test_the_latency_of_each_sample_is_counted_once(stage, monkeypatch):
    clock = [1_000_000_000]
    monkeypatch.setattr("inkline.latency.time.perf_counter_ns", lambda: clock[0])
    monkeypatch.setattr(stage_module.Overlay, "isVisible", lambda self: True)
    begin, _, _ = dot()
    stage.receive(begin, lambda t: t)
    two = (Sample(990_000_000, 0.5, 0.5, 1.0, 0, 0), Sample(994_000_000, 0.6, 0.5, 1.0, 0, 0))
    message = Samples(2, 1, 0, two)
    stage.receive(message, lambda t: t)
    stage.receive(message, lambda t: t)  # Repeated, so it changes nothing.
    stage.receive(Samples(3, 1, SAMPLES_QUEUED, two), lambda t: t)
    stage.receive(Samples(4, 1, 0, two))
    assert stage.latency.to_request() == (2, 6.0, 10.0)
    assert stage.latency.to_paint() is None
    clock[0] += 3_000_000
    stage.latency.repaint_done()
    clock[0] += 50_000_000
    stage.latency.repaint_done()
    assert stage.latency.to_paint() == (2, 9.0, 13.0)


def test_figures():
    assert figures([]) is None
    assert figures([5_000_000]) == (1, 5.0, 5.0)
    assert figures(i * 1_000_000 for i in range(1, 101)) == (100, 50.0, 95.0)
    latency = Latency(3)
    for _ in range(5):
        latency.repaint_requested([0])
    assert latency.to_request().count == 3


def test_the_latency_hud_is_drawn_and_goes_away_again(stage):
    for message in dot():
        stage.receive(message)
    without = shown(stage)
    stage.show_stats(None)
    empty = shown(stage)
    changed = np.nonzero((empty != without).any(axis=2))
    area = stage.overlay._hud.area(stage.overlay.devicePixelRatioF())
    assert changed[0].size > 1000
    assert area.contains(QRect(QPoint(changed[1].min(), changed[0].min()),
                               QPoint(changed[1].max(), changed[0].max())))  # fmt: skip
    stage.show_stats(Stats(2400, 9.3, 14.1, 11.0, 16.0, 1.4))
    assert (shown(stage) != empty).any()
    stage.show(SimpleNamespace(hud=False, mode=Mode.OVERLAY))
    assert (shown(stage) == without).all()
