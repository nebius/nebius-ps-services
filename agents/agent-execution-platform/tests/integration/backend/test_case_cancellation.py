"""Real cancellation admission; fixture authority is not workflow qualification."""

import hashlib
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pytest
from psycopg.errors import CheckViolation, InsufficientPrivilege
from psycopg.types.json import Jsonb
from tests.integration.backend import test_case_application_storage as application_storage
from tests.integration.backend import test_case_message_authority as message_authority
from tests.integration.backend import test_case_messages as messages
from tests.integration.backend import test_case_signal_handoffs as signals
from tests.integration.backend import test_case_start_handoffs as starts
from tests.integration.backend.test_model_connection_drafts import grant

from ai_support.cases.authority import resolve_pending_case_authority
from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.domain import CurrentAuthorityError, Domain

intake = messages.intake
database = intake.database
connection_protocol = intake.connection_protocol
protocol = intake.protocol
bounded_protocol = messages.bounded_protocol
relogin_protocol = messages.relogin_protocol
shared_reader_protocol = intake.shared_reader_protocol
pytestmark = pytest.mark.local_network


def cancel(protocol, case_id, *, headers=None, value=None):
    return protocol.client.post(
        "/v1/cases/" + case_id + "/cancel",
        json=value or {"generation": 1, "expected_objective_revision": 1, "reason": "Stop work"},
        headers=headers or protocol.headers(protocol.session),
    )


def snapshot(protocol):
    return {
        **message_authority.business(protocol),
        "cancellations": hashlib.sha256(
            canonical_json(
                protocol.database.observe(
                    "SELECT to_jsonb(c) FROM aep.case_cancellations c WHERE tenant_id=%s ORDER BY case_id",
                    (protocol.tenant,),
                )
            )
        ).hexdigest(),
    }


def test_actual_cancel_commits_fence_and_exact_received_receipt(protocol):
    created = intake.create(protocol)
    assert created.status_code == 202
    initial = created.json()
    headers = protocol.headers(protocol.session)
    response = cancel(protocol, initial["case_id"], headers=headers)
    assert response.status_code == 202
    receipt = response.json()
    assert receipt["command"]["status"] == "received"
    assert receipt["command"]["sequence"] == 2
    assert receipt["cancellation_generation"] == 1
    assert receipt["fence_committed"] is True
    assert receipt["cleanup_pending"] is True
    assert receipt["admitted_effects_may_complete"] is True
    assert protocol.client.get(response.headers["location"]).json() == receipt["command"]
    assert cancel(protocol, initial["case_id"], headers=headers).json() == receipt
    assert cancel(protocol, initial["case_id"]).status_code == 409
    assert messages.message(protocol, initial["case_id"]).status_code == 409
    case = protocol.client.get("/v1/cases/" + initial["case_id"]).json()
    assert case["phase"] == "received" and case["projection_version"] == 0
    assert case["run_id"] is None and case["objective_revision"] == 1
    fence = protocol.database.observe(
        "SELECT record FROM aep.case_fences WHERE tenant_id=%s AND case_id=%s",
        (protocol.tenant, initial["case_id"]),
    )[0][0]
    assert fence["cancel_requested"] is True and fence["admission_open"] is False
    assert fence["cancellation_generation"] == fence["effect_admission_generation"] == 1
    command, payload, raw, handoff = messages.read_command(
        protocol, receipt["command"]["command_id"]
    )
    assert command["kind"] == "cancel" and payload["source_operation"] == "cancel_case"
    assert canonical_json(payload) == bytes(raw)
    assert handoff["handoff_kind"] == "cancel" and handoff["state"] == "pending"


def test_exact_concurrent_retry_and_distinct_requests_advance_fence_once(protocol):
    initial = intake.create(protocol).json()
    headers = protocol.headers(protocol.session)
    with ThreadPoolExecutor(max_workers=2) as executor:
        responses = list(
            executor.map(lambda _: cancel(protocol, initial["case_id"], headers=headers), range(2))
        )
    assert [r.status_code for r in responses] == [202, 202]
    assert responses[0].json() == responses[1].json()
    before = snapshot(protocol)
    changed = {"generation": 1, "expected_objective_revision": 1, "reason": "Different intent"}
    assert cancel(protocol, initial["case_id"], headers=headers, value=changed).status_code == 409
    assert cancel(protocol, initial["case_id"]).status_code == 409
    assert snapshot(protocol) == before


