"""Fixed original-owner gate participant; current publication remains closed.

This first contribution supplies retained read mechanics and the early lock
boundary. Local successor catalogs, acknowledgments and owner facades are separate
contributions. A detached snapshot never enables a mutation or current policy.
"""

import asyncio
from contextlib import contextmanager
from threading import current_thread
from time import monotonic
from weakref import WeakKeyDictionary

from psycopg.rows import dict_row

from ai_support.contracts import strict_json
from ai_support.db.installation_schema import lock_schema, verify_schema
from ai_support.domain_budgets.enrollment_records import EnrollmentCommand, require
from ai_support.local_operators.installation import lock_platform

from . import allocation_current_custody_records as records
from .allocation_current_custody_authority import _JointOriginal, _load
from .configuration_database import _require_asa_owner, _require_asa_worker, _require_unsealed
from .installation_database_child import _pair
from .installation_database_io import validate_payload
from .registry import _bounds, _owner

_PARTICIPANTS = WeakKeyDictionary()


class _Participant:
    def __repr__(self):
        return "<PrivateAllocationCurrentParticipant>"

    def __reduce_ex__(self, protocol):
        raise TypeError("Gate participants cannot be serialized")


def _assert_current(participant):
    """Assert an already-held early gate; never acquire or repair a late lock."""
    from .allocation_current_custody_store import _held, read_snapshot

    require(
        type(participant) is _Participant and participant in _PARTICIPANTS,
        "allocation_current_participant",
    )
    owner, proof, task, thread, connection, transaction, binding, deployment, original = (
        _PARTICIPANTS[participant]
    )
    _require_asa_worker(owner, proof, task, thread)
    original._local()
    require(owner._opened_connection is connection and owner._connection is connection)
    _held(connection, deployment)
    require(connection.execute("SELECT pg_current_xact_id()::text").fetchone() == (transaction,))
    snapshot = read_snapshot(connection, binding, deployment)
    require(
        snapshot is not None
        and snapshot.authority == original.raw
        and records.record(snapshot.head, "head")["state"] == "open",
        "allocation_current_closed",
    )
    return snapshot


@contextmanager
def _transaction(owner, proof, task, original):
    """Fixed actual connection and schema→allocation→gate→source/platform order."""
    from .allocation_current_custody_schema import verify_schema as verify_gate
    from .allocation_current_custody_store import lock_gate
    from .budget_allocation_inventory import _lock_sources

    thread = current_thread()
    _require_asa_worker(owner, proof, task, thread)
    require(type(original) is _JointOriginal and original.owner is owner)
    original._local()
    payload = validate_payload(strict_json(owner._lineage.payload_raw))
    identity = payload["origin"]["identity"]
    deployment = identity["deployment_id"]
    connection = owner._opened_connection
    started = monotonic()
    participant = _Participant()
    with connection.transaction():
        _bounds(connection)
        _owner(connection, payload["binding"])
        lock_schema(connection)
        verify_schema(connection, payload["binding"], payload["schema"])
        verify_gate(connection, payload["binding"])
        connection.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
            ("aep.budget.allocation:" + deployment,),
        )
        lock_gate(connection, deployment)
        _require_asa_worker(owner, proof, task, thread)
        _lock_sources(connection, owner._local)
        key = deployment, identity["environment_id"]
        lock_platform(connection, key)
        with connection.cursor(row_factory=dict_row) as cursor:
            require(_pair(cursor, payload) == "present")
            _require_unsealed(cursor, key)
        transaction = connection.execute("SELECT pg_current_xact_id()::text").fetchone()[0]
        _PARTICIPANTS[participant] = (
            owner,
            proof,
            task,
            thread,
            connection,
            transaction,
            payload["binding"],
            deployment,
            original,
        )
        try:
            yield participant
            _require_asa_worker(owner, proof, task, thread)
            original._local()
            require(monotonic() - started < 10)
        finally:
            _PARTICIPANTS.pop(participant, None)
    _require_asa_worker(owner, proof, task, thread)


async def _read_retained(owner, domains):
    """Fixed readback; returns inert bytes and cannot establish current authority."""
    from .allocation_current_custody_store import read_snapshot

    proof = _require_asa_owner(owner)
    task = asyncio.current_task()
    require(task is not None and owner._busy and tuple(owner._workers) == (task,))
    original = _load(owner, domains)
    await owner._refresh()
    original.recheck()

    def capture():
        with _transaction(owner, proof, task, original) as participant:
            _, _, _, _, connection, _, binding, deployment, _ = _PARTICIPANTS[participant]
            result = read_snapshot(connection, binding, deployment)
            require(result is None or result.authority == original.raw)
            return result

    result = await asyncio.to_thread(capture)
    original.recheck()
    return result


async def _original_entry(owner, domains, *, action, raw_command=None, domain=None):
    """Reserved fixed facade seam; no partial-catalog admission or detached proof."""
    _require_asa_owner(owner)
    require(action in ("reserve", "open", "deny", "reconcile"))
    original = _load(owner, domains)
    if action in ("deny", "reconcile"):
        require(type(raw_command) is bytes and len(raw_command) <= records.LIMIT)
        command = EnrollmentCommand(raw_command).record
        value = records.authority(original.raw)
        require(type(domain) is str and domain in records.DOMAINS)
        require(command["action"] == "close")
        require(command["enrollment_id"] == value["domains"][domain]["enrollment_id"])
        require(
            command["authority_sha256"] == value["domains"][domain]["enrollment_authority_sha256"]
        )
    else:
        require(raw_command is None and domain is None)
    # Packet2 supplies exact current catalogs and genuine local binding/seal
    # owners; packet3 composes them here before any original-owned gate effect.
    # No caller flag, callback or observation can bypass this missing closure.
    require(False, "allocation_current_successor_unavailable")
