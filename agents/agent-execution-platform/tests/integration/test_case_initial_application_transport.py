"""Actual private TLS/SQL transport over declared current-authority fixtures.

The SQL setup is the accepted writer fixture, not a genuine C10 publisher or
signed installation. Fault injections are explicitly local transport trials.
"""

import asyncio
import copy
import hashlib
import http.client
import json
import os
import socket
import ssl
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path

import psycopg
import pytest
import uvicorn
from psycopg.conninfo import make_conninfo
from psycopg.types.json import Jsonb
from tests.fixtures import lifecycle_identity
from tests.fixtures.lifecycle_identity import Issuer, protected
from tests.integration.backend.test_case_initial_application import database as database
from tests.integration.backend.test_case_initial_application import (
    fixture_mutation,
    seed,
    snapshot,
)

from ai_support.cases import initial_application as service
from ai_support.cases import initial_application_app as endpoint
from ai_support.cases.initial_original import read_initial_create_original
from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.deployment_control.inputs import leaf

pytestmark = pytest.mark.local_network


def evidence(value):
    path = os.environ.get("AEP_TRANSPORT_EVIDENCE")
    if path:
        with Path(path).open("a") as stream:
            stream.write(json.dumps(value, sort_keys=True) + "\n")


class Listener:
    """Own a real mandatory-mTLS listener and its concrete pool in one event loop."""

    def __init__(self, issuer, app):
        self.issuer, self.app = issuer, app
        cert, key, _, _ = issuer.issue(server=True)
        self.config = app.private_config(
            host="127.0.0.1", port=0, certificate_file=cert, key_file=key, ca_file=issuer.path
        )
        self.socket = socket.socket()
        self.socket.bind(("127.0.0.1", 0))
        self.socket.listen(16)
        self.port = self.socket.getsockname()[1]
        self.server = uvicorn.Server(self.config)
        self.thread = threading.Thread(target=self.run)
        self.failure = None
        self.loop = None

    def run(self):
        async def serve():
            self.loop = asyncio.get_running_loop()
            try:
                await self.app.open()
                await self.server.serve(sockets=[self.socket])
            finally:
                await self.app.close()

        try:
            asyncio.run(serve())
        except BaseException as error:
            self.failure = type(error).__name__

    def __enter__(self):
        self.thread.start()
        deadline = time.monotonic() + 6
        while not self.server.started:
            if self.failure or not self.thread.is_alive() or time.monotonic() >= deadline:
                self.__exit__(None, None, None)
                raise RuntimeError(
                    "Controlled transport listener startup failed: " + str(self.failure)
                )
            time.sleep(0.01)
        evidence({"phase": "listener_started", "port": self.port, "thread": self.thread.ident})
        return self

    def __exit__(self, *_):
        self.server.should_exit = True
        self.thread.join(15)
        assert not self.thread.is_alive()
        self.socket.close()
        assert not self.app._owner._active
        assert self.app._owner._pool.closed
        with socket.socket() as probe:
            assert probe.connect_ex(("127.0.0.1", self.port)) != 0
        evidence(
            {
                "phase": "listener_absent",
                "port": self.port,
                "thread": self.thread.ident,
                "pool_closed": True,
                "jobs": 0,
            }
        )
        assert self.failure is None

    def context(self, certificate=None):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_verify_locations(self.issuer.path)
        if certificate:
            context.load_cert_chain(*certificate[:2])
        return context

    def client(self, certificate=None):
        return closing(
            http.client.HTTPSConnection(
                "localhost", self.port, timeout=8, context=self.context(certificate)
            )
        )


@pytest.fixture
def material(database, tmp_path):
    # Every protected path and socket is task owned, and is removed by this owner.
    tmp_path.chmod(0o700)
    issuer = Issuer(tmp_path)
    certificate = issuer.issue()
    paths = {
        "bindings_file": protected(tmp_path / "domains.json", canonical_json(database.bindings)),
        "service_binding_file": protected(
            tmp_path / "service.json", canonical_json(database.service)
        ),
        "connection_file": protected(
            tmp_path / "connection.json",
            canonical_json(
                {
                    "secret_ref": database.service["case_initial_writer_secret_ref"],
                    "conninfo": database.service_urls["case_initial_writer"],
                }
            ),
        ),
        "deployment_id": database.service["deployment_id"],
        "environment_id": database.service["environment_id"],
    }
    yield issuer, certificate, paths
    for path in tmp_path.iterdir():
        assert path.is_file() or path.is_symlink()
        path.unlink()
    assert not tuple(tmp_path.iterdir())
    tmp_path.rmdir()
    evidence({"phase": "protected_material_removed", "directory": str(tmp_path)})


