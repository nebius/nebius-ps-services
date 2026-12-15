"""Additional absence, scalar-type, replay and verification boundary checks."""

from copy import deepcopy

import pytest

from ai_support.configuration_admission import admit_activation, admit_import


def import_inputs():
    desired = {
        "repository_binding_id": "repository-test",
        "environment_id": "environment-test",
        "commit_sha": "a" * 64,
        "configuration_digest": "b" * 64,
        "generation": 1,
        "review_evidence_id": "review-test",
    }
    review = {key: value for key, value in desired.items() if key != "generation"} | {
        "candidate_digest": "c" * 64,
        "review_policy_digest": "d" * 64,
        "evidence_artifact_id": "review-artifact-test",
        "verified_at": "2030-01-01T00:00:00Z",
        "source": "direct_git",
        "review_status": "approved",
        "review_scope": {
            "kind": "deployment",
            "deployment_id": "deployment-test",
            "environment_id": "environment-test",
        },
    }
    observation = {
        "authorized": True,
        "repository_binding_id": desired["repository_binding_id"],
        "environment_id": desired["environment_id"],
        "deployment_id": "deployment-test",
        "protected_head": desired["commit_sha"],
        "configuration_digest": desired["configuration_digest"],
        "candidate_digest": review["candidate_digest"],
        "review_policy_digest": review["review_policy_digest"],
        "release_verified": True,
        "configuration_verified": True,
        "dependency_closure_verified": True,
        "lock_held": True,
        "current_desired": None,
        "expected_prior_generation": None,
        "ancestry_verified": False,
        "review_scope": deepcopy(review["review_scope"]),
    }
    return desired, review, observation


def activation_inputs():
    desired, review, observation = import_inputs()
    activation = {
        "release_manifest_digest": "f" * 64,
        "configuration_digest": desired["configuration_digest"],
        "expected_active_digest": None,
        "deployment_lock_id": "lock-test",
        "recovery_generation": "recovery-test",
        "desired_revision": desired,
        "verification_id": "verification-test",
    }
    binding = {
        key: activation[key]
        for key in (
            "release_manifest_digest",
            "configuration_digest",
            "deployment_lock_id",
            "recovery_generation",
            "verification_id",
        )
    } | {
        "deployment_id": observation["deployment_id"],
        "environment_id": desired["environment_id"],
        "desired_generation": desired["generation"],
        "fixture_manifest_id": "fixtures-test",
    }
    grant = binding | {
        "allowed_tenant_ids": ["tenant-test", "tenant-unused"],
        "allowed_target_scope_ids": ["target-test", "target-unused"],
        "budget": {
            "reservation_id": "reservation-test",
            "root_ledger_id": "ledger-test",
            "max_tokens": 100,
            "max_tool_calls": 2,
            "max_cost_microunits": 0,
            "currency": "USD",
            "deadline": "2030-01-01T01:00:00Z",
            "max_children": 0,
            "max_parallel_children": 0,
            "max_model_steps": 1,
            "max_model_calls": 100,
        },
        "expires_at": "2030-01-01T01:00:00Z",
        "authority_scope": "staged_verification",
        "ordinary_intake": False,
    }
    evidence = binding | {
        "status": "succeeded",
        "independent_evidence_artifact_id": "independent-test",
        "cleanup_status": "quiescent",
        "completed_at": "2030-01-01T00:05:00Z",
        "tenant_ids": ["tenant-test"],
        "target_scope_ids": ["target-test"],
    }
    observation.update(
        current_desired=deepcopy(desired),
        current_active_digest=None,
        deployment_lock_id=activation["deployment_lock_id"],
        recovery_generation=activation["recovery_generation"],
        now="2030-01-01T00:10:00Z",
        existing_activation=None,
    )
    return activation, review, grant, evidence, observation


def unchanged(function, args):
    before = deepcopy(args)
    try:
        return function(*args)
    finally:
        assert args == before


@pytest.mark.parametrize("value", [True, False, 1.0, "1", -1, 0])
def test_update_prior_generation_never_coerces(value):
    desired, review, observation = import_inputs()
    observation.update(
        current_desired=deepcopy(desired), expected_prior_generation=value, ancestry_verified=True
    )
    desired["generation"] = 2
    with pytest.raises(ValueError):
        unchanged(admit_import, (desired, review, observation))


