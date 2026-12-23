"""Actual TLS/service-login/pool mechanics over declared fixture-owned originals.

The accepted unnumbered purpose migration runs unchanged. Data and TLS-to-worker
correspondence are explicit pretrial fixtures, not genuine signed installation,
ordinary registration/startup delivery, a message client or a Temporal activity.
"""

import asyncio
import copy
import http.client
import json
import socket
import ssl
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from psycopg.conninfo import make_conninfo
from psycopg.types.json import Jsonb
from tests.fixtures import lifecycle_identity
from tests.fixtures.lifecycle_identity import protected
from tests.integration import test_case_initial_application_transport as initial_transport
from tests.integration.backend import test_case_initial_application as initial
from tests.integration.backend import test_case_message_application as message

from ai_support.cases import command_control as service
from ai_support.cases import message_application_app as endpoint
from ai_support.cases.message_application_schema import install_schema
from ai_support.cases.private_application import PrivateCaseASGIApplication
from ai_support.contracts import canonical_json
from ai_support.deployment_control.current_worker_registration_records import parse_evidence
from ai_support.deployment_control.inputs import leaf
from ai_support.deployment_control.worker_registration_purpose_migration import (
    migrate_case_worker_purposes,
    verify_case_worker_purposes,
)

pytestmark = pytest.mark.local_network
initial_database = initial.database
initial_material = initial_transport.material
evidence = initial_transport.evidence
wait_for = initial_transport.wait_for
assert_problem = initial_transport.assert_problem


@pytest.fixture(scope="module")
def database(initial_database):
    with initial_database.connect() as connection:
        install_schema(
            connection,
            initial_database.bindings,
            initial_database.service,
            deployment_id=initial_database.service["deployment_id"],
            environment_id=initial_database.service["environment_id"],
        )
    with initial_database.connect() as connection:
        connection.execute("SET LOCAL search_path=pg_catalog")
        runtime = initial_database.bindings["application"]["runtime_role"]
        migrate_case_worker_purposes(connection, runtime)
        verify_case_worker_purposes(connection, runtime)
    yield initial_database


@pytest.fixture
def material(database, initial_material):
    issuer, certificate, original_paths = initial_material
    paths = dict(original_paths)
    paths["initial_connection_file"] = paths.pop("connection_file")
    paths["command_connection_file"] = protected(
        paths["initial_connection_file"].with_name("command-connection.json"),
        canonical_json(
            {
                "secret_ref": database.service["case_command_control_secret_ref"],
                "conninfo": database.service_urls["case_command_control"],
            }
        ),
    )
    return issuer, certificate, paths


class Listener(initial_transport.Listener):
    """Same real mandatory TLS listener, with both exact service owners joined."""

    def __exit__(self, *_):
        self.server.should_exit = True
        self.thread.join(15)
        assert not self.thread.is_alive()
        self.socket.close()
        owners = (self.app._initial._owner, self.app._command_control)
        assert all(not owner._active and owner._pool.closed for owner in owners)
        with socket.socket() as probe:
            assert probe.connect_ex(("127.0.0.1", self.port)) != 0
        evidence(
            {
                "phase": "listener_absent",
                "port": self.port,
                "thread": self.thread.ident,
                "pools_closed": 2,
                "command_pools": 1,
                "jobs": 0,
            }
        )
        assert self.failure is None


