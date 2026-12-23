"""Real M57 predecessor, M58 transactional rollback/replay and catalog faults.

Declared fixture/fault mutations are separate from the product migration and
fresh-schema observation; these tests make no deployment provenance claim.
"""

import pytest
from psycopg import sql
from tests.integration.backend import test_credential_connections as connections
from tests.integration.backend import test_installation_schema as installation
from tests.integration.migration_support import migration_module

from ai_support.db.migrate import migrate
from ai_support.db.migration_inventory import application_inventory
from ai_support.repositories.migration import migrate_repository_bindings
from ai_support.repositories.schema import verify_schema

pytestmark = pytest.mark.local_network
protocol = connections.protocol
schema = installation.schema


@pytest.fixture
def database(monkeypatch):
    # Freeze the declared M57 predecessor; later migrations are outside this trial.
    for unit in application_inventory():
        if unit.version >= 58:
            name = unit.entrypoint.split(":")[1]
            monkeypatch.setattr(migration_module(name), name, lambda *_: None)
    with connections.ObservedDatabase() as result:
        yield result


@pytest.mark.parametrize("populated", [False, True])
def test_atomic_migration_rollback_then_exact_replay(protocol, database, monkeypatch, populated):
    if populated:
        assert connections.create(protocol).status_code == 201
    before = connections.effects(protocol)
    assert database.observe("SELECT max(version) FROM aep.application_migrations") == [(57,)]
    predecessor = database.observe(
        "SELECT row_to_json(r) FROM aep.credential_connections r WHERE tenant_id=%s ORDER BY connection_id",
        (protocol.tenant,),
    )

    class Fault:
        def __init__(self, db):
            self.db = db

        def execute(self, statement, *args):
            text = (
                statement.as_string(self.db) if isinstance(statement, sql.Composable) else statement
            )
            if 'INSERT INTO "aep"."application_migrations"(version) VALUES (58)' in text:
                raise RuntimeError("Injected M58 failure before ledger")
            return self.db.execute(statement, *args)

    monkeypatch.setattr(
        migration_module("migrate_repository_bindings"),
        "migrate_repository_bindings",
        lambda db, ledger, runtime: migrate_repository_bindings(Fault(db), ledger, runtime),
    )
    with pytest.raises(RuntimeError, match="Injected M58 failure"):
        migrate(database.migration_urls, database.bindings)
    assert database.observe(
        "SELECT to_regclass('aep.repository_heads'),to_regclass('aep.repository_revisions'),to_regprocedure('aep.repository_revision_guard()')"
    ) == [(None, None, None)]
    assert database.observe("SELECT max(version) FROM aep.application_migrations") == [(57,)]
    assert connections.effects(protocol) == before
    monkeypatch.setattr(
        migration_module("migrate_repository_bindings"),
        "migrate_repository_bindings",
        migrate_repository_bindings,
    )
    migrate(database.migration_urls, database.bindings)
    migrate(database.migration_urls, database.bindings)
    binding = database.bindings["application"]
    with database.connect() as db:
        verify_schema(db, binding["owner_role"], binding["runtime_role"])
    assert database.observe("SELECT version FROM aep.application_migrations ORDER BY version") == [
        (i,) for i in range(1, 59)
    ]
    assert (
        database.observe(
            "SELECT row_to_json(r) FROM aep.credential_connections r WHERE tenant_id=%s ORDER BY connection_id",
            (protocol.tenant,),
        )
        == predecessor
    )
    assert connections.effects(protocol) == before


@pytest.mark.parametrize(
    "fault",
    [
        "unforced",
        "policy",
        "column",
        "default",
        "runtime_write",
        "public_read",
        "runtime_execute",
        "function",
        "definer",
        "search_path",
        "revision_constraint",
        "foreign_key",
        "index",
        "disabled_guard",
        "conditional_guard",
        "missing_truncate",
        "constraint_deferral",
    ],
)
def test_exact_repository_catalog_drift_blocks_authenticated_anchor(schema, tmp_path, fault):
    database, payload = schema
    binding = payload["binding"]
    with database.connect() as db:
        if fault == "unforced":
            db.execute("ALTER TABLE aep.repository_revisions NO FORCE ROW LEVEL SECURITY")
        elif fault == "policy":
            db.execute("ALTER POLICY scoped ON aep.repository_revisions USING (true)")
        elif fault == "column":
            db.execute("ALTER TABLE aep.repository_revisions ADD COLUMN extra text")
        elif fault == "default":
            db.execute("ALTER TABLE aep.repository_revisions ALTER COLUMN revision SET DEFAULT 1")
        elif fault == "runtime_write":
            db.execute(
                sql.SQL("GRANT UPDATE(record) ON aep.repository_revisions TO {}").format(
                    sql.Identifier(binding["runtime_role"])
                )
            )
        elif fault == "public_read":
            db.execute("GRANT SELECT ON aep.repository_heads TO PUBLIC")
        elif fault == "runtime_execute":
            db.execute(
                sql.SQL("GRANT EXECUTE ON FUNCTION aep.repository_revision_guard() TO {}").format(
                    sql.Identifier(binding["runtime_role"])
                )
            )
        elif fault == "function":
            db.execute(
                "CREATE OR REPLACE FUNCTION aep.repository_revision_guard() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$ BEGIN RETURN NEW; END $$"
            )
        elif fault == "definer":
            db.execute("ALTER FUNCTION aep.repository_revision_guard() SECURITY DEFINER")
        elif fault == "search_path":
            db.execute("ALTER FUNCTION aep.repository_revision_guard() SET search_path=public")
        elif fault == "revision_constraint":
            db.execute(
                "ALTER TABLE aep.repository_revisions DROP CONSTRAINT repository_revision_number"
            )
        elif fault == "foreign_key":
            db.execute(
                "ALTER TABLE aep.repository_revisions DROP CONSTRAINT repository_revision_transport"
            )
        elif fault == "index":
            db.execute("DROP INDEX aep.repository_page")
            db.execute("CREATE INDEX repository_page ON aep.repository_heads(page_key)")
        elif fault == "disabled_guard":
            db.execute(
                "ALTER TABLE aep.repository_revisions DISABLE TRIGGER repository_revision_guard"
            )
        elif fault == "conditional_guard":
            db.execute("DROP TRIGGER repository_revision_guard ON aep.repository_revisions")
            db.execute(
                "CREATE TRIGGER repository_revision_guard BEFORE INSERT OR UPDATE OR DELETE ON aep.repository_revisions FOR EACH ROW WHEN (false) EXECUTE FUNCTION aep.repository_revision_guard()"
            )
        elif fault == "missing_truncate":
            db.execute("DROP TRIGGER repository_revision_truncate ON aep.repository_revisions")
        else:
            db.execute("DROP TRIGGER repository_revision_committed ON aep.repository_revisions")
            db.execute(
                "CREATE CONSTRAINT TRIGGER repository_revision_committed AFTER INSERT ON aep.repository_revisions NOT DEFERRABLE FOR EACH ROW EXECUTE FUNCTION aep.repository_committed_guard()"
            )
    assert installation.observe_anchor(schema, tmp_path) == "unresolved"
