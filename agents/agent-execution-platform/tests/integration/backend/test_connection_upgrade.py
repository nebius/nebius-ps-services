"""Retain inert connection records across restart and upgrade without live credentials."""

import json
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from tests.fixtures.grant_predecessor import advance_to_current
from tests.fixtures.protocol_restart import restart_and_get
from tests.integration.backend import test_connection_disconnection as disconnections
from tests.integration.backend import test_credential_connections as reservations
from tests.integration.backend import test_integration_identities as identities
from tests.integration.backend.test_resource_control_migration import original_database

pytestmark = pytest.mark.local_network
identity_protocol = identities.protocol
connection_protocol = reservations.protocol


@pytest.fixture
def database():
    historical = original_database(maximum=66)
    try:
        yield historical
    finally:
        historical.close()


def retained(protocol):
    return {
        **reservations.effects(protocol),
        "authorization": reservations.authority(protocol),
        "custody": protocol.custody.observations(),
        "connections": protocol.database.observe(
            "SELECT record FROM aep.credential_connections WHERE tenant_id=%s ORDER BY connection_id",
            (protocol.tenant,),
        ),
        "identities": protocol.database.observe(
            "SELECT record FROM aep.integration_identities WHERE tenant_id=%s ORDER BY identity_id",
            (protocol.tenant,),
        ),
    }


@pytest.mark.parametrize("resource", ["connection", "identity"])
@pytest.mark.parametrize("outcome", ["expired", "conflict"])
def test_session_expiring_during_receipt_wait_hides_retry_outcome(request, resource, outcome):
    protocol = request.getfixturevalue(resource + "_protocol")
    database = protocol.database
    if resource == "connection":
        api = reservations
        operation = "tenant_create_connection"
        changed = reservations.configuration(protocol, destination_binding_id="other")
    else:
        api = identities
        operation = "tenant_create_integration_identity"
        changed = identities.identity_request(protocol.project, display_name="Changed")
    headers = protocol.headers(protocol.session)
    key = headers["Idempotency-Key"]
    original = api.create(protocol, headers=headers)
    assert original.status_code == 201
    # Age the retained receipt only in the explicit historical fixture.
    # The session deadline below must elapse naturally while the API waits.
    if outcome == "expired":
        with database.connect() as db:
            api.scoped(db, protocol)
            assert (
                db.execute(
                    "UPDATE aep.idempotency_requests SET expires_at=clock_timestamp()-interval '1 second' "
                    "WHERE tenant_id=%s AND operation=%s AND retry_key=%s",
                    (protocol.tenant, operation, key),
                ).rowcount
                == 1
            )
    advance_to_current(database, 66)

    def retry():
        return api.create(
            protocol, value=changed if outcome == "conflict" else None, headers=headers
        )

    active = retry()
    if outcome == "expired":
        assert active.status_code == 410
        assert active.headers["location"] == original.headers["location"]
    else:
        assert active.status_code == 409
    scope = (protocol.tenant, protocol.session["principal_id"], operation, protocol.base, key)
    before = retained(protocol)
    with database.connect() as db:
        api.scoped(db, protocol)
        assert (
            db.execute(
                "UPDATE aep.sessions SET expires_at=clock_timestamp()+interval '2 seconds' "
                "WHERE tenant_id=%s AND principal_id=%s",
                scope[:2],
            ).rowcount
            == 1
        )
        assert (
            db.execute(
                "UPDATE aep.session_activity a SET idle_expires_at=s.expires_at FROM aep.sessions s "
                "WHERE a.tenant_id=s.tenant_id AND a.session_hash=s.session_hash "
                "AND s.tenant_id=%s AND s.principal_id=%s",
                scope[:2],
            ).rowcount
            == 1
        )
    with ThreadPoolExecutor(max_workers=1) as pool:
        with database.connect() as blocker:
            blocker.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (json.dumps(scope),)
            )
            pending = pool.submit(retry)
            try:
                reservations.wait_for_blocker(database, blocker.info.backend_pid)
                deadline = time.monotonic() + 5
                while database.observe(
                    "SELECT expires_at<=clock_timestamp() FROM aep.sessions "
                    "WHERE tenant_id=%s AND principal_id=%s",
                    scope[:2],
                ) != [(True,)]:
                    assert time.monotonic() < deadline
                    time.sleep(0.02)
                assert not pending.done()
            finally:
                blocker.rollback()
        response = pending.result(timeout=5)
    assert response.status_code == 401
    assert {"location", "idempotency-key-expires-at"}.isdisjoint(response.headers)
    assert retained(protocol) == before


