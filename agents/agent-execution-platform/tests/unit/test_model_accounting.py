"""Token pricing and ModelReceipt accounting boundary without ledger effects."""

import json
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

import pytest
from tests.unit.test_model_usage import missing, usage

from ai_support.contracts import canonical_json
from ai_support.model_accounting import TokenRates, check_receipt_cost, reservation_cost

RATES = TokenRates(
    revision="price-v1",
    tokens_per_unit=1,
    uncached=4,
    read=1,
    output=8,
    writes=(("5m", 5), ("1h", 7)),
)


def estimate(rates=RATES, **changes):
    return reservation_cost(
        **{
            "rates": rates,
            "input_tokens": 100,
            "output_limit": 10,
            "allowed_writes": ("5m",),
            **changes,
        }
    )


def receipt(**changes):
    return {
        "request_id": "request",
        "reservation_id": "reservation",
        "execution_scope": "service",
        "model_binding": None,
        "state": "completed",
        "output_artifact_id": "output",
        "failure_code": None,
        "reservation_state": "settled",
        "usage": usage(),
        **changes,
    }


def cost(record, **changes):
    raw = canonical_json(record)
    return check_receipt_cost(
        **{
            "receipt": raw,
            "verified_sha256": sha256(raw).hexdigest(),
            "request_id": "request",
            "reservation_id": "reservation",
            "model_binding": None,
            "rates": RATES,
            "no_charge_verified": False,
            **changes,
        }
    )


def test_reserve_full_miss_or_highest_permitted_write_plus_output():
    assert estimate() == 580
    assert estimate(allowed_writes=("5m", "1h")) == 780
    assert estimate(allowed_writes=()) == 480
    assert estimate(replace(RATES, uncached=6)) == 680
    assert estimate(replace(RATES, read=9)) == 980
    assert estimate(replace(RATES, tokens_per_unit=3)) == 194
    assert estimate(input_tokens=0) == 80


@pytest.mark.parametrize(
    "bad",
    [
        {"input_tokens": 1.0},
        {"output_limit": True},
        {"output_limit": -1},
        {"input_tokens": 2**53 - 1},
        {"allowed_writes": ("30m",)},
        {"allowed_writes": ("5m", "5m")},
        {"allowed_writes": ["5m"]},
        {"rates": None},
        {"rates": replace(RATES, tokens_per_unit=0)},
        {"rates": replace(RATES, uncached=-1)},
        {"rates": replace(RATES, read=False)},
        {"rates": replace(RATES, output=0.1)},
        {"rates": replace(RATES, revision="")},
        {"rates": replace(RATES, writes=(("5m", 4), ("5m", 5)))},
        {"rates": replace(RATES, writes=(("unsupported", 2),))},
    ],
)
def test_unknown_or_invalid_limits_block_reservation(bad):
    with pytest.raises(ValueError):
        estimate(**bad)


def test_verified_receipt_prices_each_class_once():
    assert cost(receipt()) == 10 * 4 + 6 * 1 + 2 * 5 + 3 * 7 + 9 * 8
    assert cost(receipt(usage=usage(billed_cost_microunits=12)), rates=None) == 12
    assert cost(receipt(usage=usage(billed_cost_microunits=0))) == 0
    assert (
        cost(
            receipt(
                usage=usage(
                    availability="partial", cache_write_input_tokens=None, billed_cost_microunits=5
                )
            )
        )
        == 5
    )


@pytest.mark.parametrize("state", ["canceled", "failed", "completed"])
def test_outcome_alone_cannot_settle_or_refund(state):
    data = receipt(
        usage=missing(),
        state=state,
        output_artifact_id="artifact" if state == "completed" else None,
        failure_code="transport_failure" if state == "failed" else None,
    )
    with pytest.raises(ValueError):
        cost(data)
    data["reservation_state"] = "held"
    assert cost(data) is None
    data["reservation_state"] = "released_no_charge"
    with pytest.raises(ValueError):
        cost(data)
    assert cost(data, no_charge_verified=True) == 0


@pytest.mark.parametrize(
    "data",
    [
        usage(availability="partial"),
        missing(),
        usage(pricing_revision=None),
        usage(pricing_revision="old"),
        usage(cache_write_input_tokens=6),
        usage(billing_basis="gpu_hour"),
        usage(billing_basis="gpu_hour", billed_cost_microunits=1),
        usage(availability="partial", provider_receipt_ref=None, billed_cost_microunits=2),
        usage(total_input_tokens=50, billed_cost_microunits=12),
    ],
)
def test_unverified_cost_cannot_support_token_settlement(data):
    with pytest.raises(ValueError):
        cost(receipt(usage=data))