def enrolled(database, certificate, *, message_purpose=True):
    fixture = message.seed(database, message_purpose=False)
    peer = leaf(certificate[3])
    enrollment = copy.deepcopy(fixture["enrollment"])
    proof = copy.deepcopy(fixture["evidence"])
    if peer.not_after < datetime.fromisoformat(enrollment["expires_at"]):
        # A short-lived credential must satisfy the unchanged lifecycle CHECK.
        # Only pre-admission credential evidence is shortened; human authority
        # and configuration originals keep their existing deadlines and bytes.
        enrollment["expires_at"] = peer.not_after.strftime("%Y-%m-%dT%H:%M:%SZ")
        proof["install_response"]["expires_at"] = enrollment["expires_at"]
        for field in ("worker_before", "worker_after", "installer_observation"):
            proof[field]["expires_at"] = peer.not_after.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    if message_purpose:
        enrollment["operation"] = "commit_case_message"
        proof["install_response"]["credential_purpose"] = "commit_case_message"
    proof["enrollment_sha256"] = initial.digest(enrollment)
    proof["certificate_sha256"] = peer.fingerprint
    response = proof["install_response"]
    response.update(
        enrollment_digest=proof["enrollment_sha256"], certificate_sha256=peer.fingerprint
    )
    intent = {
        "schema_version": 1,
        "operation": "install",
        "registration_id": enrollment["registration_id"],
        "pod_uid": enrollment["pod"]["uid"],
        "enrollment_digest": proof["enrollment_sha256"],
        "issuer_trust_digest": proof["issuer_trust_digest"],
        "expires_at": enrollment["expires_at"],
        "csr_sha256": proof["csr_sha256"],
        "certificate_chain_digest": proof["certificate_chain_digest"],
    }
    if message_purpose:
        intent["credential_purpose"] = "commit_case_message"
    response["request_digest"] = initial.digest(intent)
    parse_evidence(canonical_json(proof), enrollment=canonical_json(enrollment))
    initial.fixture_mutation(
        database,
        fixture,
        "UPDATE aep.case_worker_bindings SET enrollment_record=%s,enrollment_bytes=%s,enrollment_sha256=%s,evidence_record=%s,evidence_bytes=%s,evidence_sha256=%s WHERE registration_id=%s",
        (
            Jsonb(enrollment),
            canonical_json(enrollment),
            initial.digest(enrollment),
            Jsonb(proof),
            canonical_json(proof),
            initial.digest(proof),
            enrollment["registration_id"],
        ),
    )
    initial.fixture_mutation(
        database,
        fixture,
        "UPDATE aep.lifecycle_registrations SET certificate_sha256=%s,certificate_not_before=%s,certificate_not_after=%s,expires_at=%s WHERE registration_id=%s",
        (
            peer.fingerprint,
            peer.not_before,
            peer.not_after,
            enrollment["expires_at"],
            enrollment["registration_id"],
        ),
    )
    fixture.update(enrollment=enrollment, evidence=proof)
    fixture["initial_message_rows"] = message.snapshot(database, fixture)["case_messages"]
    return fixture


def configuration_state(database):
    """Independent read-only fingerprints of the one retained configuration."""
    result = {}
    with psycopg.connect(make_conninfo(database.admin_url, dbname="application_db")) as connection:
        for table in (
            "local_platforms",
            "configuration_publication_imports",
            "configuration_publication_heads",
            "configuration_publication_activations",
        ):
            result[table] = connection.execute(
                "SELECT encode(sha256(convert_to(to_jsonb(t)::text,'UTF8')),'hex') FROM aep."
                + table
                + " t WHERE deployment_id=%s AND environment_id=%s ORDER BY 1",
                (database.service["deployment_id"], database.service["environment_id"]),
            ).fetchall()
            assert len(result[table]) == 1
    return result


