"""Actual message HTTP/journal checks; no Signal delivery or workflow application."""

import copy
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pytest
from psycopg.errors import CheckViolation, InsufficientPrivilege
from psycopg.types.json import Jsonb
from tests.integration.backend import test_case_intake as intake

from ai_support.cases.authority import sha
from ai_support.cases.contracts import CaseWorkflowRegistration, load_case_intake_settings
from ai_support.contracts import canonical_json

database = intake.database
connection_protocol = intake.connection_protocol
protocol = intake.protocol
pytestmark = pytest.mark.local_network


def assert_custody(protocol, before, phase, expected_append=()):
    after = protocol.custody.observations()
    intake.connections.observe_owned(
        "case-message-custody",
        phase=phase,
        before=before,
        after=after,
        expected_append=expected_append,
    )
    assert after == (*before, *expected_append)
    return after


@pytest.fixture
def relogin_protocol(database):
    # Re-login resolves the declared client Secret; Case operations must not.
    with intake.connections.prepared_connection_protocol(database) as result:
        before = assert_custody(
            result,
            (),
            "initial-login-and-connection-setup",
            (("GET", f"/api/v1/namespaces/{result.custody.namespace}/secrets/client", 200),),
        )
        intake.prior.prepare(result, intake.connections.fixture, intake.connections.scoped)
        assert_custody(result, before, "case-fixture-setup")
        yield result


def relogin(protocol, phase):
    before = protocol.custody.observations()
    assert protocol.login()[0].status_code == 303
    after = assert_custody(
        protocol,
        before,
        phase,
        (("GET", f"/api/v1/namespaces/{protocol.custody.namespace}/secrets/client", 200),),
    )
    protocol.session = protocol.client.get(
        "/v1/session", params={"application_project_id": protocol.project}
    ).json()
    return assert_custody(protocol, after, phase + "-session")


def counts(protocol):
    return {
        **intake.counts(protocol),
        **{
            table: protocol.database.observe(
                f"SELECT count(*) FROM aep.{table} WHERE tenant_id=%s", (protocol.tenant,)
            )[0][0]
            for table in (
                "case_application_heads",
                "case_transitions",
                "case_projections",
                "case_events",
            )
        },
    }


def message(protocol, case_id, *, headers=None, value=None):
    return protocol.client.post(
        "/v1/cases/" + case_id + "/messages",
        json=value
        or {"message": "Additional evidence", "generation": 1, "expected_objective_revision": 1},
        headers=headers or protocol.headers(protocol.session),
    )


def read_command(protocol, identity):
    return protocol.database.observe(
        "SELECT c.record,i.record,i.canonical_bytes,h.record FROM aep.commands c "
        "JOIN aep.command_inputs i USING(tenant_id,application_project_id,command_id) "
        "JOIN aep.command_handoffs h USING(tenant_id,application_project_id,command_id) "
        "WHERE c.tenant_id=%s AND c.command_id=%s",
        (protocol.tenant, identity),
    )[0]


def test_actual_message_before_initialization_and_later_login_retry(relogin_protocol):
    protocol = relogin_protocol
    custody_before = protocol.custody.observations()
    created = intake.create(protocol, source="case-source")
    assert created.status_code == 202
    initial, original, _, _ = read_command(protocol, created.json()["command_id"])
    assert_custody(protocol, custody_before, "case-create")
    custody_before = relogin(protocol, "contributor-login")
    headers = protocol.headers(protocol.session)
    before = counts(protocol)
    response = message(protocol, initial["case_id"], headers=headers)
    assert response.status_code == 202, response.text
    receipt = response.json()
    assert (
        receipt["sequence"] == 2 and receipt["status"] == "received" and receipt["run_id"] is None
    )
    command, payload, raw, handoff = read_command(protocol, receipt["command_id"])
    assert (
        command["kind"] == "message"
        and command["workflow_binding_id"] == initial["workflow_binding_id"]
    )
    assert len(payload) == 13 and payload["source_operation"] == "messages_case"
    assert bytes(raw) == canonical_json(payload) and command["payload_digest"] == sha(payload)
    assert (
        payload["initiating_authority"]["session_hash"]
        != original["initiating_authority"]["session_hash"]
    )
    assert set(payload["initiating_authority"]) == set(original["initiating_authority"])
    assert handoff == {
        "state": "pending",
        "workflow_binding_id": initial["workflow_binding_id"],
        "command_id": receipt["command_id"],
        "sequence": 2,
        "handoff_kind": "signal",
    }
    after = counts(protocol)
    for table in before:
        assert after[table] == before[table] + int(
            table
            in {
                "commands",
                "command_inputs",
                "command_receipts",
                "command_handoffs",
                "idempotency_requests",
            }
        )
    assert protocol.client.get(response.headers["location"]).json() == receipt
    assert protocol.client.get(created.headers["location"]).json()["status"] == "received"
    case = protocol.client.get("/v1/cases/" + initial["case_id"]).json()
    assert (
        case["phase"] == "received" and case["projection_version"] == 0 and case["run_id"] is None
    )
    assert message(protocol, initial["case_id"], headers=headers).json() == receipt
    assert (
        message(
            protocol,
            initial["case_id"],
            headers=headers,
            value={"message": "Changed", "generation": 1, "expected_objective_revision": 1},
        ).status_code
        == 409
    )
    assert_custody(protocol, custody_before, "message-admission-and-retries")
    # A new login is current authority for retry, never a replacement for the saved reference.
    custody_before = relogin(protocol, "retry-login")
    retry = protocol.headers(protocol.session, headers["Idempotency-Key"])
    assert message(protocol, initial["case_id"], headers=retry).json() == receipt
    assert read_command(protocol, receipt["command_id"])[1] == payload
    assert_custody(protocol, custody_before, "later-login-retry")


