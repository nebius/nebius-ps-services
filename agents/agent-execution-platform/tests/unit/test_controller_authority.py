"""Closed admission/identity controls; synthetic values confer no authority."""

import asyncio
import copy
import pickle
from dataclasses import replace
from types import SimpleNamespace

import pytest

from ai_support.deployment_control import controller_authority as product
from ai_support.deployment_control.inputs import Leaf
from ai_support.deployment_control.transport import _Peer


@pytest.mark.parametrize(
    "peer",
    [
        None,
        object(),
        SimpleNamespace(leaf=None, provenance=object()),
        Leaf("a" * 64, None, None),
        _Peer(None, object()),
    ],
)
def test_only_transport_original_peer_reaches_admission(peer):
    with pytest.raises(ValueError, match="verified_peer_required"):
        product._peer(peer)


def test_plain_caller_owner_cannot_open_a_phase():
    with (
        pytest.raises(ValueError, match="owner_unavailable"),
        product.model_qualification_transaction(
            object(), domain=None, selector_bytes=b"{}", peer=None, expected_context_bytes=None
        ),
    ):
        pytest.fail("caller owner reached phase")


def test_context_and_busy_task_membership_without_fixed_thread_cannot_admit(monkeypatch):
    owner = SimpleNamespace(_busy=True, _workers=set())
    monkeypatch.setattr(product, "_original_owner", lambda _: None)

    async def run():
        owner._workers.add(asyncio.current_task())
        with pytest.raises(ValueError, match="joined_execution_required"):
            product._joined(owner)

    asyncio.run(run())


def test_field_copy_and_owner_slot_rebinding_cannot_register_phase():
    owner = SimpleNamespace(_model_qualification_phase=None)
    phase = product.ModelQualificationPhase(owner, *([None] * 14))
    owner._model_qualification_phase = phase
    with pytest.raises(ValueError, match="phase_stale"):
        phase.check()
    product._PHASES[id(owner)] = phase
    try:
        forged = replace(phase)
        owner._model_qualification_phase = forged
        with pytest.raises(ValueError, match="phase_stale"):
            forged.check()
        for serialize in (pickle.dumps, copy.copy, copy.deepcopy):
            with pytest.raises(TypeError, match="cannot be serialized"):
                serialize(phase)
    finally:
        product._PHASES.pop(id(owner))


def test_reference_query_is_bounded_read_only_and_keeps_exact_selector():
    calls = []
    connection = SimpleNamespace(
        execute=lambda sql, args: (
            calls.append((sql, args))
            or SimpleNamespace(fetchone=lambda: ("session", "person", b"{}"))
        )
    )
    selector = ("tenant", "project", "operation")
    assert product._reference(connection, selector) == ("session", "person", b"{}")
    assert len(calls) == 1 and calls[0][1] is selector
    sql = calls[0][0]
    assert sql.startswith("SELECT ") and "FOR " not in sql and "262144" in sql
    assert "session_hash) BETWEEN 1 AND 512" in sql and "principal_id) BETWEEN 1 AND 512" in sql


def test_changed_session_identity_refuses_before_domain_can_lock_another_actor():
    connection = SimpleNamespace(
        execute=lambda *_: SimpleNamespace(fetchone=lambda: ("other", "provider"))
    )
    domain = SimpleNamespace(
        current_project_authority=lambda *_: pytest.fail("re-resolved identity")
    )
    with pytest.raises(ValueError, match="identity_changed"):
        product._human(
            connection, domain, ("t", "p", "o"), ("s", "person", b"{}"), ("person", "provider"), {}
        )


@pytest.mark.parametrize("index", range(3), ids=["session", "principal", "context"])
def test_changed_reference_refuses_before_operation_or_new_human_lookup(monkeypatch, index):
    original = ("session", "principal", b"{}")
    changed = list(original)
    changed[index] = b"changed" if index == 2 else "changed"
    monkeypatch.setattr(product, "_reference", lambda *_: tuple(changed))
    connection = SimpleNamespace(execute=lambda *_: pytest.fail("read beyond changed reference"))
    with pytest.raises(ValueError, match="reference_changed"):
        product._operation(connection, ("t", "p", "o"), original, "environment")


