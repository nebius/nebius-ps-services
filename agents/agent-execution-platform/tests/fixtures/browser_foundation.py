"""Owned HTTPS browser fixture; setup seeds identity only, never product sessions."""

from __future__ import annotations

import base64
import hashlib
import importlib
import ipaddress
import json
import os
import re
import secrets
import shutil
import signal
import socket
import ssl
import stat
import subprocess
import sys
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath
from urllib.parse import urlencode, urlsplit

if __package__ in (None, ""):
    # Fixed fixture helper root only. Installed product binding still verifies
    # its own products before imports; this is never an installed source fallback.
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import httpx
from starlette.responses import Response
from tests.fixtures import foundation
from tests.fixtures.browser_oidc import BrowserOIDC

from ai_support.contracts import strict_json


class FrozenFrontend:
    """Read verified regular files through no-follow descriptors, then serve bytes."""

    def __init__(self, root, manifest):
        self.root = Path(root).absolute()
        if self.root.resolve(strict=True) != self.root or not self.root.is_dir():
            raise ValueError("frontend_root")
        manifest_path = Path(manifest)
        if manifest_path.is_symlink():
            raise ValueError("frontend_manifest")
        raw = manifest_path.read_bytes()
        records = strict_json(raw, max_bytes=1048576)
        if type(records) is not dict or not records or "index.html" not in records:
            raise ValueError("frontend_manifest")
        self.digest = hashlib.sha256(raw).hexdigest()
        self.files = {}
        for name, record in records.items():
            parts = PurePosixPath(name)
            if (
                not isinstance(name, str)
                or name != str(parts)
                or parts.is_absolute()
                or any(p in {".", ".."} for p in parts.parts)
                or "\\" in name
                or type(record) is not dict
                or set(record) != {"bytes", "mode", "sha256"}
                or type(record["bytes"]) is not int
                or not 0 < record["bytes"] <= 16777216
                or type(record["mode"]) is not int
                or not re.fullmatch("[a-f0-9]{64}", record["sha256"])
            ):
                raise ValueError("frontend_manifest")
            fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                for part in parts.parts[:-1]:
                    child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                    os.close(fd)
                    fd = child
                leaf = os.open(parts.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
                with os.fdopen(leaf, "rb") as stream:
                    before = os.fstat(stream.fileno())
                    if not stat.S_ISREG(before.st_mode):
                        raise ValueError("frontend_file_kind")
                    data = stream.read(record["bytes"] + 1)
                    after = os.fstat(stream.fileno())
                if (
                    not stat.S_ISREG(before.st_mode)
                    or stat.S_IMODE(before.st_mode) != record["mode"]
                    or len(data) != record["bytes"]
                    or hashlib.sha256(data).hexdigest() != record["sha256"]
                    or (
                        before.st_dev,
                        before.st_ino,
                        before.st_size,
                        before.st_mtime_ns,
                        before.st_ctime_ns,
                    )
                    != (
                        after.st_dev,
                        after.st_ino,
                        after.st_size,
                        after.st_mtime_ns,
                        after.st_ctime_ns,
                    )
                ):
                    raise ValueError("frontend_bytes")
                self.files["/" + name] = data
            finally:
                os.close(fd)
        actual = set()
        for path in self.root.rglob("*"):
            if path.is_symlink():
                raise ValueError("frontend_symlink")
            if path.is_file():
                actual.add(path.relative_to(self.root).as_posix())
        if actual != set(records):
            raise ValueError("frontend_file_set")


_SPA = re.compile(
    r"/(?:execution|support|t/[A-Za-z0-9_-]+/(?:settings/(?:members|roles|foundation|identity-providers)"
    r"|p/[A-Za-z0-9_-]+/(?:settings/(?:access|lifecycle)|execution(?:/agents/[A-Za-z0-9_-]+(?:/tool-setup)?)?"
    r"|support(?:/cases/[A-Za-z0-9_-]+)?)))?"
)


class BrowserDispatcher:
    """Exact host/path split; product lifespan and request scopes remain unchanged."""

    def __init__(self, app, issuer, frontend, transport):
        self.app, self.issuer, self.frontend, self.transport = app, issuer, frontend, transport
        self.application_host = urlsplit(issuer.callback).netloc.encode()
        self.issuer_host = urlsplit(issuer.issuer).netloc.encode()
        self._lifespan_started = False

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            if self._lifespan_started:
                raise RuntimeError("fixture_duplicate_lifespan")
            self._lifespan_started = True
            try:
                await self.app(scope, receive, send)
            finally:
                try:
                    await self.transport.aclose()
                finally:
                    self.issuer.close()
            return
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        hosts = [v for k, v in scope.get("headers", []) if k.lower() == b"host"]
        path, method = scope.get("path", ""), scope.get("method")
        if (
            scope["type"] != "http"
            or scope.get("scheme") != "https"
            or len(hosts) != 1
            or len(scope.get("query_string", b"")) > 4096
            or sum(len(k) + len(v) for k, v in scope.get("headers", [])) > 16384
        ):
            response = Response(status_code=400)
        elif hosts[0] == self.application_host and (
            path.startswith("/auth/") or path.startswith("/v1/")
        ):
            await self.app(scope, receive, send)
            return
        elif (
            hosts[0] == self.issuer_host
            and path == "/__fixture_oidc/authorize"
            and method == "GET"
            and scope.get("raw_path", path.encode()) == b"/__fixture_oidc/authorize"
        ):
            await self.issuer(scope, receive, send)
            return
        elif hosts[0] == self.application_host and method in {"GET", "HEAD"}:
            raw = scope.get("raw_path", path.encode())
            if b"%" in raw or "\\" in path or any(p in {".", ".."} for p in path.split("/")):
                response = Response(status_code=404)
            else:
                selected = "/index.html" if _SPA.fullmatch(path) else path
                data = self.frontend.files.get(selected)
                if data is None:
                    response = Response(status_code=404)
                else:
                    kind = {".html": "text/html", ".js": "text/javascript", ".css": "text/css"}.get(
                        Path(selected).suffix, "application/octet-stream"
                    )
                    response = Response(
                        data if method == "GET" else b"",
                        media_type=kind,
                        headers={"Content-Length": str(len(data))},
                    )
        else:
            response = Response(status_code=404)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        await response(scope, receive, send)


class BrowserFoundation:
    """Caller owns DB/uploads; this owner holds only its HTTPS/custody resources."""

    def __init__(
        self, database, *, frontend_root, frontend_manifest, workspace_upload_settings=None
    ):
        self._frontend = FrozenFrontend(frontend_root, frontend_manifest)
        allowed = {
            "workspace_upload_profile",
            "workspace_object_store",
            "workspace_scanner",
            "workspace_storage_quota_bytes",
        }
        if workspace_upload_settings is not None and (
            type(workspace_upload_settings) is not dict or set(workspace_upload_settings) != allowed
        ):
            raise ValueError("fixture_upload_settings")
        self.workspace_upload_settings = dict(workspace_upload_settings or {})
        self.database = database
        self.frontend_root, self.frontend_manifest = (
            str(self._frontend.root),
            str(Path(frontend_manifest).absolute()),
        )
        self.server = self.listener = self.client = self.custody = None
        self._ready = self._closed = False
        self._start_attempted = False
        self._cleanup = None
        self.trial_id = "browser-" + uuid.uuid4().hex
        self.directory = database.directory / self.trial_id
        self.directory.mkdir(mode=0o700)
        s = self.directory.stat()
        self._directory_pin = s.st_dev, s.st_ino
        self.tenant, self.other_tenant = ("tenant-" + uuid.uuid4().hex for _ in range(2))
        self.slug = "fixture-" + uuid.uuid4().hex[:12]
        self.provider, self.person, self.subject, self.group = (
            prefix + uuid.uuid4().hex for prefix in ("issuer-", "person-", "subject-", "group-")
        )

    def observe_preconditions(self):
        with self.database.observation_session() as observe:
            return {
                name: observe(
                    "SELECT count(*) FROM aep." + name + " WHERE tenant_id=%s", (self.tenant,)
                )[0][0]
                for name in (
                    "sessions",
                    "oidc_transactions",
                    "access_projects",
                    "project_provisioning_receipts",
                    "idempotency_requests",
                )
            }

    def _observe_custody(self, phase, **details):
        observer = getattr(self.database, "observe_custody", None)
        if observer is not None:
            observer(phase, fixture_kind="browser", **details)

    def observe_login(self):
        counts = self.observe_preconditions()
        with self.database.observation_session() as observe:
            rows = observe(
                "SELECT count(*) FROM aep.sessions WHERE tenant_id=%s AND principal_id=%s",
                (self.tenant, self.person),
            )[0][0]
        return {**counts, "fixed_principal_sessions": rows}

    def public_descriptor(self):
        if not self._ready or self._closed:
            raise RuntimeError("fixture_not_ready")
        return {
            "trial_id": self.trial_id,
            "application_origin": self.origin,
            "browser_login_url": self.origin
            + "/auth/login?"
            + urlencode({"tenant": self.slug, "connection_id": self.provider}),
            "tenant_id": self.tenant,
            "provider_id": self.provider,
            "frontend_digest": self._frontend.digest,
        }

    def start(self):
        if self._closed or self._ready or self._start_attempted:
            raise RuntimeError("fixture_start_state")
        self._start_attempted = True
        try:
            return self._start()
        except BaseException as original:
            try:
                self.close()
            except BaseException as cleanup:
                raise BaseExceptionGroup(
                    "Browser fixture startup and cleanup failed", [original, cleanup]
                ) from None
            raise

    def __enter__(self):
        return self.start()

    def _start(self):
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import NameOID

        foundation.configure_product_imports()
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        now = datetime.now(UTC)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "AEP browser fixture")])
        certificate = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=1))
            .not_valid_after(now + timedelta(hours=2))
            .add_extension(
                x509.SubjectAlternativeName(
                    [x509.IPAddress(ipaddress.ip_address("127.0.0.1")), x509.DNSName("localhost")]
                ),
                critical=False,
            )
            .sign(key, hashes.SHA256())
        )
        foundation.protected_file(
            self.directory / "tls.pem", certificate.public_bytes(serialization.Encoding.PEM)
        )
        foundation.protected_file(
            self.directory / "tls-key.pem",
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            ),
        )
        credential = secrets.token_urlsafe(32)
        foundation.protected_file(self.directory / "issuer-client-secret", credential.encode())
        self.custody = foundation.FixtureSecretCustody(
            self.directory / "custody",
            ca_file=self.directory / "tls.pem",
            cert_file=self.directory / "tls.pem",
            key_file=self.directory / "tls-key.pem",
        )
        credential_location = self.custody.add_secret("client", credential)
        self.custody.start()
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.listener.bind(("127.0.0.1", 0))
        self.origin = "https://127.0.0.1:" + str(self.listener.getsockname()[1])
        self.listener.listen(32)
        self.listener.set_inheritable(True)
        oidc = BrowserOIDC(self.origin, self.provider, self.subject, key, credential)
        self.issuer = oidc.issuer
        profile = oidc.profile
        self._seed(profile, credential_location, now)
        oidc.close()
        if any(self.observe_preconditions().values()):
            raise RuntimeError("fixture_nonempty_preconditions")
        config = {
            "settings": {
                "deployment_id": "browser-fixture",
                "public_origin": self.origin,
                "contracts_dir": str(foundation.PROJECT / "docs/contracts"),
                "database_urls": {"application_db": self.database.runtime_urls["application_db"]},
                "database_binding": self.database.bindings["application"],
                "session_secret": base64.b64encode(secrets.token_bytes(32)).decode(),
                **self.custody.runtime_settings(),
                **self.workspace_upload_settings,
            },
            "directory": str(self.directory),
            "listener_fd": self.listener.fileno(),
            "frontend_root": self.frontend_root,
            "frontend_manifest": self.frontend_manifest,
            "provider": self.provider,
            "subject": self.subject,
        }
        if "AEP_FOUNDATION_INSTALLED_BINDING" in os.environ:
            config["installed_binding"] = os.environ["AEP_FOUNDATION_INSTALLED_BINDING"]
        config_path = self.directory / "server.json"
        foundation.protected_file(config_path, json.dumps(config).encode())
        env = {"PATH": os.environ.get("PATH", "")}
        command = [sys.executable, "-B", str(Path(__file__).resolve()), str(config_path)]
        if "installed_binding" in config:
            command.insert(1, "-I")
            env["AEP_FOUNDATION_INSTALLED_BINDING"] = config["installed_binding"]
        else:
            env["PYTHONPATH"] = str(foundation.PROJECT / "src")
        self.server = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            pass_fds=(self.listener.fileno(),),
            start_new_session=True,
            env=env,
        )
        self._observe_custody(
            "protocol-allocated", pid=self.server.pid, directory=str(self.directory)
        )
        self.listener.close()
        self.listener = None
        context = ssl.create_default_context(cafile=str(self.directory / "tls.pem"))
        self.client = httpx.Client(
            base_url=self.origin, verify=context, follow_redirects=False, trust_env=False, timeout=2
        )
        deadline = time.monotonic() + 20
        while True:
            if self.server.poll() is not None:
                raise RuntimeError("fixture_child_exited")
            try:
                if self.client.get("/v1/session").status_code != 401:
                    raise RuntimeError("fixture_readiness")
                break
            except httpx.TransportError:
                if time.monotonic() >= deadline:
                    raise RuntimeError("fixture_startup_timeout") from None
                time.sleep(0.05)
        if any(self.observe_preconditions().values()):
            raise RuntimeError("fixture_changed_preconditions")
        self._ready = True
        return self

    def _seed(self, profile, credential_location, now):
        """Only the existing explicit identity adapter receives these records."""
        connection = {
            "tenant_id": self.tenant,
            "identity_provider_id": self.provider,
            "display_name": "Synthetic issuer fixture",
            "entra_directory_id": None,
            "client_id": "foundation-client",
            "issuer": self.issuer,
            "redirect_uri": self.origin + "/auth/callback/" + self.provider,
            "scopes": ["openid", "profile", "email"],
            "revision": 1,
            "draft_digest": hashlib.sha256(b"foundation-connection").hexdigest(),
            "active_revision": 1,
            "state": "active",
            "credential": {
                "credential_generation": 1,
                "status": "verified",
                "expires_at": (now + timedelta(hours=2)).isoformat(),
                "method": "client_secret",
                "expires_at_source": "administrator",
                "certificate_sha256": None,
            },
            "test_receipt_id": "fixture-precondition-not-qualification",
            "provider_kind": "oidc",
            "provider_profile_id": profile["profile_id"],
            "metadata_digest": profile["metadata_digest"],
            "first_activated_at": now.isoformat(),
        }
        self.profile = profile
        records = {
            "schema_version": 1,
            "tenants": [
                {
                    "tenant_id": self.tenant,
                    "slug": self.slug,
                    "display_name": "Foundation tenant",
                    "authorization_revision": 1,
                },
                {
                    "tenant_id": self.other_tenant,
                    "slug": self.slug + "-other",
                    "display_name": "Foreign tenant",
                    "authorization_revision": 1,
                },
            ],
            "identity_providers": [
                {
                    "connection": connection,
                    "profile": profile,
                    "credential_location": credential_location,
                }
            ],
            "principals": [
                {
                    "tenant_id": self.tenant,
                    "principal_id": self.person,
                    "identity_provider_id": self.provider,
                    "issuer": self.issuer,
                    "subject": self.subject,
                    "email": "person@example.invalid",
                    "display_name": "Foundation person",
                    "access_state": "active",
                    "authorization_revision": 1,
                }
            ],
            "groups": [
                {
                    "tenant_id": self.tenant,
                    "group_id": self.group,
                    "name": "Explicit project creators",
                    "revision": 1,
                    "owner_scope": {"kind": "tenant", "application_project_id": None},
                }
            ],
            "group_memberships": [
                {
                    "tenant_id": self.tenant,
                    "group_id": self.group,
                    "user_id": self.person,
                    "revision": 1,
                }
            ],
            "role_assignments": [
                {
                    "tenant_id": self.tenant,
                    "group_id": self.group,
                    "assignment_id": "assignment-" + uuid.uuid4().hex,
                    "role_id": "project-creator",
                    "scope": {"kind": "tenant", "application_project_id": None},
                    "revision": 1,
                }
            ],
        }
        # The seed adapter persists only metadata; material stays in controlled
        # Secret custody and is obtained by the product through authenticated HTTPS.
        importlib.import_module("aep_deployment.foundation").seed_identity_fixture(
            self.database.migration_urls,
            records,
            bindings=self.database.bindings,
        )

    def close(self):
        if self._closed:
            return dict(self._cleanup)
        self._start_attempted = True
        self._ready = False
        pid = None if self.server is None else self.server.pid
        # Reuse the existing exact process-group/custody ordering. A failed join
        # retains server and custody references; directory cleanup is unreachable.
        foundation.ProtocolFixture.close(self)
        if self.directory.exists():
            current = self.directory.stat()
            if (
                self.directory.is_symlink()
                or (current.st_dev, current.st_ino) != self._directory_pin
            ):
                raise RuntimeError("fixture_directory_identity")
            shutil.rmtree(self.directory)
        self._closed, self._ready = True, False
        self._cleanup = {
            "trial_id": self.trial_id,
            "api_pid": pid,
            "api_joined": True,
            "custody_closed": self.custody is None,
            "directory_absent": not self.directory.exists(),
        }
        if pid is not None:
            self._observe_custody("protocol-absence", pid=pid, process_absent=True)
        return dict(self._cleanup)

    def __exit__(self, *_):
        self.close()


