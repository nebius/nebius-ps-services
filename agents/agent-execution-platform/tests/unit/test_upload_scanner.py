"""Format and lifecycle negatives independent of a live Docker engine."""

from __future__ import annotations

import hashlib
import io
import json
import os
import socket
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier, Event

import pytest

from ai_support.cloud_workspaces.scan_worker import read_header, scan
from ai_support.cloud_workspaces.scanner import (
    COMMAND,
    LABEL,
    LocalScanner,
    ScannerBinding,
    _identity,
    _name,
    _Refused,
)
from ai_support.cloud_workspaces.upload_types import (
    IO_CHUNK_BYTES,
    MAX_UPLOAD_BYTES,
    PROFILE_DIGEST,
    SCAN_MEMORY_BYTES,
    ScanHandle,
    ScanIntent,
)
from ai_support.upload_spool import VerifiedSpool

IMAGE = "sha256:" + "a" * 64
RUNTIME = "b" * 64


def intent(data=b"hello\n"):
    return ScanIntent(
        scan_id="scan-test",
        engine_binding_id="scanner-test",
        custody_identity="private-custody",
        input_binding_digest="c" * 64,
        expected_sha256=hashlib.sha256(data).hexdigest(),
        expected_bytes=len(data),
        media_type="text/plain",
        policy_digest=PROFILE_DIGEST,
        scanner_profile_digest=PROFILE_DIGEST,
        image_digest=IMAGE,
        deadline=datetime.now(UTC) + timedelta(seconds=60),
    )


def header(data=b"hello\n"):
    value = intent(data)
    return {
        key: getattr(value, key)
        for key in (
            "scan_id",
            "input_binding_digest",
            "expected_sha256",
            "expected_bytes",
            "media_type",
            "policy_digest",
            "scanner_profile_digest",
            "image_digest",
        )
    } | {"deadline": value.deadline.timestamp()}


@pytest.mark.parametrize(
    "data", [b"hello\t\r\n", "λ\U0001f680".encode(), b"<script>inert markdown</script>"]
)
def test_formats_preserve_exact_bytes(data):
    for media in ("text/plain", "text/markdown"):
        value = header(data) | {"media_type": media}
        result = scan(io.BytesIO(data), value)
        assert result["verdict"] == "accepted"
        assert result["actual_sha256"] == hashlib.sha256(data).hexdigest()
        assert data not in json.dumps(result).encode()


@pytest.mark.parametrize(
    "data,code",
    [
        (b"\xc0\x80", "scan_invalid_utf8"),
        (b"tail\xe2", "scan_invalid_utf8"),
        (b"\xff" + b"a" * (IO_CHUNK_BYTES * 2), "scan_invalid_utf8"),
        (b"\x00", "scan_control_character"),
        (b"\x7f", "scan_control_character"),
        ("\u0085".encode(), "scan_control_character"),
    ],
)
def test_rejected_formats_still_hash_full_input(data, code):
    result = scan(io.BytesIO(data), header(data))
    assert result["verdict"] == "blocked" and result["blocking_code"] == code
    assert result["actual_bytes"] == len(data)
    assert result["actual_sha256"] == hashlib.sha256(data).hexdigest()


def test_multibyte_split_across_chunk_boundary_and_final_flush():
    data = b"a" * (IO_CHUNK_BYTES - 1) + "€".encode()
    assert scan(io.BytesIO(data), header(data))["verdict"] == "accepted"
    assert scan(io.BytesIO(data[:-1]), header(data[:-1]))["blocking_code"] == "scan_invalid_utf8"


def test_exact_size_digest_and_trailing_bytes():
    assert scan(io.BytesIO(b"wrong\n"), header())["blocking_code"] == "scan_digest"
    assert scan(io.BytesIO(b"hello\nextra"), header())["blocking_code"] == "scan_size"
    assert scan(io.BytesIO(b""), header())["blocking_code"] == "scan_size"


