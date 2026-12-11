"""Ordinary authentication preserves creation metadata while resolving live authority."""

from copy import deepcopy
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from ai_support.domain import Domain


def resolve(created_revision, *, generation="current"):
    metadata = {
        "authorization_revision": created_revision,
        "recovery_generation": generation,
        "sensitive_authentication_proof": None,
    }
    before = deepcopy(metadata)
    row = (
        "person",
        "provider",
        1,
        2,
        "https://issuer.example.invalid",
        "subject",
        datetime.now(UTC) + timedelta(hours=1),
        metadata,
    )
    db = Mock()

    def execute(query, _parameters=()):
        if query.startswith("SELECT principal_id,identity_provider_id"):
            result = (row[0], row[1], row[6], False)
        elif query == "SELECT clock_timestamp()":
            result = (datetime.now(UTC),)
        elif query.startswith("SELECT idle_expires_at"):
            result = (row[6] - timedelta(minutes=30),)
        else:
            result = (*row, False, "active", 1, "provider", row[4], "active")
        return SimpleNamespace(fetchone=lambda: result)

    db.execute.side_effect = execute
    owner = Domain.__new__(Domain)
    owner.recovery = SimpleNamespace(recovery_generation="current")
    try:
        return owner.current_session(db, "tenant", "session")
    finally:
        assert metadata == before


@pytest.mark.parametrize("created_revision", [0, 1, 2])
def test_ordinary_session_resolves_live_authority_without_rewriting_creation(created_revision):
    assert resolve(created_revision).authorization_revision == 2


@pytest.mark.parametrize("created_revision", [None, True, "2", -1, 3])
def test_missing_invalid_or_future_creation_authority_is_denied(created_revision):
    with pytest.raises(HTTPException) as rejected:
        resolve(created_revision)
    assert rejected.value.status_code == 401


def test_recovery_generation_mismatch_still_invalidates_ordinary_session():
    with pytest.raises(HTTPException) as rejected:
        resolve(1, generation="prior")
    assert rejected.value.status_code == 401
