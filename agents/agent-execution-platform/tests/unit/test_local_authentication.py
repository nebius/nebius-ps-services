"""Private runtime ownership, projection and authoritative replay-fact controls."""

import hashlib
import inspect
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from ai_support.contracts import canonical_json
from ai_support.local_operators.authentication import LocalAuthentication
from ai_support.local_operators.common import AUTH_COLUMNS, PlatformPrimitives
from ai_support.local_operators.inputs import LocalOperatorError
from ai_support.local_operators.service import LocalOperators


class Facts(PlatformPrimitives):
    def __init__(self):
        self.enrollment = {
            "enrollment_id": "enrollment",
            "operator_id": "operator",
            "kind": "initial",
            "bootstrap_id": "grant",
            "bootstrap_uid": "uid",
            "disclosure_claimed": True,
            "state": "confirmed",
            "last_counter": 12,
            "consumed_slots": [2, 4],
        }
        self.account = {
            "operator_id": "operator",
            "revision": 3,
            "active_enrollment": "enrollment",
            "enabled": False,
        }

    def _row(self, _connection, table, _key, _value):
        return self.account if table == "local_operators" else self.enrollment


def test_runtime_is_composed_without_installer_inheritance_or_lifecycle_surface():
    assert not issubclass(LocalAuthentication, LocalOperators)
    for name in ("prepare", "confirm", "abandon", "disable", "initialize", "reconcile"):
        assert not hasattr(LocalAuthentication, name)
    for name in ("challenge", "password", "second_factor", "current_session"):
        assert not hasattr(LocalOperators, name)


def test_runtime_refuses_arbitrary_owner_before_credentials_or_queries():
    with pytest.raises(LocalOperatorError):
        LocalAuthentication(SimpleNamespace())
    with pytest.raises(TypeError):
        LocalAuthentication(SimpleNamespace(), SimpleNamespace(), SimpleNamespace(), bytes(32))
    for name in ("challenge", "password", "second_factor", "current_session"):
        assert inspect.iscoroutinefunction(getattr(LocalAuthentication, name))


def test_authentication_projection_excludes_installer_material():
    assert not {
        "bootstrap_id",
        "bootstrap_uid",
        "grant_sha256",
        "nonce_sha256",
        "disclosure_claimed",
        "kind",
        "expected_revision",
    } & set(AUTH_COLUMNS["local_enrollments"])
    assert "completed_enrollment" not in AUTH_COLUMNS["local_platforms"]


@pytest.mark.parametrize("operation", ["factor.result", "enrollment.custody"])
def test_non_consumption_events_have_no_replay_fact(operation):
    assert Facts()._replay_facts(None, operation, "resource") == []


def test_initial_prepare_and_replacement_fact_identity_are_derived():
    owner = Facts()
    assert owner._replay_facts(None, "enrollment.prepare", "enrollment") == [
        {
            "kind": "bootstrap_consumed",
            "bootstrap_id": "grant",
            "secret_uid": "uid",
            "operator_id": "operator",
            "enrollment_id": "enrollment",
        }
    ]
    for kind in ("additional", "replacement"):
        owner.enrollment["kind"] = kind
        assert owner._replay_facts(None, "enrollment.prepare", "enrollment") == []


def test_confirmation_preserves_explicit_locked_predecessor_and_single_counter():
    facts = Facts()._replay_facts(
        None, "enrollment.confirm", "enrollment", predecessor="old-enrollment", counter=12
    )
    assert facts == [
        {
            "kind": "enrollment_committed",
            "operator_id": "operator",
            "enrollment_id": "enrollment",
            "account_revision": 3,
            "predecessor_enrollment_id": "old-enrollment",
        },
        {
            "kind": "totp_consumed",
            "operator_id": "operator",
            "enrollment_id": "enrollment",
            "counter": 12,
        },
    ]
    original = hashlib.sha256(canonical_json(["0" * 64, facts])).digest()
    facts[1]["counter"] = 13
    assert hashlib.sha256(canonical_json(["0" * 64, facts])).digest() != original


@pytest.mark.parametrize("counter", [True, 12.0, -1, 13, 9007199254740992])
def test_counter_fact_rejects_inexact_or_unobserved_consumption(counter):
    with pytest.raises(LocalOperatorError):
        Facts()._replay_facts(None, "session.login", "operator", counter=counter)


@pytest.mark.parametrize("slot", [True, 4.0, -1, 2, 10])
def test_recovery_fact_requires_exact_last_append(slot):
    with pytest.raises(LocalOperatorError):
        Facts()._replay_facts(None, "session.recovery", "operator", slot=slot)


def test_private_event_bound_precedes_first_database_insert():
    owner = Facts()
    owner._actor = "runtime"
    owner.scope = SimpleNamespace(deployment_id="d", environment_id="e")
    owner._now = lambda _: datetime.now(UTC)
    owner._replay_facts = lambda *_args, **_kwargs: [{"kind": "x" * 4096}]
    with pytest.raises(LocalOperatorError):
        owner._event(
            None,
            {"sequence": 0, "epoch": 0, "recovery_generation": "g", "head_sha256": "0" * 64},
            "factor.result",
            "resource",
        )
