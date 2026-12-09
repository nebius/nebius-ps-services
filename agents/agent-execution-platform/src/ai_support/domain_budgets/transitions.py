"""Fixed database-owned reservation transitions; no runtime enrollment or refund."""

# name: (typed arguments, return type, language, volatility, security definer, body)
PRIMITIVES = {
    "budget_text": (
        "value text",
        "boolean",
        "sql",
        "IMMUTABLE",
        False,
        " SELECT length(value) BETWEEN 1 AND 128 ",
    ),
    "budget_digest": (
        "value text",
        "boolean",
        "sql",
        "IMMUTABLE",
        False,
        " SELECT value ~ '^[a-f0-9]{64}$' ",
    ),
    "budget_positive": (
        "value bigint",
        "boolean",
        "sql",
        "IMMUTABLE",
        False,
        " SELECT value BETWEEN 1 AND 9007199254740991 ",
    ),
    "budget_conserved": (
        "ceiling bigint,held bigint,children bigint",
        "boolean",
        "sql",
        "IMMUTABLE",
        False,
        " SELECT ceiling BETWEEN 0 AND 9007199254740991 AND held>=0 AND children>=0 AND held<=ceiling AND children<=ceiling-held ",
    ),
    "budget_partitioned": (
        "ceiling bigint,held bigint",
        "boolean",
        "sql",
        "IMMUTABLE",
        False,
        " SELECT aep.budget_conserved(ceiling,held,0) ",
    ),
    "budget_domain": (
        "value text",
        "boolean",
        "sql",
        "STABLE",
        False,
        " SELECT value=current_database() AND value IN ('application_db','knowledge_db','memory_db') ",
    ),
    "budget_owner": (
        "value text",
        "boolean",
        "sql",
        "STABLE",
        False,
        " SELECT (current_database()='application_db' AND value IN ('case','run','job')) OR (current_database() IN ('knowledge_db','memory_db') AND value='job') ",
    ),
    "budget_time": (
        "value timestamptz",
        "boolean",
        "sql",
        "STABLE",
        False,
        " SELECT isfinite(value) AND extract(year FROM value AT TIME ZONE 'UTC') BETWEEN 1 AND 9999 ",
    ),
    "budget_window": (
        "started timestamptz,ended timestamptz",
        "boolean",
        "sql",
        "STABLE",
        False,
        " SELECT aep.budget_time(started) AND aep.budget_time(ended) AND started<ended ",
    ),
    "budget_json_amount": (
        "value jsonb",
        "boolean",
        "sql",
        "IMMUTABLE",
        False,
        " SELECT CASE WHEN jsonb_typeof(value)='number' AND value::text ~ '^[0-9]+$' THEN value::text::numeric BETWEEN 0 AND 9007199254740991 ELSE false END ",
    ),
}

LOCK = """
DECLARE allocation aep.budget_allocations; project aep.budget_projects;
        target aep.budget_envelopes; ancestor aep.budget_envelopes; item text;
BEGIN
 IF nullif(current_setting('aep.tenant_id',true),'') IS DISTINCT FROM tenant
    OR nullif(current_setting('aep.project_id',true),'') IS DISTINCT FROM project_id
    OR NOT coalesce(aep.budget_text(nullif(current_setting('aep.principal_id',true),'')),false)
 THEN RAISE EXCEPTION 'domain_budget_scope'; END IF;
 SELECT * INTO allocation FROM aep.budget_allocations WHERE tenant_id=tenant FOR UPDATE;
 IF NOT FOUND OR NOT aep.budget_domain(allocation.domain) THEN RAISE EXCEPTION 'domain_budget_allocation'; END IF;
 SELECT * INTO project FROM aep.budget_projects WHERE tenant_id=tenant AND application_project_id=project_id FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'domain_budget_project'; END IF;
 SELECT * INTO target FROM aep.budget_envelopes WHERE tenant_id=tenant AND application_project_id=project_id AND envelope_id=identifier;
 IF NOT FOUND OR cardinality(target.path) NOT BETWEEN 1 AND 32 THEN RAISE EXCEPTION 'domain_budget_envelope'; END IF;
 FOREACH item IN ARRAY target.path LOOP
  SELECT * INTO ancestor FROM aep.budget_envelopes WHERE tenant_id=tenant AND application_project_id=project_id AND envelope_id=item FOR UPDATE;
  IF NOT FOUND OR ancestor.root_id<>target.root_id THEN RAISE EXCEPTION 'domain_budget_lineage'; END IF;
 END LOOP;
 SELECT * INTO target FROM aep.budget_envelopes WHERE tenant_id=tenant AND application_project_id=project_id AND envelope_id=identifier;
 RETURN target;
END
"""

