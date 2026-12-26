"""The server and the session with a phone made of Python, over loopback only."""

import contextlib
import json
import queue
import random
import secrets
import socket
import threading
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from phone import PATIENCE_S, Phone
from websockets.exceptions import InvalidStatus, WebSocketException

import golden
from inkline import config, headless, identity, kept_actions, message_log, protocol, server
from inkline.discovery import Discovery
from inkline.headless import Headless
from inkline.identity import CERTIFICATE, KEY, Identity
from inkline.protocol import (
    PROTOCOL_VERSION,
    STROKE_GHOST,
    Ack,
    Colour,
    Ghost,
    Hello,
    Hover,
    Hud,
    Mode,
    PairConfirm,
    PairNonce,
    PairResult,
    PairReveal,
    PairStart,
    Reason,
    Refused,
    SavePng,
    SaveStep,
    SetMode,
    ShowOverlay,
    State,
    Stats,
    Target,
    ToolState,
    Undo,
    Welcome,
)


class Desk(Headless):
    """The PC's side without a window, in a thread, with what it was told kept for the test."""

    def __init__(self, settings, folder) -> None:
        self.views = queue.Queue()
        self.paired = queue.Queue()
        self.lan = queue.Queue()
        self.stopped = threading.Event()
        super().__init__(settings, folder)
        self.thread = threading.Thread(target=self.run, args=(iter(self._wait_for_end, None),))
        self._over = threading.Event()

    def _wait_for_end(self) -> None:
        self._over.wait()

    def begin(self) -> "Desk":
        self.thread.start()
        self.server._ready.result(PATIENCE_S)
        return self

    def end(self) -> None:
        self._over.set()
        self.thread.join(PATIENCE_S)
        assert not self.thread.is_alive()

    def pairing_changed(self, view) -> None:
        self.views.put(view)

    def phone_paired(self, name) -> None:
        self.paired.put(name)

    def listening_on(self, addresses) -> None:
        self.lan.put(addresses)

    def server_stopped(self) -> None:
        self.stopped.set()

    def ask(self, question):
        """Runs in the thread that owns the drawing, after all that has arrived."""
        answer = queue.Queue()
        self._calls.put(lambda: answer.put(question()))
        return answer.get(timeout=PATIENCE_S)

    def wait_until(self, question) -> None:
        deadline = time.monotonic() + PATIENCE_S
        while not (answer := self.ask(question)):
            assert time.monotonic() < deadline, answer
            time.sleep(0.005)

    def code(self) -> str:
        """The code the window shows next."""
        while not (view := self.views.get(timeout=PATIENCE_S)).code:
            pass
        return view.code


@pytest.fixture
def quick(settings):
    """The same settings with short waits, on a free port and without the LAN."""
    return replace(
        settings,
        connection=replace(
            settings.connection, port=0, lan=False, silence_s=2.0,
            ping_every_s=0.05,
        ),
        pairing=replace(settings.pairing, reveal_s=1.0),
        hud=replace(settings.hud, every_s=0.1),
    )  # fmt: skip


@pytest.fixture
def start(quick, tmp_path, monkeypatch):
    monkeypatch.setattr(headless, "say", lambda *_, **__: None)
    running = []

    def make(settings=quick, folder=tmp_path) -> Desk:
        desk = Desk(settings, folder).begin()
        running.append(desk)
        return desk

    yield make
    for desk in running:
        if desk.thread.is_alive():
            desk.end()


@pytest.fixture
def desk(start):
    return start()


def paired_phone(desk: Desk, name: str = "Test phone") -> Phone:
    phone = Phone(desk.server.port, name)
    desk.phones.add(phone.phone_id, name, phone.token)
    return phone


def same_drawing(desk: Desk, phone: Phone) -> None:
    """Everything has arrived, and both sides show the same samples."""

    def drawing(document):
        return [
            (s.begin.stroke_id, s.samples, s.end and s.end.sample_count) for s in document.visible()
        ]

    desk.wait_until(lambda: desk.session.last_seq == phone.seq)
    assert desk.ask(lambda: drawing(desk.session.document)) == drawing(phone.document)
    assert all(s.complete for s in phone.document.visible())


