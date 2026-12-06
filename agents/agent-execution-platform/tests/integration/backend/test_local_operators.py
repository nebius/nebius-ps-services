"""Private local-operator transitions over owned PostgreSQL and HTTPS custody.

No public login, Kubernetes RBAC, external denial tail or restore qualification.
Fault controls explicitly mutate only the isolated fixture's private platform.
Run with --assert=plain: protected factors must never enter failure introspection.
"""

import asyncio
import base64
import hashlib
import hmac
import json
import secrets
import socket
import ssl
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import psycopg
import pytest
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.twofactor.hotp import HOTP
from psycopg import sql
from tests.fixtures.foundation import DatabaseFixture, protected_file
from tests.fixtures.lifecycle_identity import Issuer

from ai_support.contracts import canonical_json
from ai_support.db.migrate import migrate
from ai_support.db.pool import DomainPool
from ai_support.local_operators import service
from ai_support.local_operators.authentication import LocalAuthentication
from ai_support.local_operators.custody import CustodyUnknown, LocalCustody
from ai_support.local_operators.inputs import (
    EnrollmentInputs,
    LocalOperatorError,
    RuntimeScope,
    protected_read,
)
from ai_support.local_operators.service import LocalOperators
from ai_support.login_credentials import KubernetesCredentialResolver, KubernetesRuntime
from ai_support.login_freshness import PinnedRecoveryGeneration

pytestmark = pytest.mark.local_network
ROOT = Path(__file__).resolve().parents[3]
TABLES = (
    "local_platforms",
    "local_operators",
    "local_enrollments",
    "local_challenges",
    "local_attempts",
    "local_buckets",
    "local_sessions",
    "local_audit",
    "local_outbox",
    "local_denials",
)
SPAWNED_OWNERS = []


def reserve_in_process(path):
    """Protected fixture input; argv and output contain no credential values."""
    values = json.loads(protected_read(Path(path)))
    resolver = KubernetesCredentialResolver(KubernetesRuntime(**values["runtime"]))
    pool = DomainPool(values["binding"], values["url"])
    owner = None
    count = 0
    try:
        pool.open()
        owner = LocalAuthentication(
            RuntimeScope(**values["scope"]),
            pool,
            LocalCustody(resolver),
            bytes.fromhex(values["key"]),
        )
        assert sys.stdin.buffer.read(1) == bytes([1])
        for _ in range(5):
            try:
                with owner._transaction() as (connection, _):
                    owner._reserve(
                        connection,
                        uuid.uuid4().hex,
                        "cross-process-account",
                        "password",
                        "cross-process-ip",
                    )
                    count += 1
            except LocalOperatorError:
                pass
        print(count)
    finally:
        if owner is not None:
            owner.close()
        pool.close()
        asyncio.run(resolver.close())


class SecretServer:
    """Only physical Secret custody; never enrolls an operator or supplies a session."""

    def __init__(self, directory, namespace):
        self.directory, self.namespace = directory, namespace
        issuer = Issuer(directory)
        certificate, key, _, _ = issuer.issue(server=True)
        self.ca_file = issuer.path
        self.token_file = directory / "service-account-token"
        protected_file(self.token_file, secrets.token_urlsafe(32).encode())
        self.objects, self.events = {}, []
        self.lock = threading.Lock()
        self.drop_next_post = False
        self.before_request = None
        self.server = self.thread = None
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_GET(self):
                self.respond()

            def do_POST(self):
                self.respond()

            def respond(self):
                self.connection.settimeout(5)
                authorized = hmac.compare_digest(
                    self.headers.get("Authorization", ""),
                    "Bearer " + outer.token_file.read_text(),
                )
                collection = "/api/v1/namespaces/" + outer.namespace + "/secrets"
                if not authorized or not self.path.startswith(collection):
                    self.send_error(403)
                    return
                if outer.before_request is not None:
                    outer.before_request(self.command)
                with outer.lock:
                    outer.events.append((self.command, self.path))
                    if self.command == "POST":
                        length = self.headers.get_all("Content-Length", [])
                        if (
                            len(length) != 1
                            or not length[0].isdigit()
                            or not 0 < int(length[0]) <= 65536
                        ):
                            self.send_error(400)
                            return
                        value = json.loads(self.rfile.read(int(length[0])))
                        if (
                            self.path != collection
                            or value.get("immutable") is not True
                            or value.get("type") != "Opaque"
                            or value["metadata"].get("namespace") != outer.namespace
                            or set(value.get("data", {})) != {"totp_seed"}
                        ):
                            self.send_error(400)
                            return
                        name = value["metadata"]["name"]
                        if name in outer.objects:
                            self.send_error(409)
                            return
                        outer.store(name, value)
                        status = 201
                        drop = outer.drop_next_post
                        outer.drop_next_post = False
                    else:
                        name = self.path.removeprefix(collection + "/")
                        if name not in outer.objects:
                            self.send_error(404)
                            return
                        status, drop = 200, False
                    raw = outer.objects[name].read_bytes()
                if drop:
                    self.connection.shutdown(socket.SHUT_RDWR)
                    self.connection.close()
                    self.close_connection = True
                    return
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        try:
            self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(certificate, key)
            self.server.socket = context.wrap_socket(self.server.socket, server_side=True)
            self.port = self.server.server_port
            self.thread = threading.Thread(
                target=self.server.serve_forever, kwargs={"poll_interval": 0.05}
            )
            self.thread.start()
        except BaseException:
            self.close()
            raise

    def store(self, name, value):
        value = {**value, "metadata": {**value["metadata"], "uid": uuid.uuid4().hex}}
        path = self.directory / (uuid.uuid4().hex + ".secret")
        protected_file(path, canonical_json(value))
        self.objects[name] = path

    def bootstrap(self, enrollment):
        scope = enrollment.scope
        grant = {
            "format": "aep.local-bootstrap.v1",
            "bootstrap_id": uuid.uuid4().hex,
            "deployment_id": scope.deployment_id,
            "environment_id": scope.environment_id,
            "recovery_generation": scope.recovery_generation,
            "expires_at": (datetime.now(UTC) + timedelta(seconds=890)).strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            ),
            "enrollment_grant": secrets.token_hex(32),
        }
        self.store(
            enrollment.bootstrap_name,
            {
                "apiVersion": "v1",
                "kind": "Secret",
                "type": "Opaque",
                "immutable": True,
                "metadata": {"namespace": scope.namespace, "name": enrollment.bootstrap_name},
                "data": {
                    enrollment.bootstrap_key: base64.b64encode(canonical_json(grant)).decode()
                },
            },
        )

    def close(self):
        if self.server is not None:
            if self.thread is not None and self.thread.is_alive():
                self.server.shutdown()
            self.server.server_close()
            self.server = None
        if self.thread is not None:
            if self.thread.ident is not None:
                self.thread.join(8)
            assert not self.thread.is_alive()


