"""Migration 36: protected gateway designation, boot and immutable load receipts."""

from contextlib import contextmanager

from psycopg import sql
from psycopg.pq import TransactionStatus


@contextmanager
def _global_model_validation(connection):
    """Migration owner only, under the caller's atomic transaction/table lock.

    Native initial FK validation under FORCE RLS can omit hidden predecessors.
    The protected owner validates all rows while ordinary runtime policies stay
    enabled. Restore FORCE before success; an aborted transaction must roll back.
    No scoped actor, runtime role or caller-selected table enters this boundary.
    """
    if connection.info.transaction_status != TransactionStatus.INTRANS:
        raise ValueError("Gateway migration requires an explicit transaction")
    row = connection.execute(
        "SELECT relowner=(SELECT oid FROM pg_roles WHERE rolname=current_user),"
        "relrowsecurity,relforcerowsecurity FROM pg_class "
        "WHERE oid='aep.project_model_configurations'::regclass"
    ).fetchone()
    if row != (True, True, True):
        raise ValueError("Gateway migration requires its protected table owner")
    connection.execute("ALTER TABLE aep.project_model_configurations NO FORCE ROW LEVEL SECURITY")
    try:
        yield
    finally:
        if connection.info.transaction_status == TransactionStatus.INTRANS:
            connection.execute(
                "ALTER TABLE aep.project_model_configurations FORCE ROW LEVEL SECURITY"
            )


def _validate_existing(connection):
    # Replaying an already recorded M36 must also reject an orphan admitted by
    # older initial validation; never manufacture an association or active head.
    with _global_model_validation(connection):
        invalid = connection.execute("""
            SELECT EXISTS (
              SELECT 1 FROM aep.project_model_configurations m
              LEFT JOIN aep.model_gateway_load_heads g
                ON (g.tenant_id,g.application_project_id,g.configuration_id,
                    g.environment_id,g.configuration_revision) =
                   (m.tenant_id,m.application_project_id,m.configuration_id,
                    m.environment_id,m.active_revision)
              WHERE m.active_revision IS NOT NULL AND g.active_load_id IS NULL
            )
        """).fetchone()[0]
        if invalid:
            connection.execute("""
                DO $$ BEGIN RAISE EXCEPTION USING ERRCODE='23503',
                  MESSAGE='Original active model lacks a gateway association'; END $$
            """)


