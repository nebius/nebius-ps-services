"""Migration dispatch guards only; PostgreSQL owns the deferred SQL proof."""

from types import SimpleNamespace

import pytest
from psycopg import sql

from ai_support.cases.message_application_migration import migrate_case_message_application


class Ledger:
    def __init__(self, versions):
        self.versions, self.reads = versions, []

    def execute(self, statement):
        text = statement.as_string()
        assert text.startswith('SELECT version FROM "aep"."application_migrations" WHERE version=')
        version = int(text.rsplit("=", 1)[1])
        self.reads.append(version)
        return SimpleNamespace(fetchone=lambda: (version,) if version in self.versions else None)


def test_repeat_migration_returns_without_rewriting_history_or_inspecting_predecessor():
    db = Ledger({33})
    migrate_case_message_application(db, sql.Identifier("aep", "application_migrations"), "runtime")
    assert db.reads == [33]


@pytest.mark.parametrize("versions", [set(), {30}, {31}, {30, 31}])
def test_missing_exact_predecessor_refuses_before_any_ddl(versions):
    db = Ledger(versions)
    with pytest.raises(ValueError, match="migration 32"):
        migrate_case_message_application(
            db, sql.Identifier("aep", "application_migrations"), "runtime"
        )
    assert db.reads == [33, 32]
