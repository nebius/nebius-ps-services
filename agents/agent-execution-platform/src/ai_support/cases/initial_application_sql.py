"""Closed initial-Case wire rendering and the single M30/M33 application writer.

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
        "transition_sequence": "one",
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
        "transition_sequence": "one",
    },
    "receipt": {
        "schema_version": "one",
        "command_id": "text",
        "case_id": "text",
        "generation": "one",
        "run_id": "null",
        "workflow_binding_id": "text",
        "sequence": "one",
        "status": "text",
        "projection_version": "bit",
    },
    "projection": {
        "case_id": "text",
        "application_project_id": "text",
        "generation": "one",
        "objective_revision": "one",
        "phase": "text",
        "execution_health": "text",
        "projection_version": "bit",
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
        "sequence": "one",
        "event_id": "text",
        "event_type": "text",
        "observed_at": "text",
        "committed_at": "text",
        "actor_kind": "text",
        "correlation_id": "text",
        "causation_id": "text",
        "projection_version": "one",
        "summary": "text",
        "resource_refs": "empty_array",
    },
}
RECORD_FIELDS["negative_receipt"] = {**RECORD_FIELDS["receipt"], "reason_code": "text"}
# Existing closed digest preimages, retained from the worker and Case readers.
# These are not new wire records and never serialize a registry or arbitrary JSON.
RECORD_FIELDS["worker_install_intent"] = {
    "schema_version": "one",
    "operation": "text",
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
    constants = {"one": "1", "null": "null", "false": "false", "empty_array": "[]"}
    for name, leaf in sorted(fields.items()):
        field = "value->" + _literal(name)
        text = "value->>" + _literal(name)
        if leaf in {"text", "digest"}:
            conditions.append(f"jsonb_typeof({field})='string'")
            conditions.append(f"length({text}) BETWEEN 1 AND 512")
            if leaf == "digest":
                conditions.append(f"({text}) ~ '^[a-f0-9]{{64}}$'")
            # PostgreSQL's scalar JSON string encoder uses JSON escaping only;
            # object ordering and number formatting never enter this expression.
            encoded = f"to_json({text})::text"
        elif leaf == "bit":
            conditions.append(f"jsonb_typeof({field})='number'")
            conditions.append(f"({text}) IN ('0','1')")
            encoded = f"({text})"
        elif leaf == "positive":
            conditions.extend(
                (
                    f"jsonb_typeof({field})='number'",
                    f"({text}) ~ '^[1-9][0-9]*$'",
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
        f" IF ({predicate}) IS NOT TRUE THEN RAISE EXCEPTION 'case_initial_record' USING ERRCODE='P0503'; END IF;\n"
        f" RETURN convert_to('{{'||{rendered}||'}}','UTF8');\n"
    )


CANONICAL_BODY = (
    "BEGIN\n IF jsonb_typeof(value) IS DISTINCT FROM 'object' THEN "
    "RAISE EXCEPTION 'case_initial_record' USING ERRCODE='P0503'; END IF;\n CASE kind\n"
    + "".join(_record_branch(kind, fields) for kind, fields in RECORD_FIELDS.items())
    + "ELSE RAISE EXCEPTION 'case_initial_record' USING ERRCODE='P0503'; END CASE; END"
)


WRITE_BODY = r"""
DECLARE
  result jsonb; raw bytea; projected jsonb; projected_raw bytea; event jsonb; event_raw bytea;
  stamp text; event_id text; version bigint; count_rows bigint;
