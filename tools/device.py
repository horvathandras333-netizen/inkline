"""The phone for tests, used without getting in anybody's way.

    python tools/device.py status             free or not, and why
    python tools/device.py wait               until it is free, 25 minutes at most
    python tools/device.py launch             Inkline over the lock screen
    python tools/device.py screenshot FILE    only while Inkline has the focus
    python tools/device.py release            stop Inkline and the screen

In a script, which releases the phone by itself at the end:

    with device.phone(minutes=5) as phone:
        phone.launch()
        phone.input("stylus", "swipe", 400, 400, 900, 700, 300)
        phone.screenshot(path)

Exit codes: 0 done or free, 1 failed, 3 the phone is in use or not there.
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

MODEL = "SM-S928B"
APP = "com.h4ndr3x.inkline"
LOCK_SCREEN = "NotificationShade"
# Another job uses the phone in these minutes of every hour.
SHARED_FROM, SHARED_TO = 5, 25
USUAL_MINUTES = 5
WAIT_MINUTES = 25
WAIT_STEP_S = 20
# On the charger this phone never turns its screen off. A lock screen or a home
# screen that nobody has touched for this long is nobody's.
LOCK_SCREEN_UNTOUCHED_S = 2 * 60
HOME_SCREEN_UNTOUCHED_S = 10 * 60
ADB_TIMEOUT_S = 30
# Another project can test on a locked, dark phone, which looks free. While this
# file is there the phone is theirs. In the main folder, also from a worktree. An
# old one counts no more: whoever wrote it may be gone. Write it again to renew it.
RESERVED = Path(__file__).resolve().parents[2] / "inkline" / ".sessions" / "phone-reserved.txt"
RESERVED_S = 2 * 60 * 60
# The phone's time of our own last touch, so that a second run on an unlocked phone
# needn't wait for our own first one to be forgotten. SafeInjector writes the times
# of its events to the phone's log under this tag.
OWN_TOUCH = RESERVED.with_name("own-touch.txt")
OWN_TOUCH_TAG = "InklineOwnTouch"
# Android hands on a touch as "somebody is there" only every so often.
OWN_TOUCH_MS = 1000
FOCUS_TIMEOUT_S = 10
NOT_AVAILABLE = 3


class PhoneBusy(Exception):
    """The phone is in use, not connected, or the time on it is up."""


class PhoneError(Exception):
    """The phone was there, but something on it went wrong."""


def shared_window(now: datetime, minutes: float) -> str | None:
    """Why a test of that many minutes can't start now because of the other job."""
    into = now.minute + now.second / 60
    if SHARED_FROM <= into < SHARED_TO:
        return f"phone in use: shared from :{SHARED_FROM:02} to :{SHARED_TO:02}"
    if into + minutes > (60 if into >= SHARED_TO else 0) + SHARED_FROM:
        return f"phone in use: {minutes:g} minutes would run past :{SHARED_FROM:02}"
    return None


def seconds_left(now: datetime) -> float:
    """Until the other job needs the phone."""
    end = now.replace(minute=SHARED_FROM, second=0, microsecond=0)
    if now.minute >= SHARED_FROM:
        end += timedelta(hours=1)
    return (end - now).total_seconds()


def addresses(listing: str) -> list[str]:
    """The entries of `adb devices -l` that are our model, ip:port before the mDNS name."""
    model = MODEL.replace("-", "_")
    found = [
        match[1]
        for line in listing.splitlines()
        if (match := re.match(rf"(\S.*?)\s+device\s.*\bmodel:{model}\b", line))
    ]
    return sorted(found, key=lambda address: "_adb-tls-connect" in address)


def adb(*args: object, timeout: float = ADB_TIMEOUT_S, binary: bool = False):
    sdk = os.environ.get("ANDROID_HOME") or Path(os.environ["LOCALAPPDATA"], "Android", "Sdk")
    path = Path(sdk, "platform-tools", "adb.exe")
    program = str(path) if path.exists() else shutil.which("adb")
    if program is None:
        raise PhoneBusy("phone not connected: adb is not installed")
    text = {} if binary else {"text": True, "encoding": "utf-8", "errors": "replace"}
    return subprocess.run(
        [program, *map(str, args)],
        capture_output=True,
        stdin=subprocess.DEVNULL,
        timeout=timeout,
        check=False,
        **text,
    )


