"""Scoped migration logins explicitly assume their non-login domain owner."""

from __future__ import annotations

import psycopg
from psycopg import sql

from ai_support.access.assignment_migration import migrate_tenant_assignments
from ai_support.access.audience_migration import migrate_case_audiences
from ai_support.access.catalog_migration import migrate_tenant_catalog
from ai_support.access.migration import migrate_access
from ai_support.access.role_migration import migrate_custom_roles
from ai_support.access.tenant_migration import migrate_tenant_access
from ai_support.access.user_session_migration import migrate_user_sessions
from ai_support.agents.migration import migrate_agents
from ai_support.agents.tool_setup_migration import migrate_agent_tool_setup
from ai_support.cases.application_migration import migrate_case_application
from ai_support.cases.cancellation_migration import migrate_case_cancellation
from ai_support.cases.message_application_migration import migrate_case_message_application
from ai_support.cases.message_migration import migrate_case_messages
from ai_support.cases.migration import migrate_cases
from ai_support.cloud_workspaces.lifecycle_migration import migrate_workspace_lifecycle
from ai_support.cloud_workspaces.migration import migrate_cloud_workspaces
from ai_support.cloud_workspaces.retained_lifecycle_migration import (
    migrate_retained_workspace_lifecycle,
)
from ai_support.cloud_workspaces.specification_migration import migrate_workspace_specifications
from ai_support.cloud_workspaces.specification_readiness_migration import (
    migrate_specification_readiness,
)
from ai_support.cloud_workspaces.upload_migration import migrate_workspace_uploads
from ai_support.credential_connections.disconnection_migration import (
    migrate_connection_disconnection,
)
from ai_support.credential_connections.migration import migrate_connection_reservations
from ai_support.db.binding import check_identity, validate_binding, validate_connection
from ai_support.db.login_migration import migrate_login
from ai_support.db.session_activity_migration import migrate_session_activity
from ai_support.deployment_control.configuration_evidence_migration import (
    migrate_configuration_evidence,
)
from ai_support.deployment_control.configuration_publication_migration import (
    migrate_configuration_publication,
)
from ai_support.deployment_control.migration import migrate_deployment_identity
from ai_support.extensions.upload_migration import migrate_extension_uploads
from ai_support.federation_drafts.activation_migration import migrate_federation_activation
from ai_support.federation_drafts.credential_migration import migrate_federation_credentials
from ai_support.federation_drafts.disablement_migration import migrate_federation_disablement
from ai_support.federation_drafts.migration import migrate_federation
from ai_support.federation_drafts.test_migration import migrate_federation_tests
from ai_support.integration_identities.migration import migrate_integration_identities
from ai_support.local_operators.authentication_migration import migrate_local_authentication
from ai_support.local_operators.installation_migration import migrate_original_database
from ai_support.local_operators.journal_migration import migrate_local_journal
from ai_support.local_operators.migration import migrate_local_operators
from ai_support.model_configurations.disablement_migration import migrate_model_disablement
from ai_support.model_configurations.migration import migrate_model_configurations
from ai_support.model_configurations.qualification_migration import migrate_model_qualifications
from ai_support.model_connections.catalog_migration import migrate_model_catalog_checks
from ai_support.model_connections.credential_migration import migrate_model_credentials
from ai_support.model_connections.disablement_migration import migrate_model_connection_disablement
from ai_support.model_connections.migration import migrate_models
from ai_support.model_gateway.migration import migrate_model_gateway
from ai_support.native_profiles.disablement_migration import migrate_native_profile_disablement
from ai_support.native_profiles.migration import migrate_native_profiles
from ai_support.resource_reservations.migration import migrate_resource_reservations
from ai_support.task_graphs.migration import migrate_task_graphs
from ai_support.task_permissions.migration import migrate_permissions

