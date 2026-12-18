"""Fixed C5 storage declarations and catalog verifier; this module executes no DDL.

The ordinary application migration owner allocates the version and consumes DDL.
Definitions are authored here, never learned from a live catalog. No runtime
grant, migration ledger, installation registry or alternate installer lives here.
"""

import json

from psycopg import sql

from ai_support.resource_control_records import _LAYOUTS, _PAYLOADS

# Only the original codec's fixed, source-owned field descriptors are consumed.
# No caller annotation, dataclass discovery or live schema learning is involved.
_WIRE_LAYOUTS = {name: fields for name, _, fields, _ in _LAYOUTS}
_WIRE_LAYOUTS.update({name + "_payload": fields for name, fields in _PAYLOADS.items()})
_WIRE_LAYOUTS["request_headers"] = (
    ("format", ("text", 128)),
    ("operation", ("text", 128)),
    ("request_id", ("text", 128)),
    ("scope", ("record", "StoreScope")),
    ("original_controller_fence", ("optional", ("record", "ControllerFence"))),
    ("evidence", ("many", ("record", "EvidenceBlob"), 100000)),
)
_WIRE_LAYOUT_JSON = json.dumps(_WIRE_LAYOUTS, sort_keys=True, separators=(",", ":"))

_PROJECT = (("tenant_id", "text", False, None), ("application_project_id", "text", False, None))
_SCOPE = _PROJECT + (
    ("binding_sha256", "text", False, None),
    ("resource_generation", "bigint", False, None),
)


def _columns(*values):
    return tuple((name, kind, nullable, None) for name, kind, nullable in values)


COLUMNS = {
    "resource_control_budgets": _PROJECT
    + _columns(
        ("charged_payload_bytes", "bigint", False),
        ("request_count", "bigint", False),
        ("binding_count", "bigint", False),
    ),
    "resource_control_roots": _SCOPE
    + _columns(
        ("binding_bytes", "bytea", False),
        ("fence_epoch", "bigint", False),
        ("fence_bytes", "bytea", False),
        ("registration_revision", "bigint", False),
        ("registration_status_revision", "bigint", False),
        ("registration_status", "text", False),
        ("recovery_revision", "bigint", False),
        ("recovery_state_bytes", "bytea", True),
        ("stop_bytes", "bytea", True),
        ("history_sha256", "text", True),
    ),
    "resource_control_requests": _SCOPE
    + _columns(
        ("request_id", "text", False),
        ("operation", "text", False),
        ("request_bytes", "bytea", False),
        ("request_sha256", "text", False),
        ("expected_bytes", "bytea", False),
        ("receipt_bytes", "bytea", False),
        ("receipt_sha256", "text", False),
    ),
    "resource_control_registrations": _SCOPE
    + _columns(
        ("revision", "bigint", False),
        ("registration_id", "text", False),
        ("registration_bytes", "bytea", False),
        ("receipt_bytes", "bytea", False),
        ("request_id", "text", False),
    ),
    "resource_control_registration_status": _SCOPE
    + _columns(
        ("status_revision", "bigint", False),
        ("registration_revision", "bigint", False),
        ("status", "text", False),
        ("request_id", "text", False),
        ("receipt_bytes", "bytea", False),
    ),
    "resource_control_sources": _SCOPE
    + _columns(
        ("source_id", "text", False),
        ("source_incarnation", "text", False),
        ("revision", "bigint", False),
        ("last_sequence", "bigint", False),
    ),
    "resource_control_ingestions": _SCOPE
    + _columns(
        ("batch_id", "text", False),
        ("receipt_id", "text", False),
        ("batch_bytes", "bytea", False),
        ("batch_sha256", "text", False),
        ("candidate_bytes", "bytea", False),
        ("coverage_bytes", "bytea", False),
        ("custody_bytes", "bytea", False),
        ("receipt_bytes", "bytea", False),
        ("request_id", "text", False),
    ),
    "resource_control_sequences": _SCOPE
    + _columns(
        ("source_id", "text", False),
        ("source_incarnation", "text", False),
        ("sequence", "bigint", False),
        ("observation_id", "text", False),
        ("observation_bytes", "bytea", False),
        ("observation_sha256", "text", False),
        ("originating_batch_id", "text", False),
    ),
    "resource_control_recovery_history": _SCOPE
    + _columns(
        ("recovery_revision", "bigint", False),
        ("prior_revision", "bigint", False),
        ("candidate_bytes", "bytea", False),
        ("evidence_bytes", "bytea", False),
        ("state_bytes", "bytea", False),
        ("stop_bytes", "bytea", True),
        ("receipt_bytes", "bytea", False),
        ("history_sha256", "text", False),
        ("request_id", "text", False),
    ),
    "resource_control_outbox": _SCOPE
    + _columns(
        ("recovery_revision", "bigint", False),
        ("event", "text", False),
        ("record_bytes", "bytea", False),
    ),
}
TABLES = tuple(COLUMNS)
IMMUTABLE_TABLES = tuple(
    t
    for t in TABLES
    if t
    not in (
        "resource_control_budgets",
        "resource_control_roots",
        "resource_control_sources",
    )
)
_KEY = "tenant_id, application_project_id, binding_sha256, resource_generation"
_PK = {
    "resource_control_budgets": "tenant_id, application_project_id",
    "resource_control_roots": _KEY,
    "resource_control_requests": _KEY + ", request_id",
    "resource_control_registrations": _KEY + ", revision",
    "resource_control_registration_status": _KEY + ", status_revision",
    "resource_control_sources": _KEY + ", source_id, source_incarnation",
    "resource_control_ingestions": _KEY + ", batch_id",
    "resource_control_sequences": _KEY + ", source_id, source_incarnation, sequence",
    "resource_control_recovery_history": _KEY + ", recovery_revision",
    "resource_control_outbox": _KEY + ", recovery_revision",
}
CONSTRAINTS = {table: {table + "_pkey": "PRIMARY KEY (" + key + ")"} for table, key in _PK.items()}
for _table in TABLES[1:]:
    if _table == "resource_control_roots":
        CONSTRAINTS[_table][_table + "_budget_fkey"] = (
            "FOREIGN KEY (tenant_id, application_project_id) REFERENCES "
            "aep.resource_control_budgets(tenant_id, application_project_id)"
        )
    else:
        CONSTRAINTS[_table][_table + "_root_fkey"] = (
            f"FOREIGN KEY ({_KEY}) REFERENCES aep.resource_control_roots({_KEY})"
        )
