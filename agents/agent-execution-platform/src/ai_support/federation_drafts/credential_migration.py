"""Application migration 9: metadata-only federation credential attempts."""

from psycopg import sql


def migrate_federation_credentials(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=9").format(ledger)
    ).fetchone():
        return
    connection.execute(
        "ALTER TABLE aep.identity_providers ADD COLUMN candidate_credential_generation bigint"
    )
    connection.execute(
        "CREATE TABLE aep.federation_credentials ("
        "tenant_id text NOT NULL, identity_provider_id text NOT NULL, "
        "generation bigint NOT NULL CHECK (generation>0), candidate_revision bigint NOT NULL, "
        "principal_id text NOT NULL, retry_key text NOT NULL, "
        "status text NOT NULL CHECK (status IN ('accepted','uncertain','staged','failed')), "
        "metadata jsonb NOT NULL, context jsonb NOT NULL, secret_mac text NOT NULL, "
        "secret_location jsonb, "
        "PRIMARY KEY (tenant_id,identity_provider_id,generation), "
        "UNIQUE (tenant_id,identity_provider_id,candidate_revision,generation), "
        "UNIQUE (tenant_id,identity_provider_id,principal_id,retry_key), "
        "FOREIGN KEY (tenant_id,identity_provider_id,candidate_revision) "
        "REFERENCES aep.federation_revisions(tenant_id,identity_provider_id,revision), "
        "FOREIGN KEY (tenant_id,principal_id) REFERENCES aep.principals(tenant_id,principal_id), "
        "CHECK (secret_mac ~ '^[a-f0-9]{64}$'), "
        "CHECK ((metadata->>'credential_generation')::bigint=generation))"
    )
    connection.execute(
        "CREATE UNIQUE INDEX federation_one_outstanding_credential "
        "ON aep.federation_credentials(tenant_id,identity_provider_id) "
        "WHERE status IN ('accepted','uncertain')"
    )
    connection.execute(
        "ALTER TABLE aep.identity_providers ADD CONSTRAINT federation_candidate_credential_owned "
        "FOREIGN KEY (tenant_id,identity_provider_id,candidate_revision,candidate_credential_generation) "
        "REFERENCES aep.federation_credentials(tenant_id,identity_provider_id,candidate_revision,generation) "
        "DEFERRABLE INITIALLY DEFERRED"
    )
    connection.execute(
        "CREATE FUNCTION aep.guard_federation_credential() RETURNS trigger LANGUAGE plpgsql AS $$ "
        "BEGIN IF (to_jsonb(NEW)-'status'-'secret_location') "
        "IS DISTINCT FROM (to_jsonb(OLD)-'status'-'secret_location') "
        "OR NOT ((OLD.status='accepted' AND NEW.status IN ('uncertain','failed')) "
        "OR (OLD.status='uncertain' AND NEW.status IN ('staged','failed'))) "
        "OR OLD.secret_location IS NOT NULL THEN "
        "RAISE EXCEPTION 'Invalid credential journal transition'; END IF; RETURN NEW; END $$"
    )
    connection.execute("REVOKE ALL ON FUNCTION aep.guard_federation_credential() FROM PUBLIC")
    connection.execute(
        sql.SQL("GRANT EXECUTE ON FUNCTION aep.guard_federation_credential() TO {}").format(
            sql.Identifier(runtime)
        )
    )
    connection.execute(
        "CREATE TRIGGER guard_federation_credential BEFORE UPDATE ON aep.federation_credentials "
        "FOR EACH ROW EXECUTE FUNCTION aep.guard_federation_credential()"
    )
    connection.execute("ALTER TABLE aep.federation_credentials ENABLE ROW LEVEL SECURITY")
    connection.execute("ALTER TABLE aep.federation_credentials FORCE ROW LEVEL SECURITY")
    connection.execute(
        "CREATE POLICY scoped ON aep.federation_credentials "
        "USING (tenant_id=nullif(current_setting('aep.tenant_id',true),'')) "
        "WITH CHECK (tenant_id=nullif(current_setting('aep.tenant_id',true),''))"
    )
    connection.execute(
        sql.SQL("GRANT SELECT,INSERT,UPDATE ON aep.federation_credentials TO {}").format(
            sql.Identifier(runtime)
        )
    )
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES (9)").format(ledger))
