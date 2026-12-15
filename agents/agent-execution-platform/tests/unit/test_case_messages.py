"""SQL-boundary component controls; native sessions/locking are a separate lane."""

import copy
from contextlib import contextmanager, nullcontext
from datetime import timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from psycopg.types.json import Jsonb
from starlette.requests import Request
from tests.unit import test_case_authority_context as base

from ai_support.cases.authority import sha
from ai_support.cases.service import Cases
from ai_support.contracts import canonical_json
from ai_support.domain import COOKIE
from ai_support.security import digest, seal


class MessageDatabase(base.Database):
    def __init__(self, previous):
        self.__dict__.update(previous.__dict__)
        self.tables = {
            name: {}
            for name in (
                "cases",
                "case_intakes",
                "case_messages",
                "case_fences",
                "workflow_bindings",
                "command_receipts",
                "command_handoffs",
            )
        }
        self.kinds, self.raw, self.retries = {}, {}, {}
        self.after_fence = self.after_binding = self.after_retry_write = lambda: None
        self.member = True
        self.transaction = self.atomic

    @contextmanager
    def atomic(self):
        names = ("tables", "commands", "inputs", "raw", "kinds", "retries", "inserted")
        snapshot = {name: copy.deepcopy(getattr(self, name)) for name in names}
        try:
            yield
        except BaseException:
            for name, value in snapshot.items():
                setattr(self, name, value)
            raise

    def execute(self, query, params=()):
        q = (query if isinstance(query, str) else query.as_string()).replace('"', "")
        if q.startswith("SELECT application_project_id FROM aep.cases"):
            return base.Rows([("project-case",)] if params[-1] in self.tables["cases"] else [])
        if q.startswith("SELECT c.sequence,c.record,i.input_kind"):
            self.queries.append((q, params))
            return base.Rows(
                [
                    (
                        c["sequence"],
                        c,
                        self.kinds[k],
                        self.inputs.get(k),
                        self.raw.get(k),
                        self.tables["command_receipts"].get(k),
                    )
                    for k, c in sorted(self.commands.items(), key=lambda item: item[1]["sequence"])
                    if c["workflow_binding_id"] == params[-1] and c["sequence"] > params[-2]
                ][:32]
            )
        if q.startswith("SELECT c.record,i.record,i.input_kind"):
            k = params[-1]
            return base.Rows([(self.commands[k], self.inputs[k], self.kinds[k])])
        if "FROM aep.idempotency_requests" in q:
            row = self.retries.get(tuple(params))
            return base.Rows(
                [] if row is None else [(row[2],)] if q.startswith("SELECT response") else [row]
            )
        if q.startswith("INSERT INTO aep.idempotency_requests"):
            self.retries[tuple(params[:5])] = (
                params[5],
                params[6],
                copy.deepcopy(params[7].obj),
                params[8],
                params[9],
            )
            self.after_retry_write()
            return base.Rows([(self.retries[tuple(params[:5])][2],)])
        if q.startswith("SELECT m.revision"):
            return base.Rows([(1,)] if self.member else [])
        for table, values in self.tables.items():
            if q.split("(")[0].rstrip() == "INSERT INTO aep." + table:
                values[params[2]] = copy.deepcopy(
                    next(v.obj for v in params if isinstance(v, Jsonb))
                )
                self.inserted.append((q, params))
                return base.Rows()
            if "FROM aep." + table + " " in q:
                self.queries.append((q, params))
                if table == "case_fences":
                    self.after_fence()
                if table == "workflow_bindings":
                    self.after_binding()
                value = values.get(params[-1])
                if value is None:
                    return base.Rows()
                return base.Rows(
                    [(value, canonical_json(value), sha(value))]
                    if "canonical_bytes" in q
                    else [(value,)]
                )
        if q.startswith("UPDATE aep.workflow_bindings"):
            self.tables["workflow_bindings"][params[-1]]["next_sequence"] = params[0]
            return base.Rows()
        result = super().execute(query, params)
        if q.startswith("INSERT INTO aep.command_inputs"):
            self.kinds[params[2]] = "case_message" if "'case_message'" in q else "case_create"
            self.raw[params[2]] = params[-1]
        return result


@pytest.fixture
def message_context():
    domain, old, request, token = base.context.__wrapped__()
    db = MessageDatabase(old)
    domain.pool = SimpleNamespace(connection=lambda: nullcontext(db))
    context = domain, db, request, token
    result, command, payload = base.produce(context)
    return context, result, command, payload


