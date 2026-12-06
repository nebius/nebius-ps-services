"""Real HTTP revocation ordering against PostgreSQL command-admission waits.

Fixture locks alter timing only. Product HTTP owns draft commits, logout and
sensitive session rotation; independent read-only SQL observes their ordering.
"""

import json
import secrets
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from types import SimpleNamespace

import httpx
import pytest
from psycopg import sql
from tests.integration.backend.test_agent_drafts import database as database
from tests.integration.backend.test_agent_drafts import protocol as protocol
from tests.integration.backend.test_agent_drafts import settings as agent_settings
from tests.integration.backend.test_auth_concurrency import DeferredCallback, SensitiveBrowser
from tests.integration.backend.test_model_connection_drafts import grant
from tests.integration.backend.test_model_connection_drafts import settings as model_settings

from ai_support.domain import COOKIE
from ai_support.security import digest

pytestmark = pytest.mark.local_network


@contextmanager
def browser(protocol):
    with httpx.Client(
        base_url=protocol.origin,
        verify=protocol.context,
        follow_redirects=False,
        trust_env=False,
        timeout=10,
        cookies=protocol.client.cookies,
    ) as client:
        yield client


def prepare(protocol, kind, stage):
    project = protocol.project if kind != "tenant_model" else None
    if kind == "agent":
        path, operation = protocol.base, "create_project_agent"
        value = {"settings": agent_settings()}
        table, identity_key = "agent_definition_heads", "agent_definition_id"
    else:
        project = protocol.project if kind == "project_model" else None
        prefix = "" if project else "tenant-"
        grant(protocol, prefix + "model-administrator", project)
        grant(protocol, prefix + "credential-administrator", project)
        path = f"/v1/tenants/{protocol.tenant}"
        if project:
            path += f"/projects/{project}"
        path += "/model-connections"
        operation = "create_" + ("project" if project else "tenant") + "_model_connection"
        value = {"settings": model_settings()}
        table, identity_key = "model_connections", "connection_id"
    headers = protocol.headers(protocol.session)
    original = None
    if stage != "create":
        original = protocol.client.post(path, json=value, headers=headers)
        assert original.status_code == 201
    identity = None
    if stage == "revise":
        identity = original.json()[identity_key]
        path = original.headers["location"] + "/revisions"
        operation = operation.replace("create_", "revise_", 1)
        value = {"expected_revision": 1, "settings": {**value["settings"], "name": "Revised"}}
        headers = protocol.headers(protocol.session)
    scope = (protocol.tenant, protocol.person, operation, path, headers["Idempotency-Key"])
    return SimpleNamespace(
        path=path,
        project=project,
        value=value,
        headers=headers,
        scope=scope,
        table=table,
        identity_key=identity_key,
        identity=identity,
        original=original,
    )


def waiting_pid(database, blocker, *, future=None):
    deadline = time.monotonic() + 5
    while True:
        rows = database.observe(
            "SELECT pid FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid))", (blocker,)
        )
        if rows:
            assert len(rows) == 1
            return rows[0][0]
        if future is not None and future.done():
            return None
        assert time.monotonic() < deadline, "Expected product request to reach held lock"
        time.sleep(0.01)


def revoker(protocol, client, kind):
    if kind == "logout":
        return lambda: client.post("/auth/logout", headers=protocol.headers(protocol.session))
    _, callback = protocol.login(
        browser=SensitiveBrowser(client), callback_browser=DeferredCallback()
    )
    return lambda: client.get("/auth/callback/" + protocol.provider, params=callback)


def hold_command(db, protocol, operation, stage):
    if stage != "revise":
        db.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
            (json.dumps(operation.scope),),
        )
        return
    db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
    db.execute("SELECT set_config('aep.project_id',%s,true)", (operation.project or "",))
    assert db.execute(
        sql.SQL("SELECT revision FROM aep.{} WHERE {}=%s FOR UPDATE").format(
            sql.Identifier(operation.table), sql.Identifier(operation.identity_key)
        ),
        (operation.identity,),
    ).fetchone() == (1,)


