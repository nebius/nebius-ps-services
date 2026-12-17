"""Exact Nebius mutations for the staged replacement journal.

Resource observations never substitute for settling an accepted operation.
Requests are replayable only with the same request hash and idempotency key.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping
from typing import Any, Protocol

from ..nebius import compute_requests
from ..nebius.allocations import create_allocation_request
from ..nebius.errors import NebiusIdentityError
from ..nebius.mutations import MUTATIONS
from ..nebius.mutations import message_digest as message_digest
from ..nebius.operations import (
    OperationOutcome,
    OperationStatusError,
    operation_id,
    operation_outcome,
    operation_resource_id,
    terminal_failure_code,
)
from ..nebius.policy import ReadPolicy
from ..nebius.services import CloudServices, OperationServices
from ..nebius.vpc import Scope
from .replacement import digest
from .vm_ha_cloud import (
    VM_HA_EXACT_READ,
    InstanceCloudState,
    clone_nebius_sdk_message,
    instance_cloud_state,
    nebius_request_error_code_is,
    vm_ha_request_kwargs,
    wait_vm_ha_operation,
)

# Requests the replacement journal may reconstruct and replay.
REPLAYABLE_REQUESTS = frozenset({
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
})

TRANSACTION_LABEL = "nebius-vpngw-replacement"
LOGICAL_LABEL = "nebius-vpngw-member"
ROLE_LABEL = "nebius-vpngw-resource-role"


class CloudReceiptJournal(Protocol):
    """The receipt interface shared by replacement, routes and repair owners."""

    project: str
    gateway: str
    state: dict[str, Any]

    def save(self) -> None: ...


def effect_key(approval: str, index: int, label: str, scope: str | None = None) -> str:
    """A new execution may reuse approved intent, but never its request key."""
    return digest([approval, index, label] if scope is None else [approval, scope, index, label])


class CloudOperationRejected(RuntimeError):
    """A terminal failure needs a reviewed successor, never blind replay."""


def rejection_code(error: BaseException) -> str | None:
    # Transport/cancellation/deadline errors remain uncertain. A typed server
    # rejection is terminal, but does not itself prove the resource unchanged.
    for code in (
        "INVALID_ARGUMENT",
        "NOT_FOUND",
        "ALREADY_EXISTS",
        "PERMISSION_DENIED",
        "FAILED_PRECONDITION",
        "ABORTED",
        "OUT_OF_RANGE",
        "UNIMPLEMENTED",
        "UNAUTHENTICATED",
    ):
        if nebius_request_error_code_is(error, code):
            return code
    return None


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


def restore_compute_update(record: dict, current: Any) -> Any:
    """Reconstruct the exact approved request without journaling private bytes.

    JSON omits protobuf fields newer than the pinned SDK. Recover opaque
    metadata and specification from the same Compute identity, then restore
    their original known fields. The original binary hash must still match every byte;
    a changed or unavailable field never permits a different request.
    """
    from google.protobuf.json_format import ParseDict  # type: ignore[import-untyped]

    request = compute_requests.UPDATE_INSTANCE.new_request()
    ParseDict(record["request_metadata"], request.__pb2_message__)
    identifier = request.metadata.id
    if not identifier or resource_id(current) != identifier:
        raise RuntimeError("Compute request reconstruction requires the same resource identity")
    for name in ("metadata", "spec"):
        restored = clone_nebius_sdk_message(getattr(current, name))
        for field, _ in restored.__pb2_message__.ListFields():
            restored.__pb2_message__.ClearField(field.name)
        restored.__pb2_message__.MergeFrom(getattr(request, name).__pb2_message__)
        setattr(request, name, restored)
    if record.get("user_data_source"):
        if record["user_data_source"] != identifier:
            raise RuntimeError("Compute request reconstruction has a different private-data source")
        request.spec.cloud_init_user_data = current.spec.cloud_init_user_data
    if message_digest(request) != record["request_sha256"]:
        raise RuntimeError("Compute request reconstruction changed; retain the checkpoint")
    return request


def resource_id(resource: Any) -> str:
    return str(getattr(getattr(resource, "metadata", None), "id", "") or "")


def source_spec_digest(instance: Any) -> str:
    """Bind every source spec field except the approved public-address pin.

    Actual public allocation identities are separately bound to authoritative
    NIC status and allocation assignment. Auto-assigned addresses can therefore
    become static before detachment without hiding any other spec change.
    """
    spec = clone_nebius_sdk_message(instance.spec)
    interfaces = list(spec.network_interfaces)
    for nic in interfaces:
        nic.public_ip_address = None
    spec.network_interfaces = interfaces
    return message_digest(spec)


def single_nic_status(instance: Any) -> Any:
    specification, observed = (
        list(instance.spec.network_interfaces),
        list(instance.status.network_interfaces),
    )
    if len(specification) != 1 or len(observed) != 1 or specification[0].name != observed[0].name:
        raise RuntimeError("Replacement requires one exact authoritative NIC status")
    if not observed[0].ip_address.allocation_id:
        raise RuntimeError("Replacement NIC has no authoritative primary allocation")
    return observed[0]


class Cloud:
    def __init__(
        self,
        sdk: Any,
        journal: CloudReceiptJournal,
        *,
        member_index: int | None = None,
        operation_scope: str | None = None,
        restore_request: Callable[[dict], Any] | None = None,
        admit_request: Callable[[Any], None] | None = None,
        terminal_rejections: Mapping[str, frozenset[str]] | None = None,
        operations: OperationServices | None = None,
    ) -> None:
        self.sdk, self.journal = sdk, journal
        self.services = CloudServices.over(sdk)
        self._operations = operations if operations is not None else self.services.operations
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

    def observe_compute_completion(self, label: str, *, request: Any = None) -> str | None:
        """Read an accepted receipt without settlement, replay or journal writes."""
        tx = self.journal.state["transaction"]
        record = self.records.get(
            effect_key(tx["approval"], self.member_index, label, self.operation_scope)
        )
        if record is None:
            return None
        if label not in {"create-candidate", "retire-compute"} or record["label"] != label:
            raise RuntimeError("Replacement release observation has another effect")
        if request is not None and (
            record.get("request_type") != type(request).__name__
            or record["request_sha256"] != message_digest(request)
        ):
            raise RuntimeError("Replacement release observation has another request")
        if record["status"] == "settled":
            return record["resource_id"]
        if record["status"] == "intent":
            return None
        if record["status"] != "accepted":
            raise RuntimeError("Replacement cloud receipt remains uncertain")
        request_name = (
            "CreateInstanceRequest" if label == "create-candidate" else "DeleteInstanceRequest"
        )
        if record.get("request_type", request_name) != request_name:
            raise RuntimeError("Replacement release observation has another request")
        reference = self._operations.ref(request_name, record.get("cloud_operation_id"))
        operation = reference.poll_once(ReadPolicy(request_kwargs=vm_ha_request_kwargs))
        outcome = operation_outcome(operation)
        if outcome is OperationOutcome.PENDING:
            return None
        if outcome is not OperationOutcome.SUCCEEDED:
            raise RuntimeError("Replacement cloud receipt is not confirmed successful")
        return operation_resource_id(operation, identify_resource=resource_id)

    def pending_compute(self, label: str, request: Any) -> bool:
        tx = self.journal.state["transaction"]
        record = self.records.get(
            effect_key(tx["approval"], self.member_index, label, self.operation_scope)
        )
        return bool(
            record
            and record["label"] == label
            and record["status"] in {"intent", "accepted"}
            and record["request_type"] == type(request).__name__
            and record["request_sha256"] == message_digest(request)
        )

    def candidate_boot_receipt(self) -> str | None:
        """Read completed boot ownership without calling the settlement owner."""
        tx = self.journal.state["transaction"]
        record = self.records.get(
            effect_key(
                tx["approval"], self.member_index, "create-candidate-boot", self.operation_scope
            )
        )
        if record is None or record["status"] != "settled":
            return None
        if (
            record["label"] != "create-candidate-boot"
            or record["request_type"] != "CreateDiskRequest"
        ):
            raise RuntimeError("Candidate disk receipt differs from its owner")
        return record["resource_id"]

    def _finish(self, record: dict, operation: Any) -> str:
        if operation_id(operation) != record["cloud_operation_id"]:
            raise RuntimeError("Replacement operation identity changed")
        wait_vm_ha_operation(operation)
        try:
            outcome = operation_outcome(operation)
        except OperationStatusError as error:
            # An unreadable result is neither success nor a durable failure: the
            # receipt stays accepted and no status code is consulted.
            raise RuntimeError("Replacement cloud operation is not confirmed successful") from error
        if outcome is not OperationOutcome.SUCCEEDED:
            code = terminal_failure_code(operation)
            if code is not None:
                record.update(status="failed", failure={"kind": "operation", "code": code})
                self.journal.save()
                raise CloudOperationRejected(
                    "Cloud operation failed; independently verify effects and review a successor"
                )
            raise RuntimeError("Replacement cloud operation is not confirmed successful")
        identifier = operation_resource_id(operation, identify_resource=resource_id)
        record["status"] = "settled"
        record["resource_id"] = identifier
        self.journal.save()
        return identifier

    def _submit(self, record: dict, key: str, request: Any) -> Any:
        if self.admit_request is not None:
            self.admit_request(request)
        # Persist submission provenance before transport. A later rejection of
        # an uncertain replay cannot prove the original request had no effects.
        record["submission_count"] = record.get("submission_count", 1) + 1
        record["single_attempt"] = record.get("single_attempt") is True
        self.journal.save()
        request_options = vm_ha_request_kwargs(key)
        request_options["retries"] = 0
        try:
            operation = self._operations.submit(request, **request_options)
        except Exception as error:
            # An owner's extra terminal codes apply only to the first submission:
            # a replay after an uncertain attempt cannot prove the original
            # request had no effect, so it keeps the classification above.
            code = rejection_code(error) or next(
                (
                    extra
                    for extra in sorted(self.terminal_rejections.get(type(request).__name__, ()))
                    if record["submission_count"] == 1
                    and nebius_request_error_code_is(error, extra)
                ),
                None,
            )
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

    def settle(self, *, require_success: bool = True) -> None:
        from google.protobuf.json_format import ParseDict  # type: ignore[import-untyped]

        replayable = REPLAYABLE_REQUESTS
        if self.restore_request is not None:
            replayable = replayable | {"CreateInstanceRequest"}
        for key, record in self.records.items():
            if record["status"] == "intent" and (
                self.restore_request is not None or record.get("request_type") in replayable
            ):
                if self.restore_request is not None:
                    request = self.restore_request(record)
                    request_name = type(request).__name__
                    if request_name not in replayable:
                        raise KeyError(request_name)
                    action = MUTATIONS[request_name]
                else:
                    action = MUTATIONS[record["request_type"]]
                    request = action.new_request()
                    ParseDict(record["request_metadata"], request.__pb2_message__)
                    if record["request_type"] == "UpdateInstanceRequest":
                        request = restore_compute_update(
                            record, self.get_instance(request.metadata.id)
                        )
                if message_digest(request) != record["request_sha256"]:
                    raise RuntimeError(
                        "Replacement request reconstruction changed; retain the checkpoint"
                    )
                try:
                    operation = self._submit(record, key, request)
                    self._finish(record, operation)
                except CloudOperationRejected:
                    if require_success:
                        raise
            elif record["status"] == "accepted":
                request_name = record.get("request_type")
                if request_name is not None and self.restore_request is not None:
                    # The stored type selects the reopening service, so it must
                    # agree with the approved request rebuilt from trusted
                    # evidence. The digest covers bytes only, not the type.
                    request = self.restore_request(record)
                    if message_digest(request) != record["request_sha256"]:
                        raise RuntimeError(
                            "Replacement request reconstruction changed; retain the checkpoint"
                        )
                    if type(request).__name__ != request_name:
                        raise RuntimeError(
                            "Accepted cloud receipt type differs from its approved request"
                        )
                elif request_name is None and self.restore_request is not None:
                    # Compute creation deliberately omits its private bootstrap
                    # from the receipt. Its approved owner can prove the exact
                    # original request without resubmitting it.
                    request = self.restore_request(record)
                    if message_digest(request) != record["request_sha256"]:
                        raise RuntimeError(
                            "Replacement request reconstruction changed; retain the checkpoint"
                        )
                    request_name = type(request).__name__
                elif (
                    request_name is None
                    and "request_metadata" not in record
                    and record["label"] == "create-candidate"
                    and key
                    == effect_key(
                        self.journal.state["transaction"]["approval"],
                        self.member_index,
                        "create-candidate",
                        self.operation_scope,
                    )
                ):
                    # The replacement owner's canonical creation effect also
                    # excludes bootstrap data. Its exact journal key binds the
                    # originating service; operation ID prefixes never do.
                    request_name = "CreateInstanceRequest"
                if request_name != "CreateInstanceRequest" and request_name not in replayable:
                    raise RuntimeError("Accepted cloud effect has no operation service binding")
                identifier = record.get("cloud_operation_id")
                reference = self._operations.ref(request_name, identifier)
                operation = reference.poll_once(ReadPolicy(request_kwargs=vm_ha_request_kwargs))
                try:
                    self._finish(record, operation)
                except CloudOperationRejected:
                    if require_success:
                        raise
        if require_success and any(
            record["status"] in {"rejected", "failed"} for record in self.records.values()
        ):
            raise CloudOperationRejected(
                "Cloud effect failed; retain its receipt and review a successor operation"
            )

    def mutate(
        self,
        label: str,
        request: Any,
        *,
        allow_terminal_predecessors: bool = False,
    ) -> str:
        transaction = self.journal.state["transaction"]
        key = effect_key(transaction["approval"], self.member_index, label, self.operation_scope)
        signature = message_digest(request)
        self.settle(require_success=not allow_terminal_predecessors)
        record = self.records.get(key)
        if record is not None:
            if record["label"] != label:
                raise RuntimeError("Replacement effect identity changed")
            if record["request_sha256"] != signature:
                raise RuntimeError(
                    "Replacement request changed; preserve resources and recover its original intent"
                )
            if record["status"] == "settled":
                return record["resource_id"]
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
            if type(request).__name__ != "CreateInstanceRequest":
                from google.protobuf.json_format import (
                    MessageToDict,  # type: ignore[import-untyped]
                )

                metadata = MessageToDict(request.__pb2_message__, preserving_proto_field_name=True)
                specification = metadata.get("spec", {})
                if type(request).__name__ == "CreateAuthPublicKeyRequest":
                    public_key = specification.pop("data")
                    record["public_key_sha256"] = hashlib.sha256(public_key.encode()).hexdigest()
                user_data = specification.pop("cloud_init_user_data", None)
                if user_data:
                    record["user_data_source"] = request.metadata.id
                record.update(request_type=type(request).__name__, request_metadata=metadata)
            self.records[key] = record
            self.journal.save()
        operation = self._submit(record, key, request)
        return self._finish(record, operation)

    def completed(self, label: str) -> str | None:
        self.settle()
        transaction = self.journal.state["transaction"]
        key = effect_key(transaction["approval"], self.member_index, label, self.operation_scope)
        record = self.records.get(key)
        return record["resource_id"] if record and record["status"] == "settled" else None

    def get_instance(self, identifier: str, *, absent_ok: bool = False) -> Any:
        try:
            instance = self.services.compute.get_instance(
                instance_id=identifier, policy=VM_HA_EXACT_READ
            )
        except NebiusIdentityError:
            raise RuntimeError("Replacement Compute identity is foreign") from None
        except Exception as error:
            if absent_ok and nebius_request_error_code_is(error, "NOT_FOUND"):
                return None
            raise
        if not Scope(self.journal.project).owns(instance):
            raise RuntimeError("Replacement Compute identity is foreign")
        return instance

    def require_stopped(self, identifier: str) -> Any:
        instance = self.get_instance(identifier)
        if instance_cloud_state(instance) is not InstanceCloudState.STOPPED:
            raise RuntimeError("Former Compute must be authoritatively Stopped")
        return instance

    def stop(self, identifier: str, label: str) -> None:

        self.mutate(
            label,
            compute_requests.STOP_INSTANCE.new_request(id=identifier),
        )
        self.require_stopped(identifier)

    def update(self, instance: Any, label: str, edit: Callable[[Any, Any], None]) -> None:

        metadata = clone_nebius_sdk_message(instance.metadata)
        spec = clone_nebius_sdk_message(instance.spec)
        if metadata.resource_version <= 0:
            raise RuntimeError("Replacement mutation requires a positive Compute revision")
        edit(metadata, spec)
        self.mutate(
            label,
            compute_requests.UPDATE_INSTANCE.new_request(metadata=metadata, spec=spec),
        )

    def detach_public(self, identifier: str, allocation_ids: tuple[str, ...], label: str) -> None:
        instance = self.require_stopped(identifier)
        if self.completed(label) is not None:
            if any(
                nic.public_ip_address.allocation_id in allocation_ids
                for nic in instance.spec.network_interfaces
            ):
                raise RuntimeError("Settled public allocation detachment no longer holds")
            return

        def edit(metadata: Any, spec: Any) -> None:
            interfaces = list(spec.network_interfaces)
            observed = tuple(str(nic.public_ip_address.allocation_id) for nic in interfaces)
            if observed != allocation_ids:
                raise RuntimeError("Public allocation attachment changed before cutover")
            for nic in interfaces:
                nic.public_ip_address = None
            spec.network_interfaces = interfaces

        self.update(instance, label, edit)
        observed = self.require_stopped(identifier)
        if any(
            nic.public_ip_address.allocation_id in allocation_ids
            for nic in observed.spec.network_interfaces
        ):
            raise RuntimeError("Former public allocation attachment did not detach")

    def pin_public(self, identifier: str, allocation_ids: tuple[str, ...]) -> None:

        self.settle()
        instance = self.get_instance(identifier)
        observed = single_nic_status(instance)
        if (observed.public_ip_address.allocation_id,) != allocation_ids:
            raise RuntimeError("Source public allocation changed before retention")
        if self.completed("pin-source-public") is None:

            def edit(metadata: Any, spec: Any) -> None:
                interfaces = list(spec.network_interfaces)
                interfaces[0].public_ip_address = compute_requests.static_public_ip(
                    allocation_ids[0]
                )
                spec.network_interfaces = interfaces

            self.update(instance, "pin-source-public", edit)
        allocation = self.services.vpc.get_allocation(
            allocation_id=allocation_ids[0], policy=VM_HA_EXACT_READ
        )
        assignment = allocation.status.assignment.network_interface
        if (
            not allocation.status.static
            or getattr(allocation.status.state, "name", "") != "ASSIGNED"
            or assignment.instance_id != identifier
            or assignment.name != observed.name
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
            if str(instance.spec.boot_disk.existing_disk.id) != old_disk:
                raise RuntimeError("Retired Compute boot disk attachment changed")
            self.mutate(
                "retire-compute",
                compute_requests.DELETE_INSTANCE.new_request(id=old_compute),
            )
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
            if nebius_request_error_code_is(error, "NOT_FOUND"):
                return
            raise
        if not Scope(self.journal.project).owns(disk):
            raise RuntimeError("Retired boot disk ownership is foreign")
        member = self.journal.state["transaction"]["plan"]["members"][self.member_index]
        if disk.metadata.labels.get(LOGICAL_LABEL) != member[
            "logical_name"
        ] or disk.metadata.labels.get(ROLE_LABEL) not in {"boot", "candidate-boot"}:
            raise RuntimeError(
                "Retired boot disk ownership evidence changed; the disk was retained"
            )
        self.mutate(
            "retire-boot-disk",
            compute_requests.DELETE_DISK.new_request(id=old_disk),
        )
        try:
            self.services.compute.get_disk(disk_id=old_disk, policy=VM_HA_EXACT_READ)
        except NebiusIdentityError:
            raise RuntimeError("Retired boot disk deletion is unconfirmed") from None
        except Exception as error:
            if nebius_request_error_code_is(error, "NOT_FOUND"):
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
        desired: dict[str, Any],
        security_groups: list[dict[str, Any]],
        cloud_init: str,
    ) -> str:

        from .vm_ha_identity import require_cloud_init_size

        require_cloud_init_size(cloud_init)
        if len(security_groups) != 1:
            raise RuntimeError("Candidate creation requires the supported single NIC topology")
        source = security_groups[0]
        interface = compute_requests.network_interface(
            name=source["name"],
            subnet=source["subnet_id"],
            private_allocation=None,
            public_allocation=public_allocation,
            group_ids=source["explicit_ids"],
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
            dict(candidate.metadata.labels) != self.labels(logical, "candidate")
            or candidate.spec.boot_disk.existing_disk.id != disk_id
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

        instance = self.get_instance(identifier)
        if self.completed(label) is None:

            def edit(metadata: Any, spec: Any) -> None:
                interfaces = list(spec.network_interfaces)
                if len(interfaces) != len(allocation_ids):
                    raise RuntimeError("Candidate NIC set changed before allocation transfer")
                for nic, allocation in zip(interfaces, allocation_ids, strict=True):
                    nic.public_ip_address = compute_requests.static_public_ip(allocation)
                spec.network_interfaces = interfaces

            self.update(instance, label, edit)
        candidate = self.get_instance(identifier)
        if (
            tuple(nic.public_ip_address.allocation_id for nic in candidate.spec.network_interfaces)
            != allocation_ids
        ):
            raise RuntimeError("Candidate public allocation transfer did not verify")

    def rename(self, identifier: str, name: str, *, logical: str, role: str, label: str) -> None:
        instance = self.get_instance(identifier)
        if self.completed(label) is None:

            def edit(metadata: Any, spec: Any) -> None:
                metadata.name = name
                metadata.labels = {**dict(metadata.labels), **self.labels(logical, role)}

            self.update(instance, label, edit)
        observed = self.get_instance(identifier)
        if observed.metadata.name != name or any(
            observed.metadata.labels.get(key) != value
            for key, value in self.labels(logical, role).items()
        ):
            raise RuntimeError("Replacement logical member publication did not verify")
