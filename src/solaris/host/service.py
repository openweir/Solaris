"""TunnelHost over the framed control protocol: the Windows service pipe, or the
development socket on macOS and Linux."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

from solaris.host.base import (
    EXPORT_GENERATED,
    EXPORT_SHARE,
    TAKEOVER_SETTINGS,
    ComposedGroup,
    Composition,
    CompositionReport,
    CompositionWarning,
    Connection,
    EasyTierSettings,
    GeoCategories,
    GeoDataset,
    GeoUpdateFile,
    GeoUpdatePlan,
    GroupPreview,
    HostError,
    HostInfo,
    HostStatus,
    LogEntry,
    MeshNetwork,
    MeshOutbound,
    MeshStatus,
    OpenVpnOptions,
    PlanConversion,
    PoolNode,
    Proxy,
    ProxyGroup,
    Rule,
    RuleMatch,
    RunOptions,
    SkippedRule,
    SourceInspection,
    SourceNode,
    TailscaleSettings,
    TrafficSample,
    TunnelConfig,
    VpnGateServer,
    WarpAccount,
    ZeroTierSettings,
    bundled_geo_categories,
    taken_over,
)
from solaris.host.client import ControlClient
from solaris.host.timeouts import remaining_seconds, request_timeout
from solaris.host.transport import Opener
from solaris.protocol import control_pb2

pb = control_pb2

MODES = {"rule": pb.MODE_RULE, "global": pb.MODE_GLOBAL, "direct": pb.MODE_DIRECT}
EXPORT_FORMATS = {
    EXPORT_SHARE: pb.EXPORT_FORMAT_SHARE,
    EXPORT_GENERATED: pb.EXPORT_FORMAT_GENERATED,
}
WARP_PROTOCOLS = {
    "masque-h2": pb.WARP_PROTOCOL_MASQUE_H2,
    "masque-h3": pb.WARP_PROTOCOL_MASQUE_H3,
    "wireguard": pb.WARP_PROTOCOL_WIREGUARD,
}
DELAY_TESTS = {"http": pb.DELAY_TEST_UNSPECIFIED, "tcp": pb.DELAY_TEST_TCP}
LOG_LEVELS = {
    "debug": pb.LOG_LEVEL_DEBUG,
    "info": pb.LOG_LEVEL_INFO,
    "warning": pb.LOG_LEVEL_WARNING,
    "error": pb.LOG_LEVEL_ERROR,
}
# The Windows service answers not_claimed while it is free but not ours (docs/architecture.md
# §5.4). These requests only show what the core does, so they answer as for a stopped core
# instead of claiming it: two signed-in users' windows would otherwise take it from each
# other back and forth. Everything else claims the service first.
_READS = frozenset(
    {
        "get_status",
        "open_subscription",
        "list_groups",
        "list_rules",
        "list_geo_categories",
        "get_geo_update",
        "upload_geo",
        "subscribe_logs",
        "subscribe_traffic",
        "subscribe_connections",
        "poll_events",
        "unsubscribe",
        "stop",
        "close_connection",
        "close_all_connections",
    }
)
# A claim that changes the owner restarts the service, which opens their home; these codes
# mean it is on its way back.
_RESTARTING = frozenset({"service_restarting", "connection_closed", "service_unavailable"})
CLAIM_TIMEOUT_S = 20.0
# The core waits up to a minute for VPN Gate's list, which is over a megabyte.
LIST_VPNGATE_TIMEOUT_S = 75.0
CLAIM_RETRY_S = 0.5
IDLE_STATUS = HostStatus("stopped", "rule", 0, 0, 0, False, False)


def _enum_name(enum: type, prefix: str, value: int) -> str:
    return enum.Name(value).removeprefix(prefix).lower()


TUN_STACKS = {
    "": pb.TUN_STACK_UNSPECIFIED,
    "system": pb.TUN_STACK_SYSTEM,
    "mips": pb.TUN_STACK_MIPS,
    "gvisor": pb.TUN_STACK_GVISOR,
    "mixed": pb.TUN_STACK_MIXED,
}


def _options(options: RunOptions) -> pb.RunOptions:
    return pb.RunOptions(
        tun_enabled=options.tun_enabled,
        system_proxy_enabled=options.system_proxy_enabled,
        mixed_port=options.mixed_port,
        allow_lan=options.allow_lan,
        tun_stack=TUN_STACKS[options.tun_stack],
    )


def _composition(composition: Composition) -> pb.Composition:
    return pb.Composition(
        sources=[
            pb.CompositionSource(id=source.id, name=source.name, yaml=source.yaml)
            for source in composition.sources
        ],
        info_filter=composition.info_filter,
        plan_json=composition.plan_json,
        egress=pb.Egress(
            warp=_warp_account(composition.egress.warp) if composition.egress.warp else None,
            vpn_gate=[_vpngate_server(server) for server in composition.egress.vpngate],
        ),
        mesh=[_mesh_network(network) for network in composition.mesh],
    )


def _mesh_network(network: MeshNetwork) -> pb.MeshNetwork:
    message = pb.MeshNetwork(id=network.id, name=network.name, via=network.via)
    match network.settings:
        case TailscaleSettings() as settings:
            message.tailscale.CopyFrom(
                pb.TailscaleNetwork(
                    auth_key=settings.auth_key,
                    control_url=settings.control_url,
                    hostname=settings.hostname,
                )
            )
        case ZeroTierSettings() as settings:
            message.zerotier.CopyFrom(
                pb.ZeroTierNetwork(
                    network_id=settings.network, identity_secret=settings.identity_secret
                )
            )
        case EasyTierSettings() as settings:
            message.easytier.CopyFrom(
                pb.EasyTierNetwork(
                    network_name=settings.network_name,
                    network_secret=settings.network_secret,
                    peers=list(settings.peers),
                    ipv4=settings.ipv4,
                    hostname=settings.hostname,
                )
            )
    return message


def _mesh_status(status: pb.MeshStatus) -> MeshStatus:
    return MeshStatus(
        name=status.name,
        id=status.id,
        type=status.type,
        # An unknown state reads as still starting.
        state=_enum_name(pb.MeshState, "MESH_STATE_", status.state or pb.MESH_STATE_STARTING),
        login_url=status.login_url,
        addresses=tuple(status.addresses),
        peer_count=status.peer_count,
        node_id=status.node_id,
        network_name=status.network_name,
        error=status.error,
    )


def _warp_account(account: WarpAccount) -> pb.WarpAccount:
    return pb.WarpAccount(
        device_id=account.device_id,
        token=account.token,
        protocol=WARP_PROTOCOLS[account.protocol],
        private_key=account.private_key,
        peer_public_key=account.peer_public_key,
        endpoint=account.endpoint,
        address_v4=account.address_v4,
        address_v6=account.address_v6,
        client_id=account.client_id,
        registered_at_unix_ms=account.registered_at_unix_ms,
    )


def _warp_account_from(account: pb.WarpAccount) -> WarpAccount:
    protocol = account.protocol or pb.WARP_PROTOCOL_MASQUE_H2  # unspecified means the default
    return WarpAccount(
        device_id=account.device_id,
        token=account.token,
        protocol=_enum_name(pb.WarpProtocol, "WARP_PROTOCOL_", protocol).replace("_", "-"),
        private_key=account.private_key,
        peer_public_key=account.peer_public_key,
        endpoint=account.endpoint,
        address_v4=account.address_v4,
        address_v6=account.address_v6,
        client_id=account.client_id,
        registered_at_unix_ms=account.registered_at_unix_ms,
    )


def _vpngate_server(server: VpnGateServer) -> pb.VpnGateServer:
    options = server.openvpn
    return pb.VpnGateServer(
        host_name=server.host_name,
        ip=server.ip,
        country=server.country,
        score=server.score,
        ping_ms=server.ping_ms,
        speed_bps=server.speed_bps,
        sessions=server.sessions,
        uptime_ms=server.uptime_ms,
        operator=server.operator,
        openvpn=pb.OpenVpnOptions(
            server=options.server,
            port=options.port,
            proto=options.proto,
            cipher=options.cipher,
            data_ciphers=list(options.data_ciphers),
            auth=options.auth,
            comp_lzo=options.comp_lzo,
            ca=options.ca,
            cert=options.cert,
            key=options.key,
            tls_auth=options.tls_auth,
            key_direction=options.key_direction,
        ),
    )


def _vpngate_server_from(server: pb.VpnGateServer) -> VpnGateServer:
    options = server.openvpn
    return VpnGateServer(
        host_name=server.host_name,
        ip=server.ip,
        country=server.country,
        score=server.score,
        ping_ms=server.ping_ms,
        speed_bps=server.speed_bps,
        sessions=server.sessions,
        uptime_ms=server.uptime_ms,
        operator=server.operator,
        openvpn=OpenVpnOptions(
            server=options.server,
            port=options.port,
            proto=options.proto,
            cipher=options.cipher,
            data_ciphers=tuple(options.data_ciphers),
            auth=options.auth,
            comp_lzo=options.comp_lzo,
            ca=options.ca,
            cert=options.cert,
            key=options.key,
            tls_auth=options.tls_auth,
            key_direction=options.key_direction,
        ),
    )


def _with_source[R: (pb.ValidateRequest, pb.StartRequest, pb.ReloadRequest, pb.MatchRuleRequest)](
    request: R, config: TunnelConfig
) -> R:
    """Fill the request's oneof source: the composition, or else the YAML."""
    if config.composition is not None:
        request.composition.CopyFrom(_composition(config.composition))
    else:
        request.config_yaml = config.config_yaml
    return request