class World:
    def __init__(self, database, directory):
        self.database, self.directory = database, directory
        directory.chmod(0o700)
        self.server = self.resolver = self.owner = self.runner = self.auth = self.pool = None
        document = json.loads((ROOT / "docs/contracts/fixtures/domain.json").read_text())
        profile = next(
            row["value"] for row in document["fixtures"] if row["name"] == "DeploymentProfile-valid"
        )
        profile["metadata"]["name"] = "operator-" + uuid.uuid4().hex
        profile["spec"]["namespace_bindings"]["control"] = "operator-fixture"
        profile["spec"]["human_access"]["bootstrap_secret_ref"] = {
            "namespace_ref": "control",
            "secret_name": "initial-bootstrap",
            "key": "bundle",
            "consumer_id": "local-operator",
        }
        self.profile = canonical_json(profile)
        self.enrollment = EnrollmentInputs.from_profile(
            self.profile,
            profile["metadata"]["name"],
            profile["spec"]["configuration_repositories"][0]["environment_id"],
            PinnedRecoveryGeneration(uuid.uuid4().hex),
        )
        self.scope = self.enrollment.scope
        self.password = secrets.token_urlsafe(32)
        self.key = secrets.token_bytes(32)
        try:
            self.server = SecretServer(directory, self.scope.namespace)
            self.server.bootstrap(self.enrollment)
            self.runtime = KubernetesRuntime(
                "https://localhost:" + str(self.server.port),
                self.scope.namespace,
                self.server.ca_file,
                self.server.token_file,
            )
            self.resolver = KubernetesCredentialResolver(self.runtime)
            self.owner = LocalOperators(
                self.enrollment,
                database.bindings["application"],
                database.migration_urls["application_db"],
                LocalCustody(self.resolver),
                self.key,
            )
            self.runner = asyncio.Runner()
            self.owner.initialize()
            self.pool = DomainPool(
                database.bindings["application"], database.runtime_urls["application_db"]
            )
            self.pool.open()
            self.auth = LocalAuthentication(self.scope, self.pool, self.owner.custody, self.key)
        except BaseException:
            self.close()
            raise

    def __repr__(self):
        return "<ProtectedLocalOperatorFixture>"

    def run(self, awaitable):
        return self.runner.run(awaitable)

    def rows(self, query, parameters=()):
        return self.database.observe(query, (*self.scope.key(), *parameters))

    def count(self, table):
        assert table in TABLES
        return self.rows(
            f"SELECT count(*) FROM aep.{table} WHERE deployment_id=%s AND environment_id=%s"
        )[0][0]

    @contextmanager
    def sql(self):
        with self.database.connect() as connection:
            yield connection

    def prepare(self, *, username="operator", operator_id=None, expected_revision=None):
        path = self.directory / (uuid.uuid4().hex + ".output")
        receipt = self.run(
            self.owner.prepare(
                username,
                self.password,
                path,
                operator_id=operator_id,
                expected_revision=expected_revision,
            )
        )
        return receipt, json.loads(protected_read(path)), path

    def token(self, output, *, prior=False):
        # Enrollment deliberately uses the prior counter so the login can use the
        # current fresh counter without waiting or altering product clock/rows.
        now = self.database.observe("SELECT clock_timestamp()")[0][0]
        counter = int(now.timestamp()) // 30 - int(prior)
        return (
            HOTP(base64.b32decode(output["totp"]["secret_base32"]), 6, SHA256())
            .generate(counter)
            .decode()
        )

    def confirm(self, receipt, output):
        return self.run(
            self.owner.confirm(
                receipt["enrollment_id"],
                self.password,
                self.token(output, prior=True),
                output["confirmation_nonce"],
                expected_revision=receipt["revision"],
            )
        )

    def enrolled(self, username="operator"):
        receipt, output, path = self.prepare(username=username)
        return self.confirm(receipt, output), output, path

    def password_step(
        self, *, username="operator", browser=None, owner=None, purpose="login", prior_session=None
    ):
        owner = owner or self.auth
        browser = browser or secrets.token_urlsafe(32)
        challenge = owner.challenge(browser, purpose=purpose, prior_session=prior_session)
        self.run(
            owner.password(
                challenge["challenge_id"], browser, username, self.password, trusted_ip="192.0.2.20"
            )
        )
        return challenge["challenge_id"], browser

    def close(self):
        if self.auth is not None:
            self.auth.close()
            self.auth = None
        if self.pool is not None:
            self.pool.close()
            self.pool = None
        if self.owner is not None:
            self.owner.close()
            self.owner = None
        if self.resolver is not None:
            if self.runner is None:
                asyncio.run(self.resolver.close())
            else:
                self.runner.run(self.resolver.close())
            self.resolver = None
        if self.runner is not None:
            self.runner.close()
            self.runner = None
        if self.server is not None:
            self.server.close()
            self.server = None
        for path in self.directory.iterdir():
            assert path.is_file() and not path.is_symlink()
            path.unlink()
        assert not tuple(self.directory.iterdir())