def outputs(protocol):
    return {
        table: protocol.database.observe(
            sql.SQL("SELECT to_jsonb(t) FROM aep.{} t WHERE tenant_id=%s ORDER BY to_jsonb(t)")
            .format(sql.Identifier(table))
            .as_string(),
            (protocol.tenant,),
        )
        for table in (
            "agent_definitions",
            "agent_definition_heads",
            "model_connections",
            "model_connection_revisions",
            "idempotency_requests",
        )
    }


@pytest.mark.parametrize("kind", ["agent", "tenant_model", "project_model"])
@pytest.mark.parametrize("stage", ["create", "revise", "replay"])
@pytest.mark.parametrize("revocation", ["logout", "rotation"])
def test_revocation_cannot_acknowledge_before_waiting_command_finishes(
    protocol, kind, stage, revocation
):
    operation = prepare(protocol, kind, stage)
    with browser(protocol) as other, ThreadPoolExecutor(max_workers=2) as workers:
        revoke = revoker(protocol, other, revocation)
        with protocol.database.connect() as blocker:
            hold_command(blocker, protocol, operation, stage)
            command = workers.submit(
                protocol.client.post,
                operation.path,
                json=operation.value,
                headers=operation.headers,
            )
            try:
                command_pid = waiting_pid(protocol.database, blocker.info.backend_pid)
                # Shared session reads must remain usable during command waits.
                assert other.get("/v1/session").status_code == 200
                logout = workers.submit(revoke)
                revocation_waiter = waiting_pid(protocol.database, command_pid, future=logout)
                revoked_while_waiting = protocol.database.observe(
                    "SELECT revoked FROM aep.sessions WHERE tenant_id=%s AND session_hash=%s",
                    (protocol.tenant, digest(protocol.client.cookies.get(COOKIE))),
                )[0][0]
            finally:
                blocker.rollback()
        result, logged_out = command.result(timeout=5), logout.result(timeout=5)
    assert result.status_code == (200 if stage == "revise" else 201)
    assert logged_out.status_code == 303
    assert revocation_waiter is not None and not revoked_while_waiting, (
        "Revocation acknowledged before the waiting draft command finished"
    )
    if stage == "replay":
        assert result.json() == operation.original.json()
    before = outputs(protocol)
    assert (
        protocol.client.post(
            operation.path, json=operation.value, headers=operation.headers
        ).status_code
        == 401
    )
    assert outputs(protocol) == before


@contextmanager
def revocation_commit_gate(protocol):
    """Delay the product's revoke UPDATE without performing any transition."""
    lock = secrets.randbits(31)
    with protocol.database.connect() as db:
        db.execute(
            sql.SQL(
                "CREATE FUNCTION aep.wait_session_revoke() RETURNS trigger LANGUAGE plpgsql AS {}"
            ).format(
                sql.Literal(
                    "BEGIN IF NEW.revoked AND NOT OLD.revoked THEN "
                    f"PERFORM pg_advisory_xact_lock({lock}); END IF; RETURN NEW; END"
                )
            )
        )
        db.execute(
            "CREATE TRIGGER wait_session_revoke BEFORE UPDATE ON aep.sessions "
            "FOR EACH ROW EXECUTE FUNCTION aep.wait_session_revoke()"
        )
    try:
        with protocol.database.connect() as db:
            db.execute("SELECT pg_advisory_xact_lock(%s)", (lock,))
            yield db
    finally:
        with protocol.database.connect() as db:
            db.execute("DROP TRIGGER wait_session_revoke ON aep.sessions")
            db.execute("DROP FUNCTION aep.wait_session_revoke()")


