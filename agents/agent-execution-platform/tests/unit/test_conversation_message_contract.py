"""Case/Run conversation identity and privacy constraints, without application effects."""

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker

PROJECT = Path(__file__).resolve().parents[2]
SCHEMAS = (
    "docs/contracts/schemas/domain.schema.json",
    "src/ai_support/data/schemas/domain.schema.json",
    "deployment/src/aep_deployment/data/domain.schema.json",
)


def message(**changes):
    return {
        "message_id": "message-example",
        "revision_id": "revision-example",
        "case_id": "case-example",
        "generation": 1,
        "sequence": 1,
        "created_at": "2026-12-04T00:00:00Z",
        "author_kind": "human",
        "content_status": "available",
        "content": "Additional information",
        "resource_ids": [],
        "run_id": None,
        **changes,
    }


@pytest.fixture(scope="module")
def validators():
    return [
        Draft202012Validator(
            {
                **json.loads((PROJECT / path).read_bytes()),
                "$ref": "#/$defs/ConversationMessage",
            },
            format_checker=FormatChecker(),
        )
        for path in SCHEMAS
    ]


def test_case_message_without_run_accepts(validators):
    for validator in validators:
        validator.validate(message())


@pytest.mark.parametrize(
    "changes",
    [
        {"run_id": "run-example"},
        {"case_id": None, "generation": None, "run_id": "run-example"},
        {"case_id": "c" * 512, "run_id": "r" * 512},
        {"content_status": "redacted", "content": None},
        {"content_status": "deleted", "content": None},
    ],
)
def test_existing_qualified_shapes_accept(changes, validators):
    assert all(validator.is_valid(message(**changes)) for validator in validators)


@pytest.mark.parametrize(
    "changes",
    [
        {"case_id": None, "generation": None},
        {"case_id": None, "generation": 1},
        {"case_id": None, "generation": 1, "run_id": "run-example"},
        {"case_id": None, "generation": None, "run_id": ""},
        {"generation": None},
        {"generation": 0},
        {"generation": -1},
        {"generation": 1.5},
        {"generation": True},
        {"generation": "1"},
        {"case_id": ""},
        {"case_id": "c" * 513},
        {"case_id": False},
        {"run_id": ""},
        {"run_id": "r" * 513},
        {"run_id": False},
        {"run_id": 1},
        {"run_id": {}},
        {"content_status": "available", "content": None},
        {"content_status": "redacted", "content": "private"},
        {"content_status": "deleted", "resource_ids": ["protected-resource"]},
        {"content_status": "redacted", "content": None, "resource_ids": ["protected"]},
        {"message_id": ""},
        {"revision_id": ""},
        {"sequence": 0},
        {"authorized": True},
    ],
)
def test_invalid_identity_and_private_placeholders_reject(changes, validators):
    assert all(not validator.is_valid(message(**changes)) for validator in validators)


@pytest.mark.parametrize("field", tuple(message()))
def test_all_existing_fields_remain_required(field, validators):
    value = message()
    del value[field]
    assert all(not validator.is_valid(value) for validator in validators)


def test_packaged_schemas_are_exact_and_no_runtime_root_was_added():
    raw = (PROJECT / SCHEMAS[0]).read_bytes()
    assert all((PROJECT / path).read_bytes() == raw for path in SCHEMAS[1:])
    runtime = json.loads((PROJECT / "frontend/src/lib/generated/runtime.schema.json").read_bytes())
    assert "ConversationMessage" not in runtime["$defs"]


def test_case_condition_depends_only_on_case_identity():
    document = json.loads((PROJECT / SCHEMAS[0]).read_bytes())
    condition = document["$defs"]["ConversationMessage"]["allOf"][1]["if"]
    assert condition == {"properties": {"case_id": {"type": "null"}}, "required": ["case_id"]}
