"""Protected continuing-worker pins; parsing does not enroll or authorize a worker."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from ai_support.contracts import strict_json
from ai_support.deployment_control.inputs import identity, protected_read, timestamp
from ai_support.deployment_control.ownership_inputs import (
    _IMAGE,
    MAX_INPUT_BYTES,
    ObjectPin,
    OwnershipObservationError,
    _name,
    bounded_text,
)
from ai_support.deployment_control.worker_purposes import WorkerPurpose, purpose_for


@dataclass(frozen=True, slots=True, repr=False)
class WorkerInputs:
    purpose: WorkerPurpose
    command_id: str
    registration_id: str
    deployment_id: str
    environment_id: str
    tenant_id: str
    application_project_id: str
    cluster_binding: str
    temporal_namespace: str
    worker_deployment_name: str
    worker_build_id: str
    release_manifest_digest: str
    configuration_digest: str
    recovery_generation: str
    expires_at: datetime
    namespace: ObjectPin
    deployment: ObjectPin
    replica_set: ObjectPin
    pod: ObjectPin
    container_name: str
    service_account_name: str
    image: str


def parse_worker_inputs(raw: bytes) -> WorkerInputs:
    """Read the published closed enrollment shape as expectations only."""
    try:
        value = strict_json(raw, max_bytes=MAX_INPUT_BYTES)
        identities = (
            "command_id",
            "registration_id",
            "deployment_id",
            "environment_id",
            "tenant_id",
            "application_project_id",
            "cluster_binding",
            "temporal_namespace",
            "worker_deployment_name",
            "worker_build_id",
            "recovery_generation",
        )
        constants = {
            "schema_version": 1,
            "expected_revision": 0,
        }
        fields = (
            set(identities)
            | set(constants)
            | {
                "service_role",
                "audience",
                "operation",
                "release_manifest_digest",
                "configuration_digest",
                "expires_at",
                "namespace",
                "deployment",
                "replica_set",
                "pod",
            }
        )
        if type(value) is not dict or set(value) != fields:
            raise ValueError
        for field, expected in constants.items():
            if type(value[field]) is not type(expected) or value[field] != expected:
                raise ValueError
        purpose = purpose_for(value["service_role"], value["audience"], value["operation"])
        ids = {field: identity(value[field]) for field in identities}
        digests = {}
        for field in ("release_manifest_digest", "configuration_digest"):
            digest = bounded_text(value[field], 64)
            if re.fullmatch(r"[0-9a-f]{64}", digest) is None:
                raise ValueError
            digests[field] = digest
        pins = {}
        for field in ("namespace", "deployment", "replica_set", "pod"):
            extra = {"container_name", "service_account_name", "image"} if field == "pod" else set()
            row = value[field]
            if type(row) is not dict or set(row) != {"name", "uid"} | extra:
                raise ValueError
            pins[field] = ObjectPin(
                _name(row["name"], namespace=field == "namespace"), identity(row["uid"])
            )
        image = bounded_text(value["pod"]["image"], 512)
        if _IMAGE.fullmatch(image) is None:
            raise ValueError
        return WorkerInputs(
            purpose=purpose,
            command_id=ids["command_id"],
            registration_id=ids["registration_id"],
            deployment_id=ids["deployment_id"],
            environment_id=ids["environment_id"],
            tenant_id=ids["tenant_id"],
            application_project_id=ids["application_project_id"],
            cluster_binding=ids["cluster_binding"],
            temporal_namespace=ids["temporal_namespace"],
            worker_deployment_name=ids["worker_deployment_name"],
            worker_build_id=ids["worker_build_id"],
            release_manifest_digest=digests["release_manifest_digest"],
            configuration_digest=digests["configuration_digest"],
            recovery_generation=ids["recovery_generation"],
            expires_at=timestamp(value["expires_at"]),
            namespace=pins["namespace"],
            deployment=pins["deployment"],
            replica_set=pins["replica_set"],
            pod=pins["pod"],
            container_name=_name(value["pod"]["container_name"], namespace=True),
            service_account_name=_name(value["pod"]["service_account_name"]),
            image=image,
        )
    except (ValueError, TypeError, KeyError, UnicodeError, RecursionError):
        raise OwnershipObservationError("invalid_worker_expectations") from None


def read_worker_inputs(path: Path | str) -> WorkerInputs:
    try:
        return parse_worker_inputs(protected_read(path, MAX_INPUT_BYTES))
    except (ValueError, TypeError):
        raise OwnershipObservationError("invalid_worker_expectations") from None
