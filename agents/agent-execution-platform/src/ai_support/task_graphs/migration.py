"""M51: empty protected graph contexts and immutable lifetime graph history."""

from psycopg import sql

from ai_support.task_graphs.transitions import TRANSITIONS

TABLES = ("task_graph_contexts", "task_graph_revisions")


def migrate_task_graphs(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=51").format(ledger)
    ).fetchone():
        return
    connection.execute("""
        CREATE TABLE aep.task_graph_contexts (
          tenant_id text NOT NULL, application_project_id text NOT NULL,
          run_id text NOT NULL CHECK (length(run_id) BETWEEN 1 AND 512),
          principal_id text NOT NULL CHECK (length(principal_id) BETWEEN 1 AND 512),
          original_policy_bytes bytea NOT NULL, current_policy_bytes bytea NOT NULL,
          last_revision integer NOT NULL DEFAULT 0 CHECK (last_revision BETWEEN 0 AND 100),
          closed boolean NOT NULL DEFAULT false,
          PRIMARY KEY (tenant_id,application_project_id,run_id),
          FOREIGN KEY (tenant_id,application_project_id)
            REFERENCES aep.access_projects(tenant_id,application_project_id));
        CREATE TABLE aep.task_graph_revisions (
          tenant_id text NOT NULL, application_project_id text NOT NULL, run_id text NOT NULL,
          operation_id text NOT NULL CHECK (length(operation_id) BETWEEN 1 AND 512),
          principal_id text NOT NULL, revision integer NOT NULL CHECK (revision BETWEEN 1 AND 100),
          request_bytes bytea NOT NULL CHECK (octet_length(request_bytes) BETWEEN 1 AND 16777216),
          request_digest text NOT NULL, lifetime_graph jsonb NOT NULL, receipt jsonb NOT NULL,
          PRIMARY KEY (tenant_id,application_project_id,run_id,operation_id),
          UNIQUE (tenant_id,application_project_id,run_id,revision),
          FOREIGN KEY (tenant_id,application_project_id,run_id)
            REFERENCES aep.task_graph_contexts(tenant_id,application_project_id,run_id));
    """)
    predicate = sql.SQL(
        "tenant_id=nullif(current_setting('aep.tenant_id',true),'') AND "
        "application_project_id=nullif(current_setting('aep.project_id',true),'') AND "
        "principal_id=nullif(current_setting('aep.principal_id',true),'')"
    )
    for name in TABLES:
        table = sql.Identifier("aep", name)
        connection.execute(sql.SQL("ALTER TABLE {} ENABLE ROW LEVEL SECURITY").format(table))
        connection.execute(sql.SQL("ALTER TABLE {} FORCE ROW LEVEL SECURITY").format(table))
        connection.execute(
            sql.SQL("CREATE POLICY graph_scope ON {} USING ({}) WITH CHECK ({})").format(
                table, predicate, predicate
            )
        )
        connection.execute(sql.SQL("REVOKE ALL ON {} FROM PUBLIC").format(table))
        connection.execute(
            sql.SQL("GRANT SELECT ON {} TO {}").format(table, sql.Identifier(runtime))
        )
    connection.execute(
        sql.SQL(
            "GRANT INSERT(tenant_id,application_project_id,run_id,operation_id,request_bytes) "
            "ON aep.task_graph_revisions TO {}"
        ).format(sql.Identifier(runtime))
    )
    connection.execute(TRANSITIONS)
    for signature in (
        "task_graph_policy(bytea)",
        "task_graph_context_guard()",
        "task_graph_append()",
        "task_graph_immutable()",
    ):
        connection.execute(
            sql.SQL("REVOKE ALL ON FUNCTION aep.{} FROM PUBLIC, {}").format(
                sql.SQL(signature), sql.Identifier(runtime)
            )
        )
    connection.execute(sql.SQL("INSERT INTO {} (version) VALUES (51)").format(ledger))
