"""Fixed message-Case authority queries, never a supplied authorization snapshot."""

from __future__ import annotations

import json

from ai_support.contracts import canonical_json
from ai_support.deployment_control import worker_registration_records as records
from ai_support.deployment_control.worker_registration_purpose_schema import (
    _message_enrollment,
    _message_evidence,
)
from ai_support.deployment_control.worker_registration_schema import _ENROLLMENT_FIELDS
from ai_support.human_access_catalog import capture_current_catalog


def worker_bytes_body():
    """Compile two fixed record trees; SQL never walks an unknown JSON structure."""
    integers = {
        "schema_version",
        "expected_revision",
        "deployment_generation",
        "replica_set_generation",
        "lease_duration_seconds",
        "lease_transitions",
    }

    def leaves(fields):
        return {name: "integer" if name in integers else "text" for name in fields}

    original_object = leaves(("name", "uid"))
    observed_object = leaves(("name", "uid", "resource_version"))
    enrollment = leaves(_ENROLLMENT_FIELDS)
    for name in ("namespace", "deployment", "replica_set", "pod"):
        enrollment[name] = dict(original_object)
    enrollment["pod"].update(leaves(("container_name", "service_account_name", "image")))
    worker = leaves(records.WORKER_FIELDS)
    for name in ("namespace", "deployment", "replica_set", "pod"):
        worker[name] = dict(observed_object)
    installer = leaves(records.INSTALLER_FIELDS)
    for name in ("coordination_namespace", "workload_namespace", "lease", "job", "pod"):
        installer[name] = dict(observed_object)
    evidence = leaves(records.EVIDENCE_FIELDS)
    evidence.update(
        install_response={
            **leaves(records.INSTALL_RESPONSE_FIELDS),
            "credential_purpose": "message_purpose",
        },
        worker_before=worker,
        worker_after=worker,
        installer_observation=installer,
    )

    def render(shape, path, checks):
        keys = "ARRAY[" + ",".join("'" + name + "'" for name in sorted(shape)) + "]::text[]"
        checks.extend(
            (f"jsonb_typeof({path})='object'", f"{path} ?& {keys}", f"{path}-{keys}='{{}}'::jsonb")
        )
        chunks = []
        for name, child in sorted(shape.items()):
            location = f"({path}->'{name}')"
            if isinstance(child, dict):
                value = render(child, location, checks)
            elif child == "integer":
                checks.extend(
                    (
                        f"jsonb_typeof({location})='number'",
                        f"({location}#>>'{{}}') ~ '^(0|[1-9][0-9]*)$'",
                        f"({location}#>>'{{}}')::numeric<=9007199254740991",
                    )
                )
                value = f"({location}#>>'{{}}')"
            elif child == "message_purpose":
                checks.append(f"{location}='\"commit_case_message\"'::jsonb")
                value = "'\"commit_case_message\"'"
            else:
                checks.append(f"jsonb_typeof({location})='string'")
                value = f"to_json({location}#>>'{{}}')::text"
            chunks.append("'" + json.dumps(name) + ":'||" + value)
        return "('{'||" + "||','||".join(chunks) + "||'}')"

    body = "BEGIN CASE kind\n"
    for name, shape in (("enrollment", enrollment), ("evidence", evidence)):
        checks = []
        expression = render(shape, "value", checks)
        body += f"WHEN '{name}' THEN IF ({' AND '.join(checks)}) IS NOT TRUE THEN RAISE EXCEPTION 'case_message_worker_record' USING ERRCODE='P0403'; END IF; RETURN convert_to({expression},'UTF8');\n"
    return (
        body
        + "ELSE RAISE EXCEPTION 'case_message_worker_record' USING ERRCODE='P0403'; END CASE; END"
    )


