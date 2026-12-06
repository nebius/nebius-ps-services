"""Composition/uncertainty controls with explicitly modeled verification and Helm."""

import asyncio
import copy
import inspect
import threading
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest
from tests.fixtures.foundation_apply import FoundationServer, documents, stored_release
from tests.unit.test_configuration_review_reader import certificate_material
from tests.unit.test_kubernetes_ownership import protected

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import foundation_apply as owner
from ai_support.deployment_control import foundation_inputs as inputs_owner
from ai_support.deployment_control.foundation_observation import _path, _release_path


@pytest.fixture
def harness(tmp_path, monkeypatch):
    fixture = documents(tmp_path)
    ca, _ = certificate_material()
    ca_path = protected(tmp_path / "ca", ca)
    bearer_path = protected(tmp_path / "bearer", b"synthetic-fixture")
    target = {
        "schema_version": 1,
        "api_origin": "https://kubernetes.invalid",
        "ca_file": str(ca_path),
        "token_file": str(bearer_path),
        "deployment_id": "deployment",
        "environment_id": "environment",
        "owner_id": "owner",
        "cluster_binding": "cluster",
        "control_namespace": "control",
    }
    tool = protected(tmp_path / "tool", b"not-executed-fixture")
    invocation = {
        "schema_version": 1,
        "operation_id": "operation",
        "attempt_id": "attempt",
        "expires_at": (datetime.now(UTC) + timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "helm_version": "4.3.2",
        "helm_sha256": owner._digest(tool.read_bytes()),
        "cosign_sha256": owner._digest(tool.read_bytes()),
    }
    root = tmp_path / "private"
    root.mkdir(mode=0o700)
    target_path = protected(tmp_path / "target.json", canonical_json(target))
    invocation_path = protected(tmp_path / "invocation.json", canonical_json(invocation))
    arguments = dict(
        original=fixture.original,
        target_path=target_path,
        invocation_path=invocation_path,
        cosign_executable=tool,
        helm_executable=tool,
        private_directory=root,
    )
    server, calls = FoundationServer(), []
    state = SimpleNamespace(
        fixture=fixture,
        server=server,
        calls=calls,
        arguments=arguments,
        cancel_event=threading.Event(),
        fault=None,
        exit_code=0,
        root=root,
    )
    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        owner.protocol.httpx,
        "AsyncClient",
        lambda **kwargs: real_client(**kwargs, transport=httpx.MockTransport(server.handle)),
    )
    monkeypatch.setattr(owner, "_verify", lambda *args, **kwargs: fixture.prepared)
    monkeypatch.setattr(owner, "_rehash", lambda *args, **kwargs: None)
    monkeypatch.setattr(inputs_owner, "_recheck", lambda *args: None)
    monkeypatch.setattr(owner.configuration_artifacts, "_schemas", lambda: ({}, {}, b"schema"))
    monkeypatch.setattr(owner._Helm, "_group_present", lambda self: False)

    async def stop(self):
        self.quiet = True

    monkeypatch.setattr(owner._Helm, "stop", stop)

    async def run(self, operation, args, **kwargs):
        calls.append((operation, args))
        self.commands.append(operation)
        if operation.startswith("show"):
            return 0, fixture.members["Chart.yaml"]
        if operation == "template":
            return 0, fixture.render
        receipts = [value for value in server.objects.values() if value["kind"] == "ConfigMap"]
        assert len(receipts) == 1 and receipts[0]["data"]["state"] == "submitted"
        leases = [value for value in server.objects.values() if value["kind"] == "Lease"]
        assert (
            leases[0]["metadata"]["annotations"]["aep.nebius.com/attempt-receipt-uid"]
            == receipts[0]["metadata"]["uid"]
        )
        if state.fault == "spawn-failed":
            self.spawn_failed = True
            raise OSError("modeled definite spawn failure")
        self.started = True
        self.child = SimpleNamespace(poll=lambda: state.exit_code, returncode=state.exit_code)
        self.quiet = True
        if state.fault == "cancel":
            raise asyncio.CancelledError
        for index, expected in enumerate(fixture.objects):
            value = copy.deepcopy(expected)
            value["metadata"].update(uid=f"resource-{index}", resourceVersion=str(index + 100))
            value["metadata"]["annotations"].update(
                {
                    "meta.helm.sh/release-name": "foundation",
                    "meta.helm.sh/release-namespace": "control",
                }
            )
            server.objects[_path(expected)] = value
        secret, _ = stored_release(
            fixture, receipts[0]["data"]["intent_sha256"], cancel_event=state.cancel_event
        )
        server.objects[_release_path(fixture.instance)] = secret
        if state.fault == "missing-record":
            del server.objects[_release_path(fixture.instance)]
        elif state.fault == "pending":
            secret["metadata"]["labels"]["status"] = "pending-install"
        elif state.fault == "wrong-quota":
            next(value for value in server.objects.values() if value["kind"] == "ResourceQuota")[
                "spec"
            ]["hard"]["pods"] = "21"
        elif state.fault == "lost-lease":
            leases[0]["spec"]["holderIdentity"] = "foreign"
        elif state.fault == "authority-change":
            target_path.write_bytes(canonical_json(target | {"owner_id": "foreign"}))
        return state.exit_code, b"{}"

    monkeypatch.setattr(owner._Helm, "run", run)
    return state