@pytest.fixture(scope="module")
def database():
    with DatabaseFixture() as owned:
        yield owned


@pytest.fixture
def world(database, tmp_path):
    value = World(database, tmp_path)
    try:
        yield value
    finally:
        value.close()


def test_enroll_password_totp_session_and_metadata_only_chain(world):
    receipt, output, path = world.prepare()
    assert receipt["state"] == "custodied" and receipt["revision"] == 1
    assert world.rows(
        "SELECT enabled,active_enrollment FROM aep.local_operators WHERE deployment_id=%s AND environment_id=%s"
    ) == [(False, None)]
    assert path.stat().st_mode & 0o777 == 0o600
    confirmed = world.confirm(receipt, output)
    assert confirmed["revision"] == 2 and confirmed["state"] == "confirmed"
    challenge, browser = world.password_step()
    session = world.run(
        world.auth.second_factor(challenge, browser, world.token(output), trusted_ip="192.0.2.20")
    )
    try:
        observation = world.auth.current_session(session.reveal(), sensitive=True)
        assert observation["authority"] == "authenticated" and observation["revision"] == 2
        assert world.count("local_sessions") == 1
    finally:
        session.release()
    rows = world.rows(
        "SELECT sequence,previous_sha256,event_sha256,record FROM aep.local_audit WHERE deployment_id=%s AND environment_id=%s ORDER BY sequence"
    )
    previous = "0" * 64
    for number, (sequence, before, digest, record) in enumerate(rows, 1):
        assert sequence == number and before == previous
        assert digest == hashlib.sha256(canonical_json([before, record])).hexdigest()
        assert set(record) == {
            "actor",
            "authority_scope",
            "deployment_id",
            "environment_id",
            "operation",
            "resource_id",
            "outcome",
            "epoch",
            "sequence",
            "occurred_at",
            "replay_facts_version",
            "recovery_generation",
            "replay_facts",
        }
        previous = digest
    assert world.count("local_outbox") == len(rows)
    assert world.rows(
        "SELECT DISTINCT external_acknowledgment FROM aep.local_outbox WHERE deployment_id=%s AND environment_id=%s"
    ) == [("pending",)]
    assert all(method in {"GET", "POST"} for method, _ in world.server.events)


def test_file_only_cli_prepares_and_confirms_without_secret_stdout(world, capsys):
    from dataclasses import asdict

    from ai_support.local_operators.__main__ import main

    values = {
        "binding": canonical_json(world.database.bindings["application"]),
        "database": world.database.migration_urls["application_db"].encode(),
        "profile": world.profile,
        "recovery-generation": canonical_json(
            {"recovery_generation": world.scope.recovery_generation}
        ),
        "protected-key": world.key,
    }
    runtime = asdict(world.runtime)
    runtime.update(ca_file=str(world.runtime.ca_file), token_file=str(world.runtime.token_file))
    values["kubernetes-runtime"] = canonical_json(runtime)
    flags = []
    for name, raw in values.items():
        path = world.directory / (name + ".input")
        protected_file(path, raw)
        flags += ["--" + name + "-file", str(path)]
    prepare_command = world.directory / "prepare.command"
    prepare_factors = world.directory / "prepare.factors"
    output_path = world.directory / "cli-output"
    common = {
        "deployment_id": world.scope.deployment_id,
        "environment_id": world.scope.environment_id,
    }
    protected_file(
        prepare_command,
        canonical_json(
            {**common, "username": "operator", "operator_id": None, "expected_revision": None}
        ),
    )
    protected_file(prepare_factors, canonical_json({"password": world.password}))
    result = main(
        [
            "prepare",
            *flags,
            "--command-file",
            str(prepare_command),
            "--factor-file",
            str(prepare_factors),
            "--output-file",
            str(output_path),
        ]
    )
    captured = capsys.readouterr()
    assert result == 0 and not captured.err
    receipt = json.loads(captured.out)
    output = json.loads(protected_read(output_path))
    forbidden = (
        world.password,
        output["confirmation_nonce"],
        output["totp"]["secret_base32"],
        *output["recovery_codes"],
    )
    assert all(value not in captured.out for value in forbidden)
    confirm_command = world.directory / "confirm.command"
    confirm_factors = world.directory / "confirm.factors"
    protected_file(
        confirm_command,
        canonical_json(
            {**common, "enrollment_id": receipt["enrollment_id"], "expected_revision": 1}
        ),
    )
    protected_file(
        confirm_factors,
        canonical_json(
            {
                "password": world.password,
                "totp": world.token(output, prior=True),
                "confirmation_nonce": output["confirmation_nonce"],
            }
        ),
    )
    result = main(
        [
            "confirm",
            *flags,
            "--command-file",
            str(confirm_command),
            "--factor-file",
            str(confirm_factors),
        ]
    )
    captured = capsys.readouterr()
    assert result == 0 and not captured.err
    assert json.loads(captured.out)["state"] == "confirmed"
    assert all(value not in captured.out for value in forbidden)


