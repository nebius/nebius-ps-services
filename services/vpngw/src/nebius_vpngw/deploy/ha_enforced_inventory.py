"""Read-only HA table transition inventory, separate from runtime target admission."""

from __future__ import annotations

import ipaddress
import json
from collections.abc import Collection
from typing import Any, cast

from ..enforced_routing import Policy, prefixes, resolve_sources
from ..nebius.errors import NebiusIdentityError
from ..nebius.policy import ReadPolicy
from ..nebius.vpc import (
    Scope,
    exact_or_none,
    get_route_table,
    list_subnets_on,
    verify_workload_tenants,
)
from ..schema import VMHARouteTarget
from .ha_enforced_tables import TableJournal, freeze
from .route_manager import NebiusSDKRouteBackend, RouteManager
from .vm_ha_cloud import VM_HA_EXACT_READ, vm_ha_request_kwargs
from .vm_ha_lifecycle import VMHALifecycleStatus

# Every page of the subnet listing sends fresh bounded VM-HA request options,
# as the direct SDK listing did.
_SUBNET_READS = ReadPolicy(request_kwargs=vm_ha_request_kwargs)


def _pending(observation) -> tuple[dict | None, tuple[str, ...]]:
    """The observed table plan and the subnets it still has to move, in order.

    A subnet is pending while its current lifecycle target still names the
    plan's source table; a completed (historical audit) plan has none.
    """
    from .ha_enforced_tables import validate_plan

    raw = observation.get("enforced_table_plan")
    if raw is None:
        return None, ()
    plan = json.loads(raw)
    validate_plan(plan)
    current = {
        t.workload_subnet_id: t.route_table_id
        for t in (VMHARouteTarget.model_validate(row) for row in observation["route_targets"])
    }
    return plan, tuple(
        sorted(
            subnet
            for subnet, source in plan["sources"].items()
            if current.get(subnet) == source["table"]
        )
    )


def private_table_creations(observation) -> int:
    """Describe pending table creation without treating historical audit as new work."""
    plan, pending = _pending(observation)
    if plan is None:
        return 0
    return sum(
        row["type"] == "CreateRouteTableRequest" and row["subnet"] in pending
        for row in plan["requests"].values()
    )


def pending_table_plan(observation) -> dict | None:
    """The observed table plan when it still moves a subnet, else ``None``."""
    plan, pending = _pending(observation)
    return plan if pending else None


