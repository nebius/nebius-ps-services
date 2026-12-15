"""The unnumbered M70 source participant has one explicit current owner."""

from importlib import import_module
from types import SimpleNamespace

import pytest
from psycopg.pq import TransactionStatus

from ai_support.domain_budgets import current_source_schema as current

BINDING = {
    "database_name": "application_db",
    "migration_ledger": "aep.application_migrations",
    "owner_role": "fixture_owner",
    "migration_role": "fixture_migration",
    "runtime_role": "fixture_runtime",
}


class NoSQL:
    info = SimpleNamespace(transaction_status=TransactionStatus.IDLE)

    def execute(self, *args):
        pytest.fail("invalid input reached SQL")


def test_current_component_has_explicit_owners():
    schema = import_module("ai_support.domain_budgets.current_source_schema")
    migration = import_module("ai_support.domain_budgets.current_source_migration")
    assert callable(schema.verify_ordinary_source_forward)
    assert callable(schema.verify_current_schema)
    assert callable(migration.apply_ordinary_source_forward)


@pytest.mark.parametrize(
    "binding",
    [
        None,
        [],
        {},
        {**BINDING, "database_name": "memory_db"},
        {**BINDING, "migration_ledger": "aep.other"},
        {**BINDING, "runtime_role": None},
    ],
)
def test_closed_domain_and_ledger_selection_refuses_before_sql(binding):
    with pytest.raises(ValueError, match="current_source_binding"):
        current._checked_binding(NoSQL(), binding)


def test_owner_requires_a_real_active_transaction():
    with pytest.raises(ValueError, match="domain_enrollment_forward"):
        current._checked_binding(NoSQL(), BINDING)


@pytest.mark.parametrize(
    "versions",
    [[], list(range(1, 70)), list(range(1, 72)), [*range(1, 69), 70], [*range(1, 70), 69]],
)
def test_exact_current_ledger_has_no_prefix_hole_ahead_or_duplicate(monkeypatch, versions):
    monkeypatch.setattr(current, "_binding", lambda *_: BINDING.copy())

    class Connection:
        def execute(self, statement):
            return SimpleNamespace(fetchall=lambda: [(version,) for version in versions])

    with pytest.raises(ValueError, match="current_source_predecessor"):
        current._checked_binding(Connection(), BINDING)


@pytest.mark.parametrize("expected", [None, "", "0" * 64, "not-a-frozen-catalog", True])
def test_caller_cannot_supply_a_learned_catalog_digest(expected):
    with pytest.raises(ValueError, match="current_source_catalog_unfrozen"):
        current._verify_catalog(NoSQL(), BINDING, expected)


@pytest.mark.parametrize(
    "version,postconditions",
    [(69, 19), (71, 21), (70, 19), (70.0, 20), (True, 20), (70, 20.0), (70, True)],
)
def test_no_historical_or_ahead_installation_projection(version, postconditions):
    projection = {
        "origin": {"target_version": version, "postconditions_version": postconditions},
        "units": [],
    }
    with pytest.raises(ValueError, match="installation_schema_unresolved"):
        current.verify_current_schema(NoSQL(), BINDING, projection)


@pytest.mark.parametrize(
    "versions",
    [
        [],
        list(range(1, 70)),
        list(range(1, 72)),
        [True, *range(2, 71)],
        [*range(1, 70), 70.0],
        [*range(1, 70), 69],
    ],
)
def test_complete_seventy_original_unit_identities_are_required(versions):
    projection = {
        "origin": {"target_version": 70, "postconditions_version": 20},
        "units": [{"version": version, "checksum": "0" * 64} for version in versions],
    }
    with pytest.raises(ValueError, match="installation_schema_unresolved"):
        current.verify_current_schema(NoSQL(), BINDING, projection)
