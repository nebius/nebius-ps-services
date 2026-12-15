"""Original-owner private 30-source transaction lease, never detached authority."""

from dataclasses import dataclass, replace
from time import monotonic

import psycopg
from psycopg.pq import TransactionStatus

from ai_support.contracts import canonical_json, strict_json
from ai_support.db.installation_schema import lock_schema, verify_schema
from ai_support.domain_budgets.enrollment_guard import HELD_SQL, LOCK_NAME
from ai_support.domain_budgets.enrollment_records import require

from .c10_source_footprint import _NAMES
from .domain_enrollment_authority import _original_owner
from .installation_database_io import validate_payload
from .registry import _bounds, _owner

_LATER = (
    "aep.domain_enrollment_head",
    "aep.domain_enrollment_operations",
    "aep.domain_enrollment_tail",
    "aep.local_platforms",
)
_IDENTITY_SQL = (
    "SELECT pg_catalog.pg_backend_pid(),pg_catalog.current_database(),"
    "(SELECT oid FROM pg_catalog.pg_database WHERE datname=pg_catalog.current_database()),"
    "pg_catalog.pg_current_xact_id_if_assigned()::text,current_user,session_user"
)
_FOUNDATIONS = {}


@dataclass(frozen=True, slots=True, repr=False)
class _CurrentSourceLease:
    owner: object
    connection: object
    identity: tuple
    lineage: object
    payload: bytes
    cancel: object
    stop: object
    end: float
    expires: object
    deadline: float
    guards: tuple[str, ...]

    def __reduce_ex__(self, protocol):
        raise TypeError("Current source leases cannot be serialized")


def _connection(owner):
    _original_owner(owner)
    connection = owner._opened_connection
    require(
        type(connection) is psycopg.Connection
        and owner._current_source_connection is connection
        and not connection.closed
        and connection.info.transaction_status == TransactionStatus.INTRANS,
        "c10_source_owner_unavailable",
    )
    return connection


def _assert_identity(owner, lease, connection):
    """Check originals and actual transaction custody without acquiring locks."""
    require(
        type(lease) is _CurrentSourceLease
        and lease.owner is owner
        and lease.connection is connection
        and owner._lineage is lease.lineage
        and owner._lineage.payload_raw == lease.payload
        and owner._cancel is lease.cancel
        and owner._stop is lease.stop
        and owner._end == lease.end
        and owner._expires == lease.expires
        and monotonic() < lease.deadline,
        "c10_source_lease_stale",
    )
    require(
        connection.execute(_IDENTITY_SQL).fetchone() == lease.identity, "c10_source_lease_stale"
    )
    for guard in lease.guards:
        require(
            connection.execute(HELD_SQL, (guard,)).fetchone() == (True,), "c10_source_guard_missing"
        )


def _finish_observation(owner, lease):
    owner._local()
    require(monotonic() < lease.deadline, "c10_source_lease_stale")


def _assert_foundation(owner, phase):
    require(
        getattr(owner, "_current_source_prephase", None) is phase
        and _FOUNDATIONS.get(id(owner)) is phase
        and type(phase) is _CurrentSourceLease
        and phase.guards == ("aep.foundation.migration",)
        and owner._current_source_lease is None,
        "c10_source_prephase_stale",
    )
    connection = _connection(owner)
    _assert_identity(owner, phase, connection)
    _finish_observation(owner, phase)
    return connection


def _assert_current(owner, lease):
    """Assert actual custody after every boundary; never reacquire a lost lock."""
    connection = _connection(owner)
    require(owner._current_source_lease is lease, "c10_source_lease_stale")
    _assert_identity(owner, lease, connection)
    require(
        connection.execute(
            "SELECT count(DISTINCT relation) FROM pg_catalog.pg_locks "
            "WHERE pid=pg_catalog.pg_backend_pid() AND database=%s AND granted "
            "AND locktype='relation' AND mode='ShareLock' AND relation=ANY("
            "SELECT pg_catalog.to_regclass(name)::oid FROM pg_catalog.unnest(%s::text[]) name)",
            (lease.identity[2], list(_NAMES)),
        ).fetchone()
        == (len(_NAMES),),
        "c10_source_guard_missing",
    )
    _finish_observation(owner, lease)


def _enter_foundation(owner):
    """Authenticate originals before even fixed human-reference discovery."""
    connection = _connection(owner)
    require(
        owner._current_source_lease is None
        and getattr(owner, "_current_source_prephase", None) is None,
        "c10_source_lease_stale",
    )
    payload = validate_payload(strict_json(owner._lineage.payload_raw))
    require(owner._lineage.originals.profile.domain == "application_db", "c10_source_scope")
    # This refusal precedes even the schema advisory lock and schema inspection.
    require(
        connection.execute(
            "SELECT count(*) FROM pg_catalog.pg_locks WHERE pid=pg_catalog.pg_backend_pid() "
            "AND granted AND locktype='relation' AND relation=ANY("
            "SELECT c.oid FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n "
            "ON n.oid=c.relnamespace WHERE n.nspname||'.'||c.relname=ANY(%s::text[]))",
            (list((*_NAMES, *_LATER)),),
        ).fetchone()
        == (0,),
        "c10_source_guard_order",
    )
    deadline = min(owner._end, monotonic() + 10)
    _bounds(connection)
    _owner(connection, payload["binding"])
    lock_schema(connection)
    owner._local()
    verify_schema(connection, payload["binding"], payload["schema"])
    connection.execute("SELECT pg_current_xact_id()")
    transaction = connection.execute(_IDENTITY_SQL).fetchone()
    require(
        transaction[1] == "application_db"
        and transaction[3] is not None
        and transaction[4:]
        == (payload["binding"]["owner_role"], payload["binding"]["migration_role"]),
        "c10_source_scope",
    )
    lease = _CurrentSourceLease(
        owner,
        connection,
        transaction,
        owner._lineage,
        owner._lineage.payload_raw,
        owner._cancel,
        owner._stop,
        owner._end,
        owner._expires,
        deadline,
        ("aep.foundation.migration",),
    )
    owner._current_source_prephase = lease
    _FOUNDATIONS[id(owner)] = lease
    try:
        _assert_foundation(owner, lease)
    except BaseException:
        _clear_prephase(owner)
        raise
    return lease


def _continue_current(owner, prephase):
    """Only the original active foundation phase can enter later source custody."""
    try:
        return _acquire_current(owner, prephase)
    finally:
        _clear_prephase(owner)


def _clear_prephase(owner):
    _FOUNDATIONS.pop(id(owner), None)
    owner._current_source_prephase = None


def _acquire_current(owner, prephase):
    connection = _assert_foundation(owner, prephase)
    payload = validate_payload(strict_json(prephase.payload))
    identity = payload["origin"]["identity"]
    outer = canonical_json(
        ["aep.lifecycle", identity["deployment_id"], identity["environment_id"]]
    ).decode()
    for guard in (outer, LOCK_NAME):
        connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (guard,))
        _assert_foundation(owner, prephase)
    # PostgreSQL locks a list in the specified order. Keep this a single
    # bounded statement, then verify the phase and every acquired lock.
    connection.execute(f"LOCK TABLE {', '.join(_NAMES)} IN SHARE MODE")
    _assert_foundation(owner, prephase)
    lease = replace(prephase, guards=(*prephase.guards, outer, LOCK_NAME))
    owner._current_source_prephase = None
    owner._current_source_lease = lease
    _assert_current(owner, lease)
    return lease


def _enter_current(owner):
    """Canonical enrollment prologue; its no-human path uses the same phases."""
    return _continue_current(owner, _enter_foundation(owner))
