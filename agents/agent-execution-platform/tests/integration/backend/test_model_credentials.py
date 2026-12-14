"""Actual model staging HTTP/PostgreSQL with controlled streamed Secret responses."""

import asyncio
import base64
import json
import secrets
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from psycopg.errors import RaiseException
from tests.integration.backend.test_credential_connections import ObservedDatabase
from tests.integration.backend.test_model_connection_drafts import grant, revoke
from tests.integration.backend.test_model_connection_drafts import protocol as protocol
from tests.integration.backend.test_model_connection_drafts import settings as model_settings
from tests.integration.migration_support import migration_function, migration_module
from tests.unit.test_model_credential_custody import RawBody
from tests.unit.test_model_credential_policy import startup

from ai_support import api
from ai_support.domain import COOKIE
from ai_support.model_connections import credentials
from ai_support.model_connections.credentials import ModelCredentialCommands
from ai_support.security import digest

pytestmark = pytest.mark.local_network


@pytest.fixture(scope="module")
def database():
    with ObservedDatabase() as value:
        yield value


class SecretTransport:
    def __init__(self):
        self.calls, self.objects = [], {}
        self.lose_response = False
        self.discard = False
        self.refuse = False
        self.observer = None

    async def handle(self, request):
        self.calls.append((request.method, request.url.path))
        if self.observer is not None:
            await asyncio.to_thread(self.observer)
        if request.method == "POST":
            if self.refuse:
                return httpx.Response(403)
            obj = json.loads(request.content)
            path = request.url.path + "/" + obj["metadata"]["name"]
            if path in self.objects:
                return httpx.Response(409)
            obj["metadata"]["uid"] = secrets.token_hex(16)
            if not self.discard:
                self.objects[path] = obj
            if self.lose_response or self.discard:
                raise httpx.ReadTimeout("Synthetic lost response")
            return httpx.Response(201, stream=RawBody(obj))
        obj = self.objects.get(request.url.path)
        return httpx.Response(200, stream=RawBody(obj)) if obj else httpx.Response(404)


@pytest.fixture
def trial(protocol, monkeypatch):
    transport = SecretTransport()
    constructor = api.KubernetesCredentialResolver
    monkeypatch.setattr(
        api,
        "KubernetesCredentialResolver",
        lambda config: constructor(config, transport=httpx.MockTransport(transport.handle)),
    )
    settings = json.loads((protocol.directory / "server.json").read_text())["settings"]
    settings["session_secret"] = base64.b64decode(settings["session_secret"])
    deployment, approvals = startup(protocol.tenant, origin=protocol.origin)
    settings.update(deployment_profile=deployment, model_credential_approvals=approvals)
    with TestClient(
        api.create_app(settings, cancel_event=threading.Event()),
        base_url=protocol.origin,
        follow_redirects=False,
    ) as client:
        client.cookies.update(protocol.client.cookies)
        value = model_settings()
        value.update(environment_id="environment", provider_profile_id="provider")
        created = client.post(
            protocol.base, json={"settings": value}, headers=protocol.headers(protocol.session)
        )
        assert created.status_code == 201
        yield SimpleNamespace(
            protocol=protocol,
            client=client,
            transport=transport,
            record=created.json(),
            path=created.headers["location"],
            settings=settings,
        )


def submission(trial):
    return {
        "expected_revision": trial.record["revision"],
        "candidate_digest": trial.record["candidate_digest"],
        "expected_credential_generation": trial.record["credential_generation"],
        "secret_value": secrets.token_urlsafe(32),
    }


def stage(trial, value=None, headers=None):
    return trial.client.post(
        trial.path + "/credentials",
        json=value if value is not None else submission(trial),
        headers=headers or trial.protocol.headers(trial.protocol.session),
    )


def reconcile(trial, target, value=None, headers=None):
    command = value or {
        "expected_revision": trial.record["revision"],
        "candidate_digest": trial.record["candidate_digest"],
    }
    return trial.client.post(
        target + "/reconcile",
        json=command,
        headers=headers or trial.protocol.headers(trial.protocol.session),
    )


def rows(trial):
    return trial.protocol.database.observe(
        "SELECT generation,status,custody_held,release_reason,secret_location,context,terminal_receipt FROM aep.model_credentials WHERE tenant_id=%s ORDER BY generation",
        (trial.protocol.tenant,),
    )


def unread_body():
    raise AssertionError("Secret request body must not be consumed")
    yield b""


