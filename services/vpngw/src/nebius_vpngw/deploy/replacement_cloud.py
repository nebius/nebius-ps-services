"""Exact Nebius mutations for the staged replacement journal.

Resource observations never substitute for settling an accepted operation.
Requests are replayable only with the same request hash and idempotency key.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, Literal, Protocol, overload

from ..nebius import compute_requests
from ..nebius.allocations import create_allocation_request
from ..nebius.errors import FailureKind, NebiusIdentityError, failure_kind, rejection_code
from ..nebius.identities import CloudOperationId, OperationResourceIdentityError
from ..nebius.observations import (
    InterfaceAssignment,
    NetworkInterfaceStatus,
    Observed,
    ObservedAllocation,
    ObservedInstance,
)
from ..nebius.operations import (
    OperationOutcome,
    OperationStatusError,
    accepted_resource_id,
    operation_id,
    operation_outcome,
    terminal_failure_code,
)
from ..nebius.policy import ReadPolicy
from ..nebius.prepared import PreparedRequest, journal_summary, restore_summary
from ..nebius.services import CloudServices
from ..nebius.vpc import Scope
from .replacement import digest
from .vm_ha_cloud import (
    VM_HA_EXACT_READ,
    InstanceCloudState,
    instance_cloud_state,
    vm_ha_request_kwargs,
    wait_vm_ha_operation,
)

# Requests the replacement journal may reconstruct and replay.
REPLAYABLE_REQUESTS = frozenset(
    {
        "StopInstanceRequest",
        "StartInstanceRequest",
        "UpdateInstanceRequest",
        "DeleteInstanceRequest",
        "CreateDiskRequest",
        "DeleteDiskRequest",
        "CreateAllocationRequest",
        "DeleteAllocationRequest",
        "CreateSecurityGroupRequest",
        "DeleteSecurityGroupRequest",
        "CreateSecurityRuleRequest",
        "DeleteSecurityRuleRequest",
        "UpdateRouteRequest",
        "CreateRouteRequest",
        "DeleteRouteRequest",
        "CreateRouteTableRequest",
        "UpdateSubnetRequest",
        "CreateSubnetRequest",
        "UpdatePoolRequest",
        "CreateServiceAccountRequest",
        "CreateGroupRequest",
        "CreateGroupMembershipRequest",
        "CreateAccessPermitRequest",
        "CreateAuthPublicKeyRequest",
    }
)

# The replacement owner's receipt labels and the one request type each approves.
REPLACEMENT_RECEIPT_TYPES = {
    "stop-old": "StopInstanceRequest",
    "create-candidate-boot": "CreateDiskRequest",
    "create-management-allocation": "CreateAllocationRequest",
    "create-candidate-primary": "CreateAllocationRequest",
    "create-candidate": "CreateInstanceRequest",
    "pin-source-public": "UpdateInstanceRequest",
    "detach-public": "UpdateInstanceRequest",
    "attach-public": "UpdateInstanceRequest",
    "mark-source": "UpdateInstanceRequest",
    "rename-source": "UpdateInstanceRequest",
    "rename-candidate": "UpdateInstanceRequest",
    "complete-candidate": "UpdateInstanceRequest",
    "retire-compute": "DeleteInstanceRequest",
    "retire-boot-disk": "DeleteDiskRequest",
    "delete-temporary-allocation": "DeleteAllocationRequest",
}
# Route rebinding labels end with the exact route ID they retire or replace.
REPLACEMENT_ROUTE_RECEIPTS = (
    ("retire-route-", "DeleteRouteRequest"),
    ("replace-route-", "CreateRouteRequest"),
)
# The planned resource each label's request acts on: a field of its member in
# the plan, or of that member's prepare result once recorded.
REPLACEMENT_RECEIPT_TARGETS = {
    "stop-old": ("member", "compute_id"),
    "pin-source-public": ("member", "compute_id"),
    "mark-source": ("member", "compute_id"),
    "detach-public": ("member", "compute_id"),
    "rename-source": ("member", "compute_id"),
    "retire-compute": ("member", "compute_id"),
    "retire-boot-disk": ("member", "disk_id"),
    "attach-public": ("prepare", "compute_id"),
    "rename-candidate": ("prepare", "compute_id"),
    "complete-candidate": ("prepare", "compute_id"),
    "delete-temporary-allocation": ("prepare", "temporary_allocation_id"),
}
# A creation allocates a new resource; its member's prepare result records it.
REPLACEMENT_RECEIPT_RESULTS = {
    "create-candidate": "compute_id",
    "create-candidate-boot": "disk_id",
    "create-management-allocation": "temporary_allocation_id",
}

TRANSACTION_LABEL = "nebius-vpngw-replacement"
LOGICAL_LABEL = "nebius-vpngw-member"
ROLE_LABEL = "nebius-vpngw-resource-role"


class CloudReceiptJournal(Protocol):
    """The receipt interface shared by replacement, routes and repair owners.

    The receipt digest covers request bytes only, and requests of different
    types can share bytes (Stop, Start and disk deletion of one ID). A journal
    owner that settles receipts without a restoration callback also provides
    ``receipt_request_type(key, record)``: the request type its own label
    vocabulary approved for the receipt at ``key``, raising for any label,
    key, scope or member it did not issue. ``None``, or no such method, means
    the owner binds no labels and its receipts settle only through a
    restoration callback.
    """

    project: str
    gateway: str
    state: dict[str, Any]

    def save(self) -> None: ...


class ReceiptTypeError(RuntimeError):
    """A receipt's stored request type is not the one its owner approved."""


def effect_key(approval: str, index: int, label: str, scope: str | None = None) -> str:
    """A new execution may reuse approved intent, but never its request key."""
    return digest([approval, index, label] if scope is None else [approval, scope, index, label])


def route_receipt(label: str) -> tuple[str, str] | None:
    """A replacement route label's request type and the route ID it names."""
    for prefix, kind in REPLACEMENT_ROUTE_RECEIPTS:
        if label.startswith(prefix) and len(label) > len(prefix):
            return kind, label.removeprefix(prefix)
    return None


def summary_target(record: Mapping[str, Any]) -> str | None:
    """The existing resource a receipt's recorded request acts on, if any.

    A request names its resource either as its own ``id`` (stop, start and
    deletion) or as its ``metadata.id`` (an update), never both. A creation
    names no resource of its own; Compute creation records no summary. A
    summary naming two targets, or a target that is not a string, is refused
    before any comparison.
    """
    metadata = record.get("request_metadata")
    if not isinstance(metadata, Mapping):
        return None
    nested = metadata.get("metadata")
    if nested is not None and not isinstance(nested, Mapping):
        raise ReceiptTypeError("Cloud receipt request summary is malformed")
    named = []
    if "id" in metadata:
        named.append(metadata["id"])
    if nested is not None and "id" in nested:
        named.append(nested["id"])
    if len(named) > 1:
        raise ReceiptTypeError("Cloud receipt request names more than one resource")
    if not named:
        return None
    if not isinstance(named[0], str):
        raise ReceiptTypeError("Cloud receipt request names a malformed resource")
    return named[0] or None


