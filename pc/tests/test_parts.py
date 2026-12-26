"""The parts of the connection that need no network: addresses, clock, tunnels, windows."""

import asyncio
import sys
import textwrap
import time
from dataclasses import replace
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QPushButton

from desktop import wait_until
from inkline import adapters, usb
from inkline.adapters import Adapter, Category
from inkline.clock import Clock
from inkline.discovery import SERVICE, Discovery
from inkline.hud import NO_PHONE, lines
from inkline.identity import Phones, pc_name, short_name
from inkline.inbox import AT_ONCE, Inbox
from inkline.pairing_window import PairingWindow
from inkline.protocol import Stats
from inkline.server import PairingView

# --- which addresses

HOME = Adapter("Ethernet", 6, ("192.168.1.10",), Category.PRIVATE, "Realtek 2.5GbE")


@pytest.mark.parametrize(
    ("adapter", "wanted"),
    [
        (HOME, ["192.168.1.10"]),
        (HOME._replace(kind=71), ["192.168.1.10"]),
        (HOME._replace(category=Category.DOMAIN), []),
        (HOME._replace(category=Category.PUBLIC), []),
        (HOME._replace(category=None), []),
        (HOME._replace(name="vEthernet (WSL)", description="Hyper-V Virtual Ethernet"), []),
        (HOME._replace(name="NordLynx", kind=53), []),
        (HOME._replace(name="Work VPN", description="TAP-Windows Adapter V9"), []),
        (HOME._replace(kind=24, addresses=("127.0.0.1",)), []),
        (HOME._replace(addresses=("169.254.3.4", "10.0.0.5")), ["10.0.0.5"]),
        (HOME._replace(addresses=("203.0.113.5", "0.0.0.0", "172.16.0.5")), ["172.16.0.5"]),
    ],
)
def test_only_private_networks_of_real_adapters(adapter, wanted):
    assert adapters.allowed([adapter]) == wanted


def test_windows_answers():
    """On this PC: the loopback adapter is there, and nothing virtual is allowed."""
    found = adapters.connected()
    assert any("127.0.0.1" in adapter.addresses for adapter in found)
    virtual = {a for each in found if "Hyper-V" in each.description for a in each.addresses}
    assert not virtual & set(adapters.allowed(found))


def test_the_announcement_uses_only_the_allowed_addresses():
    made = []

    class FakeZeroconf:
        def __init__(self, **options):
            self.options, self.services, self.closed = options, [], False
            made.append(self)

        async def async_register_service(self, info, allow_name_change):
            self.services.append(info)

        async def async_unregister_all_services(self):
            self.services.clear()

        async def async_close(self):
            self.closed = True

    async def go():
        discovery = Discovery("ANGELA.PC", "ab" * 32, FakeZeroconf)
        await discovery.announce(["192.168.1.10"], 47800)
        info = made[0].services[0]
        assert made[0].options["interfaces"] == ["192.168.1.10"]
        assert (info.name, info.port) == (f"ANGELA PC.{SERVICE}", 47800)
        assert info.parsed_addresses() == ["192.168.1.10"]
        assert info.decoded_properties == {"v": "1", "id": "ab" * 8}
        await discovery.announce([], 47800)
        assert made[0].closed
        assert len(made) == 1, "without an address nothing is announced"

    asyncio.run(go())


# --- the clock (PROTOCOL.md 10.4)


def test_the_fastest_answer_sets_the_clock():
    clock = Clock(window_s=30.0)
    assert (clock.is_set, clock.to_pc(5), clock.error_ns) == (False, 5, 0)
    ms, offset = 1_000_000, 987_654_321_000

    def exchange(at_ms, there_ms, back_ms):
        sent = at_ms * ms
        received = sent + there_ms * ms + offset
        clock.answered(sent, received, received + 3 * ms, sent + (there_ms + 3 + back_ms) * ms)

    exchange(0, 10, 10)
    assert clock.to_pc(offset + 77) == 77
    exchange(1000, 2, 30)  # Uneven and slower: it doesn't count.
    assert clock.to_pc(offset + 77) == 77
    exchange(2000, 1, 5)  # Uneven but faster: off by 2 ms, and it says at most 3.
    assert clock.error_ns == 3 * ms
    assert clock.to_pc(offset) == 2 * ms
    exchange(33_000, 20, 20)  # The others are too old now.
    assert clock.error_ns == 20 * ms
    assert clock.to_pc(offset) == 0
    clock.answered(100, 50, 40, 90)  # Nonsense.
    assert clock.error_ns == 20 * ms


