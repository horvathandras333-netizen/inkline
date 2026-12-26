"""Replay a `.ink` recording without a phone.

    python -m inkline.replay recording.ink                      on the chosen monitor
    python -m inkline.replay recording.ink --monitor "VG270U P" on another one
    python -m inkline.replay recording.ink --png drawing.png    only a picture

The packaged app does the first one: `Inkline.exe recording.ink`, or the file
dropped on Inkline.exe.

On the screen it runs in the recording's own time, pauses included, through the
same window and the same steps as ink from the phone.
"""

from __future__ import annotations

import argparse
import sys
import time
from collections.abc import Sequence
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from inkline import config, inkfile, monitors
from inkline.document import Document
from inkline.latency import Figures, figures
from inkline.renderer import render
from inkline.stage import Stage
from inkline.tidy import Tidy
from inkline.tray import app_icon

DEFAULT_HEIGHT_PX = 1440
# How soon a replay notices that it should stop during a long pause.
LONGEST_SLEEP_S = 0.05
STOP = "Stop the replay"
TOOL_TIP = "Inkline replays a recording"


class Player:
    """Hands out the messages of a recording when their time has come.

    `elapsed_ns` counts from the start of the recording. It has no clock of its
    own, so a test can go to any moment.
    """

    def __init__(self, recording: inkfile.InkRecording, speed: float = 1.0) -> None:
        self._records = recording.records
        self._start_ns = recording.header.start_t_ns
        self._speed = speed
        self._next = 0

    @property
    def next_at_ns(self) -> int | None:
        """When the next message is due, or None after the last one."""
        if self._next == len(self._records):
            return None
        return self.elapsed_at(self._records[self._next].t_ns)

    def elapsed_at(self, t_ns: int) -> int:
        """The moment in the replay that belongs to a time in the recording."""
        return round((t_ns - self._start_ns) / self._speed)

    def advance_to(self, elapsed_ns: int) -> list[inkfile.InkRecord]:
        first = self._next
        while (due := self.next_at_ns) is not None and due <= elapsed_ns:
            self._next += 1
        return list(self._records[first : self._next])


class ReplayThread(QThread):
    """Plays a recording at its real speed. Stands in for the network thread."""

    arrived = Signal(object)

    def __init__(self, player: Player, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._player = player
        self._started_ns = 0
        self._late: list[int] = []

    def to_pc_time(self, t_ns: int) -> int:
        return self._started_ns + self._player.elapsed_at(t_ns)

    def lateness(self) -> Figures | None:
        """How late this thread itself was. The latency figures include it."""
        return figures(self._late)

    def run(self) -> None:
        self._started_ns = time.perf_counter_ns()
        while (due := self._player.next_at_ns) is not None:
            wait = due - (time.perf_counter_ns() - self._started_ns)
            if self.isInterruptionRequested():
                return
            if wait > 0:
                time.sleep(min(wait * 1e-9, LONGEST_SLEEP_S))
                continue
            for record in self._player.advance_to(due):
                self._late.append(-wait)
                self.arrived.emit(record.message)


def to_document(recording: inkfile.InkRecording) -> Document:
    document = Document()
    for record in recording.records:
        document.apply(record.message)
    return document


def save_picture(recording: inkfile.InkRecording, png: Path, height: int, colour: str | None):
    document = to_document(recording)
    width = max(1, round(recording.header.aspect * height))
    background = None if colour is None else QColor(colour)
    if not render(document, width, height, background).save(str(png), "PNG"):
        print(f"Could not save {png}", file=sys.stderr)
        return 1
    print(f"{png}: {width} × {height}, {len(document.visible())} strokes")
    return 0


def show(recording: inkfile.InkRecording, monitor_name: str | None, speed: float) -> int:
    """On the screen, until `replay.hold_s` after the last message."""
    settings, warnings = config.load()
    print(*warnings, sep="\n", end="\n" if warnings else "")
    connected = monitors.connected()
    if monitor_name is None:
        monitor, as_wanted = monitors.choose(monitors.saved(settings.monitor), connected)
        if monitor is not None and not as_wanted:
            print(f"{settings.monitor.name} isn't connected. Using {monitor.name}.")
    else:
        named = [m for m in connected if m.name.casefold() == monitor_name.casefold()]
        monitor = named[0] if named else None
    if monitor is None:
        names = ", ".join(monitors.labels(connected)) or "none"
        print(f"There is no such monitor. Connected: {names}", file=sys.stderr)
        return 1

    application = QApplication.instance() or QApplication(sys.argv[:1])
    application.setQuitOnLastWindowClosed(False)
    stage = Stage(settings)
    tidy = Tidy(settings.memory.tidy_after_s)
    stage.received.connect(tidy.ink_arrived)
    stage.overlay.cover(monitor)
    stage.overlay.show()
    thread = ReplayThread(Player(recording, speed))
    # Queued, so that everything about the drawing happens in the Qt thread.
    thread.arrived.connect(
        lambda message: stage.receive(message, thread.to_pc_time),
        Qt.ConnectionType.QueuedConnection,
    )
    hold_ms = round(settings.replay.hold_s * 1000)
    thread.finished.connect(lambda: QTimer.singleShot(hold_ms, application.quit))
    menu = QMenu()
    menu.addAction(STOP).triggered.connect(application.quit)
    icon = QSystemTrayIcon(app_icon())
    icon.setToolTip(TOOL_TIP)
    icon.setContextMenu(menu)
    icon.show()
    thread.start()
    application.exec()
    icon.hide()
    thread.requestInterruption()
    thread.wait()
    stage.overlay.close()
    print(f"{monitor.name}: {len(stage.document.visible())} strokes")
    for what, found in (
        ("pen sample to repaint request", stage.latency.to_request()),
        ("pen sample to end of repaint", stage.latency.to_paint()),
        ("of which the replay itself was late", thread.lateness()),
    ):
        if found:
            print(f"{what}: p50 {found.p50_ms:.1f} ms, p95 {found.p95_ms:.1f} ms")
    return 0


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="inkline.replay", description="Replay a .ink recording.")
    parser.add_argument("recording", type=Path)
    parser.add_argument("--png", type=Path, help="save a picture instead of showing it")
    parser.add_argument(
        "--height", type=int, default=DEFAULT_HEIGHT_PX, help="height of the picture in pixels"
    )
    parser.add_argument(
        "--background", help="colour of the picture, such as #111111 (default: transparent)"
    )
    parser.add_argument("--monitor", help="show it on this monitor (default: the chosen one)")
    parser.add_argument("--speed", type=float, default=1.0, help="2 is twice as fast")
    options = parser.parse_args(arguments)

    if options.background is not None and not QColor(options.background).isValid():
        parser.error(f"{options.background!r} is not a colour")
    if options.height <= 0:
        parser.error("the height must be above 0")
    if not 0.0 < options.speed < float("inf"):
        parser.error("the speed must be above 0")
    try:
        recording = inkfile.read(options.recording)
    except (OSError, inkfile.InkFileError) as error:
        print(f"{options.recording}: {error}", file=sys.stderr)
        return 1
    if recording.problem:
        print(f"{options.recording}: {recording.problem}. The part before it is shown.")
    if options.png is not None:
        return save_picture(recording, options.png, options.height, options.background)
    return show(recording, options.monitor, options.speed)


if __name__ == "__main__":
    sys.exit(main())
