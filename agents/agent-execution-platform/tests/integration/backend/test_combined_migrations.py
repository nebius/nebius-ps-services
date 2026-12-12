"""Combined application migrations 17/18/19/20/22/30/31/32/33 over HTTPS/PostgreSQL.

Identity/bootstrap grants and fixture-ready committed source files are setup.
The product workflow creates an identity intent, reservation and draft proposal, then changes
an actor's nonessential role, refreshes authority and replays the original keys.
No S3 upload, scanner, verification, activation or deployment proof is claimed.
"""

import hashlib
import json
from types import SimpleNamespace

import pytest
from psycopg import sql
from tests.integration import test_tenant_group_membership as membership
from tests.integration.backend import test_integration_identities as identities
from tests.integration.backend import test_workspace_specifications as specifications
from tests.integration.backend.test_cloud_workspaces import protocol as protocol
from tests.integration.backend.test_integration_identities import database as database
from tests.integration.backend.test_workspace_specifications import proposal as proposal
from tests.integration.backend.test_workspace_upload_storage import workspace as workspace

from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.db.migrate import migrate

pytestmark = pytest.mark.local_network
IMMUTABLE_TABLES = (
    "integration_identities",
    "credential_connections",
    "federation_tests",
    "federation_credentials",
    "federation_audit",
    "federation_outbox",
    "model_credentials",
    "model_connections",
    "project_model_configurations",
    "workspace_specifications",
    "cloud_workspaces",
    "workspace_revisions",
    "workspace_uploads",
    "workspace_memberships",
    "workspace_capability_selections",
    "groups",
    "group_memberships",
    "access_audit",
    "access_outbox",
    "commands",
)
OBSERVED_TABLES = (
    *IMMUTABLE_TABLES,
    "role_assignments",
    "principals",
    "tenant_access_audit",
    "tenant_access_outbox",
    "tenant_access_denials",
    "idempotency_requests",
)
IDLE_APPLICATION_TABLES = (
    "workspace_suspensions",
    "case_application_heads",
    "case_transitions",
    "case_projections",
    "case_events",
    "configuration_evidence",
    "project_model_connection_disablements",
)


def idle_application_counts(database_owner):
    # Configuration evidence is deployment-scoped, without a tenant_id column.
    return {
        table: database_owner.observe(
            sql.SQL("SELECT count(*) FROM aep.{}").format(sql.Identifier(table)).as_string()
        )
        for table in IDLE_APPLICATION_TABLES
    }


def snapshot(protocol):
    return {
        table: protocol.database.observe(
            f"SELECT to_jsonb(t) FROM aep.{table} t WHERE tenant_id=%s ORDER BY to_jsonb(t)::text",
            (protocol.tenant,),
        )
        for table in OBSERVED_TABLES
    }


def ledgers(database):
    return {
        domain: database.observe(
            sql.SQL("SELECT version,applied_at FROM {} ORDER BY version")
            .format(sql.Identifier(*binding["migration_ledger"].split(".")))
            .as_string(),
            domain=binding["database_name"],
        )
        for domain, binding in database.bindings.items()
    }


def other_domains(database):
    return {
        domain: (
            database.observe(
                "SELECT to_jsonb(t) FROM aep.domain_records t ORDER BY to_jsonb(t)::text",
                domain=domain,
            ),
            database.observe(
                "SELECT c.relname,c.relrowsecurity,c.relforcerowsecurity,c.relacl "
                "FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
                "WHERE n.nspname='aep' AND c.relkind='r' ORDER BY c.relname",
                domain=domain,
            ),
        )
        for domain in ("knowledge_db", "memory_db")
    }


def refreshed_authority(protocol):
    response = protocol.client.get(
        "/v1/session", params={"application_project_id": protocol.project}
    )
    assert response.status_code == 200
    protocol.session = response.json()
    assert "tenant.access.manage" in protocol.session["governance_permissions"]
    assert {
        "project.integrations.manage",
        "project.credentials.manage",
        "project.workspaces.read",
        "project.specifications.write",
    } <= set(protocol.session["project_permissions"]["permissions"])
    return identities.authority(protocol)[0]


