"""The phone's toolbar with a real PC at the other end (gate G5, phone half).

    python android/toolbar.py            about 5 minutes on the phone

It starts `python -m inkline --headless` from this folder on port 47801 of this PC
only, leads the phone there with `adb reverse`, and taps every control of the
toolbar as a finger would. For each tap it looks at the message the PC got. Then it
changes the same things on the PC and looks at the buttons. Pictures go to
evidence/phone/toolbar-*.png, and what was sent to toolbar-messages.jsonl beside
them. Look at every picture before committing it.

The PC needs the test copy's settings and pairing in `.devdata/`, which
is never committed. Taps with several fingers and the eraser end can't be sent by
adb: `FingerTapsTest` and `ToolbarTest` in the app's own tests do those.

Build first: `gradlew :app:assembleDebug`.
Exit codes: 0 done, 1 failed, 3 the phone is in use or not there.
"""

import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / part) for part in ("tools", "android")]
import device  # noqa: E402
import evidence as pictures  # noqa: E402
from evidence import PATIENCE_S, expect, until  # noqa: E402

EVIDENCE = ROOT / "evidence" / "phone"
TEST_DATA = ROOT / ".devdata"
LOG = ROOT / "logs" / "toolbar-messages.jsonl"
PHONE_PORT, PC_PORT = 47800, 47801
MINUTES = 8
GHOST_FLAG = 1
GHOST_S = 3.0
"""`seconds` under `[ghost]` in pc/config.toml."""
LOOK = 0.02
"""How much of its brightness a line may be off."""
QUIET = {"Samples", "Ping", "Pong", "Ack", "Hover", "HoverExit", "Stats"}

TEXT = pictures.TEXT
LIST = {
    each.get("name"): [item.text for item in each]
    for each in pictures.TEXTS
    if each.tag == "string-array"
}


