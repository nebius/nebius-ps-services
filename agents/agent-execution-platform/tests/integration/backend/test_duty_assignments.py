"""Declared authored producer trial over genuine HTTPS and an ordinary M66 fixture."""

import copy
import json
import pickle
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from fastapi import HTTPException
from psycopg.errors import CheckViolation, InsufficientPrivilege
from psycopg.types.json import Jsonb
from tests.fixtures.duty_assignments import (
    AssignmentDatabase,
    body,
    create,
    effects,
    post,
    reference,
)
from tests.fixtures.duty_assignments import protocol as assignment_protocol
from tests.fixtures.duty_policy import authority
from tests.fixtures.duty_policy import body as policy_body
from tests.fixtures.duty_policy import post as policy_post
from tests.integration.backend.test_agent_drafts import settings

from ai_support.agents.duty_assignment_records import (
    publish_assignment,
    read_current_duty_assignment,
)
from ai_support.agents.duty_policy import DutyPolicyError, sha
from ai_support.agents.duty_policy_records import publish_or_withdraw
from ai_support.contracts import canonical_json, strict_json
from ai_support.db.transaction import tenant_transaction

pytestmark = pytest.mark.local_network


@pytest.fixture(scope="module")
def database():
    owner = AssignmentDatabase()
    with owner:
        yield owner
    assert owner.container_id is None and not owner.volume_ids and owner.temporary is None


@pytest.fixture
def protocol(database):
    with assignment_protocol(database) as trial:
        yield trial


def originals(trial):
    return trial.database.observe(
        "SELECT original_bytes,original_sha256,record FROM aep.duty_assignment_originals WHERE tenant_id=%s ORDER BY assignment_revision",
        (trial.tenant,),
    )