class RepeatedStream:
    def __init__(self, size):
        self.remaining = size
        self.read_sizes = []

    def read(self, size):
        assert 0 < size <= IO_CHUNK_BYTES
        self.read_sizes.append(size)
        result = b"a" * min(size, self.remaining)
        self.remaining -= len(result)
        return result


def test_limit_is_incremental_and_stops_at_one_extra_byte():
    stream = RepeatedStream(MAX_UPLOAD_BYTES + 100)
    value = header() | {"expected_bytes": MAX_UPLOAD_BYTES}
    result = scan(stream, value)
    assert result["blocking_code"] == "scan_size"
    assert result["actual_bytes"] == MAX_UPLOAD_BYTES + 1 and stream.remaining == 99
    assert max(stream.read_sizes) == IO_CHUNK_BYTES


@pytest.mark.parametrize(
    "update",
    [
        {"expected_bytes": True},
        {"expected_bytes": 0},
        {"expected_bytes": MAX_UPLOAD_BYTES + 1},
        {"media_type": "text/html"},
        {"media_type": []},
        {"policy_digest": "0" * 64},
        {"scanner_profile_digest": "0" * 64},
        {"deadline": float("nan")},
        {"deadline": time.time() - 1},
        {"scan_id": "bad\n"},
        {"image_digest": "latest"},
        {"extra": "secret"},
    ],
)
def test_header_is_closed_bounded_and_strict(update):
    with pytest.raises((ValueError, TypeError)):
        read_header(io.BytesIO(json.dumps(header() | update).encode() + b"\n"))


def test_header_duplicate_invalid_utf8_and_oversize():
    for data in (b'{"scan_id":"a","scan_id":"b"}\n', b"\xff\n", b"a" * 4096 + b"\n"):
        with pytest.raises(ValueError):
            read_header(io.BytesIO(data))


def inspected(value, status="created"):
    return {
        "Id": RUNTIME,
        "Name": "/" + _name(value),
        "Image": IMAGE,
        "Mounts": [],
        "Config": {
            "Image": IMAGE,
            "Labels": {LABEL: _identity(value)},
            "Entrypoint": [COMMAND[0]],
            "Cmd": list(COMMAND[1:]),
            "User": "65532:65532",
            "Tty": False,
            "OpenStdin": True,
            "Volumes": None,
            "Healthcheck": {"Test": ["NONE"]},
        },
        "HostConfig": {
            "NetworkMode": "none",
            "ReadonlyRootfs": True,
            "Privileged": False,
            "CapDrop": ["ALL"],
            "SecurityOpt": ["no-new-privileges=true"],
            "NanoCpus": 1_000_000_000,
            "Memory": SCAN_MEMORY_BYTES,
            "MemorySwap": SCAN_MEMORY_BYTES,
            "PidsLimit": 16,
            "IpcMode": "none",
            "AutoRemove": False,
            "RestartPolicy": {"Name": "no"},
            "LogConfig": {"Type": "none"},
        },
        "State": {
            "Status": status,
            "Running": status == "running",
            "ExitCode": 0,
            "OOMKilled": False,
            "StartedAt": "2026-12-04T06:00:00Z",
        },
    }


@pytest.fixture
def scanner(tmp_path):
    with (
        tempfile.TemporaryDirectory(prefix="aep-scan-", dir="/tmp") as short,
        socket.socket(socket.AF_UNIX) as sock,
    ):
        path = Path(short) / "engine.sock"
        sock.bind(str(path))
        adapter = LocalScanner(
            ScannerBinding(
                binding_id="scanner-test",
                engine_identity="engine-test",
                docker_binary="/usr/bin/true",
                endpoint="unix://" + str(path),
                image_digest=IMAGE,
            )
        )
        yield adapter
        adapter.close()


@pytest.fixture
def spool(tmp_path):
    path = tmp_path / "input"
    path.write_bytes(b"hello\n")
    fd = os.open(path, os.O_RDONLY)
    os.lseek(fd, 2, os.SEEK_SET)
    yield VerifiedSpool(fd=fd, sha256=intent().expected_sha256, bytes=6)
    assert os.lseek(fd, 0, os.SEEK_CUR) == 2
    os.close(fd)


