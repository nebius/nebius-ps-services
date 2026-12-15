"""M71 has one finite ordinary entrypoint; native tests prove its SQL effects."""

import inspect
from contextlib import contextmanager

import pytest
from psycopg import sql

from ai_support.db import current_source_registration as migration


def test_numbered_current_source_has_a_product_owner():
    assert tuple(inspect.signature(migration.migrate_current_source).parameters) == (
        "connection",
        "ledger",
        "runtime",
    )


@pytest.mark.parametrize("rls", [False, True, "alternating"])
def test_numbered_sql_is_exactly_the_accepted_component(rls):
    from ai_support.domain_budgets import ordinary_source_migration as accepted

    assert migration._NAMES == accepted._NAMES and len(migration._NAMES) == 30
    assert migration.FUNCTIONS == accepted.FUNCTIONS
    binding = {"owner_role": "fixture_owner", "migration_role": "fixture_migration"}

    class Statements:
        def __init__(self):
            self.rows = []
            self.selected = None

        def execute(self, query, parameters=None):
            self.rows.append(
                (query.as_string() if isinstance(query, sql.Composable) else query, parameters)
            )
            if parameters:
                self.selected = parameters[0]
            return self

        def fetchone(self):
            return (
                migration._NAMES.index(self.selected) % 2 == 0 if rls == "alternating" else rls,
            )

    expected, actual = Statements(), Statements()
    accepted._install(expected, binding)
    migration._install(actual, binding)
    assert actual.rows == expected.rows


class Ledger:
    """Declared boundary responses only; not database or rollback evidence."""

    def __init__(self, versions):
        self.versions = [(v,) for v in versions]
        self.calls = []
        self.answer = None
        self.rowcount = 1

    def execute(self, query):
        text = query.as_string() if isinstance(query, sql.Composable) else query
        self.calls.append(text)
        if text.startswith("SELECT version"):
            self.answer = self.versions.copy()
        elif text.startswith("INSERT INTO"):
            self.versions.append((71,))
        return self

    def fetchall(self):
        return self.answer

    @contextmanager
    def transaction(self):
        yield


@pytest.fixture
def authority(monkeypatch):
    monkeypatch.setattr(
        migration, "_binding", lambda *_: {"migration_ledger": "aep.application_migrations"}
    )
    monkeypatch.setattr(migration, "lock_schema", lambda *_: None)


@pytest.mark.parametrize("versions", [[], range(1, 70), range(1, 73), [*range(1, 70), 71]])
def test_no_ddl_for_historical_gapped_or_ahead_prefix(authority, monkeypatch, versions):
    monkeypatch.setattr(
        migration, "apply_ordinary_source_forward", lambda *_: pytest.fail("unexpected DDL")
    )
    with pytest.raises(ValueError, match="current_source_registration"):
        migration.migrate_current_source(
            Ledger(versions), sql.Identifier("aep", "application_migrations"), "runtime"
        )


def test_exact_replay_never_dispatches_component_or_appends(authority, monkeypatch):
    seen = []
    monkeypatch.setattr(
        migration, "apply_ordinary_source_forward", lambda *_: pytest.fail("replay DDL")
    )
    monkeypatch.setattr(migration, "verify_migration_catalog", lambda *_: seen.append("verify"))
    connection = Ledger(range(1, 72))
    migration.migrate_current_source(
        connection, sql.Identifier("aep", "application_migrations"), "runtime"
    )
    assert seen == ["verify"]
    assert not any(q.startswith("INSERT") for q in connection.calls)


def test_component_cannot_substitute_or_append_the_numbered_ledger(authority, monkeypatch):
    connection = Ledger(range(1, 71))
    monkeypatch.setattr(
        migration, "apply_ordinary_source_forward", lambda *_: connection.versions.append((71,))
    )
    monkeypatch.setattr(
        migration,
        "verify_migration_catalog",
        lambda *_: pytest.fail("altered prefix reached verification"),
    )
    with pytest.raises(ValueError, match="current_source_registration"):
        migration.migrate_current_source(
            connection, sql.Identifier("aep", "application_migrations"), "runtime"
        )
    assert not any(q.startswith("INSERT") for q in connection.calls)
