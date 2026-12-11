"""M48: suspend retained private content only after positive upload quiescence."""

from psycopg import sql


def migrate_retained_workspace_lifecycle(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=48").format(ledger)
    ).fetchone():
        return
    if connection.execute(
        sql.SQL("SELECT count(*) FROM {} WHERE version IN (44,47)").format(ledger)
    ).fetchone() != (2,):
        raise ValueError("Retained workspace lifecycle requires migrations 44 and 47")
    connection.execute("LOCK TABLE aep.cloud_workspaces IN ACCESS EXCLUSIVE MODE")
    if connection.execute(
        "SELECT pg_get_userbyid(relowner)=current_user,relrowsecurity,relforcerowsecurity "
        "FROM pg_class WHERE oid='aep.cloud_workspaces'::regclass"
    ).fetchone() != (True, True, True):
        raise ValueError("Retained workspace lifecycle requires the checked forced-RLS owner")
    # Caller locks the workspace first. VOLATILE queries observe child commits
    # that completed while that lock was awaited, including direct SQL writers.
    connection.execute("""
        CREATE FUNCTION aep.workspace_suspendable(t text,p text,w text) RETURNS boolean
        LANGUAGE sql VOLATILE SET search_path=pg_catalog,aep AS $$
        SELECT EXISTS(SELECT 1 FROM aep.cloud_workspaces h WHERE h.tenant_id=t AND h.application_project_id=p
          AND h.cloud_workspace_id=w AND h.owner_principal_id=nullif(current_setting('aep.principal_id',true),'')
          AND h.record->>'state'='active' AND h.record->>'visibility'='private'
          AND h.record->'lifecycle_revision'='0'::jsonb AND h.capability_selection_revision=1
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
            AND s.application_project_id=p AND s.cloud_workspace_id=w AND s.revision<>1))
        AND NOT EXISTS(SELECT 1 FROM aep.workspace_upload_attempts a WHERE a.tenant_id=t
          AND a.application_project_id=p AND a.cloud_workspace_id=w
          AND (a.state<>'released' OR NOT a.worker_quiescent OR NOT a.spool_cleaned))
        AND NOT EXISTS(SELECT 1 FROM aep.workspace_uploads u WHERE u.tenant_id=t
          AND u.application_project_id=p AND u.cloud_workspace_id=w AND NOT COALESCE(
            (u.gc_state='retained' AND u.charge_state IN ('reserved','retained')
              AND u.put_state='verified' AND jsonb_typeof(u.custody)='object'
              AND u.writer_quiescent AND u.scan_state='cleaned' AND u.scan_quiescent)
            OR (u.gc_state='deleted' AND u.charge_state='released' AND NOT u.committed
              AND (u.scan_state='new' OR u.scan_quiescent)
              AND NOT EXISTS(SELECT 1 FROM aep.workspace_revision_files f WHERE f.tenant_id=t
                AND f.application_project_id=p AND f.cloud_workspace_id=w AND f.artifact_id=u.artifact_id)
              AND ((u.custody IS NULL AND (u.put_state IN ('new','prepared')
                    OR (u.put_state='rejected' AND u.writer_quiescent)))
                OR (jsonb_typeof(u.custody)='object' AND u.writer_quiescent
                  AND EXISTS(SELECT 1 FROM aep.workspace_upload_attempts a WHERE a.tenant_id=t
                    AND a.application_project_id=p AND a.cloud_workspace_id=w AND a.upload_id=u.upload_id
                    AND a.purpose='gc' AND a.state='released' AND a.worker_quiescent AND a.spool_cleaned)))),
            false))
        $$
    """)
    connection.execute(
        "REVOKE ALL ON FUNCTION aep.workspace_suspendable(text,text,text) FROM PUBLIC"
    )
    connection.execute(
        sql.SQL("GRANT EXECUTE ON FUNCTION aep.workspace_suspendable(text,text,text) TO {}").format(
            sql.Identifier(runtime)
        )
    )
    connection.execute("""
        CREATE OR REPLACE FUNCTION aep.check_workspace_suspension() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,aep AS $$
        DECLARE h aep.cloud_workspaces%ROWTYPE; event jsonb; metadata jsonb; outbox jsonb; expected jsonb;
        BEGIN
          IF TG_OP<>'INSERT' THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Workspace suspension is immutable'; END IF;
          SELECT * INTO h FROM aep.cloud_workspaces WHERE tenant_id=NEW.tenant_id
            AND application_project_id=NEW.application_project_id AND cloud_workspace_id=NEW.cloud_workspace_id FOR UPDATE;
          IF h.cloud_workspace_id IS NULL OR h.owner_principal_id IS DISTINCT FROM NEW.principal_id
            OR NOT aep.workspace_suspendable(NEW.tenant_id,NEW.application_project_id,NEW.cloud_workspace_id) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Workspace lacks settled private content';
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
        CREATE OR REPLACE FUNCTION aep.complete_workspace_suspension() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,aep AS $$
        BEGIN
          IF NOT EXISTS(SELECT 1 FROM aep.cloud_workspaces WHERE tenant_id=NEW.tenant_id
            AND application_project_id=NEW.application_project_id AND cloud_workspace_id=NEW.cloud_workspace_id
            AND owner_principal_id=NEW.principal_id AND record->>'state'='suspended'
            AND record->'lifecycle_revision'='1'::jsonb) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Workspace suspension lacks its terminal head';
          END IF;
          RETURN NULL;
        END $$
    """)
    # workspace_only_head still requires the exact previous record plus the
    # state/revision change; child guards still serialize and forbid every write.
    connection.execute("DROP FUNCTION aep.workspace_empty_initial(text,text,text)")
    connection.execute(sql.SQL("INSERT INTO {} (version) VALUES (48)").format(ledger))
