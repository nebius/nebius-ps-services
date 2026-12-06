"""Each unsupported-provider boundary rejects before external or identity effects."""

import asyncio
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest
from fastapi import HTTPException
from starlette.datastructures import QueryParams

from ai_support import auth

UNSUPPORTED = [
    {},
    {"provider_kind": "entra"},
    {"provider_kind": "unknown"},
    {"provider_kind": None},
    {"provider_kind": "OIDC"},
    {"provider_kind": 1},
]


@pytest.mark.parametrize("connection", UNSUPPORTED)
def test_login_denies_before_issuer_transaction_or_credential_use(connection, monkeypatch):
    domain = SimpleNamespace(pool=Mock(), secret=object())
    issuer = SimpleNamespace(request=AsyncMock())
    credentials = SimpleNamespace(borrow=Mock())
    authentication = auth.Authentication(domain, issuer, credentials, "https://example.invalid")
    authentication.lookup = Mock(return_value=("tenant", (connection, {}, object())))
    seal = Mock()
    unseal = Mock()
    monkeypatch.setattr(auth, "seal", seal)
    monkeypatch.setattr(auth, "unseal", unseal)
    request = SimpleNamespace(query_params=QueryParams("tenant=tenant&connection_id=provider"))

    with pytest.raises(HTTPException) as rejected:
        asyncio.run(authentication.login(request))

    assert rejected.value.status_code == 503
    issuer.request.assert_not_awaited()
    credentials.borrow.assert_not_called()
    domain.pool.connection.assert_not_called()
    seal.assert_not_called()
    unseal.assert_not_called()


@pytest.mark.parametrize("connection", UNSUPPORTED)
def test_callback_independently_denies_before_credential_or_identity_use(connection, monkeypatch):
    domain = SimpleNamespace(pool=MagicMock(), secret=object())
    db = domain.pool.connection.return_value.__enter__.return_value
    db.execute.side_effect = [
        Mock(fetchone=Mock(return_value=("transaction-envelope",))),
        Mock(fetchone=Mock(return_value=("transaction-envelope", 1))),
        Mock(fetchone=Mock(return_value=(connection, {}, object()))),
    ]
    issuer = SimpleNamespace(request=AsyncMock())
    credentials = SimpleNamespace(borrow=Mock())
    unseal = Mock(side_effect=[{"tenant_id": "tenant"}, {"purpose": "login"}])
    seal = Mock()
    monkeypatch.setattr(auth, "unseal", unseal)
    monkeypatch.setattr(auth, "seal", seal)
    monkeypatch.setattr(auth, "tenant_transaction", lambda *args, **kwargs: nullcontext())
    request = SimpleNamespace(
        query_params=QueryParams("code=unused&state=state-envelope&iss=unused"),
        cookies={auth.TRANSACTION_COOKIE: "browser-binding"},
    )

    with pytest.raises(HTTPException) as rejected:
        asyncio.run(
            auth.Authentication(domain, issuer, credentials, "https://example.invalid").callback(
                request, "provider"
            )
        )

    assert rejected.value.status_code == 503
    issuer.request.assert_not_awaited()
    credentials.borrow.assert_not_called()
    assert [invocation.args for invocation in unseal.call_args_list] == [
        (domain.secret, "state", "state-envelope"),
        (domain.secret, "login-transaction", "transaction-envelope"),
    ]
    seal.assert_not_called()
    assert db.execute.call_count == 3
    assert (
        db.execute.call_args_list[0].args[0].startswith("SELECT payload FROM aep.oidc_transactions")
    )
    assert db.execute.call_args_list[0].args[1] == (auth.digest("state-envelope"), "provider")
    assert db.execute.call_args_list[1].args[0].startswith("DELETE FROM aep.oidc_transactions")
    assert db.execute.call_args_list[2].args[0].startswith("SELECT connection,profile,")
    assert domain.pool.connection.call_count == 2
    assert all(
        not invocation.args and not invocation.kwargs
        for invocation in domain.pool.connection.call_args_list
    )
