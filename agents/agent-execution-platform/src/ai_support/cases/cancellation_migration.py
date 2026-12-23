"""Migration 45: sticky Case cancellation and complete received control journal."""

from psycopg import sql

from ai_support.cases.migration import RECORD, SCOPE, SCOPE_FK
from ai_support.task_permissions.migration import create_table


def migrate_case_cancellation(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=45").format(ledger)
    ).fetchone():
        return
    if not connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=44").format(ledger)
    ).fetchone():
        raise ValueError("Case cancellation requires migration 44")
    connection.execute("LOCK TABLE aep.case_intakes,aep.case_fences IN ACCESS EXCLUSIVE MODE")
    for table in ("case_intakes", "case_fences"):
        owner = connection.execute(
            "SELECT pg_get_userbyid(relowner)=current_user,relrowsecurity,relforcerowsecurity "
            "FROM pg_class WHERE oid=%s::regclass",
            ("aep." + table,),
        ).fetchone()
        if owner != (True, True, True):
            raise ValueError("Case cancellation requires the checked forced-RLS owner")
        connection.execute(
            sql.SQL("ALTER TABLE aep.{} NO FORCE ROW LEVEL SECURITY").format(sql.Identifier(table))
        )
    previous = connection.execute("SHOW row_security").fetchone()[0]
    connection.execute("SET LOCAL row_security=off")
    if connection.execute("""
        SELECT 1 FROM aep.case_intakes i LEFT JOIN aep.case_fences f
          USING(tenant_id,application_project_id,case_id)
        WHERE NOT ((f.record ?& ARRAY['case_id','generation','admission_open','recovery_generation','generation_deadline']
          AND f.record-ARRAY['case_id','generation','admission_open','recovery_generation','generation_deadline',
            'cancel_requested','cancellation_generation','effect_admission_generation']='{}'::jsonb
          AND f.record->>'case_id'=i.case_id AND f.record->'generation'='1'::jsonb
          AND jsonb_typeof(f.record->'admission_open')='boolean'
          AND jsonb_typeof(f.record->'recovery_generation')='string'
          AND jsonb_typeof(f.record->'generation_deadline')='string'
          AND (NOT f.record ?| ARRAY['cancel_requested','cancellation_generation','effect_admission_generation']
            OR (f.record->'cancel_requested'='false'::jsonb AND f.record->'cancellation_generation'='0'::jsonb
              AND f.record->'effect_admission_generation'='0'::jsonb))) IS TRUE) LIMIT 1
    """).fetchone():
        raise ValueError("Unrecognized Case cancellation predecessor")
    connection.execute("""
        UPDATE aep.case_fences f SET record=f.record||jsonb_build_object(
          'cancel_requested',false,'cancellation_generation',0,'effect_admission_generation',0)
        FROM aep.case_intakes i WHERE f.tenant_id=i.tenant_id AND f.application_project_id=i.application_project_id
          AND f.case_id=i.case_id
    """)
    connection.execute("SELECT set_config('row_security',%s,true)", (previous,))
    for table in ("case_intakes", "case_fences"):
        connection.execute(
            sql.SQL("ALTER TABLE aep.{} FORCE ROW LEVEL SECURITY").format(sql.Identifier(table))
        )
    create_table(
        connection,
        "case_cancellations",
        SCOPE
        + RECORD
        + """,
        case_id text NOT NULL, command_id text NOT NULL, workflow_binding_id text NOT NULL,
        PRIMARY KEY(tenant_id,application_project_id,case_id),
        UNIQUE(tenant_id,application_project_id,command_id),
        FOREIGN KEY(tenant_id,application_project_id,case_id)
          REFERENCES aep.case_intakes(tenant_id,application_project_id,case_id),
        FOREIGN KEY(tenant_id,application_project_id,command_id)
          REFERENCES aep.commands(tenant_id,application_project_id,command_id),
        FOREIGN KEY(tenant_id,application_project_id,workflow_binding_id)
          REFERENCES aep.workflow_bindings(tenant_id,application_project_id,workflow_binding_id),
        CHECK((record=jsonb_build_object('case_id',case_id,'generation',1,'command_id',command_id,
          'workflow_binding_id',workflow_binding_id,'principal_id',record->>'principal_id',
          'cancellation_generation',1,'effect_admission_generation',1,'received_at',record->>'received_at')
          AND jsonb_typeof(record->'principal_id')='string' AND length(record->>'principal_id') BETWEEN 1 AND 512
          AND (record->>'received_at')::timestamptz IS NOT NULL) IS TRUE),
        """
        + SCOPE_FK,
        "SELECT, INSERT",
        runtime,
    )
    connection.execute(_INPUT)
    connection.execute(_INPUT_GUARD)
    connection.execute(_GUARDS)
    connection.execute(_CONSISTENCY)
    for table in (
        "case_intakes",
        "case_fences",
        "workflow_bindings",
        "case_cancellations",
        "commands",
        "command_inputs",
        "command_receipts",
        "command_handoffs",
        "idempotency_requests",
    ):
        connection.execute(
            sql.SQL(
                "CREATE CONSTRAINT TRIGGER case_cancellation_complete AFTER INSERT OR UPDATE OR DELETE ON aep.{} "
                "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION aep.case_cancellation_complete()"
            ).format(sql.Identifier(table))
        )
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES(45)").format(ledger))


