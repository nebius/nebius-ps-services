"""Native product disablement after actual test/activation, with independent SQL."""

import copy
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from psycopg.errors import InsufficientPrivilege
from tests.integration.backend.test_federation_activation import (
    activate,
    browser,
    current_provider,
    io,
    login,
    passed,
    snapshot,
    stage,
)
from tests.integration.backend.test_federation_testing import callback, issue, scoped_db, start
from tests.integration.backend.test_federation_testing import database as database
from tests.integration.backend.test_federation_testing import trial as trial

pytestmark = pytest.mark.local_network


def disable(t, *, revision=None, headers=None):
    response = t.client.post(
        t.path + "/disable",
        json={"expected_revision": t.record["revision"] if revision is None else revision},
        headers=headers or t.p.headers(t.p.session),
    )
    diagnostic = t.p.directory / "disable-diagnostic.json"
    if response.status_code >= 500 and diagnostic.exists():
        t.node.user_properties.append(("disable_diagnostic", diagnostic.read_text()))
    return response


def test_actual_disable_revokes_target_preserves_actor_and_exposes_disabled_head(trial):
    t = trial
    activated = activate(t, passed(t))
    assert activated.status_code == 200
    with browser(t) as target:
        assert login(t, target)[0].status_code == 303
        assert target.get("/v1/session").status_code == 200
        result = disable(t)
        assert result.status_code == 200
        value = result.json()
        assert value["state"] == "disabled" and value["revision"] == 2
        assert value["first_activated_at"] == activated.json()["first_activated_at"]
        assert value["active_revision"] == 1
        assert target.get("/v1/session").status_code == 401
        assert t.client.get("/v1/session").status_code == 200
        assert t.client.get(t.path).json() == value
        rows = t.p.database.observe(
            "SELECT revoked,authentication_metadata->'sensitive_authentication_proof' "
            "FROM aep.sessions WHERE tenant_id=%s AND identity_provider_id=%s",
            (t.p.tenant, t.identity),
        )
        assert rows and all(revoked and proof is None for revoked, proof in rows)


def all_state(t):
    result = snapshot(t)
    for table in (
        "federation_disablements",
        "oidc_transactions",
        "federation_revisions",
        "tenants",
    ):
        result[table] = t.p.database.observe(
            f"SELECT row_to_json(t) FROM aep.{table} t WHERE tenant_id=%s ORDER BY row_to_json(t)::text",
            (t.p.tenant,),
        )
    return result


@pytest.mark.parametrize("revision", [True, 1.0, "1", -1, 9007199254740991])
def test_revision_requires_exact_bounded_integer_before_effects(trial, revision):
    before = all_state(trial)
    assert disable(trial, revision=revision).status_code == 422
    assert all_state(trial) == before


def test_complete_never_activated_candidate_and_stale_revision(trial):
    t = trial
    before = all_state(t)
    assert disable(t, revision=0).status_code == 409
    assert all_state(t) == before
    response = disable(t)
    assert response.status_code == 200
    assert response.json()["first_activated_at"] is None
    assert response.json()["active_revision"] is None
    assert t.client.get(t.path).json() == response.json()
    t.record = response.json()
    stage(t)
    assert activate(t, passed(t)).status_code == 200


def test_replay_after_new_activation_preserves_new_sessions_and_runtime(trial):
    t = trial
    receipt = passed(t)
    assert activate(t, receipt).status_code == 200
    headers = t.p.headers(t.p.session)
    before_io = io(t)
    first = disable(t, headers=headers)
    assert first.status_code == 200 and io(t) == before_io
    after = all_state(t)
    assert disable(t, headers=headers).json() == first.json()
    assert all_state(t) == after
    assert disable(t, revision=2).status_code == 409
    assert activate(t, receipt, active=1).status_code == 409
    t.record = first.json()
    stage(t)
    second = activate(t, passed(t), active=1)
    assert second.status_code == 200
    assert second.json()["first_activated_at"] == first.json()["first_activated_at"]
    with browser(t) as fresh:
        assert login(t, fresh)[0].status_code == 303
        before = all_state(t)
        replay = disable(t, revision=1, headers=headers)
        assert replay.status_code == 200 and replay.json() == first.json()
        assert all_state(t) == before
        assert fresh.get("/v1/session").status_code == 200
        assert t.client.get(t.path).json() == second.json()


