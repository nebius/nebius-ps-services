"""Reject an entire malformed or oversized key set before selecting a key."""

import pytest
from fastapi import HTTPException

from ai_support.auth import select_signing_jwk
from ai_support.security import ISSUER_RESPONSE_BYTES, ISSUER_TIMEOUT_SECONDS


def test_declared_metadata_limits():
    assert ISSUER_TIMEOUT_SECONDS == 3
    assert ISSUER_RESPONSE_BYTES == 262144


def test_exact_32_keys_selects_the_one_qualified_signer():
    selected = {"kid": "selected", "kty": "RSA", "use": "sig", "alg": "RS256"}
    keys = [{"kid": str(i), "kty": "RSA"} for i in range(31)] + [selected]
    assert select_signing_jwk({"keys": keys}, "selected") is selected


@pytest.mark.parametrize("keys", [None, {}, "keys", [], [None], ["key"], [1]])
def test_malformed_key_list_is_rejected(keys):
    with pytest.raises(HTTPException) as rejected:
        select_signing_jwk({"keys": keys}, "selected")
    assert rejected.value.status_code == 400


def test_33_keys_rejected_before_even_inspecting_selected_key():
    class UninspectableKey(dict):
        def get(self, *_args):
            pytest.fail("Oversized JWKS reached key selection")

    with pytest.raises(HTTPException) as rejected:
        select_signing_jwk({"keys": [UninspectableKey() for _ in range(33)]}, "selected")
    assert rejected.value.status_code == 400


@pytest.mark.parametrize(
    "keys",
    [
        [{"kid": "selected", "kty": "RSA"}] * 2,
        [{"kid": "selected", "kty": "EC"}],
        [{"kid": "selected", "kty": "RSA", "use": "enc"}],
        [{"kid": "selected", "kty": "RSA", "alg": "HS256"}],
    ],
)
def test_existing_signer_identity_rules_remain(keys):
    with pytest.raises(HTTPException):
        select_signing_jwk({"keys": keys}, "selected")
