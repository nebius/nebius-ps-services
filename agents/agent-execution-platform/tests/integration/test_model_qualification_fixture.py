"""Declared native TLS component controls; never C10/qualification authority proof."""

import os
import select
import socket
import ssl
import sys
import threading
from contextlib import contextmanager, suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest

from ai_support.contracts import canonical_json, strict_json
from ai_support.model_configurations import qualification_fixture as fixture


def _http_request(body):
    return (
        b"POST /v1/responses HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: "
        + str(len(body)).encode()
        + b"\r\n\r\n"
        + body
    )


@pytest.fixture
def native_selection():
    """Root-declared protected inputs, never an observation/result upload."""
    path = os.environ.get("AEP_CONTROLLED_RESPONSES_NATIVE_INPUT")
    if path is None:
        pytest.skip("requires a declared fixed local TLS component trial")
    value = strict_json(fixture.protected_read(Path(path), 2 * 1048576), max_bytes=2 * 1048576)
    assert set(value) == {
        "manifest",
        "wire",
        "request",
        "response",
        "attempt",
        "paths",
        "audit_file",
    }
    return SimpleNamespace(
        manifest=value["manifest"],
        wire=fixture._unb64(value["wire"], 65536),
        request=fixture._unb64(value["request"], 65536),
        response=fixture._unb64(value["response"], 1048576),
        attempt=value["attempt"],
        paths={name: Path(path) for name, path in value["paths"].items()},
        audit_file=Path(value["audit_file"]),
    )


def _native_audit(selection, value):
    value = {
        "fixture_sha256": fixture.fixture_implementation_sha256(),
        "executor_sha256": fixture._probe_sha256(),
        "parent_pid": os.getpid(),
        **value,
    }
    descriptor = os.open(
        selection.audit_file, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600
    )
    with os.fdopen(descriptor, "ab") as stream:
        stream.write(canonical_json(value) + b"\n")


@contextmanager
def _native_case(selection, case, trial=None):
    """Journal partial ownership even when setup, assertions, or cleanup fail."""
    record = {"case": case, "cleanup_errors": []}
    try:
        yield record
    finally:
        primary = sys.exception()
        record["primary_error"] = None if primary is None else type(primary).__name__
        if trial is not None:
            record.update(
                target_pid=None if trial._target is None else trial._target.pid,
                executor_pid=None if trial._executor is None else trial._executor.pid,
                tls_directory=None if trial._tls_directory is None else str(trial._tls_directory),
                tls_directory_removed=trial._tls_removed,
            )
        try:
            _native_audit(selection, record)
        except BaseException as error:
            # Preserve resource identities in captured stderr if the audit file fails.
            with suppress(OSError):
                print(canonical_json(record).decode(), file=sys.stderr)
            if primary is None:
                raise
            primary.add_note(f"Native audit failed: {type(error).__name__}")
        if primary is None and record["cleanup_errors"]:
            raise AssertionError(record["cleanup_errors"])


def _cleanup(record, name, action):
    try:
        action()
    except BaseException as error:
        record["cleanup_errors"].append(f"{name}: {type(error).__name__}")


def _thread_record(record, thread, listener):
    record.update(
        thread_name=None if thread is None else thread.name,
        thread_ident=None if thread is None else thread.ident,
        thread_native_id=None if thread is None else thread.native_id,
        thread_joined=thread is None or not thread.is_alive(),
        listener_closed=listener is None or listener.fileno() == -1,
    )
    if not record["thread_joined"]:
        record["cleanup_errors"].append("server thread remains alive")


def _native_trial(selection):
    trial = fixture.prepare_controlled_responses_trial(
        manifest_bytes=canonical_json(selection.manifest),
        wire_bytes=selection.wire,
        response_bytes=selection.response,
        **selection.paths,
    )
    trial.bind_attempt(canonical_json(selection.attempt))
    return trial


