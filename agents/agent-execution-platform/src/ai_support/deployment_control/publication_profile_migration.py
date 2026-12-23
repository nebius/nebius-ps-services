"""Unnumbered current operation-kind delta; registration owns catalog and ledger."""

import psycopg
from psycopg.pq import TransactionStatus

PREDECESSOR = "CHECK (kind = ANY (ARRAY['validate'::text, 'probe'::text, 'disable'::text]))"
SUCCESSOR = (
    "CHECK (kind = ANY (ARRAY['validate'::text, 'probe'::text, 'disable'::text, 'activate'::text]))"
)


def _require(value):
    if not value:
        raise ValueError("publication_profile_constraint_rejected")


def _constraint(connection):
    row = connection.execute(
        "SELECT pg_get_constraintdef(c.oid,true),c.convalidated,c.conislocal,c.connoinherit,"
        "pg_get_userbyid(t.relowner)=current_user,c.contype "
        "FROM pg_catalog.pg_constraint c JOIN pg_catalog.pg_class t ON t.oid=c.conrelid "
        "JOIN pg_catalog.pg_namespace n ON n.oid=t.relnamespace "
        "WHERE n.nspname='aep' AND t.relname='project_model_operations' "
        "AND c.conname='project_model_operations_kind_check'"
    ).fetchall()
    _require(len(row) == 1 and row[0][1:] == (True, True, False, True, "c"))
    return row[0][0]


def migrate_publication_profile_constraint(connection, runtime):
    """Caller verifies complete catalogs/ledger and owns this actual transaction."""
    _require(type(connection) is psycopg.Connection and not connection.closed)
    _require(connection.info.transaction_status == TransactionStatus.INTRANS)
    _require(type(runtime) is str and 0 < len(runtime) <= 63 and "\x00" not in runtime)
    connection.execute("SET LOCAL lock_timeout='2s'")
    connection.execute("SET LOCAL statement_timeout='5s'")
    connection.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended('aep.foundation.migration',0))"
    )
    connection.execute("LOCK TABLE aep.project_model_operations IN ACCESS EXCLUSIVE MODE")
    current = _constraint(connection)
    if current == SUCCESSOR:
        return
    _require(current == PREDECESSOR)
    connection.execute(
        "ALTER TABLE aep.project_model_operations "
        "DROP CONSTRAINT project_model_operations_kind_check, "
        "ADD CONSTRAINT project_model_operations_kind_check "
        "CHECK(kind IN ('validate','probe','disable','activate'))"
    )
    _require(_constraint(connection) == SUCCESSOR)
