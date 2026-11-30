"""Read-only HA table transition inventory, separate from runtime target admission."""

from __future__ import annotations

import ipaddress
import json
from typing import cast

from ..enforced_routing import Policy, prefixes, resolve_sources
from ..nebius.errors import NebiusIdentityError
from ..nebius.policy import ReadPolicy
from ..nebius.vpc import Scope, exact_or_none, get_route_table, list_subnets_on
from ..schema import VMHARouteTarget
from .ha_enforced_tables import TableJournal, freeze
from .route_manager import NebiusSDKRouteBackend, RouteManager
from .vm_ha_cloud import VM_HA_EXACT_READ, vm_ha_request_kwargs
from .vm_ha_lifecycle import VMHALifecycleStatus

# Every page of the subnet listing sends fresh bounded VM-HA request options,
# as the direct SDK listing did.
_SUBNET_READS = ReadPolicy(request_kwargs=vm_ha_request_kwargs)


def private_table_creations(observation) -> int:
    """Describe pending table creation without treating historical audit as new work."""
    from .ha_enforced_tables import validate_plan

    raw = observation.get("enforced_table_plan")
    if raw is None:
        return 0
    plan = json.loads(raw)
    validate_plan(plan)
    current = {
        t.workload_subnet_id: t.route_table_id
        for t in (VMHARouteTarget.model_validate(row) for row in observation["route_targets"])
    }
    return sum(
        row["type"] == "CreateRouteTableRequest"
        and current.get(row["subnet"]) == plan["sources"][row["subnet"]]["table"]
        for row in plan["requests"].values()
    )


def committed_by_table(state) -> dict[str, frozenset[str]]:
    """Resolve committed source-specific intent against current lifecycle targets."""
    from .ha_enforced_tables import validate_plan

    desired = {}
    raw = (
        dict(state.transaction.resource_bindings).get("enforced-route-plan")
        if state.transaction
        else None
    )
    if raw is None:
        return {}
    targets = [VMHARouteTarget.model_validate_json(row) for row in state.route_targets]
    plan = json.loads(raw)
    validate_plan(plan)
    targets_match = {
        (t["project_id"], t["network_id"], t["workload_subnet_id"]) for t in plan["targets"]
    } == {(t.project_id, t.network_id, t.workload_subnet_id) for t in targets}
    if not targets_match:
        adoption_raw = (
            dict(state.transaction.resource_bindings).get("route-scope-adoption")
            if state.transaction
            else None
        )
        if adoption_raw is not None:
            adoption = json.loads(adoption_raw)
            if sorted(str(item) for item in adoption.get("targets", [])) == sorted(
                state.route_targets
            ):
                # The committed plan predates this transaction's explicitly
                # approved route-scope adoption; its policy intent stays
                # authoritative for the subnets it still names.
                targets_match = True
    if (
        plan["project"] != state.project_id
        or plan["gateway"] != state.gateway_name
        or plan["cluster"] != state.cluster_id
        or plan["allocation"] not in {"", state.allocation_id}
        or not targets_match
        or not isinstance(plan["desired"], dict)
        or not set(plan["desired"]) <= {t.workload_subnet_id for t in targets}
    ):
        raise ValueError("Committed HA enforced policy crossed lifecycle authority")
    for subnet, values in plan["desired"].items():
        if not isinstance(values, list) or not values or list(prefixes(values)) != values:
            raise ValueError("Committed HA enforced destinations are not canonical")
        desired[subnet] = frozenset(values)
    return {t.route_table_id: desired.get(t.workload_subnet_id, frozenset()) for t in targets}


def declarations(spec) -> tuple[Policy, ...]:
    manifests = spec.vm_ha.generation.logical_manifests
    return tuple(
        Policy(
            row["connection"],
            prefixes(row["enforced_routing"]["source_subnets"]),
            prefixes(row["enforced_routing"]["destinations"]),
            0,
        )
        for row in [
            *json.loads(manifests.static_routes_json),
            *json.loads(manifests.bgp_policy_json),
        ]
        if row.get("enforced_routing")
    )


