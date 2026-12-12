"""Real M60/M61 SQL controls, authored for separate root-owned execution.

Fixture setup selects an explicit M60 predecessor. It never manufactures the new
policies or bypasses RLS. SQL behavior and installed original custody are distinct
from offline unit evidence; the existing seven original-owner trials stay separate.
"""

import pytest
from psycopg import sql
from psycopg.types.json import Jsonb
from tests.fixtures.foundation import DatabaseFixture
from tests.integration.backend.test_installation_schema import observe_anchor
from tests.integration.backend.test_installation_schema import schema as schema

from ai_support.db import application_migrations
from ai_support.db.allocation_inventory_migration import (
    TABLES,
    migrate_allocation_inventory,
    verify_policies,
)
from ai_support.db.migration_inventory import application_inventory

pytestmark = pytest.mark.local_network


@pytest.fixture
def predecessor(monkeypatch, record_property):
    # An explicit historical M60 cohort, never accepted as a current original install.
    cohort = tuple(unit for unit in application_inventory() if unit.version <= 60)
    monkeypatch.setattr(application_migrations, "application_inventory", lambda: cohort)
    with DatabaseFixture() as database:
        record_property("allocation_migration_fixture_directory", str(database.directory))
        record_property("allocation_migration_container", database.container_id)
        assert database.observe(
            "SELECT version FROM aep.application_migrations ORDER BY version"
        ) == [(i,) for i in range(1, 61)]
        yield database


def ledger(database):
    return sql.Identifier(*database.bindings["application"]["migration_ledger"].split("."))


def snapshot(database):
    """Independent all-relation policies/ACL/RLS observation, including untouched tables."""
    return {
        "relations": database.observe(
            "SELECT c.relname,c.relowner,c.relacl,c.relrowsecurity,c.relforcerowsecurity FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='aep' ORDER BY c.relname"
        ),
        "columns": database.observe(
            "SELECT c.relname,a.attname,a.attacl FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace JOIN pg_attribute a ON a.attrelid=c.oid WHERE n.nspname='aep' AND a.attnum>0 AND NOT a.attisdropped ORDER BY c.relname,a.attnum"
        ),
        "policies": database.observe(
            "SELECT c.relname,p.polname,p.polcmd,p.polroles,p.polpermissive,pg_get_expr(p.polqual,p.polrelid,false),pg_get_expr(p.polwithcheck,p.polrelid,false) FROM pg_policy p JOIN pg_class c ON c.oid=p.polrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='aep' ORDER BY c.relname,p.polname"
        ),
        "ledger": database.observe(
            "SELECT version,applied_at FROM aep.application_migrations ORDER BY version"
        ),
    }


def install(database, connection=None):
    if connection is not None:
        return migrate_allocation_inventory(
            connection, ledger(database), database.bindings["application"]["runtime_role"]
        )
    with database.connect() as opened:
        return install(database, opened)


def test_m61_atomic_rollback_exact_policy_addition_and_inert_replay(predecessor):
    database = predecessor
    before = snapshot(database)

    class FinalLedgerFailure:
        def __init__(self, connection):
            self.connection = connection

        def execute(self, statement, parameters=None):
            text = (
                statement.as_string(self.connection)
                if isinstance(statement, sql.Composable)
                else statement
            )
            if text.startswith('INSERT INTO "aep"."application_migrations"(version) VALUES (61)'):
                raise RuntimeError("declared M61 ledger failure")
            return self.connection.execute(statement, parameters)

    with (
        pytest.raises(RuntimeError, match="declared M61 ledger failure"),
        database.connect() as connection,
    ):
        install(database, FinalLedgerFailure(connection))
    assert snapshot(database) == before
    install(database)
    after = snapshot(database)
    assert after["relations"] == before["relations"] and after["columns"] == before["columns"]
    added = [row for row in after["policies"] if row not in before["policies"]]
    assert len(added) == 15 and [row[0] for row in added] == list(TABLES)
    assert [
        row for row in after["policies"] if row[1] != "allocation_inventory_original"
    ] == before["policies"]
    assert after["ledger"][:-1] == before["ledger"] and after["ledger"][-1][0] == 61
    binding = database.bindings["application"]
    with database.connect() as connection:
        verify_policies(connection, binding["owner_role"], binding["migration_role"])
    install(database)
    assert snapshot(database) == after


