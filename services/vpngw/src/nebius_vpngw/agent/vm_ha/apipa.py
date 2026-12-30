"""Read-only proof that one DHCP APIPA route cannot divert tunnel peer paths.

The broad route is admitted when either no protected prefix overlaps
169.254.0.0/16, or it duplicates the preferred default
(so it changes no main-table lookup). Both cases also need the DHCP ownership,
canonical policy rules and exact per-peer paths checked below. Only BGP-only VM-HA members use this proof; each peer needs its exact
main-table XFRM /32.
"""

from __future__ import annotations

import ipaddress
import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any, Protocol

APIPA = ipaddress.IPv4Network("169.254.0.0/16")


@dataclass(frozen=True)
class PeerRoute:
    peer: str
    source: str
    interface: str
    if_id: int


class Result(Protocol):
    @property
    def returncode(self) -> int: ...

    @property
    def stdout(self) -> str: ...


def _address(value: Any) -> str:
    return str(ipaddress.IPv4Address(bytes(value) if isinstance(value, list) else value))


def _configured(row: dict[str, Any]) -> bool:
    states = set(str(row.get("ConfigState", "")).split(","))
    return "configured" in states and states <= {"configured", "configuring"}


def _main_unicast(row: dict[str, Any]) -> bool:
    return bool(
        row.get("table", "main") in ("main", 254)
        and row.get("type", "unicast") == "unicast"
        and not row.get("flags")
        and not any(key in row for key in ("nexthops", "nhid", "encap", "via"))
    )


def _destination(row: dict[str, Any]) -> ipaddress.IPv4Network:
    return ipaddress.IPv4Network(str(row.get("dst", "")).replace("default", "0.0.0.0/0"))


def _duplicates_default(routes: list[dict[str, Any]], route: dict[str, Any]) -> bool:
    """True when removing *route* would leave every APIPA lookup unchanged.

    Without the broad route, a destination inside 169.254.0.0/16 that matches no
    more specific route falls to the preferred default, unless a route between
    /1 and /15 covers the block. So the broad route changes nothing when no such
    covering route exists and the single lowest-metric default is a plain
    unicast route with the same gateway, device and source.
    """

    main = [row for row in routes if row.get("table", "main") in ("main", 254)]
    if any(
        0 < _destination(row).prefixlen < APIPA.prefixlen and APIPA.subnet_of(_destination(row))
        for row in main
    ):
        return False
    defaults = [row for row in main if _destination(row).prefixlen == 0]
    # A selector-specific default can win for some packets regardless of its
    # metric relative to the generic default. Do not infer universal equivalence
    # from a single metric comparison when those paths are present.
    if any("tos" in row or "dsfield" in row for row in defaults):
        return False
    metrics = [row.get("metric", 0) for row in defaults]
    if not defaults or not all(type(metric) is int for metric in metrics):
        return False
    preferred = [row for row in defaults if row.get("metric", 0) == min(metrics)]
    return bool(
        len(preferred) == 1
        and _main_unicast(preferred[0])
        and all(preferred[0].get(key) == route[key] for key in ("gateway", "dev", "prefsrc"))
    )


def dhcp_owned(data: Any, route: dict[str, Any], interface: str) -> bool:
    """Match one broad main-table route to the interface's live DHCP lease."""
    if not (
        isinstance(data, dict)
        and data.get("Name") == interface
        and data.get("Type") == "ether"
        and data.get("Kind") in (None, "", "veth")
        and not data.get("MasterInterfaceIndex")
        and _main_unicast(route)
        and _destination(route) == APIPA
        and route.get("dev") == interface
        and route.get("protocol") in ("dhcp", 16)
        and isinstance(route.get("gateway"), str)
        and isinstance(route.get("prefsrc"), str)
        and type(route.get("metric")) is int
    ):
        return False
    owners = [
        row
        for row in data.get("Routes", [])
        if row.get("Family") == 2
        and row.get("DestinationPrefixLength") == 16
        and _address(row.get("Destination")) == str(APIPA.network_address)
        and row.get("Table") == 254
        and row.get("Protocol") == 16
        and row.get("Type") == 1
        and row.get("TOS", 0) == 0
        and row.get("Flags", 0) == 0
        and row.get("ConfigSource") == "DHCPv4"
        and _configured(row)
        and row.get("Priority") == route["metric"]
        and _address(row.get("Gateway")) == route["gateway"]
        and _address(row.get("PreferredSource")) == route["prefsrc"]
    ]
    if len(owners) != 1:
        return False
    provider = _address(owners[0].get("ConfigProvider"))
    return any(
        row.get("Family") == 2
        and row.get("ConfigSource") == "DHCPv4"
        and _configured(row)
        and _address(row.get("Address")) == route["prefsrc"]
        and _address(row.get("ConfigProvider")) == provider
        for row in data.get("Addresses", [])
    )


