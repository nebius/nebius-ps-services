"""The trusted Memory receipt lookup must be scoped before revealing a replay."""

import json
from dataclasses import asdict, replace
from datetime import timedelta

import pytest
from tests.unit.test_memory_admission import NOW, access_record, digest, record, reference
from tests.unit.test_memory_admission import arguments as arguments
from tests.unit.test_memory_admission import schema_bytes as schema_bytes

from ai_support.contracts import canonical_json
from ai_support.knowledge.lineage_closure import Context, Scope
from ai_support.memory.submission import (
    IngestionLookup,
    ReceiptLookup,
    SavedResponse,
    SubmissionKey,
    _ingestion_status,
    _resolve_submission,
    _response_digest,
    _submission_request,
)

KEY = "0123456789abcdef"
OPERATION = "submit_memory_candidate"
TARGET = "/internal/v1/memory/candidates"


def prepare(arguments, *, project="project", key=KEY, **values):
    candidate = json.loads(arguments["submission"].body) | values
    return _submission_request(
        record("MemorySubmissionToolInput", {"idempotency_key": key, "candidate": candidate}),
        tenant_id="tenant",
        application_project_id=project,
        producer_principal_id="producer",
        schema_bytes=arguments["schema_bytes"],
    )


def current(arguments, *, project="project"):
    access = access_record(application_project_id=project)
    context = replace(
        arguments["context"],
        scope=replace(arguments["context"].scope, application_project_id=project),
        principal="producer",
        purpose=OPERATION,
    )
    return dict(
        access=access,
        expected_access_digest=access.sha256,
        context=context,
        schema_bytes=arguments["schema_bytes"],
        now=NOW,
    )


def saved(arguments, request, **values):
    data = json.loads(arguments["receipt"].body) | values
    return SavedResponse(
        request.key,
        request.request_digest,
        record("MemoryIngestionReceipt", data),
        NOW + timedelta(seconds=5),
        3,
    )


def lookup(request, response=None, *, state="committed"):
    expected = None if response is None else _response_digest(response)
    context = Context(
        Scope(request.key.tenant_id, request.key.application_project_id),
        "memory",
        request.key.producer_principal_id,
        "scope-binding",
        OPERATION,
        "urn:memory:audience",
        "generation",
        7,
        "request",
    )
    return ReceiptLookup(request.key, context, NOW, state, True, response, expected)


def test_transport_key_is_separate_from_canonical_body_and_exact_operation(arguments):
    request = prepare(arguments)
    assert request.key == SubmissionKey("tenant", "project", "producer", OPERATION, TARGET, KEY)
    assert request.body == arguments["submission"].body and KEY.encode() not in request.body
    assert request.request_digest == digest(
        canonical_json({"operation": OPERATION, "target": TARGET, "body": json.loads(request.body)})
    )
    other = prepare(arguments, key="abcdefghijklmnop")
    assert other.key != request.key and other.request_digest == request.request_digest
    assert prepare(arguments, proposal="different").request_digest != request.request_digest


def test_committed_identity_returns_original_receipt_and_expiry(arguments):
    request = prepare(arguments)
    original = saved(arguments, request)
    result = _resolve_submission(request, lookup(request, original), **current(arguments))
    assert result.code == "replay" and result.receipt == original.receipt
    assert result.receipt is not original.receipt
    assert result.expires_at == original.expires_at and result.retry_after_seconds == 3
    assert result.location == "/internal/v1/memory/ingestions/ingestion"
    assert result.qualified_for_runtime is False and KEY not in repr(result)


def test_same_key_and_request_cannot_retrieve_or_conflict_with_another_project(arguments):
    first = prepare(arguments)
    other = prepare(arguments, project="other")
    assert other.request_digest == first.request_digest and other.key != first.key
    original = saved(arguments, first)
    for request in [other, prepare(arguments, project="other", proposal="changed")]:
        result = _resolve_submission(
            request, lookup(first, original), **current(arguments, project="other")
        )
        assert (result.code, result.receipt, result.location) == ("unresolved", None, None)
    # The original project reference also prevents a new cross-project ingestion.
    result = _resolve_submission(
        other, lookup(other, state="absent"), **current(arguments, project="other")
    )
    assert result.code == "submission_denied"


def test_project_owned_candidate_and_status_are_independent(arguments):
    ref = reference(application_project_id="other")
    request = prepare(arguments, project="other", evidence_references=[asdict(ref)])
    other = current(arguments, project="other")
    result = _resolve_submission(request, lookup(request, state="absent"), **other)
    assert result.code == "needs_admission" and result.receipt is None
    original = saved(arguments, request, application_project_id="other", ingestion_id="other-id")
    replay = _resolve_submission(request, lookup(request, original), **other)
    assert replay.location.endswith("/other-id")


