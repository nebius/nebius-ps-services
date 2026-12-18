"""Numbered M71 refuses ambiguous bindings and every nonexact ledger."""

from types import SimpleNamespace

import pytest
from psycopg.pq import TransactionStatus

from ai_support.db import current_source_registration_schema as schema
from ai_support.domain_budgets import ordinary_source_schema as ordinary

BINDING = {
    "database_name": "application_db",
    "migration_ledger": "aep.application_migrations",
    "owner_role": "fixture_owner",
    "migration_role": "fixture_migration",
    "runtime_role": "fixture_runtime",
}


def test_numbered_catalog_observer_is_the_complete_accepted_observer():
    import ast
    import inspect

    from ai_support.domain_budgets.ordinary_source_schema import _catalog

    assert ast.dump(ast.parse(inspect.getsource(schema._catalog))) == ast.dump(
        ast.parse(inspect.getsource(_catalog))
    )


ROLE_TRIGGERS = (
    ("local_attempts", "runtime_guard", "local_auth_guard"),
    ("local_buckets", "runtime_guard", "local_auth_guard"),
    ("local_challenges", "runtime_guard", "local_auth_guard"),
    ("local_enrollments", "runtime_guard", "local_auth_guard"),
    ("local_sessions", "runtime_guard", "local_auth_guard"),
    ("local_audit", "journal_order", "local_auth_journal_guard"),
    ("local_denials", "journal_order", "local_auth_journal_guard"),
    ("local_outbox", "journal_order", "local_auth_journal_guard"),
    ("local_platforms", "journal_order", "local_auth_journal_guard"),
    ("local_journal_operations", "journal_publication", "local_journal_guard"),
    ("local_journal_pins", "journal_publication", "local_journal_guard"),
    ("local_outbox", "journal_publication", "local_journal_guard"),
)


def role_trigger(identity, runtime):
    table, trigger, function = identity
    return (
        table,
        trigger,
        23,
        False,
        False,
        "O",
        "aep",
        function,
        "",
        1,
        (runtime.encode() + b"\0").hex(),
        True,
        "",
        None,
        None,
        True,
        "",
        False,
        False,
    )


@pytest.mark.parametrize("owner", [schema, ordinary])
@pytest.mark.parametrize("runtime", ["aep_application_runtime", "application_runtime"])
def test_only_twelve_declared_runtime_arguments_normalize(owner, runtime):
    rows = [role_trigger(identity, runtime) for identity in ROLE_TRIGGERS]
    observed = owner._runtime_trigger_arguments(rows, runtime)
    assert len(observed) == len(rows) == 12
    for before, after in zip(rows, observed, strict=True):
        assert after == (*before[:10], b"$runtime\0".hex(), *before[11:])
    assert all(row[10] == (runtime.encode() + b"\0").hex() for row in rows)


@pytest.mark.parametrize("owner", [schema, ordinary])
@pytest.mark.parametrize("identity", ROLE_TRIGGERS)
@pytest.mark.parametrize(
    "fault", ["role", "arity", "terminator", "extra", "schema", "function", "signature", "marker"]
)
def test_declared_runtime_argument_cannot_hide_an_altered_guard(owner, identity, fault):
    row = list(role_trigger(identity, "application_runtime"))
    index, value = {
        "role": (10, b"other_runtime\0".hex()),
        "arity": (9, 2),
        "terminator": (10, b"application_runtime".hex()),
        "extra": (10, b"application_runtime\0other\0".hex()),
        "schema": (6, "public"),
        "function": (7, "other_guard"),
        "signature": (8, "text"),
        "marker": (10, b"$runtime\0".hex()),
    }[fault]
    row[index] = value
    with pytest.raises(ValueError, match="source_catalog_trigger_role"):
        owner._runtime_trigger_arguments([tuple(row)], "application_runtime")


@pytest.mark.parametrize("owner", [schema, ordinary])
def test_unknown_trigger_arguments_are_never_normalized(owner):
    row = role_trigger(("other_table", "runtime_guard", "local_auth_guard"), "application_runtime")
    assert owner._runtime_trigger_arguments([row], "application_runtime") == [row]


def test_numbered_role_normalizer_is_identical_without_mutable_import():
    import ast
    import inspect

    assert ast.dump(ast.parse(inspect.getsource(schema._runtime_trigger_arguments))) == ast.dump(
        ast.parse(inspect.getsource(ordinary._runtime_trigger_arguments))
    )


class NoSQL:
    info = SimpleNamespace(transaction_status=TransactionStatus.IDLE)

    def execute(self, *args):
        pytest.fail("refused input reached SQL")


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
def test_current_owner_rejects_unbound_or_other_domain_input(binding):
    with pytest.raises(ValueError, match="current_source_registration_catalog"):
        schema._checked_binding(NoSQL(), binding)


def test_current_owner_requires_actual_outer_transaction():
    with pytest.raises(ValueError, match="domain_enrollment_forward"):
        schema._checked_binding(NoSQL(), BINDING)


@pytest.mark.parametrize(
    "versions",
    [
        [],
        list(range(1, 70)),
        list(range(1, 71)),
        list(range(1, 73)),
        [*range(1, 70), 71],
        [*range(1, 71), 70],
    ],
)
def test_current_owner_requires_exact_all_seventy_one_rows(monkeypatch, versions):
    monkeypatch.setattr(schema, "_binding", lambda *_: BINDING.copy())

    class Connection:
        def execute(self, statement):
            return SimpleNamespace(fetchall=lambda: [(v,) for v in versions])

    with pytest.raises(ValueError, match="current_source_registration_catalog"):
        schema._checked_binding(Connection(), BINDING)


@pytest.mark.parametrize("field", ["owner_role", "migration_role", "runtime_role"])
def test_supplied_identity_cannot_override_observed_connection(monkeypatch, field):
    monkeypatch.setattr(schema, "_binding", lambda *_: {**BINDING, field: "other"})
    with pytest.raises(ValueError, match="current_source_registration_catalog"):
        schema._checked_binding(NoSQL(), BINDING)
