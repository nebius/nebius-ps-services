"""VPNGW failures and the only interpretation of Nebius request statuses."""

from __future__ import annotations

import re
from enum import Enum, auto


class FailureKind(Enum):
    AUTHENTICATION = auto()
    PERMISSION = auto()
    NOT_FOUND = auto()
    ALREADY_EXISTS = auto()
    ABORTED = auto()
    INVALID_REQUEST = auto()
    PRECONDITION = auto()
    UNSUPPORTED = auto()
    EXHAUSTED = auto()
    THROTTLED = auto()
    QUOTA = auto()
    UNAVAILABLE = auto()
    PROVIDER_DEADLINE = auto()
    LOCAL_DEADLINE = auto()
    CONNECTION = auto()
    LOCAL_PERMISSION = auto()
    OUT_OF_RANGE = auto()
    GATEWAY = auto()
    UNKNOWN = auto()


_STATUS = {
    "UNAUTHENTICATED": FailureKind.AUTHENTICATION,
    "PERMISSION_DENIED": FailureKind.PERMISSION,
    "NOT_FOUND": FailureKind.NOT_FOUND,
    "ALREADY_EXISTS": FailureKind.ALREADY_EXISTS,
    "ABORTED": FailureKind.ABORTED,
    "INVALID_ARGUMENT": FailureKind.INVALID_REQUEST,
    "OUT_OF_RANGE": FailureKind.OUT_OF_RANGE,
    "FAILED_PRECONDITION": FailureKind.PRECONDITION,
    "UNIMPLEMENTED": FailureKind.UNSUPPORTED,
    "RESOURCE_EXHAUSTED": FailureKind.EXHAUSTED,
    "UNAVAILABLE": FailureKind.UNAVAILABLE,
    "DEADLINE_EXCEEDED": FailureKind.PROVIDER_DEADLINE,
}


def _request_status(error: BaseException | None) -> object | None:
    # Guest journal readers import this module without the SDK installed.
    if error is None:
        return None
    try:
        from nebius.aio.service_error import RequestError
    except ImportError:
        return None
    return error.status if isinstance(error, RequestError) else None


def nebius_request_error_code(error: BaseException | None) -> str | None:
    """Only typed service statuses can prove absence or rejection."""
    if isinstance(error, NebiusRequestError):
        return error.code
    name = getattr(getattr(_request_status(error), "code", None), "name", None)
    if isinstance(name, str) and re.fullmatch(r"[A-Z][A-Z_0-9]{0,63}", name):
        return name
    return None


def failure_kind(error: BaseException | None) -> FailureKind:
    """Classify just this failure. Never grant absence through an arbitrary cause."""
    if isinstance(error, NebiusRequestError):
        if error.attempts == 0 and error.category is FailureKind.NOT_FOUND:
            return FailureKind.UNKNOWN
        return error.category
    if isinstance(error, TimeoutError):
        return FailureKind.LOCAL_DEADLINE
    if isinstance(error, ConnectionError):
        return FailureKind.CONNECTION
    if isinstance(error, PermissionError):
        return FailureKind.LOCAL_PERMISSION
    code = nebius_request_error_code(error)
    status = _request_status(error)
    details = getattr(status, "service_errors", ()) or ()
    if code == "RESOURCE_EXHAUSTED":
        fields = {getattr(getattr(item, "details", None), "field", None) for item in details}
        if "quota_failure" in fields:
            return FailureKind.QUOTA
        if "too_many_requests" in fields:
            return FailureKind.THROTTLED
    if code == "UNKNOWN" and not details:
        message = getattr(status, "message", None)
        if isinstance(message, str) and re.fullmatch(
            r"Received http2? header with status: 52[0-9]", message.strip()
        ):
            return FailureKind.GATEWAY
    return _STATUS.get(code or "", FailureKind.UNKNOWN)


