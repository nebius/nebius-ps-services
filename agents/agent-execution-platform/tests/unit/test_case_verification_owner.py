"""Private owner boundaries. These controls cannot confer issuer authority."""

import inspect
from threading import Event

import pytest
from tests.unit.test_case_verification_records import documents

from ai_support.contracts import canonical_json
from ai_support.deployment_control import configuration_verification as verification
from ai_support.deployment_control.configuration_inputs import digest
from ai_support.deployment_control.registry import RegisteredLifecycle


def test_existing_plan_reader_selects_nested_case_operation():
    raw = canonical_json(documents()[3])
    assert verification._plan(raw) == documents()[3]

    class Storage:
        def execute(self, sql, args):
            assert "configuration_verification_plans" in sql
            return self

        def fetchone(self):
            return raw, digest(raw)

    def read(operation_id):
        return verification._read_verification_plan(
            Storage(),
            deployment_id="deployment",
            environment_id="environment",
            operation_id=operation_id,
        )

    assert read("operation") == raw
    with pytest.raises(ValueError):
        read("other")


def test_detached_issuer_and_coincidental_connection_have_no_authority():
    from ai_support.deployment_control import case_verification as owner

    for copied in (object(), object.__new__(RegisteredLifecycle), {"registration_id": "issuer"}):
        with pytest.raises(ValueError):
            owner.prepare_case_verification_attempt(
                object(),
                {},
                issuer_owner=copied,
                selector_bytes=canonical_json(documents()[0]),
                cancel_event=Event(),
            )


def test_completion_is_closed_to_submitted_reports_plans_and_callbacks():
    from ai_support.deployment_control import case_verification as owner

    assert tuple(inspect.signature(owner.complete_case_verification).parameters) == (
        "owner",
        "verification_id",
        "reservation_id",
    )
    fake = object.__new__(owner.CaseVerificationAttemptOwner)
    with pytest.raises(ValueError):
        owner.complete_case_verification(fake, verification_id="v", reservation_id="r")
    for key in ("report", "success", "plan", "callback", "executable", "endpoint"):
        with pytest.raises(TypeError):
            owner.complete_case_verification(
                fake, verification_id="v", reservation_id="r", **{key: documents()[4]}
            )
    with pytest.raises(ValueError, match="current_policy_unavailable"):
        verification._require_current_policy()


@pytest.mark.parametrize(
    ("method", "identities"),
    [
        ("issue_case_verification", {"operation_id": "operation"}),
        ("reserve_case_verification", {"verification_id": "v", "reservation_id": "r"}),
        ("claim_case_verification", {"verification_id": "v", "reservation_id": "r"}),
        ("complete_case_verification", {"verification_id": "v", "reservation_id": "r"}),
    ],
)
def test_only_invocation_owned_attempts_and_exact_arguments(method, identities):
    from ai_support.deployment_control import case_verification as case

    api = getattr(case, method)
    assert set(inspect.signature(api).parameters) == {"owner", *identities}
    with pytest.raises(TypeError):
        case.CaseVerificationAttemptOwner()
    fake = object.__new__(case.CaseVerificationAttemptOwner)
    with pytest.raises(ValueError, match="case_verification_owner_required"):
        api(fake, **identities)
    with pytest.raises(TypeError):
        api(fake, **identities, report=documents()[4])


@pytest.mark.parametrize("fault", ["foreign", "bool", "model", "missing"])
def test_case_plan_discriminator_is_closed(fault):
    value = documents()[3]
    if fault == "foreign":
        value["profile"] = "unregistered"
    elif fault == "bool":
        value["schema_version"] = True
    elif fault == "model":
        value["profile"] = verification.MODEL_PROFILE
    else:
        value.pop("selector")
    with pytest.raises(ValueError):
        verification._plan(canonical_json(value))


def test_no_case_tables_in_existing_inventory_query():
    from ai_support.deployment_control import configuration_accounting
    from ai_support.deployment_control.case_verification_migration import (
        case_verification_statements,
    )
    from ai_support.deployment_control.case_verification_schema import TABLES

    sql = [s.as_string() for s in case_verification_statements("runtime")]
    assert len(TABLES) == 2 and len(sql) == 8
    assert all(name not in configuration_accounting._SQL for name in TABLES)
    assert all("migration" not in s.lower() for s in sql)
    assert sum("BEFORE UPDATE OR DELETE" in s for s in sql) == 2
    assert sum("BEFORE TRUNCATE" in s for s in sql) == 2