# --- pairing (PROTOCOL.md 11)


def test_a_phone_pairs_with_the_code_and_allow(desk, tmp_path):
    desk.server.open_pairing()
    assert desk.views.get(timeout=PATIENCE_S).seconds_left > 170
    phone = Phone(desk.server.port, "S24 & friends")
    code = phone.ask_to_pair()
    assert desk.code() == code
    desk.server.decide(True)  # Too early: the phone hasn't said that the codes match.
    phone.confirm()
    view = desk.views.get(timeout=PATIENCE_S)
    assert (view.matched, view.phone) == (True, "S24 & friends")
    desk.server.decide(True)
    phone.take_token()
    assert desk.paired.get(timeout=PATIENCE_S) == "S24 & friends"

    assert phone.hello() == Welcome(PROTOCOL_VERSION, False, 0, desk.session._name)
    assert phone.cert_fp == desk.server._identity.fingerprint
    for file in tmp_path.iterdir():
        assert phone.token not in file.read_text(encoding="utf-8"), "only its hash may be kept"

    other = Phone(desk.server.port)
    other.open()
    other.say(PairStart(PROTOCOL_VERSION, other.phone_id, "0" * 64, "Late"))
    assert other.next() == Refused(Reason.PAIRING_CLOSED), "one phone is enough for one window"


def test_a_phone_that_cant_be_saved_is_said_on_both_sides(desk, monkeypatch):
    def full(*_):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(desk.server._phones, "add", full)
    desk.server.open_pairing()
    phone = Phone(desk.server.port)
    phone.ask_to_pair()
    phone.confirm()
    while not desk.views.get(timeout=PATIENCE_S).matched:
        pass
    desk.server.decide(True)
    assert phone.next() == Refused(Reason.PAIRING_FAILED)
    view = desk.views.get(timeout=PATIENCE_S)
    assert (view.problem, view.phone) == ("No space left on device", "")
    assert view.seconds_left == 0, "the window offers to open pairing again"
    desk.server.open_pairing()
    assert desk.views.get(timeout=PATIENCE_S).problem == ""


def start_of(phone: Phone, commit: str = "0" * 64) -> PairStart:
    return PairStart(PROTOCOL_VERSION, phone.phone_id, commit, phone.name)


def test_pairing_goes_wrong(desk):
    port = desk.server.port
    phone = Phone(port)
    phone.open()
    phone.say(start_of(phone))
    assert phone.next() == Refused(Reason.PAIRING_CLOSED)
    assert phone.next() is None

    desk.server.open_pairing()
    phone.open()
    phone.say(start_of(phone))
    assert isinstance(phone.next(), PairNonce)
    second = Phone(port)
    second.open()
    second.say(start_of(second))
    assert second.next() == Refused(Reason.PAIRING_BUSY)
    phone.say(PairReveal("0" * 32))  # Not what it had committed itself to.
    assert phone.next() == Refused(Reason.PAIRING_FAILED)

    phone.ask_to_pair()
    phone.say(PairReveal("0" * 32))  # Said again in place of PAIR_CONFIRM.
    assert phone.next() == Refused(Reason.PAIRING_FAILED)

    phone.ask_to_pair()
    phone.confirm()
    phone.confirm()
    assert phone.next() == Refused(Reason.PAIRING_FAILED)

    phone.ask_to_pair()
    phone.confirm()
    desk.wait_until(lambda: desk.server._pairing.attempt.step.name == "MATCHED")
    desk.server.decide(False)
    assert phone.next() == Refused(Reason.PAIRING_DENIED)

    phone.ask_to_pair()
    desk.server.close_pairing()  # The window was closed.
    assert phone.next() == Refused(Reason.PAIRING_DENIED)
    assert desk.phones.all() == []


