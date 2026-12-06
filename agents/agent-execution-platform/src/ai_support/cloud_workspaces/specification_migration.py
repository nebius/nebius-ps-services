"""Migration 17: immutable source-bound workspace specification proposals."""

from psycopg import sql


def migrate_workspace_specifications(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=17").format(ledger)
    ).fetchone():
        return
    keys = "tenant_id,application_project_id,cloud_workspace_id"
    connection.execute(
        "CREATE TABLE aep.workspace_specifications ("
        "tenant_id text NOT NULL, application_project_id text NOT NULL, cloud_workspace_id text NOT NULL, "
        "specification_id text NOT NULL, source_revision_id text NOT NULL, "
        "requirements_file_id text NOT NULL, requirements_artifact_id text NOT NULL, "
        "design_file_id text NOT NULL, design_artifact_id text NOT NULL, "
        "semantic_content bytea NOT NULL CHECK (octet_length(semantic_content) BETWEEN 1 AND 1046528), "
        "record jsonb NOT NULL, page_key bytea NOT NULL, created_by text NOT NULL, created_at timestamptz NOT NULL, "
        f"PRIMARY KEY ({keys},specification_id), "
        f"FOREIGN KEY ({keys}) REFERENCES aep.cloud_workspaces({keys}), "
        f"FOREIGN KEY ({keys},source_revision_id) REFERENCES aep.workspace_revisions({keys},revision_id), "
        f"FOREIGN KEY ({keys},requirements_file_id,requirements_artifact_id) "
        f"REFERENCES aep.workspace_uploads({keys},file_id,artifact_id), "
        f"FOREIGN KEY ({keys},design_file_id,design_artifact_id) "
        f"REFERENCES aep.workspace_uploads({keys},file_id,artifact_id), "
        "FOREIGN KEY (tenant_id,created_by) REFERENCES aep.principals(tenant_id,principal_id), "
        "CHECK (octet_length(page_key)=32 AND page_key=sha256(convert_to(specification_id,'UTF8'))), "
        "CHECK (record @> jsonb_build_object('tenant_id',tenant_id,'application_project_id',application_project_id,"
        "'cloud_workspace_id',cloud_workspace_id,'specification_id',specification_id,'source_revision_id',source_revision_id,"
        "'revision',1,'state','draft','blocking_codes',jsonb_build_array('SPECIFICATION_READINESS_UNASSESSED'))), "
        "CHECK (record->'blocking_codes'=jsonb_build_array('SPECIFICATION_READINESS_UNASSESSED')), "
        "CHECK (record->>'digest' IS NOT NULL AND record->>'digest'=encode(sha256(semantic_content),'hex')))"
    )
    connection.execute("ALTER TABLE aep.workspace_specifications ENABLE ROW LEVEL SECURITY")
    connection.execute("ALTER TABLE aep.workspace_specifications FORCE ROW LEVEL SECURITY")
    connection.execute(
        "CREATE POLICY owned ON aep.workspace_specifications USING ("
        "tenant_id=nullif(current_setting('aep.tenant_id',true),'') AND "
        "application_project_id=nullif(current_setting('aep.project_id',true),'') AND "
        "EXISTS (SELECT 1 FROM aep.workspace_memberships m WHERE "
        "m.tenant_id=workspace_specifications.tenant_id AND "
        "m.application_project_id=workspace_specifications.application_project_id AND "
        "m.cloud_workspace_id=workspace_specifications.cloud_workspace_id))"
    )
    connection.execute(
        sql.SQL("GRANT SELECT,INSERT ON aep.workspace_specifications TO {}").format(
            sql.Identifier(runtime)
        )
    )
    connection.execute(
        f"CREATE INDEX workspace_specifications_page ON aep.workspace_specifications ({keys},page_key)"
    )
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES (17)").format(ledger))
