"""Tenant governance alone cannot read, mutate or replay project credentials."""

from hashlib import sha256
from types import SimpleNamespace

import pytest
from tests.fixtures.grant_predecessor import advance_to_current
from tests.integration import test_human_identity_leases as identities
from tests.integration.backend import test_connection_disconnection as retirement
from tests.integration.backend import test_connection_upgrade as upgrade
from tests.integration.backend import test_credential_connections as connections
from tests.unit.test_configuration_change_intent import declared_documents, inputs_for

from ai_support.contracts import canonical_json, strict_json
from ai_support.db.transaction import tenant_transaction
from ai_support.domain import COOKIE
from ai_support.project_change_permissions import ChangePins, check_project_change
from ai_support.security import digest

pytestmark = pytest.mark.local_network
database = upgrade.database


def evidence(p):
    return upgrade.retained(p), retirement.snapshot(p)


def session(p):
    response = p.client.get("/v1/session", params={"application_project_id": p.project})
    assert response.status_code == 200
    return response.json()


@pytest.mark.parametrize("keep_read", [False, True])
def test_governance_cannot_recover_project_authority_through_replay_or_status(database, keep_read):
    with connections.prepared_connection_protocol(database) as p:
        create_headers = p.headers(p.session)
        created = connections.create(p, headers=create_headers)
        assert created.status_code == 201
        record = created.json()
        disconnect_headers = p.headers(p.session)
        retired = retirement.disconnect(p, record, disconnect_headers)
        assert retired.status_code == 202
        location = created.headers["location"]
        operation = retired.headers["location"]
        identity = (
            p.base.removesuffix("connections")
            + "integration-identities/"
            + p.identity["identity_id"]
        )
        assert p.client.get(operation).json() == retired.json()
        assert p.client.get(location).json()["state"] == "disconnected"
        assert p.client.get(identity).json() == p.identity

        # End predecessor setup. Assign just the declared tenant role and
        # remove project categories before the denial trial. The owner role,
        # database grants, existing receipts and protected data are unchanged.
        with database.connect() as db:
            connections.scoped(db, p)
            db.execute(
                "INSERT INTO aep.role_assignments VALUES (%s,'tenant-agent',%s,'agent-administrator',NULL,1)",
                (p.tenant, p.group),
            )
        connections.revoke(p, "credential-administrator")
        if not keep_read:
            connections.revoke(p, "integration-administrator")
        advance_to_current(database, 66)
        current = session(p)
        assert "tenant.agent.manage" in current["governance_permissions"]
        permissions = current["project_permissions"]["permissions"]
        assert "project.credentials.manage" not in permissions
        assert ("project.integrations.read" in permissions) is keep_read
        assert current["principal_id"] == p.session["principal_id"]
        before = evidence(p)
        for denied in (
            connections.create(p, headers=create_headers),
            connections.create(p),
            retirement.disconnect(p, record, disconnect_headers),
            retirement.disconnect(p, record),
            p.client.get(operation),
        ):
            assert denied.status_code == 403
            assert {"location", "idempotency-key-expires-at"}.isdisjoint(denied.headers)
            assert record["connection_id"] not in denied.text
        detail = p.client.get(location)
        listing = connections.listing(p)
        bound = p.client.get(identity)
        if keep_read:
            assert detail.status_code == listing.status_code == bound.status_code == 200
            assert detail.json()["state"] == "disconnected"
            assert listing.json()["items"] == [detail.json()]
            assert bound.json() == p.identity
        else:
            assert detail.status_code == listing.status_code == bound.status_code == 403
        assert evidence(p) == before


def test_current_project_grants_control_a_supplied_change_across_upgrade(database):
    # Only the session and permissions come from the running API and database.
    # The example project projections do not constitute stored signed reviews.
    documents = inputs_for(*declared_documents())
    environment = documents["scope"][2]
    with connections.prepared_connection_protocol(database, environment_id=environment) as p:
        owner = identities.data_owner(SimpleNamespace(protocol=p, database=database))
        actor_id = p.session["principal_id"]
        session_hash = digest(p.client.cookies.get(COOKIE))
        intent = strict_json(documents["raw_intent"])
        intent["application_project_id"] = p.project
        selection = intent["selection"]
        selection["integration_profiles"][1]["connection_id"] = "second-connection"
        base = canonical_json(intent)
        selection["integration_profiles"][0]["deadline_seconds"] += 1
        timing = canonical_json(intent)
        selection["service_bindings"][-1]["endpoint"] = "https://changed.example.invalid"
        destination = canonical_json(intent)

        def compare(candidate, expected):
            with (
                database.connect(runtime=True) as db,
                tenant_transaction(
                    db, tenant_id=p.tenant, principal_id=actor_id, application_project_id=p.project
                ),
            ):
                current = owner.current_project_authority(
                    db, p.tenant, session_hash, p.project, content=True
                )
                pins = ChangePins(
                    scope=(p.tenant, p.project, environment),
                    predecessor_sha256=sha256(base).hexdigest(),
                    candidate_sha256=sha256(candidate).hexdigest(),
                    actor_id=actor_id,
                    tenant_revision=current.tenant_authorization_revision,
                    project_revision=current.project_authorization_revision,
                    principal_revision=current.current_session.authorization_revision,
                    recovery_generation=current.current_session.recovery_generation,
                )
                args = dict(
                    predecessor=base,
                    candidate=candidate,
                    pins=pins,
                    current=current,
                    now=db.execute("SELECT clock_timestamp()").fetchone()[0],
                )
                if expected:
                    assert check_project_change(**args) == expected
                else:
                    assert "project.credentials.manage" not in current.project_permissions
                    with pytest.raises(ValueError, match="^Project change denied$"):
                        check_project_change(**args)

        manage = {"project.integrations.manage"}
        both = manage | {"project.credentials.manage"}
        before = evidence(p)
        compare(timing, manage)
        compare(destination, both)
        assert evidence(p) == before
        advance_to_current(database, 66)
        compare(destination, both)
        assert evidence(p) == before

        # New trial after fixture role loss. Use fresh revision pins throughout.
        connections.revoke(p, "credential-administrator")
        before = evidence(p)
        compare(timing, manage)
        compare(destination, None)
        assert evidence(p) == before
