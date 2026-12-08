"""Deny-only reconciliation is bounded planning, never restored authority."""

import copy
import json
from dataclasses import FrozenInstanceError

import pytest
from tests.unit.test_journal_replay import chain, commit, disable, fact
from tests.unit.test_journal_replay import inputs as inputs

from ai_support.contracts import canonical_json
from ai_support.local_operators.inputs import MAX_REVISION, LocalOperatorError
from ai_support.local_operators.journal import digest, full_scope
from ai_support.local_operators.reconciliation import plan_denials


def enrollment(scope, identifier="e1", operator="o1", **changes):
    return {
        "enrollment_id": identifier,
        "operator_id": operator,
        "recovery_generation": scope.recovery_generation,
        "profile_sha256": scope.profile_sha256,
        "state": "confirmed",
        "disclosure_claimed": False,
        "last_counter": -1,
        "consumed_slots": [],
        "bootstrap_id": None,
        "bootstrap_uid": None,
        **changes,
    }


def snapshot(scope):
    return {
        "format": "aep.local-journal-destination-snapshot.v1",
        "scope": full_scope(scope),
        "completed_enrollment": True,
        "operators": [dict(operator_id="o1", revision=2, enabled=True, active_enrollment="e1")],
        "enrollments": [enrollment(scope)],
    }


def arguments(inputs, events=()):
    case = chain(inputs, events)
    case.update(
        destination=canonical_json(snapshot(case["scope"])),
        max_subjects=16384,
        max_destination_bytes=16 * 1024 * 1024,
        max_output_bytes=64 * 1024 * 1024,
    )
    return case


def run(inputs, events, destination=None):
    case = arguments(inputs, events)
    if destination is not None:
        case["destination"] = canonical_json(destination)
    return plan_denials(**case).values()


def test_empty_plan_is_exact_non_authoritative_and_immutable(inputs):
    case = arguments(inputs)
    before = copy.deepcopy(case)
    plan = plan_denials(**case)
    result = plan.values()
    assert case == before
    assert result["destination_sha256"] == digest(case["destination"])
    assert result["scope"] == full_scope(case["scope"])
    assert result["source_denials"]["frozen_head"]["sha256"] == digest(case["head"])
    assert result["changes"] == {
        "operators": [],
        "enrollments": [],
        "completed_enrollment": {"before": True, "after": True},
    }
    assert result["missing_operators"] == result["missing_enrollments"] == []
    assert result["requires_representation"] == []
    for field in (
        "applied",
        "destination_authenticated",
        "source_history_complete",
        "recovery_authorized",
    ):
        assert result[field] is False
    result["source_denials"]["operators"].append({"fake": True})
    assert plan.values()["source_denials"]["operators"] == []
    with pytest.raises(FrozenInstanceError):
        plan.raw = b"changed"
    assert plan_denials(**case).raw == plan.raw


@pytest.mark.parametrize("counter", [-1, 0, 10, 12, MAX_REVISION])
@pytest.mark.parametrize("slots", [[], [9, 2], [2, 9, 0, 1, 3, 4, 5, 6, 7, 8]])
def test_factor_restrictions_preserve_stronger_state_and_slot_order(inputs, counter, slots):
    destination = snapshot(inputs[1])
    destination["enrollments"][0].update(last_counter=counter, consumed_slots=slots)
    original = copy.deepcopy(destination)
    events = [
        commit(),
        fact("recovery_slot_consumed", slot=2),
        fact("recovery_slot_consumed", slot=5),
    ]
    result = run(inputs, events, destination)
    changes = result["changes"]["enrollments"]
    after = changes[0]["after"] if changes else destination["enrollments"][0]
    assert after["last_counter"] == max(counter, 10)
    assert after["consumed_slots"] == slots + [value for value in [2, 5] if value not in slots]
    assert result["changes"]["operators"] == []
    assert destination == original
    destination["enrollments"][0] = after
    assert run(inputs, events, destination)["changes"]["enrollments"] == []