class Pc:
    """The headless PC, its events and the messages in its log."""

    def __init__(self) -> None:
        LOG.parent.mkdir(exist_ok=True)
        LOG.unlink(missing_ok=True)
        command = ["-m", "inkline", "--headless", "--loopback", "--no-mdns"]
        command += ["--port", str(PC_PORT), "--log-messages", str(LOG)]
        self._process = subprocess.Popen(
            [sys.executable, *command],
            cwd=ROOT / "pc",
            env={**os.environ, "INKLINE_DATA_DIR": str(TEST_DATA)},
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        self.events: list[dict] = []
        threading.Thread(target=self._listen, daemon=True).start()
        self.hears("listening")

    def _listen(self) -> None:
        for line in self._process.stdout:
            self.events.append(json.loads(line))

    def hears(self, event: str, since: int = 0) -> dict:
        def look() -> dict | None:
            return next((each for each in self.events[since:] if each["event"] == event), None)

        return until(look, f"{event} from the PC")

    def tell(self, command: str) -> None:
        self._process.stdin.write(command + "\n")
        self._process.stdin.flush()

    def ask(self, command: str) -> dict:
        since = len(self.events)
        self.tell(command)
        return self.hears(command, since)

    def strokes(self) -> list:
        """What the PC shows, without ghost ink: headless mode may not let it fade (S5b)."""
        ghosts = {
            each["stroke_id"]
            for each in self.messages()
            if each["message"] == "StrokeBegin" and each["flags"] & GHOST_FLAG
        }
        shown = (stroke for stroke, _, _ in self.ask("drawing")["strokes"])
        return [stroke for stroke in shown if stroke not in ghosts]

    def messages(self) -> list[dict]:
        return [json.loads(line) for line in LOG.read_text("utf-8").splitlines()]

    def count(self) -> int:
        return len(self.messages())

    def got(self, message: str, since: int, sender: str = "phone", **wanted: object) -> dict:
        def look() -> dict | None:
            for each in self.messages()[since:]:
                if (each["message"], each["from"]) == (message, sender) and all(
                    each[name] == value for name, value in wanted.items()
                ):
                    return each
            return None

        return until(look, f"{message} {wanted or ''} from the {sender}")

    def stop(self) -> None:
        if self._process.poll() is None:
            self.tell("quit")
            try:
                self._process.wait(PATIENCE_S)
            except subprocess.TimeoutExpired:
                self._process.kill()


class Hand:
    def __init__(self, phone: device.Phone) -> None:
        self.phone = phone
        self.places: dict[str, pictures.Control] = {}
        self.target = (0, 0, 0, 0)

    def read(self) -> dict[str, pictures.Control]:
        found = pictures.controls(self.phone)
        self.places |= found
        return found

    def sees(self, text: str, patience_s: float = PATIENCE_S) -> pictures.Control:
        return until(lambda: self.read().get(text), f"“{text}” on the phone", patience_s)

    def tap(self, text: str) -> None:
        """Where it was seen last: the toolbar stays in its place."""
        control = self.places.get(text) or self.sees(text)
        self.phone.input("tap", control.x, control.y)

    def look(self, name: str):
        path = EVIDENCE / f"toolbar-{name}.png"
        self.phone.screenshot(path)
        print(f"  picture {path.name}")
        return pictures.pixels(path)

    def line(self, y: float) -> None:
        """A straight line with the pen, across the target."""
        left, top, right, bottom = self.target
        at = round(top + y * (bottom - top))
        ends = [round(left + x * (right - left)) for x in (0.3, 0.8)]
        self.phone.input("stylus", "swipe", ends[0], at, ends[1], at, 250)

    def brightness(self, picture, y: float) -> float:
        """How much of a bone-coloured line at [y] can be seen, from 0 to 1."""
        left, top, right, bottom = self.target
        at = round(top + y * (bottom - top))
        ground, bone = pictures.GROUND[1], pictures.BONE[1]
        green = picture[at - 3 : at + 4, (left + right) // 2, 1].max()
        return (float(green) - ground) / (bone - ground)


def the_pens(pc: Pc, hand: Hand) -> None:
    print("colours and sizes")
    colours = []
    for name in LIST["colours"]:
        since = pc.count()
        hand.tap(name)
        colours.append(tuple(pc.got("ToolState", since)["colour"]))
    expect(len(set(colours)) == 6, f"six colours, not {colours}")
    for size, name in enumerate(LIST["sizes"]):
        since = pc.count()
        hand.tap(name)
        pc.got("ToolState", since, size=size, colour=list(colours[-1]))
    shown = hand.read()
    chosen = [name for name in LIST["colours"] + LIST["sizes"] if shown[name].on]
    expect(chosen == [LIST["colours"][-1], LIST["sizes"][-1]], f"{chosen} are shown as chosen")
    since = pc.count()
    hand.line(0.3)
    begin = pc.got("StrokeBegin", since)
    expect(tuple(begin["colour"]) == colours[-1], "the stroke has the chosen colour")
    print(f"  the PC heard {colours} and three sizes, and the stroke has the last of each")
    hand.tap(LIST["colours"][0])


def the_history(pc: Pc, hand: Hand) -> None:
    print("undo, redo and clear")
    hand.line(0.6)
    both = until(lambda: (now := pc.strokes()) and len(now) == 2 and now, "two strokes")
    since = pc.count()
    hand.tap(TEXT["undo"])
    pc.got("Undo", since, action_id=both[1])
    until(lambda: pc.strokes() == both[:1], "the second stroke to go")
    hand.tap(TEXT["redo"])
    pc.got("Redo", since, action_id=both[1])
    hand.tap(TEXT["clear"])
    clear = pc.got("Clear", since, stroke_ids=both)
    until(lambda: not pc.strokes(), "an empty drawing")
    hand.tap(TEXT["undo"])
    pc.got("Undo", since, action_id=clear["action_id"])
    until(lambda: pc.strokes() == both, "both strokes")
    pc.tell("clear")
    until(lambda: not hand.read()[TEXT["clear"]].possible, "the phone to follow the PC's clear")
    print("  each did the same on the PC, and the phone followed a clear made there")


def what_the_pc_decides(pc: Pc, hand: Hand) -> None:
    switches = {
        "ghost": ("Ghost", "on"),
        "overlay": ("ShowOverlay", "shown"),
        "board": ("SetMode", "mode"),
        "hud": ("Hud", "on"),
    }

    def state(name: str) -> bool:
        return hand.sees(TEXT[name]).on

    print("what the PC decides")
    for name, (message, field) in switches.items():
        before = state(name)
        for wanted in (not before, before):
            since = pc.count()
            hand.tap(TEXT[name])
            sent = pc.got(message, since)
            expect(bool(sent[field]) == wanted, f"{name} asks for {wanted}: {sent}")
            pc.got("State", since, sender="pc")
            until(lambda name=name, wanted=wanted: state(name) == wanted, f"{name}: {wanted}")
            if wanted != before:
                hand.look(name)
        # The same again, changed on the PC.
        for wanted in (not before, before):
            pc.tell(f"{name} {'on' if wanted else 'off'}")
            until(lambda name=name, wanted=wanted: state(name) == wanted, f"{name}: {wanted}")
        print(f"  {name}: {message} arrived for both, and the button followed the PC both ways")


def ghost_ink(pc: Pc, hand: Hand) -> None:
    print("ghost ink")
    hand.tap(TEXT["ghost"])
    until(lambda: hand.read()[TEXT["ghost"]].on, "ghost ink")
    since = pc.count()
    hand.line(0.4)
    begin = pc.got("StrokeBegin", since)
    expect(begin["flags"] == GHOST_FLAG, f"a ghost stroke: {begin}")
    fresh = hand.brightness(hand.look("ghost-fading"), 0.4)
    time.sleep(GHOST_S + 0.5)
    gone = hand.brightness(hand.look("ghost-gone"), 0.4)
    expect(LOOK < fresh < 1 - LOOK and gone < LOOK, f"{fresh:.2f} of the line, then {gone:.2f}")
    if hand.read()[TEXT["undo"]].possible:  # Something from an earlier run.
        since = pc.count()
        hand.tap(TEXT["undo"])
        undone = pc.got("Undo", since)["action_id"]
        expect(undone != begin["stroke_id"], "a faded stroke can't be undone")
        hand.tap(TEXT["redo"])
        pc.got("Redo", since, action_id=undone)
    print(f"  {fresh:.0%} of the line was left in the first picture and {gone:.0%} in the second")
    pc.tell("ghost off")


def the_figures(pc: Pc, hand: Hand) -> None:
    print("latency")

    def beside_the_status() -> list[str]:
        since = pc.count()
        hand.line(0.5)
        pc.got("Stats", since, sender="pc")
        time.sleep(1.5)
        hand.line(0.7)
        time.sleep(1.5)
        return [" ".join(text.split()) for text in hand.read() if re.search(r"\d ms$|p50", text)]

    shown = beside_the_status()
    expect(len(shown) == 1 and re.fullmatch(r"\d+\.\d ms", shown[0]), f"one figure, not {shown}")
    print(f"  without the figures: {shown[0]}")
    hand.tap(TEXT["hud"])
    shown = beside_the_status()
    expect(len(shown) == 1 and shown[0].count("p50") == 2, f"asked and painted, not {shown}")
    hand.look("latency")
    pc.tell("hud off")
    print(f"  {shown}")


def the_picture(pc: Pc, hand: Hand) -> None:
    print("save a picture")
    for answer, text, step in (("on", "picture_saved", 1), ("off", "picture_failed", 2)):
        pc.tell(f"png {answer}")
        for look in (False, True):
            since = pc.count()
            hand.tap(TEXT["save_picture"])
            pc.got("SavePng", since)
            pc.got("SavePng", since, sender="pc", step=step)
            if look:
                hand.look(text.replace("_", "-"))
            else:
                hand.sees(TEXT[text], 3)
            until(lambda text=text: TEXT[text] not in hand.read(), "the notice to go")
    print("  the phone said that it was saved, and that it was not")


def without_the_pc(pc: Pc, hand: Hand) -> None:
    print("without the PC")
    pc.stop()
    until(lambda: any(text.startswith("Looking for ") for text in hand.read()), "the search")
    shown = hand.read()
    for name in ("overlay", "board", "hud", "save_picture"):
        expect(not shown[TEXT[name]].possible, f"{name} can't be changed now")
    expect(shown[LIST["colours"][1]].possible, "colours can")
    hand.look("no-pc")
    hand.tap(TEXT["ghost"])  # Lines fade on the phone without the PC too.
    until(lambda: hand.read()[TEXT["ghost"]].on, "ghost ink without the PC")
    hand.look("no-pc-ghost")
    again = Pc()
    try:
        again.got("Ghost", 0, on=True)
        until(lambda: hand.read()[TEXT["overlay"]].possible, "the PC again")
        expect(hand.read()[TEXT["ghost"]].on, "ghost ink stays on, and the PC knows of it")
        again.tell("ghost off")
        until(lambda: not hand.read()[TEXT["ghost"]].on, "the PC to switch it off")
    finally:
        again.stop()
    hand.tap(TEXT["clear"])  # The phone keeps its drawing, and the next test wants none.
    hand.tap(TEXT["close_toolbar"])
    time.sleep(0.5)
    expect(TEXT["undo"] not in hand.read(), "the toolbar is closed")
    print("  only what the phone does by itself can be used, and the PC hears of ghost ink later")


def run(phone: device.Phone) -> None:
    phone.install(pictures.APK)
    pc, hand = Pc(), Hand(phone)
    try:
        phone.reverse(PHONE_PORT, PC_PORT)
        phone.launch()
        pc.hears("connected")
        status = until(
            lambda: next((t for t in hand.read() if t.endswith("by USB cable")), None), "the status"
        )
        print(f"connected: “{status}”")
        hand.target = pictures.target(hand.look("closed-connected"))
        pictures.clear(phone)
        until(lambda: not pc.strokes(), "an empty drawing")
        hand.tap(TEXT["open_toolbar"])
        hand.sees(TEXT["undo"])
        hand.look("open-connected")
        steps = (the_pens, the_history, what_the_pc_decides, ghost_ink, the_figures, the_picture)
        for step in (*steps, without_the_pc):
            step(pc, hand)
    finally:
        pc.stop()


def main(argv: list[str]) -> int:
    if argv:  # A question must not start work on the phone.
        print(__doc__)
        return 2
    try:
        with device.phone(MINUTES) as phone:
            run(phone)
    except device.PhoneBusy as busy:
        print(busy, file=sys.stderr)
        return device.NOT_AVAILABLE
    except (AssertionError, device.PhoneError, subprocess.SubprocessError, ValueError) as error:
        print(f"FAILED: {error}", file=sys.stderr)
        return 1
    finally:
        if LOG.exists():
            lines = LOG.read_text("utf-8").splitlines()
            kept = [line for line in lines if json.loads(line)["message"] not in QUIET]
            (EVIDENCE / LOG.name).write_text("\n".join(kept) + "\n", "utf-8", newline="\n")
    print("every control of the toolbar works with the PC")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