@pytest.mark.parametrize(
    "field,value,status",
    [
        ("generation", 2, 409),
        ("expected_objective_revision", 2, 409),
        ("generation", 1.0, 422),
        ("expected_objective_revision", True, 422),
        ("generation", 9007199254740992, 400),
        ("reason", "", 422),
        ("reason", "x" * 16001, 422),
        ("reason", "null\x00byte", 422),
        ("extra", "invalid", 422),
    ],
)
def test_closed_current_generation_request_rejects_without_effects(protocol, field, value, status):
    initial = intake.create(protocol).json()
    before = snapshot(protocol)
    request = {"generation": 1, "expected_objective_revision": 1, "reason": "Stop"}
    request[field] = value
    assert cancel(protocol, initial["case_id"], value=request).status_code == status
    assert snapshot(protocol) == before


@pytest.mark.parametrize(
    "header,value", [("Origin", "https://foreign.example.invalid"), ("X-CSRF-Token", "wrong")]
)
def test_origin_and_csrf_denial(protocol, header, value):
    initial = intake.create(protocol).json()
    before = snapshot(protocol)
    assert (
        cancel(
            protocol,
            initial["case_id"],
            headers={**protocol.headers(protocol.session), header: value},
        ).status_code
        == 403
    )
    assert cancel(protocol, "foreign-case").status_code == 404
    assert snapshot(protocol) == before


def test_current_source_revocation_denies_new_retry_and_status(protocol):
    initial = intake.create(protocol, source="case-source").json()
    headers = protocol.headers(protocol.session)
    accepted = cancel(protocol, initial["case_id"], headers=headers)
    assert accepted.status_code == 202
    intake.change_record(
        protocol,
        "case_source_grants",
        "principal_grant",
        lambda value: value.update(revoked_at=datetime.now(UTC).isoformat()),
    )
    before = snapshot(protocol)
    assert cancel(protocol, initial["case_id"], headers=headers).status_code == 404
    assert cancel(protocol, initial["case_id"]).status_code == 404
    assert protocol.client.get(accepted.headers["location"]).status_code == 404
    assert snapshot(protocol) == before


def test_reserved_control_capacity_and_historical_message_retry(bounded_protocol):
    protocol = bounded_protocol
    initial = intake.create(protocol).json()
    headers = protocol.headers(protocol.session)
    message = messages.message(protocol, initial["case_id"], headers=headers)
    assert message.status_code == 202
    assert messages.message(protocol, initial["case_id"]).status_code == 429
    accepted = cancel(protocol, initial["case_id"])
    assert accepted.status_code == 202 and accepted.json()["command"]["sequence"] == 3
    before = snapshot(protocol)
    assert messages.message(protocol, initial["case_id"], headers=headers).json() == message.json()
    assert protocol.client.get(message.headers["location"]).json() == message.json()
    assert snapshot(protocol) == before


@pytest.mark.parametrize("lock", ["case_fences", "workflow_bindings"])
def test_expired_current_session_after_lock_wait_rolls_back(protocol, lock):
    initial = intake.create(protocol).json()
    key = "case_id" if lock == "case_fences" else "workflow_binding_id"
    with protocol.database.connect() as db:
        intake.connections.scoped(db, protocol)
        db.execute(
            "UPDATE aep.sessions SET expires_at=clock_timestamp()+interval '1 second' WHERE tenant_id=%s",
            (protocol.tenant,),
        )
    before = snapshot(protocol)
    with ThreadPoolExecutor(max_workers=1) as executor:
        with protocol.database.connect() as blocker:
            intake.connections.scoped(blocker, protocol)
            blocker.execute(
                "SELECT record FROM aep." + lock + " WHERE " + key + "=%s FOR UPDATE",
                (initial[key],),
            )
            future = executor.submit(cancel, protocol, initial["case_id"])
            intake.connections.wait_for_blocker(protocol.database, blocker.info.backend_pid)
            time.sleep(1.05)
        assert future.result(timeout=5).status_code == 401
    assert snapshot(protocol) == before


