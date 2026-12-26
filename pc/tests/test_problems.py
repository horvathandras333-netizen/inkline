"""Every problem says what is wrong and what to do, and what the app must never do."""

import ast
import re
import socket
from dataclasses import replace
from pathlib import Path

import pytest
from PySide6.QtWidgets import QPushButton
from test_app import SOURCES, with_phones
from test_monitors import OLED

from inkline import app as app_module
from inkline import config, firewall, notice_window, problems, usb
from inkline.app import Connection
from inkline.firewall import Finding
from inkline.identity import KEY
from inkline.notice_window import NoticeWindow

ROOT = Path(__file__).resolve().parents[2]
INK = (
    'New-NetFirewallRule -DisplayName "Inkline (ink)" -Direction Inbound -Action Allow '
    "-Profile Private -Protocol TCP -LocalPort 47800 -RemoteAddress LocalSubnet"
)
DISCOVERY = (
    'New-NetFirewallRule -DisplayName "Inkline (discovery)" -Direction Inbound -Action Allow '
    "-Profile Private -Protocol UDP -LocalPort 5353 -RemoteAddress LocalSubnet"
)
PROGRAM = r"C:\Apps\Inkline\Inkline.exe"
TCP = "v2.33|Action=Allow|Active=TRUE|Dir=In|Protocol=6|Profile=Private|LPort=47800|"
UDP = (
    "v2.33|Action=Allow|Active=TRUE|Dir=In|Protocol=17|Profile=Private|LPort=5353|RA4=LocalSubnet|"
)


@pytest.fixture
def no_adb(monkeypatch, tmp_path):
    for name in ("ANDROID_HOME", "LOCALAPPDATA", "PATH"):
        monkeypatch.setenv(name, str(tmp_path))


def test_a_port_in_use(started, settings, tmp_path, no_adb):
    with socket.create_server(("127.0.0.1", 0)) as other:
        port = other.getsockname()[1]
        taken = replace(settings, connection=replace(settings.connection, port=port, lan=False))
        inkline = started([OLED], taken)
        connection = Connection(taken, inkline, tmp_path)
        [notice] = connection.start()
        inkline.report([notice])
        connection.stop()
    assert notice.title == "No phone can connect"
    assert f"can't use port {port}, most likely because another program" in notice.text
    assert "Close that program and choose Try again, or choose another port" in notice.text
    assert inkline.shown.windows == [inkline.trouble]


def test_what_the_connection_misses_is_said(started, settings, tmp_path, no_adb):
    free = replace(settings, connection=replace(settings.connection, port=0, lan=False))
    connection = Connection(free, started([OLED], free), tmp_path)
    [notice] = connection.start()
    connection.stop()
    assert "adb.exe wasn't found on this PC. Install Android's Platform Tools, or" in notice.text
    assert r"there is no file at C:\x\adb.exe" in problems.adb_missing(r"C:\x\adb.exe").text

    without = replace(free, usb=replace(free.usb, enabled=False))
    connection = Connection(without, started([OLED], without), tmp_path)
    assert connection.start() == [], "whoever doesn't use a cable isn't bothered"
    connection.phones.add("0" * 32, "S24", "1" * 64)
    connection.stop()

    (tmp_path / KEY).write_text("damaged", encoding="utf-8")
    connection = Connection(without, started([OLED], without), tmp_path)
    assert connection.start() == [problems.NEW_CERTIFICATE], "the phone won't know this PC"
    connection.stop()


