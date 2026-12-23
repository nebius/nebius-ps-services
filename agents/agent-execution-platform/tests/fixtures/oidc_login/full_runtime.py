"""Coordinator-owned OIDC-01 real HTTP/SQL oracle, not provider qualification.

SETUP owns an isolated labelled Docker network/cluster, initial approved active
connection metadata, Secret HTTPS custody, protected recovery generation and
initial administrator grants. These are not OIDC-03 activation/recovery proof.
The delivered OIDC-02 topology/cleanup is reused in a separately loaded fixture
module. Its source and its original 33-case inventory are never changed.

WORKFLOW uses actual HTTPS API routes, signed RSA ID tokens, DNS, public-address
pinning, TLS, code/S256 and client authentication. It never injects an issuer,
resolver, identity, proof, transaction, session or product credential resolver.
The controlled issuer is the external peer: issuing a code/token is fixture
input, while requesting/exchanging/validating it is graded product behavior.

OBSERVATION uses independent SELECT-only SQL, exact issuer/client counters and
safe Secret request observations. Fixture timestamps do not advance product
time. Expiry cases wait until the independently observed real DB expiry.
RECOVERY only destroys exact owned resources after product shutdown; recovery
cannot turn a failed case into a passing report. No raw material enters reports.
"""

from __future__ import annotations

import base64
import concurrent.futures
import hashlib
import importlib.util
import json
import logging
import os
import re
import secrets
import socket
import ssl
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

PROJECT = Path(__file__).resolve().parents[3]
_SPEC = importlib.util.spec_from_file_location(
    "aep_oidc_login_inherited_fixture", PROJECT / "tests/fixtures/oidc_profile.py"
)
assert _SPEC and _SPEC.loader
base = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(base)

# Explicit IDs, never inferred from whichever product behavior happens to run.
CASE_IDS = (
    "public-options",
    "two-connections",
    "shared-issuer",
    "shared-issuer-callback-substitution",
    "shared-issuer-client-code-substitution",
    "same-email-connections",
    "same-email-tenants",
    "missing-email",
    "new-subject-no-email-link",
    "claim-grants-ignored",
    "null-client-reservation",
    "null-client-draft-revision",
    "tenant-substitution",
    "connection-required",
    "callback-substitution",
    "state-substitution",
    "browser-substitution",
    "response-issuer-substitution",
    "client-code-substitution",
    "purpose-substitution",
    "callback-replay",
    "expired-transaction",
    "invalid-signature",
    "invalid-audience",
    "invalid-token-issuer",
    "invalid-nonce",
    "invalid-subject",
    "expired-id-token",
    "invalid-authorized-party",
    "sensitive-success",
    "sensitive-account-switch",
    "sensitive-unknown-subject",
    "sensitive-missing-session",
    "sensitive-tenant-substitution",
    "sensitive-connection-substitution",
    "sensitive-browser-substitution",
    "sensitive-pairing-rejected",
    "candidate-test-purpose-rejected",
    "sensitive-missing-auth-time",
    "sensitive-boolean-auth-time",
    "sensitive-old-auth-time",
    "sensitive-future-auth-time",
    "sensitive-expired-transaction",
    "sensitive-provider-denial",
    "sensitive-ambiguous-exchange",
    "sensitive-replay",
    "sensitive-concurrent-callback",
    "sensitive-predecessor-logout",
    "sensitive-second-rotation",
    "sensitive-atomic-storage-failure",
    "credential-custody",
)

SESSION_COOKIE = "__Host-aep-session"
LOGIN_COOKIE = "__Host-aep-login"
SENSITIVE = "sensitive_reauthentication"
PROOF_FIELDS = frozenset(
    (
        "proof_id",
        "purpose",
        "transaction_id",
        "principal_id",
        "tenant_id",
        "session_id",
        "evidence_kind",
        "provider_id",
        "provider_revision",
        "authorization_revision",
        "recovery_generation",
        "transaction_started_at",
        "authenticated_at",
        "verified_at",
        "expires_at",
    )
)
PROOF_KEY = "sensitive_authentication_proof"
AUTH_METADATA_FIELDS = frozenset(("authorization_revision", "recovery_generation", PROOF_KEY))
TRANSACTION_FIELDS = frozenset(
    (
        "purpose",
        "tenant_id",
        "provider_id",
        "provider_revision",
        "authorization_revision",
        "credential_generation",
        "recovery_generation",
        "client_id",
        "redirect_uri",
        "nonce",
        "verifier",
        "transaction_started_at",
        "expires_at",
        "predecessor",
    )
)
ROOT = base.RUNTIME_ROOT
_OLD_CASES = base.CASE_IDS


def case_id_from_host(host):
    suffix = ".issuer.example.invalid"
    if not host.endswith(suffix):
        return None
    name = host[: -len(suffix)]
    if name.endswith("-b"):
        name = name[:-2]
    return name if name in {*CASE_IDS, "preflight"} else None


def note(case, event, *, channel="none", valid=None):
    assert case in CASE_IDS
    assert event in {"token", "consumed", "invalid-client", "ambiguous", "barrier"}
    assert channel in {"a", "b", "shared", "none"}
    row = {"event": event, "channel": channel}
    if valid is not None:
        assert type(valid) is bool
        row["valid"] = valid
    path = base.case_file(case, "login-events")
    descriptor = os.open(path, os.O_CREAT | os.O_APPEND | os.O_WRONLY, 0o600)
    try:
        payload = json.dumps(row, separators=(",", ":")).encode() + b"\n"
        assert os.write(descriptor, payload) == len(payload)
    finally:
        os.close(descriptor)


def login_events(case):
    path = base.case_file(case, "login-events")
    if not path.exists():
        return []
    content = path.read_bytes()
    assert len(content) < 65536
    return [json.loads(line) for line in content.splitlines()]


