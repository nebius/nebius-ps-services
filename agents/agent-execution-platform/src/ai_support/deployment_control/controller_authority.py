"""Fixed Q admission on the original owner's joined connection and transaction.

This phase grants neither a provider send nor a successful qualification. Its
human reference is observed before lifecycle custody and never rediscovered
under a different identity after that boundary.
"""

from __future__ import annotations

import asyncio
from contextlib import contextmanager
from dataclasses import dataclass
from threading import Event, Thread, current_thread

import psycopg
from psycopg.pq import TransactionStatus
from psycopg.rows import dict_row

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.domain import Domain
from ai_support.domain_budgets.enrollment_guard import HELD_SQL
from ai_support.domain_budgets.enrollment_records import require
from ai_support.local_operators.installation import lock_platform
from ai_support.model_configurations.qualification_publication import PublisherAdmission
from ai_support.model_configurations.qualification_relay import decode_selector
from ai_support.model_configurations.qualification_store import (
    operation_context,
    recheck_probe_candidate,
)

from .c10_source_guard import (
    _assert_current,
    _assert_foundation,
    _clear_prephase,
    _continue_current,
    _enter_foundation,
)
from .configuration_database import _require_unsealed
from .configuration_model_control import _relay_registration
from .domain_enrollment_authority import _original_owner
from .installation_database_child import _pair
from .installation_database_custody import InstallationDatabaseCleanupPending
from .installation_database_io import validate_payload
from .transport import _PROVENANCE, _SCOPE_KEY, _Peer, peer_from_scope

_HUMAN_RELATIONS = (
    "aep.tenants",
    "aep.sessions",
    "aep.identity_providers",
    "aep.principals",
    "aep.access_projects",
)
_PHASES = {}


# Strong custody survives notification cancellation and ambiguous start failure.
_INVOCATIONS = {}


@dataclass(eq=False, repr=False)
class _Invocation:
    owner: object
    controller: object
    peer: object
    selector: bytes
    task: object
    loop: object
    completion: object
    connection: object
    sequence: int
    stop: object
    deadline: float
    thread: object = None
    worker_task: object = None
    context: bytes | None = None
    start_attempted: bool = False
    started: bool = False
    joined: bool = False
    result: object = None
    error: BaseException | None = None

    def __post_init__(self):
        self.entered = Event()

    def __reduce_ex__(self, protocol):
        raise TypeError("Model qualification dispatch is not serializable")

    async def close(self):
        # No deadline extension: expired work is stopped, but still must be joined.
        if self.thread.is_alive():
            self.stop.set()
            self.owner._cancel.set()
        while self.thread.is_alive():
            try:
                await asyncio.sleep(0.025)
            except asyncio.CancelledError:
                self.stop.set()
        if self.start_attempted:
            if not (self.started or self.entered.is_set() or self.thread.ident is not None):
                return False  # start may have launched work without acknowledging it
            try:
                self.thread.join(0)
            except RuntimeError:
                return False
            if self.thread.is_alive():
                return False
        if (
            self.owner._model_qualification_phase is not None
            or self.owner._current_source_connection is not None
            or getattr(self.owner, "_current_source_lease", None) is not None
            or getattr(self.owner, "_current_source_prephase", None) is not None
            or self.connection.info.transaction_status != TransactionStatus.IDLE
        ):
            return False
        from .configuration_verification import _attempt_resources_quiet

        if not _attempt_resources_quiet(self):
            return False
        self.joined = True
        if _INVOCATIONS.get(id(self.owner)) is self:
            _INVOCATIONS.pop(id(self.owner))
        if getattr(self.owner, "_qualification_invocation", None) is self:
            self.owner._qualification_invocation = None
        return True


