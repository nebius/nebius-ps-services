"""Migration 22: one immutable, scoped connection reservation row."""

from psycopg import sql


def migrate_connection_reservations(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=22").format(ledger)
    ).fetchone():
        return
    connection.execute(
        "CREATE TABLE aep.credential_connections ("
        "tenant_id text NOT NULL, application_project_id text NOT NULL, "
        "connection_id text NOT NULL, environment_id text NOT NULL, "
        "configuration_revision bigint NOT NULL DEFAULT 1 CHECK (configuration_revision=1), "
        "request_bytes bytea NOT NULL CHECK (octet_length(request_bytes) BETWEEN 1 AND 1048576), "
        "request_sha256 bytea NOT NULL CHECK (octet_length(request_sha256)=32 AND request_sha256=sha256(request_bytes)), "
        "record jsonb NOT NULL, identity_id text, identity_generation bigint, identity_intent_digest text, "
        "page_key bytea NOT NULL CHECK (octet_length(page_key)=32 AND page_key=sha256(convert_to(connection_id,'UTF8'))), "
        "PRIMARY KEY (tenant_id,application_project_id,connection_id), "
        "FOREIGN KEY (tenant_id,application_project_id) REFERENCES aep.access_projects(tenant_id,application_project_id), "
        "FOREIGN KEY (tenant_id,application_project_id,identity_id) REFERENCES aep.integration_identities(tenant_id,application_project_id,identity_id))"
    )
    connection.execute(
        """
        CREATE FUNCTION aep.check_connection_reservation() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,aep AS $$
        DECLARE proposal jsonb; parent_record jsonb; expected jsonb;
        BEGIN
          proposal := convert_from(NEW.request_bytes,'UTF8')::jsonb;
          IF jsonb_typeof(proposal) IS DISTINCT FROM 'object'
            OR NOT (proposal ?& ARRAY['environment_id','target','integration_profile_id',
              'identity_id','authentication_profile_id','auth_profile','destination_binding_id',
              'application_project_id','smtp_profile'])
            OR proposal - ARRAY['environment_id','target','integration_profile_id',
              'identity_id','authentication_profile_id','auth_profile','destination_binding_id',
              'application_project_id','smtp_profile'] <> '{}'::jsonb
            OR proposal->>'application_project_id' IS DISTINCT FROM NEW.application_project_id
            OR proposal->>'environment_id' IS DISTINCT FROM NEW.environment_id
            OR proposal->>'identity_id' IS DISTINCT FROM NEW.identity_id THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Invalid connection reservation';
          END IF;
          IF proposal->>'auth_profile' = 'none' THEN
            IF NEW.identity_id IS NOT NULL OR NEW.identity_generation IS NOT NULL
              OR NEW.identity_intent_digest IS NOT NULL THEN
              RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Invalid anonymous reservation';
            END IF;
          ELSE
            SELECT record INTO parent_record FROM aep.integration_identities
              WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id
                AND identity_id=NEW.identity_id AND environment_id=NEW.environment_id;
            IF NOT FOUND OR NEW.identity_generation IS NULL OR NEW.identity_intent_digest IS NULL
              OR parent_record->'generation' IS DISTINCT FROM to_jsonb(NEW.identity_generation)
              OR parent_record->>'intent_digest' IS DISTINCT FROM NEW.identity_intent_digest THEN
              RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Invalid connection identity binding';
            END IF;
          END IF;
          expected := proposal || jsonb_build_object(
            'connection_id',NEW.connection_id,'tenant_id',NEW.tenant_id,'owner_scope','project',
            'approved_configuration_digest',NULL,'generation',1,'authorization_generation',1,
            'credential_generation',NULL,'credential_ref',NULL,'state','reserved',
            'granted_scopes','[]'::jsonb,'verified_subject',NULL,'verified_provider_tenant',NULL,
            'expires_at',NULL,'last_verified_at',NULL,'refresh_supported',false,
            'upstream_revocation','not_requested',
            'blocking_codes','["configuration_review_required"]'::jsonb,
            'workload_identity_binding_id',NULL);
          IF NEW.record IS DISTINCT FROM expected THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Invalid reserved connection projection';
          END IF;
          RETURN NEW;
        END $$
        """
    )
    connection.execute("REVOKE ALL ON FUNCTION aep.check_connection_reservation() FROM PUBLIC")
    connection.execute(
        "CREATE TRIGGER connection_reservation_insert BEFORE INSERT ON aep.credential_connections "
        "FOR EACH ROW EXECUTE FUNCTION aep.check_connection_reservation()"
    )
    connection.execute("ALTER TABLE aep.credential_connections ENABLE ROW LEVEL SECURITY")
    connection.execute("ALTER TABLE aep.credential_connections FORCE ROW LEVEL SECURITY")
    predicate = sql.SQL(
        "tenant_id=nullif(current_setting('aep.tenant_id',true),'') AND "
        "application_project_id=nullif(current_setting('aep.project_id',true),'')"
    )
    connection.execute(
        sql.SQL(
            "CREATE POLICY scoped ON aep.credential_connections USING ({}) WITH CHECK ({})"
        ).format(predicate, predicate)
    )
    connection.execute(
        sql.SQL("GRANT SELECT, INSERT ON aep.credential_connections TO {}").format(
            sql.Identifier(runtime)
        )
    )
    connection.execute(
        "CREATE INDEX credential_connections_page ON aep.credential_connections (tenant_id,application_project_id,environment_id,page_key)"
    )
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES (22)").format(ledger))
