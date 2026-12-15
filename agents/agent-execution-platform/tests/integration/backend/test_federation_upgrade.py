"""Local issuer and PostgreSQL evidence across the registered grant change.

The predecessor exercises the full command path. Current-catalogue trials
separately test retained receipts, denial and login. No fixture grants are
added to the runtime role.
"""

from concurrent.futures import ThreadPoolExecutor

import pytest
from tests.fixtures.grant_predecessor import advance_to_current
from tests.integration.backend import test_connection_upgrade as upgrade
from tests.integration.backend import test_federation_activation as activation
from tests.integration.backend import test_federation_disablement as retirement
from tests.integration.backend import test_federation_drafts as drafts
from tests.integration.backend import test_federation_testing as federation

pytestmark = pytest.mark.local_network
database = upgrade.database
trial = federation.trial


def test_exact_activation_replay_and_new_login_after_upgrade(trial):
    t = trial
    receipt = activation.passed(t)
    headers = t.p.headers(t.p.session)
    before = retirement.all_state(t)
    events = activation.io(t)
    published = activation.activate(t, receipt, headers=headers)
    assert published.status_code == 200
    value = published.json()
    assert value["active_revision"] == 1 and value["test_receipt_id"] == receipt
    assert value["state"] == "active" and value["first_activated_at"]
    assert activation.io(t) == events
    after = retirement.all_state(t)
    for table in (
        "federation_activations",
        "federation_audit",
        "federation_outbox",
        "idempotency_requests",
    ):
        assert len(after[table]) == len(before[table]) + 1
    assert after["federation_credentials"] == before["federation_credentials"]
    assert after["federation_tests"] == before["federation_tests"]
    with activation.browser(t) as browser:
        assert activation.login(t, browser)[0].status_code == 303
        assert browser.get("/v1/session").json()["identity_provider_id"] == t.identity
    original = retirement.all_state(t)
    events = activation.io(t)
    advance_to_current(t.p.database, 66)
    replay = activation.activate(t, receipt, headers=headers)
    assert replay.status_code == 200 and replay.json() == value
    for header in ("location", "idempotency-key-expires-at"):
        assert replay.headers[header] == published.headers[header]
    changed = activation.activate(t, receipt, headers=headers, expected_revision=2)
    assert changed.status_code == 409
    assert t.client.get(t.path).json() == value
    assert retirement.all_state(t) == original and activation.io(t) == events
    with activation.browser(t) as browser:
        assert activation.login(t, browser)[0].status_code == 303
        assert browser.get("/v1/session").json()["identity_provider_id"] == t.identity


def test_disabled_provider_survives_upgrade_without_login_or_reactivation(trial):
    t = trial
    original = activation.activate(t, activation.passed(t))
    assert original.status_code == 200
    headers = t.p.headers(t.p.session)
    with activation.browser(t) as old, activation.browser(t) as pending:
        assert activation.login(t, old)[0].status_code == 303
        _, query = activation.login(t, pending, defer=True)
        disabled = retirement.disable(t, headers=headers)
        assert disabled.status_code == 200
        record = disabled.json()
        assert record["state"] == "disabled" and record["revision"] == 2
        for key in ("first_activated_at", "issuer", "client_id", "active_revision"):
            assert record[key] == original.json()[key]
        assert old.get("/v1/session").status_code == 401
        before = retirement.all_state(t)
        events = activation.io(t)
        advance_to_current(t.p.database, 66)
        assert old.get("/v1/session").status_code == 401
        assert pending.get("/auth/callback/" + t.identity, params=query).status_code == 400
        replay = retirement.disable(t, headers=headers)
        assert replay.status_code == 200 and replay.json() == record
        assert t.client.get(t.path).json() == record
        assert t.client.get("/v1/session").status_code == 200
        assert retirement.all_state(t) == before and activation.io(t) == events


def test_receipt_guard_refuses_new_work_without_retiring_the_provider(trial):
    t = trial
    active = activation.activate(t, activation.passed(t))
    assert active.status_code == 200
    with activation.browser(t) as target:
        assert activation.login(t, target)[0].status_code == 303
        advance_to_current(t.p.database, 66)
        before = retirement.all_state(t)
        io = activation.io(t)
        # Independent tenant mutations use fresh identities and must roll back
        # if the mandatory transport receipt cannot be written.
        for operation in ("reserve", "revise", "disable"):
            if operation == "reserve":
                response = drafts.post(t.p, drafts.reservation(t.p))
            elif operation == "revise":
                response = drafts.post(
                    t.p,
                    {
                        "display_name": "Candidate revision",
                        "expected_revision": 1,
                        "client_id": t.record["client_id"],
                        "provider_profile_id": t.record["provider_profile_id"],
                    },
                    identity=t.identity,
                )
            else:
                response = retirement.disable(t)
            assert response.status_code == 503
            assert response.json()["code"] == "dependency_unavailable"
            assert {"location", "idempotency-key-expires-at"}.isdisjoint(response.headers)
            assert retirement.all_state(t) == before and activation.io(t) == io
            assert target.get("/v1/session").status_code == 200
            assert t.client.get(t.path).json() == active.json()


