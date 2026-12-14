"""Forward M55: immutable, retained-carrier instruction qualification."""

from psycopg import sql

TABLES = ("extension_qualification_claims", "extension_qualification_observations")

FUNCTION_SQL = {
    "extension_installation_guard": """
CREATE OR REPLACE FUNCTION aep.extension_installation_guard() RETURNS trigger LANGUAGE plpgsql
SET search_path=pg_catalog AS $$
DECLARE h record; u record; c record; a record; r jsonb; old_r jsonb; n bigint;
BEGIN
  IF TG_OP='UPDATE' THEN
    IF TG_TABLE_NAME='extension_scope_heads' THEN
      IF (to_jsonb(NEW)-ARRAY['revision','scope_key']) IS DISTINCT FROM (to_jsonb(OLD)-ARRAY['revision','scope_key'])
         OR NEW.revision!=OLD.revision+1 THEN RAISE EXCEPTION 'Invalid extension scope transition'; END IF;
    ELSIF TG_TABLE_NAME='extension_installation_heads' THEN
      IF (to_jsonb(NEW)-'revision') IS DISTINCT FROM (to_jsonb(OLD)-'revision')
         OR NEW.revision!=OLD.revision+1 THEN RAISE EXCEPTION 'Immutable installation identity'; END IF;
      SELECT record INTO r FROM aep.extension_installation_revisions
        WHERE tenant_id=NEW.tenant_id AND installation_id=NEW.installation_id AND revision=NEW.revision;
      SELECT record INTO old_r FROM aep.extension_installation_revisions
        WHERE tenant_id=OLD.tenant_id AND installation_id=OLD.installation_id AND revision=OLD.revision;
      IF r IS NULL OR old_r IS NULL
         OR jsonb_typeof(r->'state') IS DISTINCT FROM 'string'
         OR jsonb_typeof(old_r->'state') IS DISTINCT FROM 'string'
         OR NOT (CASE old_r->>'state'
           WHEN 'uploaded' THEN r->>'state' IN ('validating','disabled','removed')
           WHEN 'validating' THEN r->>'state' IN ('validated','validation_failed','policy_denied','deployment_failed')
           WHEN 'validated' THEN r->>'state' IN ('testing','disabled','removed')
           WHEN 'testing' THEN r->>'state' IN ('ready_to_activate','validation_failed','policy_denied','deployment_failed')
           WHEN 'ready_to_activate' THEN r->>'state' IN ('disabled','removed')
           WHEN 'validation_failed' THEN r->>'state' IN ('validating','disabled','removed')
           WHEN 'policy_denied' THEN r->>'state' IN ('validating','disabled','removed')
           WHEN 'deployment_failed' THEN r->>'state' IN ('validating','disabled','removed')
           WHEN 'disabled' THEN r->>'state'='removed'
           ELSE false END)
      THEN RAISE EXCEPTION 'Invalid installation transition'; END IF;
      IF old_r->>'state'='validating' AND NOT EXISTS (
        SELECT 1 FROM aep.extension_validation_claims claim_row JOIN aep.extension_validation_observations o USING(tenant_id,worker)
        WHERE claim_row.tenant_id=NEW.tenant_id AND claim_row.installation_id=NEW.installation_id
          AND claim_row.revision=OLD.revision AND o.state=r->>'state')
      THEN RAISE EXCEPTION 'Missing validation observation'; END IF;
      IF old_r->>'state'='testing' AND NOT EXISTS (
        SELECT 1 FROM aep.extension_qualification_claims qc JOIN aep.extension_qualification_observations qo USING(tenant_id,worker)
        WHERE qc.tenant_id=NEW.tenant_id AND qc.application_project_id IS NOT DISTINCT FROM NEW.application_project_id
          AND qo.application_project_id IS NOT DISTINCT FROM NEW.application_project_id
          AND qc.installation_id=NEW.installation_id AND qc.revision=OLD.revision
          AND qo.state=r->>'state' AND qo.code=r->>'reason_code')
      THEN RAISE EXCEPTION 'Missing qualification observation'; END IF;
    ELSIF TG_TABLE_NAME='extension_installation_references' THEN
      IF (to_jsonb(NEW)-'released') IS DISTINCT FROM (to_jsonb(OLD)-'released') OR OLD.released OR NOT NEW.released
      THEN RAISE EXCEPTION 'Immutable installation reference'; END IF;
      IF EXISTS(SELECT 1 FROM aep.extension_upload_attempts WHERE tenant_id=NEW.tenant_id AND artifact_id=NEW.artifact_id AND NOT released)
      THEN RAISE EXCEPTION 'Extension reader is not quiet'; END IF;
      SELECT v.record INTO r FROM aep.extension_installation_heads hd JOIN aep.extension_installation_revisions v
        USING(tenant_id,installation_id,revision) WHERE hd.tenant_id=NEW.tenant_id AND hd.installation_id=NEW.installation_id;
      IF r->>'state' IS DISTINCT FROM 'removed' THEN RAISE EXCEPTION 'Reference requires removal tombstone'; END IF;
    ELSE
      IF NEW IS DISTINCT FROM OLD THEN RAISE EXCEPTION 'Immutable extension record'; END IF;
    END IF;
    RETURN NEW;
  END IF;
  IF TG_TABLE_NAME='extension_scope_heads' THEN
    IF NEW.revision!=0 THEN RAISE EXCEPTION 'Invalid initial extension scope'; END IF;
    RETURN NEW;
  END IF;
  IF TG_TABLE_NAME='extension_installation_heads' THEN
    SELECT * INTO u FROM aep.extension_uploads WHERE tenant_id=NEW.tenant_id AND artifact_id=NEW.artifact_id FOR UPDATE;
    IF NOT FOUND OR u.application_project_id IS DISTINCT FROM NEW.application_project_id
       OR u.version IS DISTINCT FROM NEW.artifact_version OR u.intent->>'sha256' IS DISTINCT FROM NEW.carrier_digest
       OR u.receipt IS NULL OR NOT u.charged OR u.gc_state!='retained' OR u.expires_at<=clock_timestamp()
       OR NEW.revision!=1 OR NEW.page_key IS DISTINCT FROM convert_to(NEW.installation_id,'UTF8')
    THEN RAISE EXCEPTION 'Invalid installation upload binding'; END IF;
    RETURN NEW;
  END IF;
  IF TG_TABLE_NAME='extension_validation_observations' THEN
    SELECT * INTO c FROM aep.extension_validation_claims WHERE tenant_id=NEW.tenant_id AND worker=NEW.worker;
    IF NOT FOUND OR c.application_project_id IS DISTINCT FROM NEW.application_project_id
    THEN RAISE EXCEPTION 'Invalid validation observation scope'; END IF;
    IF NEW.state='validated' AND (
      NEW.code!='instruction_only_structure' OR jsonb_typeof(NEW.summary)!='object'
      OR NEW.summary->>'manifest_digest' IS DISTINCT FROM c.manifest_digest
      OR NEW.summary->>'scope' IS DISTINCT FROM 'instruction-only-upload-structure'
      OR NEW.summary->'qualified_for_runtime' IS DISTINCT FROM 'false'::jsonb)
    THEN RAISE EXCEPTION 'Invalid structural observation'; END IF;
    RETURN NEW;
  END IF;
  SELECT * INTO h FROM aep.extension_installation_heads WHERE tenant_id=NEW.tenant_id AND installation_id=NEW.installation_id;
  IF NOT FOUND OR h.application_project_id IS DISTINCT FROM NEW.application_project_id
  THEN RAISE EXCEPTION 'Invalid installation parent scope'; END IF;
  IF TG_TABLE_NAME='extension_installation_revisions' THEN
    r:=NEW.record;
    IF NEW.revision NOT IN (h.revision,h.revision+1)
       OR r->>'tenant_id' IS DISTINCT FROM NEW.tenant_id OR r->>'application_project_id' IS DISTINCT FROM NEW.application_project_id
       OR r->>'installation_id' IS DISTINCT FROM NEW.installation_id OR (r->>'revision')::bigint IS DISTINCT FROM NEW.revision
       OR jsonb_typeof(r->'state') IS DISTINCT FROM 'string'
       OR r->>'state' NOT IN ('uploaded','validating','validated','validation_failed','policy_denied','deployment_failed','disabled','removed','testing','ready_to_activate')
       OR (NEW.revision=1 AND r->>'state'!='uploaded')
    THEN RAISE EXCEPTION 'Invalid installation revision'; END IF;
    IF jsonb_typeof(r->'policy_revision') IS DISTINCT FROM 'number' OR r->'policy_revision'!='1'::jsonb
       OR jsonb_typeof(r->'evidence_ids') IS DISTINCT FROM 'array'
       OR NOT (r ? 'bundle_digest')
    THEN RAISE EXCEPTION 'Invalid installation result fields'; END IF;
    IF NEW.revision>1 THEN
      SELECT record INTO old_r FROM aep.extension_installation_revisions
        WHERE tenant_id=NEW.tenant_id AND installation_id=NEW.installation_id AND revision=NEW.revision-1;
      IF old_r IS NULL OR
        (r-ARRAY['revision','scope_revision','state','package_digest','bundle_digest','evidence_ids','reason_code','updated_at','component_ids'])
        IS DISTINCT FROM
        (old_r-ARRAY['revision','scope_revision','state','package_digest','bundle_digest','evidence_ids','reason_code','updated_at','component_ids'])
      THEN RAISE EXCEPTION 'Immutable installation declaration'; END IF;
    END IF;
    IF NEW.revision=1 THEN
      IF r->'package_digest' IS DISTINCT FROM 'null'::jsonb OR r->'component_ids' IS DISTINCT FROM '[]'::jsonb
      THEN RAISE EXCEPTION 'Unvalidated initial installation identity'; END IF;
    ELSIF r->>'state'='validated' THEN
      IF old_r->>'state' IS DISTINCT FROM 'validating'
         OR r->>'package_digest' IS DISTINCT FROM h.manifest_digest
         OR r->'component_ids' IS DISTINCT FROM (
           SELECT jsonb_agg(component->'skill_id' ORDER BY (component->>'skill_id') COLLATE "C")
           FROM jsonb_array_elements(convert_from(h.manifest_bytes,'UTF8')::jsonb->'components') component)
         OR NOT EXISTS(
           SELECT 1 FROM aep.extension_validation_claims vc JOIN aep.extension_validation_observations vo USING(tenant_id,worker)
           WHERE vc.tenant_id=NEW.tenant_id AND vc.application_project_id IS NOT DISTINCT FROM NEW.application_project_id
             AND vo.application_project_id IS NOT DISTINCT FROM NEW.application_project_id
             AND vc.installation_id=NEW.installation_id AND vc.revision=NEW.revision-1
             AND vc.manifest_digest=h.manifest_digest AND vo.state='validated'
             AND vo.code='instruction_only_structure' AND vo.summary->>'manifest_digest'=h.manifest_digest)
      THEN RAISE EXCEPTION 'Unowned validated installation identity'; END IF;
    ELSIF r->'package_digest' IS DISTINCT FROM old_r->'package_digest'
       OR r->'component_ids' IS DISTINCT FROM old_r->'component_ids' THEN
      RAISE EXCEPTION 'Immutable validated installation identity';
    END IF;
    IF r->>'state' IN ('disabled','removed') THEN
      IF r->'bundle_digest' IS DISTINCT FROM old_r->'bundle_digest'
         OR r->'evidence_ids' IS DISTINCT FROM old_r->'evidence_ids'
      THEN RAISE EXCEPTION 'Lifecycle changed historical qualification'; END IF;
    ELSIF r->>'state'='ready_to_activate' THEN
      IF r->>'package_digest' IS DISTINCT FROM h.manifest_digest
         OR NOT EXISTS(
           SELECT 1 FROM aep.extension_qualification_claims qc
           JOIN aep.extension_qualification_observations qo USING(tenant_id,worker)
           JOIN aep.extension_upload_attempts qa USING(tenant_id,worker)
           JOIN aep.extension_uploads qu ON qu.tenant_id=qc.tenant_id AND qu.artifact_id=qc.artifact_id
           JOIN aep.extension_installation_references qr ON qr.tenant_id=qc.tenant_id AND qr.installation_id=qc.installation_id
           WHERE qc.tenant_id=NEW.tenant_id AND qc.installation_id=NEW.installation_id AND qc.revision=NEW.revision-1
             AND qc.application_project_id IS NOT DISTINCT FROM NEW.application_project_id
             AND qo.application_project_id IS NOT DISTINCT FROM NEW.application_project_id
             AND qa.application_project_id IS NOT DISTINCT FROM NEW.application_project_id
             AND qu.application_project_id IS NOT DISTINCT FROM NEW.application_project_id
             AND qr.application_project_id IS NOT DISTINCT FROM NEW.application_project_id
             AND qo.state='ready_to_activate' AND qo.code='instruction_only_qualified'
             AND r->>'reason_code'=qo.code AND r->>'bundle_digest'=qc.carrier_digest
             AND r->'evidence_ids'=jsonb_build_array(qo.evidence_id)
             AND qc.manifest_digest=h.manifest_digest AND qc.carrier_digest=h.carrier_digest
             AND qc.artifact_id=h.artifact_id AND qc.artifact_version=h.artifact_version
             AND qc.policy_revision=1 AND qc.profile='instruction-only-v1'
             AND qa.purpose='test' AND qa.artifact_id=qc.artifact_id AND NOT qa.released
             AND qa.deadline=qc.deadline AND qa.spool IS NOT NULL
             AND qu.version=qc.artifact_version AND qu.intent->>'sha256'=qc.carrier_digest
             AND qu.intent->'size_bytes'=to_jsonb(qc.artifact_size)
             AND qu.receipt IS NOT NULL AND qu.charged AND qu.referenced AND qu.gc_state='retained'
             AND qr.artifact_id=qc.artifact_id AND qr.artifact_version=qc.artifact_version AND NOT qr.released)
      THEN RAISE EXCEPTION 'Unowned qualification success'; END IF;
      SELECT * INTO c FROM aep.extension_qualification_claims qc
        WHERE qc.tenant_id=NEW.tenant_id AND qc.application_project_id IS NOT DISTINCT FROM NEW.application_project_id
          AND qc.installation_id=NEW.installation_id AND qc.revision=NEW.revision-1;
      IF clock_timestamp()>=c.deadline THEN
        RAISE EXCEPTION 'Qualification deadline elapsed' USING ERRCODE='P5501';
      END IF;
    ELSIF r->'bundle_digest' IS DISTINCT FROM 'null'::jsonb OR r->'evidence_ids' IS DISTINCT FROM '[]'::jsonb THEN
      RAISE EXCEPTION 'Unexpected qualification result';
    END IF;
    IF r->>'state'='testing' AND (r->>'reason_code' IS DISTINCT FROM 'instruction_only_testing'
       OR r->>'package_digest' IS DISTINCT FROM h.manifest_digest)
    THEN RAISE EXCEPTION 'Invalid testing revision'; END IF;
  ELSIF TG_TABLE_NAME='extension_installation_references' THEN
    IF NEW.released OR NEW.artifact_id IS DISTINCT FROM h.artifact_id OR NEW.artifact_version IS DISTINCT FROM h.artifact_version
    THEN RAISE EXCEPTION 'Invalid installation reference'; END IF;
    SELECT count(*) INTO n FROM aep.extension_installation_references WHERE tenant_id=NEW.tenant_id AND artifact_id=NEW.artifact_id AND NOT released;
    IF n>=32 THEN RAISE EXCEPTION 'Extension reference capacity exhausted'; END IF;
  ELSIF TG_TABLE_NAME='extension_validation_claims' THEN
    SELECT * INTO a FROM aep.extension_upload_attempts WHERE tenant_id=NEW.tenant_id AND worker=NEW.worker;
    SELECT record INTO r FROM aep.extension_installation_revisions WHERE tenant_id=NEW.tenant_id AND installation_id=NEW.installation_id AND revision=NEW.revision;
    IF a.worker IS NULL OR a.application_project_id IS DISTINCT FROM NEW.application_project_id
       OR a.artifact_id IS DISTINCT FROM NEW.artifact_id OR a.purpose!='validate' OR a.released
       OR a.deadline IS DISTINCT FROM NEW.deadline OR a.created_at IS DISTINCT FROM NEW.created_at
       OR NEW.artifact_id IS DISTINCT FROM h.artifact_id OR NEW.artifact_version IS DISTINCT FROM h.artifact_version
       OR NEW.manifest_digest IS DISTINCT FROM h.manifest_digest OR NEW.revision!=h.revision
       OR r->>'state' IS DISTINCT FROM 'validating'
    THEN RAISE EXCEPTION 'Invalid validation claim'; END IF;
  END IF;
  RETURN NEW;
END $$
""",
    "extension_installation_consistency": """
CREATE OR REPLACE FUNCTION aep.extension_installation_consistency() RETURNS trigger LANGUAGE plpgsql
SET search_path=pg_catalog AS $$ DECLARE target text; h record; r jsonb; ref record; n bigint; latest bigint;
BEGIN
  IF TG_TABLE_NAME='extension_validation_observations' THEN
    SELECT installation_id INTO target FROM aep.extension_validation_claims WHERE tenant_id=NEW.tenant_id AND worker=NEW.worker;
  ELSE target:=NEW.installation_id; END IF;
  SELECT * INTO h FROM aep.extension_installation_heads WHERE tenant_id=NEW.tenant_id AND installation_id=target;
  IF NOT FOUND THEN RAISE EXCEPTION 'Missing installation head'; END IF;
  SELECT count(*),max(revision) INTO n,latest FROM aep.extension_installation_revisions WHERE tenant_id=h.tenant_id AND installation_id=target;
  SELECT record INTO r FROM aep.extension_installation_revisions WHERE tenant_id=h.tenant_id AND installation_id=target AND revision=h.revision;
  SELECT * INTO ref FROM aep.extension_installation_references WHERE tenant_id=h.tenant_id AND installation_id=target;
  IF ref.installation_id IS NULL OR n!=h.revision OR latest!=h.revision OR r IS NULL
     OR ref.released IS DISTINCT FROM (r->>'state'='removed')
     OR NOT EXISTS(SELECT 1 FROM aep.extension_scope_heads s WHERE s.tenant_id=h.tenant_id
       AND s.application_project_id IS NOT DISTINCT FROM h.application_project_id
       AND s.revision>=(r->>'scope_revision')::bigint)
  THEN RAISE EXCEPTION 'Incomplete installation transition'; END IF;
  IF r->>'state'='validating' AND NOT EXISTS(
     SELECT 1 FROM aep.extension_validation_claims vc WHERE vc.tenant_id=h.tenant_id
       AND vc.installation_id=target AND vc.revision=h.revision AND NOT EXISTS(
         SELECT 1 FROM aep.extension_validation_observations vo WHERE vo.tenant_id=vc.tenant_id AND vo.worker=vc.worker))
  THEN RAISE EXCEPTION 'Missing active validation claim'; END IF;
  IF r->>'state'='testing' AND NOT EXISTS(
     SELECT 1 FROM aep.extension_qualification_claims qc WHERE qc.tenant_id=h.tenant_id
       AND qc.application_project_id IS NOT DISTINCT FROM h.application_project_id
       AND qc.installation_id=target AND qc.revision=h.revision AND NOT EXISTS(
         SELECT 1 FROM aep.extension_qualification_observations qo WHERE qo.tenant_id=qc.tenant_id AND qo.worker=qc.worker))
  THEN RAISE EXCEPTION 'Missing active qualification claim'; END IF;
  RETURN NULL;
END $$
""",
}

