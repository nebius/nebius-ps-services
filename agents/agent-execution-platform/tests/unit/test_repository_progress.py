"""Current authenticated projections are supplied by the controller, without running Git."""

from copy import deepcopy
from dataclasses import replace
from hashlib import sha256

import pytest
from tests.unit.test_repository_integration import combined
from tests.unit.test_repository_result_binding import digest, trial

from ai_support.contracts import canonical_json, strict_json
from ai_support.repositories.progress import (
    CheckoutObservation,
    CleanupProof,
    IntegrationObservation,
    repository_progress,
)


def trial_report():
    args = combined()
    source = trial()
    manifest = strict_json(args["manifest"])
    second = deepcopy(manifest["entries"][0])
    second["selection"]["repository_id"] = "repo-b"
    inspect = strict_json(trial(mode="inspect", changed=False)["manifest"])["entries"][0]
    inspect["selection"]["repository_id"] = "repo-c"
    last = deepcopy(second)
    last["selection"]["repository_id"] = "repo-d"
    manifest["entries"].extend([second, inspect, last])
    del manifest["manifest_digest"]
    manifest["manifest_digest"] = digest(manifest)
    first = strict_json(args["integration"])
    first.update(state="accepted", accepted_head="9" * 40)
    failed = {
        **first,
        "state": "failed",
        "accepted_head": None,
        "repository_id": "repo-b",
        "target_id": "target-b",
        "ordered_result_ids": ["third"],
        "validation_evidence_ids": [],
    }

    def observation(record):
        return IntegrationObservation(
            record=canonical_json(record),
            record_sha256=digest(record),
            manifest_digest=manifest["manifest_digest"],
            repository_id=record["repository_id"],
            target_id=record["target_id"],
            target_ref="refs/heads/stable",
            lease_epoch=3,
            accepted_head=record["accepted_head"],
        )

    checkout = strict_json(source["checkout"])
    checkout.update(repository_manifest_digest=manifest["manifest_digest"], cleanup_state="removed")
    proof = CleanupProof(
        removed_checkout_sha256=digest(checkout),
        quiescence_receipt_id="joined",
        removal_receipt_id="gone",
        retained_evidence_sha256="f" * 64,
    )
    one = CheckoutObservation(
        repository_id="repo-a",
        checkout_id="checkout-a",
        record=canonical_json(checkout),
        proof=proof,
    )
    other = {
        **checkout,
        "checkout_id": "checkout-b",
        "repository_id": "repo-b",
        "execution_workspace_id": "workspace-b",
        "attempt_id": "attempt-b",
        "cleanup_state": "cleanup_unknown",
    }
    two = CheckoutObservation(
        repository_id="repo-b", checkout_id="checkout-b", record=canonical_json(other), proof=None
    )
    return dict(
        manifest=canonical_json(manifest),
        manifest_digest=manifest["manifest_digest"],
        integrations=(observation(failed), observation(first)),
        checkouts=(one, two),
        inventory={
            "repo-a": ("checkout-a",),
            "repo-b": ("checkout-b",),
            "repo-c": (),
            "repo-d": ("checkout-d",),
        },
    )


def test_partial_integration_and_inspection_survive_cancellation_and_unknown_cleanup():
    args = trial_report()
    rows = repository_progress(**args)
    assert tuple(row.repository_id for row in rows) == ("repo-a", "repo-b", "repo-c", "repo-d")
    assert [row.integration_state for row in rows] == [
        "accepted",
        "failed",
        None,
        "reconciliation_required",
    ]
    assert [row.mode for row in rows] == [
        "propose_changes",
        "propose_changes",
        "inspect",
        "propose_changes",
    ]
    assert [row.accepted_head for row in rows] == ["9" * 40, None, None, None]
    assert [row.held_checkouts for row in rows] == [(), ("checkout-b",), (), ("checkout-d",)]
    assert all(row.base_commit == "b" * 40 for row in rows)
    assert repository_progress(**args) == rows


@pytest.mark.parametrize("state", ["active", "cleanup_pending", "cleanup_unknown"])
def test_unknown_and_live_cleanup_never_erase_committed_success(state):
    args = trial_report()
    one, two = args["checkouts"]
    record = canonical_json({**strict_json(one.record), "cleanup_state": state})
    proof = replace(one.proof, removed_checkout_sha256=sha256(record).hexdigest())
    args["checkouts"] = (replace(one, record=record, proof=proof), two)
    row = repository_progress(**args)[0]
    assert row.integration_state == "accepted" and row.held_checkouts == ("checkout-a",)


@pytest.mark.parametrize(
    "field,value",
    [
        ("removed_checkout_sha256", "9" * 64),
        ("quiescence_receipt_id", ""),
        ("removal_receipt_id", None),
        ("retained_evidence_sha256", "bad"),
        ("retained_evidence_sha256", "0" * 64),
    ],
)
def test_custody_proofs_are_required_even_after_removal(field, value):
    args = trial_report()
    one, two = args["checkouts"]
    args["checkouts"] = (replace(one, proof=replace(one.proof, **{field: value})), two)
    assert repository_progress(**args)[0].held_checkouts == ("checkout-a",)


