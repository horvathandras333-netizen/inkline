"""Pictures of Inkline on the phone, and proof that a recording fits them (gate G2).

    python android/evidence.py            everything, about 5 minutes on the phone
    python android/evidence.py compare    only the last step, without the phone

It draws with `adb shell input stylus`, then runs the instrumented tests, which
leave their pictures and one recording in the app's folder. That recording is
painted by the PC and laid over the phone's own picture. Look at every picture
in evidence/phone/ before committing it.

Build first: `gradlew :app:assembleDebug :app:assembleDebugAndroidTest`.
Exit codes: 0 done, 1 failed, 3 the phone is in use or not there.
"""

import re
import subprocess
import sys
import time
from collections.abc import Callable
from html import unescape
from pathlib import Path
from typing import NamedTuple
from xml.etree import ElementTree

import numpy as np
from PySide6.QtGui import QImage

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import device  # noqa: E402

EVIDENCE = ROOT / "evidence" / "phone"
APKS = ROOT / "android" / "app" / "build" / "outputs" / "apk"
APK = APKS / "debug" / "app-debug.apk"
TEST_APK = APKS / "androidTest" / "debug" / "app-debug-androidTest.apk"
RUNNER = f"{device.APP}.test/androidx.test.runner.AndroidJUnitRunner"
TEXTS = ElementTree.parse(ROOT / "android/app/src/main/res/values/strings.xml").getroot()
TEXT = {each.get("name"): each.text for each in TEXTS if each.tag == "string"}
MINUTES = 8
SETTLE_S = 0.5
PATIENCE_S = 15.0
TESTS_TIMEOUT_S = 300

GROUND = (0x0E, 0x0F, 0x13)
IRON = (0x2A, 0x2D, 0x36)
BONE = (0xF2, 0xF0, 0xEA)
INK_LEVEL = 127
"""Halfway between the ground and bone."""
TOLERANCE_PX = 2
TOLERANCE_COVER = 0.03
"""How much more or less ink one of the two pictures may hold."""


def pixels(path: Path) -> np.ndarray:
    image = QImage(str(path)).convertToFormat(QImage.Format.Format_RGB888)
    if image.isNull():
        raise ValueError(f"{path} is not a picture")
    rows = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), -1)
    return rows[:, : image.width() * 3].reshape(image.height(), image.width(), 3).copy()


def save(picture: np.ndarray, path: Path) -> None:
    height, width, _ = picture.shape
    data = np.ascontiguousarray(picture)
    QImage(data.data, width, height, width * 3, QImage.Format.Format_RGB888).save(str(path))


def longest_run(mask: np.ndarray) -> np.ndarray:
    """In each row, the most pixels that follow one another."""
    run = np.zeros(len(mask), int)
    longest = run.copy()
    for column in mask.T:
        run = (run + 1) * column
        np.maximum(longest, run, out=longest)
    return longest


def target(picture: np.ndarray) -> tuple[int, int, int, int]:
    """Left, top, right and bottom inside the outline, found by its colour.

    The toolbar and the notices beside it have borders of the same colour, but short ones.
    """
    iron = (np.abs(picture.astype(int) - IRON) <= 2).all(axis=2)
    height, width = iron.shape
    rows = np.flatnonzero(longest_run(iron) > width / 3)
    columns = np.flatnonzero(longest_run(iron.T) > height / 2)

    def inside(found: np.ndarray) -> tuple[int, int]:
        gap = int(np.argmax(np.diff(found)))
        return int(found[gap]) + 1, int(found[gap + 1])

    (top, bottom), (left, right) = inside(rows), inside(columns)
    return left, top, right, bottom


def ink(picture: np.ndarray) -> np.ndarray:
    return picture[:, :, 1] > INK_LEVEL


def covered(picture: np.ndarray) -> float:
    """The ink in whole pixels, each edge pixel by its share. Android smooths edges in
    four steps and Qt in many, so counting pixels above a level tells them apart."""
    share = (picture[:, :, 1].astype(float) - GROUND[1]) / (BONE[1] - GROUND[1])
    return float(share.clip(0, 1).sum())


def grown(mask: np.ndarray, by: int) -> np.ndarray:
    padded = np.pad(mask, by)
    result = np.zeros_like(mask)
    height, width = mask.shape
    for y in range(2 * by + 1):
        for x in range(2 * by + 1):
            result |= padded[y : y + height, x : x + width]
    return result