FUNCTION_SQL["extension_qualification_guard"] = """
CREATE FUNCTION aep.extension_qualification_guard() RETURNS trigger LANGUAGE plpgsql
SET search_path=pg_catalog AS $$
DECLARE h record; c record; u record; a record; v record; o record; r jsonb; s jsonb;
        manifest jsonb; f jsonb; ordered text; item record; prior_path text; size_total bigint:=0;
BEGIN
  IF TG_OP='UPDATE' THEN
    IF NEW IS DISTINCT FROM OLD THEN RAISE EXCEPTION 'Immutable qualification record'; END IF;
    RETURN NEW;
  END IF;
  IF TG_TABLE_NAME='extension_qualification_claims' THEN
    SELECT * INTO h FROM aep.extension_installation_heads
      WHERE tenant_id=NEW.tenant_id AND installation_id=NEW.installation_id;
    SELECT * INTO a FROM aep.extension_upload_attempts WHERE tenant_id=NEW.tenant_id AND worker=NEW.worker;
    SELECT * INTO u FROM aep.extension_uploads WHERE tenant_id=NEW.tenant_id AND artifact_id=NEW.artifact_id;
    SELECT * INTO v FROM aep.extension_validation_claims WHERE tenant_id=NEW.tenant_id AND worker=NEW.validation_worker;
    SELECT * INTO o FROM aep.extension_validation_observations WHERE tenant_id=NEW.tenant_id AND worker=NEW.validation_worker;
    SELECT record INTO r FROM aep.extension_installation_revisions
      WHERE tenant_id=NEW.tenant_id AND installation_id=NEW.installation_id AND revision=NEW.validated_revision;
    IF h.installation_id IS NULL OR h.application_project_id IS DISTINCT FROM NEW.application_project_id
       OR h.revision IS DISTINCT FROM NEW.revision OR NEW.revision!=NEW.validated_revision+1
       OR h.artifact_id IS DISTINCT FROM NEW.artifact_id OR h.artifact_version IS DISTINCT FROM NEW.artifact_version
       OR h.manifest_digest IS DISTINCT FROM NEW.manifest_digest OR h.carrier_digest IS DISTINCT FROM NEW.carrier_digest
       OR NEW.manifest_digest IS DISTINCT FROM encode(sha256(h.manifest_bytes),'hex')
       OR NEW.principal_id IS DISTINCT FROM nullif(current_setting('aep.principal_id',true),'')
       OR a.worker IS NULL OR a.application_project_id IS DISTINCT FROM NEW.application_project_id
       OR a.artifact_id IS DISTINCT FROM NEW.artifact_id OR a.purpose IS DISTINCT FROM 'test' OR a.released
       OR a.created_at IS DISTINCT FROM NEW.created_at OR a.deadline IS DISTINCT FROM NEW.deadline
       OR NEW.created_at>clock_timestamp() OR NEW.created_at>=NEW.deadline
       OR u.artifact_id IS NULL OR u.application_project_id IS DISTINCT FROM NEW.application_project_id
       OR u.version IS DISTINCT FROM NEW.artifact_version OR u.intent->>'sha256' IS DISTINCT FROM NEW.carrier_digest
       OR jsonb_typeof(u.intent->'size_bytes') IS DISTINCT FROM 'number'
       OR (u.intent->>'size_bytes')::bigint IS DISTINCT FROM NEW.artifact_size
       OR u.receipt IS NULL OR NOT u.charged OR NOT u.referenced OR u.gc_state IS DISTINCT FROM 'retained'
       OR v.worker IS NULL OR v.application_project_id IS DISTINCT FROM NEW.application_project_id
       OR v.installation_id IS DISTINCT FROM NEW.installation_id OR v.revision!=NEW.validated_revision-1
       OR v.manifest_digest IS DISTINCT FROM NEW.manifest_digest OR v.artifact_id IS DISTINCT FROM NEW.artifact_id
       OR v.artifact_version IS DISTINCT FROM NEW.artifact_version
       OR o.worker IS NULL OR o.application_project_id IS DISTINCT FROM NEW.application_project_id
       OR o.state IS DISTINCT FROM 'validated' OR o.code IS DISTINCT FROM 'instruction_only_structure'
       OR o.summary->>'manifest_digest' IS DISTINCT FROM NEW.manifest_digest
       OR o.summary->>'carrier_digest' IS DISTINCT FROM NEW.carrier_digest
       OR r->>'state' IS DISTINCT FROM 'validated' OR r->>'package_digest' IS DISTINCT FROM NEW.manifest_digest
       OR r->'policy_revision' IS DISTINCT FROM to_jsonb(NEW.policy_revision)
       OR r->'access'->>'execution_profile_id' IS DISTINCT FROM NEW.profile
       OR NOT EXISTS(SELECT 1 FROM aep.extension_installation_references ref
         WHERE ref.tenant_id=NEW.tenant_id AND ref.application_project_id IS NOT DISTINCT FROM NEW.application_project_id
           AND ref.installation_id=NEW.installation_id AND ref.artifact_id=NEW.artifact_id
           AND ref.artifact_version=NEW.artifact_version AND NOT ref.released)
       OR NOT EXISTS(SELECT 1 FROM aep.extension_installation_revisions rev
         WHERE rev.tenant_id=NEW.tenant_id AND rev.application_project_id IS NOT DISTINCT FROM NEW.application_project_id
           AND rev.installation_id=NEW.installation_id AND rev.revision=NEW.revision
           AND rev.record->>'state'='testing')
    THEN RAISE EXCEPTION 'Invalid qualification claim'; END IF;
    RETURN NEW;
  END IF;
  SELECT * INTO c FROM aep.extension_qualification_claims WHERE tenant_id=NEW.tenant_id AND worker=NEW.worker;
  SELECT * INTO h FROM aep.extension_installation_heads WHERE tenant_id=NEW.tenant_id AND installation_id=c.installation_id;
  SELECT * INTO a FROM aep.extension_upload_attempts WHERE tenant_id=NEW.tenant_id AND worker=NEW.worker;
  SELECT * INTO u FROM aep.extension_uploads WHERE tenant_id=NEW.tenant_id AND artifact_id=c.artifact_id;
  IF c.worker IS NULL OR c.application_project_id IS DISTINCT FROM NEW.application_project_id
     OR h.installation_id IS NULL OR h.application_project_id IS DISTINCT FROM NEW.application_project_id
     OR h.revision IS DISTINCT FROM c.revision OR a.worker IS NULL
     OR a.application_project_id IS DISTINCT FROM NEW.application_project_id
     OR a.artifact_id IS DISTINCT FROM c.artifact_id OR a.purpose IS DISTINCT FROM 'test' OR a.released
     OR a.deadline IS DISTINCT FROM c.deadline OR NEW.observed_at<c.created_at OR NEW.observed_at>clock_timestamp()
     OR NOT EXISTS(SELECT 1 FROM aep.extension_installation_revisions rev
       WHERE rev.tenant_id=NEW.tenant_id AND rev.installation_id=c.installation_id AND rev.revision=c.revision
         AND rev.application_project_id IS NOT DISTINCT FROM NEW.application_project_id AND rev.record->>'state'='testing')
  THEN RAISE EXCEPTION 'Invalid qualification observation owner'; END IF;
  IF NEW.state!='ready_to_activate' THEN
    IF NEW.summary IS NOT NULL OR NEW.evidence_id IS NOT NULL OR NOT (
      (NEW.state='validation_failed' AND NEW.code IN ('extension_invalid_package','extension_secret')) OR
      (NEW.state='policy_denied' AND NEW.code='extension_permission_denied') OR
      (NEW.state='deployment_failed' AND NEW.code='extension_custody_unavailable'))
    THEN RAISE EXCEPTION 'Invalid qualification failure'; END IF;
    RETURN NEW;
  END IF;
  s:=NEW.summary;
  IF NEW.code IS DISTINCT FROM 'instruction_only_qualified' OR NEW.evidence_id IS NULL
     OR char_length(NEW.evidence_id) NOT BETWEEN 1 AND 512 OR NEW.evidence_id !~ '^[A-Za-z0-9_-]+$'
     OR a.spool IS NULL
     OR c.principal_id IS DISTINCT FROM nullif(current_setting('aep.principal_id',true),'')
     OR u.artifact_id IS NULL OR u.application_project_id IS DISTINCT FROM NEW.application_project_id
     OR u.version IS DISTINCT FROM c.artifact_version OR u.intent->>'sha256' IS DISTINCT FROM c.carrier_digest
     OR u.intent->'size_bytes' IS DISTINCT FROM to_jsonb(c.artifact_size)
     OR u.receipt IS NULL OR NOT u.charged OR NOT u.referenced OR u.gc_state IS DISTINCT FROM 'retained'
     OR NOT EXISTS(SELECT 1 FROM aep.extension_installation_references ref
       WHERE ref.tenant_id=NEW.tenant_id AND ref.application_project_id IS NOT DISTINCT FROM NEW.application_project_id
         AND ref.installation_id=c.installation_id AND ref.artifact_id=c.artifact_id
         AND ref.artifact_version=c.artifact_version AND NOT ref.released)
     OR jsonb_typeof(s) IS DISTINCT FROM 'object'
     OR s-ARRAY['manifest_digest','carrier_digest','inventory_digest','order_digest','file_count','skill_count',
       'scope','qualified_for_runtime','profile','files','skill_order'] IS DISTINCT FROM '{}'::jsonb
     OR s->>'manifest_digest' IS DISTINCT FROM c.manifest_digest
     OR s->>'carrier_digest' IS DISTINCT FROM c.carrier_digest
     OR s->>'scope' IS DISTINCT FROM 'instruction-only-content-qualification'
     OR s->'qualified_for_runtime' IS DISTINCT FROM 'false'::jsonb
     OR s->>'profile' IS DISTINCT FROM c.profile
     OR jsonb_typeof(s->'files') IS DISTINCT FROM 'array'
     OR jsonb_typeof(s->'skill_order') IS DISTINCT FROM 'array'
     OR jsonb_typeof(s->'file_count') IS DISTINCT FROM 'number'
     OR jsonb_typeof(s->'skill_count') IS DISTINCT FROM 'number'
     OR (s->>'file_count') !~ '^[1-9][0-9]{0,2}$' OR (s->>'skill_count') !~ '^[1-9][0-9]{0,2}$'
     OR octet_length(s::text)>2097152
  THEN RAISE EXCEPTION 'Invalid qualification summary'; END IF;
  IF (s->>'file_count')::integer NOT BETWEEN 1 AND 500 OR (s->>'skill_count')::integer NOT BETWEEN 1 AND 500
     OR jsonb_array_length(s->'files')!=(s->>'file_count')::integer
     OR jsonb_array_length(s->'skill_order')!=(s->>'skill_count')::integer
  THEN RAISE EXCEPTION 'Invalid qualification inventory counts'; END IF;
  FOR item IN SELECT value FROM unnest(ARRAY['manifest_digest','carrier_digest','inventory_digest','order_digest']) value LOOP
    IF jsonb_typeof(s->item.value) IS DISTINCT FROM 'string' OR (s->>item.value) !~ '^[a-f0-9]{64}$'
    THEN RAISE EXCEPTION 'Invalid qualification digest'; END IF;
  END LOOP;
  manifest:=convert_from(h.manifest_bytes,'UTF8')::jsonb;
  IF (SELECT count(*) FROM jsonb_array_elements(manifest->'components') component,
       LATERAL jsonb_array_elements(component->'files') entry)!=(s->>'file_count')::integer
     OR jsonb_array_length(manifest->'components')!=(s->>'skill_count')::integer
  THEN RAISE EXCEPTION 'Incomplete qualification inventory'; END IF;
  ordered:='[';
  FOR item IN SELECT value,ordinality FROM jsonb_array_elements(s->'files') WITH ORDINALITY LOOP
    f:=item.value;
    IF jsonb_typeof(f) IS DISTINCT FROM 'object'
       OR f-ARRAY['path','skill_id','sha256','size'] IS DISTINCT FROM '{}'::jsonb
       OR jsonb_typeof(f->'path') IS DISTINCT FROM 'string'
       OR char_length(f->>'path') NOT BETWEEN 1 AND 512 OR (f->>'path') !~ '^[A-Za-z0-9_./-]+$'
       OR jsonb_typeof(f->'skill_id') IS DISTINCT FROM 'string'
       OR jsonb_typeof(f->'sha256') IS DISTINCT FROM 'string' OR (f->>'sha256') !~ '^[a-f0-9]{64}$'
       OR jsonb_typeof(f->'size') IS DISTINCT FROM 'number' OR (f->>'size') !~ '^(0|[1-9][0-9]{0,6})$'
    THEN RAISE EXCEPTION 'Invalid qualification inventory item'; END IF;
    IF (f->>'size')::bigint>1048576 OR (prior_path IS NOT NULL AND (f->>'path') COLLATE "C"<=prior_path COLLATE "C")
       OR (SELECT count(*) FROM jsonb_array_elements(manifest->'components') component,
         LATERAL jsonb_array_elements(component->'files') entry
         WHERE component->'skill_id'=f->'skill_id' AND entry->'path'=f->'path' AND entry->'sha256'=f->'sha256')!=1
    THEN RAISE EXCEPTION 'Substituted qualification inventory'; END IF;
    prior_path:=f->>'path'; size_total:=size_total+(f->>'size')::bigint;
    IF item.ordinality>1 THEN ordered:=ordered||','; END IF;
    ordered:=ordered||'{"path":'||(f->'path')::text||',"sha256":'||(f->'sha256')::text
      ||',"size":'||(f->>'size')||',"skill_id":'||(f->'skill_id')::text||'}';
  END LOOP;
  ordered:=ordered||']';
  IF size_total>16777216 OR encode(sha256(convert_to(ordered,'UTF8')),'hex') IS DISTINCT FROM s->>'inventory_digest'
  THEN RAISE EXCEPTION 'Qualification inventory digest mismatch'; END IF;
  IF EXISTS(SELECT 1 FROM jsonb_array_elements(s->'skill_order') skill WHERE jsonb_typeof(skill)!='string')
     OR (SELECT count(DISTINCT skill) FROM jsonb_array_elements(s->'skill_order') skill)!=(s->>'skill_count')::integer
  THEN RAISE EXCEPTION 'Invalid qualification order'; END IF;
  SELECT '['||coalesce(string_agg(value::text,',' ORDER BY ordinality),'')||']' INTO ordered
    FROM jsonb_array_elements(s->'skill_order') WITH ORDINALITY;
  SELECT * INTO o FROM aep.extension_validation_observations WHERE tenant_id=NEW.tenant_id AND worker=c.validation_worker;
  IF encode(sha256(convert_to(ordered,'UTF8')),'hex') IS DISTINCT FROM s->>'order_digest'
     OR o.application_project_id IS DISTINCT FROM NEW.application_project_id OR o.state IS DISTINCT FROM 'validated'
     OR o.summary->'manifest_digest' IS DISTINCT FROM s->'manifest_digest'
     OR o.summary->'carrier_digest' IS DISTINCT FROM s->'carrier_digest'
     OR o.summary->'inventory_digest' IS DISTINCT FROM s->'inventory_digest'
     OR o.summary->'order_digest' IS DISTINCT FROM s->'order_digest'
     OR o.summary->'file_count' IS DISTINCT FROM s->'file_count'
     OR o.summary->'skill_count' IS DISTINCT FROM s->'skill_count'
  THEN RAISE EXCEPTION 'Qualification predecessor mismatch'; END IF;
  IF NEW.observed_at>=c.deadline OR clock_timestamp()>=c.deadline THEN
    RAISE EXCEPTION 'Qualification deadline elapsed' USING ERRCODE='P5501';
  END IF;
  RETURN NEW;
END $$
"""

