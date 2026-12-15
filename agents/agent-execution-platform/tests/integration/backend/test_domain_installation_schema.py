"""Actual SQL component checks; synthetic setup is not signed lifecycle proof."""

from copy import deepcopy
from time import monotonic

import psycopg
import pytest
from psycopg import sql
from tests.fixtures.installation_database import TLSDatabaseFixture, synthetic_payload

from ai_support.db.domain_installation_originals import insert_original, observe_original
from ai_support.db.domain_installation_schema import verify_schema
from ai_support.deployment_control.installation_database_child import (
    transaction as database_transaction,
)
from ai_support.deployment_control.installation_schema_child import (
    transaction as schema_transaction,
)

pytestmark = pytest.mark.local_network


@pytest.fixture(scope="module", params=["knowledge_db", "memory_db"])
def domain_schema(request):
    with TLSDatabaseFixture(migrate_schemas=False) as database:
        domain = request.param
        payload = synthetic_payload(database, domain=domain)
        with psycopg.connect(database.migration_urls[domain], autocommit=True) as connection:
            assert (
                schema_transaction(connection, "preflight", payload, None, monotonic() + 20)
                == "absent"
            )
            assert (
                schema_transaction(connection, "create", payload, None, monotonic() + 20)
                == "present"
            )
        assert database.observe(
            "SELECT count(*) FROM aep.domain_installation_originals", domain=domain
        ) == [(0,)]
        assert database.observe(
            "SELECT count(*) FROM pg_class WHERE relnamespace='aep'::regnamespace AND relname IN ('local_platforms','local_journal_pins')",
            domain=domain,
        ) == [(0,)]
        yield database, domain, payload


@pytest.mark.parametrize("fault", ["recovery", "pin_uid", "genesis"])
def test_pristine_domain_schema_then_separate_original(domain_schema, fault):
    database, domain, payload = domain_schema
    with database.connect(domain) as connection, connection.transaction(force_rollback=True):
        verify_schema(connection, payload["binding"], payload["schema"])
        assert observe_original(connection, payload) == "absent"
        insert_original(connection, payload)
        assert observe_original(connection, payload) == "present"
        changed = deepcopy(payload)
        if fault == "recovery":
            changed["origin"]["identity"]["recovery_generation"] = "different-recovery"
        elif fault == "pin_uid":
            changed["origin"]["installation"]["pin_uid"] = "different-pin"
        else:
            changed["origin"]["installation"]["genesis_head"]["sha256"] = "f" * 64
        assert observe_original(connection, changed) == "unresolved"
        with pytest.raises(ValueError, match="not_absent"):
            insert_original(connection, payload)


@pytest.mark.parametrize("connection_kind", ["runtime", "other_domain"])
def test_wrong_role_or_domain_cannot_cross_fixed_sql_boundary(domain_schema, connection_kind):
    database, domain, payload = domain_schema
    if connection_kind == "runtime":
        address = database.runtime_urls[domain]
    else:
        other = "memory_db" if domain == "knowledge_db" else "knowledge_db"
        address = database.migration_urls[other]
    with psycopg.connect(address, autocommit=True) as connection, pytest.raises(ValueError):
        database_transaction(connection, "preflight", payload, monotonic() + 20)