@pytest.mark.parametrize("state", ["prepared", "unknown", "custodied", "confirmed", "abandoned"])
def test_disclosure_never_manufactures_a_lifecycle_state(inputs, state):
    destination = snapshot(inputs[1])
    destination["operators"][0]["enabled"] = False
    destination["enrollments"][0]["state"] = state
    result = run(inputs, [fact("disclosure_claimed")], destination)
    changes = result["changes"]["enrollments"]
    if state in {"prepared", "unknown"}:
        assert changes == []
        assert result["requires_representation"] == [
            dict(kind="disclosure_state", enrollment_id="e1", operator_id="o1")
        ]
    else:
        assert changes[0]["after"] == {**destination["enrollments"][0], "disclosure_claimed": True}
        assert result["requires_representation"] == []
    assert result["source_denials"]["enrollments"][0]["disclosed"] is True


@pytest.mark.parametrize(
    "revision,enabled", [(1, True), (2, True), (3, True), (4, True), (5, True), (5, False)]
)
def test_revision_floors_disable_stale_accounts_without_enabling_later_accounts(
    inputs, revision, enabled
):
    destination = snapshot(inputs[1])
    destination["operators"][0].update(revision=revision, enabled=enabled)
    result = run(inputs, [commit(), disable()], destination)
    changes = result["changes"]["operators"]
    after = changes[0]["after"] if changes else destination["operators"][0]
    assert after["revision"] == max(revision, 3)
    assert after["enabled"] is (enabled and revision > 3)
    assert after["active_enrollment"] == "e1"


def test_later_destination_revision_can_have_another_active_enrollment(inputs):
    destination = snapshot(inputs[1])
    destination["operators"][0].update(revision=7, active_enrollment="later")
    destination["enrollments"].append(enrollment(inputs[1], "later"))
    result = run(inputs, [commit(), disable()], destination)
    assert result["changes"]["operators"] == []
    assert result["source_denials"]["operators"][0]["disable_revision_floor"] == 3


@pytest.mark.parametrize("more", [[], [commit("e2", 4, "e1")]])
def test_equal_revision_contradiction_checks_historical_commitments(inputs, more):
    destination = snapshot(inputs[1])
    destination["operators"][0]["active_enrollment"] = "other"
    destination["enrollments"].append(enrollment(inputs[1], "other"))
    with pytest.raises(LocalOperatorError, match="reconciliation rejected"):
        run(inputs, [commit(), *more], destination)


@pytest.mark.parametrize("kind", ["abandonment", "predecessor"])
def test_permanent_tombstone_disables_even_later_active_revision_without_changing_state(
    inputs, kind
):
    destination = snapshot(inputs[1])
    destination["operators"][0]["revision"] = 8
    events = [fact("enrollment_abandoned")] if kind == "abandonment" else [commit("e2", 4, "e1")]
    result = run(inputs, events, destination)
    after = result["changes"]["operators"][0]["after"]
    assert after == {**destination["operators"][0], "enabled": False}
    assert result["changes"]["enrollments"] == []
    tombstone = result["requires_representation"][0]
    assert tombstone["enrollment_id"] == "e1"
    assert tombstone["abandoned"] is (kind == "abandonment")
    assert tombstone["revoked_predecessor"] is (kind == "predecessor")


def test_missing_subjects_and_bootstrap_consumption_never_create_identity(inputs):
    destination = snapshot(inputs[1])
    destination.update(operators=[], enrollments=[], completed_enrollment=False)
    events = [fact("bootstrap_consumed", bootstrap_id="boot", secret_uid="uid"), commit()]
    result = run(inputs, events, destination)
    assert result["missing_operators"] == ["o1"] and result["missing_enrollments"] == ["e1"]
    assert result["changes"]["operators"] == result["changes"]["enrollments"] == []
    assert result["changes"]["completed_enrollment"] == {"before": False, "after": True}
    assert result["requires_representation"] == [
        dict(kind="bootstrap_association", **result["source_denials"]["bootstrap_associations"][0])
    ]


