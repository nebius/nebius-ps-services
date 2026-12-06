"""Private tenant-budget content checks, without current allocation authority."""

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

    artifact_id: str
    policy_bytes: bytes
    policy_sha256: str
    qualified_for_runtime: bool = field(default=False, init=False)


def _check_tenant_budget_policy(
    *,
    profile_bytes: bytes,
    raw_manifest: bytes,
    raw_tenant_budget_policy: bytes,
    schema_snapshot: tuple[dict, dict, bytes],
    expected_deployment_id: str,
    registry_artifact_id: str,
) -> _TenantBudgetPolicyContent:
    """Use only the facade's authenticated inputs and single captured schema.

    Tenant/window values remain signed content claims. No current allocation,
    global conservation, reservation continuity or runtime authority is checked.
    """
    for raw in (profile_bytes, raw_manifest, raw_tenant_budget_policy):
        if type(raw) is not bytes or not 0 < len(raw) <= _LIMIT:
            raise ValueError("configuration_tenant_budget_bytes")
    try:
        for value in (expected_deployment_id, registry_artifact_id):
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
        artifacts = manifest["artifacts"]
        if type(artifacts) is not list or not 1 <= len(artifacts) <= 200:
            raise ValueError
        identities = set()
        selected = []
        for artifact in artifacts:
            if type(artifact) is not dict:
                raise ValueError
            identity = artifact["artifact_id"]
            if type(identity) is not str or not 1 <= len(identity) <= 512:
                raise ValueError
            if identity in identities:
                raise ValueError
            identities.add(identity)
            if artifact["catalog_id"] == "policy:aep-policy" and artifact["digest"] == digest:
                selected.append(artifact)
        if registry_artifact_id not in identities or len(selected) != 1:
            raise ValueError
        artifact = selected[0]
        if artifact["artifact_id"] == registry_artifact_id or any(
            artifact[key] != expected
            for key, expected in (
                ("kind", "policy"),
                ("origin", "first_party"),
                ("transport", "https"),
                ("digest_kind", "blob"),
            )
        ):
            raise ValueError
    except (KeyError, TypeError, ValueError):
        raise ValueError("configuration_tenant_budget_artifact") from None

    return _TenantBudgetPolicyContent(artifact["artifact_id"], raw_tenant_budget_policy, digest)
