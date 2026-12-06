"""Pending-message reads on real PostgreSQL; no authenticated worker/application claim."""

import copy
import hashlib
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from tests.integration.backend import test_case_messages as messages
from tests.integration.backend.test_session_revocation import waiting_pid

from ai_support.cases.message_authority import resolve_pending_message_authority
from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.domain import CurrentAuthorityError, Domain

intake = messages.intake
database = intake.database
connection_protocol = intake.connection_protocol
protocol = intake.protocol
relogin_protocol = messages.relogin_protocol
shared_reader_protocol = intake.shared_reader_protocol
pytestmark = pytest.mark.local_network


def business(protocol):
    """Independent complete business-row comparison, separate from auth fixtures."""
    return {
        table: hashlib.sha256(
            canonical_json(
                [
                    row[0]
                    for row in protocol.database.observe(
                        f"SELECT to_jsonb(t) FROM aep.{table} t WHERE tenant_id=%s ORDER BY to_jsonb(t)::text",
                        (protocol.tenant,),
                    )
                ]
            )
        ).hexdigest()
        for table in (
            "cases",
            "case_intakes",
            "case_messages",
            "case_fences",
            "workflow_bindings",
            "commands",
            "command_inputs",
            "command_receipts",
            "command_handoffs",
            "case_application_heads",
            "case_transitions",
            "case_projections",
            "case_events",
            "agent_definitions",
            "idempotency_requests",
        )
    }


def received(protocol, *, source=None):
    created = intake.create(protocol, source=source)
    assert created.status_code == 202
    accepted = messages.message(protocol, created.json()["case_id"])
    assert accepted.status_code == 202
    command, payload, raw, _ = messages.read_command(protocol, accepted.json()["command_id"])
    assert bytes(raw) == canonical_json(payload)
    return command, payload


def resolve(protocol, command, payload, *, project=None):
    # The component uses no session token, public-session formatter or credential
    # store. Ordinary login/admission produced the original stored reference.
    domain = Domain(
        None,
        ContractRegistry(),
        b"",
        {},
        SimpleNamespace(recovery_generation=protocol.case_records["head"]["recovery_generation"]),
    )
    with protocol.database.connect(runtime=True) as db:
        intake.connections.scoped(db, protocol, project=project)
        db.execute("SET LOCAL statement_timeout='12s'")
        # Caller-owned transaction/fences, not worker authentication. Keep the
        # tenant authority guard ahead of the documented Case/binding order.
        db.execute(
            "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR SHARE", (protocol.tenant,)
        )
        for table, key, identity in (
            ("case_fences", "case_id", command["case_id"]),
            ("workflow_bindings", "workflow_binding_id", command["workflow_binding_id"]),
        ):
            db.execute(
                f"SELECT record FROM aep.{table} WHERE tenant_id=%s AND application_project_id=%s AND {key}=%s FOR UPDATE",
                (protocol.tenant, project or protocol.project, identity),
            ).fetchone()
        return resolve_pending_message_authority(
            db, domain, protocol.case_records["parsed_settings"], command, payload
        )


def rejected(protocol, command, payload, outcome, **kwargs):
    before = business(protocol)
    custody = protocol.custody.observations()
    with pytest.raises(CurrentAuthorityError) as error:
        resolve(protocol, command, payload, **kwargs)
    assert error.value.outcome == outcome
    assert business(protocol) == before
    assert protocol.custody.observations() == custody


@pytest.mark.parametrize("source", [None, "case-source"], ids=["source-absent", "source-present"])
def test_actual_original_contributor_observations_preserve_all_business_records(protocol, source):
    command, payload = received(protocol, source=source)
    before = business(protocol)
    custody = protocol.custody.observations()
    observed = resolve(protocol, command, payload)
    assert (
        observed.current_project_authority.current_session.session_id
        == payload["initiating_authority"]["session_hash"]
    )
    assert observed.source_context.record == payload["source_context"]
    assert business(protocol) == before
    assert protocol.custody.observations() == custody


def test_actual_later_login_cannot_replace_revoked_original_message_session(relogin_protocol):
    protocol = relogin_protocol
    command, payload = received(protocol)
    original = payload["initiating_authority"]["session_hash"]
    messages.relogin(protocol, "message-authority-later-login")
    # A declared authority mutation, before the resolver criterion. The new login
    # is healthy but must not replace the contributor reference in this command.
    with protocol.database.connect() as db:
        intake.connections.scoped(db, protocol)
        db.execute(
            "UPDATE aep.sessions SET revoked=true WHERE tenant_id=%s AND session_hash=%s",
            (protocol.tenant, original),
        )
    assert protocol.client.get("/v1/session").status_code == 200
    rejected(protocol, command, payload, "denied")
    assert messages.read_command(protocol, command["command_id"])[1] == payload


@pytest.mark.parametrize("record", ["principal_grant", "audience_grant"])
def test_actual_source_revocation_is_observed_without_settling_received_message(protocol, record):
    command, payload = received(protocol, source="case-source")
    intake.change_record(
        protocol,
        "case_source_grants",
        record,
        lambda value: value.update(revoked_at=datetime.now(UTC).isoformat()),
    )
    rejected(protocol, command, payload, "denied")