def test_pending_facts_do_not_invent_completed_enrollment(inputs):
    destination = snapshot(inputs[1])
    destination.update(operators=[], enrollments=[], completed_enrollment=False)
    result = run(inputs, [fact("disclosure_claimed")], destination)
    assert result["changes"]["completed_enrollment"] == {"before": False, "after": False}


@pytest.mark.parametrize("field,value", [("bootstrap_id", "other"), ("bootstrap_uid", "other")])
def test_bootstrap_association_cannot_be_rebound(inputs, field, value):
    destination = snapshot(inputs[1])
    destination["enrollments"][0].update(bootstrap_id="boot", bootstrap_uid="uid")
    destination["enrollments"][0][field] = value
    with pytest.raises(LocalOperatorError):
        run(
            inputs, [fact("bootstrap_consumed", bootstrap_id="boot", secret_uid="uid")], destination
        )


def test_bootstrap_exact_agreement_adds_no_representation(inputs):
    destination = snapshot(inputs[1])
    destination["enrollments"][0].update(bootstrap_id="boot", bootstrap_uid="uid")
    result = run(
        inputs, [fact("bootstrap_consumed", bootstrap_id="boot", secret_uid="uid")], destination
    )
    assert result["requires_representation"] == []


def test_bootstrap_uniqueness_is_checked_across_different_enrollments(inputs):
    destination = snapshot(inputs[1])
    destination["enrollments"].append(
        enrollment(inputs[1], "other", bootstrap_id="boot", bootstrap_uid="uid")
    )
    with pytest.raises(LocalOperatorError):
        run(
            inputs, [fact("bootstrap_consumed", bootstrap_id="boot", secret_uid="uid")], destination
        )


def test_cross_source_destination_ownership_is_rejected(inputs):
    destination = snapshot(inputs[1])
    destination["operators"][0]["operator_id"] = "other"
    destination["enrollments"][0]["operator_id"] = "other"
    with pytest.raises(LocalOperatorError):
        run(inputs, [fact("totp_consumed", counter=1)], destination)


@pytest.mark.parametrize(
    "key,invalid",
    [
        ("max_entries", True),
        ("max_entries", 4097),
        ("max_bytes", 0),
        ("max_bytes", 16777217),
        ("max_subjects", -1),
        ("max_subjects", 16385),
        ("max_destination_bytes", False),
        ("max_destination_bytes", 16777217),
        ("max_output_bytes", 0),
        ("max_output_bytes", 67108865),
    ],
)
def test_bad_limits_reject_before_touching_history(inputs, key, invalid):
    case = arguments(inputs)

    class Untouched:
        def __iter__(self):
            pytest.fail("history must not be traversed")

    case.update(entries_descending=Untouched())
    case[key] = invalid
    with pytest.raises(LocalOperatorError):
        plan_denials(**case)


def test_subject_limit_counts_union_of_categories_and_overlaps_once(inputs):
    case = arguments(inputs, [commit()])
    case["max_subjects"] = 2
    plan_denials(**case)
    case["max_subjects"] = 1
    with pytest.raises(LocalOperatorError):
        plan_denials(**case)
    case = arguments(inputs, [fact("bootstrap_consumed", bootstrap_id="boot", secret_uid="uid")])
    case["max_subjects"] = 2
    with pytest.raises(LocalOperatorError):
        plan_denials(**case)
    case["max_subjects"] = 3
    plan_denials(**case)


def test_empty_destination_and_history_accept_zero_subject_budget(inputs):
    case = arguments(inputs)
    value = snapshot(inputs[1])
    value.update(operators=[], enrollments=[])
    case.update(destination=canonical_json(value), max_subjects=0)
    assert plan_denials(**case).values()["changes"]["operators"] == []