_INPUT = """
ALTER TABLE aep.command_inputs DROP CONSTRAINT closed_case_input;
ALTER TABLE aep.command_inputs ADD CONSTRAINT closed_case_input CHECK((
  (input_kind='approval' AND approval_id IS NOT NULL AND expected_version IS NOT NULL) OR
  (input_kind='case_create' AND approval_id IS NULL AND expected_version IS NULL
   AND canonical_bytes IS NOT NULL AND octet_length(canonical_bytes) BETWEEN 1 AND 2097152
   AND convert_from(canonical_bytes,'UTF8')::jsonb=record
   AND record->>'source_operation'='create_case' AND record->'request' ? 'message'
   AND record->>'actor_principal_id' IS NOT NULL) OR
  (input_kind='case_message' AND approval_id IS NULL AND expected_version IS NULL
   AND canonical_bytes IS NOT NULL AND octet_length(canonical_bytes) BETWEEN 1 AND 2097152
   AND convert_from(canonical_bytes,'UTF8')::jsonb=record AND record->>'source_operation'='messages_case') OR
  (input_kind='case_cancel' AND approval_id IS NULL AND expected_version IS NULL
   AND canonical_bytes IS NOT NULL AND octet_length(canonical_bytes) BETWEEN 1 AND 2097152
   AND convert_from(canonical_bytes,'UTF8')::jsonb=record AND record->>'source_operation'='cancel_case')
) IS TRUE);
"""

