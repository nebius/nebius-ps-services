"""Pure custody/framing checks; these do not claim native process/TLS proof."""

import base64
import hashlib
import io
import os
import select
import struct
import threading
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from ai_support.contracts import canonical_json, strict_json
from ai_support.model_configurations import qualification_fixture as fixture


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def sse():
    return b"".join(
        b"event: " + value["type"].encode() + b"\ndata: " + canonical_json(value) + b"\n\n"
        for value in (
            {"type": "response.created", "response": {"id": "synthetic"}},
            {
                "type": "response.completed",
                "response": {"id": "synthetic", "usage": {"input_tokens": 1, "output_tokens": 1}},
            },
        )
    )


@pytest.fixture
def inputs(tmp_path, monkeypatch):
    monkeypatch.setattr(fixture, "_probe_sha256", lambda: "e" * 64)
    request, response = canonical_json({"stream": True}), sse()
    wire = canonical_json(
        {
            "wire_contract_id": "selected-wire",
            "protocol": "responses",
            "request_schema_artifact_id": "request-schema",
            "request_schema_sha256": "a" * 64,
            "event_schema_artifact_id": "event-schema",
            "event_schema_sha256": "b" * 64,
            "schema_dialect": "json-schema-2020-12",
            "runtime_digest": "c" * 64,
            "provider_revision": "synthetic",
            "supports_stable_request_id": False,
            "supports_remote_cancel": False,
            "evidence_record_id": "original-evidence",
            "execution_policy_artifact_id": "policy",
            "execution_policy_sha256": "d" * 64,
            "max_request_bytes": 65536,
            "max_response_events": 2,
            "max_response_bytes": 1048576,
            "max_event_bytes": 65536,
            "max_argument_bytes": 4096,
            "max_json_depth": 16,
        }
    )
    manifest = {
        "schema_version": 1,
        "profile": fixture.PROFILE,
        **{key: key.replace("_", "-") for key in fixture._IDS},
        **dict.fromkeys(fixture._HASHES, "f" * 64),
        "authentication_target": {
            "kind": "model_provider",
            "definition_id": "distinct-auth-target",
        },
        "endpoint": "https://127.0.0.1:47123/v1/responses",
        "request_sha256": sha(request),
        "wire_contract_sha256": sha(wire),
        "response_sha256": sha(response),
        "ca_sha256": sha(b"test-ca"),
        "implementation_sha256": fixture.fixture_implementation_sha256(),
        "executor_sha256": "e" * 64,
    }
    paths = {}
    for name, raw in (
        ("ca_file", b"test-ca"),
        ("certificate_file", b"test-certificate"),
        ("private_key_file", b"test-key"),
    ):
        path = tmp_path / name
        path.write_bytes(raw)
        path.chmod(0o600)
        paths[name] = path
    attempt = {key: key.replace("_", "-") for key in fixture._ATTEMPT}
    for name in ("request_sha256", "fixture_manifest_id", "target_binding_id"):
        attempt[name] = manifest[name]
    return SimpleNamespace(
        manifest=manifest,
        request=request,
        wire=wire,
        response=response,
        paths=paths,
        attempt=attempt,
    )


def prepare(inputs):
    return fixture.prepare_controlled_responses_trial(
        manifest_bytes=canonical_json(inputs.manifest),
        wire_bytes=inputs.wire,
        response_bytes=inputs.response,
        **inputs.paths,
    )


def test_prepare_is_listener_free_and_explicit_auth_target_is_distinct(inputs, monkeypatch):
    monkeypatch.setattr(
        fixture.socket, "socket", lambda *a, **k: pytest.fail("listener before admission")
    )
    trial = prepare(inputs)
    assert fixture.parse_fixture_manifest(trial.manifest_bytes) == inputs.manifest
    assert (
        inputs.manifest["provider_profile_id"]
        != inputs.manifest["authentication_target"]["definition_id"]
    )
    assert "test-key" not in repr(trial)