# --- adb

FAKE_ADB = """
    import sys, time
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).parent))
    from shared import read, taken, write
    state = Path(sys.argv[1])
    arguments = sys.argv[2:]
    if arguments == ["track-devices", "-l"]:
        if read(state).get("breaks"):
            print("rubbish", flush=True)
            time.sleep(60 if read(state)["breaks"] == "and goes on" else 0)
            sys.exit(1)
        before = None
        while True:
            now = "".join(line + "\\n" for line in read(state)["phones"])
            if now != before:
                sys.stdout.buffer.write(f"{len(now):04x}{now}".encode())
                sys.stdout.buffer.flush()
                before = now
            time.sleep(0.02)
    if read(state).get("hangs"):
        time.sleep(60)
    assert arguments[0] == "-s" and arguments[2] == "reverse", arguments
    with taken(state):
        now = read(state)
        now["calls"].append(arguments)
        tunnels = now["tunnels"].setdefault(arguments[1], {})
        match arguments[3:]:
            case ["--list"]:
                for there, here in tunnels.items():
                    print("UsbFfs", there, here)
            case ["--remove", there]:
                del tunnels[there]
            case ["--no-rebind", there, here] if there not in tunnels and not now.get("fails"):
                tunnels[there] = here
            case _:
                sys.exit(1)
        write(state, now)
"""

# The file in which the stand-in adb and the test tell each other what is there. Nobody
# reads half of it, and no change is lost.
SHARED = """
    import contextlib, json, os, time

    def _until_it_works(work):
        for _ in range(500):
            try:
                return work()
            except OSError:  # The other process has it open.
                time.sleep(0.01)
        raise AssertionError("the file of the fake adb is never free")

    def read(state):
        return json.loads(_until_it_works(state.read_text))

    def write(state, now):
        new = state.with_suffix(".new")
        new.write_text(json.dumps(now))
        _until_it_works(lambda: new.replace(state))

    @contextlib.contextmanager
    def taken(state):
        lock = state.with_suffix(".lock")
        _until_it_works(lambda: os.close(os.open(lock, os.O_CREAT | os.O_EXCL)))
        try:
            yield
        finally:
            _until_it_works(lock.unlink)
"""


class FakeAdb:
    def __init__(self, folder):
        self.state = folder / "adb.json"
        code = textwrap.dedent(SHARED)
        (folder / "shared.py").write_text(code)
        exec(code, shared := {})
        self._read, self._write, self._taken = (shared[n] for n in ("read", "write", "taken"))
        self._write(self.state, {"phones": [], "tunnels": {}, "calls": []})
        script = folder / "adb.py"
        script.write_text(textwrap.dedent(FAKE_ADB))
        self.command = [sys.executable, str(script), str(self.state)]

    def change(self, **facts):
        with self._taken(self.state):
            self._write(self.state, {**self.now(), **facts})

    def now(self):
        return self._read(self.state)

    def tunnels(self):
        return {serial: each for serial, each in self.now()["tunnels"].items() if each}


CABLE = "SERIAL000001A            device product:e3q model:SM_S928B transport_id:4"
OTHER = "SERIAL000002B            device product:x model:Other transport_id:5"
OURS = {"tcp:47800": "tcp:47800"}


@pytest.fixture
def tunnels(settings, tmp_path):
    adb = FakeAdb(tmp_path)
    running = []

    def start(breaks=None, **changes):
        adb.change(breaks=breaks)
        faults = []
        changed = replace(settings.usb, **changes)
        manager = usb.UsbTunnels(changed, 47800, adb.command, faults.append)
        manager.told = faults
        manager.start()
        running.append(manager)
        return adb, manager

    yield start
    for manager in running:
        manager.stop()