_GUARDS = """
CREATE TRIGGER immutable BEFORE UPDATE OR DELETE ON aep.case_cancellations
  FOR EACH ROW EXECUTE FUNCTION aep.case_immutable();
CREATE FUNCTION aep.case_cancellation_write_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE scope_row jsonb; intake aep.case_intakes%ROWTYPE; fence jsonb;
BEGIN
  IF TG_OP IN ('UPDATE','DELETE') THEN scope_row=to_jsonb(OLD); ELSE scope_row=to_jsonb(NEW); END IF;
  SELECT * INTO intake FROM aep.case_intakes i WHERE i.tenant_id=scope_row->>'tenant_id'
    AND i.application_project_id=scope_row->>'application_project_id'
    AND CASE WHEN TG_TABLE_NAME IN ('workflow_bindings','commands') THEN i.workflow_binding_id=scope_row->>'workflow_binding_id'
      ELSE i.case_id=coalesce(scope_row->>'case_id',scope_row->'record'->>'case_id') END;
  IF intake.case_id IS NULL THEN RETURN NEW; END IF;
  IF TG_TABLE_NAME='commands' AND scope_row->'record'->>'case_id' IS DISTINCT FROM intake.case_id THEN
    RAISE EXCEPTION 'Invalid Case command binding' USING ERRCODE='23514';
  END IF;
  SELECT record INTO fence FROM aep.case_fences WHERE tenant_id=intake.tenant_id
    AND application_project_id=intake.application_project_id AND case_id=intake.case_id FOR UPDATE;
  IF TG_OP='UPDATE' AND TG_TABLE_NAME IN ('case_fences','workflow_bindings')
    AND (to_jsonb(NEW)-'record') IS DISTINCT FROM (to_jsonb(OLD)-'record') THEN
    RAISE EXCEPTION 'Immutable Case fence scope' USING ERRCODE='23514';
  END IF;
  IF TG_TABLE_NAME='case_fences' THEN
    IF TG_OP='DELETE' OR (OLD.record->'cancel_requested'='true'::jsonb AND NEW IS DISTINCT FROM OLD) THEN
      RAISE EXCEPTION 'Retain Case cancellation fence' USING ERRCODE='23514';
    END IF;
  ELSIF TG_TABLE_NAME='workflow_bindings' THEN
    IF fence->'cancel_requested'='true'::jsonb AND NOT (
      TG_OP='UPDATE' AND NEW.record->'admission_open'='false'::jsonb
      AND NEW.record-ARRAY['admission_open','next_sequence']=OLD.record-ARRAY['admission_open','next_sequence']
      AND (NEW.record->>'next_sequence')::bigint BETWEEN (OLD.record->>'next_sequence')::bigint AND (OLD.record->>'next_sequence')::bigint+1
    ) THEN RAISE EXCEPTION 'Retain canceled Case binding' USING ERRCODE='23514'; END IF;
  ELSIF fence->'cancel_requested'='true'::jsonb THEN
    RAISE EXCEPTION 'Case cancellation denies new work' USING ERRCODE='23514';
  END IF;
  RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION aep.case_cancellation_write_guard() FROM PUBLIC;
CREATE TRIGGER cancellation_fence_write BEFORE UPDATE OR DELETE ON aep.case_fences
  FOR EACH ROW EXECUTE FUNCTION aep.case_cancellation_write_guard();
CREATE TRIGGER cancellation_binding_write BEFORE UPDATE OR DELETE ON aep.workflow_bindings
  FOR EACH ROW EXECUTE FUNCTION aep.case_cancellation_write_guard();
CREATE TRIGGER cancellation_command_write BEFORE INSERT ON aep.commands
  FOR EACH ROW EXECUTE FUNCTION aep.case_cancellation_write_guard();
CREATE TRIGGER cancellation_application_write BEFORE INSERT OR UPDATE ON aep.case_application_heads
  FOR EACH ROW EXECUTE FUNCTION aep.case_cancellation_write_guard();
"""

