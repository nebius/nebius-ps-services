"""Fixed PostgreSQL invariant owners; SQL checks custody, never claims JCS proof."""

from ai_support.task_context.schema import LIMITS_JSON, SQL_PRIMITIVES, TABLE_BYTES, TABLE_FIELDS

# Catalog verification compares these exact source bodies and signatures.
FUNCTIONS = dict(SQL_PRIMITIVES)


def function(name, args, result, body):
    FUNCTIONS[name] = (args, result, body.strip())


function(
    "task_context_proposal",
    "proposal jsonb",
    "void",
    """
DECLARE claim jsonb; ref jsonb; kinds constant text[]:=ARRAY['observation','hypothesis','negative_finding','contradiction','question','next_work'];
BEGIN
 PERFORM aep.task_context_closed(proposal,ARRAY['schema_version','expected_revision','claims','supersedes_claim_ids']);
 PERFORM aep.task_context_integer(proposal->'schema_version',1,1);
 PERFORM aep.task_context_integer(proposal->'expected_revision',0,9007199254740991);
 IF jsonb_typeof(proposal->'claims') IS DISTINCT FROM 'array' OR jsonb_typeof(proposal->'supersedes_claim_ids') IS DISTINCT FROM 'array'
 THEN PERFORM aep.task_context_fail('shape_rejected'); END IF;
 IF jsonb_array_length(proposal->'claims')>40 OR jsonb_array_length(proposal->'supersedes_claim_ids')>40
 THEN PERFORM aep.task_context_fail('shape_rejected'); END IF;
 IF (SELECT count(DISTINCT value->>'claim_id') FROM jsonb_array_elements(proposal->'claims'))!=jsonb_array_length(proposal->'claims')
 OR (SELECT count(DISTINCT value) FROM jsonb_array_elements(proposal->'supersedes_claim_ids'))!=jsonb_array_length(proposal->'supersedes_claim_ids')
 THEN PERFORM aep.task_context_fail('shape_rejected'); END IF;
 FOR claim IN SELECT value FROM jsonb_array_elements(proposal->'claims') LOOP
  PERFORM aep.task_context_closed(claim,ARRAY['claim_id','kind','text','evidence_refs','assessment']);
  IF jsonb_typeof(claim->'claim_id') IS DISTINCT FROM 'string' OR claim->>'claim_id' !~ '^[A-Za-z0-9_-]{1,128}$'
  OR jsonb_typeof(claim->'kind') IS DISTINCT FROM 'string' OR NOT (claim->>'kind'=ANY(kinds))
  OR jsonb_typeof(claim->'text') IS DISTINCT FROM 'string' OR length(claim->>'text') NOT BETWEEN 1 AND 2000
  OR claim->>'assessment' IS DISTINCT FROM 'unverified' OR jsonb_typeof(claim->'evidence_refs') IS DISTINCT FROM 'array'
  THEN PERFORM aep.task_context_fail('shape_rejected'); END IF;
  IF jsonb_array_length(claim->'evidence_refs')>20 OR
  (SELECT count(DISTINCT value) FROM jsonb_array_elements(claim->'evidence_refs'))!=jsonb_array_length(claim->'evidence_refs')
  THEN PERFORM aep.task_context_fail('shape_rejected'); END IF;
  FOR ref IN SELECT value FROM jsonb_array_elements(claim->'evidence_refs') LOOP
   IF jsonb_typeof(ref) IS DISTINCT FROM 'string' OR ref#>>'{}' !~ '^[A-Za-z0-9_-]{1,128}$'
   THEN PERFORM aep.task_context_fail('shape_rejected'); END IF;
  END LOOP;
 END LOOP;
 FOR ref IN SELECT value FROM jsonb_array_elements(proposal->'supersedes_claim_ids') LOOP
  IF jsonb_typeof(ref) IS DISTINCT FROM 'string' OR ref#>>'{}' !~ '^[A-Za-z0-9_-]{1,128}$'
  THEN PERFORM aep.task_context_fail('shape_rejected'); END IF;
 END LOOP;
END
""",
)
function(
    "task_context_snapshot",
    "h aep.task_context_heads",
    "jsonb",
    """
BEGIN
 RETURN h.payload || jsonb_build_object(
 'original_launch_bytes',aep.task_context_encode(h.original_launch_bytes),
 'current_binding_bytes',aep.task_context_encode(h.current_binding_bytes),
 'permission_receipt_bytes',aep.task_context_encode(h.permission_receipt_bytes),
 'original_bounds_bytes',aep.task_context_encode(h.original_bounds_bytes),
 'current_bounds_bytes',aep.task_context_encode(h.current_bounds_bytes));
END
""",
)
function(
    "task_context_immutable",
    "",
    "trigger",
    """
BEGIN PERFORM aep.task_context_fail('authority_unavailable'); RETURN NULL; END
""",
)

# Only fixed source-known columns are excluded; caller metadata cannot select a
# projection or alter its byte-accounting rule.
_branches = []
for _table in TABLE_FIELDS:
    if _table == "task_context_heads":
        continue
    _excluded = (*TABLE_BYTES[_table], "counted_bytes")
    _sum = "+".join("octet_length(NEW." + name + ")" for name in TABLE_BYTES[_table])
    _branches.append(
        "WHEN '"
        + _table
        + "' THEN projection:=to_jsonb(NEW)-ARRAY["
        + ",".join("'" + name + "'" for name in _excluded)
        + "]; charge:="
        + _sum
        + "+octet_length(NEW.metadata_bytes);"
    )
