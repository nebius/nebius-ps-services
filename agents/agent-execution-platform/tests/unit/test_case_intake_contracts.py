"""Private declaration parsing; no current registration or entitlement is fabricated."""

import copy
import hashlib
import json
from dataclasses import FrozenInstanceError, asdict, replace
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from ai_support.cases.contracts import (
    MAX_INTEGER,
    TASK_QUEUE,
    WORKFLOW_TYPE,
    CaseIntakeError,
    CaseWorkflowRegistration,
    case_deadlines,
    load_case_intake_settings,
    load_case_source_binding,
)
from ai_support.contracts import canonical_json, strict_json

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)


def digest(value):
    return hashlib.sha256(canonical_json(value)).hexdigest()


@pytest.fixture
def inputs():
    rows = json.loads(
        (Path(__file__).parents[2] / "docs/contracts/fixtures/domain.json").read_text()
    )["fixtures"]

    def example(name):
        return copy.deepcopy(next(row["value"] for row in rows if row["name"] == name + "-valid"))

    profile = example("DeploymentProfile")
    profile["spec"]["objectives"]["max_case_seconds"] = 3600
    policy = example("PolicyProfile")
    policy["max_case_seconds"] = 1800
    source_profile = example("SourceProfile")
    policy["allowed_source_profile_ids"] = [source_profile["source_profile_id"]]
    environment = profile["spec"]["configuration_repositories"][0]["environment_id"]
    registration = {
        "registration_id": "case-registration",
        "tenant_id": source_profile["tenant_id"],
        "application_project_id": source_profile["application_project_id"],
        "environment_id": environment,
        "deployment_id": profile["metadata"]["name"],
        "revision": 1,
        "configuration_digest": profile["spec"]["configuration_digest"],
        "release_manifest_digest": profile["spec"]["release_manifest_digest"],
        "policy_id": policy["policy_id"],
        "policy_digest": policy["digest"],
        "intake_audience_id": "application-audience",
        "temporal_namespace": "application-temporal",
        "worker_deployment_name": "support-workers",
        "worker_build_id": "approved-build-reference",
        "start_intent_ttl_seconds": 60,
        "max_pending_commands": 100,
        "max_pending_command_bytes": 65536,
        "reserved_control_commands": 2,
        "reserved_control_bytes": 1024,
    }
    binding = {
        "schema_version": 1,
        "source_binding_id": "source-binding",
        "tenant_id": registration["tenant_id"],
        "application_project_id": registration["application_project_id"],
        "revision": 1,
        "source_profile_id": source_profile["source_profile_id"],
        "source_profile_digest": digest(source_profile),
        "source_reference": {
            "issuer_id": "knowledge-owner",
            "domain": "knowledge",
            "tenant_id": registration["tenant_id"],
            "application_project_id": registration["application_project_id"],
            "object_id": "source-object",
            "revision_id": "exact-source-revision",
            "content_digest": "b" * 64,
            "authorization_dependency_id": "dependency",
            "authorization_epoch": 2,
            "recorded_from_seq": 1,
            "recovery_generation": "source-recovery",
        },
        "output_audience_id": "source-audience",
        "authorization_epoch": 3,
        "recovery_generation": "application-recovery",
        "revoked_at": None,
    }
    return {
        "raw": {"schema_version": 1, "registrations": [registration]},
        "profile": profile,
        "policy": policy,
        "source_profile": source_profile,
        "environment": environment,
        "binding": binding,
    }


def load(value):
    return load_case_intake_settings(value["raw"], value["profile"], value["environment"])


def source(value):
    registration = load(value).registrations[0]
    return load_case_source_binding(
        value["binding"], registration, value["source_profile"], value["policy"]
    )


def test_declarations_are_detached_without_authority(inputs):
    original = copy.deepcopy(inputs)
    settings = load(inputs)
    registration = settings.registrations[0]
    binding = source(inputs)
    assert inputs == original
    assert settings.deployment_id == inputs["profile"]["metadata"]["name"]
    assert settings.deployment_profile_digest == digest(inputs["profile"])
    assert registration.digest == digest(inputs["raw"]["registrations"][0])
    assert WORKFLOW_TYPE == "CaseWorkflow" and TASK_QUEUE == "support-control"
    for record in (settings, registration, binding):
        assert not hasattr(record, "authorized")
        assert not hasattr(record, "qualified_for_runtime")
        assert not hasattr(record, "active")
    inputs["raw"]["registrations"][0]["policy_id"] = "changed"
    inputs["profile"]["spec"]["objectives"]["max_case_seconds"] = 99
    inputs["binding"]["source_reference"]["object_id"] = "changed"
    detached = binding.source_reference
    detached["object_id"] = "changed-again"
    assert registration.policy_id == original["policy"]["policy_id"]
    assert settings.max_case_seconds == 3600
    assert binding.source_reference["object_id"] == "source-object"
    with pytest.raises(FrozenInstanceError):
        registration.revision = 2
    with pytest.raises(FrozenInstanceError):
        settings.registrations = ()
    with pytest.raises(FrozenInstanceError):
        binding.output_audience_id = "other"