_CONSISTENCY = """
CREATE FUNCTION aep.case_cancellation_complete() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE before_row jsonb; after_row jsonb; intake aep.case_intakes%ROWTYPE; evidence aep.case_cancellations%ROWTYPE;
  fence jsonb; binding jsonb; command jsonb; receipt jsonb; handoff jsonb; input aep.command_inputs%ROWTYPE;
  expected jsonb; retries bigint;
BEGIN
  IF TG_OP<>'INSERT' THEN before_row=to_jsonb(OLD); END IF;
  IF TG_OP<>'DELETE' THEN after_row=to_jsonb(NEW); END IF;
  FOR intake IN SELECT i.* FROM aep.case_intakes i WHERE EXISTS (
    SELECT 1 FROM (VALUES(before_row),(after_row)) rows(changed) WHERE i.tenant_id=changed->>'tenant_id'
    AND (changed->>'application_project_id' IS NULL OR i.application_project_id=changed->>'application_project_id')
    AND (i.case_id=coalesce(changed->>'case_id',changed->'record'->>'case_id')
      OR i.workflow_binding_id=changed->>'workflow_binding_id'
      OR EXISTS(SELECT 1 FROM aep.commands c WHERE c.tenant_id=i.tenant_id AND c.application_project_id=i.application_project_id
        AND c.workflow_binding_id=i.workflow_binding_id AND c.command_id=coalesce(changed->>'command_id',changed->'response'->'command'->>'command_id'))))
  LOOP
    SELECT record INTO fence FROM aep.case_fences WHERE tenant_id=intake.tenant_id
      AND application_project_id=intake.application_project_id AND case_id=intake.case_id FOR UPDATE;
    SELECT record INTO binding FROM aep.workflow_bindings WHERE tenant_id=intake.tenant_id
      AND application_project_id=intake.application_project_id AND workflow_binding_id=intake.workflow_binding_id FOR SHARE;
    SELECT * INTO evidence FROM aep.case_cancellations WHERE tenant_id=intake.tenant_id
      AND application_project_id=intake.application_project_id AND case_id=intake.case_id;
    IF evidence.case_id IS NULL THEN
      IF fence->'cancel_requested' IS DISTINCT FROM 'false'::jsonb
        OR fence->'cancellation_generation' IS DISTINCT FROM '0'::jsonb
        OR fence->'effect_admission_generation' IS DISTINCT FROM '0'::jsonb
        OR EXISTS(SELECT 1 FROM aep.commands WHERE tenant_id=intake.tenant_id AND application_project_id=intake.application_project_id
          AND workflow_binding_id=intake.workflow_binding_id AND record->>'kind'='cancel') THEN
        RAISE EXCEPTION 'Incomplete Case cancellation fence' USING ERRCODE='23514';
      END IF;
      CONTINUE;
    END IF;
    SELECT record INTO command FROM aep.commands WHERE tenant_id=intake.tenant_id
      AND application_project_id=intake.application_project_id AND command_id=evidence.command_id;
    SELECT * INTO input FROM aep.command_inputs WHERE tenant_id=intake.tenant_id
      AND application_project_id=intake.application_project_id AND command_id=evidence.command_id;
    SELECT record INTO receipt FROM aep.command_receipts WHERE tenant_id=intake.tenant_id
      AND application_project_id=intake.application_project_id AND command_id=evidence.command_id;
    SELECT record INTO handoff FROM aep.command_handoffs WHERE tenant_id=intake.tenant_id
      AND application_project_id=intake.application_project_id AND command_id=evidence.command_id;
    expected=jsonb_build_object('schema_version',1,'command_id',evidence.command_id,'case_id',intake.case_id,
      'generation',1,'run_id',NULL,'workflow_binding_id',intake.workflow_binding_id,'sequence',command->'sequence',
      'status','received','projection_version',0);
    IF fence->'cancel_requested' IS DISTINCT FROM 'true'::jsonb OR fence->'admission_open' IS DISTINCT FROM 'false'::jsonb
      OR fence->'cancellation_generation' IS DISTINCT FROM '1'::jsonb OR fence->'effect_admission_generation' IS DISTINCT FROM '1'::jsonb
      OR fence->'generation' IS DISTINCT FROM '1'::jsonb OR fence->>'case_id' IS DISTINCT FROM intake.case_id
      OR binding->'admission_open' IS DISTINCT FROM 'false'::jsonb
      OR binding->>'case_id' IS DISTINCT FROM intake.case_id OR binding->'generation' IS DISTINCT FROM '1'::jsonb
      OR binding->'run_id' IS DISTINCT FROM 'null'::jsonb
      OR binding->'objective_revision' IS DISTINCT FROM command->'expected_objective_revision'
      OR (binding->>'next_sequence')::bigint IS DISTINCT FROM (command->>'sequence')::bigint+1
      OR evidence.workflow_binding_id IS DISTINCT FROM intake.workflow_binding_id
      OR evidence.record->>'principal_id' IS DISTINCT FROM command->>'principal_id'
      OR evidence.record->'received_at' IS DISTINCT FROM command->'received_at'
      OR input.input_kind IS DISTINCT FROM 'case_cancel' OR command->>'kind' IS DISTINCT FROM 'cancel'
      OR command->>'workflow_binding_id' IS DISTINCT FROM intake.workflow_binding_id
      OR command->>'case_id' IS DISTINCT FROM intake.case_id OR command->'generation' IS DISTINCT FROM '1'::jsonb
      OR command->'run_id' IS DISTINCT FROM 'null'::jsonb OR receipt IS DISTINCT FROM expected
      OR handoff IS DISTINCT FROM jsonb_build_object('state','pending','workflow_binding_id',intake.workflow_binding_id,
        'command_id',evidence.command_id,'sequence',command->'sequence','handoff_kind','cancel') THEN
      RAISE EXCEPTION 'Incomplete Case cancellation journal' USING ERRCODE='23514';
    END IF;
    IF (SELECT count(*) FROM aep.commands WHERE tenant_id=intake.tenant_id
      AND application_project_id=intake.application_project_id AND workflow_binding_id=intake.workflow_binding_id
      AND record->>'kind'='cancel')<>1 OR EXISTS(SELECT 1 FROM aep.commands WHERE tenant_id=intake.tenant_id
        AND application_project_id=intake.application_project_id AND workflow_binding_id=intake.workflow_binding_id
        AND sequence>(command->>'sequence')::bigint) THEN
      RAISE EXCEPTION 'Case cancellation is the final sole control' USING ERRCODE='23514';
    END IF;
    SELECT count(*) INTO retries FROM aep.idempotency_requests WHERE tenant_id=intake.tenant_id
      AND principal_id=command->>'principal_id' AND operation='cancel_case' AND target='/v1/cases/'||intake.case_id||'/cancel'
      AND status=202 AND request_digest=input.record->>'request_digest' AND location='/v1/commands/'||evidence.command_id
      AND response=jsonb_build_object('command',expected,'cancellation_generation',1,'fence_committed',true,
        'cleanup_pending',true,'admitted_effects_may_complete',true);
    IF retries<>1 THEN RAISE EXCEPTION 'Missing Case cancellation retry receipt' USING ERRCODE='23514'; END IF;
  END LOOP;
  RETURN NULL;
END $$;
REVOKE ALL ON FUNCTION aep.case_cancellation_complete() FROM PUBLIC;
"""


