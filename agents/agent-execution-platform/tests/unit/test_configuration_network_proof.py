"""Structural and failure controls; Linux kernel qualification is separate."""

import ctypes
import errno
import json
import os
import signal
import socket
import subprocess
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from tests.fixtures import configuration_network_proof as proof


def evaluate(architecture, number):
    rows = proof._linux_filter()
    accumulator, index = 0, 0
    for _ in range(len(rows)):
        code, yes, no, value = rows[index]
        if code == 0x20:
            accumulator = architecture if value == 4 else number
        elif code == 0x06:
            return value
        else:
            condition = {
                0x15: accumulator == value,
                0x45: bool(accumulator & value),
                0x35: accumulator >= value,
                0x25: accumulator > value,
            }[code]
            index += yes if condition else no
        index += 1
    raise AssertionError("filter did not terminate")


@pytest.mark.parametrize("number", [*range(41, 56), 288, 299, 307, 425, 426, 427])
def test_linux_filter_denies_socket_and_io_uring(number):
    assert evaluate(0xC000003E, number) == 0x00050000 | errno.EPERM


@pytest.mark.parametrize("number", [0x40000000, 0x40000000 | 41, 512, 517, 547])
def test_linux_filter_rejects_x32(number):
    assert evaluate(0xC000003E, number) == 0x00050000 | errno.EPERM


@pytest.mark.parametrize("architecture", [0x40000003, 0xC00000B7])
def test_linux_filter_rejects_other_architecture(architecture):
    assert evaluate(architecture, 41) == 0x80000000


@pytest.mark.parametrize("number", [0, 1, 3, 9, 59, 61, 231])
def test_linux_filter_preserves_local_verifier_primitives(number):
    assert evaluate(0xC000003E, number) == 0x7FFF0000


@pytest.mark.parametrize("failure", [None, "privileges", "filter"])
def test_linux_installs_fixed_program_after_no_new_privs(monkeypatch, failure):
    calls = []

    def prctl(*args):
        calls.append(args[0])
        if args[0] == 38:
            assert args[1].value == 1
            return -1 if failure == "privileges" else 0
        assert args[0:2] == (22, 2)
        program = args[2]._obj
        actual = tuple((r.code, r.jt, r.jf, r.k) for r in program.filter[: program.len])
        assert actual == proof._linux_filter()
        return -1 if failure == "filter" else 0

    monkeypatch.setattr(proof.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(ctypes, "CDLL", lambda *a, **k: SimpleNamespace(prctl=prctl))
    if failure:
        with pytest.raises(RuntimeError, match="^network_proof_(no_new_privs|filter)$"):
            proof._linux_deny_network()
    else:
        proof._linux_deny_network()
    assert calls == ([38] if failure == "privileges" else [38, 22])


def test_linux_architecture_refusal_precedes_installation(monkeypatch):
    monkeypatch.setattr(proof.platform, "machine", lambda: "aarch64")
    monkeypatch.setattr(ctypes, "CDLL", lambda *a, **k: pytest.fail("libc loaded"))
    with pytest.raises(RuntimeError, match="^network_proof_platform$"):
        proof._linux_deny_network()


@pytest.mark.parametrize("stage", ["construction", "connection"])
@pytest.mark.parametrize("code", [errno.EPERM, errno.EACCES, errno.ECONNREFUSED, errno.ETIMEDOUT])
def test_canary_requires_kernel_denial(monkeypatch, stage, code):
    class Connection:
        def __init__(self):
            if stage == "construction":
                raise OSError(code, "synthetic")

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def settimeout(self, value):
            assert value == 1

        def connect(self, destination):
            assert destination == ("127.0.0.1", 9)
            raise OSError(code, "synthetic")

    monkeypatch.setattr(socket, "socket", Connection)
    if code in (errno.EPERM, errno.EACCES):
        assert proof._socket_denial() == code
    else:
        with pytest.raises(RuntimeError, match="^network_proof_not_denied$"):
            proof._socket_denial()


def test_canary_success_is_not_denial(monkeypatch):
    connection = Mock()
    connection.__enter__ = Mock(return_value=connection)
    connection.__exit__ = Mock(return_value=False)
    monkeypatch.setattr(socket, "socket", Mock(return_value=connection))
    with pytest.raises(RuntimeError, match="^network_proof_not_denied$"):
        proof._socket_denial()


def test_cleanup_retains_proof_process_without_force_kill(monkeypatch):
    process = Mock()
    process.poll.side_effect = [None, None, None, 70]
    process.wait.return_value = 70
    capture = proof._Output()
    capture.eof = True
    monkeypatch.setattr(proof.time, "sleep", lambda _: None)
    proof._cleanup(process, capture)
    process.terminate.assert_called_once()
    process.kill.assert_not_called()
    process.wait.assert_called_once_with(timeout=1)


@pytest.mark.parametrize("fault", ["observation", "cancellation", "missing-handoff-and-cleanup"])
def test_observation_and_cancellation_preserve_production_cleanup(monkeypatch, tmp_path, fault):
    import base64
    import site

    from ai_support import _protected_key, configuration_artifacts

    values = {field: "fixture" for field in proof._FIELDS}
    for field in proof._BYTES:
        values[field] = base64.b64encode(b"{}").decode()
    values["trust_policy"] = {}
    path = tmp_path / "input.json"
    path.write_text(json.dumps(values))
    closed = []

    class Process:
        pid = 4123
        reaped = False

        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_):
            if fault == "missing-handoff-and-cleanup":
                raise RuntimeError("synthetic_cleanup_failure")
            closed.append(True)
            self.reaped = True

        def poll(self):
            return 0 if self.reaped else None

        def wait(self, timeout):
            self.reaped = True
            closed.append(True)
            return 0

    def verify(**kwargs):
        with _protected_key.subprocess.Popen(["fixed"], start_new_session=True):
            if fault == "cancellation":
                for sig in (signal.SIGTERM, signal.SIGINT):
                    signal.getsignal(sig)(sig, None)
        return SimpleNamespace(
            revision_bytes=b"{}",
            payload_bytes=b"{}",
            revision_sha256="a" * 64,
            payload_sha256="b" * 64,
            verifier_sha256="c" * 64,
            qualified_for_runtime=False,
        )

    monkeypatch.setattr(proof.sys, "platform", "darwin")
    monkeypatch.setattr(proof.sys, "path", list(proof.sys.path))
    monkeypatch.setattr(proof, "_socket_denial", lambda: errno.EPERM)
    monkeypatch.setattr(site, "main", lambda: None)
    monkeypatch.setattr(_protected_key.subprocess, "Popen", Process)
    monkeypatch.setattr(configuration_artifacts, "verify_configuration_revision", verify)
    monkeypatch.setattr(os, "getpgid", lambda pid: pid)
    monkeypatch.setattr(os, "killpg", lambda pid, sig: None)
    monkeypatch.setattr(
        proof,
        "_emit",
        Mock(side_effect=OSError("unavailable") if fault != "cancellation" else None),
    )
    handlers = {sig: signal.getsignal(sig) for sig in (signal.SIGINT, signal.SIGTERM)}
    assert proof._child(path) == 70
    assert closed == [True]
    assert _protected_key.subprocess.Popen is Process
    assert {sig: signal.getsignal(sig) for sig in handlers} == handlers