def test_absence_is_not_an_empty_or_partial_configuration(inputs):
    assert load_case_intake_settings(None, None, None) is None
    for value in ({}, {"schema_version": 1}, {"schema_version": 1, "registrations": []}):
        with pytest.raises(CaseIntakeError):
            load_case_intake_settings(value, inputs["profile"], inputs["environment"])
    registration = load(inputs).registrations[0]
    assert load_case_source_binding(None, registration, None, inputs["policy"]) is None
    with pytest.raises(CaseIntakeError):
        load_case_source_binding(None, registration, inputs["source_profile"], inputs["policy"])


@pytest.mark.parametrize("value", [True, 1.0, "1", 0, 2, None])
def test_exact_settings_schema_version(inputs, value):
    inputs["raw"]["schema_version"] = value
    with pytest.raises(CaseIntakeError):
        load(inputs)


@pytest.mark.parametrize("field", list(asdict(CaseWorkflowRegistration(*([""] * 19)))))
def test_registration_requires_every_field(inputs, field):
    del inputs["raw"]["registrations"][0][field]
    with pytest.raises(CaseIntakeError):
        load(inputs)


@pytest.mark.parametrize(
    "field",
    ["workflow_type", "task_queue", "active", "authorized", "qualified_for_runtime", "token"],
)
def test_registration_rejects_extra_authority_or_destination_fields(inputs, field):
    inputs["raw"]["registrations"][0][field] = True
    with pytest.raises(CaseIntakeError):
        load(inputs)


@pytest.mark.parametrize(
    "field",
    [
        "revision",
        "start_intent_ttl_seconds",
        "max_pending_commands",
        "max_pending_command_bytes",
        "reserved_control_commands",
        "reserved_control_bytes",
    ],
)
@pytest.mark.parametrize("value", [True, 1.0, "1", 0, -1, MAX_INTEGER + 1])
def test_registration_exact_safe_positive_integers(inputs, field, value):
    inputs["raw"]["registrations"][0][field] = value
    with pytest.raises(CaseIntakeError):
        load(inputs)


@pytest.mark.parametrize(
    "field",
    [
        "registration_id",
        "tenant_id",
        "application_project_id",
        "environment_id",
        "deployment_id",
        "policy_id",
        "intake_audience_id",
        "temporal_namespace",
        "worker_deployment_name",
        "worker_build_id",
    ],
)
@pytest.mark.parametrize("value", ["", "x" * 513, "bad\x00identity", "bad\ud800", 1])
def test_registration_identity_validation(inputs, field, value):
    inputs["raw"]["registrations"][0][field] = value
    with pytest.raises(CaseIntakeError):
        load(inputs)


def test_identity_limits_count_unicode_scalars(inputs):
    inputs["raw"]["registrations"][0]["registration_id"] = "\U0001f680" * 512
    assert len(load(inputs).registrations[0].registration_id) == 512


@pytest.mark.parametrize(
    "field", ["configuration_digest", "release_manifest_digest", "policy_digest"]
)
@pytest.mark.parametrize("value", ["A" * 64, "a" * 63, "a" * 65, "z" * 64, None])
def test_digest_shape(inputs, field, value):
    inputs["raw"]["registrations"][0][field] = value
    with pytest.raises(CaseIntakeError):
        load(inputs)


@pytest.mark.parametrize(
    "control,total",
    [
        ("reserved_control_commands", "max_pending_commands"),
        ("reserved_control_bytes", "max_pending_command_bytes"),
    ],
)
@pytest.mark.parametrize("excess", [0, 1])
def test_controls_leave_noncontrol_capacity(inputs, control, total, excess):
    row = inputs["raw"]["registrations"][0]
    row[control] = row[total] + excess
    with pytest.raises(CaseIntakeError):
        load(inputs)


@pytest.mark.parametrize("case", ["duplicate_scope", "duplicate_id", "namespace", "over_limit"])
def test_registration_inventory_is_bounded_unambiguous(inputs, case):
    row = copy.deepcopy(inputs["raw"]["registrations"][0])
    if case != "duplicate_scope":
        row["application_project_id"] = "other-project"
    if case == "namespace":
        row["registration_id"] = "other-registration"
        row["temporal_namespace"] = "other-namespace"
    inputs["raw"]["registrations"].append(row)
    if case == "over_limit":
        inputs["raw"]["registrations"] *= 51
    with pytest.raises(CaseIntakeError):
        load(inputs)


