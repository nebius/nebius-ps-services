"""Pure exact-overlay controls; complete composed success is independently qualified."""

from copy import deepcopy

import pytest

from ai_support.contracts import canonical_json
from ai_support.domain_budgets import funding_predecessor_catalog as catalog


@pytest.mark.parametrize("value", [None, [], {}, True, {"tables": []}])
def test_malformed_complete_observation_refused(value):
    with pytest.raises(ValueError, match="funding_predecessor_catalog"):
        catalog.project_to_m71(value)


@pytest.mark.parametrize("declaration", [catalog._CUSTODY, catalog._GATE, catalog._PUBLICATION])
def test_exact_subtraction_preserves_unknown_rows_and_input(declaration):
    observed = deepcopy(declaration["rows"])
    observed["tables"] = deepcopy(declaration["tables"])
    for name, fields in declaration["table_rows"].items():
        observed["tables"][name] = deepcopy(fields)
    observed["external_triggers"] = [["unrelated", "must_survive"]]
    before = deepcopy(observed)
    result = deepcopy(observed)
    catalog._subtract(result, declaration)
    assert observed == before
    assert result["external_triggers"] == [["unrelated", "must_survive"]]
    assert all(result[key] == [] for key in declaration["rows"])
    for name, fields in declaration["table_rows"].items():
        assert all(result["tables"][name][field] == [] for field in fields)


ROW_CASES = [
    (name, category)
    for name, declaration in (
        ("_CUSTODY", catalog._CUSTODY),
        ("_GATE", catalog._GATE),
        ("_PUBLICATION", catalog._PUBLICATION),
    )
    for category in declaration["rows"]
]


@pytest.mark.parametrize("name,category", ROW_CASES)
@pytest.mark.parametrize("mutation", ["missing", "altered", "duplicate", "wrong_type"])
def test_every_removed_row_category_requires_exact_tuple_multiplicity(name, category, mutation):
    expected = getattr(catalog, name)["rows"][category]
    actual = deepcopy(expected)
    if mutation == "missing":
        actual.pop()
    elif mutation == "duplicate":
        actual.append(deepcopy(actual[0]))
    elif mutation == "wrong_type":
        actual[0][0] = True
    else:
        actual[0].append("unexpected_field")
    original = canonical_json(actual)
    with pytest.raises(ValueError, match="funding_predecessor_catalog"):
        catalog._remove(actual, expected)
    assert canonical_json(actual) == original


@pytest.mark.parametrize("mutation", ["missing", "altered", "duplicate", "extra"])
@pytest.mark.parametrize("field", sorted(catalog._TABLE_FIELDS))
def test_complete_table_descriptor_refuses_drift(field, mutation):
    declaration = catalog._PUBLICATION
    observed = deepcopy(declaration["rows"])
    observed["tables"] = deepcopy(declaration["tables"])
    rows = observed["tables"]["aep.budget_allocation_heads"][field]
    if mutation == "missing":
        del observed["tables"]["aep.budget_allocation_heads"][field]
    elif mutation == "duplicate" and rows:
        rows.append(deepcopy(rows[0]))
    elif mutation == "altered" and rows:
        rows[0].append("altered")
    else:
        rows.append(["undeclared"])
    with pytest.raises(ValueError, match="funding_predecessor_catalog"):
        catalog._subtract(observed, declaration)


def test_closed_function_signatures_and_custody_constraint_rows():
    assert len(catalog._CUSTODY["rows"]["functions"]) == 10
    assert len(catalog._GATE["rows"]["functions"]) == 4
    assert len(catalog._PUBLICATION["rows"]["functions"]) == 3
    assert set(catalog._CUSTODY["table_rows"]) == {
        "aep.domain_enrollment_head",
        "aep.domain_enrollment_operations",
        "aep.domain_enrollment_tail",
    }
    for fields in catalog._CUSTODY["table_rows"].values():
        assert set(fields) == {"constraints"}
        assert len(fields["constraints"]) == 1
        assert fields["constraints"][0][:2] == ["current_custody_complete", "t"]


def test_boolean_does_not_impersonate_catalog_integer():
    with pytest.raises(ValueError, match="funding_predecessor_catalog"):
        catalog._remove([[True]], [[1]])
