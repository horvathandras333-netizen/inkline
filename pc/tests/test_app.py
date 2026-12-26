"""The tray app with made-up monitors. The overlay itself is never shown here."""

import json
import os
import re
import subprocess
import sys
import tomllib
from dataclasses import asdict, fields, replace
from pathlib import Path
from types import SimpleNamespace

from PySide6.QtWidgets import QApplication
from test_monitors import ACER, OLED, TV

import desktop
import inkline
from desktop import pump, wait_until
from inkline import app as app_module
from inkline import config, winapi
from inkline.hotkeys import parse
from inkline.identity import Phones
from inkline.protocol import Colour, Mode, Sample, Samples, StrokeBegin, StrokeEnd

SOURCES = sorted(Path(inkline.__file__).parent.glob("**/*.py"))


DOT = (
    StrokeBegin(1, 1, 0, Colour(255, 255, 255), 0.01, 0.02, 0.7, 3.0, 30.0, 10.0),
    Samples(2, 1, 0, (Sample(0, 0.25, 0.75, 1.0, 0, 0),)),
    StrokeEnd(3, 1, 1, 1),
)


def menu(inkline):
    actions = inkline.tray.menu.actions()
    picker = actions[0].menu().actions()
    return actions, {action.text(): action for action in picker}


def test_the_menu_shows_the_state_and_changes_it(started, monkeypatch):
    inkline = started([TV, ACER, OLED])
    actions, picker = menu(inkline)
    assert [a.text() for a in actions if a.text() and a.isVisible()] == [
        "Monitor", "Phone", "Mode", "Show overlay", "Ghost ink", "Latency HUD",
        "Clear", "Save PNG", "Settings", "Quit Inkline",
    ]  # fmt: skip
    by_name = {a.text(): a for a in [*actions, *actions[2].menu().actions()]}
    assert list(picker) == ["LG TV SSCR2", "VG270U P", "XG27AQDMG"]
    assert [a.text() for a in picker.values() if a.isChecked()] == ["XG27AQDMG"]
    assert inkline.monitor == OLED
    shown = inkline.shown
    assert (shown.overlay[-1], shown.board[-1]) == (True, False)

    by_name["Board"].trigger()
    assert inkline.session.mode is Mode.BOARD
    assert (shown.overlay[-1], shown.board[-1]) == (False, True)
    inkline.stage.board.closed_by_user.emit()
    assert inkline.session.mode is Mode.OVERLAY, "closing the board goes back to the overlay"
    assert (by_name["Overlay"].isChecked(), by_name["Board"].isChecked()) == (True, False)
    assert (shown.overlay[-1], shown.board[-1]) == (True, False)

    session = inkline.session
    for name, state in (("Show overlay", "overlay_shown"), ("Ghost ink", "ghost"),
                        ("Latency HUD", "hud")):  # fmt: skip
        before = getattr(session, state)
        assert by_name[name].isChecked() is before
        by_name[name].trigger()
        assert getattr(session, state) is by_name[name].isChecked() is not before
    assert shown.overlay[-1] is False
    session.show_overlay(True)  # As the phone does it.
    assert by_name["Show overlay"].isChecked()

    for message in DOT:
        inkline.stage.receive(message)
    by_name["Clear"].trigger()
    assert session.document.visible() == []

    by_name["Settings"].trigger()
    assert shown.windows == [inkline.settings]

    quits = []
    monkeypatch.setattr(QApplication, "quit", lambda *_: quits.append(True))
    inkline.tray.quit_wanted.disconnect()
    inkline.tray.quit_wanted.connect(lambda: quits.append(True))
    actions[-1].trigger()
    assert quits == [True]