def test_retired_client_locked_across_revision_and_upgrade(trial):
    t = trial
    active = activation.activate(t, activation.passed(t))
    assert active.status_code == 200
    disabled = retirement.disable(t)
    assert disabled.status_code == 200
    original = active.json()
    value = {
        "display_name": "Retained identity",
        "expected_revision": disabled.json()["revision"],
        "client_id": original["client_id"],
        "provider_profile_id": original["provider_profile_id"],
    }
    headers = t.p.headers(t.p.session)
    revised = drafts.post(t.p, value, identity=t.identity, headers=headers)
    assert revised.status_code == 200
    current = revised.json()
    assert current["state"] == "draft" and current["test_receipt_id"] is None
    assert current["first_activated_at"] == original["first_activated_at"]
    assert current["active_revision"] == original["active_revision"]
    assert current["credential"]["status"] == "absent"
    advance_to_current(t.p.database, 66)
    before = retirement.all_state(t)
    io = activation.io(t)
    replay = drafts.post(t.p, value, identity=t.identity, headers=headers)
    assert replay.status_code == 200 and replay.json() == current
    for other in (None, "another-client"):
        denied = drafts.post(
            t.p,
            value | {"expected_revision": current["revision"], "client_id": other},
            identity=t.identity,
        )
        assert denied.status_code == 422
    assert t.client.get(t.path).json() == current
    assert retirement.all_state(t) == before and activation.io(t) == io


def test_concurrent_activation_remains_single_after_upgrade(trial):
    t = trial
    receipt = activation.passed(t)
    headers = [t.p.headers(t.p.session) for _ in range(2)]
    assert headers[0]["Idempotency-Key"] != headers[1]["Idempotency-Key"]
    io = activation.io(t)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda h: activation.activate(t, receipt, headers=h), headers))
    assert sorted(r.status_code for r in results) == [200, 409]
    original = retirement.all_state(t)
    assert len(original["federation_activations"]) == 1
    advance_to_current(t.p.database, 66)
    for request, prior in zip(headers, results, strict=True):
        replay = activation.activate(t, receipt, headers=request)
        assert replay.status_code == prior.status_code
        if prior.status_code == 200:
            assert replay.json() == prior.json()
    assert retirement.all_state(t) == original and activation.io(t) == io


def test_reconciliation_of_staged_old_generation_conflicts_even_on_original_key(trial):
    t = trial
    location = t.path + "/credentials/1/reconcile"
    command = {"expected_revision": 1}
    headers = t.p.headers(t.p.session)
    events = activation.io(t)
    original = t.client.post(location, json=command, headers=headers)
    assert original.status_code == 200 and original.json()["status"] == "staged"
    active = t.client.post(location, json=command, headers=headers)
    assert active.status_code == 200 and active.json() == original.json()
    for key in ("location", "idempotency-key-expires-at"):
        assert active.headers[key] == original.headers[key]
    assert activation.io(t) == events
    changed = drafts.post(
        t.p,
        {
            "display_name": "Revised candidate",
            "expected_revision": 1,
            "client_id": t.record["client_id"],
            "provider_profile_id": t.record["provider_profile_id"],
        },
        identity=t.identity,
    )
    assert changed.status_code == 200
    assert changed.json()["revision"] == 2 and changed.json()["credential"]["status"] == "absent"
    advance_to_current(t.p.database, 66)
    before = retirement.all_state(t)
    events = activation.io(t)
    # IDENTITY-FEDERATION checks the current revision even on this
    # metadata-only command. A previously staged old generation conflicts.
    for revision in (1, 2):
        for current_headers in (headers, t.p.headers(t.p.session)):
            denied = t.client.post(
                location, json={"expected_revision": revision}, headers=current_headers
            )
            assert denied.status_code == 409
            assert {"location", "idempotency-key-expires-at"}.isdisjoint(denied.headers)
    assert t.client.get(t.path).json() == changed.json()
    assert retirement.all_state(t) == before and activation.io(t) == events


