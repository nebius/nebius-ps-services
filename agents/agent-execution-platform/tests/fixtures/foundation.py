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
import importlib.util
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
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

POSTGRES_IMAGE = "postgres@sha256:86c951e05bf56c93d95d397747fb8820ac76cc3bedb78f43abd83eedbe3666ae"
DOMAINS = {
    "application_db": "aep_application",
    "knowledge_db": "aep_knowledge",
    "memory_db": "aep_memory",
}
PROJECT = Path(__file__).resolve().parents[2]


def configure_product_imports(*, required_binding=None):
    """Source tests retain their existing path; installed trials fail closed."""
    binding = os.environ.get("AEP_FOUNDATION_INSTALLED_BINDING")
    if required_binding is not None and binding != required_binding:
        raise ValueError("installed_child_binding")
    if binding is None:
        sys.path.insert(0, str(PROJECT / "deployment/src"))
        return None
    driver = PROJECT / "tools/foundation-validation/check.py"
    spec = importlib.util.spec_from_file_location("aep_installed_foundation_guard", driver)
    if spec is None or spec.loader is None:
        raise ValueError("installed_driver")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.verify_installed_products(binding)


def protocol_process(config_path):
    binding = os.environ.get("AEP_FOUNDATION_INSTALLED_BINDING")
    env = {"PATH": os.environ.get("PATH", "")}
    command = [sys.executable, "-B", str(Path(__file__).resolve()), "serve", str(config_path)]
    if binding is None:
        env["PYTHONPATH"] = str(PROJECT / "src")
    else:
        configure_product_imports(required_binding=binding)
        command.insert(1, "-I")
        env["AEP_FOUNDATION_INSTALLED_BINDING"] = binding
    return command, env


@contextmanager
def repository_identifier_fixture(enabled):
    """Declare reverse resource/event IDs in the actual HTTP child, only when requested."""
    if type(enabled) is not bool:
        raise ValueError("Invalid repository identifier fixture mode")
    if not enabled:
        yield
        return
    from ai_support.credential_connections import service as connections
    from ai_support.native_profiles import service as profiles

    counter, lock = 2**128, threading.Lock()

    def allocate():
        nonlocal counter
        with lock:
            counter -= 1
            if counter < 0:
                raise RuntimeError("Fixture identifier range exhausted")
            return f"{counter:032x}"

    # One sequence includes both services' audit IDs, avoiding shared-table
    # collisions without changing validation, authenticated routes or SQL writes.
    with (
        patch.object(profiles, "identifier", allocate),
        patch.object(connections, "identifier", allocate),
    ):
        yield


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


def login_runtime_settings(
    directory: Path, *, ca_file: Path, api_origin: str, namespace: str = "oidc-fixture"
) -> dict:
    """Deployment-owned protected inputs; no connection, principal or session grant.

    A no-fetch unit trial may use an unserved origin. Runtime trials supply their
    real controlled HTTPS custody origin. Neither is Kubernetes RBAC qualification.
    """
    directory.mkdir(mode=0o700)
    token = directory / "service-account-token"
    recovery = directory / "recovery-generation.json"
    protected_file(token, secrets.token_urlsafe(32).encode())
    protected_file(recovery, json.dumps({"recovery_generation": uuid.uuid4().hex}).encode())
    return {
        "kubernetes_runtime": {
            "api_origin": api_origin,
            "namespace": namespace,
            "ca_file": str(ca_file.resolve(strict=True)),
            "token_file": str(token.resolve(strict=True)),
        },
        "recovery_generation_file": str(recovery.resolve(strict=True)),
    }