@pytest.fixture
def dispatch_mechanics(monkeypatch):
    """Synthetic original identity, real base lifecycle and fixed Thread dispatch."""
    import threading
    from datetime import UTC, datetime, timedelta
    from time import monotonic

    from ai_support.deployment_control.configuration_model_control import ModelQualificationControl
    from ai_support.deployment_control.domain_enrollment import _DomainEnrollmentOwner
    from ai_support.model_configurations.qualification_relay import encode_selector

    owner = object.__new__(_DomainEnrollmentOwner)
    owner._active, owner._busy, owner._workers = True, False, set()
    owner._cancel, owner._stop = threading.Event(), threading.Event()
    owner._end, owner._expires = monotonic() + 10, datetime.now(UTC) + timedelta(seconds=10)
    owner._opened_connection = SimpleNamespace(
        closed=False, info=SimpleNamespace(transaction_status=product.TransactionStatus.IDLE)
    )
    owner._connection = owner._opened_connection
    retained = []
    owner._lineage = SimpleNamespace(
        before_effect=lambda: None, owners=SimpleNamespace(retain=retained.append)
    )
    owner._current_source_connection = owner._model_qualification_phase = None
    owner._qualification_invocation, owner._qualification_sequence = None, 0
    monkeypatch.setattr(product, "_original_owner", lambda candidate: candidate._local())
    monkeypatch.setattr(product, "_peer", lambda peer: peer)
    control = object.__new__(ModelQualificationControl)
    control._owner, control._domain = owner, object()
    selector = encode_selector(
        tenant_id="tenant", application_project_id="project", operation_id="operation"
    )

    async def execute():
        return await owner._execute_model_qualification(control, object(), selector)

    yield owner, control, execute, retained
    assert not owner._workers
    assert owner._qualification_invocation is None
    assert id(owner) not in product._INVOCATIONS


@pytest.mark.parametrize("eager", [False, True])
@pytest.mark.parametrize("early_worker", [False, True])
def test_fixed_dispatch_registers_before_start_and_joins_actual_thread(
    dispatch_mechanics, monkeypatch, eager, early_worker
):
    import threading

    owner, control, execute, _ = dispatch_mechanics
    observed = []
    start = threading.Thread.start

    async def fixed(invocation):
        product._binding(invocation)
        observed.append(invocation)
        assert invocation.thread is threading.current_thread()
        assert not invocation.thread.daemon
        return b"detached"

    control._execute_fixed = fixed
    if early_worker:

        def early(thread):
            start(thread)
            thread.join(2)
            assert not thread.is_alive()

        monkeypatch.setattr(threading.Thread, "start", early)

    async def run():
        if eager:
            asyncio.get_running_loop().set_task_factory(asyncio.eager_task_factory)
        assert await execute() == b"detached"

    asyncio.run(run())
    assert len(observed) == 1 and observed[0].joined
    assert not observed[0].thread.is_alive()
    assert not owner._stop.is_set()


def test_copied_context_other_task_plain_thread_and_worker_target_cannot_admit(dispatch_mechanics):
    from concurrent.futures import ThreadPoolExecutor
    from contextvars import copy_context

    owner, control, execute, _ = dispatch_mechanics
    failures = []

    async def fixed(invocation):
        context = copy_context()

        async def unrelated():
            with pytest.raises(ValueError, match="joined_execution_required"):
                product._joined(owner)
            failures.append("task")

        await asyncio.create_task(unrelated(), context=context.copy())

        def unrelated_thread():
            with pytest.raises(ValueError, match="joined_execution_required"):
                product._joined(owner)
            failures.append("thread")

        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(context.run, unrelated_thread).result(timeout=2)
            # A copied record cannot enroll itself by calling the fixed target.
            copied = replace(invocation)
            pool.submit(product._worker, copied).result(timeout=2)
            assert isinstance(copied.error, ValueError)
        product._joined(owner)
        return b"complete"

    control._execute_fixed = fixed
    assert asyncio.run(execute()) == b"complete"
    assert failures == ["task", "thread"]