def coexisting(database, initial_certificate, message_certificate):
    """One pre-admission configuration and Case, with two distinct purpose peers."""
    first = initial_transport.enrolled(database, initial_certificate)
    configuration = configuration_state(database)
    second = copy.deepcopy(first)
    original_id = first["enrollment"]["registration_id"]
    original_pod = first["enrollment"]["pod"]["uid"]
    replacements = {original_id: "message-" + original_id, original_pod: "message-" + original_pod}

    def replace(value):
        if isinstance(value, dict):
            return {key: replace(item) for key, item in value.items()}
        if isinstance(value, list):
            return [replace(item) for item in value]
        return replacements.get(value, value) if isinstance(value, str) else value

    enrollment = replace(second["enrollment"])
    proof = replace(second["evidence"])
    peer = leaf(message_certificate[3])
    enrollment["operation"] = "commit_case_message"
    proof["enrollment_sha256"] = initial.digest(enrollment)
    proof["certificate_sha256"] = peer.fingerprint
    response = proof["install_response"]
    response.update(
        enrollment_digest=proof["enrollment_sha256"],
        certificate_sha256=peer.fingerprint,
        credential_purpose="commit_case_message",
    )
    response["request_digest"] = initial.digest(
        {
            "schema_version": 1,
            "operation": "install",
            "registration_id": enrollment["registration_id"],
            "pod_uid": enrollment["pod"]["uid"],
            "enrollment_digest": proof["enrollment_sha256"],
            "issuer_trust_digest": proof["issuer_trust_digest"],
            "expires_at": enrollment["expires_at"],
            "csr_sha256": proof["csr_sha256"],
            "certificate_chain_digest": proof["certificate_chain_digest"],
            "credential_purpose": "commit_case_message",
        }
    )
    parse_evidence(canonical_json(proof), enrollment=canonical_json(enrollment))
    with psycopg.connect(make_conninfo(database.admin_url, dbname="application_db")) as connection:
        cursor = connection.execute(
            "SELECT * FROM aep.lifecycle_registrations WHERE registration_id=%s", (original_id,)
        )
        registration = dict(
            zip((column.name for column in cursor.description), cursor.fetchone(), strict=True)
        )
        registration.update(
            registration_id=enrollment["registration_id"],
            instance_id=enrollment["pod"]["uid"],
            certificate_sha256=peer.fingerprint,
            certificate_not_before=peer.not_before,
            certificate_not_after=peer.not_after,
        )
        initial.insert(connection, "lifecycle_registrations", registration)
        initial.insert(
            connection,
            "case_worker_bindings",
            {
                "registration_id": enrollment["registration_id"],
                **first["scope"],
                "enrollment_record": enrollment,
                "enrollment_bytes": canonical_json(enrollment),
                "enrollment_sha256": initial.digest(enrollment),
                "evidence_record": proof,
                "evidence_bytes": canonical_json(proof),
                "evidence_sha256": initial.digest(proof),
            },
        )
    second.update(enrollment=enrollment, evidence=proof)
    message.append_message(database, second)
    second["initial_message_rows"] = message.snapshot(database, second)["case_messages"]
    assert configuration_state(database) == configuration
    return first, second, configuration


def message_originals(database, fixture):
    """Require exact intake preservation and select only the declared new command."""
    rows = message.snapshot(database, fixture)["case_messages"]
    command_id = fixture["message_body"]["command_id"]
    retained = [row for row in rows if row[0].get("command_id") != command_id]
    assert retained == fixture["initial_message_rows"]
    return [row for row in rows if row[0].get("command_id") == command_id]


def path_for(fixture):
    return "/internal/v1/cases/" + fixture["identity"]["case_id"] + "/messages/commit"


def request(client, fixture, *, raw=None, path=None, method="POST", headers=None):
    client.request(
        method,
        path or path_for(fixture),
        body=canonical_json(fixture["message_body"]) if raw is None else raw,
        headers={"content-type": "application/json", **(headers or {})},
    )
    response = client.getresponse()
    return response.status, response.read(), dict(response.getheaders())


def settled(database):
    def idle():
        with psycopg.connect(
            make_conninfo(database.admin_url, dbname="application_db"), autocommit=True
        ) as connection:
            return connection.execute(
                "SELECT count(*) FROM pg_stat_activity WHERE application_name='aep.case-command-control' AND state<>'idle'"
            ).fetchone() == (0,)

    wait_for(idle)


def test_actual_mtls_message_commit_replay_shared_pool_and_initial_route(database, material):
    issuer, certificate, paths = material
    initial_certificate = issuer.issue()
    initial_fixture, fixture, configuration = coexisting(database, initial_certificate, certificate)
    with Listener(issuer, PrivateCaseASGIApplication(**paths)) as listener:
        pool = listener.app._command_control._pool
        assert listener.app._message._owner is listener.app._command_control
        with listener.client(initial_certificate) as client:
            initial_result = initial_transport.request(client, initial_fixture)
            assert initial_result[0] == 200 and json.loads(initial_result[1])["status"] == "applied"
        assert configuration_state(database) == configuration
        with listener.client(certificate) as client:
            first = request(client, fixture)
            assert first[0] == 200 and json.loads(first[1])["status"] == "applied"
            assert request(client, fixture)[1] == first[1]
        assert configuration_state(database) == configuration
        with listener.client(initial_certificate) as client:
            assert initial_transport.request(client, initial_fixture)[1] == initial_result[1]
        assert listener.app._command_control._pool is pool
        assert pool.get_stats()["pool_max"] == database.service["case_command_control_pool_limit"]
        settled(database)
    state = message.snapshot(database, fixture)
    assert len(message_originals(database, fixture)) == 1
    assert len(state["case_messages"]) == len(fixture["initial_message_rows"]) + 1
    assert len(state["case_transitions"]) == 2
    assert json.loads(first[1])["sequence"] == fixture["message_body"]["transition_sequence"]
    assert configuration_state(database) == configuration
    evidence({"phase": "shared_configuration_retained", "fingerprints": configuration})