def test_concurrent_exact_messages_commit_one_gap_free_command(protocol):
    created = intake.create(protocol).json()
    headers = protocol.headers(protocol.session)
    with ThreadPoolExecutor(max_workers=2) as executor:
        replies = list(
            executor.map(lambda _: message(protocol, created["case_id"], headers=headers), range(2))
        )
    assert [reply.status_code for reply in replies] == [202, 202]
    assert replies[0].json() == replies[1].json()
    assert protocol.database.observe(
        "SELECT sequence FROM aep.commands WHERE tenant_id=%s AND workflow_binding_id=%s ORDER BY sequence",
        (protocol.tenant, created["workflow_binding_id"]),
    ) == [(1,), (2,)]
    assert message(protocol, created["case_id"]).json()["sequence"] == 3


def test_exact_retry_precedes_seal_and_head_denial_but_new_message_does_not(protocol):
    created = intake.create(protocol).json()
    headers = protocol.headers(protocol.session)
    accepted = message(protocol, created["case_id"], headers=headers)
    assert accepted.status_code == 202
    with protocol.database.connect() as db:
        intake.connections.scoped(db, protocol)
        db.execute(
            "UPDATE aep.case_fences SET record=jsonb_set(record,'{admission_open}','false') WHERE case_id=%s",
            (created["case_id"],),
        )
    intake.change_record(
        protocol,
        "case_registration_heads",
        "head",
        lambda value: value.update(observation_id=None, observation_digest=None),
    )
    before = intake.counts(protocol)
    assert message(protocol, created["case_id"], headers=headers).json() == accepted.json()
    assert protocol.client.get(accepted.headers["location"]).json() == accepted.json()
    assert message(protocol, created["case_id"]).status_code == 409
    assert intake.counts(protocol) == before


@pytest.mark.parametrize("lock", ["case_fences", "workflow_bindings"])
def test_current_contributor_expiry_after_case_or_binding_wait_rolls_back(protocol, lock):
    created = intake.create(protocol).json()
    key = "case_id" if lock == "case_fences" else "workflow_binding_id"
    with protocol.database.connect() as db:
        intake.connections.scoped(db, protocol)
        db.execute(
            "UPDATE aep.sessions SET expires_at=clock_timestamp()+interval '1 second' WHERE tenant_id=%s",
            (protocol.tenant,),
        )
    before = intake.counts(protocol)
    with ThreadPoolExecutor(max_workers=1) as executor:
        with protocol.database.connect() as blocker:
            intake.connections.scoped(blocker, protocol)
            blocker.execute(
                "SELECT record FROM aep." + lock + " WHERE " + key + "=%s FOR UPDATE",
                (created[key],),
            )
            future = executor.submit(message, protocol, created["case_id"])
            intake.connections.wait_for_blocker(protocol.database, blocker.info.backend_pid)
            time.sleep(1.05)
        assert future.result(timeout=5).status_code == 401
    assert intake.counts(protocol) == before


def test_current_source_revocation_denies_message_and_saved_receipt(protocol):
    created = intake.create(protocol, source="case-source").json()
    headers = protocol.headers(protocol.session)
    accepted = message(protocol, created["case_id"], headers=headers)
    assert accepted.status_code == 202
    intake.change_record(
        protocol,
        "case_source_grants",
        "principal_grant",
        lambda value: value.update(revoked_at=datetime.now(UTC).isoformat()),
    )
    before = intake.counts(protocol)
    assert message(protocol, created["case_id"], headers=headers).status_code == 404
    assert message(protocol, created["case_id"]).status_code == 404
    assert protocol.client.get(accepted.headers["location"]).status_code == 404
    assert intake.counts(protocol) == before


