"""Detached publication syntax controls; these records are not SQL authority."""

import copy
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime

import pytest

from ai_support.contracts import canonical_json
from ai_support.deployment_control.configuration_inputs import PUBLICATION_PROFILE
from ai_support.deployment_control.configuration_verification import _model_plan, _plan
from ai_support.deployment_control.publication_profile_records import (
    PublicationPlan,
    parse_plan,
    parse_selector,
    parse_template,
)


def template():
    return dict(
        schema_version=1,
        profile=PUBLICATION_PROFILE,
        expires_at="2030-01-01T00:01:00.000000Z",
        execution_cutoff="2030-01-01T00:00:50.000000Z",
        budget=dict(
            max_tokens=100,
            max_model_calls=3,
            max_cost_microunits=0,
            deadline="2030-01-01T00:00:55.000000Z",
        ),
    )


def document():
    return dict(
        **template(),
        operation_id="activation",
        tenant_id="tenant",
        application_project_id="project",
        configuration_id="model",
        configuration_revision=1,
        candidate_digest="1" * 64,
        context_sha256="2" * 64,
        template=dict(artifact_id="publication-template", sha256="3" * 64),
        original=dict(
            deployment_id="deployment",
            environment_id="environment",
            import_sha256="4" * 64,
            configuration_digest="5" * 64,
            profile_sha256="6" * 64,
            release_manifest_digest="7" * 64,
            desired_generation=2,
            review_evidence_id="review",
            review_policy_digest="8" * 64,
            policy_sha256="9" * 64,
            recovery_generation="recovery",
        ),
        whole_publication=dict(
            expected_active_digest=None,
            expected_active_generation=None,
            expected_active_publication_id=None,
            mapping_sha256="a" * 64,
            affected_scopes_sha256="b" * 64,
            mapping_count=2,
            affected_scope_count=1,
        ),
        gateway=dict(
            registration_id="gateway-registration",
            registration_revision=1,
            designation_revision=2,
            boot_epoch=3,
            boot_id="gateway-boot",
        ),
    )


def test_detached_plan_is_immutable_and_keeps_original_absolute_cutoff():
    raw = canonical_json(document())
    plan = PublicationPlan(raw)
    assert plan.record == _plan(raw) == document()
    changed = plan.record
    changed["whole_publication"]["expected_active_digest"] = "c" * 64
    assert plan.canonical_bytes == raw and plan.record == document()
    with pytest.raises(FrozenInstanceError):
        plan.canonical_bytes = canonical_json(changed)
    plan.check_time(datetime(2030, 1, 1, 0, 0, 49, tzinfo=UTC))
    with pytest.raises(ValueError):
        plan.check_time(datetime(2030, 1, 1, 0, 0, 50, tzinfo=UTC))
    with pytest.raises(ValueError):
        _model_plan(raw)


@pytest.mark.parametrize(
    "path", ((), ("template",), ("original",), ("whole_publication",), ("gateway",), ("budget",))
)
@pytest.mark.parametrize("fault", ("missing", "extra"))
def test_all_closed_levels_reject_unknown_and_missing_members(path, fault):
    value = document()
    target = value
    for key in path:
        target = target[key]
    if fault == "missing":
        target.pop(next(iter(target)))
    else:
        target["authority"] = True
    with pytest.raises(ValueError):
        parse_plan(canonical_json(value))


@pytest.mark.parametrize(
    "path",
    (
        ("configuration_revision",),
        ("original", "desired_generation"),
        ("whole_publication", "mapping_count"),
        ("gateway", "boot_epoch"),
        ("budget", "max_tokens"),
        ("budget", "max_model_calls"),
    ),
)
@pytest.mark.parametrize("bad", (True, False, 0, -1, "1", None, 2**53))
def test_integer_identity_and_range_cannot_be_coerced(path, bad):
    value = document()
    target = value
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = bad
    with pytest.raises(ValueError):
        parse_plan(canonical_json(value))


