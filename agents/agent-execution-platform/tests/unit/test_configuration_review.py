"""Private policy/intent observations never constitute review authority."""

import copy
import dataclasses
import json
from pathlib import Path

import pytest

from ai_support import configuration_review as owner
from ai_support.contracts import canonical_json


def inputs(provider="gitlab", *, endpoint=None, tls_digest="a" * 64):
    reader = {
        "namespace_ref": "review",
        "secret_name": "reader",
        "key": "token",
        "consumer_id": "review-reader",
    }
    publisher = {**reader, "secret_name": "publisher", "consumer_id": "publisher"}
    scope = {
        "kind": "deployment",
        "deployment_id": "test-deployment",
        "environment_id": "production",
    }
    policy = {
        "format_version": 1,
        "review_policy_id": "required-users",
        "provider": provider,
        "repository_binding_id": "private-config",
        "service_binding_id": "git-service",
        "repository_id": "42",
        "environment_id": "production",
        "target_branch": "main",
        "review_scope": scope,
        "rules": [
            {
                "rule_id": "71" if provider == "gitlab" else "classic",
                "user_ids": ["20", "10"],
                "required_approvals": 1,
            }
        ],
        "allow_author_approval": False,
        "allow_committer_approval": provider == "github",
    }
    binding = {
        "binding_id": "private-config",
        "environment_id": "production",
        "provider": provider,
        "service_binding_id": "git-service",
        "repository_id": "42",
        "target_branch": "main",
        "allowed_config_paths": ["environment/production"],
        "publisher_secret_ref": publisher,
        "review_policy_id": "required-users",
        "max_operation_seconds": 30,
    }
    service = {
        "binding_id": "git-service",
        "kind": provider,
        "endpoint": endpoint
        or (
            "https://git.example.invalid/api/v4"
            if provider == "gitlab"
            else "https://git.example.invalid"
        ),
        "secret_refs": [reader],
        "scope_profile_id": "repository-read",
        "capability_profile_id": "review-read",
        "residency": "test",
    }
    return {
        "raw_policy": canonical_json(policy),
        "raw_repository_binding": canonical_json(binding),
        "raw_service_binding": canonical_json(service),
        "raw_reader_secret_ref": canonical_json(reader),
        "raw_expected_review_scope": canonical_json(scope),
        "expected_repository_binding_id": "private-config",
        "expected_environment_id": "production",
        "expected_deployment_id": "test-deployment",
        "expected_tls_ca_sha256": tls_digest,
    }


def change(arguments, key, edit):
    value = json.loads(arguments[key])
    edit(value)
    # Preserve fractional tokens in negative cases; RFC8785 normalizes 1.0 to 1.
    arguments[key] = json.dumps(value, ensure_ascii=False).encode()


def snapshot(provider="gitlab"):
    anchor = {
        "repository_id": "42",
        "request_id": "3",
        "source_repository_id": "42",
        "target_repository_id": "42",
        "target_branch": "main",
        "state": "opened" if provider == "gitlab" else "open",
        "draft": False,
        "author_id": "99",
        "target_base_commit_sha": "1" * 40,
        "review_base_commit_sha": "2" * 40,
        "review_head_commit_sha": "3" * 40,
        "merged_commit_sha": None,
        "merged": False,
        "merge_status": "can_be_merged" if provider == "gitlab" else "clean",
        "detailed_merge_status": "mergeable" if provider == "gitlab" else None,
    }
    if provider == "gitlab":
        protections = [
            {
                "id": "8",
                "name": "main",
                "inherited": False,
                "allow_force_push": False,
                "code_owner_approval_required": False,
                "push_access_levels": [{"id": "80", "access_level": 0}],
                "merge_access_levels": [{"id": "81", "access_level": 40}],
                "unprotect_access_levels": [{"id": "82", "access_level": 40}],
            }
        ]
        rules = [
            {
                "id": "71",
                "rule_type": "regular",
                "users": ["10", "20"],
                "approvals_required": 1,
                "applies_to_all_protected_branches": False,
                "protected_branch_ids": ["8"],
            }
        ]
        settings = {
            name: {"value": False, "locked": False, "inherited_from": None}
            for name in owner.SETTINGS
        }
        review = {
            "approval_rules_overwritten": False,
            "project_eligible_approvers": [{"id": "71", "eligible_approvers": ["10", "20"]}],
            "rules": [
                {
                    "id": "71",
                    "rule_type": "regular",
                    "users": ["10", "20"],
                    "eligible_approvers": ["10", "20"],
                    "approvals_required": 1,
                    "approved": True,
                    "approved_by": ["10"],
                    "overridden": False,
                    "source_rule": None,
                }
            ],
        }
        effective = {"protections": protections, "rules": rules, "settings": settings}
    else:
        actors = {"users": [], "teams": [], "apps": []}
        effective = {
            "active_rules": [],
            "protection": {
                "enforce_admins": True,
                "allow_force_pushes": False,
                "allow_deletions": False,
                "required_pull_request_reviews": {
                    "dismiss_stale_reviews": True,
                    "require_code_owner_reviews": False,
                    "required_approving_review_count": 1,
                    "require_last_push_approval": True,
                    "bypass_pull_request_allowances": copy.deepcopy(actors),
                    "dismissal_restrictions": copy.deepcopy(actors),
                },
                "restrictions": None,
                "other_rules": {
                    "required_status_checks": None,
                    "required_linear_history": False,
                    "required_conversation_resolution": False,
                    "lock_branch": False,
                    "allow_fork_syncing": False,
                },
            },
        }
        review = [
            {
                "id": "111",
                "user_id": "10",
                "state": "APPROVED",
                "submitted_at": "2026-12-04T00:00:00Z",
                "commit_id": "3" * 40,
            }
        ]
    return {"anchor": anchor, "effective_policy": effective, "review_state": review}