def enrolled(database, certificate):
    """Declared pretrial TLS leaf correspondence; not a registrar claim."""
    fixture = seed(database)
    peer = leaf(certificate[3])
    value = copy.deepcopy(fixture["evidence"])
    value["certificate_sha256"] = peer.fingerprint
    value["install_response"]["certificate_sha256"] = peer.fingerprint
    raw = canonical_json(value)
    fixture_mutation(
        database,
        fixture,
        "UPDATE aep.case_worker_bindings SET evidence_record=%s,evidence_bytes=%s,evidence_sha256=%s WHERE registration_id=%s",
        (
            Jsonb(value),
            raw,
            hashlib.sha256(raw).hexdigest(),
            fixture["enrollment"]["registration_id"],
        ),
    )
    fixture_mutation(
        database,
        fixture,
        "UPDATE aep.lifecycle_registrations SET certificate_sha256=%s,certificate_not_before=%s,certificate_not_after=%s WHERE registration_id=%s",
        (
            peer.fingerprint,
            peer.not_before,
            peer.not_after,
            fixture["enrollment"]["registration_id"],
        ),
    )
    fixture["evidence"] = value
    return fixture


def path_for(fixture):
    return "/internal/v1/cases/" + fixture["identity"]["case_id"] + "/initial-create/commit"


def request(client, fixture, *, raw=None, path=None, method="POST", headers=None):
    if raw is None:
        raw = canonical_json(fixture["body"])
    supplied = {"content-type": "application/json", **(headers or {})}
    client.request(method, path or path_for(fixture), body=raw, headers=supplied)
    response = client.getresponse()
    return response.status, response.read(), dict(response.getheaders())


def assert_problem(response, status):
    code, raw, headers = response
    assert code == status and headers["cache-control"] == "no-store"
    value = json.loads(raw)
    assert value["status"] == status and len(value["correlation_id"]) == 32
    assert value["correlation_id"] == headers["x-correlation-id"]
    ContractRegistry().validate("Error", value)


def test_actual_mtls_dedicated_sql_commit_ack_and_exact_replay(database, material):
    issuer, certificate, paths = material
    fixture = enrolled(database, certificate)
    with (
        Listener(issuer, endpoint.InitialCaseASGIApplication(**paths)) as listener,
        listener.client(certificate) as client,
    ):
        first = request(client, fixture)
        assert first[0] == 200, first[:2]
        assert json.loads(first[1])["status"] == "applied"
        second = request(client, fixture)
        assert second[0] == 200 and second[1] == first[1]
        assert first[2]["cache-control"] == "no-store"
        assert first[2]["x-correlation-id"] != second[2]["x-correlation-id"]
    with database.connect() as connection:
        connection.execute(
            "SELECT set_config('aep.tenant_id',%s,true),set_config('aep.project_id',%s,true)",
            tuple(fixture["scope"].values()),
        )
        original = read_initial_create_original(
            connection,
            ContractRegistry(),
            **fixture["scope"],
            case_id=fixture["identity"]["case_id"],
        )
        assert original.receipt.canonical_bytes == first[1]
    state = snapshot(database, fixture)
    assert len(state["case_transitions"]) == len(state["case_events"]) == 1


@pytest.mark.parametrize("kind", ["missing", "untrusted", "expired", "wrong_purpose"])
def test_actual_tls_handshake_refuses_without_journal_changes(database, material, kind):
    issuer, certificate, paths = material
    fixture = enrolled(database, certificate)
    before = snapshot(database, fixture)
    peer = None
    if kind == "untrusted":
        peer = Issuer(issuer.directory).issue()
    elif kind != "missing":
        peer = issuer.issue(**{kind: True})
    with (
        Listener(issuer, endpoint.InitialCaseASGIApplication(**paths)) as listener,
        listener.client(peer) as client,
        pytest.raises((ssl.SSLError, ConnectionError, http.client.RemoteDisconnected)),
    ):
        request(client, fixture)
    assert snapshot(database, fixture) == before


