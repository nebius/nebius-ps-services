"""Pure candidate encoding and refusals; these fixtures authenticate nothing."""

import asyncio
import copy
import inspect
from dataclasses import FrozenInstanceError
from types import SimpleNamespace

import pytest
from tests.fixtures.domain_enrollment import authority

from ai_support.contracts import canonical_json
from ai_support.deployment_control.domain_enrollment_authority import AUTHORITY_FIELDS
from ai_support.deployment_control.domain_enrollment_preparation import (
    _candidate,
    prepare_application_enrollment_authority,
)
from ai_support.domain_budgets.enrollment_records import EnrollmentError, digest


def inputs():
    value = authority().record
    return (
        {
            "origin": {"identity": value["identity"], "fixture": "database"},
            "schema": {"origin": {"fixture": "schema"}},
            "pin_record": {
                "pin": {"uid": "pin-original", "genesis_version": "original-version"},
                "installation": {"locator": "retained-original-locator"},
            },
            "binding": {"database_name": "application_db"},
        },
        canonical_json({"intent": {"operation_id": value["installation_operation_id"]}}),
        SimpleNamespace(
            policy_bytes=canonical_json({"authority_id": "authority", "window_id": "window"}),
            policy_sha256="f" * 64,
        ),
    )


def proposal(**changes):
    return {
        "enrollment_id": "proposed-enrollment",
        "window_start": "2026-01-01T00:00:00.000000Z",
        "window_end": "2027-01-01T00:00:00.000000Z",
        **changes,
    }


def test_closed_deterministic_detached_candidate_keeps_original_and_complete_pin():
    payload, original, policy = inputs()
    candidate = _candidate(payload, original, policy, **proposal())
    assert candidate == _candidate(copy.deepcopy(payload), original, policy, **proposal())
    assert set(candidate.record) == set(AUTHORITY_FIELDS)
    assert len(candidate.canonical_bytes) <= 16 * 1024
    assert candidate.record["original_authority_sha256"] == digest(original)
    assert candidate.record["journal_pin_sha256"] == digest(canonical_json(payload["pin_record"]))
    assert candidate.record["journal_pin_sha256"] != digest(
        canonical_json(payload["pin_record"]["pin"])
    )
    payload["pin_record"]["installation"]["locator"] = "different-original"
    assert _candidate(payload, original, policy, **proposal()).digest != candidate.digest
    assert candidate.record["enrollment_id"] == "proposed-enrollment"
    parsed = candidate.record
    parsed["enrollment_id"] = "modified"
    assert candidate.record["enrollment_id"] == "proposed-enrollment"
    with pytest.raises(FrozenInstanceError):
        candidate.canonical_bytes = b"{}"


@pytest.mark.parametrize(
    "path", [("pin", "uid"), ("pin", "genesis_version"), ("installation", "locator")]
)
def test_each_retained_pin_component_changes_proposal(path):
    payload, original, policy = inputs()
    first = _candidate(payload, original, policy, **proposal())
    payload["pin_record"][path[0]][path[1]] += "-changed"
    assert (
        _candidate(payload, original, policy, **proposal()).record["journal_pin_sha256"]
        != first.record["journal_pin_sha256"]
    )


@pytest.mark.parametrize("value", [None, True, 1, "", "a" * 513, "bad\x00id", "\ud800"])
def test_proposed_identifiers_use_existing_text_bounds(value):
    with pytest.raises((EnrollmentError, UnicodeError, ValueError)):
        _candidate(*inputs(), **proposal(enrollment_id=value))


@pytest.mark.parametrize(
    "changes",
    [
        {"window_start": "2026-01-01T00:00:00Z"},
        {"window_end": "2026-01-01T00:00:00.000000Z"},
        {"window_start": "2028-01-01T00:00:00.000000Z"},
        {"window_end": "2027-02-30T00:00:00.000000Z"},
        {"window_start": None},
    ],
)
def test_window_proposals_are_neither_coerced_nor_shifted(changes):
    with pytest.raises(EnrollmentError):
        _candidate(*inputs(), **proposal(**changes))


def test_existing_total_byte_bound_applies_even_to_individually_valid_text():
    payload, original, policy = inputs()
    payload["origin"]["identity"] = dict.fromkeys(payload["origin"]["identity"], "\x01" * 512)
    policy.policy_bytes = canonical_json({"authority_id": "\x01" * 512, "window_id": "\x01" * 512})
    with pytest.raises(EnrollmentError):
        _candidate(payload, original, policy, **proposal(enrollment_id="\x01" * 512))