@pytest.mark.parametrize("fault", ["sequence", "registry", "task", "connection", "deadline"])
def test_registered_fields_cannot_be_substituted(dispatch_mechanics, fault):
    owner, control, execute, _ = dispatch_mechanics

    async def fixed(invocation):
        if fault == "registry":
            saved = product._INVOCATIONS[id(owner)]
            product._INVOCATIONS[id(owner)] = replace(invocation)
            try:
                with pytest.raises(ValueError, match="joined_execution_required"):
                    product._binding(invocation)
            finally:
                product._INVOCATIONS[id(owner)] = saved
        else:
            field = {
                "sequence": "sequence",
                "task": "task",
                "connection": "connection",
                "deadline": "deadline",
            }[fault]
            saved = getattr(invocation, field)
            setattr(invocation, field, object())
            try:
                with pytest.raises(ValueError, match="joined_execution_required"):
                    product._binding(invocation)
            finally:
                setattr(invocation, field, saved)
        return b"complete"

    control._execute_fixed = fixed
    assert asyncio.run(execute()) == b"complete"


@pytest.mark.parametrize("cancel", [False, True])
def test_notification_is_not_thread_cleanup_and_repeated_cancel_still_joins(
    dispatch_mechanics, cancel
):
    import threading

    owner, control, execute, _ = dispatch_mechanics
    running, release = threading.Event(), threading.Event()
    actual = []

    async def fixed(invocation):
        actual.append(invocation)
        invocation.loop.call_soon_threadsafe(product._notify, invocation)
        running.set()
        assert release.wait(3)
        return b"complete"

    control._execute_fixed = fixed

    async def run():
        task = asyncio.create_task(execute())
        while not running.is_set():
            await asyncio.sleep(0.005)
        assert actual[0].completion.done()
        for _ in range(3):
            if cancel:
                task.cancel()
            await asyncio.sleep(0.03)
            assert not task.done()
            assert actual[0].thread.is_alive()
            assert owner._qualification_invocation is actual[0]
        release.set()
        if cancel:
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            assert await task == b"complete"

    try:
        asyncio.run(run())
    finally:
        release.set()
    assert actual[0].joined and not actual[0].thread.is_alive()


def test_ambiguous_start_failure_retains_custody_until_actual_thread_is_joined(
    dispatch_mechanics, monkeypatch
):
    import threading

    owner, control, execute, retained = dispatch_mechanics
    start = threading.Thread.start
    calls = []

    async def fixed(_):
        calls.append("implementation")
        return b"complete"

    control._execute_fixed = fixed

    def ambiguous(_thread):
        raise RuntimeError("ambiguous-start")

    monkeypatch.setattr(threading.Thread, "start", ambiguous)

    async def run():
        with pytest.raises(product.InstallationDatabaseCleanupPending) as caught:
            await execute()
        invocation = caught.value.owner
        assert owner._qualification_invocation is invocation
        assert not await product._join_qualification(owner)
        # Independent test recovery: actually start and join the exact retained
        # Thread. Invalidated owner prevents SQL; no guessed unstarted release.
        start(invocation.thread)
        while invocation.thread.is_alive():
            await asyncio.sleep(0.005)
        assert await product._join_qualification(owner)
        assert invocation.joined

    asyncio.run(run())
    assert retained and calls == []


def test_cancel_before_thread_start_allocates_no_worker(dispatch_mechanics, monkeypatch):
    owner, control, execute, _ = dispatch_mechanics
    original = product._Invocation
    starts = []

    class CancelBeforeStart(original):
        def __post_init__(self):
            super().__post_init__()
            owner._cancel.set()

    monkeypatch.setattr(product, "_Invocation", CancelBeforeStart)
    monkeypatch.setattr(product.Thread, "start", lambda _: starts.append("started"))
    with pytest.raises(RuntimeError, match="verification_cancelled"):
        asyncio.run(execute())
    assert starts == []


def test_live_invocation_refuses_concurrent_entry_and_retired_record_reuse(dispatch_mechanics):
    import threading

    owner, control, execute, _ = dispatch_mechanics
    running, release = threading.Event(), threading.Event()
    records = []

    async def fixed(invocation):
        records.append(invocation)
        running.set()
        assert release.wait(3)
        return b"complete"

    control._execute_fixed = fixed

    async def run():
        task = asyncio.create_task(execute())
        while not running.is_set():
            await asyncio.sleep(0.005)
        with pytest.raises(ValueError):
            await execute()
        release.set()
        assert await task == b"complete"
        with pytest.raises(ValueError, match="joined_execution_required"):
            product._binding(records[0])

    try:
        asyncio.run(run())
    finally:
        release.set()
    assert len(records) == 1