class LoginAuthority(base.AuthorityHandler):
    """Real external peer, enforcing the exact selected client/code/PKCE tuple."""

    def respond(self):
        host = self.headers.get("Host", "").split(":", 1)[0]
        case = case_id_from_host(host)
        if case == "preflight":
            return super().respond()
        if case not in CASE_IDS:
            self.send_body(400, b"{}")
            return
        config = base.read_json(base.case_file(case, "fixture.json"))
        issuer = "https://" + host
        channels = [r for r in config["connections"] if r["issuer"] == issuer]
        endpoint = {
            "/.well-known/openid-configuration": "discovery",
            "/token": "token",
            "/jwks": "jwks",
            "/authorize": "authorize",
        }.get(self.path, "undeclared")
        base.event(case, "http", endpoint=endpoint, role=self.server.role)
        if not channels or self.server.role != "issuer":
            self.send_body(400, b"{}")
        elif endpoint == "discovery" and self.command == "GET":
            self.send_body(200, json.dumps(base.metadata_for(issuer)).encode())
        elif endpoint == "jwks" and self.command == "GET":
            self.send_body(200, json.dumps({"keys": config["keys"]}).encode())
        elif endpoint == "token":
            # Destination is determined by the HTTP peer/Host, not by a code's
            # claimed client. A denied exchange at the wrong endpoint fails.
            destination = "shared" if len(channels) == 2 else channels[0]["channel"]
            note(case, "token", channel=destination)
            self.login_token(case, channels)
        else:
            self.send_body(400, b"{}")

    def login_token(self, case, channels):
        length = self.headers.get("Content-Length", "")
        if not length.isdecimal() or not 0 < int(length) <= 32768:
            self.send_body(400, b"{}")
            return
        form = parse_qs(self.rfile.read(int(length)).decode(), strict_parsing=True)
        if set(form) != {"grant_type", "code", "redirect_uri", "code_verifier"}:
            self.send_body(400, b"{}")
            return
        code = form.get("code", [""])[0]
        if re.fullmatch(r"[0-9a-f]{32}", code) is None:
            self.send_body(400, b"{}")
            return
        path = base.case_file(case, code + ".json")
        if not path.is_file():
            self.send_body(400, b"{}")
            return
        issuance = base.read_json(path)
        selected = [r for r in channels if r["channel"] == issuance["channel"]]
        channel = issuance["channel"]
        if len(selected) != 1:
            note(case, "invalid-client", channel=channel)
            self.send_body(400, b"{}")
            return
        connection = selected[0]
        material = base.case_file(case, "client-" + channel).read_text()
        expected = (
            "Basic "
            + base64.b64encode((connection["client_id"] + ":" + material).encode()).decode()
        )
        valid = (
            self.command == "POST"
            and form["grant_type"] == ["authorization_code"]
            and form["redirect_uri"] == [issuance["redirect_uri"]]
            and len(form["code_verifier"]) == 1
            and base.foundation.b64url(hashlib.sha256(form["code_verifier"][0].encode()).digest())
            == issuance["challenge"]
            and secrets.compare_digest(self.headers.get("Authorization", ""), expected)
        )
        base.event(case, "credential", endpoint="token", value=int(valid))
        if not valid:
            note(case, "invalid-client", channel=channel)
            self.send_body(400, b"{}")
            return
        # Atomic external-peer code consumption, independent of the application.
        try:
            path.rename(path.with_suffix(".consumed"))
        except FileNotFoundError:
            self.send_body(400, b"{}")
            return
        note(case, "consumed", channel=channel, valid=True)
        if issuance.get("barrier"):
            note(case, "barrier", channel=channel)
            base.protected(base.case_file(case, "token-arrived"), b"arrived")
            base.await_file(base.case_file(case, "release-token"), seconds=15)
        if issuance.get("ambiguous"):
            note(case, "ambiguous", channel=channel)
            self.close_connection = True
            self.connection.shutdown(socket.SHUT_RDWR)
            self.connection.close()
            return
        self.send_body(
            200,
            json.dumps(
                {
                    "id_token": issuance["id_token"],
                    "token_type": "Bearer",
                    "expires_in": 600,
                    "access_token": secrets.token_urlsafe(32),
                }
            ).encode(),
        )


class LoginRuntime(base.OIDCRuntime):
    def __init__(self):
        super().__init__()
        self.owner = "aep-oidc-login-" + uuid.uuid4().hex

    def launch(self, role, image, options, command, *, memory):
        command = [
            "/project/tests/fixtures/oidc_login/full_runtime.py"
            if item == "/project/tests/fixtures/oidc_profile.py"
            else item
            for item in command
        ]
        return super().launch(role, image, options, command, memory=memory)

    def run_process(self, mode, case=None, timeout=60):
        # The only long trial is a declared real five-minute transaction-expiry
        # boundary. It retains a finite fixture bound; it never changes clocks.
        if case in {"expired-transaction", "sensitive-expired-transaction"}:
            timeout = 360
        return super().run_process(mode, case, timeout=timeout)


def _stamp(value):
    assert isinstance(value, str)
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    assert result.utcoffset() == timedelta(0)
    return result


