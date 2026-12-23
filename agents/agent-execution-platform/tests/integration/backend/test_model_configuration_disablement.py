"""Real draft-disable HTTP/SQL effects; no active runtime or provider qualification."""

import base64
import json
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.types.json import Jsonb
from tests.integration.backend import test_model_qualification as operations
from tests.integration.backend import test_project_model_configurations as drafts

from ai_support.api import create_app

pytestmark = pytest.mark.local_network
database = drafts.database
protocol = drafts.protocol


def snapshot(protocol):
    return {
        table: protocol.database.observe(
            "SELECT row_to_json(r) FROM aep."
            + table
            + " r WHERE tenant_id=%s ORDER BY row_to_json(r)::text",
            (protocol.tenant,),
        )
        for table in (
            "project_model_configurations",
            "project_model_revisions",
            "project_model_operations",
            "project_model_disablement_audit",
            "project_model_disablement_outbox",
            "model_connections",
            "model_connection_revisions",
            "model_credentials",
            "idempotency_requests",
        )
    }


def test_disable_commits_exact_draft_fence_and_operation(protocol):
    candidate = drafts.create(protocol)
    assert candidate.status_code == 200
    record = candidate.json()
    before = protocol.database.observe(
        "SELECT row_to_json(r) FROM aep.project_model_revisions r WHERE tenant_id=%s",
        (protocol.tenant,),
    )
    result = operations.post(protocol, record, "disable")
    assert result.status_code == 202
    operation = result.json()
    assert operation["kind"] == "disable" and operation["state"] == "succeeded"
    assert operation["revision"] == record["revision"]
    assert operation["candidate_digest"] == record["candidate_digest"]
    assert protocol.client.get(result.headers["location"]).json() == operation
    current = protocol.client.get(candidate.headers["location"]).json()
    assert current == {**record, "state": "disabled", "blocking_codes": ["configuration_disabled"]}
    assert (
        protocol.database.observe(
            "SELECT row_to_json(r) FROM aep.project_model_revisions r WHERE tenant_id=%s",
            (protocol.tenant,),
        )
        == before
    )
    for table in ("project_model_disablement_audit", "project_model_disablement_outbox"):
        rows = protocol.database.observe(
            "SELECT record FROM aep." + table + " WHERE tenant_id=%s AND operation_id=%s",
            (protocol.tenant, operation["operation_id"]),
        )
        assert len(rows) == 1
        assert rows[0][0]["operation"] == "disable_project_model_configuration"
        assert rows[0][0]["actor_id"] == protocol.person


def test_exact_retry_does_not_repeat_effects_and_fresh_duplicate_conflicts(protocol):
    record = drafts.create(protocol).json()
    headers = protocol.headers(protocol.session)
    first = operations.post(protocol, record, "disable", headers=headers)
    assert first.status_code == 202
    # Discarding the consumed reply checks receipt recovery, not a TCP-loss trial.
    before = snapshot(protocol)
    second = operations.post(protocol, record, "disable", headers=headers)
    assert second.json() == first.json() and second.headers["location"] == first.headers["location"]
    assert snapshot(protocol) == before
    assert operations.post(protocol, record, "disable").status_code == 409
    assert (
        operations.post(
            protocol,
            record,
            "disable",
            headers=headers,
            body={**operations.command(record), "candidate_digest": "a" * 64},
        ).status_code
        == 409
    )
    assert snapshot(protocol) == before


@pytest.mark.parametrize("same_key", [False, True])
def test_concurrent_disable_has_one_effect_and_exact_shared_key_receipt(protocol, same_key):
    record = drafts.create(protocol).json()
    headers = protocol.headers(protocol.session)
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(
            pool.map(
                lambda _: operations.post(
                    protocol, record, "disable", headers=headers if same_key else None
                ),
                range(2),
            )
        )
    assert sorted(r.status_code for r in responses) == ([202, 202] if same_key else [202, 409])
    if same_key:
        assert responses[0].json() == responses[1].json()
    assert len(snapshot(protocol)["project_model_disablement_audit"]) == 1


@pytest.mark.parametrize(
    "field,value",
    [
        ("expected_revision", 2),
        ("candidate_digest", "b" * 64),
        ("expected_revision", True),
        ("expected_revision", 1.0),
    ],
)
def test_stale_or_noncanonical_candidate_has_no_effect(protocol, field, value):
    record = drafts.create(protocol).json()
    before = snapshot(protocol)
    result = operations.post(
        protocol, record, "disable", body={**operations.command(record), field: value}
    )
    assert result.status_code == (422 if type(value) in (bool, float) else 409)
    assert snapshot(protocol) == before


