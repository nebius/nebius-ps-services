"""Detached records and explicitly substituted custody controls confer no authority."""

import asyncio
from contextlib import contextmanager
from dataclasses import replace
from types import SimpleNamespace

import pytest
from tests.fixtures.domain_enrollment import authority, command
from tests.unit.test_c10_tail_transitions import History

from ai_support.deployment_control import domain_enrollment_effects as effects
from ai_support.deployment_control.domain_enrollment import _DomainEnrollmentOwner
from ai_support.domain_budgets import c10_tail_storage as storage
from ai_support.domain_budgets.enrollment_records import EnrollmentError, encode


def stored(history):
    return storage._StoredC10(history.plan.head, tuple(history.operations), tuple(history.tails))


def test_exact_current_enroll_replay_is_available_after_close():
    h = History()
    original = h.plan.operation_or_none
    h.close()
    assert storage._enrollment_match(h.authority, command(h.authority), stored(h)) == original


@pytest.mark.parametrize(
    "field,value",
    [("operation_id", "alias"), ("enrollment_id", "foreign"), ("authority_sha256", "0" * 64)],
)
def test_exact_current_replay_rejects_alias_scope_or_authority(field, value):
    h = History()
    h.close()
    with pytest.raises(EnrollmentError):
        storage._enrollment_match(h.authority, command(h.authority, **{field: value}), stored(h))


@pytest.mark.parametrize(
    "fault", ["missing-head", "missing-tail", "reverse-tail", "missing-operation", "altered-head"]
)
def test_entire_chain_is_checked_before_matching_old_command(fault):
    h = History()
    h.close()
    value = stored(h)
    if fault == "missing-head":
        value = replace(value, head=None)
    elif fault == "missing-tail":
        value = replace(value, tails=value.tails[:-1])
    elif fault == "reverse-tail":
        value = replace(value, tails=tuple(reversed(value.tails)))
    elif fault == "missing-operation":
        value = replace(value, operations=value.operations[:-1])
    else:
        value = replace(value, head=value.head.replace(b'"closed"', b'"enrolled"'))
    with pytest.raises(EnrollmentError):
        storage._enrollment_match(h.authority, command(h.authority), value)


def test_replay_rejects_changed_expected_fence_for_same_close_id():
    h = History()
    h.close()
    with pytest.raises(EnrollmentError, match="conflict"):
        storage._enrollment_match(
            h.authority, command(h.authority, "close", expected_fence=2), stored(h)
        )


@pytest.mark.parametrize("action", ["enroll", "close"])
def test_owner_preserves_invoke_boundary_and_passes_only_parsed_command(monkeypatch, action):
    owner = object.__new__(_DomainEnrollmentOwner)
    calls = []

    async def invoke(operation):
        calls.append("invoke")
        return await operation()

    async def execute(actual, selected):
        assert actual is owner and selected.canonical_bytes == request.canonical_bytes
        calls.append("effect")
        return b"confirmed-original-receipt"

    owner._invoke = invoke
    request = command(authority(), action)
    monkeypatch.setattr(effects, "_execute", execute)
    assert asyncio.run(owner.execute(request.canonical_bytes)) == b"confirmed-original-receipt"
    assert calls == ["invoke", "effect"]


@pytest.mark.parametrize("method", ["execute", "observe_command"])
def test_public_entry_refuses_noncanonical_command_before_owner_work(method):
    owner = object.__new__(_DomainEnrollmentOwner)
    with pytest.raises(EnrollmentError):
        asyncio.run(getattr(owner, method)(b'{ "untrusted": true }'))


@pytest.mark.parametrize("action", ["enroll", "close"])
def test_replay_and_close_do_not_prepare_policy_or_scan_sources(monkeypatch, action):
    calls = []

    async def refresh():
        calls.append("refresh")

    owner = SimpleNamespace(_refresh=refresh)

    def fixed(actual, selected):
        assert actual is owner and selected.record["action"] == action
        calls.append("metadata")
        return b"retained"

    def forbidden(*_):
        pytest.fail("metadata recovery performed policy/capture work")

    monkeypatch.setattr(effects, "_lookup" if action == "enroll" else "_close", fixed)
    monkeypatch.setattr(effects, "_load", forbidden)
    monkeypatch.setattr(effects, "_prepare", forbidden)
    monkeypatch.setattr(effects, "_capture", forbidden)
    monkeypatch.setattr(effects, "_capture_current", forbidden)
    assert asyncio.run(effects._execute(owner, command(authority(), action))) == b"retained"
    assert calls == ["refresh", "metadata"]


def test_readback_is_detached_immutable_and_cannot_claim_runtime_qualification():
    value = effects.EnrollmentReadback(
        "application_db",
        "a" * 64,
        "b" * 64,
        b"op",
        b"receipt",
        b"head",
        "c" * 64,
        1,
        "d" * 64,
        "e" * 64,
    )
    assert value.qualified_for_runtime is False
    with pytest.raises((AttributeError, TypeError)):
        value.qualified_for_runtime = True
    with pytest.raises(ValueError, match="init=False"):
        replace(value, qualified_for_runtime=True)


def test_expired_window_refuses_new_enrollment():
    purpose = authority()
    purpose = type(purpose)(
        encode(
            purpose.record
            | {
                "window_start": "2000-01-01T00:00:00.000000Z",
                "window_end": "2001-01-01T00:00:00.000000Z",
            }
        )
    )
    with pytest.raises(EnrollmentError, match="window"):
        effects._open_window(SimpleNamespace(record=purpose))


def test_new_application_enrollment_refuses_retained_grants_before_participant(monkeypatch):
    """Inert orchestration seam; an actual census cannot authorize grant adoption."""
    connection, lease = object(), object()
    purpose = authority()
    owner = SimpleNamespace(
        _local=lambda: None,
        _inventory_policy=SimpleNamespace(recheck=lambda *_: None),
        _inventory_connection=None,
        _lineage=SimpleNamespace(
            originals=SimpleNamespace(profile=SimpleNamespace(domain="application_db"))
        ),
    )
    bound = SimpleNamespace(_owner=owner, record=purpose, recheck=owner._local)

    @contextmanager
    def transaction(_):
        yield connection, lease

    def forbidden(*_):
        pytest.fail("retained grants reached initial adoption/persistence")

    monkeypatch.setattr(effects, "_transaction", transaction)
    monkeypatch.setattr(storage, "_replay_enrollment_current", lambda *_: None)
    monkeypatch.setattr(storage, "_grants", lambda *_: {"unadmitted_original": object()})
    monkeypatch.setattr(effects, "_capture", lambda *_: object())
    monkeypatch.setattr(effects, "_source_change_current", forbidden)
    with pytest.raises(EnrollmentError, match="unsupported_originals"):
        effects._enroll(owner, bound, command(purpose))
    assert owner._inventory_connection is None
