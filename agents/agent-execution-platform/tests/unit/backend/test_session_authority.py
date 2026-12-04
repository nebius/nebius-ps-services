"""Ordinary authentication preserves creation metadata while resolving live authority."""

from contextlib import nullcontext
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from ai_support import domain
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
    db.execute.return_value.fetchone.return_value = row
    owner = SimpleNamespace(recovery=SimpleNamespace(recovery_generation="current"))
    try:
        return Domain.current_session(owner, db, "tenant", "session")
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


@pytest.mark.parametrize("authorization_write", [False, True])
@pytest.mark.parametrize("expiry_stage", ["guard", "second-read", None])
def test_session_expiry_uses_current_time_after_waits(
    monkeypatch, authorization_write, expiry_stage
):
    """SQL/control-flow oracle; this does not qualify PostgreSQL lock behavior."""
    started = datetime(2026, 1, 1, tzinfo=UTC)
    expires = started + timedelta(seconds=1)
    statements = []

    class Database:
        wall = started

        def execute(self, statement, _parameters):
            statements.append(statement)
            if "FROM aep.tenants" in statement:
                if expiry_stage == "guard":
                    self.wall = expires + timedelta(seconds=1)
                return SimpleNamespace(fetchone=lambda: ("tenant",))
            if "FROM aep.sessions" in statement:
                second = statement.startswith("SELECT s.principal_id, ")
                if second and expiry_stage == "second-read":
                    self.wall = expires + timedelta(seconds=1)
                observed = self.wall if "s.expires_at>clock_timestamp()" in statement else started
                row = None
                if observed < expires:
                    row = (
                        ("person", "provider", expires, started, "Person", "active", "Tenant", 2)
                        if second
                        else (
                            "person",
                            "provider",
                            1,
                            2,
                            "https://issuer.example.invalid",
                            "subject",
                            expires,
                            {
                                "authorization_revision": 2,
                                "recovery_generation": "current",
                                "sensitive_authentication_proof": None,
                            },
                        )
                    )
                return SimpleNamespace(fetchone=lambda: row)
            if statement.startswith("SELECT set_config"):
                return None
            if "FROM aep.role_assignments" in statement:
                return SimpleNamespace(fetchall=lambda: [])
            raise AssertionError("Unexpected database effect")

    database = Database()
    owner = Domain(
        SimpleNamespace(connection=lambda: nullcontext(database)),
        Mock(),
        b"fixture",
        {},
        SimpleNamespace(recovery_generation="current"),
    )
    monkeypatch.setattr(domain, "unseal", lambda *_args: {"tenant_id": "tenant"})
    monkeypatch.setattr(domain, "tenant_transaction", lambda *_args, **_kwargs: nullcontext())
    request = SimpleNamespace(cookies={domain.COOKIE: "fixture"})
    reached = []
    if expiry_stage:
        with (
            pytest.raises(HTTPException) as rejected,
            owner.session(request, authorization_write=authorization_write),
        ):
            reached.append(True)
        assert rejected.value.status_code == 401
        assert not reached
        owner.registry.validate.assert_not_called()
        assert not any("role_assignments" in statement for statement in statements)
    else:
        with owner.session(request, authorization_write=authorization_write):
            reached.append(True)
        assert reached == [True]
    assert ("FOR UPDATE" if authorization_write else "FOR SHARE") in statements[0]
    assert all(
        "s.expires_at>clock_timestamp()" in statement
        for statement in statements
        if "FROM aep.sessions" in statement
    )
