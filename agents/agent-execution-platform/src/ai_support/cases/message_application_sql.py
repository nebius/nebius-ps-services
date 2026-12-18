"""Closed message-Case wire rendering and the single M30/M33 application writer.

This unnumbered contribution is installed only by the protected schema owner.
It does not register a migration, expose a transport or authenticate TLS itself.
"""

from __future__ import annotations

import json

# Each leaf is fixed by the selected wire schema. There is deliberately no
# recursive JSON renderer: registry originals can contain fractional values and
# remain authenticated original bytes at their owning boundary.
RECORD_FIELDS = {
    "request": {
        "schema_version": "one",
        "command_id": "text",
        "workflow_binding_id": "text",
        "transition_sequence": "later",
        "decision_digest": "digest",
    },
    "decision": {
        "schema_version": "one",
        "operation": "text",
        "tenant_id": "text",
        "application_project_id": "text",
        "case_id": "text",
        "command_id": "text",
        "workflow_binding_id": "text",
        "generation": "one",
        "input_digest": "digest",
        "expected_objective_revision": "positive",
        "transition_sequence": "later",
    },
    "receipt": {
        "schema_version": "one",
        "command_id": "text",
        "case_id": "text",
        "generation": "one",
        "run_id": "null",
        "workflow_binding_id": "text",
        "sequence": "positive",
        "status": "text",
        "projection_version": "zero",
    },
    "projection": {
        "case_id": "text",
        "application_project_id": "text",
        "generation": "one",
        "objective_revision": "one",
        "phase": "text",
        "execution_health": "text",
        "projection_version": "zero",
        "updated_at": "text",
        "delivery_status": "text",
        "cleanup_pending": "false",
        "events_cursor": "text",
        "steering": "null",
        "authorization": "null",
        "run_id": "null",
        "investigation_command_id": "null",
    },
    "event": {
        "schema_version": "one",
        "tenant_id": "text",
        "application_project_id": "text",
        "case_id": "text",
        "generation": "one",
        "workflow_binding_id": "text",
        "run_id": "null",
        "sequence": "positive",
        "event_id": "text",
        "event_type": "text",
        "observed_at": "text",
        "committed_at": "text",
        "actor_kind": "text",
        "correlation_id": "text",
        "causation_id": "text",
        "projection_version": "positive",
        "summary": "text",
        "resource_refs": "empty_array",
    },
}
RECORD_FIELDS["message"] = dict.fromkeys(
    ("message_id", "case_id", "principal_id", "created_at"), "text"
)
RECORD_FIELDS["message"]["message"] = "content"
RECORD_FIELDS["message_request"] = {
    "generation": "one",
    "expected_objective_revision": "positive",
    "message": "content",
}
RECORD_FIELDS["negative_receipt"] = {**RECORD_FIELDS["receipt"], "reason_code": "text"}
# Existing closed digest preimages, retained from the worker and Case readers.
# These are not new wire records and never serialize a registry or arbitrary JSON.
RECORD_FIELDS["worker_install_intent"] = {
    "schema_version": "one",
    "operation": "text",
    "credential_purpose": "message_purpose",
    "registration_id": "text",
    "pod_uid": "text",
    "enrollment_digest": "digest",
    "issuer_trust_digest": "digest",
    "expires_at": "text",
    "csr_sha256": "digest",
    "certificate_chain_digest": "digest",
}
RECORD_FIELDS["case_registration"] = {
    **dict.fromkeys(
        (
            "registration_id",
            "tenant_id",
            "application_project_id",
            "environment_id",
            "deployment_id",
            "policy_id",
            "intake_audience_id",
            "temporal_namespace",
            "worker_deployment_name",
            "worker_build_id",
        ),
        "text",
    ),
    **dict.fromkeys(("configuration_digest", "release_manifest_digest", "policy_digest"), "digest"),
    **dict.fromkeys(
        (
            "revision",
            "start_intent_ttl_seconds",
            "max_pending_commands",
            "max_pending_command_bytes",
            "reserved_control_commands",
            "reserved_control_bytes",
        ),
        "positive",
    ),
}


def _literal(value):
    return "'" + value.replace("'", "''") + "'"


def _record_branch(kind, fields):
    keys = "ARRAY[" + ",".join(_literal(k) for k in sorted(fields)) + "]::text[]"
    conditions = [f"value ?& {keys}", f"value - {keys} = '{{}}'::jsonb"]
    parts = []
    constants = {
        "one": "1",
        "null": "null",
        "false": "false",
        "empty_array": "[]",
        "message_purpose": '"commit_case_message"',
    }
    for name, leaf in sorted(fields.items()):
        field = "value->" + _literal(name)
        text = "value->>" + _literal(name)
        if leaf in {"text", "digest", "content"}:
            conditions.append(f"jsonb_typeof({field})='string'")
            conditions.append(f"length({text}) BETWEEN 1 AND {16000 if leaf == 'content' else 512}")
            if leaf == "digest":
                conditions.append(f"({text}) ~ '^[a-f0-9]{{64}}$'")
            # PostgreSQL's scalar JSON string encoder uses JSON escaping only;
            # object ordering and number formatting never enter this expression.
            encoded = f"to_json({text})::text"
        elif leaf == "bit":
            conditions.append(f"jsonb_typeof({field})='number'")
            conditions.append(f"({text}) IN ('0','1')")
            encoded = f"({text})"
        elif leaf in {"positive", "zero", "later"}:
            conditions.extend(
                (
                    f"jsonb_typeof({field})='number'",
                    f"({text}) ~ '^(0|[1-9][0-9]*)$'",
                    f"({text})::numeric>={0 if leaf == 'zero' else 2 if leaf == 'later' else 1}",
                    f"({text})::numeric<=9007199254740991",
                )
            )
            encoded = f"({text})"
        else:
            token = constants[leaf]
            conditions.append(f"{field}={_literal(token)}::jsonb")
            if leaf == "one":
                conditions.append(f"({text})='1'")
            encoded = _literal(token)
        parts.append(_literal(json.dumps(name) + ":") + "||" + encoded)
    rendered = "||','||".join(parts)
    predicate = " AND ".join(conditions)
    return (
        f"WHEN {_literal(kind)} THEN\n"
        f" IF ({predicate}) IS NOT TRUE THEN RAISE EXCEPTION 'case_message_record' USING ERRCODE='P0503'; END IF;\n"
        f" RETURN convert_to('{{'||{rendered}||'}}','UTF8');\n"
    )


CANONICAL_BODY = (
    "BEGIN\n IF jsonb_typeof(value) IS DISTINCT FROM 'object' THEN "
    "RAISE EXCEPTION 'case_message_record' USING ERRCODE='P0503'; END IF;\n CASE kind\n"
    + "".join(_record_branch(kind, fields) for kind, fields in RECORD_FIELDS.items())
    + "ELSE RAISE EXCEPTION 'case_message_record' USING ERRCODE='P0503'; END CASE; END"
)


