"""Lease identity controls; synthetic connections are not genuine originals."""

import pickle
from dataclasses import replace
from time import monotonic
from types import SimpleNamespace

import pytest

from ai_support.contracts import canonical_json
from ai_support.deployment_control import budget_allocation_inventory as historical
from ai_support.deployment_control import c10_source_guard as product
from ai_support.deployment_control.domain_enrollment import _DomainEnrollmentOwner


def synthetic(monkeypatch):
    events = []
    identity = (12, "application_db", 45, "123", "owner", "migration")
    state = {"identity": identity, "guards": True, "locks": 30}

    def execute(statement, parameters=()):
        events.append(statement)
        result = (
            state["identity"]
            if statement == product._IDENTITY_SQL
            else (state["locks"],)
            if "count(DISTINCT relation)" in statement
            else (state["guards"],)
        )
        return SimpleNamespace(fetchone=lambda: result)

    connection = SimpleNamespace(execute=execute)
    owner = SimpleNamespace(
        _opened_connection=connection,
        _lineage=SimpleNamespace(payload_raw=b"{}"),
        _cancel=object(),
        _stop=object(),
        _end=monotonic() + 60,
        _expires=object(),
        _local=lambda: None,
    )
    lease = product._CurrentSourceLease(
        owner,
        connection,
        identity,
        owner._lineage,
        b"{}",
        owner._cancel,
        owner._stop,
        owner._end,
        owner._expires,
        monotonic() + 10,
        ("foundation", "lifecycle", "enrollment"),
    )
    owner._current_source_lease = lease
    monkeypatch.setattr(product, "_connection", lambda _: connection)
    return owner, lease, state, events


def test_lease_is_nonserializable(monkeypatch):
    _, lease, _, _ = synthetic(monkeypatch)
    with pytest.raises(TypeError, match="cannot be serialized"):
        pickle.dumps(lease)


@pytest.mark.parametrize(
    "field",
    ["owner", "connection", "lineage", "payload", "cancel", "stop", "end", "expires", "deadline"],
)
def test_lease_binding_cannot_move(monkeypatch, field):
    owner, lease, _, _ = synthetic(monkeypatch)
    value = 0 if field in ("end", "deadline") else b"changed" if field == "payload" else object()
    forged = replace(lease, **{field: value})
    owner._current_source_lease = forged
    with pytest.raises(ValueError, match="stale"):
        product._assert_current(owner, forged)


@pytest.mark.parametrize(
    "index", range(6), ids=["backend", "database", "database_oid", "transaction", "role", "session"]
)
def test_actual_sql_identity_must_stay_identical(monkeypatch, index):
    owner, lease, state, _ = synthetic(monkeypatch)
    changed = list(state["identity"])
    changed[index] = "different"
    state["identity"] = tuple(changed)
    with pytest.raises(ValueError, match="stale"):
        product._assert_current(owner, lease)


@pytest.mark.parametrize("field,value", [("guards", False), ("locks", 29)])
def test_lost_savepoint_locks_are_refused_without_reacquisition(monkeypatch, field, value):
    owner, lease, state, events = synthetic(monkeypatch)
    state[field] = value
    with pytest.raises(ValueError, match="guard_missing"):
        product._assert_current(owner, lease)
    assert not any("LOCK TABLE" in event or "pg_advisory_xact_lock(" in event for event in events)


@pytest.mark.parametrize("foundation", [True, False])
def test_lease_can_expire_during_the_last_lock_observation(monkeypatch, foundation):
    owner, lease, _, _ = synthetic(monkeypatch)
    check = product._assert_current
    if foundation:
        lease = replace(lease, guards=("aep.foundation.migration",))
        owner._current_source_lease = None
        owner._current_source_prephase = lease
        monkeypatch.setitem(product._FOUNDATIONS, id(owner), lease)
        check = product._assert_foundation
    now = lease.deadline - 1
    original = owner._opened_connection.execute

    def execute(statement, parameters=()):
        nonlocal now
        result = original(statement, parameters)
        if "pg_locks" in statement:
            now = lease.deadline
        return result

    monkeypatch.setattr(product, "monotonic", lambda: now)
    owner._opened_connection.execute = execute
    with pytest.raises(ValueError, match="c10_source_lease_stale"):
        check(owner, lease)


def test_cancellation_is_rechecked(monkeypatch):
    owner, lease, _, _ = synthetic(monkeypatch)

    def cancelled():
        raise RuntimeError("cancelled")

    owner._local = cancelled
    with pytest.raises(RuntimeError, match="cancelled"):
        product._assert_current(owner, lease)


def test_foreign_owner_is_rejected_before_sql():
    with pytest.raises(ValueError, match="owner_unavailable"):
        product._enter_current(object())