IMMUTABLE = """
BEGIN
 IF TG_OP<>'UPDATE' THEN RAISE EXCEPTION 'domain_budget_history'; END IF;
 IF TG_TABLE_NAME='budget_allocations' THEN
  IF (to_jsonb(NEW)-ARRAY['tokens_partitioned','tool_calls_partitioned','cost_microunits_partitioned','fence','closed','fence_receipt'])
     IS DISTINCT FROM (to_jsonb(OLD)-ARRAY['tokens_partitioned','tool_calls_partitioned','cost_microunits_partitioned','fence','closed','fence_receipt'])
     OR NEW.tokens_partitioned<OLD.tokens_partitioned OR NEW.tool_calls_partitioned<OLD.tool_calls_partitioned
     OR NEW.cost_microunits_partitioned<OLD.cost_microunits_partitioned
  THEN RAISE EXCEPTION 'domain_budget_immutable'; END IF;
  IF (NEW.fence,NEW.closed,NEW.fence_receipt) IS DISTINCT FROM (OLD.fence,OLD.closed,OLD.fence_receipt) THEN
   IF OLD.closed OR NOT NEW.closed OR NEW.fence<>OLD.fence+1
      OR NEW.fence_receipt IS DISTINCT FROM jsonb_build_object('domain',NEW.domain,'tenant_id',NEW.tenant_id,'fence',NEW.fence,'closed',true,'qualified_for_runtime',false)
   THEN RAISE EXCEPTION 'domain_budget_fence'; END IF;
  END IF;
 ELSIF TG_TABLE_NAME='budget_projects' THEN
  IF (to_jsonb(NEW)-ARRAY['tokens_partitioned','tool_calls_partitioned','cost_microunits_partitioned'])
     IS DISTINCT FROM (to_jsonb(OLD)-ARRAY['tokens_partitioned','tool_calls_partitioned','cost_microunits_partitioned'])
     OR NEW.tokens_partitioned<OLD.tokens_partitioned OR NEW.tool_calls_partitioned<OLD.tool_calls_partitioned
     OR NEW.cost_microunits_partitioned<OLD.cost_microunits_partitioned
  THEN RAISE EXCEPTION 'domain_budget_immutable'; END IF;
 ELSIF TG_TABLE_NAME='budget_envelopes' THEN
  IF (to_jsonb(NEW)-ARRAY['tokens_held','tokens_children','tool_calls_held','tool_calls_children','cost_microunits_held','cost_microunits_children'])
     IS DISTINCT FROM (to_jsonb(OLD)-ARRAY['tokens_held','tokens_children','tool_calls_held','tool_calls_children','cost_microunits_held','cost_microunits_children'])
     OR NEW.tokens_held<OLD.tokens_held OR NEW.tokens_children<OLD.tokens_children
     OR NEW.tool_calls_held<OLD.tool_calls_held OR NEW.tool_calls_children<OLD.tool_calls_children
     OR NEW.cost_microunits_held<OLD.cost_microunits_held OR NEW.cost_microunits_children<OLD.cost_microunits_children
  THEN RAISE EXCEPTION 'domain_budget_immutable'; END IF;
 ELSE RAISE EXCEPTION 'domain_budget_history'; END IF;
 RETURN NEW;
END
"""

