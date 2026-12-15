"""Custody mechanics and refusal controls; synthetic seams are not original proof."""

import asyncio
import inspect
import os
import pickle
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from threading import Event, current_thread
from types import SimpleNamespace

import pytest
from tests.unit import test_configuration_database as database_tests
from tests.unit.test_control_launch_intent import documents, graph

from ai_support.contracts import canonical_json
from ai_support.deployment_control import control_launch_authority as product
from ai_support.deployment_control.configuration_database import _ConfigurationDatabase
from ai_support.deployment_control.control_launch_intent import ControlLaunchError

session = database_tests.session


def register_seam(owner):
    """Explicit inert provenance seam, never a production registration result."""
    value = product._Provenance(
        os.getpid(), current_thread(), asyncio.get_running_loop(), owner._opened_connection
    )
    product._ORIGINALS[owner] = value
    return value


def test_closed_interfaces_expose_no_supplied_owner_connection_or_action():
    assert set(inspect.signature(product.borrow_original_control_launch).parameters) == {
        "environment_root",
        "private_directory",
        "runtime",
        "witness",
        "original_inputs",
        "selection",
        "review_inputs",
        "verifier",
        "current_inputs",
        "current_selection",
        "current_review",
        "cancel_event",
        "expires_at",
    }
    assert set(
        inspect.signature(_ConfigurationDatabase.observe_control_launch_intent).parameters
    ) == {
        "self",
        "current_inputs",
        "current_selection",
        "current_review",
        "verifier",
    }


def test_nonoriginal_registration_cannot_change_existing_owner_admission(session):
    owner = session[0]

    async def run():
        product._register_original(owner)
        assert owner._active and owner not in product._ORIGINALS
        with pytest.raises(ControlLaunchError):
            product._entry(owner)

    asyncio.run(run())


@pytest.mark.parametrize("fault", ("forged", "copied", "closed", "connection", "pid", "loop"))
def test_public_entry_refuses_nonoriginal_or_changed_owner_before_dispatch(session, fault):
    owner = session[0]

    async def run():
        proof = register_seam(owner)
        selected = owner
        loop = None
        try:
            if fault == "forged":
                selected = object.__new__(_ConfigurationDatabase)
            elif fault == "copied":
                selected = object.__new__(_ConfigurationDatabase)
                selected.__dict__.update(owner.__dict__)
            elif fault == "closed":
                owner._active = False
            elif fault == "connection":
                owner._connection = SimpleNamespace(closed=False)
            elif fault == "pid":
                product._ORIGINALS[owner] = replace(proof, pid=proof.pid + 1)
            else:
                loop = asyncio.new_event_loop()
                product._ORIGINALS[owner] = replace(proof, loop=loop)
            with pytest.raises(ValueError):
                await selected.observe_control_launch_intent(
                    current_inputs=None, current_selection=None, current_review=None, verifier=None
                )
            assert not owner._busy and not owner._workers
        finally:
            product._invalidate_original(owner)
            if loop is not None:
                loop.close()

    asyncio.run(run())


def test_actual_foreign_thread_cannot_use_registered_owner(session):
    owner = session[0]

    async def run():
        register_seam(owner)
        try:

            def foreign():
                async def call():
                    with pytest.raises(ControlLaunchError):
                        product._entry(owner)

                asyncio.run(call())

            await asyncio.to_thread(foreign)
            assert product._entry(owner).connection is owner._opened_connection
        finally:
            product._invalidate_original(owner)

    asyncio.run(run())


def test_actual_new_event_loop_cannot_reuse_registered_owner(session):
    owner = session[0]

    async def first():
        register_seam(owner)
        assert product._entry(owner)

    async def second():
        with pytest.raises(ControlLaunchError):
            product._entry(owner)

    try:
        asyncio.run(first())
        asyncio.run(second())
    finally:
        product._invalidate_original(owner)


def test_actual_child_process_cannot_reuse_inherited_registration(session):
    owner = session[0]

    async def run():
        register_seam(owner)
        pid = os.fork()
        if pid == 0:
            try:
                product._entry(owner)
            except ControlLaunchError:
                os._exit(0)
            except BaseException:
                os._exit(2)
            os._exit(1)
        try:
            actual, status = await asyncio.to_thread(os.waitpid, pid, 0)
            assert actual == pid and os.waitstatus_to_exitcode(status) == 0
            with pytest.raises(ProcessLookupError):
                os.kill(pid, 0)
        finally:
            product._invalidate_original(owner)

    asyncio.run(run())


def test_close_invalidates_registration_before_joining_cleanup(session):
    owner, _, borrow, connection = session

    async def run():
        register_seam(owner)
        assert await owner.close()
        assert owner not in product._ORIGINALS and connection.closed and len(borrow.exits) == 1
        with pytest.raises(ControlLaunchError):
            product._entry(owner)

    asyncio.run(run())


