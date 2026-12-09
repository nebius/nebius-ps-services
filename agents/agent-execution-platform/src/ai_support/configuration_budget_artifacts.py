"""Private tenant and global budget content, without current allocation authority."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from jsonschema import Draft202012Validator, ValidationError

from ai_support.configuration import _tenant_budget_policy
from ai_support.contracts import canonical_json, strict_json

_LIMIT = 1024 * 1024


@dataclass(frozen=True, slots=True, repr=False)
class _TenantBudgetPolicyContent:
    """Authenticated content observations, never an import or admission grant."""

    policy_bytes: bytes
    policy_sha256: str
    qualified_for_runtime: bool = field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False)
class _GlobalBudgetPolicyContent:
    """Private signed ceiling claims, without current allocation authority."""

    policy_bytes: bytes
    policy_sha256: str
    qualified_for_runtime: bool = field(default=False, init=False)


def _reject_public_digest(manifest: dict, digest: str) -> None:
    artifacts = manifest["artifacts"]
    if type(artifacts) is not list or not 1 <= len(artifacts) <= 200:
        raise ValueError
    for artifact in artifacts:
        if type(artifact) is not dict or artifact["digest"] == digest:
            # Exact exposure only, not transformed or embedded private content.
            raise ValueError


def _check_tenant_budget_policy(
    *,
    profile_bytes: bytes,
    raw_manifest: bytes,
    raw_tenant_budget_policy: bytes,
    schema_snapshot: tuple[dict, dict, bytes],
    expected_deployment_id: str,
) -> _TenantBudgetPolicyContent:
    """Use only the facade's authenticated inputs and single captured schema.

    Tenant/window values remain signed content claims. No current allocation,
    global conservation, reservation continuity or runtime authority is checked.
    """
    for raw in (profile_bytes, raw_manifest, raw_tenant_budget_policy):
        if type(raw) is not bytes or not 0 < len(raw) <= _LIMIT:
            raise ValueError("configuration_tenant_budget_bytes")
    try:
        for value in (expected_deployment_id,):
            if type(value) is not str or not 1 <= len(value) <= 512 or "\x00" in value:
                raise ValueError
            value.encode("utf-8", errors="strict")
        profile = strict_json(profile_bytes)
        manifest = strict_json(raw_manifest)
        policy = strict_json(raw_tenant_budget_policy)
        if type(profile) is not dict or type(manifest) is not dict or type(policy) is not dict:
            raise ValueError
        if canonical_json(policy) != raw_tenant_budget_policy:
            raise ValueError
        Draft202012Validator({**schema_snapshot[0], "$ref": "#/$defs/TenantBudgetPolicy"}).validate(
            policy
        )
        _tenant_budget_policy(policy)
    except (KeyError, TypeError, ValueError, RecursionError, UnicodeError, ValidationError):
        raise ValueError("configuration_tenant_budget_content") from None

    if policy["deployment_id"] != expected_deployment_id:
        raise ValueError("configuration_tenant_budget_deployment")
    digest = hashlib.sha256(raw_tenant_budget_policy).hexdigest()
    try:
        if profile["spec"]["project_execution"]["tenant_budget_policy_digest"] != digest:
            raise ValueError
    except (KeyError, TypeError, ValueError):
        raise ValueError("configuration_tenant_budget_digest") from None

    try:
        _reject_public_digest(manifest, digest)
    except (KeyError, TypeError, ValueError):
        raise ValueError("configuration_tenant_budget_public_artifact") from None

    return _TenantBudgetPolicyContent(raw_tenant_budget_policy, digest)


def _check_global_budget_policy(
    *,
    profile_bytes: bytes,
    raw_manifest: bytes,
    raw_global_budget_policy: bytes,
    tenant_budget_policy: _TenantBudgetPolicyContent,
    schema_snapshot: tuple[dict, dict, bytes],
    expected_deployment_id: str,
) -> _GlobalBudgetPolicyContent:
    """Join authenticated private claims, without current ownership or accounting."""
    for raw in (profile_bytes, raw_manifest, raw_global_budget_policy):
        if type(raw) is not bytes or not 0 < len(raw) <= _LIMIT:
            raise ValueError("configuration_global_budget_bytes")
    try:
        if type(tenant_budget_policy) is not _TenantBudgetPolicyContent:
            raise ValueError
        profile = strict_json(profile_bytes)
        manifest = strict_json(raw_manifest)
        policy = strict_json(raw_global_budget_policy)
        tenant = strict_json(tenant_budget_policy.policy_bytes)
        if canonical_json(policy) != raw_global_budget_policy:
            raise ValueError
        Draft202012Validator(
            {**schema_snapshot[0], "$ref": "#/$defs/GlobalBudgetCapacityPolicy"}
        ).validate(policy)
        for name in ("authority_id", "deployment_id", "window_id"):
            value = policy[name]
            if type(value) is not str or not 1 <= len(value) <= 512 or "\x00" in value:
                raise ValueError
            value.encode("utf-8", errors="strict")
        if type(policy["revision"]) is not int or not 1 <= policy["revision"] <= 2**53 - 1:
            raise ValueError
        if any(
            type(value) is not int or not 0 <= value <= 2**53 - 1
            for value in policy["global_limits"].values()
        ):
            raise ValueError
    except (KeyError, TypeError, ValueError, RecursionError, UnicodeError, ValidationError):
        raise ValueError("configuration_global_budget_content") from None

    if (
        policy["deployment_id"] != expected_deployment_id
        or tenant["deployment_id"] != expected_deployment_id
    ):
        raise ValueError("configuration_global_budget_deployment")
    if policy["window_id"] != tenant["window_id"]:
        raise ValueError("configuration_global_budget_window")
    digest = hashlib.sha256(raw_global_budget_policy).hexdigest()
    try:
        if profile["spec"]["project_execution"]["global_budget_policy_digest"] != digest:
            raise ValueError
    except (KeyError, TypeError, ValueError):
        raise ValueError("configuration_global_budget_digest") from None
    if any(
        row["tenant_limit"] > policy["global_limits"][row["dimension"]]
        for row in tenant["dimensions"]
    ):
        raise ValueError("configuration_global_budget_tenant_limit")
    try:
        _reject_public_digest(manifest, digest)
    except (KeyError, TypeError, ValueError):
        raise ValueError("configuration_global_budget_public_artifact") from None
    return _GlobalBudgetPolicyContent(raw_global_budget_policy, digest)