def find() -> str:
    """One address of the phone. It is often listed twice, by address and by name."""
    try:
        found = addresses(adb("devices", "-l").stdout)
        if not found:
            reconnect()
            found = addresses(adb("devices", "-l").stdout)
        serials = {}
        for address in found:
            serial = adb("-s", address, "shell", "getprop", "ro.serialno").stdout.strip()
            if serial:
                serials.setdefault(serial, address)
    except subprocess.TimeoutExpired as error:
        raise PhoneBusy("phone not connected: adb does not answer") from error
    if not serials:
        raise PhoneBusy(f"phone not connected: no {MODEL} in `adb devices`")
    if len(serials) > 1:
        raise PhoneBusy(f"phone not clear: {len(serials)} phones are an {MODEL}")
    return next(iter(serials.values()))


def reconnect() -> None:
    """Wireless debugging changes its port. The first listing after a start is empty."""
    adb("mdns", "services")
    listing = adb("mdns", "services").stdout
    already = adb("devices").stdout
    for address in re.findall(r"_adb-tls-connect\._tcp\.?\s+(\S+:\d+)", listing):
        if address in already:  # Somebody else's phone, and perhaps in use.
            continue
        adb("connect", address)
        if address not in addresses(adb("devices", "-l").stdout):
            adb("disconnect", address)