def test_runtime_cannot_read_protected_columns_and_migration_is_idempotent(world):
    before = world.database.observe(
        "SELECT version FROM aep.application_migrations ORDER BY version"
    )
    assert sum(row == (25,) for row in before) == 1
    assert sum(row == (26,) for row in before) == 1
    migrate(world.database.migration_urls, world.database.bindings)
    assert (
        world.database.observe("SELECT version FROM aep.application_migrations ORDER BY version")
        == before
    )
    for table in ("local_platforms", "local_enrollments"):
        with (
            world.database.connect(runtime=True) as connection,
            pytest.raises(psycopg.errors.InsufficientPrivilege),
        ):
            connection.execute(sql.SQL("SELECT * FROM {}").format(sql.Identifier("aep", table)))
    with world.sql() as connection, pytest.raises(psycopg.errors.RaiseException):
        connection.execute(
            "UPDATE aep.local_platforms SET recovery_generation='foreign' WHERE deployment_id=%s AND environment_id=%s",
            world.scope.key(),
        )


def test_custody_lost_reply_reconciles_exact_bytes_but_never_rediscloses(world):
    world.server.drop_next_post = True
    output = world.directory / "lost-output"
    with pytest.raises(CustodyUnknown):
        world.run(world.owner.prepare("operator", world.password, output))
    row = world.rows(
        "SELECT enrollment_id,state,disclosure_claimed FROM aep.local_enrollments WHERE deployment_id=%s AND environment_id=%s"
    )[0]
    assert row[1:] == ("unknown", False) and not output.exists()
    settled = world.run(world.owner.reconcile(row[0]))
    assert settled["state"] == "custodied" and not settled["disclosure_claimed"]
    assert sum(method == "POST" for method, _ in world.server.events) == 1
    assert not output.exists()
    world.owner.abandon(row[0])
    assert world.count("local_denials") == 1
    assert world.rows(
        "SELECT enabled FROM aep.local_operators WHERE deployment_id=%s AND environment_id=%s"
    ) == [(False,)]


def test_pinned_profile_and_nonnull_bootstrap_binding_are_not_rebased(world):
    receipt, _, _ = world.prepare()
    changed = LocalOperators(
        replace(world.enrollment, scope=replace(world.scope, profile_sha256="f" * 64)),
        world.database.bindings["application"],
        world.database.migration_urls["application_db"],
        world.owner.custody,
        world.key,
    )
    try:
        with pytest.raises(LocalOperatorError):
            changed.status(receipt["enrollment_id"])
    finally:
        changed.close()
    with world.sql() as connection, pytest.raises(psycopg.errors.CheckViolation):
        connection.execute(
            "UPDATE aep.local_enrollments SET grant_sha256=NULL WHERE deployment_id=%s AND environment_id=%s",
            world.scope.key(),
        )


def test_disclosure_claim_survives_output_failure_and_cannot_replay(world, monkeypatch):
    def reject_output(*_args):
        raise OSError("Controlled output failure")

    monkeypatch.setattr(service, "disclose", reject_output)
    with pytest.raises(OSError):
        world.prepare()
    row = world.rows(
        "SELECT enrollment_id,state,disclosure_claimed FROM aep.local_enrollments WHERE deployment_id=%s AND environment_id=%s"
    )[0]
    assert row[1:] == ("custodied", True)
    with pytest.raises(LocalOperatorError):
        world.run(world.owner.reconcile(row[0]))
    assert sum(method == "POST" for method, _ in world.server.events) == 1
    assert world.count("local_sessions") == 0


def test_concurrent_initial_enrollments_consume_one_bootstrap_grant(world):
    async def scenario():
        return await asyncio.gather(
            world.owner.prepare("first", world.password, world.directory / "first-output"),
            world.owner.prepare("second", world.password, world.directory / "second-output"),
            return_exceptions=True,
        )

    results = world.run(scenario())
    assert sum(isinstance(result, dict) for result in results) == 1
    assert sum(isinstance(result, LocalOperatorError) for result in results) == 1
    assert world.count("local_operators") == world.count("local_enrollments") == 1
    assert sum(method == "POST" for method, _ in world.server.events) == 1


def test_changed_physical_secret_uid_cannot_confirm_original_enrollment(world):
    receipt, output, _ = world.prepare()
    name = world.rows(
        "SELECT secret_name FROM aep.local_enrollments WHERE deployment_id=%s AND environment_id=%s"
    )[0][0]
    original = json.loads(world.server.objects[name].read_bytes())
    world.server.store(name, original)
    with pytest.raises(CustodyUnknown):
        world.confirm(receipt, output)
    assert world.rows(
        "SELECT enabled,revision FROM aep.local_operators WHERE deployment_id=%s AND environment_id=%s"
    ) == [(False, 1)]
    assert world.count("local_sessions") == 0


@pytest.mark.parametrize("bound", ["challenges", "buckets"])
def test_finite_state_capacity_rejects_without_new_work(world, bound):
    with world.sql() as connection:
        if bound == "challenges":
            connection.execute(
                "INSERT INTO aep.local_challenges(deployment_id,environment_id,challenge_id,browser_hash,account_key,purpose,stage,recovery_generation,created_at,expires_at) SELECT %s,%s,'challenge-'||i,'browser','account','login','password',%s,statement_timestamp(),statement_timestamp()+interval '300 seconds' FROM generate_series(1,1024) i",
                (*world.scope.key(), world.scope.recovery_generation),
            )
        else:
            connection.execute(
                "INSERT INTO aep.local_buckets SELECT %s,%s,'bucket-'||i,'account',statement_timestamp()+interval '300 seconds' FROM generate_series(1,4096) i",
                world.scope.key(),
            )
    if bound == "challenges":
        with pytest.raises(LocalOperatorError):
            world.auth.challenge(secrets.token_urlsafe(32))
        assert world.count("local_challenges") == 1024
    else:
        with pytest.raises(LocalOperatorError), world.owner._transaction() as (connection, _):
            world.owner._reserve(connection, "new", "new-account", "password", "new-ip")
        assert world.count("local_buckets") == 4096
    assert world.count("local_attempts") == world.count("local_sessions") == 0
    assert not world.server.events


