"""Application migration 2: permission evidence and durable command admission."""

from psycopg import sql

TABLES = {
    "task_permission_records": ("review_id", "task_id text NOT NULL", "SELECT, INSERT"),
    "task_permission_heads": ("task_id", "", "SELECT, INSERT, UPDATE"),
    "approvals": ("approval_id", "task_id text NOT NULL", "SELECT, INSERT"),
    "case_fences": ("case_id", "", "SELECT, INSERT, UPDATE"),
    "workflow_bindings": ("workflow_binding_id", "", "SELECT, INSERT, UPDATE"),
    "commands": (
        "command_id",
        "workflow_binding_id text NOT NULL, sequence bigint NOT NULL CHECK (sequence > 0), "
        "UNIQUE (tenant_id, workflow_binding_id, sequence), "
        "FOREIGN KEY (tenant_id, application_project_id, workflow_binding_id) "
        "REFERENCES aep.workflow_bindings(tenant_id, application_project_id, workflow_binding_id), "
        "CHECK (record->>'command_id'=command_id AND record->>'tenant_id'=tenant_id "
        "AND record->>'application_project_id'=application_project_id "
        "AND record->>'workflow_binding_id'=workflow_binding_id "
        "AND (record->>'sequence')::bigint=sequence)",
        "SELECT, INSERT",
    ),
    "command_inputs": (
        "command_id",
        "approval_id text NOT NULL, expected_version bigint NOT NULL CHECK (expected_version > 0), "
        "UNIQUE (tenant_id, application_project_id, approval_id, expected_version), "
        "FOREIGN KEY (tenant_id, application_project_id, approval_id) "
        "REFERENCES aep.approvals(tenant_id, application_project_id, approval_id), "
        "FOREIGN KEY (tenant_id, application_project_id, command_id) "
        "REFERENCES aep.commands(tenant_id, application_project_id, command_id), "
        "CHECK (record->>'approval_id'=approval_id "
        "AND (record->'request'->>'expected_version')::bigint=expected_version)",
        "SELECT, INSERT",
    ),
    "command_receipts": (
        "command_id",
        "FOREIGN KEY (tenant_id, application_project_id, command_id) "
        "REFERENCES aep.commands(tenant_id, application_project_id, command_id)",
        "SELECT, INSERT, UPDATE",
    ),
    "command_handoffs": (
        "command_id",
        "FOREIGN KEY (tenant_id, application_project_id, command_id) "
        "REFERENCES aep.commands(tenant_id, application_project_id, command_id)",
        "SELECT, INSERT, UPDATE",
    ),
}


def migrate_permissions(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=2").format(ledger)
    ).fetchone():
        return
    for name, (key, extra, privileges) in TABLES.items():
        definition = (
            "tenant_id text NOT NULL, application_project_id text NOT NULL, "
            + key
            + " text NOT NULL, record jsonb NOT NULL CHECK (jsonb_typeof(record)='object'), "
            + "PRIMARY KEY (tenant_id, application_project_id, "
            + key
            + "), "
            + "UNIQUE (tenant_id, "
            + key
            + "), "
            + "FOREIGN KEY (tenant_id, application_project_id) "
            + "REFERENCES aep.access_projects(tenant_id, application_project_id)"
            + (", " + extra if extra else "")
        )
        create_table(connection, name, definition, privileges, runtime)
    create_table(
        connection,
        "task_permission_authorities",
        "tenant_id text NOT NULL, application_project_id text NOT NULL, task_id text NOT NULL, "
        "principal_id text NOT NULL, record jsonb NOT NULL CHECK (jsonb_typeof(record)='object'), "
        "PRIMARY KEY (tenant_id, application_project_id, task_id, principal_id), "
        "FOREIGN KEY (tenant_id, application_project_id, task_id) "
        "REFERENCES aep.task_permission_heads(tenant_id, application_project_id, task_id), "
        "FOREIGN KEY (tenant_id, principal_id) REFERENCES aep.principals(tenant_id, principal_id)",
        "SELECT",
        runtime,
    )
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES (2)").format(ledger))


def create_table(connection, name, definition, privileges, runtime):
    table = sql.Identifier("aep", name)
    connection.execute(sql.SQL("CREATE TABLE {} ({})").format(table, sql.SQL(definition)))
    connection.execute(sql.SQL("ALTER TABLE {} ENABLE ROW LEVEL SECURITY").format(table))
    connection.execute(sql.SQL("ALTER TABLE {} FORCE ROW LEVEL SECURITY").format(table))
    predicate = sql.SQL(
        "tenant_id=nullif(current_setting('aep.tenant_id',true),'') "
        "AND application_project_id=nullif(current_setting('aep.project_id',true),'')"
    )
    connection.execute(
        sql.SQL("CREATE POLICY scoped ON {} USING ({}) WITH CHECK ({})").format(
            table, predicate, predicate
        )
    )
    connection.execute(
        sql.SQL("GRANT {} ON {} TO {}").format(sql.SQL(privileges), table, sql.Identifier(runtime))
    )