def test_one_immutable_stage_preserves_connection_and_retains_slot(trial):
    before = trial.client.get(trial.path).json()
    value, headers = submission(trial), trial.protocol.headers(trial.protocol.session)
    result = stage(trial, value, headers)
    assert result.status_code == 202
    assert result.json()["kind"] == "credentials" and result.json()["state"] == "succeeded"
    assert trial.client.get(trial.path).json() == before
    assert [method for method, _ in trial.transport.calls] == ["POST"]
    row = rows(trial)[0]
    assert row[:4] == (1, "staged", True, None)
    assert row[4]["data_keys"] == {"api_key": "api_key"}
    assert row[6] == result.json()
    observed = trial.client.get(result.headers["location"])
    assert observed.json() == result.json() and len(trial.transport.calls) == 1
    for url in (trial.path + "/credentials",):
        blocked = trial.client.post(
            url, content=unread_body(), headers={**headers, "content-type": "application/json"}
        )
        assert (
            blocked.status_code == 409 and blocked.headers["location"] == result.headers["location"]
        )
        blocked = trial.client.post(
            url,
            content=unread_body(),
            headers={
                **trial.protocol.headers(trial.protocol.session),
                "content-type": "application/json",
            },
        )
        assert blocked.status_code == 409
    lookup = trial.client.get(trial.path + "/credentials/operations/" + headers["Idempotency-Key"])
    assert lookup.status_code == 200 and lookup.json() == result.json()
    if value["secret_value"] in json.dumps(rows(trial)) + result.text:
        pytest.fail("Credential appeared in metadata")
    assert len(trial.transport.calls) == 1


def test_credential_permission_independent_from_model_management(trial):
    revoke(trial.protocol, "tenant-model-administrator")
    assert trial.client.get(trial.path).status_code == 403
    result = stage(trial)
    assert result.status_code == 202 and result.json()["state"] == "succeeded"
    assert trial.client.get(result.headers["location"]).status_code == 200
    revoke(trial.protocol, "tenant-credential-administrator")
    assert trial.client.get(result.headers["location"]).status_code == 403


@pytest.mark.parametrize("case", ["permission", "csrf", "origin", "identity", "retry"])
def test_authentication_and_headers_precede_secret_body_and_io(trial, case):
    headers = trial.protocol.headers(trial.protocol.session)
    headers["content-type"] = "application/json"
    if case == "permission":
        revoke(trial.protocol, "tenant-credential-administrator")
    elif case == "csrf":
        headers["X-CSRF-Token"] = "wrong"
    elif case == "origin":
        headers["Origin"] = "https://other.example.invalid"
    elif case == "identity":
        headers["X-AEP-Contract-Identity"] = "0" * 64
    elif case == "retry":
        headers["Idempotency-Key"] = "x" * 15 + "."
    response = trial.client.post(
        trial.path + "/credentials", content=unread_body(), headers=headers
    )
    assert (
        response.status_code
        == {"permission": 403, "csrf": 403, "origin": 403, "identity": 409, "retry": 400}[case]
    )
    assert rows(trial) == [] and trial.transport.calls == []


@pytest.mark.parametrize(
    "field,value",
    [
        ("expected_revision", True),
        ("expected_revision", 1.0),
        ("expected_revision", 2**53),
        ("expected_credential_generation", 1.0),
        ("expected_credential_generation", True),
        ("expected_credential_generation", 0),
    ],
)
def test_exact_cas_numbers_are_rejected_before_effects(trial, field, value):
    body = submission(trial)
    body[field] = value
    assert stage(trial, body).status_code == (400 if value == 2**53 else 422)
    assert not rows(trial) and not trial.transport.calls


def test_lost_response_key_recovery_and_reconcile_never_resend(trial):
    trial.transport.lose_response = True
    headers = trial.protocol.headers(trial.protocol.session)
    response = stage(trial, headers=headers)
    assert response.status_code == 202 and response.json()["state"] == "reconciliation_required"
    assert trial.client.get(response.headers["location"]).json() == response.json()
    assert len(trial.transport.calls) == 1
    lookup = trial.client.get(trial.path + "/credentials/operations/" + headers["Idempotency-Key"])
    assert lookup.headers["location"] == response.headers["location"]
    resolved = reconcile(trial, lookup.headers["location"])
    assert resolved.status_code == 200 and resolved.json()["state"] == "succeeded"
    assert [method for method, _ in trial.transport.calls] == ["POST", "GET"]
    assert stage(trial).status_code == 409
    assert rows(trial)[0][2] is True


