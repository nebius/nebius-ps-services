"""Signed OIDC through the loopback HTTPS issuer and the registered PostgreSQL schema."""

import json
import time
from datetime import UTC, datetime, timedelta
from typing import NamedTuple
from urllib.parse import parse_qs, urlsplit

import pytest
from tests.integration.backend import test_federation_testing as issuer

pytestmark = pytest.mark.local_network
database = issuer.database


@pytest.fixture
def protocol(database, monkeypatch):
    issuer.configure_tls_issuer(monkeypatch)
    with issuer.fixture.ProtocolFixture(database) as p:
        yield p


class Authorization:
    """Observe only the requested freshness, leaving the redirect unchanged."""

    def __init__(self, client, sensitive):
        self.client = client
        self.sensitive = sensitive

    def get(self, path, *, params):
        assert path == "/auth/login"
        if self.sensitive:
            params = {**params, "purpose": "sensitive_reauthentication"}
        response = self.client.get(path, params=params)
        assert response.status_code == 303
        query = parse_qs(urlsplit(response.headers["location"]).query, keep_blank_values=True)
        assert query["max_age"] == ["0" if self.sensitive else "3600"]
        return response


def sign_in(p, *, sensitive=False, **kwargs):
    response, _ = p.login(
        browser=Authorization(p.client, sensitive), callback_browser=p.client, **kwargs
    )
    return response.status_code


class Lease(NamedTuple):
    validated_at: datetime
    expires_at: datetime
    revoked: bool
    metadata: dict
    purpose: str
    token_expiry: datetime
    lease_expiry: datetime
    lease_start: datetime
    wire_digest: str
    idle_expiry: datetime


def leases(p):
    rows = p.database.observe(
        "SELECT s.validated_at,s.expires_at,s.revoked,s.authentication_metadata,"
        "l.source_purpose,l.original_id_token_expires_at,l.expires_at,l.validated_at,"
        "l.wire_sha256,a.idle_expires_at "
        "FROM aep.sessions s LEFT JOIN aep.human_identity_leases l "
        "ON (l.tenant_id,l.source_session_hash)=(s.tenant_id,s.session_hash) "
        "LEFT JOIN aep.session_activity a ON (a.tenant_id,a.session_hash)=(s.tenant_id,s.session_hash) "
        "WHERE s.tenant_id=%s ORDER BY s.validated_at",
        (p.tenant,),
    )
    return [Lease(*row) for row in rows]


def session(p):
    response = p.client.get("/v1/session")
    assert response.status_code == 200
    value = response.json()
    assert value["authentication_method"] == "oidc"
    assert not {"sensitive_authentication_proof", "amr", "acr", "auth_time", "mfa"} & value.keys()
    return value


@pytest.mark.parametrize("duration", [7200, 600])
def test_login_uses_earlier_of_signed_expiry_and_one_hour(protocol, duration):
    p = protocol
    exp = int(time.time()) + duration
    assert sign_in(p, claims={"exp": exp, "amr": ["mfa"]}) == 303
    (record,) = leases(p)
    start, end, revoked, metadata, purpose, signed, lease_end, validated, digest, idle = record
    assert purpose == "login" and start == validated and revoked is False
    assert signed == datetime.fromtimestamp(exp, UTC)
    assert end == lease_end == min(start + timedelta(hours=1), signed)
    assert idle == min(start + timedelta(minutes=30), end)
    assert digest and metadata["sensitive_authentication_proof"] is None
    value = session(p)
    assert datetime.fromisoformat(value["identity_validated_at"]) == start
    assert value["reauthentication_due_at"] == value["expires_at"] == end.isoformat()
    (after,) = leases(p)
    assert after._replace(idle_expiry=idle) == record
    assert idle <= after.idle_expiry <= end


@pytest.mark.parametrize("offset,duration", [(-25, 900), (20, 900), (0, 120)])
def test_renewal_proof_has_three_independent_ceilings(protocol, offset, duration):
    p = protocol
    assert sign_in(p) == 303
    original = session(p)
    now = int(time.time())
    claims = {"auth_time": now + offset, "exp": now + duration}
    assert sign_in(p, sensitive=True, claims=claims) == 303
    old, new = leases(p)
    assert old.revoked is True and old.metadata["sensitive_authentication_proof"] is None
    assert new.revoked is False and new.purpose == "sensitive_reauthentication"
    assert (
        new.token_expiry
        == datetime.fromtimestamp(claims["exp"], UTC)
        == new.lease_expiry
        == new.expires_at
    )
    assert old.wire_digest != new.wire_digest
    proof = new.metadata["sensitive_authentication_proof"]
    assert proof["evidence_kind"] == "oidc_auth_time"
    authenticated = datetime.fromtimestamp(claims["auth_time"], UTC)
    assert datetime.fromisoformat(proof["authenticated_at"]) == authenticated
    verified = datetime.fromisoformat(proof["verified_at"])
    assert verified == new.validated_at == new.lease_start
    window = timedelta(minutes=5)
    assert datetime.fromisoformat(proof["expires_at"]) == min(
        authenticated + window, verified + window, new.expires_at
    )
    successor = session(p)
    assert original["principal_id"] == successor["principal_id"]
    assert original["csrf_token"] != successor["csrf_token"]


