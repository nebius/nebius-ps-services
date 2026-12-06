"""Migration 11: scoped immutable model candidates and mutable draft heads."""

from psycopg import sql


def migrate_model_configurations(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=11").format(ledger)
    ).fetchone():
        return
    scope = (
        "tenant_id text NOT NULL, application_project_id text NOT NULL "
        "CHECK (length(application_project_id)>0), configuration_id text NOT NULL, "
    )
    tables = {
        "project_model_revisions": scope
        + "revision bigint NOT NULL CHECK (revision BETWEEN 1 AND 9007199254740991), "
        "settings jsonb NOT NULL CHECK (jsonb_typeof(settings)='object'), "
        "candidate_digest text NOT NULL CHECK (candidate_digest ~ '^[a-f0-9]{64}$'), "
        "source_pins jsonb NOT NULL CHECK (jsonb_typeof(source_pins)='object'), "
        "requires_credentials_manage boolean NOT NULL, "
        "connection_id text NOT NULL CHECK (settings->>'connection_id'=connection_id), "
        "connection_revision bigint NOT NULL CHECK (connection_revision BETWEEN 1 AND "
        "9007199254740991 AND (source_pins->>'connection_revision')::bigint=connection_revision), "
        "PRIMARY KEY (tenant_id,application_project_id,configuration_id,revision), "
        "FOREIGN KEY (tenant_id,application_project_id) REFERENCES aep.access_projects "
        "(tenant_id,application_project_id), "
        "FOREIGN KEY (tenant_id,application_project_id,connection_id,connection_revision) "
        "REFERENCES aep.model_connection_revisions(tenant_id,owner_key,connection_id,revision)",
        "project_model_configurations": scope
        + "environment_id text NOT NULL, revision bigint NOT NULL, active_revision bigint, "
        "credential_generation bigint CHECK (credential_generation>0), "
        "state text NOT NULL CHECK (state IN "
        "('draft','validated','review_pending','reviewed','active','failed','revoked','disabled')), "
        "blocking_codes jsonb NOT NULL CHECK (jsonb_typeof(blocking_codes)='array'), "
        "page_key bytea NOT NULL CHECK (octet_length(page_key)=32 AND "
        "page_key=sha256(convert_to(configuration_id,'UTF8'))), "
        "PRIMARY KEY (tenant_id,application_project_id,configuration_id), "
        "CHECK (active_revision IS NULL OR active_revision<=revision), "
        "FOREIGN KEY (tenant_id,application_project_id) REFERENCES aep.access_projects "
        "(tenant_id,application_project_id), "
        "FOREIGN KEY (tenant_id,application_project_id,configuration_id,revision) REFERENCES "
        "aep.project_model_revisions(tenant_id,application_project_id,configuration_id,revision), "
        "FOREIGN KEY (tenant_id,application_project_id,configuration_id,active_revision) REFERENCES "
        "aep.project_model_revisions(tenant_id,application_project_id,configuration_id,revision)",
    }
    for name, definition in tables.items():
        table = sql.Identifier("aep", name)
        connection.execute(sql.SQL("CREATE TABLE {} ({})").format(table, sql.SQL(definition)))
        connection.execute(sql.SQL("ALTER TABLE {} ENABLE ROW LEVEL SECURITY").format(table))
        connection.execute(sql.SQL("ALTER TABLE {} FORCE ROW LEVEL SECURITY").format(table))
        predicate = sql.SQL(
            "tenant_id=nullif(current_setting('aep.tenant_id',true),'') AND "
            "application_project_id=nullif(current_setting('aep.project_id',true),'')"
        )
        connection.execute(
            sql.SQL("CREATE POLICY scoped ON {} USING ({}) WITH CHECK ({})").format(
                table, predicate, predicate
            )
        )
        grants = "SELECT, INSERT" if name.endswith("_revisions") else "SELECT, INSERT, UPDATE"
        connection.execute(
            sql.SQL("GRANT {} ON {} TO {}").format(sql.SQL(grants), table, sql.Identifier(runtime))
        )
    connection.execute(
        "CREATE INDEX project_model_heads_page ON aep.project_model_configurations "
        "(tenant_id,application_project_id,page_key)"
    )
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES (11)").format(ledger))
