"""Closed message-writer SQL contribution; native execution is tested separately."""

import copy
import re

import pytest
from tests.unit.test_case_initial_original import original_rows

from ai_support.cases.message_application_schema import FUNCTIONS, _signature
from ai_support.cases.message_application_sql import CANONICAL_BODY, COMMIT_BODY, WRITE_BODY
from ai_support.contracts import ContractRegistry, canonical_json


def wire_samples():
    rows = original_rows()
    receipt = {**rows[5]["record"], "sequence": 2}
    decision = {
        "schema_version": 1,
        "operation": "commit_case_message",
        **{
            key: rows[0][key]
            for key in (
                "tenant_id",
                "application_project_id",
                "case_id",
                "command_id",
                "workflow_binding_id",
            )
        },
        "generation": 1,
        "input_digest": rows[2]["record"]["payload_digest"],
        "expected_objective_revision": 1,
        "transition_sequence": 2,
    }
    return {
        "request": {
            "schema_version": 1,
            "command_id": receipt["command_id"],
            "workflow_binding_id": receipt["workflow_binding_id"],
            "transition_sequence": 2,
            "decision_digest": rows[8]["decision_digest"],
        },
        "decision": decision,
        "receipt": receipt,
        "negative_receipt": {
            **receipt,
            "status": "expired",
            "projection_version": 0,
            "reason_code": "original_authority_expired",
        },
        "projection": rows[10]["record"],
        "event": {
            **rows[12]["record"],
            "summary": "Case conversation changed.",
            "event_type": "conversation_changed",
            "resource_refs": [],
        },
        "message": {
            "message_id": "message",
            "case_id": receipt["case_id"],
            "principal_id": "person",
            "message": "hello",
            "created_at": "2026-12-13T00:00:00Z",
        },
        "message_request": {"generation": 1, "expected_objective_revision": 1, "message": "hello"},
        "worker_install_intent": {
            "schema_version": 1,
            "operation": "install",
            "credential_purpose": "commit_case_message",
            "registration_id": "worker-registration",
            "pod_uid": "worker-pod",
            "enrollment_digest": "1" * 64,
            "issuer_trust_digest": "2" * 64,
            "expires_at": "2026-12-13T00:00:00Z",
            "csr_sha256": "3" * 64,
            "certificate_chain_digest": "4" * 64,
        },
    }


def test_fixed_sql_entry_and_private_helpers_have_no_authority_arguments():
    entry = [row for row in FUNCTIONS if row[3]]
    assert len(entry) == 1
    assert _signature(*entry[0][:2]) == (
        "aep.commit_case_message(text,bytea,text,timestamptz,timestamptz)"
    )
    assert entry[0][2] == "bytea"
    assert "SESSION_USER IS DISTINCT FROM @LOGIN@" in COMMIT_BODY
    assert "current_setting('aep." not in COMMIT_BODY
    assert "UPDATE aep.workflow_bindings" not in WRITE_BODY
    assert "CREATE TABLE" not in WRITE_BODY
    assert "SECURITY DEFINER" not in CANONICAL_BODY
    assert re.search(r"\bEXECUTE\b", COMMIT_BODY + WRITE_BODY) is None


@pytest.mark.parametrize(
    "kind,schema", [("receipt", "CommandReceipt"), ("projection", "Case"), ("event", "Event")]
)
def test_oracle_vectors_are_current_public_records(kind, schema):
    value = copy.deepcopy(wire_samples()[kind])
    ContractRegistry().validate(schema, value)
    assert canonical_json(value)


def test_cancel_admission_and_current_registration_precede_replay_and_human():
    cancel = COMMIT_BODY.index("case_message_canceled")
    current = COMMIT_BODY.index("configuration_publication_activations")
    replay = COMMIT_BODY.index("receipt->>'status' IN")
    human = COMMIT_BODY.index("human_observation=aep.case_message_human")
    assert current < cancel < replay < human


@pytest.mark.parametrize(
    "earlier,later",
    [
        ("'aep.foundation.migration'", "FROM aep.lifecycle_registrations r"),
        ("FROM aep.access_projects", "@LIFECYCLE_LOCK@"),
        ("@LIFECYCLE_LOCK@", "@PLATFORM_LOCK@"),
    ],
)
def test_composed_lock_order_has_no_backward_edge(earlier, later):
    assert COMMIT_BODY.index(earlier) < COMMIT_BODY.index(later)


def test_message_purpose_and_two_permissions_are_distinct():
    from ai_support.cases.message_application_authority_sql import HUMAN_BODY, worker_record_checks

    predicates = worker_record_checks()
    assert '"commit_case_message"' in predicates
    assert '"commit_initial_create"' not in predicates
    assert "'chat.use'" in HUMAN_BODY and "'case.contribute'" in HUMAN_BODY
    assert "NOT can_chat OR NOT can_contribute" in HUMAN_BODY
    assert "start_expires_at" not in COMMIT_BODY
    assert "initial_create_" in COMMIT_BODY
    assert "h.command_id=initial_command_id" in WRITE_BODY


def test_closed_compilers_are_bounded_and_do_not_import_live_data():
    from ai_support.cases import message_application_authority_sql as authority

    for surface in ("payload", "initial_payload", "authority", "observation"):
        assert 1 < len(authority.payload_bytes_body(surface).encode()) <= 512 * 1024


def test_current_message_predicates_bind_purpose_and_preserve_literal_digest_keys():
    from ai_support.cases.message_application_authority_sql import worker_record_checks
    from ai_support.deployment_control.worker_registration_purpose_schema import (
        MESSAGE_REQUEST_PREIMAGE,
    )

    predicates = worker_record_checks()
    assert "credential_purpose" in predicates
    assert '"credential_purpose":"commit_case_message"' in predicates
    assert '"registration_id":"' in predicates
    assert '"w.registration_id"' not in predicates
    assert "w.evidence_record->>'request_digest'" not in predicates
    assert "w.evidence_record->'install_response'->>'request_digest'" in predicates
    assert MESSAGE_REQUEST_PREIMAGE.count('"registration_id"') == 1