@pytest.mark.parametrize("kind", ["missing_certificate", "wrong_peer", "initial_purpose"])
def test_actual_tls_or_purpose_refuses_without_mutation(database, material, kind):
    issuer, certificate, paths = material
    fixture = enrolled(database, certificate, message_purpose=kind != "initial_purpose")
    before = message.snapshot(database, fixture)
    with Listener(issuer, PrivateCaseASGIApplication(**paths)) as listener:
        if kind == "missing_certificate":
            with (
                listener.client() as client,
                pytest.raises((ssl.SSLError, OSError, http.client.HTTPException)),
            ):
                request(client, fixture)
        else:
            with listener.client(issuer.issue() if kind == "wrong_peer" else certificate) as client:
                assert_problem(request(client, fixture), 403)
    assert message.snapshot(database, fixture) == before


@pytest.mark.parametrize(
    "change,status",
    [
        ("initial_sequence", 422),
        ("oversize", 413),
        ("duplicate", 400),
        ("extra", 422),
        ("wrong_digest", 409),
        ("peer_header", 403),
        ("wrong_path", 404),
        ("method", 405),
    ],
)
def test_actual_closed_route_and_message_request(database, material, change, status):
    issuer, certificate, paths = material
    fixture = enrolled(database, certificate)
    before = message.snapshot(database, fixture)
    body = dict(fixture["message_body"])
    options = {}
    if change == "initial_sequence":
        body["transition_sequence"] = 1
    elif change == "oversize":
        options["raw"] = b"x" * 4097
    elif change == "duplicate":
        options["raw"] = canonical_json(body)[:-1] + b',"schema_version":1}'
    elif change == "extra":
        body["authority"] = True
    elif change == "wrong_digest":
        body["decision_digest"] = "0" * 64
    elif change == "peer_header":
        options["headers"] = {"x-peer-certificate": "forged"}
    elif change == "wrong_path":
        options["path"] = path_for(fixture) + "/extra"
    elif change == "method":
        options["method"] = "GET"
    options.setdefault("raw", canonical_json(body))
    with (
        Listener(issuer, PrivateCaseASGIApplication(**paths)) as listener,
        listener.client(certificate) as client,
    ):
        assert_problem(request(client, fixture, **options), status)
    assert message.snapshot(database, fixture) == before


def test_concurrent_requests_share_one_message_original(database, material):
    issuer, certificate, paths = material
    fixture = enrolled(database, certificate)
    with Listener(issuer, PrivateCaseASGIApplication(**paths)) as listener:

        def send(_):
            with listener.client(certificate) as client:
                return request(client, fixture)

        with ThreadPoolExecutor(max_workers=4) as jobs:
            results = list(jobs.map(send, range(4)))
        assert all(result[0] == 200 and result[1] == results[0][1] for result in results)
    assert len(message_originals(database, fixture)) == 1


def test_pool_exhaustion_is_bounded_and_returns_exact_leases(database, material):
    issuer, certificate, paths = material
    fixture = enrolled(database, certificate)
    before = message.snapshot(database, fixture)
    with Listener(issuer, PrivateCaseASGIApplication(**paths)) as listener:
        pool = listener.app._command_control._pool
        leases = []
        try:
            for _ in range(database.service["case_command_control_pool_limit"]):
                leases.append(
                    asyncio.run_coroutine_threadsafe(pool.getconn(timeout=2), listener.loop).result(
                        3
                    )
                )
            with listener.client(certificate) as client:
                started = time.monotonic()
                assert_problem(request(client, fixture), 503)
                assert 1.8 < time.monotonic() - started < 4
            assert message.snapshot(database, fixture) == before
            assert not listener.app._command_control._active
        finally:
            for connection in leases:
                asyncio.run_coroutine_threadsafe(pool.putconn(connection), listener.loop).result(3)
        with listener.client(certificate) as client:
            assert request(client, fixture)[0] == 200


