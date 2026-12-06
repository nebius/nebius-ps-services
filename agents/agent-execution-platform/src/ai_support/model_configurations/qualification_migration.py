"""Migration 35: scoped probe operations and privileged immutable qualifications."""

from psycopg import sql


def migrate_model_qualifications(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=35").format(ledger)
    ).fetchone():
        return
    for version in (11, 14, 34):
        if not connection.execute(
            sql.SQL("SELECT version FROM {} WHERE version=%s").format(ledger), (version,)
        ).fetchone():
            raise ValueError("Model qualification prerequisites are absent")
    connection.execute("""
        CREATE TABLE aep.project_model_operations (
            tenant_id text NOT NULL, application_project_id text NOT NULL,
            configuration_id text NOT NULL, revision bigint NOT NULL,
            operation_id text NOT NULL UNIQUE,
            candidate_digest text NOT NULL CHECK(candidate_digest ~ '^[a-f0-9]{64}$'),
            principal_id text NOT NULL, session_hash text NOT NULL,
            environment_id text NOT NULL,
            kind text NOT NULL CHECK(kind IN ('validate','probe')),
            state text NOT NULL CHECK(state IN ('accepted','running','succeeded','failed','reconciliation_required')),
            context_bytes bytea NOT NULL CHECK(octet_length(context_bytes) BETWEEN 1 AND 262144),
            record jsonb NOT NULL CHECK(jsonb_typeof(record)='object'),
            send_claimed_at timestamptz,
            PRIMARY KEY(tenant_id,application_project_id,operation_id),
            UNIQUE(tenant_id,application_project_id,configuration_id,revision,operation_id),
            FOREIGN KEY(tenant_id,application_project_id,configuration_id,revision)
                REFERENCES aep.project_model_revisions(tenant_id,application_project_id,configuration_id,revision),
            FOREIGN KEY(tenant_id,principal_id) REFERENCES aep.principals(tenant_id,principal_id),
            CHECK(record->>'operation_id' IS NOT DISTINCT FROM operation_id),
            CHECK(record->>'tenant_id' IS NOT DISTINCT FROM tenant_id),
            CHECK(record->>'application_project_id' IS NOT DISTINCT FROM application_project_id),
            CHECK(record->>'configuration_id' IS NOT DISTINCT FROM configuration_id),
            CHECK(record->>'revision' IS NOT DISTINCT FROM revision::text),
            CHECK(record->>'candidate_digest' IS NOT DISTINCT FROM candidate_digest),
            CHECK(record->>'kind' IS NOT DISTINCT FROM kind),
            CHECK(record->>'state' IS NOT DISTINCT FROM state)
        );
        CREATE FUNCTION aep.guard_model_operation() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Immutable model operation'; END IF;
            IF (to_jsonb(NEW)-'state'-'record'-'send_claimed_at') IS DISTINCT FROM
               (to_jsonb(OLD)-'state'-'record'-'send_claimed_at') OR
               (NEW.record-'state'-'blocking_codes') IS DISTINCT FROM
               (OLD.record-'state'-'blocking_codes') THEN
                RAISE EXCEPTION 'Immutable model operation context';
            END IF;
            IF OLD.state IN ('succeeded','failed') OR
               (OLD.send_claimed_at IS NOT NULL AND NEW.send_claimed_at IS DISTINCT FROM OLD.send_claimed_at) OR
               (OLD.state='running' AND NEW.state='accepted') OR
               (OLD.state='reconciliation_required' AND NEW.state IN ('accepted','running')) OR
               (NEW.state='running' AND NEW.send_claimed_at IS NULL) THEN
                RAISE EXCEPTION 'Invalid model operation transition';
            END IF;
            RETURN NEW;
        END $$;
        CREATE TRIGGER model_operation_guard BEFORE UPDATE OR DELETE ON aep.project_model_operations
            FOR EACH ROW EXECUTE FUNCTION aep.guard_model_operation();
        CREATE TABLE aep.project_model_qualifications (
            tenant_id text NOT NULL, application_project_id text NOT NULL,
            configuration_id text NOT NULL, revision bigint NOT NULL,
            operation_id text NOT NULL UNIQUE, qualification_id text NOT NULL UNIQUE,
            deployment_id text NOT NULL, environment_id text NOT NULL,
            completion_sha256 text NOT NULL UNIQUE CHECK(completion_sha256 ~ '^[a-f0-9]{64}$'),
            qualification_bytes bytea NOT NULL CHECK(octet_length(qualification_bytes) BETWEEN 1 AND 262144),
            qualification_sha256 text NOT NULL CHECK(qualification_sha256=encode(sha256(qualification_bytes),'hex')),
            approval_bytes bytea NOT NULL CHECK(octet_length(approval_bytes) BETWEEN 1 AND 1048576),
            request_bytes bytea NOT NULL CHECK(octet_length(request_bytes) BETWEEN 1 AND 65536),
            response_bytes bytea CHECK(response_bytes IS NULL OR octet_length(response_bytes)<=1048576),
            transcript_bytes bytea NOT NULL CHECK(octet_length(transcript_bytes) BETWEEN 1 AND 65536),
            observation_bytes bytea NOT NULL CHECK(octet_length(observation_bytes) BETWEEN 1 AND 65536),
            valid_until timestamptz NOT NULL,
            PRIMARY KEY(tenant_id,application_project_id,qualification_id),
            FOREIGN KEY(tenant_id,application_project_id,configuration_id,revision,operation_id)
                REFERENCES aep.project_model_operations(tenant_id,application_project_id,configuration_id,revision,operation_id),
            CHECK(octet_length(qualification_bytes)+octet_length(approval_bytes)+octet_length(request_bytes)+coalesce(octet_length(response_bytes),0)
                  +octet_length(transcript_bytes)+octet_length(observation_bytes)<=2097152)
        );
        CREATE FUNCTION aep.guard_model_qualification() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'Immutable model qualification'; END $$;
        CREATE TRIGGER model_qualification_guard BEFORE UPDATE OR DELETE ON aep.project_model_qualifications
            FOR EACH ROW EXECUTE FUNCTION aep.guard_model_qualification();
        REVOKE ALL ON FUNCTION aep.guard_model_operation() FROM PUBLIC;
        REVOKE ALL ON FUNCTION aep.guard_model_qualification() FROM PUBLIC;
    """)
    for name in ("project_model_operations", "project_model_qualifications"):
        table = sql.Identifier("aep", name)
        connection.execute(sql.SQL("ALTER TABLE {} ENABLE ROW LEVEL SECURITY").format(table))
        connection.execute(sql.SQL("ALTER TABLE {} FORCE ROW LEVEL SECURITY").format(table))
        predicate = sql.SQL(
            "tenant_id=nullif(current_setting('aep.tenant_id',true),'') AND "
            "application_project_id=nullif(current_setting('aep.project_id',true),'')"
        )
        connection.execute(
            sql.SQL("CREATE POLICY scoped ON {} USING ({}) WITH CHECK ({})").format(
                table, predicate, predicate
            )
        )
        connection.execute(sql.SQL("REVOKE ALL ON {} FROM PUBLIC").format(table))
        connection.execute(
            sql.SQL("REVOKE ALL ON {} FROM {}").format(table, sql.Identifier(runtime))
        )
    connection.execute(
        sql.SQL("GRANT SELECT,INSERT ON aep.project_model_operations TO {}").format(
            sql.Identifier(runtime)
        )
    )
    # M11 predates positive activation. Ordinary draft callers cannot write
    # active associations or promoted credential generations.
    connection.execute(
        sql.SQL("REVOKE INSERT,UPDATE ON aep.project_model_configurations FROM {}").format(
            sql.Identifier(runtime)
        )
    )
    connection.execute(
        sql.SQL(
            "GRANT INSERT(tenant_id,application_project_id,configuration_id,environment_id,revision,state,blocking_codes,page_key), "
            "UPDATE(revision,state,blocking_codes) ON aep.project_model_configurations TO {}"
        ).format(sql.Identifier(runtime))
    )
    connection.execute(
        "ALTER TABLE aep.project_model_configurations ADD CONSTRAINT active_model_requires_revision CHECK(state<>'active' OR active_revision IS NOT NULL)"
    )
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES (35)").format(ledger))
