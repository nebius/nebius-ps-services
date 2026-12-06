"""Native PostgreSQL coordination only; no Temporal, worker or application proof."""

import hashlib
import importlib.util
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from queue import Queue

import pytest
from psycopg import sql

from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.outbox.case_starts import CaseStartHandoffs, CaseStartScope

spec = importlib.util.spec_from_file_location(
    "handoff_case_intake", Path(__file__).with_name("test_case_intake.py")
)
assert spec is not None and spec.loader is not None
intake = importlib.util.module_from_spec(spec)
spec.loader.exec_module(intake)
database = intake.database
connection_protocol = intake.connection_protocol
protocol = intake.protocol
pytestmark = pytest.mark.local_network


def owner(db, protocol):
    intake.connections.scoped(db, protocol)
    return CaseStartHandoffs(
        db, CaseStartScope(protocol.tenant, protocol.project), ContractRegistry()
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
    """Compare digests without emitting private command inputs on assertion failure."""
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
    ):
        rows = protocol.database.observe(
            f"SELECT record FROM aep.{table} WHERE tenant_id=%s AND application_project_id=%s ORDER BY record::text",
            (protocol.tenant, protocol.project),
        )
        result[table] = hashlib.sha256(canonical_json([row[0] for row in rows])).hexdigest()
    return result


def await_db_time(protocol, deadline):
    stop = time.monotonic() + 5
    while protocol.database.observe("SELECT clock_timestamp()")[0][0] < deadline:
        assert time.monotonic() < stop, "Database clock did not reach the short claim deadline"
        time.sleep(0.02)


def test_native_reclaim_token_cas_and_transport_observations_preserve_case(protocol):
    response = intake.create(protocol, source="case-source")
    assert response.status_code == 202
    receipt = response.json()
    before = unchanged_surfaces(protocol)
    counts = intake.counts(protocol)
    (first,) = transact(protocol, lambda core: core.claim(limit=1, lease_seconds=1))
    assert first.identity.command_id == receipt["command_id"]
    assert first.identity.workflow_binding_id == receipt["workflow_binding_id"]
    assert not first.reconciliation_required
    assert transact(protocol, lambda core: core.claim(limit=1, lease_seconds=1)) == ()
    await_db_time(protocol, first.expires_at)
    (second,) = transact(protocol, lambda core: core.claim(limit=1, lease_seconds=1))
    assert second.identity == first.identity and second.token != first.token
    assert second.reconciliation_required
    assert not transact(protocol, lambda core: core.acknowledge(first))
    assert not transact(protocol, lambda core: core.unresolved(first))
    assert transact(protocol, lambda core: core.unresolved(second))
    assert state(protocol, receipt["command_id"])["state"] == "blocked"
    assert transact(protocol, lambda core: core.acknowledge(second))
    assert transact(protocol, lambda core: core.acknowledge(second))
    assert not transact(protocol, lambda core: core.unresolved(second))
    acknowledged = state(protocol, receipt["command_id"])["relay"]["acknowledged_at"]
    await_db_time(protocol, second.expires_at)
    (third,) = transact(protocol, lambda core: core.claim(limit=1, lease_seconds=10))
    assert third.identity == first.identity and third.reconciliation_required
    assert transact(protocol, lambda core: core.unresolved(third))
    final = state(protocol, receipt["command_id"])
    assert final["state"] == "blocked"
    assert final["relay"]["acknowledged_at"] == acknowledged
    assert unchanged_surfaces(protocol) == before
    assert intake.counts(protocol) == counts
    assert protocol.client.get(response.headers["location"]).json() == receipt
    case = protocol.client.get("/v1/cases/" + receipt["case_id"]).json()
    assert case["phase"] == "received" and case["projection_version"] == 0
    assert case["run_id"] is None and case["delivery_status"] == "not_requested"


def test_native_scope_rollback_and_concurrent_claim_ownership(protocol):
    response = intake.create(protocol)
    assert response.status_code == 202
    receipt = response.json()
    before = unchanged_surfaces(protocol)
    with protocol.database.connect(runtime=True) as db:
        core = owner(db, protocol)
        core.claim(limit=1, lease_seconds=10)
        db.rollback()
    assert "relay" not in state(protocol, receipt["command_id"])
    with protocol.database.connect(runtime=True) as db:
        intake.connections.scoped(db, protocol, project="foreign-project")
        wrong = CaseStartHandoffs(
            db, CaseStartScope(protocol.tenant, "foreign-project"), ContractRegistry()
        )
        assert wrong.claim(limit=1, lease_seconds=10) == ()
        mismatched = CaseStartHandoffs(
            db, CaseStartScope(protocol.tenant, protocol.project), ContractRegistry()
        )
        with pytest.raises(ValueError):
            mismatched.claim(limit=1, lease_seconds=10)
    # Locks are fixture synchronization only, not a simulated transport outcome.
    for table, column, value in (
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
                (value,),
            ).fetchone()
            assert transact(protocol, lambda core: core.claim(limit=1, lease_seconds=10)) == ()
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(transact, protocol, lambda core: core.claim(limit=1, lease_seconds=10))
            for _ in range(2)
        ]
        claims = [claim for future in futures for claim in future.result(timeout=10)]
    assert len(claims) == 1
    assert unchanged_surfaces(protocol) == before


def test_native_completion_uses_fresh_database_time_after_tenant_lock_wait(protocol):
    response = intake.create(protocol)
    assert response.status_code == 202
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
