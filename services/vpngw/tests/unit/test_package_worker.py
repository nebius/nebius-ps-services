import json
import os
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from nebius_vpngw import package_worker as worker


@pytest.fixture
def transport(monkeypatch, tmp_path):
    root = tmp_path.resolve() / "workers"
    run = tmp_path.resolve() / "run"
    boot = tmp_path / "boot"
    boot.write_text("boot-a")
    monkeypatch.setattr(worker, "ROOT", root)
    monkeypatch.setattr(worker, "RUN", run)
    monkeypatch.setattr(worker, "BOOT", boot)
    # macOS has a shorter Unix socket path limit than the guest path.
    sockets = tempfile.TemporaryDirectory(prefix="vpngw-rpc-", dir="/tmp")
    monkeypatch.setattr(worker, "address", lambda key: str(Path(sockets.name) / "rpc.sock"))
    request = {"action": "prepare-guarded", "package": {"desired": {}}, "expected": None}
    key = worker.identity(request)
    worker.directory(root / key)
    worker.directory(run)
    worker.publish(root / key / "request.json", request)
    worker.publish(
        root / key / "transport.json",
        {
            "schema": worker.SCHEMA,
            "identity": key,
            "boot": "boot-a",
            "source": "a" * 64,
            "generation": 1,
            "unit": worker.unit(key, 1),
            "requests": {},
            "terminal": None,
            "waiting": False,
        },
    )
    value = worker.Transport(key)
    yield value, request
    value.close(False)
    value.listener.close()
    sockets.cleanup()


def test_receipt_survives_observer_loss_and_duplicate_submission(transport):
    value, request = transport
    assert value.receive() == request
    assert value.submit(request)["state"] == "RUNNING_OWNED"
    assert value.pending.empty()
    value.reply({"artifact": "exact"})
    result = value.submit(request)
    assert result == {"state": "PREPARED", "identity": value.key, "result": {"artifact": "exact"}}
    assert value.pending.empty()
    _, saved = worker.record(value.key)
    assert saved["requests"][worker.digest(request)]["state"] == "complete"


@pytest.mark.parametrize("message,expected", [
    ("HA package predecessor changed", "package-predecessor-changed"),
    ("secret-token private.example", "package-worker-failed"),
])
def test_failed_worker_retains_only_closed_diagnostic(transport, message, expected):
    value, request = transport
    assert value.receive() == request
    value.close(True, failure=worker.failure_code(RuntimeError(message)))
    _, saved = worker.record(value.key)
    entry = saved["requests"][worker.digest(request)]
    assert entry["state"] == "failed"
    assert worker.settled_result(saved, entry) == {"generation": 1, "failure": expected}
    assert message not in value.path.read_text()


def test_failed_receipt_cannot_project_arbitrary_remote_text():
    with pytest.raises(RuntimeError, match="failure evidence is invalid"):
        worker.settled_result({"generation": 1}, {
            "state": "failed", "result": {"failure": "secret-token private.example"},
        })


def test_final_unit_observation_uses_remaining_budget_and_rejects_late_reply(transport, monkeypatch):
    value, _ = transport
    saved = worker.record(value.key)[1]
    times = iter([0.0, 2.0])
    monkeypatch.setattr(worker.time, "monotonic", lambda: next(times))
    observed = []

    def run(_args, **kwargs):
        observed.append(kwargs["timeout"])
        return SimpleNamespace(stdout="", returncode=0)

    monkeypatch.setattr(worker.subprocess, "run", run)
    with pytest.raises(TimeoutError, match="deadline"):
        worker.unit_running(saved, deadline=1.0)
    assert observed == [1.0]


