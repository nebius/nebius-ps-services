"""Real local TLS and restricted PostgreSQL roles; identity prerequisite only."""

import concurrent.futures
import json
import socket
import ssl
import threading
import time
import uuid
from dataclasses import fields, is_dataclass
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from psycopg import sql
from tests.fixtures.foundation import DatabaseFixture
from tests.fixtures.lifecycle_identity import Issuer, Listener, request
from tests.fixtures.lifecycle_identity import remove_lifecycle_material as remove_lifecycle_material

from ai_support.db.pool import DomainPool
from ai_support.deployment_control.inputs import leaf
from ai_support.deployment_control.registry import RegisteredLifecycle, _guard, operate

pytestmark = pytest.mark.local_network


@pytest.fixture(scope="module")
def database(record_testsuite_property):
    with DatabaseFixture() as value:
        record_testsuite_property("fixture_owner", value.owner)
        record_testsuite_property("fixture_container", value.container_id)
        record_testsuite_property("fixture_volumes", json.dumps(value.volume_ids))
        record_testsuite_property("fixture_directory", str(value.directory))
        record_testsuite_property("postgres_version", value.identity["server_version"])
        yield value
    assert value.container_id is None and not value.volume_ids and not value.directory.exists()
    record_testsuite_property("fixture_cleanup", "verified by exact resource owner")


@pytest.fixture
def context(database, tmp_path):
    tmp_path.chmod(0o700)
    issuer = Issuer(tmp_path)
    pool = DomainPool(database.bindings["application"], database.runtime_urls["application_db"])
    pool.open()
    scope = uuid.uuid4().hex
    boundary = RegisteredLifecycle(pool, scope, "test")
    try:
        yield database, issuer, boundary, scope
    finally:
        pool.close()