@pytest.mark.parametrize(
    "mutation",
    [
        lambda v: v.update(extra=True),
        lambda v: v.pop("executor_sha256"),
        lambda v: v.update(schema_version=True),
        lambda v: v.update(request_sha256="A" * 64),
        lambda v: v.update(profile="different"),
        lambda v: v.update(endpoint="https://localhost:47123/v1/responses"),
        lambda v: v.update(endpoint="https://127.0.0.1:0/v1/responses"),
        lambda v: v.update(endpoint="https://127.0.0.1:47123/v1/responses?next=other"),
        lambda v: v.update(endpoint="https://x@127.0.0.1:47123/v1/responses"),
        lambda v: v.update(authentication_target={"kind": "integration", "definition_id": "other"}),
    ],
)
def test_manifest_closed_and_exact(inputs, mutation):
    mutation(inputs.manifest)
    with pytest.raises(ValueError):
        fixture.parse_fixture_manifest(canonical_json(inputs.manifest))


@pytest.mark.parametrize(
    "field",
    [
        "implementation_sha256",
        "executor_sha256",
        "wire_contract_sha256",
        "response_sha256",
        "ca_sha256",
    ],
)
def test_prepare_checks_original_pins(inputs, field):
    inputs.manifest[field] = "0" * 64
    with pytest.raises(ValueError):
        prepare(inputs)


def test_prepare_rejects_unprotected_key(inputs):
    inputs.paths["private_key_file"].chmod(0o644)
    with pytest.raises(ValueError):
        prepare(inputs)


@pytest.mark.parametrize(
    "field,value",
    [
        ("protocol", "messages"),
        ("max_response_bytes", 1),
        ("max_response_events", 1),
        ("max_event_bytes", 1),
    ],
)
def test_fixture_preserves_lower_original_wire_bounds(inputs, field, value):
    wire = strict_json(inputs.wire)
    wire[field] = value
    inputs.wire = canonical_json(wire)
    inputs.manifest["wire_contract_sha256"] = sha(inputs.wire)
    with pytest.raises(ValueError):
        prepare(inputs)


def test_binding_is_one_attempt_and_reader_requires_actual_owner(inputs):
    trial = prepare(inputs)
    raw = canonical_json(inputs.attempt)
    trial.bind_attempt(raw)
    with pytest.raises(ValueError):
        trial.bind_attempt(raw)
    with pytest.raises(ValueError):
        fixture.read_controlled_responses_evidence(trial, attempt_bytes=raw)
    with pytest.raises(ValueError):
        fixture.read_controlled_responses_evidence(object(), attempt_bytes=raw)
    fixture._OWNERS.discard(trial)
    with pytest.raises(ValueError):
        fixture.read_controlled_responses_evidence(trial, attempt_bytes=raw)


@pytest.mark.parametrize("field", ["fixture_manifest_id", "target_binding_id", "request_sha256"])
def test_binding_requires_original_identity(inputs, field):
    trial = prepare(inputs)
    inputs.attempt[field] = "0" * 64 if field.endswith("sha256") else "other"
    with pytest.raises(ValueError):
        trial.bind_attempt(canonical_json(inputs.attempt))


def test_forked_owner_is_not_live(inputs, monkeypatch):
    trial = prepare(inputs)
    monkeypatch.setattr(fixture.os, "getpid", lambda: trial._pid + 1)
    with pytest.raises(ValueError):
        trial.bind_attempt(canonical_json(inputs.attempt))


@pytest.mark.parametrize(
    "response",
    [
        b"{}",
        sse()[:-1],
        sse() + b"data: [DONE]\n\n",
        sse().replace(b"response.created", b"response.other"),
    ],
)
def test_sse_requires_fixed_finite_event_framing(response):
    with pytest.raises(ValueError):
        fixture._usage(response)


def frame(value):
    raw = canonical_json(value)
    return struct.pack("!I", len(raw)) + raw


