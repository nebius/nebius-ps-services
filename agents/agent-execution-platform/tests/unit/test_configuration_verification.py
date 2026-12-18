"""Finite grant/reservation invariants, with no seeded production authority."""

import asyncio
import base64
import copy
import gc
import json
import pickle
import threading
import weakref
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from ai_support.contracts import canonical_json
from ai_support.deployment_control import configuration_inputs as values
from ai_support.deployment_control import configuration_verification as owner

NOW = datetime(2026, 12, 4, tzinfo=UTC)


def grant():
    return {
        "verification_id": "verification",
        "deployment_id": "deployment",
        "environment_id": "environment",
        "release_manifest_digest": "a" * 64,
        "configuration_digest": "b" * 64,
        "desired_generation": 1,
        "deployment_lock_id": "lock",
        "recovery_generation": "recovery",
        "fixture_manifest_id": "fixture",
        "allowed_tenant_ids": ["tenant"],
        "allowed_target_scope_ids": ["target"],
        "budget": {
            "reservation_id": "reservation",
            "root_ledger_id": "root",
            "max_tokens": 100,
            "max_tool_calls": 1,
            "max_cost_microunits": 10,
            "currency": "USD",
            "deadline": values.utc(NOW + timedelta(seconds=40)),
            "max_children": 0,
            "max_parallel_children": 0,
            "max_model_steps": 1,
            "max_model_calls": 100,
        },
        "expires_at": values.utc(NOW + timedelta(seconds=60)),
        "authority_scope": "staged_verification",
        "ordinary_intake": False,
    }


def record():
    return values.CanonicalRecord(
        canonical_json(
            {
                "grant": grant(),
                "profile": values.MODEL_PROFILE,
                "fence": 1,
                "policy_sha256": "c" * 64,
            }
        )
    )


def state():
    return {
        "state": "held",
        "revision": 2,
        "request_sha256": "d" * 64,
        "operation_id": "operation",
        "attempt_id": None,
        "revoked_at": None,
        "settled_cost_microunits": None,
    }


def test_claim_once_and_do_not_turn_replay_into_second_send():
    original, status = record(), state()
    reservation = owner._reference(original, status)
    owner._claimable(reservation, original, status, "attempt")
    for outcome in ("claimed", "unknown", "completed"):
        with pytest.raises(ValueError, match="already_claimed"):
            owner._claimable(
                reservation,
                original,
                {**status, "state": outcome, "revision": 3, "attempt_id": "attempt"},
                "attempt",
            )


def test_claim_rejects_substituted_request_without_mutation():
    original, status = record(), state()
    before = copy.deepcopy(status)
    wrong = owner._reference(original, {**status, "request_sha256": "e" * 64})
    with pytest.raises(ValueError, match="conflict"):
        owner._claimable(wrong, original, status, "attempt")
    assert status == before


@pytest.mark.parametrize(
    "now", [NOW + timedelta(seconds=40), NOW + timedelta(seconds=41), NOW + timedelta(seconds=60)]
)
def test_finite_window_uses_earlier_original_deadline(now):
    with pytest.raises(ValueError, match="expired"):
        values.finite_window(grant(), now)


def report_value():
    return {
        "schema_version": 1,
        "profile": values.MODEL_PROFILE,
        "verification_id": "verification",
        "reservation_id": "reservation",
        "operation_id": "operation",
        "request_id": "request",
        "fixture_manifest_id": "fixture",
        "status": "succeeded",
        "blocking_codes": [],
        "cleanup_status": "quiescent",
        "request_sha256": "d" * 64,
        "response_sha256": "e" * 64,
        "executor_transcript_sha256": "f" * 64,
        "independent_observations_sha256": "a" * 64,
        "model_profile_digest": "b" * 64,
        "wire_contract_digest": "c" * 64,
        "observed_request_count": 1,
        "observed_effect_count": 0,
        "observed_at": values.utc(NOW + timedelta(seconds=10)),
        "usage": {
            "availability": "complete",
            "total_input_tokens": 3,
            "uncached_input_tokens": 3,
            "cache_read_input_tokens": 0,
            "cache_write_input_tokens": 0,
            "cache_write_breakdown": [],
            "output_tokens": 2,
            "billing_basis": "token",
            "pricing_revision": "synthetic-zero-v1",
            "provider_receipt_ref": "synthetic-target-receipt",
            "billed_cost_microunits": 0,
        },
    }


