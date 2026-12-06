"""Cooperative cancellation; inert process boundaries never launch Cosign."""

import hashlib
import importlib
import inspect
import signal
import subprocess
import threading
from pathlib import Path

import pytest

from ai_support import _protected_key as owner


def test_precancelled_blob_allocates_nothing(monkeypatch):
    event = threading.Event()
    event.set()
    allocated = []
    monkeypatch.setattr(owner, "check_bundle", lambda *args: None)
    monkeypatch.setattr(owner.tempfile, "mkdtemp", lambda **kwargs: allocated.append(kwargs))
    with pytest.raises(RuntimeError, match="verification_cancelled"):
        owner.verify_blob(
            raw_blob=b"fixture",
            bundle_bytes=b"fixture",
            public_pem=b"fixture",
            key_digest="0" * 64,
            cosign_executable=Path("/fixture/cosign"),
            cancel_event=event,
        )
    assert allocated == []


def test_cancelled_wait_kills_exact_group_and_reaps(monkeypatch, tmp_path):
    event = threading.Event()
    observed = []
    killed = False

    class Process:
        pid = 314159

        def __enter__(self):
            return self

        def __exit__(self, *args):
            observed.append("exit")

        def wait(self, timeout=None):
            if not event.is_set():
                assert 0 < timeout <= 0.1
                observed.append("wait")
                event.set()
                raise subprocess.TimeoutExpired("fixed verifier", timeout)
            observed.append("reap")
            return -signal.SIGKILL

        def poll(self):
            return None

    monkeypatch.setattr(owner.subprocess, "Popen", lambda *args, **kwargs: Process())

    def kill(pid, sig):
        nonlocal killed
        assert pid == Process.pid
        if sig == 0:
            if killed:
                raise ProcessLookupError
            return
        observed.append((pid, sig))
        killed = True

    monkeypatch.setattr(owner.os, "killpg", kill)
    with pytest.raises(RuntimeError, match="verification_cancelled"):
        owner._verify_process(tmp_path, cancel_event=event)
    assert observed == ["wait", (Process.pid, signal.SIGKILL), "reap"]


@pytest.mark.parametrize("value", [None, False, object(), lambda: False])
def test_only_concrete_event_is_accepted(value, monkeypatch):
    monkeypatch.setattr(owner.tempfile, "mkdtemp", lambda **_: pytest.fail("allocation"))
    with pytest.raises(TypeError, match="^cancel_event$"):
        owner.verify_blob(
            raw_blob=b"",
            bundle_bytes=b"",
            public_pem=b"",
            key_digest="",
            cosign_executable=Path("/fixture/cosign"),
            cancel_event=value,
        )


@pytest.mark.parametrize(
    "module,name",
    [
        ("configuration", "verify_role_artifact"),
        ("configuration_artifacts", "verify_configuration_revision"),
        ("configuration_artifacts", "verify_and_assemble_configuration"),
        ("configuration_artifacts", "verify_configuration_references"),
        *[
            ("release_" + part, "verify_release_" + part)
            for part in (
                "manifest",
                "inventory",
                "artifacts",
                "archives",
                "evidence",
                "compatibility",
            )
        ],
    ],
)
def test_each_facade_refuses_precancelled_operation_before_inputs(module, name):
    function = getattr(importlib.import_module("ai_support." + module), name)
    signature = inspect.signature(function)
    parameter = signature.parameters["cancel_event"]
    assert parameter.kind is inspect.Parameter.KEYWORD_ONLY
    assert parameter.default is inspect.Parameter.empty
    arguments = {
        key: None
        for key, row in signature.parameters.items()
        if row.default is inspect.Parameter.empty
    }
    event = threading.Event()
    event.set()
    arguments["cancel_event"] = event
    with pytest.raises(RuntimeError, match="verification_cancelled"):
        function(**arguments)


