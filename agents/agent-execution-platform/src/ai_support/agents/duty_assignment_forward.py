"""M66: register the accepted empty mandatory-duty assignment schema."""

from psycopg import sql
from psycopg.pq import TransactionStatus

from ai_support.agents.duty_assignment_schema import create_duty_assignment_schema, verify_schema


def _require(value):
    if not value:
        raise ValueError("duty_assignment_forward_migration")


def migrate_duty_assignment_forward(connection, ledger, runtime):
    """Caller owns the checked owner, foundation lock and transaction."""
    _require(connection.info.transaction_status == TransactionStatus.INTRANS)
    versions = connection.execute(
        sql.SQL("SELECT version FROM {} ORDER BY version").format(ledger)
    ).fetchall()
    _require(versions in ([(n,) for n in range(1, 66)], [(n,) for n in range(1, 67)]))
    connection.execute("SET LOCAL search_path=pg_catalog")
    if len(versions) == 66:
        verify_schema(connection, runtime)
        return
    # Unnumbered fixture preparation cannot be adopted as an ordinary predecessor.
    for name in ("aep.duty_assignment_originals", "aep.duty_assignment_heads"):
        _require(connection.execute("SELECT to_regclass(%s)", (name,)).fetchone() == (None,))
    create_duty_assignment_schema(connection, runtime)
    verify_schema(connection, runtime)
    for name in ("duty_assignment_originals", "duty_assignment_heads"):
        _require(
            connection.execute(
                sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier("aep", name))
            ).fetchone()
            == (0,)
        )
    _require(
        connection.execute(sql.SQL("INSERT INTO {}(version) VALUES (66)").format(ledger)).rowcount
        == 1
    )