@pytest.mark.parametrize(
    ("rules", "missing", "blocked_by"),
    [
        ([], (INK, DISCOVERY), ()),
        ([TCP, UDP], (), ()),
        ([TCP], (DISCOVERY,), ()),
        ([TCP.replace("Private", "Public"), UDP], (INK,), ()),
        ([TCP.replace("Active=TRUE", "Active=FALSE"), UDP], (INK,), ()),
        ([TCP.replace("Dir=In", "Dir=Out"), UDP], (INK,), ()),
        ([TCP + "Svc=dnscache|", UDP], (INK,), ()),
        ([TCP + "RA4=10.1.1.1|", UDP], (INK,), ()),
        ([TCP + r"App=C:\Other.exe|", UDP], (INK,), ()),
        ([f"v2.33|Action=Allow|Active=TRUE|Dir=In|App={PROGRAM.lower()}|"], (), ()),
        ([TCP.replace("LPort=47800", "LPort2_10=47000-48000"), UDP], (), ()),
        (
            [TCP, UDP, f"v2.33|Action=Block|Active=TRUE|Dir=In|App={PROGRAM}|Name=inkline.exe|"],
            (),
            ("inkline.exe",),
        ),
    ],
)
def test_which_firewall_rules_let_a_phone_in(rules, missing, blocked_by):
    assert firewall.judge(rules, 47800, True, PROGRAM) == Finding(missing, blocked_by)


def test_a_firewall_that_blocks(started, settings, tmp_path, monkeypatch):
    monkeypatch.setattr(firewall, "look", lambda *_: Finding((INK, DISCOVERY)))
    copied = []
    monkeypatch.setattr(notice_window, "copy", copied.append)
    inkline = started([OLED])
    with_phones(inkline, tmp_path, "S24 Ultra").port = 47800
    inkline.listening_on([])
    assert inkline.shown.windows == [], "on no private network there is nothing to let in"
    for _ in range(2):  # The network can change. It is said once.
        inkline.listening_on(["192.168.1.10"])
    assert inkline.shown.windows == [inkline.trouble]
    [notice] = inkline.trouble.notices
    assert notice.title == "Windows Firewall keeps phones on your network out"
    assert "Terminal (Admin)" in notice.text
    assert "private network only" in notice.text
    assert notice.commands == (INK, DISCOVERY)
    named = {b.text(): b for b in inkline.trouble.findChildren(QPushButton)}
    named["Copy the commands"].click()
    assert copied == [f"{INK}\n{DISCOVERY}"]
    rule = problems.firewall_blocks(Finding((), ("inkline.exe",)))
    assert "A rule with the name “inkline.exe” blocks Inkline. Press Windows+R" in rule.text
    assert problems.firewall_blocks(Finding()) is None


def test_the_tray_says_what_does_not_work_and_leads_back_to_it(started):
    inkline = started([OLED])
    [entry] = [a for a in inkline.tray.menu.actions() if a.text() == problems.ATTENTION]
    assert not entry.isVisible()
    inkline.report([problems.hotkeys_taken(["Ctrl+Alt+Shift+H (show or hide the overlay)"])])
    assert inkline.told == [
        "Another program already uses Ctrl+Alt+Shift+H (show or hide the overlay)."
    ]
    assert entry.isVisible()
    entry.trigger()
    assert inkline.shown.windows == [inkline.trouble] * 2

    inkline.cable_is(usb.Fault.FAILS)
    assert inkline.told[1:] == ["The phone on the USB cable can't connect."]
    inkline.cable_is(usb.Fault.TAKEN)
    assert [n.title for n in inkline.trouble.notices] == [
        "Some hotkeys don't work", "The phone on the USB cable can't connect"
    ]  # fmt: skip
    assert "already uses port 47800" in inkline.trouble.notices[1].text
    inkline.cable_is(None)
    assert len(inkline.trouble.notices) == 1

    alone = started([OLED])
    alone.server_stopped()
    [notice] = alone.trouble.notices
    assert "Choose Try again" in notice.text
    alone.cable_is(usb.Fault.FAILS)
    alone.cable_is(None)
    assert alone.trouble.notices == [notice]