def observe(manager, client, spec, local_prefixes, *, allocation: str) -> dict | None:
    from nebius.api.nebius.vpc.v1 import Subnet

    journal = TableJournal(manager.project_id, spec.name)
    saved = journal.snapshot()
    from .ordinary_route_ownership import RouteJournal

    ordinary = RouteJournal(manager.project_id, spec.name).snapshot()
    from ..apply_approval import digest

    if saved is not None and (ordinary or {}).get("ha_route_source") == digest(saved):
        # The ordinary transaction copied and superseded this exact HA history.
        # A subsequent HA conversion starts from its genuine ordinary receipts.
        saved = None
    elif saved is not None:
        ordinary = None
    lifecycle_journal = getattr(manager, "_vm_ha_journal", None)
    if (
        lifecycle_journal is not None
        and lifecycle_journal.state.status is VMHALifecycleStatus.DESTROYED
    ):
        # A destroyed deployment's table journal is history, not authority:
        # reprovision admits only fresh declared intent against the current
        # cloud observation, and the shared allocation is rebound at
        # activation. Retaining the old plan or allocation here is exactly
        # the crossed reprovision authority the lifecycle validator refuses.
        saved = None
        ordinary = None
        allocation = ""
    policies = declarations(spec)
    previous = saved["bindings"] if saved else {}
    transaction = saved.get("transaction") if saved else None
    pending = transaction if transaction and transaction["phase"] != "complete" else None
    lifecycle = getattr(manager, "_vm_ha_journal", None)
    retained = (
        dict(lifecycle.state.transaction.resource_bindings).get("enforced-route-plan")
        if lifecycle is not None
        and lifecycle.state.transaction is not None
        and lifecycle.state.status
        in {VMHALifecycleStatus.PROVISIONING, VMHALifecycleStatus.ACTIVATING}
        else None
    )
    if (
        not policies
        and not previous.get("desired")
        and pending is None
        and retained is None
        and transaction is None
        and not (ordinary or {}).get("enforced_predecessors")
    ):
        return None
    _, network, _, _ = manager._resolve_gateway_network(client, spec)
    scope = Scope(manager.project_id)
    try:
        raw_subnets: tuple | None = list_subnets_on(
            client,
            network_id=network,
            policy=_SUBNET_READS,
            list_context="HA enforced source subnets",
        )
    except NebiusIdentityError:
        # A subnet listed on another network.
        raw_subnets = None
    # Every subnet on the VPC must be in the gateway project (D-a): a VPC
    # shared with another project still fails closed here.
    if raw_subnets is None or not all(scope.owns(s) for s in raw_subnets):
        raise RuntimeError("HA table inventory crossed exact project and network authority")
    subnets = cast(tuple[Subnet, ...], raw_subnets)
    route_manager = RouteManager(project_id=manager.project_id)
    gateway_name = str(manager._gateway_subnet_settings(spec)["name"])
    gateways = [str(s.metadata.id) for s in subnets if s.metadata.name == gateway_name]
    if len(gateways) > 1:
        raise RuntimeError("HA enforced gateway subnet identity is ambiguous")
    sources = resolve_sources(
        policies,
        {
            str(s.metadata.id): tuple(str(p) for p in route_manager._effective_subnet_cidrs(s))
            for s in subnets
            if not s.spec.ipv4_private_pools.use_network_pools
        },
        gateway_subnet_id=next(iter(gateways), ""),
    )
    desired: dict[str, list[str]] = {}
    for policy in policies:
        for subnet in sources[policy.connection]:
            desired[subnet] = sorted(set(desired.get(subnet, [])) | set(policy.destinations))
    selected, _ = route_manager._select_local_prefix_subnets(
        subnets,
        [ipaddress.IPv4Network(p) for p in local_prefixes],
        target_network_id=network,
        gateway_subnet_name=gateway_name,
    )
    targets = tuple(
        sorted(
            (
                VMHARouteTarget(
                    project_id=manager.project_id,
                    network_id=network,
                    workload_subnet_id=str(s.metadata.id),
                    route_table_id=str(s.status.route_table.id),
                )
                for s, _ in selected
            ),
            key=lambda t: t.workload_subnet_id,
        )
    )
    consumers, routes = {}, {}
    backend = NebiusSDKRouteBackend(client)
    for table in sorted({t.route_table_id for t in targets}):
        # None: the table came back with another (or no) id.
        actual = exact_or_none(
            get_route_table, client, policy=VM_HA_EXACT_READ, route_table_id=table
        )
        # Membership is the attached table as reported (status), with no
        # default-table fallback, as the targets above.
        assigned = {str(s.metadata.id) for s in subnets if str(s.status.route_table.id) == table}
        if (
            actual is None
            or not scope.owns(actual)
            or actual.spec.network_id != network
            or set(actual.status.assignment.subnets) != assigned
            or any(
                s.spec.route_table_id and s.spec.route_table_id != table
                for s in subnets
                if str(s.metadata.id) in assigned
            )
        ):
            raise RuntimeError("HA source table membership is not authoritative")
        consumers[table] = assigned
        routes[table] = tuple(backend._raw_routes(table))
    plan = None
    if pending is not None or retained is not None:
        if pending is not None:
            saved = pending["plan"]
        else:
            assert retained is not None
            saved = json.loads(retained)
        targets_drifted = {t["workload_subnet_id"] for t in saved["targets"]} != {
            t.workload_subnet_id for t in targets
        }
        if (
            saved["cluster"] != spec.vm_ha.cluster_id
            or saved["desired"] != desired
            or (targets_drifted and pending is not None)
        ):
            raise RuntimeError("Resume the exact pending HA enforced routing declaration")
        if not targets_drifted:
            plan = saved
        # A retained settled snapshot pins no transition: the workload subnet
        # set legitimately changes through an approved route-scope adoption,
        # so the declaration is re-frozen over the current targets below.
    if plan is None:
        from .vm_ha_routes import LogicalStaticRouteManifest

        plan = freeze(
            project=manager.project_id,
            gateway=spec.name,
            cluster=spec.vm_ha.cluster_id,
            allocation=allocation,
            targets=targets,
            subnets={str(s.metadata.id): s for s in subnets},
            routes=routes,
            consumers=consumers,
            desired=desired,
            previous=previous,
            ordinary=ordinary,
            static_prefixes=LogicalStaticRouteManifest.from_generation(
                spec.vm_ha.generation
            ).prefixes,
        )
    audit = plan if plan is not None else transaction["plan"] if transaction else None
    return {"targets": targets, "plan": plan, "audit": audit, "sources": sources}
