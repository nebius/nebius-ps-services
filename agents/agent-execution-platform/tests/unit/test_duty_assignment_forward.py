"""Numbered boundary controls; catalog enforcement is qualified on PostgreSQL."""

from types import SimpleNamespace

import pytest
from psycopg import sql
from psycopg.pq import TransactionStatus

from ai_support.agents import duty_assignment_forward as product


class Connection:
    def __init__(self, versions, *, existing=False, rows=0):
        self.info = SimpleNamespace(transaction_status=TransactionStatus.INTRANS)
        self.versions = [(n,) for n in versions]
        self.existing, self.rows = existing, rows
        self.calls = []
        self.rowcount = 1

    def execute(self, query, parameters=None):
        text = query.as_string() if isinstance(query, sql.Composable) else query
        self.calls.append(text)
        self.answer = (
            self.versions
            if text.startswith("SELECT version")
            else ("aep.duty_assignment_originals" if self.existing else None,)
            if "to_regclass" in text
            else (self.rows,)
            if text.startswith("SELECT count")
            else None
        )
        return self

    def fetchall(self):
        return self.answer

    def fetchone(self):
        return self.answer


def run(connection):
    product.migrate_duty_assignment_forward(
        connection, sql.Identifier("aep", "application_migrations"), "fixture_runtime"
    )


@pytest.mark.parametrize(
    "versions",
    [
        [],
        list(range(1, 65)),
        list(range(2, 66)),
        list(range(1, 68)),
        [*range(1, 65), 66],
        [*range(1, 66), 65],
    ],
)
def test_exact_predecessor_or_replay_only_before_any_ddl(versions):
    connection = Connection(versions)
    with pytest.raises(ValueError, match="duty_assignment_forward_migration"):
        run(connection)
    assert len(connection.calls) == 1


def test_caller_transaction_is_required():
    connection = Connection(range(1, 66))
    connection.info.transaction_status = TransactionStatus.IDLE
    with pytest.raises(ValueError):
        run(connection)
    assert not connection.calls


def test_forward_creates_verifies_empty_schema_and_records_one_version(monkeypatch):
    connection, called = Connection(range(1, 66)), []
    for name in ("create_duty_assignment_schema", "verify_schema"):
        monkeypatch.setattr(product, name, lambda *args, name=name: called.append(name))
    run(connection)
    assert called == ["create_duty_assignment_schema", "verify_schema"]
    assert connection.calls[-1] == 'INSERT INTO "aep"."application_migrations"(version) VALUES (66)'


def test_replay_verifies_without_ddl_or_seeding(monkeypatch):
    connection, called = Connection(range(1, 67)), []
    monkeypatch.setattr(product, "verify_schema", lambda *args: called.append(args))
    monkeypatch.setattr(
        product, "create_duty_assignment_schema", lambda *_: pytest.fail("DDL replay")
    )
    run(connection)
    assert called == [(connection, "fixture_runtime")]
    assert not any(query.startswith(("INSERT", "SELECT count")) for query in connection.calls)


def test_unnumbered_schema_is_not_adopted(monkeypatch):
    monkeypatch.setattr(
        product, "create_duty_assignment_schema", lambda *_: pytest.fail("adoption")
    )
    with pytest.raises(ValueError):
        run(Connection(range(1, 66), existing=True))


@pytest.mark.parametrize("rows,affected", [(1, 1), (0, 0), (0, 2)])
def test_body_must_be_empty_and_ledger_insert_exact(monkeypatch, rows, affected):
    monkeypatch.setattr(product, "create_duty_assignment_schema", lambda *_: None)
    monkeypatch.setattr(product, "verify_schema", lambda *_: None)
    connection = Connection(range(1, 66), rows=rows)
    connection.rowcount = affected
    with pytest.raises(ValueError):
        run(connection)


def test_catalog_failure_cannot_record_migration(monkeypatch):
    connection = Connection(range(1, 66))
    monkeypatch.setattr(product, "create_duty_assignment_schema", lambda *_: None)

    def reject(*_):
        raise ValueError("duty_assignment_schema")

    monkeypatch.setattr(product, "verify_schema", reject)
    with pytest.raises(ValueError, match="duty_assignment_schema"):
        run(connection)
    assert not any(query.startswith("INSERT") for query in connection.calls)