DOMAINS = {"application_db", "knowledge_db", "memory_db"}
# Version-one definitions; subsequent migrations establish the current schema.
TABLES = {
    "tenants": "tenant_id text PRIMARY KEY, slug text UNIQUE NOT NULL, display_name text NOT NULL, authorization_revision bigint NOT NULL CHECK (authorization_revision >= 0)",
    "identity_providers": "tenant_id text NOT NULL, identity_provider_id text NOT NULL, state text NOT NULL, revision bigint NOT NULL, connection jsonb NOT NULL, profile jsonb NOT NULL, credential_ciphertext text NOT NULL, PRIMARY KEY (tenant_id, identity_provider_id), FOREIGN KEY (tenant_id) REFERENCES aep.tenants(tenant_id)",
    "principals": "tenant_id text NOT NULL, principal_id text NOT NULL, identity_provider_id text NOT NULL, issuer text NOT NULL, subject text NOT NULL, email text NOT NULL, display_name text NOT NULL, access_state text NOT NULL, authorization_revision bigint NOT NULL, PRIMARY KEY (tenant_id, principal_id), UNIQUE (tenant_id, identity_provider_id, issuer, subject), FOREIGN KEY (tenant_id, identity_provider_id) REFERENCES aep.identity_providers(tenant_id, identity_provider_id)",
    "sessions": "tenant_id text NOT NULL, session_hash text NOT NULL, principal_id text NOT NULL, identity_provider_id text NOT NULL, provider_revision bigint NOT NULL, expires_at timestamptz NOT NULL, validated_at timestamptz NOT NULL, revoked boolean NOT NULL DEFAULT false, PRIMARY KEY (tenant_id, session_hash), FOREIGN KEY (tenant_id, principal_id) REFERENCES aep.principals(tenant_id, principal_id), FOREIGN KEY (tenant_id, identity_provider_id) REFERENCES aep.identity_providers(tenant_id, identity_provider_id)",
    "oidc_transactions": "tenant_id text NOT NULL, state_hash text NOT NULL, browser_hash text NOT NULL, identity_provider_id text NOT NULL, provider_revision bigint NOT NULL, payload text NOT NULL, expires_at timestamptz NOT NULL, PRIMARY KEY (tenant_id, state_hash), FOREIGN KEY (tenant_id, identity_provider_id) REFERENCES aep.identity_providers(tenant_id, identity_provider_id)",
    "access_projects": "tenant_id text NOT NULL, application_project_id text NOT NULL, record jsonb NOT NULL, PRIMARY KEY (tenant_id, application_project_id), FOREIGN KEY (tenant_id) REFERENCES aep.tenants(tenant_id)",
    "project_provisioning_receipts": "tenant_id text NOT NULL, application_project_id text NOT NULL, receipt_id text NOT NULL, record jsonb NOT NULL, PRIMARY KEY (tenant_id, receipt_id), FOREIGN KEY (tenant_id, application_project_id) REFERENCES aep.access_projects(tenant_id, application_project_id)",
    "groups": "tenant_id text NOT NULL, group_id text NOT NULL, name text NOT NULL, application_project_id text, revision bigint NOT NULL, PRIMARY KEY (tenant_id, group_id), FOREIGN KEY (tenant_id) REFERENCES aep.tenants(tenant_id), FOREIGN KEY (tenant_id, application_project_id) REFERENCES aep.access_projects(tenant_id, application_project_id)",
    "group_memberships": "tenant_id text NOT NULL, group_id text NOT NULL, user_id text NOT NULL, revision bigint NOT NULL, PRIMARY KEY (tenant_id, group_id, user_id), FOREIGN KEY (tenant_id, group_id) REFERENCES aep.groups(tenant_id, group_id), FOREIGN KEY (tenant_id, user_id) REFERENCES aep.principals(tenant_id, principal_id)",
    "role_assignments": "tenant_id text NOT NULL, assignment_id text NOT NULL, group_id text NOT NULL, role_id text NOT NULL, application_project_id text, revision bigint NOT NULL, PRIMARY KEY (tenant_id, assignment_id), FOREIGN KEY (tenant_id, group_id) REFERENCES aep.groups(tenant_id, group_id), FOREIGN KEY (tenant_id, application_project_id) REFERENCES aep.access_projects(tenant_id, application_project_id)",
    "idempotency_requests": "tenant_id text NOT NULL, principal_id text NOT NULL, operation text NOT NULL, target text NOT NULL, retry_key text NOT NULL, request_digest text NOT NULL, status integer NOT NULL, response jsonb NOT NULL, location text NOT NULL, expires_at timestamptz NOT NULL, PRIMARY KEY (tenant_id, principal_id, operation, target, retry_key), FOREIGN KEY (tenant_id, principal_id) REFERENCES aep.principals(tenant_id, principal_id)",
    "model_connections": "tenant_id text NOT NULL, application_project_id text NOT NULL, connection_id text NOT NULL, record jsonb NOT NULL, PRIMARY KEY (tenant_id, application_project_id, connection_id), FOREIGN KEY (tenant_id, application_project_id) REFERENCES aep.access_projects(tenant_id, application_project_id)",
    "tenant_budget_policies": "tenant_id text NOT NULL, policy_id text NOT NULL, revision bigint NOT NULL, record jsonb NOT NULL, PRIMARY KEY (tenant_id, policy_id), FOREIGN KEY (tenant_id) REFERENCES aep.tenants(tenant_id)",
}


