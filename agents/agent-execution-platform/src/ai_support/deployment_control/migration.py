"""Migration 15: operator-owned immutable lifecycle identities and receipts."""

from psycopg import sql


def migrate_deployment_identity(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=15").format(ledger)
    ).fetchone():
        return
    if not connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=14").format(ledger)
    ).fetchone():
        raise ValueError("Model credential migration 14 must precede lifecycle identity")
    connection.execute("""
        CREATE TABLE aep.lifecycle_registrations (
            registration_id text PRIMARY KEY CHECK(length(registration_id) BETWEEN 1 AND 128),
            certificate_sha256 text NOT NULL UNIQUE CHECK(certificate_sha256 ~ '^[a-f0-9]{64}$'),
            deployment_id text NOT NULL CHECK(length(deployment_id) BETWEEN 1 AND 128),
            environment_id text NOT NULL CHECK(length(environment_id) BETWEEN 1 AND 128),
            service_role text NOT NULL CHECK(service_role='lifecycle-jobs'),
            instance_id text NOT NULL CHECK(length(instance_id) BETWEEN 1 AND 128),
            revision bigint NOT NULL CHECK(revision IN (1,2)),
            certificate_not_before timestamptz NOT NULL,
            certificate_not_after timestamptz NOT NULL,
            registered_at timestamptz NOT NULL,
            expires_at timestamptz NOT NULL,
            revoked_at timestamptz,
            CHECK(certificate_not_before<=registered_at AND registered_at<expires_at),
            CHECK(expires_at<=certificate_not_after),
            CHECK(expires_at<=registered_at+interval '24 hours'),
            CHECK((revision=2)=(revoked_at IS NOT NULL)))
    """)
    connection.execute("""
        CREATE TABLE aep.lifecycle_operator_receipts (
            command_id text PRIMARY KEY CHECK(length(command_id) BETWEEN 1 AND 128),
            request_sha256 text NOT NULL CHECK(request_sha256 ~ '^[a-f0-9]{64}$'),
            registration_id text NOT NULL REFERENCES aep.lifecycle_registrations(registration_id),
            migration_role text NOT NULL CHECK(length(migration_role) BETWEEN 1 AND 63),
            receipt jsonb NOT NULL CHECK(jsonb_typeof(receipt)='object' AND octet_length(receipt::text)<=4096))
    """)
    connection.execute("""
        CREATE FUNCTION aep.guard_lifecycle_registration() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Immutable lifecycle identity'; END IF;
          IF (to_jsonb(NEW)-'revision'-'revoked_at') IS DISTINCT FROM
             (to_jsonb(OLD)-'revision'-'revoked_at') OR OLD.revision<>1 OR NEW.revision<>2
             OR OLD.revoked_at IS NOT NULL OR NEW.revoked_at IS NULL THEN
            RAISE EXCEPTION 'Immutable lifecycle identity';
          END IF;
          RETURN NEW;
        END $$
    """)
    connection.execute("""
        CREATE FUNCTION aep.guard_lifecycle_receipt() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'Immutable lifecycle receipt'; END $$
    """)
    for name, function in (
        ("lifecycle_registrations", "guard_lifecycle_registration"),
        ("lifecycle_operator_receipts", "guard_lifecycle_receipt"),
    ):
        table = sql.Identifier("aep", name)
        connection.execute(sql.SQL("REVOKE ALL ON {} FROM PUBLIC").format(table))
        connection.execute(
            sql.SQL("GRANT SELECT ON {} TO {}").format(table, sql.Identifier(runtime))
        )
        connection.execute(
            sql.SQL("REVOKE ALL ON FUNCTION {}() FROM PUBLIC").format(
                sql.Identifier("aep", function)
            )
        )
        connection.execute(
            sql.SQL(
                "CREATE TRIGGER immutable BEFORE UPDATE OR DELETE ON {} FOR EACH ROW EXECUTE FUNCTION {}()"
            ).format(table, sql.Identifier("aep", function))
        )
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES (15)").format(ledger))
