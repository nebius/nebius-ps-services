"""Closed storage records and coordination logic; no worker authentication proof."""

import copy
import importlib.util
from dataclasses import FrozenInstanceError, asdict, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from psycopg.pq import TransactionStatus

from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.outbox.case_starts import (
    CaseStartHandoffs,
    CaseStartScope,
    _handoff,
    _loaded,
)

ROOT = Path(__file__).parents[2]
NOW = datetime(2026, 12, 4, 20, tzinfo=UTC)
SCOPE = CaseStartScope("tenant-case", "project-case")
spec = importlib.util.spec_from_file_location(
    "handoff_predecessors", ROOT / "tests/fixtures/case_intake.py"
)
assert spec is not None and spec.loader is not None
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)


@pytest.fixture
def records():
    registration = fixture.predecessor_records(now=NOW)["settings"]["registrations"][0]
    command = {
        "schema_version": 1,
        "command_id": "command-test",
        "tenant_id": SCOPE.tenant_id,
        "application_project_id": SCOPE.application_project_id,
        "case_id": "case-test",
        "generation": 1,
        "run_id": None,
        "workflow_binding_id": "binding-test",
        "sequence": 1,
        "kind": "create",
        "principal_id": "person-case",
        "audience_id": "audience-case",
        "payload_ref": "command-test",
        "payload_digest": "a" * 64,
        "expected_objective_revision": 1,
        "received_at": NOW.isoformat(),
        "deadline": (NOW + timedelta(seconds=120)).isoformat(),
    }
    binding = {
        "case_id": command["case_id"],
        "generation": 1,
        "run_id": None,
        "objective_revision": 1,
        "admission_open": True,
        "namespace": registration["temporal_namespace"],
        "workflow_id": "case-case-test-1",
        "workflow_type": "CaseWorkflow",
        "task_queue": "support-control",
        "worker_deployment_name": registration["worker_deployment_name"],
        "worker_build_id": registration["worker_build_id"],
        "release": registration["release_manifest_digest"],
        "registration": registration,
        "generation_deadline": (NOW + timedelta(hours=1)).isoformat(),
        "start_expires_at": command["deadline"],
    }
    fence = {
        "case_id": command["case_id"],
        "generation": 1,
        "admission_open": True,
        "generation_deadline": binding["generation_deadline"],
    }
    handoff = {
        "state": "pending",
        "workflow_binding_id": command["workflow_binding_id"],
        "command_id": command["command_id"],
        "sequence": 1,
        "handoff_kind": "start",
        "start_expires_at": binding["start_expires_at"],
    }
    return dict(command=command, binding=binding, fence=fence, handoff=handoff)


def load(records):
    return _loaded(SCOPE, "command-test", registry=ContractRegistry(), **records)


class Rows:
    def __init__(self, rows=()):
        self.rows = rows

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return next(iter(self.rows), None)


class Store:
    """In-memory SQL boundary for algorithm tests, not concurrency qualification."""

    def __init__(self, records):
        self.records = copy.deepcopy(records)
        self.now = NOW
        self.info = SimpleNamespace(transaction_status=TransactionStatus.INTRANS)
        self.scope = (SCOPE.tenant_id, SCOPE.application_project_id)
        self.queries = []
        self.after_guard = lambda: None
        self.after_lock = lambda: None
        self.reject_write = False
        self.receipt_status = "received"
        self.locked = None

    def execute(self, query, params=()):
        self.queries.append(query)
        if query.startswith("SELECT current_setting"):
            return Rows([self.scope])
        if query.startswith("SELECT tenant_id"):
            self.after_guard()
            return Rows([(SCOPE.tenant_id,)])
        if query == "SELECT clock_timestamp()":
            return Rows([(self.now,)])
        if query.startswith("SELECT h.command_id"):
            return Rows([("command-test",)])
        if query.startswith("UPDATE aep.command_handoffs"):
            replacement, tenant, project, command_id, old, token, expires = params
            current = self.records["handoff"]
            assert (tenant, project, command_id) == (*self.scope, "command-test")
            if (
                self.reject_write
                or old.obj != current
                or current.get("relay", {}).get("token") != token
                or self.now >= expires
            ):
                return Rows()
            self.records["handoff"] = copy.deepcopy(replacement.obj)
            _handoff(replacement.obj)
            return Rows([(self.now,)])
        for table, key in (
            ("commands", "command"),
            ("case_fences", "fence"),
            ("workflow_bindings", "binding"),
            ("command_handoffs", "handoff"),
        ):
            if query.startswith("SELECT record FROM aep." + table + " "):
                if self.locked == table:
                    return Rows()
                if table == "command_handoffs":
                    self.after_lock()
                return Rows([(copy.deepcopy(self.records[key]),)])
        if query.startswith("SELECT record FROM aep.command_receipts"):
            receipt = {
                key: self.records["command"][key]
                for key in (
                    "schema_version",
                    "command_id",
                    "case_id",
                    "generation",
                    "run_id",
                    "workflow_binding_id",
                    "sequence",
                )
            }
            receipt.update(status=self.receipt_status, projection_version=0)
            return Rows([(receipt,)])
        raise AssertionError(query)


