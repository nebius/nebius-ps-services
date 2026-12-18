"""Cross-owner mechanics use explicit doubles, never genuine C10 authority.

Actual signature/TLS and active-publication qualification still require the real
allocation/P producer; no seeded activation is promoted to that evidence here.
"""

import asyncio
import base64
import copy
import json
import os
import pickle
import signal
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from tests.unit.test_configuration_asa_selections import selection
from tests.unit.test_configuration_database import session as _database_session
from tests.unit.test_current_source_capability import retained

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import configuration_database as database
from ai_support.deployment_control import configuration_publication as reader
from ai_support.deployment_control import installation_database_io
from ai_support.deployment_control.configuration_inputs import digest

session = _database_session

NOW = datetime(2026, 12, 4, tzinfo=UTC)


@pytest.fixture
def mechanics(session, monkeypatch):
    """SQL/custody doubles exercise wiring only; they establish no original."""
    owner, lineage, _, connection = session
    case = retained()
    environment = case.scope["environment_id"]
    entry = selection("deployment", environment)
    case.profile["spec"]["asa_execution_selections"] = [entry]
    payload = canonical_json(case.profile)
    desired = case.record["desired_revision"]
    desired["configuration_digest"] = digest(payload)
    reconstructed = copy.deepcopy(case.profile)
    reconstructed["spec"].update(
        configuration_digest=digest(payload),
        release_manifest_digest=case.record["release_manifest_digest"],
    )
    case.record["profile_sha256"] = digest(canonical_json(reconstructed))
    case.transport["bytes"]["raw_payload"] = base64.b64encode(payload).decode()
    case.transport["bytes"]["raw_revision"] = base64.b64encode(canonical_json(desired)).decode()
    case.activation["configuration_digest"] = digest(payload)
    case.activation["activation"]["configuration_digest"] = digest(payload)
    case.activation["activation"]["desired_revision"] = copy.deepcopy(desired)
    original = strict_json(lineage.payload_raw)
    original["origin"]["identity"].update(
        environment_id=environment, recovery_generation="recovery"
    )
    lineage.payload_raw = canonical_json(original)
    state = SimpleNamespace(
        head=dict(
            revision=4,
            desired_generation=2,
            active_generation=1,
            fence=2,
            lease_uid="lease",
            holder_identity="holder",
            recovery_generation="recovery",
            policy_sha256="c" * 64,
        ),
        recovery="recovery",
        clock=NOW,
        calls=[],
        after_sql=None,
    )

    class FrozenClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return state.clock if tz else state.clock.replace(tzinfo=None)

    def execute(query, parameters=()):
        state.calls.append((query, parameters))
        if query == "SHOW transaction_isolation":
            row = ("read committed",)
        elif query == "SELECT clock_timestamp()":
            row = (state.clock,)
        elif "FROM aep.configuration_publication_heads" in query:
            row = tuple(state.head.values()) if state.head else None
        elif "FROM aep.local_platforms" in query:
            row = (state.recovery,)
        elif "FROM aep.configuration_publication_imports" in query:
            raw, transport = canonical_json(case.record), canonical_json(case.transport)
            row = (raw, digest(raw), transport, digest(transport)) if parameters[-1] == 1 else None
        elif "FROM aep.configuration_publication_activations" in query:
            raw = canonical_json(case.activation) if case.activation else None
            row = (raw, digest(raw), "publication") if raw and parameters[-1] == 1 else None
        else:
            raise AssertionError("Unexpected SQL or mutation")
        if state.after_sql:
            state.after_sql(query)
        return SimpleNamespace(fetchone=lambda: row)

    monkeypatch.setattr(installation_database_io, "validate_payload", lambda value: value)
    monkeypatch.setattr(reader, "datetime", FrozenClock)
    monkeypatch.setattr(connection, "execute", execute, raising=False)
    result = SimpleNamespace(
        owner=owner,
        lineage=lineage,
        connection=connection,
        case=case,
        state=state,
        entry=entry,
        arguments=dict(tenant_id="tenant", application_project_id="project"),
    )
    # Replace only external original acquisition/opening. The product context
    # manager, exact class, ASA registration and all provenance gates stay real.
    owner._active = False
    owner._connection = owner._opened_connection = None

    @asynccontextmanager
    async def borrow(**arguments):
        yield lineage

    async def open_connection(actual):
        actual._connection = actual._opened_connection = connection
        actual._local()
        result.owner = actual

    monkeypatch.setattr(database, "_borrow_original_custody", borrow)
    monkeypatch.setattr(database._ConfigurationDatabase, "_open", open_connection)
    result.open = lambda: database.original_configuration_database(
        environment_root=None,
        private_directory=owner._directory.parent,
        runtime=None,
        witness=None,
        original_inputs=None,
        selection=None,
        review_inputs=None,
        verifier=None,
        cancel_event=threading.Event(),
        expires_at=datetime.now(UTC) + timedelta(seconds=60),
    )
    return result