def ordinary_login_payload(
    connection: dict,
    *,
    nonce: str,
    verifier: str,
    recovery_generation: str,
    started_at: datetime,
    expires_at: datetime,
) -> dict:
    """Current sealed shape for isolated pre-verification predicates only.

    This helper creates no DB transaction and grants no authority. Full-login
    trials must obtain their transaction exclusively through the product route.
    A principal revision is unknown before ordinary verified identity resolution.
    """
    assert started_at.tzinfo is UTC and expires_at.tzinfo is UTC
    return {
        "purpose": "login",
        "tenant_id": connection["tenant_id"],
        "provider_id": connection["identity_provider_id"],
        "provider_revision": connection["active_revision"],
        "authorization_revision": None,
        "credential_generation": connection["credential"]["credential_generation"],
        "recovery_generation": recovery_generation,
        "client_id": connection["client_id"],
        "redirect_uri": connection["redirect_uri"],
        "nonce": nonce,
        "verifier": verifier,
        "transaction_started_at": started_at.isoformat().replace("+00:00", "Z"),
        "expires_at": expires_at.isoformat().replace("+00:00", "Z"),
        "predecessor": None,
    }


class FixtureSecretCustody:
    """Controlled HTTPS Secret custody, outside the graded product workflow.

    Only protected files contain bearer/material values. The seeded location is
    metadata only; the product must make its own authenticated namespaced GET.
    Optional model staging accepts immutable single-key objects over this same
    TLS boundary; it never creates model journal or authority state.
    This fixture grants no principal/session/proof and proves no production RBAC.
    Its safe observations are detached and cannot alter request processing.
    """

    def __init__(
        self,
        directory: Path,
        *,
        ca_file: Path,
        cert_file: Path,
        key_file: Path,
        namespace: str = "oidc-fixture",
        model_staging: bool = False,
        federation_staging: bool = False,
        drop_first_model_response: bool = False,
    ):
        if not re.fullmatch(r"[a-z0-9](?:[-a-z0-9]*[a-z0-9])?", namespace):
            raise ValueError("Invalid fixture namespace")
        if (
            type(model_staging) is not bool
            or type(federation_staging) is not bool
            or (model_staging and federation_staging)
            or type(drop_first_model_response) is not bool
            or (drop_first_model_response and not model_staging)
        ):
            raise ValueError("Invalid model custody fixture mode")
        self._model_staging = model_staging
        self._federation_staging = federation_staging
        self._drop_first_model_response = drop_first_model_response
        self._model_secrets = {}
        self.directory = directory
        self.namespace = namespace
        self.ca_file, self.cert_file, self.key_file = ca_file, cert_file, key_file
        self.server = self.thread = None
        self._settings = None
        self._cleanup_outcome = None
        self._serving_start_failed = False
        self._secrets = {}
        self._paths = []
        self._events = []
        self._events_lock = threading.Lock()
        directory.mkdir(mode=0o700)

    def add_secret(self, name: str, material: str, *, credential_generation: int = 1) -> dict:
        if self.server is not None or not re.fullmatch(r"[a-z0-9](?:[-a-z0-9]*[a-z0-9])?", name):
            raise ValueError("Invalid or frozen fixture Secret")
        if (
            type(credential_generation) is not int
            or credential_generation < 0
            or not isinstance(material, str)
            or not 1 <= len(material.encode()) <= 4096
        ):
            raise ValueError("Invalid fixture credential")
        path = "/api/v1/namespaces/" + self.namespace + "/secrets/" + name
        if path in self._secrets:
            raise ValueError("Duplicate fixture Secret")
        material_file = self.directory / (name + ".material")
        protected_file(material_file, material.encode())
        uid = str(uuid.uuid4())
        self._secrets[path] = (name, uid, material_file)
        self._paths.append(material_file)
        return {
            "namespace": self.namespace,
            "name": name,
            "uid": uid,
            "credential_generation": credential_generation,
            "data_keys": {"client_secret": "client-secret"},
        }

    def _model_response(self, request):
        """Opt-in boundary behavior; never supplies a journal or presaves material."""
        collection = "/api/v1/namespaces/" + self.namespace + "/secrets"
        path = request.path
        if request.command == "GET":
            with self._events_lock:
                stored = self._model_secrets.get(path)
            if stored is None:
                return 404, b"{}"
            name, uid, material_file = stored
            return 200, self._model_document(name, uid, material_file)
        if request.command != "POST" or path != collection:
            return 405, b"{}"
        lengths = request.headers.get_all("Content-Length", [])
        if (
            len(lengths) != 1
            or re.fullmatch(r"[0-9]{1,7}", lengths[0]) is None
            or request.headers.get("Transfer-Encoding")
        ):
            return 400, b"{}"
        length = int(lengths[0])
        if not 1 <= length <= 1024 * 1024:
            return 413, b"{}"
        if request.headers.get("Content-Type", "").split(";", 1)[0] != "application/json":
            return 415, b"{}"

        def unique(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError
                result[key] = value
            return result

        try:
            raw = request.rfile.read(length)
            if len(raw) != length:
                raise ValueError
            obj = json.loads(raw, object_pairs_hook=unique)
            if not isinstance(obj, dict) or set(obj) != {
                "apiVersion",
                "kind",
                "type",
                "immutable",
                "metadata",
                "data",
            }:
                raise ValueError
            if (
                obj["apiVersion"] != "v1"
                or obj["kind"] != "Secret"
                or obj["type"] != "Opaque"
                or obj["immutable"] is not True
            ):
                raise ValueError
            metadata, data = obj["metadata"], obj["data"]
            if (
                not isinstance(metadata, dict)
                or set(metadata) != {"namespace", "name"}
                or metadata["namespace"] != self.namespace
            ):
                raise ValueError
            name = metadata["name"]
            if (
                not isinstance(name, str)
                or re.fullmatch(
                    r"aep-credential-[a-f0-9]{32}"
                    if self._federation_staging
                    else r"aep-model-credential-[a-f0-9]{32}",
                    name,
                )
                is None
            ):
                raise ValueError
            if (
                not isinstance(data, dict)
                or set(data) != {"client_secret" if self._federation_staging else "api_key"}
                or not isinstance(next(iter(data.values())), str)
            ):
                raise ValueError
            material = base64.b64decode(next(iter(data.values())), validate=True)
            decoded = material.decode("utf-8", errors="strict")
            if not 1 <= len(decoded) <= 65_536 or len(material) > 262_144:
                raise ValueError
        except (ValueError, TypeError, KeyError, UnicodeError, RecursionError):
            return 422, b"{}"
        path = collection + "/" + name
        with self._events_lock:
            if path in self._model_secrets or path in self._secrets:
                return 409, b"{}"
            material_file = self.directory / (name + ".model-material")
            protected_file(material_file, material)
            self._paths.append(material_file)
            uid = str(uuid.uuid4())
            self._model_secrets[path] = (name, uid, material_file)
            drop = self._drop_first_model_response and len(self._model_secrets) == 1
        # A declared lost reply happens after actual fixture custody creation;
        # no journal state, authority or product transition is supplied here.
        return (None, b"") if drop else (201, self._model_document(name, uid, material_file))

    def _model_document(self, name, uid, material_file):
        return json.dumps(
            {
                "apiVersion": "v1",
                "kind": "Secret",
                "type": "Opaque",
                "immutable": True,
                "metadata": {"namespace": self.namespace, "name": name, "uid": uid},
                "data": {
                    "client_secret" if self._federation_staging else "api_key": base64.b64encode(
                        material_file.read_bytes()
                    ).decode()
                },
            }
        ).encode()

    def model_metadata(self) -> tuple:
        """Detached metadata only; observation does not make a custody request."""
        with self._events_lock:
            return tuple(
                {
                    "namespace": self.namespace,
                    "name": name,
                    "uid": uid,
                    "immutable": True,
                    "type": "Opaque",
                    "data_keys": {"api_key": "api_key"},
                }
                for name, uid, _ in sorted(self._model_secrets.values())
            )

    def start(self):
        if self.server is not None:
            raise RuntimeError("Fixture custody already started")
        custody = self
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(str(self.cert_file), str(self.key_file))

        class Server(HTTPServer):
            # Explicit ownership replaces ThreadingMixIn's unbounded close join.
            # All workers remain non-daemon and must be joined and proved stopped.
            def __init__(self, *args, **kwargs):
                self.ownership_lock = threading.RLock()
                self.stop_requested = threading.Event()
                self.owned_sockets = set()
                self.handler_threads = set()
                self.serving_failed = False
                self.handler_start_failed = False
                super().__init__(*args, **kwargs)
                self.timeout = 0.1

            def get_request(self):
                connection, address = super().get_request()
                connection.settimeout(3)
                # close() and TLS ownership transfer are serialized. Wrapping
                # performs no handshake/I/O while this lock is held. The raw
                # socket cannot disappear between detach and TLS registration.
                with self.ownership_lock:
                    if self.stop_requested.is_set():
                        connection.close()
                        raise OSError("Fixture custody is stopping")
                    self.owned_sockets.add(connection)
                    try:
                        secured = context.wrap_socket(
                            connection, server_side=True, do_handshake_on_connect=False
                        )
                    except BaseException:
                        self.owned_sockets.discard(connection)
                        connection.close()
                        raise
                    self.owned_sockets.discard(connection)
                    self.owned_sockets.add(secured)
                try:
                    secured.do_handshake()
                    return secured, address
                except BaseException:
                    self.shutdown_request(secured)
                    raise

            def process_request(self, request, client_address):
                with self.ownership_lock:
                    if self.stop_requested.is_set():
                        self.shutdown_request(request)
                        return
                    worker = threading.Thread(
                        target=self.run_owned_request,
                        args=(request, client_address),
                        daemon=False,
                    )
                    self.handler_threads.add(worker)
                    # Starting while locked means close() never sees an unstarted
                    # worker and no worker can be admitted after the stop snapshot.
                    try:
                        worker.start()
                    except BaseException:
                        # A start interruption can be ambiguous about native
                        # launch. Retain the exact object and fail cleanup closed;
                        # never discard a possibly live worker or join an object
                        # whose start has not been observed.
                        self.handler_start_failed = True
                        self.shutdown_request(request)
                        raise

            def run_owned_request(self, request, client_address):
                try:
                    self.finish_request(request, client_address)
                except Exception:
                    self.handle_error(request, client_address)
                finally:
                    self.shutdown_request(request)
                # Retain the thread object until close() has joined it. Dropping
                # it in this finally block would precede actual thread termination.

            def shutdown_request(self, request):
                try:
                    super().shutdown_request(request)
                finally:
                    with self.ownership_lock:
                        self.owned_sockets.discard(request)

            def serve_owned(self):
                try:
                    while not self.stop_requested.is_set():
                        try:
                            self.handle_request()
                        except (OSError, ValueError):
                            if not self.stop_requested.is_set():
                                raise
                except BaseException:
                    # Retain only safe outcome metadata; never print request data.
                    self.serving_failed = True

            def stop_and_cancel_owned(self):
                with self.ownership_lock:
                    self.stop_requested.set()
                    accepted = tuple(self.owned_sockets)
                    workers = tuple(self.handler_threads)
                # HTTPServer closes only the exact listening socket here; there
                # is no ThreadingMixIn/server_close implicit worker join.
                self.server_close()
                for connection in accepted:
                    try:
                        connection.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                    finally:
                        connection.close()
                return workers

            def handle_error(self, request, client_address):
                # No request/header/body diagnostic may expose bearer material.
                pass

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def respond(self):
                declared = self.path if self.path in custody._secrets else "undeclared"
                supplied = self.headers.get("Authorization", "").encode()
                if not secrets.compare_digest(supplied, b"Bearer " + custody._token):
                    status, body = 403, b"{}"
                elif (
                    (custody._model_staging or custody._federation_staging)
                    and (self.command != "GET" or declared == "undeclared")
                    and (
                        self.path == "/api/v1/namespaces/" + custody.namespace + "/secrets"
                        or re.fullmatch(
                            r"/api/v1/namespaces/"
                            + re.escape(custody.namespace)
                            + (
                                r"/secrets/aep-credential-[a-f0-9]{32}"
                                if custody._federation_staging
                                else r"/secrets/aep-model-credential-[a-f0-9]{32}"
                            ),
                            self.path,
                        )
                    )
                ):
                    declared = self.path
                    status, body = custody._model_response(self)
                elif self.command != "GET":
                    status, body = 405, b"{}"
                elif declared == "undeclared":
                    status, body = 404, b"{}"
                else:
                    name, uid, material_file = custody._secrets[self.path]
                    status = 200
                    body = json.dumps(
                        {
                            "apiVersion": "v1",
                            "kind": "Secret",
                            "type": "Opaque",
                            "metadata": {"name": name, "namespace": custody.namespace, "uid": uid},
                            "immutable": True,
                            "data": {
                                "client-secret": base64.b64encode(
                                    material_file.read_bytes()
                                ).decode()
                            },
                        }
                    ).encode()
                # Count authorization refusals too. No token, body or arbitrary
                # untrusted target enters this observation surface.
                with custody._events_lock:
                    custody._events.append((self.command, declared, status))
                if status is None:
                    self.close_connection = True
                    return
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Connection", "close")
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)

            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = respond

        self.server = Server(("127.0.0.1", 0), Handler)
        try:
            origin = "https://127.0.0.1:" + str(self.server.server_address[1])
            self._settings = login_runtime_settings(
                self.directory / "runtime",
                ca_file=self.ca_file,
                api_origin=origin,
                namespace=self.namespace,
            )
            self._token = Path(self._settings["kubernetes_runtime"]["token_file"]).read_bytes()
            self.thread = threading.Thread(target=self.server.serve_owned, daemon=False)
            self.thread.start()
            return self
        except BaseException:
            if self.thread is not None and self.thread.ident is None:
                self._serving_start_failed = True
            self.close()
            raise

    def runtime_settings(self) -> dict:
        if self._settings is None:
            raise RuntimeError("Fixture custody is not started")
        return json.loads(json.dumps(self._settings))

    def observations(self) -> tuple:
        with self._events_lock:
            return tuple(self._events)

    def redaction_files(self) -> tuple[Path, ...]:
        paths = list(self._paths)
        if self._settings is not None:
            paths.append(Path(self._settings["kubernetes_runtime"]["token_file"]))
        return tuple(paths)

    def cleanup_observation(self) -> dict | None:
        """Detached safe outcome; it never substitutes for native qualification."""
        return None if self._cleanup_outcome is None else dict(self._cleanup_outcome)

    def close(self):
        if self.server is None:
            return self.cleanup_observation()
        deadline = time.monotonic() + 5
        server, serving_thread = self.server, self.thread
        workers = server.stop_and_cancel_owned()
        serving_start_unobserved = serving_thread is not None and serving_thread.ident is None
        if serving_thread is not None and not serving_start_unobserved:
            serving_thread.join(timeout=max(0, deadline - time.monotonic()))
        unobserved_starts = 0
        for worker in workers:
            if worker.ident is None:
                unobserved_starts += 1
            else:
                worker.join(timeout=max(0, deadline - time.monotonic()))
        with server.ownership_lock:
            remaining = len(server.owned_sockets)
        serving_alive = serving_thread is not None and serving_thread.is_alive()
        handler_alive = sum(worker.is_alive() for worker in workers)
        quiescent = (
            not serving_alive
            and handler_alive == 0
            and remaining == 0
            and unobserved_starts == 0
            and not server.handler_start_failed
            and not serving_start_unobserved
            and not self._serving_start_failed
        )
        self._cleanup_outcome = {
            "quiescent": quiescent,
            "serving_thread_alive": serving_alive,
            "serving_start_unobserved": serving_start_unobserved,
            "serving_start_failed": self._serving_start_failed,
            "handler_threads_alive": handler_alive,
            "handler_threads_joined": len(workers) - handler_alive - unobserved_starts,
            "handler_starts_unobserved": unobserved_starts,
            "handler_start_failed": server.handler_start_failed,
            "owned_sockets_remaining": remaining,
            "serving_failed": server.serving_failed,
            "deadline_exhausted": time.monotonic() >= deadline,
        }
        if not quiescent or server.serving_failed:
            # Keep exact server/thread ownership for the caller's failure cleanup;
            # an elapsed deadline never grants success or abandons a daemon worker.
            raise RuntimeError("Owned fixture custody cleanup failed")
        self.server = self.thread = None
        return self.cleanup_observation()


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

    def __init__(self, *, migrate_schemas=True):
        self.migrate_schemas = migrate_schemas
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

    def server_arguments(self):
        """Optional native fixture server setup; existing callers stay unchanged."""
        return (), ()

    def connection_parameters(self, parameters):
        return parameters

    def domain_binding(self, domain, prefix):
        name = domain.removesuffix("_db")
        return {
            "database_name": domain,
            "cluster_binding_id": "disposable-domain-cluster",
            "owner_role": prefix + "_owner",
            "runtime_role": prefix + "_runtime",
            "migration_role": prefix + "_migration",
            "pool_limit": 2,
            "migration_ledger": "aep." + name + "_migrations",
            "object_namespace": name + "-artifacts",
            "runtime_secret_ref": name + "-runtime",
            "migration_secret_ref": name + "-migration",
            "runtime_database_access": [domain],
            "migration_database_access": [domain],
        }

    def _start(self):
        # Missing implementation is expected initial TDD feedback. Resolve it
        # before allocating a container or importing its future dependencies.
        configure_product_imports()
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
        server_options, server_command = self.server_arguments()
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
            *server_options,
            POSTGRES_IMAGE,
            *server_command,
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
        connection = self.connection_parameters(
            {
                "host": "127.0.0.1",
                "port": ports[0]["HostPort"],
                "user": "fixture_admin",
                "password": password,
                "dbname": "fixture_admin",
                "connect_timeout": 2,
            }
        )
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
                binding = self.domain_binding(domain, prefix)
                runtime, migration = binding["runtime_role"], binding["migration_role"]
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
        if self.migrate_schemas:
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
        assert query.lstrip().upper().startswith("SELECT")
        with self.observation_session(domain=domain) as observe:
            return observe(query, parameters)

    @contextmanager
    def observation_session(self, *, domain="application_db"):
        """Reuse only the connection; each SELECT has its own read-only transaction."""
        import psycopg

        with psycopg.connect(self.observer_urls[domain]) as connection:

            def observe(query, parameters=()):
                assert query.lstrip().upper().startswith("SELECT")
                with connection.transaction():
                    connection.execute("SET TRANSACTION READ ONLY")
                    return connection.execute(query, parameters).fetchall()

            yield observe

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

    def __init__(
        self,
        database,
        *,
        resolved_address="93.184.216.34",
        workspace_upload_settings=None,
        extension_upload_settings=None,
        federation_staging=False,
        reverse_repository_ids=False,
    ):
        if type(federation_staging) is not bool:
            raise ValueError("Invalid federation custody fixture mode")
        self.federation_staging = federation_staging
        if type(reverse_repository_ids) is not bool:
            raise ValueError("Invalid repository identifier fixture mode")
        self.reverse_repository_ids = reverse_repository_ids
        self.workspace_upload_settings = {}
        self.extension_upload_settings = {}
        if extension_upload_settings is not None:
            if type(extension_upload_settings) is not dict or set(extension_upload_settings) != {
                "extension_quarantine"
            }:
                raise ValueError("Extension fixture settings require the quarantine input")
            self.extension_upload_settings = dict(extension_upload_settings)
        if workspace_upload_settings is not None:
            allowed = {
                "workspace_upload_profile",
                "workspace_object_store",
                "workspace_scanner",
                "workspace_storage_quota_bytes",
            }
            if (
                type(workspace_upload_settings) is not dict
                or set(workspace_upload_settings) != allowed
            ):
                raise ValueError(
                    "Upload fixture settings must contain exactly the four upload inputs"
                )
            self.workspace_upload_settings = dict(workspace_upload_settings)
        self.database = database
        self.resolved_address = resolved_address
        self.server = self.listener = self.client = None
        self.custody = None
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

        configure_product_imports()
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
        self.custody = FixtureSecretCustody(
            self.directory / "custody",
            ca_file=self.directory / "tls.pem",
            cert_file=self.directory / "tls.pem",
            key_file=self.directory / "tls-key.pem",
            federation_staging=self.federation_staging,
        )
        credential_location = self.custody.add_secret("client", credential)
        self.custody.start()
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
        seed(
            self.database.migration_urls,
            records,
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
                **self.custody.runtime_settings(),
                **self.workspace_upload_settings,
                **self.extension_upload_settings,
            },
            "profile": profile,
            "jwk": jwk,
            "directory": str(self.directory),
            "listener_fd": self.listener.fileno(),
            "credential_file": str(self.directory / "issuer-client-secret"),
            "resolved_address": self.resolved_address,
            "reverse_repository_ids": self.reverse_repository_ids,
        }
        if "AEP_FOUNDATION_INSTALLED_BINDING" in os.environ:
            config["installed_binding"] = os.environ["AEP_FOUNDATION_INSTALLED_BINDING"]
        config_path = self.directory / "server.json"
        protected_file(config_path, json.dumps(config).encode())
        command, process_env = protocol_process(config_path)
        self.server = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            pass_fds=(self.listener.fileno(),),
            start_new_session=True,
            env=process_env,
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
        failures = []
        if self.client is not None:
            try:
                self.client.close()
            except BaseException as error:
                failures.append(error)
            else:
                self.client = None
        if self.listener is not None:
            try:
                self.listener.close()
            except BaseException as error:
                failures.append(error)
            else:
                self.listener = None
        if self.server is not None:
            try:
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
            except BaseException as error:
                failures.append(error)
            else:
                self.server = None
        # Custody is a live API dependency; retain it until exact child quiescence.
        if self.server is None and self.custody is not None:
            try:
                self.custody.close()
            except BaseException as error:
                failures.append(error)
            else:
                self.custody = None
        if failures:
            raise BaseExceptionGroup("Owned protocol fixture cleanup failed", failures)

    def __exit__(self, *_):
        self.close()


