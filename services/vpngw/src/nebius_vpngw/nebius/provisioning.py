"""Provider codecs for frozen provisioning plans.

A plan records each request as its type and exact base64 bytes, plus typed
references to creation slots. This module checks a template against those
references, substitutes identities from successful receipts and compares
approved intent with an exact observation. Features keep plans, receipts and
admission; provider fields stay here.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from . import observations
from .prepared import PreparedRequest, PreparedRequestError, decode, message

# Only these identity fields may be derived from successful creation receipts.
REFERENCE_FIELDS = {
    "CreateRouteRequest": {"metadata.parent_id": "table"},
    "UpdateSubnetRequest": {"spec.route_table_id": "table"},
    "CreateSubnetRequest": {"spec.route_table_id": "table"},
    "CreateAllocationRequest": {
        "spec.ipv4_public.subnet_id": "subnet",
        "spec.ipv4_private.subnet_id": "subnet",
    },
    "CreateInstanceRequest": {
        "spec.boot_disk.existing_disk.id": "disk",
        "spec.network_interfaces.0.subnet_id": "subnet",
        "spec.network_interfaces.0.ip_address.allocation_id": "allocation",
        "spec.network_interfaces.0.public_ip_address.allocation_id": "allocation",
    },
}


def _field(request: Any, path: str) -> tuple[Any, str]:
    value = request
    parts = path.split(".")
    for part in parts[:-1]:
        value = value[int(part)] if part.isdecimal() else getattr(value, part)
    return value, parts[-1]


def template(
    request_type: str,
    protobuf: str,
    *,
    guest: str | None,
    references: Iterable[tuple[str, str, str]],
) -> PreparedRequest:
    """Reopen one frozen template and prove its slots and guest binding.

    ``references`` are (field, slot, kind) triples. Raises ``ValueError`` when
    the recorded bytes, slots or bootstrap binding are not exact.
    """
    try:
        prepared = decode(request_type, protobuf)
        request = message(prepared)
        if request_type == "CreateInstanceRequest":
            if (
                request.spec.cloud_init_user_data
                or not isinstance(guest, str)
                or not guest
                or guest != request.metadata.name
            ):
                raise ValueError("Compute plan must bind a guest without retaining user-data")
        elif guest is not None:
            raise ValueError("Only Compute may derive bootstrap data")
        permitted = REFERENCE_FIELDS.get(request_type, {})
        references = tuple(references)
        if len({field for field, _, _ in references}) != len(references):
            raise ValueError("Repeated provisioning reference")
        for field, slot, kind in references:
            if (
                not isinstance(field, str)
                or permitted.get(field) != kind
                or not isinstance(slot, str)
                or not slot
            ):
                raise ValueError("Invalid typed provisioning reference")
            owner, name = _field(request, field)
            if getattr(owner, name) != "@" + slot:
                raise ValueError("Provisioning reference differs from its frozen template")
        return prepared
    except PreparedRequestError as error:
        raise ValueError("Invalid provisioning request") from error
    except (KeyError, TypeError, AttributeError, IndexError) as error:
        raise ValueError("Invalid provisioning request") from error


def resolve(
    prepared: PreparedRequest,
    identities: Mapping[str, str],
    *,
    bootstrap: str | None = None,
) -> PreparedRequest:
    """Substitute receipt identities by field and the approved bootstrap."""
    request = message(prepared)
    for field, identifier in identities.items():
        owner, name = _field(request, field)
        setattr(owner, name, identifier)
    if bootstrap is not None:
        request.spec.cloud_init_user_data = bootstrap
    return PreparedRequest(request)


def resource_version(prepared: PreparedRequest) -> int:
    """The positive revision an update request carries, else zero."""
    request = message(prepared)
    metadata = getattr(request, "metadata", None)
    return int(getattr(metadata, "resource_version", 0) or 0)


def snapshot(kind: str, resource: observations.Observed, *, status: bool) -> dict[str, Any]:
    """A digest of reviewed intent, excluding output-only metadata.

    ``fingerprint.metadata_sha256`` excludes ``resource_version`` and
    ``updated_at``: they advance without changing reviewed intent. Updates
    still submit the exact positive revision frozen in the original request.
    """
    if not isinstance(resource, observations.Observed):
        raise TypeError("Provisioning snapshots an observed resource")
    if not resource.id or not resource.parent_id or resource.resource_version <= 0:
        raise RuntimeError("Provisioning requires an exact versioned resource observation")
    value: dict[str, Any] = {
        "kind": kind,
        "id": resource.id,
        "parent_id": resource.parent_id,
        "metadata_sha256": resource.fingerprint.metadata_sha256,
        "spec_sha256": resource.fingerprint.spec_sha256,
    }
    if status:
        value["status_sha256"] = resource.fingerprint.status_sha256
    return value


def _semantic_digest(spec: Any) -> str:
    return observations.semantic_digest(spec.__pb2_message__)


def matches(resource: observations.Observed, prepared: PreparedRequest) -> bool:
    """Verify submitted metadata/spec intent; operation settlement remains separate."""
    if not isinstance(resource, observations.Observed):
        raise TypeError("Provisioning compares an observed resource")
    request = message(prepared)
    return bool(
        resource.id
        and resource.parent_id == request.metadata.parent_id
        and resource.name == request.metadata.name
        and dict(resource.labels) == dict(request.metadata.labels)
        and resource.resource_version > 0
        and (not request.metadata.id or resource.id == request.metadata.id)
        and resource.fingerprint.semantic_spec_sha256 == _semantic_digest(request.spec)
        and not resource.reconciling
    )