@pytest.mark.parametrize("claimed_before", [False, True])
def test_cancellation_retains_handoffs_and_allows_only_reconciliation(protocol, claimed_before):
    initial, message = signals.admitted(protocol)
    if claimed_before:
        first_start = starts.transact(protocol, lambda core: core.claim(limit=1, lease_seconds=10))[
            0
        ]
        first_signal = signals.transact(
            protocol, lambda core: core.claim(limit=1, lease_seconds=10)
        )[0]
        assert not first_start.reconciliation_required and not first_signal.reconciliation_required
    before_start = starts.state(protocol, initial.json()["command_id"])
    before_signal = signals.state(protocol, message.json()["command_id"])
    accepted = cancel(protocol, initial.json()["case_id"])
    assert accepted.status_code == 202
    assert starts.state(protocol, initial.json()["command_id"]) == before_start
    assert signals.state(protocol, message.json()["command_id"]) == before_signal
    if claimed_before:
        assert starts.transact(protocol, lambda core: core.acknowledge(first_start))
        assert signals.transact(protocol, lambda core: core.unresolved(first_signal))
    else:
        assert starts.transact(protocol, lambda core: core.claim(limit=1, lease_seconds=10))[
            0
        ].reconciliation_required
        assert signals.transact(protocol, lambda core: core.claim(limit=1, lease_seconds=10))[
            0
        ].reconciliation_required
    command, payload, _, _ = messages.read_command(protocol, message.json()["command_id"])
    message_authority.rejected(protocol, command, payload, "denied")
    command, payload, _, _ = messages.read_command(protocol, initial.json()["command_id"])
    from types import SimpleNamespace

    domain = Domain(
        None,
        ContractRegistry(),
        b"",
        {},
        SimpleNamespace(recovery_generation=protocol.case_records["head"]["recovery_generation"]),
    )
    with protocol.database.connect(runtime=True) as db:
        intake.connections.scoped(db, protocol)
        with pytest.raises(CurrentAuthorityError) as error:
            resolve_pending_case_authority(
                db, domain, protocol.case_records["parsed_settings"], command, payload
            )
        assert error.value.outcome == "denied"
    assert protocol.client.get(accepted.headers["location"]).json()["status"] == "received"


@pytest.mark.parametrize(
    "mutation",
    ["fence", "binding", "generation", "scope", "receipt", "handoff", "command", "retry"],
)
def test_runtime_cannot_reset_fence_or_fabricate_resolution(protocol, mutation):
    initial = intake.create(protocol).json()
    accepted = cancel(protocol, initial["case_id"])
    assert accepted.status_code == 202
    before = snapshot(protocol)
    with (
        pytest.raises((CheckViolation, InsufficientPrivilege)),
        protocol.database.connect(runtime=True) as db,
    ):
        intake.connections.scoped(db, protocol)
        if mutation in {"fence", "generation", "scope"}:
            field, value = {
                "fence": ("admission_open", True),
                "generation": ("cancellation_generation", 0),
                "scope": ("case_id", "foreign"),
            }[mutation]
            db.execute(
                "UPDATE aep.case_fences SET record=jsonb_set(record,ARRAY[%s],%s) WHERE case_id=%s",
                (field, Jsonb(value), initial["case_id"]),
            )
        elif mutation == "binding":
            db.execute(
                "UPDATE aep.workflow_bindings SET record=jsonb_set(record,'{admission_open}','true') WHERE workflow_binding_id=%s",
                (initial["workflow_binding_id"],),
            )
        elif mutation in {"receipt", "handoff"}:
            table = "command_receipts" if mutation == "receipt" else "command_handoffs"
            field, value = ("status", "applied") if mutation == "receipt" else ("state", "notified")
            db.execute(
                "UPDATE aep."
                + table
                + " SET record=jsonb_set(record,ARRAY[%s],%s) WHERE command_id=%s",
                (field, Jsonb(value), accepted.json()["command"]["command_id"]),
            )
        elif mutation == "retry":
            db.execute(
                "UPDATE aep.idempotency_requests SET response='{}' WHERE tenant_id=%s AND operation='cancel_case'",
                (protocol.tenant,),
            )
        else:
            command, _, _, _ = messages.read_command(protocol, initial["command_id"])
            command = {
                **command,
                "command_id": "forbidden-command",
                "payload_ref": "forbidden-command",
                "sequence": 3,
                "kind": "message",
            }
            db.execute(
                "INSERT INTO aep.commands(tenant_id,application_project_id,command_id,workflow_binding_id,sequence,record) VALUES(%s,%s,%s,%s,3,%s)",
                (
                    protocol.tenant,
                    protocol.project,
                    command["command_id"],
                    initial["workflow_binding_id"],
                    Jsonb(command),
                ),
            )
    assert snapshot(protocol) == before


