"""Case and model grants must not confer each other's execution authority."""

import pytest
from tests.unit.test_case_verification_records import documents
from tests.unit.test_configuration_verification import grant

from ai_support.contracts import canonical_json
from ai_support.deployment_control import configuration_verification as owner
from ai_support.deployment_control.configuration_inputs import (
    MODEL_PROFILE,
    CanonicalRecord,
    digest,
)


def envelope():
    selector, _, fixture, plan, _ = documents()
    return {
        "grant": {
            **grant(),
            "allowed_target_scope_ids": [selector["application_project_id"]],
            "budget": plan["budget"],
            "expires_at": plan["expires_at"],
        },
        "profile": plan["profile"],
        "fixture_manifest": fixture,
        "plan_sha256": digest(canonical_json(plan)),
        "import_sha256": plan["import_sha256"],
        "operation_id": selector["operation_id"],
        "fence": 1,
        "policy_sha256": "e" * 64,
        "issued_at": "2026-12-13T12:00:00Z",
    }


def read(value):
    raw = canonical_json(value)
    return owner._grant((raw, digest(raw), "issued", 1, None, None, None, None, None, None))


def test_case_grant_requires_the_complete_case_budget():
    source = envelope()
    record, _ = read(source)
    assert record.record == source
    budget = source["grant"]["budget"]
    assert (
        owner._grant_budget(documents()[3], reservation_id="reservation", root_ledger="root")
        == budget
    )
    for k in budget:
        with pytest.raises(ValueError):
            read(
                {
                    **source,
                    "grant": {
                        **source["grant"],
                        "budget": {x: y for x, y in budget.items() if x != k},
                    },
                }
            )


@pytest.mark.parametrize(
    "field",
    [
        "profile",
        "fixture",
        "tenant",
        "project",
        "max_tool_calls",
        "max_children",
        "max_parallel_children",
    ],
)
def test_cross_profile_or_extra_capacity_is_rejected_even_when_rehashed(field):
    value = envelope()
    if field == "profile":
        value["profile"] = MODEL_PROFILE
    elif field == "fixture":
        value["fixture_manifest"]["profile"] = MODEL_PROFILE
    elif field in {"tenant", "project"}:
        value["grant"][
            "allowed_tenant_ids" if field == "tenant" else "allowed_target_scope_ids"
        ] = ["foreign"]
    else:
        value["grant"]["budget"][field] = 2
    with pytest.raises(ValueError):
        read(value)


def test_submitted_structural_success_is_not_completion():
    record = CanonicalRecord(canonical_json(envelope()))
    with pytest.raises(ValueError):
        owner._completion(
            record, {"state": "claimed"}, CanonicalRecord(canonical_json(documents()[4])), None
        )


def claim_state():
    from ai_support.deployment_control.case_verification_accounting import claim_for
    from ai_support.deployment_control.configuration_inputs import timestamp

    record, _ = read(envelope())
    state = {
        "state": "held",
        "revision": 2,
        "claim_receipt": None,
        "attempt_id": None,
        "request_sha256": digest(canonical_json(record.record["fixture_manifest"])),
        "operation_id": record.record["operation_id"],
        "settled_cost_microunits": None,
        "revoked_at": None,
    }
    claim = claim_for(record, state, timestamp("2026-12-13T12:00:01Z"))
    return record, state, claim


def claimed():
    record, state, claim = claim_state()
    return record, {
        **state,
        "state": "claimed",
        "revision": 3,
        "claim_receipt": canonical_json(claim),
        "attempt_id": claim["attempt_id"],
    }


