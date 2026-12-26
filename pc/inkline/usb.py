"""USB mode: a tunnel through adb, so that the phone reaches this PC over a cable.

`adb` keeps a list of the phones that come and go. Each phone on a cable gets
one `reverse` tunnel from its own port 47800 to ours. Nobody else's tunnel is
touched, and the adb server is never stopped, because other programs use both.

One thread hears which phones there are, and another one asks adb everything else.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import threading
import time
from collections.abc import Callable
from enum import Enum
from pathlib import Path

from inkline.config import Usb
from inkline.protocol import DEFAULT_PORT

log = logging.getLogger(__name__)
# "192.168.1.20:41235", "adb-SERIAL-abc._adb-tls-connect._tcp" and "emulator-5554".
_NOT_ON_A_CABLE = re.compile(r":\d+$|\._adb|^emulator-")
# How soon a question to adb notices that Inkline is quitting.
PATIENCE_S = 0.1


def find_adb(wanted: str = "") -> str | None:
    """`wanted` from the config, ANDROID_HOME, the usual SDK folder, then PATH."""
    if wanted:
        return wanted if Path(wanted).is_file() else None
    sdks = [os.environ.get("ANDROID_HOME"), None]
    if local := os.environ.get("LOCALAPPDATA"):
        sdks[1] = str(Path(local) / "Android" / "Sdk")
    for sdk in filter(None, sdks):
        adb = Path(sdk) / "platform-tools" / "adb.exe"
        if adb.is_file():
            return str(adb)
    return shutil.which("adb")


class Fault(Enum):
    """Why a phone on a cable has no tunnel."""

    TAKEN = "another program uses the phone's port"
    FAILS = "adb can't make it"
    SILENT = "adb doesn't say which phones there are"


class UsbTunnels:
    """`command` is adb with what has to stand in front, so that a test can use a fake one.
    `faulty` hears of a phone that stays without a tunnel, and None once that is over."""

    def __init__(
        self,
        settings: Usb,
        port: int,
        command: list[str],
        faulty: Callable[[Fault | None], None] = lambda fault: None,
    ) -> None:
        self._settings = settings
        self._command = command
        self._faulty = faulty
        self._phone_side = f"tcp:{DEFAULT_PORT}"
        self._pc_side = f"tcp:{port}"
        self._phones: frozenset[str] | None = None
        """Those on a cable now. None while adb doesn't say."""
        self._mine: set[str] = set()
        """Phones with a tunnel that this copy of Inkline made."""
        self._served: set[str] = set()
        self._faults: dict[str, Fault] = {}
        self._told: Fault | None = None
        self._silent = 0
        """How often in a row adb has ended without a word."""
        self._stopping = threading.Event()
        self._news = threading.Event()
        self._over_at = float("inf")
        self._watcher: subprocess.Popen | None = None
        self._listener = threading.Thread(target=self._listen, name="inkline-usb", daemon=True)
        self._keeper = threading.Thread(target=self._keep, name="inkline-tunnels", daemon=True)

    def start(self) -> None:
        self._listener.start()
        self._keeper.start()

    def stop(self) -> None:
        """Takes back our own tunnels. An adb that hangs is given `goodbye_s` and no more."""
        self._over_at = time.monotonic() + self._settings.goodbye_s
        self._stopping.set()
        self._news.set()
        if self._watcher is not None:
            self._watcher.terminate()
        for thread in (self._listener, self._keeper):
            if thread.is_alive():
                thread.join()

    # --- which phones there are

    def _listen(self) -> None:
        while not self._stopping.is_set():
            try:
                self._follow_phones()
            except (OSError, ValueError) as error:
                log.warning("adb doesn't work: %s", error)
            self._silent += 1
            self._phones_are(None)
            self._stopping.wait(self._settings.retry_s)

    def _follow_phones(self) -> None:
        """Returns when adb stops, for instance because its server was started again."""
        with subprocess.Popen(
            [*self._command, "track-devices", "-l"],
            stdout=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        ) as self._watcher:
            if self._stopping.is_set():
                self._watcher.terminate()
            # Each list comes with its length in front, as four hexadecimal digits.
            try:
                while len(size := self._watcher.stdout.read(4)) == 4:
                    listed = self._watcher.stdout.read(int(size, 16)).decode(errors="replace")
                    serials = (line.split()[0] for line in listed.splitlines() if ready(line))
                    self._silent = 0
                    self._phones_are(frozenset(filter(self._wanted, serials)))
            finally:
                self._watcher.terminate()  # It may go on with something else than a list.

    def _phones_are(self, phones: frozenset[str] | None) -> None:
        self._phones = phones
        self._news.set()

    def _wanted(self, serial: str) -> bool:
        if self._settings.only:
            return serial == self._settings.only
        return not _NOT_ON_A_CABLE.search(serial)

    # --- their tunnels

    def _keep(self) -> None:
        """Looks at them when a phone comes or goes, and now and then in between: adb can fail
        right after a phone was plugged in, and other programs can take a tunnel away."""
        while not self._stopping.is_set():
            self._look_after(self._phones)
            self._news.wait(self._settings.retry_s if self._faults else self._settings.check_s)
            self._news.clear()
        for serial in self._mine:
            if self._tunnel_of(serial) == self._pc_side:
                self._adb("-s", serial, "reverse", "--remove", self._phone_side)
        self._mine.clear()

    def _look_after(self, phones: frozenset[str] | None) -> None:
        if phones is not None:  # Otherwise the tunnels we made stay ours to take back.
            # A phone that went away has lost its tunnel, so it gets a new one next time.
            self._mine &= phones
        faults = {each: fault for each in phones or () if (fault := self._fault_of(each))}
        self._served = set(phones or ()) - faults.keys()
        for serial, fault in faults.items():
            if self._faults.get(serial) is not fault:
                log.warning("no tunnel for a phone on a cable: %s", fault.value)
        # Once is nothing to bother anybody with.
        again = next((fault for each, fault in faults.items() if each in self._faults), None)
        self._faults = faults
        if self._silent > 1:
            again = Fault.SILENT
        if again is not self._told and not self._stopping.is_set():
            self._told = again
            self._faulty(again)

    def _fault_of(self, serial: str) -> Fault | None:
        """Gives the phone its tunnel if it has none."""
        there = self._tunnel_of(serial)
        if there is None:
            new = ("reverse", "--no-rebind", self._phone_side, self._pc_side)
            if self._adb("-s", serial, *new) is None:
                return Fault.FAILS
            self._mine.add(serial)
            return None
        return None if there == self._pc_side else Fault.TAKEN

    def _tunnel_of(self, serial: str) -> str | None:
        """Where the phone's port leads now."""
        for line in (self._adb("-s", serial, "reverse", "--list") or "").splitlines():
            parts = line.split()
            if len(parts) >= 3 and parts[-2] == self._phone_side:
                return parts[-1]
        return None

    def _adb(self, *arguments: str) -> str | None:
        """What adb answers, or None if that failed or took too long."""
        until = time.monotonic() + self._settings.answer_s
        try:
            asked = subprocess.Popen(
                [*self._command, *arguments],
                stdout=subprocess.PIPE,
                stdin=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        except OSError:
            return None
        with asked:
            while True:
                try:
                    said, _ = asked.communicate(timeout=PATIENCE_S)
                    return None if asked.returncode else said.decode(errors="replace")
                except subprocess.TimeoutExpired:
                    if time.monotonic() > min(until, self._over_at):
                        asked.kill()
                        return None


def ready(line: str) -> bool:
    """A line of `track-devices -l` for a phone that has allowed this PC."""
    return line.split()[1:2] == ["device"]
