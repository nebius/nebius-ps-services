"""Shared connection policy; authority adapters supply the effective selection."""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from typing import Any

try:
    from _vpngw_enforced_routing import (  # type: ignore[import-not-found]
        compile_policies,
        static_destinations,
    )
except ModuleNotFoundError:
    from .enforced_routing import compile_policies, static_destinations


@dataclass(frozen=True)
class TunnelPath:
    name: str
    interface: str
    if_id: int
    preferred: bool
    destinations: frozenset[str]
    peer: str
    outer_pair: tuple[str, str]
    local_selectors: frozenset[str] = frozenset()


@dataclass(frozen=True)
class ConnectionPolicy:
    name: str
    mode: str
    paths: tuple[TunnelPath, ...]
    destinations: frozenset[str]
    unavailable_reason: str | None = None
    enforced_sources: tuple[str, ...] = ()
    enforced_destinations: frozenset[str] = frozenset()
    enforced_table: int = 254
    ingress: str = "eth0"
    ordinary_shared: frozenset[str] = frozenset()

    def table_for(self, destination: str) -> int:
        return self.enforced_table if destination in self.enforced_destinations else 254

    @property
    def ordinary_destinations(self) -> frozenset[str]:
        return (self.destinations - self.enforced_destinations) | self.ordinary_shared

    @property
    def preferred(self) -> str:
        return next((p.name for p in self.paths if p.preferred), self.paths[0].name)

    @property
    def eligible(self) -> bool:
        return self.unavailable_reason is None


def covers(prefixes: frozenset[str], required: frozenset[str]) -> bool:
    available = tuple(ipaddress.IPv4Network(p, strict=False) for p in prefixes)
    return all(
        any(ipaddress.IPv4Network(p, strict=False).subnet_of(n) for n in available)
        for p in required
    )


def connection_policies(cfg: dict[str, Any]) -> tuple[ConnectionPolicy, ...]:
    """Project per-member topology, preserving the canonical enabled-tunnel order."""
    index = 0
    result: list[ConnectionPolicy] = []
    enforced = {policy.connection: policy for policy in compile_policies(cfg)}
    ha = cfg.get("vm_ha") or {}
    ingress = next(
        (
            node["network_interface_name"]
            for node in (ha.get("runtime_binding") or {}).get("nodes", [])
            if node["node_id"] == (ha.get("node") or {}).get("node_id")
        ),
        "eth0",
    )
    for connection in cfg.get("connections", []):
        mode = connection.get("routing_mode") or cfg.get("defaults", {}).get("routing", {}).get(
            "mode", "bgp"
        )
        paths = []
        modes = set()
        for tunnel in connection.get("tunnels", []):
            if tunnel.get("ha_role") == "disable":
                continue
            modes.add(tunnel.get("routing_mode") or mode)
            prefixes = (
                (
                    (tunnel.get("static_routes") or {}).get("remote_prefixes")
                    if mode == "static"
                    else None
                )
                or connection.get("remote_prefixes")
                or (connection.get("bgp") or {}).get("remote_prefixes")
                or []
            )
            if mode == "static":
                prefixes = static_destinations(connection, tunnel)
            elif str(connection["name"]) in enforced:
                prefixes = sorted(
                    set(prefixes) | set(enforced[str(connection["name"])].destinations)
                )
            paths.append(
                TunnelPath(
                    name=tunnel["name"],
                    interface=f"xfrm{index}",
                    if_id=100 + index,
                    preferred=tunnel.get("ha_role", "active") == "active",
                    destinations=frozenset(
                        str(ipaddress.IPv4Network(p, strict=False)) for p in prefixes
                    ),
                    peer=str(
                        (tunnel.get("bgp") or {}).get("remote_ip")
                        or tunnel.get("inner_remote_ip")
                        or ""
                    ),
                    outer_pair=(
                        str(tunnel.get("local_public_ip") or "%any"),
                        str(tunnel.get("remote_public_ip") or ""),
                    ),
                    local_selectors=frozenset(
                        str(ipaddress.ip_network(p, strict=False))
                        for p in ([tunnel["inner_cidr"]] if tunnel.get("inner_cidr") else [])
                        + (cfg.get("gateway", {}).get("local_prefixes") or [])
                        or ["0.0.0.0/0"]
                    ),
                )
            )
            index += 1
        if not paths:
            continue
        required = frozenset(
            str(ipaddress.IPv4Network(p, strict=False))
            for p in connection.get("remote_prefixes") or []
        ).union(*(p.destinations for p in paths))
        enforcement = enforced.get(str(connection["name"]))
        if enforcement:
            required = required.union(enforcement.destinations)
        reason = None
        if modes != {mode}:
            reason = "mixed-tunnel-routing-modes"
        elif len(paths) < 2:
            reason = "no-same-owner-alternative"
        elif not required and mode == "static":
            reason = "destination-coverage-unspecified"
        elif not all(covers(p.destinations, required) for p in paths):
            reason = "unequal-destination-coverage"
        result.append(
            ConnectionPolicy(
                str(connection["name"]),
                mode,
                tuple(paths),
                required,
                reason,
                enforcement.source_subnets if enforcement else (),
                frozenset(enforcement.destinations) if enforcement else frozenset(),
                enforcement.table if enforcement else 254,
                ingress,
                frozenset(enforcement.ordinary_shared) if enforcement else frozenset(),
            )
        )
    checked = []
    for policy in result:
        reason = policy.unavailable_reason
        for other in result:
            if other.name == policy.name:
                continue
            if any(
                ipaddress.IPv4Network(a).overlaps(ipaddress.IPv4Network(b))
                for a in policy.destinations
                for b in other.destinations
            ):
                raise ValueError(
                    "Overlapping destination ownership across connections; put redundant "
                    "tunnels with complete coverage in one connection"
                )
            if policy.mode == "static" and any(
                a.outer_pair == b.outer_pair for a in policy.paths for b in other.paths
            ):
                reason = "potential-shared-ike-sa"
        checked.append(
            ConnectionPolicy(
                policy.name,
                policy.mode,
                policy.paths,
                policy.destinations,
                reason,
                policy.enforced_sources,
                policy.enforced_destinations,
                policy.enforced_table,
                policy.ingress,
                policy.ordinary_shared,
            )
        )
    return tuple(checked)