for _table in (
    "resource_control_registrations",
    "resource_control_registration_status",
    "resource_control_ingestions",
    "resource_control_recovery_history",
):
    CONSTRAINTS[_table][_table + "_request_fkey"] = (
        f"FOREIGN KEY ({_KEY}, request_id) REFERENCES aep.resource_control_requests({_KEY}, request_id)"
    )
CONSTRAINTS["resource_control_registrations"]["resource_control_registration_identity"] = (
    f"UNIQUE ({_KEY}, registration_id)"
)
CONSTRAINTS["resource_control_registration_status"]["resource_control_status_registration"] = (
    f"FOREIGN KEY ({_KEY}, registration_revision) REFERENCES aep.resource_control_registrations({_KEY}, revision)"
)
CONSTRAINTS["resource_control_ingestions"]["resource_control_ingestion_receipt"] = (
    f"UNIQUE ({_KEY}, receipt_id)"
)
CONSTRAINTS["resource_control_sequences"]["resource_control_observation_identity"] = (
    f"UNIQUE ({_KEY}, observation_id)"
)
CONSTRAINTS["resource_control_sequences"]["resource_control_sequence_source"] = (
    f"FOREIGN KEY ({_KEY}, source_id, source_incarnation) REFERENCES aep.resource_control_sources({_KEY}, source_id, source_incarnation)"
)
CONSTRAINTS["resource_control_sequences"]["resource_control_sequence_origin"] = (
    f"FOREIGN KEY ({_KEY}, originating_batch_id) REFERENCES aep.resource_control_ingestions({_KEY}, batch_id)"
)
CONSTRAINTS["resource_control_outbox"]["resource_control_outbox_history"] = (
    f"FOREIGN KEY ({_KEY}, recovery_revision) REFERENCES aep.resource_control_recovery_history({_KEY}, recovery_revision)"
)