def test_completion_report_precedes_q_and_cannot_self_hash():
    report = values.CanonicalRecord(canonical_json(report_value()))
    completed = owner._completion(
        record(),
        {**state(), "state": "claimed", "revision": 3},
        report,
        NOW + timedelta(seconds=20),
    )
    assert completed.record["evidence_sha256"] == report.digest
    assert completed.record["terminal_revision"] == 4
    assert "qualification_id" not in completed.record and "publication_id" not in completed.record
    assert completed.record["receipt_sha256"] != completed.digest
    assert completed.record["completed_at"] == values.utc(NOW + timedelta(seconds=20))


@pytest.mark.parametrize(
    "field,value",
    [
        ("billed_cost_microunits", None),
        ("billed_cost_microunits", 1),
        ("availability", "unavailable"),
        ("output_tokens", 101),
    ],
)
def test_no_settlement_from_unknown_estimated_or_over_budget_usage(field, value):
    report = report_value()
    report["usage"][field] = value
    with pytest.raises(ValueError):
        owner._completion(
            record(),
            {**state(), "state": "claimed", "revision": 3},
            values.CanonicalRecord(canonical_json(report)),
            NOW + timedelta(seconds=20),
        )


def test_completion_clock_cannot_extend_original_execution_budget():
    with pytest.raises(ValueError, match="expired"):
        owner._completion(
            record(),
            {**state(), "state": "claimed", "revision": 3},
            values.CanonicalRecord(canonical_json(report_value())),
            NOW + timedelta(seconds=40),
        )


def test_report_is_not_a_public_completion_input_or_reconstructed_live_owner():
    with pytest.raises(ValueError):
        owner.complete_model_verification(
            report_value(),
            deployment_id="deployment",
            environment_id="environment",
            verification_id="verification",
            reservation_id="reservation",
            operation_id="operation",
        )


def test_unresolved_live_owner_remains_retained_and_is_not_serializable():
    instance = owner.VerificationAttemptOwner(
        owner._ATTEMPT_TOKEN,
        connection=object(),
        binding={},
        invocation=object(),
        raw_plan=b"{}",
        plan=object(),
        trial=object(),
        deployment_id="deployment",
        environment_id="environment",
        original_operation={},
    )
    reference = weakref.ref(instance)
    with pytest.raises(TypeError, match="not serializable"):
        pickle.dumps(instance)
    del instance
    gc.collect()
    assert reference() is not None and reference() in owner._ATTEMPTS
    # No real child exists in this pure constructor control.
    owner._ATTEMPTS.remove(reference())


def test_caller_cannot_construct_live_custody_with_a_flag():
    with pytest.raises(ValueError):
        owner.VerificationAttemptOwner(
            True,
            connection=object(),
            binding={},
            invocation=object(),
            raw_plan=b"{}",
            plan=object(),
            trial=object(),
            deployment_id="deployment",
            environment_id="environment",
            original_operation={},
        )


@pytest.mark.parametrize(
    "field,value",
    [
        ("status", "unknown"),
        ("cleanup_status", "reconciliation_required"),
        ("verification_id", "other"),
        ("reservation_id", "other"),
        ("operation_id", "other"),
        ("observed_at", values.utc(NOW + timedelta(seconds=40))),
        ("request_sha256", "a" * 64),
        ("observed_request_count", 2),
        ("observed_effect_count", 1),
    ],
)
def test_completion_rejects_unsettled_late_or_foreign_report(field, value):
    report = report_value()
    report[field] = value
    with pytest.raises(ValueError):
        owner._completion(
            record(),
            {**state(), "state": "claimed", "revision": 3},
            values.CanonicalRecord(canonical_json(report)),
            NOW + timedelta(seconds=20),
        )


