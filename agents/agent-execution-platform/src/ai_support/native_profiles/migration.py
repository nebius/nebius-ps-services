"""Migration 24: immutable native-profile revisions and scoped draft heads."""

from psycopg import sql


def migrate_native_profiles(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=24").format(ledger)
    ).fetchone():
        return
    scope = "tenant_id text NOT NULL, application_project_id text NOT NULL, profile_id text NOT NULL, environment_id text NOT NULL, "
    connection.execute(
        "CREATE TABLE aep.native_profile_revisions ("
        + scope
        + "revision bigint NOT NULL CHECK (revision BETWEEN 1 AND 9007199254740991), "
        "configuration_bytes bytea NOT NULL CHECK (octet_length(configuration_bytes) BETWEEN 1 AND 1048576), "
        "configuration_digest text NOT NULL CHECK (configuration_digest=encode(sha256(configuration_bytes),'hex')), "
        "connection_id text, record jsonb NOT NULL, "
        "PRIMARY KEY (tenant_id,application_project_id,profile_id,revision), "
        "UNIQUE (tenant_id,application_project_id,profile_id,environment_id,revision), "
        "FOREIGN KEY (tenant_id,application_project_id) REFERENCES aep.access_projects(tenant_id,application_project_id), "
        "FOREIGN KEY (tenant_id,application_project_id,connection_id) REFERENCES aep.credential_connections(tenant_id,application_project_id,connection_id))"
    )
    connection.execute(
        "CREATE TABLE aep.native_profile_heads ("
        + scope
        + "revision bigint NOT NULL CHECK (revision BETWEEN 1 AND 9007199254740991), "
        "page_key bytea NOT NULL CHECK (page_key=sha256(convert_to(profile_id,'UTF8'))), "
        "PRIMARY KEY (tenant_id,application_project_id,profile_id), "
        "FOREIGN KEY (tenant_id,application_project_id,profile_id,environment_id,revision) REFERENCES "
        "aep.native_profile_revisions(tenant_id,application_project_id,profile_id,environment_id,revision))"
    )
    connection.execute("""
        CREATE FUNCTION aep.check_native_profile_revision() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,aep AS $$
        DECLARE proposal jsonb; expected jsonb; binding jsonb; previous aep.native_profile_heads%ROWTYPE;
        BEGIN
          IF TG_OP <> 'INSERT' THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Native profile history is immutable';
          END IF;
          proposal := convert_from(NEW.configuration_bytes,'UTF8')::jsonb;
          IF jsonb_typeof(proposal) IS DISTINCT FROM 'object'
            OR NOT (proposal ?& ARRAY['target','transport','authentication_profile_id','connection_id',
              'endpoint_policy','resource_allowlist','operations','max_concurrency','deadline_seconds','environment_id'])
            OR proposal - ARRAY['target','transport','authentication_profile_id','connection_id',
              'endpoint_policy','resource_allowlist','operations','max_concurrency','deadline_seconds','environment_id'] <> '{}'::jsonb
            OR proposal->>'environment_id' IS DISTINCT FROM NEW.environment_id
            OR proposal->>'connection_id' IS DISTINCT FROM NEW.connection_id THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Invalid native profile configuration';
          END IF;
          SELECT * INTO previous FROM aep.native_profile_heads
            WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id
              AND profile_id=NEW.profile_id FOR UPDATE;
          IF (FOUND AND (NEW.revision<>previous.revision+1 OR NEW.environment_id<>previous.environment_id))
            OR (NOT FOUND AND NEW.revision<>1) THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Invalid native profile successor';
          END IF;
          IF NEW.connection_id IS NOT NULL THEN
            SELECT record INTO binding FROM aep.credential_connections
              WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id
                AND connection_id=NEW.connection_id;
            IF NOT FOUND OR binding->>'tenant_id' IS DISTINCT FROM NEW.tenant_id
              OR binding->>'application_project_id' IS DISTINCT FROM NEW.application_project_id
              OR binding->>'environment_id' IS DISTINCT FROM NEW.environment_id
              OR binding->>'owner_scope' IS DISTINCT FROM 'project'
              OR binding->>'state' IS DISTINCT FROM 'reserved'
              OR binding->>'integration_profile_id' IS DISTINCT FROM NEW.profile_id
              OR binding->'target' IS DISTINCT FROM proposal->'target'
              OR binding->>'authentication_profile_id' IS DISTINCT FROM proposal->>'authentication_profile_id'
              OR binding->>'destination_binding_id' IS DISTINCT FROM proposal#>>'{endpoint_policy,destination_binding_id}'
              OR (binding->>'auth_profile'='ssh_key' AND
                  (proposal->>'transport' IS DISTINCT FROM 'ssh' OR
                   coalesce(jsonb_array_length(proposal#>'{endpoint_policy,ssh_host_key_fingerprints}'),0)=0)) THEN
              RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Invalid native profile connection';
            END IF;
          END IF;
          expected := proposal || jsonb_build_object('tenant_id',NEW.tenant_id,
            'application_project_id',NEW.application_project_id,'profile_id',NEW.profile_id,
            'revision',NEW.revision,'configuration_digest',NEW.configuration_digest,
            'state','draft','qualification_evidence_ref',NULL,'configuration_review_evidence_ref',NULL);
          IF NEW.record IS DISTINCT FROM expected THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Invalid native profile projection';
          END IF;
          RETURN NEW;
        END $$
    """)
    connection.execute("""
        CREATE FUNCTION aep.check_native_profile_head() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,aep AS $$
        BEGIN
          IF (TG_OP='INSERT' AND NEW.revision<>1) OR
             (TG_OP='UPDATE' AND ((to_jsonb(NEW)-'revision') IS DISTINCT FROM (to_jsonb(OLD)-'revision')
               OR NEW.revision<>OLD.revision+1)) THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Invalid native profile head';
          END IF;
          RETURN NEW;
        END $$
    """)
    connection.execute("""
        CREATE FUNCTION aep.check_native_profile_committed_revision() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,aep AS $$
        BEGIN
          IF NOT EXISTS (SELECT 1 FROM aep.native_profile_heads
            WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id
              AND profile_id=NEW.profile_id AND environment_id=NEW.environment_id AND revision>=NEW.revision) THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Native profile revision has no committed head';
          END IF;
          RETURN NULL;
        END $$
    """)
    for name in (
        "check_native_profile_revision",
        "check_native_profile_head",
        "check_native_profile_committed_revision",
    ):
        connection.execute(
            sql.SQL("REVOKE ALL ON FUNCTION aep.{}() FROM PUBLIC").format(sql.Identifier(name))
        )
    connection.execute(
        "CREATE TRIGGER native_profile_revision_guard BEFORE INSERT OR UPDATE OR DELETE ON aep.native_profile_revisions FOR EACH ROW EXECUTE FUNCTION aep.check_native_profile_revision()"
    )
    connection.execute(
        "CREATE TRIGGER native_profile_head_guard BEFORE INSERT OR UPDATE ON aep.native_profile_heads FOR EACH ROW EXECUTE FUNCTION aep.check_native_profile_head()"
    )
    connection.execute(
        "CREATE CONSTRAINT TRIGGER native_profile_revision_committed AFTER INSERT ON aep.native_profile_revisions DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION aep.check_native_profile_committed_revision()"
    )
    predicate = sql.SQL(
        "tenant_id=nullif(current_setting('aep.tenant_id',true),'') AND application_project_id=nullif(current_setting('aep.project_id',true),'')"
    )
    for name in ("native_profile_revisions", "native_profile_heads"):
        table = sql.Identifier("aep", name)
        connection.execute(sql.SQL("ALTER TABLE {} ENABLE ROW LEVEL SECURITY").format(table))
        connection.execute(sql.SQL("ALTER TABLE {} FORCE ROW LEVEL SECURITY").format(table))
        connection.execute(
            sql.SQL("CREATE POLICY scoped ON {} USING ({}) WITH CHECK ({})").format(
                table, predicate, predicate
            )
        )
        connection.execute(
            sql.SQL("GRANT SELECT, INSERT ON {} TO {}").format(table, sql.Identifier(runtime))
        )
    connection.execute(
        sql.SQL("GRANT UPDATE(revision) ON aep.native_profile_heads TO {}").format(
            sql.Identifier(runtime)
        )
    )
    connection.execute(
        "CREATE INDEX native_profile_page ON aep.native_profile_heads(tenant_id,application_project_id,page_key)"
    )
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES (24)").format(ledger))
