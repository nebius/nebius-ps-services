"""M72 Archive delta over the complete immutable M71 predecessor.

The caller owns the checked migration-role transaction; no commits or repairs.
"""

from psycopg import sql

from ai_support.cloud_workspaces.lifecycle_migration import CHILDREN
from ai_support.domain_budgets.enrollment_forward import _binding

PREDECESSOR_FUNCTION_BODIES = (
    (
        "aep.check_workspace_suspension()",
        """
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
        END """,
    ),
    (
        "aep.complete_workspace_suspension()",
        """
        BEGIN
          IF NOT EXISTS(SELECT 1 FROM aep.cloud_workspaces WHERE tenant_id=NEW.tenant_id
            AND application_project_id=NEW.application_project_id AND cloud_workspace_id=NEW.cloud_workspace_id
            AND owner_principal_id=NEW.principal_id AND record->>'state'='suspended'
            AND record->'lifecycle_revision'='1'::jsonb) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Workspace suspension lacks its terminal head';
          END IF;
          RETURN NULL;
        END """,
    ),
    (
        "aep.workspace_only_head()",
        """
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
        END """,
    ),
)

ARCHIVE_FUNCTION_BODIES: tuple[tuple[str, str], ...] = (
    (
        "aep.check_workspace_suspension()",
        """
        DECLARE h aep.cloud_workspaces%ROWTYPE; event jsonb; metadata jsonb; outbox jsonb; expected jsonb;
        BEGIN
          IF TG_OP<>'INSERT' THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Workspace suspension is immutable'; END IF;
          IF NEW.target_state IS NULL OR NEW.target_state NOT IN ('suspended','archived') THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Workspace terminal target is invalid';
          END IF;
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
        END """,
    ),
    (
        "aep.complete_workspace_suspension()",
        """
        BEGIN
          IF NOT EXISTS(SELECT 1 FROM aep.cloud_workspaces WHERE tenant_id=NEW.tenant_id
            AND application_project_id=NEW.application_project_id AND cloud_workspace_id=NEW.cloud_workspace_id
            AND owner_principal_id=NEW.principal_id AND record->>'state'=NEW.target_state
            AND record->'lifecycle_revision'='1'::jsonb) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Workspace suspension lacks its terminal head';
          END IF;
          RETURN NULL;
        END """,
    ),
    (
        "aep.workspace_only_head()",
        """
        DECLARE terminal text;
        BEGIN
          SELECT target_state INTO terminal FROM aep.workspace_suspensions WHERE tenant_id=OLD.tenant_id
            AND application_project_id=OLD.application_project_id AND cloud_workspace_id=OLD.cloud_workspace_id;
          IF terminal IS NOT NULL THEN
            IF OLD.record->>'state'<>'active' OR NEW.record IS DISTINCT FROM
              (OLD.record || jsonb_build_object('state',terminal,'lifecycle_revision',1))
              OR (to_jsonb(NEW)-'record') IS DISTINCT FROM (to_jsonb(OLD)-'record') THEN
              RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Workspace suspension is sticky';
            END IF;
          ELSIF OLD.record->>'state'<>'active' OR NEW.record->>'state'<>'active'
            OR (NEW.record-'head_revision_id'-'accepted_specification_head') IS DISTINCT FROM
              (OLD.record-'head_revision_id'-'accepted_specification_head') THEN
            RAISE EXCEPTION 'Workspace metadata is immutable';
          END IF;
          RETURN NEW;
        END """,
    ),
)