def test_exact_destination_and_actual_output_byte_limits(inputs):
    case = arguments(inputs, [commit()])
    case["max_destination_bytes"] = len(case["destination"])
    first = plan_denials(**case)
    case["max_output_bytes"] = len(first.raw) + 20
    plan_denials(**case)
    case["max_output_bytes"] = len(first.raw) - 20
    with pytest.raises(LocalOperatorError):
        plan_denials(**case)
    case["max_output_bytes"] = 67108864
    case["max_destination_bytes"] -= 1
    with pytest.raises(LocalOperatorError):
        plan_denials(**case)


@pytest.mark.parametrize(
    "path,value",
    [
        (("format",), "other"),
        (("completed_enrollment",), 1),
        (("extra",), True),
        (("operators",), {}),
        (("enrollments",), {}),
        (("scope", "recovery_generation"), "other"),
        (("operators", 0, "revision"), True),
        (("operators", 0, "revision"), 0),
        (("operators", 0, "revision"), MAX_REVISION + 1),
        (("operators", 0, "enabled"), 1),
        (("operators", 0, "active_enrollment"), None),
        (("operators", 0, "active_enrollment"), "missing"),
        (("operators", 0, "operator_id"), ""),
        (("enrollments", 0, "operator_id"), "other"),
        (("enrollments", 0, "recovery_generation"), "other"),
        (("enrollments", 0, "profile_sha256"), "0" * 64),
        (("enrollments", 0, "state"), "revoked"),
        (("enrollments", 0, "state"), "prepared"),
        (("enrollments", 0, "disclosure_claimed"), 1),
        (("enrollments", 0, "last_counter"), -2),
        (("enrollments", 0, "last_counter"), True),
        (("enrollments", 0, "last_counter"), MAX_REVISION + 1),
        (("enrollments", 0, "consumed_slots"), [True]),
        (("enrollments", 0, "consumed_slots"), [10]),
        (("enrollments", 0, "consumed_slots"), [1, 1]),
        (("enrollments", 0, "consumed_slots"), {}),
        (("enrollments", 0, "bootstrap_id"), "alone"),
        (("enrollments", 0, "secret"), "not accepted"),
    ],
)
def test_closed_snapshot_rejects_invalid_fields(inputs, path, value):
    destination = snapshot(inputs[1])
    parent = destination
    for key in path[:-1]:
        parent = parent[key]
    parent[path[-1]] = value
    case = arguments(inputs)
    # Serialize malformed integer inputs without the production canonicalizer
    # rejecting them in test setup before they reach the actual boundary.
    case["destination"] = json.dumps(destination, sort_keys=True, separators=(",", ":")).encode()
    with pytest.raises(LocalOperatorError):
        plan_denials(**case)


@pytest.mark.parametrize("field", ["operators", "enrollments"])
def test_duplicate_destination_subjects_are_rejected(inputs, field):
    destination = snapshot(inputs[1])
    destination[field].append(copy.deepcopy(destination[field][0]))
    with pytest.raises(LocalOperatorError):
        run(inputs, [], destination)


def test_cross_operator_active_enrollment_is_rejected(inputs):
    destination = snapshot(inputs[1])
    destination["operators"].append(
        dict(operator_id="o2", revision=1, enabled=False, active_enrollment="e1")
    )
    with pytest.raises(LocalOperatorError):
        run(inputs, [], destination)


@pytest.mark.parametrize("raw", [b"{}", b"null", b"[]", b"{", b'{"a":1,"a":2}'])
def test_invalid_serialized_destination_is_rejected(inputs, raw):
    case = arguments(inputs)
    case["destination"] = raw
    with pytest.raises(LocalOperatorError):
        plan_denials(**case)


def test_noncanonical_destination_is_rejected(inputs):
    case = arguments(inputs)
    case["destination"] += b"\n"
    with pytest.raises(LocalOperatorError):
        plan_denials(**case)


