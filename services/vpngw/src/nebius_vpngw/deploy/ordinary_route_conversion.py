"""Reviewed private-table copies and exact receipt-bound request resolution.

The source table is never deleted and its unowned routes are never modified.
Copies are fully verified before a subnet CAS can publish the new table.
Generated table IDs are resolved only from this transaction's successful
creation receipts, never from names or labels. A source the plan leaves with
no consumer has its vpngw-owned routes retired after every attachment
(``SOURCE_EMPTIED``); a source that keeps a consumer is only released.
"""

from __future__ import annotations

import ipaddress
from copy import deepcopy

from ..apply_approval import digest
from ..nebius.network_requests import (
    allocation_route,
    copy_route,
    create_table,
    delete_route,
    route_in_table,
    subnet_to_table,
)
from ..nebius.observations import Observed, ObservedRoute
from ..nebius.prepared import PreparedRequest, decode, review
from ..nebius.prepared import readback_matches as prepared_readback_matches
from .ordinary_route_ownership import GATEWAY, MANAGED, labels, snapshot

# The reason of a retirement that removes vpngw's own routes from a conversion
# source every consumer of which this plan moves. Only the reviewed workstation
# executor runs it, after every subnet attachment; the runtime owner refuses
# any route deletion whose reason is not a BGP withdrawal.
SOURCE_EMPTIED = "conversion-source-emptied"
# The plan option that lists the emptied sources a plan retires from. Every plan
# with a ``SOURCE_EMPTIED`` request carries it, and the executor refuses such a
# request without it. A release that predates these retirements compares the
# frozen options exactly and refuses, before any effect, a plan carrying it, so
# it never runs a retirement before the subnet attachments.
EMPTIED_SOURCES = "emptied_sources"


def retires_emptied_source(record: dict) -> bool:
    """True for a request that retires an owned route from an emptied source."""
    return record["type"] == "DeleteRouteRequest" and record.get("reason") == SOURCE_EMPTIED


def slot(table: str) -> str:
    return "@private-table:" + table


def table_label(table: str) -> str:
    return "table-" + digest(table)[:32]


def copy_name(gateway: str, copy_id: str, conversion: dict) -> str:
    """The name of the private table one conversion creates.

    Route table names are unique per project, and vpngw never deletes a table,
    so a subnet copied again must not reuse an earlier copy's name: enforced
    routing that copies the subnet's own earlier copy, ``--swap-route-table``,
    or a conversion after the subnet was moved back to its original table.
    The source table and the exact subnet revision each attachment is bound to
    differ for every conversion (every completed conversion updates the
    subnet). Both are fixed when the plan is reviewed, so the name is the same
    in the dry run, the approved apply and any replay. A name never confers
    authority: the copy is identified by its creation receipt.
    """
    revisions = []
    for subnet, record in sorted(conversion["subnets"].items()):
        revision = record["request"]["metadata"].get("resource_version")
        if not revision:
            raise RuntimeError(
                "Subnet conversion requires an exact optimistic-concurrency revision"
            )
        revisions.append([subnet, str(revision)])
    return "vpngw-private-" + digest([gateway, copy_id, conversion["source"], revisions])[:32]


def emptied_sources(plan: dict, conversions: dict[str, dict]) -> set[str]:
    """Conversion sources this plan leaves with no consumer.

    A source is emptied only when every consumer the observed infrastructure
    records for it (the gateway-project subnets whose effective table it is;
    discovery has already proved the table's own assignment equals them) is a
    subnet this plan moves to a private copy. A swap keeps the detached
    source and its exact creation receipts for rollback and VM replacement.
    """
    if not conversions:
        return set()
    moved: dict[str, set[str]] = {}
    for conversion in conversions.values():
        moved.setdefault(conversion["source"], set()).update(conversion["subnets"])
    # A table without recorded consumers is never proved empty: release it.
    tables = plan["infrastructure"].get("tables", {})
    return {
        source
        for source, subnets in moved.items()
        if source in tables
        and tables[source]["subnets"]
        and set(tables[source]["subnets"]) <= subnets
    }


