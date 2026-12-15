"""W-01-C3/X-36 pure desired import and activation predicates.

API: admit_import(desired, review, observation) returns the unchanged desired
record on admission; admit_activation(activation, review, grant, evidence,
observation) returns a decision. Denial raises ValueError. All inputs remain
unchanged. Observations come from authenticated integrating owners under their
deployment lock; these tests do not verify signatures, Git, locks or deployment.
Source: installation-and-upgrades.md desired import and I-10 activation.
"""

from copy import deepcopy

import pytest

from ai_support import configuration_admission as owner
from ai_support.contracts import ContractRegistry


def desired():
    return {
        "repository_binding_id": "repository-fixture",
        "environment_id": "environment-fixture",
        "commit_sha": "a" * 40,
        "configuration_digest": "b" * 64,
        "generation": 1,
        "review_evidence_id": "review-fixture",
    }


def review():
    item = desired()
    return {
        k: item[k]
        for k in (
            "review_evidence_id",
            "repository_binding_id",
            "environment_id",
            "commit_sha",
            "configuration_digest",
        )
    } | {
        "candidate_digest": "c" * 64,
        "review_policy_digest": "d" * 64,
        "evidence_artifact_id": "review-artifact-fixture",
        "verified_at": "2030-01-01T00:00:00Z",
        "source": "direct_git",
        "review_status": "approved",
        "review_scope": {
            "kind": "deployment",
            "deployment_id": "deployment-fixture",
            "environment_id": "environment-fixture",
        },
    }


def import_observation():
    return {
        "authorized": True,
        "repository_binding_id": "repository-fixture",
        "environment_id": "environment-fixture",
        "deployment_id": "deployment-fixture",
        "protected_head": "a" * 40,
        "configuration_digest": "b" * 64,
        "candidate_digest": "c" * 64,
        "review_policy_digest": "d" * 64,
        "release_verified": True,
        "configuration_verified": True,
        "dependency_closure_verified": True,
        "lock_held": True,
        "current_desired": None,
        "expected_prior_generation": None,
        "ancestry_verified": False,
        "review_scope": deepcopy(review()["review_scope"]),
    }


def invoke(fn, *args):
    before = deepcopy(args)
    try:
        return fn(*args)
    finally:
        assert args == before, "pure predicate mutated authoritative input"


def test_first_direct_git_import_is_exact_absence_without_publication_receipt():
    item, proof, obs = desired(), review(), import_observation()
    registry = ContractRegistry()
    registry.validate("DesiredConfigurationRevision", item)
    registry.validate("ConfigurationReviewEvidence", proof)
    assert "publication_receipt" not in obs
    assert invoke(owner.admit_import, item, proof, obs) == item


def test_update_requires_next_generation_exact_prior_and_ancestry():
    item, proof, obs = desired(), review(), import_observation()
    prior = deepcopy(item)
    item.update(generation=2, commit_sha="e" * 40)
    proof["commit_sha"] = item["commit_sha"]
    obs.update(
        current_desired=prior,
        expected_prior_generation=1,
        ancestry_verified=True,
        protected_head=item["commit_sha"],
    )
    assert invoke(owner.admit_import, item, proof, obs) == item
    obs["ancestry_verified"] = False
    with pytest.raises(ValueError):
        invoke(owner.admit_import, item, proof, obs)


def test_application_review_retains_exact_project_scope():
    item, proof, obs = desired(), review(), import_observation()
    proof.update(
        source="application_publication",
        review_scope={
            "kind": "project",
            "tenant_id": "tenant-fixture",
            "application_project_id": "project-fixture",
        },
    )
    obs["review_scope"] = deepcopy(proof["review_scope"])
    assert invoke(owner.admit_import, item, proof, obs) == item
    proof["review_scope"]["tenant_id"] = "foreign-tenant"
    with pytest.raises(ValueError):
        invoke(owner.admit_import, item, proof, obs)


@pytest.mark.parametrize(
    "field,value",
    [
        ("authorized", False),
        ("authorized", 1),
        ("lock_held", False),
        ("release_verified", False),
        ("configuration_verified", False),
        ("dependency_closure_verified", False),
        ("repository_binding_id", "other"),
        ("environment_id", "other"),
        ("protected_head", "e" * 40),
        ("configuration_digest", "e" * 64),
        ("candidate_digest", "e" * 64),
        ("review_policy_digest", "e" * 64),
        ("expected_prior_generation", 0),
        ("expected_prior_generation", 1),
        ("current_desired", desired()),
    ],
)
def test_import_denies_incorrect_or_missing_authoritative_prerequisites(field, value):
    obs = import_observation()
    obs[field] = value
    with pytest.raises(ValueError):
        invoke(owner.admit_import, desired(), review(), obs)


