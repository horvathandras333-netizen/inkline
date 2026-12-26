"""Inkline in the tray: which window shows the drawing, where, and what the user can do."""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Callable, Sequence
from dataclasses import replace
from logging.handlers import RotatingFileHandler
from pathlib import Path

from PySide6.QtCore import QEvent, QLockFile, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QScreen
from PySide6.QtWidgets import QApplication, QWidget

from inkline import (
    config,
    firewall,
    inkfile,
    look,
    monitors,
    picture,
    problems,
    replay,
    startup,
    usb,
)
from inkline.hotkeys import Hotkeys
from inkline.identity import Identity, Phones, pc_name
from inkline.inbox import Inbox
from inkline.kept_actions import KeptActions
from inkline.message_log import MessageLog
from inkline.monitors import Monitor
from inkline.notice_window import NoticeWindow
from inkline.pairing_window import PairingWindow
from inkline.problems import Notice
from inkline.protocol import DEFAULT_PORT, Hello, Message, Mode
from inkline.server import Link, PairingView, Server
from inkline.session import Session, Switches
from inkline.settings_window import SettingsWindow
from inkline.stage import Stage
from inkline.tidy import Tidy
from inkline.tray import NAME, Tray, app_icon

log = logging.getLogger(__name__)
LOCK_NAME = "inkline.lock"
LOG_NAME = "inkline.log"
LOG_BYTES = 1_000_000
AGAIN = 100
"""What Qt's loop ends with when Inkline is to begin again with the settings as they are now."""