def ha_failure_kind(error: BaseException) -> FailureKind:
    """HA also receives gRPC transport statuses, which cannot authorize creation."""
    if isinstance(error, NebiusRequestError) and error.code is None and error.__cause__:
        error = error.__cause__
    category = failure_kind(error)
    # Raw transport errors can reach the HA callback before read translation.
    # HA renders the exception after classifying it.
    if isinstance(error, Exception) and is_sdk_error(error):
        sanitize_cause(error)
    if category is not FailureKind.UNKNOWN:
        return category
    try:
        from grpc import RpcError  # type: ignore[import-untyped]
    except ImportError:
        return category
    if isinstance(error, RpcError):
        code = getattr(error, "code", None)
        if callable(code):
            try:
                status = code()
            except Exception:
                return category
            return _STATUS.get(getattr(status, "name", ""), category)
    return category


def has_failure(error: BaseException, category: FailureKind) -> bool:
    """For diagnostics only. Inspect explicit causes, never incidental context."""
    current: BaseException | None = error
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if failure_kind(current) is category:
            return True
        current = current.__cause__
    return False


def rejection_code(error: BaseException, extra: frozenset[str] = frozenset()) -> str | None:
    """A service rejection of this attempt cannot settle an earlier lost reply."""
    code = nebius_request_error_code(error)
    if code in extra or code in {
        "INVALID_ARGUMENT",
        "NOT_FOUND",
        "ALREADY_EXISTS",
        "PERMISSION_DENIED",
        "FAILED_PRECONDITION",
        "ABORTED",
        "OUT_OF_RANGE",
        "UNIMPLEMENTED",
        "UNAUTHENTICATED",
    }:
        return code
    return None


def sanitize_cause(error: BaseException) -> None:
    """Keep the original exceptions, statuses and frames, redact their renderings.

    Python renders explicit causes even with suppress_context. The SDK copies
    backend text into args and gRPC also renders details and debug text.
    """
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if hasattr(current, "__notes__"):
            delattr(current, "__notes__")
        if not isinstance(current, NebiusError):
            current.args = ("Nebius request failed",)
            if isinstance(current, OSError):
                if current.strerror is not None:
                    current.strerror = "Nebius request failed"
                if current.filename is not None:
                    del current.filename
                if current.filename2 is not None:
                    del current.filename2
            if type(current).__module__ == "grpc.aio._call":
                # AioRpcError renders these fields instead of Exception.args.
                vars(current).update(_details="Nebius request failed", _debug_error_string=None)
        # Incidental exceptions can be unrelated application failures. Do not
        # rewrite their arguments or let traceback rendering include them.
        current.__suppress_context__ = True
        current = current.__cause__


class NebiusError(RuntimeError):
    """Safe local message. Context is structured and never interpolated into repr."""

    service: str | None
    kind: str | None
    action: str | None
    resource_id: str | None
    operation_id: str | None
    request_id: str | None
    trace_id: str | None
    correlation_id: str | None
    attempts: int
    code: str | None
    category: FailureKind

    def __init__(
        self,
        message: str,
        *,
        cause: BaseException | None = None,
        service: str | None = None,
        action: str | None = None,
        kind: str | None = None,
        resource_id: str | None = None,
        operation_id: str | None = None,
        attempts: int | None = None,
    ) -> None:
        super().__init__(message)
        if isinstance(cause, NebiusError):
            service = service or cause.service
            kind = kind or cause.kind
            action = action or cause.action
            resource_id = resource_id or cause.resource_id
            operation_id = operation_id or cause.operation_id
            if attempts is None:
                attempts = cause.attempts
        self.service = service
        self.action = action
        self.kind = kind
        self.resource_id = resource_id
        self.attempts = 1 if attempts is None else attempts
        self.code = (
            cause.code if isinstance(cause, NebiusError) else nebius_request_error_code(cause)
        )
        self.category = cause.category if isinstance(cause, NebiusError) else failure_kind(cause)
        status = cause if isinstance(cause, NebiusError) else _request_status(cause)
        self.request_id = getattr(status, "request_id", None)
        self.trace_id = getattr(status, "trace_id", None)
        self.correlation_id = getattr(status, "correlation_id", None) or self.trace_id
        self.operation_id = operation_id or getattr(status, "operation_id", None)
        if cause is not None:
            sanitize_cause(cause)


