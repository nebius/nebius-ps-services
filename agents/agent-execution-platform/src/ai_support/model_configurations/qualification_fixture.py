"""Fixed synthetic Responses target and parent-owned, single-attempt custody.

This module supplies observations, never grants, accounting or qualification.
Only C10 may retain/bind an owner after resolving its genuine durable send claim.
"""

from __future__ import annotations

import base64
import hashlib
import importlib.util
import os
import re
import selectors
import signal
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import threading
import time
import weakref
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.deployment_control.inputs import identity, protected_read
from ai_support.model_configurations.qualification import execution_remaining

PROFILE = "project-model-anonymous-synthetic-responses-v1"
MAX_REQUEST_BYTES = 65536
MAX_RESPONSE_BYTES = 1048576
MAX_OBSERVATION_BYTES = 65536
MAX_PIPE_BYTES = 4 * 1048576
MAX_REQUESTS = 16
_MODULE = "ai_support.model_configurations.qualification_fixture"
_PROBE = "ai_support.model_configurations.qualification_probe"
_IDS = {
    "fixture_manifest_id",
    "model_profile_id",
    "target_scope_id",
    "tenant_id",
    "target_binding_id",
    "application_project_id",
    "provider_profile_id",
    "authentication_profile_id",
}
_HASHES = {
    "request_sha256",
    "expectation_sha256",
    "implementation_sha256",
    "executor_sha256",
    "authentication_profile_sha256",
    "ca_sha256",
    "wire_contract_sha256",
    "response_sha256",
}
_ATTEMPT = {
    "operation_id",
    "verification_id",
    "reservation_id",
    "attempt_id",
    "request_id",
    "fixture_manifest_id",
    "target_binding_id",
    "request_sha256",
}
_OWNERS: weakref.WeakSet = weakref.WeakSet()
_TOKEN = object()
_LOADED_SOURCE_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


class FixtureUnavailable(ValueError):
    """The original attempt cannot supply complete independently observed facts."""


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _require(condition):
    if not condition:
        raise FixtureUnavailable("Controlled qualification fixture unavailable")


def _document(raw, fields, limit=MAX_OBSERVATION_BYTES):
    _require(type(raw) is bytes and 0 < len(raw) <= limit)
    value = strict_json(raw, max_bytes=limit)
    _require(type(value) is dict and set(value) == fields and canonical_json(value) == raw)
    return value


def parse_fixture_manifest(raw: bytes) -> dict:
    """Decode closed facts; this decoder confers no dispatch authority."""
    value = _document(
        raw, _IDS | _HASHES | {"schema_version", "profile", "endpoint", "authentication_target"}
    )
    _require(type(value["schema_version"]) is int and value["schema_version"] == 1)
    _require(value["profile"] == PROFILE)
    for name in _IDS:
        identity(value[name])
    for name in _HASHES:
        _require(type(value[name]) is str and re.fullmatch("[0-9a-f]{64}", value[name]))
    target = value["authentication_target"]
    _require(type(target) is dict and set(target) == {"kind", "definition_id"})
    _require(target["kind"] == "model_provider")
    identity(target["definition_id"])
    endpoint = value["endpoint"]
    _require(type(endpoint) is str)
    parsed = urlsplit(endpoint)
    _require(parsed.port is not None and 1 <= parsed.port <= 65535)
    _require(endpoint == f"https://127.0.0.1:{parsed.port}/v1/responses")
    return value


def _attempt(raw):
    value = _document(raw, _ATTEMPT)
    for name in _ATTEMPT - {"request_sha256"}:
        identity(value[name])
    _require(
        type(value["request_sha256"]) is str
        and re.fullmatch("[0-9a-f]{64}", value["request_sha256"])
    )
    return value


def fixture_implementation_sha256() -> str:
    _require(_sha(Path(__file__).read_bytes()) == _LOADED_SOURCE_SHA256)
    return _LOADED_SOURCE_SHA256


def _probe_sha256():
    spec = importlib.util.find_spec(_PROBE)
    _require(spec is not None and spec.origin is not None)
    return _sha(Path(spec.origin).read_bytes())