def test_progress_tracks_native_and_python_work_without_transport_counters(tmp_path, monkeypatch):
    from nebius_vpngw import python_package_recovery as python
    from nebius_vpngw import runtime_migration

    manifest = {"ordinary_assets": {}, "dependency_wheels": {},
                "wheel_name": "product.whl", "wheel_sha256": "a" * 64}
    runtime = {"manifest": manifest, "phase": "packages", "package_step": "configure",
               "plan": {"before": {"package": ["1", "installed"]},
                        "desired": {"package": ["1", "installed"]}, "remove": []}}
    native = {"package": ["1", "unpacked"], "unrelated": ["1", "installed"]}
    migration = SimpleNamespace(state=lambda: runtime, ROOT=tmp_path, digest=worker.digest,
                                packages=lambda **_: native,
                                verify_package_progress=runtime_migration.verify_package_progress)
    checkpoint = {"state": "prepared", "before": {"/owned": {"sha256": "b" * 64}},
                  "target": {"/owned": {"sha256": "c" * 64}}}
    installed = {"sha256": "b" * 64}
    monkeypatch.setattr(python, "load", lambda *_: checkpoint)
    monkeypatch.setattr(python, "safe", lambda path, _: path)
    monkeypatch.setattr(python, "content", lambda _: installed)
    request = {"package": {"desired": manifest}}

    def progress():
        return worker.package_progress(request, migration, deadline=time.monotonic() + 5)

    initial = progress()
    native["unrelated"] = ["2", "installed"]
    assert progress() == initial
    native["package"] = ["1", "installed"]
    native_complete = progress()
    assert native_complete != initial
    checkpoint["state"] = "installing"
    python_started = progress()
    assert python_started != native_complete
    installed["sha256"] = "c" * 64
    assert progress() != python_started
    installed["sha256"] = "d" * 64
    with pytest.raises(RuntimeError, match="foreign file"):
        progress()
    installed["sha256"] = "c" * 64
    native["package"] = ["2", "installed"]
    with pytest.raises(RuntimeError, match="outside the approved"):
        progress()
    native["package"] = ["1", "installed"]
    with pytest.raises(TimeoutError, match="deadline"):
        worker.package_progress(request, migration, deadline=0)


@pytest.mark.parametrize("running,terminal", [(True, "complete"), (False, None), (False, "failed")])
def test_replan_refuses_prepared_phase_without_terminal_stopped_worker(transport, monkeypatch, running, terminal):
    value, request = transport
    assert value.receive() == request
    value.reply({"prepared": True})
    _, saved = worker.record(value.key)
    saved["terminal"] = terminal
    worker.publish(value.path, saved)
    monkeypatch.setattr(worker, "unit_running", lambda _: running)
    expected = {"identity": value.key, "request": request, "source": "a" * 64}
    with pytest.raises(RuntimeError, match="unsettled requests"):
        worker.settled_reservation(expected)
    assert not (value.path.parent / "history").exists()


def test_replan_archives_exact_terminal_worker_under_original_instance_lock(transport, monkeypatch):
    import fcntl

    value, request = transport
    assert value.receive() == request
    value.reply({"prepared": True})
    value.close(False)
    monkeypatch.setattr(worker, "unit_running", lambda _: False)
    (value.path.parent / "instance.lock").touch(mode=0o600)
    expected = {"identity": value.key, "request": request, "source": "a" * 64}
    original = worker.record(value.key)[1]
    with worker.archive_settled_reservation(expected) as receipt:
        assert worker.read(value.path.parent / "history" / (receipt["record"] + ".json")) == original
        with (
            (value.path.parent / "instance.lock").open("rb") as separate,
            pytest.raises(BlockingIOError),
        ):
            fcntl.flock(separate, fcntl.LOCK_EX | fcntl.LOCK_NB)
    assert worker.record(value.key)[1] == original


def test_no_next_phase_while_current_phase_is_running(transport):
    value, _ = transport
    with pytest.raises(RuntimeError, match="pending phase"):
        value.submit({"action": "publish-activation"})


def test_real_socket_requires_exact_identity_and_returns_existing_receipt(transport):
    value, request = transport
    thread = threading.Thread(target=value.serve)
    thread.start()
    try:
        result = worker.rpc(value.key, {"action": "submit", "payload": request})
        assert result["state"] == "RUNNING_OWNED"
        assert value.receive() == request
        value.reply({"prepared": True})
        assert worker.rpc(value.key, {"action": "submit", "payload": request})["result"] == {
            "prepared": True
        }
    finally:
        value.stopped.set()
        thread.join(timeout=2)
        assert not thread.is_alive()