def engine(monkeypatch, adapter, value, *, lost=None):
    state = {"present": False, "status": "created", "calls": []}

    def run(args, deadline, **kwargs):
        state["calls"].append(args)
        if args[0] == "info":
            return 0, b'"engine-test"'
        if args[:2] == ["image", "inspect"]:
            return 0, json.dumps([{"Id": IMAGE, "Config": {}}]).encode()
        if args[:2] == ["container", "ls"]:
            return 0, (RUNTIME + "\n").encode() if state["present"] else b""
        if args[:2] == ["container", "create"]:
            state["present"] = True
            if lost == "create":
                raise TimeoutError
            return 0, RUNTIME.encode()
        if args[:2] == ["container", "inspect"]:
            return 0, json.dumps([inspected(value, state["status"])]).encode()
        if args[:2] == ["container", "start"]:
            state["status"] = "exited"
            if lost == "start":
                raise TimeoutError
            data = b"".join(kwargs["chunks"])
            stream = io.BytesIO(data)
            parsed = read_header(stream)
            return 0, json.dumps(scan(stream, parsed)).encode()
        if args[:2] == ["container", "rm"]:
            state["present"] = False
            if lost == "cleanup":
                raise TimeoutError
            return 0, RUNTIME.encode()
        raise AssertionError(args)

    monkeypatch.setattr(adapter, "_run", run)
    return state


def test_exact_start_observe_persist_then_cleanup(monkeypatch, scanner, spool):
    value = intent()
    state = engine(monkeypatch, scanner, value)
    started = scanner.start(value, spool)
    assert started.dispatched is True
    observed = scanner.observe(value, started.handle)
    assert observed.verdict == "accepted" and observed.quiescent
    assert scanner.cleanup(value, started.handle, observed).cleaned
    assert not state["present"]
    assert scanner.start(value, spool).dispatched is None
    assert len([call for call in state["calls"] if call[:2] == ["container", "start"]]) == 1


@pytest.mark.parametrize("lost", ["create", "start"])
def test_uncertain_effect_never_resubmitted_or_quiesced(monkeypatch, scanner, spool, lost):
    value = intent()
    state = engine(monkeypatch, scanner, value, lost=lost)
    started = scanner.start(value, spool)
    assert started.dispatched is None
    observed = scanner.observe(value, None)
    assert not observed.quiescent and observed.verdict is None
    assert not scanner.cleanup(value, started.handle, observed).cleaned
    scanner.start(value, spool)
    assert len([call for call in state["calls"] if call[:2] == ["container", "create"]]) == 1


def test_restart_terminal_container_does_not_prove_sender_quiescence(monkeypatch, scanner, spool):
    value = intent()
    engine(monkeypatch, scanner, value)
    scanner.start(value, spool)
    scanner._attempts.clear()  # models a new process's absent local sender evidence
    observation = scanner.observe(value, None)
    assert observation.phase == "exited" and not observation.quiescent
    assert not scanner.cleanup(value, None, observation).cleaned


def test_absence_never_proves_sender_quiescence(monkeypatch, scanner):
    value = intent()
    engine(monkeypatch, scanner, value)
    observation = scanner.observe(value)
    assert observation.phase == "absent" and not observation.quiescent


def test_lost_cleanup_response_requires_known_terminal_before_absence(monkeypatch, scanner, spool):
    value = intent()
    engine(monkeypatch, scanner, value, lost="cleanup")
    started = scanner.start(value, spool)
    observation = scanner.observe(value, started.handle)
    assert not scanner.cleanup(value, started.handle, observation).cleaned
    assert scanner.cleanup(value, started.handle, observation).cleaned


def test_wrong_handle_and_changed_intent_are_not_adopted(monkeypatch, scanner, spool):
    value = intent()
    engine(monkeypatch, scanner, value)
    started = scanner.start(value, spool)
    wrong = ScanHandle(engine_identity="other", scan_id=value.scan_id, runtime_identity=RUNTIME)
    assert scanner.observe(value, wrong).phase == "unknown"
    changed = replace(value, custody_identity="different")
    assert scanner.observe(changed, started.handle).phase == "unknown"


