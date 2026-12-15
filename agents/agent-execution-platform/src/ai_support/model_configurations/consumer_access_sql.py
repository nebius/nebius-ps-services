"""Source-generated closed SQL readers; no database-derived expectations."""

import copy
import hashlib
import json
import re
from dataclasses import dataclass

from ai_support.contracts import DATA, canonical_json

INPUT_SHA256 = {
    "human-access.json": "6580c72d9f2f21135ea616b51a1c756153a0ec7b0e902c4c7c847d3baddc6954",
    "agent-templates.json": "978f2f692f045e755b1cb29cf8b0a66c7e9c5d1014210fc81e785cf728998f5d",
    "mandatory-duty-policy.json": "c1700ef02e06eb7c536e26f57ce36b2f6b199357f2f677ce6f4517717e98ec19",
    "schemas/domain.schema.json": "97569db33cfbc8cefc1d783484de1c188b598aaff3e35c9c26fc9b29b1ac9b6b",
}


def _literal(value):
    return "'" + value.replace("'", "''") + "'"


def _json(value):
    return _literal(canonical_json(value).decode()) + "::jsonb"


def _inputs():
    result = {}
    for name, expected in INPUT_SHA256.items():
        raw = (DATA / name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != expected:
            raise ValueError("Model consumer packaged input changed")
        result[name] = json.loads(raw)
    return result


def _resolve(schema, definitions):
    schema = copy.deepcopy(schema)
    if "$ref" in schema:
        reference = schema.pop("$ref")
        if not reference.startswith("#/$defs/"):
            raise ValueError("Unselected schema reference")
        schema = {**_resolve(definitions[reference[8:]], definitions), **schema}
    return schema


def _shape(schema, value, definitions, depth=0):
    """Compile fixed schema predicates, not a runtime JSON/schema interpreter."""
    schema = _resolve(schema, definitions)
    parts = []
    if "const" in schema:
        parts.append(f"{value}={_json(schema['const'])}")
    if "enum" in schema:
        parts.append(f"{_json(schema['enum'])} @> jsonb_build_array({value})")
    kind = schema.get("type")
    if kind in ("string", "number", "integer", "boolean", "null", "object", "array"):
        parts.append(f"jsonb_typeof({value})={_literal('number' if kind == 'integer' else kind)}")
    elif kind is not None:
        raise ValueError("Unselected schema type")
    if kind == "string":
        parts.append(
            f"length({value}#>>'{{}}') BETWEEN {schema.get('minLength', 0)} AND {schema.get('maxLength', 65536)}"
        )
        pattern = schema.get("pattern")
        if pattern and pattern != r"^[^\u0000\ud800-\udfff]+$":
            parts.append(f"({value}#>>'{{}}') ~ {_literal(pattern)}")
    if kind in ("integer", "number"):
        if kind == "integer":
            parts.append(
                f"trunc(({value}::text)::numeric)=({value}::text)::numeric"
                if schema.get("x-consumer-integral")
                else f"{value}::text ~ '^(0|[1-9][0-9]*)$'"
            )
        parts.append(
            f"({value}::text)::numeric BETWEEN {schema.get('minimum', 0)} AND {schema.get('maximum', 9007199254740991)}"
        )
    if kind == "object" or "properties" in schema:
        properties = schema.get("properties", {})
        required = schema.get("required", [])
        if required:
            parts.append(f"{value} ?& ARRAY[{','.join(_literal(k) for k in required)}]::text[]")
        if schema.get("additionalProperties") is False:
            parts.append(
                f"{value}-ARRAY[{','.join(_literal(k) for k in properties)}]::text[]='{{}}'::jsonb"
            )
        for key, member in properties.items():
            expr = _shape(member, f"({value}->{_literal(key)})", definitions, depth + 1)
            parts.append(expr if key in required else f"(NOT {value}?{_literal(key)} OR {expr})")
    if kind == "array":
        alias = f"member_{depth}"
        parts.append(
            f"jsonb_array_length({value}) BETWEEN {schema.get('minItems', 0)} AND {schema.get('maxItems', 256)}"
        )
        if "items" in schema:
            member = _shape(schema["items"], f"{alias}.value", definitions, depth + 1)
            parts.append(
                f"NOT EXISTS(SELECT FROM jsonb_array_elements({value}) {alias}(value) WHERE ({member}) IS NOT TRUE)"
            )
        if schema.get("uniqueItems"):
            parts.append(
                f"(SELECT count(*)=count(DISTINCT unique_{depth}.value) FROM jsonb_array_elements({value}) unique_{depth}(value))"
            )
    for keyword in ("allOf", "anyOf", "oneOf"):
        if keyword in schema:
            children = [_shape(child, value, definitions, depth + 1) for child in schema[keyword]]
            if keyword == "oneOf":
                parts.append(
                    "("
                    + "+".join(f"CASE WHEN {child} THEN 1 ELSE 0 END" for child in children)
                    + ")=1"
                )
            else:
                parts.append("(" + (" AND " if keyword == "allOf" else " OR ").join(children) + ")")
    if "not" in schema:
        parts.append("NOT " + _shape(schema["not"], value, definitions, depth + 1))
    if "if" in schema:
        condition = _shape(schema["if"], value, definitions, depth + 1)
        then = _shape(schema.get("then", {}), value, definitions, depth + 1)
        otherwise = _shape(schema.get("else", {}), value, definitions, depth + 1)
        parts.append(f"CASE WHEN {condition} THEN {then} ELSE {otherwise} END")
    return "(" + " AND ".join(parts or ["true"]) + ")"


def _selection_bytes(value):
    # The M63 owner alone renders the sole floating leaf (temperature). A fixed
    # envelope cannot hide extra members; validate the selected shape first.
    empty = dict.fromkeys(
        (
            "code",
            "decision",
            "general",
            "investigation",
            "judging",
            "review",
            "troubleshooting",
            "verification",
        )
    )
    envelope = {
        "tenant_id": "x",
        "application_project_id": "x",
        "revision": 1,
        "purpose_defaults": empty,
    }
    rendered = canonical_json(envelope).decode()
    prefix, suffix = rendered.split("null", 1)
    expression = f"aep.project_default_canonical_record(jsonb_set({_json(envelope)},'{{purpose_defaults,code}}',{value}))"
    return f"(SELECT substr(rendered,{len(prefix) + 1},length(rendered)-{len(prefix) + len(suffix)}) FROM (SELECT {expression} AS rendered) fixed_selection)"


def _encode(schema, value, definitions, depth=0):
    if schema.get("$ref") == "#/$defs/ModelSelection":
        return _selection_bytes(value)
    schema = _resolve(schema, definitions)
    if "anyOf" in schema or "oneOf" in schema:
        return (
            "(CASE "
            + " ".join(
                f"WHEN {_shape(child, value, definitions, depth + 1)} THEN {_encode(child, value, definitions, depth + 1)}"
                for child in schema.get("anyOf", schema.get("oneOf"))
            )
            + " END)"
        )
    if "allOf" in schema and "type" not in schema:
        # The selected declaration refines one existing closed object; its
        # remaining allOf predicates are checked independently before rendering.
        return _encode(schema["allOf"][0], value, definitions, depth + 1)
    kind = schema.get("type")
    if kind == "object":
        properties = schema["properties"]
        if set(properties) != set(schema["required"]):
            raise ValueError("Canonical object has optional members")
        fragments = [_literal("{")]
        for index, key in enumerate(sorted(properties)):
            fragments.append(_literal(("," if index else "") + canonical_json(key).decode() + ":"))
            fragments.append(
                _encode(properties[key], f"({value}->{_literal(key)})", definitions, depth + 1)
            )
        return "(" + "||".join([*fragments, _literal("}")]) + ")"
    if kind == "array":
        alias = f"encoded_{depth}"
        member = _encode(schema["items"], f"{alias}.value", definitions, depth + 1)
        return f"(SELECT '['||coalesce(string_agg({member},',' ORDER BY {alias}.ordinality),'')||']' FROM jsonb_array_elements({value}) WITH ORDINALITY {alias}(value,ordinality))"
    if kind == "number":
        raise ValueError("Floating leaf has no selected canonical owner")
    if kind == "integer":
        return f"(({value}::text)::numeric::bigint)::text"
    if kind in ("string", "boolean", "null") or "const" in schema or "enum" in schema:
        return f"{value}::text"
    raise ValueError("Unselected canonical schema")


ASCII_BODY = r"""
DECLARE result text := '"'; code integer; character text;
BEGIN
 IF length(value)>512 THEN RAISE EXCEPTION 'model_consumer_bounds' USING ERRCODE='23514'; END IF;
 FOR position IN 1..length(value) LOOP
  character := substr(value,position,1); code := ascii(character);
  IF code=34 THEN result:=result||E'\\"';
  ELSIF code=92 THEN result:=result||E'\\\\';
  ELSIF code=8 THEN result:=result||E'\\b';
  ELSIF code=9 THEN result:=result||E'\\t';
  ELSIF code=10 THEN result:=result||E'\\n';
  ELSIF code=12 THEN result:=result||E'\\f';
  ELSIF code=13 THEN result:=result||E'\\r';
  ELSIF code<32 OR code>=127 THEN
   IF code<=65535 THEN result:=result||E'\\u'||lpad(to_hex(code),4,'0');
   ELSE code:=code-65536; result:=result||E'\\u'||lpad(to_hex(55296+(code>>10)),4,'0')||E'\\u'||lpad(to_hex(56320+(code&1023)),4,'0'); END IF;
  ELSE result:=result||character; END IF;
 END LOOP;
 RETURN result||'"';
END
""".strip()


def mapping_body(definitions):
    declaration = {"$ref": "#/$defs/ProjectModelPublication"}
    predicate = _shape(declaration, "item", definitions)
    encoded = _encode(declaration, "item", definitions)
    return f"""
DECLARE item jsonb; result text := '['; rendered text; count integer := 0;
BEGIN
 IF jsonb_typeof(value) IS DISTINCT FROM 'array' OR octet_length(value::text)>2097152
 THEN RAISE EXCEPTION 'model_consumer_bounds' USING ERRCODE='23514'; END IF;
 IF jsonb_array_length(value)>256 THEN RAISE EXCEPTION 'model_consumer_bounds' USING ERRCODE='23514'; END IF;
 FOR item IN SELECT member FROM jsonb_array_elements(value) entry(member) LOOP
  IF ({predicate}) IS NOT TRUE THEN RAISE EXCEPTION 'model_consumer_declaration' USING ERRCODE='23514'; END IF;
  rendered := {encoded};
  IF rendered IS NULL OR octet_length(rendered)>65536 THEN RAISE EXCEPTION 'model_consumer_bounds' USING ERRCODE='23514'; END IF;
  result := result || CASE WHEN count=0 THEN '' ELSE ',' END || rendered;
  count := count+1;
  IF octet_length(result)>2097151 THEN RAISE EXCEPTION 'model_consumer_bounds' USING ERRCODE='23514'; END IF;
 END LOOP;
 RETURN convert_to(result||']','UTF8');
END
""".strip()


@dataclass(frozen=True)
class Function:
    name: str
    arguments: tuple
    result: str
    body: str
    definer: bool = False
    volatility: str = "v"
    strict: bool = False
    parallel: str = "u"


def snapshot_body(binding):
    inputs = _inputs()
    definitions = inputs["schemas/domain.schema.json"]["$defs"]
    agent_schema = _authored_shape(definitions["AgentSettings"], definitions)
    agent_schema["properties"]["helpers"] = {"const": []}
    agent_schema["properties"]["scorer_selection"] = {"type": "null"}
    access = inputs["human-access.json"]
    load_schema, ack_schema = _gateway_shapes()
    declaration_schema = _resolve(definitions["ProjectModelPublication"], definitions)
    declaration_schema["properties"].pop("publication_id")
    declaration_schema["required"].remove("publication_id")
    replacements = {
        "@OWNER@": _literal(binding["owner_role"]),
        "@RUNTIME@": _literal(binding["runtime_role"]),
        "@DATABASE@": _literal(binding["database_name"]),
        "@BUILTINS@": _json({r["role_id"]: r for r in access["builtin_roles"]}),
        "@PERMISSIONS@": _json({r["key"]: r for r in access["permissions"]}),
        "@PROFILES@": _json(
            {r["profile_id"]: r for r in inputs["agent-templates.json"]["profiles"]}
        ),
        "@POLICY_SHA@": _literal(
            hashlib.sha256(canonical_json(inputs["mandatory-duty-policy.json"])).hexdigest()
        ),
        "@WHITESPACE@": _literal("".join(chr(i) for i in range(0x110000) if chr(i).isspace())),
        "@AGENT_SHAPE@": _shape(agent_schema, "definition.settings", definitions),
        "@AGENT_BYTES@": _encode(agent_schema, "definition.settings", definitions),
        "@SELECTION_SHAPE@": _shape({"$ref": "#/$defs/ModelSelection"}, "selection", definitions),
        "@MODEL_SHAPE@": _shape(
            {"$ref": "#/$defs/ProjectModelSettings"}, "model.settings", definitions
        ),
        "@MODEL_BYTES@": _model_bytes(definitions),
        "@PINS_SHAPE@": _shape(
            {"$ref": "#/$defs/ProjectModelDraftSourcePins"}, "model.source_pins", definitions
        ),
        "@CONNECTION_SHAPE@": _shape(
            {"$ref": "#/$defs/ModelConnectionSettings"}, "connection.settings", definitions
        ),
        "@CONNECTION_BYTES@": _encode(
            {"$ref": "#/$defs/ModelConnectionSettings"}, "connection.settings", definitions
        ),
        "@DECLARATION_SHAPE@": _shape(
            {"$ref": "#/$defs/ProjectModelPublication"}, "declaration", definitions
        ),
        "@DECLARATION_ID_BYTES@": _encode(declaration_schema, "declaration", definitions),
        "@LOAD_SHAPE@": _shape(load_schema, "load.record", definitions),
        "@LOAD_BYTES@": _encode(load_schema, "load.record", definitions),
        "@ACK_SHAPE@": _shape(ack_schema, "ack.record", definitions),
        "@ACK_BYTES@": _encode(ack_schema, "ack.record", definitions),
        "@APPROVAL_SHAPE@": _shape(
            {"$ref": "#/$defs/ModelConfigurationDraftApprovals"}, "approval", definitions
        ),
        "@APPROVAL_BYTES@": _encode(
            {"$ref": "#/$defs/ModelConfigurationDraftApprovals"}, "approval", definitions
        ),
    }
    body = SNAPSHOT_BODY.replace("@RETAINED@", RETAINED_BODY)
    for token, value in replacements.items():
        body = body.replace(token, value)
    if re.search(r"@[A-Z_]+@", body):
        raise ValueError("Unresolved model consumer SQL token")
    return body.strip()


SNAPSHOT_BODY = r"""
DECLARE
 original aep.agent_invocation_originals%ROWTYPE; head aep.agent_invocation_heads%ROWTYPE;
 session_row record; project_record jsonb; idle_at timestamptz; expires timestamptz;
 human jsonb; now_at timestamptz; tenant_revision bigint; selected jsonb; definition record;
 policy aep.duty_policy_originals%ROWTYPE; assignment aep.duty_assignment_originals%ROWTYPE;
 role_assignment record; role jsonb; allowed text[]:=ARRAY[]::text[];
 builtins jsonb:=@BUILTINS@; permissions jsonb:=@PERMISSIONS@; profiles jsonb:=@PROFILES@;
 profile jsonb; role_name text; purpose text; selection jsonb; source text; provenance jsonb;
 slots jsonb:='[]'::jsonb; defaults aep.project_agent_default_revisions%ROWTYPE;
 default_member aep.project_agent_default_members%ROWTYPE; defaults_record jsonb; consult boolean:=false;
 discovery jsonb; current_discovery jsonb; discovered jsonb; lock_key text; row_id text;
 model_head aep.project_model_configurations%ROWTYPE; model aep.project_model_revisions%ROWTYPE;
 connection_head aep.model_connections%ROWTYPE; connection aep.model_connection_revisions%ROWTYPE;
 association aep.model_gateway_load_heads%ROWTYPE; associations jsonb;
 publication_head aep.configuration_publication_heads%ROWTYPE;
 publication_import aep.configuration_publication_imports%ROWTYPE;
 activation aep.configuration_publication_activations%ROWTYPE;
 imported jsonb; activated jsonb; originals jsonb; payload jsonb; payload_bytes bytea;
 declaration jsonb; declarations jsonb; recovery text;
 designation aep.model_gateway_designations%ROWTYPE; registration aep.lifecycle_registrations%ROWTYPE;
 boot aep.model_gateway_boots%ROWTYPE; history aep.model_gateway_boot_history%ROWTYPE;
 load aep.model_gateway_loads%ROWTYPE; ack aep.model_gateway_acknowledgements%ROWTYPE;
 publication jsonb; mappings jsonb; qualification aep.project_model_qualifications%ROWTYPE;
 q jsonb; approval jsonb; transcript jsonb; active jsonb; code text; result jsonb; sentinel text;
BEGIN
 IF current_user<>@OWNER@::name OR session_user<>@RUNTIME@::name OR current_database()<>@DATABASE@
  OR length(p_tenant) NOT BETWEEN 1 AND 512 OR length(p_project) NOT BETWEEN 1 AND 512
  OR length(p_invocation) NOT BETWEEN 1 AND 512 OR p_original !~ '^[a-f0-9]{64}$'
  OR p_tenant IS DISTINCT FROM nullif(current_setting('aep.tenant_id',true),'')
  OR p_project IS DISTINCT FROM nullif(current_setting('aep.project_id',true),'')
  OR pg_current_xact_id_if_assigned() IS NULL OR p_acquire IS NULL
 THEN RAISE EXCEPTION 'model_consumer_identity' USING ERRCODE='42501'; END IF;
 SELECT * INTO STRICT original FROM aep.agent_invocation_originals
  WHERE tenant_id=p_tenant AND application_project_id=p_project AND invocation_id=p_invocation;
 human:=original.record->'human';
 IF original.original_sha256 IS DISTINCT FROM p_original
  OR original.record IS DISTINCT FROM convert_from(original.original_bytes,'UTF8')::jsonb
  OR human->>'principal_id' IS DISTINCT FROM nullif(current_setting('aep.principal_id',true),'')
 THEN RAISE EXCEPTION 'model_consumer_original' USING ERRCODE='23514'; END IF;
 IF p_acquire THEN
  PERFORM FROM aep.tenants WHERE tenant_id=p_tenant FOR SHARE;
  PERFORM FROM aep.sessions WHERE tenant_id=p_tenant AND session_hash=human->>'session_hash' FOR SHARE;
  PERFORM FROM aep.identity_providers WHERE tenant_id=p_tenant AND identity_provider_id=human->>'identity_provider_id' FOR SHARE;
  PERFORM FROM aep.principals WHERE tenant_id=p_tenant AND principal_id=human->>'principal_id' FOR SHARE;
  PERFORM FROM aep.access_projects WHERE tenant_id=p_tenant AND application_project_id=p_project FOR SHARE;
 END IF;
 SELECT s.*,p.authorization_revision,p.access_state,p.identity_provider_id AS principal_provider,
  p.issuer,i.connection->>'issuer' AS provider_issuer,i.state AS provider_state,i.revision AS current_provider_revision
 INTO STRICT session_row FROM aep.sessions s JOIN aep.principals p USING(tenant_id,principal_id)
 JOIN aep.identity_providers i ON i.tenant_id=s.tenant_id AND i.identity_provider_id=s.identity_provider_id
 WHERE s.tenant_id=p_tenant AND s.session_hash=human->>'session_hash';
 SELECT idle_expires_at INTO STRICT idle_at FROM aep.session_activity WHERE tenant_id=p_tenant AND session_hash=human->>'session_hash';
 SELECT authorization_revision INTO STRICT tenant_revision FROM aep.tenants WHERE tenant_id=p_tenant;
 SELECT record INTO STRICT project_record FROM aep.access_projects WHERE tenant_id=p_tenant AND application_project_id=p_project;
 expires:=least(original.expires_at,session_row.expires_at,idle_at);
 IF (NOT session_row.revoked AND session_row.access_state='active' AND session_row.provider_state='active'
  AND session_row.principal_id=human->>'principal_id'
  AND session_row.identity_provider_id=human->>'identity_provider_id'
  AND session_row.principal_provider=session_row.identity_provider_id AND session_row.issuer=session_row.provider_issuer
  AND to_jsonb(session_row.provider_revision)=human->'provider_revision'
  AND session_row.current_provider_revision=session_row.provider_revision
  AND to_jsonb(session_row.authorization_revision)=human->'principal_authorization_revision'
  AND to_jsonb(tenant_revision)=human->'tenant_authorization_revision'
  AND project_record->'authorization_revision'=human->'project_authorization_revision'
  AND project_record->>'status'<>'suspended'
  AND session_row.authentication_metadata->>'recovery_generation'=human->>'recovery_generation'
  AND session_row.authentication_metadata->'authorization_revision'<=human->'principal_authorization_revision'
  AND session_row.expires_at=(human->>'original_session_expires_at')::timestamptz
  AND session_row.validated_at=(human->>'identity_validated_at')::timestamptz
  AND idle_at<=session_row.expires_at AND expires>clock_timestamp()) IS NOT TRUE
 THEN RAISE EXCEPTION 'model_consumer_human' USING ERRCODE='42501'; END IF;
 FOR role_assignment IN SELECT a.role_id,a.application_project_id FROM aep.role_assignments a
  JOIN aep.group_memberships m USING(tenant_id,group_id) JOIN aep.groups g USING(tenant_id,group_id)
  WHERE a.tenant_id=p_tenant AND m.user_id=human->>'principal_id'
  AND (g.application_project_id IS NULL OR g.application_project_id=a.application_project_id)
 LOOP
  role:=builtins->role_assignment.role_id;
  IF role IS NULL THEN
   SELECT record INTO role FROM aep.custom_access_roles WHERE tenant_id=p_tenant AND role_id=role_assignment.role_id AND NOT deleted;
   IF NOT FOUND THEN CONTINUE; END IF;
   IF (jsonb_typeof(role)='object' AND role ?& ARRAY['tenant_id','role_id','name','kind','scope','permissions','revision']
    AND role-ARRAY['tenant_id','role_id','name','kind','scope','permissions','revision']='{}'::jsonb
    AND role->>'kind'='custom' AND role->>'tenant_id'=p_tenant AND role->>'role_id'=role_assignment.role_id
    AND jsonb_typeof(role->'tenant_id')='string' AND jsonb_typeof(role->'role_id')='string' AND length(role->>'role_id') BETWEEN 1 AND 512
    AND role->>'scope' IN ('tenant','project') AND jsonb_typeof(role->'name')='string'
    AND length(role->>'name') BETWEEN 1 AND 512 AND length(translate(role->>'name',@WHITESPACE@,''))>0
    AND jsonb_typeof(role->'revision')='number' AND role->>'revision' ~ '^[1-9][0-9]*$'
    AND (role->>'revision')::numeric<=9007199254740991
    AND jsonb_typeof(role->'permissions')='array' AND jsonb_array_length(role->'permissions')<=44
    AND (SELECT count(*)=count(DISTINCT value) FROM jsonb_array_elements(role->'permissions'))
    AND NOT EXISTS(SELECT FROM jsonb_array_elements(role->'permissions') item(value)
     WHERE jsonb_typeof(value)<>'string' OR NOT permissions?(value#>>'{}')
     OR permissions->(value#>>'{}')->'custom_assignable' IS DISTINCT FROM 'true'::jsonb
     OR permissions->(value#>>'{}')->>'scope' IS DISTINCT FROM role->>'scope')) IS NOT TRUE
   THEN RAISE EXCEPTION 'model_consumer_role' USING ERRCODE='42501'; END IF;
  END IF;
  IF role->>'scope'='project' AND role_assignment.application_project_id=p_project
   THEN allowed:=allowed||ARRAY(SELECT jsonb_array_elements_text(role->'permissions')); END IF;
 END LOOP;
 IF NOT allowed @> ARRAY['project.agents.read','project.agents.manage','project.models.read']
 THEN RAISE EXCEPTION 'model_consumer_permission' USING ERRCODE='42501'; END IF;
 IF p_acquire THEN
  FOR selected IN SELECT value FROM jsonb_each(original.record) WHERE key IN ('root','reviewer','verifier') ORDER BY convert_to(value->>'agent_definition_id','UTF8') LOOP
   PERFORM FROM aep.agent_definition_heads WHERE tenant_id=p_tenant AND application_project_id=p_project AND agent_definition_id=selected->>'agent_definition_id' FOR SHARE;
  END LOOP;
  PERFORM pg_advisory_xact_lock_shared(hashtextextended('["mandatory-duty-policy",'||to_jsonb(p_tenant)::text||','||to_jsonb(p_project)::text||',"mandatory-duty-assignment-v1"]',0));
  PERFORM FROM aep.duty_policy_heads WHERE tenant_id=p_tenant AND application_project_id=p_project FOR SHARE;
  PERFORM pg_advisory_xact_lock_shared(hashtextextended('["mandatory-duty-assignment",'||to_jsonb(p_tenant)::text||','||to_jsonb(p_project)::text||','||(original.record->'root'->'agent_definition_id')::text||']',0));
  PERFORM FROM aep.duty_assignment_heads WHERE tenant_id=p_tenant AND application_project_id=p_project AND root_agent_definition_id=original.canonical_target FOR SHARE;
 END IF;
 SELECT o.* INTO STRICT policy FROM aep.duty_policy_heads h JOIN aep.duty_policy_originals o USING(tenant_id,application_project_id,publication_id,head_revision)
 WHERE h.tenant_id=p_tenant AND h.application_project_id=p_project AND h.publication_id=original.record->>'policy_publication_id' AND h.state='published' AND h.head_revision=1;
 SELECT o.* INTO STRICT assignment FROM aep.duty_assignment_heads h JOIN aep.duty_assignment_originals o USING(tenant_id,application_project_id,root_agent_definition_id,assignment_id,assignment_revision)
 WHERE h.tenant_id=p_tenant AND h.application_project_id=p_project AND h.root_agent_definition_id=original.canonical_target AND h.assignment_id=original.assignment_id AND h.assignment_revision=original.assignment_revision;
 IF policy.original_sha256 IS DISTINCT FROM encode(sha256(policy.original_bytes),'hex')
  OR policy.record IS DISTINCT FROM convert_from(policy.original_bytes,'UTF8')::jsonb
  OR policy.original_sha256 IS DISTINCT FROM original.record->>'policy_original_sha256'
  OR policy.policy_sha256 IS DISTINCT FROM @POLICY_SHA@
  OR policy.policy_sha256 IS DISTINCT FROM encode(sha256(policy.policy_bytes),'hex')
  OR assignment.original_sha256 IS DISTINCT FROM encode(sha256(assignment.original_bytes),'hex')
  OR assignment.record IS DISTINCT FROM convert_from(assignment.original_bytes,'UTF8')::jsonb
  OR assignment.original_sha256 IS DISTINCT FROM original.record->>'assignment_original_sha256'
  OR assignment.record->>'policy_original_sha256' IS DISTINCT FROM policy.original_sha256
  OR assignment.record->'receipt'->>'policy_publication_id' IS DISTINCT FROM policy.publication_id
  OR assignment.record->>'recovery_generation' IS DISTINCT FROM human->>'recovery_generation'
  OR assignment.record->'receipt'->'root'->>'author_principal_id'=assignment.record->'receipt'->>'publisher_principal_id'
 THEN RAISE EXCEPTION 'model_consumer_predecessor' USING ERRCODE='23514'; END IF;
 FOREACH role_name IN ARRAY ARRAY['root','reviewer','verifier'] LOOP
  selected:=original.record->role_name;
  SELECT d.*,h.revision AS current_revision,h.state,p.access_state INTO STRICT definition FROM aep.agent_definition_heads h
   JOIN aep.agent_definitions d ON d.tenant_id=h.tenant_id AND d.application_project_id=h.application_project_id AND d.agent_definition_id=h.agent_definition_id AND d.revision=(selected->>'revision')::bigint
   JOIN aep.principals p ON p.tenant_id=d.tenant_id AND p.principal_id=d.created_by
   WHERE h.tenant_id=p_tenant AND h.application_project_id=p_project AND h.agent_definition_id=selected->>'agent_definition_id';
  IF (definition.revision=definition.current_revision AND definition.state<>'disabled' AND definition.access_state='active'
   AND definition.candidate_digest=selected->>'candidate_digest' AND definition.created_by=selected->>'author_principal_id'
   AND assignment.record->'receipt'->role_name=selected
   AND @AGENT_SHAPE@ AND encode(sha256(convert_to(@AGENT_BYTES@,'UTF8')),'hex')=definition.candidate_digest
   AND length(translate(definition.settings->>'name',@WHITESPACE@,''))>0
   AND length(translate(definition.settings->>'instructions',@WHITESPACE@,''))>0) IS NOT TRUE
  THEN RAISE EXCEPTION 'model_consumer_definition' USING ERRCODE='23514'; END IF;
  IF role_name<>'root' AND selected->>'author_principal_id'=original.record->'root'->>'author_principal_id'
   THEN RAISE EXCEPTION 'model_consumer_author_separation' USING ERRCODE='23514'; END IF;
  profile:=definition.settings->'profile';
  IF profile<>'null'::jsonb AND (profiles->(profile->>'profile_id')->'revision'=profile->'revision'
   AND profiles->(profile->>'profile_id')->'digest'=profile->'digest'
   AND profiles->(profile->>'profile_id')->'template_id'=definition.settings->'template_id'
   AND profiles->(profile->>'profile_id')->'output_contract_id'=definition.settings->'output_contract_id') IS NOT TRUE
  THEN RAISE EXCEPTION 'model_consumer_profile' USING ERRCODE='23514'; END IF;
  purpose:=CASE role_name WHEN 'reviewer' THEN 'review' WHEN 'verifier' THEN 'verification' ELSE
   CASE definition.settings->>'template_id' WHEN 'managed-agent' THEN
    CASE profile->>'profile_id' WHEN 'coding' THEN 'code' WHEN 'research' THEN 'investigation' ELSE 'general' END
    WHEN 'support-agent' THEN 'investigation' WHEN 'decision-advisor' THEN 'decision'
    WHEN 'troubleshooter' THEN 'troubleshooting' WHEN 'judge' THEN 'judging' END END;
  selection:=definition.settings->'model_selection'; consult:=consult OR selection='null'::jsonb;
  slots:=slots||jsonb_build_array(jsonb_build_object('slot',role_name,'definition',selected,
   'parent_agent_definition_id',CASE WHEN role_name='root' THEN NULL ELSE original.canonical_target END,
   'purpose',purpose,'selection',selection));
 END LOOP;
 IF consult THEN
  IF p_acquire THEN PERFORM pg_advisory_xact_lock_shared(hashtextextended('["aep.project-agent-defaults.v1", '||aep.model_consumer_ascii_json(p_tenant)||', '||aep.model_consumer_ascii_json(p_project)||']',0)); END IF;
  SELECT r.* INTO defaults FROM aep.project_agent_default_heads h JOIN aep.project_agent_default_revisions r USING(tenant_id,application_project_id,revision)
   WHERE h.tenant_id=p_tenant AND h.application_project_id=p_project;
  IF FOUND THEN
   defaults_record:=convert_from(defaults.record_bytes,'UTF8')::jsonb;
   IF encode(sha256(defaults.record_bytes),'hex') IS DISTINCT FROM defaults.record_sha256
    OR convert_to(aep.project_default_canonical_record(defaults_record),'UTF8') IS DISTINCT FROM defaults.record_bytes
    OR defaults_record->>'tenant_id' IS DISTINCT FROM p_tenant OR defaults_record->>'application_project_id' IS DISTINCT FROM p_project
    OR defaults_record->'revision' IS DISTINCT FROM to_jsonb(defaults.revision)
    THEN RAISE EXCEPTION 'model_consumer_defaults' USING ERRCODE='23514'; END IF;
  END IF;
 END IF;
 result:='[]'::jsonb;
 FOR selected IN SELECT value FROM jsonb_array_elements(slots) LOOP
  purpose:=selected->>'purpose'; selection:=selected->'selection'; source:='configured';
  provenance:=jsonb_build_object('state','unconsulted','purpose',purpose,'revision',NULL,'record_sha256',NULL,'member',NULL);
  IF selection='null'::jsonb THEN
   source:='purpose_default'; selection:=NULL;
   provenance:=jsonb_set(provenance,'{state}','"absent"'::jsonb);
   IF defaults_record IS NOT NULL THEN
    SELECT dm.* INTO STRICT default_member FROM aep.project_agent_default_members dm WHERE dm.tenant_id=p_tenant AND dm.application_project_id=p_project AND dm.revision=defaults.revision AND dm.purpose=selected->>'purpose';
    selection:=default_member.selection;
    IF coalesce(selection,'null'::jsonb) IS DISTINCT FROM defaults_record->'purpose_defaults'->purpose
     THEN RAISE EXCEPTION 'model_consumer_default_member' USING ERRCODE='23514'; END IF;
    IF selection IS NOT NULL AND NOT EXISTS(SELECT FROM aep.project_model_revisions WHERE tenant_id=p_tenant AND application_project_id=p_project AND configuration_id=default_member.configuration_id AND revision=default_member.configuration_revision AND candidate_digest=default_member.candidate_digest AND settings->>'purpose'=purpose)
     THEN RAISE EXCEPTION 'model_consumer_default_pin' USING ERRCODE='23514'; END IF;
    provenance:=jsonb_build_object('state','present','purpose',purpose,'revision',defaults.revision,'record_sha256',defaults.record_sha256,
     'member',jsonb_build_object('purpose',purpose,'selection',selection,'configuration_id',default_member.configuration_id,'configuration_revision',default_member.configuration_revision,'candidate_digest',default_member.candidate_digest));
   END IF;
   IF selection IS NULL OR selection='null'::jsonb THEN
    IF selected->>'slot'='root' THEN RAISE EXCEPTION 'model_consumer_root_selection' USING ERRCODE='23514'; END IF;
    selection:=result->0->'selection'; source:='parent';
   END IF;
  END IF;
  IF (@SELECTION_SHAPE@ AND octet_length(selection::text)<=65536) IS NOT TRUE THEN RAISE EXCEPTION 'model_consumer_selection' USING ERRCODE='23514'; END IF;
  result:=result||jsonb_build_array(selected||jsonb_build_object('selection',selection,'selection_source',source,'default_provenance',provenance));
 END LOOP;
 slots:=result;
 IF p_acquire THEN PERFORM FROM aep.agent_invocation_heads WHERE tenant_id=p_tenant AND application_project_id=p_project AND invocation_id=p_invocation FOR UPDATE; END IF;
 SELECT * INTO STRICT head FROM aep.agent_invocation_heads WHERE tenant_id=p_tenant AND application_project_id=p_project AND invocation_id=p_invocation;
 IF (head.state='pending' AND head.revision=1 AND head.cancellation_generation=0 AND head.result_version_id IS NULL AND head.result_version_sha256 IS NULL AND head.original_sha256=p_original) IS NOT TRUE
  THEN RAISE EXCEPTION 'model_consumer_pending' USING ERRCODE='23514'; END IF;
 -- Discover every later lock key without locking, then rederive after all locks.
 FOR pass IN 1..2 LOOP
  SELECT coalesce(jsonb_agg(jsonb_build_object('configuration',wanted.id,'head',to_jsonb(h),'model',to_jsonb(m),
   'connections',(SELECT coalesce(jsonb_agg(to_jsonb(c)),'[]'::jsonb) FROM aep.model_connections c WHERE c.tenant_id=p_tenant AND c.owner_key=p_project AND c.connection_id=m.connection_id),
   'associations',(SELECT coalesce(jsonb_agg(to_jsonb(g) ORDER BY convert_to(g.deployment_id,'UTF8')),'[]'::jsonb) FROM aep.model_gateway_load_heads g WHERE g.tenant_id=p_tenant AND g.application_project_id=p_project AND g.configuration_id=wanted.id AND g.environment_id=h.environment_id AND g.configuration_revision=h.active_revision AND g.active_load_id IS NOT NULL)) ORDER BY convert_to(wanted.id,'UTF8')),'[]'::jsonb)
   INTO current_discovery FROM (SELECT DISTINCT value->'selection'->>'configuration_id' AS id FROM jsonb_array_elements(slots)) wanted
   LEFT JOIN aep.project_model_configurations h ON h.tenant_id=p_tenant AND h.application_project_id=p_project AND h.configuration_id=wanted.id
   LEFT JOIN aep.project_model_revisions m ON m.tenant_id=h.tenant_id AND m.application_project_id=h.application_project_id AND m.configuration_id=h.configuration_id AND m.revision=h.active_revision;
  IF pass=2 THEN
   IF current_discovery IS DISTINCT FROM discovery THEN RAISE EXCEPTION 'model_consumer_discovery_changed' USING ERRCODE='40001'; END IF;
   EXIT;
  END IF;
  discovery:=current_discovery;
  IF NOT p_acquire THEN EXIT; END IF;
  FOR discovered IN SELECT jsonb_build_object('deployment_id',x.deployment,'environment_id',x.environment) FROM (SELECT DISTINCT a.value->>'deployment_id' AS deployment,a.value->>'environment_id' AS environment FROM jsonb_array_elements(discovery) d(value) CROSS JOIN LATERAL jsonb_array_elements(d.value->'associations') a(value)) x ORDER BY convert_to(x.deployment,'UTF8'),convert_to(x.environment,'UTF8') LOOP
   lock_key:='["aep.lifecycle",'||(discovered->'deployment_id')::text||','||(discovered->'environment_id')::text||']';
   PERFORM pg_advisory_xact_lock(hashtextextended(lock_key,0));
  END LOOP;
  FOR discovered IN SELECT jsonb_build_object('deployment',x.deployment,'environment',x.environment) FROM (SELECT DISTINCT a.value->>'deployment_id' AS deployment,a.value->>'environment_id' AS environment FROM jsonb_array_elements(discovery) d(value) CROSS JOIN LATERAL jsonb_array_elements(d.value->'associations') a(value)) x ORDER BY convert_to(x.deployment,'UTF8'),convert_to(x.environment,'UTF8') LOOP
   PERFORM FROM aep.model_gateway_designations WHERE deployment_id=discovered->>'deployment' AND environment_id=discovered->>'environment' FOR UPDATE;
   PERFORM FROM aep.lifecycle_registrations WHERE registration_id=(SELECT registration_id FROM aep.model_gateway_designations WHERE deployment_id=discovered->>'deployment' AND environment_id=discovered->>'environment') FOR UPDATE;
   PERFORM FROM aep.model_gateway_boots WHERE deployment_id=discovered->>'deployment' AND environment_id=discovered->>'environment' FOR UPDATE;
  END LOOP;
  FOR row_id IN SELECT x.id FROM (SELECT DISTINCT value->'model'->>'connection_id' AS id FROM jsonb_array_elements(discovery) WHERE value->'model'->>'connection_id' IS NOT NULL) x ORDER BY convert_to(x.id,'UTF8') LOOP
   PERFORM FROM aep.model_connections WHERE tenant_id=p_tenant AND owner_key=p_project AND connection_id=row_id FOR SHARE;
  END LOOP;
  FOR row_id IN SELECT value->>'configuration' FROM jsonb_array_elements(discovery) ORDER BY convert_to(value->>'configuration','UTF8') LOOP
   PERFORM FROM aep.project_model_configurations WHERE tenant_id=p_tenant AND application_project_id=p_project AND configuration_id=row_id FOR UPDATE;
  END LOOP;
 END LOOP;
 -- Retained sources are projected only after their common lock set is fixed.
 result:='[]'::jsonb;
 FOR selected IN SELECT value FROM jsonb_array_elements(slots) LOOP
  code:=NULL; active:=NULL;
  SELECT * INTO model_head FROM aep.project_model_configurations WHERE tenant_id=p_tenant AND application_project_id=p_project AND configuration_id=selected->'selection'->>'configuration_id';
  IF NOT FOUND THEN code:='model_missing';
  ELSIF model_head.state IN ('disabled','revoked') THEN code:='model_disabled';
  ELSIF model_head.active_revision IS NULL THEN code:='no_active_revision';
  ELSE
   SELECT * INTO STRICT model FROM aep.project_model_revisions WHERE tenant_id=p_tenant AND application_project_id=p_project AND configuration_id=model_head.configuration_id AND revision=model_head.active_revision;
   IF (@MODEL_SHAPE@ AND @PINS_SHAPE@ AND encode(sha256(convert_to(@MODEL_BYTES@,'UTF8')),'hex')=model.candidate_digest) IS NOT TRUE
    THEN RAISE EXCEPTION 'model_consumer_model' USING ERRCODE='23514'; END IF;
   IF model.requires_credentials_manage OR model_head.credential_generation IS NOT NULL OR model.settings->'connection_grant_id'<>'null'::jsonb THEN code:='profile_unsupported'; END IF;
  END IF;
  IF code IS NULL THEN
   SELECT * INTO connection_head FROM aep.model_connections WHERE tenant_id=p_tenant AND owner_key=p_project AND connection_id=model.connection_id;
   IF NOT FOUND OR connection_head.state IN ('disabled','revoked') OR connection_head.revision<>model.connection_revision OR connection_head.credential_generation IS NOT NULL THEN code:='connection_unavailable';
   ELSE
    SELECT * INTO STRICT connection FROM aep.model_connection_revisions WHERE tenant_id=p_tenant AND owner_key=p_project AND connection_id=model.connection_id AND revision=model.connection_revision;
    IF (@CONNECTION_SHAPE@ AND encode(sha256(convert_to(@CONNECTION_BYTES@,'UTF8')),'hex')=connection.candidate_digest
     AND connection.settings->>'environment_id'=model_head.environment_id AND connection.settings->'provider_profile_id'=model.settings->'provider_profile_id'
     AND model.settings->>'connection_id'=connection.connection_id AND model.source_pins->'connection_revision'=to_jsonb(connection.revision)) IS NOT TRUE
    THEN RAISE EXCEPTION 'model_consumer_connection' USING ERRCODE='23514'; END IF;
    IF connection.settings->'provider_metadata'->>'kind'<>'self_hosted' THEN code:='profile_unsupported'; END IF;
   END IF;
  END IF;
  @RETAINED@
  IF code IS NOT NULL THEN active:=jsonb_build_object('state','unavailable','code',code); END IF;
  result:=result||jsonb_build_array(selected||jsonb_build_object('active',active));
 END LOOP;
 now_at:=clock_timestamp();
 IF expires<=now_at THEN RAISE EXCEPTION 'model_consumer_expired' USING ERRCODE='23514'; END IF;
 result:=jsonb_build_object('schema_version',1,'kind','activation_model_access_inputs','tenant_id',p_tenant,'application_project_id',p_project,'invocation_id',p_invocation,
  'invocation_original_sha256',p_original,'invocation_bytes_sha256',encode(sha256(original.original_bytes),'hex'),
  'server_contract_identity_sha256',original.record->>'server_contract_identity_sha256','invocation_head_revision',head.revision,
  'cancellation_generation',head.cancellation_generation,'backend_pid',pg_backend_pid(),'transaction_id',pg_current_xact_id_if_assigned()::text,
  'human',human,'idle_expires_at',to_char(idle_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),
  'expires_at',to_char(expires AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),'slots',result);
 IF octet_length(result::text)>2093056 THEN RAISE EXCEPTION 'model_consumer_bounds' USING ERRCODE='23514'; END IF;
 sentinel:='["model-consumer-access-v1",'||to_jsonb(p_tenant)::text||','||to_jsonb(p_project)::text||','||to_jsonb(p_invocation)::text||','||to_jsonb(p_original)::text||']';
 IF p_acquire THEN PERFORM pg_advisory_xact_lock(hashtextextended(sentinel,0)); END IF;
 RETURN result;
END
"""

RETAINED_BODY = r"""
  IF code IS NULL THEN
   SELECT jsonb_agg(to_jsonb(g)) INTO associations FROM aep.model_gateway_load_heads g WHERE tenant_id=p_tenant AND application_project_id=p_project AND configuration_id=model_head.configuration_id AND environment_id=model_head.environment_id AND configuration_revision=model_head.active_revision AND active_load_id IS NOT NULL;
   IF associations IS NULL THEN code:='publication_unavailable';
   ELSIF jsonb_array_length(associations)<>1 THEN RAISE EXCEPTION 'model_consumer_ambiguous' USING ERRCODE='23514';
   ELSE
    SELECT * INTO STRICT association FROM aep.model_gateway_load_heads WHERE deployment_id=associations->0->>'deployment_id' AND environment_id=model_head.environment_id AND tenant_id=p_tenant AND application_project_id=p_project AND configuration_id=model_head.configuration_id;
    SELECT * INTO publication_head FROM aep.configuration_publication_heads WHERE deployment_id=association.deployment_id AND environment_id=association.environment_id;
    IF NOT FOUND OR publication_head.active_generation IS NULL THEN code:='publication_unavailable';
    ELSE
     SELECT recovery_generation INTO STRICT recovery FROM aep.local_platforms WHERE deployment_id=association.deployment_id AND environment_id=association.environment_id;
     SELECT * INTO STRICT publication_import FROM aep.configuration_publication_imports WHERE deployment_id=association.deployment_id AND environment_id=association.environment_id AND generation=publication_head.active_generation;
     SELECT * INTO STRICT activation FROM aep.configuration_publication_activations WHERE deployment_id=association.deployment_id AND environment_id=association.environment_id AND generation=publication_head.active_generation;
     IF publication_import.record_sha256 IS DISTINCT FROM encode(sha256(publication_import.record),'hex')
      OR publication_import.original_inputs_sha256 IS DISTINCT FROM encode(sha256(publication_import.original_inputs),'hex')
      OR activation.record_sha256 IS DISTINCT FROM encode(sha256(activation.record),'hex')
      OR octet_length(publication_import.original_inputs)>33554432
      THEN RAISE EXCEPTION 'model_consumer_publication_original' USING ERRCODE='23514'; END IF;
     IF NOT (convert_from(publication_import.record,'UTF8') IS JSON OBJECT WITH UNIQUE KEYS)
      OR NOT (convert_from(activation.record,'UTF8') IS JSON OBJECT WITH UNIQUE KEYS)
      OR NOT (convert_from(publication_import.original_inputs,'UTF8') IS JSON OBJECT WITH UNIQUE KEYS)
      THEN RAISE EXCEPTION 'model_consumer_publication_json' USING ERRCODE='23514'; END IF;
     imported:=convert_from(publication_import.record,'UTF8')::jsonb;
     activated:=convert_from(activation.record,'UTF8')::jsonb;
     originals:=convert_from(publication_import.original_inputs,'UTF8')::jsonb;
     IF length(originals->'bytes'->>'raw_payload') NOT BETWEEN 1 AND 1398104
      THEN RAISE EXCEPTION 'model_consumer_payload_bounds' USING ERRCODE='23514'; END IF;
     payload_bytes:=decode(originals->'bytes'->>'raw_payload','base64');
     IF octet_length(payload_bytes) NOT BETWEEN 1 AND 1048576
      OR replace(encode(payload_bytes,'base64'),E'\n','') IS DISTINCT FROM originals->'bytes'->>'raw_payload'
      THEN RAISE EXCEPTION 'model_consumer_payload_bounds' USING ERRCODE='23514'; END IF;
     IF NOT (convert_from(payload_bytes,'UTF8') IS JSON OBJECT WITH UNIQUE KEYS)
      THEN RAISE EXCEPTION 'model_consumer_payload_json' USING ERRCODE='23514'; END IF;
     payload:=convert_from(payload_bytes,'UTF8')::jsonb;
     IF publication_head.recovery_generation IS DISTINCT FROM recovery
      OR imported->>'recovery_generation' IS DISTINCT FROM recovery
      OR activated->'activation'->>'recovery_generation' IS DISTINCT FROM recovery
      OR imported->>'deployment_id' IS DISTINCT FROM association.deployment_id
      OR imported->>'environment_id' IS DISTINCT FROM association.environment_id
      OR imported->'desired_revision'->'generation' IS DISTINCT FROM to_jsonb(publication_head.active_generation)
      OR imported->'desired_revision'->>'configuration_digest' IS DISTINCT FROM publication_import.configuration_digest
      OR activated->'generation' IS DISTINCT FROM to_jsonb(publication_head.active_generation)
      OR activated->>'publication_id' IS DISTINCT FROM activation.publication_id
      OR activated->>'configuration_digest' IS DISTINCT FROM publication_import.configuration_digest
      OR activated->'activation'->>'release_manifest_digest' IS DISTINCT FROM imported->>'release_manifest_digest'
      THEN RAISE EXCEPTION 'model_consumer_publication_join' USING ERRCODE='23514'; END IF;
     SELECT jsonb_agg(value) INTO declarations FROM jsonb_array_elements(payload->'spec'->'project_model_publications')
      WHERE value->>'tenant_id'=p_tenant AND value->>'application_project_id'=p_project AND value->>'configuration_id'=model_head.configuration_id AND value->>'environment_id'=model_head.environment_id;
     IF declarations IS NULL OR jsonb_array_length(declarations)<>1 THEN RAISE EXCEPTION 'model_consumer_declaration_membership' USING ERRCODE='23514'; END IF;
     declaration:=declarations->0;
     IF (@DECLARATION_SHAPE@ AND declaration->>'publication_id'='pmp:'||encode(sha256(convert_to(@DECLARATION_ID_BYTES@,'UTF8')),'hex')
      AND declaration->'configuration_revision'=to_jsonb(model_head.active_revision)
      AND declaration->>'candidate_digest'=model.candidate_digest AND declaration->'settings'=model.settings AND declaration->'source_pins'=model.source_pins
      AND declaration->>'credential_connection_id'=connection.credential_connection_id) IS NOT TRUE
      THEN RAISE EXCEPTION 'model_consumer_declaration_join' USING ERRCODE='23514'; END IF;
    END IF;
   END IF;
  END IF;
  IF code IS NULL THEN
   SELECT * INTO load FROM aep.model_gateway_loads WHERE load_id=association.active_load_id AND deployment_id=association.deployment_id AND environment_id=association.environment_id;
   IF NOT FOUND THEN code:='gateway_unavailable';
   ELSE
    IF octet_length(load.canonical_bytes)>2097152 OR load.record_sha256 IS DISTINCT FROM encode(sha256(load.canonical_bytes),'hex') OR load.record IS DISTINCT FROM convert_from(load.canonical_bytes,'UTF8')::jsonb
     OR (@LOAD_SHAPE@) IS NOT TRUE OR convert_to(@LOAD_BYTES@,'UTF8') IS DISTINCT FROM load.canonical_bytes
     OR load.record->>'load_id' IS DISTINCT FROM load.load_id OR load.record->'load_generation' IS DISTINCT FROM to_jsonb(load.load_generation)
     OR (load.record->>'issued_at')::timestamptz IS DISTINCT FROM load.issued_at
     THEN RAISE EXCEPTION 'model_consumer_load_original' USING ERRCODE='23514'; END IF;
    publication:=load.record->'publication';
    IF (publication->>'expires_at')::timestamptz IS DISTINCT FROM load.expires_at
     OR EXISTS(SELECT FROM jsonb_array_elements(publication->'mappings') mapping(value)
      WHERE value->'declaration'->>'environment_id' IS DISTINCT FROM publication->>'environment_id'
       OR CASE WHEN value->>'mapping_kind'='new_or_changed'
        THEN (value->>'qualification_valid_until')::timestamptz < (publication->>'expires_at')::timestamptz
        ELSE value->'qualification_valid_until'<>'null'::jsonb OR value->'expected_active_revision'='null'::jsonb END)
     OR (SELECT count(*)<>count(DISTINCT (value->'declaration'->>'tenant_id',value->'declaration'->>'application_project_id',value->'declaration'->>'environment_id',value->'declaration'->>'configuration_id')) FROM jsonb_array_elements(publication->'mappings') mapping(value))
     OR EXISTS(SELECT FROM (SELECT ARRAY[convert_to(value->'declaration'->>'tenant_id','UTF8'),convert_to(value->'declaration'->>'application_project_id','UTF8'),convert_to(value->'declaration'->>'environment_id','UTF8'),convert_to(value->'declaration'->>'configuration_id','UTF8')] AS key,
      lag(ARRAY[convert_to(value->'declaration'->>'tenant_id','UTF8'),convert_to(value->'declaration'->>'application_project_id','UTF8'),convert_to(value->'declaration'->>'environment_id','UTF8'),convert_to(value->'declaration'->>'configuration_id','UTF8')]) OVER(ORDER BY ordinality) AS previous FROM jsonb_array_elements(publication->'mappings') WITH ORDINALITY) ordered WHERE key<=previous)
     THEN RAISE EXCEPTION 'model_consumer_load_mapping_shape' USING ERRCODE='23514'; END IF;
    IF publication->>'deployment_id' IS DISTINCT FROM association.deployment_id OR publication->>'environment_id' IS DISTINCT FROM association.environment_id
     OR publication->>'configuration_digest' IS DISTINCT FROM publication_import.configuration_digest
     OR publication->>'release_manifest_digest' IS DISTINCT FROM imported->>'release_manifest_digest'
     OR publication->>'publication_id' IS DISTINCT FROM activation.publication_id
     OR publication->'desired_generation' IS DISTINCT FROM to_jsonb(publication_head.active_generation)
     OR publication->>'recovery_generation' IS DISTINCT FROM recovery
     THEN RAISE EXCEPTION 'model_consumer_load_join' USING ERRCODE='23514'; END IF;
    SELECT jsonb_agg(value->'declaration') INTO declarations FROM jsonb_array_elements(publication->'mappings')
     WHERE value->'declaration'->>'tenant_id'=p_tenant AND value->'declaration'->>'application_project_id'=p_project AND value->'declaration'->>'configuration_id'=model_head.configuration_id AND value->'declaration'->>'environment_id'=model_head.environment_id;
    IF declarations IS NULL OR jsonb_array_length(declarations)<>1 OR declarations->0 IS DISTINCT FROM declaration
     THEN RAISE EXCEPTION 'model_consumer_mapping_join' USING ERRCODE='23514'; END IF;
    SELECT * INTO designation FROM aep.model_gateway_designations WHERE deployment_id=association.deployment_id AND environment_id=association.environment_id;
    IF NOT FOUND THEN code:='gateway_unavailable';
    ELSE
     SELECT * INTO registration FROM aep.lifecycle_registrations WHERE registration_id=designation.registration_id;
     IF NOT FOUND OR registration.revoked_at IS NOT NULL OR registration.expires_at<=clock_timestamp() OR registration.certificate_not_after<=clock_timestamp() OR registration.certificate_not_before>clock_timestamp() THEN code:='gateway_unavailable';
     ELSE
      SELECT * INTO STRICT boot FROM aep.model_gateway_boots WHERE deployment_id=association.deployment_id AND environment_id=association.environment_id;
      SELECT * INTO STRICT history FROM aep.model_gateway_boot_history WHERE deployment_id=association.deployment_id AND environment_id=association.environment_id AND boot_epoch=boot.boot_epoch;
      IF registration.service_role<>'model-gateway' OR registration.deployment_id<>association.deployment_id OR registration.environment_id<>association.environment_id
       OR registration.registration_id<>boot.registration_id OR designation.revision<>boot.designation_revision
       OR history.registration_id<>boot.registration_id OR history.designation_revision<>boot.designation_revision OR history.boot_id<>boot.boot_id
       OR publication->>'registration_id' IS DISTINCT FROM registration.registration_id OR publication->'registration_revision' IS DISTINCT FROM to_jsonb(registration.revision)
       OR publication->'designation_revision' IS DISTINCT FROM to_jsonb(designation.revision) OR publication->>'boot_id' IS DISTINCT FROM boot.boot_id OR publication->'boot_epoch' IS DISTINCT FROM to_jsonb(boot.boot_epoch)
       OR load.registration_id<>registration.registration_id OR load.designation_revision<>designation.revision OR load.boot_id<>boot.boot_id OR load.boot_epoch<>boot.boot_epoch
       THEN RAISE EXCEPTION 'model_consumer_gateway_join' USING ERRCODE='23514'; END IF;
      IF load.issued_at>clock_timestamp() OR load.expires_at<=clock_timestamp() THEN code:='gateway_unavailable';
      ELSE
       SELECT * INTO ack FROM aep.model_gateway_acknowledgements WHERE load_id=load.load_id;
       IF NOT FOUND THEN code:='gateway_unavailable';
       ELSE
        SELECT jsonb_agg(value->'declaration' ORDER BY ordinality) INTO mappings FROM jsonb_array_elements(publication->'mappings') WITH ORDINALITY;
        IF ack.record_sha256 IS DISTINCT FROM encode(sha256(ack.canonical_bytes),'hex') OR ack.record IS DISTINCT FROM convert_from(ack.canonical_bytes,'UTF8')::jsonb
         OR (@ACK_SHAPE@) IS NOT TRUE OR convert_to(@ACK_BYTES@,'UTF8') IS DISTINCT FROM ack.canonical_bytes
         OR octet_length(ack.canonical_bytes)>4096 OR ack.record->>'load_id' IS DISTINCT FROM load.load_id OR ack.record->'load_generation' IS DISTINCT FROM to_jsonb(load.load_generation)
         OR ack.record->'expected_designation_revision' IS DISTINCT FROM to_jsonb(designation.revision) OR ack.record->'boot_epoch' IS DISTINCT FROM to_jsonb(boot.boot_epoch) OR ack.record->>'boot_id' IS DISTINCT FROM boot.boot_id
         OR ack.record->>'loaded_configuration_digest' IS DISTINCT FROM publication->>'configuration_digest'
         OR ack.record->>'loaded_release_manifest_digest' IS DISTINCT FROM publication->>'release_manifest_digest'
         OR ack.record->>'loaded_runtime_digest' IS DISTINCT FROM publication->>'runtime_digest'
         OR ack.record->>'loaded_mapping_digest' IS DISTINCT FROM encode(sha256(aep.model_consumer_mapping_bytes(mappings)),'hex')
         THEN RAISE EXCEPTION 'model_consumer_acknowledgement' USING ERRCODE='23514'; END IF;
       END IF;
      END IF;
     END IF;
    END IF;
   END IF;
  END IF;
  IF code IS NULL THEN
   SELECT * INTO qualification FROM aep.project_model_qualifications WHERE tenant_id=p_tenant AND application_project_id=p_project AND qualification_id=declaration->>'qualification_record_id' AND configuration_id=model_head.configuration_id AND revision=model_head.active_revision AND deployment_id=association.deployment_id AND environment_id=association.environment_id;
   IF NOT FOUND THEN code:='qualification_unavailable';
   ELSE
    IF NOT (convert_from(qualification.transcript_bytes,'UTF8') IS JSON OBJECT WITH UNIQUE KEYS)
     THEN RAISE EXCEPTION 'model_consumer_transcript_json' USING ERRCODE='23514'; END IF;
    q:=convert_from(qualification.qualification_bytes,'UTF8')::jsonb;
    approval:=convert_from(qualification.approval_bytes,'UTF8')::jsonb;
    transcript:=convert_from(qualification.transcript_bytes,'UTF8')::jsonb;
    IF qualification.qualification_sha256 IS DISTINCT FROM encode(sha256(qualification.qualification_bytes),'hex')
     OR qualification.qualification_sha256 IS DISTINCT FROM declaration->>'qualification_digest'
     OR q->>'status' IS DISTINCT FROM 'succeeded' OR q->>'qualification_id' IS DISTINCT FROM qualification.qualification_id
     OR q->>'operation_id' IS DISTINCT FROM qualification.operation_id OR q->>'deployment_id' IS DISTINCT FROM association.deployment_id OR q->>'environment_id' IS DISTINCT FROM association.environment_id
     OR q->'completion'->>'receipt_sha256' IS DISTINCT FROM qualification.completion_sha256 OR (q->>'valid_until')::timestamptz IS DISTINCT FROM qualification.valid_until
     OR q->'project_revision'->>'tenant_id' IS DISTINCT FROM p_tenant OR q->'project_revision'->>'application_project_id' IS DISTINCT FROM p_project
     OR q->'project_revision'->>'configuration_id' IS DISTINCT FROM model_head.configuration_id OR q->'project_revision'->'revision' IS DISTINCT FROM to_jsonb(model_head.active_revision)
     OR q->'project_revision'->'settings' IS DISTINCT FROM model.settings OR q->'project_revision'->'source_pins' IS DISTINCT FROM model.source_pins
     OR q->'project_revision'->>'candidate_digest' IS DISTINCT FROM model.candidate_digest
     OR q->'connection_revision'->'settings' IS DISTINCT FROM connection.settings OR q->'connection_revision'->>'candidate_digest' IS DISTINCT FROM connection.candidate_digest
     OR q->'connection_revision'->>'credential_connection_id' IS DISTINCT FROM connection.credential_connection_id
     OR q->'selected'->>'auth_profile' IS DISTINCT FROM 'none' OR q->'selected'->'credential_generation' IS DISTINCT FROM 'null'::jsonb
     OR q->'selected'->'connection_grant_id' IS DISTINCT FROM 'null'::jsonb OR q->'selected'->'connection_grant_revision' IS DISTINCT FROM 'null'::jsonb
     OR q->'selected'->'model_profile_digest' IS DISTINCT FROM declaration->'model_profile_digest' OR q->'selected'->'provider_binding_digest' IS DISTINCT FROM declaration->'provider_binding_digest'
     OR q->'selected'->'authentication_profile_id' IS DISTINCT FROM declaration->'authentication_profile_id' OR q->'selected'->'authentication_profile_digest' IS DISTINCT FROM declaration->'authentication_profile_digest'
     OR (@APPROVAL_SHAPE@) IS NOT TRUE OR convert_to(@APPROVAL_BYTES@,'UTF8') IS DISTINCT FROM qualification.approval_bytes
     OR encode(sha256(qualification.approval_bytes),'hex') IS DISTINCT FROM model.source_pins->>'approval_policy_sha256'
     OR approval->'deployment_profile_sha256' IS DISTINCT FROM model.source_pins->'deployment_profile_sha256'
     OR encode(sha256(qualification.transcript_bytes),'hex') IS DISTINCT FROM q->>'executor_transcript_sha256'
     OR encode(sha256(qualification.observation_bytes),'hex') IS DISTINCT FROM q->>'independent_observations_sha256'
     OR transcript->>'request_sha256' IS DISTINCT FROM encode(sha256(qualification.request_bytes),'hex') OR qualification.response_bytes IS NULL
     OR transcript->>'response_sha256' IS DISTINCT FROM encode(sha256(qualification.response_bytes),'hex')
     THEN RAISE EXCEPTION 'model_consumer_qualification' USING ERRCODE='23514'; END IF;
    expires:=least(expires,registration.expires_at,registration.certificate_not_after,load.expires_at);
    active:=jsonb_build_object('state','retained_inputs',
     'configuration',jsonb_build_object('configuration_id',model.configuration_id,'desired_revision',model_head.revision,'active_revision',model.revision,'environment_id',model_head.environment_id,'state',model_head.state,'candidate_digest',model.candidate_digest,'settings',model.settings,'source_pins',model.source_pins,'requires_credentials_manage',false,'credential_generation',NULL),
     'connection',jsonb_build_object('connection_id',connection.connection_id,'owner_scope','project','revision',connection.revision,'active_revision',connection_head.active_revision,'state',connection_head.state,'candidate_digest',connection.candidate_digest,'credential_connection_id',connection.credential_connection_id,'credential_generation',NULL),
     'declaration',declaration,'publication',jsonb_build_object('deployment_id',association.deployment_id,'environment_id',association.environment_id,'active_generation',publication_head.active_generation,'publication_id',activation.publication_id,'configuration_digest',publication_import.configuration_digest,'release_manifest_digest',imported->>'release_manifest_digest','import_record_sha256',publication_import.record_sha256,'original_inputs_sha256',publication_import.original_inputs_sha256,'activation_record_sha256',activation.record_sha256),
     'qualification',jsonb_build_object('qualification_id',qualification.qualification_id,'operation_id',qualification.operation_id,'canonical_bytes',jsonb_build_object('encoding','base64','data',replace(encode(qualification.qualification_bytes,'base64'),E'\n',''),'sha256',qualification.qualification_sha256),'completion_sha256',qualification.completion_sha256,'valid_until',to_char(qualification.valid_until AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),'approval_sha256',encode(sha256(qualification.approval_bytes),'hex'),'request_sha256',encode(sha256(qualification.request_bytes),'hex'),'response_sha256',encode(sha256(qualification.response_bytes),'hex'),'transcript_sha256',encode(sha256(qualification.transcript_bytes),'hex'),'observation_sha256',encode(sha256(qualification.observation_bytes),'hex')),
     'gateway',jsonb_build_object('registration_id',registration.registration_id,'registration_revision',registration.revision,'certificate_sha256',registration.certificate_sha256,
      'certificate_not_before',to_char(registration.certificate_not_before AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),'certificate_not_after',to_char(registration.certificate_not_after AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),'registration_expires_at',to_char(registration.expires_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),
      'designation_revision',designation.revision,'boot_id',boot.boot_id,'boot_epoch',boot.boot_epoch,'load_id',load.load_id,'load_generation',load.load_generation,'load_sha256',load.record_sha256,'issued_at',to_char(load.issued_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),'expires_at',to_char(load.expires_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),'acknowledgement_sha256',ack.record_sha256,'acknowledged_at',to_char(ack.acknowledged_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),'declared_runtime_digest',publication->>'runtime_digest'));
   END IF;
  END IF;
"""


def functions(binding):
    """Exactly five selected signatures, with bodies frozen from packaged inputs."""
    definitions = _inputs()["schemas/domain.schema.json"]["$defs"]
    locators = tuple(
        (name, "text") for name in ("p_tenant", "p_project", "p_invocation", "p_original")
    )
    entry = """
DECLARE snapshot jsonb; observed timestamptz; envelope jsonb;
BEGIN
 @SENTINEL@
 snapshot:=aep.model_consumer_snapshot(p_tenant,p_project,p_invocation,p_original,@ACQUIRE@);
 observed:=clock_timestamp();
 IF (snapshot->>'expires_at')::timestamptz<=observed THEN RAISE EXCEPTION 'model_consumer_expired' USING ERRCODE='23514'; END IF;
 @DIGEST@
 envelope:=jsonb_build_object('schema_version',1,'snapshot',snapshot,'snapshot_sha256',encode(sha256(convert_to(snapshot::text,'UTF8')),'hex'),'observed_at',to_char(observed AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"'));
 IF octet_length(envelope::text)>2097152 THEN RAISE EXCEPTION 'model_consumer_bounds' USING ERRCODE='23514'; END IF;
 RETURN envelope;
END
"""
    held = """
 IF NOT EXISTS(SELECT FROM pg_catalog.pg_locks WHERE locktype='advisory' AND pid=pg_backend_pid() AND granted AND mode='ExclusiveLock' AND objsubid=1
 AND database=(SELECT oid FROM pg_catalog.pg_database WHERE datname=current_database())
 AND classid::bigint=((hashtextextended(@KEY@,0)>>32)&4294967295)
 AND objid::bigint=(hashtextextended(@KEY@,0)&4294967295))
 THEN RAISE EXCEPTION 'model_consumer_sentinel' USING ERRCODE='42501'; END IF;
""".replace(
        "@KEY@",
        "('[\"model-consumer-access-v1\",'||to_jsonb(p_tenant)::text||','||to_jsonb(p_project)::text||','||to_jsonb(p_invocation)::text||','||to_jsonb(p_original)::text||']')",
    )
    acquire = entry.replace("@SENTINEL@", "").replace("@ACQUIRE@", "true").replace("@DIGEST@", "")
    recheck = (
        entry.replace("@SENTINEL@", held)
        .replace("@ACQUIRE@", "false")
        .replace(
            "@DIGEST@",
            "IF p_snapshot IS NULL OR p_snapshot !~ '^[a-f0-9]{64}$' OR p_snapshot<>encode(sha256(convert_to(snapshot::text,'UTF8')),'hex') THEN RAISE EXCEPTION 'model_consumer_changed' USING ERRCODE='23514'; END IF;",
        )
    )
    return (
        Function(
            "model_consumer_ascii_json",
            (("value", "text"),),
            "text",
            ASCII_BODY,
            volatility="i",
            strict=True,
            parallel="s",
        ),
        Function(
            "model_consumer_mapping_bytes",
            (("value", "jsonb"),),
            "bytea",
            mapping_body(definitions),
            volatility="i",
            strict=True,
            parallel="s",
        ),
        Function(
            "model_consumer_snapshot",
            (*locators, ("p_acquire", "boolean")),
            "jsonb",
            snapshot_body(binding),
        ),
        Function(
            "model_consumer_activation_inputs", locators, "jsonb", acquire.strip(), definer=True
        ),
        Function(
            "model_consumer_activation_recheck",
            (*locators, ("p_snapshot", "text")),
            "jsonb",
            recheck.strip(),
            definer=True,
        ),
    )


def _model_bytes(definitions):
    fields = {
        "tenant_id": {"type": "string"},
        "application_project_id": {"type": "string"},
        "environment_id": {"type": "string"},
        "settings": {"$ref": "#/$defs/ProjectModelSettings"},
        "source_pins": {"$ref": "#/$defs/ProjectModelDraftSourcePins"},
    }
    schema = {
        "type": "object",
        "properties": fields,
        "required": list(fields),
        "additionalProperties": False,
    }
    return _encode(
        schema,
        "jsonb_build_object('tenant_id',p_tenant,'application_project_id',p_project,'environment_id',model_head.environment_id,'settings',model.settings,'source_pins',model.source_pins)",
        definitions,
    )


def _gateway_shapes():
    """Fixed publication/ack wire shapes from their existing pure owners.

    These compile inline into the reader, adding no executable SQL helpers.
    Canonical comparison also rejects duplicate keys and coerced numeric bytes.
    """
    text = {"type": "string", "minLength": 1, "maxLength": 512}
    digest = {**text, "pattern": "^[a-f0-9]{64}$"}
    revision = {"type": "integer", "minimum": 1, "maximum": 9007199254740991}
    time = {**text, "pattern": r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d{1,6})?(Z|\+00:00)$"}

    def nullable(schema):
        return {"anyOf": [schema, {"type": "null"}]}

    def closed(properties):
        return {
            "type": "object",
            "properties": properties,
            "required": list(properties),
            "additionalProperties": False,
        }

    mapping = closed(
        {
            "declaration": {"$ref": "#/$defs/ProjectModelPublication"},
            "expected_active_revision": nullable(revision),
            "expected_active_publication_id": nullable(text),
            "qualification_valid_until": nullable(time),
            "mapping_kind": {"enum": ["new_or_changed", "active_carryover"]},
        }
    )
    mapping["allOf"] = [
        {
            "if": {"properties": {"expected_active_revision": {"type": "null"}}},
            "then": {"properties": {"expected_active_publication_id": {"type": "null"}}},
            "else": {"properties": {"expected_active_publication_id": text}},
        },
        {
            "if": {"properties": {"mapping_kind": {"const": "new_or_changed"}}},
            "then": {"properties": {"qualification_valid_until": time}},
            "else": {
                "properties": {
                    "qualification_valid_until": {"type": "null"},
                    "expected_active_revision": revision,
                }
            },
        },
    ]
    publication = closed(
        {
            "schema_version": {"type": "integer", "const": 1},
            **dict.fromkeys(
                (
                    "operation_id",
                    "publication_id",
                    "deployment_id",
                    "environment_id",
                    "verification_id",
                    "deployment_lock_id",
                    "recovery_generation",
                    "review_evidence_id",
                    "registration_id",
                    "boot_id",
                ),
                text,
            ),
            **dict.fromkeys(
                (
                    "configuration_digest",
                    "release_manifest_digest",
                    "review_policy_digest",
                    "runtime_digest",
                ),
                digest,
            ),
            **dict.fromkeys(
                (
                    "desired_generation",
                    "registration_revision",
                    "designation_revision",
                    "boot_epoch",
                ),
                revision,
            ),
            "expected_active_digest": nullable(digest),
            "expires_at": time,
            "mappings": {"type": "array", "minItems": 1, "maxItems": 256, "items": mapping},
        }
    )
    load = closed(
        {
            "load_id": text,
            "load_generation": revision,
            "issued_at": time,
            "publication": publication,
        }
    )
    acknowledgement = closed(
        {
            **dict.fromkeys(("operation_id", "load_id", "boot_id"), text),
            **dict.fromkeys(
                ("expected_designation_revision", "boot_epoch", "load_generation"), revision
            ),
            **dict.fromkeys(
                (
                    "loaded_configuration_digest",
                    "loaded_release_manifest_digest",
                    "loaded_mapping_digest",
                    "loaded_runtime_digest",
                ),
                digest,
            ),
        }
    )
    return load, acknowledgement


def _authored_shape(schema, definitions):
    """Mirror successful preparation, including integral authored JSON floats.

    The preparation roundtrip canonicalizes safe integral values. Selection
    token counts and profile revisions have stricter existing producer checks.
    """
    if isinstance(schema, list):
        return [_authored_shape(value, definitions) for value in schema]
    if not isinstance(schema, dict):
        return schema
    if schema.get("$ref") in ("#/$defs/ModelSelection", "#/$defs/AgentProfileReference"):
        return copy.deepcopy(schema)
    schema = _resolve(schema, definitions)
    result = {key: _authored_shape(value, definitions) for key, value in schema.items()}
    if result.get("type") == "integer":
        result["x-consumer-integral"] = True
    return result
