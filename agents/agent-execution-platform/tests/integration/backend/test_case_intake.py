"""Actual HTTPS/PG intake consuming declared prior authority, never publishing it."""

import copy
import hashlib
import importlib.util
import json
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from psycopg import sql
from psycopg.errors import CheckViolation, InsufficientPrivilege

from ai_support.cases.authority import CaseAuthority
from ai_support.contracts import ContractRegistry, canonical_json

ROOT = Path(__file__).parents[3]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


connections = load(
    "case_connection_fixture", Path(__file__).with_name("test_credential_connections.py")
)
prior = load("case_predecessors", ROOT / "tests/fixtures/case_intake.py")
database = connections.database
connection_protocol = connections.protocol
pytestmark = pytest.mark.local_network


@pytest.fixture
def protocol(connection_protocol):
    prior.prepare(connection_protocol, connections.fixture, connections.scoped)
    yield connection_protocol


def create(protocol, *, source=None, headers=None, message="A ticket without agent execution"):
    value = {"application_project_id": protocol.project, "message": message}
    if source is not None:
        value["source_binding_id"] = source
    return protocol.client.post(
        "/v1/cases", json=value, headers=headers or protocol.headers(protocol.session)
    )


def counts(protocol):
    return {
        table: protocol.database.observe(
            f"SELECT count(*) FROM aep.{table} WHERE tenant_id=%s", (protocol.tenant,)
        )[0][0]
        for table in (
            "cases",
            "case_messages",
            "case_intakes",
            "case_fences",
            "workflow_bindings",
            "commands",
            "command_inputs",
            "command_receipts",
            "command_handoffs",
            "agent_definitions",
            "credential_connections",
            "model_credentials",
            "idempotency_requests",
        )
    }


def change_record(protocol, table, name, change):
    value = copy.deepcopy(protocol.case_records[name])
    value["revision"] += 1
    change(value)
    with protocol.database.connect() as db:
        connections.scoped(db, protocol)
        prior.publish_record(db, table, value, replace=True)
    protocol.case_records[name] = value


@pytest.mark.parametrize("source", [None, "case-source"])
def test_actual_create_reload_receipt_exact_retry_and_no_execution(protocol, source):
    before = counts(protocol)
    custody = protocol.custody.observations()
    headers = protocol.headers(protocol.session)
    response = create(protocol, source=source, headers=headers)
    assert response.status_code == 202, response.text
    receipt = response.json()
    assert receipt["status"] == "received" and receipt["run_id"] is None
    assert protocol.client.get(response.headers["location"]).json() == receipt
    case = protocol.client.get("/v1/cases/" + receipt["case_id"])
    assert case.status_code == 200
    assert case.json()["phase"] == "received"
    assert case.json()["run_id"] is None and case.json()["investigation_command_id"] is None
    assert case.json()["delivery_status"] == "not_requested"
    assert create(protocol, source=source, headers=headers).json() == receipt
    assert (
        create(protocol, source=source, headers=headers, message="Different intent").status_code
        == 409
    )
    after = counts(protocol)
    for table in before:
        assert after[table] == before[table] + (
            0
            if table in {"agent_definitions", "credential_connections", "model_credentials"}
            else 1
        )
    assert protocol.custody.observations() == custody
    with protocol.database.connect() as db:
        connections.scoped(db, protocol)
        command, payload, raw = db.execute(
            "SELECT c.record,i.record,i.canonical_bytes FROM aep.commands c "
            "JOIN aep.command_inputs i USING(tenant_id,application_project_id,command_id) WHERE command_id=%s",
            (receipt["command_id"],),
        ).fetchone()
        assert bytes(raw) == canonical_json(payload)
        assert command["payload_digest"] == hashlib.sha256(bytes(raw)).hexdigest()
        assert command["kind"] == "create" and command["sequence"] == 1
        assert payload["request"]["message"] == "A ticket without agent execution"
        assert (payload["source_context"]["source_binding"] is None) == (source is None)
        assert (
            db.execute(
                "SELECT record->>'message' FROM aep.case_messages WHERE case_id=%s",
                (receipt["case_id"],),
            ).fetchone()[0]
            == payload["request"]["message"]
        )
        assert db.execute(
            "SELECT record->>'next_sequence' FROM aep.workflow_bindings WHERE workflow_binding_id=%s",
            (receipt["workflow_binding_id"],),
        ).fetchone() == ("2",)