def test_one_fixed_install_requires_submitted_receipt_and_real_postconditions(harness):
    result = asyncio.run(
        owner.apply_foundation(**harness.arguments, cancel_event=harness.cancel_event)
    )
    assert result.state == "observed" and not result.qualified_for_runtime
    assert result.coordination.holder_identity == ""
    assert [row[0] for row in harness.calls] == [
        "show-installed",
        "show-archive",
        "template",
        "install",
    ]
    args = harness.calls[-1][1]
    assert all(
        flag in args
        for flag in [
            "--no-hooks",
            "--skip-crds",
            "--server-side=false",
            "--wait=hookOnly",
            "--hide-notes",
        ]
    )
    assert not any(
        flag in args
        for flag in ["--rollback-on-failure", "--create-namespace", "--take-ownership", "--replace"]
    )
    for name in ("target-ca.pem", "target-token", "kubeconfig.json"):
        assert not (harness.root / name).exists()
    receipt = next(
        value for value in harness.server.objects.values() if value["kind"] == "ConfigMap"
    )
    assert len(strict_json(receipt["data"]["observations"].encode())) == 15


@pytest.mark.parametrize(
    "fault", ["missing-record", "pending", "wrong-quota", "lost-lease", "authority-change"]
)
def test_zero_exit_partial_or_changed_authority_is_unknown_without_second_apply(harness, fault):
    harness.fault = fault
    result = asyncio.run(
        owner.apply_foundation(**harness.arguments, cancel_event=harness.cancel_event)
    )
    assert result.state == "unknown"
    assert [row[0] for row in harness.calls].count("install") == 1
    assert (
        next(value for value in harness.server.objects.values() if value["kind"] == "Lease")[
            "spec"
        ]["holderIdentity"]
        != ""
    )


def test_nonzero_exit_with_full_current_postconditions_can_complete(harness):
    harness.exit_code = 7
    result = asyncio.run(
        owner.apply_foundation(**harness.arguments, cancel_event=harness.cancel_event)
    )
    assert result.state == "observed" and result.child_exit_code == 7


def test_definite_no_child_failure_requires_fresh_absent_state_and_releases(harness):
    harness.fault = "spawn-failed"
    result = asyncio.run(
        owner.apply_foundation(**harness.arguments, cancel_event=harness.cancel_event)
    )
    assert result.state == "failed" and result.coordination.holder_identity == ""
    assert (
        len(
            [
                method
                for method, path, _ in harness.server.requests
                if method == "GET" and "resourcequotas/aep-foundation-quota" in path
            ]
        )
        == 10
    )


