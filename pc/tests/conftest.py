import contextlib
import gc
import os
import sys
import winreg
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

import desktop
from inkline import app as app_module
from inkline import (
    board,
    config,
    firewall,
    notice_window,
    overlay,
    picture,
    settings_window,
    startup,
)
from inkline.app import Inkline

_REAL_COPY = picture.copy


@pytest.fixture(autouse=True)
def _own_data_folder(monkeypatch, tmp_path):
    """No test may read or change the user's own settings."""
    monkeypatch.setenv(config.DATA_DIR_VARIABLE, str(tmp_path / "data"))


@pytest.fixture(autouse=True)
def _hands_off_the_clipboard(monkeypatch):
    """It belongs to whoever works at this PC. A test that needs it asks for `clipboard`."""
    monkeypatch.setattr(picture, "copy", lambda image: True)
    monkeypatch.setattr(notice_window, "copy", lambda text: None)


@pytest.fixture(autouse=True)
def _hands_off_windows(monkeypatch):
    """No test may touch the real Run key, open a folder, or depend on this PC's firewall."""
    key = rf"Software\Inkline test {os.getpid()}"
    monkeypatch.setattr(startup, "RUN_KEY", key)
    monkeypatch.setattr(settings_window, "open_folder", lambda folder: None)
    monkeypatch.setattr(firewall, "look", lambda port, discovery: firewall.Finding())
    yield
    with contextlib.suppress(FileNotFoundError):
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)


@pytest.fixture
def clipboard(app, monkeypatch):
    """The real one. What was on it is put back afterwards."""
    try:
        with desktop.clipboard_kept():
            monkeypatch.setattr(picture, "copy", _REAL_COPY)
            yield
    except desktop.CanNotBeKept as reason:
        pytest.skip(str(reason))


@pytest.fixture(autouse=True)
def _usual_memory_clean_up():
    """`Tidy` changes it for the whole process."""
    yield
    gc.unfreeze()
    gc.enable()


@pytest.fixture(scope="session")
def app():
    """One for the whole run: Qt allows no second one in a process."""
    application = QApplication.instance() or QApplication(sys.argv[:1])
    application.setQuitOnLastWindowClosed(False)
    return application


@pytest.fixture
def settings():
    return config.load()[0]


@pytest.fixture
def started(app, settings, monkeypatch):
    """Starts the app with a list of monitors that the test can change."""
    monkeypatch.setattr(app_module.Tray, "show", lambda self: None)
    told = []
    monkeypatch.setattr(app_module.Tray, "tell", lambda self, text: told.append(text))
    shown = SimpleNamespace(overlay=[], board=[], windows=[])
    monkeypatch.setattr(
        app_module.Inkline,
        "_show",
        lambda self, window, *, activate=False: shown.windows.append(window),
    )

    # These monitors have the real places of real ones, and no window may move there.
    monkeypatch.setattr(overlay.winapi, "place", lambda window, rect: None)
    for windows in (overlay, board):
        monkeypatch.setattr(windows, "QGuiApplication", SimpleNamespace(screens=list))
    monkeypatch.setattr(app_module.Stage, "__init__", _stage_without_window(shown))
    running = []

    def start(monitors, settings=settings):
        made = Inkline(settings, lambda: monitors)
        made.told, made.shown = told, shown
        made.start()
        running.append(made)
        return made

    yield start
    for made in running:
        made.stop()


def _stage_without_window(shown):
    original = app_module.Stage.__init__

    def make(self, *args):
        original(self, *args)
        self.overlay.setVisible = shown.overlay.append
        self.board.setVisible = shown.board.append

    return make