def harmless_dhcp_route(
    *,
    peers: tuple[PeerRoute, ...],
    configured_peers: frozenset[str],
    interface: str,
    protected_prefixes: Iterable[str],
    routes: Any,
    links: Any,
    run: Callable[..., Result],
    ip_command: str,
    networkctl_command: str,
    owned_rule: Callable[[dict], bool] | None = None,
) -> bool:
    """No effects, grace, inferred ownership, or forced output-interface lookup."""

    def read(*argv: str) -> Any:
        result = run(*argv)
        if result.returncode:
            raise ValueError("native route observation unavailable")
        return json.loads(result.stdout)

    try:
        protected = [ipaddress.IPv4Network(prefix) for prefix in protected_prefixes]
        overlaps = any(prefix.overlaps(APIPA) for prefix in protected)
        if (
            not peers
            or len({peer.peer for peer in peers}) != len(peers)
            or {peer.peer for peer in peers} != configured_peers
            or any(ipaddress.IPv4Address(peer.peer) not in APIPA for peer in peers)
            or not isinstance(routes, list)
            or not all(isinstance(row, dict) for row in routes)
            or not isinstance(links, list)
            or not all(isinstance(row, dict) for row in links)
        ):
            return False
        broad = read(ip_command, "-j", "-4", "route", "show", "table", "main", "exact", str(APIPA))
        if broad == []:
            return True  # Concurrent product cleanup restored the ordinary clean condition.
        if not isinstance(broad, list) or len(broad) != 1 or not isinstance(broad[0], dict):
            return False
        network = read(networkctl_command, "status", "--json=short", "--no-pager", interface)
        if not dhcp_owned(network, broad[0], interface):
            return False
        if overlaps and not _duplicates_default(routes, broad[0]):
            # A protected destination inside the block may be reachable only
            # through a covering route that the broad route would override.
            return False
        # A generic route-get cannot model TCP ports, FRR uid, marks, or other
        # policy selectors. Admit only the canonical RPDB for this exception.
        rules = read(ip_command, "-j", "-4", *(("-details", "-N") if owned_rule else ()), "rule", "show")
        if owned_rule:
            # Exact persisted ownership plus physical ingress means these rules
            # cannot select gateway-local BGP sockets or outer IKE traffic.
            rules = [r for r in rules if not (r.get("iif") == interface and owned_rule(r))]
            rules = [
                {k: v for k, v in r.items() if k != "protocol"}
                if r.get("protocol") in ("kernel", "2", 2)
                else r
                for r in rules
            ]
        rules = [{**r, "table": {"255": "local", "254": "main", "253": "default"}.get(str(r.get("table")), r.get("table"))} for r in rules]
        if rules != [
            {"priority": 0, "src": "all", "table": "local"},
            {"priority": 32766, "src": "all", "table": "main"},
            {"priority": 32767, "src": "all", "table": "default"},
        ]:
            return False
        addresses = read(ip_command, "-j", "-4", "address", "show")
        if not isinstance(addresses, list) or not all(isinstance(row, dict) for row in addresses):
            return False
        for peer in peers:
            matching = [
                row
                for row in routes
                if row.get("table", "main") in ("main", 254) and _destination(row) == ipaddress.IPv4Network(peer.peer + "/32")
            ]
            if not (
                len(matching) == 1
                and _main_unicast(matching[0])
                and matching[0].get("dev") == peer.interface
                and "gateway" not in matching[0]
            ):
                return False
            devices = [row for row in links if row.get("ifname") == peer.interface]
            if len(devices) != 1 or "UP" not in devices[0].get("flags", []):
                return False
            info = devices[0].get("linkinfo", {})
            identity = info.get("info_data", {}).get("if_id")
            identity = int(identity, 0) if isinstance(identity, str) else identity
            if (
                info.get("info_kind") != "xfrm"
                or type(identity) is not int
                or identity != peer.if_id
            ):
                return False
            assigned = [row for row in addresses if row.get("ifname") == peer.interface]
            if len(assigned) != 1 or not any(
                addr.get("family") == "inet" and addr.get("local") == peer.source
                for addr in assigned[0].get("addr_info", [])
            ):
                return False
            selected = read(ip_command, "-j", "-4", "route", "get", peer.peer, "from", peer.source)
            if not (
                isinstance(selected, list)
                and len(selected) == 1
                and isinstance(selected[0], dict)
                and _main_unicast(selected[0])
                and _destination(selected[0]) == ipaddress.IPv4Network(peer.peer + "/32")
                and selected[0].get("from") == peer.source
                and selected[0].get("dev") == peer.interface
                and "gateway" not in selected[0]
            ):
                return False
        if overlaps:
            # The collector's inventory predates the networkd and peer reads.
            # Refresh the broad/default/covering routes at the final boundary;
            # a route learned meanwhile must not inherit the earlier proof.
            current = read(ip_command, "-j", "-4", "route", "show", "table", "main")
            if not isinstance(current, list) or not all(isinstance(row, dict) for row in current):
                return False
            current_broad = [row for row in current if _destination(row) == APIPA]
            if not current_broad:
                return True  # Product cleanup restored the ordinary clean condition.
            if current_broad != broad or not _duplicates_default(current, broad[0]):
                return False
        return True
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, AttributeError):
        return False
