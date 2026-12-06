"""Original HTTPS/PG context writes, with fixture identity/grants and SQL observation.

No installation, selection, workspace allocation or execution is qualified here.
"""

import copy
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from psycopg import errors
from tests.integration.backend.test_agent_drafts import post, settings
from tests.integration.backend.test_credential_connections import (
    ObservedProtocol,
    grant,
    observe_owned,
)
from tests.integration.backend.test_credential_connections import database as database
from tests.integration.backend.test_session_revocation import waiting_pid

from ai_support.contracts import canonical_json

pytestmark = pytest.mark.local_network


@pytest.fixture
def protocol(database):
    with ObservedProtocol(database) as result:
        observe_owned("api-started", pid=result.server.pid, directory=str(result.directory))
        assert result.login()[0].status_code == 303
        session = result.client.get("/v1/session").json()
        created = result.client.post(
            f"/v1/tenants/{result.tenant}/projects",
            json={"display_name": "Saved context trial"},
            headers=result.headers(session),
        )
        assert created.status_code == 202
        result.project = created.json()["application_project_id"]
        grant(result, "project-agent-administrator")
        result.base = f"/v1/tenants/{result.tenant}/projects/{result.project}/agents"
        result.session = result.client.get(
            "/v1/session", params={"application_project_id": result.project}
        ).json()
        yield result


def draft(protocol):
    response = post(protocol, protocol.base, {"settings": settings()})
    assert response.status_code == 201
    return response.headers["location"], response.json()


def value(record, revision=0):
    return {
        "expected_setup_revision": revision,
        "context": {
            "agent_definition_id": record["agent_definition_id"],
            "expected_revision": record["revision"],
            "candidate_digest": record["candidate_digest"],
            "return_step": "tools_and_knowledge",
            "installation": None,
        },
    }


def put(protocol, location, body, headers=None, client=None):
    return (client or protocol.client).put(
        location + "/tool-setup", json=body, headers=headers or protocol.headers(protocol.session)
    )


def scoped(db, protocol):
    db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
    db.execute("SELECT set_config('aep.project_id',%s,true)", (protocol.project,))
    db.execute("SELECT set_config('aep.principal_id',%s,true)", (protocol.person,))


def effects(protocol):
    return {
        table: protocol.database.observe(
            f"SELECT to_jsonb(r) FROM aep.{table} r WHERE tenant_id=%s ORDER BY to_jsonb(r)::text",
            (protocol.tenant,),
        )
        for table in (
            "agent_tool_setup",
            "agent_definitions",
            "agent_definition_heads",
            "idempotency_requests",
            "commands",
            "cloud_workspaces",
        )
    }


def revoke_author(protocol):
    with protocol.database.connect() as db:
        scoped(db, protocol)
        db.execute(
            "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND application_project_id=%s "
            "AND role_id='project-agent-administrator'",
            (protocol.tenant, protocol.project),
        )


def test_original_save_recovery_stale_display_and_exact_replay(protocol):
    location, agent = draft(protocol)
    assert protocol.client.get(location + "/tool-setup").status_code == 404
    body, headers = value(agent), protocol.headers(protocol.session)
    before = effects(protocol)
    first = put(protocol, location, body, headers)
    assert first.status_code == 200
    saved = first.json()
    assert saved["setup_revision"] == 1
    assert saved["context"] == body["context"]
    assert saved["initiating_principal_id"] == protocol.person
    assert first.headers["location"] == location + "/tool-setup"
    assert protocol.client.get(location + "/tool-setup").json() == saved
    after = effects(protocol)
    assert len(after["agent_tool_setup"]) == 1
    assert len(after["idempotency_requests"]) == len(before["idempotency_requests"]) + 1
    for table in before.keys() - {"agent_tool_setup", "idempotency_requests"}:
        assert after[table] == before[table]
    revised = post(
        protocol,
        location + "/revisions",
        {
            "expected_revision": 1,
            "settings": settings("New draft"),
        },
    )
    assert revised.status_code == 200
    assert protocol.client.get(location + "/tool-setup").json() == saved
    assert put(protocol, location, value(agent, 1)).status_code == 409
    second = put(protocol, location, value(revised.json(), 1))
    assert second.status_code == 200 and second.json()["setup_revision"] == 2
    before = effects(protocol)
    replay = put(protocol, location, body, headers)
    assert replay.status_code == 200 and replay.json() == saved
    assert put(protocol, location, value(revised.json(), 2), headers).status_code == 409
    assert effects(protocol) == before
    assert protocol.client.get(location + "/tool-setup").json() == second.json()