def migrate(database_urls, bindings):
    if set(database_urls) != DOMAINS or set(bindings) != {"application", "knowledge", "memory"}:
        raise ValueError("Exactly three scoped migration bindings are required")
    bindings = {name: validate_binding(row) for name, row in bindings.items()}
    roles = [
        row[field]
        for row in bindings.values()
        for field in ("owner_role", "runtime_role", "migration_role")
    ]
    if len(set(roles)) != 9 or len({row["migration_ledger"] for row in bindings.values()}) != 3:
        raise ValueError("Domain identities and ledgers must be distinct")
    for name, binding in bindings.items():
        if binding["database_name"] != name + "_db":
            raise ValueError("Binding belongs to another domain")
        validate_connection(binding, database_urls[binding["database_name"]], "migration")
    # Preflight every connection before the first domain mutation.
    for binding in bindings.values():
        url = database_urls[binding["database_name"]]
        with psycopg.connect(url, autocommit=True) as connection:
            check_identity(connection, binding, "migration")
            owner = connection.execute(
                "SELECT rolcanlogin,rolsuper,rolbypassrls,rolcreatedb,rolcreaterole,rolinherit FROM pg_roles WHERE rolname=%s",
                (binding["owner_role"],),
            ).fetchone()
            if owner != (False, False, False, False, False, False):
                raise ValueError("Unsafe migration owner")
            ownership = connection.execute(
                "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname=current_database()"
            ).fetchone()
            if ownership != (binding["owner_role"],):
                raise ValueError("Unexpected database owner")
    for name, binding in bindings.items():
        domain = binding["database_name"]
        url = database_urls[domain]
        with psycopg.connect(url) as connection:
            check_identity(connection, binding, "migration")
            connection.execute(
                sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(binding["owner_role"]))
            )
            runtime = binding["runtime_role"]
            ledger = sql.Identifier("aep", binding["migration_ledger"].split(".")[-1])
            connection.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended('aep.foundation.migration', 0))"
            )
            schema = connection.execute(
                "SELECT pg_get_userbyid(nspowner) FROM pg_namespace WHERE nspname='aep'"
            ).fetchone()
            if schema is not None and schema != (binding["owner_role"],):
                raise ValueError("Unexpected schema owner")
            connection.execute("CREATE SCHEMA IF NOT EXISTS aep")
            connection.execute("REVOKE ALL ON SCHEMA public FROM PUBLIC")
            connection.execute("REVOKE ALL ON SCHEMA aep FROM PUBLIC")
            connection.execute(
                sql.SQL("GRANT USAGE ON SCHEMA aep TO {}").format(sql.Identifier(runtime))
            )
            existing_ledger = connection.execute(
                "SELECT c.relkind,pg_get_userbyid(c.relowner) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='aep' AND c.relname=%s",
                (binding["migration_ledger"].split(".")[-1],),
            ).fetchone()
            if existing_ledger is not None and existing_ledger != ("r", binding["owner_role"]):
                raise ValueError("Unexpected migration ledger ownership")
            connection.execute(
                sql.SQL(
                    "CREATE TABLE IF NOT EXISTS {} (version integer PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
                ).format(ledger)
            )
            if not connection.execute(
                sql.SQL("SELECT version FROM {} WHERE version=1").format(ledger)
            ).fetchone():
                tables = (
                    TABLES
                    if domain == "application_db"
                    else {
                        "domain_records": "tenant_id text NOT NULL, application_project_id text NOT NULL, record_id text NOT NULL, record jsonb NOT NULL, PRIMARY KEY (tenant_id, application_project_id, record_id)"
                    }
                )
                for name, definition in tables.items():
                    identifier = sql.Identifier("aep", name)
                    connection.execute(
                        sql.SQL("CREATE TABLE {} ({})").format(identifier, sql.SQL(definition))
                    )
                    connection.execute(
                        sql.SQL("ALTER TABLE {} ENABLE ROW LEVEL SECURITY").format(identifier)
                    )
                    connection.execute(
                        sql.SQL("ALTER TABLE {} FORCE ROW LEVEL SECURITY").format(identifier)
                    )
                    predicate: sql.Composable = sql.SQL(
                        "tenant_id = nullif(current_setting('aep.tenant_id', true), '')"
                    )
                    if name in ("model_connections", "domain_records"):
                        predicate = predicate + sql.SQL(
                            " AND application_project_id = nullif(current_setting('aep.project_id', true), '')"
                        )
                    connection.execute(
                        sql.SQL("CREATE POLICY scoped ON {} USING ({}) WITH CHECK ({})").format(
                            identifier, predicate, predicate
                        )
                    )
                    connection.execute(
                        sql.SQL("GRANT SELECT, INSERT, UPDATE, DELETE ON {} TO {}").format(
                            identifier, sql.Identifier(runtime)
                        )
                    )
                if domain == "application_db":
                    connection.execute(
                        "CREATE POLICY login_lookup ON aep.tenants FOR SELECT USING (slug = nullif(current_setting('aep.login_slug', true), ''))"
                    )
                connection.execute(sql.SQL("INSERT INTO {}(version) VALUES (1)").format(ledger))
            if domain == "application_db":
                migrate_permissions(connection, ledger, runtime)
                migrate_access(connection, runtime, ledger)
                if not connection.execute(
                    sql.SQL("SELECT version FROM {} WHERE version=4").format(ledger)
                ).fetchone():
                    # Discard historical ciphertext without converting it into
                    # credential authority. Existing providers have no location
                    # until the credential owner explicitly configures one.
                    connection.execute(
                        "ALTER TABLE aep.identity_providers "
                        "DROP COLUMN credential_ciphertext, ADD COLUMN credential_location jsonb"
                    )
                    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES (4)").format(ledger))
                migrate_login(connection, ledger)
                migrate_agents(connection, ledger, runtime)
                migrate_models(connection, ledger, runtime)
                migrate_federation(connection, ledger, runtime)
                migrate_federation_credentials(connection, ledger, runtime)
                migrate_cloud_workspaces(connection, ledger, runtime)
                migrate_model_configurations(connection, ledger, runtime)
                migrate_tenant_access(connection, ledger, runtime)
                migrate_workspace_uploads(connection, ledger, runtime)
                migrate_model_credentials(connection, ledger, runtime)
                migrate_deployment_identity(connection, ledger, runtime)
                migrate_tenant_catalog(connection, ledger, runtime)
                migrate_workspace_specifications(connection, ledger, runtime)
                migrate_integration_identities(connection, ledger, runtime)
                migrate_tenant_assignments(connection, ledger, runtime)
                migrate_federation_tests(connection, ledger, runtime)
                migrate_federation_activation(connection, ledger, runtime)
                migrate_connection_reservations(connection, ledger, runtime)
                migrate_specification_readiness(connection, ledger, runtime)
                migrate_native_profiles(connection, ledger, runtime)
                migrate_local_operators(connection, ledger, runtime)
                migrate_local_authentication(connection, ledger, runtime)
                migrate_cases(connection, ledger, runtime)
                migrate_local_journal(connection, ledger, runtime)
                migrate_case_audiences(connection, ledger, runtime)
                migrate_case_application(connection, ledger, runtime)
                migrate_configuration_evidence(connection, ledger, runtime)
                migrate_case_messages(connection, ledger, runtime)
                migrate_case_message_application(connection, ledger, runtime)
                migrate_configuration_publication(connection, ledger, runtime)
                migrate_model_qualifications(connection, ledger, runtime)
                migrate_model_gateway(connection, ledger, runtime)
                migrate_user_sessions(connection, ledger, runtime)
                migrate_federation_disablement(connection, ledger, runtime)
                migrate_custom_roles(connection, ledger, runtime)
                migrate_model_disablement(connection, ledger, runtime)
                migrate_native_profile_disablement(connection, ledger, runtime)
                migrate_connection_disconnection(connection, ledger, runtime)
                migrate_model_connection_disablement(connection, ledger, runtime)
                migrate_workspace_lifecycle(connection, ledger, runtime)
                migrate_case_cancellation(connection, ledger, runtime)
                migrate_extension_uploads(connection, ledger, runtime)
                migrate_resource_reservations(connection, ledger, runtime)
                migrate_retained_workspace_lifecycle(connection, ledger, runtime)
                migrate_session_activity(connection, ledger, runtime)
                migrate_agent_tool_setup(connection, ledger, runtime)
                migrate_task_graphs(connection, ledger, runtime)
                migrate_model_catalog_checks(connection, ledger, runtime)
                migrate_original_database(connection, ledger, runtime)