def test_disabled_draft_rejects_revision_validation_probe_and_sql_reenable(protocol):
    created = drafts.create(protocol)
    record = created.json()
    assert operations.post(protocol, record, "disable").status_code == 202
    before = snapshot(protocol)
    assert (
        drafts.post(
            protocol,
            created.headers["location"] + "/revisions",
            {"expected_revision": 1, "settings": {**record["settings"], "max_output_tokens": 80}},
        ).status_code
        == 409
    )
    for kind in ("validate", "probe"):
        assert operations.post(protocol, record, kind).status_code == 409
    # A late privileged publication cannot clear the same durable head fence.
    for runtime in (True, False):
        for statement in (
            "UPDATE aep.project_model_configurations SET state='draft',blocking_codes='[]'",
            "UPDATE aep.project_model_configurations SET active_revision=revision,state='active'",
            "DELETE FROM aep.project_model_configurations",
        ):
            with pytest.raises(psycopg.Error), protocol.database.connect(runtime=runtime) as db:
                drafts.scoped(db, protocol)
                db.execute(statement)
    assert snapshot(protocol) == before


def test_active_predecessor_refusal_preserves_synthetic_publication(protocol):
    record = drafts.create(protocol).json()
    # Declared synthetic predecessor exercises rejection only, never active qualification.
    with protocol.database.connect() as db:
        drafts.scoped(db, protocol)
        drafts.seed_synthetic_active_load(db, protocol, record)
        db.execute(
            "UPDATE aep.project_model_configurations SET active_revision=1,state='active' WHERE configuration_id=%s",
            (record["configuration_id"],),
        )
    before = snapshot(protocol)
    assert operations.post(protocol, record, "disable").status_code == 409
    assert snapshot(protocol) == before


def test_current_authority_and_owner_gate_fresh_replay_and_status(protocol):
    record = drafts.create(protocol).json()
    headers = protocol.headers(protocol.session)
    first = operations.post(protocol, record, "disable", headers=headers)
    assert first.status_code == 202
    before = snapshot(protocol)
    for old, new in (
        (protocol.tenant, protocol.other_tenant),
        (protocol.project, "foreign-project"),
    ):
        assert (
            drafts.post(
                protocol,
                protocol.base.replace(old, new) + "/" + record["configuration_id"] + "/disable",
                operations.command(record),
            ).status_code
            == 404
        )
    assert (
        operations.post(
            protocol,
            record,
            "disable",
            headers={**headers, "Origin": "https://foreign.example.invalid"},
        ).status_code
        == 403
    )
    drafts.grant(protocol, "user")
    drafts.revoke(protocol, "model-administrator")
    assert operations.post(protocol, record, "disable", headers=headers).status_code == 403
    assert protocol.client.get(first.headers["location"]).status_code == 403
    assert snapshot(protocol) == before


def test_missing_approval_and_credential_authority_do_not_block_narrowing(protocol):
    created = drafts.create(protocol)
    record = created.json()
    # Declare a historically binding-changing revision and remove approval before trial.
    # These are rejection-boundary fixture inputs, not evidence of a genuine prior revision.
    with protocol.database.connect() as db:
        drafts.scoped(db, protocol)
        db.execute(
            "UPDATE aep.project_model_revisions SET requires_credentials_manage=true WHERE configuration_id=%s",
            (record["configuration_id"],),
        )
    config = json.loads((protocol.directory / "server.json").read_text())["settings"]
    config["model_configuration_approvals"] = None
    config["session_secret"] = base64.b64decode(config["session_secret"])
    assert (
        "project.credentials.manage" not in protocol.session["project_permissions"]["permissions"]
    )
    with TestClient(
        create_app(config, cancel_event=threading.Event()),
        base_url=protocol.origin,
        cookies=protocol.client.cookies.jar,
    ) as client:
        path = created.headers["location"] + "/disable"
        headers = protocol.headers(protocol.session)
        first = client.post(path, json=operations.command(record), headers=headers)
        assert first.status_code == 202
        assert client.get(first.headers["location"]).json() == first.json()
        assert (
            client.post(path, json=operations.command(record), headers=headers).json()
            == first.json()
        )


