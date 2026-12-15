"""Catalog observation fails closed and the forward cannot accept another prefix."""

from types import SimpleNamespace

import pytest

from ai_support.domain_budgets import ordinary_source_migration as migration
from ai_support.domain_budgets import ordinary_source_schema as schema


def test_runtime_binding_cannot_reach_forward_ddl(monkeypatch):
    reached = []

    def refused(*args):
        raise ValueError("declared actual SQL role refusal")

    monkeypatch.setattr(migration, "_checked_binding", refused)
    monkeypatch.setattr(migration, "_install", lambda *_: reached.append("ddl"))
    with pytest.raises(ValueError, match="SQL role"):
        migration.apply_ordinary_source_forward(object(), {"database_name": "application_db"})
    assert reached == []


@pytest.mark.parametrize("version,postcondition", [(68, 18), (69, 18), (70, 20), (True, 19)])
def test_original_guard_never_translates_another_installation_projection(version, postcondition):
    connection = SimpleNamespace(execute=lambda *_: pytest.fail("invalid original reached SQL"))
    with pytest.raises(ValueError):
        schema.verify_current_schema(
            connection,
            {"owner_role": "owner", "runtime_role": "runtime"},
            {"origin": {"target_version": version, "postconditions_version": postcondition}},
        )


def test_observer_refuses_unfrozen_or_changed_catalog_without_repair(monkeypatch):
    from psycopg.pq import TransactionStatus

    statements = []

    def execute(query):
        statements.append(query)
        assert query == "SHOW search_path"
        return SimpleNamespace(fetchone=lambda: ("pg_catalog",))

    connection = SimpleNamespace(
        info=SimpleNamespace(transaction_status=TransactionStatus.INTRANS), execute=execute
    )
    monkeypatch.setattr(schema, "_checked_binding", lambda *_: None)
    monkeypatch.setattr(schema.installation, "_application_authority", lambda *_: None)
    monkeypatch.setattr(schema, "_catalog", lambda *_: {"unexpected_catalog": True})
    with pytest.raises(ValueError, match="unfrozen"):
        schema._verify_catalog(connection, {}, None)
    with pytest.raises(ValueError, match="ordinary_source_catalog"):
        schema.verify_ordinary_source_forward(connection, {})
    assert statements == ["SHOW search_path", "SHOW search_path"]
