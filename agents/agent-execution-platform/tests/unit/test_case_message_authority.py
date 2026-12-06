"""Real producer/resolver collaboration at the SQL boundary, without live grants."""

import copy
from contextlib import nullcontext
from dataclasses import FrozenInstanceError
from datetime import timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from psycopg import OperationalError
from tests.unit import test_case_authority_context as base
from tests.unit import test_case_messages as messages

from ai_support.cases.authority import CaseAuthority, resolve_initiating_authority, sha
from ai_support.cases.message_authority import INPUT_KEYS, resolve_pending_message_authority
from ai_support.contracts import canonical_json
from ai_support.domain import CurrentAuthorityError


@pytest.fixture
def pending_context():
    def create(*, source=False, shared=False, message="Additional information"):
        domain, old, request, token = base.context.__wrapped__()
        db = messages.MessageDatabase(old)
        domain.pool = SimpleNamespace(connection=lambda: nullcontext(db))
        context = domain, db, request, token
        _, initial, original = base.produce(context, source=source)
        if shared:
            # Fixture-only creator identity; current contributor still resolves
            # through the real original-session and permission owners.
            initial["principal_id"] = original["actor_principal_id"] = "other-creator"
            original["initiating_authority"]["principal_id"] = "other-creator"
            original["source_context"]["principal_id"] = "other-creator"
            initial["payload_digest"] = sha(original)
            db.raw[initial["command_id"]] = canonical_json(original)
        response = messages.submit(
            context,
            initial["case_id"],
            body={"message": message, "generation": 1, "expected_objective_revision": 1},
        )
        identity = response[1]["command_id"]
        return context, copy.deepcopy(db.commands[identity]), copy.deepcopy(db.inputs[identity])

    return create


def resolve(context, command, payload):
    domain, db, _, _ = context
    return resolve_pending_message_authority(
        db, domain, db.records["parsed_settings"], command, payload
    )


def business(db):
    # Jsonb adapters compare by identity, so snapshot persisted values and the
    # write history separately instead of deep-copying adapter objects.
    return copy.deepcopy((db.tables, db.commands, db.inputs, db.raw, db.retries)), tuple(
        query for query, _ in db.inserted
    )


def reject(context, command, payload, outcome="unavailable"):
    db = context[1]
    before, count = business(db), len(db.queries)
    with pytest.raises(CurrentAuthorityError) as error:
        resolve(context, command, payload)
    assert error.value.outcome == outcome
    assert str(error.value) == "Current authority unavailable"
    assert business(db) == before
    assert all(query.startswith("SELECT") for query, _ in db.queries[count:])


@pytest.mark.parametrize("source", [False, True], ids=["source-absent", "source-present"])
@pytest.mark.parametrize("shared", [False, True], ids=["own-case", "shared-case"])
def test_observes_original_contributor_without_business_or_public_session_effects(
    pending_context, monkeypatch, source, shared
):
    context, command, payload = pending_context(source=source, shared=shared)
    domain, db, _, _ = context
    before = business(db)
    monkeypatch.setattr(domain, "session_view", lambda *_: pytest.fail("No public session"))
    observed = resolve(context, command, payload)
    assert (
        observed.current_project_authority.current_session.session_id
        == payload["initiating_authority"]["session_hash"]
    )
    assert observed.source_context.record == payload["source_context"]
    assert business(db) == before
    assert "session_hash" not in repr(observed)
    with pytest.raises(FrozenInstanceError):
        observed.source_context = None
    observed.source_context.record["audience"]["members"].clear()
    assert observed.source_context.record["audience"]["members"]
    # The unchanged create-only entry point must not become a message grant.
    with pytest.raises(CurrentAuthorityError) as error:
        resolve_initiating_authority(db, domain, command, payload)
    assert error.value.outcome == "unavailable"


@pytest.mark.parametrize("field", sorted(INPUT_KEYS))
def test_closed_input_requires_all_thirteen_fields(pending_context, field):
    context, command, payload = pending_context()
    del payload[field]
    command["payload_digest"] = sha(payload)
    reject(context, command, payload)


@pytest.mark.parametrize("target", ["payload", "reference"])
def test_extra_input_or_original_session_fields_are_rejected(pending_context, target):
    context, command, payload = pending_context()
    (payload if target == "payload" else payload["initiating_authority"])["replacement"] = "none"
    command["payload_digest"] = sha(payload)
    reject(context, command, payload)


