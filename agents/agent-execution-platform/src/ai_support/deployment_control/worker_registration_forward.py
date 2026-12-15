"""M65: register the accepted empty Case-worker binding schema exactly once."""

from psycopg import sql
from psycopg.pq import TransactionStatus

from .worker_registration_migration import migrate_case_worker_registration, verify_schema


def _require(value):
    if not value:
        raise ValueError("case_worker_forward_migration")


def migrate_case_worker_registration_forward(connection, ledger, runtime):
    """Caller owns the checked owner, foundation lock and encompassing transaction."""
    _require(connection.info.transaction_status == TransactionStatus.INTRANS)
    versions = connection.execute(
        sql.SQL("SELECT version FROM {} ORDER BY version").format(ledger)
    ).fetchall()
    _require(versions in ([(n,) for n in range(1, 65)], [(n,) for n in range(1, 66)]))
    connection.execute("SET LOCAL search_path=pg_catalog")
    if len(versions) == 65:
        verify_schema(connection, runtime)
        return
    # An unnumbered preparation is not an ordinary predecessor. Never adopt it.
    _require(
        connection.execute("SELECT to_regclass('aep.case_worker_bindings')").fetchone() == (None,)
    )
    migrate_case_worker_registration(connection, runtime)
    _require(connection.execute("SELECT count(*) FROM aep.case_worker_bindings").fetchone() == (0,))
    _require(
        connection.execute(sql.SQL("INSERT INTO {}(version) VALUES (65)").format(ledger)).rowcount
        == 1
    )