def observation(arguments, *, value=None):
    checked = owner._inputs(**arguments)
    value = value or snapshot(checked.policy["provider"])
    return {
        "format_version": 1,
        "provider_profile": owner.PROFILES[checked.policy["provider"]],
        "input_sha256": checked.input_sha256,
        "reader_secret_ref": checked.reader_secret_ref,
        "tls_ca_sha256": arguments["expected_tls_ca_sha256"],
        "started_at": "2026-12-04T00:00:00Z",
        "completed_at": "2026-12-04T00:00:01Z",
        "snapshots": [copy.deepcopy(value), copy.deepcopy(value)],
        "response_sha256": ["b" * 64],
    }


def resolve(arguments, observed=None):
    return owner.resolve_configuration_review_policy(
        **arguments, raw_observation=canonical_json(observed or observation(arguments))
    )


@pytest.mark.parametrize("field,value", [("provider", {}), ("review_scope", {"kind": []})])
def test_malformed_policy_discriminators_have_static_errors(field, value):
    args = inputs()
    raw = observation(args)
    change(args, "raw_policy", lambda policy: policy.update({field: value}))
    with pytest.raises(owner.ReviewError):
        resolve(args, raw)


def test_semantic_identity_set_order_does_not_change_observation_or_policy():
    args = inputs()
    original = observation(args)
    reordered = copy.deepcopy(original)
    for row in reordered["snapshots"]:
        row["effective_policy"]["rules"][0]["users"].reverse()
        row["review_state"]["rules"][0]["users"].reverse()
        row["review_state"]["rules"][0]["eligible_approvers"].reverse()
    first, second = resolve(args, original), resolve(args, reordered)
    assert first.policy_bytes == second.policy_bytes
    assert first.observation_bytes == second.observation_bytes


@pytest.mark.parametrize("provider", ["gitlab", "github"])
def test_policy_is_private_canonical_and_never_authority(provider):
    args = inputs(provider)
    result = resolve(args)
    assert result.qualified_for_runtime is False
    assert result.review_policy_digest == owner.digest(result.policy_bytes)
    assert result.observation_digest == owner.digest(result.observation_bytes)
    assert "repository_id" not in repr(result)
    assert not hasattr(result, "approved")
    assert not hasattr(result, "configuration_verified")
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.policy_bytes = b"{}"
    assert json.loads(result.policy_bytes)["policy"]["rules"][0]["user_ids"] == ["10", "20"]


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"[]",
        b'{"x":1,"x":2}',
        b"{}\xff",
        b"\xef\xbb\xbf{}",
        b'{"a":NaN}',
        b'{"a":9007199254740992}',
        b'{"a":"\\ud800"}',
        b" " * (65536 + 1),
    ],
)
def test_policy_parser_rejects_invalid_or_unbounded_inputs(raw):
    args = inputs()
    args["raw_policy"] = raw
    with pytest.raises(owner.ReviewError):
        owner._inputs(**args)