def plan():
    return {
        "schema_version": 2,
        "profile": values.MODEL_PROFILE,
        "operation_id": "op",
        "model_profile_id": "model",
        "target_scope_id": "target",
        "tenant_id": "tenant",
        "expires_at": values.utc(NOW + timedelta(seconds=60)),
        "budget": {
            "max_tokens": 10,
            "max_model_calls": 7,
            "max_cost_microunits": 0,
            "deadline": values.utc(NOW + timedelta(seconds=40)),
        },
        "fixture_manifest": {
            "schema_version": 1,
            "fixture_manifest_id": "fixture",
            "profile": values.MODEL_PROFILE,
            "model_profile_id": "model",
            "target_scope_id": "target",
            "tenant_id": "tenant",
            "request_sha256": "a" * 64,
            "expectation_sha256": "b" * 64,
            "implementation_sha256": "c" * 64,
            "executor_sha256": "d" * 64,
            "target_binding_id": "target-binding",
            "application_project_id": "project",
            "provider_profile_id": "provider",
            "authentication_profile_id": "auth-profile",
            "authentication_profile_sha256": "e" * 64,
            "authentication_target": {
                "kind": "model_provider",
                "definition_id": "different-provider-target",
            },
            "ca_sha256": "f" * 64,
            "wire_contract_sha256": "0" * 64,
            "response_sha256": "1" * 64,
            "endpoint": "https://127.0.0.1:44443/v1/responses",
        },
    }


@pytest.mark.parametrize(
    "field,value",
    [
        ("max_tokens", True),
        ("max_tokens", 0),
        ("max_tokens", 1.0),
        ("max_cost_microunits", -1),
        ("max_cost_microunits", False),
    ],
)
def test_protected_plan_is_strict_even_for_privileged_invocation(field, value):
    raw = plan()
    raw["budget"][field] = value
    with pytest.raises(ValueError):
        owner._plan(json.dumps(raw, sort_keys=True, separators=(",", ":")).encode())


def test_exact_plan_positive_reaches_selected_profile():
    assert owner._plan(canonical_json(plan())) == plan()


@pytest.mark.parametrize("maximum", [None, True, False, 1.5, 0, -1, 10001, "1"])
def test_current_plan_and_grant_require_exact_model_call_ceiling(maximum):
    value = plan()
    if maximum is None:
        del value["budget"]["max_model_calls"]
    else:
        value["budget"]["max_model_calls"] = maximum
    with pytest.raises(ValueError):
        owner._plan(canonical_json(value))
    with pytest.raises(ValueError):
        owner._grant_budget(value, reservation_id="reservation", root_ledger="root")


@pytest.mark.parametrize("version", [1, True, "2", 3])
def test_current_plan_refuses_historical_or_ambiguous_version(version):
    value = plan()
    value["schema_version"] = version
    if version == 1:
        del value["budget"]["max_model_calls"]
    with pytest.raises(ValueError):
        owner._plan(canonical_json(value))


@pytest.mark.parametrize("maximum", [1, 10000])
def test_v2_grant_budget_copies_ceiling_independently_of_tools_and_steps(maximum):
    value = plan()
    value["budget"]["max_model_calls"] = maximum
    budget = owner._grant_budget(value, reservation_id="reservation", root_ledger="root")
    owner._record("Budget", budget)
    assert budget["max_model_calls"] == maximum
    assert budget["max_tool_calls"] == budget["max_model_steps"] == 1
    assert budget["deadline"] == value["budget"]["deadline"]
    assert budget["max_tokens"] == value["budget"]["max_tokens"]