def serve_protocol(config_path):
    """Only the fixture CLI builds the below-crypto issuer transport."""
    config = json.loads(Path(config_path).read_text())
    configure_product_imports(required_binding=config.get("installed_binding"))
    import httpx
    import uvicorn

    from ai_support.api import create_app

    directory = Path(config["directory"])
    # The primary owns the validation root. Replicas and restarts share TLS
    # inputs but must each record their own immutable startup observations.
    observations = directory
    if Path(config_path).name != "server.json":
        observations = directory / (Path(config_path).name + ".observations")
        observations.mkdir(mode=0o700)
    if "installed_binding" in config:
        observation = configure_product_imports(required_binding=config["installed_binding"])
        protected_file(observations / "installed-origins.json", json.dumps(observation).encode())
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
    # This CLI owns cancellation before Uvicorn can install its runtime handlers.
    # Keep the same Event outside settings and restore normal server signal custody.
    cancel_event = threading.Event()
    previous = {}

    def cancel_startup(_number, _frame):
        cancel_event.set()

    try:
        for number in (signal.SIGINT, signal.SIGTERM):
            previous[number] = signal.signal(number, cancel_startup)
        app = create_app(
            settings, cancel_event=cancel_event, oidc_http=transport, resolve_host=resolve_host
        )
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)
    if cancel_event.is_set():
        raise RuntimeError("Owned API startup cancelled")
    # Observe naturally loaded modules during fixture setup; never force imports.
    module_origins = {}
    for module_name, module in sorted(tuple(sys.modules.items())):
        if module_name.split(".")[0] not in {"ai_support", "aep_deployment"}:
            continue
        filename = getattr(module, "__file__", None)
        if filename is not None:
            module_path = Path(filename).resolve(strict=True)
            module_origins[module_name] = {
                "path": str(module_path),
                "sha256": hashlib.sha256(module_path.read_bytes()).hexdigest(),
            }
    protected_file(
        observations / "product-module-origins.json",
        json.dumps(
            {
                "mode": "installed" if "installed_binding" in config else "source",
                "python_prefix": str(Path(sys.prefix).resolve()),
                "modules": module_origins,
            },
            sort_keys=True,
        ).encode(),
    )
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
    try:
        with repository_identifier_fixture(config["reverse_repository_ids"]):
            server.run(sockets=[listener])
    finally:
        cancel_event.set()


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "serve":
        raise SystemExit("Only the owned protocol fixture invocation is supported")
    serve_protocol(sys.argv[2])
