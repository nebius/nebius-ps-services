"""Migration 14: model staging journal with retained custody and immutable receipts."""

from psycopg import sql


def migrate_model_credentials(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=14").format(ledger)
    ).fetchone():
        return
    if not connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=13").format(ledger)
    ).fetchone():
        raise ValueError("Workspace migration 13 must precede model credential staging")
    connection.execute(
        "CREATE TABLE aep.model_credentials ("
        "tenant_id text NOT NULL, application_project_id text, "
        "owner_key text GENERATED ALWAYS AS (coalesce(application_project_id,'')) STORED, "
        "connection_id text NOT NULL, operation_id text NOT NULL, "
        "generation bigint NOT NULL CHECK (generation BETWEEN 1 AND 9007199254740991), "
        "candidate_revision bigint NOT NULL, principal_id text NOT NULL, retry_key text NOT NULL, "
        "status text NOT NULL CHECK (status IN ('accepted','uncertain','staged','failed')), "
        "context jsonb NOT NULL CHECK (jsonb_typeof(context)='object'), "
        "secret_mac text NOT NULL CHECK (secret_mac ~ '^[a-f0-9]{64}$'), "
        "secret_location jsonb, custody_held boolean NOT NULL DEFAULT true, "
        "release_reason text CHECK (release_reason IN ('no_send','no_create')), "
        "created_at timestamptz NOT NULL, eligible_until timestamptz NOT NULL, "
        "terminal_receipt jsonb, "
        "PRIMARY KEY (tenant_id,owner_key,operation_id), "
        "UNIQUE (tenant_id,owner_key,connection_id,generation), "
        "UNIQUE (tenant_id,owner_key,connection_id,principal_id,retry_key), "
        "FOREIGN KEY (tenant_id,owner_key,connection_id,candidate_revision) REFERENCES "
        "aep.model_connection_revisions(tenant_id,owner_key,connection_id,revision), "
        "FOREIGN KEY (tenant_id,principal_id) REFERENCES aep.principals(tenant_id,principal_id), "
        "CHECK (application_project_id IS NULL OR length(application_project_id)>0), "
        "CHECK (eligible_until>created_at), "
        "CHECK ((status IN ('staged','failed'))=(terminal_receipt IS NOT NULL)), "
        "CHECK (status<>'staged' OR (secret_location IS NOT NULL AND custody_held)), "
        "CHECK (custody_held=(release_reason IS NULL)), "
        "CHECK (custody_held OR (status='failed' AND secret_location IS NULL)))"
    )
    connection.execute(
        "CREATE UNIQUE INDEX model_one_retained_credential ON "
        "aep.model_credentials(tenant_id,owner_key,connection_id) WHERE custody_held"
    )
    connection.execute(
        "CREATE FUNCTION aep.guard_model_credential() RETURNS trigger LANGUAGE plpgsql AS $$ "
        # Generated columns are computed after BEFORE triggers. Their source
        # application_project_id remains in the immutable comparison.
        "BEGIN IF (to_jsonb(NEW)-'owner_key'-'status'-'secret_location'-'custody_held'-'release_reason'-'terminal_receipt') "
        "IS DISTINCT FROM (to_jsonb(OLD)-'owner_key'-'status'-'secret_location'-'custody_held'-'release_reason'-'terminal_receipt') "
        "OR NOT ((OLD.status='accepted' AND NEW.status IN ('uncertain','failed')) "
        "OR (OLD.status='uncertain' AND NEW.status IN ('staged','failed'))) "
        "OR NOT OLD.custody_held OR OLD.secret_location IS NOT NULL "
        "OR (NEW.release_reason='no_send' AND OLD.status<>'accepted') "
        "OR (NEW.release_reason='no_create' AND OLD.status<>'uncertain') THEN "
        "RAISE EXCEPTION 'Invalid model credential journal transition'; END IF; RETURN NEW; END $$"
    )
    connection.execute("REVOKE ALL ON FUNCTION aep.guard_model_credential() FROM PUBLIC")
    connection.execute(
        sql.SQL("GRANT EXECUTE ON FUNCTION aep.guard_model_credential() TO {}").format(
            sql.Identifier(runtime)
        )
    )
    connection.execute(
        "CREATE TRIGGER guard_model_credential BEFORE UPDATE ON aep.model_credentials "
        "FOR EACH ROW EXECUTE FUNCTION aep.guard_model_credential()"
    )
    predicate = (
        "tenant_id=nullif(current_setting('aep.tenant_id',true),'') AND "
        "application_project_id IS NOT DISTINCT FROM nullif(current_setting('aep.project_id',true),'')"
    )
    for name in ("model_credentials", "model_credential_audit", "model_credential_outbox"):
        if name != "model_credentials":
            connection.execute(
                sql.SQL(
                    "CREATE TABLE {} (tenant_id text NOT NULL,application_project_id text,event_id text NOT NULL,"
                    "operation_id text NOT NULL,record jsonb NOT NULL,PRIMARY KEY(tenant_id,event_id),"
                    "FOREIGN KEY(tenant_id) REFERENCES aep.tenants(tenant_id))"
                ).format(sql.Identifier("aep", name))
            )
        table = sql.Identifier("aep", name)
        connection.execute(sql.SQL("ALTER TABLE {} ENABLE ROW LEVEL SECURITY").format(table))
        connection.execute(sql.SQL("ALTER TABLE {} FORCE ROW LEVEL SECURITY").format(table))
        connection.execute(
            sql.SQL("CREATE POLICY scoped ON {} USING ({}) WITH CHECK ({})").format(
                table, sql.SQL(predicate), sql.SQL(predicate)
            )
        )
        grants = "SELECT,INSERT,UPDATE" if name == "model_credentials" else "SELECT,INSERT"
        connection.execute(
            sql.SQL("GRANT {} ON {} TO {}").format(sql.SQL(grants), table, sql.Identifier(runtime))
        )
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES (14)").format(ledger))
