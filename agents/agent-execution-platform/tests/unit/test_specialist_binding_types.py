"""Current draft admission rejects ambiguous helper inputs before receipt comparison."""

from copy import deepcopy

import pytest
from fastapi import HTTPException
from tests.unit import test_agent_drafts
from tests.unit import test_specialist_contracts_oracle as oracle

from ai_support.agents.specialist_contracts import (
    BindingContext,
    SpecialistContractError,
    SpecialistContracts,
    TrustedBindingSlot,
)
from ai_support.contracts import canonical_json

admission = test_agent_drafts.admission


def scenario():
    return oracle.binding_fixture().scenario(194, oracle.CORPUS, oracle.CATALOG)


def choose(case):
    context = BindingContext(
        **case["scope"],
        slots=tuple(TrustedBindingSlot(**row) for row in case["slots"]),
        purpose_defaults=case["defaults"],
        eligible_selections=tuple(case["eligible"]),
    )
    result = SpecialistContracts().choose_bindings(case["requested"], context)
    return {choice.slot_id: choice for choice in result}


def ambiguous(row, key):
    assert type(row[key]) is int
    before = canonical_json(row)
    row[key] = float(row[key])
    assert canonical_json(row) == before


def test_inherited_selection_must_be_eligible_for_the_child_purpose():
    case = scenario()
    parent = choose(case)["root"].selection
    case["eligible"] = [
        (purpose, selection)
        for purpose, selection in case["eligible"]
        if purpose != "code" or selection != parent
    ]
    with pytest.raises(SpecialistContractError) as failure:
        choose(case)
    assert failure.value.code == "eligibility"


def test_float_temperature_is_not_an_integer_field():
    case = scenario()
    rich = deepcopy(case["models"]["rich"])
    rich["settings"]["temperature"] = 1.0
    case["requested"][0]["selection"] = rich
    for purpose in ("general", "code"):
        case["eligible"].append((purpose, deepcopy(rich)))
    assert choose(case)["helper-1"].selection == rich


def draft():
    case = scenario()
    value = case["slots"][0]["definition"]["settings"]
    value["model_selection"] = deepcopy(case["models"]["rich"])
    value["helpers"][0]["model_selection"] = deepcopy(case["models"]["rich"])
    value["tool_selections"] = [
        {
            "installation_id": "fixture-installation",
            "component_id": "fixture-component",
            "operation_ids": ["fixture-read"],
            "target_scope_ids": ["fixture-scope"],
            "connection_binding": {
                "connection_id": "fixture-connection",
                "configuration_revision": 1,
                "principal_binding": "current_user",
            },
        }
    ]
    return value


LIMITS = (
    "max_helpers",
    "max_parallel_helpers",
    "max_depth",
    "max_model_calls",
    "max_cost_microunits",
    "max_duration_seconds",
)


@pytest.mark.parametrize("revision", [False, True])
@pytest.mark.parametrize("replay", [False, True])
@pytest.mark.parametrize(
    "field",
    [
        "model_selection.settings.max_output_tokens",
        "helpers.0.model_selection.settings.max_output_tokens",
        "helpers.0.agent_revision",
        "helpers.0.max_model_calls",
        "helpers.0.max_cost_microunits",
        "tool_selections.0.connection_binding.configuration_revision",
        *("safeguards." + name for name in LIMITS),
        *("helpers.0.safeguards." + name for name in LIMITS),
    ],
)
def test_exact_integer_draft_fields_precede_receipt_lookup(admission, field, replay, revision):
    state, send = admission
    original = {"settings": draft(), **({"expected_revision": 1} if revision else {})}
    if replay:
        assert send(original, revision=revision)[0] == (200 if revision else 201)
    changed = deepcopy(original)
    row = changed["settings"]
    *path, key = field.split(".")
    for part in path:
        row = row[int(part) if part.isdigit() else part]
    ambiguous(row, key)
    assert canonical_json(original) == canonical_json(changed)
    before = deepcopy((state.store.rows, state.writes))
    state.store.queries.clear()
    with pytest.raises(HTTPException) as error:
        send(changed, revision=revision)
    assert error.value.status_code == 422 and state.authority == int(replay) + 1
    assert state.store.queries == [] and (state.store.rows, state.writes) == before


def test_draft_permissions_precede_helper_checks_and_temperatures_remain_numeric(admission):
    state, send = admission
    settings = draft()
    settings["helpers"][0]["model_selection"]["settings"]["temperature"] = 1.0
    value = {"settings": settings}
    first = send(value)
    assert first[0] == 201 and send(value) == first
    state.denied = True
    state.store.queries.clear()
    ambiguous(settings["helpers"][0], "max_model_calls")
    with pytest.raises(HTTPException) as error:
        send(value)
    assert error.value.status_code == 403 and state.store.queries == []
    assert len(state.writes) == 1