class MonitorWatch(QObject):
    """Reports, once things are quiet, that monitors were added, removed or changed."""

    changed = Signal()

    def __init__(self, settle_ms: int, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(settle_ms)
        self._timer.timeout.connect(self.changed)
        application = QGuiApplication.instance()
        application.screenAdded.connect(self._added)
        application.screenRemoved.connect(self.look_soon)
        application.primaryScreenChanged.connect(self.look_soon)
        for screen in application.screens():
            self._follow(screen)

    def look_soon(self, *_: object) -> None:
        self._timer.start()

    def _added(self, screen: QScreen) -> None:
        self._follow(screen)
        self.look_soon()

    def _follow(self, screen: QScreen) -> None:
        screen.geometryChanged.connect(self.look_soon)
        screen.logicalDotsPerInchChanged.connect(self.look_soon)


class Inkline(QObject):
    """`list_monitors` can be replaced, so that tests can pass in made-up ones."""

    phone_gone = Signal()

    def __init__(
        self,
        settings: config.Config,
        list_monitors: Callable[[], Sequence[Monitor]] = monitors.connected,
    ) -> None:
        super().__init__()
        self._list_monitors = list_monitors
        self._settings = settings
        self._chosen = monitors.saved(settings.monitor)
        self.monitor: Monitor | None = None
        """The one the overlay lies on now. None if every monitor is off."""
        self._stood_in = False

        name = pc_name(settings.connection.name)
        self.stage = Stage(settings, self)
        self.session = Session(settings, self.stage, name)
        self.tray = Tray(self)
        self.tray.monitor_picked.connect(self.pick_monitor)
        self.tray.mode_wanted.connect(self.pick_mode)
        self.tray.overlay_wanted.connect(self.session.show_overlay)
        self.tray.ghost_wanted.connect(self.session.set_ghost)
        self.tray.hud_wanted.connect(self.session.show_hud)
        self.tray.clear_wanted.connect(self.session.clear)
        self.tray.picture_wanted.connect(self.save_picture)
        self.tray.problems_wanted.connect(self.show_problems)
        self.tray.settings_wanted.connect(self.open_settings)
        self.tray.help_wanted.connect(self.help_to_connect)
        self.tray.quit_wanted.connect(self._quit)
        self.stage.state_changed.connect(self._show_state)
        self.stage.picture_failed.connect(self.tray.tell)
        self.stage.board.reshaped.connect(self.session.target_changed)
        # Not a lambda: Qt would hold it, and with it all of this, after the end.
        self.stage.board.closed_by_user.connect(self._board_closed)
        self.hotkeys: Hotkeys | None = None
        self.pairing = PairingWindow(name)
        self.pairing.help_wanted.connect(self.help_to_connect)
        self.settings = SettingsWindow(startup.program())
        self.settings.saved.connect(self.begin_again)
        self.trouble = NoticeWindow()
        """What doesn't work now."""
        self.help = NoticeWindow()
        for window in (self.trouble, self.help):
            window.settings_wanted.connect(self.open_settings)
            window.again_wanted.connect(self.begin_again)
        self.connection: Connection | None = None
        self._addresses: list[str] = []
        self._firewall_checked = False
        self._figures = QTimer(self)
        self._figures.setInterval(round(settings.hud.every_s * 1000))
        self._figures.timeout.connect(self.session.tell_stats)
        self._figures.start()
        self._watch = MonitorWatch(settings.monitor.settle_ms, self)
        self._watch.changed.connect(self.look_at_monitors)

    def start(self) -> None:
        self.tray.show()
        self.look_at_monitors()
        if self.monitor is not None:
            self.stage.board.move_to(self.monitor)

    def report(self, notices: Sequence[Notice]) -> None:
        """Adds them to the window that says what doesn't work. A game keeps the focus. The
        tray says it too, and its menu has a way back to the window."""
        if notices:
            self._troubles_are([*self.trouble.notices, *notices])
            self.trouble.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
            self._show(self.trouble)
            self.tray.tell(" ".join(each.in_tray or f"{each.title}." for each in notices))

    def show_problems(self) -> None:
        self.trouble.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, False)
        self._show(self.trouble, activate=True)

    def _troubles_are(self, notices: Sequence[Notice]) -> None:
        self.trouble.tell(notices)
        self.tray.show_problems(bool(notices))
        if not notices:
            self.trouble.close()

    def help_to_connect(self) -> None:
        lan, cable = self._settings.connection.lan, self._settings.usb
        wall = self._firewall() if self._addresses else None
        adb = None if usb.find_adb(cable.adb) else problems.adb_missing(cable.adb)
        self.help.tell(
            problems.not_connecting(self._addresses, lan, cable.enabled, wall, adb),
            problems.NOT_CONNECTING,
        )
        self._show(self.help, activate=True)

    def open_settings(self) -> None:
        self.settings.start()
        self._show(self.settings, activate=True)

    def begin_again(self) -> None:
        self.stage.board.hide()
        QApplication.exit(AGAIN)

    def _firewall(self) -> Notice | None:
        port, discovery = self.connection.server.port, self._settings.connection.discovery
        try:
            return problems.firewall_blocks(firewall.look(port, discovery))
        except OSError as error:
            log.warning("the firewall's rules can't be read: %s", error)
            return None

    def _show(self, window: QWidget, *, activate: bool = False) -> None:
        """In the middle of the monitor that has the overlay."""
        window.show()
        if self.monitor is not None:
            place = window.frameGeometry()
            place.moveCenter(self.stage.overlay.screen().availableGeometry().center())
            window.move(place.topLeft())
        window.raise_()
        if activate:
            window.activateWindow()

    def listen_to_hotkeys(self, hotkeys: config.Hotkeys) -> list[str]:
        """Without this there are none. Returns those that another program has."""
        self.hotkeys = Hotkeys()
        self.hotkeys.pressed.connect(self.hotkey_pressed)
        return self.hotkeys.take(hotkeys)

    def hotkey_pressed(self, name: str) -> None:
        session = self.session
        match name:
            case "overlay":
                session.show_overlay(not session.overlay_shown)
            case "clear":
                session.clear()
            case "undo":
                session.undo()
            case "redo":
                session.redo()
            case "ghost":
                session.set_ghost(not session.ghost)
            case "mode":
                board = session.mode is Mode.BOARD
                session.set_mode(Mode.OVERLAY if board else Mode.BOARD)
            case "next_monitor":
                self.next_monitor()
            case "save_png":
                self.save_picture()
            case "hud":
                session.show_hud(not session.hud)

    def connect_phones(self, connection: Connection) -> None:
        """Without this the app has a window and a tray icon, but no phone can reach it."""
        self.connection = connection
        self.tray.pairing_wanted.connect(self.pair)
        self.tray.phone_forgotten.connect(connection.server.forget)
        self.pairing.opened.connect(connection.server.open_pairing)
        self.pairing.decided.connect(connection.server.decide)
        self.pairing.closed.connect(connection.server.close_pairing)
        self._show_phones()
        if connection.listens and not connection.phones.all():
            self.pair()

    def pair(self) -> None:
        self.pairing.start()
        self._show(self.pairing, activate=True)

    def _board_closed(self) -> None:
        self.session.set_mode(Mode.OVERLAY)

    def _quit(self) -> None:
        # Quitting closes the windows, and closing the board is a wish for the overlay.
        self.stage.board.hide()
        QApplication.quit()

    def stop(self) -> None:
        self._figures.stop()
        if self.hotkeys is not None:
            self.hotkeys.release()
        for window in (self.pairing, self.settings, self.trouble, self.help):
            window.close()
        self.stage.overlay.close()
        self.stage.board.close()
        self.tray.hide()
        if self.connection is not None:
            self.connection.stop()  # Last, because it can take a moment.

    def pick_mode(self, mode: Mode) -> None:
        """From the tray menu, so the user is at the PC and wants to see the window."""
        self.session.set_mode(mode)
        if mode is Mode.BOARD:
            self.stage.board.raise_()
            self.stage.board.activateWindow()

    def save_picture(self) -> None:
        try:
            self.tray.tell(self.stage.save_picture())
        except OSError as error:
            self.tray.tell(picture.problem(error))

    def next_monitor(self) -> None:
        connected = list(self._list_monitors())
        if connected:
            now = connected.index(self.monitor) if self.monitor in connected else -1
            self.pick_monitor(connected[(now + 1) % len(connected)])

    def pick_monitor(self, monitor: Monitor) -> None:
        self._chosen = monitor.id
        try:
            config.save_settings("monitor", monitor.id._asdict())
        except OSError as error:
            self.tray.tell(
                f"Inkline couldn't save your choice of monitor ({error.strerror}). "
                "It will be forgotten when you quit."
            )
        self.look_at_monitors()
        self.stage.board.move_to(monitor)

    def look_at_monitors(self) -> None:
        """Find the chosen monitor again and lie over it."""
        connected = list(self._list_monitors())
        monitor, as_wanted = monitors.choose(self._chosen, connected)
        stood_in, self._stood_in = self._stood_in, monitor is not None and not as_wanted
        self.monitor = monitor
        if monitor is not None:
            self.stage.overlay.cover(monitor)
        self.tray.show_monitors(connected, monitor)
        self._show_state()
        self.session.target_changed()
        if self._stood_in and not stood_in:
            wanted = self._chosen.name if self._chosen and self._chosen.name else "Your monitor"
            self.tray.tell(
                f"{wanted} isn't connected, so the overlay is on {monitor.name} for now. "
                "It moves back when the monitor returns. To keep another monitor, choose it in "
                "the tray menu."
            )
        elif stood_in and as_wanted and monitor is not None:
            self.tray.tell(f"The overlay is back on {monitor.name}.")

    def _show_state(self) -> None:
        there = self.monitor is not None
        board = self.session.mode is Mode.BOARD
        self.stage.overlay.setVisible(there and not board and self.session.overlay_shown)
        self.stage.board.setVisible(there and board)
        self.tray.show_state(self.session)

    # --- what the server reports, in the Qt thread

    def phone_connected(self, link: Link, hello: Hello) -> None:
        self.session.phone_connected(link, hello)
        self._show_phones()

    def phone_said(self, link: Link, message: Message) -> None:
        self.session.phone_said(link, message)

    def phone_left(self, link: Link) -> None:
        self.session.phone_left(link)
        self._show_phones()
        self.phone_gone.emit()

    def pairing_changed(self, view: PairingView) -> None:
        if self.pairing.isVisible():
            self.pairing.show_view(view)

    def phone_paired(self, name: str) -> None:
        self.pairing.show_paired(name)
        self._show_phones()

    def phones_changed(self) -> None:
        self._show_phones()

    def listening_on(self, addresses: Sequence[str]) -> None:
        """For a phone that doesn't find this PC by itself: what has to be typed there."""
        port = self.connection.server.port
        end = "" if port == DEFAULT_PORT else f":{port}"
        self._addresses = [each + end for each in addresses]
        self.pairing.show_addresses(self._addresses)
        self._show_phones()
        if addresses and not self._firewall_checked:
            self._firewall_checked = True
            if notice := self._firewall():
                self.report([notice])

    def server_stopped(self) -> None:
        self.report([problems.SERVER_STOPPED])

    def cable_is(self, fault: usb.Fault | None) -> None:
        others = [each for each in self.trouble.notices if each not in problems.CABLE.values()]
        if len(others) < len(self.trouble.notices):
            self._troubles_are(others)
        if fault is not None:
            self.report([problems.CABLE[fault]])

    def _show_phones(self) -> None:
        if self.connection is not None:
            link = self.session.link
            name = link.name if link else None
            self.tray.show_phones(self.connection.phones.all(), name, self._addresses)