def test_intake_disabled_keeps_authorized_history_but_refuses_new_intent(protocol):
    headers = protocol.headers(protocol.session)
    created = create(protocol, headers=headers, source="case-source")
    assert created.status_code == 202
    change_record(
        protocol,
        "case_registration_heads",
        "head",
        lambda value: value.update(observation_id=None, observation_digest=None),
    )
    before = counts(protocol)
    assert create(protocol, headers=headers, source="case-source").json() == created.json()
    assert protocol.client.get(created.headers["location"]).status_code == 200
    assert protocol.client.get("/v1/cases/" + created.json()["case_id"]).status_code == 200
    assert create(protocol).status_code == 503
    assert counts(protocol) == before


@pytest.mark.parametrize(
    "name,table,change",
    [
        ("principal_grant", "case_source_grants", {"revoked_at": "2026-01-01T00:00:00+00:00"}),
        ("audience_grant", "case_source_grants", {"revoked_at": "2026-01-01T00:00:00+00:00"}),
        ("audience_grant", "case_source_grants", {"member_grants": []}),
        ("principal_grant", "case_source_grants", {"corpus_id": "not-approved"}),
        ("principal_grant", "case_source_grants", {"expires_at": "2026-01-01T00:00:00+00:00"}),
        ("binding", "case_source_bindings", {"revoked_at": "2026-01-01T00:00:00+00:00"}),
        ("audience", "case_audience_projections", {"recovery_generation": "other-recovery"}),
    ],
)
def test_current_source_authority_is_required_before_new_and_historical_results(
    protocol, name, table, change
):
    headers = protocol.headers(protocol.session)
    created = create(protocol, headers=headers, source="case-source")
    assert created.status_code == 202
    change_record(protocol, table, name, lambda value: value.update(change))
    before = counts(protocol)
    assert create(protocol, headers=headers, source="case-source").status_code == 404
    assert protocol.client.get(created.headers["location"]).status_code == 404
    assert protocol.client.get("/v1/cases/" + created.json()["case_id"]).status_code == 404
    assert create(protocol, source="case-source").status_code == 404
    assert counts(protocol) == before


def test_concurrent_same_intent_creates_one_start_identity(protocol):
    headers = protocol.headers(protocol.session)
    before = counts(protocol)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: create(protocol, headers=headers), range(2)))
    assert [r.status_code for r in results] == [202, 202]
    assert results[0].json() == results[1].json()
    assert counts(protocol)["cases"] == before["cases"] + 1
    assert counts(protocol)["command_handoffs"] == before["command_handoffs"] + 1


@pytest.mark.parametrize("key", ["too-short", "." * 16, "~" * 16, "a" * 129])
def test_exact_retry_key_grammar_precedes_any_case_effect(protocol, key):
    before = counts(protocol)
    headers = protocol.headers(protocol.session)
    headers["Idempotency-Key"] = key
    assert create(protocol, headers=headers).status_code == 400
    assert counts(protocol) == before


def test_closed_body_duplicate_key_csrf_and_project_scope(protocol):
    before = counts(protocol)
    headers = protocol.headers(protocol.session)
    value = {
        "application_project_id": protocol.project,
        "message": "Ticket",
        "agent_id": "forbidden",
    }
    assert protocol.client.post("/v1/cases", json=value, headers=headers).status_code == 422
    value.pop("agent_id")
    duplicated = list(headers.items()) + [("Idempotency-Key", "another-key-123456")]
    assert protocol.client.post("/v1/cases", json=value, headers=duplicated).status_code == 400
    assert (
        protocol.client.post(
            "/v1/cases", json=value, headers={**headers, "X-CSRF-Token": "wrong"}
        ).status_code
        == 403
    )
    value["application_project_id"] = "foreign-project"
    assert protocol.client.post("/v1/cases", json=value, headers=headers).status_code == 404
    assert counts(protocol) == before


def test_handoff_failure_rolls_back_all_product_rows_and_retry_receipt(protocol):
    before = counts(protocol)
    with protocol.database.connect() as db:
        db.execute(
            "CREATE FUNCTION aep.reject_case_handoff() RETURNS trigger LANGUAGE plpgsql AS $$ "
            "BEGIN IF NEW.record->>'handoff_kind'='start' THEN RAISE EXCEPTION 'fixture fault'; END IF; "
            "RETURN NEW; END $$"
        )
        db.execute(
            "CREATE TRIGGER fixture_case_failure BEFORE INSERT ON aep.command_handoffs "
            "FOR EACH ROW EXECUTE FUNCTION aep.reject_case_handoff()"
        )
    try:
        assert create(protocol).status_code == 500
        assert counts(protocol) == before
    finally:
        with protocol.database.connect() as db:
            db.execute("DROP TRIGGER fixture_case_failure ON aep.command_handoffs")
            db.execute("DROP FUNCTION aep.reject_case_handoff()")


