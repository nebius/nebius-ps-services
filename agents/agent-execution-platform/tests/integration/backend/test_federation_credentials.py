"""Actual ASGI HTTP and PostgreSQL with controlled Secret transport observations."""

import asyncio
import base64
import hashlib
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
from psycopg.errors import ForeignKeyViolation, InsufficientPrivilege, RaiseException
from tests.integration.backend.test_federation_drafts import database as database
from tests.integration.backend.test_federation_drafts import protocol as protocol
from tests.integration.backend.test_federation_drafts import reservation

from ai_support import api
from ai_support.federation_drafts.credentials import CredentialCommands

pytestmark = pytest.mark.local_network


class SecretTransport:
    def __init__(self):
        self.calls = []
        self.objects = {}
        self.lose_response = False
        self.refuse = False
        self.discard = False
        self.observer = None
        self.get_barrier = None

    async def handle(self, request):
        self.calls.append((request.method, request.url.path))
        if self.observer is not None:
            self.observer()
        if request.method == "GET" and self.get_barrier is not None:
            await asyncio.to_thread(self.get_barrier.wait, 10)
        if request.method == "POST":
            if self.refuse:
                return httpx.Response(403)
            document = json.loads(request.content)
            path = request.url.path + "/" + document["metadata"]["name"]
            if path in self.objects:
                return httpx.Response(409)
            document["metadata"]["uid"] = secrets.token_hex(16)
            if not self.discard:
                self.objects[path] = document
            if self.lose_response or self.discard:
                raise httpx.ReadTimeout("Synthetic lost response")
            return httpx.Response(201, json=document)
        document = self.objects.get(request.url.path)
        return httpx.Response(200, json=document) if document else httpx.Response(404)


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
    app = api.create_app(settings, cancel_event=threading.Event())
    with TestClient(app, base_url=protocol.origin, follow_redirects=False) as client:
        client.cookies.update(protocol.client.cookies)
        command = reservation(protocol)
        command["client_id"] = "completed-client"
        created = client.post(
            protocol.base, json=command, headers=protocol.headers(protocol.session)
        )
        assert created.status_code == 200
        record = created.json()
        yield SimpleNamespace(
            protocol=protocol,
            client=client,
            transport=transport,
            record=record,
            path=protocol.base + "/" + record["identity_provider_id"],
        )


def submission(trial):
    return {
        "expected_revision": trial.record["revision"],
        "method": "client_secret",
        "client_secret": secrets.token_urlsafe(32),
        "declared_expires_at": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
    }


def stage(trial, value=None, headers=None):
    return trial.client.post(
        trial.path + "/credentials",
        json=value if value is not None else submission(trial),
        headers=headers or trial.protocol.headers(trial.protocol.session),
    )


def rows(trial):
    return trial.protocol.database.observe(
        "SELECT generation,status,metadata,context,secret_mac,secret_location FROM aep.federation_credentials "
        "WHERE tenant_id=%s AND identity_provider_id=%s ORDER BY generation",
        (trial.protocol.tenant, trial.record["identity_provider_id"]),
    )


def reconcile(trial, location, revision=None, headers=None):
    return trial.client.post(
        location,
        json={"expected_revision": trial.record["revision"] if revision is None else revision},
        headers=headers or trial.protocol.headers(trial.protocol.session),
    )


def unread_body():
    raise AssertionError("Request body must not be consumed")
    yield b"unreachable"


def operation_path(trial, key):
    return trial.path + "/credentials/operations/" + key


def credential_effects(trial):
    return {
        table: trial.protocol.database.observe(
            f"SELECT row_to_json(t) FROM aep.{table} t WHERE tenant_id=%s",
            (trial.protocol.tenant,),
        )
        for table in (
            "federation_credentials",
            "identity_providers",
            "federation_audit",
            "federation_outbox",
            "idempotency_requests",
        )
    }


