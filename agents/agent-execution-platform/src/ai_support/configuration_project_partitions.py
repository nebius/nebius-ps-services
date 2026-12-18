"""Detached signed-policy declarations; no project, allocation or current authority."""

from __future__ import annotations

import hashlib

from ai_support.contracts import ContractRegistry, canonical_json, strict_json

_DIMENSIONS = ("tokens", "tool_calls", "model_calls", "cost_microunits")
_DOMAINS = ("application_db", "knowledge_db", "memory_db")
_MAX = 2**53 - 1


def _project_id(value: str) -> bytes:
    if type(value) is not str or not 1 <= len(value) <= 128 or "\x00" in value:
        raise ValueError("configuration_project_partition_identity")
    return value.encode("utf-8", errors="strict")


def _project_partitions(policy: dict) -> None:
    """Shared semantics after the caller's own captured schema validation.

    Historical absence is readable but supplies no entries or fallback capacity.
    This function must not capture another schema inside authenticated assembly.
    """
    if "project_partitions" not in policy:
        return
    rows = policy["project_partitions"]
    if type(rows) is not list or len(rows) > 256:
        raise ValueError("configuration_project_partitions")
    allocations = {row["dimension"]: row["domain_allocations"] for row in policy["dimensions"]}
    totals = {domain: dict.fromkeys(_DIMENSIONS, 0) for domain in _DOMAINS}
    prior = None
    for row in rows:
        if type(row) is not dict or set(row) != {"domain", "application_project_id", "limits"}:
            raise ValueError("configuration_project_partition_shape")
        domain = row["domain"]
        if type(domain) is not str or domain not in _DOMAINS:
            raise ValueError("configuration_project_partition_domain")
        identity = (domain.encode("utf-8"), _project_id(row["application_project_id"]))
        if prior is not None and identity <= prior:
            raise ValueError("configuration_project_partition_order")
        prior = identity
        limits = row["limits"]
        if type(limits) is not dict or set(limits) != set(_DIMENSIONS):
            raise ValueError("configuration_project_partition_limits")
        for dimension in _DIMENSIONS:
            value = limits[dimension]
            if type(value) is not int or not 0 <= value <= _MAX:
                raise ValueError("configuration_project_partition_limits")
            totals[domain][dimension] += value
            if totals[domain][dimension] > allocations[dimension][domain]:
                raise ValueError("configuration_project_partition_conservation")


def validate_project_partition_policy(raw_tenant_budget_policy: bytes) -> dict:
    """Validate strict, bounded canonical content, never its signer or currency."""
    if (
        type(raw_tenant_budget_policy) is not bytes
        or not 0 < len(raw_tenant_budget_policy) <= 1024**2
    ):
        raise ValueError("configuration_project_partition_bytes")
    try:
        policy = strict_json(raw_tenant_budget_policy)
        if canonical_json(policy) != raw_tenant_budget_policy:
            raise ValueError
        ContractRegistry().validate("ProjectPartitionPolicy", policy)
        # Local import keeps shared semantic validation in its existing owner.
        from ai_support.configuration import _tenant_budget_policy

        _tenant_budget_policy(policy)
    except (KeyError, TypeError, ValueError, RecursionError, UnicodeError):
        raise ValueError("configuration_project_partition_content") from None
    return policy


def select_project_partition(
    raw_tenant_budget_policy: bytes,
    *,
    expected_deployment_id: str,
    expected_tenant_id: str,
    domain: str,
    application_project_id: str,
) -> dict:
    """Select detached content for an independently established identity.

    Expected identities are comparisons, not proof of project existence or caller
    authority. Original import, current allocation and publication are separate.
    """
    policy = validate_project_partition_policy(raw_tenant_budget_policy)
    for value in (expected_deployment_id, expected_tenant_id):
        if type(value) is not str or not 1 <= len(value) <= 512 or "\x00" in value:
            raise ValueError("configuration_project_partition_identity")
        value.encode("utf-8", errors="strict")
    _project_id(application_project_id)
    if (
        policy["deployment_id"] != expected_deployment_id
        or policy["tenant_id"] != expected_tenant_id
        or type(domain) is not str
        or domain not in _DOMAINS
    ):
        raise ValueError("configuration_project_partition_identity")
    for row in policy["project_partitions"]:
        if (row["domain"], row["application_project_id"]) == (domain, application_project_id):
            return {
                **row,
                "policy_sha256": hashlib.sha256(raw_tenant_budget_policy).hexdigest(),
                "qualified_for_runtime": False,
            }
    raise ValueError("configuration_project_partition_absent")
