"""Independent synthetic policy/proof controls; no product compiler or runtime authority."""

import ast
import copy
import hashlib
import inspect
import json
from pathlib import Path

import pytest

from aep_design_validation.predicates import resource_validation as subject

PROJECT = Path(__file__).resolve().parents[4]
CONTRACTS = PROJECT / "docs/contracts"
FIXTURES = json.loads((CONTRACTS / "fixtures/resources.json").read_text())
DOMAIN = json.loads((CONTRACTS / "schemas/domain.schema.json").read_text())


@pytest.fixture
def policy():
    return copy.deepcopy(FIXTURES["policy"])


def declaration_digest(policy):
    """Only closed ASCII field names, safe integers and JSON strings occur here."""
    raw = json.dumps(
        policy["platform_qualification"], sort_keys=True, ensure_ascii=False, separators=(",", ":")
    ).encode()
    policy["platform_profile_digest"] = hashlib.sha256(raw).hexdigest()


def at(value, path):
    for key in path:
        value = value[key]
    return value


def test_actual_lane_and_no_product_compiler_dependency():
    path = (
        PROJECT
        / "tools/design-validation/src/aep_design_validation/predicates/resource_validation.py"
    )
    assert Path(subject.__file__).resolve() == path.resolve()
    tree = ast.parse(path.read_text())
    imports = [node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
    imports += [
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    ]
    assert not any(name.startswith(("ai_support", "aep_deployment")) for name in imports)
    assert list(inspect.signature(subject.validate_resources).parameters) == [
        "load",
        "domain",
        "check",
    ]


@pytest.mark.parametrize("case", FIXTURES["cases"], ids=lambda row: row["name"])
def test_original_and_current_resource_cases(case):
    state = copy.deepcopy(FIXTURES["base"])
    for mutation in case["mutations"]:
        at(state, mutation["path"][:-1])[mutation["path"][-1]] = copy.deepcopy(mutation["value"])
    before = copy.deepcopy(state)
    actual = subject.resource_errors(state, DOMAIN)
    assert actual == case["expected_codes"], actual
    assert state == before


@pytest.mark.parametrize("fixture", FIXTURES["schemas"], ids=lambda row: row["name"])
def test_current_resource_schema_controls(fixture):
    assert (
        subject._schema_valid(fixture["value"], fixture["definition"], DOMAIN) is fixture["valid"]
    )


def test_resource_family_runner_with_explicitly_isolated_domain_consumer():
    """Root separately composes the five historical DeploymentProfile fixtures."""
    failures = []

    def load(name):
        if name == "fixtures/domain.json":
            return {"fixtures": []}
        return json.loads((CONTRACTS / name).read_text())

    subject.validate_resources(
        load, DOMAIN, lambda valid, message: failures.append(message) if not valid else None
    )
    assert failures == [], failures


@pytest.mark.parametrize(
    "mutation", ["legacy", "qualification", "recovery", "extra", "missing-limit"]
)
def test_no_legacy_or_incomplete_policy(policy, mutation):
    if mutation == "legacy":
        policy["schema_version"] = 1
    elif mutation == "qualification":
        del policy["platform_qualification"]
    elif mutation == "recovery":
        del policy["workload_profiles"][0]["recovery"]
    elif mutation == "extra":
        policy["platform_qualification"]["platform_tuple"]["unregistered"] = True
    else:
        del policy["workload_profiles"][0]["limits"]["memory_bytes"]
    assert subject.policy_errors(policy, DOMAIN) == ["RESOURCE_POLICY_SCHEMA"]


@pytest.mark.parametrize(
    "path,value",
    [
        (("schema_version",), 2.0),
        (("memory_request_equals_limit",), 1),
        (("unknown_reservations_held",), 1),
        (("platform_qualification", "version"), True),
        (("platform_qualification", "version"), 1.0),
        (("workload_profiles", 0, "checkpoint_guard_bytes"), True),
        (("workload_profiles", 0, "checkpoint_guard_bytes"), 1.0),
        (("workload_profiles", 0, "checkpoint_guard_bytes"), 9007199254740992),
        (("policy_id",), "invalid\x00id"),
        (("policy_id",), "invalid\ud800id"),
    ],
)
def test_exact_wire_scalars(policy, path, value):
    at(policy, path[:-1])[path[-1]] = value
    assert subject.policy_errors(policy, DOMAIN) == ["RESOURCE_POLICY_SCHEMA"]


@pytest.mark.parametrize("field", ["memory_request_equals_limit", "unknown_reservations_held"])
def test_policy_schema_true_flags_require_actual_booleans(policy, field):
    policy[field] = 1
    assert not subject._schema_valid(policy, "ResourceManagementPolicy", DOMAIN)


@pytest.mark.parametrize(
    "collection,key,change",
    [
        ("metric_slots", "slot_id", "unit"),
        ("pressure_conditions", "condition_id", "semantics_sha256"),
        ("bound_methods", "method_id", "measurement_error"),
        ("evidence_refs", "evidence_id", "bytes"),
    ],
)
def test_semantic_declaration_ids_are_unique(policy, collection, key, change):
    rows = policy["platform_qualification"][collection]
    row = copy.deepcopy(rows[0])
    if change == "unit":
        row["scope"], row["coverage_role"] = "ancestor", "all_effective_ancestors"
    elif change == "semantics_sha256":
        row[change] = "e" * 64
    else:
        row[change] += 1
    assert row[key] == rows[0][key] and row != rows[0]
    rows.append(row)
    declaration_digest(policy)
    assert "RESOURCE_QUALIFICATION_ID" in subject.policy_errors(policy, DOMAIN)


@pytest.mark.parametrize("mutation", ["digest", "method", "evidence", "kind", "cpu-growth"])
def test_declaration_digest_and_method_references(policy, mutation):
    qualification = policy["platform_qualification"]
    if mutation == "digest":
        qualification["platform_tuple"]["kernel_release"] += "-changed"
        assert subject.policy_errors(policy, DOMAIN) == ["RESOURCE_PLATFORM_DIGEST"]
        return
    if mutation == "method":
        qualification["metric_slots"][0]["bound_method_id"] = "absent"
    elif mutation == "evidence":
        qualification["bound_methods"][0]["evidence_ids"] = ["absent"]
    elif mutation == "kind":
        qualification["pressure_conditions"][0]["bound_method_id"] = "fixture-extrema"
    else:
        method = qualification["bound_methods"][0]
        method.update(kind="qualified_growth_bound", maximum_change_per_second=0, maximum_burst=0)
    declaration_digest(policy)
    assert subject.policy_errors(policy, DOMAIN) == ["RESOURCE_QUALIFICATION_REFERENCE"]


@pytest.mark.parametrize(
    "mutation",
    [
        "missing-slot",
        "missing-condition",
        "extra-condition",
        "duplicate-rule",
        "duplicate-key",
        "wrong-scope",
    ],
)
def test_complete_exact_recovery_references(policy, mutation):
    recovery = policy["workload_profiles"][0]["recovery"]
    if mutation == "missing-slot":
        recovery["metric_rules"].pop()
    elif mutation == "missing-condition":
        recovery["required_pressure_conditions"] = []
    elif mutation == "extra-condition":
        recovery["required_pressure_conditions"].append("absent")
    elif mutation == "duplicate-rule":
        recovery["metric_rules"][1]["rule_id"] = recovery["metric_rules"][0]["rule_id"]
    elif mutation == "duplicate-key":
        row = copy.deepcopy(recovery["metric_rules"][0])
        row["rule_id"] = "second-rule"
        recovery["metric_rules"].append(row)
    else:
        recovery["metric_rules"][0]["scope"] = "ancestor"
    errors = subject.policy_errors(policy, DOMAIN)
    expected = (
        "RESOURCE_RECOVERY_COVERAGE"
        if mutation in {"missing-slot", "missing-condition", "extra-condition"}
        else "RESOURCE_RECOVERY_RULE"
    )
    assert errors == [expected]


@pytest.mark.parametrize(
    "slot,threshold",
    [
        ("memory-node", 8589934592),
        ("storage-container", 134217728),
        ("storage-volume", 134217728),
        ("inodes-container", 1024),
        ("pids-container", 16),
        ("cpu-container", 2000),
        ("latency-container", 500),
        ("storage-container", 4294967296),
        ("inodes-container", 20000),
        ("pids-container", 256),
    ],
)
def test_recovery_threshold_equalities_refuse(policy, slot, threshold):
    rule = next(
        row
        for row in policy["workload_profiles"][0]["recovery"]["metric_rules"]
        if row["signal_slot"] == slot
    )
    rule["threshold"] = threshold
    assert subject.policy_errors(policy, DOMAIN) == ["RESOURCE_RECOVERY_THRESHOLD"]


def test_registered_volume_capacity_is_not_inferred_from_container_limit(policy):
    rule = next(
        row
        for row in policy["workload_profiles"][0]["recovery"]["metric_rules"]
        if row["signal_slot"] == "storage-volume"
    )
    rule["threshold"] = 4294967297
    # Only signed reserve ordering is proven here. Registration must supply the
    # actual volume capacity/stronger qualified floor before this can be used.
    assert subject.policy_errors(policy, DOMAIN) == []


def test_zero_growth_keeps_explicit_guard_reserve(policy):
    profile = policy["workload_profiles"][0]
    profile.update(
        max_allocation_bytes_per_second=0,
        max_uninterruptible_allocation_bytes=0,
        checkpoint_guard_bytes=1,
        response_reserve_bytes=1,
    )
    assert subject.policy_errors(policy, DOMAIN) == []
    profile["checkpoint_guard_bytes"] = 2
    assert subject.policy_errors(policy, DOMAIN) == ["RESOURCE_RESPONSE_RESERVE"]


def test_unsafe_final_reserve_does_not_overflow(policy):
    profile = policy["workload_profiles"][0]
    profile["max_allocation_bytes_per_second"] = 9007199254740991
    assert "RESOURCE_RESPONSE_RESERVE" in subject.policy_errors(policy, DOMAIN)


@pytest.fixture
def batch():
    return copy.deepcopy(
        next(
            row["value"]
            for row in FIXTURES["schemas"]
            if row["name"] == "ResourceObservationBatch-with-proofs"
        )
    )


@pytest.mark.parametrize("proof", ["metric_coverage", "condition_coverage"])
@pytest.mark.parametrize(
    "mutation", ["omitted", "foreign", "duplicate", "zero-interval", "unknown-field"]
)
def test_original_batch_proof_identity_and_shape(batch, proof, mutation):
    if mutation == "omitted":
        del batch[proof]
    elif mutation == "foreign":
        batch[proof][0]["observation_id"] = "another-scope-observation"
    elif mutation == "duplicate":
        row = copy.deepcopy(batch[proof][0])
        row["evidence_sha256"] = "a" * 64
        batch[proof].append(row)
    elif mutation == "zero-interval":
        batch[proof][0]["source_end_ms"] = batch[proof][0]["source_start_ms"]
    else:
        batch[proof][0]["scope_uid"] = "body-selected-scope"
    expected = {
        "omitted": "RESOURCE_COVERAGE_SCHEMA",
        "unknown-field": "RESOURCE_COVERAGE_SCHEMA",
        "foreign": "RESOURCE_COVERAGE_IDENTITY",
        "duplicate": "RESOURCE_COVERAGE_IDENTITY",
        "zero-interval": "RESOURCE_COVERAGE_INTERVAL",
    }[mutation]
    assert subject.batch_errors(batch, DOMAIN) == [expected]


@pytest.mark.parametrize(
    "field,value",
    [("coverage_complete", False), ("initial_counter", None), ("terminal_counter", 1)],
)
def test_clear_history_requires_complete_unchanged_counters(batch, field, value):
    batch["condition_coverage"][0][field] = value
    assert subject.batch_errors(batch, DOMAIN) == ["RESOURCE_COVERAGE_COUNTER"]


def test_point_batch_is_only_ingestion_shape(batch):
    batch["metric_coverage"] = []
    batch["condition_coverage"] = []
    assert subject.batch_errors(batch, DOMAIN) == []
    assert "qualified_for_runtime" not in batch


def test_duplicate_observation_identity_cannot_select_another_scope(batch):
    row = copy.deepcopy(batch["observations"][0])
    row["scope_uid"] = "another-node"
    batch["observations"].append(row)
    assert subject.batch_errors(batch, DOMAIN) == ["RESOURCE_COVERAGE_IDENTITY"]


def metric_batch(batch, metric, scope):
    """Supply explicit intrinsic values, without a qualified method/capacity owner."""
    batch["condition_coverage"] = []
    observation = batch["observations"][0]
    observation.update(metric=metric, scope=scope)
    observation["unit"] = {
        "memory_bytes": "bytes",
        "storage_bytes": "bytes",
        "storage_inodes": "count",
        "pids": "count",
        "cpu_throttled_basis_points": "basis_points",
        "control_latency_ms": "milliseconds",
    }[metric]
    observation.update(usage=5, available=15, limit=20)
    usage = metric in {"cpu_throttled_basis_points", "control_latency_ms"} or (
        metric == "memory_bytes" and scope in {"container", "ancestor"}
    )
    bounded = metric in {"storage_bytes", "storage_inodes", "pids"} or (
        metric == "memory_bytes" and scope in {"container", "ancestor"}
    )
    proof = batch["metric_coverage"][0]
    proof.update(
        max_usage=10 if usage else None,
        min_available=None if usage else 10,
        effective_limit=20 if bounded else None,
        initial_value=None,
        terminal_value=None,
    )
    return batch


METRIC_SCOPES = [("memory_bytes", scope) for scope in ("container", "ancestor", "node")]
METRIC_SCOPES += [
    (metric, scope)
    for metric in (
        "storage_bytes",
        "storage_inodes",
        "pids",
        "cpu_throttled_basis_points",
        "control_latency_ms",
    )
    for scope in ("container", "ancestor", "node", "volume")
]


@pytest.mark.parametrize("metric,scope", METRIC_SCOPES)
def test_metric_proof_positive_shapes(batch, metric, scope):
    candidate = metric_batch(batch, metric, scope)
    before = copy.deepcopy(candidate)
    assert subject.batch_errors(candidate, DOMAIN) == []
    assert candidate == before


@pytest.mark.parametrize(
    "metric,scope,field,value",
    [
        ("memory_bytes", "container", "max_usage", None),
        ("memory_bytes", "ancestor", "min_available", 0),
        ("memory_bytes", "container", "effective_limit", None),
        ("memory_bytes", "ancestor", "max_usage", 21),
        ("memory_bytes", "node", "max_usage", 0),
        ("memory_bytes", "node", "effective_limit", 20),
        ("memory_bytes", "node", "min_available", None),
        ("storage_bytes", "container", "max_usage", 0),
        ("storage_bytes", "ancestor", "min_available", None),
        ("storage_bytes", "node", "effective_limit", None),
        ("storage_bytes", "volume", "min_available", 21),
        ("storage_inodes", "container", "max_usage", 0),
        ("storage_inodes", "ancestor", "min_available", None),
        ("storage_inodes", "node", "effective_limit", None),
        ("storage_inodes", "volume", "min_available", 21),
        ("pids", "container", "max_usage", 0),
        ("pids", "ancestor", "min_available", None),
        ("pids", "node", "effective_limit", None),
        ("pids", "volume", "min_available", 21),
        ("cpu_throttled_basis_points", "container", "max_usage", None),
        ("cpu_throttled_basis_points", "ancestor", "min_available", 0),
        ("cpu_throttled_basis_points", "node", "effective_limit", 20),
        ("cpu_throttled_basis_points", "volume", "max_usage", 10001),
        ("control_latency_ms", "container", "max_usage", None),
        ("control_latency_ms", "ancestor", "min_available", 0),
        ("control_latency_ms", "node", "effective_limit", 20),
        ("memory_bytes", "container", "initial_value", 21),
        ("storage_bytes", "volume", "terminal_value", 21),
        ("cpu_throttled_basis_points", "node", "initial_value", 10001),
        ("cpu_throttled_basis_points", "volume", "terminal_value", 10001),
    ],
)
def test_metric_proof_intrinsic_refusals(batch, metric, scope, field, value):
    candidate = metric_batch(batch, metric, scope)
    candidate["metric_coverage"][0][field] = value
    assert subject.batch_errors(candidate, DOMAIN) == ["RESOURCE_COVERAGE_VALUE"]


@pytest.mark.parametrize("metric,scope", METRIC_SCOPES)
def test_metric_proof_exact_intrinsic_boundaries(batch, metric, scope):
    candidate = metric_batch(batch, metric, scope)
    proof = candidate["metric_coverage"][0]
    maximum = proof["effective_limit"]
    if maximum is None:
        maximum = 10000 if metric == "cpu_throttled_basis_points" else 9007199254740991
    field = "max_usage" if proof["max_usage"] is not None else "min_available"
    proof[field] = maximum
    proof["initial_value"], proof["terminal_value"] = 0, maximum
    # Equality is structurally representable; this is not a recovery-safe claim.
    assert subject.batch_errors(candidate, DOMAIN) == []


def test_metric_proof_node_fixture_has_available_only_extrema(batch):
    assert batch["observations"][0]["scope"] == "node"
    assert batch["observations"][0]["metric"] == "memory_bytes"
    proof = batch["metric_coverage"][0]
    assert proof["max_usage"] is None and proof["effective_limit"] is None
    assert proof["min_available"] == 17179869184


def test_metric_proof_volume_memory_is_not_an_allowed_memory_scope(batch):
    candidate = metric_batch(batch, "memory_bytes", "volume")
    assert subject.batch_errors(candidate, DOMAIN) == ["RESOURCE_COVERAGE_VALUE"]