def events(p):
    return json.loads((p.directory / "tls-issuer-events.json").read_text())


def denied_exchange(p, failure, *, sensitive):
    start = len(events(p))
    assert sign_in(p, sensitive=sensitive) == 400
    after = events(p)
    # Login and callback independently validate discovery before exchange.
    discovery = ["GET", "/.well-known/openid-configuration", "https"]
    assert after[start:] == [discovery, discovery, ["POST", "/token", "https"]]
    assert (p.directory / f"token-refusal-{len(after) - 1}").read_text() == failure


@pytest.mark.parametrize("failure", ["unavailable", "disabled"])
def test_issuer_refusal_never_extends_a_live_session(protocol, failure):
    p = protocol
    expiry = int(time.time()) + 15
    assert sign_in(p, claims={"exp": expiry}) == 303
    original = session(p)
    (record,) = leases(p)
    cookie = p.client.cookies.get(issuer.COOKIE)
    assert cookie
    ceiling = datetime.fromtimestamp(expiry, UTC)
    assert (
        record.expires_at
        == record.token_expiry
        == record.lease_expiry
        == record.idle_expiry
        == ceiling
    )
    # Only the fixture issuer changes. No SQL clock, cookie or product state edits.
    issuer.fixture.protected_file(p.directory / ("token-" + failure), b"")
    denied_exchange(p, failure, sensitive=True)
    assert leases(p) == [record]
    assert session(p) == original
    assert leases(p) == [record]
    # Bound the wait, then observe both local expiry and the issuer refusing
    # another ordinary authorization. An upstream change is not a local logout.
    remaining = expiry - time.time()
    assert 0 < remaining <= 15
    time.sleep(remaining + 0.25)
    replay = {"Cookie": f"{issuer.COOKIE}={cookie}"}
    assert p.client.get("/v1/session", headers=replay).status_code == 401
    denied_exchange(p, failure, sensitive=False)
    assert p.client.get("/v1/session").status_code == 401
    assert leases(p) == [record]


def authority_counts(p):
    tables = (
        "principals",
        "role_assignments",
        "human_identity_leases",
        "human_lease_audit",
        "human_lease_outbox",
    )
    return tuple(
        p.database.observe(f"SELECT count(*) FROM aep.{table} WHERE tenant_id=%s", (p.tenant,))[0][
            0
        ]
        for table in tables
    )


def test_invalid_signed_facts_cannot_rotate_or_grant_sensitive_access(protocol):
    p = protocol
    assert sign_in(p) == 303
    original = session(p)
    before = leases(p)
    counts = authority_counts(p)
    assert counts[-3:] == (1, 1, 1)
    now = int(time.time())
    for changes in (
        {"claims": {"auth_time": None, "amr": ["mfa"]}},
        {"claims": {"auth_time": True}},
        {"claims": {"auth_time": str(now)}},
        {"claims": {"auth_time": now - 90}},
        {"claims": {"auth_time": now + 180}},
        {"claims": {"sub": "another-account"}},
        {"corrupt_signature": True},
        {"signed": False},
    ):
        assert sign_in(p, sensitive=True, **changes) == 400
        assert leases(p) == before and authority_counts(p) == counts
        assert session(p) == original
    # A new validated transaction is still allowed for the exact identity.
    assert sign_in(p, sensitive=True) == 303
    assert authority_counts(p) == (*counts[:2], 2, 2, 2)
    assert sign_in(p, sensitive=True) == 303
    first, predecessor, current = leases(p)
    assert first.revoked and predecessor.revoked and not current.revoked
    assert predecessor.metadata["sensitive_authentication_proof"] is None
    assert current.metadata["sensitive_authentication_proof"]["evidence_kind"] == "oidc_auth_time"
    assert authority_counts(p) == (*counts[:2], 3, 3, 3)
