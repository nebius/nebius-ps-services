"""One fixed publisher transaction. No callbacks, external connection or write path."""

import asyncio
from contextlib import contextmanager
from dataclasses import dataclass
from threading import current_thread
from time import monotonic

import psycopg
from psycopg.pq import TransactionStatus
from psycopg.rows import dict_row

from ai_support.contracts import canonical_json, strict_json
from ai_support.db.installation_schema import lock_schema, verify_schema
from ai_support.domain_budgets.enrollment_guard import HELD_SQL, LOCK_NAME
from ai_support.local_operators.installation import lock_platform

from . import application_funding_authority as funding
from . import budget_allocation_records as records
from .allocation_current_custody_schema import verify_schema as verify_gate
from .allocation_current_custody_store import lock_gate, read_snapshot
from .allocation_enrollment import (
    _require_allocation_preparation,
    _VerifiedAssembly,
    _verify_complete,
)
from .budget_allocation_authority import _require
from .c10_source_footprint import _NAMES
from .c10_source_guard import _IDENTITY_SQL, _LATER
from .configuration_database import _require_asa_worker, _require_unsealed
from .configuration_inputs import digest
from .installation_database_child import _pair
from .installation_database_io import validate_payload
from .registry import _bounds, _owner

_WORKERS = {}
_LEASES = {}
_STALE = "budget_allocation_owner_unavailable"


@dataclass(eq=False, slots=True, repr=False)
class _Worker:
    verified: _VerifiedAssembly
    thread: object = None
    future: object = None


class _Handle:
    __slots__ = ()

    def __reduce_ex__(self, protocol):
        raise TypeError("Publisher handles cannot be serialized")


@dataclass(eq=False, frozen=True, slots=True, repr=False)
class _Prepared(_Handle):
    state: object
    task: object
    funding: object
    command: bytes


@dataclass(eq=False, frozen=True, slots=True, repr=False)
class _Lease(_Handle):
    prepared: _Prepared
    identity: tuple
    guards: tuple
    deadline: float
    snapshot: object
    verified: _VerifiedAssembly

    @property
    def gate(self):
        return self.snapshot.head


def _prepare(owner, raw_command, *, funding_original, joint_original):
    state = _require_allocation_preparation(owner)
    task = asyncio.current_task()
    _require(
        task is not None
        and not task.cancelling()
        and owner._busy
        and tuple(owner._workers) == (task,)
        and joint_original is state.joint,
        _STALE,
    )
    command = records.command(raw_command)
    _require(
        command["action"] == "publish"
        and command["authority_sha256"] == digest(joint_original.publisher.raw),
        "budget_allocation_scope",
    )
    funding._check(funding_original, state)
    return _Prepared(state, task, funding_original, raw_command)


def _worker(prepared):
    _require(
        type(prepared) is _Prepared
        and prepared in _WORKERS
        and _WORKERS[prepared].thread is current_thread(),
        _STALE,
    )
    state = prepared.state
    _require_asa_worker(state.owner, state.proof, prepared.task, current_thread())
    _require(not prepared.task.cancelling(), _STALE)
    state.check()
    funding._check(prepared.funding, state)
    return state.connection


def _guarded(connection, guards):
    for name in guards:
        _require(connection.execute(HELD_SQL, (name,)).fetchone() == (True,), _STALE)


def _verify_lease(lease):
    _require(type(lease) is _Lease and _LEASES.get(lease) is current_thread(), _STALE)
    connection = _worker(lease.prepared)
    _require(
        monotonic() < lease.deadline
        and connection.info.transaction_status == TransactionStatus.INTRANS,
        _STALE,
    )
    _require(connection.execute(_IDENTITY_SQL).fetchone() == lease.identity, _STALE)
    _guarded(connection, lease.guards)
    _require(
        connection.execute(
            "SELECT count(DISTINCT relation) FROM pg_catalog.pg_locks "
            "WHERE pid=pg_catalog.pg_backend_pid() AND database=%s AND granted "
            "AND locktype='relation' AND mode='ShareLock' AND relation=ANY("
            "SELECT pg_catalog.to_regclass(name)::oid FROM pg_catalog.unnest(%s::text[]) name)",
            (lease.identity[2], list(_NAMES)),
        ).fetchone()
        == (len(_NAMES),),
        _STALE,
    )
    return connection


def _assert_current(lease):
    """Verify retained gate custody without requiring an open gate for historical replay."""
    connection = _verify_lease(lease)
    state = lease.prepared.state
    payload = validate_payload(strict_json(state.owner._lineage.payload_raw))
    deployment = payload["origin"]["identity"]["deployment_id"]
    gate = read_snapshot(connection, payload["binding"], deployment)
    _require(
        gate is not None
        and gate.authority == state.joint.raw
        and gate == lease.snapshot
        and _WORKERS[lease.prepared].verified == lease.verified
        and state.joint.assembly.confirmed == lease.verified.confirmed,
        "budget_allocation_original_unavailable",
    )
    _worker(lease.prepared)
    _require(monotonic() < lease.deadline, _STALE)
    return connection