def convert(
    plan: dict, conversions: dict[str, dict], *, required: bool = True, retire_emptied: bool = True
) -> dict:
    """The reviewed private-table copies and attachments of ``conversions``.

    ``retire_emptied`` False is the selection of a plan reviewed before
    emptied-source retirements existed: every owned route of a source is
    released, whether or not the source keeps a consumer.
    """

    from .ordinary_route_plan import request_record
    from .ordinary_route_policy import Policy

    plan = deepcopy(plan)
    plan["conversions"] = deepcopy(conversions)
    plan["released"] = []
    if not required:
        return plan
    original_requests = deepcopy(plan["requests"])
    original_coverage = deepcopy(plan["coverage"])
    policy = Policy.parse(plan["policy"]) if plan["policy"].get("enforced") else None
    sources = {item["source"] for item in conversions.values()}
    swap = plan.get("options", {}).get("force_copy", False)
    emptied = emptied_sources(plan, conversions) if retire_emptied or swap else set()
    retiring: dict[str, tuple[int, str]] = {}  # route id -> (instance index, source)
    plan["requests"] = {
        key: record
        for key, record in original_requests.items()
        if (
            record["before"]["parent_id"]
            if record["type"] == "DeleteRouteRequest"
            else record["request"]["metadata"]["parent_id"]
        )
        not in sources
    }
    plan["coverage"] = {
        key: item for key, item in original_coverage.items() if item["table"] not in sources
    }
    for copy_id, conversion in sorted(conversions.items()):
        source = conversion["source"]
        target = slot(copy_id)
        mandatory = (
            policy.mandatory(
                tuple(conversion["subnets"]), plan["infrastructure"].get("enforced_sources", {})
            )
            if policy
            else {}
        )
        plan["requests"][table_label(copy_id)] = request_record(
            create_table(
                plan["project"],
                copy_name(plan["gateway"], copy_id, conversion),
                plan["infrastructure"]["network_id"],
                labels={
                    MANAGED: "ordinary-table-v1",
                    GATEWAY: digest([plan["project"], plan["gateway"]])[:32],
                },
            ),
            source=source,
            copy_id=copy_id,
        )
        retired = {
            record["request"]["id"]
            for record in original_requests.values()
            if record["type"] == "DeleteRouteRequest" and record["before"]["parent_id"] == source
        }
        for label, original in original_requests.items():
            if (
                original["type"] == "CreateRouteRequest"
                and original["request"]["metadata"]["parent_id"] == source
                and original["request"]["spec"]["destination"]["cidr"] not in mandatory
            ):
                plan["requests"]["create-" + digest([copy_id, label])[:32]] = {
                    **deepcopy(original),
                    "table_source": copy_id,
                }
        for identifier, original in sorted(conversion["routes"].items()):
            owned = plan["ownership"].get(identifier)
            if owned and source in emptied and not swap:
                # No subnet uses this table once every attachment settles:
                # retire vpngw's own route there after them (``SOURCE_EMPTIED``).
                # The copy inventory never holds a redistributed route.
                retiring[identifier] = (owned["instance_index"], source)
            elif owned and source not in emptied:
                # Relinquish original-table authority only after the complete
                # copy/attachment transaction; never delete from a shared table.
                plan["released"].append(identifier)
            if identifier in retired or identifier in plan.get("ha_conversion", {}).get(
                "routes", {}
            ):
                continue
            destination = original["request"]["spec"]["destination"]["cidr"]
            if destination in mandatory:
                continue  # Exact predecessor is retained in the frozen conversion.
            if any(
                ipaddress.IPv4Network(destination).subnet_of(ipaddress.IPv4Network(p))
                and original["request"]["spec"].get("next_hop", {}).get("allocation", {}).get("id")
                != plan["allocations"].get(str(index))
                for p, index in mandatory.items()
            ):
                raise RuntimeError(
                    "Enforced coverage conflicts with a more-specific predecessor route"
                )
            record = deepcopy(original)
            record["table_source"] = copy_id
            record["copy_of"] = identifier
            if owned:
                record["instance_index"] = owned["instance_index"]
            plan["requests"]["copy-" + digest([copy_id, identifier])[:32]] = record
        for destination, index in mandatory.items():
            allocation = plan["allocations"].get(str(index))
            if not allocation:
                raise RuntimeError("Enforced destination lacks an exact gateway allocation")
            key = digest([copy_id, destination])[:32]
            plan["requests"]["enforce-" + key] = request_record(
                allocation_route(
                    table=source, name="vpngw-" + key, cidr=destination, allocation_id=allocation
                ),
                instance_index=index,
                replaces=None,
                table_source=copy_id,
            )
            plan["coverage"][key] = {
                "table": target,
                "destination": destination,
                "allocation": allocation,
                "kind": "create",
                "route": None,
            }
        for subnet, record in sorted(conversion["subnets"].items()):
            plan["requests"]["attach-" + subnet] = {**deepcopy(record), "table_source": copy_id}
        for key, item in original_coverage.items():
            if item["table"] == source and item["destination"] not in mandatory:
                plan["coverage"][digest([copy_id, key])] = {**item, "table": target}
    if retiring:
        plan.setdefault("options", {})[EMPTIED_SOURCES] = sorted(
            {source for _index, source in retiring.values()}
        )
    for identifier, (index, _) in sorted(retiring.items()):
        before = plan["observed"].get(identifier)
        if before is None:
            raise RuntimeError("Route planning requires complete exact target-table inventories")
        plan["requests"]["emptied-" + identifier] = request_record(
            delete_route(identifier),
            before=deepcopy(before),
            reason=SOURCE_EMPTIED,
            instance_index=index,
            covered_by=None,
        )
    plan["released"] = sorted(set(plan["released"]))
    return plan