def test_original_deadline_cannot_be_renewed_after_wait():
    from datetime import timedelta
    from types import SimpleNamespace

    from tests.unit.test_case_verification_accounting import claim_state

    from ai_support.deployment_control import case_verification as case
    from ai_support.deployment_control.configuration_inputs import timestamp

    _, _, claim = claim_state()
    active = SimpleNamespace(
        original=SimpleNamespace(plan=SimpleNamespace(record=documents()[3])),
        claim=canonical_json(claim),
        pending_deadline=None,
    )
    cutoff = timestamp(claim["execution_deadline"])
    case._deadline(active, cutoff - timedelta(microseconds=1))
    with pytest.raises(ValueError, match="case_verification_expired"):
        case._deadline(active, cutoff)
    active.claim = None
    active.pending_deadline = cutoff
    with pytest.raises(ValueError, match="case_verification_expired"):
        case._deadline(active, cutoff)


def test_wrong_owner_never_reaches_refresh_or_sql():
    import asyncio

    from ai_support.deployment_control.configuration_database import _ConfigurationDatabase

    db = object.__new__(_ConfigurationDatabase)
    with pytest.raises(ValueError):
        asyncio.run(
            db._verify_case(
                {"type": "http", "scheme": "https"},
                selector_bytes=canonical_json(documents()[0]),
                coordination_owner=None,
            )
        )


def test_foreign_invocation_never_starts_a_transaction():
    from ai_support.deployment_control import case_verification as case

    class Foreign:
        def check(self):
            pytest.fail("unregistered caller check was trusted")

    with pytest.raises(ValueError, match="case_invocation_required"), case._phase(Foreign()):
        pytest.fail("unregistered invocation reached SQL")


def test_settlement_does_not_accept_supplied_observations():
    from ai_support.deployment_control import case_verification_accounting as case

    for method in (case._store_observation, case._settle):
        assert set(inspect.signature(method).parameters) == {"phase", "owner", "record", "state"}


@pytest.mark.parametrize(
    "fault", ["claim_ack_lost", "observer_lost", "cancelled", "completion_ack_lost"]
)
def test_uncertain_case_progress_never_repeats_observer(monkeypatch, fault):
    """Synthetic transaction boundaries only. No worker, credential or database is opened."""
    import asyncio
    from contextlib import contextmanager
    from types import SimpleNamespace

    from tests.unit.test_case_verification_accounting import claim_state

    from ai_support.deployment_control import case_verification as case

    record, _, claim = claim_state()
    raw = canonical_json(claim)
    active = SimpleNamespace(
        original=object(),
        claim=None,
        consumed=False,
        dispatching=False,
        pending_deadline=None,
        observation=None,
    )
    state = {"state": "held", "claim_receipt": None}
    owner = object()
    calls = []
    ids = dict(verification_id="verification", reservation_id="reservation")

    @contextmanager
    def transaction(handle):
        assert handle is owner
        yield object()
        if fault == "claim_ack_lost" and state["state"] == "claimed" and not active.consumed:
            raise OSError("lost claim acknowledgment")

    def claim_once(phase, original, prior):
        assert prior["state"] == "held"
        state.update(state="claimed", claim_receipt=raw)
        return raw

    def observe(handle, original, retained):
        assert handle is owner and active.consumed and active.dispatching
        calls.append(retained)
        if fault == "cancelled":
            raise asyncio.CancelledError
        if fault == "observer_lost":
            raise OSError("missing transcript")
        return object()

    def finalize(*args):
        raise OSError("lost completion acknowledgment")

    monkeypatch.setattr(case, "_attempt", lambda handle: active)
    monkeypatch.setattr(case, "_transaction", transaction)
    monkeypatch.setattr(case, "_read", lambda *args: (record, state))
    monkeypatch.setattr(case, "_claim_once", claim_once)
    monkeypatch.setattr(case.observer, "observe", observe)
    monkeypatch.setattr(case, "_finalize", finalize)
    if fault == "claim_ack_lost":
        with pytest.raises(OSError, match="lost claim"):
            case.claim_case_verification(owner, **ids)
        assert active.claim is None
        with pytest.raises(ValueError, match="configuration_send_already_claimed"):
            case.complete_case_verification(owner, **ids)
        assert not calls
    else:
        case.claim_case_verification(owner, **ids)
        with pytest.raises(asyncio.CancelledError if fault == "cancelled" else OSError):
            case.complete_case_verification(owner, **ids)
        assert active.consumed and not active.dispatching
        with pytest.raises(OSError, match="lost completion"):
            case.complete_case_verification(owner, **ids)
        assert calls == [claim]
    assert state == {"state": "claimed", "claim_receipt": raw}
