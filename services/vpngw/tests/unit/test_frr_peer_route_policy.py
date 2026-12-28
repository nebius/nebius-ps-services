"""Effective IPv4 peer policy compared on real FRR 10.5 running configuration (#335).

The fixtures are instrumented ``show running-config`` snapshots from the native
Linux fixture gateway, before an override, during it and after failback. The
hostname is replaced; no secret rows were captured.
"""

from __future__ import annotations

import contextlib
import io
from pathlib import Path

import pytest
from tests.ha_fixtures import runtime_ha

from nebius_vpngw.agent.frr_renderer import FRR_CONF, FRRRenderer
from nebius_vpngw.agent.vm_ha.tunnel_runtime import PeerRoutePolicy

SNAPSHOTS = Path(__file__).parent / "fixtures" / "frr_10_5"
PEERS = frozenset({"169.254.1.2", "169.254.2.2"})


def snapshot(name: str) -> str:
    return (SNAPSHOTS / f"{name}.conf").read_text()


def native_gateway(selected: str | None = None) -> dict:
    """The native fixture gateway's BGP connection, as its renderer input."""
    cfg = {
        "vm_ha": runtime_ha("native-fixture", node_id="owner", peer_node_id="standby"),
        "gateway": {"local_prefixes": ["10.200.1.1/32"], "local_asn": 65001},
        "defaults": {"routing": {"bgp": {"hold_time_seconds": 3, "keepalive_seconds": 1}}},
        "connections": [
            {
                "name": "site",
                "routing_mode": "bgp",
                "remote_prefixes": ["10.200.2.1/32"],
                "bgp": {"remote_asn": 65002, "advertise_local_prefixes": True},
                "tunnels": [
                    {
                        "name": name,
                        "ha_role": role,
                        "remote_public_ip": f"192.0.2.{index + 1}",
                        "inner_cidr": f"169.254.{index}.0/30",
                        "inner_local_ip": f"169.254.{index}.1",
                        "inner_remote_ip": f"169.254.{index}.2",
                    }
                    for index, (name, role) in enumerate(
                        (("preferred", "active"), ("backup", "passive")), 1
                    )
                ],
            }
        ],
    }
    if selected is not None:
        cfg["_ha_tunnel_selections"] = {"site": selected}
    return cfg


def rendered(cfg: dict) -> PeerRoutePolicy:
    files: dict[Path, str | None] = {}
    with contextlib.redirect_stdout(io.StringIO()):
        FRRRenderer().render_and_apply(cfg, rendered_files=files)
    content = files[FRR_CONF]
    assert content is not None
    return PeerRoutePolicy.parse(content, PEERS)


def test_real_running_config_matches_rendered_intent_despite_normalization():
    """FRR adds exit lines, moves maximum-prefix and keeps unbound maps."""
    normal = rendered(native_gateway())
    assert PeerRoutePolicy.parse(snapshot("normal"), PEERS) == normal
    # Failback leaves the deny-all map defined but unbound.
    assert "route-map ADVERTISE-NONE deny 10" in snapshot("restored").splitlines()
    assert PeerRoutePolicy.parse(snapshot("restored"), PEERS) == normal
    exclusive = rendered(native_gateway("backup"))
    assert PeerRoutePolicy.parse(snapshot("exclusive"), PEERS) == exclusive
    assert exclusive != normal
    assert (normal.export_med("169.254.1.2"), normal.export_med("169.254.2.2")) == (0, 100)
    assert exclusive.export_med("169.254.1.2") is None


