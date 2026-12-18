"""Project never-active connection disablement preserves custody and history."""

import pytest
from tests.integration.backend import test_model_connection_drafts as drafts

pytestmark = pytest.mark.local_network
database = drafts.database


@pytest.fixture
def protocol(database):
    with drafts.fixture.ProtocolFixture(database) as result:
        assert result.login()[0].status_code == 303
        result.session = result.client.get("/v1/session").json()
        created = drafts.post(
            result,
            f"/v1/tenants/{result.tenant}/projects",
            {"display_name": "Connection disable trial"},
        )
        assert created.status_code == 202
        result.project = created.json()["application_project_id"]
        drafts.grant(result, "model-administrator", result.project)
        result.session = result.client.get(
            "/v1/session", params={"application_project_id": result.project}
        ).json()
        result.base = f"/v1/tenants/{result.tenant}/projects/{result.project}/model-connections"
        yield result


def create(protocol):
    result = drafts.post(protocol, protocol.base, {"settings": drafts.settings()})
    assert result.status_code == 201
    return result.json()


def disable(protocol, record, headers=None):
    return drafts.post(
        protocol,
        protocol.base + "/" + record["connection_id"] + "/disable",
        {
            "expected_revision": record["revision"],
            "candidate_digest": record["candidate_digest"],
        },
        headers,
    )


def test_project_disable_retains_revision_and_operation_requires_only_model_authority(protocol):
    record = create(protocol)
    result = disable(protocol, record)
    assert result.status_code == 202, result.status_code
    operation = result.json()
    assert operation["kind"] == "disable" and operation["state"] == "succeeded"
    assert operation["revision"] == record["revision"]
    assert protocol.client.get(result.headers["location"]).json() == operation
    current = protocol.client.get(protocol.base + "/" + record["connection_id"]).json()
    assert current == {**record, "state": "disabled", "blocking_codes": ["connection_disabled"]}


def scoped(db, protocol):
    for key, value in [
        ("tenant_id", protocol.tenant),
        ("project_id", protocol.project),
        ("principal_id", protocol.session["principal_id"]),
    ]:
        db.execute("SELECT set_config(%s,%s,true)", ("aep." + key, value))


def snapshot(protocol):
    with protocol.database.connect() as db:
        scoped(db, protocol)
        return {
            table: db.execute(
                "SELECT row_to_json(r) FROM aep."
                + table
                + " r WHERE tenant_id=%s ORDER BY row_to_json(r)::text",
                (protocol.tenant,),
            ).fetchall()
            for table in (
                "model_connections",
                "model_connection_revisions",
                "model_credentials",
                "model_credential_audit",
                "model_credential_outbox",
                "project_model_connection_disablements",
                "access_audit",
                "access_outbox",
                "idempotency_requests",
            )
        }


def test_exact_retry_fresh_duplicate_and_immutable_history(protocol):
    record = create(protocol)
    before = snapshot(protocol)
    headers = protocol.headers(protocol.session)
    result = disable(protocol, record, headers)
    assert result.status_code == 202
    after = snapshot(protocol)
    for table in (
        "model_connection_revisions",
        "model_credentials",
        "model_credential_audit",
        "model_credential_outbox",
    ):
        assert before[table] == after[table]
    retry = disable(protocol, record, headers)
    assert (retry.status_code, retry.json(), retry.headers["location"]) == (
        202,
        result.json(),
        result.headers["location"],
    )
    assert disable(protocol, record).status_code == 409
    assert snapshot(protocol) == after


@pytest.mark.parametrize(
    "change,status",
    [
        ({"expected_revision": 2}, 409),
        ({"expected_revision": 1.0}, 422),
        ({"candidate_digest": "0" * 64}, 409),
        ({"unexpected": True}, 422),
    ],
)
def test_stale_and_open_command_has_no_effects(protocol, change, status):
    record = create(protocol)
    before = snapshot(protocol)
    result = drafts.post(
        protocol,
        protocol.base + "/" + record["connection_id"] + "/disable",
        {"expected_revision": 1, "candidate_digest": record["candidate_digest"], **change},
    )
    assert result.status_code == status
    assert snapshot(protocol) == before


