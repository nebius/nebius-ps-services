"""Application migration 21: immutable, scoped federation activation consumption."""

from psycopg import sql


def migrate_federation_activation(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=21").format(ledger)
    ).fetchone():
        return
    connection.execute(
        "CREATE TABLE aep.federation_activations ("
        "tenant_id text NOT NULL, identity_provider_id text NOT NULL, test_id text NOT NULL, "
        "test_receipt_id text NOT NULL, target_digest text NOT NULL, "
        "predecessor_revision bigint, activated_revision bigint NOT NULL, "
        "principal_id text NOT NULL, session_hash text NOT NULL, event_id text NOT NULL, "
        "published_head_digest text NOT NULL, consumed_at timestamptz NOT NULL, "
        "PRIMARY KEY(tenant_id,identity_provider_id,test_id), "
        "UNIQUE(tenant_id,identity_provider_id,test_receipt_id), "
        "UNIQUE(tenant_id,identity_provider_id,published_head_digest), "
        "FOREIGN KEY(tenant_id,identity_provider_id,test_id) "
        "REFERENCES aep.federation_tests(tenant_id,identity_provider_id,test_id), "
        "FOREIGN KEY(tenant_id,identity_provider_id,activated_revision) "
        "REFERENCES aep.federation_revisions(tenant_id,identity_provider_id,revision), "
        "FOREIGN KEY(tenant_id,identity_provider_id,predecessor_revision) "
        "REFERENCES aep.federation_revisions(tenant_id,identity_provider_id,revision), "
        "FOREIGN KEY(tenant_id,session_hash,principal_id) "
        "REFERENCES aep.sessions(tenant_id,session_hash,principal_id), "
        "FOREIGN KEY(tenant_id,event_id) REFERENCES aep.federation_audit(tenant_id,event_id) "
        "DEFERRABLE INITIALLY DEFERRED, "
        "CHECK(target_digest ~ '^[a-f0-9]{64}$'), "
        "CHECK(published_head_digest ~ '^[a-f0-9]{64}$'), "
        "CHECK(activated_revision>=0 AND (predecessor_revision IS NULL OR predecessor_revision>=0)))"
    )
    connection.execute("ALTER TABLE aep.federation_activations ENABLE ROW LEVEL SECURITY")
    connection.execute("ALTER TABLE aep.federation_activations FORCE ROW LEVEL SECURITY")
    connection.execute(
        "CREATE POLICY scoped ON aep.federation_activations "
        "USING(tenant_id=nullif(current_setting('aep.tenant_id',true),'')) "
        "WITH CHECK(tenant_id=nullif(current_setting('aep.tenant_id',true),''))"
    )
    connection.execute(
        sql.SQL("GRANT SELECT,INSERT ON aep.federation_activations TO {}").format(
            sql.Identifier(runtime)
        )
    )
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES (21)").format(ledger))