def invoke(m, refusal=False):
    async def run():
        context = m.open()
        await context.__aenter__()
        try:
            if refusal:
                with pytest.raises(ValueError):
                    await m.owner.observe_current_asa_selection(**m.arguments)
            else:
                result = await m.owner.observe_current_asa_selection(**m.arguments)
                assert result.selection_bytes == canonical_json(m.entry)
                assert result.selection_digest == digest(canonical_json(m.entry))
                assert result.publication_bytes == canonical_json(m.case.activation)
                assert result.publication_digest == digest(result.publication_bytes)
                assert result.import_digest == digest(canonical_json(m.case.record))
                with pytest.raises(TypeError):
                    pickle.dumps(result)
                return result
        finally:
            await context.__aexit__(None, None, None)
            assert not m.owner._workers and m.connection.closed

    return asyncio.run(run())


def test_mechanics_active_generation_joins_exact_originals_and_owner_lifetime(mechanics):
    m = mechanics
    result = invoke(m)
    imports = [
        parameters[-1]
        for query, parameters in m.state.calls
        if "configuration_publication_imports" in query
    ]
    assert imports == [1] and m.state.head["desired_generation"] == 2
    assert m.connection.events[0] == "begin" and m.connection.events[-1] == "commit"
    with pytest.raises(ValueError):
        _ = result.selection_bytes
    assert "tenant" not in repr(result) and "project" not in repr(result)


@pytest.mark.parametrize(
    "fault",
    [
        "no-head",
        "desired-only",
        "historical",
        "missing-publication",
        "foreign-project",
        "wrong-recovery",
        "wrong-head-recovery",
        "wrong-import-recovery",
        "wrong-schema",
        "wrong-profile",
        "wrong-publication",
        "wrong-generation",
        "wrong-coverage",
        "runtime-claim",
        "wrong-loader-environment",
        "wrong-payload-digest",
        "expired",
    ],
)
def test_mechanics_refuses_missing_stale_or_substituted_current_inputs(mechanics, fault):
    m = mechanics
    if fault == "no-head":
        m.state.head = None
    elif fault == "desired-only":
        m.state.head["active_generation"] = None
    elif fault == "historical":
        m.state.head["active_generation"] = 2
    elif fault == "missing-publication":
        m.case.activation = None
    elif fault == "foreign-project":
        m.arguments["application_project_id"] = "foreign"
    elif fault == "wrong-recovery":
        m.state.recovery = "other"
    elif fault == "wrong-head-recovery":
        m.state.head["recovery_generation"] = "other"
    elif fault == "wrong-import-recovery":
        m.case.record["recovery_generation"] = "other"
    elif fault == "wrong-schema":
        m.case.record["schema_sha256"] = "f" * 64
    elif fault == "wrong-profile":
        m.case.record["profile_sha256"] = "f" * 64
    elif fault == "wrong-publication":
        m.case.activation["publication_id"] = "another"
    elif fault == "wrong-generation":
        m.case.activation["generation"] = 2
    elif fault == "wrong-coverage":
        m.case.activation["coverage_profile"] = "other"
    elif fault == "runtime-claim":
        m.case.activation["qualified_for_runtime"] = True
    elif fault == "wrong-loader-environment":
        m.case.transport["public"]["expected_environment_id"] = "other"
    elif fault == "wrong-payload-digest":
        m.case.record["desired_revision"]["configuration_digest"] = "f" * 64
    else:
        m.state.clock += timedelta(days=2)
    invoke(m, refusal=True)