FUNCTION_SQL["extension_qualification_consistency"] = """
CREATE FUNCTION aep.extension_qualification_consistency() RETURNS trigger LANGUAGE plpgsql
SET search_path=pg_catalog AS $$
DECLARE target text; c record; o record; r jsonb;
BEGIN
  IF TG_TABLE_NAME='extension_qualification_observations' THEN
    target:=NEW.worker;
  ELSIF TG_TABLE_NAME='extension_qualification_claims' THEN
    target:=NEW.worker;
  ELSE
    IF NEW.purpose!='test' THEN RETURN NULL; END IF;
    target:=NEW.worker;
  END IF;
  SELECT * INTO c FROM aep.extension_qualification_claims WHERE tenant_id=NEW.tenant_id AND worker=target;
  IF c.worker IS NULL OR c.application_project_id IS DISTINCT FROM NEW.application_project_id
  THEN RAISE EXCEPTION 'Missing qualification claim'; END IF;
  SELECT * INTO o FROM aep.extension_qualification_observations WHERE tenant_id=NEW.tenant_id AND worker=target;
  SELECT record INTO r FROM aep.extension_installation_revisions
    WHERE tenant_id=NEW.tenant_id AND installation_id=c.installation_id AND revision=c.revision+1;
  IF o.worker IS NULL THEN
    IF r IS NOT NULL OR EXISTS(SELECT 1 FROM aep.extension_upload_attempts
      WHERE tenant_id=NEW.tenant_id AND worker=target AND released)
    THEN RAISE EXCEPTION 'Missing qualification observation'; END IF;
  ELSIF r IS NULL OR r->>'state' IS DISTINCT FROM o.state OR r->>'reason_code' IS DISTINCT FROM o.code
     OR r->'bundle_digest' IS DISTINCT FROM (CASE WHEN o.state='ready_to_activate' THEN to_jsonb(c.carrier_digest) ELSE 'null'::jsonb END)
     OR r->'evidence_ids' IS DISTINCT FROM (CASE WHEN o.state='ready_to_activate' THEN jsonb_build_array(o.evidence_id) ELSE '[]'::jsonb END)
  THEN RAISE EXCEPTION 'Incomplete qualification settlement'; END IF;
  RETURN NULL;
END $$
"""