def _report(response: pb.Response) -> CompositionReport | None:
    if response.WhichOneof("result") != "composition":
        return None
    report = response.composition
    return CompositionReport(
        warnings=tuple(CompositionWarning(w.entry_id, w.reason, w.target) for w in report.warnings),
        groups=tuple(
            ComposedGroup(
                g.id,
                g.name,
                _enum_name(pb.GroupKind, "GROUP_KIND_", g.kind),
                g.region,
                g.node_count,
            )
            for g in report.groups
        ),
        rules=tuple(_rule(r) for r in report.rules),
        nodes=tuple(_pool_node(n) for n in report.nodes),
        mesh=tuple(MeshOutbound(m.id, m.name, m.type, m.source_id) for m in report.mesh),
    )


def _rule(rule: pb.Rule) -> Rule:
    return Rule(rule.type, rule.payload, rule.proxy, rule.entry_id)


def _pool_node(node: pb.PoolNode) -> PoolNode:
    return PoolNode(node.name, node.original_name, node.source_id, node.type, node.region)


def _dataset(categories: pb.GeoCategories, bundled: GeoDataset) -> GeoDataset:
    if not categories.names:
        return bundled
    return GeoDataset(
        tuple(categories.names), categories.sha256, categories.updated_at_unix_ms, False
    )


