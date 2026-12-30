"""Fail-closed cloud fencing for two-node VM HA.

This module owns policy-facing cloud observations.  SDK objects stay behind
the injected reader and mutation functions, and every ambiguous observation
raises instead of falling back to the ordinary provisioning scaffold path.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import re
import tempfile
import time
import typing as t
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from enum import Enum
from pathlib import Path

from ..nebius import compute_requests
from ..nebius.errors import FailureKind, failure_kind
from ..nebius.identities import (
    ActionOperationId,
    CloudOperationId,
    CloudOperationIdError,
    IdempotencyKey,
)
from ..nebius.mutations import AcceptedOperation
from ..nebius.observations import NetworkInterface, ObservedAllocation, ObservedInstance
from ..nebius.operations import (
    OperationIdentityError,
    OperationOutcome,
    OperationStatusError,
    operation_outcome,
    wait_bounded,
)
from ..nebius.pagination import listing_failure
from ..nebius.policy import (
    VM_HA_OPERATION_POLL_INTERVAL_SECONDS,
    VM_HA_OPERATION_TIMEOUT_SECONDS,
    VM_HA_PER_RETRY_TIMEOUT_SECONDS,
    VM_HA_REQUEST_RETRIES,
    VM_HA_REQUEST_TIMEOUT_SECONDS,
    ReadPolicy,
)
from ..nebius.prepared import PreparedRequest
from ..nebius.services import CloudServices

_OBSERVATION_DEADLINE: ContextVar[t.Callable[[], float] | None] = ContextVar(
    "vm_ha_observation_remaining", default=None
)


def vm_ha_observation_remaining(*, default: float = VM_HA_REQUEST_TIMEOUT_SECONDS) -> float:
    provider = _OBSERVATION_DEADLINE.get()
    return default if provider is None else provider()


@contextmanager
def vm_ha_observation_budget(
    *,
    seconds: float = VM_HA_REQUEST_TIMEOUT_SECONDS,
    clock: t.Callable[[], float] = time.monotonic,
) -> t.Iterator[None]:
    """One thread-local cumulative request budget, including nested route reads."""
    parent = _OBSERVATION_DEADLINE.get()
    deadline = clock() + seconds

    def remaining() -> float:
        value = deadline - clock()
        if parent is not None:
            value = min(value, parent())
        if value <= 0:
            raise TimeoutError("VM-HA observation deadline exceeded")
        return value

    token = _OBSERVATION_DEADLINE.set(remaining)
    try:
        remaining()
        yield
        remaining()
    finally:
        _OBSERVATION_DEADLINE.reset(token)


_VM_HA_IDEMPOTENCY_KEY = re.compile(r"[A-Za-z0-9-]+", flags=re.ASCII)


_ReadResult = t.TypeVar("_ReadResult")


def read_vm_ha_cloud(
    read: t.Callable[[dict[str, t.Any]], _ReadResult],
    *,
    timeout_provider: t.Callable[[], float] | None = None,
    clock: t.Callable[[], float] = time.monotonic,
    sleep: t.Callable[[float], None] = time.sleep,
    jitter: t.Callable[[], float] = random.random,
) -> _ReadResult:
    """Retry one pure read inside the existing cumulative observation deadline.

    Callers must not pass snapshots, local retirement or mutations. One SDK
    attempt per request keeps this owner responsible for pacing and time.
    """
    delay = 0.2

    def remaining_time() -> float:
        value = vm_ha_observation_remaining()
        if timeout_provider is not None:
            provided = timeout_provider()
            if not 0 < provided < float("inf"):
                raise TimeoutError("VM-HA cloud request deadline has expired")
            value = min(value, provided)
        return value

    started = clock()
    initial_allowance = remaining_time()
    with vm_ha_observation_budget(seconds=initial_allowance - (clock() - started), clock=clock):
        while True:
            remaining = remaining_time()
            # Reserve the SDK synchronous auth wait's 200ms cleanup margin.
            allowance = min(VM_HA_PER_RETRY_TIMEOUT_SECONDS, remaining - 0.2)
            if allowance <= 0.001:
                raise TimeoutError("VM-HA cloud read deadline exceeded")
            try:
                result = read(
                    dict(
                        timeout=allowance,
                        auth_timeout=allowance,
                        per_retry_timeout=allowance,
                        retries=1,
                    )
                )
            except Exception as error:
                kind = listing_failure(error, ha_transport=True)
                if kind is FailureKind.NOT_FOUND:
                    remaining_time()
                if kind not in {
                    FailureKind.LOCAL_DEADLINE,
                    FailureKind.CONNECTION,
                    FailureKind.UNAVAILABLE,
                    FailureKind.PROVIDER_DEADLINE,
                    FailureKind.GATEWAY,
                }:
                    raise
                remaining = remaining_time()
                if remaining <= 0.2:
                    raise TimeoutError("VM-HA cloud read deadline exceeded") from error
                sleep(min(delay * (0.5 + 0.5 * jitter()), remaining - 0.2))
                delay = min(delay * 2, 1.0)
                continue
            remaining_time()
            return result


def operation_status_lookup_unsupported(error: BaseException) -> bool:
    """Return whether the SDK lacks only the generic operation lookup API."""

    return failure_kind(error) is FailureKind.UNSUPPORTED


def vm_ha_idempotency_key(operation_id: str) -> IdempotencyKey:
    """Map one durable action ID to a replay-stable Nebius request key."""

    action = ActionOperationId(operation_id)
    if _VM_HA_IDEMPOTENCY_KEY.fullmatch(action):
        return IdempotencyKey(str(action))
    return IdempotencyKey(hashlib.sha256(action.encode("utf-8")).hexdigest())


def vm_ha_request_kwargs(operation_id: str | None = None) -> dict[str, t.Any]:
    remaining = vm_ha_observation_remaining()
    value: dict[str, t.Any] = {
        "timeout": min(VM_HA_REQUEST_TIMEOUT_SECONDS, remaining),
        "auth_timeout": min(VM_HA_REQUEST_TIMEOUT_SECONDS, remaining),
        "per_retry_timeout": min(VM_HA_PER_RETRY_TIMEOUT_SECONDS, remaining),
        "retries": VM_HA_REQUEST_RETRIES,
    }
    if operation_id:
        value["metadata"] = (("x-idempotency-key", vm_ha_idempotency_key(operation_id)),)
    return value


# Resolve the current caller budget once per exact request.
VM_HA_EXACT_READ = ReadPolicy(request_kwargs=lambda: vm_ha_request_kwargs())


def wait_vm_ha_operation(operation: t.Any) -> None:
    provider = _OBSERVATION_DEADLINE.get()
    remaining = VM_HA_OPERATION_TIMEOUT_SECONDS if provider is None else provider()
    wait_bounded(
        operation,
        interval=min(VM_HA_OPERATION_POLL_INTERVAL_SECONDS, remaining),
        timeout=min(VM_HA_OPERATION_TIMEOUT_SECONDS, remaining),
        poll_iteration_timeout=min(VM_HA_REQUEST_TIMEOUT_SECONDS, remaining),
        poll_per_retry_timeout=min(VM_HA_PER_RETRY_TIMEOUT_SECONDS, remaining),
        poll_retries=VM_HA_REQUEST_RETRIES,
        auth_timeout=min(VM_HA_REQUEST_TIMEOUT_SECONDS, remaining),
    )


@dataclass(frozen=True)
class AcceptedCloudOperation:
    action_operation_id: ActionOperationId
    kind: str
    cloud_operation_id: CloudOperationId
    dispatch_sha256: str | None = None

    @staticmethod
    def dispatch_digest(request: PreparedRequest, operation_id: str) -> str:
        key = vm_ha_idempotency_key(operation_id)
        payload = f"{request.request_type}\0{request.sha256}\0{key}"
        return hashlib.sha256(payload.encode()).hexdigest()

    def __post_init__(self) -> None:
        if self.dispatch_sha256 is not None and not re.fullmatch(
            "[0-9a-f]{64}", self.dispatch_sha256
        ):
            raise ValueError("VM-HA accepted cloud operation dispatch evidence is invalid")
        object.__setattr__(self, "action_operation_id", ActionOperationId(self.action_operation_id))
        object.__setattr__(self, "cloud_operation_id", CloudOperationId(self.cloud_operation_id))


_COMPUTE_REQUEST_FOR_EFFECT = {
    "stop-instance": "StopInstanceRequest",
    "start-instance": "StartInstanceRequest",
    "set-alias-present": "UpdateInstanceRequest",
    "set-alias-absent": "UpdateInstanceRequest",
}


class VMHACloudOperationJournal:
    """Atomic private receipt for one accepted controller cloud operation."""

    _SCHEMA = "nebius-vpngw/vm-ha-cloud-operation-v1"

    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> AcceptedCloudOperation | None:
        if not self.path.exists():
            return None
        try:
            value = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as error:
            raise ValueError("VM-HA accepted cloud operation record is malformed") from error
        if (
            not isinstance(value, dict)
            or ("dispatch_sha256" in value and not isinstance(value["dispatch_sha256"], str))
            or set(value) - {"dispatch_sha256"}
            != {
                "action_operation_id",
                "cloud_operation_id",
                "kind",
                "schema",
            }
            or value.get("schema") != self._SCHEMA
        ):
            raise ValueError("VM-HA accepted cloud operation record is invalid")
        kind = value["kind"]
        if not isinstance(kind, str) or kind not in _COMPUTE_REQUEST_FOR_EFFECT:
            raise ValueError("VM-HA accepted cloud operation identity is invalid")
        return AcceptedCloudOperation(
            ActionOperationId(value["action_operation_id"]),
            kind,
            CloudOperationId(value["cloud_operation_id"]),
            value.get("dispatch_sha256"),
        )

    def save(self, record: AcceptedCloudOperation) -> None:
        existing = self.load()
        if existing is not None:
            if existing != record:
                raise ValueError("another VM-HA cloud operation receipt is pending")
            return
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(self.path.parent, 0o700)
        payload = (
            json.dumps(
                {
                    "action_operation_id": record.action_operation_id,
                    "cloud_operation_id": record.cloud_operation_id,
                    "kind": record.kind,
                    **(
                        {"dispatch_sha256": record.dispatch_sha256}
                        if record.dispatch_sha256
                        else {}
                    ),
                    "schema": self._SCHEMA,
                },
                sort_keys=True,
                separators=(",", ":"),
            )
            + "\n"
        )
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{self.path.name}.", suffix=".tmp", dir=self.path.parent
        )
        temporary = Path(temporary_name)
        try:
            os.fchmod(descriptor, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
            directory = os.open(self.path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            try:
                temporary.unlink()
            except FileNotFoundError:
                pass

    def clear(self, expected: AcceptedCloudOperation) -> None:
        if self.load() != expected:
            raise ValueError("VM-HA accepted cloud operation receipt changed")
        self.path.unlink()
        directory = os.open(self.path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)


class HACloudError(RuntimeError):
    """Base class for errors that must block HA promotion."""


class RetryableHACloudError(HACloudError):
    """A bounded operation did not reach its required postcondition."""


class PendingHACloudOperation(RetryableHACloudError):
    """One durably accepted operation is pending without a synchronous wait."""


class PermanentHACloudError(HACloudError):
    """The request or observed resource conflicts with the HA contract."""


class MissingHAComputeError(PermanentHACloudError):
    """One exact Compute read proved that the requested resource is absent."""


class AmbiguousHACloudError(HACloudError):
    """Cloud truth is unavailable or cannot prove the required state."""


class InstanceCloudState(str, Enum):
    STOPPED = "stopped"
    RUNNING = "running"
    STOPPING = "stopping"
    TRANSITIONAL = "transitional"
    ERROR = "error"
    UNKNOWN = "unknown"


class TransferStage(str, Enum):
    FORMER_OWNER_STOPPED = "former-owner-stopped"
    FORMER_ATTACHMENT_ABSENT = "former-attachment-absent"
    CANDIDATE_ATTACHMENT_EXACT = "candidate-attachment-exact"
    OWNERSHIP_CONFIRMED = "ownership-confirmed"


@dataclass(frozen=True)
class AllocationOwner:
    instance_id: str
    network_interface_name: str


@dataclass(frozen=True)
class AllocationObservation:
    allocation_id: str
    owner: AllocationOwner | None


@dataclass(frozen=True)
class AllocationTransferProof:
    allocation_id: str
    former_instance_id: str
    candidate: AllocationOwner
    former_compute_state: InstanceCloudState
    candidate_compute_state: InstanceCloudState
    ownership_epoch: str
    stages: tuple[TransferStage, ...]


@dataclass(frozen=True)
class ComputeObservation:
    """Strict Compute state and NIC attachment at one resource revision."""

    instance_id: str
    state: InstanceCloudState
    resource_version: str
    nic_allocations: tuple[tuple[str, str], ...]
    nic_alias_allocations: tuple[tuple[str, tuple[str, ...]], ...]
    retained_ownership_epoch: str | None = None

    @property
    def ownership_epoch(self) -> str:
        """Attachment authority; raw resource_version remains the CAS revision."""
        return self.retained_ownership_epoch or self.resource_version

    def allocation_on(self, network_interface_name: str) -> str | None:
        matches = [
            allocation_id
            for name, allocation_id in self.nic_allocations
            if name == network_interface_name
        ]
        if len(matches) > 1:
            raise AmbiguousHACloudError(
                f"Compute instance {self.instance_id} has duplicate NIC identity "
                f"{network_interface_name}"
            )
        if not matches:
            raise AmbiguousHACloudError(
                f"Compute instance {self.instance_id} has no NIC {network_interface_name}"
            )
        return matches[0]

    def alias_allocations_on(self, network_interface_name: str) -> tuple[str, ...]:
        matches = [
            allocation_ids
            for name, allocation_ids in self.nic_alias_allocations
            if name == network_interface_name
        ]
        if len(matches) > 1:
            raise AmbiguousHACloudError(
                f"Compute instance {self.instance_id} has duplicate NIC identity "
                f"{network_interface_name}"
            )
        if not matches:
            raise AmbiguousHACloudError(
                f"Compute instance {self.instance_id} has no NIC {network_interface_name}"
            )
        return matches[0]

    def has_alias_allocation(
        self,
        network_interface_name: str,
        allocation_id: str,
    ) -> bool:
        return allocation_id in self.alias_allocations_on(network_interface_name)


@dataclass(frozen=True)
class ClusterCloudObservation:
    """One internally consistent read of both members and the allocation."""

    allocation: AllocationObservation
    former: ComputeObservation
    candidate: ComputeObservation
    former_owner: AllocationOwner
    candidate_owner: AllocationOwner

    @property
    def former_attachment_absent(self) -> bool:
        return not self.former.has_alias_allocation(
            self.former_owner.network_interface_name,
            self.allocation.allocation_id,
        )

    @property
    def former_attachment_exact(self) -> bool:
        return bool(
            self.allocation.owner == self.former_owner
            and self.former.has_alias_allocation(
                self.former_owner.network_interface_name,
                self.allocation.allocation_id,
            )
        )

    @property
    def candidate_attachment_exact(self) -> bool:
        return bool(
            self.allocation.owner == self.candidate_owner
            and self.candidate.has_alias_allocation(
                self.candidate_owner.network_interface_name,
                self.allocation.allocation_id,
            )
        )

    @property
    def candidate_attachment_absent(self) -> bool:
        return not self.candidate.has_alias_allocation(
            self.candidate_owner.network_interface_name,
            self.allocation.allocation_id,
        )


class NebiusSDKCloudClient:
    """Exact synchronous Nebius SDK calls used by the on-node HA service."""

    def __init__(
        self,
        services: CloudServices,
        *,
        operation_journal: VMHACloudOperationJournal | None = None,
        request_timeout_provider: t.Callable[[], float] | None = None,
    ) -> None:
        self.services = services
        self.operation_journal = operation_journal
        self._request_timeout_provider = request_timeout_provider

    def _request_kwargs(self, operation_id: str | None = None) -> dict[str, t.Any]:
        kwargs = vm_ha_request_kwargs(operation_id)
        if self._request_timeout_provider is None:
            return kwargs
        remaining = float(self._request_timeout_provider())
        if not (0 < remaining < float("inf")):
            raise TimeoutError("VM-HA cloud request deadline has expired")
        request_timeout = min(float(kwargs["timeout"]), remaining)
        kwargs.update(
            timeout=request_timeout,
            auth_timeout=request_timeout,
            per_retry_timeout=min(VM_HA_PER_RETRY_TIMEOUT_SECONDS, request_timeout),
        )
        return kwargs

    def _resume_operation(self, cloud_operation_id: str, kind: str) -> AcceptedOperation:
        try:
            reference = self.services.operations.ref(
                _COMPUTE_REQUEST_FOR_EFFECT[kind], cloud_operation_id
            )
            return reference.poll_once(ReadPolicy(request_kwargs=self._request_kwargs))
        except OperationIdentityError as error:
            raise AmbiguousHACloudError("VM-HA cloud operation identity changed") from error

    @staticmethod
    def _require_operation_success(operation: AcceptedOperation, resource_id: str) -> None:
        try:
            outcome = operation_outcome(operation, resource_id=resource_id)
        except OperationIdentityError as error:
            raise AmbiguousHACloudError("VM-HA cloud operation target changed") from error
        except Exception as error:
            raise AmbiguousHACloudError(
                "VM-HA cloud operation success status is unavailable"
            ) from error
        if outcome is OperationOutcome.PENDING:
            raise AmbiguousHACloudError("VM-HA cloud operation exposed no terminal success status")
        if outcome is OperationOutcome.FAILED:
            raise PermanentHACloudError("VM-HA cloud operation finished unsuccessfully")

    def _submit(
        self,
        request: PreparedRequest,
        request_options: dict[str, t.Any],
    ) -> AcceptedOperation:
        """Submit once with this attempt's bounded options and key."""
        try:
            return self.services.operations.submit(request, **request_options)
        except CloudOperationIdError as error:
            raise AmbiguousHACloudError(
                "VM-HA mutation returned no durable operation identity"
            ) from error

    def _mutate(
        self,
        *,
        action_operation_id: str | None,
        kind: str,
        request: PreparedRequest,
        request_options: t.Callable[[], dict[str, t.Any]],
        expected_resource_id: str,
        wait_for_completion: bool = True,
        retain_terminal_receipt: bool = False,
    ) -> None:
        journal = self.operation_journal
        if not wait_for_completion and (journal is None or not action_operation_id):
            raise PermanentHACloudError(
                "nonblocking VM-HA mutation requires a durable action journal"
            )

        def keyed_options() -> dict[str, t.Any]:
            options = request_options()
            if action_operation_id and options.get("metadata") != (
                ("x-idempotency-key", vm_ha_idempotency_key(action_operation_id)),
            ):
                raise AmbiguousHACloudError("VM-HA dispatch key differs from the action")
            return options

        accepted = None if journal is None else journal.load()
        if accepted is not None:
            assert journal is not None
            if (
                not action_operation_id
                or accepted.action_operation_id != action_operation_id
                or accepted.kind != kind
            ):
                raise PermanentHACloudError(
                    "a different accepted VM-HA cloud operation is still pending"
                )
            if not wait_for_completion:
                self.poll_pending_action(
                    action_operation_id,
                    kind,
                    expected_resource_id=expected_resource_id,
                    retain_terminal_receipt=retain_terminal_receipt,
                )
                return
            try:
                operation = self._resume_operation(accepted.cloud_operation_id, accepted.kind)
            except Exception as error:
                if not operation_status_lookup_unsupported(error):
                    raise
                expected = accepted.dispatch_digest(request, action_operation_id)
                if accepted.dispatch_sha256 != expected:
                    raise AmbiguousHACloudError(
                        "VM-HA replay lacks matching keyed dispatch evidence"
                    ) from error
                operation = self._submit(request, keyed_options())
                if operation.id != accepted.cloud_operation_id:
                    raise AmbiguousHACloudError(
                        "VM-HA idempotent replay returned a different cloud operation identity"
                    ) from error
            wait_vm_ha_operation(operation)
            self._require_operation_success(operation, expected_resource_id)
            journal.clear(accepted)
            return
        operation = self._submit(request, keyed_options())
        if journal is not None:
            if not action_operation_id:
                raise AmbiguousHACloudError("VM-HA mutation returned no durable operation identity")
            accepted = AcceptedCloudOperation(
                action_operation_id=ActionOperationId(action_operation_id),
                kind=kind,
                cloud_operation_id=operation.id,
                # Nonblocking receipts are observation-only, including rearm.
                dispatch_sha256=(
                    AcceptedCloudOperation.dispatch_digest(request, action_operation_id)
                    if wait_for_completion
                    else None
                ),
            )
            journal.save(accepted)
        if not wait_for_completion:
            self._require_nonblocking_operation(
                operation, expected_resource_id=expected_resource_id
            )
            assert journal is not None and accepted is not None
            if not retain_terminal_receipt:
                journal.clear(accepted)
            return
        wait_vm_ha_operation(operation)
        self._require_operation_success(operation, expected_resource_id)
        if journal is not None and accepted is not None:
            journal.clear(accepted)

    def _require_nonblocking_operation(
        self,
        operation: AcceptedOperation,
        *,
        expected_resource_id: str | None,
    ) -> None:
        if self._settled_outcome(operation, expected_resource_id) is not OperationOutcome.SUCCEEDED:
            raise PermanentHACloudError("VM-HA cloud operation finished unsuccessfully")

    @staticmethod
    def _settled_outcome(operation: AcceptedOperation, resource_id: str | None) -> OperationOutcome:
        try:
            outcome = operation_outcome(operation, resource_id=resource_id)
        except (OperationStatusError, OperationIdentityError) as error:
            raise AmbiguousHACloudError(str(error)) from error
        if outcome is OperationOutcome.PENDING:
            raise PendingHACloudOperation("accepted VM-HA cloud operation is still pending")
        return outcome

    def poll_pending_action(
        self,
        operation_id: str | None,
        kind: str | None,
        *,
        expected_resource_id: str | None = None,
        retain_terminal_receipt: bool = False,
    ) -> None:
        """Read one exact accepted operation once, without waiting or resubmitting."""
        journal = self.operation_journal
        accepted = None if journal is None else journal.load()
        if accepted is None:
            return
        assert journal is not None
        if accepted.action_operation_id != operation_id or accepted.kind != kind:
            raise PermanentHACloudError(
                "accepted cloud receipt does not match the pending controller action"
            )
        operation = self._resume_operation(accepted.cloud_operation_id, accepted.kind)
        self._require_nonblocking_operation(operation, expected_resource_id=expected_resource_id)
        if not retain_terminal_receipt:
            journal.clear(accepted)

    def settle_pending_action(
        self, operation_id: str | None, kind: str | None, expected_resource_id: str | None
    ) -> None:
        """Settle acceptance before a controller can acknowledge cloud postconditions."""
        if self.operation_journal is None:
            return
        accepted = self.operation_journal.load()
        if accepted is None:
            return
        if accepted.action_operation_id != operation_id or accepted.kind != kind:
            raise PermanentHACloudError(
                "accepted cloud receipt does not match the pending controller action"
            )
        if not expected_resource_id:
            raise PermanentHACloudError("accepted cloud receipt has no bound Compute target")
        self.finalize_accepted_operation(accepted, expected_resource_id)

    def finalize_accepted_operation(
        self, expected: AcceptedCloudOperation, expected_resource_id: str
    ) -> None:
        """Read and clear one exact terminal operation without resubmitting it."""

        journal = self.operation_journal
        if journal is None:
            raise PermanentHACloudError("VM-HA cloud operation journal is unavailable")
        accepted = journal.load()
        if accepted != expected:
            raise PermanentHACloudError("accepted VM-HA cloud operation identity changed")
        operation = self._resume_operation(accepted.cloud_operation_id, accepted.kind)
        wait_vm_ha_operation(operation)
        self._require_operation_success(operation, expected_resource_id)
        journal.clear(accepted)

    def get_instance(self, instance_id: str, *, retain_source: bool = False) -> ObservedInstance:
        return self.services.compute.get_instance(
            instance_id=instance_id,
            policy=ReadPolicy(
                runner=lambda call: read_vm_ha_cloud(
                    call, timeout_provider=self._request_timeout_provider
                )
            ),
            retain_source=retain_source,
        )

    def stop_instance(self, instance_id: str, operation_id: str | None = None) -> None:

        self._mutate(
            action_operation_id=operation_id,
            kind="stop-instance",
            request=compute_requests.stop_instance(instance_id),
            request_options=lambda: self._request_kwargs(operation_id),
            expected_resource_id=instance_id,
        )

    def request_stop_instance(self, instance_id: str, operation_id: str) -> None:
        """Submit one Stop and retain its acceptance until a later terminal read."""

        self._mutate(
            action_operation_id=operation_id,
            kind="stop-instance",
            request=compute_requests.stop_instance(instance_id),
            request_options=lambda: self._request_kwargs(operation_id),
            wait_for_completion=False,
            expected_resource_id=instance_id,
        )

    def start_instance(self, instance_id: str, operation_id: str | None = None) -> None:
        """Start one exact Compute instance through the bounded mutation path."""

        self._mutate(
            action_operation_id=operation_id,
            kind="start-instance",
            request=compute_requests.start_instance(instance_id),
            request_options=lambda: {**self._request_kwargs(operation_id), "retries": 1},
            expected_resource_id=instance_id,
        )

    def submit_start(self, instance_id: str, operation_id: str) -> None:
        """Submit once, journal acceptance, and yield while the operation runs."""

        self._mutate(
            action_operation_id=operation_id,
            kind="start-instance",
            request=compute_requests.start_instance(instance_id),
            request_options=lambda: {**self._request_kwargs(operation_id), "retries": 1},
            wait_for_completion=False,
            expected_resource_id=instance_id,
            retain_terminal_receipt=True,
        )

    def observe_accepted_start(self, expected: AcceptedCloudOperation, instance_id: str) -> None:
        """Persist a verified terminal outcome before retiring an accepted Start."""
        from ..agent.vm_ha.store import atomic_write_json

        journal = self.operation_journal
        if journal is None or journal.load() != expected or expected.kind != "start-instance":
            raise PermanentHACloudError("accepted Start identity changed")
        result_path = journal.path.with_name("rearm-operation-result.json")
        identity = {
            "schema": "nebius-vpngw/vm-ha-start-result-v1",
            "action_operation_id": expected.action_operation_id,
            "cloud_operation_id": expected.cloud_operation_id,
            "instance_id": instance_id,
        }
        if result_path.exists():
            import json

            previous = json.loads(result_path.read_text())
            if (
                isinstance(previous, dict)
                and {k: v for k, v in previous.items() if k != "successful"} == identity
                and type(previous.get("successful")) is bool
            ):
                if previous["successful"]:
                    return
                raise PermanentHACloudError("accepted Start finished unsuccessfully")
        succeeded = self.read_start_outcome(expected.cloud_operation_id, instance_id)
        atomic_write_json(result_path, {**identity, "successful": succeeded})
        # Rearm acknowledges only after its durable checkpoint/authorization is
        # settled. Retaining acceptance makes a crash here observation-only.
        if not succeeded:
            raise PermanentHACloudError("accepted Start finished unsuccessfully")

    def read_start_outcome(self, cloud_operation_id: str, instance_id: str) -> bool:
        """Observe one exact accepted Start; never submit or wait for completion."""
        operation = self._resume_operation(cloud_operation_id, "start-instance")
        return self._settled_outcome(operation, instance_id) is OperationOutcome.SUCCEEDED

    def get_allocation(self, allocation_id: str) -> ObservedAllocation:
        return self.services.vpc.get_allocation(
            allocation_id=allocation_id,
            policy=ReadPolicy(
                runner=lambda call: read_vm_ha_cloud(
                    call, timeout_provider=self._request_timeout_provider
                )
            ),
        )

    def set_alias_allocation(
        self,
        instance_id: str,
        network_interface_name: str,
        allocation_id: str,
        present: bool,
        operation_id: str | None = None,
    ) -> None:

        instance = self.get_instance(instance_id, retain_source=True)
        matches = [
            interface
            for interface in instance.interfaces
            if interface.name == network_interface_name
        ]
        if len(matches) != 1:
            raise AmbiguousHACloudError("Compute instance has an ambiguous NIC identity")
        current_ids = network_interface_alias_allocation_ids(
            matches[0],
            description=f"Compute instance {instance_id} NIC {network_interface_name}",
        )
        if (allocation_id in current_ids) is present:
            return
        desired_ids = (
            (*current_ids, allocation_id)
            if present
            else tuple(current_id for current_id in current_ids if current_id != allocation_id)
        )
        self._mutate(
            action_operation_id=operation_id,
            kind="set-alias-present" if present else "set-alias-absent",
            # This owner's compare-and-set is the read's own revision; it never
            # adopted the replacement owners' positive-revision refusal.
            request=compute_requests.set_interface_aliases(
                instance,
                network_interface_name,
                desired_ids,
                require_positive_revision=False,
            ),
            request_options=lambda: self._request_kwargs(operation_id),
            expected_resource_id=instance_id,
        )