@pytest.mark.parametrize("phase,status", [("before_commit", 500), ("lost_ack", 503)])
def test_lost_reply_is_unknown_discards_and_never_retries(
    database, material, monkeypatch, phase, status
):
    issuer, certificate, paths = material
    fixture = enrolled(database, certificate)
    execute = psycopg.AsyncConnection.execute
    calls, committing = [], []

    async def fail(connection, query, *args, **kwargs):
        result = await execute(connection, query, *args, **kwargs)
        if query == service.SQL:
            calls.append(connection)
        if query == (service.SQL if phase == "before_commit" else "COMMIT"):
            if phase == "lost_ack":
                committing.append(connection)
            raise (RuntimeError if phase == "before_commit" else psycopg.OperationalError)(
                "fixture failure"
            )
        return result

    with Listener(issuer, PrivateCaseASGIApplication(**paths)) as listener:
        with monkeypatch.context() as control:
            control.setattr(psycopg.AsyncConnection, "execute", fail)
            with listener.client(certificate) as client:
                assert_problem(request(client, fixture), status)
            assert len(calls) == 1
            assert not listener.app._command_control._active
            assert all(connection.closed for connection in committing)
        assert len(message_originals(database, fixture)) == (phase == "lost_ack")
        with listener.client(certificate) as client:
            result = request(client, fixture)
            assert result[0] == 200 and request(client, fixture)[1] == result[1]
    assert len(message_originals(database, fixture)) == 1


@pytest.mark.parametrize("phase", ["before_commit", "after_commit"])
def test_actual_disconnect_joins_commit_boundary(database, material, monkeypatch, phase):
    issuer, certificate, paths = material
    fixture = enrolled(database, certificate)
    execute = psycopg.AsyncConnection.execute
    reached = threading.Event()

    async def delay(connection, query, *args, **kwargs):
        result = await execute(connection, query, *args, **kwargs)
        if query == (service.SQL if phase == "before_commit" else "COMMIT"):
            reached.set()
            await asyncio.sleep(60)
        return result

    with Listener(issuer, PrivateCaseASGIApplication(**paths)) as listener:
        with monkeypatch.context() as control:
            control.setattr(psycopg.AsyncConnection, "execute", delay)
            with listener.client(certificate) as client:
                client.request(
                    "POST",
                    path_for(fixture),
                    canonical_json(fixture["message_body"]),
                    {"content-type": "application/json"},
                )
                assert reached.wait(5)
                client.close()
                wait_for(lambda: not listener.app._command_control._active)
                settled(database)
        assert len(message_originals(database, fixture)) == (phase == "after_commit")
        with listener.client(certificate) as client:
            assert request(client, fixture)[0] == 200


def command_paths(paths):
    return {
        **{
            key: value
            for key, value in paths.items()
            if key not in {"initial_connection_file", "command_connection_file"}
        },
        "connection_file": paths["command_connection_file"],
    }


def test_changed_protected_file_refuses_before_sql(database, material):
    issuer, certificate, paths = material
    fixture = enrolled(database, certificate)
    before = message.snapshot(database, fixture)
    path = paths["command_connection_file"]
    original = path.read_bytes()
    with Listener(issuer, PrivateCaseASGIApplication(**paths)) as listener:
        try:
            path.write_bytes(b"changed protected fixture")
            with listener.client(certificate) as client:
                assert_problem(request(client, fixture), 503)
            assert message.snapshot(database, fixture) == before
        finally:
            path.write_bytes(original)
        with listener.client(certificate) as client:
            assert request(client, fixture)[0] == 200


