"""Application migration 13: private uploads, immutable manifests and capacity."""

from psycopg import sql


def migrate_workspace_uploads(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=13").format(ledger)
    ).fetchone():
        return
    scope = "tenant_id text NOT NULL, application_project_id text NOT NULL, cloud_workspace_id text NOT NULL, "
    keys = "tenant_id,application_project_id,cloud_workspace_id"
    workspace_fk = f"FOREIGN KEY ({keys}) REFERENCES aep.cloud_workspaces({keys})"
    tables = {
        "workspace_upload_quota": scope
        + "limit_bytes bigint NOT NULL CHECK (limit_bytes>0), reserved_bytes bigint NOT NULL DEFAULT 0 CHECK (reserved_bytes>=0), "
        "retained_bytes bigint NOT NULL DEFAULT 0 CHECK (retained_bytes>=0), manifest_bytes bigint NOT NULL DEFAULT 0 CHECK (manifest_bytes>=0), "
        "revision_count integer NOT NULL DEFAULT 0 CHECK (revision_count BETWEEN 0 AND 1000), "
        "CHECK (reserved_bytes+retained_bytes+manifest_bytes<=limit_bytes), "
        f"PRIMARY KEY ({keys}), {workspace_fk}",
        "workspace_uploads": scope
        + "upload_id text NOT NULL, principal_id text NOT NULL, artifact_id text NOT NULL, file_id text, "
        "object_version text NOT NULL, record jsonb NOT NULL, intent jsonb NOT NULL, custody jsonb, "
        "scan_intent jsonb, scan_handle jsonb, scan_observation jsonb, "
        "created_at timestamptz NOT NULL, expires_at timestamptz NOT NULL, expected_bytes bigint NOT NULL CHECK (expected_bytes BETWEEN 1 AND 104857600), "
        "put_state text NOT NULL DEFAULT 'new' CHECK (put_state IN ('new','prepared','dispatched','verified','rejected')), "
        "scan_state text NOT NULL DEFAULT 'new' CHECK (scan_state IN ('new','prepared','dispatched','terminal','cleaned')), "
        "writer_quiescent boolean NOT NULL DEFAULT false, scan_quiescent boolean NOT NULL DEFAULT false, "
        "gc_state text NOT NULL DEFAULT 'retained' CHECK (gc_state IN ('retained','retiring','deleted')), "
        "committed boolean NOT NULL DEFAULT false, charge_state text NOT NULL DEFAULT 'reserved' CHECK (charge_state IN ('reserved','retained','released')), "
        f"PRIMARY KEY ({keys},upload_id), UNIQUE ({keys},artifact_id), UNIQUE ({keys},file_id), "
        f"UNIQUE ({keys},upload_id,artifact_id), UNIQUE ({keys},file_id,artifact_id), {workspace_fk}, "
        "FOREIGN KEY (tenant_id,principal_id) REFERENCES aep.principals(tenant_id,principal_id), "
        "CHECK (expires_at>created_at), CHECK (NOT committed OR (gc_state='retained' AND charge_state='retained')), "
        "CHECK ((record->>'file_id') IS NOT DISTINCT FROM file_id), "
        "CHECK (record @> jsonb_build_object('tenant_id',tenant_id,'application_project_id',application_project_id,"
        "'cloud_workspace_id',cloud_workspace_id,'upload_id',upload_id,'initiating_principal_id',principal_id,'staging_artifact_id',artifact_id))",
        "workspace_upload_attempts": scope
        + "attempt_id text NOT NULL, upload_id text NOT NULL, purpose text NOT NULL CHECK (purpose IN ('put','recover','scan','download','gc')), "
        "worker_token text NOT NULL, binding_id text NOT NULL, capacity_kind text NOT NULL CHECK (capacity_kind IN ('transfer','scan')), "
        "spool_bytes bigint NOT NULL CHECK (spool_bytes BETWEEN 0 AND 104857600), "
        "state text NOT NULL CHECK (state IN ('prepared','dispatched','quiescent','released')), "
        "context jsonb NOT NULL, created_at timestamptz NOT NULL, deadline timestamptz NOT NULL, "
        "worker_quiescent boolean NOT NULL DEFAULT false, spool_cleaned boolean NOT NULL DEFAULT false, "
        f"PRIMARY KEY ({keys},attempt_id), FOREIGN KEY ({keys},upload_id) REFERENCES aep.workspace_uploads({keys},upload_id), "
        "CHECK (state!='released' OR (worker_quiescent AND spool_cleaned)), CHECK (deadline>created_at)",
        "workspace_revisions": scope
        + "revision_id text NOT NULL, parent_revision_id text, manifest_artifact_id text NOT NULL, "
        "manifest_digest text NOT NULL, manifest_content bytea NOT NULL CHECK (octet_length(manifest_content)<=4194304), "
        "created_at timestamptz NOT NULL, "
        f"PRIMARY KEY ({keys},revision_id), UNIQUE ({keys},manifest_artifact_id), {workspace_fk}, "
        f"FOREIGN KEY ({keys},parent_revision_id) REFERENCES aep.workspace_revisions({keys},revision_id), "
        "CHECK (manifest_digest=encode(sha256(manifest_content),'hex'))",
        "workspace_revision_files": scope
        + "revision_id text NOT NULL, file_id text NOT NULL, logical_path text NOT NULL, artifact_id text NOT NULL, "
        f"PRIMARY KEY ({keys},revision_id,logical_path), "
        f"FOREIGN KEY ({keys},revision_id) REFERENCES aep.workspace_revisions({keys},revision_id), "
        f"FOREIGN KEY ({keys},file_id,artifact_id) REFERENCES aep.workspace_uploads({keys},file_id,artifact_id)",
    }
    for name, definition in tables.items():
        table = sql.Identifier("aep", name)
        connection.execute(sql.SQL("CREATE TABLE {} ({})").format(table, sql.SQL(definition)))
        connection.execute(sql.SQL("ALTER TABLE {} ENABLE ROW LEVEL SECURITY").format(table))
        connection.execute(sql.SQL("ALTER TABLE {} FORCE ROW LEVEL SECURITY").format(table))
        policy = (
            "tenant_id=nullif(current_setting('aep.tenant_id',true),'') AND "
            "application_project_id=nullif(current_setting('aep.project_id',true),'') AND "
            "EXISTS (SELECT 1 FROM aep.workspace_memberships m "
            f"WHERE m.tenant_id={name}.tenant_id AND m.application_project_id={name}.application_project_id "
            f"AND m.cloud_workspace_id={name}.cloud_workspace_id)"
        )
        connection.execute(
            sql.SQL("CREATE POLICY owned ON {} USING ({}) WITH CHECK ({})").format(
                table, sql.SQL(policy), sql.SQL(policy)
            )
        )
        permissions = (
            "SELECT,INSERT"
            if name in ("workspace_revisions", "workspace_revision_files")
            else "SELECT,INSERT,UPDATE"
        )
        connection.execute(
            sql.SQL("GRANT {} ON {} TO {}").format(
                sql.SQL(permissions), table, sql.Identifier(runtime)
            )
        )
    connection.execute(
        "CREATE UNIQUE INDEX workspace_upload_one_writer ON aep.workspace_upload_attempts "
        f"({keys},upload_id,purpose) WHERE state!='released' AND purpose!='download'"
    )
    connection.execute(
        "CREATE FUNCTION aep.workspace_upload_immutable() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
        "IF (to_jsonb(NEW)-ARRAY['file_id','record','custody','scan_intent','scan_handle','scan_observation',"
        "'put_state','scan_state','writer_quiescent','scan_quiescent','gc_state','committed','charge_state']) "
        "IS DISTINCT FROM (to_jsonb(OLD)-ARRAY['file_id','record','custody','scan_intent','scan_handle','scan_observation',"
        "'put_state','scan_state','writer_quiescent','scan_quiescent','gc_state','committed','charge_state']) "
        "OR (NEW.record-ARRAY['state','file_id','ready_artifact','blocking_codes']) IS DISTINCT FROM "
        "(OLD.record-ARRAY['state','file_id','ready_artifact','blocking_codes']) "
        "OR (OLD.custody IS NOT NULL AND NEW.custody IS DISTINCT FROM OLD.custody) "
        "OR (OLD.scan_intent IS NOT NULL AND NEW.scan_intent IS DISTINCT FROM OLD.scan_intent) "
        "OR (OLD.scan_handle IS NOT NULL AND NEW.scan_handle IS DISTINCT FROM OLD.scan_handle) "
        "OR (OLD.file_id IS NOT NULL AND NEW.file_id IS DISTINCT FROM OLD.file_id) "
        "OR (OLD.committed AND NOT NEW.committed) "
        "OR (OLD.scan_state='cleaned' AND NEW.scan_state!='cleaned') "
        "OR (OLD.gc_state!='retained' AND NEW.gc_state='retained') THEN "
        "RAISE EXCEPTION 'Upload identity is immutable'; END IF; RETURN NEW; END $$"
    )
    connection.execute(
        "CREATE TRIGGER workspace_upload_immutable BEFORE UPDATE ON aep.workspace_uploads "
        "FOR EACH ROW EXECUTE FUNCTION aep.workspace_upload_immutable()"
    )
    connection.execute(
        "CREATE FUNCTION aep.workspace_attempt_immutable() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
        "IF (to_jsonb(NEW)-ARRAY['state','worker_quiescent','spool_cleaned','context']) IS DISTINCT FROM "
        "(to_jsonb(OLD)-ARRAY['state','worker_quiescent','spool_cleaned','context']) "
        "OR (NEW.context-'spool') IS DISTINCT FROM (OLD.context-'spool') "
        "OR (OLD.context ? 'spool' AND NEW.context->'spool' IS DISTINCT FROM OLD.context->'spool') "
        "OR (OLD.state='released' AND NEW IS DISTINCT FROM OLD) "
        "OR (OLD.state='dispatched' AND NEW.state='prepared') THEN "
        "RAISE EXCEPTION 'Upload attempt identity is immutable'; END IF; RETURN NEW; END $$"
    )
    connection.execute(
        "CREATE TRIGGER workspace_attempt_immutable BEFORE UPDATE ON aep.workspace_upload_attempts "
        "FOR EACH ROW EXECUTE FUNCTION aep.workspace_attempt_immutable()"
    )
    connection.execute(
        "CREATE TABLE aep.workspace_upload_capacity (kind text NOT NULL CHECK (kind IN ('transfer','scan')), "
        "binding_id text NOT NULL, slots integer NOT NULL DEFAULT 0, bytes bigint NOT NULL DEFAULT 0, "
        "PRIMARY KEY(kind,binding_id), CHECK (slots>=0 AND slots<=CASE WHEN kind='transfer' THEN 2 ELSE 1 END), "
        "CHECK (bytes>=0 AND bytes<=CASE WHEN kind='transfer' THEN 209715200 ELSE 0 END))"
    )
    connection.execute("ALTER TABLE aep.workspace_upload_capacity ENABLE ROW LEVEL SECURITY")
    connection.execute("ALTER TABLE aep.workspace_upload_capacity FORCE ROW LEVEL SECURITY")
    connection.execute(
        "CREATE POLICY approved_binding ON aep.workspace_upload_capacity USING "
        "(binding_id=nullif(current_setting('aep.upload_capacity_binding',true),'')) WITH CHECK "
        "(binding_id=nullif(current_setting('aep.upload_capacity_binding',true),''))"
    )
    connection.execute(
        sql.SQL("GRANT SELECT,INSERT,UPDATE ON aep.workspace_upload_capacity TO {}").format(
            sql.Identifier(runtime)
        )
    )
    connection.execute(
        "ALTER TABLE aep.cloud_workspaces ADD COLUMN head_revision_id text, "
        "ADD CONSTRAINT workspace_upload_head_record CHECK ((record->>'head_revision_id') IS NOT DISTINCT FROM head_revision_id), "
        f"ADD CONSTRAINT workspace_upload_head FOREIGN KEY ({keys},head_revision_id) REFERENCES aep.workspace_revisions({keys},revision_id)"
    )
    connection.execute(
        "CREATE POLICY owned_head_update ON aep.cloud_workspaces FOR UPDATE USING "
        "(tenant_id=nullif(current_setting('aep.tenant_id',true),'') AND "
        "application_project_id=nullif(current_setting('aep.project_id',true),'') AND "
        "owner_principal_id=nullif(current_setting('aep.principal_id',true),''))"
    )
    connection.execute(
        sql.SQL("GRANT UPDATE(record,head_revision_id) ON aep.cloud_workspaces TO {}").format(
            sql.Identifier(runtime)
        )
    )
    connection.execute(
        "CREATE FUNCTION aep.workspace_only_head() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
        "IF (NEW.record-'head_revision_id') IS DISTINCT FROM (OLD.record-'head_revision_id') THEN "
        "RAISE EXCEPTION 'Workspace metadata is immutable'; END IF; RETURN NEW; END $$"
    )
    connection.execute(
        "CREATE TRIGGER workspace_only_head BEFORE UPDATE ON aep.cloud_workspaces "
        "FOR EACH ROW EXECUTE FUNCTION aep.workspace_only_head()"
    )
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES (13)").format(ledger))