class NebiusRequestError(NebiusError):
    """An individual provider request failed, with no inference about other calls."""


class SubmissionRejected(NebiusRequestError):
    """The provider rejected this submission. Earlier attempts remain independent."""


class SubmissionUncertain(NebiusRequestError):
    """No trustworthy acknowledgement was obtained. Do not infer replay authority."""


class OperationUnavailable(NebiusRequestError):
    """The accepted operation could not be observed."""


class NebiusOperationTimeout(NebiusError, TimeoutError):
    """A local timeout neither cancels an operation nor proves a rejection."""


class NebiusResponseError(NebiusError):
    """The provider response lacks required evidence."""


class NebiusCredentialError(NebiusError):
    """A credential source could not be used."""


class WorkloadProjectError(ValueError):
    """A configured workload scope contradicts verified provider identity."""


class NebiusReadUnavailable(NebiusRequestError):
    """A failed required read never proves that a caller may create a resource."""

    def __init__(
        self,
        kind: str,
        *,
        cause: BaseException | None = None,
        action: str = "get",
        service: str | None = None,
        resource_id: str | None = None,
        attempts: int = 1,
    ) -> None:
        code = nebius_request_error_code(cause)
        # Unknown codes remain structured evidence, never arbitrary display text.
        suffix = (
            f" ({code})"
            if code in _STATUS or code in {"UNKNOWN", "INTERNAL", "CANCELLED", "DATA_LOSS"}
            else ""
        )
        super().__init__(
            f"{kind} could not be read{suffix}",
            cause=cause,
            service=service or kind,
            kind=kind,
            action=action,
            resource_id=resource_id,
            attempts=attempts,
        )


class NebiusIdentityError(NebiusResponseError):
    """A Nebius read returned an object whose identity is not the one requested.

    ``kind`` is a fixed label such as ``"Network"``; it never carries a
    resource ID, so the message is safe to show. ``field`` says what differed:
    ``"id-missing"`` (no id came back), ``"id"`` (a different id), ``"name"``,
    ``"parent"`` (another parent project, or for a listed route another route
    table), ``"network"`` (a listed subnet on another network), or
    ``"route-table"`` (a subnet's route-table attachment is not settled, so
    which table it uses cannot be told yet).
    """

    def __init__(
        self,
        kind: str,
        field: str,
        *,
        response_missing: bool = False,
        resource_id: str | None = None,
        action: str = "get",
        service: str | None = None,
    ) -> None:
        super().__init__(
            f"{kind} lookup returned an inexact identity",
            service=service or kind,
            kind=kind,
            resource_id=resource_id,
            action=action,
        )
        self.field = field
        self.response_missing = response_missing


class NetworkResolutionError(NebiusError):
    """The gateway network could not be resolved to exactly one network.

    ``reason`` is a stable machine label that callers map to their own
    user-visible messages. ``source`` is the selection source the failure
    belongs to (``"explicit"``, ``"default-network"`` or ``"only-network"``)
    when there is one. ``network_id`` and ``names`` carry the extra detail
    some reasons have (an offending network, or the candidate names of an
    ambiguous project).
    """

    def __init__(
        self,
        reason: str,
        message: str | None = None,
        *,
        source: str | None = None,
        network_id: str | None = None,
        names: tuple[str, ...] = (),
    ) -> None:
        super().__init__(message or f"Gateway network could not be resolved ({reason})")
        self.reason = reason
        self.source = source
        self.network_id = network_id
        self.names = names


def is_sdk_error(error: Exception) -> bool:
    # SDK-free bootstrap modules also use the local validation errors.
    try:
        from grpc import RpcError  # type: ignore[import-untyped]
        from nebius.base.error import SDKError
    except ImportError:
        return False
    return isinstance(error, (SDKError, RpcError))


def is_transport_error(error: Exception) -> bool:
    """Avoid treating programming errors or application policy as provider failures."""
    if isinstance(error, (NebiusError, NotImplementedError, RecursionError)):
        return False
    return isinstance(error, (OSError, RuntimeError)) or is_sdk_error(error)