WRITE_BODY = r"""
DECLARE
  result jsonb; raw bytea; projected jsonb; projected_raw bytea; event jsonb; event_raw bytea;
  message jsonb; message_raw bytea; message_id text; conversation bigint;
  stamp text; event_id text; version bigint; next_event bigint; count_rows bigint;
  sequence bigint=(command->>'sequence')::bigint;
BEGIN
  IF outcome NOT IN ('applied','rejected','expired') OR outcome IS NULL
    OR (outcome='applied') IS DISTINCT FROM (reason IS NULL) THEN
    RAISE EXCEPTION 'case_message_unavailable' USING ERRCODE='P0503'; END IF;
  version=previous_version+CASE WHEN outcome='applied' THEN 1 ELSE 0 END;
  next_event=previous_event+CASE WHEN outcome='applied' THEN 1 ELSE 0 END;
  IF sequence<>previous_sequence+1 OR transition<>previous_transition+1
    OR greatest(version,next_event,sequence,transition)>9007199254740991 THEN
    RAISE EXCEPTION 'case_message_cas' USING ERRCODE='P0409'; END IF;
  result=jsonb_build_object('schema_version',1,'command_id',command->>'command_id',
    'case_id',command->>'case_id','generation',1,'run_id',NULL,
    'workflow_binding_id',command->>'workflow_binding_id','sequence',sequence,
    'status',outcome,'projection_version',version);
  IF reason IS NOT NULL THEN result=result||jsonb_build_object('reason_code',reason); END IF;
  raw=aep.case_message_canonical(CASE WHEN outcome='applied' THEN 'receipt' ELSE 'negative_receipt' END,result);
  UPDATE aep.case_application_heads h SET last_applied_sequence=sequence,
    last_transition_sequence=transition,projection_version=version,event_sequence=next_event
    WHERE h.tenant_id=command->>'tenant_id' AND h.application_project_id=command->>'application_project_id'
      AND h.case_id=command->>'case_id' AND h.generation=1 AND h.workflow_binding_id=command->>'workflow_binding_id'
      AND h.command_id=initial_command_id AND h.recovery_generation=recovery
      AND h.last_applied_sequence=previous_sequence AND h.last_transition_sequence=previous_transition
      AND h.projection_version=previous_version AND h.event_sequence=previous_event;
  GET DIAGNOSTICS count_rows=ROW_COUNT;
  IF count_rows<>1 THEN RAISE EXCEPTION 'case_message_cas' USING ERRCODE='P0409'; END IF;
  UPDATE aep.command_receipts SET record=result WHERE tenant_id=command->>'tenant_id'
    AND application_project_id=command->>'application_project_id' AND command_id=command->>'command_id'
    AND record->>'status'='received';
  GET DIAGNOSTICS count_rows=ROW_COUNT;
  IF count_rows<>1 THEN RAISE EXCEPTION 'case_message_rows' USING ERRCODE='P0503'; END IF;
  INSERT INTO aep.case_transitions
    (tenant_id,application_project_id,case_id,generation,workflow_binding_id,command_id,
      transition_sequence,command_sequence,decision_digest,recovery_generation,projection_version,
      event_sequence,record,canonical_bytes,record_digest)
    VALUES(command->>'tenant_id',command->>'application_project_id',command->>'case_id',1,
      command->>'workflow_binding_id',command->>'command_id',transition,sequence,decision,recovery,version,
      next_event,result,raw,encode(sha256(raw),'hex'));
  IF outcome='applied' THEN
    stamp=to_char(committed AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"');
    projected=previous_projection||jsonb_build_object('projection_version',version,'updated_at',stamp);
    projected_raw=aep.case_message_canonical('projection',projected);
    SELECT max(conversation_sequence)+1 INTO conversation FROM aep.case_messages
      WHERE tenant_id=command->>'tenant_id' AND application_project_id=command->>'application_project_id'
        AND case_id=command->>'case_id';
    IF conversation IS NULL OR conversation>9007199254740991 THEN
      RAISE EXCEPTION 'case_message_original' USING ERRCODE='P0503'; END IF;
    message_id=gen_random_uuid()::text;
    message=jsonb_build_object('message_id',message_id,'case_id',command->>'case_id',
      'principal_id',command->>'principal_id','message',payload->'request'->'message','created_at',payload->'received_at');
    message_raw=aep.case_message_canonical('message',message);
    INSERT INTO aep.case_messages(tenant_id,application_project_id,case_id,message_id,record,canonical_bytes,
      record_digest,conversation_sequence,generation,command_id,workflow_binding_id,transition_sequence)
      VALUES(command->>'tenant_id',command->>'application_project_id',command->>'case_id',message_id,
        message,message_raw,encode(sha256(message_raw),'hex'),conversation,1,command->>'command_id',
        command->>'workflow_binding_id',transition);
    event_id=gen_random_uuid()::text;
    event=jsonb_build_object('schema_version',1,'tenant_id',command->>'tenant_id',
      'application_project_id',command->>'application_project_id','case_id',command->>'case_id',
      'generation',1,'workflow_binding_id',command->>'workflow_binding_id','run_id',NULL,
      'sequence',next_event,'event_id',event_id,'event_type','conversation_changed','observed_at',stamp,
      'committed_at',stamp,'actor_kind','workflow','correlation_id',command->>'workflow_binding_id',
      'causation_id',command->>'command_id','projection_version',version,'summary','Case conversation changed.',
      'resource_refs','[]'::jsonb);
    event_raw=aep.case_message_canonical('event',event);
    INSERT INTO aep.case_projections(tenant_id,application_project_id,case_id,generation,workflow_binding_id,
      command_id,transition_sequence,projection_version,record,canonical_bytes,record_digest)
      VALUES(command->>'tenant_id',command->>'application_project_id',command->>'case_id',1,
        command->>'workflow_binding_id',command->>'command_id',transition,version,projected,projected_raw,
        encode(sha256(projected_raw),'hex'));
    INSERT INTO aep.case_events(tenant_id,application_project_id,case_id,generation,workflow_binding_id,
      command_id,transition_sequence,projection_version,event_sequence,event_id,record,canonical_bytes,record_digest)
      VALUES(command->>'tenant_id',command->>'application_project_id',command->>'case_id',1,
        command->>'workflow_binding_id',command->>'command_id',transition,version,next_event,event_id,event,event_raw,
        encode(sha256(event_raw),'hex'));
  END IF;
  SET CONSTRAINTS ALL IMMEDIATE;
  RETURN raw;
END
"""