def test_missing_observation_is_not_absence_or_permission_to_replay(trial):
    trial.transport.discard = True
    first = stage(trial)
    assert first.json()["state"] == "reconciliation_required"
    for _ in range(2):
        result = reconcile(trial, first.headers["location"])
        assert result.status_code == 200 and result.json()["state"] == "reconciliation_required"
    assert stage(trial).status_code == 409
    assert [m for m, _ in trial.transport.calls] == ["POST", "GET", "GET"]
    assert rows(trial)[0][2] is True


def test_definitive_rejection_releases_slot_but_terminal_receipt_stays(trial):
    trial.transport.refuse = True
    first = stage(trial)
    assert first.status_code == 202 and first.json()["state"] == "failed"
    assert rows(trial)[0][:4] == (1, "failed", False, "no_create")
    trial.transport.refuse = False
    second = stage(trial)
    assert second.status_code == 202 and second.json()["state"] == "succeeded"
    assert trial.client.get(first.headers["location"]).json() == first.json()
    assert [r[:4] for r in rows(trial)] == [
        (1, "failed", False, "no_create"),
        (2, "staged", True, None),
    ]


def test_concurrent_submissions_have_one_slot_and_one_post(trial):
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: stage(trial), range(2)))
    assert sorted(response.status_code for response in results) == [202, 409]
    assert len(rows(trial)) == 1
    assert [method for method, _ in trial.transport.calls] == ["POST"]


def test_predispatch_reconcile_fences_delayed_sender(trial, monkeypatch):
    original = ModelCredentialCommands.dispatch
    monkeypatch.setattr(ModelCredentialCommands, "dispatch", lambda *args: None)
    first = stage(trial)
    assert first.json()["state"] == "failed" and rows(trial)[0][:4] == (
        1,
        "failed",
        False,
        "no_send",
    )
    assert trial.transport.calls == []
    monkeypatch.setattr(ModelCredentialCommands, "dispatch", original)
    assert stage(trial).json()["state"] == "succeeded"


def test_candidate_change_after_unknown_custody_retains_slot(trial):
    trial.transport.lose_response = True
    first = stage(trial)
    edited = trial.client.post(
        trial.path + "/revisions",
        json={
            "expected_revision": 1,
            "settings": {**trial.record["settings"], "name": "New intent"},
        },
        headers=trial.protocol.headers(trial.protocol.session),
    )
    assert edited.status_code == 200
    current = edited.json()
    result = reconcile(
        trial,
        first.headers["location"],
        {"expected_revision": current["revision"], "candidate_digest": current["candidate_digest"]},
    )
    assert result.status_code == 200 and result.json()["state"] == "failed"
    assert rows(trial)[0][2] is True and len(trial.transport.calls) == 1
    assert stage(trial).status_code == 409
    assert trial.client.get(trial.path).json() == current


def test_custody_io_has_no_open_application_transaction(trial):
    seen = []
    trial.transport.observer = lambda: seen.append(
        trial.protocol.database.observe(
            "SELECT count(*) FROM pg_stat_activity WHERE datname='application_db' AND state='idle in transaction'"
        )
    )
    assert stage(trial).status_code == 202
    assert seen == [[(0,)]]


def test_terminal_journal_update_is_rejected_by_database(trial):
    stage(trial)
    with pytest.raises(RaiseException), trial.protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (trial.protocol.tenant,))
        db.execute(
            "UPDATE aep.model_credentials SET status='uncertain' WHERE tenant_id=%s",
            (trial.protocol.tenant,),
        )


