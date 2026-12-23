"""Bindings for public SDK mutation requests recorded in vpngw journals."""

from __future__ import annotations

import base64
import hashlib
import weakref
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, fields
from types import MappingProxyType
from typing import Any, Protocol, TypeVar

from .errors import (
    NebiusOperationTimeout,
    SubmissionRejected,
    SubmissionUncertain,
    is_transport_error,
    rejection_code,
)
from .identities import CloudOperationId, IdempotencyKey, OperationIdentityError


def _resource_identity(request: Any) -> str | None:
    metadata = getattr(request, "metadata", None)
    return (
        getattr(request, "id", None)
        or getattr(metadata, "id", None)
        or getattr(metadata, "name", None)
    )


class MutationRequest(Protocol):
    """The generated SDK protobuf wrapper accepted by a mutation."""

    @property
    def __pb2_message__(self) -> Any: ...


class MutationBindingError(TypeError):
    """A mutation's descriptor does not match its request or service."""


def message_bytes(message: Any) -> bytes:
    protobuf = getattr(message, "__pb2_message__", None)
    if protobuf is None:
        raise TypeError("Replacement requires generated Nebius protobuf messages")
    return protobuf.SerializeToString(deterministic=True)


def message_digest(message: Any) -> str:
    return hashlib.sha256(message_bytes(message)).hexdigest()


@dataclass(frozen=True)
class Mutation:
    api: str
    resource: str
    method: str

    @property
    def request_name(self) -> str:
        return f"{self.method.capitalize()}{self.resource}Request"

    @property
    def service_name(self) -> str:
        return f".nebius.{self.api}.v1.{self.resource}Service"

    def _module(self) -> Any:
        # A guest can import the journal readers before its SDK is installed.
        # Explicit lazy imports also let PyInstaller discover the SDK services.
        if self.api == "vpc":
            from nebius.api.nebius.vpc import v1 as vpc

            return vpc
        if self.api == "compute":
            from nebius.api.nebius.compute import v1 as compute

            return compute
        if self.api == "iam":
            from nebius.api.nebius.iam import v1 as iam

            return iam
        raise ValueError(f"Unknown Nebius API: {self.api}")

    @property
    def request_class(self) -> type[MutationRequest]:
        return getattr(self._module(), self.request_name)

    def new_request(self, **fields: Any) -> Any:
        return self.request_class(**fields)

    def restore(self, encoded: str) -> Any:
        request = self.new_request()
        request.__pb2_message__.ParseFromString(base64.b64decode(encoded, validate=True))
        return request

    def service(self, sdk: Any) -> Any:
        return getattr(self._module(), f"{self.resource}ServiceClient")(sdk)

    def check_service(self, service: Any) -> None:
        from nebius.aio.client import Client

        if isinstance(service, Client) and service.__service_name__ != self.service_name:
            raise MutationBindingError(f"{self.request_name} requires {self.service_name}")

    def accept(
        self, sdk: Any, request: MutationRequest, *, live: LiveOperations, **options: Any
    ) -> AcceptedOperation:
        """Resolve acceptance on the originating service without a terminal wait."""
        return self.accept_on(self.service(sdk), request, live=live, **options)

    def accept_on(
        self, service: Any, request: MutationRequest, *, live: LiveOperations, **options: Any
    ) -> AcceptedOperation:
        try:
            submission = self._submit_on(service, request, **options)
            response = (
                submission.wait()
                if isinstance(submission, _MutationSubmission)
                else _resolve_submission(submission)
            )
            return live.accepted(self, response)
        except TimeoutError as error:
            raise NebiusOperationTimeout(
                "Cloud request acknowledgement timed out",
                cause=error,
                service=self.service_name,
                action=self.method,
                kind=self.resource,
                resource_id=_resource_identity(request),
            ) from error
        except Exception as error:
            if not is_transport_error(error):
                raise
            rejected = rejection_code(error) is not None
            failure = SubmissionRejected if rejected else SubmissionUncertain
            raise failure(
                "Cloud request was rejected"
                if rejected
                else "Cloud request acknowledgement is uncertain",
                cause=error,
                service=self.service_name,
                action=self.method,
                kind=self.resource,
                resource_id=_resource_identity(request),
            ) from error

    def _submit_on(self, service: Any, request: Any, **options: Any) -> Any:
        """Construct the transport call on the registered service."""
        from nebius.aio.idempotency import HEADER
        from nebius.aio.request import Request

        if type(request) is not self.request_class:
            raise MutationBindingError(f"Mutation requires {self.request_name}")
        self.check_service(service)

        metadata = options.get("metadata")
        if metadata is not None and not isinstance(metadata, Sequence):
            # The SDK consumes its input. Retain one-shot metadata for the key check.
            metadata = options["metadata"] = tuple(metadata)
        keys: list[str] = (
            [IdempotencyKey(value) for name, value in metadata if name.lower() == HEADER]
            if metadata is not None
            else []
        )
        if len(keys) > 1:
            raise MutationBindingError("Mutation supplied multiple wire idempotency keys")
        submission = getattr(service, self.method)(request, **options)
        if isinstance(submission, Request):
            # The supported SDKs replace an explicit key during Request construction.
            # Its public mutable metadata is still authoritative until the first wait.
            if keys:
                submission.input_metadata()[HEADER] = keys
            return _MutationSubmission(self, submission)
        return submission


