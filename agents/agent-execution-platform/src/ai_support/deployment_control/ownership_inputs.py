"""Closed protected expectations for Kubernetes observations, never a grant."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from ai_support.contracts import strict_json
from ai_support.deployment_control.inputs import identity, protected_read, timestamp

MAX_INPUT_BYTES = 8192
_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_IMAGE = re.compile(
    r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?(?::[1-9][0-9]{0,4})?"
    r"(?:/[a-z0-9]+(?:(?:[._]|__|-+)[a-z0-9]+)*)+@sha256:[0-9a-f]{64}"
)


class OwnershipObservationError(ValueError):
    """Only static refusal codes cross this boundary."""


def bounded_text(value: object, maximum: int = 128) -> str:
    if (
        type(value) is not str
        or not 0 < len(value) <= maximum
        or any(ord(char) < 33 or ord(char) > 126 for char in value)
    ):
        raise OwnershipObservationError("invalid_observation")
    return value


def _name(value: object, *, namespace: bool = False) -> str:
    result = bounded_text(value, 63 if namespace else 253)
    if re.fullmatch(_LABEL if namespace else rf"{_LABEL}(?:\.{_LABEL})*", result) is None:
        raise ValueError
    return result


@dataclass(frozen=True, slots=True)
class ObjectPin:
    name: str
    uid: str


@dataclass(frozen=True, slots=True, repr=False)
class OwnershipInputs:
    deployment_id: str
    environment_id: str
    owner_id: str
    cluster_binding: str
    operation_id: str
    deployment_lock_id: str
    release_manifest_digest: str
    registration_instance_id: str
    expires_at: datetime
    coordination_namespace: ObjectPin
    workload_namespace: ObjectPin
    lease: ObjectPin
    holder_identity: str
    job: ObjectPin
    pod: ObjectPin
    container_name: str
    service_account_name: str
    image: str


def parse_ownership_inputs(raw: bytes) -> OwnershipInputs:
    """Parse bounded bytes; the observer reads them through protected_read."""
    try:
        value = strict_json(raw, max_bytes=MAX_INPUT_BYTES)
        fields = {
            "schema_version",
            "deployment_id",
            "environment_id",
            "owner_id",
            "cluster_binding",
            "operation_id",
            "deployment_lock_id",
            "release_manifest_digest",
            "registration_instance_id",
            "expires_at",
            "coordination_namespace",
            "workload_namespace",
            "lease",
            "job",
            "pod",
        }
        if type(value) is not dict or set(value) != fields:
            raise ValueError
        if type(value["schema_version"]) is not int or value["schema_version"] != 1:
            raise ValueError
        pins = {}
        for field in ("coordination_namespace", "workload_namespace", "lease", "job", "pod"):
            extra = (
                {"holder_identity"}
                if field == "lease"
                else {"container_name", "service_account_name", "image"}
                if field == "pod"
                else set()
            )
            row = value[field]
            if type(row) is not dict or set(row) != {"name", "uid"} | extra:
                raise ValueError
            pins[field] = ObjectPin(
                _name(row["name"], namespace=field.endswith("namespace")), identity(row["uid"])
            )
        if (
            pins["coordination_namespace"].name == pins["workload_namespace"].name
            and pins["coordination_namespace"] != pins["workload_namespace"]
        ):
            raise ValueError
        instance = identity(value["registration_instance_id"])
        if instance != pins["pod"].uid:
            raise ValueError
        digest = bounded_text(value["release_manifest_digest"], 71)
        if re.fullmatch(r"sha256:[0-9a-f]{64}", digest) is None:
            raise ValueError
        image = bounded_text(value["pod"]["image"], 512)
        if _IMAGE.fullmatch(image) is None:
            raise ValueError
        return OwnershipInputs(
            identity(value["deployment_id"]),
            identity(value["environment_id"]),
            identity(value["owner_id"]),
            identity(value["cluster_binding"]),
            identity(value["operation_id"]),
            identity(value["deployment_lock_id"]),
            digest,
            instance,
            timestamp(value["expires_at"]),
            pins["coordination_namespace"],
            pins["workload_namespace"],
            pins["lease"],
            bounded_text(value["lease"]["holder_identity"]),
            pins["job"],
            pins["pod"],
            _name(value["pod"]["container_name"], namespace=True),
            _name(value["pod"]["service_account_name"]),
            image,
        )
    except (ValueError, TypeError, KeyError, UnicodeError, RecursionError):
        raise OwnershipObservationError("invalid_expectations") from None


def read_ownership_inputs(path: Path | str) -> OwnershipInputs:
    try:
        return parse_ownership_inputs(protected_read(path, MAX_INPUT_BYTES))
    except (ValueError, TypeError):
        raise OwnershipObservationError("invalid_expectations") from None
