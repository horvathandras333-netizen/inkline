"""The overlay on the real ASUS monitor, over a plain window of our own."""

import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import QTimer
from PySide6.QtGui import QColor, QImage

import desktop
import golden
from desktop import BLEND_LEVELS
from inkline import config, inkfile, replay, winapi
from inkline.overlay import STYLES
from inkline.protocol import Hover, HoverExit
from inkline.renderer import render
from inkline.replay import Player
from inkline.stage import Stage
from inkline.winapi import PixelRect

RECORDING = golden.FIXTURES / "ink" / "leaves_the_target.ink"


@pytest.fixture
def asus(app):
    monitor = desktop.asus()
    if reason := desktop.out_of_reach():
        pytest.skip(reason)
    return monitor


@pytest.fixture
def stage(app, settings):
    stage = Stage(settings)
    yield stage
    stage.overlay.close()
    stage.overlay.deleteLater()
    desktop.pump(0.02)


def must_be_visible(rect):
    """A screen that is off gives black pictures. Then nothing can be proved here."""
    if reason := desktop.backdrop_hidden(rect):
        pytest.skip(reason)


def play(stage, recording, until_ns=None):
    player = Player(recording)
    for record in player.advance_to(2**62 if until_ns is None else until_ns):
        stage.receive(record.message)


def picture(document, width, height):
    image = render(document, width, height, QColor(desktop.BACKDROP))
    image = image.convertToFormat(QImage.Format.Format_RGBA8888)
    data = np.frombuffer(image.constBits(), np.uint8).reshape(height, width, 4)
    return data[:, :, :3].astype(int)


def test_ink_and_ring_are_where_they_should_be(asus, stage, settings):
    recording = inkfile.read(RECORDING)
    with desktop.backdrop(asus.rect):
        must_be_visible(asus.rect)
        stage.overlay.cover(asus)
        stage.overlay.show()
        play(stage, recording)
        wanted = picture(stage.document, asus.rect.width, asus.rect.height)
        assert (np.abs(wanted - wanted[0, 0]).max(axis=2) > 100).sum() > 5000
        assert desktop.difference(asus.rect, wanted) <= BLEND_LEVELS

        x, y = 0.25, 0.75
        centre = round(x * asus.rect.width), round(y * asus.rect.height)
        around = PixelRect(asus.rect.x + centre[0] - 40, asus.rect.y + centre[1] - 40, 81, 81)
        empty = desktop.grab(around)
        stage.receive(Hover(1, x, y, 0))
        shown_at = time.perf_counter()
        ring = desktop.grab_when_changed(around, empty)
        rows, columns = np.mgrid[0:81, 0:81]
        distance = np.hypot(rows - 39.5, columns - 39.5)
        radius = settings.hover.ring_size / 2 * asus.scale
        colour = QColor(settings.hover.colour).getRgb()[:3]
        assert np.abs(ring[np.abs(distance - radius) < 0.3] - colour).max() <= 60
        outside = np.abs(distance - radius) > 5
        assert np.abs(ring[outside] - empty[outside]).max() <= BLEND_LEVELS

        while stage.overlay.ring is not None:
            desktop.pump(0.01)
            assert time.perf_counter() - shown_at < desktop.PATIENCE_S, "the ring stays"
        # On time or, on a busy PC, a little late. Never early.
        assert 0.95 <= time.perf_counter() - shown_at < 2.0
        assert desktop.difference(around, empty) <= BLEND_LEVELS

        stage.receive(Hover(2, x, y, 0))
        desktop.grab_when_changed(around, empty)
        stage.receive(HoverExit(3))
        assert desktop.difference(around, empty, within_s=0.5) <= BLEND_LEVELS


def test_a_click_goes_through_and_the_focus_stays(asus, stage):
    """The click is a real one, on ink, and lands in our own window below."""
    x, y = asus.rect.x + 200, asus.rect.y + 200
    notifications = desktop.notifications_state()
    with desktop.backdrop(PixelRect(asus.rect.x + 100, asus.rect.y + 100, 300, 300)) as below:
        overlay = int(stage.overlay.winId())
        stage.overlay.cover(asus)
        stage.overlay.show()
        begin, samples, end = golden_dot(x / asus.rect.width, y / asus.rect.height)
        for message in (begin, samples, end):
            stage.receive(message)
        desktop.pump(0.1)
        must_be_visible(PixelRect(asus.rect.x + 104, asus.rect.y + 104, 4, 4))
        ink = np.array([[[242, 240, 234]]])
        assert desktop.difference(PixelRect(x, y, 1, 1), ink) <= BLEND_LEVELS, "no ink there"
        assert desktop.is_above(overlay, below.window)
        assert desktop.window_at(x, y) == below.window
        foreground = [desktop.foreground()]
        try:
            desktop.click(x, y, only_on=below.window)
        except desktop.NoClick as reason:
            pytest.skip(str(reason))
        assert below.presses == [(100, 100)]
        foreground.append(desktop.foreground())
        assert desktop.notifications_state() == notifications, "Windows sees a full-screen app"
    assert overlay not in foreground
    assert below.window not in foreground


