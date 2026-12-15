"""Fixed local custody contribution; no numbered catalog or runtime authority."""

from psycopg import sql

from .enrollment_records import DOMAINS, require

TABLES = ("domain_current_binding", "domain_current_denial")
ENROLLMENT_TABLES = (
    "domain_enrollment_head",
    "domain_enrollment_operations",
    "domain_enrollment_tail",
)

COMMAND_BODY = r"""
DECLARE k text;
BEGIN
 IF jsonb_typeof(v) IS DISTINCT FROM 'object' OR ARRAY(SELECT jsonb_object_keys(v) ORDER BY 1)<>ARRAY['action','authority_sha256','enrollment_id','expected_fence','expected_revision','operation_id','schema_version']
 THEN RAISE EXCEPTION 'domain_current_command'; END IF;
 IF v->'schema_version' IS DISTINCT FROM '1'::jsonb OR v->>'action' NOT IN ('enroll','close')
 OR jsonb_typeof(v->'action') IS DISTINCT FROM 'string'
 OR jsonb_typeof(v->'authority_sha256') IS DISTINCT FROM 'string' OR v->>'authority_sha256' !~ '^[0-9a-f]{64}$'
 OR jsonb_typeof(v->'enrollment_id') IS DISTINCT FROM 'string' OR length(v->>'enrollment_id') NOT BETWEEN 1 AND 512
 OR jsonb_typeof(v->'operation_id') IS DISTINCT FROM 'string' OR v->>'operation_id' !~ '^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$'
 THEN RAISE EXCEPTION 'domain_current_command'; END IF;
 FOREACH k IN ARRAY ARRAY['expected_fence','expected_revision'] LOOP
  IF jsonb_typeof(v->k) IS DISTINCT FROM 'number' OR v->>k !~ '^(0|[1-9][0-9]*)$' OR (v->>k)::numeric>9007199254740991
  THEN RAISE EXCEPTION 'domain_current_command'; END IF;
 END LOOP;
 IF (v->>'action'='enroll' AND (v->>'expected_fence'<>'0' OR v->>'expected_revision'<>'0')) OR
 (v->>'action'='close' AND ((v->>'expected_fence')::bigint<1 OR (v->>'expected_revision')::bigint<1))
 THEN RAISE EXCEPTION 'domain_current_command'; END IF;
 RETURN convert_to('{"action":'||to_json(v->>'action')::text||',"authority_sha256":'||to_json(v->>'authority_sha256')::text||',"enrollment_id":'||to_json(v->>'enrollment_id')::text||',"expected_fence":'||(v->>'expected_fence')||',"expected_revision":'||(v->>'expected_revision')||',"operation_id":'||to_json(v->>'operation_id')::text||',"schema_version":1}','UTF8');
END;
"""
ORIGINAL_BODY = r"""
DECLARE k text; result text:='{'; names text[]:=ARRAY['binding_sha256','database_origin_sha256','enrollment_authority_sha256','enrollment_command_sha256','enrollment_id','installation_operation_id','journal_pin_sha256','original_authority_sha256','schema_origin_sha256'];
BEGIN
 IF jsonb_typeof(v) IS DISTINCT FROM 'object' OR ARRAY(SELECT jsonb_object_keys(v) ORDER BY 1)<>names THEN RAISE EXCEPTION 'domain_current_original'; END IF;
 FOREACH k IN ARRAY names LOOP
  IF jsonb_typeof(v->k) IS DISTINCT FROM 'string' OR length(v->>k) NOT BETWEEN 1 AND 512 THEN RAISE EXCEPTION 'domain_current_original'; END IF;
  IF k LIKE '%_sha256' AND v->>k !~ '^[0-9a-f]{64}$' THEN RAISE EXCEPTION 'domain_current_original'; END IF;
  IF k='installation_operation_id' AND v->>k !~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' THEN RAISE EXCEPTION 'domain_current_original'; END IF;
  result:=result||(CASE WHEN result='{' THEN '' ELSE ',' END)||to_json(k)::text||':'||to_json(v->>k)::text;
 END LOOP;
 RETURN convert_to(result||'}','UTF8');
END;
"""
ACK_BODY = r"""
DECLARE v jsonb; original_hash text; result text;
BEGIN
 v:=convert_from(raw,'UTF8')::jsonb;
 original_hash:=encode(sha256(aep.domain_current_original(v->'domain_original')),'hex');
 result:='{"authority_sha256":'||to_json(v->>'authority_sha256')::text||',"domain":'||to_json(v->>'domain')::text||',"domain_original_sha256":'||to_json(original_hash)::text||',"format":"aep.allocation-current-binding.v1","intent_sha256":'||to_json(v->>'bootstrap_intent_sha256')::text||',"local_binding_sha256":'||to_json(encode(sha256(raw),'hex'))::text||'}';
 RETURN convert_to(result,'UTF8');
END;
"""
RESERVATION_BODY = r"""
DECLARE k text; result text;
BEGIN
 IF jsonb_typeof(v) IS DISTINCT FROM 'object' OR ARRAY(SELECT jsonb_object_keys(v) ORDER BY 1)<>ARRAY['authority_sha256','bindings','format','intent_sha256']
 OR v->>'format' IS DISTINCT FROM 'aep.allocation-current-reservation.v1'
 OR jsonb_typeof(v->'bindings') IS DISTINCT FROM 'object'
 OR ARRAY(SELECT jsonb_object_keys(v->'bindings') ORDER BY 1)<>ARRAY['application_db','knowledge_db','memory_db']
 THEN RAISE EXCEPTION 'domain_current_reservation'; END IF;
 FOREACH k IN ARRAY ARRAY['authority_sha256','intent_sha256'] LOOP
  IF jsonb_typeof(v->k) IS DISTINCT FROM 'string' OR v->>k !~ '^[0-9a-f]{64}$' THEN RAISE EXCEPTION 'domain_current_reservation'; END IF;
 END LOOP;
 FOREACH k IN ARRAY ARRAY['application_db','knowledge_db','memory_db'] LOOP
  IF jsonb_typeof(v->'bindings'->k) IS DISTINCT FROM 'string' OR v->'bindings'->>k !~ '^[0-9a-f]{64}$' THEN RAISE EXCEPTION 'domain_current_reservation'; END IF;
 END LOOP;
 result:='{"authority_sha256":'||to_json(v->>'authority_sha256')::text||',"bindings":{"application_db":'||to_json(v#>>'{bindings,application_db}')::text||',"knowledge_db":'||to_json(v#>>'{bindings,knowledge_db}')::text||',"memory_db":'||to_json(v#>>'{bindings,memory_db}')::text||'},"format":"aep.allocation-current-reservation.v1","intent_sha256":'||to_json(v->>'intent_sha256')::text||'}';
 RETURN convert_to(result,'UTF8');
END;
"""
BINDING_BODY = r"""
DECLARE k text; result text:='{'; item text; names text[]:=ARRAY['assembly_intent_sha256','authority_sha256','bootstrap_intent_sha256','domain','domain_original','format','global_policy_sha256','identity','publisher_authority_sha256','reservation_operation_id','window_end','window_id','window_start'];
BEGIN
 IF jsonb_typeof(v) IS DISTINCT FROM 'object' OR ARRAY(SELECT jsonb_object_keys(v) ORDER BY 1)<>names
 OR v->>'format' IS DISTINCT FROM 'aep.domain-current-binding.v1'
 OR v->>'domain' NOT IN ('application_db','knowledge_db','memory_db')
 OR jsonb_typeof(v->'identity') IS DISTINCT FROM 'object'
 OR ARRAY(SELECT jsonb_object_keys(v->'identity') ORDER BY 1)<>ARRAY['deployment_id','environment_id','recovery_generation']
 THEN RAISE EXCEPTION 'domain_current_binding'; END IF;
 FOREACH k IN ARRAY ARRAY['deployment_id','environment_id','recovery_generation'] LOOP
  IF jsonb_typeof(v->'identity'->k) IS DISTINCT FROM 'string' OR length(v->'identity'->>k) NOT BETWEEN 1 AND 512 THEN RAISE EXCEPTION 'domain_current_binding'; END IF;
 END LOOP;
 FOREACH k IN ARRAY names LOOP
  IF k='domain_original' THEN item:=convert_from(aep.domain_current_original(v->k),'UTF8');
  ELSIF k='identity' THEN item:='{"deployment_id":'||to_json(v#>>'{identity,deployment_id}')::text||',"environment_id":'||to_json(v#>>'{identity,environment_id}')::text||',"recovery_generation":'||to_json(v#>>'{identity,recovery_generation}')::text||'}';
  ELSE
   IF jsonb_typeof(v->k) IS DISTINCT FROM 'string' OR length(v->>k) NOT BETWEEN 1 AND 512 THEN RAISE EXCEPTION 'domain_current_binding'; END IF;
   IF k LIKE '%_sha256' AND v->>k !~ '^[0-9a-f]{64}$' THEN RAISE EXCEPTION 'domain_current_binding'; END IF;
   item:=to_json(v->>k)::text;
  END IF;
  result:=result||(CASE WHEN result='{' THEN '' ELSE ',' END)||to_json(k)::text||':'||item;
 END LOOP;
 IF v->>'reservation_operation_id' !~ '^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$'
 OR v->>'window_start' !~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{6}Z$'
 OR v->>'window_end' !~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{6}Z$'
 OR (v->>'window_start')::timestamp >= (v->>'window_end')::timestamp
 OR to_char((v->>'window_start')::timestamp,'YYYY-MM-DD"T"HH24:MI:SS.US"Z"')<>v->>'window_start'
 OR to_char((v->>'window_end')::timestamp,'YYYY-MM-DD"T"HH24:MI:SS.US"Z"')<>v->>'window_end'
 THEN RAISE EXCEPTION 'domain_current_binding'; END IF;
 RETURN convert_to(result||'}','UTF8');
END;
"""
SEAL_BODY = r"""
BEGIN
 IF jsonb_typeof(v) IS DISTINCT FROM 'object' OR ARRAY(SELECT jsonb_object_keys(v) ORDER BY 1)<>ARRAY['format','local_binding_sha256','reservation']
 OR v->>'format' IS DISTINCT FROM 'aep.domain-current-seal.v1'
 OR jsonb_typeof(v->'local_binding_sha256') IS DISTINCT FROM 'string' OR v->>'local_binding_sha256' !~ '^[0-9a-f]{64}$'
 THEN RAISE EXCEPTION 'domain_current_seal'; END IF;
 RETURN convert_to('{"format":"aep.domain-current-seal.v1","local_binding_sha256":'||to_json(v->>'local_binding_sha256')::text||',"reservation":'||convert_from(aep.domain_current_reservation(v->'reservation'),'UTF8')||'}','UTF8');
END;
"""
DENIAL_BODY = r"""
DECLARE k text;
BEGIN
 IF jsonb_typeof(v) IS DISTINCT FROM 'object' OR ARRAY(SELECT jsonb_object_keys(v) ORDER BY 1)<>ARRAY['authority_sha256','command','domain','format','reservation_sha256']
 OR v->>'format' IS DISTINCT FROM 'aep.allocation-current-denial.v1'
 OR jsonb_typeof(v->'domain') IS DISTINCT FROM 'string' OR v->>'domain' NOT IN ('application_db','knowledge_db','memory_db')
 OR v#>>'{command,action}' IS DISTINCT FROM 'close'
 THEN RAISE EXCEPTION 'domain_current_denial'; END IF;
 FOREACH k IN ARRAY ARRAY['authority_sha256','reservation_sha256'] LOOP
  IF jsonb_typeof(v->k) IS DISTINCT FROM 'string' OR v->>k !~ '^[0-9a-f]{64}$' THEN RAISE EXCEPTION 'domain_current_denial'; END IF;
 END LOOP;
 RETURN convert_to('{"authority_sha256":'||to_json(v->>'authority_sha256')::text||',"command":'||convert_from(aep.domain_current_command(v->'command'),'UTF8')||',"domain":'||to_json(v->>'domain')::text||',"format":"aep.allocation-current-denial.v1","reservation_sha256":'||to_json(v->>'reservation_sha256')::text||'}','UTF8');
END;
"""
AUTHORITY_BODY = r"""
DECLARE k text; item text; result text:='{'; names text[]:=ARRAY['authority_id','binding_sha256','database_origin_sha256','domain','enrollment_id','format','global_policy_sha256','identity','installation_operation_id','journal_pin_sha256','original_authority_sha256','purpose','schema_origin_sha256','window_end','window_id','window_start'];
BEGIN
 IF jsonb_typeof(v) IS DISTINCT FROM 'object' OR ARRAY(SELECT jsonb_object_keys(v) ORDER BY 1)<>names
 OR v->>'format' IS DISTINCT FROM 'aep.installation-domain-enrollment-authority.v1'
 OR v->>'purpose' IS DISTINCT FROM 'configuration-verification-allocation-v1'
 OR v->>'domain' NOT IN ('application_db','knowledge_db','memory_db')
 OR jsonb_typeof(v->'identity') IS DISTINCT FROM 'object'
 OR ARRAY(SELECT jsonb_object_keys(v->'identity') ORDER BY 1)<>ARRAY['deployment_id','environment_id','recovery_generation']
 THEN RAISE EXCEPTION 'domain_current_authority'; END IF;
 FOREACH k IN ARRAY ARRAY['deployment_id','environment_id','recovery_generation'] LOOP
  IF jsonb_typeof(v->'identity'->k) IS DISTINCT FROM 'string' OR length(v->'identity'->>k) NOT BETWEEN 1 AND 512 THEN RAISE EXCEPTION 'domain_current_authority'; END IF;
 END LOOP;
 FOREACH k IN ARRAY names LOOP
  IF k='identity' THEN item:='{"deployment_id":'||to_json(v#>>'{identity,deployment_id}')::text||',"environment_id":'||to_json(v#>>'{identity,environment_id}')::text||',"recovery_generation":'||to_json(v#>>'{identity,recovery_generation}')::text||'}';
  ELSE
   IF jsonb_typeof(v->k) IS DISTINCT FROM 'string' OR length(v->>k) NOT BETWEEN 1 AND 512 THEN RAISE EXCEPTION 'domain_current_authority'; END IF;
   IF k LIKE '%_sha256' AND v->>k !~ '^[0-9a-f]{64}$' THEN RAISE EXCEPTION 'domain_current_authority'; END IF;
   item:=to_json(v->>k)::text;
  END IF;
  result:=result||(CASE WHEN result='{' THEN '' ELSE ',' END)||to_json(k)::text||':'||item;
 END LOOP;
 RETURN convert_to(result||'}','UTF8');
END;
"""
GUARD_BODY = r"""
DECLARE b record; o jsonb; s jsonb; d jsonb; h jsonb; c jsonb; n jsonb; k text; prior_raw bytea; prior jsonb; before_ jsonb; after_ jsonb; allowed text[]; close_sequence bigint;
BEGIN
 PERFORM aep.enrollment_assert_guard();
 IF current_user<>$OWNER$ OR session_user<>$MIGRATION$ THEN RAISE EXCEPTION 'domain_current_owner'; END IF;
 IF TG_OP IN ('DELETE','TRUNCATE') THEN RAISE EXCEPTION 'domain_current_immutable'; END IF;
 IF TG_TABLE_NAME='domain_current_binding' THEN
  o:=convert_from(NEW.original,'UTF8')::jsonb;
  IF o->>'format' IS DISTINCT FROM 'aep.domain-current-binding.v1' OR o->>'domain' IS DISTINCT FROM current_database()
   OR encode(sha256(NEW.original),'hex')<>NEW.original_sha256
  THEN RAISE EXCEPTION 'domain_current_binding'; END IF;
  IF NEW.original IS DISTINCT FROM aep.domain_current_binding_bytes(o) THEN RAISE EXCEPTION 'domain_current_binding'; END IF;
  IF TG_OP='INSERT' THEN
   IF NEW.seal IS NOT NULL OR NEW.seal_sha256 IS NOT NULL OR EXISTS(SELECT 1 FROM aep.domain_enrollment_head)
   THEN RAISE EXCEPTION 'domain_current_no_adoption'; END IF;
  ELSE
   IF OLD.seal IS NOT NULL OR NEW.original<>OLD.original OR NEW.original_sha256<>OLD.original_sha256 OR NEW.singleton<>OLD.singleton OR NEW.seal IS NULL OR NEW.seal_sha256 IS NULL
   THEN RAISE EXCEPTION 'domain_current_seal_once'; END IF;
   s:=convert_from(NEW.seal,'UTF8')::jsonb;
   IF NEW.seal IS DISTINCT FROM aep.domain_current_seal_bytes(s) THEN RAISE EXCEPTION 'domain_current_seal'; END IF;
   IF encode(sha256(NEW.seal),'hex')<>NEW.seal_sha256 OR s->>'format' IS DISTINCT FROM 'aep.domain-current-seal.v1'
    OR s->>'local_binding_sha256' IS DISTINCT FROM NEW.original_sha256
    OR s#>>'{reservation,authority_sha256}' IS DISTINCT FROM o->>'authority_sha256'
    OR s#>>'{reservation,intent_sha256}' IS DISTINCT FROM o->>'bootstrap_intent_sha256'
    OR s#>>'{reservation,format}' IS DISTINCT FROM 'aep.allocation-current-reservation.v1'
    OR s->'reservation'->'bindings'->>current_database() IS DISTINCT FROM encode(sha256(aep.domain_current_ack(NEW.original)),'hex')
   THEN RAISE EXCEPTION 'domain_current_seal'; END IF;
  END IF;
  RETURN NEW;
 END IF;
 SELECT * INTO STRICT b FROM aep.domain_current_binding WHERE singleton;
 IF b.seal IS NULL THEN RAISE EXCEPTION 'domain_current_unsealed'; END IF;
 o:=convert_from(b.original,'UTF8')::jsonb;s:=convert_from(b.seal,'UTF8')::jsonb;
 IF TG_TABLE_NAME='domain_current_denial' THEN
  IF TG_OP<>'INSERT' THEN RAISE EXCEPTION 'domain_current_immutable'; END IF;
  d:=convert_from(NEW.record,'UTF8')::jsonb;c:=d->'command';PERFORM aep.domain_current_command(c);
  IF NEW.record IS DISTINCT FROM aep.domain_current_denial_bytes(d) THEN RAISE EXCEPTION 'domain_current_denial'; END IF;
  SELECT convert_from(record,'UTF8')::jsonb INTO STRICT h FROM aep.domain_enrollment_head WHERE singleton;
  IF d->>'format' IS DISTINCT FROM 'aep.allocation-current-denial.v1' OR d->>'authority_sha256' IS DISTINCT FROM o->>'authority_sha256'
   OR d->>'domain' IS DISTINCT FROM current_database() OR c->>'action' IS DISTINCT FROM 'close'
   OR c->>'enrollment_id' IS DISTINCT FROM o#>>'{domain_original,enrollment_id}'
   OR c->>'authority_sha256' IS DISTINCT FROM o#>>'{domain_original,enrollment_authority_sha256}'
   OR h->>'state' IS DISTINCT FROM 'enrolled' OR h->'revision' IS DISTINCT FROM c->'expected_revision' OR h->'fence' IS DISTINCT FROM c->'expected_fence'
   OR h->>'authority_sha256' IS DISTINCT FROM c->>'authority_sha256'
   OR d->>'reservation_sha256' IS DISTINCT FROM encode(sha256(aep.domain_current_reservation(s->'reservation')),'hex')
  THEN RAISE EXCEPTION 'domain_current_denial'; END IF;
  RETURN NEW;
 END IF;
 SELECT convert_from(record,'UTF8')::jsonb INTO d FROM aep.domain_current_denial WHERE singleton;
 n:=convert_from(NEW.record,'UTF8')::jsonb;
 IF TG_TABLE_NAME='domain_enrollment_head' THEN
  IF n->>'authority_sha256' IS DISTINCT FROM o#>>'{domain_original,enrollment_authority_sha256}'
   OR n#>>'{authority,enrollment_id}' IS DISTINCT FROM o#>>'{domain_original,enrollment_id}'
   OR n#>'{authority,identity}' IS DISTINCT FROM o->'identity'
   OR n#>>'{authority,domain}' IS DISTINCT FROM current_database()
   OR n->>'authority_sha256' IS DISTINCT FROM encode(sha256(aep.domain_current_authority(n->'authority')),'hex')
  THEN RAISE EXCEPTION 'domain_current_scope'; END IF;
  FOREACH k IN ARRAY ARRAY['enrollment_id','installation_operation_id','original_authority_sha256','database_origin_sha256','schema_origin_sha256','binding_sha256','journal_pin_sha256'] LOOP
   IF n->'authority'->k IS DISTINCT FROM o->'domain_original'->k THEN RAISE EXCEPTION 'domain_current_scope'; END IF;
  END LOOP;
  FOREACH k IN ARRAY ARRAY['global_policy_sha256','window_id','window_start','window_end'] LOOP
   IF n->'authority'->k IS DISTINCT FROM o->k THEN RAISE EXCEPTION 'domain_current_scope'; END IF;
  END LOOP;
  IF n->>'state'='closed' THEN
   h:=convert_from(OLD.record,'UTF8')::jsonb;c:=d->'command';
   IF d IS NULL OR TG_OP<>'UPDATE'
    OR (h->>'state'='enrolled' AND (h->'revision' IS DISTINCT FROM c->'expected_revision' OR h->'fence' IS DISTINCT FROM c->'expected_fence'))
    OR (h->>'state'='closed' AND (n->'revision' IS DISTINCT FROM h->'revision' OR n->'fence' IS DISTINCT FROM h->'fence'))
   THEN RAISE EXCEPTION 'domain_current_denial_required'; END IF;
  ELSIF d IS NOT NULL THEN RAISE EXCEPTION 'domain_current_denied'; END IF;
 ELSIF TG_TABLE_NAME='domain_enrollment_operations' THEN
  c:=n->'request';PERFORM aep.domain_current_command(c);
  IF NEW.action IS DISTINCT FROM c->>'action' OR NEW.operation_id IS DISTINCT FROM c->>'operation_id'
   OR c->>'authority_sha256' IS DISTINCT FROM o#>>'{domain_original,enrollment_authority_sha256}'
   OR c->>'enrollment_id' IS DISTINCT FROM o#>>'{domain_original,enrollment_id}'
   OR n->>'request_sha256' IS DISTINCT FROM encode(sha256(aep.domain_current_command(c)),'hex')
  THEN RAISE EXCEPTION 'domain_current_operation'; END IF;
  IF c->>'action'='close' THEN
   IF d IS NULL OR c IS DISTINCT FROM d->'command' THEN RAISE EXCEPTION 'domain_current_denial_required'; END IF;
  ELSIF d IS NOT NULL OR n->>'request_sha256' IS DISTINCT FROM o#>>'{domain_original,enrollment_command_sha256}' THEN RAISE EXCEPTION 'domain_current_denied'; END IF;
 ELSIF d IS NOT NULL THEN
  IF current_database()='application_db' THEN
   c:=n#>'{body,request}';
   IF n->>'kind'='enrollment' THEN
    SELECT (convert_from(record,'UTF8')::jsonb#>>'{receipt,sequence}')::bigint INTO close_sequence FROM aep.domain_enrollment_operations WHERE action='close';
    SELECT convert_from(record,'UTF8')::jsonb INTO STRICT h FROM aep.domain_enrollment_head WHERE singleton;
    -- Bind the immutable close anchor now, before later same-transaction tails.
    IF c IS DISTINCT FROM d->'command' OR NEW.sequence IS DISTINCT FROM close_sequence
     OR h->>'state' IS DISTINCT FROM 'closed' OR h->'tail_sequence' IS DISTINCT FROM to_jsonb(NEW.sequence)
     OR h->>'tail_sha256' IS DISTINCT FROM encode(sha256(NEW.record),'hex')
     OR n#>'{body,source_rows}' IS DISTINCT FROM h->'source_rows'
     OR n#>'{body,source_bytes}' IS DISTINCT FROM h->'source_bytes'
    THEN RAISE EXCEPTION 'domain_current_tail'; END IF;
   ELSIF n->>'kind'='c10' THEN
    IF coalesce(c->>'transition','') NOT IN ('unknown','complete','revoke') THEN RAISE EXCEPTION 'domain_current_denied'; END IF;
    SELECT record INTO prior_raw FROM aep.domain_enrollment_tail
     WHERE convert_from(record,'UTF8')::jsonb->>'kind'='c10'
     AND convert_from(record,'UTF8')::jsonb#>'{body,request,identity}'=c->'identity' ORDER BY sequence DESC LIMIT 1;
    prior:=convert_from(prior_raw,'UTF8')::jsonb;before_:=c->'before';after_:=c->'after';
    IF prior IS NULL OR prior#>'{body,request,after}' IS DISTINCT FROM before_
     OR prior#>'{body,request,qualification_binding}' IS DISTINCT FROM c->'qualification_binding'
     OR n#>>'{body,previous_grant_tail_sha256}' IS DISTINCT FROM encode(sha256(prior_raw),'hex')
     OR (after_->>'reservation_revision')::bigint IS DISTINCT FROM (before_->>'reservation_revision')::bigint+1
    THEN RAISE EXCEPTION 'domain_current_tail'; END IF;
    IF c->>'transition'='unknown' THEN
     IF before_->>'state' IS DISTINCT FROM 'claimed' OR after_->>'state' IS DISTINCT FROM 'unknown' THEN RAISE EXCEPTION 'domain_current_tail'; END IF;
     allowed:=ARRAY['reservation_revision','state'];
    ELSIF c->>'transition'='complete' THEN
     IF coalesce(before_->>'state','') NOT IN ('claimed','unknown') OR before_->'revoked_at' IS DISTINCT FROM 'null'::jsonb
      OR after_->>'state' IS DISTINCT FROM 'completed' OR c#>>'{identity,profile}' IS DISTINCT FROM 'project-model-anonymous-synthetic-responses-v1'
      OR after_->'completion_terminal_revision' IS DISTINCT FROM after_->'reservation_revision'
     THEN RAISE EXCEPTION 'domain_current_tail'; END IF;
     allowed:=ARRAY['reservation_revision','state','completion_record_sha256','report_sha256','artifacts_sha256','completion_terminal_revision','settled_cost_microunits'];
    ELSE
     IF before_->'state' IS DISTINCT FROM after_->'state' OR before_->'revoked_at' IS DISTINCT FROM 'null'::jsonb
      OR jsonb_typeof(after_->'revoked_at') IS DISTINCT FROM 'string' THEN RAISE EXCEPTION 'domain_current_tail'; END IF;
     allowed:=ARRAY['reservation_revision','revoked_at'];
    END IF;
    IF before_-allowed IS DISTINCT FROM after_-allowed THEN RAISE EXCEPTION 'domain_current_tail'; END IF;
   ELSIF n->>'kind'='source' THEN
    IF c->>'transition' IS DISTINCT FROM 'refuse' THEN RAISE EXCEPTION 'domain_current_denied'; END IF;
    SELECT record INTO prior_raw FROM aep.domain_enrollment_tail
     WHERE convert_from(record,'UTF8')::jsonb->>'kind'='source'
     AND convert_from(record,'UTF8')::jsonb#>'{body,request,identity}'=c->'identity' ORDER BY sequence DESC LIMIT 1;
    prior:=convert_from(prior_raw,'UTF8')::jsonb;before_:=c->'before';after_:=c->'after';
    IF prior IS NULL OR prior#>'{body,request,after}' IS DISTINCT FROM before_
     OR n#>>'{body,previous_source_tail_sha256}' IS DISTINCT FROM encode(sha256(prior_raw),'hex')
     OR coalesce(before_->>'phase','') NOT IN ('admitted','planned') OR after_->>'phase' IS DISTINCT FROM 'refused'
     OR (after_->>'revision')::bigint IS DISTINCT FROM (before_->>'revision')::bigint+1
     OR after_->'plan_sha256' IS DISTINCT FROM before_->'plan_sha256'
     OR c->>'operation_state' IS DISTINCT FROM 'failed' OR c->'plan' IS DISTINCT FROM 'null'::jsonb
     OR c->'blocking_codes' IS DISTINCT FROM '["qualification_unavailable"]'::jsonb
     OR coalesce(c#>>'{identity,operation_kind}','') NOT IN ('probe','activate')
     OR (c#>>'{identity,operation_kind}'='activate' AND before_->>'phase' IS DISTINCT FROM 'planned')
    THEN RAISE EXCEPTION 'domain_current_tail'; END IF;
    IF EXISTS(
     SELECT 1 FROM (SELECT DISTINCT ON (v#>'{body,request,identity}') v FROM
      (SELECT convert_from(record,'UTF8')::jsonb v FROM aep.domain_enrollment_tail) all_tails
      WHERE v->>'kind'='c10' ORDER BY v#>'{body,request,identity}',(v->>'sequence')::bigint DESC) grants
     WHERE v#>>'{body,request,after,state}' IN ('claimed','unknown','completed')
      AND v#>'{body,request,identity,deployment_id}'=c#>'{identity,deployment_id}'
      AND v#>'{body,request,identity,environment_id}'=c#>'{identity,environment_id}'
      AND v#>'{body,request,identity,operation_id}'=c#>'{identity,operation_id}'
      AND ((c#>>'{identity,operation_kind}'='activate' AND v#>>'{body,request,identity,profile}'='model-publication-component-v1' AND v#>'{body,request,qualification_binding}'='null'::jsonb)
       OR (c#>>'{identity,operation_kind}'='probe' AND v#>>'{body,request,identity,profile}'='project-model-anonymous-synthetic-responses-v1'
        AND v#>'{body,request,qualification_binding,tenant_id}'=c#>'{identity,tenant_id}'
        AND v#>'{body,request,qualification_binding,application_project_id}'=c#>'{identity,application_project_id}'
        AND v#>'{body,request,qualification_binding,configuration_id}'=c#>'{identity,configuration_id}'
        AND v#>'{body,request,qualification_binding,configuration_revision}'=c#>'{identity,configuration_revision}'))
    ) THEN RAISE EXCEPTION 'domain_current_tail'; END IF;
   ELSE RAISE EXCEPTION 'domain_current_tail'; END IF;
  ELSIF n#>>'{receipt_body,request_sha256}' IS DISTINCT FROM encode(sha256(aep.domain_current_command(d->'command')),'hex')
  THEN RAISE EXCEPTION 'domain_current_tail'; END IF;
 END IF;
 RETURN NEW;
END;
"""
CONSISTENCY_BODY = r"""
DECLARE h jsonb; d jsonb; op jsonb; tail jsonb; tail_raw bytea; prior_raw bytea; current_raw bytea; c jsonb; seq bigint; current_seq bigint; count_ bigint; latest_ bigint;
BEGIN
 SELECT convert_from(record,'UTF8')::jsonb INTO h FROM aep.domain_enrollment_head WHERE singleton;
 IF h IS NULL THEN RAISE EXCEPTION 'domain_current_incomplete'; END IF;
 -- The original enrollment anchor remains fixed even when Application's
 -- current head advances through legitimate C10/source tails or closes.
 SELECT convert_from(record,'UTF8')::jsonb INTO STRICT op FROM aep.domain_enrollment_operations WHERE action='enroll';
 c:=op->'request';
 seq:=CASE WHEN current_database()='application_db' THEN (op#>>'{receipt,sequence}')::bigint ELSE 1 END;
 current_seq:=CASE WHEN current_database()='application_db' THEN (h->>'tail_sequence')::bigint ELSE (h->>'revision')::bigint END;
 SELECT record INTO STRICT tail_raw FROM aep.domain_enrollment_tail WHERE sequence=seq;
 tail:=convert_from(tail_raw,'UTF8')::jsonb;
 SELECT record INTO prior_raw FROM aep.domain_enrollment_tail WHERE sequence=seq-1;
 SELECT record INTO STRICT current_raw FROM aep.domain_enrollment_tail WHERE sequence=current_seq;
 SELECT count(*),max(sequence) INTO count_,latest_ FROM aep.domain_enrollment_tail;
 IF c->>'action' IS DISTINCT FROM 'enroll'
  OR c->'expected_revision' IS DISTINCT FROM '0'::jsonb OR c->'expected_fence' IS DISTINCT FROM '0'::jsonb
  OR c->>'authority_sha256' IS DISTINCT FROM h->>'authority_sha256'
  OR c->>'enrollment_id' IS DISTINCT FROM h#>>'{authority,enrollment_id}'
  OR op->>'request_sha256' IS DISTINCT FROM encode(sha256(aep.domain_current_command(c)),'hex')
  OR op#>>'{receipt,request_sha256}' IS DISTINCT FROM op->>'request_sha256'
  OR op#>>'{receipt,authority_sha256}' IS DISTINCT FROM h->>'authority_sha256'
  OR op#>'{receipt,qualified_for_runtime}' IS DISTINCT FROM 'false'::jsonb
  OR op#>>'{receipt,tail_sha256}' IS DISTINCT FROM encode(sha256(tail_raw),'hex')
  OR tail->>'predecessor_sha256' IS DISTINCT FROM encode(sha256(prior_raw),'hex')
  OR h->>'tail_sha256' IS DISTINCT FROM encode(sha256(current_raw),'hex')
  OR current_seq<seq OR count_ IS DISTINCT FROM current_seq OR latest_ IS DISTINCT FROM current_seq
  OR (h->>'state' IS DISTINCT FROM 'enrolled' AND h->>'state' IS DISTINCT FROM 'closed')
 THEN RAISE EXCEPTION 'domain_current_enroll_correspondence'; END IF;
 IF current_database()='application_db' THEN
  IF h->'schema_version' IS DISTINCT FROM '3'::jsonb OR op->'schema_version' IS DISTINCT FROM '3'::jsonb
   OR tail->'schema_version' IS DISTINCT FROM '3'::jsonb OR op#>'{receipt,schema_version}' IS DISTINCT FROM '3'::jsonb
   OR op#>>'{receipt,kind}' IS DISTINCT FROM 'enroll'
   OR op#>>'{receipt,enrollment_id}' IS DISTINCT FROM c->>'enrollment_id'
   OR tail->'sequence' IS DISTINCT FROM to_jsonb(seq) OR tail->>'kind' IS DISTINCT FROM 'enrollment'
   OR tail->>'authority_sha256' IS DISTINCT FROM h->>'authority_sha256'
   OR tail->>'enrollment_id' IS DISTINCT FROM c->>'enrollment_id'
   OR tail#>'{body,request}' IS DISTINCT FROM c OR tail#>>'{body,request_sha256}' IS DISTINCT FROM op->>'request_sha256'
   OR tail#>>'{body,state}' IS DISTINCT FROM 'enrolled'
   OR tail#>'{body,before_revision}' IS DISTINCT FROM '0'::jsonb OR tail#>'{body,before_fence}' IS DISTINCT FROM '0'::jsonb
   OR tail#>'{body,revision}' IS DISTINCT FROM '1'::jsonb OR tail#>'{body,fence}' IS DISTINCT FROM '1'::jsonb
   OR tail#>'{body,inventory_sha256}' IS DISTINCT FROM h->'inventory_sha256'
   OR (current_seq=seq AND (tail#>'{body,source_rows}' IS DISTINCT FROM h->'source_rows'
       OR tail#>'{body,source_bytes}' IS DISTINCT FROM h->'source_bytes'
       OR h->'source_sha256' IS DISTINCT FROM h->'inventory_sha256'))
  THEN RAISE EXCEPTION 'domain_current_enroll_correspondence'; END IF;
 ELSE
  IF h->'schema_version' IS DISTINCT FROM '1'::jsonb OR op->'schema_version' IS DISTINCT FROM '1'::jsonb
   OR tail->'schema_version' IS DISTINCT FROM '1'::jsonb OR op#>'{receipt,schema_version}' IS DISTINCT FROM '1'::jsonb
   OR tail->'receipt_body' IS DISTINCT FROM ((op->'receipt')-'tail_sha256')
   OR tail->>'scope_sha256' IS DISTINCT FROM h->>'authority_sha256'
   OR op#>'{receipt,authority}' IS DISTINCT FROM h->'authority'
   OR op#>>'{receipt,operation_id}' IS DISTINCT FROM c->>'operation_id'
   OR op#>>'{receipt,state}' IS DISTINCT FROM 'enrolled' OR op#>>'{receipt,action}' IS DISTINCT FROM 'enroll'
   OR op#>'{receipt,before_revision}' IS DISTINCT FROM '0'::jsonb OR op#>'{receipt,before_fence}' IS DISTINCT FROM '0'::jsonb
   OR op#>'{receipt,revision}' IS DISTINCT FROM '1'::jsonb OR op#>'{receipt,fence}' IS DISTINCT FROM '1'::jsonb
   OR op#>'{receipt,inventory_sha256}' IS DISTINCT FROM h->'inventory_sha256'
   OR (h->>'state'='enrolled' AND (h->'close_reserved_rows' IS DISTINCT FROM '2'::jsonb OR h->'close_reserved_bytes' IS DISTINCT FROM '98304'::jsonb))
  THEN RAISE EXCEPTION 'domain_current_enroll_correspondence'; END IF;
 END IF;
 IF h->>'state'='enrolled' THEN
  IF h->'revision' IS DISTINCT FROM '1'::jsonb OR h->'fence' IS DISTINCT FROM '1'::jsonb THEN RAISE EXCEPTION 'domain_current_enroll_correspondence'; END IF;
  RETURN NULL;
 END IF;
 SELECT convert_from(record,'UTF8')::jsonb INTO STRICT d FROM aep.domain_current_denial WHERE singleton;
 SELECT convert_from(record,'UTF8')::jsonb INTO STRICT op FROM aep.domain_enrollment_operations WHERE action='close';
 c:=d->'command';
 seq:=CASE WHEN current_database()='application_db' THEN (op#>>'{receipt,sequence}')::bigint ELSE 2 END;
 SELECT record INTO STRICT tail_raw FROM aep.domain_enrollment_tail WHERE sequence=seq;
 tail:=convert_from(tail_raw,'UTF8')::jsonb;
 SELECT record INTO STRICT prior_raw FROM aep.domain_enrollment_tail WHERE sequence=seq-1;
 IF op->'request' IS DISTINCT FROM c OR op->>'request_sha256' IS DISTINCT FROM encode(sha256(aep.domain_current_command(c)),'hex')
  OR tail->>'predecessor_sha256' IS DISTINCT FROM encode(sha256(prior_raw),'hex')
  OR op#>>'{receipt,tail_sha256}' IS DISTINCT FROM encode(sha256(tail_raw),'hex')
  OR current_seq<seq
  OR (h->>'revision')::bigint IS DISTINCT FROM (c->>'expected_revision')::bigint+1
  OR (h->>'fence')::bigint IS DISTINCT FROM (c->>'expected_fence')::bigint+1
  OR op#>'{receipt,qualified_for_runtime}' IS DISTINCT FROM 'false'::jsonb
  OR op#>>'{receipt,request_sha256}' IS DISTINCT FROM op->>'request_sha256'
 THEN RAISE EXCEPTION 'domain_current_close_correspondence'; END IF;
 IF current_database()='application_db' THEN
  IF tail->>'kind' IS DISTINCT FROM 'enrollment' OR tail#>'{body,request}' IS DISTINCT FROM c
   OR tail#>>'{body,state}' IS DISTINCT FROM 'closed' OR tail#>'{body,revision}' IS DISTINCT FROM h->'revision' OR tail#>'{body,fence}' IS DISTINCT FROM h->'fence'
   OR op#>>'{receipt,kind}' IS DISTINCT FROM 'close' OR tail->'sequence' IS DISTINCT FROM to_jsonb(seq)
   OR op#>>'{receipt,authority_sha256}' IS DISTINCT FROM c->>'authority_sha256'
   OR op#>>'{receipt,enrollment_id}' IS DISTINCT FROM c->>'enrollment_id'
   OR tail#>'{body,before_revision}' IS DISTINCT FROM c->'expected_revision'
   OR tail#>'{body,before_fence}' IS DISTINCT FROM c->'expected_fence'
   OR tail#>>'{body,request_sha256}' IS DISTINCT FROM op->>'request_sha256'
   OR tail#>'{body,inventory_sha256}' IS DISTINCT FROM h->'inventory_sha256'
   OR (current_seq=seq AND (tail#>'{body,source_rows}' IS DISTINCT FROM h->'source_rows'
       OR tail#>'{body,source_bytes}' IS DISTINCT FROM h->'source_bytes'))
   OR op#>'{receipt,schema_version}' IS DISTINCT FROM '3'::jsonb
  THEN RAISE EXCEPTION 'domain_current_close_correspondence'; END IF;
 ELSIF tail->'receipt_body' IS DISTINCT FROM ((op->'receipt')-'tail_sha256')
 OR op#>>'{receipt,state}' IS DISTINCT FROM 'closed' OR op#>>'{receipt,action}' IS DISTINCT FROM 'close'
 OR op#>'{receipt,revision}' IS DISTINCT FROM h->'revision' OR op#>'{receipt,fence}' IS DISTINCT FROM h->'fence'
 OR op#>'{receipt,authority}' IS DISTINCT FROM h->'authority'
 OR op#>'{receipt,before_revision}' IS DISTINCT FROM c->'expected_revision'
 OR op#>'{receipt,before_fence}' IS DISTINCT FROM c->'expected_fence'
 OR op#>>'{receipt,operation_id}' IS DISTINCT FROM c->>'operation_id'
 OR op#>'{receipt,inventory_sha256}' IS DISTINCT FROM h->'inventory_sha256'
 OR op#>>'{receipt,authority_sha256}' IS DISTINCT FROM h->>'authority_sha256'
 OR tail->>'scope_sha256' IS DISTINCT FROM h->>'authority_sha256'
 OR h->'close_reserved_rows' IS DISTINCT FROM '0'::jsonb OR h->'close_reserved_bytes' IS DISTINCT FROM '0'::jsonb
 OR h->'schema_version' IS DISTINCT FROM '1'::jsonb OR op->'schema_version' IS DISTINCT FROM '1'::jsonb
 OR tail->'schema_version' IS DISTINCT FROM '1'::jsonb OR op#>'{receipt,schema_version}' IS DISTINCT FROM '1'::jsonb
 THEN RAISE EXCEPTION 'domain_current_close_correspondence'; END IF;
 RETURN NULL;
END;
"""
FUNCTIONS = {
    "domain_current_command": ("v jsonb", "jsonb", "bytea", COMMAND_BODY),
    "domain_current_original": ("v jsonb", "jsonb", "bytea", ORIGINAL_BODY),
    "domain_current_ack": ("raw bytea", "bytea", "bytea", ACK_BODY),
    "domain_current_reservation": ("v jsonb", "jsonb", "bytea", RESERVATION_BODY),
    "domain_current_binding_bytes": ("v jsonb", "jsonb", "bytea", BINDING_BODY),
    "domain_current_seal_bytes": ("v jsonb", "jsonb", "bytea", SEAL_BODY),
    "domain_current_denial_bytes": ("v jsonb", "jsonb", "bytea", DENIAL_BODY),
    "domain_current_authority": ("v jsonb", "jsonb", "bytea", AUTHORITY_BODY),
    "domain_current_guard": ("", "", "trigger", GUARD_BODY),
    "domain_current_consistency": ("", "", "trigger", CONSISTENCY_BODY),
}


