"""Ordinary replacement consumes the canonical exact route ownership ledger."""

from __future__ import annotations

from typing import Any

from ..nebius.policy import ReadPolicy
from ..nebius.vpc import Scope, get_network, get_route_table, observe_vpc_subnets
from ..nebius_pagination import collect_nebius_pages, nebius_resource_id
from .ordinary_route_conversion import readback_matches
from .ordinary_route_discovery import bound_subnets
from .ordinary_route_ownership import RouteJournal, allocation_id, owned, snapshot
from .ordinary_route_plan import request_record
from .replacement_cloud import Cloud, effect_key, message_digest, single_nic_status
from .vm_ha_cloud import (
    clone_nebius_sdk_message,
    nebius_request_error_code_is,
    vm_ha_request_kwargs,
)


def _table_scope(sdk: Any, project: str, table_id: str) -> dict:
    policy = ReadPolicy(request_kwargs=vm_ha_request_kwargs)
    table = get_route_table(sdk, route_table_id=table_id, policy=policy)
    scope = Scope(project)
    if table.metadata.id != table_id or not scope.owns(table) or not table.spec.network_id:
        raise RuntimeError("Replacement route consumer table is foreign")
    network_id = table.spec.network_id
    network = get_network(sdk, network_id=network_id, policy=policy)
    if network.metadata.id != network_id or not scope.owns(network):
        raise RuntimeError("Replacement route consumer network is foreign")
    observed = observe_vpc_subnets(sdk, network_id=network_id, policy=policy)
    consumers = observed.route_table_consumers(
        table_id, default_route_table_id=network.status.default_route_table_id
    )
    if sorted(consumers) != sorted(table.status.assignment.subnets):
        raise RuntimeError("Replacement route consumers are unsettled")
    return {"network": network_id, "consumers": sorted(consumers)}


def verify_consumers(sdk: Any, project: str, approved: tuple[dict, ...]) -> None:
    """Both effective and explicit subnet assignments must match the frozen plan."""
    checked: dict[str, dict] = {}
    for item in approved:
        table = item["parent_id"]
        if table not in checked:
            checked[table] = _table_scope(sdk, project, table)
        if item["create"].get("table_scope") != checked[table]:
            raise RuntimeError("Replacement route consumers changed or lack approval")


def inventory(
    sdk: Any,
    project: str,
    allocations: set[str],
    *,
    gateway: str,
    journal: RouteJournal | None = None,
) -> tuple[dict, ...]:
    from nebius.api.nebius.common.v1 import ResourceMetadata
    from nebius.api.nebius.vpc import v1 as vpc

    ledger = journal or RouteJournal(project, gateway)
    transaction = ledger.transaction()
    if transaction and transaction["phase"] != "complete":
        raise RuntimeError("Resume ordinary route apply before planning replacement")
    selected = (
        bound_subnets(transaction["intent"]["infrastructure"]) if transaction else frozenset()
    )
    ownership = ledger.inventory()
    tables: Any = collect_nebius_pages(
        lambda token: vpc.RouteTableServiceClient(sdk).list(
            vpc.ListRouteTablesRequest(parent_id=project, page_token=token, page_size=100),
            **vm_ha_request_kwargs(),
        ),
        context="Replacement route table",
        item_identity=nebius_resource_id,
    )

    def collect_routes(table_id: str) -> Any:
        return collect_nebius_pages(
            lambda token: vpc.RouteServiceClient(sdk).list(
                vpc.ListRoutesRequest(parent_id=table_id, page_token=token, page_size=100),
                **vm_ha_request_kwargs(),
            ),
            context="Replacement route",
            item_identity=nebius_resource_id,
        )

    result = []
    for table in tables:
        if table.metadata.parent_id != project:
            raise RuntimeError("Replacement route inventory crossed project authority")
        table_scope = None
        routes = collect_routes(table.metadata.id)
        for route in routes:
            if route.metadata.parent_id != table.metadata.id:
                raise RuntimeError("Replacement route inventory crossed table authority")
            if allocation_id(route) not in allocations:
                continue
            if not owned(route, ownership, project=project, gateway=gateway):
                raise RuntimeError(
                    "An externally owned route depends on the source gateway; its route owner "
                    "must move it before VM replacement. Route names do not grant ownership."
                )
            if set(table.status.assignment.subnets) - selected:
                raise RuntimeError("Cannot rebind routes on a table used by an unselected subnet")
            if table_scope is None:
                table_scope = _table_scope(sdk, project, table.metadata.id)
                if table_scope["consumers"] != sorted(table.status.assignment.subnets):
                    raise RuntimeError("Replacement route consumers changed during inventory")
            result.append(
                {
                    **snapshot(route),
                    "revision": route.metadata.resource_version,
                    "ownership": ownership[route.metadata.id],
                    "create": request_record(
                        vpc.CreateRouteRequest(
                            metadata=ResourceMetadata(
                                parent_id=route.metadata.parent_id,
                                name=route.metadata.name,
                                labels=dict(route.metadata.labels),
                            ),
                            spec=clone_nebius_sdk_message(route.spec),
                        ),
                        table_scope=table_scope,
                    ),
                }
            )
    return tuple(sorted(result, key=lambda item: item["id"]))


