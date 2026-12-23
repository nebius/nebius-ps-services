"""Real M59 predecessor and M60 catalogs; no signed installation proof."""

import pytest
from psycopg import sql
from tests.integration.backend import test_credential_connections as connections
from tests.integration.backend import test_installation_schema as installation
from tests.integration.migration_support import migration_module

from ai_support.db import application_migrations
from ai_support.db.migrate import migrate
from ai_support.db.migration_inventory import application_inventory
from ai_support.native_profiles.change_migration import HEAD, HISTORY, migrate_configuration_changes
from ai_support.native_profiles.change_schema import verify_schema

pytestmark = pytest.mark.local_network
protocol = connections.protocol
schema = installation.schema


@pytest.fixture
def database(monkeypatch):
    # This is the explicit historical M60 cohort, not current M61 admission.
    cohort = tuple(unit for unit in application_inventory() if unit.version <= 60)
    monkeypatch.setattr(application_migrations, "application_inventory", lambda: cohort)
    monkeypatch.setattr(
        migration_module("migrate_configuration_changes"),
        "migrate_configuration_changes",
        lambda *_: None,
    )
    with connections.ObservedDatabase() as result:
        yield result


@pytest.mark.parametrize("populated", [False, True])
def test_m60_atomic_rollback_and_exact_replay_preserve_predecessor(
    protocol, database, monkeypatch, populated
):
    if populated:
        assert connections.create(protocol).status_code == 201
    before = connections.effects(protocol)
    assert database.observe("SELECT max(version) FROM aep.application_migrations") == [(59,)]

    class Fault:
        def __init__(self, connection):
            self.connection = connection

        def execute(self, statement, *parameters):
            text = (
                statement.as_string(self.connection)
                if isinstance(statement, sql.Composable)
                else statement
            )
            if 'INSERT INTO "aep"."application_migrations"(version) VALUES (60)' in text:
                raise RuntimeError("declared M60 ledger fault")
            return self.connection.execute(statement, *parameters)

    module = migration_module("migrate_configuration_changes")
    monkeypatch.setattr(
        module,
        "migrate_configuration_changes",
        lambda connection, ledger, runtime: migrate_configuration_changes(
            Fault(connection), ledger, runtime
        ),
    )
    with pytest.raises(RuntimeError, match="declared M60 ledger fault"):
        migrate(database.migration_urls, database.bindings)
    assert database.observe(
        "SELECT to_regclass(%s),to_regclass(%s),to_regprocedure('aep.configuration_change_revision_guard()')",
        ("aep." + HEAD, "aep." + HISTORY),
    ) == [(None, None, None)]
    assert database.observe("SELECT max(version) FROM aep.application_migrations") == [(59,)]
    assert connections.effects(protocol) == before
    monkeypatch.setattr(module, "migrate_configuration_changes", migrate_configuration_changes)
    migrate(database.migration_urls, database.bindings)
    migrate(database.migration_urls, database.bindings)
    binding = database.bindings["application"]
    with database.connect() as connection:
        verify_schema(connection, binding["owner_role"], binding["runtime_role"])
    assert database.observe("SELECT version FROM aep.application_migrations ORDER BY version") == [
        (number,) for number in range(1, 61)
    ]
    assert connections.effects(protocol) == before


@pytest.mark.parametrize(
    "fault",
    [
        "unforced",
        "policy",
        "column",
        "default",
        "runtime_table",
        "runtime_column",
        "public_column",
        "runtime_execute",
        "function",
        "definer",
        "search_path",
        "size_constraint",
        "foreign_key",
        "extra_index",
        "disabled_guard",
        "conditional_guard",
        "missing_truncate",
        "committed_guard",
    ],
)
def test_m60_exact_catalog_drift_blocks_original_anchor(schema, tmp_path, fault):
    database, payload = schema
    binding = payload["binding"]
    table = "aep." + HISTORY
    with database.connect() as connection:
        verify_schema(connection, binding["owner_role"], binding["runtime_role"])
        if fault == "unforced":
            connection.execute("ALTER TABLE " + table + " NO FORCE ROW LEVEL SECURITY")
        elif fault == "policy":
            connection.execute("ALTER POLICY scoped ON " + table + " USING (true)")
        elif fault == "column":
            connection.execute("ALTER TABLE " + table + " ADD COLUMN extra text")
        elif fault == "default":
            connection.execute("ALTER TABLE " + table + " ALTER COLUMN revision SET DEFAULT 1")
        elif fault == "runtime_table":
            connection.execute(
                sql.SQL("GRANT SELECT ON aep.{} TO {}").format(
                    sql.Identifier(HISTORY), sql.Identifier(binding["runtime_role"])
                )
            )
        elif fault == "runtime_column":
            connection.execute(
                sql.SQL("GRANT SELECT(metadata_bytes) ON aep.{} TO {}").format(
                    sql.Identifier(HISTORY), sql.Identifier(binding["runtime_role"])
                )
            )
        elif fault == "public_column":
            connection.execute("GRANT SELECT(intent_bytes) ON " + table + " TO PUBLIC")
        elif fault == "runtime_execute":
            connection.execute(
                sql.SQL(
                    "GRANT EXECUTE ON FUNCTION aep.configuration_change_revision_guard() TO {}"
                ).format(sql.Identifier(binding["runtime_role"]))
            )
        elif fault == "function":
            connection.execute(
                "CREATE OR REPLACE FUNCTION aep.configuration_change_revision_guard() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$ BEGIN RETURN NEW; END $$"
            )
        elif fault == "definer":
            connection.execute(
                "ALTER FUNCTION aep.configuration_change_revision_guard() SECURITY DEFINER"
            )
        elif fault == "search_path":
            connection.execute(
                "ALTER FUNCTION aep.configuration_change_revision_guard() SET search_path=public"
            )
        elif fault == "size_constraint":
            connection.execute(
                "ALTER TABLE " + table + " DROP CONSTRAINT configuration_change_intent_bytes"
            )
        elif fault == "foreign_key":
            connection.execute(
                "ALTER TABLE " + table + " DROP CONSTRAINT configuration_change_import"
            )
        elif fault == "extra_index":
            connection.execute(
                "CREATE INDEX unexpected_configuration_change_index ON " + table + "(principal_id)"
            )
        elif fault == "disabled_guard":
            connection.execute(
                "ALTER TABLE " + table + " DISABLE TRIGGER configuration_change_revision_guard"
            )
        elif fault == "conditional_guard":
            connection.execute("DROP TRIGGER configuration_change_revision_guard ON " + table)
            connection.execute(
                "CREATE TRIGGER configuration_change_revision_guard BEFORE INSERT OR UPDATE OR DELETE ON "
                + table
                + " FOR EACH ROW WHEN (false) EXECUTE FUNCTION aep.configuration_change_revision_guard()"
            )
        elif fault == "missing_truncate":
            connection.execute("DROP TRIGGER configuration_change_revision_truncate ON " + table)
        elif fault == "committed_guard":
            connection.execute("DROP TRIGGER configuration_change_committed ON " + table)
    assert installation.observe_anchor(schema, tmp_path) == "unresolved"
