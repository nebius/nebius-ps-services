"""Populated forward upgrade and rollback, preserving real activation history."""

import importlib

import pytest
from psycopg import sql
from tests.integration.backend.test_federation_activation import activate, passed, snapshot
from tests.integration.backend.test_federation_disablement import disable
from tests.integration.backend.test_federation_drafts import fixture
from tests.integration.backend.test_federation_testing import trial as trial
from tests.integration.migration_support import migration_module

from ai_support.federation_drafts.disablement_migration import migrate_federation_disablement

pytestmark = pytest.mark.local_network


@pytest.fixture
def database(monkeypatch):
    monkeypatch.setattr(
        migration_module("migrate_agent_tool_setup"), "migrate_agent_tool_setup", lambda *_: None
    )
    monkeypatch.setattr(
        migration_module("migrate_task_graphs"), "migrate_task_graphs", lambda *_: None
    )
    monkeypatch.setattr(
        migration_module("migrate_model_catalog_checks"),
        "migrate_model_catalog_checks",
        lambda *_: None,
    )
    monkeypatch.setattr(
        migration_module("migrate_original_database"), "migrate_original_database", lambda *_: None
    )
    monkeypatch.setattr(
        migration_module("migrate_retained_workspace_lifecycle"),
        "migrate_retained_workspace_lifecycle",
        lambda *_: None,
    )
    # Current HTTPS setup keeps independent session-activity migration 49.
    # This trial qualifies the target-table predecessor, not an old release.
    monkeypatch.setattr(
        migration_module("migrate_resource_reservations"),
        "migrate_resource_reservations",
        lambda *_: None,
    )
    # The test restores M38 through this same monkeypatch owner. A nested
    # context would restore first, then leak its saved no-op at test teardown.
    monkeypatch.setattr(
        migration_module("migrate_federation_disablement"),
        "migrate_federation_disablement",
        lambda *_: None,
    )
    monkeypatch.setattr(
        migration_module("migrate_custom_roles"), "migrate_custom_roles", lambda *_: None
    )
    monkeypatch.setattr(
        migration_module("migrate_model_disablement"), "migrate_model_disablement", lambda *_: None
    )
    monkeypatch.setattr(
        migration_module("migrate_native_profile_disablement"),
        "migrate_native_profile_disablement",
        lambda *_: None,
    )
    monkeypatch.setattr(
        migration_module("migrate_connection_disconnection"),
        "migrate_connection_disconnection",
        lambda *_: None,
    )
    monkeypatch.setattr(
        migration_module("migrate_model_connection_disablement"),
        "migrate_model_connection_disablement",
        lambda *_: None,
    )
    monkeypatch.setattr(
        migration_module("migrate_workspace_lifecycle"),
        "migrate_workspace_lifecycle",
        lambda *_: None,
    )
    monkeypatch.setattr(
        migration_module("migrate_case_cancellation"), "migrate_case_cancellation", lambda *_: None
    )
    monkeypatch.setattr(
        migration_module("migrate_extension_uploads"), "migrate_extension_uploads", lambda *_: None
    )
    with fixture.DatabaseFixture() as result:
        yield result


@pytest.mark.parametrize("fault", [False, True])
def test_populated_upgrade_atomic_repeatable_and_preserves_activation(trial, monkeypatch, fault):
    t = trial
    assert activate(t, passed(t)).status_code == 200
    before = snapshot(t)
    owner = importlib.import_module("ai_support.db.migrate")

    class Fault:
        def __init__(self, db):
            self.db = db

        def execute(self, statement, *args):
            text = (
                statement.as_string(self.db) if isinstance(statement, sql.Composable) else statement
            )
            result = self.db.execute(statement, *args)
            if text.startswith("CREATE POLICY scoped ON aep.federation_disablements"):
                raise RuntimeError("Declared migration38 rollback fault")
            return result

    if fault:
        monkeypatch.setattr(
            migration_module("migrate_federation_disablement"),
            "migrate_federation_disablement",
            lambda db, ledger, runtime: migrate_federation_disablement(Fault(db), ledger, runtime),
        )
        with pytest.raises(RuntimeError, match="Declared migration38 rollback fault"):
            owner.migrate(t.p.database.migration_urls, t.p.database.bindings)
        assert snapshot(t) == before
        assert t.p.database.observe("SELECT to_regclass('aep.federation_disablements')") == [
            (None,)
        ]
        assert (
            t.p.database.observe("SELECT version FROM aep.application_migrations WHERE version=38")
            == []
        )
        assert t.p.database.observe(
            "SELECT count(*) FROM pg_proc WHERE pronamespace='aep'::regnamespace AND proname='check_federation_disablement'"
        ) == [(0,)]
    monkeypatch.setattr(
        migration_module("migrate_federation_disablement"),
        "migrate_federation_disablement",
        migrate_federation_disablement,
    )
    owner.migrate(t.p.database.migration_urls, t.p.database.bindings)
    owner.migrate(t.p.database.migration_urls, t.p.database.bindings)
    assert snapshot(t) == before
    assert t.p.database.observe(
        "SELECT version FROM aep.application_migrations WHERE version=38"
    ) == [(38,)]
    assert t.p.database.observe(
        "SELECT relrowsecurity,relforcerowsecurity FROM pg_class WHERE oid='aep.federation_disablements'::regclass"
    ) == [(True, True)]
    assert disable(t).status_code == 200
