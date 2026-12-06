"""Explicit setting compatibility only; no eligibility or authority is established."""

import copy
import json
from pathlib import Path

import pytest

from ai_support.model_settings import model_settings_errors

CONTRACTS = Path(__file__).resolve().parents[2] / "docs/contracts"
CASES = json.loads((CONTRACTS / "fixtures/agent-authoring.json").read_text())["settings_cases"]


@pytest.fixture
def inputs():
    row = CASES[0]
    return copy.deepcopy(row["choice"]), copy.deepcopy(row["supported"])


def unavailable():
    return {
        "state": "unavailable",
        "qualification_record_id": None,
        "reasoning_effort_values": [],
        "recommended_reasoning_effort": None,
        "temperature_range": None,
        "max_output_tokens": None,
        "settings_digest": None,
    }


def unspecified(choice):
    choice["settings"] = {name: None for name in choice["settings"]}
    choice["settings_capability_digest"] = None
    return choice


def invoke(choice, supported):
    before = copy.deepcopy((choice, supported))
    try:
        return model_settings_errors(choice, supported)
    finally:
        assert (choice, supported) == before


@pytest.mark.parametrize("row", CASES, ids=lambda row: row["name"])
def test_independent_design_scenarios_preserve_malformed_fixture_distinction(row):
    choice, supported = copy.deepcopy((row["choice"], row["supported"]))
    if row["name"] == "unknown-support":
        # This historical oracle input violates the complete unavailable contract.
        # Keep it unchanged; a valid unavailable record is exercised separately.
        assert row["errors"] == ["MODEL_SETTINGS_UNQUALIFIED"]
        with pytest.raises(ValueError, match="^Model settings contracts rejected$"):
            invoke(choice, supported)
    else:
        assert invoke(choice, supported) == row["errors"]


def test_valid_unavailable_support_is_unqualified_not_invented_defaults(inputs):
    choice, _ = inputs
    assert invoke(choice, unavailable()) == ["MODEL_SETTINGS_UNQUALIFIED"]


@pytest.mark.parametrize("support_state", ["qualified", "unavailable"])
def test_unspecified_settings_have_no_conflicts_without_claiming_readiness(inputs, support_state):
    choice, supported = inputs
    if support_state == "unavailable":
        supported = unavailable()
    choice = unspecified(choice)
    assert invoke(choice, supported) == []
    assert choice["settings_capability_digest"] is None
    assert all(value is None for value in choice["settings"].values())


@pytest.mark.parametrize("value", [None, "b" * 64])
def test_explicit_settings_need_the_exact_capability_digest(inputs, value):
    choice, supported = inputs
    choice["settings_capability_digest"] = value
    assert invoke(choice, supported) == ["MODEL_SETTINGS_STALE"]


def test_diagnostic_precedence_and_stable_independent_sorted_results(inputs):
    choice, supported = inputs
    choice["settings"].update(
        reasoning_effort="unsupported", temperature=0.5, max_output_tokens=4097
    )
    expected = ["MODEL_EFFORT_UNSUPPORTED", "MODEL_OUTPUT_LIMIT", "MODEL_TEMPERATURE_UNSUPPORTED"]
    first = invoke(choice, supported)
    assert first == expected
    first.append("caller mutation")
    assert invoke(choice, supported) == expected
    choice["settings_capability_digest"] = "b" * 64
    assert invoke(choice, supported) == ["MODEL_SETTINGS_STALE"]
    assert invoke(choice, unavailable()) == ["MODEL_SETTINGS_UNQUALIFIED"]


@pytest.mark.parametrize("temperature", [0, 0.25, 1.0, 1.75, 2])
def test_temperature_inclusive_bounds_and_real_numbers(inputs, temperature):
    choice, supported = inputs
    supported["temperature_range"] = {"minimum": temperature, "maximum": temperature}
    choice["settings"]["temperature"] = temperature
    assert invoke(choice, supported) == []


@pytest.mark.parametrize("temperature", [0.249, 1.751])
def test_temperature_outside_supported_range(inputs, temperature):
    choice, supported = inputs
    supported["temperature_range"] = {"minimum": 0.25, "maximum": 1.75}
    choice["settings"]["temperature"] = temperature
    assert invoke(choice, supported) == ["MODEL_TEMPERATURE_UNSUPPORTED"]


@pytest.mark.parametrize("output", [1, 4096])
def test_inclusive_output_bounds(inputs, output):
    choice, supported = inputs
    choice["settings"]["max_output_tokens"] = output
    assert invoke(choice, supported) == []


