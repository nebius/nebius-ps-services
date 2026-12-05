"""Bindings for public SDK mutation requests recorded in vpngw journals."""

from __future__ import annotations

import base64
import hashlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import partial
from typing import Any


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

    def new_request(self, **fields: Any) -> Any:
        return getattr(self._module(), self.request_name)(**fields)

    def restore(self, encoded: str) -> Any:
        request = self.new_request()
        request.__pb2_message__.ParseFromString(base64.b64decode(encoded, validate=True))
        return request

    def service(self, sdk: Any) -> Any:
        return getattr(self._module(), f"{self.resource}ServiceClient")(sdk)

    def bind_service(self, service: Any) -> Callable[..., Any]:
        """Bind a journal's submission callback to its existing public client."""
        return partial(self.submit_on, service)

    def bind(self, sdk: Any) -> Callable[..., Any]:
        return self.bind_service(self.service(sdk))

    def submit(self, sdk: Any, request: Any, **options: Any) -> Any:
        return self.submit_on(self.service(sdk), request, **options)

    def submit_on(self, service: Any, request: Any, **options: Any) -> Any:
        """Send once. The owner records acceptance before any terminal wait."""
        metadata = options.get("metadata")
        if metadata is not None and not isinstance(metadata, Sequence):
            # The SDK consumes its input. Retain one-shot metadata for the key check.
            metadata = options["metadata"] = tuple(metadata)
        submission = getattr(service, self.method)(request, **options)
        if metadata is None:
            return submission

        # Streamed journal readers can import this module before the SDK is installed.
        from nebius.aio.idempotency import HEADER
        from nebius.aio.request import Request

        if isinstance(submission, Request):
            # The supported SDKs replace an explicit key during Request construction.
            # Its public mutable metadata is still authoritative until the first wait.
            keys = [value for name, value in metadata if name.lower() == HEADER]
            if keys:
                submission.input_metadata()[HEADER] = keys
        return submission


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


MUTATIONS = _bindings()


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
