"""M64: empty policy originals/head schema, with exact catalog replay checks."""

from psycopg import sql
from psycopg.pq import TransactionStatus

from ai_support.agents.duty_policy_catalog import verify_schema
from ai_support.agents.duty_policy_schema import create_duty_policy_schema


def migrate_duty_policy(connection, ledger, runtime):
    """Participate in the enclosing owner transaction; never publish a policy."""
    if connection.info.transaction_status != TransactionStatus.INTRANS:
        raise ValueError("duty_policy_migration")
    versions = connection.execute(
        sql.SQL("SELECT version FROM {} ORDER BY version").format(ledger)
    ).fetchall()
    if versions == [(number,) for number in range(1, 65)]:
        verify_schema(connection, runtime)
        return
    if versions != [(number,) for number in range(1, 64)]:
        raise ValueError("duty_policy_migration")
    create_duty_policy_schema(connection, runtime)
    verify_schema(connection, runtime)
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES (64)").format(ledger))
