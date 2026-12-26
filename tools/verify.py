"""Runs every check of a session.

    python tools/verify.py                  everything
    python tools/verify.py --track phone    Android and the shared fixtures
    python tools/verify.py --track pc       Python and the shared fixtures, no adb, no Gradle
    python tools/verify.py --check-memory   only: is there enough memory for a build?

Each check ends PASS, FAIL or SKIPPED with a reason. One FAIL gives exit code 1.
SKIPPED is not a pass: a session that needs the phone waits for it with
`python tools/device.py wait` and runs this again. Full output: logs/verify/.

New tests are found by themselves: anything in pc/tests, android/app/src/test and
android/app/src/androidTest. A test of a golden file must carry its name as its
only parameter, `folder/name`, as golden.name and Golden.names give it. That is
how this script knows that no golden file was left out.
"""

import argparse
import ctypes
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple
from xml.etree import ElementTree

import device

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "fixtures"
ANDROID = ROOT / "android"
LOGS = ROOT / "logs" / "verify"
UNIT_RESULTS = ANDROID / "app/build/test-results/testDebugUnitTest"
PHONE_RESULTS = ANDROID / "app/build/outputs/androidTest-results/connected/debug"
APK = ANDROID / "app/build/outputs/apk/debug/app-debug.apk"
PERMISSIONS = {
    "android.permission.INTERNET",
    "android.permission.CHANGE_WIFI_MULTICAST_STATE",
    "android.permission.WAKE_LOCK",  # Android wants it for a Wi-Fi lock.
    "com.h4ndr3x.inkline.DYNAMIC_RECEIVER_NOT_EXPORTED_PERMISSION",  # Androidx, for itself.
}

PYTHON = (3, 12)

# A build with less can freeze the PC, which other sessions share.
MEMORY_GB = 6
MEMORY_WAIT_S = 5 * 60
MEMORY_STEP_S = 10
# Together under the 30 minutes that one command may take.
BUILD_TIMEOUT_S = 15 * 60
PYTHON_TIMEOUT_S = 10 * 60
PHONE_MINUTES = 6
ERROR_LINES = 40

PASS, FAIL, SKIPPED = "PASS", "FAIL", "SKIPPED"
# A test on the phone that needs the PC app at the other end, and what runs it.
ELSEWHERE = {"everyTool": "python tools/e2e.py tools"}


class Result(NamedTuple):
    state: str
    check: str
    detail: str


class Case(NamedTuple):
    name: str
    group: str
    state: str


def run(name: str, command: list[object], cwd: Path, timeout: float, **env: str) -> tuple[int, str]:
    """The exit code and the output, which also goes to logs/verify/<name>.log."""
    LOGS.mkdir(parents=True, exist_ok=True)
    log = LOGS / f"{name}.log"
    with log.open("w", encoding="utf-8") as out:
        process = subprocess.Popen(
            [str(word) for word in command],
            cwd=cwd,
            env=os.environ | env,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
        )
        try:
            code = process.wait(timeout)
        except subprocess.TimeoutExpired:
            # Its own process number and what it started, never a name: other
            # sessions run Python and Java too.
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True)
            process.wait()
            code = -1
            out.write(f"\nstopped after {timeout:.0f} s\n")
    return code, log.read_text(encoding="utf-8", errors="replace")


def tail(output: str) -> str:
    lines = [line for line in output.splitlines() if line.strip()]
    return "\n".join(["", *lines[-ERROR_LINES:]]).replace("\n", "\n    ")


def read_cases(files: Iterable[Path]) -> list[Case]:
    """Tests from JUnit files, which pytest, Gradle and the phone all write."""
    cases = []
    for file in files:
        for case in ElementTree.parse(file).iter("testcase"):
            kinds = {child.tag for child in case}
            state = (
                FAIL if kinds & {"failure", "error"} else SKIPPED if "skipped" in kinds else PASS
            )
            cases.append(Case(case.get("name", ""), case.get("classname", ""), state))
    return cases


def judge(check: str, cases: list[Case], code: int, output: str) -> Result:
    count = {state: sum(case.state == state for case in cases) for state in (PASS, FAIL, SKIPPED)}
    detail = f"{count[PASS]} tests passed"
    skipped = [case.name for case in cases if case.state == SKIPPED]
    for name in sorted(ELSEWHERE.keys() & set(skipped)):
        skipped.remove(name)
        detail += f". Not this one, which `{ELSEWHERE[name]}` runs: {name}"
    if count[FAIL]:
        names = ", ".join(case.name for case in cases if case.state == FAIL)
        return Result(
            FAIL, check, f"{count[FAIL]} of {len(cases)} tests failed: {names}{tail(output)}"
        )
    if code != 0:
        return Result(FAIL, check, f"exit code {code}{tail(output)}")
    if not count[PASS]:
        return Result(FAIL, check, "no test ran")
    if skipped:
        return Result(SKIPPED, check, f"{', '.join(skipped)}. The other {detail}")
    return Result(PASS, check, detail)