def _assert_native_cleanup(trial):
    for process in (trial._target, trial._executor):
        if process is not None:
            assert process.poll() is not None
            with pytest.raises(ProcessLookupError):
                os.killpg(process.pid, 0)
    assert trial._listener.fileno() == -1
    assert trial._tls_removed and not trial._tls_directory.exists()


@pytest.mark.slow
@pytest.mark.local_network
def test_native_fixed_executor_target_orderly_close(native_selection):
    trial = _native_trial(native_selection)
    with _native_case(native_selection, "orderly_close", trial):
        evidence = fixture.execute_and_observe(
            trial,
            native_selection.request,
            datetime.now(UTC) + timedelta(seconds=10),
            cancel_event=threading.Event(),
            claimed_at=datetime.now(UTC),
            execution_seconds=10,
        )
        observed, lifecycle = fixture.read_controlled_responses_evidence(
            trial, attempt_bytes=canonical_json(native_selection.attempt)
        )
        assert observed is evidence and evidence.response_bytes == native_selection.response
        assert strict_json(evidence.executor_transcript_bytes)["outcome"] == "completed"
        assert strict_json(evidence.target_observation_bytes)["requests"][0]["http_status"] == 200
        assert fixture.read_controlled_target_bytes(
            trial, attempt_bytes=canonical_json(native_selection.attempt)
        ) == ((native_selection.request, native_selection.response),)
        assert (
            lifecycle.target_quiescent
            and lifecycle.executor_quiescent
            and lifecycle.observation_eof
        )
        _assert_native_cleanup(trial)


@pytest.mark.slow
@pytest.mark.local_network
@pytest.mark.parametrize("fault", ["handoff", "cancellation"])
def test_native_actual_child_cleanup_faults(native_selection, monkeypatch, fault):
    trial, cancellation = _native_trial(native_selection), threading.Event()
    original_temporary, original_spawn = fixture.tempfile.TemporaryFile, fixture._spawn

    class FailingHandoff:
        def __enter__(self):
            self.stream = original_temporary()
            return self.stream

        def __exit__(self, *args):
            self.stream.close()
            raise OSError("injected post-launch handoff failure")

    def cancel_after_executor(owner, mode, *args):
        original_spawn(owner, mode, *args)
        if mode == "executor":
            cancellation.set()

    if fault == "handoff":
        monkeypatch.setattr(fixture.tempfile, "TemporaryFile", FailingHandoff)
    else:
        monkeypatch.setattr(fixture, "_spawn", cancel_after_executor)
    with _native_case(native_selection, fault, trial):
        with pytest.raises(ValueError):
            fixture.execute_and_observe(
                trial,
                native_selection.request,
                datetime.now(UTC) + timedelta(seconds=10),
                cancel_event=cancellation,
                claimed_at=datetime.now(UTC),
                execution_seconds=10,
            )
        assert trial._target is not None
        assert (trial._executor is None) == (fault == "handoff")
        with pytest.raises(ValueError):
            fixture.read_controlled_responses_evidence(
                trial, attempt_bytes=canonical_json(native_selection.attempt)
            )
        _assert_native_cleanup(trial)


def _native_listener(selection):
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", urlsplit(selection.manifest["endpoint"]).port))
        listener.listen(2)
        listener.settimeout(2)
    except BaseException:
        with suppress(OSError):
            listener.close()
        raise
    return listener


def _finite_response(channel):
    received = b""
    while b"\r\n\r\n" not in received:
        part = channel.recv(4096)
        assert part and len(received) <= 16384
        received += part
    header, body = received.split(b"\r\n\r\n", 1)
    fields = dict(line.split(b": ", 1) for line in header.split(b"\r\n")[1:])
    size = int(fields[b"Content-Length"])
    while len(body) < size:
        part = channel.recv(size - len(body))
        assert part
        body += part
    return int(header.split(b" ")[1]), body


