"""Uses the packaged `dist/Inkline/Inkline.exe` the way somebody would (gate G6).

    python tools/try_exe.py alone    without the phone: problems, settings, a second copy, and a
                                     recording that is dropped on the exe
    python tools/try_exe.py phone    with the APK: the old pairing, then a new one and ink over
                                     `adb reverse` and over the LAN, about 7 minutes

The exe is a program of its own here. Its windows are read and clicked through Windows'
accessibility, and what a phone sent is read from `--log-messages`. Its data is in
`.devdata/`, never in the real folder of the user. Windows appear on the ASUS, so nobody may
be using the PC. "Start with Windows" is only looked at.

Look at every picture in `evidence/e2e/exe/` before it is committed. Exit codes: 0 done,
1 failed, 3 the phone is in use or not there.
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from collections import Counter
from collections.abc import Callable
from ctypes import wintypes
from pathlib import Path

import e2e
import numpy as np
from e2e import PC_NAME, TEST_DATA, Hand, conditions, expect, until, words
from PySide6.QtWidgets import QApplication

import desktop
import device
import evidence as pictures
from inkline import (
    config,
    pairing_window,
    problems,
    settings_window,
    startup,
    winapi,
)
from inkline.identity import Phones

ROOT = Path(__file__).resolve().parents[1]
EXE = ROOT / "dist" / "Inkline" / "Inkline.exe"
ALONE = TEST_DATA / "exe"
OUT = e2e.EVIDENCE / "exe"
LIMIT_S = {"alone": 6 * 60, "phone": 10 * 60}
MINUTES = 9
WM_QUIT = 0x0012
RECORDING = ROOT / "fixtures" / "ink" / "fast_curves.ink"
INK_REACH = 4
"""So many pixels around a point of the recording's own list are looked at."""
STOP_S = 20
START_S = 30.0
CODE = re.compile(r"^\d{3} ?\d{3}$")
ASK_WINDOWS = """
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$A = [Windows.Automation.AutomationElement]
$mine = New-Object Windows.Automation.PropertyCondition($A::ProcessIdProperty, [int]$env:TRY_PID)
$all = [Windows.Automation.Condition]::TrueCondition
$seen = foreach ($window in $A::RootElement.FindAll('Children', $mine)) {
  if ($env:TRY_WINDOW -and $window.Current.Name -ne $env:TRY_WINDOW) { continue }
  foreach ($part in $window.FindAll('Descendants', $all)) {
    $now = $part.Current
    $kind = $now.ControlType.ProgrammaticName -replace 'ControlType.', ''
    $pattern = $null; $value = $null; $on = $null
    if ($part.TryGetCurrentPattern([Windows.Automation.ValuePattern]::Pattern, [ref]$pattern)) {
      $value = $pattern.Current.Value
      if ($kind -eq 'Edit' -and $now.Name -eq $env:TRY_SET) { $pattern.SetValue($env:TRY_TO) }
    }
    if ($part.TryGetCurrentPattern([Windows.Automation.TogglePattern]::Pattern, [ref]$pattern)) {
      $on = "$($pattern.Current.ToggleState)" -eq 'On'
    }
    if ($kind -eq 'Button' -and $now.Name -eq $env:TRY_CLICK -and $now.IsEnabled -and
        $env:TRY_WINDOW) {
      $part.GetCurrentPattern([Windows.Automation.InvokePattern]::Pattern).Invoke()
    }
    [pscustomobject]@{ window = $window.Current.Name; kind = $kind; name = $now.Name
                       enabled = $now.IsEnabled; value = $value; on = $on }
  }
}
ConvertTo-Json @($seen) -Compress
"""