def test_the_window_in_front_stays_in_front(asus, stage):
    """Another program may change it at any moment, so there are three tries."""
    overlay = int(stage.overlay.winId())
    seen = []
    for _ in range(3):
        seen = [desktop.foreground()]
        stage.overlay.cover(asus)
        stage.overlay.show()
        desktop.pump(0.03)
        seen.append(desktop.foreground())
        stage.receive(Hover(1, 0.5, 0.5, 0))
        for message in golden_dot(0.5, 0.5):
            stage.receive(message)
        desktop.pump(0.03)
        seen.append(desktop.foreground())
        stage.overlay.hide()
        desktop.pump(0.03)
        seen.append(desktop.foreground())
        assert overlay not in seen
        if len(set(seen)) == 1:
            return
    pytest.fail(f"the window in front changed each time: {seen}")


def test_the_replay_command_shows_a_recording(asus, capsys):
    """The whole way: file, thread, window, screen. It stays there for 2 seconds."""
    config.save_setting("replay", "hold_s", 2.0)
    config.save_settings("monitor", asus.id._asdict())
    recording = inkfile.read(RECORDING)
    wanted = picture(replay.to_document(recording), asus.rect.width, asus.rect.height)
    seen = []

    def look():
        seen.append(int(np.abs(desktop.grab(asus.rect) - wanted).max()))
        if seen[-1] <= BLEND_LEVELS:
            looks.stop()

    looks = QTimer()
    looks.timeout.connect(look)
    with desktop.backdrop(asus.rect):
        must_be_visible(asus.rect)
        looks.start(200)
        assert replay.main([str(RECORDING), "--speed", "2"]) == 0
    looks.stop()
    assert min(seen) <= BLEND_LEVELS, seen
    printed = capsys.readouterr().out
    assert f"{desktop.ASUS}: " in printed
    assert "pen sample to repaint request: p50" in printed
    assert "pen sample to end of repaint: p50" in printed


def golden_dot(x, y):
    from inkline.protocol import Colour, Sample, Samples, StrokeBegin, StrokeEnd

    yield StrokeBegin(1, 1, 0, Colour(242, 240, 234), 0.01, 0.02, 0.7, 3.0, 30.0, 10.0)
    yield Samples(2, 1, 0, (Sample(0, x, y, 1.0, 0.0, 0.0),))
    yield StrokeEnd(3, 1, 1, 1)


def test_the_window_keeps_its_styles_each_time_it_is_shown(asus, stage):
    before = desktop.display_settings()
    for _ in range(3):
        stage.overlay.cover(asus)
        stage.overlay.show()
        desktop.pump(0.03)
        window = int(stage.overlay.winId())
        assert winapi.ex_style(window) & STYLES == STYLES
        assert winapi.ex_style(window) & winapi.WS_EX_TOPMOST
        assert not winapi.hidden_from_capture(window)
        assert winapi.marked_not_full_screen(window)
        assert winapi.window_rect(window) == asus.rect
        assert desktop.dpi_awareness(window) == 2
        # Even if something takes the styles away, the next look puts them back.
        plain = winapi.ex_style(window) & ~(winapi.WS_EX_NOACTIVATE | winapi.WS_EX_TRANSPARENT)
        winapi.user32.SetWindowLongPtrW(window, -20, plain)
        stage.overlay.hide()
        desktop.pump(0.01)
    assert desktop.display_settings() == before


def test_the_overlay_comes_back_on_top_when_the_pen_arrives(asus, stage):
    stage.overlay.cover(asus)
    stage.overlay.show()
    window = int(stage.overlay.winId())
    with desktop.backdrop(PixelRect(asus.rect.x + 100, asus.rect.y + 100, 50, 50)) as other:
        for message in (Hover(1, 0.5, 0.5, 0), next(golden_dot(0.5, 0.5))):
            winapi.bring_to_top(other.window)
            assert desktop.is_above(other.window, window)
            stage.receive(message)
            assert desktop.is_above(window, other.window)


@pytest.mark.parametrize("factor", ["1.5", "2"])
def test_other_scaling_gives_the_same_picture(asus, factor):
    """Qt then counts in other units, as on a monitor at 150 or 200 %."""
    script = Path(__file__).with_name("scaled_overlay.py")
    done = subprocess.run(
        [sys.executable, str(script)],
        env=os.environ | {"QT_SCALE_FACTOR": factor, "PYTHONPATH": str(script.parent.parent)},
        capture_output=True,
        text=True,
        timeout=60,
    )
    if done.returncode == 2:
        pytest.skip(done.stdout.strip())
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"scale {float(factor)}" in done.stdout
    assert "same picture" in done.stdout