def test_outbox_failure_rolls_back_fence_operation_event_and_receipt(protocol):
    record = drafts.create(protocol).json()
    before = snapshot(protocol)
    with protocol.database.connect() as db:
        db.execute(
            "CREATE FUNCTION aep.reject_model_disable_outbox() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'declared outbox failure'; END $$"
        )
        db.execute(
            "CREATE TRIGGER reject_model_disable_outbox BEFORE INSERT ON aep.project_model_disablement_outbox FOR EACH ROW EXECUTE FUNCTION aep.reject_model_disable_outbox()"
        )
    headers = protocol.headers(protocol.session)
    try:
        assert operations.post(protocol, record, "disable", headers=headers).status_code == 500
        assert snapshot(protocol) == before
    finally:
        with protocol.database.connect() as db:
            db.execute(
                "DROP TRIGGER reject_model_disable_outbox ON aep.project_model_disablement_outbox"
            )
            db.execute("DROP FUNCTION aep.reject_model_disable_outbox()")
    assert operations.post(protocol, record, "disable", headers=headers).status_code == 202


def test_event_tables_force_scope_and_forbid_runtime_changes(protocol):
    record = drafts.create(protocol).json()
    assert operations.post(protocol, record, "disable").status_code == 202
    for table in ("project_model_disablement_audit", "project_model_disablement_outbox"):
        assert protocol.database.observe(
            "SELECT relrowsecurity,relforcerowsecurity FROM pg_class WHERE oid=%s::regclass",
            ("aep." + table,),
        ) == [(True, True)]
        with protocol.database.connect(runtime=True) as db:
            drafts.scoped(db, protocol, "foreign-project")
            assert (
                db.execute(
                    sql.SQL("SELECT record FROM aep.{}").format(sql.Identifier(table))
                ).fetchall()
                == []
            )
        for verb in ("DELETE FROM", "UPDATE"):
            with (
                pytest.raises(psycopg.errors.InsufficientPrivilege),
                protocol.database.connect(runtime=True) as db,
            ):
                drafts.scoped(db, protocol)
                statement = sql.SQL(
                    verb + " aep.{}" + (" SET record=record" if verb == "UPDATE" else "")
                ).format(sql.Identifier(table))
                db.execute(statement)


@pytest.mark.parametrize("journals", [0, 1, 2])
def test_runtime_cannot_commit_success_or_journals_without_disabled_head(protocol, journals):
    source = drafts.create(protocol).json()
    response = operations.post(protocol, source, "disable")
    assert response.status_code == 202
    target = drafts.create(protocol).json()
    identity = uuid.uuid4().hex
    record = {
        **response.json(),
        "operation_id": identity,
        "configuration_id": target["configuration_id"],
        "candidate_digest": target["candidate_digest"],
    }
    event = protocol.database.observe(
        "SELECT record FROM aep.project_model_disablement_audit WHERE operation_id=%s",
        (response.json()["operation_id"],),
    )[0][0] | {"event_id": identity, "resource_id": target["configuration_id"]}
    # Untrusted runtime SQL tries to commit each incomplete construction.
    with pytest.raises(psycopg.Error), protocol.database.connect(runtime=True) as db:
        drafts.scoped(db, protocol)
        db.execute(
            "INSERT INTO aep.project_model_operations "
            "(tenant_id,application_project_id,configuration_id,revision,operation_id,candidate_digest,"
            "principal_id,session_hash,environment_id,kind,state,context_bytes,record) "
            "SELECT tenant_id,application_project_id,%s,revision,%s,%s,principal_id,session_hash,"
            "environment_id,kind,state,context_bytes,%s FROM aep.project_model_operations WHERE operation_id=%s",
            (
                target["configuration_id"],
                identity,
                target["candidate_digest"],
                Jsonb(record),
                response.json()["operation_id"],
            ),
        )
        for table in ("project_model_disablement_audit", "project_model_disablement_outbox")[
            :journals
        ]:
            db.execute(
                "INSERT INTO aep." + table + " VALUES(%s,%s,%s,%s,%s,%s)",
                (
                    protocol.tenant,
                    protocol.project,
                    target["configuration_id"],
                    1,
                    identity,
                    Jsonb(event),
                ),
            )


def wait_for_database_waiter(protocol, blocker):
    deadline = time.monotonic() + 5
    while not protocol.database.observe(
        "SELECT count(*) FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid))",
        (blocker.info.backend_pid,),
    )[0][0]:
        assert time.monotonic() < deadline, "Product command did not reach the held lock"
        time.sleep(0.01)


