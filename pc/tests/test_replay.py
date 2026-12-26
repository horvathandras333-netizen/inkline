"""Replaying in the recording's own time, with and without a clock."""

import gc
import threading
import time
import weakref

import pytest
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QSystemTrayIcon

import golden
from desktop import wait_until
from inkline import inkfile, monitors, replay
from inkline.overlay import Overlay
from inkline.protocol import StrokeEnd
from inkline.replay import Player, ReplayThread
from inkline.tidy import Tidy

RECORDING = golden.FIXTURES / "ink" / "dots.ink"


@pytest.fixture
def recording():
    return inkfile.read(RECORDING)


def test_the_player_hands_out_what_is_due(recording):
    player = Player(recording)
    start = recording.header.start_t_ns
    given = []
    for moment in (0, 50_000_000, 200_000_000):
        given += player.advance_to(moment)
        assert all(record.t_ns - start <= moment for record in given)
        assert given == [r for r in recording.records if r.t_ns - start <= moment]
        assert player.next_at_ns > moment
    given += player.advance_to(10**12)
    assert tuple(given) == recording.records
    assert player.next_at_ns is None
    assert player.advance_to(10**13) == []


def test_twice_the_speed_takes_half_the_time(recording):
    plain, fast = Player(recording), Player(recording, 2.0)
    assert fast.next_at_ns == pytest.approx(plain.next_at_ns / 2, abs=1)
    last = recording.records[-1].t_ns
    assert fast.elapsed_at(last) == pytest.approx(plain.elapsed_at(last) / 2, abs=1)


def test_the_thread_plays_everything_in_order_at_the_real_speed(app, recording):
    thread = ReplayThread(Player(recording))
    got = []
    ran_in = set()

    def take(message):
        got.append((time.perf_counter_ns(), message))
        ran_in.add(threading.get_ident())

    thread.arrived.connect(take, Qt.ConnectionType.QueuedConnection)
    began = time.perf_counter()
    thread.start()
    while not thread.isFinished() or len(got) < len(recording.records):
        app.processEvents()
        assert time.perf_counter() - began < 10, "the replay doesn't end"
    assert ran_in == {threading.get_ident()}, "not in the Qt thread"
    assert [message for _, message in got] == [r.message for r in recording.records]
    length = (recording.records[-1].t_ns - recording.header.start_t_ns) * 1e-9
    assert time.perf_counter() - began >= length
    for (arrived, _), record in zip(got, recording.records, strict=True):
        assert arrived >= thread.to_pc_time(record.t_ns), "a message came before its time"
    assert thread.lateness().count == len(got)


def test_a_replay_can_be_stopped(app, recording):
    thread = ReplayThread(Player(recording, 0.001))
    thread.start()
    thread.requestInterruption()
    assert thread.wait(2000)


def test_a_monitor_that_is_not_there_is_named(monkeypatch, capsys):
    monkeypatch.setattr(replay.monitors, "connected", list)
    assert replay.main([str(RECORDING), "--monitor", "Sharp"]) == 1
    assert "There is no such monitor. Connected: none" in capsys.readouterr().err


@pytest.mark.parametrize("wrong", [["--speed", "0"], ["--speed", "nan"], ["--height", "0"]])
def test_impossible_options_are_refused(wrong, capsys):
    with pytest.raises(SystemExit):
        replay.main([str(RECORDING), *wrong])
    assert "must be above 0" in capsys.readouterr().err


def test_the_tray_can_stop_a_replay(app, monkeypatch, tmp_path):
    """Its pauses are as long as they were, and the overlay lets every click through."""
    here = monitors.connected()[:1]
    monkeypatch.setattr(monitors, "connected", lambda: here)
    monkeypatch.setattr(Overlay, "show", lambda _: None)
    monkeypatch.setattr(replay, "Player", lambda recording, speed: Player(recording, 0.001))
    shown = []

    def pick(icon) -> None:
        shown.append(icon.toolTip())
        [stop] = icon.contextMenu().actions()
        QTimer.singleShot(0, stop.trigger)

    monkeypatch.setattr(QSystemTrayIcon, "show", pick)
    began = time.monotonic()
    assert replay.show(inkfile.read(RECORDING), None, 1.0) == 0
    assert (shown, time.monotonic() - began < 5) == ([replay.TOOL_TIP], True)


def test_memory_is_tidied_only_when_the_pen_rests(app):
    done = []
    watch = lambda phase, info: done.append(info["generation"])  # noqa: E731
    try:
        tidy = Tidy(0.5)
        assert not gc.isenabled()
        gc.callbacks.append(watch)
        for _ in range(20):
            tidy.ink_arrived()
            app.processEvents()
            time.sleep(0.005)
        assert not done
        assert wait_until(lambda: 2 in done)
    finally:
        gc.callbacks.remove(watch)


def test_a_phone_that_left_leaves_nothing_behind(app):
    """What was in use at the last tidying isn't looked at again, except after this."""

    class Link:
        def __init__(self) -> None:
            self.itself = self

    tidy = Tidy(0.05)
    link = Link()
    gone = weakref.ref(link)
    tidy.tidy()
    del link
    tidy.tidy()
    assert gone() is not None, "or this test shows nothing"
    tidy.phone_left()
    assert wait_until(lambda: gone() is None)


def test_the_recordings_end_their_strokes(recording):
    """What the real-speed test relies on."""
    assert any(isinstance(record.message, StrokeEnd) for record in recording.records)