def test_public_observation_cancellation_joins_actual_worker_then_closes(session, monkeypatch):
    owner = session[0]
    entered, release, finished = Event(), Event(), Event()

    async def observe(actual, **_arguments):
        proof = product._entry(actual)
        task = asyncio.current_task()

        def worker():
            product._check(actual, proof, task)
            entered.set()
            try:
                assert release.wait(2)
            finally:
                finished.set()

        await asyncio.to_thread(worker)

    monkeypatch.setattr(product, "_observe", observe)

    async def run():
        register_seam(owner)
        action = asyncio.create_task(
            owner.observe_control_launch_intent(
                current_inputs=None, current_selection=None, current_review=None, verifier=None
            )
        )
        try:
            while not entered.is_set():
                assert not action.done()
                await asyncio.sleep(0.005)
            action.cancel()
            await asyncio.sleep(0.05)
            assert owner._stop.is_set() and not action.done() and not finished.is_set()
            release.set()
            with pytest.raises(asyncio.CancelledError):
                await action
            assert finished.is_set() and not owner._workers and not owner._busy
        finally:
            release.set()
            await asyncio.gather(action, return_exceptions=True)
            assert await owner.close()
            assert owner not in product._ORIGINALS

    asyncio.run(run())


def protected_inputs(tmp_path):
    root = tmp_path / "originals"
    root.mkdir(mode=0o700)
    value, platform, policy_input, policy_bundle = documents()
    for name, raw in (
        ("control-launch-intent.json", canonical_json(value)),
        ("control-launch-platform-original.json", canonical_json(platform)),
        ("control-launch-policy-input.json", policy_input),
        ("control-launch-policy-bundle.json", policy_bundle),
        ("recovery.json", canonical_json(dict(recovery_generation="recovery-one"))),
    ):
        path = root / name
        path.write_bytes(raw)
        path.chmod(0o600)
    return root


@pytest.mark.parametrize("fault", ("bytes", "inode", "symlink", "mode", "hardlink"))
def test_actual_fixed_original_custody_detects_change_without_adoption(tmp_path, fault):
    root = protected_inputs(tmp_path)
    owner = SimpleNamespace(
        _lineage=SimpleNamespace(originals=SimpleNamespace(root=root)), _local=lambda: None
    )
    captured = product._files(owner)
    captured.check()
    path = root / "control-launch-intent.json"
    original = path.read_bytes()
    if fault == "bytes":
        path.write_bytes(b"{}")
    elif fault in {"inode", "symlink"}:
        replacement = root / "replacement"
        replacement.write_bytes(original)
        replacement.chmod(0o600)
        if fault == "inode":
            replacement.replace(path)
        else:
            path.unlink()
            path.symlink_to(replacement)
    elif fault == "mode":
        path.chmod(0o644)
    else:
        os.link(path, root / "hardlink")
    before = path.lstat()
    with pytest.raises(ValueError):
        captured.check()
    after = path.lstat()
    assert (before.st_dev, before.st_ino, before.st_mode) == (
        after.st_dev,
        after.st_ino,
        after.st_mode,
    )


def test_borrowed_wrapper_expires_with_owner_and_never_serializes(session):
    owner = session[0]
    facts = product.ControlLaunchObservation(canonical_json(dict(qualified_for_launch=False)))

    async def run():
        register_seam(owner)
        wrapper = product._BorrowedLaunch(owner, facts)
        assert wrapper.observation is facts
        for value in (wrapper, facts):
            with pytest.raises(TypeError):
                pickle.dumps(value)
        wrapper._active = False
        with pytest.raises(ControlLaunchError):
            _ = wrapper.observation
        wrapper._active = True
        assert await owner.close()
        with pytest.raises(ControlLaunchError):
            _ = wrapper.observation

    asyncio.run(run())


def pipeline_seam(session, monkeypatch, tmp_path):
    """Inert SQL/review/target doubles exercise only the actual lifecycle orchestration."""
    owner, lineage, _, _ = session
    root = protected_inputs(tmp_path)
    value, _, _, _ = documents()
    now = datetime.now(UTC).replace(microsecond=0)
    value["attempt"].update(
        created_at=now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        expires_at=(now + timedelta(seconds=50)).strftime("%Y-%m-%dT%H:%M:%SZ"),
    )
    _, platform, _, _ = graph(value)
    (root / "control-launch-intent.json").write_bytes(canonical_json(value))
    (root / "control-launch-platform-original.json").write_bytes(canonical_json(platform))
    lineage.originals.root = root
    monkeypatch.setattr(product, "_capture", lambda value: value)
    monkeypatch.setattr(product, "_selection", lambda value: value)
    monkeypatch.setattr(product, "_join_birth", lambda *args: None)
    rows = [SimpleNamespace(name="one", uid="two", resource_version="three")]
    snap = product._Snapshot(b"head", b"import", b"loader", "recovery")

    async def target(*args):
        return tuple(rows)

    async def review(**kwargs):
        return None

    def sql(owner, proof, task, intent, files):
        product._check(owner, proof, task)
        files.check()
        return snap

    monkeypatch.setattr(product, "_target", target)
    monkeypatch.setattr(product, "review_installation_originals", review)
    monkeypatch.setattr(product, "_capture_sql", sql)
    monkeypatch.setattr(product, "_join_current", lambda *args: {"synthetic": True})
    return owner, root, snap, sql


