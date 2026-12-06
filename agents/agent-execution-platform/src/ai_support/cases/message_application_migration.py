"""Migration 33: ordered message storage, without a worker application grant."""

from psycopg import sql


def migrate_case_message_application(connection, ledger, _runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=33").format(ledger)
    ).fetchone():
        return
    if not connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=32").format(ledger)
    ).fetchone():
        raise ValueError("Case message migration 32 must precede message application storage")
    connection.execute(_COLUMNS)
    # Earlier migration bytes stay immutable. Replace only their initial-only
    # bounds; generation one, immutable records, RLS and privileges remain.
    for table, columns, minimum in (
        (
            "case_application_heads",
            (
                "last_applied_sequence",
                "last_transition_sequence",
                "projection_version",
                "event_sequence",
            ),
            0,
        ),
        ("case_transitions", ("transition_sequence", "command_sequence"), 1),
        ("case_transitions", ("projection_version", "event_sequence"), 0),
        ("case_projections", ("transition_sequence", "projection_version"), 1),
        ("case_events", ("transition_sequence", "projection_version", "event_sequence"), 1),
    ):
        for column in columns:
            connection.execute(
                sql.SQL(
                    "ALTER TABLE aep.{} DROP CONSTRAINT {}, ADD CHECK({} BETWEEN {} AND 9007199254740991)"
                ).format(
                    sql.Identifier(table),
                    sql.Identifier(table + "_" + column + "_check"),
                    sql.Identifier(column),
                    sql.Literal(minimum),
                )
            )
    connection.execute(_HEAD_GUARD)
    connection.execute(_CONSISTENCY)
    # Existing M30 triggers call the replaced function. These three immutable
    # owners also need commit checks, including a message-only runtime INSERT.
    for table in ("case_messages", "commands", "command_inputs"):
        connection.execute(
            sql.SQL(
                "CREATE CONSTRAINT TRIGGER case_application_consistency AFTER INSERT OR UPDATE OR DELETE ON aep.{} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION aep.case_application_consistency()"
            ).format(sql.Identifier(table))
        )
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES(33)").format(ledger))


_COLUMNS = """
ALTER TABLE aep.case_application_heads ADD CONSTRAINT case_message_head_identity
  UNIQUE(tenant_id,application_project_id,case_id,generation,workflow_binding_id);
DO $$
DECLARE name text; matches integer;
BEGIN
  SELECT count(*),min(conname::text) INTO matches,name FROM pg_constraint
    WHERE conrelid='aep.case_transitions'::regclass AND contype='f'
      AND confrelid='aep.case_application_heads'::regclass;
  IF matches<>1 THEN RAISE EXCEPTION 'Unexpected Case head reference'; END IF;
  EXECUTE format('ALTER TABLE aep.case_transitions DROP CONSTRAINT %I',name);
  SELECT count(*),min(c.conname::text) INTO matches,name FROM pg_constraint c
    WHERE c.conrelid='aep.case_messages'::regclass AND c.contype='u'
      AND (SELECT array_agg(a.attname::text ORDER BY k.ordinality)
           FROM unnest(c.conkey) WITH ORDINALITY k(attnum,ordinality)
           JOIN pg_attribute a ON a.attrelid=c.conrelid AND a.attnum=k.attnum)
          =ARRAY['tenant_id','application_project_id','case_id'];
  IF matches<>1 THEN RAISE EXCEPTION 'Unexpected Case message singleton'; END IF;
  EXECUTE format('ALTER TABLE aep.case_messages DROP CONSTRAINT %I',name);
END $$;
ALTER TABLE aep.case_transitions ADD CONSTRAINT case_message_transition_head
  FOREIGN KEY(tenant_id,application_project_id,case_id,generation,workflow_binding_id)
  REFERENCES aep.case_application_heads(tenant_id,application_project_id,case_id,generation,workflow_binding_id);
ALTER TABLE aep.case_messages
  ADD COLUMN conversation_sequence bigint NOT NULL DEFAULT 1 CHECK(conversation_sequence BETWEEN 1 AND 9007199254740991),
  ADD COLUMN revision_id text GENERATED ALWAYS AS(record_digest) STORED,
  ADD COLUMN generation bigint NOT NULL DEFAULT 1 CHECK(generation=1),
  ADD COLUMN command_id text,
  ADD COLUMN workflow_binding_id text,
  ADD COLUMN transition_sequence bigint,
  ADD CONSTRAINT case_message_association CHECK(
    (conversation_sequence=1 AND command_id IS NULL AND workflow_binding_id IS NULL AND transition_sequence IS NULL)
    OR (conversation_sequence>1 AND command_id IS NOT NULL AND workflow_binding_id IS NOT NULL
        AND transition_sequence IS NOT NULL AND transition_sequence BETWEEN 2 AND 9007199254740991)),
  ADD CONSTRAINT case_conversation_sequence UNIQUE(tenant_id,application_project_id,case_id,conversation_sequence),
  ADD CONSTRAINT case_message_command UNIQUE(tenant_id,application_project_id,command_id),
  ADD CONSTRAINT case_message_intake FOREIGN KEY(tenant_id,application_project_id,case_id)
    REFERENCES aep.case_intakes(tenant_id,application_project_id,case_id) DEFERRABLE INITIALLY DEFERRED,
  ADD CONSTRAINT case_message_transition FOREIGN KEY(tenant_id,application_project_id,case_id,generation,workflow_binding_id,command_id,transition_sequence)
    REFERENCES aep.case_transitions(tenant_id,application_project_id,case_id,generation,workflow_binding_id,command_id,transition_sequence)
    DEFERRABLE INITIALLY DEFERRED;
"""

