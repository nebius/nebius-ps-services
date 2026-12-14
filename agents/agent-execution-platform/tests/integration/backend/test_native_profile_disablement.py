"""Local never-active profile disablement; no enrollment or provider qualification."""

import json
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import httpx
import psycopg
import pytest
from psycopg.types.json import Jsonb
from tests.integration.backend import test_native_profiles as profiles

pytestmark = pytest.mark.local_network
database = profiles.database
connection_protocol = profiles.connection_protocol
protocol = profiles.protocol


def disable(protocol, record, headers=None):
    return protocol.client.post(
        protocol.base + "/" + record["profile_id"] + "/disable",
        json={"expected_revision": record["revision"]},
        headers=headers or protocol.headers(protocol.session),
    )


def test_exact_draft_disablement_projects_current_head_and_bound_operation(protocol):
    created = profiles.create(protocol)
    assert created.status_code == 201
    candidate = created.json()
    history = profiles.history(protocol, candidate["profile_id"])
    result = disable(protocol, candidate)
    assert result.status_code == 202
    operation = result.json()
    assert operation["kind"] == "disable_native_resource"
    assert operation["native_resource_kind"] == "native_integration_profile"
    assert operation["state"] == "succeeded"
    assert operation["expected_revision"] == candidate["revision"]
    assert operation["resource_id"] == candidate["profile_id"]
    assert protocol.client.get(result.headers["location"]).json() == operation
    expected = {**candidate, "state": "disabled"}
    assert protocol.client.get(created.headers["location"]).json() == expected
    assert protocol.client.get(protocol.base).json()["items"] == [expected]
    assert profiles.history(protocol, candidate["profile_id"]) == history


def snapshot(protocol):
    return {
        table: protocol.database.observe(
            "SELECT row_to_json(r) FROM aep."
            + table
            + " r WHERE tenant_id=%s ORDER BY row_to_json(r)::text",
            (protocol.tenant,),
        )
        for table in (
            "native_profile_heads",
            "native_profile_revisions",
            "native_profile_disablements",
            "credential_connections",
            "access_audit",
            "access_outbox",
            "idempotency_requests",
        )
    }


def test_reserved_connection_and_history_unchanged_by_disable_and_exact_replay(protocol):
    candidate = profiles.create(protocol).json()
    reservation = profiles.reserve(protocol, candidate)
    assert reservation.status_code == 201
    revised = profiles.revise(
        protocol,
        candidate,
        profiles.configuration(connection_id=reservation.json()["connection_id"]),
    )
    assert revised.status_code == 200
    record = revised.json()
    before = snapshot(protocol)
    headers = protocol.headers(protocol.session)
    result = disable(protocol, record, headers)
    assert result.status_code == 202
    after = snapshot(protocol)
    for table in ("native_profile_heads", "native_profile_revisions", "credential_connections"):
        assert after[table] == before[table]
    for table in (
        "native_profile_disablements",
        "access_audit",
        "access_outbox",
        "idempotency_requests",
    ):
        assert len(after[table]) == len(before[table]) + 1
    replay = disable(protocol, record, headers)
    assert replay.status_code == 202 and replay.json() == result.json()
    assert replay.headers["location"] == result.headers["location"]
    assert disable(protocol, record).status_code == 409
    assert profiles.revise(protocol, record).status_code == 409
    assert snapshot(protocol) == after


@pytest.mark.parametrize("role", ["integration-administrator", "credential-administrator"])
def test_current_both_permissions_own_replay_and_tenant_status(protocol, role):
    record = profiles.create(protocol).json()
    headers = protocol.headers(protocol.session)
    result = disable(protocol, record, headers)
    assert result.status_code == 202
    profiles.revoke(protocol, role)
    before = snapshot(protocol)
    assert disable(protocol, record, headers).status_code == 403
    assert protocol.client.get(result.headers["location"]).status_code == 403
    assert snapshot(protocol) == before