def core(records):
    db = Store(records)
    return db, CaseStartHandoffs(db, SCOPE, ContractRegistry())


def test_initial_claim_is_immutable_minimal_identity_and_only_updates_handoff(records):
    db, owner = core(records)
    before = copy.deepcopy(db.records)
    (claim,) = owner.claim(limit=1, lease_seconds=10)
    assert not claim.reconciliation_required
    assert claim.expires_at == NOW + timedelta(seconds=10)
    assert claim.identity.payload_digest == records["command"]["payload_digest"]
    assert "token=" not in repr(claim)
    assert set(asdict(claim.identity)) == {
        "scope",
        "case_id",
        "generation",
        "workflow_binding_id",
        "command_id",
        "payload_digest",
        "namespace",
        "workflow_id",
        "workflow_type",
        "task_queue",
        "worker_deployment_name",
        "worker_build_id",
        "release_manifest_digest",
        "start_expires_at",
    }
    with pytest.raises(FrozenInstanceError):
        claim.identity.command_id = "other"
    for key in ("command", "binding", "fence"):
        assert db.records[key] == before[key]
    assert not any("command_inputs" in query for query in db.queries)
    writes = [query for query in db.queries if query.startswith("UPDATE")]
    assert len(writes) == 1 and "IS NOT DISTINCT FROM" in writes[0]
    assert "clock_timestamp()<" in writes[0]
    lock_queries = [query for query in db.queries if "FOR UPDATE" in query]
    assert [q.split("aep.")[1].split()[0] for q in lock_queries] == [
        "case_fences",
        "workflow_bindings",
        "command_handoffs",
    ]


def test_lease_reclaim_preserves_original_identity_and_rejects_stale_token(records):
    db, owner = core(records)
    (first,) = owner.claim(limit=1, lease_seconds=10)
    assert owner.claim(limit=1, lease_seconds=10) == ()
    db.now = first.expires_at
    assert not owner.acknowledge(first)
    (second,) = owner.claim(limit=1, lease_seconds=10)
    assert second.identity == first.identity and second.token != first.token
    assert second.reconciliation_required
    assert not owner.acknowledge(first) and not owner.unresolved(first)
    assert owner.unresolved(second)
    assert db.records["handoff"]["state"] == "blocked"
    assert owner.unresolved(second)
    assert owner.acknowledge(second)
    assert owner.acknowledge(second)
    assert not owner.unresolved(second)
    assert db.records["handoff"]["state"] == "notified"
    assert db.receipt_status == "received"
    original_ack = db.records["handoff"]["relay"]["acknowledged_at"]
    db.now = second.expires_at
    (third,) = owner.claim(limit=1, lease_seconds=10)
    assert third.reconciliation_required and third.identity == first.identity
    assert owner.unresolved(third)
    assert db.records["handoff"]["state"] == "blocked"
    assert db.records["handoff"]["relay"]["acknowledged_at"] == original_ack


@pytest.mark.parametrize("boundary", ["guard", "lock"])
def test_fresh_clock_after_locks_restricts_expired_original_start(records, boundary):
    db, owner = core(records)
    setattr(db, "after_" + boundary, lambda: setattr(db, "now", NOW + timedelta(minutes=3)))
    (claim,) = owner.claim(limit=1, lease_seconds=10)
    assert claim.reconciliation_required
    assert claim.identity.start_expires_at == NOW + timedelta(seconds=120)
    assert claim.expires_at == db.now + timedelta(seconds=10)


def test_fresh_clock_after_lock_rejects_expired_completion(records):
    db, owner = core(records)
    (claim,) = owner.claim(limit=1, lease_seconds=10)
    db.after_lock = lambda: setattr(db, "now", claim.expires_at)
    assert not owner.acknowledge(claim)
    assert db.records["handoff"]["state"] == "pending"


@pytest.mark.parametrize(
    "surface,change",
    [
        ("fence", {"admission_open": False}),
        ("binding", {"admission_open": False}),
        ("fence", {"generation": 2}),
    ],
)
def test_closed_or_replaced_generation_is_reconciliation_only(records, surface, change):
    records[surface].update(change)
    _, owner = core(records)
    assert owner.claim(limit=1, lease_seconds=10)[0].reconciliation_required


