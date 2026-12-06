"""Closed one-call handoff and byte boundaries; no provider or real peer claim."""

import asyncio
import json
import ssl

import httpx
import pytest
from tests.fixtures.lifecycle_identity import Issuer

from ai_support.contracts import canonical_json
from ai_support.model_configurations import qualification_relay as relay


def selector():
    return {"tenant_id": "tenant", "application_project_id": "project", "operation_id": "op"}


def operation(**changes):
    return canonical_json(
        {
            **selector(),
            "configuration_id": "model",
            "revision": 2,
            "candidate_digest": "a" * 64,
            "kind": "probe",
            "state": "accepted",
            "blocking_codes": [],
            "created_at": "2026-12-04T00:00:00Z",
            **changes,
        }
    )


@pytest.mark.parametrize("identity", ["tenant", "日本語/tenant:1", "x" * 512])
def test_selector_preserves_exact_scope(identity):
    value = {**selector(), "tenant_id": identity}
    assert relay.decode_selector(relay.encode_selector(**value)) == value


@pytest.mark.parametrize(
    "raw",
    [
        b"{}",
        b"[]",
        b'{"tenant_id":"x","tenant_id":"y"}',
        b" " * 8193,
        canonical_json({**selector(), "success": True}),
        canonical_json({**selector(), "target_url": "https://example.invalid"}),
        canonical_json({**selector(), "operation_id": None}),
        canonical_json({**selector(), "operation_id": True}),
        canonical_json({**selector(), "tenant_id": ""}),
        canonical_json({**selector(), "tenant_id": "x" * 513}),
        canonical_json({**selector(), "tenant_id": "x\n"}),
        json.dumps({**selector(), "tenant_id": "\ud800"}).encode(),
    ],
)
def test_selector_rejects_unknown_or_malformed_inputs(raw):
    with pytest.raises(
        relay.QualificationRelayError, match="^Model qualification handoff unavailable$"
    ):
        relay.decode_selector(raw)


@pytest.mark.parametrize(
    "changes",
    [
        {"tenant_id": "other"},
        {"application_project_id": "other"},
        {"operation_id": "other"},
        {"kind": "activate"},
        {"qualification": "fabricated"},
        {"revision": True},
        {"state": "qualified"},
    ],
)
def test_response_is_correlated_metadata_only(changes):
    with pytest.raises(relay.QualificationRelayError):
        relay.validate_operation(operation(**changes), selector())


@pytest.mark.parametrize(
    "state", ["accepted", "running", "succeeded", "failed", "reconciliation_required"]
)
def test_operation_metadata_preserves_owner_state_without_new_authority(state):
    raw = operation(state=state)
    assert relay.validate_operation(raw, selector()) is raw


@pytest.mark.parametrize("raw", [b" " * 65537, operation() + b" ", b"{}", "text"])
def test_response_bytes_and_canonical_form_are_bounded(raw):
    with pytest.raises(relay.QualificationRelayError):
        relay.validate_operation(raw, selector())


@pytest.mark.parametrize(
    "origin",
    [
        "http://example.invalid",
        "https://user:pass@example.invalid",
        "https://example.invalid/",
        "https://example.invalid/path",
        "https://example.invalid?",
        "https://example.invalid#",
        "https://example.invalid\\other",
        "https://example.invalid\n",
        "https://é.invalid",
        "https://example.invalid:0",
        "https://example.invalid:65536",
        "https://",
    ],
)
def test_origin_rejects_ambiguous_or_non_tls_targets(origin, monkeypatch):
    monkeypatch.setattr(relay, "_tls", lambda *_: pytest.fail("invalid origin read credentials"))
    with pytest.raises(relay.QualificationRelayError):
        relay.QualificationRelay(origin=origin, certificate_file=None, key_file=None, ca_file=None)


@pytest.fixture
def material(tmp_path):
    issuer = Issuer(tmp_path)
    certificate, key, *_ = issuer.issue()
    yield {"certificate_file": certificate, "key_file": key, "ca_file": issuer.path}
    for path in tmp_path.iterdir():
        assert path.is_file()
        path.unlink()


def test_real_ssl_context_uses_only_explicit_trust_and_safe_repr(material, monkeypatch):
    monkeypatch.setenv("SSL_CERT_FILE", "/absent/ambient-ca")
    monkeypatch.setenv("SSLKEYLOGFILE", "/absent/keylog")
    client = relay.QualificationRelay(origin="https://control.invalid", **material)
    assert client._context.verify_mode == ssl.CERT_REQUIRED
    assert client._context.check_hostname
    assert client._context.minimum_version == ssl.TLSVersion.TLSv1_2
    assert client._context.cert_store_stats()["x509_ca"] == 1
    assert client._context.keylog_filename is None
    assert repr(client) == "<QualificationRelay private transport>"


