"""Migration 56: immutable protected project approval history with exact scope."""

from psycopg import sql

from ai_support.deployment_control.configuration_evidence_migration import (
    BLOB_LIMITS,
    RETAINED_LIMIT,
)

TABLE = "project_configuration_evidence"
IDENTITIES = (
    "tenant_id",
    "application_project_id",
    "deployment_id",
    "environment_id",
    "review_evidence_id",
    "evidence_artifact_id",
    "operation_id",
    "principal_id",
)
FUNCTION_BODY = "\nBEGIN RAISE EXCEPTION 'Immutable project configuration evidence'; END\n"
PREDICATE = (
    "tenant_id=nullif(current_setting('aep.tenant_id',true),'') AND "
    "application_project_id=nullif(current_setting('aep.project_id',true),'')"
)


def migrate_project_configuration_evidence(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=56").format(ledger)
    ).fetchone():
        return
    for prerequisite in (24, 31, 55):
        if not connection.execute(
            sql.SQL("SELECT version FROM {} WHERE version=%s").format(ledger), (prerequisite,)
        ).fetchone():
            raise ValueError("Project evidence migration prerequisites unavailable")
    columns = [
        *(sql.SQL("{} text NOT NULL").format(sql.Identifier(name)) for name in IDENTITIES),
        sql.SQL("request_sha256 text NOT NULL"),
        sql.SQL("metadata jsonb NOT NULL"),
        sql.SQL("metadata_bytes bytea NOT NULL"),
        sql.SQL("metadata_sha256 text NOT NULL"),
        *(sql.SQL("{} bytea NOT NULL").format(sql.Identifier(name)) for name in BLOB_LIMITS),
    ]
    constraints = [
        sql.SQL(
            "CONSTRAINT project_evidence_pk PRIMARY KEY (tenant_id,application_project_id,environment_id,review_evidence_id)"
        ),
        sql.SQL(
            "CONSTRAINT project_evidence_artifact UNIQUE (tenant_id,application_project_id,environment_id,evidence_artifact_id)"
        ),
        sql.SQL("CONSTRAINT project_evidence_operation UNIQUE (operation_id)"),
        sql.SQL(
            "CONSTRAINT project_evidence_project FOREIGN KEY (tenant_id,application_project_id) REFERENCES aep.access_projects(tenant_id,application_project_id)"
        ),
        sql.SQL(
            "CONSTRAINT project_evidence_request_digest CHECK (request_sha256 ~ '^[a-f0-9]{64}$')"
        ),
        sql.SQL(
            "CONSTRAINT project_evidence_metadata_digest CHECK (metadata_sha256=encode(sha256(metadata_bytes),'hex'))"
        ),
        sql.SQL(
            "CONSTRAINT project_evidence_metadata CHECK (jsonb_typeof(metadata)='object' AND metadata=convert_from(metadata_bytes,'UTF8')::jsonb AND metadata->'version' IS NOT DISTINCT FROM '1'::jsonb)"
        ),
        sql.SQL(
            "CONSTRAINT project_evidence_metadata_size CHECK (octet_length(metadata_bytes) BETWEEN 1 AND {})"
        ).format(sql.Literal(RETAINED_LIMIT)),
        sql.SQL(
            "CONSTRAINT project_evidence_request_identity CHECK (metadata->>'request_sha256' IS NOT DISTINCT FROM request_sha256)"
        ),
    ]
    for name in IDENTITIES:
        constraints.extend(
            (
                sql.SQL("CONSTRAINT {} CHECK (length({}) BETWEEN 1 AND 128)").format(
                    sql.Identifier("project_evidence_" + name + "_size"), sql.Identifier(name)
                ),
                sql.SQL("CONSTRAINT {} CHECK (metadata->>{} IS NOT DISTINCT FROM {})").format(
                    sql.Identifier("project_evidence_" + name + "_identity"),
                    sql.Literal(name),
                    sql.Identifier(name),
                ),
            )
        )
    for name, limit in BLOB_LIMITS.items():
        constraints.extend(
            (
                sql.SQL("CONSTRAINT {} CHECK (octet_length({}) BETWEEN 1 AND {})").format(
                    sql.Identifier("project_evidence_" + name + "_size"),
                    sql.Identifier(name),
                    sql.Literal(limit),
                ),
                sql.SQL(
                    "CONSTRAINT {} CHECK (metadata#>>{} IS NOT DISTINCT FROM encode(sha256({}),'hex'))"
                ).format(
                    sql.Identifier("project_evidence_" + name + "_digest"),
                    sql.Literal(["byte_sha256", name]),
                    sql.Identifier(name),
                ),
            )
        )
    lengths = sql.SQL("+").join(
        sql.SQL("octet_length({})").format(sql.Identifier(name))
        for name in ("metadata_bytes", *BLOB_LIMITS)
    )
    constraints.append(
        sql.SQL("CONSTRAINT project_evidence_total CHECK ({} <= {})").format(
            lengths, sql.Literal(RETAINED_LIMIT)
        )
    )
    connection.execute(
        sql.SQL("CREATE TABLE aep.{} ({})").format(
            sql.Identifier(TABLE),
            sql.SQL(",").join((*columns, *constraints)),
        )
    )
    connection.execute(
        sql.SQL(
            "CREATE FUNCTION aep.guard_project_configuration_evidence() RETURNS trigger "
            "LANGUAGE plpgsql SET search_path=pg_catalog AS {}"
        ).format(sql.Literal(FUNCTION_BODY))
    )
    connection.execute("""
        CREATE TRIGGER immutable BEFORE UPDATE OR DELETE ON aep.project_configuration_evidence
        FOR EACH ROW EXECUTE FUNCTION aep.guard_project_configuration_evidence();
        CREATE TRIGGER immutable_truncate BEFORE TRUNCATE ON aep.project_configuration_evidence
        FOR EACH STATEMENT EXECUTE FUNCTION aep.guard_project_configuration_evidence();
        ALTER TABLE aep.project_configuration_evidence ENABLE ROW LEVEL SECURITY;
        ALTER TABLE aep.project_configuration_evidence FORCE ROW LEVEL SECURITY;
        REVOKE ALL ON aep.project_configuration_evidence FROM PUBLIC;
        REVOKE ALL ON FUNCTION aep.guard_project_configuration_evidence() FROM PUBLIC;
    """)
    connection.execute(
        sql.SQL("CREATE POLICY scoped ON aep.{} USING ({}) WITH CHECK ({})").format(
            sql.Identifier(TABLE),
            sql.SQL(PREDICATE),
            sql.SQL(PREDICATE),
        )
    )
    connection.execute(
        sql.SQL("REVOKE ALL ON aep.{} FROM {}").format(
            sql.Identifier(TABLE),
            sql.Identifier(runtime),
        )
    )
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES (56)").format(ledger))