class Exe:
    """One run of the packaged app. Leaving the `with` block always ends it."""

    def __init__(self, folder: Path, *options: str) -> None:
        self._log = Path(tempfile.mkdtemp(prefix="inkline-exe-")) / "messages.jsonl"
        self._process = subprocess.Popen(
            [EXE, "--log-messages", self._log, *options],
            env=os.environ | {config.DATA_DIR_VARIABLE: str(folder)},
        )
        self.pid = self._process.pid
        self._read = 0

    def __enter__(self) -> Exe:
        return self

    def __exit__(self, *_: object) -> None:
        if self._process.poll() is None:
            try:
                self.quit()
            except (AssertionError, subprocess.TimeoutExpired):
                self._process.kill()  # Our own process, and only this one.
                self._process.wait(STOP_S)
                raise
        shutil.rmtree(self._log.parent, ignore_errors=True)

    def quit(self) -> None:
        """As `Quit Inkline` does: the event loop ends and the app takes back its tunnel."""
        for _, window in self.windows().values():
            thread = desktop.user32.GetWindowThreadProcessId(window, None)
            expect(desktop.user32.PostThreadMessageW(thread, WM_QUIT, 0, 0), "it can't be asked")
            break
        code = self._process.wait(STOP_S)
        expect(code == 0, f"Inkline.exe ended with {code}")

    def code(self) -> int:
        return self._process.wait(STOP_S)

    def running(self) -> bool:
        return self._process.poll() is None

    def windows(self) -> dict[str, tuple[bool, int]]:
        """Its windows by title: whether each can be seen, and its handle."""
        found: dict[str, tuple[bool, int]] = {}

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def one(window: int, _: int) -> bool:
            owner = wintypes.DWORD()
            desktop.user32.GetWindowThreadProcessId(window, ctypes.byref(owner))
            if owner.value == self.pid:
                title = ctypes.create_unicode_buffer(200)
                desktop.user32.GetWindowTextW(window, title, len(title))
                visible = bool(desktop.user32.IsWindowVisible(window))
                found[title.value] = max(found.get(title.value, (False, 0)), (visible, window))
            return True

        desktop.user32.EnumWindows(one, 0)
        return found

    def shows(self, title: str) -> int:
        """Waits for a window of this name."""
        return until(
            lambda: (now := self.windows().get(title, (False, 0)))[0] and now[1],
            f"the window {title!r}",
            START_S,
        )

    def parts(self, **task: str) -> list[dict]:
        """What is in its windows, or in `window` alone, which is much faster. `click` with
        `window`, or `set` with `to`, does it."""
        environment = {f"TRY_{name.upper()}": value for name, value in task.items()}
        done = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ASK_WINDOWS],
            env=os.environ | {"TRY_PID": str(self.pid)} | environment,
            capture_output=True, stdin=subprocess.DEVNULL, timeout=60, encoding="utf-8",
        )  # fmt: skip
        expect(done.returncode == 0, f"Windows can't read the windows: {done.stderr[-400:]}")
        return json.loads(done.stdout or "[]")

    def click(self, window: str, button: str) -> None:
        there = self.parts(click=button, window=window)
        expect(
            any(p["name"] == button and p["enabled"] for p in there), f"no {button!r} in {window!r}"
        )

    def picture(self, title: str, name: str) -> None:
        window = self.shows(title)
        time.sleep(0.3)  # Until it has painted itself.
        place = winapi.window_rect(window)
        save_picture(desktop.capture(window, place.width, place.height, whole=True), name)

    def messages(self) -> list[dict]:
        """What the phone sent since the last time this was asked."""
        return [each for each in self.log() if each["from"] != "pc"]

    def log(self) -> list[dict]:
        """The same with what Inkline.exe sent, its latency figures among it."""
        # The part after the last line break isn't finished yet.
        lines = self._log.read_text("utf-8").split("\n")[:-1] if self._log.exists() else []
        new, self._read = lines[self._read :], len(lines)
        return [json.loads(line) for line in new]

    def connections(self) -> dict[str, int]:
        """Its open sockets by kind. No address is ever kept."""
        listed = subprocess.run(["netstat", "-ano"], capture_output=True, text=True, timeout=60)
        kinds: Counter = Counter()
        for line in listed.stdout.splitlines():
            parts = line.split()
            if len(parts) < 4 or parts[-1] != str(self.pid):
                continue
            there = parts[2].rsplit(":", 1)[0].strip("[]").split("%")[0]
            if parts[0] == "UDP":
                kinds[f"UDP, port {parts[1].rsplit(':', 1)[1]}"] += 1
            elif parts[3] == "LISTENING":
                local = parts[1].rsplit(":", 1)[0].strip("[]")
                kinds[
                    "listens on this PC only" if _is_loopback(local) else "listens on the LAN"
                ] += 1
            elif _is_loopback(there):
                kinds["to this PC itself"] += 1
            else:
                near = there.startswith(("10.", "192.168.", "fe80:")) or re.match(
                    r"172\.(1[6-9]|2\d|3[01])\.", there
                )
                kinds["to the LAN" if near else "TO THE INTERNET"] += 1
        expect("TO THE INTERNET" not in kinds, "a connection leaves the network")
        return dict(kinds)