@pytest.mark.parametrize("value,status", [(2, 409), (True, 422), (1.0, 422), (0, 422)])
def test_exact_revision_and_closed_body_fail_without_effects(protocol, value, status):
    record = profiles.create(protocol).json()
    before = snapshot(protocol)
    result = protocol.client.post(
        protocol.base + "/" + record["profile_id"] + "/disable",
        json={"expected_revision": value},
        headers=protocol.headers(protocol.session),
    )
    assert result.status_code == status
    assert snapshot(protocol) == before


@pytest.mark.parametrize("same_key", [False, True])
def test_concurrent_disable_receipts_have_exactly_one_effect(protocol, same_key):
    record = profiles.create(protocol).json()
    headers = protocol.headers(protocol.session)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(lambda _: disable(protocol, record, headers if same_key else None), range(2))
        )
    assert sorted(r.status_code for r in results) == ([202, 202] if same_key else [202, 409])
    if same_key:
        assert results[0].json() == results[1].json()
    assert len(snapshot(protocol)["native_profile_disablements"]) == 1


def wait_for_blocked(protocol, blocker):
    deadline = time.monotonic() + 5
    while not protocol.database.observe(
        "SELECT count(*) FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid))",
        (blocker.info.backend_pid,),
    )[0][0]:
        assert time.monotonic() < deadline
        time.sleep(0.01)


def test_revision_wins_before_disable_admission(protocol):
    record = profiles.create(protocol).json()
    headers = protocol.headers(protocol.session)
    scope = (
        protocol.tenant,
        protocol.person,
        "disable_nativeintegrationprofile",
        protocol.base + "/" + record["profile_id"] + "/disable",
        headers["Idempotency-Key"],
    )
    with ThreadPoolExecutor(max_workers=1) as pool:
        with protocol.database.connect() as blocker:
            blocker.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (json.dumps(scope),)
            )
            pending = pool.submit(disable, protocol, record, headers)
            try:
                wait_for_blocked(protocol, blocker)
                assert profiles.revise(protocol, record).status_code == 200
                before = snapshot(protocol)
            finally:
                blocker.rollback()
        assert pending.result(timeout=5).status_code == 409
    assert snapshot(protocol) == before


def test_disable_wins_before_revision_admission(protocol):
    record = profiles.create(protocol).json()
    headers = protocol.headers(protocol.session)
    scope = (
        protocol.tenant,
        protocol.person,
        "revise_nativeintegrationprofile",
        protocol.base + "/" + record["profile_id"] + "/revisions",
        headers["Idempotency-Key"],
    )
    with ThreadPoolExecutor(max_workers=1) as pool:
        with protocol.database.connect() as blocker:
            blocker.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (json.dumps(scope),)
            )
            pending = pool.submit(profiles.revise, protocol, record, headers=headers)
            try:
                wait_for_blocked(protocol, blocker)
                assert disable(protocol, record).status_code == 202
                before = snapshot(protocol)
            finally:
                blocker.rollback()
        assert pending.result(timeout=5).status_code == 409
    assert snapshot(protocol) == before


def test_session_expiry_while_waiting_for_head_leaves_no_fence_or_journals(protocol):
    record = profiles.create(protocol).json()
    with protocol.database.connect() as db:
        profiles.scoped(db, protocol)
        db.execute(
            "UPDATE aep.sessions SET expires_at=clock_timestamp()+interval '3 seconds' WHERE tenant_id=%s AND principal_id=%s",
            (protocol.tenant, protocol.person),
        )
    before = snapshot(protocol)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with protocol.database.connect(runtime=True) as blocker:
            profiles.scoped(blocker, protocol)
            blocker.execute(
                "SELECT revision FROM aep.native_profile_heads WHERE profile_id=%s FOR UPDATE",
                (record["profile_id"],),
            ).fetchone()
            pending = pool.submit(disable, protocol, record)
            try:
                wait_for_blocked(protocol, blocker)
                deadline = time.monotonic() + 5
                while not protocol.database.observe(
                    "SELECT bool_and(expires_at<=clock_timestamp()) FROM aep.sessions WHERE tenant_id=%s AND principal_id=%s",
                    (protocol.tenant, protocol.person),
                )[0][0]:
                    assert time.monotonic() < deadline
                    time.sleep(0.01)
            finally:
                blocker.rollback()
        assert pending.result(timeout=5).status_code == 401
    assert snapshot(protocol) == before


