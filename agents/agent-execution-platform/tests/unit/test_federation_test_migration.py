"""Migration admission is idempotent and never records a partial DDL success."""

from types import SimpleNamespace

import pytest
from psycopg import sql

from ai_support.federation_drafts.test_migration import migrate_federation_tests


def test_existing_migration_returns_without_ddl():
    calls = []
    db = SimpleNamespace(
        execute=lambda query: calls.append(query) or SimpleNamespace(fetchone=lambda: (20,))
    )
    migrate_federation_tests(db, sql.Identifier("aep", "schema_migrations"), "runtime")
    assert len(calls) == 1


@pytest.mark.parametrize(
    "failed_stage",
    ["CREATE TABLE aep.federation_tests", "CREATE POLICY scoped", "GRANT SELECT,INSERT"],
)
def test_ddl_failure_never_records_migration_completion(failed_stage):
    calls = []

    def execute(query):
        text = query.as_string() if hasattr(query, "as_string") else query
        calls.append(text)
        if failed_stage in text:
            raise RuntimeError("owned synthetic DDL failure")
        return SimpleNamespace(fetchone=lambda: None)

    with pytest.raises(RuntimeError, match="owned synthetic DDL failure"):
        migrate_federation_tests(
            SimpleNamespace(execute=execute), sql.Identifier("aep", "schema_migrations"), "runtime"
        )
    assert not any("VALUES (20)" in text for text in calls)