def test_history_is_revalidated_and_inputs_are_unchanged_on_failure(inputs):
    case = arguments(inputs, [commit()])
    case["entries_descending"][0] = (case["entries_descending"][0][0], b"tampered")
    before = copy.deepcopy(case)
    with pytest.raises(LocalOperatorError):
        plan_denials(**case)
    assert case == before


@pytest.mark.parametrize("bootstrap,uid", [("boot", "different"), ("different", "uid")])
def test_bootstrap_indexes_independently_prevent_cross_enrollment_rebinding(inputs, bootstrap, uid):
    destination = snapshot(inputs[1])
    destination["enrollments"].append(
        enrollment(inputs[1], "other", bootstrap_id=bootstrap, bootstrap_uid=uid)
    )
    with pytest.raises(LocalOperatorError):
        run(
            inputs, [fact("bootstrap_consumed", bootstrap_id="boot", secret_uid="uid")], destination
        )


def test_new_bootstrap_id_and_uid_cannot_rebind_same_enrollment(inputs):
    destination = snapshot(inputs[1])
    destination["enrollments"][0].update(bootstrap_id="other", bootstrap_uid="other-uid")
    with pytest.raises(LocalOperatorError):
        run(
            inputs, [fact("bootstrap_consumed", bootstrap_id="boot", secret_uid="uid")], destination
        )


def test_existing_subject_keeps_missing_bootstrap_association_as_a_restriction(inputs):
    destination = snapshot(inputs[1])
    result = run(
        inputs, [fact("bootstrap_consumed", bootstrap_id="boot", secret_uid="uid")], destination
    )
    assert result["missing_operators"] == result["missing_enrollments"] == []
    assert result["changes"]["enrollments"] == []
    assert result["requires_representation"][0]["kind"] == "bootstrap_association"
    assert destination["enrollments"][0]["bootstrap_id"] is None
    assert destination["enrollments"][0]["bootstrap_uid"] is None


def test_disjoint_subject_budget_includes_destination_only_bootstrap(inputs):
    case = arguments(inputs, [fact("totp_consumed", "source-e", "source-o", counter=0)])
    destination = snapshot(inputs[1])
    destination["enrollments"][0].update(bootstrap_id="boot", bootstrap_uid="uid")
    case["destination"] = canonical_json(destination)
    case["max_subjects"] = 4
    with pytest.raises(LocalOperatorError):
        plan_denials(**case)
    case["max_subjects"] = 5
    result = plan_denials(**case).values()
    assert result["changes"]["operators"] == result["changes"]["enrollments"] == []
    assert result["missing_operators"] == ["source-o"]
    assert result["missing_enrollments"] == ["source-e"]


@pytest.mark.parametrize("enabled", [True, False])
def test_later_matching_replacement_preserves_disabled_state_and_historical_floor(inputs, enabled):
    destination = snapshot(inputs[1])
    destination["operators"][0].update(revision=4, active_enrollment="e2", enabled=enabled)
    destination["enrollments"].append(enrollment(inputs[1], "e2", last_counter=10))
    result = run(inputs, [commit(), disable(), commit("e2", 4, "e1")], destination)
    assert result["changes"]["operators"] == []
    assert result["source_denials"]["operators"][0]["disable_revision_floor"] == 3
    assert result["requires_representation"][0]["enrollment_id"] == "e1"


def test_stronger_disclosure_abandonment_and_maximum_revision_are_preserved(inputs):
    destination = snapshot(inputs[1])
    destination["operators"][0].update(revision=MAX_REVISION, enabled=False)
    destination["enrollments"][0].update(
        state="abandoned", disclosure_claimed=True, last_counter=100
    )
    result = run(inputs, [commit()], destination)
    assert result["changes"]["operators"] == result["changes"]["enrollments"] == []