def _usage(response):
    """Only framing extraction; the independent probe verifier grades semantics."""
    _require(type(response) is bytes and 0 < len(response) <= MAX_RESPONSE_BYTES)
    frames = response.split(b"\n\n")
    _require(len(frames) == 3 and frames[-1] == b"")
    events = []
    for frame in frames[:-1]:
        lines = frame.split(b"\n")
        _require(
            len(lines) == 2 and lines[0].startswith(b"event: ") and lines[1].startswith(b"data: ")
        )
        value = strict_json(lines[1][6:], max_bytes=MAX_RESPONSE_BYTES)
        _require(type(value) is dict and lines[0][7:].decode("ascii") == value.get("type"))
        events.append(value)
    _require([row["type"] for row in events] == ["response.created", "response.completed"])
    final = events[1].get("response")
    _require(type(final) is dict and type(final.get("usage")) is dict)
    return final["usage"]


@dataclass(frozen=True, slots=True, repr=False)
class RawProbeEvidence:
    request_bytes: bytes
    response_bytes: bytes | None
    executor_transcript_bytes: bytes
    target_observation_bytes: bytes


@dataclass(frozen=True, slots=True)
class ParentLifecycleEvidence:
    target_pid: int
    target_pgid: int
    executor_pid: int
    executor_pgid: int
    target_quiescent: bool
    executor_quiescent: bool
    listener_closed: bool
    observation_eof: bool


class ControlledResponsesTrial:
    """Same-process live owner; never reconstructible from retained documents."""

    def __init__(self, token, *, manifest_bytes, wire_bytes, response_bytes, ca, certificate, key):
        _require(token is _TOKEN)
        self._pid = os.getpid()
        self._lock = threading.Lock()
        self._manifest_bytes = manifest_bytes
        self._manifest = parse_fixture_manifest(manifest_bytes)
        self._wire = wire_bytes
        self._response = response_bytes
        self._ca, self._certificate, self._key = ca, certificate, key
        self._attempt_bytes = None
        self._started = False
        self._evidence = self._lifecycle = None
        self._target = self._executor = self._listener = None
        self._target_pgid = self._executor_pgid = None
        self._tls_directory = self._tls_directory_identity = None
        self._tls_removed = False
        self._retained_descriptors = ()
        self._raw_target_records = ()
        self._failed_pipe_bytes = None
        _OWNERS.add(self)

    @property
    def manifest_bytes(self):
        return self._manifest_bytes

    def bind_attempt(self, attempt_bytes: bytes) -> None:
        _live(self)
        value = _attempt(attempt_bytes)
        with self._lock:
            _require(self._attempt_bytes is None and not self._started)
            for name in ("fixture_manifest_id", "target_binding_id", "request_sha256"):
                _require(value[name] == self._manifest[name])
            self._attempt_bytes = attempt_bytes


def _live(trial):
    _require(
        type(trial) is ControlledResponsesTrial and trial in _OWNERS and trial._pid == os.getpid()
    )


def prepare_controlled_responses_trial(
    *,
    manifest_bytes: bytes,
    wire_bytes: bytes,
    response_bytes: bytes,
    ca_file: Path,
    certificate_file: Path,
    private_key_file: Path,
) -> ControlledResponsesTrial:
    """Capture signed selection and protected TLS inputs, without binding a port."""
    manifest = parse_fixture_manifest(manifest_bytes)
    _require(manifest["implementation_sha256"] == fixture_implementation_sha256())
    _require(manifest["executor_sha256"] == _probe_sha256())
    _require(type(wire_bytes) is bytes and 0 < len(wire_bytes) <= MAX_OBSERVATION_BYTES)
    wire = ContractRegistry().validate("ModelWireContract", strict_json(wire_bytes))
    _require(canonical_json(wire) == wire_bytes and wire["protocol"] == "responses")
    _require(_sha(wire_bytes) == manifest["wire_contract_sha256"])
    _usage(response_bytes)
    _require(len(response_bytes) <= wire["max_response_bytes"] and wire["max_response_events"] >= 2)
    for frame in response_bytes.split(b"\n\n")[:-1]:
        _require(len(frame.split(b"\n")[1][6:]) <= wire["max_event_bytes"])
    _require(_sha(response_bytes) == manifest["response_sha256"])
    ca = protected_read(ca_file, MAX_OBSERVATION_BYTES)
    _require(_sha(ca) == manifest["ca_sha256"])
    certificate = protected_read(certificate_file, MAX_OBSERVATION_BYTES)
    key = protected_read(private_key_file, MAX_OBSERVATION_BYTES)
    _require(ca and certificate and key)
    return ControlledResponsesTrial(
        _TOKEN,
        manifest_bytes=manifest_bytes,
        wire_bytes=wire_bytes,
        response_bytes=response_bytes,
        ca=ca,
        certificate=certificate,
        key=key,
    )


