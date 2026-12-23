"""Never-enrolled reservation disconnection; no provider revocation qualification."""

import hashlib
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest
from psycopg.types.json import Jsonb
from tests.integration.backend import test_credential_connections as connections
from tests.integration.backend import test_native_profile_disablement as native_disable
from tests.integration.backend import test_native_profiles as profiles

from ai_support.contracts import canonical_json

pytestmark = pytest.mark.local_network
database = connections.database
protocol = connections.protocol
actor_protocol = native_disable.actor_protocol


def disconnect(protocol, record, headers=None):
    return protocol.client.post(
        protocol.base + "/" + record["connection_id"] + "/disconnect",
        json={
            "expected_generation": record["generation"],
            "expected_authorization_generation": record["authorization_generation"],
        },
        headers=headers or protocol.headers(protocol.session),
    )


def test_disconnect_retains_reservation_and_returns_bound_local_operation(protocol):
    created = connections.create(protocol)
    assert created.status_code == 201
    record = created.json()
    before = protocol.database.observe(
        "SELECT row_to_json(r) FROM aep.credential_connections r WHERE tenant_id=%s",
        (protocol.tenant,),
    )
    result = disconnect(protocol, record)
    assert result.status_code == 202
    operation = result.json()
    assert operation["kind"] == "disconnect" and operation["state"] == "succeeded"
    assert operation["resource_id"] == record["connection_id"]
    assert protocol.client.get(result.headers["location"]).json() == operation
    expected = {
        **record,
        "state": "disconnected",
        "authorization_generation": 2,
        "blocking_codes": ["connection_disconnected"],
    }
    assert protocol.client.get(created.headers["location"]).json() == expected
    page = protocol.client.get(
        protocol.base,
        params={
            "application_project_id": protocol.project,
            "environment_id": record["environment_id"],
        },
    )
    assert page.status_code == 200 and page.json()["items"] == [expected]
    assert (
        protocol.database.observe(
            "SELECT row_to_json(r) FROM aep.credential_connections r WHERE tenant_id=%s",
            (protocol.tenant,),
        )
        == before
    )


def test_runtime_can_lock_immutable_reservation_for_serialization(protocol):
    record = connections.create(protocol).json()
    with protocol.database.connect(runtime=True) as db:
        connections.scoped(db, protocol)
        assert db.execute(
            "SELECT connection_id FROM aep.credential_connections WHERE connection_id=%s FOR UPDATE",
            (record["connection_id"],),
        ).fetchone() == (record["connection_id"],)


@pytest.mark.parametrize("runtime", [False, True])
def test_lock_permission_does_not_allow_reservation_metadata_mutation(protocol, runtime):
    record = connections.create(protocol).json()
    for statement in (
        "UPDATE aep.credential_connections SET connection_id=connection_id",
        "DELETE FROM aep.credential_connections",
    ):
        with pytest.raises(psycopg.Error), protocol.database.connect(runtime=runtime) as db:
            connections.scoped(db, protocol)
            db.execute(statement + " WHERE connection_id=%s", (record["connection_id"],))
    assert protocol.client.get(protocol.base + "/" + record["connection_id"]).json() == record


def snapshot(protocol):
    return {
        table: protocol.database.observe(
            "SELECT row_to_json(r) FROM aep."
            + table
            + " r WHERE tenant_id=%s ORDER BY row_to_json(r)::text",
            (protocol.tenant,),
        )
        for table in (
            "credential_connections",
            "connection_disconnections",
            "native_profile_heads",
            "native_profile_revisions",
            "access_audit",
            "access_outbox",
            "idempotency_requests",
        )
    }


def test_exact_replay_fresh_duplicate_and_current_credential_authority(protocol):
    record = connections.create(protocol).json()
    headers = protocol.headers(protocol.session)
    # Integration management is not an additional permission for this narrowing operation.
    connections.grant(protocol, "user")
    connections.revoke(protocol, "integration-administrator")
    first = disconnect(protocol, record, headers)
    assert first.status_code == 202
    before = snapshot(protocol)
    repeated = disconnect(protocol, record, headers)
    assert repeated.status_code == 202 and repeated.json() == first.json()
    assert repeated.headers["location"] == first.headers["location"]
    assert disconnect(protocol, record).status_code == 409
    assert protocol.client.get(first.headers["location"]).json() == first.json()
    assert snapshot(protocol) == before
    connections.revoke(protocol, "credential-administrator")
    assert disconnect(protocol, record, headers).status_code == 403
    assert protocol.client.get(first.headers["location"]).status_code == 403
    assert snapshot(protocol) == before


