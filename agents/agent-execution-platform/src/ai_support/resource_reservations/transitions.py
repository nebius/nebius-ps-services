"""Fixed PostgreSQL transitions; runtime cannot supply SQL or counter deltas."""

TRANSITIONS = """
CREATE FUNCTION aep.resource_immutable() RETURNS trigger LANGUAGE plpgsql
SET search_path=pg_catalog,pg_temp AS $$ BEGIN
 IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Resource history cannot be deleted'; END IF;
 IF TG_TABLE_NAME='resource_pools' OR TG_TABLE_NAME='resource_tenant_allocations' THEN
  IF (to_jsonb(NEW)-ARRAY['charged','partitioned']) IS DISTINCT FROM (to_jsonb(OLD)-ARRAY['charged','partitioned'])
  THEN RAISE EXCEPTION 'Physical allocation is immutable'; END IF;
 ELSIF TG_TABLE_NAME='resource_project_allocations' THEN
  IF (to_jsonb(NEW)-'charged') IS DISTINCT FROM (to_jsonb(OLD)-'charged')
  THEN RAISE EXCEPTION 'Project allocation is immutable'; END IF;
 ELSE RAISE EXCEPTION 'Resource evidence is immutable'; END IF;
 RETURN NEW;
END $$;

CREATE FUNCTION aep.resource_partition() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,pg_temp AS $$ BEGIN
 IF NEW.charged!=0 THEN RAISE EXCEPTION 'Allocation must start empty'; END IF;
 IF TG_TABLE_NAME='resource_pools' THEN
  IF NEW.partitioned!=0 THEN RAISE EXCEPTION 'Pool must start empty'; END IF;
 ELSIF TG_TABLE_NAME='resource_tenant_allocations' THEN
  IF NEW.partitioned!=0 THEN RAISE EXCEPTION 'Tenant allocation must start empty'; END IF;
  UPDATE aep.resource_pools SET partitioned=partitioned+NEW.ceiling WHERE pool_id=NEW.pool_id;
  IF NOT FOUND THEN RAISE EXCEPTION 'Physical pool unavailable'; END IF;
 ELSE
  UPDATE aep.resource_tenant_allocations SET partitioned=partitioned+NEW.ceiling
    WHERE pool_id=NEW.pool_id AND tenant_id=NEW.tenant_id;
  IF NOT FOUND THEN RAISE EXCEPTION 'Tenant allocation unavailable'; END IF;
 END IF;
 RETURN NEW;
END $$;

CREATE FUNCTION aep.resource_snapshot(t text,p text,o text) RETURNS jsonb LANGUAGE sql
SET search_path=pg_catalog,pg_temp AS $$
 SELECT jsonb_agg(jsonb_build_object('reservation_id',reservation_id,'record',record,
   'reserved',reserved,'consumed',consumed,'uncertain',uncertain,'children',allocated_children,'state',state)
   ORDER BY reservation_id)
 FROM aep.resource_reservations WHERE tenant_id=t AND application_project_id=p AND operation_id=o
$$;

CREATE FUNCTION aep.resource_vector_guard() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,pg_temp AS $$ DECLARE evidence aep.resource_release_evidence; BEGIN
 IF TG_OP='INSERT' THEN
  NEW.request:=convert_from(NEW.request_bytes,'UTF8')::jsonb;
  NEW.request_digest:=encode(sha256(NEW.request_bytes),'hex');
  IF NEW.release_evidence_id IS NOT NULL OR NEW.request->>'operation_id' IS DISTINCT FROM NEW.operation_id
    OR jsonb_typeof(NEW.request->'reservations') IS DISTINCT FROM 'array'
    OR jsonb_array_length(NEW.request->'reservations') NOT BETWEEN 1 AND 64
  THEN RAISE EXCEPTION 'Invalid initial reservation vector'; END IF;
  RETURN NEW;
 END IF;
 IF (to_jsonb(NEW)-'release_evidence_id') IS DISTINCT FROM (to_jsonb(OLD)-'release_evidence_id')
   OR (OLD.release_evidence_id IS NOT NULL AND NEW.release_evidence_id IS DISTINCT FROM OLD.release_evidence_id)
 THEN RAISE EXCEPTION 'Reservation vector is immutable'; END IF;
 IF NEW.release_evidence_id IS NOT DISTINCT FROM OLD.release_evidence_id THEN RETURN NEW; END IF;
 SELECT * INTO evidence FROM aep.resource_release_evidence WHERE evidence_id=NEW.release_evidence_id;
 IF NOT FOUND OR (evidence.tenant_id,evidence.application_project_id,evidence.operation_id,evidence.request_digest)
   IS DISTINCT FROM (NEW.tenant_id,NEW.application_project_id,NEW.operation_id,NEW.request_digest)
   OR evidence.snapshot IS DISTINCT FROM aep.resource_snapshot(NEW.tenant_id,NEW.application_project_id,NEW.operation_id)
   OR evidence.snapshot IS NULL
   OR EXISTS (SELECT 1 FROM aep.resource_reservations WHERE tenant_id=NEW.tenant_id
      AND application_project_id=NEW.application_project_id AND operation_id=NEW.operation_id
      AND (allocated_children!=0 OR state='released'))
 THEN RAISE EXCEPTION 'Exact quiescence evidence required'; END IF;
 RETURN NEW;
END $$;

CREATE FUNCTION aep.resource_reservation_guard() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,pg_temp AS $$
DECLARE parent aep.resource_reservations; pool aep.resource_pools; vector aep.resource_vectors;
        policy text; receipt text;
BEGIN
 IF TG_OP='INSERT' THEN
  SELECT * INTO vector FROM aep.resource_vectors WHERE tenant_id=NEW.tenant_id
    AND application_project_id=NEW.application_project_id AND operation_id=NEW.operation_id;
  IF NOT FOUND OR vector.release_evidence_id IS NOT NULL
    OR NOT EXISTS (SELECT 1 FROM jsonb_array_elements(vector.request->'reservations') i
        WHERE i=jsonb_build_object('pool_id',NEW.pool_id,'record',NEW.record))
  THEN RAISE EXCEPTION 'Reservation does not belong to vector'; END IF;
  IF (NEW.record-ARRAY['reservation_id','parent_reservation_id','resource_class','reserved','resource_scope','scope_binding_id'])
    IS DISTINCT FROM ((vector.request->'reservations'->0->'record')-ARRAY['reservation_id','parent_reservation_id','resource_class','reserved','resource_scope','scope_binding_id'])
    OR NEW.record#>>'{binding,principal_id}' IS DISTINCT FROM nullif(current_setting('aep.principal_id',true),'')
  THEN RAISE EXCEPTION 'Mixed reservation vector binding'; END IF;
  SELECT * INTO pool FROM aep.resource_pools WHERE pool_id=NEW.pool_id;
  IF NOT FOUND OR pool.resource_class IS DISTINCT FROM NEW.record->>'resource_class'
    OR NEW.record->>'reservation_id' IS DISTINCT FROM NEW.reservation_id
    OR (NEW.record->>'reserved')::bigint IS DISTINCT FROM NEW.reserved
    OR NEW.record->>'state' IS DISTINCT FROM 'reserved'
    OR NEW.record->'consumed' IS DISTINCT FROM '0'::jsonb OR NEW.record->'uncertain' IS DISTINCT FROM '0'::jsonb
    OR NEW.record->'release_reason' IS DISTINCT FROM 'null'::jsonb OR NEW.record->'release_receipt_id' IS DISTINCT FROM 'null'::jsonb
    OR NEW.record#>>'{binding,tenant_id}' IS DISTINCT FROM NEW.tenant_id
    OR NEW.record#>>'{binding,application_project_id}' IS DISTINCT FROM NEW.application_project_id
    OR NEW.record->>'run_id' IS NULL OR NEW.record->>'run_id' IS DISTINCT FROM NEW.record#>>'{binding,run_id}'
    OR NEW.record->>'parent_reservation_id' IS DISTINCT FROM coalesce(NEW.parent_id,NEW.allocation_parent_id)
    OR NEW.state!='reserved' OR NEW.consumed!=0 OR NEW.uncertain!=0 OR NEW.allocated_children!=0
    OR NEW.release_reason IS NOT NULL OR NEW.release_receipt_id IS NOT NULL
  THEN RAISE EXCEPTION 'Invalid initial physical reservation'; END IF;
  SELECT policy_digest INTO policy FROM aep.resource_project_allocations WHERE pool_id=NEW.pool_id
    AND tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id;
  IF NOT FOUND OR NEW.record->>'policy_digest' IS DISTINCT FROM policy
  THEN RAISE EXCEPTION 'Allocation policy mismatch'; END IF;
  IF NEW.parent_id IS NOT NULL THEN
   SELECT * INTO parent FROM aep.resource_reservations WHERE reservation_id=NEW.parent_id
      AND tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id FOR UPDATE;
   IF NOT FOUND OR parent.pool_id!=NEW.pool_id OR parent.state NOT IN ('reserved','active')
     OR ((parent.record->'binding')-'task_id') IS DISTINCT FROM ((NEW.record->'binding')-'task_id')
     OR (parent.record->'lease_epoch',parent.record->'resource_generation',parent.record->'policy_digest',parent.record->'profile_id')
       IS DISTINCT FROM (NEW.record->'lease_epoch',NEW.record->'resource_generation',NEW.record->'policy_digest',NEW.record->'profile_id')
   THEN RAISE EXCEPTION 'Reservation parent lineage mismatch'; END IF;
  END IF;
 ELSE
  IF (to_jsonb(NEW)-ARRAY['consumed','uncertain','allocated_children','state','release_reason','release_receipt_id'])
    IS DISTINCT FROM (to_jsonb(OLD)-ARRAY['consumed','uncertain','allocated_children','state','release_reason','release_receipt_id'])
    OR (OLD.state='released' AND NEW IS DISTINCT FROM OLD)
  THEN RAISE EXCEPTION 'Reservation identity is immutable'; END IF;
  IF NEW.state='released' AND OLD.state!='released' THEN
   SELECT release_evidence_id INTO receipt FROM aep.resource_vectors WHERE tenant_id=NEW.tenant_id
      AND application_project_id=NEW.application_project_id AND operation_id=NEW.operation_id;
   IF receipt IS NULL OR NEW.release_receipt_id IS DISTINCT FROM receipt
   THEN RAISE EXCEPTION 'Release requires vector evidence'; END IF;
  ELSE
   IF NEW.consumed<OLD.consumed OR NEW.uncertain<OLD.uncertain
      OR (OLD.state='active' AND NEW.state='reserved')
      OR (OLD.state='draining' AND NEW.state NOT IN ('draining','unknown'))
      OR (OLD.state='unknown' AND NEW.state!='unknown')
   THEN RAISE EXCEPTION 'Occupied or unknown capacity is retained'; END IF;
  END IF;
 END IF;
 RETURN NEW;
END $$;

CREATE FUNCTION aep.resource_account() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,pg_temp AS $$ DECLARE delta bigint; BEGIN
 delta:=CASE WHEN TG_OP='INSERT' THEN NEW.reserved
   WHEN OLD.state!='released' AND NEW.state='released' THEN -NEW.reserved ELSE 0 END;
 IF delta=0 THEN RETURN NEW; END IF;
 IF NEW.parent_id IS NOT NULL THEN
  UPDATE aep.resource_reservations SET allocated_children=allocated_children+delta
    WHERE reservation_id=NEW.parent_id AND tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id;
  IF NOT FOUND THEN RAISE EXCEPTION 'Parent reservation unavailable'; END IF;
 ELSE
  UPDATE aep.resource_pools SET charged=charged+delta WHERE pool_id=NEW.pool_id;
  IF NOT FOUND THEN RAISE EXCEPTION 'Physical accounting pool unavailable'; END IF;
  UPDATE aep.resource_tenant_allocations SET charged=charged+delta WHERE pool_id=NEW.pool_id AND tenant_id=NEW.tenant_id;
  IF NOT FOUND THEN RAISE EXCEPTION 'Tenant accounting unavailable'; END IF;
  UPDATE aep.resource_project_allocations SET charged=charged+delta WHERE pool_id=NEW.pool_id
    AND tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id;
  IF NOT FOUND THEN RAISE EXCEPTION 'Project accounting unavailable'; END IF;
 END IF;
 RETURN NEW;
END $$;

CREATE FUNCTION aep.resource_vector_effects() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,pg_temp AS $$ DECLARE kind text; payload jsonb; why text; BEGIN
 IF TG_OP='INSERT' THEN kind:='reserved';
 ELSIF NEW.release_evidence_id IS NOT DISTINCT FROM OLD.release_evidence_id THEN RETURN NEW;
 ELSE
  kind:='released';
  SELECT reason INTO why FROM aep.resource_release_evidence WHERE evidence_id=NEW.release_evidence_id;
  UPDATE aep.resource_reservations SET consumed=0,uncertain=0,state='released',release_reason=why,release_receipt_id=NEW.release_evidence_id
    WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id AND operation_id=NEW.operation_id;
 END IF;
 payload:=jsonb_build_object('request_digest',NEW.request_digest,'release_evidence_id',NEW.release_evidence_id);
 INSERT INTO aep.resource_journal VALUES(NEW.tenant_id,NEW.application_project_id,NEW.operation_id,kind,payload);
 INSERT INTO aep.resource_outbox VALUES(NEW.tenant_id,NEW.application_project_id,NEW.operation_id,kind,payload);
 RETURN NEW;
END $$;

CREATE FUNCTION aep.resource_vector_complete() RETURNS trigger LANGUAGE plpgsql
SET search_path=pg_catalog,pg_temp AS $$ DECLARE expected jsonb; actual jsonb; BEGIN
 IF nullif(current_setting('aep.tenant_id',true),'') IS DISTINCT FROM NEW.tenant_id
   OR nullif(current_setting('aep.project_id',true),'') IS DISTINCT FROM NEW.application_project_id
 THEN RAISE EXCEPTION 'Reservation commit scope changed'; END IF;
 SELECT request->'reservations' INTO expected FROM aep.resource_vectors WHERE tenant_id=NEW.tenant_id
    AND application_project_id=NEW.application_project_id AND operation_id=NEW.operation_id;
 SELECT jsonb_agg(jsonb_build_object('pool_id',pool_id,'record',record) ORDER BY pool_id) INTO actual
    FROM aep.resource_reservations WHERE tenant_id=NEW.tenant_id
    AND application_project_id=NEW.application_project_id AND operation_id=NEW.operation_id;
 IF expected IS NULL OR expected IS DISTINCT FROM actual THEN RAISE EXCEPTION 'Incomplete reservation vector'; END IF;
 RETURN NULL;
END $$;

REVOKE ALL ON FUNCTION aep.resource_immutable(),aep.resource_partition(),aep.resource_snapshot(text,text,text),
 aep.resource_vector_guard(),aep.resource_reservation_guard(),aep.resource_account(),aep.resource_vector_effects(),
 aep.resource_vector_complete() FROM PUBLIC;

CREATE TRIGGER immutable BEFORE UPDATE OR DELETE ON aep.resource_pools FOR EACH ROW EXECUTE FUNCTION aep.resource_immutable();
CREATE TRIGGER immutable BEFORE UPDATE OR DELETE ON aep.resource_tenant_allocations FOR EACH ROW EXECUTE FUNCTION aep.resource_immutable();
CREATE TRIGGER immutable BEFORE UPDATE OR DELETE ON aep.resource_project_allocations FOR EACH ROW EXECUTE FUNCTION aep.resource_immutable();
CREATE TRIGGER immutable BEFORE UPDATE OR DELETE ON aep.resource_release_evidence FOR EACH ROW EXECUTE FUNCTION aep.resource_immutable();
CREATE TRIGGER immutable BEFORE UPDATE OR DELETE ON aep.resource_journal FOR EACH ROW EXECUTE FUNCTION aep.resource_immutable();
CREATE TRIGGER immutable BEFORE UPDATE OR DELETE ON aep.resource_outbox FOR EACH ROW EXECUTE FUNCTION aep.resource_immutable();
CREATE TRIGGER immutable BEFORE DELETE ON aep.resource_vectors FOR EACH ROW EXECUTE FUNCTION aep.resource_immutable();
CREATE TRIGGER immutable BEFORE DELETE ON aep.resource_reservations FOR EACH ROW EXECUTE FUNCTION aep.resource_immutable();
CREATE TRIGGER partition BEFORE INSERT ON aep.resource_pools FOR EACH ROW EXECUTE FUNCTION aep.resource_partition();
CREATE TRIGGER partition BEFORE INSERT ON aep.resource_tenant_allocations FOR EACH ROW EXECUTE FUNCTION aep.resource_partition();
CREATE TRIGGER partition BEFORE INSERT ON aep.resource_project_allocations FOR EACH ROW EXECUTE FUNCTION aep.resource_partition();
CREATE TRIGGER guard BEFORE INSERT OR UPDATE ON aep.resource_vectors FOR EACH ROW EXECUTE FUNCTION aep.resource_vector_guard();
CREATE TRIGGER guard BEFORE INSERT OR UPDATE ON aep.resource_reservations FOR EACH ROW EXECUTE FUNCTION aep.resource_reservation_guard();
CREATE TRIGGER account AFTER INSERT OR UPDATE ON aep.resource_reservations FOR EACH ROW EXECUTE FUNCTION aep.resource_account();
CREATE TRIGGER effects AFTER INSERT OR UPDATE ON aep.resource_vectors FOR EACH ROW EXECUTE FUNCTION aep.resource_vector_effects();
CREATE CONSTRAINT TRIGGER complete AFTER INSERT OR UPDATE ON aep.resource_vectors DEFERRABLE INITIALLY DEFERRED
 FOR EACH ROW EXECUTE FUNCTION aep.resource_vector_complete();
CREATE CONSTRAINT TRIGGER complete AFTER INSERT OR UPDATE ON aep.resource_reservations DEFERRABLE INITIALLY DEFERRED
 FOR EACH ROW EXECUTE FUNCTION aep.resource_vector_complete();
"""