@pytest.mark.parametrize("field", ["repository_binding_id", "environment_id"])
def test_prior_generation_from_another_binding_is_not_a_cas_target(field):
    desired, review, observation = import_inputs()
    observation.update(
        current_desired=deepcopy(desired), expected_prior_generation=1, ancestry_verified=True
    )
    observation["current_desired"][field] = "foreign-binding"
    desired["generation"] = 2
    with pytest.raises(ValueError):
        unchanged(admit_import, (desired, review, observation))


@pytest.mark.parametrize(
    "field",
    [
        "authorized",
        "lock_held",
        "release_verified",
        "configuration_verified",
        "dependency_closure_verified",
        "ancestry_verified",
    ],
)
@pytest.mark.parametrize("value", [0, 1, "true", None])
def test_every_authoritative_flag_rejects_non_boolean_values(field, value):
    desired, review, observation = import_inputs()
    observation[field] = value
    with pytest.raises(ValueError):
        unchanged(admit_import, (desired, review, observation))


def test_deployment_scope_matches_the_observed_deployment():
    args = import_inputs()
    args[2]["deployment_id"] = "other-deployment"
    with pytest.raises(ValueError):
        unchanged(admit_import, args)


@pytest.mark.parametrize("index", [2, 3])
@pytest.mark.parametrize("value", [True, 1.0])
def test_verification_generation_is_an_exact_integer(index, value):
    args = activation_inputs()
    args[index]["desired_generation"] = value
    with pytest.raises(ValueError):
        unchanged(admit_activation, args)


@pytest.mark.parametrize(
    "field",
    [
        "max_tokens",
        "max_tool_calls",
        "max_model_calls",
        "max_cost_microunits",
        "max_children",
        "max_parallel_children",
        "max_model_steps",
    ],
)
@pytest.mark.parametrize("value", [True, 1.0])
def test_verification_budget_never_coerces_integer_dimensions(field, value):
    args = activation_inputs()
    args[2]["budget"][field] = value
    with pytest.raises(ValueError):
        unchanged(admit_activation, args)


def test_observed_verification_scope_can_be_a_strict_subset():
    args = activation_inputs()
    assert unchanged(admit_activation, args)["decision"] == "activate"


def test_timestamp_offsets_compare_instants():
    args = activation_inputs()
    args[3]["completed_at"] = "2029-12-31T16:05:00-08:00"
    assert unchanged(admit_activation, args)["decision"] == "activate"


@pytest.mark.parametrize("update", [False, True])
@pytest.mark.parametrize(
    "value",
    [
        "not-a-date",
        "2030-01-01",
        "2030-01-01T00:00:00",
        "2030-01-01 00:00:00Z",
        "20300101T000000Z",
        "2030-02-29T00:00:00Z",
        "2030-04-31T00:00:00Z",
        "2030-01-01T24:00:00Z",
        "2030-01-01T00:00:00+24:00",
        "2030-01-01T00:00:00+00:60",
        "2030-01-01T00:00:00-00:60",
        "2030-01-01T00:00:00+0000",
        "2030-01-01T00:00:00+00:00:30",
        "2030-01-01T00:00:00,5Z",
        "2030-01-01T00:00:00Z\n",
    ],
)
def test_initial_and_cas_import_require_a_real_offset_review_timestamp(update, value):
    args = import_inputs()
    if update:
        args[2].update(
            current_desired=deepcopy(args[0]),
            expected_prior_generation=1,
            ancestry_verified=True,
        )
        args[0]["generation"] = 2
    args[1]["verified_at"] = value
    with pytest.raises(ValueError):
        unchanged(admit_import, args)


@pytest.mark.parametrize(
    "value",
    [
        "2028-02-29T00:00:00Z",
        "2030-01-01t00:00:00z",
        "2030-01-01T00:00:00.123456+05:30",
        "2030-01-01T00:00:00-08:00",
    ],
)
def test_import_preserves_valid_offset_and_calendar_representations(value):
    args = import_inputs()
    args[1]["verified_at"] = value
    assert unchanged(admit_import, args) == args[0]