@pytest.mark.parametrize(
    "fault",
    (
        "profile",
        "case-sha",
        "scope-count",
        "mapping-count",
        "call-cap",
        "cutoff",
        "budget-window",
        "schema-bool",
        "float",
        "extra-byte",
        "duplicate",
        "size",
    ),
)
def test_semantic_aliases_and_encoding_refuse(fault):
    value = document()
    if fault == "profile":
        value["profile"] = "project-model-anonymous-synthetic-responses-v1"
    elif fault == "case-sha":
        value["candidate_digest"] = "A" * 64
    elif fault == "scope-count":
        value["whole_publication"]["affected_scope_count"] = 3
    elif fault == "mapping-count":
        value["whole_publication"]["mapping_count"] = 257
    elif fault == "call-cap":
        value["budget"]["max_model_calls"] = 10001
    elif fault == "cutoff":
        value["execution_cutoff"] = "2030-01-01T00:00:56.000000Z"
    elif fault == "budget-window":
        value["budget"]["deadline"] = "2030-01-01T00:01:01.000000Z"
    elif fault == "schema-bool":
        value["schema_version"] = True
    raw = canonical_json(value)
    if fault == "float":
        raw = raw.replace(b'"configuration_revision":1', b'"configuration_revision":1.0')
    elif fault == "extra-byte":
        raw += b" "
    elif fault == "duplicate":
        raw = raw.replace(b'"schema_version":1', b'"schema_version":1,"schema_version":1')
    elif fault == "size":
        raw += b" " * 65536
    with pytest.raises(ValueError):
        parse_plan(raw)


def test_template_has_no_provider_effect_or_success_members():
    value = template()
    assert parse_template(canonical_json(value)) == value
    for key in ("endpoint", "request", "qualified", "completed", "callback"):
        changed = copy.deepcopy(value)
        changed[key] = "foreign"
        with pytest.raises(ValueError):
            parse_template(canonical_json(changed))


@pytest.mark.parametrize(
    "missing",
    (
        None,
        "expected_active_digest",
        "expected_active_generation",
        "expected_active_publication_id",
    ),
)
def test_predecessor_is_exact_all_null_or_complete_original(missing):
    value = document()
    value["whole_publication"].update(
        expected_active_digest="e" * 64,
        expected_active_generation=1,
        expected_active_publication_id="previous-publication",
    )
    if missing is None:
        assert PublicationPlan(canonical_json(value)).record == value
    else:
        value["whole_publication"][missing] = None
        with pytest.raises(ValueError):
            PublicationPlan(canonical_json(value))


@pytest.mark.parametrize("bad", (True, False, 0, -1, 1.0, "1", 2**53))
def test_predecessor_generation_rejects_noncanonical_identity(bad):
    value = document()
    value["whole_publication"].update(
        expected_active_digest="e" * 64,
        expected_active_generation=bad,
        expected_active_publication_id="previous-publication",
    )
    with pytest.raises(ValueError):
        raw = canonical_json(value)
        if type(bad) is float:
            raw = raw.replace(
                b'"expected_active_generation":1', b'"expected_active_generation":1.0'
            )
        PublicationPlan(raw)


@pytest.mark.parametrize("fault", ("kind", "plan", "owner", "scope", "missing", "duplicate"))
def test_private_selector_accepts_only_three_identities(fault):
    selector = dict(tenant_id="tenant", application_project_id="project", operation_id="activation")
    assert parse_selector(canonical_json(selector)) == selector
    if fault == "missing":
        selector.pop("operation_id")
    elif fault != "duplicate":
        selector[fault] = "foreign"
    raw = canonical_json(selector)
    if fault == "duplicate":
        raw = raw.replace(b'"tenant_id":"tenant"', b'"tenant_id":"tenant","tenant_id":"tenant"')
    with pytest.raises(ValueError):
        parse_selector(raw)
