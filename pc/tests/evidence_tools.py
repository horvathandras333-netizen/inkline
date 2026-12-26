"""Shows every PC tool at work and keeps the pictures in `evidence/pc/`. Run by hand:

    python pc/tests/evidence_tools.py

The real app runs for about 20 seconds on the ASUS, on port 47802 and for this PC only.
A phone made of Python tells it what to do, over the real connection. The nine default
hotkeys are held for that time, but no key is pressed. What was on the clipboard is put
back. Each picture is taken of Inkline's own windows alone, as OBS does it, so that
nothing else can be in it, and that works on a locked PC too. If the PC is unlocked,
the overlay is also photographed on the real screen, over a plain window. Look at each
picture before it is committed.
"""

from __future__ import annotations

import json
import math
import os
import queue
import sys
import tempfile
import threading
import time
import traceback
from dataclasses import asdict, fields
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "pc"))

import numpy as np  # noqa: E402
from phone import Phone  # noqa: E402
from PySide6.QtCore import QObject, Qt, QTimer, Signal  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

import desktop  # noqa: E402
from inkline import app as app_module  # noqa: E402
from inkline import config, winapi  # noqa: E402
from inkline.identity import Phones  # noqa: E402
from inkline.protocol import (  # noqa: E402
    STROKE_GHOST,
    Colour,
    Ghost,
    Hud,
    Mode,
    Sample,
    Samples,
    SavePng,
    SaveStep,
    SetMode,
    State,
    StrokeBegin,
    StrokeEnd,
    Target,
)

OUT = ROOT / "evidence" / "pc"
PORT = 47802
LIMIT_S = 90
"""It takes about 20 seconds. After this it closes everything and ends with an error."""
GRACE_S = 15
BATCH, EVERY_NS = 4, 2_000_000
"""The pen: so many samples in a message, and the time from one to the next."""
CLOCK_NS = 2_000_000
COLOURS = {
    "bone": (242, 240, 234), "lapis-light": (135, 150, 255), "vermilion": (255, 91, 53),
}  # fmt: skip


def save(pixels: np.ndarray, name: str) -> None:
    data = pixels.astype(np.uint8).tobytes()
    height, width = pixels.shape[:2]
    QImage(data, width, height, 3 * width, QImage.Format.Format_RGB888).save(str(OUT / name))
    print("saved", OUT / name, f"{width} x {height}")


class Desk(QObject):
    """The app as `python -m inkline` starts it, in the main thread. `work` runs beside it."""

    _asked = Signal(object)

    def __init__(self, work) -> None:
        super().__init__()
        self._asked.connect(lambda question: question(), Qt.ConnectionType.QueuedConnection)
        self._work = work
        self.inkline: app_module.Inkline | None = None
        self.told: list[str] = []
        self.problem: BaseException | None = None
        self._thread = threading.Thread(target=self._steps, daemon=True)

    def run(self) -> None:
        original = app_module.Inkline.connect_phones
        tell = app_module.Tray.tell

        def connect_phones(inkline, connection) -> None:
            self.inkline = inkline
            original(inkline, connection)
            # Not `Thread(...).start` here: with a delay, a QTimer doesn't keep the thread.
            QTimer.singleShot(300, self._thread.start)

        app_module.Inkline.connect_phones = connect_phones
        app_module.Tray.tell = lambda tray, text: self.told.append(text)
        limit = QTimer(self, singleShot=True, interval=LIMIT_S * 1000)
        limit.timeout.connect(self._too_long)
        limit.start()
        try:
            assert app_module.main(["--loopback", "--no-mdns", "--port", str(PORT)]) == 0
        finally:
            limit.stop()
            app_module.Inkline.connect_phones = original
            app_module.Tray.tell = tell
        if self.problem is not None:
            raise self.problem

    def _too_long(self) -> None:
        frame = sys._current_frames().get(self._thread.ident)
        where = "".join(traceback.format_stack(frame)) if frame else "it never began"
        self.problem = TimeoutError(f"not done after {LIMIT_S} s. The steps stood here: {where}")
        QApplication.quit()

    def _steps(self) -> None:
        try:
            self._work(self)
        except BaseException as error:
            self.problem = error
        self._asked.emit(QApplication.quit)

    def ask(self, question):
        """Runs in the Qt thread, after everything that has arrived."""
        answers: queue.Queue = queue.Queue()

        def answer() -> None:
            try:
                answers.put((question(), None))
            except Exception as error:
                answers.put((None, error))

        self._asked.emit(answer)
        value, error = answers.get(timeout=desktop.PATIENCE_S)
        if error is not None:
            raise error
        return value

    def wait(self, question, what: str) -> None:
        until = time.monotonic() + desktop.PATIENCE_S
        while not self.ask(question):
            assert time.monotonic() < until, f"waited in vain for {what}"
            time.sleep(0.01)

    def press(self, name: str) -> None:
        """What Windows sends for a hotkey. No key is pressed, because others work at this PC."""
        number = [field.name for field in fields(config.Hotkeys)].index(name) + 1
        window = self.ask(lambda: int(self.inkline.hotkeys.winId()))
        assert desktop.user32.PostMessageW(window, winapi.WM_HOTKEY, number, 0)
        time.sleep(0.1)


