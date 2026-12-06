"""Migration 12 runs through the real owner transaction, including injected failure."""

import importlib

import pytest
from psycopg import sql
from tests.integration.test_tenant_group_membership import TABLES, fixture

pytestmark = pytest.mark.local_network


def test_tenant_migration_atomic_failure_then_supported_retry_and_idempotence(monkeypatch):
    migration = importlib.import_module("ai_support.db.migrate")
    original = migration.migrate_tenant_access
    # Explicit historical setup omits only this migration. The real migration
    # owner performs every DDL/grant/ledger transition under test below.
    with monkeypatch.context() as patch:
        patch.setattr(migration, "migrate_tenant_access", lambda *_args: None)
        patch.setattr(migration, "migrate_tenant_catalog", lambda *_args: None)
        patch.setattr(migration, "migrate_tenant_assignments", lambda *_args: None)
        patch.setattr(migration, "migrate_user_sessions", lambda *_args: None)
        patch.setattr(migration, "migrate_federation_disablement", lambda *_args: None)
        patch.setattr(migration, "migrate_custom_roles", lambda *_args: None)
        patch.setattr(migration, "migrate_model_disablement", lambda *_args: None)
        patch.setattr(migration, "migrate_native_profile_disablement", lambda *_args: None)
        patch.setattr(migration, "migrate_connection_disconnection", lambda *_args: None)
        patch.setattr(migration, "migrate_model_connection_disablement", lambda *_args: None)
        patch.setattr(migration, "migrate_workspace_lifecycle", lambda *_args: None)
        patch.setattr(migration, "migrate_case_cancellation", lambda *_args: None)
        patch.setattr(migration, "migrate_extension_uploads", lambda *_args: None)
        with fixture.foundation.DatabaseFixture() as database:
            ledger = sql.Identifier(
                *database.bindings["application"]["migration_ledger"].split(".")
            )

            class FaultConnection:
                def __init__(self, connection):
                    self.connection = connection
                    self.created = 0

                def execute(self, statement, *args):
                    text = (
                        statement.as_string(self.connection)
                        if isinstance(statement, sql.Composable)
                        else statement
                    )
                    result = self.connection.execute(statement, *args)
                    if text.startswith("CREATE TABLE"):
                        self.created += 1
                        if self.created == 2:
                            raise RuntimeError("Declared migration write fault")
                    return result

            def broken(connection, ledger, runtime):
                return original(FaultConnection(connection), ledger, runtime)

            patch.setattr(migration, "migrate_tenant_access", broken)
            with pytest.raises(RuntimeError, match="Declared migration write fault"):
                migration.migrate(database.migration_urls, database.bindings)
            with database.connect() as db:
                assert (
                    db.execute(
                        "SELECT relname FROM pg_class WHERE relnamespace='aep'::regnamespace AND relname=ANY(%s)",
                        (list(TABLES),),
                    ).fetchall()
                    == []
                )
                assert (
                    db.execute(
                        sql.SQL("SELECT version FROM {} WHERE version=12").format(ledger)
                    ).fetchall()
                    == []
                )
                assert (
                    db.execute(
                        "SELECT proname FROM pg_proc WHERE pronamespace='aep'::regnamespace AND proname='tenant_membership_revision_monotonic'"
                    ).fetchall()
                    == []
                )
            patch.setattr(migration, "migrate_tenant_access", original)
            migration.migrate(database.migration_urls, database.bindings)
            migration.migrate(database.migration_urls, database.bindings)
            with database.connect() as db:
                assert db.execute(
                    sql.SQL("SELECT count(*) FROM {} WHERE version=12").format(ledger)
                ).fetchone() == (1,)
                rows = db.execute(
                    "SELECT relname,relrowsecurity,relforcerowsecurity FROM pg_class WHERE relnamespace='aep'::regnamespace AND relname=ANY(%s)",
                    (list(TABLES),),
                ).fetchall()
                assert {name: (rls, force) for name, rls, force in rows} == {
                    name: (True, True) for name in TABLES
                }
