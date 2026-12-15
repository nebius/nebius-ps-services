"""Ordinary PostgreSQL M69 mechanics; no writer, enrollment or signed-runtime proof."""

import hashlib
import importlib
from unittest.mock import patch

import psycopg
import pytest
from psycopg import sql
from tests.integration.backend.test_domain_enrollment_forward import OwnedDatabase

from ai_support.agents.invocation_predecessor_schema import (
    verify_migration_catalog as verify_m68_catalog,
)
from ai_support.db.migration_inventory import application_inventory
from ai_support.deployment_control import c10_accounting_migration as migration
from ai_support.deployment_control.c10_accounting_catalog import _catalog
from ai_support.deployment_control.c10_accounting_predecessor_schema import (
    verify_migration_catalog,
)

pytestmark = pytest.mark.local_network
LEDGER = sql.Identifier("aep", "application_migrations")


def versions(database):
    return database.observe(
        "SELECT version,applied_at FROM aep.application_migrations ORDER BY version"
    )


def retained(database):
    return {
        name: hashlib.sha256(
            repr(
                database.observe("SELECT row_to_json(r)::text FROM aep." + name + " r ORDER BY 1")
            ).encode()
        ).hexdigest()
        for name in (
            "project_model_operations",
            "configuration_evidence",
            "domain_enrollment_head",
            "domain_enrollment_operations",
            "domain_enrollment_tail",
        )
    }


def _historical_m69(connection, ledger, binding):
    # Exact original M69 cohort, never the latest dispatcher followed by M69.
    for unit in application_inventory()[:69]:
        module, name = unit.entrypoint.split(":")
        getattr(importlib.import_module(module), name)(connection, ledger, binding["runtime_role"])
    verify_migration_catalog(connection, binding)


def _migrate_m69(database):
    with database.connect() as connection:
        migration.migrate_c10_accounting(
            connection, LEDGER, database.bindings["application"]["runtime_role"]
        )


@pytest.fixture(scope="module")
def current():
    database = OwnedDatabase()
    try:
        with patch("ai_support.db.migrate.migrate_application", _historical_m69):
            database.__enter__()
        yield database
    finally:
        database.close()


@pytest.fixture
def predecessor(monkeypatch):
    resource = OwnedDatabase()

    def historical(connection, ledger, binding):
        # Explicit original M68 setup; the product M69 trial starts afterward.
        for unit in application_inventory()[:68]:
            module, name = unit.entrypoint.split(":")
            getattr(importlib.import_module(module), name)(
                connection, ledger, binding["runtime_role"]
            )
        verify_m68_catalog(connection, binding)
        assert connection.execute(
            sql.SQL("SELECT version FROM {} ORDER BY version").format(ledger)
        ).fetchall() == [(n,) for n in range(1, 69)]

    try:
        with monkeypatch.context() as setup:
            setup.setattr(
                importlib.import_module("ai_support.db.migrate"), "migrate_application", historical
            )
            resource.__enter__()
        yield resource
    finally:
        resource.close()
        assert (
            resource.container_id is None and not resource.volume_ids and resource.temporary is None
        )


def test_fresh_ordinary_catalog_and_independent_policy_oracle(current):
    assert [row[0] for row in versions(current)] == list(range(1, 70))
    selected = current.bindings["application"]
    assert current.observe(
        "SELECT polcmd,polpermissive,polroles=ARRAY[(SELECT oid FROM pg_roles WHERE rolname=%s)],pg_get_expr(polqual,polrelid),polwithcheck IS NULL FROM pg_policy WHERE polrelid='aep.project_model_operations'::regclass AND polname='c10_accounting_original'",
        (selected["owner_role"],),
    ) == [("r", True, True, "(SESSION_USER = '" + selected["migration_role"] + "'::name)", True)]
    assert current.observe(
        "SELECT relrowsecurity,relforcerowsecurity FROM pg_class WHERE oid='aep.configuration_evidence'::regclass"
    ) == [(False, False)]
    with current.connect() as connection:
        verify_migration_catalog(connection, selected)
    for domain in ("knowledge_db", "memory_db"):
        assert current.observe(
            "SELECT max(version) FROM aep." + domain.removesuffix("_db") + "_migrations",
            domain=domain,
        ) == [(3,)]


