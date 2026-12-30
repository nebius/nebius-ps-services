"""An ordinary DHCP renewal must not fence a proven BGP owner or disqualify its standby."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from nebius_vpngw.agent.vm_ha.apipa import PeerRoute, harmless_dhcp_route
from nebius_vpngw.agent.vm_ha.runtime import CommandResult, SystemDataPlaneRuntime
from nebius_vpngw.agent.vm_ha_controller import DataPlaneMode
from nebius_vpngw.ipsec_observation import Inventory

PEER = PeerRoute("169.254.10.2", "169.254.10.1", "xfrm1", 1)


@pytest.fixture
def evidence():
    route = dict(
        dst="169.254.0.0/16",
        gateway="10.0.0.1",
        dev="eth0",
        protocol="dhcp",
        prefsrc="10.0.0.2",
        metric=100,
        flags=[],
    )
    owner = dict(
        Family=2,
        Destination=[169, 254, 0, 0],
        DestinationPrefixLength=16,
        Gateway=[10, 0, 0, 1],
        PreferredSource=[10, 0, 0, 2],
        Priority=100,
        Table=254,
        Protocol=16,
        Type=1,
        ConfigSource="DHCPv4",
        ConfigState="configured",
        ConfigProvider=[169, 254, 169, 1],
    )
    return dict(
        broad=[route],
        rules=[
            {"priority": 0, "src": "all", "table": "local"},
            {"priority": 32766, "src": "all", "table": "main"},
            {"priority": 32767, "src": "all", "table": "default"},
        ],
        network=dict(
            Name="eth0",
            Type="ether",
            Routes=[owner],
            Addresses=[
                dict(
                    Family=2,
                    Address=[10, 0, 0, 2],
                    ConfigSource="DHCPv4",
                    ConfigState="configured",
                    ConfigProvider=[169, 254, 169, 1],
                )
            ],
        ),
        addresses=[dict(ifname="xfrm1", addr_info=[dict(family="inet", local=PEER.source)])],
        routes=[dict(dst=PEER.peer, dev="xfrm1", protocol="static", scope="link", flags=[])],
        links=[
            dict(
                ifname="xfrm1",
                flags=["UP"],
                linkinfo=dict(info_kind="xfrm", info_data=dict(if_id="0x1")),
            )
        ],
        selected=[dict(dst=PEER.peer, dev="xfrm1", **{"from": PEER.source}, flags=[])],
        protected=["10.20.0.0/24"],
        peers=(PEER,),
        configured=frozenset({PEER.peer}),
        calls=[],
    )


def reader(e):
    def run(*argv):
        e["calls"].append(argv)
        assert "oif" not in argv
        if argv[-4:] == ("route", "show", "table", "main"):
            return CommandResult(0, json.dumps([*e["routes"], *e["broad"]]))
        if "exact" in argv:
            key = "broad"
        elif "networkctl" in argv[0]:
            key = "network"
        elif "rule" in argv:
            key = "rules"
        elif "address" in argv:
            key = "addresses"
        elif "get" in argv:
            key = "selected"
        else:
            raise AssertionError(argv)
        value = e[key]
        if isinstance(value, Exception):
            raise value
        return CommandResult(0, json.dumps(value))

    return run


def prove(e):
    return harmless_dhcp_route(
        peers=e["peers"],
        configured_peers=e["configured"],
        interface="eth0",
        protected_prefixes=e["protected"],
        routes=e["routes"],
        links=e["links"],
        run=reader(e),
        ip_command="/usr/sbin/ip",
        networkctl_command="/usr/bin/networkctl",
    )


def test_native_dhcp_renewal_with_exact_peer_paths_is_safe(evidence):
    assert prove(evidence)
    assert evidence["calls"][-1][-4:] == ("get", PEER.peer, "from", PEER.source)


@pytest.mark.parametrize("timeout_on", [1, 2])
def test_passive_renewal_bounds_both_forwarding_reads(tmp_path, monkeypatch, evidence, timeout_on):
    import subprocess
    from functools import partial

    from nebius_vpngw import ha_repair
    from nebius_vpngw.agent import local_commands, routing_guard

    fcntl = pytest.importorskip("fcntl")
    (tmp_path / "mtls").mkdir(mode=0o700)
    (tmp_path / "guard.json").write_text(
        json.dumps({"guard_boot_id": "current", "data_plane_mode": "passive"})
    )
    boot = tmp_path / "boot"
    boot.write_text("current")
    status = tmp_path / "status.json"
    monkeypatch.setattr(routing_guard, "VM_HA_STATUS_PATH", status)
    monkeypatch.setattr(
        routing_guard, "_vm_ha_route_maintenance_mode",
        partial(routing_guard._vm_ha_route_maintenance_mode, status_path=status, boot_id_path=boot),
    )
    monkeypatch.setattr(ha_repair, "Path", lambda path: tmp_path / Path(path).name)
    monkeypatch.setattr(
        "nebius_vpngw.agent.main._vm_ha_writer_inhibition_operation_id", lambda **kw: None
    )
    checks = []

    def command(argv, **kwargs):
        assert "del" not in argv
        if argv[0] == "sysctl":
            assert "timeout" in kwargs
            assert 0 < kwargs["timeout"] <= 2.0 - now
            checks.append(kwargs["timeout"])
            if len(checks) == timeout_on:
                raise subprocess.TimeoutExpired(argv, kwargs["timeout"])
            return CommandResult(0, "0")
        if "rule" in argv:
            return CommandResult(0, "0: lookup local")
        if argv[-1] == "all":
            return CommandResult(0, "[]")
        return reader(evidence)(*argv)

    with (tmp_path / "rearm.lock").open("w") as contender:
        fcntl.flock(contender, fcntl.LOCK_EX)
        now = 0.0

        def advance(seconds):
            nonlocal now
            now += seconds
            if now >= 0.4:
                fcntl.flock(contender, fcntl.LOCK_UN)

        clock = SimpleNamespace(monotonic=lambda: now, sleep=advance)
        for module in (ha_repair, routing_guard, local_commands):
            monkeypatch.setattr(module, "time", clock)
        monkeypatch.setattr(local_commands, "_bounded_run", command)
        monkeypatch.setattr(local_commands, "subprocess", SimpleNamespace(run=command))
        assert not routing_guard.clean_vm_ha_dhcp_route(
            {"cluster_id": "gate", "node": {"node_id": "a"}, "generation": {"generation_id": "g"}},
            snapshot=SimpleNamespace(data_plane_mode=DataPlaneMode.PASSIVE),
            interface="eth0",
            config_current=lambda: True,
        )
    assert len(checks) == timeout_on
    assert local_commands.CURRENT.get() is None
    with ha_repair.writer_locks(tmp_path, deadline=now):
        pass


@pytest.mark.parametrize("release", [True, False])
def test_renewal_waits_for_rearm_under_the_shared_deadline(tmp_path, monkeypatch, release):
    from nebius_vpngw import ha_repair
    from nebius_vpngw.agent import routing_guard

    # Use distinct open file descriptions and real flock, but advance the
    # lock owner's clock deterministically instead of sleeping in the test.
    fcntl = pytest.importorskip("fcntl")
    (tmp_path / "mtls").mkdir(mode=0o700)
    monkeypatch.setattr(ha_repair, "Path", lambda path: tmp_path / Path(path).name)
    monkeypatch.setattr(routing_guard, "VM_HA_STATUS_PATH", tmp_path / "status.json")
    monkeypatch.setattr(routing_guard, "_renewal_mode", lambda cfg, owner: "active")
    monkeypatch.setattr(
        "nebius_vpngw.agent.main._vm_ha_writer_inhibition_operation_id", lambda **kw: None
    )
    now = 0.0
    reads = []

    def command(argv, *, timeout, **kwargs):
        assert 0 < timeout <= 2.0 - now
        reads.append(argv)
        return CommandResult(0, "0: lookup local" if "rule" in argv else "[]")

    with (tmp_path / "rearm.lock").open("w") as contender:
        fcntl.flock(contender, fcntl.LOCK_EX)

        def advance(seconds):
            nonlocal now
            now += seconds
            if release and now >= 0.4:
                fcntl.flock(contender, fcntl.LOCK_UN)

        clock = SimpleNamespace(monotonic=lambda: now, sleep=advance)
        monkeypatch.setattr(ha_repair, "time", clock)
        monkeypatch.setattr(routing_guard, "time", clock)
        monkeypatch.setattr(routing_guard, "run", command)
        cleaned = routing_guard.clean_vm_ha_dhcp_route(
            {"cluster_id": "gate", "node": {"node_id": "a"}, "generation": {"generation_id": "g"}},
            snapshot=SimpleNamespace(data_plane_mode=DataPlaneMode.ACTIVE),
            interface="eth0",
            config_current=lambda: True,
        )
    assert cleaned is release
    assert bool(reads) is release
    assert 0.4 <= now <= 2.05


@pytest.mark.parametrize("mode", ["active", "passive"])
@pytest.mark.parametrize(
    "case",
    [
        "clean",
        "removed",
        "busy",
        "handoff",
        "other-writer",
        "stale-guard",
        "changed-guard",
        "changed-manifest",
        "rule",
        "route",
        "foreign",
        "unknown-lease",
        "multiple",
        "selector",
        "moved",
        "permission",
        "returned",
        "timeout",
    ],
)
def test_exact_renewal_cleanup_under_writer_exclusion(monkeypatch, evidence, mode, case):
    from contextlib import contextmanager

    from nebius_vpngw.agent import routing_guard

    config = {"cluster_id": "gate", "node": {"node_id": "a"}, "generation": {"generation_id": "g"}}
    held = False
    checks = []
    deletions = []

    @contextmanager
    def writer_locks(state, *, deadline):
        nonlocal held
        if case == "busy" or (
            case == "handoff" and deadline < routing_guard.time.monotonic() + 0.4
        ):
            raise RuntimeError("busy")
        held = True
        try:
            yield
        finally:
            held = False

    def authority(_cfg, owner):
        assert held
        assert (owner is snapshot) == (mode == "active")
        checks.append(mode)
        if case == "stale-guard":
            raise RuntimeError("stale")
        if case == "changed-guard" and len(checks) > 1:
            return "blocked"
        return mode

    def command(argv, **kwargs):
        assert held and 0 < kwargs["timeout"] <= 2
        if "rule" in argv:
            return CommandResult(0, "0: lookup 220" if case == "rule" else "0: lookup local")
        if argv[-1] == "all":
            return CommandResult(0, '[{"table":220}]' if case == "route" else "[]")
        if "del" in argv:
            deletions.append(argv)
            if case == "permission":
                return CommandResult(1, "")
            if case != "returned":
                evidence["broad"] = []
            return CommandResult(0, "")
        if argv[0] == "networkctl":
            if case == "timeout":
                raise TimeoutError
            if case == "moved":
                evidence["broad"][0]["metric"] += 1
        return reader(evidence)(*argv)

    if case == "foreign":
        evidence["broad"][0]["protocol"] = "static"
    if case == "multiple":
        evidence["broad"] *= 2
    if case == "removed":
        evidence["broad"] = []
    if case == "unknown-lease":
        evidence["network"]["Addresses"] = []
    if case == "selector":
        evidence["broad"][0]["tos"] = 4
    monkeypatch.setattr("nebius_vpngw.ha_repair.writer_locks", writer_locks)
    monkeypatch.setattr(
        "nebius_vpngw.agent.vm_ha.auto_healing.require_auto_healing_writer_quiescent",
        lambda state: None,
    )
    monkeypatch.setattr(
        "nebius_vpngw.agent.main._vm_ha_writer_inhibition_operation_id",
        lambda **kw: "busy" if case == "other-writer" else None,
    )
    monkeypatch.setattr(routing_guard, "_renewal_mode", authority)
    monkeypatch.setattr(routing_guard, "run", command)
    snapshot = SimpleNamespace(data_plane_mode=DataPlaneMode(mode))
    reobserve = routing_guard.clean_vm_ha_dhcp_route(
        config, snapshot=snapshot, interface="eth0", config_current=lambda: case != "changed-manifest"
    )
    assert not held
    assert reobserve is (case in {"clean", "removed", "handoff"})
    assert [" ".join(args) for args in deletions] == (
        ["ip -4 route del 169.254.0.0/16 table main proto dhcp via 10.0.0.1 dev eth0 src 10.0.0.2 metric 100"]
        if case in {"clean", "handoff", "permission", "returned"}
        else []
    )


@pytest.mark.parametrize(
    "defect",
    [
        "foreign-protocol",
        "foreign-device",
        "foreign-owner",
        "foreign-provider",
        "wrong-gateway",
        "wrong-source",
        "wrong-metric",
        "pending-dhcp",
        "duplicate-broad",
        "multipath-broad",
        "missing-peer",
        "extra-peer",
        "empty-peers",
        "non-apipa",
        "missing-host-route",
        "wrong-host-route",
        "duplicate-host-route",
        "multipath-host-route",
        "missing-link",
        "link-down",
        "wrong-id",
        "wrong-kind",
        "missing-source",
        "diverted-lookup",
        "policy-table",
        "multipath-lookup",
        "lookup-failed",
        "configured-apipa-workload",
        "retained-apipa-workload",
        "invalid-workload",
        "malformed-links",
        "malformed-network",
    ],
)
def test_uncertain_or_unsafe_route_cannot_be_admitted(evidence, defect):
    e = evidence
    if defect == "foreign-protocol":
        e["broad"][0]["protocol"] = "static"
    elif defect == "foreign-device":
        e["broad"][0]["dev"] = "eth1"
    elif defect == "foreign-owner":
        e["network"]["Routes"][0]["ConfigSource"] = "foreign"
    elif defect == "foreign-provider":
        e["network"]["Addresses"][0]["ConfigProvider"] = [10, 0, 0, 9]
    elif defect == "wrong-gateway":
        e["broad"][0]["gateway"] = "10.0.0.9"
    elif defect == "wrong-source":
        e["broad"][0]["prefsrc"] = "10.0.0.9"
    elif defect == "wrong-metric":
        e["broad"][0]["metric"] = 200
    elif defect == "pending-dhcp":
        e["network"]["Routes"][0]["ConfigState"] = "configuring"
    elif defect == "duplicate-broad":
        e["broad"] *= 2
    elif defect == "multipath-broad":
        e["broad"][0]["nexthops"] = []
    elif defect == "missing-peer":
        e["peers"] = ()
    elif defect == "extra-peer":
        e["configured"] |= {"169.254.20.2"}
    elif defect == "empty-peers":
        e["peers"] = ()
        e["configured"] = frozenset()
    elif defect == "non-apipa":
        e["peers"] = (PeerRoute("10.0.0.8", PEER.source, PEER.interface, 1),)
        e["configured"] = frozenset({"10.0.0.8"})
    elif defect == "missing-host-route":
        e["routes"] = []
    elif defect == "wrong-host-route":
        e["routes"][0]["dev"] = "eth0"
    elif defect == "duplicate-host-route":
        e["routes"] *= 2
    elif defect == "multipath-host-route":
        e["routes"][0]["nexthops"] = []
    elif defect == "missing-link":
        e["links"] = []
    elif defect == "link-down":
        e["links"][0]["flags"] = []
    elif defect == "wrong-id":
        e["links"][0]["linkinfo"]["info_data"]["if_id"] = 2
    elif defect == "wrong-kind":
        e["links"][0]["linkinfo"]["info_kind"] = "dummy"
    elif defect == "missing-source":
        e["addresses"][0]["addr_info"] = []
    elif defect == "diverted-lookup":
        e["selected"][0]["dev"] = "eth0"
    elif defect == "policy-table":
        e["selected"][0]["table"] = 100
    elif defect == "multipath-lookup":
        e["selected"][0]["nexthops"] = []
    elif defect == "lookup-failed":
        e["selected"] = RuntimeError("unavailable")
    elif defect == "configured-apipa-workload":
        e["protected"] = ["169.254.128.0/24"]
    elif defect == "retained-apipa-workload":
        e["protected"] = ["169.254.0.0/16"]
    elif defect == "invalid-workload":
        e["protected"] = ["invalid"]
    elif defect == "malformed-links":
        e["links"] = {}
    elif defect == "malformed-network":
        e["network"] = {"Routes": [None]}
    assert not prove(e)


@pytest.mark.parametrize(
    "protected",
    [
        ["0.0.0.0/0"],
        ["0.0.0.0/1", "128.0.0.0/1"],
        ["169.0.0.0/8", "10.20.0.0/24"],
        ["169.254.0.0/15"],
    ],
)
def test_protected_covering_prefix_needs_equivalent_effective_default(evidence, protected):
    # A learned covering prefix is harmless only when the actual FIB still
    # selects the equivalent physical default for otherwise unmatched APIPA.
    evidence["protected"] = protected
    evidence["routes"].append(dict(DHCP_DEFAULT))
    assert prove(evidence)
    assert evidence["calls"][-1][-4:] == ("route", "show", "table", "main")


DHCP_DEFAULT = dict(
    dst="default",
    gateway="10.0.0.1",
    dev="eth0",
    protocol="dhcp",
    prefsrc="10.0.0.2",
    metric=100,
    flags=[],
)


@pytest.fixture
def inside(evidence):
    """A peer that redistributes its other tunnels' link-local /30s."""

    evidence["protected"] = ["10.20.0.0/24", "169.254.30.0/30"]
    evidence["routes"].append(dict(DHCP_DEFAULT))
    return evidence