def test_runtime_cannot_publish_authority_or_mutate_initial_case(protocol):
    result = create(protocol)
    assert result.status_code == 202
    with protocol.database.connect(runtime=True) as db:
        connections.scoped(db, protocol)
        with pytest.raises(InsufficientPrivilege):
            db.execute(
                "DELETE FROM aep.case_registration_heads WHERE tenant_id=%s", (protocol.tenant,)
            )
        db.rollback()
        connections.scoped(db, protocol)
        with pytest.raises(InsufficientPrivilege):
            db.execute(
                "UPDATE aep.cases SET record=record WHERE case_id=%s", (result.json()["case_id"],)
            )
    with protocol.database.connect() as db:
        connections.scoped(db, protocol)
        with pytest.raises(CheckViolation):
            db.execute(
                "UPDATE aep.command_inputs SET input_kind='approval' WHERE command_id=%s",
                (result.json()["command_id"],),
            )


def test_api_restart_preserves_exact_command_and_original_retry(protocol):
    headers = protocol.headers(protocol.session)
    created = create(protocol, headers=headers)
    assert created.status_code == 202
    before = counts(protocol)
    prior.restart(protocol, connections.fixture)
    assert protocol.client.get(created.headers["location"]).json() == created.json()
    assert create(protocol, headers=headers).json() == created.json()
    assert counts(protocol) == before


@pytest.mark.parametrize("replay", [False, True])
@pytest.mark.parametrize("expiry", ["session", "source"])
def test_expiry_after_retry_lock_blocks_new_and_exact_historical_result(protocol, replay, expiry):
    headers = protocol.headers(protocol.session)
    if replay:
        assert create(protocol, headers=headers, source="case-source").status_code == 202
    if expiry == "session":
        with protocol.database.connect() as db:
            connections.scoped(db, protocol)
            db.execute(
                "UPDATE aep.sessions SET expires_at=clock_timestamp()+interval '1 second' "
                "WHERE tenant_id=%s",
                (protocol.tenant,),
            )
    else:
        change_record(
            protocol,
            "case_source_grants",
            "audience_grant",
            lambda value: value.update(
                expires_at=(datetime.now(UTC) + timedelta(seconds=1)).isoformat()
            ),
        )
    before = counts(protocol)
    with ThreadPoolExecutor(max_workers=1) as executor:
        with protocol.database.connect() as blocker:
            scope = (
                protocol.tenant,
                protocol.person,
                "create_case",
                "/v1/cases/" + protocol.project,
                headers["Idempotency-Key"],
            )
            blocker.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (json.dumps(scope),)
            )
            future = executor.submit(create, protocol, headers=headers, source="case-source")
            connections.wait_for_blocker(protocol.database, blocker.info.backend_pid)
            time.sleep(1.05)
        assert future.result(timeout=5).status_code == (401 if expiry == "session" else 404)
    assert counts(protocol) == before


def test_current_originating_permission_after_tenant_wait_precedes_replay(protocol):
    headers = protocol.headers(protocol.session)
    created = create(protocol, headers=headers)
    assert created.status_code == 202
    before = counts(protocol)
    with ThreadPoolExecutor(max_workers=1) as executor:
        with protocol.database.connect() as blocker:
            connections.scoped(blocker, protocol)
            blocker.execute(
                "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR UPDATE",
                (protocol.tenant,),
            )
            future = executor.submit(create, protocol, headers=headers)
            connections.wait_for_blocker(protocol.database, blocker.info.backend_pid)
            blocker.execute(
                "DELETE FROM aep.role_assignments WHERE tenant_id=%s "
                "AND application_project_id=%s AND role_id='user'",
                (protocol.tenant, protocol.project),
            )
        assert future.result(timeout=5).status_code == 404
    assert protocol.client.get(created.headers["location"]).status_code == 404
    assert counts(protocol) == before