def test_disable_wins_while_revision_waits_for_connection(protocol):
    created = drafts.create(protocol)
    record = created.json()
    body = {"expected_revision": 1, "settings": {**record["settings"], "max_output_tokens": 90}}
    with ThreadPoolExecutor(max_workers=1) as pool:
        with protocol.database.connect(runtime=True) as blocker:
            drafts.scoped(blocker, protocol)
            blocker.execute(
                "SELECT revision FROM aep.model_connections WHERE connection_id=%s FOR UPDATE",
                (record["settings"]["connection_id"],),
            ).fetchone()
            pending = pool.submit(
                drafts.post, protocol, created.headers["location"] + "/revisions", body
            )
            try:
                wait_for_database_waiter(protocol, blocker)
                assert operations.post(protocol, record, "disable").status_code == 202
                before = snapshot(protocol)
            finally:
                blocker.rollback()
        assert pending.result(timeout=5).status_code == 409
    assert snapshot(protocol) == before
    assert len(before["project_model_revisions"]) == 1
    assert len(before["project_model_disablement_audit"]) == 1


def test_revision_wins_while_disablement_waits_for_receipt_admission(protocol):
    created = drafts.create(protocol)
    record = created.json()
    headers = protocol.headers(protocol.session)
    scope = (
        protocol.tenant,
        protocol.person,
        "disable_project_model_configuration",
        created.headers["location"] + "/disable",
        headers["Idempotency-Key"],
    )
    with ThreadPoolExecutor(max_workers=1) as pool:
        with protocol.database.connect() as blocker:
            blocker.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (json.dumps(scope),)
            )
            pending = pool.submit(operations.post, protocol, record, "disable", headers=headers)
            try:
                wait_for_database_waiter(protocol, blocker)
                revised = drafts.post(
                    protocol,
                    created.headers["location"] + "/revisions",
                    {
                        "expected_revision": 1,
                        "settings": {**record["settings"], "max_output_tokens": 90},
                    },
                )
                assert revised.status_code == 200
                before = snapshot(protocol)
            finally:
                blocker.rollback()
        assert pending.result(timeout=5).status_code == 409
    assert snapshot(protocol) == before
    assert len(before["project_model_revisions"]) == 2
    assert before["project_model_disablement_audit"] == []


def test_real_session_expiry_during_head_wait_rolls_back_disablement(protocol):
    record = drafts.create(protocol).json()
    with protocol.database.connect() as db:
        drafts.scoped(db, protocol)
        sessions = db.execute(
            "UPDATE aep.sessions SET expires_at=clock_timestamp()+interval '3 seconds' "
            "WHERE tenant_id=%s AND principal_id=%s RETURNING tenant_id,session_hash,expires_at",
            (protocol.tenant, protocol.person),
        ).fetchall()
        assert sessions
        # M49 binds idle expiry to the original absolute identity lease. Keep
        # this shortened fixture lease coherent so admission reaches the held
        # head lock before actual wall-clock expiry, rather than rejecting
        # inconsistent activity evidence immediately.
        for tenant, session_hash, expires_at in sessions:
            assert (
                db.execute(
                    "UPDATE aep.session_activity SET idle_expires_at=LEAST(idle_expires_at,%s) "
                    "WHERE tenant_id=%s AND session_hash=%s",
                    (expires_at, tenant, session_hash),
                ).rowcount
                == 1
            )
    before = snapshot(protocol)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with protocol.database.connect(runtime=True) as blocker:
            drafts.scoped(blocker, protocol)
            blocker.execute(
                "SELECT revision FROM aep.project_model_configurations "
                "WHERE configuration_id=%s FOR UPDATE",
                (record["configuration_id"],),
            ).fetchone()
            pending = pool.submit(operations.post, protocol, record, "disable")
            try:
                wait_for_database_waiter(protocol, blocker)
                deadline = time.monotonic() + 5
                while not protocol.database.observe(
                    "SELECT bool_and(expires_at<=clock_timestamp()) FROM aep.sessions "
                    "WHERE tenant_id=%s AND principal_id=%s",
                    (protocol.tenant, protocol.person),
                )[0][0]:
                    assert time.monotonic() < deadline
                    time.sleep(0.01)
            finally:
                blocker.rollback()
        assert pending.result(timeout=5).status_code == 401
    assert snapshot(protocol) == before
