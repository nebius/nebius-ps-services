"""Private Research requests use independent approved facts, never provider I/O."""

import hashlib
from copy import deepcopy
from dataclasses import replace

import pytest
from tests.unit.test_public_web_reservation import rebind, trial

from ai_support.contracts import canonical_json
from ai_support.domain_budgets.inputs import MAXIMUM
from ai_support.public_web_research import PublicRelease, ResearchScope, prepare_research


def digest(value):
    return hashlib.sha256(canonical_json(value)).hexdigest()


def approved(model="mini"):
    args = trial("research")
    del args["tool"]
    del args["reservation"]["request_id"], args["reservation"]["request_digest"]
    scope = ResearchScope("tenant", "project", "lineage", "objective", "gap")
    args.update(
        scope=scope,
        brief="Compare the two public guides.",
        model=model,
        reason="Compare documented limits across selected releases",
    )
    args["release"] = PublicRelease(
        release_id="release",
        authorized=True,
        scope_sha256=digest(
            {
                "tenant_id": "tenant",
                "application_project_id": "project",
                "lineage_id": "lineage",
                "objective_id": "objective",
                "evidence_gap_id": "gap",
            }
        ),
        arguments_sha256=digest({"input": args["brief"], "model": model}),
        policy_sha256=args["policy_sha256"],
        expires_at="2026-10-22T12:03:00Z",
    )
    return args


def prepare(args):
    original = deepcopy(args)
    try:
        return prepare_research(**args)
    finally:
        assert original == args


@pytest.mark.parametrize(("model", "cost"), [("mini", 880000), ("pro", 2000000)])
def test_current_read_has_a_stable_scope_and_exact_cost(model, cost):
    args = approved(model)
    plan = prepare(args)
    assert plan == prepare(args)
    assert plan.scope_sha256 == args["release"].scope_sha256
    assert plan.arguments_sha256 == args["release"].arguments_sha256
    assert plan.binding_id == "sample-destination" and plan.template_id == "public-research"
    assert args["brief"] not in repr(plan) and args["reason"] not in repr(plan)
    reservation = plan.quote()
    assert reservation == {
        **args["reservation"],
        "request_id": plan.scope_sha256,
        "amounts": {"tool_calls": 1, "tokens": 0, "model_calls": 0, "cost_microunits": cost},
    }
    reservation["amounts"]["tool_calls"] = 7
    assert plan.quote()["amounts"]["tool_calls"] == 1


def test_changed_model_and_policy_do_not_create_fresh_scope_allowance():
    first = prepare(approved())
    args = approved("pro")
    second = prepare(args)
    args["admission"]["integration"]["public_web_policy"]["policy_id"] = "replacement"
    rebind(args)
    args["release"] = replace(args["release"], policy_sha256=args["policy_sha256"])
    third = prepare(args)
    assert len({x.intent_sha256 for x in (first, second, third)}) == 3
    assert first.scope_sha256 == second.scope_sha256 == third.scope_sha256
    args["reservation"]["expected_fence"] += 1
    args["reservation"]["operation_id"] = "different-epoch"
    assert prepare(args).intent_sha256 == third.intent_sha256


@pytest.mark.parametrize(
    "field",
    ["tenant_id", "application_project_id", "lineage_id", "objective_id", "evidence_gap_id"],
)
def test_scope_substitution_rejects_original_release(field):
    args = approved()
    args["scope"] = replace(args["scope"], **{field: "different"})
    with pytest.raises(ValueError, match="^Invalid Research request$"):
        prepare(args)


@pytest.mark.parametrize(
    "change",
    [
        {"authorized": 1},
        {"authorized": False},
        {"release_id": " "},
        {"scope_sha256": "b" * 64},
        {"policy_sha256": "0" * 64},
        {"arguments_sha256": "a" * 64},
        {"expires_at": "2026-10-22T12:00:59.999999999Z"},
    ],
)
def test_egress_evidence_must_cover_exact_arguments_and_entire_dispatch(change):
    args = approved()
    args["release"] = replace(args["release"], **change)
    with pytest.raises(ValueError, match="^Invalid Research request$"):
        prepare(args)


@pytest.mark.parametrize(
    "change",
    [
        {"brief": "another question"},
        {"tool_id": "tavily#extract"},
        {"policy_sha256": "b" * 64},
        {"brief": ""},
        {"brief": False},
        {"scope": None},
        {"reason": ""},
        {"reason": True},
        {"model": "auto"},
        {"model": "pro"},
        {"model": []},
        {"task_calls": 8},
        {"tenant_in_flight": 2},
        {"provider_in_flight": True},
        {"admission": None},
        {"reservation": []},
    ],
)
def test_changed_or_unavailable_inputs_never_prepare_a_call(change):
    args = approved()
    args.update(change)
    with pytest.raises(ValueError, match="^Invalid Research request$"):
        prepare(args)


@pytest.mark.parametrize("field", ["amounts", "request_id", "request_digest"])
def test_no_caller_override_of_derived_reservation_fields(field):
    args = approved()
    args["reservation"][field] = "override"
    with pytest.raises(ValueError):
        prepare(args)


def test_model_limit_hard_constraints_template_cut_and_overflow():
    for change in (
        "disabled",
        "limit",
        "hard",
        "template",
        "overflow",
        "unavailable",
        "verifier",
        "expired",
    ):
        args = approved()
        admission = args["admission"]
        policy = admission["integration"]["public_web_policy"]
        if change == "disabled":
            policy["research"]["allowed_models"] = ["pro"]
        elif change == "limit":
            args["brief"] = "é" * 2048
            args["release"] = replace(
                args["release"], arguments_sha256=digest({"input": args["brief"], "model": "mini"})
            )
        elif change == "hard":
            policy["research"]["hard_internal_limits"] = ["cancellation"]
        elif change == "template":
            admission["qualification"]["action_template"]["max_duration_seconds"] = 59
        elif change == "overflow":
            policy["pricing"]["max_credit_price_microunits"] = MAXIMUM
        elif change == "unavailable":
            admission["current"]["revoked_tool_ids"] = ["tavily#research"]
        elif change == "verifier":
            admission["task"]["verification_tools"] = []
        else:
            policy["pricing"]["valid_until"] = "2026-10-22T12:00:59.999999999Z"
        rebind(args)
        args["release"] = replace(args["release"], policy_sha256=args["policy_sha256"])
        with pytest.raises(ValueError, match="^Invalid Research request$"):
            prepare(args)
