"""Pure activation identity and projection checks; no runtime qualification."""

import copy
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from tests.unit.test_login_connections import approved_profile, connection

from ai_support.contracts import ContractRegistry
from ai_support.federation_drafts.activation import FederationActivation, command, require_deadlines
from ai_support.federation_drafts.credentials import runtime_digest
from ai_support.federation_drafts.testing import (
    _COLUMNS,
    FederationTesting,
    candidate_pins,
    fingerprint,
    target_binding,
)


def candidate():
    record = connection()
    profile = dict(approved_profile().data)
    profile["id_token_algorithms"] = list(profile["id_token_algorithms"])
    location = {
        "namespace": "identity",
        "name": "candidate-secret",
        "uid": "uid-a",
        "credential_generation": 3,
        "data_keys": {"client_secret": "client_secret"},
    }
    operation = {
        "generation": 3,
        "status": "staged",
        "metadata": {**record["credential"], "status": "staged"},
        "secret_location": location,
    }
    runtime = ("active", 7, copy.deepcopy(record), copy.deepcopy(profile), location)
    head = {
        "revision": 7,
        "attempt": 3,
        "record": record,
        "profile": profile,
        "runtime": runtime_digest(*runtime),
    }
    return head, operation, runtime


def producer():
    return FederationTesting(
        SimpleNamespace(registry=ContractRegistry()),
        None,
        None,
        SimpleNamespace(binding=lambda: "c" * 64),
        "https://portal.example.invalid",
    )


def stored_test():
    head, operation, _ = candidate()
    pins = candidate_pins(head, operation, "c" * 64)
    receipt = {
        "test_receipt_id": "public-receipt-distinct-from-test",
        "tenant_id": "tenant-a",
        "identity_provider_id": "connection-a",
        "administrator_id": "admin",
        "administrator_session_id": "session",
        "draft_digest": pins["candidate_digest"],
        "credential_generation": 3,
        "recovery_generation": "recovery-a",
        "verified_directory_id": None,
        "verified_client_id": head["record"]["client_id"],
        "verified_issuer": head["record"]["issuer"],
        "provider_profile_id": head["record"]["provider_profile_id"],
        "metadata_digest": head["record"]["metadata_digest"],
        "expires_at": "2020-01-01T00:00:00Z",
        "state": "passed",
    }
    test = {
        "test_id": "internal-test",
        "candidate_revision": 7,
        "principal_id": "admin",
        "session_hash": "session",
        "context": {"candidate": pins, "authority": {"recovery_generation": "recovery-a"}},
        "browser_ciphertext": "opaque",
        "started_at": datetime(2019, 12, 31, tzinfo=UTC),
        "expires_at": datetime(2020, 1, 1, tzinfo=UTC),
        "state": "passed",
        "receipt": receipt,
        "start_event_id": "start",
        "completed_event_id": "done",
    }
    return test


def test_target_omits_only_predecessor_and_preserves_every_other_binding():
    head, operation, _ = candidate()
    pins = candidate_pins(head, operation, "c" * 64)
    baseline = target_binding(pins)
    changed = {**pins, "runtime_digest": "e" * 64}
    assert target_binding(changed) == baseline
    assert set(baseline) == set(pins) - {"runtime_digest"}
    for key in baseline:
        altered = copy.deepcopy(pins)
        altered[key] = (
            altered[key] + 1
            if type(altered[key]) is int
            else "changed"
            if altered[key] is None
            else "d" * 64
            if key.endswith("digest") or key == "custody"
            else altered[key] + "changed"
        )
        assert target_binding(altered) != baseline, key
    baseline["issuer"] = "detached"
    assert pins["issuer"] != "detached"


@pytest.mark.parametrize(
    "key,value",
    [
        ("candidate_revision", True),
        ("credential_generation", 0),
        ("credential_generation", 3.0),
        ("candidate_revision", 2**53),
        ("runtime_digest", "A" * 64),
        ("custody", "a" * 64 + "\n"),
        ("client_id", None),
    ],
)
def test_invalid_pin_shape_is_not_silently_projected(key, value):
    head, operation, _ = candidate()
    pins = candidate_pins(head, operation, "c" * 64)
    pins[key] = value
    with pytest.raises(HTTPException):
        target_binding(pins)


@pytest.mark.parametrize("change", ["extra", "missing"])
def test_pin_key_drift_fails_closed(change):
    head, operation, _ = candidate()
    pins = candidate_pins(head, operation, "c" * 64)
    if change == "extra":
        pins["new_authority"] = "unreviewed"
    else:
        del pins["runtime_digest"]
    with pytest.raises(HTTPException):
        target_binding(pins)


def test_receipt_lookup_uses_stored_scoped_public_identity_without_alias_or_freshness():
    test = stored_test()
    rows = [tuple(test[key] for key in _COLUMNS.split(","))]
    db = SimpleNamespace(execute=Mock(return_value=SimpleNamespace(fetchall=lambda: rows)))
    result, receipt = producer().receipt(
        db, "tenant-a", "connection-a", test["receipt"]["test_receipt_id"]
    )
    assert result["test_id"] != receipt["test_receipt_id"]
    query, params = db.execute.call_args.args
    assert "receipt->>'test_receipt_id'=%s" in query
    assert params == ("tenant-a", "connection-a", "public-receipt-distinct-from-test")