def read_controlled_responses_evidence(
    trial: ControlledResponsesTrial, *, attempt_bytes: bytes
) -> tuple[RawProbeEvidence, ParentLifecycleEvidence]:
    _live(trial)
    _attempt(attempt_bytes)
    _require(
        trial._attempt_bytes == attempt_bytes
        and trial._evidence is not None
        and trial._lifecycle is not None
    )
    return trial._evidence, trial._lifecycle


def read_controlled_target_bytes(
    trial: ControlledResponsesTrial, *, attempt_bytes: bytes
) -> tuple[tuple[bytes, bytes], ...]:
    """The target's separately retained actual bodies, in observation order."""
    read_controlled_responses_evidence(trial, attempt_bytes=attempt_bytes)
    return trial._raw_target_records


def _b64(raw):
    return base64.b64encode(raw).decode("ascii")


def _unb64(value, limit):
    _require(type(value) is str and len(value) <= (limit + 2) // 3 * 4)
    raw = base64.b64decode(value, validate=True)
    _require(len(raw) <= limit and _b64(raw) == value)
    return raw


def _emit(fd, value):
    raw = canonical_json(value)
    _require(0 < len(raw) <= MAX_PIPE_BYTES)
    frame = struct.pack("!I", len(raw)) + raw
    while frame:
        sent = os.write(fd, frame)
        _require(sent > 0)
        frame = frame[sent:]


def _frames(raw):
    _require(len(raw) <= MAX_PIPE_BYTES)
    result = []
    while raw:
        _require(len(raw) >= 4)
        length = struct.unpack("!I", raw[:4])[0]
        _require(0 < length <= MAX_PIPE_BYTES and len(raw) >= length + 4)
        result.append(strict_json(raw[4 : length + 4], max_bytes=MAX_PIPE_BYTES))
        raw = raw[length + 4 :]
        _require(len(result) <= MAX_REQUESTS + 2)
    return result


def _spawn(trial, mode, value, output_fd, extra_fds=()):
    # The fixed module has two closed roles, never an arbitrary callable/command.
    _require(mode in {"target", "executor"})
    with tempfile.TemporaryFile() as input_file:
        input_file.write(canonical_json(value))
        input_file.flush()
        input_file.seek(0)
        arguments = dict(
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            pass_fds=(input_file.fileno(), output_fd, *extra_fds),
            start_new_session=True,
            env={},
            cwd="/",
            umask=0o077,
        )
        command = [
            sys.executable,
            "-I",
            "-B",
            "-m",
            _MODULE,
            mode,
            str(input_file.fileno()),
            str(output_fd),
            *(str(fd) for fd in extra_fds),
        ]
        # Retain the actual handle before the input context closes or control returns.
        if mode == "target":
            trial._target = subprocess.Popen(command, **arguments)
        else:
            trial._executor = subprocess.Popen(command, **arguments)


def _prepare_tls_directory(trial):
    trial._tls_directory = Path(tempfile.mkdtemp(prefix="aep-qualification-tls-")).resolve()
    metadata = trial._tls_directory.stat()
    trial._tls_directory_identity = (metadata.st_dev, metadata.st_ino)
    for name, raw in (("certificate", trial._certificate), ("key", trial._key)):
        descriptor = os.open(
            trial._tls_directory / name, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600
        )
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(raw)


def _remove_tls_directory(trial):
    if trial._tls_directory is None or trial._tls_removed:
        return True
    try:
        metadata = trial._tls_directory.lstat()
        _require((metadata.st_dev, metadata.st_ino) == trial._tls_directory_identity)
        for name in ("certificate", "key"):
            with suppress(FileNotFoundError):
                (trial._tls_directory / name).unlink()
        trial._tls_directory.rmdir()
        trial._tls_removed = True
        return True
    except (OSError, ValueError):
        return False


def _quiescent(process):
    if process is None or process.poll() is None:
        return False
    try:
        os.killpg(process.pid, 0)
    except ProcessLookupError:
        return True
    except OSError:
        return False
    return False


def _stop(process):
    if process is None:
        return True
    try:
        if process.poll() is None:
            with suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                with suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGKILL)
                with suppress(subprocess.TimeoutExpired):
                    process.wait(timeout=1)
        return _quiescent(process)
    except (OSError, subprocess.SubprocessError):
        return False


