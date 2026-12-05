"""Ordinary replacement consumes the canonical exact route ownership ledger."""

from __future__ import annotations

from typing import Any

from ..nebius.errors import NebiusIdentityError
from ..nebius.mutations import MUTATIONS
from ..nebius.network_requests import copy_route
from ..nebius.vpc import get_route, list_route_tables, list_routes_in
from .ordinary_route_conversion import readback_matches
from .ordinary_route_ownership import RouteJournal, allocation_id, owned, snapshot
from .ordinary_route_plan import request_record
from .replacement_cloud import Cloud, message_digest
from .vm_ha_cloud import (
    VM_HA_EXACT_READ,
    nebius_request_error_code_is,
)


def inventory(
    sdk: Any,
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
    ownership = ledger.inventory()
    try:
        tables = list_route_tables(
            sdk,
            project_id=project,
            page_size=100,
            context="Replacement route table",
            policy=VM_HA_EXACT_READ,
        )
    except NebiusIdentityError as error:
        raise RuntimeError("Replacement route inventory crossed project authority") from error

    result = []
    for table in tables:
        try:
            routes = list_routes_in(
                sdk,
                route_table_id=table.metadata.id,
                page_size=100,
                list_context="Replacement route",
                policy=VM_HA_EXACT_READ,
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
            result.append(
                {
                    **snapshot(route),
                    "revision": route.metadata.resource_version,
                    "ownership": ownership[route.metadata.id],
                    "create": request_record(copy_route(route)),
                }
            )
    return tuple(sorted(result, key=lambda item: item["id"]))


def _get(sdk: Any, identifier: str) -> Any:
    try:
        return get_route(sdk, route_id=identifier, policy=VM_HA_EXACT_READ)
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


def admit_replay(cloud: Cloud, approved: tuple[dict, ...]) -> None:
    """The delete API has no CAS; never replay against a changed source object."""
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
            route = _get(cloud.sdk, identifier)
            if route is not None and not _original(route, item):
                raise RuntimeError("Approved route changed before replacement deletion replay")


def rebind(
    cloud: Cloud, approved: tuple[dict, ...], old: str, new: str, *, verify_only: bool = False
) -> None:

    from .ordinary_route_execute import request_from_record

    service = MUTATIONS["CreateRouteRequest"].service(cloud.sdk)
    ledger = RouteJournal(cloud.journal.project, cloud.journal.gateway)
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
        current = _get(cloud.sdk, item["id"])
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
                MUTATIONS["DeleteRouteRequest"].new_request(id=item["id"]),
                MUTATIONS["DeleteRouteRequest"].bind_service(service),
            )
        if _get(cloud.sdk, item["id"]) is not None:
            raise RuntimeError("Original route remains after approved retirement")
        identifier = cloud.completed(create)
        if identifier is None:
            if verify_only:
                raise RuntimeError("Replacement route creation has no completed receipt")
            identifier = cloud.mutate(
                create, request, MUTATIONS["CreateRouteRequest"].bind_service(service)
            )
        observed = _get(cloud.sdk, identifier)
        if observed is None or not readback_matches(observed, request):
            raise RuntimeError("Replacement route differs from its approved creation request")
        ledger.replaced(cloud, create, observed, predecessor=item["ownership"])