@pytest.mark.parametrize(
    "section,key,value",
    [
        ("Config", "User", "0"),
        ("Config", "Cmd", ["sh"]),
        ("Config", "Volumes", {"/secret": {}}),
        ("HostConfig", "NetworkMode", "bridge"),
        ("HostConfig", "ReadonlyRootfs", False),
        ("HostConfig", "Privileged", True),
        ("HostConfig", "CapAdd", ["SYS_ADMIN"]),
        ("HostConfig", "Memory", 0),
        ("HostConfig", "MemorySwap", -1),
        ("HostConfig", "PidsLimit", -1),
        ("HostConfig", "NanoCpus", 0),
        ("HostConfig", "SecurityOpt", []),
        ("HostConfig", "Binds", ["/secret:/secret"]),
        ("HostConfig", "PidMode", "host"),
    ],
)
def test_immutable_inspection_rejects_weakened_controls(monkeypatch, scanner, section, key, value):
    original = intent()
    record = inspected(original)
    record[section][key] = value
    monkeypatch.setattr(scanner, "_json", lambda *args: [record])
    with pytest.raises(_Refused):
        scanner._inspect(original, RUNTIME, time.monotonic() + 5)


def test_no_send_for_mismatched_spool(monkeypatch, scanner, spool):
    monkeypatch.setattr(
        scanner, "_run", lambda *args, **kwargs: pytest.fail("unexpected engine access")
    )
    assert scanner.start(intent(), replace(spool, sha256="0" * 64)).dispatched is False


def test_writable_descriptor_is_refused_without_engine_io(monkeypatch, scanner, tmp_path):
    path = tmp_path / "writable"
    path.write_bytes(b"hello\n")
    fd = os.open(path, os.O_RDWR)
    try:
        monkeypatch.setattr(scanner, "_run", lambda *args, **kwargs: pytest.fail("engine access"))
        result = scanner.start(
            intent(), VerifiedSpool(fd=fd, sha256=intent().expected_sha256, bytes=6)
        )
        assert result.dispatched is False and result.local_quiescent
    finally:
        os.close(fd)


@pytest.mark.parametrize("mode", ["output", "deadline", "success"])
def test_real_local_cli_pump_bounds_and_reaps_owned_sender(scanner, tmp_path, mode, monkeypatch):
    executable = tmp_path / "fixed-cli"
    executable.write_text(
        f"#!{sys.executable}\n"
        + "import os,sys,time\n"
        + "assert 'AMBIENT_SCANNER_TEST_SECRET' not in os.environ\n"
        + "mode=sys.argv[-1]\n"
        + "if mode=='deadline': time.sleep(5)\n"
        + "elif mode=='output': sys.stdout.write('x'*10000)\n"
        + "else: sys.stdout.buffer.write(sys.stdin.buffer.read())\n"
    )
    executable.chmod(0o700)
    scanner.binding = replace(scanner.binding, docker_binary=str(executable))
    monkeypatch.setenv("AMBIENT_SCANNER_TEST_SECRET", "must-not-be-inherited")
    if mode == "success":
        code, raw = scanner._run([mode], time.monotonic() + 3, chunks=iter([b"one", b"two"]))
        assert code == 0 and raw == b"onetwo"
    else:
        with pytest.raises(_Refused):
            scanner._run([mode], time.monotonic() + (0.1 if mode == "deadline" else 3), limit=128)
    assert not scanner._children


def test_binding_mapping_rejects_extra_and_nonstring_fields():
    fields = dict(
        binding_id="s",
        engine_identity="e",
        docker_binary="/usr/bin/true",
        endpoint="unix:///s",
        image_digest=IMAGE,
    )
    assert ScannerBinding.from_mapping(fields).image_digest == IMAGE
    for invalid in (fields | {"secret": "never"}, fields | {"engine_identity": None}, {}):
        with pytest.raises(ValueError, match="scanner_binding_invalid"):
            ScannerBinding.from_mapping(invalid)


