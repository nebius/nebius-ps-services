"""Real HTTPS/PG idle boundaries; controlled age is a declared fixture input."""

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from types import SimpleNamespace

import pytest
from tests.integration.backend.test_credential_connections import (
    ObservedProtocol,
    observe_owned,
)
from tests.integration.backend.test_credential_connections import (
    database as database,
)
from tests.integration.backend.test_session_revocation import waiting_pid
from tests.integration.test_user_session_revocation import second_owner

from ai_support.domain import COOKIE

pytestmark = pytest.mark.local_network


@pytest.fixture
def protocol(database):
    with ObservedProtocol(database) as result:
        observe_owned("api-started", pid=result.server.pid, directory=str(result.directory))
        assert result.login(claims={"exp": int(time.time()) + 7200})[0].status_code == 303
        yield result


def scoped(db, protocol):
    db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))


def test_session_without_idle_evidence_requires_new_login(protocol):
    # Declare a historical session with no activity evidence. The baseline has
    # no activity table; the new schema must not turn absence into fresh activity.
    with protocol.database.connect() as db:
        scoped(db, protocol)
        if db.execute("SELECT to_regclass('aep.session_activity')").fetchone()[0]:
            db.execute("DELETE FROM aep.session_activity WHERE tenant_id=%s", (protocol.tenant,))
        db.execute(
            "UPDATE aep.sessions SET validated_at=clock_timestamp()-interval '31 minutes' "
            "WHERE tenant_id=%s",
            (protocol.tenant,),
        )
    response = protocol.client.get("/v1/session")
    assert response.status_code == 401


def observations(protocol):
    return protocol.database.observe(
        "SELECT s.validated_at,s.expires_at,s.revoked,s.authentication_metadata,a.idle_expires_at "
        "FROM aep.sessions s JOIN aep.session_activity a USING (tenant_id,session_hash) "
        "WHERE s.tenant_id=%s ORDER BY s.session_hash",
        (protocol.tenant,),
    )


def age_activity(protocol, seconds):
    with protocol.database.connect() as db:
        scoped(db, protocol)
        db.execute(
            "UPDATE aep.session_activity SET idle_expires_at=clock_timestamp()+(%s*interval '1 second') "
            "WHERE tenant_id=%s",
            (seconds, protocol.tenant),
        )


def test_login_initializes_thirty_minutes_without_changing_identity_lease(protocol):
    row = observations(protocol)[0]
    assert row[4] == min(row[1], row[0] + timedelta(minutes=30))
    assert row[4] < row[1]


def test_authenticated_activity_advances_idle_only(protocol):
    age_activity(protocol, 60)
    before = observations(protocol)[0]
    assert protocol.client.get("/v1/session").status_code == 200
    after = observations(protocol)[0]
    assert before[:4] == after[:4]
    assert after[4] > before[4]
    assert after[4] <= after[1]


def test_expired_idle_cannot_be_revived_by_browser_activity(protocol):
    age_activity(protocol, -1)
    before = observations(protocol)
    assert protocol.client.get("/v1/session").status_code == 401
    assert protocol.client.get("/v1/session").status_code == 401
    assert observations(protocol) == before


def test_stream_request_does_not_count_as_activity(protocol):
    age_activity(protocol, 60)
    before = observations(protocol)
    # Content negotiation is a conservative exclusion, not an SSE-runtime claim.
    assert (
        protocol.client.get("/v1/session", headers={"Accept": "text/event-stream"}).status_code
        == 200
    )
    assert observations(protocol) == before


def test_activity_expiring_during_idle_lock_wait_cannot_be_revived(protocol):
    age_activity(protocol, 1)
    before = observations(protocol)
    with ThreadPoolExecutor(max_workers=1) as workers:
        with protocol.database.connect() as blocker:
            scoped(blocker, protocol)
            blocker.execute(
                "SELECT session_hash FROM aep.session_activity WHERE tenant_id=%s FOR UPDATE",
                (protocol.tenant,),
            )
            pending = workers.submit(protocol.client.get, "/v1/session")
            try:
                assert waiting_pid(protocol.database, blocker.info.backend_pid, future=pending)
                time.sleep(1.2)
            finally:
                blocker.rollback()
        assert pending.result(timeout=5).status_code == 401
    assert observations(protocol) == before


def test_expired_idle_is_shared_across_api_replicas(protocol):
    with second_owner(SimpleNamespace(protocol=protocol), protocol.client.cookies) as second:
        age_activity(protocol, -1)
        before = observations(protocol)
        assert second.get("/v1/session").status_code == 401
        assert protocol.client.get("/v1/session").status_code == 401
        assert observations(protocol) == before


def test_logout_is_committed_before_replica_rejection(protocol):
    session = protocol.client.get("/v1/session")
    assert session.status_code == 200
    with second_owner(SimpleNamespace(protocol=protocol), protocol.client.cookies) as second:
        assert observations(protocol)[0][2] is False
        response = protocol.client.post("/auth/logout", headers=protocol.headers(session.json()))
        assert response.status_code == 303
        committed = protocol.database.observe(
            "SELECT revoked FROM aep.sessions WHERE tenant_id=%s", (protocol.tenant,)
        )
        assert committed == [(True,)]
        denied = second.get("/v1/session")
        assert COOKIE + "=" in denied.request.headers.get("cookie", "")
        assert denied.status_code == 401


def test_unimplemented_route_cannot_renew_activity(protocol):
    age_activity(protocol, 60)
    before = observations(protocol)
    assert protocol.client.get("/v1/not-an-operation").status_code == 503
    assert observations(protocol) == before
