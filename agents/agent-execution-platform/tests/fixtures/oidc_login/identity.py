"""Identity-only PostgreSQL fixture proposal; no lease authority inferred here.

Setup owns exactly one labelled cluster and three product-provisioned databases.
Runtime connections are non-owner/no-BYPASSRLS and idle on return. Observations
use separate SELECT-only access. The caller owns runtime admission and must use
the locked dependency environment. No allocator/label/cleanup from foundation
is invoked. Historical upgrade setup is a separately named explicit producer.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import os
import re
import secrets
import stat
import subprocess
import sys
import tempfile
import time
import uuid
from copy import deepcopy
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[3]
POSTGRES_IMAGE = "postgres@sha256:86c951e05bf56c93d95d397747fb8820ac76cc3bedb78f43abd83eedbe3666ae"
RUNTIME_ID = "aep-oidc-login-identity-local"
DOMAINS = {
    "application_db": "aep_application",
    "knowledge_db": "aep_knowledge",
    "memory_db": "aep_memory",
}

# Current caller qualification, not an amendment to the historical evidence.
# A different dependency pair or interpreter requires a new explicit trial.
HISTORICAL_QUALIFICATION = {
    "python_minor": (3, 12),
    "manifest_sha256": "897ef5c0d929485d9a44c2bec5235450c7b4907feed079c3e8a18c2c17fb4e1a",
    "producers": {
        "historical_canonical.py": "938fbbb41cd9db1a9361f0c738422b3dbe5f2e2a05915086d0ba6274a459ec6e",
        "historical_v1_3/produce.py": "c211feb6242fa007603ca7860e4aa815d12cc0f777cbf5f833f39194ebb9a883",
    },
    "environment_inputs": {
        "pyproject.toml": "074ffe7601146ca5ba5c3025d8ac84cf64b16d7daab5154fedb5022c8e69783a",
        "uv.lock": "206fd07ce3a0025cebee20af7d2cbb347b4b9ce66f6d32492d06cd66e75fc970",
    },
}

# Reviewed package-source composition after the SDK extra and build-derived lock
# resource changes. Existing dependency records and producer bytes are retained.
# These are the sole current source inputs, not a new native qualification or an
# alternative to the historical qualification recorded above.
CURRENT_SOURCE_COMPOSITION = {
    "pyproject.toml": {
        "sha256": "05307006b7e77112d08ac55ce1f9a7352086a8aef55ad2fe391d802b7ddb7de9",
        "mode": 0o644,
    },
    "uv.lock": {
        "sha256": "b8fa0e06ec7e54c757fd3f95e17f9ce542b2562583b0735512703954771a1d37",
        "mode": 0o644,
    },
}


class IdentityFixtureError(RuntimeError):
    """Static setup/ownership error; never a secret-bearing daemon diagnostic."""


def qualified_historical_environment():
    """Check current source composition and immutable producers, not native results."""
    if sys.version_info[:2] != HISTORICAL_QUALIFICATION["python_minor"]:
        raise IdentityFixtureError("Historical producer requires qualified Python 3.12")
    fixture_root = Path(__file__).resolve().parent
    historical = fixture_root / "historical_v1_3"

    def bound(path, expected, *, expected_mode=None):
        try:
            descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(descriptor, "rb") as stream:
                before = os.fstat(stream.fileno())
                if (
                    not stat.S_ISREG(before.st_mode)
                    or before.st_size > 4 * 1024 * 1024
                    or (expected_mode is not None and stat.S_IMODE(before.st_mode) != expected_mode)
                ):
                    raise IdentityFixtureError("Historical qualification input is unsafe")
                raw = stream.read(4 * 1024 * 1024 + 1)
                after = os.fstat(stream.fileno())
            fields = ("st_dev", "st_ino", "st_mode", "st_size", "st_mtime_ns", "st_ctime_ns")
            signatures = {
                tuple(getattr(info, key) for key in fields)
                for info in (before, after, path.lstat())
            }
            if (
                len(signatures) != 1
                or len(raw) > 4 * 1024 * 1024
                or hashlib.sha256(raw).hexdigest() != expected
            ):
                raise IdentityFixtureError("Historical qualification input changed")
            return raw
        except OSError:
            raise IdentityFixtureError("Historical qualification input is unavailable") from None

    manifest = json.loads(
        bound(historical / "manifest.json", HISTORICAL_QUALIFICATION["manifest_sha256"])
    )
    for relative, expected in manifest["files"].items():
        path = historical / relative
        if not path.resolve().is_relative_to(historical):
            raise IdentityFixtureError("Historical source closure changed")
        bound(path, expected)
    for relative, expected in HISTORICAL_QUALIFICATION["producers"].items():
        bound(fixture_root / relative, expected)
    for relative, expected in CURRENT_SOURCE_COMPOSITION.items():
        bound(PROJECT / relative, expected["sha256"], expected_mode=expected["mode"])
    return historical


def protected_file(path: Path, data: bytes) -> None:
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as output:
        output.write(data)


def protected_json(path, limit):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as handle:
        before = os.fstat(handle.fileno())
        if (
            not stat.S_ISREG(before.st_mode)
            or before.st_uid != os.getuid()
            or stat.S_IMODE(before.st_mode) != 0o600
            or before.st_nlink != 1
            or before.st_size > limit
        ):
            raise IdentityFixtureError("Private report is unsafe")
        raw = handle.read(limit + 1)
        after = os.fstat(handle.fileno())
        fields = (
            "st_dev",
            "st_ino",
            "st_mode",
            "st_uid",
            "st_nlink",
            "st_size",
            "st_mtime_ns",
            "st_ctime_ns",
        )

        def identity(value):
            return tuple(getattr(value, field) for field in fields)

        if (
            len(raw) > limit
            or identity(before) != identity(after)
            or identity(after) != identity(path.lstat())
        ):
            raise IdentityFixtureError("Private report changed")
        return json.loads(raw)


def docker(*arguments: str, check: bool = True) -> subprocess.CompletedProcess:
    # Never forward daemon diagnostics or inspect environment/credential fields.
    result = subprocess.run(
        ["docker", *arguments], capture_output=True, text=True, timeout=60, check=False
    )
    if check and result.returncode:
        raise RuntimeError("Owned PostgreSQL fixture command failed")
    return result


class IdentityDatabaseFixture:
    """One exactly owned resource; credentials have no printable representation."""

    def __init__(self):
        self.owner = "aep-oidc-login-identity-" + uuid.uuid4().hex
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
        self._targets = None
        self._port = None
        self._system_identifier = None
        self._image_id = None
        self.prerequisite = None

    def __enter__(self):
        try:
            return self._start()
        except BaseException:
            self.close()
            raise

    def _start(self):
        # Missing implementation is expected initial TDD feedback. Resolve it
        # before allocating a container or importing its future dependencies.
        deployment = str(PROJECT / "deployment/src")
        if deployment not in sys.path:
            sys.path.insert(0, deployment)
        if any(key.startswith("PG") for key in os.environ):
            raise IdentityFixtureError("Ambient PostgreSQL configuration is forbidden")
        provision = importlib.import_module(
            "aep_deployment.domain_storage"
        ).provision_domain_databases
        import psycopg
        from psycopg import sql
        from psycopg.conninfo import make_conninfo

        self._image_id = docker(
            "image", "inspect", "--format", "{{.Id}}", POSTGRES_IMAGE
        ).stdout.strip()
        if re.fullmatch(r"sha256:[a-f0-9]{64}", self._image_id) is None:
            raise IdentityFixtureError("Pinned PostgreSQL image identity is invalid")
        self.temporary = tempfile.TemporaryDirectory(prefix="aep-oidc-login-identity-")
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
            "aep.oidc-login-identity.owner=" + self.owner,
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
        self._port = ports[0]["HostPort"]
        assert self._port.isdecimal() and 0 < int(self._port) < 65536
        self._assert_container()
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
            self._system_identifier = admin.execute(
                "SELECT system_identifier::text FROM pg_control_system()"
            ).fetchone()[0]
            observer_password = secrets.token_urlsafe(32)
            admin.execute(
                sql.SQL(
                    "CREATE ROLE aep_identity_observer LOGIN NOSUPERUSER NOCREATEDB "
                    "NOCREATEROLE BYPASSRLS PASSWORD {}"
                ).format(sql.Literal(observer_password))
            )
            admin.execute("GRANT pg_read_all_data TO aep_identity_observer")
            self.admin_url = make_conninfo(**connection)
            for domain, prefix in DOMAINS.items():
                name = domain.removesuffix("_db")
                prefix = "aep_identity_" + self.owner.rsplit("-", 1)[-1][:8] + "_" + name
                runtime, migration = prefix + "_runtime", prefix + "_migration"
                binding = {
                    "database_name": domain,
                    "cluster_binding_id": self.owner,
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
                        "user": "aep_identity_observer",
                        "password": observer_password,
                    }
                )
            # Declared product workflow: fixture never supplies domain grants.
            self._targets = deepcopy(
                (
                    self.migration_urls,
                    self.runtime_urls,
                    self.observer_urls,
                    self.bindings,
                    self.admin_url,
                )
            )
            self.assert_owned_targets()
            provision(self.admin_url, self.bindings, self.credential_files)
            for domain in DOMAINS:
                # Extra observer-only access cannot confer runtime permissions.
                admin.execute(
                    sql.SQL("GRANT CONNECT ON DATABASE {} TO aep_identity_observer").format(
                        sql.Identifier(domain)
                    )
                )
        self._initial_migrations()
        self.identity = {
            "image": POSTGRES_IMAGE,
            "image_id": docker(
                "inspect", "--format", "{{.Image}}", self.container_id
            ).stdout.strip(),
            "server_version": version,
            "owner": self.owner,
            "qualification": "identity-owned local fixture only; no production, CNPG, HA or OIDC activation proof",
            "runtime_id": RUNTIME_ID,
            "lease": "must be admitted by caller; this record grants none",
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

    def _assert_container(self):
        if self.container_id is None or not re.fullmatch(r"[a-f0-9]{64}", self.container_id):
            raise IdentityFixtureError("Exact identity container is missing")
        label = docker(
            "inspect",
            "--format",
            '{{index .Config.Labels "aep.oidc-login-identity.owner"}}',
            self.container_id,
        ).stdout.strip()
        name = docker("inspect", "--format", "{{.Name}}", self.container_id).stdout.strip()
        image = docker("inspect", "--format", "{{.Image}}", self.container_id).stdout.strip()
        mounts = json.loads(
            docker("inspect", "--format", "{{json .Mounts}}", self.container_id).stdout
        )
        ports = json.loads(
            docker(
                "inspect",
                "--format",
                '{{json (index .NetworkSettings.Ports "5432/tcp")}}',
                self.container_id,
            ).stdout
        )
        if (
            label != self.owner
            or name != "/" + self.owner
            or image != self._image_id
            or ports != [{"HostIp": "127.0.0.1", "HostPort": self._port}]
            or any(row["Type"] != "volume" for row in mounts)
            or sorted(row["Name"] for row in mounts) != sorted(self.volume_ids)
            or any(re.fullmatch(r"[a-f0-9]{64}", name) is None for name in self.volume_ids)
        ):
            raise IdentityFixtureError("Exact identity allocation changed")

    def assert_owned_targets(self, *, live=True):
        """Live allocation proof before DDL; exact immutable targets on each connect.

        Connection reads compare only owned expected targets, not a cached lease
        or mutable product authority. Runtime admission remains caller-owned.
        """
        import psycopg
        from psycopg.conninfo import conninfo_to_dict

        if live:
            self._assert_container()
        if any(key.startswith("PG") for key in os.environ):
            raise IdentityFixtureError("Ambient PostgreSQL configuration is forbidden")
        actual = (
            self.migration_urls,
            self.runtime_urls,
            self.observer_urls,
            self.bindings,
            self.admin_url,
        )
        if self._targets is None or actual != self._targets:
            raise IdentityFixtureError("Identity target bindings changed")
        if (
            set(self.migration_urls) != set(DOMAINS)
            or set(self.runtime_urls) != set(DOMAINS)
            or set(self.observer_urls) != set(DOMAINS)
        ):
            raise IdentityFixtureError("Identity allocation requires exactly three databases")
        for kind, urls in (
            ("migration", self.migration_urls),
            ("runtime", self.runtime_urls),
            ("observer", self.observer_urls),
        ):
            for domain, url in urls.items():
                fields = conninfo_to_dict(url)
                binding = self.bindings[domain.removesuffix("_db")]
                role = "aep_identity_observer" if kind == "observer" else binding[kind + "_role"]
                if (
                    set(fields) != {"host", "port", "user", "password", "dbname", "connect_timeout"}
                    or fields["host"] != "127.0.0.1"
                    or fields["port"] != self._port
                    or fields["dbname"] != domain
                    or fields["user"] != role
                    or binding["cluster_binding_id"] != self.owner
                ):
                    raise IdentityFixtureError("Database escaped exact identity allocation")
        if live:
            with psycopg.connect(self.admin_url) as connection:
                connection.read_only = True
                if connection.execute(
                    "SELECT system_identifier::text FROM pg_control_system()"
                ).fetchone() != (self._system_identifier,):
                    raise IdentityFixtureError("Connected PostgreSQL identity changed")

    def _initial_migrations(self):
        self.migrate_current()

    @staticmethod
    def provider_snapshot(tenant, provider, issuer, *, revision, state):
        """Canonical synthetic prerequisites, never activation or login evidence."""
        from ai_support.contracts import ContractRegistry

        registry = ContractRegistry()
        profile = registry.validate(
            "OIDCProviderProfile",
            {
                "profile_id": "identity-only-profile",
                "issuer": issuer,
                "authorization_endpoint": issuer + "/authorize",
                "token_endpoint": issuer + "/token",
                "jwks_uri": issuer + "/jwks",
                "client_auth_method": "client_secret_basic",
                "id_token_algorithms": ["RS256"],
                "authorization_response_iss_supported": True,
                "pkce_s256": True,
                "auth_time_max_age": True,
                "metadata_digest": hashlib.sha256(b"identity-only-fixture-metadata").hexdigest(),
                "client_assertion_algorithm": None,
            },
        )
        connection = registry.validate(
            "FederationConnection",
            {
                "tenant_id": tenant,
                "identity_provider_id": provider,
                "display_name": "Identity-only fixture connection",
                "entra_directory_id": None,
                "client_id": "identity-only-client",
                "issuer": issuer,
                "redirect_uri": "https://identity.example.invalid/auth/callback/" + provider,
                "scopes": ["openid", "profile", "email"],
                "revision": revision,
                "draft_digest": hashlib.sha256(b"identity-only-fixture-draft").hexdigest(),
                "active_revision": revision if state == "active" else None,
                "state": state,
                "credential": {
                    "credential_generation": 0,
                    "status": "absent",
                    "expires_at": None,
                    "method": "client_secret",
                    "expires_at_source": "unknown",
                    "certificate_sha256": None,
                },
                "test_receipt_id": None,
                "provider_kind": "oidc",
                "provider_profile_id": profile["profile_id"],
                "metadata_digest": profile["metadata_digest"],
                "first_activated_at": "2026-01-01T00:00:00Z" if state == "active" else None,
            },
        )
        return connection, profile

    def migrate_current(self):
        """Canonical product migration; never fixture DDL or schema adaptation."""
        self.assert_owned_targets()
        migrate = importlib.import_module("ai_support.db.migrate").migrate
        migrate(self.migration_urls, self.bindings)

    def ledger_rows(self):
        from psycopg import sql

        return {
            name: self.observe(
                sql.SQL("SELECT version,applied_at FROM {} ORDER BY version").format(
                    sql.Identifier("aep", binding["migration_ledger"].split(".")[-1])
                ),
                domain=binding["database_name"],
            )
            for name, binding in self.bindings.items()
        }

    def connect(self, domain="application_db", *, runtime=False):
        import psycopg
        from psycopg import sql

        self.assert_owned_targets(live=False)
        connection = psycopg.connect(
            (self.runtime_urls if runtime else self.migration_urls)[domain]
        )
        assert connection.info.transaction_status == psycopg.pq.TransactionStatus.IDLE
        if not runtime:
            binding = self.bindings[domain.removesuffix("_db")]
            connection.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(binding["owner_role"])))
        return connection

    def observe(self, query, parameters=(), *, domain="application_db"):
        """Independent SQL observation; callers supply SELECT statements only."""
        import psycopg

        self.assert_owned_targets(live=False)
        with psycopg.connect(self.observer_urls[domain]) as connection:
            rendered = query if isinstance(query, str) else query.as_string(connection)
            if not rendered.lstrip().upper().startswith("SELECT") or ";" in rendered:
                raise IdentityFixtureError("Observer accepts one SELECT only")
            connection.read_only = True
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
                "label=aep.oidc-login-identity.owner=" + self.owner,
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
                '{{index .Config.Labels "aep.oidc-login-identity.owner"}}',
                self.container_id,
            ).stdout.strip()
            name = docker("inspect", "--format", "{{.Name}}", self.container_id).stdout.strip()
            image = docker("inspect", "--format", "{{.Image}}", self.container_id).stdout.strip()
            if label != self.owner or name != "/" + self.owner or image != self._image_id:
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
        self._targets = None
        self.credential_files.clear()
        self.migration_urls.clear()
        self.runtime_urls.clear()
        self.observer_urls.clear()
        if self.temporary:
            self.temporary.cleanup()
            self.temporary = None

    def __exit__(self, *_):
        self.close()


class HistoricalIdentityDatabaseFixture(IdentityDatabaseFixture):
    """Canonical declared snapshot produced by retained version1-3 product code."""

    producer = "historical_canonical.py"

    def _producer_request(self, request):
        identity = self.prerequisite
        connection, profile = self.provider_snapshot(
            identity["tenant_id"],
            identity["provider_id"],
            identity["issuer"],
            revision=7,
            state="disabled",
        )
        request["records"] = {
            "schema_version": 1,
            "tenants": [
                {
                    "tenant_id": identity["tenant_id"],
                    "slug": identity["tenant_id"],
                    "display_name": "Declared historical prerequisite",
                    "authorization_revision": 31,
                }
            ],
            "identity_providers": [
                {
                    "connection": connection,
                    "profile": profile,
                    "credential_file": request["legacy_file"],
                }
            ],
            "principals": [
                {
                    "tenant_id": identity["tenant_id"],
                    "principal_id": identity["principal_id"],
                    "identity_provider_id": identity["provider_id"],
                    "issuer": identity["issuer"],
                    "subject": identity["subject"],
                    "email": "",
                    "display_name": "Historical preservation only",
                    "access_state": "suspended",
                    "authorization_revision": 29,
                }
            ],
            "groups": [],
            "group_memberships": [],
            "role_assignments": [],
        }
        return request

    def _initial_migrations(self):
        self.assert_owned_targets()
        root = qualified_historical_environment()
        legacy_file = self.directory / "declared-historical-material"
        protected_file(legacy_file, secrets.token_urlsafe(32).encode())
        key_file = self.directory / "declared-historical-session-key"
        protected_file(key_file, secrets.token_bytes(32))
        self.prerequisite = {
            "tenant_id": "historical-" + uuid.uuid4().hex,
            "provider_id": "historical-provider",
            "principal_id": "historical-principal",
            "issuer": "https://historical.example.invalid/organization",
            "subject": "historical-subject",
        }
        request = self.directory / "historical-input.json"
        outcome = self.directory / "historical-outcome.json"
        protected_file(
            request,
            json.dumps(
                self._producer_request(
                    {
                        "migration_urls": self.migration_urls,
                        "bindings": self.bindings,
                        "legacy_file": str(legacy_file),
                        "key_file": str(key_file),
                        "identity": self.prerequisite,
                        "outcome": str(outcome),
                    }
                )
            ).encode(),
        )
        # Separate -I process prevents reuse of any future-current package module.
        # Protected input paths are the only arguments; no URL/material is logged.
        result = subprocess.run(
            [sys.executable, "-I", "-B", str(root.parent / self.producer), str(request)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        if result.returncode != 0:
            raise IdentityFixtureError("Historical prerequisite producer failed")
        if protected_json(outcome, 4096) != {
            "status": "prepared",
            "application_versions": [1, 2, 3],
        }:
            raise IdentityFixtureError("Historical prerequisite was not completed")
        self.assert_owned_targets()
        rows = self.ledger_rows()
        if [r[0] for r in rows["application"]] != [1, 2, 3] or any(
            [r[0] for r in rows[d]] != [1] for d in ("knowledge", "memory")
        ):
            raise IdentityFixtureError("Historical producer did not establish exact prior versions")


class MalformedHistoricalIdentityDatabaseFixture(HistoricalIdentityDatabaseFixture):
    """Unchanged sparse historical producer, only for atomic rejection trials."""

    producer = "historical_v1_3/produce.py"

    def _producer_request(self, request):
        return request
