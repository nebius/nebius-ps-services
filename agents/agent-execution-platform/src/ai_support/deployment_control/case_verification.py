"""One private Case verification invocation, from TLS admission to joined output.

No currently registered participant can authorize these writes. In particular
the original C10 accounting owner cannot fund a new observer from model reserves.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from threading import current_thread
from time import monotonic

import psycopg
from psycopg import pq
from psycopg.rows import dict_row

from ai_support.contracts import canonical_json, strict_json
from ai_support.db.installation_schema import lock_schema, verify_schema
from ai_support.local_operators.installation import lock_platform

from . import case_verification_accounting as accounting
from . import case_verification_observer as observer
from . import case_verification_originals as originals
from . import configuration_verification as verification
from .case_verification_records import PROFILE, SCOPE, CaseVerificationSelector
from .configuration_database import _CASE_INVOCATIONS, _require_asa_worker, _require_unsealed
from .configuration_inputs import check_cancellation, digest, identity, require, timestamp, utc
from .configuration_publication import _lease_current
from .configuration_verification import CompletionReceipt
from .installation_database_child import _pair
from .installation_database_io import validate_payload
from .registry import _bounds, _clock, _guard, _owner
from .transport import _SCOPE_KEY, peer_from_scope


@dataclass(frozen=True, slots=True, eq=False, repr=False)
class _Invocation:
    database: object
    proof: object
    task: object
    connection: psycopg.Connection
    cancel: object
    stop: object
    end: float
    expires: datetime
    payload: bytes
    peer: object
    leaf: object
    selector: CaseVerificationSelector
    lease: object

    def check(self):
        db = self.database
        require(_CASE_INVOCATIONS.get(db) is self)
        require(_WORKERS.get(self) is current_thread())
        _require_asa_worker(db, self.proof, self.task, current_thread())
        require(db._opened_connection is self.connection and db._connection is self.connection)
        require(
            type(self.connection) is psycopg.Connection
            and self.connection.autocommit
            and self.connection.pgconn.ssl_in_use
        )
        require(
            db._cancel is self.cancel
            and db._stop is self.stop
            and db._end == self.end
            and db._expires == self.expires
        )
        require(
            db._lineage.payload_raw == self.payload
            and peer_from_scope({_SCOPE_KEY: self.peer}) is self.leaf
        )
        check_cancellation(self.cancel)
        check_cancellation(self.stop)
        now = datetime.now(UTC)
        self.lease.check(now)
        require(
            self.leaf.not_before <= now < min(self.leaf.not_after, self.expires)
            and monotonic() < self.end
        )


@dataclass(frozen=True, slots=True, eq=False, repr=False)
class _Phase:
    invocation: _Invocation
    transaction: object
    xid: tuple
    head: dict
    started: float

    @property
    def selector(self):
        return self.invocation.selector.record

    @property
    def key(self):
        return tuple(self.selector[k] for k in SCOPE[:2])

    @property
    def connection(self):
        return self.invocation.connection

    def check(self):
        require(_PHASES.get(self.invocation) is self)
        self.invocation.check()
        require(self.connection.info.transaction_status == pq.TransactionStatus.INTRANS)
        require(
            self.connection.execute(
                "SELECT pg_current_xact_id()::text, pg_backend_pid()"
            ).fetchone()
            == self.xid
        )
        require(monotonic() - self.started < 10)
        self.invocation.check()


class CaseVerificationAttemptOwner:
    """Only the fixed transaction can register this nontransferable handle."""

    __slots__ = ()

    def __new__(cls):
        raise TypeError("private Case attempt")

    def __reduce_ex__(self, protocol):
        raise TypeError("private Case attempt")

    @property
    def original(self):
        return _attempt(self).original


@dataclass(slots=True, repr=False)
class _Attempt:
    invocation: _Invocation
    original: originals.Originals
    claim: bytes | None = None
    dispatching: bool = False
    consumed: bool = False
    observation: tuple | None = None
    pending_deadline: datetime | None = None


_WORKERS = {}
_PHASES = {}
_ATTEMPTS = {}


def _attempt(owner):
    require(
        type(owner) is CaseVerificationAttemptOwner and owner in _ATTEMPTS,
        "case_verification_owner_required",
    )
    active = _ATTEMPTS[owner]
    active.invocation.check()
    return active


def _verify_platform(connection, payload, key):
    with connection.cursor(row_factory=dict_row) as cursor:
        require(_pair(cursor, payload) == "present")
        _require_unsealed(cursor, key)
    require(
        connection.execute(
            "SELECT recovery_generation FROM aep.local_platforms WHERE deployment_id=%s AND environment_id=%s",
            key,
        ).fetchone()
        == (payload["origin"]["identity"]["recovery_generation"],)
    )


@contextmanager
def _phase(invocation):
    require(
        type(invocation) is _Invocation
        and _CASE_INVOCATIONS.get(invocation.database) is invocation,
        "case_invocation_required",
    )
    invocation.check()
    connection = invocation.connection
    require(
        invocation not in _PHASES
        and connection.info.transaction_status == pq.TransactionStatus.IDLE
    )
    payload = validate_payload(strict_json(invocation.payload))
    expected = payload["origin"]["identity"]
    key = tuple(expected[k] for k in SCOPE[:2])
    require(key == tuple(invocation.selector.record[k] for k in SCOPE[:2]))
    started = monotonic()
    with connection.transaction() as transaction:
        _bounds(connection)
        _owner(connection, payload["binding"])
        lock_schema(connection)
        verify_schema(connection, payload["binding"], payload["schema"])
        invocation.check()
        # The successor owns tenant/project and enrollment/source locks before
        # lifecycle, current or platform reads. Never acquire these locks late.
        accounting.require_participant()
        _guard(connection, *key)
        invocation.check()
        lock_platform(connection, key)
        _verify_platform(connection, payload, key)
        head = _lease_current(connection, invocation.lease, *key)
        require(head is not None and head["recovery_generation"] == expected["recovery_generation"])
        _lease_current(connection, invocation.lease, *key, expected_fence=head["fence"])
        xid = connection.execute("SELECT pg_current_xact_id()::text, pg_backend_pid()").fetchone()
        require(xid is not None)
        phase = _Phase(invocation, transaction, xid, head, started)
        _PHASES[invocation] = phase
        try:
            phase.check()
            yield phase
            phase.check()
            _verify_platform(connection, payload, key)
            require(
                _lease_current(connection, invocation.lease, *key, expected_fence=head["fence"])
                == head
            )
            # After the final platform and lease waits, re-read all originals
            # and ages before COMMIT. The attempt may still be awaiting the
            # claim acknowledgment, so also check its pending cutoff.
            active = _live_attempt(invocation)
            require(
                active is not None and originals.current(phase) == active.original,
                "case_original_changed",
            )
            phase.check()
            _deadline(active, _clock(connection))
            invocation.check()
        finally:
            _PHASES.pop(invocation, None)
    invocation.check()


def _live_attempt(invocation):
    return next((x for x in tuple(_ATTEMPTS.values()) if x.invocation is invocation), None)


def _check_phase(phase):
    require(
        type(phase) is _Phase and _PHASES.get(phase.invocation) is phase,
        "case_verification_phase_required",
    )
    phase.check()


def prepare_case_verification_attempt(
    connection, binding, *, issuer_owner, selector_bytes, cancel_event
) -> CaseVerificationAttemptOwner:
    _check_phase(issuer_owner)
    phase = issuer_owner
    invocation = phase.invocation
    require(connection is phase.connection and cancel_event is invocation.cancel)
    require(
        type(binding) is dict
        and canonical_json(binding)
        == canonical_json(validate_payload(strict_json(invocation.payload))["binding"])
    )
    require(type(selector_bytes) is bytes and selector_bytes == invocation.selector.canonical_bytes)
    require(_live_attempt(invocation) is None)
    original = originals.current(phase)
    verification._require_current_policy()
    observer._join_startup(original, observer._installed_startup(), _clock(connection))
    originals._retain(phase, original)
    owner = object.__new__(CaseVerificationAttemptOwner)
    _ATTEMPTS[owner] = _Attempt(invocation, original)
    return owner


def _deadline(active, now):
    require(
        now < timestamp(active.original.plan.record["budget"]["deadline"]),
        "case_verification_expired",
    )
    if active.pending_deadline is not None:
        require(now < active.pending_deadline, "case_verification_expired")
    if active.claim is not None:
        require(
            now < timestamp(strict_json(active.claim)["execution_deadline"]),
            "case_verification_expired",
        )


@contextmanager
def _transaction(owner):
    active = _attempt(owner)
    with _phase(active.invocation) as phase:
        require(originals.current(phase) == active.original, "case_original_changed")
        verification._require_current_policy()
        _deadline(active, _clock(phase.connection))
        yield phase


def _read(phase, original, verification_id, reservation_id):
    require(reservation_id == original.plan.record["budget"]["reservation_id"])
    record, state = verification._read_verification_grant(
        phase.connection,
        deployment_id=phase.key[0],
        environment_id=phase.key[1],
        verification_id=identity(verification_id),
        lock=True,
    )
    require(
        record.record["profile"] == PROFILE
        and record.record["grant"]["verification_id"] == verification_id
    )
    require(
        record
        == accounting.grant_for(
            original, phase.invocation.lease.lease_name, record.record["issued_at"]
        )
    )
    require(accounting._original(phase.connection, record) == original)
    require(state["revoked_at"] is None)
    accounting.validate_state(record, state)
    phase.check()
    return record, state


def issue_case_verification(owner, *, operation_id):
    active = _attempt(owner)
    original = active.original
    plan = original.plan.record
    require(operation_id == plan["selector"]["operation_id"])
    budget = plan["budget"]
    with _transaction(owner) as phase:
        c = phase.connection
        record = accounting.grant_for(original, phase.invocation.lease.lease_name, utc(_clock(c)))
        g = record.record["grant"]
        prior = c.execute(
            "SELECT verification_id FROM aep.configuration_verification_grants WHERE operation_id=%s",
            (operation_id,),
        ).fetchone()
        if prior is not None:
            require(prior == (g["verification_id"],))
            return _read(phase, original, prior[0], budget["reservation_id"])[0]
        phase.check()
        verification._debit_budget(
            c,
            deployment_id=phase.key[0],
            root_ledger=budget["root_ledger_id"],
            policy_sha256=digest(original.policy),
            caps=verification._application_budget_caps(strict_json(original.policy)),
            amount=budget["max_tokens"],
            cost=budget["max_cost_microunits"],
        )
        phase.check()
        c.execute(
            "INSERT INTO aep.configuration_verification_grants(deployment_id,environment_id,record,record_sha256,"
            "verification_id,operation_id,request_sha256,generation,root_ledger_id,reservation_id,state) "
            "VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'issued')",
            (
                *phase.key,
                record.canonical_bytes,
                record.digest,
                g["verification_id"],
                operation_id,
                original.plan.digest,
                plan["desired_generation"],
                budget["root_ledger_id"],
                budget["reservation_id"],
            ),
        )
        return record


def reserve_case_verification(owner, *, verification_id, reservation_id):
    active = _attempt(owner)
    with _transaction(owner) as phase:
        record, state = _read(phase, active.original, verification_id, reservation_id)
        request = digest(canonical_json(record.record["fixture_manifest"]))
        if state["state"] == "issued":
            updated = phase.connection.execute(
                "UPDATE aep.configuration_verification_grants SET state='held',reservation_revision=2,"
                "reservation_request_sha256=%s,reservation_operation_id=%s WHERE verification_id=%s "
                "AND state='issued' AND reservation_revision=1 AND revoked_at IS NULL",
                (request, record.record["operation_id"], verification_id),
            )
            require(updated.rowcount == 1)
        return verification._reference(record, {**state, "revision": 2, "request_sha256": request})


def _claim_once(phase, record, state):
    _check_phase(phase)
    claim = accounting.claim_for(record, state, _clock(phase.connection))
    reservation = verification._reference(record, {**state, "revision": 2})
    verification._claimable(reservation, record, state, claim["attempt_id"])
    raw = canonical_json(claim)
    updated = phase.connection.execute(
        "UPDATE aep.configuration_verification_grants SET state='claimed',reservation_revision=3,"
        "attempt_id=%s,claim_receipt=%s WHERE verification_id=%s AND state='held' AND reservation_revision=2 "
        "AND attempt_id IS NULL AND revoked_at IS NULL",
        (claim["attempt_id"], raw, record.record["grant"]["verification_id"]),
    )
    require(updated.rowcount == 1, "case_send_already_claimed")
    phase.check()
    require(_clock(phase.connection) < timestamp(claim["execution_deadline"]))
    return raw


def claim_case_verification(owner, *, verification_id, reservation_id):
    active = _attempt(owner)
    require(active.claim is None and not active.consumed)
    with _transaction(owner) as phase:
        record, state = _read(phase, active.original, verification_id, reservation_id)
        raw = _claim_once(phase, record, state)
        active.pending_deadline = timestamp(strict_json(raw)["execution_deadline"])
    # Only an acknowledged COMMIT on this invocation permits one execution.
    # A lost acknowledgment leaves the database claim liable, never sendable.
    active.claim = raw


def _check_dispatch(owner, claim):
    active = _attempt(owner)
    require(active.consumed and active.dispatching and active.claim == canonical_json(claim))
    require(active.invocation not in _PHASES)
    require(active.invocation.connection.info.transaction_status == pq.TransactionStatus.IDLE)
    _deadline(active, datetime.now(UTC))


def _unknown(phase, record, state):
    _check_phase(phase)
    require(state["state"] == "claimed" and state["revision"] == 3)
    changed = phase.connection.execute(
        "UPDATE aep.configuration_verification_grants SET state='unknown',reservation_revision=4 "
        "WHERE verification_id=%s AND state='claimed' AND reservation_revision=3 "
        "AND attempt_id=%s AND revoked_at IS NULL",
        (record.record["grant"]["verification_id"], state["attempt_id"]),
    )
    require(changed.rowcount == 1)


def _finalize(owner, verification_id, reservation_id):
    active = _attempt(owner)
    with _transaction(owner) as phase:
        record, state = _read(phase, active.original, verification_id, reservation_id)
        if state["state"] == "completed":
            completed = verification._read_completed_verification(
                phase.connection,
                deployment_id=phase.key[0],
                environment_id=phase.key[1],
                verification_id=verification_id,
                reservation_id=reservation_id,
            )
            return CompletionReceipt(canonical_json(completed.completion))
        require(active.claim == state["claim_receipt"] and active.claim is not None)
        if state["state"] == "unknown":
            result = accounting._observation(phase.connection, active.original, record, state)
        else:
            require(state["state"] == "claimed" and active.consumed)
            result = active.observation
            accounting._store_observation(phase, owner, record, state)
        require(result is not None, "case_observation_missing")
        _, report = result
        value = report.record
        if value["cleanup_status"] == "quiescent" and None not in value["accounting"].values():
            return accounting._settle(phase, owner, record, state)
        if state["state"] == "claimed":
            _unknown(phase, record, state)
    raise ValueError("case_reconciliation_required")


def complete_case_verification(owner, *, verification_id, reservation_id) -> CompletionReceipt:
    active = _attempt(owner)
    require(not active.dispatching)
    with _transaction(owner) as phase:
        record, state = _read(phase, active.original, verification_id, reservation_id)
        if state["state"] in ("unknown", "completed"):
            active.claim = state["claim_receipt"]
            active.consumed = True
        else:
            require(
                state["state"] == "claimed"
                and state["claim_receipt"] == active.claim
                and active.claim is not None,
                "configuration_send_already_claimed",
            )
    if not active.consumed:
        active.consumed = active.dispatching = True
        try:
            active.observation = observer.observe(owner, record, strict_json(active.claim))
        finally:
            # A failed final transaction or cancellation leaves the one-use
            # claim in place. No later invocation receives send permission.
            active.dispatching = False
    return _finalize(owner, verification_id, reservation_id)


def _drive(invocation):
    require(
        type(invocation) is _Invocation and _CASE_INVOCATIONS.get(invocation.database) is invocation
    )
    require(invocation not in _WORKERS)
    _WORKERS[invocation] = current_thread()
    try:
        with _phase(invocation) as phase:
            owner = prepare_case_verification_attempt(
                phase.connection,
                validate_payload(strict_json(invocation.payload))["binding"],
                issuer_owner=phase,
                selector_bytes=invocation.selector.canonical_bytes,
                cancel_event=invocation.cancel,
            )
        grant = issue_case_verification(
            owner, operation_id=invocation.selector.record["operation_id"]
        ).record["grant"]
        ids = {
            "verification_id": grant["verification_id"],
            "reservation_id": grant["budget"]["reservation_id"],
        }
        reserve_case_verification(owner, **ids)
        with _transaction(owner) as phase:
            _, state = _read(phase, owner.original, **ids)
        if state["state"] == "held":
            claim_case_verification(owner, **ids)
        return complete_case_verification(owner, **ids)
    finally:
        for handle, attempt in tuple(_ATTEMPTS.items()):
            if attempt.invocation is invocation:
                _ATTEMPTS.pop(handle)
        _WORKERS.pop(invocation, None)