_HEAD_GUARD = """
CREATE OR REPLACE FUNCTION aep.case_application_head_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP='DELETE' THEN
    RAISE EXCEPTION 'Immutable Case application identity' USING ERRCODE='23514';
  ELSIF TG_OP='INSERT' THEN
    IF NEW.last_applied_sequence NOT IN (0,1) OR NEW.last_transition_sequence<>NEW.last_applied_sequence THEN
      RAISE EXCEPTION 'Case application starts at the initial command' USING ERRCODE='23514';
    END IF;
  ELSIF (to_jsonb(NEW)-ARRAY['last_applied_sequence','last_transition_sequence','projection_version','event_sequence'])
      IS DISTINCT FROM
    (to_jsonb(OLD)-ARRAY['last_applied_sequence','last_transition_sequence','projection_version','event_sequence']) THEN
    RAISE EXCEPTION 'Immutable Case application identity' USING ERRCODE='23514';
  ELSIF NEW IS DISTINCT FROM OLD AND (
    NEW.last_applied_sequence<>OLD.last_applied_sequence+1
    OR NEW.last_transition_sequence<>OLD.last_transition_sequence+1
    OR NEW.projection_version NOT BETWEEN OLD.projection_version AND OLD.projection_version+1
    OR NEW.event_sequence-OLD.event_sequence<>NEW.projection_version-OLD.projection_version) THEN
    RAISE EXCEPTION 'Case application must advance exactly one command' USING ERRCODE='23514';
  END IF;
  RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION aep.case_application_head_guard() FROM PUBLIC;
DROP TRIGGER application_head_guard ON aep.case_application_heads;
CREATE TRIGGER application_head_guard BEFORE INSERT OR UPDATE OR DELETE ON aep.case_application_heads
  FOR EACH ROW EXECUTE FUNCTION aep.case_application_head_guard();
"""

