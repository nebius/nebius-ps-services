"""Actual HTTP admission and PostgreSQL coordination; no Temporal delivery proof."""

import hashlib
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from queue import Queue

import pytest
from psycopg import sql
from tests.integration.backend import test_case_messages as messages

from ai_support.cases.authority import sha
from ai_support.cases.contracts import CaseWorkflowRegistration, load_case_intake_settings
from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.outbox.case_signals import CaseSignalHandoffs, CaseSignalScope

intake = messages.intake
database = intake.database
connection_protocol = intake.connection_protocol
protocol = intake.protocol
pytestmark = pytest.mark.local_network


def owner(db, protocol):
    intake.connections.scoped(db, protocol)
    return CaseSignalHandoffs(
        db, CaseSignalScope(protocol.tenant, protocol.project), ContractRegistry()
    )


def transact(protocol, operation):
    with protocol.database.connect(runtime=True) as db:
        return operation(owner(db, protocol))


def state(protocol, command_id):
    return protocol.database.observe(
        "SELECT record FROM aep.command_handoffs WHERE tenant_id=%s AND application_project_id=%s AND command_id=%s",
        (protocol.tenant, protocol.project, command_id),
    )[0][0]


def unchanged_surfaces(protocol):
    """Persist no protected input bytes in assertions or test evidence."""
    result = {}
    for table in (
        "commands",
        "command_inputs",
        "command_receipts",
        "case_fences",
        "workflow_bindings",
        "cases",
        "case_messages",
        "case_intakes",
        "case_application_heads",
        "case_transitions",
        "case_projections",
        "case_events",
    ):
        rows = protocol.database.observe(
            f"SELECT to_jsonb(t) FROM aep.{table} t WHERE tenant_id=%s AND application_project_id=%s ORDER BY to_jsonb(t)::text",
            (protocol.tenant, protocol.project),
        )
        result[table] = hashlib.sha256(canonical_json([row[0] for row in rows])).hexdigest()
    return result


def await_db_time(protocol, deadline):
    stop = time.monotonic() + 5
    while protocol.database.observe("SELECT clock_timestamp()")[0][0] < deadline:
        assert time.monotonic() < stop, "Database clock did not reach the declared short deadline"
        time.sleep(0.02)


def admitted(protocol):
    initial = intake.create(protocol, source="case-source")
    assert initial.status_code == 202
    response = messages.message(protocol, initial.json()["case_id"])
    assert response.status_code == 202
    return initial, response


def test_native_signal_reclaim_observations_preserve_business_and_start(protocol):
    initial, response = admitted(protocol)
    receipt = response.json()
    before = unchanged_surfaces(protocol)
    start = state(protocol, initial.json()["command_id"])
    (first,) = transact(protocol, lambda core: core.claim(limit=1, lease_seconds=1))
    assert first.identity.command_id == receipt["command_id"]
    assert first.identity.workflow_binding_id == receipt["workflow_binding_id"]
    assert first.identity.sequence == receipt["sequence"] == 2
    assert not first.reconciliation_required
    assert transact(protocol, lambda core: core.claim(limit=1, lease_seconds=1)) == ()
    await_db_time(protocol, first.expires_at)
    (second,) = transact(protocol, lambda core: core.claim(limit=1, lease_seconds=2))
    assert second.identity == first.identity and second.token != first.token
    assert second.reconciliation_required
    assert not transact(protocol, lambda core: core.acknowledge(first))
    assert not transact(protocol, lambda core: core.unresolved(first))
    assert transact(protocol, lambda core: core.unresolved(second))
    assert state(protocol, receipt["command_id"])["state"] == "blocked"
    assert transact(protocol, lambda core: core.acknowledge(second))
    assert transact(protocol, lambda core: core.acknowledge(second))
    assert not transact(protocol, lambda core: core.unresolved(second))
    ack = state(protocol, receipt["command_id"])["relay"]["acknowledged_at"]
    await_db_time(protocol, second.expires_at)
    (third,) = transact(protocol, lambda core: core.claim(limit=1, lease_seconds=10))
    assert third.reconciliation_required and third.identity == first.identity
    assert transact(protocol, lambda core: core.unresolved(third))
    assert state(protocol, receipt["command_id"])["relay"]["acknowledged_at"] == ack
    assert state(protocol, initial.json()["command_id"]) == start
    assert unchanged_surfaces(protocol) == before
    assert protocol.client.get(response.headers["location"]).json() == receipt
    assert protocol.client.get(initial.headers["location"]).json()["status"] == "received"


