"""Fixed SQL owner: finite input, serialized append and immutable cumulative DAG."""

TRANSITIONS = r"""
CREATE FUNCTION aep.task_graph_policy(raw bytea) RETURNS jsonb LANGUAGE plpgsql
SET search_path=pg_catalog,pg_temp AS $$
DECLARE p jsonb; k text; ceiling bigint;
 limits constant jsonb := '{"max_tasks_per_run":10000,"max_groups_per_run":100,
 "max_dependency_edges_per_run":40000,"max_dependency_depth":32,
 "max_graph_revisions_per_run":100,"max_pending_runs_per_project":1000,
 "max_pending_runs_per_tenant":9007199254740991,"max_pending_runs_global":9007199254740991}';
BEGIN
 IF raw IS NULL OR octet_length(raw) NOT BETWEEN 1 AND 4096
 THEN RAISE EXCEPTION 'Invalid graph policy bytes' USING ERRCODE='23514'; END IF;
 p := convert_from(raw,'UTF8')::jsonb;
 IF jsonb_typeof(p) IS DISTINCT FROM 'object' OR p - ARRAY(SELECT jsonb_object_keys(limits)) != '{}'
 THEN RAISE EXCEPTION 'Invalid graph policy fields' USING ERRCODE='23514'; END IF;
 FOR k,ceiling IN SELECT key,value::bigint FROM jsonb_each_text(limits) LOOP
  IF jsonb_typeof(p->k) IS DISTINCT FROM 'number' OR (p->>k) !~ '^[0-9]{1,16}$'
  THEN RAISE EXCEPTION 'Invalid graph policy integer' USING ERRCODE='23514'; END IF;
  IF (p->>k)::bigint NOT BETWEEN 1 AND ceiling
  THEN RAISE EXCEPTION 'Graph policy exceeds release ceiling' USING ERRCODE='23514'; END IF;
 END LOOP;
 IF (p->>'max_pending_runs_per_project')::bigint > (p->>'max_pending_runs_per_tenant')::bigint
    OR (p->>'max_pending_runs_per_tenant')::bigint > (p->>'max_pending_runs_global')::bigint
 THEN RAISE EXCEPTION 'Invalid pending policy ordering' USING ERRCODE='23514'; END IF;
 RETURN p;
END $$;

CREATE FUNCTION aep.task_graph_context_guard() RETURNS trigger LANGUAGE plpgsql
SET search_path=pg_catalog,pg_temp AS $$ BEGIN
 PERFORM aep.task_graph_policy(NEW.original_policy_bytes);
 PERFORM aep.task_graph_policy(NEW.current_policy_bytes);
 IF TG_OP='INSERT' THEN
  IF NEW.last_revision!=0 OR NEW.closed
  THEN RAISE EXCEPTION 'Graph context must start empty' USING ERRCODE='23514'; END IF;
 ELSIF (to_jsonb(NEW)-ARRAY['current_policy_bytes','last_revision','closed'])
     IS DISTINCT FROM (to_jsonb(OLD)-ARRAY['current_policy_bytes','last_revision','closed'])
     OR NEW.last_revision NOT BETWEEN OLD.last_revision AND OLD.last_revision+1
     OR (OLD.closed AND NOT NEW.closed)
 THEN RAISE EXCEPTION 'Original graph context is immutable' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER graph_context_guard BEFORE INSERT OR UPDATE ON aep.task_graph_contexts
 FOR EACH ROW EXECUTE FUNCTION aep.task_graph_context_guard();

CREATE FUNCTION aep.task_graph_immutable() RETURNS trigger LANGUAGE plpgsql
SET search_path=pg_catalog,pg_temp AS $$ BEGIN
 RAISE EXCEPTION 'Graph history is immutable' USING ERRCODE='23514';
END $$;
CREATE TRIGGER graph_history_immutable BEFORE UPDATE OR DELETE ON aep.task_graph_revisions
 FOR EACH ROW EXECUTE FUNCTION aep.task_graph_immutable();

CREATE FUNCTION aep.task_graph_append() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,pg_temp AS $$
DECLARE c aep.task_graph_contexts; prior aep.task_graph_revisions; r jsonb; t jsonb;
 original_policy jsonb; current_policy jsonb; limits jsonb; graph jsonb := '{}'; proposed jsonb;
 remaining jsonb; done jsonb := '{}'; ready text[]; k text; n integer;
 tasks integer; groups integer; edges integer; depth integer := 0;
BEGIN
 IF NEW.request_bytes IS NULL OR octet_length(NEW.request_bytes) NOT BETWEEN 1 AND 16777216
 THEN RAISE EXCEPTION 'Graph command exceeds byte limit' USING ERRCODE='23514'; END IF;
 r := convert_from(NEW.request_bytes,'UTF8')::jsonb;
 IF jsonb_typeof(r) IS DISTINCT FROM 'object'
    OR r - ARRAY['operation_id','run_id','expected_revision','original_policy_digest','current_policy_digest','tasks'] != '{}'
    OR jsonb_typeof(r->'tasks') IS DISTINCT FROM 'array'
    OR jsonb_typeof(r->'expected_revision') IS DISTINCT FROM 'number'
    OR (r->>'expected_revision') !~ '^[0-9]{1,3}$'
 THEN RAISE EXCEPTION 'Invalid graph command fields' USING ERRCODE='23514'; END IF;
 IF jsonb_array_length(r->'tasks') NOT BETWEEN 1 AND 10000
    OR (r->>'expected_revision')::integer NOT BETWEEN 0 AND 100
 THEN RAISE EXCEPTION 'Invalid graph command bounds' USING ERRCODE='23514'; END IF;
 FOREACH k IN ARRAY ARRAY['operation_id','run_id','original_policy_digest','current_policy_digest'] LOOP
  IF jsonb_typeof(r->k) IS DISTINCT FROM 'string' OR length(r->>k) NOT BETWEEN 1 AND 512
  THEN RAISE EXCEPTION 'Invalid graph command identity' USING ERRCODE='23514'; END IF;
 END LOOP;
 IF r->>'operation_id' IS DISTINCT FROM NEW.operation_id OR r->>'run_id' IS DISTINCT FROM NEW.run_id
    OR (r->>'original_policy_digest') !~ '^[a-f0-9]{64}$' OR (r->>'current_policy_digest') !~ '^[a-f0-9]{64}$'
    OR NEW.tenant_id IS DISTINCT FROM nullif(current_setting('aep.tenant_id',true),'')
    OR NEW.application_project_id IS DISTINCT FROM nullif(current_setting('aep.project_id',true),'')
 THEN RAISE EXCEPTION 'Graph command scope mismatch' USING ERRCODE='23514'; END IF;

 -- One scoped lock orders appends, replay and the protected policy owner's changes.
 SELECT * INTO c FROM aep.task_graph_contexts
  WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id AND run_id=NEW.run_id
  FOR UPDATE;
 IF NOT FOUND OR c.principal_id IS DISTINCT FROM nullif(current_setting('aep.principal_id',true),'')
 THEN RAISE EXCEPTION 'Protected graph context unavailable' USING ERRCODE='23514'; END IF;
 NEW.principal_id := c.principal_id;
 SELECT * INTO prior FROM aep.task_graph_revisions
  WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id
    AND run_id=NEW.run_id AND operation_id=NEW.operation_id;
 IF FOUND THEN
  IF prior.request_bytes IS DISTINCT FROM NEW.request_bytes
  THEN RAISE EXCEPTION 'Graph command identity conflicts' USING ERRCODE='23514'; END IF;
  RETURN NULL; -- exact historical replay; never a runtime authorization
 END IF;
 IF c.closed OR c.last_revision!=(r->>'expected_revision')::integer
    OR encode(sha256(c.original_policy_bytes),'hex')!=r->>'original_policy_digest'
    OR encode(sha256(c.current_policy_bytes),'hex')!=r->>'current_policy_digest'
 THEN RAISE EXCEPTION 'Graph predecessor is stale or closed' USING ERRCODE='23514'; END IF;
 original_policy := aep.task_graph_policy(c.original_policy_bytes);
 current_policy := aep.task_graph_policy(c.current_policy_bytes);
 SELECT jsonb_object_agg(key,least(value::bigint,(current_policy->>key)::bigint)) INTO limits
  FROM jsonb_each_text(original_policy);
 IF c.last_revision >= (limits->>'max_graph_revisions_per_run')::integer
 THEN RAISE EXCEPTION 'Lifetime graph revision limit exceeded' USING ERRCODE='23514'; END IF;
 IF c.last_revision>0 THEN
  SELECT lifetime_graph INTO graph FROM aep.task_graph_revisions
   WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id
     AND run_id=NEW.run_id AND revision=c.last_revision;
  IF NOT FOUND THEN RAISE EXCEPTION 'Graph history unavailable' USING ERRCODE='23514'; END IF;
 END IF;

 edges := 0;
 FOR t IN SELECT value FROM jsonb_array_elements(r->'tasks') LOOP
  IF jsonb_typeof(t) IS DISTINCT FROM 'object'
     OR t - ARRAY['task_id','group_id','assignment_digest','dependencies'] != '{}'
     OR jsonb_typeof(t->'dependencies') IS DISTINCT FROM 'array'
  THEN RAISE EXCEPTION 'Invalid graph task fields' USING ERRCODE='23514'; END IF;
  FOREACH k IN ARRAY ARRAY['task_id','group_id','assignment_digest'] LOOP
   IF jsonb_typeof(t->k) IS DISTINCT FROM 'string' OR length(t->>k) NOT BETWEEN 1 AND 512
   THEN RAISE EXCEPTION 'Invalid graph task identity' USING ERRCODE='23514'; END IF;
  END LOOP;
  IF (t->>'assignment_digest') !~ '^[a-f0-9]{64}$' OR jsonb_array_length(t->'dependencies')>1000
     OR EXISTS (SELECT 1 FROM jsonb_array_elements(t->'dependencies') d
       WHERE jsonb_typeof(d) IS DISTINCT FROM 'string' OR length(d#>>'{}') NOT BETWEEN 1 AND 512)
  THEN RAISE EXCEPTION 'Invalid graph dependency identity' USING ERRCODE='23514'; END IF;
  SELECT count(DISTINCT value) INTO n FROM jsonb_array_elements(t->'dependencies');
  IF n!=jsonb_array_length(t->'dependencies')
  THEN RAISE EXCEPTION 'Duplicate graph dependency' USING ERRCODE='23514'; END IF;
  edges := edges+n;
  IF edges>40000 THEN RAISE EXCEPTION 'Graph edge limit exceeded' USING ERRCODE='23514'; END IF;
 END LOOP;
 SELECT jsonb_object_agg(value->>'task_id',value) INTO proposed FROM jsonb_array_elements(r->'tasks');
 SELECT count(*) INTO n FROM jsonb_object_keys(proposed);
 IF n!=jsonb_array_length(r->'tasks')
 THEN RAISE EXCEPTION 'Duplicate graph task' USING ERRCODE='23514'; END IF;
 IF EXISTS (SELECT 1 FROM jsonb_each(proposed) p WHERE graph ? p.key AND graph->p.key IS DISTINCT FROM p.value)
 THEN RAISE EXCEPTION 'Lifetime task identity is immutable' USING ERRCODE='23514'; END IF;
 graph := graph || proposed;
 SELECT count(*),count(DISTINCT value->>'group_id'),sum(jsonb_array_length(value->'dependencies'))
  INTO tasks,groups,edges FROM jsonb_each(graph);
 IF tasks>(limits->>'max_tasks_per_run')::integer OR groups>(limits->>'max_groups_per_run')::integer
    OR edges>(limits->>'max_dependency_edges_per_run')::integer OR octet_length(graph::text)>16777216
    OR EXISTS (SELECT 1 FROM jsonb_each(graph) GROUP BY value->>'group_id' HAVING count(*)>100)
 THEN RAISE EXCEPTION 'Lifetime graph bound exceeded' USING ERRCODE='23514'; END IF;
 IF EXISTS (SELECT 1 FROM jsonb_each(graph) t, jsonb_array_elements_text(t.value->'dependencies') d
             WHERE NOT graph ? d.value)
 THEN RAISE EXCEPTION 'Unknown graph dependency' USING ERRCODE='23514'; END IF;

 -- Iterative Kahn layers: bounded by 32 rounds, with explicit cross-group edges.
 -- No path expansion or recursion; each round examines at most 40,000 edges.
 remaining := graph;
 WHILE remaining!='{}' LOOP
  SELECT array_agg(key) INTO ready FROM jsonb_each(remaining) t
    WHERE NOT EXISTS (SELECT 1 FROM jsonb_array_elements_text(t.value->'dependencies') d
                      WHERE NOT done ? d.value);
  depth := depth+1;
  IF ready IS NULL OR depth>(limits->>'max_dependency_depth')::integer
  THEN RAISE EXCEPTION 'Graph cycle or depth limit exceeded' USING ERRCODE='23514'; END IF;
  SELECT done || jsonb_object_agg(value,true) INTO done FROM unnest(ready) value;
  remaining := remaining-ready;
 END LOOP;
 NEW.revision := c.last_revision+1;
 NEW.request_digest := encode(sha256(NEW.request_bytes),'hex');
 NEW.lifetime_graph := graph;
 NEW.receipt := jsonb_build_object('run_id',NEW.run_id,'operation_id',NEW.operation_id,
  'revision',NEW.revision,'request_digest',NEW.request_digest,'task_count',tasks,
  'group_count',groups,'edge_count',edges,'dependency_depth',depth,'qualified_for_runtime',false);
 UPDATE aep.task_graph_contexts SET last_revision=NEW.revision
  WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id AND run_id=NEW.run_id;
 RETURN NEW;
END $$;
CREATE TRIGGER graph_append BEFORE INSERT ON aep.task_graph_revisions
 FOR EACH ROW EXECUTE FUNCTION aep.task_graph_append();
"""