def submit(context, case_id, *, key="message-retry-key-1234", body=None, token=None):
    domain, db, _, initial_token = context
    token = token or initial_token
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "headers": [
                (b"cookie", (COOKIE + "=" + token).encode()),
                (b"idempotency-key", key.encode()),
                (b"origin", b"https://app.example.invalid"),
                (b"x-csrf-token", domain.csrf(token).encode()),
                (b"x-aep-contract-identity", sha(domain.identity).encode()),
            ],
        }
    )
    value = body or {
        "message": "Additional information",
        "generation": 1,
        "expected_objective_revision": 1,
    }
    with domain.session_context(request, "project-case", content=True) as current:
        service = Cases(domain, db.records["parsed_settings"])
        return service.admit(
            db,
            current.view,
            request,
            value,
            "https://app.example.invalid",
            current_authority=current.authority,
            case_id=case_id,
        )


def test_message_is_received_fifo_without_business_effects(message_context):
    context, _, initial, _ = message_context
    db = context[1]
    unchanged = {
        k: copy.deepcopy(db.tables[k])
        for k in ("cases", "case_messages", "case_intakes", "case_fences")
    }
    query_start = len(db.queries)
    result = submit(context, initial["case_id"])
    command_id = result[1]["command_id"]
    command, payload = db.commands[command_id], db.inputs[command_id]
    assert result[0] == 202 and result[1]["status"] == "received"
    assert command["kind"] == "message" and command["sequence"] == 2
    assert command["run_id"] is None and command["expected_objective_revision"] == 1
    assert payload["source_operation"] == "messages_case" and len(payload) == 13
    assert payload["initiating_authority"]["session_hash"] == db.session_hash
    assert canonical_json(payload) == db.raw[command_id]
    assert command["payload_digest"] == sha(payload)
    assert db.tables["command_handoffs"][command_id]["handoff_kind"] == "signal"
    assert db.tables["workflow_bindings"][initial["workflow_binding_id"]]["next_sequence"] == 3
    assert unchanged == {k: db.tables[k] for k in unchanged}
    assert db.tables["command_receipts"][initial["command_id"]]["status"] == "received"
    locks = [q for q, _ in db.queries[query_start:] if "FOR UPDATE" in q and "aep." in q]
    assert locks[0].startswith("SELECT idle_expires_at FROM aep.session_activity")
    assert locks[1].startswith("SELECT record FROM aep.case_fences")
    assert locks[2].startswith("SELECT record FROM aep.workflow_bindings")


def test_exact_authorized_retry_precedes_new_fences_and_keeps_original_session(message_context):
    context, _, initial, _ = message_context
    db = context[1]
    saved = submit(context, initial["case_id"])
    command_id = saved[1]["command_id"]
    retained = copy.deepcopy(db.inputs[command_id])
    db.tables["case_fences"][initial["case_id"]]["admission_open"] = False
    db.records["head"]["observation_id"] = None
    db.records["head"]["observation_digest"] = None
    token = seal(base.TOKEN_SECRET, "session", {"tenant_id": "tenant-case", "rotation": 2})
    db.session_hash = digest(token)
    assert submit(context, initial["case_id"], token=token) == saved
    assert (
        db.inputs[command_id] == retained
        and retained["initiating_authority"]["session_hash"] != db.session_hash
    )
    with pytest.raises(HTTPException) as error:
        submit(context, initial["case_id"], token=token, key="new-message-retry-123")
    assert error.value.status_code == 409


@pytest.mark.parametrize("change", ["generation", "objective", "sealed"])
def test_new_stale_or_sealed_request_has_no_mutation(message_context, change):
    context, _, initial, _ = message_context
    db = context[1]
    body = {"message": "More", "generation": 1, "expected_objective_revision": 1}
    if change == "generation":
        body["generation"] = 2
    if change == "objective":
        body["expected_objective_revision"] = 2
    if change == "sealed":
        db.tables["case_fences"][initial["case_id"]]["admission_open"] = False
    before = len(db.commands), len(db.retries)
    with pytest.raises(HTTPException) as error:
        submit(context, initial["case_id"], body=body)
    assert error.value.status_code == 409
    assert (len(db.commands), len(db.retries)) == before


def test_message_uses_new_session_and_generation_not_start_deadline(message_context):
    context, _, initial, original = message_context
    db = context[1]
    token = seal(base.TOKEN_SECRET, "session", {"tenant_id": "tenant-case", "rotation": 2})
    db.session_hash = digest(token)
    db.now += timedelta(minutes=3)
    result = submit(context, initial["case_id"], token=token)
    payload = db.inputs[result[1]["command_id"]]
    assert (
        payload["initiating_authority"]["session_hash"]
        != original["initiating_authority"]["session_hash"]
    )
    assert payload["expires_at"] > initial["deadline"]