@pytest.mark.parametrize("maximum", [None, True, False, 1.5, 0, -1, 10001, "1", 8])
def test_claim_refuses_substituted_or_missing_model_call_grant(maximum):
    raw = canonical_json(plan())
    value = issuing_record(raw).record
    if maximum is None:
        del value["grant"]["budget"]["max_model_calls"]
    else:
        value["grant"]["budget"]["max_model_calls"] = maximum
    with pytest.raises(ValueError):
        owner._claim_plan(values.CanonicalRecord(canonical_json(value)), raw, raw)


def test_claim_cannot_rehash_plan_to_replace_original_model_call_ceiling():
    original = canonical_json(plan())
    record = issuing_record(original)
    changed = plan()
    changed["budget"]["max_model_calls"] += 1
    substitute = canonical_json(changed)
    for raw, stored in ((substitute, original), (substitute, substitute), (original, substitute)):
        with pytest.raises(ValueError, match="plan_changed"):
            owner._claim_plan(record, raw, stored)
    rehashed = record.record
    rehashed["plan_sha256"] = values.digest(substitute)
    with pytest.raises(ValueError, match="plan_changed"):
        owner._claim_plan(values.CanonicalRecord(canonical_json(rehashed)), substitute, substitute)


@pytest.mark.parametrize(
    "change",
    [
        lambda p: p.update(profile="ordinary"),
        lambda p: p.update(authorized=True),
        lambda p: p["fixture_manifest"].update(target_scope_id="elsewhere"),
        lambda p: p["budget"].update(deadline=values.utc(NOW + timedelta(seconds=61))),
    ],
)
def test_no_arbitrary_plan_effects_or_fixture_substitution(change):
    raw = plan()
    change(raw)
    with pytest.raises(ValueError):
        owner._plan(canonical_json(raw))


def test_policy_revision_does_not_reset_same_window_capacity():
    policy = {
        "deployment_id": "d",
        "tenant_id": "t",
        "policy_id": "p",
        "window_id": "w",
        "revision": 1,
    }
    original = owner._budget_identity(policy, "e")
    policy["revision"] = 2
    assert owner._budget_identity(policy, "e") == original
    assert owner._budget_identity(policy, "other") == original
    assert owner._budget_identity({**policy, "window_id": "next"}, "e") != original


def issuing_record(raw):
    value = plan()
    value_grant = grant()
    value_grant["expires_at"] = value["expires_at"]
    value_grant["budget"].update(value["budget"])
    return values.CanonicalRecord(
        canonical_json(
            {
                "grant": value_grant,
                "operation_id": value["operation_id"],
                "plan_sha256": values.digest(raw),
            }
        )
    )


def test_claim_binds_complete_original_plan_not_just_fixture_and_operation():
    original = canonical_json(plan())
    grant_record = issuing_record(original)
    owner._claim_plan(grant_record, original, original)
    changed = plan()
    changed["expires_at"] = values.utc(NOW + timedelta(seconds=120))
    changed["budget"]["deadline"] = values.utc(NOW + timedelta(seconds=90))
    later = canonical_json(changed)
    assert changed["fixture_manifest"] == plan()["fixture_manifest"]
    assert changed["operation_id"] == plan()["operation_id"]
    for local, stored in ((later, original), (later, later), (original, later)):
        with pytest.raises(ValueError, match="plan_changed"):
            owner._claim_plan(grant_record, local, stored)


def test_claim_rejects_original_hash_with_inconsistent_grant_deadline():
    raw = canonical_json(plan())
    value = issuing_record(raw).record
    value["grant"]["budget"]["deadline"] = values.utc(NOW + timedelta(seconds=90))
    with pytest.raises(ValueError, match="plan_changed"):
        owner._claim_plan(values.CanonicalRecord(canonical_json(value)), raw, raw)