def _actual_executor(selection, seconds=5):
    from ai_support.model_configurations.qualification_probe import execute_fixed_probe

    claimed_at = datetime.now(UTC)
    return execute_fixed_probe(
        selection.request,
        endpoint=selection.manifest["endpoint"],
        tls_ca_pem=fixture.protected_read(selection.paths["ca_file"], 65536),
        deadline=claimed_at + timedelta(seconds=seconds),
        claimed_at=claimed_at,
        execution_seconds=seconds,
        attempt_bytes=canonical_json(selection.attempt),
        wire_bytes=selection.wire,
    )


@pytest.mark.slow
@pytest.mark.local_network
@pytest.mark.parametrize("fault", ["extra_response", "ragged_response", "slow_response"])
def test_native_executor_rejects_invalid_tls_shutdown(native_selection, fault):
    listener, thread, server_errors = None, None, []
    release_server = threading.Event()
    fault_reached = threading.Event()

    def server():
        try:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            context.load_cert_chain(
                native_selection.paths["certificate_file"],
                native_selection.paths["private_key_file"],
            )
            connection, _ = listener.accept()
            with connection:
                connection.settimeout(2)
                with context.wrap_socket(
                    connection, server_side=True, suppress_ragged_eofs=False
                ) as tls:
                    assert fixture._read_request(tls)[2] == native_selection.request
                    if fault == "slow_response":
                        fault_reached.set()
                        release_server.wait(2)
                        return
                    header = (
                        f"HTTP/1.1 200 OK\r\nContent-Length: {len(native_selection.response)}\r\nContent-Type: text/event-stream\r\nConnection: close\r\n\r\n"
                    ).encode()
                    tls.sendall(header + native_selection.response)
                    if fault == "extra_response":
                        tls.sendall(b"extra-response")  # Separate TLS record after finite response.
                        fault_reached.set()
                        tls.unwrap().close()
                    else:
                        os.close(tls.detach())  # Deliberately omit close_notify.
                        fault_reached.set()
        except (OSError, ValueError) as error:
            server_errors.append(type(error).__name__)

    with _native_case(native_selection, fault) as audit:
        try:
            listener = _native_listener(native_selection)
            thread = threading.Thread(target=server, name=f"qualification-{fault}")
            thread.start()
            result = _actual_executor(native_selection, 1 if fault == "slow_response" else 5)
            assert fault_reached.is_set()
            transcript = strict_json(result.transcript_bytes)
            audit.update(
                outcome=transcript["outcome"],
                response_sha256=None
                if result.response_bytes is None
                else fixture._sha(result.response_bytes),
            )
            assert result.response_bytes == (
                None if fault == "slow_response" else native_selection.response
            )
            assert (
                transcript["outcome"] == "unknown"
                and transcript["failure_code"] == "qualification_transport_failed"
            )
        finally:
            release_server.set()
            if listener is not None:
                _cleanup(audit, "listener close", listener.close)
            if thread is not None and thread.ident is not None:
                _cleanup(audit, "server join", lambda: thread.join(4))
            audit["server_errors"] = server_errors
            audit["fault_reached"] = fault_reached.is_set()
            _thread_record(audit, thread, listener)


