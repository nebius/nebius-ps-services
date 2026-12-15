"""Fixed unregistered storage profile; no runtime grants or migration ledger."""

from ai_support.contracts import canonical_json
from ai_support.task_context.inputs import LIMITS, SCOPE_FIELDS, encoded, sha
from ai_support.task_context.snapshot import HEAD_BYTES

KEY = SCOPE_FIELDS[:5]
TABLE_BYTES = {
    "task_context_heads": (*[name + "_bytes" for name in HEAD_BYTES], "original_metadata_bytes"),
    "task_context_input_receipts": (
        "binding_bytes",
        "input_manifest_bytes",
        "original_receipt_bytes",
        "metadata_bytes",
    ),
    "task_context_input_members": ("member_bytes", "metadata_bytes"),
    "task_working_state_admissions": (
        "original_proposal_bytes",
        "canonical_proposal_bytes",
        "p1_snapshot_bytes",
        "receipt_bytes",
        "metadata_bytes",
    ),
    "task_working_claim_versions": ("claim_bytes", "metadata_bytes"),
    "task_context_refresh_intents": ("metadata_bytes",),
}
TABLE_FIELDS = {
    "task_context_heads": (*KEY, "payload", *TABLE_BYTES["task_context_heads"]),
    "task_context_input_receipts": (
        *KEY,
        "receipt_id",
        "payload",
        *TABLE_BYTES["task_context_input_receipts"],
        "counted_bytes",
    ),
    "task_context_input_members": (
        *KEY,
        "receipt_id",
        "member_id",
        "source_scope",
        "source_receipt_id",
        "source_receipt_sha256",
        "local_node_id",
        "member_kind",
        "member_sha256",
        *TABLE_BYTES["task_context_input_members"],
        "counted_bytes",
    ),
    "task_working_state_admissions": (
        *KEY,
        "execution_epoch",
        "recovery_generation",
        "idempotency_key",
        "revision",
        "receipt_id",
        "input_receipt_id",
        "payload",
        *TABLE_BYTES["task_working_state_admissions"],
        "counted_bytes",
    ),
    "task_working_claim_versions": (
        *KEY,
        "claim_id",
        "admission_id",
        "revision",
        "input_receipt_id",
        "payload",
        *TABLE_BYTES["task_working_claim_versions"],
        "counted_bytes",
    ),
    "task_context_refresh_intents": (
        *KEY,
        "revision",
        "admission_id",
        "input_receipt_id",
        "payload",
        *TABLE_BYTES["task_context_refresh_intents"],
        "counted_bytes",
    ),
}
TABLES = tuple(TABLE_FIELDS)
JSON_FIELDS = frozenset({"payload", "source_scope"})
INTEGER_FIELDS = frozenset({"execution_epoch", "revision", "counted_bytes"})
KEY_SQL = ",".join(KEY)
K_SQL = ",".join(KEY[:4])


def metadata_projection(table, row):
    return {
        name: row[name]
        for name in TABLE_FIELDS[table]
        if name not in TABLE_BYTES[table] and name != "counted_bytes"
    }


def charged_row(table, row):
    """Both the retained projection BYTEA and logical projection are charged."""
    row = dict(row)
    raw = canonical_json(metadata_projection(table, row))
    row["metadata_bytes"] = raw
    row["counted_bytes"] = sum(len(row[name]) for name in TABLE_BYTES[table]) + len(raw)
    return row


def head_original_projection(head):
    return {
        **{name: head["scope"][name] for name in KEY},
        "schema_version": head["schema_version"],
        "original_launch_sha256": head["original_launch_sha256"],
        "original_bounds_sha256": head["original_bounds_sha256"],
    }


def head_bytes(row):
    value = dict(row["payload"])
    for name in HEAD_BYTES:
        value[name + "_bytes"] = encoded(bytes(row[name + "_bytes"]))
    return canonical_json(value)


def lineage(snapshot_raw, receipt_raw):
    return sha(
        canonical_json(
            {
                "kind": "task-working-state-lineage-v1",
                "p1_snapshot_sha256": sha(snapshot_raw),
                "input_receipt_sha256": sha(receipt_raw),
            }
        )
    )


def _columns(name):
    columns = []
    for field in TABLE_FIELDS[name]:
        kind = (
            "bytea"
            if field in TABLE_BYTES[name]
            else "jsonb"
            if field in JSON_FIELDS
            else "bigint"
            if field in INTEGER_FIELDS
            else "text"
        )
        columns.append(field + " " + kind + " NOT NULL")
    return ",\n".join(columns)


