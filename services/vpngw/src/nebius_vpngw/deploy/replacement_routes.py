"""Ordinary replacement consumes the canonical exact route ownership ledger."""

from __future__ import annotations

from ..nebius.errors import FailureKind, NebiusIdentityError, failure_kind
from ..nebius.network_requests import copy_route, delete_route, route_via_allocation
from ..nebius.observations import ObservedRoute
from ..nebius.prepared import PreparedRequest
from ..nebius.services import VpcAccess
from ..nebius.vpc import Scope
from .ordinary_route_conversion import readback_matches
from .ordinary_route_discovery import bound_subnets
from .ordinary_route_ownership import RouteJournal, allocation_id, owned, snapshot
from .ordinary_route_plan import request_record
from .replacement_cloud import Cloud, effect_key, route_receipt, single_nic_status
from .vm_ha_cloud import VM_HA_EXACT_READ


def _table_scope(services: VpcAccess, project: str, table_id: str) -> dict:
    policy = VM_HA_EXACT_READ
    table = services.vpc.get_route_table(route_table_id=table_id, policy=policy)
    scope = Scope(project)
    if table.id != table_id or not scope.owns(table) or not table.network_id:
        raise RuntimeError("Replacement route consumer table is foreign")
    network_id = table.network_id
    network = services.vpc.get_network(network_id=network_id, policy=policy)
    if network.id != network_id or not scope.owns(network):
        raise RuntimeError("Replacement route consumer network is foreign")
    observed = services.vpc.observe_subnets(network_id=network_id, policy=policy)
    consumers = observed.route_table_consumers(
        table_id, default_route_table_id=network.default_route_table_id
    )
    if sorted(consumers) != sorted(table.assigned_subnet_ids):
        raise RuntimeError("Replacement route consumers are unsettled")
    return {"network": network_id, "consumers": sorted(consumers)}


def verify_consumers(services: VpcAccess, project: str, approved: tuple[dict, ...]) -> None:
    """Both effective and explicit subnet assignments must match the frozen plan."""
    checked: dict[str, dict] = {}
    for item in approved:
        table = item["parent_id"]
        if table not in checked:
            checked[table] = _table_scope(services, project, table)
        if item["create"].get("table_scope") != checked[table]:
            raise RuntimeError("Replacement route consumers changed or lack approval")


def inventory(
    services: VpcAccess,
    project: str,
    allocations: set[str],
    *,
    gateway: str,
    journal: RouteJournal | None = None,
) -> tuple[dict, ...]:

    ledger = journal or RouteJournal(project, gateway)
    transaction = ledger.transaction()
    if transaction and transaction["phase"] != "complete":
        raise RuntimeError("Resume ordinary route apply before planning replacement")
    selected = (
        bound_subnets(transaction["intent"]["infrastructure"]) if transaction else frozenset()
    )
    ownership = ledger.inventory()
    try:
        tables = services.vpc.list_route_tables(
            project_id=project,
            page_size=100,
            context="Replacement route table",
            policy=VM_HA_EXACT_READ,
        )
    except NebiusIdentityError as error:
        raise RuntimeError("Replacement route inventory crossed project authority") from error

    result = []
    for table in tables:
        table_scope = None
        try:
            routes = services.vpc.list_routes_in(
                route_table_id=table.id,
                page_size=100,
                list_context="Replacement route",
                policy=VM_HA_EXACT_READ,
                retain_source=True,
            )
        except NebiusIdentityError as error:
            raise RuntimeError("Replacement route inventory crossed table authority") from error
        for route in routes:
            if allocation_id(route) not in allocations:
                continue
            if not owned(route, ownership, project=project, gateway=gateway):
                raise RuntimeError(
                    "An externally owned route depends on the source gateway; its route owner "
                    "must move it before VM replacement. Route names do not grant ownership."
                )
            if set(table.assigned_subnet_ids) - selected:
                raise RuntimeError("Cannot rebind routes on a table used by an unselected subnet")
            if table_scope is None:
                table_scope = _table_scope(services, project, table.id)
                if table_scope["consumers"] != sorted(table.assigned_subnet_ids):
                    raise RuntimeError("Replacement route consumers changed during inventory")
            result.append(
                {
                    **snapshot(route),
                    "revision": route.resource_version,
                    "ownership": ownership[route.id],
                    "create": request_record(copy_route(route), table_scope=table_scope),
                }
            )
    return tuple(sorted(result, key=lambda item: item["id"]))


def _get(services: VpcAccess, identifier: str) -> ObservedRoute | None:
    try:
        return services.vpc.get_route(route_id=identifier, policy=VM_HA_EXACT_READ)
    except Exception as error:
        if failure_kind(error) is FailureKind.NOT_FOUND:
            return None
        raise


