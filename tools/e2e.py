"""The real PC app together with the real phone (gate G3).

    python tools/e2e.py replay    without the phone: recordings, sent at their real speed
    python tools/e2e.py pair      once: pairs the phone with the test copy of the PC app
    python tools/e2e.py run       everything else, about 2 minutes on the phone
    python tools/e2e.py lan       the same connection over the LAN, about 6 minutes
    python tools/e2e.py lost-end  what if the phone's drawing loses its end, about 1 minute
    python tools/e2e.py lan-hud   the latency over the LAN up to the repaint, about 1 minute
    python tools/e2e.py tools     every tool, one by one, about 2 minutes (gate G5)

The PC app runs in this process, with its test data in `.devdata/`. It listens on
this PC only and makes its tunnel to the S24 alone, so no other phone is touched. `lan`
is the exception: it has no window (`--headless`), listens on the LAN as the real app
does, and needs the firewall's rules. `lan-hud` does so with the
overlay on the ASUS. `tools` needs the PC to itself:
it shows a plain window on the ASUS for each picture, holds the nine hotkeys and uses the
clipboard, which it gives back. The app on the phone and its tests are the ones from
`gradlew :app:assembleDebug :app:assembleDebugAndroidTest`.

What was found is written to `evidence/e2e/`. Look at every picture before it is
committed. Exit codes: 0 done, 1 failed, 3 the phone is in use or not there.
"""

from __future__ import annotations

import json
import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import astuple, fields, replace
from datetime import datetime
from html import unescape
from itertools import pairwise
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / part) for part in ("tools", "pc", "pc/tests", "android")]

import numpy as np  # noqa: E402
from phone import Phone as StandIn  # noqa: E402
from PySide6.QtCore import QObject, Qt, QTimer, Signal  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import desktop  # noqa: E402
import device  # noqa: E402
import evidence as pictures  # noqa: E402
from inkline import app as app_module  # noqa: E402
from inkline import config, headless, inkfile, replay, winapi  # noqa: E402
from inkline.document import Document  # noqa: E402
from inkline.latency import NS_PER_MS, figures  # noqa: E402
from inkline.protocol import STROKE_GHOST, Mode, Sample, Samples  # noqa: E402
from inkline.server import LOOPBACK, PairingView, Server  # noqa: E402
from inkline.session import Session  # noqa: E402

EVIDENCE = ROOT / "evidence" / "e2e"
TEST_DATA = ROOT / ".devdata"
APK = ROOT / "android" / "app" / "build" / "outputs" / "apk" / "debug" / "app-debug.apk"
PC_NAME = "Test PC"
TEST_APK = pictures.TEST_APK
PNG_FOLDER = TEST_DATA / "Pictures"
MINUTES = {"pair": 3, "run": 10, "lan": 8, "lan-hud": 2, "lost-end": 3, "tools": 5}
LIMIT_S = 10 * 60
"""The PC app's windows and hotkeys never stay longer than this, whatever has gone wrong."""
PORT = 47800
PATIENCE_S = 20.0
ROUNDS = 3
RECORDINGS = [ROOT / "fixtures" / "ink" / f"{name}.ink" for name in (
    "fast_curves", "pressure_ramp", "hover_and_erase"
)] + [ROOT / "evidence" / "phone" / "recording.ink"]  # fmt: skip
WORDS = ROOT / "android" / "app" / "src" / "main" / "res" / "values" / "strings.xml"
CABLE_TARGET_MS, LAN_TARGET_MS = 35.0, 60.0
"""R35. A round with a p95 above it has to be explained, not repeated until it is gone."""
BEAT_S = 0.01
FAR = "ink somewhere else, in px"
FAR_SHARE = 0.002
BACKDROP_S = 0.2
"""Until the plain window and the overlay above it are on the screen."""
OTHER_BOARD = (1000, 900)
"""A size for the Board window that isn't 16:9."""
HOTKEYS = {
    "18-latency": "hud",
    "19-hotkey-latency": "ghost",
    "20-hotkey-ghost-ink": "overlay",
    "21-hotkey-overlay": "overlay",
    "22-hotkey-overlay-again": "clear",
    "23-hotkey-clear": "undo",
    "24-hotkey-undo": "redo",
    "25-hotkey-redo": "undo",
    "26-hotkey-undo-again": "mode",
    "27-hotkey-board": "save_png",
    "28-hotkey-picture": "mode",
}
"""What is pressed after each of these moments. Not "next monitor": tests may draw on the
ASUS only, so `test_app.py` tries that one with monitors that aren't there."""
MOMENTS = [
    "01-colours-and-sizes", "02-side-button-erases", "03-eraser-end-erases",
    "04-two-fingers-undo", "05-three-fingers-redo", "06-undo", "07-redo", "08-clear",
    "09-ghost-ink-halfway", "10-ghost-ink-gone", "11-overlay-hidden", "12-overlay-shown",
    "13-board", "14-board-in-another-shape", "15-picture-of-the-board", "16-overlay-again",
    "17-picture-of-the-overlay", *HOTKEYS, "29-hotkey-overlay-mode",
]  # fmt: skip
"""The meetings in `WithThePcTest.kt`, in its order."""


# --- the PC app


class Beat:
    """Runs in one thread of the PC app all the time. The longest pause is how long
    that thread had to wait for its turn, whatever the phone and the network did."""

    def __init__(self) -> None:
        self._at: list[int] = []
        self.goes_on = True

    def tick(self) -> None:
        self._at.append(time.perf_counter_ns())

    def longest_pause_ms(self) -> float:
        self.goes_on = False
        return round(max(b - a for a, b in pairwise(self._at)) / NS_PER_MS, 1)


class Pc:
    """What the steps can do with the PC app, with and without its windows."""

    session: Session
    server: Server

    def __init__(self) -> None:
        self._arrived: list[tuple[int, Samples]] = []

    def _soon(self, call: Callable[[], None]) -> None:
        """Runs it in the thread that owns the drawing, after everything that has arrived."""
        raise NotImplementedError

    def ask(self, question: Callable[[], object]):
        answers: queue.Queue = queue.Queue()

        def answer() -> None:
            try:
                answers.put((question(), None))
            except Exception as error:
                answers.put((None, error))

        self._soon(answer)
        value, error = answers.get(timeout=PATIENCE_S)
        if error is not None:
            raise error
        return value

    def wait(self, question: Callable[[], object], what: str, patience_s: float = PATIENCE_S):
        return until(lambda: self.ask(question), what, patience_s)

    def drawing(self) -> list:
        return self.ask(lambda: described(self.session.document))

    def connected(self) -> None:
        self.wait(lambda: self.session.link and self.session.link.welcomed.is_set(), "a phone")

    def cut(self) -> None:
        """As if the network had gone: the connection ends without a goodbye."""
        server = self.server
        server._loop.call_soon_threadsafe(lambda: server._link[1].transport.abort())

    def _note_arrivals(self) -> None:
        """The moment at which the samples leave the network, before the drawing gets them."""
        original = self.server._tell

        def tell(method: Callable, *arguments: object) -> None:
            if isinstance(arguments[-1] if arguments else None, Samples):
                self._arrived.append((time.perf_counter_ns(), arguments[-1]))
            original(method, *arguments)

        self.server._tell = tell

    def _until_here(self) -> list[int]:
        clock = self.session.link.clock
        return [at - clock.to_pc(s.t_ns) for at, message in self._arrived for s in message.samples]