def payload_bytes_body(surface="payload"):
    """Expand the one closed Case-create tree into literal SQL field expressions.

    These declarations are the existing admitted records, not an arbitrary
    schema input. Arrays retain their order. No runtime recursion, unknown-key
    traversal, floating point conversion or RegistryBundle encoding is emitted.
    """
    text = ("text", 1, 512, None)
    digest = ("text", 64, 64, "^[a-f0-9]{64}$")
    instant = ("text", 20, 32, r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d{1,6})?(Z|\+00:00)$")
    positive, zero = ("integer", 1), ("integer", 0)

    def obj(fields, optional=()):
        return ("object", fields, set(fields) - set(optional))

    def fields(names, leaf=text):
        return dict.fromkeys(names.split(), leaf)

    def nullable(child):
        return ("nullable", child)

    def array(child, maximum, minimum=0):
        return ("array", child, minimum, maximum)

    policy = obj(
        {
            **fields("policy_id owner"),
            "digest": digest,
            **fields(
                "version max_entitlement_age_seconds max_approval_seconds max_case_seconds max_task_seconds max_notification_seconds",
                positive,
            ),
            "max_cost_microunits": zero,
            **{
                name: array(text, limit)
                for name, limit in (
                    ("allowed_source_profile_ids", 100),
                    ("allowed_role_ids", 30),
                    ("allowed_action_template_ids", 100),
                    ("human_gated_action_ids", 100),
                    ("prohibited_action_ids", 100),
                    ("data_residency", 20),
                    ("allowed_classifications", 20),
                )
            },
            "independent_code_review_required": ("constant", True),
            "independent_verification_required": ("constant", True),
        }
    )
    source = obj(
        {
            **fields(
                "source_profile_id connection_id acquisition_identity_binding_id entitlement_resolver_id deletion_proof_profile_id parser_profile_id chunker_profile_id classification application_project_id tenant_id"
            ),
            "provider": (
                "enum",
                ("slack", "jira", "confluence", "github", "markdown", "telemetry"),
            ),
            "allowed_corpora": array(text, 100),
            "capability_manifest_digest": digest,
            **fields("max_acl_age_seconds content_freshness_seconds retention_days", positive),
            "include_children": ("boolean",),
        }
    )
    artifact = obj(
        {
            **fields(
                "artifact_id tenant_id object_version media_type classification lineage_id application_project_id"
            ),
            "sha256": digest,
            "bytes": zero,
        }
    )
    reference = obj(
        {
            **fields(
                "issuer_id tenant_id object_id revision_id authorization_dependency_id recovery_generation application_project_id"
            ),
            "domain": ("enum", ("application", "knowledge", "memory")),
            "content_digest": digest,
            "authorization_epoch": zero,
            "recorded_from_seq": positive,
        }
    )
    binding = obj(
        {
            "schema_version": ("constant", 1),
            **fields(
                "source_binding_id tenant_id application_project_id source_profile_id output_audience_id recovery_generation"
            ),
            "revision": positive,
            "source_profile_digest": digest,
            "source_reference": reference,
            "authorization_epoch": zero,
            "revoked_at": nullable(instant),
        }
    )
    audience = obj(
        {
            "schema_version": ("constant", 1),
            **fields("tenant_id application_project_id output_audience_id recovery_generation"),
            **fields("revision group_revision", positive),
            "tenant_authorization_revision": zero,
            "observed_at": instant,
            "members": array(
                obj(
                    {
                        "principal_id": text,
                        "membership_revision": positive,
                        "principal_authorization_revision": zero,
                    }
                ),
                100,
                1,
            ),
        }
    )
    subject = (
        "choice",
        obj(
            {
                "kind": ("constant", "principal"),
                "principal_id": text,
                "principal_authorization_revision": zero,
            }
        ),
        obj(
            {
                "kind": ("constant", "audience"),
                "output_audience_id": text,
                "audience_projection_digest": digest,
            }
        ),
    )
    grant = obj(
        {
            "schema_version": ("constant", 1),
            **fields(
                "tenant_id application_project_id source_binding_id connection_id entitlement_resolver_id corpus_id recovery_generation"
            ),
            **fields(
                "revision source_binding_revision connection_generation connection_authorization_generation",
                positive,
            ),
            **fields(
                "source_binding_digest source_profile_digest source_reference_digest capability_manifest_digest",
                digest,
            ),
            "subject": subject,
            "tenant_authorization_revision": zero,
            "checked_at": instant,
            "expires_at": instant,
            "evidence_artifact": artifact,
            "member_grants": array(
                obj(
                    {
                        "principal_id": text,
                        "projection_revision": positive,
                        "projection_digest": digest,
                    }
                ),
                100,
            ),
            "revoked_at": nullable(instant),
        }
    )
    context = obj(
        {
            **fields("tenant_id application_project_id principal_id recovery_generation"),
            **fields("principal_authorization_revision tenant_authorization_revision", zero),
            "audience": audience,
            "audience_digest": digest,
            "source_binding": nullable(binding),
            "source_profile": nullable(source),
            "principal_grant": nullable(grant),
            "audience_grant": nullable(grant),
            "effective_source_expires_at": nullable(instant),
        }
    )
    registration = obj(
        {
            **fields(
                "registration_id tenant_id application_project_id environment_id deployment_id policy_id intake_audience_id temporal_namespace worker_deployment_name worker_build_id"
            ),
            **fields("configuration_digest release_manifest_digest policy_digest", digest),
            **fields(
                "revision start_intent_ttl_seconds max_pending_commands max_pending_command_bytes reserved_control_commands reserved_control_bytes",
                positive,
            ),
        }
    )
    head = obj(
        {
            "schema_version": ("constant", 1),
            **fields(
                "deployment_id environment_id tenant_id application_project_id recovery_generation"
            ),
            "revision": positive,
            "observation_id": nullable(text),
            "observation_digest": nullable(digest),
            "updated_at": instant,
        }
    )
    initiating = obj(
        {
            "session_hash": digest,
            **fields("principal_id identity_provider_id recovery_generation"),
            "provider_revision": positive,
            "original_session_expires_at": instant,
        }
    )
    payload = obj(
        {
            "source_operation": ("constant", "create_case"),
            **fields("case_id actor_principal_id"),
            "request": obj(
                {
                    "message": ("text", 1, 16000, None),
                    "application_project_id": text,
                    "source_binding_id": text,
                },
                ("source_binding_id",),
            ),
            "request_digest": digest,
            "received_at": instant,
            "expires_at": instant,
            "initiating_authority": initiating,
            "registration": registration,
            "registration_head": head,
            "registration_observation_digest": digest,
            "policy": policy,
            "source_context": context,
        }
    )
    initial_payload = payload
    payload = obj(
        {
            **payload[1],
            "source_operation": ("constant", "messages_case"),
            "request": obj(
                {
                    "message": ("text", 1, 16000, None),
                    "generation": ("constant", 1),
                    "expected_objective_revision": positive,
                }
            ),
        }
    )
    desired = obj(
        {
            **fields("repository_binding_id environment_id review_evidence_id"),
            "commit_sha": ("text", 40, 64, "^(?:[a-f0-9]{40}|[a-f0-9]{64})$"),
            "configuration_digest": digest,
            "generation": positive,
        }
    )
    activation = obj(
        {
            **fields("release_manifest_digest configuration_digest", digest),
            "expected_active_digest": nullable(digest),
            **fields("deployment_lock_id recovery_generation verification_id"),
            "desired_revision": desired,
        }
    )
    verification = obj(
        {
            **fields(
                "verification_id deployment_id environment_id deployment_lock_id recovery_generation fixture_manifest_id independent_evidence_artifact_id"
            ),
            **fields("release_manifest_digest configuration_digest", digest),
            "desired_generation": positive,
            "status": ("enum", ("succeeded", "failed", "blocked")),
            "cleanup_status": ("enum", ("quiescent", "reconciliation_required")),
            "completed_at": instant,
            "tenant_ids": ("array", text, 0, 100, True),
            "target_scope_ids": ("array", text, 0, 100, True),
        }
    )
    observation = obj(
        {
            "schema_version": ("constant", 1),
            "observation_id": text,
            "registration": registration,
            "registration_digest": digest,
            "activation": activation,
            "registry_bundle": ("registry_original",),
            "registry_sha256": digest,
            "registry_artifact_id": text,
            "verification": verification,
            "verification_artifact": artifact,
            "registered_at": instant,
        }
    )
    serial = 0

    def literal(value):
        return "'" + value.replace("'", "''") + "'"

    def render(node, path):
        nonlocal serial
        kind = node[0]
        scalar = f"({path}#>>'{{}}')"
        if kind == "text":
            check = f"jsonb_typeof({path})='string' AND length({scalar}) BETWEEN {node[1]} AND {node[2]}"
            if node[3] is not None:
                check += f" AND {scalar} ~ {literal(node[3])}"
            return check, f"to_json({scalar})::text"
        if kind == "integer":
            return (
                f"jsonb_typeof({path})='number' AND {scalar} ~ '^(0|[1-9][0-9]*)$' AND {scalar}::numeric BETWEEN {node[1]} AND 9007199254740991",
                scalar,
            )
        if kind == "boolean":
            return (
                f"jsonb_typeof({path})='boolean'",
                f"CASE WHEN {path}='true'::jsonb THEN 'true' ELSE 'false' END",
            )
        if kind == "constant":
            token = json.dumps(node[1], separators=(",", ":"))
            check = f"{path}={literal(token)}::jsonb"
            if type(node[1]) is int:
                check += f" AND {scalar}={literal(token)}"
            return check, literal(token)
        if kind == "enum":
            return (
                f"jsonb_typeof({path})='string' AND {scalar}=ANY(ARRAY[{','.join(literal(v) for v in node[1])}]::text[])",
                f"to_json({scalar})::text",
            )
        if kind == "nullable":
            check, value = render(node[1], path)
            return (
                f"CASE WHEN {path}='null'::jsonb THEN true ELSE ({check}) END",
                f"CASE WHEN {path}='null'::jsonb THEN 'null' ELSE ({value}) END",
            )
        if kind == "choice":
            first, one = render(node[1], path)
            second, two = render(node[2], path)
            return (
                f"(({first}) OR ({second}))",
                f"CASE WHEN ({first}) IS TRUE THEN ({one}) ELSE ({two}) END",
            )
        if kind == "array":
            serial += 1
            alias = f"item_{serial}"
            check, value = render(node[1], alias + ".value")
            unique = (
                f" AND (SELECT count(*)=count(DISTINCT {alias}.value) FROM jsonb_array_elements({path}) {alias}(value))"
                if len(node) > 4 and node[4]
                else ""
            )
            return (
                f"jsonb_typeof({path})='array' AND jsonb_array_length({path}) BETWEEN {node[2]} AND {node[3]} AND NOT EXISTS(SELECT 1 FROM jsonb_array_elements({path}) {alias}(value) WHERE ({check}) IS NOT TRUE)"
                + unique,
                f"('['||(SELECT coalesce(string_agg(({value}),',' ORDER BY {alias}.ordinal),'') FROM jsonb_array_elements({path}) WITH ORDINALITY {alias}(value,ordinal))||']')",
            )
        if kind == "registry_original":
            return (
                f"octet_length(registry_original) BETWEEN 1 AND 1048576 AND {path}=convert_from(registry_original,'UTF8')::jsonb AND value->>'registry_sha256'=encode(sha256(registry_original),'hex')",
                "convert_from(registry_original,'UTF8')",
            )
        if kind != "object":
            raise ValueError("Unknown closed payload declaration")
        members, required = node[1:]
        allowed = "ARRAY[" + ",".join(literal(k) for k in sorted(members)) + "]::text[]"
        needed = "ARRAY[" + ",".join(literal(k) for k in sorted(required)) + "]::text[]"
        checks = [
            f"jsonb_typeof({path})='object'",
            f"{path} ?& {needed}",
            f"{path}-{allowed}='{{}}'::jsonb",
        ]
        chunks = []
        for name, child in sorted(members.items()):
            check, value = render(child, f"({path}->{literal(name)})")
            rendered = literal(json.dumps(name) + ":") + f"||({value})"
            if name not in required:
                checks.append(f"CASE WHEN {path} ? {literal(name)} THEN ({check}) ELSE true END")
                rendered = f"CASE WHEN {path} ? {literal(name)} THEN ({rendered}) END"
            else:
                checks.append(f"({check})")
            chunks.append(rendered)
        return " AND ".join(checks), "('{'||concat_ws(','," + ",".join(chunks) + ")||'}')"

    if surface == "authority":
        body = "BEGIN CASE kind\n"
        for name, shape in (
            ("head", head),
            ("binding", binding),
            ("audience", audience),
            ("grant", grant),
            ("source", source),
            ("reference", reference),
        ):
            check, encoded = render(shape, "value")
            body += f"WHEN '{name}' THEN IF ({check}) IS NOT TRUE THEN RAISE EXCEPTION 'case_message_authority' USING ERRCODE='P0503'; END IF; RETURN convert_to({encoded},'UTF8');\n"
        body += "ELSE RAISE EXCEPTION 'case_message_authority' USING ERRCODE='P0503'; END CASE; END"
    elif surface in {"payload", "initial_payload", "observation"}:
        shape = {
            "payload": payload,
            "initial_payload": initial_payload,
            "observation": observation,
        }[surface]
        check, encoded = render(shape, "value")
        body = f"BEGIN IF ({check}) IS NOT TRUE THEN RAISE EXCEPTION 'case_message_input' USING ERRCODE='P0503'; END IF; RETURN convert_to({encoded},'UTF8'); END"
    else:
        raise ValueError("Unknown closed Case surface")
    if len(body.encode()) > 512 * 1024:
        raise ValueError("Closed Case payload SQL exceeds its bound")
    return body