@pytest.mark.parametrize("change", ["sequence", "noncanonical", "shape", "status"])
def test_corrupt_sql_receipt_refuses_and_rolls_back(database, material, monkeypatch, change):
    issuer, certificate, paths = material
    fixture = enrolled(database, certificate)
    before = message.snapshot(database, fixture)
    execute = psycopg.AsyncConnection.execute

    async def corrupt(connection, query, *args, **kwargs):
        cursor = await execute(connection, query, *args, **kwargs)
        if query != service.SQL:
            return cursor
        row = await cursor.fetchone()
        value = json.loads(bytes(row[0]))
        if change == "sequence":
            value["sequence"] += 1
        elif change == "status":
            value["status"] = "received"
        wire = canonical_json(value)
        if change == "noncanonical":
            wire += b" "

        class Cursor:
            async def fetchone(self):
                return (wire, b"extra") if change == "shape" else (wire,)

        return Cursor()

    with Listener(issuer, PrivateCaseASGIApplication(**paths)) as listener:
        with monkeypatch.context() as control:
            control.setattr(psycopg.AsyncConnection, "execute", corrupt)
            with listener.client(certificate) as client:
                assert_problem(request(client, fixture), 500)
        assert message.snapshot(database, fixture) == before
        assert not listener.app._command_control._active


def test_actual_transaction_limits_and_identity_on_same_connection(database, material, monkeypatch):
    issuer, certificate, paths = material
    fixture = enrolled(database, certificate)
    execute = psycopg.AsyncConnection.execute
    observations, calls = [], []

    async def observe(connection, query, *args, **kwargs):
        if query == service.SQL:
            row = await (
                await execute(
                    connection,
                    "SELECT session_user,current_user,current_setting('transaction_isolation'),"
                    "current_setting('lock_timeout'),current_setting('statement_timeout'),"
                    "current_setting('transaction_timeout'),current_setting('idle_in_transaction_session_timeout')",
                )
            ).fetchone()
            observations.append(row)
        if query in {service.SQL, "COMMIT"}:
            calls.append((query, connection))
        return await execute(connection, query, *args, **kwargs)

    with (
        Listener(issuer, PrivateCaseASGIApplication(**paths)) as listener,
        monkeypatch.context() as control,
    ):
        control.setattr(psycopg.AsyncConnection, "execute", observe)
        with listener.client(certificate) as client:
            assert request(client, fixture)[0] == 200
    role = database.service["case_command_control_role"]
    assert observations == [(role, role, "read committed", "2s", "5s", "10s", "5s")]
    assert [query for query, _ in calls] == [service.SQL, "COMMIT"]
    assert calls[0][1] is calls[1][1]


@pytest.mark.parametrize("mode", ["timeout", "disconnect"])
def test_real_sql_lock_bound_and_disconnect(database, material, mode):
    issuer, certificate, paths = material
    fixture = enrolled(database, certificate)
    before = message.snapshot(database, fixture)
    with Listener(issuer, PrivateCaseASGIApplication(**paths)) as listener:
        with psycopg.connect(make_conninfo(database.admin_url, dbname="application_db")) as blocker:
            blocker.execute(
                "SELECT 1 FROM aep.tenants WHERE tenant_id=%s FOR UPDATE",
                (fixture["scope"]["tenant_id"],),
            )
            with listener.client(certificate) as client:
                if mode == "timeout":
                    started = time.monotonic()
                    assert_problem(request(client, fixture), 503)
                    assert 1.8 < time.monotonic() - started < 5
                else:
                    client.request(
                        "POST",
                        path_for(fixture),
                        canonical_json(fixture["message_body"]),
                        {"content-type": "application/json"},
                    )
                    wait_for(lambda: any(blocked for _, _, blocked in activity(database)))
                    client.close()
                wait_for(lambda: not listener.app._command_control._active)
                settled(database)
                assert message.snapshot(database, fixture) == before
        with listener.client(certificate) as client:
            assert request(client, fixture)[0] == 200


def activity(database):
    with psycopg.connect(make_conninfo(database.admin_url, dbname="application_db")) as connection:
        return connection.execute(
            "SELECT pid,state,pg_blocking_pids(pid) FROM pg_stat_activity WHERE usename=%s AND application_name='aep.case-command-control'",
            (database.service["case_command_control_role"],),
        ).fetchall()