class Quiet(Pc):
    """`python -m inkline --headless --lan` in this process: no window, no hotkey, no adb."""

    def __init__(self, folder: Path, *options: str) -> None:
        super().__init__()
        os.environ[config.DATA_DIR_VARIABLE] = str(folder)
        chosen = app_module.options(["--headless", "--lan", *options])
        self.app = headless.Headless(app_module.with_options(config.load()[0], chosen), folder)
        self.session, self.server = self.app.session, self.app.server
        self.pairing = PairingView(0, False)
        self.app.pairing_changed = lambda view: setattr(self, "pairing", view)
        self.addresses: list[str] = []
        """Never to be printed or saved."""
        self.app.listening_on = lambda addresses: setattr(self, "addresses", list(addresses))
        self._note_arrivals()

    def during(self, work: Callable[[], None]) -> None:
        problems: list[BaseException] = []
        commands: queue.Queue = queue.Queue()

        def steps() -> None:
            try:
                until(lambda: self.addresses, "an address on the LAN")
                work()
            except BaseException as error:
                problems.append(error)
            commands.put("quit")

        threading.Thread(target=steps, daemon=True).start()
        self.app.run(iter(commands.get, None))
        if problems:
            raise problems[0]

    def _soon(self, call: Callable[[], None]) -> None:
        self.app._calls.put(call)

    def over_the_lan(self) -> bool:
        """Whether the phone's end of the connection is another computer than this one."""
        end = self.server._link[1].remote_address[0]
        return end != LOOPBACK and end not in self.addresses

    def new_figures(self) -> None:
        def clear() -> None:
            self._arrived.clear()
            for part in (self.app.screen.latency._requested, self.app.screen.latency._waiting):
                part.clear()

        self.ask(clear)

    def figures(self) -> dict:
        return self.ask(
            lambda: {
                "pen sample to arrival at the PC": shown(self._until_here()),
                "pen sample to the PC's drawing": shown(self.app.screen.latency._requested),
                "the clocks may be wrong by ms": round(
                    self.session.link.clock.error_ns / NS_PER_MS, 2
                ),
            }
        )


class Desk(QObject, Pc):
    """The real tray app, in the main thread. The steps run beside it."""

    _asked = Signal(object)

    def __init__(self, folder: Path, *options: str, lan: bool = False) -> None:
        self._application = QApplication.instance() or QApplication(sys.argv[:1])
        QObject.__init__(self)
        Pc.__init__(self)
        self._options = options if lan else ("--loopback", "--no-mdns", *options)
        self._folder = folder
        self._asked.connect(lambda question: question(), Qt.ConnectionType.QueuedConnection)
        self.inkline: app_module.Inkline | None = None

    def during(self, work: Callable[[], None]) -> None:
        """Starts the app, does `work` in another thread, and ends the app."""
        os.environ[config.DATA_DIR_VARIABLE] = str(self._folder)
        problems: list[BaseException] = []
        original = app_module.Inkline.connect_phones

        def steps() -> None:
            try:
                work()
            except BaseException as error:
                problems.append(error)
            self._asked.emit(QApplication.quit)

        def connect_phones(inkline, connection) -> None:
            self.inkline = inkline
            original(inkline, connection)
            self._note_arrivals()
            QTimer.singleShot(0, threading.Thread(target=steps, daemon=True).start)

        app_module.Inkline.connect_phones = connect_phones
        try:
            with desktop.time_limit(LIMIT_S):
                code = app_module.main(self._options)
        finally:
            app_module.Inkline.connect_phones = original
        if problems:
            raise problems[0]
        expect(code == 0, f"the PC app ended with {code}")

    def _soon(self, call: Callable[[], None]) -> None:
        self._asked.emit(call)

    @property
    def session(self) -> Session:
        return self.inkline.session

    @property
    def server(self) -> Server:
        return self.inkline.connection.server

    def _watch_the_threads(self) -> None:
        """Called in the window's thread. Windows wakes a thread every 16 ms at worst."""
        window, network = self._beats = Beat(), Beat()
        timer = self._timer = QTimer(self, timerType=Qt.TimerType.PreciseTimer)
        timer.timeout.connect(window.tick)
        timer.start(round(BEAT_S * 1000))
        loop = self.server._loop

        def again() -> None:
            network.tick()
            if network.goes_on:
                loop.call_later(BEAT_S, again)

        loop.call_soon_threadsafe(again)

    def new_figures(self) -> None:
        def clear() -> None:
            self._arrived.clear()
            self._watch_the_threads()
            latency = self.inkline.stage.latency
            for part in (latency._requested, latency._painted, latency._waiting):
                part.clear()

        self.ask(clear)

    def figures(self) -> dict:
        def read() -> dict:
            latency, link = self.inkline.stage.latency, self.session.link
            self._timer.stop()
            window, network = self._beats
            return {
                "pen sample to arrival at the PC": shown(self._until_here()),
                "pen sample to repaint request": shown(latency._requested),
                "pen sample to end of repaint": shown(latency._painted),
                "the clocks may be wrong by ms": round(link.clock.error_ns / NS_PER_MS, 2),
                "longest pause of the PC's network thread, ms": network.longest_pause_ms(),
                "longest pause of the PC's window thread, ms": window.longest_pause_ms(),
            }

        return self.ask(read)

    def picture(self, height: int) -> np.ndarray:
        """The overlay as it paints itself, on the phone's background."""

        def grab() -> QImage:
            seen = self.inkline.stage.overlay.grab().toImage()
            painted = QImage(seen.size(), QImage.Format.Format_RGB888)
            painted.fill(QColor(*pictures.GROUND))
            painter = QPainter(painted)
            painter.drawImage(0, 0, seen)
            painter.end()
            return painted.scaledToHeight(height, Qt.TransformationMode.SmoothTransformation)

        return as_pixels(self.ask(grab))

    def press(self, name: str) -> None:
        """What Windows sends for a hotkey. No key is pressed, because others work at this PC."""
        number = [field.name for field in fields(config.Hotkeys)].index(name) + 1
        window = self.ask(lambda: int(self.inkline.hotkeys.winId()))
        expect(
            desktop.user32.PostMessageW(window, winapi.WM_HOTKEY, number, 0),
            f"Windows didn't take the hotkey {name}",
        )

    def screenshot(self) -> tuple[np.ndarray, str]:
        """What the PC shows of Inkline, and how that was photographed.

        The overlay is photographed on the real screen, over a plain window of our own,
        because it lets everything below shine through. The board, and either of them on
        a locked PC, is photographed the way OBS does it.
        """
        stage, rect = self.inkline.stage, desktop.asus().rect

        def show() -> desktop.Backdrop:
            backdrop = desktop.Backdrop(rect)
            backdrop.show()
            if stage.overlay.isVisible():
                stage.overlay.pen_arrived()  # It comes to the front again.
            return backdrop

        if stage.mode is Mode.OVERLAY and desktop.out_of_reach() is None:
            backdrop = self.ask(show)
            try:
                time.sleep(BACKDROP_S)
                return desktop.grab(rect), "the real screen"
            finally:
                self.ask(backdrop.close)
        view = stage.view
        place = self.ask(lambda: winapi.window_rect(int(view.winId())))
        if not self.ask(view.isVisible):
            return np.zeros((place.height, place.width, 3), int), "no window there"
        picture = self.ask(
            lambda: desktop.capture(int(view.winId()), place.width, place.height, whole=True)
        )
        return picture, "the window alone"

    def drawn(self, height: int) -> np.ndarray:
        """The drawing that a saved picture would show, that high."""

        def paint() -> QImage:
            image = self.inkline.stage.picture()
            painted = QImage(image.size(), QImage.Format.Format_RGB888)
            painted.fill(QColor(*pictures.GROUND))
            painter = QPainter(painted)
            painter.drawImage(0, 0, image)
            painter.end()
            return painted.scaledToHeight(height, Qt.TransformationMode.SmoothTransformation)

        return as_pixels(self.ask(paint))


