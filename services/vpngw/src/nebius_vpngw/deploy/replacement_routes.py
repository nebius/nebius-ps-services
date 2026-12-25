"""Ordinary replacement consumes the canonical exact route ownership ledger."""

from __future__ import annotations

from typing import Any

from ..nebius.errors import FailureKind, NebiusIdentityError, failure_kind
from ..nebius.network_requests import copy_route, delete_route, route_via_allocation
from ..nebius.observations import ObservedRoute
from ..nebius.services import CloudServices
from .ordinary_route_conversion import readback_matches
from .ordinary_route_ownership import RouteJournal, allocation_id, owned, snapshot
from .ordinary_route_plan import request_record
from .replacement_cloud import Cloud, route_receipt
from .vm_ha_cloud import (
    VM_HA_EXACT_READ,
)


def inventory(
    services: CloudServices,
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
            result.append(
                {
                    **snapshot(route),
                    "revision": route.resource_version,
                    "ownership": ownership[route.id],
                    "create": request_record(copy_route(route)),
                }
            )
    return tuple(sorted(result, key=lambda item: item["id"]))


def _get(services: CloudServices, identifier: str) -> Any:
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


def admit_replay(cloud: Cloud, approved: tuple[dict, ...]) -> frozenset[str]:
    """Admit route intents for replay; the delete API has no CAS.

    Returns the receipt keys this owner admits. ``Cloud.settle`` replays a
    replacement route intent only for an admitted key, so no other settlement
    can submit one without this check. A deletion is never replayed against a
    changed source object. Every receipt's local owner evidence, including its
    member's route, is checked before the first drift read.
    """
    cloud.require_receipts()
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
    cloud.settle(admitted=admit_replay(cloud, approved))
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
        ledger.replaced(cloud, create, observed, predecessor=item["ownership"])