@pytest.mark.parametrize(
    "change",
    [
        "service_field",
        "digest",
        "environment",
        "reference",
        "role",
        "database",
        "options",
        "service",
        "permission",
        "ambient",
    ],
)
def test_protected_startup_material_refuses(database, material, monkeypatch, change):
    _, _, paths = material
    if change in {"service_field", "digest", "environment"}:
        value = json.loads(paths["service_binding_file"].read_bytes())
        if change == "service_field":
            value.pop("case_initial_writer_pool_limit")
        elif change == "digest":
            value["domain_binding_sha256"] = "0" * 64
        else:
            value["environment_id"] = "another-environment"
        paths["service_binding_file"].write_bytes(canonical_json(value))
    elif change == "permission":
        paths["connection_file"].chmod(0o644)
    elif change == "ambient":
        monkeypatch.setenv("PGOPTIONS", "-c role=fixture_admin")
    else:
        value = json.loads(paths["connection_file"].read_bytes())
        if change == "reference":
            value["secret_ref"] = "wrong-reference"
        else:
            options = {
                "role": {"user": database.bindings["application"]["runtime_role"]},
                "database": {"dbname": "knowledge_db"},
                "options": {"options": "-c role=fixture_admin"},
                "service": {"service": "untrusted-service"},
            }[change]
            value["conninfo"] = make_conninfo(value["conninfo"], **options)
        paths["connection_file"].write_bytes(canonical_json(value))
    with pytest.raises(ValueError) as error:
        endpoint.InitialCaseASGIApplication(**paths)
    assert str(error.value) == "Protected initial Case startup material required"


@pytest.mark.parametrize("change", ["inherit", "membership", "dml", "missing_execute"])
def test_actual_unsafe_login_is_refused_and_pool_closed(database, material, change):
    _, _, paths = material
    role = database.service["case_initial_writer_role"]
    runtime = database.bindings["application"]["runtime_role"]
    statements = {
        "inherit": (f'ALTER ROLE "{role}" INHERIT', f'ALTER ROLE "{role}" NOINHERIT'),
        "membership": (f'GRANT "{runtime}" TO "{role}"', f'REVOKE "{runtime}" FROM "{role}"'),
        "dml": (
            f'GRANT UPDATE ON aep.command_receipts TO "{role}"',
            f'REVOKE UPDATE ON aep.command_receipts FROM "{role}"',
        ),
        "missing_execute": (
            f'REVOKE EXECUTE ON FUNCTION aep.commit_initial_create(text,bytea,text,timestamptz,timestamptz) FROM "{role}"',
            f'GRANT EXECUTE ON FUNCTION aep.commit_initial_create(text,bytea,text,timestamptz,timestamptz) TO "{role}"',
        ),
    }
    with psycopg.connect(
        make_conninfo(database.admin_url, dbname="application_db"), autocommit=True
    ) as admin:
        admin.execute(statements[change][0])
        app = endpoint.InitialCaseASGIApplication(**paths)

        async def verify():
            try:
                with pytest.raises(ValueError, match="startup identity unavailable"):
                    await app.open()
                assert app._owner._pool.closed
            finally:
                await app.close()

        try:
            asyncio.run(verify())
        finally:
            admin.execute(statements[change][1])


@pytest.mark.parametrize(
    "phase", ["startup_return", "failure_close", "failure_return", "shutdown_close"]
)
def test_lifecycle_cancellation_joins_actual_cleanup(database, material, monkeypatch, phase):
    """Repeated cancellation cannot detach the one actual lease/pool cleanup."""
    _, _, paths = material
    role = database.service["case_initial_writer_role"]
    function = "aep.commit_initial_create(text,bytea,text,timestamptz,timestamptz)"
    refused = phase.startswith("failure_")

    async def verify():
        previous = set(asyncio.all_tasks())
        owner = endpoint.InitialCaseASGIApplication(**paths)._owner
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


