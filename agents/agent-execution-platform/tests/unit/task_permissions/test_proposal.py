"""Proposal-only control adapter over authorized, in-memory metadata."""

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from tests.fixtures.task_permissions import records

from ai_support.contracts import canonical_json
from ai_support.task_context.inputs import sha
from ai_support.task_permissions.proposal import ProposalCapability, prepare_permission_proposal
from ai_support.task_permissions.records import digest

NOW = datetime(2026, 1, 1, tzinfo=UTC)
END = "2026-01-01T01:00:00Z"


@pytest.fixture(scope="module")
def sources():
    review, _ = records()
    fixtures = json.loads(
        (Path(__file__).parents[3] / "docs/contracts/fixtures/domain.json").read_bytes()
    )["fixtures"]
    launch = next(row["value"] for row in fixtures if row["name"] == "TaskLaunch-valid")
    return review["manifest"], launch


@pytest.fixture
def claim(sources):
    manifest, example = sources
    binding = manifest["binding"]
    launch = canonical_json(
        example
        | {
            "binding": binding,
            "root_task_id": binding["task_id"],
            "objective": manifest["objective"],
            "access_phase": "control_only",
            "task_access_lease_id": None,
            "permission_manifest_id": None,
            "permission_manifest_digest": None,
        }
    )
    identity = {
        "instance_id": "runner",
        "incarnation_id": "process",
        "lease_id": "coordinator",
        "lease_revision": 2,
    }
    lease = canonical_json(
        {"binding": binding, "coordinator": identity, "expires_at": END, "state": "active"}
    )
    metadata = canonical_json(
        {
            k: manifest[k]
            for k in (
                "agent_instance_id",
                "acceptance_criteria_ids",
                "source_scope_id",
                "audience_scope_id",
                "execution_profile_id",
                "cleanup_plan_digest",
                "recovery_plan_digest",
                "policy_digest",
                "targets",
                "operations",
            )
        }
    )
    capability = ProposalCapability(
        purpose="propose_task_permissions",
        agent_instance_id=manifest["agent_instance_id"],
        launch_sha256=sha(launch),
        metadata_sha256=sha(metadata),
        coordinator_sha256=digest(identity),
        current_manifest_digest=None,
        checked_at=NOW,
        expires_at=END,
        active=True,
        cancelled=False,
        cancellation_generation=0,
    )
    proposal = canonical_json(
        {
            "expected_revision": 0,
            "task_mode": "read_only",
            "operation_profile_ids": [manifest["operations"][0]["operation_profile_id"]],
            "target_scope_ids": [manifest["targets"][0]["target_scope_id"]],
            "reason": "sensitive free-form request",
        }
    )
    return dict(
        task_id=binding["task_id"],
        launch=launch,
        metadata=metadata,
        lease=lease,
        capability=capability,
        proposal=proposal,
        now=NOW,
        previous=None,
        manifest_id="first",
        expires_at="2026-01-01T00:30:00Z",
    )


def rewrite(claim, key, **changes):
    claim[key] = canonical_json(json.loads(claim[key]) | changes)
    if key in ("metadata", "launch"):
        claim["capability"] = replace(claim["capability"], **{key + "_sha256": sha(claim[key])})


def refused(claim):
    with pytest.raises(ValueError) as failure:
        prepare_permission_proposal(**claim)
    assert "sensitive" not in str(failure.value)


def successor(claim):
    result = prepare_permission_proposal(**claim)
    previous = json.loads(result.manifest)
    claim.update(
        previous=result.manifest,
        manifest_id="second",
        capability=replace(
            claim["capability"], current_manifest_digest=previous["manifest_digest"]
        ),
    )
    rewrite(claim, "proposal", expected_revision=1)
    return previous


def test_only_server_fields_supply_access_and_no_reason_reaches_manifest(claim):
    original = dict(claim)
    result = prepare_permission_proposal(**claim)
    assert claim == original and result == prepare_permission_proposal(**claim)
    record = json.loads(result.manifest)
    assert (
        digest({k: v for k, v in record.items() if k != "manifest_digest"})
        == record["manifest_digest"]
    )
    assert record["binding"] == json.loads(claim["launch"])["binding"]
    assert record["operations"] == json.loads(claim["metadata"])["operations"]
    assert record["targets"] == json.loads(claim["metadata"])["targets"]
    assert record["revision"] == 1 and record["previous_manifest_digest"] is None
    assert result.changed == tuple(json.loads(claim["proposal"])["operation_profile_ids"])
    assert result.unchanged == result.removed == ()
    assert result.proposal_sha256 == sha(claim["proposal"])
    assert b"sensitive" not in result.manifest and "sensitive" not in repr(result)
    assert not hasattr(result, "lease") and not hasattr(result, "approval")


