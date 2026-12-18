"""Fixed original-only SQL consistency, never a Human or workload issuer."""

FLAT_BODY = r"""
DECLARE item record; rendered text; parts text[]='{}'; number numeric;
BEGIN
  IF jsonb_typeof(value) IS DISTINCT FROM 'object' THEN
    RAISE EXCEPTION 'Case notification original rejected' USING ERRCODE='23514';
  END IF;
  FOR item IN SELECT key,val FROM jsonb_each(value) x(key,val) ORDER BY key COLLATE "C" LOOP
    IF jsonb_typeof(item.val)='number' THEN
      number=(item.val#>>'{}')::numeric;
      IF number<>trunc(number) OR abs(number)>9007199254740991 THEN
        RAISE EXCEPTION 'Case notification original rejected' USING ERRCODE='23514';
      END IF;
      rendered=(number::bigint)::text;
    ELSIF jsonb_typeof(item.val) IN ('string','null') THEN rendered=item.val::text;
    ELSE RAISE EXCEPTION 'Case notification original rejected' USING ERRCODE='23514';
    END IF;
    parts=array_append(parts,to_jsonb(item.key)::text||':'||rendered);
  END LOOP;
  RETURN convert_to('{'||array_to_string(parts,',')||'}','UTF8');
END
"""