@pytest.mark.parametrize("same_key", [False, True])
@pytest.mark.parametrize("existing", [False, True])
def test_simultaneous_save_has_one_effect(protocol, same_key, existing):
    location, agent = draft(protocol)
    if existing:
        assert put(protocol, location, value(agent)).status_code == 200
    body = value(agent, int(existing))
    headers = protocol.headers(protocol.session)
    before = effects(protocol)
    with ThreadPoolExecutor(max_workers=2) as workers:
        pending = [
            workers.submit(put, protocol, location, body, h)
            for h in (
                headers,
                headers if same_key else protocol.headers(protocol.session),
            )
        ]
        responses = [item.result(timeout=10) for item in pending]
    assert sorted(r.status_code for r in responses) == ([200, 200] if same_key else [200, 409])
    if same_key:
        assert responses[0].json() == responses[1].json()
    after = effects(protocol)
    assert len(after["agent_tool_setup"]) == 1
    assert len(after["idempotency_requests"]) == len(before["idempotency_requests"]) + 1


@pytest.mark.parametrize("field", ["expected_setup_revision", "expected_revision"])
@pytest.mark.parametrize("malformed", [True, False, 1.0, -1, 2**53])
def test_revision_wire_type_and_bounds_precede_admission(protocol, field, malformed):
    location, agent = draft(protocol)
    body = value(agent)
    target = body if field == "expected_setup_revision" else body["context"]
    target[field] = malformed
    before = effects(protocol)
    assert put(protocol, location, body).status_code == (400 if malformed == 2**53 else 422)
    assert effects(protocol) == before


def test_integral_float_cannot_alias_a_stored_receipt(protocol):
    location, agent = draft(protocol)
    body, headers = value(agent), protocol.headers(protocol.session)
    saved = put(protocol, location, body, headers)
    assert saved.status_code == 200
    malformed = copy.deepcopy(body)
    malformed["expected_setup_revision"] = 0.0
    assert canonical_json(body) == canonical_json(malformed)
    before = effects(protocol)
    assert put(protocol, location, malformed, headers).status_code == 422
    assert effects(protocol) == before


@pytest.mark.parametrize(
    "change,status",
    [
        ({"candidate_digest": "0" * 64}, 409),
        ({"expected_revision": 2}, 409),
        ({"agent_definition_id": "another-agent"}, 422),
        ({"return_step": "https://example.invalid"}, 422),
        ({"unexpected": "value"}, 422),
    ],
)
def test_incorrect_draft_and_closed_context_make_no_effect(protocol, change, status):
    location, agent = draft(protocol)
    body = value(agent)
    body["context"].update(change)
    before = effects(protocol)
    assert put(protocol, location, body).status_code == status
    assert effects(protocol) == before


def test_current_permission_precedes_replay(protocol):
    location, agent = draft(protocol)
    body, headers = value(agent), protocol.headers(protocol.session)
    assert put(protocol, location, body, headers).status_code == 200
    revoke_author(protocol)
    before = effects(protocol)
    assert put(protocol, location, body, headers).status_code == 403
    assert protocol.client.get(location + "/tool-setup").status_code == 403
    assert effects(protocol) == before


@pytest.mark.parametrize("lock", ["head", "setup", "receipt"])
def test_permission_change_during_wait_prevents_save_or_replay(protocol, lock):
    location, agent = draft(protocol)
    body, headers = value(agent), protocol.headers(protocol.session)
    if lock in {"setup", "receipt"}:
        assert put(protocol, location, body, headers).status_code == 200
        if lock == "setup":
            body = value(agent, 1)
            headers = protocol.headers(protocol.session)
    before = effects(protocol)
    with ThreadPoolExecutor(max_workers=1) as workers:
        with protocol.database.connect(runtime=True) as blocker:
            scoped(blocker, protocol)
            if lock == "receipt":
                scope = (
                    protocol.tenant,
                    protocol.person,
                    "save_agent_tool_setup",
                    location + "/tool-setup",
                    headers["Idempotency-Key"],
                )
                blocker.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (json.dumps(scope),)
                )
            else:
                table = "agent_definition_heads" if lock == "head" else "agent_tool_setup"
                blocker.execute(
                    f"SELECT * FROM aep.{table} WHERE agent_definition_id=%s FOR UPDATE",
                    (agent["agent_definition_id"],),
                ).fetchone()
            pending = workers.submit(put, protocol, location, body, headers)
            try:
                assert (
                    waiting_pid(protocol.database, blocker.info.backend_pid, future=pending)
                    is not None
                )
                revoke_author(protocol)
            finally:
                blocker.rollback()
        assert pending.result(timeout=10).status_code == 403
    assert effects(protocol) == before