def test_m61_missing_predecessor_refuses_without_policy_effect(predecessor):
    before = snapshot(predecessor)
    with pytest.raises(ValueError), predecessor.connect() as connection:
        # Negative fixture state, rolled back with the refused product call.
        connection.execute("DELETE FROM aep.application_migrations WHERE version=60")
        install(predecessor, connection)
    assert snapshot(predecessor) == before


def test_m61_preserves_runtime_tenant_isolation_and_exposes_all_to_original(predecessor):
    from tests.unit.test_foundation_contract import budget_policy

    database = predecessor
    with database.connect() as connection:
        for tenant in ("inventory-first", "inventory-second"):
            connection.execute("SELECT set_config('aep.tenant_id',%s,true)", (tenant,))
            connection.execute(
                "INSERT INTO aep.tenants(tenant_id,slug,display_name,authorization_revision) VALUES(%s,%s,%s,0)",
                (tenant, tenant, tenant),
            )
            policy = {**budget_policy(), "tenant_id": tenant}
            connection.execute(
                "INSERT INTO aep.tenant_budget_policies(tenant_id,policy_id,revision,record) VALUES(%s,%s,1,%s)",
                (tenant, policy["policy_id"], Jsonb(policy)),
            )
    with database.connect() as connection:
        assert connection.execute("SELECT count(*) FROM aep.tenant_budget_policies").fetchone() == (
            0,
        )
    install(database)
    with database.connect() as connection:
        assert connection.execute("SELECT count(*) FROM aep.tenant_budget_policies").fetchone() == (
            2,
        )
    with database.connect(runtime=True) as connection:
        assert connection.execute("SELECT count(*) FROM aep.tenant_budget_policies").fetchone() == (
            0,
        )
        connection.execute("SELECT set_config('aep.tenant_id','inventory-first',true)")
        assert connection.execute(
            "SELECT tenant_id FROM aep.tenant_budget_policies"
        ).fetchall() == [("inventory-first",)]
        assert connection.execute(
            "SELECT count(*) FROM aep.tenants WHERE tenant_id='inventory-second'"
        ).fetchone() == (0,)


@pytest.mark.parametrize("table", TABLES)
@pytest.mark.parametrize(
    "fault",
    (
        "migration",
        "role",
        "command",
        "permissiveness",
        "with_check",
        "predicate",
        "extra",
        "old_predicate",
    ),
)
def test_current_original_rejects_every_policy_drift(schema, tmp_path, table, fault):
    database, payload = schema
    name = sql.Identifier("aep", table)
    binding = payload["binding"]
    with database.connect() as connection:
        if fault == "extra":
            connection.execute(
                sql.SQL("CREATE POLICY unexpected ON {} FOR SELECT USING (true)").format(name)
            )
        elif fault == "old_predicate":
            old = "owned" if table.startswith("resource_") else "scoped"
            connection.execute(
                sql.SQL("ALTER POLICY {} ON {} USING (true)").format(sql.Identifier(old), name)
            )
        elif fault == "role":
            connection.execute(
                sql.SQL("ALTER POLICY allocation_inventory_original ON {} TO {}").format(
                    name, sql.Identifier(binding["runtime_role"])
                )
            )
        elif fault in ("migration", "predicate"):
            predicate = (
                sql.SQL("true")
                if fault == "predicate"
                else sql.SQL("SESSION_USER={}").format(sql.Literal(binding["runtime_role"]))
            )
            connection.execute(
                sql.SQL("ALTER POLICY allocation_inventory_original ON {} USING ({})").format(
                    name, predicate
                )
            )
        else:
            connection.execute(
                sql.SQL("DROP POLICY allocation_inventory_original ON {}").format(name)
            )
            mode = "RESTRICTIVE" if fault == "permissiveness" else "PERMISSIVE"
            command = "ALL" if fault in ("command", "with_check") else "SELECT"
            tail = " WITH CHECK (true)" if fault == "with_check" else ""
            connection.execute(
                sql.SQL(
                    "CREATE POLICY allocation_inventory_original ON {} AS {} FOR {} TO {} USING (SESSION_USER={})"
                    + tail
                ).format(
                    name,
                    sql.SQL(mode),
                    sql.SQL(command),
                    sql.Identifier(binding["owner_role"]),
                    sql.Literal(binding["migration_role"]),
                )
            )
    assert observe_anchor(schema, tmp_path) == "unresolved"