class Connection(QObject):
    """The server and the USB tunnels, and the way from their threads to the Qt thread."""

    _wake = Signal()

    def __init__(self, settings: config.Config, inkline: Inkline, folder: Path) -> None:
        super().__init__(inkline)
        self._inkline = inkline
        self._inbox = inbox = Inbox(self._wake.emit)
        self._wake.connect(inbox.run, Qt.ConnectionType.QueuedConnection)
        inkline.session.goes_on_from(KeptActions(folder))
        self.phones = Phones(folder)
        name = pc_name(settings.connection.name)
        self._identity = Identity(folder)
        self.server = Server(settings, self._identity, self.phones, name, inkline, inbox)
        self.listens = False
        """Whether a phone can connect at all."""
        self._usb: usb.UsbTunnels | None = None
        self._settings = settings.usb

    def start(self) -> list[Notice]:
        """Returns what doesn't work."""
        found = []
        if self.phones.problem:
            found.append(problems.phones_forgotten(self.phones.problem))
        elif self._identity.replaced and self.phones.all():
            found.append(problems.NEW_CERTIFICATE)
        try:
            self.server.start()
        except OSError as error:
            log.warning("the server can't start: %s", error)
            return [problems.port_in_use(self.server.port), *found]
        self.listens = True
        if self._settings.enabled:
            adb = usb.find_adb(self._settings.adb)
            if adb is None:
                found.append(problems.adb_missing(self._settings.adb))
            else:
                self._usb = usb.UsbTunnels(self._settings, self.server.port, [adb], self._cable_is)
                self._usb.start()
        return found

    def _cable_is(self, fault: usb.Fault | None) -> None:
        self._inbox.put(self._inkline.cable_is, fault)

    def stop(self) -> None:
        if self._usb is not None:
            self._usb.stop()
        self.server.stop()


