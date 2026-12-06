"""Migration 50: principal-private saved authoring context, with no backfill."""

from psycopg import sql


def migrate_agent_tool_setup(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=50").format(ledger)
    ).fetchone():
        return
    connection.execute(
        "CREATE TABLE aep.agent_tool_setup (tenant_id text NOT NULL,"
        "application_project_id text NOT NULL,agent_definition_id text NOT NULL,"
        "initiating_principal_id text NOT NULL,"
        "setup_revision bigint NOT NULL CHECK (setup_revision BETWEEN 1 AND 9007199254740991),"
        "draft_revision bigint NOT NULL CHECK (draft_revision BETWEEN 1 AND 9007199254740991),"
        "candidate_digest text NOT NULL CHECK (candidate_digest ~ '^[a-f0-9]{64}$'),"
        "updated_at timestamptz NOT NULL CHECK (isfinite(updated_at)),"
        "PRIMARY KEY (tenant_id,application_project_id,agent_definition_id,initiating_principal_id),"
        "FOREIGN KEY (tenant_id,application_project_id,agent_definition_id,draft_revision) "
        "REFERENCES aep.agent_definitions "
        "(tenant_id,application_project_id,agent_definition_id,revision),"
        "FOREIGN KEY (tenant_id,initiating_principal_id) "
        "REFERENCES aep.principals(tenant_id,principal_id))"
    )
    connection.execute("ALTER TABLE aep.agent_tool_setup ENABLE ROW LEVEL SECURITY")
    connection.execute("ALTER TABLE aep.agent_tool_setup FORCE ROW LEVEL SECURITY")
    predicate = sql.SQL(
        "tenant_id=nullif(current_setting('aep.tenant_id',true),'') AND "
        "application_project_id=nullif(current_setting('aep.project_id',true),'') AND "
        "initiating_principal_id=nullif(current_setting('aep.principal_id',true),'')"
    )
    connection.execute(
        sql.SQL(
            "CREATE POLICY private_scope ON aep.agent_tool_setup USING ({}) WITH CHECK ({})"
        ).format(predicate, predicate)
    )
    connection.execute("REVOKE ALL ON aep.agent_tool_setup FROM PUBLIC")
    connection.execute(
        sql.SQL(
            "GRANT SELECT,INSERT,UPDATE(setup_revision,draft_revision,candidate_digest,updated_at) "
            "ON aep.agent_tool_setup TO {}"
        ).format(sql.Identifier(runtime))
    )
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES (50)").format(ledger))