def test_the_help_for_a_phone_that_is_not_found(started, tmp_path, no_adb):
    inkline = started([OLED])
    with_phones(inkline, tmp_path, "S24 Ultra").port = 47800
    inkline.pairing.help_wanted.emit()
    assert inkline.shown.windows == [inkline.help]
    network, cable = inkline.help.notices
    assert "choose Private network" in network.text
    assert "adb.exe wasn't found" in cable.text
    inkline.listening_on(["192.168.1.10"])
    inkline.tray.help_wanted.emit()
    network = inkline.help.notices[0].text
    assert "on the same network as this PC" in network
    assert "“Type the PC's address” there and type 192.168.1.10." in network
    off = problems.not_connecting([], lan=False, usb=False, firewall=None, adb=None)
    assert all("switched off in Settings" in notice.text for notice in off)
    cable = problems.not_connecting([], lan=True, usb=True, firewall=None, adb=None)[1].text
    assert "USB debugging" in cable


@pytest.fixture
def shown(app, monkeypatch):
    """The windows of `app.main`, which come before there is an Inkline."""
    windows = []
    monkeypatch.setattr(NoticeWindow, "show", lambda self: windows.append(self))
    monkeypatch.setattr(app_module.QApplication, "exec", lambda *_: 0)
    yield windows
    app.setQuitOnLastWindowClosed(False)


def test_a_recording_dropped_on_the_app_is_replayed(shown, monkeypatch, tmp_path):
    played = []
    monkeypatch.setattr(app_module.replay, "show", lambda *what: played.append(what) or 0)
    whole = ROOT / "fixtures" / "ink" / "dots.ink"
    assert app_module.main([str(whole)]) == 0
    assert [(len(each[0].records) > 5, *each[1:]) for each in played] == [(True, None, 1.0)]
    assert shown == []

    cut, wrong = tmp_path / "cut.ink", tmp_path / "wrong.ink"
    cut.write_bytes(whole.read_bytes()[:-3])
    wrong.write_text("no ink")
    assert [app_module.main([str(each)]) for each in (cut, wrong, tmp_path / "gone.ink")] == [1] * 3
    assert len(played) == 2
    texts = [window.notices[0].text for window in shown]
    assert "shown cut.ink up to the place where it is damaged" in texts[0]
    assert "wrong.ink: This is not an Inkline recording. Choose a file" in texts[1]
    assert "gone.ink: No such file or directory. Choose a file" in texts[2]


def test_a_second_copy_says_that_one_is_running(shown):
    data = config.data_dir()
    data.mkdir()
    lock = app_module.QLockFile(str(data / app_module.LOCK_NAME))
    assert lock.tryLock(0)
    try:
        assert app_module.main(["--loopback"]) == 1
    finally:
        lock.unlock()
    [window] = shown
    assert window.notices == [problems.ALREADY_RUNNING]


# --- what must be in the texts, and what must not be in the source

AMERICAN = re.compile(
    r"\b(colou?r(?<!colour)|colors?|gray|center(ed)?|favorite|behavior|neighbor|canceled|canceling"
    r"|labeled|modeled|traveled|dialog|license[sd]?|analog|catalog|defense|meter|check mark"
    r"|\w+(?<!pr)(?<!s)(?<!res)iz(e|es|ed|ing|ation)|\w+yz(e|es|ed|ing)|cell ?phone|gotten)\b",
    re.IGNORECASE,
)
FINE = {"size", "sizes", "resize", "resized", "resizing"}


def british(text: str) -> list[str]:
    return [m[0] for m in AMERICAN.finditer(text) if m[0].lower() not in FINE]


def test_the_word_list_finds_american_spelling():
    assert british("Color gray, centered, organize it, analyzed, the dialog, canceled") == [
        "Color", "gray", "centered", "organize", "analyzed", "dialog", "canceled"
    ]  # fmt: skip
    assert british("The colour, a size, resized, centred, organise, the prize") == []


