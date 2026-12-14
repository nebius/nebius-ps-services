"""Migration 44: empty private workspace suspension and child-writer fences."""

from psycopg import sql

CHILDREN = (
    "workspace_memberships",
    "workspace_capability_selections",
    "workspace_upload_quota",
    "workspace_uploads",
    "workspace_upload_attempts",
    "workspace_revisions",
    "workspace_revision_files",
    "workspace_specifications",
    "workspace_specification_assessments",
    "workspace_specification_acceptances",
)


def migrate_workspace_lifecycle(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=44").format(ledger)
    ).fetchone():
        return
    if not connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=43").format(ledger)
    ).fetchone():
        raise ValueError("Workspace lifecycle requires migration 43")
    connection.execute("LOCK TABLE aep.cloud_workspaces IN ACCESS EXCLUSIVE MODE")
    owner = connection.execute(
        "SELECT pg_get_userbyid(relowner)=current_user,relrowsecurity,relforcerowsecurity "
        "FROM pg_class WHERE oid='aep.cloud_workspaces'::regclass"
    ).fetchone()
    if owner != (True, True, True):
        raise ValueError("Workspace lifecycle requires the checked forced-RLS owner")
    connection.execute("ALTER TABLE aep.cloud_workspaces NO FORCE ROW LEVEL SECURITY")
    previous = connection.execute("SHOW row_security").fetchone()[0]
    connection.execute("SET LOCAL row_security=off")
    if connection.execute(
        "SELECT 1 FROM aep.cloud_workspaces WHERE record->>'state' IS DISTINCT FROM 'active' "
        "OR record->'lifecycle_revision' IS DISTINCT FROM '0'::jsonb "
        "OR record->>'visibility' IS DISTINCT FROM 'private' LIMIT 1"
    ).fetchone():
        raise ValueError("Workspace predecessor has an unrecognized lifecycle")
    connection.execute("SELECT set_config('row_security',%s,true)", (previous,))
    connection.execute("ALTER TABLE aep.cloud_workspaces FORCE ROW LEVEL SECURITY")
    connection.execute("""
        CREATE TABLE aep.workspace_suspensions (
          tenant_id text NOT NULL, application_project_id text NOT NULL, cloud_workspace_id text NOT NULL,
          principal_id text NOT NULL, operation_id text NOT NULL, record jsonb NOT NULL,
          PRIMARY KEY(tenant_id,application_project_id,cloud_workspace_id),
          UNIQUE(tenant_id,application_project_id,operation_id),
          FOREIGN KEY(tenant_id,application_project_id,cloud_workspace_id)
            REFERENCES aep.cloud_workspaces(tenant_id,application_project_id,cloud_workspace_id),
          FOREIGN KEY(tenant_id,principal_id) REFERENCES aep.principals(tenant_id,principal_id),
          FOREIGN KEY(tenant_id,operation_id) REFERENCES aep.access_audit(tenant_id,event_id),
          CHECK(record=jsonb_build_object('tenant_id',tenant_id,'application_project_id',application_project_id,
            'operation_id',operation_id,'kind','workspace_lifecycle','target_id',cloud_workspace_id,
            'originating_operation_id','change_workspace_lifecycle','originating_principal_id',principal_id,
            'state','succeeded','result_artifact_id',NULL,'reason_code',NULL,
            'created_at',record->>'created_at','updated_at',record->>'created_at')
            AND (record->>'created_at')::timestamptz IS NOT NULL)
        )
    """)
    absent = " AND ".join(
        f"NOT EXISTS(SELECT 1 FROM aep.{table} WHERE tenant_id=t AND application_project_id=p AND cloud_workspace_id=w)"
        for table in CHILDREN[2:]
    )
    # VOLATILE gives each query a fresh snapshot after the caller's workspace lock.
    # Initial membership/selection must be exact; all other history is excluded.
    connection.execute(
        """
        CREATE FUNCTION aep.workspace_empty_initial(t text,p text,w text) RETURNS boolean
        LANGUAGE sql VOLATILE SET search_path=pg_catalog,aep AS $$
        SELECT EXISTS(SELECT 1 FROM aep.cloud_workspaces h WHERE h.tenant_id=t AND h.application_project_id=p
          AND h.cloud_workspace_id=w AND h.owner_principal_id=nullif(current_setting('aep.principal_id',true),'')
          AND h.record->>'state'='active' AND h.record->>'visibility'='private'
          AND h.record->'lifecycle_revision'='0'::jsonb AND h.head_revision_id IS NULL
          AND h.record->'head_revision_id'='null'::jsonb AND h.record->'accepted_specification_head'='null'::jsonb
          AND h.capability_selection_revision=1
          AND EXISTS(SELECT 1 FROM aep.workspace_memberships m WHERE m.tenant_id=t AND m.application_project_id=p
            AND m.cloud_workspace_id=w AND m.owner_principal_id=h.owner_principal_id AND m.revision=0
            AND m.record=jsonb_build_object('tenant_id',t,'application_project_id',p,'cloud_workspace_id',w,
              'revision',0,'members',jsonb_build_array(jsonb_build_object('principal_id',h.owner_principal_id,'role','owner'))))
          AND EXISTS(SELECT 1 FROM aep.workspace_capability_selections s WHERE s.tenant_id=t AND s.application_project_id=p
            AND s.cloud_workspace_id=w AND s.revision=1 AND s.record=jsonb_build_object('tenant_id',t,
              'application_project_id',p,'cloud_workspace_id',w,'revision',1,'denial_generation',0,
              'installation_ids','[]'::jsonb,'tool_selections','[]'::jsonb,'digest',s.record->>'digest')
            AND s.record->>'digest'=encode(sha256(convert_to(
              '{"application_project_id":' || to_json(p)::text || ',"cloud_workspace_id":' || to_json(w)::text ||
              ',"denial_generation":0,"installation_ids":[],"revision":1,"tenant_id":' || to_json(t)::text ||
              ',"tool_selections":[]}', 'UTF8')),'hex'))
          AND NOT EXISTS(SELECT 1 FROM aep.workspace_capability_selections s WHERE s.tenant_id=t
            AND s.application_project_id=p AND s.cloud_workspace_id=w AND s.revision<>1)) AND
        """
        + absent
        + " $$"
    )
    connection.execute("""
        CREATE FUNCTION aep.check_workspace_suspension() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,aep AS $$
        DECLARE h aep.cloud_workspaces%ROWTYPE; event jsonb; metadata jsonb; outbox jsonb; expected jsonb;
        BEGIN
          IF TG_OP<>'INSERT' THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Workspace suspension is immutable'; END IF;
          SELECT * INTO h FROM aep.cloud_workspaces WHERE tenant_id=NEW.tenant_id
            AND application_project_id=NEW.application_project_id AND cloud_workspace_id=NEW.cloud_workspace_id FOR UPDATE;
          IF h.cloud_workspace_id IS NULL OR h.owner_principal_id IS DISTINCT FROM NEW.principal_id
            OR NOT aep.workspace_empty_initial(NEW.tenant_id,NEW.application_project_id,NEW.cloud_workspace_id) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Workspace is not the empty initial private producer';
          END IF;
          SELECT a.record,a.metadata INTO event,metadata FROM aep.access_audit a WHERE a.tenant_id=NEW.tenant_id
            AND a.application_project_id=NEW.application_project_id AND a.event_id=NEW.operation_id;
          SELECT o.record INTO outbox FROM aep.access_outbox o WHERE o.tenant_id=NEW.tenant_id
            AND o.application_project_id=NEW.application_project_id AND o.event_id=NEW.operation_id;
          expected=jsonb_build_object('event_id',NEW.operation_id,'tenant_id',NEW.tenant_id,'actor_id',NEW.principal_id,
            'operation','change_workspace_lifecycle','outcome','succeeded','resource_id',NEW.cloud_workspace_id,
            'revision',1,'occurred_at',NEW.record->>'created_at','changed_permissions','[]'::jsonb);
          IF event IS DISTINCT FROM expected OR metadata IS DISTINCT FROM jsonb_build_object('application_project_id',NEW.application_project_id)
            OR outbox IS DISTINCT FROM (expected || metadata) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Workspace suspension journals differ';
          END IF;
          RETURN NEW;
        END $$
    """)
    connection.execute("""
        CREATE OR REPLACE FUNCTION aep.workspace_only_head() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,aep AS $$
        DECLARE fenced boolean;
        BEGIN
          SELECT EXISTS(SELECT 1 FROM aep.workspace_suspensions WHERE tenant_id=OLD.tenant_id
            AND application_project_id=OLD.application_project_id AND cloud_workspace_id=OLD.cloud_workspace_id) INTO fenced;
          IF fenced THEN
            IF OLD.record->>'state'<>'active' OR NEW.record IS DISTINCT FROM
              (OLD.record || '{"state":"suspended","lifecycle_revision":1}'::jsonb)
              OR (to_jsonb(NEW)-'record') IS DISTINCT FROM (to_jsonb(OLD)-'record') THEN
              RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Workspace suspension is sticky';
            END IF;
          ELSIF OLD.record->>'state'<>'active' OR NEW.record->>'state'<>'active'
            OR (NEW.record-'head_revision_id'-'accepted_specification_head') IS DISTINCT FROM
              (OLD.record-'head_revision_id'-'accepted_specification_head') THEN
            RAISE EXCEPTION 'Workspace metadata is immutable';
          END IF;
          RETURN NEW;
        END $$
    """)
    connection.execute("""
        CREATE FUNCTION aep.guard_workspace_lifecycle_initial() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,aep AS $$
        BEGIN
          IF TG_OP='DELETE' THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Workspace metadata is retained';
          END IF;
          IF NEW.record->>'state' IS DISTINCT FROM 'active' OR NEW.record->'lifecycle_revision' IS DISTINCT FROM '0'::jsonb THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Workspace requires the active initial lifecycle';
          END IF;
          RETURN NEW;
        END $$
    """)
    connection.execute("""
        CREATE FUNCTION aep.guard_workspace_child_lifecycle() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,aep AS $$
        DECLARE target jsonb; head jsonb;
        BEGIN
          IF TG_OP='DELETE' THEN target=to_jsonb(OLD); ELSE target=to_jsonb(NEW); END IF;
          IF TG_OP='UPDATE' AND (target->'tenant_id',target->'application_project_id',target->'cloud_workspace_id')
            IS DISTINCT FROM (to_jsonb(OLD)->'tenant_id',to_jsonb(OLD)->'application_project_id',to_jsonb(OLD)->'cloud_workspace_id') THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Workspace child scope is immutable';
          END IF;
          SELECT record INTO head FROM aep.cloud_workspaces WHERE tenant_id=target->>'tenant_id'
            AND application_project_id=target->>'application_project_id' AND cloud_workspace_id=target->>'cloud_workspace_id' FOR UPDATE;
          IF head IS NULL OR head->>'state' IS DISTINCT FROM 'active' OR EXISTS(
            SELECT 1 FROM aep.workspace_suspensions WHERE tenant_id=target->>'tenant_id'
              AND application_project_id=target->>'application_project_id' AND cloud_workspace_id=target->>'cloud_workspace_id') THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Workspace is fenced against child writes';
          END IF;
          IF TG_OP='DELETE' THEN RETURN OLD; END IF; RETURN NEW;
        END $$
    """)
    connection.execute("""
        CREATE FUNCTION aep.complete_workspace_suspension() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,aep AS $$
        BEGIN
          IF NOT EXISTS(SELECT 1 FROM aep.cloud_workspaces WHERE tenant_id=NEW.tenant_id
            AND application_project_id=NEW.application_project_id AND cloud_workspace_id=NEW.cloud_workspace_id
            AND owner_principal_id=NEW.principal_id AND record->>'state'='suspended'
            AND record->'lifecycle_revision'='1'::jsonb AND head_revision_id IS NULL
            AND record->'accepted_specification_head'='null'::jsonb) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Workspace suspension lacks its terminal head';
          END IF;
          RETURN NULL;
        END $$
    """)
    connection.execute("""
        CREATE FUNCTION aep.complete_workspace_lifecycle_journal() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,aep AS $$
        BEGIN
          IF NOT EXISTS(SELECT 1 FROM aep.workspace_suspensions WHERE tenant_id=NEW.tenant_id
            AND application_project_id=NEW.application_project_id AND operation_id=NEW.event_id
            AND principal_id=NEW.record->>'actor_id' AND cloud_workspace_id=NEW.record->>'resource_id') THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Workspace lifecycle journal lacks its fence';
          END IF;
          RETURN NULL;
        END $$
    """)
    connection.execute("""
        CREATE FUNCTION aep.guard_workspace_lifecycle_journal() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,aep AS $$
        BEGIN
          IF OLD.record->>'operation'='change_workspace_lifecycle' OR
            (TG_OP='UPDATE' AND NEW.record->>'operation'='change_workspace_lifecycle') THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Workspace lifecycle journal is immutable';
          END IF;
          IF TG_OP='DELETE' THEN RETURN OLD; END IF; RETURN NEW;
        END $$
    """)
    connection.execute("""
        CREATE FUNCTION aep.check_workspace_lifecycle_outbox() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,aep AS $$
        DECLARE event jsonb; metadata jsonb;
        BEGIN
          SELECT a.record,a.metadata INTO event,metadata FROM aep.access_audit a WHERE a.tenant_id=NEW.tenant_id
            AND a.application_project_id=NEW.application_project_id AND a.event_id=NEW.event_id;
          IF (NEW.record->>'operation'='change_workspace_lifecycle' OR event->>'operation'='change_workspace_lifecycle')
            AND NEW.record IS DISTINCT FROM (event || metadata) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Workspace lifecycle outbox differs';
          END IF;
          RETURN NEW;
        END $$
    """)
    for function in (
        "check_workspace_suspension",
        "guard_workspace_lifecycle_initial",
        "guard_workspace_child_lifecycle",
        "complete_workspace_suspension",
        "complete_workspace_lifecycle_journal",
        "guard_workspace_lifecycle_journal",
        "check_workspace_lifecycle_outbox",
    ):
        connection.execute(
            sql.SQL("REVOKE ALL ON FUNCTION aep.{}() FROM PUBLIC").format(sql.Identifier(function))
        )
    connection.execute(
        "REVOKE ALL ON FUNCTION aep.workspace_empty_initial(text,text,text) FROM PUBLIC"
    )
    connection.execute(
        sql.SQL(
            "GRANT EXECUTE ON FUNCTION aep.workspace_empty_initial(text,text,text) TO {}"
        ).format(sql.Identifier(runtime))
    )
    for table, name, timing, function in (
        (
            "workspace_suspensions",
            "workspace_suspension_immutable",
            "BEFORE INSERT OR UPDATE OR DELETE",
            "check_workspace_suspension",
        ),
        (
            "cloud_workspaces",
            "workspace_initial_lifecycle",
            "BEFORE INSERT OR DELETE",
            "guard_workspace_lifecycle_initial",
        ),
        (
            "access_outbox",
            "workspace_lifecycle_outbox",
            "BEFORE INSERT",
            "check_workspace_lifecycle_outbox",
        ),
        *(
            (
                child,
                "workspace_child_lifecycle",
                "BEFORE UPDATE OR DELETE"
                if child == "workspace_memberships"
                else "BEFORE INSERT OR UPDATE OR DELETE",
                "guard_workspace_child_lifecycle",
            )
            for child in CHILDREN
        ),
    ):
        connection.execute(
            sql.SQL("CREATE TRIGGER {} {} ON aep.{} FOR EACH ROW EXECUTE FUNCTION aep.{}()").format(
                sql.Identifier(name),
                sql.SQL(timing),
                sql.Identifier(table),
                sql.Identifier(function),
            )
        )
    connection.execute(
        "CREATE CONSTRAINT TRIGGER workspace_suspension_complete AFTER INSERT ON aep.workspace_suspensions DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION aep.complete_workspace_suspension()"
    )
    # The initial membership makes the newly inserted workspace visible under
    # its existing RLS policy. Its creator already owns the new workspace lock.
    connection.execute(
        "CREATE CONSTRAINT TRIGGER workspace_initial_member_lifecycle AFTER INSERT ON aep.workspace_memberships DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION aep.guard_workspace_child_lifecycle()"
    )
    for table in ("access_audit", "access_outbox"):
        connection.execute(
            sql.SQL(
                "CREATE CONSTRAINT TRIGGER workspace_lifecycle_complete AFTER INSERT ON aep.{} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW WHEN (NEW.record->>'operation'='change_workspace_lifecycle') EXECUTE FUNCTION aep.complete_workspace_lifecycle_journal()"
            ).format(sql.Identifier(table))
        )
        connection.execute(
            sql.SQL(
                "CREATE TRIGGER workspace_lifecycle_journal_immutable BEFORE UPDATE OR DELETE ON aep.{} FOR EACH ROW EXECUTE FUNCTION aep.guard_workspace_lifecycle_journal()"
            ).format(sql.Identifier(table))
        )
    connection.execute("ALTER TABLE aep.workspace_suspensions ENABLE ROW LEVEL SECURITY")
    connection.execute("ALTER TABLE aep.workspace_suspensions FORCE ROW LEVEL SECURITY")
    connection.execute(
        "CREATE POLICY scoped ON aep.workspace_suspensions USING (tenant_id=nullif(current_setting('aep.tenant_id',true),'') AND application_project_id=nullif(current_setting('aep.project_id',true),'') AND principal_id=nullif(current_setting('aep.principal_id',true),'')) WITH CHECK (tenant_id=nullif(current_setting('aep.tenant_id',true),'') AND application_project_id=nullif(current_setting('aep.project_id',true),'') AND principal_id=nullif(current_setting('aep.principal_id',true),''))"
    )
    connection.execute(
        sql.SQL("GRANT SELECT,INSERT ON aep.workspace_suspensions TO {}").format(
            sql.Identifier(runtime)
        )
    )
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES(44)").format(ledger))