def test_observation_pins_helm_storage_without_granting_launch(session, monkeypatch, tmp_path):
    owner, root, _, _ = pipeline_seam(session, monkeypatch, tmp_path)
    raw = (root / "control-launch-intent.json").read_bytes()

    async def run():
        register_seam(owner)
        try:
            observation = await owner.observe_control_launch_intent(
                current_inputs=None, current_selection=None, current_review=None, verifier=None
            )
            record = observation.record
            assert record["intent_sha256"] == product.digest(raw)
            assert record["helm_storage_name"] == "sh.helm.release.v1.control-release.v1"
            for flag in (
                "qualified_for_launch",
                "qualified_for_runtime",
                "policy_semantics_verified",
            ):
                assert record[flag] is False
            assert owner._active and not owner._workers
        finally:
            assert await owner.close()
            assert owner not in product._ORIGINALS

    asyncio.run(run())


@pytest.mark.parametrize("phase", ("files", "sql", "verification"))
def test_cancellation_at_each_joined_stage_retains_custody_until_worker_finishes(
    session, monkeypatch, tmp_path, phase
):
    owner, _, _, sql = pipeline_seam(session, monkeypatch, tmp_path)
    entered, release, finished = Event(), Event(), Event()

    def block():
        entered.set()
        try:
            assert release.wait(2)
        finally:
            finished.set()

    if phase == "files":
        actual = product._files

        def files(owner):
            block()
            return actual(owner)

        monkeypatch.setattr(product, "_files", files)
    elif phase == "sql":

        def capture(*args):
            block()
            return sql(*args)

        monkeypatch.setattr(product, "_capture_sql", capture)
    else:
        from time import monotonic

        from ai_support.deployment_control import installation_originals

        monkeypatch.setattr(
            installation_originals,
            "_verify_installation_originals",
            lambda *args, **kwargs: block(),
        )

        async def review(**kwargs):
            # Exercise the actual verifier's thread-custody owner; a bare
            # to_thread double would incorrectly abandon its running thread.
            return await installation_originals._joined_verification(
                None, None, None, kwargs["cancel_event"], monotonic() + 20
            )

        monkeypatch.setattr(product, "review_installation_originals", review)

    async def run():
        register_seam(owner)
        action = asyncio.create_task(
            owner.observe_control_launch_intent(
                current_inputs=None, current_selection=None, current_review=None, verifier=None
            )
        )
        try:
            while not entered.is_set():
                assert not action.done()
                await asyncio.sleep(0.005)
            action.cancel()
            await asyncio.sleep(0.05)
            assert not action.done() and not finished.is_set()
            release.set()
            with pytest.raises(asyncio.CancelledError):
                await action
            assert finished.is_set() and not owner._workers
        finally:
            release.set()
            await asyncio.gather(action, return_exceptions=True)
            assert await owner.close()
            assert owner not in product._ORIGINALS

    asyncio.run(run())


@pytest.mark.parametrize("fault", ("head", "imported", "loader", "recovery", "file", "target"))
def test_final_recheck_refuses_drift_after_external_verification(
    session, monkeypatch, tmp_path, fault
):
    owner, root, snap, sql = pipeline_seam(session, monkeypatch, tmp_path)
    calls = []

    def capture(*args):
        calls.append("sql")
        current = sql(*args)
        if len(calls) == 2 and fault in {"head", "imported", "loader", "recovery"}:
            return replace(current, **{fault: "other" if fault == "recovery" else b"other"})
        return current

    async def review(**kwargs):
        if fault == "file":
            (root / "control-launch-policy-input.json").write_bytes(b"{}")
        return None

    targets = []

    async def target(*args):
        targets.append(True)
        return (
            SimpleNamespace(
                name="one",
                uid="two",
                resource_version=str(len(targets)) if fault == "target" else "same",
            ),
        )

    monkeypatch.setattr(product, "_capture_sql", capture)
    monkeypatch.setattr(product, "review_installation_originals", review)
    monkeypatch.setattr(product, "_target", target)

    async def run():
        register_seam(owner)
        try:
            with pytest.raises(ValueError):
                await owner.observe_control_launch_intent(
                    current_inputs=None, current_selection=None, current_review=None, verifier=None
                )
            assert len(calls) == (1 if fault == "target" else 2)
            assert not owner._workers and not owner._active
        finally:
            assert await owner.close()
            assert owner not in product._ORIGINALS

    asyncio.run(run())
