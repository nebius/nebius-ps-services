"""Migration 18: immutable project integration identity intents."""

from psycopg import sql


def migrate_integration_identities(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=18").format(ledger)
    ).fetchone():
        return
    connection.execute(
        "CREATE TABLE aep.integration_identities ("
        "tenant_id text NOT NULL, application_project_id text NOT NULL, "
        "identity_id text NOT NULL, environment_id text NOT NULL, record jsonb NOT NULL, "
        "page_key bytea NOT NULL CHECK (octet_length(page_key)=32 AND "
        "page_key=sha256(convert_to(identity_id,'UTF8'))), "
        "PRIMARY KEY (tenant_id,application_project_id,identity_id), "
        "FOREIGN KEY (tenant_id,application_project_id) REFERENCES "
        "aep.access_projects(tenant_id,application_project_id), "
        "CHECK (jsonb_typeof(record)='object' AND "
        "record ?& ARRAY['tenant_id','application_project_id','identity_id',"
        "'environment_id','owner_scope','generation','verification_state','intent_digest'] AND "
        "record->'tenant_id'=to_jsonb(tenant_id) AND "
        "record->'application_project_id'=to_jsonb(application_project_id) AND "
        "record->'identity_id'=to_jsonb(identity_id) AND "
        "record->'environment_id'=to_jsonb(environment_id) AND "
        "record->'owner_scope'='\"project\"'::jsonb AND "
        "record->'generation'='1'::jsonb AND "
        "record->'verification_state'='\"unverified\"'::jsonb AND "
        "jsonb_typeof(record->'intent_digest')='string' AND "
        "record->>'intent_digest' ~ '^[a-f0-9]{64}$'))"
    )
    connection.execute("ALTER TABLE aep.integration_identities ENABLE ROW LEVEL SECURITY")
    connection.execute("ALTER TABLE aep.integration_identities FORCE ROW LEVEL SECURITY")
    predicate = sql.SQL(
        "tenant_id=nullif(current_setting('aep.tenant_id',true),'') AND "
        "application_project_id=nullif(current_setting('aep.project_id',true),'')"
    )
    connection.execute(
        sql.SQL(
            "CREATE POLICY scoped ON aep.integration_identities USING ({}) WITH CHECK ({})"
        ).format(predicate, predicate)
    )
    connection.execute(
        sql.SQL("GRANT SELECT, INSERT ON aep.integration_identities TO {}").format(
            sql.Identifier(runtime)
        )
    )
    connection.execute(
        "CREATE INDEX integration_identities_page ON aep.integration_identities "
        "(tenant_id,application_project_id,environment_id,page_key)"
    )
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES (18)").format(ledger))