@pytest.mark.parametrize("wait", ["after_fence", "after_binding", "after_retry_write"])
def test_current_session_expiry_after_wait_or_final_write_rolls_back(message_context, wait):
    context, _, initial, _ = message_context
    db = context[1]
    before = copy.deepcopy(db.commands)
    setattr(db, wait, lambda: setattr(db, "now", db.expires + timedelta(seconds=1)))
    with pytest.raises(HTTPException):
        submit(context, initial["case_id"])
    assert db.commands == before


@pytest.mark.parametrize(
    "fault", ["head", "registration", "observation", "recovery", "policy", "build"]
)
def test_bound_registration_and_current_head_cannot_drift(message_context, fault):
    context, _, initial, _ = message_context
    db = context[1]
    stream = db.tables["workflow_bindings"][initial["workflow_binding_id"]]
    if fault == "head":
        db.records["head"]["observation_id"] = None
    if fault == "registration":
        stream["registration"]["revision"] += 1
    if fault == "observation":
        stream["registration_observation_digest"] = "a" * 64
    if fault == "recovery":
        db.tables["case_fences"][initial["case_id"]]["recovery_generation"] = "other"
    if fault == "policy":
        stream["policy"]["digest"] = "f" * 64
    if fault == "build":
        stream["worker_build_id"] = "other"
    before = len(db.commands)
    with pytest.raises(HTTPException):
        submit(context, initial["case_id"])
    assert len(db.commands) == before


@pytest.mark.parametrize(
    "status",
    [
        "received",
        "reconciliation_required",
        "missing",
        "malformed",
        "applied",
        "rejected",
        "expired",
    ],
)
def test_capacity_counts_every_pending_kind_and_only_valid_final_receipts_release(
    message_context, status
):
    context, _, initial, _ = message_context
    domain, db, request, _ = context
    receipt = db.tables["command_receipts"][initial["command_id"]]
    if status == "missing":
        db.tables["command_receipts"].clear()
    elif status == "malformed":
        receipt.update(status="applied", sequence=999)
    else:
        receipt["status"] = status
        if status in {"rejected", "expired"}:
            receipt["reason_code"] = "test"
    registration = db.records["parsed_settings"].registrations[0]
    limits = SimpleNamespace(
        max_pending_commands=2,
        reserved_control_commands=1,
        max_pending_command_bytes=10**6,
        reserved_control_bytes=1,
    )
    with domain.session_context(request, "project-case", content=True) as current:
        service = Cases(domain, db.records["parsed_settings"])
        if status in {"applied", "rejected", "expired"}:
            service.capacity(
                db, current.view, initial["workflow_binding_id"], limits, {"new": True}
            )
        else:
            with pytest.raises(HTTPException) as error:
                service.capacity(
                    db, current.view, initial["workflow_binding_id"], limits, {"new": True}
                )
            assert error.value.status_code == 429
    assert registration.max_pending_commands > limits.max_pending_commands


@pytest.mark.parametrize("fault", ["missing", "digest", "bytes"])
def test_invalid_pending_input_cannot_count_as_zero(message_context, fault):
    context, _, initial, _ = message_context
    db = context[1]
    identity = initial["command_id"]
    if fault == "missing":
        db.inputs.pop(identity)
    if fault == "digest":
        db.commands[identity]["payload_digest"] = "a" * 64
    if fault == "bytes":
        db.raw[identity] = b"{}"
    # Test the capacity owner directly: Case access independently rejects missing intake input.
    domain, _, request, _ = context
    with (
        domain.session_context(request, "project-case", content=True) as current,
        pytest.raises(ValueError),
    ):
        Cases(domain, db.records["parsed_settings"]).capacity(
            db,
            current.view,
            initial["workflow_binding_id"],
            db.records["parsed_settings"].registrations[0],
        )


def test_approval_optional_bytes_are_counted_from_complete_record(message_context):
    context, _, initial, _ = message_context
    domain, db, request, _ = context
    payload = {"approval_id": "existing-approval", "request": {"message": "x" * 200}}
    command = {
        **initial,
        "command_id": "control-command",
        "payload_ref": "control-command",
        "kind": "approval",
        "sequence": 2,
        "payload_digest": sha(payload),
    }
    db.commands["control-command"] = command
    db.inputs["control-command"] = payload
    db.kinds["control-command"] = "approval"
    limits = SimpleNamespace(
        max_pending_commands=100,
        reserved_control_commands=1,
        max_pending_command_bytes=len(db.raw[initial["command_id"]]) + len(canonical_json(payload)),
        reserved_control_bytes=1,
    )
    with domain.session_context(request, "project-case", content=True) as current:
        with pytest.raises(HTTPException) as error:
            Cases(domain, db.records["parsed_settings"]).capacity(
                db, current.view, initial["workflow_binding_id"], limits
            )
        assert error.value.status_code == 429


