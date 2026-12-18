"""Real loopback TLS transport mechanics; fixtures grant no provider authority."""

import asyncio
import ipaddress
import json
import os
import secrets
import socket
import ssl
import threading
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from tests.unit.test_github_connection_transport import Inputs, check, denial

from ai_support.credential_connections.github_custody import _GitHubCustody
from ai_support.credential_connections.github_records import GitHubPreparationError
from ai_support.login_credentials import KubernetesCredentialResolver, KubernetesRuntime

pytestmark = pytest.mark.local_network


def protected(path, value):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as stream:
        stream.write(value)


def evidence(value):
    path = os.environ.get("AEP_GITHUB_COMPONENT_EVIDENCE")
    if path:
        with open(path, "a", encoding="utf-8") as stream:
            stream.write(json.dumps(value, sort_keys=True) + "\n")


class Fixture:
    def __repr__(self):
        return "<LoopbackGitHubFixture redacted>"


@pytest.fixture
def local(tmp_path, monkeypatch):
    fixture = Fixture()
    fixture.entered, fixture.release = threading.Event(), threading.Event()
    fixture.block = None
    fixture.failures = []
    fixture.sni = []
    fixture.trust_github = True
    fixture.cleanup_unknown = False
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Local component fixture")])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(hours=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .add_extension(
            x509.SubjectAlternativeName(
                [x509.DNSName("api.github.com"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
            ),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    ca, private, token_path = (
        tmp_path / "ca.pem",
        tmp_path / "server.pem",
        tmp_path / "service-token",
    )
    protected(ca, cert.public_bytes(serialization.Encoding.PEM))
    protected(
        private,
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ),
    )
    service_token = secrets.token_urlsafe(48)
    protected(token_path, service_token.encode())

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def do_GET(self):
            self.exchange()

        def do_POST(self):
            self.exchange()

        def do_DELETE(self):
            self.exchange()

        def exchange(self):
            try:
                length = int(self.headers.get("Content-Length", "0"))
                check(0 <= length <= 196608)
                host = self.headers.get("Host")
                check(host in {"api.github.com", f"127.0.0.1:{self.server.server_port}"})
                request = httpx.Request(
                    self.command,
                    "https://" + host + self.path,
                    headers=dict(self.headers),
                    content=self.rfile.read(length),
                )
                provider = fixture.inputs.provider
                provider.calls.append((request.method, request.url.host, request.url.path))
                response = (
                    provider.github(request) if host == "api.github.com" else provider.kube(request)
                )
                if fixture.block == (self.command, request.url.path):
                    fixture.entered.set()
                    check(fixture.release.wait(5), "fixture_barrier_expired")
                self.send_response(response.status_code)
                for name, value in response.headers.items():
                    if name.lower() not in {"connection", "transfer-encoding"}:
                        self.send_header(name, value)
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(response.content)
            except httpx.ReadError:
                # Deliberately ambiguous fixture response after the provider
                # processed creation or mint; no substitute product retry.
                self.close_connection = True
            except (BrokenPipeError, ConnectionResetError, ssl.SSLError):
                self.close_connection = True
            except Exception:
                fixture.failures.append("controlled_handler_failure")
                self.close_connection = True

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = False
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(ca, private)
    context.set_servername_callback(lambda sock, name, ctx: fixture.sni.append(name))
    server.socket = context.wrap_socket(server.socket, server_side=True)
    port = server.server_port
    config = KubernetesRuntime(
        api_origin=f"https://127.0.0.1:{port}",
        namespace="fixture-namespace",
        ca_file=ca,
        token_file=token_path,
    )
    fixture.inputs = Inputs(config, service_token)
    original_dns, original_context = socket.getaddrinfo, ssl.create_default_context
    original_connect = socket.socket.connect

    def local_dns(host, requested_port, *args, **kwargs):
        if host in {"api.github.com", b"api.github.com"}:
            check(requested_port in {443, "443"})
            return original_dns("127.0.0.1", port, *args, **kwargs)
        check(host in {"127.0.0.1", b"127.0.0.1", "::1", b"::1"}, "nonlocal_dns_refused")
        return original_dns(host, requested_port, *args, **kwargs)

    def local_trust(*args, **kwargs):
        value = original_context(*args, **kwargs)
        if fixture.trust_github:
            value.load_verify_locations(cafile=ca)
        check(value.check_hostname and value.verify_mode == ssl.CERT_REQUIRED)
        return value

    def local_connect(sock, address):
        # AnyIO preserves the requested port after resolving the address. Route
        # that one fixed 443 endpoint at the fixture socket boundary, retaining
        # the product URL, TLS hostname, certificate checks and HTTP Host.
        if address[:2] == ("127.0.0.1", 443):
            address = ("127.0.0.1", port)
        return original_connect(sock, address)

    monkeypatch.setattr(socket, "getaddrinfo", local_dns)
    monkeypatch.setattr(ssl, "create_default_context", local_trust)
    monkeypatch.setattr(socket.socket, "connect", local_connect)
    thread = threading.Thread(
        target=server.serve_forever,
        kwargs={"poll_interval": 0.01},
        name="github-component-loopback",
    )
    thread.start()
    evidence(
        {
            "event": "fixture_started",
            "pid": os.getpid(),
            "port": port,
            "thread": thread.ident,
            "tls_verification": True,
        }
    )
    try:
        yield fixture
    finally:
        fixture.release.set()
        server.shutdown()
        server.server_close()
        thread.join(3)
        check(not thread.is_alive())
        with socket.socket() as probe:
            probe.settimeout(0.2)
            absent = probe.connect_ex(("127.0.0.1", port)) != 0
        check(absent and not fixture.failures)
        secret_absent = fixture.inputs.provider.secret is None
        fixture.inputs.pem = fixture.inputs.key = None
        fixture.inputs.provider.key = fixture.inputs.provider.token = (
            fixture.inputs.provider.service_token
        ) = None
        fixture.inputs.provider.secret = None
        for path in (ca, private, token_path):
            path.unlink()
        check(secret_absent)
        evidence(
            {
                "event": "fixture_absent",
                "pid": os.getpid(),
                "port": port,
                "thread_absent": not thread.is_alive(),
                "listener_absent": absent,
                "secret_absent": True,
                "protected_files_absent": all(not p.exists() for p in (ca, private, token_path)),
                "handler_errors": len(fixture.failures),
                "expected_product_cleanup_unknown": fixture.cleanup_unknown,
                "calls": fixture.inputs.provider.calls,
                "sni": fixture.sni,
            }
        )


def owner(local):
    resolver = KubernetesCredentialResolver(local.inputs.config)
    now = datetime.now(UTC)
    custody = _GitHubCustody(
        resolver,
        native_deadline=now + timedelta(seconds=30),
        credential_valid_until=now + timedelta(seconds=60),
    )
    return resolver, custody


@pytest.mark.parametrize(
    "fault", [None, "post-unknown", "token-unknown", "denial-403", "repository-list-extra"]
)
def test_real_tls_fixed_route_and_uid_cleanup(local, fault):
    async def run():
        resolver, custody = owner(local)
        inputs = local.inputs
        inputs.provider.fault = fault
        try:
            if fault == "post-unknown":
                with pytest.raises(GitHubPreparationError):
                    await custody.stage(inputs.scope, inputs.intent, inputs.pem)
            else:
                await custody.stage(inputs.scope, inputs.intent, inputs.pem)
                if fault:
                    with pytest.raises(GitHubPreparationError):
                        await custody.verify(denial(inputs))
                else:
                    result = await custody.verify(denial(inputs))
                    check(result.payload_bytes == inputs.payload)
                    check(any(hostname == "api.github.com" for hostname in local.sni))
                    check(inputs.provider.mints == 1)
        finally:
            await custody.close()
            await resolver.close()
        check(inputs.provider.creations == inputs.provider.deletions == 1)
        check(inputs.provider.mints <= 1 and inputs.provider.secret is None)
        check(resolver._client.is_closed and custody._cleanup.done() and not custody._active)

    asyncio.run(run())


def test_real_tls_untrusted_github_certificate_refuses_before_http(local):
    async def run():
        resolver, custody = owner(local)
        inputs = local.inputs
        try:
            await custody.stage(inputs.scope, inputs.intent, inputs.pem)
            local.trust_github = False
            with pytest.raises(GitHubPreparationError):
                await custody.verify(denial(inputs))
            check(any(hostname == "api.github.com" for hostname in local.sni))
            check(not any(host == "api.github.com" for _, host, _ in inputs.provider.calls))
            check(inputs.provider.mints == 0 and inputs.provider.secret is None)
        finally:
            await custody.close()
            await resolver.close()

    asyncio.run(run())


@pytest.mark.parametrize("boundary", ["created", "minted", "blob"])
def test_real_tls_cancel_after_effect_joins_cleanup(local, boundary):
    async def run():
        resolver, custody = owner(local)
        inputs = local.inputs
        try:
            if boundary == "created":
                local.block = ("POST", "/api/v1/namespaces/fixture-namespace/secrets")
                task = asyncio.create_task(custody.stage(inputs.scope, inputs.intent, inputs.pem))
            else:
                await custody.stage(inputs.scope, inputs.intent, inputs.pem)
                local.block = (
                    ("POST", "/app/installations/202/access_tokens")
                    if boundary == "minted"
                    else (
                        "GET",
                        "/repos/fixture-owner/allowed/git/blobs/"
                        + inputs.scope_value["object"]["blob_sha1"],
                    )
                )
                task = asyncio.create_task(custody.verify(denial(inputs)))
            check(await asyncio.to_thread(local.entered.wait, 3), "request_barrier_not_reached")
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(task, 3)
            check(inputs.provider.secret is None and inputs.provider.deletions == 1)
            check(custody._cleanup.done() and not custody._active)
        finally:
            local.release.set()
            await custody.close()
            await resolver.close()

    asyncio.run(run())


def test_real_tls_cancelled_creation_preserves_rejected_cleanup(local):
    """Cancellation survives rejection; fixture teardown is not cleanup proof."""

    async def run():
        resolver, custody = owner(local)
        inputs = local.inputs
        inputs.provider.fault = "cleanup-rejected"
        local.block = ("POST", "/api/v1/namespaces/fixture-namespace/secrets")
        task = asyncio.create_task(custody.stage(inputs.scope, inputs.intent, inputs.pem))
        try:
            check(await asyncio.to_thread(local.entered.wait, 3))
            task.cancel("original-cancellation")
            with pytest.raises(asyncio.CancelledError) as cancelled:
                await asyncio.wait_for(task, 3)
            check(cancelled.value.args == ("original-cancellation",))
            check(custody._cleanup.done() and custody._cleanup.exception() is not None)
            with pytest.raises(GitHubPreparationError, match="github_cleanup_unknown"):
                await custody.close()
            check(inputs.provider.creations == inputs.provider.deletions == 1)
            check(inputs.provider.secret is not None and not custody._active)
        finally:
            local.release.set()
            with suppress(GitHubPreparationError):
                await custody.close()
            await resolver.close()
            # The product correctly reports uncertainty. Only the isolated
            # fixture owner removes this simulated object after that assertion.
            local.cleanup_unknown = True
            inputs.provider.secret = None

    asyncio.run(run())