IPV4_BINDING = "  neighbor 169.254.1.2 route-map ADVERTISE-ACTIVE out\n"
BYPASSES = {
    "shutdown": [(" neighbor 169.254.1.2 timers 1 3", " neighbor 169.254.1.2 shutdown")],
    "remote-as": [
        (" neighbor 169.254.1.2 remote-as 65002", " neighbor 169.254.1.2 remote-as 65099")
    ],
    "prefix-list-out": [
        (
            "router bgp 65001\n",
            "ip prefix-list BLOCK seq 5 deny 0.0.0.0/0 le 32\nrouter bgp 65001\n",
        ),
        (
            "  neighbor 169.254.1.2 activate\n",
            "  neighbor 169.254.1.2 activate\n  neighbor 169.254.1.2 prefix-list BLOCK out\n",
        ),
    ],
    "advertised-list": [
        (
            "ip prefix-list ADVERTISE-LOCAL seq 10 permit 10.200.1.1/32\n",
            "ip prefix-list ADVERTISE-LOCAL seq 10 permit 10.200.1.1/32\n"
            "ip prefix-list ADVERTISE-LOCAL seq 20 permit 0.0.0.0/0 le 32\n",
        )
    ],
    "inbound-deny": [
        (
            "ip prefix-list ALLOW-FROM-169-254-1-2 seq 10 permit",
            "ip prefix-list ALLOW-FROM-169-254-1-2 seq 10 deny",
        )
    ],
    "call-deny": [
        (
            "route-map ADVERTISE-ACTIVE permit 10\n",
            "route-map ADVERTISE-ACTIVE permit 10\n call BLOCK\n",
        ),
        ("router bgp 65001\n", "route-map BLOCK deny 10\nexit\n!\nrouter bgp 65001\n"),
    ],
    "ipv6-binding": [
        (IPV4_BINDING, ""),
        (
            " exit-address-family\n",
            " exit-address-family\n !\n address-family ipv6 unicast\n"
            + IPV4_BINDING
            + " exit-address-family\n",
        ),
    ],
    "filter-list": [
        (
            "  neighbor 169.254.1.2 activate\n",
            "  neighbor 169.254.1.2 activate\n  neighbor 169.254.1.2 filter-list BLOCK out\n",
        )
    ],
    "peer-group": [
        (
            " neighbor 169.254.1.2 timers 1 3\n",
            " neighbor 169.254.1.2 timers 1 3\n neighbor 169.254.1.2 peer-group SPARE\n",
        )
    ],
    "router-level-binding": [
        (
            " neighbor 169.254.1.2 timers 1 3\n",
            " neighbor 169.254.1.2 timers 1 3\n"
            " neighbor 169.254.1.2 route-map ADVERTISE-ACTIVE out\n",
        )
    ],
    "deactivated": [("  neighbor 169.254.1.2 activate\n", "")],
    "extra-origination": [
        ("  network 10.200.1.1/32\n", "  network 10.200.1.1/32\n  redistribute connected\n")
    ],
}


def drifted(text: str, edits: list[tuple[str, str]]) -> str:
    for old, new in edits:
        assert old in text, old
        text = text.replace(old, new, 1)
    return text


@pytest.mark.parametrize("edits", BYPASSES.values(), ids=BYPASSES.keys())
def test_real_running_config_bypasses_differ_from_intent(edits):
    text = drifted(snapshot("restored"), edits)
    assert PeerRoutePolicy.parse(text, PEERS) != rendered(native_gateway())


def test_unrelated_unbound_and_other_family_policy_is_tolerated():
    text = drifted(
        snapshot("restored"),
        [
            (
                "router bgp 65001\n",
                "ip prefix-list SPARE seq 5 deny 0.0.0.0/0 le 32\n!\n"
                "route-map SPARE deny 10\n match ip address prefix-list SPARE\nexit\n!\n"
                "router bgp 65001\n",
            ),
            (
                " exit-address-family\nexit\n",
                " exit-address-family\n !\n address-family ipv6 unicast\n"
                "  neighbor 169.254.1.2 activate\n"
                "  neighbor 169.254.1.2 route-map SPARE out\n"
                " exit-address-family\nexit\n!\n"
                "router bgp 65001 vrf blue\n"
                " neighbor 169.254.1.2 remote-as 65002\n"
                " !\n address-family ipv4 unicast\n"
                "  neighbor 169.254.1.2 route-map SPARE out\n"
                " exit-address-family\nexit\n",
            ),
            (
                "  neighbor 169.254.2.2 activate\n",
                "  neighbor 169.254.2.2 activate\n  neighbor 169.254.9.2 prefix-list SPARE out\n",
            ),
        ],
    )
    assert PeerRoutePolicy.parse(text, PEERS) == rendered(native_gateway())