def test_broad_route_that_duplicates_the_dhcp_default_is_admitted(inside):
    # Rule 2: the preferred default already sends every 169.254 destination
    # without a more specific route to the same next hop.
    assert prove(inside)
    assert inside["calls"][-1][-4:] == ("route", "show", "table", "main")


@pytest.mark.parametrize(
    "defect",
    [
        "no-default",
        "foreign-gateway",
        "foreign-device",
        "foreign-source",
        "missing-source",
        "preferred-tunnel-default",
        "equal-metric-defaults",
        "multipath-default",
        "unreachable-default",
        "invalid-metric",
        "covering-8",
        "covering-15",
        "covering-blackhole",
    ],
)
def test_protected_prefix_inside_the_block_needs_a_redundant_broad_route(inside, defect):
    e = inside
    default = e["routes"][-1]
    if defect == "no-default":
        e["routes"].pop()
    elif defect == "foreign-gateway":
        default["gateway"] = "10.0.0.9"
    elif defect == "foreign-device":
        default["dev"] = "eth1"
    elif defect == "foreign-source":
        default["prefsrc"] = "10.0.0.9"
    elif defect == "missing-source":
        del default["prefsrc"]
    elif defect == "preferred-tunnel-default":
        e["routes"].append(dict(dst="default", dev="xfrm1", protocol="bgp", metric=20, flags=[]))
    elif defect == "equal-metric-defaults":
        e["routes"].append({**default, "gateway": "10.0.0.9"})
    elif defect == "multipath-default":
        default["nexthops"] = []
    elif defect == "unreachable-default":
        e["routes"].append(dict(dst="default", type="unreachable", metric=50, flags=[]))
    elif defect == "invalid-metric":
        default["metric"] = "100"
    elif defect == "covering-8":
        e["routes"].append(dict(dst="169.0.0.0/8", dev="xfrm1", protocol="bgp", flags=[]))
    elif defect == "covering-15":
        e["routes"].append(dict(dst="169.254.0.0/15", gateway="10.0.0.1", dev="eth0", flags=[]))
    elif defect == "covering-blackhole":
        e["routes"].append(dict(dst="128.0.0.0/1", type="blackhole", flags=[]))
    assert not prove(e)
    assert not any("rule" in call for call in e["calls"])