@pytest.mark.parametrize("kind,expected", [("expired", "expired"), ("revoked", "rejected")])
def test_negative_business_receipt_is_success_200(database, material, kind, expected):
    issuer, certificate, paths = material
    fixture = enrolled(database, certificate)
    expression = (
        "expires_at=clock_timestamp()-interval '1 second'" if kind == "expired" else "revoked=true"
    )
    fixture_mutation(
        database,
        fixture,
        "UPDATE aep.sessions SET " + expression + " WHERE tenant_id=%s",
        (fixture["scope"]["tenant_id"],),
    )
    with (
        Listener(issuer, endpoint.InitialCaseASGIApplication(**paths)) as listener,
        listener.client(certificate) as client,
    ):
        first = request(client, fixture)
        assert first[0] == 200 and json.loads(first[1])["status"] == expected
        assert request(client, fixture)[1] == first[1]
    state = snapshot(database, fixture)
    assert (
        len(state["case_transitions"]) == 1
        and not state["case_events"]
        and not state["case_projections"]
    )


def activity(database):
    with psycopg.connect(make_conninfo(database.admin_url, dbname="application_db")) as connection:
        return connection.execute(
            "SELECT pid,state,pg_blocking_pids(pid) FROM pg_stat_activity WHERE usename=%s AND application_name='aep.case-initial-writer'",
            (database.service["case_initial_writer_role"],),
        ).fetchall()


def wait_for(predicate, seconds=5):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("Owned fixture condition did not settle")


def settled(database):
    wait_for(lambda: all(state == "idle" for _, state, _ in activity(database)))


def test_actual_disconnect_cancels_and_joins_blocked_sql(database, material):
    issuer, certificate, paths = material
    fixture = enrolled(database, certificate)
    before = snapshot(database, fixture)
    with Listener(issuer, endpoint.InitialCaseASGIApplication(**paths)) as listener:
        with psycopg.connect(make_conninfo(database.admin_url, dbname="application_db")) as blocker:
            blocker.execute(
                "SELECT 1 FROM aep.tenants WHERE tenant_id=%s FOR UPDATE",
                (fixture["scope"]["tenant_id"],),
            )
            with listener.client(certificate) as client:
                client.request(
                    "POST",
                    path_for(fixture),
                    canonical_json(fixture["body"]),
                    {"content-type": "application/json"},
                )
                wait_for(lambda: any(blocked for _, _, blocked in activity(database)))
                client.close()
                settled(database)
                assert not listener.app._owner._active
                assert snapshot(database, fixture) == before
        with listener.client(certificate) as client:
            assert request(client, fixture)[0] == 200


def test_actual_sql_lock_timeout_maps_503_and_rolls_back(database, material):
    issuer, certificate, paths = material
    fixture = enrolled(database, certificate)
    before = snapshot(database, fixture)
    with (
        Listener(issuer, endpoint.InitialCaseASGIApplication(**paths)) as listener,
        psycopg.connect(make_conninfo(database.admin_url, dbname="application_db")) as blocker,
    ):
        blocker.execute(
            "SELECT 1 FROM aep.tenants WHERE tenant_id=%s FOR UPDATE",
            (fixture["scope"]["tenant_id"],),
        )
        with listener.client(certificate) as client:
            started = time.monotonic()
            assert_problem(request(client, fixture), 503)
            assert 1.8 < time.monotonic() - started < 5
        settled(database)
        assert snapshot(database, fixture) == before


@pytest.mark.parametrize("phase", ["before_commit", "after_commit"])
def test_disconnect_joins_injected_commit_boundary_and_exact_retry(
    database, material, monkeypatch, phase
):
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

    with Listener(issuer, endpoint.InitialCaseASGIApplication(**paths)) as listener:
        with monkeypatch.context() as control:
            control.setattr(psycopg.AsyncConnection, "execute", delayed)
            with listener.client(certificate) as client:
                client.request(
                    "POST",
                    path_for(fixture),
                    canonical_json(fixture["body"]),
                    {"content-type": "application/json"},
                )
                assert reached.wait(4)
                client.close()
                wait_for(lambda: not listener.app._owner._active)
                settled(database)
        state = snapshot(database, fixture)
        assert len(state["case_transitions"]) == (phase == "after_commit")
        with listener.client(certificate) as client:
            first = request(client, fixture)
            assert first[0] == 200
            assert request(client, fixture)[1] == first[1]
    assert len(snapshot(database, fixture)["case_transitions"]) == 1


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

    with Listener(issuer, endpoint.InitialCaseASGIApplication(**paths)) as listener:
        with monkeypatch.context() as control:
            control.setattr(endpoint, "REQUEST_SECONDS", 0.2)
            control.setattr(psycopg.AsyncConnection, "execute", delayed)
            with listener.client(certificate) as client:
                assert_problem(request(client, fixture), 503)
            assert reached.is_set() and not listener.app._owner._active
            settled(database)
        assert len(snapshot(database, fixture)["case_transitions"]) == (phase == "after_commit")
        with listener.client(certificate) as client:
            assert request(client, fixture)[0] == 200
    assert len(snapshot(database, fixture)["case_transitions"]) == 1