@pytest.mark.parametrize(
    "phase", ["startup_return", "failure_close", "failure_return", "shutdown_close"]
)
def test_lifecycle_cancellation_joins_actual_cleanup(database, material, monkeypatch, phase):
    """Repeated cancellation cannot detach the one actual lease/pool cleanup."""
    _, _, paths = material
    role = database.service["case_command_control_role"]
    function = "aep.commit_case_message(text,bytea,text,timestamptz,timestamptz)"
    refused = phase.startswith("failure_")

    async def verify():
        previous = set(asyncio.all_tasks())
        owner = service.CaseCommandControl(**command_paths(paths))
        pool = owner._pool
        captured, completed_returns, delayed_calls = [], [], []
        reached, release = asyncio.Event(), asyncio.Event()
        getconn = service.AsyncConnectionPool.getconn
        putconn = service.AsyncConnectionPool.putconn
        close_connection = psycopg.AsyncConnection.close
        pool_close_connection = service.AsyncConnectionPool._close_connection

        async def capture(actual_pool, *args, **kwargs):
            connection = await getconn(actual_pool, *args, **kwargs)
            if actual_pool is pool:
                captured.append(connection)
            return connection

        async def barrier():
            delayed_calls.append(phase)
            reached.set()
            await release.wait()

        async def return_lease(actual_pool, connection):
            if actual_pool is pool and phase in {"startup_return", "failure_return"}:
                await barrier()
            await putconn(actual_pool, connection)
            if actual_pool is pool:
                completed_returns.append(connection)

        async def close_lease(connection):
            if connection in captured and phase == "failure_close":
                await barrier()
            await close_connection(connection)

        async def close_idle(actual_pool, connection):
            if actual_pool is pool and phase == "shutdown_close":
                await barrier()
            await pool_close_connection(actual_pool, connection)

        with monkeypatch.context() as control:
            control.setattr(service.AsyncConnectionPool, "getconn", capture)
            control.setattr(service.AsyncConnectionPool, "putconn", return_lease)
            control.setattr(psycopg.AsyncConnection, "close", close_lease)
            control.setattr(service.AsyncConnectionPool, "_close_connection", close_idle)
            if phase == "shutdown_close":
                await owner.open()
            operation = asyncio.create_task(
                owner.close() if phase == "shutdown_close" else owner.open()
            )
            try:
                await asyncio.wait_for(reached.wait(), 3)
                operation.cancel()
                await asyncio.sleep(0.03)
                assert not operation.done(), "Lifecycle cleanup custody was abandoned"
                operation.cancel()
                await asyncio.sleep(0.03)
                assert not operation.done(), "Repeated cancellation abandoned cleanup"
                release.set()
                with pytest.raises(asyncio.CancelledError):
                    await operation
                assert delayed_calls == [phase] and len(captured) == 1
                assert completed_returns == captured
                assert pool.closed and not owner._opened
                assert all(connection.closed for connection in captured)
            finally:
                release.set()
                with suppress(asyncio.CancelledError, ValueError):
                    await asyncio.wait_for(asyncio.shield(operation), 5)
                # Exact failed-trial recovery, after the product assertion.
                recovered = False
                for connection in captured:
                    if not connection.closed:
                        await close_connection(connection)
                        recovered = True
                    if connection not in completed_returns:
                        await putconn(pool, connection)
                        recovered = True
                await owner.close()
                assert pool.closed and not owner._active
                assert all(connection.closed for connection in captured)
                await asyncio.sleep(0)
                assert not {task for task in asyncio.all_tasks() - previous if not task.done()}
                evidence(
                    {
                        "phase": "lifecycle_cleanup_absent",
                        "control": phase,
                        "leases": len(captured),
                        "pool_closed": pool.closed,
                        "jobs": 0,
                        "fixture_recovery": recovered,
                    }
                )

    with psycopg.connect(
        make_conninfo(database.admin_url, dbname="application_db"), autocommit=True
    ) as admin:
        if refused:
            admin.execute(f'REVOKE EXECUTE ON FUNCTION {function} FROM "{role}"')
        try:
            asyncio.run(verify())
        finally:
            if refused:
                admin.execute(f'GRANT EXECUTE ON FUNCTION {function} TO "{role}"')
    assert activity(database) == []