EXPECTED_BODY = r"""
DECLARE intake aep.case_intakes%ROWTYPE; command jsonb; payload aep.command_inputs%ROWTYPE;
  workflow jsonb; registration jsonb; context jsonb; audience jsonb; source jsonb; recovery text;
BEGIN
  SELECT * INTO intake FROM aep.case_intakes WHERE tenant_id=tenant
    AND application_project_id=project AND case_id=identity;
  SELECT record INTO command FROM aep.commands WHERE tenant_id=tenant
    AND application_project_id=project AND command_id=intake.command_id;
  SELECT * INTO payload FROM aep.command_inputs WHERE tenant_id=tenant
    AND application_project_id=project AND command_id=intake.command_id;
  SELECT record INTO workflow FROM aep.workflow_bindings WHERE tenant_id=tenant
    AND application_project_id=project AND workflow_binding_id=intake.workflow_binding_id;
  registration=payload.record->'registration'; context=payload.record->'source_context';
  audience=context->'audience'; source=context->'source_binding'; recovery=context->>'recovery_generation';
  IF intake.case_id IS NULL OR command IS NULL OR payload.command_id IS NULL OR workflow IS NULL
    OR command->>'kind' IS DISTINCT FROM 'create' OR command->'sequence' IS DISTINCT FROM '1'::jsonb
    OR command->'generation' IS DISTINCT FROM '1'::jsonb OR command->'run_id' IS DISTINCT FROM 'null'::jsonb
    OR command->>'tenant_id' IS DISTINCT FROM tenant OR command->>'application_project_id' IS DISTINCT FROM project
    OR command->>'case_id' IS DISTINCT FROM identity OR command->>'payload_ref' IS DISTINCT FROM intake.command_id
    OR command->>'workflow_binding_id' IS DISTINCT FROM intake.workflow_binding_id
    OR payload.input_kind IS DISTINCT FROM 'case_create' OR payload.canonical_bytes IS NULL
    OR convert_from(payload.canonical_bytes,'UTF8')::jsonb IS DISTINCT FROM payload.record
    OR command->>'payload_digest' IS DISTINCT FROM encode(sha256(payload.canonical_bytes),'hex')
    OR payload.record->>'source_operation' IS DISTINCT FROM 'create_case'
    OR payload.record->>'case_id' IS DISTINCT FROM identity
    OR payload.record->>'actor_principal_id' IS DISTINCT FROM command->>'principal_id'
    OR context->>'principal_id' IS DISTINCT FROM command->>'principal_id'
    OR payload.record->'request'->>'application_project_id' IS DISTINCT FROM project
    OR workflow->>'case_id' IS DISTINCT FROM identity OR workflow->'generation' IS DISTINCT FROM '1'::jsonb
    OR workflow->'run_id' IS DISTINCT FROM 'null'::jsonb
    OR workflow->>'workflow_id' IS DISTINCT FROM 'case-'||identity||'-1'
    OR workflow->'registration' IS DISTINCT FROM registration
    OR workflow->'registration_observation_digest' IS DISTINCT FROM payload.record->'registration_observation_digest'
    OR workflow->'release' IS DISTINCT FROM registration->'release_manifest_digest'
    OR registration->>'tenant_id' IS DISTINCT FROM tenant OR registration->>'application_project_id' IS DISTINCT FROM project
    OR context->>'tenant_id' IS DISTINCT FROM tenant OR context->>'application_project_id' IS DISTINCT FROM project
    OR audience->>'tenant_id' IS DISTINCT FROM tenant OR audience->>'application_project_id' IS DISTINCT FROM project
    OR audience->>'recovery_generation' IS DISTINCT FROM recovery
    OR command->'audience_id' IS DISTINCT FROM audience->'output_audience_id'
    OR source IS NULL OR (source='null'::jsonb AND (
      payload.record->'request'->>'source_binding_id' IS NOT NULL
      OR context->'principal_grant' IS DISTINCT FROM 'null'::jsonb
      OR context->'audience_grant' IS DISTINCT FROM 'null'::jsonb
      OR audience->'output_audience_id' IS DISTINCT FROM registration->'intake_audience_id'))
    OR (source<>'null'::jsonb AND (
      source->'source_binding_id' IS DISTINCT FROM payload.record->'request'->'source_binding_id'
      OR source->'output_audience_id' IS DISTINCT FROM audience->'output_audience_id'
      OR source->>'tenant_id' IS DISTINCT FROM tenant OR source->>'application_project_id' IS DISTINCT FROM project
      OR source->>'recovery_generation' IS DISTINCT FROM recovery
      OR context->'principal_grant'->'source_binding_digest' IS DISTINCT FROM context->'audience_grant'->'source_binding_digest')) THEN
    RAISE EXCEPTION 'Case notification original rejected' USING ERRCODE='23514';
  END IF;
  RETURN @FIXED@::jsonb||jsonb_build_object(
    'tenant_id',tenant,'application_project_id',project,'case_id',identity,
    'workflow_binding_id',intake.workflow_binding_id,'workflow_id',workflow->'workflow_id',
    'initial_command_id',intake.command_id,
    'initial_command_digest',encode(sha256(aep.case_notification_flat_bytes(command)),'hex'),
    'canonical_input_digest',command->'payload_digest',
    'registration_id',registration->'registration_id','registration_revision',registration->'revision',
    'registration_digest',encode(sha256(aep.case_notification_flat_bytes(registration)),'hex'),
    'registration_observation_digest',payload.record->'registration_observation_digest',
    'release_manifest_digest',registration->'release_manifest_digest','recovery_generation',recovery,
    'source_binding_id',source->'source_binding_id','source_binding_revision',source->'revision',
    'source_binding_digest',CASE WHEN source='null'::jsonb THEN NULL ELSE context->'principal_grant'->'source_binding_digest' END,
    'audience_command_id',intake.command_id,'output_audience_id',audience->'output_audience_id',
    'audience_revision',audience->'revision','audience_digest',context->'audience_digest');
END
"""

