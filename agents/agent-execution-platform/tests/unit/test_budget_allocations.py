"""Supplied-state conservation proof, with no publication or accounting authority."""

import copy
import dataclasses
import hashlib
import json
import traceback

import pytest
from tests.unit.test_foundation_contract import budget_policy

from ai_support import budget_allocations
from ai_support.budget_allocations import project_tenant_budget_revision
from ai_support.contracts import canonical_json, strict_json

DIMENSIONS = tuple(row["dimension"] for row in budget_policy()["dimensions"])
DOMAINS = ("application_db", "knowledge_db", "memory_db")
MAX = 2**53 - 1
LIMIT = 1024 * 1024


def snapshot():
    policy = budget_policy()
    return {
        "schema": "aep.budget-allocation-snapshot.v1",
        "deployment_id": policy["deployment_id"],
        "window_id": policy["window_id"],
        "revision": 1,
        "global_limits": dict.fromkeys(DIMENSIONS, 200),
        "policies": [policy],
        "obligations": [],
    }


def obligation(
    identifier, *, tenant="fixture-tenant", state="held", domain="application_db", amount=20
):
    return {
        "obligation_id": identifier,
        "tenant_id": tenant,
        "window_id": "fixture-window",
        "domain": domain,
        "state": state,
        "amounts": {key: amount if key == "tokens" else 0 for key in DIMENSIONS},
    }


def new_policy(tenant="tenant-2"):
    result = budget_policy()
    result["tenant_id"] = tenant
    result["policy_id"] = "policy-" + tenant
    return result


def project(value, policy=None):
    return project_tenant_budget_revision(
        snapshot_bytes=canonical_json(value),
        policy_bytes=canonical_json(policy if policy is not None else budget_policy()),
    )


def test_enrollment_preserves_other_tenants_and_all_disjoint_liabilities():
    value = snapshot()
    value["obligations"] = [
        obligation(state, state=state) for state in ("settled", "held", "unknown")
    ]
    before = copy.deepcopy(value)
    policy = new_policy()
    result = project(value, policy)
    actual = strict_json(result.snapshot_bytes)
    assert value == before
    assert actual == {**value, "revision": 2, "policies": [*value["policies"], policy]}
    assert canonical_json(actual["obligations"]) == canonical_json(value["obligations"])
    assert result.source_sha256 == hashlib.sha256(canonical_json(value)).hexdigest()
    assert result.policy_sha256 == hashlib.sha256(canonical_json(policy)).hexdigest()
    assert result.changed and not result.qualified_for_runtime
    assert "fixture-tenant" not in repr(result)
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.snapshot_bytes = b"replacement"
    with pytest.raises((TypeError, ValueError), match="init=False"):
        dataclasses.replace(result, qualified_for_runtime=True)
    replay = project_tenant_budget_revision(
        snapshot_bytes=result.snapshot_bytes, policy_bytes=canonical_json(policy)
    )
    assert replay.snapshot_bytes == result.snapshot_bytes and not replay.changed


def test_successor_preserves_charges_and_policy_identity():
    value = snapshot()
    value["obligations"] = [
        obligation("held", amount=30),
        obligation("unknown", state="unknown", amount=30),
    ]
    policy = budget_policy()
    policy["revision"] = 2
    policy["dimensions"][0]["tenant_limit"] = 110
    policy["dimensions"][0]["domain_allocations"]["application_db"] = 70
    actual = strict_json(project(value, policy).snapshot_bytes)
    assert actual["policies"] == [policy]
    assert actual["obligations"] == value["obligations"]
    assert actual["global_limits"] == value["global_limits"]


def test_unused_tenant_headroom_can_reduce_without_releasing_domain_capacity():
    value = snapshot()
    value["policies"][0]["dimensions"][0]["tenant_limit"] = 110
    policy = budget_policy()
    policy["revision"] = 2
    assert strict_json(project(value, policy).snapshot_bytes)["policies"] == [policy]


@pytest.mark.parametrize("dimension", DIMENSIONS)
def test_global_capacity_is_shared_by_all_tenants(dimension):
    value = snapshot()
    value["policies"].append(new_policy())
    with pytest.raises(ValueError):
        project(value, new_policy("tenant-3"))
    policy = budget_policy()
    policy["revision"] = 2
    next(row for row in policy["dimensions"] if row["dimension"] == dimension)["tenant_limit"] += 1
    with pytest.raises(ValueError):
        project(value, policy)


@pytest.mark.parametrize("dimension", DIMENSIONS)
@pytest.mark.parametrize("state", ("settled", "held", "unknown"))
def test_each_liability_state_counts_at_exact_domain_boundary(dimension, state):
    value = snapshot()
    row = next(row for row in value["policies"][0]["dimensions"] if row["dimension"] == dimension)
    entry = obligation("charged", state=state, amount=0)
    entry["amounts"][dimension] = row["domain_allocations"]["application_db"]
    value["obligations"] = [entry]
    assert not project(value).changed
    extra = obligation("extra", state="unknown", amount=0)
    extra["amounts"][dimension] = 1
    value["obligations"].append(extra)
    with pytest.raises(ValueError):
        project(value)


