"""Bindings for public SDK mutation requests recorded in vpngw journals."""

from __future__ import annotations

import base64
import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Protocol

from .identities import CloudOperationId, IdempotencyKey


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

    def accept(self, sdk: Any, request: MutationRequest, **options: Any) -> AcceptedOperation:
        """Resolve acceptance on the originating service without a terminal wait."""
        return self.accept_on(self.service(sdk), request, **options)

    def accept_on(
        self, service: Any, request: MutationRequest, **options: Any
    ) -> AcceptedOperation:
        submission = self._submit_on(service, request, **options)
        if isinstance(submission, _MutationSubmission):
            return submission.wait()
        return AcceptedOperation.from_response(self, _resolve_submission(submission))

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


@dataclass(frozen=True)
class AcceptedOperation:
    """An accepted provider operation with the descriptor of its originating RPC."""

    mutation: Mutation
    id: CloudOperationId
    _response: Any = field(repr=False)

    @classmethod
    def from_response(cls, mutation: Mutation, response: Any) -> AcceptedOperation:
        return cls(mutation, CloudOperationId(getattr(response, "id", None)), response)

    @property
    def result(self) -> Any:
        return getattr(self._response, "result", None)


@dataclass(frozen=True)
class _MutationSubmission:
    mutation: Mutation
    _request: Any

    def wait(self) -> AcceptedOperation:
        return AcceptedOperation.from_response(self.mutation, self._request.wait())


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