def test_the_sixth_code_is_never_shown(desk):
    desk.server.open_pairing()
    phone = Phone(desk.server.port)
    shown = set()
    for _ in range(5):
        phone.ask_to_pair()
        shown.add(desk.code())
        phone.socket.close()  # Three wrong codes typed.
        desk.wait_until(lambda: desk.server._pairing.attempt is None)
    phone.open()
    phone.say(start_of(phone))
    assert phone.next() == Refused(Reason.TOO_MANY_CODES)
    assert len(shown) >= 4, "every try has a new code"
    desk.server.open_pairing()
    phone.ask_to_pair()


def test_pairing_runs_out_of_time(start, quick):
    settings = replace(quick, pairing=replace(quick.pairing, open_s=1.0, reveal_s=0.2))
    desk = start(settings)
    desk.server.open_pairing()
    phone = Phone(desk.server.port)
    phone.open()
    phone.say(start_of(phone))
    assert isinstance(phone.next(), PairNonce)
    assert phone.next() == Refused(Reason.PAIRING_FAILED), "PAIR_REVEAL never came"
    phone.ask_to_pair()
    assert phone.next() == Refused(Reason.PAIRING_CLOSED), "nobody typed the code"


def test_a_device_in_the_middle_shows_another_code(desk):
    """It ends TLS itself, so the phone sees its certificate and works out another code."""
    desk.server.open_pairing()
    phone = Phone(desk.server.port)
    real_open = phone.open

    def through_the_middle():
        real_open()
        phone.cert_fp = secrets.token_hex(32)

    phone.open = through_the_middle
    assert phone.ask_to_pair() != desk.code()


def test_the_example_of_the_protocol():
    from inkline.pairing import code_of, commitment

    example = golden.load(golden.FIXTURES / "pairing.json")
    parts = [example[name] for name in ("phone_id", "cert_fp", "nonce_a", "nonce_b")]
    assert commitment(example["phone_id"], example["nonce_a"]) == example["commit"]
    assert code_of(*parts) == example["code"]


# --- who gets in


def test_strangers_are_refused(desk, quick, tmp_path):
    phone = paired_phone(desk)
    phone.hello()
    right, phone.token = phone.token, secrets.token_hex(32)
    for change in ("wrong token", "unknown phone"):
        if change == "unknown phone":
            phone.token, phone.phone_id = right, secrets.token_hex(16)
        phone.open()
        phone.say(Hello(PROTOCOL_VERSION, phone.phone_id, phone.token, 1, "x"))
        assert phone.next() == Refused(Reason.NOT_PAIRED), change
        assert phone.next() is None
    phone.open()
    phone.say(Hello(PROTOCOL_VERSION + 1, phone.phone_id, phone.token, 1, "x"))
    assert phone.next() == Refused(Reason.VERSION)
    for first in (Undo(1, 1, 1), PairConfirm(), Hover(0, 0.5, 0.5, 0)):
        phone.open()
        phone.say(first)
        assert phone.next() is None, "nothing is taken from a phone that hasn't said HELLO"
    phone.open()
    phone.socket.send("text")
    assert phone.next() is None
    with pytest.raises((InvalidStatus, WebSocketException)):
        phone.open(origin="https://example.com")  # A web page in a browser on this PC.


def test_a_forgotten_phone_is_out_at_once(desk):
    phone = paired_phone(desk)
    phone.hello()
    desk.server.forget(phone.phone_id)
    while (message := phone.next()) is not None:
        last = message
    assert last == Refused(Reason.NOT_PAIRED)
    phone.open()
    phone.say(Hello(PROTOCOL_VERSION, phone.phone_id, phone.token, 1, "x"))
    assert phone.next() == Refused(Reason.NOT_PAIRED)


def test_a_new_connection_replaces_the_old_one(desk):
    phone = paired_phone(desk)
    phone.hello()
    old, phone.socket = phone.socket, None
    welcome = phone.hello()
    new, phone.socket = phone.socket, old
    while (message := phone.next()) is not None:
        last = message
    assert last == Refused(Reason.REPLACED)
    assert welcome.known
    phone.socket = new
    phone.stroke()
    same_drawing(desk, phone)


def test_a_connection_that_says_nothing_is_closed(start, quick):
    settings = replace(quick, connection=replace(quick.connection, first_message_s=2.0))
    phone = Phone(start(settings).server.port)
    phone.open()
    assert phone.next() is None