@pytest.mark.parametrize("count", [0, 2])
def test_receipt_lookup_requires_exactly_one_scoped_match(count):
    row = tuple(stored_test()[key] for key in _COLUMNS.split(","))
    db = SimpleNamespace(execute=lambda *_: SimpleNamespace(fetchall=lambda: [row] * count))
    with pytest.raises(HTTPException):
        producer().receipt(db, "tenant-a", "connection-a", "public-receipt-distinct-from-test")


@pytest.mark.parametrize(
    "field,value",
    [
        ("tenant_id", "foreign"),
        ("identity_provider_id", "foreign"),
        ("administrator_id", "other"),
        ("administrator_session_id", "other"),
        ("draft_digest", "e" * 64),
        ("credential_generation", 9),
        ("verified_issuer", "https://foreign.invalid"),
        ("verified_client_id", "foreign"),
        ("recovery_generation", "changed"),
    ],
)
def test_valid_shape_receipt_still_requires_original_test_bindings(field, value):
    test = stored_test()
    test["receipt"][field] = value
    row = tuple(test[key] for key in _COLUMNS.split(","))
    db = SimpleNamespace(execute=lambda *_: SimpleNamespace(fetchall=lambda: [row]))
    with pytest.raises(HTTPException):
        producer().receipt(db, "tenant-a", "connection-a", test["receipt"]["test_receipt_id"])


@pytest.mark.parametrize(
    "field,value",
    [
        ("expected_revision", True),
        ("expected_revision", 1.0),
        ("expected_active_revision", False),
        ("expected_active_revision", -1),
        ("expected_revision", 2**53),
        ("test_receipt_id", ""),
        ("test_receipt_id", "a\x00b"),
    ],
)
def test_malformed_activation_never_opens_authority_or_receipt_lookup(field, value):
    body = {"expected_revision": 7, "expected_active_revision": None, "test_receipt_id": "receipt"}
    body[field] = value
    domain = SimpleNamespace(session=Mock(side_effect=AssertionError("no DB")))
    owner = FederationActivation(SimpleNamespace(domain=domain, credentials=None))
    with pytest.raises(HTTPException):
        owner.activate(None, "tenant", "provider", body)
    domain.session.assert_not_called()


def test_nullable_active_cas_is_independent_of_candidate_revision():
    command(
        {"expected_revision": 7, "expected_active_revision": None, "test_receipt_id": "receipt"}
    )
    command({"expected_revision": 7, "expected_active_revision": 3, "test_receipt_id": "receipt"})


@pytest.mark.parametrize("index", range(7))
def test_any_captured_deadline_expiring_rejects_publication(index):
    now = datetime.now(UTC)
    times = [now + timedelta(minutes=1)] * 7
    times[index] = now - timedelta(microseconds=1)
    with pytest.raises(HTTPException):
        require_deadlines(times)


def projection():
    head, operation, runtime = candidate()
    credentials = SimpleNamespace(
        head=Mock(return_value=head), operation=Mock(return_value=operation)
    )
    testing = SimpleNamespace(
        domain=None,
        credentials=credentials,
        custody=SimpleNamespace(binding=lambda: "c" * 64),
        candidate=Mock(side_effect=AssertionError("historical display must not call eligibility")),
    )
    owner = FederationActivation(testing)
    owner.runtime = Mock(return_value=runtime)
    return owner, head, operation, runtime


def test_initial_active_projection_needs_no_fake_staged_operation_or_test():
    owner, head, _, runtime = projection()
    head["attempt"] = None
    owner.publication = Mock(return_value=None)
    assert owner.project(None, "tenant-a", "connection-a", head["record"]) == runtime[2]
    owner.credentials.operation.assert_not_called()
    owner.testing.candidate.assert_not_called()


@pytest.mark.parametrize("change", ["selected_generation", "new_revision", "record", "profile"])
def test_initial_active_candidate_is_not_inferred_from_revision_alone(change):
    owner, head, _, runtime = projection()
    head["attempt"] = None
    owner.publication = Mock(return_value=None)
    if change == "selected_generation":
        head["attempt"] = 4
    elif change == "new_revision":
        head["revision"] = 8
    elif change == "record":
        head["record"]["display_name"] = "Changed"
    else:
        head["profile"]["metadata_digest"] = "f" * 64
    result = owner.project(None, "tenant-a", "connection-a", head["record"])
    assert result["state"] == "draft" and runtime[2]["state"] == "active"
    owner.testing.candidate.assert_not_called()


def test_managed_projection_ignores_old_test_and_credential_deadlines_but_requires_exact_target():
    owner, head, operation, runtime = projection()
    target = fingerprint(target_binding(candidate_pins(head, operation, "c" * 64)))
    owner.publication = Mock(return_value=target)
    assert owner.project(None, "tenant-a", "connection-a", head["record"]) == runtime[2]
    head["runtime"] = "9" * 64
    assert owner.project(None, "tenant-a", "connection-a", head["record"]) == runtime[2]
    operation["generation"] = 4
    head["attempt"] = 4
    assert owner.project(None, "tenant-a", "connection-a", head["record"])["state"] == "draft"


def test_managed_head_mismatch_never_falls_back_to_initial_history():
    owner, _, _, runtime = projection()
    db = SimpleNamespace(
        execute=Mock(
            side_effect=[
                SimpleNamespace(fetchone=lambda: None),
                SimpleNamespace(fetchone=lambda: (1,)),
            ]
        )
    )
    with pytest.raises(HTTPException):
        owner.publication(db, "tenant-a", "connection-a", runtime)