@pytest.mark.parametrize("stage", ["submit", "terminal", "release"])
def test_lost_ack_only_reads_exact_same_owner_never_replays_write(harness, stage):
    lost = []

    def response(request, result):
        if request.method == "PUT":
            value = strict_json(request.content)
            matches = (
                (stage == "submit" and value.get("data", {}).get("state") == "submitted")
                or (stage == "terminal" and value.get("data", {}).get("state") == "observed")
                or (stage == "release" and value.get("spec", {}).get("holderIdentity") == "")
            )
            if matches:
                lost.append(len(harness.server.requests))
                raise httpx.ReadError("modeled acknowledgement loss")
        return result

    harness.server.after = response
    result = asyncio.run(
        owner.apply_foundation(**harness.arguments, cancel_event=harness.cancel_event)
    )
    assert len(lost) == 1
    assert result.state == ("observed" if stage == "release" else "unknown")
    assert all(method == "GET" for method, _, _ in harness.server.requests[lost[0] :])
    assert [row[0] for row in harness.calls].count("install") == (0 if stage == "submit" else 1)


def test_cancellation_preserves_submitted_attempt_and_cleans_custody(harness):
    harness.fault = "cancel"
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(owner.apply_foundation(**harness.arguments, cancel_event=harness.cancel_event))
    receipt = next(
        value for value in harness.server.objects.values() if value["kind"] == "ConfigMap"
    )
    assert receipt["data"]["state"] == "submitted"
    assert not (harness.root / "kubeconfig.json").exists()
    assert harness.cancel_event.is_set()


@pytest.mark.parametrize("trigger", ["event", "task"])
def test_original_verifier_cancellation_joins_same_event_worker(monkeypatch, trigger):
    event, entered, release, exited = (threading.Event() for _ in range(4))

    def verify(*args, cancel_event):
        assert cancel_event is event
        entered.set()
        try:
            assert release.wait(3)
            raise RuntimeError("verification_cancelled")
        finally:
            exited.set()

    monkeypatch.setattr(owner, "_verify", verify)

    async def exercise():
        task = asyncio.create_task(owner._verify_originals(None, None, None, cancel_event=event))
        try:
            async with asyncio.timeout(2):
                while not entered.is_set():
                    await asyncio.sleep(0.001)
                if trigger == "event":
                    event.set()
                else:
                    task.cancel()
                while not event.is_set():
                    await asyncio.sleep(0.001)
                await asyncio.sleep(0.06)
                task.cancel()
                await asyncio.sleep(0)
                assert not task.done() and not exited.is_set()
        finally:
            release.set()
            with pytest.raises(asyncio.CancelledError):
                await task
        assert exited.is_set()

    asyncio.run(exercise())


def test_original_verifier_task_creation_failure_closes_unscheduled_coroutine(monkeypatch):
    event, pending = threading.Event(), []
    monkeypatch.setattr(owner, "_verify", lambda *_args, **_kwargs: pytest.fail("no worker"))

    def refuse(coroutine):
        pending.append(coroutine)
        raise RuntimeError("task_creation_failed")

    async def exercise():
        with monkeypatch.context() as patch:
            patch.setattr(asyncio, "create_task", refuse)
            with pytest.raises(RuntimeError, match="^task_creation_failed$"):
                await owner._verify_originals(None, None, None, cancel_event=event)

    asyncio.run(exercise())
    assert event.is_set() and len(pending) == 1
    assert inspect.getcoroutinestate(pending[0]) == inspect.CORO_CLOSED


def test_cancellation_during_settlement_preserves_conservative_unknown_bookkeeping():
    event = threading.Event()
    writes = []

    async def read(authority):
        assert authority.cancel_event is event
        event.set()

    async def mark_unknown():
        writes.append("unknown")

    coordinator = SimpleNamespace(
        _foundation_readback=read, mark_unknown=mark_unknown, _blocked=False, _released=False
    )
    observation = asyncio.run(
        owner._settle(coordinator, "a" * 64, 1, SimpleNamespace(cancel_event=event))
    )
    assert writes == ["unknown"] and observation.state == "unknown"
    assert event.is_set()


def test_unowned_private_directory_failure_never_deletes_existing_credentials(harness):
    path = harness.root / "kubeconfig.json"
    path.write_bytes(b"existing-user-file")
    with pytest.raises(owner.FoundationApplyError):
        asyncio.run(owner.apply_foundation(**harness.arguments, cancel_event=harness.cancel_event))
    assert path.read_bytes() == b"existing-user-file" and harness.calls == []


