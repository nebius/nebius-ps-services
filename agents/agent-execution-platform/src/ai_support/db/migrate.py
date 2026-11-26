"""Owner-only foundation migrations, separately committed in each domain."""

from __future__ import annotations

import psycopg
from psycopg import sql

DOMAINS = {"application_db", "knowledge_db", "memory_db"}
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


def migrate(database_urls):
    if set(database_urls) != DOMAINS:
        raise ValueError("Exactly three domain owners are required")
    identities = []
    for domain, url in database_urls.items():
        with psycopg.connect(url, autocommit=True) as connection:
            row = connection.execute(
                "SELECT current_user, current_database(), rolsuper, rolbypassrls FROM pg_roles WHERE rolname=current_user"
            ).fetchone()
            if row is None or row[1] != domain or not row[0].endswith("_owner") or row[2] or row[3]:
                raise ValueError("Migration requires a scoped non-superuser owner")
            identities.append(row[0])
    if len(set(identities)) != 3:
        raise ValueError("Owners must be distinct")
    for domain, url in database_urls.items():
        with psycopg.connect(url) as connection:
            row = connection.execute("SELECT current_user").fetchone()
            if row is None:
                raise ValueError("Missing owner")
            runtime = row[0].removesuffix("_owner") + "_runtime"
            connection.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended('aep.foundation.migration', 0))"
            )
            connection.execute("CREATE SCHEMA IF NOT EXISTS aep")
            connection.execute("REVOKE ALL ON SCHEMA public FROM PUBLIC")
            connection.execute("REVOKE ALL ON SCHEMA aep FROM PUBLIC")
            connection.execute(
                sql.SQL("GRANT USAGE ON SCHEMA aep TO {}").format(sql.Identifier(runtime))
            )
            connection.execute(
                "CREATE TABLE IF NOT EXISTS aep.migration_ledger (version integer PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
            )
            if connection.execute(
                "SELECT version FROM aep.migration_ledger WHERE version=1"
            ).fetchone():
                continue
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
            connection.execute("INSERT INTO aep.migration_ledger(version) VALUES (1)")