def test_actual_source_retarget_is_unavailable_even_if_new_source_is_revoked(protocol):
    command, payload = received(protocol, source="case-source")

    def retarget(value):
        value["source_reference"]["object_id"] = "different-object"
        value["revoked_at"] = datetime.now(UTC).isoformat()

    intake.change_record(protocol, "case_source_bindings", "binding", retarget)
    rejected(protocol, command, payload, "unavailable")


def test_actual_missing_current_registration_is_unavailable(protocol):
    command, payload = received(protocol)
    intake.change_record(
        protocol,
        "case_registration_heads",
        "head",
        lambda value: value.update(observation_id=None, observation_digest=None),
    )
    rejected(protocol, command, payload, "unavailable")


def test_actual_wrong_project_scope_cannot_observe_received_input(protocol):
    command, payload = received(protocol)
    rejected(protocol, command, payload, "unavailable", project="different-project")


def test_actual_shared_contributor_removal_preserves_permission_but_denies_case(
    shared_reader_protocol,
):
    protocol, reader, person, audience = shared_reader_protocol
    # This fixture already has a distinct project group, so removing audience
    # membership must not be mistaken for losing the project contribution role.
    with protocol.database.connect() as db:
        intake.connections.scoped(db, protocol)
        group = db.execute(
            "SELECT a.group_id FROM aep.role_assignments a JOIN aep.group_memberships m USING(tenant_id,group_id) "
            "WHERE a.tenant_id=%s AND a.application_project_id=%s AND m.user_id=%s AND a.role_id='project-viewer'",
            (protocol.tenant, protocol.project, person),
        ).fetchone()[0]
        db.execute(
            "INSERT INTO aep.role_assignments VALUES (%s,%s,%s,'user',%s,1)",
            (protocol.tenant, uuid.uuid4().hex, group, protocol.project),
        )
    intake.prior.refresh_audience(protocol, intake.connections.scoped)
    created = intake.create(protocol)
    assert created.status_code == 202
    session = reader.get("/v1/session", params={"application_project_id": protocol.project}).json()
    accepted = reader.post(
        "/v1/cases/" + created.json()["case_id"] + "/messages",
        json={"message": "Shared contribution", "generation": 1, "expected_objective_revision": 1},
        headers=protocol.headers(session),
    )
    assert accepted.status_code == 202
    command, payload, _, _ = messages.read_command(protocol, accepted.json()["command_id"])
    assert command["principal_id"] == person
    assert (
        resolve(protocol, command, payload).current_project_authority.current_session.principal_id
        == person
    )
    with protocol.database.connect() as db:
        intake.connections.scoped(db, protocol)
        db.execute(
            "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR UPDATE", (protocol.tenant,)
        )
        db.execute(
            "DELETE FROM aep.group_memberships WHERE tenant_id=%s AND group_id=%s AND user_id=%s",
            (protocol.tenant, audience, person),
        )
    intake.prior.refresh_audience(protocol, intake.connections.scoped)
    current = reader.get("/v1/session", params={"application_project_id": protocol.project}).json()
    assert {"chat.use", "case.contribute"} <= set(current["project_permissions"]["permissions"])
    rejected(protocol, command, payload, "denied")


def test_actual_original_deadline_expires_while_session_lock_is_held(protocol):
    # Finite original expiry is set before admission. No clock, resolver or
    # accepted command is patched during the criterion.
    with protocol.database.connect() as db:
        intake.connections.scoped(db, protocol)
        db.execute(
            "UPDATE aep.sessions SET expires_at=clock_timestamp()+interval '5 seconds' "
            "WHERE tenant_id=%s AND principal_id=%s AND NOT revoked",
            (protocol.tenant, protocol.person),
        )
    command, payload = received(protocol)
    before = business(protocol)
    custody = protocol.custody.observations()
    original = payload["initiating_authority"]["session_hash"]
    with ThreadPoolExecutor(max_workers=1) as workers:
        with protocol.database.connect() as blocker:
            intake.connections.scoped(blocker, protocol)
            blocker.execute(
                "SELECT session_hash FROM aep.sessions WHERE tenant_id=%s AND session_hash=%s FOR UPDATE",
                (protocol.tenant, original),
            ).fetchone()
            future = workers.submit(resolve, protocol, command, copy.deepcopy(payload))
            try:
                assert (
                    waiting_pid(protocol.database, blocker.info.backend_pid, future=future)
                    is not None
                )
                deadline = time.monotonic() + 8
                while not protocol.database.observe(
                    "SELECT clock_timestamp()>=%s::timestamptz", (command["deadline"],)
                )[0][0]:
                    assert time.monotonic() < deadline
                    time.sleep(0.02)
                assert not future.done()
            finally:
                blocker.rollback()
        with pytest.raises(CurrentAuthorityError) as error:
            future.result(timeout=10)
        assert error.value.outcome == "expired"
    assert business(protocol) == before
    assert protocol.custody.observations() == custody