def _get(service: Any, identifier: str) -> Any:
    from nebius.api.nebius.vpc.v1 import GetRouteRequest

    try:
        return service.get(GetRouteRequest(id=identifier), **vm_ha_request_kwargs()).wait()
    except Exception as error:
        if nebius_request_error_code_is(error, "NOT_FOUND"):
            return None
        raise


def _original(route: Any, item: dict) -> bool:
    return (
        route is not None
        and snapshot(route) == item["ownership"]["snapshot"]
        and route.metadata.resource_version == item["revision"]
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

    from nebius.api.nebius.vpc.v1 import RouteServiceClient

    from .ordinary_route_ownership import creation_binding

    journal = cloud.journal
    tx = journal.state["transaction"]
    plan = tx["plan"]
    if not plan.get("route_ledger"):
        return
    target = RouteJournal(journal.project, journal.gateway)
    if target.snapshot() is not None:
        return
    state = deepcopy(plan["route_ledger"])
    validate_ledger(journal.project, journal.gateway, state, tuple(plan["routes"]))
    verify_consumers(cloud.sdk, journal.project, tuple(plan["routes"]))
    for item in plan["routes"]:
        (index,) = [
            i
            for i, member in enumerate(plan["members"])
            if item["allocation_id"] in member["primary_allocations"]
        ]
        owner = Cloud(cloud.sdk, journal, member_index=index)
        label = "replace-route-" + item["id"]
        identifier = owner.settled_resource(label)
        if identifier:
            route = _get(RouteServiceClient(cloud.sdk), identifier)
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
        or candidate.spec.boot_disk.existing_disk.id != prepared.get("disk_id")
        or prepared.get("disk_id") != cloud.candidate_boot_receipt()
        or nic.name != member["desired_security_groups"][0]["name"]
        or candidate.spec.network_interfaces[0].subnet_id
        != member["desired_security_groups"][0]["subnet_id"]
        or dict(candidate.metadata.labels)
        not in [cloud.labels(member["logical_name"], role) for role in ("candidate", "committed")]
    ):
        raise RuntimeError("Replacement candidate changed before cutover")
    if tx["plan"]["vm_ha"]:
        return nic.ip_address.allocation_id
    return _verify_primary(cloud, member, candidate)