def _binding(invocation, *, worker_task=True):
    owner = invocation.owner
    _original_owner(owner)
    require(
        type(invocation) is _Invocation
        and _INVOCATIONS.get(id(owner)) is invocation
        and getattr(owner, "_qualification_invocation", None) is invocation
        and owner._qualification_sequence == invocation.sequence
        and owner._opened_connection is invocation.connection
        and owner._stop is invocation.stop
        and owner._end == invocation.deadline
        and owner._busy
        and tuple(owner._workers) == (invocation.task,)
        and not invocation.task.done()
        and invocation.task.get_loop() is invocation.loop
        and not invocation.joined
        and current_thread() is invocation.thread,
        "model_qualification_joined_execution_required",
    )
    if worker_task:
        try:
            caller = asyncio.current_task()
        except RuntimeError:
            caller = None
        require(
            caller is not None and caller is invocation.worker_task,
            "model_qualification_joined_execution_required",
        )
    return invocation


def _joined(owner, workers=None):
    _original_owner(owner)
    invocation = _INVOCATIONS.get(id(owner))
    require(invocation is not None, "model_qualification_joined_execution_required")
    _binding(invocation)
    actual = (invocation.task,)
    require(workers is None or workers == actual, "model_qualification_joined_owner_required")
    return actual


def _notify(invocation):
    if not invocation.completion.done():
        invocation.completion.set_result(None)


def _worker(invocation):
    # Registration was completed by the original task, before Thread.start.
    # A plain thread calling this target cannot enroll itself.
    try:
        _binding(invocation, worker_task=False)
        require(not invocation.entered.is_set(), "model_qualification_dispatch_already_entered")
        invocation.entered.set()

        async def execute():
            invocation.worker_task = asyncio.current_task()
            _binding(invocation)
            return await invocation.controller._execute_fixed(invocation)

        invocation.result = asyncio.run(execute())
        require(type(invocation.result) is bytes, "model_qualification_result_required")
    except BaseException as error:
        invocation.error = error
    finally:
        # This is only a notification. The original owner must still join Thread.
        invocation.loop.call_soon_threadsafe(_notify, invocation)


async def execute_model_qualification(owner, controller, peer, selector_bytes):
    from .configuration_model_control import ModelQualificationControl

    _original_owner(owner)
    require(type(controller) is ModelQualificationControl and controller._owner is owner)
    _peer(peer)
    decode_selector(selector_bytes)
    require(type(selector_bytes) is bytes)

    async def dispatch():
        # With eager_task_factory, base _run registers only after create_task returns.
        await asyncio.sleep(0)
        _original_owner(owner)
        task, loop = asyncio.current_task(), asyncio.get_running_loop()
        require(tuple(owner._workers) == (task,) and owner._busy)
        require(
            getattr(owner, "_qualification_invocation", None) is None
            and id(owner) not in _INVOCATIONS,
            "model_qualification_invocation_busy",
        )
        owner._qualification_sequence = getattr(owner, "_qualification_sequence", 0) + 1
        invocation = _Invocation(
            owner,
            controller,
            peer,
            selector_bytes,
            task,
            loop,
            loop.create_future(),
            owner._opened_connection,
            owner._qualification_sequence,
            owner._stop,
            owner._end,
        )
        invocation.thread = Thread(target=_worker, args=(invocation,), daemon=False)
        owner._qualification_invocation = invocation
        _INVOCATIONS[id(owner)] = invocation
        cancelled = False
        try:
            # The record is complete before the worker can run, even if it runs
            # before Thread.start returns. Cancellation here is proven unstarted.
            owner._local()
            invocation.start_attempted = True
            invocation.thread.start()
            invocation.started = True
            while not invocation.completion.done() or invocation.thread.is_alive():
                if owner._stop.is_set():
                    owner._cancel.set()
                try:
                    await asyncio.sleep(0.025)
                except asyncio.CancelledError:
                    cancelled = True
                    owner._cancel.set()
                    owner._stop.set()
            if invocation.error is not None:
                raise invocation.error
            if cancelled:
                raise asyncio.CancelledError
            owner._local()
            return invocation.result
        finally:
            if not await invocation.close():
                raise InstallationDatabaseCleanupPending(invocation) from None

    return await owner._run(dispatch)


async def _join_qualification(owner):
    invocation = _INVOCATIONS.get(id(owner))
    if invocation is None:
        from .configuration_verification import _owner_attempt_resources_quiet

        return getattr(
            owner, "_qualification_invocation", None
        ) is None and _owner_attempt_resources_quiet(owner)
    return await invocation.close()


