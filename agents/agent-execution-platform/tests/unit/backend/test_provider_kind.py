"""Each unsupported-provider boundary rejects before external or identity effects."""

from collections.abc import Coroutine
from contextlib import nullcontext
from types import SimpleNamespace
from typing import Any, Never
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


def reject_before_await(coroutine: Coroutine[Any, Any, object]) -> Never:
    try:
        coroutine.send(None)
        pytest.fail("Unsupported provider coroutine suspended instead of rejecting")
    finally:
        coroutine.close()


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
        reject_before_await(authentication.login(request))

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
        Mock(fetchone=Mock(return_value=("transaction-envelope", 1))),
        Mock(fetchone=Mock(return_value=(connection, {}, object()))),
    ]
    issuer = SimpleNamespace(request=AsyncMock())
    credentials = SimpleNamespace(borrow=Mock())
    unseal = Mock(return_value={"tenant_id": "tenant"})
    seal = Mock()
    monkeypatch.setattr(auth, "unseal", unseal)
    monkeypatch.setattr(auth, "seal", seal)
    monkeypatch.setattr(auth, "tenant_transaction", lambda *args, **kwargs: nullcontext())
    request = SimpleNamespace(
        query_params=QueryParams("code=unused&state=state-envelope&iss=unused"),
        cookies={auth.TRANSACTION_COOKIE: "browser-binding"},
    )

    with pytest.raises(HTTPException) as rejected:
        reject_before_await(
            auth.Authentication(domain, issuer, credentials, "https://example.invalid").callback(
                request, "provider"
            )
        )

    assert rejected.value.status_code == 503
    issuer.request.assert_not_awaited()
    credentials.borrow.assert_not_called()
    unseal.assert_called_once_with(domain.secret, "state", "state-envelope")
    seal.assert_not_called()
    assert db.execute.call_count == 2
    assert db.execute.call_args_list[0].args[0].startswith("DELETE FROM aep.oidc_transactions")
    assert db.execute.call_args_list[1].args[0].startswith("SELECT connection,profile,")
    domain.pool.connection.assert_called_once_with()
