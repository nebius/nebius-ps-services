"""Application migration 10: empty private workspaces and their owned initial state."""

from psycopg import sql


def migrate_cloud_workspaces(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=10").format(ledger)
    ).fetchone():
        return
    scope = (
        "tenant_id text NOT NULL, application_project_id text NOT NULL, "
        "cloud_workspace_id text NOT NULL, "
    )
    keys = "tenant_id,application_project_id,cloud_workspace_id"
    ownership = keys + ",owner_principal_id"
    record_scope = (
        "CHECK (record @> jsonb_build_object('tenant_id',tenant_id,"
        "'application_project_id',application_project_id,'cloud_workspace_id',cloud_workspace_id))"
    )
    tables = {
        "cloud_workspaces": scope
        + "owner_principal_id text NOT NULL, capability_selection_revision bigint NOT NULL, "
        "record jsonb NOT NULL, page_key bytea NOT NULL CHECK (octet_length(page_key)=32 "
        "AND page_key=sha256(convert_to(cloud_workspace_id,'UTF8'))), "
        f"PRIMARY KEY ({keys}), UNIQUE ({ownership}), "
        "FOREIGN KEY (tenant_id,application_project_id) REFERENCES aep.access_projects "
        "(tenant_id,application_project_id), FOREIGN KEY (tenant_id,owner_principal_id) "
        "REFERENCES aep.principals(tenant_id,principal_id), "
        "CHECK (record @> jsonb_build_object('owner_principal_id',owner_principal_id,"
        "'capability_selection_revision',capability_selection_revision,'visibility','private')), "
        + record_scope,
        "workspace_memberships": scope
        + "owner_principal_id text NOT NULL, revision bigint NOT NULL CHECK (revision>=0), "
        "record jsonb NOT NULL, "
        f"PRIMARY KEY ({keys}), UNIQUE ({ownership}), "
        f"FOREIGN KEY ({ownership}) REFERENCES aep.cloud_workspaces({ownership}) "
        "DEFERRABLE INITIALLY DEFERRED, "
        "CHECK (record=jsonb_build_object('tenant_id',tenant_id,"
        "'application_project_id',application_project_id,'cloud_workspace_id',cloud_workspace_id,"
        "'revision',revision,'members',jsonb_build_array(jsonb_build_object("
        "'principal_id',owner_principal_id,'role','owner'))))",
        "workspace_capability_selections": scope
        + "revision bigint NOT NULL CHECK (revision>0), record jsonb NOT NULL, "
        f"PRIMARY KEY ({keys},revision), FOREIGN KEY ({keys}) REFERENCES aep.cloud_workspaces({keys}), "
        "CHECK (record @> jsonb_build_object('revision',revision)), " + record_scope,
    }
    scoped = (
        "tenant_id=nullif(current_setting('aep.tenant_id',true),'') AND "
        "application_project_id=nullif(current_setting('aep.project_id',true),'')"
    )
    principal = "owner_principal_id=nullif(current_setting('aep.principal_id',true),'')"
    for name, definition in tables.items():
        table = sql.Identifier("aep", name)
        connection.execute(sql.SQL("CREATE TABLE {} ({})").format(table, sql.SQL(definition)))
        connection.execute(sql.SQL("ALTER TABLE {} ENABLE ROW LEVEL SECURITY").format(table))
        connection.execute(sql.SQL("ALTER TABLE {} FORCE ROW LEVEL SECURITY").format(table))
    for name in tables:
        table = sql.Identifier("aep", name)
        # Membership is the leaf policy: it never reads workspace rows, avoiding recursion.
        member = (
            "EXISTS (SELECT 1 FROM aep.workspace_memberships m "
            f"WHERE m.tenant_id={name}.tenant_id AND m.application_project_id={name}.application_project_id "
            f"AND m.cloud_workspace_id={name}.cloud_workspace_id)"
        )
        read = scoped + " AND " + (principal if name == "workspace_memberships" else member)
        write = (
            scoped + " AND " + (member if name == "workspace_capability_selections" else principal)
        )
        connection.execute(
            sql.SQL("CREATE POLICY scoped_read ON {} FOR SELECT USING ({})").format(
                table, sql.SQL(read)
            )
        )
        connection.execute(
            sql.SQL("CREATE POLICY scoped_create ON {} FOR INSERT WITH CHECK ({})").format(
                table, sql.SQL(write)
            )
        )
        connection.execute(
            sql.SQL("GRANT SELECT,INSERT ON {} TO {}").format(table, sql.Identifier(runtime))
        )
    connection.execute(
        "ALTER TABLE aep.cloud_workspaces ADD CONSTRAINT workspace_initial_owner "
        f"FOREIGN KEY ({ownership}) REFERENCES aep.workspace_memberships({ownership}) "
        "DEFERRABLE INITIALLY DEFERRED, ADD CONSTRAINT workspace_selection_head "
        f"FOREIGN KEY ({keys},capability_selection_revision) "
        f"REFERENCES aep.workspace_capability_selections({keys},revision) DEFERRABLE INITIALLY DEFERRED"
    )
    connection.execute(
        "CREATE INDEX cloud_workspace_page ON aep.cloud_workspaces "
        "(tenant_id,application_project_id,page_key)"
    )
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES (10)").format(ledger))