def test_m68_upgrade_and_exact_replay_preserve_rows(predecessor, monkeypatch):
    database = predecessor
    before, rows = versions(database), retained(database)
    _migrate_m69(database)
    after = versions(database)
    assert after[:-1] == before and after[-1][0] == 69
    assert retained(database) == rows
    monkeypatch.setattr(
        migration, "create_c10_accounting_schema", lambda *_: pytest.fail("replay issued DDL")
    )
    with database.connect() as connection:
        migration.migrate_c10_accounting(
            connection, LEDGER, database.bindings["application"]["runtime_role"]
        )
    _migrate_m69(database)
    assert versions(database) == after and retained(database) == rows


@pytest.mark.parametrize("fault", ["catalog", "ledger", "outer"])
def test_late_failure_preserves_actual_predecessor_then_retry(predecessor, monkeypatch, fault):
    database = predecessor
    before, rows = versions(database), retained(database)
    with database.connect() as connection:
        connection.execute("SET LOCAL search_path=pg_catalog")
        original_catalog = _catalog(connection, database.bindings["application"])
    actual = migration.verify_migration_catalog

    def reject(connection, binding):
        actual(connection, binding)
        raise RuntimeError("declared late catalog refusal")

    class LedgerFault:
        def __init__(self, connection):
            self.connection = connection

        def __getattr__(self, name):
            return getattr(self.connection, name)

        def execute(self, statement, *args, **kwargs):
            text = (
                statement.as_string(self.connection)
                if isinstance(statement, sql.Composable)
                else statement
            )
            if text.startswith("INSERT INTO") and "application_migrations" in text:
                raise RuntimeError("declared ledger refusal")
            return self.connection.execute(statement, *args, **kwargs)

    with monkeypatch.context() as injected:
        if fault == "catalog":
            injected.setattr(migration, "verify_migration_catalog", reject)
        if fault == "outer":
            with (
                pytest.raises(RuntimeError, match="declared caller rollback"),
                database.connect() as connection,
            ):
                migration.migrate_c10_accounting(
                    connection, LEDGER, database.bindings["application"]["runtime_role"]
                )
                raise RuntimeError("declared caller rollback")
        else:
            # The caller catches a Python failure and commits; the migration's
            # own savepoint must already have removed all three declarations.
            with database.connect() as connection, pytest.raises(RuntimeError, match="declared"):
                migration.migrate_c10_accounting(
                    LedgerFault(connection) if fault == "ledger" else connection,
                    LEDGER,
                    database.bindings["application"]["runtime_role"],
                )
    assert versions(database) == before and retained(database) == rows
    with database.connect() as connection:
        connection.execute("SET LOCAL search_path=pg_catalog")
        assert _catalog(connection, database.bindings["application"]) == original_catalog
    _migrate_m69(database)
    assert versions(database)[:-1] == before


