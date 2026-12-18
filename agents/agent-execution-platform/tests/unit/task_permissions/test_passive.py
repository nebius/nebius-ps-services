"""No target clients. Supply current actor and executor observations as data."""

import json
from dataclasses import replace
from datetime import timedelta

import pytest
from tests.fixtures.task_permissions import authority
from tests.unit.task_permissions.test_proposal import NOW
from tests.unit.task_permissions.test_proposal import claim as claim
from tests.unit.task_permissions.test_proposal import sources as sources

from ai_support.contracts import canonical_json
from ai_support.task_context.inputs import sha
from ai_support.task_permissions.passive import PassiveReadHead, check_passive_read
from ai_support.task_permissions.proposal import prepare_permission_proposal
from ai_support.task_permissions.records import digest


@pytest.fixture
def read(claim):
    return build_read(claim)


def build_read(claim):
    task = json.loads(claim["launch"])
    task["budget"]["max_tool_calls"] = 10
    claim["launch"] = canonical_json(task)
    claim["capability"] = replace(claim["capability"], launch_sha256=sha(claim["launch"]))
    manifest = json.loads(prepare_permission_proposal(**claim).manifest)
    assessment = {
        "assessment_id": "assessment",
        "binding": manifest["binding"],
        "manifest_digest": manifest["manifest_digest"],
        "executor_identity_id": "executor",
        "status": "sufficient",
        "visibility_complete": True,
        "observed_at": "2025-12-31T23:55:00Z",
        "valid_until": "2026-01-01T00:20:00Z",
        "evidence_manifest_ids": ["evidence"],
        "evidence_digest": "3" * 64,
        "missing_permission_ids": [],
        "excess_permission_ids": [],
        "accepted_excess_decision_id": None,
        "permission_delta_digest": "4" * 64,
        "provisioning_mode": "reuse_existing",
    }
    actor = authority(expires_at="2026-01-01T00:18:00Z")
    approval = {
        "approval_id": "approval",
        "purpose": "task_authorization",
        "manifest_digest": manifest["manifest_digest"],
        "assessment_digest": digest(assessment),
        "decision_digest": "2" * 64,
        "approver_principal_id": "approver",
        "authentication_evidence_id": actor["authentication_evidence_id"],
        "authority_evidence_id": actor["authority_evidence_id"],
        "separation_of_duties_satisfied": True,
        "approved_action_ids": [],
        "decided_at": "2025-12-31T23:59:00Z",
        "expires_at": "2026-01-01T00:15:00Z",
    }
    lease = {
        "lease_id": "access",
        "binding": manifest["binding"],
        "agent_instance_id": manifest["agent_instance_id"],
        "manifest_id": "first",
        "manifest_digest": manifest["manifest_digest"],
        "assessment_id": "assessment",
        "executor_identity_id": "executor",
        "approval_bindings": [approval],
        "status": "active",
        "owned_grants": [],
        "provisioning_verified": True,
        "expires_at": "2026-01-01T00:10:00Z",
        "revocation_generation": 4,
        "dispatch_denied": False,
        "remote_work_quiescent": False,
        "provider_grants_removed": False,
        "cleanup_intent_id": None,
        "cleanup_receipt_id": None,
    }
    review = canonical_json(
        {
            "view": "full",
            "review_id": "review",
            "manifest": manifest,
            "assessment": assessment,
            "lease": lease,
            "version": 5,
            "state": "ready",
            "approval_challenges": [],
        }
    )
    launch = canonical_json(
        json.loads(claim["launch"])
        | {
            "access_phase": "target_enabled",
            "permission_manifest_id": "first",
            "permission_manifest_digest": manifest["manifest_digest"],
            "task_access_lease_id": "access",
        }
    )
    op = manifest["operations"][0]
    head = PassiveReadHead(
        registry=claim["metadata"],
        checked_at=NOW,
        active=True,
        cancelled=False,
        cancellation_generation=0,
        revocation_generation=4,
        launch_sha256=sha(launch),
        review_sha256=sha(review),
        coordinator_sha256=claim["capability"].coordinator_sha256,
        agent_instance_id=manifest["agent_instance_id"],
        executor_identity_id="executor",
        approval_sha256=digest(approval),
        approver_principal_id="approver",
        approver_authority=canonical_json(actor),
        requester_authority=canonical_json(authority(expires_at="2026-01-01T00:19:00Z")),
        operation_calls=0,
        task_tool_calls=0,
    )
    return dict(
        launch=launch,
        review=review,
        head=head,
        coordinator_lease=claim["lease"],
        now=NOW,
        operation=canonical_json(op),
        target=canonical_json(manifest["targets"][0]),
    )


def refused(read):
    with pytest.raises(ValueError):
        check_passive_read(**read)


def amended(read, section, **patch):
    review = json.loads(read["review"])
    if section == "approval":
        approval = review["lease"]["approval_bindings"][0]
        approval.update(patch)
        read["head"] = replace(read["head"], approval_sha256=digest(approval))
    elif section == "assessment":
        review["assessment"].update(patch)
        approval = review["lease"]["approval_bindings"][0]
        approval["assessment_digest"] = digest(review["assessment"])
        read["head"] = replace(read["head"], approval_sha256=digest(approval))
    else:
        review[section].update(patch)
    read["review"] = canonical_json(review)
    read["head"] = replace(read["head"], review_sha256=sha(read["review"]))


def test_exact_live_passive_scope_needs_no_repeated_prompt_or_new_grant(read):
    assert check_passive_read(**read) is None
    read["head"] = replace(read["head"], operation_calls=1, task_tool_calls=1)
    assert check_passive_read(**read) is None


