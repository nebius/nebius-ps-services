"""Migration21 has one atomic completion and insert-only runtime authority."""

from types import SimpleNamespace

import pytest
from psycopg import sql

from ai_support.federation_drafts.activation_migration import migrate_federation_activation


def test_existing_migration_performs_no_ddl():
    calls = []
    db = SimpleNamespace(
        execute=lambda q: calls.append(q) or SimpleNamespace(fetchone=lambda: (21,))
    )
    migrate_federation_activation(db, sql.Identifier("aep", "schema_migrations"), "runtime")
    assert len(calls) == 1


@pytest.mark.parametrize("failure", ["CREATE TABLE", "CREATE POLICY", "GRANT SELECT,INSERT"])
def test_failed_ddl_cannot_record_success(failure):
    calls = []

    def execute(q):
        text = q.as_string() if hasattr(q, "as_string") else q
        calls.append(text)
        if failure in text:
            raise RuntimeError("synthetic DDL failure")
        return SimpleNamespace(fetchone=lambda: None)

    with pytest.raises(RuntimeError):
        migrate_federation_activation(
            SimpleNamespace(execute=execute), sql.Identifier("aep", "schema_migrations"), "runtime"
        )
    assert not any("VALUES (21)" in q for q in calls)