COMMIT_BODY = r"""
DECLARE
  requested_case text=$1; wire bytea=$2; peer_hash text=$3; peer_start timestamptz=$4; peer_end timestamptz=$5;
  request_json json; request jsonb; discovered record; w aep.case_worker_bindings%ROWTYPE;
  worker aep.lifecycle_registrations%ROWTYPE; tenant text; project text; command jsonb; payload jsonb;
  input_raw bytea; discovered_command jsonb; discovered_payload jsonb; stream jsonb; fence jsonb;
  initial jsonb; initial_raw bytea; intake jsonb; intake_raw bytea; receipt jsonb; retained record; application_head record;
  head jsonb; observation jsonb; observation_raw bytea; registration jsonb; policy jsonb;
  configuration_head record; imported record; import_record jsonb; loader jsonb; raw_registry bytea;
  active record; activation jsonb; raw_profile bytea; profile jsonb; recovery text; seal text;
  decision text; now_at timestamptz; outcome text; final_outcome text; result bytea; clock_limit timestamptz;
  expected_receipt jsonb; selected_count integer; checked jsonb; observation_time timestamptz;
  projection_row record; event_row record; message_row record;
  initial_command jsonb; initial_payload jsonb; initial_input_raw bytea; initial_receipt jsonb;
  previous_projection jsonb; reason text; human_outcome text; sequence bigint; transition bigint;
  human_observation jsonb; final_observation jsonb; effective_source_deadline timestamptz;
BEGIN
  IF SESSION_USER IS DISTINCT FROM @LOGIN@ OR CURRENT_USER IS DISTINCT FROM @OWNER@
    OR current_database() IS DISTINCT FROM 'application_db'
    OR current_setting('transaction_isolation')<>'read committed' THEN
    RAISE EXCEPTION 'case_message_identity' USING ERRCODE='P0403';
  END IF;
  -- The caller must establish the real timers before the enclosing statement.
  -- Setting statement_timeout from inside this invocation cannot bound it.
  IF current_setting('lock_timeout')::interval<>interval '2 seconds'
    OR current_setting('statement_timeout')::interval<>interval '5 seconds'
    OR current_setting('transaction_timeout')::interval<>interval '10 seconds'
    OR current_setting('idle_in_transaction_session_timeout')::interval<>interval '5 seconds' THEN
    RAISE EXCEPTION 'case_message_bounds' USING ERRCODE='P0503'; END IF;
  clock_limit=least(statement_timestamp()+interval '5 seconds',transaction_timestamp()+interval '10 seconds');
  IF wire IS NULL OR octet_length(wire)=0 THEN RAISE EXCEPTION 'case_message_request' USING ERRCODE='P0400'; END IF;
  IF octet_length(wire)>4096 THEN RAISE EXCEPTION 'case_message_size' USING ERRCODE='P0413'; END IF;
  BEGIN
    request_json=convert_from(wire,'UTF8')::json; request=request_json::jsonb;
  EXCEPTION WHEN data_exception THEN RAISE EXCEPTION 'case_message_request' USING ERRCODE='P0400'; END;
  IF json_typeof(request_json) IS DISTINCT FROM 'object' THEN
    RAISE EXCEPTION 'case_message_request' USING ERRCODE='P0422'; END IF;
  IF (SELECT count(*)<>count(DISTINCT key) FROM json_each(request_json)) THEN
    RAISE EXCEPTION 'case_message_request' USING ERRCODE='P0400'; END IF;
  BEGIN PERFORM aep.case_message_canonical('request',request);
  EXCEPTION WHEN SQLSTATE 'P0503' THEN RAISE EXCEPTION 'case_message_request' USING ERRCODE='P0422'; END;
  IF requested_case IS NULL OR length(requested_case) NOT BETWEEN 1 AND 512 THEN
    RAISE EXCEPTION 'case_message_request' USING ERRCODE='P0422'; END IF;
  now_at=clock_timestamp();
  IF peer_hash IS NULL OR peer_hash !~ '^[a-f0-9]{64}$' OR peer_start IS NULL OR peer_end IS NULL
    OR NOT peer_start<=now_at OR NOT now_at<peer_end THEN
    RAISE EXCEPTION 'case_message_peer' USING ERRCODE='P0401'; END IF;
  -- Foundation precedes protected relation access, including discovery.
  PERFORM pg_advisory_xact_lock(hashtextextended('aep.foundation.migration',0));
  -- Bounded discovery supplies tenant/session identities; it is not authority.
  -- No incoming session GUC participates in the non-RLS enrollment lookup.
  SELECT b.registration_id,b.tenant_id,b.application_project_id INTO discovered
    FROM aep.lifecycle_registrations r JOIN aep.case_worker_bindings b USING(registration_id)
    WHERE r.certificate_sha256=peer_hash AND r.deployment_id=@DEPLOYMENT@ AND r.environment_id=@ENVIRONMENT@;
  IF NOT FOUND THEN RAISE EXCEPTION 'case_message_peer' USING ERRCODE='P0403'; END IF;
  tenant=discovered.tenant_id; project=discovered.application_project_id;
  PERFORM set_config('aep.tenant_id',tenant,true),set_config('aep.project_id',project,true),
    set_config('aep.principal_id','',true);
  SELECT c.record,i.record INTO discovered_command,discovered_payload FROM aep.commands c
    JOIN aep.command_inputs i USING(tenant_id,application_project_id,command_id)
    WHERE c.tenant_id=tenant AND c.application_project_id=project AND c.command_id=request->>'command_id';
  IF NOT FOUND THEN RAISE EXCEPTION 'case_message_invisible' USING ERRCODE='P0404'; END IF;
  -- Tenant locks fence every current authorization/C10/source writer. Session
  -- SHARE additionally fences expiry/revocation without recording activity.
  PERFORM 1 FROM aep.tenants WHERE tenant_id=tenant FOR SHARE;
  IF NOT FOUND THEN RAISE EXCEPTION 'case_message_unavailable' USING ERRCODE='P0503'; END IF;
  PERFORM 1 FROM aep.sessions WHERE tenant_id=tenant
    AND session_hash=discovered_payload->'initiating_authority'->>'session_hash' FOR SHARE;
  PERFORM 1 FROM aep.identity_providers WHERE tenant_id=tenant
    AND identity_provider_id=discovered_payload->'initiating_authority'->>'identity_provider_id' FOR SHARE;
  PERFORM 1 FROM aep.principals WHERE tenant_id=tenant AND principal_id=discovered_command->>'principal_id' FOR SHARE;
  PERFORM 1 FROM aep.access_projects WHERE tenant_id=tenant AND application_project_id=project FOR SHARE;
  IF NOT FOUND THEN RAISE EXCEPTION 'case_message_unavailable' USING ERRCODE='P0503'; END IF;
  PERFORM set_config('aep.principal_id',discovered_command->>'principal_id',true);
  -- Tenant/session/project and command precede lifecycle, then platform.
  -- Existing canonical advisory keys are shared with the other owners.
  PERFORM 1 FROM aep.commands WHERE tenant_id=tenant AND application_project_id=project
    AND command_id=request->>'command_id' FOR UPDATE;
  PERFORM pg_advisory_xact_lock(hashtextextended(@LIFECYCLE_LOCK@,0));
  PERFORM pg_advisory_xact_lock(hashtextextended(@PLATFORM_LOCK@,0));
  SELECT recovery_generation,mutation_seal INTO recovery,seal FROM aep.local_platforms
    WHERE deployment_id=@DEPLOYMENT@ AND environment_id=@ENVIRONMENT@ FOR SHARE;
  IF NOT FOUND OR seal IS NOT NULL THEN RAISE EXCEPTION 'case_message_unavailable' USING ERRCODE='P0503'; END IF;
  SELECT * INTO configuration_head FROM aep.configuration_publication_heads
    WHERE deployment_id=@DEPLOYMENT@ AND environment_id=@ENVIRONMENT@ FOR SHARE;
  IF NOT FOUND OR configuration_head.active_generation IS NULL OR configuration_head.recovery_generation<>recovery
    THEN RAISE EXCEPTION 'case_message_unavailable' USING ERRCODE='P0503'; END IF;
  SELECT * INTO worker FROM aep.lifecycle_registrations WHERE registration_id=discovered.registration_id FOR SHARE;
  SELECT * INTO w FROM aep.case_worker_bindings WHERE registration_id=discovered.registration_id;
  IF (w.tenant_id=tenant AND w.application_project_id=project
    AND worker.certificate_sha256=peer_hash AND worker.deployment_id=@DEPLOYMENT@
    AND worker.environment_id=@ENVIRONMENT@ AND worker.service_role='asa-case-worker'
    AND worker.instance_id=w.enrollment_record->'pod'->>'uid'
    AND worker.revision=1 AND worker.revoked_at IS NULL
    AND worker.certificate_not_before=peer_start AND worker.certificate_not_after=peer_end
    AND worker.certificate_not_before<=worker.registered_at AND worker.registered_at<worker.expires_at
    AND worker.expires_at<=worker.certificate_not_after AND worker.expires_at<=worker.registered_at+interval '24 hours'
    AND worker.expires_at=(w.enrollment_record->>'expires_at')::timestamptz
    AND w.enrollment_record->>'deployment_id'=@DEPLOYMENT@
    AND w.enrollment_record->>'environment_id'=@ENVIRONMENT@
    AND w.enrollment_record->>'recovery_generation'=recovery
    AND w.evidence_record->>'certificate_sha256'=peer_hash
    AND @WORKER_CHECKS@) IS NOT TRUE THEN RAISE EXCEPTION 'case_message_peer' USING ERRCODE='P0403'; END IF;
  PERFORM aep.case_message_stored(w.enrollment_record,w.enrollment_bytes,w.enrollment_sha256),
    aep.case_message_stored(w.evidence_record,w.evidence_bytes,w.evidence_sha256);
  IF w.enrollment_bytes IS DISTINCT FROM aep.case_message_worker_bytes('enrollment',w.enrollment_record)
    OR w.evidence_bytes IS DISTINCT FROM aep.case_message_worker_bytes('evidence',w.evidence_record) THEN
    RAISE EXCEPTION 'case_message_peer' USING ERRCODE='P0403'; END IF;
  checked=jsonb_build_object('schema_version',1,'operation','install',
    'credential_purpose','commit_case_message',
    'registration_id',w.registration_id,'pod_uid',w.enrollment_record->'pod'->>'uid',
    'enrollment_digest',w.enrollment_sha256,'issuer_trust_digest',w.evidence_record->>'issuer_trust_digest',
    'expires_at',w.enrollment_record->>'expires_at','csr_sha256',w.evidence_record->>'csr_sha256',
    'certificate_chain_digest',w.evidence_record->>'certificate_chain_digest');
  IF w.evidence_record->'install_response'->>'request_digest' IS DISTINCT FROM
    encode(sha256(aep.case_message_canonical('worker_install_intent',checked)),'hex') THEN
    RAISE EXCEPTION 'case_message_peer' USING ERRCODE='P0403'; END IF;
  FOR checked IN SELECT value FROM jsonb_each(w.evidence_record)
    WHERE key IN ('worker_after','installer_observation') LOOP
    observation_time=(checked->>'completed_at')::timestamptz;
    IF NOT observation_time<=worker.registered_at OR NOT worker.registered_at<least(
      (checked->>'expires_at')::timestamptz,observation_time+interval '10 seconds') THEN
      RAISE EXCEPTION 'case_message_peer' USING ERRCODE='P0403'; END IF;
  END LOOP;
  SELECT aep.case_message_authority_stored('head',record,canonical_bytes,record_digest) INTO head
    FROM aep.case_registration_heads WHERE tenant_id=tenant AND application_project_id=project
      AND deployment_id=@DEPLOYMENT@ AND environment_id=@ENVIRONMENT@;
  IF NOT FOUND OR head->>'recovery_generation' IS DISTINCT FROM recovery
    OR (head->>'updated_at')::timestamptz>clock_timestamp() OR head->>'observation_id' IS NULL
    THEN RAISE EXCEPTION 'case_message_unavailable' USING ERRCODE='P0503'; END IF;
  SELECT aep.case_message_stored(record,canonical_bytes,record_digest),canonical_bytes INTO observation,observation_raw
    FROM aep.case_registration_observations WHERE tenant_id=tenant AND application_project_id=project
      AND observation_id=head->>'observation_id' AND record_digest=head->>'observation_digest';
  IF NOT FOUND THEN RAISE EXCEPTION 'case_message_unavailable' USING ERRCODE='P0503'; END IF;
  registration=observation->'registration';
  IF observation->>'registration_digest' IS DISTINCT FROM
    encode(sha256(aep.case_message_canonical('case_registration',registration)),'hex')
    OR (registration->>'reserved_control_commands')::numeric>=(registration->>'max_pending_commands')::numeric
    OR (registration->>'reserved_control_bytes')::numeric>=(registration->>'max_pending_command_bytes')::numeric THEN
    RAISE EXCEPTION 'case_message_unavailable' USING ERRCODE='P0503'; END IF;
  SELECT * INTO imported FROM aep.configuration_publication_imports
    WHERE deployment_id=@DEPLOYMENT@ AND environment_id=@ENVIRONMENT@
      AND generation=configuration_head.active_generation;
  IF NOT FOUND THEN RAISE EXCEPTION 'case_message_unavailable' USING ERRCODE='P0503'; END IF;
  import_record=convert_from(imported.record,'UTF8')::jsonb;
  IF encode(sha256(imported.record),'hex') IS DISTINCT FROM imported.record_sha256
    OR encode(sha256(imported.original_inputs),'hex') IS DISTINCT FROM imported.original_inputs_sha256
    THEN RAISE EXCEPTION 'case_message_original' USING ERRCODE='P0503'; END IF;
  loader=convert_from(imported.original_inputs,'UTF8')::jsonb;
  raw_registry=decode(loader->'bytes'->>'raw_registry','base64');
  -- The configuration original owner requires canonical registry bytes at
  -- _registry_correspondence. Preserve those authenticated bytes verbatim;
  -- fractional retrieval weights never enter a SQL number renderer.
  IF observation_raw IS DISTINCT FROM aep.case_message_observation_bytes(observation,raw_registry) THEN
    RAISE EXCEPTION 'case_message_original' USING ERRCODE='P0503'; END IF;
  raw_profile=decode(loader->'bytes'->>'raw_payload','base64');
  profile=convert_from(raw_profile,'UTF8')::jsonb;
  SELECT * INTO active FROM aep.configuration_publication_activations
    WHERE deployment_id=@DEPLOYMENT@ AND environment_id=@ENVIRONMENT@
      AND generation=configuration_head.active_generation;
  IF NOT FOUND OR encode(sha256(active.record),'hex') IS DISTINCT FROM active.record_sha256 THEN
    RAISE EXCEPTION 'case_message_unavailable' USING ERRCODE='P0503'; END IF;
  activation=convert_from(active.record,'UTF8')::jsonb;
  IF (registration->>'tenant_id'=tenant AND registration->>'application_project_id'=project
    AND registration->>'deployment_id'=@DEPLOYMENT@ AND registration->>'environment_id'=@ENVIRONMENT@
    AND registration->>'configuration_digest'=imported.configuration_digest
    AND registration->>'configuration_digest'=import_record->'desired_revision'->>'configuration_digest'
    AND registration->>'release_manifest_digest'=import_record->>'release_manifest_digest'
    AND registration->>'configuration_digest'=w.enrollment_record->>'configuration_digest'
    AND registration->>'release_manifest_digest'=w.enrollment_record->>'release_manifest_digest'
    AND registration->>'temporal_namespace'=w.enrollment_record->>'temporal_namespace'
    AND registration->>'worker_deployment_name'=w.enrollment_record->>'worker_deployment_name'
    AND registration->>'worker_build_id'=w.enrollment_record->>'worker_build_id'
    AND observation->'activation'=activation->'activation'
    AND observation->'activation'->>'recovery_generation'=recovery
    AND observation->'activation'->>'configuration_digest'=registration->>'configuration_digest'
    AND observation->'activation'->>'release_manifest_digest'=registration->>'release_manifest_digest'
    AND observation->'activation'->'desired_revision'=import_record->'desired_revision'
    AND observation->'registry_bundle'=convert_from(raw_registry,'UTF8')::jsonb
    AND observation->>'registry_sha256'=encode(sha256(raw_registry),'hex')
    AND profile->'metadata'->>'name'=@DEPLOYMENT@
    AND profile->'spec'->'application_service_database_binding'=@SERVICE_BINDING@::jsonb
    AND profile->'spec'->'domain_databases'->'application'=@DOMAIN_BINDING@::jsonb
    AND profile->'spec'->>'cluster_binding'=w.enrollment_record->>'cluster_binding'
    AND profile->'spec'->'namespace_bindings'->>'control'=w.enrollment_record->'namespace'->>'name'
    AND observation->'verification'->>'status'='succeeded'
    AND observation->'verification'->>'cleanup_status'='quiescent'
    AND observation->'verification'->>'deployment_id'=@DEPLOYMENT@
    AND observation->'verification'->>'environment_id'=@ENVIRONMENT@
    AND observation->'verification'->'tenant_ids' ? tenant
    AND observation->'verification'->'target_scope_ids' ? project
    AND observation->'verification'->>'configuration_digest'=registration->>'configuration_digest'
    AND observation->'verification'->>'release_manifest_digest'=registration->>'release_manifest_digest'
    AND observation->'verification'->>'recovery_generation'=recovery
    AND observation->'verification'->>'verification_id'=observation->'activation'->>'verification_id'
    AND observation->'verification'->>'deployment_lock_id'=observation->'activation'->>'deployment_lock_id'
    AND observation->'verification'->'desired_generation'=to_jsonb(configuration_head.active_generation)
    AND (observation->'verification'->>'completed_at')::timestamptz<=(observation->>'registered_at')::timestamptz
    AND (observation->>'registered_at')::timestamptz<=clock_timestamp()
    AND observation->'verification_artifact'->>'tenant_id'=tenant
    AND observation->'verification_artifact'->>'application_project_id'=project
    AND observation->'verification_artifact'->>'artifact_id'=observation->'verification'->>'independent_evidence_artifact_id')
    IS NOT TRUE THEN RAISE EXCEPTION 'case_message_unavailable' USING ERRCODE='P0503'; END IF;
  SELECT count(*),(array_agg(value))[1] INTO selected_count,policy
    FROM jsonb_array_elements(observation->'registry_bundle'->'policies') item(value)
    WHERE value->>'policy_id'=registration->>'policy_id' AND value->>'digest'=registration->>'policy_digest';
  IF selected_count<>1 THEN RAISE EXCEPTION 'case_message_unavailable' USING ERRCODE='P0503'; END IF;
  IF EXISTS(SELECT 1 FROM jsonb_array_elements(observation->'registry_bundle'->'policies') item(value)
      GROUP BY value->>'policy_id' HAVING count(*)>1)
    OR EXISTS(SELECT 1 FROM jsonb_array_elements(observation->'registry_bundle'->'sources') item(value)
      GROUP BY value->>'source_profile_id' HAVING count(*)>1) THEN
    RAISE EXCEPTION 'case_message_unavailable' USING ERRCODE='P0503'; END IF;
  -- Fixed Case-before-binding serialization; no earlier guard is acquired below.
  SELECT f.record INTO fence FROM aep.case_fences f WHERE f.tenant_id=tenant AND f.application_project_id=project
    AND f.case_id=requested_case FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'case_message_invisible' USING ERRCODE='P0404'; END IF;
  SELECT record INTO stream FROM aep.workflow_bindings WHERE tenant_id=tenant AND application_project_id=project
    AND workflow_binding_id=request->>'workflow_binding_id' FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'case_message_invisible' USING ERRCODE='P0404'; END IF;
  SELECT c.record,i.record,i.canonical_bytes INTO command,payload,input_raw FROM aep.commands c
    JOIN aep.command_inputs i USING(tenant_id,application_project_id,command_id)
    WHERE c.tenant_id=tenant AND c.application_project_id=project AND c.command_id=request->>'command_id'
      AND i.input_kind='case_message' AND c.sequence>1 AND c.workflow_binding_id=request->>'workflow_binding_id';
  IF NOT FOUND OR command IS DISTINCT FROM discovered_command OR payload IS DISTINCT FROM discovered_payload THEN
    RAISE EXCEPTION 'case_message_discovery_changed' USING ERRCODE='P0409'; END IF;
  IF command->>'case_id' IS DISTINCT FROM requested_case THEN
    RAISE EXCEPTION 'case_message_invisible' USING ERRCODE='P0404'; END IF;
  sequence=(command->>'sequence')::bigint; transition=(request->>'transition_sequence')::bigint;
  IF (command->>'tenant_id'=tenant AND command->>'application_project_id'=project
    AND command->>'command_id'=request->>'command_id' AND command->>'workflow_binding_id'=request->>'workflow_binding_id'
    AND command->>'kind'='message' AND command->'generation'='1'::jsonb AND sequence BETWEEN 2 AND 9007199254740991
    AND command->'run_id'='null'::jsonb AND command->'expected_objective_revision'=stream->'objective_revision'
    AND command->>'payload_ref'=request->>'command_id' AND payload->>'case_id'=requested_case
    AND payload->>'actor_principal_id'=command->>'principal_id' AND payload->>'source_operation'='messages_case'
    AND payload->'request'->'generation'='1'::jsonb
    AND payload->'request'->'expected_objective_revision'=command->'expected_objective_revision'
    AND payload->'registration'=registration AND payload->'policy'=policy
    AND payload->>'registration_observation_digest'=head->>'observation_digest'
    AND payload->'registration_head'->>'observation_digest'=head->>'observation_digest'
    AND payload->'registration_head'->>'observation_id'=head->>'observation_id'
    AND payload->'registration_head'->>'tenant_id'=tenant
    AND payload->'registration_head'->>'application_project_id'=project
    AND payload->'registration_head'->>'deployment_id'=@DEPLOYMENT@
    AND payload->'registration_head'->>'environment_id'=@ENVIRONMENT@
    AND payload->'registration_head'->>'recovery_generation'=recovery
    AND payload->'source_context'->>'tenant_id'=tenant AND payload->'source_context'->>'application_project_id'=project
    AND payload->'source_context'->>'principal_id'=command->>'principal_id'
    AND payload->'source_context'->>'recovery_generation'=recovery
    AND payload->'source_context'->'audience'->>'output_audience_id'=command->>'audience_id'
    AND payload->>'received_at'=command->>'received_at' AND payload->>'expires_at'=command->>'deadline'
    AND (payload->'registration_head'->>'updated_at')::timestamptz<=(command->>'received_at')::timestamptz
    AND (command->>'received_at')::timestamptz<=(clock_timestamp())
    AND (command->>'received_at')::timestamptz<(command->>'deadline')::timestamptz
    AND (command->>'deadline')::timestamptz<=(payload->'initiating_authority'->>'original_session_expires_at')::timestamptz
    AND (command->>'deadline')::timestamptz<=(stream->>'generation_deadline')::timestamptz
    AND stream->>'case_id'=requested_case AND stream->'generation'='1'::jsonb AND stream->'run_id'='null'::jsonb
    AND stream->'registration'=registration AND stream->'policy'=policy
    AND stream->>'registration_observation_digest'=head->>'observation_digest'
    AND stream->>'namespace'=registration->>'temporal_namespace' AND stream->>'workflow_type'='CaseWorkflow'
    AND stream->>'task_queue'='support-control' AND stream->>'release'=registration->>'release_manifest_digest'
    AND stream->>'worker_deployment_name'=registration->>'worker_deployment_name'
    AND stream->>'worker_build_id'=registration->>'worker_build_id'
    AND (stream->>'next_sequence')::numeric>sequence
    AND fence->>'case_id'=requested_case AND fence->'generation'='1'::jsonb
    AND fence->>'recovery_generation'=recovery AND fence->>'generation_deadline'=stream->>'generation_deadline')
    IS NOT TRUE THEN RAISE EXCEPTION 'case_message_association' USING ERRCODE='P0409'; END IF;
  PERFORM aep.case_message_stored(payload,input_raw,command->>'payload_digest');
  IF input_raw IS DISTINCT FROM aep.case_message_payload_bytes(payload)
    OR payload->>'request_digest' IS DISTINCT FROM encode(sha256(convert_to('{"body":','UTF8')
      ||aep.case_message_canonical('message_request',payload->'request')
      ||convert_to(',"operation":"messages_case","target":'||to_json('/v1/cases/'||requested_case||'/messages')::text||'}','UTF8')),'hex')
    OR payload->'source_context'->>'audience_digest' IS DISTINCT FROM
      encode(sha256(aep.case_message_authority_bytes('audience',payload->'source_context'->'audience')),'hex') THEN
    RAISE EXCEPTION 'case_message_input' USING ERRCODE='P0503'; END IF;
  -- Cancellation is authoritative even for a previously committed receipt.
  IF fence->'cancel_requested'='true'::jsonb THEN
    RAISE EXCEPTION 'case_message_canceled' USING ERRCODE='P0403'; END IF;
  IF fence->'cancel_requested' IS DISTINCT FROM 'false'::jsonb
    OR fence->'cancellation_generation' IS DISTINCT FROM '0'::jsonb
    OR fence->'effect_admission_generation' IS DISTINCT FROM '0'::jsonb THEN
    RAISE EXCEPTION 'case_message_unavailable' USING ERRCODE='P0503'; END IF;
  decision=encode(sha256(aep.case_message_canonical('decision',jsonb_build_object(
    'schema_version',1,'operation','commit_case_message','tenant_id',tenant,'application_project_id',project,
    'case_id',requested_case,'command_id',request->>'command_id','workflow_binding_id',request->>'workflow_binding_id',
    'generation',1,'input_digest',command->>'payload_digest','expected_objective_revision',command->'expected_objective_revision',
    'transition_sequence',transition))),'hex');
  IF request->>'decision_digest'<>decision THEN RAISE EXCEPTION 'case_message_digest' USING ERRCODE='P0409'; END IF;
  SELECT aep.case_message_stored(i.record,i.canonical_bytes,i.record_digest),i.canonical_bytes INTO intake,intake_raw
    FROM aep.case_intakes i WHERE i.tenant_id=tenant AND i.application_project_id=project AND i.case_id=requested_case
      AND i.workflow_binding_id=request->>'workflow_binding_id';
  IF NOT FOUND OR intake IS DISTINCT FROM jsonb_build_object('case_id',requested_case,'command_id',intake->>'command_id',
    'workflow_binding_id',request->>'workflow_binding_id') OR intake_raw IS DISTINCT FROM convert_to(
      '{"case_id":'||to_json(requested_case)::text||',"command_id":'||to_json(intake->>'command_id')::text
        ||',"workflow_binding_id":'||to_json(request->>'workflow_binding_id')::text||'}','UTF8') THEN
    RAISE EXCEPTION 'case_message_original' USING ERRCODE='P0503'; END IF;
  SELECT c.record,i.record,i.canonical_bytes INTO initial_command,initial_payload,initial_input_raw
    FROM aep.commands c JOIN aep.command_inputs i USING(tenant_id,application_project_id,command_id)
    WHERE c.tenant_id=tenant AND c.application_project_id=project AND c.command_id=intake->>'command_id'
      AND c.sequence=1 AND i.input_kind='case_create';
  IF NOT FOUND OR (initial_command->>'kind'='create' AND initial_command->>'payload_ref'=intake->>'command_id'
    AND initial_command->>'command_id'=intake->>'command_id' AND initial_command->>'tenant_id'=tenant
    AND initial_command->>'application_project_id'=project AND initial_command->>'case_id'=requested_case
    AND initial_command->'generation'='1'::jsonb AND initial_command->'run_id'='null'::jsonb
    AND initial_command->>'workflow_binding_id'=request->>'workflow_binding_id'
    AND initial_command->>'audience_id'=command->>'audience_id'
    AND initial_payload->>'actor_principal_id'=initial_command->>'principal_id'
    AND initial_payload->>'case_id'=requested_case AND initial_payload->>'source_operation'='create_case'
    AND initial_payload->'request'->>'application_project_id'=project
    AND initial_payload->'registration'=payload->'registration' AND initial_payload->'policy'=payload->'policy'
    AND initial_payload->'registration_observation_digest'=payload->'registration_observation_digest') IS NOT TRUE THEN
    RAISE EXCEPTION 'case_message_original' USING ERRCODE='P0503'; END IF;
  PERFORM aep.case_message_stored(initial_payload,initial_input_raw,initial_command->>'payload_digest');
  IF initial_input_raw IS DISTINCT FROM aep.case_message_initial_payload_bytes(initial_payload) THEN
    RAISE EXCEPTION 'case_message_original' USING ERRCODE='P0503'; END IF;
  SELECT aep.case_message_stored(c.record,c.canonical_bytes,c.record_digest),c.canonical_bytes INTO initial,initial_raw
    FROM aep.cases c WHERE c.tenant_id=tenant AND c.application_project_id=project AND c.case_id=requested_case;
  IF NOT FOUND OR initial_raw IS DISTINCT FROM aep.case_message_canonical('projection',initial)
    OR initial->>'case_id' IS DISTINCT FROM requested_case OR initial->>'application_project_id' IS DISTINCT FROM project
    OR initial->'projection_version' IS DISTINCT FROM '0'::jsonb OR initial->>'phase' IS DISTINCT FROM 'received'
    OR initial->>'delivery_status' IS DISTINCT FROM 'not_requested' THEN
    RAISE EXCEPTION 'case_message_original' USING ERRCODE='P0503'; END IF;
  SELECT record INTO receipt FROM aep.command_receipts WHERE tenant_id=tenant AND application_project_id=project
    AND command_id=request->>'command_id' FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'case_message_unavailable' USING ERRCODE='P0503'; END IF;
  SELECT h.* INTO application_head FROM aep.case_application_heads h WHERE h.tenant_id=tenant
    AND h.application_project_id=project AND h.workflow_binding_id=request->>'workflow_binding_id' FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'case_message_initial_unresolved' USING ERRCODE='P0503'; END IF;
  IF application_head.command_id IS DISTINCT FROM intake->>'command_id' OR application_head.case_id<>requested_case
    OR application_head.generation<>1 OR application_head.recovery_generation<>recovery THEN
    RAISE EXCEPTION 'case_message_original' USING ERRCODE='P0503'; END IF;
  expected_receipt=jsonb_build_object('schema_version',1,'command_id',request->>'command_id',
    'case_id',requested_case,'generation',1,'run_id',NULL,'workflow_binding_id',request->>'workflow_binding_id','sequence',sequence);
  IF receipt-ARRAY['status','projection_version','reason_code'] IS DISTINCT FROM expected_receipt THEN
    RAISE EXCEPTION 'case_message_original' USING ERRCODE='P0503'; END IF;
  SELECT t.* INTO retained FROM aep.case_transitions t WHERE t.tenant_id=tenant AND t.application_project_id=project
    AND t.command_id=request->>'command_id';
  SELECT p.* INTO projection_row FROM aep.case_projections p WHERE p.tenant_id=tenant AND p.application_project_id=project
    AND p.command_id=request->>'command_id';
  SELECT e.* INTO event_row FROM aep.case_events e WHERE e.tenant_id=tenant AND e.application_project_id=project
    AND e.command_id=request->>'command_id';
  SELECT m.* INTO message_row FROM aep.case_messages m WHERE m.tenant_id=tenant AND m.application_project_id=project
    AND m.command_id=request->>'command_id';
  IF receipt->>'status' IN ('applied','rejected','expired') THEN
    IF retained.command_id IS NULL OR retained.case_id<>requested_case OR retained.generation<>1
      OR retained.workflow_binding_id<>request->>'workflow_binding_id' OR retained.transition_sequence<>transition
      OR retained.command_sequence<>sequence OR retained.decision_digest<>decision OR retained.recovery_generation<>recovery
      OR retained.record IS DISTINCT FROM receipt OR to_jsonb(retained.projection_version) IS DISTINCT FROM receipt->'projection_version'
      OR application_head.last_applied_sequence<sequence OR application_head.last_transition_sequence<transition
      OR application_head.projection_version<retained.projection_version OR application_head.event_sequence<retained.event_sequence THEN
      RAISE EXCEPTION 'case_message_original' USING ERRCODE='P0503'; END IF;
    PERFORM aep.case_message_stored(receipt,retained.canonical_bytes,retained.record_digest);
    result=aep.case_message_canonical(CASE WHEN receipt->>'status'='applied' THEN 'receipt' ELSE 'negative_receipt' END,receipt);
    IF result IS DISTINCT FROM retained.canonical_bytes THEN
      RAISE EXCEPTION 'case_message_original' USING ERRCODE='P0503'; END IF;
    IF receipt->>'status'='applied' THEN
      IF projection_row.case_id IS DISTINCT FROM requested_case OR event_row.case_id IS DISTINCT FROM requested_case
        OR message_row.case_id IS DISTINCT FROM requested_case OR message_row.generation<>1
        OR message_row.workflow_binding_id<>request->>'workflow_binding_id' OR message_row.transition_sequence<>transition
        OR message_row.record IS DISTINCT FROM jsonb_build_object('message_id',message_row.message_id,'case_id',requested_case,
          'principal_id',command->>'principal_id','message',payload->'request'->'message','created_at',payload->'received_at')
        OR projection_row.transition_sequence<>transition OR projection_row.projection_version<>retained.projection_version
        OR event_row.transition_sequence<>transition OR event_row.projection_version<>retained.projection_version
        OR event_row.event_sequence<>retained.event_sequence
        OR projection_row.record-ARRAY['updated_at','projection_version'] IS DISTINCT FROM initial-ARRAY['updated_at','projection_version']
        OR event_row.record-ARRAY['event_id','observed_at','committed_at'] IS DISTINCT FROM jsonb_build_object(
          'schema_version',1,'tenant_id',tenant,'application_project_id',project,'case_id',requested_case,'generation',1,
          'workflow_binding_id',request->>'workflow_binding_id','run_id',NULL,'sequence',retained.event_sequence,
          'event_type','conversation_changed','actor_kind','workflow','correlation_id',request->>'workflow_binding_id',
          'causation_id',request->>'command_id','projection_version',retained.projection_version,
          'summary','Case conversation changed.','resource_refs','[]'::jsonb)
        OR event_row.record->>'event_id' IS DISTINCT FROM event_row.event_id
        OR event_row.record->'observed_at' IS DISTINCT FROM event_row.record->'committed_at'
        OR event_row.record->'committed_at' IS DISTINCT FROM projection_row.record->'updated_at' THEN
        RAISE EXCEPTION 'case_message_original' USING ERRCODE='P0503'; END IF;
      PERFORM aep.case_message_stored(message_row.record,message_row.canonical_bytes,message_row.record_digest),
        aep.case_message_stored(projection_row.record,projection_row.canonical_bytes,projection_row.record_digest),
        aep.case_message_stored(event_row.record,event_row.canonical_bytes,event_row.record_digest);
      IF message_row.canonical_bytes IS DISTINCT FROM aep.case_message_canonical('message',message_row.record)
        OR projection_row.canonical_bytes IS DISTINCT FROM aep.case_message_canonical('projection',projection_row.record)
        OR event_row.canonical_bytes IS DISTINCT FROM aep.case_message_canonical('event',event_row.record) THEN
        RAISE EXCEPTION 'case_message_original' USING ERRCODE='P0503'; END IF;
    ELSIF projection_row.case_id IS NOT NULL OR event_row.case_id IS NOT NULL OR message_row.message_id IS NOT NULL THEN
      RAISE EXCEPTION 'case_message_original' USING ERRCODE='P0503'; END IF;
    IF clock_timestamp()>=clock_limit OR clock_timestamp()>=least(worker.expires_at,peer_end) THEN
      RAISE EXCEPTION 'case_message_expired_attempt' USING ERRCODE='P0503'; END IF;
    RETURN result;
  END IF;
  IF receipt IS DISTINCT FROM expected_receipt||jsonb_build_object('status','received','projection_version',0)
    OR retained.command_id IS NOT NULL OR projection_row.case_id IS NOT NULL OR event_row.case_id IS NOT NULL
    OR message_row.message_id IS NOT NULL THEN RAISE EXCEPTION 'case_message_original' USING ERRCODE='P0503'; END IF;
  IF application_head.last_applied_sequence+1<>sequence OR application_head.last_transition_sequence+1<>transition THEN
    RAISE EXCEPTION 'case_message_cas' USING ERRCODE='P0409'; END IF;
  SELECT r.record INTO initial_receipt FROM aep.command_receipts r WHERE r.tenant_id=tenant
    AND r.application_project_id=project AND r.command_id=intake->>'command_id';
  IF NOT FOUND OR initial_receipt->>'status' NOT IN ('applied','rejected','expired') THEN
    RAISE EXCEPTION 'case_message_initial_unresolved' USING ERRCODE='P0503'; END IF;
  previous_projection=initial;
  IF application_head.projection_version>0 THEN
    SELECT aep.case_message_stored(p.record,p.canonical_bytes,p.record_digest) INTO previous_projection
      FROM aep.case_projections p WHERE p.tenant_id=tenant AND p.application_project_id=project
        AND p.case_id=requested_case AND p.projection_version=application_head.projection_version;
    IF NOT FOUND THEN RAISE EXCEPTION 'case_message_original' USING ERRCODE='P0503'; END IF;
  END IF;
  human_observation=aep.case_message_human(command,payload,initial_command,initial_payload,registration,observation,recovery);
  human_outcome=human_observation->>'outcome';
  effective_source_deadline=(human_observation->>'source_deadline')::timestamptz;
  IF human_outcome<>'unavailable' AND clock_timestamp()>=(stream->>'generation_deadline')::timestamptz THEN
    human_outcome='expired'; END IF;
  IF human_outcome='unavailable' THEN RAISE EXCEPTION 'case_message_unavailable' USING ERRCODE='P0503'; END IF;
  outcome=human_outcome;
  IF outcome='expired' THEN reason='original_authority_expired';
  ELSIF outcome='rejected' THEN reason='original_authority_denied';
  ELSIF initial_receipt->>'status'<>'applied' THEN
    outcome=initial_receipt->>'status'; reason='initial_create_'||outcome;
  END IF;
  now_at=clock_timestamp();
  IF now_at>=clock_limit OR now_at>=least(worker.expires_at,peer_end) THEN
    RAISE EXCEPTION 'case_message_expired_attempt' USING ERRCODE='P0503'; END IF;
  result=aep.case_message_write(command,payload,previous_projection,intake->>'command_id',decision,recovery,outcome,reason,
    transition,application_head.last_applied_sequence,application_head.last_transition_sequence,
    application_head.projection_version,application_head.event_sequence,now_at);
  final_observation=aep.case_message_human(command,payload,initial_command,initial_payload,registration,observation,recovery);
  final_outcome=final_observation->>'outcome';
  effective_source_deadline=least(effective_source_deadline,(final_observation->>'source_deadline')::timestamptz);
  IF final_outcome<>'unavailable' AND clock_timestamp()>=(stream->>'generation_deadline')::timestamptz THEN
    final_outcome='expired'; END IF;
  -- Every observed grant bound survives later checks and the post-write recheck.
  -- Sample it at the final success boundary, including negative initialization.
  IF final_outcome IS DISTINCT FROM human_outcome OR clock_timestamp()>=clock_limit
    OR clock_timestamp()>=least(worker.expires_at,peer_end)
    OR (effective_source_deadline IS NOT NULL AND clock_timestamp()>=effective_source_deadline) THEN
    RAISE EXCEPTION 'case_message_recheck' USING ERRCODE='P0503'; END IF;
  RETURN result;
EXCEPTION WHEN data_exception THEN RAISE EXCEPTION 'case_message_unavailable' USING ERRCODE='P0503';
END
"""