@pytest.mark.parametrize("field", list(import_observation()))
def test_import_missing_observation_is_not_success(field):
    obs = import_observation()
    del obs[field]
    with pytest.raises(ValueError):
        invoke(owner.admit_import, desired(), review(), obs)


@pytest.mark.parametrize(
    "field,value",
    [
        ("generation", 2),
        ("generation", True),
        ("generation", 1.0),
        ("generation", 0),
        ("extra", True),
    ],
)
def test_first_import_generation_and_shape_are_strict(field, value):
    item = desired()
    item[field] = value
    with pytest.raises(ValueError):
        invoke(owner.admit_import, item, review(), import_observation())


@pytest.mark.parametrize(
    "field,value",
    [
        ("review_status", "rejected"),
        ("review_status", "unverified"),
        ("review_evidence_id", "other"),
        ("repository_binding_id", "other"),
        ("environment_id", "other"),
        ("commit_sha", "e" * 40),
        ("configuration_digest", "e" * 64),
        ("candidate_digest", "e" * 64),
        ("review_policy_digest", "e" * 64),
        ("evidence_artifact_id", ""),
        ("verified_at", "not-a-date"),
        ("extra", True),
    ],
)
def test_review_must_approve_exact_candidate_under_current_policy(field, value):
    proof = review()
    proof[field] = value
    with pytest.raises(ValueError):
        invoke(owner.admit_import, desired(), proof, import_observation())


def activation_fixture():
    item = desired()
    act = {
        "release_manifest_digest": "f" * 64,
        "configuration_digest": "b" * 64,
        "expected_active_digest": None,
        "deployment_lock_id": "lock-fixture",
        "recovery_generation": "recovery-fixture",
        "desired_revision": item,
        "verification_id": "verification-fixture",
    }
    grant = {
        "verification_id": "verification-fixture",
        "deployment_id": "deployment-fixture",
        "environment_id": "environment-fixture",
        "release_manifest_digest": "f" * 64,
        "configuration_digest": "b" * 64,
        "desired_generation": 1,
        "deployment_lock_id": "lock-fixture",
        "recovery_generation": "recovery-fixture",
        "fixture_manifest_id": "fixture-manifest",
        "allowed_tenant_ids": ["tenant-fixture"],
        "allowed_target_scope_ids": ["target-fixture"],
        "budget": {
            "reservation_id": "reservation-fixture",
            "root_ledger_id": "ledger-fixture",
            "max_tokens": 100,
            "max_tool_calls": 2,
            "max_cost_microunits": 0,
            "currency": "USD",
            "deadline": "2030-01-01T01:00:00Z",
            "max_children": 0,
            "max_parallel_children": 0,
            "max_model_steps": 1,
            "max_model_calls": 100,
        },
        "expires_at": "2030-01-01T01:00:00Z",
        "authority_scope": "staged_verification",
        "ordinary_intake": False,
    }
    evidence = {
        k: grant[k]
        for k in (
            "verification_id",
            "deployment_id",
            "environment_id",
            "release_manifest_digest",
            "configuration_digest",
            "desired_generation",
            "deployment_lock_id",
            "recovery_generation",
            "fixture_manifest_id",
        )
    }
    evidence.update(
        status="succeeded",
        independent_evidence_artifact_id="independent-fixture",
        cleanup_status="quiescent",
        completed_at="2030-01-01T00:05:00Z",
        tenant_ids=["tenant-fixture"],
        target_scope_ids=["target-fixture"],
    )
    obs = import_observation() | {
        "current_desired": deepcopy(item),
        "current_active_digest": None,
        "deployment_lock_id": "lock-fixture",
        "recovery_generation": "recovery-fixture",
        "now": "2030-01-01T00:10:00Z",
        "existing_activation": None,
    }
    return act, review(), grant, evidence, obs


def activate(args):
    return invoke(owner.admit_activation, *args)


def test_fresh_activation_checks_full_evidence_after_quiescent_cleanup():
    args = activation_fixture()
    registry = ContractRegistry()
    for name, value in zip(
        (
            "ConfigurationActivation",
            "ConfigurationReviewEvidence",
            "ConfigurationVerificationGrant",
            "ConfigurationVerificationEvidence",
        ),
        args[:4],
        strict=True,
    ):
        registry.validate(name, value)
    assert activate(args) == {
        "decision": "activate",
        "configuration_digest": "b" * 64,
        "desired_generation": 1,
    }