@pytest.mark.parametrize(
    "key,value",
    [
        ("purpose", "read"),
        ("active", 1),
        ("active", False),
        ("cancelled", True),
        ("cancelled", 0),
        ("checked_at", NOW - timedelta(microseconds=1)),
        ("expires_at", NOW.isoformat()),
        ("cancellation_generation", True),
        ("cancellation_generation", 1),
        ("agent_instance_id", "other"),
        ("coordinator_sha256", "0" * 64),
        ("launch_sha256", "0" * 64),
        ("metadata_sha256", "0" * 64),
        ("current_manifest_digest", "0" * 64),
    ],
)
def test_requires_current_proposal_only_capability(claim, key, value):
    claim["capability"] = replace(claim["capability"], **{key: value})
    refused(claim)


@pytest.mark.parametrize(
    "key,value",
    [
        ("task_id", "other"),
        ("manifest_id", ""),
        ("expires_at", NOW.isoformat()),
        ("expires_at", "2027-01-01T00:00:00Z"),
        ("previous", b"{}"),
    ],
)
def test_no_path_substitution_or_expired_proposal(claim, key, value):
    claim[key] = value
    refused(claim)


@pytest.mark.parametrize(
    "change",
    [
        {"expected_revision": True},
        {"expected_revision": 1},
        {"client_request_id": "sensitive"},
        {"role": "sensitive"},
        {"targets": []},
        {"credential": "sensitive"},
        {"operation_profile_ids": ["absent"]},
        {"target_scope_ids": ["absent"]},
    ],
)
def test_proposal_is_limited_to_registered_selectors(claim, change):
    rewrite(claim, "proposal", **change)
    refused(claim)


@pytest.mark.parametrize(
    "key,value",
    [
        ("instance_id", "other"),
        ("incarnation_id", "other"),
        ("lease_id", "other"),
        ("lease_revision", 3),
    ],
)
def test_replaced_coordinator_cannot_use_old_capability(claim, key, value):
    rewrite(claim, "lease", coordinator=json.loads(claim["lease"])["coordinator"] | {key: value})
    refused(claim)


@pytest.mark.parametrize(
    "case", ["expired", "fenced", "binding", "target_enabled", "dangling", "late"]
)
def test_task_and_lease_must_match_exact_owner(claim, case):
    if case == "expired":
        rewrite(claim, "lease", expires_at=NOW.isoformat())
    if case == "fenced":
        rewrite(claim, "lease", state="fenced")
    if case == "binding":
        rewrite(
            claim, "lease", binding=json.loads(claim["lease"])["binding"] | {"execution_epoch": 2}
        )
    if case == "target_enabled":
        rewrite(
            claim,
            "launch",
            access_phase="target_enabled",
            permission_manifest_id="target",
            permission_manifest_digest="1" * 64,
            task_access_lease_id="lease",
        )
    if case == "dangling":
        rewrite(claim, "launch", permission_manifest_id="absent")
    if case == "late":
        rewrite(
            claim,
            "launch",
            budget=json.loads(claim["launch"])["budget"] | {"deadline": NOW.isoformat()},
        )
    refused(claim)


@pytest.mark.parametrize(
    "failure",
    [
        "duplicate_target",
        "duplicate_operation",
        "unknown_target",
        "foreign",
        "extra_target",
        "mutation",
        "diagnostic",
        "credential",
        "nested",
    ],
)
def test_even_pinned_metadata_cannot_create_scope(claim, failure):
    metadata = json.loads(claim["metadata"])
    operations, targets = metadata["operations"], metadata["targets"]
    if failure == "duplicate_target":
        targets.append(targets[0])
    if failure == "duplicate_operation":
        operations.append(operations[0])
    if failure == "unknown_target":
        operations[0]["target_scope_id"] = "other"
    if failure == "foreign":
        targets[0]["tenant_id"] = "foreign"
    if failure == "extra_target":
        targets.append(targets[0] | {"target_scope_id": "other"})
        rewrite(claim, "proposal", target_scope_ids=[r["target_scope_id"] for r in targets])
    if failure in ("mutation", "diagnostic"):
        operations[0].update(
            effect_class="mutation" if failure == "mutation" else "active_diagnostic",
            action_ids=["action"],
        )
    if failure == "credential":
        metadata["credential_selector"] = "sensitive"
    if failure == "nested":
        operations[0]["command_prefix"] = "sensitive"
    rewrite(claim, "metadata", **metadata)
    refused(claim)