@pytest.mark.parametrize(
    "raw",
    [
        b"\x00",
        struct.pack("!I", 0),
        struct.pack("!I", fixture.MAX_PIPE_BYTES + 1),
        frame({"one": 1})[:-1],
        frame({}) * 19,
    ],
)
def test_observation_framing_rejects_incomplete_or_excess(raw):
    with pytest.raises(ValueError):
        fixture._frames(raw)


class Connection:
    def __init__(self, raw, chunk=4096):
        self.stream, self.chunk = io.BytesIO(raw), chunk

    def recv(self, limit):
        return self.stream.read(min(limit, self.chunk))


def request(body, headers=b"", method=b"POST", path=b"/v1/responses"):
    return (
        method
        + b" "
        + path
        + b" HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: "
        + str(len(body)).encode()
        + b"\r\n"
        + headers
        + b"\r\n"
        + body
    )


def test_request_reads_fragmented_original_bytes():
    body = b'{"stream":true}'
    assert fixture._read_request(Connection(request(body), chunk=1)) == (
        "POST",
        "/v1/responses",
        body,
        True,
    )


@pytest.mark.parametrize(
    "headers",
    [b"Content-Length: 1\r\n", b"Transfer-Encoding: chunked\r\n", b"Authorization: invalid\r\n"],
)
def test_request_rejects_ambiguous_framing_and_auth(headers):
    assert fixture._read_request(Connection(request(b"{}", headers)))[-1] is False


def test_request_rejects_pipelined_bytes_and_truncation():
    assert fixture._read_request(Connection(request(b"{}") + request(b"{}")))[-1] is False
    assert fixture._read_request(Connection(request(b"{}")[:-1]))[-1] is False


def test_target_raw_join_preserves_original_bytes_and_rejects_forgery(inputs):
    trial = prepare(inputs)
    summary = {
        "method": "POST",
        "path": "/v1/responses",
        "request_sha256": sha(inputs.request),
        "request_bytes": len(inputs.request),
        "response_sha256": sha(inputs.response),
        "response_bytes": len(inputs.response),
        "http_status": 200,
    }
    raw = frame({"ready": True}) + frame(
        {
            "request": base64.b64encode(inputs.request).decode(),
            "response": base64.b64encode(inputs.response).decode(),
        }
    )
    observation = {"requests": [summary]}
    assert fixture._target_result(
        raw + frame({"observation": observation}), trial
    ) == canonical_json(observation)
    assert trial._raw_target_records == ((inputs.request, inputs.response),)
    summary["response_sha256"] = "0" * 64
    with pytest.raises(ValueError):
        fixture._target_result(raw + frame({"observation": observation}), trial)


def test_spawn_executor_has_only_its_input_and_result_fds(monkeypatch):
    calls = []

    def popen(command, **kwargs):
        calls.append((command, kwargs))
        assert os.fstat(kwargs["pass_fds"][0])
        return object()

    monkeypatch.setattr(fixture.subprocess, "Popen", popen)
    trial = SimpleNamespace()
    fixture._spawn(trial, "executor", {"public": "bounded"}, 100)
    assert trial._executor is not None
    command, options = calls[0]
    assert command[1:5] == ["-I", "-B", "-m", fixture._MODULE]
    assert options["pass_fds"][1:] == (100,)
    assert options["env"] == {} and options["start_new_session"] and options["close_fds"]