@pytest.mark.parametrize("kind", ["agent", "tenant_model", "project_model"])
@pytest.mark.parametrize("revocation", ["logout", "rotation"])
def test_revocation_winning_session_lock_denies_waiting_command(protocol, kind, revocation):
    operation = prepare(protocol, kind, "create")
    with browser(protocol) as other, ThreadPoolExecutor(max_workers=2) as workers:
        revoke = revoker(protocol, other, revocation)
        before = outputs(protocol)
        with revocation_commit_gate(protocol) as blocker:
            logout = workers.submit(revoke)
            try:
                revoker_pid = waiting_pid(protocol.database, blocker.info.backend_pid)
                command = workers.submit(
                    protocol.client.post,
                    operation.path,
                    json=operation.value,
                    headers=operation.headers,
                )
                assert waiting_pid(protocol.database, revoker_pid, future=command) is not None
                assert outputs(protocol) == before
            finally:
                blocker.rollback()
        assert logout.result(timeout=5).status_code == 303
        assert command.result(timeout=5).status_code == 401
    assert outputs(protocol) == before


def test_concurrent_logouts_take_update_lock_without_shared_lock_upgrade(protocol):
    with (
        browser(protocol) as first,
        browser(protocol) as second,
        ThreadPoolExecutor(max_workers=2) as workers,
    ):
        with revocation_commit_gate(protocol) as blocker:
            left = workers.submit(revoker(protocol, first, "logout"))
            try:
                left_pid = waiting_pid(protocol.database, blocker.info.backend_pid)
                right = workers.submit(revoker(protocol, second, "logout"))
                assert waiting_pid(protocol.database, left_pid, future=right) is not None
            finally:
                blocker.rollback()
        assert [left.result(timeout=5).status_code, right.result(timeout=5).status_code] == [
            303,
            401,
        ]
    assert protocol.client.get("/v1/session").status_code == 401


@pytest.mark.parametrize(
    "kind,stage", [("agent", "create"), ("agent", "revise"), ("tenant_model", "replay")]
)
def test_session_expiring_during_command_wait_rolls_back_or_denies_replay(protocol, kind, stage):
    operation = prepare(protocol, kind, stage)
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute(
            "UPDATE aep.sessions SET expires_at=clock_timestamp()+interval '1 second' "
            "WHERE tenant_id=%s AND session_hash=%s",
            (protocol.tenant, digest(protocol.client.cookies.get(COOKIE))),
        )
        # Keep the declared shorter identity lease and its idle deadline coherent.
        db.execute(
            "UPDATE aep.session_activity a SET idle_expires_at=s.expires_at "
            "FROM aep.sessions s WHERE a.tenant_id=s.tenant_id AND a.session_hash=s.session_hash "
            "AND a.tenant_id=%s",
            (protocol.tenant,),
        )
    before = outputs(protocol)
    with ThreadPoolExecutor(max_workers=1) as workers:
        with protocol.database.connect() as blocker:
            hold_command(blocker, protocol, operation, stage)
            pending = workers.submit(
                protocol.client.post,
                operation.path,
                json=operation.value,
                headers=operation.headers,
            )
            try:
                waiting_pid(protocol.database, blocker.info.backend_pid)
                time.sleep(1.2)
            finally:
                blocker.rollback()
        assert pending.result(timeout=5).status_code == 401
    assert outputs(protocol) == before


def test_session_expiring_during_initial_row_lock_wait_is_denied(protocol):
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute(
            "UPDATE aep.sessions SET expires_at=clock_timestamp()+interval '1 second' "
            "WHERE tenant_id=%s",
            (protocol.tenant,),
        )
        db.execute(
            "UPDATE aep.session_activity a SET idle_expires_at=s.expires_at "
            "FROM aep.sessions s WHERE a.tenant_id=s.tenant_id AND a.session_hash=s.session_hash "
            "AND a.tenant_id=%s",
            (protocol.tenant,),
        )
    with ThreadPoolExecutor(max_workers=1) as workers:
        with protocol.database.connect() as blocker:
            blocker.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
            blocker.execute(
                "SELECT session_hash FROM aep.sessions WHERE tenant_id=%s FOR UPDATE",
                (protocol.tenant,),
            )
            pending = workers.submit(protocol.client.get, "/v1/session")
            try:
                assert (
                    waiting_pid(protocol.database, blocker.info.backend_pid, future=pending)
                    is not None
                )
                time.sleep(1.2)
            finally:
                blocker.rollback()
        assert pending.result(timeout=5).status_code == 401
