"""Diagnostic entitlement is independent of product telemetry access."""

import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from tests.unit.test_diagnostic_observation import binding
from tests.unit.test_diagnostic_observation import examples as examples

from ai_support.contracts import canonical_json
from ai_support.diagnostic_query import (
    DiagnosticGrant,
    QueryBounds,
    QueryContext,
    RegisteredQuery,
    _check_query,
)

NOW = datetime(2026, 10, 1, 10, 6, tzinfo=UTC)
ROOT = Path(__file__).parents[2]


@pytest.fixture(scope="module")
def diagnostic_profiles():
    fixtures = json.loads((ROOT / "docs/contracts/fixtures/domain.json").read_bytes())
    return {
        row["name"]: (row["expected_valid"], row["patches"][-1]["value"])
        for row in fixtures["observability_semantic_fixtures"]
        if row["name"].startswith("diagnostic-")
    }


def inputs(profile):
    raw = canonical_json(profile)
    context = QueryContext("tenant", "project", "reader", "task", "audience", 7, "generation")
    query = RegisteredQuery(
        "target-source",
        "target-metrics",
        "query_prometheus",
        "target-bound-v1",
        binding(),
        30,
        QueryBounds(100, 65536, 10485760, 100),
    )
    grant = DiagnosticGrant(
        context,
        query,
        hashlib.sha256(raw).hexdigest(),
        "diagnostic-scope",
        ("product-scope",),
        ("aep-metrics",),
        NOW - timedelta(seconds=5),
        NOW + timedelta(seconds=10),
        True,
    )
    return dict(
        profile_bytes=raw,
        context=context,
        query=query,
        grant=grant,
        started_at=NOW,
        now=NOW,
        in_flight=1,
    )


@pytest.fixture
def allowed(diagnostic_profiles):
    return inputs(diagnostic_profiles["diagnostic-policy-resolved"][1])


def check(values):
    result = _check_query(**values)
    assert result.qualified_for_runtime is False
    assert not hasattr(result, "query") and "reader" not in repr(result)
    return result.code


def delivery(allowed, examples, **changes):
    from ai_support.diagnostic_query import QueryUsage

    raw = canonical_json(examples["TelemetryObservation-measured-zero"]["value"])
    usage = QueryUsage(
        allowed["grant"],
        NOW,
        allowed["in_flight"],
        hashlib.sha256(raw).hexdigest(),
        100,
        len(raw),
        10485760,
        100,
    )
    return dict(
        profile_bytes=allowed["profile_bytes"],
        raw=raw,
        usage=replace(usage, **changes),
        observe=lambda: (NOW, allowed["grant"]),
    )


def inspect(inputs):
    from ai_support.diagnostic_query import _inspect_query_result

    return _inspect_query_result(**inputs)


def test_original_grant_types_are_checked_before_comparing_equal_looking_values(allowed, examples):
    inputs = delivery(allowed, examples, grant=replace(allowed["grant"], active=1))
    with pytest.raises(ValueError, match="^diagnostic_query_input$"):
        inspect(inputs)


def test_an_inactive_original_cannot_be_repaired_by_a_new_grant(allowed, examples):
    inputs = delivery(allowed, examples, grant=replace(allowed["grant"], active=False))
    assert inspect(inputs) is None


def test_observation_validated_against_actual_usage_and_current_grant(allowed, examples):
    inputs = delivery(allowed, examples)
    result = inspect(inputs)
    assert result.quality == "complete" and result.measured_zero
    assert result.qualified_for_runtime is False


@pytest.mark.parametrize(
    "changes",
    [
        {"series": 101},
        {"scanned_bytes": 10485761},
        {"cost_units": 101},
        {"result_bytes": 1},
        {"result_bytes": 65537},
        {"in_flight": 2},
    ],
)
def test_result_is_withheld_when_usage_does_not_fit(allowed, examples, changes):
    assert inspect(delivery(allowed, examples, **changes)) is None


@pytest.mark.parametrize(
    "changes",
    [{"series": True}, {"cost_units": -1}, {"scanned_bytes": None}, {"result_bytes": 0.0}],
)
def test_unmeasured_or_invalid_usage_is_not_a_zero(allowed, examples, changes):
    with pytest.raises(ValueError, match="^diagnostic_query_input$"):
        inspect(delivery(allowed, examples, **changes))


def test_observation_replacement_does_not_pass_a_valid_usage_record(allowed, examples):
    inputs = delivery(allowed, examples, observation_digest="f" * 64)
    with pytest.raises(ValueError, match="^diagnostic_observation_mismatch$"):
        inspect(inputs)


@pytest.mark.parametrize(
    "case", ["expired", "revoked", "clock_regressed", "grant_changed", "missing"]
)
def test_result_rechecks_after_reading_original_bytes(allowed, examples, case):
    inputs = delivery(allowed, examples)
    grant = allowed["grant"]
    changed = {
        "expired": (grant.expires_at, grant),
        "revoked": (NOW, replace(grant, active=False)),
        "clock_regressed": (NOW, grant),
        "grant_changed": (NOW, replace(grant, expires_at=grant.expires_at + timedelta(seconds=1))),
        "missing": None,
    }
    clock = iter(
        [
            (NOW + timedelta(microseconds=1) if case == "clock_regressed" else NOW, grant),
            changed[case],
        ]
    )
    assert inspect(inputs | {"observe": lambda: next(clock)}) is None
    assert list(clock) == []


def test_missing_or_wrong_current_grant_hides_inaccessible_record(allowed, examples):
    inputs = delivery(allowed, examples)
    inputs["raw"] = b"not a record"
    for current in (None, (NOW, replace(allowed["grant"], active=False))):
        assert inspect(inputs | {"observe": lambda current=current: current}) is None