def test_failed_launch_spends_attempt_and_closes_owned_listener(inputs, monkeypatch):
    class Listener:
        closed = False

        def setsockopt(self, *args):
            pass

        def bind(self, address):
            assert address == ("127.0.0.1", 47123)
            raise OSError("occupied")

        def close(self):
            self.closed = True

    listener = Listener()
    monkeypatch.setattr(fixture.socket, "socket", lambda *a: listener)
    trial = prepare(inputs)
    trial.bind_attempt(canonical_json(inputs.attempt))
    for _ in range(2):
        with pytest.raises(ValueError):
            fixture.execute_and_observe(
                trial,
                inputs.request,
                datetime.now(UTC) + timedelta(seconds=30),
                cancel_event=threading.Event(),
                claimed_at=datetime.now(UTC),
                execution_seconds=60,
            )
    assert listener.closed and trial._started
    assert trial._key == b""
    with pytest.raises(ValueError):
        fixture.read_controlled_responses_evidence(
            trial, attempt_bytes=canonical_json(inputs.attempt)
        )


def test_quiescence_needs_actual_group_absence(monkeypatch):
    process = SimpleNamespace(pid=123, poll=lambda: 0)
    monkeypatch.setattr(fixture.os, "killpg", lambda *a: None)
    assert not fixture._quiescent(process)

    def absent(*args):
        raise ProcessLookupError

    monkeypatch.setattr(fixture.os, "killpg", absent)
    assert fixture._quiescent(process)


def test_cleanup_visibility_loss_is_unknown_and_does_not_signal_reaped_group(monkeypatch):
    calls = []

    def denied(pid, sig):
        calls.append(sig)
        raise PermissionError

    monkeypatch.setattr(fixture.os, "killpg", denied)
    assert not fixture._stop(SimpleNamespace(pid=123, poll=lambda: None))
    assert calls == [fixture.signal.SIGTERM]
    calls.clear()
    assert not fixture._stop(SimpleNamespace(pid=123, poll=lambda: 0))
    assert calls == [0]


def test_deadline_rejects_before_listener_creation(inputs):
    trial = prepare(inputs)
    trial.bind_attempt(canonical_json(inputs.attempt))
    with pytest.raises(ValueError):
        fixture.execute_and_observe(
            trial,
            inputs.request,
            datetime.now(UTC) + timedelta(seconds=61),
            cancel_event=threading.Event(),
            claimed_at=datetime.now(UTC),
            execution_seconds=60,
        )
    assert not trial._started


def test_cancellation_before_allocation_consumes_trial_without_starting_child(inputs, monkeypatch):
    trial = prepare(inputs)
    trial.bind_attempt(canonical_json(inputs.attempt))
    cancellation = threading.Event()
    cancellation.set()
    monkeypatch.setattr(
        fixture.socket, "socket", lambda *a: pytest.fail("allocation after cancellation")
    )
    with pytest.raises(ValueError):
        fixture.execute_and_observe(
            trial,
            inputs.request,
            datetime.now(UTC) + timedelta(seconds=10),
            cancel_event=cancellation,
            claimed_at=datetime.now(UTC),
            execution_seconds=60,
        )
    assert trial._started and trial._target is None and trial._executor is None
    assert trial._key == b""


@pytest.mark.parametrize(
    "claim_shift,deadline_shift,seconds",
    [(0, 2, 1), (0, 1, True), (0, 1, 61), (-20, 1, 10), (100, 20, 10), (1, 2, 10)],
)
def test_original_claim_cutoff_is_checked_before_allocation(
    inputs, monkeypatch, claim_shift, deadline_shift, seconds
):
    trial = prepare(inputs)
    trial.bind_attempt(canonical_json(inputs.attempt))
    now = datetime.now(UTC)
    monkeypatch.setattr(
        fixture.socket, "socket", lambda *a: pytest.fail("allocation with invalid cutoff")
    )
    with pytest.raises(ValueError):
        fixture.execute_and_observe(
            trial,
            inputs.request,
            now + timedelta(seconds=deadline_shift),
            claimed_at=now + timedelta(seconds=claim_shift),
            execution_seconds=seconds,
            cancel_event=threading.Event(),
        )
    assert not trial._started


