"""Protected original target expectations; custody is not installation authority."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from uuid import UUID

from ai_support.contracts import strict_json
from ai_support.login_credentials import KubernetesRuntime

from .inputs import identity, protected_read, timestamp
from .ownership_inputs import ObjectPin

MAX_INPUT_BYTES = 8192
_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


class InstallationTargetObservationError(ValueError):
    """Only fixed nonsecret refusal codes cross the observer boundary."""


@dataclass(frozen=True, slots=True, repr=False)
class TargetInputs:
    deployment_id: str
    environment_id: str
    api_origin: str
    ca_sha256: str
    expectation_sha256: str
    cluster_namespace: ObjectPin
    control_namespace: ObjectPin
    expires_at: datetime


def _pin(value):
    if (
        type(value) is not dict
        or set(value) != {"name", "uid"}
        or type(value["name"]) is not str
        or _LABEL.fullmatch(value["name"]) is None
        or type(value["uid"]) is not str
        or str(UUID(value["uid"])) != value["uid"]
    ):
        raise ValueError
    return ObjectPin(value["name"], value["uid"])


def read_target_inputs(runtime: KubernetesRuntime, path: Path | str) -> TargetInputs:
    try:
        if type(runtime) is not KubernetesRuntime or runtime != KubernetesRuntime(
            runtime.api_origin, runtime.namespace, runtime.ca_file, runtime.token_file
        ):
            raise ValueError
    except (ValueError, TypeError, AttributeError):
        raise InstallationTargetObservationError("invalid_runtime") from None
    try:
        raw = protected_read(path, MAX_INPUT_BYTES)
        value = strict_json(raw, max_bytes=MAX_INPUT_BYTES)
        if (
            type(value) is not dict
            or set(value)
            != {
                "schema_version",
                "api_origin",
                "ca_sha256",
                "deployment_id",
                "environment_id",
                "expires_at",
                "cluster_namespace",
                "control_namespace",
            }
            or type(value["schema_version"]) is not int
            or value["schema_version"] != 1
            or value["api_origin"] != runtime.api_origin
            or type(value["ca_sha256"]) is not str
            or re.fullmatch(r"[0-9a-f]{64}", value["ca_sha256"]) is None
        ):
            raise ValueError
        cluster, control = _pin(value["cluster_namespace"]), _pin(value["control_namespace"])
        if (
            cluster.name != "kube-system"
            or control.name == cluster.name
            or control.uid == cluster.uid
            or control.name != runtime.namespace
        ):
            raise ValueError
        return TargetInputs(
            identity(value["deployment_id"]),
            identity(value["environment_id"]),
            value["api_origin"],
            value["ca_sha256"],
            hashlib.sha256(raw).hexdigest(),
            cluster,
            control,
            timestamp(value["expires_at"]),
        )
    except (ValueError, TypeError, KeyError, AttributeError, UnicodeError, RecursionError):
        raise InstallationTargetObservationError("invalid_expectations") from None