@pytest.mark.parametrize(
    "field,value",
    [
        ("kind", "create"),
        ("run_id", "unexpected-run"),
        ("sequence", 1),
        ("sequence", 2.0),
        ("generation", 2),
        ("generation", 1.0),
        ("expected_objective_revision", 2),
        ("expected_objective_revision", 1.0),
        ("payload_ref", "another-command"),
        ("case_id", "another-case"),
        ("principal_id", "another-person"),
        ("application_project_id", "another-project"),
        ("tenant_id", "another-tenant"),
        ("workflow_binding_id", "another-binding"),
        ("audience_id", "another-audience"),
        ("deadline", "2026-12-04T20:00:00+00:00"),
    ],
)
def test_command_identity_cannot_be_retargeted(pending_context, field, value):
    context, command, payload = pending_context()
    command[field] = value
    reject(context, command, payload)


@pytest.mark.parametrize(
    "field,value",
    [
        ("generation", 1.0),
        ("generation", True),
        ("expected_objective_revision", 1.0),
        ("expected_objective_revision", True),
        ("message", ""),
        ("message", "x" * 16001),
        ("message", "\x00"),
        ("message", "\ud800"),
    ],
)
def test_request_requires_exact_scalars_and_literal_valid_text(pending_context, field, value):
    context, command, payload = pending_context()
    payload["request"][field] = value
    reject(context, command, payload)


@pytest.mark.parametrize(
    "field", ["request_digest", "registration_observation_digest", "payload_digest"]
)
def test_digest_failure_cannot_establish_expiry_or_authority(pending_context, field):
    context, command, payload = pending_context()
    target = command if field == "payload_digest" else payload
    target[field] = "0" * 64
    if target is payload:
        command["payload_digest"] = sha(payload)
    context[1].now += timedelta(days=1)
    reject(context, command, payload)


@pytest.mark.parametrize("permissions", [[], ["chat.use"], ["case.contribute"]])
def test_both_current_permissions_are_required(pending_context, permissions):
    context, command, payload = pending_context()
    domain, db, _, _ = context
    domain.roles["narrow"] = {"scope": "project", "permissions": permissions}
    db.grants = [("narrow", "project-case")]
    reject(context, command, payload, "denied")


def test_existing_contribution_permissions_suffice_without_new_worker_grant(pending_context):
    context, command, payload = pending_context()
    domain, db, _, _ = context
    permissions = ["chat.use", "case.contribute"]
    domain.roles["contributor"] = {"scope": "project", "permissions": permissions}
    db.grants = [("contributor", "project-case")]
    assert resolve(
        context, command, payload
    ).current_project_authority.project_permissions == frozenset(permissions)


@pytest.mark.parametrize(
    "message", [" ", "🙂" * 16000], ids=["literal-whitespace", "unicode-upper-bound"]
)
def test_literal_message_is_validated_without_normalization(pending_context, message):
    context, command, payload = pending_context(message=message)
    before = copy.deepcopy(payload)
    resolve(context, command, payload)
    assert payload == before and payload["request"]["message"] == message


@pytest.mark.parametrize(
    "field,value,outcome",
    [
        ("revoked", True, "denied"),
        ("missing", True, "unavailable"),
        ("provider_state", "disabled", "denied"),
        ("provider_revision", 2, "denied"),
        ("access", "suspended", "denied"),
        ("project_status", "suspended", "denied"),
        ("session_hash", "0" * 64, "unavailable"),
    ],
)
def test_original_session_provider_and_content_fences(pending_context, field, value, outcome):
    context, command, payload = pending_context()
    setattr(context[1], field, value)
    reject(context, command, payload, outcome)


def test_later_session_never_substitutes_original_contributor(pending_context):
    context, command, payload = pending_context()
    db = context[1]
    original = payload["initiating_authority"]["session_hash"]
    db.session_hash = "e" * 64
    reject(context, command, payload)
    lookups = [
        params
        for query, params in db.queries
        if query.startswith("SELECT principal_id,identity_provider_id")
    ]
    assert lookups[-1] == (command["tenant_id"], original)


def test_shared_audience_membership_is_current(pending_context):
    context, command, payload = pending_context(shared=True)
    context[1].member = False
    reject(context, command, payload, "denied")


@pytest.mark.parametrize("record", ["binding", "principal_grant", "audience_grant"])
def test_current_validated_source_revocation_is_denied(pending_context, record):
    context, command, payload = pending_context(source=True)
    context[1].records[record]["revoked_at"] = base.NOW.isoformat()
    reject(context, command, payload, "denied")


