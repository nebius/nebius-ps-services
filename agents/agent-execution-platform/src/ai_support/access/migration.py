"""Application migration 3: append-only tenant authorization metadata."""

from psycopg import sql


def migrate_access(connection, runtime, ledger):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=3").format(ledger)
    ).fetchone():
        return
    connection.execute(
        "ALTER TABLE aep.groups ADD CONSTRAINT groups_project_identity "
        "UNIQUE (tenant_id,application_project_id,group_id)"
    )
    ownership = (
        "tenant_id text NOT NULL, application_project_id text NOT NULL, "
        "event_id text NOT NULL, record jsonb NOT NULL, "
        "PRIMARY KEY (tenant_id,event_id), "
        "UNIQUE (tenant_id,application_project_id,event_id), "
        "FOREIGN KEY (tenant_id,application_project_id) "
        "REFERENCES aep.access_projects(tenant_id,application_project_id), "
        "CHECK (record->>'event_id' IS NOT NULL AND record->>'event_id'=event_id), "
        "CHECK (record->>'tenant_id' IS NOT NULL AND record->>'tenant_id'=tenant_id)"
    )
    tables = {
        "access_audit": ownership + ", metadata jsonb NOT NULL",
        "access_outbox": ownership + ", FOREIGN KEY (tenant_id,application_project_id,event_id) "
        "REFERENCES aep.access_audit(tenant_id,application_project_id,event_id), "
        "CHECK (record->>'application_project_id' IS NOT NULL "
        "AND record->>'application_project_id'=application_project_id)",
        "access_denials": ownership + ", FOREIGN KEY (tenant_id,application_project_id,event_id) "
        "REFERENCES aep.access_outbox(tenant_id,application_project_id,event_id), "
        "CHECK (record->>'application_project_id' IS NOT NULL "
        "AND record->>'application_project_id'=application_project_id)",
        "access_membership_revisions": (
            "tenant_id text NOT NULL, application_project_id text NOT NULL, group_id text NOT NULL, "
            "user_id text NOT NULL, revision bigint NOT NULL CHECK (revision>0), "
            "PRIMARY KEY (tenant_id,group_id,user_id), "
            "FOREIGN KEY (tenant_id,application_project_id,group_id) "
            "REFERENCES aep.groups(tenant_id,application_project_id,group_id), "
            "FOREIGN KEY (tenant_id,user_id) REFERENCES aep.principals(tenant_id,principal_id)"
        ),
    }
    for name, definition in tables.items():
        table = sql.Identifier("aep", name)
        connection.execute(sql.SQL("CREATE TABLE {} ({})").format(table, sql.SQL(definition)))
        connection.execute(sql.SQL("ALTER TABLE {} ENABLE ROW LEVEL SECURITY").format(table))
        connection.execute(sql.SQL("ALTER TABLE {} FORCE ROW LEVEL SECURITY").format(table))
        # These are tenant-governance journals, like groups and assignments,
        # not project content. Consumers still filter the exact stored project
        # after checking current administrative authority at their facade.
        predicate = sql.SQL("tenant_id = nullif(current_setting('aep.tenant_id', true), '')")
        connection.execute(
            sql.SQL("CREATE POLICY scoped ON {} USING ({}) WITH CHECK ({})").format(
                table, predicate, predicate
            )
        )
        permissions = (
            "SELECT, INSERT, UPDATE, DELETE"
            if name == "access_membership_revisions"
            else "SELECT, INSERT"
        )
        connection.execute(
            sql.SQL("GRANT {} ON {} TO {}").format(
                sql.SQL(permissions), table, sql.Identifier(runtime)
            )
        )
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES (3)").format(ledger))