class Ledger:
    """In-memory SQL response model for the single protected shared row."""

    def __init__(self):
        self.rows = {}

    def execute(self, statement, args):
        assert "environment_id" not in statement
        if statement.startswith("INSERT"):
            deployment, root, policy, *caps = args
            self.rows.setdefault((deployment, root), [policy, *caps, 0, 0, 0])
            return SimpleNamespace(rowcount=1)
        if statement.startswith("SELECT"):
            row = self.rows.get(args)
            return SimpleNamespace(fetchone=lambda: tuple(row[:4]) if row else None)
        amount, cost, deployment, root, *_ = args
        row = self.rows[(deployment, root)]
        allowed = row[4] + amount <= row[1] and row[5] + 1 <= row[2] and row[6] + cost <= row[3]
        if allowed:
            row[4] += amount
            row[5] += 1
            row[6] += cost
        return SimpleNamespace(rowcount=int(allowed))


def test_imported_policy_content_cannot_issue_current_allocation(monkeypatch):
    """Even modeled original content cannot substitute for allocation authority."""
    from ai_support.deployment_control import configuration_publication as publication

    selected_plan = plan()
    auth = {
        "profile_id": "auth-profile",
        "target": selected_plan["fixture_manifest"]["authentication_target"],
        "auth_profile": "none",
        "allowed_destination_binding_ids": ["target-binding"],
    }
    selected_plan["fixture_manifest"]["authentication_profile_sha256"] = values.digest(
        canonical_json(auth)
    )
    raw_plan = canonical_json(selected_plan)
    policy = {
        "deployment_id": "deployment",
        "tenant_id": "tenant",
        "policy_id": "policy",
        "window_id": "window",
        "dimensions": [
            {"dimension": "tokens", "domain_allocations": {"application_db": 100}},
            {"dimension": "cost_microunits", "domain_allocations": {"application_db": 0}},
        ],
    }
    policy_raw = canonical_json(policy)
    imported_record = {
        "selected": {"model_profile_id": "model", "target_binding_id": "target-binding"},
        "release_manifest_digest": "a" * 64,
        "desired_revision": {"configuration_digest": "b" * 64},
    }
    imported_raw = canonical_json(imported_record)
    imported = SimpleNamespace(
        record=imported_record,
        canonical_bytes=imported_raw,
        digest=values.digest(imported_raw),
        registry_bytes=canonical_json({"authentication_profiles": [auth]}),
    )
    original = SimpleNamespace(
        transport_bytes=canonical_json(
            {
                "bytes": {"raw_tenant_budget_policy": base64.b64encode(policy_raw).decode()},
            }
        )
    )

    class IssuingLedger(Ledger):
        inserted = None

        def execute(self, statement, args):
            if "FROM aep.configuration_verification_plans" in statement:
                return SimpleNamespace(fetchone=lambda: (raw_plan, values.digest(raw_plan)))
            if "FROM aep.configuration_verification_grants" in statement:
                return SimpleNamespace(fetchone=lambda: None)
            if statement.startswith("INSERT INTO aep.configuration_verification_grants"):
                self.inserted = args[2]
                return SimpleNamespace(rowcount=1)
            return super().execute(statement, args)

    db, binding, admissions = IssuingLedger(), {}, []
    fixture_bytes = canonical_json(selected_plan["fixture_manifest"])
    attempt = owner.VerificationAttemptOwner(
        owner._ATTEMPT_TOKEN,
        connection=db,
        binding=binding,
        invocation=object(),
        raw_plan=raw_plan,
        plan=owner.ModelProbePlan(imported, fixture_bytes, b"request", b"{}"),
        trial=SimpleNamespace(manifest_bytes=fixture_bytes),
        deployment_id="deployment",
        environment_id="environment",
        original_operation={},
    )
    head = {
        "desired_generation": 1,
        "fence": 1,
        "recovery_generation": "recovery",
        "policy_sha256": values.digest(policy_raw),
    }
    lease = SimpleNamespace(lease_name="lock", check=lambda _now: None)

    async def publication_lease():
        return lease

    # These boundary replacements explicitly model authority; they do not qualify it.
    monkeypatch.setattr(owner.VerificationAttemptOwner, "_transaction", lambda *_: nullcontext())
    monkeypatch.setattr(publication, "_lease_current", lambda *_a, **_k: head)
    monkeypatch.setattr(publication, "_import", lambda *_: (imported, original))
    monkeypatch.setattr(owner, "_guard", lambda *_: None)
    monkeypatch.setattr(owner, "_clock", lambda *_: NOW)
    monkeypatch.setattr(owner, "_current", lambda *_a, **_k: None)
    monkeypatch.setattr(
        owner.VerificationAttemptOwner,
        "_admit_current_operation",
        lambda *_: admissions.append("synthetic-current-authority"),
    )
    monkeypatch.setattr(owner.VerificationAttemptOwner, "_recheck_candidate", lambda *_: None)
    try:
        with pytest.raises(ValueError, match="configuration_current_policy_unavailable"):
            asyncio.run(
                owner.issue_verification(
                    db,
                    binding,
                    deployment_id="deployment",
                    environment_id="environment",
                    operation_id=selected_plan["operation_id"],
                    attempt_owner=attempt,
                    coordination_owner=SimpleNamespace(publication_lease=publication_lease),
                    cancel_event=threading.Event(),
                )
            )
        assert db.inserted is None and db.rows == {}
        assert admissions == ["synthetic-current-authority"]
        assert attempt._raw_plan == raw_plan and attempt._attempt_bytes is None
    finally:
        owner._ATTEMPTS.discard(attempt)


