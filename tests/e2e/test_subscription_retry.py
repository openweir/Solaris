"""Exercise the real socket handoff without changing the machine's routes."""

import asyncio
import urllib.request
from dataclasses import replace

import pytest

from scripts.dev import DevService
from solaris.host.base import HostStatus, RunOptions, TunnelConfig
from solaris.host.service import ServiceHost
from solaris.models.subscription import UrlFetcher
from tests.e2e.app import DIRECT_PROFILE, Network
from tests.e2e.servers import free_port
from tests.e2e.unix import unix_opener

pytestmark = pytest.mark.e2e


def test_direct_retry_ignores_rejecting_rules(
    service: DevService, network: Network, monkeypatch: pytest.MonkeyPatch
) -> None:
    port = free_port()
    monkeypatch.setattr(urllib.request, "getproxies", lambda: {"http": f"http://127.0.0.1:{port}"})
    monkeypatch.setattr(urllib.request, "proxy_bypass", lambda host: False)
    network.direct.subscription = DIRECT_PROFILE.encode()
    opened: list[tuple[str, int]] = []

    class TunHost(ServiceHost):
        async def get_status(self) -> HostStatus:
            # The development host never installs an actual TUN.
            return replace(await super().get_status(), tun_enabled=True)

        async def open_subscription(self, host: str, port: int) -> tuple[int, bytes]:
            opened.append((host, port))
            return await super().open_subscription(host, port)

    async def run() -> None:
        host = TunHost(unix_opener(str(service.socket)))
        try:
            await host.start(
                TunnelConfig(
                    config_yaml=DIRECT_PROFILE.replace("MATCH,DIRECT", "MATCH,REJECT"),
                    options=RunOptions(mixed_port=port),
                )
            )
            result = await UrlFetcher(host=host, timeout_s=5).fetch(network.direct.url("/sub"))
            assert result.body == network.direct.subscription
            assert opened == [("127.0.0.1", network.direct.port)]
            assert network.direct.paths == ["/sub"]
        finally:
            await host.stop()
            await host.close()

    asyncio.run(run())