@pytest.mark.parametrize("fence", ["original_session", "eligibility"])
def test_original_fence_expires_during_actual_reconcile_advisory_wait(
    trial, monkeypatch, fence, request
):
    """Real session expiry; controlled eligibility clock; actual advisory wait."""
    original_hash = digest(trial.client.cookies.get(COOKIE))
    with trial.protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (trial.protocol.tenant,))
        # Declared setup only: the original session has a finite real deadline
        # before staging captures it. Never mutate its expiry during reconciliation.
        original_expiry = db.execute(
            "UPDATE aep.sessions SET expires_at=clock_timestamp()+%s "
            "WHERE session_hash=%s RETURNING expires_at",
            (timedelta(seconds=20 if fence == "original_session" else 120), original_hash),
        ).fetchone()[0]
        # M49's current idle deadline must remain within the declared absolute
        # fixture expiry. Both predecessor fields are set before staging starts.
        db.execute(
            "UPDATE aep.session_activity SET idle_expires_at=least(idle_expires_at,%s) "
            "WHERE tenant_id=%s AND session_hash=%s",
            (original_expiry, trial.protocol.tenant, original_hash),
        )
    trial.transport.lose_response = True
    first = stage(trial)
    assert first.json()["state"] == "reconciliation_required"
    # A product login creates a second current session for the original actor.
    trial.protocol.client.cookies.clear()
    assert trial.protocol.login()[0].status_code == 303
    trial.client.cookies.clear()
    trial.client.cookies.update(trial.protocol.client.cookies)
    trial.protocol.session = trial.client.get("/v1/session").json()
    assert digest(trial.client.cookies.get(COOKIE)) != original_hash
    clock = [datetime.now(UTC)]

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock[0]

    if fence == "eligibility":
        monkeypatch.setattr(credentials, "datetime", Clock)
    headers = trial.protocol.headers(trial.protocol.session)
    target = first.headers["location"] + "/reconcile"
    scope = (
        trial.protocol.tenant,
        trial.protocol.session["principal_id"],
        "reconcile_tenant_model_connection_operation",
        target,
        headers["Idempotency-Key"],
    )
    # This lock is independent of the application transaction and has no product mutations.
    with ThreadPoolExecutor(max_workers=1) as pool:
        with trial.protocol.database.connect() as guard:
            guard.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (json.dumps(scope),)
            )
            result = pool.submit(reconcile, trial, first.headers["location"], headers=headers)
            deadline = time.monotonic() + 5
            while not trial.protocol.database.observe(
                "SELECT count(*) FROM pg_locks WHERE locktype='advisory' AND NOT granted"
            )[0][0]:
                assert time.monotonic() < deadline and not result.done()
                time.sleep(0.01)
            if fence == "original_session":
                observed = guard.execute("SELECT clock_timestamp()").fetchone()[0]
                assert observed < original_expiry and not result.done()
                request.node.user_properties.append(
                    ("original_session_wait_entered_before_expiry", True)
                )
                deadline = time.monotonic() + 25
                while observed < original_expiry:
                    assert time.monotonic() < deadline and not result.done()
                    time.sleep(0.05)
                    observed = guard.execute("SELECT clock_timestamp()").fetchone()[0]
                request.node.user_properties.append(
                    ("original_session_expired_before_release", True)
                )
            else:
                clock[0] += timedelta(hours=25)
        response = result.result(timeout=5)
    assert response.status_code == 200
    assert response.json()["state"] == "failed"
    assert rows(trial)[0][1:4] == ("failed", True, None)
    assert [method for method, _ in trial.transport.calls] == ["POST", "GET"]


def test_atomic_admission_rolls_back_when_outbox_insert_fails(trial):
    with trial.protocol.database.connect() as db:
        db.execute(
            "CREATE FUNCTION aep.reject_model_outbox() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'fixture outbox failure'; END $$"
        )
        db.execute(
            "CREATE TRIGGER reject_model_outbox BEFORE INSERT ON aep.model_credential_outbox FOR EACH ROW EXECUTE FUNCTION aep.reject_model_outbox()"
        )
    try:
        assert stage(trial).status_code == 500
        assert rows(trial) == [] and trial.transport.calls == []
        for table in ("model_credential_audit", "model_credential_outbox"):
            assert trial.protocol.database.observe(
                "SELECT count(*) FROM aep." + table + " WHERE tenant_id=%s",
                (trial.protocol.tenant,),
            ) == [(0,)]
    finally:
        with trial.protocol.database.connect() as db:
            db.execute("DROP TRIGGER reject_model_outbox ON aep.model_credential_outbox")
            db.execute("DROP FUNCTION aep.reject_model_outbox()")
    assert stage(trial).json()["state"] == "succeeded"


def test_actual_delayed_sender_loses_dispatch_after_predispatch_reconcile(trial, monkeypatch):
    from threading import Event

    prepared, release = Event(), Event()
    original = ModelCredentialCommands.dispatch

    def delayed(*args):
        prepared.set()
        assert release.wait(5)
        return original(*args)

    monkeypatch.setattr(ModelCredentialCommands, "dispatch", delayed)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(stage, trial)
        try:
            assert prepared.wait(5)
            operation_id = trial.protocol.database.observe(
                "SELECT operation_id FROM aep.model_credentials WHERE tenant_id=%s",
                (trial.protocol.tenant,),
            )[0][0]
            target = trial.protocol.base + "/operations/" + operation_id
            recovered = reconcile(trial, target)
            assert recovered.status_code == 200 and recovered.json()["state"] == "failed"
            assert rows(trial)[0][1:4] == ("failed", False, "no_send")
            assert trial.transport.calls == []
        finally:
            release.set()
        assert pending.result(timeout=5).json()["state"] == "failed"
    assert trial.transport.calls == []
    monkeypatch.setattr(ModelCredentialCommands, "dispatch", original)
    assert stage(trial).json()["state"] == "succeeded"