@pytest.mark.parametrize(
    "fault",
    [
        "checksum",
        "schema_origin",
        "column",
        "nullability",
        "extra_table",
        "extra_function",
        "constraint",
        "not_enforced",
        "function_body",
        "disabled_guard",
        "replica_guard",
        "extra_guard",
        "runtime_grant",
        "column_grant",
        "public_grant",
        "rls",
        "policy",
        "fk",
        "disabled_fk",
        "ledger",
    ],
)
def test_full_catalog_or_original_drift_is_refused(domain_schema, fault):
    database, domain, payload = domain_schema
    if fault == "disabled_fk":
        with psycopg.connect(database.admin_url, dbname=domain) as administrator:
            trigger = administrator.execute(
                "SELECT t.tgname FROM pg_trigger t JOIN pg_constraint c ON c.oid=t.tgconstraint "
                "WHERE c.conrelid='aep.domain_installation_originals'::regclass "
                "AND c.conname='domain_original_schema' AND t.tgrelid=c.conrelid ORDER BY t.tgname LIMIT 1"
            ).fetchone()[0]
            administrator.execute(
                sql.SQL("ALTER TABLE aep.domain_installation_originals DISABLE TRIGGER {}").format(
                    sql.Identifier(trigger)
                )
            )
        try:
            with database.connect(domain) as connection, pytest.raises(ValueError):
                verify_schema(connection, payload["binding"], payload["schema"])
        finally:
            with psycopg.connect(database.admin_url, dbname=domain) as administrator:
                administrator.execute(
                    sql.SQL(
                        "ALTER TABLE aep.domain_installation_originals ENABLE TRIGGER {}"
                    ).format(sql.Identifier(trigger))
                )
        return
    with database.connect(domain) as connection, connection.transaction(force_rollback=True):
        if fault == "checksum":
            changed = deepcopy(payload["schema"])
            changed["units"][0]["checksum"] = "0" * 64
            with pytest.raises(ValueError):
                verify_schema(connection, payload["binding"], changed)
            return
        if fault == "schema_origin":
            changed = deepcopy(payload["schema"])
            changed["origin"]["authority_sha256"] = "0" * 64
            with pytest.raises(ValueError):
                verify_schema(connection, payload["binding"], changed)
            return
        statements = {
            "column": "ALTER TABLE aep.domain_schema_origin ADD COLUMN extra text",
            "nullability": "ALTER TABLE aep.domain_installation_originals ALTER COLUMN origin_bytes DROP NOT NULL",
            "extra_table": "CREATE TABLE aep.extra (id integer)",
            "extra_function": "CREATE FUNCTION aep.extra() RETURNS integer LANGUAGE sql AS 'SELECT 1'",
            "constraint": "ALTER TABLE aep.domain_installation_originals DROP CONSTRAINT domain_original_origin_digest",
            "not_enforced": "ALTER TABLE aep.domain_installation_originals ALTER CONSTRAINT domain_original_schema NOT ENFORCED",
            "function_body": "CREATE OR REPLACE FUNCTION aep.domain_original_guard() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS 'BEGIN RETURN NEW; END'",
            "disabled_guard": "ALTER TABLE aep.domain_installation_originals DISABLE TRIGGER immutable",
            "replica_guard": "ALTER TABLE aep.domain_installation_originals ENABLE REPLICA TRIGGER immutable",
            "extra_guard": "CREATE TRIGGER extra BEFORE INSERT ON aep.domain_installation_originals FOR EACH ROW EXECUTE FUNCTION aep.domain_original_guard()",
            "public_grant": "GRANT SELECT ON aep.domain_installation_originals TO PUBLIC",
            "rls": "ALTER TABLE aep.domain_records NO FORCE ROW LEVEL SECURITY",
            "policy": "ALTER POLICY scoped ON aep.domain_records USING (true)",
            "fk": "ALTER TABLE aep.domain_installation_originals DROP CONSTRAINT domain_original_schema",
            "ledger": "ALTER TABLE aep.domain_migration_checksums DROP CONSTRAINT domain_checksum_version",
        }
        if fault in {"runtime_grant", "column_grant"}:
            privilege = sql.SQL("INSERT" if fault == "runtime_grant" else "SELECT(origin_bytes)")
            connection.execute(
                sql.SQL("GRANT {} ON aep.domain_installation_originals TO {}").format(
                    privilege, sql.Identifier(payload["binding"]["runtime_role"])
                )
            )
        else:
            connection.execute(statements[fault])
        with pytest.raises(ValueError):
            verify_schema(connection, payload["binding"], payload["schema"])


@pytest.mark.parametrize(
    "table", ["domain_migration_checksums", "domain_schema_origin", "domain_installation_originals"]
)
@pytest.mark.parametrize("operation", ["UPDATE", "DELETE", "TRUNCATE"])
def test_metadata_is_immutable_even_for_original_owner(domain_schema, table, operation):
    database, domain, payload = domain_schema
    with database.connect(domain) as connection, connection.transaction(force_rollback=True):
        insert_original(connection, payload)
        with pytest.raises(psycopg.Error), connection.transaction():
            target = sql.Identifier("aep", table)
            if operation == "UPDATE":
                column = "checksum" if table == "domain_migration_checksums" else "origin"
                connection.execute(
                    sql.SQL("UPDATE {} SET {}={}").format(
                        target, sql.Identifier(column), sql.Identifier(column)
                    )
                )
            else:
                connection.execute(
                    sql.SQL(operation + (" FROM " if operation == "DELETE" else " ") + "{}").format(
                        target
                    )
                )


def test_runtime_cannot_insert_or_read_custody(domain_schema):
    database, domain, _ = domain_schema
    with database.connect(domain, runtime=True) as connection:
        for statement in (
            "SELECT origin FROM aep.domain_schema_origin",
            "INSERT INTO aep.domain_installation_originals DEFAULT VALUES",
            "TRUNCATE aep.domain_schema_origin",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege), connection.transaction():
                connection.execute(statement)


def test_existing_schema_is_never_recreated(domain_schema):
    database, domain, payload = domain_schema
    with psycopg.connect(database.migration_urls[domain], autocommit=True) as connection:
        for mode in ("preflight", "create"):
            with pytest.raises(ValueError):
                schema_transaction(connection, mode, payload, None, monotonic() + 20)
        assert (
            schema_transaction(connection, "observe", payload, None, monotonic() + 20) == "present"
        )
        assert database_transaction(connection, "preflight", payload, monotonic() + 20) == "absent"


@pytest.mark.parametrize("domain", ["knowledge_db", "memory_db"])
def test_unknown_preexisting_schema_is_not_adopted_or_repaired(domain):
    with TLSDatabaseFixture(migrate_schemas=False) as database:
        payload = synthetic_payload(database, domain=domain)
        with database.connect(domain) as connection:
            connection.execute("CREATE SCHEMA aep")
            connection.execute("CREATE TABLE aep.unproven (id integer)")
        with psycopg.connect(database.migration_urls[domain], autocommit=True) as connection:
            for mode in ("preflight", "create", "observe"):
                with pytest.raises(ValueError):
                    schema_transaction(connection, mode, payload, None, monotonic() + 20)
        assert database.observe(
            "SELECT relname FROM pg_class WHERE relnamespace='aep'::regnamespace",
            domain=domain,
        ) == [("unproven",)]