@pytest.mark.parametrize("phase,status", [("before_commit", 500), ("lost_ack", 503)])
def test_injected_failure_never_retries_and_lost_ack_remains_replayable(
    database, material, monkeypatch, phase, status
):
    issuer, certificate, paths = material
    fixture = enrolled(database, certificate)
    original = psycopg.AsyncConnection.execute
    invocations = []

    async def failed(connection, query, *args, **kwargs):
        result = await original(connection, query, *args, **kwargs)
        if query == service.SQL:
            invocations.append("sql")
        if query == (service.SQL if phase == "before_commit" else "COMMIT"):
            error = RuntimeError if phase == "before_commit" else psycopg.OperationalError
            raise error("fixture-internal-error-never-expose")
        return result

    with Listener(issuer, endpoint.InitialCaseASGIApplication(**paths)) as listener:
        with monkeypatch.context() as control:
            control.setattr(psycopg.AsyncConnection, "execute", failed)
            with listener.client(certificate) as client:
                response = request(client, fixture)
                assert_problem(response, status)
                assert b"fixture-internal-error" not in response[1]
            assert invocations == ["sql"]
            assert not listener.app._owner._active
        assert len(snapshot(database, fixture)["case_transitions"]) == (phase == "lost_ack")
        with listener.client(certificate) as client:
            first = request(client, fixture)
            assert first[0] == 200 and request(client, fixture)[1] == first[1]
    assert len(snapshot(database, fixture)["case_transitions"]) == 1


@pytest.mark.parametrize("denial,status", [("worker", 403), ("canceled", 403), ("c10", 503)])
def test_replay_requires_fresh_actual_peer_current_worker_and_uncanceled_case(
    database, material, denial, status
):
    issuer, certificate, paths = material
    fixture = enrolled(database, certificate)
    with Listener(issuer, endpoint.InitialCaseASGIApplication(**paths)) as listener:
        with listener.client(certificate) as client:
            assert request(client, fixture)[0] == 200
        before = snapshot(database, fixture)
        with listener.client(issuer.issue()) as client:
            assert_problem(request(client, fixture), 403)
        if denial == "worker":
            fixture_mutation(
                database,
                fixture,
                "UPDATE aep.lifecycle_registrations SET revision=2,revoked_at=clock_timestamp() WHERE registration_id=%s",
                (fixture["enrollment"]["registration_id"],),
            )
        elif denial == "canceled":
            fixture_mutation(
                database,
                fixture,
                "UPDATE aep.case_fences SET record=record||%s WHERE tenant_id=%s",
                (
                    Jsonb(
                        {
                            "cancel_requested": True,
                            "cancellation_generation": 1,
                            "effect_admission_generation": 1,
                        }
                    ),
                    fixture["scope"]["tenant_id"],
                ),
            )
        else:
            fixture_mutation(
                database,
                fixture,
                "DELETE FROM aep.case_registration_heads WHERE tenant_id=%s",
                (fixture["scope"]["tenant_id"],),
            )
        with listener.client(certificate) as client:
            assert_problem(request(client, fixture), status)
        assert snapshot(database, fixture) == before


def test_concurrent_actual_requests_share_one_atomic_original(database, material):
    issuer, certificate, paths = material
    fixture = enrolled(database, certificate)
    with Listener(issuer, endpoint.InitialCaseASGIApplication(**paths)) as listener:

        def send_one():
            with listener.client(certificate) as client:
                return request(client, fixture)

        with ThreadPoolExecutor(max_workers=4) as jobs:
            results = list(jobs.map(lambda _: send_one(), range(4)))
        assert all(row[0] == 200 and row[1] == results[0][1] for row in results)
    state = snapshot(database, fixture)
    assert (
        len(state["case_transitions"])
        == len(state["case_events"])
        == len(state["case_projections"])
        == 1
    )