def test_revision_and_credential_preflight_refuse_disabled_without_receipts(protocol):
    record = create(protocol)
    assert disable(protocol, record).status_code == 202
    drafts.grant(protocol, "credential-administrator", protocol.project)
    protocol.session = protocol.client.get(
        "/v1/session", params={"application_project_id": protocol.project}
    ).json()
    before = snapshot(protocol)
    assert (
        drafts.post(
            protocol,
            protocol.base + "/" + record["connection_id"] + "/revisions",
            {"expected_revision": 1, "settings": drafts.settings("Later")},
        ).status_code
        == 409
    )
    # Preflight rejects before reading a secret-submission body or contacting custody.
    assert (
        drafts.post(
            protocol, protocol.base + "/" + record["connection_id"] + "/credentials", {}
        ).status_code
        == 409
    )
    assert snapshot(protocol) == before


def test_current_model_permission_rechecked_for_retry_and_status(protocol):
    record = create(protocol)
    headers = protocol.headers(protocol.session)
    result = disable(protocol, record, headers)
    assert result.status_code == 202
    before = snapshot(protocol)
    drafts.revoke(protocol, "model-administrator")
    assert disable(protocol, record, headers).status_code == 403
    assert protocol.client.get(result.headers["location"]).status_code == 403
    assert snapshot(protocol) == before


@pytest.mark.parametrize("same_key", [False, True])
def test_concurrent_disables_commit_one_fence(protocol, same_key):
    from concurrent.futures import ThreadPoolExecutor

    record = create(protocol)
    headers = protocol.headers(protocol.session)
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(
            pool.map(lambda _: disable(protocol, record, headers if same_key else None), range(2))
        )
    assert sorted(x.status_code for x in replies) == ([202, 202] if same_key else [202, 409])
    assert len(snapshot(protocol)["project_model_connection_disablements"]) == 1


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE aep.model_connections SET state='draft' WHERE application_project_id IS NOT NULL",
        "DELETE FROM aep.model_connections WHERE application_project_id IS NOT NULL",
        "DELETE FROM aep.project_model_connection_disablements",
        "UPDATE aep.project_model_connection_disablements SET record=record",
        "UPDATE aep.access_audit SET record=record WHERE record->>'operation'='disable_project_model_connection'",
        "DELETE FROM aep.access_outbox WHERE record->>'operation'='disable_project_model_connection'",
    ],
)
def test_owner_cannot_restore_head_or_rewrite_journals(protocol, statement):
    import psycopg

    record = create(protocol)
    assert disable(protocol, record).status_code == 202
    before = snapshot(protocol)
    with protocol.database.connect() as db:
        scoped(db, protocol)
        with pytest.raises(psycopg.Error), db.transaction():
            db.execute(statement)
    assert snapshot(protocol) == before


def test_outbox_failure_rolls_back_all_effects_and_same_key_can_retry(protocol):
    record = create(protocol)
    headers = protocol.headers(protocol.session)
    before = snapshot(protocol)
    with protocol.database.connect() as db:
        db.execute(
            "CREATE FUNCTION aep.reject_model_connection_disable_outbox() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'Declared model connection outbox failure'; END $$"
        )
        db.execute(
            "CREATE TRIGGER reject_model_connection_disable_outbox BEFORE INSERT ON aep.access_outbox FOR EACH ROW WHEN (NEW.record->>'operation'='disable_project_model_connection') EXECUTE FUNCTION aep.reject_model_connection_disable_outbox()"
        )
    try:
        assert disable(protocol, record, headers).status_code == 500
        assert snapshot(protocol) == before
    finally:
        with protocol.database.connect() as db:
            db.execute("DROP TRIGGER reject_model_connection_disable_outbox ON aep.access_outbox")
            db.execute("DROP FUNCTION aep.reject_model_connection_disable_outbox()")
    assert disable(protocol, record, headers).status_code == 202