def migrate_model_gateway(connection, ledger, runtime):
    if connection.info.transaction_status != TransactionStatus.INTRANS:
        raise ValueError("Gateway migration requires an explicit transaction")
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=36").format(ledger)
    ).fetchone():
        _validate_existing(connection)
        return
    for prerequisite in (15, 34, 35):
        if not connection.execute(
            sql.SQL("SELECT version FROM {} WHERE version=%s").format(ledger), (prerequisite,)
        ).fetchone():
            raise ValueError("Gateway requires lifecycle, publication and qualification migrations")
    # Preserve the immutable historical M15 and its global fingerprint UNIQUE.
    connection.execute("""
        ALTER TABLE aep.lifecycle_registrations
        DROP CONSTRAINT lifecycle_registrations_service_role_check;
        ALTER TABLE aep.lifecycle_registrations ADD CONSTRAINT lifecycle_registrations_service_role_check
        CHECK(service_role IN ('lifecycle-jobs','model-gateway','model-probe-relay'))
    """)
    scope = "deployment_id text NOT NULL, environment_id text NOT NULL, "
    model_scope = "tenant_id text NOT NULL, application_project_id text NOT NULL, configuration_id text NOT NULL, "
    tables = {
        "model_gateway_designations": scope
        + "revision bigint NOT NULL CHECK(revision BETWEEN 1 AND 9007199254740991), "
        "registration_id text NOT NULL REFERENCES aep.lifecycle_registrations(registration_id), "
        "PRIMARY KEY(deployment_id,environment_id)",
        "model_gateway_boots": scope
        + "registration_id text NOT NULL REFERENCES aep.lifecycle_registrations(registration_id), "
        "designation_revision bigint NOT NULL CHECK(designation_revision>0), "
        "boot_epoch bigint NOT NULL CHECK(boot_epoch BETWEEN 1 AND 9007199254740991), "
        "boot_id text NOT NULL, PRIMARY KEY(deployment_id,environment_id)",
        "model_gateway_boot_history": scope
        + "boot_epoch bigint NOT NULL, boot_id text NOT NULL, registration_id text NOT NULL, "
        "designation_revision bigint NOT NULL, "
        "PRIMARY KEY(deployment_id,environment_id,boot_epoch), "
        "UNIQUE(deployment_id,environment_id,boot_id)",
        "model_gateway_generations": scope
        + "load_generation bigint NOT NULL CHECK(load_generation BETWEEN 1 AND 9007199254740991), "
        "PRIMARY KEY(deployment_id,environment_id)",
        "model_gateway_loads": scope
        + "load_id text PRIMARY KEY, pending_publication_id text NOT NULL, "
        "registration_id text NOT NULL REFERENCES aep.lifecycle_registrations(registration_id), "
        "designation_revision bigint NOT NULL CHECK(designation_revision>0), "
        "boot_epoch bigint NOT NULL CHECK(boot_epoch>0), boot_id text NOT NULL, "
        "load_generation bigint NOT NULL CHECK(load_generation BETWEEN 1 AND 9007199254740991), "
        "record jsonb NOT NULL CHECK(jsonb_typeof(record)='object'), "
        "canonical_bytes bytea NOT NULL CHECK(octet_length(canonical_bytes) BETWEEN 1 AND 2097152), "
        "record_sha256 text NOT NULL CHECK(record_sha256 ~ '^[a-f0-9]{64}$'), "
        "issued_at timestamptz NOT NULL, expires_at timestamptz NOT NULL CHECK(issued_at<expires_at), "
        "UNIQUE(deployment_id,environment_id,load_generation), "
        "FOREIGN KEY(deployment_id,environment_id,boot_epoch) REFERENCES "
        "aep.model_gateway_boot_history(deployment_id,environment_id,boot_epoch)",
        "model_gateway_acknowledgements": "load_id text PRIMARY KEY REFERENCES aep.model_gateway_loads(load_id), "
        "record jsonb NOT NULL CHECK(jsonb_typeof(record)='object'), "
        "canonical_bytes bytea NOT NULL CHECK(octet_length(canonical_bytes) BETWEEN 1 AND 4096), "
        "record_sha256 text NOT NULL CHECK(record_sha256 ~ '^[a-f0-9]{64}$'), "
        "acknowledged_at timestamptz NOT NULL",
        "model_gateway_load_heads": scope
        + model_scope
        + "load_generation bigint NOT NULL CHECK(load_generation BETWEEN 1 AND 9007199254740991), "
        "pending_load_id text REFERENCES aep.model_gateway_loads(load_id), "
        "active_load_id text REFERENCES aep.model_gateway_loads(load_id), "
        "configuration_revision bigint CHECK(configuration_revision BETWEEN 1 AND 9007199254740991), "
        "PRIMARY KEY(deployment_id,environment_id,tenant_id,application_project_id,configuration_id), "
        "CONSTRAINT model_gateway_active_revision_key UNIQUE"
        "(tenant_id,application_project_id,configuration_id,environment_id,configuration_revision), "
        "CHECK((active_load_id IS NULL) = (configuration_revision IS NULL)), "
        "CHECK(pending_load_id IS NULL OR pending_load_id IS DISTINCT FROM active_load_id), "
        "FOREIGN KEY(tenant_id,application_project_id,configuration_id) REFERENCES "
        "aep.project_model_configurations(tenant_id,application_project_id,configuration_id)",
        "model_gateway_command_receipts": scope
        + "operation_id text NOT NULL, registration_id text NOT NULL, "
        "request_sha256 text NOT NULL CHECK(request_sha256 ~ '^[a-f0-9]{64}$'), "
        "receipt jsonb NOT NULL CHECK(jsonb_typeof(receipt)='object' AND octet_length(receipt::text)<=2097152), "
        "PRIMARY KEY(deployment_id,environment_id,registration_id,operation_id)",
    }
    immutable = {
        "model_gateway_boot_history",
        "model_gateway_loads",
        "model_gateway_acknowledgements",
        "model_gateway_command_receipts",
    }
    for name, definition in tables.items():
        table = sql.Identifier("aep", name)
        connection.execute(sql.SQL("CREATE TABLE {} ({})").format(table, sql.SQL(definition)))
        connection.execute(sql.SQL("REVOKE ALL ON {} FROM PUBLIC").format(table))
        connection.execute(
            sql.SQL("REVOKE ALL ON {} FROM {}").format(table, sql.Identifier(runtime))
        )
        if name in immutable:
            connection.execute(
                sql.SQL(
                    "CREATE TRIGGER immutable BEFORE UPDATE OR DELETE ON {} FOR EACH ROW "
                    "EXECUTE FUNCTION aep.guard_lifecycle_receipt()"
                ).format(table)
            )
    # Initial validation uses the migration owner's global row view. Ongoing
    # deferred FK enforcement still protects ordinary runtime transactions.
    with _global_model_validation(connection):
        connection.execute("""
        ALTER TABLE aep.project_model_configurations
        ADD CONSTRAINT project_model_active_revision_key UNIQUE
            (tenant_id,application_project_id,configuration_id,environment_id,active_revision);
        ALTER TABLE aep.model_gateway_load_heads
        ADD CONSTRAINT model_gateway_active_head_fk
        FOREIGN KEY(tenant_id,application_project_id,configuration_id,environment_id,configuration_revision)
        REFERENCES aep.project_model_configurations
            (tenant_id,application_project_id,configuration_id,environment_id,active_revision)
        DEFERRABLE INITIALLY DEFERRED;
        ALTER TABLE aep.project_model_configurations
        ADD CONSTRAINT project_model_gateway_active_fk
        FOREIGN KEY(tenant_id,application_project_id,configuration_id,environment_id,active_revision)
        REFERENCES aep.model_gateway_load_heads
            (tenant_id,application_project_id,configuration_id,environment_id,configuration_revision)
        DEFERRABLE INITIALLY DEFERRED
        """)
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES (36)").format(ledger))
