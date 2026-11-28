"""Parent-owned local foundation fixture and independent SQL observation.

Fixture setup is outside the product trial. It creates a disposable PostgreSQL
server, independent observation access, then invokes product provisioning and scoped
migration entrypoints. No session, request, project or receipt is pre-created.
The caller must hold any workflow-required runtime lease before entering it.
"""

from __future__ import annotations

import base64
import hashlib
import importlib
import ipaddress
import json
import os
import re
import secrets
import signal
import socket
import ssl
import stat
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlparse

POSTGRES_IMAGE = "postgres@sha256:86c951e05bf56c93d95d397747fb8820ac76cc3bedb78f43abd83eedbe3666ae"
DOMAINS = {
    "application_db": "aep_application",
    "knowledge_db": "aep_knowledge",
    "memory_db": "aep_memory",
}
PROJECT = Path(__file__).resolve().parents[2]


def oidc_discovery_metadata(profile):
    """The exact discovery bytes approved by this synthetic fixture."""
    return {
        "issuer": profile["issuer"],
        "authorization_endpoint": profile["authorization_endpoint"],
        "token_endpoint": profile["token_endpoint"],
        "jwks_uri": profile["jwks_uri"],
        "response_types_supported": ["code"],
        "response_modes_supported": ["query"],
        "grant_types_supported": ["authorization_code"],
        "subject_types_supported": ["public"],
        "id_token_signing_alg_values_supported": ["RS256"],
        "token_endpoint_auth_methods_supported": ["client_secret_basic"],
        "code_challenge_methods_supported": ["S256"],
        "authorization_response_iss_parameter_supported": True,
        "claims_supported": ["iss", "sub", "aud", "exp", "iat", "nonce", "auth_time"],
    }


def protected_file(path: Path, data: bytes) -> None:
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as output:
        output.write(data)


def observe_token_request(directory: Path) -> None:
    """Keep a private presence marker without limiting the number of logins."""
    marker = directory / "token-request-observed"
    try:
        protected_file(marker, b"observed")
    except FileExistsError:
        descriptor = os.open(marker, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, "rb") as stream:
            metadata = os.fstat(stream.fileno())
            if (
                not stat.S_ISREG(metadata.st_mode)
                or stat.S_IMODE(metadata.st_mode) != 0o600
                or metadata.st_uid != os.getuid()
                or metadata.st_nlink != 1
                or metadata.st_size != len(b"observed")
                or stream.read(9) != b"observed"
            ):
                raise RuntimeError("Unsafe token request observation marker") from None


def docker(*arguments: str, check: bool = True) -> subprocess.CompletedProcess:
    # Never forward daemon diagnostics or inspect environment/credential fields.
    result = subprocess.run(
        ["docker", *arguments], capture_output=True, text=True, timeout=60, check=False
    )
    if check and result.returncode:
        raise RuntimeError("Owned PostgreSQL fixture command failed")
    return result