def test_pending_login_and_test_callbacks_cannot_complete_after_disablement(trial):
    t = trial
    assert activate(t, passed(t)).status_code == 200
    with browser(t) as pending:
        _, query = login(t, pending, defer=True)
        tested = start(t)
        assert tested.status_code == 200
        test_query = issue(t, tested)
        assert disable(t).status_code == 200
        before = all_state(t)
        assert pending.get("/auth/callback/" + t.identity, params=query).status_code == 400
        assert callback(t, test_query).status_code == 400
        assert all_state(t) == before
        assert (
            pending.get(
                "/auth/login", params={"tenant": t.p.slug, "connection_id": t.identity}
            ).status_code
            >= 400
        )


def test_current_actor_provider_is_not_an_alternate_administrator_path(trial):
    t = current_provider(trial)
    before = all_state(t)
    assert disable(t).status_code == 409
    assert all_state(t) == before


def test_ordinary_current_administrator_session_suffices_without_sensitive_proof(trial):
    t = trial
    assert activate(t, passed(t)).status_code == 200
    assert t.p.login()[0].status_code == 303
    t.p.session = t.client.get("/v1/session").json()
    assert disable(t).status_code == 200


def test_removed_current_authority_cannot_replay(trial):
    t = trial
    headers = t.p.headers(t.p.session)
    assert disable(t, headers=headers).status_code == 200
    with scoped_db(t) as db:
        db.execute(
            "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND assignment_id='test-admin'",
            (t.p.tenant,),
        )
    before = all_state(t)
    assert disable(t, headers=headers).status_code == 403
    assert all_state(t) == before


def test_incomplete_reservation_and_unowned_target_refused(trial):
    t = trial
    value = {
        key: t.record[key]
        for key in (
            "display_name",
            "entra_directory_id",
            "issuer",
            "provider_kind",
            "provider_profile_id",
        )
    }
    value["client_id"] = None
    created = t.client.post(t.p.base, json=value, headers=t.p.headers(t.p.session))
    assert created.status_code == 200
    t.record = created.json()
    t.identity = t.record["identity_provider_id"]
    t.path = t.p.base + "/" + t.identity
    before = all_state(t)
    assert disable(t).status_code == 409
    t.identity = "unowned-provider"
    t.path = t.p.base + "/" + t.identity
    assert disable(t).status_code == 404
    assert all_state(t) == before


def test_newer_candidate_disabled_preserving_publication_identity_lock(trial):
    t = trial
    active = activate(t, passed(t))
    assert active.status_code == 200
    value = {key: t.record[key] for key in ("client_id", "provider_profile_id")}
    value.update(display_name="Revised label", expected_revision=1)
    revised = t.client.post(t.path + "/draft", json=value, headers=t.p.headers(t.p.session))
    assert revised.status_code == 200
    t.record = revised.json()
    assert t.record["revision"] == 2 and t.record["active_revision"] == 1
    assert disable(t, revision=1).status_code == 409
    result = disable(t)
    assert result.status_code == 200 and result.json()["revision"] == 3
    assert result.json()["display_name"] == "Revised label"
    value.update(expected_revision=3, client_id="changed-client")
    assert (
        t.client.post(t.path + "/draft", json=value, headers=t.p.headers(t.p.session)).status_code
        == 422
    )
    assert t.client.get(t.path).json() == result.json()
    value.update(client_id=t.record["client_id"])
    revised = t.client.post(t.path + "/draft", json=value, headers=t.p.headers(t.p.session))
    assert revised.status_code == 200 and revised.json()["state"] == "draft"
    assert t.client.get(t.path).json() == revised.json()


@pytest.mark.parametrize(
    "table", ["federation_audit", "federation_outbox", "federation_disablements"]
)
def test_failed_delivery_rolls_back_all_effects(trial, table):
    t = trial
    assert activate(t, passed(t)).status_code == 200
    with scoped_db(t) as db:
        db.execute(
            "CREATE FUNCTION aep.disable_trial_fault() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'declared disablement fault'; END $$"
        )
        db.execute(
            f"CREATE TRIGGER disable_trial_fault BEFORE INSERT ON aep.{table} FOR EACH ROW EXECUTE FUNCTION aep.disable_trial_fault()"
        )
    before = all_state(t)
    assert disable(t).status_code == 500
    assert all_state(t) == before
    with scoped_db(t) as db:
        db.execute(f"DROP TRIGGER disable_trial_fault ON aep.{table}")
        db.execute("DROP FUNCTION aep.disable_trial_fault()")
    assert disable(t).status_code == 200


