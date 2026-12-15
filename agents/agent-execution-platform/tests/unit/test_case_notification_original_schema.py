"""Closed contribution wiring; storage and runtime proof are separate."""

import ast
from pathlib import Path

from ai_support.cases import notification_original_schema as schema
from ai_support.cases import service
from ai_support.cases.notification_original_records import KEYS, fixed_fields


def test_only_finite_original_functions_and_relation_are_selected():
    assert schema.TABLE == "case_notification_originals"
    assert [row[0] for row in schema.FUNCTIONS] == [
        "case_notification_flat_bytes",
        "case_notification_expected",
        "case_notification_guard",
        "case_notification_consistency",
        "case_notification_immutable",
    ]
    assert len(schema.TRIGGERS) == 5
    assert {(row[0], row[1]) for row in schema.TRIGGERS if row[-1]} == {
        (schema.TABLE, "notification_complete"),
        ("case_intakes", "notification_complete"),
    }
    assert set(fixed_fields()) < KEYS


def test_original_insertion_is_after_intake_and_before_all_final_current_checks():
    source = Path(service.__file__).read_text()
    tree = ast.parse(source)
    owner = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == "produce"
    )
    statements = [ast.get_source_segment(source, node) for node in owner.body]
    intake = next(i for i, text in enumerate(statements) if '"case_intakes"' in text)
    original = next(
        i for i, text in enumerate(statements) if '"case_notification_originals"' in text
    )
    current = next(
        i for i, text in enumerate(statements) if "require(authority.current() == current)" in text
    )
    assert intake < original < current
    assert "require(authority.current_source" in statements[current + 1]
    assert statements[current + 2] == "require(authority.now() < command_deadline)"
    assert "CurrentProjectAuthority" in statements[0]
    assert sum('"case_notification_originals"' in text for text in statements) == 1