# Signature, return type, volatility, language and exact function body are all
# source-owned. Helpers are invoker functions with no PUBLIC EXECUTE privilege.
FUNCTIONS = {
    "resource_control_json": (
        "bytea",
        "jsonb",
        "i",
        "sql",
        "SELECT convert_from($1,'UTF8')::jsonb",
    ),
    "resource_control_original": (
        "jsonb",
        "bytea",
        "i",
        "plpgsql",
        """
DECLARE raw bytea;
BEGIN
 IF jsonb_typeof($1) IS DISTINCT FROM 'object' THEN
   RAISE EXCEPTION USING ERRCODE='23514',CONSTRAINT='resource_control_original_shape',MESSAGE='resource_control_storage';
 END IF;
 IF (SELECT array_agg(key ORDER BY key) FROM jsonb_object_keys($1) AS key) IS DISTINCT FROM ARRAY['data','encoding','sha256']::text[] OR
    jsonb_typeof($1->'data') IS DISTINCT FROM 'string' OR jsonb_typeof($1->'sha256') IS DISTINCT FROM 'string' OR
    $1->>'encoding' IS DISTINCT FROM 'base64' OR ($1->>'sha256') !~ '^[a-f0-9]{64}$' OR
    ($1->>'data') !~ '^([A-Za-z0-9+/]{4})*([A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?$' THEN
   RAISE EXCEPTION USING ERRCODE='23514',CONSTRAINT='resource_control_original_shape',MESSAGE='resource_control_storage';
 END IF;
 raw := decode($1->>'data','base64');
 IF encode(sha256(raw),'hex') IS DISTINCT FROM $1->>'sha256' OR
    replace(encode(raw,'base64'),chr(10),'') IS DISTINCT FROM $1->>'data' THEN
   RAISE EXCEPTION USING ERRCODE='23514',CONSTRAINT='resource_control_original_hash',MESSAGE='resource_control_storage';
 END IF;
 RETURN raw;
END
""",
    ),
    "resource_control_shape": (
        "jsonb, jsonb, integer",
        "boolean",
        "i",
        "plpgsql",
        "DECLARE layouts constant jsonb := '"
        + _WIRE_LAYOUT_JSON
        + "'::jsonb;"
        + """
 kind text := $2->>0; fields jsonb; item jsonb; index integer; raw bytea;
BEGIN
 IF $3>32 OR $1 IS NULL THEN RETURN false; END IF;
 IF kind='optional' THEN
   IF $1='null'::jsonb THEN RETURN true; END IF;
   RETURN aep.resource_control_shape($1,$2->1,$3);
 ELSIF kind='union' THEN
   FOR item IN SELECT value FROM jsonb_array_elements($2->1) LOOP
     IF aep.resource_control_shape($1,item,$3) THEN RETURN true; END IF;
   END LOOP;
   RETURN false;
 ELSIF kind='record' THEN
   fields := layouts->($2->>1);
   IF fields IS NULL OR jsonb_typeof($1)<>'object' THEN RETURN false; END IF;
   IF (SELECT array_agg(key ORDER BY key) FROM jsonb_object_keys($1) AS key) IS DISTINCT FROM
      (SELECT array_agg(value->>0 ORDER BY value->>0) FROM jsonb_array_elements(fields)) THEN RETURN false; END IF;
   FOR item IN SELECT value FROM jsonb_array_elements(fields) LOOP
     IF NOT aep.resource_control_shape($1->(item->>0),item->1,$3+1) THEN RETURN false; END IF;
   END LOOP;
   RETURN true;
 ELSIF kind IN ('many','fixed') THEN
   IF jsonb_typeof($1)<>'array' THEN RETURN false; END IF;
   IF kind='many' AND jsonb_array_length($1)>($2->>2)::integer THEN RETURN false; END IF;
   IF kind='fixed' AND jsonb_array_length($1)<>jsonb_array_length($2->1) THEN RETURN false; END IF;
   IF jsonb_array_length($1)=0 THEN RETURN true; END IF;
   FOR index IN 0..jsonb_array_length($1)-1 LOOP
     IF NOT aep.resource_control_shape($1->index,
       CASE WHEN kind='many' THEN $2->1 ELSE $2->1->index END,$3+1) THEN RETURN false; END IF;
   END LOOP;
   RETURN true;
 ELSIF kind='bytes' THEN
   raw := aep.resource_control_original($1);
   RETURN ($2->>1='opaque') OR (octet_length(raw) BETWEEN 1 AND 1048576);
 ELSIF kind='false' THEN RETURN $1='false'::jsonb;
 ELSIF kind='boolean' THEN RETURN jsonb_typeof($1)='boolean';
 ELSIF kind='integer' THEN
   IF jsonb_typeof($1)<>'number' OR $1::text !~ '^-?(0|[1-9][0-9]*)$' THEN RETURN false; END IF;
   RETURN ($1::text)::numeric BETWEEN ($2->>1)::numeric AND ($2->>2)::numeric;
 ELSIF kind IN ('text','utc','digest') THEN
   IF jsonb_typeof($1)<>'string' THEN RETURN false; END IF;
   IF kind='digest' THEN RETURN ($1#>>'{}') ~ '^[a-f0-9]{64}$'; END IF;
   IF kind='utc' THEN RETURN ($1#>>'{}') ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\\.[0-9]{1,6})?(Z|[+]00:00)$'; END IF;
   RETURN length($1#>>'{}') BETWEEN 1 AND ($2->>1)::integer;
 END IF;
 RETURN false;
END
""",
    ),
    "resource_control_immutable": (
        "",
        "trigger",
        "v",
        "plpgsql",
        """
BEGIN
 RAISE EXCEPTION USING ERRCODE='23514',CONSTRAINT='resource_control_immutable',MESSAGE='resource_control_storage';
END
""",
    ),
    "resource_control_guard": (
        "",
        "trigger",
        "v",
        "plpgsql",
        """
DECLARE item record; body jsonb := to_jsonb(NEW); previous jsonb;
 request jsonb; receipt jsonb; document jsonb; candidate jsonb; original bytea;
 ident text; scope_filter boolean; okay boolean := true;
BEGIN
 IF TG_OP='UPDATE' THEN
   previous := to_jsonb(OLD);
   IF body->'tenant_id' IS DISTINCT FROM previous->'tenant_id' OR
      body->'application_project_id' IS DISTINCT FROM previous->'application_project_id' OR
      body->'binding_sha256' IS DISTINCT FROM previous->'binding_sha256' OR
      body->'resource_generation' IS DISTINCT FROM previous->'resource_generation' THEN
     okay := false;
   END IF;
 END IF;
 FOR item IN SELECT key,value FROM jsonb_each(body) LOOP
   IF jsonb_typeof(item.value)='number' THEN
     okay := okay AND item.value::text ~ '^[0-9]+$' AND item.value::numeric<=9007199254740991;
   ELSIF jsonb_typeof(item.value)='string' AND item.key NOT LIKE '%bytes' THEN
     okay := okay AND length(item.value#>>'{}') BETWEEN 1 AND
       CASE WHEN item.key IN ('tenant_id','application_project_id') THEN 512 ELSE 128 END;
     IF item.key LIKE '%sha256' THEN okay := okay AND (item.value#>>'{}') ~ '^[a-f0-9]{64}$'; END IF;
   END IF;
 END LOOP;
 IF TG_TABLE_NAME<>'resource_control_budgets' THEN
   okay := okay AND NEW.resource_generation>0;
 END IF;
 IF TG_TABLE_NAME='resource_control_budgets' THEN
   okay := okay AND NEW.charged_payload_bytes<=134217728 AND NEW.request_count<=4096 AND NEW.binding_count<=256;
 ELSIF TG_TABLE_NAME='resource_control_roots' THEN
   document := aep.resource_control_json(NEW.binding_bytes);
   receipt := aep.resource_control_json(NEW.fence_bytes);
   okay := okay AND octet_length(NEW.binding_bytes)<=1048576 AND
     aep.resource_control_shape(receipt,'["record","ControllerFence"]'::jsonb,0) AND
     (SELECT array_agg(key ORDER BY key) FROM jsonb_object_keys(document) AS key)=
       ARRAY['application_project_id','audience_id','case_id','execution_epoch','generation','objective_revision','principal_id',
             'project_authorization_revision','recovery_generation','run_id','task_id','tenant_id']::text[] AND
     encode(sha256(NEW.binding_bytes),'hex')=NEW.binding_sha256 AND
     document->>'tenant_id'=NEW.tenant_id AND document->>'application_project_id'=NEW.application_project_id AND
     receipt->>'binding_sha256'=NEW.binding_sha256 AND (receipt->>'resource_generation')::bigint=NEW.resource_generation AND
     (receipt->>'epoch')::bigint=NEW.fence_epoch AND NEW.fence_epoch>0 AND
     NEW.registration_status IN ('unregistered','active','revoked') AND
     ((NEW.registration_revision=0 AND NEW.registration_status_revision=0 AND NEW.registration_status='unregistered') OR
      (NEW.registration_revision>0 AND NEW.registration_status_revision>0 AND NEW.registration_status<>'unregistered')) AND
     ((NEW.recovery_revision=0 AND NEW.recovery_state_bytes IS NULL AND NEW.history_sha256 IS NULL) OR
      (NEW.recovery_revision>0 AND NEW.recovery_state_bytes IS NOT NULL AND NEW.history_sha256 IS NOT NULL));
   IF NEW.registration_revision>0 THEN
     SELECT s.registration_revision=NEW.registration_revision AND s.status=NEW.registration_status
       INTO scope_filter FROM aep.resource_control_registration_status s WHERE
       (s.tenant_id,s.application_project_id,s.binding_sha256,s.resource_generation,s.status_revision)=
       (NEW.tenant_id,NEW.application_project_id,NEW.binding_sha256,NEW.resource_generation,NEW.registration_status_revision);
     okay := okay AND FOUND AND scope_filter;
   END IF;
   IF NEW.recovery_state_bytes IS NOT NULL THEN
     document := aep.resource_control_json(NEW.recovery_state_bytes);
     okay := okay AND aep.resource_control_shape(document,'["record","RecoveryState"]'::jsonb,0) AND
       (document->>'revision')::bigint=NEW.recovery_revision AND document->>'history_sha256'=NEW.history_sha256 AND
       document->>'binding_sha256'=NEW.binding_sha256 AND (document->>'resource_generation')::bigint=NEW.resource_generation AND
       document->'stop'=coalesce(aep.resource_control_json(NEW.stop_bytes),'null'::jsonb);
     SELECT h.state_bytes=NEW.recovery_state_bytes AND h.stop_bytes IS NOT DISTINCT FROM NEW.stop_bytes AND
       h.history_sha256=NEW.history_sha256 INTO scope_filter FROM aep.resource_control_recovery_history h WHERE
       (h.tenant_id,h.application_project_id,h.binding_sha256,h.resource_generation,h.recovery_revision)=
       (NEW.tenant_id,NEW.application_project_id,NEW.binding_sha256,NEW.resource_generation,NEW.recovery_revision);
     okay := okay AND FOUND AND scope_filter;
   END IF;
   IF NEW.stop_bytes IS NOT NULL THEN
     okay := okay AND aep.resource_control_shape(aep.resource_control_json(NEW.stop_bytes),'["record","RecoveryStop"]'::jsonb,0);
   END IF;
   IF TG_OP='UPDATE' THEN
     okay := okay AND NEW.binding_bytes=OLD.binding_bytes AND
       NEW.fence_epoch BETWEEN OLD.fence_epoch AND OLD.fence_epoch+1 AND
       NEW.registration_revision BETWEEN OLD.registration_revision AND OLD.registration_revision+1 AND
       NEW.registration_status_revision BETWEEN OLD.registration_status_revision AND OLD.registration_status_revision+1 AND
       NEW.recovery_revision BETWEEN OLD.recovery_revision AND OLD.recovery_revision+1;
     IF NEW.fence_epoch=OLD.fence_epoch THEN
       okay := okay AND NEW.fence_bytes=OLD.fence_bytes;
     ELSE
       okay := okay AND receipt->>'predecessor_fence_sha256'=encode(sha256(OLD.fence_bytes),'hex');
     END IF;
     IF OLD.registration_revision>0 OR OLD.recovery_revision>0 THEN
       okay := okay AND receipt->>'receive_clock_id'=aep.resource_control_json(OLD.fence_bytes)->>'receive_clock_id';
     END IF;
     IF OLD.stop_bytes IS NOT NULL THEN
       document := aep.resource_control_json(NEW.stop_bytes);
       candidate := aep.resource_control_json(OLD.stop_bytes);
       okay := okay AND (NEW.stop_bytes=OLD.stop_bytes OR
         (NEW.stop_bytes IS NOT NULL AND document->>'receive_clock_id'=candidate->>'receive_clock_id' AND
          document->>'origin_decision_id'=candidate->>'origin_decision_id' AND document->'origin_revision'=candidate->'origin_revision' AND
          (document->>'deadline_monotonic_ms')::bigint<(candidate->>'deadline_monotonic_ms')::bigint AND
          (document->>'deadline_utc')::timestamptz<(candidate->>'deadline_utc')::timestamptz));
     END IF;
   ELSE
     okay := okay AND NEW.fence_epoch=1 AND receipt->'predecessor_fence_sha256'='null'::jsonb;
   END IF;
 ELSIF TG_TABLE_NAME='resource_control_sources' THEN
   okay := okay AND ((NEW.revision=0 AND NEW.last_sequence=0) OR (NEW.revision>0 AND NEW.last_sequence>0));
   IF TG_OP='UPDATE' THEN
     okay := okay AND NEW.source_id=OLD.source_id AND NEW.source_incarnation=OLD.source_incarnation AND
       NEW.revision=OLD.revision+1 AND NEW.last_sequence>OLD.last_sequence AND
       EXISTS(SELECT 1 FROM aep.resource_control_sequences s WHERE
         (s.tenant_id,s.application_project_id,s.binding_sha256,s.resource_generation,s.source_id,s.source_incarnation,s.sequence)=
         (NEW.tenant_id,NEW.application_project_id,NEW.binding_sha256,NEW.resource_generation,NEW.source_id,NEW.source_incarnation,NEW.last_sequence));
   ELSE
     okay := okay AND NEW.revision=0 AND NEW.last_sequence=0;
   END IF;
 ELSIF TG_TABLE_NAME='resource_control_requests' THEN
   request := aep.resource_control_json(NEW.request_bytes);
   receipt := aep.resource_control_json(NEW.receipt_bytes);
   okay := okay AND octet_length(NEW.request_bytes)<=16777216 AND
     aep.resource_control_shape(request-'payload','["record","request_headers"]'::jsonb,0) AND
     aep.resource_control_shape(request->'payload',jsonb_build_array('record',NEW.operation||'_payload'),0) AND
     request->>'format'='aep.resource-control-store-request.v1' AND
     encode(sha256(NEW.request_bytes),'hex')=NEW.request_sha256 AND encode(sha256(NEW.receipt_bytes),'hex')=NEW.receipt_sha256 AND
     NEW.operation IN ('fence','registration','revocation','ingestion','recovery') AND
     request->>'operation'=NEW.operation AND request->>'request_id'=NEW.request_id AND
     request->'scope'->>'binding_sha256'=NEW.binding_sha256 AND (request->'scope'->>'resource_generation')::bigint=NEW.resource_generation;
   document := aep.resource_control_json(aep.resource_control_original(request->'scope'->'binding_json'));
   okay := okay AND document->>'tenant_id'=NEW.tenant_id AND document->>'application_project_id'=NEW.application_project_id;
   IF NEW.operation='fence' THEN
     okay := okay AND aep.resource_control_shape(receipt,'["record","ControllerFence"]'::jsonb,0) AND
       receipt->>'acquisition_request_id'=NEW.request_id AND aep.resource_control_json(NEW.expected_bytes)=request->'payload'->'expected_fence';
   ELSIF NEW.operation='registration' THEN
     okay := okay AND aep.resource_control_shape(receipt,'["record","RegistrationReceipt"]'::jsonb,0) AND
       receipt->>'request_sha256'=NEW.request_sha256 AND
       aep.resource_control_json(NEW.expected_bytes)=request->'payload'->'expected_registration_revision';
   ELSIF NEW.operation='revocation' THEN
     okay := okay AND aep.resource_control_shape(receipt,'["record","RegistrationStatusReceipt"]'::jsonb,0) AND
       receipt->>'request_sha256'=NEW.request_sha256 AND receipt->>'request_id'=NEW.request_id AND
       aep.resource_control_json(NEW.expected_bytes)=jsonb_build_array(request->'payload'->'expected_registration_revision',request->'payload'->'expected_status_revision');
   ELSIF NEW.operation='ingestion' THEN
     okay := okay AND aep.resource_control_shape(receipt,'["record","DurableIngestionReceipt"]'::jsonb,0) AND
       receipt->>'request_sha256'=NEW.request_sha256 AND receipt->>'request_id'=NEW.request_id AND
       aep.resource_control_json(NEW.expected_bytes)=request->'payload'->'expected_source_heads';
   ELSE
     okay := okay AND aep.resource_control_shape(receipt,'["record","DurableRecoveryReceipt"]'::jsonb,0) AND
       receipt->>'request_sha256'=NEW.request_sha256 AND receipt->>'request_id'=NEW.request_id AND
       aep.resource_control_json(NEW.expected_bytes)=request->'payload'->'expected_head';
   END IF;
 ELSIF TG_TABLE_NAME IN ('resource_control_registrations','resource_control_registration_status','resource_control_ingestions','resource_control_recovery_history') THEN
   SELECT aep.resource_control_json(r.request_bytes),aep.resource_control_json(r.receipt_bytes)
     INTO request,receipt FROM aep.resource_control_requests r WHERE
     (r.tenant_id,r.application_project_id,r.binding_sha256,r.resource_generation,r.request_id)=
     (NEW.tenant_id,NEW.application_project_id,NEW.binding_sha256,NEW.resource_generation,NEW.request_id);
   okay := okay AND FOUND AND aep.resource_control_json(NEW.receipt_bytes)=receipt;
   IF TG_TABLE_NAME='resource_control_registrations' THEN
     okay := okay AND request->>'operation'='registration' AND NEW.revision>0 AND
       aep.resource_control_shape(aep.resource_control_json(NEW.registration_bytes),'["record","CoverageRegistration"]'::jsonb,0) AND
       aep.resource_control_json(NEW.registration_bytes)=request->'payload'->'coverage_registration' AND
       NEW.registration_id=request->'payload'->>'registration_id' AND (receipt->>'revision')::bigint=NEW.revision;
   ELSIF TG_TABLE_NAME='resource_control_registration_status' THEN
     okay := okay AND NEW.status_revision>0 AND NEW.registration_revision>0 AND NEW.status IN ('active','revoked') AND
       ((NEW.status='active' AND request->>'operation'='registration') OR
        (NEW.status='revoked' AND request->>'operation'='revocation' AND (receipt->>'status_revision')::bigint=NEW.status_revision));
     IF NEW.status='active' AND EXISTS(SELECT 1 FROM aep.resource_control_registration_status s WHERE
       (s.tenant_id,s.application_project_id,s.binding_sha256,s.resource_generation,s.registration_revision)=
       (NEW.tenant_id,NEW.application_project_id,NEW.binding_sha256,NEW.resource_generation,NEW.registration_revision)) THEN
       okay := false;
     END IF;
   ELSIF TG_TABLE_NAME='resource_control_ingestions' THEN
     document := aep.resource_control_json(NEW.batch_bytes);
     okay := okay AND request->>'operation'='ingestion' AND octet_length(NEW.batch_bytes)<=1048576 AND
       NEW.batch_bytes=aep.resource_control_original(request->'payload'->'batch_json') AND
       encode(sha256(NEW.batch_bytes),'hex')=NEW.batch_sha256 AND document->>'batch_id'=NEW.batch_id AND
       NEW.receipt_id=request->'payload'->>'receipt_id' AND
       aep.resource_control_json(NEW.candidate_bytes)=request->'payload'->'batch_candidate' AND
       aep.resource_control_json(NEW.coverage_bytes)=request->'payload'->'coverage_candidate' AND
       encode(sha256(NEW.candidate_bytes),'hex')=receipt->>'batch_candidate_sha256' AND
       encode(sha256(NEW.coverage_bytes),'hex')=receipt->>'coverage_candidate_sha256' AND
       encode(sha256(NEW.custody_bytes),'hex')=receipt->>'custody_sha256' AND
       aep.resource_control_shape(aep.resource_control_json(NEW.custody_bytes),'["record","CoverageReceiveCustody"]'::jsonb,0);
   ELSE
     candidate := aep.resource_control_json(NEW.candidate_bytes);
     document := aep.resource_control_json(NEW.state_bytes);
     okay := okay AND request->>'operation'='recovery' AND NEW.recovery_revision=NEW.prior_revision+1 AND
       candidate=request->'payload'->'candidate' AND aep.resource_control_json(NEW.evidence_bytes)=request AND
       candidate->'next_state'=document AND (document->>'revision')::bigint=NEW.recovery_revision AND
       document->>'history_sha256'=NEW.history_sha256 AND document->'stop'=coalesce(aep.resource_control_json(NEW.stop_bytes),'null'::jsonb);
     FOR ident IN SELECT jsonb_array_elements_text(request->'payload'->'ingestion_receipt_ids') LOOP
       okay := okay AND EXISTS(SELECT 1 FROM aep.resource_control_ingestions i WHERE
         (i.tenant_id,i.application_project_id,i.binding_sha256,i.resource_generation,i.receipt_id)=
         (NEW.tenant_id,NEW.application_project_id,NEW.binding_sha256,NEW.resource_generation,ident));
     END LOOP;
   END IF;
 ELSIF TG_TABLE_NAME='resource_control_sequences' THEN
   document := aep.resource_control_json(NEW.observation_bytes);
   SELECT i.batch_bytes INTO original FROM aep.resource_control_ingestions i WHERE
     (i.tenant_id,i.application_project_id,i.binding_sha256,i.resource_generation,i.batch_id)=
     (NEW.tenant_id,NEW.application_project_id,NEW.binding_sha256,NEW.resource_generation,NEW.originating_batch_id);
   okay := okay AND FOUND AND octet_length(NEW.observation_bytes)<=1048576 AND NEW.sequence>0 AND
     encode(sha256(NEW.observation_bytes),'hex')=NEW.observation_sha256 AND
     document->>'observation_id'=NEW.observation_id AND document->>'source_id'=NEW.source_id AND
     document->>'source_incarnation'=NEW.source_incarnation AND (document->>'sequence')::bigint=NEW.sequence AND
     (SELECT count(*) FROM jsonb_array_elements(aep.resource_control_json(original)->'observations') o WHERE o=document)=1;
 ELSIF TG_TABLE_NAME='resource_control_outbox' THEN
   document := aep.resource_control_json(NEW.record_bytes);
   SELECT h.receipt_bytes INTO original FROM aep.resource_control_recovery_history h WHERE
     (h.tenant_id,h.application_project_id,h.binding_sha256,h.resource_generation,h.recovery_revision)=
     (NEW.tenant_id,NEW.application_project_id,NEW.binding_sha256,NEW.resource_generation,NEW.recovery_revision);
   okay := okay AND FOUND AND NEW.event='candidate_changed' AND NEW.record_bytes=original AND
     document->'dispatch_allowed'='false'::jsonb AND document->'release_reservations'='false'::jsonb;
 END IF;
 IF okay IS DISTINCT FROM true THEN
   RAISE EXCEPTION USING ERRCODE='23514',CONSTRAINT='resource_control_row_guard',MESSAGE='resource_control_storage';
 END IF;
 RETURN NEW;
END
""",
    ),
}