def options(arguments: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="inkline")
    parser.add_argument(
        "recording", nargs="?", type=Path, help="only replay this .ink file, beside the app"
    )
    parser.add_argument("--headless", action="store_true", help="no window, tray, hotkey or adb")
    parser.add_argument("--port", type=int, help="instead of the port in the config")
    parser.add_argument("--loopback", action="store_true", help="no phone over the LAN")
    parser.add_argument("--lan", action="store_true", help="phones over the LAN, also headless")
    parser.add_argument("--no-mdns", action="store_true", help="don't announce this PC")
    parser.add_argument("--log-messages", type=Path, metavar="FILE", help="a line for each message")
    return parser.parse_args(arguments)


def with_options(settings: config.Config, chosen: argparse.Namespace) -> config.Config:
    connection = settings.connection
    return replace(
        settings,
        connection=replace(
            connection,
            port=connection.port if chosen.port is None else chosen.port,
            # Headless mode stands in for the PC in tests, and nobody could answer
            # a question of the Windows firewall. With the firewall's rule in place
            # there is none, and `--lan` lets phones in.
            lan=connection.lan and not chosen.loopback and (chosen.lan or not chosen.headless),
            discovery=connection.discovery and not chosen.no_mdns,
        ),
    )


def main(arguments: Sequence[str] | None = None) -> int:
    chosen = options(arguments)
    folder = config.data_dir()
    folder.mkdir(parents=True, exist_ok=True)
    keep_a_log(folder)
    if chosen.headless:
        from inkline import headless

        return headless.main(chosen)

    application = QApplication.instance() or QApplication(sys.argv[:1])
    application.setApplicationName(NAME)
    application.setWindowIcon(app_icon())
    application.setQuitOnLastWindowClosed(False)
    if missing := look.load_fonts():
        log.warning("these fonts can't be used: %s", ", ".join(missing))

    if chosen.recording:
        return play(application, chosen.recording)

    # One copy for each data folder, so that a test copy can run beside the real one.
    lock = QLockFile(str(folder / LOCK_NAME))
    lock.setStaleLockTime(0)
    if not lock.tryLock(0):
        return already_running(application)
    code, switches = run(application, chosen, folder, None)
    while code == AGAIN:
        code, switches = run(application, chosen, folder, switches)
    lock.unlock()
    return code


