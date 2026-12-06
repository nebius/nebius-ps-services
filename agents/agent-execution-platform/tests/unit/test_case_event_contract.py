"""Case stream ownership is independent of an optional associated Run."""

import copy
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker, ValidationError

from ai_support.contracts import ContractRegistry

PROJECT = Path(__file__).resolve().parents[2]
SCHEMAS = (
    "docs/contracts/schemas/domain.schema.json",
    "src/ai_support/data/schemas/domain.schema.json",
    "deployment/src/aep_deployment/data/domain.schema.json",
)
EVENT_FIXTURES = (
    "Event-valid",
    "Event-extra-field-invalid",
    "Event-control-type-rejected",
    "Event-case-reopened-valid",
)


@pytest.fixture(scope="module", params=SCHEMAS)
def validators(request):
    schema = json.loads((PROJECT / request.param).read_text())
    return {
        name: Draft202012Validator(
            {**schema, "$ref": "#/$defs/" + name}, format_checker=FormatChecker()
        )
        for name in ("Event", "RunEvent")
    }


def case_event():
    return {
        "schema_version": 1,
        "event_id": "event-example",
        "tenant_id": "tenant-example",
        "application_project_id": "project-example",
        "case_id": "case-example",
        "generation": 1,
        "workflow_binding_id": "binding-example",
        "run_id": None,
        "sequence": 1,
        "event_type": "case_created",
        "observed_at": "2026-12-04T12:00:00Z",
        "committed_at": "2026-12-04T12:00:01Z",
        "actor_kind": "workflow",
        "correlation_id": "binding-example",
        "causation_id": "command-example",
        "projection_version": 1,
        "summary": "Ticket initialized without execution",
        "resource_refs": [],
    }


@pytest.mark.parametrize("run_id", [None, "run-example"])
def test_case_event_accepts_no_run_or_associated_run(validators, run_id):
    event = case_event()
    event["run_id"] = run_id
    validators["Event"].validate(event)


@pytest.mark.parametrize("field", ["case_id", "generation", "workflow_binding_id", "run_id"])
def test_case_event_requires_complete_owner_and_explicit_run_association(validators, field):
    event = case_event()
    del event[field]
    with pytest.raises(ValidationError):
        validators["Event"].validate(event)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("case_id", None),
        ("case_id", ""),
        ("case_id", "x" * 513),
        ("generation", None),
        ("generation", 0),
        ("generation", -1),
        ("generation", True),
        ("generation", "1"),
        ("generation", 1.5),
        ("workflow_binding_id", None),
        ("workflow_binding_id", ""),
        ("workflow_binding_id", "x" * 513),
        ("run_id", ""),
        ("run_id", False),
        ("schema_version", 2),
        ("event_type", "run_created"),
    ],
)
def test_case_event_rejects_invalid_owner_or_envelope(validators, field, value):
    event = case_event()
    event[field] = value
    with pytest.raises(ValidationError):
        validators["Event"].validate(event)


def test_standalone_run_event_requires_real_run_and_is_not_case_event(validators):
    event = case_event()
    del event["generation"]
    del event["workflow_binding_id"]
    event.update(case_id=None, run_id="run-example", event_type="run_created")
    validators["RunEvent"].validate(event)
    with pytest.raises(ValidationError):
        validators["Event"].validate(event)
    event["run_id"] = None
    with pytest.raises(ValidationError):
        validators["RunEvent"].validate(event)


@pytest.mark.parametrize("name", EVENT_FIXTURES)
def test_current_event_fixtures_preserve_their_original_negative_cause(validators, name):
    rows = json.loads((PROJECT / "docs/contracts/fixtures/domain.json").read_text())["fixtures"]
    fixture = next(row for row in rows if row["name"] == name)
    event = copy.deepcopy(fixture["value"])
    errors = list(validators["Event"].iter_errors(event))
    if fixture["expected_valid"]:
        assert errors == []
    elif name == "Event-extra-field-invalid":
        assert len(errors) == 1 and errors[0].validator == "additionalProperties"
        del event["untrusted_extra_authority"]
        validators["Event"].validate(event)
    else:
        assert len(errors) == 1 and list(errors[0].path) == ["event_type"]
        event["event_type"] = "case_created"
        validators["Event"].validate(event)


def test_application_registry_validates_ticket_only_event():
    registry = ContractRegistry()
    event = case_event()
    assert registry.validate("Event", event) == event
    event["case_id"] = None
    with pytest.raises(ValueError, match="Contract rejected"):
        registry.validate("Event", event)