InstanceReader = t.Callable[[str], ObservedInstance]
InstanceStopper = t.Callable[..., None]
AllocationReader = t.Callable[[str], ObservedAllocation]
AliasAllocationSetter = t.Callable[..., None]


def network_interface_alias_allocation_ids(
    interface: NetworkInterface,
    *,
    description: str,
) -> tuple[str, ...]:
    """Return exact secondary-alias allocation IDs and reject ambiguous state."""

    allocation_ids = interface.alias_allocation_ids
    if any(not allocation_id for allocation_id in allocation_ids):
        raise AmbiguousHACloudError(f"{description} has an alias without an allocation ID")
    if len(set(allocation_ids)) != len(allocation_ids):
        raise AmbiguousHACloudError(f"{description} has duplicate alias allocation IDs")
    return allocation_ids


def instance_cloud_state(instance: ObservedInstance) -> InstanceCloudState:
    """Translate a Compute instance status without treating uncertainty as stopped."""
    state = instance.state
    if state == "STOPPED":
        return InstanceCloudState.STOPPED
    if state == "RUNNING":
        return InstanceCloudState.RUNNING
    if state == "STOPPING":
        return InstanceCloudState.STOPPING
    if state == "ERROR":
        return InstanceCloudState.ERROR
    if state in {"CREATING", "UPDATING", "STARTING", "DELETING"}:
        return InstanceCloudState.TRANSITIONAL
    return InstanceCloudState.UNKNOWN