SUSPENDED_SETTLED = """EXISTS(SELECT 1 FROM aep.cloud_workspaces h WHERE h.tenant_id=suspended.tenant_id AND h.application_project_id=suspended.application_project_id
          AND h.cloud_workspace_id=suspended.cloud_workspace_id AND h.owner_principal_id IS NOT NULL
          AND h.record->>'state'='suspended' AND h.record->>'visibility'='private'
          AND h.record->'lifecycle_revision'='1'::jsonb AND h.capability_selection_revision=1
          AND EXISTS(SELECT 1 FROM aep.workspace_memberships m WHERE m.tenant_id=suspended.tenant_id AND m.application_project_id=suspended.application_project_id
            AND m.cloud_workspace_id=suspended.cloud_workspace_id AND m.owner_principal_id=h.owner_principal_id AND m.revision=0
            AND m.record=jsonb_build_object('tenant_id',suspended.tenant_id,'application_project_id',suspended.application_project_id,'cloud_workspace_id',suspended.cloud_workspace_id,
              'revision',0,'members',jsonb_build_array(jsonb_build_object('principal_id',h.owner_principal_id,'role','owner'))))
          AND EXISTS(SELECT 1 FROM aep.workspace_capability_selections s WHERE s.tenant_id=suspended.tenant_id AND s.application_project_id=suspended.application_project_id
            AND s.cloud_workspace_id=suspended.cloud_workspace_id AND s.revision=1 AND s.record=jsonb_build_object('tenant_id',suspended.tenant_id,
              'application_project_id',suspended.application_project_id,'cloud_workspace_id',suspended.cloud_workspace_id,'revision',1,'denial_generation',0,
              'installation_ids','[]'::jsonb,'tool_selections','[]'::jsonb,'digest',s.record->>'digest')
            AND s.record->>'digest'=encode(sha256(convert_to(
              '{"application_project_id":' || to_json(suspended.application_project_id)::text || ',"cloud_workspace_id":' || to_json(suspended.cloud_workspace_id)::text ||
              ',"denial_generation":0,"installation_ids":[],"revision":1,"tenant_id":' || to_json(suspended.tenant_id)::text ||
              ',"tool_selections":[]}', 'UTF8')),'hex'))
          AND NOT EXISTS(SELECT 1 FROM aep.workspace_capability_selections s WHERE s.tenant_id=suspended.tenant_id
            AND s.application_project_id=suspended.application_project_id AND s.cloud_workspace_id=suspended.cloud_workspace_id AND s.revision<>1))
        AND NOT EXISTS(SELECT 1 FROM aep.workspace_upload_attempts a WHERE a.tenant_id=suspended.tenant_id
          AND a.application_project_id=suspended.application_project_id AND a.cloud_workspace_id=suspended.cloud_workspace_id
          AND (a.state<>'released' OR NOT a.worker_quiescent OR NOT a.spool_cleaned))
        AND NOT EXISTS(SELECT 1 FROM aep.workspace_uploads u WHERE u.tenant_id=suspended.tenant_id
          AND u.application_project_id=suspended.application_project_id AND u.cloud_workspace_id=suspended.cloud_workspace_id AND NOT COALESCE(
            (u.gc_state='retained' AND u.charge_state IN ('reserved','retained')
              AND u.put_state='verified' AND jsonb_typeof(u.custody)='object'
              AND u.writer_quiescent AND u.scan_state='cleaned' AND u.scan_quiescent)
            OR (u.gc_state='deleted' AND u.charge_state='released' AND NOT u.committed
              AND (u.scan_state='new' OR u.scan_quiescent)
              AND NOT EXISTS(SELECT 1 FROM aep.workspace_revision_files f WHERE f.tenant_id=suspended.tenant_id
                AND f.application_project_id=suspended.application_project_id AND f.cloud_workspace_id=suspended.cloud_workspace_id AND f.artifact_id=u.artifact_id)
              AND ((u.custody IS NULL AND (u.put_state IN ('new','prepared')
                    OR (u.put_state='rejected' AND u.writer_quiescent)))
                OR (jsonb_typeof(u.custody)='object' AND u.writer_quiescent
                  AND EXISTS(SELECT 1 FROM aep.workspace_upload_attempts a WHERE a.tenant_id=suspended.tenant_id
                    AND a.application_project_id=suspended.application_project_id AND a.cloud_workspace_id=suspended.cloud_workspace_id AND a.upload_id=u.upload_id
                    AND a.purpose='gc' AND a.state='released' AND a.worker_quiescent AND a.spool_cleaned)))),
            false))"""

TABLES = ("cloud_workspaces", "workspace_suspensions", *CHILDREN, "access_audit", "access_outbox")


def _require(value):
    if not value:
        raise ValueError("Workspace archive predecessor or postconditions differ")