def test_a_phone_on_a_cable_gets_one_tunnel(tunnels):
    adb, manager = tunnels(retry_s=0.1)
    adb.change(phones=["192.168.1.9:41235 device model:W", "SERIAL000003C unauthorized", CABLE])
    assert wait_until(lambda: manager._served == {"SERIAL000001A"})
    assert adb.tunnels() == {"SERIAL000001A": OURS}
    adb.change(phones=[], tunnels={})  # Unplugged: its tunnels are gone.
    assert wait_until(lambda: not manager._mine)
    adb.change(phones=[CABLE, OTHER])
    assert wait_until(lambda: adb.tunnels() == {"SERIAL000001A": OURS, "SERIAL000002B": OURS})
    manager.stop()
    assert adb.tunnels() == {}
    asked = {arguments[1] for arguments in adb.now()["calls"]}
    assert asked == {"SERIAL000001A", "SERIAL000002B"}, "no other phone may be touched"
    assert manager._watcher.poll() is not None, "our own adb process must end"


def test_tunnels_of_others_stay(tunnels):
    adb, manager = tunnels()
    theirs = {"tcp:47800": "tcp:9999", "tcp:1": "tcp:2"}
    same = {"tcp:47800": "tcp:47800"}
    adb.change(phones=[CABLE, OTHER], tunnels={"SERIAL000001A": theirs, "SERIAL000002B": same})
    assert wait_until(lambda: manager._served == {"SERIAL000002B"})
    manager.stop()
    assert adb.tunnels() == {"SERIAL000001A": theirs, "SERIAL000002B": same}


def test_a_tunnel_that_fails_is_tried_again_and_said(tunnels):
    adb, manager = tunnels(retry_s=0.1)
    adb.change(phones=[CABLE], fails=True)
    assert wait_until(lambda: manager.told == [usb.Fault.FAILS]), "after the second try"
    adb.change(fails=False)
    assert wait_until(lambda: manager.told == [usb.Fault.FAILS, None])
    assert adb.tunnels() == {"SERIAL000001A": OURS}


def test_a_tunnel_that_another_program_has_or_takes_away(tunnels):
    adb, manager = tunnels(retry_s=0.1, check_s=0.1)
    theirs = {"SERIAL000001A": {"tcp:47800": "tcp:9999"}}
    adb.change(phones=[CABLE], tunnels=theirs)
    assert wait_until(lambda: manager.told == [usb.Fault.TAKEN])
    assert adb.tunnels() == theirs, "it isn't ours"
    adb.change(tunnels={})
    assert wait_until(lambda: adb.tunnels() == {"SERIAL000001A": OURS} and manager.told[1:])
    adb.change(tunnels={})  # As `adb reverse --remove-all` does.
    assert wait_until(lambda: adb.tunnels() == {"SERIAL000001A": OURS})
    assert manager.told == [usb.Fault.TAKEN, None], "nobody has to hear of that"


@pytest.mark.parametrize("how", ["and ends", "and goes on"])
def test_an_adb_that_gives_no_list_is_said(tunnels, how):
    adb, manager = tunnels(retry_s=0.1, breaks=how)
    assert wait_until(lambda: manager.told == [usb.Fault.SILENT]), "after the second try"
    adb.change(phones=[CABLE], breaks=None)
    assert wait_until(lambda: adb.tunnels() == {"SERIAL000001A": OURS} and manager.told[1:])
    assert manager.told == [usb.Fault.SILENT, None]


def test_quitting_does_not_wait_for_an_adb_that_hangs(tunnels):
    adb, manager = tunnels(goodbye_s=0.2)
    adb.change(phones=[CABLE])
    assert wait_until(lambda: manager._served == {"SERIAL000001A"})
    adb.change(hangs=True)
    began = time.monotonic()
    manager.stop()
    assert time.monotonic() - began < 3, "adb itself would have been given answer_s"
    assert not manager._keeper.is_alive()


def test_only_the_named_phone(tunnels):
    wireless = "adb-SERIAL000009Z-abcdef._adb-tls-connect._tcp"
    adb, manager = tunnels(only=wireless)
    adb.change(phones=[CABLE, f"{wireless} device model:SM_S928B"])
    assert wait_until(lambda: manager._served == {wireless})
    assert adb.tunnels() == {wireless: OURS}


