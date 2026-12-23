"""Fixed authenticated loader SQL; no receipt, projection or cursor writes.

C10/configuration joins retain the accepted message owner's checks. The loader
omits human-expiry filtering so the commit owners can resolve expired commands.
This module defines closed helpers; it is not a generic query interface.
"""

from __future__ import annotations

import re

from ai_support.deployment_control.worker_loader_purpose_schema import (
    _loader_enrollment,
    _loader_evidence,
)

from . import command_loader_records as records
from . import message_application_authority_sql as authority
from . import message_application_sql as message


def worker_record_checks():
    names = (
        "registration_id",
        "tenant_id",
        "application_project_id",
        "enrollment_record",
        "enrollment_sha256",
        "evidence_record",
    )
    value = " AND ".join("(" + check + ")" for check in (*_loader_enrollment, *_loader_evidence))
    return re.sub(r"(?<![\w'\".])(" + "|".join(names) + r")(?![\w'\"])", r"w.\1", value)


def worker_bytes_body():
    # Only the fixed purpose constant differs in this same closed evidence tree.
    return authority.worker_bytes_body().replace("commit_case_message", "load_case_commands")


FIELDS = {
    "request": {
        "schema_version": "one",
        "workflow_binding_id": "text",
        "after_sequence": "zero",
        "limit": "positive",
    },
    "reference": {
        "command_id": "text",
        "sequence": "positive",
        "kind": "text",
        "payload_digest": "digest",
        "expected_objective_revision": "positive",
        "deadline": "text",
    },
    "header": {
        **dict.fromkeys(records.TEXT_FIELDS, "text"),
        **dict.fromkeys(records.DIGEST_FIELDS, "digest"),
        "schema_version": "one",
        "generation": "one",
    },
    "command": {
        **dict.fromkeys(
            (
                "command_id",
                "tenant_id",
                "application_project_id",
                "case_id",
                "workflow_binding_id",
                "kind",
                "principal_id",
                "audience_id",
                "payload_ref",
                "received_at",
                "deadline",
            ),
            "text",
        ),
        "schema_version": "one",
        "generation": "one",
        "run_id": "null",
        "sequence": "positive",
        "expected_objective_revision": "positive",
        "payload_digest": "digest",
    },
}
CANONICAL_BODY = (
    "BEGIN IF jsonb_typeof(value) IS DISTINCT FROM 'object' THEN RAISE EXCEPTION 'case_loader_record' USING ERRCODE='P0503'; END IF; CASE kind\n"
    + "".join(message._record_branch(kind, fields) for kind, fields in FIELDS.items())
    + message._record_branch(
        "worker_install_intent", message.RECORD_FIELDS["worker_install_intent"]
    ).replace("commit_case_message", "load_case_commands")
    + "ELSE RAISE EXCEPTION 'case_loader_record' USING ERRCODE='P0503'; END CASE; END"
)

# Header keys are closed text/digest/constant fields. Render the flattened wire
# in sorted key order; command items are already closed canonical bytes.
_parts = []
for _key in sorted(records.RESPONSE_FIELDS):
    if _key == "commands":
        _value = "'['||array_to_string(items,',')||']'"
    elif _key == "has_more":
        _value = "CASE WHEN through_sequence<high_watermark THEN 'true' ELSE 'false' END"
    elif _key in {"after_sequence", "through_sequence", "high_watermark"}:
        _value = _key + "::text"
    elif _key in {"schema_version", "generation"}:
        _value = "'1'"
    else:
        _value = "to_json(header->>'" + _key + "')::text"
    _parts.append("'\"" + _key + "\":'||(" + _value + ")")
PAGE_BODY = (
    "BEGIN PERFORM aep.case_loader_canonical('header',header); RETURN convert_to('{'||"
    + "||','||".join(_parts)
    + "||'}','UTF8'); END"
)