def test_covering_route_outside_the_main_table_is_not_a_lookup_path(inside):
    # Canonical rules only reach local, main and default; table 220 is never
    # consulted, so a covering route there cannot be overridden.
    inside["routes"].append(dict(dst="169.0.0.0/8", dev="xfrm1", table="220", flags=[]))
    assert prove(inside)


@pytest.mark.parametrize("prefix", ["169.254.0.0/15", "128.0.0.0/1", "0.0.0.0/0"])
def test_effective_covering_tunnel_route_rejects_broad_dhcp(evidence, prefix):
    evidence["protected"] = [prefix]
    evidence["routes"].extend(
        [dict(dst=prefix, dev="xfrm1", protocol="bgp", metric=20, flags=[]),
         dict(DHCP_DEFAULT)]
    )
    assert not prove(evidence)


@pytest.mark.parametrize("selector", ["tos", "dsfield"])
@pytest.mark.parametrize("selector_metric", [20, 200])
def test_default_equivalence_rejects_packet_selectors(inside, selector, selector_metric):
    # Even a higher-metric selector-specific route can win for its packet class.
    inside["routes"].append(
        {**DHCP_DEFAULT, selector: "0x10", "metric": selector_metric}
    )
    assert not prove(inside)


def test_tos_specific_default_cannot_hide_generic_tunnel_default(inside):
    inside["routes"][-1].update(tos="0x10", metric=20)
    inside["routes"].append(dict(dst="default", dev="xfrm1", metric=50, flags=[]))
    assert not prove(inside)


