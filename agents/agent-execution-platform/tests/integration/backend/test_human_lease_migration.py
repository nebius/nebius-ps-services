"""Native M62 ordinary-path trials; historical M61 is explicit fixture setup."""

from contextlib import contextmanager

import pytest
from psycopg import Error, sql
from tests.fixtures.foundation import DatabaseFixture, ProtocolFixture

from ai_support.access.journal import tenant_session_change
from ai_support.contracts import ContractRegistry
from ai_support.db import application_migrations, human_leases_migration
from ai_support.db.migrate import migrate
from ai_support.db.migration_inventory import application_inventory

pytestmark = pytest.mark.local_network
JOURNALS = ("tenant_access_audit", "tenant_access_outbox", "tenant_access_denials")


def security(database):
    return database.observe(
        "SELECT relname,relrowsecurity,relforcerowsecurity,relacl::text FROM pg_class "
        "WHERE relnamespace='aep'::regnamespace AND relname=ANY(%s) ORDER BY relname",
        (list(JOURNALS),),
    )


def versions(database):
    ledger = database.bindings["application"]["migration_ledger"]
    return database.observe(
        sql.SQL("SELECT version,applied_at FROM {} ORDER BY version")
        .format(sql.Identifier(*ledger.split(".")))
        .as_string()
    )


@contextmanager
def predecessor(monkeypatch):
    inventory = application_inventory()
    assert inventory[-1].version == 62, "Root must integrate the actual ordinary inventory first"
    # This is a declared M61 fixture, never evidence of current migration success.
    with monkeypatch.context() as historical:
        historical.setattr(application_migrations, "application_inventory", lambda: inventory[:61])
        with DatabaseFixture() as database:
            historical.undo()
            assert versions(database)[-1][0] == 61
            yield database


def test_current_ordinary_migration_and_replay_preserve_original_catalog():
    assert application_inventory()[-1].version == 62
    with DatabaseFixture() as database:
        before = versions(database)
        assert before[-1][0] == 62
        runtime = database.bindings["application"]["runtime_role"]
        with database.connect() as db:
            human_leases_migration.verify_schema(db, runtime)
        for table in human_leases_migration.TABLES:
            assert database.observe("SELECT count(*) FROM aep." + table) == [(0,)]
            with pytest.raises(Error), database.connect(runtime=True) as db:
                db.execute(sql.SQL("TRUNCATE aep.{}").format(sql.Identifier(table)))
        original_security = security(database)
        migrate(database.migration_urls, database.bindings)
        assert versions(database) == before
        assert security(database) == original_security


def test_upgrade_no_backfill_and_no_predecessor_security_change(monkeypatch):
    with predecessor(monkeypatch) as database, ProtocolFixture(database) as protocol:
        before = security(database)
        old_versions = versions(database)
        # No login call: fixture prerequisite principals are not identity originals.
        source = database.observe(
            "SELECT row_to_json(p) FROM aep.principals p WHERE tenant_id=%s", (protocol.tenant,)
        )
        migrate(database.migration_urls, database.bindings)
        assert versions(database)[:61] == old_versions
        assert versions(database)[-1][0] == 62
        assert security(database) == before
        assert (
            database.observe(
                "SELECT row_to_json(p) FROM aep.principals p WHERE tenant_id=%s", (protocol.tenant,)
            )
            == source
        )
        assert database.observe("SELECT count(*) FROM aep.human_identity_leases") == [(0,)]


@pytest.mark.parametrize("damage", ["mismatched_parent", "missing_children"])
def test_hidden_tenant_malformed_parent_rejects_entire_upgrade(monkeypatch, damage):
    with predecessor(monkeypatch) as database, ProtocolFixture(database) as protocol:
        with database.connect() as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
            db.execute(
                "UPDATE aep.principals SET authorization_revision=2 WHERE tenant_id=%s AND principal_id=%s",
                (protocol.tenant, protocol.person),
            )
            # Declared original journal fixture, not an authenticated revoke-all trial.
            tenant_session_change(
                db,
                ContractRegistry(),
                {"tenant_id": protocol.tenant, "principal_id": protocol.person},
                protocol.person,
                2,
            )
            if damage == "mismatched_parent":
                db.execute(
                    "UPDATE aep.tenant_access_outbox SET record=jsonb_set(record,'{revision}','3'::jsonb) WHERE tenant_id=%s",
                    (protocol.tenant,),
                )
            else:
                db.execute(
                    "DELETE FROM aep.tenant_access_denials WHERE tenant_id=%s", (protocol.tenant,)
                )
                db.execute(
                    "DELETE FROM aep.tenant_access_outbox WHERE tenant_id=%s", (protocol.tenant,)
                )
        before = (
            security(database),
            versions(database),
            database.observe(
                "SELECT tenant_id,event_id,record FROM aep.tenant_access_outbox ORDER BY tenant_id,event_id"
            ),
        )
        with pytest.raises(ValueError, match="human_lease_schema"):
            migrate(database.migration_urls, database.bindings)
        assert (
            security(database),
            versions(database),
            database.observe(
                "SELECT tenant_id,event_id,record FROM aep.tenant_access_outbox ORDER BY tenant_id,event_id"
            ),
        ) == before
        assert database.observe("SELECT to_regclass('aep.human_identity_leases')") == [(None,)]


def test_failure_after_no_force_rolls_back_all_original_security(monkeypatch):
    with predecessor(monkeypatch) as database:
        before = security(database), versions(database)
        original = human_leases_migration.migrate_human_leases

        class InterruptAfterRelaxation:
            def __init__(self, connection):
                self.connection = connection
                self.info = connection.info

            def execute(self, statement, parameters=None):
                rendered = (
                    statement.as_string(self.connection)
                    if isinstance(statement, sql.Composable)
                    else statement
                )
                result = self.connection.execute(statement, parameters)
                if "NO FORCE ROW LEVEL SECURITY" in rendered:
                    raise RuntimeError("declared migration interruption")
                return result

        def interrupted(connection, ledger, runtime):
            original(InterruptAfterRelaxation(connection), ledger, runtime)

        with monkeypatch.context() as failure:
            failure.setattr(human_leases_migration, "migrate_human_leases", interrupted)
            with pytest.raises(RuntimeError, match="declared migration interruption"):
                migrate(database.migration_urls, database.bindings)
        assert (security(database), versions(database)) == before
        assert database.observe("SELECT to_regclass('aep.human_identity_leases')") == [(None,)]
        migrate(database.migration_urls, database.bindings)
        assert security(database) == before[0]
        assert versions(database)[-1][0] == 62


def test_latest_denial_query_has_the_selected_bounded_index_path():
    assert application_inventory()[-1].version == 62
    with DatabaseFixture() as database, database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id','plan-tenant',true)")
        # Planner-only diagnostic. This does not alter any product state or prove latency.
        db.execute("SET LOCAL enable_seqscan=off")
        result = db.execute(
            "EXPLAIN (FORMAT JSON) "
            + human_leases_migration.denial_select()
            + " WHERE d.tenant_id=%s AND d.user_id=%s AND d.group_id IS NULL "
            "AND d.record->>'operation'='revoke_access_user_sessions' "
            "ORDER BY ((d.record->>'principal_authorization_revision')::bigint) DESC,d.event_id LIMIT 2",
            ("plan-tenant", "plan-user"),
        ).fetchone()[0][0]["Plan"]

        def nodes(plan):
            yield plan
            for child in plan.get("Plans", []):
                yield from nodes(child)

        assert any(node.get("Index Name") == "human_lease_revoke_source" for node in nodes(result))