@pytest.mark.parametrize("interruption", ["cancel", "timeout"])
def test_cleanup_drains_identity_after_interrupted_reader(monkeypatch, interruption):
    selector = Mock()
    selector.__enter__ = Mock(return_value=selector)
    selector.__exit__ = Mock(return_value=False)
    selector.get_map.return_value = {1: True}
    selector.select.return_value = [(SimpleNamespace(fd=1, fileobj=1), None)]
    selector.unregister.side_effect = lambda _: setattr(selector.get_map, "return_value", {})
    monkeypatch.setattr(proof.selectors, "DefaultSelector", lambda: selector)
    clock = iter([0, 61] if interruption == "timeout" else [0, 1])
    monkeypatch.setattr(proof.time, "monotonic", lambda: next(clock, 62))
    chunks = iter([b'{"cosign_pid":4123,"cosign_pgid":4123}\n', b""])
    monkeypatch.setattr(os, "read", lambda *args: next(chunks))
    monkeypatch.setattr(os, "kill", Mock(side_effect=ProcessLookupError))
    process = Mock()
    process.poll.return_value = 70  # Fixed child has finished cleanup; pipe unread.
    process.wait.return_value = 70
    capture = proof._Output()
    with pytest.raises(RuntimeError, match="^network_proof_timeout$"):
        proof._read_child(process, capture, [signal.SIGTERM] if interruption == "cancel" else [])
    proof._cleanup(process, capture)
    assert capture.pids == [4123]
    process.kill.assert_not_called()


