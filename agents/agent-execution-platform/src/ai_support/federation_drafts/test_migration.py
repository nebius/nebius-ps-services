"""Application migration 20: immutable candidate-bound federation test attempts."""

from psycopg import sql


def migrate_federation_tests(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=20").format(ledger)
    ).fetchone():
        return
    connection.execute(
        "CREATE UNIQUE INDEX federation_test_session_owner "
        "ON aep.sessions(tenant_id,session_hash,principal_id)"
    )
    connection.execute(
        "CREATE TABLE aep.federation_tests ("
        "tenant_id text NOT NULL, identity_provider_id text NOT NULL, test_id text NOT NULL, "
        "candidate_revision bigint NOT NULL, principal_id text NOT NULL, session_hash text NOT NULL, "
        "context jsonb NOT NULL, browser_ciphertext text NOT NULL, "
        "started_at timestamptz NOT NULL, expires_at timestamptz NOT NULL, "
        "state text NOT NULL CHECK(state IN ('pending','exchanging','passed','failed')), "
        "receipt jsonb, start_event_id text NOT NULL, completed_event_id text, "
        "PRIMARY KEY(tenant_id,identity_provider_id,test_id), "
        "FOREIGN KEY(tenant_id,identity_provider_id,candidate_revision) "
        "REFERENCES aep.federation_revisions(tenant_id,identity_provider_id,revision), "
        "FOREIGN KEY(tenant_id,session_hash,principal_id) "
        "REFERENCES aep.sessions(tenant_id,session_hash,principal_id), "
        "FOREIGN KEY(tenant_id,principal_id) REFERENCES aep.principals(tenant_id,principal_id), "
        "FOREIGN KEY(tenant_id,start_event_id) REFERENCES aep.federation_audit(tenant_id,event_id) "
        "DEFERRABLE INITIALLY DEFERRED, "
        "FOREIGN KEY(tenant_id,completed_event_id) REFERENCES aep.federation_audit(tenant_id,event_id) "
        "DEFERRABLE INITIALLY DEFERRED, "
        "CHECK(expires_at>started_at AND expires_at<=started_at+interval '5 minutes'), "
        "CHECK((state='passed')=(receipt IS NOT NULL)), "
        "CHECK((state IN ('passed','failed'))=(completed_event_id IS NOT NULL)), "
        "CHECK(receipt IS NULL OR COALESCE((receipt->>'state'='passed' "
        "AND receipt->>'tenant_id'=tenant_id AND receipt->>'identity_provider_id'=identity_provider_id "
        "AND receipt->>'test_receipt_id'=test_id AND receipt->>'administrator_id'=principal_id "
        "AND receipt->>'administrator_session_id'=session_hash),false)))"
    )
    connection.execute(
        "ALTER TABLE aep.identity_providers ADD COLUMN current_test_id text, "
        "ADD CONSTRAINT federation_current_test_owned "
        "FOREIGN KEY(tenant_id,identity_provider_id,current_test_id) "
        "REFERENCES aep.federation_tests(tenant_id,identity_provider_id,test_id) "
        "DEFERRABLE INITIALLY DEFERRED"
    )
    connection.execute(
        "CREATE FUNCTION aep.guard_federation_test() RETURNS trigger LANGUAGE plpgsql AS $$ "
        "BEGIN IF (to_jsonb(NEW)-'state'-'receipt'-'completed_event_id') "
        "IS DISTINCT FROM (to_jsonb(OLD)-'state'-'receipt'-'completed_event_id') "
        "OR NOT ((OLD.state='pending' AND NEW.state='exchanging') "
        "OR (OLD.state='exchanging' AND NEW.state IN ('passed','failed'))) THEN "
        "RAISE EXCEPTION 'Invalid federation test transition'; END IF; RETURN NEW; END $$"
    )
    connection.execute("REVOKE ALL ON FUNCTION aep.guard_federation_test() FROM PUBLIC")
    connection.execute(
        sql.SQL("GRANT EXECUTE ON FUNCTION aep.guard_federation_test() TO {}").format(
            sql.Identifier(runtime)
        )
    )
    connection.execute(
        "CREATE TRIGGER guard_federation_test BEFORE UPDATE ON aep.federation_tests "
        "FOR EACH ROW EXECUTE FUNCTION aep.guard_federation_test()"
    )
    connection.execute("ALTER TABLE aep.federation_tests ENABLE ROW LEVEL SECURITY")
    connection.execute("ALTER TABLE aep.federation_tests FORCE ROW LEVEL SECURITY")
    connection.execute(
        "CREATE POLICY scoped ON aep.federation_tests "
        "USING(tenant_id=nullif(current_setting('aep.tenant_id',true),'')) "
        "WITH CHECK(tenant_id=nullif(current_setting('aep.tenant_id',true),''))"
    )
    connection.execute(
        sql.SQL(
            "GRANT SELECT,INSERT,UPDATE(state,receipt,completed_event_id) "
            "ON aep.federation_tests TO {}"
        ).format(sql.Identifier(runtime))
    )
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES (20)").format(ledger))