_CONSISTENCY = r"""
CREATE OR REPLACE FUNCTION aep.case_application_consistency() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  before_row jsonb; after_row jsonb; intake record; item record;
  initial jsonb; previous jsonb; binding jsonb; command jsonb; receipt jsonb; expected jsonb;
  input_row aep.command_inputs%ROWTYPE; head aep.case_application_heads%ROWTYPE;
  transition aep.case_transitions%ROWTYPE; projection aep.case_projections%ROWTYPE;
  event aep.case_events%ROWTYPE; message aep.case_messages%ROWTYPE;
  processed bigint; seen bigint; projected bigint; conversation bigint; status text;
  initialized boolean; initial_present boolean; decision text;
BEGIN
  IF TG_OP<>'INSERT' THEN before_row=to_jsonb(OLD); END IF;
  IF TG_OP<>'DELETE' THEN after_row=to_jsonb(NEW); END IF;
  FOR intake IN SELECT i.* FROM aep.case_intakes i WHERE EXISTS (
    SELECT 1 FROM (VALUES(before_row),(after_row)) changed(value)
    WHERE i.tenant_id=changed.value->>'tenant_id'
      AND i.application_project_id=changed.value->>'application_project_id'
      AND CASE TG_TABLE_NAME
        WHEN 'workflow_bindings' THEN i.workflow_binding_id=changed.value->>'workflow_binding_id'
        WHEN 'command_receipts' THEN EXISTS(SELECT 1 FROM aep.commands c
          WHERE c.tenant_id=i.tenant_id AND c.application_project_id=i.application_project_id
            AND c.command_id=changed.value->>'command_id' AND c.workflow_binding_id=i.workflow_binding_id)
        WHEN 'commands' THEN i.workflow_binding_id=changed.value->>'workflow_binding_id'
        WHEN 'command_inputs' THEN EXISTS(SELECT 1 FROM aep.commands c
          WHERE c.tenant_id=i.tenant_id AND c.application_project_id=i.application_project_id
            AND c.command_id=changed.value->>'command_id' AND c.workflow_binding_id=i.workflow_binding_id)
        ELSE i.case_id=changed.value->>'case_id'
      END
  ) LOOP
    -- Serialize consistency at the same Case-before-binding boundary as the
    -- future caller. Current fence values never become historical authority.
    PERFORM 1 FROM aep.case_fences WHERE tenant_id=intake.tenant_id
      AND application_project_id=intake.application_project_id AND case_id=intake.case_id FOR SHARE;
    SELECT record INTO binding FROM aep.workflow_bindings WHERE tenant_id=intake.tenant_id
      AND application_project_id=intake.application_project_id
      AND workflow_binding_id=intake.workflow_binding_id FOR SHARE;
    SELECT record INTO initial FROM aep.cases WHERE tenant_id=intake.tenant_id
      AND application_project_id=intake.application_project_id AND case_id=intake.case_id;
    IF initial->'generation' IS DISTINCT FROM '1'::jsonb
      OR initial->'projection_version' IS DISTINCT FROM '0'::jsonb
      OR binding->'case_id' IS DISTINCT FROM to_jsonb(intake.case_id)
      OR binding->'generation' IS DISTINCT FROM '1'::jsonb
      OR binding->'run_id' IS DISTINCT FROM 'null'::jsonb THEN
      RAISE EXCEPTION 'Invalid Case application association' USING ERRCODE='23514';
    END IF;
    SELECT * INTO head FROM aep.case_application_heads WHERE tenant_id=intake.tenant_id
      AND application_project_id=intake.application_project_id AND workflow_binding_id=intake.workflow_binding_id;
    processed=coalesce(head.last_applied_sequence,0); seen=0; projected=0; conversation=1;
    previous=initial; initialized=false; initial_present=false;
    FOR item IN SELECT * FROM aep.commands WHERE tenant_id=intake.tenant_id
      AND application_project_id=intake.application_project_id
      AND workflow_binding_id=intake.workflow_binding_id ORDER BY sequence
    LOOP
      command=item.record;
      SELECT * INTO input_row FROM aep.command_inputs WHERE tenant_id=intake.tenant_id
        AND application_project_id=intake.application_project_id AND command_id=item.command_id;
      SELECT record INTO receipt FROM aep.command_receipts WHERE tenant_id=intake.tenant_id
        AND application_project_id=intake.application_project_id AND command_id=item.command_id;
      SELECT * INTO transition FROM aep.case_transitions WHERE tenant_id=intake.tenant_id
        AND application_project_id=intake.application_project_id AND command_id=item.command_id;
      expected=jsonb_build_object('schema_version',1,'command_id',item.command_id,
        'case_id',intake.case_id,'generation',1,'sequence',item.sequence,
        'workflow_binding_id',intake.workflow_binding_id,'run_id',NULL);
      status=receipt->>'status';
      IF item.sequence=1 OR command->>'kind'='message' OR item.sequence<=processed THEN
        IF command->'case_id' IS DISTINCT FROM to_jsonb(intake.case_id)
          OR command->'workflow_binding_id' IS DISTINCT FROM to_jsonb(intake.workflow_binding_id)
          OR command->'sequence' IS DISTINCT FROM to_jsonb(item.sequence)
          OR command->'generation' IS DISTINCT FROM '1'::jsonb
          OR command->'run_id' IS DISTINCT FROM 'null'::jsonb
          OR command->>'payload_ref' IS DISTINCT FROM item.command_id
          OR input_row.canonical_bytes IS NULL
          OR convert_from(input_row.canonical_bytes,'UTF8')::jsonb IS DISTINCT FROM input_row.record
          OR command->>'payload_digest' IS DISTINCT FROM encode(sha256(input_row.canonical_bytes),'hex') THEN
          RAISE EXCEPTION 'Invalid Case command input association' USING ERRCODE='23514';
        END IF;
      END IF;
      IF item.sequence=1 THEN
        initial_present=true;
        IF item.command_id IS DISTINCT FROM intake.command_id
          OR command->>'kind' IS DISTINCT FROM 'create' OR input_row.input_kind IS DISTINCT FROM 'case_create' THEN
          RAISE EXCEPTION 'Invalid initial Case command' USING ERRCODE='23514';
        END IF;
        SELECT * INTO message FROM aep.case_messages WHERE tenant_id=intake.tenant_id
          AND application_project_id=intake.application_project_id AND case_id=intake.case_id AND conversation_sequence=1;
        IF message.message_id IS NULL OR message.record IS DISTINCT FROM jsonb_build_object(
          'message_id',message.message_id,'case_id',intake.case_id,'principal_id',command->>'principal_id',
          'message',input_row.record->'request'->'message','created_at',input_row.record->'received_at')
          OR input_row.record->>'actor_principal_id' IS DISTINCT FROM command->>'principal_id'
          OR command->'received_at' IS DISTINCT FROM input_row.record->'received_at' THEN
          RAISE EXCEPTION 'Invalid original Case conversation seed' USING ERRCODE='23514';
        END IF;
      END IF;
      IF item.sequence>processed THEN
        IF transition.command_id IS NOT NULL OR status IS NULL OR status NOT IN ('received','reconciliation_required')
          OR (item.sequence=1 AND (status<>'received' OR receipt ? 'reason_code'))
          OR receipt-'reason_code' IS DISTINCT FROM expected||jsonb_build_object('status',status,'projection_version',0)
          OR (receipt ? 'reason_code' AND (jsonb_typeof(receipt->'reason_code')<>'string' OR length(receipt->>'reason_code') NOT BETWEEN 1 AND 512)) THEN
          RAISE EXCEPTION 'Unresolved Case commands cannot be skipped' USING ERRCODE='23514';
        END IF;
        CONTINUE;
      END IF;
      seen=seen+1;
      IF item.sequence<>seen OR transition.command_id IS NULL
        OR transition.transition_sequence<>seen OR transition.command_sequence<>item.sequence
        OR status IS NULL OR status NOT IN ('applied','rejected','expired') THEN
        RAISE EXCEPTION 'Case command and transition gap' USING ERRCODE='23514';
      END IF;
      IF item.sequence>1 THEN
        IF command->>'kind' IS DISTINCT FROM 'message' OR input_row.input_kind IS DISTINCT FROM 'case_message'
          OR input_row.record->>'case_id' IS DISTINCT FROM intake.case_id
          OR input_row.record->>'actor_principal_id' IS DISTINCT FROM command->>'principal_id'
          OR input_row.record->'request'->'generation' IS DISTINCT FROM command->'generation'
          OR input_row.record->'request'->'expected_objective_revision' IS DISTINCT FROM command->'expected_objective_revision'
          OR command->'expected_objective_revision' IS DISTINCT FROM previous->'objective_revision'
          OR command->'received_at' IS DISTINCT FROM input_row.record->'received_at'
          OR command->'deadline' IS DISTINCT FROM input_row.record->'expires_at' THEN
          RAISE EXCEPTION 'Invalid Case message application association' USING ERRCODE='23514';
        END IF;
        -- The selected closed preimage contains strings and safe integer scalars
        -- only. Explicit sorted keys avoid jsonb display-order/whitespace hashes.
        decision='{"application_project_id":'||to_jsonb(intake.application_project_id)::text
          ||',"case_id":'||to_jsonb(intake.case_id)::text||',"command_id":'||to_jsonb(item.command_id)::text
          ||',"expected_objective_revision":'||(command->'expected_objective_revision')::text
          ||',"generation":1,"input_digest":'||(command->'payload_digest')::text
          ||',"operation":"commit_case_message","schema_version":1,"tenant_id":'||to_jsonb(intake.tenant_id)::text
          ||',"transition_sequence":'||seen::text||',"workflow_binding_id":'||to_jsonb(intake.workflow_binding_id)::text||'}';
        IF transition.decision_digest IS DISTINCT FROM encode(sha256(convert_to(decision,'UTF8')),'hex') THEN
          RAISE EXCEPTION 'Invalid Case message decision identity' USING ERRCODE='23514';
        END IF;
      ELSE
        initialized=status='applied';
        IF transition.recovery_generation IS DISTINCT FROM head.recovery_generation THEN
          RAISE EXCEPTION 'Invalid initial historical recovery association' USING ERRCODE='23514';
        END IF;
      END IF;
      IF status='applied' THEN
        IF NOT initialized THEN
          RAISE EXCEPTION 'Negative initialization cannot publish conversation' USING ERRCODE='23514';
        END IF;
        projected=projected+1;
      END IF;
      IF receipt-'reason_code' IS DISTINCT FROM expected||jsonb_build_object('status',status,'projection_version',projected)
        OR (receipt ? 'reason_code' AND (jsonb_typeof(receipt->'reason_code')<>'string' OR length(receipt->>'reason_code') NOT BETWEEN 1 AND 512))
        OR (status<>'applied' AND NOT receipt ? 'reason_code')
        OR transition.record IS DISTINCT FROM receipt OR transition.projection_version<>projected OR transition.event_sequence<>projected THEN
        RAISE EXCEPTION 'Incomplete Case command resolution' USING ERRCODE='23514';
      END IF;
      SELECT * INTO projection FROM aep.case_projections WHERE tenant_id=intake.tenant_id
        AND application_project_id=intake.application_project_id AND command_id=item.command_id;
      SELECT * INTO event FROM aep.case_events WHERE tenant_id=intake.tenant_id
        AND application_project_id=intake.application_project_id AND command_id=item.command_id;
      IF item.sequence>1 THEN
        SELECT * INTO message FROM aep.case_messages WHERE tenant_id=intake.tenant_id
          AND application_project_id=intake.application_project_id AND command_id=item.command_id;
      END IF;
      IF status<>'applied' THEN
        IF projection.case_id IS NOT NULL OR event.case_id IS NOT NULL
          OR (item.sequence>1 AND message.message_id IS NOT NULL) THEN
          RAISE EXCEPTION 'Negative Case resolution has no business tuple' USING ERRCODE='23514';
        END IF;
        CONTINUE;
      END IF;
      IF item.sequence>1 THEN
        conversation=conversation+1;
        IF message.message_id IS NULL OR message.conversation_sequence<>conversation
          OR message.record IS DISTINCT FROM jsonb_build_object('message_id',message.message_id,
            'case_id',intake.case_id,'principal_id',command->>'principal_id',
            'message',input_row.record->'request'->'message','created_at',input_row.record->'received_at') THEN
          RAISE EXCEPTION 'Incomplete Case conversation tuple' USING ERRCODE='23514';
        END IF;
      END IF;
      IF projection.case_id IS NULL OR event.case_id IS NULL
        OR projection.projection_version<>projected OR projection.transition_sequence<>seen
        OR event.event_sequence<>projected OR event.projection_version<>projected OR event.transition_sequence<>seen
        OR projection.record-'updated_at'-'projection_version' IS DISTINCT FROM previous-'updated_at'-'projection_version'
        OR projection.record->'projection_version' IS DISTINCT FROM to_jsonb(projected)
        OR jsonb_typeof(projection.record->'updated_at') IS DISTINCT FROM 'string'
        OR (projection.record->>'updated_at') !~ '^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d{1,6})?(Z|\+00:00)$'
        OR event.record-ARRAY['event_id','observed_at','committed_at','summary','resource_refs'] IS DISTINCT FROM
          jsonb_build_object('schema_version',1,'tenant_id',intake.tenant_id,'application_project_id',intake.application_project_id,
            'case_id',intake.case_id,'generation',1,'workflow_binding_id',intake.workflow_binding_id,'run_id',NULL,
            'sequence',projected,'event_type',CASE WHEN seen=1 THEN 'case_created' ELSE 'conversation_changed' END,
            'actor_kind','workflow','correlation_id',intake.workflow_binding_id,'causation_id',item.command_id,'projection_version',projected)
        OR event.record->'event_id' IS DISTINCT FROM to_jsonb(event.event_id)
        OR jsonb_typeof(event.record->'summary') IS DISTINCT FROM 'string' OR length(event.record->>'summary') NOT BETWEEN 1 AND 16000
        OR jsonb_typeof(event.record->'resource_refs') IS DISTINCT FROM 'array'
        OR jsonb_typeof(event.record->'observed_at') IS DISTINCT FROM 'string'
        OR jsonb_typeof(event.record->'committed_at') IS DISTINCT FROM 'string'
        OR (event.record->>'observed_at') !~ '^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d{1,6})?(Z|\+00:00)$'
        OR event.record->'committed_at' IS DISTINCT FROM projection.record->'updated_at' THEN
        RAISE EXCEPTION 'Incomplete Case projection and Event' USING ERRCODE='23514';
      END IF;
      PERFORM (event.record->>'observed_at')::timestamptz,(event.record->>'committed_at')::timestamptz;
      IF jsonb_array_length(event.record->'resource_refs')>30 OR EXISTS(
        SELECT 1 FROM jsonb_array_elements(event.record->'resource_refs') ref(value)
        WHERE jsonb_typeof(value)<>'string' OR length(value#>>'{}') NOT BETWEEN 1 AND 512) THEN
        RAISE EXCEPTION 'Invalid Case Event references' USING ERRCODE='23514';
      END IF;
      previous=projection.record;
    END LOOP;
    IF NOT initial_present OR seen<>processed OR (head.command_id IS NOT NULL AND
        (head.last_transition_sequence<>processed OR head.projection_version<>projected OR head.event_sequence<>projected))
      OR (SELECT count(*) FROM aep.case_transitions WHERE tenant_id=intake.tenant_id AND application_project_id=intake.application_project_id AND workflow_binding_id=intake.workflow_binding_id)<>processed
      OR (SELECT count(*) FROM aep.case_projections WHERE tenant_id=intake.tenant_id AND application_project_id=intake.application_project_id AND case_id=intake.case_id)<>projected
      OR (SELECT count(*) FROM aep.case_events WHERE tenant_id=intake.tenant_id AND application_project_id=intake.application_project_id AND case_id=intake.case_id)<>projected
      OR (SELECT count(*) FROM aep.case_messages WHERE tenant_id=intake.tenant_id AND application_project_id=intake.application_project_id AND case_id=intake.case_id)<>conversation THEN
      RAISE EXCEPTION 'Incomplete Case application watermarks' USING ERRCODE='23514';
    END IF;
  END LOOP;
  RETURN NULL;
END $$;
REVOKE ALL ON FUNCTION aep.case_application_consistency() FROM PUBLIC;
"""