@pytest.mark.parametrize("recovery", [False, True])
def test_factor_consumption_has_one_concurrent_winner(world, recovery):
    _, output, _ = world.enrolled()
    initial = None
    if recovery:
        challenge, browser = world.password_step()
        initial = world.run(
            world.auth.second_factor(
                challenge, browser, world.token(output), trusted_ip="192.0.2.20"
            )
        )
    first, first_browser = world.password_step()
    second, second_browser = world.password_step()
    barrier = threading.Barrier(2)
    value = output["recovery_codes"][0] if recovery else world.token(output)

    def consume(identity, binding):
        async def perform():
            resolver = KubernetesCredentialResolver(world.runtime)
            owner = LocalAuthentication(
                world.scope,
                world.pool,
                LocalCustody(resolver),
                world.key,
            )
            try:
                barrier.wait(5)
                return await owner.second_factor(
                    identity, binding, value, trusted_ip="192.0.2.20", recovery=recovery
                )
            except LocalOperatorError:
                return None
            finally:
                owner.close()
                await resolver.close()

        return asyncio.run(perform())

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(consume, first, first_browser),
            pool.submit(consume, second, second_browser),
        ]
        outcomes = [future.result(10) for future in futures]
    winners = [value for value in outcomes if value is not None]
    assert len(winners) == 1
    result = winners[0]
    try:
        assert world.auth.current_session(result.reveal())["authority"] == (
            "recovery_only" if recovery else "authenticated"
        )
        assert world.rows(
            "SELECT cardinality(consumed_slots) FROM aep.local_enrollments WHERE deployment_id=%s AND environment_id=%s AND state='confirmed'"
        ) == [(int(recovery),)]
        if recovery:
            with pytest.raises(LocalOperatorError):
                world.auth.current_session(initial.reveal())
            with pytest.raises(LocalOperatorError):
                world.auth.current_session(result.reveal(), sensitive=True)
            assert world.count("local_denials") == 1
    finally:
        if initial is not None:
            initial.release()
        result.release()


def test_replacement_keeps_old_operator_until_confirmation_and_fences_sessions(world):
    original, output, _ = world.enrolled()
    challenge, browser = world.password_step()
    prior = world.run(
        world.auth.second_factor(challenge, browser, world.token(output), trusted_ip="192.0.2.20")
    )
    replacement, replacement_output, _ = world.prepare(
        operator_id=original["operator_id"], expected_revision=2
    )
    assert world.auth.current_session(prior.reveal())["revision"] == 2
    with pytest.raises(LocalOperatorError):
        world.owner.disable(original["operator_id"], expected_revision=2)
    confirmed = world.confirm(replacement, replacement_output)
    assert confirmed["revision"] == 3
    with pytest.raises(LocalOperatorError):
        world.auth.current_session(prior.reveal())
    prior.release()
    assert world.count("local_denials") == 1


def test_last_operator_guard_and_completed_bootstrap_do_not_reopen(world):
    first, _, _ = world.enrolled()
    before = len(world.server.events)
    world.server.bootstrap(world.enrollment)  # A new bootstrap cannot reopen completed authority.
    second, output, _ = world.prepare(username="second")
    assert not any(path.endswith("/initial-bootstrap") for _, path in world.server.events[before:])
    with pytest.raises(LocalOperatorError):
        world.owner.disable(first["operator_id"], expected_revision=2)
    world.confirm(second, output)
    assert world.owner.disable(first["operator_id"], expected_revision=2)["revision"] == 3
    with pytest.raises(LocalOperatorError):
        world.owner.disable(second["operator_id"], expected_revision=2)


def test_five_confirmation_failures_require_abandonment_without_extra_custody(world):
    receipt, output, _ = world.prepare()
    for _ in range(5):
        with pytest.raises(LocalOperatorError):
            world.run(
                world.owner.confirm(
                    receipt["enrollment_id"],
                    world.password,
                    world.token(output),
                    secrets.token_hex(32),
                    expected_revision=1,
                )
            )
    events = len(world.server.events)
    with pytest.raises(LocalOperatorError):
        world.confirm(receipt, output)
    assert len(world.server.events) == events
    assert world.count("local_attempts") == 5 and world.count("local_sessions") == 0
    assert world.rows(
        "SELECT DISTINCT ip_key FROM aep.local_attempts WHERE deployment_id=%s AND environment_id=%s"
    ) == [(None,)]


def test_new_challenges_do_not_reset_account_and_ip_failure_windows(world):
    for index in range(20):
        browser = secrets.token_urlsafe(32)
        challenge = world.auth.challenge(browser)
        with pytest.raises(LocalOperatorError):
            world.run(
                world.auth.password(
                    challenge["challenge_id"],
                    browser,
                    "unknown-" + str(index // 5),
                    world.password,
                    trusted_ip="192.0.2.20",
                )
            )
    attempts = world.count("local_attempts")
    for username, ip in (("unknown-0", "192.0.2.21"), ("unknown-new", "192.0.2.20")):
        browser = secrets.token_urlsafe(32)
        challenge = world.auth.challenge(browser)
        with pytest.raises(LocalOperatorError):
            world.run(
                world.auth.password(
                    challenge["challenge_id"], browser, username, world.password, trusted_ip=ip
                )
            )
    assert world.count("local_attempts") == attempts == 20
    assert world.count("local_sessions") == 0 and not world.server.events


def test_scope_guard_serializes_reservation_capacity_and_pending_never_ages_out(world):
    # Independent threads and checked pooled connections cannot obtain more than five
    # pending account reservations even with distinct challenge identities.
    barrier = threading.Barrier(8)

    def reserve(index):
        barrier.wait(5)
        try:
            with world.auth._transaction() as (connection, _):
                return world.auth._reserve(
                    connection, "request-" + str(index), "account", "password", "ip"
                )
        except LocalOperatorError:
            return None

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(reserve, range(8)))
    assert sum(value is not None for value in results) == 5
    with world.sql() as connection:
        connection.execute(
            "UPDATE aep.local_attempts SET created_at=clock_timestamp()-interval '1 day' WHERE deployment_id=%s AND environment_id=%s",
            world.scope.key(),
        )
    with pytest.raises(LocalOperatorError), world.auth._transaction() as (connection, _):
        world.auth._reserve(connection, "fresh", "account", "password", "ip")
    assert world.count("local_attempts") == 5