class DatabaseFixture:
    """One exactly owned resource; credentials have no printable representation."""

    def __init__(self):
        self.owner = "aep-foundation-" + uuid.uuid4().hex
        self.container_id = None
        self.volume_ids = []
        self.temporary = None
        self.migration_urls = {}
        self.bindings = {}
        self.credential_files = {}
        self.admin_url = None
        self.runtime_urls = {}
        self.observer_urls = {}
        self.identity = {}

    def __enter__(self):
        try:
            return self._start()
        except BaseException:
            self.close()
            raise

    def _start(self):
        # Missing implementation is expected initial TDD feedback. Resolve it
        # before allocating a container or importing its future dependencies.
        sys.path.insert(0, str(PROJECT / "deployment/src"))
        migrate = importlib.import_module("ai_support.db.migrate").migrate
        provision = importlib.import_module(
            "aep_deployment.domain_storage"
        ).provision_domain_databases
        import psycopg
        from psycopg import sql
        from psycopg.conninfo import make_conninfo

        docker("image", "inspect", "--format", "{{.Id}}", POSTGRES_IMAGE)
        self.temporary = tempfile.TemporaryDirectory(prefix="aep-foundation-")
        self.directory = Path(self.temporary.name)
        self.directory.chmod(0o700)
        password = secrets.token_urlsafe(32)
        environment = self.directory / "postgres.env"
        protected_file(
            environment,
            ("POSTGRES_USER=fixture_admin\nPOSTGRES_PASSWORD=" + password + "\n").encode(),
        )
        started = docker(
            "run",
            "--detach",
            "--pull=never",
            "--name",
            self.owner,
            "--label",
            "aep.foundation.owner=" + self.owner,
            "--memory",
            "512m",
            "--cpus",
            "1",
            "--pids-limit",
            "128",
            "--publish",
            "127.0.0.1::5432",
            "--env-file",
            str(environment),
            POSTGRES_IMAGE,
        )
        candidate_id = started.stdout.strip()
        if re.fullmatch(r"[a-f0-9]{64}", candidate_id) is None:
            raise RuntimeError("Owned fixture did not return a container identity")
        self.container_id = candidate_id
        self.volume_ids = [
            item["Name"]
            for item in json.loads(
                docker("inspect", "--format", "{{json .Mounts}}", self.container_id).stdout
            )
            if item["Type"] == "volume"
        ]
        ports = json.loads(
            docker(
                "inspect",
                "--format",
                '{{json (index .NetworkSettings.Ports "5432/tcp")}}',
                self.container_id,
            ).stdout
        )
        assert len(ports) == 1 and ports[0]["HostIp"] == "127.0.0.1"
        connection = {
            "host": "127.0.0.1",
            "port": ports[0]["HostPort"],
            "user": "fixture_admin",
            "password": password,
            "dbname": "fixture_admin",
            "connect_timeout": 2,
        }
        deadline = time.monotonic() + 45
        while True:
            try:
                admin = psycopg.connect(**connection, autocommit=True)
                break
            except psycopg.OperationalError:
                if time.monotonic() >= deadline:
                    raise RuntimeError("Owned PostgreSQL fixture did not become ready") from None
                time.sleep(0.2)
        with admin:
            version = admin.execute("SHOW server_version").fetchone()[0]
            assert version.startswith("18.6")
            observer_password = secrets.token_urlsafe(32)
            admin.execute(
                sql.SQL(
                    "CREATE ROLE aep_fixture_observer LOGIN NOSUPERUSER NOCREATEDB "
                    "NOCREATEROLE BYPASSRLS PASSWORD {}"
                ).format(sql.Literal(observer_password))
            )
            admin.execute("GRANT pg_read_all_data TO aep_fixture_observer")
            self.admin_url = make_conninfo(**connection)
            for domain, prefix in DOMAINS.items():
                name = domain.removesuffix("_db")
                runtime, migration = prefix + "_runtime", prefix + "_migration"
                binding = {
                    "database_name": domain,
                    "cluster_binding_id": "disposable-domain-cluster",
                    "owner_role": prefix + "_owner",
                    "runtime_role": runtime,
                    "migration_role": migration,
                    "pool_limit": 2,
                    "migration_ledger": "aep." + name + "_migrations",
                    "object_namespace": name + "-artifacts",
                    "runtime_secret_ref": name + "-runtime",
                    "migration_secret_ref": name + "-migration",
                    "runtime_database_access": [domain],
                    "migration_database_access": [domain],
                }
                self.bindings[name] = binding
                credentials = {
                    runtime: secrets.token_urlsafe(32),
                    migration: secrets.token_urlsafe(32),
                }
                for kind in ("runtime", "migration"):
                    reference = binding[kind + "_secret_ref"]
                    path = self.directory / reference
                    protected_file(path, credentials[binding[kind + "_role"]].encode())
                    self.credential_files[reference] = path
                self.runtime_urls[domain] = make_conninfo(
                    **{
                        **connection,
                        "dbname": domain,
                        "user": runtime,
                        "password": credentials[runtime],
                    }
                )
                self.migration_urls[domain] = make_conninfo(
                    **{
                        **connection,
                        "dbname": domain,
                        "user": migration,
                        "password": credentials[migration],
                    }
                )
                self.observer_urls[domain] = make_conninfo(
                    **{
                        **connection,
                        "dbname": domain,
                        "user": "aep_fixture_observer",
                        "password": observer_password,
                    }
                )
            # Declared product workflow: fixture never supplies domain grants.
            provision(self.admin_url, self.bindings, self.credential_files)
            for domain in DOMAINS:
                # Extra observer-only access cannot confer runtime permissions.
                admin.execute(
                    sql.SQL("GRANT CONNECT ON DATABASE {} TO aep_fixture_observer").format(
                        sql.Identifier(domain)
                    )
                )
        migrate(self.migration_urls, self.bindings)
        self.identity = {
            "image": POSTGRES_IMAGE,
            "image_id": docker(
                "inspect", "--format", "{{.Image}}", self.container_id
            ).stdout.strip(),
            "server_version": version,
            "owner": self.owner,
            "qualification": "local single-server fixture; no CNPG or HA qualification",
        }
        # Private runtime connection material, never copied into evidence.
        protected_file(
            self.directory / "database-connections.json",
            json.dumps(
                {
                    "migrations": self.migration_urls,
                    "runtime": self.runtime_urls,
                    "observer": self.observer_urls,
                }
            ).encode(),
        )
        return self

    def connect(self, domain="application_db", *, runtime=False):
        import psycopg
        from psycopg import sql

        connection = psycopg.connect(
            (self.runtime_urls if runtime else self.migration_urls)[domain]
        )
        if not runtime:
            binding = self.bindings[domain.removesuffix("_db")]
            connection.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(binding["owner_role"])))
        return connection

    def observe(self, query, parameters=(), *, domain="application_db"):
        """Independent SQL observation; callers supply SELECT statements only."""
        import psycopg

        assert query.lstrip().upper().startswith("SELECT")
        with psycopg.connect(self.observer_urls[domain]) as connection:
            connection.execute("SET TRANSACTION READ ONLY")
            return connection.execute(query, parameters).fetchall()

    def close(self):
        if self.container_id is None and self.temporary is not None:
            # A failed CLI may still have created its named, labelled container.
            matches = docker(
                "container",
                "ls",
                "--all",
                "--no-trunc",
                "--filter",
                "label=aep.foundation.owner=" + self.owner,
                "--format",
                "{{.ID}}",
            ).stdout.splitlines()
            if len(matches) > 1:
                raise RuntimeError("Ambiguous fixture resources; cleanup refused")
            if matches:
                self.container_id = matches[0]
                self.volume_ids = [
                    item["Name"]
                    for item in json.loads(
                        docker("inspect", "--format", "{{json .Mounts}}", self.container_id).stdout
                    )
                    if item["Type"] == "volume"
                ]
        if self.container_id:
            label = docker(
                "inspect",
                "--format",
                '{{index .Config.Labels "aep.foundation.owner"}}',
                self.container_id,
            ).stdout.strip()
            if label != self.owner:
                raise RuntimeError("Fixture ownership mismatch; cleanup refused")
            docker("stop", "--time", "10", self.container_id)
            docker("rm", "--volumes", self.container_id)
            if docker(
                "container",
                "ls",
                "--all",
                "--filter",
                "id=" + self.container_id,
                "--format",
                "{{.ID}}",
            ).stdout.strip():
                raise RuntimeError("Owned container cleanup could not be verified")
            for volume in self.volume_ids:
                if docker(
                    "volume", "ls", "--filter", "name=^" + volume + "$", "--format", "{{.Name}}"
                ).stdout.strip():
                    raise RuntimeError("Owned volume cleanup could not be verified")
            self.container_id = None
            self.volume_ids.clear()
        self.admin_url = None
        self.credential_files.clear()
        self.migration_urls.clear()
        self.runtime_urls.clear()
        self.observer_urls.clear()
        if self.temporary:
            self.temporary.cleanup()
            self.temporary = None

    def __exit__(self, *_):
        self.close()


