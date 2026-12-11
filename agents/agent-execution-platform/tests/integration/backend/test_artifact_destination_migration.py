"""Real M58 predecessor, M59 transactional rollback/replay and catalog faults.

Declared fixture/fault mutations are separate from the product migration and
fresh-schema observation; these tests make no deployment provenance claim.
"""

import pytest
from psycopg import sql
from tests.integration.backend import test_credential_connections as connections
from tests.integration.backend import test_installation_schema as installation
from tests.integration.migration_support import migration_module

from ai_support.artifact_destinations.migration import migrate_artifact_destinations
from ai_support.artifact_destinations.schema import verify_schema
from ai_support.db.migrate import migrate
from ai_support.db.migration_inventory import application_inventory

pytestmark = pytest.mark.local_network
protocol = connections.protocol
schema = installation.schema


@pytest.fixture
def database(monkeypatch):
    # Freeze M58: this historical trial never executes later migrations.
    for unit in application_inventory():
        if unit.version >= 59:
            name = unit.entrypoint.split(":")[1]
            monkeypatch.setattr(migration_module(name), name, lambda *_: None)
    with connections.ObservedDatabase() as result:
        yield result


@pytest.mark.parametrize("populated", [False, True])
def test_atomic_migration_rollback_then_exact_replay(protocol, database, monkeypatch, populated):
    if populated:
        assert connections.create(protocol).status_code == 201
    before = connections.effects(protocol)
    assert database.observe("SELECT max(version) FROM aep.application_migrations") == [(58,)]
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
            if 'INSERT INTO "aep"."application_migrations"(version) VALUES (59)' in text:
                raise RuntimeError("Injected M59 failure before ledger")
            return self.db.execute(statement, *args)

    monkeypatch.setattr(
        migration_module("migrate_artifact_destinations"),
        "migrate_artifact_destinations",
        lambda db, ledger, runtime: migrate_artifact_destinations(Fault(db), ledger, runtime),
    )
    with pytest.raises(RuntimeError, match="Injected M59 failure"):
        migrate(database.migration_urls, database.bindings)
    assert database.observe(
        "SELECT to_regclass('aep.artifact_destination_heads'),to_regclass('aep.artifact_destination_revisions'),to_regprocedure('aep.artifact_destination_revision_guard()')"
    ) == [(None, None, None)]
    assert database.observe("SELECT max(version) FROM aep.application_migrations") == [(58,)]
    assert connections.effects(protocol) == before
    monkeypatch.setattr(
        migration_module("migrate_artifact_destinations"),
        "migrate_artifact_destinations",
        migrate_artifact_destinations,
    )
    migrate(database.migration_urls, database.bindings)
    migrate(database.migration_urls, database.bindings)
    binding = database.bindings["application"]
    with database.connect() as db:
        verify_schema(db, binding["owner_role"], binding["runtime_role"])
    assert database.observe("SELECT version FROM aep.application_migrations ORDER BY version") == [
        (i,) for i in range(1, 60)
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
def test_exact_artifact_destination_catalog_drift_blocks_authenticated_anchor(
    schema, tmp_path, fault
):
    database, payload = schema
    binding = payload["binding"]
    with database.connect() as db:
        if fault == "unforced":
            db.execute("ALTER TABLE aep.artifact_destination_revisions NO FORCE ROW LEVEL SECURITY")
        elif fault == "policy":
            db.execute("ALTER POLICY scoped ON aep.artifact_destination_revisions USING (true)")
        elif fault == "column":
            db.execute("ALTER TABLE aep.artifact_destination_revisions ADD COLUMN extra text")
        elif fault == "default":
            db.execute(
                "ALTER TABLE aep.artifact_destination_revisions ALTER COLUMN revision SET DEFAULT 1"
            )
        elif fault == "runtime_write":
            db.execute(
                sql.SQL("GRANT UPDATE(record) ON aep.artifact_destination_revisions TO {}").format(
                    sql.Identifier(binding["runtime_role"])
                )
            )
        elif fault == "public_read":
            db.execute("GRANT SELECT ON aep.artifact_destination_heads TO PUBLIC")
        elif fault == "runtime_execute":
            db.execute(
                sql.SQL(
                    "GRANT EXECUTE ON FUNCTION aep.artifact_destination_revision_guard() TO {}"
                ).format(sql.Identifier(binding["runtime_role"]))
            )
        elif fault == "function":
            db.execute(
                "CREATE OR REPLACE FUNCTION aep.artifact_destination_revision_guard() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$ BEGIN RETURN NEW; END $$"
            )
        elif fault == "definer":
            db.execute("ALTER FUNCTION aep.artifact_destination_revision_guard() SECURITY DEFINER")
        elif fault == "search_path":
            db.execute(
                "ALTER FUNCTION aep.artifact_destination_revision_guard() SET search_path=public"
            )
        elif fault == "revision_constraint":
            db.execute(
                "ALTER TABLE aep.artifact_destination_revisions DROP CONSTRAINT artifact_destination_revision_number"
            )
        elif fault == "foreign_key":
            db.execute(
                "ALTER TABLE aep.artifact_destination_revisions DROP CONSTRAINT artifact_destination_revision_transport"
            )
        elif fault == "index":
            db.execute("DROP INDEX aep.artifact_destination_page")
            db.execute(
                "CREATE INDEX artifact_destination_page ON aep.artifact_destination_heads(page_key)"
            )
        elif fault == "disabled_guard":
            db.execute(
                "ALTER TABLE aep.artifact_destination_revisions DISABLE TRIGGER artifact_destination_revision_guard"
            )
        elif fault == "conditional_guard":
            db.execute(
                "DROP TRIGGER artifact_destination_revision_guard ON aep.artifact_destination_revisions"
            )
            db.execute(
                "CREATE TRIGGER artifact_destination_revision_guard BEFORE INSERT OR UPDATE OR DELETE ON aep.artifact_destination_revisions FOR EACH ROW WHEN (false) EXECUTE FUNCTION aep.artifact_destination_revision_guard()"
            )
        elif fault == "missing_truncate":
            db.execute(
                "DROP TRIGGER artifact_destination_revision_truncate ON aep.artifact_destination_revisions"
            )
        else:
            db.execute(
                "DROP TRIGGER artifact_destination_revision_committed ON aep.artifact_destination_revisions"
            )
            db.execute(
                "CREATE CONSTRAINT TRIGGER artifact_destination_revision_committed AFTER INSERT ON aep.artifact_destination_revisions NOT DEFERRABLE FOR EACH ROW EXECUTE FUNCTION aep.artifact_destination_committed_guard()"
            )
    assert installation.observe_anchor(schema, tmp_path) == "unresolved"