@pytest.mark.parametrize("fault", ["deadline", "cancellation", "output"])
def test_child_reader_is_bounded(monkeypatch, fault):
    selector = Mock()
    selector.__enter__ = Mock(return_value=selector)
    selector.__exit__ = Mock(return_value=False)
    selector.get_map.return_value = {1: True}
    selector.select.return_value = [(SimpleNamespace(fd=1), None)]
    monkeypatch.setattr(proof.selectors, "DefaultSelector", lambda: selector)
    clock = iter([0, 61] if fault == "deadline" else [0, 1, 2, 3, 4, 5])
    monkeypatch.setattr(proof.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(os, "read", lambda *args: b"x" * 1024)
    process = Mock()
    with pytest.raises(RuntimeError, match="^network_proof_(timeout|output)$"):
        proof._read_child(
            process, proof._Output(), [signal.SIGTERM] if fault == "cancellation" else []
        )
    process.wait.assert_not_called()
    selector.__exit__.assert_called_once()


def test_existing_input_is_preserved_and_handlers_restored(monkeypatch, tmp_path):
    values = {field: "fixture" for field in proof._FIELDS}
    for field in proof._BYTES:
        values[field] = b"{}"
    path = tmp_path / "network-proof-input.json"
    path.write_bytes(b"existing-owned-by-caller")
    monkeypatch.setattr(proof.sys, "platform", "darwin")
    monkeypatch.setattr(subprocess, "Popen", Mock(side_effect=AssertionError("must not spawn")))
    handlers = {sig: signal.getsignal(sig) for sig in (signal.SIGINT, signal.SIGTERM)}
    with pytest.raises(FileExistsError):
        proof.prove_configuration_network_denial(values, tmp_path)
    assert path.read_bytes() == b"existing-owned-by-caller"
    assert {sig: signal.getsignal(sig) for sig in handlers} == handlers


@pytest.mark.parametrize("fault", ["command", "syscalls", "oversize"])
def test_no_caller_command_policy_or_oversize_input(monkeypatch, tmp_path, fault):
    values = {field: "fixture" for field in proof._FIELDS}
    for field in proof._BYTES:
        values[field] = b"{}"
    if fault == "oversize":
        values["raw_payload"] = b"x" * proof._INPUT_LIMIT
    else:
        values[fault] = []
    monkeypatch.setattr(subprocess, "Popen", Mock(side_effect=AssertionError("must not spawn")))
    with pytest.raises(RuntimeError, match="^network_proof_input$"):
        proof.prove_configuration_network_denial(values, tmp_path)
    assert not list(tmp_path.iterdir())


def test_failed_cleanup_retries_exact_handle_and_defers_repeated_signals(monkeypatch, tmp_path):
    events = []

    class Process:
        pid = 4123
        reaped = False
        attempts = 0

        def poll(self):
            return 0 if self.reaped else None

        def wait(self, timeout):
            assert timeout == 1
            self.attempts += 1
            if self.attempts < 3:
                for sig in (signal.SIGTERM, signal.SIGINT):
                    signal.getsignal(sig)(sig, None)
                raise subprocess.TimeoutExpired("fixed", 1)
            self.reaped = True
            events.append("reaped")
            return 0

    process = Process()

    def interrupted(path, retained, errors, *, cancel_event):
        retained[0] = process
        raise SystemExit(70)

    monkeypatch.setattr(proof, "_verify_child", interrupted)
    monkeypatch.setattr(os, "killpg", lambda pid, sig: events.append((pid, sig)))
    monkeypatch.setattr(proof.time, "sleep", lambda _: None)
    monkeypatch.setattr(proof, "_emit", Mock(side_effect=OSError("broken stdout")))
    prior = {sig: signal.getsignal(sig) for sig in (signal.SIGINT, signal.SIGTERM)}
    assert proof._child(tmp_path / "unused") == 70
    assert events == [(4123, signal.SIGKILL)] * 3 + ["reaped"]
    assert {sig: signal.getsignal(sig) for sig in prior} == prior


@pytest.mark.parametrize("failure", [SystemExit(70), RuntimeError("fixed")])
def test_arbitrary_exception_cannot_assign_quiescent_exit(monkeypatch, failure):
    monkeypatch.setattr(proof, "_child", Mock(side_effect=failure))
    assert proof._entry(["unused"]) == 1


def test_output_overflow_during_cleanup_stops_parsing_but_retains_owner(monkeypatch):
    selector = Mock()
    selector.__enter__ = Mock(return_value=selector)
    selector.__exit__ = Mock(return_value=False)
    selector.select.return_value = [(SimpleNamespace(fd=1, fileobj=1), None)]
    chunks = iter([b"x" * 1024] * 5 + [b'{"cosign_pid":4123,"cosign_pgid":4123}\n', b""])
    monkeypatch.setattr(proof.selectors, "DefaultSelector", lambda: selector)
    monkeypatch.setattr(os, "read", lambda *args: next(chunks))
    monkeypatch.setattr(proof.time, "sleep", lambda _: None)
    process = Mock()
    process.poll.return_value = 70
    process.wait.side_effect = [subprocess.TimeoutExpired("fixed", 1), 70]
    # Once EOF has been reached, the selector supplies no further bytes.
    selector.unregister.side_effect = lambda _: setattr(selector.select, "return_value", [])
    capture = proof._Output()
    proof._cleanup(process, capture)
    assert capture.invalid and capture.eof and not capture.pending and not capture.pids
    assert capture.count == 5120
    assert process.wait.call_count == 2
    process.kill.assert_not_called()


@pytest.mark.parametrize("status", [0, 1, -9])
def test_missing_handoff_and_unqualified_exit_retains_cleanup_owner(monkeypatch, status):
    class StopObservation(Exception):
        pass

    process = Mock()
    process.poll.return_value = status
    process.wait.return_value = status
    capture = proof._Output()
    capture.eof = True
    monkeypatch.setattr(proof.time, "sleep", Mock(side_effect=StopObservation))
    with pytest.raises(StopObservation):
        proof._cleanup(process, capture)
    process.kill.assert_not_called()
