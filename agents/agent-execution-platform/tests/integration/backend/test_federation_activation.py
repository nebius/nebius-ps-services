"""Actual TLS stage/test/activate/login with independent PostgreSQL and I/O observations.

The existing controlled issuer signs test/login input. It never writes a passed
test or activation. Named fault/capacity setup is explicit and occurs before the
affected trial; no real-provider or deployment qualification is inferred.
"""

import copy
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest
from psycopg.errors import InsufficientPrivilege, UniqueViolation
from psycopg.types.json import Jsonb
from tests.integration.backend.test_auth_concurrency import DeferredCallback, SensitiveBrowser
from tests.integration.backend.test_federation_testing import (
    callback,
    issue,
    scoped_db,
    start,
    wire_events,
)
from tests.integration.backend.test_federation_testing import (
    database as database,
)
from tests.integration.backend.test_federation_testing import (
    trial as trial,
)

from ai_support.domain import COOKIE
from ai_support.security import digest

pytestmark = pytest.mark.local_network


def passed(t):
    response = start(t, revision=t.record["revision"])
    assert response.status_code == 200
    assert callback(t, issue(t, response)).status_code == 303
    rows = t.p.database.observe(
        "SELECT receipt FROM aep.federation_tests WHERE tenant_id=%s AND identity_provider_id=%s AND test_id=%s AND state='passed'",
        (t.p.tenant, t.identity, response.json()["test_id"]),
    )
    assert len(rows) == 1
    return rows[0][0]["test_receipt_id"]  # Observe the stored public ID, never assume an alias.


def activate(t, receipt, *, active=None, headers=None, **changes):
    value = {
        "expected_revision": t.record["revision"],
        "expected_active_revision": active,
        "test_receipt_id": receipt,
        **changes,
    }
    return t.client.post(
        t.path + "/activate", json=value, headers=headers or t.p.headers(t.p.session)
    )


def snapshot(t):
    return {
        table: t.p.database.observe(
            "SELECT row_to_json(t) FROM aep."
            + table
            + " t WHERE tenant_id=%s ORDER BY row_to_json(t)::text",
            (t.p.tenant,),
        )
        for table in (
            "identity_providers",
            "sessions",
            "principals",
            "federation_tests",
            "federation_credentials",
            "federation_activations",
            "federation_audit",
            "federation_outbox",
            "idempotency_requests",
        )
    }


def io(t):
    return wire_events(t), t.p.custody.observations()


def stage(t, *, seconds=86400):
    value = {
        "expected_revision": t.record["revision"],
        "method": "client_secret",
        "client_secret": (t.p.directory / "issuer-client-secret").read_text(),
        "declared_expires_at": (datetime.now(UTC) + timedelta(seconds=seconds)).isoformat(),
    }
    response = t.client.post(t.path + "/credentials", json=value, headers=t.p.headers(t.p.session))
    assert response.status_code == 200 and response.json()["status"] == "staged"
    return response.json()["credential_generation"]


def current_provider(t):
    path = t.p.base + "/" + t.p.provider
    response = t.client.get(path)
    assert response.status_code == 200 and response.json()["state"] == "active"
    return SimpleNamespace(
        p=t.p,
        client=t.client,
        path=path,
        record=response.json(),
        identity=t.p.provider,
        node=t.node,
    )


def login(t, client, *, sensitive=False, defer=False):
    original = t.p.provider
    t.p.provider = t.identity  # Only choose the product login route in fixture input.
    try:
        return t.p.login(
            browser=SensitiveBrowser(client) if sensitive else client,
            callback_browser=DeferredCallback() if defer else client,
        )
    finally:
        t.p.provider = original


def browser(t):
    return httpx.Client(
        base_url=t.p.origin, verify=t.p.context, trust_env=False, follow_redirects=False, timeout=10
    )