def test_operation_lookup_recovers_committed_staging_after_lost_response(trial):
    headers = trial.protocol.headers(trial.protocol.session)
    key = headers["Idempotency-Key"]

    class LostResponse(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            async with httpx.ASGITransport(app=trial.client.app) as transport:
                response = await transport.handle_async_request(request)
                await response.aread()
            assert response.status_code == 200
            raise httpx.ReadError("Synthetic response lost after product commit")

    async def upload():
        async with httpx.AsyncClient(
            transport=LostResponse(),
            base_url=trial.protocol.origin,
            cookies=trial.client.cookies,
        ) as client:
            with pytest.raises(httpx.ReadError, match="Synthetic response lost"):
                await client.post(
                    trial.path + "/credentials", json=submission(trial), headers=headers
                )

    asyncio.run(upload())
    assert rows(trial)[0][1] == "staged"
    detail = trial.client.get(trial.path)
    assert detail.json()["credential"]["status"] == "staged"
    assert "Location" not in detail.headers
    before, calls = credential_effects(trial), list(trial.transport.calls)
    result = trial.client.get(operation_path(trial, key))
    assert result.status_code == 200
    assert result.json() == detail.json()["credential"]
    assert result.headers["Location"] == trial.path + "/credentials/1/reconcile"
    assert result.headers["Cache-Control"] == "no-store"
    assert key not in result.text
    assert credential_effects(trial) == before
    assert trial.transport.calls == calls


def test_operation_lookup_never_substitutes_another_outstanding_generation(trial):
    first = trial.protocol.headers(trial.protocol.session)
    trial.transport.refuse = True
    failed = stage(trial, headers=first)
    assert failed.status_code == 200 and failed.json()["status"] == "absent"
    trial.transport.refuse = False
    trial.transport.lose_response = True
    second = trial.protocol.headers(trial.protocol.session)
    uncertain = stage(trial, headers=second)
    assert uncertain.status_code == 200 and uncertain.json()["status"] == "uncertain"
    before, calls = credential_effects(trial), list(trial.transport.calls)
    result = trial.client.get(operation_path(trial, first["Idempotency-Key"]))
    assert result.status_code == 200 and result.json() == failed.json()
    assert result.headers["Location"] == trial.path + "/credentials/1/reconcile"
    result = trial.client.get(operation_path(trial, second["Idempotency-Key"]))
    assert result.status_code == 200 and result.json() == uncertain.json()
    assert result.headers["Location"] == trial.path + "/credentials/2/reconcile"
    assert trial.client.get(operation_path(trial, secrets.token_hex(16))).status_code == 404
    assert credential_effects(trial) == before
    assert trial.transport.calls == calls


def test_operation_lookup_is_bound_to_current_principal_tenant_and_provider(trial):
    protocol = trial.protocol
    headers = protocol.headers(protocol.session)
    assert stage(trial, headers=headers).status_code == 200
    key = headers["Idempotency-Key"]
    manager, subject = secrets.token_hex(16), secrets.token_hex(16)
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute(
            "INSERT INTO aep.principals SELECT tenant_id,%s,identity_provider_id,issuer,%s,"
            "email,display_name,'active',1 FROM aep.principals WHERE tenant_id=%s AND principal_id=%s",
            (manager, subject, protocol.tenant, protocol.person),
        )
        db.execute(
            "INSERT INTO aep.group_memberships VALUES (%s,%s,%s,1)",
            (protocol.tenant, protocol.group, manager),
        )
    assert protocol.login(claims={"sub": subject})[0].status_code == 303
    assert protocol.client.get("/v1/session").json()["principal_id"] == manager
    trial.client.cookies.update(protocol.client.cookies)
    before, calls = credential_effects(trial), list(trial.transport.calls)
    path = operation_path(trial, key)
    assert trial.client.get(path).status_code == 404
    assert trial.client.get(path.replace(protocol.tenant, "foreign-tenant")).status_code == 404
    assert (
        trial.client.get(
            path.replace(trial.record["identity_provider_id"], protocol.provider)
        ).status_code
        == 404
    )
    assert credential_effects(trial) == before
    assert trial.transport.calls == calls


def test_operation_lookup_retains_terminal_identity_after_new_revision_and_login(trial):
    headers = trial.protocol.headers(trial.protocol.session)
    staged = stage(trial, headers=headers)
    assert staged.status_code == 200
    revised = trial.client.post(
        trial.path + "/draft",
        json={
            "display_name": "Later candidate",
            "client_id": trial.record["client_id"],
            "provider_profile_id": trial.record["provider_profile_id"],
            "expected_revision": 1,
        },
        headers=trial.protocol.headers(trial.protocol.session),
    )
    assert revised.status_code == 200 and revised.json()["credential"]["status"] == "absent"
    assert (
        trial.client.post(
            "/auth/logout", headers=trial.protocol.headers(trial.protocol.session)
        ).status_code
        == 303
    )
    assert trial.protocol.login()[0].status_code == 303
    trial.client.cookies.update(trial.protocol.client.cookies)
    before, calls = credential_effects(trial), list(trial.transport.calls)
    result = trial.client.get(operation_path(trial, headers["Idempotency-Key"]))
    assert result.status_code == 200 and result.json() == staged.json()
    assert result.headers["Location"] == trial.path + "/credentials/1/reconcile"
    assert trial.client.get(trial.path).json()["credential"]["credential_generation"] == 0
    assert credential_effects(trial) == before
    assert trial.transport.calls == calls


@pytest.mark.parametrize("key", ["a" * 15, "a" * 129, "a" * 16 + ".", "a" * 16 + "%0A"])
def test_operation_lookup_rejects_noncanonical_key_without_effect(trial, key):
    before = credential_effects(trial)
    assert trial.client.get(operation_path(trial, key)).status_code == 422
    assert credential_effects(trial) == before and trial.transport.calls == []


def test_operation_lookup_unknown_and_query_rejection_do_not_create_or_cancel(trial):
    before = credential_effects(trial)
    for key in ("a" * 16, "b" * 128):
        result = trial.client.get(operation_path(trial, key))
        assert result.status_code == 404 and "Location" not in result.headers
    assert trial.client.get(operation_path(trial, "c" * 16) + "?unexpected=1").status_code == 400
    assert credential_effects(trial) == before and trial.transport.calls == []


def test_operation_lookup_rechecks_current_permission(trial):
    headers = trial.protocol.headers(trial.protocol.session)
    assert stage(trial, headers=headers).status_code == 200
    with trial.protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (trial.protocol.tenant,))
        db.execute(
            "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND assignment_id='federation-admin'",
            (trial.protocol.tenant,),
        )
    before, calls = credential_effects(trial), list(trial.transport.calls)
    assert trial.client.get(operation_path(trial, headers["Idempotency-Key"])).status_code == 403
    assert credential_effects(trial) == before and trial.transport.calls == calls


