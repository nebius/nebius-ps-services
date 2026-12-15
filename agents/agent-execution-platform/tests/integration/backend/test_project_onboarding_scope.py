"""A second browser has project roles only. The provider and all identity inputs are local."""

from contextlib import contextmanager
from uuid import uuid4

import httpx
import pytest
from tests.fixtures.grant_predecessor import advance_to_current
from tests.integration.backend import test_connection_upgrade as upgrade
from tests.integration.backend import test_credential_connections as connections
from tests.integration.backend import test_integration_identities as identities
from tests.integration.backend.test_tenant_agent_authority import evidence

from ai_support.contracts import canonical_json

pytestmark = pytest.mark.local_network
database = upgrade.database

AGENT = "project-agent-administrator"
INTEGRATION = "integration-administrator"
CREDENTIAL = "credential-administrator"


@contextmanager
def project_user(p, roles):
    with httpx.Client(
        base_url=p.origin, verify=p.context, follow_redirects=False, trust_env=False, timeout=10
    ) as browser:
        assert p.login(browser=browser, claims={"sub": uuid4().hex})[0].status_code == 303
        pending = browser.get("/v1/session").json()
        assert pending["access_state"] == "awaiting_assignment"
        user = pending["principal_id"]
        assert user != p.session["principal_id"]
        group = "group-" + uuid4().hex
        # Isolated fixture inputs only. The project owns the group. No tenant
        # role is assigned and the browser never receives the owner's cookie.
        with p.database.connect() as db:
            connections.scoped(db, p)
            db.execute(
                "UPDATE aep.principals SET access_state='active' WHERE tenant_id=%s AND principal_id=%s",
                (p.tenant, user),
            )
            db.execute(
                "INSERT INTO aep.groups VALUES (%s,%s,'Project operators',%s,1)",
                (p.tenant, group, p.project),
            )
            db.execute(
                "INSERT INTO aep.group_memberships VALUES (%s,%s,%s,1)", (p.tenant, group, user)
            )
            for role in roles:
                db.execute(
                    "INSERT INTO aep.role_assignments VALUES (%s,%s,%s,%s,%s,1)",
                    (p.tenant, uuid4().hex, group, role, p.project),
                )
            db.execute(
                "UPDATE aep.tenants SET authorization_revision=authorization_revision+1 WHERE tenant_id=%s",
                (p.tenant,),
            )
        session = browser.get("/v1/session", params={"application_project_id": p.project}).json()
        assert session["principal_id"] == user and session["access_state"] == "active"
        assert session["governance_permissions"] == []
        grants = session["project_permissions"]
        assert grants["application_project_id"] == p.project
        assert "project.agents.manage" in grants["permissions"]
        assert ("project.integrations.manage" in grants["permissions"]) is (INTEGRATION in roles)
        assert ("project.credentials.manage" in grants["permissions"]) is (CREDENTIAL in roles)
        original = p.custody.observations()
        yield browser, session
        assert p.custody.observations() == original


def identity_path(p):
    return p.base.removesuffix("connections") + "integration-identities"


@pytest.mark.parametrize("roles", [(AGENT,), (AGENT, INTEGRATION), (AGENT, CREDENTIAL)])
def test_agent_administration_does_not_substitute_for_connection_categories(database, roles):
    with (
        connections.prepared_connection_protocol(database) as p,
        project_user(p, roles) as (browser, session),
    ):
        advance_to_current(database, 66)
        before = evidence(p)
        for path, payload in [
            (identity_path(p), identities.identity_request(p.project)),
            (p.base, connections.configuration(p)),
        ]:
            result = browser.post(path, json=payload, headers=p.headers(session))
            assert result.status_code == 403
            assert {"location", "idempotency-key-expires-at"}.isdisjoint(result.headers)
        assert evidence(p) == before


def test_project_only_user_binds_own_identity_and_replays_own_receipts(database):
    with (
        connections.prepared_connection_protocol(database) as p,
        project_user(p, (AGENT, INTEGRATION, CREDENTIAL)) as (browser, session),
    ):
        intent = identities.identity_request(p.project)
        identity_headers = p.headers(session)
        registered = browser.post(identity_path(p), json=intent, headers=identity_headers)
        assert registered.status_code == 201
        identity = registered.json()
        request = connections.configuration(p, identity_id=identity["identity_id"])
        headers = p.headers(session)
        result = browser.post(p.base, json=request, headers=headers)
        assert result.status_code == 201
        record = result.json()
        assert record["state"] == "reserved"
        assert record["credential_ref"] is record["approved_configuration_digest"] is None
        assert record["blocking_codes"] == ["configuration_review_required"]
        assert record["application_project_id"] == p.project
        (stored,) = database.observe(
            "SELECT request_bytes,record,identity_id,identity_generation,identity_intent_digest "
            "FROM aep.credential_connections WHERE tenant_id=%s AND application_project_id=%s AND connection_id=%s",
            (p.tenant, p.project, record["connection_id"]),
        )
        assert bytes(stored[0]) == canonical_json(request)
        assert stored[1:] == (
            record,
            identity["identity_id"],
            identity["generation"],
            identity["intent_digest"],
        )
        location = result.headers["location"]
        disconnect = {"expected_generation": 1, "expected_authorization_generation": 1}
        retirement_headers = p.headers(session)
        retired = browser.post(
            location + "/disconnect", json=disconnect, headers=retirement_headers
        )
        assert retired.status_code == 202
        status = retired.headers["location"]
        advance_to_current(database, 66)
        before = evidence(p)
        for url, value, original, keys in (
            (identity_path(p), intent, registered, identity_headers),
            (p.base, request, result, headers),
            (location + "/disconnect", disconnect, retired, retirement_headers),
        ):
            repeated = browser.post(url, json=value, headers=keys)
            assert repeated.status_code == original.status_code
            assert canonical_json(repeated.json()) == canonical_json(original.json())
            assert (
                repeated.headers["idempotency-key-expires-at"]
                == original.headers["idempotency-key-expires-at"]
            )
            assert list(repeated.json()) == list(original.json())
            assert repeated.content == original.content
            assert repeated.headers["location"] == original.headers["location"]
        assert browser.get(status).json() == retired.json()
        assert browser.get(location).json()["state"] == "disconnected"
        assert p.client.get(location).json()["state"] == "disconnected"
        assert p.client.get(status).status_code == 404
        assert evidence(p) == before