def _rows(connection, archived):
    target = "f.target_state" if archived else "'suspended'"
    _require(
        connection.execute(
            """
        SELECT 1 FROM aep.cloud_workspaces h LEFT JOIN aep.workspace_suspensions f
          USING(tenant_id,application_project_id,cloud_workspace_id)
        WHERE NOT COALESCE(h.record @> jsonb_build_object('tenant_id',h.tenant_id,
          'application_project_id',h.application_project_id,'cloud_workspace_id',h.cloud_workspace_id,
          'owner_principal_id',h.owner_principal_id,'capability_selection_revision',h.capability_selection_revision),false)
          OR h.record->>'visibility' IS DISTINCT FROM 'private' OR NOT COALESCE(
          (h.record->>'state'='active' AND h.record->'lifecycle_revision'='0'::jsonb AND f.operation_id IS NULL)
          OR (h.record->>'state'="""
            + target
            + """ AND h.record->'lifecycle_revision'='1'::jsonb
            AND f.principal_id=h.owner_principal_id),false) LIMIT 1
        """
        ).fetchone()
        is None
    )
    _require(
        connection.execute("""
        SELECT 1 FROM aep.workspace_suspensions f
        LEFT JOIN aep.cloud_workspaces h USING(tenant_id,application_project_id,cloud_workspace_id)
        LEFT JOIN aep.access_audit a ON a.tenant_id=f.tenant_id AND a.application_project_id=f.application_project_id AND a.event_id=f.operation_id
        LEFT JOIN aep.access_outbox o ON o.tenant_id=f.tenant_id AND o.application_project_id=f.application_project_id AND o.event_id=f.operation_id
        WHERE h.cloud_workspace_id IS NULL OR f.principal_id IS DISTINCT FROM h.owner_principal_id
          OR f.record IS DISTINCT FROM jsonb_build_object('tenant_id',f.tenant_id,'application_project_id',f.application_project_id,
            'operation_id',f.operation_id,'kind','workspace_lifecycle','target_id',f.cloud_workspace_id,
            'originating_operation_id','change_workspace_lifecycle','originating_principal_id',f.principal_id,
            'state','succeeded','result_artifact_id',NULL,'reason_code',NULL,
            'created_at',f.record->>'created_at','updated_at',f.record->>'created_at')
          OR (f.record->>'created_at')::timestamptz IS NULL
          OR a.record IS DISTINCT FROM jsonb_build_object('event_id',f.operation_id,'tenant_id',f.tenant_id,
            'actor_id',f.principal_id,'operation','change_workspace_lifecycle','outcome','succeeded',
            'resource_id',f.cloud_workspace_id,'revision',1,'occurred_at',f.record->>'created_at','changed_permissions','[]'::jsonb)
          OR a.metadata IS DISTINCT FROM jsonb_build_object('application_project_id',f.application_project_id)
          OR o.record IS DISTINCT FROM (a.record || a.metadata) LIMIT 1
        """).fetchone()
        is None
    )
    for table in ("access_audit", "access_outbox"):
        _require(
            connection.execute(
                sql.SQL("""
            SELECT 1 FROM aep.{} a WHERE a.record->>'operation'='change_workspace_lifecycle'
              AND NOT EXISTS(SELECT 1 FROM aep.workspace_suspensions f WHERE f.tenant_id=a.tenant_id
                AND f.application_project_id=a.application_project_id AND f.operation_id=a.event_id
                AND f.principal_id=a.record->>'actor_id' AND f.cloud_workspace_id=a.record->>'resource_id') LIMIT 1
            """).format(sql.Identifier(table))
            ).fetchone()
            is None
        )
    _require(
        connection.execute(
            "SELECT 1 FROM aep.cloud_workspaces suspended WHERE suspended.record->>'state' IN ('suspended','archived') "
            "AND NOT COALESCE(("
            + SUSPENDED_SETTLED.replace(
                "h.record->>'state'='suspended'", "h.record->>'state'=suspended.record->>'state'"
            )
            + "),false) LIMIT 1"
        ).fetchone()
        is None
    )


def migrate_archive(connection, ledger, runtime):
    """Authenticate M71, apply one exact delta, or verify M72 without DDL."""
    from ai_support.db.workspace_archive_registration_schema import (
        verify_component_catalog,
        verify_migration_catalog,
        verify_predecessor_catalog,
    )

    binding = _binding(connection, ledger, runtime, "application_db")
    _require(binding["migration_ledger"] == "aep.application_migrations")
    connection.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended('aep.foundation.migration', 0))"
    )
    connection.execute("SET LOCAL search_path=pg_catalog")
    versions = connection.execute(
        sql.SQL("SELECT version FROM {} ORDER BY version").format(ledger)
    ).fetchall()
    if versions == [(version,) for version in range(1, 73)]:
        verify_migration_catalog(connection, binding)
        return
    verify_predecessor_catalog(connection, binding)
    for table in TABLES:
        connection.execute(
            sql.SQL("LOCK TABLE aep.{} IN ACCESS EXCLUSIVE MODE").format(sql.Identifier(table))
        )
    # Authenticate again after waiting; no learned metadata is accepted.
    verify_predecessor_catalog(connection, binding)
    prior = connection.execute("SHOW row_security").fetchone()[0]
    for table in TABLES:
        connection.execute(
            sql.SQL("ALTER TABLE aep.{} NO FORCE ROW LEVEL SECURITY").format(sql.Identifier(table))
        )
    connection.execute("SET LOCAL row_security=off")
    _rows(connection, False)
    connection.execute("ALTER TABLE aep.workspace_suspensions ADD COLUMN target_state text")
    connection.execute(
        "ALTER TABLE aep.workspace_suspensions DISABLE TRIGGER workspace_suspension_immutable"
    )
    connection.execute("UPDATE aep.workspace_suspensions SET target_state='suspended'")
    connection.execute(
        "ALTER TABLE aep.workspace_suspensions ENABLE TRIGGER workspace_suspension_immutable"
    )
    connection.execute(
        "ALTER TABLE aep.workspace_suspensions ALTER COLUMN target_state SET NOT NULL, ADD CONSTRAINT workspace_suspension_target_state CHECK (target_state IN ('suspended','archived'))"
    )
    for signature, body in ARCHIVE_FUNCTION_BODIES:
        name = signature.removeprefix("aep.").removesuffix("()")
        connection.execute(
            sql.SQL(
                "CREATE OR REPLACE FUNCTION aep.{}() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,aep AS {}"
            ).format(sql.Identifier(name), sql.Literal(body))
        )
    _rows(connection, True)
    for table in TABLES:
        connection.execute(
            sql.SQL("ALTER TABLE aep.{} FORCE ROW LEVEL SECURITY").format(sql.Identifier(table))
        )
    connection.execute("SELECT set_config('row_security',%s,true)", (prior,))
    verify_component_catalog(connection, binding)
    connection.execute(sql.SQL("INSERT INTO {} (version) VALUES (72)").format(ledger))
    verify_migration_catalog(connection, binding)