def _original(route: ObservedRoute | None, item: dict) -> bool:
    return (
        route is not None
        and snapshot(route) == item["ownership"]["snapshot"]
        and route.resource_version == item["revision"]
    )


def validate_ledger(project: str, gateway: str, ledger: dict, approved: tuple[dict, ...]) -> None:
    RouteJournal(project, gateway).validate(ledger)
    if (ledger["transaction"] or {}).get("phase") != "complete" or any(
        ledger["bindings"].get(item["id"]) != item["ownership"] for item in approved
    ):
        raise ValueError("Replacement routes lack the exact approved ledger")


def capture_ledger(project: str, gateway: str, approved: tuple[dict, ...]) -> dict | None:
    if not approved:
        return None
    ledger = RouteJournal(project, gateway).snapshot()
    if not ledger:
        raise RuntimeError("Replacement routes require the completed route journal")
    validate_ledger(project, gateway, ledger, approved)
    return ledger


def restore_ledger(cloud: Cloud) -> None:
    """Restore an empty workstation only from the approved ledger and successful creates."""
    from copy import deepcopy

    from .ordinary_route_ownership import creation_binding

    journal = cloud.journal
    tx = journal.state["transaction"]
    plan = tx["plan"]
    if not plan.get("route_ledger"):
        return
    target = RouteJournal(journal.project, journal.gateway)
    if target.snapshot() is not None:
        return
    cloud.require_receipts()
    state = deepcopy(plan["route_ledger"])
    validate_ledger(journal.project, journal.gateway, state, tuple(plan["routes"]))
    verify_consumers(cloud.services, journal.project, tuple(plan["routes"]))
    for item in plan["routes"]:
        (index,) = [
            i
            for i, member in enumerate(plan["members"])
            if item["allocation_id"] in member["primary_allocations"]
        ]
        owner = Cloud(cloud.services, journal, member_index=index)
        label = "replace-route-" + item["id"]
        identifier = owner.settled_resource(label)
        if identifier:
            route = _get(cloud.services, identifier)
            if route is None or identifier in state["bindings"]:
                raise RuntimeError("Cannot recover the replaced route ledger")
            state["bindings"][identifier] = creation_binding(
                owner,
                label,
                route,
                project=journal.project,
                gateway=journal.gateway,
                index=item["ownership"]["instance_index"],
            )
            del state["bindings"][item["id"]]
    with target:
        if target.state["revision"] or target.state["bindings"] or target.state["transaction"]:
            raise RuntimeError("Local route authority appeared during recovery")
        state["revision"] = target.state["revision"]
        target.state = state
        target.save()


def candidate_primary(cloud: Cloud, member: dict) -> str:
    """Neither an intent replay nor a new fence may rely on stale candidate proof."""
    from .replacement_ordinary import _verify_primary
    from .vm_ha_cloud import InstanceCloudState, instance_cloud_state

    tx = cloud.journal.state["transaction"]
    prepared = tx["results"].get(f"{cloud.member_index}:prepare", {})
    identifier = prepared.get("compute_id")
    if not identifier or identifier != cloud.settled_resource("create-candidate"):
        raise RuntimeError("Replacement candidate lacks its Compute receipt")
    candidate = cloud.get_instance(identifier)
    nic = single_nic_status(candidate)
    if (
        instance_cloud_state(candidate) is not InstanceCloudState.RUNNING
        or candidate.boot_disk_id != prepared.get("disk_id")
        or prepared.get("disk_id") != cloud.candidate_boot_receipt()
        or nic.name != member["desired_security_groups"][0]["name"]
        or candidate.interfaces[0].subnet_id != member["desired_security_groups"][0]["subnet_id"]
        or dict(candidate.labels)
        not in [cloud.labels(member["logical_name"], role) for role in ("candidate", "committed")]
    ):
        raise RuntimeError("Replacement candidate changed before cutover")
    if tx["plan"]["vm_ha"]:
        return nic.allocation_id
    return _verify_primary(cloud, member, candidate)