@pytest.mark.parametrize("fault", ["head", "publication", "expiry", "closed"])
def test_mechanics_rechecks_after_sql_wait(mechanics, fault):
    m = mechanics
    changed = []

    def after(query):
        if "configuration_publication_activations" not in query or changed:
            return
        changed.append(True)
        if fault == "head":
            m.state.head["revision"] += 1
        elif fault == "publication":
            m.case.activation["completion_sha256"] = "d" * 64
        elif fault == "expiry":
            m.state.clock += timedelta(days=2)
        else:
            m.owner._active = False

    m.state.after_sql = after
    invoke(m, refusal=True)
    assert changed


@pytest.mark.parametrize("mode", ["task", "event"])
def test_mechanics_cancel_joins_the_original_thread_before_cleanup(mechanics, mode):
    m = mechanics
    entered, released, finished = threading.Event(), threading.Event(), threading.Event()

    def block(query):
        if "configuration_publication_heads" in query and "FOR UPDATE" in query:
            entered.set()
            try:
                assert released.wait(5)
            finally:
                finished.set()

    m.state.after_sql = block

    async def run():
        context = m.open()
        await context.__aenter__()
        task = asyncio.create_task(m.owner.observe_current_asa_selection(**m.arguments))
        try:
            async with asyncio.timeout(5):
                while not entered.is_set():
                    await asyncio.sleep(0.001)
                task.cancel() if mode == "task" else m.owner._cancel.set()
                while not m.owner._stop.is_set():
                    await asyncio.sleep(0.001)
                assert not task.done() and not finished.is_set() and not m.connection.closed
                released.set()
                with pytest.raises((asyncio.CancelledError, ValueError)):
                    await task
                assert finished.is_set()
        finally:
            released.set()
            if not task.done():
                with suppress(BaseException):
                    await task
            await context.__aexit__(None, None, None)
            assert not m.owner._workers and m.connection.closed

    asyncio.run(run())


def test_unregistered_constructor_and_lookalikes_never_reach_io(session):
    owner, _, _, connection = session

    async def run():
        try:
            for forged in (
                owner,
                object.__new__(database._ConfigurationDatabase),
                SimpleNamespace(current=True),
                None,
            ):
                with pytest.raises(ValueError):
                    await reader._observe_current_asa_selection(
                        forged, tenant_id="tenant", application_project_id="project"
                    )
            assert not connection.events
        finally:
            assert await owner.close()

    asyncio.run(run())
    forged = object.__new__(reader._CurrentAsaSelection)
    with pytest.raises(ValueError):
        _ = forged.selection_bytes
    with pytest.raises(TypeError):
        reader._CurrentAsaSelection()


def test_no_caller_import_currentness_or_generation_interface(session):
    owner, _, _, _ = session

    async def run():
        try:
            for injected in (
                dict(imported=object()),
                dict(current=True),
                dict(generation=1),
                dict(verifier=lambda: True),
            ):
                with pytest.raises(TypeError):
                    await owner.observe_current_asa_selection(
                        tenant_id="tenant", application_project_id="project", **injected
                    )
        finally:
            assert await owner.close()

    asyncio.run(run())


