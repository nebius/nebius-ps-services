"""SIGNAL storage controls; in-memory rows are not transport or runtime proof."""

import copy
from dataclasses import FrozenInstanceError, asdict, replace
from datetime import timedelta
from types import SimpleNamespace

import pytest
from psycopg.pq import TransactionStatus
from tests.unit import test_case_start_handoffs as starts

from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.outbox.case_signals import (
    CaseSignalHandoffs,
    CaseSignalScope,
    _handoff,
    _loaded,
)

NOW = starts.NOW
SCOPE = CaseSignalScope(starts.SCOPE.tenant_id, starts.SCOPE.application_project_id)


@pytest.fixture
def records():
    result = starts.records.__wrapped__()
    result["command"].update(kind="message", sequence=2)
    result["binding"]["next_sequence"] = 3
    result["handoff"].update(handoff_kind="signal", sequence=2)
    del result["handoff"]["start_expires_at"]
    return result


def loaded(records):
    return _loaded(SCOPE, "command-test", registry=ContractRegistry(), **records)


class Store:
    """Controlled SQL replies; real locking and RLS belong to the native tests."""

    def __init__(self, records):
        self.records = copy.deepcopy(records)
        self.now = NOW
        self.info = SimpleNamespace(transaction_status=TransactionStatus.INTRANS)
        self.scope = (SCOPE.tenant_id, SCOPE.application_project_id)
        self.queries = []
        self.after_guard = lambda: None
        self.after_lock = lambda: None
        self.after_write = lambda: None
        self.reject_write = False
        self.input_kind = "case_message"
        self.receipt_status = "received"
        self.receipt_changes = {}
        self.receipt_missing = False
        self.locked = None

    def execute(self, query, params=()):
        self.queries.append(query)
        if query.startswith("SELECT current_setting"):
            return starts.Rows([self.scope])
        if query.startswith("SELECT tenant_id"):
            self.after_guard()
            return starts.Rows([(SCOPE.tenant_id,)])
        if query == "SELECT clock_timestamp()":
            return starts.Rows([(self.now,)])
        if query.startswith("SELECT h.command_id"):
            return starts.Rows([("command-test",)])
        if query.startswith("SELECT c.record FROM aep.commands"):
            return starts.Rows(
                [(copy.deepcopy(self.records["command"]),)]
                if self.input_kind == "case_message" and params[-1] == "command-test"
                else []
            )
        if query.startswith("UPDATE aep.command_handoffs"):
            replacement, tenant, project, command_id, old, token, expires = params
            current = self.records["handoff"]
            assert (tenant, project, command_id) == (*self.scope, "command-test")
            self.after_write()
            if (
                self.reject_write
                or old.obj != current
                or current.get("relay", {}).get("token") != token
                or self.now >= expires
            ):
                return starts.Rows()
            self.records["handoff"] = copy.deepcopy(replacement.obj)
            _handoff(replacement.obj)
            return starts.Rows([(self.now,)])
        for table, key in (
            ("case_fences", "fence"),
            ("workflow_bindings", "binding"),
            ("command_handoffs", "handoff"),
        ):
            if query.startswith("SELECT record FROM aep." + table + " "):
                if self.locked == table:
                    return starts.Rows()
                if table == "command_handoffs":
                    self.after_lock()
                return starts.Rows([(copy.deepcopy(self.records[key]),)])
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
            receipt.update(status=self.receipt_status, projection_version=0, **self.receipt_changes)
            return starts.Rows([] if self.receipt_missing else [(receipt,)])
        raise AssertionError(query)


def core(records):
    db = Store(records)
    return db, CaseSignalHandoffs(db, SCOPE, ContractRegistry())


def test_claim_binds_minimal_immutable_identity_and_only_changes_handoff(records):
    db, owner = core(records)
    before = copy.deepcopy(db.records)
    (claim,) = owner.claim(limit=1, lease_seconds=10)
    assert not claim.reconciliation_required
    assert claim.identity.sequence == 2
    assert claim.identity.payload_digest == records["command"]["payload_digest"]
    assert claim.expires_at == NOW + timedelta(seconds=10)
    assert set(asdict(claim.identity)) == {
        "scope",
        "case_id",
        "generation",
        "workflow_binding_id",
        "command_id",
        "sequence",
        "payload_digest",
        "namespace",
        "workflow_id",
        "workflow_type",
        "task_queue",
        "worker_deployment_name",
        "worker_build_id",
        "release_manifest_digest",
    }
    assert "token=" not in repr(claim)
    with pytest.raises(FrozenInstanceError):
        claim.identity.command_id = "other"
    for key in ("command", "binding", "fence"):
        assert db.records[key] == before[key]
    assert not any("i.record" in query or "canonical_bytes" in query for query in db.queries)
    locks = [q.split("aep.")[1].split()[0] for q in db.queries if "FOR UPDATE" in q]
    assert locks == ["case_fences", "workflow_bindings", "command_handoffs"]
    writes = [q for q in db.queries if q.startswith("UPDATE")]
    assert len(writes) == 1 and "IS NOT DISTINCT FROM" in writes[0]
    assert "clock_timestamp()<" in writes[0]