@pytest.mark.parametrize("change", ["covering-route", "default", "broad-route", "unavailable", "malformed", "cleanup"])
def test_overlap_proof_rechecks_routing_after_peer_observations(inside, change):
    original_routes = inside["routes"]
    native = reader(inside)

    def changed(*argv):
        if "get" in argv:
            if change == "covering-route":
                inside["routes"] = [*original_routes, dict(dst="169.254.0.0/15", dev="xfrm1")]
            elif change == "default":
                inside["routes"] = [*original_routes[:-1], dict(dst="default", dev="xfrm1")]
            elif change == "broad-route":
                inside["broad"] = [{**inside["broad"][0], "gateway": "10.0.0.9"}]
            elif change == "cleanup":
                inside["broad"] = []
        if argv[-4:] == ("route", "show", "table", "main"):
            if change == "unavailable":
                return CommandResult(1, "")
            if change == "malformed":
                return CommandResult(0, "{}")
        return native(*argv)

    assert harmless_dhcp_route(
        peers=inside["peers"],
        configured_peers=inside["configured"],
        interface="eth0",
        protected_prefixes=inside["protected"],
        routes=original_routes,
        links=inside["links"],
        run=changed,
        ip_command="/usr/sbin/ip",
        networkctl_command="/usr/bin/networkctl",
    ) is (change == "cleanup")


