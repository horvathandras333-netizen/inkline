"""The network adapters of this PC, and the addresses Inkline may listen on.

A private-looking address is not enough, because VPN, Hyper-V and WSL adapters
have those too. What counts is the profile Windows gives the network: Private,
as in the firewall's rules. Nothing here changes a network setting.
"""

from __future__ import annotations

import ctypes
import ipaddress
import uuid
from collections.abc import Iterable
from ctypes import POINTER, byref, c_int, c_ubyte, c_ulong, c_void_p, wintypes
from enum import IntEnum
from typing import NamedTuple

LOOPBACK = "127.0.0.1"


class Category(IntEnum):
    """What Windows calls the network. The numbers are those of NLM_NETWORK_CATEGORY."""

    PUBLIC = 0
    PRIVATE = 1
    DOMAIN = 2


class Adapter(NamedTuple):
    name: str
    kind: int
    """Windows' IfType: 6 is Ethernet, 71 Wi-Fi."""
    addresses: tuple[str, ...]
    category: Category | None
    """None if Windows sees no network behind it."""
    description: str = ""


ETHERNET, WIFI = 6, 71
# Adapters of Hyper-V, WSL and virtual machines call themselves Ethernet. Their
# networks reach no phone, even when someone has set them to Private.
_VIRTUAL = ("hyper-v", "virtual", "vmware", "wsl", "tap-", "wintun", "wireguard", "tunnel", "vpn")

# RFC 1918. The phone takes no other address either.
_PRIVATE = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]


def allowed(adapters: Iterable[Adapter]) -> list[str]:
    """The LAN addresses to listen on and to announce, in order and without doubles."""
    found: dict[str, None] = {}
    for adapter in adapters:
        if adapter.kind not in (ETHERNET, WIFI) or adapter.category is not Category.PRIVATE:
            continue
        if any(word in f"{adapter.name} {adapter.description}".lower() for word in _VIRTUAL):
            continue
        for address in adapter.addresses:
            ip = ipaddress.ip_address(address)
            if any(ip in network for network in _PRIVATE):
                found[address] = None
    return list(found)


def connected() -> list[Adapter]:
    """The adapters that are up now, with their IPv4 addresses."""
    categories = _categories()
    return [
        Adapter(name, kind, addresses, categories.get(guid), description)
        for guid, name, description, kind, addresses in _adapters()
    ]


# --- iphlpapi: the adapters and their addresses

_AF_INET = 2
_SKIP_ALL_BUT_UNICAST = 0x2 | 0x4 | 0x8  # anycast, multicast, DNS servers
_OVERFLOW, _NO_DATA = 111, 232
_UP = 1


class _SockAddrIn(ctypes.Structure):
    _fields_ = (
        ("family", wintypes.USHORT),
        ("port", wintypes.USHORT),
        ("address", c_ubyte * 4),
    )


class _Unicast(ctypes.Structure):
    pass


_Unicast._fields_ = (
    ("length", c_ulong),
    ("flags", wintypes.DWORD),
    ("next", POINTER(_Unicast)),
    ("sockaddr", POINTER(_SockAddrIn)),
    ("sockaddr_length", c_int),
)


class _AdapterAddresses(ctypes.Structure):
    """The start of IP_ADAPTER_ADDRESSES. Windows allocates it, so the rest may be left out."""


_AdapterAddresses._fields_ = (
    ("length", c_ulong),
    ("index", wintypes.DWORD),
    ("next", POINTER(_AdapterAddresses)),
    ("guid", ctypes.c_char_p),
    ("unicast", POINTER(_Unicast)),
    ("anycast", c_void_p),
    ("multicast", c_void_p),
    ("dns_server", c_void_p),
    ("dns_suffix", wintypes.LPWSTR),
    ("description", wintypes.LPWSTR),
    ("name", wintypes.LPWSTR),
    ("physical_address", c_ubyte * 8),
    ("physical_address_length", wintypes.ULONG),
    ("flags", wintypes.ULONG),
    ("mtu", wintypes.ULONG),
    ("kind", wintypes.ULONG),
    ("status", c_int),
)