def _resolve_submission(submission: Any) -> Any:
    waiter = getattr(submission, "wait", None)
    return waiter() if callable(waiter) else submission


class _Token:
    """An unforgeable key from a returned operation value to client-owned live state.

    It refers to its owner only weakly: a returned value never keeps the SDK,
    an endpoint or an operation response alive.
    """

    __slots__ = ("__weakref__", "_owner")

    def __init__(self, owner: LiveOperations) -> None:
        self._owner = weakref.ref(owner)

    def __repr__(self) -> str:
        return "<operation>"


@dataclass(eq=False)
class _LiveOperation:
    """What only the adapter may touch: the SDK operation or the endpoint to poll."""

    binding: tuple[Any, ...] = ()
    response: Any = None
    endpoint: Any = None
    sealed: bytes | None = None


def _public(value: Any) -> tuple[Any, ...]:
    """A returned value's type and immutable identity, excluding its token."""
    return (
        type(value),
        *(getattr(value, item.name) for item in fields(value) if item.name != "_token"),
    )


def _sdk_state(response: Any) -> bytes | None:
    """The exact wire state of a supported SDK operation, else ``None``."""
    from nebius.aio.operation import Operation

    if not isinstance(response, Operation):
        return None
    raw: Any = response.raw()
    message: Any = getattr(raw, "__pb2_message__", raw)
    return bytes(message.SerializeToString(deterministic=True))


_V = TypeVar("_V")


class LiveOperations:
    """One client's live operation state.

    Returned operation values carry only immutable identity and a token. Their
    SDK response, endpoint and the owner's open check stay here, weakly keyed by
    that token, and are released with the last returned value. Each use checks
    that the value still has the identity it was issued with, and that an SDK
    operation's state changed only through this adapter's own reads and waits.
    """

    def __init__(self, require_open: Callable[[], None]) -> None:
        self._require_open = require_open
        self._held: weakref.WeakKeyDictionary[_Token, _LiveOperation] = weakref.WeakKeyDictionary()

    def require_open(self) -> None:
        self._require_open()

    def issue(self, factory: Callable[[_Token], _V], live: _LiveOperation) -> _V:
        token = _Token(self)
        value = factory(token)
        live.binding = _public(value)
        live.sealed = _sdk_state(live.response)
        self._held[token] = live
        return value

    def accepted(self, mutation: Mutation, response: Any) -> AcceptedOperation:
        identifier = CloudOperationId(getattr(response, "id", None))
        return self.issue(
            lambda token: AcceptedOperation(mutation, identifier, token),
            _LiveOperation(response=response),
        )