def judge_golden(check: str, cases: list[Case], wanted: set[str]) -> Result:
    """Every golden file has a test that carries its name, and all of those passed."""
    states: dict[str, set[str]] = {}
    for case in cases:
        if match := re.search(r"\[([^\[\]]+)\]$", case.name):
            states.setdefault(match[1], set()).add(case.state)
    left_out = sorted(name for name in wanted if states.get(name) != {PASS})
    if left_out or not wanted:
        return Result(FAIL, check, f"not passed: {', '.join(left_out) or 'no golden files'}")
    return Result(PASS, check, f"{len(wanted)} files")


def golden_names(pattern: str = "*/*.json") -> set[str]:
    return {f"{path.parent.name}/{path.stem}" for path in FIXTURES.glob(pattern)}


def available_gb() -> float:
    class Status(ctypes.Structure):
        _fields_ = (
            ("length", ctypes.c_ulong),
            ("load", ctypes.c_ulong),
            ("total", ctypes.c_ulonglong),
            ("available", ctypes.c_ulonglong),
            ("rest", ctypes.c_ulonglong * 5),
        )

    status = Status(length=ctypes.sizeof(Status))
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
    return status.available / 2**30


def memory() -> Result:
    until = time.monotonic() + MEMORY_WAIT_S
    if (free := available_gb()) < MEMORY_GB:
        print(f"waiting for memory: {free:.1f} GB of {MEMORY_GB} GB available", flush=True)
    while (free := available_gb()) < MEMORY_GB:
        if time.monotonic() > until:
            return Result(
                FAIL, "memory", f"not enough memory: {free:.1f} GB of {MEMORY_GB} GB available"
            )
        time.sleep(MEMORY_STEP_S)
    return Result(PASS, "memory", f"{free:.1f} GB available")


# --- the checks, in groups that can run at the same time


def shared_checks() -> Iterable[Result]:
    code, output = run(
        "fixtures", [sys.executable, ROOT / "tools/make_fixtures.py", "--check"], ROOT, 120
    )
    yield Result(
        FAIL if code else PASS,
        "golden files are as generated",
        tail(output) if code else output.strip(),
    )
    yield message_types()


def message_types() -> Result:
    check = "every message type has a golden file"
    table = re.findall(
        r"^\| 0x([0-9A-F]{2}) \| ([A-Z_]+) \|", (ROOT / "PROTOCOL.md").read_text("utf-8"), re.M
    )
    there = {
        path.read_bytes()[:1].hex().upper()
        for path in FIXTURES.glob("messages/*.bin")
        if not path.name.startswith("bad_")
    }
    missing = [name for number, name in table if number not in there]
    if missing or not table:
        return Result(FAIL, check, f"none for: {', '.join(missing) or 'an empty table'}")
    return Result(PASS, check, f"{len(table)} types")


def python_checks() -> Iterable[Result]:
    code, output = run(
        "ruff",
        [sys.executable, "-m", "ruff", "check", "--config", "pc/pyproject.toml", "pc", "tools"],
        ROOT,
        120,
    )
    yield Result(FAIL if code else PASS, "ruff", tail(output) if code else "pc/ and tools/")

    with tempfile.TemporaryDirectory(prefix="inkline-verify-") as folder:
        report = Path(folder, "pytest.xml")
        code, output = run(
            "pytest",
            [sys.executable, "-m", "pytest", f"--junitxml={report}", f"--basetemp={folder}/tmp"],
            ROOT / "pc",
            PYTHON_TIMEOUT_S,
            INKLINE_DATA_DIR=str(Path(folder, "data")),
        )
        cases = read_cases([report] if report.exists() else [])
    yield judge("pytest", cases, code, output)
    yield judge_golden("Python reads and writes the golden files", cases, golden_names())
    yield judge_golden(
        "ink replay matches its picture",
        [case for case in cases if case.name.startswith("test_picture[")],
        golden_names("ink/*.png"),
    )


def gradle(name: str, tasks: list[str], timeout: float, **env: str) -> tuple[int, str]:
    properties = (ANDROID / "gradle.properties").read_text("utf-8")
    java = re.search(r"^org\.gradle\.java\.home=(.+)$", properties, re.M)[1].strip()
    sdk = os.environ.get("ANDROID_HOME") or str(Path(os.environ["LOCALAPPDATA"], "Android/Sdk"))
    # Never a lasting daemon, and never --stop: other projects build here too.
    command = [ANDROID / "gradlew.bat", "--no-daemon", "--console=plain", *tasks]
    return run(name, command, ANDROID, timeout, JAVA_HOME=java, ANDROID_HOME=sdk, **env)


