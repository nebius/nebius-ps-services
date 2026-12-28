"""Exact Nebius mutations for the staged replacement journal.

Resource observations never substitute for settling an accepted operation.
Requests are replayable only with the same request hash and idempotency key.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping
from typing import Any, Protocol

from .replacement import digest
from .vm_ha_cloud import (
    InstanceCloudState,
    clone_nebius_sdk_message,
    instance_cloud_state,
    nebius_request_error_code_is,
    operation_status_lookup_unsupported,
    vm_ha_request_kwargs,
    wait_vm_ha_operation,
)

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


def message_digest(message: Any) -> str:
    protobuf = getattr(message, "__pb2_message__", None)
    if protobuf is None:
        raise TypeError("Replacement requires generated Nebius protobuf messages")
    return hashlib.sha256(protobuf.SerializeToString(deterministic=True)).hexdigest()


def restore_compute_update(record: dict, current: Any) -> Any:
    """Reconstruct the exact approved request without journaling private bytes.

    JSON omits protobuf fields newer than the pinned SDK. Recover opaque
    metadata and specification from the same Compute identity, then restore
    their original known fields. The original binary hash must still match every byte;
    a changed or unavailable field never permits a different request.
    """
    from google.protobuf.json_format import ParseDict  # type: ignore[import-untyped]
    from nebius.api.nebius.compute.v1 import UpdateInstanceRequest

    request = UpdateInstanceRequest()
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


def require_free_temporary(allocation: Any, labels: dict[str, str]) -> None:
    from nebius.api.nebius.vpc.v1 import AllocationStatus

    if dict(allocation.metadata.labels) != labels:
        raise RuntimeError("Temporary allocation ownership changed; cleanup is pending")
    status = allocation.status
    if status.state != AllocationStatus.State.ALLOCATED or status.check_presence("assignment"):
        raise RuntimeError("Temporary management allocation is not confirmed unassigned")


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
    ) -> None:
        self.sdk, self.journal = sdk, journal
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
        from nebius.api.nebius.common.v1 import GetByNameRequest
        from nebius.api.nebius.compute.v1 import InstanceServiceClient

        tx = self.journal.state["transaction"]
        member = tx["plan"]["members"][self.member_index]
        record = self.records.get(
            effect_key(tx["approval"], self.member_index, "create-candidate", self.operation_scope)
        )
        if record and (record["status"] != "intent" or record.get("submission_count") != 0):
            raise RuntimeError("Candidate create is still pending")
        try:
            InstanceServiceClient(self.sdk).get_by_name(
                GetByNameRequest(parent_id=self.journal.project, name=member["candidate_name"]),
                **vm_ha_request_kwargs(),
            ).wait()
        except Exception as error:
            if nebius_request_error_code_is(error, "NOT_FOUND"):
                return
            raise
        raise RuntimeError("Replacement candidate name is occupied")

    def _recover_candidate(self, record: dict) -> tuple[str, str]:
        """Prove one lost private create without persisting or replaying user data."""
        from nebius.api.nebius.common.v1 import GetByNameRequest
        from nebius.api.nebius.compute.v1 import CreateInstanceRequest, InstanceServiceClient

        from .compute_history import operations, require_success

        tx = self.journal.state["transaction"]
        plan = tx["plan"]
        member = plan["members"][self.member_index]
        key = effect_key(
            tx["approval"], self.member_index, "create-candidate", self.operation_scope
        )
        if (
            self.records.get(key) is not record
            or record["label"] != "create-candidate"
            or record.get("request_type")
            or record.get("request_metadata")
            or record["status"] not in {"intent", "accepted"}
        ):
            raise RuntimeError("Candidate has no matching private creation receipt")
        client = InstanceServiceClient(self.sdk)
        try:
            found = client.get_by_name(
                GetByNameRequest(parent_id=self.journal.project, name=member["candidate_name"]),
                **vm_ha_request_kwargs(),
            ).wait()
        except Exception as error:
            if nebius_request_error_code_is(error, "NOT_FOUND"):
                raise RuntimeError(
                    "Candidate creation is uncertain. Retain the checkpoint"
                ) from None
            raise
        identifier = resource_id(found)
        creations = []
        for raw in operations(client.operation_service(), identifier):
            created = CreateInstanceRequest()
            if raw.request.Unpack(created.__pb2_message__):
                creations.append((raw, created))
        if len(creations) != 1:
            raise RuntimeError("Candidate creation has no unique Compute operation")
        ((operation, request),) = creations
        require_success(operation)
        if (
            record["status"] == "accepted"
            and operation.id != record["cloud_operation_id"]
            or message_digest(request) != record["request_sha256"]
        ):
            raise RuntimeError("Candidate creation does not match the approved request")

        def allocation(label: str) -> str:
            receipt = self.records.get(
                effect_key(tx["approval"], self.member_index, label, self.operation_scope)
            )
            if (
                not receipt
                or receipt.get("label") != label
                or receipt.get("request_type") != "CreateAllocationRequest"
                or receipt.get("status") != "settled"
                or not receipt.get("resource_id")
            ):
                raise RuntimeError("Candidate has no settled allocation receipt")
            return receipt["resource_id"]

        disk = self.candidate_boot_receipt()
        management = allocation("create-management-allocation")
        primary = None if plan["vm_ha"] else allocation("create-candidate-primary")
        (expected,) = member["desired_security_groups"]
        for resource in (request, found):
            (nic,) = resource.spec.network_interfaces
            if (
                resource.metadata.parent_id != self.journal.project
                or resource.metadata.name != member["candidate_name"]
                or dict(resource.metadata.labels)
                != self.labels(member["logical_name"], "candidate")
                or not disk
                or resource.spec.boot_disk.existing_disk.id != disk
                or nic.name != expected["name"]
                or nic.subnet_id != expected["subnet_id"]
                or sorted(item.id for item in nic.security_groups)
                != sorted(expected["explicit_ids"])
            ):
                raise RuntimeError("Candidate recovery evidence differs from the approved member")
        requested = request.spec.network_interfaces[0]
        observed = single_nic_status(found)
        if (
            requested.public_ip_address.allocation_id != management
            or getattr(observed.public_ip_address, "allocation_id", None) != management
            or (requested.ip_address.allocation_id or None) != primary
            or primary
            and observed.ip_address.allocation_id != primary
        ):
            raise RuntimeError("Candidate allocation differs from its creation receipts")
        return operation.id, identifier

    def _settle_candidate(self, record: dict) -> str:
        operation_id, identifier = self._recover_candidate(record)
        record.update(status="settled", cloud_operation_id=operation_id, resource_id=identifier)
        self.journal.save()
        return identifier

    def observe_compute_completion(self, label: str, *, request: Any = None) -> str | None:
        """Read an accepted receipt without settlement, replay or journal writes."""
        from nebius.api.nebius.common.v1 import GetOperationRequest
        from nebius.api.nebius.compute.v1 import InstanceServiceClient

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
            if (
                label == "create-candidate"
                and request is None
                and record.get("submission_count") != 0
            ):
                return self._recover_candidate(record)[1]
            return None
        if record["status"] != "accepted":
            raise RuntimeError("Replacement cloud receipt remains uncertain")
        try:
            operation = (
                InstanceServiceClient(self.sdk)
                .operation_service()
                .get(
                    GetOperationRequest(id=record["cloud_operation_id"]),
                    **vm_ha_request_kwargs(),
                )
                .wait()
            )
        except Exception as error:
            if (
                label != "create-candidate"
                or request is not None
                or not operation_status_lookup_unsupported(error)
            ):
                raise
            return self._recover_candidate(record)[1]
        if (
            str(operation.id) != record["cloud_operation_id"]
            or operation.done()
            and not operation.successful()
        ):
            raise RuntimeError("Replacement cloud receipt is not confirmed successful")
        if not operation.done():
            return None
        return resource_id(getattr(getattr(operation, "result", None), "resource", None)) or str(
            getattr(operation, "resource_id", "") or ""
        )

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
        if str(getattr(operation, "id", "") or "") != record["cloud_operation_id"]:
            raise RuntimeError("Replacement operation identity changed")
        wait_vm_ha_operation(operation)
        successful = getattr(operation, "successful", None)
        if not callable(successful) or not successful():
            done = getattr(operation, "done", None)
            status = getattr(operation, "status", None)
            code = getattr(
                getattr(status() if callable(status) else None, "code", None), "name", None
            )
            if callable(done) and done() and isinstance(code, str) and code != "OK":
                record.update(status="failed", failure={"kind": "operation", "code": code})
                self.journal.save()
                raise CloudOperationRejected(
                    "Cloud operation failed; independently verify effects and review a successor"
                )
            raise RuntimeError("Replacement cloud operation is not confirmed successful")
        identifier = resource_id(
            getattr(getattr(operation, "result", None), "resource", None)
        ) or str(getattr(operation, "resource_id", "") or "")
        record["status"] = "settled"
        record["resource_id"] = identifier
        self.journal.save()
        return identifier

    def _admit_temporary_delete(self, key: str, record: dict, request: Any) -> None:
        from nebius.api.nebius.vpc.v1 import AllocationServiceClient, GetAllocationRequest

        tx = self.journal.state["transaction"]
        index = tx["member"]
        if (
            tx["pending"] != "verify-retired"
            or key != effect_key(tx["approval"], index, "delete-temporary-allocation")
            or request.id != tx["results"][f"{index}:prepare"]["temporary_allocation_id"]
        ):
            raise RuntimeError("Temporary allocation delete lacks exact member authority")
        try:
            current = (
                AllocationServiceClient(self.sdk)
                .get(GetAllocationRequest(id=request.id), **vm_ha_request_kwargs())
                .wait()
            )
        except Exception as error:
            # Only a previously dispatched request may recover an absent allocation
            # by repeating the original idempotency key.
            if not record.get("submission_count") or not nebius_request_error_code_is(
                error, "NOT_FOUND"
            ):
                raise
            return
        logical = tx["plan"]["members"][index]["logical_name"]
        if resource_id(current) != request.id or current.metadata.parent_id != self.journal.project:
            raise RuntimeError("Temporary allocation identity changed")
        require_free_temporary(current, self.labels(logical, "temporary-management"))

    def _submit(self, record: dict, key: str, request: Any, submit: Callable[..., Any]) -> Any:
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
            or type(request).__name__ in {"CreateRouteRequest", "DeleteRouteRequest"}
        ):
            from .replacement_routes import admit_submission

            admit_submission(self, key, record, request)
        # Persist submission provenance before transport. A later rejection of
        # an uncertain replay cannot prove the original request had no effects.
        record["submission_count"] = record.get("submission_count", 1) + 1
        record["single_attempt"] = record.get("single_attempt") is True
        self.journal.save()
        request_options = vm_ha_request_kwargs(key)
        request_options["retries"] = 0
        try:
            operation = submit(request, **request_options).wait()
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
        identifier = str(getattr(operation, "id", "") or "")
        if not identifier:
            raise RuntimeError("Replacement mutation returned no operation receipt")
        record.update(status="accepted", cloud_operation_id=identifier)
        self.journal.save()
        return operation

    def settle(self, *, require_success: bool = True) -> None:
        import nebius.api.nebius.compute.v1 as compute
        import nebius.api.nebius.iam.v1 as iam
        import nebius.api.nebius.vpc.v1 as vpc
        from google.protobuf.json_format import ParseDict  # type: ignore[import-untyped]
        from nebius.api.nebius.common.v1 import GetOperationRequest

        replayable = {
            "StopInstanceRequest": (
                compute.StopInstanceRequest,
                compute.InstanceServiceClient,
                "stop",
            ),
            "StartInstanceRequest": (
                compute.StartInstanceRequest,
                compute.InstanceServiceClient,
                "start",
            ),
            "UpdateInstanceRequest": (
                compute.UpdateInstanceRequest,
                compute.InstanceServiceClient,
                "update",
            ),
            "DeleteInstanceRequest": (
                compute.DeleteInstanceRequest,
                compute.InstanceServiceClient,
                "delete",
            ),
            "CreateDiskRequest": (compute.CreateDiskRequest, compute.DiskServiceClient, "create"),
            "DeleteDiskRequest": (compute.DeleteDiskRequest, compute.DiskServiceClient, "delete"),
            "CreateAllocationRequest": (
                vpc.CreateAllocationRequest,
                vpc.AllocationServiceClient,
                "create",
            ),
            "DeleteAllocationRequest": (
                vpc.DeleteAllocationRequest,
                vpc.AllocationServiceClient,
                "delete",
            ),
            "CreateSecurityGroupRequest": (
                vpc.CreateSecurityGroupRequest,
                vpc.SecurityGroupServiceClient,
                "create",
            ),
            "DeleteSecurityGroupRequest": (
                vpc.DeleteSecurityGroupRequest,
                vpc.SecurityGroupServiceClient,
                "delete",
            ),
            "CreateSecurityRuleRequest": (
                vpc.CreateSecurityRuleRequest,
                vpc.SecurityRuleServiceClient,
                "create",
            ),
            "DeleteSecurityRuleRequest": (
                vpc.DeleteSecurityRuleRequest,
                vpc.SecurityRuleServiceClient,
                "delete",
            ),
            "UpdateRouteRequest": (vpc.UpdateRouteRequest, vpc.RouteServiceClient, "update"),
            "CreateRouteRequest": (vpc.CreateRouteRequest, vpc.RouteServiceClient, "create"),
            "DeleteRouteRequest": (vpc.DeleteRouteRequest, vpc.RouteServiceClient, "delete"),
            "CreateRouteTableRequest": (
                vpc.CreateRouteTableRequest,
                vpc.RouteTableServiceClient,
                "create",
            ),
            "UpdateSubnetRequest": (vpc.UpdateSubnetRequest, vpc.SubnetServiceClient, "update"),
            "CreateSubnetRequest": (vpc.CreateSubnetRequest, vpc.SubnetServiceClient, "create"),
            "UpdatePoolRequest": (vpc.UpdatePoolRequest, vpc.PoolServiceClient, "update"),
            "CreateServiceAccountRequest": (
                iam.CreateServiceAccountRequest,
                iam.ServiceAccountServiceClient,
                "create",
            ),
            "CreateGroupRequest": (iam.CreateGroupRequest, iam.GroupServiceClient, "create"),
            "CreateGroupMembershipRequest": (
                iam.CreateGroupMembershipRequest,
                iam.GroupMembershipServiceClient,
                "create",
            ),
            "CreateAccessPermitRequest": (
                iam.CreateAccessPermitRequest,
                iam.AccessPermitServiceClient,
                "create",
            ),
            "CreateAuthPublicKeyRequest": (
                iam.CreateAuthPublicKeyRequest,
                iam.AuthPublicKeyServiceClient,
                "create",
            ),
        }
        if self.restore_request is not None:
            # Only an owner that reconstructs and revalidates the approved
            # bootstrap can replay Compute creation. Never persist user-data.
            replayable["CreateInstanceRequest"] = (
                compute.CreateInstanceRequest,
                compute.InstanceServiceClient,
                "create",
            )
        for key, record in self.records.items():
            if (
                record["status"] == "intent"
                and record["label"] == "complete-candidate"
                and self.journal.state["transaction"]["plan"]["vm_ha"]
            ):
                # Only rename() can reprove the current lock, alias and binding.
                # Accepted operations still use ordinary read-only settlement.
                continue
            if record["status"] == "intent" and (
                self.restore_request is not None or record.get("request_type") in replayable
            ):
                if self.restore_request is not None:
                    request = self.restore_request(record)
                    _, service_type, method = replayable[type(request).__name__]
                else:
                    request_type, service_type, method = replayable[record["request_type"]]
                    request = request_type()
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
                    operation = self._submit(
                        record, key, request, getattr(service_type(self.sdk), method)
                    )
                    self._finish(record, operation)
                except CloudOperationRejected:
                    if require_success:
                        raise
            elif record["status"] == "accepted":
                request_name = record.get("request_type")
                if request_name is None and self.restore_request is not None:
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
                if request_name == "CreateInstanceRequest":
                    service_type = compute.InstanceServiceClient
                elif request_name in replayable:
                    _, service_type, _ = replayable[request_name]
                else:
                    raise RuntimeError("Accepted cloud effect has no operation service binding")
                try:
                    operation = (
                        service_type(self.sdk)
                        .operation_service()
                        .get(
                            GetOperationRequest(id=record["cloud_operation_id"]),
                            **vm_ha_request_kwargs(),
                        )
                        .wait()
                    )
                except Exception as error:
                    if (
                        self.restore_request is not None
                        or record["label"] != "create-candidate"
                        or not operation_status_lookup_unsupported(error)
                    ):
                        raise
                    self._settle_candidate(record)
                    continue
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
        submit: Callable[..., Any],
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
        operation = self._submit(record, key, request, submit)
        return self._finish(record, operation)

    def completed(self, label: str) -> str | None:
        self.settle()
        return self.settled_resource(label)

    def settled_resource(self, label: str) -> str | None:
        """Read only, including from a transport admission callback."""
        transaction = self.journal.state["transaction"]
        key = effect_key(transaction["approval"], self.member_index, label, self.operation_scope)
        record = self.records.get(key)
        return (
            record["resource_id"]
            if record and record["label"] == label and record["status"] == "settled"
            else None
        )

    def get_instance(self, identifier: str, *, absent_ok: bool = False) -> Any:
        from nebius.api.nebius.compute.v1 import GetInstanceRequest, InstanceServiceClient

        try:
            instance = (
                InstanceServiceClient(self.sdk)
                .get(GetInstanceRequest(id=identifier), **vm_ha_request_kwargs())
                .wait()
            )
        except Exception as error:
            if absent_ok and nebius_request_error_code_is(error, "NOT_FOUND"):
                return None
            raise
        if (
            resource_id(instance) != identifier
            or instance.metadata.parent_id != self.journal.project
        ):
            raise RuntimeError("Replacement Compute identity is foreign")
        return instance

    def require_stopped(self, identifier: str) -> Any:
        instance = self.get_instance(identifier)
        if instance_cloud_state(instance) is not InstanceCloudState.STOPPED:
            raise RuntimeError("Former Compute must be authoritatively Stopped")
        return instance

    def stop(self, identifier: str, label: str) -> None:
        from nebius.api.nebius.compute.v1 import InstanceServiceClient, StopInstanceRequest

        self.mutate(label, StopInstanceRequest(id=identifier), InstanceServiceClient(self.sdk).stop)
        self.require_stopped(identifier)

    def update(self, instance: Any, label: str, edit: Callable[[Any, Any], None]) -> None:
        from nebius.api.nebius.compute.v1 import InstanceServiceClient, UpdateInstanceRequest

        metadata = clone_nebius_sdk_message(instance.metadata)
        spec = clone_nebius_sdk_message(instance.spec)
        if metadata.resource_version <= 0:
            raise RuntimeError("Replacement mutation requires a positive Compute revision")
        edit(metadata, spec)
        self.mutate(
            label,
            UpdateInstanceRequest(metadata=metadata, spec=spec),
            InstanceServiceClient(self.sdk).update,
        )

    def detach_public(self, identifier: str, allocation_ids: tuple[str, ...], label: str) -> None:
        instance = self.require_stopped(identifier)
        if self.completed(label) is None:

            def edit(metadata: Any, spec: Any) -> None:
                interfaces = list(spec.network_interfaces)
                if (
                    tuple(
                        getattr(nic.public_ip_address, "allocation_id", None) for nic in interfaces
                    )
                    != allocation_ids
                ):
                    raise RuntimeError("Public allocation attachment changed before cutover")
                for nic in interfaces:
                    nic.public_ip_address = None
                spec.network_interfaces = interfaces

            self.update(instance, label, edit)
            instance = self.require_stopped(identifier)
        # A detached optional message is absent, not an empty PublicIPAddress.
        # Require the same NIC count and no replacement address on either readback.
        interfaces = list(instance.spec.network_interfaces)
        if len(interfaces) != len(allocation_ids) or any(
            nic.public_ip_address is not None for nic in interfaces
        ):
            raise RuntimeError("Settled public allocation detachment no longer holds")

    def pin_public(self, identifier: str, allocation_ids: tuple[str, ...]) -> None:
        from nebius.api.nebius.compute.v1 import PublicIPAddress
        from nebius.api.nebius.vpc.v1 import AllocationServiceClient, GetAllocationRequest

        self.settle()
        instance = self.get_instance(identifier)
        observed = single_nic_status(instance)
        if (observed.public_ip_address.allocation_id,) != allocation_ids:
            raise RuntimeError("Source public allocation changed before retention")
        if self.completed("pin-source-public") is None:

            def edit(metadata: Any, spec: Any) -> None:
                interfaces = list(spec.network_interfaces)
                interfaces[0].public_ip_address = PublicIPAddress(
                    allocation_id=allocation_ids[0], static=True
                )
                spec.network_interfaces = interfaces

            self.update(instance, "pin-source-public", edit)
        allocation = (
            AllocationServiceClient(self.sdk)
            .get(GetAllocationRequest(id=allocation_ids[0]), **vm_ha_request_kwargs())
            .wait()
        )
        assignment = allocation.status.assignment.network_interface
        if (
            resource_id(allocation) != allocation_ids[0]
            or not allocation.status.static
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
        from nebius.api.nebius.compute.v1 import (
            DeleteDiskRequest,
            DeleteInstanceRequest,
            DiskServiceClient,
            GetDiskRequest,
            InstanceServiceClient,
        )

        self.settle()
        candidate_verified()
        instance = self.get_instance(old_compute, absent_ok=True)
        if instance is not None:
            self.require_stopped(old_compute)
            if str(instance.spec.boot_disk.existing_disk.id) != old_disk:
                raise RuntimeError("Retired Compute boot disk attachment changed")
            self.mutate(
                "retire-compute",
                DeleteInstanceRequest(id=old_compute),
                InstanceServiceClient(self.sdk).delete,
            )
        if self.get_instance(old_compute, absent_ok=True) is not None:
            raise RuntimeError("Retired Compute deletion is unconfirmed")
        if not owned_disk:
            return
        candidate_verified()
        service = DiskServiceClient(self.sdk)
        try:
            disk = service.get(GetDiskRequest(id=old_disk), **vm_ha_request_kwargs()).wait()
        except Exception as error:
            if nebius_request_error_code_is(error, "NOT_FOUND"):
                return
            raise
        if resource_id(disk) != old_disk or disk.metadata.parent_id != self.journal.project:
            raise RuntimeError("Retired boot disk ownership is foreign")
        member = self.journal.state["transaction"]["plan"]["members"][self.member_index]
        if disk.metadata.labels.get(LOGICAL_LABEL) != member[
            "logical_name"
        ] or disk.metadata.labels.get(ROLE_LABEL) not in {"boot", "candidate-boot"}:
            raise RuntimeError(
                "Retired boot disk ownership evidence changed; the disk was retained"
            )
        self.mutate("retire-boot-disk", DeleteDiskRequest(id=old_disk), service.delete)
        try:
            service.get(GetDiskRequest(id=old_disk), **vm_ha_request_kwargs()).wait()
        except Exception as error:
            if nebius_request_error_code_is(error, "NOT_FOUND"):
                return
            raise
        raise RuntimeError("Retired boot disk deletion is unconfirmed")

    def create_disk(
        self, *, name: str, image_id: str, desired: dict[str, Any], logical: str
    ) -> str:
        from nebius.api.nebius.common.v1 import ResourceMetadata
        from nebius.api.nebius.compute.v1 import CreateDiskRequest, DiskServiceClient, DiskSpec

        request = CreateDiskRequest(
            metadata=ResourceMetadata(
                name=name,
                parent_id=self.journal.project,
                labels=self.labels(logical, "candidate-boot"),
            ),
            spec=DiskSpec(
                source_image_id=image_id,
                size_gibibytes=desired["disk_gb"],
                type=desired["disk_type"],
                block_size_bytes=desired["disk_block_bytes"],
            ),
        )
        identifier = self.mutate(
            "create-candidate-boot", request, DiskServiceClient(self.sdk).create
        )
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
        from nebius.api.nebius.common.v1 import ResourceMetadata
        from nebius.api.nebius.vpc.v1 import (
            AllocationServiceClient,
            AllocationSpec,
            CreateAllocationRequest,
            IPv4PublicAllocationSpec,
        )

        request = CreateAllocationRequest(
            metadata=ResourceMetadata(
                name=name,
                parent_id=self.journal.project,
                labels=self.labels(logical, "temporary-management"),
            ),
            spec=AllocationSpec(ipv4_public=IPv4PublicAllocationSpec(subnet_id=subnet)),
        )
        identifier = self.mutate(
            "create-management-allocation", request, AllocationServiceClient(self.sdk).create
        )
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
        from nebius.api.nebius.common.v1 import ResourceMetadata
        from nebius.api.nebius.compute.v1 import (
            AttachedDiskSpec,
            CreateInstanceRequest,
            ExistingDisk,
            InstanceServiceClient,
            InstanceSpec,
            IPAddress,
            NetworkInterfaceSpec,
            PublicIPAddress,
            ResourcesSpec,
            SecurityGroup,
        )

        from .vm_ha_identity import require_cloud_init_size

        require_cloud_init_size(cloud_init)
        if len(security_groups) != 1:
            raise RuntimeError("Candidate creation requires the supported single NIC topology")
        source = security_groups[0]
        request = CreateInstanceRequest(
            metadata=ResourceMetadata(
                name=name, parent_id=self.journal.project, labels=self.labels(logical, "candidate")
            ),
            spec=InstanceSpec(
                resources=ResourcesSpec(platform=desired["platform"], preset=desired["preset"]),
                boot_disk=AttachedDiskSpec(
                    attach_mode="READ_WRITE",
                    device_id="boot",
                    existing_disk=ExistingDisk(id=disk_id),
                ),
                network_interfaces=[
                    NetworkInterfaceSpec(
                        name=source["name"],
                        subnet_id=source["subnet_id"],
                        ip_address=(
                            IPAddress(allocation_id=private_allocation)
                            if private_allocation is not None
                            else IPAddress()
                        ),
                        public_ip_address=PublicIPAddress(
                            allocation_id=public_allocation, static=True
                        ),
                        security_groups=[
                            SecurityGroup(id=identifier) for identifier in source["explicit_ids"]
                        ],
                    )
                ],
                cloud_init_user_data=cloud_init,
            ),
        )
        identifier = self.mutate(
            "create-candidate", request, InstanceServiceClient(self.sdk).create
        )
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
            self.sdk,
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
        from nebius.api.nebius.compute.v1 import PublicIPAddress

        instance = self.get_instance(identifier)
        if self.completed(label) is None:

            def edit(metadata: Any, spec: Any) -> None:
                interfaces = list(spec.network_interfaces)
                if len(interfaces) != len(allocation_ids):
                    raise RuntimeError("Candidate NIC set changed before allocation transfer")
                for nic, allocation in zip(interfaces, allocation_ids, strict=True):
                    nic.public_ip_address = PublicIPAddress(allocation_id=allocation, static=True)
                spec.network_interfaces = interfaces

            self.update(instance, label, edit)
        candidate = self.get_instance(identifier)
        if (
            tuple(
                getattr(nic.public_ip_address, "allocation_id", None)
                for nic in candidate.spec.network_interfaces
            )
            != allocation_ids
        ):
            raise RuntimeError("Candidate public allocation transfer did not verify")

    def require_binding(self, identifier: str, name: str, *, logical: str, role: str) -> None:
        observed = self.get_instance(identifier)
        if observed.metadata.name != name or any(
            observed.metadata.labels.get(key) != value
            for key, value in self.labels(logical, role).items()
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
            instance = self.get_instance(identifier)
            if label == "complete-candidate" and self.journal.state["transaction"]["plan"]["vm_ha"]:
                # The promoted member must already have a settled publication at
                # finish. Never repair a missing receipt by updating a live owner.
                # Check the same revision that update() sends as its CAS.
                if self.member_index == 0:
                    if locked_owner_revision != str(instance.metadata.resource_version):
                        raise RuntimeError(
                            "HA owner publication requires its locked Compute revision"
                        )
                elif any(nic.aliases for nic in instance.spec.network_interfaces):
                    raise RuntimeError("HA standby became an owner before publication")
                tx = self.journal.state["transaction"]
                key = effect_key(tx["approval"], self.member_index, label, self.operation_scope)
                pending = self.records.get(key)

                def bound(expected: str) -> bool:
                    return instance.metadata.name == logical and all(
                        instance.metadata.labels.get(k) == value
                        for k, value in self.labels(logical, expected).items()
                    )

                if pending and pending["status"] == "intent":
                    # A transport failure may have applied the update already.
                    # Reuse only its original request, key and revision.
                    from nebius.api.nebius.compute.v1 import InstanceServiceClient

                    request = restore_compute_update(pending, instance)
                    if not (
                        request.metadata.id == identifier
                        and request.metadata.name == name
                        and all(
                            request.metadata.labels.get(k) == v
                            for k, v in self.labels(logical, role).items()
                        )
                        and (
                            (
                                bound("committed")
                                and request.metadata.resource_version
                                == instance.metadata.resource_version
                            )
                            or (pending.get("submission_count") and bound(role))
                        )
                    ):
                        raise RuntimeError("HA replacement publication intent changed")
                    self.mutate(label, request, InstanceServiceClient(self.sdk).update)
                    self.require_binding(identifier, name, logical=logical, role=role)
                    return
                if not bound("committed"):
                    raise RuntimeError(
                        "HA replacement candidate binding changed before publication"
                    )

            def edit(metadata: Any, spec: Any) -> None:
                metadata.name = name
                metadata.labels = {**dict(metadata.labels), **self.labels(logical, role)}

            self.update(instance, label, edit)
        self.require_binding(identifier, name, logical=logical, role=role)
