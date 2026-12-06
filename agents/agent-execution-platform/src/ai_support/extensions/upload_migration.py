"""Application migration 46: bounded inert extension quarantine custody."""

from psycopg import sql


def migrate_extension_uploads(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=46").format(ledger)
    ).fetchone():
        return
    tables = {
        "extension_quarantine_pool": "singleton boolean PRIMARY KEY CHECK (singleton), "
        "configuration jsonb NOT NULL, byte_limit bigint NOT NULL CHECK (byte_limit>=52428800), "
        "object_limit integer NOT NULL CHECK (object_limit>0), transfer_limit integer NOT NULL CHECK (transfer_limit>0), "
        "objects integer NOT NULL DEFAULT 0 CHECK (objects>=0 AND objects<=object_limit), "
        "bytes bigint NOT NULL DEFAULT 0 CHECK (bytes>=0 AND bytes<=byte_limit), "
        "transfers integer NOT NULL DEFAULT 0 CHECK (transfers>=0 AND transfers<=transfer_limit), "
        "CHECK (bytes=objects::bigint*52428800)",
        "extension_uploads": "tenant_id text NOT NULL, application_project_id text, "
        "artifact_id text NOT NULL, principal_id text NOT NULL, retry_key text NOT NULL, "
        "created_at timestamptz NOT NULL, expires_at timestamptz NOT NULL CHECK (expires_at>created_at), "
        "intent jsonb, version text, receipt jsonb, "
        "put_state text NOT NULL DEFAULT 'receiving' CHECK (put_state IN ('receiving','prepared','dispatched','stored','failed')), "
        "writer_settled boolean NOT NULL DEFAULT false, "
        "gc_state text NOT NULL DEFAULT 'retained' CHECK (gc_state IN ('retained','retiring','deleted')), "
        "charged boolean NOT NULL DEFAULT true, referenced boolean NOT NULL DEFAULT false, "
        "PRIMARY KEY (tenant_id,artifact_id), "
        "UNIQUE NULLS NOT DISTINCT (tenant_id,application_project_id,principal_id,retry_key), "
        "FOREIGN KEY (tenant_id) REFERENCES aep.tenants(tenant_id), "
        "FOREIGN KEY (tenant_id,application_project_id) REFERENCES aep.access_projects(tenant_id,application_project_id), "
        "FOREIGN KEY (tenant_id,principal_id) REFERENCES aep.principals(tenant_id,principal_id), "
        "CHECK (put_state NOT IN ('prepared','dispatched','stored') OR intent IS NOT NULL), "
        "CHECK (receipt IS NULL OR (put_state='stored' AND version IS NOT NULL)), "
        "CHECK (NOT referenced OR (gc_state='retained' AND charged AND receipt IS NOT NULL)), "
        "CHECK (charged OR (gc_state='deleted' AND writer_settled)), "
        "CHECK (version IS NULL OR (version!='null' AND length(version) BETWEEN 1 AND 1024))",
        "extension_upload_attempts": "tenant_id text NOT NULL, application_project_id text, "
        "artifact_id text NOT NULL, worker text NOT NULL, purpose text NOT NULL CHECK (purpose IN ('upload','retry','collect')), "
        "created_at timestamptz NOT NULL, deadline timestamptz NOT NULL, spool jsonb, "
        "released boolean NOT NULL DEFAULT false, needs_retained boolean NOT NULL DEFAULT true, "
        "PRIMARY KEY (tenant_id,worker), FOREIGN KEY (tenant_id,artifact_id) REFERENCES aep.extension_uploads(tenant_id,artifact_id), "
        "CHECK (deadline>created_at AND deadline<=created_at+interval '600 seconds')",
    }
    for name, definition in tables.items():
        table = sql.Identifier("aep", name)
        connection.execute(sql.SQL("CREATE TABLE {} ({})").format(table, sql.SQL(definition)))
        connection.execute(sql.SQL("ALTER TABLE {} ENABLE ROW LEVEL SECURITY").format(table))
        connection.execute(sql.SQL("ALTER TABLE {} FORCE ROW LEVEL SECURITY").format(table))
        policy = (
            "current_setting('aep.extension_pool',true)='quarantine-v1'"
            if name == "extension_quarantine_pool"
            else "tenant_id=nullif(current_setting('aep.tenant_id',true),'') AND "
            "application_project_id IS NOT DISTINCT FROM nullif(current_setting('aep.project_id',true),'')"
        )
        connection.execute(
            sql.SQL("CREATE POLICY owned ON {} USING ({}) WITH CHECK ({})").format(
                table, sql.SQL(policy), sql.SQL(policy)
            )
        )
        connection.execute(
            sql.SQL("GRANT {} ON {} TO {}").format(
                sql.SQL(
                    "SELECT,INSERT"
                    if name == "extension_quarantine_pool"
                    else "SELECT,INSERT,UPDATE"
                ),
                table,
                sql.Identifier(runtime),
            )
        )
    connection.execute(
        "CREATE UNIQUE INDEX extension_upload_active ON aep.extension_upload_attempts "
        "(tenant_id,artifact_id) WHERE NOT released"
    )
    # PostgreSQL requires UPDATE on at least one column for SELECT FOR UPDATE.
    # Only the immutable, CHECK-constrained singleton key is exposed for locking;
    # the runtime receives no UPDATE privilege on counters or configuration.
    connection.execute(
        sql.SQL("GRANT UPDATE(singleton) ON aep.extension_quarantine_pool TO {}").format(
            sql.Identifier(runtime)
        )
    )
    connection.execute(
        "CREATE FUNCTION aep.extension_upload_immutable() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
        "IF TG_TABLE_NAME='extension_quarantine_pool' THEN "
        "IF (to_jsonb(NEW)-ARRAY['objects','bytes','transfers']) IS DISTINCT FROM "
        "(to_jsonb(OLD)-ARRAY['objects','bytes','transfers']) THEN RAISE EXCEPTION 'Quarantine configuration is immutable'; END IF; "
        "ELSIF TG_TABLE_NAME='extension_upload_attempts' THEN "
        "IF (to_jsonb(NEW)-ARRAY['spool','released']) IS DISTINCT FROM (to_jsonb(OLD)-ARRAY['spool','released']) "
        "OR (OLD.spool IS NOT NULL AND NEW.spool IS DISTINCT FROM OLD.spool) "
        "OR (OLD.released AND NOT NEW.released) THEN RAISE EXCEPTION 'Quarantine attempt is immutable'; END IF; "
        "ELSE "
        "IF (to_jsonb(NEW)-ARRAY['intent','version','receipt','put_state','writer_settled','gc_state','charged','referenced']) "
        "IS DISTINCT FROM (to_jsonb(OLD)-ARRAY['intent','version','receipt','put_state','writer_settled','gc_state','charged','referenced']) "
        "OR (OLD.intent IS NOT NULL AND NEW.intent IS DISTINCT FROM OLD.intent) "
        "OR (OLD.version IS NOT NULL AND NEW.version IS DISTINCT FROM OLD.version) "
        "OR (OLD.receipt IS NOT NULL AND NEW.receipt IS DISTINCT FROM OLD.receipt) "
        "OR (OLD.writer_settled AND NOT NEW.writer_settled) OR (NOT OLD.charged AND NEW.charged) "
        "OR (OLD.gc_state!='retained' AND NEW.gc_state='retained') "
        "OR (OLD.gc_state='deleted' AND NEW.gc_state!='deleted') "
        "OR (OLD.put_state IN ('dispatched','stored','failed') AND NEW.put_state IN ('receiving','prepared')) "
        "OR (OLD.put_state IN ('stored','failed') AND NEW.put_state!=OLD.put_state) "
        "THEN RAISE EXCEPTION 'Quarantine identity is immutable'; END IF; END IF; RETURN NEW; END $$"
    )
    for name in tables:
        connection.execute(
            sql.SQL(
                "CREATE TRIGGER immutable BEFORE UPDATE ON {} FOR EACH ROW "
                "EXECUTE FUNCTION aep.extension_upload_immutable()"
            ).format(sql.Identifier("aep", name))
        )
    connection.execute(
        "CREATE FUNCTION aep.extension_quarantine_initial() RETURNS trigger LANGUAGE plpgsql "
        "SET search_path=pg_catalog AS $$ BEGIN "
        "IF TG_TABLE_NAME='extension_quarantine_pool' THEN "
        "IF NEW.objects!=0 OR NEW.bytes!=0 OR NEW.transfers!=0 THEN "
        "RAISE EXCEPTION 'Quarantine pool must start empty'; END IF; "
        "ELSIF TG_TABLE_NAME='extension_uploads' THEN "
        "IF NEW.put_state!='receiving' OR NEW.intent IS NOT NULL OR NEW.version IS NOT NULL "
        "OR NEW.receipt IS NOT NULL OR NEW.writer_settled OR NEW.gc_state!='retained' "
        "OR NOT NEW.charged OR NEW.referenced THEN RAISE EXCEPTION 'Invalid initial quarantine upload'; END IF; "
        "ELSE "
        "IF NEW.released OR NEW.spool IS NOT NULL THEN RAISE EXCEPTION 'Invalid initial quarantine attempt'; END IF; "
        "SELECT u.charged INTO NEW.needs_retained FROM aep.extension_uploads u WHERE u.tenant_id=NEW.tenant_id "
        "AND u.artifact_id=NEW.artifact_id AND u.application_project_id IS NOT DISTINCT FROM NEW.application_project_id FOR UPDATE; "
        "IF NOT FOUND THEN RAISE EXCEPTION 'Quarantine attempt parent scope mismatch' USING ERRCODE='23503'; END IF; "
        "IF NOT NEW.needs_retained AND NEW.purpose!='retry' THEN "
        "RAISE EXCEPTION 'Retired quarantine accepts only metadata retry' USING ERRCODE='23514'; END IF; "
        "END IF; RETURN NEW; END $$"
    )
    for name in tables:
        connection.execute(
            sql.SQL(
                "CREATE TRIGGER initial BEFORE INSERT ON {} FOR EACH ROW "
                "EXECUTE FUNCTION aep.extension_quarantine_initial()"
            ).format(sql.Identifier("aep", name))
        )
    # The runtime cannot edit global counters. These fixed, owner-executed
    # transitions account every scoped row mutation without bypassing FORCE RLS.
    connection.execute(
        "CREATE FUNCTION aep.extension_quarantine_account() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER "
        "SET search_path=pg_catalog AS $$ DECLARE delta integer; BEGIN "
        "IF TG_TABLE_NAME='extension_uploads' THEN "
        "delta:=CASE WHEN TG_OP='INSERT' THEN 1 ELSE NEW.charged::integer-OLD.charged::integer END; "
        "IF delta=0 THEN RETURN NEW; END IF; "
        "UPDATE aep.extension_quarantine_pool SET objects=objects+delta,bytes=bytes+delta::bigint*52428800 WHERE singleton; "
        "ELSE "
        "delta:=CASE WHEN TG_OP='INSERT' THEN 1 ELSE OLD.released::integer-NEW.released::integer END; "
        "IF delta=0 THEN RETURN NEW; END IF; "
        "UPDATE aep.extension_quarantine_pool SET transfers=transfers+delta WHERE singleton; "
        "END IF; IF NOT FOUND THEN RAISE EXCEPTION 'Quarantine accounting pool unavailable'; END IF; "
        "RETURN NEW; END $$"
    )
    connection.execute("REVOKE ALL ON FUNCTION aep.extension_quarantine_account() FROM PUBLIC")
    for name in ("extension_uploads", "extension_upload_attempts"):
        connection.execute(
            sql.SQL(
                "CREATE TRIGGER account AFTER INSERT OR UPDATE ON {} FOR EACH ROW "
                "EXECUTE FUNCTION aep.extension_quarantine_account()"
            ).format(sql.Identifier("aep", name))
        )
    connection.execute(
        "CREATE FUNCTION aep.extension_quarantine_release_guard() RETURNS trigger LANGUAGE plpgsql "
        "SET search_path=pg_catalog AS $$ DECLARE retained boolean; BEGIN "
        "IF nullif(current_setting('aep.tenant_id',true),'') IS DISTINCT FROM NEW.tenant_id "
        "OR nullif(current_setting('aep.project_id',true),'') IS DISTINCT FROM NEW.application_project_id THEN "
        "RAISE EXCEPTION 'Quarantine commit scope changed' USING ERRCODE='23514'; END IF; "
        "SELECT charged INTO retained FROM aep.extension_uploads WHERE tenant_id=NEW.tenant_id AND artifact_id=NEW.artifact_id; "
        "IF NOT FOUND THEN RAISE EXCEPTION 'Quarantine commit parent unavailable' USING ERRCODE='23514'; END IF; "
        "IF NOT retained AND EXISTS (SELECT 1 FROM aep.extension_upload_attempts "
        "WHERE tenant_id=NEW.tenant_id AND artifact_id=NEW.artifact_id AND needs_retained AND NOT released) THEN "
        "RAISE EXCEPTION 'Quarantine custody still active' USING ERRCODE='23514'; END IF; RETURN NULL; END $$"
    )
    for name in ("extension_uploads", "extension_upload_attempts"):
        connection.execute(
            sql.SQL(
                "CREATE CONSTRAINT TRIGGER custody_release AFTER INSERT OR UPDATE ON {} "
                "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION aep.extension_quarantine_release_guard()"
            ).format(sql.Identifier("aep", name))
        )
    connection.execute(sql.SQL("INSERT INTO {} (version) VALUES (46)").format(ledger))