def test_cancel_handoff_failure_rolls_back_fence_sequence_and_retry(protocol):
    initial = intake.create(protocol).json()
    before = snapshot(protocol)
    with protocol.database.connect() as db:
        db.execute(
            "CREATE FUNCTION aep.reject_cancel_handoff() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF NEW.record->>'handoff_kind'='cancel' THEN RAISE EXCEPTION 'declared fixture fault'; END IF; RETURN NEW; END $$"
        )
        db.execute(
            "CREATE TRIGGER fixture_cancel_failure BEFORE INSERT ON aep.command_handoffs FOR EACH ROW EXECUTE FUNCTION aep.reject_cancel_handoff()"
        )
    try:
        assert cancel(protocol, initial["case_id"]).status_code == 500
        assert snapshot(protocol) == before
    finally:
        with protocol.database.connect() as db:
            db.execute("DROP TRIGGER fixture_cancel_failure ON aep.command_handoffs")
            db.execute("DROP FUNCTION aep.reject_cancel_handoff()")
    assert cancel(protocol, initial["case_id"]).status_code == 202


def test_later_login_replay_retains_original_cancel_actor_reference(relogin_protocol):
    protocol = relogin_protocol
    initial = intake.create(protocol).json()
    headers = protocol.headers(protocol.session)
    accepted = cancel(protocol, initial["case_id"], headers=headers)
    assert accepted.status_code == 202
    command_id = accepted.json()["command"]["command_id"]
    payload = messages.read_command(protocol, command_id)[1]
    messages.relogin(protocol, "cancellation-retry-login")
    retry = protocol.headers(protocol.session, headers["Idempotency-Key"])
    assert cancel(protocol, initial["case_id"], headers=retry).json() == accepted.json()
    assert messages.read_command(protocol, command_id)[1] == payload


@pytest.mark.parametrize("case_id", [None, "foreign-case"])
def test_canceled_relational_binding_cannot_hide_behind_json_case(protocol, case_id):
    initial = intake.create(protocol).json()
    assert cancel(protocol, initial["case_id"]).status_code == 202
    command, _, _, _ = messages.read_command(protocol, initial["command_id"])
    command = {
        **command,
        "command_id": "extra-cancel",
        "payload_ref": "extra-cancel",
        "sequence": 3,
        "kind": "cancel",
        "case_id": case_id,
    }
    before = snapshot(protocol)
    with pytest.raises(CheckViolation), protocol.database.connect(runtime=True) as db:
        intake.connections.scoped(db, protocol)
        db.execute(
            "INSERT INTO aep.commands(tenant_id,application_project_id,command_id,workflow_binding_id,sequence,record) VALUES(%s,%s,%s,%s,3,%s)",
            (
                protocol.tenant,
                protocol.project,
                command["command_id"],
                initial["workflow_binding_id"],
                Jsonb(command),
            ),
        )
    assert snapshot(protocol) == before


def test_fence_without_cancellation_journal_cannot_commit(protocol):
    initial = intake.create(protocol).json()
    before = snapshot(protocol)
    with pytest.raises(CheckViolation), protocol.database.connect(runtime=True) as db:
        intake.connections.scoped(db, protocol)
        db.execute(
            "UPDATE aep.case_fences SET record=record||%s WHERE case_id=%s",
            (
                Jsonb(
                    {
                        "cancel_requested": True,
                        "cancellation_generation": 1,
                        "effect_admission_generation": 1,
                        "admission_open": False,
                    }
                ),
                initial["case_id"],
            ),
        )
    assert snapshot(protocol) == before


def test_cancel_with_unpublished_registration_still_requires_current_authority(protocol):
    initial = intake.create(protocol).json()
    intake.change_record(
        protocol,
        "case_registration_heads",
        "head",
        lambda value: value.update(observation_id=None, observation_digest=None),
    )
    assert cancel(protocol, initial["case_id"]).status_code == 202


def test_permission_revocation_denies_cancel_receipt_and_retry(protocol):
    initial = intake.create(protocol).json()
    headers = protocol.headers(protocol.session)
    accepted = cancel(protocol, initial["case_id"], headers=headers)
    assert accepted.status_code == 202
    with protocol.database.connect() as db:
        intake.connections.scoped(db, protocol)
        db.execute(
            "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND application_project_id=%s AND role_id='user'",
            (protocol.tenant, protocol.project),
        )
    before = snapshot(protocol)
    assert cancel(protocol, initial["case_id"], headers=headers).status_code == 404
    assert protocol.client.get(accepted.headers["location"]).status_code == 404
    assert snapshot(protocol) == before