_INPUT_GUARD = """
        CREATE FUNCTION aep.case_cancel_input_guard() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE command jsonb; binding jsonb; human jsonb; request jsonb;
          keys text[] := ARRAY['source_operation','initiating_authority','case_id',
            'actor_principal_id','request','request_digest','registration','registration_head',
            'registration_observation_digest','policy','source_context','received_at','expires_at'];
          human_keys text[] := ARRAY['session_hash','principal_id','identity_provider_id',
            'provider_revision','recovery_generation','original_session_expires_at'];
        BEGIN
          IF NEW.input_kind<>'case_cancel' THEN RETURN NEW; END IF;
          human=NEW.record->'initiating_authority'; request=NEW.record->'request';
          IF NOT ((NEW.record ?& keys AND NEW.record-keys='{}'::jsonb
            AND jsonb_typeof(human)='object' AND human ?& human_keys
            AND human-human_keys='{}'::jsonb
            AND jsonb_typeof(human->'session_hash')='string'
            AND human->>'session_hash' ~ '^[a-f0-9]{64}$'
            AND jsonb_typeof(human->'principal_id')='string'
            AND length(human->>'principal_id') BETWEEN 1 AND 512
            AND jsonb_typeof(human->'identity_provider_id')='string'
            AND length(human->>'identity_provider_id') BETWEEN 1 AND 512
            AND jsonb_typeof(human->'recovery_generation')='string'
            AND length(human->>'recovery_generation') BETWEEN 1 AND 512
            AND jsonb_typeof(human->'provider_revision')='number'
            AND human->>'provider_revision' ~ '^[1-9][0-9]*$'
            AND (human->>'provider_revision')::numeric <= 9007199254740991
            AND jsonb_typeof(human->'original_session_expires_at')='string'
            AND jsonb_typeof(request)='object'
            AND request ?& ARRAY['reason','generation','expected_objective_revision']
            AND request-ARRAY['reason','generation','expected_objective_revision']='{}'::jsonb
            AND jsonb_typeof(request->'reason')='string'
            AND length(request->>'reason') BETWEEN 1 AND 16000
            AND request->'generation'='1'::jsonb AND request->>'generation'='1'
            AND jsonb_typeof(request->'expected_objective_revision')='number'
            AND request->>'expected_objective_revision' ~ '^[1-9][0-9]*$'
            AND (request->>'expected_objective_revision')::numeric <= 9007199254740991
            AND jsonb_typeof(NEW.record->'request_digest')='string'
            AND NEW.record->>'request_digest' ~ '^[a-f0-9]{64}$'
            AND jsonb_typeof(NEW.record->'registration_observation_digest')='string'
            AND NEW.record->>'registration_observation_digest' ~ '^[a-f0-9]{64}$'
            AND jsonb_typeof(NEW.record->'registration')='object'
            AND jsonb_typeof(NEW.record->'registration_head')='object'
            AND jsonb_typeof(NEW.record->'policy')='object'
            AND jsonb_typeof(NEW.record->'source_context')='object'
            AND jsonb_typeof(NEW.record->'received_at')='string'
            AND jsonb_typeof(NEW.record->'expires_at')='string') IS TRUE) THEN
            RAISE EXCEPTION 'Invalid closed Case cancellation input' USING ERRCODE='23514';
          END IF;
          SELECT c.record,b.record INTO command,binding FROM aep.commands c
            JOIN aep.workflow_bindings b USING(tenant_id,application_project_id,workflow_binding_id)
            JOIN aep.case_intakes i USING(tenant_id,application_project_id,workflow_binding_id)
            WHERE c.tenant_id=NEW.tenant_id AND c.application_project_id=NEW.application_project_id
              AND c.command_id=NEW.command_id AND i.case_id=NEW.record->>'case_id';
          IF command IS NULL OR command->>'kind' IS DISTINCT FROM 'cancel'
            OR command->>'payload_ref' IS DISTINCT FROM NEW.command_id
            OR command->>'principal_id' IS DISTINCT FROM NEW.record->>'actor_principal_id'
            OR command->>'principal_id' IS DISTINCT FROM human->>'principal_id'
            OR command->>'case_id' IS DISTINCT FROM NEW.record->>'case_id'
            OR command->'run_id' IS DISTINCT FROM 'null'::jsonb
            OR command->'generation' IS DISTINCT FROM '1'::jsonb
            OR jsonb_typeof(command->'sequence') IS DISTINCT FROM 'number'
            OR (command->>'sequence')::bigint<=1
            OR command->'expected_objective_revision' IS DISTINCT FROM request->'expected_objective_revision'
            OR command->'received_at' IS DISTINCT FROM NEW.record->'received_at'
            OR command->'deadline' IS DISTINCT FROM NEW.record->'expires_at'
            OR command->>'payload_digest' IS DISTINCT FROM encode(sha256(NEW.canonical_bytes),'hex')
            OR binding->'case_id' IS DISTINCT FROM command->'case_id'
            OR binding->'generation' IS DISTINCT FROM command->'generation'
            OR binding->'run_id' IS DISTINCT FROM command->'run_id'
            OR binding->'objective_revision' IS DISTINCT FROM request->'expected_objective_revision'
            OR binding->'registration' IS DISTINCT FROM NEW.record->'registration'
            OR binding->'policy' IS DISTINCT FROM NEW.record->'policy'
            OR binding->'registration_observation_digest' IS DISTINCT FROM NEW.record->'registration_observation_digest'
            OR NEW.record->'registration'->>'tenant_id' IS DISTINCT FROM NEW.tenant_id
            OR NEW.record->'registration'->>'application_project_id' IS DISTINCT FROM NEW.application_project_id
            OR NEW.record->'source_context'->>'principal_id' IS DISTINCT FROM command->>'principal_id'
            OR NEW.record->'source_context'->>'tenant_id' IS DISTINCT FROM NEW.tenant_id
            OR NEW.record->'source_context'->>'application_project_id' IS DISTINCT FROM NEW.application_project_id
            OR (NEW.record->>'expires_at')::timestamptz <= (NEW.record->>'received_at')::timestamptz
            OR (NEW.record->>'expires_at')::timestamptz > (human->>'original_session_expires_at')::timestamptz THEN
            RAISE EXCEPTION 'Invalid Case cancellation association' USING ERRCODE='23514';
          END IF;
          RETURN NEW;
        END $$;
        REVOKE ALL ON FUNCTION aep.case_cancel_input_guard() FROM PUBLIC;
        CREATE TRIGGER case_cancel_input BEFORE INSERT ON aep.command_inputs
          FOR EACH ROW EXECUTE FUNCTION aep.case_cancel_input_guard();

"""