def test_pending_account_reservations_are_shared_between_processes(world):
    from dataclasses import asdict

    runtime = asdict(world.runtime)
    runtime.update(ca_file=str(world.runtime.ca_file), token_file=str(world.runtime.token_file))
    path = world.directory / "reservation-worker.json"
    protected_file(
        path,
        canonical_json(
            {
                "scope": asdict(world.scope),
                "binding": world.database.bindings["application"],
                "url": world.database.runtime_urls["application_db"],
                "runtime": runtime,
                "key": world.key.hex(),
            }
        ),
    )
    workers = []
    try:
        for _ in range(2):
            worker = subprocess.Popen(
                [
                    sys.executable,
                    "-B",
                    "-m",
                    "tests.integration.backend.test_local_operators",
                    "--reserve",
                    str(path),
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                cwd=ROOT,
            )
            workers.append(worker)
            SPAWNED_OWNERS.append({"pid": worker.pid, "role": "bounded-reservation-worker"})
        for worker in workers:
            worker.stdin.write(bytes([1]))
            worker.stdin.flush()
        responses = [worker.communicate(timeout=15)[0] for worker in workers]
        assert all(worker.returncode == 0 for worker in workers)
        counts = [int(value) for value in responses]
        assert sum(counts) == 5
        assert world.count("local_attempts") == 5 and world.count("local_sessions") == 0
    finally:
        for worker in workers:
            if worker.poll() is None:
                worker.terminate()
            worker.communicate(timeout=5)
            assert worker.poll() is not None


def test_scope_guard_is_not_held_during_argon_or_secret_io(world, monkeypatch):
    observed = []

    def guard_available(_kind):
        with world.database.connect() as connection:
            key = canonical_json(["aep.local", *world.scope.key()]).decode()
            available = connection.execute(
                "SELECT pg_try_advisory_xact_lock(hashtextextended(%s,0))", (key,)
            ).fetchone()[0]
            observed.append(available)
            assert available

    create = service.factors.create_password_verifier

    def checked(password):
        guard_available("argon")
        return create(password)

    monkeypatch.setattr(service.factors, "create_password_verifier", checked)
    world.server.before_request = guard_available
    world.prepare()
    assert len(observed) == 3 and all(observed)


def test_definite_argon_refusal_settles_but_canceled_started_work_stays_pending(world, monkeypatch):
    world.enrolled()
    entered, release = threading.Event(), threading.Event()
    original = service.factors.verify_password

    def held(password, verifier):
        entered.set()
        assert release.wait(8)
        return original(password, verifier)

    monkeypatch.setattr(service.factors, "verify_password", held)

    async def scenario():
        browser = secrets.token_urlsafe(32)
        challenge = world.auth.challenge(browser)
        task = asyncio.create_task(
            world.auth.password(
                challenge["challenge_id"],
                browser,
                "operator",
                world.password,
                trusted_ip="192.0.2.20",
            )
        )
        try:
            while not entered.is_set():
                await asyncio.sleep(0.001)
            for _ in range(4):
                new_browser = secrets.token_urlsafe(32)
                new = world.auth.challenge(new_browser)
                with pytest.raises(service.ArgonNotStarted):
                    await world.auth.password(
                        new["challenge_id"],
                        new_browser,
                        "operator",
                        world.password,
                        trusted_ip="192.0.2.20",
                    )
            statuses = world.rows(
                "SELECT status,count(*) FROM aep.local_attempts WHERE deployment_id=%s AND environment_id=%s AND kind='password' GROUP BY status ORDER BY status"
            )
            assert statuses == [("failed", 4), ("pending", 1)]
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert world.auth.argon.pending
        finally:
            release.set()
            await asyncio.gather(task, return_exceptions=True)
        while world.auth.argon.pending:
            await asyncio.sleep(0.001)
        assert world.rows(
            "SELECT status,count(*) FROM aep.local_attempts WHERE deployment_id=%s AND environment_id=%s AND kind='password' GROUP BY status ORDER BY status"
        ) == [("failed", 4), ("pending", 1)]
        # Only an explicitly observed wall-window change expires completed
        # failures; the canceled actual attempt remains counted indefinitely.
        with world.sql() as connection:
            connection.execute(
                "UPDATE aep.local_attempts SET created_at=clock_timestamp()-interval '301 seconds' WHERE deployment_id=%s AND environment_id=%s",
                world.scope.key(),
            )
        new_browser = secrets.token_urlsafe(32)
        new = world.auth.challenge(new_browser)
        result = await world.auth.password(
            new["challenge_id"], new_browser, "operator", world.password, trusted_ip="192.0.2.20"
        )
        assert result["stage"] == "mfa_required"

    world.run(scenario())


def test_idle_refresh_rejects_original_deadline_crossed_before_commit(world, monkeypatch):
    _, output, _ = world.enrolled()
    challenge, browser = world.password_step()
    session = world.run(
        world.auth.second_factor(challenge, browser, world.token(output), trusted_ip="192.0.2.20")
    )
    row = world.rows(
        "SELECT idle_expires_at,expires_at FROM aep.local_sessions WHERE deployment_id=%s AND environment_id=%s"
    )[0]
    times = iter([row[0] - timedelta(seconds=1), row[0] - timedelta(milliseconds=1), row[0]])
    monkeypatch.setattr(world.auth, "_now", lambda _connection: next(times))
    try:
        with pytest.raises(LocalOperatorError):
            world.auth.current_session(session.reveal())
        assert world.rows(
            "SELECT idle_expires_at,expires_at FROM aep.local_sessions WHERE deployment_id=%s AND environment_id=%s"
        ) == [row]
    finally:
        session.release()


def test_sensitive_predecessor_expiry_rolls_back_new_session_and_recovery_slot(world, monkeypatch):
    _, output, _ = world.enrolled()
    first, browser = world.password_step()
    session = world.run(
        world.auth.second_factor(first, browser, world.token(output), trusted_ip="192.0.2.20")
    )
    challenge, browser = world.password_step(purpose="sensitive", prior_session=session.reveal())
    before = world.count("local_sessions")
    now = world.database.observe("SELECT clock_timestamp()")[0][0]
    with world.sql() as connection:
        connection.execute(
            "UPDATE aep.local_sessions SET idle_expires_at=%s WHERE deployment_id=%s AND environment_id=%s",
            (now + timedelta(seconds=30), *world.scope.key()),
        )
    original_event = world.auth._event
    crossed = False

    def event(
        connection, anchor, operation, resource, outcome="succeeded", *, denial=False, **facts
    ):
        nonlocal crossed
        original_event(connection, anchor, operation, resource, outcome, denial=denial, **facts)
        if operation == "factor.result":
            crossed = True

    monkeypatch.setattr(world.auth, "_event", event)
    monkeypatch.setattr(
        world.auth, "_now", lambda _connection: now + timedelta(seconds=30) if crossed else now
    )
    try:
        with pytest.raises(LocalOperatorError):
            world.run(
                world.auth.second_factor(
                    challenge,
                    browser,
                    output["recovery_codes"][0],
                    trusted_ip="192.0.2.20",
                    recovery=True,
                )
            )
        assert crossed and world.count("local_sessions") == before
        assert world.rows(
            "SELECT consumed_slots FROM aep.local_enrollments WHERE deployment_id=%s AND environment_id=%s AND state='confirmed'"
        ) == [([],)]
        assert world.rows(
            "SELECT revoked FROM aep.local_sessions WHERE deployment_id=%s AND environment_id=%s"
        ) == [(False,)]
    finally:
        session.release()


def test_authority_after_argon_wait_rejects_stale_confirmation(world, monkeypatch):
    receipt, output, _ = world.prepare()
    original = service.factors.verify_password

    def stale(password, verifier):
        result = original(password, verifier)
        with world.sql() as connection:
            connection.execute(
                "UPDATE aep.local_operators SET revision=revision+1 WHERE deployment_id=%s AND environment_id=%s",
                world.scope.key(),
            )
        return result

    monkeypatch.setattr(service.factors, "verify_password", stale)
    with pytest.raises(LocalOperatorError):
        world.confirm(receipt, output)
    assert world.count("local_sessions") == 0
    assert world.rows(
        "SELECT enabled FROM aep.local_operators WHERE deployment_id=%s AND environment_id=%s"
    ) == [(False,)]
    assert world.rows(
        "SELECT status FROM aep.local_attempts WHERE deployment_id=%s AND environment_id=%s"
    ) == [("pending",)]


def test_failed_outbox_insert_rolls_back_enabled_revision_and_totp_counter(world):
    receipt, output, _ = world.prepare()
    # Fault trigger only rejects the confirmation event for this exact platform.
    name = "reject_local_" + uuid.uuid4().hex
    with world.sql() as connection:
        connection.execute(
            sql.SQL(
                "CREATE FUNCTION aep.{}() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF NEW.deployment_id={} AND EXISTS(SELECT 1 FROM aep.local_audit WHERE deployment_id=NEW.deployment_id AND environment_id=NEW.environment_id AND sequence=NEW.sequence AND record->>'operation'='enrollment.confirm') THEN RAISE EXCEPTION 'Controlled outbox failure'; END IF; RETURN NEW; END $$"
            ).format(sql.Identifier(name), sql.Literal(world.scope.deployment_id))
        )
        connection.execute(
            sql.SQL(
                "CREATE TRIGGER {} BEFORE INSERT ON aep.local_outbox FOR EACH ROW EXECUTE FUNCTION aep.{}()"
            ).format(sql.Identifier(name), sql.Identifier(name))
        )
    try:
        with pytest.raises(LocalOperatorError):
            world.confirm(receipt, output)
        assert world.rows(
            "SELECT enabled,revision FROM aep.local_operators WHERE deployment_id=%s AND environment_id=%s"
        ) == [(False, 1)]
        assert world.rows(
            "SELECT state,last_counter FROM aep.local_enrollments WHERE deployment_id=%s AND environment_id=%s"
        ) == [("custodied", -1)]
        assert world.rows(
            "SELECT completed_enrollment FROM aep.local_platforms WHERE deployment_id=%s AND environment_id=%s"
        ) == [(False,)]
    finally:
        with world.sql() as connection:
            connection.execute(
                sql.SQL("DROP TRIGGER {} ON aep.local_outbox").format(sql.Identifier(name))
            )
            connection.execute(sql.SQL("DROP FUNCTION aep.{}()").format(sql.Identifier(name)))


@pytest.mark.parametrize("column", ["expires_at", "idle_expires_at", "sensitive_until"])
def test_session_deadlines_checked_against_server_time(world, column):
    _, output, _ = world.enrolled()
    challenge, browser = world.password_step()
    session = world.run(
        world.auth.second_factor(challenge, browser, world.token(output), trusted_ip="192.0.2.20")
    )
    try:
        with world.sql() as connection:
            if column == "expires_at":
                connection.execute(
                    "UPDATE aep.local_sessions SET created_at=created_at-interval '2 hours',expires_at=created_at-interval '1 hour',idle_expires_at=created_at-interval '1 hour' WHERE deployment_id=%s AND environment_id=%s",
                    world.scope.key(),
                )
            else:
                connection.execute(
                    sql.SQL(
                        "UPDATE aep.local_sessions SET {}=clock_timestamp()-interval '1 second' WHERE deployment_id=%s AND environment_id=%s"
                    ).format(sql.Identifier(column)),
                    world.scope.key(),
                )
        with pytest.raises(LocalOperatorError):
            world.auth.current_session(session.reveal(), sensitive=column == "sensitive_until")
    finally:
        session.release()


def test_confirmation_rechecks_expiry_after_platform_lock_wait(world):
    receipt, output, _ = world.prepare()
    # Set a declared short original deadline before the request starts. The
    # independent observer proves it entered its wait while still unexpired.
    with world.sql() as connection:
        connection.execute(
            "UPDATE aep.local_enrollments SET expires_at=clock_timestamp()+interval '900 milliseconds' WHERE deployment_id=%s AND environment_id=%s",
            world.scope.key(),
        )
    blocker = world.database.connect()
    key = canonical_json(["aep.local", *world.scope.key()]).decode()
    blocker.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (key,))

    def attempt():
        with pytest.raises(LocalOperatorError, match="^Local operator request rejected$"):
            world.confirm(receipt, output)

    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(attempt)
            deadline = time.monotonic() + 0.6
            while time.monotonic() < deadline:
                waiting = waiting_for_advisory(world)
                if waiting:
                    break
                time.sleep(0.01)
            assert waiting
            assert world.rows(
                "SELECT clock_timestamp()<expires_at FROM aep.local_enrollments WHERE deployment_id=%s AND environment_id=%s"
            ) == [(True,)]
            time.sleep(1)
            blocker.rollback()
            future.result(5)
    finally:
        blocker.close()
    assert world.count("local_attempts") == 0
    assert world.rows(
        "SELECT enabled FROM aep.local_operators WHERE deployment_id=%s AND environment_id=%s"
    ) == [(False,)]


