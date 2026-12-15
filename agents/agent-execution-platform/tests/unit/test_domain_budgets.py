"""Private input boundaries; no synthetic receipt is spending authority."""

from copy import deepcopy
from types import SimpleNamespace

import pytest
from psycopg.pq import TransactionStatus

from ai_support.domain_budgets.inputs import MAXIMUM, validated
from ai_support.domain_budgets.store import reserve


def request():
    return {
        "operation_id": "operation",
        "envelope_id": "envelope",
        "expected_envelope_revision": 1,
        "expected_fence": 1,
        "request_id": "request",
        "request_digest": "a" * 64,
        "amounts": {"tokens": 1, "tool_calls": 0, "model_calls": 0, "cost_microunits": 0},
        "deadline": "2030-01-01T12:00:00Z",
    }


@pytest.mark.parametrize("dimension", ["tokens", "tool_calls", "model_calls", "cost_microunits"])
@pytest.mark.parametrize("amount", [1, MAXIMUM])
def test_detached_exact_amounts(dimension, amount):
    value = request()
    value["amounts"] = dict.fromkeys(value["amounts"], 0)
    value["amounts"][dimension] = amount
    result = validated(value)
    value["amounts"][dimension] = 0
    assert result["amounts"][dimension] == amount


@pytest.mark.parametrize("field", ["operation_id", "envelope_id", "request_id"])
@pytest.mark.parametrize("value", ["", "x" * 129, "bad\x00id", True, 5, None])
def test_identifier_boundaries(field, value):
    data = request()
    data[field] = value
    with pytest.raises(ValueError, match="domain_budget_request"):
        validated(data)


@pytest.mark.parametrize(
    "field",
    [
        "expected_fence",
        "expected_envelope_revision",
        "tokens",
        "tool_calls",
        "model_calls",
        "cost_microunits",
    ],
)
@pytest.mark.parametrize("value", [True, False, -1, MAXIMUM + 1, 1.0, "1", None])
def test_exact_integer_boundaries(field, value):
    data = request()
    (data if field.startswith("expected") else data["amounts"])[field] = value
    with pytest.raises(ValueError, match="domain_budget_request"):
        validated(data)


@pytest.mark.parametrize(
    "deadline",
    [
        "2030-01-01T24:00:00Z",
        "2030-01-01T23:59:60Z",
        "2030-02-30T12:00:00Z",
        "0000-01-01T00:00:00Z",
        "2030-01-01",
        "2030-01-01T12:00:00+00:00",
        "2030-01-01T12:00:00.1234567Z",
        True,
        None,
    ],
)
def test_deadline_boundaries(deadline):
    data = request()
    data["deadline"] = deadline
    with pytest.raises(ValueError, match="domain_budget_request"):
        validated(data)


@pytest.mark.parametrize(
    "fault", ["extra", "missing", "amount_extra", "amount_missing", "zero", "digest", "shape"]
)
def test_request_shape(fault):
    data = request()
    if fault == "extra":
        data["authority"] = True
    elif fault == "missing":
        data.pop("expected_fence")
    elif fault == "amount_extra":
        data["amounts"]["calls"] = 1
    elif fault == "amount_missing":
        data["amounts"].pop("tool_calls")
    elif fault == "zero":
        data["amounts"] = dict.fromkeys(data["amounts"], 0)
    elif fault == "digest":
        data["request_digest"] = "A" * 64
    else:
        data = []
    with pytest.raises(ValueError, match="domain_budget_request"):
        validated(data)


def test_transaction_is_required_before_any_sql():
    connection = SimpleNamespace(info=SimpleNamespace(transaction_status=TransactionStatus.IDLE))
    with pytest.raises(ValueError, match="transaction_required"):
        reserve(connection, request())


def test_receipt_is_detached_and_not_runtime_authority():
    value = {"qualified_for_runtime": False, "accounting_state": "held"}

    class Connection:
        info = SimpleNamespace(transaction_status=TransactionStatus.INTRANS)

        def execute(self, query, parameters):
            assert query == "SELECT aep.budget_reserve(%s)"
            assert parameters[0].obj == request()
            return SimpleNamespace(fetchone=lambda: (deepcopy(value),))

    result = reserve(Connection(), request())
    result.snapshot()["qualified_for_runtime"] = True
    assert result.snapshot() == value
    assert "held" not in repr(result)


def test_three_dimension_request_has_no_current_compatibility_path():
    data = request()
    data["amounts"].pop("model_calls", None)
    with pytest.raises(ValueError, match="domain_budget_request"):
        validated(data)


def test_independent_model_call_amount_is_current():
    data = request()
    data["amounts"] = {"tokens": 0, "tool_calls": 0, "model_calls": MAXIMUM, "cost_microunits": 0}
    assert validated(data)["amounts"] == data["amounts"]