def _drain(selector, buffers, timeout=0.05):
    for key, _ in selector.select(timeout):
        block = os.read(key.fd, 65536)
        if block:
            buffers[key.data].extend(block)
            _require(len(buffers[key.data]) <= MAX_PIPE_BYTES)
        else:
            selector.unregister(key.fd)


def _target_result(raw, trial):
    frames = _frames(raw)
    _require(len(frames) >= 2 and frames[0] == {"ready": True})
    terminal = frames[-1]
    _require(type(terminal) is dict and set(terminal) == {"observation"})
    observation = terminal["observation"]
    records = frames[1:-1]
    _require(type(observation) is dict and type(observation.get("requests")) is list)
    _require(len(records) == len(observation["requests"]) <= MAX_REQUESTS)
    originals = []
    for record, summary in zip(records, observation["requests"], strict=True):
        _require(type(record) is dict and set(record) == {"request", "response"})
        request = _unb64(record["request"], MAX_REQUEST_BYTES)
        response = _unb64(record["response"], MAX_RESPONSE_BYTES)
        _require(
            summary["request_sha256"] == _sha(request) and summary["request_bytes"] == len(request)
        )
        _require(
            summary["response_sha256"] == _sha(response)
            and summary["response_bytes"] == len(response)
        )
        originals.append((request, response))
    trial._raw_target_records = tuple(originals)
    result = canonical_json(observation)
    _require(len(result) <= MAX_OBSERVATION_BYTES)
    return result