def test_adb_is_found_in_the_right_order(monkeypatch, tmp_path):
    def sdk(name):
        path = tmp_path / name / "platform-tools" / "adb.exe"
        path.parent.mkdir(parents=True)
        path.touch()
        return path

    home, local = sdk("home"), sdk("local/Android/Sdk")
    monkeypatch.setenv("ANDROID_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    assert usb.find_adb(str(local)) == str(local)
    assert usb.find_adb(str(tmp_path / "nothing.exe")) is None
    assert usb.find_adb() == str(home)
    monkeypatch.delenv("ANDROID_HOME")
    assert usb.find_adb() == str(local)


# --- small things


def test_the_inbox_keeps_the_order_and_lets_the_window_breathe():
    wakes, heard = [], []
    inbox = Inbox(lambda: wakes.append(1))
    for number in range(AT_ONCE + 5):
        inbox.put(heard.append, number)
    assert len(wakes) == 1
    inbox.run()
    assert (len(heard), len(wakes)) == (AT_ONCE, 2)
    inbox.run()
    assert heard == list(range(AT_ONCE + 5))
    inbox.put(heard.append, -1)
    assert len(wakes) == 3


def test_the_inbox_outlives_a_call_that_fails(caplog):
    wakes, heard = [], []
    inbox = Inbox(lambda: wakes.append(1))
    inbox.put(int, "no number")
    inbox.put(heard.append, 1)
    inbox.run()
    inbox.put(heard.append, 2)
    assert (heard, len(wakes)) == ([1], 2), "the next one must wake the window again"
    assert "no number" in caplog.text


def test_names_fit_into_a_message():
    assert short_name("  S24\n\x07 Ultra ") == "S24 Ultra"
    assert short_name("é" * 40) == "é" * 32
    assert pc_name("Desk") == "Desk"
    assert pc_name()


def test_a_broken_list_of_phones_is_said(tmp_path):
    (tmp_path / "paired-phones.json").write_text("{", encoding="utf-8")
    phones = Phones(tmp_path)
    assert phones.all() == []
    assert "Pair your phone again" in phones.problem


def test_the_hud_has_words_for_every_state():
    assert lines(None) == [NO_PHONE]
    assert lines(Stats(0, 0, 0, 0, 0, 0)) == ["Draw to see the latency"]
    text = lines(Stats(2400, 9.26, 14.14, 11.0, 16.0, 1.44))
    assert "p50   9.3  p95  14.1 ms" in text[0]
    assert "clocks within 1.4 ms" in text[2]


def test_the_pairing_window(app):
    """Built but never shown, so nothing appears on a screen."""
    window = PairingWindow("ANGELAPC")
    heard = []
    window.decided.connect(heard.append)
    window.opened.connect(lambda: heard.append("open"))
    window.closed.connect(lambda: heard.append("closed"))

    def look():
        buttons = {b.text(): b.isEnabled() for b in window.findChildren(QPushButton)
                   if not b.isHidden()}  # fmt: skip
        return SimpleNamespace(title=window.title.text(), text=window._text.text(), buttons=buttons)

    window.show_addresses(["192.168.1.10"])
    window.start()
    window.show_view(PairingView(180.0))
    assert window._small.text().endswith(" This PC's address is 192.168.1.10.")
    now = look()
    assert (now.title, "ANGELAPC" in now.text) == ("Waiting for your phone", True)
    assert now.buttons == {"Close": True, "Phone not connecting?": True}

    window.show_view(PairingView(170.0, False, "S24 <b>Ultra</b>", "012345"))
    now = look()
    assert now.title == "Type this code on S24 <b>Ultra</b>"
    assert window._code.text() == "012 345"
    assert now.buttons == {"Allow": False, "Deny": True}
    window.show_view(PairingView(170.0, False, "S24", "012345", matched=True))
    assert look().buttons == {"Allow": True, "Deny": True}
    window._allow.click()
    window._deny.click()
    window.show_view(PairingView(150.0, problem="There is not enough space on the disk."))
    assert look().title == "The phone can't be saved"
    assert "There is not enough space on the disk. Make room" in look().text
    window.show_view(PairingView(0.0, problem="It failed"))
    assert "Open pairing again" in look().buttons
    window.show_view(PairingView(0.0))
    window.show_paired("S24")
    assert look().title == "S24 is paired"
    assert look().buttons == {"Close": True}

    window.start()
    window.show_view(PairingView(0.0, out_of_codes=True))
    assert "Too many codes" in look().text
    assert look().buttons == {
        "Close": True, "Open pairing again": True, "Phone not connecting?": True
    }  # fmt: skip
    window.close()
    assert heard == ["open", True, False, "open", "closed"]