def test_a_silent_phone_is_dropped(start, quick):
    settings = replace(quick, connection=replace(quick.connection, silence_s=0.3))
    desk = start(settings)
    phone = paired_phone(desk)
    phone.answers_ping = False
    phone.hello()
    desk.wait_until(lambda: desk.session.link is not None)
    desk.wait_until(lambda: desk.session.link is None)


def test_the_certificate_stays_and_a_broken_one_is_replaced(tmp_path):
    made = Identity(tmp_path)
    first = made.fingerprint
    assert not made.replaced, "nobody has to be told of the first one"
    assert (Identity(tmp_path).fingerprint, Identity(tmp_path).replaced) == (first, False)
    (tmp_path / KEY).write_text("no key", encoding="utf-8")
    again = Identity(tmp_path)
    second = again.fingerprint
    assert second != first, "phones have to pair again, and see that"
    assert again.replaced, "and the PC says so"
    (tmp_path / CERTIFICATE).unlink()
    assert Identity(tmp_path).fingerprint not in (first, second)


def test_a_certificate_that_is_held_for_a_moment_stays(tmp_path, monkeypatch):
    first, asked = Identity(tmp_path).fingerprint, []
    before = {file: file.read_bytes() for file in tmp_path.iterdir()}
    read = Path.read_bytes

    def held(file: Path) -> bytes:
        asked.append(file.name)
        if len(asked) < held.until:
            raise PermissionError(13, "in use", str(file))
        return read(file)

    monkeypatch.setattr(identity, "WAIT_S", 0.001)
    monkeypatch.setattr(Path, "read_bytes", held)
    held.until = 4
    again = Identity(tmp_path)
    assert (again.fingerprint, again.replaced) == (first, False)
    held.until = 1000
    with pytest.raises(PermissionError):
        Identity(tmp_path)
    monkeypatch.undo()
    assert {file: file.read_bytes() for file in tmp_path.iterdir()} == before


def test_no_delay_on_the_pcs_side(desk):
    phone = paired_phone(desk)
    phone.hello()
    _, connection = desk.server._link
    pc_socket = connection.transport.get_extra_info("socket")
    assert pc_socket.getsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY) != 0


# --- the queue (PROTOCOL.md 10.3)


def test_cut_between_strokes_and_in_the_middle_of_one(desk):
    phone = paired_phone(desk)
    assert not phone.hello().known
    phone.stroke()
    same_drawing(desk, phone)
    while phone.wait_for(Ack).seq < phone.seq:
        pass

    phone.cut()
    phone.stroke()  # Drawn out of range.
    growing = phone.begin()
    phone.samples(growing)
    assert phone.hello() == Welcome(PROTOCOL_VERSION, True, 5, desk.session._name)
    phone.samples(growing)
    desk.wait_until(lambda: desk.session.last_seq == phone.seq)

    phone.cut()  # In the middle of the stroke.
    phone.samples(growing)
    phone.hello()
    phone.samples(growing)
    phone.end(growing)
    for message in phone.sent[-4:]:  # A repeat changes nothing.
        phone.say(message)
    same_drawing(desk, phone)


def test_the_pc_was_restarted(start):
    desk = start()
    phone = paired_phone(desk)
    phone.hello()
    first = phone.stroke()
    phone.stroke()
    phone.erase(first)
    phone.undo()
    same_drawing(desk, phone)
    phone.cut()
    desk.end()

    again = start()
    phone.port = again.server.port
    phone.clear()
    phone.undo()
    assert not phone.hello().known
    same_drawing(again, phone)