def test_missing_checkout_record_or_observation_holds_capacity():
    args = trial_report()
    one, two = args["checkouts"]
    for observations in [(), (replace(one, record=b"{}"), two), (replace(one, proof=None), two)]:
        rows = repository_progress(**{**args, "checkouts": observations})
        assert rows[0].held_checkouts == ("checkout-a",)
        assert rows[1].held_checkouts == ("checkout-b",)


@pytest.mark.parametrize(
    "field,value",
    [
        ("record_sha256", "0" * 64),
        ("manifest_digest", "a" * 64),
        ("target_ref", "refs/heads/other"),
        ("target_id", "another"),
        ("accepted_head", "8" * 40),
        ("lease_epoch", True),
        ("lease_epoch", 4),
        ("record", b"not-json"),
    ],
)
def test_unbound_accepted_result_does_not_poison_other_repositories(field, value):
    args = trial_report()
    second, first = args["integrations"]
    args["integrations"] = (second, replace(first, **{field: value}))
    a, b, _, _ = repository_progress(**args)
    assert a.integration_state == "reconciliation_required" and a.accepted_head is None
    assert b.integration_state == "failed"


@pytest.mark.parametrize(
    "field,value",
    [
        ("run_id", "other"),
        ("repository_manifest_id", "unbound"),
        ("base_commit", "d" * 40),
        ("expected_previous_head", "1" * 40),
        ("repository_id", "repo-b"),
        ("ordered_result_ids", []),
        ("validation_evidence_ids", []),
        ("state", "pending"),
    ],
)
def test_well_formed_unjoined_integration_is_never_reported_as_accepted(field, value):
    args = trial_report()
    second, first = args["integrations"]
    body = {**strict_json(first.record), field: value}
    args["integrations"] = (
        second,
        replace(first, record=canonical_json(body), record_sha256=digest(body)),
    )
    assert repository_progress(**args)[0].accepted_head is None


@pytest.mark.parametrize(
    "kind",
    [
        "duplicate",
        "inspection",
        "unexpected",
        "unknown_inventory",
        "aliased",
        "duplicate_checkout",
        "wrong_owner",
        "wrong_manifest",
    ],
)
def test_reject_invalid_inventories_and_ambiguous_associations(kind):
    args = trial_report()
    second, first = args["integrations"]
    one, two = args["checkouts"]
    if kind == "duplicate":
        args["integrations"] += (first,)
    elif kind == "inspection":
        args["integrations"] += (replace(first, repository_id="repo-c"),)
    elif kind == "unexpected":
        args["integrations"] += (replace(first, repository_id="not-present"),)
    elif kind == "unknown_inventory":
        del args["inventory"]["repo-b"]
    elif kind == "aliased":
        args["inventory"]["repo-d"] = ("checkout-a",)
    elif kind == "duplicate_checkout":
        args["checkouts"] += (one,)
    elif kind == "wrong_owner":
        args["checkouts"] = (one, replace(two, repository_id="repo-a"))
    else:
        args["manifest_digest"] = "2" * 64
    with pytest.raises(ValueError, match="^Invalid repository inventory$"):
        repository_progress(**args)


def test_no_accepted_head_without_independent_readback():
    args = trial_report()
    second, first = args["integrations"]
    args["integrations"] = (second, replace(first, accepted_head=None))
    a, b, _, _ = repository_progress(**args)
    assert a.integration_state == "reconciliation_required" and a.accepted_head is None
    assert b.integration_state == "failed"


@pytest.mark.parametrize("name", ["integrations", "checkouts", "inventory"])
def test_malformed_owner_input_cannot_collapse_custody(name):
    args = trial_report()
    if name == "inventory":
        args[name]["repo-d"] = []
    else:
        args[name] = (None,)
    with pytest.raises(ValueError, match="^Invalid repository inventory$"):
        repository_progress(**args)


@pytest.mark.parametrize(
    "field",
    [
        "repository_manifest_digest",
        "repository_manifest_id",
        "repository_id",
        "base_commit",
        "base_tree",
        "checkout_id",
    ],
)
def test_removal_proof_for_another_checkout_does_not_clear_a_hold(field):
    args = trial_report()
    one, two = args["checkouts"]
    body = strict_json(one.record)
    body[field] = "8" * len(body[field])
    proof = replace(one.proof, removed_checkout_sha256=digest(body))
    args["checkouts"] = (replace(one, record=canonical_json(body), proof=proof), two)
    row = repository_progress(**args)[0]
    assert row.held_checkouts == ("checkout-a",)
    assert row.integration_state == "accepted"


def test_inspection_with_a_scratch_checkout_retains_unproved_cleanup():
    args = trial_report()
    args["inventory"]["repo-c"] = ("scratch",)
    args["inventory"]["repo-a"] += ("canceled",)
    a, _, c, _ = repository_progress(**args)
    assert c.integration_state is None and c.held_checkouts == ("scratch",)
    assert a.integration_state == "accepted" and a.held_checkouts == ("canceled",)


def test_inventory_must_match_manifest_identities_even_when_counts_match():
    args = trial_report()
    args["inventory"]["unexpected"] = args["inventory"].pop("repo-d")
    with pytest.raises(ValueError, match="^Invalid repository inventory$"):
        repository_progress(**args)
