"""The settings window and what survives a restart. Built but never shown."""

import gc
import time
import weakref
import winreg
from dataclasses import asdict, replace
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication

from inkline import app as app_module
from inkline import config, startup
from inkline.app import AGAIN, Inkline
from inkline.protocol import Mode
from inkline.session import Switches
from inkline.settings_window import CONNECTION, DRAWING, FILES, HOTKEYS, SWITCHES, SettingsWindow

EXE = Path(r"C:\Some where\Inkline.exe")
# What a user could type, and what the config then has.
TYPED = {
    ("connection", "name"): ("Desk & chair", "Desk & chair"),
    ("connection", "port"): ("47811", 47811),
    ("usb", "adb"): (__file__, __file__),
    ("ink", "max_width_small"): ("0.3", 0.003),
    ("ink", "max_width_medium"): ("0,6", 0.006),
    ("ink", "max_width_large"): ("2", 0.02),
    ("ink", "pressure_curve"): ("1.1", 1.1),
    ("ghost", "seconds"): ("4.5", 4.5),
    ("png", "folder"): (r"D:\Somewhere", r"D:\Somewhere"),
}


@pytest.fixture
def window(app):
    made = SettingsWindow(EXE)
    made.told = []
    made.saved.connect(lambda: made.told.append("saved"))
    made.start()
    return made


def test_every_setting_in_the_window_survives_a_restart(window):
    before = config.load()[0]
    for (section, name), (typed, _) in TYPED.items():
        window.edit(section, name).setText(typed)
    for number, field in enumerate(HOTKEYS, start=1):
        window.edit("hotkeys", field.name).setText(f"ctrl+win+F{number}")
    for field in SWITCHES:
        assert window.tick(field.section, field.name).isChecked()
        window.tick(field.section, field.name).setChecked(False)
    window.save()
    assert (window.told, window.problem.text()) == (["saved"], "")

    after, warnings = config.load()  # As the next start does.
    assert warnings == []
    for field in (*CONNECTION, *DRAWING, *FILES):
        value = getattr(getattr(after, field.section), field.name)
        assert value == pytest.approx(TYPED[field.section, field.name][1]), field
    wanted = {field.name: f"ctrl+win+F{n}" for n, field in enumerate(HOTKEYS, start=1)}
    assert asdict(after.hotkeys) == wanted
    assert (after.connection.lan, after.connection.discovery, after.usb.enabled) == (False,) * 3
    assert after.smoothing == before.smoothing

    again = SettingsWindow(EXE)
    again.start()
    assert again.edit("ink", "max_width_small").text() == "0.3"
    file = config.data_dir() / "config.toml"
    text = file.read_bytes()
    again.save()
    assert file.read_bytes() == text, "saving without a change changes nothing"


@pytest.mark.parametrize(
    ("section", "name", "typed", "said"),
    [
        ("connection", "port", "99999", "“Port” must be from 1 to 65535, not 99999."),
        ("connection", "port", "0", "“Port” must be from 1 to 65535, not 0."),
        ("connection", "port", "80.5", "“Port” must be a whole number, not 80.5."),
        ("ink", "max_width_large", "50", "“Thick line” must be from 0.05 to 10, not 50."),
        ("ghost", "seconds", "soon", "“Ghost ink fades in” must be a number, not “soon”."),
        ("ghost", "seconds", "nan", "“Ghost ink fades in” must be from 0.1 to 600, not nan."),
        ("usb", "adb", r"C:\no\adb.exe", "“adb.exe” must be the path of a file that is there."),
        ("hotkeys", "undo", "Z", "“Undo” must be a hotkey such as"),
        ("hotkeys", "undo", "ctrl+alt+shift+h", "“Show or hide the overlay” and “Undo” have the"),
        ("hotkeys", "undo", "Shift+Alt+Ctrl+H", "“Show or hide the overlay” and “Undo” have the"),
    ],
)
def test_a_wrong_value_is_named_and_nothing_is_saved(window, section, name, typed, said):
    window.edit("connection", "name").setText("Not to be saved")
    window.edit(section, name).setText(typed)
    window.save()
    assert said in window.problem.text()
    assert window.told == []
    assert not (config.data_dir() / "config.toml").exists()


def test_start_with_windows_is_off_until_it_is_chosen(window, monkeypatch):
    def value():
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, startup.RUN_KEY) as key:
            return winreg.QueryValueEx(key, startup.VALUE)

    assert "test" in startup.RUN_KEY
    assert not window.startup.isChecked()
    window.save()
    assert not startup.is_on(EXE)
    for on in (True, False):
        window.start()
        window.startup.setChecked(on)
        window.save()
        assert startup.is_on(EXE) is on
        window.start()
        assert window.startup.isChecked() is on
        if on:
            assert value() == (f'"{EXE}"', winreg.REG_SZ)
            assert not startup.is_on(Path(r"C:\Another\Inkline.exe"))
    assert window.told == [], "that alone needs no new start of Inkline"
    with pytest.raises(FileNotFoundError):
        value()

    source = SettingsWindow(startup.program())
    source.start()
    assert not source.startup.isEnabled(), "Windows can only start the packaged app"