def test_exact_claim_binds_original_deadline_and_does_not_reserve_twice():
    from ai_support.deployment_control import case_verification_accounting as case

    record, state, claim = claim_state()
    ref = owner._reference(record, state)
    owner._claimable(ref, record, state, claim["attempt_id"])
    assert claim["reservation"] == ref.record
    assert claim["execution_deadline"] == "2026-12-13T12:00:31.000000Z"
    for phase, revision in (("claimed", 3), ("unknown", 4)):
        old = {
            **state,
            "state": phase,
            "revision": revision,
            "claim_receipt": canonical_json(claim),
            "attempt_id": claim["attempt_id"],
        }
        assert case.validate_state(record, old) == claim
        with pytest.raises(ValueError, match="already_claimed"):
            owner._claimable(ref, record, old, claim["attempt_id"])


@pytest.mark.parametrize(
    "key",
    [
        "attempt_id",
        "grant_sha256",
        "plan_sha256",
        "claimed_at",
        "execution_deadline",
        "reservation",
    ],
)
def test_rehashed_claim_or_renewed_deadline_is_not_original(key):
    from ai_support.deployment_control import case_verification_accounting as case

    record, state = claimed()
    claim = case.validate_state(record, state)
    claim[key] = {"reservation_id": "other"} if key == "reservation" else "2026-12-13T12:01:00Z"
    with pytest.raises(ValueError):
        case.validate_state(record, {**state, "claim_receipt": canonical_json(claim)})


@pytest.mark.parametrize(
    ("key", "bad"),
    [
        ("revision", 2),
        ("revision", True),
        ("claim_receipt", None),
        ("settled_cost_microunits", 0),
        ("operation_id", "other"),
        ("request_sha256", "f" * 64),
        ("attempt_id", "other"),
    ],
)
def test_unknown_keeps_claim_and_cannot_assume_a_zero_charge(key, bad):
    from ai_support.deployment_control import case_verification_accounting as case

    record, state = claimed()
    with pytest.raises(ValueError):
        case.validate_state(record, {**state, "state": "unknown", "revision": 4, key: bad})


def test_credential_and_capacity_gates_are_independent():
    from ai_support.deployment_control import case_verification_accounting as case
    from ai_support.deployment_control import case_verification_observer as observer

    with pytest.raises(ValueError, match="case_source_participant_unavailable"):
        case.require_participant()
    with pytest.raises(ValueError, match="case_installed_startup_unavailable"):
        observer._installed_startup()
    with pytest.raises(ValueError, match="configuration_current_policy_unavailable"):
        owner._require_current_policy()


def test_model_chain_rejects_case_plan():
    record, _ = read(envelope())
    raw = canonical_json(documents()[3])
    with pytest.raises(ValueError, match="plan_changed"):
        owner._claim_plan(record, raw, raw)


def test_relabelled_case_fixture_and_envelope_cannot_be_a_model_grant():
    value = envelope()
    value["profile"] = value["fixture_manifest"]["profile"] = MODEL_PROFILE
    with pytest.raises(ValueError):
        read(value)


@pytest.mark.parametrize("field", ["verification_id", "deployment_id", "environment_id"])
def test_case_grant_is_bound_to_the_requested_storage_key(field):
    value = envelope()
    raw = canonical_json(value)

    class Storage:
        def execute(self, sql, args):
            return self

        def fetchone(self):
            return raw, digest(raw), "issued", 1, None, None, None, None, None, None

    key = {k: value["grant"][k] for k in ("verification_id", "deployment_id", "environment_id")}
    record, _ = owner._read_verification_grant(Storage(), **key)
    assert record.canonical_bytes == raw
    key[field] = "other"
    with pytest.raises(ValueError):
        owner._read_verification_grant(Storage(), **key)


def test_unknown_cannot_discard_the_observation_even_without_a_response():
    from ai_support.deployment_control import case_verification_accounting as case

    class Empty:
        def execute(self, sql, key):
            return self

        def fetchone(self):
            return None

    record, state = claimed()
    assert case._observation(Empty(), None, record, state) is None
    with pytest.raises(ValueError, match="case_observation_missing"):
        case._observation(Empty(), None, record, {**state, "state": "unknown", "revision": 4})
