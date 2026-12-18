"""Closed message wire and independent outcome/digest controls."""

import hashlib
import json

import pytest

from ai_support.cases.message_application_records import (
    MessageApplicationError,
    decision_digest,
    decode_request,
    select_outcome,
)
from ai_support.contracts import canonical_json


def request():
    return dict(
        schema_version=1,
        command_id="command",
        workflow_binding_id="binding",
        transition_sequence=2,
        decision_digest="a" * 64,
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("schema_version", True),
        ("schema_version", 2),
        ("transition_sequence", 1),
        ("transition_sequence", True),
        ("transition_sequence", 2.0),
        ("transition_sequence", 9007199254740992),
        ("command_id", ""),
        ("command_id", "x\x00"),
        ("workflow_binding_id", "x" * 513),
        ("decision_digest", "A" * 64),
        ("outcome", "applied"),
        ("principal_id", "forged"),
    ],
)
def test_refuses_unclosed_or_invalid_fields(field, value):
    body = request()
    body[field] = value
    with pytest.raises(MessageApplicationError) as error:
        decode_request(json.dumps(body).encode())
    assert error.value.status == (400 if value == 9007199254740992 else 422)
    assert value not in (str(error.value), repr(error.value))


@pytest.mark.parametrize(
    "raw,status",
    [
        (b"{", 400),
        (b"[]", 422),
        (b"x" * 4097, 413),
        (b'{"schema_version":1,"schema_version":1}', 400),
        (b'"\\ud800"', 400),
    ],
)
def test_refuses_wire(raw, status):
    with pytest.raises(MessageApplicationError) as error:
        decode_request(raw)
    assert error.value.status == status


@pytest.mark.parametrize("sequence", [2, 9007199254740991])
def test_closed_wire(sequence):
    body = {**request(), "transition_sequence": sequence}
    assert decode_request(canonical_json(body)) == body


def test_decision_uses_objective_and_original_not_outcome_or_generated_ids():
    command = dict(
        tenant_id="tenant",
        application_project_id="project",
        case_id="case",
        command_id="command",
        workflow_binding_id="binding",
        generation=1,
        expected_objective_revision=1,
        payload_digest="b" * 64,
    )
    preimage = {
        "schema_version": 1,
        "operation": "commit_case_message",
        **{key: value for key, value in command.items() if key != "payload_digest"},
        "input_digest": "b" * 64,
        "transition_sequence": 2,
    }
    expected = hashlib.sha256(canonical_json(preimage)).hexdigest()
    assert decision_digest(command, 2) == expected
    assert decision_digest({**command, "outcome": "rejected", "event_id": "ignored"}, 2) == expected
    assert decision_digest({**command, "expected_objective_revision": 2}, 2) != expected
    assert decision_digest(command, 3) != expected


@pytest.mark.parametrize(
    "human,initial,result",
    [
        ("unavailable", "rejected", None),
        ("expired", "rejected", ("expired", "original_authority_expired")),
        ("rejected", "expired", ("rejected", "original_authority_denied")),
        ("applied", "rejected", ("rejected", "initial_create_rejected")),
        ("applied", "expired", ("expired", "initial_create_expired")),
        ("applied", "received", None),
        ("applied", "applied", ("applied", None)),
    ],
)
def test_selected_outcome_precedence(human, initial, result):
    assert select_outcome(human, initial) == result