def test_copy_cancellation_never_creates_child_and_removes_temporary_snapshot(
    monkeypatch, tmp_path
):
    event = threading.Event()
    source = tmp_path / "tool"
    source.write_bytes(b"fixture-tool" * 10000)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(owner.tempfile, "tempdir", str(scratch))
    monkeypatch.setattr(owner, "check_bundle", lambda *args: None)
    monkeypatch.setitem(
        owner._COSIGN_DIGESTS,
        (owner.platform.system(), owner.platform.machine()),
        hashlib.sha256(source.read_bytes()).hexdigest(),
    )
    original = owner.os.fdopen
    reads = []

    class Stream:
        def __init__(self, stream):
            self.stream = stream

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.stream.close()

        def fileno(self):
            return self.stream.fileno()

        def read(self, size):
            reads.append(size)
            data = self.stream.read(size)
            event.set()
            return data

    monkeypatch.setattr(owner.os, "fdopen", lambda *a, **k: Stream(original(*a, **k)))
    monkeypatch.setattr(owner.subprocess, "Popen", lambda *a, **k: pytest.fail("child created"))
    with pytest.raises(RuntimeError, match="verification_cancelled"):
        owner.verify_blob(
            raw_blob=b"fixture",
            bundle_bytes=b"fixture",
            public_pem=b"fixture",
            key_digest="0" * 64,
            cosign_executable=source,
            cancel_event=event,
        )
    assert reads == [65536]
    assert list(scratch.iterdir()) == []


def test_cancellation_after_copy_prevents_child(monkeypatch, tmp_path):
    event = threading.Event()
    roots = []
    monkeypatch.setattr(owner, "check_bundle", lambda *args: None)

    def copy(source, destination, *, cancel_event):
        assert cancel_event is event
        roots.append(destination.parent)
        cancel_event.set()
        return "f" * 64

    monkeypatch.setattr(owner, "_snapshot_tool", copy)
    monkeypatch.setattr(owner.subprocess, "Popen", lambda *a, **k: pytest.fail("child created"))
    with pytest.raises(RuntimeError, match="verification_cancelled"):
        owner.verify_blob(
            raw_blob=b"fixture",
            bundle_bytes=b"fixture",
            public_pem=b"fixture",
            key_digest="0" * 64,
            cosign_executable=tmp_path,
            cancel_event=event,
        )
    assert len(roots) == 1 and not roots[0].exists()


def test_child_reaped_before_snapshot_removal_and_fixed_execution_contract(monkeypatch, tmp_path):
    event = threading.Event()
    roots, order = [], []
    killed = False
    monkeypatch.setattr(owner, "check_bundle", lambda *args: None)
    monkeypatch.setattr(owner, "_snapshot_tool", lambda *a, **k: "f" * 64)

    class Process:
        pid = 271828

        def __enter__(self):
            return self

        def __exit__(self, *args):
            order.append("exit")

        def poll(self):
            return None

        def wait(self, timeout=None):
            assert roots[0].is_dir()
            if not event.is_set():
                event.set()
                raise subprocess.TimeoutExpired("fixed verifier", timeout)
            order.append("reap")
            return -signal.SIGKILL

    def popen(argv, **kwargs):
        root = kwargs["cwd"]
        roots.append(root)
        assert argv == [
            str(root / "cosign"),
            "verify-blob",
            "--key",
            str(root / "public.pem"),
            "--bundle",
            str(root / "bundle.json"),
            "--insecure-ignore-tlog=true",
            str(root / "manifest.json"),
        ]
        assert kwargs["start_new_session"] is True
        assert kwargs["env"] == {"HOME": str(root), "TMPDIR": str(root), "PATH": "/usr/bin:/bin"}
        assert all(kwargs[k] == subprocess.DEVNULL for k in ("stdin", "stdout", "stderr"))
        return Process()

    def kill(pid, sig):
        nonlocal killed
        assert roots[0].is_dir() and pid == Process.pid
        if sig == 0:
            if killed:
                raise ProcessLookupError
            return
        assert sig == signal.SIGKILL
        order.append("kill")
        killed = True

    monkeypatch.setattr(owner.subprocess, "Popen", popen)
    monkeypatch.setattr(owner.os, "killpg", kill)
    with pytest.raises(RuntimeError, match="verification_cancelled"):
        owner.verify_blob(
            raw_blob=b"fixture",
            bundle_bytes=b"fixture",
            public_pem=b"fixture",
            key_digest="0" * 64,
            cosign_executable=tmp_path,
            cancel_event=event,
        )
    assert order == ["kill", "reap"]
    assert len(roots) == 1 and not roots[0].exists()