@pytest.mark.parametrize("status", ["applied", "rejected", "expired"])
def test_final_receipt_rechecked_after_locks_is_not_claimed(records, status):
    db, owner = core(records)
    db.after_lock = lambda: setattr(db, "receipt_status", status)
    assert owner.claim(limit=1, lease_seconds=10) == ()
    assert "relay" not in db.records["handoff"]


@pytest.mark.parametrize("table", ["case_fences", "workflow_bindings", "command_handoffs"])
def test_contended_row_is_skipped(records, table):
    db, owner = core(records)
    db.locked = table
    assert owner.claim(limit=1, lease_seconds=10) == ()


def test_cas_failure_and_foreign_identity_cannot_complete(records):
    db, owner = core(records)
    db.reject_write = True
    assert owner.claim(limit=1, lease_seconds=10) == ()
    db.reject_write = False
    (claim,) = owner.claim(limit=1, lease_seconds=10)
    assert not owner.acknowledge(replace(claim, token="b" * 64))
    assert not owner.acknowledge(
        replace(claim, identity=replace(claim.identity, payload_digest="b" * 64))
    )
    with pytest.raises(ValueError):
        owner.acknowledge(
            replace(claim, identity=replace(claim.identity, scope=CaseStartScope("other", "other")))
        )
    db.reject_write = True
    assert not owner.acknowledge(claim)


@pytest.mark.parametrize(
    "limit,lease", [(0, 1), (101, 1), (True, 1), (1, 0), (1, True), (1, 1.5), (1, 9007199254740991)]
)
def test_invalid_batch_or_nonfinite_duration_rejected(records, limit, lease):
    _, owner = core(records)
    with pytest.raises(ValueError):
        owner.claim(limit=limit, lease_seconds=lease)


def test_requires_callers_transaction_and_exact_rls_scope(records):
    db, owner = core(records)
    db.info.transaction_status = TransactionStatus.IDLE
    with pytest.raises(ValueError):
        owner.claim(limit=1, lease_seconds=10)
    assert not db.queries
    db.info.transaction_status = TransactionStatus.INTRANS
    db.scope = (SCOPE.tenant_id, "other-project")
    with pytest.raises(ValueError):
        owner.claim(limit=1, lease_seconds=10)
    assert len(db.queries) == 1


@pytest.mark.parametrize(
    "surface,change",
    [
        ("command", {"tenant_id": "foreign"}),
        ("command", {"payload_ref": "other"}),
        ("command", {"sequence": True}),
        ("command", {"generation": 2}),
        ("command", {"deadline": NOW.isoformat()}),
        ("binding", {"worker_build_id": "other"}),
        ("binding", {"namespace": "other"}),
        ("binding", {"case_id": "other"}),
        ("binding", {"generation": True}),
        ("binding", {"task_queue": "other"}),
        ("binding", {"run_id": "run"}),
        ("binding", {"admission_open": 1}),
        ("binding", {"workflow_id": "\ud800"}),
        ("fence", {"generation_deadline": NOW.isoformat()}),
        ("handoff", {"state": "claimed"}),
        ("handoff", {"sequence": True}),
        ("handoff", {"handoff_kind": "signal"}),
        ("handoff", {"extra": 1}),
        ("handoff", {"relay": None}),
        ("handoff", {"state": "notified"}),
        ("handoff", {"start_expires_at": NOW.replace(tzinfo=None).isoformat()}),
    ],
)
def test_malformed_or_mismatched_records_fail_closed(records, surface, change):
    records[surface].update(change)
    with pytest.raises(ValueError):
        load(records)


@pytest.mark.parametrize(
    "change",
    [
        {"token": "not-a-token"},
        {"attempt": True},
        {"extra": 1},
        {"claim_expires_at": NOW.isoformat()},
        {"observation": {"kind": "delivered", "at": NOW.isoformat(), "attempt": 1}},
        {"observation": {"kind": "acknowledged", "at": NOW.isoformat(), "attempt": 1}},
    ],
)
def test_malformed_claim_metadata_fails_closed(records, change):
    db, owner = core(records)
    owner.claim(limit=1, lease_seconds=10)
    db.records["handoff"]["relay"].update(change)
    with pytest.raises(ValueError):
        _handoff(db.records["handoff"])


def test_claim_does_not_mutate_any_immutable_predecessor(records):
    before = canonical_json(records)
    db, owner = core(records)
    (claim,) = owner.claim(limit=1, lease_seconds=10)
    owner.unresolved(claim)
    owner.acknowledge(claim)
    assert canonical_json(records) == before
    assert all("command_inputs" not in query for query in db.queries)