def _member_identities(transaction: Mapping[str, Any], index: int) -> set[str]:
    """Resource IDs the plan and the prepare result record for one member."""
    member = transaction["plan"]["members"][index]
    prepared = transaction["results"].get(f"{index}:prepare", {})
    identities = {member["compute_id"], member["disk_id"]}
    for field in REPLACEMENT_RECEIPT_RESULTS.values():
        identities.add(prepared.get(field))
    identities.discard(None)
    identities.discard("")
    return identities


def _route_receipt_type(
    transaction: Mapping[str, Any], index: int, record: Mapping[str, Any], route: tuple[str, str]
) -> str:
    """A route receipt binds one approved route owned by its key's member.

    Inventory approves a route through its exact ownership snapshot, and the
    member's rebinding acts only on routes via that member's primary
    allocation. A route of another member, of no member or of several grants
    nothing, wherever the receipt is replayed or settled.
    """
    approved, identifier = route
    items = [item for item in transaction["plan"]["routes"] if item["id"] == identifier]
    if len(items) != 1:
        raise ReceiptTypeError("Replacement route receipt names no single approved route")
    item = items[0]
    ownership = item["ownership"]["snapshot"]
    if ownership["id"] != identifier or ownership["allocation_id"] != item["allocation_id"]:
        raise ReceiptTypeError("Replacement route receipt names no single approved route")
    owners = []
    for candidate, member in enumerate(transaction["plan"]["members"]):
        if item["allocation_id"] in member["primary_allocations"]:
            owners.append(candidate)
    if owners != [index]:
        raise ReceiptTypeError("Replacement route receipt names another member's route")
    if approved == "DeleteRouteRequest":
        named = summary_target(record) == identifier and (
            record["status"] != "settled" or record.get("resource_id") == identifier
        )
    else:
        # The copy keeps the original route's table and name.
        metadata = record.get("request_metadata")
        created = metadata.get("metadata") if isinstance(metadata, Mapping) else None
        named = (
            isinstance(created, Mapping)
            and created.get("parent_id") == item["parent_id"]
            and created.get("name") == item["name"]
        )
    if not named:
        raise ReceiptTypeError("Replacement route receipt names another route")
    return approved


def replacement_receipt_type(
    transaction: Mapping[str, Any], key: str, record: Mapping[str, Any]
) -> str:
    """The request a replacement receipt approved, from the owner's own evidence.

    The key must be this approval's key for the label and one planned member
    whose replacement has started: an earlier member's receipt is accepted. The
    receipt must name that member's resources wherever the plan, its prepare
    result or the label records them, and never a resource another member's
    plan or prepare result records, so a receipt moved to another member's key
    grants that member nothing. Compute creation records no request summary;
    only its settled result is compared.
    """
    label = record["label"]
    route = route_receipt(label)
    approved = route[0] if route else REPLACEMENT_RECEIPT_TYPES.get(label)
    if approved is None:
        raise ReceiptTypeError("Replacement receipt label has no approved request")
    members = transaction["plan"]["members"]
    index = None
    for candidate in range(len(members)):
        if key == effect_key(transaction["approval"], candidate, label):
            index = candidate
            break
    if index is None:
        raise ReceiptTypeError("Replacement receipt key does not bind its label and member")
    if index > transaction["member"]:
        raise ReceiptTypeError("Replacement receipt belongs to a member not yet replaced")
    if route is not None:
        return _route_receipt_type(transaction, index, record, route)
    member = members[index]
    prepared = transaction["results"].get(f"{index}:prepare", {})
    requested = summary_target(record)
    reported = record.get("resource_id")
    if reported is not None and not isinstance(reported, str):
        raise ReceiptTypeError("Cloud receipt names a malformed resource")
    foreign: set[str] = set()
    for other in range(len(members)):
        if other != index:
            foreign |= _member_identities(transaction, other)
    if requested in foreign or (record["status"] == "settled" and reported in foreign):
        raise ReceiptTypeError("Replacement receipt names another member's resource")
    if label in REPLACEMENT_RECEIPT_TARGETS:
        source, field = REPLACEMENT_RECEIPT_TARGETS[label]
        expected = (member if source == "member" else prepared).get(field)
        if expected and (
            requested != expected
            or record["status"] == "settled"
            and record.get("resource_id") != expected
        ):
            raise ReceiptTypeError("Replacement receipt names another member's resource")
        return approved
    if label == "create-candidate-primary":
        if transaction["plan"]["vm_ha"]:
            raise ReceiptTypeError("HA replacement has no static candidate primary receipt")
        nic = member["desired_security_groups"][0]
        expected = create_allocation_request(
            transaction["plan"]["project_id"],
            member["candidate_name"] + "-primary",
            nic["subnet_id"],
            public=False,
            labels={
                TRANSACTION_LABEL: transaction["plan"]["operation_id"],
                LOGICAL_LABEL: member["logical_name"],
                ROLE_LABEL: "candidate-primary",
            },
        )
        active = transaction["results"].get(f"{index}:activate", {})
        if (
            record["request_sha256"] != expected.sha256
            or record.get("request_metadata")
            != journal_summary(expected).record_fields()["request_metadata"]
            or active
            and active.get("primary_allocation_id") != reported
        ):
            raise ReceiptTypeError("Replacement primary receipt differs from its approved member")
        return approved
    # A creation: its labels name the member, and its result is the member's.
    expected = prepared.get(REPLACEMENT_RECEIPT_RESULTS[label])
    if expected and record["status"] == "settled" and record.get("resource_id") != expected:
        raise ReceiptTypeError("Replacement creation receipt differs from its member's result")
    metadata = record.get("request_metadata")
    if isinstance(metadata, Mapping):
        labels = (metadata.get("metadata") or {}).get("labels") or {}
        if (
            labels.get(LOGICAL_LABEL) != member["logical_name"]
            or labels.get(TRANSACTION_LABEL) != transaction["plan"]["operation_id"]
        ):
            raise ReceiptTypeError("Replacement creation receipt names another member")
    return approved


class CloudOperationRejected(RuntimeError):
    """A terminal failure needs a reviewed successor, never blind replay."""