STORED_BODY = r"""
BEGIN
  IF value IS NULL OR raw IS NULL OR octet_length(raw) NOT BETWEEN 1 AND 2097152
    OR digest IS NULL OR encode(sha256(raw),'hex') IS DISTINCT FROM digest
    OR convert_from(raw,'UTF8')::jsonb IS DISTINCT FROM value THEN
    RAISE EXCEPTION 'case_message_original' USING ERRCODE='P0503';
  END IF;
  RETURN value;
END
"""

AUTHORITY_STORED_BODY = r"""
BEGIN
  PERFORM aep.case_message_stored(value,raw,digest);
  IF raw IS DISTINCT FROM aep.case_message_authority_bytes(kind,value) THEN
    RAISE EXCEPTION 'case_message_authority' USING ERRCODE='P0503'; END IF;
  RETURN value;
END
"""


def worker_record_checks():
    """Reuse the immutable current message predicates and qualify SQL identifiers."""
    names = (
        "registration_id",
        "tenant_id",
        "application_project_id",
        "enrollment_record",
        "enrollment_sha256",
        "evidence_record",
    )
    import re

    value = " AND ".join("(" + check + ")" for check in (*_message_enrollment, *_message_evidence))
    # The fixed preimage also contains double-quoted JSON keys. Those bytes are
    # digest inputs, not SQL identifiers, and must never acquire the row alias.
    return re.sub(r"(?<![\w'\".])(" + "|".join(names) + r")(?![\w'\"])", r"w.\1", value)


