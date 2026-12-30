"""Service-bound Nebius operation transport. Callers own acceptance and acknowledgement."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from .errors import (
    NebiusOperationTimeout,
    NebiusReadUnavailable,
    NebiusResponseError,
    OperationUnavailable,
    is_transport_error,
)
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
    LiveOperations,
    Mutation,
    MutationBindingError,
    _check_unchanged,
    _live,
    _LiveOperation,
    _owner,
    _reseal,
    _resolve_submission,
    _Token,
    message_digest,
)
from .observations import ObservedInstanceCreation, instance_creation
from .pagination import collect_nebius_pages, nebius_resource_id
from .policy import ReadPolicy


def operation_id(operation: OperationValue) -> str:
    """Return the validated identity as a plain string for existing journal owners."""
    response = _response(operation)
    if isinstance(operation, AcceptedOperation):
        if getattr(response, "id", None) != operation.id:
            raise OperationIdentityError(
                "Cloud operation identity changed", operation_id=operation.id
            )
        return str(operation.id)
    # A polled operation claims no request type: its provider ID is read as is.
    value = getattr(response, "id", None)
    if value is None or value == "":
        return ""
    return str(CloudOperationId(value))


def accepted_resource_id(operation: OperationValue) -> str:
    """The resource an operation acted on, as the provider reports it.

    Supported SDK operations carry no result resource; the operation's own
    ``resource_id`` is the only provider statement of it.
    """
    return str(getattr(_response(operation), "resource_id", "") or "")


@dataclass(frozen=True)
class PolledOperation:
    """An operation read by ID from a resource's inventory, not one this run accepted.

    Only its validated identity is stored; the provider response stays
    adapter-owned. No request type is claimed for it, but it is bound to the
    resource whose inventory listed it: every later read or wait, including one
    that failed, refuses a response for any other or no resource.
    """

    id: CloudOperationId
    resource_id: str = field(repr=False)
    _token: _Token = field(repr=False, compare=False)

    def __copy__(self) -> PolledOperation:
        return self

    def __deepcopy__(self, memo: Any) -> PolledOperation:
        return self


@dataclass(frozen=True)
class ListedOperation:
    """One operation the provider lists for a resource, detached from the SDK.

    ``status_code`` is ``None`` while the operation has no terminal status.
    The listed request stays as exact ``google.protobuf.Any`` bytes; only
    :meth:`request_sha256` decodes it, for one registered request type.
    """

    id: str
    resource_id: str
    status_code: int | None
    _request: bytes = field(repr=False)

    @property
    def terminal(self) -> bool:
        return self.status_code is not None

    def request_sha256(self, request_name: str) -> str | None:
        """The exact listed request's digest when it is a ``request_name``, else ``None``."""
        request = self._unpack(request_name)
        return message_digest(request) if request is not None else None

    def instance_creation(self) -> ObservedInstanceCreation | None:
        """Project a listed Compute creation into private-data-free evidence."""
        request = self._unpack("CreateInstanceRequest")
        if request is None:
            return None
        return instance_creation(request, message_digest(request))

    def _unpack(self, request_name: str) -> Any:
        from google.protobuf.any_pb2 import Any as PackedAny  # type: ignore[import-untyped]

        packed = PackedAny.FromString(self._request)
        request = MUTATIONS[request_name].new_request()
        if not packed.Unpack(request.__pb2_message__):
            return None
        return request


def _listed(item: Any) -> ListedOperation:
    raw = getattr(item, "__pb2_message__", item)
    terminal = raw.HasField("status")
    return ListedOperation(
        id=raw.id,
        resource_id=raw.resource_id,
        status_code=int(raw.status.code) if terminal else None,
        _request=raw.request.SerializeToString(),
    )


OperationValue = AcceptedOperation | PolledOperation
"""An adapter-issued operation value; only these reach the live provider state."""