def migrate_extension_qualification(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=55").format(ledger)
    ).fetchone():
        return
    prefix = (
        "tenant_id text NOT NULL REFERENCES aep.tenants(tenant_id), application_project_id text, "
    )
    definitions = {
        "extension_qualification_claims": "worker text NOT NULL, installation_id text NOT NULL, revision bigint NOT NULL, "
        "validated_revision bigint NOT NULL, validation_worker text NOT NULL, "
        "artifact_id text NOT NULL, artifact_version text NOT NULL, "
        "artifact_size bigint NOT NULL CHECK(artifact_size BETWEEN 1 AND 8388608), "
        "carrier_digest text NOT NULL CHECK(carrier_digest ~ '^[a-f0-9]{64}$'), "
        "manifest_digest text NOT NULL CHECK(manifest_digest ~ '^[a-f0-9]{64}$'), "
        "principal_id text NOT NULL, policy_revision bigint NOT NULL CHECK(policy_revision=1), "
        "profile text NOT NULL CHECK(profile='instruction-only-v1'), "
        "created_at timestamptz NOT NULL, deadline timestamptz NOT NULL, "
        "PRIMARY KEY(tenant_id,worker), UNIQUE(tenant_id,installation_id,revision), "
        "FOREIGN KEY(tenant_id,installation_id,revision) REFERENCES aep.extension_installation_revisions(tenant_id,installation_id,revision), "
        "FOREIGN KEY(tenant_id,worker) REFERENCES aep.extension_upload_attempts(tenant_id,worker), "
        "FOREIGN KEY(tenant_id,validation_worker) REFERENCES aep.extension_validation_claims(tenant_id,worker), "
        "FOREIGN KEY(tenant_id,principal_id) REFERENCES aep.principals(tenant_id,principal_id), "
        "CHECK(validated_revision BETWEEN 1 AND 9007199254740989 AND revision=validated_revision+1), "
        "CHECK(deadline>created_at AND deadline<=created_at+interval '300 seconds')",
        "extension_qualification_observations": "worker text NOT NULL, observed_at timestamptz NOT NULL, state text NOT NULL "
        "CHECK(state IN ('ready_to_activate','validation_failed','policy_denied','deployment_failed')), "
        "code text NOT NULL CHECK(code IN ('instruction_only_qualified','extension_invalid_package',"
        "'extension_secret','extension_permission_denied','extension_custody_unavailable')), "
        "summary jsonb, evidence_id text, PRIMARY KEY(tenant_id,worker), UNIQUE(tenant_id,evidence_id), "
        "FOREIGN KEY(tenant_id,worker) REFERENCES aep.extension_qualification_claims(tenant_id,worker), "
        "CHECK((state='ready_to_activate')=(summary IS NOT NULL)), "
        "CHECK((state='ready_to_activate')=(evidence_id IS NOT NULL))",
    }
    policy = (
        "tenant_id=nullif(current_setting('aep.tenant_id',true),'') AND "
        "application_project_id IS NOT DISTINCT FROM nullif(current_setting('aep.project_id',true),'')"
    )
    for name, definition in definitions.items():
        table = sql.Identifier("aep", name)
        connection.execute(
            sql.SQL(
                "CREATE TABLE {} ({}, FOREIGN KEY(tenant_id,application_project_id) "
                "REFERENCES aep.access_projects(tenant_id,application_project_id))"
            ).format(table, sql.SQL(prefix + definition))
        )
        connection.execute(sql.SQL("ALTER TABLE {} ENABLE ROW LEVEL SECURITY").format(table))
        connection.execute(sql.SQL("ALTER TABLE {} FORCE ROW LEVEL SECURITY").format(table))
        connection.execute(
            sql.SQL("CREATE POLICY owned ON {} USING ({}) WITH CHECK ({})").format(
                table, sql.SQL(policy), sql.SQL(policy)
            )
        )
        connection.execute(
            sql.SQL("GRANT SELECT,INSERT ON {} TO {}").format(table, sql.Identifier(runtime))
        )
        if name == "extension_qualification_claims":
            connection.execute(
                sql.SQL("GRANT UPDATE(worker) ON {} TO {}").format(table, sql.Identifier(runtime))
            )
    connection.execute(
        "ALTER TABLE aep.extension_upload_attempts DROP CONSTRAINT extension_upload_attempts_purpose_check"
    )
    connection.execute(
        "ALTER TABLE aep.extension_upload_attempts ADD CONSTRAINT extension_upload_attempts_purpose_check "
        "CHECK(purpose IN ('upload','retry','collect','validate','test'))"
    )
    for name, statement in FUNCTION_SQL.items():
        connection.execute(statement)
        connection.execute(
            sql.SQL("REVOKE ALL ON FUNCTION {}() FROM PUBLIC").format(sql.Identifier("aep", name))
        )
    for name in TABLES:
        connection.execute(
            sql.SQL(
                "CREATE TRIGGER qualification_guard BEFORE INSERT OR UPDATE ON {} "
                "FOR EACH ROW EXECUTE FUNCTION aep.extension_qualification_guard()"
            ).format(sql.Identifier("aep", name))
        )
    for name in (*TABLES, "extension_upload_attempts"):
        connection.execute(
            sql.SQL(
                "CREATE CONSTRAINT TRIGGER qualification_consistency AFTER INSERT OR UPDATE ON {} "
                "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION aep.extension_qualification_consistency()"
            ).format(sql.Identifier("aep", name))
        )
    connection.execute(sql.SQL("INSERT INTO {} (version) VALUES (55)").format(ledger))