def test_all_is_saved_or_nothing(window, monkeypatch):
    def refuses(*_):
        raise PermissionError(13, "Access is denied")

    file = config.data_dir() / "config.toml"
    window.edit("connection", "name").setText("Desk")
    window.edit("ghost", "seconds").setText("4")
    window.startup.setChecked(True)
    with monkeypatch.context() as patched:
        patched.setattr(startup, "switch", refuses)
        window.save()
    assert "refuses to change “Start with Windows”: Access is denied." in window.problem.text()
    assert not file.exists()

    with monkeypatch.context() as patched:
        patched.setattr(Path, "replace", refuses)
        window.save()
    assert window.problem.text() == "The settings can't be saved: Access is denied."
    assert not file.exists()
    assert not startup.is_on(EXE), "it is put back"
    assert window.told == []

    window.save()
    assert window.told == ["saved"]
    after = config.load()[0]
    assert (after.connection.name, after.ghost.seconds, startup.is_on(EXE)) == ("Desk", 4.0, True)


def test_nothing_of_the_old_windows_stays_after_a_new_start(app, settings):
    """Qt can hold Python objects in a way that Python's memory clean-up doesn't see."""
    inkline = Inkline(settings, list)
    old = [weakref.ref(each) for each in (inkline, inkline.stage, inkline.stage.overlay)]
    inkline.stop()
    inkline.deleteLater()
    del inkline
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    gc.collect()
    assert [each() for each in old] == [None] * 3


def test_beginning_again_gives_the_old_windows_back(app, settings, tmp_path, monkeypatch):
    """The real `run`, with ink that has made `Tidy` freeze all that was there."""
    old = []

    class Quiet(Inkline):
        """No window and no hotkey."""

        def __init__(self, settings) -> None:
            super().__init__(settings, list)
            old.append([weakref.ref(each) for each in (self, self.stage, self.stage.overlay)])

        def pair(self) -> None:
            """Opens the window for pairing otherwise."""

        def listen_to_hotkeys(self, hotkeys):
            return []

        def report(self, notices) -> None:
            self.stage.received.emit()

    class Rests:
        """An event loop in which the pen rests long enough."""

        def exec(self) -> int:
            limit, frozen = time.monotonic() + 10, gc.get_freeze_count()
            while gc.get_freeze_count() == frozen:
                assert time.monotonic() < limit
                QApplication.processEvents()
            return AGAIN

    quick = replace(
        settings,
        memory=replace(settings.memory, tidy_after_s=0.1),
        connection=replace(settings.connection, port=0),
        usb=replace(settings.usb, enabled=False),
    )
    monkeypatch.setattr(config, "load", lambda: (quick, []))
    monkeypatch.setattr(app_module, "Inkline", Quiet)
    chosen, switches = app_module.options(["--loopback", "--no-mdns"]), None
    for _ in range(3):
        code, switches = app_module.run(Rests(), chosen, tmp_path, switches)
        assert code == AGAIN
    app_module.Tidy(1.0)  # As the next round does first.
    assert [[each() for each in one] for one in old] == [[None] * 3] * 3


def test_a_file_that_is_held_is_said(app, settings, tmp_path, monkeypatch):
    said = []

    def held(folder):
        raise PermissionError(13, "in use", str(folder / "inkline-cert.pem"))

    class Quiet(Inkline):
        def start(self) -> None:
            """No window."""

    monkeypatch.setattr(config, "load", lambda: (settings, []))
    monkeypatch.setattr(app_module, "Inkline", Quiet)
    monkeypatch.setattr(app_module, "Identity", held)
    monkeypatch.setattr(app_module, "only_say", lambda _, notice: said.append(notice) or 1)
    chosen = app_module.options(["--loopback", "--no-mdns"])
    assert app_module.run(app, chosen, tmp_path, None) == (1, None)
    assert "inkline-cert.pem" in said[0].text


def test_saved_settings_are_used_at_once(app, settings, monkeypatch):
    """Inkline begins again by itself, and what was switched on stays on."""
    codes, runs = [], []
    monkeypatch.setattr(QApplication, "exit", codes.append)
    inkline = Inkline(settings, list)
    inkline.settings.saved.emit()
    assert codes == [AGAIN]
    inkline.session.go_on_with(Switches(Mode.BOARD, False, True, True))
    kept = inkline.session.switches
    assert kept == (Mode.BOARD, False, True, True)
    inkline.stop()

    def run(application, chosen, folder, before):
        runs.append(before)
        return (AGAIN if len(runs) < 3 else 0), kept

    monkeypatch.setattr(app_module, "run", run)
    assert app_module.main(["--loopback"]) == 0
    assert runs == [None, kept, kept]