def test_expired_start_and_message_authority_do_not_discard_wakeup(records):
    records["binding"]["start_expires_at"] = (NOW - timedelta(days=1)).isoformat()
    db, owner = core(records)
    db.now = NOW + timedelta(hours=2)
    (claim,) = owner.claim(limit=1, lease_seconds=10)
    assert not claim.reconciliation_required
    assert claim.expires_at == db.now + timedelta(seconds=10)
    assert owner.acknowledge(claim)
    assert db.receipt_status == "received"


def test_reclaim_token_cas_replay_and_unknown_preserve_first_ack(records):
    db, owner = core(records)
    (first,) = owner.claim(limit=1, lease_seconds=10)
    assert owner.claim(limit=1, lease_seconds=10) == ()
    db.now = first.expires_at
    assert not owner.acknowledge(first)
    (second,) = owner.claim(limit=1, lease_seconds=10)
    assert second.identity == first.identity and second.token != first.token
    assert second.reconciliation_required
    assert not owner.acknowledge(first) and not owner.unresolved(first)
    assert owner.unresolved(second) and owner.unresolved(second)
    assert db.records["handoff"]["state"] == "blocked"
    assert owner.acknowledge(second) and owner.acknowledge(second)
    assert not owner.unresolved(second)
    ack = db.records["handoff"]["relay"]["acknowledged_at"]
    db.now = second.expires_at
    (third,) = owner.claim(limit=1, lease_seconds=10)
    assert third.reconciliation_required and third.identity == first.identity
    assert owner.unresolved(third)
    assert db.records["handoff"]["relay"]["acknowledged_at"] == ack
    assert db.receipt_status == "received"


@pytest.mark.parametrize("boundary", ["guard", "lock"])
def test_claim_lease_uses_fresh_time_after_locks(records, boundary):
    db, owner = core(records)
    setattr(db, "after_" + boundary, lambda: setattr(db, "now", NOW + timedelta(minutes=3)))
    (claim,) = owner.claim(limit=1, lease_seconds=10)
    assert claim.expires_at == db.now + timedelta(seconds=10)


@pytest.mark.parametrize("boundary", ["guard", "lock", "write"])
def test_expired_completion_refused_after_wait_or_final_cas(records, boundary):
    db, owner = core(records)
    (claim,) = owner.claim(limit=1, lease_seconds=10)
    setattr(db, "after_" + boundary, lambda: setattr(db, "now", claim.expires_at))
    assert not owner.acknowledge(claim)
    assert db.records["handoff"]["state"] == "pending"


@pytest.mark.parametrize("status", ["applied", "rejected", "expired"])
def test_receipt_finalized_after_discovery_prevents_claim(records, status):
    db, owner = core(records)
    db.after_lock = lambda: setattr(db, "receipt_status", status)
    assert owner.claim(limit=1, lease_seconds=10) == ()
    assert "relay" not in db.records["handoff"]


@pytest.mark.parametrize("table", ["case_fences", "workflow_bindings", "command_handoffs"])
def test_contended_rows_skipped_in_order(records, table):
    db, owner = core(records)
    db.locked = table
    assert owner.claim(limit=1, lease_seconds=10) == ()


@pytest.mark.parametrize("operation", ["claim", "acknowledge", "unresolved"])
def test_receipt_is_rechecked_for_every_operation(records, operation):
    db, owner = core(records)
    (claim,) = owner.claim(limit=1, lease_seconds=10)
    db.receipt_changes = {"workflow_binding_id": "foreign"}
    with pytest.raises(ValueError):
        if operation == "claim":
            db.now = claim.expires_at
            owner.claim(limit=1, lease_seconds=10)
        else:
            getattr(owner, operation)(claim)