@pytest.mark.parametrize(
    "field,value,status",
    [
        ("expected_generation", 2, 409),
        ("expected_authorization_generation", 2, 409),
        ("expected_generation", True, 422),
        ("expected_authorization_generation", 1.0, 422),
    ],
)
def test_generations_fail_without_effects(protocol, field, value, status):
    record = connections.create(protocol).json()
    before = snapshot(protocol)
    body = {"expected_generation": 1, "expected_authorization_generation": 1, field: value}
    result = protocol.client.post(
        protocol.base + "/" + record["connection_id"] + "/disconnect",
        json=body,
        headers=protocol.headers(protocol.session),
    )
    assert result.status_code == status
    assert snapshot(protocol) == before


@pytest.mark.parametrize("same_key", [False, True])
def test_concurrent_disconnect_is_one_fence(protocol, same_key):
    record = connections.create(protocol).json()
    headers = protocol.headers(protocol.session)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(
                lambda _: disconnect(protocol, record, headers if same_key else None), range(2)
            )
        )
    assert sorted(r.status_code for r in results) == ([202, 202] if same_key else [202, 409])
    assert len(snapshot(protocol)["connection_disconnections"]) == 1


def wait_blocked(protocol, blocker, count):
    deadline = time.monotonic() + 5
    while (
        protocol.database.observe(
            "SELECT count(*) FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid))",
            (blocker.info.backend_pid,),
        )[0][0]
        < count
    ):
        assert time.monotonic() < deadline
        time.sleep(0.01)


