"""Frozen provisioning requests and references to exact creation receipts.

The binary templates contain only resource metadata/specifications. Compute
user-data is reconstructed by the SSH/bootstrap owner after approval and never
included in this plan. Names cannot resolve a creation slot.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from typing import Any

from ..nebius import provisioning
from ..nebius.mutations import request_method
from ..nebius.prepared import PreparedRequest

# Which mutations a provisioning plan can authorize and the binding each creates.
PROVISIONING_ACTIONS = {
    "CreateSubnetRequest": "subnet",
    "UpdateSubnetRequest": "subnet",
    "UpdatePoolRequest": "pool",
    "CreateRouteTableRequest": "table",
    "CreateRouteRequest": "route",
    "CreateDiskRequest": "disk",
    "CreateAllocationRequest": "allocation",
    "CreateInstanceRequest": "compute",
}


@dataclass(frozen=True)
class Reference:
    field: str
    slot: str
    kind: str


@dataclass(frozen=True)
class Request:
    key: str
    type: str
    protobuf: str
    references: tuple[Reference, ...] = ()
    guest: str | None = None

    @classmethod
    def freeze(
        cls,
        key: str,
        request: PreparedRequest,
        *,
        references: tuple[Reference, ...] = (),
        guest: str | None = None,
    ) -> Request:
        if not isinstance(request, PreparedRequest):
            raise TypeError("A provisioning template requires an adapter-prepared request")
        value = cls(key, request.request_type, request.protobuf, references, guest)
        value.template()
        return value

    @classmethod
    def parse(cls, value: dict) -> Request:
        if not isinstance(value, dict) or set(value) != {
            "key",
            "type",
            "protobuf",
            "references",
            "guest",
        }:
            raise ValueError("Invalid provisioning request fields")
        try:
            if not isinstance(value["references"], list):
                raise ValueError("Invalid provisioning references")
            result = cls(
                **dict(value, references=tuple(Reference(**r) for r in value["references"]))
            )
        except TypeError as error:
            raise ValueError("Invalid provisioning references") from error
        result.template()
        return result

    def mapping(self) -> dict:
        return json.loads(json.dumps(asdict(self)))

    def template(self) -> PreparedRequest:
        if (
            not isinstance(self.key, str)
            or not self.key
            or not isinstance(self.type, str)
            or self.type not in PROVISIONING_ACTIONS
            or not isinstance(self.protobuf, str)
        ):
            raise ValueError("Unknown provisioning request")
        return provisioning.template(
            self.type,
            self.protobuf,
            guest=self.guest,
            references=(
                (reference.field, reference.slot, reference.kind) for reference in self.references
            ),
        )

    def resolve(
        self, bindings: dict[str, dict], *, bootstrap: str | None = None
    ) -> PreparedRequest:
        request = self.template()
        identities = {}
        for reference in self.references:
            binding = bindings.get(reference.slot)
            if (
                not binding
                or binding.get("kind") != reference.kind
                or not _identifier(binding.get("resource_id"))
                or not _identifier(binding.get("cloud_operation_id"))
                or not isinstance(binding.get("request_sha256"), str)
                or re.fullmatch(r"[a-f0-9]{64}", binding["request_sha256"]) is None
            ):
                raise RuntimeError("Creation reference has no exact successful operation receipt")
            identities[reference.field] = binding["resource_id"]
        if self.guest is not None:
            if not bootstrap:
                raise RuntimeError("Compute creation requires the approved bootstrap owner")
        elif bootstrap is not None:
            raise ValueError("Bootstrap data cannot be supplied to another resource")
        return provisioning.resolve(request, identities, bootstrap=bootstrap)


def validate_requests(requests: tuple[Request, ...]) -> None:
    slots: dict[str, str] = {}
    keys = set()
    for request in requests:
        request.template()
        if request.key in keys:
            raise ValueError("Repeated provisioning request identity")
        keys.add(request.key)
        for reference in request.references:
            if slots.get(reference.slot) != reference.kind:
                raise ValueError("Provisioning references require an earlier typed creation slot")
        method = request_method(request.type)
        kind = PROVISIONING_ACTIONS[request.type]
        if method == "create":
            slots[request.key] = kind


def creation_receipt(request: Request, operation: dict, resolved: PreparedRequest) -> dict:
    """Admit only the successful operation for this exact resolved create request."""
    method = request_method(request.type)
    kind = PROVISIONING_ACTIONS[request.type]
    if (
        method != "create"
        or operation.get("label") != request.key
        or operation.get("status") != "settled"
        or operation.get("request_sha256") != resolved.sha256
        or not _identifier(operation.get("resource_id"))
        or not _identifier(operation.get("cloud_operation_id"))
    ):
        raise RuntimeError("Provisioning creation lacks its exact successful operation receipt")
    return {
        "kind": kind,
        "resource_id": operation["resource_id"],
        "cloud_operation_id": operation["cloud_operation_id"],
        "request_sha256": operation["request_sha256"],
    }


def _identifier(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip()) and value == value.strip()