@pytest.mark.parametrize(
    "bad", [None, replace(RATES, writes=(("5m", 1),)), replace(RATES, tokens_per_unit=2)]
)
def test_price_reconstruction_requires_complete_exact_rates_and_whole_microunits(bad):
    with pytest.raises(ValueError):
        cost(receipt(), rates=bad)


def test_no_charge_cannot_contradict_billed_usage():
    data = receipt(usage=usage(billed_cost_microunits=1), reservation_state="released_no_charge")
    with pytest.raises(ValueError):
        cost(data, no_charge_verified=True)


def test_unknown_and_late_observations_stay_held():
    data = receipt(
        state="unknown",
        reservation_state="held",
        output_artifact_id=None,
        usage=usage(billed_cost_microunits=9),
    )
    assert cost(data) is None
    data["reservation_state"] = "settled"
    with pytest.raises(ValueError):
        cost(data)


def test_run_cost_requires_independent_matching_binding():
    binding = {"binding_id": "slot", "binding_digest": "c" * 64}
    data = receipt(execution_scope="run", model_binding=binding)
    assert cost(data, model_binding=canonical_json(binding)) == 149
    with pytest.raises(ValueError):
        cost(data, model_binding=canonical_json({**binding, "binding_id": "other"}))
    with pytest.raises(ValueError):
        cost(data)


@pytest.mark.parametrize(
    "fields",
    [
        {"verified_sha256": "f" * 64},
        {"receipt": None},
        {"request_id": "other"},
        {"reservation_id": "other"},
        {"model_binding": b"null"},
        {"no_charge_verified": True},
        {"no_charge_verified": 1},
    ],
)
def test_foreign_or_conflicting_receipt_evidence_fails(fields):
    with pytest.raises(ValueError):
        cost(receipt(), **fields)


def test_exact_canonical_and_model_binding_digest_required():
    data = receipt()
    raw = canonical_json(data) + b" "
    with pytest.raises(ValueError):
        cost(data, receipt=raw, verified_sha256=sha256(raw).hexdigest())
    binding = {"binding_id": "slot", "binding_digest": "a" * 64 + "\n"}
    with pytest.raises(ValueError):
        cost(
            receipt(execution_scope="run", model_binding=binding),
            model_binding=canonical_json(binding),
        )


def test_malformed_write_tuple_and_overflow():
    with pytest.raises(ValueError):
        estimate(replace(RATES, writes=(("5m",),)))
    with pytest.raises(ValueError):
        cost(receipt(), rates=replace(RATES, output=2**53 - 1))
    assert estimate(replace(RATES, uncached=2**53 - 1, tokens_per_unit=2**53 - 1)) == 101


def test_canonical_execution_examples_agree_on_reservation_and_disposition():
    # Restrict the comparison to the two accounting predicates. Execution,
    # lineage, native request and retry conditions have independent owners.
    group = json.loads(
        (Path(__file__).parents[2] / "docs/contracts/fixtures/prompt-caching.json").read_bytes()
    )["execution"]
    for case in group["cases"]:
        state = deepcopy(group["base"])
        for patch in case["patches"]:
            target = state
            for name in patch["path"][:-1]:
                target = target[name]
            target[patch["path"][-1]] = deepcopy(patch["value"])
        errors = set(case["errors"])
        rates = replace(
            RATES,
            revision=group["base"]["usage"]["pricing_revision"],
            uncached=state["base_rate"],
            writes=(("5m", state["write_rate"]),),
            output=state["output_rate"],
        )
        bound = estimate(
            rates, input_tokens=state["full_input_count"], output_limit=state["max_output_tokens"]
        )
        assert (bound > state["reserved_cost"]) == ("PC_RESERVATION" in errors), case["name"]
        disposition = (
            "released_no_charge"
            if state["released_no_charge"]
            else ("settled" if state["settled"] else "held")
        )
        data = receipt(usage=state["usage"], reservation_state=disposition)
        if errors.intersection({"PC_UNKNOWN_SETTLEMENT", "PC_NO_CHARGE"}):
            with pytest.raises(ValueError):
                cost(data, rates=rates, no_charge_verified=state["authoritative_no_charge"])
        else:
            amount = cost(data, rates=rates, no_charge_verified=state["authoritative_no_charge"])
            assert (amount is None) == (disposition == "held"), case["name"]