async def _publication_lease(invocation):
    """Only the fixed coordinator operation crosses to its original event loop."""
    _binding(invocation)
    require(invocation.owner._model_qualification_phase is None)
    require(invocation.connection.info.transaction_status == TransactionStatus.IDLE)

    async def acquire():
        require(asyncio.get_running_loop() is invocation.loop)
        invocation.owner._local()
        lease = await invocation.controller._coordination.publication_lease()
        invocation.owner._local()
        return lease

    pending = acquire()
    try:
        future = asyncio.run_coroutine_threadsafe(pending, invocation.loop)
    except BaseException:
        pending.close()
        raise
    # This private worker task is never cancelled by notification cancellation.
    # Any request cancellation signals the existing stop event; the actual
    # coordinator call remains joined before this worker can terminate.
    result = await asyncio.wrap_future(future)
    _binding(invocation)
    return result


def _phase(invocation):
    _binding(invocation)
    return model_qualification_transaction(
        invocation.owner,
        domain=invocation.controller._domain,
        selector_bytes=invocation.selector,
        peer=invocation.peer,
        expected_context_bytes=invocation.context,
    )


def _current_phase(invocation, connection):
    _binding(invocation)
    phase = invocation.owner._model_qualification_phase
    require(type(phase) is ModelQualificationPhase and phase._invocation is invocation)
    require(connection is invocation.connection)
    phase.check()
    return phase


def _peer(peer):
    require(
        type(peer) is _Peer and peer.provenance is _PROVENANCE,
        "model_qualification_verified_peer_required",
    )
    # Validate the original transport wrapper; never construct a peer from a Leaf.
    return peer_from_scope({_SCOPE_KEY: peer})


def _scope(connection, selector):
    connection.execute("SELECT set_config('aep.tenant_id',%s,true)", (selector[0],))
    connection.execute("SELECT set_config('aep.project_id',%s,true)", (selector[1],))


def _reference(connection, selector):
    row = connection.execute(
        "SELECT session_hash,principal_id,context_bytes FROM aep.project_model_operations "
        "WHERE tenant_id=%s AND application_project_id=%s AND operation_id=%s "
        "AND octet_length(context_bytes) BETWEEN 1 AND 262144 "
        "AND octet_length(session_hash) BETWEEN 1 AND 512 "
        "AND octet_length(principal_id) BETWEEN 1 AND 512",
        selector,
    ).fetchone()
    require(row is not None, "model_qualification_reference_unavailable")
    return row[0], row[1], bytes(row[2])


def _session(connection, selector, reference, *, lock=False):
    row = connection.execute(
        "SELECT principal_id,identity_provider_id FROM aep.sessions "
        "WHERE tenant_id=%s AND session_hash=%s" + (" FOR SHARE" if lock else ""),
        (selector[0], reference[0]),
    ).fetchone()
    require(row is not None and row[0] == reference[1], "model_qualification_identity_changed")
    return tuple(row)


def _human(connection, domain, selector, reference, session, context):
    # This comparison precedes the Domain's resolver. Only the exact already
    # locked session/provider/principal can reach its repeated shared locks.
    require(
        _session(connection, selector, reference) == session, "model_qualification_identity_changed"
    )
    current = domain.current_project_authority(
        connection,
        selector[0],
        reference[0],
        selector[1],
        content=True,
    )
    require(
        current.current_session.principal_id == reference[1]
        and current.current_session.provider_id == session[1]
        and current.current_session.tenant_id == selector[0]
        and current.application_project_id == selector[1]
        and "project.models.manage" in current.project_permissions
        and (
            not context["project_revision"]["requires_credentials_manage"]
            or "project.credentials.manage" in current.project_permissions
        ),
        "model_qualification_authority_denied",
    )
    return current