def test_a_picked_monitor_is_remembered_by_its_identity(started, tmp_path):
    inkline = started([TV, ACER, OLED])
    menu(inkline)[1]["VG270U P"].trigger()
    assert inkline.monitor == ACER
    assert inkline.stage.overlay.target_size() == (2560, 1440)
    saved = tomllib.loads((config.data_dir() / "config.toml").read_text(encoding="utf-8"))
    assert saved == {"monitor": ACER.id._asdict()}

    # Another start, with other numbers, places and order.
    moved = ACER._replace(rect=ACER.rect._replace(x=2560, width=1920, height=1080))
    again = started([OLED, moved], config.load()[0])
    assert again.monitor == moved
    assert again.stage.overlay.target_size() == (1920, 1080)
    assert again.told == []


def test_a_monitor_that_goes_and_comes_back(started):
    monitors = [ACER, OLED]
    inkline = started(monitors)
    inkline.pick_monitor(ACER)
    monitors.remove(ACER)
    inkline.look_at_monitors()
    assert inkline.monitor == OLED
    assert len(inkline.told) == 1
    assert "VG270U P isn't connected, so the overlay is on XG27AQDMG" in inkline.told[0]
    inkline.look_at_monitors()
    assert len(inkline.told) == 1, "said once is enough"

    monitors.append(ACER)
    inkline.look_at_monitors()
    assert inkline.monitor == ACER
    assert inkline.told[1:] == ["The overlay is back on VG270U P."]

    monitors.clear()
    inkline.look_at_monitors()
    assert inkline.monitor is None
    assert inkline.shown.overlay[-1] is False
    monitors += [OLED, ACER]
    inkline.look_at_monitors()
    assert inkline.monitor == ACER
    assert inkline.shown.overlay[-1] is True


def test_the_drawing_stays_when_the_monitor_changes(started):
    """Strokes are shares of the target, whichever that is."""
    inkline = started([TV, OLED])
    for message in DOT:
        inkline.stage.receive(message)
    for monitor, at in ((TV, (1024, 1620)), (OLED, (640, 1080))):
        inkline.pick_monitor(monitor)
        canvas = inkline.stage.overlay.canvas
        assert (canvas.width_px, canvas.height_px) == monitor.rect[2:]
        assert canvas._finished.pixelColor(*at).alpha() == 255
        place = winapi.window_rect(int(inkline.stage.overlay.winId()))
        assert (place.x, place.y) != monitor.rect[:2] or monitor == OLED, "a real window moved"


def test_screens_that_change_are_looked_at_once_things_are_quiet(app, started, settings):
    quick = replace(settings, monitor=replace(settings.monitor, settle_ms=200))
    monitors = [OLED]
    inkline = started(monitors, quick)
    looks = []
    inkline._list_monitors = lambda: looks.append(1) or monitors
    monitors.append(ACER)
    for _ in range(5):
        app.primaryScreenChanged.emit(app.primaryScreen())
    assert not looks, "it has to wait until the displays have settled"
    assert wait_until(lambda: looks)
    pump(0.3)
    assert len(looks) == 1, "five changes at once need one look"
    assert len(menu(inkline)[1]) == 2


def test_a_choice_that_can_not_be_saved_is_said(started, monkeypatch):
    def full(*_):
        raise OSError(28, "No space left on device")

    inkline = started([ACER, OLED])
    monkeypatch.setattr(config, "save_settings", full)
    inkline.pick_monitor(ACER)
    assert inkline.monitor == ACER
    assert "couldn't save your choice of monitor (No space left on device)" in inkline.told[0]


# What would change a display setting, hide the overlay from OBS, listen to the
# whole keyboard or send input. None of it may be called anywhere.
FORBIDDEN = re.compile(
    r"ChangeDisplaySettings|SetDisplayConfig|SetDeviceGammaRamp|SetProcessDpiAware"
    r"|DisplayConfigSetDeviceInfo|SetMonitor|SystemParametersInfo"
    r"|SetWindowDisplayAffinity|EXCLUDEFROMCAPTURE"
    r"|SetWindowsHook|SendInput|mouse_event|keybd_event|InjectSyntheticPointer"
)


def test_the_source_never_touches_what_it_must_not():
    assert len(SOURCES) > 10
    for path in SOURCES:
        found = FORBIDDEN.search(path.read_text(encoding="utf-8"))
        assert found is None, f"{path.name}: {found and found[0]}"


