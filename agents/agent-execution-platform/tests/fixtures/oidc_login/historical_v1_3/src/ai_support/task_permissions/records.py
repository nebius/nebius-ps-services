"""Pure checks for immutable, exactly bound permission review records."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime

from ai_support.contracts import ContractRegistry, canonical_json

REGISTRY = ContractRegistry()
PURPOSE_AUTHORITY = {
    "task_authorization": "task_authorization_current",
    "access_provisioning": "iam_admin_current",
    "evidence_entitlement": "source_owner_current",
}
TIMESTAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt][0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]+)?(?:[Zz]|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)


def timestamp(value):
    """Require an actual RFC3339 instant even without optional format packages."""
    if not isinstance(value, str) or TIMESTAMP.fullmatch(value) is None:
        raise ValueError("Invalid permission timestamp")
    try:
        result = datetime.fromisoformat(value.replace("z", "+00:00").replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("Invalid permission timestamp") from None
    if result.tzinfo is None:
        raise ValueError("Permission timestamp requires an offset")
    return result


def digest(value):
    return hashlib.sha256(canonical_json(value)).hexdigest()


def same(left, right):
    # Python equality would conflate True, 1 and 1.0 in trusted bindings.
    return canonical_json(left) == canonical_json(right)


def scalar_integrity(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "schema_version" and type(item) is not int:
                raise ValueError("Schema version must be an integer")
            if key in {
                "expires_at",
                "task_deadline",
                "deadline",
                "observed_at",
                "valid_until",
                "decided_at",
            }:
                timestamp(item)
            scalar_integrity(item)
    elif isinstance(value, list):
        for item in value:
            scalar_integrity(item)
    elif isinstance(value, float):
        raise ValueError("Permission records require exact integer counters")


def action_ids(manifest):
    return sorted({identity for row in manifest["operations"] for identity in row["action_ids"]})


def validate_review(review, *, binding, agent_instance_id, target_scopes, operation_profiles):
    """Validate immutable data, including expired data, without mutating inputs."""
    REGISTRY.validate("TaskPermissionFullReview", review)
    REGISTRY.validate("Binding", binding)
    scalar_integrity(review)
    scalar_integrity(binding)
    manifest, assessment = review["manifest"], review["assessment"]
    if not same(manifest["binding"], binding) or not same(assessment["binding"], binding):
        raise ValueError("Permission binding mismatch")
    if manifest["agent_instance_id"] != agent_instance_id:
        raise ValueError("Permission agent mismatch")
    unsigned = {key: value for key, value in manifest.items() if key != "manifest_digest"}
    if manifest["manifest_digest"] != digest(unsigned):
        raise ValueError("Manifest digest mismatch")
    if assessment["manifest_digest"] != manifest["manifest_digest"]:
        raise ValueError("Assessment manifest mismatch")
    if not isinstance(target_scopes, dict) or not isinstance(operation_profiles, dict):
        raise ValueError("Resolved registries required")
    scalar_integrity(target_scopes)
    scalar_integrity(operation_profiles)
    targets = set()
    for target in manifest["targets"]:
        identity = target["target_scope_id"]
        if (
            identity in targets
            or target["tenant_id"] != binding["tenant_id"]
            or identity not in target_scopes
            or not same(target, target_scopes[identity])
        ):
            raise ValueError("Target is not the exact registered scope")
        targets.add(identity)
    operations = set()
    for operation in manifest["operations"]:
        identity = operation["operation_profile_id"]
        if (
            identity in operations
            or operation["target_scope_id"] not in targets
            or identity not in operation_profiles
            or not same(operation, operation_profiles[identity])
        ):
            raise ValueError("Operation is not the exact registered profile")
        operations.add(identity)
    if timestamp(manifest["expires_at"]) > timestamp(manifest["task_deadline"]):
        raise ValueError("Manifest outlives task")
    if timestamp(assessment["observed_at"]) > timestamp(assessment["valid_until"]):
        raise ValueError("Invalid assessment interval")
    purposes, identities = set(), set()
    for challenge in review["approval_challenges"]:
        purpose, identity = challenge["purpose"], challenge["approval_id"]
        if purpose in purposes or identity in identities:
            raise ValueError("Duplicate approval challenge")
        purposes.add(purpose)
        identities.add(identity)
        expected = digest(
            {
                "purpose": purpose,
                "manifest_digest": manifest["manifest_digest"],
                "assessment_digest": digest(assessment),
                "review_text": challenge["review_text"],
                "action_ids": action_ids(manifest),
            }
        )
        if challenge["proposal_digest"] != expected:
            raise ValueError("Approval preview digest mismatch")
    lease = review["lease"]
    if lease is not None:
        if (
            not same(lease["binding"], binding)
            or lease["agent_instance_id"] != agent_instance_id
            or lease["manifest_id"] != manifest["manifest_id"]
            or lease["manifest_digest"] != manifest["manifest_digest"]
            or lease["assessment_id"] != assessment["assessment_id"]
            or lease["executor_identity_id"] != assessment["executor_identity_id"]
            or timestamp(lease["expires_at"]) > timestamp(manifest["expires_at"])
        ):
            raise ValueError("Lease binding mismatch")
        lease_purposes = set()
        for approval in lease["approval_bindings"]:
            if (
                approval["purpose"] in lease_purposes
                or approval["manifest_digest"] != manifest["manifest_digest"]
                or approval["assessment_digest"] != digest(assessment)
                or not set(approval["approved_action_ids"]).issubset(action_ids(manifest))
            ):
                raise ValueError("Lease approval mismatch")
            lease_purposes.add(approval["purpose"])


def validate_authority(value, now):
    """A trusted observation still fails closed on unknown or malformed authority."""
    flags = {
        "case_task_read",
        "source_entitled",
        "audience_entitled",
        "upstream_allows",
        "separation_of_duties_satisfied",
        *PURPOSE_AUTHORITY.values(),
    }
    required = flags | {
        "revision",
        "expires_at",
        "purposes",
        "authentication_evidence_id",
        "authority_evidence_id",
    }
    if not isinstance(value, dict) or set(value) != required:
        raise ValueError("Incomplete authority observation")
    if type(value["revision"]) is not int or value["revision"] < 1:
        raise ValueError("Invalid authority revision")
    if any(type(value[key]) is not bool for key in flags):
        raise ValueError("Invalid authority flags")
    purposes = value["purposes"]
    if (
        not isinstance(purposes, list)
        or any(
            not isinstance(purpose, str) or purpose not in PURPOSE_AUTHORITY for purpose in purposes
        )
        or len(set(purposes)) != len(purposes)
        or timestamp(value["expires_at"]) <= now
    ):
        raise ValueError("Unknown or expired authority")
    for key in ("authentication_evidence_id", "authority_evidence_id"):
        if not isinstance(value[key], str) or not 1 <= len(value[key]) <= 512:
            raise ValueError("Authority evidence required")


def purpose_allowed(authority, purpose):
    return (
        purpose in PURPOSE_AUTHORITY
        and purpose in authority["purposes"]
        and all(
            authority[key] is True
            for key in (
                "source_entitled",
                "audience_entitled",
                "upstream_allows",
                "separation_of_duties_satisfied",
                PURPOSE_AUTHORITY[purpose],
            )
        )
    )