def _response(operation: OperationValue) -> Any:
    """The live response of an open client's value, still bound to its identity.

    A retained value outlives neither its client nor its binding: a closed
    client fails before any provider state is read, and a resource-scoped value
    refuses a response for another resource.
    """
    if not isinstance(operation, (AcceptedOperation, PolledOperation)):
        raise TypeError("Operation helpers require an adapter-issued operation value")
    owner, live = _owner(operation)
    owner.require_open()
    response = _check_unchanged(live, operation.id)
    if isinstance(operation, PolledOperation):
        _require_resource(response, operation.resource_id, operation.id)
    return response


def operation_endpoint(service: Any) -> Any:
    return service.operation_service()


@dataclass(frozen=True)
class OperationRef:
    """An accepted ID tied to the operation endpoint for its request type.

    The endpoint and the owner's open check stay adapter-owned.
    """

    mutation: Mutation
    identifier: CloudOperationId
    _token: _Token = field(repr=False, compare=False)

    @classmethod
    def for_request(
        cls, sdk: Any, request_name: str, identifier: str, live: LiveOperations
    ) -> OperationRef:
        accepted_id = CloudOperationId(identifier)
        mutation = MUTATIONS.get(request_name) if isinstance(request_name, str) else None
        if mutation is None:
            raise MutationBindingError("Accepted effect has no originating mutation descriptor")
        service = mutation.service(sdk)
        mutation.check_service(service)
        return live.issue(
            lambda token: cls(mutation, accepted_id, token),
            _LiveOperation(endpoint=operation_endpoint(service)),
        )

    def __copy__(self) -> OperationRef:
        return self

    def __deepcopy__(self, memo: Any) -> OperationRef:
        return self

    def poll_once(self, policy: ReadPolicy) -> AcceptedOperation:
        owner, live = _owner(self)
        owner.require_open()
        response = _poll_once(
            live.endpoint, self.identifier, policy, service=self.mutation.service_name
        )
        return owner.issue(
            lambda token: AcceptedOperation(self.mutation, self.identifier, token),
            _LiveOperation(response=response),
        )


def _poll_once(
    endpoint: Any,
    identifier: CloudOperationId,
    policy: ReadPolicy,
    *,
    service: str = "Operation",
) -> Any:
    from nebius.api.nebius.common.v1 import GetOperationRequest

    try:
        operation = policy.issue(
            lambda options: _resolve_submission(
                endpoint.get(GetOperationRequest(id=identifier), **options)
            ),
            kind="Operation",
            service=service,
            action="poll",
        )
    except TimeoutError as error:
        raise NebiusOperationTimeout(
            "Cloud operation lookup timed out",
            cause=error,
            service=service,
            action="poll",
            operation_id=identifier,
        ) from error
    except NebiusReadUnavailable as error:
        raise OperationUnavailable(
            "Cloud operation is unavailable, completion not yet confirmed",
            cause=error,
            service=service,
            action="poll",
            operation_id=identifier,
        ) from error
    if CloudOperationId(getattr(operation, "id", None)) != identifier:
        raise OperationIdentityError("Cloud operation identity changed", operation_id=identifier)
    return operation


def list_resource_operations(
    endpoint: Any,
    identifier: str,
    *,
    page_size: int,
    context: str,
    request_kwargs: Callable[[], Mapping[str, Any]],
    service: str = "Operation",
) -> tuple[ListedOperation, ...]:
    from nebius.api.nebius.common.v1 import ListOperationsRequest

    policy = ReadPolicy(request_kwargs=request_kwargs)
    listed = collect_nebius_pages(
        lambda token: policy.issue(
            lambda options: _resolve_submission(
                endpoint.list(
                    ListOperationsRequest(
                        resource_id=identifier, page_size=page_size, page_token=token
                    ),
                    **options,
                )
            ),
            kind="Operation",
            service=service,
            action="list",
            resource_id=identifier,
        ),
        context=context,
        items_field="operations",
        item_identity=nebius_resource_id,
    )
    return tuple(_listed(item) for item in listed)