def test_native_signal_scope_rollback_locks_and_concurrent_claims(protocol):
    initial, response = admitted(protocol)
    receipt = response.json()
    before = unchanged_surfaces(protocol)
    with protocol.database.connect(runtime=True) as db:
        owner(db, protocol).claim(limit=1, lease_seconds=10)
        db.rollback()
    assert "relay" not in state(protocol, receipt["command_id"])
    with protocol.database.connect(runtime=True) as db:
        intake.connections.scoped(db, protocol, project="foreign-project")
        foreign = CaseSignalHandoffs(
            db, CaseSignalScope(protocol.tenant, "foreign-project"), ContractRegistry()
        )
        assert foreign.claim(limit=1, lease_seconds=10) == ()
        wrong = CaseSignalHandoffs(
            db, CaseSignalScope(protocol.tenant, protocol.project), ContractRegistry()
        )
        with pytest.raises(ValueError):
            wrong.claim(limit=1, lease_seconds=10)
    for table, column, identity in (
        ("case_fences", "case_id", receipt["case_id"]),
        ("workflow_bindings", "workflow_binding_id", receipt["workflow_binding_id"]),
        ("command_handoffs", "command_id", receipt["command_id"]),
    ):
        with protocol.database.connect(runtime=True) as locked:
            owner(locked, protocol)
            locked.execute(
                sql.SQL("SELECT record FROM aep.{} WHERE {}=%s FOR UPDATE").format(
                    sql.Identifier(table), sql.Identifier(column)
                ),
                (identity,),
            ).fetchone()
            assert transact(protocol, lambda core: core.claim(limit=1, lease_seconds=10)) == ()
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(transact, protocol, lambda core: core.claim(limit=1, lease_seconds=10))
            for _ in range(2)
        ]
        claims = [claim for future in futures for claim in future.result(timeout=10)]
    assert len(claims) == 1 and claims[0].identity.command_id == receipt["command_id"]
    assert state(protocol, initial.json()["command_id"])["handoff_kind"] == "start"
    assert unchanged_surfaces(protocol) == before


def test_native_signal_completion_expired_during_tenant_lock_wait(protocol):
    admitted(protocol)
    before = unchanged_surfaces(protocol)
    (claim,) = transact(protocol, lambda core: core.claim(limit=1, lease_seconds=1))
    backend_ids = Queue()

    def complete():
        with protocol.database.connect(runtime=True) as db:
            core = owner(db, protocol)
            backend_ids.put(db.info.backend_pid)
            return core.acknowledge(claim)

    with ThreadPoolExecutor(max_workers=1) as pool:
        with protocol.database.connect() as guard:
            intake.connections.scoped(guard, protocol)
            guard.execute(
                "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR UPDATE",
                (protocol.tenant,),
            ).fetchone()
            future = pool.submit(complete)
            backend_id = backend_ids.get(timeout=5)
            stop = time.monotonic() + 5
            while not protocol.database.observe(
                "SELECT cardinality(pg_blocking_pids(%s))>0", (backend_id,)
            )[0][0]:
                assert time.monotonic() < stop, "Completion never waited on the tenant lock"
                time.sleep(0.02)
            await_db_time(protocol, claim.expires_at)
            assert not future.done()
        assert not future.result(timeout=10)
    assert state(protocol, claim.identity.command_id)["state"] == "pending"
    assert unchanged_surfaces(protocol) == before


@pytest.fixture
def short_start_protocol(connection_protocol, monkeypatch):
    # Declare the original START window before Case admission; never rewrite input.
    original = intake.prior.predecessor_records

    def bounded(**kwargs):
        records = original(**kwargs)
        registration = records["settings"]["registrations"][0]
        registration["start_intent_ttl_seconds"] = 1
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


def test_native_expired_start_and_message_session_keep_signal_pending(short_start_protocol):
    protocol = short_start_protocol
    initial = intake.create(protocol, source="case-source")
    assert initial.status_code == 202
    start = state(protocol, initial.json()["command_id"])
    await_db_time(protocol, datetime.fromisoformat(start["start_expires_at"]))
    # Declared current-session expiry makes this message's own original ceiling short.
    with protocol.database.connect() as db:
        intake.connections.scoped(db, protocol)
        db.execute(
            "UPDATE aep.sessions SET expires_at=clock_timestamp()+interval '2 seconds' WHERE tenant_id=%s",
            (protocol.tenant,),
        )
    response = messages.message(protocol, initial.json()["case_id"])
    assert response.status_code == 202
    command = messages.read_command(protocol, response.json()["command_id"])[0]
    assert datetime.fromisoformat(command["deadline"]) > datetime.fromisoformat(
        start["start_expires_at"]
    )
    await_db_time(protocol, datetime.fromisoformat(command["deadline"]))
    before = unchanged_surfaces(protocol)
    (claim,) = transact(protocol, lambda core: core.claim(limit=1, lease_seconds=10))
    assert claim.identity.command_id == response.json()["command_id"]
    assert not claim.reconciliation_required
    assert transact(protocol, lambda core: core.acknowledge(claim))
    assert state(protocol, initial.json()["command_id"]) == start
    assert unchanged_surfaces(protocol) == before