def execute_and_observe(
    trial: ControlledResponsesTrial,
    request_bytes: bytes,
    deadline: datetime,
    *,
    cancel_event: threading.Event,
    claimed_at: datetime,
    execution_seconds: int,
) -> RawProbeEvidence:
    """One fixed execution after C10's durable claim; never retry on ambiguity."""
    _live(trial)
    _require(type(cancel_event) is threading.Event)
    _require(not trial._started and trial._attempt_bytes is not None)
    _require(type(request_bytes) is bytes and 0 < len(request_bytes) <= MAX_REQUEST_BYTES)
    _require(_sha(request_bytes) == trial._manifest["request_sha256"])
    _require(len(request_bytes) <= strict_json(trial._wire)["max_request_bytes"])
    _require(trial._manifest["implementation_sha256"] == fixture_implementation_sha256())
    _require(trial._manifest["executor_sha256"] == _probe_sha256())
    seconds = execution_remaining(
        deadline=deadline, claimed_at=claimed_at, execution_seconds=execution_seconds
    )
    stop_at = time.monotonic() + seconds
    with trial._lock:
        _require(not trial._started)
        trial._started = True  # Before the first resource/effect; failure never permits resend.
    descriptors: list[int] = []
    readers = {}
    buffers = {"target": bytearray(), "executor": bytearray()}
    stop_write = None
    try:
        _require(not cancel_event.is_set())
        with selectors.DefaultSelector() as selector:
            target_read, target_write = os.pipe()
            readers["target"] = target_read
            descriptors.extend((target_read, target_write))
            stop_read, stop_write = os.pipe()
            descriptors.extend((stop_read, stop_write))
            executor_read, executor_write = os.pipe()
            readers["executor"] = executor_read
            descriptors.extend((executor_read, executor_write))
            _require(not cancel_event.is_set())
            trial._listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            trial._listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            trial._listener.bind(("127.0.0.1", urlsplit(trial._manifest["endpoint"]).port))
            trial._listener.listen(MAX_REQUESTS)
            common = {
                "manifest": _b64(trial._manifest_bytes),
                "attempt": _b64(trial._attempt_bytes),
                "request": _b64(request_bytes),
                "deadline": deadline.isoformat(),
                "claimed_at": claimed_at.isoformat(),
                "execution_seconds": execution_seconds,
            }
            _prepare_tls_directory(trial)
            target_input = {
                **common,
                "response": _b64(trial._response),
                "tls_directory": str(trial._tls_directory),
            }
            _require(not cancel_event.is_set() and time.monotonic() < stop_at)
            _spawn(
                trial, "target", target_input, target_write, (trial._listener.fileno(), stop_read)
            )
            trial._target_pgid = os.getpgid(trial._target.pid)
            _require(trial._target_pgid == trial._target.pid)
            os.close(target_write)
            descriptors.remove(target_write)
            os.close(stop_read)
            descriptors.remove(stop_read)
            selector.register(target_read, selectors.EVENT_READ, "target")
            # Ready is exactly the first framed record, no caller readiness flag.
            ready = struct.pack("!I", len(canonical_json({"ready": True}))) + canonical_json(
                {"ready": True}
            )
            while len(buffers["target"]) < len(ready):
                _require(not cancel_event.is_set())
                _require(time.monotonic() < stop_at and trial._target.poll() is None)
                _drain(selector, buffers)
            _require(bytes(buffers["target"][: len(ready)]) == ready)
            executor_input = {**common, "ca": _b64(trial._ca), "wire": _b64(trial._wire)}
            # Crucially target_write is already closed, and NOT in executor pass_fds.
            _require(not cancel_event.is_set() and time.monotonic() < stop_at)
            _spawn(trial, "executor", executor_input, executor_write)
            trial._executor_pgid = os.getpgid(trial._executor.pid)
            _require(trial._executor_pgid == trial._executor.pid)
            os.close(executor_write)
            descriptors.remove(executor_write)
            selector.register(executor_read, selectors.EVENT_READ, "executor")
            while trial._executor.poll() is None:
                _require(not cancel_event.is_set())
                _require(time.monotonic() < stop_at and trial._target.poll() is None)
                _drain(selector, buffers)
            _require(trial._executor.returncode == 0 and _quiescent(trial._executor))
            os.write(stop_write, b"s")
            os.close(stop_write)
            descriptors.remove(stop_write)
            stop_write = None
            while selector.get_map() or trial._target.poll() is None:
                _require(not cancel_event.is_set())
                _require(time.monotonic() < stop_at)
                _drain(selector, buffers)
            _require(trial._target.returncode == 0 and _quiescent(trial._target))
            trial._listener.close()
            _require(_remove_tls_directory(trial))
            result = _frames(bytes(buffers["executor"]))
            _require(
                len(result) == 1
                and type(result[0]) is dict
                and set(result[0]) == {"response", "transcript"}
            )
            response = result[0]["response"]
            response = None if response is None else _unb64(response, MAX_RESPONSE_BYTES)
            transcript = _unb64(result[0]["transcript"], MAX_OBSERVATION_BYTES)
            evidence = RawProbeEvidence(
                request_bytes, response, transcript, _target_result(bytes(buffers["target"]), trial)
            )
            lifecycle = ParentLifecycleEvidence(
                trial._target.pid,
                trial._target_pgid,
                trial._executor.pid,
                trial._executor_pgid,
                True,
                True,
                trial._listener.fileno() == -1,
                True,
            )
            _require(not cancel_event.is_set())
            trial._evidence, trial._lifecycle = evidence, lifecycle
            return evidence
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        raise FixtureUnavailable("Controlled qualification fixture unavailable") from None
    finally:
        # Executor quiescence precedes target shutdown even on an interrupted trial.
        executor_stopped = _stop(trial._executor)
        if executor_stopped:
            if stop_write is not None:
                with suppress(OSError):
                    os.write(stop_write, b"s")
            _stop(trial._target)
        cleanup_known = executor_stopped and (trial._target is None or _quiescent(trial._target))
        if cleanup_known:
            if trial._listener is not None:
                trial._listener.close()
            if _remove_tls_directory(trial):
                trial._key = trial._certificate = b""
            if trial._evidence is None:
                for name, fd in readers.items():
                    with suppress(OSError):
                        os.set_blocking(fd, False)
                        while len(buffers[name]) <= MAX_PIPE_BYTES:
                            block = os.read(fd, min(65536, MAX_PIPE_BYTES + 1 - len(buffers[name])))
                            if not block:
                                break
                            buffers[name].extend(block)
            for fd in descriptors:
                with suppress(OSError):
                    os.close(fd)
        else:
            # Preserve exact custody for the protected owner, never hide unknown cleanup.
            trial._retained_descriptors = tuple(descriptors)
        if trial._evidence is None:
            trial._failed_pipe_bytes = tuple((name, bytes(raw)) for name, raw in buffers.items())