def b64url(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


class ProtocolFixture:
    """Actual HTTPS API with a synthetic issuer below real crypto validation.

    The deployment seed adapter translates fixture records using migration bindings.
    It cannot create sessions, transactions, projects, receipts or retry records.
    It is never exposed by HTTP. Independent SQL verifies setup and effects.
    """

    def __init__(self, database, *, resolved_address="93.184.216.34"):
        self.database = database
        self.resolved_address = resolved_address
        self.server = self.listener = self.client = None
        self.directory = database.directory / ("protocol-" + uuid.uuid4().hex)
        self.directory.mkdir(mode=0o700)
        self.tenant = "tenant-" + uuid.uuid4().hex
        self.other_tenant = "tenant-" + uuid.uuid4().hex
        self.slug = "fixture-" + uuid.uuid4().hex[:12]
        self.provider = "issuer-" + uuid.uuid4().hex
        self.person = "person-" + uuid.uuid4().hex
        self.subject = "subject-" + uuid.uuid4().hex
        self.group = "group-" + uuid.uuid4().hex
        self.issuer = "https://issuer.example.invalid"

    def __enter__(self):
        try:
            return self._start()
        except BaseException:
            self.close()
            raise

    def _start(self):
        import httpx
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import NameOID

        from ai_support.contracts import canonical_json

        sys.path.insert(0, str(PROJECT / "deployment/src"))
        seed = importlib.import_module("aep_deployment.foundation").seed_identity_fixture
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        now = datetime.now(UTC)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "AEP owned loopback fixture")])
        certificate = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(self.key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=1))
            .not_valid_after(now + timedelta(hours=2))
            .add_extension(
                x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),
                critical=False,
            )
            .sign(self.key, hashes.SHA256())
        )
        protected_file(
            self.directory / "tls.pem", certificate.public_bytes(serialization.Encoding.PEM)
        )
        protected_file(
            self.directory / "tls-key.pem",
            self.key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            ),
        )
        credential = secrets.token_urlsafe(32)
        protected_file(self.directory / "issuer-client-secret", credential.encode())
        session_secret = secrets.token_bytes(32)
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.listener.bind(("127.0.0.1", 0))
        self.origin = "https://127.0.0.1:" + str(self.listener.getsockname()[1])
        self.listener.listen(32)
        self.listener.set_inheritable(True)
        profile = {
            "profile_id": "foundation-oidc",
            "issuer": self.issuer,
            "authorization_endpoint": self.issuer + "/authorize",
            "token_endpoint": self.issuer + "/token",
            "jwks_uri": self.issuer + "/jwks",
            "client_auth_method": "client_secret_basic",
            "id_token_algorithms": ["RS256"],
            "authorization_response_iss_supported": True,
            "pkce_s256": True,
            "auth_time_max_age": True,
            "metadata_digest": "0" * 64,
            "client_assertion_algorithm": None,
        }
        profile["metadata_digest"] = hashlib.sha256(
            canonical_json(oidc_discovery_metadata(profile))
        ).hexdigest()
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
                    "credential_file": str(self.directory / "issuer-client-secret"),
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
        # The seed adapter persists only encrypted material or protected
        # references. It never copies plaintext into ordinary records.
        seed(
            self.database.migration_urls,
            records,
            session_secret=session_secret,
            bindings=self.database.bindings,
        )
        for table in (
            "sessions",
            "oidc_transactions",
            "access_projects",
            "project_provisioning_receipts",
            "idempotency_requests",
        ):
            assert self.database.observe(
                "SELECT count(*) FROM aep." + table + " WHERE tenant_id=%s", (self.tenant,)
            ) == [(0,)]
        numbers = self.key.public_key().public_numbers()
        jwk = {
            "kty": "RSA",
            "kid": "fixture-signing-key",
            "use": "sig",
            "alg": "RS256",
            "n": b64url(numbers.n.to_bytes((numbers.n.bit_length() + 7) // 8, "big")),
            "e": b64url(numbers.e.to_bytes((numbers.e.bit_length() + 7) // 8, "big")),
        }
        config = {
            "settings": {
                "deployment_id": "foundation-fixture",
                "public_origin": self.origin,
                "contracts_dir": str(PROJECT / "docs/contracts"),
                "database_urls": {"application_db": self.database.runtime_urls["application_db"]},
                "database_binding": self.database.bindings["application"],
                "session_secret": base64.b64encode(session_secret).decode(),
            },
            "profile": profile,
            "jwk": jwk,
            "directory": str(self.directory),
            "listener_fd": self.listener.fileno(),
            "credential_file": str(self.directory / "issuer-client-secret"),
            "resolved_address": self.resolved_address,
        }
        config_path = self.directory / "server.json"
        protected_file(config_path, json.dumps(config).encode())
        self.server = subprocess.Popen(
            [sys.executable, "-B", str(Path(__file__).resolve()), "serve", str(config_path)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            pass_fds=(self.listener.fileno(),),
            start_new_session=True,
            env={"PATH": os.environ.get("PATH", ""), "PYTHONPATH": str(PROJECT / "src")},
        )
        self.listener.close()
        self.listener = None
        self.context = ssl.create_default_context(cafile=str(self.directory / "tls.pem"))
        self.client = httpx.Client(
            base_url=self.origin,
            verify=self.context,
            follow_redirects=False,
            trust_env=False,
            timeout=10,
        )
        deadline = time.monotonic() + 20
        while True:
            if self.server.poll() is not None:
                raise RuntimeError("Owned foundation API exited before readiness")
            try:
                response = self.client.get("/v1/session")
                assert response.status_code == 401
                break
            except httpx.TransportError:
                if time.monotonic() >= deadline:
                    raise RuntimeError("Owned foundation API did not become ready") from None
                time.sleep(0.1)
        return self

    def login(
        self,
        *,
        claims=None,
        signed=True,
        browser=None,
        callback_browser=None,
        callback_changes=None,
        corrupt_signature=False,
        allow_login_denial=False,
    ):
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import padding

        browser = self.client if browser is None else browser
        redirect = browser.get(
            "/auth/login", params={"tenant": self.slug, "connection_id": self.provider}
        )
        if allow_login_denial and redirect.status_code != 303:
            return redirect, None
        assert redirect.status_code == 303
        location = urlparse(redirect.headers["location"])
        assert (
            location.scheme == "https"
            and location.netloc == "issuer.example.invalid"
            and location.path == "/authorize"
        )
        query = parse_qs(location.query, strict_parsing=True)
        assert query["response_type"] == ["code"] and query["client_id"] == ["foundation-client"]
        assert query["code_challenge_method"] == ["S256"]
        assert len(query["state"][0]) >= 32 and len(query["nonce"][0]) >= 32
        assert set(query["scope"][0].split()) == {"openid", "profile", "email"}
        now = int(time.time())
        body = {
            "iss": self.issuer,
            "aud": "foundation-client",
            "sub": self.subject,
            "nonce": query["nonce"][0],
            "iat": now,
            "exp": now + 600,
            "auth_time": now,
            "email": "person@example.invalid",
            "name": "Foundation person",
            **(claims or {}),
        }
        header = {"alg": "RS256" if signed else "none", "kid": "fixture-signing-key", "typ": "JWT"}
        message = (
            b64url(json.dumps(header).encode()) + "." + b64url(json.dumps(body).encode())
        ).encode()
        signature = self.key.sign(message, padding.PKCS1v15(), hashes.SHA256()) if signed else b""
        if corrupt_signature:
            signature = bytes([signature[0] ^ 1]) + signature[1:]
        token = f"{message.decode()}.{b64url(signature)}"
        code = uuid.uuid4().hex
        protected_file(
            self.directory / (code + ".json"),
            json.dumps(
                {
                    "id_token": token,
                    "challenge": query["code_challenge"][0],
                    "redirect_uri": query["redirect_uri"][0],
                }
            ).encode(),
        )
        callback = {
            "state": query["state"][0],
            "code": code,
            "iss": self.issuer,
            **(callback_changes or {}),
        }
        recipient = browser if callback_browser is None else callback_browser
        response = recipient.get("/auth/callback/" + self.provider, params=callback)
        return response, callback

    def headers(self, session, key=None):
        digest = hashlib.sha256(
            json.dumps(session["contract_identity"], sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        return {
            "X-CSRF-Token": session["csrf_token"],
            "X-AEP-Contract-Identity": digest,
            "Idempotency-Key": key or uuid.uuid4().hex,
            "Origin": self.origin,
        }

    def close(self):
        if self.client is not None:
            self.client.close()
            self.client = None
        if self.listener is not None:
            self.listener.close()
            self.listener = None
        if self.server is not None:
            if self.server.poll() is None:
                os.killpg(self.server.pid, signal.SIGTERM)
                try:
                    self.server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    os.killpg(self.server.pid, signal.SIGKILL)
                    self.server.wait(timeout=5)
            try:
                os.killpg(self.server.pid, 0)
            except ProcessLookupError:
                pass
            else:
                raise RuntimeError("Owned API process group did not become quiescent")
            self.server = None

    def __exit__(self, *_):
        self.close()


def serve_protocol(config_path):
    """Only the fixture CLI builds the below-crypto issuer transport."""
    import httpx
    import uvicorn

    from ai_support.api import create_app

    config = json.loads(Path(config_path).read_text())
    directory = Path(config["directory"])
    profile = config["profile"]
    settings = config["settings"]
    settings["session_secret"] = base64.b64decode(settings["session_secret"], validate=True)

    def issuer_transport(request):
        if str(request.url) == profile["issuer"] + "/.well-known/openid-configuration":
            return httpx.Response(
                200,
                json=oidc_discovery_metadata(profile),
            )
        if str(request.url) == profile["jwks_uri"] and request.method == "GET":
            return httpx.Response(200, json={"keys": [config["jwk"]]})
        if str(request.url) == profile["token_endpoint"] and request.method == "POST":
            observe_token_request(directory)
            form = parse_qs(request.content.decode(), strict_parsing=True)
            code = form.get("code", [""])[0]
            if (
                re.fullmatch("[a-f0-9]{32}", code) is None
                or not (directory / (code + ".json")).is_file()
            ):
                return httpx.Response(400, json={"error": "invalid_grant"})
            issuance = json.loads((directory / (code + ".json")).read_text())
            verifier = form.get("code_verifier", [""])[0]
            expected_auth = (
                "Basic "
                + base64.b64encode(
                    ("foundation-client:" + Path(config["credential_file"]).read_text()).encode()
                ).decode()
            )
            valid = (
                form.get("grant_type") == ["authorization_code"]
                and form.get("redirect_uri") == [issuance["redirect_uri"]]
                and b64url(hashlib.sha256(verifier.encode()).digest()) == issuance["challenge"]
                and secrets.compare_digest(request.headers.get("authorization", ""), expected_auth)
            )
            if not valid:
                return httpx.Response(400, json={"error": "invalid_grant"})
            (directory / (code + ".json")).unlink()
            return httpx.Response(
                200,
                json={
                    "id_token": issuance["id_token"],
                    "token_type": "Bearer",
                    "expires_in": 600,
                    "access_token": secrets.token_urlsafe(32),
                },
            )
        raise RuntimeError("Issuer fixture refused an undeclared outbound request")

    def resolve_host(host, *_args, **_kwargs):
        if host != "issuer.example.invalid":
            raise ValueError("Undeclared fixture hostname")
        return [config["resolved_address"]]

    transport = httpx.AsyncClient(
        transport=httpx.MockTransport(issuer_transport), follow_redirects=False, trust_env=False
    )
    app = create_app(settings, oidc_http=transport, resolve_host=resolve_host)
    listener = socket.socket(fileno=config["listener_fd"])
    server = uvicorn.Server(
        uvicorn.Config(
            app,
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
        )
    )
    server.run(sockets=[listener])


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "serve":
        raise SystemExit("Only the owned protocol fixture invocation is supported")
    serve_protocol(sys.argv[2])