def test_disconnect_joins_single_connection_return(database, material, monkeypatch):
    """Delay only the final pool return after real COMMIT; retain its custody."""
    issuer, certificate, paths = material
    fixture = enrolled(database, certificate)
    reached, release, returned = threading.Event(), threading.Event(), threading.Event()
    captured = []
    original = service.AsyncConnectionPool.putconn
    with Listener(issuer, endpoint.InitialCaseASGIApplication(**paths)) as listener:
        pool = listener.app._owner._pool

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
                        body=canonical_json(fixture["body"]),
                        headers={"content-type": "application/json"},
                    )
                    assert reached.wait(5)
                    client.close()
                deadline = time.monotonic() + 3
                while (
                    listener.app._owner._active
                    and not any(task.cancelling() for task in listener.app._owner._active)
                    and time.monotonic() < deadline
                ):
                    time.sleep(0.01)
                assert listener.app._owner._active, "Connection return custody was abandoned"
                assert not returned.is_set() and len(captured) == 1
            finally:
                release.set()
                deadline = time.monotonic() + 3
                while listener.app._owner._active and time.monotonic() < deadline:
                    time.sleep(0.01)
                # Red-control recovery only: return the exact abandoned lease.
                # This cannot satisfy the preceding product-owned assertion.
                if captured and not returned.is_set() and not listener.app._owner._active:
                    asyncio.run_coroutine_threadsafe(
                        original(pool, captured[0]), listener.loop
                    ).result(3)
                    evidence({"phase": "fault_fixture_recovered_abandoned_return"})
            assert returned.is_set() and not listener.app._owner._active
        settled(database)
        assert len(snapshot(database, fixture)["case_transitions"]) == 1
        with listener.client(certificate) as client:
            assert request(client, fixture)[0] == 200
    assert len(snapshot(database, fixture)["case_transitions"]) == 1


@pytest.mark.parametrize(
    "mode",
    [
        "duplicate_header",
        "duplicate_length",
        "comma_length",
        "conflicting_length",
        "malformed_length",
        "unbounded",
        "partial_disconnect",
        "partial_timeout",
    ],
)
def test_declared_h11_framing_and_application_body_bounds(database, material, mode):
    """Pinned h11 alone owns framing; the app owns its canonical bounded body."""
    issuer, certificate, paths = material
    fixture = enrolled(database, certificate)
    raw = canonical_json(fixture["body"])
    before = snapshot(database, fixture)
    with Listener(issuer, endpoint.InitialCaseASGIApplication(**paths)) as listener:
        with listener.context(certificate).wrap_socket(
            socket.create_connection(("127.0.0.1", listener.port)), server_hostname="localhost"
        ) as connection:
            connection.settimeout(7)
            headers = [
                f"POST {path_for(fixture)} HTTP/1.1",
                "Host: localhost",
                "Content-Type: application/json",
                "Connection: close",
            ]
            if mode == "duplicate_header":
                headers.append("Content-Type: application/json")
            if mode != "unbounded":
                length = str(len(raw))
                if mode == "comma_length":
                    length += ", " + length
                elif mode == "conflicting_length":
                    length += ", " + str(len(raw) + 1)
                elif mode == "malformed_length":
                    length = "invalid"
                headers.append("Content-Length: " + length)
                if mode == "duplicate_length":
                    headers.append(f"Content-Length: {len(raw)}")
            else:
                headers.append("Transfer-Encoding: chunked")
            body = raw[:10] if mode.startswith("partial") else raw
            if mode == "unbounded":
                body = f"{len(raw):x}\r\n".encode() + raw + b"\r\n0\r\n\r\n"
            connection.sendall(("\r\n".join(headers) + "\r\n\r\n").encode() + body)
            if mode == "partial_disconnect":
                connection.close()
            else:
                started = time.monotonic()
                response = http.client.HTTPResponse(connection)
                response.begin()
                body = response.read()
                response.close()
                if mode in {"duplicate_length", "comma_length"}:
                    assert response.status == 200 and json.loads(body)["status"] == "applied"
                else:
                    assert response.status == 400
                    if mode not in {"conflicting_length", "malformed_length"}:
                        assert json.loads(body)["status"] == 400
                if mode == "partial_timeout":
                    assert 4.5 < time.monotonic() - started < 7
        settled(database)
        assert not listener.app._owner._active
    if mode in {"duplicate_length", "comma_length"}:
        assert len(snapshot(database, fixture)["case_transitions"]) == 1
    else:
        assert snapshot(database, fixture) == before


