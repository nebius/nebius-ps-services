"""Independent policy and accounting examples. No spending authority."""

import json

import pytest
from tests.fixtures.global_budget import global_budget_policy
from tests.unit.test_allocation_current_custody import authority
from tests.unit.test_application_funding import DIMENSIONS, allocation, command, purpose, sha, wire
from tests.unit.test_foundation_contract import budget_policy

from ai_support.deployment_control import application_funding_projection as projection


def inputs():
    tenant = budget_policy()
    tenant.update(
        tenant_id="tenant", policy_id="policy", deployment_id="deployment", window_id="window"
    )
    for i, row in enumerate(tenant["dimensions"]):
        if row["dimension"] in DIMENSIONS:
            row["domain_allocations"]["application_db"] = 51 + i
    global_policy = global_budget_policy(tenant)
    publisher = purpose(funding=False)
    global_policy["authority_id"] = publisher["authority_id"]
    publisher["global_policy_sha256"] = sha(wire(global_policy))
    funding = dict(purpose(), global_policy_sha256=sha(wire(global_policy)))
    joint = json.loads(authority())
    for key in (
        "identity",
        "authority_id",
        "window_id",
        "window_start",
        "window_end",
        "global_policy_sha256",
    ):
        joint[key] = publisher[key]
    joint["publisher_authority_sha256"] = sha(wire(publisher))
    expected = allocation()
    joint["domains"]["application_db"].update(expected["origin"])
    request = command()
    request["authority_sha256"] = sha(wire(publisher))
    request["subject"]["policy_sha256"] = sha(wire(tenant))
    expected.update(
        policy_sha256=sha(wire(tenant)),
        global_policy_sha256=sha(wire(global_policy)),
        publication_request_sha256=sha(wire(request)),
        publisher_authority_sha256=sha(wire(publisher)),
        funding_authority_sha256=sha(wire(funding)),
        joint_custody_authority_sha256=sha(wire(joint)),
        limits=dict(tokens=51, tool_calls=52, model_calls=53, cost_microunits=54),
    )
    snapshot = dict(
        schema="aep.budget-allocation-snapshot.v1",
        deployment_id="deployment",
        window_id="window",
        revision=1,
        global_limits=global_policy["global_limits"].copy(),
        policies=[],
        obligations=[],
    )
    return expected, dict(
        raw_snapshot=snapshot,
        raw_tenant=tenant,
        raw_global=global_policy,
        raw_joint=joint,
        raw_publish_command=request,
        raw_publisher_purpose=publisher,
        raw_funding_purpose=funding,
    )


def encoded(data):
    return {key: wire(value) for key, value in data.items()}


def test_original_is_derived_not_supplied():
    expected, data = inputs()
    assert projection._derive_original(**encoded(data)) == wire(expected)
    with pytest.raises(TypeError):
        projection._derive_original(**encoded(data), limits=expected["limits"])


@pytest.mark.parametrize("key", list(inputs()[1]))
def test_refuses_noncanonical_bytes(key):
    _, data = inputs()
    raw = encoded(data)
    raw[key] += b" "
    with pytest.raises(ValueError):
        projection._derive_original(**raw)


@pytest.mark.parametrize(
    "case",
    [
        "adopt",
        "window",
        "limit",
        "ceiling",
        "missing",
        "boolean",
        "authority",
        "origin",
        "fence",
        "revision",
        "unsigned",
        "overallocated",
        "policy",
        "tenant",
        "domain",
    ],
)
def test_inconsistent_evidence_and_existing_allocations(case):
    _, data = inputs()
    snapshot, tenant, global_policy, joint, request, _, funding = data.values()
    if case == "adopt":
        snapshot["policies"] = [tenant]
    if case == "window":
        snapshot["window_id"] = "next"
    if case == "limit":
        tenant["dimensions"][2]["domain_allocations"]["application_db"] += 1
    if case == "ceiling":
        snapshot["global_limits"]["execution_pods"] += 1
    if case == "missing":
        tenant["dimensions"].pop()
    if case == "boolean":
        tenant["dimensions"][0]["domain_allocations"]["application_db"] = True
    if case == "authority":
        joint["authority_id"] = "substituted"
    if case == "origin":
        joint["domains"]["application_db"]["binding_sha256"] = "9" * 64
    if case == "fence":
        request["expected_fence"] = 2
    if case == "revision":
        request["expected_revision"] = 1
    if case == "unsigned":
        global_policy["global_limits"]["model_calls"] -= 1
    if case == "overallocated":
        other = dict(tenant, tenant_id="other", policy_id="other")
        other["dimensions"] = [dict(row) for row in tenant["dimensions"]]
        other["dimensions"][-1]["tenant_limit"] = 950
        snapshot["policies"] = [other]
    if case == "policy":
        request["subject"]["policy_id"] = "other"
    if case == "tenant":
        request["subject"]["tenant_id"] = "other"
    if case == "domain":
        funding["window_id"] = "other"
    if case in {"boolean", "missing"}:
        request["subject"]["policy_sha256"] = sha(wire(tenant))
    with pytest.raises(ValueError):
        projection._derive_original(**encoded(data))