def test_complete_100_registration_boundary(inputs):
    row = inputs["raw"]["registrations"][0]
    inputs["raw"]["registrations"] = [
        {**row, "registration_id": f"registration-{i}", "application_project_id": f"project-{i}"}
        for i in range(100)
    ]
    assert len(load(inputs).registrations) == 100


@pytest.mark.parametrize(
    "field", ["deployment_id", "environment_id", "configuration_digest", "release_manifest_digest"]
)
def test_selected_physical_profile_scope_and_content_joins(inputs, field):
    inputs["raw"]["registrations"][0][field] = "b" * 64 if field.endswith("digest") else "foreign"
    with pytest.raises(CaseIntakeError):
        load(inputs)


def test_release_identity_is_not_physical_deployment(inputs):
    row = inputs["raw"]["registrations"][0]
    row["deployment_id"] = row["release_manifest_digest"]
    with pytest.raises(CaseIntakeError):
        load(inputs)


@pytest.mark.parametrize(
    "case", ["unknown_environment", "duplicate_repository", "malformed_profile"]
)
def test_complete_profile_and_explicit_environment_required(inputs, case):
    if case == "unknown_environment":
        inputs["environment"] = "not-configured"
        inputs["raw"]["registrations"][0]["environment_id"] = "not-configured"
    elif case == "duplicate_repository":
        refs = inputs["profile"]["spec"]["configuration_repositories"]
        refs.append(copy.deepcopy(refs[0]))
    else:
        del inputs["profile"]["spec"]["capacity"]
    with pytest.raises(CaseIntakeError):
        load(inputs)


@pytest.mark.parametrize(
    "deployment,policy,ttl,hard,expected_generation,expected_start",
    [
        (3600, 1800, 60, None, 1800, 60),
        (900, 1800, 1800, None, 900, 900),
        (3600, 1800, 60, 30, 30, 30),
        (3600, 1800, 60, 7200, 1800, 60),
    ],
)
def test_deadlines_are_independent_absolute_and_clipped(
    inputs, deployment, policy, ttl, hard, expected_generation, expected_start
):
    inputs["profile"]["spec"]["objectives"]["max_case_seconds"] = deployment
    inputs["policy"]["max_case_seconds"] = policy
    inputs["raw"]["registrations"][0]["start_intent_ttl_seconds"] = ttl
    settings = load(inputs)
    kwargs = {"hard_deadline": NOW + timedelta(seconds=hard)} if hard else {}
    result = case_deadlines(settings, settings.registrations[0], inputs["policy"], NOW, **kwargs)
    assert result.generation_deadline == NOW + timedelta(seconds=expected_generation)
    assert result.start_expires_at == NOW + timedelta(seconds=expected_start)
    assert result == case_deadlines(
        settings, settings.registrations[0], inputs["policy"], NOW, **kwargs
    )


@pytest.mark.parametrize(
    "case",
    [
        "policy_id",
        "policy_digest",
        "float_policy",
        "float_deployment",
        "foreign_registration",
        "naive",
        "nonutc",
        "hard_expired",
        "hard_naive",
        "datetime_overflow",
        "ttl_overflow",
    ],
)
def test_deadline_invalid_scope_types_and_overflow(inputs, case):
    if case == "float_deployment":
        inputs["profile"]["spec"]["objectives"]["max_case_seconds"] = 3600.0
        with pytest.raises(CaseIntakeError):
            load(inputs)
        return
    if case == "ttl_overflow":
        inputs["raw"]["registrations"][0]["start_intent_ttl_seconds"] = MAX_INTEGER
        with pytest.raises(CaseIntakeError):
            load(inputs)
        return
    settings = load(inputs)
    registration = settings.registrations[0]
    now, kwargs = NOW, {}
    if case == "policy_id":
        inputs["policy"]["policy_id"] = "foreign"
    elif case == "policy_digest":
        inputs["policy"]["digest"] = "b" * 64
    elif case == "float_policy":
        inputs["policy"]["max_case_seconds"] = 1800.0
    elif case == "foreign_registration":
        registration = replace(registration, application_project_id="foreign")
    elif case == "naive":
        now = NOW.replace(tzinfo=None)
    elif case == "nonutc":
        now = NOW.astimezone(timezone(timedelta(hours=1)))
    elif case == "hard_expired":
        kwargs["hard_deadline"] = NOW
    elif case == "hard_naive":
        kwargs["hard_deadline"] = NOW.replace(tzinfo=None)
    elif case == "datetime_overflow":
        now = datetime.max.replace(tzinfo=UTC)
    with pytest.raises(CaseIntakeError):
        case_deadlines(settings, registration, inputs["policy"], now, **kwargs)