@pytest.mark.parametrize(
    "statement",
    [
        "DROP POLICY c10_accounting_original ON aep.project_model_operations",
        "ALTER POLICY c10_accounting_original ON aep.project_model_operations USING (true)",
        "ALTER POLICY c10_accounting_original ON aep.project_model_operations TO PUBLIC",
        "DROP POLICY c10_accounting_original ON aep.project_model_operations; CREATE POLICY c10_accounting_original ON aep.project_model_operations AS RESTRICTIVE FOR SELECT USING (true)",
        "DROP POLICY c10_accounting_original ON aep.project_model_operations; CREATE POLICY c10_accounting_original ON aep.project_model_operations FOR ALL USING (true) WITH CHECK (true)",
        "ALTER TABLE aep.project_model_operations NO FORCE ROW LEVEL SECURITY",
        "ALTER TABLE aep.project_model_operations DISABLE ROW LEVEL SECURITY",
        "ALTER TABLE aep.configuration_evidence ENABLE ROW LEVEL SECURITY",
        "ALTER TABLE aep.project_model_operations DISABLE TRIGGER model_operation_guard",
        "ALTER TABLE aep.configuration_evidence DISABLE TRIGGER immutable",
        "ALTER TABLE aep.project_model_operations DISABLE TRIGGER enrollment_guard",
        "DROP TRIGGER enrollment_guard ON aep.configuration_evidence",
        "DROP TRIGGER enrollment_guard ON aep.configuration_evidence; CREATE TRIGGER enrollment_guard BEFORE UPDATE ON aep.configuration_evidence FOR EACH ROW EXECUTE FUNCTION aep.enrollment_source_guard()",
        "DROP TRIGGER enrollment_guard ON aep.project_model_operations; CREATE TRIGGER enrollment_guard BEFORE UPDATE ON aep.project_model_operations FOR EACH STATEMENT EXECUTE FUNCTION aep.enrollment_source_guard('unexpected')",
        "CREATE POLICY extra ON aep.project_model_operations USING (true)",
        "ALTER TABLE aep.project_model_operations ADD COLUMN surprise text",
        "ALTER TABLE aep.configuration_evidence ALTER COLUMN raw_payload DROP NOT NULL",
        "ALTER TABLE aep.configuration_evidence DROP CONSTRAINT configuration_evidence_check",
        "ALTER TABLE aep.project_model_operations DROP CONSTRAINT project_model_operations_context_bytes_check",
        "ALTER TABLE aep.project_model_operations DROP CONSTRAINT project_model_operations_tenant_id_principal_id_fkey",
        "ALTER POLICY scoped ON aep.project_model_operations USING (true)",
        "ALTER FUNCTION aep.guard_model_operation() SET search_path=public",
        "CREATE INDEX surprise ON aep.project_model_operations(state)",
        "GRANT SELECT ON aep.configuration_evidence TO PUBLIC",
        "GRANT UPDATE ON aep.project_model_operations TO PUBLIC",
        "ALTER FUNCTION aep.guard_configuration_evidence() SECURITY DEFINER",
    ],
)
def test_catalog_drift_refuses_replay_and_rolls_back(current, statement):
    before = versions(current)
    with pytest.raises((ValueError, psycopg.Error)), current.connect() as connection:
        connection.execute(statement)
        migration.migrate_c10_accounting(
            connection, LEDGER, current.bindings["application"]["runtime_role"]
        )
    assert versions(current) == before


@pytest.mark.parametrize(
    "fault",
    [
        "runtime_grant",
        "runtime_column",
        "runtime_function",
        "wrong_session_policy",
        "wrong_policy_role",
    ],
)
def test_identity_and_grant_drift_refuse(current, fault):
    binding = current.bindings["application"]
    runtime = sql.Identifier(binding["runtime_role"])
    statements = {
        "runtime_grant": sql.SQL("GRANT UPDATE ON aep.project_model_operations TO {}").format(
            runtime
        ),
        "runtime_column": sql.SQL(
            "GRANT SELECT(metadata) ON aep.configuration_evidence TO {}"
        ).format(runtime),
        "runtime_function": sql.SQL(
            "GRANT EXECUTE ON FUNCTION aep.guard_configuration_evidence() TO {}"
        ).format(runtime),
        "wrong_session_policy": sql.SQL(
            "ALTER POLICY c10_accounting_original ON aep.project_model_operations USING (SESSION_USER = {}::name)"
        ).format(sql.Literal(binding["runtime_role"])),
        "wrong_policy_role": sql.SQL(
            "ALTER POLICY c10_accounting_original ON aep.project_model_operations TO {}"
        ).format(runtime),
    }
    with pytest.raises(ValueError), current.connect() as connection:
        connection.execute(statements[fault])
        migration.migrate_c10_accounting(connection, LEDGER, binding["runtime_role"])