def test_upgrade_compares_exact_previous_active_digest():
    args = activation_fixture()
    args[0]["expected_active_digest"] = "a" * 64
    args[4]["current_active_digest"] = "a" * 64
    assert activate(args)["decision"] == "activate"
    args[4]["current_active_digest"] = "e" * 64
    with pytest.raises(ValueError):
        activate(args)


@pytest.mark.parametrize("active", ["a" * 64, "0" * 64, ""])
def test_null_expected_active_means_absence_never_wildcard(active):
    args = activation_fixture()
    args[4]["current_active_digest"] = active
    with pytest.raises(ValueError):
        activate(args)


def replay_fixture():
    args = activation_fixture()
    args[4].update(
        current_active_digest="b" * 64,
        existing_activation={
            "activation": deepcopy(args[0]),
            "receipt": {"activation_id": "receipt-fixture"},
        },
    )
    return args


def test_successful_exact_replay_precedes_fresh_candidate_expiry():
    args = replay_fixture()
    args[4]["now"] = "2030-02-01T00:00:00Z"
    assert activate(args) == {"decision": "replay", "receipt": {"activation_id": "receipt-fixture"}}


@pytest.mark.parametrize(
    "field,value", [("authorized", False), ("authorized", 1), ("current_active_digest", "e" * 64)]
)
def test_replay_requires_current_authorization_and_same_active_identity(field, value):
    args = replay_fixture()
    args[4][field] = value
    with pytest.raises(ValueError):
        activate(args)


@pytest.mark.parametrize(
    "field,value",
    [
        ("verification_id", "other"),
        ("release_manifest_digest", "e" * 64),
        ("configuration_digest", "e" * 64),
        ("deployment_lock_id", "other"),
    ],
)
def test_conflicting_bytes_cannot_reuse_successful_generation(field, value):
    args = replay_fixture()
    args[0][field] = value
    with pytest.raises(ValueError):
        activate(args)


@pytest.mark.parametrize(
    "field,value",
    [
        ("verification_id", "other"),
        ("deployment_id", "other"),
        ("environment_id", "other"),
        ("release_manifest_digest", "e" * 64),
        ("configuration_digest", "e" * 64),
        ("desired_generation", 2),
        ("desired_generation", True),
        ("fixture_manifest_id", "other"),
        ("deployment_lock_id", "other"),
        ("recovery_generation", "other"),
        ("status", "failed"),
        ("status", "blocked"),
        ("cleanup_status", "reconciliation_required"),
        ("independent_evidence_artifact_id", ""),
        ("completed_at", "2031-01-01T00:00:00Z"),
        ("tenant_ids", ["foreign-tenant"]),
        ("target_scope_ids", ["foreign-target"]),
        ("extra", True),
    ],
)
def test_verification_id_alone_never_substitutes_for_exact_success_evidence(field, value):
    args = activation_fixture()
    args[3][field] = value
    with pytest.raises(ValueError):
        activate(args)


@pytest.mark.parametrize(
    "field,value",
    [
        ("lock_held", False),
        ("deployment_lock_id", "other"),
        ("recovery_generation", "other"),
        ("now", "2030-01-01T01:00:00Z"),
        ("now", "2030-01-02T00:00:00Z"),
        ("current_desired", {**desired(), "generation": 2}),
        ("review_policy_digest", "e" * 64),
        ("candidate_digest", "e" * 64),
        ("authorized", False),
    ],
)
def test_fresh_activation_denies_lost_current_prerequisites(field, value):
    args = activation_fixture()
    args[4][field] = value
    with pytest.raises(ValueError):
        activate(args)


@pytest.mark.parametrize("field", list(activation_fixture()[4]))
def test_missing_activation_observation_fails_closed(field):
    args = activation_fixture()
    del args[4][field]
    with pytest.raises(ValueError):
        activate(args)


@pytest.mark.parametrize(
    "field,value",
    [
        ("verification_id", "other"),
        ("deployment_id", "other"),
        ("environment_id", "other"),
        ("release_manifest_digest", "e" * 64),
        ("configuration_digest", "e" * 64),
        ("desired_generation", True),
        ("fixture_manifest_id", "other"),
        ("deployment_lock_id", "other"),
        ("recovery_generation", "other"),
        ("ordinary_intake", True),
        ("ordinary_intake", 0),
        ("authority_scope", "ordinary"),
        ("expires_at", "not-a-date"),
        ("extra", True),
    ],
)
def test_grant_identity_and_verification_only_authority_are_required(field, value):
    args = activation_fixture()
    args[2][field] = value
    with pytest.raises(ValueError):
        activate(args)
