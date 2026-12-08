"""Service-bound Nebius operation transport. Callers own acceptance and acknowledgement."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from .identities import (
    CloudOperationId,
    OperationResourceIdentityError,
)
from .identities import (
    OperationIdentityError as OperationIdentityError,
)
from .mutations import (
    MUTATIONS,
    AcceptedOperation,
    Mutation,
    MutationBindingError,
    _resolve_submission,
)
from .pagination import collect_nebius_pages, nebius_resource_id
from .policy import ReadPolicy


def operation_id(operation: Any) -> str:
    """Return the validated identity as a plain string for existing journal owners."""
    if isinstance(operation, AcceptedOperation):
        if getattr(operation._response, "id", None) != operation.id:
            raise OperationIdentityError("Cloud operation identity changed")
        return str(operation.id)
    value = getattr(operation, "id", None)
    if value is None or value == "":
        return ""
    return str(CloudOperationId(value))


def operation_resource_id(operation: Any, *, identify_resource: Callable[[Any], str | None]) -> str:
    """Prefer the owner's supported result resource shape to the operation's resource ID."""
    operation = _response(operation)
    resource = getattr(getattr(operation, "result", None), "resource", None)
    return identify_resource(resource) or str(getattr(operation, "resource_id", "") or "")


def _response(operation: Any) -> Any:
    return operation._response if isinstance(operation, AcceptedOperation) else operation


def operation_endpoint(service: Any) -> Any:
    return service.operation_service()


@dataclass(frozen=True)
class OperationRef:
    """An accepted ID tied to the operation endpoint for its request type."""

    mutation: Mutation
    identifier: CloudOperationId
    _endpoint: Any = field(repr=False)

    @classmethod
    def for_request(cls, sdk: Any, request_name: str, identifier: str) -> OperationRef:
        accepted_id = CloudOperationId(identifier)
        mutation = MUTATIONS.get(request_name) if isinstance(request_name, str) else None
        if mutation is None:
            raise MutationBindingError("Accepted effect has no originating mutation descriptor")
        service = mutation.service(sdk)
        mutation.check_service(service)
        return cls(mutation, accepted_id, operation_endpoint(service))

    def poll_once(self, policy: ReadPolicy) -> AcceptedOperation:
        response = _poll_once(self._endpoint, self.identifier, policy)
        return AcceptedOperation(self.mutation, self.identifier, response)


def _poll_once(endpoint: Any, identifier: CloudOperationId, policy: ReadPolicy) -> Any:
    from nebius.api.nebius.common.v1 import GetOperationRequest

    operation = policy.issue(
        lambda options: _resolve_submission(
            endpoint.get(GetOperationRequest(id=identifier), **options)
        )
    )
    if CloudOperationId(getattr(operation, "id", None)) != identifier:
        raise OperationIdentityError("Cloud operation identity changed")
    return operation


def list_resource_operations(
    endpoint: Any,
    identifier: str,
    *,
    page_size: int,
    context: str,
    request_kwargs: Callable[[], Mapping[str, Any]],
) -> tuple[Any, ...]:
    from nebius.api.nebius.common.v1 import ListOperationsRequest

    return collect_nebius_pages(
        lambda token: endpoint.list(
            ListOperationsRequest(resource_id=identifier, page_size=page_size, page_token=token),
            **request_kwargs(),
        ),
        context=context,
        items_field="operations",
        item_identity=nebius_resource_id,
    )


class ResourceOperations:
    """List and poll operations on a single resource service endpoint."""

    def __init__(self, service: Any) -> None:
        self._endpoint = operation_endpoint(service)

    def list_for_resource(
        self,
        identifier: str,
        *,
        page_size: int,
        context: str,
        request_kwargs: Callable[[], Mapping[str, Any]],
    ) -> tuple[Any, ...]:
        return list_resource_operations(
            self._endpoint,
            identifier,
            page_size=page_size,
            context=context,
            request_kwargs=request_kwargs,
        )

    def poll(self, identifier: str, policy: ReadPolicy, *, resource_id: str) -> Any:
        operation = _poll_once(self._endpoint, CloudOperationId(identifier), policy)
        _check_resource_identity(operation, resource_id)
        return operation


def partition_resource_operations(
    operations: tuple[Any, ...], identifier: str
) -> tuple[list[str], list[str]]:
    """Split resource-scoped List results by terminal status, including failures."""
    completed: list[str] = []
    pending: list[str] = []
    for item in operations:
        item_id = nebius_resource_id(item)
        if not item_id or str(getattr(item, "resource_id", "")) != identifier:
            raise RuntimeError("Provider operation inventory has ambiguous resource identity")
        item_id = str(CloudOperationId(item_id))
        if getattr(item, "status", None) is None:
            pending.append(item_id)
        else:
            completed.append(item_id)
    return completed, pending


@contextmanager
def _same_operation(operation: Any) -> Iterator[None]:
    # The SDK waiter updates the operation wrapper in place, including its ID.
    identifier = operation_id(operation)
    try:
        yield
    finally:
        if identifier and getattr(_response(operation), "id", None) != identifier:
            raise OperationIdentityError("Cloud operation identity changed during wait")


def wait_bounded(operation: Any, **options: Any) -> None:
    response = _response(operation)
    if not callable(getattr(response, "sync_wait", None)):
        raise RuntimeError("VM-HA mutation returned no bounded operation waiter")
    with _same_operation(operation):
        response.sync_wait(**options)


class MissingCompletionInterface(RuntimeError):
    pass


def wait_workstation(operation: Any, *, required: bool = True) -> None:
    """Use the workstation SDK defaults and its supported completion interfaces."""
    response = _response(operation)
    with _same_operation(operation):
        if hasattr(response, "sync_wait"):
            response.sync_wait()
        elif hasattr(response, "wait"):
            response.wait()
        elif required:
            raise MissingCompletionInterface("Cloud operation returned no completion interface")


def _done(operation: Any, *, required: bool = False) -> bool | None:
    """Read the SDK completion flag without normalizing an invalid flag to pending."""
    operation = _response(operation)
    if required:
        return operation.done()
    done = getattr(operation, "done", None)
    return done() if callable(done) else None


def _success(operation: Any, *, required: bool = False) -> bool | None:
    """Read the terminal result when supported. SDK failures reach the caller."""
    operation = _response(operation)
    if required:
        return bool(operation.successful())
    successful = getattr(operation, "successful", None)
    return bool(successful()) if callable(successful) else None


def _status(operation: Any, *, required: bool = False) -> Any:
    operation = _response(operation)
    if required:
        return operation.status()
    status = getattr(operation, "status", None)
    return status() if callable(status) else None


def terminal_failure_code(operation: Any) -> str | None:
    """Return an explicit non-OK status only when the operation is terminal."""
    code = getattr(getattr(_status(operation), "code", None), "name", None)
    if _done(operation) and isinstance(code, str) and code != "OK":
        return code
    return None


class OperationOutcome(Enum):
    PENDING = "pending"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


def wait_for_terminal_outcome(
    operation: Any, *, wait: Callable[[Any], None], context: str
) -> OperationOutcome:
    """Recover a known terminal outcome even when the SDK waiter raised."""
    try:
        wait(operation)
    except OperationIdentityError:
        raise
    except Exception as error:
        if not _done(operation):
            raise RuntimeError(f"{context} remains ambiguous") from error
    if not _done(operation):
        raise RuntimeError(f"{context} is not terminal")
    try:
        succeeded = _success(operation)
    except Exception as error:
        raise RuntimeError(f"{context} status is unavailable") from error
    if succeeded is None:
        raise RuntimeError(f"{context} is not terminal")
    if succeeded:
        return OperationOutcome.SUCCEEDED
    return OperationOutcome.FAILED


class OperationStatusError(RuntimeError):
    pass


def operation_outcome(
    operation: AcceptedOperation, *, resource_id: str | None = None
) -> OperationOutcome:
    """Inspect the accepted response already in hand, without making another Get."""
    return _inspect_outcome(operation, operation.id, resource_id)


@dataclass(frozen=True)
class OperationEvidence:
    """The terminal flag and numeric failure code that a diagnostic may export."""

    operation_id: CloudOperationId
    done: bool
    failure_code: int | None


def operation_evidence(operation: AcceptedOperation) -> OperationEvidence:
    """Read the response in hand for a diagnostic, requiring both SDK interfaces."""
    status = _status(operation, required=True)
    return OperationEvidence(
        operation.id,
        bool(_done(operation, required=True)),
        status.code.value[0] if status else None,
    )


def wait_for_settlement(
    operation: AcceptedOperation, *, wait: Callable[[Any], None], pending_error: str
) -> None:
    """Wait for settlement, which includes a terminal provider failure."""
    wait(operation)
    if not _done(operation, required=True):
        raise RuntimeError(pending_error)


def _inspect_outcome(
    operation: Any, identifier: CloudOperationId, resource_id: str | None
) -> OperationOutcome:
    if operation_id(operation) != identifier:
        raise OperationIdentityError("Cloud operation identity changed")
    if resource_id is not None:
        _check_resource_identity(operation, resource_id)
    try:
        completed = _done(operation)
    except OperationIdentityError:
        raise
    except Exception as error:
        raise OperationStatusError("Cloud operation completion status is unavailable") from error
    if type(completed) is not bool:
        raise OperationStatusError("Cloud operation completion status is invalid")
    if not completed:
        return OperationOutcome.PENDING
    try:
        successful = getattr(_response(operation), "successful", None)
        succeeded = successful() if callable(successful) else None
    except OperationIdentityError:
        raise
    except Exception as error:
        raise OperationStatusError("Cloud operation success status is unavailable") from error
    if succeeded is None:
        raise OperationStatusError("Cloud operation exposed no terminal success status")
    if type(succeeded) is not bool:
        raise OperationStatusError("Cloud operation success status is invalid")
    if succeeded:
        return OperationOutcome.SUCCEEDED
    return OperationOutcome.FAILED


def _check_resource_identity(operation: Any, resource_id: str) -> None:
    if getattr(_response(operation), "resource_id", None) != resource_id:
        raise OperationResourceIdentityError("Cloud operation resource identity changed")