@pytest.mark.parametrize("owner", [None, object(), SimpleNamespace(_active=True, verified=True)])
def test_detached_inputs_never_establish_original_owner(owner):
    with pytest.raises(EnrollmentError, match="domain_enrollment_owner_unavailable"):
        asyncio.run(prepare_application_enrollment_authority(owner, **proposal()))


def test_public_interface_has_only_original_owner_and_three_proposals():
    parameters = inspect.signature(prepare_application_enrollment_authority).parameters
    assert list(parameters) == ["owner", "enrollment_id", "window_start", "window_end"]
    assert all(parameters[name].kind is inspect.Parameter.KEYWORD_ONLY for name in proposal())


@pytest.mark.parametrize("change", ["original", "pins", "tool_identity", "tool_bytes", "owner"])
def test_verification_result_rechecks_each_original_before_use(monkeypatch, tmp_path, change):
    """Negative predicate mechanics only; no successful custody is supplied."""
    from ai_support.deployment_control import domain_enrollment_policy as policy_module

    tool = tmp_path / "originals" / "cosign"
    tool.parent.mkdir()
    tool.write_bytes(b"never-executed-fixture")
    initial = SimpleNamespace(raw=b"initial")
    pins = [("fixture", "a" * 64)]
    identity = [(1, 2, 3, 4)]
    owner = SimpleNamespace(
        _directory=tmp_path / "domain-enrollment",
        _lineage=SimpleNamespace(
            originals=SimpleNamespace(journal=SimpleNamespace(installation=initial))
        ),
        _identity=lambda path: identity[0],
    )
    verified = policy_module._VerifiedOriginal(
        owner, None, b"", initial.raw, tuple(pins), identity[0], digest(tool.read_bytes())
    )
    monkeypatch.setattr(policy_module, "_original_owner", lambda candidate: None)
    monkeypatch.setattr(policy_module, "_inputs", lambda candidate: (None, None, None, tuple(pins)))
    if change == "original":
        initial.raw = b"changed"
    elif change == "pins":
        pins.append(("changed", "b" * 64))
    elif change == "tool_identity":
        identity[0] = (4, 3, 2, 1)
    elif change == "tool_bytes":
        tool.write_bytes(b"substituted")
    elif change == "owner":
        owner = copy.copy(owner)
    with pytest.raises(EnrollmentError, match="domain_enrollment_policy_original_unavailable"):
        verified.recheck(owner)


@pytest.mark.parametrize("state", ["closed", "expired", "deadline", "cancelled"])
def test_lifetime_refusal_precedes_original_or_verifier_access(state):
    """Exact owner class with deliberately inadmissible lifetime, never a positive."""
    from datetime import UTC, datetime, timedelta
    from threading import Event
    from time import monotonic

    from ai_support.deployment_control.domain_enrollment import _DomainEnrollmentOwner

    owner = object.__new__(_DomainEnrollmentOwner)
    owner._active = state != "closed"
    owner._cancel, owner._stop = Event(), Event()
    owner._expires = datetime.now(UTC) + timedelta(seconds=-1 if state == "expired" else 30)
    owner._end = monotonic() + (-1 if state == "deadline" else 30)
    if state == "cancelled":
        owner._cancel.set()
    with pytest.raises(RuntimeError if state == "cancelled" else ValueError):
        asyncio.run(prepare_application_enrollment_authority(owner, **proposal()))


def test_cancellation_during_shared_verifier_joins_its_real_thread(monkeypatch):
    """Cancellation mechanics: the injected verifier always refuses, never authenticates."""
    from threading import Event
    from time import monotonic

    from ai_support.deployment_control import installation_originals

    reached, finished = Event(), Event()

    def refusing(*args, cancel_event):
        reached.set()
        try:
            assert cancel_event.wait(5)
            raise ValueError("synthetic-verifier-cancelled")
        finally:
            finished.set()

    monkeypatch.setattr(installation_originals, "_verify_installation_originals", refusing)

    async def run():
        task = asyncio.create_task(
            installation_originals._joined_verification(None, None, None, Event(), monotonic() + 5)
        )
        try:
            async with asyncio.timeout(5):
                while not reached.is_set():
                    await asyncio.sleep(0.01)
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        assert finished.is_set() and task.done()

    asyncio.run(run())
