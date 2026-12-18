"""Fixed pre-trial expectations and unchanged historical DDL."""

import hashlib

from ai_support.domain_budgets import c10_tail_migration as migration
from ai_support.domain_budgets import c10_tail_schema as schema
from ai_support.domain_budgets import enrollment_migration as historical
from ai_support.domain_budgets.enrollment_schema import EXPECTED_CONSTRAINTS


def test_only_two_new_function_expectations_are_fixed_before_native_trials():
    assert schema.EXPECTED_FUNCTION_SHA256 == {
        "c10_tail_head_guard": "a4e9aaef8c109732e6f5139039b46c34dbabc6b9a1d5ade6ca7dc0a4f34efa5f",
        "c10_tail_record_guard": "8a8e88fc6be5c3ed84c26e9802c71bd501d7e80bd9f51bbd167f9a66b52e8d15",
    }
    assert (
        hashlib.sha256(migration.HEAD_BODY.encode()).hexdigest()
        == schema.EXPECTED_FUNCTION_SHA256["c10_tail_head_guard"]
    )
    assert (
        hashlib.sha256(migration.RECORD_BODY.encode()).hexdigest()
        == schema.EXPECTED_FUNCTION_SHA256["c10_tail_record_guard"]
    )


def test_existing_relations_constraints_and_ordinary_source_refusal_stay_frozen():
    assert schema.COLUMNS == historical.COLUMNS
    assert schema.EXPECTED_CONSTRAINTS == EXPECTED_CONSTRAINTS
    assert len(schema.TABLES) == 3
    assert "domain_enrollment_source_owner_unavailable" in historical.SOURCE_BODY
    assert schema.FUNCTIONS == historical.FUNCTIONS