@contextmanager
def _transaction(prepared):
    """Only the actual joined publisher worker may enter a new outer transaction."""
    connection = _worker(prepared)
    _require(
        type(connection) is psycopg.Connection
        and connection.autocommit
        and connection.info.transaction_status == TransactionStatus.IDLE,
        _STALE,
    )
    state = prepared.state
    payload = validate_payload(strict_json(state.owner._lineage.payload_raw))
    binding = payload["binding"]
    ident = payload["origin"]["identity"]
    deployment = ident["deployment_id"]
    key = deployment, ident["environment_id"]
    guards = (
        "aep.foundation.migration",
        "aep.budget.allocation:" + deployment,
        canonical_json(["aep.lifecycle", *key]).decode(),
        LOCK_NAME,
    )
    deadline = min(state.end, monotonic() + 10)

    def check():
        _require(_worker(prepared) is connection and monotonic() < deadline, _STALE)

    with connection.transaction():
        _bounds(connection)
        _owner(connection, binding)
        check()
        # Session advisory locks may be reacquired. Reject preheld locks before
        # the first acquisition, including the dependent relation set.
        _require(
            connection.execute(
                "SELECT count(*) FROM pg_catalog.pg_locks WHERE pid=pg_catalog.pg_backend_pid() "
                "AND granted AND (locktype='advisory' OR (locktype='relation' AND relation IN "
                "(SELECT c.oid FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n "
                "ON n.oid=c.relnamespace WHERE n.nspname||'.'||c.relname=ANY(%s::text[]))))",
                (list((*_NAMES, *_LATER, "aep.allocation_current_heads")),),
            ).fetchone()
            == (0,),
            _STALE,
        )
        lock_schema(connection)
        check()
        verify_schema(connection, binding, payload["schema"])
        verify_gate(connection, binding)
        check()
        for index, guard in enumerate(guards[1:], 1):
            connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (guard,))
            check()
            _guarded(connection, guards[: index + 1])
            if index == 1:
                lock_gate(connection, deployment)
                check()
        for relation in _NAMES:
            connection.execute(f"LOCK TABLE {relation} IN SHARE MODE")
            check()
        lock_platform(connection, key)
        check()
        with connection.cursor(row_factory=dict_row) as cursor:
            _require(_pair(cursor, payload) == "present", "budget_allocation_scope")
            _require_unsealed(cursor, key)
        check()
        gate = read_snapshot(connection, binding, deployment)
        _require(
            gate is not None and gate.authority == state.joint.raw,
            "budget_allocation_original_unavailable",
        )
        xid = connection.execute("SELECT pg_catalog.pg_current_xact_id()::text").fetchone()[0]
        identity = connection.execute(_IDENTITY_SQL).fetchone()
        _require(
            identity[1] == binding["database_name"] == "application_db"
            and identity[3] == xid
            and type(xid) is str
            and xid.isdecimal()
            and identity[4:] == (binding["owner_role"], binding["migration_role"]),
            "budget_allocation_scope",
        )
        lease = _Lease(
            prepared,
            identity,
            (*guards, canonical_json(["aep.local", *key]).decode()),
            deadline,
            gate,
            _WORKERS[prepared].verified,
        )
        _LEASES[lease] = current_thread()
        try:
            _assert_current(lease)
            yield lease
            _assert_current(lease)
        finally:
            from .allocation_publisher_absence import _PROOFS

            _PROOFS.pop(lease, None)
            _LEASES.pop(lease, None)
    check()


async def _read_original_receipt(owner, raw_command):
    """One private read-only invocation. No publication, automatic retry or recovery."""
    from .budget_allocation_publication import _reconcile_current

    async def operation():
        state = _require_allocation_preparation(owner)
        verified = await _verify_complete(owner, state.joint)
        _require(_require_allocation_preparation(owner) is state, _STALE)
        prepared = _prepare(
            owner, raw_command, funding_original=funding._load(owner), joint_original=state.joint
        )

        job = _Worker(verified)

        def inspect():
            job.thread = current_thread()
            _WORKERS[prepared] = job
            try:
                with _transaction(prepared) as lease:
                    from .allocation_publisher_absence import _consume, _ProvenAbsent

                    result = _reconcile_current(lease, raw_command)
                    if type(result) is _ProvenAbsent:
                        _consume(lease, raw_command, result)
                        # A receipt read never turns into a second publication.
                        _require(False, "budget_allocation_absent")
                    return result
            finally:
                _WORKERS.pop(prepared, None)

        future = job.future = asyncio.get_running_loop().run_in_executor(None, inspect)
        try:
            receipt = await asyncio.shield(future)
        finally:
            while not future.done():
                try:
                    await asyncio.shield(future)
                except asyncio.CancelledError:
                    continue
        _require(_require_allocation_preparation(owner) is state, _STALE)
        funding._check(prepared.funding, state)
        return receipt

    return await owner._invoke(operation)