def test_coordinator_uses_original_loop_and_never_receives_sql_admission(dispatch_mechanics):
    owner, control, execute, _ = dispatch_mechanics
    loops = []

    async def lease():
        loops.append(asyncio.get_running_loop())
        with pytest.raises(ValueError, match="joined_execution_required"):
            product._joined(owner)
        return object()

    control._coordination = SimpleNamespace(publication_lease=lease)

    async def fixed(invocation):
        assert asyncio.get_running_loop() is not invocation.loop
        await product._publication_lease(invocation)
        product._binding(invocation)
        return b"complete"

    control._execute_fixed = fixed

    async def run():
        original = asyncio.get_running_loop()
        assert await execute() == b"complete"
        assert loops == [original]

    asyncio.run(run())


def test_unquiet_provider_owner_blocks_dispatch_and_protected_cleanup(
    dispatch_mechanics, monkeypatch
):
    import os

    from ai_support.deployment_control import configuration_verification as verification
    from ai_support.model_configurations import qualification_fixture as fixture

    owner, control, execute, retained = dispatch_mechanics
    from ai_support.deployment_control.configuration_database import _ConfigurationDatabase

    protected_cleanup = []

    async def cleanup(_owner):
        protected_cleanup.extend(["connection", "protected-files", "witness"])
        return True

    monkeypatch.setattr(_ConfigurationDatabase, "_cleanup", cleanup)
    attempts = []
    trial = object.__new__(fixture.ControlledResponsesTrial)
    trial._pid = os.getpid()
    trial._started = True
    trial._target = SimpleNamespace(poll=lambda: None)
    trial._executor = trial._listener = trial._tls_directory = None
    trial._retained_descriptors = ()
    fixture._OWNERS.add(trial)

    async def fixed(invocation):
        attempt = object.__new__(verification.VerificationAttemptOwner)
        attempt._invocation, attempt._trial = invocation, trial
        verification._ATTEMPTS.add(attempt)
        attempts.append(attempt)
        return b"complete"

    control._execute_fixed = fixed

    async def run():
        with pytest.raises(product.InstallationDatabaseCleanupPending) as caught:
            await execute()
        invocation = caught.value.owner
        assert not invocation.thread.is_alive()
        assert not await product._join_qualification(owner)
        assert not await owner._cleanup()
        assert protected_cleanup == []
        assert owner._qualification_invocation is invocation
        # Fixture only: there never was an actual process. Remove the explicit
        # synthetic busy observation before independently checking retained join.
        trial._target = None
        assert await product._join_qualification(owner)
        assert invocation.joined
        assert await owner._cleanup()
        assert protected_cleanup == ["connection", "protected-files", "witness"]

    try:
        asyncio.run(run())
    finally:
        fixture._OWNERS.discard(trial)
        for attempt in attempts:
            verification._ATTEMPTS.discard(attempt)