def serve_browser(config_path):
    import asyncio

    import uvicorn
    from cryptography.hazmat.primitives.serialization import load_pem_private_key

    config = json.loads(Path(config_path).read_text())
    foundation.configure_product_imports(required_binding=config.get("installed_binding"))
    from ai_support.api import create_app

    directory = Path(config["directory"])
    config["settings"]["session_secret"] = base64.b64decode(
        config["settings"]["session_secret"], validate=True
    )
    key = load_pem_private_key((directory / "tls-key.pem").read_bytes(), password=None)
    issuer = BrowserOIDC(
        config["settings"]["public_origin"],
        config["provider"],
        config["subject"],
        key,
        (directory / "issuer-client-secret").read_text(),
    )
    transport = httpx.AsyncClient(
        transport=httpx.MockTransport(issuer.transport), follow_redirects=False, trust_env=False
    )
    cancel = threading.Event()
    previous = {}
    try:
        for number in (signal.SIGINT, signal.SIGTERM):
            previous[number] = signal.signal(number, lambda _number, _frame: cancel.set())
        app = create_app(
            config["settings"],
            cancel_event=cancel,
            oidc_http=transport,
            resolve_host=issuer.resolve_host,
        )
        frontend = FrozenFrontend(config["frontend_root"], config["frontend_manifest"])
        if cancel.is_set():
            raise RuntimeError("fixture_startup_cancelled")
    except BaseException:
        asyncio.run(transport.aclose())
        issuer.close()
        raise
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)
    modules = {}
    for name, module in sorted(tuple(sys.modules.items())):
        if name.split(".")[0] in {"ai_support", "aep_deployment"} and getattr(
            module, "__file__", None
        ):
            path = Path(module.__file__).resolve(strict=True)
            modules[name] = {
                "path": str(path),
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            }
    foundation.protected_file(
        directory / "product-module-origins.json",
        json.dumps(
            {
                "mode": "installed" if "installed_binding" in config else "source",
                "python_prefix": str(Path(sys.prefix).resolve()),
                "modules": modules,
            },
            sort_keys=True,
        ).encode(),
    )
    listener = socket.socket(fileno=config["listener_fd"])
    server = uvicorn.Server(
        uvicorn.Config(
            BrowserDispatcher(app, issuer, frontend, transport),
            host="127.0.0.1",
            access_log=False,
            log_config=None,
            log_level="critical",
            ssl_certfile=str(directory / "tls.pem"),
            ssl_keyfile=str(directory / "tls-key.pem"),
            limit_concurrency=32,
            timeout_graceful_shutdown=5,
            proxy_headers=False,
            workers=1,
            lifespan="on",
        )
    )
    try:
        server.run(sockets=[listener])
    finally:
        cancel.set()
        listener.close()
        if not transport.is_closed:
            asyncio.run(transport.aclose())
        issuer.close()


if __name__ == "__main__":
    serve_browser(sys.argv[1])