CONSTRAINTS = {
    "task_context_heads": (
        "PRIMARY KEY (" + K_SQL + ")",
        "UNIQUE (" + KEY_SQL + ")",
        "FOREIGN KEY (tenant_id,application_project_id) REFERENCES aep.access_projects(tenant_id,application_project_id)",
    ),
    "task_context_input_receipts": (
        "PRIMARY KEY (" + K_SQL + ",receipt_id)",
        "UNIQUE (" + KEY_SQL + ",receipt_id)",
        "FOREIGN KEY (" + KEY_SQL + ") REFERENCES aep.task_context_heads(" + KEY_SQL + ")",
    ),
    "task_context_input_members": (
        "PRIMARY KEY (" + K_SQL + ",receipt_id,member_id)",
        "FOREIGN KEY ("
        + KEY_SQL
        + ",receipt_id) REFERENCES aep.task_context_input_receipts("
        + KEY_SQL
        + ",receipt_id) DEFERRABLE INITIALLY DEFERRED",
    ),
    "task_working_state_admissions": (
        "PRIMARY KEY (" + KEY_SQL + ",execution_epoch,recovery_generation,idempotency_key)",
        "UNIQUE (" + K_SQL + ",revision)",
        "UNIQUE (" + KEY_SQL + ",receipt_id)",
        "FOREIGN KEY ("
        + KEY_SQL
        + ",input_receipt_id) REFERENCES aep.task_context_input_receipts("
        + KEY_SQL
        + ",receipt_id)",
    ),
    "task_working_claim_versions": (
        "PRIMARY KEY (" + K_SQL + ",claim_id)",
        "FOREIGN KEY ("
        + KEY_SQL
        + ",admission_id) REFERENCES aep.task_working_state_admissions("
        + KEY_SQL
        + ",receipt_id)",
        "FOREIGN KEY ("
        + KEY_SQL
        + ",input_receipt_id) REFERENCES aep.task_context_input_receipts("
        + KEY_SQL
        + ",receipt_id)",
    ),
    "task_context_refresh_intents": (
        "PRIMARY KEY (" + K_SQL + ",revision)",
        "FOREIGN KEY ("
        + KEY_SQL
        + ",admission_id) REFERENCES aep.task_working_state_admissions("
        + KEY_SQL
        + ",receipt_id)",
        "FOREIGN KEY ("
        + KEY_SQL
        + ",input_receipt_id) REFERENCES aep.task_context_input_receipts("
        + KEY_SQL
        + ",receipt_id)",
    ),
}
DDL = "\n".join(
    "CREATE TABLE aep."
    + name
    + " ("
    + _columns(name)
    + ","
    + ",".join(
        "CONSTRAINT " + name + "_c" + str(i) + " " + clause
        for i, clause in enumerate(CONSTRAINTS[name])
    )
    + ");"
    for name in TABLES
)


# Storage scalar and byte correspondence primitives are part of this fixed
# profile. Transaction transitions compose these without a second serializer.
SQL_PRIMITIVES = {}


def _primitive(name, args, result, body):
    SQL_PRIMITIVES[name] = (args, result, body.strip())


