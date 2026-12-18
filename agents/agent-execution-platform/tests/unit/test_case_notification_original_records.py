"""Closed original bounds and binding failures, without issuer substitution."""

import copy

import pytest
from tests.fixtures.case_notification_original import original_tuple

from ai_support.cases import notification_original_records as subject
from ai_support.contracts import canonical_json


@pytest.mark.parametrize("source", [False, True])
def test_original_pins_exact_retained_audience_without_copying_members_or_message(source):
    command, payload, workflow, recovery = original_tuple(source)
    before = copy.deepcopy((command, payload, workflow))
    record = subject.original_record(command, payload, workflow, recovery)
    raw = subject.encode_original(record)
    assert subject.decode_original(raw) == record
    assert len(raw) <= 16384 and set(record) == subject.KEYS
    assert record["canonical_input_digest"] == subject.digest(payload)
    assert record["initial_command_digest"] == subject.digest(command)
    assert record["registration_digest"] == subject.digest(payload["registration"])
    assert record["audience_digest"] == subject.digest(payload["source_context"]["audience"])
    assert record["audience_command_id"] == command["command_id"]
    assert record["audience_path"] == "source_context.audience"
    assert (record["source_binding_digest"] is None) is not source
    assert "members" not in record and "expires_at" not in record
    assert payload["request"]["message"].encode() not in raw
    assert (command, payload, workflow) == before


@pytest.mark.parametrize("field", sorted(subject.KEYS))
def test_closed_record_rejects_each_missing_field(field):
    record = subject.original_record(*original_tuple())
    del record[field]
    with pytest.raises(ValueError, match="^Case notification original rejected$"):
        subject.encode_original(record)


@pytest.mark.parametrize(
    "field,value",
    [
        ("policy_id", "caller-policy"),
        ("destination_id", "slack"),
        ("template_digest", "a" * 64),
        ("audience_path", "current_audience"),
        ("generation", 2),
        ("generation", True),
        ("audience_revision", 1.0),
        ("registration_revision", 2**53),
        ("tenant_id", ""),
        ("case_id", "x" * 513),
        ("case_id", "bad\x00value"),
        ("case_id", "\ud800"),
        ("source_binding_revision", 1),
        ("source_binding_digest", "a" * 64),
        ("audience_command_id", "other-command"),
        ("canonical_input_digest", "A" * 64),
    ],
)
def test_malformed_and_caller_selected_record_fields_fail(field, value):
    record = subject.original_record(*original_tuple())
    record[field] = value
    with pytest.raises(ValueError, match="^Case notification original rejected$"):
        subject.encode_original(record)


@pytest.mark.parametrize(
    "raw", [b"", b"x" * (16384 + 1), b"null", b"[]", b'{"schema_version":1,"schema_version":1}']
)
def test_parser_bounds_and_duplicate_keys(raw):
    with pytest.raises(ValueError, match="^Case notification original rejected$"):
        subject.decode_original(raw)


def test_noncanonical_equivalent_and_additional_fields_refuse():
    record = subject.original_record(*original_tuple())
    for raw in (b" " + canonical_json(record), canonical_json({**record, "destination": "caller"})):
        with pytest.raises(ValueError, match="^Case notification original rejected$"):
            subject.decode_original(raw)


@pytest.mark.parametrize(
    "fault",
    [
        "scope",
        "case",
        "input",
        "registration",
        "release",
        "recovery",
        "audience",
        "source",
        "grant",
        "run",
        "sequence",
        "workflow-generation-bool",
    ],
)
def test_exact_original_correspondence_refuses_substitution(fault):
    command, payload, workflow, recovery = original_tuple(True)
    if fault == "scope":
        command["tenant_id"] = "other"
    elif fault == "case":
        workflow["case_id"] = "other"
    elif fault == "input":
        payload["request"]["message"] = "substituted"
    elif fault == "registration":
        workflow["registration"]["revision"] += 1
    elif fault == "release":
        workflow["release"] = ("0" if workflow["release"][0] != "0" else "1") + workflow["release"][
            1:
        ]
        assert workflow["release"] != payload["registration"]["release_manifest_digest"]
    elif fault == "recovery":
        recovery = "other"
    elif fault == "audience":
        payload["source_context"]["audience"]["members"] = []
        command["payload_digest"] = subject.digest(payload)
    elif fault == "source":
        payload["source_context"]["source_binding"]["revision"] += 1
        command["payload_digest"] = subject.digest(payload)
    elif fault == "grant":
        payload["source_context"]["audience_grant"]["source_binding_digest"] = "b" * 64
        command["payload_digest"] = subject.digest(payload)
    elif fault == "run":
        command["run_id"] = "run"
    elif fault == "sequence":
        command["sequence"] = 2
    elif fault == "workflow-generation-bool":
        workflow["generation"] = True
    with pytest.raises(ValueError, match="^Case notification original rejected$"):
        subject.original_record(command, payload, workflow, recovery)


def test_policy_fixes_future_terminal_expiry_without_creating_delivery():
    assert subject.POLICY == {
        "policy_id": "case-terminal-inbox-v1",
        "final_outcome_required": True,
        "coalescing": "none",
        "expiry_seconds": 86400,
        "expiry_origin": "terminal_event_committed_at",
        "reasons": ["initial_create_rejected", "initial_create_expired"],
    }
    assert subject.TEMPLATE["content"] == "Case {case_id} ended unresolved."
    assert subject.DESTINATION == {
        "destination_id": "case-local-inbox-v1",
        "kind": "case_local_inbox",
    }