def _owner(value: Any) -> tuple[LiveOperations, _LiveOperation]:
    """The owning client and live state of a returned operation value."""
    token = getattr(value, "_token", None)
    owner = token._owner() if isinstance(token, _Token) else None
    live = owner._held.get(token) if owner is not None and isinstance(token, _Token) else None
    if owner is None or live is None:
        raise MutationBindingError("Operation value has no live client state")
    if live.binding != _public(value):
        raise MutationBindingError("Operation value was rebound from its issued identity")
    return owner, live


def _live(value: Any) -> _LiveOperation:
    return _owner(value)[1]


def _check_unchanged(live: _LiveOperation, identifier: str | None) -> Any:
    """The adapter-owned response, refusing state changed outside the adapter."""
    if live.sealed is not None and _sdk_state(live.response) != live.sealed:
        raise OperationIdentityError(
            "Cloud operation changed outside the adapter", operation_id=identifier
        )
    return live.response


def _reseal(live: _LiveOperation) -> None:
    """Accept the state an adapter wait or poll just produced."""
    live.sealed = _sdk_state(live.response)


@dataclass(frozen=True)
class AcceptedOperation:
    """An accepted provider operation with the descriptor of its originating RPC.

    Only immutable identity is stored. The provider's live operation stays with
    the owning client and is reached solely by the operation helpers.
    """

    mutation: Mutation
    id: CloudOperationId
    _token: _Token = field(repr=False, compare=False)

    def __copy__(self) -> AcceptedOperation:
        return self

    def __deepcopy__(self, memo: Any) -> AcceptedOperation:
        return self


@dataclass(frozen=True)
class _MutationSubmission:
    mutation: Mutation
    _request: Any

    def wait(self) -> Any:
        return self._request.wait()


# The transport binding is fixed in code. Each journal owner separately admits
# the subset of requests and revisions that its approved effect may dispatch.
def _bindings() -> dict[str, Mutation]:
    bindings = {}
    for api, resource, methods in (
        ("compute", "Instance", ("create", "update", "delete", "stop", "start")),
        ("compute", "Disk", ("create", "delete")),
        ("vpc", "Subnet", ("create", "update")),
        ("vpc", "Pool", ("update",)),
        ("vpc", "RouteTable", ("create",)),
        ("vpc", "Route", ("create", "update", "delete")),
        ("vpc", "Allocation", ("create", "delete")),
        ("vpc", "SecurityGroup", ("create", "delete")),
        ("vpc", "SecurityRule", ("create", "delete")),
        ("iam", "ServiceAccount", ("create",)),
        ("iam", "Group", ("create",)),
        ("iam", "GroupMembership", ("create",)),
        ("iam", "AccessPermit", ("create",)),
        ("iam", "AuthPublicKey", ("create",)),
    ):
        for method in methods:
            action = Mutation(api, resource, method)
            bindings[action.request_name] = action
    return bindings


MUTATIONS: Mapping[str, Mutation] = MappingProxyType(_bindings())


def request_method(request_type: str) -> str:
    """The registered method ("create", "update", ...) of ``request_type``.

    Features select behaviour from this string only; the binding with its SDK
    service, request class and decoder stays here. An unknown type raises
    ``KeyError`` exactly as the registry lookup did.
    """
    return MUTATIONS[request_type].method


def request_resource(request_type: object) -> str | None:
    """The registered resource kind of ``request_type``, or None when unknown."""
    binding = MUTATIONS.get(request_type)  # type: ignore[call-overload]
    return None if binding is None else binding.resource


def mutation_for_class(request_class: type[MutationRequest]) -> Mutation:
    """Find the descriptor by exact SDK request class, preserving lazy SDK imports."""
    mutation = MUTATIONS.get(request_class.__name__)
    if mutation is None or mutation.request_class is not request_class:
        raise MutationBindingError("No registered mutation for this request class")
    return mutation


def clone_nebius_sdk_message(message: Any) -> Any:
    """Clone generated Nebius messages across supported SDK representations."""

    protobuf = getattr(message, "__pb2_message__", None)
    if protobuf is not None:
        cloned_protobuf = type(protobuf)()
        cloned_protobuf.CopyFrom(protobuf)
        return type(message)(cloned_protobuf)
    if hasattr(message, "_values"):
        return type(message)(message)
    raise TypeError("Unsupported Nebius SDK generated-message representation")