TRIGGERS = {
    table: (
        ("resource_control_validate", "resource_control_guard", 23),
        ("resource_control_no_delete", "resource_control_immutable", 11),
        ("resource_control_no_truncate", "resource_control_immutable", 34),
        *(("resource_control_no_update", "resource_control_immutable", 19),)
        * (table in IMMUTABLE_TABLES),
    )
    for table in TABLES
}
PREDICATE = "((tenant_id = NULLIF(current_setting('aep.tenant_id'::text, true), ''::text)) AND (application_project_id = NULLIF(current_setting('aep.project_id'::text, true), ''::text)))"


def _declarations():
    statements = []
    for name, (arguments, returns, volatility, language, body) in FUNCTIONS.items():
        statements.append(
            sql.SQL(
                "CREATE FUNCTION aep.{}({}) RETURNS {} LANGUAGE {} {} SET search_path=pg_catalog,pg_temp AS {}"
            ).format(
                sql.Identifier(name),
                sql.SQL(arguments),
                sql.SQL(returns),
                sql.SQL(language),
                sql.SQL("IMMUTABLE" if volatility == "i" else "VOLATILE"),
                sql.Literal(body),
            )
        )
        statements.append(
            sql.SQL("REVOKE ALL ON FUNCTION aep.{}({}) FROM PUBLIC").format(
                sql.Identifier(name), sql.SQL(arguments)
            )
        )
    for table, columns in COLUMNS.items():
        definitions = [
            sql.SQL("{} {}{}").format(
                sql.Identifier(name), sql.SQL(kind), sql.SQL("" if nullable else " NOT NULL")
            )
            for name, kind, nullable, _ in columns
        ]
        definitions += [
            sql.SQL("CONSTRAINT {} {}").format(sql.Identifier(name), sql.SQL(definition))
            for name, definition in CONSTRAINTS[table].items()
        ]
        statements.append(
            sql.SQL("CREATE TABLE aep.{} ({})").format(
                sql.Identifier(table), sql.SQL(",").join(definitions)
            )
        )
        statements.extend(
            (
                sql.SQL("ALTER TABLE aep.{} ENABLE ROW LEVEL SECURITY").format(
                    sql.Identifier(table)
                ),
                sql.SQL("ALTER TABLE aep.{} FORCE ROW LEVEL SECURITY").format(
                    sql.Identifier(table)
                ),
                sql.SQL("REVOKE ALL ON TABLE aep.{} FROM PUBLIC").format(sql.Identifier(table)),
                sql.SQL("CREATE POLICY scoped ON aep.{} USING ({}) WITH CHECK ({})").format(
                    sql.Identifier(table), sql.SQL(PREDICATE), sql.SQL(PREDICATE)
                ),
            )
        )
        for name, function, mask in TRIGGERS[table]:
            action = {23: "INSERT OR UPDATE", 11: "DELETE", 19: "UPDATE", 34: "TRUNCATE"}[mask]
            level = "STATEMENT" if mask == 34 else "ROW"
            statements.append(
                sql.SQL(
                    "CREATE TRIGGER {} BEFORE {} ON aep.{} FOR EACH {} EXECUTE FUNCTION aep.{}()"
                ).format(
                    sql.Identifier(name),
                    sql.SQL(action),
                    sql.Identifier(table),
                    sql.SQL(level),
                    sql.Identifier(function),
                )
            )
    return tuple(statements)