def test_foreign_and_oversized_frames_rejected(transport):
    import io

    with pytest.raises(RuntimeError, match="incomplete"):
        worker.frame(io.BytesIO(b"{}"))
    with pytest.raises(RuntimeError, match="invalid"):
        worker.frame(io.BytesIO(b"[]\n"))


def test_protected_receipt_rejects_symlink_and_permissions(transport):
    value, _ = transport
    original = value.path.read_bytes()
    value.path.chmod(0o644)
    with pytest.raises(RuntimeError, match="unsafe"):
        worker.record(value.key)
    value.path.chmod(0o600)
    other = value.path.with_name("other.json")
    other.write_bytes(original)
    value.path.unlink()
    value.path.symlink_to(other)
    with pytest.raises(OSError):
        worker.record(value.key)
    value.path.unlink()
    worker.publish(value.path, json.loads(original))


def test_changed_source_cannot_restart_live_worker(transport, monkeypatch):
    value, request = transport
    monkeypatch.setattr(worker, "unit_running", lambda *_a, **_k: True)
    with pytest.raises(RuntimeError, match="bootstrap differs"):
        worker.start(request, "foreign", retry=True)


def test_submission_identity_excludes_only_transport_observations():
    original = {"action": "reserve", "approval": "a", "package": {"desired": "exact"}}
    assert worker.identity(original) == worker.identity({**original, "observed": {"fresh": True}})
    assert worker.identity(original) != worker.identity({**original, "approval": "foreign"})


def test_socket_permissions_are_private(transport):
    value, _ = transport
    assert os.stat(worker.address(value.key)).st_mode & 0o777 == 0o600


