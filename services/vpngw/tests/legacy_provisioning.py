"""The provisioning snapshot and readback check on generated reads, before #312.

Verbatim from ``nebius_vpngw.nebius.provisioning`` at f015eb63 (its raw-message
branch), kept so equivalence tests compare observations with the former code.
"""

from __future__ import annotations

from typing import Any

from nebius_vpngw.nebius import observations
from nebius_vpngw.nebius.mutations import clone_nebius_sdk_message, message_digest
from nebius_vpngw.nebius.prepared import PreparedRequest, message


def snapshot(kind: str, resource: Any, *, status: bool) -> dict[str, Any]:
    if (
        not resource.metadata.id
        or not resource.metadata.parent_id
        or resource.metadata.resource_version <= 0
    ):
        raise RuntimeError("Provisioning requires an exact versioned resource observation")
    # These output fields can advance without changing reviewed intent. Updates
    # still submit the exact positive revision frozen in the original request.
    metadata = clone_nebius_sdk_message(resource.metadata)
    metadata.__pb2_message__.ClearField("resource_version")
    metadata.__pb2_message__.ClearField("updated_at")
    value = {
        "kind": kind,
        "id": resource.metadata.id,
        "parent_id": resource.metadata.parent_id,
        "metadata_sha256": message_digest(metadata),
        "spec_sha256": message_digest(resource.spec),
    }
    if status:
        value["status_sha256"] = message_digest(resource.status)
    return value


def _semantic_digest(spec: Any) -> str:
    return observations.semantic_digest(spec.__pb2_message__)


def matches(resource: Any, prepared: PreparedRequest) -> bool:
    request = message(prepared)
    return bool(
        resource.metadata.id
        and resource.metadata.parent_id == request.metadata.parent_id
        and resource.metadata.name == request.metadata.name
        and dict(resource.metadata.labels) == dict(request.metadata.labels)
        and resource.metadata.resource_version > 0
        and (not request.metadata.id or resource.metadata.id == request.metadata.id)
        and _semantic_digest(resource.spec) == _semantic_digest(request.spec)
        and not getattr(resource.status, "reconciling", False)
    )