def compute_observation(instance_id: str, instance: ObservedInstance) -> ComputeObservation:
    """Normalize one Compute resource without inventing an ownership revision."""

    numeric_resource_version = instance.resource_version
    if numeric_resource_version <= 0:
        raise AmbiguousHACloudError(
            f"Compute instance {instance_id} has no positive metadata.resource_version"
        )

    nic_allocations: list[tuple[str, str]] = []
    nic_alias_allocations: list[tuple[str, tuple[str, ...]]] = []
    seen_names: set[str] = set()
    for interface in instance.interfaces:
        name = interface.name
        if not name or name in seen_names:
            raise AmbiguousHACloudError(
                f"Compute instance {instance_id} has an incomplete or duplicate NIC identity"
            )
        seen_names.add(name)
        nic_allocations.append((name, interface.primary_allocation_id))
        nic_alias_allocations.append(
            (
                name,
                network_interface_alias_allocation_ids(
                    interface,
                    description=f"Compute instance {instance_id} NIC {name}",
                ),
            )
        )
    return ComputeObservation(
        instance_id=instance_id,
        state=instance_cloud_state(instance),
        resource_version=str(numeric_resource_version),
        nic_allocations=tuple(nic_allocations),
        nic_alias_allocations=tuple(nic_alias_allocations),
    )