PARTITION = """
DECLARE allocation aep.budget_allocations; parent aep.budget_envelopes;
BEGIN
 IF TG_TABLE_NAME='budget_allocations' THEN
  IF NEW.fence<>1 OR NEW.closed OR NEW.fence_receipt IS NOT NULL
     OR NEW.tokens_partitioned<>0 OR NEW.tool_calls_partitioned<>0 OR NEW.cost_microunits_partitioned<>0
  THEN RAISE EXCEPTION 'domain_budget_initial'; END IF;
  RETURN NEW;
 END IF;
 SELECT * INTO allocation FROM aep.budget_allocations WHERE tenant_id=NEW.tenant_id FOR UPDATE;
 IF NOT FOUND OR allocation.closed OR NOT aep.budget_domain(allocation.domain)
 THEN RAISE EXCEPTION 'domain_budget_allocation'; END IF;
 IF TG_TABLE_NAME='budget_projects' THEN
  IF NEW.tokens_partitioned<>0 OR NEW.tool_calls_partitioned<>0 OR NEW.cost_microunits_partitioned<>0
  THEN RAISE EXCEPTION 'domain_budget_initial'; END IF;
  UPDATE aep.budget_allocations SET tokens_partitioned=tokens_partitioned+NEW.tokens_limit,
    tool_calls_partitioned=tool_calls_partitioned+NEW.tool_calls_limit,
    cost_microunits_partitioned=cost_microunits_partitioned+NEW.cost_microunits_limit WHERE tenant_id=NEW.tenant_id;
 ELSE
  IF NEW.revision<>1 OR NEW.tokens_held<>0 OR NEW.tokens_children<>0
     OR NEW.tool_calls_held<>0 OR NEW.tool_calls_children<>0 OR NEW.cost_microunits_held<>0 OR NEW.cost_microunits_children<>0
     OR NEW.deadline<=allocation.window_start OR NEW.deadline>allocation.window_end
  THEN RAISE EXCEPTION 'domain_budget_initial'; END IF;
  PERFORM 1 FROM aep.budget_projects WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'domain_budget_project'; END IF;
  IF NEW.parent_id IS NULL THEN
   NEW.root_id:=NEW.envelope_id; NEW.path:=ARRAY[NEW.envelope_id];
   UPDATE aep.budget_projects SET tokens_partitioned=tokens_partitioned+NEW.tokens_limit,
      tool_calls_partitioned=tool_calls_partitioned+NEW.tool_calls_limit,
      cost_microunits_partitioned=cost_microunits_partitioned+NEW.cost_microunits_limit
      WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id;
  ELSE
   parent:=aep.budget_lock(NEW.tenant_id,NEW.application_project_id,NEW.parent_id);
   IF NEW.deadline>parent.deadline OR cardinality(parent.path)>=32 OR NEW.envelope_id=ANY(parent.path)
   THEN RAISE EXCEPTION 'domain_budget_lineage'; END IF;
   NEW.root_id:=parent.root_id; NEW.path:=parent.path || NEW.envelope_id;
   UPDATE aep.budget_envelopes SET tokens_children=tokens_children+NEW.tokens_limit,
      tool_calls_children=tool_calls_children+NEW.tool_calls_limit,
      cost_microunits_children=cost_microunits_children+NEW.cost_microunits_limit
      WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id AND envelope_id=NEW.parent_id;
  END IF;
 END IF;
 RETURN NEW;
END
"""