def test_operation_lookup_expiry_after_authorization_lock_wait_is_denied(trial):
    from ai_support.domain import COOKIE
    from ai_support.security import digest

    headers = trial.protocol.headers(trial.protocol.session)
    assert stage(trial, headers=headers).status_code == 200
    with ThreadPoolExecutor(max_workers=1) as executor:
        with trial.protocol.database.connect() as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (trial.protocol.tenant,))
            db.execute(
                "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR UPDATE",
                (trial.protocol.tenant,),
            )
            db.execute(
                "UPDATE aep.sessions SET expires_at=clock_timestamp()+interval '1 second' "
                "WHERE tenant_id=%s AND session_hash=%s",
                (trial.protocol.tenant, digest(trial.client.cookies.get(COOKIE))),
            )
            pending = executor.submit(
                trial.client.get, operation_path(trial, headers["Idempotency-Key"])
            )
            deadline = time.monotonic() + 5
            while trial.protocol.database.observe(
                "SELECT count(*) FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid))",
                (db.info.backend_pid,),
            ) == [(0,)]:
                assert time.monotonic() < deadline, "Expected product authorization lock wait"
                time.sleep(0.01)
            time.sleep(1.2)
        before, calls = credential_effects(trial), list(trial.transport.calls)
        assert pending.result(timeout=10).status_code == 401
    assert credential_effects(trial) == before and trial.transport.calls == calls


def test_stage_persists_only_metadata_and_gets_never_access_custody(trial):
    value = submission(trial)
    before = trial.protocol.database.observe(
        "SELECT state,revision,connection,profile,credential_location FROM aep.identity_providers "
        "WHERE tenant_id=%s AND identity_provider_id=%s",
        (trial.protocol.tenant, trial.record["identity_provider_id"]),
    )
    response = stage(trial, value)
    assert response.status_code == 200
    assert response.json()["status"] == "staged"
    assert rows(trial)[0][1] == "staged"
    assert rows(trial)[0][5]["uid"]
    assert (
        trial.protocol.database.observe(
            "SELECT state,revision,connection,profile,credential_location FROM aep.identity_providers "
            "WHERE tenant_id=%s AND identity_provider_id=%s",
            (trial.protocol.tenant, trial.record["identity_provider_id"]),
        )
        == before
    )
    observed = list(trial.transport.calls)
    assert trial.client.get(trial.path).json()["credential"] == response.json()
    assert trial.client.get(trial.protocol.base).status_code == 200
    assert trial.transport.calls == observed
    safe = json.dumps(rows(trial), default=str)
    for table in ("federation_audit", "federation_outbox", "idempotency_requests"):
        safe += json.dumps(
            trial.protocol.database.observe(
                f"SELECT row_to_json(t) FROM aep.{table} t WHERE tenant_id=%s",
                (trial.protocol.tenant,),
            ),
            default=str,
        )
    if (
        value["client_secret"] in safe
        or hashlib.sha256(value["client_secret"].encode()).hexdigest() in safe
    ):
        pytest.fail("Credential material or reusable plain digest entered metadata storage")


@pytest.mark.parametrize(
    "change,status",
    [
        ({"expected_revision": 99}, 409),
        ({"client_secret": "x" * 4097}, 422),
        ({"declared_expires_at": "2000-01-01T00:00:00Z"}, 422),
        ({"expected_revision": True}, 422),
    ],
)
def test_invalid_ingress_has_no_journal_or_custody_effect(trial, change, status):
    assert stage(trial, {**submission(trial), **change}).status_code == status
    assert rows(trial) == [] and trial.transport.calls == []
    assert trial.client.get(trial.path).json()["credential"]["credential_generation"] == 0


@pytest.mark.parametrize(
    "header,value,status",
    [
        ("Origin", "https://wrong.example.invalid", 403),
        ("X-CSRF-Token", "wrong", 403),
        ("X-AEP-Contract-Identity", "0" * 64, 409),
    ],
)
def test_authentication_headers_precede_body_consumption(trial, header, value, status):
    headers = trial.protocol.headers(trial.protocol.session)
    headers.update({header: value, "Content-Type": "application/json"})
    result = trial.client.post(trial.path + "/credentials", content=unread_body(), headers=headers)
    assert result.status_code == status
    assert rows(trial) == [] and trial.transport.calls == []