def test_completed_history_retires_only_after_exact_receipt(monkeypatch, scanner, spool):
    for number in range(5):
        value = replace(intent(), scan_id=f"completed-{number}")
        engine(monkeypatch, scanner, value)
        started = scanner.start(value, spool)
        observed = scanner.observe(value, started.handle)
        cleanup = scanner.cleanup(value, started.handle, observed)
        assert cleanup.cleaned
        assert not scanner.cleanup(
            replace(value, custody_identity="different"), started.handle, observed
        ).cleaned
        with pytest.raises(ValueError, match="scan_retire_unresolved"):
            scanner.retire(replace(value, custody_identity="different"), cleanup)
        with pytest.raises(ValueError, match="scan_retire_unresolved"):
            scanner.retire(value, replace(cleanup))  # copied metadata is not the issued receipt
        assert len(scanner._attempts) == 1
        borrowed = object()
        scanner._children[borrowed] = scanner._attempts[value.scan_id]
        try:
            with pytest.raises(ValueError, match="scan_retire_unresolved"):
                scanner.retire(value, cleanup)
        finally:
            del scanner._children[borrowed]
        scanner.retire(value, cleanup)
        assert not scanner._attempts


def test_unknown_and_unreaped_attempts_cannot_retire(monkeypatch, scanner, spool):
    value = intent()
    engine(monkeypatch, scanner, value, lost="start")
    started = scanner.start(value, spool)
    observed = scanner.observe(value)
    refused = scanner.cleanup(value, started.handle, observed)
    with pytest.raises(ValueError, match="scan_retire_unresolved"):
        scanner.retire(value, refused)
    assert len(scanner._attempts) == 1


def test_positive_precreate_no_send_does_not_accumulate_history(monkeypatch, scanner, spool):
    monkeypatch.setattr(scanner, "_engine", lambda deadline: (_ for _ in ()).throw(TimeoutError()))
    result = scanner.start(intent(), spool)
    assert result.dispatched is False and result.local_quiescent
    assert not scanner._attempts


def test_precreate_no_send_retains_unreaped_local_owner(monkeypatch, scanner, spool):
    borrowed = object()

    def unreaped(deadline):
        scanner._children[borrowed] = scanner._command_owner.get()
        raise TimeoutError

    monkeypatch.setattr(scanner, "_engine", unreaped)
    try:
        result = scanner.start(intent(), spool)
        assert result.dispatched is False and not result.local_quiescent
        assert len(scanner._attempts) == 1
    finally:
        del scanner._children[borrowed]


def test_retire_completed_scan_while_unrelated_next_sender_is_active(monkeypatch, scanner, spool):
    value = intent()
    engine(monkeypatch, scanner, value)
    started = scanner.start(value, spool)
    observation = scanner.observe(value)
    cleanup = scanner.cleanup(value, started.handle, observation)
    unrelated = object()
    scanner._children[unrelated] = None
    try:
        scanner.retire(value, cleanup)
        assert not scanner._attempts
    finally:
        del scanner._children[unrelated]


def test_quiescence_binds_own_sender_and_descriptor_release(monkeypatch, scanner, spool):
    value = intent()
    engine(monkeypatch, scanner, value)
    started = scanner.start(value, spool)
    assert started.local_quiescent
    attempt = scanner._attempts[value.scan_id]
    attempt.input_released = False
    assert not scanner.observe(value).quiescent
    attempt.input_released = True
    borrowed = object()
    scanner._children[borrowed] = attempt
    assert not scanner.observe(value).quiescent
    scanner._children[borrowed] = None  # unrelated read-only CLI ownership
    try:
        assert scanner.observe(value).quiescent
    finally:
        del scanner._children[borrowed]


