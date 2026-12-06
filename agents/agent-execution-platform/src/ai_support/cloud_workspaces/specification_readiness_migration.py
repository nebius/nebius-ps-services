"""Migration 23: immutable final specification assessments and acceptance facts."""

from psycopg import sql


def migrate_specification_readiness(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=23").format(ledger)
    ).fetchone():
        return
    scope = "tenant_id,application_project_id,cloud_workspace_id"
    connection.execute(
        "CREATE TABLE aep.workspace_specification_assessments ("
        "tenant_id text NOT NULL,application_project_id text NOT NULL,cloud_workspace_id text NOT NULL,"
        "specification_id text NOT NULL,assessment_id text NOT NULL,digest text NOT NULL,"
        "preview_digest text NOT NULL,preview_content bytea NOT NULL,semantic_content bytea NOT NULL,"
        "record jsonb NOT NULL,created_by text NOT NULL,created_at timestamptz NOT NULL,"
        f"PRIMARY KEY ({scope},specification_id),"
        f"UNIQUE ({scope},specification_id,assessment_id,digest),"
        f"FOREIGN KEY ({scope},specification_id) REFERENCES aep.workspace_specifications({scope},specification_id),"
        "FOREIGN KEY (tenant_id,created_by) REFERENCES aep.principals(tenant_id,principal_id),"
        "CHECK (octet_length(preview_content) BETWEEN 1 AND 1048576),"
        "CHECK (octet_length(semantic_content) BETWEEN 1 AND 131072),"
        "CHECK (digest=encode(sha256(semantic_content),'hex')),"
        "CHECK (preview_digest=encode(sha256(preview_content),'hex')),"
        "CHECK (record->>'digest'=digest AND record->>'preview_digest'=preview_digest),"
        "CHECK (record->>'assessment_id'=assessment_id),"
        "CHECK (record->'proposal' @> jsonb_build_object('tenant_id',tenant_id,"
        "'application_project_id',application_project_id,'cloud_workspace_id',cloud_workspace_id,"
        "'specification_id',specification_id)),"
        "CHECK (record->'reviewer'=jsonb_build_object('tenant_id',tenant_id,'principal_id',created_by)))"
    )
    connection.execute(
        "CREATE TABLE aep.workspace_specification_acceptances ("
        "tenant_id text NOT NULL,application_project_id text NOT NULL,cloud_workspace_id text NOT NULL,"
        "specification_id text NOT NULL,assessment_id text NOT NULL,assessment_digest text NOT NULL,"
        "expected_head jsonb NOT NULL,accepted_head jsonb NOT NULL,"
        "created_by text NOT NULL,created_at timestamptz NOT NULL,"
        f"PRIMARY KEY ({scope},specification_id),"
        f"FOREIGN KEY ({scope},specification_id,assessment_id,assessment_digest) "
        f"REFERENCES aep.workspace_specification_assessments({scope},specification_id,assessment_id,digest),"
        "FOREIGN KEY (tenant_id,created_by) REFERENCES aep.principals(tenant_id,principal_id),"
        "CHECK (jsonb_typeof(expected_head) IN ('object','null')),"
        "CHECK (accepted_head @> jsonb_build_object('specification_id',specification_id)))"
    )
    connection.execute(
        "CREATE FUNCTION aep.specification_readiness_immutable() RETURNS trigger LANGUAGE plpgsql "
        "AS $$ BEGIN RAISE EXCEPTION 'Specification facts are immutable'; END $$"
    )
    for table in ("workspace_specification_assessments", "workspace_specification_acceptances"):
        relation = sql.Identifier("aep", table)
        connection.execute(sql.SQL("ALTER TABLE {} ENABLE ROW LEVEL SECURITY").format(relation))
        connection.execute(sql.SQL("ALTER TABLE {} FORCE ROW LEVEL SECURITY").format(relation))
        connection.execute(
            sql.SQL(
                "CREATE POLICY owned ON {} USING ("
                "tenant_id=nullif(current_setting('aep.tenant_id',true),'') AND "
                "application_project_id=nullif(current_setting('aep.project_id',true),'') AND "
                "EXISTS (SELECT 1 FROM aep.workspace_memberships m WHERE "
                "m.tenant_id={}.tenant_id AND m.application_project_id={}.application_project_id "
                "AND m.cloud_workspace_id={}.cloud_workspace_id))"
            ).format(relation, sql.Identifier(table), sql.Identifier(table), sql.Identifier(table))
        )
        connection.execute(
            sql.SQL("GRANT SELECT,INSERT ON {} TO {}").format(relation, sql.Identifier(runtime))
        )
        connection.execute(
            sql.SQL(
                "CREATE TRIGGER immutable BEFORE UPDATE OR DELETE ON {} "
                "FOR EACH ROW EXECUTE FUNCTION aep.specification_readiness_immutable()"
            ).format(relation)
        )
    # The two heads are independent. No proposal, membership or other workspace
    # metadata becomes mutable; acceptance changes only its existing JSON head.
    connection.execute(
        "CREATE OR REPLACE FUNCTION aep.workspace_only_head() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
        "IF (NEW.record-'head_revision_id'-'accepted_specification_head') IS DISTINCT FROM "
        "(OLD.record-'head_revision_id'-'accepted_specification_head') THEN "
        "RAISE EXCEPTION 'Workspace metadata is immutable'; END IF; RETURN NEW; END $$"
    )
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES (23)").format(ledger))
