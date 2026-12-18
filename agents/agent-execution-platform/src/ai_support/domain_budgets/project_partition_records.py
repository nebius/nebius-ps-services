"""Detached project partition records; content joins do not select signed capacity."""

from ai_support.configuration_project_partitions import _project_id
from ai_support.deployment_control.application_funding_records import (
    _INPUT_ERRORS,
    _SHARED,
    _common_original,
    _decode,
    allocation_original,
)
from ai_support.deployment_control.budget_allocation_authority import _closed, _require, _sha
from ai_support.deployment_control.configuration_inputs import digest

_FIELDS = [
    "format",
    "deployment_id",
    "tenant_id",
    "domain",
    "application_project_id",
    "policy_id",
    "policy_revision",
    "policy_sha256",
    "global_policy_sha256",
    "window_id",
    "window_start",
    "window_end",
    "recovery_generation",
    "allocation_original_sha256",
    "source_import",
    "limits",
]


def partition_original(raw: bytes) -> dict:
    try:
        value = _closed(_decode(raw), _FIELDS)
        _require(value["format"] == "aep.domain-project-partition-original.v1")
        _common_original(value)
        _project_id(value["application_project_id"])
        _sha(value["allocation_original_sha256"])
        return value
    except _INPUT_ERRORS:
        raise ValueError("project_partition_record_input") from None


def partition_original_sha256(raw: bytes) -> str:
    partition_original(raw)
    return digest(raw)


def validate_partition_allocation_link(raw: bytes, *, raw_allocation_original: bytes) -> None:
    """Check shared content and per-project bounds, never aggregate conservation."""
    try:
        value = partition_original(raw)
        allocation = allocation_original(raw_allocation_original)
        _require(value["allocation_original_sha256"] == digest(raw_allocation_original))
        _require(all(value[name] == allocation[name] for name in _SHARED))
        _require(
            all(value["limits"][name] <= limit for name, limit in allocation["limits"].items())
        )
    except _INPUT_ERRORS:
        raise ValueError("project_partition_record_join") from None
