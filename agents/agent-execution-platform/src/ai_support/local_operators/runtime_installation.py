"""Transaction-local runtime predicates; supplied projections are not authority."""

from psycopg.pq import TransactionStatus
from psycopg.rows import tuple_row

from ai_support.db.binding import check_identity
from ai_support.db.installation_schema import lock_schema, verify_schema
from ai_support.deployment_control.installation_database_io import validate_payload
from ai_support.deployment_control.registry import _bounds

from .inputs import require
from .installation import lock_platform


def verify_runtime_original(connection, payload):
    """Keep the caller's transaction and row factory; never connect or change roles.

    The caller owns authenticated original capture, TLS transport, cancellation,
    the dependent operation and commit. A successful predicate is not a receipt.
    """
    payload = validate_payload(payload)
    require(connection.info.transaction_status == TransactionStatus.INTRANS)
    binding, origin = payload["binding"], payload["origin"]
    identity = origin["identity"]
    key = identity["deployment_id"], identity["environment_id"]
    with connection.cursor(row_factory=tuple_row) as cursor:
        check_identity(cursor, binding, "runtime")
        require(
            cursor.execute("SELECT session_user,current_user").fetchone()
            == (binding["runtime_role"], binding["runtime_role"])
        )
        _bounds(cursor)
        lock_schema(cursor)
        verify_schema(cursor, binding, payload["schema"])
        lock_platform(cursor, key)
        require(
            cursor.execute(
                "SELECT recovery_generation,original_installation FROM aep.local_platforms "
                "WHERE deployment_id=%s AND environment_id=%s",
                key,
            ).fetchone()
            == (identity["recovery_generation"], origin)
        )
        require(
            cursor.execute(
                "SELECT recovery_generation,record FROM aep.local_journal_pins "
                "WHERE deployment_id=%s AND environment_id=%s",
                key,
            ).fetchall()
            == [(identity["recovery_generation"], payload["pin_record"])]
        )