def test_cleanup_race_restores_ordinary_clean_condition(evidence):
    evidence["broad"] = []
    assert prove(evidence)
    assert len(evidence["calls"]) == 1


@pytest.mark.parametrize(
    "case,ready",
    [
        ("active", True),
        ("passive", True),
        ("originating", True),
        ("blocked", False),
        ("static-unmapped", False),
        ("mixed-unmapped", False),
        ("no-peers", False),
        ("table220", False),
        ("underlay", False),
        ("retained-overlap", False),
        ("learned-overlap", False),
        ("unknown-ledger", False),
    ],
)
def test_actual_collector_admits_only_unblocked_bgp_with_all_existing_checks(
    tmp_path, monkeypatch, evidence, case, ready
):
    e = evidence
    native = reader(e)

    def runner(argv, timeout):
        assert 0 < timeout <= 5
        if Path(argv[0]).name == "systemctl":
            return CommandResult(0, "active")
        if Path(argv[0]).name == "sysctl":
            return CommandResult(0, "1")
        if Path(argv[0]).name == "swanctl":
            return CommandResult(0, "")
        if Path(argv[0]).name == "vtysh":
            if argv[-1] == "show bgp summary json":
                return CommandResult(
                    0, json.dumps({"ipv4Unicast": {"peers": {PEER.peer: {"state": "Idle"}}}})
                )
            if argv[-1] == "show bgp ipv4 unicast json":
                return CommandResult(
                    0,
                    json.dumps(
                        {
                            "routes": {"169.254.128.0/24": [{"valid": True, "bestpath": True}]}
                            if case == "learned-overlap"
                            else {}
                        }
                    ),
                )
            return CommandResult(0, "")
        if tuple(argv[1:]) == ("-j", "-4", "route", "show", "table", "all"):
            return CommandResult(0, json.dumps(e["routes"]))
        if tuple(argv[1:]) == ("rule", "show"):
            return CommandResult(0, "220: from all lookup 220" if case == "table220" else "")
        if tuple(argv[1:]) == ("route", "show", "169.254.0.0/16"):
            return CommandResult(0, "169.254.0.0/16 via 10.0.0.1 dev eth0 proto dhcp")
        if "xfrm" in argv and "link" not in argv:
            return CommandResult(0, "[]")
        if "link" in argv:
            return CommandResult(0, json.dumps(e["links"]))
        return native(*argv)

    def protected():
        if case == "unknown-ledger":
            raise RuntimeError("unproven")
        return frozenset({"169.254.0.0/16"} if case == "retained-overlap" else e["protected"])

    runtime = SystemDataPlaneRuntime(
        state_path=tmp_path / "state",
        guard_path=tmp_path / "guard",
        configured_bgp_sessions=() if case in {"static-unmapped", "no-peers"} else (PEER.peer,),
        expected_bgp_policy_digest="a" * 64,
        runner=runner,
        bgp_peer_routes=e["peers"],
        physical_interface="eth0",
        destination_protection=SimpleNamespace(
            protected_prefixes=protected,
            ready=lambda: True,
            policies=(),
            enforced=lambda: SimpleNamespace(read=lambda: {}),
        ),
        underlay_verifier=lambda: case != "underlay",
        static_tunnel_names=("static",) if case in {"static-unmapped", "mixed-unmapped"} else (),
    )
    monkeypatch.setattr(
        runtime,
        "mode",
        lambda: (
            DataPlaneMode(case)
            if case in {"passive", "originating", "blocked"}
            else DataPlaneMode.ACTIVE
        ),
    )
    observed = runtime.observe()
    assert observed.routing_hygiene_ready is ready
    assert observed.protection_ready
    if case in {"blocked", "static-unmapped", "mixed-unmapped", "no-peers"}:
        assert not e["calls"]