@pytest.mark.parametrize("count", [0, 7, True, 1.0, -1])
def test_github_count_and_token_type_are_rejected_before_io(count):
    args = inputs("github")
    change(
        args,
        "raw_policy",
        lambda value: value["rules"][0].update(
            required_approvals=count, user_ids=[str(n) for n in range(1, 11)]
        ),
    )
    with pytest.raises(owner.ReviewError):
        owner._inputs(**args)


@pytest.mark.parametrize("count", [1, 6])
def test_github_count_endpoints(count):
    args = inputs("github")
    change(
        args,
        "raw_policy",
        lambda value: value["rules"][0].update(
            required_approvals=count, user_ids=[str(n) for n in range(1, 7)]
        ),
    )
    owner._inputs(**args)


@pytest.mark.parametrize(
    "case",
    [
        "duplicate_user",
        "duplicate_rule",
        "zero_id",
        "leading_zero",
        "unsafe_id",
        "missing_flag",
        "unknown_key",
        "author",
        "committer",
    ],
)
def test_closed_policy_and_explicit_identity_rules(case):
    args = inputs("github" if case in {"author", "committer"} else "gitlab")
    value = json.loads(args["raw_policy"])
    if case == "duplicate_user":
        value["rules"][0]["user_ids"] = ["10", "10"]
    elif case == "duplicate_rule":
        value["rules"].append(copy.deepcopy(value["rules"][0]))
    elif case in {"zero_id", "leading_zero", "unsafe_id"}:
        value["repository_id"] = {"zero_id": "0", "leading_zero": "042", "unsafe_id": str(2**53)}[
            case
        ]
    elif case == "missing_flag":
        del value["allow_author_approval"]
    elif case == "unknown_key":
        value["extra"] = "private"
    elif case == "author":
        value["allow_author_approval"] = True
    else:
        value["allow_committer_approval"] = False
    args["raw_policy"] = canonical_json(value)
    with pytest.raises(owner.ReviewError):
        owner._inputs(**args)


@pytest.mark.parametrize(
    "key",
    [
        "repository_id",
        "provider",
        "service_binding_id",
        "environment_id",
        "target_branch",
        "review_policy_id",
        "repository_binding_id",
        "review_scope",
    ],
)
def test_independent_binding_scope_rejected(key):
    args = inputs()

    def edit(value):
        value[key] = (
            {"kind": "project", "tenant_id": "other", "application_project_id": "other"}
            if key == "review_scope"
            else ("41" if key == "repository_id" else "other")
        )

    change(args, "raw_policy", edit)
    with pytest.raises(owner.ReviewError):
        owner._inputs(**args)


def test_same_physical_secret_with_different_consumer_is_not_separate():
    args = inputs()
    secret = json.loads(args["raw_reader_secret_ref"])
    change(
        args,
        "raw_repository_binding",
        lambda value: value.update(publisher_secret_ref={**secret, "consumer_id": "different"}),
    )
    with pytest.raises(owner.ReviewError, match="^scope_mismatch$"):
        owner._inputs(**args)


@pytest.mark.parametrize(
    "case", ["settings", "protection", "review", "head", "missing_pass", "scope", "tls", "expired"]
)
def test_complete_snapshot_and_input_fences(case):
    args = inputs()
    observed = observation(args)
    second = observed["snapshots"][1]
    if case == "settings":
        second["effective_policy"]["settings"]["require_password_to_approve"]["value"] = True
    elif case == "protection":
        second["effective_policy"]["protections"][0]["unprotect_access_levels"][0][
            "access_level"
        ] = 30
    elif case == "review":
        second["review_state"]["rules"][0]["approved_by"] = ["20"]
    elif case == "head":
        second["anchor"]["review_head_commit_sha"] = "4" * 40
    elif case == "missing_pass":
        observed["snapshots"].pop()
    elif case == "scope":
        observed["input_sha256"]["policy"] = "f" * 64
    elif case == "tls":
        observed["tls_ca_sha256"] = "f" * 64
    else:
        observed["completed_at"] = "2026-12-04T00:02:00Z"
    with pytest.raises(owner.ReviewError):
        resolve(args, observed)


def test_approval_activity_does_not_change_resolved_policy():
    args = inputs()
    first = resolve(args)
    observed = observation(args)
    for item in observed["snapshots"]:
        item["review_state"]["rules"][0]["approved_by"] = []
        item["review_state"]["rules"][0]["approved"] = False
    second = resolve(args, observed)
    assert first.review_policy_digest == second.review_policy_digest
    assert first.observation_digest != second.observation_digest