def texts_of(path: Path) -> list[str]:
    """Every text in the code. The notes for programmers aren't shown to anybody."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    notes = {
        id(node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
    }
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in notes
    ]


def test_no_american_spelling_in_what_the_user_reads():
    """R62, as far as a list of words can tell: the PC's texts, the notes in config.toml, the
    phone's texts and the README."""
    phone = ROOT / "android" / "app" / "src" / "main"
    read = {
        **{path: texts_of(path) for path in SOURCES},
        **{
            path: [path.read_text(encoding="utf-8")]
            for path in (
                config.DEFAULTS_PATH,
                phone / "res" / "values" / "strings.xml",
                ROOT / "README.md",
            )
        },
    }
    for path in sorted((phone / "java").rglob("*.kt")):
        read[path] = re.findall(r'"([^"\n]*)"', path.read_text(encoding="utf-8"))
    # Qt's style sheets have a word of their own for it.
    [look] = [path for path in SOURCES if path.name == "look.py"]
    read[look] = [re.sub(r"[\w-]*\bcolor:", "", text) for text in read[look]]
    assert sum(len(texts) for texts in read.values()) > 500
    found = {
        path.name: words for path, texts in read.items() if (words := british(" ".join(texts)))
    }
    assert found == {}


# R63: ink goes to the PC, and nothing else goes anywhere.
OUT_OF_SCOPE = re.compile(
    r"BitBlt|PrintWindow|ImageGrab|grabWindow|GraphicsCapture|DuplicateOutput|\bmss\b"
    r"|InjectTouch|InjectSyntheticPointer|MediaProjection|AccessibilityService|WebView"
    r"|HttpURLConnection|urllib|http\.client|requests\.|smtplib|analytics|telemetry|crashlytics"
    r"|firebase|sentry",
    re.IGNORECASE,
)
ADDRESS = re.compile(r"https?://[^\s\"']+")


def test_the_source_has_no_way_out_of_the_network_and_no_picture_of_a_screen():
    """R63, as far as a search for names in the source can tell. `test_connection.py` checks
    where the server listens, and verify what the finished APK may do."""
    phone = ROOT / "android" / "app"
    kotlin = sorted((phone / "src" / "main" / "java").rglob("*.kt"))
    assert len(kotlin) > 15
    for path in (*SOURCES, *kotlin):
        text = path.read_text(encoding="utf-8")
        assert not (found := OUT_OF_SCOPE.search(text)), f"{path.name}: {found[0]}"
        addresses = ADDRESS.findall(text)
        # The phone's way to the PC, whose certificate it has pinned.
        expected = (
            ["https://${address.host}:${address.port}/"] if "SecureDialler" in path.name else []
        )
        assert addresses == expected, path.name

    wanted = (ROOT / "pc" / "requirements.txt").read_text(encoding="utf-8")
    assert re.findall(r"^([\w-]+)==", wanted, re.MULTILINE) == [
        "PySide6-Essentials", "websockets", "zeroconf", "cryptography", "tomlkit"
    ]  # fmt: skip
    gradle = (phone / "build.gradle.kts").read_text(encoding="utf-8")
    libraries = re.findall(r'^\s+implementation\((?:platform\()?"([\w.]+):', gradle, re.MULTILINE)
    assert set(libraries) == {
        "androidx.core", "androidx.activity", "androidx.compose", "androidx.compose.ui",
        "androidx.compose.material3", "androidx.graphics", "org.jetbrains.kotlinx",
        "com.squareup.okhttp3",
    }  # fmt: skip


def test_the_firewall_commands_are_the_same_everywhere_and_never_run():
    """R33: for private networks and the PC's own network. The app only shows them."""
    assert firewall.command("ink", "TCP", 47800) == INK
    assert firewall.command("discovery", "UDP", 5353) == DISCOVERY
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert re.findall(r"^New-NetFirewallRule.*$", readme, re.MULTILINE) == [INK, DISCOVERY]
    for path in SOURCES:
        text = path.read_text(encoding="utf-8")
        for word, only_in in (
            ("New-NetFirewallRule", "firewall.py"),
            ("subprocess", "usb.py"),  # For adb.
            ("SetValueEx", "startup.py"),  # For "Start with Windows".
            ("runas", None),
            ("HNetCfg", None),
        ):
            assert word not in text or path.name == only_in, f"{path.name}: {word}"
