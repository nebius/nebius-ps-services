"""Transport/parser controls with inert sockets, never provider qualification."""

import hashlib
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from ai_support.contracts import canonical_json, strict_json
from ai_support.model_configurations import qualification_probe as probe


def wire():
    return {
        "wire_contract_id": "wire",
        "protocol": "responses",
        "request_schema_artifact_id": "request",
        "request_schema_sha256": "a" * 64,
        "event_schema_artifact_id": "event",
        "event_schema_sha256": "b" * 64,
        "schema_dialect": "json-schema-2020-12",
        "runtime_digest": "c" * 64,
        "provider_revision": "synthetic",
        "supports_stable_request_id": False,
        "supports_remote_cancel": False,
        "evidence_record_id": "evidence",
        "execution_policy_artifact_id": "policy",
        "execution_policy_sha256": "d" * 64,
        "max_request_bytes": 65536,
        "max_response_events": 2,
        "max_response_bytes": 1048576,
        "max_event_bytes": 65536,
        "max_argument_bytes": 65536,
        "max_json_depth": 32,
    }


def inputs():
    claimed_at = datetime.now(UTC)
    request = canonical_json(
        {
            "model": "synthetic",
            "stream": True,
            "input": "Public synthetic qualification.",
            "store": False,
            "background": False,
            "truncation": "disabled",
            "tools": [],
            "max_output_tokens": 10,
        }
    )
    attempt = {
        key: key
        for key in (
            "attempt_id",
            "operation_id",
            "verification_id",
            "reservation_id",
            "request_id",
            "fixture_manifest_id",
            "target_binding_id",
        )
    }
    attempt["request_sha256"] = hashlib.sha256(request).hexdigest()
    return request, {
        "endpoint": "https://127.0.0.1:12991/v1/responses",
        "tls_ca_pem": b"inert-test-ca",
        "deadline": claimed_at + timedelta(seconds=30),
        "claimed_at": claimed_at,
        "execution_seconds": 30,
        "attempt_bytes": canonical_json(attempt),
        "wire_bytes": canonical_json(wire()),
    }


def sse():
    return b"".join(
        b"event: "
        + kind.encode()
        + b"\ndata: "
        + canonical_json({"type": kind, "response": {"id": "r"}})
        + b"\n\n"
        for kind in ("response.created", "response.completed")
    )


class InertSocket:
    def __init__(self, raw):
        self.raw, self.sent, self.closed = raw, [], False

    def settimeout(self, value):
        assert value > 0

    def sendall(self, raw):
        self.sent.append(raw)

    def recv(self, size):
        result, self.raw = self.raw[:size], self.raw[size:]
        return result

    def close(self):
        self.closed = True

    def unwrap(self):
        if self.raw:
            raise OSError("inert extra application data")
        return self


def install_socket(monkeypatch, raw):
    owned = InertSocket(raw)
    calls = []

    def connect(target, *, timeout):
        assert target == ("127.0.0.1", 12991) and timeout > 0
        calls.append(target)
        return owned

    monkeypatch.setattr(probe.socket, "create_connection", connect)
    monkeypatch.setattr(
        probe.ssl,
        "create_default_context",
        lambda **_: SimpleNamespace(wrap_socket=lambda sock, **_: sock),
    )
    return owned, calls


def response(body, status=200, extra=b""):
    return (
        f"HTTP/1.1 {status} Test\r\nContent-Type: text/event-stream\r\nContent-Length: {len(body)}\r\n\r\n".encode()
        + body
        + extra
    )


def test_one_fixed_post_preserves_actual_bytes_and_never_claims_usage(monkeypatch):
    body = sse()
    owned, calls = install_socket(monkeypatch, response(body))
    request, options = inputs()
    result = probe.execute_fixed_probe(request, **options)
    transcript = strict_json(result.transcript_bytes)
    assert len(calls) == len(owned.sent) == 1 and owned.closed
    assert owned.sent[0].endswith(request) and b"POST /v1/responses HTTP/1.1" in owned.sent[0]
    assert b"Authorization" not in owned.sent[0] and b"Cookie" not in owned.sent[0]
    assert result.response_bytes == body and transcript["outcome"] == "completed"
    assert transcript["attempted_sends"] == 1 and transcript["usage"] is None
    assert transcript["response_sha256"] == hashlib.sha256(body).hexdigest()


def test_failed_tls_shutdown_remains_unknown_and_closes_owned_socket(monkeypatch):
    owned, calls = install_socket(monkeypatch, response(sse()))

    def fail_shutdown():
        raise OSError("inert ragged EOF")

    monkeypatch.setattr(owned, "unwrap", fail_shutdown)
    request, options = inputs()
    result = probe.execute_fixed_probe(request, **options)
    record = strict_json(result.transcript_bytes)
    assert record["outcome"] == "unknown" and record["attempted_sends"] == 1
    assert record["failure_code"] == "qualification_transport_failed"
    assert len(calls) == 1 and owned.closed


@pytest.mark.parametrize(
    "raw",
    [
        response(sse(), extra=b"extra"),
        response(sse())[:-3],
        b"HTTP/1.1 200 OK\r\nContent-Length: 1\r\nContent-Length: 1\r\n\r\nx",
        b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n",
    ],
)
def test_uncertain_framing_never_retries_or_silently_drops_bytes(monkeypatch, raw):
    owned, calls = install_socket(monkeypatch, raw)
    request, options = inputs()
    result = probe.execute_fixed_probe(request, **options)
    record = strict_json(result.transcript_bytes)
    assert record["outcome"] == "unknown" and record["attempted_sends"] == 1
    assert record["failure_code"] == "qualification_transport_failed"
    assert len(calls) == len(owned.sent) == 1 and owned.closed


