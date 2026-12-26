"""`tools/verify.py` and `tools/device.py`: a check that can't fail is worth nothing."""

import os
import time
from datetime import datetime
from subprocess import CompletedProcess

import pytest

import device
import verify

LISTING = """List of devices attached
adb-XX-aa (2)._adb-tls-connect._tcp device product:e3q model:SM_S928B device:e3q transport_id:1
10.0.0.5:4001          device product:e3q model:SM_S928B device:e3q transport_id:2
10.0.0.6:4002          device product:x model:SM_F976B device:x transport_id:3
10.0.0.7:4003          offline product:e3q model:SM_S928B device:e3q transport_id:4
"""


LOCK_SCREEN = device.LOCK_SCREEN
OTHER_APP = "com.other/com.other.Main"
HOME = "com.home/com.home.Main"
INKLINE = f"{device.APP}/{device.APP}.MainActivity"


class FakePhone:
    """Stands in for adb. `sent` holds every command that would reach the phone."""

    def __init__(
        self, monkeypatch, awake=False, focus=LOCK_SCREEN, minute=30, idle_s=900, locked=True
    ):
        self.awake, self.focus, self.idle_ms, self.sent = awake, focus, idle_s * 1000, []
        self.locked, self.banner, self.broken = locked, False, ""
        self.injected = ""
        self.now_ms = 1_005_000
        self.event_age_ms = 0
        """Of the last touch or key that any window got. 0: Android tells none."""
        now = datetime(2026, 1, 1, 12, minute)
        monkeypatch.setattr(device, "adb", self.adb)
        monkeypatch.setattr(
            device, "datetime", type("Clock", (), {"now": staticmethod(lambda: now)})
        )

    def adb(self, *args, **_):
        command = " ".join(map(str, args))
        self.sent.append(command)
        answer = ""
        if command == "devices -l":
            answer = LISTING
        elif self.broken and self.broken in command:
            return CompletedProcess(args, 1, "", "broken")
        elif "ro.serialno" in command:
            answer = "SAME\n"
        elif "then input" in command:
            answer = "" if self.focus.startswith(device.APP) else "no-focus\n"
        elif "mLastWakeTime" in command:
            answer = f"  mLastWakeTime=5000 ({self.now_ms - 5000} ms ago)\n"
            touched = self.now_ms - self.idle_ms
            answer += f" mLastUserActivityTime(excludingAttention)={touched}\n"
        elif "showing=" in command:
            answer = f"      showing={str(self.locked).lower()}\n"
        elif "resolve-activity" in command:
            answer = f"priority=0\n{HOME}\n"
        elif command.endswith("dumpsys window windows"):
            answer = f"  Window #3 Window{{1a u0 {LOCK_SCREEN}}}:\n"
            answer += f"    isVisible={str(self.banner).lower()}\n"
            answer += "  Window #4 Window{2b u0 Other}:\n    isVisible=true\n"
        elif "screencap" in command:
            answer = b"png"
        elif "RecentQueue" in command:
            answer = "  RecentQueue: length=2\n"
            if self.event_age_ms:
                answer += f"    MotionEvent, age={self.event_age_ms}ms\n"
            answer += "    FocusEvent(hasFocus=true), age=40ms\n"
        elif "logcat" in command:
            answer = f"{self.injected}\n"
        elif "mWakefulness" in command:
            answer = f"  mWakefulness={'Awake' if self.awake else 'Dozing'}\n"
        elif "mCurrentFocus" in command:
            answer = f"  mCurrentFocus=Window{{1a2b u0 {self.focus}}}\n"
        return CompletedProcess(args, 0, answer, "")


@pytest.fixture(autouse=True)
def _files_of_its_own(monkeypatch, tmp_path):
    monkeypatch.setattr(device, "RESERVED", tmp_path / "reserved.txt")
    monkeypatch.setattr(device, "OWN_TOUCH", tmp_path / "own-touch.txt")


def cases(*named: tuple[str, str]) -> list[verify.Case]:
    return [verify.Case(name, "", state) for name, state in named]


def test_the_phone_is_left_alone_in_the_shared_minutes():
    def start(minute, minutes):
        return device.shared_window(datetime(2026, 1, 1, 12, minute), minutes) is None

    assert [start(m, 5) for m in (0, 1, 5, 24, 25, 59)] == [True, False, False, False, True, True]
    assert start(59, 6)
    assert not start(59, 7)
    assert device.seconds_left(datetime(2026, 1, 1, 23, 50)) == 15 * 60
    assert device.seconds_left(datetime(2026, 1, 1, 12, 4, 30)) == 30


def test_one_phone_listed_twice_is_one_phone(monkeypatch):
    FakePhone(monkeypatch)
    assert device.find() == "10.0.0.5:4001"