LOAD_BODY = r"""
DECLARE
  requested_case text=$1; wire bytea=$2; peer_hash text=$3; peer_start timestamptz=$4; peer_end timestamptz=$5;
  request_json json; request jsonb; discovered record; w aep.case_worker_bindings%ROWTYPE;
  worker aep.lifecycle_registrations%ROWTYPE; tenant text; project text; command jsonb;
  head jsonb; observation jsonb; observation_raw bytea; registration jsonb; policy jsonb;
  configuration_head record; imported record; import_record jsonb; loader jsonb; raw_registry bytea;
  active record; activation jsonb; raw_profile bytea; profile jsonb; recovery text; seal text;
  now_at timestamptz; clock_limit timestamptz; checked jsonb; observation_time timestamptz; selected_count integer;
  fence jsonb; stream jsonb; resolved bigint; high_watermark bigint; through_sequence bigint; after_sequence bigint;
  maximum integer; item record; reference jsonb; header jsonb; items text[]=ARRAY[]::text[];
  candidate bytea; result bytea; expected bigint; application_head record;
BEGIN
  IF SESSION_USER IS DISTINCT FROM @LOGIN@ OR CURRENT_USER IS DISTINCT FROM @OWNER@
    OR current_database() IS DISTINCT FROM 'application_db'
    OR current_setting('transaction_isolation')<>'read committed' THEN
    RAISE EXCEPTION 'case_loader_identity' USING ERRCODE='P0403'; END IF;
  IF current_setting('lock_timeout')::interval<>interval '2 seconds'
    OR current_setting('statement_timeout')::interval<>interval '5 seconds'
    OR current_setting('transaction_timeout')::interval<>interval '10 seconds'
    OR current_setting('idle_in_transaction_session_timeout')::interval<>interval '5 seconds' THEN
    RAISE EXCEPTION 'case_loader_bounds' USING ERRCODE='P0503'; END IF;
  clock_limit=least(statement_timestamp()+interval '5 seconds',transaction_timestamp()+interval '10 seconds');
  IF wire IS NULL OR octet_length(wire)=0 THEN RAISE EXCEPTION 'case_loader_request' USING ERRCODE='P0400'; END IF;
  IF octet_length(wire)>4096 THEN RAISE EXCEPTION 'case_loader_request' USING ERRCODE='P0413'; END IF;
  BEGIN request_json=convert_from(wire,'UTF8')::json;
    IF json_typeof(request_json)<>'object' THEN RAISE EXCEPTION 'shape'; END IF;
    IF EXISTS(SELECT 1 FROM json_each(request_json) GROUP BY key HAVING count(*)>1) THEN RAISE EXCEPTION 'duplicate'; END IF;
    request=request_json::jsonb;
    PERFORM aep.case_loader_canonical('request',request);
    IF (request->>'limit')::numeric>100 THEN RAISE EXCEPTION 'limit'; END IF;
  EXCEPTION WHEN OTHERS THEN RAISE EXCEPTION 'case_loader_request' USING ERRCODE='P0422'; END;
  IF requested_case IS NULL OR length(requested_case) NOT BETWEEN 1 AND 512 THEN
    RAISE EXCEPTION 'case_loader_request' USING ERRCODE='P0422'; END IF;
  now_at=clock_timestamp();
  IF peer_hash IS NULL OR peer_hash !~ '^[a-f0-9]{64}$' OR peer_start IS NULL OR peer_end IS NULL
    OR NOT peer_start<=now_at OR NOT now_at<peer_end THEN
    RAISE EXCEPTION 'case_loader_peer' USING ERRCODE='P0401'; END IF;
  PERFORM pg_advisory_xact_lock(hashtextextended('aep.foundation.migration',0));
  SELECT b.registration_id,b.tenant_id,b.application_project_id INTO discovered
    FROM aep.lifecycle_registrations r JOIN aep.case_worker_bindings b USING(registration_id)
    WHERE r.certificate_sha256=peer_hash AND r.deployment_id=@DEPLOYMENT@ AND r.environment_id=@ENVIRONMENT@;
  IF NOT FOUND THEN RAISE EXCEPTION 'case_loader_peer' USING ERRCODE='P0403'; END IF;
  tenant=discovered.tenant_id; project=discovered.application_project_id;
  PERFORM set_config('aep.tenant_id',tenant,true),set_config('aep.project_id',project,true),set_config('aep.principal_id','',true);
  -- Preserve the shared guard order without acquiring human-session authority.
  PERFORM 1 FROM aep.tenants WHERE tenant_id=tenant FOR SHARE;
  IF NOT FOUND THEN RAISE EXCEPTION 'case_loader_unavailable' USING ERRCODE='P0503'; END IF;
  PERFORM 1 FROM aep.access_projects WHERE tenant_id=tenant AND application_project_id=project FOR SHARE;
  IF NOT FOUND THEN RAISE EXCEPTION 'case_loader_unavailable' USING ERRCODE='P0503'; END IF;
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
  IF w.enrollment_bytes IS DISTINCT FROM aep.case_loader_worker_bytes('enrollment',w.enrollment_record)
    OR w.evidence_bytes IS DISTINCT FROM aep.case_loader_worker_bytes('evidence',w.evidence_record) THEN
    RAISE EXCEPTION 'case_message_peer' USING ERRCODE='P0403'; END IF;
  checked=jsonb_build_object('schema_version',1,'operation','install',
    'credential_purpose','load_case_commands',
    'registration_id',w.registration_id,'pod_uid',w.enrollment_record->'pod'->>'uid',
    'enrollment_digest',w.enrollment_sha256,'issuer_trust_digest',w.evidence_record->>'issuer_trust_digest',
    'expires_at',w.enrollment_record->>'expires_at','csr_sha256',w.evidence_record->>'csr_sha256',
    'certificate_chain_digest',w.evidence_record->>'certificate_chain_digest');
  IF w.evidence_record->'install_response'->>'request_digest' IS DISTINCT FROM
    encode(sha256(aep.case_loader_canonical('worker_install_intent',checked)),'hex') THEN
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
  -- Case precedes binding; admission writers serialize on these same rows.
  SELECT f.record INTO fence FROM aep.case_fences f WHERE f.tenant_id=tenant AND f.application_project_id=project
    AND f.case_id=requested_case FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'case_loader_invisible' USING ERRCODE='P0404'; END IF;
  SELECT b.record INTO stream FROM aep.workflow_bindings b WHERE b.tenant_id=tenant AND b.application_project_id=project
    AND b.workflow_binding_id=request->>'workflow_binding_id' FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'case_loader_invisible' USING ERRCODE='P0404'; END IF;
  IF (stream->>'case_id'=requested_case AND stream->'generation'='1'::jsonb AND stream->'run_id'='null'::jsonb
    AND stream->'objective_revision'='1'::jsonb AND stream->'registration'=registration AND stream->'policy'=policy
    AND stream->>'registration_observation_digest'=head->>'observation_digest'
    AND stream->>'namespace'=registration->>'temporal_namespace' AND stream->>'workflow_type'='CaseWorkflow'
    AND stream->>'task_queue'='support-control' AND stream->>'release'=registration->>'release_manifest_digest'
    AND stream->>'worker_deployment_name'=registration->>'worker_deployment_name'
    AND stream->>'worker_build_id'=registration->>'worker_build_id'
    AND jsonb_typeof(stream->'workflow_id')='string'
    AND length(stream->>'workflow_id') BETWEEN 1 AND 512
    AND jsonb_typeof(stream->'next_sequence')='number' AND (stream->>'next_sequence') ~ '^[1-9][0-9]*$'
    AND (stream->>'next_sequence')::numeric BETWEEN 2 AND 9007199254740991
    AND fence->>'case_id'=requested_case AND fence->'generation'='1'::jsonb
    AND fence->>'recovery_generation'=recovery AND fence->>'generation_deadline'=stream->>'generation_deadline'
    AND fence->'cancel_requested'='false'::jsonb AND fence->'cancellation_generation'='0'::jsonb
    AND fence->'effect_admission_generation'='0'::jsonb) IS NOT TRUE THEN
    RAISE EXCEPTION 'case_loader_association' USING ERRCODE='P0409'; END IF;
  high_watermark=(stream->>'next_sequence')::bigint-1;
  after_sequence=(request->>'after_sequence')::bigint; through_sequence=after_sequence;
  maximum=(request->>'limit')::integer;
  SELECT h.* INTO application_head FROM aep.case_application_heads h WHERE h.tenant_id=tenant
    AND h.application_project_id=project AND h.workflow_binding_id=request->>'workflow_binding_id';
  resolved=0;
  IF FOUND THEN
    IF application_head.case_id IS DISTINCT FROM requested_case OR application_head.generation<>1
      OR application_head.recovery_generation IS DISTINCT FROM recovery THEN
      RAISE EXCEPTION 'case_loader_cursor' USING ERRCODE='P0503'; END IF;
    resolved=application_head.last_applied_sequence;
  END IF;
  IF after_sequence>resolved OR resolved>high_watermark THEN
    RAISE EXCEPTION 'case_loader_cursor' USING ERRCODE='P0409'; END IF;
  header=jsonb_build_object('schema_version',1,'deployment_id',@DEPLOYMENT@,'environment_id',@ENVIRONMENT@,
    'tenant_id',tenant,'application_project_id',project,'case_id',requested_case,'generation',1,
    'workflow_binding_id',request->>'workflow_binding_id','temporal_namespace',stream->>'namespace',
    'workflow_id',stream->>'workflow_id','worker_deployment_name',stream->>'worker_deployment_name',
    'worker_build_id',stream->>'worker_build_id','release_manifest_digest',registration->>'release_manifest_digest',
    'configuration_digest',registration->>'configuration_digest','recovery_generation',recovery);
  result=aep.case_loader_page(header,after_sequence,through_sequence,high_watermark,items);
  FOR item IN SELECT c.command_id,c.sequence,c.record,i.input_kind,i.record AS input_record,i.canonical_bytes
    FROM aep.commands c LEFT JOIN aep.command_inputs i USING(tenant_id,application_project_id,command_id)
    WHERE c.tenant_id=tenant AND c.application_project_id=project AND c.workflow_binding_id=request->>'workflow_binding_id'
      AND c.sequence>after_sequence AND c.sequence<=high_watermark ORDER BY c.sequence LIMIT maximum LOOP
    command=item.record; expected=through_sequence+1;
    PERFORM aep.case_loader_canonical('command',command);
    -- PostgreSQL accepts relative/date-style inputs that are not wire instants.
    -- Reject them before casts, including at the direct SQL owner boundary.
    IF (command->>'received_at' ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}T([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9](\.[0-9]{1,6})?(Z|\+00:00)$'
      AND command->>'deadline' ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}T([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9](\.[0-9]{1,6})?(Z|\+00:00)$') IS NOT TRUE THEN
      RAISE EXCEPTION 'case_loader_time' USING ERRCODE='P0503'; END IF;
    IF (item.sequence=expected AND command->'sequence'=to_jsonb(expected)
      AND command->>'command_id'=item.command_id AND command->>'case_id'=requested_case
      AND command->>'tenant_id'=tenant AND command->>'application_project_id'=project
      AND command->>'workflow_binding_id'=request->>'workflow_binding_id'
      AND command->>'kind'=CASE WHEN expected=1 THEN 'create' ELSE 'message' END
      AND item.input_kind=CASE WHEN expected=1 THEN 'case_create' ELSE 'case_message' END
      AND command->'expected_objective_revision'=stream->'objective_revision'
      AND command->>'payload_ref'=item.command_id
      AND (command->>'received_at')::timestamptz<=clock_timestamp()
      AND (command->>'received_at')::timestamptz<(command->>'deadline')::timestamptz
      AND (command->>'deadline')::timestamptz<=(stream->>'generation_deadline')::timestamptz) IS NOT TRUE THEN
      RAISE EXCEPTION 'case_loader_gap_or_record' USING ERRCODE='P0503'; END IF;
    PERFORM aep.case_message_stored(item.input_record,item.canonical_bytes,command->>'payload_digest');
    reference=jsonb_build_object('command_id',item.command_id,'sequence',expected,'kind',command->>'kind',
      'payload_digest',command->>'payload_digest','expected_objective_revision',command->'expected_objective_revision',
      'deadline',command->>'deadline');
    candidate=aep.case_loader_page(header,after_sequence,expected,high_watermark,
      array_append(items,convert_from(aep.case_loader_canonical('reference',reference),'UTF8')));
    IF octet_length(candidate)>65536 THEN EXIT; END IF;
    items=array_append(items,convert_from(aep.case_loader_canonical('reference',reference),'UTF8'));
    through_sequence=expected; result=candidate;
  END LOOP;
  IF (through_sequence<high_watermark AND cardinality(items)<maximum AND octet_length(candidate)<=65536)
    OR (through_sequence=after_sequence AND high_watermark>after_sequence) OR octet_length(result)>65536 THEN
    RAISE EXCEPTION 'case_loader_gap' USING ERRCODE='P0503'; END IF;
  IF clock_timestamp()>=clock_limit OR clock_timestamp()>=least(worker.expires_at,peer_end) THEN
    RAISE EXCEPTION 'case_loader_expired' USING ERRCODE='P0403'; END IF;
  RETURN result;
END
"""