def _lock_human(owner, prephase, domain, selector, reference, context):
    _assert_foundation(owner, prephase)
    connection = prephase.connection
    require(
        connection.execute(
            "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR SHARE", (selector[0],)
        ).fetchone()
        is not None,
        "model_qualification_authority_denied",
    )
    _assert_foundation(owner, prephase)
    session = _session(connection, selector, reference, lock=True)
    _assert_foundation(owner, prephase)
    for statement, parameters in (
        (
            "SELECT identity_provider_id FROM aep.identity_providers WHERE tenant_id=%s "
            "AND identity_provider_id=%s FOR SHARE",
            (selector[0], session[1]),
        ),
        (
            "SELECT principal_id FROM aep.principals WHERE tenant_id=%s "
            "AND principal_id=%s FOR SHARE",
            (selector[0], session[0]),
        ),
        (
            "SELECT application_project_id FROM aep.access_projects WHERE tenant_id=%s "
            "AND application_project_id=%s FOR SHARE",
            selector[:2],
        ),
    ):
        require(
            connection.execute(statement, parameters).fetchone() is not None,
            "model_qualification_authority_denied",
        )
        _assert_foundation(owner, prephase)
    _human(connection, domain, selector, reference, session, context)
    _assert_foundation(owner, prephase)
    return session


def _operation(connection, selector, reference, environment):
    require(_reference(connection, selector) == reference, "model_qualification_reference_changed")
    row = connection.execute(
        "SELECT record,configuration_id,revision,candidate_digest,environment_id,kind,state "
        "FROM aep.project_model_operations WHERE tenant_id=%s AND application_project_id=%s "
        "AND operation_id=%s AND octet_length(record::text)<=65536",
        selector,
    ).fetchone()
    require(row is not None, "model_qualification_operation_unavailable")
    context = operation_context(reference[2])
    record = strict_json(canonical_json(row[0]), max_bytes=65536)
    ContractRegistry().validate("ProjectModelOperation", record)
    project = context["project_revision"]
    require(
        tuple(record[name] for name in ("tenant_id", "application_project_id", "operation_id"))
        == selector
        and (project["tenant_id"], project["application_project_id"]) == selector[:2]
        and record["kind"] == "probe"
        and record["configuration_id"] == project["configuration_id"]
        and record["revision"] == project["revision"]
        and record["candidate_digest"] == project["candidate_digest"]
        and context["authority"]["principal_id"] == reference[1]
        and project["environment_id"] == environment
        and tuple(row[1:])
        == (
            record["configuration_id"],
            record["revision"],
            record["candidate_digest"],
            environment,
            "probe",
            record["state"],
        ),
        "model_qualification_operation_changed",
    )
    return {"record": record, "context": context}


def _platform(connection, payload, key):
    with connection.cursor(row_factory=dict_row) as cursor:
        require(_pair(cursor, payload) == "present", "model_qualification_original_changed")
        _require_unsealed(cursor, key)


@dataclass(frozen=True, slots=True, repr=False)
class ModelQualificationPhase:
    """Owner-registered transaction custody, never transferable permission."""

    _owner: object
    _lease: object
    _workers: tuple
    _domain: Domain
    _selector: tuple
    _reference: tuple
    _session: tuple
    _peer: object
    _leaf: object
    _registration: tuple
    _key: tuple
    _platform_guard: str
    _operation_bytes: bytes
    _thread: object
    _invocation: object

    def __reduce_ex__(self, protocol):
        raise TypeError("Model qualification phases cannot be serialized")

    @property
    def connection(self):
        self.check()
        return self._lease.connection

    @property
    def operation(self):
        self.check()
        return strict_json(self._operation_bytes, max_bytes=512 * 1024)

    @property
    def context_bytes(self):
        self.check()
        return self._reference[2]

    def check(self):
        owner = self._owner
        require(
            type(self) is ModelQualificationPhase
            and owner._model_qualification_phase is self
            and _PHASES.get(id(owner)) is self
            and current_thread() is self._thread
            and _INVOCATIONS.get(id(owner)) is self._invocation,
            "model_qualification_phase_stale",
        )
        _joined(owner, self._workers)
        _assert_current(owner, self._lease)
        connection = self._lease.connection
        require(
            connection.execute(HELD_SQL, (self._platform_guard,)).fetchone() == (True,),
            "model_qualification_platform_missing",
        )
        _platform(connection, validate_payload(strict_json(self._lease.payload)), self._key)
        require(
            connection.execute(
                "SELECT count(DISTINCT relation) FROM pg_catalog.pg_locks "
                "WHERE pid=pg_catalog.pg_backend_pid() AND database=%s AND granted "
                "AND locktype='relation' AND mode='RowShareLock' AND relation=ANY("
                "SELECT pg_catalog.to_regclass(name)::oid FROM pg_catalog.unnest(%s::text[]) name)",
                (self._lease.identity[2], list(_HUMAN_RELATIONS)),
            ).fetchone()
            == (len(_HUMAN_RELATIONS),),
            "model_qualification_human_custody_missing",
        )
        require(_peer(self._peer) is self._leaf, "model_qualification_peer_changed")
        require(
            _relay_registration(connection, self._leaf, *self._key) == self._registration,
            "model_qualification_relay_changed",
        )
        operation = _operation(connection, self._selector, self._reference, self._key[1])
        _human(
            connection,
            self._domain,
            self._selector,
            self._reference,
            self._session,
            operation["context"],
        )
        recheck_probe_candidate(
            connection,
            admission=PublisherAdmission(self._domain, self._selector[0], self._reference[0]),
            operation=operation,
        )
        # SQL waits may outlive session, activity, certificate or owner deadlines.
        _human(
            connection,
            self._domain,
            self._selector,
            self._reference,
            self._session,
            operation["context"],
        )
        require(
            _relay_registration(connection, self._leaf, *self._key) == self._registration,
            "model_qualification_relay_changed",
        )
        _joined(owner, self._workers)
        _assert_current(owner, self._lease)


