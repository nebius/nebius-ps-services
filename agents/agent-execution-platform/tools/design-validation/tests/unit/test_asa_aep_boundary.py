"""Executable design controls; no product API, TLS or database qualification."""

import json
from copy import deepcopy
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from aep_design_validation.predicates.asa_aep_validation import (
    asa_admission_errors,
    ticket_errors,
    validate_asa_aep,
)
from aep_design_validation.predicates.delivery_validation import reopen_errors
from aep_design_validation.predicates.platform_validation import admission_errors

ROOT = Path(__file__).resolve().parents[4]
CONTRACTS = ROOT / "docs/contracts"


def load(name):
    return json.loads((CONTRACTS / name).read_text())


PLATFORM = load("fixtures/platform.json")
DOMAIN_FIXTURES = load("fixtures/domain.json")
DOMAIN = load("schemas/domain.schema.json")


def state_for(group, case, key="mutations"):
    result = deepcopy(group[case.get("base", "base")])
    for mutation in case[key]:
        parent = result
        for part in mutation["path"][:-1]:
            parent = parent[part]
        parent[mutation["path"][-1]] = deepcopy(mutation["value"])
    return result


@pytest.mark.parametrize("case", PLATFORM["asa_boundary"]["cases"], ids=lambda c: c["name"])
def test_asa_caller_and_invocation_boundary(case):
    assert asa_admission_errors(state_for(PLATFORM["asa_boundary"], case)) == case["expected_codes"]


@pytest.mark.parametrize("case", PLATFORM["ticket_boundary"]["cases"], ids=lambda c: c["name"])
def test_ticket_persistence_and_controls(case):
    assert ticket_errors(state_for(PLATFORM["ticket_boundary"], case)) == case["expected_codes"]


@pytest.mark.parametrize(
    "case", DOMAIN_FIXTURES["reopen_semantic_fixtures"]["cases"], ids=lambda c: c["name"]
)
def test_all_reopen_fences_and_explicit_budget_amendment(case):
    group = DOMAIN_FIXTURES["reopen_semantic_fixtures"]
    assert reopen_errors(state_for(group, case, "patches")) == case["expected_codes"]


@pytest.mark.parametrize("case", PLATFORM["admission"]["cases"], ids=lambda c: c["name"])
def test_original_platform_admission_controls(case):
    codes, bindings = admission_errors(state_for(PLATFORM["admission"], case))
    assert codes == case["expected_codes"]
    assert bindings == case["bindings"]


@pytest.mark.parametrize(
    "row",
    [
        r
        for r in DOMAIN_FIXTURES["fixtures"]
        if r["definition"]
        in {"Case", "Command", "CommandReceipt", "CaseCreate", "CaseMessage", "CaseControl"}
    ],
    ids=lambda r: r["name"],
)
def test_case_and_existing_journal_shapes(row):
    validator = Draft202012Validator(
        {"$defs": DOMAIN["$defs"], "$ref": "#/$defs/" + row["definition"]},
        format_checker=FormatChecker(),
    )
    assert validator.is_valid(row["value"]) == row["expected_valid"]


@pytest.mark.parametrize("row", PLATFORM["schemas"], ids=lambda r: r["name"])
def test_platform_shapes_and_closed_service_declarations(row):
    validator = Draft202012Validator(
        {"$defs": DOMAIN["$defs"], "$ref": "#/$defs/" + row["definition"]},
        format_checker=FormatChecker(),
    )
    assert validator.is_valid(row["value"]) == row["valid"]


def test_boundary_route_role_and_mirror_alignment():
    errors = []
    validate_asa_aep(load, DOMAIN, lambda ok, message: errors.append(message) if not ok else None)
    assert errors == []
    for relative in (
        "src/ai_support/data/schemas/domain.schema.json",
        "deployment/src/aep_deployment/data/domain.schema.json",
    ):
        assert (ROOT / relative).read_bytes() == (
            CONTRACTS / "schemas/domain.schema.json"
        ).read_bytes()
    assert (ROOT / "src/ai_support/data/current-human-access.json").read_bytes() == (
        CONTRACTS / "human-access.json"
    ).read_bytes()


@pytest.mark.parametrize(
    "change",
    [
        "allow-authoring",
        "optional-cert",
        "browser-csrf",
        "cross-role",
        "run-202",
        "ticket-task-start",
        "status-work-lease",
    ],
)
def test_boundary_static_negative_controls(change):
    api, access = load("openapi.json"), load("human-access.json")
    ops = {
        op["operationId"]: op
        for methods in api["paths"].values()
        for op in methods.values()
        if isinstance(op, dict) and "operationId" in op
    }
    if change == "allow-authoring":
        api["x-asa-service-boundary"]["allowed_operations"].append("create_project_agent")
    elif change == "optional-cert":
        api["x-asa-service-boundary"]["client_certificates"] = "optional"
    elif change == "browser-csrf":
        parameter = next(
            p for p in ops["create_project_run"]["parameters"] if p["name"] == "X-CSRF-Token"
        )
        parameter["x-required-for-callers"] = []
    elif change == "cross-role":
        next(r for r in access["builtin_roles"] if r["role_id"] == "user")["permissions"].append(
            "project.agents.create"
        )
    elif change == "run-202":
        ops["create_project_run"]["responses"]["202"] = ops["create_project_run"]["responses"].pop(
            "201"
        )
    elif change == "ticket-task-start":
        ops["create_case"]["x-access-permissions"].append("task.start")
    else:
        ops["get_project_run"]["x-asa-service-authority-mode"] = "execution"
    errors = []

    def modified(name):
        return (
            api if name == "openapi.json" else access if name == "human-access.json" else load(name)
        )

    validate_asa_aep(
        modified, DOMAIN, lambda ok, message: errors.append(message) if not ok else None
    )
    assert errors