def as_pixels(picture: QImage | bytes) -> np.ndarray:
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder, "picture.png")
        if isinstance(picture, bytes):
            path.write_bytes(picture)
        else:
            picture.save(str(path))
        return pictures.pixels(path)


def shown(times_ns) -> dict | None:
    found = figures(times_ns)
    return found and {
        "samples": found.count,
        "p50_ms": round(found.p50_ms, 1),
        "p95_ms": round(found.p95_ms, 1),
        "worst_ms": round(max(times_ns) / NS_PER_MS, 1),
    }


def described(document: Document) -> list:
    return [
        (hex(s.begin.stroke_id), astuple(s.begin)[3:], [tuple(p) for p in s.samples], s.complete)
        for s in document.visible()
    ]


def expect(right: object, what: str) -> None:
    if not right:
        raise AssertionError(what)


def until(question: Callable[[], object], what: str, patience_s: float = PATIENCE_S):
    end = time.monotonic() + patience_s
    while not (answer := question()):
        expect(time.monotonic() < end, f"waited {patience_s:.0f} s in vain for {what}")
        time.sleep(0.05)
    return answer


def save(name: str, report: dict) -> None:
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    text = json.dumps(report, indent=2, ensure_ascii=False)
    (EVIDENCE / name).write_text(text + "\n", encoding="utf-8", newline="\n")
    print(text)


def keep_rounds(report: dict) -> None:
    """Every run stays in the file, so that a bad one isn't replaced by a better one."""
    path = EVIDENCE / "injected.json"
    runs = json.loads(path.read_text("utf-8")) if path.exists() else []
    rounds = report["pen on the phone, injected with adb"]
    runs.append({"when": report["when"], "connection": report["connection"], "rounds": rounds})
    path.write_text(json.dumps(runs, indent=2) + "\n", encoding="utf-8", newline="\n")


def conditions() -> dict:
    return {
        "when": f"{datetime.now():%Y-%m-%d %H:%M}",
        "screen of the PC": desktop.out_of_reach() or "in use",
    }


# --- recordings, sent by a stand-in for the phone in a process of its own


def send(port: int, phone_id: str, token: str, path: Path) -> None:
    """The other process. Prints how late it was itself, and what should have arrived."""
    recording = inkfile.read(path)
    phone = StandIn(port, "Replay")
    phone.phone_id, phone.token = phone_id, token
    phone.hello()

    def listen() -> None:
        while phone.next(timeout=60) is not None:
            pass

    threading.Thread(target=listen, daemon=True).start()
    time.sleep(1.5)  # For the first PINGs, which set the clock.
    player = replay.Player(recording)
    started = time.perf_counter_ns()
    late = []
    while (due := player.next_at_ns) is not None:
        wait = due - (time.perf_counter_ns() - started)
        if wait > 0:
            time.sleep(wait * 1e-9)
            continue
        for _, message in player.advance_to(due):
            if isinstance(message, Samples):
                samples = tuple(
                    Sample(started + player.elapsed_at(s.t_ns), *s[1:]) for s in message.samples
                )
                message = replace(message, samples=samples)
            phone.say(message)
            late.append(time.perf_counter_ns() - started - due)
    time.sleep(1.0)
    print(json.dumps({"of which the sender was late": shown(late)}), flush=True)
    sys.stdin.read()


def replay_all() -> None:
    report: dict = conditions() | {"recordings": {}}
    with tempfile.TemporaryDirectory() as folder:
        os.environ[config.DATA_DIR_VARIABLE] = folder
        config.save_settings("monitor", desktop.asus().id._asdict())
        config.save_settings("usb", {"enabled": False})
        phone = StandIn(0)
        desk = Desk(Path(folder), "--port", "0")

        def one(path: Path) -> dict:
            port = desk.inkline.connection.server.port
            desk.new_figures()
            command = [
                sys.executable,
                __file__,
                "send",
                str(port),
                phone.phone_id,
                phone.token,
                path,
            ]
            pipe = subprocess.PIPE
            with subprocess.Popen(command, stdin=pipe, stdout=pipe, text=True) as sender:
                late = json.loads(sender.stdout.readline())
                found = desk.figures() | late
                sender.stdin.close()  # It stays connected until then.
            wanted = described(replay.to_document(inkfile.read(path)))
            untimed = [[tuple(p[1:]) for p in s[2]] for s in wanted]
            there = [[tuple(p[1:]) for p in s[2]] for s in desk.drawing()]
            expect(there == untimed, f"{path.name}: another drawing has arrived")
            return found

        def work() -> None:
            desk.inkline.connection.phones.add(phone.phone_id, "Replay", phone.token)
            desk.ask(desk.inkline.pairing.close)
            for path in RECORDINGS:
                report["recordings"][path.name] = [one(path) for _ in range(ROUNDS)]

        desk.during(work)
    save("replay.json", report)
    explain_late_rounds(
        f"{name} round {number}: {found}"
        for name, rounds in report["recordings"].items()
        for number, found in enumerate(rounds, 1)
        if found["pen sample to end of repaint"]["p95_ms"] > CABLE_TARGET_MS
    )


def explain_late_rounds(rounds) -> None:
    if late := list(rounds):
        raise AssertionError("p95 is above the target, find out why:\n" + "\n".join(late))