def source_inputs(arguments):
    fixtures = json.loads(
        (Path(__file__).resolve().parents[2] / "docs/contracts/fixtures/domain.json").read_text()
    )
    payload = next(
        row["value"] for row in fixtures["fixtures"] if row["name"] == "DeploymentProfile-valid"
    )
    payload["metadata"]["name"] = arguments["expected_deployment_id"]
    payload["spec"]["application_service_database_binding"]["deployment_id"] = arguments[
        "expected_deployment_id"
    ]
    for name in ("configuration_digest", "release_manifest_digest"):
        del payload["spec"][name]
    payload["spec"]["configuration_repositories"] = [
        json.loads(arguments["raw_repository_binding"])
    ]
    manifest = b'{"fixture":"unauthenticated original manifest"}'
    return {
        "files": (
            ("application.yaml", canonical_json(payload)),
            ("release.yaml", canonical_json({"release_manifest_digest": owner.digest(manifest)})),
        ),
        "raw_manifest": manifest,
        "application_directory": "environment/production",
    }


def test_original_source_compiler_composes_exact_intent():
    args = inputs()
    source = source_inputs(args)
    result = owner.compile_direct_git_intent(
        **args, **source, raw_observation=canonical_json(observation(args))
    )
    value = json.loads(result.intent_bytes)
    assert value["source"] == "direct_git"
    assert value["target_base_commit_sha"] != value["review_base_commit_sha"]
    assert value["configuration_digest"] == result.source.payload_sha256
    assert value["release_manifest_digest"] == result.source.release_manifest_digest
    assert result.candidate_digest == owner.digest(result.intent_bytes)
    assert not result.qualified_for_runtime and not result.source.qualified_for_runtime
    assert "generation" not in value and "review_status" not in value
    assert (
        result.source_files == source["files"] and result.manifest_bytes == source["raw_manifest"]
    )
    assert result.review.started_at == "2026-12-04T00:00:00Z"
    assert result.review.completed_at == "2026-12-04T00:00:01Z"
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.qualified_for_runtime = True
    assert "application.yaml" not in repr(result)


@pytest.mark.parametrize(
    "directory",
    [
        "environment",
        "environment/production/",
        "environment//production",
        "../environment/production",
    ],
)
def test_directory_is_exact_not_prefix_or_normalized(directory):
    args = inputs()
    source = source_inputs(args)
    source["application_directory"] = directory
    with pytest.raises(owner.ReviewError, match="^scope_mismatch$"):
        owner.compile_direct_git_intent(
            **args, **source, raw_observation=canonical_json(observation(args))
        )


def test_project_scope_is_explicit_and_exact_without_granting_authority():
    args = inputs()
    scope = {"kind": "project", "tenant_id": "tenant", "application_project_id": "project"}
    args["raw_expected_review_scope"] = canonical_json(scope)
    change(args, "raw_policy", lambda value: value.update(review_scope=scope))
    assert resolve(args).qualified_for_runtime is False
    observed = observation(args)
    args["raw_expected_review_scope"] = canonical_json({**scope, "tenant_id": "other"})
    with pytest.raises(owner.ReviewError, match="^scope_mismatch$"):
        resolve(args, observed)


@pytest.mark.parametrize("budget", [True, 0, 1.0, 2**53])
def test_operation_budget_is_positive_safe_integer(budget):
    args = inputs()
    change(args, "raw_repository_binding", lambda value: value.update(max_operation_seconds=budget))
    with pytest.raises(owner.ReviewError):
        owner._inputs(**args)


@pytest.mark.parametrize(
    "field",
    [
        "raw_policy",
        "raw_repository_binding",
        "raw_service_binding",
        "raw_reader_secret_ref",
        "raw_expected_review_scope",
    ],
)
def test_bound_raw_inputs_before_schema_read(field, monkeypatch):
    args = inputs()
    args[field] = b" " * (65536 + 1)
    monkeypatch.setattr(owner, "DATA", None)
    with pytest.raises(owner.ReviewError, match="^input_limit_exceeded$"):
        owner._inputs(**args)


def test_project_eligibility_is_observation_activity_not_policy_authority():
    args = inputs()
    before = resolve(args)
    observed = observation(args)
    for value in observed["snapshots"]:
        value["review_state"]["project_eligible_approvers"][0]["eligible_approvers"] = ["10"]
    after = resolve(args, observed)
    assert before.review_policy_digest == after.review_policy_digest
    assert before.observation_digest != after.observation_digest