@pytest.mark.parametrize("first", ["message", "cancel"])
def test_message_cancel_race_obeys_case_lock_winner(protocol, first):
    initial = intake.create(protocol).json()
    operations = {"message": messages.message, "cancel": cancel}
    second = "cancel" if first == "message" else "message"
    with ThreadPoolExecutor(max_workers=2) as executor:
        with protocol.database.connect() as blocker:
            intake.connections.scoped(blocker, protocol)
            blocker.execute(
                "SELECT record FROM aep.case_fences WHERE case_id=%s FOR UPDATE",
                (initial["case_id"],),
            )
            one = executor.submit(operations[first], protocol, initial["case_id"])
            intake.connections.wait_for_blocker(protocol.database, blocker.info.backend_pid)
            first_pid = protocol.database.observe(
                "SELECT pid FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid))",
                (blocker.info.backend_pid,),
            )[0][0]
            two = executor.submit(operations[second], protocol, initial["case_id"])
            deadline = time.monotonic() + 5
            while (
                protocol.database.observe(
                    "SELECT count(*) FROM pg_stat_activity WHERE pid<>%s AND pg_blocking_pids(pid) && %s::integer[]",
                    (first_pid, [first_pid, blocker.info.backend_pid]),
                )[0][0]
                < 1
            ):
                assert time.monotonic() < deadline
                time.sleep(0.02)
        first_result, second_result = one.result(timeout=5), two.result(timeout=5)
    assert first_result.status_code == 202
    assert second_result.status_code == (202 if first == "message" else 409)
    assert protocol.database.observe(
        "SELECT sequence,record->>'kind' FROM aep.commands WHERE tenant_id=%s AND workflow_binding_id=%s ORDER BY sequence",
        (protocol.tenant, initial["workflow_binding_id"]),
    ) == (
        [(1, "create"), (2, "message"), (3, "cancel")]
        if first == "message"
        else [(1, "create"), (2, "cancel")]
    )


def cancel_role(protocol):
    grant(protocol, "tenant-administrator")
    session = protocol.client.get("/v1/session").json()
    response = protocol.client.post(
        f"/v1/tenants/{protocol.tenant}/access/roles",
        json={"name": "Case cancellation only", "scope": "project", "permissions": ["task.cancel"]},
        headers=protocol.headers(session),
    )
    assert response.status_code == 200
    return response.json()["role_id"]


def test_task_cancel_only_owner_can_admit_retry_and_read_status(protocol):
    initial = intake.create(protocol).json()
    role = cancel_role(protocol)
    grant(protocol, role, protocol.project)
    with protocol.database.connect() as db:
        intake.connections.scoped(db, protocol)
        db.execute(
            "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND application_project_id=%s AND role_id='user'",
            (protocol.tenant, protocol.project),
        )
    intake.prior.refresh_audience(protocol, intake.connections.scoped)
    protocol.session = protocol.client.get(
        "/v1/session", params={"application_project_id": protocol.project}
    ).json()
    permissions = protocol.session["project_permissions"]["permissions"]
    assert (
        "task.cancel" in permissions
        and "chat.use" not in permissions
        and "case.contribute" not in permissions
    )
    headers = protocol.headers(protocol.session)
    accepted = cancel(protocol, initial["case_id"], headers=headers)
    assert accepted.status_code == 202
    assert cancel(protocol, initial["case_id"], headers=headers).json() == accepted.json()
    assert protocol.client.get(accepted.headers["location"]).json() == accepted.json()["command"]


