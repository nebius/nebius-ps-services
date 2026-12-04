"""Application migration 6: immutable agent settings and scoped revision heads."""

from psycopg import sql


def migrate_agents(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=6").format(ledger)
    ).fetchone():
        return
    scope = "tenant_id text NOT NULL, application_project_id text NOT NULL, agent_definition_id text NOT NULL, "
    tables = {
        "agent_definitions": scope
        + "revision bigint NOT NULL CHECK (revision>0), settings jsonb NOT NULL "
        "CHECK (jsonb_typeof(settings)='object'), "
        "candidate_digest text NOT NULL CHECK (candidate_digest ~ '^[a-f0-9]{64}$'), "
        "created_at timestamptz NOT NULL, created_by text NOT NULL, "
        "PRIMARY KEY (tenant_id,application_project_id,agent_definition_id,revision), "
        "FOREIGN KEY (tenant_id,application_project_id) REFERENCES aep.access_projects "
        "(tenant_id,application_project_id), "
        "FOREIGN KEY (tenant_id,created_by) REFERENCES aep.principals(tenant_id,principal_id)",
        "agent_definition_heads": scope + "revision bigint NOT NULL, active_revision bigint, "
        "page_key bytea NOT NULL CHECK (octet_length(page_key)=32 AND "
        "page_key=sha256(convert_to(agent_definition_id,'UTF8'))), "
        "state text NOT NULL CHECK (state IN ('draft','validated','active','disabled','blocked')), "
        "blocking_codes jsonb NOT NULL CHECK (jsonb_typeof(blocking_codes)='array'), "
        "PRIMARY KEY (tenant_id,application_project_id,agent_definition_id), "
        "CHECK (active_revision IS NULL OR active_revision<=revision), "
        "FOREIGN KEY (tenant_id,application_project_id,agent_definition_id,revision) "
        "REFERENCES aep.agent_definitions(tenant_id,application_project_id,agent_definition_id,revision), "
        "FOREIGN KEY (tenant_id,application_project_id,agent_definition_id,active_revision) "
        "REFERENCES aep.agent_definitions(tenant_id,application_project_id,agent_definition_id,revision)",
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
        grants = "SELECT, INSERT" if name == "agent_definitions" else "SELECT, INSERT, UPDATE"
        connection.execute(
            sql.SQL("GRANT {} ON {} TO {}").format(sql.SQL(grants), table, sql.Identifier(runtime))
        )
    connection.execute(
        "CREATE INDEX agent_heads_page ON aep.agent_definition_heads "
        "(tenant_id,application_project_id,page_key)"
    )
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES (6)").format(ledger))