# A private-table conversion (ordinary or VM-HA) creates tables and routes the
# cloud may refuse for quota and attaches subnets the identity may not be
# allowed to update. The cloud rejects each of these before it changes
# anything, so the rejection is terminal for that submission but safe to retry
# once the cause is corrected. A table creation's first submission refused
# ALREADY_EXISTS met another table of that name (names are unique per project):
# nothing was created, and the rerun succeeds once that table is removed or
# renamed. (request type, status code) -> typed cause.
CONVERSION_REJECTIONS = {
    ("CreateRouteTableRequest", "RESOURCE_EXHAUSTED"): "route-table-quota",
    ("CreateRouteTableRequest", "ALREADY_EXISTS"): "route-table-name-taken",
    ("CreateRouteRequest", "RESOURCE_EXHAUSTED"): "route-quota",
    ("UpdateSubnetRequest", "PERMISSION_DENIED"): "subnet-update-permission",
}
# The ``Cloud.terminal_rejections`` a conversion opts in to: PERMISSION_DENIED
# is already a terminal rejection everywhere, RESOURCE_EXHAUSTED is uncertain
# elsewhere.
CONVERSION_TERMINAL = {
    "CreateRouteTableRequest": frozenset({"RESOURCE_EXHAUSTED"}),
    "CreateRouteRequest": frozenset({"RESOURCE_EXHAUSTED"}),
}


