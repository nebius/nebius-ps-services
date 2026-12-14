"""Split-action confusion and closed authentication protocol refusal models."""

import copy

import pytest
from tests.unit.test_installation_database_io import payload as payload

from ai_support.local_operators.inputs import LocalOperatorError
from ai_support.local_operators.runtime_transaction_io import validate_result
from ai_support.local_operators.runtime_transactions import (
    RuntimeAuthenticationTransactions,
    validate_action,
)


@pytest.mark.parametrize(
    "field,value",
    [
        ("transaction_id", "other-challenge"),
        ("account_key", "other-account"),
        ("kind", "recovery"),
        ("status", "succeeded"),
        ("status", "failed"),
    ],
)
def test_attempt_cannot_complete_another_challenge_account_or_factor(
    payload, monkeypatch, field, value
):
    owner = RuntimeAuthenticationTransactions(payload)
    row = {"challenge_id": "challenge", "account_key": "bound-account"}
    attempt = {
        "transaction_id": "challenge",
        "account_key": "bound-account",
        "kind": "password",
        "status": "pending",
    }
    monkeypatch.setattr(owner, "_row", lambda *_: attempt)
    owner._attempt(None, row, "attempt", "password")
    attempt[field] = value
    with pytest.raises(LocalOperatorError):
        owner._attempt(None, row, "attempt", "password")


@pytest.mark.parametrize(
    "action,data",
    [
        ("initialize", {}),
        ("prepare_reserve", {}),
        ("password_finish", {}),
        (
            "current_session",
            {"session_hmac": "a" * 64, "sensitive": False, "database_url": "override"},
        ),
        (
            "challenge",
            {"browser_hmac": "b" * 64, "purpose": "login", "prior_session_hmac": "c" * 64},
        ),
        (
            "challenge",
            {"browser_hmac": "b" * 64, "purpose": "sensitive", "prior_session_hmac": None},
        ),
    ],
)
def test_no_installer_actions_connection_overrides_or_partial_completion(action, data):
    with pytest.raises(LocalOperatorError):
        validate_action(action, data)


@pytest.mark.parametrize(
    "fault",
    ["bool-slot", "negative-slot", "outside-slot", "seed-in-recovery", "missing-seed", "bool-kind"],
)
def test_factor_requests_never_mix_recovery_and_totp_material(fault):
    data = dict(
        challenge_id="challenge",
        browser_hmac="b" * 64,
        attempt_id="attempt",
        enrollment_id="enrollment",
        recovery=True,
        matched_slot=0,
        seed_hex=None,
        totp=None,
        seed_hmac=None,
        secret_uid=None,
        session_hmac="c" * 64,
    )
    validate_action("factor_finish", data)
    if fault == "bool-slot":
        data["matched_slot"] = True
    elif fault == "negative-slot":
        data["matched_slot"] = -1
    elif fault == "outside-slot":
        data["matched_slot"] = 10
    elif fault == "seed-in-recovery":
        data["seed_hex"] = "d" * 64
    elif fault == "missing-seed":
        data.update(recovery=False, matched_slot=None)
    else:
        data["recovery"] = 1
    with pytest.raises(LocalOperatorError):
        validate_action("factor_finish", data)


@pytest.mark.parametrize(
    "action,data,result",
    [
        ("password_begin", {}, {"reserved": 1}),
        ("password_begin", {}, {"reserved": False, "attempt_id": "unexpected"}),
        (
            "factor_finish",
            {"recovery": True},
            {
                "accepted": True,
                "authority": "authenticated",
                "expires_at": "2030-01-01T00:00:00+00:00",
            },
        ),
        ("factor_finish", {"recovery": False}, {"accepted": False, "authority": "authenticated"}),
        (
            "current_session",
            {"sensitive": True},
            {
                "operator_id": "operator",
                "revision": 2,
                "authority": "recovery_only",
                "expires_at": "2030-01-01T00:00:00+00:00",
            },
        ),
        (
            "challenge",
            {},
            {
                "challenge_id": "challenge",
                "stage": "password_required",
                "expires_at": "2030-01-01T00:00:00",
            },
        ),
    ],
)
def test_malformed_replies_cannot_select_a_factor_or_return_authority(action, data, result):
    original = copy.deepcopy(result)
    with pytest.raises((ValueError, TypeError)):
        validate_result(action, data, result)
    assert result == original
