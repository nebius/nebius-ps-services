"""Disposable local issuer and fixture-only ASGI consumer; never activation proof."""

import asyncio
import http.client
import json
import socket
import ssl
import threading
import time
import uuid
from contextlib import closing
from datetime import UTC, datetime, timedelta

import pytest
import uvicorn
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from ai_support.deployment_control.transport import private_config


@pytest.fixture(autouse=True)
def remove_lifecycle_material(tmp_path):
    """The exact pytest-owned directory contains only this module's test inputs."""
    yield
    for path in tmp_path.iterdir():
        assert path.is_file() or path.is_symlink()
        path.unlink()
    assert not tuple(tmp_path.iterdir())


def protected(path, raw):
    path.write_bytes(raw)
    path.chmod(0o600)
    return path


class Issuer:
    def __init__(self, directory):
        self.directory = directory
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.name = x509.Name(
            [x509.NameAttribute(NameOID.COMMON_NAME, "disposable fixture issuer")]
        )
        self.subject_key_identifier = x509.SubjectKeyIdentifier.from_public_key(
            self.key.public_key()
        )
        now = datetime.now(UTC)
        self.certificate = (
            x509.CertificateBuilder()
            .subject_name(self.name)
            .issuer_name(self.name)
            .public_key(self.key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=1))
            .not_valid_after(now + timedelta(days=2))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(self.subject_key_identifier, critical=False)
            .add_extension(
                x509.KeyUsage(False, False, False, False, False, True, True, False, False),
                critical=True,
            )
            .sign(self.key, hashes.SHA256())
        )
        self.path = protected(
            directory / (uuid.uuid4().hex + ".pem"),
            self.certificate.public_bytes(serialization.Encoding.PEM),
        )

    def issue(self, *, server=False, ca=False, expired=False, wrong_purpose=False):
        key = ec.generate_private_key(ec.SECP256R1())
        now = datetime.now(UTC)
        purpose = (
            ExtendedKeyUsageOID.SERVER_AUTH
            if server or wrong_purpose
            else ExtendedKeyUsageOID.CLIENT_AUTH
        )
        certificate = (
            x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")]))
            .issuer_name(self.name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=-0.01 if expired else 1))
            .add_extension(
                x509.BasicConstraints(ca=ca, path_length=0 if ca else None), critical=True
            )
            .add_extension(
                x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False
            )
            .add_extension(
                x509.AuthorityKeyIdentifier.from_issuer_subject_key_identifier(
                    self.subject_key_identifier
                ),
                critical=False,
            )
            .add_extension(
                x509.KeyUsage(True, False, False, False, False, ca, ca, False, False), critical=True
            )
            .add_extension(x509.ExtendedKeyUsage([purpose]), critical=False)
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False)
            .sign(self.key, hashes.SHA256())
        )
        stem = uuid.uuid4().hex
        pem = certificate.public_bytes(serialization.Encoding.PEM)
        certfile = protected(self.directory / (stem + ".pem"), pem)
        keyfile = protected(
            self.directory / (stem + ".key"),
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            ),
        )
        return certfile, keyfile, pem, certificate.public_bytes(serialization.Encoding.DER)


class Listener:
    """Fixture ASGI consumer owns no public/internal product routes."""

    def __init__(self, issuer, boundary):
        certificate, key, _, _ = issuer.issue(server=True)
        self.issuer = issuer
        self.boundary = boundary
        self.port = None
        self.server = None
        self.thread = None
        self.socket = None
        self.callback = lambda connection, registration: registration
        self.seen = []

        async def app(scope, receive, send):
            self.seen.append(scope)
            try:
                result = await asyncio.to_thread(self.boundary.run, scope, self.callback)
                status, body = 200, json.dumps(result).encode()
            except ValueError:
                status, body = 403, b"denied"
            await send(
                {
                    "type": "http.response.start",
                    "status": status,
                    "headers": [(b"content-length", str(len(body)).encode())],
                }
            )
            await send({"type": "http.response.body", "body": body})

        self.config = private_config(
            app,
            host="127.0.0.1",
            port=0,
            certificate_file=certificate,
            key_file=key,
            ca_file=issuer.path,
        )

    def __enter__(self):
        self.socket = socket.socket()
        self.socket.bind(("127.0.0.1", 0))
        self.socket.listen(16)
        self.port = self.socket.getsockname()[1]
        self.server = uvicorn.Server(self.config)
        self.thread = threading.Thread(
            target=self.server.run, kwargs={"sockets": [self.socket]}, daemon=True
        )
        self.thread.start()
        deadline = time.monotonic() + 5
        while not self.server.started:
            if time.monotonic() >= deadline or not self.thread.is_alive():
                self.__exit__(None, None, None)
                raise RuntimeError("Lifecycle fixture listener did not start")
            time.sleep(0.01)
        return self

    def __exit__(self, *args):
        if self.server:
            self.server.should_exit = True
        if self.thread:
            self.thread.join(12)
            assert not self.thread.is_alive()
        if self.socket:
            self.socket.close()

    def client(self, certificate=None):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_verify_locations(self.issuer.path)
        if certificate:
            context.load_cert_chain(certificate[0], certificate[1])
        return closing(
            http.client.HTTPSConnection("localhost", self.port, timeout=6, context=context)
        )


def request(client, headers=None):
    client.request("POST", "/fixture-component", body=b"", headers=headers or {})
    response = client.getresponse()
    return response.status, response.read()