def revise(trial, slot):
    saved = getattr(trial, slot)
    browser, session = (
        (trial.root_browser, trial.root_session)
        if slot == "root"
        else (trial.duty_browser, trial.duty_session)
    )
    response = browser.post(
        trial.agent_base + "/" + saved["agent_definition_id"] + "/revisions",
        json={"expected_revision": saved["revision"], "settings": settings("Later " + slot)},
        headers=trial.headers(session),
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_actual_authored_publication_current_reader_and_no_activation(protocol):
    before = effects(protocol)
    result = post(protocol)
    assert result.status_code == 200, result.text
    response = result.json()
    assert response["state"] == "assigned_intent" and response["assignment_revision"] == 1
    assert response["root"]["author_principal_id"] == protocol.root_session["principal_id"]
    assert (
        response["reviewer"]["author_principal_id"]
        == response["verifier"]["author_principal_id"]
        == protocol.duty_session["principal_id"]
    )
    assert response["publisher_principal_id"] == protocol.person
    assert effects(protocol) == (1, 1, before[2] + 1, 3, 3)
    raw, digest, record = originals(protocol)[0]
    assert sha(bytes(raw)) == digest and canonical_json(record) == bytes(raw)
    assert record["receipt"] == response
    with authority(protocol) as current:
        facts = read_current_duty_assignment(current, protocol.root["agent_definition_id"])
        assert strict_json(facts.original_bytes) == response and facts.recheck() is facts
        with pytest.raises(TypeError):
            pickle.dumps(facts)
    with pytest.raises(DutyPolicyError):
        facts.recheck()
    assert (
        protocol.database.observe(
            "SELECT active_revision FROM aep.agent_definition_heads WHERE tenant_id=%s",
            (protocol.tenant,),
        )
        == [(None,)] * 3
    )
    assert protocol.database.observe("SELECT max(version) FROM aep.application_migrations") == [
        (66,)
    ]


def test_replay_survives_new_assignment_and_withdrawal_without_refresh(protocol):
    headers = protocol.headers(protocol.session)
    first = post(protocol, headers=headers)
    assert first.status_code == 200, first.text
    second = post(protocol, body(protocol, 1))
    assert second.status_code == 200 and second.json()["assignment_revision"] == 2
    assert second.json()["assignment_id"] != first.json()["assignment_id"]
    assert policy_post(protocol, policy_body("withdraw")).status_code == 200
    before = effects(protocol)
    replay = post(protocol, headers=headers)
    assert replay.status_code == 200 and replay.json() == first.json()
    assert (
        replay.headers["idempotency-key-expires-at"] == first.headers["idempotency-key-expires-at"]
    )
    assert post(protocol, body(protocol, 1), headers=headers).status_code == 409
    assert effects(protocol) == before
    with authority(protocol) as current, pytest.raises(HTTPException):
        read_current_duty_assignment(current, protocol.root["agent_definition_id"])


@pytest.mark.parametrize("slot", ["root", "reviewer", "verifier"])
def test_old_reference_denied_for_new_publication(protocol, slot):
    revise(protocol, slot)
    before = effects(protocol)
    assert post(protocol).status_code == 409
    assert effects(protocol) == before


def test_root_head_change_invalidates_current_duties_remain_pinned(protocol):
    assert post(protocol).status_code == 200
    before = originals(protocol)
    revise(protocol, "reviewer")
    with authority(protocol) as current:
        assert strict_json(
            read_current_duty_assignment(
                current, protocol.root["agent_definition_id"]
            ).original_bytes
        )["reviewer"] == {
            **reference(protocol.reviewer),
            "author_principal_id": protocol.duty_session["principal_id"],
        }
    protocol.root = revise(protocol, "root")
    with authority(protocol) as current, pytest.raises(DutyPolicyError):
        read_current_duty_assignment(current, protocol.root["agent_definition_id"])
    assert originals(protocol) == before


@pytest.mark.parametrize(
    "kind",
    [
        "duplicate",
        "caller_author",
        "publisher_is_root",
        "duty_is_root_author",
        "wrong_digest",
        "wrong_policy",
    ],
)
def test_author_and_correspondence_refusals(protocol, kind):
    value = body(protocol)
    headers = None
    browser = None
    if kind == "duplicate":
        value["verifier"] = copy.deepcopy(value["reviewer"])
    if kind == "caller_author":
        value["reviewer"]["author_principal_id"] = "claimed"
    if kind == "publisher_is_root":
        with protocol.database.connect() as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
            db.execute(
                "INSERT INTO aep.group_memberships(tenant_id,group_id,user_id,revision) VALUES(%s,%s,%s,1)",
                (protocol.tenant, protocol.group, protocol.root_session["principal_id"]),
            )
        session = protocol.root_browser.get(
            "/v1/session", params={"application_project_id": protocol.project}
        ).json()
        headers = protocol.headers(session)
        browser = protocol.root_browser
    if kind == "duty_is_root_author":
        value["reviewer"] = reference(
            create(protocol, protocol.root_browser, protocol.root_session, "Other root-authored")
        )
    if kind == "wrong_digest":
        value["reviewer"]["candidate_digest"] = "0" * 64
    if kind == "wrong_policy":
        value["expected_policy_publication_id"] = "unknown"
    before = effects(protocol)
    response = post(protocol, value, headers=headers, browser=browser)
    assert response.status_code == (422 if kind in {"duplicate", "caller_author"} else 409), (
        response.text
    )
    assert effects(protocol) == before


def test_concurrent_new_cas_has_one_winner(protocol):
    with ThreadPoolExecutor(max_workers=2) as workers:
        responses = [
            f.result(timeout=20)
            for f in [workers.submit(post, protocol), workers.submit(post, protocol)]
        ]
    assert sorted(r.status_code for r in responses) == [200, 409]
    assert effects(protocol)[:2] == (1, 1)


def test_enclosing_rollback_retains_no_assignment(protocol):
    before = effects(protocol)
    with pytest.raises(RuntimeError, match="rollback"), authority(protocol) as current:
        publish_assignment(current, protocol.root["agent_definition_id"], body(protocol))
        raise RuntimeError("rollback")
    assert effects(protocol) == before


@pytest.mark.parametrize("table", ["duty_assignment_originals", "duty_assignment_heads"])
def test_runtime_rls_and_immutable_privileges(protocol, table):
    assert post(protocol).status_code == 200
    before = originals(protocol)
    with protocol.database.connect(runtime=True) as db:
        with tenant_transaction(
            db,
            tenant_id=protocol.other_tenant,
            principal_id="foreign",
            application_project_id=protocol.project,
        ):
            assert db.execute("SELECT * FROM aep." + table).fetchall() == []
        with (
            pytest.raises(InsufficientPrivilege),
            tenant_transaction(
                db,
                tenant_id=protocol.tenant,
                principal_id=protocol.person,
                application_project_id=protocol.project,
            ),
        ):
            db.execute("DELETE FROM aep." + table)
    assert originals(protocol) == before


def test_original_owner_updates_and_head_regression_fail(protocol):
    assert post(protocol).status_code == 200
    before = originals(protocol)
    for statement in (
        "UPDATE aep.duty_assignment_originals SET original_sha256=original_sha256",
        "UPDATE aep.duty_assignment_heads SET assignment_revision=assignment_revision",
    ):
        with pytest.raises(CheckViolation), protocol.database.connect() as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
            db.execute("SELECT set_config('aep.project_id',%s,true)", (protocol.project,))
            db.execute(statement)
    assert originals(protocol) == before


def wait_for_lock(trial, future):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        waiting = trial.database.observe(
            "SELECT count(*) FROM pg_stat_activity WHERE datname='application_db' AND wait_event_type='Lock'"
        )[0][0]
        if waiting:
            assert not future.done()
            return
        time.sleep(0.02)
    pytest.fail("Expected owned product transaction to wait on its resource lock")


@pytest.mark.parametrize("withdraw_first", [False, True])
def test_assignment_and_withdrawal_obey_both_lock_orders(protocol, withdraw_first):
    with ThreadPoolExecutor(max_workers=1) as workers:
        with authority(protocol) as current:
            if withdraw_first:
                publish_or_withdraw(current, policy_body("withdraw"))
                future = workers.submit(post, protocol)
            else:
                publish_assignment(current, protocol.root["agent_definition_id"], body(protocol))
                future = workers.submit(policy_post, protocol, policy_body("withdraw"))
            wait_for_lock(protocol, future)
        assert future.result(timeout=15).status_code == (409 if withdraw_first else 200)
    assert effects(protocol)[:2] == ((0, 0) if withdraw_first else (1, 1))
    assert protocol.client.get(protocol.base).json()["current_state"] == "withdrawn"


def test_revoked_grant_is_rechecked_after_agent_wait(protocol):
    # Explicit fault injection bypasses the authorization writer's tenant guard;
    # it is a denial control, not qualification of that writer's own workflow.
    with ThreadPoolExecutor(max_workers=1) as workers:
        with protocol.database.connect() as blocker:
            blocker.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
            blocker.execute("SELECT set_config('aep.project_id',%s,true)", (protocol.project,))
            blocker.execute(
                "SELECT revision FROM aep.agent_definition_heads WHERE tenant_id=%s AND application_project_id=%s AND agent_definition_id=%s FOR UPDATE",
                (protocol.tenant, protocol.project, protocol.root["agent_definition_id"]),
            )
            future = workers.submit(post, protocol)
            wait_for_lock(protocol, future)
            with protocol.database.connect() as injection:
                injection.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
                injection.execute(
                    "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND assignment_id='duty-publisher'",
                    (protocol.tenant,),
                )
        # The existing authority owner rejects a changed authority snapshot as
        # correspondence conflict before returning a new grant projection.
        assert future.result(timeout=15).status_code == 409
    assert effects(protocol)[:2] == (0, 0)


def test_membership_change_requires_restart_without_late_agent_lock(protocol, monkeypatch):
    from ai_support.agents import duty_assignment_records as records

    assert post(protocol).status_code == 200
    next_reviewer = create(
        protocol, protocol.duty_browser, protocol.duty_session, "Replacement reviewer"
    )
    changed = body(protocol, 1)
    changed["reviewer"] = reference(next_reviewer)
    real = records._agents
    calls = []

    def after_complete_set(authority_value, refs, *, current):
        result = real(authority_value, refs, current=current)
        calls.append(tuple(ref["agent_definition_id"] for ref in refs))
        response = post(protocol, changed)
        assert response.status_code == 200, response.text
        return result

    monkeypatch.setattr(records, "_agents", after_complete_set)
    with pytest.raises(records.AssignmentRestartRequired), authority(protocol) as current:
        read_current_duty_assignment(current, protocol.root["agent_definition_id"])
    assert len(calls) == 1 and next_reviewer["agent_definition_id"] not in calls[0]
    monkeypatch.setattr(records, "_agents", real)
    with authority(protocol) as current:
        response = strict_json(
            read_current_duty_assignment(
                current, protocol.root["agent_definition_id"]
            ).original_bytes
        )
        assert response["reviewer"]["agent_definition_id"] == next_reviewer["agent_definition_id"]


@pytest.mark.parametrize("slot", ["root", "reviewer", "verifier"])
def test_actual_agent_disablement_denies_current_consumption(protocol, slot):
    assert post(protocol).status_code == 200
    retained = originals(protocol)
    saved = getattr(protocol, slot)
    browser, session = (
        (protocol.root_browser, protocol.root_session)
        if slot == "root"
        else (protocol.duty_browser, protocol.duty_session)
    )
    disabled = browser.post(
        protocol.agent_base + "/" + saved["agent_definition_id"] + "/disable",
        json={
            "expected_revision": saved["revision"],
            "candidate_digest": saved["candidate_digest"],
        },
        headers=protocol.headers(session),
    )
    assert disabled.status_code == 200, disabled.text
    with authority(protocol) as current, pytest.raises(DutyPolicyError):
        read_current_duty_assignment(current, protocol.root["agent_definition_id"])
    assert originals(protocol) == retained


@pytest.mark.parametrize("missing", ["duty-publisher", "duty-reader"])
def test_both_current_permissions_precede_replay(protocol, missing):
    headers = protocol.headers(protocol.session)
    assert post(protocol, headers=headers).status_code == 200
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute(
            "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND assignment_id=%s",
            (protocol.tenant, missing),
        )
    before = effects(protocol)
    assert post(protocol, headers=headers).status_code == 403
    assert effects(protocol) == before


def test_expired_receipt_refuses_without_renewal(protocol):
    headers = protocol.headers(protocol.session)
    assert post(protocol, headers=headers).status_code == 200
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute(
            "UPDATE aep.idempotency_requests SET expires_at=clock_timestamp()-interval '1 second' WHERE tenant_id=%s AND retry_key=%s",
            (protocol.tenant, headers["Idempotency-Key"]),
        )
    before = effects(protocol)
    assert post(protocol, headers=headers).status_code == 410
    assert effects(protocol) == before


@pytest.mark.parametrize(
    "kind,status",
    [
        ("duplicate", 400),
        ("oversize", 413),
        ("extra", 422),
        ("float", 422),
        ("query", 400),
        ("contract", 409),
        ("origin", 403),
        ("csrf", 403),
    ],
)
def test_closed_http_boundary_before_replay(protocol, kind, status):
    headers = protocol.headers(protocol.session)
    assert post(protocol, headers=headers).status_code == 200
    value = body(protocol)
    before = effects(protocol)
    if kind == "extra":
        value["author"] = "caller"
    if kind == "float":
        value["root_revision"] = 1.0
    if kind in {"contract", "origin", "csrf"}:
        headers[
            {"contract": "X-AEP-Contract-Identity", "origin": "Origin", "csrf": "X-CSRF-Token"}[
                kind
            ]
        ] = "0" * 64
    if kind in {"duplicate", "oversize"}:
        raw = json.dumps(value).encode()
        raw = raw[:-1] + b',"root_revision":1}' if kind == "duplicate" else raw + b" " * 16384
        response = protocol.client.post(
            protocol.assignment_url,
            content=raw,
            headers={**headers, "Content-Type": "application/json"},
        )
    else:
        response = protocol.client.post(
            protocol.assignment_url + ("?x=1" if kind == "query" else ""),
            json=value,
            headers=headers,
        )
    assert response.status_code == status, response.text
    assert effects(protocol) == before


def insert_original(trial, db, value, raw):
    receipt_value = value["receipt"]
    db.execute("SELECT set_config('aep.tenant_id',%s,true)", (trial.tenant,))
    db.execute("SELECT set_config('aep.project_id',%s,true)", (trial.project,))
    db.execute("SELECT set_config('aep.principal_id',%s,true)", (trial.person,))
    db.execute(
        "INSERT INTO aep.duty_assignment_originals(tenant_id,application_project_id,root_agent_definition_id,assignment_id,assignment_revision,original_bytes,original_sha256,record) VALUES(%s,%s,%s,%s,%s,%s,%s,%s)",
        (
            trial.tenant,
            trial.project,
            trial.root["agent_definition_id"],
            receipt_value["assignment_id"],
            receipt_value["assignment_revision"],
            raw,
            sha(raw),
            Jsonb(value),
        ),
    )


@pytest.mark.parametrize("kind", ["noncanonical", "float", "missing_head", "wrong_author"])
def test_direct_sql_canonical_original_and_deferred_correspondence(protocol, kind):
    assert post(protocol).status_code == 200
    before = originals(protocol)
    value = copy.deepcopy(before[0][2])
    value["receipt"]["assignment_id"] = "next-original"
    value["receipt"]["assignment_revision"] = 2
    if kind == "float":
        value["session_original"]["authorization_revision"] = 1.0
    if kind == "wrong_author":
        value["receipt"]["reviewer"]["author_principal_id"] = "forged"
    raw = (
        json.dumps(value, separators=(",", ":"), sort_keys=True).encode()
        if kind == "float"
        else canonical_json(value)
    )
    if kind == "noncanonical":
        raw = json.dumps(value, indent=2).encode()
    with pytest.raises(CheckViolation), protocol.database.connect() as db:
        insert_original(protocol, db, value, raw)
    assert originals(protocol) == before


def test_cancellation_rolls_back_before_publication(protocol):
    event = Event()
    before = effects(protocol)
    with authority(protocol, cancel_event=event) as current:
        event.set()
        with pytest.raises(RuntimeError, match="verification_cancelled"):
            publish_assignment(current, protocol.root["agent_definition_id"], body(protocol))
    assert effects(protocol) == before


@pytest.mark.parametrize(
    "field",
    [
        "issuer",
        "subject",
        "authorization_revision",
        "tenant_authorization_revision",
        "project_authorization_revision",
    ],
)
def test_direct_sql_cannot_forge_session_or_authorization_provenance(protocol, field):
    assert post(protocol).status_code == 200
    value = copy.deepcopy(originals(protocol)[0][2])
    value["receipt"]["assignment_id"] = "forged-provenance"
    value["receipt"]["assignment_revision"] = 2
    if field in {"issuer", "subject"}:
        value["session_original"][field] = "forged"
    elif field == "authorization_revision":
        value["session_original"][field] += 1
    else:
        value[field] += 1
    with pytest.raises(CheckViolation), protocol.database.connect() as db:
        insert_original(protocol, db, value, canonical_json(value))
        db.execute(
            "UPDATE aep.duty_assignment_heads SET assignment_id=%s,assignment_revision=2 WHERE tenant_id=%s AND application_project_id=%s AND root_agent_definition_id=%s",
            (
                value["receipt"]["assignment_id"],
                protocol.tenant,
                protocol.project,
                protocol.root["agent_definition_id"],
            ),
        )


def test_canonical_renderer_preserves_current_session_issuer_bound(protocol):
    from psycopg import sql

    from ai_support.agents.duty_assignment_schema import _canonical_sql

    assert post(protocol).status_code == 200
    value = copy.deepcopy(originals(protocol)[0][2])
    value["session_original"]["issuer"] = "https://issuer.example.invalid/" + "x" * (2048 - 31)
    assert len(value["session_original"]["issuer"]) == 2048
    with protocol.database.connect() as db:
        rendered = db.execute(
            sql.SQL("SELECT {} FROM (SELECT %s::jsonb AS record) source").format(_canonical_sql()),
            (Jsonb(value),),
        ).fetchone()[0]
    assert rendered is not None and rendered.encode() == canonical_json(value)


def test_skipped_head_transition_rolls_back_original(protocol):
    assert post(protocol).status_code == 200
    before = originals(protocol)
    with protocol.database.connect() as setup:
        setup.execute(
            "CREATE FUNCTION aep.assignment_fixture_skip() RETURNS trigger LANGUAGE plpgsql AS $$BEGIN RETURN NULL; END$$"
        )
        setup.execute(
            "CREATE TRIGGER aaa_assignment_fixture_skip BEFORE UPDATE ON aep.duty_assignment_heads FOR EACH ROW EXECUTE FUNCTION aep.assignment_fixture_skip()"
        )
    try:
        assert post(protocol, body(protocol, 1)).status_code == 409
        assert originals(protocol) == before
    finally:
        with protocol.database.connect() as cleanup:
            cleanup.execute("DROP TRIGGER aaa_assignment_fixture_skip ON aep.duty_assignment_heads")
            cleanup.execute("DROP FUNCTION aep.assignment_fixture_skip()")


@pytest.mark.parametrize("change", ["recovery", "custody"])
def test_current_recovery_and_database_correspondence_denials(protocol, change):
    from ai_support.login_freshness import PinnedRecoveryGeneration

    assert post(protocol).status_code == 200
    before = originals(protocol)
    with authority(protocol) as current:
        if change == "recovery":
            current.domain.recovery = PinnedRecoveryGeneration("different-generation")
        else:
            current.domain.pool.binding = {
                **current.domain.pool.binding,
                "cluster_binding_id": "different-binding",
            }
        with pytest.raises((DutyPolicyError, HTTPException)):
            read_current_duty_assignment(current, protocol.root["agent_definition_id"])
    assert originals(protocol) == before


def test_absent_reader_is_nonmutating(protocol):
    before = effects(protocol)
    with authority(protocol) as current:
        with pytest.raises(HTTPException) as absent:
            read_current_duty_assignment(current, protocol.root["agent_definition_id"])
        assert absent.value.status_code == 404
    assert effects(protocol) == before


def test_real_definition_in_other_project_is_not_a_duty_reference(protocol):
    created = protocol.client.post(
        f"/v1/tenants/{protocol.tenant}/projects",
        json={"display_name": "Other project"},
        headers=protocol.headers(protocol.session),
    )
    assert created.status_code == 202
    project = created.json()["application_project_id"]
    with protocol.database.connect() as setup:
        setup.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        setup.execute(
            "INSERT INTO aep.role_assignments(tenant_id,assignment_id,group_id,role_id,application_project_id,revision) SELECT tenant_id,'other-author',group_id,'project-agent-administrator',application_project_id,1 FROM aep.role_assignments WHERE tenant_id=%s AND application_project_id=%s AND role_id='user'",
            (protocol.tenant, project),
        )
    session = protocol.client.get("/v1/session", params={"application_project_id": project}).json()
    candidate = protocol.client.post(
        f"/v1/tenants/{protocol.tenant}/projects/{project}/agents",
        json={"settings": settings("Other project duty")},
        headers=protocol.headers(session),
    )
    assert candidate.status_code == 201
    value = body(protocol)
    value["reviewer"] = reference(candidate.json())
    before = effects(protocol)
    assert post(protocol, value).status_code == 404
    assert effects(protocol) == before