def test_current_projection_reaches_original_installation_authority(monkeypatch):
    from tests.fixtures.installation_schema import synthetic_projection

    from ai_support.db import installation_schema

    connection, binding = object(), {"owner_role": "owner", "runtime_role": "runtime"}

    def refuse_original(actual, selected):
        assert actual is connection and selected is binding
        raise RuntimeError("declared original authority refusal")

    monkeypatch.setattr(installation_schema, "_application_authority", refuse_original)
    with pytest.raises(RuntimeError, match="declared original authority refusal"):
        product.verify_schema(connection, binding, synthetic_projection({}))


def test_prologue_locks_exact_30_in_order_after_outer_guards(monkeypatch):
    owner, _, _, events = synthetic(monkeypatch)
    owner._current_source_lease = None
    payload = {
        "binding": {"owner_role": "owner", "migration_role": "migration"},
        "schema": {},
        "origin": {"identity": {"deployment_id": "d", "environment_id": "e"}},
    }
    owner._lineage.payload_raw = canonical_json(payload)
    owner._lineage.originals = SimpleNamespace(profile=SimpleNamespace(domain="application_db"))

    def execute(statement, parameters=()):
        events.append((statement, parameters))
        return SimpleNamespace(
            fetchone=lambda: (
                (12, "application_db", 45, "123", "owner", "migration")
                if statement == product._IDENTITY_SQL
                else (True,)
                if statement == product.HELD_SQL
                else (0,)
            )
        )

    owner._opened_connection.execute = execute
    monkeypatch.setattr(product, "validate_payload", lambda value: value)
    for name in ("_bounds", "_owner", "lock_schema", "verify_schema"):
        monkeypatch.setattr(product, name, lambda *_, name=name: events.append((name, ())))
    monkeypatch.setattr(product, "_assert_current", lambda *_: None)
    product._enter_current(owner)
    assert events[0][0].startswith("SELECT count(*) FROM pg_catalog.pg_locks")
    assert [event[0] for event in events[1:5]] == [
        "_bounds",
        "_owner",
        "lock_schema",
        "verify_schema",
    ]
    assert [
        parameters
        for statement, parameters in events
        if statement.startswith("SELECT pg_advisory_xact_lock(")
    ] == [
        ('["aep.lifecycle","d","e"]',),
        (product.LOCK_NAME,),
    ]
    expected = (
        *historical._NAMES,
        "aep.project_model_operations",
        "aep.configuration_evidence",
        "aep.project_model_qualifications",
        "aep.project_model_disablement_audit",
        "aep.project_model_disablement_outbox",
        "aep.project_model_configurations",
        "aep.idempotency_requests",
    )
    assert [statement for statement, _ in events if statement.startswith("LOCK TABLE")] == [
        f"LOCK TABLE {', '.join(expected)} IN SHARE MODE"
    ]


@pytest.mark.parametrize("failure", ["enter", "body"])
def test_owner_context_clears_lease_on_every_failure(monkeypatch, failure):
    from contextlib import nullcontext

    from ai_support.deployment_control import domain_enrollment

    owner = object.__new__(_DomainEnrollmentOwner)
    owner._local = lambda: None
    owner._current_source_connection = owner._current_source_lease = None
    owner._opened_connection = SimpleNamespace(
        transaction=nullcontext, cursor=lambda **_: nullcontext(object())
    )
    owner._lineage = SimpleNamespace(payload_raw=b"{}")

    def enter(current):
        current._current_source_lease = object()
        if failure == "enter":
            raise RuntimeError("declared failure")
        return current._current_source_lease

    monkeypatch.setattr(product, "_enter_current", enter)
    monkeypatch.setattr(product, "_assert_current", lambda *_: None)
    monkeypatch.setattr(
        domain_enrollment,
        "validate_payload",
        lambda _: {"origin": {"identity": {"deployment_id": "d", "environment_id": "e"}}},
    )
    monkeypatch.setattr(domain_enrollment, "lock_platform", lambda *_: None)
    monkeypatch.setattr(domain_enrollment, "_pair", lambda *_: "present")
    monkeypatch.setattr(domain_enrollment, "_require_unsealed", lambda *_: None)
    with pytest.raises(RuntimeError, match="declared failure"), owner._current_source_transaction():
        raise RuntimeError("declared failure")
    assert owner._current_source_connection is owner._current_source_lease is None


def test_copied_or_consumed_prephase_cannot_continue(monkeypatch):
    owner, lease, _, events = synthetic(monkeypatch)
    phase = replace(lease, guards=("aep.foundation.migration",))
    owner._current_source_lease = None
    owner._current_source_prephase = phase
    with pytest.raises(ValueError, match="prephase_stale"):
        product._continue_current(owner, replace(phase))
    owner._current_source_prephase = None
    with pytest.raises(ValueError, match="prephase_stale"):
        product._continue_current(owner, phase)
    assert events == []