def test_stale_test_cannot_publish_newer_credential_or_replace_last_login(trial):
    t = trial
    original = activation.passed(t)
    published = activation.activate(t, original)
    assert published.status_code == 200
    value = published.json()
    assert value["credential"]["credential_generation"] == 1
    stale = activation.passed(t)
    assert activation.stage(t) == 2
    before = retirement.all_state(t)
    io = activation.io(t)
    assert activation.activate(t, stale, active=1).status_code == 409
    assert retirement.all_state(t) == before and activation.io(t) == io
    candidate = activation.passed(t)
    before = retirement.all_state(t)
    io = activation.io(t)
    assert activation.activate(t, candidate, active=None).status_code == 409
    assert retirement.all_state(t) == before and activation.io(t) == io
    published = activation.activate(t, candidate, active=1)
    assert published.status_code == 200
    current = published.json()
    assert current["credential"]["credential_generation"] == 2
    assert current["first_activated_at"] == value["first_activated_at"]
    assert activation.io(t) == io
    advance_to_current(t.p.database, 66)
    before = retirement.all_state(t)
    assert len(before["federation_activations"]) == 2
    assert activation.activate(t, stale, active=1).status_code == 409
    assert t.client.get(t.path).json() == current
    assert retirement.all_state(t) == before and activation.io(t) == io
    with activation.browser(t) as browser:
        assert activation.login(t, browser)[0].status_code == 303
        assert browser.get("/v1/session").json()["identity_provider_id"] == t.identity


def test_concurrent_retirement_preserves_last_administrator_after_upgrade(trial):
    t = trial
    assert activation.activate(t, activation.passed(t)).status_code == 200
    administrator = activation.current_provider(t)
    targets = [t, administrator]
    headers = [t.p.headers(t.p.session) for _ in targets]
    with activation.browser(t) as other:
        assert activation.login(t, other)[0].status_code == 303
        events = activation.io(t)
        with ThreadPoolExecutor(max_workers=2) as pool:
            pending = [
                pool.submit(retirement.disable, provider, headers=h)
                for provider, h in zip(targets, headers, strict=True)
            ]
            retired, refused = [future.result(timeout=10) for future in pending]
        assert retired.status_code == 200 and refused.status_code == 409
        assert other.get("/v1/session").status_code == 401
        assert activation.io(t) == events
        assert t.p.database.observe(
            "SELECT identity_provider_id FROM aep.identity_providers WHERE tenant_id=%s AND state='active'",
            (t.p.tenant,),
        ) == [(administrator.identity,)]
        before = retirement.all_state(t)
        assert len(before["federation_disablements"]) == 1
        advance_to_current(t.p.database, 66)
        assert retirement.disable(t, headers=headers[0]).json() == retired.json()
        assert retirement.disable(administrator, headers=headers[1]).status_code == 409
        assert other.get("/v1/session").status_code == 401
        assert retirement.all_state(t) == before and activation.io(t) == events
        with activation.browser(t) as fresh:
            assert activation.login(administrator, fresh)[0].status_code == 303
            active = fresh.get("/v1/session").json()
            assert active["identity_provider_id"] == administrator.identity
            assert "tenant.federation.manage" in active["governance_permissions"]


def test_historical_activation_requires_current_administrator_and_proof(trial):
    t = trial
    receipt = activation.passed(t)
    headers = t.p.headers(t.p.session)
    activated = activation.activate(t, receipt, headers=headers)
    assert activated.status_code == 200
    advance_to_current(t.p.database, 66)
    # Obtain a real ordinary session, then repeat the command as the same
    # principal with the original key. No privileged proof is copied over.
    assert t.p.login()[0].status_code == 303
    t.p.session = t.client.get("/v1/session").json()
    replay = t.p.headers(t.p.session, headers["Idempotency-Key"])
    before = retirement.all_state(t)
    events = activation.io(t)
    denied = activation.activate(t, receipt, headers=replay)
    assert denied.status_code == 403
    assert {"location", "idempotency-key-expires-at"}.isdisjoint(denied.headers)
    assert retirement.all_state(t) == before and activation.io(t) == events
    assert (
        t.p.login(browser=activation.SensitiveBrowser(t.client), callback_browser=t.client)[
            0
        ].status_code
        == 303
    )
    t.p.session = t.client.get("/v1/session").json()
    replay = t.p.headers(t.p.session, headers["Idempotency-Key"])
    before = retirement.all_state(t)
    events = activation.io(t)
    admitted = activation.activate(t, receipt, headers=replay)
    assert admitted.status_code == 200 and admitted.json() == activated.json()
    assert retirement.all_state(t) == before and activation.io(t) == events