@pytest.mark.parametrize(
    "index,path",
    [
        (1, ("verified_at",)),
        (2, ("expires_at",)),
        (2, ("budget", "deadline")),
        (3, ("completed_at",)),
        (4, ("now",)),
    ],
)
@pytest.mark.parametrize(
    "value",
    [
        "2030-01-01T00:10:00",
        "2030-02-30T00:10:00Z",
        "2030-01-01T00:10:00+00:60",
        "2030-01-01T00:10:00+24:00",
        "2030-01-01T00:10:00+00:00:30",
    ],
)
def test_fresh_activation_rejects_malformed_timestamps_at_each_boundary(index, path, value):
    args = activation_inputs()
    record = args[index]
    for key in path[:-1]:
        record = record[key]
    record[path[-1]] = value
    with pytest.raises(ValueError):
        unchanged(admit_activation, args)


def test_fresh_activation_compares_positive_offset_instants():
    args = activation_inputs()
    args[1]["verified_at"] = "2030-01-01T05:30:00+05:30"
    args[2]["expires_at"] = "2030-01-01T06:30:00+05:30"
    args[2]["budget"]["deadline"] = "2030-01-01T06:30:00+05:30"
    args[3]["completed_at"] = "2030-01-01T05:35:00.123456+05:30"
    assert unchanged(admit_activation, args)["decision"] == "activate"


@pytest.mark.parametrize("value", ["2030-01-01T00:04:59Z", "2030-01-01T00:10:00", None])
def test_invalid_or_pre_completion_current_time_denies(value):
    args = activation_inputs()
    args[4]["now"] = value
    with pytest.raises(ValueError):
        unchanged(admit_activation, args)


def test_verification_cannot_complete_after_its_budget_deadline():
    args = activation_inputs()
    args[2]["budget"]["deadline"] = "2030-01-01T00:04:00Z"
    with pytest.raises(ValueError):
        unchanged(admit_activation, args)


@pytest.mark.parametrize(
    "now", ["2030-01-01T00:10:00Z", "2030-01-01T01:00:00Z", "2031-01-01T00:00:00Z"]
)
def test_returned_revision_and_replay_receipt_do_not_alias_inputs(now):
    inputs = import_inputs()
    admitted = unchanged(admit_import, inputs)
    admitted["generation"] = 10
    assert inputs[0]["generation"] == 1
    args = activation_inputs()
    args[4].update(
        current_active_digest=args[0]["configuration_digest"],
        existing_activation={"activation": deepcopy(args[0]), "receipt": {"id": "original"}},
        now=now,
    )
    result = unchanged(admit_activation, args)
    assert result == {"decision": "replay", "receipt": {"id": "original"}}
    result["receipt"]["id"] = "changed"
    assert args[4]["existing_activation"]["receipt"]["id"] == "original"


@pytest.mark.parametrize("field", ["repository_binding_id", "environment_id"])
@pytest.mark.parametrize("now", ["2030-01-01T00:10:00Z", "2031-01-01T00:00:00Z"])
def test_activation_replay_rejects_another_repository_or_environment(field, now):
    args = activation_inputs()
    args[4].update(
        current_active_digest=args[0]["configuration_digest"],
        existing_activation={"activation": deepcopy(args[0]), "receipt": {"id": "original"}},
        now=now,
    )
    args[4][field] = "foreign-binding"
    with pytest.raises(ValueError, match="another repository or environment"):
        unchanged(admit_activation, args)


@pytest.mark.parametrize("field", ["repository_binding_id", "environment_id"])
def test_activation_replay_checks_current_authorization_before_scope(field):
    args = activation_inputs()
    args[4].update(
        current_active_digest=args[0]["configuration_digest"],
        existing_activation={"activation": deepcopy(args[0]), "receipt": {"id": "original"}},
        authorized=False,
        now="2031-01-01T00:00:00Z",
    )
    args[4][field] = "foreign-binding"
    with pytest.raises(ValueError, match="Current authorization is required"):
        unchanged(admit_activation, args)


def test_predicate_calls_do_not_read_schema_files(monkeypatch):
    def unexpected_read(*args, **kwargs):
        raise AssertionError("Predicate performed filesystem I/O")

    monkeypatch.setattr("pathlib.Path.read_text", unexpected_read)
    assert unchanged(admit_import, import_inputs())["generation"] == 1
    assert unchanged(admit_activation, activation_inputs())["decision"] == "activate"
