"""Migration 31: immutable protected C10 historical evidence, no runtime grants."""

from psycopg import sql

RETAINED_LIMIT = 16 * 1024 * 1024
INPUT_LIMITS = {
    "raw_revision": 16 * 1024,
    "raw_payload": 1024 * 1024,
    "configuration_public_key_pem": 16 * 1024,
    "configuration_bundle_bytes": 1024 * 1024,
    "raw_manifest": 1024 * 1024,
    "release_public_key_pem": 16 * 1024,
    "release_bundle_bytes": 1024 * 1024,
    "packaging_catalog_bytes": 1024 * 1024,
    "deployment_catalog_bytes": 1024 * 1024,
    "raw_policy": 64 * 1024,
    "raw_repository_binding": 64 * 1024,
    "raw_service_binding": 64 * 1024,
    "raw_reader_secret_ref": 64 * 1024,
    "raw_expected_review_scope": 64 * 1024,
    "tls_ca_pem": 1024 * 1024,
}
OUTPUT_LIMITS = {
    "assembled_profile": 1024 * 1024,
    "merged_review": 8 * 1024 * 1024,
    "review_intent": 16 * 1024,
}
BLOB_LIMITS = {**INPUT_LIMITS, **OUTPUT_LIMITS}


def migrate_configuration_evidence(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=31").format(ledger)
    ).fetchone():
        return
    for prerequisite in (15, 29):
        if not connection.execute(
            sql.SQL("SELECT version FROM {} WHERE version=%s").format(ledger),
            (prerequisite,),
        ).fetchone():
            raise ValueError("Lifecycle and operator journal migrations must precede evidence")
    columns = sql.SQL(",").join(
        sql.SQL("{} bytea NOT NULL CHECK(octet_length({}) BETWEEN 1 AND {})").format(
            sql.Identifier(name), sql.Identifier(name), sql.Literal(limit)
        )
        for name, limit in BLOB_LIMITS.items()
    )
    lengths = sql.SQL("+").join(
        sql.SQL("octet_length({})").format(sql.Identifier(name))
        for name in ("metadata_bytes", *BLOB_LIMITS)
    )
    connection.execute(
        sql.SQL("""
        CREATE TABLE aep.configuration_evidence (
            deployment_id text NOT NULL CHECK(length(deployment_id) BETWEEN 1 AND 128),
            environment_id text NOT NULL CHECK(length(environment_id) BETWEEN 1 AND 128),
            review_evidence_id text NOT NULL CHECK(length(review_evidence_id) BETWEEN 1 AND 128),
            evidence_artifact_id text NOT NULL CHECK(length(evidence_artifact_id) BETWEEN 1 AND 128),
            operation_id text NOT NULL UNIQUE CHECK(length(operation_id) BETWEEN 1 AND 128),
            request_sha256 text NOT NULL CHECK(request_sha256 ~ '^[a-f0-9]{{64}}$'),
            metadata jsonb NOT NULL CHECK(jsonb_typeof(metadata)='object'),
            metadata_bytes bytea NOT NULL,
            metadata_sha256 text NOT NULL CHECK(metadata_sha256 ~ '^[a-f0-9]{{64}}$'),
            {},
            PRIMARY KEY(deployment_id,environment_id,review_evidence_id),
            UNIQUE(deployment_id,environment_id,evidence_artifact_id),
            CHECK({} <= {}),
            CHECK(metadata->>'deployment_id' IS NOT DISTINCT FROM deployment_id),
            CHECK(metadata->>'environment_id' IS NOT DISTINCT FROM environment_id),
            CHECK(metadata->>'review_evidence_id' IS NOT DISTINCT FROM review_evidence_id),
            CHECK(metadata->>'evidence_artifact_id' IS NOT DISTINCT FROM evidence_artifact_id),
            CHECK(metadata->>'operation_id' IS NOT DISTINCT FROM operation_id),
            CHECK(metadata->>'request_sha256' IS NOT DISTINCT FROM request_sha256))
        """).format(columns, lengths, sql.Literal(RETAINED_LIMIT))
    )
    connection.execute("""
        CREATE FUNCTION aep.guard_configuration_evidence() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'Immutable configuration evidence'; END $$;
        CREATE TRIGGER immutable BEFORE UPDATE OR DELETE ON aep.configuration_evidence
        FOR EACH ROW EXECUTE FUNCTION aep.guard_configuration_evidence();
        REVOKE ALL ON aep.configuration_evidence FROM PUBLIC;
        REVOKE ALL ON FUNCTION aep.guard_configuration_evidence() FROM PUBLIC;
    """)
    connection.execute(
        sql.SQL("REVOKE ALL ON aep.configuration_evidence FROM {}").format(sql.Identifier(runtime))
    )
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES (31)").format(ledger))