def test_cancel_at_successful_wait_does_not_return_success(monkeypatch, tmp_path):
    event = threading.Event()

    class Process:
        pid = 123456

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def poll(self):
            return 0

        def wait(self, timeout=None):
            event.set()
            return 0

    monkeypatch.setattr(owner.subprocess, "Popen", lambda *a, **k: Process())

    def absent(pid, sig):
        assert pid == Process.pid and sig == 0
        raise ProcessLookupError

    monkeypatch.setattr(owner.os, "killpg", absent)
    with pytest.raises(RuntimeError, match="verification_cancelled"):
        owner._verify_process(tmp_path, cancel_event=event)


@pytest.mark.parametrize("fault", ["stop", "reap", "observe", "leader_exited"])
def test_cleanup_failure_retains_custody_and_exited_leader_does_not_hide_group(
    fault, monkeypatch, tmp_path
):
    """All process operations are inert; a live group is independent of its leader."""
    event = threading.Event()
    roots, signals = [], []
    state = {"group_live": True, "reaped": False, "clock": 0.0}
    monkeypatch.setattr(owner, "check_bundle", lambda *args: None)
    monkeypatch.setattr(owner, "_snapshot_tool", lambda *a, **k: "f" * 64)

    def clock():
        state["clock"] += 0.25
        return state["clock"]

    monkeypatch.setattr(owner.time, "monotonic", clock)
    monkeypatch.setattr(owner.time, "sleep", lambda _: None)

    class Process:
        pid = 161803

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def poll(self):
            return 0 if fault == "leader_exited" else None

        def wait(self, timeout=None):
            assert roots[0].is_dir()
            if not event.is_set():
                event.set()
                if fault == "leader_exited":
                    return 0
                raise subprocess.TimeoutExpired("fixed verifier", timeout)
            if fault == "reap":
                raise OSError("inert reap failure")
            if state["group_live"] and fault != "leader_exited":
                raise subprocess.TimeoutExpired("fixed verifier", timeout)
            state["reaped"] = True
            return 0

    def popen(*args, **kwargs):
        roots.append(kwargs["cwd"])
        return Process()

    def kill(pid, sig):
        assert pid == Process.pid and roots[0].is_dir()
        signals.append(sig)
        if fault == "observe" and sig == 0:
            raise PermissionError("inert observation failure")
        if not state["group_live"]:
            raise ProcessLookupError
        if sig == signal.SIGKILL:
            if fault == "stop":
                raise PermissionError("inert stop failure")
            state["group_live"] = False

    monkeypatch.setattr(owner.subprocess, "Popen", popen)
    monkeypatch.setattr(owner.os, "killpg", kill)
    with pytest.raises(RuntimeError):
        owner.verify_blob(
            raw_blob=b"fixture",
            bundle_bytes=b"fixture",
            public_pem=b"fixture",
            key_digest="0" * 64,
            cosign_executable=tmp_path,
            cancel_event=event,
        )
    assert len(roots) == 1
    if fault == "leader_exited":
        assert signal.SIGKILL in signals and 0 in signals
        assert state["reaped"] and not state["group_live"]
        assert not roots[0].exists()
    else:
        assert roots[0].is_dir(), "uncertain cleanup must retain verifier custody"
        assert roots[0].stat().st_mode & 0o777 == 0o700
        import json

        record = roots[0] / "owner.json"
        assert record.stat().st_mode & 0o777 == 0o600
        observed = json.loads(record.read_text())
        assert observed["pid"] == Process.pid and observed["pgid"] == Process.pid
        assert observed["directory"] == str(roots[0])
        assert observed["executable"] == str(roots[0] / "cosign")
        assert observed["pid_only_recovery_allowed"] is False
        # Fixture-only directory; no process was ever launched or remains owned.
        import shutil

        shutil.rmtree(roots[0])