class Phone:
    def __init__(self, address: str):
        self.address = address
        self._tunnels: list[str] = []

    def adb(self, *args: object, timeout: float = ADB_TIMEOUT_S, binary: bool = False):
        """Any adb command for this phone. Not for input: that is `input`."""
        left = seconds_left(datetime.now())
        if left <= 0 or shared_window(datetime.now(), 0):
            raise PhoneBusy("phone in use: the time on it is up")
        return self._adb(*args, timeout=min(timeout, left), binary=binary)

    def _adb(self, *args: object, timeout: float = ADB_TIMEOUT_S, binary: bool = False):
        done = adb("-s", self.address, *args, timeout=timeout, binary=binary)
        if done.returncode != 0:
            error = done.stderr.decode(errors="replace") if binary else done.stderr + done.stdout
            raise PhoneError(f"adb {args[0]} failed: {error.strip()[-400:]}")
        return done.stdout

    def awake(self) -> bool:
        return "mWakefulness=Awake" in self._adb("shell", "dumpsys power | grep mWakefulness=")

    def locked(self) -> bool:
        """The lock screen is there, also when Inkline is shown over it."""
        found = self._adb("shell", "dumpsys window policy | grep showing= || true")
        return "showing=true" in found

    def last_touch(self) -> tuple[str, float]:
        """The phone's time of the last touch or key, and the seconds since then.

        0 seconds if the phone doesn't say.
        """
        found = self._adb("shell", "dumpsys power | grep -E 'mLastWakeTime|mLastUserActivityTime'")
        wake = re.search(r"mLastWakeTime=(\d+) \((\d+) ms ago\)", found)
        touch = re.search(r"mLastUserActivityTime\S*=(\d+)", found)
        if not wake or not touch:
            return "", 0
        return touch[1], (int(wake[1]) + int(wake[2]) - int(touch[1])) / 1000

    def _injected(self) -> str:
        """The phone's time of the last event that a test on the phone sent."""
        found = self._adb("shell", f"logcat -d -v raw -s {OWN_TOUCH_TAG}:I | tail -n 1")
        return found.strip() if found.strip().isdigit() else ""

    def focus(self) -> str:
        """What has the focus, without the other windows' details."""
        found = self._adb("shell", "dumpsys window | grep mCurrentFocus || true")
        names = re.findall(r"mCurrentFocus=Window\{\S+ \S+ ([^\s}]+)", found)
        return names[0] if names else ""

    def has_focus(self) -> bool:
        return self.focus().startswith(f"{APP}/")

    def why_not(self, minutes: float) -> str | None:
        """A lit screen that doesn't show Inkline means that somebody has the phone,
        unless it is the lock screen or the home screen and nobody has touched it."""
        if window := shared_window(datetime.now(), minutes):
            return window
        front = self.focus()
        if not self.awake() or front.startswith(f"{APP}/"):
            return None
        if self.locked() and front == LOCK_SCREEN:
            needed = LOCK_SCREEN_UNTOUCHED_S
        elif not self.locked() and front.startswith(f"{self._home()}/"):
            needed = HOME_SCREEN_UNTOUCHED_S
        else:
            return "phone in use: the screen is on and shows something else"
        touch, idle = self.last_touch()
        if idle < needed and not was_ours(touch) and not self._nothing_since_ours(touch, idle):
            return f"phone in use: touched {idle:.0f} s ago, {needed} needed"
        return None

    def _remember_now(self) -> None:
        """Right after an event of ours. A wake-up key counts as a touch only if it
        did wake the phone, so the last touch can be an older one."""
        touch, idle = self.last_touch()
        remember(str(round(int(touch) + idle * 1000)) if touch else "")

    def _nothing_since_ours(self, touch: str, idle: float) -> bool:
        """The last touch or key that went to any window was ours.

        Android counts it as a touch as well when Inkline stops keeping the screen on,
        which it does each time the connection ends. No event belongs to that one.
        """
        if not touch or not OWN_TOUCH.exists():
            return False
        since_ours = int(touch) + idle * 1000 - int(OWN_TOUCH.read_text("utf-8"))
        # Its ten last events. It names only their kind and their age.
        found = self._adb("shell", "dumpsys input | grep -A 10 RecentQueue: || true")
        ages = [int(age) for age in re.findall(r"(?:Motion|Key)Event\b.*?age=(\d+)ms", found)]
        return bool(ages) and 0 <= since_ours <= min(ages) + OWN_TOUCH_MS

    def _home(self) -> str:
        """The home screen's package."""
        found = self._adb(
            "shell",
            "cmd package resolve-activity --brief "
            "-a android.intent.action.MAIN -c android.intent.category.HOME",
        )
        return found.strip().splitlines()[-1].split("/")[0]

    def _banner(self) -> bool:
        """The notification panel is on screen: open, or as a message banner on top."""
        found = self._adb("shell", "dumpsys window windows")
        panel = re.search(
            rf"Window #\d+ Window\{{\S+ \S+ {LOCK_SCREEN}\}}.*?(?=Window #|\Z)", found, re.S
        )
        return panel is not None and "isVisible=true" in panel[0]

    def install(self, *apks: Path) -> None:
        for apk in apks:
            self.adb("install", "-r", "-t", apk, timeout=180)

    def installed(self) -> bool:
        return f"package:{APP}\n" in self.adb("shell", f"pm list packages {APP}").replace("\r", "")

    def wake(self) -> None:
        self.adb("shell", "input keyevent KEYCODE_WAKEUP")
        self._remember_now()

    def launch(self) -> int:
        """Looks again first: somebody can have picked the phone up in the meantime. Returns
        how many ms Inkline took to its first picture, as Android measures it."""
        if reason := self.why_not(0):
            raise PhoneBusy(reason)
        self.wake()
        said = self.adb("shell", f"am start -W -n {APP}/.ForTests --ez over_lock_screen true")
        until = time.monotonic() + FOCUS_TIMEOUT_S
        while not self.has_focus():
            if time.monotonic() > until:
                raise PhoneError("Inkline did not get the focus")
            time.sleep(0.2)
        took = re.search(r"TotalTime: (\d+)", said)
        return int(took[1]) if took else 0

    def input(self, *words: object) -> None:
        """`adb shell input ...`. The phone checks the focus itself, right before it.

        Keep away from the edges: Samsung's floating pen button and the edge panel
        lie on top of Inkline there. `SafeInjector` in Kotlin checks for them.
        """
        command = " ".join(map(str, words))
        answer = self.adb(
            "shell",
            f"if dumpsys window | grep mCurrentFocus | grep -q ' {APP}/'; "
            f"then input {command}; else echo no-focus; fi",
        )
        if "no-focus" in answer:
            raise PhoneError("Inkline does not have the focus: no input was sent")
        self._remember_now()

    def screenshot(self, path: Path) -> None:
        """Looks before and after, so that nothing but Inkline can be in the picture."""

        def only_inkline() -> bool:
            return self.has_focus() and not self._banner()

        before = only_inkline()
        picture = self.adb("exec-out", "screencap -p", binary=True) if before else b""
        if not before or not only_inkline():
            raise PhoneError("Inkline is not alone on the screen: no picture was taken")
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_bytes(picture)

    def reverse(self, phone_port: int, pc_port: int) -> None:
        self.adb("reverse", "--no-rebind", f"tcp:{phone_port}", f"tcp:{pc_port}")
        self._tunnels.append(f"tcp:{phone_port}")

    def release(self) -> None:
        """Leaves the phone as it was found, also when the time is up or a step fails.

        A locked phone goes back to sleep, an unlocked one to where it was. A lock
        screen in the shared minutes belongs to the other job.
        """
        errors = []

        def attempt(step, *args):
            try:
                return step(*args)
            except (PhoneError, subprocess.TimeoutExpired) as error:
                errors.append(str(error))
                return None

        while self._tunnels:
            attempt(self._adb, "reverse", "--remove", self._tunnels.pop())
        in_a_test = attempt(self._injected)
        # The phone's log can still hold the last test of an earlier run.
        if in_a_test and int(in_a_test) > int(
            OWN_TOUCH.read_text("utf-8") if OWN_TOUCH.exists() else 0
        ):
            remember(in_a_test)
        front, locked = attempt(self.focus) or "", attempt(self.locked)
        attempt(self._adb, "shell", f"am force-stop {APP}")
        idle_lock_screen = front == LOCK_SCREEN and not shared_window(datetime.now(), 0)
        if locked and (front.startswith(f"{APP}/") or idle_lock_screen):
            attempt(self._adb, "shell", "input keyevent KEYCODE_SLEEP")
        if errors:
            raise PhoneError("the phone may not be as it was found: " + "; ".join(errors))