@pytest.mark.parametrize("domain", DOMAINS)
def test_domain_reduction_requires_external_transfer_owner_even_with_zero_usage(domain):
    value = snapshot()
    policy = budget_policy()
    policy["revision"] = 2
    policy["dimensions"][0]["domain_allocations"][domain] -= 1
    with pytest.raises(ValueError):
        project(value, policy)


@pytest.mark.parametrize(
    "change", ("rename", "window", "deployment", "same_revision", "skip", "older", "new_revision")
)
def test_identity_and_revision_cannot_create_fresh_capacity(change):
    value = snapshot()
    policy = budget_policy()
    if change in {"rename", "window", "deployment"}:
        policy[
            {"rename": "policy_id", "window": "window_id", "deployment": "deployment_id"}[change]
        ] = "replacement"
        policy["revision"] = 2
    elif change == "same_revision":
        policy["dimensions"][0]["tenant_limit"] += 1
    elif change == "new_revision":
        policy = new_policy()
        policy["revision"] = 2
    else:
        policy["revision"] = {"skip": 3, "older": 0}[change]
    with pytest.raises(ValueError):
        project(value, policy)


@pytest.mark.parametrize(
    "change",
    (
        "duplicate_tenant",
        "duplicate_id",
        "cross_domain_id",
        "cross_tenant_id",
        "orphan",
        "window",
        "domain",
        "state",
        "missing_amount",
        "extra_amount",
        "unknown_field",
        "execution",
    ),
)
def test_ambiguous_or_incomplete_accounting_refuses(change):
    value = snapshot()
    value["obligations"] = [obligation("one", amount=1)]
    item = value["obligations"][0]
    if change == "duplicate_tenant":
        value["policies"].append(copy.deepcopy(value["policies"][0]))
    elif change in {"duplicate_id", "cross_domain_id", "cross_tenant_id"}:
        other = copy.deepcopy(item)
        if change == "cross_domain_id":
            other["domain"] = "knowledge_db"
        elif change == "cross_tenant_id":
            value["policies"].append(new_policy())
            other["tenant_id"] = "tenant-2"
        value["obligations"].append(other)
    elif change in {"orphan", "window", "domain", "state"}:
        item[
            {"orphan": "tenant_id", "window": "window_id", "domain": "domain", "state": "state"}[
                change
            ]
        ] = "absent"
    elif change == "missing_amount":
        del item["amounts"]["tokens"]
    elif change == "extra_amount":
        item["amounts"]["extra"] = 0
    elif change == "unknown_field":
        item["approved"] = True
    else:
        item["domain"] = "knowledge_db"
        item["amounts"]["execution_pods"] = 1
    with pytest.raises(ValueError):
        project(value)


@pytest.mark.parametrize(
    "field",
    ("revision", "global_limit", "amount", "policy_revision", "policy_limit", "policy_allocation"),
)
@pytest.mark.parametrize("invalid", (True, False, 1.0, -1, MAX + 1, "1", None))
def test_exact_integer_only_wire_values(field, invalid):
    value, policy = snapshot(), budget_policy()
    value["obligations"] = [obligation("one", amount=0)]
    if field == "revision":
        value["revision"] = invalid
    elif field == "global_limit":
        value["global_limits"]["tokens"] = invalid
    elif field == "amount":
        value["obligations"][0]["amounts"]["tokens"] = invalid
    elif field == "policy_revision":
        policy["revision"] = invalid
    elif field == "policy_limit":
        policy["dimensions"][0]["tenant_limit"] = invalid
    else:
        policy["dimensions"][0]["domain_allocations"]["application_db"] = invalid
    # Preserve integral float spelling; canonical serialization would erase it.
    raw_snapshot = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    raw_policy = json.dumps(policy, sort_keys=True, separators=(",", ":")).encode()
    with pytest.raises(ValueError):
        project_tenant_budget_revision(snapshot_bytes=raw_snapshot, policy_bytes=raw_policy)


def test_safe_integer_boundary_and_inert_replay_at_maximum_revision():
    value = snapshot()
    value["revision"] = MAX
    value["policies"][0]["revision"] = MAX
    value["global_limits"] = dict.fromkeys(DIMENSIONS, MAX)
    for row in value["policies"][0]["dimensions"]:
        row["tenant_limit"] = MAX
        row["domain_allocations"] = {"application_db": MAX, "knowledge_db": 0, "memory_db": 0}
    policy = value["policies"][0]
    assert not project(value, policy).changed
    with pytest.raises(ValueError):
        project(value, new_policy())


@pytest.mark.parametrize("field", ("snapshot", "policy"))
@pytest.mark.parametrize(
    "bad",
    (
        b"",
        b"[]",
        b"null",
        b'{"private-sentinel":',
        b"\xff",
        b'"\\ud800"',
        b"[" * 1100,
        b" " * (LIMIT + 1),
        bytearray(b"{}"),
        memoryview(b"{}"),
        "{}",
    ),
)
def test_bytes_and_json_bounds_are_closed_and_sanitized(field, bad):
    args = {
        "snapshot_bytes": canonical_json(snapshot()),
        "policy_bytes": canonical_json(budget_policy()),
    }
    args[field + "_bytes"] = bad
    with pytest.raises(ValueError, match="^budget_allocation_projection_rejected$") as error:
        project_tenant_budget_revision(**args)
    assert "private-sentinel" not in "".join(traceback.format_exception(error.value))


