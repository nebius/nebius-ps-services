"""Fail-fast verifier controls; catalog and DDL proof remains native PostgreSQL."""

from types import SimpleNamespace

import pytest
from psycopg.pq import TransactionStatus

from ai_support.deployment_control.worker_registration_migration import verify_schema


@pytest.mark.parametrize("runtime", [None, True, "owner;bad", "UPPER", "x" * 64])
def test_invalid_runtime_refuses_before_catalog_queries(runtime):
    with pytest.raises(ValueError):
        verify_schema(None, runtime)


def test_verifier_requires_caller_transaction():
    connection = SimpleNamespace(info=SimpleNamespace(transaction_status=TransactionStatus.IDLE))
    with pytest.raises(ValueError):
        verify_schema(connection, "runtime")


def test_verifier_requires_unambiguous_catalog_search_path():
    connection = SimpleNamespace(
        info=SimpleNamespace(transaction_status=TransactionStatus.INTRANS),
        execute=lambda _: SimpleNamespace(fetchone=lambda: ("public",)),
    )
    with pytest.raises(ValueError):
        verify_schema(connection, "runtime")