function(
    "task_context_row_guard",
    "",
    "trigger",
    """
DECLARE projection jsonb; charge bigint; h aep.task_context_heads; r aep.task_context_input_receipts;
 a aep.task_working_state_admissions; value jsonb; expected jsonb; p jsonb; member text; claim_position integer; exact_claim bytea;
BEGIN
 PERFORM aep.task_context_owner();
 CASE TG_TABLE_NAME
 """
    + "\n".join(_branches)
    + """
 ELSE PERFORM aep.task_context_fail('shape_rejected');
 END CASE;
 IF charge>268435456 OR charge<1 THEN PERFORM aep.task_context_fail('bounded_profile_exceeded'); END IF;
 IF NEW.counted_bytes IS DISTINCT FROM charge OR aep.task_context_json(NEW.metadata_bytes,16777216) IS DISTINCT FROM projection
 THEN PERFORM aep.task_context_fail('input_binding_mismatch'); END IF;
 SELECT * INTO h FROM aep.task_context_heads WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id
 AND run_id=NEW.run_id AND task_id=NEW.task_id AND principal_id=NEW.principal_id FOR UPDATE;
 IF NOT FOUND THEN PERFORM aep.task_context_fail('authority_unavailable'); END IF;
 IF TG_TABLE_NAME='task_context_input_receipts' THEN
  IF EXISTS (SELECT 1 FROM aep.task_context_input_receipts WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id AND run_id=NEW.run_id AND task_id=NEW.task_id AND receipt_id=NEW.receipt_id) THEN PERFORM aep.task_context_fail('shape_rejected'); END IF;
  value:=aep.task_context_json(NEW.original_receipt_bytes,16777216);
  expected:=NEW.payload-'original_receipt_sha256' || jsonb_build_object('binding_bytes',aep.task_context_encode(NEW.binding_bytes),'input_manifest_bytes',aep.task_context_encode(NEW.input_manifest_bytes));
  IF value IS DISTINCT FROM expected OR value->>'receipt_id' IS DISTINCT FROM NEW.receipt_id
  OR value->'scope' IS DISTINCT FROM h.payload->'scope'
  OR encode(sha256(NEW.original_receipt_bytes),'hex') IS DISTINCT FROM NEW.payload->>'original_receipt_sha256'
  OR encode(sha256(NEW.binding_bytes),'hex') IS DISTINCT FROM value->>'binding_sha256'
  OR encode(sha256(NEW.input_manifest_bytes),'hex') IS DISTINCT FROM value->>'input_manifest_sha256'
  THEN PERFORM aep.task_context_fail('input_closure_unavailable'); END IF;
  PERFORM aep.task_context_members(NEW,aep.task_context_bounds(h.original_bounds_bytes,h.original_bounds_bytes));
 ELSIF TG_TABLE_NAME='task_context_input_members' THEN
  IF EXISTS (SELECT 1 FROM aep.task_context_input_members WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id AND run_id=NEW.run_id AND task_id=NEW.task_id AND receipt_id=NEW.receipt_id AND member_id=NEW.member_id) THEN PERFORM aep.task_context_fail('shape_rejected'); END IF;
  IF EXISTS (SELECT 1 FROM aep.task_context_input_receipts WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id AND run_id=NEW.run_id AND task_id=NEW.task_id AND receipt_id=NEW.receipt_id)
  THEN PERFORM aep.task_context_fail('input_closure_unavailable'); END IF;
  value:=aep.task_context_json(NEW.member_bytes,16777216);
  member:=aep.task_context_frame('aep.task-context-member.v1',ARRAY[
   NEW.source_scope->>'tenant_id',NEW.source_scope->>'application_project_id',NEW.source_scope->>'run_id',NEW.source_scope->>'task_id',
   NEW.source_scope->>'principal_id',NEW.source_scope->>'execution_epoch',NEW.source_scope->>'recovery_generation',
   NEW.source_receipt_id,NEW.source_receipt_sha256,NEW.local_node_id],true);
  IF member IS DISTINCT FROM NEW.member_id OR encode(sha256(NEW.member_bytes),'hex') IS DISTINCT FROM NEW.member_sha256
  OR NEW.member_kind NOT IN ('root','dependency','inherited_receipt')
  THEN PERFORM aep.task_context_fail('input_closure_unavailable'); END IF;
 ELSIF TG_TABLE_NAME='task_working_state_admissions' THEN
  PERFORM aep.task_context_admission_guard(NEW,h);
 ELSIF TG_TABLE_NAME='task_working_claim_versions' THEN
  SELECT * INTO a FROM aep.task_working_state_admissions WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id
   AND run_id=NEW.run_id AND task_id=NEW.task_id AND principal_id=NEW.principal_id AND receipt_id=NEW.admission_id;
  IF NOT FOUND THEN PERFORM aep.task_context_fail('input_binding_mismatch'); END IF;
  p:=aep.task_context_json(a.canonical_proposal_bytes,1048576);
  SELECT v,position::integer INTO expected,claim_position FROM jsonb_array_elements(p->'claims') WITH ORDINALITY AS selected(v,position) WHERE v->>'claim_id'=NEW.claim_id;
  exact_claim:=(aep.task_context_claim_bytes(a.canonical_proposal_bytes))[claim_position];
  value:=aep.task_context_json(NEW.claim_bytes,1048576);
  IF expected IS NULL OR expected IS DISTINCT FROM value OR NEW.claim_bytes IS DISTINCT FROM exact_claim OR NEW.revision!=a.revision OR NEW.input_receipt_id!=a.input_receipt_id
  OR NEW.payload IS DISTINCT FROM jsonb_build_object('claim_sha256',encode(sha256(NEW.claim_bytes),'hex'),
   'input_receipt_sha256',a.payload->>'input_receipt_sha256','full_lineage_sha256',a.payload->>'full_lineage_sha256','assessment','unverified')
  THEN PERFORM aep.task_context_fail('input_binding_mismatch'); END IF;
 ELSE
  SELECT * INTO a FROM aep.task_working_state_admissions WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id
   AND run_id=NEW.run_id AND task_id=NEW.task_id AND principal_id=NEW.principal_id AND receipt_id=NEW.admission_id;
  IF NOT FOUND OR NEW.revision!=a.revision OR NEW.input_receipt_id!=a.input_receipt_id
  OR NEW.payload IS DISTINCT FROM aep.task_context_refresh_payload(a)
  THEN PERFORM aep.task_context_fail('input_binding_mismatch'); END IF;
 END IF;
 RETURN NEW;
END
""",
)
function(
    "task_context_claim_bytes",
    "raw bytea",
    "bytea[]",
    """
DECLARE result bytea[]:=ARRAY[]::bytea[]; i integer:=11; start_at integer; depth integer:=0; quoted boolean:=false; escaped boolean:=false; c integer;
BEGIN
 IF substring(raw FROM 1 FOR 11)!=convert_to('{"claims":[','UTF8') THEN PERFORM aep.task_context_fail('shape_rejected'); END IF;
 WHILE i<octet_length(raw) LOOP
  c:=get_byte(raw,i);
  IF quoted THEN
   IF escaped THEN escaped:=false; ELSIF c=92 THEN escaped:=true; ELSIF c=34 THEN quoted:=false; END IF;
  ELSIF c=34 THEN quoted:=true;
  ELSIF c=123 THEN IF depth=0 THEN start_at:=i; END IF; depth:=depth+1;
  ELSIF c=125 THEN
   depth:=depth-1;
   IF depth=0 THEN result:=array_append(result,substring(raw FROM start_at+1 FOR i-start_at+1)); END IF;
  ELSIF c=93 AND depth=0 THEN EXIT;
  END IF;
  IF cardinality(result)>40 THEN PERFORM aep.task_context_fail('bounded_profile_exceeded'); END IF;
  i:=i+1;
 END LOOP;
 RETURN result;
END
""",
)
function(
    "task_context_refresh_payload",
    "a aep.task_working_state_admissions",
    "jsonb",
    """
DECLARE snapshot jsonb; proposed jsonb; active jsonb; pins jsonb;
BEGIN
 snapshot:=aep.task_context_json(a.p1_snapshot_bytes,16777216);
 proposed:=aep.task_context_json(a.canonical_proposal_bytes,1048576);
 SELECT coalesce(jsonb_agg(id ORDER BY id),'[]'::jsonb) INTO active FROM (
 SELECT value#>>'{}' id FROM jsonb_array_elements(snapshot->'active_claim_ids')
 WHERE NOT (proposed->'supersedes_claim_ids' ? (value#>>'{}'))
 UNION SELECT value->>'claim_id' FROM jsonb_array_elements(proposed->'claims')
 ) ids;
 SELECT coalesce(jsonb_agg(jsonb_build_object('claim_id',c.claim_id,'claim_sha256',c.payload->>'claim_sha256') ORDER BY c.claim_id),'[]'::jsonb)
 INTO pins FROM aep.task_working_claim_versions c WHERE c.tenant_id=a.tenant_id AND c.application_project_id=a.application_project_id
 AND c.run_id=a.run_id AND c.task_id=a.task_id AND c.principal_id=a.principal_id AND active ? c.claim_id;
 IF jsonb_array_length(pins)!=jsonb_array_length(active) THEN PERFORM aep.task_context_fail('input_closure_unavailable'); END IF;
 RETURN jsonb_build_object('original_launch_sha256',snapshot->>'original_launch_sha256',
 'current_binding_sha256',snapshot->>'current_binding_sha256','p1_snapshot_sha256',a.payload->>'p1_snapshot_sha256',
 'input_receipt_sha256',a.payload->>'input_receipt_sha256','full_lineage_sha256',a.payload->>'full_lineage_sha256',
 'active_claims',pins,'context_revision',a.revision,'progress_sequence',snapshot->'progress_sequence','disposition','blocked_required_state');
END
""",
)
function(
    "task_context_admission_guard",
    "a aep.task_working_state_admissions, h aep.task_context_heads",
    "void",
    """
DECLARE p jsonb; snapshot jsonb; r aep.task_context_input_receipts; limits jsonb; claim jsonb; target text;
 expected jsonb; scope jsonb; rid text; lineage text; active_count integer; existing aep.task_working_claim_versions;
BEGIN
 p:=aep.task_context_json(a.canonical_proposal_bytes,1048576); PERFORM aep.task_context_proposal(p);
 IF aep.task_context_json(a.original_proposal_bytes,1048576) IS DISTINCT FROM p
 THEN PERFORM aep.task_context_fail('shape_rejected'); END IF;
 scope:=h.payload->'scope';
 IF h.payload->>'closed' IS DISTINCT FROM 'false' OR (scope->>'execution_epoch')::bigint!=a.execution_epoch
 OR scope->>'recovery_generation' IS DISTINCT FROM a.recovery_generation
 OR NOT aep.task_context_scope(a.tenant_id,a.application_project_id,a.principal_id)
 OR clock_timestamp()>=(aep.task_context_json(h.original_launch_bytes,1048576)->'budget'->>'deadline')::timestamptz
 THEN PERFORM aep.task_context_fail('authority_unavailable'); END IF;
 IF (p->>'expected_revision')::bigint!=(h.payload->>'context_revision')::bigint OR a.revision!=(h.payload->>'context_revision')::bigint+1
 THEN PERFORM aep.task_context_fail('revision_conflict'); END IF;
 snapshot:=aep.task_context_json(a.p1_snapshot_bytes,16777216);
 IF snapshot IS DISTINCT FROM aep.task_context_snapshot(h) THEN PERFORM aep.task_context_fail('input_binding_mismatch'); END IF;
 SELECT * INTO r FROM aep.task_context_input_receipts WHERE tenant_id=a.tenant_id AND application_project_id=a.application_project_id
 AND run_id=a.run_id AND task_id=a.task_id AND principal_id=a.principal_id AND receipt_id=a.input_receipt_id;
 IF NOT FOUND THEN PERFORM aep.task_context_fail('input_closure_unavailable'); END IF;
 IF r.payload->'scope' IS DISTINCT FROM scope OR r.binding_bytes IS DISTINCT FROM h.current_binding_bytes
 OR r.payload->>'launch_sha256' IS DISTINCT FROM h.payload->>'original_launch_sha256'
 OR r.payload->>'producer_execution_id' IS DISTINCT FROM h.payload->>'producer_execution_id'
 OR r.payload->>'input_manifest_id' IS DISTINCT FROM h.payload->>'input_manifest_id'
 OR r.payload->'sealed_revision' IS DISTINCT FROM h.payload->'input_sealed_revision'
 THEN PERFORM aep.task_context_fail('input_binding_mismatch'); END IF;
 limits:=aep.task_context_bounds(h.original_bounds_bytes,h.current_bounds_bytes);
 PERFORM aep.task_context_work(p,(limits->>'json_depth')::integer,(limits->>'json_nodes')::integer);
 IF greatest(octet_length(h.original_launch_bytes),octet_length(h.current_binding_bytes),octet_length(h.permission_receipt_bytes),octet_length(h.original_bounds_bytes),octet_length(h.current_bounds_bytes))>(limits->>'head_byte_field_bytes')::bigint THEN PERFORM aep.task_context_fail('bounded_profile_exceeded'); END IF;
 IF octet_length(a.original_proposal_bytes)>(limits->>'proposal_original_bytes')::bigint
 OR octet_length(a.canonical_proposal_bytes)>(limits->>'proposal_canonical_bytes')::bigint
 OR octet_length(a.receipt_bytes)>(limits->>'receipt_bytes')::bigint
 OR length(a.idempotency_key)>(limits->>'idempotency_key_max_characters')::bigint
 OR a.idempotency_key !~ '^[A-Za-z0-9_-]{1,128}$'
 OR jsonb_array_length(p->'claims')>(limits->>'claims_per_proposal')::bigint
 OR jsonb_array_length(p->'supersedes_claim_ids')>(limits->>'supersessions_per_proposal')::bigint
 OR (h.payload->>'accepted_admissions')::bigint >= (limits->>'accepted_admissions_lifetime')::bigint
 THEN PERFORM aep.task_context_fail('bounded_profile_exceeded'); END IF;
 PERFORM aep.task_context_members(r,limits);
 FOR target IN SELECT value#>>'{}' FROM jsonb_array_elements(p->'supersedes_claim_ids') LOOP
  IF NOT (h.payload->'active_claim_ids' ? target) THEN PERFORM aep.task_context_fail('supersession_unavailable'); END IF;
  SELECT * INTO existing FROM aep.task_working_claim_versions WHERE tenant_id=a.tenant_id AND application_project_id=a.application_project_id
   AND run_id=a.run_id AND task_id=a.task_id AND principal_id=a.principal_id AND claim_id=target;
  IF NOT FOUND THEN PERFORM aep.task_context_fail('supersession_unavailable'); END IF;
  IF aep.task_context_json(existing.claim_bytes,1048576)->>'kind' IN ('negative_finding','contradiction','next_work')
  THEN PERFORM aep.task_context_fail('protected_claim_unresolved'); END IF;
 END LOOP;
 FOR claim IN SELECT value FROM jsonb_array_elements(p->'claims') LOOP
  IF EXISTS (SELECT 1 FROM aep.task_working_claim_versions WHERE tenant_id=a.tenant_id AND application_project_id=a.application_project_id
   AND run_id=a.run_id AND task_id=a.task_id AND claim_id=claim->>'claim_id')
  THEN PERFORM aep.task_context_fail('claim_identity_conflict'); END IF;
  IF length(claim->>'text')>(limits->>'claim_characters')::bigint OR jsonb_array_length(claim->'evidence_refs')>(limits->>'evidence_refs_per_claim')::bigint
  THEN PERFORM aep.task_context_fail('bounded_profile_exceeded'); END IF;
  IF EXISTS (SELECT 1 FROM jsonb_array_elements(claim->'evidence_refs') ref WHERE NOT EXISTS (
   SELECT 1 FROM jsonb_array_elements(r.payload->'citation_bindings') alias WHERE alias->>'evidence_ref'=ref#>>'{}'))
  THEN PERFORM aep.task_context_fail('input_closure_unavailable'); END IF;
 END LOOP;
 active_count:=jsonb_array_length(h.payload->'active_claim_ids')-jsonb_array_length(p->'supersedes_claim_ids')+jsonb_array_length(p->'claims');
 IF active_count>(limits->>'active_claims')::integer THEN PERFORM aep.task_context_fail('bounded_profile_exceeded'); END IF;
 rid:=aep.task_context_frame('aep.task-working-state-receipt.v1',ARRAY['working_state_append',a.tenant_id,a.application_project_id,a.run_id,a.task_id,a.principal_id,a.execution_epoch::text,a.recovery_generation,a.idempotency_key,encode(sha256(a.canonical_proposal_bytes),'hex')],false);
 expected:=jsonb_build_object('task_id',a.task_id,'receipt_id',rid,'revision',a.revision,'outcome','accepted','brief_id',NULL,'context_manifest_id',NULL,'context_status','blocked_required_state');
 IF rid IS DISTINCT FROM a.receipt_id OR aep.task_context_json(a.receipt_bytes,16384) IS DISTINCT FROM expected
 THEN PERFORM aep.task_context_fail('input_binding_mismatch'); END IF;
 -- Fixed closed ASCII-digest framing only; no generic JSON canonicalizer.
 lineage:=encode(sha256(convert_to('{"input_receipt_sha256":"'||encode(sha256(r.original_receipt_bytes),'hex')||'","kind":"task-working-state-lineage-v1","p1_snapshot_sha256":"'||encode(sha256(a.p1_snapshot_bytes),'hex')||'"}','UTF8')),'hex');
 expected:=jsonb_build_object('canonical_proposal_sha256',encode(sha256(a.canonical_proposal_bytes),'hex'),
  'p1_snapshot_sha256',encode(sha256(a.p1_snapshot_bytes),'hex'),'input_receipt_sha256',encode(sha256(r.original_receipt_bytes),'hex'),
  'full_lineage_sha256',lineage,'new_claim_ids',(SELECT coalesce(jsonb_agg(v->'claim_id'),'[]'::jsonb) FROM jsonb_array_elements(p->'claims') v),
  'supersedes_claim_ids',p->'supersedes_claim_ids','receipt_sha256',encode(sha256(a.receipt_bytes),'hex'));
 IF a.payload IS DISTINCT FROM expected THEN PERFORM aep.task_context_fail('input_binding_mismatch'); END IF;
END
""",
)
function(
    "task_context_members",
    "root aep.task_context_input_receipts, limits jsonb",
    "void",
    """
DECLARE queue jsonb; item jsonb; receipt jsonb; original bytea; pin text; seen jsonb:='{}'; identities jsonb:='{}';
 nodes jsonb; roots jsonb; node jsonb; dep jsonb; parent jsonb; edge jsonb; alias jsonb; refs jsonb;
 reachable text[]; pending text[]; key text; target text; mid text; source_key text; source_scope jsonb;
 m aep.task_context_input_members; declared text[]:=ARRAY[]::text[]; total integer:=0;
 n integer; depth integer; current_count integer; max_depth integer; visited text[]; repeated boolean;
 total_nodes bigint:=0; total_edges bigint:=0; total_dependencies bigint:=0; total_citations bigint:=0;
 members_size bigint; outgoing jsonb; degrees jsonb; depths jsonb;
 retained jsonb:='{}'; parent_links jsonb:='{}'; parent_pin text; source_pin text; descendant text;
BEGIN
 queue:=jsonb_build_array(jsonb_build_object('raw',aep.task_context_encode(root.original_receipt_bytes),'depth',1));
 WHILE jsonb_array_length(queue)>0 LOOP
  item:=queue->0; queue:=queue-0; depth:=(item->>'depth')::integer;
  IF depth>(limits->>'inherited_levels')::integer THEN PERFORM aep.task_context_fail('bounded_profile_exceeded'); END IF;
  original:=aep.task_context_binary(item->>'raw',16777216); pin:=encode(sha256(original),'hex');
  repeated:=seen ? pin;
  IF repeated AND (seen->>pin)::integer>=depth THEN CONTINUE; END IF;
  seen:=seen || jsonb_build_object(pin,depth);
  receipt:=aep.task_context_json(original,16777216); source_scope:=receipt->'scope';
  IF repeated THEN
   FOR parent IN SELECT value FROM jsonb_array_elements(receipt->'inherited_receipts') LOOP
    queue:=queue || jsonb_build_array(jsonb_build_object('raw',parent->>'original_receipt_bytes','depth',depth+1));
   END LOOP;
   CONTINUE;
  END IF;
  total_nodes:=total_nodes+aep.task_context_work(receipt,(limits->>'json_depth')::integer,(limits->>'json_nodes')::integer);
  PERFORM aep.task_context_closed(receipt,ARRAY['schema_version','receipt_id','scope','producer_execution_id','binding_bytes','binding_sha256','launch_sha256','input_manifest_id','input_manifest_bytes','input_manifest_sha256','collector_profile_sha256','ordered_roots','dependencies','membership_edges','inherited_receipts','citation_bindings','sealed_revision']);
  PERFORM aep.task_context_integer(receipt->'schema_version',1,1);
  FOREACH key IN ARRAY ARRAY['ordered_roots','dependencies','membership_edges','inherited_receipts','citation_bindings'] LOOP
   IF jsonb_typeof(receipt->key) IS DISTINCT FROM 'array' THEN PERFORM aep.task_context_fail('shape_rejected'); END IF;
  END LOOP;
  total_edges:=total_edges+jsonb_array_length(receipt->'membership_edges');
  total_dependencies:=total_dependencies+jsonb_array_length(receipt->'dependencies');
  total_citations:=total_citations+jsonb_array_length(receipt->'citation_bindings');
  IF total_nodes>(limits->>'json_nodes')::bigint OR total_edges>(limits->>'closure_edges')::bigint OR total_dependencies>(limits->>'closure_dependencies')::bigint OR total_citations>(limits->>'citation_bindings')::bigint THEN PERFORM aep.task_context_fail('bounded_profile_exceeded'); END IF;
  PERFORM aep.task_context_integer(receipt->'sealed_revision',0,9007199254740991);
  PERFORM aep.task_context_text(receipt->'receipt_id',128,true);
  PERFORM aep.task_context_text(receipt->'producer_execution_id',128,true);
  PERFORM aep.task_context_text(receipt->'input_manifest_id',512,false);
  PERFORM aep.task_context_digest(receipt->'launch_sha256');
  PERFORM aep.task_context_digest(receipt->'collector_profile_sha256');
  PERFORM aep.task_context_closed(source_scope,ARRAY['tenant_id','application_project_id','run_id','task_id','principal_id','execution_epoch','recovery_generation']);
  FOREACH key IN ARRAY ARRAY['tenant_id','application_project_id','run_id','task_id','principal_id','recovery_generation'] LOOP
   PERFORM aep.task_context_text(source_scope->key,512,false);
  END LOOP;
  PERFORM aep.task_context_integer(source_scope->'execution_epoch',1,9007199254740991);
  source_key:=source_scope::text || ':' || (receipt->>'receipt_id');
  IF identities ? source_key AND identities->>source_key!=pin THEN PERFORM aep.task_context_fail('input_closure_unavailable'); END IF;
  identities:=identities || jsonb_build_object(source_key,pin);
  IF encode(sha256(aep.task_context_binary(receipt->>'binding_bytes',1048576)),'hex') IS DISTINCT FROM receipt->>'binding_sha256'
  OR encode(sha256(aep.task_context_binary(receipt->>'input_manifest_bytes',1048576)),'hex') IS DISTINCT FROM receipt->>'input_manifest_sha256'
  THEN PERFORM aep.task_context_fail('input_closure_unavailable'); END IF;
  node:=aep.task_context_json(aep.task_context_binary(receipt->>'binding_bytes',1048576),1048576);
  PERFORM aep.task_context_binding(node);
  IF node-ARRAY['audience_id','objective_revision','project_authorization_revision','case_id','generation'] IS DISTINCT FROM source_scope THEN PERFORM aep.task_context_fail('input_binding_mismatch'); END IF;
  node:=aep.task_context_json(aep.task_context_binary(receipt->>'input_manifest_bytes',1048576),1048576);
  PERFORM aep.task_context_closed(node,ARRAY['schema_version','input_manifest_id','producer_execution_id','binding_sha256','ordered_inputs']);
  PERFORM aep.task_context_integer(node->'schema_version',1,1);
  PERFORM aep.task_context_text(node->'producer_execution_id',128,true);
  IF node->'ordered_inputs' IS DISTINCT FROM receipt->'ordered_roots'
  OR node->>'input_manifest_id' IS DISTINCT FROM receipt->>'input_manifest_id'
  OR node->>'producer_execution_id' IS DISTINCT FROM receipt->>'producer_execution_id'
  OR node->>'binding_sha256' IS DISTINCT FROM receipt->>'binding_sha256'
  THEN PERFORM aep.task_context_fail('input_closure_unavailable'); END IF;
  retained:=retained || jsonb_build_object(pin,receipt); parent_links:=parent_links || jsonb_build_object(pin,'[]'::jsonb);
  nodes:='{}'; roots:='[]'; n:=0;
  FOR node IN SELECT value FROM jsonb_array_elements(receipt->'ordered_roots') LOOP
   PERFORM aep.task_context_closed(node,ARRAY['input_id','original_bytes_sha256','wire_position','trust_channel']);
   key:=aep.task_context_text(node->'input_id',128,true);
   PERFORM aep.task_context_digest(node->'original_bytes_sha256');
   IF aep.task_context_text(node->'trust_channel',32,false) NOT IN ('instruction','user','tool','evidence','working_state') THEN PERFORM aep.task_context_fail('shape_rejected'); END IF;
   IF nodes ? key OR key !~ '^[A-Za-z0-9_-]{1,128}$' OR aep.task_context_integer(node->'wire_position',0,9007199254740991)!=n
   THEN PERFORM aep.task_context_fail('input_closure_unavailable'); END IF;
   nodes:=nodes || jsonb_build_object(key,jsonb_build_object('kind','root','value',node)); roots:=roots || jsonb_build_array(key); n:=n+1;
  END LOOP;
  FOR node IN SELECT value FROM jsonb_array_elements(receipt->'dependencies') LOOP
   PERFORM aep.task_context_closed(node,ARRAY['dependency_id','reference','producer_manifest_id']);
   key:=aep.task_context_text(node->'dependency_id',128,true);
   IF node->'producer_manifest_id'!='null'::jsonb THEN PERFORM aep.task_context_text(node->'producer_manifest_id',128,true); END IF;
   dep:=node->'reference';
   PERFORM aep.task_context_closed(dep,ARRAY['issuer_id','domain','tenant_id','object_id','revision_id','content_digest','authorization_dependency_id','authorization_epoch','recorded_from_seq','recovery_generation','application_project_id']);
   FOREACH target IN ARRAY ARRAY['issuer_id','tenant_id','object_id','revision_id','authorization_dependency_id','recovery_generation','application_project_id'] LOOP PERFORM aep.task_context_text(dep->target,512,false); END LOOP;
   IF aep.task_context_text(dep->'domain',32,false) NOT IN ('application','knowledge','memory') THEN PERFORM aep.task_context_fail('shape_rejected'); END IF;
   PERFORM aep.task_context_digest(dep->'content_digest');
   PERFORM aep.task_context_integer(dep->'authorization_epoch',0,9007199254740991);
   PERFORM aep.task_context_integer(dep->'recorded_from_seq',1,9007199254740991);
   IF nodes ? key OR key !~ '^[A-Za-z0-9_-]{1,128}$' THEN PERFORM aep.task_context_fail('input_closure_unavailable'); END IF;
   nodes:=nodes || jsonb_build_object(key,jsonb_build_object('kind','dependency','value',node));
  END LOOP;
  FOR parent IN SELECT value FROM jsonb_array_elements(receipt->'inherited_receipts') LOOP
   PERFORM aep.task_context_closed(parent,ARRAY['receipt_id','original_bytes_sha256','original_receipt_bytes']);
   key:=aep.task_context_text(parent->'receipt_id',128,true);
   IF nodes ? key OR encode(sha256(aep.task_context_binary(parent->>'original_receipt_bytes',16777216)),'hex') IS DISTINCT FROM parent->>'original_bytes_sha256'
   THEN PERFORM aep.task_context_fail('input_closure_unavailable'); END IF;
   parent_pin:=parent->>'original_bytes_sha256';
   parent_links:=jsonb_set(parent_links,ARRAY[pin],parent_links->pin || jsonb_build_array(parent_pin));
   dep:=aep.task_context_json(aep.task_context_binary(parent->>'original_receipt_bytes',16777216),16777216);
   IF dep->>'receipt_id' IS DISTINCT FROM key THEN PERFORM aep.task_context_fail('input_closure_unavailable'); END IF;
   nodes:=nodes || jsonb_build_object(key,jsonb_build_object('kind','inherited_receipt','value',parent));
   queue:=queue || jsonb_build_array(jsonb_build_object('raw',parent->>'original_receipt_bytes','depth',depth+1));
  END LOOP;
  IF jsonb_array_length(receipt->'dependencies')>(limits->>'closure_dependencies')::integer
  OR jsonb_array_length(receipt->'membership_edges')>(limits->>'closure_edges')::integer
  OR jsonb_array_length(receipt->'citation_bindings')>(limits->>'citation_bindings')::integer
  THEN PERFORM aep.task_context_fail('bounded_profile_exceeded'); END IF;
  refs:='{}';
  FOR alias IN SELECT value FROM jsonb_array_elements(receipt->'citation_bindings') LOOP
   PERFORM aep.task_context_closed(alias,ARRAY['evidence_ref','dependency_id']);
   key:=aep.task_context_text(alias->'evidence_ref',128,true); target:=aep.task_context_text(alias->'dependency_id',128,true);
   IF refs ? key OR nodes->target->>'kind' IS DISTINCT FROM 'dependency' THEN PERFORM aep.task_context_fail('input_closure_unavailable'); END IF;
   refs:=refs || jsonb_build_object(key,target);
  END LOOP;
  refs:='{}'; outgoing:='{}'; degrees:='{}'; depths:='{}';
  FOR key IN SELECT jsonb_object_keys(nodes) LOOP degrees:=degrees || jsonb_build_object(key,0); END LOOP;
  reachable:=ARRAY(SELECT value#>>'{}' FROM jsonb_array_elements(roots));
  FOR edge IN SELECT value FROM jsonb_array_elements(receipt->'membership_edges') LOOP
   PERFORM aep.task_context_closed(edge,ARRAY['from_id','to_id']);
   PERFORM aep.task_context_text(edge->'from_id',128,true); PERFORM aep.task_context_text(edge->'to_id',128,true);
   IF NOT (nodes ? (edge->>'from_id')) OR NOT (nodes ? (edge->>'to_id')) OR refs ? edge::text
   THEN PERFORM aep.task_context_fail('input_closure_unavailable'); END IF;
   refs:=refs || jsonb_build_object(edge::text,true);
   outgoing:=jsonb_set(outgoing,ARRAY[edge->>'from_id'],coalesce(outgoing->(edge->>'from_id'),'[]'::jsonb)||jsonb_build_array(edge->>'to_id'));
   degrees:=jsonb_set(degrees,ARRAY[edge->>'to_id'],to_jsonb((degrees->>(edge->>'to_id'))::integer+1));
  END LOOP;
  pending:=reachable;
  WHILE cardinality(pending)>0 LOOP
   key:=pending[1]; pending:=pending[2:];
   FOR target IN SELECT value#>>'{}' FROM jsonb_array_elements(coalesce(outgoing->key,'[]'::jsonb)) LOOP
    IF NOT (target=ANY(reachable)) THEN reachable:=array_append(reachable,target); pending:=array_append(pending,target); END IF;
   END LOOP;
  END LOOP;
  IF cardinality(reachable)!=(SELECT count(*) FROM jsonb_object_keys(nodes)) THEN PERFORM aep.task_context_fail('input_closure_unavailable'); END IF;
  -- Visit each adjacency list; never enumerate paths or rescan every edge
  -- for each candidate. Shared parents retain their full original identities.
  visited:=ARRAY[]::text[];
  pending:=ARRAY(SELECT k FROM jsonb_object_keys(nodes) k WHERE (degrees->>k)::integer=0);
  FOREACH key IN ARRAY pending LOOP depths:=depths || jsonb_build_object(key,1); END LOOP;
  WHILE cardinality(pending)>0 LOOP
   key:=pending[1]; pending:=pending[2:]; visited:=array_append(visited,key);
   IF (depths->>key)::integer>(limits->>'inherited_levels')::integer THEN PERFORM aep.task_context_fail('bounded_profile_exceeded'); END IF;
   FOR target IN SELECT value#>>'{}' FROM jsonb_array_elements(coalesce(outgoing->key,'[]'::jsonb)) LOOP
    depths:=depths || jsonb_build_object(target,greatest(coalesce((depths->>target)::integer,1),(depths->>key)::integer+1));
    degrees:=jsonb_set(degrees,ARRAY[target],to_jsonb((degrees->>target)::integer-1));
    IF (degrees->>target)::integer=0 THEN pending:=array_append(pending,target); END IF;
   END LOOP;
  END LOOP;
  IF cardinality(visited)!=(SELECT count(*) FROM jsonb_object_keys(nodes)) THEN PERFORM aep.task_context_fail('input_closure_unavailable'); END IF;
  FOR key,node IN SELECT * FROM jsonb_each(nodes) LOOP
   total:=total+1;
   IF total>(limits->>'closure_members')::integer THEN PERFORM aep.task_context_fail('bounded_profile_exceeded'); END IF;
   mid:=aep.task_context_frame('aep.task-context-member.v1',ARRAY[source_scope->>'tenant_id',source_scope->>'application_project_id',source_scope->>'run_id',source_scope->>'task_id',source_scope->>'principal_id',source_scope->>'execution_epoch',source_scope->>'recovery_generation',receipt->>'receipt_id',pin,key],true);
   SELECT * INTO m FROM aep.task_context_input_members WHERE tenant_id=root.tenant_id AND application_project_id=root.application_project_id
    AND run_id=root.run_id AND task_id=root.task_id AND principal_id=root.principal_id AND receipt_id=root.receipt_id AND member_id=mid;
   IF NOT FOUND OR m.source_scope IS DISTINCT FROM source_scope OR m.source_receipt_id IS DISTINCT FROM receipt->>'receipt_id'
   OR m.source_receipt_sha256 IS DISTINCT FROM pin OR m.local_node_id IS DISTINCT FROM key OR m.member_kind IS DISTINCT FROM node->>'kind'
   OR aep.task_context_json(m.member_bytes,16777216) IS DISTINCT FROM node->'value'
   OR encode(sha256(m.member_bytes),'hex') IS DISTINCT FROM m.member_sha256
   THEN PERFORM aep.task_context_fail('input_closure_unavailable'); END IF;
   declared:=array_append(declared,mid);
  END LOOP;
 END LOOP;
 -- Only ancestors of this particular original constrain its inherited aliases.
 -- A shared parent is visited once per source; unrelated sibling identities do
 -- not become one global namespace and no reference grants current authority.
 FOR source_pin,receipt IN SELECT * FROM jsonb_each(retained) LOOP
  pending:=ARRAY(SELECT value#>>'{}' FROM jsonb_array_elements(parent_links->source_pin));
  visited:=ARRAY[]::text[]; refs:='{}';
  WHILE cardinality(pending)>0 LOOP
   descendant:=pending[1]; pending:=pending[2:];
   IF descendant=ANY(visited) THEN CONTINUE; END IF;
   visited:=array_append(visited,descendant);
   FOR dep IN SELECT value FROM jsonb_array_elements(retained->descendant->'dependencies') LOOP
    key:=(dep->'reference')::text;
    refs:=jsonb_set(refs,ARRAY[key],coalesce(refs->key,'[]'::jsonb) || jsonb_build_array(dep->'producer_manifest_id'));
   END LOOP;
   pending:=pending || ARRAY(SELECT value#>>'{}' FROM jsonb_array_elements(parent_links->descendant));
  END LOOP;
  FOR alias IN SELECT value FROM jsonb_array_elements(receipt->'citation_bindings') LOOP
   SELECT value INTO dep FROM jsonb_array_elements(receipt->'dependencies') WHERE value->>'dependency_id'=alias->>'dependency_id';
   key:=(dep->'reference')::text;
   IF EXISTS (SELECT 1 FROM jsonb_array_elements(coalesce(refs->key,'[]'::jsonb)) parent_producer WHERE parent_producer IS DISTINCT FROM dep->'producer_manifest_id')
   THEN PERFORM aep.task_context_fail('input_closure_unavailable'); END IF;
  END LOOP;
 END LOOP;
 SELECT count(*),coalesce(sum(counted_bytes),0) INTO current_count,members_size FROM (
 SELECT counted_bytes FROM aep.task_context_input_members WHERE tenant_id=root.tenant_id AND application_project_id=root.application_project_id
 AND run_id=root.run_id AND task_id=root.task_id AND principal_id=root.principal_id AND receipt_id=root.receipt_id LIMIT 10001) bounded;
 IF current_count!=cardinality(declared) THEN PERFORM aep.task_context_fail('input_closure_unavailable'); END IF;
 IF root.counted_bytes+members_size>(limits->>'closure_metadata_bytes')::bigint THEN PERFORM aep.task_context_fail('bounded_profile_exceeded'); END IF;
END
""",
)
_head_fields = [
    "schema_version",
    "scope",
    "original_launch_sha256",
    "current_binding_sha256",
    "permission_receipt_id",
    "permission_receipt_sha256",
    "authorization_epoch",
    "cancellation_generation",
    "context_revision",
    "progress_sequence",
    "producer_execution_id",
    "input_manifest_id",
    "input_sealed_revision",
    "checkpoint_reference",
    "closed",
    "original_bounds_sha256",
    "current_bounds_sha256",
    "active_claim_ids",
    "accepted_admissions",
    "retained_metadata_bytes",
]
_head_checks = "\n".join(
    "IF octet_length(NEW."
    + name
    + "_bytes)>1048576 THEN PERFORM aep.task_context_fail('bounded_profile_exceeded'); END IF; "
    "IF encode(sha256(NEW."
    + name
    + "_bytes),'hex') IS DISTINCT FROM p->>'"
    + name
    + "_sha256' THEN PERFORM aep.task_context_fail('input_binding_mismatch'); END IF;"
    for name in (
        "original_launch",
        "current_binding",
        "permission_receipt",
        "original_bounds",
        "current_bounds",
    )
)
function(
    "task_context_head_guard",
    "",
    "trigger",
    """
DECLARE p jsonb:=NEW.payload; original jsonb; binding jsonb; expected jsonb; baseline bigint; delta bigint; total bigint;
 a aep.task_working_state_admissions; refresh aep.task_context_refresh_intents; k text; original_limits jsonb;
BEGIN
 PERFORM aep.task_context_owner();
 PERFORM aep.task_context_closed(p,ARRAY["""
    + ",".join("'" + name + "'" for name in _head_fields)
    + """]);
 PERFORM aep.task_context_closed(p->'scope',ARRAY['tenant_id','application_project_id','run_id','task_id','principal_id','execution_epoch','recovery_generation']);
 PERFORM aep.task_context_integer(p->'schema_version',1,1);
 PERFORM aep.task_context_text(p->'producer_execution_id',128,true);
 FOREACH k IN ARRAY ARRAY['authorization_epoch','cancellation_generation','context_revision','progress_sequence','input_sealed_revision','accepted_admissions','retained_metadata_bytes'] LOOP
  PERFORM aep.task_context_integer(p->k,0,9007199254740991);
 END LOOP;
 PERFORM aep.task_context_integer(p->'scope'->'execution_epoch',1,9007199254740991);
 IF jsonb_typeof(p->'closed') IS DISTINCT FROM 'boolean' OR jsonb_typeof(p->'active_claim_ids') IS DISTINCT FROM 'array'
 OR jsonb_array_length(p->'active_claim_ids')>40
 OR p->'active_claim_ids' IS DISTINCT FROM (SELECT coalesce(jsonb_agg(v ORDER BY v),'[]'::jsonb) FROM (SELECT DISTINCT value v FROM jsonb_array_elements(p->'active_claim_ids')) ids)
 THEN PERFORM aep.task_context_fail('shape_rejected'); END IF;
 IF (p->'scope')-ARRAY['execution_epoch','recovery_generation'] IS DISTINCT FROM jsonb_build_object('tenant_id',NEW.tenant_id,'application_project_id',NEW.application_project_id,'run_id',NEW.run_id,'task_id',NEW.task_id,'principal_id',NEW.principal_id)
 THEN PERFORM aep.task_context_fail('input_binding_mismatch'); END IF;
 """
    + _head_checks
    + """
 original:=aep.task_context_json(NEW.original_launch_bytes,1048576); binding:=aep.task_context_json(NEW.current_binding_bytes,1048576);
 PERFORM aep.task_context_binding(binding); PERFORM aep.task_context_binding(original->'binding');
 IF binding-ARRAY['audience_id','objective_revision','project_authorization_revision','case_id','generation'] IS DISTINCT FROM p->'scope'
 OR (original->'binding')-ARRAY['audience_id','objective_revision','project_authorization_revision','case_id','generation','execution_epoch','recovery_generation'] IS DISTINCT FROM (p->'scope')-ARRAY['execution_epoch','recovery_generation']
 THEN PERFORM aep.task_context_fail('input_binding_mismatch'); END IF;
 expected:=jsonb_build_object('tenant_id',NEW.tenant_id,'application_project_id',NEW.application_project_id,'run_id',NEW.run_id,'task_id',NEW.task_id,'principal_id',NEW.principal_id,
 'schema_version',1,'original_launch_sha256',p->>'original_launch_sha256','original_bounds_sha256',p->>'original_bounds_sha256');
 IF aep.task_context_json(NEW.original_metadata_bytes,1048576) IS DISTINCT FROM expected THEN PERFORM aep.task_context_fail('input_binding_mismatch'); END IF;
 PERFORM aep.task_context_bounds(NEW.original_bounds_bytes,NEW.current_bounds_bytes);
 original_limits:=aep.task_context_bounds(NEW.original_bounds_bytes,NEW.original_bounds_bytes);
 IF greatest(octet_length(NEW.original_launch_bytes),octet_length(NEW.current_binding_bytes),octet_length(NEW.permission_receipt_bytes),octet_length(NEW.original_bounds_bytes),octet_length(NEW.current_bounds_bytes))>(original_limits->>'head_byte_field_bytes')::bigint
 OR jsonb_array_length(p->'active_claim_ids')>(original_limits->>'active_claims')::bigint
 OR (p->>'accepted_admissions')::bigint>(original_limits->>'accepted_admissions_lifetime')::bigint
 OR (p->>'retained_metadata_bytes')::bigint>(original_limits->>'immutable_metadata_bytes_lifetime')::bigint
 THEN PERFORM aep.task_context_fail('bounded_profile_exceeded'); END IF;
 baseline:=octet_length(NEW.original_launch_bytes)+octet_length(NEW.original_bounds_bytes)+2*octet_length(NEW.original_metadata_bytes);
 IF (p->>'accepted_admissions')::bigint>1024 OR (p->>'retained_metadata_bytes')::bigint>268435456
 THEN PERFORM aep.task_context_fail('bounded_profile_exceeded'); END IF;
 IF TG_OP='INSERT' THEN
  IF p->>'context_revision'!='0' OR p->>'progress_sequence'!='0' OR p->>'input_sealed_revision'!='0'
  OR p->>'accepted_admissions'!='0' OR p->>'closed'!='false' OR p->'active_claim_ids'!='[]'
  OR (p->>'retained_metadata_bytes')::bigint!=baseline THEN PERFORM aep.task_context_fail('input_binding_mismatch'); END IF;
  RETURN NEW;
 END IF;
 IF NEW.original_launch_bytes!=OLD.original_launch_bytes OR NEW.original_bounds_bytes!=OLD.original_bounds_bytes
 OR NEW.original_metadata_bytes!=OLD.original_metadata_bytes
 OR to_jsonb(NEW)-ARRAY['payload','current_binding_bytes','permission_receipt_bytes','current_bounds_bytes'] IS DISTINCT FROM to_jsonb(OLD)-ARRAY['payload','current_binding_bytes','permission_receipt_bytes','current_bounds_bytes']
 OR (OLD.payload->>'closed'='true' AND p->>'closed'!='true')
 OR (p->>'progress_sequence')::bigint<(OLD.payload->>'progress_sequence')::bigint
 OR (p->>'input_sealed_revision')::bigint<(OLD.payload->>'input_sealed_revision')::bigint
 THEN PERFORM aep.task_context_fail('input_binding_mismatch'); END IF;
 IF (p->>'accepted_admissions')::bigint=(OLD.payload->>'accepted_admissions')::bigint+1 THEN
  IF p-ARRAY['context_revision','accepted_admissions','retained_metadata_bytes','active_claim_ids'] IS DISTINCT FROM OLD.payload-ARRAY['context_revision','accepted_admissions','retained_metadata_bytes','active_claim_ids']
  OR NEW.current_binding_bytes!=OLD.current_binding_bytes OR NEW.current_bounds_bytes!=OLD.current_bounds_bytes OR NEW.permission_receipt_bytes!=OLD.permission_receipt_bytes
  OR (p->>'context_revision')::bigint!=(OLD.payload->>'context_revision')::bigint+1
  THEN PERFORM aep.task_context_fail('input_binding_mismatch'); END IF;
  SELECT * INTO a FROM aep.task_working_state_admissions WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id AND run_id=NEW.run_id AND task_id=NEW.task_id AND revision=(p->>'context_revision')::bigint;
  IF NOT FOUND OR aep.task_context_json(a.p1_snapshot_bytes,16777216) IS DISTINCT FROM aep.task_context_snapshot(OLD)
  THEN PERFORM aep.task_context_fail('input_binding_mismatch'); END IF;
  SELECT * INTO refresh FROM aep.task_context_refresh_intents WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id AND run_id=NEW.run_id AND task_id=NEW.task_id AND revision=a.revision;
  IF NOT FOUND OR refresh.payload IS DISTINCT FROM aep.task_context_refresh_payload(a)
  OR p->'active_claim_ids' IS DISTINCT FROM (SELECT coalesce(jsonb_agg(v->'claim_id'),'[]'::jsonb) FROM jsonb_array_elements(refresh.payload->'active_claims') v)
  THEN PERFORM aep.task_context_fail('input_binding_mismatch'); END IF;
  SELECT coalesce(sum(counted_bytes),0) INTO delta FROM aep.task_working_claim_versions WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id AND run_id=NEW.run_id AND task_id=NEW.task_id AND admission_id=a.receipt_id;
  delta:=delta+a.counted_bytes+refresh.counted_bytes;
  IF (p->>'retained_metadata_bytes')::bigint!=(OLD.payload->>'retained_metadata_bytes')::bigint+delta
  THEN PERFORM aep.task_context_fail('input_binding_mismatch'); END IF;
 ELSE
  IF p->'accepted_admissions' IS DISTINCT FROM OLD.payload->'accepted_admissions' OR p->'active_claim_ids' IS DISTINCT FROM OLD.payload->'active_claim_ids'
  OR (p->>'context_revision')::bigint != (OLD.payload->>'context_revision')::bigint + (CASE WHEN p-'retained_metadata_bytes' IS DISTINCT FROM OLD.payload-'retained_metadata_bytes' OR NEW.current_binding_bytes!=OLD.current_binding_bytes OR NEW.current_bounds_bytes!=OLD.current_bounds_bytes OR NEW.permission_receipt_bytes!=OLD.permission_receipt_bytes THEN 1 ELSE 0 END)
  THEN PERFORM aep.task_context_fail('input_binding_mismatch'); END IF;
  -- Fixture-only sealing/steering recomputes actual retained rows; the ordinary
  -- append branch above reads only its bounded new admission and active set.
  total:=baseline;
 """
    + "\n".join(
        "SELECT coalesce(sum(counted_bytes),0) INTO delta FROM aep."
        + table
        + " WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id AND run_id=NEW.run_id AND task_id=NEW.task_id; total:=total+delta;"
        for table in TABLE_FIELDS
        if table != "task_context_heads"
    )
    + """
  IF (p->>'retained_metadata_bytes')::bigint!=total OR total<(OLD.payload->>'retained_metadata_bytes')::bigint
  THEN PERFORM aep.task_context_fail('input_binding_mismatch'); END IF;
 END IF;
 RETURN NEW;
END
""",
)
function(
    "task_context_complete",
    "",
    "trigger",
    """
DECLARE h aep.task_context_heads; n bigint; expected bigint; r aep.task_context_input_receipts; total bigint; delta bigint;
BEGIN
 IF TG_TABLE_NAME='task_context_input_receipts' THEN
  r:=NEW;
  PERFORM aep.task_context_members(r,aep.task_context_bounds(convert_to('"""
    + LIMITS_JSON
    + """','UTF8'),convert_to('"""
    + LIMITS_JSON
    + """','UTF8')));
  SELECT * INTO h FROM aep.task_context_heads WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id AND run_id=NEW.run_id AND task_id=NEW.task_id AND principal_id=NEW.principal_id;
  IF NOT FOUND THEN PERFORM aep.task_context_fail('input_closure_unavailable'); END IF;
  total:=octet_length(h.original_launch_bytes)+octet_length(h.original_bounds_bytes)+2*octet_length(h.original_metadata_bytes);
  SELECT coalesce(sum(counted_bytes),0) INTO delta FROM aep.task_context_input_receipts WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id AND run_id=NEW.run_id AND task_id=NEW.task_id AND principal_id=NEW.principal_id; total:=total+delta;
  SELECT coalesce(sum(counted_bytes),0) INTO delta FROM aep.task_context_input_members WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id AND run_id=NEW.run_id AND task_id=NEW.task_id AND principal_id=NEW.principal_id; total:=total+delta;
  SELECT coalesce(sum(counted_bytes),0) INTO delta FROM aep.task_working_state_admissions WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id AND run_id=NEW.run_id AND task_id=NEW.task_id AND principal_id=NEW.principal_id; total:=total+delta;
  SELECT coalesce(sum(counted_bytes),0) INTO delta FROM aep.task_working_claim_versions WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id AND run_id=NEW.run_id AND task_id=NEW.task_id AND principal_id=NEW.principal_id; total:=total+delta;
  SELECT coalesce(sum(counted_bytes),0) INTO delta FROM aep.task_context_refresh_intents WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id AND run_id=NEW.run_id AND task_id=NEW.task_id AND principal_id=NEW.principal_id; total:=total+delta;
  IF (h.payload->>'retained_metadata_bytes')::bigint!=total THEN PERFORM aep.task_context_fail('input_binding_mismatch'); END IF;
  RETURN NULL;
 END IF;
 SELECT * INTO h FROM aep.task_context_heads WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id AND run_id=NEW.run_id AND task_id=NEW.task_id AND principal_id=NEW.principal_id;
 IF NOT FOUND OR (h.payload->>'context_revision')::bigint<NEW.revision
 THEN PERFORM aep.task_context_fail('input_binding_mismatch'); END IF;
 SELECT count(*) INTO n FROM (SELECT 1 FROM aep.task_working_state_admissions WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id AND run_id=NEW.run_id AND task_id=NEW.task_id AND principal_id=NEW.principal_id LIMIT 1025) bounded;
 IF n!=(h.payload->>'accepted_admissions')::bigint OR n>1024 THEN PERFORM aep.task_context_fail('input_binding_mismatch'); END IF;
 SELECT count(*) INTO n FROM aep.task_context_refresh_intents WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id AND run_id=NEW.run_id AND task_id=NEW.task_id AND admission_id=NEW.receipt_id AND revision=NEW.revision;
 IF n!=1 THEN PERFORM aep.task_context_fail('input_binding_mismatch'); END IF;
 expected:=jsonb_array_length(NEW.payload->'new_claim_ids');
 SELECT count(*) INTO n FROM aep.task_working_claim_versions WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id AND run_id=NEW.run_id AND task_id=NEW.task_id AND admission_id=NEW.receipt_id;
 IF n!=expected THEN PERFORM aep.task_context_fail('input_binding_mismatch'); END IF;
 RETURN NULL;
END
""",
)
function(
    "task_context_append",
    "tenant text, project text, run text, task text, principal text, epoch bigint, recovery text, input_id text, key text, original bytea, canonical bytea, receipt_raw bytea, preparation bytea",
    "bytea",
    """
DECLARE h aep.task_context_heads; prior aep.task_working_state_admissions; a aep.task_working_state_admissions;
 c aep.task_working_claim_versions; refresh aep.task_context_refresh_intents; input_row aep.task_context_input_receipts;
 p jsonb; env jsonb; expected jsonb; payload jsonb; normalized jsonb; snap bytea; scope jsonb; claim jsonb;
 pin text; lineage text; rid text; rev bigint; claims bytea[]; metadata bytea; i integer; total bigint:=0; limits jsonb;
BEGIN
 PERFORM aep.task_context_owner();
 IF NOT aep.task_context_scope(tenant,project,principal) OR epoch NOT BETWEEN 1 AND 9007199254740991
 OR key !~ '^[A-Za-z0-9_-]{1,128}$' OR input_id !~ '^[A-Za-z0-9_-]{1,128}$'
 THEN PERFORM aep.task_context_fail('authority_unavailable'); END IF;
 p:=aep.task_context_json(canonical,1048576); PERFORM aep.task_context_proposal(p);
 IF aep.task_context_json(original,1048576) IS DISTINCT FROM p THEN PERFORM aep.task_context_fail('shape_rejected'); END IF;
 SELECT * INTO h FROM aep.task_context_heads WHERE tenant_id=tenant AND application_project_id=project AND run_id=run AND task_id=task AND principal_id=principal FOR UPDATE;
 IF NOT FOUND THEN PERFORM aep.task_context_fail('authority_unavailable'); END IF;
 scope:=h.payload->'scope';
 IF scope->>'execution_epoch' IS DISTINCT FROM epoch::text OR scope->>'recovery_generation' IS DISTINCT FROM recovery
 OR h.payload->>'closed' IS DISTINCT FROM 'false'
 OR clock_timestamp()>=(aep.task_context_json(h.original_launch_bytes,1048576)->'budget'->>'deadline')::timestamptz
 THEN PERFORM aep.task_context_fail('authority_unavailable'); END IF;
 SELECT * INTO prior FROM aep.task_working_state_admissions WHERE tenant_id=tenant AND application_project_id=project
 AND run_id=run AND task_id=task AND principal_id=principal AND execution_epoch=epoch AND recovery_generation=recovery AND idempotency_key=key;
 IF FOUND THEN
  IF prior.canonical_proposal_bytes IS DISTINCT FROM canonical THEN PERFORM aep.task_context_fail('idempotency_conflict'); END IF;
  RETURN prior.receipt_bytes;
 END IF;
 IF (p->>'expected_revision')::bigint!=(h.payload->>'context_revision')::bigint THEN PERFORM aep.task_context_fail('revision_conflict'); END IF;
 IF (h.payload->>'context_revision')::bigint>=9007199254740991 THEN PERFORM aep.task_context_fail('bounded_profile_exceeded'); END IF;
 SELECT * INTO input_row FROM aep.task_context_input_receipts WHERE tenant_id=tenant AND application_project_id=project
 AND run_id=run AND task_id=task AND principal_id=principal AND receipt_id=input_id;
 IF NOT FOUND THEN PERFORM aep.task_context_fail('input_closure_unavailable'); END IF;
 env:=aep.task_context_json(preparation,16777216);
 PERFORM aep.task_context_closed(env,ARRAY['schema_version','p1_snapshot_bytes','p1_snapshot_sha256','row_metadata']);
 PERFORM aep.task_context_integer(env->'schema_version',1,1);
 snap:=aep.task_context_binary(env->>'p1_snapshot_bytes',16777216);
 IF encode(sha256(snap),'hex') IS DISTINCT FROM env->>'p1_snapshot_sha256'
 OR aep.task_context_json(snap,16777216) IS DISTINCT FROM aep.task_context_snapshot(h)
 OR jsonb_typeof(env->'row_metadata') IS DISTINCT FROM 'array'
 OR jsonb_array_length(env->'row_metadata')!=jsonb_array_length(p->'claims')+2
 THEN PERFORM aep.task_context_fail('input_binding_mismatch'); END IF;
 claims:=aep.task_context_claim_bytes(canonical);
 IF cardinality(claims)!=jsonb_array_length(p->'claims') THEN PERFORM aep.task_context_fail('shape_rejected'); END IF;
 pin:=encode(sha256(canonical),'hex'); rev:=(h.payload->>'context_revision')::bigint+1;
 rid:=aep.task_context_frame('aep.task-working-state-receipt.v1',ARRAY['working_state_append',tenant,project,run,task,principal,epoch::text,recovery,key,pin],false);
 lineage:=encode(sha256(convert_to('{"input_receipt_sha256":"'||encode(sha256(input_row.original_receipt_bytes),'hex')||'","kind":"task-working-state-lineage-v1","p1_snapshot_sha256":"'||encode(sha256(snap),'hex')||'"}','UTF8')),'hex');
 normalized:=jsonb_build_object('tenant_id',tenant,'application_project_id',project,'run_id',run,'task_id',task,'principal_id',principal);
 payload:=jsonb_build_object('canonical_proposal_sha256',pin,'p1_snapshot_sha256',encode(sha256(snap),'hex'),
 'input_receipt_sha256',encode(sha256(input_row.original_receipt_bytes),'hex'),'full_lineage_sha256',lineage,
 'new_claim_ids',(SELECT coalesce(jsonb_agg(v->'claim_id'),'[]'::jsonb) FROM jsonb_array_elements(p->'claims') v),
 'supersedes_claim_ids',p->'supersedes_claim_ids','receipt_sha256',encode(sha256(receipt_raw),'hex'));
 expected:=normalized || jsonb_build_object('execution_epoch',epoch,'recovery_generation',recovery,'idempotency_key',key,
 'revision',rev,'receipt_id',rid,'input_receipt_id',input_id,'payload',payload);
 metadata:=aep.task_context_metadata(env->'row_metadata'->0,'task_working_state_admissions',expected);
 a:=jsonb_populate_record(NULL::aep.task_working_state_admissions,expected);
 a.original_proposal_bytes:=original; a.canonical_proposal_bytes:=canonical; a.p1_snapshot_bytes:=snap;
 a.receipt_bytes:=receipt_raw; a.metadata_bytes:=metadata;
 a.counted_bytes:=octet_length(original)+octet_length(canonical)+octet_length(snap)+octet_length(receipt_raw)+2*octet_length(metadata);
 INSERT INTO aep.task_working_state_admissions SELECT a.*; total:=total+a.counted_bytes;
 FOR i IN 1..cardinality(claims) LOOP
  claim:=p->'claims'->(i-1);
  payload:=jsonb_build_object('claim_sha256',encode(sha256(claims[i]),'hex'),'input_receipt_sha256',a.payload->>'input_receipt_sha256',
   'full_lineage_sha256',lineage,'assessment','unverified');
  expected:=normalized || jsonb_build_object('claim_id',claim->>'claim_id','admission_id',rid,'revision',rev,'input_receipt_id',input_id,'payload',payload);
  metadata:=aep.task_context_metadata(env->'row_metadata'->i,'task_working_claim_versions',expected);
  c:=jsonb_populate_record(NULL::aep.task_working_claim_versions,expected); c.claim_bytes:=claims[i]; c.metadata_bytes:=metadata;
  c.counted_bytes:=octet_length(c.claim_bytes)+2*octet_length(metadata);
  INSERT INTO aep.task_working_claim_versions SELECT c.*; total:=total+c.counted_bytes;
 END LOOP;
 payload:=aep.task_context_refresh_payload(a);
 expected:=normalized || jsonb_build_object('revision',rev,'admission_id',rid,'input_receipt_id',input_id,'payload',payload);
 metadata:=aep.task_context_metadata(env->'row_metadata'->(cardinality(claims)+1),'task_context_refresh_intents',expected);
 refresh:=jsonb_populate_record(NULL::aep.task_context_refresh_intents,expected); refresh.metadata_bytes:=metadata;
 refresh.counted_bytes:=2*octet_length(metadata);
 INSERT INTO aep.task_context_refresh_intents SELECT refresh.*; total:=total+refresh.counted_bytes;
 limits:=aep.task_context_bounds(h.original_bounds_bytes,h.current_bounds_bytes);
 IF total+(h.payload->>'retained_metadata_bytes')::bigint>(limits->>'immutable_metadata_bytes_lifetime')::bigint
 THEN PERFORM aep.task_context_fail('bounded_profile_exceeded'); END IF;
 IF clock_timestamp()>=(aep.task_context_json(h.original_launch_bytes,1048576)->'budget'->>'deadline')::timestamptz
 THEN PERFORM aep.task_context_fail('authority_unavailable'); END IF;
 UPDATE aep.task_context_heads AS changed_head SET payload=changed_head.payload || jsonb_build_object('context_revision',rev,
 'accepted_admissions',(h.payload->>'accepted_admissions')::bigint+1,
 'retained_metadata_bytes',(h.payload->>'retained_metadata_bytes')::bigint+total,
 'active_claim_ids',(SELECT coalesce(jsonb_agg(v->'claim_id'),'[]'::jsonb) FROM jsonb_array_elements(refresh.payload->'active_claims') v))
 WHERE tenant_id=tenant AND application_project_id=project AND run_id=run AND task_id=task AND principal_id=principal;
 RETURN receipt_raw;
END
""",
)