def create_schema(connection, binding):
    """Fixed DDL owner for the unnumbered contribution, not original admission."""
    owner, migration, runtime = (binding[k + "_role"] for k in ("owner", "migration", "runtime"))
    require(binding["database_name"] in DOMAINS)
    for name, (args, types, result, body) in FUNCTIONS.items():
        body = body.replace("$OWNER$", sql.Literal(owner).as_string(connection)).replace(
            "$MIGRATION$", sql.Literal(migration).as_string(connection)
        )
        connection.execute(
            sql.SQL(
                "CREATE FUNCTION aep.{}("
                + args
                + ") RETURNS "
                + result
                + " LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS {}"
            ).format(sql.Identifier(name), sql.Literal(body))
        )
        connection.execute(
            sql.SQL("REVOKE ALL ON FUNCTION aep.{}(" + types + ") FROM PUBLIC, {}").format(
                sql.Identifier(name), sql.Identifier(runtime)
            )
        )
    connection.execute(
        "CREATE TABLE aep.domain_current_binding (singleton boolean NOT NULL PRIMARY KEY CHECK(singleton),original bytea NOT NULL CHECK(octet_length(original) BETWEEN 1 AND 32768),original_sha256 text NOT NULL CHECK(original_sha256=encode(sha256(original),'hex')),seal bytea CHECK(octet_length(seal) BETWEEN 1 AND 32768),seal_sha256 text CHECK(seal_sha256=encode(sha256(seal),'hex')),CHECK((seal IS NULL)=(seal_sha256 IS NULL)),CHECK(octet_length(original)+coalesce(octet_length(seal),0)+129<=65536))"
    )
    connection.execute(
        "CREATE TABLE aep.domain_current_denial (singleton boolean NOT NULL PRIMARY KEY CHECK(singleton),record bytea NOT NULL CHECK(octet_length(record) BETWEEN 1 AND 32768),record_sha256 text NOT NULL CHECK(record_sha256=encode(sha256(record),'hex')))"
    )
    for table in TABLES:
        relation = sql.Identifier("aep", table)
        connection.execute(sql.SQL("ALTER TABLE {} ENABLE ROW LEVEL SECURITY").format(relation))
        connection.execute(sql.SQL("ALTER TABLE {} FORCE ROW LEVEL SECURITY").format(relation))
        connection.execute(
            sql.SQL(
                "CREATE POLICY original_owner ON {} TO {} USING (session_user={}) WITH CHECK(session_user={})"
            ).format(
                relation, sql.Identifier(owner), sql.Literal(migration), sql.Literal(migration)
            )
        )
        connection.execute(
            sql.SQL("REVOKE ALL ON {} FROM PUBLIC, {}").format(relation, sql.Identifier(runtime))
        )
        connection.execute(
            sql.SQL(
                "CREATE TRIGGER current_custody BEFORE INSERT OR UPDATE OR DELETE ON {} FOR EACH ROW EXECUTE FUNCTION aep.domain_current_guard()"
            ).format(relation)
        )
        connection.execute(
            sql.SQL(
                "CREATE TRIGGER current_custody_truncate BEFORE TRUNCATE ON {} FOR EACH STATEMENT EXECUTE FUNCTION aep.domain_current_guard()"
            ).format(relation)
        )
    for table in ENROLLMENT_TABLES:
        relation = sql.Identifier("aep", table)
        connection.execute(
            sql.SQL(
                "CREATE TRIGGER current_custody BEFORE INSERT OR UPDATE ON {} FOR EACH ROW EXECUTE FUNCTION aep.domain_current_guard()"
            ).format(relation)
        )
        connection.execute(
            sql.SQL(
                "CREATE CONSTRAINT TRIGGER current_custody_complete AFTER INSERT OR UPDATE ON {} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION aep.domain_current_consistency()"
            ).format(relation)
        )
