"""Migration 30: first-create storage constraints, without application authority."""

from psycopg import sql

from ai_support.cases.migration import RECORD, SCOPE, SCOPE_FK
from ai_support.task_permissions.migration import create_table

TABLES = (
    "case_application_heads",
    "case_transitions",
    "case_projections",
    "case_events",
)
IDENTITY = (
    "case_id text NOT NULL, generation bigint NOT NULL CHECK(generation=1), "
    "workflow_binding_id text NOT NULL, command_id text NOT NULL, "
)
HEAD_FK = (
    "FOREIGN KEY(tenant_id,application_project_id,case_id,generation,workflow_binding_id,command_id) "
    "REFERENCES aep.case_application_heads"
    "(tenant_id,application_project_id,case_id,generation,workflow_binding_id,command_id)"
)
TRANSITION_FK = (
    "FOREIGN KEY(tenant_id,application_project_id,case_id,generation,workflow_binding_id,command_id,transition_sequence) "
    "REFERENCES aep.case_transitions"
    "(tenant_id,application_project_id,case_id,generation,workflow_binding_id,command_id,transition_sequence) "
    "DEFERRABLE INITIALLY DEFERRED"
)


def migrate_case_application(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=30").format(ledger)
    ).fetchone():
        return
    if not connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=29").format(ledger)
    ).fetchone():
        raise ValueError("Audience migration 29 must precede Case application storage")
    # These are reference keys over existing owners, not another command journal.
    connection.execute("""
        ALTER TABLE aep.case_intakes ADD CONSTRAINT case_application_intake_identity
          UNIQUE(tenant_id,application_project_id,case_id,workflow_binding_id,command_id);
        ALTER TABLE aep.commands ADD CONSTRAINT case_application_command_identity
          UNIQUE(tenant_id,application_project_id,command_id,workflow_binding_id,sequence);
    """)
    create_table(
        connection,
        "case_application_heads",
        SCOPE
        + IDENTITY
        + "recovery_generation text NOT NULL CHECK(length(recovery_generation) BETWEEN 1 AND 512), "
        "last_applied_sequence bigint NOT NULL CHECK(last_applied_sequence IN (0,1)), "
        "last_transition_sequence bigint NOT NULL CHECK(last_transition_sequence IN (0,1)), "
        "projection_version bigint NOT NULL CHECK(projection_version IN (0,1)), "
        "event_sequence bigint NOT NULL CHECK(event_sequence IN (0,1)), "
        "PRIMARY KEY(tenant_id,application_project_id,workflow_binding_id), "
        "UNIQUE(tenant_id,application_project_id,case_id,generation), "
        "UNIQUE(tenant_id,application_project_id,case_id,generation,workflow_binding_id,command_id), "
        "FOREIGN KEY(tenant_id,application_project_id,case_id,workflow_binding_id,command_id) "
        "REFERENCES aep.case_intakes(tenant_id,application_project_id,case_id,workflow_binding_id,command_id), "
        "FOREIGN KEY(tenant_id,application_project_id,case_id) "
        "REFERENCES aep.case_fences(tenant_id,application_project_id,case_id), " + SCOPE_FK,
        "SELECT",
        runtime,
    )
    create_table(
        connection,
        "case_transitions",
        SCOPE + IDENTITY + "transition_sequence bigint NOT NULL CHECK(transition_sequence=1), "
        "command_sequence bigint NOT NULL CHECK(command_sequence=1), "
        "decision_digest text NOT NULL CHECK(decision_digest ~ '^[a-f0-9]{64}$'), "
        "recovery_generation text NOT NULL CHECK(length(recovery_generation) BETWEEN 1 AND 512), "
        "projection_version bigint NOT NULL CHECK(projection_version IN (0,1)), "
        "event_sequence bigint NOT NULL CHECK(event_sequence IN (0,1)), "
        + RECORD
        + ", PRIMARY KEY(tenant_id,application_project_id,workflow_binding_id,transition_sequence), "
        "UNIQUE(tenant_id,application_project_id,command_id), "
        "UNIQUE(tenant_id,application_project_id,case_id,generation,workflow_binding_id,command_id,transition_sequence), "
        "FOREIGN KEY(tenant_id,application_project_id,command_id,workflow_binding_id,command_sequence) "
        "REFERENCES aep.commands(tenant_id,application_project_id,command_id,workflow_binding_id,sequence), "
        "FOREIGN KEY(tenant_id,application_project_id,command_id) "
        "REFERENCES aep.command_receipts(tenant_id,application_project_id,command_id), " + HEAD_FK,
        "SELECT",
        runtime,
    )
    create_table(
        connection,
        "case_projections",
        SCOPE + IDENTITY + "transition_sequence bigint NOT NULL CHECK(transition_sequence=1), "
        "projection_version bigint NOT NULL CHECK(projection_version=1), "
        + RECORD
        + ", PRIMARY KEY(tenant_id,application_project_id,case_id,projection_version), "
        "UNIQUE(tenant_id,application_project_id,case_id,generation,workflow_binding_id,command_id,transition_sequence,projection_version), "
        + TRANSITION_FK,
        "SELECT",
        runtime,
    )
    create_table(
        connection,
        "case_events",
        SCOPE + IDENTITY + "transition_sequence bigint NOT NULL CHECK(transition_sequence=1), "
        "projection_version bigint NOT NULL CHECK(projection_version=1), "
        "event_sequence bigint NOT NULL CHECK(event_sequence=1), "
        "event_id text NOT NULL CHECK(length(event_id) BETWEEN 1 AND 512), "
        + RECORD
        + ", PRIMARY KEY(tenant_id,application_project_id,case_id,event_sequence), "
        "UNIQUE(tenant_id,event_id), "
        "UNIQUE(tenant_id,application_project_id,case_id,projection_version), "
        "FOREIGN KEY(tenant_id,application_project_id,case_id,generation,workflow_binding_id,command_id,transition_sequence,projection_version) "
        "REFERENCES aep.case_projections"
        "(tenant_id,application_project_id,case_id,generation,workflow_binding_id,command_id,transition_sequence,projection_version) "
        "DEFERRABLE INITIALLY DEFERRED, " + TRANSITION_FK,
        "SELECT",
        runtime,
    )
    connection.execute("""
        CREATE FUNCTION aep.case_application_head_guard() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF TG_OP='DELETE' OR
            (to_jsonb(NEW)-ARRAY['last_applied_sequence','last_transition_sequence','projection_version','event_sequence'])
              IS DISTINCT FROM
            (to_jsonb(OLD)-ARRAY['last_applied_sequence','last_transition_sequence','projection_version','event_sequence'])
            OR (OLD.last_transition_sequence=1 AND NEW IS DISTINCT FROM OLD) THEN
            RAISE EXCEPTION 'Immutable Case application identity' USING ERRCODE='23514';
          END IF;
          RETURN NEW;
        END $$;
        REVOKE ALL ON FUNCTION aep.case_application_head_guard() FROM PUBLIC;
        CREATE TRIGGER application_head_guard BEFORE UPDATE OR DELETE ON aep.case_application_heads
          FOR EACH ROW EXECUTE FUNCTION aep.case_application_head_guard();
    """)
    for table in TABLES[1:]:
        connection.execute(
            sql.SQL(
                "CREATE TRIGGER immutable BEFORE UPDATE OR DELETE ON aep.{} "
                "FOR EACH ROW EXECUTE FUNCTION aep.case_immutable()"
            ).format(sql.Identifier(table))
        )
    # Run on both new and existing owners. Checking only an inserted transition
    # would miss a later receipt-only or binding-only inconsistency.
    connection.execute(_CONSISTENCY)
    for table in (*TABLES, "command_receipts", "workflow_bindings", "case_intakes"):
        connection.execute(
            sql.SQL(
                "CREATE CONSTRAINT TRIGGER case_application_consistency "
                "AFTER INSERT OR UPDATE OR DELETE ON aep.{} DEFERRABLE INITIALLY DEFERRED "
                "FOR EACH ROW EXECUTE FUNCTION aep.case_application_consistency()"
            ).format(sql.Identifier(table))
        )
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES(30)").format(ledger))