def remember(touch: str) -> None:
    """A touch or key that was ours: the phone counts it as somebody's."""
    if touch:
        OWN_TOUCH.parent.mkdir(exist_ok=True)
        OWN_TOUCH.write_text(touch, "utf-8")


def was_ours(touch: str) -> bool:
    if not touch or not OWN_TOUCH.exists():
        return False
    return 0 <= int(OWN_TOUCH.read_text("utf-8")) - int(touch) <= OWN_TOUCH_MS


def taken(minutes: float) -> str | None:
    """Whether another job has the phone, as far as can be told without asking it."""
    if RESERVED.exists() and time.time() - RESERVED.stat().st_mtime < RESERVED_S:
        return f"phone reserved: {RESERVED.read_text('utf-8').strip()}"
    return shared_window(datetime.now(), minutes)


def why_not(minutes: float = USUAL_MINUTES) -> str | None:
    """Why the phone can't be used for that long from now, or None if it can."""
    if reason := taken(minutes):
        return reason
    try:
        return Phone(find()).why_not(minutes)
    except PhoneBusy as busy:
        return str(busy)
    except (PhoneError, subprocess.TimeoutExpired):
        return "phone not connected: it stopped answering"


@contextmanager
def phone(minutes: float = USUAL_MINUTES):
    """The phone, if it is free for that long. Raises PhoneBusy if not."""
    if reason := taken(minutes):
        raise PhoneBusy(reason)
    device = Phone(find())
    if reason := device.why_not(minutes):
        raise PhoneBusy(reason)
    try:
        yield device
    finally:
        device.release()


def wait(minutes: float) -> str | None:
    """Until the phone is free. Gives the last reason if it never was."""
    until = time.monotonic() + WAIT_MINUTES * 60
    said = None
    while reason := why_not(minutes):
        if reason != said:
            print(f"{datetime.now():%H:%M} waiting: {reason}", flush=True)
            said = reason
        if time.monotonic() + WAIT_STEP_S > until:
            return reason
        time.sleep(WAIT_STEP_S)
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The phone for tests.")
    parser.add_argument("action", choices=["status", "wait", "launch", "screenshot", "release"])
    parser.add_argument("file", nargs="?", type=Path, help="where the screenshot goes")
    parser.add_argument(
        "--minutes", type=float, default=USUAL_MINUTES, help="how long you need the phone"
    )
    options = parser.parse_args(argv)
    try:
        if options.action in ("status", "wait"):
            check = wait if options.action == "wait" else why_not
            reason = check(options.minutes)
            print(reason or "the phone is free")
            return NOT_AVAILABLE if reason else 0
        if options.action == "release":
            Phone(find()).release()
            return 0
        if reason := taken(options.minutes):
            raise PhoneBusy(reason)
        device = Phone(find())
        if reason := device.why_not(options.minutes):
            raise PhoneBusy(reason)
        if options.action == "launch":
            device.launch()
        elif options.file is None:
            parser.error("screenshot needs a file")
        else:
            device.screenshot(options.file)
        return 0
    except PhoneBusy as busy:
        print(busy, file=sys.stderr)
        return NOT_AVAILABLE
    except (PhoneError, subprocess.TimeoutExpired) as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