def test_permission_revocation_during_io_retains_unknown_custody(trial):
    trial.transport.observer = lambda: revoke(trial.protocol, "tenant-credential-administrator")
    result = stage(trial)
    assert result.status_code == 403
    assert rows(trial)[0][1:4] == ("uncertain", True, None)
    assert [method for method, _ in trial.transport.calls] == ["POST"]
    denied = trial.client.post(
        trial.path + "/credentials",
        content=unread_body(),
        headers={
            **trial.protocol.headers(trial.protocol.session),
            "content-type": "application/json",
        },
    )
    assert denied.status_code == 403
    assert len(trial.transport.calls) == 1


def test_project_staging_isolated_from_tenant_and_other_project(trial):
    projects = []
    for _ in range(2):
        response = trial.client.post(
            f"/v1/tenants/{trial.protocol.tenant}/projects",
            json={"display_name": "Credential scope"},
            headers=trial.protocol.headers(trial.protocol.session),
        )
        assert response.status_code == 202
        project = response.json()["application_project_id"]
        projects.append(project)
        grant(trial.protocol, "model-administrator", project)
        grant(trial.protocol, "credential-administrator", project)
    project, other = projects
    deployment, approvals = startup(trial.protocol.tenant, project, trial.protocol.origin)
    settings = {
        **trial.settings,
        "deployment_profile": deployment,
        "model_credential_approvals": approvals,
    }
    with TestClient(
        api.create_app(settings, cancel_event=threading.Event()),
        base_url=trial.protocol.origin,
        follow_redirects=False,
    ) as client:
        client.cookies.update(trial.client.cookies)
        session = client.get("/v1/session", params={"application_project_id": project}).json()
        base = f"/v1/tenants/{trial.protocol.tenant}/projects/{project}/model-connections"
        created = client.post(
            base,
            json={"settings": trial.record["settings"]},
            headers=trial.protocol.headers(session),
        )
        assert created.status_code == 201
        project_trial = SimpleNamespace(
            protocol=trial.protocol,
            client=client,
            record=created.json(),
            path=created.headers["location"],
        )
        headers = trial.protocol.headers(session)
        result = stage(project_trial, headers=headers)
        assert result.status_code == 202 and result.json()["state"] == "succeeded"
        lookup = client.get(
            created.headers["location"] + "/credentials/operations/" + headers["Idempotency-Key"]
        )
        assert lookup.status_code == 200 and lookup.json() == result.json()
        assert lookup.headers["location"] == result.headers["location"]
        recovered = reconcile(project_trial, result.headers["location"])
        assert recovered.status_code == 200 and recovered.json() == result.json()
        op = result.json()["operation_id"]
        assert client.get(trial.protocol.base + "/operations/" + op).status_code == 404
        assert client.get(base.replace(project, other) + "/operations/" + op).status_code == 404
        with trial.protocol.database.connect(runtime=True) as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (trial.protocol.tenant,))
            assert db.execute("SELECT count(*) FROM aep.model_credentials").fetchone() == (0,)
            db.execute("SELECT set_config('aep.project_id',%s,true)", (other,))
            assert db.execute("SELECT count(*) FROM aep.model_credentials").fetchone() == (0,)
            db.execute("SELECT set_config('aep.project_id',%s,true)", (project,))
            assert db.execute("SELECT count(*) FROM aep.model_credentials").fetchone() == (1,)
            db.execute("SELECT set_config('aep.tenant_id','other-tenant',true)")
            assert db.execute("SELECT count(*) FROM aep.model_credentials").fetchone() == (0,)
        assert client.get(created.headers["location"]).json() == created.json()
    assert [method for method, _ in trial.transport.calls] == ["POST"]