def test_noncanonical_and_duplicate_json_refuse():
    raw = canonical_json(snapshot())
    for changed in (raw + b"\n", raw.replace(b'"revision":1', b'"revision":1,"revision":1', 1)):
        with pytest.raises(ValueError):
            project_tenant_budget_revision(
                snapshot_bytes=changed, policy_bytes=canonical_json(budget_policy())
            )


@pytest.mark.parametrize("kind", ("empty", "long", "nul"))
@pytest.mark.parametrize(
    "location", ("deployment_id", "window_id", "tenant_id", "policy_id", "obligation_id")
)
def test_identifier_bounds(kind, location):
    value = snapshot()
    bad = {"empty": "", "long": "a" * 513, "nul": "private\x00sentinel"}[kind]
    if location == "obligation_id":
        value["obligations"] = [obligation(bad)]
    else:
        value["policies"][0][location] = bad
        if location in ("deployment_id", "window_id"):
            value[location] = bad
    with pytest.raises(ValueError):
        project(value)


def test_large_policy_count_and_count_limit():
    value = snapshot()
    value["policies"] = [new_policy(str(i)) for i in range(256)]
    value["global_limits"] = dict.fromkeys(DIMENSIONS, 25600)
    assert not project(value, value["policies"][0]).changed
    value["policies"].append(new_policy("extra"))
    with pytest.raises(ValueError):
        project(value, value["policies"][0])


def test_large_obligation_input_remains_reusable_after_projection():
    value = snapshot()
    value["obligations"] = [obligation(str(i), amount=0) for i in range(2500)]
    result = project(value, new_policy())
    assert len(result.snapshot_bytes) < LIMIT
    assert strict_json(result.snapshot_bytes)["obligations"] == value["obligations"]
    assert not project_tenant_budget_revision(
        snapshot_bytes=result.snapshot_bytes, policy_bytes=canonical_json(new_policy())
    ).changed


def test_projection_is_deterministic_and_obligation_order_does_not_change_conservation():
    value = snapshot()
    value["obligations"] = [obligation(str(i), amount=10) for i in range(6)]
    first = project(value, new_policy())
    assert first == project(value, new_policy())
    value["obligations"].reverse()
    assert (
        strict_json(project(value, new_policy()).snapshot_bytes)["obligations"]
        == value["obligations"]
    )
    value["obligations"].append(obligation("overflow", amount=1))
    with pytest.raises(ValueError):
        project(value, new_policy())


@pytest.mark.parametrize(
    "change", ("schema", "missing", "extra", "limits", "policies", "obligations", "revision")
)
def test_snapshot_envelope_refuses_incomplete_or_extra_state(change):
    value = snapshot()
    if change == "schema":
        value["schema"] = "unsupported"
    elif change == "missing":
        del value["obligations"]
    elif change == "extra":
        value["complete"] = True
    elif change == "limits":
        del value["global_limits"]["tokens"]
    elif change in {"policies", "obligations"}:
        value[change] = {}
    else:
        value["revision"] = 0
    with pytest.raises(ValueError):
        project(value)


def test_empty_supplied_snapshot_can_project_initial_policy_without_claiming_enrollment():
    value = snapshot()
    value["policies"] = []
    result = project(value)
    assert strict_json(result.snapshot_bytes)["policies"] == [budget_policy()]
    assert not result.qualified_for_runtime


def test_node_and_depth_limits_apply_before_shape_validation(monkeypatch):
    def unexpected_schema_construction():
        raise AssertionError("Structural rejection must precede schema construction")

    monkeypatch.setattr(budget_allocations, "ContractRegistry", unexpected_schema_construction)
    for raw in (
        b'{"x":[' + b"0," * 100000 + b"0]}",
        b'{"x":' + b"[" * 33 + b"0" + b"]" * 33 + b"}",
    ):
        assert len(raw) < LIMIT
        with pytest.raises(ValueError, match="^budget_allocation_projection_rejected$"):
            project_tenant_budget_revision(
                snapshot_bytes=raw, policy_bytes=canonical_json(budget_policy())
            )


def test_projected_output_cannot_exceed_next_input_byte_limit():
    value = snapshot()
    value["obligations"] = [obligation(str(i), amount=0) for i in range(2500)]
    # Fill only valid bounded identifiers, leaving less than a new policy requires.
    remaining = LIMIT - len(canonical_json(value)) - 200
    assert remaining > 0
    for item in value["obligations"]:
        amount = min(remaining, 512 - len(item["obligation_id"]))
        item["obligation_id"] += "x" * amount
        remaining -= amount
    assert remaining == 0 and len(canonical_json(value)) == LIMIT - 200
    assert not project(value).changed
    with pytest.raises(ValueError):
        project(value, new_policy())
