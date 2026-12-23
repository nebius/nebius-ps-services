"""Historical version-one tables and application credential-location transition."""

from psycopg import sql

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


def _migrate_tables(connection, ledger, runtime, domain):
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


def migrate_foundation(connection, ledger, runtime):
    _migrate_tables(connection, ledger, runtime, "application_db")


def migrate_domain_records(connection, ledger, runtime):
    _migrate_tables(connection, ledger, runtime, "domain_records")


def migrate_credential_location(connection, ledger, runtime):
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