def test_foreign_project_and_environment_are_hidden_from_project_metadata(database):
    with connections.prepared_connection_protocol(database) as p:
        created = p.client.post(
            f"/v1/tenants/{p.tenant}/projects",
            json={"display_name": "Independent provider project"},
            headers=p.headers(p.session),
        )
        assert created.status_code == 202
        other = created.json()["application_project_id"]
        assert other != p.project
        for role in (INTEGRATION, CREDENTIAL):
            connections.grant(p, role, project=other)
        private = p.client.post(
            identity_path(p), json=identities.identity_request(other), headers=p.headers(p.session)
        )
        assert private.status_code == 201
        foreign_id = private.json()["identity_id"]
        foreign = connections.create(
            p, connections.configuration(p, application_project_id=other, identity_id=foreign_id)
        )
        assert foreign.status_code == 201

        with project_user(p, (AGENT, INTEGRATION, CREDENTIAL)) as (browser, session):
            own_key = p.headers(session)
            first = browser.post(p.base, json=connections.configuration(p), headers=own_key)
            second = browser.post(
                p.base, json=connections.configuration(p), headers=p.headers(session)
            )
            assert first.status_code == second.status_code == 201
            advance_to_current(database, 66)
            before = evidence(p)
            scope = {
                "application_project_id": p.project,
                "environment_id": "test-environment",
                "limit": 1,
            }
            page = browser.get(p.base, params=scope)
            assert page.status_code == 200
            token = page.json()["next_cursor"]
            assert token
            more = browser.get(p.base, params=scope | {"cursor": token})
            assert more.status_code == 200 and more.json()["next_cursor"] is None
            assert {r["connection_id"] for r in page.json()["items"] + more.json()["items"]} == {
                first.json()["connection_id"],
                second.json()["connection_id"],
            }
            assert (
                browser.get(
                    p.base, params=scope | {"cursor": token, "environment_id": "other"}
                ).status_code
                == 400
            )
            foreign_key = foreign.json()["connection_id"]
            for response in (
                browser.get(private.headers["location"]),
                browser.get(foreign.headers["location"]),
                browser.get(
                    p.base, params=scope | {"application_project_id": other, "cursor": token}
                ),
                browser.get(identity_path(p), params=scope | {"application_project_id": other}),
                browser.post(
                    p.base,
                    json=connections.configuration(
                        p, application_project_id=other, identity_id=foreign_id
                    ),
                    headers=own_key,
                ),
                browser.post(
                    p.base,
                    json=connections.configuration(p, identity_id=foreign_id),
                    headers=p.headers(session),
                ),
                browser.post(
                    p.base,
                    json=connections.configuration(p, environment_id="other"),
                    headers=p.headers(session),
                ),
                browser.post(
                    p.base,
                    json=connections.configuration(
                        p, application_project_id=other, identity_id=foreign_id
                    ),
                    headers=p.headers(session),
                ),
            ):
                assert response.status_code == 404
                assert all(item not in response.text for item in (foreign_id, foreign_key, other))
                assert {"location", "idempotency-key-expires-at"}.isdisjoint(response.headers)
            assert evidence(p) == before


def test_changed_identity_on_used_key_conflicts_before_new_identity_lookup(database):
    with (
        connections.prepared_connection_protocol(database) as p,
        project_user(p, (AGENT, INTEGRATION, CREDENTIAL)) as (browser, session),
    ):
        args = connections.configuration(p)
        headers = p.headers(session)
        accepted = browser.post(p.base, json=args, headers=headers)
        assert accepted.status_code == 201
        advance_to_current(database, 66)
        before = evidence(p)
        changes = [args | {"identity_id": "unregistered"}, args | {"environment_id": "other"}]
        for changed in changes:
            assert browser.post(p.base, json=changed, headers=p.headers(session)).status_code == 404
            conflict = browser.post(p.base, json=changed, headers=headers)
            assert conflict.status_code == 409
            assert accepted.json()["connection_id"] not in conflict.text
            assert {"location", "idempotency-key-expires-at"}.isdisjoint(conflict.headers)
        assert evidence(p) == before

        # Begin a separate refusal trial after fixture permission loss.
        connections.revoke(p, CREDENTIAL)
        before = evidence(p)
        for value in [args, *changes]:
            denied = browser.post(p.base, json=value, headers=headers)
            assert denied.status_code == 403
            assert accepted.json()["connection_id"] not in denied.text
            assert {"location", "idempotency-key-expires-at"}.isdisjoint(denied.headers)
        assert evidence(p) == before