class Pen:
    def __init__(self, phone: Phone) -> None:
        self.phone = phone

    def wave(self, y: float, colour: str, width: float, *, flags: int = 0, x0=0.08, x1=0.92) -> int:
        """A wave from left to right, with the pressure rising and falling."""
        phone = self.phone
        stroke_id = time.perf_counter_ns()
        look = (Colour(*COLOURS[colour]), width / 4, width, 0.7, 3.0, 30.0, 10.0)
        phone.do(StrokeBegin(phone.next_seq(), stroke_id, flags, *look))
        count = 240
        for first in range(0, count, BATCH):
            time.sleep(BATCH * EVERY_NS / 1e9)
            newest = phone.now_ns()
            samples = tuple(
                Sample(
                    newest - (first + BATCH - 1 - i) * EVERY_NS, x0 + (x1 - x0) * i / count,
                    y + 0.05 * math.sin(i / 14), 0.55 + 0.4 * math.sin(i / 37), 0.0, 0.0,
                )
                for i in range(first, first + BATCH)
            )  # fmt: skip
            phone.do(Samples(phone.next_seq(), stroke_id, 0, samples))
        phone.do(StrokeEnd(phone.next_seq(), stroke_id, count, phone.now_ns()))
        return stroke_id


def show_everything(desk: Desk, phone: Phone, folder: Path, report: dict) -> None:
    pen = Pen(phone)
    inkline, session, stage = desk.inkline, desk.inkline.session, desk.inkline.stage

    def seen() -> list[int]:
        return [stroke.begin.stroke_id for stroke in session.document.visible()]

    def same(strokes: list[int], what: str) -> None:
        desk.wait(lambda: session.last_seq == phone.seq and seen() == strokes, what)
        until = time.monotonic() + desktop.PATIENCE_S
        while phone_sees() != strokes:
            assert time.monotonic() < until, f"the phone doesn't show {what}"
            phone.next()

    def phone_sees() -> list[int]:
        return [stroke.begin.stroke_id for stroke in phone.document.visible()]

    def asks(message, **wanted) -> State:
        phone.say(message)
        while True:
            state = phone.wait_for(State)
            if all(getattr(state, name) == value for name, value in wanted.items()):
                return state

    phone.hello()
    report["target of the overlay"] = phone.wait_for(Target).aspect
    asks(Hud(True), hud=True)
    # This phone answers a PING only while it listens. The app on the phone always does.
    while desk.ask(lambda: not session.link.clock.is_set or session.link.clock.error_ns > CLOCK_NS):
        phone.next()
    bone = pen.wave(0.25, "bone", 0.0025)
    lapis = pen.wave(0.45, "lapis-light", 0.005)
    vermilion = pen.wave(0.65, "vermilion", 0.01)
    same([bone, lapis, vermilion], "three strokes")
    phone.erase(lapis)
    same([bone, vermilion], "the stroke eraser")
    phone.undo()
    same([bone, lapis, vermilion], "undo on the phone")
    phone.redo()
    same([bone, vermilion], "redo on the phone")
    desk.press("undo")
    same([bone, lapis, vermilion], "undo on the PC")
    report["undo, redo and the stroke eraser"] = "both sides show the same strokes"
    time.sleep(1.2)  # The next figures of the HUD.
    overlay = desk.ask(lambda: int(stage.overlay.winId()))
    size = desk.ask(stage.overlay.target_size)
    save(desk.ask(lambda: desktop.capture(overlay, *size, whole=True)), "tools-overlay-hud.png")
    if desktop.out_of_reach() is None:
        with_backdrop(desk, "tools-screen-hud.png")

    asks(Ghost(True), ghost=True)
    ghost = pen.wave(0.85, "vermilion", 0.01, flags=STROKE_GHOST)
    lifted = time.perf_counter()
    time.sleep(1.5 - (time.perf_counter() - lifted))
    half = desk.ask(lambda: desktop.capture(overlay, *size, whole=True))
    left = desk.ask(lambda: stage.document.left[ghost])
    whole = np.array(COLOURS["vermilion"])
    below = half[round(size[1] * 0.78) :]
    report["ghost ink 1.5 s after the pen was lifted"] = {
        "left by the clock": round(left, 2),
        "strength in the picture": round(float(below.max(axis=(0, 1))[0] / whole[0]), 2),
    }
    save(half, "tools-ghost-halfway.png")
    if desktop.out_of_reach() is None:
        with_backdrop(desk, "tools-screen-ghost.png")
    desk.wait(lambda: seen() == [bone, lapis, vermilion], "the ghost to be gone")
    report["ghost ink gone after s"] = round(time.perf_counter() - lifted, 2)
    empty = desk.ask(lambda: desktop.capture(overlay, *size, whole=True))
    report["pixels left of it"] = int((empty[round(size[1] * 0.78) :] > 0).any(axis=2).sum())

    phone.say(SavePng(SaveStep.PLEASE))
    assert phone.wait_for(SavePng).step == SaveStep.SAVED
    phone.say(SetMode(Mode.BOARD))
    report["target of the board"] = phone.wait_for(Target).aspect
    assert phone.wait_for(State).mode == Mode.BOARD
    # The phone made of Python doesn't fade ghost ink, so only the PC is asked.
    desk.wait(lambda: seen() == [bone, lapis, vermilion], "the same drawing on the board")
    time.sleep(1.2)
    board = desk.ask(lambda: int(stage.board.winId()))
    place = desk.ask(lambda: winapi.window_rect(board))
    report["the board's window"] = list(place)
    picture = desk.ask(lambda: desktop.capture(board, place.width, place.height, whole=True))
    save(picture, "tools-board.png")
    phone.say(SavePng(SaveStep.PLEASE))
    assert phone.wait_for(SavePng).step == SaveStep.SAVED
    pictures = sorted(folder.iterdir(), key=lambda path: path.stat().st_mtime_ns)
    for name, path in zip(("overlay", "board"), pictures, strict=True):
        image = QImage(str(path))
        corner = image.pixelColor(2, image.height() - 3)
        report[f"saved in {name} mode"] = {
            "size": [image.width(), image.height()], "corner": list(corner.getRgb())
        }  # fmt: skip
        (OUT / f"tools-saved-{name}.png").write_bytes(path.read_bytes())

    states = {}
    for name in ("mode", "overlay", "overlay", "ghost", "hud", "clear", "undo", "save_png"):
        desk.press(name)
        states[f"{len(states) + 1}. {name}"] = desk.ask(
            lambda: {
                "mode": session.mode.name, "overlay shown": session.overlay_shown,
                "overlay visible": stage.overlay.isVisible(), "ghost": session.ghost,
                "hud": session.hud, "strokes": len(seen()), "pictures": len(list(folder.iterdir())),
            }
        )  # fmt: skip
    report["hotkeys"] = states
    report["told by the tray"] = [text.replace(str(folder), "<folder>") for text in desk.told]

    def menu() -> None:
        widget = inkline.tray.menu
        widget.adjustSize()
        QWidget.grab(widget).save(str(OUT / "tray-menu.png"))

    desk.ask(menu)