def admit_submission(cloud: Cloud, key: str, record: dict, request: PreparedRequest) -> None:
    """Recheck at the transport boundary, including indirect settlement calls."""
    from .ordinary_route_execute import request_from_record

    tx = cloud.journal.state["transaction"]
    plan = tx["plan"]
    approved = tuple(plan["routes"])
    label = record["label"]
    index = next(
        (
            index
            for index, _ in enumerate(plan["members"])
            if index <= tx["member"] and key == effect_key(tx["approval"], index, label)
        ),
        None,
    )
    if index is None:
        raise RuntimeError("Replacement effect lacks exact member authority")
    if index != cloud.member_index:
        cloud = Cloud(cloud.services, cloud.journal, member_index=index)
    member = plan["members"][index]
    primary = candidate_primary(cloud, member)
    if label == "stop-old":
        if request.resource_id != member["compute_id"]:
            raise RuntimeError("Replacement fence target changed")
        verify_consumers(cloud.services, cloud.journal.project, approved)
        return
    deleting = request.request_type == "DeleteRouteRequest"
    prefix = "retire-route-" if deleting else "replace-route-"
    matches = [
        item
        for item in approved
        if label == prefix + item["id"] and item["allocation_id"] in member["primary_allocations"]
    ]
    if len(matches) != 1:
        raise RuntimeError("Replacement route has no exact authority")
    (item,) = matches
    cloud.require_stopped(member["compute_id"])
    if (
        RouteJournal(cloud.journal.project, cloud.journal.gateway).inventory().get(item["id"])
        != item["ownership"]
    ):
        raise RuntimeError("Replacement route ownership changed before submission")
    current = _get(cloud.services, item["id"])
    if deleting:
        if (
            request.resource_id != item["id"]
            or current is not None
            and not _original(current, item)
            or current is None
            and record.get("submission_count") == 0
        ):
            raise RuntimeError("Approved route changed before replacement deletion replay")
    else:
        receipt = cloud.records.get(
            effect_key(tx["approval"], index, "retire-route-" + item["id"]), {}
        )
        if current is not None or receipt.get("status") != "settled":
            raise RuntimeError("Replacement route retirement has not settled")
        expected = route_via_allocation(request_from_record(item["create"]), primary)
        if expected != request:
            raise RuntimeError("Replacement route creation target changed")
    verify_consumers(cloud.services, cloud.journal.project, (item,))


def admit_replay(cloud: Cloud, approved: tuple[dict, ...]) -> frozenset[str]:
    """Admit route intents for replay; the delete API has no CAS.

    Returns the receipt keys this owner admits. ``Cloud.settle`` replays a
    replacement route intent only for an admitted key, so no other settlement
    can submit one without this check. A deletion is never replayed against a
    changed source object. Every receipt's local owner evidence, including its
    member's route, is checked before the first drift read.
    """
    cloud.require_receipts()
    if any(
        record["status"] in {"intent", "accepted"} and route_receipt(record["label"]) is not None
        for record in cloud.records.values()
    ):
        verify_consumers(cloud.services, cloud.journal.project, approved)
    indexed = {item["id"]: item for item in approved}
    admitted = set()
    for key, operation in cloud.records.items():
        receipt = route_receipt(operation["label"])
        if operation["status"] != "intent" or receipt is None:
            continue
        kind, identifier = receipt
        item = indexed.get(identifier)
        if item is None:
            raise RuntimeError("Route effect has no exact replacement authority")
        if kind == "DeleteRouteRequest":
            if operation.get("request_metadata", {}).get("id") != identifier:
                raise RuntimeError("Route deletion has no exact replacement authority")
            route = _get(cloud.services, identifier)
            if route is not None and not _original(route, item):
                raise RuntimeError("Approved route changed before replacement deletion replay")
        admitted.add(key)
    return frozenset(admitted)


def rebind(
    cloud: Cloud, approved: tuple[dict, ...], old: str, new: str, *, verify_only: bool = False
) -> None:

    from .ordinary_route_execute import request_from_record

    ledger = RouteJournal(cloud.journal.project, cloud.journal.gateway)
    admitted = admit_replay(cloud, approved)
    verify_consumers(cloud.services, cloud.journal.project, approved)
    cloud.settle(admitted=admitted)
    for item in approved:
        if item["allocation_id"] != old:
            continue
        retire, create = "retire-route-" + item["id"], "replace-route-" + item["id"]
        template = request_from_record(item["create"])
        if template.facts.spec_sha256 != item["spec_sha256"]:
            raise RuntimeError("Approved replacement route template changed")
        request = route_via_allocation(template, new)
        current = _get(cloud.services, item["id"])
        if cloud.completed(retire) is None:
            if verify_only:
                raise RuntimeError("Replacement route retirement has no completed receipt")
            if (
                not _original(current, item)
                or ledger.inventory().get(item["id"]) != item["ownership"]
            ):
                raise RuntimeError("Approved route changed before replacement cutover")
            cloud.mutate(
                retire,
                delete_route(item["id"]),
            )
        if _get(cloud.services, item["id"]) is not None:
            raise RuntimeError("Original route remains after approved retirement")
        identifier = cloud.completed(create)
        if identifier is None:
            if verify_only:
                raise RuntimeError("Replacement route creation has no completed receipt")
            identifier = cloud.mutate(create, request)
        observed = _get(cloud.services, identifier)
        if observed is None or not readback_matches(observed, request):
            raise RuntimeError("Replacement route differs from its approved creation request")
        verify_consumers(cloud.services, cloud.journal.project, (item,))
        ledger.replaced(cloud, create, observed, predecessor=item["ownership"])