def _plural(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"


def _vpngw_routes(plan: dict, table: str) -> int:
    """vpngw's routes in source ``table`` at approval, as ``Transition.commit`` records them.

    The VM-HA authority routes of a target bound to ``table`` and the ordinary
    routes the plan supersedes. Retirement after ACTIVE also removes the old
    owner's later BGP routes, which no plan can count.
    """
    from .route_manager import NebiusSDKRouteBackend
    from .vm_ha_routes import ManagedRouteKind

    authority = [
        NebiusSDKRouteBackend._authority_labels(
            cluster_id=plan["cluster"],
            allocation_id=plan["allocation"],
            route_target=target,
            route_kind=kind,
        )
        for target in (VMHARouteTarget.model_validate(row) for row in plan["targets"])
        if target.route_table_id == table
        for kind in ManagedRouteKind
    ]
    rows: dict[str, dict] = {}
    for source in plan["sources"].values():
        if source["table"] == table:
            rows.update(source["routes"])
    owned = {
        identifier
        for identifier, row in rows.items()
        if plan["allocation"] and row["labels"] in authority
    }
    owned |= {
        identifier
        for identifier, row in plan["ordinary_sources"].items()
        if row["parent_id"] == table
    }
    return len(owned)


def source_defaults(client: Any, plan: dict) -> frozenset[str]:
    """The plan's source tables that are the VPC default now (``status.default``).

    Read-only, with the exact reads ``observe`` used to plan them; the plan
    itself does not record which table is the default. A table that comes back
    with another id is not reported as the default.
    """
    defaults = set()
    for table in sorted({source["table"] for source in plan["sources"].values()}):
        actual = exact_or_none(
            get_route_table, client, policy=VM_HA_EXACT_READ, route_table_id=table
        )
        if actual is not None and actual.status.default:
            defaults.add(table)
    return frozenset(defaults)


def conversion_review(
    observation, *, default_tables: Collection[str] | None = None
) -> tuple[str, ...]:
    """Review lines for the pending private-table conversion (read-only).

    One line per subnet still to move: its current table, why that table is
    not isolated, and the routes its private copy receives. Then one line per
    source table: vpngw's routes are retired after activation when no subnet
    uses it after the move, else left in place. Last, the subnet update
    permission the attachments need. Empty when nothing is pending.

    The plan does not record ``status.default``: ``default_tables`` are the
    source tables the caller read as the VPC default (``source_defaults``). A
    source subnet whose spec names no route table follows the VPC default.
    Without ``default_tables``, a plain (non-enforced) plan's target whose
    table has no other consumer converts only because that table is the VPC
    default, so it is described as the default too.
    """
    plan, pending = _pending(observation)
    if plan is None or not pending:
        return ()
    # A plain plan converts an isolated-looking table only for ``status.default``;
    # an enforced one also converts any table whose enforced intent changes.
    enforced_plan = bool(
        plan["desired"]
        or plan["predecessors"]
        or plan["ordinary_predecessors"]
        or plan["ordinary_sources"]
    )

    def is_default(table: str, others: int) -> bool:
        if default_tables is not None:
            return table in default_tables
        return not others and not enforced_plan

    lines = []
    for subnet in pending:
        source = plan["sources"][subnet]
        table = source["table"]
        others = len(set(source["consumers"]) - {subnet})
        spec = plan["requests"]["attach-" + subnet]["request"].get("spec", {})
        # ``freeze`` labels: copy- (an existing route), restore- (a predecessor
        # an enforced destination had replaced) and enforce- (a new enforced route).
        labels = [label for label, row in plan["requests"].items() if row["subnet"] == subnet]
        copied = sum(label.startswith(("copy-", "restore-")) for label in labels)
        enforced = sum(label.startswith("enforce-") for label in labels)
        reasons = []
        if not spec.get("route_table_id") or is_default(table, others):
            reasons.append("the VPC default")
        if others:
            reasons.append("shared with " + _plural(others, "other subnet"))
        why = (
            f"is not isolated ({', '.join(reasons)})"
            if reasons
            else "changes under the enforced routing plan"
        )
        line = (
            f"subnet {subnet}: route table {table} {why}; create a private copy with "
            f"{_plural(copied, 'route')} copied"
        )
        if enforced:
            line += " and " + _plural(enforced, "enforced route") + " added"
        lines.append(line)
    # Every plan source of a table moves off it; its other frozen consumers stay.
    tables: dict[str, set[str]] = {}
    moved: dict[str, set[str]] = {}
    for subnet, source in plan["sources"].items():
        tables.setdefault(source["table"], set()).update(source["consumers"])
        moved.setdefault(source["table"], set()).add(subnet)
    for table in sorted({plan["sources"][subnet]["table"] for subnet in pending}):
        remaining = len(tables[table] - moved[table])
        if remaining:
            lines.append(
                f"route table {table} keeps {_plural(remaining, 'other subnet')}; "
                "vpngw routes there are left in place"
            )
        else:
            lines.append(
                f"retire {_plural(_vpngw_routes(plan, table), 'vpngw-owned route')} from "
                f"route table {table} after activation; no subnet uses it after the move"
            )
    # The attachments run inside the stopped-pair window: a denied one leaves
    # the pair stopped until the permission is granted and apply is rerun. Each
    # attachment updates the subnet in its own project (REQ-048 stage 4b).
    projects: dict[str, list[str]] = {}
    for subnet in pending:
        metadata = plan["requests"]["attach-" + subnet]["request"].get("metadata", {})
        projects.setdefault(metadata.get("parent_id") or plan["project"], []).append(subnet)
    if set(projects) == {plan["project"]}:
        where = f"({', '.join(pending)}) in the gateway project"
    else:
        # The gateway project's subnets first, then each other project by id.
        groups = []
        for project in sorted(projects, key=lambda p: (p != plan["project"], p)):
            name = "the gateway project" if project == plan["project"] else f"project {project}"
            groups.append(f"{', '.join(projects[project])} in {name}")
        where = f"({'; '.join(groups)})"
    lines.append(
        f"the conversion needs permission to update {_plural(len(pending), 'subnet')} "
        f"{where}; grant it before apply, since a "
        "denied update (subnet-update-permission) leaves the gateway pair stopped until "
        "apply is rerun"
    )
    return tuple(lines)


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
    """Plan each managed workload subnet onto its own route table (REQ-048).

    Selected subnets must share the gateway project's tenant. Every listed
    subnet counts as a table consumer. Enforced sources come from the gateway
    project's subnets and selected subnets of other projects. A selected subnet
    on a route table of another project is ``ForeignRouteTable``. A private
    copy is always created in the gateway project; attaching a subnet to it is
    the only write in the subnet's own project. A plain deployment whose tables
    are already isolated gets no plan and no audit, so its observation is
    unchanged.
    """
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
    retained_plan = json.loads(retained) if retained is not None else None
    enforced = bool(
        policies
        or previous.get("desired")
        or previous.get("predecessors")
        or (ordinary or {}).get("enforced_predecessors")
        # A plain conversion reuses the same plan with empty ``desired``.
        or (transaction is not None and transaction["plan"].get("desired"))
        or (retained_plan is not None and retained_plan.get("desired"))
    )
    _, network, _, _ = manager._resolve_gateway_network(client, spec)
    scope = Scope(manager.project_id, spec.additional_workload_project_ids)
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
    if raw_subnets is None:
        raise RuntimeError("HA table inventory crossed exact project and network authority")
    subnets = cast(tuple[Subnet, ...], raw_subnets)
    route_manager = RouteManager(project_id=manager.project_id)
    gateway_name = str(manager._gateway_subnet_settings(spec)["name"])
    # Selection sees every subnet on the VPC, of any project, as plain VM-HA
    # target resolution does (inherited pools are sanitized against all
    # explicit CIDRs).
    selected, _ = route_manager._select_local_prefix_subnets(
        tuple(s for s in subnets if scope.selects_subnet(s)),
        [ipaddress.IPv4Network(p) for p in local_prefixes],
        target_network_id=network,
        gateway_subnet_name=gateway_name,
    )
    verify_workload_tenants(
        client, manager.project_id, (s for s, _ in selected), policy=_SUBNET_READS
    )
    selected_ids = {str(s.metadata.id) for s, _ in selected}
    sources: dict[str, tuple[str, ...]] = {}
    if enforced:
        gateways = [
            str(s.metadata.id) for s in subnets if scope.owns(s) and s.metadata.name == gateway_name
        ]
        if len(gateways) > 1:
            raise RuntimeError("HA enforced gateway subnet identity is ambiguous")
        sources = resolve_sources(
            policies,
            {
                str(s.metadata.id): tuple(str(p) for p in route_manager._effective_subnet_cidrs(s))
                for s in subnets
                if (scope.owns(s) or str(s.metadata.id) in selected_ids)
                and not s.spec.ipv4_private_pools.use_network_pools
            },
            gateway_subnet_id=next(iter(gateways), ""),
        )
    desired: dict[str, list[str]] = {}
    for policy in policies:
        for subnet in sources[policy.connection]:
            desired[subnet] = sorted(set(desired.get(subnet, [])) | set(policy.destinations))
    if not enforced and any(not str(s.status.route_table.id) for s, _ in selected):
        # Plain VM-HA plans nothing here: its own target resolution refuses a
        # selected subnet without an attached table, exactly as before.
        audit = transaction["plan"] if transaction else None
        return {"targets": (), "plan": None, "audit": audit, "sources": sources}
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
    default_tables: set[str] = set()
    backend = NebiusSDKRouteBackend(client)
    for table in sorted({t.route_table_id for t in targets}):
        # None: the table came back with another (or no) id.
        actual = exact_or_none(
            get_route_table, client, policy=VM_HA_EXACT_READ, route_table_id=table
        )
        # Membership is the attached table as reported (status), with no
        # default-table fallback, as the targets above. Every subnet listed on
        # the VPC counts, whatever its project: a table is shared if any
        # subnet uses it.
        assigned = {str(s.metadata.id) for s in subnets if str(s.status.route_table.id) == table}
        if actual is not None and not scope.owns(actual):
            from .recovery import ForeignRouteTable

            raise ForeignRouteTable(
                "A selected workload subnet uses a route table of another project"
            )
        if (
            actual is None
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
        if actual.status.default:
            default_tables.add(table)
        routes[table] = tuple(backend._raw_routes(table))
    plan = None
    if pending is not None or retained_plan is not None:
        if pending is not None:
            saved = pending["plan"]
        else:
            assert retained_plan is not None
            saved = retained_plan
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
            default_tables=frozenset(default_tables),
            isolate_tables=bool(spec.additional_workload_project_ids),
        )
    audit = plan if plan is not None else transaction["plan"] if transaction else None
    return {"targets": targets, "plan": plan, "audit": audit, "sources": sources}
