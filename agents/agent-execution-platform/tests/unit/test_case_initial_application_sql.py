"""Closed initial-writer SQL contribution; native execution is tested separately."""

import copy
import re

import pytest
from tests.unit.test_case_initial_original import original_rows

from ai_support.cases.initial_application_schema import FUNCTIONS, _signature
from ai_support.cases.initial_application_sql import CANONICAL_BODY, COMMIT_BODY, WRITE_BODY
from ai_support.contracts import ContractRegistry, canonical_json


def wire_samples():
    rows = original_rows()
    receipt = rows[5]["record"]
    decision = {
        "schema_version": 1,
        "operation": "commit_initial_create",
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
        "transition_sequence": 1,
    }
    return {
        "request": {
            "schema_version": 1,
            "command_id": receipt["command_id"],
            "workflow_binding_id": receipt["workflow_binding_id"],
            "transition_sequence": 1,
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
        "event": {**rows[12]["record"], "summary": "Case created.", "resource_refs": []},
    }


def test_fixed_sql_entry_and_private_helpers_have_no_authority_arguments():
    entry = [row for row in FUNCTIONS if row[3]]
    assert len(entry) == 1
    assert _signature(*entry[0][:2]) == (
        "aep.commit_initial_create(text,bytea,text,timestamptz,timestamptz)"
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
    cancel = COMMIT_BODY.index("case_initial_canceled")
    current = COMMIT_BODY.index("configuration_publication_activations")
    replay = COMMIT_BODY.index("receipt->>'status' IN")
    human = COMMIT_BODY.index("outcome=aep.case_initial_human")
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