def test_proof_commands_share_the_existing_observation_deadline(tmp_path, evidence):
    elapsed = [0.0]
    timeouts = []
    native = reader(evidence)

    def runner(argv, timeout):
        timeouts.append(timeout)
        elapsed[0] += 0.35
        return native(*argv)

    runtime = SystemDataPlaneRuntime(
        state_path=tmp_path / "state",
        guard_path=tmp_path / "guard",
        configured_bgp_sessions=(PEER.peer,),
        expected_bgp_policy_digest="a" * 64,
        runner=runner,
        monotonic_clock=lambda: elapsed[0],
    )
    runtime.observation_deadline = 0.9
    assert not harmless_dhcp_route(
        peers=evidence["peers"],
        configured_peers=evidence["configured"],
        interface="eth0",
        protected_prefixes=evidence["protected"],
        routes=evidence["routes"],
        links=evidence["links"],
        run=runtime._run,
        ip_command=runtime.commands.ip,
        networkctl_command=runtime.commands.networkctl,
    )
    assert timeouts == pytest.approx([0.9, 0.55, 0.2])
    assert not any("get" in call for call in evidence["calls"])


@pytest.mark.parametrize(
    "selector",
    [{"ipproto": "tcp", "dport": 179}, {"uidrange": "100-200"}, {"fwmark": "0x1"}, {"iif": "eth0"}],
)
def test_custom_policy_rules_cannot_hide_bgp_path_diversion(evidence, selector):
    evidence["rules"].insert(1, {"priority": 100, "src": "all", "table": 100, **selector})
    assert not prove(evidence)
    assert not any("get" in call for call in evidence["calls"])


@pytest.mark.parametrize(
    "selected",
    [
        [{"dev": "xfrm1"}],
        [{"dev": "xfrm1", "dst": "169.254.99.2", "from": PEER.source}],
        [{"dev": "xfrm1", "dst": PEER.peer, "from": "169.254.99.1"}],
    ],
)
def test_native_lookup_must_bind_exact_peer_and_source(evidence, selected):
    evidence["selected"] = selected
    assert not prove(evidence)


def test_every_configured_peer_needs_its_own_exact_path(evidence):
    second = PeerRoute("169.254.20.2", "169.254.20.1", "xfrm2", 2)
    evidence["peers"] = (PEER, second)
    evidence["configured"] = frozenset({PEER.peer, second.peer})
    assert not prove(evidence)
    assert any(call[-4:] == ("get", PEER.peer, "from", PEER.source) for call in evidence["calls"])