def test_runtime_cannot_initialize_disabled_head_without_its_fence(protocol):
    import hashlib

    import psycopg

    record = create(protocol)
    before = snapshot(protocol)
    with protocol.database.connect(runtime=True) as db:
        scoped(db, protocol)
        with pytest.raises(psycopg.Error), db.transaction():
            db.execute(
                "INSERT INTO aep.model_connection_revisions (tenant_id,application_project_id,connection_id,revision,settings,candidate_digest,credential_connection_id) SELECT tenant_id,application_project_id,'forged-disabled-head',1,settings,candidate_digest,credential_connection_id FROM aep.model_connection_revisions WHERE tenant_id=%s AND owner_key=%s AND connection_id=%s",
                (protocol.tenant, protocol.project, record["connection_id"]),
            )
            db.execute(
                "INSERT INTO aep.model_connections (tenant_id,application_project_id,connection_id,revision,active_revision,credential_generation,state,blocking_codes,page_key) VALUES (%s,%s,'forged-disabled-head',1,NULL,NULL,'disabled','[\"connection_disabled\"]'::jsonb,%s)",
                (
                    protocol.tenant,
                    protocol.project,
                    hashlib.sha256(b"forged-disabled-head").digest(),
                ),
            )
    assert snapshot(protocol) == before


@pytest.fixture
def project_credential_trial(protocol, monkeypatch):
    import base64
    import json
    import threading
    from types import SimpleNamespace

    import httpx
    from fastapi.testclient import TestClient
    from tests.integration.backend import test_model_credentials as credentials

    from ai_support import api

    transport = credentials.SecretTransport()
    constructor = api.KubernetesCredentialResolver
    monkeypatch.setattr(
        api,
        "KubernetesCredentialResolver",
        lambda config: constructor(config, transport=httpx.MockTransport(transport.handle)),
    )
    drafts.grant(protocol, "credential-administrator", protocol.project)
    settings = json.loads((protocol.directory / "server.json").read_text())["settings"]
    settings["session_secret"] = base64.b64decode(settings["session_secret"])
    deployment, approvals = credentials.startup(protocol.tenant, protocol.project, protocol.origin)
    settings.update(deployment_profile=deployment, model_credential_approvals=approvals)
    with TestClient(
        api.create_app(settings, cancel_event=threading.Event()),
        base_url=protocol.origin,
        follow_redirects=False,
    ) as client:
        client.cookies.update(protocol.client.cookies)
        protocol.session = client.get(
            "/v1/session", params={"application_project_id": protocol.project}
        ).json()
        value = drafts.settings()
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
        )


def credential_rows(trial):
    return trial.protocol.database.observe(
        "SELECT generation,status,custody_held,release_reason,secret_location,terminal_receipt FROM aep.model_credentials WHERE tenant_id=%s AND owner_key=%s ORDER BY generation",
        (trial.protocol.tenant, trial.protocol.project),
    )


def test_staged_custody_and_original_status_survive_disable(project_credential_trial):
    from tests.integration.backend import test_model_credentials as credentials

    trial = project_credential_trial
    staged = credentials.stage(trial)
    assert staged.status_code == 202
    assert staged.json()["state"] == "succeeded"
    before = credential_rows(trial)
    result = disable(trial.protocol, trial.record)
    assert result.status_code == 202
    assert credential_rows(trial) == before
    assert trial.client.get(staged.headers["location"]).json() == staged.json()
    assert credentials.reconcile(trial, staged.headers["location"]).json() == staged.json()
    assert credential_rows(trial) == before and len(trial.transport.calls) == 1
    assert credentials.stage(trial).status_code == 409
    drafts.revoke(trial.protocol, "credential-administrator")
    assert trial.client.get(staged.headers["location"]).status_code == 403
    assert trial.client.get(result.headers["location"]).status_code == 200


def test_disable_before_dispatch_fails_without_send_and_sql_cannot_claim(
    project_credential_trial, monkeypatch
):
    import psycopg
    from tests.integration.backend import test_model_credentials as credentials

    trial = project_credential_trial
    original = credentials.ModelCredentialCommands.dispatch

    def before_dispatch(self, *args):
        assert disable(trial.protocol, trial.record).status_code == 202
        with trial.protocol.database.connect(runtime=True) as db:
            scoped(db, trial.protocol)
            with (
                pytest.raises(
                    psycopg.Error, match="Disabled connection cannot admit or stage credentials"
                ),
                db.transaction(),
            ):
                db.execute(
                    "UPDATE aep.model_credentials SET status='uncertain' WHERE tenant_id=%s AND owner_key=%s",
                    (trial.protocol.tenant, trial.protocol.project),
                )
        return original(self, *args)

    monkeypatch.setattr(credentials.ModelCredentialCommands, "dispatch", before_dispatch)
    result = credentials.stage(trial)
    assert result.status_code == 202 and result.json()["state"] == "failed"
    assert credential_rows(trial)[0][1:4] == ("failed", False, "no_send")
    assert trial.transport.calls == []
    assert trial.client.get(trial.path).json()["state"] == "disabled"


