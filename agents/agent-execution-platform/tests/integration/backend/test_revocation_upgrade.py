"""Historical HTTPS revocation, current replay and refusal across two API owners."""

import httpx
import pytest
from tests.fixtures.grant_predecessor import advance_to_current
from tests.integration import test_user_session_revocation as sessions
from tests.integration.backend.test_resource_control_migration import original_database
from tests.integration.test_tenant_group_membership import world as world

from ai_support.domain import COOKIE

pytestmark = pytest.mark.local_network


@pytest.fixture
def database():
    # Use the original project and tenant-admin setup before the M67 guard.
    # This trial cannot establish current project or admin provisioning.
    historical = original_database(maximum=66)
    try:
        yield historical
    finally:
        historical.close()


def floor(world, user):
    return world.database.observe(
        "SELECT minimum_authorization_revision,source_event_id,tenant_authorization_revision "
        "FROM aep.human_lease_revocation_floors WHERE tenant_id=%s AND user_id=%s",
        (world.protocol.tenant, user),
    )


def test_revoked_sessions_stay_denied_on_both_owners_across_upgrade(world):
    client, user = world.login_pending()
    state, revision = sessions.principal(world, user)
    headers = world.headers(project=False)
    with sessions.second_owner(world, client.cookies) as replica:
        assert sessions.current_user(world, replica) == user
        original = sessions.result(sessions.revoke(world, user, revision, headers=headers))
        assert original["resource_id"] == user and original["revision"] == revision + 1
        assert sessions.principal(world, user) == (state, revision + 1)
        committed = sessions.snapshot(world)
        ((denial,),) = committed["tenant_access_denials"]
        expected = [(revision + 1, denial["event_id"], original["authorization_revision"])]
        assert floor(world, user) == expected
        stale = httpx.Cookies(client.cookies)
        assert COOKIE in stale
        for upgraded in (False, True):
            if upgraded:
                advance_to_current(world.database, 66)
            for owner in (client, replica):
                owner.cookies.update(stale)
                response = owner.get("/v1/session")
                assert COOKIE + "=" in response.request.headers.get("cookie", "")
                assert response.status_code == 401
            replay = sessions.revoke(world, user, revision, headers=headers)
            assert sessions.result(replay) == original
            assert sessions.snapshot(world) == committed
            assert floor(world, user) == expected


def test_refused_current_revocation_does_not_publish_a_denial(world):
    client, user = world.login_pending()
    advance_to_current(world.database, 66)
    revision = sessions.principal(world, user)[1]
    headers = world.headers(project=False)
    with sessions.second_owner(world, client.cookies) as replica:
        before = sessions.snapshot(world), floor(world, user)
        for _ in range(2):
            response = sessions.revoke(world, user, revision, headers=headers)
            assert response.status_code == 503
            assert response.json()["code"] == "dependency_unavailable"
            assert (sessions.snapshot(world), floor(world, user)) == before
            assert sessions.current_user(world, client) == user
            assert sessions.current_user(world, replica) == user