def _read_request(connection):
    """One bounded HTTP message; malformed/pipelined input is a recorded rejection."""
    raw = bytearray()
    while b"\r\n\r\n" not in raw:
        part = connection.recv(4096)
        if not part:
            break
        raw.extend(part)
        _require(len(raw) <= 16384 + MAX_REQUEST_BYTES)
        if len(raw) > 16384 and b"\r\n\r\n" not in raw:
            break
    header, separator, body = bytes(raw).partition(b"\r\n\r\n")
    method = path = ""
    valid = bool(separator) and len(header) <= 16384
    length = 0
    try:
        lines = header.decode("ascii").split("\r\n")
        method, path, version = lines[0].split(" ")
        valid = valid and version == "HTTP/1.1" and len(method) <= 16 and len(path) <= 2048
        headers = {}
        for line in lines[1:]:
            name, value = line.split(":", 1)
            name, value = name.lower(), value.strip()
            _require(name not in headers)
            headers[name] = value
        _require("transfer-encoding" not in headers and "authorization" not in headers)
        _require(re.fullmatch("0|[1-9][0-9]{0,5}", headers.get("content-length", "")))
        length = int(headers["content-length"])
        _require(length <= MAX_REQUEST_BYTES)
        while len(body) < length:
            part = connection.recv(min(4096, length - len(body)))
            if not part:
                break
            body += part
        valid = valid and len(body) == length
    except (ValueError, UnicodeError):
        valid = False
    _require(len(body) <= MAX_REQUEST_BYTES)
    _require(len(method) <= 16 and len(path) <= 2048)
    return method, path, body, valid


def _target(value, output, listener_fd, stop_fd):
    manifest = parse_fixture_manifest(_unb64(value["manifest"], MAX_OBSERVATION_BYTES))
    _require(manifest["implementation_sha256"] == fixture_implementation_sha256())
    attempt = _attempt(_unb64(value["attempt"], MAX_OBSERVATION_BYTES))
    response = _unb64(value["response"], MAX_RESPONSE_BYTES)
    request = _unb64(value["request"], MAX_REQUEST_BYTES)
    _require(
        _sha(response) == manifest["response_sha256"]
        and _sha(request) == manifest["request_sha256"]
    )
    usage = _usage(response)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    # The parent retains these exact files through child exit, including SIGKILL.
    directory = Path(value["tls_directory"])
    _require(directory.is_absolute() and directory.resolve() == directory)
    metadata = directory.stat()
    _require(metadata.st_uid == os.geteuid() and metadata.st_mode & 0o077 == 0)
    certificate, key = directory / "certificate", directory / "key"
    protected_read(certificate, MAX_OBSERVATION_BYTES)
    protected_read(key, MAX_OBSERVATION_BYTES)
    context.load_cert_chain(certificate, key)
    deadline = datetime.fromisoformat(value["deadline"])
    rows = []
    emitted_usage = None
    with socket.socket(fileno=listener_fd) as listener, selectors.DefaultSelector() as selector:
        listener.setblocking(False)
        selector.register(listener, selectors.EVENT_READ, "listener")
        selector.register(stop_fd, selectors.EVENT_READ, "stop")
        _emit(output, {"ready": True})
        stopping = False
        while True:
            _require(datetime.now(UTC) < deadline)
            ready = selector.select(0 if stopping else 0.05)
            if stopping and not any(key.data == "listener" for key, _ in ready):
                break
            for selected, _ in ready:
                if selected.data == "stop":
                    _require(os.read(stop_fd, 2) == b"s")
                    selector.unregister(stop_fd)
                    stopping = True
                    continue
                connection, _ = listener.accept()
                _require(len(rows) < MAX_REQUESTS)
                method = path = ""
                body = sent = b""
                status = 0
                with connection:
                    connection.settimeout(
                        min(1.0, max(0.001, (deadline - datetime.now(UTC)).total_seconds()))
                    )
                    try:
                        with context.wrap_socket(
                            connection, server_side=True, suppress_ragged_eofs=False
                        ) as tls:
                            method, path, body, valid = _read_request(tls)
                            status = (
                                200
                                if valid
                                and not rows
                                and method == "POST"
                                and path == "/v1/responses"
                                and body == request
                                else 400
                            )
                            outgoing = response if status == 200 else b""
                            header = (
                                f"HTTP/1.1 {status} {'OK' if status == 200 else 'Bad Request'}\r\n"
                                f"Content-Length: {len(outgoing)}\r\nContent-Type: text/event-stream\r\nConnection: close\r\n\r\n"
                            ).encode("ascii")
                            tls.sendall(header + outgoing)
                            sent = outgoing
                            # The fixed executor initiates close_notify after the exact
                            # finite response. Retain trailing app bytes before refusal.
                            trailing = tls.recv(MAX_REQUEST_BYTES - len(body) + 1)
                            body += trailing
                            _require(not trailing)
                            tls.unwrap().close()  # Answer TLS shutdown; never use plaintext.
                            if status == 200:
                                emitted_usage = usage
                    except (OSError, ValueError):
                        # A partial/unknown response is never a successful observation.
                        _emit(
                            output,
                            {
                                "request": _b64(body),
                                "response": _b64(sent),
                                "failure": {"method": method, "path": path, "http_status": status},
                            },
                        )
                        raise FixtureUnavailable("Controlled target request incomplete") from None
                rows.append(
                    {
                        "method": method,
                        "path": path,
                        "request_sha256": _sha(body),
                        "request_bytes": len(body),
                        "response_sha256": _sha(sent),
                        "response_bytes": len(sent),
                        "http_status": status,
                    }
                )
                _emit(output, {"request": _b64(body), "response": _b64(sent)})
        observation = {
            "schema_version": 1,
            **{k: v for k, v in attempt.items() if k != "request_sha256"},
            "implementation_sha256": manifest["implementation_sha256"],
            "requests": rows,
            "emitted_usage": emitted_usage,
        }
        _require(len(canonical_json(observation)) <= MAX_OBSERVATION_BYTES)
        _emit(output, {"observation": observation})