def test_disabled_head_and_fence_cannot_be_reset_by_sql(protocol):
    record = profiles.create(protocol).json()
    assert disable(protocol, record).status_code == 202
    before = snapshot(protocol)
    for statement in (
        "DELETE FROM aep.native_profile_disablements",
        "UPDATE aep.native_profile_disablements SET record=record",
        "DELETE FROM aep.native_profile_heads",
        "UPDATE aep.native_profile_heads SET revision=revision+1",
    ):
        for runtime in (True, False):
            with pytest.raises(psycopg.Error), protocol.database.connect(runtime=runtime) as db:
                profiles.scoped(db, protocol)
                db.execute(statement + " WHERE tenant_id=%s", (protocol.tenant,))
    assert snapshot(protocol) == before


@pytest.mark.parametrize("table", ["access_audit", "access_outbox"])
def test_privileged_writer_cannot_rewrite_committed_disable_journal(protocol, table):
    record = profiles.create(protocol).json()
    result = disable(protocol, record)
    assert result.status_code == 202
    with pytest.raises(psycopg.errors.CheckViolation), protocol.database.connect() as db:
        profiles.scoped(db, protocol)
        db.execute(
            "UPDATE aep."
            + table
            + " SET record=jsonb_set(record,'{outcome}','\"failed\"') WHERE event_id=%s",
            (result.json()["operation_id"],),
        )


def test_runtime_cannot_insert_disable_outbox_against_unrelated_audit(protocol):
    record = profiles.create(protocol).json()
    before = snapshot(protocol)
    with (
        pytest.raises(psycopg.errors.CheckViolation),
        protocol.database.connect(runtime=True) as db,
    ):
        profiles.scoped(db, protocol)
        db.execute(
            """
            INSERT INTO aep.access_audit(tenant_id,application_project_id,event_id,record,metadata)
            SELECT tenant_id,application_project_id,'unrelated-outbox',
              jsonb_set(record,'{event_id}','"unrelated-outbox"'), metadata
            FROM aep.access_audit WHERE tenant_id=%s AND application_project_id=%s
            AND record->>'resource_id'=%s LIMIT 1
        """,
            (protocol.tenant, protocol.project, record["profile_id"]),
        )
        db.execute(
            """
            INSERT INTO aep.access_outbox(tenant_id,application_project_id,event_id,record)
            SELECT tenant_id,application_project_id,event_id,
              jsonb_set(record || metadata,'{operation}','"disable_nativeintegrationprofile"')
            FROM aep.access_audit WHERE tenant_id=%s AND event_id='unrelated-outbox'
        """,
            (protocol.tenant,),
        )
    assert snapshot(protocol) == before


def test_outbox_failure_rolls_back_all_effects_and_original_retry_succeeds(protocol):
    record = profiles.create(protocol).json()
    before = snapshot(protocol)
    with protocol.database.connect() as db:
        db.execute(
            "CREATE FUNCTION aep.reject_native_disable_outbox() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'declared outbox failure'; END $$"
        )
        db.execute(
            "CREATE TRIGGER reject_native_disable_outbox BEFORE INSERT ON aep.access_outbox FOR EACH ROW WHEN (NEW.record->>'operation'='disable_nativeintegrationprofile') EXECUTE FUNCTION aep.reject_native_disable_outbox()"
        )
    headers = protocol.headers(protocol.session)
    try:
        assert disable(protocol, record, headers).status_code == 500
        assert snapshot(protocol) == before
    finally:
        with protocol.database.connect() as db:
            db.execute("DROP TRIGGER reject_native_disable_outbox ON aep.access_outbox")
            db.execute("DROP FUNCTION aep.reject_native_disable_outbox()")
    assert disable(protocol, record, headers).status_code == 202


