"""Migration 7: immutable tenant/project model revisions and current heads."""

import hashlib

from psycopg import sql
from psycopg.types.json import Jsonb

from ai_support.contracts import ContractRegistry, canonical_json


def migrate_models(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=7").format(ledger)
    ).fetchone():
        return
    connection.execute("LOCK TABLE aep.model_connections IN ACCESS EXCLUSIVE MODE")
    connection.execute("ALTER TABLE aep.model_connections RENAME TO model_connections_before_v7")
    # The scoped migration owner must see all rows for the atomic conversion.
    # Runtime access remains blocked by the exclusive lock until commit.
    connection.execute("ALTER TABLE aep.model_connections_before_v7 NO FORCE ROW LEVEL SECURITY")
    scope = (
        "tenant_id text NOT NULL, application_project_id text "
        "CHECK (application_project_id IS NULL OR length(application_project_id)>0), "
        "connection_id text NOT NULL, "
        "owner_key text GENERATED ALWAYS AS (coalesce(application_project_id,'')) STORED, "
    )
    tables = {
        "model_connection_revisions": scope
        + "revision bigint NOT NULL CHECK (revision>0), settings jsonb NOT NULL "
        "CHECK (jsonb_typeof(settings)='object'), "
        "candidate_digest text NOT NULL CHECK (candidate_digest ~ '^[a-f0-9]{64}$'), "
        "credential_connection_id text NOT NULL, "
        "PRIMARY KEY (tenant_id,owner_key,connection_id,revision), "
        "FOREIGN KEY (tenant_id) REFERENCES aep.tenants(tenant_id), "
        "FOREIGN KEY (tenant_id,application_project_id) REFERENCES aep.access_projects "
        "(tenant_id,application_project_id)",
        "model_connections": scope + "revision bigint NOT NULL, active_revision bigint, "
        "credential_generation bigint CHECK (credential_generation>0), "
        "state text NOT NULL CHECK (state IN "
        "('draft','validated','qualification_required','active','disabled','revoked',"
        "'reconciliation_required')), blocking_codes jsonb NOT NULL "
        "CHECK (jsonb_typeof(blocking_codes)='array'), "
        "page_key bytea NOT NULL CHECK (octet_length(page_key)=32 AND "
        "page_key=sha256(convert_to(connection_id,'UTF8'))), "
        "CONSTRAINT model_connection_heads_key PRIMARY KEY (tenant_id,owner_key,connection_id), "
        "CHECK (active_revision IS NULL OR active_revision<=revision), "
        "FOREIGN KEY (tenant_id) REFERENCES aep.tenants(tenant_id), "
        "FOREIGN KEY (tenant_id,application_project_id) REFERENCES aep.access_projects "
        "(tenant_id,application_project_id), "
        "FOREIGN KEY (tenant_id,owner_key,connection_id,revision) REFERENCES "
        "aep.model_connection_revisions(tenant_id,owner_key,connection_id,revision), "
        "FOREIGN KEY (tenant_id,owner_key,connection_id,active_revision) REFERENCES "
        "aep.model_connection_revisions(tenant_id,owner_key,connection_id,revision)",
    }
    for name, definition in tables.items():
        connection.execute(
            sql.SQL("CREATE TABLE {} ({})").format(sql.Identifier("aep", name), sql.SQL(definition))
        )
    registry = ContractRegistry()
    with connection.cursor(name="migrate_model_revisions") as rows:
        rows.itersize = 100
        rows.execute(
            "SELECT tenant_id,application_project_id,connection_id,record "
            "FROM aep.model_connections_before_v7"
        )
        for tenant, project, identity, record in rows:
            registry.validate("ModelConnection", record)
            if (
                (record["tenant_id"], record["application_project_id"], record["connection_id"])
                != (tenant, project, identity)
                or record["owner_scope"] != "project"
                or any(
                    record[field] is not None and type(record[field]) is not int
                    for field in ("revision", "active_revision", "credential_generation")
                )
                or record["candidate_digest"]
                != hashlib.sha256(canonical_json(record["settings"])).hexdigest()
            ):
                raise ValueError("Stored model connection ownership or content is inconsistent")
            if record["active_revision"] not in (None, record["revision"]):
                raise ValueError("Stored active model revision cannot be reconstructed")
            connection.execute(
                "INSERT INTO aep.model_connection_revisions "
                "(tenant_id,application_project_id,connection_id,revision,settings,"
                "candidate_digest,credential_connection_id) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                (
                    tenant,
                    project,
                    identity,
                    record["revision"],
                    Jsonb(record["settings"]),
                    record["candidate_digest"],
                    record["credential_connection_id"],
                ),
            )
            connection.execute(
                "INSERT INTO aep.model_connections "
                "(tenant_id,application_project_id,connection_id,revision,active_revision,"
                "credential_generation,state,blocking_codes,page_key) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (
                    tenant,
                    project,
                    identity,
                    record["revision"],
                    record["active_revision"],
                    record["credential_generation"],
                    record["state"],
                    Jsonb(record["blocking_codes"]),
                    hashlib.sha256(identity.encode()).digest(),
                ),
            )
    connection.execute("DROP TABLE aep.model_connections_before_v7")
    predicate = sql.SQL(
        "tenant_id=nullif(current_setting('aep.tenant_id',true),'') AND "
        "application_project_id IS NOT DISTINCT FROM "
        "nullif(current_setting('aep.project_id',true),'')"
    )
    for name in tables:
        table = sql.Identifier("aep", name)
        connection.execute(sql.SQL("ALTER TABLE {} ENABLE ROW LEVEL SECURITY").format(table))
        connection.execute(sql.SQL("ALTER TABLE {} FORCE ROW LEVEL SECURITY").format(table))
        connection.execute(
            sql.SQL("CREATE POLICY scoped ON {} USING ({}) WITH CHECK ({})").format(
                table, predicate, predicate
            )
        )
        grants = "SELECT, INSERT" if name.endswith("_revisions") else "SELECT, INSERT, UPDATE"
        connection.execute(
            sql.SQL("GRANT {} ON {} TO {}").format(sql.SQL(grants), table, sql.Identifier(runtime))
        )
    connection.execute(
        "CREATE INDEX model_heads_page ON aep.model_connections (tenant_id,owner_key,page_key)"
    )
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES (7)").format(ledger))