def test_known_key_and_outstanding_generation_reject_before_body(trial):
    trial.transport.lose_response = True
    headers = trial.protocol.headers(trial.protocol.session)
    result = stage(trial, headers=headers)
    assert result.status_code == 200 and result.json()["status"] == "uncertain"
    location = trial.client.get(trial.path).headers["Location"]
    for retry in (headers, trial.protocol.headers(trial.protocol.session)):
        response = trial.client.post(
            trial.path + "/credentials",
            content=unread_body(),
            headers={**retry, "Content-Type": "application/json"},
        )
        assert response.status_code == 409 and response.headers["Location"] == location
    assert [method for method, _ in trial.transport.calls] == ["POST"]
    recovered = reconcile(trial, location)
    assert recovered.status_code == 200 and recovered.json()["status"] == "staged"
    assert [method for method, _ in trial.transport.calls] == ["POST", "GET"]


def test_missing_after_dispatch_never_recreates_and_failed_create_retains_metadata(trial):
    trial.transport.discard = True
    first = stage(trial)
    assert first.json()["status"] == "uncertain"
    location = trial.client.get(trial.path).headers["Location"]
    assert reconcile(trial, location).json()["status"] == "uncertain"
    assert reconcile(trial, location).json()["status"] == "uncertain"
    assert [method for method, _ in trial.transport.calls] == ["POST", "GET", "GET"]
    assert rows(trial)[0][1] == "uncertain"


def test_definitive_refusal_keeps_reserved_generation_and_expiry(trial):
    trial.transport.refuse = True
    first = stage(trial)
    assert first.status_code == 200
    assert first.json()["status"] == "absent" and first.json()["credential_generation"] == 1
    assert first.json()["expires_at_source"] == "administrator"
    assert rows(trial)[0][1] == "failed"
    assert trial.client.get(trial.path).json()["credential"] == first.json()


def test_concurrent_first_uploads_admit_one_generation(trial, monkeypatch):
    original = CredentialCommands.admit
    barrier = threading.Barrier(2)

    def blocked(self, *args):
        barrier.wait(timeout=10)
        return original(self, *args)

    monkeypatch.setattr(CredentialCommands, "admit", blocked)
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: stage(trial), range(2)))
    assert sorted(result.status_code for result in results) == [200, 409]
    assert len(rows(trial)) == 1
    assert [method for method, _ in trial.transport.calls] == ["POST"]


@pytest.mark.parametrize("action", ["reconcile", "edit"])
def test_reconcile_accepted_fences_delayed_sender(trial, monkeypatch, action):
    original = CredentialCommands.dispatch
    admitted, release = threading.Event(), threading.Event()

    def delayed(self, *args):
        admitted.set()
        assert release.wait(timeout=10)
        return original(self, *args)

    monkeypatch.setattr(CredentialCommands, "dispatch", delayed)
    with ThreadPoolExecutor(max_workers=1) as executor:
        pending = executor.submit(stage, trial)
        assert admitted.wait(timeout=10)
        try:
            location = trial.client.get(trial.path).headers["Location"]
            if action == "reconcile":
                result = reconcile(trial, location)
                assert result.status_code == 200 and result.json()["status"] == "absent"
            else:
                result = trial.client.post(
                    trial.path + "/draft",
                    json={
                        "display_name": "Advanced candidate",
                        "client_id": trial.record["client_id"],
                        "provider_profile_id": trial.record["provider_profile_id"],
                        "expected_revision": 1,
                    },
                    headers=trial.protocol.headers(trial.protocol.session),
                )
                assert result.status_code == 200
        finally:
            release.set()
        response = pending.result(timeout=10)
        assert response.status_code == (200 if action == "reconcile" else 409)
    assert trial.transport.calls == [] and rows(trial)[0][1] == "failed"
    for table in ("federation_audit", "federation_outbox"):
        assert trial.protocol.database.observe(
            f"SELECT count(*) FROM aep.{table} WHERE tenant_id=%s AND identity_provider_id=%s "
            "AND record->>'outcome'='failed'",
            (trial.protocol.tenant, trial.record["identity_provider_id"]),
        ) == [(1,)]


def test_old_candidate_discovery_reconciles_without_attachment(trial):
    trial.transport.lose_response = True
    assert stage(trial).json()["status"] == "uncertain"
    location = trial.client.get(trial.path).headers["Location"]
    edit = {
        "display_name": "New candidate",
        "client_id": trial.record["client_id"],
        "provider_profile_id": trial.record["provider_profile_id"],
        "expected_revision": 1,
    }
    changed = trial.client.post(
        trial.path + "/draft", json=edit, headers=trial.protocol.headers(trial.protocol.session)
    )
    assert changed.status_code == 200 and changed.json()["credential"]["status"] == "absent"
    detail = trial.client.get(trial.path)
    assert detail.headers["Location"] == location
    assert reconcile(trial, location, revision=1).status_code == 409
    recovered = reconcile(trial, location, revision=2)
    assert recovered.status_code == 200 and recovered.json()["status"] == "absent"
    assert rows(trial)[0][1] == "failed" and rows(trial)[0][5] is not None
    assert trial.client.get(trial.path).json()["credential"]["credential_generation"] == 0