# --- the phone


def words(name: str, *arguments: object) -> str:
    """A text of the phone app, as its `strings.xml` has it."""
    texts = {each.get("name"): each for each in ElementTree.parse(WORDS).getroot()}
    found = texts[name]
    if found.tag == "plurals":
        found = next(each for each in found if each.get("quantity") == "other")
    text = found.text
    for number, argument in enumerate(arguments, 1):
        text = re.sub(rf"%{number}\$[a-z]", str(argument), text)
    return text


class Hand:
    """Uses Inkline on the phone the way somebody would."""

    def __init__(self, phone: device.Phone) -> None:
        self.phone = phone
        self.target = (0, 0, 0, 0)

    def texts(self) -> dict[str, tuple[int, int]]:
        """What Inkline shows, and where. Nothing else is ever read. If a text is there twice,
        the one in a control counts: the status can have the same words as the panel's title."""
        found, controls, buttons = {}, set(), []
        if not self.phone.has_focus():
            return found
        screen = self.phone.adb("exec-out", "uiautomator dump /dev/tty")
        for node in re.findall(r"<node [^>]*>", screen):
            if f'package="{device.APP}"' not in node:
                continue
            left, top, right, bottom = map(int, re.findall(r"\d+", node.split('bounds="')[1])[:4])
            if 'clickable="true"' in node:
                buttons.append((left, top, right, bottom))
            in_a_button = any(
                a <= left and b <= top and right <= c and bottom <= d for a, b, c, d in buttons
            )
            for name in ("text", "content-desc"):
                if text := unescape(re.search(rf' {name}="([^"]*)"', node)[1]):
                    place = ((left + right) // 2, (top + bottom) // 2)
                    if text not in found or (in_a_button and text not in controls):
                        found[text] = place
                    if in_a_button:
                        controls.add(text)
        return found

    def sees(self, *wanted: str) -> str:
        def look() -> str | None:
            seen = self.texts()
            return next((text for text in wanted if text in seen), None)

        return until(look, f"{' or '.join(wanted)} on the phone")

    def tap(self, text: str) -> None:
        self.sees(text)
        self.phone.input("tap", *self.texts()[text])

    def open_connection(self) -> None:
        """Opens the panel behind the status, whatever the status says."""
        self.tap(
            self.sees(
                words("not_connected"),
                words("connected_by_cable", PC_NAME),
                words("looking_for", PC_NAME),
                words("connected", PC_NAME),
            )
        )
        self.sees(words("type_address"))

    def look(self, name: str) -> np.ndarray:
        path = EVIDENCE / name
        self.phone.screenshot(path)
        return pictures.pixels(path)

    def find_target(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "screen.png")
            self.phone.screenshot(path)
            self.target = pictures.target(pictures.pixels(path))

    def place(self, x: float, y: float) -> tuple[int, int]:
        left, top, right, bottom = self.target
        return round(left + x * (right - left)), round(top + y * (bottom - top))

    def swipe(self, start: tuple, end: tuple, ms: int) -> None:
        self.phone.input("stylus", "swipe", *self.place(*start), *self.place(*end), ms)

    def zigzag(self, y: float) -> None:
        steps = [(0.3 + 0.06 * i, y + 0.07 * (-1) ** (i // 2)) for i in range(9)]
        self.phone.input("stylus", "motionevent", "DOWN", *self.place(*steps[0]))
        for step in steps[1:]:
            self.phone.input("stylus", "motionevent", "MOVE", *self.place(*step))
        self.phone.input("stylus", "motionevent", "UP", *self.place(*steps[-1]))

    def drawing(self) -> list:
        """From the file in which the app keeps its drawing."""
        folder = "files/drawing"
        names = self.phone.adb("shell", f"run-as {device.APP} ls {folder}").split()
        kept = [name for name in names if name.startswith("drawing-")]
        expect(len(kept) == 1, f"one kept drawing, not {len(kept)}")
        data = self.phone.adb(
            "exec-out", f"run-as {device.APP} cat {folder}/{kept[0]}", binary=True
        )
        recording = inkfile.from_bytes(data)
        document = Document(on_pc=False)
        for _, message in recording.records:
            document.apply(message, from_pc=getattr(message, "seq", 0) == 0)
        for stroke in document.visible():
            if stroke.begin.flags & STROKE_GHOST:  # From an earlier run, so it has faded.
                document.left[stroke.begin.stroke_id] = 0.0
        return described(document)

    def stays_awake(self) -> dict:
        """The locks that Android holds for Inkline."""
        screen = self.phone.adb("shell", "dumpsys power | grep SCREEN_BRIGHT_WAKE_LOCK || true")
        wifi = self.phone.adb("shell", "dumpsys wifi | grep -F 'WifiLock{Inkline' || true")
        return {"screen": device.APP in screen, "wifi": bool(wifi.strip())}


def same_drawing(desk: Desk, hand: Hand, strokes: int, what: str) -> dict:
    """Every stroke, with every sample, in the same order and without a double."""
    until(lambda: desk.drawing() == hand.drawing(), f"the same drawing on both sides ({what})")
    drawn = desk.drawing()
    expect(len(drawn) == strokes, f"{what}: {len(drawn)} strokes instead of {strokes}")
    expect(all(complete for *_, complete in drawn), f"{what}: a stroke isn't complete")
    found = {"strokes": len(drawn), "samples": sum(len(samples) for _, _, samples, _ in drawn)}
    print(f"{what}: the same on both sides, {found}", flush=True)
    return found


def same_place(desk: Desk, hand: Hand, name: str) -> dict:
    screen = hand.look(f"{name}-phone.png")
    left, top, right, bottom = pictures.target(screen)
    ours = screen[top:bottom, left:right]
    theirs = desk.picture(bottom - top)
    pictures.save(theirs, EVIDENCE / f"{name}-pc.png")
    width = min(ours.shape[1], theirs.shape[1])
    expect(abs(ours.shape[1] - theirs.shape[1]) <= 1, "the target has another shape")
    masks = [pictures.ink(picture[:, :width]) for picture in (ours, theirs)]
    far = pictures.unmatched(*masks)
    expect(masks[0].any() and not far, f"{far} px of the ink are somewhere else on the PC")
    return {
        "ink on the phone in px": int(masks[0].sum()),
        "ink on the PC in px": int(masks[1].sum()),
        f"further than {pictures.TOLERANCE_PX} px apart": far,
    }


def use_test_copy(phone: device.Phone, lan: bool = False) -> None:
    """The settings of the test copy: the ASUS, and a tunnel to this phone alone."""
    os.environ[config.DATA_DIR_VARIABLE] = str(TEST_DATA)
    config.save_settings("monitor", desktop.asus().id._asdict())
    config.save_settings("usb", {"only": phone.address})
    config.save_settings("connection", {"name": PC_NAME, "lan": lan, "discovery": lan})
    config.save_settings("png", {"folder": str(PNG_FOLDER)})


def pair(phone: device.Phone) -> None:
    use_test_copy(phone)
    hand = Hand(phone)
    desk = Desk(TEST_DATA)
    report = conditions()

    def show_code() -> str:
        desk.wait(lambda: desk.inkline.pairing.code, "a code on the PC")
        hand.sees(words("type_code"))
        return desk.ask(lambda: desk.inkline.pairing.code)

    def click(button) -> None:
        desk.wait(button.isEnabled, "a button that can be clicked")
        desk.ask(button.click)

    def work() -> None:
        window = desk.inkline.pairing
        for paired in desk.inkline.connection.phones.all():
            desk.inkline.connection.server.forget(paired.phone_id)
        desk.ask(desk.inkline.pair)
        phone.launch()
        hand.open_connection()
        if hand.sees(words("forget"), words("usb_cable")) == words("forget"):
            hand.tap(words("forget"))

        # The address by hand, a wrong code, and Deny.
        hand.tap(words("type_address"))
        hand.sees(words("connect"))
        phone.input("text", "127.0.0.1:47800")
        time.sleep(0.5)
        hand.look("pair-1-address.png")
        hand.tap(words("connect"))
        code = show_code()
        phone.input("text", "111111" if code != "111111" else "222222")
        hand.sees(words("wrong_code", 2))
        hand.look("pair-2-wrong-code.png")
        phone.input("text", code)
        hand.sees(words("code_matches"))
        hand.look("pair-3-code-matches.png")
        click(window._deny)
        hand.sees(words("pairing_failed"))
        hand.look("pair-4-denied.png")
        expect(not desk.inkline.connection.phones.all(), "a denied phone was paired")
        hand.tap(words("close"))
        report["address by hand, wrong code, right code, Deny"] = "not paired"

        # The cable, the right code, and Allow.
        if not desk.ask(lambda: window._view.seconds_left > 0):
            desk.ask(window.start)
        hand.tap(words("usb_cable"))
        phone.input("text", show_code())
        hand.sees(words("code_matches"))
        click(window._allow)
        desk.connected()
        hand.sees(words("connected_by_cable", PC_NAME))
        hand.look("pair-5-paired.png")
        expect(len(desk.inkline.connection.phones.all()) == 1, "the phone wasn't kept")
        report["cable, right code, Allow"] = "paired and connected"

    desk.during(work)
    save("pair.json", report)


def run(phone: device.Phone) -> None:
    use_test_copy(phone)
    hand = Hand(phone)
    report = conditions() | {"connection": "adb reverse, over wireless adb"}
    desk = Desk(TEST_DATA)
    strokes = 0

    def came_back(since: float) -> float:
        desk.connected()
        return round(time.monotonic() - since, 1)

    def first() -> None:
        nonlocal strokes
        since = time.monotonic()
        phone.launch()
        report["both started, seconds until connected without a code"] = came_back(since)
        time.sleep(1)
        hand.find_target()
        desk.ask(desk.session.clear)  # What an earlier run left.
        until(lambda: not hand.drawing(), "an empty drawing on the phone")
        report["while connected"] = hand.stays_awake()
        expect(all(report["while connected"].values()), "the screen or the Wi-Fi may doze")

        hand.zigzag(0.4)
        hand.swipe((0.3, 0.6), (0.7, 0.75), 400)
        hand.swipe((0.7, 0.85), (0.3, 0.85), 400)
        strokes = 3
        report["drawn live"] = same_drawing(desk, hand, strokes, "drawn live")
        report["at the same place"] = same_place(desk, hand, "live")

        report["undo, redo and clear on the PC"] = "followed by the phone"
        desk.ask(desk.session.clear)
        until(lambda: not hand.drawing(), "the PC's clear on the phone")
        desk.ask(desk.session.undo)
        until(lambda: len(hand.drawing()) == strokes, "the PC's undo on the phone")
        same_drawing(desk, hand, strokes, "after clear and undo on the PC")

        report["pen on the phone, injected with adb"] = injected()

        # The connection breaks in the middle of a line.
        line = threading.Thread(target=hand.swipe, args=((0.3, 0.3), (0.7, 0.35), 2500))
        line.start()
        time.sleep(1.2)
        link = desk.session.link
        since = time.monotonic()
        desk.cut()
        desk.wait(lambda: desk.session.link not in (None, link), "the phone to come back")
        report["cut in the middle of a line, seconds until connected again"] = came_back(since)
        line.join()
        strokes += 1
        report["after the cut"] = same_drawing(desk, hand, strokes, "after the cut")

    def injected() -> list[dict]:
        """The HUD is on, as it would be for somebody who looks at the figures."""
        nonlocal strokes
        desk.ask(lambda: desk.session.show_hud(True))
        rounds = []
        for number in range(ROUNDS):
            desk.new_figures()
            for i in range(4):
                y = 0.45 + 0.1 * i
                hand.swipe((0.35, y), (0.75, y + 0.02 * number), 1000)
            strokes += 4
            time.sleep(1.5)
            rounds.append(desk.figures())
        hand.look("hud-phone.png")
        pictures.save(
            desk.picture(desk.inkline.stage.overlay.target_size()[1]), EVIDENCE / "hud-pc.png"
        )
        desk.ask(lambda: desk.session.show_hud(False))
        return rounds

    def second() -> None:
        nonlocal strokes
        since = time.monotonic()
        report["the PC app started again, seconds until connected"] = came_back(since)
        report["drawn while the PC app was closed"] = same_drawing(
            desk, hand, strokes, "drawn while the PC app was closed"
        )
        # The app on the phone ends in the middle of a line, without a warning.
        line = threading.Thread(target=ignore, args=(hand.swipe, (0.3, 0.9), (0.7, 0.9), 2500))
        line.start()
        time.sleep(1.2)
        phone.adb("shell", f"am force-stop {device.APP}")
        line.join()
        desk.wait(lambda: desk.session.link is None, "the phone to be gone")
        since = time.monotonic()
        phone.launch()
        report["the phone app started again, seconds until connected"] = came_back(since)
        strokes += 1
        report["after the phone app was stopped in the middle of a line"] = same_drawing(
            desk, hand, strokes, "after the phone app was stopped"
        )
        report["at the same place at the end"] = same_place(desk, hand, "end")

    # The PC app ends in the middle of a line, and the pen goes on.
    line = None

    def first_and_then_a_line() -> None:
        nonlocal line, strokes
        first()
        line = threading.Thread(target=hand.swipe, args=((0.3, 0.25), (0.7, 0.2), 2500))
        line.start()
        strokes += 1
        time.sleep(1.2)

    desk.during(first_and_then_a_line)
    line.join()
    hand.sees(words("looking_for", PC_NAME))
    hand.zigzag(0.5)
    strokes += 1
    hand.look("waiting-phone.png")
    report["while not connected"] = hand.stays_awake()
    expect(not any(report["while not connected"].values()), "the screen is still kept on")
    desk.during(second)
    save("phone.json", report)
    keep_rounds(report)
    explain_late_rounds(
        str(found)
        for found in report["pen on the phone, injected with adb"]
        if found["pen sample to end of repaint"]["p95_ms"] > CABLE_TARGET_MS
    )


def wifi_band(phone: device.Phone) -> str:
    return phone.adb("shell", "dumpsys wifi | grep -o -m 1 'Frequency: [0-9]*MHz' || true").strip()


def lan(phone: device.Phone) -> None:
    """R23. The phone is on Wi-Fi. It may never be led to the PC by adb here."""
    use_test_copy(phone, lan=True)
    hand = Hand(phone)
    report = conditions() | {
        "connection": "LAN, the phone on Wi-Fi and the PC on Ethernet",
        "the phone's Wi-Fi": wifi_band(phone),
    }
    strokes = 0
    tunnel = f"tcp:{PORT}"

    def tunnels() -> int:
        """How many lead to Inkline's port. Other apps' ones stay as they are."""
        return phone.adb("reverse", "--list").count(f" {tunnel} ")

    def came_over_the_lan(pc: Quiet, since: float) -> float:
        pc.connected()
        took = round(time.monotonic() - since, 1)
        expect(pc.ask(pc.over_the_lan), "the connection doesn't come from the LAN")
        expect(not tunnels(), "there is a tunnel, so this proves nothing")
        return took

    def forget_and_pair(pc: Quiet, choose: Callable[[], None]) -> None:
        hand.open_connection()
        if words("forget") in hand.texts():
            hand.tap(words("forget"))
        hand.sees(words("usb_cable"))
        pc.server.open_pairing()
        choose()
        hand.sees(words("type_code"))
        phone.input("text", until(lambda: pc.pairing.code, "a code on the PC"))
        hand.sees(words("code_matches"))
        until(lambda: pc.pairing.matched, "the match on the PC")
        pc.server.decide(True)

    def start_again() -> None:
        """With the panel closed, so that the status is the only place with the PC's name."""
        phone.adb("shell", f"am force-stop {device.APP}")
        phone.launch()

    def status() -> str:
        return hand.sees(words("connected", PC_NAME), words("connected_by_cable", PC_NAME))

    def with_discovery() -> None:
        nonlocal strokes
        # Paired over the cable, the phone knows the PC but not its address.
        if tunnels():
            phone.adb("reverse", "--remove", tunnel)
        phone.reverse(PORT, PORT)
        phone.launch()
        forget_and_pair(first, lambda: hand.tap(words("usb_cable")))
        first.connected()
        expect(not first.ask(first.over_the_lan), "the cable is a tunnel")
        phone.adb("reverse", "--remove", tunnel)
        phone._tunnels.clear()
        since = time.monotonic()
        start_again()
        report["found with mDNS, seconds from starting the app until connected"] = (
            came_over_the_lan(first, since)
        )
        expect(status() == words("connected", PC_NAME), "the phone doesn't say that it is the LAN")
        report["the phone's status"] = status()
        report["while connected"] = hand.stays_awake()
        expect(all(report["while connected"].values()), "the screen or the Wi-Fi may doze")

        hand.find_target()
        first.ask(first.session.clear)  # What an earlier run left.
        until(lambda: not hand.drawing(), "an empty drawing on the phone")
        hand.zigzag(0.4)
        hand.swipe((0.3, 0.6), (0.7, 0.75), 400)
        strokes = 2
        report["drawn live"] = same_drawing(first, hand, strokes, "drawn live")
        hand.look("lan-1-connected.png")

        rounds = report["pen on the phone, injected with adb"] = []
        for number in range(ROUNDS):
            first.new_figures()
            for i in range(4):
                hand.swipe((0.35, 0.5 + 0.1 * i), (0.75, 0.5 + 0.1 * i + 0.02 * number), 1000)
            strokes += 4
            time.sleep(1.5)
            rounds.append(first.figures())
        report["after those"] = same_drawing(first, hand, strokes, "after the measurements")

        line = threading.Thread(target=hand.swipe, args=((0.3, 0.3), (0.7, 0.35), 2500))
        line.start()
        time.sleep(1.2)
        link = first.session.link
        since = time.monotonic()
        first.cut()
        first.wait(lambda: first.session.link not in (None, link), "the phone to come back")
        report["cut in the middle of a line, seconds until connected again"] = came_over_the_lan(
            first, since
        )
        line.join()
        strokes += 1
        report["after the cut"] = same_drawing(first, hand, strokes, "after the cut")

        # Pairing over the LAN, with the PC from the phone's list.
        forget_and_pair(first, lambda: hand.tap(PC_NAME))
        came_over_the_lan(first, time.monotonic())
        report["chosen from the list, right code, Allow"] = "paired and connected"

    def without_discovery() -> None:
        nonlocal strokes
        since = time.monotonic()
        report["the PC app started again without mDNS, seconds until connected"] = (
            came_over_the_lan(second, since)
        )
        report["then the PC has"] = same_drawing(second, hand, strokes, "after a new start")
        start_again()  # It forgets what was announced before.
        second.connected()

        def type_the_address() -> None:
            expect(PC_NAME not in hand.texts(), "the PC is still announced")
            hand.tap(words("type_address"))
            hand.sees(words("connect"))
            phone.input("text", second.addresses[0])  # Not in any picture.
            time.sleep(0.5)
            hand.tap(words("connect"))

        forget_and_pair(second, type_the_address)
        came_over_the_lan(second, time.monotonic())
        report["address typed by hand, right code, Allow"] = "paired and connected"
        start_again()
        came_over_the_lan(second, time.monotonic())
        hand.swipe((0.3, 0.2), (0.7, 0.2), 400)
        strokes += 1
        report["drawn at the end"] = same_drawing(second, hand, strokes, "drawn at the end")
        report["the phone's status at the end"] = status()
        hand.look("lan-2-address-by-hand.png")

    first = Quiet(TEST_DATA)
    first.during(with_discovery)
    until(lambda: not any(hand.stays_awake().values()), "the screen and the Wi-Fi to be let go")
    report["after the PC app has quit"] = hand.stays_awake()
    second = Quiet(TEST_DATA, "--no-mdns")
    second.during(without_discovery)
    report["tunnels to Inkline's port at the end"] = tunnels()
    save("lan.json", report)
    explain_late_rounds(
        str(found)
        for found in report["pen on the phone, injected with adb"]
        if found["pen sample to the PC's drawing"]["p95_ms"] > LAN_TARGET_MS
    )


def lost_end(phone: device.Phone) -> None:
    """R28 and R38 after the phone's storage was full: its file of the drawing is cut off, and
    the PC has more than the phone. Then the PC is cleared while the phone is away, and begins
    again before it is back. The headless PC app, a tunnel of adb, and no window."""
    hand, report = Hand(phone), {}
    use_test_copy(phone)
    phone.reverse(PORT, PORT)

    def in_the_app(command: str) -> str:
        return phone.adb("shell", f'run-as {device.APP} sh -c "{command}"').strip()

    def line(y: float) -> None:
        hand.swipe((0.3, y), (0.7, y), 300)

    def same(pc: Quiet, what: str, strokes: int) -> None:
        def agree() -> bool:
            there, here = hand.drawing(), pc.drawing()
            return len(there) == strokes and there == here

        until(agree, f"{what}: {strokes} strokes on both sides")
        report[what] = f"{strokes} strokes on both sides"

    def steps() -> None:
        phone.launch()
        pc.connected()
        time.sleep(1)
        hand.find_target()
        pc.ask(pc.session.clear)
        same(pc, "cleared", 0)
        line(0.3)
        same(pc, "one line", 1)
        [name] = in_the_app("ls files/drawing").split()
        path = f"files/drawing/{name}"
        length = int(in_the_app(f"stat -c %s {path}"))
        for y in (0.4, 0.5, 0.6, 0.7):
            line(y)
        same(pc, "four more", 5)
        phone.adb("shell", f"am force-stop {device.APP}")
        pc.wait(lambda: pc.session.link is None, "the phone to be gone")
        in_the_app(f"head -c {length} {path} > files/drawing/cut && mv files/drawing/cut {path}")
        phone.launch()
        pc.connected()
        same(pc, "the phone's file cut off after the first line, and the app started again", 1)
        for y in (0.45, 0.55, 0.65):
            line(y)
        same(pc, "three new lines", 4)
        pc.ask(pc.session.clear)
        same(pc, "cleared", 0)
        line(0.35)
        line(0.65)
        same(pc, "two lines", 2)
        phone.adb("shell", f"am force-stop {device.APP}")
        pc.wait(lambda: pc.session.link is None, "the phone to be gone")
        pc.ask(pc.session.clear)

    def begun_again() -> None:
        phone.launch()
        pc.connected()
        same(pc, "cleared on the PC while the phone was away, and Inkline started again", 0)
        line(0.5)
        same(pc, "a new line", 1)
        pc.ask(pc.session.undo)
        pc.ask(pc.session.undo)
        same(pc, "that line and the clear undone on the PC", 2)
        pc.ask(pc.session.clear)
        same(pc, "cleared at the end", 0)

    for work in (steps, begun_again):
        pc = Quiet(TEST_DATA, "--loopback", "--no-mdns")
        pc.addresses = ["this PC only"]
        pc.app.listening_on = lambda _: None
        pc.during(work)
    save("lost-end.json", report)


def lan_hud(phone: device.Phone) -> None:
    """R35 over Wi-Fi, with the overlay's own figures. `lan` has to have run before."""
    use_test_copy(phone, lan=True)
    config.save_settings("usb", {"only": "no phone"})  # So the PC app makes no tunnel.
    hand, desk = Hand(phone), Desk(TEST_DATA, lan=True)
    rounds: list[dict] = []

    def no_tunnel() -> None:
        expect(not phone.adb("reverse", "--list").strip(), "there is a tunnel")

    def work() -> None:
        phone.launch()
        desk.connected()
        end = desk.ask(lambda: desk.server._link[1].remote_address[0])
        expect(end != LOOPBACK, "the connection doesn't come from the LAN")
        no_tunnel()
        hand.sees(words("connected", PC_NAME))
        hand.find_target()
        desk.ask(desk.session.clear)
        until(lambda: not hand.drawing(), "an empty drawing on the phone")
        desk.ask(lambda: desk.session.show_hud(True))
        for number in range(ROUNDS):
            desk.new_figures()
            for i in range(4):
                y = 0.45 + 0.1 * i
                hand.swipe((0.35, y), (0.75, y + 0.02 * number), 1000)
            time.sleep(1.5)
            rounds.append(desk.figures())
        no_tunnel()
        same_drawing(desk, hand, 4 * ROUNDS, "after the measurements")
        hand.look("lan-3-hud-phone.png")
        desk.ask(lambda: desk.session.show_hud(False))

    try:
        desk.during(work)
    finally:
        use_test_copy(phone)
    save(
        "lan-hud.json",
        conditions()
        | {
            "connection": "LAN, the phone on Wi-Fi and the PC on Ethernet",
            "`adb reverse --list` of the phone, before and after": "empty",
            "the phone's Wi-Fi": wifi_band(phone),
            "pen on the phone, injected with adb": rounds,
        },
    )
    explain_late_rounds(
        str(found)
        for found in rounds
        if found["pen sample to end of repaint"]["p95_ms"] > LAN_TARGET_MS
    )


def tools(phone: device.Phone) -> None:
    """R12 to R22, R36 and R51: `WithThePcTest` uses every tool on the phone, and both sides
    stop at each moment for a picture and a comparison."""
    use_test_copy(phone)
    desk = Desk(TEST_DATA)
    report = conditions() | {"connection": "adb reverse, over wireless adb", "moments": {}}
    out = EVIDENCE / "tools"
    out.mkdir(parents=True, exist_ok=True)
    folder = "files/meet"
    answers: list[str] = []

    def on_the_phone(command: str, **options: object):
        return phone.adb("exec-out", f"run-as {device.APP} sh -c '{command}'", **options)

    def test() -> None:
        command = f"am instrument -w -e pc yes -e class {device.APP}.WithThePcTest"
        try:
            answers.append(phone.adb("shell", f"{command} {pictures.RUNNER}", timeout=240))
        except Exception as error:
            answers.append(str(error))

    def saved() -> list[Path]:
        return sorted(PNG_FOLDER.glob("*.png"), key=lambda path: path.stat().st_mtime_ns)

    def wait_for_the_phone(moment: str) -> dict[str, float]:
        """The strokes that the phone shows now, and how strong each is."""
        note = f"{folder}/at-{moment}"
        end = time.monotonic() + 2 * PATIENCE_S
        while True:
            found = on_the_phone(
                f"i=0; while [ ! -e {note} ] && [ $i -lt 40 ]; do sleep 0.05; i=$((i+1)); done; "
                f"[ -e {note} ] && echo here && cat {note} || true"
            ).split()
            if found:
                pairs = zip(found[1::2], found[2::2], strict=True)
                return {hex(int(stroke, 16)): round(float(left), 2) for stroke, left in pairs}
            expect(not answers, f"the test on the phone ended before {moment}: {answers}")
            expect(time.monotonic() < end, f"waited in vain for the phone at {moment}")

    def on_the_pc() -> dict:
        stage, session = desk.inkline.stage, desk.session
        document = session.document
        return {
            "strokes": {
                hex(s.begin.stroke_id): round(document.left.get(s.begin.stroke_id, 1.0), 2)
                for s in document.visible()
            },
            "mode": session.mode.name,
            "overlay on the screen": stage.overlay.isVisible(),
            "board on the screen": stage.board.isVisible(),
            "ghost ink": session.ghost,
            "HUD": session.hud,
            "shape": round(stage.aspect, 3),
        }

    def half_faded() -> bool:
        return any(
            s.begin.flags & STROKE_GHOST
            and desk.session.document.left.get(s.begin.stroke_id, 1) < 0.55
            for s in desk.session.document.visible()
        )

    def one(moment: str) -> None:
        fading = moment == "09-ghost-ink-halfway"
        if fading:  # Each side waits for the middle by its own clock.
            desk.wait(half_faded, "a half-faded stroke")
            state, (picture, how) = desk.ask(on_the_pc), desk.screenshot()
        theirs = wait_for_the_phone(moment)
        if not fading:
            desk.wait(lambda: list(on_the_pc()["strokes"]) == list(theirs), f"the same ({moment})")
            if moment == "28-hotkey-picture":
                until(lambda: len(saved()) == 3, "the picture that the hotkey saves")
            state, (picture, how) = desk.ask(on_the_pc), desk.screenshot()
        expect(list(state["strokes"]) == list(theirs), f"{moment}: {state} and {theirs}")
        shot = as_pixels(on_the_phone(f"cat files/evidence/{moment}.png", binary=True))
        found = {"strokes on the phone": theirs, "the PC": state, "the PC's picture": how}
        if theirs and not fading:
            found |= compare(moment, shot)
        side_by_side(shot, picture, out / f"{moment}.png")
        report["moments"][moment] = found
        print(moment, json.dumps(found, ensure_ascii=False), flush=True)

    def compare(moment: str, shot: np.ndarray) -> dict[str, int]:
        """R7: what is inside the phone's outline is where the PC has it."""
        left, top, right, bottom = pictures.target(shot)
        shape = (right - left) / (bottom - top)
        wanted = desk.ask(lambda: desk.inkline.stage.aspect)
        expect(abs(shape - wanted) < 0.01, f"{moment}: the outline is {shape}, not {wanted}")
        ours, theirs = shot[top:bottom, left:right], desk.drawn(bottom - top)
        width = min(ours.shape[1], theirs.shape[1])
        masks = [pictures.ink(each[:, :width]) for each in (ours, theirs)]
        expect(masks[0].any(), f"{moment}: no ink on the phone")
        return {"ink on the phone, in px": int(masks[0].sum()), FAR: pictures.unmatched(*masks)}

    def work() -> None:
        on_the_phone(f"rm -rf {folder} files/evidence")
        runner = threading.Thread(target=test, daemon=True)
        runner.start()
        for moment in MOMENTS:
            one(moment)
            on_the_phone(f"touch {folder}/go-{moment}")
            if moment == "13-board":
                desk.ask(lambda: desk.inkline.stage.board.resize(*OTHER_BOARD))
            if key := HOTKEYS.get(moment):
                time.sleep(0.2)
                desk.press(key)
        latency = desk.inkline.stage.latency
        report["pen sample to repaint request"] = desk.ask(lambda: shown(latency._requested))
        runner.join()
        expect("OK (1 test)" in answers[0], f"the test on the phone: {answers[0][-3000:]}")

    for old in saved():
        old.unlink()
    phone.wake()
    told: list[str] = []
    tell = app_module.Tray.tell
    # Windows would show it on top of the next picture.
    app_module.Tray.tell = lambda tray, text: told.append(text)
    try:
        with desktop.clipboard_kept():
            desk.during(work)
            report["the last picture is on the clipboard"] = same_as_clipboard(saved()[-1])
    finally:
        app_module.Tray.tell = tell
    report["told by the tray"] = [text.replace(str(PNG_FOLDER), "<folder>") for text in told]
    names = ("board, from the phone", "overlay, from the phone", "board, by hotkey")
    expect(len(saved()) == len(names), f"{len(saved())} saved pictures")
    report["saved pictures"] = {}
    for number, (name, path) in enumerate(zip(names, saved(), strict=True), 1):
        image = QImage(str(path))
        report["saved pictures"][name] = {
            "size": [image.width(), image.height()],
            "a corner without ink, with its opacity": list(image.pixelColor(2, 2).getRgb()),
        }
        (out / f"saved-{number}.png").write_bytes(path.read_bytes())
        path.unlink()
    save("tools.json", report)
    # The PC's drawing is enlarged to the phone's size, which blurs the thin end of a line.
    far = {
        name: found[FAR]
        for name, found in report["moments"].items()
        if found.get(FAR, 0) > FAR_SHARE * found.get("ink on the phone, in px", 0)
    }
    expect(not far, f"ink at another place on the PC: {far}")


def same_as_clipboard(path: Path) -> bool:
    there = QApplication.clipboard().image().convertToFormat(QImage.Format.Format_ARGB32)
    return there == QImage(str(path)).convertToFormat(QImage.Format.Format_ARGB32)


def side_by_side(phone: np.ndarray, pc: np.ndarray, path: Path, height: int = 720) -> None:
    """The phone on the left, the PC on the right, at the same moment."""
    both = []
    for picture in (phone, pc):
        data = np.ascontiguousarray(picture.astype(np.uint8))
        rows, columns, _ = data.shape
        image = QImage(data.data, columns, rows, 3 * columns, QImage.Format.Format_RGB888)
        both.append(image.scaledToHeight(height, Qt.TransformationMode.SmoothTransformation))
    gap = height // 36
    canvas = QImage(both[0].width() + gap + both[1].width(), height, QImage.Format.Format_RGB888)
    canvas.fill(QColor("white"))
    painter = QPainter(canvas)
    painter.drawImage(0, 0, both[0])
    painter.drawImage(both[0].width() + gap, 0, both[1])
    painter.end()
    canvas.save(str(path))


def ignore(work: Callable, *arguments: object) -> None:
    """For input into an app that is stopped meanwhile."""
    try:
        work(*arguments)
    except device.PhoneError as error:
        print(f"as expected: {error}")


def main(argv: list[str]) -> int:
    if argv[:1] == ["send"]:
        send(int(argv[1]), *argv[2:4], Path(argv[4]))
        return 0
    if argv != ["replay"] and argv not in [[name] for name in MINUTES]:
        # A question must not start work.
        print(__doc__)
        return 2
    try:
        if argv == ["replay"]:
            replay_all()
        else:
            with device.phone(MINUTES[argv[0]]) as phone:
                phone.install(APK, *([TEST_APK] if argv == ["tools"] else []))
                work = {
                    "pair": pair, "run": run, "lan": lan, "lan-hud": lan_hud,
                    "lost-end": lost_end, "tools": tools,
                }  # fmt: skip
                work[argv[0]](phone)
        return 0
    except device.PhoneBusy as busy:
        print(busy, file=sys.stderr)
        return device.NOT_AVAILABLE
    except (AssertionError, device.PhoneError, subprocess.SubprocessError) as error:
        print(f"FAILED: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