def _executor(value, output):
    manifest = parse_fixture_manifest(_unb64(value["manifest"], MAX_OBSERVATION_BYTES))
    _require(manifest["implementation_sha256"] == fixture_implementation_sha256())
    _require(manifest["executor_sha256"] == _probe_sha256())
    from ai_support.model_configurations.qualification_probe import execute_fixed_probe

    result = execute_fixed_probe(
        _unb64(value["request"], MAX_REQUEST_BYTES),
        endpoint=manifest["endpoint"],
        tls_ca_pem=_unb64(value["ca"], MAX_OBSERVATION_BYTES),
        deadline=datetime.fromisoformat(value["deadline"]),
        attempt_bytes=_unb64(value["attempt"], MAX_OBSERVATION_BYTES),
        wire_bytes=_unb64(value["wire"], MAX_OBSERVATION_BYTES),
        claimed_at=datetime.fromisoformat(value["claimed_at"]),
        execution_seconds=value["execution_seconds"],
    )
    _require(result.response_bytes is None or len(result.response_bytes) <= MAX_RESPONSE_BYTES)
    _require(len(result.transcript_bytes) <= MAX_OBSERVATION_BYTES)
    _emit(
        output,
        {
            "response": None if result.response_bytes is None else _b64(result.response_bytes),
            "transcript": _b64(result.transcript_bytes),
        },
    )


def _main():
    _require(sys.argv[1] in {"target", "executor"})
    _require(len(sys.argv) == (6 if sys.argv[1] == "target" else 4))
    input_fd, output_fd = int(sys.argv[2]), int(sys.argv[3])
    with os.fdopen(input_fd, "rb") as stream:
        value = strict_json(stream.read(MAX_PIPE_BYTES + 1), max_bytes=MAX_PIPE_BYTES)
    if sys.argv[1] == "target":
        _target(value, output_fd, int(sys.argv[4]), int(sys.argv[5]))
    else:
        _executor(value, output_fd)
    os.close(output_fd)


if __name__ == "__main__":
    try:
        _main()
    except Exception:
        sys.exit(70)