@pytest.mark.parametrize(
    ("awake", "focus", "locked", "minute", "idle_s", "reason"),
    [
        (False, LOCK_SCREEN, True, 30, 0, None),
        (True, INKLINE, True, 30, 0, None),
        (True, LOCK_SCREEN, True, 30, 900, None),
        (True, LOCK_SCREEN, True, 30, 5, "touched 5 s ago"),
        (True, LOCK_SCREEN, False, 30, 900, "something else"),  # the open notification panel
        (True, HOME, False, 30, 900, None),
        (True, HOME, False, 30, 300, "touched 300 s ago"),
        (True, OTHER_APP, False, 30, 900, "something else"),
        (True, OTHER_APP, True, 30, 900, "something else"),  # a call over the lock screen
        (False, LOCK_SCREEN, True, 10, 900, "shared from"),
    ],
)
def test_when_the_phone_is_free(monkeypatch, awake, focus, locked, minute, idle_s, reason):
    FakePhone(monkeypatch, awake, focus, minute, idle_s, locked)
    assert (reason or "None") in str(device.why_not())
    if reason:
        monkeypatch.setattr(verify, "run", lambda *_, **__: pytest.fail("Gradle was started"))
        assert verify.phone_tests().state == verify.SKIPPED


def test_no_input_and_no_picture_without_the_focus(monkeypatch, tmp_path):
    fake = FakePhone(monkeypatch, awake=True, focus=OTHER_APP)
    phone = device.Phone("10.0.0.5:4001")
    with pytest.raises(device.PhoneBusy):
        phone.launch()
    assert not any("am start" in command for command in fake.sent)
    with pytest.raises(device.PhoneError, match="no input was sent"):
        phone.input("tap", 1, 2)
    with pytest.raises(device.PhoneError, match="no picture was taken"):
        phone.screenshot(tmp_path / "x.png")
    fake.focus, fake.banner = INKLINE, True
    with pytest.raises(device.PhoneError, match="no picture was taken"):
        phone.screenshot(tmp_path / "x.png")
    assert not any("screencap" in command for command in fake.sent)
    fake.banner = False
    phone.screenshot(tmp_path / "x.png")
    assert (tmp_path / "x.png").read_bytes() == b"png"


@pytest.mark.parametrize(
    ("focus", "locked", "minute", "sleeps"),
    [
        (INKLINE, True, 30, True),
        (INKLINE, True, 6, True),
        (INKLINE, False, 30, False),
        (LOCK_SCREEN, True, 30, True),
        (LOCK_SCREEN, True, 10, False),
        (OTHER_APP, True, 30, False),
    ],
)
def test_the_phone_is_left_as_it_was_found(monkeypatch, focus, locked, minute, sleeps):
    fake = FakePhone(monkeypatch, awake=True, focus=focus, minute=minute, locked=locked)
    phone = device.Phone("10.0.0.5:4001")
    phone._tunnels.append("tcp:47800")
    fake.broken = "--remove"
    with pytest.raises(device.PhoneError, match="reverse failed"):
        phone.release()
    assert any("force-stop" in command for command in fake.sent)
    assert any("SLEEP" in command for command in fake.sent) == sleeps


def test_a_reserved_phone_is_left_alone(monkeypatch):
    fake = FakePhone(monkeypatch)
    device.RESERVED.write_text("other tests on it", "utf-8")
    assert device.why_not() == "phone reserved: other tests on it"
    with pytest.raises(device.PhoneBusy), device.phone():
        pass
    assert device.main(["launch"]) == device.NOT_AVAILABLE
    assert not fake.sent
    long_ago = time.time() - device.RESERVED_S - 1
    os.utime(device.RESERVED, (long_ago, long_ago))
    assert device.why_not() is None


def test_only_our_own_touch_is_nobody(monkeypatch):
    fake = FakePhone(monkeypatch, awake=True, focus=HOME, idle_s=5, locked=False)
    assert "touched 5 s ago" in device.why_not()
    fake.focus, fake.idle_ms = INKLINE, 100
    device.Phone("10.0.0.5:4001").input("tap", 1, 2)
    fake.focus = HOME
    assert device.why_not() is None, "our own touch, also for the next run"
    fake.now_ms += 10_000
    fake.idle_ms = fake.event_age_ms = 3000
    assert "touched 3 s ago" in device.why_not()
    # Android counts the end of Inkline's screen lock as a touch, but nothing was touched.
    fake.event_age_ms = 10_100
    assert device.why_not() is None
    fake.event_age_ms = 0
    assert "touched 3 s ago" in device.why_not(), "Android doesn't say what it was"
    # A test on the phone wrote down its last event. Android heard of it a little earlier.
    fake.injected = fake.now_ms - 3000 + 90
    device.Phone("10.0.0.5:4001").release()
    assert device.why_not() is None
    # The next run finds that same line in the log, but its own touch is the younger one.
    fake.now_ms, fake.idle_ms = fake.now_ms + 5000, 100
    device.Phone("10.0.0.5:4001").wake()
    device.Phone("10.0.0.5:4001").release()
    assert device.why_not() is None
    fake.now_ms += 5000
    fake.idle_ms = fake.event_age_ms = 2000
    assert "touched 2 s ago" in device.why_not()