# Issue #253 lab case (2026-12-03, VM-HA lz-ha pair, BGP-only, one peer that
# advertises a default route). The hourly DHCP T1 renewal re-installed the
# broad route on the active owner; the owner reported
# broad-apipa-route-present and fenced itself (disable-active).
LAB_PEER = PeerRoute("169.254.20.6", "169.254.20.5", "xfrm0", 100)
LAB_BROAD = dict(
    dst="169.254.0.0/16",
    gateway="169.254.169.1",
    dev="eth0",
    protocol="dhcp",
    prefsrc="192.168.255.1",
    metric=100,
    flags=[],
)
LAB_LEARNED = (
    "0.0.0.0/0",
    "10.59.192.0/18",
    "10.170.192.0/18",
    "192.168.0.0/16",
    "192.168.0.0/24",
    "192.168.2.0/24",
    "192.168.3.0/24",
    "192.168.101.0/24",
    "203.0.113.78/32",
)
LAB_LOCAL = frozenset({"192.168.128.0/24", "192.168.148.0/24"})


def lab_runtime(tmp_path, calls, extra_learned=()):
    """Synthetic native evidence for a BGP RIB default and physical FIB default."""

    learned = (*LAB_LEARNED, *extra_learned)
    bgp = dict(gateway=LAB_PEER.peer, dev="xfrm0", protocol="bgp", metric=20, flags=[])
    routes = [
        # zebra keeps the DHCP default (kernel distance 0), so the learned
        # BGP default stays in FRR's RIB and never reaches the kernel.
        dict(
            dst="default",
            gateway="169.254.169.1",
            dev="eth0",
            protocol="dhcp",
            prefsrc="192.168.255.1",
            metric=100,
            flags=[],
        ),
        *(dict(dst=p, **bgp) for p in learned if p != "0.0.0.0/0"),
        dict(
            dst="169.254.20.4/30",
            dev="xfrm0",
            protocol="kernel",
            scope="link",
            prefsrc=LAB_PEER.source,
            flags=[],
        ),
        dict(dst=LAB_PEER.peer, dev="xfrm0", scope="link", flags=[]),
        dict(
            dst="169.254.169.1",
            dev="eth0",
            protocol="dhcp",
            scope="link",
            prefsrc="192.168.255.1",
            metric=100,
            flags=[],
        ),
        dict(LAB_BROAD),  # restored by the T1 renewal
    ]
    owner = dict(
        Family=2,
        Destination=[169, 254, 0, 0],
        DestinationPrefixLength=16,
        Gateway=[169, 254, 169, 1],
        PreferredSource=[192, 168, 255, 1],
        Priority=100,
        Table=254,
        Protocol=16,
        Type=1,
        ConfigSource="DHCPv4",
        ConfigState="configured",
        ConfigProvider=[169, 254, 169, 1],
    )
    native = dict(
        broad=[dict(LAB_BROAD)],
        network=dict(
            Name="eth0",
            Type="ether",
            Routes=[owner],
            Addresses=[
                dict(
                    Family=2,
                    Address=[192, 168, 255, 1],
                    ConfigSource="DHCPv4",
                    ConfigState="configured",
                    ConfigProvider=[169, 254, 169, 1],
                )
            ],
        ),
        rules=[
            {"priority": 0, "src": "all", "table": "local"},
            {"priority": 32766, "src": "all", "table": "main"},
            {"priority": 32767, "src": "all", "table": "default"},
        ],
        addresses=[dict(ifname="xfrm0", addr_info=[dict(family="inet", local=LAB_PEER.source)])],
        selected=[dict(dst=LAB_PEER.peer, dev="xfrm0", **{"from": LAB_PEER.source}, flags=[])],
        calls=calls,
    )
    links = [
        dict(
            ifname="xfrm0", flags=["UP"], linkinfo=dict(info_kind="xfrm", info_data=dict(if_id=100))
        )
    ]
    proof = reader(native)
    rib = {
        "routes": {
            prefix: [{"valid": True, "bestpath": True, "peerId": LAB_PEER.peer}]
            for prefix in learned
        }
    }

    def runner(argv, timeout):
        name = Path(argv[0]).name
        if name == "systemctl":
            return CommandResult(0, "active")
        if name == "sysctl":
            return CommandResult(0, "1")
        if tuple(argv[1:3]) == ("-m", "nebius_vpngw.ipsec_observation"):
            if argv[3:] == ("--configuration",):
                return CommandResult(1, "")  # cold static authority: not needed here
            return CommandResult(0, Inventory.from_events([]).json())
        if name == "vtysh":
            if argv[-1] == "show bgp summary json":
                peers = {LAB_PEER.peer: {"state": "Established", "pfxRcd": len(learned)}}
                return CommandResult(0, json.dumps({"ipv4Unicast": {"peers": peers}}))
            if argv[-1] == "show bgp ipv4 unicast json":
                return CommandResult(0, json.dumps(rib))
            return CommandResult(0, "")
        if tuple(argv[1:]) == ("-j", "-4", "route", "show", "table", "main"):
            calls.append(tuple(argv))
            return CommandResult(0, json.dumps(routes))
        if tuple(argv[1:]) == ("-j", "-4", "route", "show", "table", "all"):
            return CommandResult(0, json.dumps(routes))
        if tuple(argv[1:]) == ("rule", "show"):
            return CommandResult(0, "0:\tfrom all lookup local\n32766:\tfrom all lookup main\n")
        if tuple(argv[1:]) == ("route", "show", "169.254.0.0/16"):
            return CommandResult(
                0,
                "169.254.0.0/16 via 169.254.169.1 dev eth0 proto dhcp src 192.168.255.1 metric 100",
            )
        if "xfrm" in argv and "link" not in argv:
            return CommandResult(0, "[]")
        if "link" in argv:
            return CommandResult(0, json.dumps(links))
        return proof(*argv)

    return SystemDataPlaneRuntime(
        state_path=tmp_path / "state",
        guard_path=tmp_path / "guard",
        configured_bgp_sessions=(LAB_PEER.peer,),
        expected_bgp_policy_digest="a" * 64,
        runner=runner,
        bgp_peer_routes=(LAB_PEER,),
        physical_interface="eth0",
        destination_protection=SimpleNamespace(
            protected_prefixes=lambda: LAB_LOCAL,
            ready=lambda: True,
            policies=(),
            enforced=lambda: SimpleNamespace(read=lambda: {}),
        ),
        underlay_verifier=lambda: True,
    )