@pytest.mark.parametrize("permission", ["chat.use", "case.contribute"])
def test_new_and_retry_require_both_current_contributor_permissions(message_context, permission):
    context, _, initial, _ = message_context
    saved = submit(context, initial["case_id"])
    domain, db, request, _ = context
    with domain.session_context(request, "project-case", content=True) as current:
        current.view["project_permissions"]["permissions"].remove(permission)
        with pytest.raises(HTTPException) as error:
            Cases(domain, db.records["parsed_settings"]).authorize_receipt(
                db, current.view, saved[1]["command_id"]
            )
        assert error.value.status_code == 404


def test_message_operation_requires_no_case_read_or_task_start(message_context):
    context, _, initial, _ = message_context
    domain, db, _, _ = context
    domain.roles["contributor-only"] = {
        "scope": "project",
        "permissions": ["chat.use", "case.contribute"],
    }
    db.grants = [("contributor-only", "project-case")]
    assert submit(context, initial["case_id"])[0] == 202


@pytest.mark.parametrize("member", [True, False])
def test_shared_case_uses_current_membership_and_new_contributor_reference(message_context, member):
    context, _, initial, original = message_context
    db = context[1]
    command_id = initial["command_id"]
    # Component fixture models a Case created by another principal. Native
    # identity/grant publication remains the existing fixture owner's concern.
    db.inputs[command_id]["actor_principal_id"] = "original-creator"
    db.commands[command_id]["principal_id"] = "original-creator"
    db.commands[command_id]["payload_digest"] = sha(db.inputs[command_id])
    db.raw[command_id] = canonical_json(db.inputs[command_id])
    db.member = member
    if member:
        result = submit(context, initial["case_id"])
        payload = db.inputs[result[1]["command_id"]]
        assert payload["actor_principal_id"] == "person-case"
        assert payload["initiating_authority"]["principal_id"] == "person-case"
        assert payload["source_context"]["audience"] == original["source_context"]["audience"]
    else:
        with pytest.raises(HTTPException) as error:
            submit(context, initial["case_id"])
        assert error.value.status_code == 404


def test_generation_expiry_is_rechecked_after_final_retry_write(message_context):
    context, _, initial, _ = message_context
    db = context[1]
    before = copy.deepcopy(db.commands)
    # This source-free generation still expires independently of the original
    # start intent; the final check cannot publish after its stored ceiling.
    db.after_retry_write = lambda: setattr(db, "now", db.now + timedelta(hours=1))
    with pytest.raises(HTTPException):
        submit(context, initial["case_id"])
    assert db.commands == before


def test_pending_tail_after_finalized_history_still_consumes_capacity(message_context):
    context, _, initial, _ = message_context
    domain, db, request, _ = context
    original_receipt = db.tables["command_receipts"][initial["command_id"]]
    original_receipt["status"] = "applied"
    for position in range(2, 36):
        identity = "history-command-" + str(position)
        db.commands[identity] = {
            **initial,
            "command_id": identity,
            "payload_ref": identity,
            "sequence": position,
            "kind": "message",
        }
        db.inputs[identity] = copy.deepcopy(db.inputs[initial["command_id"]])
        db.raw[identity] = db.raw[initial["command_id"]]
        db.kinds[identity] = "case_message"
        if position != 35:
            db.tables["command_receipts"][identity] = {
                **original_receipt,
                "command_id": identity,
                "sequence": position,
            }
    limits = SimpleNamespace(
        max_pending_commands=2,
        reserved_control_commands=1,
        max_pending_command_bytes=10**6,
        reserved_control_bytes=1,
    )
    with domain.session_context(request, "project-case", content=True) as current:
        service = Cases(domain, db.records["parsed_settings"])
        with pytest.raises(HTTPException) as error:
            service.capacity(
                db, current.view, initial["workflow_binding_id"], limits, {"new": True}
            )
        assert error.value.status_code == 429


@pytest.mark.parametrize("field", ["generation", "expected_objective_revision"])
def test_integral_float_cannot_alias_an_exact_integer_retry(message_context, field):
    context, _, initial, _ = message_context
    body = {"message": "More details", "generation": 1, "expected_objective_revision": 1}
    assert submit(context, initial["case_id"], body=body)[0] == 202
    aliased = {**body, field: 1.0}
    assert canonical_json(aliased) == canonical_json(body)
    with pytest.raises(HTTPException) as error:
        submit(context, initial["case_id"], body=aliased)
    assert error.value.status_code == 422
    with pytest.raises(HTTPException) as error:
        submit(context, initial["case_id"], body=aliased, key="fresh-float-key-1234")
    assert error.value.status_code == 422