def allocation_observation(
    allocation_id: str, allocation: ObservedAllocation
) -> AllocationObservation:
    """Return the authoritative network-interface owner, rejecting odd assignments."""
    state = allocation.state
    if state not in {"ALLOCATED", "ASSIGNED"}:
        raise AmbiguousHACloudError(
            f"allocation {allocation_id} is {state or 'UNKNOWN'}, not stable"
        )
    interface = allocation.interface
    instance_id = interface.instance_id if interface is not None else ""
    interface_name = interface.name if interface is not None else ""
    if allocation.load_balancer_id is not None or bool(instance_id) != bool(interface_name):
        raise AmbiguousHACloudError(
            f"allocation {allocation_id} has a non-VM or incomplete assignment"
        )
    if not instance_id:
        if state == "ASSIGNED":
            raise AmbiguousHACloudError(
                f"allocation {allocation_id} reports ASSIGNED without an owner"
            )
        return AllocationObservation(allocation_id=allocation_id, owner=None)
    if state != "ASSIGNED":
        raise AmbiguousHACloudError(
            f"allocation {allocation_id} reports {state} with an attached owner"
        )
    return AllocationObservation(
        allocation_id=allocation_id,
        owner=AllocationOwner(instance_id, interface_name),
    )


class VMHACloudAdapter:
    """Strict, retry-safe fencing and private-allocation ownership operations."""

    def __init__(
        self,
        *,
        instance_reader: InstanceReader,
        instance_stopper: InstanceStopper,
        allocation_reader: AllocationReader,
        alias_allocation_setter: AliasAllocationSetter,
        attempts: int = 10,
        poll_interval: float = 1.0,
        sleeper: t.Callable[[float], None] = time.sleep,
        instance_epoch_provider: t.Callable[[t.Any], str] | None = None,
    ) -> None:
        if attempts < 1:
            raise ValueError("attempts must be at least 1")
        if poll_interval < 0:
            raise ValueError("poll_interval must be non-negative")
        self._instance_reader = instance_reader
        self._instance_stopper = instance_stopper
        self._allocation_reader = allocation_reader
        self._alias_allocation_setter = alias_allocation_setter
        self._attempts = attempts
        self._poll_interval = poll_interval
        self._sleep = sleeper
        self._instance_epoch_provider = instance_epoch_provider

    @staticmethod
    def _call(description: str, operation: t.Callable[[], t.Any]) -> t.Any:
        try:
            return operation()
        except HACloudError:
            raise
        except Exception as exc:
            category = listing_failure(exc, ha_transport=True)
            if category in {
                FailureKind.LOCAL_DEADLINE,
                FailureKind.CONNECTION,
                FailureKind.ABORTED,
                FailureKind.PROVIDER_DEADLINE,
                FailureKind.EXHAUSTED,
                FailureKind.QUOTA,
                FailureKind.THROTTLED,
                FailureKind.UNAVAILABLE,
            }:
                raise RetryableHACloudError(f"{description}: {exc}") from exc
            if category is FailureKind.NOT_FOUND:
                raise MissingHAComputeError(f"{description}: {exc}") from exc
            if category in {
                FailureKind.LOCAL_PERMISSION,
                FailureKind.PRECONDITION,
                FailureKind.INVALID_REQUEST,
                FailureKind.PERMISSION,
                FailureKind.AUTHENTICATION,
            }:
                raise PermanentHACloudError(f"{description}: {exc}") from exc
            raise AmbiguousHACloudError(f"{description}: {exc}") from exc

    def _read_instance(self, instance_id: str) -> ComputeObservation:
        instance = self._call(
            f"cannot read Compute instance {instance_id}",
            lambda: self._instance_reader(instance_id),
        )
        if instance is None:
            raise AmbiguousHACloudError(f"Compute instance {instance_id} was not returned")
        observation = compute_observation(instance_id, instance)
        if self._instance_epoch_provider is not None:
            epoch = self._instance_epoch_provider(instance)
            observation = replace(observation, retained_ownership_epoch=epoch)
        return observation

    def _read_allocation(self, allocation_id: str) -> AllocationObservation:
        allocation = self._call(
            f"cannot read allocation {allocation_id}",
            lambda: self._allocation_reader(allocation_id),
        )
        if allocation is None:
            raise AmbiguousHACloudError(f"allocation {allocation_id} was not returned")
        return allocation_observation(allocation_id, allocation)

    def observe_cluster(
        self,
        *,
        allocation_id: str,
        former_owner: AllocationOwner,
        candidate: AllocationOwner,
        allow_missing_former: bool = False,
    ) -> ClusterCloudObservation:
        """Read exact two-sided ownership, rejecting a changing allocation."""

        before = self._read_allocation(allocation_id)
        former_missing = False
        try:
            former = self._read_instance(former_owner.instance_id)
        except MissingHAComputeError:
            if not allow_missing_former:
                raise
            former_missing = True
            # Absence proves no attachment on that exact Compute identity,
            # but it is never an authoritative STOPPED read for a takeover.
            former = ComputeObservation(
                instance_id=former_owner.instance_id,
                state=InstanceCloudState.UNKNOWN,
                resource_version="0",
                nic_allocations=((former_owner.network_interface_name, ""),),
                nic_alias_allocations=((former_owner.network_interface_name, ()),),
            )
        current = self._read_instance(candidate.instance_id)
        after = self._read_allocation(allocation_id)
        if before != after:
            raise AmbiguousHACloudError(
                f"allocation {allocation_id} ownership changed during observation"
            )
        if former_missing and not (
            after.owner == candidate
            and current.state is InstanceCloudState.RUNNING
            and current.has_alias_allocation(candidate.network_interface_name, allocation_id)
        ):
            raise PermanentHACloudError(
                "missing former Compute is not bound to exact candidate ownership"
            )
        return ClusterCloudObservation(
            allocation=after,
            former=former,
            candidate=current,
            former_owner=former_owner,
            candidate_owner=candidate,
        )

    def request_stop(self, instance_id: str, operation_id: str) -> bool:
        """Observe once and request Stop only for a freshly RUNNING instance."""
        observation = self._read_instance(instance_id)
        if observation.state is InstanceCloudState.STOPPED:
            return True
        if observation.state in {InstanceCloudState.ERROR, InstanceCloudState.UNKNOWN}:
            raise AmbiguousHACloudError(
                f"Compute instance {instance_id} is {observation.state.value}, not authoritatively stopped"
            )
        if observation.state is InstanceCloudState.RUNNING:
            self._call(
                f"cannot stop Compute instance {instance_id}",
                lambda: self._instance_stopper(instance_id, operation_id),
            )
        return False

    def require_stopped(
        self,
        instance_id: str,
        operation_id: str | None = None,
    ) -> ComputeObservation:
        """Stop a running former owner and require an authoritative STOPPED read."""
        stop_requested = False
        for attempt in range(self._attempts):
            observation = self._read_instance(instance_id)
            state = observation.state
            if state is InstanceCloudState.STOPPED:
                return observation
            if state is InstanceCloudState.RUNNING and not stop_requested:
                self._call(
                    f"cannot stop Compute instance {instance_id}",
                    lambda: (
                        self._instance_stopper(instance_id, operation_id)
                        if operation_id is not None
                        else self._instance_stopper(instance_id)
                    ),
                )
                stop_requested = True
            elif state in {InstanceCloudState.ERROR, InstanceCloudState.UNKNOWN}:
                raise AmbiguousHACloudError(
                    f"Compute instance {instance_id} is {state.value}, not authoritatively stopped"
                )
            if attempt + 1 < self._attempts:
                self._sleep(self._poll_interval)
        raise RetryableHACloudError(
            f"Compute instance {instance_id} did not become STOPPED within the bounded poll"
        )

    def require_compute_attachment(
        self,
        allocation_id: str,
        owner: AllocationOwner,
        *,
        present: bool,
    ) -> ComputeObservation:
        """Require the exact NIC specification to agree with allocation ownership."""

        for attempt in range(self._attempts):
            observation = self._read_instance(owner.instance_id)
            if observation.state in {InstanceCloudState.ERROR, InstanceCloudState.UNKNOWN}:
                raise AmbiguousHACloudError(
                    f"Compute instance {owner.instance_id} is {observation.state.value}"
                )
            if observation.state in {
                InstanceCloudState.STOPPING,
                InstanceCloudState.TRANSITIONAL,
            }:
                if attempt + 1 < self._attempts:
                    self._sleep(self._poll_interval)
                    continue
                raise RetryableHACloudError(
                    f"Compute instance {owner.instance_id} did not reach a stable state"
                )
            matches = observation.has_alias_allocation(
                owner.network_interface_name,
                allocation_id,
            )
            if matches is present:
                return observation
            if attempt + 1 < self._attempts:
                self._sleep(self._poll_interval)
        expected = "contain" if present else "exclude"
        raise RetryableHACloudError(
            f"Compute instance {owner.instance_id} NIC {owner.network_interface_name} "
            f"did not {expected} allocation {allocation_id}"
        )

    def require_former_attachment_absent(
        self,
        allocation_id: str,
        former_owner: AllocationOwner,
        candidate: AllocationOwner,
        operation_id: str | None = None,
    ) -> None:
        """Detach only the exact former attachment and prove that it is absent."""
        detach_requested = False
        for attempt in range(self._attempts):
            owner = self._read_allocation(allocation_id).owner
            if owner is None or owner == candidate:
                return
            if owner != former_owner:
                raise PermanentHACloudError(
                    f"allocation {allocation_id} belongs to unexpected owner {owner.instance_id}/"
                    f"{owner.network_interface_name}"
                )
            if not detach_requested:
                self._call(
                    f"cannot detach allocation {allocation_id} from former owner",
                    lambda: self._alias_allocation_setter(
                        former_owner.instance_id,
                        former_owner.network_interface_name,
                        allocation_id,
                        False,
                        *(() if operation_id is None else (operation_id,)),
                    ),
                )
                detach_requested = True
            if attempt + 1 < self._attempts:
                self._sleep(self._poll_interval)
        raise RetryableHACloudError(f"allocation {allocation_id} remained attached to former owner")

    def require_candidate_attachment(
        self,
        allocation_id: str,
        candidate: AllocationOwner,
        operation_id: str | None = None,
    ) -> None:
        """Attach to the exact candidate and require an exact ownership re-read."""
        attach_requested = False
        for attempt in range(self._attempts):
            owner = self._read_allocation(allocation_id).owner
            if owner == candidate:
                return
            if owner is not None:
                raise PermanentHACloudError(
                    f"allocation {allocation_id} became attached to unexpected owner "
                    f"{owner.instance_id}/{owner.network_interface_name}"
                )
            if not attach_requested:
                self._call(
                    f"cannot attach allocation {allocation_id} to candidate",
                    lambda: self._alias_allocation_setter(
                        candidate.instance_id,
                        candidate.network_interface_name,
                        allocation_id,
                        True,
                        *(() if operation_id is None else (operation_id,)),
                    ),
                )
                attach_requested = True
            if attempt + 1 < self._attempts:
                self._sleep(self._poll_interval)
        raise RetryableHACloudError(
            f"allocation {allocation_id} was not confirmed on the candidate"
        )

    def transfer_private_allocation(
        self,
        *,
        allocation_id: str,
        former_owner: AllocationOwner,
        candidate: AllocationOwner,
    ) -> AllocationTransferProof:
        """Perform the only safe ownership sequence and return ordered proof stages."""
        if not allocation_id or not all(
            (
                former_owner.instance_id,
                former_owner.network_interface_name,
                candidate.instance_id,
                candidate.network_interface_name,
            )
        ):
            raise PermanentHACloudError("allocation and owner identities must be non-empty")
        if former_owner.instance_id == candidate.instance_id:
            raise PermanentHACloudError(
                "former owner and candidate must be distinct Compute instances"
            )

        former_compute = self.require_stopped(former_owner.instance_id)
        stages = [TransferStage.FORMER_OWNER_STOPPED]
        self.require_former_attachment_absent(allocation_id, former_owner, candidate)
        former_compute = self.require_compute_attachment(allocation_id, former_owner, present=False)
        stages.append(TransferStage.FORMER_ATTACHMENT_ABSENT)
        self.require_candidate_attachment(allocation_id, candidate)
        stages.append(TransferStage.CANDIDATE_ATTACHMENT_EXACT)

        final_owner = self._read_allocation(allocation_id).owner
        if final_owner != candidate:
            raise AmbiguousHACloudError(
                f"allocation {allocation_id} ownership changed before final confirmation"
            )
        candidate_compute = self.require_compute_attachment(allocation_id, candidate, present=True)
        former_compute = self.require_stopped(former_owner.instance_id)
        former_compute = self.require_compute_attachment(allocation_id, former_owner, present=False)
        final_owner = self._read_allocation(allocation_id).owner
        if final_owner != candidate:
            raise AmbiguousHACloudError(
                f"allocation {allocation_id} ownership changed after candidate Compute read"
            )
        stages.append(TransferStage.OWNERSHIP_CONFIRMED)
        return AllocationTransferProof(
            allocation_id=allocation_id,
            former_instance_id=former_owner.instance_id,
            candidate=candidate,
            former_compute_state=former_compute.state,
            candidate_compute_state=candidate_compute.state,
            ownership_epoch=candidate_compute.resource_version,
            stages=tuple(stages),
        )