def test_recovered_bytes_must_match_operation_hmac(trial):
    trial.transport.lose_response = True
    assert stage(trial).json()["status"] == "uncertain"
    location = trial.client.get(trial.path).headers["Location"]
    for document in trial.transport.objects.values():
        document["data"]["client_secret"] = base64.b64encode(
            secrets.token_bytes(16).hex().encode()
        ).decode()
    result = reconcile(trial, location)
    assert result.status_code == 200 and result.json()["status"] == "absent"
    assert rows(trial)[0][1] == "failed" and rows(trial)[0][5] is None


def test_partial_oversized_query_and_foreign_requests_create_no_binding(trial):
    headers = {**trial.protocol.headers(trial.protocol.session), "Content-Type": "application/json"}
    for content, status in ((b'{"method":', 400), (b" " * 65_537, 413)):
        result = trial.client.post(trial.path + "/credentials", content=content, headers=headers)
        assert result.status_code == status
    assert (
        trial.client.post(
            trial.path + "/credentials?unexpected=1", content=unread_body(), headers=headers
        ).status_code
        == 400
    )
    foreign = trial.path.replace(trial.protocol.tenant, "foreign-tenant")
    assert (
        trial.client.post(
            foreign + "/credentials", content=unread_body(), headers=headers
        ).status_code
        == 404
    )
    for generation in ("0", "-1", "1.0", "9223372036854775808"):
        assert (
            trial.client.post(
                trial.path + "/credentials/" + generation + "/reconcile",
                json={"expected_revision": 1},
                headers=headers,
            ).status_code
            == 422
        )
    assert rows(trial) == [] and trial.transport.calls == []


def test_active_login_credential_is_never_substituted_for_candidate(trial):
    trial.path = trial.protocol.base + "/" + trial.protocol.provider
    # The initial active projection is truthful only under these exact guards;
    # it does not manufacture a staged operation or activation consumption.
    assert trial.protocol.database.observe(
        "SELECT i.state='active' AND i.candidate_revision=i.revision "
        "AND i.revision=(i.connection->>'active_revision')::bigint "
        "AND i.candidate_credential_generation IS NULL "
        "AND r.record=i.connection AND r.profile=i.profile "
        "AND NOT EXISTS (SELECT 1 FROM aep.federation_activations a "
        "WHERE a.tenant_id=i.tenant_id AND a.identity_provider_id=i.identity_provider_id) "
        "FROM aep.identity_providers i JOIN aep.federation_revisions r "
        "ON r.tenant_id=i.tenant_id AND r.identity_provider_id=i.identity_provider_id "
        "AND r.revision=i.candidate_revision WHERE i.tenant_id=%s AND i.identity_provider_id=%s",
        (trial.protocol.tenant, trial.protocol.provider),
    ) == [(True,)]
    current = trial.client.get(trial.path)
    assert current.status_code == 200 and current.json()["state"] == "active"
    trial.record = current.json()
    runtime = trial.protocol.database.observe(
        "SELECT connection,credential_location FROM aep.identity_providers WHERE tenant_id=%s "
        "AND identity_provider_id=%s",
        (trial.protocol.tenant, trial.protocol.provider),
    )
    current_matches_initial_head = trial.record == runtime[0][0]
    assert current_matches_initial_head
    assert rows(trial) == []
    staged = stage(trial)
    assert staged.status_code == 200 and staged.json()["status"] == "staged"
    assert (
        staged.json()["credential_generation"]
        > runtime[0][0]["credential"]["credential_generation"]
    )
    generation = staged.json()["credential_generation"]
    candidate = trial.client.get(trial.path)
    assert candidate.status_code == 200 and candidate.json()["state"] == "draft"
    assert candidate.json()["credential"] == staged.json()
    edit = {
        "display_name": "Revised active connection",
        "client_id": trial.record["client_id"],
        "provider_profile_id": trial.record["provider_profile_id"],
        "expected_revision": trial.record["revision"],
    }
    changed = trial.client.post(
        trial.path + "/draft", json=edit, headers=trial.protocol.headers(trial.protocol.session)
    )
    assert changed.status_code == 200 and changed.json()["credential"]["status"] == "absent"
    location = trial.path + f"/credentials/{generation}/reconcile"
    assert reconcile(trial, location, revision=changed.json()["revision"]).status_code == 409
    assert (
        trial.protocol.database.observe(
            "SELECT connection,credential_location FROM aep.identity_providers WHERE tenant_id=%s "
            "AND identity_provider_id=%s",
            (trial.protocol.tenant, trial.protocol.provider),
        )
        == runtime
    )


