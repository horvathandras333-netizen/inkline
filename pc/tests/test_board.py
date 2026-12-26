"""Board mode, the switch between the two windows, and the saved picture. No window is shown."""

import subprocess
import sys
import time
from dataclasses import replace
from datetime import datetime
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtCore import QSize
from PySide6.QtGui import QCloseEvent, QImage
from test_canvas import ROUNDING_LEVELS, line, pixels, stroke
from test_golden_drawing import play

import desktop
import golden
from inkline import config, picture, protocol, winapi
from inkline.board import contrast
from inkline.protocol import (
    STROKE_GHOST,
    Colour,
    Ghost,
    Hud,
    Mode,
    SavePng,
    SaveStep,
    SetMode,
    ShowOverlay,
    State,
    Stats,
    StrokeEnd,
    Target,
    ToolState,
)
from inkline.renderer import render
from inkline.session import Session
from inkline.stage import Stage

PLAIN = (17, 17, 17, 255)


class Desk:
    """The windows, the session and a phone that only listens."""

    def __init__(self, settings) -> None:
        self.stage = Stage(settings)
        self.stage.overlay.resize(640, 360)
        self.stage.overlay.fit()
        self.session = Session(settings, self.stage, "PC")
        self.stage.board.reshaped.connect(self.session.target_changed)
        self.heard = []
        self.link = SimpleNamespace(
            name="Phone",
            send=self.heard.append,
            clock=SimpleNamespace(to_pc_if_set=lambda t: t, error_ns=0),
        )
        self.session.link = self.link
        self.board = self.stage.board

    def says(self, *messages) -> list:
        """The PC's answers to these messages from the phone."""
        self.heard.clear()
        for message in messages:
            self.session.phone_said(self.link, message)
        return list(self.heard)

    def fixture(self, name: str) -> list:
        """The same with a message from `fixtures/messages`, byte for byte."""
        return self.says(protocol.decode((golden.FIXTURES / f"messages/{name}.bin").read_bytes()))


@pytest.fixture
def desk(app, settings, tmp_path):
    made = Desk(
        replace(
            settings,
            ghost=replace(settings.ghost, seconds=0.4),
            png=config.Png(str(tmp_path / "Pictures" / "Inkline")),
        )
    )
    yield made
    made.stage.overlay.deleteLater()
    made.board.deleteLater()


def as_shown(view) -> np.ndarray:
    return pixels(view.grab().toImage().convertToFormat(QImage.Format.Format_ARGB32_Premultiplied))


def test_the_requests_of_the_phone_reach_the_windows(desk):
    """Every request in the shared fixtures, and STATE says what came of it."""
    session, stage = desk.session, desk.stage
    target, state, _figures = desk.fixture("mode_board")
    assert target == Target(1280 / 720), "the shape comes first, so that no ink is misplaced"
    assert (state.mode, stage.view) == (Mode.BOARD, stage.board)
    assert [type(m) for m in desk.fixture("mode_overlay")] == [Target, State, Stats]
    assert stage.view is stage.overlay
    for name, what, value in (
        ("overlay_hide", "overlay_shown", False), ("overlay_show", "overlay_shown", True),
        ("ghost_on", "ghost", True), ("ghost_off", "ghost", False), ("hud_on", "hud", True),
    ):  # fmt: skip
        [state] = [m for m in desk.fixture(name) if isinstance(m, State)]
        assert getattr(state, what) is getattr(session, what) is value
    hud = as_shown(stage.overlay)
    assert hud.any()
    desk.says(SetMode(Mode.BOARD))
    assert (as_shown(stage.board) != PLAIN).any(), "the HUD goes along to the other window"
    desk.says(Hud(False), ShowOverlay(True), Ghost(False))
    assert (as_shown(stage.board) == PLAIN).all()
    assert desk.fixture("tool_state") == []
    assert isinstance(session.tool, ToolState)
    [answer] = desk.fixture("save_png")
    assert answer == SavePng(SaveStep.SAVED)


ON_PC = [p for p in golden.files("document") if golden.load(p)[0].get("side") != "phone"]


@pytest.mark.parametrize("path", ON_PC, ids=golden.name)
def test_both_windows_show_every_scenario(desk, path):
    """The shared scenarios again, with the window switched after every step."""
    steps = golden.load(path)
    if "side" in steps[0]:
        del steps[0]
    stage, document = desk.stage, desk.stage.document
    for number, step in enumerate(steps):
        if "message" in step and step.get("from") != "pc":
            stage.receive(golden.message(step))
        elif "undo" in step:
            desk.session.undo()
        elif "redo" in step:
            desk.session.redo()
        else:
            play(document, step)
        desk.session.set_mode(Mode((number + 1) % 2))
        canvas = stage.view.canvas
        shown = pixels(stage.picture())
        wanted = pixels(render(document, canvas.width_px, canvas.height_px, stage.view.background))
        assert np.abs(shown - wanted).max() <= ROUNDING_LEVELS, f"after step {number}"


