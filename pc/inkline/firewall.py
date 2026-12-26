"""What Windows Firewall does with phones that call this PC. Inkline only reads it.

It never adds, changes or removes a rule. It says which rule is missing and shows the
command for it, which holds for private networks and for the PC's own network alone.
"""

from __future__ import annotations

import os
import sys
import winreg
from collections.abc import Iterable, Iterator
from dataclasses import dataclass

_POLICY = r"SYSTEM\CurrentControlSet\Services\SharedAccess\Parameters\FirewallPolicy"
_RULES = (
    _POLICY + r"\FirewallRules",
    r"SOFTWARE\Policies\Microsoft\WindowsFirewall\FirewallRules",
)
_PRIVATE = _POLICY + r"\StandardProfile"
_DISCOVERY_PORT = 5353
_PROTOCOLS = {"TCP": "6", "UDP": "17"}
# A rule with anything else in it holds only for some service, app, user or adapter.
_UNDERSTOOD = {
    "Action", "Active", "Dir", "Protocol", "Profile", "LPort", "LPort2_10", "RA4", "RA6", "App",
    "Name", "Desc", "EmbedCtxt", "Edge", "Defer",
}  # fmt: skip


@dataclass(frozen=True, slots=True)
class Finding:
    """What keeps phones out. Nothing does if both are empty."""

    commands: tuple[str, ...] = ()
    """What adds the rules that are missing."""
    blocked_by: tuple[str, ...] = ()
    """The names of rules that block Inkline. They win over every rule that allows it."""


def look(port: int, discovery: bool) -> Finding:
    """OSError if Windows doesn't let us read its rules."""
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _PRIVATE) as profile:
        if winreg.QueryValueEx(profile, "EnableFirewall")[0] == 0:
            return Finding()
    return judge(_all_rules(), port, discovery, sys.executable)


def judge(rules: Iterable[str], port: int, discovery: bool, program: str) -> Finding:
    """`rules` as Windows writes them: `v2.33|Action=Allow|Active=TRUE|Dir=In|…|`."""
    needed = [("ink", "TCP", port)]
    if discovery:
        needed.append(("discovery", "UDP", _DISCOVERY_PORT))
    parsed = [_parse(rule) for rule in rules]
    commands, blocked_by = [], []
    for purpose, protocol, number in needed:
        ours = [rule for rule in parsed if _holds(rule, protocol, number, program)]
        blocked_by += [
            name for rule in ours if rule["Action"] == ["Block"] for name in rule.get("Name", ["?"])
        ]
        if not any(rule["Action"] == ["Allow"] for rule in ours):
            commands.append(command(purpose, protocol, number))
    return Finding(tuple(commands), tuple(dict.fromkeys(blocked_by)))


def command(purpose: str, protocol: str, port: int) -> str:
    """For PowerShell as administrator. The README has the same two."""
    return (
        f'New-NetFirewallRule -DisplayName "Inkline ({purpose})" -Direction Inbound -Action Allow '
        f"-Profile Private -Protocol {protocol} -LocalPort {port} -RemoteAddress LocalSubnet"
    )


def _all_rules() -> Iterator[str]:
    for path in _RULES:
        try:
            key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path)
        except FileNotFoundError:
            continue
        with key:
            for number in range(winreg.QueryInfoKey(key)[1]):
                yield str(winreg.EnumValue(key, number)[1])


def _parse(rule: str) -> dict[str, list[str]]:
    parts: dict[str, list[str]] = {}
    for part in rule.split("|"):
        name, equals, value = part.partition("=")
        if equals:
            parts.setdefault(name, []).append(value)
    return parts


def _holds(rule: dict[str, list[str]], protocol: str, port: int, program: str) -> bool:
    """Whether it decides about a phone on a private network that calls this port."""
    app = [os.path.normcase(os.path.expandvars(each)) for each in rule.get("App", [])]
    return (
        rule.keys() <= _UNDERSTOOD
        and rule.get("Active") == ["TRUE"]
        and rule.get("Dir") == ["In"]
        and rule.get("Protocol", [_PROTOCOLS[protocol]]) == [_PROTOCOLS[protocol]]
        and "Private" in rule.get("Profile", ["Private"])
        and set(rule.get("RA4", [])) <= {"LocalSubnet"}
        and (not app or os.path.normcase(program) in app)
        and _covers(rule, port)
    )


def _covers(rule: dict[str, list[str]], port: int) -> bool:
    single, spans = rule.get("LPort", []), rule.get("LPort2_10", [])
    if not single and not spans:
        return True
    ends = [tuple(map(int, span.split("-"))) for span in spans]
    return str(port) in single or any(low <= port <= high for low, high in ends)