def admit_submission(cloud: Cloud, key: str, record: dict, request: Any) -> None:
    """Recheck at the transport boundary, including indirect settlement calls."""
    from nebius.api.nebius.vpc.v1 import RouteServiceClient

    from .ordinary_route_execute import request_from_record

    tx = cloud.journal.state["transaction"]
    plan = tx["plan"]
    approved = tuple(plan["routes"])
    label = record["label"]
    index = cloud.member_index
    if key != effect_key(tx["approval"], index, label):
        raise RuntimeError("Replacement effect lacks exact member authority")
    member = plan["members"][index]
    primary = candidate_primary(cloud, member)
    if label == "stop-old":
        if request.id != member["compute_id"]:
            raise RuntimeError("Replacement fence target changed")
        verify_consumers(cloud.sdk, cloud.journal.project, approved)
        return
    deleting = type(request).__name__ == "DeleteRouteRequest"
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
    current = _get(RouteServiceClient(cloud.sdk), item["id"])
    if deleting:
        if (
            request.id != item["id"]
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
        expected = request_from_record(item["create"])
        expected.spec.next_hop.allocation.id = primary
        if message_digest(expected) != message_digest(request):
            raise RuntimeError("Replacement route creation target changed")
    verify_consumers(cloud.sdk, cloud.journal.project, (item,))


def admit_replay(cloud: Cloud, approved: tuple[dict, ...]) -> None:
    """The delete API has no CAS; never replay against a changed source object."""
    from nebius.api.nebius.vpc.v1 import RouteServiceClient

    if any(
        record.get("request_type") in {"CreateRouteRequest", "DeleteRouteRequest"}
        and record["status"] in {"accepted", "intent"}
        for record in cloud.records.values()
    ):
        verify_consumers(cloud.sdk, cloud.journal.project, approved)
    indexed = {item["id"]: item for item in approved}
    for operation in cloud.records.values():
        if (
            operation["status"] == "intent"
            and operation.get("request_type") == "DeleteRouteRequest"
        ):
            identifier = operation["request_metadata"]["id"]
            item = indexed.get(identifier)
            if item is None or operation["label"] != "retire-route-" + identifier:
                raise RuntimeError("Route deletion has no exact replacement authority")
            route = _get(RouteServiceClient(cloud.sdk), identifier)
            if route is not None and not _original(route, item):
                raise RuntimeError("Approved route changed before replacement deletion replay")


def rebind(
    cloud: Cloud, approved: tuple[dict, ...], old: str, new: str, *, verify_only: bool = False
) -> None:
    from nebius.api.nebius.vpc.v1 import DeleteRouteRequest, RouteServiceClient

    from .ordinary_route_execute import request_from_record

    service = RouteServiceClient(cloud.sdk)
    ledger = RouteJournal(cloud.journal.project, cloud.journal.gateway)
    verify_consumers(cloud.sdk, cloud.journal.project, approved)
    admit_replay(cloud, approved)
    cloud.settle()
    for item in approved:
        if item["allocation_id"] != old:
            continue
        retire, create = "retire-route-" + item["id"], "replace-route-" + item["id"]
        request = request_from_record(item["create"])
        if message_digest(request.spec) != item["spec_sha256"]:
            raise RuntimeError("Approved replacement route template changed")
        request.spec.next_hop.allocation.id = new
        current = _get(service, item["id"])
        if cloud.completed(retire) is None:
            if verify_only:
                raise RuntimeError("Replacement route retirement has no completed receipt")
            if (
                not _original(current, item)
                or ledger.inventory().get(item["id"]) != item["ownership"]
            ):
                raise RuntimeError("Approved route changed before replacement cutover")
            cloud.mutate(retire, DeleteRouteRequest(id=item["id"]), service.delete)
        if _get(service, item["id"]) is not None:
            raise RuntimeError("Original route remains after approved retirement")
        identifier = cloud.completed(create)
        if identifier is None:
            if verify_only:
                raise RuntimeError("Replacement route creation has no completed receipt")
            identifier = cloud.mutate(create, request, service.create)
        observed = _get(service, identifier)
        if observed is None or not readback_matches(observed, request):
            raise RuntimeError("Replacement route differs from its approved creation request")
        verify_consumers(cloud.sdk, cloud.journal.project, (item,))
        ledger.replaced(cloud, create, observed, predecessor=item["ownership"])