def test_product_stage_test_activate_and_actual_login_without_activation_io(trial):
    t = trial
    receipt = passed(t)
    before = snapshot(t)
    observed = io(t)
    response = activate(t, receipt)
    assert response.status_code == 200
    value = response.json()
    assert (
        value["state"] == "active"
        and value["active_revision"] == 1
        and value["test_receipt_id"] == receipt
    )
    assert value["credential"]["status"] == "verified" and io(t) == observed
    after = snapshot(t)
    assert len(after["federation_activations"]) == 1
    assert after["federation_tests"] == before["federation_tests"]
    assert after["federation_credentials"] == before["federation_credentials"]
    assert len(after["federation_audit"]) == len(before["federation_audit"]) + 1
    assert len(after["federation_outbox"]) == len(before["federation_outbox"]) + 1
    assert len(after["idempotency_requests"]) == len(before["idempotency_requests"]) + 1
    assert t.client.get(t.path).json() == value
    with browser(t) as current:
        assert login(t, current)[0].status_code == 303
        session = current.get("/v1/session").json()
        assert session["identity_provider_id"] == t.identity
    assert len(wire_events(t)) > len(observed[0])  # Login, not activation, contacts the issuer.


def test_same_revision_rotation_revokes_self_and_rejects_old_login_then_allows_new_login(trial):
    t = current_provider(trial)
    generation = stage(t)
    receipt = passed(t)
    with browser(t) as old:
        _, query = login(t, old, defer=True)
        old_actor = digest(t.client.cookies.get(COOKIE))
        before = io(t)
        response = activate(t, receipt, active=1)
        assert response.status_code == 200 and io(t) == before
        assert (
            response.json()["revision"] == 1
            and response.json()["credential"]["credential_generation"] == generation
        )
        assert t.client.get("/v1/session").status_code == 401
        sessions = t.p.database.observe(
            "SELECT revoked,authentication_metadata->'sensitive_authentication_proof' FROM aep.sessions WHERE tenant_id=%s AND identity_provider_id=%s",
            (t.p.tenant, t.identity),
        )
        assert sessions and all(revoked and proof is None for revoked, proof in sessions)
        assert old.get("/auth/callback/" + t.identity, params=query).status_code == 400
        assert t.p.database.observe(
            "SELECT revoked FROM aep.sessions WHERE tenant_id=%s AND session_hash=%s",
            (t.p.tenant, old_actor),
        ) == [(True,)]
    assert login(t, t.client)[0].status_code == 303
    assert login(t, t.client, sensitive=True)[0].status_code == 303
    t.p.session = t.client.get("/v1/session").json()
    next_generation = stage(t)
    view = t.client.get(t.path).json()
    assert (
        view["state"] == "draft" and view["active_revision"] == 1 and next_generation > generation
    )
    second = activate(t, passed(t), active=1)
    assert (
        second.status_code == 200
        and second.json()["first_activated_at"] == response.json()["first_activated_at"]
    )
    assert second.json()["credential"]["credential_generation"] == next_generation
    assert (
        len(
            t.p.database.observe(
                "SELECT test_id FROM aep.federation_activations WHERE tenant_id=%s AND identity_provider_id=%s",
                (t.p.tenant, t.identity),
            )
        )
        == 2
    )


def test_historical_command_receipt_needs_current_authority_but_not_original_session(trial):
    t = trial
    receipt = passed(t)
    headers = t.p.headers(t.p.session)
    first = activate(t, receipt, headers=headers)
    assert first.status_code == 200
    assert (
        t.p.login(browser=SensitiveBrowser(t.client), callback_browser=t.client)[0].status_code
        == 303
    )
    t.p.session = t.client.get("/v1/session").json()
    newheaders = t.p.headers(t.p.session, headers["Idempotency-Key"])
    before = snapshot(t)
    events = io(t)
    replay = activate(t, receipt, headers=newheaders)
    assert (
        replay.status_code == 200
        and replay.json() == first.json()
        and snapshot(t) == before
        and io(t) == events
    )
    assert activate(t, receipt, headers=newheaders, expected_revision=2).status_code == 409
    with scoped_db(t) as db:
        db.execute(
            "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND assignment_id='test-admin'",
            (t.p.tenant,),
        )
    assert activate(t, receipt, headers=newheaders).status_code == 403


def test_fresh_redundant_passed_test_cannot_publish_same_target_again(trial):
    t = trial
    assert activate(t, passed(t)).status_code == 200
    next_receipt = passed(t)
    before = snapshot(t)
    events = io(t)
    assert activate(t, next_receipt, active=1).status_code == 409
    assert snapshot(t) == before and io(t) == events


