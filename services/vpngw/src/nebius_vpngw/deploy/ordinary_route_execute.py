"""Bounded execution of reviewed ordinary routes through durable cloud receipts."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ..apply_approval import digest
from ..nebius.vpc import route_is_redistributed
from .ordinary_route_conversion import (
    EMPTIED_SOURCES,
    expected_infrastructure,
    readback_matches,
    resolve,
    retires_emptied_source,
    table_label,
)
from .ordinary_route_ownership import RouteJournal, allocation_id, snapshot
from .replacement_cloud import Cloud, CloudOperationRejected, message_digest

# Submission order. A route deletion that frees a destination for its
# replacement runs at 1. Retirements from a conversion source that no subnet
# uses any more run last, after every subnet attachment has settled.
PRIORITIES = {
    "CreateRouteTableRequest": 0,
    "CreateRouteRequest": 2,
    "DeleteRouteRequest": 3,
    "UpdateSubnetRequest": 4,
}
EMPTIED_SOURCE_PRIORITY = 5


def replaced_routes(plan: dict) -> set[str]:
    """Route ids a reviewed create replaces; their deletes run at priority 1."""
    return {
        record["replaces"]
        for record in plan["requests"].values()
        if record["type"] == "CreateRouteRequest" and record.get("replaces")
    }


def priority(plan: dict, label: str, replacements: set[str]) -> int:
    """The submission priority of ``label`` (``replacements``: ``replaced_routes``)."""
    record = plan["requests"][label]
    if retires_emptied_source(record):
        return EMPTIED_SOURCE_PRIORITY
    if record["type"] == "DeleteRouteRequest" and record["request"]["id"] in replacements:
        return 1
    return PRIORITIES[record["type"]]


def _admit_emptied_retirement(
    journal: RouteJournal, plan: dict, operations: dict, wanted: dict, route: Any
) -> None:
    """Prove, just before submission, that an emptied-source retirement is still exact.

    ``route`` already equals the reviewed ``before`` snapshot, and the caller's
    admission has just proved the observed infrastructure equals the projection
    of every settled effect. Here: every attachment off the source has settled,
    so that projection, and therefore the observed table, has no consumer; the
    route is still vpngw's by its exact ledger binding; the plan lists the
    source in its ``EMPTIED_SOURCES`` option; and the platform did not add it (a
    redistributed route is never vpngw's to retire).
    """
    source = wanted["before"]["parent_id"]
    projected = expected_infrastructure(plan, operations)["tables"].get(source)
    if (
        projected is None
        or projected["subnets"]
        or source not in plan["options"].get(EMPTIED_SOURCES, ())
    ):
        raise RuntimeError("Route table retirement requires a source with no consumer")
    binding = journal.state["bindings"].get(wanted["request"]["id"])
    if (
        binding is None
        or binding["snapshot"] != wanted["before"]
        or binding["instance_index"] != wanted["instance_index"]
        or route_is_redistributed(route)
    ):
        raise RuntimeError("Route retirement requires its exact ledger ownership")


def _platform_routes(observation: dict, table: str) -> set[tuple[str, str]]:
    """(destination, next hop digest) of every redistributed route ``table`` holds now."""
    return {
        (str(route.spec.destination.cidr), message_digest(route.spec.next_hop))
        for route in observation["routes"].get(table, ())
        if route_is_redistributed(route)
    }


def _require_copy_populated(plan: dict, request: Any, observe: Callable[[], dict]) -> None:
    """Attach a subnet to its private copy only once the copy holds the source's platform routes.

    The platform adds the network's redistributed routes to a new table on its
    own, and vpngw never copies them, so a copy may lag behind its source.
    Attaching before it catches up would drop those destinations for the
    subnet. Refused before the submission, with nothing journaled as
    terminal: the next apply resumes and attaches once the copy holds them.
    """
    subnet = str(request.metadata.id)
    record = next(
        (
            item
            for item in plan["requests"].values()
            if item["type"] == "UpdateSubnetRequest"
            and item.get("table_source")
            and item["request"]["metadata"]["id"] == subnet
        ),
        None,
    )
    if record is None:
        return
    source = plan["requests"][table_label(record["table_source"])]["source"]
    observation = observe()
    if not _platform_routes(observation, source) <= _platform_routes(
        observation, str(request.spec.route_table_id)
    ):
        from .recovery import RouteConversionBlocked

        raise RouteConversionBlocked("private-copy-incomplete", executing=True)


# A private-table conversion creates tables and routes the cloud may refuse for
# quota and attaches subnets the identity may not be allowed to update. The
# cloud rejects each of these before it changes anything, so the rejection is
# terminal for that submission but safe to retry once the cause is corrected.
# request type -> (status code, typed cause)
_CONVERSION_REJECTIONS = {
    ("CreateRouteTableRequest", "RESOURCE_EXHAUSTED"): "route-table-quota",
    ("CreateRouteRequest", "RESOURCE_EXHAUSTED"): "route-quota",
    ("UpdateSubnetRequest", "PERMISSION_DENIED"): "subnet-update-permission",
}
# Only these two effects need the owner to opt in: PERMISSION_DENIED is already
# a terminal rejection everywhere, RESOURCE_EXHAUSTED is uncertain elsewhere.
_CONVERSION_TERMINAL = {
    "CreateRouteTableRequest": frozenset({"RESOURCE_EXHAUSTED"}),
    "CreateRouteRequest": frozenset({"RESOURCE_EXHAUSTED"}),
}


def _typed_conversion_rejection(journal: RouteJournal, key: str) -> None:
    """Turn a conversion effect's retryable rejection into its typed cause.

    The effect's first and only submission was rejected for quota or permission:
    nothing was created or attached, so its receipt is dropped (never settled)
    and the next apply, which resumes this exact plan from the journal, submits
    it again. Every effect already settled stays journaled, the private tables
    created so far stay unused, and forwarding is unchanged. Anything else, or
    a rejection that followed an earlier uncertain submission of the same
    effect, is left as the terminal rejection it is: this returns and the
    caller re-raises it.
    """
    from .recovery import RouteConversionBlocked

    operations = journal.state["transaction"]["operations"]
    record = operations.get(key)
    failure = record.get("failure") if record else None
    cause = (
        _CONVERSION_REJECTIONS.get((record["request_type"], failure["code"]))
        if record
        and failure
        and record["status"] == "rejected"
        and failure["kind"] == "request"
        and record.get("submission_count") == 1
        else None
    )
    if cause is None:
        return
    del operations[key]
    journal.save()
    raise RouteConversionBlocked(cause, executing=True) from None


def request_from_record(record: dict) -> Any:
    return resolve(record, {}, {})


def _commit_predecessors(journal: RouteJournal, plan: dict) -> None:
    if plan.get("ha_conversion"):
        journal.state["ha_route_source"] = plan["ha_conversion"]["source_sha256"]
    if "enforced_predecessors_next" not in plan:
        return
    from .enforced_predecessors import committed

    records = committed(plan, journal.state["transaction"]["operations"])
    if records:
        journal.state["enforced_predecessors"] = records
    else:
        journal.state.pop("enforced_predecessors", None)


def _inventory(
    observation: dict,
    plan: dict,
    infrastructure: dict | None = None,
    *,
    copies: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    """Every observed route by id, exact and unambiguous per table.

    ``copies`` are the private tables this transaction created. The platform
    adds redistributed routes to them on its own, so those routes are not
    part of the reviewed inventory: they are left out here, before identity,
    readback and equality checks. Every other route, a redistributed route of
    a table that existed when the plan was reviewed included, is kept and
    compared exactly as before.
    """
    infrastructure = infrastructure if infrastructure is not None else plan["infrastructure"]
    if (
        observation["infrastructure"] != infrastructure
        or {str(k): v for k, v in observation["allocations"].items()} != plan["allocations"]
        or set(observation["routes"]) != set(infrastructure["table_ids"])
    ):
        raise RuntimeError("Approved route infrastructure or gateway authority changed")
    result = {}
    for table, routes in observation["routes"].items():
        destinations = set()
        for route in routes:
            if table in copies and route_is_redistributed(route):
                continue
            item = snapshot(route)
            if (
                item["parent_id"] != table
                or item["id"] in result
                or item["destination"] in destinations
            ):
                raise RuntimeError("Route inventory contains ambiguous identities")
            destinations.add(item["destination"])
            result[item["id"]] = route
    return result


def _admit(
    cloud: Cloud, plan: dict, observe: Callable[[], dict], *, uncertain: bool = False
) -> dict[str, Any]:
    from copy import deepcopy

    observation = observe()
    if plan.get("ha_conversion") is not None:
        from .ha_to_ordinary_routes import verify as verify_ha_conversion

        verify_ha_conversion(plan["ha_conversion"])
    from .enforced_predecessors import verify_restoration

    verify_restoration(cloud.sdk, plan)
    operations = deepcopy(cloud.records)
    # An uncertain subnet CAS may already be visible. It still requires its
    # authoritative receipt; this projection only permits exact replay after
    # the complete destination table and all untouched source routes verify.
    for operation in operations.values():
        if operation["status"] != "settled":
            if not uncertain or operation["status"] in {"rejected", "failed"}:
                raise RuntimeError("Unsettled route operation blocks a new effect")
            if operation["request_type"] == "UpdateSubnetRequest":
                request = resolve(plan["requests"][operation["label"]], plan, operations)
                subnet = observation["subnet_resources"][request.metadata.id]
                if readback_matches(subnet, request):
                    operation["status"] = "settled"
    infrastructure = expected_infrastructure(plan, operations)
    actual = _inventory(
        observation,
        plan,
        infrastructure,
        copies=frozenset(infrastructure["table_ids"])
        - frozenset(plan["infrastructure"]["table_ids"]),
    )
    expected = dict(plan["observed"])
    for operation in operations.values():
        if operation["status"] != "settled":
            if uncertain:
                wanted = plan["requests"][operation["label"]]
                request = resolve(wanted, plan, operations)
                if wanted["type"] == "CreateRouteRequest":
                    matches = [
                        route for route in actual.values() if readback_matches(route, request)
                    ]
                    if len(matches) > 1:
                        raise RuntimeError("Uncertain route creation has ambiguous effects")
                    if matches:
                        item = snapshot(matches[0])
                        expected[item["id"]] = item
                elif wanted["type"] == "DeleteRouteRequest" and request.id not in actual:
                    expected.pop(request.id, None)
            continue
        wanted = plan["requests"][operation["label"]]
        request = resolve(wanted, plan, operations)
        if wanted["type"] == "DeleteRouteRequest":
            expected.pop(request.id, None)
        elif wanted["type"] == "CreateRouteRequest":
            identifier = operation["resource_id"]
            route = actual.get(identifier)
            if route is None or not readback_matches(route, request):
                raise RuntimeError("Created route has no exact independent readback")
            expected[identifier] = snapshot(route)
        elif wanted["type"] == "CreateRouteTableRequest":
            table = observation["table_resources"].get(operation["resource_id"])
            if table is None or not readback_matches(table, request):
                raise RuntimeError("Created route table has no exact independent readback")
        elif wanted["type"] == "UpdateSubnetRequest":
            subnet = observation["subnet_resources"].get(request.metadata.id)
            if subnet is None or not readback_matches(subnet, request):
                raise RuntimeError("Subnet attachment differs from its exact approved request")
    if {identifier: snapshot(route) for identifier, route in actual.items()} != expected:
        raise RuntimeError("Route state changed outside the approved operations")
    return actual


def execute(
    sdk: Any,
    journal: RouteJournal,
    plan: dict,
    *,
    approval: str,
    observe: Callable[[], dict],
    admit_request: Callable[[Any], None] | None = None,
) -> None:
    from nebius.api.nebius.vpc.v1 import (
        RouteServiceClient,
        RouteTableServiceClient,
        SubnetServiceClient,
    )

    previous = journal.snapshot()
    transaction = previous["transaction"] if previous else None
    if (
        transaction is not None
        and transaction["phase"] == "complete"
        and transaction["plan"] == plan
        and transaction["approval"] == approval
    ):
        # Lost final response: independently recheck the terminal receipt without
        # republishing it or creating a second cloud operation namespace.
        assert previous is not None
        journal.state = previous
        _admit(Cloud(sdk, journal), plan, observe)
        return
    if not plan["requests"] and not plan["absent"]:
        # No lock directory, journal publication or cloud mutation for no-op.
        actual = _inventory(observe(), plan)
        if {identifier: snapshot(route) for identifier, route in actual.items()} != plan[
            "observed"
        ]:
            raise RuntimeError("Route state changed after unchanged planning")
        predecessor_change = (
            "enforced_predecessors_next" in plan
            and plan["enforced_predecessors_next"] != journal.enforced_predecessors()
        )
        if predecessor_change or transaction is not None and transaction["phase"] == "pending":
            with journal:
                journal.begin(plan, approval=approval)
                _commit_predecessors(journal, plan)
                journal.state["transaction"]["phase"] = "complete"
                journal.save()
        return
    with journal:
        journal.begin(plan, approval=approval)
        emptied = {
            record["request"]["id"]: record
            for record in plan["requests"].values()
            if retires_emptied_source(record)
        }

        def admit(request: Any) -> None:
            if admit_request is not None:
                admit_request(request)
            if type(request).__name__ == "UpdateSubnetRequest":
                _require_copy_populated(plan, request, observe)
                return
            if type(request).__name__ != "DeleteRouteRequest":
                return
            wanted = emptied.get(str(request.id))
            if wanted is None:
                return
            # Route deletion has no provider precondition, and the caller's
            # admission can take seconds: reprove, at the last moment, that the
            # source has no consumer and the owned route is still exact. A
            # replay whose original request already removed it only settles.
            route = _admit(cloud, plan, observe, uncertain=True).get(wanted["request"]["id"])
            if route is not None:
                if snapshot(route) != wanted["before"]:
                    raise RuntimeError("Route retirement requires its exact current object")
                _admit_emptied_retirement(journal, plan, cloud.records, wanted, route)

        # Only a conversion opts in to typed quota and permission rejections:
        # a plan without one keeps the cloud's own classification.
        conversion = bool(plan.get("conversions"))
        cloud = Cloud(
            sdk,
            journal,
            admit_request=admit,
            terminal_rejections=_CONVERSION_TERMINAL if conversion else None,
        )
        # JSON operation summaries omit unknown protobuf fields. Reconstruct
        # uncertain requests from the full approved template and exact receipts;
        # Cloud still checks the original request hash before replaying its key.
        cloud.restore_request = lambda operation: resolve(
            plan["requests"][operation["label"]], plan, cloud.records
        )
        current = _admit(cloud, plan, observe, uncertain=True)
        # A replayed delete has no provider CAS field. Recheck its exact original
        # object before resubmission; an absent object still needs the receipt.
        for operation in cloud.records.values():
            if (
                operation["status"] == "intent"
                and operation["request_type"] == "DeleteRouteRequest"
            ):
                wanted = plan["requests"][operation["label"]]
                route = current.get(wanted["request"]["id"])
                if route is not None and snapshot(route) != wanted["before"]:
                    raise RuntimeError("Pending route deletion lost its exact ownership proof")
                if route is not None and retires_emptied_source(wanted):
                    _admit_emptied_retirement(journal, plan, cloud.records, wanted, route)
        cloud.settle()
        _admit(cloud, plan, observe)
        service = RouteServiceClient(sdk)
        table_service = RouteTableServiceClient(sdk)
        subnet_service = SubnetServiceClient(sdk)
        # Next-hop and destination fields are immutable in the current VPC API.
        # A reviewed ownership change deletes the old exact route before create.
        replacements = replaced_routes(plan)
        ordered = sorted(plan["requests"], key=lambda key: (priority(plan, key, replacements), key))
        # A verified request already has its settled receipt, exact readback and
        # ledger change saved, and the resume admission above re-proved every
        # settled effect against one fresh observation. Skipping it makes no
        # cloud call, so the next unverified request's own admission is the next
        # observation. Re-admitting each verified request made a resume cost grow
        # with progress until it no longer fit the agent's bounded tick.
        verified = set(journal.state["transaction"]["verified"])
        for label in ordered:
            if label in verified:
                continue
            wanted = plan["requests"][label]
            actual = _admit(cloud, plan, observe)
            key = digest([approval, 0, label])
            operation = cloud.records.get(key)
            request = resolve(wanted, plan, cloud.records)
            if operation is None:
                if wanted["type"] == "DeleteRouteRequest":
                    route = actual.get(request.id)
                    if route is None or snapshot(route) != wanted["before"]:
                        raise RuntimeError("Route retirement requires its exact current object")
                    if wanted.get("covered_by") and not any(
                        current.metadata.parent_id == wanted["before"]["parent_id"]
                        and current.spec.destination.cidr == wanted["covered_by"]
                        and allocation_id(current)
                        == plan["allocations"][str(wanted["instance_index"])]
                        for current in actual.values()
                    ):
                        raise RuntimeError(
                            "Working specifics cannot retire before summary coverage verifies"
                        )
                    if retires_emptied_source(wanted):
                        _admit_emptied_retirement(journal, plan, cloud.records, wanted, route)
                    submit = service.delete
                elif wanted["type"] == "CreateRouteTableRequest":
                    submit = table_service.create
                elif wanted["type"] == "UpdateSubnetRequest":
                    observed_subnet = observe()["subnet_resources"][request.metadata.id]
                    if (
                        observed_subnet.metadata.resource_version
                        != request.metadata.resource_version
                    ):
                        raise RuntimeError("Subnet changed before private-table attachment")
                    submit = subnet_service.update
                else:
                    submit = service.create
                try:
                    cloud.mutate(label, request, submit)
                except CloudOperationRejected:
                    if conversion:
                        _typed_conversion_rejection(journal, key)
                    raise
            actual = _admit(cloud, plan, observe)
            if wanted["type"] == "CreateRouteRequest" and "instance_index" in wanted:
                identifier = cloud.records[key]["resource_id"]
                journal.created(cloud, label, actual[identifier], index=wanted["instance_index"])
            elif wanted["type"] == "DeleteRouteRequest":
                if request.id in actual:
                    raise RuntimeError("Retired route is still present")
                journal.state["bindings"].pop(request.id, None)
            if label not in journal.state["transaction"]["verified"]:
                journal.state["transaction"]["verified"].append(label)
                journal.save()
        actual = _admit(cloud, plan, observe)
        for identifier in plan["absent"]:
            if identifier in actual:
                raise RuntimeError("A retired ledger identity reappeared")
            journal.state["bindings"].pop(identifier, None)
        for identifier in plan["released"]:
            journal.state["bindings"].pop(identifier, None)
        _commit_predecessors(journal, plan)
        journal.state["transaction"]["phase"] = "complete"
        journal.save()