def test_original_thirty_second_work_cap_still_reaps_before_refusal(monkeypatch, tmp_path):
    event = threading.Event()
    state = {"clock": 0.0, "stopped": False, "reaped": False}
    waits = []
    monkeypatch.setattr(owner.time, "monotonic", lambda: state["clock"])

    class Process:
        pid = 141421

        def wait(self, timeout=None):
            if state["stopped"]:
                state["reaped"] = True
                return -signal.SIGKILL
            waits.append(timeout)
            state["clock"] += timeout
            raise subprocess.TimeoutExpired("fixed verifier", timeout)

    def kill(pid, sig):
        assert pid == Process.pid
        if state["stopped"]:
            raise ProcessLookupError
        if sig == signal.SIGKILL:
            state["stopped"] = True

    monkeypatch.setattr(owner.subprocess, "Popen", lambda *a, **k: Process())
    monkeypatch.setattr(owner.os, "killpg", kill)
    with pytest.raises(RuntimeError, match="^verifier_unavailable$"):
        owner._verify_process(tmp_path, cancel_event=event)
    assert sum(waits) == pytest.approx(30.0)
    assert all(0 < timeout <= 0.1 for timeout in waits)
    assert state["stopped"] and state["reaped"] and not event.is_set()


def test_ownership_record_failure_cannot_remove_live_child_custody(monkeypatch, tmp_path):
    roots = []
    event = threading.Event()
    state = {"clock": 0.0}
    original_open = owner.os.open
    monkeypatch.setattr(owner, "check_bundle", lambda *args: None)
    monkeypatch.setattr(owner, "_snapshot_tool", lambda *a, **k: "f" * 64)

    def clock():
        state["clock"] += 0.5
        return state["clock"]

    class Process:
        pid = 173205

        def wait(self, timeout=None):
            raise subprocess.TimeoutExpired("fixed verifier", timeout)

    process = Process()

    def popen(*args, **kwargs):
        roots.append(kwargs["cwd"])
        return process

    def open_record(path, *args, **kwargs):
        if str(path).endswith("/owner.json"):
            raise OSError("inert record failure")
        return original_open(path, *args, **kwargs)

    def denied(pid, sig):
        assert pid == process.pid
        raise PermissionError("inert observation failure")

    monkeypatch.setattr(owner.subprocess, "Popen", popen)
    monkeypatch.setattr(owner.os, "open", open_record)
    monkeypatch.setattr(owner.os, "killpg", denied)
    monkeypatch.setattr(owner.time, "monotonic", clock)
    monkeypatch.setattr(owner.time, "sleep", lambda _: None)
    with pytest.raises(RuntimeError, match="^verifier_unavailable$") as observed:
        owner.verify_blob(
            raw_blob=b"fixture",
            bundle_bytes=b"fixture",
            public_pem=b"fixture",
            key_digest="0" * 64,
            cosign_executable=tmp_path,
            cancel_event=event,
        )
    assert observed.value.process is process
    assert observed.value.directory == roots[0] and roots[0].is_dir()
    assert not (roots[0] / "owner.json").exists()
    # No actual child exists: only the deliberately retained inert fixture files.
    import shutil

    shutil.rmtree(roots[0])
