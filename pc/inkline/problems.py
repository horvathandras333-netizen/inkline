"""What Inkline says when something doesn't work: what is wrong, and what to do."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from inkline.firewall import Finding
from inkline.protocol import DEFAULT_PORT
from inkline.usb import Fault

ATTENTION = "Something needs your attention"
"""The window with what doesn't work, and its name in the tray menu."""
NOT_CONNECTING = "Phone not connecting?"
"""The name of the help, in the tray menu and in the pairing window."""


@dataclass(frozen=True, slots=True)
class Notice:
    title: str
    text: str
    commands: tuple[str, ...] = ()
    """For PowerShell. Inkline shows them and never runs one."""
    in_tray: str = ""
    """What the tray icon says at once. Left empty, it is the title."""


ALREADY_RUNNING = Notice(
    "Inkline is already running",
    "Look for its icon in the tray, at the right end of the taskbar. It may be behind the "
    "small arrow there. A right-click on it opens the menu.",
)


def cant_begin(file: str) -> Notice:
    return Notice(
        "Inkline can't start",
        f"Windows doesn't let Inkline read its file {file}. Most likely another program has it "
        "open. Nothing is lost: start Inkline again in a moment.",
    )


def port_in_use(port: int) -> Notice:
    return Notice(
        "No phone can connect",
        f"Inkline can't use port {port}, most likely because another program is using it. Close "
        "that program and choose Try again, or choose another port in Settings.",
    )


SERVER_STOPPED = Notice(
    "No phone can connect any more",
    "The part of Inkline that phones connect to has stopped because of an error. Choose Try "
    "again. If it happens more often, the file inkline.log in Inkline's folder says why. "
    "Settings has a link to that folder.",
)

_CABLE = "The phone on the USB cable can't connect"
_CABLE_ANYWAY = " Inkline keeps trying, and this message goes away when it works."
CABLE = {
    Fault.TAKEN: Notice(
        _CABLE,
        f"Another program on this PC already uses port {DEFAULT_PORT} of the phone. Close that "
        "program, or unplug the phone and plug it in again." + _CABLE_ANYWAY,
    ),
    Fault.FAILS: Notice(
        _CABLE,
        "Android's adb.exe sees the phone, but can't make the way through the cable. Unplug the "
        "phone and plug it in again, and allow this PC if the phone asks." + _CABLE_ANYWAY,
    ),
    Fault.SILENT: Notice(
        "No phone can connect over a USB cable",
        "Android's adb.exe stops as soon as Inkline starts it. Install Android's Platform Tools "
        "again, or choose another adb.exe in Settings. If you only use the network, switch "
        "“Phones can connect over a USB cable” off there." + _CABLE_ANYWAY,
    ),
}


def adb_missing(wanted: str) -> Notice:
    where = f"there is no file at {wanted}" if wanted else "adb.exe wasn't found on this PC"
    return Notice(
        "No phone can connect over a USB cable",
        f"Inkline needs Android's adb.exe for that, and {where}. Install Android's Platform "
        "Tools, or choose the right adb.exe in Settings. If you only use the network, switch "
        "“Phones can connect over a USB cable” off there.",
    )


def firewall_blocks(found: Finding) -> Notice | None:
    """None if phones on the network get through."""
    title = "Windows Firewall keeps phones on your network out"
    cable = (
        "If you only use a USB cable, switch “Phones can connect over the network” off in Settings."
    )
    if found.blocked_by:
        names = " and ".join(f"“{name}”" for name in found.blocked_by)
        return Notice(
            title,
            f"A rule with the name {names} blocks Inkline. Press Windows+R, type wf.msc, choose "
            "Inbound Rules, and delete the one with that name and a red sign. " + cable,
            found.commands,
        )
    if found.commands:
        rules = (
            "this command" if len(found.commands) == 1 else "these commands, one after the other"
        )
        return Notice(
            title,
            "No rule lets them in yet. Right-click Start, choose Terminal (Admin), and paste "
            f"{rules}. That lets them in on your private network only. Inkline never "
            "changes the firewall itself. " + cable,
            found.commands,
        )
    return None


def hotkeys_taken(refused: Sequence[str]) -> Notice:
    return Notice(
        "Some hotkeys don't work",
        f"Another program already uses {', '.join(refused)}. Close that program and choose Try "
        "again, or choose other hotkeys in Settings. The rest of them work.",
        in_tray=f"Another program already uses {', '.join(refused)}.",
    )


def not_a_recording(name: str, reason: str) -> Notice:
    return Notice(
        "That recording can't be shown",
        f"{name}: {reason.rstrip('.')}. Choose a file that ends in .ink, as the phone saves it "
        "in Documents/Inkline.",
    )


def half_a_recording(name: str) -> Notice:
    return Notice(
        "That recording is damaged",
        f"Inkline has shown {name} up to the place where it is damaged. Copy the file from the "
        "phone once more.",
    )


def settings_ignored(warnings: Sequence[str]) -> Notice:
    return Notice("Some of your settings aren't used", "\n".join(warnings))


def phones_forgotten(problem: str) -> Notice:
    return Notice("Your phone has to be paired again", problem)


NEW_CERTIFICATE = Notice(
    "Your phone has to be paired again",
    "The file by which your phone knows this PC was damaged or missing, so Inkline has made a new "
    "one. On the phone, tap the status and choose Forget this PC. Then pair it again.",
)


def not_connecting(
    addresses: Sequence[str], lan: bool, usb: bool, firewall: Notice | None, adb: Notice | None
) -> list[Notice]:
    """The help for a phone that doesn't find this PC, with what is known about this one."""
    if not lan:
        network = "Phones can't connect over the network, because that is switched off in Settings."
    elif not addresses:
        network = (
            "This PC is on no private network now. In the Windows settings, open Network & "
            "internet, then the properties of your network, and choose Private network."
        )
    else:
        network = (
            "The phone has to be on the same network as this PC, and not on a guest network or a "
            "VPN. If it doesn't list this PC, choose “Type the PC's address” there and type "
            f"{' or '.join(addresses)}."
        )
    if usb:
        cable = (
            "Switch on USB debugging in the phone's developer options, plug the phone in, and "
            "allow this PC when the phone asks. Then choose “PC on the USB cable” on the phone."
        )
    else:
        cable = "Phones can't connect over a USB cable, because that is switched off in Settings."
    found = [Notice("Over the network", network)]
    if lan and addresses and firewall is not None:
        found.append(firewall)
    found.append(adb if usb and adb is not None else Notice("Over a USB cable", cable))
    return found
