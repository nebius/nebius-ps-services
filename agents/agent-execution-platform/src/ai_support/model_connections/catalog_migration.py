"""Migration 52: public catalog admission and protected gateway claim ownership."""

from psycopg import sql


def migrate_model_catalog_checks(connection, ledger, runtime):
    if connection.execute(sql.SQL("SELECT 1 FROM {} WHERE version=52").format(ledger)).fetchone():
        return
    if not connection.execute(
        sql.SQL("SELECT 1 FROM {} WHERE version=51").format(ledger)
    ).fetchone():
        raise ValueError("Catalog checks require migration 51")
    connection.execute("""
        CREATE TABLE aep.model_catalog_checks (
          tenant_id text NOT NULL, application_project_id text NOT NULL,
          connection_id text NOT NULL, operation_id text NOT NULL,
          credential_operation_id text NOT NULL,
          generation bigint NOT NULL CHECK(generation BETWEEN 1 AND 9007199254740991),
          revision bigint NOT NULL CHECK(revision BETWEEN 1 AND 9007199254740991),
          principal_id text NOT NULL, request_digest text NOT NULL CHECK(request_digest ~ '^[a-f0-9]{64}$'),
          context jsonb NOT NULL CHECK(jsonb_typeof(context)='object' AND octet_length(context::text)<=32768),
          created_at timestamptz NOT NULL, expires_at timestamptz NOT NULL,
          state text NOT NULL DEFAULT 'accepted' CHECK(state IN ('accepted','held','dispatched','succeeded','failed','uncertain')),
          finished boolean NOT NULL DEFAULT false,
          record jsonb NOT NULL CHECK(jsonb_typeof(record)='object' AND octet_length(record::text)<=524288),
          PRIMARY KEY(tenant_id,application_project_id,operation_id),
          FOREIGN KEY(tenant_id,application_project_id,connection_id,revision)
            REFERENCES aep.model_connection_revisions(tenant_id,owner_key,connection_id,revision),
          FOREIGN KEY(tenant_id,application_project_id,credential_operation_id)
            REFERENCES aep.model_credentials(tenant_id,owner_key,operation_id),
          FOREIGN KEY(tenant_id,principal_id) REFERENCES aep.principals(tenant_id,principal_id),
          CHECK(expires_at>created_at AND expires_at<=created_at+interval '10 minutes'),
          CHECK(state NOT IN ('succeeded','failed') OR finished),
          CHECK(state NOT IN ('accepted','held','dispatched') OR NOT finished)
        )
    """)
    connection.execute("""
        CREATE UNIQUE INDEX model_catalog_one_sender ON aep.model_catalog_checks
          (tenant_id,application_project_id,connection_id) WHERE NOT finished
    """)
    connection.execute("""
        CREATE FUNCTION aep.guard_model_catalog_check() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
        DECLARE credential aep.model_credentials%ROWTYPE; expected jsonb;
        BEGIN
          IF TG_OP='DELETE' THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Catalog operation is retained';
          END IF;
          IF TG_OP='INSERT' THEN
            SELECT * INTO credential FROM aep.model_credentials
              WHERE tenant_id=NEW.tenant_id AND owner_key=NEW.application_project_id
                AND operation_id=NEW.credential_operation_id FOR SHARE;
            IF credential.operation_id IS NULL OR credential.status<>'staged' OR NOT credential.custody_held
              OR credential.secret_location IS NULL OR credential.connection_id<>NEW.connection_id
              OR credential.generation<>NEW.generation OR credential.candidate_revision<>NEW.revision
              OR credential.principal_id<>NEW.principal_id OR credential.eligible_until<=clock_timestamp()
              OR NEW.state<>'accepted' OR NEW.finished OR NEW.created_at>clock_timestamp()
              OR NEW.created_at<clock_timestamp()-interval '1 minute' THEN
              RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Catalog staging predecessor differs';
            END IF;
            expected=jsonb_build_object('operation_id',NEW.operation_id,'tenant_id',NEW.tenant_id,
              'application_project_id',NEW.application_project_id,'owner_scope','project',
              'connection_id',NEW.connection_id,'revision',NEW.revision,'kind','catalog_check',
              'state','accepted','blocking_codes','["provider_not_qualified"]'::jsonb,
              'created_at',NEW.record->>'created_at','catalog_source_operation_id',NEW.credential_operation_id,
              'staged_credential_generation',NEW.generation,'catalog_observation',NULL);
            IF NEW.record IS DISTINCT FROM expected OR (NEW.record->>'created_at')::timestamptz IS DISTINCT FROM NEW.created_at THEN
              RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Catalog admission record differs';
            END IF;
          ELSE
            IF OLD.finished OR
              (to_jsonb(NEW)-'state'-'finished'-'record') IS DISTINCT FROM (to_jsonb(OLD)-'state'-'finished'-'record') OR
              NOT ((OLD.state='accepted' AND NEW.state IN ('held','failed')) OR
                   (OLD.state='held' AND NEW.state IN ('dispatched','failed')) OR
                   (OLD.state='dispatched' AND NEW.state IN ('succeeded','failed','uncertain'))) THEN
              RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Catalog transition rejected';
            END IF;
          END IF;
          RETURN NEW;
        END $$
    """)
    connection.execute("REVOKE ALL ON FUNCTION aep.guard_model_catalog_check() FROM PUBLIC")
    connection.execute("""
        CREATE TRIGGER guard_model_catalog_check BEFORE INSERT OR UPDATE OR DELETE
          ON aep.model_catalog_checks FOR EACH ROW EXECUTE FUNCTION aep.guard_model_catalog_check()
    """)
    connection.execute("""
        CREATE TABLE aep.model_catalog_claims (
          tenant_id text NOT NULL, application_project_id text NOT NULL, operation_id text NOT NULL,
          claim_id text NOT NULL UNIQUE, gateway_registration_id text NOT NULL,
          designation_revision bigint NOT NULL, boot_epoch bigint NOT NULL, boot_id text NOT NULL,
          record jsonb NOT NULL CHECK(jsonb_typeof(record)='object' AND octet_length(record::text)<=32768),
          claimed_at timestamptz NOT NULL, dispatched_at timestamptz, finished_at timestamptz,
          completion jsonb CHECK(completion IS NULL OR (jsonb_typeof(completion)='object' AND octet_length(completion::text)<=524288)),
          PRIMARY KEY(tenant_id,application_project_id,operation_id),
          FOREIGN KEY(tenant_id,application_project_id,operation_id)
            REFERENCES aep.model_catalog_checks(tenant_id,application_project_id,operation_id)
        )
    """)
    connection.execute("""
        CREATE FUNCTION aep.guard_model_catalog_claim() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
        BEGIN
          IF TG_OP='DELETE' OR OLD.finished_at IS NOT NULL OR
            (to_jsonb(NEW)-'dispatched_at'-'finished_at'-'completion') IS DISTINCT FROM
            (to_jsonb(OLD)-'dispatched_at'-'finished_at'-'completion') OR
            (OLD.dispatched_at IS NOT NULL AND NEW.dispatched_at IS DISTINCT FROM OLD.dispatched_at) OR
            (NEW.finished_at IS NULL) IS DISTINCT FROM (NEW.completion IS NULL) OR
            (NEW.dispatched_at IS NULL AND NEW.finished_at IS NULL) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Catalog claim is immutable';
          END IF;
          RETURN NEW;
        END $$
    """)
    connection.execute("REVOKE ALL ON FUNCTION aep.guard_model_catalog_claim() FROM PUBLIC")
    connection.execute("""
        CREATE TRIGGER guard_model_catalog_claim BEFORE UPDATE OR DELETE
          ON aep.model_catalog_claims FOR EACH ROW EXECUTE FUNCTION aep.guard_model_catalog_claim()
    """)
    predicate = (
        "tenant_id=nullif(current_setting('aep.tenant_id',true),'') AND "
        "application_project_id=nullif(current_setting('aep.project_id',true),'')"
    )
    for name in ("model_catalog_checks", "model_catalog_claims"):
        table = sql.Identifier("aep", name)
        connection.execute(sql.SQL("ALTER TABLE {} ENABLE ROW LEVEL SECURITY").format(table))
        connection.execute(sql.SQL("ALTER TABLE {} FORCE ROW LEVEL SECURITY").format(table))
        connection.execute(
            sql.SQL("CREATE POLICY scoped ON {} USING ({}) WITH CHECK ({})").format(
                table, sql.SQL(predicate), sql.SQL(predicate)
            )
        )
    connection.execute(
        sql.SQL("GRANT SELECT ON aep.model_catalog_checks TO {}").format(sql.Identifier(runtime))
    )
    connection.execute(
        sql.SQL(
            "GRANT INSERT (tenant_id,application_project_id,connection_id,operation_id,credential_operation_id,generation,revision,principal_id,request_digest,context,created_at,expires_at,record) ON aep.model_catalog_checks TO {}"
        ).format(sql.Identifier(runtime))
    )
    # No runtime UPDATE, claim-table access, function execution or deletion.
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES (52)").format(ledger))