@pytest.mark.parametrize("stage", ["submit", "terminal-read", "release-reply"])
def test_protected_authority_change_across_network_wait_stops_next_effect(harness, stage):
    changes = []

    def response(request, result):
        submitted = (
            request.method == "PUT"
            and strict_json(request.content).get("data", {}).get("state") == "submitted"
        )
        terminal_read = (
            request.method == "GET"
            and request.url.path == _release_path(harness.fixture.instance)
            and result.status_code == 200
        )
        release_reply = (
            request.method == "PUT"
            and strict_json(request.content).get("kind") == "Lease"
            and strict_json(request.content).get("spec", {}).get("holderIdentity") == ""
        )
        if not changes and (
            (stage == "submit" and submitted)
            or (stage == "terminal-read" and terminal_read)
            or (stage == "release-reply" and release_reply)
        ):
            path = harness.arguments["target_path"]
            value = strict_json(path.read_bytes())
            path.write_bytes(canonical_json(value | {"owner_id": "changed-owner"}))
            changes.append(len(harness.server.requests))
        return result

    harness.server.after = response
    result = asyncio.run(
        owner.apply_foundation(**harness.arguments, cancel_event=harness.cancel_event)
    )
    assert len(changes) == 1
    assert result.state == "unknown"
    assert [row[0] for row in harness.calls].count("install") == (0 if stage == "submit" else 1)
    assert all(method == "GET" for method, _, _ in harness.server.requests[changes[0] :])


def test_expiry_before_install_task_creation_joins_every_owned_task(harness, monkeypatch):
    original = owner.protocol._Coordinator.submit

    async def submit(coordinator):
        result = await original(coordinator)
        coordinator._reader.deadline = 0
        return result

    monkeypatch.setattr(owner.protocol._Coordinator, "submit", submit)

    async def run():
        result = await owner.apply_foundation(
            **harness.arguments, cancel_event=harness.cancel_event
        )
        pending = [
            task
            for task in asyncio.all_tasks()
            if task is not asyncio.current_task() and not task.done()
        ]
        try:
            assert result.state == "unknown"
            assert not pending
            assert all(command != "install" for command, _ in harness.calls)
        finally:
            # Dispose the known test-owned counterexample even when the assertion fails.
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)

    asyncio.run(run())


@pytest.mark.parametrize("terminal", ["observed", "failed", "readback"])
def test_final_authority_check_cannot_extend_coordination_deadline(harness, monkeypatch, terminal):
    clock = {"offset": 0.0, "armed": False, "advanced": []}
    original_clock = owner.kube.monotonic
    original_check = inputs_owner._Authority.check
    if terminal == "failed":
        harness.fault = "spawn-failed"

    def response(request, result):
        if request.method == "PUT":
            value = strict_json(request.content)
            if value.get("kind") == "Lease" and value.get("spec", {}).get("holderIdentity") == "":
                if terminal == "readback":
                    raise httpx.ReadError("modeled release acknowledgement loss")
                clock["armed"] = True
        elif terminal == "readback" and request.method == "GET" and result.status_code == 200:
            value = result.json()
            if value.get("kind") == "Lease" and value.get("spec", {}).get("holderIdentity") == "":
                clock["armed"] = True
        return result

    def check(authority):
        original_check(authority)
        if clock["armed"] and not clock["advanced"]:
            # The original UTC invocation remains valid; only the independent
            # coordination clock crosses its cap while authority is checked.
            clock["offset"] = 61.0
            clock["advanced"].append(len(harness.server.requests))

    harness.server.after = response
    monkeypatch.setattr(owner.kube, "monotonic", lambda: original_clock() + clock["offset"])
    monkeypatch.setattr(inputs_owner._Authority, "check", check)
    result = asyncio.run(
        owner.apply_foundation(**harness.arguments, cancel_event=harness.cancel_event)
    )
    assert len(clock["advanced"]) == 1
    assert result.state == "unknown"
    assert all(method == "GET" for method, _, _ in harness.server.requests[clock["advanced"][0] :])