@pytest.mark.parametrize(
    "change",
    [
        "missing",
        "wrong-session",
        "superseded",
        "candidate-revised",
        "wrong-active",
        "missing-proof",
    ],
)
def test_ineligible_activation_has_no_publication_or_external_effect(trial, change):
    t = trial
    receipt = passed(t)
    options = {}
    if change == "missing":
        receipt = "unknown-receipt"
    elif change == "wrong-session":
        assert (
            t.p.login(browser=SensitiveBrowser(t.client), callback_browser=t.client)[0].status_code
            == 303
        )
        t.p.session = t.client.get("/v1/session").json()
    elif change == "superseded":
        assert start(t).status_code == 200
    elif change == "candidate-revised":
        assert (
            t.client.post(
                t.path + "/draft",
                json={
                    "expected_revision": 1,
                    "display_name": "Changed",
                    "client_id": "foundation-client",
                    "provider_profile_id": t.record["provider_profile_id"],
                },
                headers=t.p.headers(t.p.session),
            ).status_code
            == 200
        )
    elif change == "wrong-active":
        options["active"] = 1
    else:
        with scoped_db(t) as db:
            db.execute(
                "UPDATE aep.sessions SET authentication_metadata=jsonb_set(authentication_metadata,'{sensitive_authentication_proof}','null') WHERE tenant_id=%s",
                (t.p.tenant,),
            )
    before = snapshot(t)
    events = io(t)
    assert activate(t, receipt, **options).status_code in (403, 404, 409)
    assert snapshot(t) == before and io(t) == events


@pytest.mark.parametrize("active", [None, 1])
def test_null_head_and_same_revision_replacement_races_publish_once(trial, active):
    t = trial
    if active is not None:
        assert activate(t, passed(t)).status_code == 200
        stage(t)
    receipt = passed(t)
    before = snapshot(t)
    events = io(t)
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: activate(t, receipt, active=active), range(2)))
    assert sorted(r.status_code for r in responses) == [200, 409]
    assert (
        len(snapshot(t)["federation_activations"]) == len(before["federation_activations"]) + 1
        and io(t) == events
    )


def test_ten_active_capacity_is_checked_under_tenant_guard(trial):
    t = trial
    receipt = passed(t)
    # Explicit capacity fixtures only; none is claimed as product activated.
    with scoped_db(t) as db:
        row = db.execute(
            "SELECT connection,profile,credential_location FROM aep.identity_providers WHERE tenant_id=%s AND identity_provider_id=%s",
            (t.p.tenant, t.p.provider),
        ).fetchone()
        for n in range(9):
            value = copy.deepcopy(row[0])
            value["identity_provider_id"] = "capacity-" + str(n)
            value["redirect_uri"] = t.p.origin + "/auth/callback/" + value["identity_provider_id"]
            db.execute(
                "INSERT INTO aep.identity_providers(tenant_id,identity_provider_id,state,revision,connection,profile,credential_location) VALUES(%s,%s,'active',1,%s,%s,%s)",
                (
                    t.p.tenant,
                    value["identity_provider_id"],
                    Jsonb(value),
                    Jsonb(row[1]),
                    Jsonb(row[2]),
                ),
            )
    before = snapshot(t)
    events = io(t)
    assert activate(t, receipt).status_code == 409 and snapshot(t) == before and io(t) == events


def test_consumption_is_scoped_immutable_and_once_only(trial):
    t = trial
    assert activate(t, passed(t)).status_code == 200
    with t.p.database.connect(runtime=True) as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (t.p.other_tenant,))
        assert db.execute("SELECT test_id FROM aep.federation_activations").fetchall() == []
    for statement in [
        "UPDATE aep.federation_activations SET target_digest=target_digest",
        "DELETE FROM aep.federation_activations",
    ]:
        with pytest.raises(InsufficientPrivilege), t.p.database.connect(runtime=True) as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (t.p.tenant,))
            db.execute(statement)
    with pytest.raises(UniqueViolation), t.p.database.connect(runtime=True) as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (t.p.tenant,))
        db.execute(
            "INSERT INTO aep.federation_activations SELECT * FROM aep.federation_activations"
        )
    assert t.p.database.observe(
        "SELECT relrowsecurity,relforcerowsecurity FROM pg_class WHERE oid='aep.federation_activations'::regclass"
    ) == [(True, True)]