@pytest.mark.parametrize(
    "effect", ["sensitive_read", "active_read", "active_diagnostic", "mutation"]
)
def test_even_a_fully_matched_review_cannot_convert_effects_to_passive_reads(claim, effect):
    metadata = json.loads(claim["metadata"])
    metadata["operations"][0]["effect_class"] = effect
    if effect in ("active_diagnostic", "mutation"):
        metadata["operations"][0]["action_ids"] = ["bound-action"]
        claim["proposal"] = canonical_json(json.loads(claim["proposal"]) | {"task_mode": "change"})
    claim["metadata"] = canonical_json(metadata)
    claim["capability"] = replace(claim["capability"], metadata_sha256=sha(claim["metadata"]))
    refused(build_read(claim))


@pytest.mark.parametrize(
    "authority_key,flag",
    [
        ("requester_authority", "case_task_read"),
        ("approver_authority", "task_authorization_current"),
        ("approver_authority", "separation_of_duties_satisfied"),
    ],
)
def test_actor_and_requester_are_separately_current(read, authority_key, flag):
    actor = json.loads(getattr(read["head"], authority_key))
    actor[flag] = False
    read["head"] = replace(read["head"], **{authority_key: canonical_json(actor)})
    refused(read)


@pytest.mark.parametrize(
    "field", ["source_scope_id", "audience_scope_id", "execution_profile_id", "policy_digest"]
)
def test_current_scope_drift_fences_the_previous_reader(read, field):
    registry = json.loads(read["head"].registry)
    registry[field] = "a" * 64
    read["head"] = replace(read["head"], registry=canonical_json(registry))
    refused(read)


@pytest.mark.parametrize(
    "patch",
    [
        {"cancelled": True},
        {"active": False},
        {"cancellation_generation": 1},
        {"revocation_generation": 3},
        {"agent_instance_id": "sibling"},
        {"executor_identity_id": "other"},
        {"approver_principal_id": "other"},
        {"checked_at": NOW - timedelta(microseconds=1)},
        {"operation_calls": 5, "task_tool_calls": 5},
        {"operation_calls": 1, "task_tool_calls": 0},
        {"operation_calls": True},
        {"task_tool_calls": 100000},
        {"launch_sha256": "9" * 64},
        {"approval_sha256": "7" * 64},
        {"review_sha256": "5" * 64},
        {"coordinator_sha256": "4" * 64},
    ],
)
def test_scoped_reads_are_rechecked_for_every_call(read, patch):
    read["head"] = replace(read["head"], **patch)
    refused(read)


@pytest.mark.parametrize(
    "section,patch",
    [
        ("lease", {"status": "revoked"}),
        ("lease", {"dispatch_denied": True}),
        ("lease", {"expires_at": NOW.isoformat()}),
        ("lease", {"expires_at": "2026-01-01T00:15:00.0000001Z"}),
        ("lease", {"cleanup_receipt_id": "cleanup"}),
        ("lease", {"provisioning_verified": False}),
        ("lease", {"executor_identity_id": "other"}),
        ("lease", {"lease_id": "other"}),
        ("assessment", {"valid_until": NOW.isoformat()}),
        ("assessment", {"observed_at": "2026-01-01T00:00:00.0000001Z"}),
        ("assessment", {"status": "unknown"}),
        ("assessment", {"status": "missing"}),
        ("assessment", {"status": "excessive"}),
        ("assessment", {"missing_permission_ids": ["missing"]}),
        ("assessment", {"excess_permission_ids": ["extra"]}),
        ("assessment", {"visibility_complete": False}),
        ("assessment", {"provisioning_mode": "operator_assisted"}),
        ("approval", {"separation_of_duties_satisfied": False}),
        ("approval", {"decided_at": "2026-01-01T00:00:01Z"}),
        ("approval", {"expires_at": NOW.isoformat()}),
        ("approval", {"authority_evidence_id": "other"}),
        ("approval", {"authentication_evidence_id": "other"}),
    ],
)
def test_even_current_reviews_cannot_outlive_source_rights_or_stale_approvals(read, section, patch):
    amended(read, section, **patch)
    refused(read)


@pytest.mark.parametrize("subject", ["requester_authority", "approver_authority"])
@pytest.mark.parametrize(
    "patch",
    [
        {"source_entitled": False},
        {"audience_entitled": False},
        {"upstream_allows": False},
        {"expires_at": NOW.isoformat()},
    ],
)
def test_current_deny_wins_over_lease(read, subject, patch):
    read["head"] = replace(
        read["head"],
        **{subject: canonical_json(json.loads(getattr(read["head"], subject)) | patch)},
    )
    refused(read)


@pytest.mark.parametrize(
    "key,patch",
    [
        ("operation", {"effect_class": "sensitive_read"}),
        ("operation", {"effect_class": "active_read"}),
        ("operation", {"effect_class": "active_diagnostic", "action_ids": ["action"]}),
        ("operation", {"constraints_digest": "e" * 64}),
        ("operation", {"authority_fields_digest": "f" * 64}),
        ("operation", {"command": "unregistered"}),
        ("target", {"resource_ids": ["other"]}),
        ("target", {"resolution_digest": "0" * 64}),
        ("target", {"environment": "unknown"}),
        ("coordinator_lease", {"state": "fenced"}),
        ("coordinator_lease", {"expires_at": NOW.isoformat()}),
        ("launch", {"access_phase": "control_only", "task_access_lease_id": None}),
        ("launch", {"permission_manifest_digest": "f" * 64}),
        ("launch", {"task_access_lease_id": "other"}),
    ],
)
def test_registered_adapter_must_match_exact_read_only_review(read, key, patch):
    read[key] = canonical_json(json.loads(read[key]) | patch)
    if key == "launch":
        read["head"] = replace(read["head"], launch_sha256=sha(read[key]))
    refused(read)