def test_ambiguous_dispatch_commit_never_sends(trial, monkeypatch):
    original = CredentialCommands.dispatch

    def lost_acknowledgement(self, *args):
        original(self, *args)
        raise RuntimeError("Synthetic lost commit acknowledgement")

    monkeypatch.setattr(CredentialCommands, "dispatch", lost_acknowledgement)
    assert stage(trial).status_code == 500
    assert rows(trial)[0][1] == "uncertain" and trial.transport.calls == []
    location = trial.client.get(trial.path).headers["Location"]
    assert reconcile(trial, location).json()["status"] == "uncertain"
    assert [method for method, _ in trial.transport.calls] == ["GET"]


def test_later_login_cannot_rebase_original_revoked_session(trial):
    trial.transport.lose_response = True
    assert stage(trial).json()["status"] == "uncertain"
    location = trial.client.get(trial.path).headers["Location"]
    response = trial.client.post(
        "/auth/logout", headers=trial.protocol.headers(trial.protocol.session)
    )
    assert response.status_code == 303
    assert trial.protocol.login()[0].status_code == 303
    trial.protocol.session = trial.protocol.client.get("/v1/session").json()
    trial.client.cookies.update(trial.protocol.client.cookies)
    result = reconcile(trial, location)
    assert result.status_code == 200 and result.json()["status"] == "absent"
    assert rows(trial)[0][1] == "failed" and rows(trial)[0][5] is not None


def test_completed_staging_survives_original_session_logout(trial):
    result = stage(trial)
    assert result.json()["status"] == "staged"
    assert (
        trial.client.post(
            "/auth/logout", headers=trial.protocol.headers(trial.protocol.session)
        ).status_code
        == 303
    )
    assert trial.protocol.login()[0].status_code == 303
    trial.protocol.session = trial.protocol.client.get("/v1/session").json()
    trial.client.cookies.update(trial.protocol.client.cookies)
    assert trial.client.get(trial.path).json()["credential"] == result.json()
    location = trial.path + "/credentials/1/reconcile"
    assert reconcile(trial, location).json() == result.json()
    assert [method for method, _ in trial.transport.calls] == ["POST"]


def test_revocation_epoch_and_fresh_expiry_fence_recovered_custody(trial, monkeypatch):
    from ai_support.federation_drafts import credentials

    trial.transport.lose_response = True
    value = submission(trial)
    value["declared_expires_at"] = (datetime.now(UTC) + timedelta(seconds=30)).isoformat()
    assert stage(trial, value).json()["status"] == "uncertain"
    location = trial.client.get(trial.path).headers["Location"]

    class AfterExpiry(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) + timedelta(seconds=60)

    monkeypatch.setattr(credentials, "datetime", AfterExpiry)
    result = reconcile(trial, location)
    assert result.status_code == 200 and result.json()["status"] == "absent"
    assert rows(trial)[0][1] == "failed" and rows(trial)[0][5] is not None


def test_changed_authorization_epoch_cannot_finalize_original_attempt(trial):
    trial.transport.lose_response = True
    assert stage(trial).json()["status"] == "uncertain"
    location = trial.client.get(trial.path).headers["Location"]
    with trial.protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (trial.protocol.tenant,))
        db.execute(
            "UPDATE aep.tenants SET authorization_revision=authorization_revision+1 WHERE tenant_id=%s",
            (trial.protocol.tenant,),
        )
    result = reconcile(trial, location)
    assert result.status_code == 200 and result.json()["status"] == "absent"
    assert rows(trial)[0][1] == "failed"


@pytest.mark.parametrize("access_state", ["active", "suspended"])
def test_another_manager_cannot_rebase_changed_original_principal(trial, access_state):
    protocol = trial.protocol
    manager, subject = secrets.token_hex(16), secrets.token_hex(16)
    # Independent manager authority is fixture setup before credential admission.
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute(
            "INSERT INTO aep.principals SELECT tenant_id,%s,identity_provider_id,issuer,%s,"
            "email,display_name,'active',1 FROM aep.principals WHERE tenant_id=%s AND principal_id=%s",
            (manager, subject, protocol.tenant, protocol.person),
        )
        db.execute(
            "INSERT INTO aep.group_memberships VALUES (%s,%s,%s,1)",
            (protocol.tenant, protocol.group, manager),
        )
    assert protocol.login(claims={"sub": subject})[0].status_code == 303
    manager_session = protocol.client.get("/v1/session").json()
    assert manager_session["principal_id"] == manager
    trial.transport.lose_response = True
    assert stage(trial).json()["status"] == "uncertain"
    assert rows(trial)[0][3]["principal_id"] == protocol.person
    # Explicit revocation interleaving; reconciliation must preserve the original fence.
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute(
            "UPDATE aep.principals SET access_state=%s,authorization_revision=authorization_revision+1 "
            "WHERE tenant_id=%s AND principal_id=%s",
            (access_state, protocol.tenant, protocol.person),
        )
    trial.client.cookies.update(protocol.client.cookies)
    location = trial.client.get(trial.path).headers["Location"]
    result = reconcile(trial, location, headers=protocol.headers(manager_session))
    assert result.status_code == 200 and result.json()["status"] == "absent"
    journal = rows(trial)[0]
    assert journal[1] == "failed" and journal[5] is not None
    assert journal[3]["principal_id"] == protocol.person
    assert [method for method, _ in trial.transport.calls] == ["POST", "GET"]