BEGIN
  IF outcome NOT IN ('applied','rejected','expired') OR outcome IS NULL THEN
    RAISE EXCEPTION 'case_initial_unavailable' USING ERRCODE='P0503';
  END IF;
  version=CASE WHEN outcome='applied' THEN 1 ELSE 0 END;
  result=jsonb_build_object('schema_version',1,'command_id',command->>'command_id',
    'case_id',command->>'case_id','generation',1,'run_id',NULL,
    'workflow_binding_id',command->>'workflow_binding_id','sequence',1,
    'status',outcome,'projection_version',version);
  IF outcome<>'applied' THEN
    result=result||jsonb_build_object('reason_code',
      CASE outcome WHEN 'expired' THEN 'original_authority_expired' ELSE 'original_authority_denied' END);
  END IF;
  raw=aep.case_initial_canonical(
    CASE WHEN outcome='applied' THEN 'receipt' ELSE 'negative_receipt' END,result);
  INSERT INTO aep.case_application_heads
    (tenant_id,application_project_id,case_id,generation,workflow_binding_id,command_id,
      recovery_generation,last_applied_sequence,last_transition_sequence,projection_version,event_sequence)
    VALUES(command->>'tenant_id',command->>'application_project_id',command->>'case_id',1,
      command->>'workflow_binding_id',command->>'command_id',recovery,1,1,version,version);
  GET DIAGNOSTICS count_rows=ROW_COUNT;
  IF count_rows<>1 THEN RAISE EXCEPTION 'case_initial_rows' USING ERRCODE='P0503'; END IF;
  UPDATE aep.command_receipts SET record=result
    WHERE tenant_id=command->>'tenant_id' AND application_project_id=command->>'application_project_id'
      AND command_id=command->>'command_id' AND record->>'status'='received';
  GET DIAGNOSTICS count_rows=ROW_COUNT;
  IF count_rows<>1 THEN RAISE EXCEPTION 'case_initial_rows' USING ERRCODE='P0503'; END IF;
  INSERT INTO aep.case_transitions
    (tenant_id,application_project_id,case_id,generation,workflow_binding_id,command_id,
      transition_sequence,command_sequence,decision_digest,recovery_generation,projection_version,
      event_sequence,record,canonical_bytes,record_digest)
    VALUES(command->>'tenant_id',command->>'application_project_id',command->>'case_id',1,
      command->>'workflow_binding_id',command->>'command_id',1,1,decision,recovery,version,version,
      result,raw,encode(sha256(raw),'hex'));
  GET DIAGNOSTICS count_rows=ROW_COUNT;
  IF count_rows<>1 THEN RAISE EXCEPTION 'case_initial_rows' USING ERRCODE='P0503'; END IF;
  IF outcome='applied' THEN
    stamp=to_char(committed AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"');
    projected=initial||jsonb_build_object('projection_version',1,'updated_at',stamp);
    projected_raw=aep.case_initial_canonical('projection',projected);
    event_id=gen_random_uuid()::text;
    event=jsonb_build_object('schema_version',1,'tenant_id',command->>'tenant_id',
      'application_project_id',command->>'application_project_id','case_id',command->>'case_id',
      'generation',1,'workflow_binding_id',command->>'workflow_binding_id','run_id',NULL,
      'sequence',1,'event_id',event_id,'event_type','case_created','observed_at',stamp,
      'committed_at',stamp,'actor_kind','workflow','correlation_id',command->>'workflow_binding_id',
      'causation_id',command->>'command_id','projection_version',1,'summary','Case created.',
      'resource_refs','[]'::jsonb);
    event_raw=aep.case_initial_canonical('event',event);
    INSERT INTO aep.case_projections
      (tenant_id,application_project_id,case_id,generation,workflow_binding_id,command_id,
        transition_sequence,projection_version,record,canonical_bytes,record_digest)
      VALUES(command->>'tenant_id',command->>'application_project_id',command->>'case_id',1,
        command->>'workflow_binding_id',command->>'command_id',1,1,projected,projected_raw,
        encode(sha256(projected_raw),'hex'));
    GET DIAGNOSTICS count_rows=ROW_COUNT;
    IF count_rows<>1 THEN RAISE EXCEPTION 'case_initial_rows' USING ERRCODE='P0503'; END IF;
    INSERT INTO aep.case_events
      (tenant_id,application_project_id,case_id,generation,workflow_binding_id,command_id,
        transition_sequence,projection_version,event_sequence,event_id,record,canonical_bytes,record_digest)
      VALUES(command->>'tenant_id',command->>'application_project_id',command->>'case_id',1,
        command->>'workflow_binding_id',command->>'command_id',1,1,1,event_id,event,event_raw,
        encode(sha256(event_raw),'hex'));
    GET DIAGNOSTICS count_rows=ROW_COUNT;
    IF count_rows<>1 THEN RAISE EXCEPTION 'case_initial_rows' USING ERRCODE='P0503'; END IF;
  END IF;
  -- Force the existing complete journal correspondence now. The caller still
  -- owns transaction commit/acknowledgment; this function cannot acknowledge it.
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
  projection_row record; event_row record;
BEGIN
  IF SESSION_USER IS DISTINCT FROM @LOGIN@ OR CURRENT_USER IS DISTINCT FROM @OWNER@
    OR current_database() IS DISTINCT FROM 'application_db'
    OR current_setting('transaction_isolation')<>'read committed' THEN
    RAISE EXCEPTION 'case_initial_identity' USING ERRCODE='P0403';
  END IF;
  -- The caller must establish the real timers before the enclosing statement.
  -- Setting statement_timeout from inside this invocation cannot bound it.
  IF current_setting('lock_timeout')::interval<>interval '2 seconds'
    OR current_setting('statement_timeout')::interval<>interval '5 seconds'
    OR current_setting('transaction_timeout')::interval<>interval '10 seconds'
    OR current_setting('idle_in_transaction_session_timeout')::interval<>interval '5 seconds' THEN
    RAISE EXCEPTION 'case_initial_bounds' USING ERRCODE='P0503'; END IF;
  clock_limit=least(statement_timestamp()+interval '5 seconds',transaction_timestamp()+interval '10 seconds');
  IF wire IS NULL OR octet_length(wire)=0 THEN RAISE EXCEPTION 'case_initial_request' USING ERRCODE='P0400'; END IF;
  IF octet_length(wire)>4096 THEN RAISE EXCEPTION 'case_initial_size' USING ERRCODE='P0413'; END IF;
  BEGIN
    request_json=convert_from(wire,'UTF8')::json; request=request_json::jsonb;
  EXCEPTION WHEN data_exception THEN RAISE EXCEPTION 'case_initial_request' USING ERRCODE='P0400'; END;
  IF json_typeof(request_json) IS DISTINCT FROM 'object' THEN
    RAISE EXCEPTION 'case_initial_request' USING ERRCODE='P0422'; END IF;
  IF (SELECT count(*)<>count(DISTINCT key) FROM json_each(request_json)) THEN
    RAISE EXCEPTION 'case_initial_request' USING ERRCODE='P0400'; END IF;
  BEGIN PERFORM aep.case_initial_canonical('request',request);
  EXCEPTION WHEN SQLSTATE 'P0503' THEN RAISE EXCEPTION 'case_initial_request' USING ERRCODE='P0422'; END;
  IF requested_case IS NULL OR length(requested_case) NOT BETWEEN 1 AND 512 THEN
    RAISE EXCEPTION 'case_initial_request' USING ERRCODE='P0422'; END IF;
  now_at=clock_timestamp();
  IF peer_hash IS NULL OR peer_hash !~ '^[a-f0-9]{64}$' OR peer_start IS NULL OR peer_end IS NULL
    OR NOT peer_start<=now_at OR NOT now_at<peer_end THEN
    RAISE EXCEPTION 'case_initial_peer' USING ERRCODE='P0401'; END IF;
  -- Foundation precedes protected relation access, including discovery.
  PERFORM pg_advisory_xact_lock(hashtextextended('aep.foundation.migration',0));
  -- Bounded discovery supplies tenant/session identities; it is not authority.
  -- No incoming session GUC participates in the non-RLS enrollment lookup.
  SELECT b.registration_id,b.tenant_id,b.application_project_id INTO discovered
    FROM aep.lifecycle_registrations r JOIN aep.case_worker_bindings b USING(registration_id)
    WHERE r.certificate_sha256=peer_hash AND r.deployment_id=@DEPLOYMENT@ AND r.environment_id=@ENVIRONMENT@;
  IF NOT FOUND THEN RAISE EXCEPTION 'case_initial_peer' USING ERRCODE='P0403'; END IF;
  tenant=discovered.tenant_id; project=discovered.application_project_id;
  PERFORM set_config('aep.tenant_id',tenant,true),set_config('aep.project_id',project,true),
    set_config('aep.principal_id','',true);
  SELECT c.record,i.record INTO discovered_command,discovered_payload FROM aep.commands c
    JOIN aep.command_inputs i USING(tenant_id,application_project_id,command_id)
    WHERE c.tenant_id=tenant AND c.application_project_id=project AND c.command_id=request->>'command_id';
  IF NOT FOUND THEN RAISE EXCEPTION 'case_initial_invisible' USING ERRCODE='P0404'; END IF;
  -- Tenant locks fence every current authorization/C10/source writer. Session
  -- SHARE additionally fences expiry/revocation without recording activity.
  PERFORM 1 FROM aep.tenants WHERE tenant_id=tenant FOR SHARE;
  IF NOT FOUND THEN RAISE EXCEPTION 'case_initial_unavailable' USING ERRCODE='P0503'; END IF;
  PERFORM 1 FROM aep.sessions WHERE tenant_id=tenant
    AND session_hash=discovered_payload->'initiating_authority'->>'session_hash' FOR SHARE;
  PERFORM 1 FROM aep.identity_providers WHERE tenant_id=tenant
    AND identity_provider_id=discovered_payload->'initiating_authority'->>'identity_provider_id' FOR SHARE;
  PERFORM 1 FROM aep.principals WHERE tenant_id=tenant AND principal_id=discovered_command->>'principal_id' FOR SHARE;
  PERFORM 1 FROM aep.access_projects WHERE tenant_id=tenant AND application_project_id=project FOR SHARE;
  IF NOT FOUND THEN RAISE EXCEPTION 'case_initial_unavailable' USING ERRCODE='P0503'; END IF;
  PERFORM set_config('aep.principal_id',discovered_command->>'principal_id',true);
  -- Tenant/session/project and command precede lifecycle, then platform.
  -- Existing canonical advisory keys are shared with the other owners.
  PERFORM 1 FROM aep.commands WHERE tenant_id=tenant AND application_project_id=project
    AND command_id=request->>'command_id' FOR UPDATE;
  PERFORM pg_advisory_xact_lock(hashtextextended(@LIFECYCLE_LOCK@,0));
  PERFORM pg_advisory_xact_lock(hashtextextended(@PLATFORM_LOCK@,0));
  SELECT recovery_generation,mutation_seal INTO recovery,seal FROM aep.local_platforms
    WHERE deployment_id=@DEPLOYMENT@ AND environment_id=@ENVIRONMENT@ FOR SHARE;
  IF NOT FOUND OR seal IS NOT NULL THEN RAISE EXCEPTION 'case_initial_unavailable' USING ERRCODE='P0503'; END IF;
  SELECT * INTO configuration_head FROM aep.configuration_publication_heads
    WHERE deployment_id=@DEPLOYMENT@ AND environment_id=@ENVIRONMENT@ FOR SHARE;
  IF NOT FOUND OR configuration_head.active_generation IS NULL OR configuration_head.recovery_generation<>recovery
    THEN RAISE EXCEPTION 'case_initial_unavailable' USING ERRCODE='P0503'; END IF;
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
    AND @WORKER_CHECKS@) IS NOT TRUE THEN RAISE EXCEPTION 'case_initial_peer' USING ERRCODE='P0403'; END IF;
  PERFORM aep.case_initial_stored(w.enrollment_record,w.enrollment_bytes,w.enrollment_sha256),
    aep.case_initial_stored(w.evidence_record,w.evidence_bytes,w.evidence_sha256);
  IF w.enrollment_bytes IS DISTINCT FROM aep.case_initial_worker_bytes('enrollment',w.enrollment_record)
    OR w.evidence_bytes IS DISTINCT FROM aep.case_initial_worker_bytes('evidence',w.evidence_record) THEN
    RAISE EXCEPTION 'case_initial_peer' USING ERRCODE='P0403'; END IF;
  checked=jsonb_build_object('schema_version',1,'operation','install',
    'registration_id',w.registration_id,'pod_uid',w.enrollment_record->'pod'->>'uid',
    'enrollment_digest',w.enrollment_sha256,'issuer_trust_digest',w.evidence_record->>'issuer_trust_digest',
    'expires_at',w.enrollment_record->>'expires_at','csr_sha256',w.evidence_record->>'csr_sha256',
    'certificate_chain_digest',w.evidence_record->>'certificate_chain_digest');
  IF w.evidence_record->'install_response'->>'request_digest' IS DISTINCT FROM
    encode(sha256(aep.case_initial_canonical('worker_install_intent',checked)),'hex') THEN
    RAISE EXCEPTION 'case_initial_peer' USING ERRCODE='P0403'; END IF;
  FOR checked IN SELECT value FROM jsonb_each(w.evidence_record)
    WHERE key IN ('worker_after','installer_observation') LOOP
    observation_time=(checked->>'completed_at')::timestamptz;
    IF NOT observation_time<=worker.registered_at OR NOT worker.registered_at<least(
      (checked->>'expires_at')::timestamptz,observation_time+interval '10 seconds') THEN
      RAISE EXCEPTION 'case_initial_peer' USING ERRCODE='P0403'; END IF;
  END LOOP;
  SELECT aep.case_initial_authority_stored('head',record,canonical_bytes,record_digest) INTO head
    FROM aep.case_registration_heads WHERE tenant_id=tenant AND application_project_id=project
      AND deployment_id=@DEPLOYMENT@ AND environment_id=@ENVIRONMENT@;
  IF NOT FOUND OR head->>'recovery_generation' IS DISTINCT FROM recovery
    OR (head->>'updated_at')::timestamptz>clock_timestamp() OR head->>'observation_id' IS NULL
    THEN RAISE EXCEPTION 'case_initial_unavailable' USING ERRCODE='P0503'; END IF;
  SELECT aep.case_initial_stored(record,canonical_bytes,record_digest),canonical_bytes INTO observation,observation_raw
    FROM aep.case_registration_observations WHERE tenant_id=tenant AND application_project_id=project
      AND observation_id=head->>'observation_id' AND record_digest=head->>'observation_digest';
  IF NOT FOUND THEN RAISE EXCEPTION 'case_initial_unavailable' USING ERRCODE='P0503'; END IF;
  registration=observation->'registration';
  IF observation->>'registration_digest' IS DISTINCT FROM
    encode(sha256(aep.case_initial_canonical('case_registration',registration)),'hex')
    OR (registration->>'reserved_control_commands')::numeric>=(registration->>'max_pending_commands')::numeric
    OR (registration->>'reserved_control_bytes')::numeric>=(registration->>'max_pending_command_bytes')::numeric THEN
    RAISE EXCEPTION 'case_initial_unavailable' USING ERRCODE='P0503'; END IF;
  SELECT * INTO imported FROM aep.configuration_publication_imports
    WHERE deployment_id=@DEPLOYMENT@ AND environment_id=@ENVIRONMENT@
      AND generation=configuration_head.active_generation;
  IF NOT FOUND THEN RAISE EXCEPTION 'case_initial_unavailable' USING ERRCODE='P0503'; END IF;
  import_record=convert_from(imported.record,'UTF8')::jsonb;
  IF encode(sha256(imported.record),'hex') IS DISTINCT FROM imported.record_sha256
    OR encode(sha256(imported.original_inputs),'hex') IS DISTINCT FROM imported.original_inputs_sha256
    THEN RAISE EXCEPTION 'case_initial_original' USING ERRCODE='P0503'; END IF;
  loader=convert_from(imported.original_inputs,'UTF8')::jsonb;
  raw_registry=decode(loader->'bytes'->>'raw_registry','base64');
  -- The configuration original owner requires canonical registry bytes at
  -- _registry_correspondence. Preserve those authenticated bytes verbatim;
  -- fractional retrieval weights never enter a SQL number renderer.
  IF observation_raw IS DISTINCT FROM aep.case_initial_observation_bytes(observation,raw_registry) THEN
    RAISE EXCEPTION 'case_initial_original' USING ERRCODE='P0503'; END IF;
  raw_profile=decode(loader->'bytes'->>'raw_payload','base64');
  profile=convert_from(raw_profile,'UTF8')::jsonb;
  SELECT * INTO active FROM aep.configuration_publication_activations
    WHERE deployment_id=@DEPLOYMENT@ AND environment_id=@ENVIRONMENT@
      AND generation=configuration_head.active_generation;
  IF NOT FOUND OR encode(sha256(active.record),'hex') IS DISTINCT FROM active.record_sha256 THEN
    RAISE EXCEPTION 'case_initial_unavailable' USING ERRCODE='P0503'; END IF;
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
    IS NOT TRUE THEN RAISE EXCEPTION 'case_initial_unavailable' USING ERRCODE='P0503'; END IF;
  SELECT count(*),(array_agg(value))[1] INTO selected_count,policy
    FROM jsonb_array_elements(observation->'registry_bundle'->'policies') item(value)
    WHERE value->>'policy_id'=registration->>'policy_id' AND value->>'digest'=registration->>'policy_digest';
  IF selected_count<>1 THEN RAISE EXCEPTION 'case_initial_unavailable' USING ERRCODE='P0503'; END IF;
  IF EXISTS(SELECT 1 FROM jsonb_array_elements(observation->'registry_bundle'->'policies') item(value)
      GROUP BY value->>'policy_id' HAVING count(*)>1)
    OR EXISTS(SELECT 1 FROM jsonb_array_elements(observation->'registry_bundle'->'sources') item(value)
      GROUP BY value->>'source_profile_id' HAVING count(*)>1) THEN
    RAISE EXCEPTION 'case_initial_unavailable' USING ERRCODE='P0503'; END IF;
  -- Case then binding; deferred M33/M45 trigger locks are covered.
  SELECT f.record INTO fence FROM aep.case_fences f WHERE f.tenant_id=tenant AND f.application_project_id=project
    AND f.case_id=requested_case FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'case_initial_invisible' USING ERRCODE='P0404'; END IF;
  SELECT record INTO stream FROM aep.workflow_bindings WHERE tenant_id=tenant AND application_project_id=project
    AND workflow_binding_id=request->>'workflow_binding_id' FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'case_initial_invisible' USING ERRCODE='P0404'; END IF;
  SELECT c.record,i.record,i.canonical_bytes INTO command,payload,input_raw FROM aep.commands c
    JOIN aep.command_inputs i USING(tenant_id,application_project_id,command_id)
    WHERE c.tenant_id=tenant AND c.application_project_id=project AND c.command_id=request->>'command_id'
      AND i.input_kind='case_create' AND c.sequence=1 AND c.workflow_binding_id=request->>'workflow_binding_id';
  IF NOT FOUND OR command IS DISTINCT FROM discovered_command OR payload IS DISTINCT FROM discovered_payload THEN
    RAISE EXCEPTION 'case_initial_discovery_changed' USING ERRCODE='P0409'; END IF;
  IF command->>'case_id' IS DISTINCT FROM requested_case THEN
    RAISE EXCEPTION 'case_initial_invisible' USING ERRCODE='P0404'; END IF;
  IF (command->>'tenant_id'=tenant AND command->>'application_project_id'=project
    AND command->>'command_id'=request->>'command_id' AND command->>'workflow_binding_id'=request->>'workflow_binding_id'
    AND command->>'kind'='create' AND command->'generation'='1'::jsonb AND command->'sequence'='1'::jsonb
    AND command->'run_id'='null'::jsonb AND command->'expected_objective_revision'='1'::jsonb
    AND command->>'payload_ref'=request->>'command_id' AND payload->>'case_id'=requested_case
    AND payload->>'actor_principal_id'=command->>'principal_id' AND payload->>'source_operation'='create_case'
    AND payload->'request'->>'application_project_id'=project AND payload->'registration'=registration
    AND payload->'policy'=policy AND payload->>'registration_observation_digest'=head->>'observation_digest'
    AND stream->>'case_id'=requested_case AND stream->'generation'='1'::jsonb AND stream->'run_id'='null'::jsonb
    AND stream->'registration'=registration AND stream->'policy'=policy
    AND stream->>'registration_observation_digest'=head->>'observation_digest'
    AND stream->>'namespace'=registration->>'temporal_namespace' AND stream->>'workflow_type'='CaseWorkflow'
    AND stream->>'task_queue'='support-control' AND stream->>'release'=registration->>'release_manifest_digest'
    AND stream->>'worker_deployment_name'=registration->>'worker_deployment_name'
    AND stream->>'worker_build_id'=registration->>'worker_build_id'
    AND stream->>'next_sequence' ~ '^[1-9][0-9]*$' AND (stream->>'next_sequence')::numeric>=2
    AND fence->>'case_id'=requested_case AND fence->'generation'='1'::jsonb
    AND fence->>'recovery_generation'=recovery AND fence->>'generation_deadline'=stream->>'generation_deadline')
    IS NOT TRUE THEN RAISE EXCEPTION 'case_initial_association' USING ERRCODE='P0409'; END IF;
  PERFORM aep.case_initial_stored(payload,input_raw,command->>'payload_digest');
  IF input_raw IS DISTINCT FROM aep.case_initial_payload_bytes(payload) THEN
    RAISE EXCEPTION 'case_initial_input' USING ERRCODE='P0503'; END IF;
  IF fence->'cancel_requested'='true'::jsonb THEN
    RAISE EXCEPTION 'case_initial_canceled' USING ERRCODE='P0403'; END IF;
  IF fence->'cancel_requested' IS DISTINCT FROM 'false'::jsonb
    OR fence->'cancellation_generation' IS DISTINCT FROM '0'::jsonb
    OR fence->'effect_admission_generation' IS DISTINCT FROM '0'::jsonb THEN
    RAISE EXCEPTION 'case_initial_unavailable' USING ERRCODE='P0503'; END IF;
  decision=encode(sha256(aep.case_initial_canonical('decision',jsonb_build_object(
    'schema_version',1,'operation','commit_initial_create','tenant_id',tenant,'application_project_id',project,
    'case_id',requested_case,'command_id',request->>'command_id','workflow_binding_id',request->>'workflow_binding_id',
    'generation',1,'input_digest',command->>'payload_digest','transition_sequence',1))),'hex');
  IF request->>'decision_digest'<>decision THEN RAISE EXCEPTION 'case_initial_digest' USING ERRCODE='P0409'; END IF;
  SELECT aep.case_initial_stored(i.record,i.canonical_bytes,i.record_digest),i.canonical_bytes INTO intake,intake_raw FROM aep.case_intakes i
    WHERE i.tenant_id=tenant AND i.application_project_id=project AND i.case_id=requested_case
      AND i.command_id=request->>'command_id' AND i.workflow_binding_id=request->>'workflow_binding_id';
  IF NOT FOUND THEN RAISE EXCEPTION 'case_initial_unavailable' USING ERRCODE='P0503'; END IF;
  IF intake IS DISTINCT FROM jsonb_build_object('case_id',requested_case,'command_id',request->>'command_id',
    'workflow_binding_id',request->>'workflow_binding_id') OR intake_raw IS DISTINCT FROM convert_to(
      '{"case_id":'||to_json(requested_case)::text||',"command_id":'||to_json(request->>'command_id')::text
        ||',"workflow_binding_id":'||to_json(request->>'workflow_binding_id')::text||'}','UTF8') THEN
    RAISE EXCEPTION 'case_initial_original' USING ERRCODE='P0503'; END IF;
  SELECT aep.case_initial_stored(c.record,c.canonical_bytes,c.record_digest),c.canonical_bytes INTO initial,initial_raw FROM aep.cases c
    WHERE c.tenant_id=tenant AND c.application_project_id=project AND c.case_id=requested_case;
  IF NOT FOUND THEN RAISE EXCEPTION 'case_initial_unavailable' USING ERRCODE='P0503'; END IF;
  IF initial_raw IS DISTINCT FROM aep.case_initial_canonical('projection',initial) THEN
    RAISE EXCEPTION 'case_initial_original' USING ERRCODE='P0503'; END IF;
  IF initial->'projection_version'<>'0'::jsonb OR initial->>'phase'<>'received'
    OR initial->>'delivery_status'<>'not_requested' THEN RAISE EXCEPTION 'case_initial_original' USING ERRCODE='P0503'; END IF;
  SELECT record INTO receipt FROM aep.command_receipts WHERE tenant_id=tenant AND application_project_id=project
    AND command_id=request->>'command_id' FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'case_initial_unavailable' USING ERRCODE='P0503'; END IF;
  now_at=clock_timestamp();
  IF now_at>=least(worker.expires_at,peer_end) THEN RAISE EXCEPTION 'case_initial_peer' USING ERRCODE='P0401'; END IF;
  expected_receipt=jsonb_build_object('schema_version',1,'command_id',request->>'command_id',
    'case_id',requested_case,'generation',1,'run_id',NULL,'workflow_binding_id',request->>'workflow_binding_id','sequence',1);
  IF receipt-ARRAY['status','projection_version','reason_code'] IS DISTINCT FROM expected_receipt THEN
    RAISE EXCEPTION 'case_initial_original' USING ERRCODE='P0503'; END IF;
  IF receipt->>'status' IN ('applied','rejected','expired') THEN
    SELECT t.* INTO retained FROM aep.case_transitions t WHERE t.tenant_id=tenant AND t.application_project_id=project
      AND t.workflow_binding_id=request->>'workflow_binding_id' AND t.transition_sequence=1 AND t.command_sequence=1
      AND t.command_id=request->>'command_id' AND t.case_id=requested_case AND t.generation=1;
    SELECT h.* INTO application_head FROM aep.case_application_heads h WHERE h.tenant_id=tenant AND h.application_project_id=project
      AND h.workflow_binding_id=request->>'workflow_binding_id' AND h.command_id=request->>'command_id' AND h.case_id=requested_case;
    IF retained.command_id IS NULL OR application_head.command_id IS NULL OR retained.record IS DISTINCT FROM receipt
      OR retained.decision_digest IS DISTINCT FROM decision OR application_head.last_transition_sequence<1
      OR application_head.last_applied_sequence<1
      OR retained.recovery_generation IS DISTINCT FROM application_head.recovery_generation
      OR retained.projection_version<>(CASE WHEN receipt->>'status'='applied' THEN 1 ELSE 0 END)
      OR retained.event_sequence<>retained.projection_version
      OR receipt->'projection_version' IS DISTINCT FROM to_jsonb(retained.projection_version)
      THEN RAISE EXCEPTION 'case_initial_original' USING ERRCODE='P0503'; END IF;
    PERFORM aep.case_initial_stored(retained.record,retained.canonical_bytes,retained.record_digest);
    result=aep.case_initial_canonical(CASE WHEN receipt->>'status'='applied' THEN 'receipt' ELSE 'negative_receipt' END,receipt);
    IF result IS DISTINCT FROM retained.canonical_bytes THEN RAISE EXCEPTION 'case_initial_original' USING ERRCODE='P0503'; END IF;
    SELECT p.* INTO projection_row FROM aep.case_projections p
      WHERE p.tenant_id=tenant AND p.application_project_id=project AND p.case_id=requested_case
        AND p.workflow_binding_id=request->>'workflow_binding_id' AND p.command_id=request->>'command_id'
        AND p.generation=1 AND p.transition_sequence=1 AND p.projection_version=1;
    SELECT e.* INTO event_row FROM aep.case_events e
      WHERE e.tenant_id=tenant AND e.application_project_id=project AND e.case_id=requested_case
        AND e.workflow_binding_id=request->>'workflow_binding_id' AND e.command_id=request->>'command_id'
        AND e.generation=1 AND e.transition_sequence=1 AND e.projection_version=1 AND e.event_sequence=1;
    IF receipt->>'status'='applied' THEN
      IF projection_row.case_id IS NULL OR event_row.case_id IS NULL
        OR projection_row.record-ARRAY['projection_version','updated_at'] IS DISTINCT FROM initial-ARRAY['projection_version','updated_at']
        OR event_row.record->>'event_id' IS DISTINCT FROM event_row.event_id
        OR event_row.record->>'summary' IS DISTINCT FROM 'Case created.'
        OR event_row.record->'resource_refs' IS DISTINCT FROM '[]'::jsonb
        OR event_row.record->>'event_type' IS DISTINCT FROM 'case_created'
        OR event_row.record->>'actor_kind' IS DISTINCT FROM 'workflow'
        OR event_row.record->>'tenant_id' IS DISTINCT FROM tenant
        OR event_row.record->>'application_project_id' IS DISTINCT FROM project
        OR event_row.record->>'case_id' IS DISTINCT FROM requested_case
        OR event_row.record->>'workflow_binding_id' IS DISTINCT FROM request->>'workflow_binding_id'
        OR event_row.record->>'correlation_id' IS DISTINCT FROM request->>'workflow_binding_id'
        OR event_row.record->>'causation_id' IS DISTINCT FROM request->>'command_id'
        OR event_row.record->'observed_at' IS DISTINCT FROM event_row.record->'committed_at'
        OR event_row.record->'committed_at' IS DISTINCT FROM projection_row.record->'updated_at'
        OR application_head.projection_version<1 OR application_head.event_sequence<1 THEN
        RAISE EXCEPTION 'case_initial_original' USING ERRCODE='P0503'; END IF;
      PERFORM aep.case_initial_stored(projection_row.record,projection_row.canonical_bytes,projection_row.record_digest),
        aep.case_initial_stored(event_row.record,event_row.canonical_bytes,event_row.record_digest);
      IF projection_row.canonical_bytes IS DISTINCT FROM aep.case_initial_canonical('projection',projection_row.record)
        OR event_row.canonical_bytes IS DISTINCT FROM aep.case_initial_canonical('event',event_row.record) THEN
        RAISE EXCEPTION 'case_initial_original' USING ERRCODE='P0503'; END IF;
    ELSIF projection_row.case_id IS NOT NULL OR event_row.case_id IS NOT NULL
      OR application_head.projection_version<>0 OR application_head.event_sequence<>0 THEN
      RAISE EXCEPTION 'case_initial_original' USING ERRCODE='P0503'; END IF;
    IF clock_timestamp()>=clock_limit OR clock_timestamp()>=least(worker.expires_at,peer_end) THEN
      RAISE EXCEPTION 'case_initial_expired_attempt' USING ERRCODE='P0503'; END IF;
    RETURN result;
  END IF;
  IF receipt IS DISTINCT FROM expected_receipt||jsonb_build_object('status','received','projection_version',0)
    THEN RAISE EXCEPTION 'case_initial_original' USING ERRCODE='P0503'; END IF;
  outcome=aep.case_initial_human(command,payload,registration,observation,recovery);
  IF outcome<>'unavailable' AND now_at>=least((stream->>'start_expires_at')::timestamptz,(stream->>'generation_deadline')::timestamptz) THEN outcome='expired'; END IF;
  IF outcome='unavailable' THEN RAISE EXCEPTION 'case_initial_unavailable' USING ERRCODE='P0503'; END IF;
  now_at=clock_timestamp();
  IF now_at>=clock_limit OR now_at>=least(worker.expires_at,peer_end) THEN
    RAISE EXCEPTION 'case_initial_expired_attempt' USING ERRCODE='P0503'; END IF;
  result=aep.case_initial_write(command,initial,decision,recovery,outcome,now_at);
  final_outcome=aep.case_initial_human(command,payload,registration,observation,recovery);
  IF final_outcome<>'unavailable' AND clock_timestamp()>=least((stream->>'start_expires_at')::timestamptz,
    (stream->>'generation_deadline')::timestamptz) THEN final_outcome='expired'; END IF;
  IF final_outcome IS DISTINCT FROM outcome OR clock_timestamp()>=clock_limit
    OR clock_timestamp()>=least(worker.expires_at,peer_end) THEN
    RAISE EXCEPTION 'case_initial_recheck' USING ERRCODE='P0503'; END IF;
  RETURN result;
EXCEPTION WHEN data_exception THEN RAISE EXCEPTION 'case_initial_unavailable' USING ERRCODE='P0503';
END
"""