@contextmanager
def model_qualification_transaction(owner, *, domain, selector_bytes, peer, expected_context_bytes):
    """No supplied connection, replacement transaction, callback or Case mode."""
    workers = _joined(owner)
    invocation = _INVOCATIONS[id(owner)]
    require(
        domain is invocation.controller._domain
        and peer is invocation.peer
        and selector_bytes == invocation.selector
        and expected_context_bytes == invocation.context,
        "model_qualification_invocation_changed",
    )
    require(type(domain) is Domain, "model_qualification_domain_required")
    leaf = _peer(peer)
    selected = decode_selector(selector_bytes)
    selector = tuple(
        selected[name] for name in ("tenant_id", "application_project_id", "operation_id")
    )
    if expected_context_bytes is not None:
        require(type(expected_context_bytes) is bytes, "model_qualification_context_required")
        operation_context(expected_context_bytes)
    connection = owner._opened_connection
    require(
        type(connection) is psycopg.Connection
        and not connection.closed
        and connection.info.transaction_status == TransactionStatus.IDLE
        and owner._current_source_connection is None
        and owner._model_qualification_phase is None,
        "model_qualification_fresh_transaction_required",
    )
    try:
        with connection.transaction():
            owner._current_source_connection = connection
            prephase = _enter_foundation(owner)
            _scope(connection, selector)
            reference = _reference(connection, selector)
            _assert_foundation(owner, prephase)
            context = operation_context(reference[2])
            require(
                expected_context_bytes is None or reference[2] == expected_context_bytes,
                "model_qualification_context_changed",
            )
            if invocation.context is None:
                invocation.context = reference[2]
            session = _lock_human(owner, prephase, domain, selector, reference, context)
            lease = _continue_current(owner, prephase)
            payload = validate_payload(strict_json(lease.payload))
            identity = payload["origin"]["identity"]
            key = (identity["deployment_id"], identity["environment_id"])
            lock_platform(connection, key)
            _assert_current(owner, lease)
            _platform(connection, payload, key)
            registration = _relay_registration(connection, leaf, *key)
            operation = _operation(connection, selector, reference, key[1])
            phase = ModelQualificationPhase(
                owner,
                lease,
                workers,
                domain,
                selector,
                reference,
                session,
                peer,
                leaf,
                registration,
                key,
                canonical_json(["aep.local", *key]).decode(),
                canonical_json(operation),
                current_thread(),
                invocation,
            )
            owner._model_qualification_phase = phase
            _PHASES[id(owner)] = phase
            phase.check()
            yield phase
            phase.check()
    finally:
        _PHASES.pop(id(owner), None)
        owner._model_qualification_phase = None
        owner._current_source_connection = owner._current_source_lease = None
        _clear_prephase(owner)
    owner._local()