def test_reconcile_receipt_is_metadata_only_and_replay_does_not_read_custody(trial):
    trial.transport.lose_response = True
    assert stage(trial).json()["status"] == "uncertain"
    location = trial.client.get(trial.path).headers["Location"]
    headers = trial.protocol.headers(trial.protocol.session)
    first = reconcile(trial, location, headers=headers)
    assert first.status_code == 200 and first.json()["status"] == "staged"
    calls = list(trial.transport.calls)
    assert reconcile(trial, location, headers=headers).json() == first.json()
    assert trial.transport.calls == calls


@pytest.mark.parametrize("state", ["accepted", "uncertain"])
@pytest.mark.parametrize("table", ["federation_audit", "federation_outbox", "idempotency_requests"])
def test_transition_rolls_back_with_audit_outbox_or_receipt_failure(
    trial, monkeypatch, state, table
):
    original = CredentialCommands.dispatch
    admitted, release = threading.Event(), threading.Event()

    def delayed(self, *args):
        admitted.set()
        assert release.wait(timeout=15)
        return original(self, *args)

    trial.transport.lose_response = True
    with ThreadPoolExecutor(max_workers=1) as executor:
        if state == "accepted":
            monkeypatch.setattr(CredentialCommands, "dispatch", delayed)
            pending = executor.submit(stage, trial)
            assert admitted.wait(timeout=10)
        else:
            assert stage(trial).json()["status"] == "uncertain"
            pending = None
        location = trial.client.get(trial.path).headers["Location"]
        headers = trial.protocol.headers(trial.protocol.session)
        try:
            with trial.protocol.database.connect() as db:
                db.execute(
                    "CREATE FUNCTION aep.reject_credential_result() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'Synthetic journal failure'; END $$"
                )
                db.execute(
                    f"CREATE TRIGGER reject_credential_result BEFORE INSERT ON aep.{table} FOR EACH ROW EXECUTE FUNCTION aep.reject_credential_result()"
                )
            try:
                result = reconcile(trial, location, headers=headers)
                assert result.status_code == 500
                assert rows(trial)[0][1] == state
                assert trial.protocol.database.observe(
                    "SELECT count(*) FROM aep.idempotency_requests WHERE tenant_id=%s "
                    "AND operation='reconcile_federation_credential' AND target=%s",
                    (trial.protocol.tenant, location),
                ) == [(0,)]
            finally:
                with trial.protocol.database.connect() as db:
                    db.execute(f"DROP TRIGGER reject_credential_result ON aep.{table}")
                    db.execute("DROP FUNCTION aep.reject_credential_result()")
            expected = "absent" if state == "accepted" else "staged"
            result = reconcile(trial, location, headers=headers)
            assert result.status_code == 200 and result.json()["status"] == expected
        finally:
            release.set()
        if pending is not None:
            assert pending.result(timeout=10).json()["status"] == "absent"


def test_secret_io_has_no_database_guard_and_concurrent_reconcilers_finalize_once(trial):
    def observe_locks():
        with trial.protocol.database.connect() as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (trial.protocol.tenant,))
            db.execute(
                "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR UPDATE NOWAIT",
                (trial.protocol.tenant,),
            )
            db.execute(
                "SELECT identity_provider_id FROM aep.identity_providers WHERE tenant_id=%s "
                "AND identity_provider_id=%s FOR UPDATE NOWAIT",
                (trial.protocol.tenant, trial.record["identity_provider_id"]),
            )

    trial.transport.observer = observe_locks
    trial.transport.lose_response = True
    assert stage(trial).json()["status"] == "uncertain"
    location = trial.client.get(trial.path).headers["Location"]
    trial.transport.get_barrier = threading.Barrier(2)
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: reconcile(trial, location), range(2)))
    assert all(
        result.status_code == 200 and result.json()["status"] == "staged" for result in results
    )
    for table in ("federation_audit", "federation_outbox"):
        assert trial.protocol.database.observe(
            f"SELECT count(*) FROM aep.{table} WHERE tenant_id=%s AND identity_provider_id=%s "
            "AND record->>'operation'='reconcile_federation_credential' AND record->>'outcome'='succeeded'",
            (trial.protocol.tenant, trial.record["identity_provider_id"]),
        ) == [(1,)]