def test_supplied_proxy_certificate_header_is_not_accepted(database, material):
    issuer, certificate, paths = material
    fixture = enrolled(database, certificate)
    before = snapshot(database, fixture)
    with (
        Listener(issuer, endpoint.InitialCaseASGIApplication(**paths)) as listener,
        listener.client(certificate) as client,
    ):
        assert_problem(request(client, fixture, headers={"x-arr-clientcert": "forged"}), 400)
    assert snapshot(database, fixture) == before


def test_previously_verified_tls_leaf_expiry_is_checked_by_actual_sql(
    database, material, monkeypatch
):
    issuer, certificate, paths = material
    fixture = enrolled(database, certificate)
    before = snapshot(database, fixture)

    class ExpiringFixtureTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) - timedelta(days=1) + timedelta(seconds=3)

    with monkeypatch.context() as control:
        control.setattr(lifecycle_identity, "datetime", ExpiringFixtureTime)
        short = issuer.issue()
    peer = leaf(short[3])
    with (
        Listener(issuer, endpoint.InitialCaseASGIApplication(**paths)) as listener,
        listener.client(short) as client,
    ):
        client.connect()
        time.sleep(max(0, (peer.not_after - datetime.now(UTC)).total_seconds()) + 0.1)
        assert_problem(request(client, fixture), 401)
    assert snapshot(database, fixture) == before


@pytest.mark.parametrize(
    "change,status",
    [
        ("duplicate", 400),
        ("extra", 422),
        ("bool", 422),
        ("float", 422),
        ("oversize", 413),
        ("malformed", 400),
        ("method", 405),
        ("media", 415),
        ("encoding", 415),
        ("query", 404),
        ("encoded_path", 404),
        ("peer_header", 403),
        ("browser", 403),
        ("wrong_digest", 409),
        ("wrong_case", 404),
    ],
)
def test_real_http_rejects_ambiguous_input_without_mutation(database, material, change, status):
    issuer, certificate, paths = material
    fixture = enrolled(database, certificate)
    before = snapshot(database, fixture)
    body = copy.deepcopy(fixture["body"])
    options = {}
    if change == "duplicate":
        options["raw"] = canonical_json(body)[:-1] + b',"schema_version":1}'
    elif change == "extra":
        body["outcome"] = "applied"
    elif change == "bool":
        body["schema_version"] = True
    elif change == "float":
        options["raw"] = canonical_json(body).replace(
            b'"schema_version":1', b'"schema_version":1.0'
        )
    elif change == "oversize":
        options["raw"] = b"x" * 4097
    elif change == "malformed":
        options["raw"] = b"{"
    elif change == "method":
        options["method"] = "GET"
    elif change == "media":
        options["headers"] = {"content-type": "text/plain"}
    elif change == "encoding":
        options["headers"] = {"content-encoding": "gzip"}
    elif change == "query":
        options["path"] = path_for(fixture) + "?ignored=true"
    elif change == "encoded_path":
        options["path"] = path_for(fixture).replace("cases/", "cases/%63", 1)
    elif change == "peer_header":
        options["headers"] = {"x-peer-certificate": "forged"}
    elif change == "browser":
        options["headers"] = {"authorization": "Bearer fixture-not-authority"}
    elif change == "wrong_digest":
        body["decision_digest"] = "0" * 64
    elif change == "wrong_case":
        options["path"] = path_for(fixture).replace(
            fixture["identity"]["case_id"], "invisible-case"
        )
    options.setdefault("raw", canonical_json(body))
    with (
        Listener(issuer, endpoint.InitialCaseASGIApplication(**paths)) as listener,
        listener.client(certificate) as client,
    ):
        assert_problem(request(client, fixture, **options), status)
    assert snapshot(database, fixture) == before