function(
    "task_context_work",
    "value jsonb, max_depth integer, max_nodes integer",
    "bigint",
    """
DECLARE nodes bigint; deepest integer;
BEGIN
 WITH RECURSIVE walk(v,depth) AS (
  SELECT value,0 UNION ALL
  SELECT child.v,w.depth+1 FROM walk w CROSS JOIN LATERAL (
   SELECT e.value v FROM jsonb_each(CASE WHEN jsonb_typeof(w.v)='object' THEN w.v ELSE '{}'::jsonb END) e
   UNION ALL SELECT a.value FROM jsonb_array_elements(CASE WHEN jsonb_typeof(w.v)='array' THEN w.v ELSE '[]'::jsonb END) a
  ) child WHERE w.depth<=max_depth
 ) SELECT count(*),max(depth) INTO nodes,deepest FROM (SELECT * FROM walk LIMIT max_nodes+1) bounded;
 IF nodes>max_nodes OR deepest>max_depth THEN PERFORM aep.task_context_fail('bounded_profile_exceeded'); END IF;
 RETURN nodes;
END
""",
)


def statements():
    return tuple(
        "CREATE FUNCTION aep."
        + name
        + "("
        + args
        + ") RETURNS "
        + result
        + " LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS $body$\n"
        + body
        + "\n$body$;"
        for name, (args, result, body) in FUNCTIONS.items()
    )


def signatures():
    return tuple(
        name
        + "("
        + ",".join(part.strip().split(" ", 1)[1] for part in args.split(",") if part.strip())
        + ")"
        for name, (args, _, _) in FUNCTIONS.items()
    )