def test_black_ink_can_be_seen_on_the_board(desk):
    """In the same grey as on the phone. Over the PC's screen it stays black."""
    black = (14, 15, 19, 255)
    for message in stroke(1, line(0.25, 0.5, 0.75, 0.5, 40), colour=black, ended=False):
        desk.stage.receive(message)

    def middle() -> tuple:
        image = pixels(desk.stage.picture())
        blue, green, red, alpha = image[image.shape[0] // 2, image.shape[1] // 2]
        return red, green, blue, alpha

    grey = (0x74, 0x78, 0x82, 255)
    assert middle() == black
    desk.session.set_mode(Mode.BOARD)
    assert middle() == grey
    desk.stage.receive(StrokeEnd(9, 1, 40, 0))
    assert middle() == grey, "also once the pen is lifted"
    desk.session.set_mode(Mode.OVERLAY)
    assert middle() == black
    assert contrast(Colour(0, 0, 0), Colour(255, 255, 255)) == pytest.approx(21)


def test_the_board_is_a_normal_window_of_any_shape(desk):
    board, session = desk.board, desk.session
    assert board.target_size() == (1280, 720), "16:9 unless the config says something else"
    window = int(board.winId())
    unusual = (
        winapi.WS_EX_LAYERED | winapi.WS_EX_TRANSPARENT | winapi.WS_EX_TOOLWINDOW
        | winapi.WS_EX_NOACTIVATE | winapi.WS_EX_TOPMOST
    )  # fmt: skip
    assert winapi.ex_style(window) & unusual == 0, "OBS doesn't list such windows"
    assert not winapi.hidden_from_capture(window)
    assert board.windowTitle() == "Inkline Board"

    session.set_mode(Mode.BOARD)
    for message in stroke(1, line(0.25, 0.5, 0.75, 0.5, 40)):
        desk.stage.receive(message)
    desk.heard.clear()
    for width in (1000, 900, 800):  # Somebody drags the edge.
        board.resize(width, 800)
        now = as_shown(board)
        assert (board.canvas.width_px, board.canvas.height_px) == (1280, 720)
        assert now.shape == (800, width, 4)
        assert now[400, round(0.27 * width)].min() > 200, "the drawing is stretched meanwhile"
        assert tuple(now[100, 100]) == PLAIN
    assert desk.heard == []
    assert desktop.wait_until(lambda: desk.heard)
    assert desk.heard == [Target(1.0)]
    assert (board.canvas.width_px, board.canvas.height_px) == (800, 800)
    wanted = pixels(render(desk.stage.document, 800, 800, board.background))
    assert np.abs(as_shown(board) - wanted).max() <= ROUNDING_LEVELS
    board.resize(10, 10)
    assert board.size() == QSize(320, 180)

    closed = []
    board.closed_by_user.connect(lambda: closed.append(True))
    board.closeEvent(QCloseEvent())
    assert not closed, "the app closed it itself"


def test_a_window_capture_sees_the_board(desk):
    """The one test here that opens the window, on the ASUS and for a moment."""
    board, session = desk.board, desk.session
    session.set_mode(Mode.BOARD)
    board.move_to(desktop.asus())
    window = int(board.winId())
    try:
        board.show()
        for message in stroke(1, line(0.1, 0.2, 0.9, 0.8, 60)):
            desk.stage.receive(message)

        def captured() -> bool:
            wanted = pixels(render(desk.stage.document, *board.target_size(), board.background))
            seen = desktop.capture(window, *board.target_size())
            assert np.ptp(wanted) > 200
            return np.abs(seen - wanted[:, :, 2::-1]).max() <= ROUNDING_LEVELS

        assert desktop.wait_until(captured)
        assert desktop.foreground() != window, "it took the focus from another program"
        place = winapi.window_rect(window)
        assert desktop.asus().rect.x < place.x
        assert place.x + place.width < desktop.asus().rect.width, "not in one piece on the ASUS"
        desk.heard.clear()
        board.resize(900, 700)
        assert desktop.wait_until(lambda: desk.heard)
        assert desk.heard == [Target(900 / 700)]
        assert desktop.wait_until(captured)

        # What the cross in its corner does.
        board.closed_by_user.connect(lambda: session.set_mode(Mode.OVERLAY))
        desktop.user32.PostMessageW(window, desktop.WM_CLOSE, 0, 0)
        assert desktop.wait_until(lambda: session.mode is Mode.OVERLAY)
        assert not board.isVisible()
    finally:
        board.hide()


def ghost(stroke_id, points, now_ns):
    begin, *rest, end = stroke(stroke_id, points)
    yield replace(begin, flags=STROKE_GHOST)
    yield from rest
    yield replace(end, t_ns=now_ns)


def test_ghost_ink_fades_in_both_windows_and_the_timer_rests(desk):
    stage = desk.stage
    across = line(0.1, 0.5, 0.9, 0.5, 40)
    for mode in (Mode.OVERLAY, Mode.BOARD):
        desk.session.set_mode(mode)
        empty = pixels(stage.picture())
        middle = empty.shape[0] // 2, empty.shape[1] // 2
        for message in ghost(10 + mode, across, time.perf_counter_ns()):
            stage.receive(message, lambda t: t)
        strengths = []

        def look(strengths=strengths, middle=middle, empty=empty):
            strengths.append(pixels(stage.picture())[middle][0] - empty[middle][0])
            return strengths[-1] == 0

        assert desktop.wait_until(look)
        assert strengths == sorted(strengths, reverse=True)
        assert len(set(strengths)) > 5, "it fades in steps"
        assert desktop.wait_until(lambda: not stage._fading.isActive())
        assert (pixels(stage.picture()) == empty).all()
        assert stage.document.visible() == []


# --- the saved picture

# Reads the clipboard as any other program does.
OTHER_PROGRAM = """
from PySide6.QtWidgets import QApplication
app = QApplication([])
image = app.clipboard().image()
print(image.width(), image.height(), *(image.pixelColor(x, 180).name(image.pixelColor(x, 180)
      .NameFormat.HexArgb) for x in (10, 320)))
"""


def test_the_picture_is_on_the_clipboard_for_other_programs(desk, clipboard):
    for message in stroke(1, line(0.25, 0.5, 0.75, 0.5, 40), colour=(255, 91, 53, 255)):
        desk.stage.receive(message)
    text = desk.stage.save_picture()
    assert "is on the clipboard and in" in text
    other = subprocess.Popen(
        [sys.executable, "-c", OTHER_PROGRAM], stdout=subprocess.PIPE, text=True
    )
    try:
        assert desktop.wait_until(lambda: other.poll() is not None)
    finally:
        if other.poll() is None:
            other.kill()
    *size, beside, ink = other.stdout.read().split()
    assert (size, beside[:3], ink) == (["640", "360"], "#00", "#ffff5b35"), "see-through beside it"


def test_the_picture_file(desk, monkeypatch, tmp_path):
    monkeypatch.setattr(picture, "copy", lambda image: False)
    stage, session = desk.stage, desk.session
    folder = tmp_path / "Pictures" / "Inkline"
    for message in stroke(1, line(0.25, 0.5, 0.75, 0.5, 40), colour=(255, 91, 53, 255)):
        stage.receive(message)
    desk.says(Hud(True))
    stage.receive(golden.message(golden.load(golden.FIXTURES / "messages/hover.json")))
    assert "It couldn't be put on the clipboard." in stage.save_picture()
    session.set_mode(Mode.BOARD)
    stage.save_picture()
    first, second = sorted(folder.iterdir(), key=lambda path: path.stat().st_mtime_ns)
    seen, solid = QImage(str(first)), QImage(str(second))
    assert (seen.size(), solid.size()) == (QSize(640, 360), QSize(1280, 720))
    ink = (255, 91, 53, 255)
    assert [seen.pixelColor(*at).getRgb() for at in ((320, 180), (10, 180))] == [ink, (0,) * 4]
    assert [solid.pixelColor(*at).getRgb() for at in ((640, 360), (20, 360))] == [ink, PLAIN]
    drawing = pixels(render(stage.document, 640, 360))
    shown = pixels(seen.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied))
    assert np.abs(shown - drawing).max() <= ROUNDING_LEVELS, "the ring and the HUD stay out of it"

    # The name says when, and no picture is ever written over.
    now = datetime(2026, 12, 25, 18, 5, 9)
    places = [picture.save(seen, str(folder), now) for _ in range(3)]
    assert [path.name for path in places] == [
        "Inkline 2026-12-25 18.05.09.png", "Inkline 2026-12-25 18.05.09 (2).png",
        "Inkline 2026-12-25 18.05.09 (3).png",
    ]  # fmt: skip

    told = []
    stage.picture_failed.connect(told.append)
    stage._folder = str(first / "not a folder")
    assert desk.says(SavePng(SaveStep.PLEASE)) == [SavePng(SaveStep.FAILED)]
    assert told[0].startswith("The picture couldn't be saved (")
    assert len(list(folder.iterdir())) == 5