@pytest.mark.parametrize("state", ["purged", "unresolved"])
def test_unknown_commit_or_lawful_purge_never_means_absent(arguments, state):
    request = prepare(arguments)
    result = _resolve_submission(request, lookup(request, state=state), **current(arguments))
    assert result.code == "unresolved" and result.receipt is None


def test_replay_current_receipt_right_precedes_scope_and_changed_body_disclosure(arguments):
    request = prepare(arguments)
    original = saved(arguments, request)
    data = current(arguments)
    access = access_record(scope_ids=["narrower"])
    data.update(access=access, expected_access_digest=access.sha256)
    changed = prepare(arguments, proposal="changed")
    retained = lookup(request, original)
    assert _resolve_submission(request, retained, **data).code == "replay"
    assert (
        _resolve_submission(request, lookup(request, state="absent"), **data).code
        == "submission_denied"
    )
    for attempt in (request, changed):
        hidden = _resolve_submission(attempt, replace(retained, receipt_allowed=False), **data)
        assert (hidden.code, hidden.location, hidden.receipt) == ("receipt_denied", None, None)
    assert _resolve_submission(changed, retained, **data).code == "conflict"


def test_expired_replay_preserves_location_and_changed_body_conflict(arguments):
    request = prepare(arguments)
    expired = replace(saved(arguments, request), expires_at=NOW)
    retained = lookup(request, expired)
    result = _resolve_submission(request, retained, **current(arguments))
    assert result.code == "expired" and result.receipt is None
    assert result.location == "/internal/v1/memory/ingestions/ingestion"
    assert (
        _resolve_submission(
            prepare(arguments, proposal="changed"), retained, **current(arguments)
        ).code
        == "conflict"
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"tenant_id": "another"},
        {"application_project_id": "other"},
        {"producer_principal_id": "other"},
        {"processing_status": "completed"},
        {"ingestion_id": "../escape"},
        {"received_at": "2026-01-01T00:00:01Z"},
    ],
)
def test_wrong_saved_response_or_later_processing_projection_is_not_an_original(arguments, changes):
    request = prepare(arguments)
    retained = lookup(request, saved(arguments, request, **changes))
    result = _resolve_submission(request, retained, **current(arguments))
    assert result.code == "unresolved" and result.receipt is result.location is None


def test_saved_original_cannot_cross_transport_keys_under_the_same_identity(arguments):
    request = prepare(arguments)
    first = prepare(arguments, key="second-retry-key")
    assert request.request_digest == first.request_digest
    result = _resolve_submission(
        request, lookup(request, saved(arguments, first)), **current(arguments)
    )
    assert (result.code, result.location, result.receipt) == ("unresolved", None, None)


@pytest.mark.parametrize("change", ["receipt", "expires_at", "delay", "digest"])
def test_saved_original_pin_covers_full_response_and_request(arguments, change):
    request = prepare(arguments)
    original = saved(arguments, request)
    stored = lookup(request, original)
    altered = {
        "receipt": saved(arguments, request, ingestion_id="elsewhere"),
        "expires_at": replace(original, expires_at=NOW + timedelta(days=1)),
        "delay": replace(original, retry_after_seconds=4),
        "digest": replace(original, request_digest=digest("other")),
    }[change]
    result = _resolve_submission(request, replace(stored, response=altered), **current(arguments))
    assert (result.code, result.location, result.receipt) == ("unresolved", None, None)


def test_original_cannot_first_exist_at_the_expiry_instant(arguments):
    request = prepare(arguments)
    original = replace(saved(arguments, request), expires_at=NOW - timedelta(seconds=1))
    result = _resolve_submission(request, lookup(request, original), **current(arguments))
    assert result.code == "unresolved" and result.location is None


@pytest.mark.parametrize("field", ["body", "digest", "observed_at", "state", "response"])
def test_inconsistent_owner_observation_never_opens_an_admission(arguments, field):
    request = prepare(arguments)
    stored = lookup(request, saved(arguments, request))
    if field == "body":
        request = replace(request, body=prepare(arguments, proposal="changed").body)
    elif field == "digest":
        request = replace(request, request_digest=digest("changed"))
    else:
        value = {
            "observed_at": NOW - timedelta(seconds=1),
            "state": "absent",
            "response": None,
        }[field]
        stored = replace(stored, **{field: value})
    result = _resolve_submission(request, stored, **current(arguments))
    assert result.code == "unresolved" and result.location is result.receipt is None