def test_concurrent_mutual_retirement_preserves_one_actual_administrator_path(trial):
    t = trial
    assert activate(t, passed(t)).status_code == 200
    with browser(t) as other:
        assert login(t, other)[0].status_code == 303
        other_session = other.get("/v1/session").json()
        response = t.client.post(
            f"/v1/tenants/{t.p.tenant}/access/groups/{t.p.group}/members",
            json={"user_id": other_session["principal_id"], "member": True, "expected_revision": 0},
            headers=t.p.headers(t.p.session),
        )
        assert response.status_code == 200
        other_session = other.get("/v1/session").json()
        assert "tenant.federation.manage" in other_session["governance_permissions"]
        first_provider = current_provider(t)
        actor = copy.copy(t.p)
        actor.session = other_session
        competing = SimpleNamespace(
            p=actor,
            client=other,
            path=first_provider.path,
            record=first_provider.record,
            identity=first_provider.identity,
            node=t.node,
        )
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(disable, (t, competing)))
        assert sorted(r.status_code for r in results) == [200, 401]
        assert t.p.database.observe(
            "SELECT count(*) FROM aep.identity_providers WHERE tenant_id=%s AND state='active'",
            (t.p.tenant,),
        ) == [(1,)]
        assert sorted(client.get("/v1/session").status_code for client in (t.client, other)) == [
            200,
            401,
        ]


def test_denial_history_is_tenant_scoped_and_append_only(trial):
    t = trial
    assert disable(t).status_code == 200
    with t.p.database.connect(runtime=True) as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (t.p.tenant,))
        assert db.execute("SELECT count(*) FROM aep.federation_disablements").fetchone() == (1,)
        db.execute("SELECT set_config('aep.tenant_id','different-tenant',true)")
        assert db.execute("SELECT count(*) FROM aep.federation_disablements").fetchone() == (0,)
    for verb in (
        "UPDATE aep.federation_disablements SET revision=revision",
        "DELETE FROM aep.federation_disablements",
    ):
        with pytest.raises(InsufficientPrivilege), t.p.database.connect(runtime=True) as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (t.p.tenant,))
            db.execute(verb)


def test_real_session_expiry_during_provider_lock_wait_rolls_back(trial):
    t = trial
    # Install a short expiry before dispatch; only the real clock crosses it.
    with scoped_db(t) as db:
        db.execute(
            "UPDATE aep.sessions SET expires_at=clock_timestamp()+interval '3 seconds' "
            "WHERE tenant_id=%s AND principal_id=%s",
            (t.p.tenant, t.p.person),
        )
    before = all_state(t)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with t.p.database.connect(runtime=True) as blocker:
            blocker.execute("SELECT set_config('aep.tenant_id',%s,true)", (t.p.tenant,))
            blocker.execute(
                "SELECT identity_provider_id FROM aep.identity_providers "
                "WHERE tenant_id=%s AND identity_provider_id=%s FOR UPDATE",
                (t.p.tenant, t.identity),
            ).fetchone()
            pending = pool.submit(disable, t)
            try:
                deadline = time.monotonic() + 5
                while not t.p.database.observe(
                    "SELECT count(*) FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid))",
                    (blocker.info.backend_pid,),
                )[0][0]:
                    assert time.monotonic() < deadline, "Disablement did not reach provider lock"
                    time.sleep(0.01)
                while not t.p.database.observe(
                    "SELECT bool_and(expires_at<=clock_timestamp()) FROM aep.sessions "
                    "WHERE tenant_id=%s AND principal_id=%s",
                    (t.p.tenant, t.p.person),
                )[0][0]:
                    assert time.monotonic() < deadline
                    time.sleep(0.01)
            finally:
                blocker.rollback()
        assert pending.result(timeout=5).status_code == 401
    assert all_state(t) == before