def register(context, certificate, **changes):
    database, _, _, scope = context
    value = {
        "command_id": uuid.uuid4().hex,
        "registration_id": uuid.uuid4().hex,
        "expected_revision": 0,
        "deployment_id": scope,
        "environment_id": "test",
        "service_role": "lifecycle-jobs",
        "instance_id": uuid.uuid4().hex,
        "expires_at": (datetime.now(UTC) + timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    value.update(changes)
    result = operate(
        database.bindings["application"],
        database.migration_urls["application_db"],
        "register",
        json.dumps(value).encode(),
        certificate[2],
    )
    return value, result


def revoke(context, registration, **changes):
    database = context[0]
    value = {
        key: registration[key] for key in ("registration_id", "deployment_id", "environment_id")
    }
    value.update(command_id=uuid.uuid4().hex, expected_revision=1)
    value.update(changes)
    return operate(
        database.bindings["application"],
        database.migration_urls["application_db"],
        "revoke",
        json.dumps(value).encode(),
    )


def test_actual_tls_unknown_registered_keepalive_revocation_rotation(context, caplog):
    database, issuer, boundary, _ = context
    certificate = issuer.issue()
    with Listener(issuer, boundary) as listener, listener.client(certificate) as client:
        assert (
            request(client, {"x-deployment-id": "forged", "x-client-certificate": "forged"})[0]
            == 403
        )
        registered, receipt = register(context, certificate)
        assert json.loads(request(client)[1])[1] == registered["instance_id"]
        original_socket = client.sock
        revoke(context, registered)
        assert request(client)[0] == 403
        assert client.sock is original_socket
        replay = operate(
            database.bindings["application"],
            database.migration_urls["application_db"],
            "register",
            json.dumps(registered).encode(),
            certificate[2],
        )
        assert replay == receipt
        assert request(client)[0] == 403
        rotated = issuer.issue()
        register(context, rotated)
        with listener.client(rotated) as next_client:
            assert request(next_client)[0] == 200
        rendered = repr(listener.seen)
        # Only booleans reach pytest assertions: introspection must not print a
        # leaked certificate/key/connection string if this oracle ever fails.
        rendered_safe = (
            certificate[3].hex() not in rendered
            and repr(certificate[3]) not in rendered + caplog.text
            and "BEGIN CERTIFICATE" not in rendered + caplog.text
            and "PRIVATE KEY" not in caplog.text
        )
        assert rendered_safe
        pending = list(listener.seen)
        while pending:
            value = pending.pop()
            if isinstance(value, bytes):
                raw_safe = certificate[3] not in value
                assert raw_safe
            elif isinstance(value, dict):
                pending.extend(value.values())
            elif isinstance(value, (list, tuple)):
                pending.extend(value)
            elif is_dataclass(value):
                pending.extend(getattr(value, field.name) for field in fields(value))
        key_safe = certificate[1].read_text() not in caplog.text
        assert key_safe
        for credential in (*database.runtime_urls.values(), *database.migration_urls.values()):
            credential_safe = credential not in caplog.text
            assert credential_safe


@pytest.mark.parametrize("kind", ["missing", "untrusted", "expired", "wrong_purpose", "ca"])
def test_actual_tls_rejects_invalid_peers(context, tmp_path, kind):
    _, issuer, boundary, _ = context
    if kind == "missing":
        certificate = None
    elif kind == "untrusted":
        certificate = Issuer(tmp_path).issue()
    else:
        certificate = issuer.issue(**{kind: True})
    with (
        Listener(issuer, boundary) as listener,
        listener.client(certificate) as client,
        pytest.raises((OSError, ssl.SSLError)),
    ):
        request(client)


def test_plaintext_no_scope_and_wrong_scope_or_role(context):
    _, issuer, boundary, scope = context
    with pytest.raises(ValueError):
        boundary.run({"headers": [(b"x-client-cert", b"forged")]}, lambda *_: True)
    with pytest.raises(ValueError):
        RegisteredLifecycle(boundary.pool, scope, "test", "api")
    certificate = issuer.issue()
    register(context, certificate, environment_id="other")
    with Listener(issuer, boundary) as listener, listener.client(certificate) as client:
        assert request(client)[0] == 403
        with socket.create_connection(("127.0.0.1", listener.port), timeout=2) as plain:
            plain.sendall(b"GET / HTTP/1.1\r\nHost: localhost\r\n\r\n")
            assert b"200" not in plain.recv(1024)


def test_global_certificate_binding_and_concurrent_registration(context):
    certificate = context[1].issue()
    with concurrent.futures.ThreadPoolExecutor(2) as workers:
        futures = [
            workers.submit(register, context, certificate, deployment_id=uuid.uuid4().hex)
            for _ in range(2)
        ]
        outcomes = []
        for future in futures:
            try:
                outcomes.append(future.result())
            except ValueError:
                outcomes.append(None)
    assert sum(result is not None for result in outcomes) == 1
    winner = next(result[0] for result in outcomes if result)
    revoke(context, winner)
    with pytest.raises(ValueError):
        register(context, certificate)
    with psycopg.connect(context[0].observer_urls["application_db"]) as observer:
        assert observer.execute(
            "SELECT count(*) FROM aep.lifecycle_registrations WHERE certificate_sha256=%s",
            (leaf(certificate[3]).fingerprint,),
        ).fetchone() == (1,)


def test_replay_conflict_cas_and_runtime_privileges(context):
    database = context[0]
    certificate = context[1].issue()
    registered, receipt = register(context, certificate)
    for field, value in (("instance_id", "different"), ("deployment_id", "other")):
        changed = {**registered, field: value}
        with pytest.raises(ValueError):
            operate(
                database.bindings["application"],
                database.migration_urls["application_db"],
                "register",
                json.dumps(changed).encode(),
                certificate[2],
            )
    with pytest.raises(ValueError):
        revoke(context, registered, expected_revision=2)
    with pytest.raises(ValueError):
        operate(
            database.bindings["application"],
            database.runtime_urls["application_db"],
            "register",
            json.dumps(registered).encode(),
            certificate[2],
        )
    with psycopg.connect(database.runtime_urls["application_db"], autocommit=True) as runtime:
        assert (
            runtime.execute(
                "SELECT receipt FROM aep.lifecycle_operator_receipts WHERE command_id=%s",
                (registered["command_id"],),
            ).fetchone()[0]
            == receipt
        )
        for statement in (
            "DELETE FROM aep.lifecycle_registrations",
            "UPDATE aep.lifecycle_registrations SET revision=2",
            "INSERT INTO aep.lifecycle_operator_receipts DEFAULT VALUES",
            sql.SQL("SET ROLE {}").format(
                sql.Identifier(database.bindings["application"]["owner_role"])
            ),
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                runtime.execute(statement)


def test_operator_receipt_failure_rolls_back_registration(context, monkeypatch):
    from ai_support.deployment_control import registry

    certificate = context[1].issue()

    def fail_receipt(_):
        raise ValueError("Declared receipt encoding failure")

    monkeypatch.setattr(registry, "Jsonb", fail_receipt)
    with pytest.raises(ValueError, match="Declared"):
        register(context, certificate)
    with psycopg.connect(context[0].observer_urls["application_db"]) as observer:
        assert observer.execute(
            "SELECT count(*) FROM aep.lifecycle_registrations WHERE certificate_sha256=%s",
            (leaf(certificate[3]).fingerprint,),
        ).fetchone() == (0,)


def test_explicit_expiry_ceiling_and_certificate_bound(context):
    certificate = context[1].issue()
    for expiry in (
        datetime.now(UTC) - timedelta(seconds=1),
        datetime.now(UTC) + timedelta(hours=25),
    ):
        with pytest.raises(ValueError):
            register(context, certificate, expires_at=expiry.strftime("%Y-%m-%dT%H:%M:%SZ"))


def test_database_timeout_settings_are_supported_and_finite(context):
    _, issuer, boundary, _ = context
    certificate = issuer.issue()
    register(context, certificate)
    with Listener(issuer, boundary) as listener, listener.client(certificate) as client:
        listener.callback = lambda connection, _: [
            connection.execute("SELECT current_setting(%s)", (name,)).fetchone()[0]
            for name in (
                "lock_timeout",
                "statement_timeout",
                "idle_in_transaction_session_timeout",
                "transaction_timeout",
            )
        ]
        assert json.loads(request(client)[1]) == ["2s", "5s", "5s", "10s"]


def test_expiry_after_guard_wait_and_before_commit(context):
    database, issuer, boundary, scope = context
    certificate = issuer.issue()
    # A short explicit admission, not a synthetic clock or modified registry row.
    expiry = datetime.now(UTC) + timedelta(seconds=2)
    registered, receipt = register(
        context, certificate, expires_at=expiry.strftime("%Y-%m-%dT%H:%M:%SZ")
    )
    with Listener(issuer, boundary) as listener, listener.client(certificate) as client:
        with psycopg.connect(database.runtime_urls["application_db"]) as blocker:
            _guard(blocker, scope, "test")
            with concurrent.futures.ThreadPoolExecutor(1) as workers:
                future = workers.submit(request, client)
                time.sleep(
                    max(
                        0,
                        (
                            datetime.fromisoformat(registered["expires_at"].replace("Z", "+00:00"))
                            - datetime.now(UTC)
                        ).total_seconds(),
                    )
                    + 0.05
                )
                blocker.commit()
                assert future.result()[0] == 403
        assert (
            operate(
                database.bindings["application"],
                database.migration_urls["application_db"],
                "register",
                json.dumps(registered).encode(),
                certificate[2],
            )
            == receipt
        )


def test_expiry_after_local_sql_before_commit(context):
    _, issuer, boundary, _ = context
    certificate = issuer.issue()
    register(
        context,
        certificate,
        expires_at=(datetime.now(UTC) + timedelta(seconds=2)).strftime("%Y-%m-%dT%H:%M:%SZ"),
    )
    with Listener(issuer, boundary) as listener, listener.client(certificate) as client:
        listener.callback = lambda connection, _: connection.execute(
            "SELECT pg_sleep(2)"
        ).fetchone()
        assert request(client)[0] == 403


def test_protected_operator_cli_register_replay_and_revoke(context, tmp_path, capsys):
    from tests.fixtures.lifecycle_identity import protected

    from ai_support.deployment_control.__main__ import main

    database, issuer, _, scope = context
    certificate = issuer.issue()
    binding = protected(
        tmp_path / "binding.json", json.dumps(database.bindings["application"]).encode()
    )
    connection = protected(
        tmp_path / "database.txt", database.migration_urls["application_db"].encode()
    )
    value = {
        "command_id": uuid.uuid4().hex,
        "registration_id": uuid.uuid4().hex,
        "expected_revision": 0,
        "deployment_id": scope,
        "environment_id": "test",
        "service_role": "lifecycle-jobs",
        "instance_id": uuid.uuid4().hex,
        "expires_at": (datetime.now(UTC) + timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    command_file = protected(tmp_path / "command.json", json.dumps(value).encode())
    base = [
        "--binding-file",
        str(binding),
        "--database-file",
        str(connection),
        "--command-file",
        str(command_file),
    ]
    argv = ["register", *base, "--certificate-file", str(certificate[0])]
    assert main(argv) == 0
    first = capsys.readouterr()
    assert first.err == ""
    receipt = json.loads(first.out)
    assert receipt["revision"] == 1
    output_safe = (
        database.migration_urls["application_db"] not in first.out
        and certificate[2].decode() not in first.out
    )
    assert output_safe
    assert main(argv) == 0
    assert capsys.readouterr().out == first.out
    revoke_value = {
        key: value[key] for key in ("registration_id", "deployment_id", "environment_id")
    }
    revoke_value.update(command_id=uuid.uuid4().hex, expected_revision=1)
    protected(command_file, json.dumps(revoke_value).encode())
    assert main(["revoke", *base]) == 0
    revoked = json.loads(capsys.readouterr().out)
    assert revoked["revision"] == 2
    with psycopg.connect(database.observer_urls["application_db"]) as observer:
        assert observer.execute(
            "SELECT revision,revoked_at IS NOT NULL FROM aep.lifecycle_registrations WHERE registration_id=%s",
            (value["registration_id"],),
        ).fetchone() == (2, True)


def test_simultaneous_connection_evidence_is_isolated(context):
    _, issuer, boundary, _ = context
    certificates = [issuer.issue(), issuer.issue()]
    registrations = [register(context, certificate)[0] for certificate in certificates]
    with Listener(issuer, boundary) as listener:

        def call(certificate):
            with listener.client(certificate) as client:
                return json.loads(request(client)[1])[1]

        with concurrent.futures.ThreadPoolExecutor(2) as workers:
            results = list(workers.map(call, certificates))
        assert results == [row["instance_id"] for row in registrations]


def test_revoke_serializes_after_admission_and_callback_rollback(context):
    database, issuer, boundary, _ = context
    certificate = issuer.issue()
    registered, _ = register(context, certificate)
    entered = threading.Event()

    def work(connection, registration):
        entered.set()
        connection.execute("SELECT pg_sleep(0.3)")
        return registration

    with Listener(issuer, boundary) as listener, listener.client(certificate) as client:
        listener.callback = work
        with concurrent.futures.ThreadPoolExecutor(2) as workers:
            admission = workers.submit(request, client)
            assert entered.wait(2)
            revocation = workers.submit(revoke, context, registered)
            assert admission.result()[0] == 200
            assert revocation.result()["revision"] == 2
        assert request(client)[0] == 403
    # A runtime write in a deliberately separate fixture table must roll back.
    table = "identity_fixture_" + uuid.uuid4().hex
    with psycopg.connect(database.migration_urls["application_db"]) as owner:
        owner.execute(
            sql.SQL("SET LOCAL ROLE {}").format(
                sql.Identifier(database.bindings["application"]["owner_role"])
            )
        )
        owner.execute(sql.SQL("CREATE TABLE aep.{}(value int)").format(sql.Identifier(table)))
        owner.execute(
            sql.SQL("GRANT INSERT,SELECT ON aep.{} TO {}").format(
                sql.Identifier(table),
                sql.Identifier(database.bindings["application"]["runtime_role"]),
            )
        )
    certificate = issuer.issue()
    register(context, certificate)

    def fail(connection, _):
        connection.execute(sql.SQL("INSERT INTO aep.{} VALUES(1)").format(sql.Identifier(table)))
        raise ValueError("Declared local rollback")

    with Listener(issuer, boundary) as listener, listener.client(certificate) as client:
        listener.callback = fail
        assert request(client)[0] == 403
    with psycopg.connect(database.observer_urls["application_db"]) as observer:
        assert observer.execute(
            sql.SQL("SELECT count(*) FROM aep.{}").format(sql.Identifier(table))
        ).fetchone() == (0,)