def test_disable_during_dispatched_custody_retains_failed_material(project_credential_trial):
    from tests.integration.backend import test_model_credentials as credentials

    trial = project_credential_trial
    outcomes = []

    def observe():
        result = disable(trial.protocol, trial.record)
        assert result.status_code == 202
        outcomes.append(result.json())

    trial.transport.observer = observe
    result = credentials.stage(trial)
    trial.transport.observer = None
    assert result.status_code == 202 and result.json()["state"] == "failed"
    row = credential_rows(trial)[0]
    assert row[1:4] == ("failed", True, None) and row[4] is not None
    assert len(outcomes) == 1 and [method for method, _ in trial.transport.calls] == ["POST"]
    before = credential_rows(trial)
    assert trial.client.get(result.headers["location"]).json() == result.json()
    assert credentials.reconcile(trial, result.headers["location"]).json() == result.json()
    assert credential_rows(trial) == before and len(trial.transport.calls) == 1
    current = trial.client.get(trial.path).json()
    assert (
        current["state"] == "disabled"
        and current["credential_generation"] is None
        and current["active_revision"] is None
    )


def test_unknown_custody_after_disable_is_retained_without_resend(project_credential_trial):
    from tests.integration.backend import test_model_credentials as credentials

    trial = project_credential_trial
    trial.transport.lose_response = True
    result = credentials.stage(trial)
    assert result.status_code == 202 and result.json()["state"] == "reconciliation_required"
    assert disable(trial.protocol, trial.record).status_code == 202
    reconciled = credentials.reconcile(trial, result.headers["location"])
    assert reconciled.status_code == 200 and reconciled.json()["state"] == "failed"
    assert credential_rows(trial)[0][1:4] == ("failed", True, None)
    assert len(trial.transport.calls) == 1
    assert credentials.stage(trial).status_code == 409


def wait_blocked(protocol, blocker, count=1):
    import time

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


@pytest.mark.parametrize("disable_first", [False, True])
@pytest.mark.parametrize("direct_sql", [False, True])
def test_revision_and_disable_have_serialized_cas_winner(protocol, disable_first, direct_sql):
    import hashlib
    import time
    from concurrent.futures import ThreadPoolExecutor

    import psycopg
    from psycopg.types.json import Jsonb

    from ai_support.contracts import canonical_json

    drafts.grant(protocol, "credential-administrator", protocol.project)
    protocol.session = protocol.client.get(
        "/v1/session", params={"application_project_id": protocol.project}
    ).json()
    record = create(protocol)
    value = drafts.settings("Concurrent revision")

    def revise():
        if not direct_sql:
            return drafts.post(
                protocol,
                protocol.base + "/" + record["connection_id"] + "/revisions",
                {"expected_revision": 1, "settings": value},
            ).status_code
        try:
            with protocol.database.connect(runtime=True) as db:
                scoped(db, protocol)
                db.execute(
                    "INSERT INTO aep.model_connection_revisions (tenant_id,application_project_id,connection_id,revision,settings,candidate_digest,credential_connection_id) VALUES (%s,%s,%s,2,%s,%s,%s)",
                    (
                        protocol.tenant,
                        protocol.project,
                        record["connection_id"],
                        Jsonb(value),
                        hashlib.sha256(canonical_json(value)).hexdigest(),
                        record["credential_connection_id"],
                    ),
                )
                db.execute(
                    "UPDATE aep.model_connections SET revision=2 WHERE tenant_id=%s AND owner_key=%s AND connection_id=%s",
                    (protocol.tenant, protocol.project, record["connection_id"]),
                )
            return 200
        except psycopg.errors.CheckViolation:
            return 409

    def close():
        return disable(protocol, record).status_code

    with ThreadPoolExecutor(max_workers=2) as pool, protocol.database.connect() as blocker:
        scoped(blocker, protocol)
        blocker.execute(
            "SELECT 1 FROM aep.model_connections WHERE connection_id=%s FOR UPDATE",
            (record["connection_id"],),
        )
        first = pool.submit(close if disable_first else revise)
        wait_blocked(protocol, blocker)
        second = pool.submit(revise if disable_first else close)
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
        assert (first.result(timeout=5), second.result(timeout=5)) == (
            (202, 409) if disable_first else (200, 409)
        )
    current = protocol.client.get(protocol.base + "/" + record["connection_id"]).json()
    assert (current["revision"], current["state"]) == (
        (1, "disabled") if disable_first else (2, "draft")
    )
    assert len(snapshot(protocol)["project_model_connection_disablements"]) == int(disable_first)