_CONSISTENCY = """
CREATE FUNCTION aep.case_application_consistency() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  before_row jsonb; after_row jsonb; intake record; initial jsonb; command jsonb;
  input_kind text; binding jsonb; receipt jsonb; expected jsonb;
  head aep.case_application_heads%ROWTYPE; transition aep.case_transitions%ROWTYPE;
  projection aep.case_projections%ROWTYPE; event aep.case_events%ROWTYPE;
  projected bigint; status text;
BEGIN
  IF TG_OP<>'INSERT' THEN before_row=to_jsonb(OLD); END IF;
  IF TG_OP<>'DELETE' THEN after_row=to_jsonb(NEW); END IF;
  FOR intake IN
    SELECT i.* FROM aep.case_intakes i WHERE EXISTS (
      SELECT 1 FROM (VALUES(before_row),(after_row)) changed(value)
      WHERE i.tenant_id=changed.value->>'tenant_id'
        AND i.application_project_id=changed.value->>'application_project_id'
        AND CASE TG_TABLE_NAME
          WHEN 'command_receipts' THEN i.command_id=changed.value->>'command_id'
          WHEN 'workflow_bindings' THEN i.workflow_binding_id=changed.value->>'workflow_binding_id'
          ELSE i.case_id=changed.value->>'case_id'
        END
    )
  LOOP
    SELECT record INTO initial FROM aep.cases WHERE tenant_id=intake.tenant_id
      AND application_project_id=intake.application_project_id AND case_id=intake.case_id;
    SELECT record INTO command FROM aep.commands WHERE tenant_id=intake.tenant_id
      AND application_project_id=intake.application_project_id AND command_id=intake.command_id;
    SELECT i.input_kind INTO input_kind FROM aep.command_inputs i WHERE tenant_id=intake.tenant_id
      AND application_project_id=intake.application_project_id AND command_id=intake.command_id;
    SELECT record INTO binding FROM aep.workflow_bindings WHERE tenant_id=intake.tenant_id
      AND application_project_id=intake.application_project_id
      AND workflow_binding_id=intake.workflow_binding_id FOR SHARE;
    SELECT record INTO receipt FROM aep.command_receipts WHERE tenant_id=intake.tenant_id
      AND application_project_id=intake.application_project_id AND command_id=intake.command_id;
    IF input_kind IS DISTINCT FROM 'case_create'
      OR command->>'kind' IS DISTINCT FROM 'create'
      OR command->'case_id' IS DISTINCT FROM to_jsonb(intake.case_id)
      OR command->'workflow_binding_id' IS DISTINCT FROM to_jsonb(intake.workflow_binding_id)
      OR command->'generation' IS DISTINCT FROM '1'::jsonb
      OR command->'sequence' IS DISTINCT FROM '1'::jsonb
      OR command->'run_id' IS DISTINCT FROM 'null'::jsonb
      OR initial->'generation' IS DISTINCT FROM '1'::jsonb
      OR initial->'projection_version' IS DISTINCT FROM '0'::jsonb
      OR binding->'case_id' IS DISTINCT FROM to_jsonb(intake.case_id)
      OR binding->'generation' IS DISTINCT FROM '1'::jsonb
      OR binding->'run_id' IS DISTINCT FROM 'null'::jsonb THEN
      RAISE EXCEPTION 'Invalid Case application association' USING ERRCODE='23514';
    END IF;
    expected=jsonb_build_object('schema_version',1,'command_id',intake.command_id,
      'case_id',intake.case_id,'generation',1,'sequence',1,
      'workflow_binding_id',intake.workflow_binding_id,'run_id',NULL);
    SELECT * INTO head FROM aep.case_application_heads WHERE tenant_id=intake.tenant_id
      AND application_project_id=intake.application_project_id
      AND workflow_binding_id=intake.workflow_binding_id;
    SELECT * INTO transition FROM aep.case_transitions WHERE tenant_id=intake.tenant_id
      AND application_project_id=intake.application_project_id
      AND workflow_binding_id=intake.workflow_binding_id;
    SELECT * INTO projection FROM aep.case_projections WHERE tenant_id=intake.tenant_id
      AND application_project_id=intake.application_project_id AND case_id=intake.case_id;
    SELECT * INTO event FROM aep.case_events WHERE tenant_id=intake.tenant_id
      AND application_project_id=intake.application_project_id AND case_id=intake.case_id;
    status=receipt->>'status';
    IF status IS NOT DISTINCT FROM 'received' THEN
      IF receipt IS DISTINCT FROM expected||'{"status":"received","projection_version":0}'::jsonb
        OR transition.command_id IS NOT NULL OR projection.case_id IS NOT NULL OR event.case_id IS NOT NULL
        OR (head.command_id IS NOT NULL AND
            (head.last_applied_sequence<>0 OR head.last_transition_sequence<>0
             OR head.projection_version<>0 OR head.event_sequence<>0)) THEN
        RAISE EXCEPTION 'Unresolved Case application must not advance' USING ERRCODE='23514';
      END IF;
      CONTINUE;
    END IF;
    IF status IS NULL OR status NOT IN ('applied','rejected','expired') THEN
      RAISE EXCEPTION 'Invalid initial Case outcome' USING ERRCODE='23514';
    END IF;
    projected=CASE WHEN status='applied' THEN 1 ELSE 0 END;
    IF receipt-'reason_code' IS DISTINCT FROM
         expected||jsonb_build_object('status',status,'projection_version',projected)
      OR (receipt ? 'reason_code' AND (jsonb_typeof(receipt->'reason_code')<>'string'
          OR length(receipt->>'reason_code') NOT BETWEEN 1 AND 512))
      OR (status<>'applied' AND NOT receipt ? 'reason_code')
      OR head.command_id IS NULL OR transition.command_id IS NULL
      OR head.last_applied_sequence<>1 OR head.last_transition_sequence<>1
      OR head.projection_version<>projected OR head.event_sequence<>projected
      OR transition.projection_version<>projected OR transition.event_sequence<>projected
      OR transition.recovery_generation IS DISTINCT FROM head.recovery_generation
      OR transition.record IS DISTINCT FROM receipt THEN
      RAISE EXCEPTION 'Incomplete Case command resolution' USING ERRCODE='23514';
    END IF;
    IF projected=0 THEN
      IF projection.case_id IS NOT NULL OR event.case_id IS NOT NULL THEN
        RAISE EXCEPTION 'Negative Case resolution has no business event' USING ERRCODE='23514';
      END IF;
      CONTINUE;
    END IF;
    IF projection.case_id IS NULL OR event.case_id IS NULL
      OR projection.record-'updated_at'-'projection_version' IS DISTINCT FROM initial-'updated_at'-'projection_version'
      OR projection.record->'projection_version' IS DISTINCT FROM '1'::jsonb
      OR jsonb_typeof(projection.record->'updated_at') IS DISTINCT FROM 'string'
      OR (projection.record->>'updated_at') !~ '^\\d{4}-\\d\\d-\\d\\dT\\d\\d:\\d\\d:\\d\\d(\\.\\d{1,6})?(Z|\\+00:00)$'
      OR event.record-ARRAY['event_id','observed_at','committed_at','summary','resource_refs'] IS DISTINCT FROM
        jsonb_build_object('schema_version',1,'tenant_id',intake.tenant_id,
          'application_project_id',intake.application_project_id,'case_id',intake.case_id,
          'generation',1,'workflow_binding_id',intake.workflow_binding_id,'run_id',NULL,
          'sequence',1,'event_type','case_created','actor_kind','workflow',
          'correlation_id',intake.workflow_binding_id,'causation_id',intake.command_id,'projection_version',1)
      OR event.record->'event_id' IS DISTINCT FROM to_jsonb(event.event_id)
      OR jsonb_typeof(event.record->'summary') IS DISTINCT FROM 'string'
      OR length(event.record->>'summary') NOT BETWEEN 1 AND 16000
      OR jsonb_typeof(event.record->'resource_refs') IS DISTINCT FROM 'array'
      OR jsonb_typeof(event.record->'observed_at') IS DISTINCT FROM 'string'
      OR jsonb_typeof(event.record->'committed_at') IS DISTINCT FROM 'string'
      OR (event.record->>'observed_at') !~ '^\\d{4}-\\d\\d-\\d\\dT\\d\\d:\\d\\d:\\d\\d(\\.\\d{1,6})?(Z|\\+00:00)$'
      OR event.record->'committed_at' IS DISTINCT FROM projection.record->'updated_at' THEN
      RAISE EXCEPTION 'Incomplete Case projection and Event' USING ERRCODE='23514';
    END IF;
    PERFORM (event.record->>'observed_at')::timestamptz,
      (event.record->>'committed_at')::timestamptz;
    IF jsonb_array_length(event.record->'resource_refs')>30 OR EXISTS (
      SELECT 1 FROM jsonb_array_elements(event.record->'resource_refs') ref(value)
      WHERE jsonb_typeof(value)<>'string' OR length(value#>>'{}') NOT BETWEEN 1 AND 512
    ) THEN
      RAISE EXCEPTION 'Invalid Case Event references' USING ERRCODE='23514';
    END IF;
  END LOOP;
  RETURN NULL;
END $$;
REVOKE ALL ON FUNCTION aep.case_application_consistency() FROM PUBLIC;
"""