def test_combined_migrations_preserve_identity_and_proposal_across_role_epochs(
    proposal, record_property
):
    protocol = proposal
    record_property("database_owner", protocol.database.owner)
    record_property("database_container", protocol.database.container_id)
    record_property("database_volumes", json.dumps(protocol.database.volume_ids))
    record_property("database_directory", str(protocol.database.directory))
    record_property("api_pid", protocol.server.pid)
    record_property("source_proof", "declared_fixture_ready_files_and_committed_manifest")

    # Declared prerequisite grants precede all criterion-relevant API writes.
    identities.grant(protocol, "integration-administrator")
    identities.grant(protocol, "credential-administrator")
    acting_group = membership.seed_group(
        SimpleNamespace(database=protocol.database, protocol=protocol),
        users=[protocol.person],
        roles=[("tenant-administrator", None)],
    )
    epochs = refreshed_authority(protocol)
    ledger_before = ledgers(protocol.database)
    assert [row[0] for row in ledger_before["application"]] == list(range(1, 63))
    assert all(
        62 not in {version for version, _ in ledger_before[domain]}
        for domain in ("knowledge", "memory")
    )
    assert [v for v, _ in ledger_before["application"] if v in (17, 18, 19)] == [17, 18, 19]
    assert all(
        not {17, 18, 19}.intersection(v for v, _ in ledger_before[domain])
        for domain in ("knowledge", "memory")
    )
    assert [v for v, _ in ledger_before["application"] if v in (20, 22)] == [20, 22]
    assert all(
        not {20, 22}.intersection(v for v, _ in ledger_before[domain])
        for domain in ("knowledge", "memory")
    )
    assert [v for v, _ in ledger_before["application"] if v in (30, 31)] == [30, 31]
    assert all(
        not {30, 31}.intersection(v for v, _ in ledger_before[domain])
        for domain in ("knowledge", "memory")
    )
    assert [v for v, _ in ledger_before["application"] if v == 32] == [32]
    assert all(
        32 not in {v for v, _ in ledger_before[domain]} for domain in ("knowledge", "memory")
    )
    assert [v for v, _ in ledger_before["application"] if v == 33] == [33]
    assert all(
        33 not in {v for v, _ in ledger_before[domain]} for domain in ("knowledge", "memory")
    )
    assert [
        v
        for v, _ in ledger_before["application"]
        if v in (34, 35, 36, 37, 38, 39, 40, 41, 42, 43, 44, 45)
    ] == [
        34,
        35,
        36,
        37,
        38,
        39,
        40,
        41,
        42,
        43,
        44,
        45,
    ]
    assert all(
        not {34, 35, 36, 37, 38, 39, 40, 41, 42, 43, 44, 45}.intersection(
            v for v, _ in ledger_before[domain]
        )
        for domain in ("knowledge", "memory")
    )
    application_idle = idle_application_counts(protocol.database)
    assert application_idle == {table: [(0,)] for table in IDLE_APPLICATION_TABLES}
    unrelated = other_domains(protocol.database)
    idle = snapshot(protocol)
    for table in (
        "federation_tests",
        "federation_credentials",
        "federation_audit",
        "federation_outbox",
        "model_credentials",
        "credential_connections",
    ):
        assert idle[table] == []
    provider_heads = protocol.database.observe(
        "SELECT identity_provider_id,state,revision,candidate_revision,current_test_id "
        "FROM aep.identity_providers WHERE tenant_id=%s ORDER BY identity_provider_id",
        (protocol.tenant,),
    )
    assert provider_heads and all(row[-1] is None for row in provider_heads)
    custody_before = protocol.custody.observations()

    identity_url = f"/v1/tenants/{protocol.tenant}/agent-administration/integration-identities"
    intent = identities.identity_request(protocol.project)
    identity_headers = protocol.headers(protocol.session)
    created_identity = protocol.client.post(identity_url, json=intent, headers=identity_headers)
    assert created_identity.status_code == 201
    identity = created_identity.json()
    ContractRegistry().validate("IntegrationIdentity", identity)
    assert identity["verification_state"] == "unverified" and identity["generation"] == 1
    assert identity["intent_digest"] == hashlib.sha256(canonical_json(intent)).hexdigest()
    assert protocol.database.observe(
        "SELECT record FROM aep.integration_identities WHERE tenant_id=%s",
        (protocol.tenant,),
    ) == [(identity,)]

    connection_url = f"/v1/tenants/{protocol.tenant}/agent-administration/connections"
    connection_intent = {
        "application_project_id": protocol.project,
        "environment_id": intent["environment_id"],
        "target": {"kind": "provider_api", "definition_id": "unresolved-provider"},
        "integration_profile_id": "unresolved-integration",
        "identity_id": identity["identity_id"],
        "authentication_profile_id": "unresolved-authentication",
        "auth_profile": "service_api_key",
        "destination_binding_id": "unresolved-destination",
        "smtp_profile": None,
    }
    connection_headers = protocol.headers(protocol.session)
    created_connection = protocol.client.post(
        connection_url, json=connection_intent, headers=connection_headers
    )
    assert created_connection.status_code == 201
    connection = created_connection.json()
    ContractRegistry().validate("CredentialConnection", connection)
    assert connection["state"] == "reserved"
    assert connection["generation"] == connection["authorization_generation"] == 1
    assert connection["blocking_codes"] == ["configuration_review_required"]
    for field in (
        "credential_ref",
        "credential_generation",
        "approved_configuration_digest",
        "last_verified_at",
        "verified_subject",
        "verified_provider_tenant",
        "workload_identity_binding_id",
        "expires_at",
    ):
        assert connection[field] is None
    assert connection["granted_scopes"] == [] and connection["refresh_supported"] is False
    stored_connection = protocol.database.observe(
        "SELECT request_bytes,request_sha256,record,identity_generation,identity_intent_digest "
        "FROM aep.credential_connections WHERE tenant_id=%s",
        (protocol.tenant,),
    )
    assert len(stored_connection) == 1
    assert bytes(stored_connection[0][0]) == canonical_json(connection_intent)
    assert (
        bytes(stored_connection[0][1]) == hashlib.sha256(canonical_json(connection_intent)).digest()
    )
    assert stored_connection[0][2:] == (connection, 1, identity["intent_digest"])
    for table in ("access_audit", "access_outbox", "idempotency_requests"):
        operation = "operation" if table == "idempotency_requests" else "record->>'operation'"
        assert protocol.database.observe(
            f"SELECT count(*) FROM aep.{table} WHERE tenant_id=%s AND {operation}=%s",
            (protocol.tenant, "tenant_create_connection"),
        ) == [(1,)]

    proposal_headers = protocol.headers(protocol.session)
    created_proposal = specifications.post(protocol, headers=proposal_headers)
    assert created_proposal.status_code == 201
    draft = created_proposal.json()
    semantic = canonical_json(specifications.expected_pins(protocol))
    assert draft["state"] == "draft" and draft["revision"] == 1
    assert draft["blocking_codes"] == ["SPECIFICATION_READINESS_UNASSESSED"]
    assert draft["digest"] == hashlib.sha256(semantic).hexdigest()
    assert specifications.counts(protocol) == [1, 1, 1, 1]
    assert identities.authority(protocol)[0] == epochs
    stable = snapshot(protocol)
    assert len(stable["integration_identities"]) == len(stable["workspace_specifications"]) == 1
    assert stable["commands"] == []

    assignments = f"/v1/tenants/{protocol.tenant}/access/role-assignments"
    grant = {
        "group_id": acting_group,
        "role_id": "project-viewer",
        "scope": {"kind": "project", "application_project_id": protocol.project},
    }
    assignment_id = None
    for step in (1, 2):
        if step == 1:
            response = protocol.client.post(
                assignments, json=grant, headers=protocol.headers(protocol.session)
            )
        else:
            response = protocol.client.post(
                assignments + "/" + assignment_id + "/revoke",
                json={"expected_revision": 1},
                headers=protocol.headers(protocol.session),
            )
        assert response.status_code == 200
        if step == 1:
            assignment_id = response.json()["assignment_id"]
        else:
            assert response.json()["resource_id"] == assignment_id
        current = refreshed_authority(protocol)
        assert current[:2] == (epochs[0] + step, epochs[1] + step)
        assert protocol.session["authorization_revision"] == current[0]
        assert current[2] == {
            **epochs[2],
            "authorization_revision": epochs[2]["authorization_revision"] + step,
        }
        assert (
            protocol.session["project_permissions"]["authorization_revision"]
            == current[2]["authorization_revision"]
        )
        changed = snapshot(protocol)
        assert all(changed[table] == stable[table] for table in IMMUTABLE_TABLES)
        assert len(changed["tenant_access_audit"]) == len(stable["tenant_access_audit"]) + step
        assert len(changed["tenant_access_outbox"]) == len(stable["tenant_access_outbox"]) + step
        assert (
            len(changed["tenant_access_denials"]) == len(stable["tenant_access_denials"]) + step - 1
        )
        assert len(changed["idempotency_requests"]) == len(stable["idempotency_requests"]) + step

        # Refresh transport authority, retaining each original exact body and key.
        replay_identity = protocol.client.post(
            identity_url,
            json=intent,
            headers=protocol.headers(protocol.session, identity_headers["Idempotency-Key"]),
        )
        replay_proposal = specifications.post(
            protocol,
            headers=protocol.headers(protocol.session, proposal_headers["Idempotency-Key"]),
        )
        replay_connection = protocol.client.post(
            connection_url,
            json=connection_intent,
            headers=protocol.headers(protocol.session, connection_headers["Idempotency-Key"]),
        )
        for first, replay in (
            (created_identity, replay_identity),
            (created_proposal, replay_proposal),
            (created_connection, replay_connection),
        ):
            assert replay.status_code == 201 and replay.json() == first.json()
            assert replay.headers["Location"] == first.headers["Location"]
            assert (
                replay.headers["Idempotency-Key-Expires-At"]
                == first.headers["Idempotency-Key-Expires-At"]
            )
        assert protocol.client.get(created_identity.headers["Location"]).json() == identity
        assert protocol.client.get(created_connection.headers["Location"]).json() == connection
        connection_page = protocol.client.get(
            connection_url,
            params={
                "application_project_id": protocol.project,
                "environment_id": intent["environment_id"],
            },
        )
        assert connection_page.status_code == 200
        ContractRegistry().validate("CredentialConnectionPage", connection_page.json())
        assert connection_page.json()["items"] == [connection]
        assert connection_page.json()["next_cursor"] is None
        assert protocol.client.get(protocol.specifications).json() == {
            "items": [draft],
            "next_cursor": None,
        }
        assert snapshot(protocol) == changed and identities.authority(protocol)[0] == current
        assert idle_application_counts(protocol.database) == application_idle

    final = snapshot(protocol)
    assert final["role_assignments"] == stable["role_assignments"]
    assert protocol.database.observe(
        "SELECT record,semantic_content FROM aep.workspace_specifications WHERE tenant_id=%s",
        (protocol.tenant,),
    ) == [(draft, semantic)]
    workspace = protocol.client.get(protocol.base + "/" + protocol.workspace).json()
    assert workspace["head_revision_id"] == protocol.source["revision_id"]
    assert workspace["accepted_specification_head"] is None
    migrate(protocol.database.migration_urls, protocol.database.bindings)
    assert ledgers(protocol.database) == ledger_before
    assert other_domains(protocol.database) == unrelated
    assert idle_application_counts(protocol.database) == application_idle
    assert snapshot(protocol) == final and identities.authority(protocol)[0] == current
    assert (
        protocol.database.observe(
            "SELECT identity_provider_id,state,revision,candidate_revision,current_test_id "
            "FROM aep.identity_providers WHERE tenant_id=%s ORDER BY identity_provider_id",
            (protocol.tenant,),
        )
        == provider_heads
    )
    for table in (
        "federation_tests",
        "federation_credentials",
        "federation_audit",
        "federation_outbox",
        "model_credentials",
        "model_connections",
        "project_model_configurations",
    ):
        assert final[table] == idle[table]
    assert protocol.custody.observations() == custody_before