def test_shared_cancel_actor_has_own_receipt_and_membership_remains_required(
    shared_reader_protocol,
):
    protocol, reader, person, audience = shared_reader_protocol
    role = cancel_role(protocol)
    with protocol.database.connect() as db:
        intake.connections.scoped(db, protocol)
        group = db.execute(
            "SELECT group_id FROM aep.group_memberships WHERE tenant_id=%s AND user_id=%s AND group_id<>%s",
            (protocol.tenant, person, audience),
        ).fetchone()[0]
        db.execute(
            "INSERT INTO aep.role_assignments VALUES(%s,%s,%s,%s,%s,1)",
            (protocol.tenant, uuid.uuid4().hex, group, role, protocol.project),
        )
    intake.prior.refresh_audience(protocol, intake.connections.scoped)
    initial = intake.create(protocol).json()
    # The shared audience also inherited the fixture's broad user role. Retain
    # cancel for both actors, then remove that unrelated permission bundle.
    grant(protocol, role, protocol.project)
    with protocol.database.connect() as db:
        intake.connections.scoped(db, protocol)
        db.execute(
            "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND application_project_id=%s AND role_id='user'",
            (protocol.tenant, protocol.project),
        )
    intake.prior.refresh_audience(protocol, intake.connections.scoped)
    session = reader.get("/v1/session", params={"application_project_id": protocol.project}).json()
    permissions = session["project_permissions"]["permissions"]
    assert (
        "task.cancel" in permissions
        and "chat.use" not in permissions
        and "case.contribute" not in permissions
    )
    headers = protocol.headers(session)
    url = "/v1/cases/" + initial["case_id"] + "/cancel"
    body = {"generation": 1, "expected_objective_revision": 1, "reason": "Stop shared Case"}
    accepted = reader.post(url, json=body, headers=headers)
    assert accepted.status_code == 202
    assert reader.get(accepted.headers["location"]).json() == accepted.json()["command"]
    assert protocol.client.get(accepted.headers["location"]).status_code == 404
    with protocol.database.connect() as db:
        intake.connections.scoped(db, protocol)
        db.execute(
            "DELETE FROM aep.group_memberships WHERE tenant_id=%s AND group_id=%s AND user_id=%s",
            (protocol.tenant, audience, person),
        )
    intake.prior.refresh_audience(protocol, intake.connections.scoped)
    assert reader.post(url, json=body, headers=headers).status_code == 404
    assert reader.get(accepted.headers["location"]).status_code == 404


def test_cancel_blocks_new_case_application_tuple(protocol):
    initial = intake.create(protocol).json()
    candidate = application_storage.rows(protocol, initial)
    assert cancel(protocol, initial["case_id"]).status_code == 202
    before = snapshot(protocol)
    with pytest.raises(CheckViolation), protocol.database.connect() as db:
        application_storage.write(db, protocol, candidate)
    assert snapshot(protocol) == before


def test_actual_foreign_tenant_case_is_not_disclosed(protocol, database):
    with intake.connections.prepared_connection_protocol(database) as other:
        intake.prior.prepare(other, intake.connections.fixture, intake.connections.scoped)
        assert other.tenant != protocol.tenant
        initial = intake.create(other).json()
        before = snapshot(other)
        assert cancel(protocol, initial["case_id"]).status_code == 404
        assert snapshot(other) == before


def test_two_cancel_commands_cannot_commit_one_fence(protocol):
    initial = intake.create(protocol).json()
    before = snapshot(protocol)
    with protocol.database.connect() as db:
        db.execute("""CREATE FUNCTION aep.duplicate_cancel() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE id text; receipt jsonb;
        BEGIN
          IF NEW.record->>'kind'='cancel' AND NEW.command_id<>'duplicate-cancel' THEN
            id='duplicate-cancel';
            INSERT INTO aep.commands(tenant_id,application_project_id,command_id,workflow_binding_id,sequence,record)
              VALUES(NEW.tenant_id,NEW.application_project_id,id,NEW.workflow_binding_id,NEW.sequence+1,
                NEW.record||jsonb_build_object('command_id',id,'payload_ref',id,'sequence',NEW.sequence+1));
            receipt=jsonb_build_object('schema_version',1,'command_id',id,'case_id',NEW.record->'case_id',
              'generation',1,'run_id',NULL,'workflow_binding_id',NEW.workflow_binding_id,'sequence',NEW.sequence+1,
              'status','received','projection_version',0);
            INSERT INTO aep.command_receipts(tenant_id,application_project_id,command_id,record)
              VALUES(NEW.tenant_id,NEW.application_project_id,id,receipt);
          END IF;
          RETURN NEW;
        END $$""")
        db.execute(
            "CREATE TRIGGER fixture_duplicate_cancel AFTER INSERT ON aep.commands FOR EACH ROW EXECUTE FUNCTION aep.duplicate_cancel()"
        )
    try:
        assert cancel(protocol, initial["case_id"]).status_code == 500
        assert snapshot(protocol) == before
    finally:
        with protocol.database.connect() as db:
            db.execute("DROP TRIGGER fixture_duplicate_cancel ON aep.commands")
            db.execute("DROP FUNCTION aep.duplicate_cancel()")
    assert cancel(protocol, initial["case_id"]).status_code == 202
