"""Forward M54: inert installation revisions, validation custody and references."""

from psycopg import sql

TABLES = (
    "extension_scope_heads",
    "extension_installation_heads",
    "extension_installation_revisions",
    "extension_installation_references",
    "extension_validation_claims",
    "extension_validation_observations",
)


FUNCTION_SQL = {
    "extension_installation_guard": """
CREATE FUNCTION aep.extension_installation_guard() RETURNS trigger LANGUAGE plpgsql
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
           WHEN 'validated' THEN r->>'state' IN ('disabled','removed')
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
       OR r->>'state' NOT IN ('uploaded','validating','validated','validation_failed','policy_denied','deployment_failed','disabled','removed')
       OR r->'bundle_digest' IS DISTINCT FROM 'null'::jsonb OR r->'evidence_ids' IS DISTINCT FROM '[]'::jsonb
       OR (NEW.revision=1 AND r->>'state'!='uploaded')
    THEN RAISE EXCEPTION 'Invalid inert installation revision'; END IF;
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
    "extension_reference_derive": """
CREATE FUNCTION aep.extension_reference_derive() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog AS $$ BEGIN
  UPDATE aep.extension_uploads u SET referenced=EXISTS(
    SELECT 1 FROM aep.extension_installation_references r WHERE r.tenant_id=NEW.tenant_id
    AND r.artifact_id=NEW.artifact_id AND NOT r.released)
  WHERE u.tenant_id=NEW.tenant_id AND u.artifact_id=NEW.artifact_id
    AND u.application_project_id IS NOT DISTINCT FROM NEW.application_project_id;
  IF NOT FOUND THEN RAISE EXCEPTION 'Reference upload is unavailable'; END IF;
  RETURN NEW;
END $$
""",
    "extension_reference_consistency": """
CREATE FUNCTION aep.extension_reference_consistency() RETURNS trigger LANGUAGE plpgsql
SET search_path=pg_catalog AS $$ DECLARE held boolean; actual boolean; BEGIN
  SELECT referenced INTO actual FROM aep.extension_uploads WHERE tenant_id=NEW.tenant_id AND artifact_id=NEW.artifact_id;
  SELECT EXISTS(SELECT 1 FROM aep.extension_installation_references WHERE tenant_id=NEW.tenant_id AND artifact_id=NEW.artifact_id AND NOT released) INTO held;
  IF actual IS DISTINCT FROM held THEN RAISE EXCEPTION 'Extension reference mismatch'; END IF;
  RETURN NULL;
END $$
""",
    "extension_installation_consistency": """
CREATE FUNCTION aep.extension_installation_consistency() RETURNS trigger LANGUAGE plpgsql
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
  RETURN NULL;
END $$
""",
}


def migrate_extension_installations(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=54").format(ledger)
    ).fetchone():
        return
    # No installed consumer existed before M54. Unknown retained references are
    # not silently cleared or adopted by a forward migration.
    connection.execute("ALTER TABLE aep.extension_uploads NO FORCE ROW LEVEL SECURITY")
    unknown_references = connection.execute(
        "SELECT 1 FROM aep.extension_uploads WHERE referenced LIMIT 1"
    ).fetchone()
    connection.execute("ALTER TABLE aep.extension_uploads FORCE ROW LEVEL SECURITY")
    if unknown_references:
        raise ValueError("extension_existing_reference_unresolved")
    prefix = (
        "tenant_id text NOT NULL REFERENCES aep.tenants(tenant_id), application_project_id text, "
    )
    definitions = {
        "extension_scope_heads": "scope_key text GENERATED ALWAYS AS (coalesce(application_project_id,'')) STORED, "
        "revision bigint NOT NULL DEFAULT 0 CHECK(revision BETWEEN 0 AND 9007199254740991), "
        "PRIMARY KEY(tenant_id,scope_key)",
        "extension_installation_heads": "installation_id text NOT NULL, artifact_id text NOT NULL, artifact_version text NOT NULL, "
        "manifest_bytes bytea NOT NULL CHECK(octet_length(manifest_bytes) BETWEEN 1 AND 1048576), "
        "manifest_digest text NOT NULL CHECK(manifest_digest ~ '^[a-f0-9]{64}$'), "
        "carrier_digest text NOT NULL CHECK(carrier_digest ~ '^[a-f0-9]{64}$'), "
        "principal_id text NOT NULL, created_at timestamptz NOT NULL, "
        "revision bigint NOT NULL CHECK(revision BETWEEN 1 AND 9007199254740991), "
        "page_key bytea NOT NULL, PRIMARY KEY(tenant_id,installation_id), "
        "UNIQUE(tenant_id,page_key), "
        "FOREIGN KEY(tenant_id,artifact_id) REFERENCES aep.extension_uploads(tenant_id,artifact_id), "
        "FOREIGN KEY(tenant_id,principal_id) REFERENCES aep.principals(tenant_id,principal_id)",
        "extension_installation_revisions": "installation_id text NOT NULL, revision bigint NOT NULL CHECK(revision BETWEEN 1 AND 9007199254740991), "
        "record jsonb NOT NULL CHECK(jsonb_typeof(record)='object'), "
        "PRIMARY KEY(tenant_id,installation_id,revision), "
        "FOREIGN KEY(tenant_id,installation_id) REFERENCES aep.extension_installation_heads(tenant_id,installation_id)",
        "extension_installation_references": "installation_id text NOT NULL, artifact_id text NOT NULL, artifact_version text NOT NULL, "
        "released boolean NOT NULL DEFAULT false, PRIMARY KEY(tenant_id,installation_id), "
        "FOREIGN KEY(tenant_id,installation_id) REFERENCES aep.extension_installation_heads(tenant_id,installation_id), "
        "FOREIGN KEY(tenant_id,artifact_id) REFERENCES aep.extension_uploads(tenant_id,artifact_id)",
        "extension_validation_claims": "worker text NOT NULL, installation_id text NOT NULL, revision bigint NOT NULL, "
        "artifact_id text NOT NULL, artifact_version text NOT NULL, manifest_digest text NOT NULL, "
        "principal_id text NOT NULL, created_at timestamptz NOT NULL, deadline timestamptz NOT NULL, "
        "PRIMARY KEY(tenant_id,worker), UNIQUE(tenant_id,installation_id,revision), "
        "FOREIGN KEY(tenant_id,installation_id,revision) REFERENCES aep.extension_installation_revisions(tenant_id,installation_id,revision), "
        "FOREIGN KEY(tenant_id,worker) REFERENCES aep.extension_upload_attempts(tenant_id,worker), "
        "CHECK(deadline>created_at AND deadline<=created_at+interval '600 seconds')",
        "extension_validation_observations": "worker text NOT NULL, observed_at timestamptz NOT NULL, state text NOT NULL "
        "CHECK(state IN ('validated','validation_failed','policy_denied','deployment_failed')), "
        "code text NOT NULL CHECK(code IN ('instruction_only_structure','extension_invalid_package',"
        "'extension_secret','extension_permission_denied','extension_custody_unavailable')), "
        "summary jsonb, PRIMARY KEY(tenant_id,worker), "
        "FOREIGN KEY(tenant_id,worker) REFERENCES aep.extension_validation_claims(tenant_id,worker), "
        "CHECK((state='validated')=(summary IS NOT NULL))",
    }
    policy = (
        "tenant_id=nullif(current_setting('aep.tenant_id',true),'') AND "
        "application_project_id IS NOT DISTINCT FROM nullif(current_setting('aep.project_id',true),'')"
    )
    updates = {
        "extension_scope_heads": "revision",
        "extension_installation_heads": "revision",
        "extension_installation_references": "released",
        "extension_validation_claims": "worker",
    }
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
        if name in updates:
            connection.execute(
                sql.SQL("GRANT UPDATE({}) ON {} TO {}").format(
                    sql.Identifier(updates[name]), table, sql.Identifier(runtime)
                )
            )

    connection.execute(
        "ALTER TABLE aep.extension_upload_attempts DROP CONSTRAINT extension_upload_attempts_purpose_check"
    )
    connection.execute(
        "ALTER TABLE aep.extension_upload_attempts ADD CONSTRAINT extension_upload_attempts_purpose_check "
        "CHECK(purpose IN ('upload','retry','collect','validate'))"
    )
    connection.execute(
        sql.SQL("REVOKE UPDATE ON aep.extension_uploads FROM {}").format(sql.Identifier(runtime))
    )
    connection.execute(
        sql.SQL(
            "GRANT UPDATE(intent,version,receipt,put_state,writer_settled,gc_state,charged) "
            "ON aep.extension_uploads TO {}"
        ).format(sql.Identifier(runtime))
    )

    connection.execute(FUNCTION_SQL["extension_installation_guard"])
    connection.execute("REVOKE ALL ON FUNCTION aep.extension_installation_guard() FROM PUBLIC")
    for name in TABLES:
        connection.execute(
            sql.SQL(
                "CREATE TRIGGER installation_guard BEFORE INSERT OR UPDATE ON {} "
                "FOR EACH ROW EXECUTE FUNCTION aep.extension_installation_guard()"
            ).format(sql.Identifier("aep", name))
        )

    connection.execute(FUNCTION_SQL["extension_reference_derive"])
    connection.execute("REVOKE ALL ON FUNCTION aep.extension_reference_derive() FROM PUBLIC")
    connection.execute(
        "CREATE TRIGGER reference_derive AFTER INSERT OR UPDATE ON aep.extension_installation_references "
        "FOR EACH ROW EXECUTE FUNCTION aep.extension_reference_derive()"
    )
    connection.execute(FUNCTION_SQL["extension_reference_consistency"])
    connection.execute("REVOKE ALL ON FUNCTION aep.extension_reference_consistency() FROM PUBLIC")
    for name in ("extension_uploads", "extension_installation_references"):
        connection.execute(
            sql.SQL(
                "CREATE CONSTRAINT TRIGGER reference_consistency AFTER INSERT OR UPDATE ON {} "
                "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION aep.extension_reference_consistency()"
            ).format(sql.Identifier("aep", name))
        )
    connection.execute(FUNCTION_SQL["extension_installation_consistency"])
    connection.execute(
        "REVOKE ALL ON FUNCTION aep.extension_installation_consistency() FROM PUBLIC"
    )
    for name in TABLES:
        if name == "extension_scope_heads":
            continue
        connection.execute(
            sql.SQL(
                "CREATE CONSTRAINT TRIGGER installation_consistency AFTER INSERT OR UPDATE ON {} "
                "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION aep.extension_installation_consistency()"
            ).format(sql.Identifier("aep", name))
        )
    connection.execute(sql.SQL("INSERT INTO {} (version) VALUES (54)").format(ledger))