def _adapters() -> list[tuple[str, str, str, int, tuple[str, ...]]]:
    get = ctypes.windll.iphlpapi.GetAdaptersAddresses
    size = c_ulong(16_384)
    for _ in range(5):  # The list can grow between two calls.
        buffer = ctypes.create_string_buffer(size.value)
        result = get(_AF_INET, _SKIP_ALL_BUT_UNICAST, None, buffer, byref(size))
        if result != _OVERFLOW:
            break
    if result == _NO_DATA:
        return []
    if result:
        raise OSError(None, "the network adapters can't be read", None, result)
    found = []
    item = ctypes.cast(buffer, POINTER(_AdapterAddresses))
    while item:
        adapter = item.contents
        addresses = []
        unicast = adapter.unicast
        while unicast:
            addresses.append(".".join(map(str, unicast.contents.sockaddr.contents.address)))
            unicast = unicast.contents.next
        if adapter.status == _UP:
            guid = adapter.guid.decode("ascii").lower()
            names = adapter.name or "", adapter.description or ""
            found.append((guid, *names, adapter.kind, tuple(addresses)))
        item = adapter.next
    return found


# --- the Network List Manager: Private, Public or Domain

_CLSID_NETWORK_LIST_MANAGER = uuid.UUID("DCB00C01-570F-4A9B-8D69-199FDBA5723B")
_IID_NETWORK_LIST_MANAGER = uuid.UUID("DCB00000-570F-4A9B-8D69-199FDBA5723B")
_CLSCTX_ALL = 0x17
# Places in the vtables of netlistmgr.h, after IUnknown's 3 and IDispatch's 4.
_RELEASE = 2
_MANAGER_GET_CONNECTIONS = 9
_ENUM_NEXT = 8
_CONNECTION_GET_NETWORK, _CONNECTION_GET_ADAPTER_ID = 7, 12
_NETWORK_GET_CATEGORY = 18


def _call(this: c_void_p, place: int, *arguments: object) -> int:
    """Call one method of a COM object by its place in the vtable."""
    table = ctypes.cast(this, POINTER(POINTER(c_void_p))).contents
    kinds = [type(a) if isinstance(a, ctypes._SimpleCData) else c_void_p for a in arguments]
    method = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, *kinds)(table[place])
    return method(this, *arguments)


def _release(this: c_void_p) -> None:
    if this:
        table = ctypes.cast(this, POINTER(POINTER(c_void_p))).contents
        ctypes.WINFUNCTYPE(c_ulong, c_void_p)(table[_RELEASE])(this)


def _categories() -> dict[str, Category]:
    """The kind of network behind each adapter, by the adapter's GUID."""
    ole32 = ctypes.OleDLL("ole32")
    started = ctypes.windll.ole32.CoInitializeEx(None, 0) >= 0
    manager, connections = c_void_p(), c_void_p()
    found = {}
    try:
        ole32.CoCreateInstance(
            _CLSID_NETWORK_LIST_MANAGER.bytes_le,
            None,
            _CLSCTX_ALL,
            _IID_NETWORK_LIST_MANAGER.bytes_le,
            byref(manager),
        )
        _call(manager, _MANAGER_GET_CONNECTIONS, byref(connections))
        while True:
            connection, network, count = c_void_p(), c_void_p(), c_ulong()
            _call(connections, _ENUM_NEXT, c_ulong(1), byref(connection), byref(count))
            if not count.value:
                return found
            try:
                guid, category = (c_ubyte * 16)(), c_int()
                _call(connection, _CONNECTION_GET_ADAPTER_ID, byref(guid))
                _call(connection, _CONNECTION_GET_NETWORK, byref(network))
                _call(network, _NETWORK_GET_CATEGORY, byref(category))
                found[f"{{{uuid.UUID(bytes_le=bytes(guid))}}}"] = Category(category.value)
            except OSError:
                continue  # It went away in the meantime.
            finally:
                _release(network)
                _release(connection)
    except OSError:
        return found  # Without an answer from Windows nothing counts as private.
    finally:
        _release(connections)
        _release(manager)
        if started:
            ctypes.windll.ole32.CoUninitialize()
