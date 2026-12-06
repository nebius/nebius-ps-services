"""Migration 32: immutable received-only message inputs in the existing journal."""

from psycopg import sql


def migrate_case_messages(connection, ledger, _runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=32").format(ledger)
    ).fetchone():
        return
    if not connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=31").format(ledger)
    ).fetchone():
        raise ValueError("Configuration evidence migration 31 must precede Case messages")
    # The existing approval/create clauses and their separate INSERT guard stay
    # intact. Only the new kind gets the additional closed envelope and joins.
    connection.execute("""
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
           AND convert_from(canonical_bytes,'UTF8')::jsonb=record
           AND record->>'source_operation'='messages_case')
        ) IS TRUE);
        CREATE FUNCTION aep.case_message_input_guard() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE command jsonb; binding jsonb; human jsonb; request jsonb;
          keys text[] := ARRAY['source_operation','initiating_authority','case_id',
            'actor_principal_id','request','request_digest','registration','registration_head',
            'registration_observation_digest','policy','source_context','received_at','expires_at'];
          human_keys text[] := ARRAY['session_hash','principal_id','identity_provider_id',
            'provider_revision','recovery_generation','original_session_expires_at'];
        BEGIN
          IF NEW.input_kind<>'case_message' THEN RETURN NEW; END IF;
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
            AND request ?& ARRAY['message','generation','expected_objective_revision']
            AND request-ARRAY['message','generation','expected_objective_revision']='{}'::jsonb
            AND jsonb_typeof(request->'message')='string'
            AND length(request->>'message') BETWEEN 1 AND 16000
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
            RAISE EXCEPTION 'Invalid closed Case message input' USING ERRCODE='23514';
          END IF;
          SELECT c.record,b.record INTO command,binding FROM aep.commands c
            JOIN aep.workflow_bindings b USING(tenant_id,application_project_id,workflow_binding_id)
            JOIN aep.case_intakes i USING(tenant_id,application_project_id,workflow_binding_id)
            WHERE c.tenant_id=NEW.tenant_id AND c.application_project_id=NEW.application_project_id
              AND c.command_id=NEW.command_id AND i.case_id=NEW.record->>'case_id';
          IF command IS NULL OR command->>'kind' IS DISTINCT FROM 'message'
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
            OR (NEW.record->>'expires_at')::timestamptz > (human->>'original_session_expires_at')::timestamptz
            OR (NEW.record->>'expires_at')::timestamptz > (binding->>'generation_deadline')::timestamptz THEN
            RAISE EXCEPTION 'Invalid Case message association' USING ERRCODE='23514';
          END IF;
          RETURN NEW;
        END $$;
        REVOKE ALL ON FUNCTION aep.case_message_input_guard() FROM PUBLIC;
        CREATE TRIGGER case_message_input BEFORE INSERT ON aep.command_inputs
          FOR EACH ROW EXECUTE FUNCTION aep.case_message_input_guard();
    """)
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES(32)").format(ledger))
