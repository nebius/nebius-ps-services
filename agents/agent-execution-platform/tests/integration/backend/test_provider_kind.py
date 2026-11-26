"""Real auth boundaries reject unsupported configuration without identity effects."""

import importlib.util
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from psycopg.types.json import Jsonb

pytestmark = pytest.mark.local_network
FIXTURE_PATH = Path(__file__).resolve().parents[2] / "fixtures" / "foundation.py"
spec = importlib.util.spec_from_file_location("provider_kind_fixture", FIXTURE_PATH)
assert spec is not None and spec.loader is not None
fixture_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture_module)


@pytest.fixture(scope="module")
def database():
    with fixture_module.DatabaseFixture() as result:
        yield result


@pytest.fixture
def protocol(database):
    with fixture_module.ProtocolFixture(database) as result:
        yield result


def set_kind(protocol, kind):
    # Owner-side fixture setup deliberately supplies unsupported or incomplete
    # stored configuration. It is not evidence for a configuration-write API.
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id', %s, true)", (protocol.tenant,))
        row = db.execute(
            "SELECT connection FROM aep.identity_providers WHERE identity_provider_id=%s",
            (protocol.provider,),
        ).fetchone()
        assert row is not None
        connection = row[0]
        if kind is None:
            del connection["provider_kind"]
        else:
            connection["provider_kind"] = kind
        db.execute(
            "UPDATE aep.identity_providers SET connection=%s WHERE identity_provider_id=%s",
            (Jsonb(connection), protocol.provider),
        )


def count(protocol, table):
    assert table in {"principals", "sessions", "oidc_transactions"}
    return protocol.database.observe(
        "SELECT count(*) FROM aep." + table + " WHERE tenant_id=%s", (protocol.tenant,)
    )[0][0]


def identity_counts(protocol):
    return count(protocol, "principals"), count(protocol, "sessions")


@pytest.mark.parametrize("kind", ["entra", "unknown", None])
def test_login_rejects_unsupported_provider_without_transaction_or_identity(protocol, kind):
    set_kind(protocol, kind)
    before = identity_counts(protocol)

    response = protocol.client.get(
        "/auth/login", params={"tenant": protocol.slug, "connection_id": protocol.provider}
    )

    assert response.status_code == 503
    assert identity_counts(protocol) == before
    assert count(protocol, "oidc_transactions") == 0
    assert not (protocol.directory / "token-request-observed").exists()
    assert protocol.client.get("/v1/session").status_code == 401


@pytest.mark.parametrize("kind", ["entra", "unknown", None])
def test_callback_rechecks_kind_and_consumes_transaction_without_identity(protocol, kind):
    redirect = protocol.client.get(
        "/auth/login", params={"tenant": protocol.slug, "connection_id": protocol.provider}
    )
    assert redirect.status_code == 303
    query = parse_qs(urlparse(redirect.headers["location"]).query, strict_parsing=True)
    assert count(protocol, "oidc_transactions") == 1
    # A valid product-created login transaction precedes this declared fixture
    # mutation, independently exercising callback rather than login rejection.
    set_kind(protocol, kind)
    before = identity_counts(protocol)
    callback = {"state": query["state"][0], "code": "unused", "iss": protocol.issuer}
    path = "/auth/callback/" + protocol.provider

    response = protocol.client.get(path, params=callback)

    assert response.status_code == 503
    assert identity_counts(protocol) == before
    assert count(protocol, "oidc_transactions") == 0
    assert not (protocol.directory / "token-request-observed").exists()
    assert protocol.client.get("/v1/session").status_code == 401
    assert protocol.client.get(path, params=callback).status_code == 400
    assert identity_counts(protocol) == before
    assert not (protocol.directory / "token-request-observed").exists()


def test_exact_oidc_retains_signed_login_and_single_use_callback(protocol):
    before = identity_counts(protocol)

    response, callback = protocol.login()

    assert response.status_code == 303
    assert (protocol.directory / "token-request-observed").read_bytes() == b"observed"
    assert count(protocol, "oidc_transactions") == 0
    assert identity_counts(protocol) == (before[0], before[1] + 1)
    assert protocol.client.get("/v1/session").status_code == 200
    assert (
        protocol.client.get("/auth/callback/" + protocol.provider, params=callback).status_code
        == 400
    )
    assert identity_counts(protocol) == (before[0], before[1] + 1)