def test_identity_restart_and_current_replay(identity_protocol):
    protocol = identity_protocol
    headers = protocol.headers(protocol.session)
    original = identities.create(protocol, headers=headers)
    assert original.status_code == 201
    record = original.json()
    assert record["verification_state"] == "unverified"
    before = retained(protocol)
    assert before["identities"] == [(record,)] and not before["connections"]
    observed = restart_and_get(protocol, identities.fixture, original.headers["location"])
    assert observed.status_code == 200 and observed.json() == record
    assert retained(protocol) == before
    advance_to_current(protocol.database, 66)
    assert identities.listing(protocol).json()["items"] == [record]
    replay = identities.create(protocol, headers=headers)
    assert replay.status_code == 201 and replay.json() == record
    for name in ("location", "idempotency-key-expires-at"):
        assert replay.headers[name] == original.headers[name]
    refused = identities.create(protocol)
    assert refused.status_code == 503
    assert refused.json()["code"] == "dependency_unavailable"
    assert retained(protocol) == before


def test_inert_connection_restart_and_current_replay(database):
    with reservations.prepared_connection_protocol(database) as protocol:
        headers = protocol.headers(protocol.session)
        original = reservations.create(protocol, headers=headers)
        assert original.status_code == 201
        location = original.headers["location"]
        record = original.json()
        assert record["state"] == "reserved"
        before = retained(protocol)
        assert before["connections"] == [(record,)]
        assert before["identities"] == [(protocol.identity,)]
        observed = restart_and_get(
            protocol, reservations.fixture, location, observe=reservations.observe_owned
        )
        assert observed.status_code == 200 and observed.json() == record
        assert retained(protocol) == before
        advance_to_current(database, 66)
        assert protocol.client.get(location).json() == record
        assert reservations.listing(protocol).json()["items"] == [record]
        replay = reservations.create(protocol, headers=headers)
        assert replay.status_code == 201 and replay.json() == record
        for name in ("location", "idempotency-key-expires-at"):
            assert replay.headers[name] == original.headers[name]
        assert retained(protocol) == before
        fresh = protocol.headers(protocol.session)
        for _ in range(2):
            response = reservations.create(protocol, headers=fresh)
            assert response.status_code == 503
            assert response.json()["code"] == "dependency_unavailable"
            assert retained(protocol) == before
        refused = disconnections.disconnect(protocol, record)
        assert refused.status_code == 503
        assert refused.json()["code"] == "dependency_unavailable"
        assert not disconnections.snapshot(protocol)["connection_disconnections"]
        assert protocol.client.get(location).json() == record
        assert retained(protocol) == before


@pytest.mark.parametrize("same_key", [True, False])
def test_concurrent_disconnect_preserves_one_operation_through_upgrade(database, same_key):
    with reservations.prepared_connection_protocol(database) as protocol:
        original = reservations.create(protocol)
        assert original.status_code == 201
        record = original.json()
        custody = protocol.custody.observations()
        headers = protocol.headers(protocol.session)
        attempts = [headers, headers if same_key else protocol.headers(protocol.session)]
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(
                pool.map(lambda h: disconnections.disconnect(protocol, record, h), attempts)
            )
        assert sorted(r.status_code for r in responses) == ([202, 202] if same_key else [202, 409])
        winner = next(i for i, r in enumerate(responses) if r.status_code == 202)
        operation = responses[winner].json()
        assert (
            operation["state"] == "succeeded"
            and operation["resource_id"] == record["connection_id"]
        )
        if same_key:
            assert responses[0].json() == responses[1].json()
        before = disconnections.snapshot(protocol)
        assert len(before["connection_disconnections"]) == 1
        advance_to_current(database, 66)
        replay = disconnections.disconnect(protocol, record, attempts[winner])
        assert replay.status_code == 202 and replay.json() == operation
        assert replay.headers["location"] == responses[winner].headers["location"]
        projected = protocol.client.get(original.headers["location"])
        assert projected.status_code == 200
        assert projected.json() == {
            **record,
            "state": "disconnected",
            "authorization_generation": 2,
            "blocking_codes": ["connection_disconnected"],
        }
        assert disconnections.snapshot(protocol) == before
        assert protocol.custody.observations() == custody