def test_missing_approval_rejects_before_secret_body(trial):
    with TestClient(
        api.create_app(
            {**trial.settings, "model_credential_approvals": None}, cancel_event=threading.Event()
        ),
        base_url=trial.protocol.origin,
    ) as client:
        client.cookies.update(trial.client.cookies)
        response = client.post(
            trial.path + "/credentials",
            content=unread_body(),
            headers={
                **trial.protocol.headers(trial.protocol.session),
                "content-type": "application/json",
            },
        )
        assert response.status_code == 503
        assert rows(trial) == [] and trial.transport.calls == []


def test_another_current_credential_manager_cannot_read_or_reconcile(trial):
    headers = trial.protocol.headers(trial.protocol.session)
    first = stage(trial, headers=headers)
    manager, subject = secrets.token_hex(16), secrets.token_hex(16)
    with trial.protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (trial.protocol.tenant,))
        db.execute(
            "INSERT INTO aep.principals SELECT tenant_id,%s,identity_provider_id,issuer,%s,email,display_name,'active',1 FROM aep.principals WHERE tenant_id=%s AND principal_id=%s",
            (manager, subject, trial.protocol.tenant, trial.protocol.person),
        )
        db.execute(
            "INSERT INTO aep.group_memberships VALUES (%s,%s,%s,1)",
            (trial.protocol.tenant, trial.protocol.group, manager),
        )
    assert trial.protocol.login(claims={"sub": subject})[0].status_code == 303
    trial.client.cookies.update(trial.protocol.client.cookies)
    trial.protocol.session = trial.client.get("/v1/session").json()
    assert trial.protocol.session["principal_id"] == manager
    assert trial.client.get(first.headers["location"]).status_code == 404
    assert (
        trial.client.get(
            trial.path + "/credentials/operations/" + headers["Idempotency-Key"]
        ).status_code
        == 404
    )
    assert reconcile(trial, first.headers["location"]).status_code == 404
    blocked = trial.client.post(
        trial.path + "/credentials",
        content=unread_body(),
        headers={
            **trial.protocol.headers(trial.protocol.session),
            "content-type": "application/json",
        },
    )
    assert blocked.status_code == 409 and blocked.headers["location"] == first.headers["location"]
    assert [method for method, _ in trial.transport.calls] == ["POST"]


def test_changed_authority_epoch_cannot_finalize_original_attempt(trial):
    trial.transport.lose_response = True
    first = stage(trial)
    with trial.protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (trial.protocol.tenant,))
        db.execute(
            "UPDATE aep.tenants SET authorization_revision=authorization_revision+1 WHERE tenant_id=%s",
            (trial.protocol.tenant,),
        )
    response = reconcile(trial, first.headers["location"])
    assert response.status_code == 200 and response.json()["state"] == "failed"
    assert rows(trial)[0][1:4] == ("failed", True, None)
    assert [method for method, _ in trial.transport.calls] == ["POST"]


@pytest.mark.parametrize("changed", ["approval", "custody"])
def test_changed_startup_binding_cannot_finalize_original_attempt(trial, changed):
    import copy

    trial.transport.lose_response = True
    first = stage(trial)
    settings = copy.deepcopy(trial.settings)
    if changed == "approval":
        settings["model_credential_approvals"]["approvals"][0]["authentication_profile"][
            "qualification_evidence_ref"
        ] = "different-evidence"
    else:
        settings["kubernetes_runtime"]["namespace"] = "different-custody"
    with TestClient(
        api.create_app(settings, cancel_event=threading.Event()), base_url=trial.protocol.origin
    ) as client:
        client.cookies.update(trial.client.cookies)
        response = client.post(
            first.headers["location"] + "/reconcile",
            json={"expected_revision": 1, "candidate_digest": trial.record["candidate_digest"]},
            headers=trial.protocol.headers(trial.protocol.session),
        )
        assert response.status_code == 200 and response.json()["state"] == "failed"
    assert rows(trial)[0][1:4] == ("failed", True, None)
    assert len(trial.transport.calls) == 1


def test_mismatched_material_is_not_staged_or_replayed(trial):
    trial.transport.lose_response = True
    first = stage(trial)
    obj = next(iter(trial.transport.objects.values()))
    obj["data"]["api_key"] = base64.b64encode(secrets.token_urlsafe(32).encode()).decode()
    response = reconcile(trial, first.headers["location"])
    assert response.status_code == 200 and response.json()["state"] == "failed"
    assert rows(trial)[0][1:4] == ("failed", True, None)
    assert stage(trial).status_code == 409
    assert [method for method, _ in trial.transport.calls] == ["POST", "GET"]