def waiting_for_advisory(world, *, runtime=False):
    # Same login role can inspect its own backends without expanding observer
    # grants. This connection is explicitly read-only and never takes the guard.
    urls = world.database.runtime_urls if runtime else world.database.migration_urls
    with psycopg.connect(urls["application_db"]) as connection:
        connection.execute("SET TRANSACTION READ ONLY")
        return connection.execute(
            "SELECT count(*) FROM pg_stat_activity WHERE datname='application_db' AND usename=session_user AND wait_event='advisory'"
        ).fetchone()[0]


def test_sensitive_proof_expiring_inside_update_cannot_be_returned(world):
    _, output, _ = world.enrolled()
    challenge, browser = world.password_step()
    session = world.run(
        world.auth.second_factor(challenge, browser, world.token(output), trusted_ip="192.0.2.20")
    )
    name = "local_wait_" + uuid.uuid4().hex
    lock_key = "local-sensitive-update-" + uuid.uuid4().hex
    with world.sql() as connection:
        connection.execute(
            "UPDATE aep.local_sessions SET sensitive_until=clock_timestamp()+interval '1500 milliseconds' WHERE deployment_id=%s AND environment_id=%s",
            world.scope.key(),
        )
        connection.execute(
            sql.SQL(
                "CREATE FUNCTION aep.{}() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF NEW.deployment_id={} THEN PERFORM pg_advisory_xact_lock(hashtextextended({},0)); END IF; RETURN NEW; END $$"
            ).format(
                sql.Identifier(name), sql.Literal(world.scope.deployment_id), sql.Literal(lock_key)
            )
        )
        connection.execute(
            sql.SQL(
                "CREATE TRIGGER {} BEFORE UPDATE ON aep.local_sessions FOR EACH ROW EXECUTE FUNCTION aep.{}()"
            ).format(sql.Identifier(name), sql.Identifier(name))
        )
    before = world.rows(
        "SELECT idle_expires_at,sensitive_until FROM aep.local_sessions WHERE deployment_id=%s AND environment_id=%s"
    )[0]
    blocker = world.database.connect()
    blocker.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (lock_key,))

    def check():
        with pytest.raises(LocalOperatorError, match="^Local operator request rejected$"):
            world.auth.current_session(session.reveal(), sensitive=True)

    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(check)
            deadline = time.monotonic() + 0.8
            waiting = False
            while time.monotonic() < deadline:
                waiting = waiting_for_advisory(world, runtime=True)
                if waiting:
                    break
                time.sleep(0.01)
            assert waiting
            assert world.rows(
                "SELECT clock_timestamp()<sensitive_until FROM aep.local_sessions WHERE deployment_id=%s AND environment_id=%s"
            ) == [(True,)]
            time.sleep(1.6)
            blocker.rollback()
            future.result(5)
        assert world.rows(
            "SELECT idle_expires_at,sensitive_until FROM aep.local_sessions WHERE deployment_id=%s AND environment_id=%s"
        ) == [before]
    finally:
        blocker.close()
        session.release()
        with world.sql() as connection:
            connection.execute(
                sql.SQL("DROP TRIGGER {} ON aep.local_sessions").format(sql.Identifier(name))
            )
            connection.execute(sql.SQL("DROP FUNCTION aep.{}()").format(sql.Identifier(name)))


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "--reserve":
        raise SystemExit(2)
    try:
        reserve_in_process(sys.argv[2])
    except BaseException:
        # Child errors are fixture metadata, never credentials or private SQL.
        raise SystemExit(2) from None