def test_foreign_principal_cannot_recover_or_replay_another_context(protocol):
    location, agent = draft(protocol)
    body, headers = value(agent), protocol.headers(protocol.session)
    first = put(protocol, location, body, headers)
    assert first.status_code == 200
    # Original login creates the second session; the distinct identity and
    # equivalent project membership are explicit fixture setup, not product proof.
    with protocol.database.connect() as db:
        scoped(db, protocol)
        db.execute(
            "INSERT INTO aep.principals SELECT tenant_id,'second-author',identity_provider_id,"
            "issuer,'second-subject',email,display_name,access_state,authorization_revision "
            "FROM aep.principals WHERE tenant_id=%s AND principal_id=%s",
            (protocol.tenant, protocol.person),
        )
        db.execute(
            "INSERT INTO aep.group_memberships SELECT tenant_id,group_id,'second-author',revision "
            "FROM aep.group_memberships WHERE tenant_id=%s AND user_id=%s",
            (protocol.tenant, protocol.person),
        )
    with httpx.Client(base_url=protocol.origin, verify=protocol.context, trust_env=False) as client:
        assert (
            protocol.login(browser=client, claims={"sub": "second-subject"})[0].status_code == 303
        )
        session = client.get(
            "/v1/session", params={"application_project_id": protocol.project}
        ).json()
        assert client.get(location + "/tool-setup").status_code == 404
        own_headers = protocol.headers(session)
        own_headers["Idempotency-Key"] = headers["Idempotency-Key"]
        saved = put(protocol, location, body, own_headers, client)
        assert (
            saved.status_code == 200 and saved.json()["initiating_principal_id"] == "second-author"
        )
        assert saved.json() != first.json()
    assert protocol.client.get(location + "/tool-setup").json() == first.json()


def test_asserted_installation_cannot_create_inventory_or_context(protocol):
    location, agent = draft(protocol)
    body = value(agent)
    body["context"]["installation"] = {
        "installation_id": "asserted-installation",
        "revision": 1,
        "package_digest": "a" * 64,
    }
    with protocol.database.connect() as db:
        scoped(db, protocol)
        db.execute(
            "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND application_project_id=%s "
            "AND role_id='project-administrator'",
            (protocol.tenant, protocol.project),
        )
    before = effects(protocol)
    assert put(protocol, location, body).status_code == 403
    # Grant only the established catalog permission, never synthesize inventory.
    grant(protocol, "tool-administrator")
    assert put(protocol, location, body).status_code == 503
    assert effects(protocol) == before


def test_row_security_and_runtime_column_privileges(protocol):
    location, agent = draft(protocol)
    assert put(protocol, location, value(agent)).status_code == 200
    database = protocol.database
    assert database.observe(
        "SELECT pg_get_userbyid(relowner),relrowsecurity,relforcerowsecurity "
        "FROM pg_class WHERE oid='aep.agent_tool_setup'::regclass"
    ) == [(database.bindings["application"]["owner_role"], True, True)]
    for setting in ("aep.tenant_id", "aep.project_id", "aep.principal_id"):
        with database.connect(runtime=True) as db:
            scoped(db, protocol)
            assert db.execute("SELECT count(*) FROM aep.agent_tool_setup").fetchone() == (1,)
            db.execute("SELECT set_config(%s,'foreign',true)", (setting,))
            assert db.execute("SELECT count(*) FROM aep.agent_tool_setup").fetchone() == (0,)
            assert db.execute("UPDATE aep.agent_tool_setup SET setup_revision=2").rowcount == 0
    for statement, error in (
        ("DELETE FROM aep.agent_tool_setup", errors.InsufficientPrivilege),
        (
            "UPDATE aep.agent_tool_setup SET initiating_principal_id='foreign'",
            errors.InsufficientPrivilege,
        ),
        (
            "UPDATE aep.agent_tool_setup SET agent_definition_id='foreign'",
            errors.InsufficientPrivilege,
        ),
        ("UPDATE aep.agent_tool_setup SET setup_revision=9007199254740992", errors.CheckViolation),
        ("UPDATE aep.agent_tool_setup SET draft_revision=99", errors.ForeignKeyViolation),
        ("UPDATE aep.agent_tool_setup SET updated_at='infinity'", errors.CheckViolation),
    ):
        with pytest.raises(error), database.connect(runtime=True) as db:
            scoped(db, protocol)
            db.execute(statement)