def test_other_phones_stay_connected(monkeypatch):
    sent = []

    def adb(*args, **_):
        sent.append(args)
        found = "a\t_adb-tls-connect._tcp\t10.0.0.6:4002\nb\t_adb-tls-connect._tcp\t10.0.0.9:4004\n"
        listing = LISTING.replace("SM_S928B", "SM_X")
        return CompletedProcess(args, 0, found if args[0] == "mdns" else listing, "")

    monkeypatch.setattr(device, "adb", adb)
    device.reconnect()
    assert ("connect", "10.0.0.9:4004") in sent
    assert ("disconnect", "10.0.0.9:4004") in sent
    assert not any("10.0.0.6:4002" in args for args in sent)


def test_scopes(monkeypatch, capsys):
    started = []

    def run(name, *_, **__):
        started.append(name)
        return 0, ""

    monkeypatch.setattr(verify, "run", run)
    monkeypatch.setattr(verify, "available_gb", lambda: 99)
    monkeypatch.setattr(verify, "UNIT_RESULTS", verify.LOGS / "nothing")
    monkeypatch.setattr(verify, "APK", verify.LOGS / "nothing.apk")
    monkeypatch.setattr(device, "adb", lambda *_, **__: pytest.fail("adb was started"))
    expected = {"pc": {"fixtures", "ruff", "pytest"}, "phone": {"fixtures", "gradle"}}
    for track, names in expected.items():
        started.clear()
        # Nothing ran, so nothing may pass: every test check has to fail.
        assert verify.main(["--track", track]) == 1
        assert set(started) == names
        assert "no test ran" in capsys.readouterr().out
    assert set(verify.SCOPES["all"]) == {*verify.SCOPES["pc"], *verify.SCOPES["phone"]}


def test_what_counts_as_failed(monkeypatch, tmp_path, capsys):
    good, bad, skipped = (("a[x/1]", "PASS"), ("b[x/1]", "FAIL"), ("c[x/2]", "SKIPPED"))
    assert verify.judge("t", cases(good), 0, "").state == "PASS"
    assert verify.judge("t", cases(good, bad), 0, "").state == "FAIL"
    assert verify.judge("t", cases(good), 1, "").state == "FAIL"
    assert verify.judge("t", cases(skipped), 0, "").state == "FAIL"
    assert verify.judge("t", cases(good, skipped), 0, "")[::2] == (
        "SKIPPED", "c[x/2]. The other 1 tests passed"
    )  # fmt: skip
    needs_the_pc = verify.judge("t", cases(good, ("everyTool", "SKIPPED")), 0, "")
    assert needs_the_pc.state == "PASS"
    assert "which `python tools/e2e.py tools` runs: everyTool" in needs_the_pc.detail
    assert verify.judge_golden("g", cases(good), {"x/1"}).state == "PASS"
    assert "x/2" in verify.judge_golden("g", cases(good, skipped), {"x/1", "x/2"}).detail
    assert verify.judge_golden("g", cases(good, bad), {"x/1"}).state == "FAIL"
    assert verify.judge_golden("g", [], set()).state == "FAIL"

    (tmp_path / "PROTOCOL.md").write_text("| 0x01 | STROKE_BEGIN |\n| 0x7F | NEW |\n", "utf-8")
    monkeypatch.setattr(verify, "ROOT", tmp_path)
    assert verify.message_types() == (
        "FAIL",
        "every message type has a golden file",
        "none for: NEW",
    )

    monkeypatch.setattr(verify, "MEMORY_WAIT_S", -1)
    monkeypatch.setattr(verify, "available_gb", lambda: 5.9)
    assert [result.state for result in verify.android_checks()] == ["FAIL"]
    assert verify.main(["--check-memory"]) == 1

    monkeypatch.setattr(verify, "PYTHON", (3, 0))
    assert verify.main(["--track", "pc"]) == 1
    assert "Use the project's .venv" in capsys.readouterr().out
    monkeypatch.undo()

    def broken():
        raise OSError("gone")

    monkeypatch.setitem(verify.SCOPES, "pc", (broken,))
    assert verify.main(["--track", "pc"]) == 1
    assert "OSError: gone" in capsys.readouterr().out