@pytest.mark.parametrize("outbox", [False, True])
def test_runtime_cannot_commit_partial_disable_journals(protocol, outbox):
    record = profiles.create(protocol).json()
    result = disable(protocol, record)
    assert result.status_code == 202
    identity = uuid.uuid4().hex
    event = protocol.database.observe(
        "SELECT record FROM aep.access_audit WHERE event_id=%s", (result.json()["operation_id"],)
    )[0][0] | {"event_id": identity}
    metadata = {"application_project_id": protocol.project}
    before = snapshot(protocol)
    with (
        pytest.raises(psycopg.errors.CheckViolation),
        protocol.database.connect(runtime=True) as db,
    ):
        profiles.scoped(db, protocol)
        db.execute("SELECT set_config('aep.principal_id',%s,true)", (protocol.person,))
        db.execute(
            "INSERT INTO aep.access_audit VALUES(%s,%s,%s,%s,%s)",
            (protocol.tenant, protocol.project, identity, Jsonb(event), Jsonb(metadata)),
        )
        if outbox:
            db.execute(
                "INSERT INTO aep.access_outbox VALUES(%s,%s,%s,%s)",
                (protocol.tenant, protocol.project, identity, Jsonb(event | metadata)),
            )
    assert snapshot(protocol) == before


def test_scope_origin_unknown_status_and_original_actor_are_enforced(actor_protocol):
    protocol, other = actor_protocol
    record = profiles.create(protocol).json()
    result = disable(protocol, record)
    assert result.status_code == 202
    before = snapshot(protocol)
    for old, new in (
        (protocol.tenant, protocol.other_tenant),
        (protocol.project, "foreign-project"),
    ):
        assert (
            protocol.client.post(
                protocol.base.replace(old, new) + "/" + record["profile_id"] + "/disable",
                json={"expected_revision": record["revision"]},
                headers=protocol.headers(protocol.session),
            ).status_code
            == 404
        )
    assert (
        disable(
            protocol,
            record,
            {**protocol.headers(protocol.session), "Origin": "https://foreign.example.invalid"},
        ).status_code
        == 403
    )
    assert (
        protocol.client.get(
            result.headers["location"].replace(result.json()["operation_id"], "unknown-operation")
        ).status_code
        == 404
    )
    assert (
        protocol.client.get(
            result.headers["location"].replace(protocol.tenant, protocol.other_tenant)
        ).status_code
        == 404
    )
    assert snapshot(protocol) == before
    assert other.get(result.headers["location"]).status_code == 404
    assert snapshot(protocol) == before


@pytest.fixture
def actor_protocol(database):
    with profiles.connections.prepared_connection_protocol(database) as protocol:
        protocol.connection_base = protocol.base
        protocol.base = (
            f"/v1/tenants/{protocol.tenant}/projects/{protocol.project}/native-integration-profiles"
        )
        with httpx.Client(
            base_url=protocol.origin,
            verify=protocol.context,
            follow_redirects=False,
            trust_env=False,
            timeout=10,
        ) as other:
            assert (
                protocol.login(browser=other, claims={"sub": uuid.uuid4().hex})[0].status_code
                == 303
            )
            person = other.get("/v1/session").json()["principal_id"]
            with protocol.database.connect() as db:
                profiles.scoped(db, protocol)
                db.execute(
                    "UPDATE aep.principals SET access_state='active' WHERE tenant_id=%s AND principal_id=%s",
                    (protocol.tenant, person),
                )
                db.execute(
                    "INSERT INTO aep.group_memberships VALUES(%s,%s,%s,1)",
                    (protocol.tenant, protocol.group, person),
                )
            view = other.get(
                "/v1/session", params={"application_project_id": protocol.project}
            ).json()
            assert set(view["project_permissions"]["permissions"]) >= {
                "project.integrations.manage",
                "project.credentials.manage",
            }
            custody_before = protocol.custody.observations()
            yield protocol, other
            assert protocol.custody.observations() == custody_before