def test_redirect_is_not_followed(monkeypatch):
    owned, calls = install_socket(monkeypatch, response(sse(), 307))
    request, options = inputs()
    record = strict_json(probe.execute_fixed_probe(request, **options).transcript_bytes)
    assert record["http_status"] == 307 and len(calls) == len(owned.sent) == 1


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://127.0.0.1:12991/v1/responses",
        "https://localhost:12991/v1/responses",
        "https://127.0.0.1:12991/v1/responses?redirect=x",
        "https://u:p@127.0.0.1:12991/v1/responses",
        "https://127.0.0.1:12991/other",
        "https://127.0.0.1:12991/v1/responses#fragment",
    ],
)
def test_endpoint_cannot_select_another_route_proxy_or_authority(monkeypatch, endpoint):
    owned, calls = install_socket(monkeypatch, b"")
    request, options = inputs()
    options["endpoint"] = endpoint
    with pytest.raises(ValueError):
        probe.execute_fixed_probe(request, **options)
    assert not calls and not owned.sent


def test_expiry_before_dispatch_has_no_socket_or_send(monkeypatch):
    owned, calls = install_socket(monkeypatch, b"")
    request, options = inputs()
    options["deadline"] = datetime.now(UTC) - timedelta(seconds=1)
    with pytest.raises(ValueError):
        probe.execute_fixed_probe(request, **options)
    assert not calls and not owned.sent


def test_review_window_cannot_be_used_as_execution_deadline(monkeypatch):
    owned, calls = install_socket(monkeypatch, response(sse()))
    request, options = inputs()
    options["deadline"] = datetime.now(UTC) + timedelta(seconds=61)
    with pytest.raises(ValueError):
        probe.execute_fixed_probe(request, **options)
    assert not calls and not owned.sent


@pytest.mark.parametrize("seconds", [True, 0, 61, 30.0])
def test_execution_duration_is_exact_bounded_integer_before_socket(monkeypatch, seconds):
    owned, calls = install_socket(monkeypatch, response(sse()))
    request, options = inputs()
    options["execution_seconds"] = seconds
    with pytest.raises(ValueError):
        probe.execute_fixed_probe(request, **options)
    assert not calls and not owned.sent


def test_short_selected_duration_cannot_inherit_larger_profile_ceiling(monkeypatch):
    owned, calls = install_socket(monkeypatch, response(sse()))
    request, options = inputs()
    options["execution_seconds"] = 1
    with pytest.raises(ValueError):
        probe.execute_fixed_probe(request, **options)
    assert not calls and not owned.sent


def test_future_claim_clock_is_refused_before_socket(monkeypatch):
    owned, calls = install_socket(monkeypatch, response(sse()))
    request, options = inputs()
    options["claimed_at"] = datetime.now(UTC) + timedelta(seconds=1)
    options["deadline"] = options["claimed_at"] + timedelta(seconds=1)
    with pytest.raises(ValueError):
        probe.execute_fixed_probe(request, **options)
    assert not calls and not owned.sent


def test_slow_response_consumes_original_budget_without_retry(monkeypatch):
    owned, calls = install_socket(monkeypatch, response(sse()))
    request, options = inputs()
    ticks = iter([0.0, 0.0, 0.0, 0.0, 31.0])
    monkeypatch.setattr(probe.time, "monotonic", lambda: next(ticks))
    record = strict_json(probe.execute_fixed_probe(request, **options).transcript_bytes)
    assert record["outcome"] == "unknown" and record["attempted_sends"] == 1
    assert record["failure_code"] == "qualification_transport_failed"
    assert len(calls) == len(owned.sent) == 1 and owned.closed


@pytest.mark.parametrize(
    "raw",
    [
        sse()[:-1],
        sse() + b"data: {}\n\n",
        b"data: [DONE]\n\n",
        b'event: response.failed\ndata: {"type":"response.completed"}\n\n',
        b"retry: 1\ndata: {}\n\n",
        sse().replace(b"\n", b"\r\n"),
    ],
)
def test_closed_sse_has_no_ignored_partial_extra_or_mismatched_events(raw):
    with pytest.raises(ValueError):
        probe.response_events(raw, wire())


def test_complete_events_preserve_exact_order_and_content():
    events = probe.response_events(sse(), wire())
    assert tuple(event["type"] for event in events) == ("response.created", "response.completed")


def test_request_respects_selected_wire_depth_before_any_socket(monkeypatch):
    owned, calls = install_socket(monkeypatch, response(sse()))
    request, options = inputs()
    value = strict_json(request)
    value["input"] = [
        {"role": "user", "content": [{"type": "input_text", "text": "Public synthetic."}]}
    ]
    request = canonical_json(value)
    attempt = strict_json(options["attempt_bytes"])
    attempt["request_sha256"] = hashlib.sha256(request).hexdigest()
    options["attempt_bytes"] = canonical_json(attempt)
    selected_wire = wire()
    selected_wire["max_json_depth"] = 2
    options["wire_bytes"] = canonical_json(selected_wire)
    with pytest.raises(ValueError):
        probe.execute_fixed_probe(request, **options)
    assert not calls and not owned.sent