def _group(group: pb.ProxyGroup) -> ProxyGroup:
    return ProxyGroup(
        name=group.name,
        type=group.type,
        now=group.now,
        proxies=tuple(
            Proxy(
                p.name,
                p.type,
                p.delay_ms if p.HasField("delay_ms") else None,
                p.tcp_delay_ms if p.HasField("tcp_delay_ms") else None,
            )
            for p in group.proxies
        ),
    )


def _connection(c: pb.Connection) -> Connection:
    return Connection(
        id=c.id,
        host=c.host,
        network=c.network,
        rule=c.rule if not c.rule_payload else f"{c.rule},{c.rule_payload}",
        # mihomo records the chain from the final proxy outwards.
        chains=tuple(reversed(c.chains)),
        process=c.process,
        upload_bytes=c.upload_bytes,
        download_bytes=c.download_bytes,
        started_at_unix_ms=c.started_at_unix_ms,
        source=c.source,
        destination=c.destination,
        rule_entry_id=c.rule_entry_id,
    )


class ServiceHost:
    core_available = True  # the service runs while the tunnel is stopped
    can_manage_extension = False

    async def deactivate_extension(self, timeout: float = 60.0) -> None:
        raise HostError("unsupported_method", "this host has no system extension")

    def __init__(self, opener: Opener, *, takeover: str = TAKEOVER_SETTINGS) -> None:
        """``takeover`` is TAKEOVER_NONE for the development service."""
        self._opener = opener
        self.takeover = takeover
        self._client: ControlClient | None = None
        self._connect_lock = asyncio.Lock()
        self._subscriptions: dict[str, int] = {}
        self._connections: list[Connection] = []  # the latest snapshot, shared by every poll
        self._log_level = ""  # the level of the logs subscription

    def _options(self, options: RunOptions) -> pb.RunOptions:
        return _options(taken_over(options, self.takeover))

    async def _connected(self) -> ControlClient:
        async with self._connect_lock:
            if self._client is None or self._client.closed:
                self._client = await ControlClient.connect(self._opener)
                self._subscriptions.clear()
                self._connections = []
            return self._client

    async def _call(self, request: pb.Request, timeout: float | None = None) -> pb.Response:
        timeout = request_timeout(request, timeout)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        try:
            async with asyncio.timeout(timeout):
                try:
                    client = await self._connected()
                    return await client.call(request, timeout=remaining_seconds(deadline))
                except HostError as error:
                    if error.code != "not_claimed" or request.WhichOneof("method") in _READS:
                        raise
                await self.claim()
                client = await self._connected()
                return await client.call(request, timeout=remaining_seconds(deadline))
        except TimeoutError as error:
            raise HostError(
                "timeout", "the host request did not finish in time", retryable=True
            ) from error

    async def claim(self) -> None:
        """Become the service's owner: it is free, or ours already. A service that has to
        open another user's home restarts first, and is claimed again once it is back."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + CLAIM_TIMEOUT_S
        try:
            async with asyncio.timeout(CLAIM_TIMEOUT_S):
                while True:
                    try:
                        client = await self._connected()
                        await client.call(
                            pb.Request(claim=pb.ClaimRequest()), timeout=remaining_seconds(deadline)
                        )
                        return
                    except HostError as error:
                        if error.code not in _RESTARTING:
                            raise
                        if loop.time() >= deadline:
                            # The reply may beat asyncio's timeout callback even though
                            # the budget has elapsed. Report the same timeout either way.
                            raise TimeoutError("the claim budget was exhausted") from error
                    await self.close()
                    await asyncio.sleep(CLAIM_RETRY_S)
        except TimeoutError as error:
            raise HostError(
                "timeout", "the service could not be claimed in time", retryable=True
            ) from error

    async def take_over(self, helper: Callable[[], None]) -> None:
        """Stop another user's running tunnel and become the owner (D5b). ``helper`` has the
        service do it with an administrator's rights, and blocks until it did; the service
        then restarts for us, which the claim waits for."""
        await asyncio.to_thread(helper)
        await self.close()
        await self.claim()

    @staticmethod
    async def _unclaimed[T](read: Awaitable[T], idle: T) -> T:
        """``read``'s answer, or ``idle`` while the service is free but not ours."""
        try:
            return await read
        except HostError as error:
            if error.code != "not_claimed":
                raise
            return idle

    async def get_info(self) -> HostInfo:
        info = (await self._call(pb.Request(get_info=pb.GetInfoRequest()))).get_info
        return HostInfo(
            protocol_version=info.protocol_version,
            service_version=info.service_version,
            core_version=info.core_version,
            state=_enum_name(pb.RunState, "RUN_STATE_", info.state),
            ownership=_enum_name(pb.Ownership, "OWNERSHIP_", info.ownership),
        )

    async def get_status(self) -> HostStatus:
        response = self._call(pb.Request(get_status=pb.GetStatusRequest()))
        answered = await self._unclaimed(response, None)
        if answered is None:
            return IDLE_STATUS
        status = answered.get_status
        return HostStatus(
            state=_enum_name(pb.RunState, "RUN_STATE_", status.state),
            mode=_enum_name(pb.Mode, "MODE_", status.mode),
            started_at_unix_ms=status.started_at_unix_ms,
            memory_bytes=status.memory_bytes,
            connection_count=status.connection_count,
            tun_enabled=status.tun_enabled,
            system_proxy_enabled=status.system_proxy_enabled,
            recovery_state=_enum_name(pb.RecoveryState, "RECOVERY_STATE_", status.recovery_state),
            recovery_error=status.recovery_error,
        )

    async def prepare_start(self, options: RunOptions) -> None:
        pass

    async def validate(self, config: TunnelConfig) -> CompositionReport | None:
        request = _with_source(pb.ValidateRequest(overrides=list(config.overrides)), config)
        return _report(await self._call(pb.Request(validate=request)))

    async def start(self, config: TunnelConfig) -> CompositionReport | None:
        options = self._options(config.options)
        request = _with_source(
            pb.StartRequest(overrides=list(config.overrides), options=options), config
        )
        return _report(await self._call(pb.Request(start=request)))

    async def reload(self, config: TunnelConfig) -> CompositionReport | None:
        options = self._options(config.options)
        request = _with_source(
            pb.ReloadRequest(overrides=list(config.overrides), options=options), config
        )
        return _report(await self._call(pb.Request(reload=request)))

    async def inspect_source(self, yaml: str, info_filter: str = "") -> SourceInspection:
        request = pb.InspectSourceRequest(yaml=yaml, info_filter=info_filter)
        inspected = (await self._call(pb.Request(inspect_source=request))).inspect_source
        return SourceInspection(
            nodes=tuple(
                SourceNode(n.name, n.type, n.region, n.info, n.mesh) for n in inspected.nodes
            ),
            has_rules=inspected.has_rules,
            group_count=inspected.group_count,
            rule_count=inspected.rule_count,
        )

    async def list_geo_categories(self) -> GeoCategories:
        request = pb.Request(list_geo_categories=pb.ListGeoCategoriesRequest())
        bundled = bundled_geo_categories()
        answered = await self._unclaimed(self._call(request), None)
        if answered is None:
            return bundled
        listed = answered.list_geo_categories
        return GeoCategories(
            geosite=_dataset(listed.geosite, bundled.geosite),
            geoip=_dataset(listed.geoip, bundled.geoip),
        )

    async def get_geo_update(self) -> GeoUpdatePlan:
        response = await self._unclaimed(
            self._call(pb.Request(get_geo_update=pb.GetGeoUpdateRequest())), None
        )
        if response is None:
            return GeoUpdatePlan()
        plan = response.get_geo_update
        return GeoUpdatePlan(
            plan.generation,
            plan.interval_hours,
            tuple(GeoUpdateFile(f.name, f.url, f.updated_at_unix_ms) for f in plan.files),
        )

    async def upload_geo(
        self,
        generation: str,
        transfer_id: str,
        name: str,
        size: int,
        sha256: str,
        offset: int,
        data: bytes = b"",
        *,
        complete: bool = False,
        abort: bool = False,
    ) -> None:
        request = pb.UploadGeoRequest(
            generation=generation,
            transfer_id=transfer_id,
            name=name,
            size=size,
            sha256=sha256,
            offset=offset,
            data=data,
            complete=complete,
            abort=abort,
        )
        await self._call(pb.Request(upload_geo=request))

    async def preview_group(self, composition: Composition, group_id: str) -> GroupPreview:
        request = pb.PreviewGroupRequest(composition=_composition(composition), group_id=group_id)
        preview = (await self._call(pb.Request(preview_group=request))).preview_group
        return GroupPreview(tuple(_pool_node(n) for n in preview.nodes), tuple(preview.others))

    async def match_rule(
        self, host: str, port: int = 0, network: str = "tcp", config: TunnelConfig | None = None
    ) -> RuleMatch:
        request = pb.MatchRuleRequest(host=host, port=port, network=network)
        if config is not None:
            request.overrides.extend(config.overrides)
            _with_source(request, config)
        matched = (await self._call(pb.Request(match_rule=request))).match_rule
        return RuleMatch(
            matched=matched.matched,
            index=matched.index,
            rule=_rule(matched.rule) if matched.HasField("rule") else None,
            # mihomo's order is from the node outwards, as for connections.
            chain=tuple(reversed(matched.chain)),
            resolved_ip=matched.resolved_ip,
        )

    async def convert_to_plan(
        self, yaml: str, *, source_id: str = "", locale: str = "zh", info_filter: str = ""
    ) -> PlanConversion:
        request = pb.ConvertToPlanRequest(
            yaml=yaml, source_id=source_id, locale=locale, info_filter=info_filter
        )
        converted = (await self._call(pb.Request(convert_to_plan=request))).convert_to_plan
        return PlanConversion(
            plan_json=converted.plan_json,
            group_count=converted.group_count,
            merged_group_count=converted.merged_group_count,
            rule_count=converted.rule_count,
            raw_rule_count=converted.raw_rule_count,
            entry_count=converted.entry_count,
            skipped=tuple(SkippedRule(r.rule, r.reason) for r in converted.skipped),
        )

    async def export_plan(self, config: TunnelConfig, export: str = EXPORT_SHARE) -> str:
        if config.composition is None:
            raise ValueError("export_plan needs a composition")
        request = pb.ExportPlanRequest(
            composition=_composition(config.composition),
            format=EXPORT_FORMATS[export],
            overrides=list(config.overrides),
            options=self._options(config.options),
        )
        return (await self._call(pb.Request(export_plan=request))).export_plan.yaml

    async def register_warp(
        self, via: str, protocol: str = "masque-h2", existing: WarpAccount | None = None
    ) -> WarpAccount:
        request = pb.RegisterWarpRequest(
            via=via,
            protocol=WARP_PROTOCOLS[protocol],
            device_id=existing.device_id if existing else "",
            token=existing.token if existing else "",
        )
        response = await self._call(pb.Request(register_warp=request))
        return _warp_account_from(response.register_warp.account)

    async def open_subscription(self, host: str, port: int) -> tuple[int, bytes]:
        """One direct connection from the running core for a subscription retry."""
        request = pb.OpenSubscriptionRequest(host=host, port=port)
        response = await self._call(pb.Request(open_subscription=request))
        opened = response.open_subscription
        return opened.loopback_port, opened.ticket

    async def list_vpngate(self, via: str) -> list[VpnGateServer]:
        request = pb.Request(list_vpn_gate=pb.ListVpnGateRequest(via=via))
        response = await self._call(request, LIST_VPNGATE_TIMEOUT_S)
        return [_vpngate_server_from(server) for server in response.list_vpn_gate.servers]

    async def get_mesh_status(self) -> list[MeshStatus]:
        response = await self._call(pb.Request(get_mesh_status=pb.GetMeshStatusRequest()))
        return [_mesh_status(status) for status in response.get_mesh_status.networks]

    async def login_mesh(self, name: str) -> str:
        response = await self._call(pb.Request(login_mesh=pb.LoginMeshRequest(name=name)))
        return response.login_mesh.login_url

    async def stop(self) -> None:
        await self._unclaimed(self._call(pb.Request(stop=pb.StopRequest())), None)

    async def set_mode(self, mode: str) -> None:
        await self._call(pb.Request(set_mode=pb.SetModeRequest(mode=MODES[mode])))

    async def set_system_proxy(self, enabled: bool) -> None:
        request = pb.Request(set_system_proxy=pb.SetSystemProxyRequest(enabled=enabled))
        await self._call(request)

    async def list_groups(self) -> list[ProxyGroup]:
        response = self._call(pb.Request(list_groups=pb.ListGroupsRequest()))
        answered = await self._unclaimed(response, None)
        return [_group(g) for g in answered.list_groups.groups] if answered else []

    async def list_rules(self) -> list[Rule]:
        response = self._call(pb.Request(list_rules=pb.ListRulesRequest()))
        answered = await self._unclaimed(response, None)
        return [_rule(r) for r in answered.list_rules.rules] if answered else []

    async def select_proxy(self, group: str, proxy: str) -> None:
        request = pb.Request(select_proxy=pb.SelectProxyRequest(group=group, proxy=proxy))
        await self._call(request)

    async def health_check(self, group: str, test: str = "http") -> None:
        check = pb.HealthCheckRequest(group=group, test=DELAY_TESTS[test])
        await self._call(pb.Request(health_check=check))

    async def _poll(self, topic: str, subscribe: pb.Request) -> list[pb.Event]:
        """Drain a subscription, re-subscribing once if the service expired it."""
        for attempt in range(2):
            if topic not in self._subscriptions:
                response = await self._call(subscribe)
                self._subscriptions[topic] = response.subscribe.subscription_id
            request = pb.Request(
                poll_events=pb.PollEventsRequest(subscription_id=self._subscriptions[topic])
            )
            try:
                return list((await self._call(request)).poll_events.events)
            except HostError as error:
                if error.code != "unknown_subscription" or attempt:
                    raise
                del self._subscriptions[topic]
        raise AssertionError("unreachable")

    async def poll_traffic(self) -> list[TrafficSample]:
        subscribe = pb.Request(subscribe_traffic=pb.SubscribeTrafficRequest())
        events = await self._unclaimed(self._poll("traffic", subscribe), [])
        return [
            TrafficSample(
                e.traffic.up_bytes_per_second,
                e.traffic.down_bytes_per_second,
                e.traffic.up_total_bytes,
                e.traffic.down_total_bytes,
            )
            for e in events
            if e.HasField("traffic")
        ]

    async def poll_connections(self) -> list[Connection]:
        subscribe = pb.Request(subscribe_connections=pb.SubscribeConnectionsRequest())
        events = await self._unclaimed(self._poll("connections", subscribe), [])
        snapshots = [e.connections for e in events if e.HasField("connections")]
        if snapshots:
            self._connections = [_connection(c) for c in snapshots[-1].connections]
        return list(self._connections)

    async def close_connection(self, connection_id: str) -> None:
        request = pb.Request(close_connection=pb.CloseConnectionRequest(id=connection_id))
        try:
            await self._unclaimed(self._call(request), None)
        except HostError as error:
            # The core answers invalid_request for an id it no longer tracks.
            if error.code != "invalid_request":
                raise

    async def close_all_connections(self) -> None:
        request = pb.Request(close_all_connections=pb.CloseAllConnectionsRequest())
        await self._unclaimed(self._call(request), None)

    async def poll_logs(self, level: str) -> list[LogEntry]:
        if level != self._log_level and "logs" in self._subscriptions:
            await self._unsubscribe("logs")
        self._log_level = level
        subscribe = pb.SubscribeLogsRequest(level=LOG_LEVELS[level])
        events = await self._unclaimed(self._poll("logs", pb.Request(subscribe_logs=subscribe)), [])
        return [
            LogEntry(
                level=_enum_name(pb.LogLevel, "LOG_LEVEL_", e.log.level),
                message=e.log.message,
                time_unix_ms=e.log.time_unix_ms,
            )
            for e in events
            if e.HasField("log")
        ]

    async def _unsubscribe(self, topic: str) -> None:
        """End a subscription now rather than leave it to expire; one that already expired
        is fine."""
        request = pb.UnsubscribeRequest(subscription_id=self._subscriptions.pop(topic))
        try:
            await self._call(pb.Request(unsubscribe=request))
        except HostError as error:
            if error.code != "unknown_subscription":
                raise

    async def close(self) -> None:
        # Forget the client first: a close cut short, as when the claim's deadline cancels
        # it, leaves a stream whose close waiter is cancelled, and awaiting that again
        # raises CancelledError.
        client, self._client = self._client, None
        if client is not None:
            await client.close()
