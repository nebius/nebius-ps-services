"""Numbered dispatcher controls; real catalog/upgrade proof uses PostgreSQL."""

from types import SimpleNamespace

import pytest
from psycopg import sql
from psycopg.pq import TransactionStatus

from ai_support.deployment_control import worker_registration_forward as product


class Connection:
    def __init__(self, versions, *, existing=False, rows=0):
        self.info = SimpleNamespace(transaction_status=TransactionStatus.INTRANS)
        self.versions = [(n,) for n in versions]
        self.existing, self.rows = existing, rows
        self.calls = []
        self.rowcount = 1

    def execute(self, query):
        text = query.as_string() if isinstance(query, sql.Composable) else query
        self.calls.append(text)
        self.answer = (
            self.versions
            if text.startswith("SELECT version")
            else ("aep.case_worker_bindings" if self.existing else None,)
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
    product.migrate_case_worker_registration_forward(
        connection, sql.Identifier("aep", "application_migrations"), "fixture_runtime"
    )


@pytest.mark.parametrize(
    "versions",
    [
        [],
        list(range(1, 64)),
        list(range(2, 65)),
        list(range(1, 67)),
        [*range(1, 64), 65],
        [*range(1, 65), 64],
    ],
)
def test_exact_predecessor_or_replay_only_before_any_ddl(versions):
    connection = Connection(versions)
    with pytest.raises(ValueError, match="case_worker_forward_migration"):
        run(connection)
    assert len(connection.calls) == 1


def test_caller_transaction_is_required():
    connection = Connection(range(1, 65))
    connection.info.transaction_status = TransactionStatus.IDLE
    with pytest.raises(ValueError):
        run(connection)
    assert not connection.calls


def test_forward_invokes_accepted_body_and_records_exactly_one_version(monkeypatch):
    connection = Connection(range(1, 65))
    called = []
    monkeypatch.setattr(
        product, "migrate_case_worker_registration", lambda *args: called.append(args)
    )
    run(connection)
    assert called == [(connection, "fixture_runtime")]
    assert connection.calls[-1] == 'INSERT INTO "aep"."application_migrations"(version) VALUES (65)'


def test_replay_only_verifies_and_never_repairs(monkeypatch):
    connection = Connection(range(1, 66))
    called = []
    monkeypatch.setattr(product, "verify_schema", lambda *args: called.append(args))
    monkeypatch.setattr(
        product, "migrate_case_worker_registration", lambda *_: pytest.fail("replay performed DDL")
    )
    run(connection)
    assert called == [(connection, "fixture_runtime")]
    assert not any(query.startswith("INSERT") for query in connection.calls)


def test_unnumbered_preparation_is_not_adopted(monkeypatch):
    connection = Connection(range(1, 65), existing=True)
    monkeypatch.setattr(
        product, "migrate_case_worker_registration", lambda *_: pytest.fail("adopted preparation")
    )
    with pytest.raises(ValueError):
        run(connection)


def test_forward_rejects_nonempty_body_or_wrong_affected_count(monkeypatch):
    monkeypatch.setattr(product, "migrate_case_worker_registration", lambda *_: None)
    for rows, affected in ((1, 1), (0, 0), (0, 2)):
        connection = Connection(range(1, 65), rows=rows)
        connection.rowcount = affected
        with pytest.raises(ValueError):
            run(connection)