def typed_conversion_rejection(journal: CloudReceiptJournal, key: str) -> None:
    """Turn a conversion effect's retryable rejection into its typed cause.

    The effect's first and only submission was rejected for quota, permission or
    a taken table name (a request-kind rejection): nothing was created or
    attached, so its receipt ``key`` is dropped (never settled) and the next
    apply, which resumes the same plan from ``journal``, submits it again. Every
    effect already settled stays journaled, the private tables created so far
    stay unused, and subnet routing is unchanged. Anything else, or a rejection
    that followed an earlier uncertain submission of the same effect, is left as
    the terminal rejection it is: this returns and the caller re-raises it.
    """
    operations = journal.state["transaction"]["operations"]
    record = operations.get(key)
    failure = record.get("failure") if record else None
    cause = (
        CONVERSION_REJECTIONS.get((record["request_type"], failure["code"]))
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
    from .recovery import RouteConversionBlocked

    detail = None
    if cause == "route-table-name-taken":
        name = (record.get("request_metadata") or {}).get("metadata", {}).get("name")
        detail = f"Route table name: {name}." if name else None
    raise RouteConversionBlocked(cause, detail, executing=True) from None


def restore_compute_update(record: dict, current: ObservedInstance) -> PreparedRequest:
    """Reconstruct the exact approved update from the same Compute identity."""
    return compute_requests.restore_instance_update(
        record["request_metadata"],
        request_sha256=record["request_sha256"],
        user_data_source=record.get("user_data_source"),
        current=current,
    )


def require_receipt_type(record: Mapping[str, Any], approved: str) -> None:
    """Refuse a receipt whose stored request type or digest is not ``approved``.

    Only Compute creation omits its summary, and with it the stored type, so
    that its private bootstrap is never journaled. A request that is only a
    resource ID is fully recorded by its summary, which must reproduce the
    recorded digest; any other summary may omit private or unknown fields.
    """
    stored = record.get("request_type")
    if stored is None:
        if approved != "CreateInstanceRequest" or "request_metadata" in record:
            raise ReceiptTypeError("Cloud receipt omits its approved request type")
    elif stored != approved:
        raise ReceiptTypeError("Cloud receipt type differs from its approved request type")
    metadata = record.get("request_metadata")
    if (
        isinstance(metadata, Mapping)
        and set(metadata) == {"id"}
        and restore_summary(approved, metadata).sha256 != record["request_sha256"]
    ):
        raise ReceiptTypeError("Cloud receipt digest differs from its recorded request")


def _prepared(request: object) -> PreparedRequest:
    if not isinstance(request, PreparedRequest):
        raise TypeError("A cloud effect requires an adapter-prepared request")
    return request


def resource_id(resource: Observed | None) -> str:
    return "" if resource is None else resource.id


source_spec_digest = compute_requests.source_spec_digest


def single_nic_status(instance: ObservedInstance) -> NetworkInterfaceStatus:
    specification, observed = instance.interfaces, instance.interface_status
    if len(specification) != 1 or len(observed) != 1 or specification[0].name != observed[0].name:
        raise RuntimeError("Replacement requires one exact authoritative NIC status")
    if not observed[0].allocation_id:
        raise RuntimeError("Replacement NIC has no authoritative primary allocation")
    return observed[0]


def require_free_temporary(allocation: ObservedAllocation, labels: dict[str, str]) -> None:
    if dict(allocation.labels) != labels:
        raise RuntimeError("Temporary allocation ownership changed; cleanup is pending")
    if allocation.state != "ALLOCATED" or allocation.assignment_present:
        raise RuntimeError("Temporary management allocation is not confirmed unassigned")


def public_allocation_ids(instance: ObservedInstance) -> tuple[str, ...]:
    """Each specified NIC's public allocation, empty where none is attached."""
    return tuple(
        nic.public.allocation_id if nic.public is not None else "" for nic in instance.interfaces
    )


class Cloud:
    def __init__(
        self,
        services: CloudServices,
        journal: CloudReceiptJournal,
        *,
        member_index: int | None = None,
        operation_scope: str | None = None,
        restore_request: Callable[[dict], PreparedRequest] | None = None,
        admit_request: Callable[[PreparedRequest], None] | None = None,
        terminal_rejections: Mapping[str, frozenset[str]] | None = None,
    ) -> None:
        self.journal = journal
        self.services = services
        self.operation_scope = operation_scope
        self.restore_request = restore_request
        self.admit_request = admit_request
        # Request type name -> status codes that are a terminal rejection for
        # that request type here, though ``rejection_code`` treats them as
        # uncertain everywhere else (for example RESOURCE_EXHAUSTED on a
        # create). An owner opts in for exactly the effects it can retry. They
        # apply to a request's first submission only, never to a replay.
        self.terminal_rejections = terminal_rejections or {}
        self.member_index = (
            journal.state["transaction"]["member"] if member_index is None else member_index
        )

    @property
    def records(self) -> dict[str, Any]:
        return self.journal.state["transaction"]["operations"]

    def require_candidate_absent(self) -> None:
        tx = self.journal.state["transaction"]
        member = tx["plan"]["members"][self.member_index]
        record = self.records.get(
            effect_key(tx["approval"], self.member_index, "create-candidate", self.operation_scope)
        )
        if record and (record["status"] != "intent" or record.get("submission_count") != 0):
            raise RuntimeError("Candidate create is still pending")
        if (
            self.services.compute.get_instance_by_name(
                project_id=self.journal.project,
                name=member["candidate_name"],
                policy=VM_HA_EXACT_READ,
            )
            is not None
        ):
            raise RuntimeError("Replacement candidate name is occupied")

    def _recover_candidate(self, record: dict) -> tuple[str, str]:
        """Prove one lost private create from its owning service and live binding."""
        tx = self.journal.state["transaction"]
        plan = tx["plan"]
        member = plan["members"][self.member_index]
        key = effect_key(
            tx["approval"], self.member_index, "create-candidate", self.operation_scope
        )
        if (
            self.records.get(key) is not record
            or record["label"] != "create-candidate"
            or "request_type" in record
            or "request_metadata" in record
            or record["status"] not in {"intent", "accepted"}
            or record.get("submission_count") == 0
        ):
            raise RuntimeError("Candidate has no matching private creation receipt")

        found = self.services.compute.get_instance_by_name(
            project_id=self.journal.project,
            name=member["candidate_name"],
            policy=VM_HA_EXACT_READ,
        )
        if found is None:
            raise RuntimeError("Candidate creation is uncertain. Retain the checkpoint")
        operations = self.services.operations.for_resource(
            "CreateInstanceRequest"
        ).list_for_resource(
            found.id,
            page_size=100,
            context="Compute operation history",
            request_kwargs=vm_ha_request_kwargs,
        )
        creations = []
        for operation in operations:
            if operation.resource_id != found.id:
                raise RuntimeError("Compute operation history contains a different resource")
            request = operation.instance_creation()
            if request is not None:
                creations.append((operation, request))
        if len(creations) != 1:
            raise RuntimeError("Candidate creation has no unique Compute operation")
        ((operation, request),) = creations
        if not operation.id or operation.status_code != 0:
            raise RuntimeError("Compute operation history lacks a successful receipt")
        operation_id = str(CloudOperationId(operation.id))
        if (
            record["status"] == "accepted"
            and operation_id != record["cloud_operation_id"]
            or request.request_sha256 != record["request_sha256"]
        ):
            raise RuntimeError("Candidate creation does not match the approved request")

        def allocation(label: str) -> str:
            key = effect_key(tx["approval"], self.member_index, label, self.operation_scope)
            receipt = self.records.get(key)
            if (
                not receipt
                or receipt["label"] != label
                or receipt.get("request_type") != "CreateAllocationRequest"
            ):
                raise RuntimeError("Candidate has no settled allocation receipt")
            identifier = self.settled_result(key, receipt)
            if not identifier:
                raise RuntimeError("Candidate has no settled allocation receipt")
            return identifier

        disk = self.candidate_boot_receipt()
        management = allocation("create-management-allocation")
        primary = "" if plan["vm_ha"] else allocation("create-candidate-primary")
        (expected,) = member["desired_security_groups"]
        for resource in (request, found):
            if len(resource.interfaces) != 1:
                raise RuntimeError("Candidate recovery evidence differs from the approved member")
            (nic,) = resource.interfaces
            if (
                resource.parent_id != self.journal.project
                or resource.name != member["candidate_name"]
                or dict(resource.labels) != self.labels(member["logical_name"], "candidate")
                or not disk
                or resource.boot_disk_id != disk
                or nic.name != expected["name"]
                or nic.subnet_id != expected["subnet_id"]
                or sorted(nic.security_group_ids) != sorted(expected["explicit_ids"])
            ):
                raise RuntimeError("Candidate recovery evidence differs from the approved member")
        (requested,) = request.interfaces
        observed = single_nic_status(found)
        if (
            requested.public is None
            or requested.public.allocation_id != management
            or observed.public_allocation_id != management
            or requested.primary_allocation_id != primary
            or primary
            and observed.allocation_id != primary
        ):
            raise RuntimeError("Candidate allocation differs from its creation receipts")
        self._require_owned(key, {**record, "status": "settled", "resource_id": found.id})
        return operation_id, found.id

    def _settle_candidate(self, record: dict) -> str:
        operation_id, identifier = self._recover_candidate(record)
        record.update(status="settled", cloud_operation_id=operation_id, resource_id=identifier)
        self.journal.save()
        return identifier

    def observe_compute_completion(
        self, label: str, *, request: PreparedRequest | None = None
    ) -> str | None:
        """Read an accepted receipt without settlement, replay or journal writes."""
        tx = self.journal.state["transaction"]
        key = effect_key(tx["approval"], self.member_index, label, self.operation_scope)
        record = self.records.get(key)
        if record is None:
            return None
        if label not in {"create-candidate", "retire-compute"} or record["label"] != label:
            raise RuntimeError("Replacement release observation has another effect")
        request_name = (
            "CreateInstanceRequest" if label == "create-candidate" else "DeleteInstanceRequest"
        )
        if self._bound(key, record) not in {None, request_name}:
            raise ReceiptTypeError("Cloud receipt type differs from its approved request type")
        require_receipt_type(record, request_name)
        if request is not None and (
            record.get("request_type") != _prepared(request).request_type
            or record["request_sha256"] != _prepared(request).sha256
        ):
            raise RuntimeError("Replacement release observation has another request")
        if record["status"] == "settled":
            return record["resource_id"]
        if record["status"] == "intent":
            if (
                label == "create-candidate"
                and request is None
                and record.get("submission_count") != 0
            ):
                return self._recover_candidate(record)[1]
            return None
        if record["status"] != "accepted":
            raise RuntimeError("Replacement cloud receipt remains uncertain")
        reference = self.services.operations.ref(request_name, record["cloud_operation_id"])
        try:
            operation = reference.poll_once(ReadPolicy(request_kwargs=vm_ha_request_kwargs))
        except Exception as error:
            if (
                label != "create-candidate"
                or request is not None
                or failure_kind(error) is not FailureKind.UNSUPPORTED
            ):
                raise
            return self._recover_candidate(record)[1]
        outcome = operation_outcome(operation, resource_id=summary_target(record))
        if outcome is OperationOutcome.PENDING:
            return None
        if outcome is not OperationOutcome.SUCCEEDED:
            raise RuntimeError("Replacement cloud receipt is not confirmed successful")
        identifier = accepted_resource_id(operation)
        self._require_owned(key, {**record, "status": "settled", "resource_id": identifier})
        return identifier

    def pending_compute(self, label: str, request: PreparedRequest) -> bool:
        request = _prepared(request)
        tx = self.journal.state["transaction"]
        record = self.records.get(
            effect_key(tx["approval"], self.member_index, label, self.operation_scope)
        )
        return bool(
            record
            and record["label"] == label
            and record["status"] in {"intent", "accepted"}
            and record["request_type"] == request.request_type
            and record["request_sha256"] == request.sha256
        )

    def candidate_boot_receipt(self) -> str | None:
        """Read completed boot ownership without calling the settlement owner."""
        tx = self.journal.state["transaction"]
        key = effect_key(
            tx["approval"], self.member_index, "create-candidate-boot", self.operation_scope
        )
        record = self.records.get(key)
        if record is None or record["status"] != "settled":
            return None
        if (
            record["label"] != "create-candidate-boot"
            or record["request_type"] != "CreateDiskRequest"
        ):
            raise RuntimeError("Candidate disk receipt differs from its owner")
        return self.settled_result(key, record)

    def _finish(self, key: str, record: dict, operation: Any, target: str | None) -> str:
        """Settle one accepted operation; ``target`` is the resource it must name.

        A request for an existing resource names it; a creation names none. A
        response for another resource is the provider's contradiction: it grants
        no settlement or failure and leaves the receipt accepted, even when the
        waiter raised. The owner's binding checks the reported resource before
        it is recorded, so a creation reporting another member's resource stays
        accepted too.
        """
        if operation_id(operation) != record["cloud_operation_id"]:
            raise RuntimeError("Replacement operation identity changed")
        try:
            wait_vm_ha_operation(operation)
        except Exception as error:
            if target is not None and accepted_resource_id(operation) not in {"", target}:
                raise OperationResourceIdentityError(
                    "Cloud operation resource identity changed",
                    operation_id=record["cloud_operation_id"],
                    resource_id=target,
                ) from error
            raise
        try:
            outcome = operation_outcome(operation, resource_id=target)
        except OperationStatusError as error:
            # An unreadable result is neither success nor a durable failure: the
            # receipt stays accepted and no status code is consulted.
            raise RuntimeError("Replacement cloud operation is not confirmed successful") from error
        # A failed creation can still name a VM. Check it before marking
        # the receipt failed, since repair only reopens accepted operations.
        identifier = accepted_resource_id(operation)
        if identifier or outcome is OperationOutcome.SUCCEEDED:
            self._require_owned(key, {**record, "status": "settled", "resource_id": identifier})

        if outcome is not OperationOutcome.SUCCEEDED:
            code = terminal_failure_code(operation)
            if code is not None:
                record.update(status="failed", failure={"kind": "operation", "code": code})
                self.journal.save()
                raise CloudOperationRejected(
                    "Cloud operation failed; independently verify effects and review a successor"
                )
            raise RuntimeError("Replacement cloud operation is not confirmed successful")
        record["status"] = "settled"
        record["resource_id"] = identifier
        self.journal.save()
        return identifier

    def _admit_temporary_delete(self, key: str, record: dict, request: PreparedRequest) -> None:
        tx = self.journal.state["transaction"]
        index = tx["member"]
        identifier = request.resource_id
        if (
            tx["pending"] != "verify-retired"
            or key != effect_key(tx["approval"], index, "delete-temporary-allocation")
            or identifier
            != tx["results"].get(f"{index}:prepare", {}).get("temporary_allocation_id")
        ):
            raise RuntimeError("Temporary allocation delete lacks exact member authority")
        try:
            current = self.services.vpc.get_allocation(
                allocation_id=identifier, policy=VM_HA_EXACT_READ
            )
        except Exception as error:
            # Absence permits replay only after dispatch with the original key.
            if (
                not record.get("submission_count")
                or failure_kind(error) is not FailureKind.NOT_FOUND
            ):
                raise
            return
        logical = tx["plan"]["members"][index]["logical_name"]
        if current.id != identifier or current.parent_id != self.journal.project:
            raise RuntimeError("Temporary allocation identity changed")
        require_free_temporary(current, self.labels(logical, "temporary-management"))

    def _submit(self, record: dict, key: str, request: PreparedRequest) -> Any:
        # Older SDKs could replace the recorded key before transmission.
        # An intent without first-dispatch evidence must settle through its
        # owner, even if the resource is not yet visible.
        count = record.get("submission_count")
        if type(count) is not int or count < 0 or (count > 0 and record.get("dispatch_key") != key):
            raise RuntimeError(
                "Cannot prove the key used for the original submission. "
                "Retain the journal and verify the original outcome before retrying."
            )
        if self.admit_request is not None:
            self.admit_request(request)
        from .replacement import SCHEMA

        if (
            self.journal.state.get("schema") == SCHEMA
            and record["label"] == "delete-temporary-allocation"
        ):
            self._admit_temporary_delete(key, record, request)
        if self.journal.state.get("schema") == SCHEMA and (
            record["label"] == "stop-old"
            or request.request_type in {"CreateRouteRequest", "DeleteRouteRequest"}
        ):
            from .replacement_routes import admit_submission

            admit_submission(self, key, record, request)
        # Persist submission provenance before transport. A later rejection of
        # an uncertain replay cannot prove the original request had no effects.
        if count == 0:
            record["dispatch_key"] = key
        record["submission_count"] = count + 1
        record["single_attempt"] = record.get("single_attempt") is True
        self.journal.save()
        request_options = vm_ha_request_kwargs(key)
        request_options["retries"] = 0
        try:
            operation = self.services.operations.submit(request, **request_options)
        except Exception as error:
            # An owner's extra terminal codes apply only to the first submission:
            # a replay after an uncertain attempt cannot prove the original
            # request had no effect, so it keeps the classification above.
            extra: frozenset[str] = frozenset()
            if record["submission_count"] == 1:
                extra = self.terminal_rejections.get(request.request_type, frozenset())
            code = rejection_code(error, extra)
            if code is not None:
                record.update(status="rejected", failure={"kind": "request", "code": code})
                self.journal.save()
                raise CloudOperationRejected(
                    "Cloud request was rejected; independently verify effects and review a successor"
                ) from None
            raise
        identifier = operation_id(operation)
        if not identifier:
            raise RuntimeError("Replacement mutation returned no operation receipt")
        record.update(status="accepted", cloud_operation_id=identifier)
        self.journal.save()
        return operation

    def _restore(self, record: dict) -> PreparedRequest:
        if self.restore_request is None:
            raise RuntimeError("Replacement request has no approved restoration owner")
        return _prepared(self.restore_request(record))

    def _bound(self, key: str, record: Mapping[str, Any]) -> str | None:
        """The owner's label binding for a receipt; it raises for evidence it never issued."""
        binding = getattr(self.journal, "receipt_request_type", None)
        return None if binding is None else binding(key, record)

    def _approved(
        self, key: str, record: dict, current: tuple[str, PreparedRequest] | None
    ) -> tuple[str, PreparedRequest | None]:
        """The request type an unsettled receipt's owner approved, before any effect.

        The stored type selects what is replayed and which service reopens an
        accepted operation, yet the digest covers request bytes only. It is
        trusted only when independent evidence names the same type: the intent
        the owner supplies for this exact key now, the request an approved
        restoration callback rebuilds, or the owner's label binding. Where the
        owner binds labels, that binding also checks the receipt's member and
        resource, whichever source supplies the request. Compute creation
        deliberately omits its private bootstrap and therefore its summary; only
        an approved creation may lack a stored type.
        """
        bound = self._bound(key, record)
        request: PreparedRequest | None = None
        if current is not None and current[0] == key:
            request = current[1]
        elif self.restore_request is not None:
            request = self._restore(record)
            if request.sha256 != record["request_sha256"]:
                raise RuntimeError(
                    "Replacement request reconstruction changed; retain the checkpoint"
                )
        if request is not None:
            approved = request.request_type
            if bound is not None and bound != approved:
                raise ReceiptTypeError("Cloud receipt type differs from its approved request type")
        elif bound is None:
            raise ReceiptTypeError("Cloud receipt request type has no approved owner binding")
        else:
            approved = bound
        require_receipt_type(record, approved)
        return approved, request

    def settle(
        self,
        *,
        require_success: bool = True,
        current: tuple[str, PreparedRequest] | None = None,
        admitted: frozenset[str] = frozenset(),
    ) -> None:
        """Settle every unsettled receipt; ``current`` is the intent for one key.

        A replacement route intent is replayed only for a key in ``admitted``,
        which only the route owner grants after its drift and writer checks, or
        as the current intent. Any other settlement leaves it for that owner.
        """
        replayable = REPLAYABLE_REQUESTS
        if self.restore_request is not None:
            replayable = replayable | {"CreateInstanceRequest"}
        self.require_receipts()
        for key, record in self.records.items():
            if record["status"] not in {"intent", "accepted"}:
                continue
            approved, request = self._approved(key, record, current)
            if record["status"] == "intent":
                if (
                    record["label"] == "complete-candidate"
                    and self.journal.state["transaction"]["plan"].get("vm_ha")
                    and (current is None or current[0] != key)
                ):
                    # Only rename() can reprove the current lock, alias and binding.
                    continue
                if (
                    request is None
                    and route_receipt(record["label"]) is not None
                    and key not in admitted
                ):
                    continue
                if approved not in replayable:
                    # A restoration callback approved a request this owner may
                    # not replay. Otherwise the unreplayable intent waits: for
                    # the current key, ``mutate`` submits it after settlement.
                    if request is not None and (current is None or current[0] != key):
                        raise KeyError(approved)
                    continue
                if request is None:
                    request = restore_summary(approved, record["request_metadata"])
                    if approved == "UpdateInstanceRequest":
                        request = restore_compute_update(
                            record, self.get_instance(request.resource_id, retain_source=True)
                        )
                if request.sha256 != record["request_sha256"]:
                    raise RuntimeError(
                        "Replacement request reconstruction changed; retain the checkpoint"
                    )
                try:
                    operation = self._submit(record, key, request)
                    self._finish(key, record, operation, request.resource_id or None)
                except CloudOperationRejected:
                    if require_success:
                        raise
            else:
                if approved != "CreateInstanceRequest" and approved not in replayable:
                    raise RuntimeError("Accepted cloud effect has no operation service binding")
                target = summary_target(record) if request is None else request.resource_id
                reference = self.services.operations.ref(approved, record["cloud_operation_id"])
                try:
                    operation = reference.poll_once(ReadPolicy(request_kwargs=vm_ha_request_kwargs))
                except Exception as error:
                    if (
                        self.restore_request is not None
                        or record["label"] != "create-candidate"
                        or failure_kind(error) is not FailureKind.UNSUPPORTED
                    ):
                        raise
                    self._settle_candidate(record)
                    continue
                try:
                    self._finish(key, record, operation, target or None)
                except CloudOperationRejected:
                    if require_success:
                        raise
        if require_success and any(
            record["status"] in {"rejected", "failed"} for record in self.records.values()
        ):
            raise CloudOperationRejected(
                "Cloud effect failed; retain its receipt and review a successor operation"
            )

    @staticmethod
    def _require_intent(record: Mapping[str, Any], label: str, request: PreparedRequest) -> None:
        if record["label"] != label:
            raise RuntimeError("Replacement effect identity changed")
        if record["request_sha256"] != request.sha256:
            raise RuntimeError(
                "Replacement request changed; preserve resources and recover its original intent"
            )
        require_receipt_type(record, request.request_type)

    def mutate(
        self,
        label: str,
        request: PreparedRequest,
        *,
        allow_terminal_predecessors: bool = False,
    ) -> str:
        request = _prepared(request)
        transaction = self.journal.state["transaction"]
        key = effect_key(transaction["approval"], self.member_index, label, self.operation_scope)
        signature = request.sha256
        record = self.records.get(key)
        current = None
        if record is not None:
            # The receipt for this key is this intent only with the same label,
            # bytes and type. Refuse anything else before any predecessor or
            # own settlement can submit, look up or complete an operation.
            self._require_intent(record, label, request)
            current = (key, request)
        self.settle(require_success=not allow_terminal_predecessors, current=current)
        record = self.records.get(key)
        if record is not None:
            self._require_intent(record, label, request)
            if record["status"] == "settled":
                if request.resource_id and record.get("resource_id") != request.resource_id:
                    raise ReceiptTypeError("Settled cloud receipt names another resource")
                return record["resource_id"]
            if (
                label == "create-candidate"
                and self.restore_request is None
                and record.get("submission_count") != 0
            ):
                return self._settle_candidate(record)
        else:
            terminal = (
                {"settled", "rejected", "failed"} if allow_terminal_predecessors else {"settled"}
            )
            if any(item["status"] not in terminal for item in self.records.values()):
                raise RuntimeError("Another replacement cloud effect is unresolved")
            record = {
                "label": label,
                "request_sha256": signature,
                "status": "intent",
                "cloud_operation_id": None,
                "resource_id": None,
                "submission_count": 0,
                "single_attempt": True,
            }
            # Creation user-data contains the pinned host private key. It is
            # reconstructed by the guarded prepare path, never stored here.
            record.update(journal_summary(request).record_fields())
            self.records[key] = record
            self.journal.save()
        operation = self._submit(record, key, request)
        return self._finish(key, record, operation, request.resource_id or None)

    def settled_result(self, key: str, record: Mapping[str, Any]) -> str | None:
        """A settled receipt's resource, once its owner's binding names its type.

        A settled receipt grants success to its label. Where the journal owner
        binds labels independently, a receipt of another type, member or
        resource grants nothing. Restoration callbacks are not called here: they
        may read or stage.
        """
        if record["status"] != "settled":
            return None
        self._require_owned(key, record)
        return record["resource_id"]

    def require_receipts(self) -> None:
        """Owner evidence of every receipt that may act or grant, from local state only.

        Settled receipts are included: one moved to another key must never let
        that key's intent submit again or grant success to another member. A
        rejected or failed receipt does neither. Every owner calls this before
        its first effect, provider read or recovery decision.
        """
        for key, record in self.records.items():
            if record["status"] in {"intent", "accepted", "settled"}:
                self._require_owned(key, record)

    def _require_owned(self, key: str, record: Mapping[str, Any]) -> None:
        """Local evidence only: the owner's binding and a settled request's own target.

        No callback or provider read. A settled request for an existing
        resource must have settled on that resource.
        """
        bound = self._bound(key, record)
        if bound is not None:
            require_receipt_type(record, bound)
        target = summary_target(record)
        if record["status"] == "settled" and target and record.get("resource_id") != target:
            raise ReceiptTypeError("Settled cloud receipt names another resource")

    def completed(self, label: str) -> str | None:
        self.settle()
        return self.settled_resource(label)

    def settled_resource(self, label: str) -> str | None:
        """Read only, including from a transport admission callback."""
        transaction = self.journal.state["transaction"]
        key = effect_key(transaction["approval"], self.member_index, label, self.operation_scope)
        record = self.records.get(key)
        return self.settled_result(key, record) if record and record["label"] == label else None

    @overload
    def get_instance(
        self,
        identifier: str,
        *,
        absent_ok: Literal[False] = False,
        retain_source: bool = False,
        include_user_data: bool = False,
    ) -> ObservedInstance: ...

    @overload
    def get_instance(
        self,
        identifier: str,
        *,
        absent_ok: bool,
        retain_source: bool = False,
        include_user_data: bool = False,
    ) -> ObservedInstance | None: ...

    def get_instance(
        self,
        identifier: str,
        *,
        absent_ok: bool = False,
        retain_source: bool = False,
        include_user_data: bool = False,
    ) -> ObservedInstance | None:
        """Read one in-scope instance; ``retain_source`` only for a same-read update."""
        try:
            instance = self.services.compute.get_instance(
                instance_id=identifier,
                policy=VM_HA_EXACT_READ,
                retain_source=retain_source,
                include_user_data=include_user_data,
            )
        except NebiusIdentityError:
            raise RuntimeError("Replacement Compute identity is foreign") from None
        except Exception as error:
            if absent_ok and failure_kind(error) is FailureKind.NOT_FOUND:
                return None
            raise
        if not Scope(self.journal.project).owns(instance):
            raise RuntimeError("Replacement Compute identity is foreign")
        return instance

    def require_stopped(self, identifier: str, *, retain_source: bool = False) -> ObservedInstance:
        instance = self.get_instance(identifier, retain_source=retain_source)
        if instance_cloud_state(instance) is not InstanceCloudState.STOPPED:
            raise RuntimeError("Former Compute must be authoritatively Stopped")
        return instance

    def stop(self, identifier: str, label: str) -> None:
        self.mutate(label, compute_requests.stop_instance(identifier))
        self.require_stopped(identifier)

    def detach_public(self, identifier: str, allocation_ids: tuple[str, ...], label: str) -> None:
        self.settle()
        instance = self.require_stopped(identifier, retain_source=True)
        if self.settled_resource(label) is None:
            self.mutate(label, compute_requests.detach_public_addresses(instance, allocation_ids))
            instance = self.require_stopped(identifier)
        if len(instance.interfaces) != len(allocation_ids) or any(
            nic.public is not None for nic in instance.interfaces
        ):
            raise RuntimeError("Settled public allocation detachment no longer holds")

    def pin_public(self, identifier: str, allocation_ids: tuple[str, ...]) -> None:

        self.settle()
        instance = self.get_instance(identifier, retain_source=True)
        observed = single_nic_status(instance)
        if (observed.public_allocation_id,) != allocation_ids:
            raise RuntimeError("Source public allocation changed before retention")
        if self.completed("pin-source-public") is None:
            self.mutate(
                "pin-source-public",
                compute_requests.pin_public_address(instance, allocation_ids[0]),
            )
        allocation = self.services.vpc.get_allocation(
            allocation_id=allocation_ids[0], policy=VM_HA_EXACT_READ
        )
        if (
            not allocation.static
            or allocation.state != "ASSIGNED"
            or allocation.interface != InterfaceAssignment(identifier, observed.name)
        ):
            raise RuntimeError("Source public allocation retention is unconfirmed")

    def retire(
        self,
        old_compute: str,
        old_disk: str,
        *,
        owned_disk: bool,
        candidate_verified: Callable[[], Any],
    ) -> None:

        self.settle()
        candidate_verified()
        instance = self.get_instance(old_compute, absent_ok=True)
        if instance is not None:
            self.require_stopped(old_compute)
            if instance.boot_disk_id != old_disk:
                raise RuntimeError("Retired Compute boot disk attachment changed")
            self.mutate("retire-compute", compute_requests.delete_instance(old_compute))
        if self.get_instance(old_compute, absent_ok=True) is not None:
            raise RuntimeError("Retired Compute deletion is unconfirmed")
        if not owned_disk:
            return
        candidate_verified()
        try:
            disk = self.services.compute.get_disk(disk_id=old_disk, policy=VM_HA_EXACT_READ)
        except NebiusIdentityError:
            raise RuntimeError("Retired boot disk ownership is foreign") from None
        except Exception as error:
            if failure_kind(error) is FailureKind.NOT_FOUND:
                return
            raise
        if not Scope(self.journal.project).owns(disk):
            raise RuntimeError("Retired boot disk ownership is foreign")
        member = self.journal.state["transaction"]["plan"]["members"][self.member_index]
        labels = dict(disk.labels)
        if labels.get(LOGICAL_LABEL) != member["logical_name"] or labels.get(ROLE_LABEL) not in {
            "boot",
            "candidate-boot",
        }:
            raise RuntimeError(
                "Retired boot disk ownership evidence changed; the disk was retained"
            )
        self.mutate("retire-boot-disk", compute_requests.delete_disk(old_disk))
        try:
            self.services.compute.get_disk(disk_id=old_disk, policy=VM_HA_EXACT_READ)
        except NebiusIdentityError:
            raise RuntimeError("Retired boot disk deletion is unconfirmed") from None
        except Exception as error:
            if failure_kind(error) is FailureKind.NOT_FOUND:
                return
            raise
        raise RuntimeError("Retired boot disk deletion is unconfirmed")

    def create_disk(
        self, *, name: str, image_id: str, desired: dict[str, Any], logical: str
    ) -> str:
        request = compute_requests.boot_disk(
            project=self.journal.project,
            name=name,
            image_id=image_id,
            labels=self.labels(logical, "candidate-boot"),
            size_gib=desired["disk_gb"],
            disk_type=desired["disk_type"],
            block_bytes=desired["disk_block_bytes"],
        )
        identifier = self.mutate("create-candidate-boot", request)
        if not identifier:
            raise RuntimeError("Candidate disk creation returned no authoritative identity")
        return identifier

    def labels(self, logical: str, role: str) -> dict[str, str]:
        return {
            TRANSACTION_LABEL: self.journal.state["transaction"]["plan"]["operation_id"],
            LOGICAL_LABEL: logical,
            ROLE_LABEL: role,
        }

    def create_management_allocation(self, *, name: str, subnet: str, logical: str) -> str:
        request = create_allocation_request(
            self.journal.project,
            name,
            subnet,
            public=True,
            labels=self.labels(logical, "temporary-management"),
        )
        identifier = self.mutate("create-management-allocation", request)
        if not identifier:
            raise RuntimeError("Temporary management allocation returned no identity")
        return identifier

    def create_candidate(
        self,
        *,
        name: str,
        logical: str,
        disk_id: str,
        public_allocation: str,
        private_allocation: str | None,
        desired: dict[str, Any],
        security_groups: list[dict[str, Any]],
        cloud_init: str,
    ) -> str:

        from .vm_ha_identity import require_cloud_init_size

        require_cloud_init_size(cloud_init)
        if len(security_groups) != 1:
            raise RuntimeError("Candidate creation requires the supported single NIC topology")
        source = security_groups[0]
        interface = compute_requests.NetworkInterfaceIntent(
            name=source["name"],
            subnet_id=source["subnet_id"],
            public_allocation_id=public_allocation,
            private_allocation_id=private_allocation,
            security_group_ids=tuple(source["explicit_ids"]),
        )
        request = compute_requests.instance(
            name=name,
            project=self.journal.project,
            labels=self.labels(logical, "candidate"),
            platform=desired["platform"],
            preset=desired["preset"],
            disk_id=disk_id,
            interfaces=[interface],
            cloud_init=cloud_init,
        )
        identifier = self.mutate("create-candidate", request)
        if not identifier:
            raise RuntimeError("Candidate creation returned no Compute identity")
        candidate = self.get_instance(identifier)
        if (
            dict(candidate.labels) != self.labels(logical, "candidate")
            or candidate.boot_disk_id != disk_id
        ):
            raise RuntimeError(
                "Candidate ownership or boot attachment differs from its creation receipt"
            )
        from .security_groups import NICSecurityGroups, verify_candidate

        verify_candidate(
            self.services,
            candidate,
            tuple(
                NICSecurityGroups(
                    name=item["name"],
                    subnet_id=item["subnet_id"],
                    network_id=item["network_id"],
                    explicit_ids=tuple(item["explicit_ids"]),
                    effective_ids=tuple(item["effective_ids"]),
                )
                for item in security_groups
            ),
        )
        return identifier

    def attach_public(
        self, identifier: str, allocation_ids: tuple[str, ...], *, label: str
    ) -> None:

        instance = self.get_instance(identifier, retain_source=True)
        if self.completed(label) is None:
            self.mutate(label, compute_requests.attach_public_addresses(instance, allocation_ids))
        candidate = self.get_instance(identifier)
        if public_allocation_ids(candidate) != allocation_ids:
            raise RuntimeError("Candidate public allocation transfer did not verify")

    def require_binding(self, identifier: str, name: str, *, logical: str, role: str) -> None:
        observed = self.get_instance(identifier)
        labels = dict(observed.labels)
        if observed.name != name or any(
            labels.get(key) != value for key, value in self.labels(logical, role).items()
        ):
            raise RuntimeError("Replacement logical member publication did not verify")

    def rename(
        self,
        identifier: str,
        name: str,
        *,
        logical: str,
        role: str,
        label: str,
        locked_owner_revision: str | None = None,
    ) -> None:
        completed = self.completed(label)
        if completed and completed != identifier:
            raise RuntimeError("Replacement publication settled on a different Compute instance")
        if completed is None:
            instance = self.get_instance(identifier, retain_source=True)
            if label == "complete-candidate" and self.journal.state["transaction"]["plan"]["vm_ha"]:
                # The promoted member must already have a settled publication at
                # finish. Never repair a missing receipt by updating a live owner.
                # Check the same revision the prepared update sends as its CAS.
                if self.member_index == 0:
                    if locked_owner_revision != str(instance.resource_version):
                        raise RuntimeError(
                            "HA owner publication requires its locked Compute revision"
                        )
                elif any(nic.alias_allocation_ids for nic in instance.interfaces):
                    raise RuntimeError("HA standby became an owner before publication")
                tx = self.journal.state["transaction"]
                key = effect_key(tx["approval"], self.member_index, label, self.operation_scope)
                pending = self.records.get(key)

                def bound(expected: str) -> bool:
                    return instance.name == logical and all(
                        instance.label(k) == value
                        for k, value in self.labels(logical, expected).items()
                    )

                if pending and pending["status"] == "intent":
                    # A transport failure may have applied the update already.
                    # Reuse only its original request, key and revision.
                    request = restore_compute_update(pending, instance)
                    if not (
                        request.resource_id == identifier
                        and request.name == name
                        and all(
                            dict(request.facts.labels).get(k) == v
                            for k, v in self.labels(logical, role).items()
                        )
                        and (
                            (
                                bound("committed")
                                and request.facts.resource_version == instance.resource_version
                            )
                            or (pending.get("submission_count") and bound(role))
                        )
                    ):
                        raise RuntimeError("HA replacement publication intent changed")
                    self.mutate(label, request)
                    self.require_binding(identifier, name, logical=logical, role=role)
                    return
                if not bound("committed"):
                    raise RuntimeError(
                        "HA replacement candidate binding changed before publication"
                    )

            self.mutate(
                label,
                compute_requests.rename_instance(instance, name, self.labels(logical, role)),
            )
        self.require_binding(identifier, name, logical=logical, role=role)