@pytest.mark.parametrize("max_calls", [0, 1, 2])
def test_application_call_allocation_exhausts_with_token_and_cost_headroom(max_calls):
    db = Ledger()
    policy = {
        "deployment_id": "d",
        "tenant_id": "t",
        "policy_id": "p",
        "window_id": "w",
        "dimensions": [
            {"dimension": name, "domain_allocations": {"application_db": cap}}
            for name, cap in (("cost_microunits", 20), ("tool_calls", max_calls), ("tokens", 100))
        ],
    }
    caps = owner._application_budget_caps(policy)
    root = owner._budget_identity(policy, "environment")
    debit = dict(
        deployment_id="d",
        root_ledger=root,
        policy_sha256="a" * 64,
        caps=caps,
        amount=5,
        cost=1,
    )
    for _ in range(max_calls):
        owner._debit_budget(db, **debit)
    with pytest.raises(ValueError, match="configuration_budget_exhausted"):
        owner._debit_budget(db, **debit)
    row = db.rows[("d", root)]
    assert row[1:4] == [100, max_calls, 20]
    assert row[4:] == [5 * max_calls, max_calls, max_calls]
    assert row[4] + debit["amount"] < row[1]
    assert row[6] + debit["cost"] < row[3]


def test_environments_share_one_finite_root_ledger_without_refill():
    db = Ledger()
    policy = {"deployment_id": "d", "tenant_id": "t", "policy_id": "p", "window_id": "w"}
    for environment in ("one", "two"):
        owner._debit_budget(
            db,
            deployment_id="d",
            root_ledger=owner._budget_identity(policy, environment),
            policy_sha256="a" * 64,
            caps=(10, 2, 0),
            amount=5,
            cost=0,
        )
    assert len(db.rows) == 1
    assert next(iter(db.rows.values()))[4:] == [10, 2, 0]
    with pytest.raises(ValueError, match="budget_exhausted"):
        owner._debit_budget(
            db,
            deployment_id="d",
            root_ledger=owner._budget_identity(policy, "three"),
            policy_sha256="a" * 64,
            caps=(10, 2, 0),
            amount=1,
            cost=0,
        )
    with pytest.raises(ValueError, match="policy_changed"):
        owner._debit_budget(
            db,
            deployment_id="d",
            root_ledger=owner._budget_identity(policy, "two"),
            policy_sha256="b" * 64,
            caps=(100, 20, 0),
            amount=1,
            cost=0,
        )