def test_a_ghost_drawn_out_of_range_never_shows(start):
    """Also when the PC was restarted and gets the whole drawing again."""
    desk = start()
    phone = paired_phone(desk)
    phone.clock_offset_ns = 987_000_000_000
    phone.hello()
    kept = phone.stroke()
    same_drawing(desk, phone)
    phone.cut()
    phone.late_ns = 60_000_000_000
    phone.stroke(flags=STROKE_GHOST)
    phone.late_ns = 0
    fresh = phone.stroke(flags=STROKE_GHOST)

    for restart in (False, True):
        if restart:
            desk.end()
            desk = start()
            phone.port = desk.server.port
        ever = set()
        take_in = desk.screen.receive

        def receive(message, to_pc_time, desk=desk, take_in=take_in, ever=ever):
            take_in(message, to_pc_time)
            seen = [s for s in desk.session.document.visible() if s.samples]
            ever.update(s.begin.stroke_id for s in seen)

        desk.screen.receive = receive
        phone.hello()
        phone.say(Hud(True))
        phone.wait_for(Stats)  # Answers the PINGs that come before it.
        desk.wait_until(lambda desk=desk: desk.session.last_seq == phone.seq)
        ids = desk.ask(lambda desk=desk: [*desk.session.document.visible()])
        assert [s.begin.stroke_id for s in ids] == [kept, fresh]
        assert ever <= {kept, fresh}


def test_the_phone_begins_a_new_drawing(desk):
    phone = paired_phone(desk)
    phone.hello()
    phone.stroke()
    same_drawing(desk, phone)
    other = Phone(phone.port)
    other.phone_id, other.token = phone.phone_id, phone.token
    assert not other.hello().known
    assert desk.ask(lambda: desk.session.document.visible()) == []
    other.stroke()
    same_drawing(desk, other)


def test_the_pc_changes_the_drawing_while_the_phone_is_away(desk):
    phone = paired_phone(desk)
    phone.hello()
    phone.stroke()
    phone.stroke()
    same_drawing(desk, phone)
    phone.cut()

    desk.ask(desk.session.undo)
    assert len(desk.ask(desk.session.document.visible)) == 1
    phone.hello()
    phone.wait_for(State)
    same_drawing(desk, phone)
    assert len(phone.document.visible()) == 1

    phone.cut()
    desk.ask(desk.session.redo)
    desk.ask(desk.session.clear)
    phone.stroke()  # At the same time: the PC doesn't know it, so it stays.
    phone.hello()
    phone.wait_for(State)
    same_drawing(desk, phone)
    assert len(phone.document.visible()) == 1

    desk.ask(desk.session.undo)  # While connected: the last action is the phone's stroke.
    phone.wait_for(Undo)
    same_drawing(desk, phone)
    assert phone.document.visible() == []


@pytest.mark.parametrize("damaged", [False, True])
def test_what_was_cleared_on_the_pc_stays_so_after_it_begins_again(start, tmp_path, damaged):
    desk = start()
    phone = paired_phone(desk)
    phone.hello()
    phone.stroke()
    phone.stroke()
    same_drawing(desk, phone)
    phone.cut()
    desk.ask(desk.session.undo)
    desk.ask(desk.session.clear)
    desk.end()
    if damaged:
        (tmp_path / kept_actions.NAME).write_text('{"messages": ["zz"]}', "utf-8")

    again = start()
    phone.port = again.server.port
    late = phone.stroke()
    phone.hello()
    phone.wait_for(State)
    same_drawing(again, phone)
    left = [s.begin.stroke_id for s in phone.document.visible()]
    assert (left == [late]) is not damaged
    if not damaged:
        again.ask(again.session.undo)  # The stroke,
        again.ask(again.session.undo)  # and then the clear from before.
        phone.wait_for(Undo)
        phone.wait_for(Undo)
        same_drawing(again, phone)
        assert len(phone.document.visible()) == 1


def test_one_device_leaves_room_for_the_others(start, quick):
    limits = replace(quick.connection, strangers=2, strangers_in_all=3, first_message_s=PATIENCE_S)
    port = start(replace(quick, connection=limits)).server.port
    silent = [Phone(port) for _ in range(2)]
    for phone in silent:
        phone.open()
    third, other, last = Phone(port), Phone(port), Phone(port)
    third.open()
    assert third.next() is None, "two are enough from one address"
    other.open(local_addr=("127.0.0.2", 0))
    last.open(local_addr=("127.0.0.3", 0))
    assert last.next() is None, "and three in all"
    other.say(Hello(PROTOCOL_VERSION, other.phone_id, other.token, 1, "x"))
    assert other.next() == Refused(Reason.NOT_PAIRED), "the place of another address was free"
    silent[0].cut()
    third.open()
    third.say(Hello(PROTOCOL_VERSION, third.phone_id, third.token, 1, "x"))
    assert third.next() == Refused(Reason.NOT_PAIRED), "there is room again"