def human_body():
    """Freeze packaged role/permission semantics into the fixed SQL contribution."""
    access = json.loads(capture_current_catalog())
    builtins = {role["role_id"]: role for role in access["builtin_roles"]}
    permissions = {row["key"]: row for row in access["permissions"]}
    return HUMAN_BODY.replace(
        "@BUILTINS@", canonical_json(builtins).decode().replace("'", "''")
    ).replace("@PERMISSIONS@", canonical_json(permissions).decode().replace("'", "''"))


SOURCE_IDENTITY_BODY = r"""
DECLARE
  tenant text=command->>'tenant_id'; project text=command->>'application_project_id';
  person text=command->>'principal_id'; original jsonb=payload->'source_context';
  tenant_revision bigint; principal_revision bigint; now_at timestamptz;
  audience jsonb; audience_sha text; audience_id text; member jsonb; previous_member text=''; group_revision bigint;
  source_binding jsonb; binding_sha text; source jsonb; policy jsonb=payload->'policy';
  grant_row record; grant_value jsonb;
  source_id text=original->'source_binding'->>'source_binding_id';
  source_deadline timestamptz; grants integer=0; revoked boolean=false;
BEGIN
  SELECT authorization_revision INTO tenant_revision FROM aep.tenants WHERE tenant_id=tenant;
  SELECT authorization_revision INTO principal_revision FROM aep.principals WHERE tenant_id=tenant AND principal_id=person;
  IF (original->>'tenant_id'=tenant AND original->>'application_project_id'=project
    AND original->'audience'->>'output_audience_id'=command->>'audience_id')
    IS NOT TRUE THEN RETURN 'unavailable'; END IF;
  audience_id=registration->>'intake_audience_id';
  IF source_id IS NULL THEN
    IF original->'source_binding' IS DISTINCT FROM 'null'::jsonb
      OR original->'source_profile' IS DISTINCT FROM 'null'::jsonb THEN RETURN 'unavailable'; END IF;
  ELSE
    SELECT aep.case_message_authority_stored('binding',record,canonical_bytes,record_digest),record_digest
      INTO source_binding,binding_sha FROM aep.case_source_bindings
      WHERE tenant_id=tenant AND application_project_id=project AND source_binding_id=source_id;
    IF NOT FOUND THEN RETURN 'unavailable'; END IF;
    IF (source_binding->>'source_binding_id'=source_id AND source_binding->>'tenant_id'=tenant
      AND source_binding->>'application_project_id'=project AND source_binding->>'recovery_generation'=recovery
      AND source_binding->'authorization_epoch'=to_jsonb(tenant_revision)
      AND jsonb_typeof(source_binding->'revision')='number'
      AND source_binding->>'revision' ~ '^[1-9][0-9]*$'
      AND (source_binding->>'revision')::numeric<=9007199254740991
      AND source_binding-ARRAY['revision','authorization_epoch','recovery_generation','revoked_at']
        =(original->'source_binding')-ARRAY['revision','authorization_epoch','recovery_generation','revoked_at']) IS NOT TRUE
      THEN RETURN 'unavailable'; END IF;
    SELECT value INTO source FROM jsonb_array_elements(observation->'registry_bundle'->'sources') item(value)
      WHERE value->>'source_profile_id'=source_binding->>'source_profile_id';
    IF NOT FOUND OR source IS DISTINCT FROM original->'source_profile'
      OR NOT policy->'allowed_classifications' ? (source->>'classification')
      OR NOT policy->'allowed_source_profile_ids' ? (source->>'source_profile_id')
      OR source->>'tenant_id' IS DISTINCT FROM tenant OR source->>'application_project_id' IS DISTINCT FROM project
      OR source_binding->'source_reference'->>'tenant_id' IS DISTINCT FROM tenant
      OR source_binding->'source_reference'->>'application_project_id' IS DISTINCT FROM project THEN RETURN 'unavailable'; END IF;
    IF source_binding->>'source_profile_digest' IS DISTINCT FROM
      encode(sha256(aep.case_message_authority_bytes('source',source)),'hex') THEN RETURN 'unavailable'; END IF;
  END IF;
  RETURN 'applied';
EXCEPTION WHEN data_exception OR check_violation OR SQLSTATE 'P0503' THEN RETURN 'unavailable';
END
"""