def unmatched(one: np.ndarray, other: np.ndarray) -> int:
    """Ink in one picture without any ink of the other close by."""
    return int(
        (one & ~grown(other, TOLERANCE_PX)).sum() + (other & ~grown(one, TOLERANCE_PX)).sum()
    )


def expect(right: object, what: str) -> None:
    if not right:
        raise AssertionError(what)


def until(question: Callable[[], object], what: str, patience_s: float = PATIENCE_S):
    end = time.monotonic() + patience_s
    while not (answer := question()):
        expect(time.monotonic() < end, f"waited {patience_s:.0f} s in vain for {what}")
        time.sleep(0.05)
    return answer


class Control(NamedTuple):
    x: int
    y: int
    on: bool
    possible: bool


def controls(phone: device.Phone) -> dict[str, Control]:
    """What Inkline shows, by its text, and where. Nothing else is ever read."""
    found = {}
    if not phone.has_focus():
        return found
    screen = phone.adb("exec-out", "uiautomator dump /dev/tty")
    for node in re.findall(r"<node [^>]*>", screen):
        if f'package="{device.APP}"' not in node:
            continue
        left, top, right, bottom = map(int, re.findall(r"\d+", node.split('bounds="')[1])[:4])
        on, possible = (f'{name}="true"' in node for name in ("checked", "enabled"))
        for name in ("text", "content-desc"):
            if text := unescape(re.search(rf' {name}="([^"]*)"', node)[1]):
                found[text] = Control((left + right) // 2, (top + bottom) // 2, on, possible)
    return found


def clear(phone: device.Phone) -> None:
    """Inkline keeps its drawing, so an earlier run can have left some. The toolbar is closed
    before and after."""

    def tap(name: str) -> None:
        control = until(lambda: controls(phone).get(TEXT[name]), f"“{TEXT[name]}” on the phone")
        if control.possible:
            phone.input("tap", control.x, control.y)
            time.sleep(SETTLE_S)

    for name in ("open_toolbar", "clear", "close_toolbar"):
        tap(name)


def draw_by_shell(phone: device.Phone) -> None:
    """A pen stroke through Android's own `input`, seen while the pen is still down."""
    phone.launch()
    time.sleep(1)
    clear(phone)
    idle = EVIDENCE / "shell-0-empty.png"
    phone.screenshot(idle)
    left, top, right, bottom = target(pixels(idle))
    width, height = right - left, bottom - top
    print(f"target on the screen: {width} x {height} px at {left}, {top}")

    def place(x: float, y: float) -> tuple[int, int]:
        return round(left + x * width), round(top + y * height)

    steps = [(0.25 + 0.05 * i, 0.5 + 0.2 * (-1) ** (i // 2)) for i in range(11)]
    phone.input("stylus", "motionevent", "DOWN", *place(*steps[0]))
    for step in steps[1:]:
        phone.input("stylus", "motionevent", "MOVE", *place(*step))
    phone.screenshot(EVIDENCE / "shell-1-pen-down.png")
    phone.input("stylus", "motionevent", "UP", *place(*steps[-1]))
    time.sleep(SETTLE_S)
    phone.screenshot(EVIDENCE / "shell-2-pen-up.png")
    phone.input("touchscreen", "swipe", *place(0.3, 0.9), *place(0.7, 0.1), 300)
    time.sleep(SETTLE_S)
    phone.screenshot(EVIDENCE / "shell-3-after-finger.png")
    phone.input("stylus", "swipe", *place(0.3, 0.85), *place(0.7, 0.85), 300)
    time.sleep(SETTLE_S)
    phone.screenshot(EVIDENCE / "shell-4-second-stroke.png")

    empty, down, up, finger, second = (
        ink(pixels(path)[top:bottom, left + width // 5 : right])
        for path in sorted(EVIDENCE.glob("shell-*.png"))
    )
    print(
        f"ink: {empty.sum()} px empty, {down.sum()} pen down, {up.sum()} pen up, "
        f"{finger.sum()} after a finger, {second.sum()} after a second stroke"
    )
    if empty.any() or not down.any() or second.sum() <= up.sum():
        raise AssertionError("the pen did not draw what it should")
    if (up != finger).any():
        raise AssertionError("the finger changed the drawing")
    # The last piece of a line appears only once its end is known, so not the other way round.
    lost = int((down & ~grown(up, TOLERANCE_PX)).sum())
    if lost:
        raise AssertionError(f"{lost} px of the line moved when the pen was lifted")


def run_tests(phone: device.Phone) -> None:
    answer = phone.adb("shell", f"am instrument -w {RUNNER}", timeout=TESTS_TIMEOUT_S)
    found = re.search(r"OK \((\d+) tests?\)", answer)
    if not found:
        raise AssertionError(f"tests failed on the phone:\n{answer[-8000:]}")
    print(f"{found[1]} tests passed on the phone")


def save_log(phone: device.Phone, since: str) -> None:
    """Only what Inkline itself wrote. Other apps' lines can be private."""
    listing = phone.adb("shell", f"cmd package list packages -U {device.APP}")
    uid = re.search(rf"package:{re.escape(device.APP)} uid:(\d+)", listing)[1]
    log = phone.adb("shell", f"logcat -d --uid={uid} -T '{since}'")
    (ROOT / "logs").mkdir(exist_ok=True)
    (ROOT / "logs" / "phone-logcat.txt").write_text(log, "utf-8")


def fetch(phone: device.Phone) -> None:
    folder = "files/evidence"
    names = phone.adb("shell", f"run-as {device.APP} ls {folder}").split()
    for name in names:
        data = phone.adb("exec-out", f"run-as {device.APP} cat {folder}/{name}", binary=True)
        (EVIDENCE / name).write_bytes(data)
        print(f"fetched {name}, {len(data):,} bytes")


def compare() -> None:
    """The PC's picture of the recording against the phone's own screen."""
    phone_picture = pixels(EVIDENCE / "recording.png")
    left, top, right, bottom = target(phone_picture)
    ours = phone_picture[top:bottom, left:right]
    painted = EVIDENCE / "recording-pc.png"
    height = bottom - top
    command = ["-m", "inkline.replay", EVIDENCE / "recording.ink", "--png", painted]
    command += ["--height", str(height), "--background", "#{:02X}{:02X}{:02X}".format(*GROUND)]
    done = subprocess.run(
        [sys.executable, *map(str, command)], cwd=ROOT / "pc", capture_output=True, text=True
    )
    print((done.stdout + done.stderr).strip())
    done.check_returncode()
    theirs = pixels(painted)
    width = min(ours.shape[1], theirs.shape[1])
    if abs(ours.shape[1] - theirs.shape[1]) > 1:
        raise AssertionError(f"{ours.shape[1]} px wide on the phone, {theirs.shape[1]} on the PC")
    # The closed panel's button lies over the canvas in the top left corner.
    pictures = [picture[:, :width] for picture in (ours, theirs)]
    for picture in pictures:
        picture[: height // 8, : width // 5] = GROUND
    masks = [ink(picture) for picture in pictures]
    far = unmatched(*masks)
    phone_ink, pc_ink = map(covered, pictures)
    apart = f"{far} px further than {TOLERANCE_PX} px apart"
    print(f"ink: {phone_ink:.0f} px on the phone, {pc_ink:.0f} on the PC, {apart}")
    both = np.zeros((height, width, 3), np.uint8)
    both[:] = GROUND
    both[masks[0]] = (255, 91, 53)
    both[masks[1]] = (135, 150, 255)
    both[masks[0] & masks[1]] = BONE
    save(both, EVIDENCE / "recording-compared.png")
    if not phone_ink or far or abs(phone_ink - pc_ink) > phone_ink * TOLERANCE_COVER:
        raise AssertionError("the PC's picture of the recording is not the phone's")


def main(argv: list[str]) -> int:
    if argv not in ([], ["compare"]):  # A question must not start work on the phone.
        print(__doc__)
        return 2
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    try:
        if argv != ["compare"]:
            with device.phone(MINUTES) as phone:
                began = phone.adb("shell", "date '+%m-%d %H:%M:%S.000'").strip()
                phone.install(APK, TEST_APK)
                problems = []
                # One slot on the phone is short, so a failed step doesn't stop the next.
                for step in (draw_by_shell, run_tests, fetch):
                    try:
                        step(phone)
                    except (AssertionError, device.PhoneError) as error:
                        problems.append(f"{step.__name__}: {error}")
                save_log(phone, began)
            if problems:
                raise AssertionError("\n".join(problems))
        compare()
        return 0
    except device.PhoneBusy as busy:
        print(busy, file=sys.stderr)
        return device.NOT_AVAILABLE
    except (AssertionError, device.PhoneError, subprocess.SubprocessError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