@pytest.mark.parametrize("revoked", [None, base.NOW.isoformat()])
def test_source_cannot_be_retargeted_even_to_revoked_record(pending_context, revoked):
    context, command, payload = pending_context(source=True)
    context[1].records["binding"]["source_reference"]["object_id"] = "different-object"
    context[1].records["binding"]["revoked_at"] = revoked
    reject(context, command, payload)


@pytest.mark.parametrize(
    "record,field,value",
    [
        ("head", "observation_id", None),
        ("head", "recovery_generation", "old-recovery"),
        ("audience", "tenant_authorization_revision", 99),
        ("binding", "authorization_epoch", 99),
        ("principal_grant", "expires_at", base.NOW.isoformat()),
        ("audience_grant", "checked_at", (base.NOW - timedelta(seconds=301)).isoformat()),
    ],
)
def test_unavailable_current_authority_never_becomes_known_denial(
    pending_context, record, field, value
):
    context, command, payload = pending_context(source=True)
    context[1].records[record][field] = value
    reject(context, command, payload)


@pytest.mark.parametrize(
    "table,field,value",
    [
        ("case_fences", "generation", 2),
        ("case_fences", "recovery_generation", "old-recovery"),
        ("workflow_bindings", "generation", 2),
        ("workflow_bindings", "objective_revision", 2),
        ("workflow_bindings", "namespace", "different-namespace"),
        ("workflow_bindings", "worker_build_id", "different-build"),
    ],
)
def test_current_target_and_generation_pins_are_not_substitutable(
    pending_context, table, field, value
):
    context, command, payload = pending_context()
    identity = command["case_id"] if table == "case_fences" else command["workflow_binding_id"]
    context[1].tables[table][identity][field] = value
    reject(context, command, payload)


def test_closed_admission_and_expired_start_do_not_discard_received_message(pending_context):
    context, command, payload = pending_context()
    db = context[1]
    db.tables["case_fences"][command["case_id"]]["admission_open"] = False
    binding = db.tables["workflow_bindings"][command["workflow_binding_id"]]
    binding.update(admission_open=False, start_expires_at=base.NOW.isoformat())
    assert resolve(context, command, payload).source_context.record == payload["source_context"]


@pytest.mark.parametrize("wait", ["session", "case", "binding", "source", "denial"])
def test_original_deadline_is_rechecked_after_waits(pending_context, monkeypatch, wait):
    context, command, payload = pending_context()
    db = context[1]
    deadline = base.NOW + timedelta(seconds=1)
    command["deadline"] = payload["expires_at"] = deadline.isoformat()
    command["payload_digest"] = sha(payload)

    def expire():
        db.now = deadline

    if wait in {"case", "binding", "session"}:
        setattr(
            db,
            {"case": "after_fence", "binding": "after_binding", "session": "after_session_lock"}[
                wait
            ],
            expire,
        )
    else:
        original = CaseAuthority.historical_source

        def delayed(self, saved):
            result = original(self, saved)
            expire()
            if wait == "denial":
                raise CurrentAuthorityError("denied")
            return result

        monkeypatch.setattr(CaseAuthority, "historical_source", delayed)
    reject(context, command, payload, "expired")


@pytest.mark.parametrize("target,outcome", [("session", "expired"), ("source", "unavailable")])
def test_current_authority_expiry_after_source_read_is_rechecked(
    pending_context, monkeypatch, target, outcome
):
    context, command, payload = pending_context(source=True)
    db = context[1]
    deadline = base.NOW + timedelta(seconds=1)
    if target == "session":
        db.expires = deadline
    else:
        db.records["principal_grant"]["expires_at"] = deadline.isoformat()
    original = CaseAuthority.historical_source

    def delayed(self, saved):
        result = original(self, saved)
        db.now = deadline
        return result

    monkeypatch.setattr(CaseAuthority, "historical_source", delayed)
    reject(context, command, payload, outcome)


@pytest.mark.parametrize(
    "failure", [HTTPException(401), HTTPException(404), OperationalError("private")]
)
def test_unavailable_reads_are_sanitized_and_do_not_write(pending_context, monkeypatch, failure):
    context, command, payload = pending_context()

    def fail(_self):
        raise failure

    monkeypatch.setattr(CaseAuthority, "current", fail)
    reject(context, command, payload)