class ResourceOperations:
    """List and poll operations on a single resource service endpoint."""

    def __init__(self, service: Any, live: LiveOperations) -> None:
        self._live = live
        self._endpoint = operation_endpoint(service)
        self._service = getattr(service, "__service_name__", "Operation")

    def list_for_resource(
        self,
        identifier: str,
        *,
        page_size: int,
        context: str,
        request_kwargs: Callable[[], Mapping[str, Any]],
    ) -> tuple[ListedOperation, ...]:
        self._live.require_open()
        return list_resource_operations(
            self._endpoint,
            identifier,
            page_size=page_size,
            context=context,
            request_kwargs=request_kwargs,
            service=self._service,
        )

    def poll(self, identifier: str, policy: ReadPolicy, *, resource_id: str) -> PolledOperation:
        self._live.require_open()
        operation = _poll_once(
            self._endpoint, CloudOperationId(identifier), policy, service=self._service
        )
        accepted_id = CloudOperationId(identifier)
        _require_resource(operation, resource_id, accepted_id)
        return self._live.issue(
            lambda token: PolledOperation(accepted_id, resource_id, token),
            _LiveOperation(response=operation),
        )


def partition_resource_operations(
    operations: tuple[ListedOperation, ...], identifier: str
) -> tuple[list[str], list[str]]:
    """Split resource-scoped List results by terminal status, including failures."""
    completed: list[str] = []
    pending: list[str] = []
    for item in operations:
        if not item.id or item.resource_id != identifier:
            raise OperationIdentityError(
                "Provider operation inventory has ambiguous resource identity"
            )
        item_id = str(CloudOperationId(item.id))
        if item.terminal:
            completed.append(item_id)
        else:
            pending.append(item_id)
    return completed, pending


@contextmanager
def _same_operation(operation: OperationValue) -> Iterator[None]:
    _owner(operation)[0].require_open()
    # The SDK waiter updates the operation wrapper in place, including its ID.
    identifier = operation_id(operation)
    service = (
        operation.mutation.service_name if isinstance(operation, AcceptedOperation) else "Operation"
    )
    try:
        yield
    except TimeoutError as error:
        raise NebiusOperationTimeout(
            "Cloud operation wait timed out",
            cause=error,
            service=service,
            action="wait",
            operation_id=identifier,
        ) from error
    except Exception as error:
        if not is_transport_error(error):
            raise
        raise OperationUnavailable(
            "Cloud operation wait failed",
            cause=error,
            service=service,
            action="wait",
            operation_id=identifier,
        ) from error
    finally:
        live = _live(operation)
        _reseal(live)
        if identifier and getattr(live.response, "id", None) != identifier:
            raise OperationIdentityError(
                "Cloud operation identity changed during wait", operation_id=identifier
            )
        # A waiter's newer read must still describe the polled resource; a
        # contradiction outranks whatever the waiter raised.
        if isinstance(operation, PolledOperation):
            _require_resource(live.response, operation.resource_id, identifier)


def wait_bounded(operation: OperationValue, **options: Any) -> None:
    response = _response(operation)
    if not callable(getattr(response, "sync_wait", None)):
        raise MissingCompletionInterface("VM-HA mutation returned no bounded operation waiter")
    with _same_operation(operation):
        response.sync_wait(**options)


class MissingCompletionInterface(NebiusResponseError):
    pass


def wait_workstation(operation: OperationValue, *, required: bool = True) -> None:
    """Use the workstation SDK defaults and its supported completion interfaces."""
    response = _response(operation)
    with _same_operation(operation):
        if hasattr(response, "sync_wait"):
            response.sync_wait()
        elif hasattr(response, "wait"):
            response.wait()
        elif required:
            raise MissingCompletionInterface("Cloud operation returned no completion interface")


def _operation_field(operation: OperationValue, field: str, *, required: bool = False) -> Any:
    """Inspect the response in hand without polling or converting invalid flags."""
    identifier = operation.id if isinstance(operation, AcceptedOperation) else None
    service = operation.mutation.service_name if isinstance(operation, AcceptedOperation) else None
    response = _response(operation)
    try:
        method = getattr(response, field, None)
        if callable(method):
            return method()
    except Exception as error:
        if not is_transport_error(error):
            raise
        raise OperationStatusError(
            f"Cloud operation {field} is unavailable",
            cause=error,
            operation_id=identifier,
            service=service,
            kind="Operation",
            action=field,
        ) from error
    if required:
        raise OperationStatusError(
            f"Cloud operation exposes no {field} interface",
            operation_id=identifier,
            service=service,
            kind="Operation",
            action=field,
        )
    return None