def test_migration32_message_guards_and_existing_runtime_privileges(protocol):
    created = intake.create(protocol).json()
    accepted = message(protocol, created["case_id"])
    assert accepted.status_code == 202
    command, payload, _, _ = read_command(protocol, accepted.json()["command_id"])
    for fault in ("extra", "reference", "binding", "digest"):
        changed = copy.deepcopy(payload)
        if fault == "extra":
            changed["unexpected"] = True
        if fault == "reference":
            changed["initiating_authority"]["principal_id"] = "another-person"
        new_id = "invalid-message-" + fault
        envelope = {
            **command,
            "command_id": new_id,
            "payload_ref": new_id,
            "sequence": 3,
            "payload_digest": sha(changed),
        }
        if fault == "binding":
            envelope["case_id"] = "another-case"
        if fault == "digest":
            envelope["payload_digest"] = "f" * 64
        with pytest.raises(CheckViolation), protocol.database.connect() as db:
            intake.connections.scoped(db, protocol)
            db.execute(
                "INSERT INTO aep.commands(tenant_id,application_project_id,command_id,workflow_binding_id,sequence,record) VALUES(%s,%s,%s,%s,3,%s)",
                (
                    protocol.tenant,
                    protocol.project,
                    new_id,
                    command["workflow_binding_id"],
                    Jsonb(envelope),
                ),
            )
            db.execute(
                "INSERT INTO aep.command_inputs(tenant_id,application_project_id,command_id,input_kind,record,canonical_bytes) VALUES(%s,%s,%s,'case_message',%s,%s)",
                (
                    protocol.tenant,
                    protocol.project,
                    new_id,
                    Jsonb(changed),
                    canonical_json(changed),
                ),
            )
    with pytest.raises(InsufficientPrivilege), protocol.database.connect(runtime=True) as db:
        intake.connections.scoped(db, protocol)
        db.execute(
            "UPDATE aep.command_inputs SET record=record WHERE command_id=%s",
            (command["command_id"],),
        )
    assert protocol.database.observe(
        "SELECT version FROM aep.application_migrations WHERE version=32"
    ) == [(32,)]


def test_closed_message_body_csrf_and_stale_requests_do_not_mutate(protocol):
    created = intake.create(protocol).json()
    before = intake.counts(protocol)
    value = {"message": "More", "generation": 1, "expected_objective_revision": 1}
    assert (
        message(protocol, created["case_id"], value={**value, "agent_id": "forbidden"}).status_code
        == 422
    )
    assert (
        message(protocol, created["case_id"], value={**value, "generation": 2}).status_code == 409
    )
    assert (
        message(
            protocol, created["case_id"], value={**value, "expected_objective_revision": 2}
        ).status_code
        == 409
    )
    headers = {**protocol.headers(protocol.session), "X-CSRF-Token": "wrong"}
    assert message(protocol, created["case_id"], headers=headers).status_code == 403
    assert intake.counts(protocol) == before


def test_signal_handoff_failure_rolls_back_message_sequence_and_retry(protocol):
    created = intake.create(protocol).json()
    before = intake.counts(protocol)
    with protocol.database.connect() as db:
        db.execute(
            "CREATE FUNCTION aep.reject_message_handoff() RETURNS trigger LANGUAGE plpgsql AS $$ "
            "BEGIN IF NEW.record->>'handoff_kind'='signal' THEN RAISE EXCEPTION 'fixture fault'; END IF; "
            "RETURN NEW; END $$"
        )
        db.execute(
            "CREATE TRIGGER fixture_message_failure BEFORE INSERT ON aep.command_handoffs "
            "FOR EACH ROW EXECUTE FUNCTION aep.reject_message_handoff()"
        )
    try:
        assert message(protocol, created["case_id"]).status_code == 500
        assert intake.counts(protocol) == before
        assert protocol.database.observe(
            "SELECT record->'next_sequence' FROM aep.workflow_bindings WHERE tenant_id=%s AND workflow_binding_id=%s",
            (protocol.tenant, created["workflow_binding_id"]),
        ) == [(2,)]
    finally:
        with protocol.database.connect() as db:
            db.execute("DROP TRIGGER fixture_message_failure ON aep.command_handoffs")
            db.execute("DROP FUNCTION aep.reject_message_handoff()")


@pytest.fixture
def bounded_protocol(connection_protocol, monkeypatch):
    # The declared predecessor capacity is installed before the API is configured
    # and before any Case operation. No journal/application state is pre-satisfied.
    original = intake.prior.predecessor_records

    def bounded(**kwargs):
        records = original(**kwargs)
        registration = records["settings"]["registrations"][0]
        registration.update(max_pending_commands=3, reserved_control_commands=1)
        records["observation"]["registration_digest"] = CaseWorkflowRegistration.from_mapping(
            registration
        ).digest
        records["head"]["observation_digest"] = sha(records["observation"])
        records["parsed_settings"] = load_case_intake_settings(
            records["settings"], records["deployment_profile"], records["environment_id"]
        )
        return records

    monkeypatch.setattr(intake.prior, "predecessor_records", bounded)
    intake.prior.prepare(connection_protocol, intake.connections.fixture, intake.connections.scoped)
    yield connection_protocol


def test_initial_command_and_message_share_normal_capacity(bounded_protocol):
    protocol = bounded_protocol
    created = intake.create(protocol).json()
    assert message(protocol, created["case_id"]).status_code == 202
    before = intake.counts(protocol)
    assert message(protocol, created["case_id"]).status_code == 429
    assert intake.counts(protocol) == before
    assert protocol.database.observe(
        "SELECT record->'next_sequence' FROM aep.workflow_bindings WHERE tenant_id=%s AND workflow_binding_id=%s",
        (protocol.tenant, created["workflow_binding_id"]),
    ) == [(3,)]