def test_expired_key_exposes_only_authorized_original_location(protocol):
    headers = protocol.headers(protocol.session)
    created = create(protocol, headers=headers, source="case-source")
    assert created.status_code == 202
    with protocol.database.connect() as db:
        connections.scoped(db, protocol)
        db.execute(
            "UPDATE aep.idempotency_requests SET expires_at=clock_timestamp()-interval '1 second' "
            "WHERE operation='create_case' AND retry_key=%s",
            (headers["Idempotency-Key"],),
        )
    before = counts(protocol)
    expired = create(protocol, headers=headers, source="case-source")
    assert expired.status_code == 410 and expired.headers["location"] == created.headers["location"]
    change_record(
        protocol,
        "case_source_grants",
        "principal_grant",
        lambda value: value.update(revoked_at=datetime.now(UTC).isoformat()),
    )
    denied = create(protocol, headers=headers, source="case-source")
    assert denied.status_code == 404 and "location" not in denied.headers
    assert counts(protocol) == before


def test_scope_rls_and_null_record_joins_fail_closed_in_storage(protocol):
    created = create(protocol)
    assert created.status_code == 202
    with protocol.database.connect(runtime=True) as db:
        connections.scoped(db, protocol, project="foreign-project")
        for table in (
            "cases",
            "case_intakes",
            "case_messages",
            "case_registration_heads",
            "case_audience_projections",
            "case_source_grants",
            "command_inputs",
        ):
            assert db.execute(
                sql.SQL("SELECT count(*) FROM aep.{}").format(sql.Identifier(table))
            ).fetchone() == (0,)
        db.execute("SELECT set_config('aep.tenant_id','foreign-tenant',true)")
        db.execute("SELECT set_config('aep.project_id',%s,true)", (protocol.project,))
        assert db.execute("SELECT count(*) FROM aep.cases").fetchone() == (0,)
    with protocol.database.connect() as db:
        connections.scoped(db, protocol)
        with pytest.raises(CheckViolation):
            db.execute(
                "UPDATE aep.command_inputs SET record=record-'source_operation', "
                "canonical_bytes=convert_to((record-'source_operation')::text,'UTF8') WHERE command_id=%s",
                (created.json()["command_id"],),
            )


@pytest.fixture
def shared_reader_protocol(database):
    with connections.prepared_connection_protocol(database) as protocol:
        prior.prepare(protocol, connections.fixture, connections.scoped)
        person, subject, group, assignment = (uuid.uuid4().hex for _ in range(4))
        audience = protocol.case_records["audience"]["output_audience_id"]
        # Declared identity predecessor: the peer retains project case.read through a
        # different project group even after removal from the Case's output audience.
        with protocol.database.connect() as db:
            connections.scoped(db, protocol)
            db.execute(
                "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR UPDATE",
                (protocol.tenant,),
            )
            db.execute(
                "INSERT INTO aep.principals SELECT tenant_id,%s,identity_provider_id,issuer,%s,"
                "email,display_name,'active',1 FROM aep.principals WHERE tenant_id=%s AND principal_id=%s",
                (person, subject, protocol.tenant, protocol.person),
            )
            db.execute(
                "INSERT INTO aep.groups VALUES (%s,%s,'Case reader',%s,1)",
                (protocol.tenant, group, protocol.project),
            )
            for identity in (group, audience):
                db.execute(
                    "INSERT INTO aep.group_memberships VALUES (%s,%s,%s,1)",
                    (protocol.tenant, identity, person),
                )
            db.execute(
                "INSERT INTO aep.role_assignments VALUES (%s,%s,%s,'project-viewer',%s,1)",
                (protocol.tenant, assignment, group, protocol.project),
            )
        with httpx.Client(
            base_url=protocol.origin,
            verify=protocol.context,
            trust_env=False,
            follow_redirects=False,
            timeout=10,
        ) as reader:
            assert protocol.login(browser=reader, claims={"sub": subject})[0].status_code == 303
            custody_before = protocol.custody.observations()
            yield protocol, reader, person, audience
            assert protocol.custody.observations() == custody_before