def test_launched_child_is_retained_before_input_context_handoff(inputs, monkeypatch):
    trial = prepare(inputs)
    trial.bind_attempt(canonical_json(inputs.attempt))
    original_temporary = fixture.tempfile.TemporaryFile

    class FailingHandoff:
        def __enter__(self):
            self.stream = original_temporary()
            return self.stream

        def __exit__(self, *args):
            self.stream.close()
            raise OSError("injected input-context close failure")

    class Process:
        pid = 567
        stopped = False

        def poll(self):
            return 0 if self.stopped else None

        def wait(self, timeout):
            self.stopped = True

    class Listener:
        closed = False

        def setsockopt(self, *args):
            pass

        def bind(self, address):
            pass

        def listen(self, backlog):
            pass

        def fileno(self):
            return 800

        def close(self):
            self.closed = True

    process, listener = Process(), Listener()

    def signal_group(pid, sig):
        assert pid == process.pid
        if sig == 0:
            assert process.stopped
            raise ProcessLookupError

    monkeypatch.setattr(fixture.tempfile, "TemporaryFile", FailingHandoff)
    monkeypatch.setattr(fixture.subprocess, "Popen", lambda *a, **k: process)
    monkeypatch.setattr(fixture.socket, "socket", lambda *a: listener)
    monkeypatch.setattr(fixture.os, "killpg", signal_group)
    with pytest.raises(ValueError):
        fixture.execute_and_observe(
            trial,
            inputs.request,
            datetime.now(UTC) + timedelta(seconds=10),
            cancel_event=threading.Event(),
            claimed_at=datetime.now(UTC),
            execution_seconds=60,
        )
    assert trial._target is process
    assert process.stopped and listener.closed
    assert trial._tls_removed and not trial._tls_directory.exists()


def test_interrupted_tls_file_setup_retains_parent_path_and_cleans_exact_files(inputs, monkeypatch):
    trial = prepare(inputs)
    trial.bind_attempt(canonical_json(inputs.attempt))
    original_open = fixture.os.open

    def interrupted_open(path, flags, *args):
        if str(path).endswith("/key") and flags & os.O_CREAT:
            raise OSError("injected key creation failure")
        return original_open(path, flags, *args)

    listener = SimpleNamespace(
        setsockopt=lambda *args: None,
        bind=lambda address: None,
        listen=lambda backlog: None,
        close=lambda: None,
    )
    monkeypatch.setattr(fixture.socket, "socket", lambda *a: listener)
    monkeypatch.setattr(fixture.os, "open", interrupted_open)
    monkeypatch.setattr(
        fixture.subprocess, "Popen", lambda *a, **k: pytest.fail("child before setup completed")
    )
    with pytest.raises(ValueError):
        fixture.execute_and_observe(
            trial,
            inputs.request,
            datetime.now(UTC) + timedelta(seconds=10),
            cancel_event=threading.Event(),
            claimed_at=datetime.now(UTC),
            execution_seconds=60,
        )
    assert trial._tls_directory is not None and trial._tls_removed
    assert not trial._tls_directory.exists()


def test_tls_material_has_parent_owned_protected_directory(inputs):
    trial = prepare(inputs)
    try:
        fixture._prepare_tls_directory(trial)
        directory = trial._tls_directory
        assert directory.stat().st_mode & 0o777 == 0o700
        for name in ("key", "certificate"):
            assert (directory / name).stat().st_mode & 0o777 == 0o600
    finally:
        assert fixture._remove_tls_directory(trial)
    assert not directory.exists()
    assert fixture._remove_tls_directory(trial)