def test_disconnect_joins_single_connection_return(database, material, monkeypatch):
    """Delay only the final pool return after real COMMIT; retain its custody."""
    issuer, certificate, paths = material
    fixture = enrolled(database, certificate)
    reached, release, returned = threading.Event(), threading.Event(), threading.Event()
    captured = []
    original = service.AsyncConnectionPool.putconn
    with Listener(issuer, PrivateCaseASGIApplication(**paths)) as listener:
        pool = listener.app._command_control._pool

        async def delayed(owner, connection):
            if owner is pool:
                captured.append(connection)
                reached.set()
                while not release.is_set():
                    await asyncio.sleep(0.01)
            await original(owner, connection)
            if owner is pool:
                returned.set()

        with monkeypatch.context() as control:
            control.setattr(service.AsyncConnectionPool, "putconn", delayed)
            try:
                with listener.client(certificate) as client:
                    client.request(
                        "POST",
                        path_for(fixture),
                        body=canonical_json(fixture["message_body"]),
                        headers={"content-type": "application/json"},
                    )
                    assert reached.wait(5)
                    client.close()
                deadline = time.monotonic() + 3
                while (
                    listener.app._command_control._active
                    and not any(task.cancelling() for task in listener.app._command_control._active)
                    and time.monotonic() < deadline
                ):
                    time.sleep(0.01)
                assert listener.app._command_control._active, (
                    "Connection return custody was abandoned"
                )
                assert not returned.is_set() and len(captured) == 1
            finally:
                release.set()
                deadline = time.monotonic() + 3
                while listener.app._command_control._active and time.monotonic() < deadline:
                    time.sleep(0.01)
                # Red-control recovery only: return the exact abandoned lease.
                # This cannot satisfy the preceding product-owned assertion.
                if captured and not returned.is_set() and not listener.app._command_control._active:
                    asyncio.run_coroutine_threadsafe(
                        original(pool, captured[0]), listener.loop
                    ).result(3)
                    evidence({"phase": "fault_fixture_recovered_abandoned_return"})
            assert returned.is_set() and not listener.app._command_control._active
        settled(database)
        assert len(message_originals(database, fixture)) == 1
        with listener.client(certificate) as client:
            assert request(client, fixture)[0] == 200
    assert len(message_originals(database, fixture)) == 1


@pytest.mark.parametrize("phase", ["before_commit", "after_commit"])
def test_request_deadline_joins_injected_commit_boundary(database, material, monkeypatch, phase):
    issuer, certificate, paths = material
    fixture = enrolled(database, certificate)
    reached = threading.Event()
    original = psycopg.AsyncConnection.execute

    async def delayed(connection, query, *args, **kwargs):
        result = await original(connection, query, *args, **kwargs)
        if query == (service.SQL if phase == "before_commit" else "COMMIT"):
            reached.set()
            await asyncio.sleep(60)
        return result

    with Listener(issuer, PrivateCaseASGIApplication(**paths)) as listener:
        with monkeypatch.context() as control:
            control.setattr(endpoint, "REQUEST_SECONDS", 0.2)
            control.setattr(psycopg.AsyncConnection, "execute", delayed)
            with listener.client(certificate) as client:
                assert_problem(request(client, fixture), 503)
            assert reached.is_set() and not listener.app._command_control._active
            settled(database)
        assert len(message_originals(database, fixture)) == (phase == "after_commit")
        with listener.client(certificate) as client:
            assert request(client, fixture)[0] == 200
    assert len(message_originals(database, fixture)) == 1


def test_previously_verified_tls_leaf_expiry_is_checked_by_actual_sql(
    database, material, monkeypatch
):
    issuer, _, paths = material

    class ExpiringFixtureTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) - timedelta(days=1) + timedelta(seconds=3)

    with monkeypatch.context() as control:
        control.setattr(lifecycle_identity, "datetime", ExpiringFixtureTime)
        short = issuer.issue()
    peer = leaf(short[3])
    fixture = enrolled(database, short)
    with (
        Listener(issuer, PrivateCaseASGIApplication(**paths)) as listener,
        listener.client(short) as client,
    ):
        client.connect()
        assert request(client, fixture)[0] == 200
        before = message.snapshot(database, fixture)
        time.sleep(max(0, (peer.not_after - datetime.now(UTC)).total_seconds()) + 0.1)
        assert_problem(request(client, fixture), 401)
    assert message.snapshot(database, fixture) == before
