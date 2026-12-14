"""Closed, local-only container adapter for private-text-v1.

The caller owns durable admission/slots and persists observations before cleanup.
This adapter never retries create/start and never recovers sender authority from
an absent or exited container. A fresh adapter conservatively retains uncertainty.
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import re
import selectors
import stat
import subprocess
import tempfile
import threading
import time
from collections.abc import Iterator
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from ai_support.upload_spool import VerifiedSpool

from .scan_worker import BLOCKING_CODES, _unique, read_header
from .upload_types import (
    IO_CHUNK_BYTES,
    MAX_UPLOAD_BYTES,
    PROFILE_DIGEST,
    SCAN_CPUS,
    SCAN_MEMORY_BYTES,
    SCAN_PIDS,
    SCAN_RESULT_BYTES,
    SCAN_SECONDS,
    ScanCleanup,
    ScanHandle,
    ScanIntent,
    ScanObservation,
    ScanStart,
)

COMMAND = (
    "/usr/bin/env",
    "-i",
    "/usr/local/bin/python",
    "-I",
    "-B",
    "-m",
    "ai_support.cloud_workspaces.scan_worker",
)
LABEL = "org.aep.private-text-scan"
RUNTIME_ID = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class ScannerBinding:
    binding_id: str
    engine_identity: str
    docker_binary: str
    endpoint: str
    image_digest: str

    @classmethod
    def from_mapping(cls, value: object) -> ScannerBinding:
        fields = {"binding_id", "engine_identity", "docker_binary", "endpoint", "image_digest"}
        if (
            not isinstance(value, dict)
            or set(value) != fields
            or any(
                not isinstance(item, str)
                or not item
                or len(item) > 4096
                or any(ord(c) < 32 or ord(c) == 127 for c in item)
                for item in value.values()
            )
        ):
            raise ValueError("scanner_binding_invalid")
        return cls(**value)


@dataclass(slots=True)
class _Attempt:
    intent_digest: str
    handle: ScanHandle | None = None
    sender_complete: bool = False
    input_released: bool = False
    result: dict | None = None
    observation: ScanObservation | None = None
    cleanup_receipt: ScanCleanup | None = None


class _Refused(Exception):
    pass


def _encode(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def _header(intent: ScanIntent) -> bytes:
    import io

    value = {
        "scan_id": intent.scan_id,
        "input_binding_digest": intent.input_binding_digest,
        "expected_sha256": intent.expected_sha256,
        "expected_bytes": intent.expected_bytes,
        "media_type": intent.media_type,
        "policy_digest": intent.policy_digest,
        "scanner_profile_digest": intent.scanner_profile_digest,
        "image_digest": intent.image_digest,
        "deadline": intent.deadline.timestamp(),
    }
    raw = _encode(value) + b"\n"
    read_header(io.BytesIO(raw))
    return raw


def _identity(intent: ScanIntent) -> str:
    # Includes private custody identity without exposing it in labels/child input.
    return hashlib.sha256(
        _encode(
            {
                key: getattr(intent, key) if key != "deadline" else intent.deadline.isoformat()
                for key in intent.__dataclass_fields__
            }
        )
    ).hexdigest()


def _name(intent: ScanIntent) -> str:
    return "aep-text-" + hashlib.sha256(intent.scan_id.encode()).hexdigest()


def _file_identity(value: os.stat_result) -> tuple:
    return (
        value.st_dev,
        value.st_ino,
        value.st_mode,
        value.st_size,
        value.st_mtime_ns,
        value.st_ctime_ns,
        value.st_nlink,
    )


class LocalScanner:
    """An explicitly approved local engine and pinned image; no ambient Docker state."""

    def __init__(self, binding: ScannerBinding):
        try:
            parsed = urlsplit(binding.endpoint)
            binary = Path(binding.docker_binary)
            if (
                not binding.binding_id
                or not binding.engine_identity
                or not binary.is_absolute()
                or not binary.is_file()
                or not os.access(binary, os.X_OK)
                or binary.stat().st_mode & 0o022
                or parsed.scheme != "unix"
                or parsed.netloc
                or parsed.query
                or parsed.fragment
                or not Path(parsed.path).is_absolute()
                or not stat.S_ISSOCK(os.stat(parsed.path).st_mode)
                or not re.fullmatch(r"sha256:[0-9a-f]{64}", binding.image_digest)
            ):
                raise _Refused
        except (OSError, ValueError, TypeError, AttributeError, _Refused):
            raise ValueError("scanner_binding_invalid") from None
        self.binding = binding
        self._config = tempfile.TemporaryDirectory(prefix="aep-scanner-config-")
        config = Path(self._config.name) / "config.json"
        config.write_text("{}\n", encoding="utf-8")
        config.chmod(0o600)
        self._attempts: dict[str, _Attempt] = {}
        self._lock = threading.RLock()
        self._children: dict[subprocess.Popen[bytes], _Attempt | None] = {}
        self._command_owner: ContextVar[_Attempt | None] = ContextVar(
            "scanner_command_owner", default=None
        )

    def close(self) -> None:
        """Remove only derived CLI config; this never resolves outstanding scans."""
        self._config.cleanup()

    def _run(
        self,
        args: list[str],
        deadline: float,
        *,
        chunks: Iterator[bytes] | None = None,
        limit: int = SCAN_RESULT_BYTES,
    ) -> tuple[int, bytes]:
        # A bounded pipe pump: no communicate(input=...) or unbounded capture.
        if time.monotonic() >= deadline:
            raise _Refused
        argv = [
            self.binding.docker_binary,
            "--host",
            self.binding.endpoint,
            "--config",
            self._config.name,
            *args,
        ]
        process = subprocess.Popen(
            argv,
            stdin=subprocess.PIPE if chunks is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env={},
            close_fds=True,
        )
        with self._lock:
            self._children[process] = self._command_owner.get()
        output = bytearray()
        total = 0
        pending = b""
        try:
            with selectors.DefaultSelector() as selector:
                for pipe in (process.stdout, process.stderr):
                    assert pipe is not None
                    os.set_blocking(pipe.fileno(), False)
                    selector.register(pipe, selectors.EVENT_READ)
                if process.stdin is not None:
                    os.set_blocking(process.stdin.fileno(), False)
                    selector.register(process.stdin, selectors.EVENT_WRITE)
                while selector.get_map():
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise _Refused
                    for key, _event in selector.select(min(remaining, 0.25)):
                        ready = key.fileobj
                        if ready is process.stdin:
                            assert process.stdin is not None
                            if not pending:
                                assert chunks is not None
                                pending = next(chunks, b"")
                                if not pending:
                                    selector.unregister(key.fd)
                                    process.stdin.close()
                                    continue
                            try:
                                count = os.write(key.fd, pending)
                                pending = pending[count:]
                            except BlockingIOError:
                                pass
                        else:
                            try:
                                data = os.read(key.fd, IO_CHUNK_BYTES)
                            except BlockingIOError:
                                continue
                            if not data:
                                selector.unregister(key.fd)
                                continue
                            total += len(data)
                            if total > limit:
                                raise _Refused
                            if ready is process.stdout:
                                output.extend(data)
                return process.wait(timeout=max(0.001, deadline - time.monotonic())), bytes(output)
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=5)
            with self._lock:
                del self._children[process]
            for pipe in (process.stdin, process.stdout, process.stderr):
                if pipe is not None:
                    pipe.close()

    def _json(self, args: list[str], deadline: float) -> object:
        code, raw = self._run(args, deadline, limit=128 * 1024)
        if code:
            raise _Refused
        return json.loads(raw)

    def _engine(self, deadline: float) -> None:
        value = self._json(["info", "--format", "{{json .ID}}"], deadline)
        if value != self.binding.engine_identity:
            raise _Refused

    def _discover(self, intent: ScanIntent, deadline: float) -> str | None:
        code, raw = self._run(
            [
                "container",
                "ls",
                "--all",
                "--no-trunc",
                "--filter",
                "name=^/" + _name(intent) + "$",
                "--format",
                "{{.ID}}",
            ],
            deadline,
        )
        if code:
            raise _Refused
        ids = raw.decode("ascii").splitlines()
        if not ids:
            return None
        if len(ids) != 1 or not RUNTIME_ID.fullmatch(ids[0]):
            raise _Refused
        return ids[0]

    def _inspect(self, intent: ScanIntent, runtime: str, deadline: float) -> dict:
        if not RUNTIME_ID.fullmatch(runtime):
            raise _Refused
        values = self._json(["container", "inspect", runtime], deadline)
        if not isinstance(values, list) or len(values) != 1 or not isinstance(values[0], dict):
            raise _Refused
        value = values[0]
        config, host = value["Config"], value["HostConfig"]
        if (
            value["Id"] != runtime
            or value["Name"] != "/" + _name(intent)
            or value["Image"] != self.binding.image_digest
            or config["Image"] != self.binding.image_digest
            or config.get("Labels", {}).get(LABEL) != _identity(intent)
            or config.get("Entrypoint") != [COMMAND[0]]
            or config.get("Cmd") != list(COMMAND[1:])
            or config.get("User") != "65532:65532"
            or config.get("Tty") is not False
            or config.get("OpenStdin") is not True
            or value.get("Mounts")
            or config.get("Volumes")
            or host.get("Binds")
            or host.get("Mounts")
            or host.get("Tmpfs")
            or host.get("NetworkMode") != "none"
            or host.get("PortBindings")
            or host.get("ReadonlyRootfs") is not True
            or host.get("Privileged") is not False
            or host.get("CapDrop") != ["ALL"]
            or host.get("CapAdd")
            or host.get("SecurityOpt") != ["no-new-privileges=true"]
            or host.get("NanoCpus") != SCAN_CPUS * 1_000_000_000
            or host.get("Memory") != SCAN_MEMORY_BYTES
            or host.get("MemorySwap") != SCAN_MEMORY_BYTES
            or host.get("PidsLimit") != SCAN_PIDS
            or host.get("Devices")
            or host.get("DeviceRequests")
            or host.get("PidMode")
            or host.get("IpcMode") != "none"
            or host.get("AutoRemove") is not False
            or host.get("RestartPolicy", {}).get("Name") != "no"
            or host.get("LogConfig", {}).get("Type") != "none"
            or config.get("Healthcheck", {}).get("Test") != ["NONE"]
        ):
            raise _Refused
        return value

    def _validate(self, intent: ScanIntent) -> None:
        if (
            intent.engine_binding_id != self.binding.binding_id
            or intent.image_digest != self.binding.image_digest
            or not isinstance(intent.custody_identity, str)
            or not intent.custody_identity
            or len(intent.custody_identity) > 4096
            or intent.deadline.tzinfo is None
            or intent.policy_digest != PROFILE_DIGEST
            or intent.scanner_profile_digest != PROFILE_DIGEST
        ):
            raise _Refused

    def _local_reaped(self, attempt: _Attempt | None) -> bool:
        with self._lock:
            return attempt is None or not any(owner is attempt for owner in self._children.values())

    def _start_result(self, *, handle: ScanHandle | None, dispatched: bool | None) -> ScanStart:
        with self._lock:
            return ScanStart(
                handle=handle,
                dispatched=dispatched,
                local_quiescent=self._local_reaped(self._command_owner.get()),
            )

    def start(self, intent: ScanIntent, spool: VerifiedSpool) -> ScanStart:
        handle = None
        sent = False
        fd = -1
        attempt = None
        definite_no_send = False
        owner_token = None
        try:
            self._validate(intent)
            header = _header(intent)
            deadline = time.monotonic() + min(
                SCAN_SECONDS, (intent.deadline - datetime.now(UTC)).total_seconds()
            )
            if type(spool.fd) is not int or type(spool.bytes) is not int:
                raise _Refused
            fd = os.dup(spool.fd)
            before = os.fstat(fd)
            if (
                not stat.S_ISREG(before.st_mode)
                or fcntl.fcntl(fd, fcntl.F_GETFL) & os.O_ACCMODE != os.O_RDONLY
                or before.st_size != intent.expected_bytes
                or spool.bytes != intent.expected_bytes
                or spool.sha256 != intent.expected_sha256
                or not 1 <= before.st_size <= MAX_UPLOAD_BYTES
            ):
                raise _Refused
            checksum = hashlib.sha256()
            offset = 0
            while chunk := os.pread(fd, IO_CHUNK_BYTES, offset):
                offset += len(chunk)
                if offset > intent.expected_bytes or time.monotonic() >= deadline:
                    raise _Refused
                checksum.update(chunk)
            if checksum.hexdigest() != intent.expected_sha256 or _file_identity(
                os.fstat(fd)
            ) != _file_identity(before):
                raise _Refused
            with self._lock:
                if intent.scan_id in self._attempts:
                    existing = self._attempts[intent.scan_id]
                    return ScanStart(
                        handle=existing.handle,
                        dispatched=None,
                        local_quiescent=existing.input_released and self._local_reaped(existing),
                    )
                attempt = _Attempt(_identity(intent))
                self._attempts[intent.scan_id] = attempt
            owner_token = self._command_owner.set(attempt)
            self._engine(deadline)
            if self._discover(intent, deadline) is not None:
                return self._start_result(handle=None, dispatched=None)
            image = self._json(["image", "inspect", self.binding.image_digest], deadline)
            if (
                not isinstance(image, list)
                or len(image) != 1
                or image[0]["Id"] != self.binding.image_digest
            ):
                raise _Refused
            if image[0]["Config"].get("Volumes") or image[0]["Config"].get("OnBuild"):
                raise _Refused
            args = [
                "container",
                "create",
                "--pull=never",
                "--name",
                _name(intent),
                "--label",
                LABEL + "=" + _identity(intent),
                "--interactive",
                "--read-only",
                "--network=none",
                "--ipc=none",
                "--user=65532:65532",
                "--cap-drop=ALL",
                "--security-opt=no-new-privileges=true",
                "--cpus=" + str(SCAN_CPUS),
                "--memory=" + str(SCAN_MEMORY_BYTES),
                "--memory-swap=" + str(SCAN_MEMORY_BYTES),
                "--pids-limit=" + str(SCAN_PIDS),
                "--restart=no",
                "--log-driver=none",
                "--no-healthcheck",
                "--entrypoint",
                COMMAND[0],
                self.binding.image_digest,
                *COMMAND[1:],
            ]
            sent = True
            code, raw = self._run(args, deadline)
            runtime = raw.decode("ascii").strip()
            if code or not RUNTIME_ID.fullmatch(runtime):
                raise _Refused
            handle = ScanHandle(
                engine_identity=self.binding.engine_identity,
                scan_id=intent.scan_id,
                runtime_identity=runtime,
            )
            attempt.handle = handle
            value = self._inspect(intent, runtime, deadline)
            if value["State"]["Status"] != "created":
                raise _Refused

            def chunks() -> Iterator[bytes]:
                yield header
                position = 0
                while position < intent.expected_bytes:
                    chunk = os.pread(
                        fd, min(IO_CHUNK_BYTES, intent.expected_bytes - position), position
                    )
                    if not chunk:
                        raise _Refused
                    position += len(chunk)
                    yield chunk
                if _file_identity(os.fstat(fd)) != _file_identity(before):
                    raise _Refused

            code, raw = self._run(
                ["container", "start", "--attach", "--interactive", runtime],
                deadline,
                chunks=chunks(),
            )
            # A completed CLI sender, followed by inspected terminal execution,
            # can prove quiescence. A timeout/kill/exception cannot.
            attempt.sender_complete = True
            if code == 0:
                with contextlib.suppress(ValueError, TypeError, KeyError):
                    attempt.result = self._result(intent, raw)
            return self._start_result(handle=handle, dispatched=True if code == 0 else None)
        except (
            OSError,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            _Refused,
            subprocess.SubprocessError,
        ):
            definite_no_send = not sent
            return self._start_result(handle=handle, dispatched=None if sent else False)
        finally:
            if fd >= 0:
                os.close(fd)
            if attempt is not None:
                attempt.input_released = True
            if owner_token is not None:
                self._command_owner.reset(owner_token)
            # Release only proven no-send bookkeeping, after descriptor release
            # and positive local reaping. An uncertain discovery remains owned.
            with self._lock:
                if (
                    definite_no_send
                    and attempt is not None
                    and self._local_reaped(attempt)
                    and self._attempts.get(intent.scan_id) is attempt
                ):
                    del self._attempts[intent.scan_id]

    @staticmethod
    def _result(intent: ScanIntent, raw: bytes) -> dict:
        value = json.loads(raw, object_pairs_hook=_unique)
        expected = {
            "scan_id",
            "input_binding_digest",
            "actual_sha256",
            "actual_bytes",
            "policy_digest",
            "scanner_profile_digest",
            "image_digest",
            "verdict",
            "blocking_code",
        }
        if not isinstance(value, dict) or set(value) != expected:
            raise ValueError
        for key in (
            "scan_id",
            "input_binding_digest",
            "policy_digest",
            "scanner_profile_digest",
            "image_digest",
        ):
            if value[key] != getattr(intent, key):
                raise ValueError
        if (
            type(value["actual_bytes"]) is not int
            or value["actual_bytes"] != intent.expected_bytes
            or value["actual_sha256"] != intent.expected_sha256
            or (value["verdict"], value["blocking_code"]) != ("accepted", None)
            and not (value["verdict"] == "blocked" and value["blocking_code"] in BLOCKING_CODES)
        ):
            raise ValueError
        return value

    def observe(self, intent: ScanIntent, handle: ScanHandle | None = None) -> ScanObservation:
        runtime = None
        phase: Literal["absent", "created", "running", "exited", "unknown"] = "unknown"
        result = None
        quiescent = False
        code = "scan_unresolved"
        try:
            self._validate(intent)
            deadline = time.monotonic() + 10
            self._engine(deadline)
            if handle is not None:
                if (
                    handle.scan_id != intent.scan_id
                    or handle.engine_identity != self.binding.engine_identity
                ):
                    raise _Refused
                runtime = handle.runtime_identity
            else:
                runtime = self._discover(intent, deadline)
            if runtime is None:
                phase = "absent"
            else:
                value = self._inspect(intent, runtime, deadline)
                state = value["State"]
                status = state["Status"]
                if status in ("created", "running", "exited"):
                    phase = status
                attempt = self._attempts.get(intent.scan_id)
                if (
                    attempt is not None
                    and attempt.intent_digest == _identity(intent)
                    and attempt.handle is not None
                    and attempt.handle.runtime_identity == runtime
                    and attempt.sender_complete
                    and attempt.input_released
                    and self._local_reaped(attempt)
                    and status == "exited"
                    and state["Running"] is False
                    and isinstance(state.get("StartedAt"), str)
                    and not state["StartedAt"].startswith("0001-")
                ):
                    quiescent = True
                    if state["ExitCode"] == 0 and not state["OOMKilled"]:
                        result = attempt.result
                    code = result["blocking_code"] if result else "scan_result_unverified"
        except (
            OSError,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            _Refused,
            subprocess.SubprocessError,
        ):
            phase = "unknown"
        observation = ScanObservation(
            scan_id=intent.scan_id,
            engine_identity=self.binding.engine_identity,
            runtime_identity=runtime,
            phase=phase,
            verdict=result["verdict"] if result else None,
            input_binding_digest=intent.input_binding_digest,
            actual_sha256=result["actual_sha256"] if result else None,
            actual_bytes=result["actual_bytes"] if result else None,
            policy_digest=intent.policy_digest,
            scanner_profile_digest=intent.scanner_profile_digest,
            blocking_code=code,
            quiescent=quiescent,
        )
        attempt = self._attempts.get(intent.scan_id)
        if attempt is not None and attempt.intent_digest == _identity(intent):
            attempt.observation = observation
        return observation

    def cleanup(
        self, intent: ScanIntent, handle: ScanHandle | None, terminal: ScanObservation
    ) -> ScanCleanup:
        runtime = terminal.runtime_identity
        cleaned = False
        try:
            self._validate(intent)
            attempt = self._attempts.get(intent.scan_id)
            if (
                attempt is None
                or attempt.intent_digest != _identity(intent)
                or attempt.observation != terminal
                or not terminal.quiescent
                or terminal.phase != "exited"
                or runtime is None
                or attempt.handle is None
                or attempt.handle.runtime_identity != runtime
                or handle is not None
                and handle != attempt.handle
            ):
                raise _Refused
            deadline = time.monotonic() + 10
            self._engine(deadline)
            discovered = self._discover(intent, deadline)
            if discovered is not None:
                if discovered != runtime:
                    raise _Refused
                value = self._inspect(intent, runtime, deadline)
                if value["State"]["Status"] != "exited" or value["State"]["Running"]:
                    raise _Refused
                self._run(["container", "rm", runtime], deadline)
            cleaned = self._discover(intent, deadline) is None
        except (
            OSError,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            _Refused,
            subprocess.SubprocessError,
        ):
            pass
        receipt = ScanCleanup(
            scan_id=intent.scan_id,
            engine_identity=self.binding.engine_identity,
            runtime_identity=runtime,
            cleaned=cleaned,
            quiescent=cleaned,
            blocking_code=None if cleaned else "scan_cleanup_unresolved",
        )
        if cleaned and attempt is not None:
            # Concurrent callers may both prove exact absence before either
            # durably settles the scan. Publish one receipt, never invalidate
            # the first caller's post-commit retirement witness.
            with self._lock:
                if attempt.cleanup_receipt is None:
                    attempt.cleanup_receipt = receipt
                return attempt.cleanup_receipt
        return receipt

    def retire(self, intent: ScanIntent, cleanup: ScanCleanup) -> None:
        """Forget completed metadata only after the API durably settles this scan.

        The API journal remains the no-resend authority. Cache absence never
        authorizes a caller to start an already claimed/retired scan again.
        A repeated retirement of absent metadata is only a local no-op; it
        proves no remote cleanup, releases no capacity and admits no content.
        """
        try:
            self._validate(intent)
            if (
                cleanup.scan_id != intent.scan_id
                or cleanup.engine_identity != self.binding.engine_identity
                or not isinstance(cleanup.runtime_identity, str)
                or not RUNTIME_ID.fullmatch(cleanup.runtime_identity)
                or cleanup.cleaned is not True
                or cleanup.quiescent is not True
                or cleanup.blocking_code is not None
            ):
                raise _Refused
            identity = _identity(intent)
        except (ValueError, TypeError, KeyError, AttributeError, _Refused):
            raise ValueError("scan_retire_unresolved") from None
        with self._lock:
            attempt = self._attempts.get(intent.scan_id)
            if attempt is None:
                return
            if (
                attempt.intent_digest != identity
                or attempt.cleanup_receipt is not cleanup
                or not cleanup.cleaned
                or not cleanup.quiescent
                or not attempt.sender_complete
                or not attempt.input_released
                or not self._local_reaped(attempt)
            ):
                raise ValueError("scan_retire_unresolved")
            del self._attempts[intent.scan_id]