@pytest.mark.parametrize(
    "operation", ["get_project_run", "get_command_receipt", "cancel_project_run"]
)
def test_canceled_exact_status_and_reconciliation_remain_authorized(operation):
    state = deepcopy(PLATFORM["asa_boundary"]["base"])
    state.update(operation=operation, canceled=True, slot_state="canceling")
    state["registration"]["project_bindings"][0]["allowed_operations"].append("get_command_receipt")
    assert asa_admission_errors(state) == []


@pytest.mark.parametrize("target", [("unapproved-agent", 1), ("agent-a", 99)])
def test_agent_metadata_rejects_identity_outside_selected_closure(target):
    state = deepcopy(PLATFORM["asa_boundary"]["base"])
    state["operation"] = "get_project_agent"
    state["registration"]["project_bindings"][0]["allowed_operations"].append("get_project_agent")
    state["target_agent_id"], state["target_agent_revision"] = target
    assert asa_admission_errors(state) == ["ASA_AGENT_SCOPE"]


def service_state(operation):
    state = deepcopy(PLATFORM["asa_boundary"]["base"])
    state["operation"] = operation
    grants = state["registration"]["project_bindings"][0]["allowed_operations"]
    if operation not in grants:
        grants.append(operation)
    return state


@pytest.mark.parametrize(
    "operation", ["get_project_run", "get_command_receipt", "cancel_project_run"]
)
def test_expired_work_lease_does_not_block_current_read_or_cancel(operation):
    state = service_state(operation)
    state["invocation"]["identity_lease_expires_at"] = "2026-12-04T11:00:00Z"
    state["current_human_authorization_revision"] += 1
    state["current_source_grant_revision"] += 1
    if operation != "get_command_receipt":
        state["current_human_principal"] = "authorized-reader"
        state["human_permissions"] = (
            ["case.read"] if operation == "get_project_run" else ["task.cancel"]
        )
    assert asa_admission_errors(state) == []


@pytest.mark.parametrize(
    "operation", ["create_project_run", "submit_run_input", "steer_project_run"]
)
def test_expired_work_lease_still_blocks_execution(operation):
    state = service_state(operation)
    state["invocation"]["identity_lease_expires_at"] = "2026-12-04T11:00:00Z"
    assert asa_admission_errors(state) == ["ASA_HUMAN_AUTHORITY"]


@pytest.mark.parametrize("operation", ["get_project_run", "cancel_project_run"])
@pytest.mark.parametrize("missing", ["permission", "identity", "case", "source"])
def test_read_and_cancel_require_current_independent_authority(operation, missing):
    state = service_state(operation)
    if missing == "permission":
        state["human_permissions"] = []
    elif missing == "identity":
        state["current_human_lease_expires_at"] = "2026-12-04T11:00:00Z"
    elif missing == "case":
        state["case_access"] = False
    else:
        state["source_access"] = False
    assert asa_admission_errors(state) == ["ASA_HUMAN_AUTHORITY"]


@pytest.mark.parametrize("missing", ["actor", "policy", "origin-registration"])
def test_receipt_requires_original_actor_and_current_originating_policy(missing):
    state = service_state("get_command_receipt")
    if missing == "actor":
        state["current_human_principal"] = "different-reader"
    elif missing == "policy":
        state["human_permissions"] = ["case.read"]
    else:
        state["receipt_origin_registration_id"] = "different-service"
    assert asa_admission_errors(state) == ["ASA_HUMAN_AUTHORITY"]


def test_cancel_only_actor_can_read_own_receipt_without_case_read_or_work_lease():
    state = service_state("get_command_receipt")
    state["receipt_origin_kind"] = "cancel"
    state["human_permissions"] = ["task.cancel"]
    state["invocation"]["identity_lease_expires_at"] = "2026-12-04T11:00:00Z"
    assert asa_admission_errors(state) == []


@pytest.mark.parametrize("operation", ["create_project_run", "get_project_agent"])
def test_selection_must_be_the_current_authenticated_configuration(operation):
    state = service_state(operation)
    state["target_agent_id"], state["target_agent_revision"] = "agent-a", 1
    state["current_selection_digest"] = "b" * 64
    assert asa_admission_errors(state) == ["ASA_SELECTION"]


@pytest.mark.parametrize(
    "operation", ["get_project_run", "get_command_receipt", "cancel_project_run"]
)
def test_historical_exact_work_survives_changed_default_and_current_slot(operation):
    state = service_state(operation)
    state["current_selection_digest"] = "b" * 64
    state["current_case_generation"] += 1
    state["slot_command_id"] = "new-investigation"
    state["slot_state"] = "quiescent"
    assert asa_admission_errors(state) == []


@pytest.mark.parametrize(
    "operation", ["get_project_run", "get_command_receipt", "cancel_project_run"]
)
def test_expired_current_registration_still_denies_observation_and_cleanup(operation):
    state = service_state(operation)
    state["registration"]["expires_at"] = "2026-12-04T11:00:00Z"
    assert asa_admission_errors(state) == ["ASA_REGISTRATION_CURRENT"]