@pytest.mark.slow
@pytest.mark.local_network
@pytest.mark.parametrize("fault", ["extra_request", "ragged_request", "additional_connection"])
def test_native_target_retains_invalid_requests(native_selection, fault):
    trial = _native_trial(native_selection)
    listener, thread, errors = None, None, []
    descriptors = {}
    collected = b""

    def retain(fd):
        descriptors[fd] = None
        info = os.fstat(fd)
        descriptors[fd] = (info.st_dev, info.st_ino)
        return fd

    def close_retained(fd):
        try:
            info = os.fstat(fd)
        except OSError:
            return
        if descriptors[fd] is not None and (info.st_dev, info.st_ino) != descriptors[fd]:
            raise AssertionError("owned descriptor identity changed")
        os.close(fd)

    def target():
        try:
            fixture._target(value, observation_write, target_listener_fd, stop_read)
        except (OSError, ValueError) as error:
            errors.append(type(error).__name__)
        finally:
            os.close(observation_write)

    with _native_case(native_selection, fault, trial) as audit:
        try:
            fixture._prepare_tls_directory(trial)
            listener = _native_listener(native_selection)
            observation_read, observation_write = os.pipe()
            descriptors.update(dict.fromkeys((observation_read, observation_write)))
            retain(observation_read)
            retain(observation_write)
            stop_read, stop_write = os.pipe()
            descriptors.update(dict.fromkeys((stop_read, stop_write)))
            retain(stop_read)
            retain(stop_write)
            target_listener_fd = retain(os.dup(listener.fileno()))
            value = {
                "manifest": fixture._b64(trial.manifest_bytes),
                "attempt": fixture._b64(canonical_json(native_selection.attempt)),
                "request": fixture._b64(native_selection.request),
                "response": fixture._b64(native_selection.response),
                "deadline": (datetime.now(UTC) + timedelta(seconds=5)).isoformat(),
                "tls_directory": str(trial._tls_directory),
            }
            thread = threading.Thread(target=target, name=f"qualification-{fault}")
            thread.start()
            assert select.select([observation_read], [], [], 2)[0]
            collected += os.read(observation_read, 4096)
            assert fixture._frames(collected) == [{"ready": True}]
            if fault == "additional_connection":
                assert (
                    strict_json(_actual_executor(native_selection).transcript_bytes)["outcome"]
                    == "completed"
                )
            context = ssl.create_default_context(
                cadata=fixture.protected_read(native_selection.paths["ca_file"], 65536).decode()
            )
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            with (
                socket.create_connection(listener.getsockname(), timeout=2) as raw,
                context.wrap_socket(
                    raw, server_hostname="127.0.0.1", suppress_ragged_eofs=False
                ) as tls,
            ):
                tls.settimeout(2)
                tls.sendall(_http_request(native_selection.request))
                status, body = _finite_response(tls)
                assert status == (400 if fault == "additional_connection" else 200)
                if fault == "extra_request":
                    tls.sendall(b"extra-request")
                    with suppress(OSError):
                        tls.recv(1)
                elif fault == "ragged_request":
                    os.close(tls.detach())
                else:
                    tls.unwrap().close()
            if fault == "additional_connection":
                os.write(stop_write, b"s")
            thread.join(4)
            assert not thread.is_alive()
            while True:
                part = os.read(observation_read, 65536)
                if not part:
                    break
                collected += part
            records = fixture._frames(collected)
            if fault == "additional_connection":
                assert not errors
                assert [row["http_status"] for row in records[-1]["observation"]["requests"]] == [
                    200,
                    400,
                ]
            else:
                assert errors == ["FixtureUnavailable"]
                assert records[-1]["failure"]["http_status"] == 200
                observed_request = fixture._unb64(records[-1]["request"], 65536)
                assert observed_request == native_selection.request + (
                    b"extra-request" if fault == "extra_request" else b""
                )
        finally:
            if thread is not None and thread.is_alive():
                with suppress(OSError):
                    os.write(stop_write, b"s")
                _cleanup(audit, "target join", lambda: thread.join(4))
            if listener is not None:
                _cleanup(audit, "listener close", listener.close)
            _thread_record(audit, thread, listener)
            if audit["thread_joined"]:
                for fd in descriptors:
                    _cleanup(audit, f"descriptor {fd} close", lambda fd=fd: close_retained(fd))
                if not fixture._remove_tls_directory(trial):
                    audit["cleanup_errors"].append("TLS directory retained")
            audit.update(
                target_errors=errors,
                observation_sha256=fixture._sha(collected),
                retained_descriptors=list(descriptors) if not audit["thread_joined"] else [],
            )
