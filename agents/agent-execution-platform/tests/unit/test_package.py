from importlib import metadata, resources
from pathlib import Path

import pytest


def test_distribution():
    assert metadata.version("agent-execution-platform")


@pytest.mark.parametrize(
    "schema",
    [
        "capabilities.schema.json",
        "domain.schema.json",
        "role-catalog.schema.json",
        "model-credential-approvals.schema.json",
        "model-catalog-approvals.schema.json",
    ],
)
def test_distribution_schema_matches_contract(schema):
    packaged = resources.files("ai_support").joinpath("data", "schemas", schema).read_bytes()
    contract = Path(__file__).resolve().parents[2] / "docs/contracts/schemas" / schema
    assert packaged == contract.read_bytes()