@pytest.mark.parametrize("unreaped", [False, True])
def test_duplicate_start_never_quiesces_an_active_original(monkeypatch, scanner, spool, unreaped):
    value = intent()
    state = engine(monkeypatch, scanner, value)
    scanner.start(value, spool)
    attempt = scanner._attempts[value.scan_id]
    attempt.input_released = False  # original is still between CLI calls
    borrowed = object()
    if unreaped:
        scanner._children[borrowed] = attempt
    try:
        duplicate = scanner.start(value, spool)
        assert duplicate.dispatched is None and not duplicate.local_quiescent
        assert len([call for call in state["calls"] if call[:2] == ["container", "create"]]) == 1
        assert len([call for call in state["calls"] if call[:2] == ["container", "start"]]) == 1
    finally:
        if unreaped:
            del scanner._children[borrowed]


@pytest.mark.parametrize("concurrent", [False, True])
def test_duplicate_cleanup_preserves_first_receipt_until_settlement(
    monkeypatch, scanner, spool, concurrent
):
    value = intent()
    engine(monkeypatch, scanner, value)
    started = scanner.start(value, spool)
    observed = scanner.observe(value, started.handle)
    if concurrent:
        original = scanner._run
        barrier = Barrier(2)

        def together(args, deadline, **kwargs):
            if args[:2] == ["container", "rm"]:
                barrier.wait(timeout=3)
            return original(args, deadline, **kwargs)

        monkeypatch.setattr(scanner, "_run", together)
        with ThreadPoolExecutor(max_workers=2) as workers:
            first_job = workers.submit(scanner.cleanup, value, started.handle, observed)
            second_job = workers.submit(scanner.cleanup, value, started.handle, observed)
            first, second = first_job.result(timeout=5), second_job.result(timeout=5)
    else:
        first = scanner.cleanup(value, started.handle, observed)
        second = scanner.cleanup(value, started.handle, observed)
    assert first.cleaned and second.cleaned
    assert first is second
    scanner.retire(value, first)  # first caller wins the durable settlement
    assert not scanner._attempts


def test_duplicate_retirement_is_only_an_absent_metadata_noop(monkeypatch, scanner, spool):
    value = intent()
    engine(monkeypatch, scanner, value)
    started = scanner.start(value, spool)
    observed = scanner.observe(value)
    receipt = scanner.cleanup(value, started.handle, observed)
    scanner.retire(value, receipt)
    scanner.retire(value, receipt)
    assert not scanner._attempts
    for invalid in (
        replace(receipt, scan_id="other"),
        replace(receipt, engine_identity="other"),
        replace(receipt, runtime_identity=None),
        replace(receipt, cleaned=False),
    ):
        with pytest.raises(ValueError, match="scan_retire_unresolved"):
            scanner.retire(value, invalid)


def test_copied_success_cannot_retire_present_unknown_attempt(monkeypatch, scanner, spool):
    value = intent()
    engine(monkeypatch, scanner, value, lost="start")
    started = scanner.start(value, spool)
    refused = scanner.cleanup(value, started.handle, scanner.observe(value))
    invented = replace(refused, cleaned=True, quiescent=True, blocking_code=None)
    with pytest.raises(ValueError, match="scan_retire_unresolved"):
        scanner.retire(value, invented)
    assert value.scan_id in scanner._attempts


def test_inflight_duplicate_cleanup_cannot_resurrect_retired_metadata(monkeypatch, scanner, spool):
    value = intent()
    engine(monkeypatch, scanner, value)
    started = scanner.start(value, spool)
    observed = scanner.observe(value)
    receipt = scanner.cleanup(value, started.handle, observed)
    entered, released = Event(), Event()
    original = scanner._discover

    def pause_after_binding(*args):
        entered.set()
        assert released.wait(timeout=3)
        return original(*args)

    monkeypatch.setattr(scanner, "_discover", pause_after_binding)
    with ThreadPoolExecutor(max_workers=1) as workers:
        pending = workers.submit(scanner.cleanup, value, started.handle, observed)
        try:
            assert entered.wait(timeout=3)
            scanner.retire(value, receipt)
        finally:
            released.set()
        repeated = pending.result(timeout=5)
    assert repeated is receipt
    scanner.retire(value, repeated)
    assert not scanner._attempts