@pytest.mark.parametrize("disconnect_first", [False, True])
@pytest.mark.parametrize("direct_sql", [False, True])
def test_attachment_and_disconnect_have_serialized_winner(protocol, disconnect_first, direct_sql):
    connection_base = protocol.base
    protocol.connection_base = connection_base
    protocol.base = (
        f"/v1/tenants/{protocol.tenant}/projects/{protocol.project}/native-integration-profiles"
    )
    draft = profiles.create(protocol).json()
    reservation = profiles.reserve(protocol, draft).json()
    value = profiles.configuration(connection_id=reservation["connection_id"])
    profile_base = protocol.base

    def attach():
        if not direct_sql:
            return protocol.client.post(
                profile_base + "/" + draft["profile_id"] + "/revisions",
                json={"expected_revision": 1, "configuration": value},
                headers=protocol.headers(protocol.session),
            ).status_code
        raw = canonical_json(value)
        digest = hashlib.sha256(raw).hexdigest()
        record = {**draft, **value, "revision": 2, "configuration_digest": digest}
        try:
            with protocol.database.connect(runtime=True) as db:
                connections.scoped(db, protocol)
                db.execute(
                    "INSERT INTO aep.native_profile_revisions (tenant_id,application_project_id,profile_id,environment_id,revision,configuration_bytes,configuration_digest,connection_id,record) VALUES (%s,%s,%s,%s,2,%s,%s,%s,%s)",
                    (
                        protocol.tenant,
                        protocol.project,
                        draft["profile_id"],
                        value["environment_id"],
                        raw,
                        digest,
                        value["connection_id"],
                        Jsonb(record),
                    ),
                )
                db.execute(
                    "UPDATE aep.native_profile_heads SET revision=2 WHERE tenant_id=%s AND application_project_id=%s AND profile_id=%s",
                    (protocol.tenant, protocol.project, draft["profile_id"]),
                )
            return 200
        except psycopg.errors.CheckViolation:
            return 409

    def close():
        return protocol.client.post(
            connection_base + "/" + reservation["connection_id"] + "/disconnect",
            json={"expected_generation": 1, "expected_authorization_generation": 1},
            headers=protocol.headers(protocol.session),
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool, protocol.database.connect() as blocker:
        connections.scoped(blocker, protocol)
        blocker.execute(
            "SELECT 1 FROM aep.credential_connections WHERE connection_id=%s FOR UPDATE",
            (reservation["connection_id"],),
        )
        first = pool.submit(close if disconnect_first else attach)
        wait_blocked(protocol, blocker, 1)
        second = pool.submit(attach if disconnect_first else close)
        # A queued row lock may wait on the first waiter's tuple lock, so prove both active waiters independently.
        deadline = time.monotonic() + 5
        while (
            protocol.database.observe(
                "SELECT count(*) FROM pg_stat_activity WHERE cardinality(pg_blocking_pids(pid))>0"
            )[0][0]
            < 2
        ):
            assert time.monotonic() < deadline
            time.sleep(0.01)
        blocker.commit()
        results = first.result(timeout=5), second.result(timeout=5)
    assert results == ((202, 409) if disconnect_first else (200, 202))
    history = profiles.history(protocol, draft["profile_id"])
    assert len(history) == (1 if disconnect_first else 2)
    current = protocol.client.get(connection_base + "/" + reservation["connection_id"]).json()
    assert current["state"] == "disconnected" and current["authorization_generation"] == 2
    protocol.base = connection_base


def test_outbox_failure_rolls_back_then_original_retry_succeeds(protocol):
    record = connections.create(protocol).json()
    before = snapshot(protocol)
    with protocol.database.connect() as db:
        db.execute(
            "CREATE FUNCTION aep.reject_disconnect_outbox() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'declared failure'; END $$"
        )
        db.execute(
            "CREATE TRIGGER reject_disconnect_outbox BEFORE INSERT ON aep.access_outbox FOR EACH ROW WHEN (NEW.record->>'operation'='tenant_disconnect_connection') EXECUTE FUNCTION aep.reject_disconnect_outbox()"
        )
    headers = protocol.headers(protocol.session)
    try:
        assert disconnect(protocol, record, headers).status_code == 500
        assert snapshot(protocol) == before
    finally:
        with protocol.database.connect() as db:
            db.execute("DROP TRIGGER reject_disconnect_outbox ON aep.access_outbox")
            db.execute("DROP FUNCTION aep.reject_disconnect_outbox()")
    assert disconnect(protocol, record, headers).status_code == 202


@pytest.mark.parametrize("table", ["access_audit", "access_outbox"])
def test_privileged_writer_cannot_rewrite_committed_disable_journal(protocol, table):
    record = connections.create(protocol).json()
    result = disconnect(protocol, record)
    assert result.status_code == 202
    with pytest.raises(psycopg.errors.CheckViolation), protocol.database.connect() as db:
        connections.scoped(db, protocol)
        db.execute(
            "UPDATE aep."
            + table
            + " SET record=jsonb_set(record,'{outcome}','\"failed\"') WHERE event_id=%s",
            (result.json()["operation_id"],),
        )


def test_runtime_cannot_insert_disable_outbox_against_unrelated_audit(protocol):
    record = connections.create(protocol).json()
    before = snapshot(protocol)
    with (
        pytest.raises(psycopg.errors.CheckViolation),
        protocol.database.connect(runtime=True) as db,
    ):
        connections.scoped(db, protocol)
        db.execute(
            """
            INSERT INTO aep.access_audit(tenant_id,application_project_id,event_id,record,metadata)
            SELECT tenant_id,application_project_id,'unrelated-outbox',
              jsonb_set(record,'{event_id}','"unrelated-outbox"'), metadata
            FROM aep.access_audit WHERE tenant_id=%s AND application_project_id=%s
            AND record->>'resource_id'=%s LIMIT 1
        """,
            (protocol.tenant, protocol.project, record["connection_id"]),
        )
        db.execute(
            """
            INSERT INTO aep.access_outbox(tenant_id,application_project_id,event_id,record)
            SELECT tenant_id,application_project_id,event_id,
              jsonb_set(record || metadata,'{operation}','"tenant_disconnect_connection"')
            FROM aep.access_audit WHERE tenant_id=%s AND event_id='unrelated-outbox'
        """,
            (protocol.tenant,),
        )
    assert snapshot(protocol) == before


@pytest.mark.parametrize("outbox", [False, True])
def test_runtime_cannot_commit_partial_disable_journals(protocol, outbox):
    record = connections.create(protocol).json()
    result = disconnect(protocol, record)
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
        connections.scoped(db, protocol)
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
    protocol.base = protocol.connection_base
    record = connections.create(protocol).json()
    result = disconnect(protocol, record)
    assert result.status_code == 202
    before = snapshot(protocol)
    for old, new in (
        (protocol.tenant, protocol.other_tenant),
        (record["connection_id"], "unknown-connection"),
    ):
        assert (
            protocol.client.post(
                (protocol.base + "/" + record["connection_id"] + "/disconnect").replace(old, new),
                json={"expected_generation": 1, "expected_authorization_generation": 1},
                headers=protocol.headers(protocol.session),
            ).status_code
            == 404
        )
    assert (
        disconnect(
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


def test_session_expiry_while_waiting_for_head_leaves_no_fence_or_journals(protocol):
    record = connections.create(protocol).json()
    with protocol.database.connect() as db:
        connections.scoped(db, protocol)
        db.execute(
            "UPDATE aep.sessions SET expires_at=clock_timestamp()+interval '3 seconds' WHERE tenant_id=%s AND principal_id=%s",
            (protocol.tenant, protocol.person),
        )
    before = snapshot(protocol)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with protocol.database.connect(runtime=True) as blocker:
            connections.scoped(blocker, protocol)
            blocker.execute(
                "SELECT connection_id FROM aep.credential_connections WHERE connection_id=%s FOR UPDATE",
                (record["connection_id"],),
            ).fetchone()
            pending = pool.submit(disconnect, protocol, record)
            try:
                wait_blocked(protocol, blocker, 1)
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