def test_native_lock_waits_without_replacing_external_lock(monkeypatch, tmp_path):
    path = tmp_path / "native.lock"
    path.touch(mode=0o640)
    inode = path.stat().st_ino
    calls, waiting = [], []
    original = worker.fcntl.lockf

    def lock(fd, flags):
        calls.append(flags)
        if len(calls) == 1:
            raise BlockingIOError()
        return original(fd, flags)

    monkeypatch.setattr(worker.fcntl, "lockf", lock)
    monkeypatch.setattr(worker.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(worker, "set_waiting", waiting.append)
    with worker.native_lock(str(path)):
        assert path.stat().st_ino == inode
    assert calls == [worker.fcntl.LOCK_EX | worker.fcntl.LOCK_NB] * 2
    assert waiting == [True, False, False]
    link = tmp_path / "link"
    link.symlink_to(path)
    with pytest.raises(OSError), worker.native_lock(str(link)):
        pytest.fail("symlink lock admitted")


def test_control_authority_error_is_blocked_not_an_endless_lost_reply(monkeypatch):
    def rejected(*_args):
        raise RuntimeError("untrusted private diagnostic")

    monkeypatch.setattr(worker, "status", rejected)
    assert worker.control({"action": "worker-status", "identity": "a" * 64}) == {
        "state": "BLOCKED",
        "identity": "a" * 64,
        "result": None,
    }


def test_control_lost_socket_reply_reads_exact_submitted_phase(monkeypatch):
    payload = {"action": "prepare-package", "plan_digest": "approved"}
    monkeypatch.setattr(worker, "rpc", lambda *_a: (_ for _ in ()).throw(EOFError()))

    def readback(key, phase):
        assert key == "a" * 64 and phase == worker.digest(payload)
        return {"state": "PREPARED", "identity": key, "result": {"exact": True}}

    monkeypatch.setattr(worker, "status", readback)
    assert worker.control({"action": "worker-submit", "identity": "a" * 64, "payload": payload})[
        "result"
    ] == {"exact": True}


@pytest.mark.parametrize("code", [0, 1])
def test_collected_unit_requires_complete_native_absence_evidence(monkeypatch, tmp_path, code):
    from types import SimpleNamespace

    boot = tmp_path / "boot"
    boot.write_text("current")
    monkeypatch.setattr(worker, "BOOT", boot)
    fields = "LoadState=not-found\nActiveState=inactive\nSubState=dead\nControlGroup=\nMainPID=0\nControlPID=0\nJob=\n"
    monkeypatch.setattr(
        worker.subprocess, "run", lambda *_a, **_k: SimpleNamespace(returncode=code, stdout=fields)
    )
    assert worker.unit_running({"boot": "current", "unit": "exact.service"}) is False
    fields = ""
    with pytest.raises(RuntimeError, match="incomplete"):
        worker.unit_running({"boot": "current", "unit": "exact.service"})


def test_native_lock_contention_uses_existing_operation_deadline(monkeypatch, tmp_path):
    path = tmp_path / "native.lock"
    path.touch(mode=0o640)
    inode = path.stat().st_ino
    now, sleeps = [10.0], []

    def locked(*_):
        raise BlockingIOError()

    def sleep(seconds):
        sleeps.append(seconds)
        now[0] += seconds

    monkeypatch.setattr(worker.fcntl, "lockf", locked)
    monkeypatch.setattr(worker.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(worker.time, "sleep", sleep)
    with pytest.raises(TimeoutError, match="operation deadline"), worker.native_lock(str(path), deadline=10.75):
        pytest.fail("held lock admitted")
    assert sleeps == [0.5, 0.25]
    assert path.stat().st_ino == inode


def test_failure_detail_is_bounded_sanitized_single_line():
    detail = worker.failure_detail(
        RuntimeError("apt failed: E: repo TOKEN=abc secretkey=zzz\nsecond line " + "x" * 400)
    )
    assert "\n" not in detail
    assert "second line" not in detail
    assert "TOKEN=abc" not in detail
    assert "secretkey=zzz" not in detail
    assert "[redacted]" in detail
    assert len(detail) <= 240
    assert worker.failure_detail(RuntimeError("")) == ""


def test_failed_worker_result_carries_bounded_typed_evidence(transport):
    value, request = transport
    assert value.receive() == request
    value.close(
        True,
        failure="package-worker-failed",
        error="RuntimeError",
        detail=worker.failure_detail(RuntimeError("dpkg was interrupted")),
    )
    _, saved = value.path, worker.record(value.key)[1]
    entry = saved["requests"][worker.digest(request)]
    result = worker.settled_result(saved, entry)
    assert result["failure"] == "package-worker-failed"
    assert result["error"] == "RuntimeError"
    assert result["detail"] == "dpkg was interrupted"


@pytest.mark.parametrize(
    "evidence",
    [
        {"failure": "package-worker-failed", "error": "x" * 65},
        {"failure": "package-worker-failed", "detail": "x" * 241},
        {"failure": "package-worker-failed", "detail": "bad\nnewline"},
        {"failure": "package-worker-failed", "error": 7},
        {"failure": "package-worker-failed", "extra": "key"},
    ],
)
def test_failed_receipt_rejects_unbounded_or_foreign_evidence(evidence):
    with pytest.raises(RuntimeError, match="failure evidence is invalid"):
        worker.settled_result({"generation": 1}, {"state": "failed", "result": evidence})


@pytest.mark.parametrize(
    "raw,leak",
    [
        ("apt failed: password hunter2 rejected", "hunter2"),
        ("token: v1.abcdef0123", "v1.abcdef0123"),
        ("Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.payload1", "eyJhbGciOiJIUzI1NiJ9"),
        ("fetch https://user:pass@repo.example/dists failed", "user:pass"),
        ("psk mismatch for 0c99b910ae59749234e7", "0c99b910ae59749234e7"),
    ],
)
def test_sanitize_detail_redacts_label_adjacent_values(raw, leak):
    cleaned = worker.sanitize_detail(raw)
    assert leak not in cleaned
    assert "[redacted]" in cleaned