SOURCE_BODY = r"""
DECLARE
  tenant text=command->>'tenant_id'; project text=command->>'application_project_id';
  person text=command->>'principal_id'; original jsonb=payload->'source_context';
  tenant_revision bigint; principal_revision bigint; now_at timestamptz;
  audience jsonb; audience_sha text; audience_id text; member jsonb; previous_member text=''; group_revision bigint;
  source_binding jsonb; binding_sha text; source jsonb; policy jsonb=payload->'policy';
  grant_row record; grant_value jsonb;
  source_id text=original->'source_binding'->>'source_binding_id';
  source_deadline timestamptz; earliest_source_deadline timestamptz; grants integer=0; revoked boolean=false;
BEGIN
  SELECT authorization_revision INTO tenant_revision FROM aep.tenants WHERE tenant_id=tenant;
  SELECT authorization_revision INTO principal_revision FROM aep.principals WHERE tenant_id=tenant AND principal_id=person;
  IF (original->>'tenant_id'=tenant AND original->>'application_project_id'=project
    AND original->'audience'->>'output_audience_id'=command->>'audience_id')
    IS NOT TRUE THEN RETURN jsonb_build_object('outcome','unavailable','source_deadline',earliest_source_deadline); END IF;
  audience_id=registration->>'intake_audience_id';
  IF source_id IS NULL THEN
    IF original->'source_binding' IS DISTINCT FROM 'null'::jsonb
      OR original->'source_profile' IS DISTINCT FROM 'null'::jsonb THEN RETURN jsonb_build_object('outcome','unavailable','source_deadline',earliest_source_deadline); END IF;
  ELSE
    SELECT aep.case_message_authority_stored('binding',record,canonical_bytes,record_digest),record_digest
      INTO source_binding,binding_sha FROM aep.case_source_bindings
      WHERE tenant_id=tenant AND application_project_id=project AND source_binding_id=source_id;
    IF NOT FOUND THEN RETURN jsonb_build_object('outcome','unavailable','source_deadline',earliest_source_deadline); END IF;
    IF (source_binding->>'source_binding_id'=source_id AND source_binding->>'tenant_id'=tenant
      AND source_binding->>'application_project_id'=project AND source_binding->>'recovery_generation'=recovery
      AND source_binding->'authorization_epoch'=to_jsonb(tenant_revision)
      AND jsonb_typeof(source_binding->'revision')='number'
      AND source_binding->>'revision' ~ '^[1-9][0-9]*$'
      AND (source_binding->>'revision')::numeric<=9007199254740991
      AND source_binding-ARRAY['revision','authorization_epoch','recovery_generation','revoked_at']
        =(original->'source_binding')-ARRAY['revision','authorization_epoch','recovery_generation','revoked_at']) IS NOT TRUE
      THEN RETURN jsonb_build_object('outcome','unavailable','source_deadline',earliest_source_deadline); END IF;
    SELECT value INTO source FROM jsonb_array_elements(observation->'registry_bundle'->'sources') item(value)
      WHERE value->>'source_profile_id'=source_binding->>'source_profile_id';
    IF NOT FOUND OR source IS DISTINCT FROM original->'source_profile'
      OR NOT policy->'allowed_classifications' ? (source->>'classification')
      OR NOT policy->'allowed_source_profile_ids' ? (source->>'source_profile_id')
      OR source->>'tenant_id' IS DISTINCT FROM tenant OR source->>'application_project_id' IS DISTINCT FROM project
      OR source_binding->'source_reference'->>'tenant_id' IS DISTINCT FROM tenant
      OR source_binding->'source_reference'->>'application_project_id' IS DISTINCT FROM project THEN RETURN jsonb_build_object('outcome','unavailable','source_deadline',earliest_source_deadline); END IF;
    IF source_binding->>'source_profile_digest' IS DISTINCT FROM
      encode(sha256(aep.case_message_authority_bytes('source',source)),'hex') THEN RETURN jsonb_build_object('outcome','unavailable','source_deadline',earliest_source_deadline); END IF;
    IF source_binding->'revoked_at'<>'null'::jsonb THEN
      IF (source_binding->>'revoked_at')::timestamptz>clock_timestamp() THEN RETURN jsonb_build_object('outcome','unavailable','source_deadline',earliest_source_deadline); END IF;
      RETURN jsonb_build_object('outcome','rejected','source_deadline',earliest_source_deadline);
    END IF;
    audience_id=source_binding->>'output_audience_id';
  END IF;
  IF audience_id IS DISTINCT FROM original->'audience'->>'output_audience_id' THEN RETURN jsonb_build_object('outcome','unavailable','source_deadline',earliest_source_deadline); END IF;
  SELECT aep.case_message_authority_stored('audience',record,canonical_bytes,record_digest),record_digest
    INTO audience,audience_sha FROM aep.case_audience_projections
    WHERE tenant_id=tenant AND application_project_id=project AND output_audience_id=audience_id;
  IF NOT FOUND THEN RETURN jsonb_build_object('outcome','unavailable','source_deadline',earliest_source_deadline); END IF;
  SELECT revision INTO group_revision FROM aep.groups
    WHERE tenant_id=tenant AND application_project_id=project AND group_id=audience_id;
  IF (audience->>'tenant_id'=tenant AND audience->>'application_project_id'=project
    AND audience->>'output_audience_id'=audience_id AND audience->>'recovery_generation'=recovery
    AND audience->'tenant_authorization_revision'=to_jsonb(tenant_revision)
    AND audience->'group_revision'=to_jsonb(group_revision)
    AND jsonb_typeof(audience->'revision')='number'
    AND audience->>'revision' ~ '^[1-9][0-9]*$'
    AND (audience->>'revision')::numeric<=9007199254740991
    AND (audience->>'observed_at')::timestamptz<=clock_timestamp()
    AND jsonb_array_length(audience->'members') BETWEEN 1 AND 100) IS NOT TRUE THEN RETURN jsonb_build_object('outcome','unavailable','source_deadline',earliest_source_deadline); END IF;
  FOR member IN SELECT value FROM jsonb_array_elements(audience->'members') item(value) LOOP
    IF (member ?& ARRAY['principal_id','membership_revision','principal_authorization_revision']
      AND member-ARRAY['principal_id','membership_revision','principal_authorization_revision']='{}'::jsonb
      AND length(member->>'principal_id') BETWEEN 1 AND 512
      AND jsonb_typeof(member->'principal_id')='string'
      AND jsonb_typeof(member->'membership_revision')='number'
      AND jsonb_typeof(member->'principal_authorization_revision')='number'
      AND member->>'membership_revision' ~ '^[1-9][0-9]*$'
      AND member->>'principal_authorization_revision' ~ '^(0|[1-9][0-9]*)$'
      AND (member->>'membership_revision')::numeric<=9007199254740991
      AND (member->>'principal_authorization_revision')::numeric<=9007199254740991
      AND (member->>'principal_id') COLLATE "C">previous_member COLLATE "C") IS NOT TRUE THEN RETURN jsonb_build_object('outcome','unavailable','source_deadline',earliest_source_deadline); END IF;
    previous_member=member->>'principal_id';
  END LOOP;
  IF source_id IS NOT NULL THEN
    FOR grant_row IN SELECT subject_kind,subject_id,
      aep.case_message_authority_stored('grant',record,canonical_bytes,record_digest) AS value
      FROM aep.case_source_grants WHERE tenant_id=tenant AND application_project_id=project
        AND source_binding_id=source_id AND ((subject_kind='principal' AND subject_id=person)
          OR (subject_kind='audience' AND subject_id=audience_id)) ORDER BY subject_kind
    LOOP
      grant_value=grant_row.value; grants=grants+1;
      IF (grant_value->>'tenant_id'=tenant AND grant_value->>'application_project_id'=project
        AND grant_value->>'source_binding_id'=source_id AND grant_value->>'source_binding_digest'=binding_sha
        AND grant_value->'source_binding_revision'=source_binding->'revision'
        AND grant_value->>'source_profile_digest'=source_binding->>'source_profile_digest'
        AND grant_value->>'source_reference_digest'=encode(sha256(aep.case_message_authority_bytes('reference',source_binding->'source_reference')),'hex')
        AND grant_value->>'recovery_generation'=recovery
        AND grant_value->'tenant_authorization_revision'=to_jsonb(tenant_revision)
        AND grant_value->>'connection_id'=source->>'connection_id'
        AND grant_value->>'entitlement_resolver_id'=source->>'entitlement_resolver_id'
        AND grant_value->>'capability_manifest_digest'=source->>'capability_manifest_digest'
        AND source->'allowed_corpora' ? (grant_value->>'corpus_id')
        AND grant_value->>'revision' ~ '^[1-9][0-9]*$'
        AND grant_value->>'connection_generation' ~ '^[1-9][0-9]*$'
        AND grant_value->>'connection_authorization_generation' ~ '^[1-9][0-9]*$'
        AND grant_value->'evidence_artifact'->>'tenant_id'=tenant
        AND grant_value->'evidence_artifact'->>'application_project_id'=project) IS NOT TRUE THEN RETURN jsonb_build_object('outcome','unavailable','source_deadline',earliest_source_deadline); END IF;
      IF grant_row.subject_kind='principal' THEN
        IF grant_value->'subject' IS DISTINCT FROM jsonb_build_object('kind','principal',
          'principal_id',person,'principal_authorization_revision',principal_revision)
          OR grant_value->'member_grants' IS DISTINCT FROM '[]'::jsonb THEN RETURN jsonb_build_object('outcome','unavailable','source_deadline',earliest_source_deadline); END IF;
      ELSE
        IF grant_value->'subject' IS DISTINCT FROM jsonb_build_object('kind','audience',
          'output_audience_id',audience_id,'audience_projection_digest',audience_sha)
          OR jsonb_array_length(grant_value->'member_grants')<>jsonb_array_length(audience->'members')
          OR EXISTS(SELECT 1 FROM jsonb_array_elements(grant_value->'member_grants') WITH ORDINALITY g(value,n)
            WHERE value->>'principal_id' IS DISTINCT FROM audience->'members'->(n::integer-1)->>'principal_id'
              OR value-ARRAY['principal_id','projection_revision','projection_digest']<>'{}'::jsonb
              OR value->>'projection_revision' !~ '^[1-9][0-9]*$'
              OR value->>'projection_digest' !~ '^[a-f0-9]{64}$') THEN RETURN jsonb_build_object('outcome','unavailable','source_deadline',earliest_source_deadline); END IF;
      END IF;
      now_at=clock_timestamp();
      source_deadline=least((grant_value->>'expires_at')::timestamptz,
        (grant_value->>'checked_at')::timestamptz+(least(
          (source->>'max_acl_age_seconds')::numeric,(policy->>'max_entitlement_age_seconds')::numeric)::text||' seconds')::interval);
      earliest_source_deadline=least(earliest_source_deadline,source_deadline);
      IF (grant_value->>'checked_at')::timestamptz>now_at OR source_deadline<=now_at THEN RETURN jsonb_build_object('outcome','unavailable','source_deadline',earliest_source_deadline); END IF;
      IF grant_value->'revoked_at'<>'null'::jsonb THEN
        IF (grant_value->>'revoked_at')::timestamptz>now_at THEN RETURN jsonb_build_object('outcome','unavailable','source_deadline',earliest_source_deadline); END IF;
        revoked=true;
      END IF;
    END LOOP;
    IF grants<>2 THEN RETURN jsonb_build_object('outcome','unavailable','source_deadline',earliest_source_deadline); END IF;
    IF revoked THEN RETURN jsonb_build_object('outcome','rejected','source_deadline',earliest_source_deadline); END IF;
  END IF;
  RETURN jsonb_build_object('outcome','applied','source_deadline',earliest_source_deadline);
EXCEPTION WHEN data_exception OR check_violation OR SQLSTATE 'P0503' THEN RETURN jsonb_build_object('outcome','unavailable','source_deadline',earliest_source_deadline);
END
"""