@pytest.mark.parametrize(
    "change",
    [
        {"expires_at": "2026-01-01T00:00:00Z"},
        {"authorization_epoch": 6},
        {"server_id": "support-memory-read", "capabilities": ["memory:read"]},
        {"principal_id": "other"},
        {"tenant_id": "other"},
        {"application_project_id": "other"},
        {"audience": "urn:wrong"},
    ],
)
def test_invalid_current_access_hides_stored_original_even_if_malformed(arguments, change):
    request = prepare(arguments)
    data = current(arguments)
    access = access_record(**change)
    data.update(access=access, expected_access_digest=access.sha256)
    result = _resolve_submission(request, replace(lookup(request), response=object()), **data)
    assert (result.code, result.location, result.receipt) == ("access_denied", None, None)


@pytest.mark.parametrize(
    "change",
    [
        {"scope_binding": "different"},
        {"recovery_generation": "recovered"},
        {"authorization_epoch": 8},
        {"request_id": "another"},
    ],
)
def test_lookup_cannot_borrow_receipt_policy_from_another_context(arguments, change):
    request = prepare(arguments)
    data = current(arguments)
    data["context"] = replace(data["context"], **change)
    if "authorization_epoch" in change:
        access = access_record(**change)
        data.update(access=access, expected_access_digest=access.sha256)
    for retained in [lookup(request, saved(arguments, request)), lookup(request, state="absent")]:
        result = _resolve_submission(request, retained, **data)
        assert result.code == "unresolved" and result.location is result.receipt is None


def test_unauthorized_replay_never_touches_the_response(arguments):
    request = prepare(arguments)
    retained = replace(lookup(request), receipt_allowed=False, response=object())
    result = _resolve_submission(request, retained, **current(arguments))
    assert (result.code, result.location, result.receipt) == ("receipt_denied", None, None)


@pytest.mark.parametrize("field", ["flag", "poll_delay", "tool", "key", "access", "digest"])
def test_malformed_inputs_fail_closed_without_disclosing_material(arguments, field):
    request = prepare(arguments)
    data = current(arguments)
    original = saved(arguments, request)
    retained = lookup(request, original)
    with pytest.raises(ValueError) as exc:
        if field == "flag":
            retained = replace(retained, receipt_allowed=1)
        elif field == "poll_delay":
            retained = lookup(request, replace(original, retry_after_seconds=True))
        elif field == "tool":
            tool = record(
                "MemorySubmissionToolInput",
                {"idempotency_key": KEY, "candidate": json.loads(request.body)},
            )
            _submission_request(
                replace(tool, sha256=digest("forged")),
                tenant_id="tenant",
                application_project_id="project",
                producer_principal_id="producer",
                schema_bytes=arguments["schema_bytes"],
            )
        elif field == "key":
            request = replace(request, key=replace(request.key, target=TARGET + "/"))
        elif field == "access":
            data["access"] = request
        else:
            retained = replace(retained, expected_response_digest="abcdef")
        _resolve_submission(request, retained, **data)
    assert KEY not in str(exc.value) and "Retain exact" not in str(exc.value)


def test_same_body_same_key_two_committed_projects_replay_only_their_own_receipts(arguments):
    # A retry does not re-open current target admission. This fixture supplies
    # already committed responses and tests only the scoped receipt lookup.
    one = prepare(arguments)
    two = prepare(arguments, project="two")
    assert one.body == two.body and one.key.key == two.key.key
    for request in [one, two]:
        project = request.key.application_project_id
        original = saved(arguments, request, application_project_id=project, ingestion_id=project)
        result = _resolve_submission(
            request, lookup(request, original), **current(arguments, project=project)
        )
        assert result.code == "replay" and result.receipt == original.receipt
        assert result.location == "/internal/v1/memory/ingestions/" + project


def poll(arguments, **changes):
    data = current(arguments)
    context = replace(data["context"], purpose="get_ingestion_status")
    data.update(context=context)
    original = arguments["receipt"]
    body = (
        json.loads(original.body)
        | {"updated_at": "2026-01-01T00:00:00Z", "processing_status": "extracting"}
        | changes
    )
    status = record("MemoryIngestionReceipt", body)
    observation = IngestionLookup(
        context, NOW, "ingestion", True, original, original.sha256, status, status.sha256
    )
    return record("MemoryResourceRequest", {"id": "ingestion"}), observation, data


SETTLED = {"exact": "ready", "lexical": "ready", "graph": "not_required", "vector": "unavailable"}


@pytest.mark.parametrize(
    "state",
    ["queued", "extracting", "validating", "indexing", "completed", "failed", "quarantined"],
)
def test_poll_is_a_sanitized_independent_receipt_read(arguments, state):
    changes = {"processing_status": state}
    if state == "completed":
        changes.update(readiness=SETTLED, memory_revision_ids=["revision"])
    tool, owner, data = poll(arguments, **changes)
    access = access_record(scope_ids=["unrelated"])
    data.update(access=access, expected_access_digest=access.sha256)
    decision = _ingestion_status(tool, owner, **data)
    assert decision.code == "status" and decision.receipt == owner.current
    assert decision.receipt is not owner.current and decision.qualified_for_runtime is False
    assert decision.expires_at is decision.location is decision.retry_after_seconds is None


