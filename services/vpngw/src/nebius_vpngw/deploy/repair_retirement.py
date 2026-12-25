"""Retire obsolete command envelopes after their accepted effects settle.

Old approval digests never authorize the new reconstruction. Their provider
receipts still identify work that must finish before a successor can proceed.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any, NamedTuple

from .. import repair_state
from ..nebius.identities import CloudOperationId, OperationResourceIdentityError
from ..nebius.mutations import request_resource
from ..nebius.operations import (
    OperationOutcome,
    OperationStatusError,
    accepted_resource_id,
    operation_outcome,
    wait_for_settlement,
)
from ..nebius.policy import ReadPolicy
from ..nebius.services import CloudServices
from . import attachment_retry
from .credential_enrollment import EnrollmentJournal, enrollment_receipt_type
from .repair_activation import archive_file
from .replacement import SCHEMA as REPLACEMENT_SCHEMA
from .replacement_cloud import (
    ReceiptTypeError,
    replacement_receipt_type,
    require_receipt_type,
    summary_target,
)
from .vm_ha_cloud import vm_ha_request_kwargs, wait_vm_ha_operation


def _replacement(state: dict, key: str, record: dict) -> str:
    return replacement_receipt_type(state["transaction"], key, record)


def _enrollment(state: dict, key: str, record: dict) -> str:
    return enrollment_receipt_type(state["transaction"], key, record)


# Journal owners whose receipts a retired envelope may hold, by their schema.
# Each binds its own labels, keys, members and resources from the envelope.
OWNERS = {
    REPLACEMENT_SCHEMA: _replacement,
    EnrollmentJournal.schema: _enrollment,
    attachment_retry.SCHEMA: attachment_retry.receipt_type,
}
# Resource kinds whose accepted operation a receipt without owner evidence may
# still reopen by its stored request type.
UNBOUND_RESOURCES = frozenset(
    {
        "Instance",
        "Disk",
        "Allocation",
        "Route",
        "RouteTable",
        "Subnet",
        "SecurityGroup",
        "SecurityRule",
        "ServiceAccount",
        "AuthPublicKey",
    }
)


class Receipt(NamedTuple):
    """One accepted operation to settle before its envelope is retired."""

    request: str
    operation: CloudOperationId
    # The resource the recorded request names, if any.
    target: str | None
    # The owner's check of the receipt as settled on a reported resource.
    owner: Callable[[str], None] | None = None


def accepted(value: Any):
    if isinstance(value, dict):
        if value.get("status") == "accepted":
            yield value
        for key, child in value.items():
            # A serialized provider request may contain arbitrary customer labels.
            # Only the surrounding journal can carry operation receipts.
            if key == "request_metadata" and isinstance(value.get("request_type"), str):
                continue
            yield from accepted(child)
    elif isinstance(value, list):
        for child in value:
            yield from accepted(child)


def _bind(binding: Any, value: dict, key: str, record: dict) -> str:
    try:
        return binding(value, key, record)
    except (KeyError, TypeError, AttributeError, IndexError, ValueError) as error:
        raise ReceiptTypeError(
            "Accepted predecessor receipt has no valid owner evidence"
        ) from error


def _settled_on(binding: Any, value: dict, key: str, record: dict, resource: str) -> None:
    """The owner's binding of ``record`` as if settled on the reported ``resource``.

    The same rule ``Cloud`` applies to a result before recording it: a private
    creation names no target, so only this rule refuses another member's
    resource.
    """
    _bind(binding, value, key, {**record, "status": "settled", "resource_id": resource})


def _owned(value: dict, binding: Any, operations: dict) -> list[Receipt]:
    owned = []
    bound = set()
    for key, record in operations.items():
        if not isinstance(record, dict) or record.get("status") != "accepted":
            continue
        approved = _bind(binding, value, key, record)
        require_receipt_type(record, approved)
        operation = CloudOperationId(record.get("cloud_operation_id"))
        check = partial(_settled_on, binding, value, key, record)
        owned.append(Receipt(approved, operation, summary_target(record), check))
        bound.add(id(record))
    if {id(record) for record in accepted(value)} != bound:
        raise ReceiptTypeError("Accepted predecessor receipt lies outside its owner's operations")
    return owned


def _unbound(value: Any) -> list[Receipt]:
    unbound = []
    for record in accepted(value):
        request = record.get("request_type")
        if request is None and record.get("label") == "create-candidate":
            request = "CreateInstanceRequest"
        if request_resource(request) not in UNBOUND_RESOURCES:
            raise RuntimeError("Accepted predecessor effect has no originating service binding")
        unbound.append(
            Receipt(str(request), CloudOperationId(record.get("cloud_operation_id")), None)
        )
    return unbound


def receipts(value: Any) -> list[Receipt]:
    """Every accepted operation in one retired value, checked before any lookup.

    A journal of a receipt owner, with its transaction's operations, is read
    only through that owner's binding: the approved type selects the service,
    the recorded request's resource is the one the operation must report, the
    owner checks a successful result, and no accepted record may lie elsewhere
    in it. Without owner evidence, such as an opaque or invalid shape, a receipt
    keeps its historical generic reading.
    """
    schema = value.get("schema") if isinstance(value, dict) else None
    binding = OWNERS.get(schema) if isinstance(schema, str) else None
    if binding is None:
        return _unbound(value)
    transaction = value.get("transaction")
    operations = transaction.get("operations") if isinstance(transaction, dict) else None
    if isinstance(operations, dict):
        return _owned(value, binding, operations)
    if any(True for _ in accepted(value)):
        # An owner's journal keeps receipts only in its operations.
        raise ReceiptTypeError("Accepted predecessor receipt has no valid owner evidence")
    return []


def _succeeded(operation: Any) -> bool:
    """Whether the response in hand confirms success; an unreadable status confirms nothing."""
    try:
        return operation_outcome(operation) is OperationOutcome.SUCCEEDED
    except OperationStatusError:
        return False


def settle(services: CloudServices, found: list[Receipt]) -> None:
    """Wait for each checked operation on its original service and ID.

    A known target must be its resource. Any resource the provider reports,
    whatever the outcome or however readable its status, must be one the
    receipt's owner could have produced, and a confirmed success must carry
    the result its owner expects, even when it reports none. A terminal
    failure reporting none settles as before. All hold before the caller
    retires anything.
    """
    from . import repair_progress

    for receipt in found:
        repair_progress.waiting(
            repair_progress.Wait.RETIRING,
            detail=f"operation {receipt.operation}",
        )
        reference = services.operations.ref(receipt.request, receipt.operation)
        operation = reference.poll_once(ReadPolicy(request_kwargs=vm_ha_request_kwargs))
        wait_for_settlement(
            operation,
            wait=wait_vm_ha_operation,
            pending_error="Predecessor provider operation is still settling",
        )
        reported = accepted_resource_id(operation)
        if receipt.target is not None and reported != receipt.target:
            raise OperationResourceIdentityError(
                "Cloud operation resource identity changed",
                operation_id=receipt.operation,
                resource_id=receipt.target,
            )
        # A reported resource is checked without consulting the status; only
        # an empty one needs the provider's confirmed success to matter.
        if receipt.owner is not None and (reported or _succeeded(operation)):
            receipt.owner(reported)


def settle_receipts(services: CloudServices, value: Any) -> None:
    settle(services, receipts(value))


def _read(source: Path) -> tuple[bool, Any]:
    """Whether ``source`` exists, and its JSON value (``{}`` when unreadable)."""
    raw = repair_state.read(source, allow_hardlinks=True)
    if raw is None:
        return False, None
    try:
        return True, json.loads(raw)
    except ValueError:
        return True, {}


def retire(owner: Any) -> None:
    """Called with guest writers inhibited and the gateway command lock held.

    Every envelope's receipts are checked against their owners before the first
    lookup, so a contradiction anywhere leaves every envelope unretired.
    """
    if owner.context.get("metadata_retired"):
        return
    from .vm_ha_lifecycle import VMHALifecycleStore

    admission = owner.admission
    services = owner.cloud.services
    lifecycle_present, lifecycle = _read(VMHALifecycleStore(admission.path).path)
    lifecycle_receipts = receipts(lifecycle) if lifecycle_present else []
    # Keep route ownership and credentials at their authoritative owners. These
    # are command envelopes, not permission to remove any retained cloud object.
    envelopes = []
    for kind in ("apply", "security-groups", "replacement", "credential-enrollment"):
        root = (
            Path.home()
            / ".local/state/nebius-vpngw"
            / kind
            / admission.intent["project"]
            / admission.intent["gateway"]
        )
        for suffix, source in (
            ("journal", root / "recovery.json"),
            ("candidate", root / ".recovery.json.vpngw-recovery/candidate"),
        ):
            exists, value = _read(source)
            if not exists:
                continue
            found = receipts(value) if isinstance(value, dict) else []
            envelopes.append((source, kind + "-" + suffix + ".json", found))
    if lifecycle_present:
        transaction = lifecycle.get("transaction") if isinstance(lifecycle, dict) else None
        if not isinstance(transaction, dict):
            transaction = {}
        identifier = transaction.get("accepted_cloud_operation_id")
        if identifier is not None:
            request_name = admission.manager._vm_ha_operation_request_name(
                transaction["accepted_cloud_operation_effect"]
            )
            reference = services.operations.ref(request_name, identifier)
            operation = reference.poll_once(ReadPolicy(request_kwargs=vm_ha_request_kwargs))
            wait_for_settlement(
                operation,
                wait=wait_vm_ha_operation,
                pending_error="Predecessor lifecycle operation is still settling",
            )
        settle(services, lifecycle_receipts)
    # Every envelope's operations settle and pass their owners before any is
    # archived: a provider contradiction anywhere keeps all of them.
    for *_envelope, found in envelopes:
        settle(services, found)
    for source, name, _found in envelopes:
        archive_file(source, owner.directory / "retired" / name)
    owner.context["metadata_retired"] = True
    owner.save()