@pytest.mark.parametrize("boundary", ["reader", "observation"])
@pytest.mark.parametrize("foreign", ["thread", "loop", "no-loop", "inherited-pid"])
def test_real_provenance_refuses_foreign_context_before_custody(
    mechanics, monkeypatch, boundary, foreign
):
    m = mechanics
    context = m.open()
    original_getattribute = database._ConfigurationDatabase.__getattribute__
    guarded = []

    def inspected(actual, name):
        if (
            guarded
            and actual is m.owner
            and name in {"_lineage", "_connection", "_opened_connection"}
        ):
            raise AssertionError("Foreign caller reached original custody")
        return original_getattribute(actual, name)

    async def setup():
        await context.__aenter__()
        observation = await m.owner.observe_current_asa_selection(**m.arguments)
        assert observation.selection_bytes == canonical_json(m.entry)
        return observation

    async def probe(observation):
        with pytest.raises(ValueError):
            if boundary == "reader":
                await m.owner.observe_current_asa_selection(**m.arguments)
            else:
                _ = observation.selection_bytes

    with asyncio.Runner() as opening:
        executor = ThreadPoolExecutor(max_workers=1)
        opening.get_loop().set_default_executor(executor)
        observation = opening.run(setup())
        # No worker is alive at fork. Keep the original registration intact;
        # the child must refuse PID before any later context or custody check.
        executor.shutdown(wait=True)
        monkeypatch.setattr(database._ConfigurationDatabase, "__getattribute__", inspected)
        calls = len(m.state.calls)
        try:
            guarded.append(True)
            if foreign == "loop":
                asyncio.run(probe(observation))
            elif foreign == "no-loop":
                operation = probe(observation)
                try:
                    with pytest.raises(StopIteration):
                        operation.send(None)
                finally:
                    operation.close()
            elif foreign == "thread":
                failures = []

                def run():
                    try:
                        asyncio.run(probe(observation))
                    except BaseException as error:
                        failures.append(error)

                thread = threading.Thread(target=run)
                thread.start()
                thread.join(5)
                assert not thread.is_alive()
                if failures:
                    raise failures[0]
            else:
                # No TLS/database/network operation or executor remains. Only
                # the pure refusal gate runs in the inherited process; its exit
                # status is joined, with no child cleanup of parent custody.
                assert threading.active_count() == 1
                child = os.fork()
                if child == 0:
                    try:

                        def forbidden_thread_check():
                            raise AssertionError("Inherited PID reached thread inspection")

                        database.current_thread = forbidden_thread_check
                        operation = probe(observation)
                        try:
                            operation.send(None)
                        except StopIteration:
                            pass
                        else:
                            raise AssertionError("Inherited reader yielded before PID refusal")
                        finally:
                            operation.close()
                    except BaseException as error:
                        os.write(
                            2,
                            (
                                json.dumps(
                                    {
                                        "fork_error_type": type(error).__name__,
                                        "frames": [
                                            {
                                                "file": Path(frame.filename).name,
                                                "line": frame.lineno,
                                                "function": frame.name,
                                            }
                                            for frame in traceback.extract_tb(error.__traceback__)
                                        ],
                                    }
                                )
                                + "\n"
                            ).encode(),
                        )
                        os._exit(1)
                    os._exit(0)
                waited, status = 0, None
                deadline = time.monotonic() + 5
                try:
                    while not waited and time.monotonic() < deadline:
                        waited, status = os.waitpid(child, os.WNOHANG)
                        if not waited:
                            time.sleep(0.001)
                finally:
                    if not waited:
                        os.kill(child, signal.SIGKILL)
                        waited, status = os.waitpid(child, 0)
                    with pytest.raises(ProcessLookupError):
                        os.kill(child, 0)
                    receipt = os.environ.get("AEP_CONNECTION_EVIDENCE_DIR")
                    if receipt:
                        (Path(receipt) / f"asa-fork-{child}.json").write_text(
                            json.dumps(
                                {
                                    "pid": child,
                                    "waited": waited,
                                    "status": os.waitstatus_to_exitcode(status),
                                    "independently_absent": True,
                                }
                            )
                            + "\n"
                        )
                assert waited == child and os.waitstatus_to_exitcode(status) == 0
        finally:
            guarded.clear()
            opening.get_loop().set_default_executor(ThreadPoolExecutor(max_workers=1))
            opening.run(context.__aexit__(None, None, None))
        assert len(m.state.calls) == calls
        assert m.connection.closed and not m.owner._workers
        assert m.owner not in database._ASA_OWNERS