def _is_loopback(address: str) -> bool:
    return address.startswith("127.") or address == "::1"


def save_picture(pixels: np.ndarray, name: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    pictures.save(pixels.astype(np.uint8), OUT / name)


def none_left() -> None:
    listed = subprocess.run(
        ["tasklist", "/FI", f"IMAGENAME eq {EXE.name}", "/NH"], capture_output=True, text=True
    )
    expect(EXE.name not in listed.stdout, "an Inkline.exe is still running")


def replays() -> str:
    """README.md's "drop the file on Inkline.exe": Windows starts the exe with the file's name."""
    rect = desktop.asus().rect
    wanted = json.loads(RECORDING.with_suffix(".json").read_text("utf-8"))["probes"]

    def ink(now: np.ndarray) -> np.ndarray:
        return abs(now - now[rect.height // 20, rect.width // 20]).sum(axis=2) > 60

    with desktop.backdrop(rect), Exe(ALONE, str(RECORDING)) as exe:
        whole = desktop.grab(rect)
        while exe.running():
            desktop.pump(0.1)
            now = desktop.grab(rect)
            if ink(now).sum() >= ink(whole).sum():
                whole = now  # The drawing is whole when there is most ink.
        expect(exe.code() == 0, "Inkline.exe did not end well after the replay")
    save_picture(whole[::2, ::2], "recording-dropped.png")
    for x, y, what in wanted:
        across, down = round(x * rect.width), round(y * rect.height)
        near = ink(whole)[
            down - INK_REACH : down + INK_REACH, across - INK_REACH : across + INK_REACH
        ]
        expect(near.any() == (what == "ink"), f"{x}, {y} is not {what}")
    return f"{len(wanted)} places as in {RECORDING.stem}.json, and it ends by itself"


def refuses(file: Path) -> str:
    """A file that is no recording is said, not swallowed."""
    with Exe(ALONE, str(file)) as exe:
        exe.shows("Inkline")
        said = " ".join(part["name"] for part in exe.parts())
        title = problems.not_a_recording(file.name, "").title
        expect(title in said and file.name in said, f"it says {said!r}")
        exe.picture("Inkline", "not-a-recording.png")
        exe.click("Inkline", "Close")
        expect(exe.code() == 1, "the exe went on")
    return title


def alone() -> None:
    shutil.rmtree(ALONE, ignore_errors=True)
    os.environ[config.DATA_DIR_VARIABLE] = str(ALONE)
    config.save_settings("monitor", desktop.asus().id._asdict())
    report = conditions()
    trouble, settings = problems.ATTENTION, settings_window.TITLE
    pairing = pairing_window.TITLE
    with (
        socket.create_server(("127.0.0.1", 0)) as other,
        socket.create_server(("127.0.0.1", 0)) as soon_free,
    ):
        taken, free = other.getsockname()[1], soon_free.getsockname()[1]
        soon_free.close()
        config.save_settings(
            "connection", {"name": PC_NAME, "lan": False, "discovery": False, "port": taken}
        )
        config.save_settings("usb", {"only": "no phone"})
        with Exe(ALONE) as exe:
            exe.picture(trouble, "port-in-use.png")
            said = " ".join(part["name"] for part in exe.parts(window=trouble))
            expect(problems.port_in_use(taken).text in said, f"it says {said!r}")
            expect(pairing not in exe.windows(), "pairing opened, and it can't work")
            report["a port that is taken"] = problems.port_in_use(taken).text

            exe.click(trouble, "Settings")
            exe.picture(settings, "settings.png")
            parts = exe.parts(window=settings)
            [tick] = [part for part in parts if part["name"] == "Start with Windows"]
            expect(tick["enabled"] and tick["on"] is False, f"Start with Windows: {tick}")
            expect(not startup.is_on(EXE), "Start with Windows is on")
            report["Start with Windows at the first start"] = "can be ticked, and is off"
            exe.parts(window=settings, set="Port", to=str(free))
            exe.click(settings, "Save")
            until(lambda: not exe.windows().get(trouble, (False, 0))[0], "a new start")
            exe.shows(pairing)
            until(lambda: exe.connections().get("listens on this PC only"), "the new port")
            expect(config.load()[0].connection.port == free, "the port wasn't saved")
            report["the port changed in Settings"] = "saved, and Inkline listens on it at once"
            exe.picture(pairing, "pairing.png")
            exe.click(pairing, problems.NOT_CONNECTING)
            exe.picture(problems.NOT_CONNECTING, "help.png")

            with Exe(ALONE) as second:
                exe_title = "Inkline"
                until(
                    lambda: any("already running" in p["name"] for p in second.parts()),
                    "the second copy's window",
                )
                second.picture(exe_title, "already-running.png")
                second.click(exe_title, "Close")
                expect(second.code() == 1, "the second copy went on")
            report["a second copy"] = problems.ALREADY_RUNNING.title
            report["open connections"] = exe.connections()
        log = ALONE / "inkline.log"
        report["what it wrote to inkline.log"] = log.read_text("utf-8") if log.exists() else ""
    report["a recording dropped on Inkline.exe"] = replays()
    report["a file that is no recording"] = refuses(ROOT / "README.md")
    none_left()
    report["after Quit"] = "no Inkline.exe left"
    save("alone.json", report)


def save(name: str, report: dict) -> None:
    built = {"built at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(EXE.stat().st_mtime))}
    e2e.save(f"exe/{name}", report | {"Inkline.exe": built})


def phone_test(phone: device.Phone) -> None:
    hand, report = Hand(phone), conditions()
    e2e.use_test_copy(phone)
    rect = desktop.asus().rect

    def one_stroke(exe: Exe, what: str) -> dict:
        """From the pen on the phone to the pixels on the ASUS, where no other ink is."""
        if words("type_address") in hand.texts():  # The panel is still open.
            hand.tap(hand.sees(words("connected_by_cable", PC_NAME), words("connected", PC_NAME)))
            until(lambda: words("type_address") not in hand.texts(), "the panel to close")
        hand.tap(words("open_toolbar"))
        hand.tap(words("clear"))
        hand.tap(words("close_toolbar"))
        hand.sees(words("open_toolbar"))
        time.sleep(0.5)  # It takes a moment to close, and it covers the outline.
        hand.find_target()
        exe.messages()
        with desktop.backdrop(rect):
            desktop.pump(0.3)
            hand.swipe((0.2, 0.3), (0.8, 0.7), 600)
            until(lambda: _pumped(desktop.grab(rect)), "a picture of the ASUS")
            desktop.pump(1.0)
            screen = desktop.grab(rect)
        kinds = Counter(message["message"] for message in exe.messages())
        expect(kinds["StrokeBegin"] == 1 and kinds["StrokeEnd"] == 1, f"{what}: {dict(kinds)}")
        save_picture(screen[::2, ::2], f"{what}-pc.png")
        hand.look(f"exe/{what}-phone.png")
        x, y = rect.width // 2, rect.height // 2
        middle = screen[y - 40 : y + 40, x - 40 : x + 40]
        plain = screen[rect.height // 10, rect.width * 9 // 10]
        changed = int((abs(middle - plain).sum(axis=2) > 60).sum())
        everywhere = (abs(screen - plain).sum(axis=2) > 60).nonzero()
        expect(changed > 50, f"{what}: no ink in the middle of the ASUS ({changed} px)")
        reach = [
            round(float(at) / size, 3)
            for found, size in zip(everywhere, (rect.height, rect.width), strict=True)
            for at in (found.min(), found.max())
        ]
        expect(
            np.allclose(reach, (0.3, 0.7, 0.2, 0.8), atol=0.01), f"{what}: the ink is at {reach}"
        )
        return {
            "messages from the phone": dict(kinds),
            "ink in the middle of the ASUS, px": changed,
            "the ink reaches from and to, as shares (top, bottom, left, right)": reach,
            "open connections of Inkline.exe": exe.connections(),
        }

    def pair_anew(exe: Exe, choice: str, connected: str) -> None:
        """README.md's steps, with the code in the exe's window."""
        pairing = pairing_window.TITLE
        exe.shows(pairing)  # By itself, because no phone is paired.
        exe.click(pairing, problems.NOT_CONNECTING)
        exe.shows(problems.NOT_CONNECTING)
        phone.adb("shell", f"am force-stop {device.APP}")  # Its panel is closed then.
        phone.launch()
        hand.open_connection()
        hand.sees(choice)
        hand.look(f"exe/phone-{connected}-1-choose.png")
        hand.tap(choice)
        code = until(
            lambda: next(
                (p["name"] for p in exe.parts(window=pairing) if CODE.match(p["name"])), None
            ),
            "a code on the PC",
            START_S,
        )
        hand.sees(words("type_code"))
        phone.input("text", code.replace(" ", ""))
        hand.sees(words("code_matches"))
        hand.look(f"exe/phone-{connected}-2-code-matches.png")
        exe.click(pairing, "Allow")
        hand.sees(words(connected, PC_NAME))
        hand.look(f"exe/phone-{connected}-3-paired.png")

    def change_a_setting(exe: Exe) -> str:
        """Inkline begins again with it. The phone comes back and sends the drawing."""
        exe.click(problems.NOT_CONNECTING, "Settings")
        exe.shows(settings_window.TITLE)
        exe.parts(window=settings_window.TITLE, set="Ghost ink fades in", to="4")
        exe.messages()
        exe.click(settings_window.TITLE, "Save")
        came: list[str] = []
        until(
            lambda: came.extend(each["message"] for each in exe.messages()) or "StrokeEnd" in came,
            "the drawing once more",
        )
        expect(config.load()[0].ghost.seconds == 4, "the setting wasn't saved")
        config.save_settings("ghost", {"seconds": 3.0})
        hand.sees(words("connected_by_cable", PC_NAME))
        return "saved, the phone came back by itself and sent the drawing again"

    def forget_both(end: Callable[[], None] | None = None) -> None:
        if words("forget") not in hand.texts():
            hand.open_connection()
        hand.tap(words("forget"))
        hand.sees(words("usb_cable"))
        if end:
            end()
        phones = Phones(TEST_DATA)
        for paired in phones.all():
            phones.remove(paired.phone_id)

    def seconds_to_connect(exe: Exe) -> dict[str, float]:
        """From starting the phone's app, which first asks for a cable that isn't there."""
        phone.adb("shell", f"am force-stop {device.APP}")
        time.sleep(2)
        exe.log()
        began = time.perf_counter_ns()  # The same clock as in the exe's log.
        first_picture = phone.launch() / 1000
        connected = until(
            lambda: next((e["at_ns"] for e in exe.log() if e["message"] == "Welcome"), None),
            "the phone to connect",
        )
        expect(no_tunnel(), "there is a tunnel")
        return {
            "until its first picture": round(first_picture, 2),
            "until connected": round((connected - began) / 1e9, 2),
        }

    def latency(exe: Exe) -> dict:
        """R35: the exe's own figures, with its overlay on the ASUS. The same as in the HUD."""
        expect(no_tunnel(), "there is a tunnel")
        hand.tap(words("open_toolbar"))
        hand.tap(words("hud"))
        hand.tap(words("close_toolbar"))
        hand.sees(words("open_toolbar"))
        time.sleep(0.5)
        hand.find_target()
        exe.log()
        for number in range(e2e.ROUNDS):
            for i in range(4):
                y = 0.4 + 0.1 * i
                hand.swipe((0.35, y), (0.75, y + 0.02 * number), 1000)
        time.sleep(3 * config.load()[0].hud.every_s)
        hand.look("exe/lan-hud-phone.png")
        seen = exe.log()
        [*_, last] = (each for each in seen if each["message"] == "Stats")
        expect(no_tunnel(), "there is a tunnel")
        expect(exe.connections().get("to the LAN"), "no LAN")
        hand.tap(words("open_toolbar"))
        hand.tap(words("hud"))
        hand.tap(words("close_toolbar"))
        return {
            "input": "the pen injected on the phone with adb, so without its digitiser",
            "the phone's Wi-Fi": e2e.wifi_band(phone),
            "`adb reverse --list` of the phone, before and after": "empty",
            "samples": sum(each["samples"] for each in seen if each["message"] == "Samples"),
            "Inkline.exe says, ms": {
                "from the pen sample to the repaint request, p50": round(last["request_p50"], 1),
                "from the pen sample to the repaint request, p95": round(last["request_p95"], 1),
                "from the pen sample to the end of the repaint, p50": round(last["paint_p50"], 1),
                "from the pen sample to the end of the repaint, p95": round(last["paint_p95"], 1),
                "over so many samples": last["count"],
                "the clocks may be wrong by": round(last["clock_error"], 1),
            },
        }

    def no_tunnel() -> bool:
        return not phone.adb("reverse", "--list").strip()

    if Phones(TEST_DATA).all():
        with Exe(TEST_DATA, "--loopback", "--no-mdns") as exe:
            phone.launch()
            hand.sees(words("connected_by_cable", PC_NAME))
            report["the old pairing after `adb install -r`"] = "connected by itself"
            report["adb reverse, the old pairing"] = one_stroke(exe, "tunnel")
            forget_both(exe.quit)
            expect(no_tunnel(), "a tunnel was left")
            report["the tunnel after Quit"] = "taken back"
    else:
        report["the old pairing after `adb install -r`"] = "there was none, so not tried"

    with Exe(TEST_DATA, "--loopback", "--no-mdns") as exe:
        pair_anew(exe, words("usb_cable"), "connected_by_cable")
        report["adb reverse, a new pairing"] = one_stroke(exe, "cable")
        report["a setting changed while the phone is connected"] = change_a_setting(exe)
        forget_both(exe.quit)

    # The LAN, as in the real app: port 47800, discovery on, and no tunnel.
    config.save_settings("connection", {"lan": True, "discovery": True})
    config.save_settings("usb", {"only": "no phone"})
    try:
        with Exe(TEST_DATA) as exe:
            pair_anew(exe, PC_NAME, "connected")
            expect(no_tunnel(), "there is a tunnel")
            report["LAN, a new pairing with the PC from the list"] = seen = one_stroke(exe, "lan")
            expect(seen["open connections of Inkline.exe"].get("to the LAN"), "no LAN")
            report["open connections of the phone's app"] = phone_connections(phone)
            report["LAN, seconds from starting the phone's app, three times"] = [
                seconds_to_connect(exe) for _ in range(3)
            ]
            report["LAN, latency"] = found = latency(exe)
            p95 = found["Inkline.exe says, ms"]["from the pen sample to the repaint request, p95"]
            expect(
                found["Inkline.exe says, ms"]["over so many samples"] > 0, "nothing was measured"
            )
            expect(p95 <= e2e.LAN_TARGET_MS, f"p95 {p95} ms is over the target of R35")
    except Exception:
        print(f"Measured before it failed: {report}", file=sys.stderr)
        raise
    finally:
        e2e.use_test_copy(phone)
    none_left()
    save("phone.json", report)


def _pumped(answer: object) -> bool:
    desktop.pump(0.05)
    return answer is not None


def phone_connections(phone: device.Phone) -> dict[str, int]:
    """What Android's tables say about sockets of Inkline's user, without the addresses."""
    listed = phone.adb("shell", f"cmd package list packages -U {device.APP}")
    user = re.search(rf"package:{re.escape(device.APP)} uid:(\d+)", listed)[1]
    kinds: Counter = Counter()
    for table in ("tcp", "tcp6"):
        for line in phone.adb("shell", f"cat /proc/net/{table}").splitlines()[1:]:
            parts = line.split()
            if parts[7] == user and parts[3] == "01":
                port = int(parts[2].split(":")[1], 16)
                kinds[f"open, to port {port}"] += 1
    return dict(kinds)


def main(argv: list[str]) -> int:
    if argv not in (["alone"], ["phone"]):
        print(__doc__)
        return 2
    if not EXE.exists():
        print(f"{EXE} isn't built: python tools/build_exe.py", file=sys.stderr)
        return 1
    _application = QApplication.instance() or QApplication(sys.argv[:1])
    try:
        none_left()
        with desktop.time_limit(LIMIT_S[argv[0]]):
            if argv == ["alone"]:
                alone()
            else:
                with device.phone(MINUTES) as phone:
                    phone.install(e2e.APK)
                    phone_test(phone)
        return 0
    except device.PhoneBusy as busy:
        print(busy, file=sys.stderr)
        return device.NOT_AVAILABLE
    except (AssertionError, device.PhoneError, subprocess.SubprocessError) as error:
        print(f"FAILED: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