def test_session_expiry_after_head_wait_rolls_back_command(protocol):
    import time
    from concurrent.futures import ThreadPoolExecutor

    record = create(protocol)
    with protocol.database.connect() as db:
        scoped(db, protocol)
        db.execute(
            "UPDATE aep.sessions SET expires_at=clock_timestamp()+interval '3 seconds' WHERE tenant_id=%s AND principal_id=%s",
            (protocol.tenant, protocol.session["principal_id"]),
        )
    before = snapshot(protocol)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with protocol.database.connect(runtime=True) as blocker:
            scoped(blocker, protocol)
            blocker.execute(
                "SELECT 1 FROM aep.model_connections WHERE connection_id=%s FOR UPDATE",
                (record["connection_id"],),
            )
            pending = pool.submit(disable, protocol, record)
            try:
                wait_blocked(protocol, blocker)
                deadline = time.monotonic() + 5
                while not protocol.database.observe(
                    "SELECT bool_and(expires_at<=clock_timestamp()) FROM aep.sessions WHERE tenant_id=%s AND principal_id=%s",
                    (protocol.tenant, protocol.session["principal_id"]),
                )[0][0]:
                    assert time.monotonic() < deadline
                    time.sleep(0.01)
            finally:
                blocker.rollback()
        assert pending.result(timeout=5).status_code == 401
    assert snapshot(protocol) == before


@pytest.mark.parametrize("outbox", [False, True])
def test_runtime_cannot_commit_partial_disable_journals(protocol, outbox):
    import uuid

    import psycopg
    from psycopg.types.json import Jsonb

    record = create(protocol)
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
        scoped(db, protocol)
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


def test_original_actor_scope_origin_and_unknown_operation_are_enforced(protocol):
    import uuid

    import httpx

    record = create(protocol)
    result = disable(protocol, record)
    assert result.status_code == 202
    before = snapshot(protocol)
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
            result.headers["location"].replace(protocol.project, "unknown-project")
        ).status_code
        == 404
    )
    assert (
        protocol.client.get(
            result.headers["location"].replace(result.json()["operation_id"], "unknown-operation")
        ).status_code
        == 404
    )
    assert (
        protocol.client.get(
            result.headers["location"].replace(protocol.tenant, "unknown-tenant")
        ).status_code
        == 404
    )
    assert snapshot(protocol) == before
    with httpx.Client(
        base_url=protocol.origin,
        verify=protocol.context,
        follow_redirects=False,
        trust_env=False,
        timeout=10,
    ) as other:
        assert protocol.login(browser=other, claims={"sub": uuid.uuid4().hex})[0].status_code == 303
        person = other.get("/v1/session").json()["principal_id"]
        with protocol.database.connect() as db:
            scoped(db, protocol)
            db.execute(
                "UPDATE aep.principals SET access_state='active' WHERE tenant_id=%s AND principal_id=%s",
                (protocol.tenant, person),
            )
            db.execute(
                "INSERT INTO aep.group_memberships VALUES(%s,%s,%s,1)",
                (protocol.tenant, protocol.group, person),
            )
        current = other.get(
            "/v1/session", params={"application_project_id": protocol.project}
        ).json()
        assert "project.models.manage" in current["project_permissions"]["permissions"]
        assert other.get(result.headers["location"]).status_code == 404
    assert snapshot(protocol) == before