@pytest.mark.parametrize(
    "field",
    [
        "schema_version",
        "source_binding_id",
        "tenant_id",
        "application_project_id",
        "revision",
        "source_profile_id",
        "source_profile_digest",
        "source_reference",
        "output_audience_id",
        "authorization_epoch",
        "recovery_generation",
        "revoked_at",
    ],
)
def test_source_binding_requires_every_field(inputs, field):
    del inputs["binding"][field]
    with pytest.raises(CaseIntakeError):
        source(inputs)


@pytest.mark.parametrize(
    "case",
    [
        "extra",
        "float_revision",
        "bool_epoch",
        "float_reference_epoch",
        "float_reference_seq",
        "foreign_reference_tenant",
        "foreign_reference_project",
        "foreign_registration_project",
        "foreign_source_profile",
        "foreign_source_scope",
        "source_digest",
        "source_not_allowed",
        "bad_reference_digest",
        "reference_extra",
        "source_float_age",
        "binding_nul",
        "binding_surrogate",
    ],
)
def test_source_shape_and_selection_fail_closed(inputs, case):
    binding = inputs["binding"]
    reference = binding["source_reference"]
    if case == "extra":
        binding["authorized"] = True
    elif case == "float_revision":
        binding["revision"] = 1.0
    elif case == "bool_epoch":
        binding["authorization_epoch"] = True
    elif case == "float_reference_epoch":
        reference["authorization_epoch"] = 2.0
    elif case == "float_reference_seq":
        reference["recorded_from_seq"] = 1.0
    elif case == "foreign_reference_tenant":
        reference["tenant_id"] = "foreign"
    elif case == "foreign_reference_project":
        reference["application_project_id"] = "foreign"
    elif case == "foreign_registration_project":
        inputs["raw"]["registrations"][0]["application_project_id"] = "foreign"
    elif case == "foreign_source_profile":
        inputs["source_profile"]["source_profile_id"] = "foreign"
    elif case == "foreign_source_scope":
        inputs["source_profile"]["tenant_id"] = "foreign"
    elif case == "source_digest":
        binding["source_profile_digest"] = "b" * 64
    elif case == "source_not_allowed":
        inputs["policy"]["allowed_source_profile_ids"] = []
    elif case == "bad_reference_digest":
        reference["content_digest"] = "bad"
    elif case == "reference_extra":
        reference["grant"] = True
    elif case == "source_float_age":
        inputs["source_profile"]["max_acl_age_seconds"] = 1.0
        binding["source_profile_digest"] = digest(inputs["source_profile"])
    elif case == "binding_nul":
        binding["output_audience_id"] = "bad\x00audience"
    elif case == "binding_surrogate":
        binding["output_audience_id"] = "bad\udfff"
    with pytest.raises(CaseIntakeError):
        source(inputs)


@pytest.mark.parametrize(
    "value", ["2026-12-04T12:00:00Z", "2026-12-04T12:00:00.123456+00:00", None]
)
def test_revoked_record_is_retained_without_conferring_authority(inputs, value):
    inputs["binding"]["revoked_at"] = value
    assert source(inputs).revoked_at == value


@pytest.mark.parametrize(
    "value",
    [
        "2026-12-04T12:00:00",
        "2026-12-04T12:00:00-00:00",
        "2026-12-04T12:00:00+01:00",
        "2026-02-30T12:00:00Z",
        "20261204T120000Z",
        "2026-12-04T12:00:00.1234567Z",
        True,
    ],
)
def test_revocation_timestamp_requires_valid_utc(inputs, value):
    inputs["binding"]["revoked_at"] = value
    with pytest.raises(CaseIntakeError):
        source(inputs)


def test_serialized_input_uses_existing_strict_json_boundary(inputs):
    raw = canonical_json(inputs["raw"])
    assert load_case_intake_settings(
        strict_json(raw), inputs["profile"], inputs["environment"]
    ) == load(inputs)
    with pytest.raises(ValueError, match="Duplicate JSON member"):
        strict_json(b'{"schema_version":1,"schema_version":1,"registrations":[]}')


def test_bad_mapping_length_is_rejected_before_keys_are_visited():
    class UnexpectedKey:
        def __hash__(self):
            return 0

        def __eq__(self, other):
            raise AssertionError("key equality visited before length bound")

    with pytest.raises(CaseIntakeError):
        CaseWorkflowRegistration.from_mapping({UnexpectedKey(): "extra"})