def test_cuts_at_random_moments(desk):
    pick = random.Random(11)
    phone = paired_phone(desk)
    phone.hello()
    for _ in range(12):
        phone.stroke(messages=pick.randint(1, 12))
        match pick.choice(["undo", "redo", "erase", "clear", "pc", "nothing", "nothing"]):
            case "undo":
                phone.undo()
            case "redo" if phone.document.can_redo():
                phone.redo()
            case "erase":
                phone.erase(pick.choice(list(phone.document.strokes)))
            case "clear":
                phone.clear()
            case "pc":
                desk.ask(desk.session.undo)
        if pick.random() < 0.6:
            phone.cut()
            phone.stroke()
            phone.hello()
            phone.wait_for(State)
    phone.cut()
    phone.hello()
    phone.wait_for(State)
    same_drawing(desk, phone)


# --- control messages reach their handlers, and the phone hears what came of it


def test_every_request_of_the_phone(desk):
    phone = paired_phone(desk)
    phone.hello()
    assert phone.wait_for(Target).aspect == pytest.approx(16 / 9)
    state = phone.wait_for(State)
    assert (state.mode, state.overlay_shown, state.ghost, state.hud) == (0, True, False, False)
    assert state.ghost_seconds == 3.0
    for request, name, value in (
        (Ghost(True), "ghost", True),
        (SetMode(Mode.BOARD), "mode", Mode.BOARD),
        (ShowOverlay(False), "overlay_shown", False),
        (Hud(True), "hud", True),
    ):
        phone.say(request)
        assert getattr(phone.wait_for(State), name) == value
        assert desk.ask(lambda name=name: getattr(desk.session, name)) == value
    phone.say(SavePng(SaveStep.PLEASE))
    assert phone.wait_for(SavePng).step == SaveStep.SAVED
    desk.ask(lambda: desk._do(["png", "off"]))
    phone.say(SavePng(SaveStep.PLEASE))
    assert phone.wait_for(SavePng).step == SaveStep.FAILED
    tool = ToolState(2, Colour(255, 91, 53, 255))
    phone.say(tool)
    phone.say(protocol.Unknown(0x5F, b"\x5fnew"))
    desk.wait_until(lambda: desk.session.tool == tool)
    desk.ask(lambda: desk._do(["aspect", "1.5"]))
    assert phone.wait_for(Target).aspect == 1.5
    desk.ask(lambda: desk._do(["ghost", "off"]))
    assert not phone.wait_for(State).ghost


def test_stats_and_the_clock(desk):
    def clock_is_known():
        while phone.wait_for(Stats).clock_error == 0:  # It answers a PING while it listens.
            pass

    def figures_of(count):
        for _ in range(50):  # The first ones may be from before the stroke.
            if (stats := phone.wait_for(Stats)).count >= count:
                break
        assert stats.count == count
        return stats

    phone = paired_phone(desk)
    phone.clock_offset_ns = 123_456_789_000
    phone.hello()
    assert not phone.wait_for(State).hud
    assert phone.wait_for(Stats).count == 0, "they come without the HUD as well"
    clock_is_known()
    phone.stroke(messages=10)
    stats = figures_of(40)
    assert -stats.clock_error - 5 < stats.request_p50 < 100
    assert stats.clock_error < 50

    # A new connection begins with new figures, and ink that waited in the queue isn't in them.
    phone.cut()
    phone.stroke()
    phone.hello()
    same_drawing(desk, phone)
    assert desk.ask(desk.screen.latency.to_request) is None
    clock_is_known()
    phone.stroke(messages=5)
    figures_of(20)