class FakeServer:
    """Notes what the windows ask of the server."""

    def __init__(self):
        self.asked = []

    def __getattr__(self, name):
        return lambda *arguments: self.asked.append((name, *arguments))


def with_phones(inkline, folder, *names, listens=True):
    phones = Phones(folder)
    for name in names:
        phones.add(name.encode().hex().ljust(32, "0"), name, "ab" * 32)
    server = FakeServer()
    inkline.connect_phones(
        SimpleNamespace(phones=phones, server=server, listens=listens, stop=lambda: None)
    )
    return server


def test_the_first_start_opens_pairing(started, tmp_path):
    inkline = started([OLED])
    server = with_phones(inkline, tmp_path)
    assert server.asked == [("open_pairing",)]
    assert inkline.shown.windows == [inkline.pairing]
    inkline.pairing.decided.emit(True)
    inkline.pairing.close()
    assert server.asked[1:] == [("decide", True), ("close_pairing",)]


def test_pairing_stays_closed_when_no_phone_can_connect(started, tmp_path):
    """The window that says why is there instead."""
    inkline = started([OLED])
    assert with_phones(inkline, tmp_path, listens=False).asked == []
    assert inkline.shown.windows == []


def test_the_phone_menu(started, tmp_path):
    inkline = started([OLED])
    server = with_phones(inkline, tmp_path, "S24 Ultra", "Tablet")
    assert server.asked == [], "with a paired phone the window stays closed"
    inkline.session.link = SimpleNamespace(name="Tablet", send=lambda message: None)
    server.port = 4711  # Not the one a phone tries by itself, so it has to be typed.
    inkline.listening_on(["192.168.1.10"])
    items = menu(inkline)[0][1].menu().actions()
    assert [a.text() for a in items if a.text()] == [
        "Tablet is connected", "This PC's address is 192.168.1.10:4711",
        "Pair a phone", "Phone not connecting?", "Forget S24 Ultra", "Forget Tablet",
    ]  # fmt: skip
    items[-1].trigger()
    assert server.asked == [("forget", b"Tablet".hex().ljust(32, "0"))]
    inkline.session.link = None


def test_headless_as_its_own_program(tmp_path):
    """Started like a user would, and told what to do through standard input."""
    environment = {**os.environ, "INKLINE_DATA_DIR": str(tmp_path)}
    done = subprocess.run(
        [sys.executable, "-m", "inkline", "--headless", "--port", "0"],
        input="hud on\noverlay off\naspect 1.6\naspect\nnonsense\ndrawing\nstats\nquit\n",
        capture_output=True,
        text=True,
        timeout=60,
        env=environment,
        cwd=Path(inkline.__file__).parents[1],
    )
    assert done.returncode == 0, done.stderr
    said = [json.loads(line) for line in done.stdout.splitlines()]
    assert [each["event"] for each in said] == [
        "listening", "state", "state", "error", "help", "drawing", "stats"
    ]  # fmt: skip
    assert said[2] == {
        "event": "state", "mode": "OVERLAY", "overlay": False, "ghost": False, "hud": True
    }  # fmt: skip
    assert (said[5]["strokes"], said[6]["count"]) == ([], 0)


def test_the_options():
    settings = config.load(Path("nothing.toml"))[0]
    options = app_module.options
    chosen = app_module.with_options(settings, options([])).connection
    assert chosen == settings.connection
    chosen = app_module.with_options(
        settings, options(["--loopback", "--no-mdns", "--port", "5"])
    ).connection
    assert (chosen.port, chosen.lan, chosen.discovery) == (5, False, False)
    for given, lan in ([], False), (["--lan"], True), (["--lan", "--loopback"], False):
        chosen = options(["--headless", *given])
        assert app_module.with_options(settings, chosen).connection.lan == lan


# --- hotkeys

# No program uses these, and none of them is one of Inkline's own defaults.
RARE = config.Hotkeys(*(f"Ctrl+Alt+Shift+F{number}" for number in range(13, 22)))
# Another program that has a hotkey already, and keeps it until its input ends.
OTHER_PROGRAM = """
import sys
from inkline import winapi
from inkline.hotkeys import parse
print(winapi.register_hotkey(None, 1, *parse(sys.argv[1])), flush=True)
sys.stdin.read()
"""