def test_shared_reader_needs_current_stored_group_membership(shared_reader_protocol):
    protocol, reader, person, audience = shared_reader_protocol
    prior.refresh_audience(protocol, connections.scoped)
    created = create(protocol)
    assert created.status_code == 202
    location = "/v1/cases/" + created.json()["case_id"]
    assert reader.get(location).status_code == 200
    assert reader.get(created.headers["location"]).status_code == 404
    before = counts(protocol)
    with protocol.database.connect() as db:
        connections.scoped(db, protocol)
        db.execute(
            "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR UPDATE",
            (protocol.tenant,),
        )
        db.execute(
            "DELETE FROM aep.group_memberships WHERE tenant_id=%s AND group_id=%s AND user_id=%s",
            (protocol.tenant, audience, person),
        )
    prior.refresh_audience(protocol, connections.scoped)
    current = reader.get("/v1/session", params={"application_project_id": protocol.project}).json()
    assert "case.read" in current["project_permissions"]["permissions"]
    assert reader.get(location).status_code == 404
    assert protocol.client.get(location).status_code == 200
    assert counts(protocol) == before


def test_source_expiry_during_last_receipt_write_rolls_back_every_case_row(protocol):
    change_record(
        protocol,
        "case_source_grants",
        "audience_grant",
        lambda value: value.update(
            expires_at=(datetime.now(UTC) + timedelta(seconds=2)).isoformat()
        ),
    )
    before = counts(protocol)
    with protocol.database.connect() as db:
        db.execute(
            "CREATE FUNCTION aep.delay_case_receipt() RETURNS trigger LANGUAGE plpgsql AS $$ "
            "BEGIN IF NEW.operation='create_case' THEN "
            "PERFORM pg_advisory_xact_lock(hashtextextended('case-receipt-final-write',0)); "
            "END IF; RETURN NEW; END $$"
        )
        db.execute(
            "CREATE TRIGGER fixture_case_receipt_delay BEFORE INSERT ON aep.idempotency_requests "
            "FOR EACH ROW EXECUTE FUNCTION aep.delay_case_receipt()"
        )
    try:
        with ThreadPoolExecutor(max_workers=1) as executor:
            with protocol.database.connect() as blocker:
                blocker.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended('case-receipt-final-write',0))"
                )
                future = executor.submit(create, protocol, source="case-source")
                connections.wait_for_blocker(protocol.database, blocker.info.backend_pid)
                time.sleep(2.05)
            assert future.result(timeout=5).status_code == 404
        assert counts(protocol) == before
    finally:
        with protocol.database.connect() as db:
            db.execute("DROP TRIGGER fixture_case_receipt_delay ON aep.idempotency_requests")
            db.execute("DROP FUNCTION aep.delay_case_receipt()")


def test_read_only_head_consumption_holds_authority_writer_until_tenant_guard_exit(protocol):
    before = counts(protocol)
    old = copy.deepcopy(protocol.case_records["head"])
    new = copy.deepcopy(old)
    new["revision"] += 1
    domain = SimpleNamespace(
        registry=ContractRegistry(),
        recovery=SimpleNamespace(recovery_generation=old["recovery_generation"]),
    )
    session = protocol.session

    def replace_head():
        with protocol.database.connect() as writer:
            connections.scoped(writer, protocol)
            writer.execute("SET LOCAL statement_timeout='8s'")
            prior.publish_record(writer, "case_registration_heads", new, replace=True)

    with ThreadPoolExecutor(max_workers=1) as executor:
        with protocol.database.connect(runtime=True) as reader:
            connections.scoped(reader, protocol)
            reader.execute(
                "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR SHARE",
                (protocol.tenant,),
            )
            assert reader.execute(
                "SELECT has_table_privilege(current_user,'aep.case_registration_heads','SELECT'), "
                "has_any_column_privilege(current_user,'aep.case_registration_heads','UPDATE')"
            ).fetchone() == (True, False)
            authority = CaseAuthority(
                reader, domain, session, protocol.case_records["parsed_settings"]
            )
            original = authority.current()
            assert original.head_bytes == canonical_json(old)
            future = executor.submit(replace_head)
            connections.wait_for_blocker(protocol.database, reader.info.backend_pid)
            assert not future.done()
            assert authority.current() == original
        future.result(timeout=10)
    with protocol.database.connect(runtime=True) as reader:
        connections.scoped(reader, protocol)
        reader.execute(
            "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR SHARE", (protocol.tenant,)
        )
        authority = CaseAuthority(reader, domain, session, protocol.case_records["parsed_settings"])
        assert authority.current().head_bytes == canonical_json(new)
        assert reader.execute(
            "SELECT has_any_column_privilege(current_user,'aep.case_registration_heads','UPDATE')"
        ).fetchone() == (False,)
    assert counts(protocol) == before