@pytest.mark.parametrize("complete_pipe", [True, False])
def test_parent_requires_executor_quiescence_then_target_eof(inputs, monkeypatch, complete_pipe):
    events, processes = [], {}
    trial = prepare(inputs)
    attempt = canonical_json(inputs.attempt)
    trial.bind_attempt(attempt)

    class Listener:
        closed = False

        def setsockopt(self, *args):
            pass

        def bind(self, address):
            events.append("bind")

        def listen(self, backlog):
            pass

        def fileno(self):
            return -1 if self.closed else 800

        def close(self):
            self.closed = True
            events.append("listener closed")

    listener = Listener()
    monkeypatch.setattr(fixture.socket, "socket", lambda *a: listener)

    class Process:
        def __init__(self, mode, output, stop=None):
            self.pid = 501 if mode == "target" else 502
            self.mode, self.output, self.stop = mode, os.dup(output), stop
            self.returncode = None

        def poll(self):
            if (
                self.mode == "target"
                and self.returncode is None
                and select.select([self.stop], [], [], 0)[0]
            ):
                assert processes["executor"].returncode == 0
                assert os.read(self.stop, 1) == b"s"
                events.append("target stopped after executor")
                if complete_pipe:
                    summary = {
                        "method": "POST",
                        "path": "/v1/responses",
                        "request_sha256": sha(inputs.request),
                        "request_bytes": len(inputs.request),
                        "response_sha256": sha(inputs.response),
                        "response_bytes": len(inputs.response),
                        "http_status": 200,
                    }
                    fixture._emit(
                        self.output,
                        {
                            "request": fixture._b64(inputs.request),
                            "response": fixture._b64(inputs.response),
                        },
                    )
                    fixture._emit(self.output, {"observation": {"requests": [summary]}})
                else:
                    os.write(self.output, b"\x00\x00")
                os.close(self.output)
                os.close(self.stop)
                self.returncode = 0
            return self.returncode

    def spawn(owner, mode, value, output, extra_fds=()):
        if mode == "target":
            process = Process(mode, output, os.dup(extra_fds[1]))
            fixture._emit(process.output, {"ready": True})
        else:
            assert extra_fds == ()
            process = Process(mode, output)
            fixture._emit(
                process.output,
                {
                    "response": fixture._b64(inputs.response),
                    "transcript": fixture._b64(b"original-transcript"),
                },
            )
            os.close(process.output)
            process.returncode = 0
            events.append("executor exited")
        processes[mode] = process
        if mode == "target":
            owner._target = process
        else:
            owner._executor = process

    def group_absent(pid, sig):
        assert processes["target" if pid == 501 else "executor"].returncode == 0
        raise ProcessLookupError

    monkeypatch.setattr(fixture, "_spawn", spawn)
    monkeypatch.setattr(fixture.os, "getpgid", lambda pid: pid)
    monkeypatch.setattr(fixture.os, "killpg", group_absent)
    original_drain = fixture._drain

    def drain(selector, buffers, timeout=0.05):
        # Simulate independently running children at the owner's I/O boundary.
        if "target" in processes:
            processes["target"].poll()
        return original_drain(selector, buffers, timeout)

    monkeypatch.setattr(fixture, "_drain", drain)
    if complete_pipe:
        result = fixture.execute_and_observe(
            trial,
            inputs.request,
            datetime.now(UTC) + timedelta(seconds=10),
            cancel_event=threading.Event(),
            claimed_at=datetime.now(UTC),
            execution_seconds=60,
        )
        evidence, lifecycle = fixture.read_controlled_responses_evidence(
            trial, attempt_bytes=attempt
        )
        assert evidence is result
        assert (
            lifecycle.executor_quiescent
            and lifecycle.target_quiescent
            and lifecycle.observation_eof
        )
        assert fixture.read_controlled_target_bytes(trial, attempt_bytes=attempt) == (
            (inputs.request, inputs.response),
        )
    else:
        with pytest.raises(ValueError):
            fixture.execute_and_observe(
                trial,
                inputs.request,
                datetime.now(UTC) + timedelta(seconds=10),
                cancel_event=threading.Event(),
                claimed_at=datetime.now(UTC),
                execution_seconds=60,
            )
        with pytest.raises(ValueError):
            fixture.read_controlled_responses_evidence(trial, attempt_bytes=attempt)
    assert (
        events.index("executor exited")
        < events.index("target stopped after executor")
        < events.index("listener closed")
    )
    assert listener.closed