def mutation_headers(world, view):
    # ContractIdentity contains strings only; this exact sorted compact UTF-8
    # serialization independently equals its canonical JSON representation.
    identity = view["contract_identity"]
    assert all(isinstance(key, str) and isinstance(value, str) for key, value in identity.items())
    identity_digest = hashlib.sha256(
        json.dumps(identity, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    ).hexdigest()
    return {
        "Origin": world.origin,
        "X-CSRF-Token": view["csrf_token"],
        "X-AEP-Contract-Identity": identity_digest,
        "Idempotency-Key": uuid.uuid4().hex,
    }


class PrivateLogObserver(logging.Handler):
    def __init__(self):
        super().__init__()
        self.rows = []
        self.total = 0
        self.overflow = False

    def emit(self, record):
        value = logging.Formatter().format(record).encode()
        self.total += len(value)
        if self.total > 2 * 1024 * 1024:
            self.overflow = True
        else:
            self.rows.append(value)


class LoginWorld(base.World):
    def __init__(self, case):
        super().__init__(case)
        self.custody = None
        self.browsers = []
        self.responses = []
        self.issued_tokens = []
        self.issued_codes = []
        self.session_key = None
        self.records = None
        self.started_requests = {}
        self.log_observer = None
        self.redaction_needles = ()
        self.resolver_lifecycle = []
        self.issuer_b = "https://" + case + "-b.issuer.example.invalid"
        self.other_tenant = "tenant-" + uuid.uuid4().hex
        self.other_slug = "oidc-" + uuid.uuid4().hex
        self.provider_b = "issuer-" + uuid.uuid4().hex
        self.person_b = "person-" + uuid.uuid4().hex
        self.subject_b = "subject-" + uuid.uuid4().hex

    def observe_lifecycle(self):
        from ai_support.login_credentials import KubernetesCredentialResolver

        super().observe_lifecycle()
        original_init = KubernetesCredentialResolver.__init__
        original_close = KubernetesCredentialResolver.close
        trace = self.resolver_lifecycle

        def observed_init(resolver, *args, **kwargs):
            original_init(resolver, *args, **kwargs)
            trace.append("created")

        async def observed_close(resolver):
            result = await original_close(resolver)
            trace.append("closed")
            return result

        # Observation forwards the original constructor/awaited close exactly;
        # it supplies neither credentials nor a transport or product result.
        for name, replacement in (("__init__", observed_init), ("close", observed_close)):
            self.restorations.append(
                (KubernetesCredentialResolver, name, getattr(KubernetesCredentialResolver, name))
            )
            setattr(KubernetesCredentialResolver, name, replacement)

    def start(self):
        import httpx
        import uvicorn
        from cryptography.hazmat.primitives.asymmetric import rsa

        seed_identity_fixture = importlib.import_module(
            "aep_deployment.foundation"
        ).seed_identity_fixture
        create_app = importlib.import_module("ai_support.api").create_app
        contract_data = importlib.import_module("ai_support.contracts").DATA

        self.stages.append("setup")
        self.keys = [rsa.generate_private_key(public_exponent=65537, key_size=2048)]
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(64)
        self.origin = "https://127.0.0.1:" + str(self.listener.getsockname()[1])
        if self.case.startswith("shared-issuer") or self.case == "same-email-tenants":
            self.issuer_b = self.issuer
            self.subject_b = self.subject
        self.custody = base.foundation.FixtureSecretCustody(
            self.directory / "custody",
            ca_file=ROOT / "ca.pem",
            cert_file=ROOT / "api.pem",
            key_file=ROOT / "api-key.pem",
        )
        locations = {}
        for channel in ("a", "b"):
            material = secrets.token_urlsafe(32)
            base.protected(self.directory / ("client-" + channel), material.encode())
            locations[channel] = self.custody.add_secret(
                "login-" + channel,
                material,
                credential_generation=1,
            )
        self.custody.start()
        self.settings = self.custody.runtime_settings()
        self.generation = base.read_json(Path(self.settings["recovery_generation_file"]))[
            "recovery_generation"
        ]
        now = datetime.now(UTC)
        self.channels = {}
        providers = []
        for channel, provider, issuer, tenant in (
            ("a", self.provider, self.issuer, self.tenant),
            (
                "b",
                self.provider_b,
                self.issuer_b,
                self.other_tenant if self.case == "same-email-tenants" else self.tenant,
            ),
        ):
            profile = base.profile_for(issuer)
            profile["profile_id"] = "approved-" + (
                "shared" if self.case.startswith("shared-issuer") else channel
            )
            connection = {
                "tenant_id": tenant,
                "identity_provider_id": provider,
                "display_name": "Fixture connection " + channel,
                "entra_directory_id": None,
                "client_id": "client-" + channel,
                "issuer": issuer,
                "redirect_uri": self.origin + "/auth/callback/" + provider,
                "scopes": ["openid", "profile", "email"],
                "revision": 1,
                "draft_digest": hashlib.sha256(("initial-" + channel).encode()).hexdigest(),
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
                "test_receipt_id": "setup-only-no-oidc03-proof",
                "provider_kind": "oidc",
                "provider_profile_id": profile["profile_id"],
                "metadata_digest": profile["metadata_digest"],
                "first_activated_at": now.isoformat(),
            }
            self.channels[channel] = connection
            providers.append(
                {
                    "connection": connection,
                    "profile": profile,
                    "credential_location": locations[channel],
                }
            )
        # Explicit platform approval is fixture setup, distinct from the active
        # connection snapshots. Production never infers approval from a connection.
        approved_profiles = {}
        for provider in providers:
            profile = provider["profile"]
            previous = approved_profiles.get(profile["profile_id"])
            assert previous is None or previous == profile
            approved_profiles[profile["profile_id"]] = json.loads(json.dumps(profile))
        self.settings["human_access"] = {
            "identity_max_age_seconds": 3600,
            "bootstrap_secret_ref": None,
            "local_binding_key_ref": {
                "namespace_ref": "control",
                "secret_name": "local-binding-key",
                "key": "key",
                "consumer_id": "local-authentication",
            },
            "permission_catalog_digest": hashlib.sha256(
                (contract_data / "current-human-access.json").read_bytes()
            ).hexdigest(),
            "approved_provider_profiles": list(approved_profiles.values()),
        }
        self.records = {
            "schema_version": 1,
            "tenants": [
                {
                    "tenant_id": t,
                    "slug": s,
                    "display_name": "Fixture company " + str(i),
                    "authorization_revision": 1,
                }
                for i, (t, s) in enumerate(
                    ((self.tenant, self.slug), (self.other_tenant, self.other_slug))
                )
            ],
            "identity_providers": providers,
            "principals": [
                self.principal_record(self.person, self.subject, "a"),
                self.principal_record(self.person_b, self.subject_b, "b"),
            ],
            "groups": [],
            "group_memberships": [],
            "role_assignments": [],
        }
        if self.case == "sensitive-account-switch":
            self.records["principals"].append(
                self.principal_record(
                    "person-" + uuid.uuid4().hex,
                    self.subject_b,
                    "a",
                )
            )
        if self.case.startswith("null-client"):
            group = "group-" + uuid.uuid4().hex
            self.records["groups"] = [
                {
                    "tenant_id": self.tenant,
                    "group_id": group,
                    "name": "Fixture administrators",
                    "owner_scope": {"application_project_id": None},
                    "revision": 1,
                }
            ]
            self.records["group_memberships"] = [
                {
                    "tenant_id": self.tenant,
                    "group_id": group,
                    "user_id": self.person,
                    "revision": 1,
                }
            ]
            self.records["role_assignments"] = [
                {
                    "tenant_id": self.tenant,
                    "assignment_id": "assignment-" + uuid.uuid4().hex,
                    "group_id": group,
                    "role_id": "tenant-administrator",
                    "scope": {"application_project_id": None},
                    "revision": 1,
                }
            ]
        seed_identity_fixture(
            self.database.migration_urls, self.records, bindings=self.database.bindings
        )
        with self.database.connect(runtime=True) as runtime_db:
            observed_role = runtime_db.execute(
                "SELECT current_user,current_database(),rolsuper,rolbypassrls "
                "FROM pg_roles WHERE rolname=current_user"
            ).fetchone()
            assert observed_role == (
                self.database.bindings["application"]["runtime_role"],
                "application_db",
                False,
                False,
            )
            assert observed_role[0] != self.database.bindings["application"]["owner_role"]
        if self.case == "sensitive-atomic-storage-failure":
            self.install_storage_fault()
        base.write_json(
            self.directory / "fixture.json",
            {
                "issuer": self.issuer,
                "keys": [base.jwk(self.keys[0], "login-key")],
                "connections": [
                    dict(channel=channel, **value) for channel, value in self.channels.items()
                ],
            },
        )
        assert self.sessions() == [] and self.transactions() == 0
        self.observe_lifecycle()
        self.log_observer = PrivateLogObserver()
        logging.getLogger().addHandler(self.log_observer)
        self.session_key = secrets.token_bytes(32)
        app = create_app(
            {
                "deployment_id": "owned-oidc-login-runtime",
                "public_origin": self.origin,
                "contracts_dir": str(PROJECT / "docs/contracts"),
                "database_urls": {"application_db": self.database.runtime_urls["application_db"]},
                "database_binding": self.database.bindings["application"],
                "session_secret": self.session_key,
                **self.settings,
            },
            oidc_http=None,
            resolve_host=None,
            cancel_event=self.cancel_event,
        )
        self.server = uvicorn.Server(
            uvicorn.Config(
                app,
                host="127.0.0.1",
                access_log=False,
                log_config=None,
                log_level="critical",
                ssl_certfile=str(ROOT / "api.pem"),
                ssl_keyfile=str(ROOT / "api-key.pem"),
                limit_concurrency=64,
                timeout_graceful_shutdown=5,
                proxy_headers=False,
                workers=1,
            )
        )
        self.thread = threading.Thread(
            target=self.server.run, kwargs={"sockets": [self.listener]}, daemon=True
        )
        self.thread.start()
        self.tls = ssl.create_default_context(cafile=str(ROOT / "ca.pem"))
        self.client = self.new_browser()
        deadline = time.monotonic() + 15
        while True:
            assert self.thread.is_alive(), "API exited before readiness"
            try:
                response = self.client.get("/v1/session")
                assert response.status_code == 401
                break
            except httpx.TransportError:
                if time.monotonic() >= deadline:
                    raise base.OIDCSetupError("API readiness failed") from None
                time.sleep(0.05)
        self.connections_before = base.connection_totals()
        self.initial_principals = self.principals()
        self.initial_grants = self.grants()
        assert self.database.observe(
            "SELECT authorization_revision FROM aep.tenants WHERE tenant_id=%s",
            (self.tenant,),
        ) == [(1,)]
        assert self.database.observe(
            "SELECT authorization_revision FROM aep.principals WHERE tenant_id=%s AND principal_id=%s",
            (self.tenant, self.person),
        ) == [(7,)]
        self.stages.append("frozen")
        self.frozen = True
        return self

    def principal_record(self, person, subject, channel):
        connection = self.channels[channel]
        return {
            "tenant_id": connection["tenant_id"],
            "principal_id": person,
            "identity_provider_id": connection["identity_provider_id"],
            "issuer": connection["issuer"],
            "subject": subject,
            "email": self.email_for(channel),
            "display_name": "Fixture person",
            "access_state": "active",
            "authorization_revision": 7 if person == self.person else 1,
        }

    def expected_principal_revision(self, tenant, principal):
        # Seeded identities retain independently declared fixture revisions.
        # For a product-created identity, compare session metadata with its
        # authoritative principal row; the contract permits revision zero.
        seeded = [row for row in self.initial_principals if row[:2] == (tenant, principal)]
        if seeded:
            assert len(seeded) == 1
            return seeded[0][7]
        current = [row for row in self.principals() if row[:2] == (tenant, principal)]
        assert len(current) == 1 and type(current[0][7]) is int and current[0][7] >= 0
        return current[0][7]

    def email_for(self, channel):
        if self.case in {
            "same-email-connections",
            "same-email-tenants",
            "new-subject-no-email-link",
            "claim-grants-ignored",
        }:
            return "same-display@example.invalid"
        return "person-" + channel + "@example.invalid"

    def new_browser(self):
        value = super().new_browser()
        self.browsers.append(value)
        return value

    def request(self, browser, method, path, **kwargs):
        response = browser.request(method, path, **kwargs)
        # Retain only in memory until redaction checks. Never put these bytes in
        # diagnostics, exceptions, pytest parameters or child reports.
        self.responses.append((response.content, dict(response.headers)))
        assert response.headers.get("cache-control") == "no-store"
        return response

    def start_flow(self, channel="a", *, browser=None, purpose="login", extra=None, tenant=None):
        browser = browser or self.client
        connection = self.channels[channel]
        slug = self.other_slug if connection["tenant_id"] == self.other_tenant else self.slug
        query = {
            "tenant": tenant or slug,
            "connection_id": connection["identity_provider_id"],
            "purpose": purpose,
        }
        if extra:
            query.update(extra)
        before = datetime.now(UTC)
        response = self.request(browser, "GET", "/auth/login", params=query)
        if response.status_code == 303:
            parsed = parse_qs(urlsplit(response.headers["location"]).query, strict_parsing=True)
            self.started_requests[parsed["state"][0]] = (before, datetime.now(UTC))
            self.assert_transaction_revision(
                parsed["state"][0],
                browser=browser,
                channel=channel,
                purpose=purpose,
            )
        return response

    def assert_transaction_revision(self, state, *, browser, channel, purpose):
        """Non-intervening observation of the existing sealed DB envelope.

        This uses the original delivered seal format and fixture-owned runtime
        key directly with cryptography, never the production unseal function.
        No decoded nonce/verifier/payload is printed or retained in evidence.
        """
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        connection = self.channels[channel]
        state_hash = hashlib.sha256(state.encode()).hexdigest()
        rows = self.database.observe(
            "SELECT tenant_id,identity_provider_id,provider_revision,payload "
            "FROM aep.oidc_transactions WHERE state_hash=%s",
            (state_hash,),
        )
        assert len(rows) == 1
        tenant, provider, revision, sealed = rows[0]
        assert (tenant, provider, revision) == (
            connection["tenant_id"],
            connection["identity_provider_id"],
            1,
        )
        assert isinstance(sealed, str) and 28 <= len(sealed) <= 16384
        encrypted = base64.b64decode(sealed, altchars=b"-_", validate=True)
        plaintext = AESGCM(self.session_key).decrypt(
            encrypted[:12],
            encrypted[12:],
            b"login-transaction",
        )

        def closed_pairs(pairs):
            value = {}
            for key, item in pairs:
                assert key not in value
                value[key] = item
            return value

        payload = json.loads(plaintext, object_pairs_hook=closed_pairs)
        assert isinstance(payload, dict) and set(payload) == TRANSACTION_FIELDS
        assert payload["purpose"] == purpose
        assert payload["tenant_id"] == tenant and payload["provider_id"] == provider
        assert (
            type(payload["provider_revision"]) is int and payload["provider_revision"] == revision
        )
        if purpose == "login":
            # Identity is unresolved until the signed callback. A tenant1 or
            # guessed principal7 value here would itself invent authority.
            assert payload["authorization_revision"] is None
            assert payload["predecessor"] is None
        else:
            assert purpose == SENSITIVE
            assert type(payload["authorization_revision"]) is int
            assert payload["authorization_revision"] == 7
            predecessor_cookie = browser.cookies.get(SESSION_COOKIE)
            assert isinstance(predecessor_cookie, str) and predecessor_cookie
            assert payload["predecessor"] == {
                "principal_id": self.person,
                "session_id": hashlib.sha256(predecessor_cookie.encode()).hexdigest(),
                "issuer": self.issuer,
                "subject": self.subject,
            }
        del plaintext, payload

    def issue(
        self,
        response,
        *,
        channel="a",
        purpose="login",
        changes=None,
        remove=(),
        wrong_key=False,
        ambiguous=False,
        barrier=False,
    ):
        import jwt
        from cryptography.hazmat.primitives.asymmetric import rsa

        connection = self.channels[channel]
        assert response.status_code == 303
        location = urlsplit(response.headers["location"])
        assert (
            location.scheme + "://" + location.netloc + location.path
            == connection["issuer"] + "/authorize"
        )
        assert not location.fragment
        query = parse_qs(location.query, strict_parsing=True)
        assert query["response_type"] == ["code"]
        assert query["client_id"] == [connection["client_id"]]
        assert query["redirect_uri"] == [connection["redirect_uri"]]
        assert query["code_challenge_method"] == ["S256"]
        assert query["scope"] == ["openid profile email"]
        assert query["max_age"] == ["0" if purpose == SENSITIVE else "3600"]
        assert all(
            len(query[name]) == 1 and len(query[name][0]) >= 32
            for name in ("state", "nonce", "code_challenge")
        )
        now = int(time.time())
        claims = {
            "iss": connection["issuer"],
            "aud": connection["client_id"],
            "sub": self.subject if channel == "a" else self.subject_b,
            "nonce": query["nonce"][0],
            "iat": now,
            "exp": now + 600,
            "auth_time": now,
            "email": self.email_for(channel),
            "name": "Fixture person",
        }
        claims.update(changes or {})
        for name in remove:
            claims.pop(name, None)
        key = (
            rsa.generate_private_key(public_exponent=65537, key_size=2048)
            if wrong_key
            else self.keys[0]
        )
        token = jwt.encode(claims, key, algorithm="RS256", headers={"kid": "login-key"})
        code = uuid.uuid4().hex
        self.issued_tokens.append(token)
        self.issued_codes.append(code)
        base.write_json(
            self.directory / (code + ".json"),
            {
                "id_token": token,
                "channel": channel,
                "challenge": query["code_challenge"][0],
                "redirect_uri": query["redirect_uri"][0],
                "ambiguous": ambiguous,
                "barrier": barrier,
            },
        )
        return {"state": query["state"][0], "code": code, "iss": connection["issuer"]}, claims

    def finish(self, callback, *, channel="a", browser=None):
        return self.request(
            browser or self.client,
            "GET",
            "/auth/callback/" + self.channels[channel]["identity_provider_id"],
            params=callback,
        )

    def ordinary(self, channel="a", *, browser=None, changes=None, remove=()):
        browser = browser or self.client
        redirect = self.start_flow(channel, browser=browser)
        callback, claims = self.issue(redirect, channel=channel, changes=changes, remove=remove)
        response = self.finish(callback, channel=channel, browser=browser)
        assert response.status_code == 303 and response.headers["location"] == "/"
        view = self.request(browser, "GET", "/v1/session")
        assert view.status_code == 200
        visible = view.json()
        token = browser.cookies.get(SESSION_COOKIE)
        assert isinstance(token, str) and token
        session_hash = hashlib.sha256(token.encode()).hexdigest()
        persisted = [row for row in self.sessions() if row[1] == session_hash]
        assert len(persisted) == 1
        metadata = persisted[0][7]
        assert set(metadata) == AUTH_METADATA_FIELDS and metadata[PROOF_KEY] is None
        assert type(metadata["authorization_revision"]) is int
        assert metadata["authorization_revision"] == self.expected_principal_revision(
            visible["tenant_id"], visible["principal_id"]
        )
        return visible, callback, claims

    def principals(self):
        return self.database.observe(
            "SELECT tenant_id,principal_id,identity_provider_id,issuer,subject,email,access_state,authorization_revision "
            "FROM aep.principals WHERE tenant_id IN (%s,%s) ORDER BY tenant_id,principal_id",
            (self.tenant, self.other_tenant),
        )

    def sessions(self):
        return self.database.observe(
            "SELECT tenant_id,session_hash,principal_id,identity_provider_id,provider_revision,revoked,expires_at,authentication_metadata "
            "FROM aep.sessions WHERE tenant_id IN (%s,%s) ORDER BY session_hash",
            (self.tenant, self.other_tenant),
        )

    def grants(self):
        return tuple(
            self.database.observe(
                "SELECT row_to_json(t) FROM aep."
                + table
                + " t WHERE tenant_id IN (%s,%s) ORDER BY row_to_json(t)::text",
                (self.tenant, self.other_tenant),
            )
            for table in ("groups", "group_memberships", "role_assignments")
        )

    def token_count(self):
        return sum(row["event"] == "token" for row in login_events(self.case))

    def assert_denial(
        self, response, *, prior_sessions=None, token_count=None, statuses=(400, 401, 403)
    ):
        assert response.status_code in statuses, "wrong failure boundary"
        body = response.json()
        assert body["status"] == response.status_code
        assert body["code"] in {
            "invalid_input",
            "unauthenticated",
            "forbidden",
            "dependency_unavailable",
            "internal_error",
        }
        assert not any(SESSION_COOKIE + "=" in h for h in response.headers.get_list("set-cookie"))
        if prior_sessions is not None:
            assert self.sessions() == prior_sessions
        if token_count is not None:
            assert self.token_count() == token_count
        assert base.count(self.case, "http", "undeclared") == 0

    def expire(self, callback):
        state_hash = hashlib.sha256(callback["state"].encode()).hexdigest()
        rows = self.database.observe(
            "SELECT expires_at FROM aep.oidc_transactions WHERE state_hash=%s",
            (state_hash,),
        )
        assert len(rows) == 1
        remaining = (rows[0][0] - datetime.now(UTC)).total_seconds()
        assert 0 < remaining <= 301
        time.sleep(remaining + 0.1)
        assert datetime.now(UTC) >= rows[0][0]

    def no_session_authority(self, view):
        assert view["access_state"] == "awaiting_assignment"
        assert view["governance_permissions"] == [] and view["project_permissions"] is None
        assert self.grants() == self.initial_grants

    def install_storage_fault(self):
        """Fixture-only failure, installed before any graded transition.

        nextval is intentionally not rolled back. The SELECT-only observer can
        therefore prove this exact refusal fired; a different500 cannot pass.
        The fixed tenant guard prevents this fixture affecting any other case.
        """
        from psycopg import sql

        assert not self.frozen and re.fullmatch(r"tenant-[0-9a-f]{32}", self.tenant)
        body = (
            "BEGIN IF NEW.tenant_id = "
            + sql.Literal(self.tenant).as_string()
            + " AND NEW.authentication_metadata->'sensitive_authentication_proof' IS NOT NULL "
            "AND NEW.authentication_metadata->'sensitive_authentication_proof' <> 'null'::jsonb THEN "
            "IF TG_OP='UPDATE' AND OLD.authentication_metadata->'sensitive_authentication_proof' "
            "IS NOT DISTINCT FROM NEW.authentication_metadata->'sensitive_authentication_proof' THEN RETURN NEW; END IF; "
            "IF nextval('aep.login_oracle_fault_hits')>=2 THEN "
            "RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='declared fixture storage refusal'; "
            "END IF; END IF; RETURN NEW; END;"
        )
        with self.database.connect() as db:
            db.execute("CREATE SEQUENCE aep.login_oracle_fault_hits")
            db.execute(
                sql.SQL(
                    "CREATE FUNCTION aep.login_oracle_refuse_proof() RETURNS trigger LANGUAGE plpgsql "
                    "SECURITY DEFINER SET search_path=pg_catalog,aep AS {}"
                ).format(sql.Literal(body))
            )
            db.execute(
                "CREATE TRIGGER login_oracle_refuse_proof BEFORE INSERT OR UPDATE ON aep.sessions "
                "FOR EACH ROW EXECUTE FUNCTION aep.login_oracle_refuse_proof()"
            )
        assert self.database.observe("SELECT is_called FROM aep.login_oracle_fault_hits") == [
            (False,)
        ]

    def proof_transition(
        self, *, browser, before, callback, claims, response, old_cookie, old_csrf
    ):
        assert response.status_code == 303 and response.headers["location"] == "/"
        token = browser.cookies.get(SESSION_COOKIE)
        assert isinstance(token, str) and token and token != old_cookie
        after = self.sessions()
        assert len(after) == len(before) + 1
        predecessor_hash = hashlib.sha256(old_cookie.encode()).hexdigest()
        successor_hash = hashlib.sha256(token.encode()).hexdigest()
        predecessors = [row for row in after if row[1] == predecessor_hash]
        successors = [row for row in after if row[1] == successor_hash]
        assert len(predecessors) == len(successors) == 1
        old, new = predecessors[0], successors[0]
        assert old[5] is True and new[5] is False
        assert old[7][PROOF_KEY] is None
        assert new[:1] == (self.tenant,) and new[2:5] == (self.person, self.provider, 1)
        assert set(new[7]) == AUTH_METADATA_FIELDS
        assert type(new[7]["authorization_revision"]) is int
        assert new[7]["authorization_revision"] == 7
        assert new[7]["recovery_generation"] == self.generation
        proof = new[7][PROOF_KEY]
        assert isinstance(proof, dict) and set(proof) == PROOF_FIELDS
        assert isinstance(proof["proof_id"], str) and 1 <= len(proof["proof_id"]) <= 512
        assert proof["purpose"] == SENSITIVE and proof["evidence_kind"] == "oidc_auth_time"
        assert proof["transaction_id"] == hashlib.sha256(callback["state"].encode()).hexdigest()
        assert proof["session_id"] == successor_hash
        assert proof["tenant_id"] == self.tenant and proof["principal_id"] == self.person
        assert proof["provider_id"] == self.provider and type(proof["provider_revision"]) is int
        assert proof["provider_revision"] == 1
        assert type(proof["authorization_revision"]) is int and proof["authorization_revision"] == 7
        assert proof["recovery_generation"] == self.generation
        start, authenticated, verified, expiry = (
            _stamp(proof[name])
            for name in ("transaction_started_at", "authenticated_at", "verified_at", "expires_at")
        )
        start_before, start_after = self.started_requests[callback["state"]]
        assert start_before - timedelta(seconds=1) <= start <= start_after
        assert authenticated == datetime.fromtimestamp(claims["auth_time"], UTC)
        assert start <= verified <= datetime.now(UTC)
        assert start - timedelta(seconds=60) <= authenticated <= verified + timedelta(seconds=60)
        assert (verified - authenticated).total_seconds() < 300
        assert expiry == min(
            authenticated + timedelta(seconds=300), verified + timedelta(seconds=300), new[6]
        )
        current = self.request(browser, "GET", "/v1/session")
        assert current.status_code == 200
        view = current.json()
        assert view["principal_id"] == self.person and view["identity_provider_id"] == self.provider
        assert view["csrf_token"] != old_csrf
        assert PROOF_KEY not in view and "recovery_generation" not in view
        with self.new_browser() as stale:
            stale.cookies.set(SESSION_COOKIE, old_cookie)
            assert self.request(stale, "GET", "/v1/session").status_code == 401
        assert self.principals() == self.initial_principals
        assert self.grants() == self.initial_grants
        return proof

    def assert_custody(self):
        """Inspect observed bytes without persisting or printing any material."""
        observations = self.custody.observations()
        assert observations and all(
            method == "GET" and status == 200 for method, _path, status in observations
        )
        admitted = {
            "/api/v1/namespaces/"
            + item["credential_location"]["namespace"]
            + "/secrets/"
            + item["credential_location"]["name"]
            for item in self.records["identity_providers"]
        }
        assert all(path in admitted for _method, path, _status in observations)
        assert {path for _method, path, _status in observations} == admitted
        secrets_to_check = [path.read_bytes() for path in self.custody.redaction_files()]
        secrets_to_check += [value.encode() for value in self.issued_tokens + self.issued_codes]
        assert all(secrets_to_check)
        self.redaction_needles = tuple(secrets_to_check)
        # Read every current application base-table row, not just a selected
        # credential column: journals/outboxes must not become secret custody.
        tables = self.database.observe(
            "SELECT table_name FROM information_schema.tables WHERE table_schema='aep' "
            "AND table_type='BASE TABLE' ORDER BY table_name"
        )
        for (table,) in tables:
            assert re.fullmatch(r"[a-z_][a-z0-9_]*", table)
            rows = self.database.observe("SELECT row_to_json(t)::text FROM aep." + table + " t")
            for (row,) in rows:
                content = row.encode()
                assert all(secret not in content for secret in secrets_to_check)
        columns = self.database.observe(
            "SELECT column_name FROM information_schema.columns WHERE table_schema='aep' "
            "AND table_name='identity_providers'"
        )
        assert ("credential_ciphertext",) not in columns
        assert ("credential_location",) in columns
        for body, headers in self.responses:
            rendered = body + json.dumps(headers, sort_keys=True).encode()
            assert all(secret not in rendered for secret in secrets_to_check)
        safe_events = json.dumps(login_events(self.case), sort_keys=True).encode()
        assert all(secret not in safe_events for secret in secrets_to_check)
        assert self.log_observer is not None and not self.log_observer.overflow
        assert all(
            secret not in row for row in self.log_observer.rows for secret in secrets_to_check
        )

    def close(self):
        failures = []
        for browser in self.browsers:
            try:
                browser.close()
            except BaseException as exc:
                failures.append(type(exc).__name__)
        self.browsers.clear()
        try:
            super().close()
        except BaseException as exc:
            failures.append(type(exc).__name__)
        if self.custody is not None:
            try:
                self.custody.close()
            except BaseException as exc:
                failures.append(type(exc).__name__)
        if self.log_observer is not None:
            logging.getLogger().removeHandler(self.log_observer)
            if self.log_observer.overflow or any(
                needle in row for row in self.log_observer.rows for needle in self.redaction_needles
            ):
                failures.append("secret-egress-or-observer-bound")
            self.log_observer.close()
            self.log_observer.rows.clear()
        self.redaction_needles = ()
        if self.frozen and self.resolver_lifecycle != ["created", "closed"]:
            failures.append("resolver-lifespan")
        if failures:
            raise base.OIDCCleanupError("owned login cleanup did not reconcile") from None


def public_options(world):
    response = world.request(
        world.client, "GET", "/auth/tenant-connections", params={"tenant": world.slug}
    )
    assert response.status_code == 200
    expected = sorted(
        (
            {"connection_id": row["identity_provider_id"], "display_name": row["display_name"]}
            for row in world.channels.values()
            if row["tenant_id"] == world.tenant
        ),
        key=lambda row: row["connection_id"],
    )
    actual = response.json()
    assert set(actual) == {"connections"}
    assert sorted(actual["connections"], key=lambda row: row["connection_id"]) == expected
    assert len(actual["connections"]) <= 10
    assert all(len(row["display_name"]) <= 120 for row in actual["connections"])
    assert world.sessions() == [] and world.transactions() == 0 and world.token_count() == 0
    assert base.connection_totals() == world.connections_before
    assert world.custody.observations() == ()


def identity_cases(world):
    case = world.case
    if case in {"two-connections", "shared-issuer", "same-email-connections", "same-email-tenants"}:
        browsers = [world.client, world.new_browser()]
        values = [
            world.ordinary(channel, browser=browser)[0]
            for channel, browser in zip(("a", "b"), browsers, strict=True)
        ]
        assert [view["principal_id"] for view in values] == [world.person, world.person_b]
        assert [view["identity_provider_id"] for view in values] == [
            world.provider,
            world.provider_b,
        ]
        assert [view["tenant_id"] for view in values] == [
            world.channels["a"]["tenant_id"],
            world.channels["b"]["tenant_id"],
        ]
        assert len(world.sessions()) == 2 and world.principals() == world.initial_principals
        assert world.grants() == world.initial_grants
        assert [row["channel"] for row in login_events(case) if row["event"] == "consumed"] == [
            "a",
            "b",
        ]
        if case == "shared-issuer":
            assert world.issuer == world.issuer_b
            assert world.channels["a"]["client_id"] != world.channels["b"]["client_id"]
    else:
        subject = "fresh-subject-" + uuid.uuid4().hex
        changes = {"sub": subject}
        if case == "claim-grants-ignored":
            changes.update(
                roles=["tenant-administrator"],
                groups=["administrators"],
                permissions=["tenant.federation.manage"],
            )
        remove = ("email",) if case == "missing-email" else ()
        view, _, _ = world.ordinary(changes=changes, remove=remove)
        world.no_session_authority(view)
        assert view["principal_id"] not in {world.person, world.person_b}
        added = [row for row in world.principals() if row not in world.initial_principals]
        assert len(added) == 1
        row = added[0]
        assert row[:1] == (world.tenant,) and row[2:5] == (world.provider, world.issuer, subject)
        assert row[1] == view["principal_id"] and row[6] == "awaiting_assignment"
        assert type(row[7]) is int and row[7] >= 0
        if case == "missing-email":
            assert row[5] == ""
        else:
            assert row[5] == "same-display@example.invalid"
        # A second fresh code resolves exactly this product-created principal.
        with world.new_browser() as other:
            repeat, _, _ = world.ordinary(browser=other, changes=changes, remove=remove)
            assert repeat["principal_id"] == view["principal_id"]
        assert len(world.principals()) == len(world.initial_principals) + 1
    for row in world.sessions():
        assert set(row[7]) == AUTH_METADATA_FIELDS and row[7][PROOF_KEY] is None
        assert type(row[7]["authorization_revision"]) is int
        assert (
            row[7]["authorization_revision"] == world.expected_principal_revision(row[0], row[2])
            and row[7]["recovery_generation"] == world.generation
        )


def reservation_case(world):
    view, _, _ = world.ordinary()
    assert "tenant.federation.manage" in view["governance_permissions"]
    before_sessions = world.sessions()
    before_principals, before_grants = world.principals(), world.grants()
    before_provider = base.connection_totals()
    before_custody = world.custody.observations()
    base_path = "/v1/tenants/" + world.tenant + "/access/identity-providers"
    headers = mutation_headers(world, view)
    command = {
        "display_name": "Reserved fixture callback",
        "entra_directory_id": None,
        "client_id": None,
        "provider_kind": "oidc",
        "provider_profile_id": world.channels["a"]["provider_profile_id"],
        "issuer": world.issuer,
    }
    response = world.request(world.client, "POST", base_path, headers=headers, json=command)
    assert response.status_code == 200
    connection = response.json()
    identifier = connection["identity_provider_id"]
    assert isinstance(identifier, str) and re.fullmatch(r"[A-Za-z0-9_-]+", identifier)
    assert identifier not in {world.provider, world.provider_b}
    assert connection["tenant_id"] == world.tenant
    assert connection["client_id"] is None and connection["state"] == "draft"
    assert connection["active_revision"] is None and connection["first_activated_at"] is None
    assert connection["redirect_uri"] == world.origin + "/auth/callback/" + identifier
    assert connection["credential"]["status"] == "absent"
    assert connection["credential"]["credential_generation"] == 0
    assert connection["provider_profile_id"] == command["provider_profile_id"]
    assert connection["issuer"] == world.issuer
    read = world.request(world.client, "GET", base_path + "/" + identifier)
    assert read.status_code == 200 and read.json() == connection
    if world.case == "null-client-draft-revision":
        for client in ("new-fixture-client", None):
            revision = {
                "display_name": "Revised fixture callback",
                "client_id": client,
                "expected_revision": connection["revision"],
                "provider_profile_id": command["provider_profile_id"],
            }
            response = world.request(
                world.client,
                "POST",
                base_path + "/" + identifier + "/draft",
                headers={**headers, "Idempotency-Key": uuid.uuid4().hex},
                json=revision,
            )
            assert response.status_code == 200
            updated = response.json()
            assert updated["revision"] == connection["revision"] + 1
            assert updated["client_id"] == client and updated["state"] == "draft"
            assert updated["first_activated_at"] is None and updated["active_revision"] is None
            assert updated["redirect_uri"] == connection["redirect_uri"]
            connection = updated
    for path, query in (
        ("/auth/login", {"tenant": world.slug, "connection_id": identifier}),
        (
            "/auth/callback/" + identifier,
            {"code": uuid.uuid4().hex, "state": uuid.uuid4().hex, "iss": world.issuer},
        ),
    ):
        denial = world.request(world.client, "GET", path, params=query)
        world.assert_denial(denial, prior_sessions=before_sessions)
    assert world.transactions() == 0
    assert world.principals() == before_principals and world.grants() == before_grants
    assert base.connection_totals() == before_provider
    assert world.custody.observations() == before_custody
    options = world.request(
        world.client, "GET", "/auth/tenant-connections", params={"tenant": world.slug}
    )
    assert identifier not in {row["connection_id"] for row in options.json()["connections"]}


def ordinary_negative(world):
    case = world.case.removeprefix("shared-issuer-")
    before = world.sessions()
    if case in {"tenant-substitution", "connection-required"}:
        query = {"tenant": world.other_slug, "connection_id": world.provider}
        if case == "connection-required":
            query = {"tenant": world.slug}
        response = world.request(world.client, "GET", "/auth/login", params=query)
        world.assert_denial(response, prior_sessions=before, token_count=0)
        assert world.transactions() == 0
        assert base.connection_totals() == world.connections_before
        assert world.custody.observations() == ()
        return
    redirect = world.start_flow()
    changes, remove = {}, ()
    if case == "invalid-audience":
        changes["aud"] = "different-client"
    if case == "invalid-token-issuer":
        changes["iss"] = world.issuer_b
    if case == "invalid-nonce":
        changes["nonce"] = "not-the-bound-nonce"
    if case == "invalid-subject":
        changes["sub"] = ""
    if case == "expired-id-token":
        changes["exp"] = int(time.time()) - 120
    if case == "invalid-authorized-party":
        changes.update(aud=["client-a", "another-audience"], azp="another-audience")
    callback, _ = world.issue(
        redirect, changes=changes, remove=remove, wrong_key=case == "invalid-signature"
    )
    browser, channel, expected_tokens = world.client, "a", 0
    if case == "callback-substitution":
        channel = "b"
    if case == "state-substitution":
        other = world.new_browser()
        other_callback, _ = world.issue(world.start_flow("b", browser=other), channel="b")
        callback["state"] = other_callback["state"]
    if case == "browser-substitution":
        browser = world.new_browser()
    if case == "response-issuer-substitution":
        callback["iss"] = world.issuer_b
    if case == "purpose-substitution":
        callback["purpose"] = SENSITIVE
    if case == "client-code-substitution":
        other = world.new_browser()
        other_callback, _ = world.issue(world.start_flow("b", browser=other), channel="b")
        callback["code"] = other_callback["code"]
        expected_tokens = 1
    if case == "expired-transaction":
        world.expire(callback)
    if case == "callback-replay":
        first = world.finish(callback)
        assert first.status_code == 303
        before = world.sessions()
        assert len(before) == 1
        expected_tokens = 1
    if case.startswith("invalid-") or case == "expired-id-token":
        expected_tokens = 1
    response = world.finish(callback, channel=channel, browser=browser)
    world.assert_denial(response, prior_sessions=before, token_count=expected_tokens)
    assert world.principals() == world.initial_principals and world.grants() == world.initial_grants
    events = login_events(world.case)
    consumed = [row for row in events if row["event"] == "consumed"]
    destination = "shared" if world.case.startswith("shared-issuer") else "a"
    assert all(row["channel"] == destination for row in events if row["event"] == "token")
    if case == "client-code-substitution":
        assert consumed == []
        assert any(row["event"] == "invalid-client" for row in events)
    elif expected_tokens == 0:
        assert consumed == []


def sensitive_case(world):
    case = world.case
    if case == "sensitive-missing-session":
        response = world.start_flow(purpose=SENSITIVE)
        world.assert_denial(response, prior_sessions=[], token_count=0)
        assert world.transactions() == 0 and base.connection_totals() == world.connections_before
        return
    view, _, _ = world.ordinary()
    old_cookie = world.client.cookies.get(SESSION_COOKIE)
    old_csrf = view["csrf_token"]
    before = world.sessions()
    initial_token_count = world.token_count()
    assert initial_token_count == 1 and len(before) == 1
    assert before[0][7][PROOF_KEY] is None
    assert type(before[0][7]["authorization_revision"]) is int
    assert before[0][7]["authorization_revision"] == 7
    if case == "sensitive-atomic-storage-failure":
        # First genuine ceremony establishes a non-null predecessor proof. The
        # predeclared trigger allows exactly this first proof write and rejects
        # the next one, independently of the implementation's statement order.
        first_callback, first_claims = world.issue(
            world.start_flow(purpose=SENSITIVE), purpose=SENSITIVE
        )
        first_response = world.finish(first_callback)
        world.proof_transition(
            browser=world.client,
            before=before,
            callback=first_callback,
            claims=first_claims,
            response=first_response,
            old_cookie=old_cookie,
            old_csrf=old_csrf,
        )
        assert world.database.observe(
            "SELECT last_value,is_called FROM aep.login_oracle_fault_hits"
        ) == [(1, True)]
        view = world.request(world.client, "GET", "/v1/session").json()
        old_cookie = world.client.cookies.get(SESSION_COOKIE)
        old_csrf = view["csrf_token"]
        before = world.sessions()
        initial_token_count = world.token_count()
        assert initial_token_count == 2
        assert sum(row[7][PROOF_KEY] is not None for row in before) == 1
    before_connections = base.connection_totals()
    extra = {}
    purpose, channel, tenant = SENSITIVE, "a", None
    if case == "sensitive-pairing-rejected":
        extra["pairing"] = "opaque-unissued-pairing-" + uuid.uuid4().hex
    if case == "candidate-test-purpose-rejected":
        purpose = "federation_test"
    if case == "sensitive-connection-substitution":
        channel = "b"
    if case == "sensitive-tenant-substitution":
        tenant = world.other_slug
    redirect = world.start_flow(channel, purpose=purpose, tenant=tenant, extra=extra)
    early = {
        "sensitive-pairing-rejected",
        "candidate-test-purpose-rejected",
        "sensitive-connection-substitution",
        "sensitive-tenant-substitution",
    }
    if case in early:
        world.assert_denial(redirect, prior_sessions=before, token_count=initial_token_count)
        assert world.transactions() == 0 and base.connection_totals() == before_connections
        return
    changes, remove = {}, ()
    if case == "sensitive-account-switch":
        changes["sub"] = world.subject_b
    if case == "sensitive-unknown-subject":
        changes["sub"] = "never-existing-" + uuid.uuid4().hex
    if case == "sensitive-missing-auth-time":
        remove = ("auth_time",)
    if case == "sensitive-boolean-auth-time":
        changes["auth_time"] = True
    if case == "sensitive-old-auth-time":
        changes["auth_time"] = int(time.time()) - 121
    if case == "sensitive-future-auth-time":
        changes["auth_time"] = int(time.time()) + 121
    callback, claims = world.issue(
        redirect,
        purpose=SENSITIVE,
        changes=changes,
        remove=remove,
        ambiguous=case == "sensitive-ambiguous-exchange",
        barrier=case == "sensitive-predecessor-logout",
    )
    browser = world.new_browser() if case == "sensitive-browser-substitution" else world.client
    if case == "sensitive-expired-transaction":
        world.expire(callback)
    if case == "sensitive-provider-denial":
        callback.pop("code")
        callback.update(error="access_denied", error_description="controlled peer refusal")
    if case == "sensitive-predecessor-logout":
        predecessor = world.new_browser()
        predecessor.cookies.update(world.client.cookies)
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            pending = executor.submit(world.finish, callback)
            base.await_file(world.directory / "token-arrived", seconds=2)
            # Actual product logout while token exchange is in progress. This
            # also refuses a design that holds SQL locks across provider IO.
            logged_out = world.request(
                predecessor, "POST", "/auth/logout", headers=mutation_headers(world, view)
            )
            assert logged_out.status_code == 303 and logged_out.headers["location"] == "/"
            after_logout = world.sessions()
            assert len(after_logout) == 1 and after_logout[0][5] is True
            base.protected(world.directory / "release-token", b"release")
            response = pending.result(timeout=8)
        world.assert_denial(response, prior_sessions=after_logout, token_count=2)
        return
    if case == "sensitive-concurrent-callback":
        second = world.new_browser()
        second.cookies.update(world.client.cookies)
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
            futures = [
                executor.submit(world.finish, callback, browser=item)
                for item in (world.client, second)
            ]
            responses = [future.result(timeout=8) for future in futures]
        assert sorted(response.status_code for response in responses) == [303, 400]
        winner = 0 if responses[0].status_code == 303 else 1
        browser = (world.client, second)[winner]
        response = responses[winner]
        world.proof_transition(
            browser=browser,
            before=before,
            callback=callback,
            claims=claims,
            response=response,
            old_cookie=old_cookie,
            old_csrf=old_csrf,
        )
        assert world.token_count() == 2
        return
    response = world.finish(callback, browser=browser)
    if case in {"sensitive-success", "sensitive-replay", "sensitive-second-rotation"}:
        proof = world.proof_transition(
            browser=browser,
            before=before,
            callback=callback,
            claims=claims,
            response=response,
            old_cookie=old_cookie,
            old_csrf=old_csrf,
        )
        assert world.token_count() == 2
        if case == "sensitive-replay":
            stable = world.sessions()
            replay = world.finish(callback)
            world.assert_denial(replay, prior_sessions=stable, token_count=2)
        elif case == "sensitive-second-rotation":
            view2 = world.request(browser, "GET", "/v1/session").json()
            cookie2 = browser.cookies.get(SESSION_COOKIE)
            before2 = world.sessions()
            callback2, claims2 = world.issue(world.start_flow(purpose=SENSITIVE), purpose=SENSITIVE)
            response2 = world.finish(callback2)
            proof2 = world.proof_transition(
                browser=browser,
                before=before2,
                callback=callback2,
                claims=claims2,
                response=response2,
                old_cookie=cookie2,
                old_csrf=view2["csrf_token"],
            )
            assert proof2["proof_id"] != proof["proof_id"]
            assert proof2["session_id"] != proof["session_id"]
            assert world.token_count() == 3
        return
    no_exchange = {
        "sensitive-browser-substitution",
        "sensitive-expired-transaction",
        "sensitive-provider-denial",
    }
    expected = initial_token_count if case in no_exchange else initial_token_count + 1
    statuses = (400, 401, 403, 503) if case == "sensitive-ambiguous-exchange" else (400, 401, 403)
    if case == "sensitive-atomic-storage-failure":
        statuses = (500,)
        assert world.database.observe(
            "SELECT last_value,is_called FROM aep.login_oracle_fault_hits"
        ) == [(2, True)]
    world.assert_denial(response, prior_sessions=before, token_count=expected, statuses=statuses)
    assert world.principals() == world.initial_principals and world.grants() == world.initial_grants
    # Failure must preserve a usable predecessor, not merely its database row.
    assert world.client.cookies.get(SESSION_COOKIE) == old_cookie
    current = world.request(world.client, "GET", "/v1/session")
    assert current.status_code == 200 and current.json()["csrf_token"] == old_csrf
    if case == "sensitive-ambiguous-exchange":
        assert sum(row["event"] == "ambiguous" for row in login_events(case)) == 1
        # Replaying a consumed ambiguous transaction must never re-exchange.
        replay = world.finish(callback)
        world.assert_denial(replay, prior_sessions=before, token_count=2)


def run_oracle(world):
    world.stages.append("workflow")
    case = world.case
    if case == "public-options":
        public_options(world)
    elif case in {
        "two-connections",
        "shared-issuer",
        "same-email-connections",
        "same-email-tenants",
        "missing-email",
        "new-subject-no-email-link",
        "claim-grants-ignored",
    }:
        identity_cases(world)
    elif case.startswith("null-client"):
        reservation_case(world)
    elif case.startswith("sensitive-") or case == "candidate-test-purpose-rejected":
        sensitive_case(world)
    elif case == "credential-custody":
        first = world.ordinary()[0]
        assert first["principal_id"] == world.person
        with world.new_browser() as other:
            assert world.ordinary("b", browser=other)[0]["principal_id"] == world.person_b
        world.assert_custody()
    else:
        ordinary_negative(world)
    assert world.grants() == world.initial_grants
    assert base.count(case, "http", "undeclared") == 0
    assert base.count(case, "http", role="decoy") == 0
    world.stages.append("observed")


# Adapt this isolated fixture module's protocol, never the retained source or
# product objects. Original OIDC-02 imports instantiate their separate module.
assert len(_OLD_CASES) == 33
base.CASE_IDS = CASE_IDS
base.LABEL = "aep.oidc-login.owner"
base.case_id_from_host = case_id_from_host
base.AuthorityHandler = LoginAuthority
base.World = LoginWorld
base.run_oracle = run_oracle


if __name__ == "__main__":
    base.child_main()