@pytest.mark.parametrize("side", ["choice", "supported"])
@pytest.mark.parametrize("value", [True, "1", 1.0, 1.5, 0, -1, 1000001, 2**53])
def test_output_requires_exact_bounded_integer_even_when_unspecified(inputs, side, value):
    choice, supported = inputs
    if side == "choice":
        choice["settings"]["max_output_tokens"] = value
    else:
        unspecified(choice)
        supported["max_output_tokens"] = value
    with pytest.raises(ValueError, match="^Model settings contracts rejected$"):
        invoke(choice, supported)


@pytest.mark.parametrize("side", ["choice", "minimum", "maximum", "output", "supported_output"])
@pytest.mark.parametrize("value", [float("nan"), float("inf"), -float("inf")])
def test_nonfinite_numbers_reject_without_leaking_submitted_values(inputs, side, value):
    choice, supported = inputs
    supported["temperature_range"] = {"minimum": 0, "maximum": 2}
    if side == "choice":
        choice["settings"]["temperature"] = value
    elif side == "output":
        choice["settings"]["max_output_tokens"] = value
    elif side == "supported_output":
        supported["max_output_tokens"] = value
    else:
        supported["temperature_range"][side] = value
    with pytest.raises(ValueError, match="^Model settings contracts rejected$"):
        model_settings_errors(choice, supported)
    # NaN is unequal to itself; inspect identity to avoid a misleading equality oracle.
    target = choice["settings"] if side in {"choice", "output"} else supported
    if side in {"minimum", "maximum"}:
        target = supported["temperature_range"]
    field = {
        "choice": "temperature",
        "output": "max_output_tokens",
        "supported_output": "max_output_tokens",
    }.get(side, side)
    assert target[field] is value


@pytest.mark.parametrize("explicit", [False, True])
@pytest.mark.parametrize(
    "patch",
    [
        {"temperature_range": {"minimum": 1.5, "maximum": 0.5}},
        {"recommended_reasoning_effort": "not-supported"},
        {"reasoning_effort_values": []},
        {"settings_digest": "a" * 64 + "\n"},
    ],
)
def test_internally_inconsistent_metadata_rejects_before_any_shortcut(inputs, explicit, patch):
    choice, supported = inputs
    if not explicit:
        unspecified(choice)
    supported.update(patch)
    with pytest.raises(ValueError, match="^Model settings contracts rejected$"):
        invoke(choice, supported)


@pytest.mark.parametrize("side", ["choice", "supported"])
@pytest.mark.parametrize("malformed", [None, [], {}, {"unknown": "private-value"}])
def test_both_complete_contracts_are_required(inputs, side, malformed):
    choice, supported = inputs
    if side == "choice":
        choice = malformed
    else:
        choice, supported = unspecified(choice), malformed
    with pytest.raises(ValueError, match="^Model settings contracts rejected$"):
        invoke(choice, supported)


@pytest.mark.parametrize("side", ["choice", "supported"])
def test_unknown_members_reject_without_echoing_private_input(inputs, side):
    choice, supported = inputs
    target = choice if side == "choice" else supported
    target["unknown"] = "private-value"
    with pytest.raises(ValueError, match="^Model settings contracts rejected$"):
        invoke(choice, supported)


def test_caching_is_schema_checked_but_never_resolved_or_changed(inputs):
    choice, supported = inputs
    unspecified(choice)
    choice["caching"] = {
        "option_id": "operator-choice",
        "capability_digest": "b" * 64,
        "policy_digest": "c" * 64,
    }
    assert invoke(choice, supported) == []
    choice["caching"]["unknown"] = True
    with pytest.raises(ValueError, match="^Model settings contracts rejected$"):
        invoke(choice, supported)


def test_no_recommendation_is_inserted_or_missing_setting_filled(inputs):
    choice, supported = inputs
    choice["settings"]["reasoning_effort"] = None
    assert invoke(choice, supported) == []
    assert choice["settings"]["reasoning_effort"] is None


def test_no_io_is_performed_during_compatibility_calculation(inputs, monkeypatch):
    choice, supported = inputs

    def denied(*args, **kwargs):
        pytest.fail("Compatibility calculation attempted filesystem I/O")

    monkeypatch.setattr("builtins.open", denied)
    monkeypatch.setattr(Path, "open", denied)
    assert invoke(choice, supported) == []
