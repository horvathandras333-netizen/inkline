"""Tells phones on the LAN where this PC is, with mDNS (PROTOCOL.md 1)."""

from __future__ import annotations

import socket
from collections.abc import Callable, Sequence

from zeroconf import IPVersion, ServiceInfo
from zeroconf.asyncio import AsyncZeroconf

SERVICE = "_inkline._tcp.local."
ID_LENGTH = 16


class Discovery:
    """Announces on the given addresses only. By default zeroconf uses every adapter."""

    def __init__(
        self, name: str, cert_fp: str, make: Callable[..., AsyncZeroconf] = AsyncZeroconf
    ) -> None:
        self._name = name
        self._id = cert_fp[:ID_LENGTH]
        self._make = make
        self._zeroconf: AsyncZeroconf | None = None

    async def announce(self, addresses: Sequence[str], port: int) -> None:
        """Replaces what was announced before. Without addresses nothing is announced."""
        await self.stop()
        if not addresses:
            return
        self._zeroconf = self._make(interfaces=list(addresses), ip_version=IPVersion.V4Only)
        info = ServiceInfo(
            SERVICE,
            f"{self._name.replace('.', ' ')}.{SERVICE}",
            addresses=[socket.inet_aton(address) for address in addresses],
            port=port,
            properties={"v": "1", "id": self._id},
            server=f"inkline-{self._id}.local.",
        )
        await self._zeroconf.async_register_service(info, allow_name_change=True)

    async def stop(self) -> None:
        zeroconf, self._zeroconf = self._zeroconf, None
        if zeroconf is not None:
            await zeroconf.async_unregister_all_services()
            await zeroconf.async_close()