HUMAN_BODY = r"""
DECLARE
  tenant text=command->>'tenant_id'; project text=command->>'application_project_id';
  person text=command->>'principal_id'; reference jsonb=payload->'initiating_authority';
  original jsonb=payload->'source_context'; now_at timestamptz=clock_timestamp();
  deadline timestamptz; session_row record; activity timestamptz; project_record jsonb;
  tenant_revision bigint; principal_revision bigint; assignment record; role jsonb;
  builtin jsonb='@BUILTINS@'::jsonb; permissions jsonb='@PERMISSIONS@'::jsonb;
  can_chat boolean=false; can_contribute boolean=false; source_observation jsonb; earliest_source_deadline timestamptz; audience jsonb; audience_sha text; audience_id text;
  member jsonb; previous_member text=''; group_revision bigint;
  source_binding jsonb; binding_sha text; source jsonb; policy jsonb=payload->'policy';
  grant_row record; grant_value jsonb; source_id text=payload->'request'->>'source_binding_id';
  source_deadline timestamptz; grants integer=0; revoked boolean=false;
BEGIN
  IF (jsonb_typeof(reference)='object' AND reference ?& ARRAY['session_hash','principal_id',
      'identity_provider_id','provider_revision','recovery_generation','original_session_expires_at']
    AND reference-ARRAY['session_hash','principal_id','identity_provider_id','provider_revision',
      'recovery_generation','original_session_expires_at']='{}'::jsonb
    AND reference->>'principal_id'=person AND reference->>'session_hash' ~ '^[a-f0-9]{64}$'
    AND jsonb_typeof(reference->'provider_revision')='number'
    AND reference->>'provider_revision' ~ '^[1-9][0-9]*$'
    AND (reference->>'provider_revision')::numeric<=9007199254740991
    AND jsonb_typeof(reference->'original_session_expires_at')='string'
    AND reference->>'original_session_expires_at' ~ '^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d{1,6})?(Z|\+00:00)$'
    AND payload->>'expires_at'=command->>'deadline') IS NOT TRUE THEN RETURN jsonb_build_object('outcome','unavailable','source_deadline',earliest_source_deadline); END IF;
  deadline=(reference->>'original_session_expires_at')::timestamptz;
  IF deadline<=now_at THEN RETURN jsonb_build_object('outcome','expired','source_deadline',earliest_source_deadline); END IF;
  SELECT s.principal_id,s.identity_provider_id,s.provider_revision,s.expires_at,s.revoked,
      s.authentication_metadata,p.authorization_revision,p.identity_provider_id AS principal_provider,
      p.issuer,p.subject,p.access_state,i.state AS provider_state,i.revision AS current_provider_revision,
      i.connection->>'issuer' AS provider_issuer
    INTO session_row FROM aep.sessions s
    LEFT JOIN aep.principals p USING(tenant_id,principal_id)
    LEFT JOIN aep.identity_providers i ON i.tenant_id=s.tenant_id
      AND i.identity_provider_id=s.identity_provider_id
    WHERE s.tenant_id=tenant AND s.session_hash=reference->>'session_hash';
  IF NOT FOUND THEN RETURN jsonb_build_object('outcome','unavailable','source_deadline',earliest_source_deadline); END IF;
  now_at=clock_timestamp();
  IF least(deadline,session_row.expires_at)<=now_at THEN RETURN jsonb_build_object('outcome','expired','source_deadline',earliest_source_deadline); END IF;
  IF session_row.revoked THEN RETURN jsonb_build_object('outcome','rejected','source_deadline',earliest_source_deadline); END IF;
  IF session_row.authorization_revision IS NULL OR session_row.issuer IS NULL
    OR session_row.subject IS NULL OR session_row.provider_state IS NULL
    OR session_row.current_provider_revision IS NULL OR session_row.principal_provider IS NULL
    OR session_row.provider_issuer IS NULL OR session_row.access_state IS NULL THEN RETURN jsonb_build_object('outcome','unavailable','source_deadline',earliest_source_deadline); END IF;
  IF session_row.provider_state<>'active'
    OR session_row.current_provider_revision<>session_row.provider_revision
    OR session_row.principal_provider<>session_row.identity_provider_id
    OR session_row.issuer<>session_row.provider_issuer
    OR session_row.access_state NOT IN ('active','awaiting_assignment') THEN RETURN jsonb_build_object('outcome','rejected','source_deadline',earliest_source_deadline); END IF;
  IF (jsonb_typeof(session_row.authentication_metadata)='object'
    AND session_row.authentication_metadata ?& ARRAY['authorization_revision','recovery_generation','sensitive_authentication_proof']
    AND session_row.authentication_metadata-ARRAY['authorization_revision','recovery_generation','sensitive_authentication_proof']='{}'::jsonb
    AND jsonb_typeof(session_row.authentication_metadata->'authorization_revision')='number'
    AND session_row.authentication_metadata->>'authorization_revision' ~ '^(0|[1-9][0-9]*)$'
    AND (session_row.authentication_metadata->>'authorization_revision')::numeric<=session_row.authorization_revision)
    IS NOT TRUE THEN RETURN jsonb_build_object('outcome','unavailable','source_deadline',earliest_source_deadline); END IF;
  IF session_row.authentication_metadata->>'recovery_generation' IS DISTINCT FROM recovery
    OR reference->>'recovery_generation' IS DISTINCT FROM recovery
    OR session_row.principal_id IS DISTINCT FROM person
    OR session_row.identity_provider_id IS DISTINCT FROM reference->>'identity_provider_id'
    OR to_jsonb(session_row.provider_revision) IS DISTINCT FROM reference->'provider_revision'
    OR session_row.access_state<>'active' THEN RETURN jsonb_build_object('outcome','rejected','source_deadline',earliest_source_deadline); END IF;
  SELECT idle_expires_at INTO activity FROM aep.session_activity
    WHERE tenant_id=tenant AND session_hash=reference->>'session_hash';
  IF activity IS NULL OR activity>session_row.expires_at THEN RETURN jsonb_build_object('outcome','unavailable','source_deadline',earliest_source_deadline); END IF;
  IF least(deadline,session_row.expires_at,activity)<=clock_timestamp() THEN RETURN jsonb_build_object('outcome','expired','source_deadline',earliest_source_deadline); END IF;
  SELECT record INTO project_record FROM aep.access_projects
    WHERE tenant_id=tenant AND application_project_id=project;
  IF NOT FOUND OR project_record->>'status' IS NULL
    OR project_record->>'authorization_revision' !~ '^(0|[1-9][0-9]*)$' THEN RETURN jsonb_build_object('outcome','unavailable','source_deadline',earliest_source_deadline); END IF;
  IF project_record->>'status'='suspended' THEN RETURN jsonb_build_object('outcome','rejected','source_deadline',earliest_source_deadline); END IF;
  FOR assignment IN
    SELECT a.role_id,a.application_project_id FROM aep.role_assignments a
      JOIN aep.group_memberships m USING(tenant_id,group_id)
      JOIN aep.groups g USING(tenant_id,group_id)
      WHERE a.tenant_id=tenant AND m.user_id=person
        AND (g.application_project_id IS NULL OR g.application_project_id=a.application_project_id)
      ORDER BY a.role_id,a.application_project_id
  LOOP
    role=builtin->assignment.role_id;
    IF role IS NULL THEN
      SELECT record INTO role FROM aep.custom_access_roles
        WHERE tenant_id=tenant AND role_id=assignment.role_id AND NOT deleted;
      IF NOT FOUND THEN CONTINUE; END IF;
      IF (role->>'kind'='custom' AND role->>'tenant_id'=tenant AND role->>'role_id'=assignment.role_id
        AND role ?& ARRAY['tenant_id','role_id','name','kind','scope','permissions','revision']
        AND role-ARRAY['tenant_id','role_id','name','kind','scope','permissions','revision']='{}'::jsonb
        AND role->>'scope' IN ('tenant','project') AND jsonb_typeof(role->'name')='string'
        AND length(role->>'name') BETWEEN 1 AND 512 AND length(btrim(role->>'name'))>0
        AND jsonb_typeof(role->'revision')='number'
        AND role->>'revision' ~ '^[1-9][0-9]*$' AND (role->>'revision')::numeric<=9007199254740991
        AND jsonb_typeof(role->'permissions')='array' AND jsonb_array_length(role->'permissions')<=44
        AND (SELECT count(*)=count(DISTINCT value) FROM jsonb_array_elements(role->'permissions') p(value))
        AND NOT EXISTS(SELECT 1 FROM jsonb_array_elements(role->'permissions') p(value)
          WHERE jsonb_typeof(value)<>'string' OR NOT permissions ? (value#>>'{}')
            OR permissions->(value#>>'{}')->'custom_assignable' IS DISTINCT FROM 'true'::jsonb
            OR permissions->(value#>>'{}')->>'scope' IS DISTINCT FROM role->>'scope')) IS NOT TRUE
        THEN RETURN jsonb_build_object('outcome','unavailable','source_deadline',earliest_source_deadline); END IF;
    END IF;
    IF role->>'scope'='project' AND assignment.application_project_id=project
      AND role->'permissions' ? 'chat.use' THEN can_chat=true; END IF;
    IF role->>'scope'='project' AND assignment.application_project_id=project
      AND role->'permissions' ? 'case.contribute' THEN can_contribute=true; END IF;
  END LOOP;
  IF NOT can_chat OR NOT can_contribute THEN RETURN jsonb_build_object('outcome','rejected','source_deadline',earliest_source_deadline); END IF;
  IF (command->>'deadline') !~ '^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d{1,6})?(Z|\+00:00)$' THEN RETURN jsonb_build_object('outcome','unavailable','source_deadline',earliest_source_deadline); END IF;
  deadline=least(deadline,(command->>'deadline')::timestamptz);
  IF least(deadline,session_row.expires_at,activity)<=clock_timestamp() THEN RETURN jsonb_build_object('outcome','expired','source_deadline',earliest_source_deadline); END IF;
  -- Source identity is established before a known revocation is classified.
  IF aep.case_message_source_identity(command,initial_payload,registration,observation,recovery)<>'applied'
    OR aep.case_message_source_identity(command,payload,registration,observation,recovery)<>'applied' THEN
    RETURN jsonb_build_object('outcome','unavailable','source_deadline',earliest_source_deadline); END IF;
  source_observation=aep.case_message_source(command,initial_payload,registration,observation,recovery);
  earliest_source_deadline=least(earliest_source_deadline,(source_observation->>'source_deadline')::timestamptz);
  IF source_observation->>'outcome' IS DISTINCT FROM 'applied' THEN
    RETURN jsonb_build_object('outcome',source_observation->>'outcome','source_deadline',earliest_source_deadline); END IF;
  IF initial_command->>'principal_id' IS DISTINCT FROM person AND NOT EXISTS(
    SELECT 1 FROM aep.group_memberships m JOIN aep.groups g USING(tenant_id,group_id)
    WHERE m.tenant_id=tenant AND g.application_project_id=project
      AND g.group_id=command->>'audience_id' AND m.user_id=person) THEN RETURN jsonb_build_object('outcome','rejected','source_deadline',earliest_source_deadline); END IF;
  source_observation=aep.case_message_source(command,payload,registration,observation,recovery);
  earliest_source_deadline=least(earliest_source_deadline,(source_observation->>'source_deadline')::timestamptz);
  IF source_observation->>'outcome' IS DISTINCT FROM 'applied' THEN
    RETURN jsonb_build_object('outcome',source_observation->>'outcome','source_deadline',earliest_source_deadline); END IF;
  IF least(deadline,session_row.expires_at,activity)<=clock_timestamp() THEN RETURN jsonb_build_object('outcome','expired','source_deadline',earliest_source_deadline); END IF;
  RETURN jsonb_build_object('outcome','applied','source_deadline',earliest_source_deadline);
EXCEPTION WHEN data_exception OR check_violation OR SQLSTATE 'P0503' THEN RETURN jsonb_build_object('outcome','unavailable','source_deadline',earliest_source_deadline);
END
"""