def test_appended_slots_use_sorted_restrictions_not_source_event_order(inputs):
    destination = snapshot(inputs[1])
    destination["enrollments"][0]["consumed_slots"] = [9]
    result = run(
        inputs,
        [fact("recovery_slot_consumed", slot=5), fact("recovery_slot_consumed", slot=2)],
        destination,
    )
    assert result["changes"]["enrollments"][0]["after"]["consumed_slots"] == [9, 2, 5]


def test_output_byte_budget_accepts_exact_fixed_point_and_rejects_one_byte_less(inputs):
    case = arguments(inputs, [commit()])
    value = plan_denials(**case).values()
    for _ in range(10):
        length = len(canonical_json(value))
        if value["limits"]["max_output_bytes"] == length:
            break
        value["limits"]["max_output_bytes"] = length
    else:
        pytest.fail("output limit did not reach a fixed point")
    case["max_output_bytes"] = length
    assert len(plan_denials(**case).raw) == length
    case["max_output_bytes"] = length - 1
    with pytest.raises(LocalOperatorError):
        plan_denials(**case)


def test_replanning_all_proposed_changes_does_not_reject_a_disabled_raised_revision(inputs):
    destination = snapshot(inputs[1])
    destination["operators"][0]["revision"] = 1
    destination["enrollments"].append(enrollment(inputs[1], "e2"))
    events = [commit("e2", 4, "e1"), fact("recovery_slot_consumed", "e2", slot=5)]
    first = run(inputs, events, destination)
    assert first["changes"]["operators"][0]["after"] == dict(
        operator_id="o1", revision=4, enabled=False, active_enrollment="e1"
    )
    for category, key in [("operators", "operator_id"), ("enrollments", "enrollment_id")]:
        rows = {row[key]: row for row in destination[category]}
        for change in first["changes"][category]:
            rows[change["after"][key]] = change["after"]
        destination[category] = list(rows.values())
    destination["completed_enrollment"] = first["changes"]["completed_enrollment"]["after"]
    again = run(inputs, events, destination)
    assert again["changes"]["operators"] == again["changes"]["enrollments"] == []
    assert again["requires_representation"] == first["requires_representation"]
    assert again["source_denials"] == first["source_denials"]


@pytest.mark.parametrize("count", [7000, 8192])
def test_valid_large_destination_uses_schema_bounded_node_budget(inputs, count):
    case = arguments(inputs)
    destination = snapshot(inputs[1])
    destination["operators"] = [
        dict(operator_id=str(i), revision=1, enabled=False, active_enrollment=None)
        for i in range(count)
    ]
    destination["enrollments"] = [
        enrollment(inputs[1], str(i), str(i), consumed_slots=list(range(10))) for i in range(count)
    ]
    case.update(destination=canonical_json(destination), max_subjects=2 * count)
    assert len(case["destination"]) < case["max_destination_bytes"]
    result = plan_denials(**case).values()
    assert result["changes"]["operators"] == result["changes"]["enrollments"] == []


def test_valid_maximum_chain_produces_decodable_large_plan(inputs):
    count = 4096
    events = [fact("totp_consumed", str(i), str(i), counter=1) for i in range(count)]
    case = arguments(inputs, events)
    destination = snapshot(inputs[1])
    destination["operators"] = [
        dict(operator_id=str(i), revision=1, enabled=False, active_enrollment=None)
        for i in range(count)
    ]
    destination["enrollments"] = [enrollment(inputs[1], str(i), str(i)) for i in range(count)]
    case["destination"] = canonical_json(destination)
    plan = plan_denials(**case)
    result = plan.values()
    assert len(result["changes"]["enrollments"]) == count
    assert all(
        change["before"]["last_counter"] == -1 and change["after"]["last_counter"] == 1
        for change in result["changes"]["enrollments"]
    )
    assert result["source_denials"]["sequence"] == count
    # Exercise the real large-document regression; a small fixture cannot prove it.
    from ai_support.contracts import strict_json

    with pytest.raises(ValueError, match="structure exceeds"):
        strict_json(plan.raw, max_bytes=len(plan.raw))