@pytest.mark.parametrize(
    "change",
    [
        {"input_digest": digest("wrong")},
        {"input_manifest_id": "other"},
        {"ingestion_id": "other"},
        {"received_at": "2025-12-31T23:59:57Z"},
        {"updated_at": "2025-12-31T23:59:58.999999999Z"},
        {"updated_at": "2026-01-01T00:00:00.000000001Z"},
        {"processing_status": "completed", "readiness": SETTLED | {"graph": "pending"}},
        {"application_project_id": "other"},
        {"tenant_id": "other"},
        {"producer_principal_id": "other"},
    ],
)
def test_current_projection_must_preserve_original_identity_and_settle_before_completion(
    arguments, change
):
    tool, owner, data = poll(arguments, **change)
    result = _ingestion_status(tool, owner, **data)
    assert result.receipt is None and result.code == "unresolved"


@pytest.mark.parametrize(
    "change",
    [
        {"observed_at": NOW - timedelta(seconds=1)},
        {"ingestion_id": "other"},
        {"expected_current_digest": digest("different")},
        {"expected_original_digest": digest("different")},
        {"original": None},
        {"current": None},
    ],
)
def test_poll_never_substitutes_a_stale_or_partial_observation(arguments, change):
    tool, owner, data = poll(arguments)
    result = _ingestion_status(tool, replace(owner, **change), **data)
    assert result.receipt is result.location is None and result.code == "unresolved"


def test_poll_is_not_authorized_by_submit_or_by_knowledge_of_original_id(arguments):
    tool, owner, data = poll(arguments)
    hidden = replace(owner, original=object(), current=object(), receipt_allowed=False)
    result = _ingestion_status(tool, hidden, **data)
    assert result.code == "receipt_denied" and result.receipt is None
    data.update(context=replace(data["context"], purpose=OPERATION))
    result = _ingestion_status(tool, owner, **data)
    assert result.code == "access_denied" and result.receipt is None


@pytest.mark.parametrize("identifier", ["..", "a/b", "?", "%2F", "white space", "example\n"])
def test_poll_rejects_ambiguous_path_identifiers(arguments, identifier):
    _, owner, data = poll(arguments)
    with pytest.raises(ValueError):
        _ingestion_status(record("MemoryResourceRequest", {"id": identifier}), owner, **data)


@pytest.mark.parametrize(
    "field", ["tenant_id", "application_project_id", "producer_principal_id", "ingestion_id"]
)
def test_two_consistent_foreign_poll_records_do_not_establish_ownership(arguments, field):
    change = {field: "other"}
    tool, owner, data = poll(arguments, **change)
    other = record("MemoryIngestionReceipt", json.loads(owner.original.body) | change)
    owner = replace(owner, original=other, expected_original_digest=other.sha256)
    result = _ingestion_status(tool, owner, **data)
    assert result.code == "unresolved" and result.receipt is None


@pytest.mark.parametrize(
    "field", ["context", "access", "current", "original", "tool", "receipt_allowed"]
)
def test_poll_requires_the_actual_current_grant_and_validated_bytes(arguments, field):
    tool, owner, data = poll(arguments)
    if field == "context":
        owner = replace(owner, context=replace(owner.context, recovery_generation="prior"))
    elif field == "access":
        data.update(expected_access_digest=digest("other"))
    elif field == "tool":
        with pytest.raises(ValueError):
            _ingestion_status(replace(tool, sha256=digest("other")), owner, **data)
        return
    elif field == "receipt_allowed":
        with pytest.raises(ValueError):
            _ingestion_status(tool, replace(owner, receipt_allowed=1), **data)
        return
    else:
        changed = replace(getattr(owner, field), sha256=digest("wrong digest"))
        owner = replace(owner, **{field: changed, "expected_" + field + "_digest": changed.sha256})
    result = _ingestion_status(tool, owner, **data)
    assert result.code == ("access_denied" if field == "access" else "unresolved")
    assert result.receipt is None


def test_response_pin_is_required_even_after_authorization(arguments):
    request = prepare(arguments)
    stored = lookup(request, saved(arguments, request))
    for observation in (
        replace(stored, expected_response_digest=None),
        replace(stored, response=None, state="absent"),
    ):
        result = _resolve_submission(request, observation, **current(arguments))
        assert result.code == "unresolved" and result.receipt is None