def test_the_message_log_never_holds_a_token(desk, tmp_path):
    log = tmp_path / "messages.jsonl"
    desk.session.log = message_log.MessageLog(log)
    phone = paired_phone(desk)
    phone.hello()
    stroke = phone.stroke(messages=2)
    phone.clear()
    phone.say(protocol.Unknown(0x5F, b"\x5f\x01"))
    same_drawing(desk, phone)
    desk.wait_until(lambda: "Unknown" in log.read_text(encoding="utf-8"))
    text = log.read_text(encoding="utf-8")
    lines = [json.loads(line) for line in text.splitlines()]
    assert [each["message"] for each in lines if each["from"] == "phone"] == [
        "StrokeBegin", "Samples", "Samples", "StrokeEnd", "Clear", "Unknown"
    ]  # fmt: skip
    assert next(e for e in lines if e["message"] == "Clear")["stroke_ids"] == [hex(stroke)]
    assert next(e for e in lines if e["message"] == "Samples")["samples"] == 4
    assert phone.token not in text
    secret = Hello(1, "1" * 32, "2" * 64, 1, "x")
    assert "2222" not in repr(secret) + repr(PairResult("2" * 64, "x"))


# --- the network


def test_it_follows_the_network(start, quick):
    """127.0.0.2 stands in for an address of the LAN. No firewall asks about it."""
    settings = replace(quick, connection=replace(quick.connection, lan=True, network_check_s=0.05))
    addresses = []
    announced = []

    class Heard(Discovery):
        async def announce(self, where, port):
            announced.append((tuple(where), port))

    desk = Desk(settings, config.data_dir())
    desk.server._list_addresses = lambda: list(addresses)
    desk.server._discovery = Heard("PC", "0" * 64)
    desk.begin()
    try:
        assert desk.lan.get(timeout=PATIENCE_S) == []
        addresses.append("127.0.0.2")
        assert desk.lan.get(timeout=PATIENCE_S) == ["127.0.0.2"]
        phone = paired_phone(desk)
        phone.open("127.0.0.2")
        addresses[:] = ["127.0.0.3"]
        assert desk.lan.get(timeout=PATIENCE_S) == ["127.0.0.3"]
        with pytest.raises(OSError):  # noqa: PT011 (refused or timed out)
            phone.open("127.0.0.2", open_timeout=1)
        phone.open("127.0.0.3")
        port = desk.server.port
        desk.wait_until(lambda: len(announced) == 3)
        assert announced == [((), port), (("127.0.0.2",), port), (("127.0.0.3",), port)]
    finally:
        with contextlib.suppress(OSError, WebSocketException):
            phone.socket.close()
        desk.end()


def test_it_outlives_trouble_with_the_network_and_the_pc_sleeping(quick, monkeypatch):
    settings = replace(quick, connection=replace(quick.connection, lan=True, network_check_s=0.05))
    announced = queue.Queue()
    trouble = [RuntimeError("Windows is confused")]

    class Heard(Discovery):
        async def announce(self, where, port):
            announced.put(tuple(where))

    def addresses():
        if trouble:
            raise trouble.pop()
        return ["127.0.0.2"]

    clock = SimpleNamespace(**vars(time))
    monkeypatch.setattr(server, "time", clock)
    desk = Desk(settings, config.data_dir())
    desk.server._list_addresses = addresses
    desk.server._discovery = Heard("PC", "0" * 64)
    desk.begin()
    try:
        assert announced.get(timeout=PATIENCE_S) == ()
        assert announced.get(timeout=PATIENCE_S) == ("127.0.0.2",)
        with pytest.raises(queue.Empty):
            announced.get(timeout=0.12)
        clock.monotonic = lambda: time.monotonic() + 3600
        assert announced.get(timeout=PATIENCE_S) == ("127.0.0.2",), "after waking up"
    finally:
        desk.end()


def test_a_server_that_stops_later_is_said(start):
    desk = start()

    def fail():
        raise SystemExit("made up")

    desk.server._soon(fail)
    assert desk.stopped.wait(PATIENCE_S)


def test_a_port_that_is_taken_is_said(start, quick):
    desk = start()
    settings = replace(quick, connection=replace(quick.connection, port=desk.server.port))
    with pytest.raises(OSError, match="address"):
        Desk(settings, config.data_dir()).server.start()
