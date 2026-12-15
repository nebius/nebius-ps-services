"""Historical tuple validation; these synthetic originals grant no authority."""

import copy
import hashlib
from dataclasses import FrozenInstanceError

import pytest

from ai_support.cases.initial_original import (
    LIMIT,
    InitialOriginalError,
    read_initial_create_original,
)
from ai_support.contracts import ContractRegistry, canonical_json, strict_json

SCOPE = {"tenant_id": "tenant-original", "application_project_id": "project-original"}
IDENTITY = {
    "case_id": "case-original",
    "workflow_binding_id": "binding-original",
    "command_id": "command-original",
}
NOW = "2000-01-01T00:00:00+00:00"
LATER = "2000-01-01T00:00:01+00:00"
END = "2000-01-01T00:01:00+00:00"


def digest(value):
    return hashlib.sha256(canonical_json(value)).hexdigest()


def stored(record, **columns):
    raw = canonical_json(record)
    return {
        **SCOPE,
        **columns,
        "record": record,
        "record_digest": hashlib.sha256(raw).hexdigest(),
    }, raw


def original_rows():
    """Exact database-shaped fixture; no current human or worker is fabricated."""
    request = {
        "application_project_id": SCOPE["application_project_id"],
        "message": "Synthetic historical intake",
    }
    payload = {
        "source_operation": "create_case",
        "case_id": IDENTITY["case_id"],
        "actor_principal_id": "historical-person",
        "request": request,
        "request_digest": digest(
            {"operation": "create_case", "target": "/v1/cases", "body": request}
        ),
        "received_at": NOW,
        "expires_at": END,
        "initiating_authority": {
            "original_session_expires_at": END,
            "session_hash": "0" * 64,
            "principal_id": "historical-person",
            "identity_provider_id": "historical-provider",
            "provider_revision": 1,
            "recovery_generation": "historical-recovery",
        },
        "registration": {**SCOPE, "registration_id": "historical-registration"},
        "registration_head": {"revision": 1},
        "registration_observation_digest": "a" * 64,
        "policy": {"policy_id": "historical-policy"},
        "source_context": {**SCOPE, "principal_id": "historical-person"},
    }
    command = {
        "schema_version": 1,
        **SCOPE,
        **IDENTITY,
        "generation": 1,
        "run_id": None,
        "sequence": 1,
        "kind": "create",
        "principal_id": payload["actor_principal_id"],
        "audience_id": "original-audience",
        "payload_ref": IDENTITY["command_id"],
        "payload_digest": digest(payload),
        "expected_objective_revision": 1,
        "received_at": NOW,
        "deadline": END,
    }
    receipt = {
        key: command[key]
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
    receipt.update(status="applied", projection_version=1)
    initial = {
        "case_id": IDENTITY["case_id"],
        "application_project_id": SCOPE["application_project_id"],
        "generation": 1,
        "objective_revision": 1,
        "phase": "received",
        "execution_health": "healthy",
        "projection_version": 0,
        "updated_at": NOW,
        "delivery_status": "not_requested",
        "cleanup_pending": False,
        "events_cursor": "fixture-original-cursor",
        "steering": None,
        "authorization": None,
        "run_id": None,
        "investigation_command_id": None,
    }
    projection = {**initial, "projection_version": 1, "updated_at": LATER}
    event = {
        "schema_version": 1,
        **SCOPE,
        "case_id": IDENTITY["case_id"],
        "generation": 1,
        "workflow_binding_id": IDENTITY["workflow_binding_id"],
        "run_id": None,
        "sequence": 1,
        "event_id": "event-original",
        "event_type": "case_created",
        "observed_at": LATER,
        "committed_at": LATER,
        "actor_kind": "workflow",
        "correlation_id": IDENTITY["workflow_binding_id"],
        "causation_id": IDENTITY["command_id"],
        "projection_version": 1,
        "summary": "Synthetic original for reader qualification",
        "resource_refs": [],
    }
    binding = {
        "case_id": IDENTITY["case_id"],
        "generation": 1,
        "run_id": None,
        "next_sequence": 2,
        "objective_revision": 1,
        "admission_open": True,
        "generation_deadline": END,
        **{
            key: copy.deepcopy(payload[key])
            for key in ("registration", "policy", "registration_observation_digest")
        },
    }
    head = {
        **SCOPE,
        **IDENTITY,
        "generation": 1,
        "recovery_generation": "historical-recovery",
        "last_applied_sequence": 1,
        "last_transition_sequence": 1,
        "projection_version": 1,
        "event_sequence": 1,
    }
    decision = {
        "schema_version": 1,
        "operation": "commit_initial_create",
        **SCOPE,
        **IDENTITY,
        "generation": 1,
        "input_digest": command["payload_digest"],
        "transition_sequence": 1,
    }
    association = {**IDENTITY, "generation": 1, "transition_sequence": 1, "projection_version": 1}
    intake, iraw = stored(dict(IDENTITY), **IDENTITY)
    transition, traw = stored(
        receipt,
        **association,
        command_sequence=1,
        event_sequence=1,
        recovery_generation=head["recovery_generation"],
        decision_digest=digest(decision),
    )
    projected, praw = stored(projection, **association)
    committed, eraw = stored(event, **association, event_sequence=1, event_id=event["event_id"])
    admitted, araw = stored(initial, case_id=IDENTITY["case_id"])
    return [
        intake,
        iraw,
        {
            **SCOPE,
            "command_id": IDENTITY["command_id"],
            "workflow_binding_id": IDENTITY["workflow_binding_id"],
            "sequence": 1,
            "record": command,
        },
        {
            **SCOPE,
            "command_id": IDENTITY["command_id"],
            "input_kind": "case_create",
            "approval_id": None,
            "expected_version": None,
            "record": payload,
        },
        canonical_json(payload),
        {**SCOPE, "command_id": IDENTITY["command_id"], "record": copy.deepcopy(receipt)},
        {**SCOPE, "workflow_binding_id": IDENTITY["workflow_binding_id"], "record": binding},
        head,
        transition,
        traw,
        projected,
        praw,
        committed,
        eraw,
        admitted,
        araw,
    ]


class Snapshot:
    def __init__(self, rows):
        self.rows, self.calls = rows, []

    def execute(self, statement, parameters):
        self.calls.append((statement, parameters))
        return self

    def fetchall(self):
        return self.rows


@pytest.fixture(scope="module")
def registry():
    return ContractRegistry()


def read(db, registry, **changes):
    return read_initial_create_original(
        db, registry, **(SCOPE | {"case_id": IDENTITY["case_id"]} | changes)
    )


def replace_record(rows, index, changes):
    rows[index]["record"].update(changes)
    if index in (0, 3, 8, 10, 12, 14):
        rows[index + 1] = canonical_json(rows[index]["record"])
        if index != 3:
            rows[index]["record_digest"] = hashlib.sha256(rows[index + 1]).hexdigest()


def test_one_statement_immutable_detached_original(registry):
    rows = original_rows()
    db = Snapshot([rows])
    result = read(db, registry)
    assert len(db.calls) == 1 and db.calls[0][1] == (*SCOPE.values(), IDENTITY["case_id"])
    statement = db.calls[0][0].upper()
    assert statement.strip().startswith("SELECT") and "LIMIT 2" in statement
    assert all(
        word not in statement
        for word in ("FOR UPDATE", "FOR SHARE", "SESSION", "CLOCK_TIMESTAMP", "INSERT", "DELETE")
    )
    assert result.input_digest == digest(rows[3]["record"])
    assert result.receipt == result.transition
    assert strict_json(result.projection.canonical_bytes)["projection_version"] == 1
    assert strict_json(result.event.canonical_bytes)["event_type"] == "case_created"
    for target, name, value in (
        (result, "case_id", "changed"),
        (result.receipt, "digest", "f" * 64),
    ):
        with pytest.raises((FrozenInstanceError, AttributeError)):
            setattr(target, name, value)
    saved = result.input.canonical_bytes
    rows[3]["record"]["request"]["message"] = "Changed database adapter buffer"
    assert result.input.canonical_bytes == saved
    assert not hasattr(result, "authority") and not hasattr(result, "session")


@pytest.mark.parametrize("size", [0, 2])
def test_missing_or_ambiguous_refuses(registry, size):
    with pytest.raises(InitialOriginalError):
        read(Snapshot([original_rows() for _ in range(size)]), registry)


@pytest.mark.parametrize("key", ["tenant_id", "application_project_id", "case_id"])
@pytest.mark.parametrize("value", ["", "x" * 513, None, 1, True, "bad\x00id", "\ud800"])
def test_invalid_scope_never_queries(registry, key, value):
    db = Snapshot([original_rows()])
    with pytest.raises(InitialOriginalError):
        read(db, registry, **{key: value})
    assert db.calls == []


@pytest.mark.parametrize("index", [0, 2, 3, 5, 6, 7, 8, 10, 12, 14])
@pytest.mark.parametrize("key", ["tenant_id", "application_project_id"])
def test_every_member_full_scope(registry, index, key):
    rows = original_rows()
    rows[index][key] = "foreign"
    with pytest.raises(InitialOriginalError):
        read(Snapshot([rows]), registry)


@pytest.mark.parametrize(
    "index,key,value",
    [
        (0, "case_id", "foreign"),
        (2, "command_id", "foreign"),
        (3, "command_id", "foreign"),
        (5, "command_id", "foreign"),
        (6, "workflow_binding_id", "foreign"),
        (7, "command_id", "foreign"),
        (8, "workflow_binding_id", "foreign"),
        (10, "case_id", "foreign"),
        (12, "command_id", "foreign"),
        (14, "case_id", "foreign"),
        (3, "input_kind", "case_message"),
        (3, "approval_id", "approval"),
        (3, "expected_version", 1),
        (8, "decision_digest", "f" * 64),
        (8, "decision_digest", "a" * 63 + "\n"),
        (8, "recovery_generation", "foreign"),
        (12, "event_id", "foreign"),
        (7, "last_applied_sequence", 0),
        (7, "last_transition_sequence", 2),
        (7, "projection_version", 2),
        (7, "event_sequence", 2),
    ],
)
def test_metadata_associations_and_cursors(registry, index, key, value):
    rows = original_rows()
    rows[index][key] = value
    with pytest.raises(InitialOriginalError):
        read(Snapshot([rows]), registry)


@pytest.mark.parametrize(
    "index,key",
    [
        (7, "generation"),
        (8, "transition_sequence"),
        (8, "command_sequence"),
        (10, "projection_version"),
        (12, "event_sequence"),
        (2, "sequence"),
    ],
)
@pytest.mark.parametrize("value", [True, 1.0, "1", 0, 2, 2**53])
def test_exact_original_integer_columns(registry, index, key, value):
    rows = original_rows()
    rows[index][key] = value
    with pytest.raises(InitialOriginalError):
        read(Snapshot([rows]), registry)


@pytest.mark.parametrize(
    "index,change",
    [
        (2, {"kind": "message"}),
        (2, {"schema_version": True}),
        (2, {"generation": 1.0}),
        (2, {"sequence": 1.0}),
        (2, {"payload_ref": "foreign"}),
        (2, {"payload_digest": "f" * 64}),
        (2, {"case_id": "foreign"}),
        (2, {"run_id": "run"}),
        (3, {"source_operation": "message"}),
        (3, {"actor_principal_id": "foreign"}),
        (5, {"status": "received"}),
        (5, {"status": "rejected"}),
        (5, {"status": "expired"}),
        (5, {"projection_version": 0}),
        (5, {"sequence": 1.0}),
        (6, {"case_id": "foreign"}),
        (6, {"run_id": "run"}),
        (6, {"next_sequence": 1}),
        (6, {"policy": {"policy_id": "foreign"}}),
        (8, {"reason_code": "changed"}),
        (10, {"phase": "resolved"}),
        (10, {"delivery_status": "delivered"}),
        (10, {"run_id": "run"}),
        (10, {"objective_revision": 2}),
        (10, {"projection_version": 2}),
        (12, {"event_type": "conversation_changed"}),
        (12, {"actor_kind": "human"}),
        (12, {"correlation_id": "foreign"}),
        (12, {"causation_id": "foreign"}),
        (12, {"committed_at": NOW}),
        (14, {"projection_version": 1}),
    ],
)
def test_semantic_tamper_even_with_recomputed_record_pins(registry, index, change):
    rows = original_rows()
    replace_record(rows, index, change)
    with pytest.raises(InitialOriginalError):
        read(Snapshot([rows]), registry)


@pytest.mark.parametrize("index", [0, 3, 8, 10, 12, 14])
@pytest.mark.parametrize("mode", ["noncanonical", "different", "oversize", "absent", "duplicate"])
def test_canonical_original_bytes(registry, index, mode):
    rows = original_rows()
    raw = rows[index + 1]
    rows[index + 1] = {
        "noncanonical": b" " + raw,
        "different": b"{}",
        "oversize": b"x" * (LIMIT + 1),
        "absent": None,
        "duplicate": b'{"x":1,"x":1}',
    }[mode]
    with pytest.raises(InitialOriginalError):
        read(Snapshot([rows]), registry)


@pytest.mark.parametrize("index", [0, 8, 10, 12, 14])
def test_retained_digest_required(registry, index):
    rows = original_rows()
    rows[index]["record_digest"] = "f" * 64
    with pytest.raises(InitialOriginalError):
        read(Snapshot([rows]), registry)


def test_later_head_and_expired_session_do_not_replace_original(registry):
    rows = original_rows()
    original = read(Snapshot([copy.deepcopy(rows)]), registry)
    rows[7].update(
        last_applied_sequence=17,
        last_transition_sequence=17,
        projection_version=12,
        event_sequence=12,
    )
    rows[6]["record"]["next_sequence"] = 21
    assert read(Snapshot([rows]), registry) == original
    assert (
        strict_json(original.input.canonical_bytes)["initiating_authority"][
            "original_session_expires_at"
        ]
        == END
    )


@pytest.mark.parametrize(
    "error", [KeyboardInterrupt(), SystemExit(), MemoryError(), RuntimeError("system")]
)
def test_unrelated_errors_and_cancellation_propagate(registry, error):
    class Broken:
        def execute(self, *_):
            raise error

    with pytest.raises(type(error)):
        read(Broken(), registry)


@pytest.mark.parametrize(
    "path,value",
    [
        (("source_operation",), "other"),
        (("case_id",), "foreign-case"),
        (("actor_principal_id",), "foreign-person"),
        (("request", "application_project_id"), "foreign-project"),
        (("initiating_authority", "principal_id"), "foreign-person"),
        (("source_context", "tenant_id"), "foreign-tenant"),
        (("source_context", "application_project_id"), "foreign-project"),
        (("source_context", "principal_id"), "foreign-person"),
        (("registration", "tenant_id"), "foreign-tenant"),
        (("policy", "policy_id"), "foreign-policy"),
        (("received_at",), LATER),
        (("expires_at",), NOW),
    ],
)
def test_rebound_input_still_requires_original_associations(registry, path, value):
    rows = original_rows()
    node = rows[3]["record"]
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    rows[4] = canonical_json(rows[3]["record"])
    rows[2]["record"]["payload_digest"] = digest(rows[3]["record"])
    rows[8]["decision_digest"] = digest(
        {
            "schema_version": 1,
            "operation": "commit_initial_create",
            **SCOPE,
            **IDENTITY,
            "generation": 1,
            "input_digest": rows[2]["record"]["payload_digest"],
            "transition_sequence": 1,
        }
    )
    with pytest.raises(InitialOriginalError):
        read(Snapshot([rows]), registry)


@pytest.mark.parametrize("index", [0, 2, 3, 5, 6, 7, 8, 10, 12, 14])
def test_each_missing_member_refuses(registry, index):
    rows = original_rows()
    rows[index] = None
    with pytest.raises(InitialOriginalError):
        read(Snapshot([rows]), registry)