def run(
    application: QApplication, chosen: argparse.Namespace, folder: Path, before: Switches | None
) -> tuple[int, Switches | None]:
    """From reading the settings until Inkline quits or begins again. Then all but the settings
    stays as it was, and the phone comes back and sends the drawing again."""
    settings, ignored = config.load()
    settings = with_options(settings, chosen)
    tidy = Tidy(settings.memory.tidy_after_s)
    inkline = Inkline(settings)
    inkline.stage.received.connect(tidy.ink_arrived)
    inkline.phone_gone.connect(tidy.phone_left)
    if chosen.log_messages:
        inkline.session.log = MessageLog(chosen.log_messages)
    if before is not None:
        inkline.session.go_on_with(before)
    inkline.start()
    try:
        connection = Connection(settings, inkline, folder)
    except OSError as error:
        log.warning("Inkline can't start: %s", error)
        inkline.stop()
        return only_say(application, problems.cant_begin(Path(error.filename or folder).name)), None
    notices = connection.start()
    if taken := inkline.listen_to_hotkeys(settings.hotkeys):
        notices.append(problems.hotkeys_taken(taken))
    if ignored:
        notices.append(problems.settings_ignored(ignored))
    inkline.connect_phones(connection)
    inkline.report(notices)
    code = application.exec()
    switches = inkline.session.switches
    inkline.stop()
    inkline.deleteLater()
    # Now, and not after the next round's windows are there: the next `Tidy` then finds them gone.
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    return code, switches


def play(application: QApplication, file: Path) -> int:
    """A recording that was dropped on Inkline.exe, on the monitor that was chosen."""
    try:
        recording = inkfile.read(file)
    except (OSError, inkfile.InkFileError) as error:
        reason = getattr(error, "strerror", None) or str(error)
        return only_say(application, problems.not_a_recording(file.name, reason))
    code = replay.show(recording, None, 1.0)
    if recording.problem:
        return only_say(application, problems.half_a_recording(file.name))
    return code


def already_running(application: QApplication) -> int:
    return only_say(application, problems.ALREADY_RUNNING)


def only_say(application: QApplication, notice: Notice) -> int:
    window = NoticeWindow()
    window.tell([notice], NAME, choices=False)
    application.setQuitOnLastWindowClosed(True)
    window.show()
    application.exec()
    return 1


def keep_a_log(folder: Path) -> None:
    """On the console, or in a file for the packaged app, which has none."""
    handlers = None
    if sys.stderr is None:
        file = folder / LOG_NAME
        handlers = [RotatingFileHandler(file, maxBytes=LOG_BYTES, backupCount=1, encoding="utf-8")]
    form = "%(asctime)s %(name)s: %(message)s"
    logging.basicConfig(level=logging.WARNING, format=form, handlers=handlers)
    if handlers:
        sys.excepthook = lambda *error: log.critical("Inkline met a problem", exc_info=error)
