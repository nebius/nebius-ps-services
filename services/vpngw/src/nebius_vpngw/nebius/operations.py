"""Service-bound Nebius operation transport. Callers own acceptance and acknowledgement."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from .mutations import MUTATIONS
from .pagination import collect_nebius_pages, nebius_resource_id
from .policy import ReadPolicy


def accepted_operation(request: Any) -> Any:
    """Resolve submission or Get without waiting for the operation to complete."""
    waiter = getattr(request, "wait", None)
    return waiter() if callable(waiter) else request


def operation_id(operation: Any) -> str:
    return str(getattr(operation, "id", "") or "")


def operation_resource_id(operation: Any, *, identify_resource: Callable[[Any], str | None]) -> str:
    """Prefer the owner's supported result resource shape to the operation's resource ID."""
    resource = getattr(getattr(operation, "result", None), "resource", None)
    return identify_resource(resource) or str(getattr(operation, "resource_id", "") or "")


class OperationIdentityError(RuntimeError):
    pass


def operation_endpoint(service: Any) -> Any:
    return service.operation_service()


def originating_endpoint(sdk: Any, request_name: str) -> Any:
    return operation_endpoint(MUTATIONS[request_name].service(sdk))


@dataclass(frozen=True)
class OperationRef:
    """An opaque ID and the originating service's operation endpoint."""

    endpoint: Any
    identifier: str

    @classmethod
    def for_request(cls, sdk: Any, request_name: str, identifier: str) -> OperationRef:
        return cls(originating_endpoint(sdk, request_name), identifier)

    def poll_once(self, policy: ReadPolicy) -> Any:
        from nebius.api.nebius.common.v1 import GetOperationRequest

        if not self.identifier:
            raise OperationIdentityError("Cloud operation identity is missing")
        operation = policy.issue(
            lambda options: accepted_operation(
                self.endpoint.get(GetOperationRequest(id=self.identifier), **options)
            )
        )
        if operation_id(operation) != self.identifier:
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
        if identifier and operation_id(operation) != identifier:
            raise OperationIdentityError("Cloud operation identity changed during wait")


def wait_bounded(operation: Any, **options: Any) -> None:
    if not callable(getattr(operation, "sync_wait", None)):
        raise RuntimeError("VM-HA mutation returned no bounded operation waiter")
    with _same_operation(operation):
        operation.sync_wait(**options)


class MissingCompletionInterface(RuntimeError):
    pass


def wait_workstation(operation: Any, *, required: bool = True) -> None:
    """Use the workstation SDK defaults and its supported completion interfaces."""
    with _same_operation(operation):
        if hasattr(operation, "sync_wait"):
            operation.sync_wait()
        elif hasattr(operation, "wait"):
            operation.wait()
        elif required:
            raise MissingCompletionInterface("Cloud operation returned no completion interface")


def operation_done(operation: Any, *, required: bool = False) -> bool | None:
    """Read the SDK completion flag without normalizing an invalid flag to pending."""
    if required:
        return operation.done()
    done = getattr(operation, "done", None)
    return done() if callable(done) else None


def operation_success(operation: Any, *, required: bool = False) -> bool | None:
    """Read the terminal result when supported. SDK failures reach the caller."""
    if required:
        return bool(operation.successful())
    successful = getattr(operation, "successful", None)
    return bool(successful()) if callable(successful) else None


def operation_status(operation: Any, *, required: bool = False) -> Any:
    if required:
        return operation.status()
    status = getattr(operation, "status", None)
    return status() if callable(status) else None


def terminal_failure_code(operation: Any) -> str | None:
    """Return an explicit non-OK status only when the operation is terminal."""
    code = getattr(getattr(operation_status(operation), "code", None), "name", None)
    if operation_done(operation) and isinstance(code, str) and code != "OK":
        return code
    return None


def wait_for_completion(operation: Any, *, wait: Callable[[Any], None], pending_error: str) -> None:
    """Wait for settlement, which includes a terminal provider failure."""
    wait(operation)
    if not operation_done(operation, required=True):
        raise RuntimeError(pending_error)


def wait_for_terminal_outcome(operation: Any, *, wait: Callable[[Any], None], context: str) -> bool:
    """Recover a known terminal outcome even when the SDK waiter raised."""
    try:
        wait(operation)
    except OperationIdentityError:
        raise
    except Exception as error:
        if not operation_done(operation):
            raise RuntimeError(f"{context} remains ambiguous") from error
    if not operation_done(operation):
        raise RuntimeError(f"{context} is not terminal")
    try:
        succeeded = operation_success(operation)
    except Exception as error:
        raise RuntimeError(f"{context} status is unavailable") from error
    if succeeded is None:
        raise RuntimeError(f"{context} is not terminal")
    return succeeded


class OperationStatusError(RuntimeError):
    pass


def observed_outcome(
    operation: Any, *, identifier: str, resource_id: str | None = None
) -> bool | None:
    """Inspect this response only. None denotes a proven pending operation."""
    if operation_id(operation) != identifier:
        raise OperationIdentityError("Cloud operation identity changed")
    if resource_id is not None and getattr(operation, "resource_id", None) != resource_id:
        raise OperationIdentityError("Cloud operation resource identity changed")
    try:
        completed = operation_done(operation)
    except Exception as error:
        raise OperationStatusError("Cloud operation completion status is unavailable") from error
    if type(completed) is not bool:
        raise OperationStatusError("Cloud operation completion status is invalid")
    if not completed:
        return None
    try:
        succeeded = operation_success(operation)
    except Exception as error:
        raise OperationStatusError("Cloud operation success status is unavailable") from error
    if succeeded is None:
        raise OperationStatusError("Cloud operation exposed no terminal success status")
    return succeeded