PREFERENCE_CAPABILITY = "bgp-tunnel-preference-v1"
# Only observations of an already applied policy can use this extra time.
HA_PREFERENCE_VERIFY_SECONDS = 30
PREFERENCE_VERBS = frozenset({"prefer", "reset"})


def preference_candidates(cfg: dict, verb: str, target: str | None) -> list[ConnectionPolicy]:
    """Count every match across a deployment before selecting an ordinary gateway."""
    return [
        policy
        for policy in connection_policies(cfg)
        if policy.eligible
        and policy.mode == "bgp"
        and (
            (verb == "prefer" and any(path.name == target for path in policy.paths))
            or (verb == "reset" and (target is None or target == policy.name))
        )
    ]


def preference_connection(cfg: dict, verb: str, target: str | None) -> ConnectionPolicy:
    """Resolve a named tunnel for set, or an optional connection for reset."""
    choices = preference_candidates(cfg, verb, target)
    if len(choices) != 1:
        raise ValueError(
            "name one eligible BGP tunnel"
            if verb == "prefer"
            else "reset needs one eligible BGP connection, use --connection NAME"
        )
    return choices[0]


def named_bgp_failover(cfg: dict, verb: str, target: str | None) -> bool:
    """Whether the request needs exclusive BGP selection support."""
    return (
        verb == "failover"
        and target is not None
        and any(
            policy.mode == "bgp" and any(path.name == target for path in policy.paths)
            for policy in connection_policies(cfg)
        )
    )


def selections(cfg: dict[str, Any]) -> dict[str, str]:
    """Return only eligible, exact selections; defaults apply only to Static."""
    supplied = cfg.get("_ha_tunnel_selections", {})
    result = {}
    for policy in connection_policies(cfg):
        if not policy.eligible:
            if policy.name in supplied:
                raise ValueError("HA tunnel selection is unavailable for connection")
            continue
        target = supplied.get(policy.name)
        if target is None and policy.mode == "static":
            target = policy.preferred
        if target is not None:
            if target not in {p.name for p in policy.paths}:
                raise ValueError("HA tunnel selection is not a current local path")
            result[policy.name] = target
    if set(supplied) - {p.name for p in connection_policies(cfg)}:
        raise ValueError("HA tunnel selection refers to an unknown connection")
    return result


def tunnel_preferred(cfg: dict[str, Any], connection: dict, tunnel: dict) -> bool:
    name = str(connection.get("name"))
    target = selections(cfg).get(name) or cfg.get("_bgp_preferences", {}).get(name)
    return tunnel.get("name") == target if target else tunnel.get("ha_role", "active") == "active"


def tunnel_exports(cfg: dict[str, Any], connection: dict, tunnel: dict) -> bool:
    target = selections(cfg).get(str(connection.get("name")))
    return target is None or tunnel.get("name") == target