def test_session_expiring_during_tenant_lock_wait_cannot_dispatch(trial, monkeypatch):
    from ai_support.domain import COOKIE
    from ai_support.security import digest

    original = CredentialCommands.dispatch
    admitted, proceed = threading.Event(), threading.Event()

    def delayed(self, *args):
        admitted.set()
        assert proceed.wait(timeout=10)
        return original(self, *args)

    monkeypatch.setattr(CredentialCommands, "dispatch", delayed)
    with ThreadPoolExecutor(max_workers=1) as executor:
        pending = executor.submit(stage, trial)
        assert admitted.wait(timeout=10)
        with trial.protocol.database.connect() as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (trial.protocol.tenant,))
            db.execute(
                "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR UPDATE",
                (trial.protocol.tenant,),
            )
            db.execute(
                "UPDATE aep.sessions SET expires_at=clock_timestamp()+interval '1 second' "
                "WHERE tenant_id=%s AND session_hash=%s",
                (trial.protocol.tenant, digest(trial.client.cookies.get(COOKIE))),
            )
            proceed.set()
            time.sleep(1.2)
        assert pending.result(timeout=10).status_code == 401
    assert rows(trial)[0][1] == "accepted" and trial.transport.calls == []


@pytest.mark.parametrize("table", ["federation_audit", "federation_outbox"])
def test_dispatch_failure_rolls_back_when_failed_audit_cannot_commit(trial, monkeypatch, table):
    original = CredentialCommands.dispatch
    admitted, proceed = threading.Event(), threading.Event()

    def delayed(self, *args):
        admitted.set()
        assert proceed.wait(timeout=10)
        return original(self, *args)

    monkeypatch.setattr(CredentialCommands, "dispatch", delayed)
    with ThreadPoolExecutor(max_workers=1) as executor:
        pending = executor.submit(stage, trial)
        assert admitted.wait(timeout=10)
        changed = trial.client.post(
            trial.path + "/draft",
            json={
                "display_name": "Advanced candidate",
                "client_id": trial.record["client_id"],
                "provider_profile_id": trial.record["provider_profile_id"],
                "expected_revision": 1,
            },
            headers=trial.protocol.headers(trial.protocol.session),
        )
        assert changed.status_code == 200
        with trial.protocol.database.connect() as db:
            db.execute(
                "CREATE FUNCTION aep.reject_dispatch_result() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'Synthetic dispatch audit failure'; END $$"
            )
            db.execute(
                f"CREATE TRIGGER reject_dispatch_result BEFORE INSERT ON aep.{table} FOR EACH ROW EXECUTE FUNCTION aep.reject_dispatch_result()"
            )
        try:
            proceed.set()
            assert pending.result(timeout=10).status_code == 500
            assert rows(trial)[0][1] == "accepted" and trial.transport.calls == []
        finally:
            with trial.protocol.database.connect() as db:
                db.execute(f"DROP TRIGGER reject_dispatch_result ON aep.{table}")
                db.execute("DROP FUNCTION aep.reject_dispatch_result()")
    location = trial.client.get(trial.path).headers["Location"]
    assert reconcile(trial, location, revision=2).json()["status"] == "absent"


def test_journal_identity_tenant_scope_and_candidate_pointer_are_enforced_in_database(trial):
    assert stage(trial).json()["status"] == "staged"
    tenant, identity = trial.protocol.tenant, trial.record["identity_provider_id"]
    with (
        pytest.raises(RaiseException, match="Invalid credential journal transition"),
        trial.protocol.database.connect(runtime=True) as db,
    ):
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (tenant,))
        db.execute(
            "UPDATE aep.federation_credentials SET secret_mac=%s WHERE tenant_id=%s "
            "AND identity_provider_id=%s",
            ("0" * 64, tenant, identity),
        )
    with pytest.raises(InsufficientPrivilege), trial.protocol.database.connect(runtime=True) as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (tenant,))
        db.execute("DELETE FROM aep.federation_credentials WHERE tenant_id=%s", (tenant,))
    with trial.protocol.database.connect(runtime=True) as db:
        db.execute("SELECT set_config('aep.tenant_id','foreign-tenant',true)")
        assert (
            db.execute(
                "SELECT generation FROM aep.federation_credentials WHERE tenant_id=%s", (tenant,)
            ).fetchall()
            == []
        )
    changed = trial.client.post(
        trial.path + "/draft",
        json={
            "display_name": "Advanced candidate",
            "client_id": trial.record["client_id"],
            "provider_profile_id": trial.record["provider_profile_id"],
            "expected_revision": 1,
        },
        headers=trial.protocol.headers(trial.protocol.session),
    )
    assert changed.status_code == 200
    with pytest.raises(ForeignKeyViolation), trial.protocol.database.connect(runtime=True) as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (tenant,))
        db.execute(
            "UPDATE aep.identity_providers SET candidate_credential_generation=1 "
            "WHERE tenant_id=%s AND identity_provider_id=%s",
            (tenant, identity),
        )
    assert trial.client.get(trial.path).json()["credential"]["credential_generation"] == 0