_primitive(
    "task_context_fail",
    "code text",
    "void",
    """
BEGIN
 RAISE EXCEPTION 'task_context:%',code USING ERRCODE='23514';
END
""",
)
_primitive(
    "task_context_scope",
    "tenant text, project text, principal text",
    "boolean",
    """
BEGIN
 RETURN tenant=nullif(current_setting('aep.tenant_id',true),'')
 AND project=nullif(current_setting('aep.project_id',true),'')
 AND principal=nullif(current_setting('aep.principal_id',true),'');
END
""",
)
_primitive(
    "task_context_owner",
    "",
    "void",
    """
BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles r,pg_catalog.pg_database d,pg_catalog.pg_namespace n
 WHERE r.rolname=current_user AND d.datname=current_database() AND n.nspname='aep'
 AND d.datdba=r.oid AND n.nspowner=r.oid AND NOT r.rolsuper AND NOT r.rolbypassrls
 AND NOT r.rolcreatedb AND NOT r.rolcreaterole AND NOT r.rolinherit AND NOT r.rolreplication AND NOT r.rolcanlogin)
 THEN PERFORM aep.task_context_fail('authority_unavailable'); END IF;
END
""",
)
_primitive(
    "task_context_closed",
    "value jsonb, names text[]",
    "void",
    """
BEGIN
 IF jsonb_typeof(value) IS DISTINCT FROM 'object' THEN PERFORM aep.task_context_fail('shape_rejected'); END IF;
 IF value- names != '{}' OR (SELECT count(*) FROM jsonb_object_keys(value)) != cardinality(names)
 THEN PERFORM aep.task_context_fail('shape_rejected'); END IF;
END
""",
)
_primitive(
    "task_context_json",
    "raw bytea, ceiling bigint",
    "jsonb",
    """
DECLARE value jsonb; nodes bigint; deepest integer;
BEGIN
 IF raw IS NULL OR octet_length(raw)>ceiling THEN PERFORM aep.task_context_fail('bounded_profile_exceeded'); END IF;
 BEGIN
   value := json(convert_from(raw,'UTF8') WITH UNIQUE KEYS)::jsonb;
 EXCEPTION WHEN data_exception THEN PERFORM aep.task_context_fail('shape_rejected'); END;
 WITH RECURSIVE walk(v,depth) AS (
   SELECT value,0 UNION ALL
   SELECT child.v,w.depth+1 FROM walk w CROSS JOIN LATERAL (
     SELECT e.value v FROM jsonb_each(CASE WHEN jsonb_typeof(w.v)='object' THEN w.v ELSE '{}'::jsonb END) e
     UNION ALL SELECT a.value FROM jsonb_array_elements(CASE WHEN jsonb_typeof(w.v)='array' THEN w.v ELSE '[]'::jsonb END) a
   ) child WHERE w.depth<=32
 ) SELECT count(*),max(depth) INTO nodes,deepest FROM (SELECT * FROM walk LIMIT 100001) bounded;
 IF nodes>100000 OR deepest>32 THEN PERFORM aep.task_context_fail('bounded_profile_exceeded'); END IF;
 RETURN value;
END
""",
)
_primitive(
    "task_context_binary",
    "value text, ceiling bigint",
    "bytea",
    """
DECLARE raw bytea; canonical text;
BEGIN
 IF value IS NULL OR value !~ '^[A-Za-z0-9_-]*$' THEN PERFORM aep.task_context_fail('shape_rejected'); END IF;
 IF octet_length(value)>4*((ceiling+2)/3) THEN PERFORM aep.task_context_fail('bounded_profile_exceeded'); END IF;
 BEGIN raw:=decode(translate(value,'-_','+/') || repeat('=',(4-length(value)%4)%4),'base64');
 EXCEPTION WHEN data_exception THEN PERFORM aep.task_context_fail('shape_rejected'); END;
 canonical:=rtrim(translate(replace(encode(raw,'base64'),chr(10),''),'+/','-_'),'=');
 IF canonical IS DISTINCT FROM value THEN PERFORM aep.task_context_fail('shape_rejected'); END IF;
 IF octet_length(raw)>ceiling THEN PERFORM aep.task_context_fail('bounded_profile_exceeded'); END IF;
 RETURN raw;
END
""",
)
_primitive(
    "task_context_encode",
    "raw bytea",
    "text",
    """
BEGIN RETURN rtrim(translate(replace(encode(raw,'base64'),chr(10),''),'+/','-_'),'='); END
""",
)
_primitive(
    "task_context_integer",
    "value jsonb, minimum bigint, maximum bigint",
    "bigint",
    """
DECLARE result bigint;
BEGIN
 IF jsonb_typeof(value) IS DISTINCT FROM 'number' OR value::text !~ '^[0-9]{1,16}$'
 THEN PERFORM aep.task_context_fail('shape_rejected'); END IF;
 result:=value::text::bigint;
 IF result<minimum OR result>maximum THEN PERFORM aep.task_context_fail('shape_rejected'); END IF;
 RETURN result;
END
""",
)
_primitive(
    "task_context_text",
    "value jsonb, ceiling integer, private_id boolean",
    "text",
    """
DECLARE result text;
BEGIN
 IF jsonb_typeof(value) IS DISTINCT FROM 'string' THEN PERFORM aep.task_context_fail('shape_rejected'); END IF;
 result:=value#>>'{}';
 IF length(result)<1 OR length(result)>ceiling OR (private_id AND result ~ '[^A-Za-z0-9_-]')
 THEN PERFORM aep.task_context_fail('shape_rejected'); END IF;
 RETURN result;
END
""",
)
_primitive(
    "task_context_digest",
    "value jsonb",
    "text",
    """
DECLARE result text;
BEGIN
 result:=aep.task_context_text(value,64,false);
 IF length(result)!=64 OR result !~ '^[a-f0-9]+$' THEN PERFORM aep.task_context_fail('shape_rejected'); END IF;
 RETURN result;
END
""",
)
_primitive(
    "task_context_binding",
    "value jsonb",
    "void",
    """
DECLARE k text;
BEGIN
 PERFORM aep.task_context_closed(value,ARRAY['tenant_id','case_id','generation','task_id','objective_revision','execution_epoch','recovery_generation','principal_id','audience_id','application_project_id','project_authorization_revision','run_id']);
 FOREACH k IN ARRAY ARRAY['tenant_id','task_id','recovery_generation','principal_id','audience_id','application_project_id','run_id'] LOOP
  PERFORM aep.task_context_text(value->k,512,false);
 END LOOP;
 PERFORM aep.task_context_integer(value->'execution_epoch',1,9007199254740991);
 PERFORM aep.task_context_integer(value->'objective_revision',1,9007199254740991);
 PERFORM aep.task_context_integer(value->'project_authorization_revision',0,9007199254740991);
 IF value->'case_id'='null'::jsonb THEN
  IF value->'generation' IS DISTINCT FROM 'null'::jsonb THEN PERFORM aep.task_context_fail('shape_rejected'); END IF;
 ELSE
  PERFORM aep.task_context_text(value->'case_id',512,false);
  PERFORM aep.task_context_integer(value->'generation',1,9007199254740991);
 END IF;
END
""",
)
_primitive(
    "task_context_frame",
    "prefix text, fields text[], frame_prefix boolean",
    "text",
    """
DECLARE raw bytea; field text; piece bytea;
BEGIN
 raw:=CASE WHEN frame_prefix THEN ''::bytea ELSE convert_to(prefix,'UTF8') END;
 IF frame_prefix THEN fields:=ARRAY[prefix] || fields; END IF;
 FOREACH field IN ARRAY fields LOOP
  IF field IS NULL THEN PERFORM aep.task_context_fail('shape_rejected'); END IF;
  piece:=convert_to(field,'UTF8'); raw:=raw || int8send(octet_length(piece)::bigint) || piece;
 END LOOP;
 RETURN encode(sha256(raw),'hex');
END
""",
)
_primitive(
    "task_context_metadata",
    "entry jsonb, relation text, expected jsonb",
    "bytea",
    """
DECLARE raw bytea;
BEGIN
 PERFORM aep.task_context_closed(entry,ARRAY['relation','metadata_bytes','metadata_sha256']);
 IF entry->>'relation' IS DISTINCT FROM relation THEN PERFORM aep.task_context_fail('shape_rejected'); END IF;
 raw:=aep.task_context_binary(entry->>'metadata_bytes',16777216);
 IF encode(sha256(raw),'hex') IS DISTINCT FROM entry->>'metadata_sha256'
 OR aep.task_context_json(raw,16777216) IS DISTINCT FROM expected
 THEN PERFORM aep.task_context_fail('input_binding_mismatch'); END IF;
 RETURN raw;
END
""",
)
# Literal numeric policy values come from the fixed, reviewed release map.
LIMITS_JSON = "{" + ",".join('"' + key + '":' + str(value) for key, value in LIMITS.items()) + "}"
_primitive(
    "task_context_bounds",
    "original bytea, current_bytes bytea",
    "jsonb",
    """
DECLARE a jsonb; b jsonb; result jsonb:='{}'; k text; ceiling bigint; av bigint; bv bigint;
 release constant jsonb := '"""
    + LIMITS_JSON
    + """';
BEGIN
 a:=aep.task_context_json(original,1048576); b:=aep.task_context_json(current_bytes,1048576);
 PERFORM aep.task_context_closed(a,ARRAY(SELECT jsonb_object_keys(release)));
 PERFORM aep.task_context_closed(b,ARRAY(SELECT jsonb_object_keys(release)));
 FOR k,ceiling IN SELECT key,value::bigint FROM jsonb_each_text(release) LOOP
  av:=aep.task_context_integer(a->k,1,ceiling); bv:=aep.task_context_integer(b->k,1,ceiling);
  result:=result || jsonb_build_object(k,least(av,bv));
 END LOOP;
 RETURN result;
END
""",
)