def test_missing_receipt_and_nonmessage_input_cannot_be_claimed(records):
    db, owner = core(records)
    db.input_kind = "case_create"
    assert owner.claim(limit=1, lease_seconds=10) == ()
    db.input_kind = "case_message"
    db.receipt_missing = True
    with pytest.raises(ValueError):
        owner.claim(limit=1, lease_seconds=10)


@pytest.mark.parametrize(
    "field,value",
    [
        ("command_id", "other"),
        ("sequence", 3),
        ("payload_digest", "b" * 64),
        ("namespace", "other"),
        ("workflow_id", "other"),
        ("generation", 2),
        ("worker_build_id", "other"),
        ("release_manifest_digest", "b" * 64),
    ],
)
def test_changed_immutable_claim_identity_cannot_complete(records, field, value):
    _, owner = core(records)
    (claim,) = owner.claim(limit=1, lease_seconds=10)
    assert not owner.acknowledge(replace(claim, identity=replace(claim.identity, **{field: value})))


def test_foreign_scope_wrong_token_and_failed_cas_cannot_complete(records):
    db, owner = core(records)
    db.reject_write = True
    assert owner.claim(limit=1, lease_seconds=10) == ()
    db.reject_write = False
    (claim,) = owner.claim(limit=1, lease_seconds=10)
    assert not owner.acknowledge(replace(claim, token="b" * 64))
    with pytest.raises(ValueError):
        owner.acknowledge(
            replace(claim, identity=replace(claim.identity, scope=CaseSignalScope("x", "y")))
        )
    db.reject_write = True
    assert not owner.acknowledge(claim)


@pytest.mark.parametrize(
    "limit,lease", [(0, 1), (101, 1), (True, 1), (1, 0), (1, True), (1, 1.5), (1, 9007199254740991)]
)
def test_invalid_bounds_fail_before_database_work(records, limit, lease):
    _, owner = core(records)
    with pytest.raises(ValueError):
        owner.claim(limit=limit, lease_seconds=lease)


def test_transaction_and_rls_scope_are_required(records):
    db, owner = core(records)
    db.info.transaction_status = TransactionStatus.IDLE
    with pytest.raises(ValueError):
        owner.claim(limit=1, lease_seconds=10)
    assert not db.queries
    db.info.transaction_status = TransactionStatus.INTRANS
    db.scope = (SCOPE.tenant_id, "other")
    with pytest.raises(ValueError):
        owner.claim(limit=1, lease_seconds=10)
    assert len(db.queries) == 1


@pytest.mark.parametrize(
    "surface,change",
    [
        ("command", {"tenant_id": "foreign"}),
        ("command", {"application_project_id": "foreign"}),
        ("command", {"payload_ref": "other"}),
        ("command", {"kind": "create"}),
        ("command", {"sequence": True}),
        ("command", {"generation": 2}),
        ("command", {"deadline": NOW.isoformat()}),
        ("command", {"expected_objective_revision": 2}),
        ("binding", {"worker_build_id": "other"}),
        ("binding", {"namespace": "other"}),
        ("binding", {"case_id": "other"}),
        ("binding", {"generation": True}),
        ("binding", {"next_sequence": 2}),
        ("binding", {"task_queue": "other"}),
        ("binding", {"run_id": "run"}),
        ("binding", {"admission_open": 1}),
        ("binding", {"workflow_id": "\ud800"}),
        ("fence", {"generation_deadline": NOW.isoformat()}),
        ("handoff", {"state": "claimed"}),
        ("handoff", {"sequence": True}),
        ("handoff", {"handoff_kind": "start"}),
        ("handoff", {"extra": 1}),
        ("handoff", {"start_expires_at": NOW.isoformat()}),
        ("handoff", {"relay": None}),
        ("handoff", {"state": "notified"}),
    ],
)
def test_malformed_or_mismatched_records_fail_closed(records, surface, change):
    records[surface].update(change)
    with pytest.raises(ValueError):
        loaded(records)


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


@pytest.mark.parametrize(
    "surface,change",
    [
        ("fence", {"admission_open": False}),
        ("binding", {"admission_open": False}),
        ("fence", {"generation": 2}),
    ],
)
def test_closed_or_replaced_generation_is_only_reconciliation(records, surface, change):
    records[surface].update(change)
    before = canonical_json(records)
    db, owner = core(records)
    (claim,) = owner.claim(limit=1, lease_seconds=10)
    assert claim.reconciliation_required
    owner.unresolved(claim)
    assert canonical_json(records) == before
    assert db.receipt_status == "received"