def with_backdrop(desk: Desk, name: str) -> None:
    """The real screen, with a plain window of our own below the overlay."""
    rect = desktop.asus().rect

    def show():
        window = desktop.Backdrop(rect)
        window.show()
        desk.inkline.stage.overlay.pen_arrived()
        return window

    window = desk.ask(show)
    time.sleep(0.15)
    corner = desktop.grab(winapi.PixelRect(rect.x, rect.y, 4, 4))
    seen = desktop.grab(rect)
    desk.ask(window.close)
    if np.ptp(corner) <= desktop.BLEND_LEVELS:
        save(seen, name)


def main() -> int:
    monitor = desktop.asus()
    OUT.mkdir(parents=True, exist_ok=True)
    data = ROOT / ".devdata"
    data.mkdir(exist_ok=True)
    report = {"the PC was": desktop.out_of_reach() or "unlocked", "monitor": monitor.name}
    with tempfile.TemporaryDirectory(dir=data) as folder:
        os.environ[config.DATA_DIR_VARIABLE] = folder
        pictures = Path(folder, "Pictures")
        config.save_settings("monitor", monitor.id._asdict())
        config.save_setting("usb", "enabled", False)
        config.save_setting("png", "folder", str(pictures))
        phone = Phone(PORT, "Test phone")
        Phones(Path(folder)).add(phone.phone_id, phone.name, phone.token)
        application = QApplication(sys.argv[:1])
        application.setQuitOnLastWindowClosed(False)
        report["hotkeys in the config"] = asdict(config.load()[0].hotkeys)
        desk = Desk(lambda desk: show_everything(desk, phone, pictures, report))
        with desktop.time_limit(LIMIT_S + GRACE_S), desktop.clipboard_kept():
            desk.run()
    text = json.dumps(report, indent=2, ensure_ascii=False)
    (OUT / "tools.json").write_text(text + "\n", encoding="utf-8", newline="\n")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