def resolve(record: dict, plan: dict, operations: dict) -> PreparedRequest:
    from .ordinary_route_plan import ORDINARY_ROUTE_REQUESTS

    try:
        if record["type"] not in ORDINARY_ROUTE_REQUESTS:
            raise ValueError("Unsupported route request type")
        request = decode(record["type"], record["protobuf"])
        if request.sha256 != record["sha256"] or review(request) != record["request"]:
            raise ValueError("Request representations differ")
    except (KeyError, TypeError, ValueError) as error:
        raise RuntimeError("Approved route request changed") from error
    source = record.get("table_source")
    if source is None:
        return request
    creation = next(
        (item for item in operations.values() if item["label"] == table_label(source)), None
    )
    if creation is None or creation["status"] != "settled" or not creation["resource_id"]:
        raise RuntimeError("Private route table has no successful exact creation receipt")
    target = creation["resource_id"]
    if record["type"] == "CreateRouteRequest":
        if "instance_index" not in record:
            return route_in_table(request, target)
        destination = request.facts.destination
        return route_in_table(
            request,
            target,
            labels=labels(
                plan["project"], plan["gateway"], target, destination, record["instance_index"]
            ),
            name="vpngw-" + digest([target, destination])[:32],
        )
    if record["type"] == "UpdateSubnetRequest":
        return subnet_to_table(request, target)
    raise RuntimeError("Invalid private-table request dependency")


def expected_infrastructure(plan: dict, operations: dict) -> dict:
    """Project only confirmed cloud effects onto the original exact inventory."""
    expected = deepcopy(plan["infrastructure"])
    for operation in sorted(
        operations.values(), key=lambda item: item["request_type"] != "CreateRouteTableRequest"
    ):
        if operation["status"] != "settled":
            continue
        record = plan["requests"][operation["label"]]
        request = resolve(record, plan, operations)
        if record["type"] == "CreateRouteTableRequest":
            identifier = operation["resource_id"]
            expected["table_ids"] = sorted(set(expected["table_ids"]) | {identifier})
            expected["tables"][identifier] = {
                "spec_sha256": request.facts.spec_sha256,
                "default": False,
                "subnets": [],
            }
        elif record["type"] == "UpdateSubnetRequest":
            identifier, target = request.facts.resource_id, request.facts.route_table_id
            original = next(item for item in expected["targets"] if item["subnet_id"] == identifier)
            expected["tables"][original["table_id"]]["subnets"].remove(identifier)
            expected["tables"][target]["subnets"].append(identifier)
            expected["tables"][target]["subnets"].sort()
            original.update(table_id=target, spec_sha256=request.facts.spec_sha256)
    return expected


def readback_matches(resource: Observed, request: PreparedRequest) -> bool:
    return prepared_readback_matches(resource, request)


def copy_inventory(routes: tuple[ObservedRoute, ...]) -> dict:

    from .ordinary_route_plan import request_record

    return {snapshot(route)["id"]: request_record(copy_route(route)) for route in routes}