def _done(operation: OperationValue, *, required: bool = False) -> bool | None:
    return _operation_field(operation, "done", required=required)


def _success(operation: OperationValue) -> bool:
    """Only a boolean terminal status can authorize a success or failure."""
    succeeded = _operation_field(operation, "successful")
    identifier = operation.id if isinstance(operation, AcceptedOperation) else None
    if succeeded is None:
        raise OperationStatusError(
            "Cloud operation exposed no terminal success status", operation_id=identifier
        )
    if type(succeeded) is not bool:
        raise OperationStatusError(
            "Cloud operation success status is invalid", operation_id=identifier
        )
    return succeeded


def _status(operation: OperationValue, *, required: bool = False) -> Any:
    return _operation_field(operation, "status", required=required)


def terminal_failure_code(operation: OperationValue) -> str | None:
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
    operation: OperationValue, *, wait: Callable[[Any], None], context: str
) -> OperationOutcome:
    """Recover a known terminal outcome even when the SDK waiter raised."""
    try:
        wait(operation)
    except (OperationIdentityError, AssertionError, TypeError, AttributeError):
        raise
    except Exception as error:
        # Only an open client may recover a terminal state the waiter left
        # behind; a closed client's own failure is raised, never translated.
        _owner(operation)[0].require_open()
        if _done(operation) is not True:
            raise OperationUnavailable(f"{context} remains ambiguous", cause=error) from error
    if _done(operation) is not True:
        raise OperationStatusError(f"{context} is not terminal")
    try:
        succeeded = _success(operation)
    except (OperationIdentityError, AssertionError, TypeError, AttributeError):
        raise
    except Exception as error:
        raise OperationStatusError(f"{context} status is unavailable", cause=error) from error
    if succeeded:
        return OperationOutcome.SUCCEEDED
    return OperationOutcome.FAILED


class OperationStatusError(NebiusResponseError):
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
    operation: OperationValue,
    *,
    wait: Callable[[Any], None],
    pending_error: str,
) -> None:
    """Wait for settlement, which includes a terminal provider failure."""
    wait(operation)
    if not _done(operation, required=True):
        raise OperationStatusError(pending_error, operation_id=operation.id)


def _inspect_outcome(
    operation: OperationValue, identifier: CloudOperationId, resource_id: str | None
) -> OperationOutcome:
    if operation_id(operation) != identifier:
        raise OperationIdentityError("Cloud operation identity changed", operation_id=identifier)
    if resource_id is not None:
        _check_resource_identity(operation, resource_id)
    try:
        completed = _done(operation)
    except (
        OperationIdentityError,
        OperationStatusError,
        AssertionError,
        TypeError,
        AttributeError,
    ):
        raise
    except Exception as error:
        raise OperationStatusError(
            "Cloud operation completion status is unavailable", cause=error, operation_id=identifier
        ) from error
    if type(completed) is not bool:
        raise OperationStatusError(
            "Cloud operation completion status is invalid", operation_id=identifier
        )
    if not completed:
        return OperationOutcome.PENDING
    try:
        succeeded = _success(operation)
    except (
        OperationIdentityError,
        OperationStatusError,
        AssertionError,
        TypeError,
        AttributeError,
    ):
        raise
    except Exception as error:
        raise OperationStatusError(
            "Cloud operation success status is unavailable", cause=error, operation_id=identifier
        ) from error
    if succeeded:
        return OperationOutcome.SUCCEEDED
    return OperationOutcome.FAILED


def _check_resource_identity(operation: OperationValue, resource_id: str) -> None:
    _require_resource(_response(operation), resource_id, operation_id(operation))


def _require_resource(response: Any, resource_id: str, identifier: str) -> None:
    if getattr(response, "resource_id", None) != resource_id:
        raise OperationResourceIdentityError(
            "Cloud operation resource identity changed",
            operation_id=identifier,
            resource_id=resource_id,
        )