def test_frozen_observability_policy_examples(diagnostic_profiles):
    assert len(diagnostic_profiles) == 6
    for name, (valid, profile) in diagnostic_profiles.items():
        assert (check(inputs(profile)) == "within_limits") is valid, name


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("tenant_id", "other"),
        ("application_project_id", "other"),
        ("principal_id", "other"),
        ("task_id", "other"),
        ("audience", "other"),
        ("authorization_epoch", 8),
        ("recovery_generation", "other"),
    ],
)
def test_current_principal_project_and_task_must_all_match(allowed, field, value):
    allowed["context"] = replace(allowed["context"], **{field: value})
    assert check(allowed) == "access_denied"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("active", False),
        ("issued_at", NOW + timedelta(seconds=1)),
        ("expires_at", NOW),
        ("issued_at", NOW - timedelta(seconds=60)),
        ("profile_digest", "f" * 64),
        ("diagnostic_scope", "product-scope"),
        ("product_uids", ("target-logs",)),
    ],
)
def test_expired_revoked_and_product_namespaces_are_rejected(allowed, field, value):
    allowed["grant"] = replace(allowed["grant"], **{field: value})
    assert check(allowed) != "within_limits"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("source_id", "unrelated"),
        ("datasource_uid", "target-traces"),
        ("tool", "query_loki_logs"),
        ("selector_policy_id", "wider"),
        ("step_seconds", 1),
    ],
)
def test_registered_template_cannot_be_changed_or_fall_back(allowed, field, value):
    allowed["query"] = replace(allowed["query"], **{field: value})
    assert check(allowed) == "query_changed"


def update(allowed, query):
    return allowed | {"query": query, "grant": replace(allowed["grant"], registered=query)}


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("source_id", "outside"),
        ("datasource_uid", "other"),
        ("tool", "query_sql"),
        ("tool", "query_loki_logs"),
        ("selector_policy_id", "unqualified"),
        ("step_seconds", 29),
    ],
)
def test_owner_cannot_expand_the_profile(allowed, field, value):
    assert check(update(allowed, replace(allowed["query"], **{field: value}))) != "within_limits"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("max_series", 101),
        ("max_result_bytes", 65537),
        ("max_scanned_bytes", 10485761),
        ("max_query_cost_units", 101),
    ],
)
def test_every_backend_bound_is_checked_against_policy(allowed, field, value):
    query = allowed["query"]
    changed = replace(query, bounds=replace(query.bounds, **{field: value}))
    assert check(update(allowed, changed)) == "limit"


def test_query_digest_cannot_change_inside_a_registered_template(allowed):
    altered = replace(binding(), query_digest="c" * 64)
    assert (
        check(allowed | {"query": replace(allowed["query"], observation=altered)})
        == "query_changed"
    )


def test_window_and_cumulative_timeout_and_concurrency_are_enforced(allowed):
    assert check(allowed | {"in_flight": 2}) == "limit"
    assert check(allowed | {"started_at": NOW - timedelta(seconds=20)}) != "within_limits"
    assert check(allowed | {"started_at": NOW + timedelta(seconds=1)}) != "within_limits"
    boundary = replace(binding(), end="2026-10-01T11:00:00Z")
    query = replace(allowed["query"], observation=boundary)
    assert check(update(allowed, query)) == "within_limits"
    longer = replace(query, observation=replace(boundary, end="2026-10-01T11:00:00.000000001Z"))
    assert check(update(allowed, longer)) == "limit"


@pytest.mark.parametrize(
    "change",
    [
        {"in_flight": True},
        {"in_flight": -1},
        {"now": NOW.replace(tzinfo=None)},
        {"profile_bytes": b"{}"},
    ],
)
def test_inexact_private_inputs_are_rejected(allowed, change):
    with pytest.raises(ValueError, match="^diagnostic_query_input$"):
        check(allowed | change)


def test_unregistered_telemetry_profiles_and_provider_backends_are_not_implicit(
    diagnostic_profiles,
):
    profile = diagnostic_profiles["diagnostic-policy-resolved"][1]
    policy = profile["telemetry_query_policy"]
    for fields in [{"query_profile_id": "other"}, {"backend_profile_ids": ["other"]}]:
        assert (
            check(inputs(profile | {"telemetry_query_policy": policy | fields})) == "profile_denied"
        )


def test_inexact_numeric_limits_are_invalid_even_if_the_schema_accepts_them(diagnostic_profiles):
    profile = diagnostic_profiles["diagnostic-policy-resolved"][1]
    policy = profile["telemetry_query_policy"] | {"max_scanned_bytes": 1e21}
    with pytest.raises(ValueError, match="^diagnostic_query_input$"):
        check(inputs(profile | {"telemetry_query_policy": policy}))


def test_invalid_identifiers_and_windows_are_fixed_errors(allowed):
    with pytest.raises(ValueError, match="^diagnostic_query_input$"):
        check(allowed | {"context": replace(allowed["context"], task_id="\ud800")})
    query = replace(allowed["query"], observation=replace(binding(), start="invalid"))
    with pytest.raises(ValueError, match="^diagnostic_query_input$"):
        check(update(allowed, query))
    query = replace(allowed["query"], observation=replace(binding(), configuration_digest=None))
    assert check(update(allowed, query)) == "within_limits"


def test_query_ceiling_uses_elapsed_time_since_original_start(allowed):
    original = NOW - timedelta(seconds=20)
    allowed.update(grant=replace(allowed["grant"], issued_at=original), started_at=original)
    assert check(allowed) == "limit"
    assert check(allowed | {"now": NOW - timedelta(microseconds=1)}) == "within_limits"