FENCE = """
DECLARE allocation aep.budget_allocations; receipt jsonb;
BEGIN
 IF nullif(current_setting('aep.tenant_id',true),'') IS DISTINCT FROM tenant
    OR NOT coalesce(aep.budget_text(nullif(current_setting('aep.principal_id',true),'')),false)
    OR NOT coalesce(aep.budget_positive(expected),false)
 THEN RAISE EXCEPTION 'domain_budget_scope'; END IF;
 SELECT * INTO allocation FROM aep.budget_allocations WHERE tenant_id=tenant FOR UPDATE;
 IF NOT FOUND OR NOT aep.budget_domain(allocation.domain) THEN RAISE EXCEPTION 'domain_budget_allocation'; END IF;
 IF allocation.closed AND allocation.fence=expected+1 THEN RETURN allocation.fence_receipt; END IF;
 IF allocation.closed OR allocation.fence<>expected OR expected=9007199254740991 THEN RAISE EXCEPTION 'domain_budget_fence'; END IF;
 receipt:=jsonb_build_object('domain',allocation.domain,'tenant_id',tenant,'fence',expected+1,'closed',true,'qualified_for_runtime',false);
 UPDATE aep.budget_allocations SET closed=true,fence=expected+1,fence_receipt=receipt WHERE tenant_id=tenant;
 RETURN receipt;
END
"""