def test_receipt_failure_rolls_back_context(protocol):
    location, agent = draft(protocol)
    before = effects(protocol)
    with protocol.database.connect() as db:
        db.execute(
            "CREATE FUNCTION aep.reject_setup_receipt() RETURNS trigger LANGUAGE plpgsql AS $$ "
            "BEGIN IF NEW.operation='save_agent_tool_setup' THEN RAISE EXCEPTION 'declared receipt failure'; "
            "END IF; RETURN NEW; END $$"
        )
        db.execute(
            "CREATE TRIGGER reject_setup_receipt BEFORE INSERT ON aep.idempotency_requests "
            "FOR EACH ROW EXECUTE FUNCTION aep.reject_setup_receipt()"
        )
    try:
        assert put(protocol, location, value(agent)).status_code == 500
        assert effects(protocol) == before
    finally:
        with protocol.database.connect() as db:
            db.execute("DROP TRIGGER reject_setup_receipt ON aep.idempotency_requests")
            db.execute("DROP FUNCTION aep.reject_setup_receipt()")


@pytest.mark.parametrize("expected_revision", [1, 2])
def test_waiting_save_reads_actual_committed_draft(protocol, expected_revision):
    location, agent = draft(protocol)
    replacement = settings("Concurrent revision")
    body = value(agent)
    if expected_revision == 2:
        body["context"].update(
            expected_revision=2,
            candidate_digest=hashlib.sha256(canonical_json(replacement)).hexdigest(),
        )
    # Timing-only gate after the product's head update, before its commit.
    with protocol.database.connect() as db:
        db.execute(
            "CREATE FUNCTION aep.delay_draft_commit() RETURNS trigger LANGUAGE plpgsql AS $$ "
            "BEGIN PERFORM pg_advisory_xact_lock(hashtextextended(NEW.tenant_id,42)); RETURN NEW; END $$"
        )
        db.execute(
            "CREATE TRIGGER delay_draft_commit AFTER UPDATE ON aep.agent_definition_heads "
            "FOR EACH ROW WHEN (NEW.revision>OLD.revision) EXECUTE FUNCTION aep.delay_draft_commit()"
        )
    try:
        with ThreadPoolExecutor(max_workers=2) as workers:
            with protocol.database.connect() as gate:
                gate.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%s,42))", (protocol.tenant,)
                )
                writer = workers.submit(
                    post,
                    protocol,
                    location + "/revisions",
                    {
                        "expected_revision": 1,
                        "settings": replacement,
                    },
                )
                try:
                    writer_pid = waiting_pid(
                        protocol.database, gate.info.backend_pid, future=writer
                    )
                    assert writer_pid is not None
                    waiter = workers.submit(put, protocol, location, body)
                    assert waiting_pid(protocol.database, writer_pid, future=waiter) is not None
                    assert protocol.database.observe(
                        "SELECT revision FROM aep.agent_definition_heads WHERE tenant_id=%s",
                        (protocol.tenant,),
                    ) == [(1,)]
                finally:
                    gate.rollback()
            assert writer.result(timeout=10).status_code == 200
            saved = waiter.result(timeout=10)
        assert saved.status_code == (409 if expected_revision == 1 else 200)
        if expected_revision == 2:
            assert saved.json()["context"] == body["context"]
        else:
            assert protocol.client.get(location + "/tool-setup").status_code == 404
    finally:
        with protocol.database.connect() as db:
            db.execute("DROP TRIGGER delay_draft_commit ON aep.agent_definition_heads")
            db.execute("DROP FUNCTION aep.delay_draft_commit()")