GUARD_BODY = r"""
DECLARE original_xid xid; expected jsonb; item record;
BEGIN
  IF TG_OP<>'INSERT' THEN
    RAISE EXCEPTION 'Immutable Case notification original' USING ERRCODE='23514';
  END IF;
  SELECT xmin INTO original_xid FROM aep.case_intakes WHERE tenant_id=NEW.tenant_id
    AND application_project_id=NEW.application_project_id AND case_id=NEW.case_id;
  -- This is a bounded same-transaction correspondence check, not authentication.
  -- The actual authenticated Cases.produce owner supplies the complete tuple.
  IF original_xid IS DISTINCT FROM pg_current_xact_id()::xid THEN
    RAISE EXCEPTION 'Case notification original requires fresh intake' USING ERRCODE='23514';
  END IF;
  expected=aep.case_notification_expected(NEW.tenant_id,NEW.application_project_id,NEW.case_id);
  IF NEW.generation<>1 OR NEW.record IS DISTINCT FROM expected
    OR NEW.command_id IS DISTINCT FROM expected->>'initial_command_id'
    OR NEW.workflow_binding_id IS DISTINCT FROM expected->>'workflow_binding_id'
    OR octet_length(NEW.canonical_bytes) NOT BETWEEN 1 AND 16384
    OR NEW.canonical_bytes IS DISTINCT FROM aep.case_notification_flat_bytes(expected)
    OR NEW.record_digest IS DISTINCT FROM encode(sha256(NEW.canonical_bytes),'hex') THEN
    RAISE EXCEPTION 'Case notification original rejected' USING ERRCODE='23514';
  END IF;
  IF (expected->'source_binding_id'='null'::jsonb) IS DISTINCT FROM (expected->'source_binding_revision'='null'::jsonb)
    OR (expected->'source_binding_id'='null'::jsonb) IS DISTINCT FROM (expected->'source_binding_digest'='null'::jsonb) THEN
    RAISE EXCEPTION 'Case notification original rejected' USING ERRCODE='23514';
  END IF;
  FOR item IN SELECT key,value FROM jsonb_each(expected) LOOP
    IF item.key=ANY(@DIGESTS@::text[]) THEN
      IF item.value<>'null'::jsonb AND (jsonb_typeof(item.value)<>'string' OR (item.value#>>'{}') !~ '^[a-f0-9]{64}$') THEN
        RAISE EXCEPTION 'Case notification original rejected' USING ERRCODE='23514';
      END IF;
    ELSIF item.key=ANY(@NUMBERS@::text[]) THEN
      IF item.value<>'null'::jsonb AND (jsonb_typeof(item.value)<>'number' OR (item.value#>>'{}')::numeric NOT BETWEEN 1 AND 9007199254740991) THEN
        RAISE EXCEPTION 'Case notification original rejected' USING ERRCODE='23514';
      END IF;
    ELSIF item.value<>'null'::jsonb AND (jsonb_typeof(item.value)<>'string' OR length(item.value#>>'{}') NOT BETWEEN 1 AND 512) THEN
      RAISE EXCEPTION 'Case notification original rejected' USING ERRCODE='23514';
    END IF;
    IF item.value='null'::jsonb AND NOT item.key=ANY(@NULLABLE@::text[]) THEN
      RAISE EXCEPTION 'Case notification original rejected' USING ERRCODE='23514';
    END IF;
  END LOOP;
  RETURN NEW;
END
"""

CONSISTENCY_BODY = r"""
DECLARE original aep.case_notification_originals%ROWTYPE; expected jsonb;
BEGIN
  expected=aep.case_notification_expected(NEW.tenant_id,NEW.application_project_id,NEW.case_id);
  SELECT * INTO original FROM aep.case_notification_originals WHERE tenant_id=NEW.tenant_id
    AND application_project_id=NEW.application_project_id AND case_id=NEW.case_id AND generation=1;
  IF original.case_id IS NULL OR original.record IS DISTINCT FROM expected
    OR original.canonical_bytes IS DISTINCT FROM aep.case_notification_flat_bytes(expected)
    OR original.record_digest IS DISTINCT FROM encode(sha256(original.canonical_bytes),'hex') THEN
    RAISE EXCEPTION 'Incomplete Case notification original' USING ERRCODE='23514';
  END IF;
  RETURN NULL;
END
"""

IMMUTABLE_BODY = (
    "BEGIN RAISE EXCEPTION 'Immutable Case notification original' USING ERRCODE='23514'; END"
)