@pytest.mark.parametrize(
    "operation_name",
    [
        "prepare",
        "issue",
        "reserve",
        "claim",
        "deadline",
        "unknown",
        "complete",
        "qualification",
        "accounting",
    ],
)
def test_each_consumer_refuses_retired_invocation_before_sql(dispatch_mechanics, operation_name):
    from pathlib import Path
    from threading import Event

    from tests.fixtures.configuration_accounting import history
    from tests.unit.test_configuration_verification import issuing_record, plan, state

    from ai_support.contracts import canonical_json, strict_json
    from ai_support.deployment_control import configuration_verification as verification
    from ai_support.deployment_control.configuration_inputs import CanonicalRecord
    from ai_support.model_configurations.qualification_store import record_model_qualification

    owner, control, execute, _ = dispatch_mechanics
    records = []
    control._binding = {}
    control._coordination = object()

    async def fixed(invocation):
        records.append(invocation)
        return b"complete"

    control._execute_fixed = fixed
    asyncio.run(execute())
    invocation = records[0]
    connection = owner._opened_connection
    connection.execute = lambda *_a, **_k: pytest.fail("retired authority reached SQL")
    row = history()[0]
    original = {
        "record": strict_json(row["operation_record"]),
        "context": strict_json(row["operation_context"]),
    }
    raw_plan = canonical_json(plan())
    attempt = verification.VerificationAttemptOwner(
        verification._ATTEMPT_TOKEN,
        connection=connection,
        binding={},
        invocation=invocation,
        raw_plan=raw_plan,
        plan=SimpleNamespace(fixture_manifest_bytes=b"{}", request_bytes=b"request"),
        trial=SimpleNamespace(manifest_bytes=b"{}"),
        deployment_id="deployment",
        environment_id="environment",
        original_operation=original,
    )
    ids = dict(
        deployment_id="deployment",
        environment_id="environment",
        verification_id="verification",
        reservation_id="reservation",
        operation_id="operation",
    )
    attempt._attempt_bytes = canonical_json({**ids, "attempt_id": "attempt"})
    reservation = verification._reference(issuing_record(raw_plan), state())
    try:
        with pytest.raises(ValueError, match="joined_execution_required"):
            match operation_name:
                case "prepare":
                    verification.prepare_model_verification_attempt(
                        connection,
                        {},
                        invocation=invocation,
                        deployment_id="deployment",
                        environment_id="environment",
                        operation_id="operation",
                        ca_file=Path("/fixture/ca"),
                        certificate_file=Path("/fixture/cert"),
                        private_key_file=Path("/fixture/key"),
                        cancel_event=Event(),
                    )
                case "issue":
                    asyncio.run(
                        verification.issue_verification(
                            connection,
                            {},
                            deployment_id="deployment",
                            environment_id="environment",
                            operation_id=plan()["operation_id"],
                            coordination_owner=control._coordination,
                            attempt_owner=attempt,
                            cancel_event=Event(),
                        )
                    )
                case "reserve":
                    verification.reserve_verification(
                        connection,
                        {},
                        deployment_id="deployment",
                        environment_id="environment",
                        verification_id="verification",
                        operation_id="operation",
                        request_bytes=b"request",
                        attempt_owner=attempt,
                        cancel_event=Event(),
                    )
                case "claim":
                    asyncio.run(
                        verification.claim_verification_send(
                            connection,
                            {},
                            reservation=reservation,
                            attempt_id="attempt",
                            coordination_owner=control._coordination,
                            attempt_owner=attempt,
                            cancel_event=Event(),
                        )
                    )
                case "deadline":
                    verification._dispatch_deadline(attempt, CanonicalRecord(b"{}"))
                case "unknown":
                    verification.mark_verification_unknown(
                        connection,
                        {},
                        deployment_id="deployment",
                        environment_id="environment",
                        verification_id="verification",
                        attempt_id="attempt",
                        attempt_owner=attempt,
                    )
                case "complete":
                    verification.complete_model_verification(attempt, **ids)
                case "qualification":
                    record_model_qualification(connection, {}, owner=attempt, **ids)
                case "accounting":
                    attempt.read_accounting(**ids)
    finally:
        verification._ATTEMPTS.discard(attempt)


def test_owner_deadline_signals_existing_provider_cancel_and_joins(dispatch_mechanics):
    from time import monotonic

    owner, control, execute, _ = dispatch_mechanics
    owner._end = monotonic() + 0.15
    actual = []

    async def fixed(invocation):
        actual.append(invocation)
        assert owner._cancel.wait(2), "original deadline did not stop provider"
        return b"stopped"

    control._execute_fixed = fixed
    with pytest.raises((RuntimeError, ValueError)):
        asyncio.run(execute())
    assert owner._cancel.is_set()
    assert actual[0].joined and not actual[0].thread.is_alive()


def test_start_raises_after_launch_still_signals_provider_and_joins(
    dispatch_mechanics, monkeypatch
):
    import threading

    owner, control, execute, _ = dispatch_mechanics
    actual = []
    launched = threading.Event()
    start = threading.Thread.start

    async def fixed(invocation):
        actual.append(invocation)
        launched.set()
        assert owner._cancel.wait(1), "start failure did not signal actual provider cancellation"
        return b"stopped"

    control._execute_fixed = fixed

    def started_then_raised(thread):
        start(thread)
        assert launched.wait(1)
        assert thread.is_alive()
        raise RuntimeError("start acknowledgement lost")

    monkeypatch.setattr(threading.Thread, "start", started_then_raised)
    with pytest.raises(RuntimeError, match="acknowledgement lost|verification_cancelled"):
        asyncio.run(execute())
    assert owner._cancel.is_set()
    assert len(actual) == 1 and actual[0].joined and not actual[0].thread.is_alive()