def press(inkline, name) -> None:
    """What Windows sends for a hotkey. No key is pressed, because others work at this PC."""
    number = [field.name for field in fields(RARE)].index(name) + 1
    window = int(inkline.hotkeys.winId())
    assert desktop.user32.PostMessageW(window, winapi.WM_HOTKEY, number, 0)
    pump(0.02)


def test_all_nine_hotkeys_work(started, monkeypatch, tmp_path, settings):
    saving = replace(settings, png=config.Png(str(tmp_path / "pictures")))
    inkline = started([ACER, OLED], saving)
    session = inkline.session
    assert inkline.listen_to_hotkeys(RARE) == []

    def state():
        return (session.overlay_shown, session.ghost, session.mode, session.hud, inkline.monitor)

    for message in DOT:
        inkline.stage.receive(message)
    before = state()
    for name, wanted in (
        ("overlay", (False, False, Mode.OVERLAY, False, OLED)),
        ("ghost", (False, True, Mode.OVERLAY, False, OLED)),
        ("mode", (False, True, Mode.BOARD, False, OLED)),
        ("hud", (False, True, Mode.BOARD, True, OLED)),
        ("next_monitor", (False, True, Mode.BOARD, True, ACER)),
    ):
        press(inkline, name)
        assert state() == wanted, name
    for name in ("overlay", "ghost", "mode", "hud", "next_monitor"):
        press(inkline, name)
    assert state() == before
    for name, strokes in (("undo", 0), ("redo", 1), ("clear", 0), ("undo", 1)):
        press(inkline, name)
        assert len(session.document.visible()) == strokes, name
    press(inkline, "save_png")
    [saved] = (tmp_path / "pictures").iterdir()
    assert inkline.told == [f"{saved.name} is on the clipboard and in {saved.parent}."]


def test_a_hotkey_that_is_taken_is_named_and_the_others_work(started):
    inkline = started([OLED])
    other = subprocess.Popen(
        [sys.executable, "-c", OTHER_PROGRAM, RARE.clear],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
        cwd=SOURCES[0].parents[1],
    )  # fmt: skip
    try:
        assert other.stdout.readline().strip() == "True"
        taken = inkline.listen_to_hotkeys(replace(RARE, undo=""))
        assert taken == ["Ctrl+Alt+Shift+F14 (clear)"]
        press(inkline, "ghost")
        assert inkline.session.ghost
    finally:
        other.communicate(timeout=20)

    inkline.stop()
    window = int(inkline.hotkeys.winId())
    for number, combination in enumerate(asdict(RARE).values(), start=1):
        assert winapi.register_hotkey(window, number, *parse(combination)), "all are free again"
        winapi.release_hotkey(window, number)


def test_the_default_hotkeys_are_the_nine_that_were_decided(settings):
    letters = {"overlay": "H", "clear": "C", "undo": "Z", "redo": "Y", "ghost": "G",
               "mode": "B", "next_monitor": "M", "save_png": "S", "hud": "L"}  # fmt: skip
    assert asdict(settings.hotkeys) == {k: f"Ctrl+Alt+Shift+{v}" for k, v in letters.items()}
    assert parse("Win+ctrl+F24") == (winapi.MOD_WIN | winapi.MOD_CTRL, 0x87)
    file = config.data_dir() / "config.toml"
    file.parent.mkdir(parents=True)
    file.write_text('[hotkeys]\nundo = "Z"\nredo = ""\nclear = "Ctrl+F25"\n', encoding="utf-8")
    changed, warnings = config.load()
    assert (changed.hotkeys.undo, changed.hotkeys.redo) == ("Ctrl+Alt+Shift+Z", "")
    assert len(warnings) == 2
    assert 'hotkeys.undo must be a hotkey such as "Ctrl+Alt+Shift+H"' in warnings[0]