DDL = _declarations()


def _require(value):
    if not value:
        raise ValueError("resource_control_storage")


def verify_schema(connection, owner, runtime):
    """Verify source-owned catalog closure; never create, adopt, repair or grant."""
    _require(type(owner) is str and type(runtime) is str and owner != runtime)
    _require(
        connection.execute(
            "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
            "WHERE n.nspname='aep' AND c.relname LIKE 'resource_control_%' "
            "AND c.relkind IN ('r','p','v','m','f','S') ORDER BY c.relname"
        ).fetchall()
        == [(table,) for table in sorted(TABLES)]
    )
    for table, columns in COLUMNS.items():
        relation = "aep." + table
        _require(
            connection.execute(
                "SELECT relkind,relpersistence,relrowsecurity,relforcerowsecurity,relispartition,pg_get_userbyid(relowner) "
                "FROM pg_class WHERE oid=to_regclass(%s)",
                (relation,),
            ).fetchone()
            == ("r", "p", True, True, False, owner)
        )
        _require(
            connection.execute(
                "SELECT a.attname,t.typname,a.attnotnull,pg_get_expr(d.adbin,d.adrelid,false),a.attidentity,a.attgenerated "
                "FROM pg_attribute a JOIN pg_type t ON t.oid=a.atttypid LEFT JOIN pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum "
                "WHERE a.attrelid=to_regclass(%s) AND a.attnum>0 AND NOT a.attisdropped ORDER BY a.attnum",
                (relation,),
            ).fetchall()
            == [
                (name, "int8" if kind == "bigint" else kind, not nullable, default, "", "")
                for name, kind, nullable, default in columns
            ]
        )
        _require(
            connection.execute(
                "SELECT polname,polcmd,polpermissive,polroles,pg_get_expr(polqual,polrelid,false),pg_get_expr(polwithcheck,polrelid,false) "
                "FROM pg_policy WHERE polrelid=to_regclass(%s) ORDER BY polname",
                (relation,),
            ).fetchall()
            == [("scoped", "*", True, [0], PREDICATE, PREDICATE)]
        )
        _require(
            connection.execute(
                "SELECT a.grantee,a.privilege_type FROM pg_class c,LATERAL aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) a "
                "WHERE c.oid=to_regclass(%s) AND a.grantee<>c.relowner",
                (relation,),
            ).fetchall()
            == []
        )
        _require(
            connection.execute(
                "SELECT col.attname,a.grantee,a.privilege_type FROM pg_attribute col JOIN pg_class c ON c.oid=col.attrelid, "
                "LATERAL aclexplode(col.attacl) a WHERE c.oid=to_regclass(%s) AND a.grantee<>c.relowner",
                (relation,),
            ).fetchall()
            == []
        )
        _require(
            connection.execute(
                "SELECT has_table_privilege(%s,%s,'SELECT'),has_table_privilege(%s,%s,'INSERT'),"
                "has_table_privilege(%s,%s,'UPDATE'),has_table_privilege(%s,%s,'DELETE'),"
                "has_table_privilege(%s,%s,'TRUNCATE'),has_table_privilege(%s,%s,'REFERENCES'),"
                "has_table_privilege(%s,%s,'TRIGGER')",
                (runtime, relation) * 7,
            ).fetchone()
            == (False,) * 7
        )
        _require(
            connection.execute(
                "SELECT conname,pg_get_constraintdef(oid,false),convalidated,conenforced,condeferrable,condeferred "
                "FROM pg_constraint WHERE conrelid=to_regclass(%s) AND contype NOT IN ('n') ORDER BY conname",
                (relation,),
            ).fetchall()
            == [
                (name, definition, True, True, False, False)
                for name, definition in sorted(CONSTRAINTS[table].items())
            ]
        )
        _require(
            connection.execute(
                "SELECT count(*) FROM pg_constraint WHERE conrelid=to_regclass(%s) AND contype='n' "
                "AND (NOT convalidated OR NOT conenforced OR condeferrable OR condeferred)",
                (relation,),
            ).fetchone()
            == (0,)
        )
        unique = sorted(
            name
            for name, definition in CONSTRAINTS[table].items()
            if definition.startswith(("PRIMARY KEY", "UNIQUE"))
        )
        _require(
            connection.execute(
                "SELECT c.conname,i.indisunique,i.indisvalid,i.indisready,i.indislive,i.indimmediate "
                "FROM pg_constraint c JOIN pg_index i ON i.indexrelid=c.conindid "
                "WHERE c.conrelid=to_regclass(%s) AND c.contype IN ('p','u') ORDER BY c.conname",
                (relation,),
            ).fetchall()
            == [(name, True, True, True, True, True) for name in unique]
        )
        _require(
            connection.execute(
                "SELECT count(*) FROM pg_index WHERE indrelid=to_regclass(%s)", (relation,)
            ).fetchone()
            == (len(unique),)
        )
        _require(
            connection.execute(
                "SELECT t.tgname,p.proname,t.tgtype,t.tgenabled,t.tgdeferrable,t.tginitdeferred,t.tgqual IS NULL,t.tgnargs,t.tgattr::text,n.nspname "
                "FROM pg_trigger t JOIN pg_proc p ON p.oid=t.tgfoid JOIN pg_namespace n ON n.oid=p.pronamespace "
                "WHERE t.tgrelid=to_regclass(%s) AND NOT t.tgisinternal ORDER BY t.tgname",
                (relation,),
            ).fetchall()
            == [
                (name, function, mask, "O", False, False, True, 0, "", "aep")
                for name, function, mask in sorted(TRIGGERS[table])
            ]
        )
        _require(
            connection.execute(
                "SELECT count(*) FROM pg_rewrite WHERE ev_class=to_regclass(%s)", (relation,)
            ).fetchone()
            == (0,)
        )
        for name, definition in CONSTRAINTS[table].items():
            if not definition.startswith("FOREIGN KEY"):
                continue
            _require(
                connection.execute(
                    "SELECT n.nspname,p.proname,t.tgtype,t.tgisinternal,t.tgenabled,t.tgdeferrable,t.tginitdeferred,"
                    "t.tgqual IS NULL,t.tgnargs,t.tgattr::text FROM pg_constraint c JOIN pg_trigger t ON t.tgconstraint=c.oid "
                    "JOIN pg_proc p ON p.oid=t.tgfoid JOIN pg_namespace n ON n.oid=p.pronamespace "
                    "WHERE c.conrelid=to_regclass(%s) AND c.conname=%s ORDER BY p.proname",
                    (relation, name),
                ).fetchall()
                == [
                    ("pg_catalog", function, mask, True, "O", False, False, True, 0, "")
                    for function, mask in (
                        ("RI_FKey_check_ins", 5),
                        ("RI_FKey_check_upd", 17),
                        ("RI_FKey_noaction_del", 9),
                        ("RI_FKey_noaction_upd", 17),
                    )
                ]
            )
    for name, (arguments, returns, volatility, language, body) in FUNCTIONS.items():
        signature = "aep." + name + "(" + arguments + ")"
        _require(
            connection.execute(
                "SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace "
                "WHERE n.nspname='aep' AND p.proname=%s",
                (name,),
            ).fetchone()
            == (1,)
        )
        _require(
            connection.execute(
                "SELECT p.prosrc,p.prosecdef,p.proconfig,p.provolatile,p.prorettype::regtype::text,l.lanname,pg_get_userbyid(p.proowner),"
                "p.proargnames,p.proisstrict,p.proretset,p.proleakproof,p.proparallel,p.pronargdefaults "
                "FROM pg_proc p JOIN pg_language l ON l.oid=p.prolang WHERE p.oid=to_regprocedure(%s)",
                (signature,),
            ).fetchone()
            == (
                body,
                False,
                ["search_path=pg_catalog, pg_temp"],
                volatility,
                returns,
                language,
                owner,
                None,
                False,
                False,
                False,
                "u",
                0,
            )
        )
        _require(
            connection.execute(
                "SELECT a.grantee,a.privilege_type FROM pg_proc p,LATERAL aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a "
                "WHERE p.oid=to_regprocedure(%s) AND a.grantee<>p.proowner",
                (signature,),
            ).fetchall()
            == []
        )
        _require(
            connection.execute(
                "SELECT has_function_privilege(%s,%s,'EXECUTE')", (runtime, signature)
            ).fetchone()
            == (False,)
        )