@pytest.mark.parametrize("table", ["project_model_operations", "configuration_evidence"])
def test_unsupported_source_writes_still_refuse(current, table):
    before = retained(current)
    with pytest.raises(psycopg.Error, match="domain_enrollment"), current.connect() as connection:
        connection.execute(
            sql.SQL("UPDATE aep.{} SET operation_id=operation_id WHERE false").format(
                sql.Identifier(table)
            )
        )
    assert retained(current) == before


@pytest.mark.parametrize(
    "table",
    [
        "project_model_qualifications",
        "project_model_disablement_audit",
        "project_model_disablement_outbox",
    ],
)
@pytest.mark.parametrize("change", ["DROP CONSTRAINT", "ALTER CONSTRAINT"])
def test_incoming_foreign_keys_cannot_disappear_or_change(current, table, change):
    with current.connect() as connection:
        try:
            constraints = connection.execute(
                "SELECT conname FROM pg_constraint WHERE conrelid=%s::regclass "
                "AND confrelid='aep.project_model_operations'::regclass AND contype='f'",
                ("aep." + table,),
            ).fetchall()
            assert len(constraints) == 1
            connection.execute(
                sql.SQL("ALTER TABLE aep.{} {} {} {}").format(
                    sql.Identifier(table),
                    sql.SQL(change),
                    sql.Identifier(constraints[0][0]),
                    sql.SQL(
                        "DEFERRABLE INITIALLY DEFERRED" if change == "ALTER CONSTRAINT" else ""
                    ),
                )
            )
            with pytest.raises(ValueError, match="c10_accounting_schema"):
                migration.migrate_c10_accounting(
                    connection, LEDGER, current.bindings["application"]["runtime_role"]
                )
        finally:
            connection.rollback()


def test_incoming_foreign_key_drift_refuses_before_upgrade(predecessor, monkeypatch):
    monkeypatch.setattr(
        migration, "create_c10_accounting_schema", lambda *_: pytest.fail("drift reached DDL")
    )
    with predecessor.connect() as connection:
        try:
            constraints = connection.execute(
                "SELECT conname FROM pg_constraint WHERE conrelid='aep.project_model_qualifications'::regclass "
                "AND confrelid='aep.project_model_operations'::regclass AND contype='f'"
            ).fetchall()
            assert len(constraints) == 1
            connection.execute(
                sql.SQL("ALTER TABLE aep.project_model_qualifications DROP CONSTRAINT {}").format(
                    sql.Identifier(constraints[0][0])
                )
            )
            with pytest.raises(ValueError, match="c10_accounting_schema"):
                migration.migrate_c10_accounting(
                    connection, LEDGER, predecessor.bindings["application"]["runtime_role"]
                )
        finally:
            connection.rollback()


@pytest.mark.parametrize("fault", ["missing", "ahead", "wrong_ledger", "runtime", "wrong_domain"])
def test_wrong_prefix_or_identity_refuses_before_ddl(current, fault, monkeypatch):
    monkeypatch.setattr(
        migration,
        "create_c10_accounting_schema",
        lambda *_: pytest.fail("invalid admission reached DDL"),
    )
    domain = "knowledge_db" if fault == "wrong_domain" else "application_db"
    with (
        pytest.raises((ValueError, psycopg.Error)),
        current.connect(domain, runtime=fault == "runtime") as connection,
    ):
        if fault == "missing":
            connection.execute("DELETE FROM aep.application_migrations WHERE version=67")
        if fault == "ahead":
            connection.execute("INSERT INTO aep.application_migrations(version) VALUES (70)")
        migration.migrate_c10_accounting(
            connection,
            sql.Identifier("aep", "domain_enrollment_head") if fault == "wrong_ledger" else LEDGER,
            current.bindings[domain.removesuffix("_db")]["runtime_role"],
        )