def test_failed_key_loading_removes_exact_private_copies(material, monkeypatch):
    original = relay.tempfile.TemporaryDirectory
    created = []

    def record(*args, **kwargs):
        directory = original(*args, **kwargs)
        created.append(directory.name)
        return directory

    monkeypatch.setattr(relay.tempfile, "TemporaryDirectory", record)
    material["key_file"].write_bytes(b"malformed synthetic key")
    with pytest.raises(relay.QualificationRelayError):
        relay.QualificationRelay(origin="https://control.invalid", **material)
    assert len(created) == 1
    assert not relay.Path(created[0]).exists()


@pytest.mark.parametrize("name", ["certificate_file", "key_file", "ca_file"])
def test_unprotected_or_symlink_identity_is_refused(material, name, tmp_path):
    path = material[name]
    path.chmod(0o644)
    with pytest.raises(relay.QualificationRelayError):
        relay.QualificationRelay(origin="https://control.invalid", **material)
    path.chmod(0o600)
    link = tmp_path / "link"
    link.symlink_to(path)
    with pytest.raises(relay.QualificationRelayError):
        relay.QualificationRelay(origin="https://control.invalid", **{**material, name: link})
    link.unlink()


class Stream(httpx.AsyncByteStream):
    def __init__(self, chunks):
        self.chunks, self.closed = chunks, False

    async def __aiter__(self):
        for chunk in self.chunks:
            yield chunk

    async def aclose(self):
        self.closed = True


def network(monkeypatch, handler):
    seen, transports = [], []

    class Transport(httpx.MockTransport):
        closed = False

        async def aclose(self):
            self.closed = True
            await super().aclose()

    async def observe(request):
        seen.append(request)
        return await handler(request)

    def construct(**kwargs):
        assert kwargs == {"verify": "unit-context", "trust_env": False, "retries": 0}
        transport = Transport(observe)
        transports.append(transport)
        return transport

    monkeypatch.setattr(relay, "_tls", lambda *_: "unit-context")
    monkeypatch.setattr(httpx, "AsyncHTTPTransport", construct)
    monkeypatch.setenv("HTTPS_PROXY", "http://ambient.invalid")
    client = relay.QualificationRelay(
        origin="https://control.invalid", certificate_file=None, key_file=None, ca_file=None
    )
    return client, seen, transports


def test_one_fixed_post_exact_scope_and_same_operation_redelivery(monkeypatch):
    streams = []

    async def handler(request):
        stream = Stream([operation()])
        streams.append(stream)
        return httpx.Response(200, headers={"Content-Type": "application/json"}, stream=stream)

    client, seen, transports = network(monkeypatch, handler)
    for _ in range(2):
        assert asyncio.run(client.execute(**selector())) == operation()
    assert len(seen) == len(transports) == 2
    assert all(str(x.url) == "https://control.invalid" + relay.EXECUTE_PATH for x in seen)
    assert all(x.method == "POST" and x.content == canonical_json(selector()) for x in seen)
    assert all(
        x.headers["Accept-Encoding"] == "identity" and "Authorization" not in x.headers
        for x in seen
    )
    assert all(x.closed for x in streams + transports)


@pytest.mark.parametrize(
    "case", ["redirect", "denied", "encoding", "length", "excess", "short", "mismatch", "failure"]
)
def test_no_retry_or_redirect_on_transport_or_response_failure(monkeypatch, case):
    stream = Stream([operation()])

    async def handler(request):
        if case == "failure":
            raise httpx.ConnectError("private diagnostic sentinel")
        headers = {"Content-Type": "application/json"}
        status = 200
        if case == "redirect":
            status, headers["Location"] = 307, "https://other.invalid"
        if case == "denied":
            status = 403
        if case == "encoding":
            headers["Content-Encoding"] = "gzip"
        if case == "length":
            headers["Content-Length"] = "65537"
        if case == "short":
            headers["Content-Length"] = str(len(operation()) + 1)
        if case == "excess":
            stream.chunks = [b"x" * 65537]
        if case == "mismatch":
            stream.chunks = [operation(operation_id="other")]
        return httpx.Response(status, headers=headers, stream=stream)

    client, seen, transports = network(monkeypatch, handler)
    with pytest.raises(relay.QualificationRelayError) as error:
        asyncio.run(client.execute(**selector()))
    assert str(error.value) == "Model qualification handoff unavailable"
    assert len(seen) == 1 and all(x.closed for x in transports)
    if case != "failure":
        assert stream.closed


@pytest.mark.parametrize("cancel", [False, True])
def test_timeout_or_cancellation_closes_client_without_resend(monkeypatch, cancel):
    entered = asyncio.Event()

    async def handler(request):
        entered.set()
        await asyncio.Future()

    client, seen, transports = network(monkeypatch, handler)
    monkeypatch.setattr(relay, "REQUEST_SECONDS", 0.01)

    async def exercise():
        task = asyncio.create_task(client.execute(**selector()))
        await entered.wait()
        if cancel:
            task.cancel()
        with pytest.raises(asyncio.CancelledError if cancel else relay.QualificationRelayError):
            await task

    asyncio.run(exercise())
    assert len(seen) == 1 and all(x.closed for x in transports)
