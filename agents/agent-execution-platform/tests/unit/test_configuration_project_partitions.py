"""Strict detached declarations never establish allocation or current authority."""

import copy
import json

import pytest
from tests.unit.test_foundation_contract import budget_policy

from ai_support.configuration import compile_tenant_budget
from ai_support.configuration_project_partitions import (
    select_project_partition,
    validate_project_partition_policy,
)
from ai_support.contracts import canonical_json

DIMENSIONS = ("tokens", "tool_calls", "model_calls", "cost_microunits")
DOMAINS = ("application_db", "knowledge_db", "memory_db")
MAX = 2**53 - 1


def partition(project="project", domain="application_db", amount=1):
    return {
        "domain": domain,
        "application_project_id": project,
        "limits": dict.fromkeys(DIMENSIONS, amount),
    }


def policy():
    return {**budget_policy(), "project_partitions": [partition()]}


def select(raw, **changes):
    return select_project_partition(
        raw,
        **{
            "expected_deployment_id": "fixture-deployment",
            "expected_tenant_id": "fixture-tenant",
            "domain": "application_db",
            "application_project_id": "project",
            **changes,
        },
    )


def test_historical_absence_is_readable_but_never_selectable():
    old = budget_policy()
    assert compile_tenant_budget(old)["qualified_for_runtime"] is False
    with pytest.raises(ValueError, match="configuration_project_partition_content"):
        select(canonical_json(old))
    empty = {**old, "project_partitions": []}
    assert validate_project_partition_policy(canonical_json(empty)) == empty
    with pytest.raises(ValueError, match="configuration_project_partition_absent"):
        select(canonical_json(empty))


def test_detached_output_and_zero_capacity():
    value = policy()
    value["project_partitions"][0]["limits"] = dict.fromkeys(DIMENSIONS, 0)
    raw = canonical_json(value)
    selected = select(raw)
    assert selected["limits"] == dict.fromkeys(DIMENSIONS, 0)
    assert selected["qualified_for_runtime"] is False
    selected["limits"]["tokens"] = 100
    assert select(raw)["limits"]["tokens"] == 0
    assert value["project_partitions"][0]["limits"]["tokens"] == 0


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("dimension", DIMENSIONS)
def test_conservation_is_per_domain_per_dimension(domain, dimension):
    value = policy()
    ceiling = next(row for row in value["dimensions"] if row["dimension"] == dimension)[
        "domain_allocations"
    ][domain]
    value["project_partitions"] = [partition("a", domain, 0), partition("b", domain, 0)]
    value["project_partitions"][0]["limits"][dimension] = ceiling - 1
    value["project_partitions"][1]["limits"][dimension] = 1
    assert validate_project_partition_policy(canonical_json(value)) == value
    value["project_partitions"][1]["limits"][dimension] += 1
    with pytest.raises(ValueError):
        compile_tenant_budget(value)
    with pytest.raises(ValueError):
        validate_project_partition_policy(canonical_json(value))


@pytest.mark.parametrize("dimension", DIMENSIONS)
@pytest.mark.parametrize(
    "bad", [True, False, 1.0, -1, MAX + 1, "1", None, float("nan"), float("inf")]
)
def test_exact_safe_integers(dimension, bad):
    value = policy()
    value["project_partitions"][0]["limits"][dimension] = bad
    with pytest.raises(ValueError):
        compile_tenant_budget(value)
    with pytest.raises(ValueError):
        validate_project_partition_policy(json.dumps(value).encode())


@pytest.mark.parametrize("amount", [0, MAX])
def test_exact_extreme_vectors(amount):
    value = policy()
    for row in value["dimensions"]:
        row["tenant_limit"] = amount
        row["domain_allocations"] = dict.fromkeys(DOMAINS, 0)
        row["domain_allocations"]["application_db"] = amount
    value["project_partitions"] = [partition(amount=amount)]
    assert select(canonical_json(value))["limits"] == dict.fromkeys(DIMENSIONS, amount)


@pytest.mark.parametrize(
    "fault",
    [
        "duplicate",
        "unsorted",
        "row-extra",
        "row-missing",
        "limit-extra",
        "limit-missing",
        "bad-domain",
        "empty-id",
        "nul-id",
        "long-id",
        "surrogate",
        "map-type",
        "too-many",
    ],
)
def test_closed_shape_identity_and_order(fault):
    value = policy()
    row = value["project_partitions"][0]
    if fault == "duplicate":
        other = copy.deepcopy(row)
        other["limits"]["tokens"] = 2
        value["project_partitions"].append(other)
    elif fault == "unsorted":
        value["project_partitions"] = [partition("b"), partition("a")]
    elif fault == "row-extra":
        row["authority"] = True
    elif fault == "row-missing":
        del row["limits"]
    elif fault == "limit-extra":
        row["limits"]["execution_pods"] = 0
    elif fault == "limit-missing":
        del row["limits"]["model_calls"]
    elif fault == "bad-domain":
        row["domain"] = "other"
    elif fault in {"empty-id", "nul-id", "long-id", "surrogate"}:
        row["application_project_id"] = {
            "empty-id": "",
            "nul-id": "x\x00",
            "long-id": "x" * 129,
            "surrogate": "\ud800",
        }[fault]
    elif fault == "map-type":
        value["project_partitions"] = {}
    else:
        value["project_partitions"] = [partition(f"p{i:03}", amount=0) for i in range(257)]
    with pytest.raises(ValueError):
        compile_tenant_budget(value)
    with pytest.raises(ValueError):
        validate_project_partition_policy(json.dumps(value).encode())


def test_full_256_map_and_utf8_tuple_order_not_json_key_order():
    value = policy()
    value["project_partitions"] = [partition(f"p{i:03}", amount=0) for i in range(256)]
    assert validate_project_partition_policy(canonical_json(value)) == value
    value["project_partitions"] = [partition("\ue000"), partition("😀")]
    assert validate_project_partition_policy(canonical_json(value)) == value
    value["project_partitions"].reverse()
    with pytest.raises(ValueError):
        validate_project_partition_policy(canonical_json(value))
    value["project_partitions"] = [partition("same", domain) for domain in DOMAINS]
    assert validate_project_partition_policy(canonical_json(value)) == value


@pytest.mark.parametrize(
    "changes",
    [
        {"expected_deployment_id": "other"},
        {"expected_tenant_id": "other"},
        {"domain": "knowledge_db"},
        {"domain": "other"},
        {"application_project_id": "missing"},
        {"application_project_id": ""},
        {"expected_tenant_id": True},
        {"application_project_id": True},
    ],
)
def test_exact_selection_correspondence(changes):
    with pytest.raises(ValueError):
        select(canonical_json(policy()), **changes)


@pytest.mark.parametrize(
    "fault",
    [
        "empty",
        "oversize",
        "mutable",
        "noncanonical",
        "duplicate-key",
        "depth",
        "nodes",
        "invalid-utf8",
    ],
)
def test_wire_bounds_and_canonical_content(fault):
    raw = canonical_json(policy())
    values = {
        "empty": b"",
        "oversize": b" " * (1024**2 + 1),
        "mutable": bytearray(raw),
        "noncanonical": raw + b"\n",
        "duplicate-key": raw.replace(b'"revision":1', b'"revision":1,"revision":1'),
        "depth": b"[" * 34 + b"0" + b"]" * 34,
        "nodes": b"[" + b"0," * 100000 + b"0]",
        "invalid-utf8": b"\xff",
    }
    with pytest.raises(ValueError):
        validate_project_partition_policy(values[fault])