@pytest.mark.parametrize("mode", [DataPlaneMode.ACTIVE, DataPlaneMode.PASSIVE])
def test_issue_253_peer_default_route_survives_dhcp_renewal_on_owner_and_standby(
    tmp_path, monkeypatch, mode
):
    calls: list[tuple[str, ...]] = []
    runtime = lab_runtime(tmp_path, calls)
    monkeypatch.setattr(runtime, "mode", lambda: mode)
    observed = runtime.observe()
    assert "0.0.0.0/0" in observed.learned_bgp_prefixes
    assert observed.routing_hygiene_ready
    # The overlap proof refreshes default/covering evidence after peer lookups.
    assert calls[-1][-4:] == ("route", "show", "table", "main")


@pytest.mark.parametrize("mode", [DataPlaneMode.ACTIVE, DataPlaneMode.PASSIVE])
def test_issue_253_redistributed_link_local_prefix_is_admitted_by_the_dhcp_default(
    tmp_path, monkeypatch, mode
):
    calls: list[tuple[str, ...]] = []
    runtime = lab_runtime(tmp_path, calls, extra_learned=("169.254.30.0/30",))
    monkeypatch.setattr(runtime, "mode", lambda: mode)
    observed = runtime.observe()
    assert "169.254.30.0/30" in observed.learned_bgp_prefixes
    assert observed.routing_hygiene_ready
    assert calls[-1][-4:] == ("route", "show", "table", "main")


@pytest.mark.parametrize("mode", [DataPlaneMode.ACTIVE, DataPlaneMode.PASSIVE, DataPlaneMode.ORIGINATING])
@pytest.mark.parametrize("topology", ["static", "mixed", "cold-bgp"])
def test_issue_253_keeps_static_mixed_and_cold_members_strict(tmp_path, monkeypatch, mode, topology):
    calls: list[tuple[str, ...]] = []
    runtime = lab_runtime(tmp_path, calls)
    if topology in {"static", "mixed"}:
        runtime.static_tunnel_names = ("static-tunnel",)
    if topology == "static":
        runtime.configured_bgp_sessions = frozenset()
        runtime.bgp_peer_routes = ()
    runtime.tunnel_cold_passive = topology in {"static", "cold-bgp"}
    monkeypatch.setattr(runtime, "mode", lambda: mode)
    assert not runtime.observe().routing_hygiene_ready
    assert not calls


def test_issue_253_link_local_prefix_under_a_covering_tunnel_route_still_fences(
    tmp_path, monkeypatch
):
    # The broad route would pull 169.254.30.0/30 off the tunnel's 0.0.0.0/1:
    # neither rule holds, so the owner keeps today's fail-closed behavior.
    calls: list[tuple[str, ...]] = []
    runtime = lab_runtime(
        tmp_path,
        calls,
        extra_learned=("169.254.30.0/30", "0.0.0.0/1", "128.0.0.0/1"),
    )
    monkeypatch.setattr(runtime, "mode", lambda: DataPlaneMode.ACTIVE)
    observed = runtime.observe()
    assert not observed.routing_hygiene_ready
    assert not any("rule" in call for call in calls)