@pytest.mark.parametrize(
    "drift", ["none", "reason", "target", "constraints", "policy", "authority", "calls"]
)
def test_only_exact_operations_with_the_same_target_and_authority_remain_unchanged(claim, drift):
    first = successor(claim)
    metadata = json.loads(claim["metadata"])
    operation = metadata["operations"][0]
    if drift == "reason":
        rewrite(claim, "proposal", reason="a different explanation")
    if drift == "target":
        metadata["targets"][0]["resolution_digest"] = "0" * 64
    if drift == "constraints":
        operation["constraints_digest"] = "0" * 64
    if drift == "policy":
        metadata["policy_digest"] = "0" * 64
    if drift == "authority":
        operation["authority_fields_digest"] = "0" * 64
    if drift == "calls":
        operation["max_calls"] += 1
    rewrite(claim, "metadata", **metadata)
    result = prepare_permission_proposal(**claim)
    current = json.loads(result.manifest)
    assert (
        current["previous_manifest_digest"] == first["manifest_digest"] and current["revision"] == 2
    )
    ids = (operation["operation_profile_id"],)
    assert result.changed == (() if drift in ("none", "reason") else ids)
    assert result.unchanged == (ids if drift in ("none", "reason") else ())


def test_only_the_new_operation_is_a_delta_and_removals_are_explicit(claim):
    first = successor(claim)
    operation = first["operations"][0]
    prior = operation["operation_profile_id"]
    second = operation | {"operation_profile_id": "second"}
    rewrite(claim, "metadata", operations=[second, operation])
    rewrite(claim, "proposal", operation_profile_ids=[prior, "second"])
    result = prepare_permission_proposal(**claim)
    assert result.changed == ("second",) and result.unchanged == (prior,) and not result.removed
    rewrite(claim, "proposal", operation_profile_ids=["second"])
    result = prepare_permission_proposal(**claim)
    assert result.changed == ("second",) and not result.unchanged and result.removed == (prior,)


def test_reordering_selectors_does_not_change_manifest_identity(claim):
    catalog = json.loads(claim["metadata"])
    first = catalog["operations"][0]
    second = first | {"operation_profile_id": "other"}
    rewrite(claim, "metadata", operations=[first, second])
    ids = [first["operation_profile_id"], "other"]
    rewrite(claim, "proposal", operation_profile_ids=ids)
    original = prepare_permission_proposal(**claim)
    rewrite(claim, "proposal", operation_profile_ids=ids[::-1])
    reordered = prepare_permission_proposal(**claim)
    assert original.manifest == reordered.manifest
    assert original.proposal_sha256 != reordered.proposal_sha256


def test_predecessor_can_be_bound_by_control_launch_but_not_replaced(claim):
    first = successor(claim)
    rewrite(
        claim,
        "launch",
        permission_manifest_id=first["manifest_id"],
        permission_manifest_digest=first["manifest_digest"],
    )
    assert prepare_permission_proposal(**claim).unchanged
    rewrite(claim, "launch", permission_manifest_digest="9" * 64)
    refused(claim)


@pytest.mark.parametrize("mode", ["stale", "mutated", "agent", "foreign", "missing", "wrong_pin"])
def test_revisions_need_the_current_original_predecessor(claim, mode):
    first = successor(claim)
    if mode == "stale":
        rewrite(claim, "proposal", expected_revision=0)
    if mode == "mutated":
        claim["previous"] = canonical_json(first | {"source_scope_id": "other"})
    if mode in ("agent", "foreign"):
        if mode == "agent":
            first["agent_instance_id"] = "other"
        else:
            first["binding"]["principal_id"] = "other"
        first.pop("manifest_digest")
        first["manifest_digest"] = digest(first)
        claim["previous"] = canonical_json(first)
        claim["capability"] = replace(
            claim["capability"], current_manifest_digest=first["manifest_digest"]
        )
    if mode == "missing":
        claim["previous"] = None
    if mode == "wrong_pin":
        claim["capability"] = replace(claim["capability"], current_manifest_digest="9" * 64)
    refused(claim)
