"""Pure physical identity and canonical request checks; no admission proof."""

import copy
import json

import pytest
import rfc8785
from tests.fixtures.reservation_vector import request

from ai_support.contracts import canonical_json
from ai_support.resource_reservations.inputs import (
    allocation_id,
    physical_pool_id,
    request_bytes,
    reservation_id,
)
from ai_support.resource_reservations.store import reserve


def test_physical_identity_has_no_deployment_policy_or_window_alias():
    first = physical_pool_id("node", "platform", "node-uid", "memory_bytes")
    assert first == physical_pool_id("node", "platform", "node-uid", "memory_bytes")
    assert len(first) == 64
    assert first != physical_pool_id("node", "platform", "other", "memory_bytes")


@pytest.mark.parametrize(
    ("kind", "resource"),
    [("node", "cost_microunits"), ("node", "persistent_bytes"), ("volume", "cpu_millicores")],
)
def test_unqualified_capacity_joins_are_rejected(kind, resource):
    with pytest.raises(ValueError):
        physical_pool_id(kind, "platform", "resource", resource)


def capacity():
    return {
        "tenant": "tenant",
        "project": "project",
        "pools": [
            (physical_pool_id("node", "platform", "node-1", resource), resource)
            for resource in ("cpu_millicores", "memory_bytes")
        ],
    }


@pytest.mark.parametrize(
    "parent",
    [
        "pa:",
        "rr:",
        "rr:" + "A" * 64,
        "rr:" + "a" * 64 + "\n",
        "rr:" + "a" * 63,
        "rr:" + "a" * 65,
        "self",
        "other_pool",
        "other_project",
        "other_tenant",
    ],
)
def test_reject_malformed_or_misbound_parent_before_sql(parent):
    vector = request(capacity())
    first, second = vector["reservations"]
    pool, record = first["pool_id"], first["record"]
    record["parent_reservation_id"] = {
        "self": record["reservation_id"],
        "other_pool": second["record"]["parent_reservation_id"],
        "other_project": allocation_id(pool, "tenant", "other"),
        "other_tenant": allocation_id(pool, "other", "project"),
    }.get(parent, parent)
    with pytest.raises(ValueError, match="^Invalid reservation parent$"):
        reserve(None, vector)


@pytest.mark.parametrize("child", [False, True])
def test_valid_lineage_preserves_input_and_exact_replay_order(child):
    context = capacity()
    parents = {
        pool: reservation_id(pool, "tenant", "project", "prior") for pool, _ in context["pools"]
    }
    vector = request(context, parents=parents if child else None)
    original = copy.deepcopy(vector)
    raw = request_bytes(vector)
    assert vector == original
    expected = sorted(vector["reservations"], key=lambda item: item["pool_id"])
    assert json.loads(raw) == {**original, "reservations": expected}
    vector["reservations"].reverse()
    assert request_bytes(vector) == raw


@pytest.mark.parametrize(
    "mutation,reason",
    [
        ("extra", "Invalid reservation request"),
        ("operation", "Invalid resource identity"),
        ("empty", "Invalid reservation vector"),
        ("too_many", "Invalid reservation vector"),
        ("dimension", "Invalid reservation dimension"),
        ("duplicate", "Duplicate or invalid physical pool"),
    ],
)
def test_reject_invalid_vector_structure(mutation, reason):
    vector = request(capacity())
    items = vector["reservations"]
    if mutation == "extra":
        vector["verified"] = True
    elif mutation == "operation":
        vector["operation_id"] = "bad\x00operation"
    elif mutation == "empty":
        items.clear()
    elif mutation == "too_many":
        items.extend([items[0]] * 63)
    elif mutation == "dimension":
        items[0]["extra"] = None
    else:
        items.append(items[0])
    with pytest.raises(ValueError, match=reason):
        request_bytes(vector)


@pytest.mark.parametrize(
    "field,value,reason",
    [
        ("objective_revision", 1.0, "Invalid binding integer"),
        ("generation", 1.0, "Invalid binding generation"),
        ("lease_epoch", 1.0, "Invalid resource quantity"),
        ("reserved", 0, "Invalid initial reservation"),
        ("run_id", "wrong-run", "Invalid initial reservation"),
        ("profile_id", "different", "Mixed reservation vector identity"),
    ],
)
def test_one_invalid_dimension_rejects_whole_request(field, value, reason):
    vector = request(capacity())
    record = vector["reservations"][-1]["record"]
    if field in {"objective_revision", "generation"}:
        record["binding"] = dict(record["binding"], case_id="case", generation=1)
        record["binding"][field] = value
    else:
        record[field] = value
    with pytest.raises(ValueError, match=reason):
        request_bytes(vector)


def test_bounded_dimension_count_does_not_waive_byte_limit(monkeypatch):
    context = capacity()
    context["pools"] = [
        (physical_pool_id("node", "platform", str(i), "memory_bytes"), "memory_bytes")
        for i in range(64)
    ]
    vector = request(context)
    assert len(json.loads(request_bytes(vector))["reservations"]) == 64
    for item in vector["reservations"]:
        item["record"]["runtime_binding_id"] = "雪" * 512
        item["record"]["task_group_id"] = "雪" * 512
    assert len(request_bytes(vector)) <= 262144
    for item in vector["reservations"]:
        item["record"]["binding"]["task_id"] = "large-task-identity-01"
    assert len(canonical_json(vector)) > 262144
    original = rfc8785.dump
    observed = []

    def observe_buffer(obj, sink):
        try:
            original(obj, sink)
        finally:
            observed.append(sink.tell())

    monkeypatch.setattr(rfc8785, "dump", observe_buffer)
    with pytest.raises(ValueError, match="^Reservation vector exceeds limit$"):
        request_bytes(vector)
    assert len(observed) == 1
    assert 0 < observed[0] <= 262144
