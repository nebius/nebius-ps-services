"""Numeric tokens are part of the approved plan even under an open schema."""

import pytest
from tests.unit.test_model_policy_oracle import digest, fixture, invoke

from ai_support.contracts import canonical_json


@pytest.mark.parametrize(
    "expected, spelling",
    [
        (0, b"-0"),
        (0.5, b"0.50"),
        (0.5, b"5e-1"),
        (0.5, b"0.50000000000000001"),
        (1e-7, b"0.0000001"),
    ],
)
def test_numeric_substitution_survives_neither_rounding_nor_parsing(expected, spelling):
    policy, wire, request, observed = fixture()
    observed["request_schema"]["properties"]["temperature"] = {"type": "number"}
    wire["request_schema_sha256"] = digest(observed["request_schema"])
    request["temperature"] = observed["expected_request"]["temperature"] = expected
    raw = canonical_json(request)
    assert invoke(policy, wire, request, observed, raw=raw) == request
    changed = raw.replace(
        b'"temperature":' + canonical_json(expected), b'"temperature":' + spelling
    )
    assert changed != raw
    with pytest.raises(ValueError, match="^Model request admission rejected$"):
        invoke(policy, wire, request, observed, raw=changed)