def android_checks() -> Iterable[Result]:
    enough = memory()
    if enough.state == FAIL:
        yield enough._replace(check="Gradle")
        return
    # Without its results from last time Gradle runs the tests again.
    shutil.rmtree(UNIT_RESULTS, ignore_errors=True)
    code, output = gradle(
        "gradle",
        [":app:testDebugUnitTest", ":app:assembleDebug", ":app:assembleDebugAndroidTest"],
        BUILD_TIMEOUT_S,
    )
    cases = read_cases(UNIT_RESULTS.glob("*.xml"))
    yield judge("Gradle unit tests", cases, code, output)
    yield judge_golden("Kotlin reads and writes the golden files", cases, golden_names())
    built = code == 0 and APK.exists()
    yield Result(
        PASS if built else FAIL,
        "debug APK",
        f"{APK.stat().st_size / 2**20:.1f} MB" if built else "the build failed",
    )
    if built:
        yield permissions()
        yield phone_tests()
    else:
        yield Result(SKIPPED, "tests on the phone", "the build failed")


def permissions() -> Result:
    """What the finished APK asks for, with what its libraries add."""
    check = "the APK's permissions"
    sdk = os.environ.get("ANDROID_HOME") or str(Path(os.environ["LOCALAPPDATA"], "Android/Sdk"))
    aapt = max(Path(sdk, "build-tools").glob("*/aapt2.exe"), default=None)
    if aapt is None:
        return Result(FAIL, check, "aapt2 isn't in the SDK's build-tools")
    code, output = run("permissions", [aapt, "dump", "permissions", APK], ROOT, 60)
    asked = set(re.findall(r"uses-permission: name='([^']+)'", output))
    if code or asked != PERMISSIONS:
        return Result(FAIL, check, f"{sorted(asked ^ PERMISSIONS)} shouldn't differ")
    return Result(PASS, check, f"{len(asked)}, for the network, Wi-Fi and the app itself")


def phone_tests() -> Result:
    check = "tests on the phone"
    try:
        with device.phone(PHONE_MINUTES) as phone:
            shutil.rmtree(PHONE_RESULTS, ignore_errors=True)
            code, output = gradle(
                "phone",
                [":app:connectedDebugAndroidTest"],
                PHONE_MINUTES * 60,
                ANDROID_SERIAL=phone.address,
            )
            result = judge(check, read_cases(PHONE_RESULTS.rglob("*.xml")), code, output)
            if result.state == PASS and not phone.installed():
                return Result(FAIL, check, "they removed the app, and with it the pairing")
            return result
    except device.PhoneBusy as busy:
        return Result(SKIPPED, check, str(busy))
    except (device.PhoneError, subprocess.TimeoutExpired) as error:
        return Result(FAIL, check, str(error))


SCOPES: dict[str, tuple[Callable[[], Iterable[Result]], ...]] = {
    "all": (shared_checks, python_checks, android_checks),
    "phone": (shared_checks, android_checks),
    "pc": (shared_checks, python_checks),
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the checks of a session.")
    parser.add_argument("--track", choices=["phone", "pc"], help="only this half")
    parser.add_argument("--check-memory", action="store_true", help="only check the memory")
    options = parser.parse_args(argv)
    if sys.version_info[:2] != PYTHON:
        print(
            f"FAIL    Python: {sys.version.split()[0]} at {sys.executable}. Use the project's .venv"
        )
        return 1

    results: list[Result] = []
    lock = threading.Lock()

    def report(result: Result) -> None:
        with lock:
            results.append(result)
            print(f"{result.state:<8}{result.check}: {result.detail}", flush=True)

    def work(group: Callable[[], Iterable[Result]]) -> None:
        try:
            for result in group():
                report(result)
        except Exception as error:  # A check that breaks must not look like one that passed.
            report(Result(FAIL, group.__name__, f"{type(error).__name__}: {error}"))

    if options.check_memory:
        report(memory())
    else:
        groups = SCOPES[options.track or "all"]
        with ThreadPoolExecutor(len(groups)) as pool:
            list(pool.map(work, groups))

    count = {state: sum(r.state == state for r in results) for state in (PASS, FAIL, SKIPPED)}
    print(", ".join(f"{number} {state}" for state, number in count.items()))
    return 1 if count[FAIL] or not count[PASS] else 0


if __name__ == "__main__":
    sys.exit(main())
