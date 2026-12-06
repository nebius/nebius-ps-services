"""Independent platform input expectations, packaged parity and exact retry identity."""

import hashlib
import json
from pathlib import Path

import pytest
from fastapi import HTTPException
from jsonschema import Draft202012Validator

from ai_support.contracts import canonical_json
from ai_support.federation_drafts.activation import command as tenant_command
from ai_support.federation_drafts.platform_command import decode_platform_federation_activate

PROJECT = Path(__file__).resolve().parents[2]
SCHEMAS = (
    "docs/contracts/schemas/domain.schema.json",
    "src/ai_support/data/schemas/domain.schema.json",
    "deployment/src/aep_deployment/data/domain.schema.json",
    "frontend/src/lib/generated/runtime.schema.json",
)
WHITESPACE_POINTS = (
    *range(0x09, 0x0E),
    0x20,
    0x85,
    0xA0,
    0x1680,
    *range(0x2000, 0x200B),
    0x2028,
    0x2029,
    0x202F,
    0x205F,
    0x3000,
)


def body(reason="Restore the selected federation"):
    return {
        "expected_revision": 3,
        "expected_active_revision": None,
        "test_receipt_id": "test-example",
        "reason": reason,
    }


@pytest.fixture(scope="module")
def validators():
    return [
        Draft202012Validator(
            {
                **json.loads((PROJECT / path).read_bytes()),
                "$ref": "#/$defs/PlatformFederationActivate",
            }
        )
        for path in SCHEMAS
    ]


@pytest.mark.parametrize(
    "reason",
    ["x", "x" * 512, "\U0001f600" * 512, " \tApproved\n ", "e\u0301", "\u00e9", "\x1c", "\ufeff"],
)
def test_exact_scalar_text_is_preserved_and_detached(reason, validators):
    value = body(reason)
    result = decode_platform_federation_activate(value)
    assert result == value and result is not value
    assert result["reason"] == reason
    assert all(validator.is_valid(value) for validator in validators)
    result["reason"] = "changed"
    assert value["reason"] == reason


@pytest.mark.parametrize(
    "reason",
    [
        "",
        "x" * 513,
        "\U0001f600" * 513,
        "\x00",
        "approved\x00",
        "\ud800",
        "\udfff",
        "a\ud800b",
        "\ud83d\ude00",
        None,
        1,
        True,
        [],
    ],
)
def test_invalid_reason_fails_without_echoing_input(reason, validators):
    value = body(reason)
    with pytest.raises(ValueError, match="^Platform federation activation rejected$"):
        decode_platform_federation_activate(value)
    assert all(not validator.is_valid(value) for validator in validators)


@pytest.mark.parametrize("codepoint", WHITESPACE_POINTS)
def test_each_closed_whitespace_scalar_alone_rejects(codepoint, validators):
    value = body(chr(codepoint))
    with pytest.raises(ValueError):
        decode_platform_federation_activate(value)
    assert all(not validator.is_valid(value) for validator in validators)


@pytest.mark.parametrize(
    "field", ["expected_revision", "expected_active_revision", "test_receipt_id", "reason"]
)
def test_missing_or_unknown_fields_reject(field, validators):
    value = body()
    del value[field]
    with pytest.raises(ValueError):
        decode_platform_federation_activate(value)
    assert all(not validator.is_valid(value) for validator in validators)
    value = {**body(), "authorized": True}
    with pytest.raises(ValueError):
        decode_platform_federation_activate(value)
    assert all(not validator.is_valid(value) for validator in validators)


@pytest.mark.parametrize("value", [None, [], "request", True])
def test_nonobjects_reject(value):
    with pytest.raises(ValueError):
        decode_platform_federation_activate(value)


@pytest.mark.parametrize("field", ["expected_revision", "expected_active_revision"])
@pytest.mark.parametrize("value", [-1, True, 1.0, "1", 2**53])
def test_existing_exact_revision_decoder_rules_remain(field, value):
    request = body()
    request[field] = value
    with pytest.raises(ValueError):
        decode_platform_federation_activate(request)
    request.pop("reason")
    with pytest.raises(HTTPException):
        tenant_command(request)


@pytest.mark.parametrize("value", [0, 2**53 - 1])
def test_existing_revision_boundaries_accept(value):
    request = {**body(), "expected_revision": value, "expected_active_revision": value}
    assert decode_platform_federation_activate(request) == request


@pytest.mark.parametrize("value", ["", "x" * 513, "\x00", None, 1, True, "\ud800"])
def test_invalid_original_receipt_and_noncanonical_text_reject(value):
    with pytest.raises(ValueError):
        decode_platform_federation_activate({**body(), "test_receipt_id": value})


def test_json_surrogate_pair_decodes_to_a_single_allowed_scalar(validators):
    reason = json.loads('"\\ud83d\\ude00"')
    assert len(reason) == 1
    assert decode_platform_federation_activate(body(reason))["reason"] == reason
    assert all(validator.is_valid(body(reason)) for validator in validators)


def test_reason_participates_in_existing_canonical_operation_identity():
    def identity(value):
        return hashlib.sha256(
            canonical_json(
                {
                    "operation": "platform_activate_federation",
                    "target": "/v1/platform/tenants/example/identity-providers/example/activate",
                    "body": decode_platform_federation_activate(value),
                }
            )
        ).hexdigest()

    original = body("Reason\n")
    assert identity(original) == identity(dict(reversed(list(original.items()))))
    assert identity(original) != identity(body("Reason"))
    assert identity(body("\u00e9")) != identity(body("e\u0301"))
    assert original == body("Reason\n")


def test_tenant_body_and_schema_stay_three_field_and_platform_ref_is_separate():
    definitions = json.loads((PROJECT / SCHEMAS[0]).read_bytes())["$defs"]
    tenant = definitions["FederationActivate"]
    platform = definitions["PlatformFederationActivate"]
    assert platform["properties"] == {
        **tenant["properties"],
        "reason": platform["properties"]["reason"],
    }
    assert set(tenant["required"]) == {
        "expected_revision",
        "expected_active_revision",
        "test_receipt_id",
    }
    request = body()
    with pytest.raises(HTTPException):
        tenant_command(request)
    request.pop("reason")
    assert tenant_command(request) is None
    operations = json.loads((PROJECT / "docs/contracts/openapi.json").read_bytes())["paths"]
    platform_path = "/v1/platform/tenants/{tenant_id}/identity-providers/{id}/activate"
    tenant_path = "/v1/tenants/{tenant_id}/access/identity-providers/{id}/activate"
    for path, name in (
        (platform_path, "PlatformFederationActivate"),
        (tenant_path, "FederationActivate"),
    ):
        assert operations[path]["post"]["requestBody"]["content"]["application/json"]["schema"] == {
            "$ref": "schemas/domain.schema.json#/$defs/" + name
        }


def test_packaged_schemas_are_exact_canonical_copies():
    assert (PROJECT / SCHEMAS[0]).read_bytes() == (PROJECT / SCHEMAS[1]).read_bytes()
    assert (PROJECT / SCHEMAS[0]).read_bytes() == (PROJECT / SCHEMAS[2]).read_bytes()