def short_proof(t, seconds=2):
    expiry = datetime.now(UTC) + timedelta(seconds=seconds)
    with scoped_db(t) as db:
        db.execute(
            "UPDATE aep.sessions SET authentication_metadata=jsonb_set(authentication_metadata,'{sensitive_authentication_proof,expires_at}',%s) WHERE tenant_id=%s AND session_hash=%s",
            (Jsonb(expiry.isoformat()), t.p.tenant, digest(t.client.cookies.get(COOKIE))),
        )
    return expiry


def test_original_deadlines_expiring_during_provider_lock_wait_deny_publication(trial):
    t = trial
    expiry = short_proof(t)
    receipt = passed(t)
    before = snapshot(t)
    events = io(t)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with scoped_db(t) as blocker:
            blocker.execute(
                "SELECT identity_provider_id FROM aep.identity_providers WHERE tenant_id=%s AND identity_provider_id=%s FOR UPDATE",
                (t.p.tenant, t.identity),
            )
            pending = pool.submit(activate, t, receipt)
            try:
                limit = time.monotonic() + 2
                while not t.p.database.observe(
                    "SELECT count(*) FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid))",
                    (blocker.info.backend_pid,),
                )[0][0]:
                    assert not pending.done() and time.monotonic() < limit
                    time.sleep(0.01)
                assert datetime.now(UTC) < expiry
                t.node.user_properties.append(
                    (
                        "expiry_boundary",
                        json.dumps({"phase": "provider_lock_wait", "entered_before_expiry": True}),
                    )
                )
                time.sleep(max(0, (expiry - datetime.now(UTC)).total_seconds()) + 0.05)
            finally:
                blocker.rollback()
        assert pending.result(timeout=5).status_code in (403, 409)
    assert snapshot(t) == before and io(t) == events


@pytest.mark.parametrize("fault", ["outbox-failure", "deadline-after-write"])
def test_atomic_rollback_preserves_head_sessions_and_consumption(trial, fault):
    t = trial
    expiry = None
    if fault == "deadline-after-write":
        expiry = short_proof(t)
    receipt = passed(t)
    before = snapshot(t)
    events = io(t)
    marker = int(digest(t.identity)[:8], 16) & 0x7FFFFFFF
    body = (
        "RAISE EXCEPTION 'fixture outbox refusal';"
        if fault == "outbox-failure"
        else f"PERFORM pg_advisory_xact_lock(21001234,{marker}); PERFORM pg_sleep(2.2);"
    )
    with scoped_db(t) as db:
        db.execute(
            "CREATE FUNCTION aep.activation_trial_fault() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF NEW.record->>'operation'='activate_federation' THEN "
            + body
            + " END IF; RETURN NEW; END $$"
        )
        db.execute(
            "CREATE TRIGGER activation_trial_fault BEFORE INSERT ON aep.federation_outbox FOR EACH ROW EXECUTE FUNCTION aep.activation_trial_fault()"
        )
    try:
        if fault == "outbox-failure":
            assert activate(t, receipt).status_code == 500
        else:
            # The marker belongs only to this declared delay fault. Its presence
            # proves that publication writes reached the outbox boundary before
            # expiry; a slow start/callback is a fixture failure, never proof.
            with ThreadPoolExecutor(max_workers=1) as pool:
                pending = pool.submit(activate, t, receipt)
                limit = time.monotonic() + 2
                while not t.p.database.observe(
                    "SELECT count(*) FROM pg_locks WHERE locktype='advisory' "
                    "AND database=(SELECT oid FROM pg_database WHERE datname=current_database()) "
                    "AND classid=21001234 AND objid=%s AND objsubid=2 AND granted",
                    (marker,),
                )[0][0]:
                    assert not pending.done() and time.monotonic() < limit
                    time.sleep(0.01)
                assert datetime.now(UTC) < expiry
                t.node.user_properties.append(
                    (
                        "expiry_boundary",
                        json.dumps(
                            {
                                "phase": "outbox_after_publication_writes",
                                "entered_before_expiry": True,
                            }
                        ),
                    )
                )
                assert pending.result(timeout=5).status_code == 409
    finally:
        with scoped_db(t) as db:
            db.execute("DROP TRIGGER activation_trial_fault ON aep.federation_outbox")
            db.execute("DROP FUNCTION aep.activation_trial_fault()")
    assert snapshot(t) == before and io(t) == events