def test_expiry_after_new_stage_write_rolls_back_success(trial, monkeypatch):
    trial.transport.lose_response = True
    first = stage(trial)
    clock = [datetime.now(UTC)]

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock[0]

    monkeypatch.setattr(credentials, "datetime", Clock)
    original = ModelCredentialCommands.audit

    def after_write(self, db, session, operation, action, outcome):
        original(self, db, session, operation, action, outcome)
        if operation["status"] == "staged":
            clock[0] += timedelta(hours=25)

    monkeypatch.setattr(ModelCredentialCommands, "audit", after_write)
    result = reconcile(trial, first.headers["location"])
    assert result.status_code == 409
    assert rows(trial)[0][1:4] == ("uncertain", True, None)
    assert rows(trial)[0][6] is None
    assert [method for method, _ in trial.transport.calls] == ["POST", "GET"]


def test_migration14_requires13_and_replays_without_rewriting(monkeypatch):
    from psycopg import sql

    migrate14 = migration_function("migrate_model_credentials")
    migrate15 = migration_function("migrate_deployment_identity")
    migrate31 = migration_function("migrate_configuration_evidence")
    migrate32 = migration_function("migrate_case_messages")
    migrate33 = migration_function("migrate_case_message_application")
    migrate34 = migration_function("migrate_configuration_publication")
    migrate35 = migration_function("migrate_model_qualifications")
    migrate36 = migration_function("migrate_model_gateway")
    migrate37 = migration_function("migrate_user_sessions")
    migrate38 = migration_function("migrate_federation_disablement")
    migrate39 = migration_function("migrate_custom_roles")
    migrate40 = migration_function("migrate_model_disablement")
    migrate41 = migration_function("migrate_native_profile_disablement")
    migrate42 = migration_function("migrate_connection_disconnection")
    migrate43 = migration_function("migrate_model_connection_disablement")
    migrate44 = migration_function("migrate_workspace_lifecycle")
    migrate45 = migration_function("migrate_case_cancellation")
    monkeypatch.setattr(
        migration_module("migrate_model_credentials"), "migrate_model_credentials", lambda *_: None
    )
    monkeypatch.setattr(
        migration_module("migrate_deployment_identity"),
        "migrate_deployment_identity",
        lambda *_: None,
    )
    monkeypatch.setattr(
        migration_module("migrate_configuration_evidence"),
        "migrate_configuration_evidence",
        lambda *_: None,
    )
    monkeypatch.setattr(
        migration_module("migrate_case_messages"), "migrate_case_messages", lambda *_: None
    )
    monkeypatch.setattr(
        migration_module("migrate_case_message_application"),
        "migrate_case_message_application",
        lambda *_: None,
    )
    monkeypatch.setattr(
        migration_module("migrate_configuration_publication"),
        "migrate_configuration_publication",
        lambda *_: None,
    )
    monkeypatch.setattr(
        migration_module("migrate_model_qualifications"),
        "migrate_model_qualifications",
        lambda *_: None,
    )
    monkeypatch.setattr(
        migration_module("migrate_model_gateway"), "migrate_model_gateway", lambda *_: None
    )
    monkeypatch.setattr(
        migration_module("migrate_user_sessions"), "migrate_user_sessions", lambda *_: None
    )
    monkeypatch.setattr(
        migration_module("migrate_federation_disablement"),
        "migrate_federation_disablement",
        lambda *_: None,
    )
    monkeypatch.setattr(
        migration_module("migrate_custom_roles"), "migrate_custom_roles", lambda *_: None
    )
    monkeypatch.setattr(
        migration_module("migrate_model_disablement"), "migrate_model_disablement", lambda *_: None
    )
    monkeypatch.setattr(
        migration_module("migrate_native_profile_disablement"),
        "migrate_native_profile_disablement",
        lambda *_: None,
    )
    monkeypatch.setattr(
        migration_module("migrate_connection_disconnection"),
        "migrate_connection_disconnection",
        lambda *_: None,
    )
    monkeypatch.setattr(
        migration_module("migrate_model_connection_disablement"),
        "migrate_model_connection_disablement",
        lambda *_: None,
    )
    monkeypatch.setattr(
        migration_module("migrate_workspace_lifecycle"),
        "migrate_workspace_lifecycle",
        lambda *_: None,
    )
    monkeypatch.setattr(
        migration_module("migrate_case_cancellation"), "migrate_case_cancellation", lambda *_: None
    )
    # This historical M14 fixture does not bootstrap later dependent owners.
    for name in (
        "migrate_extension_uploads",
        "migrate_resource_reservations",
        "migrate_retained_workspace_lifecycle",
        "migrate_session_activity",
        "migrate_agent_tool_setup",
        "migrate_task_graphs",
        "migrate_model_catalog_checks",
        "migrate_original_database",
    ):
        monkeypatch.setattr(migration_module(name), name, lambda *_: None)
    with ObservedDatabase() as database:
        monkeypatch.setattr(
            migration_module("migrate_model_credentials"), "migrate_model_credentials", migrate14
        )
        monkeypatch.setattr(
            migration_module("migrate_deployment_identity"),
            "migrate_deployment_identity",
            migrate15,
        )
        monkeypatch.setattr(
            migration_module("migrate_configuration_evidence"),
            "migrate_configuration_evidence",
            migrate31,
        )
        monkeypatch.setattr(
            migration_module("migrate_case_messages"), "migrate_case_messages", migrate32
        )
        monkeypatch.setattr(
            migration_module("migrate_case_message_application"),
            "migrate_case_message_application",
            migrate33,
        )
        monkeypatch.setattr(
            migration_module("migrate_configuration_publication"),
            "migrate_configuration_publication",
            migrate34,
        )
        monkeypatch.setattr(
            migration_module("migrate_model_qualifications"),
            "migrate_model_qualifications",
            migrate35,
        )
        monkeypatch.setattr(
            migration_module("migrate_model_gateway"), "migrate_model_gateway", migrate36
        )
        monkeypatch.setattr(
            migration_module("migrate_user_sessions"), "migrate_user_sessions", migrate37
        )
        monkeypatch.setattr(
            migration_module("migrate_federation_disablement"),
            "migrate_federation_disablement",
            migrate38,
        )
        monkeypatch.setattr(
            migration_module("migrate_custom_roles"), "migrate_custom_roles", migrate39
        )
        monkeypatch.setattr(
            migration_module("migrate_model_disablement"), "migrate_model_disablement", migrate40
        )
        monkeypatch.setattr(
            migration_module("migrate_native_profile_disablement"),
            "migrate_native_profile_disablement",
            migrate41,
        )
        monkeypatch.setattr(
            migration_module("migrate_connection_disconnection"),
            "migrate_connection_disconnection",
            migrate42,
        )
        monkeypatch.setattr(
            migration_module("migrate_model_connection_disablement"),
            "migrate_model_connection_disablement",
            migrate43,
        )
        monkeypatch.setattr(
            migration_module("migrate_workspace_lifecycle"),
            "migrate_workspace_lifecycle",
            migrate44,
        )
        monkeypatch.setattr(
            migration_module("migrate_case_cancellation"), "migrate_case_cancellation", migrate45
        )
        binding = database.bindings["application"]
        ledger = sql.Identifier("aep", binding["migration_ledger"].split(".")[-1])
        runtime = binding["runtime_role"]
        assert database.observe("SELECT to_regclass('aep.model_credentials')") == [(None,)]
        with pytest.raises(ValueError, match="migration 13"), database.connect() as db:
            db.execute(sql.SQL("DELETE FROM {} WHERE version=13").format(ledger))
            migrate14(db, ledger, runtime)
        with database.connect() as db:
            assert db.execute(
                sql.SQL("SELECT version FROM {} WHERE version=13").format(ledger)
            ).fetchone() == (13,)
            migrate14(db, ledger, runtime)
            before = db.execute(
                "SELECT oid FROM pg_class WHERE relnamespace='aep'::regnamespace AND relname='model_credentials'"
            ).fetchone()
            migrate14(db, ledger, runtime)
            assert (
                db.execute(
                    "SELECT oid FROM pg_class WHERE relnamespace='aep'::regnamespace AND relname='model_credentials'"
                ).fetchone()
                == before
            )
            assert db.execute(
                sql.SQL("SELECT count(*) FROM {} WHERE version=14").format(ledger)
            ).fetchone() == (1,)
            assert db.execute(
                "SELECT count(*) FROM pg_class WHERE relnamespace='aep'::regnamespace AND relname IN ('model_credentials','model_credential_audit','model_credential_outbox') AND relrowsecurity AND relforcerowsecurity"
            ).fetchone() == (3,)
            assert db.execute(
                "SELECT has_table_privilege(%s,'aep.model_credentials','DELETE'),has_table_privilege(%s,'aep.model_credential_audit','UPDATE'),has_table_privilege(%s,'aep.model_credential_outbox','UPDATE')",
                (runtime, runtime, runtime),
            ).fetchone() == (False, False, False)