RESERVE = """
DECLARE tenant text; project text; target aep.budget_envelopes; allocation aep.budget_allocations;
        previous aep.budget_requests; bound_request text; key text; semantic jsonb; receipt jsonb;
        token_amount bigint; call_amount bigint; cost_amount bigint; deadline_at timestamptz;
        reservation text;
BEGIN
 IF jsonb_typeof(request) IS DISTINCT FROM 'object' OR octet_length(request::text)>16384
    OR (SELECT array_agg(k ORDER BY k) FROM jsonb_object_keys(request) k)
       IS DISTINCT FROM ARRAY['amounts','deadline','envelope_id','expected_envelope_revision','expected_fence','operation_id','request_digest','request_id']
 THEN RAISE EXCEPTION 'domain_budget_request'; END IF;
 FOREACH key IN ARRAY ARRAY['operation_id','envelope_id','request_id'] LOOP
  IF jsonb_typeof(request->key) IS DISTINCT FROM 'string' OR NOT aep.budget_text(request->>key)
  THEN RAISE EXCEPTION 'domain_budget_request'; END IF;
 END LOOP;
 FOREACH key IN ARRAY ARRAY['expected_envelope_revision','expected_fence'] LOOP
  IF NOT aep.budget_json_amount(request->key) OR (request->>key)::numeric=0
  THEN RAISE EXCEPTION 'domain_budget_request'; END IF;
 END LOOP;
 IF jsonb_typeof(request->'request_digest') IS DISTINCT FROM 'string' OR NOT aep.budget_digest(request->>'request_digest')
    OR jsonb_typeof(request->'deadline') IS DISTINCT FROM 'string'
    OR (request->>'deadline') !~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}T([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9](\\.[0-9]{1,6})?Z$'
    OR jsonb_typeof(request->'amounts') IS DISTINCT FROM 'object'
    OR (SELECT array_agg(k ORDER BY k) FROM jsonb_object_keys(request->'amounts') k)
       IS DISTINCT FROM ARRAY['cost_microunits','tokens','tool_calls']
 THEN RAISE EXCEPTION 'domain_budget_request'; END IF;
 FOREACH key IN ARRAY ARRAY['tokens','tool_calls','cost_microunits'] LOOP
  IF NOT aep.budget_json_amount(request->'amounts'->key) THEN RAISE EXCEPTION 'domain_budget_request'; END IF;
 END LOOP;
 token_amount:=(request#>>'{amounts,tokens}')::bigint;
 call_amount:=(request#>>'{amounts,tool_calls}')::bigint;
 cost_amount:=(request#>>'{amounts,cost_microunits}')::bigint;
 IF token_amount=0 AND call_amount=0 AND cost_amount=0 THEN RAISE EXCEPTION 'domain_budget_request'; END IF;
 deadline_at:=(request->>'deadline')::timestamptz;
 IF NOT aep.budget_time(deadline_at) THEN RAISE EXCEPTION 'domain_budget_request'; END IF;
 tenant:=nullif(current_setting('aep.tenant_id',true),''); project:=nullif(current_setting('aep.project_id',true),'');
 target:=aep.budget_lock(tenant,project,request->>'envelope_id');
 SELECT * INTO allocation FROM aep.budget_allocations WHERE tenant_id=tenant;
 semantic:=request-'operation_id';
 SELECT request_id INTO bound_request FROM aep.budget_operations WHERE tenant_id=tenant AND application_project_id=project AND operation_id=request->>'operation_id';
 IF FOUND AND bound_request IS DISTINCT FROM request->>'request_id' THEN RAISE EXCEPTION 'domain_budget_conflict'; END IF;
 SELECT * INTO previous FROM aep.budget_requests WHERE tenant_id=tenant AND application_project_id=project AND request_id=request->>'request_id';
 IF FOUND THEN
  IF previous.semantic IS DISTINCT FROM semantic THEN RAISE EXCEPTION 'domain_budget_conflict'; END IF;
  IF bound_request IS NULL THEN
   IF (SELECT count(*) FROM aep.budget_operations WHERE tenant_id=tenant AND application_project_id=project AND request_id=request->>'request_id')>=16
   THEN RAISE EXCEPTION 'domain_budget_alias_limit'; END IF;
   INSERT INTO aep.budget_operations VALUES (tenant,project,request->>'operation_id',request->>'request_id');
  END IF;
  RETURN previous.receipt;
 END IF;
 IF allocation.closed OR allocation.fence<>(request->>'expected_fence')::bigint
    OR target.revision<>(request->>'expected_envelope_revision')::bigint
    OR clock_timestamp()<allocation.window_start OR clock_timestamp()>=allocation.window_end
    OR deadline_at>target.deadline OR deadline_at>allocation.window_end OR clock_timestamp()>=deadline_at
 THEN RAISE EXCEPTION 'domain_budget_fenced'; END IF;
 UPDATE aep.budget_envelopes SET tokens_held=tokens_held+token_amount,
    tool_calls_held=tool_calls_held+call_amount,cost_microunits_held=cost_microunits_held+cost_amount
    WHERE tenant_id=tenant AND application_project_id=project AND envelope_id=target.envelope_id;
 reservation:='br:' || encode(sha256(convert_to(jsonb_build_array(allocation.domain,tenant,project,request->>'request_id')::text,'UTF8')),'hex');
 receipt:=jsonb_build_object('format','aep.domain-budget-reservation.v1','domain',allocation.domain,
    'tenant_id',tenant,'application_project_id',project,'reservation_id',reservation,'envelope_id',target.envelope_id,
    'root_id',target.root_id,'operation_id',request->>'operation_id','request_id',request->>'request_id',
    'request_digest',request->>'request_digest','policy_digest',allocation.policy_digest,'window_id',allocation.window_id,
    'recovery_id',allocation.recovery_id,'fence',allocation.fence,'envelope_revision',target.revision,
    'amounts',request->'amounts','deadline',request->>'deadline','accounting_state','held','qualified_for_runtime',false);
 INSERT INTO aep.budget_requests VALUES (tenant,project,request->>'request_id',target.envelope_id,semantic,receipt);
 INSERT INTO aep.budget_operations VALUES (tenant,project,request->>'operation_id',request->>'request_id');
 INSERT INTO aep.budget_intents VALUES (tenant,project,request->>'request_id',
    jsonb_build_object('kind','reservation_recorded','reservation_id',reservation,'request_digest',request->>'request_digest','qualified_for_runtime',false));
 RETURN receipt;
END
"""

FUNCTIONS = {
    "budget_lock": (
        "tenant text,project_id text,identifier text",
        "aep.budget_envelopes",
        "plpgsql",
        "VOLATILE",
        True,
        LOCK,
    ),
    "budget_immutable": ("", "trigger", "plpgsql", "VOLATILE", False, IMMUTABLE),
    "budget_partition": ("", "trigger", "plpgsql", "VOLATILE", True, PARTITION),
    "budget_fence": ("tenant text,expected bigint", "jsonb", "plpgsql", "VOLATILE", True, FENCE),
    "budget_reserve": ("request jsonb", "jsonb", "plpgsql", "VOLATILE", True, RESERVE),
}
