"""Resolve bounded review observations and compile intent, never approve or admit."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime

from jsonschema import Draft202012Validator, ValidationError

from ai_support.configuration_source import (
    CompiledConfigurationSource,
    compile_configuration_source,
)
from ai_support.contracts import DATA, canonical_json, strict_json

MAX_INTEGER = 2**53 - 1
INPUT_BYTES = 64 * 1024
OBSERVATION_BYTES = 8 * 1024 * 1024
PROFILES = {
    "gitlab": "gitlab-v4-regular-explicit-users-v1",
    "github": "github-rest-2026-03-10-classic-explicit-users-v1",
}
_SHA = re.compile(r"[a-f0-9]{64}\Z")
_COMMIT = re.compile(r"(?:[a-f0-9]{40}|[a-f0-9]{64})\Z")
_PROVIDER_ID = re.compile(r"[1-9][0-9]{0,15}\Z")
_POLICY_FIELDS = {
    "format_version",
    "review_policy_id",
    "provider",
    "repository_binding_id",
    "service_binding_id",
    "repository_id",
    "environment_id",
    "target_branch",
    "review_scope",
    "rules",
    "allow_author_approval",
    "allow_committer_approval",
}
SETTINGS = {
    "allow_author_approval",
    "allow_committer_approval",
    "allow_overrides_to_approver_list_per_merge_request",
    "retain_approvals_on_push",
    "selective_code_owner_removals",
    "require_password_to_approve",
    "require_reauthentication_to_approve",
}


class ReviewError(ValueError):
    """Content-free private boundary failure."""


def _fail(code="invalid_policy"):
    raise ReviewError(code)


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _json(raw, limit=INPUT_BYTES):
    if type(raw) is not bytes or not 0 < len(raw) <= limit:
        _fail("input_limit_exceeded")
    try:
        return strict_json(raw, max_bytes=limit)
    except (ValueError, TypeError, UnicodeError, RecursionError, OverflowError):
        raise ReviewError("invalid_policy") from None


def _object(value, fields):
    if type(value) is not dict or set(value) != set(fields):
        _fail()
    return value


def _id(value):
    if type(value) is not str or not 1 <= len(value) <= 512:
        _fail()
    try:
        value.encode("utf-8", "strict")
    except UnicodeError:
        raise ReviewError("invalid_policy") from None
    return value


def provider_id(value):
    if type(value) is not str or not _PROVIDER_ID.fullmatch(value) or int(value) > MAX_INTEGER:
        _fail()
    return value


def _integer(value, minimum=1, maximum=MAX_INTEGER):
    if type(value) is not int or not minimum <= value <= maximum:
        _fail()
    return value


def _boolean(value):
    if type(value) is not bool:
        _fail()
    return value


def _sha(value):
    if type(value) is not str or not _SHA.fullmatch(value):
        _fail()
    return value


def _commit(value):
    if type(value) is not str or not _COMMIT.fullmatch(value):
        _fail()
    return value


def _scope(value):
    if type(value) is not dict:
        _fail()
    kind = value.get("kind")
    fields = (
        {"kind", "tenant_id", "application_project_id"}
        if kind == "project"
        else {"kind", "deployment_id", "environment_id"}
    )
    if type(kind) is not str or kind not in {"project", "deployment"}:
        _fail()
    _object(value, fields)
    for key in fields - {"kind"}:
        _id(value[key])
    return value


def _ids(values, *, empty=False):
    if type(values) is not list or not (0 if empty else 1) <= len(values) <= 1000:
        _fail()
    result = [provider_id(value) for value in values]
    if len(set(result)) != len(result):
        _fail()
    return sorted(result, key=int)


def _policy(raw):
    value = _object(_json(raw), _POLICY_FIELDS)
    if type(value["format_version"]) is not int or value["format_version"] != 1:
        _fail()
    if type(value["provider"]) is not str or value["provider"] not in PROFILES:
        _fail("unsupported_provider_policy")
    for name in (
        "review_policy_id",
        "repository_binding_id",
        "service_binding_id",
        "environment_id",
        "target_branch",
    ):
        _id(value[name])
    provider_id(value["repository_id"])
    _scope(value["review_scope"])
    _boolean(value["allow_author_approval"])
    _boolean(value["allow_committer_approval"])
    rules = value["rules"]
    if type(rules) is not list or not 1 <= len(rules) <= 32:
        _fail()
    all_users, rule_ids = set(), set()
    for rule in rules:
        _object(rule, {"rule_id", "user_ids", "required_approvals"})
        identity = rule["rule_id"]
        if value["provider"] == "gitlab":
            provider_id(identity)
        elif identity != "classic" or len(rules) != 1:
            _fail()
        if identity in rule_ids:
            _fail()
        rule_ids.add(identity)
        rule["user_ids"] = _ids(rule["user_ids"])
        all_users.update(rule["user_ids"])
        _integer(rule["required_approvals"], maximum=len(rule["user_ids"]))
        if value["provider"] == "github":
            _integer(rule["required_approvals"], maximum=6)
    if len(all_users) > 1000:
        _fail("input_limit_exceeded")
    if value["provider"] == "github" and (
        value["allow_author_approval"] or not value["allow_committer_approval"]
    ):
        _fail("unsupported_provider_policy")
    value["rules"] = sorted(rules, key=lambda row: row["rule_id"])
    return value


@dataclass(frozen=True, slots=True, repr=False)
class _Inputs:
    policy: dict
    repository: dict
    service: dict
    reader_secret_ref: dict
    scope: dict
    deployment_id: str
    schema_sha256: str
    input_sha256: dict
    tls_ca_sha256: str


def _inputs(
    *,
    raw_policy,
    raw_repository_binding,
    raw_service_binding,
    raw_reader_secret_ref,
    expected_repository_binding_id,
    expected_environment_id,
    expected_deployment_id,
    raw_expected_review_scope,
    expected_tls_ca_sha256,
):
    # Bound every supplied input before schema IO or parsing any complete object.
    raw_inputs = {
        "policy": raw_policy,
        "repository_binding": raw_repository_binding,
        "service_binding": raw_service_binding,
        "reader_secret_ref": raw_reader_secret_ref,
        "expected_review_scope": raw_expected_review_scope,
    }
    for raw in raw_inputs.values():
        if type(raw) is not bytes or not 0 < len(raw) <= INPUT_BYTES:
            _fail("input_limit_exceeded")
    for value in (expected_repository_binding_id, expected_environment_id, expected_deployment_id):
        _id(value)
    _sha(expected_tls_ca_sha256)
    policy = _policy(raw_policy)
    repository, service, secret = (
        _json(raw_inputs[key])
        for key in ("repository_binding", "service_binding", "reader_secret_ref")
    )
    scope = _scope(_json(raw_expected_review_scope))
    try:
        with (DATA / "schemas/domain.schema.json").open("rb") as stream:
            raw_schema = stream.read(2 * 1024 * 1024 + 1)
        schema = _json(raw_schema, 2 * 1024 * 1024)
        for definition, value in (
            ("ConfigurationRepositoryBinding", repository),
            ("ServiceBinding", service),
            ("SecretRef", secret),
        ):
            Draft202012Validator({**schema, "$ref": "#/$defs/" + definition}).validate(value)
    except (OSError, ValidationError, ValueError, TypeError, RecursionError):
        raise ReviewError("invalid_policy") from None
    _integer(repository["max_operation_seconds"])
    provider_id(repository["repository_id"])
    corresponding = {
        "review_policy_id": "review_policy_id",
        "provider": "provider",
        "repository_binding_id": "binding_id",
        "service_binding_id": "service_binding_id",
        "repository_id": "repository_id",
        "environment_id": "environment_id",
        "target_branch": "target_branch",
    }
    if (
        any(policy[key] != repository[field] for key, field in corresponding.items())
        or repository["binding_id"] != expected_repository_binding_id
        or repository["environment_id"] != expected_environment_id
        or repository["service_binding_id"] != service["binding_id"]
        or service["kind"] != policy["provider"]
        or policy["review_scope"] != scope
        or scope["kind"] == "deployment"
        and (
            scope["deployment_id"] != expected_deployment_id
            or scope["environment_id"] != expected_environment_id
        )
    ):
        _fail("scope_mismatch")
    physical = ("namespace_ref", "secret_name", "key")
    if (
        "workload_identity_binding_id" in service
        or sum(row == secret for row in service["secret_refs"]) != 1
        or all(secret[key] == repository["publisher_secret_ref"][key] for key in physical)
    ):
        _fail("scope_mismatch")
    return _Inputs(
        policy,
        repository,
        service,
        secret,
        scope,
        expected_deployment_id,
        digest(raw_schema),
        {key: digest(raw) for key, raw in raw_inputs.items()},
        expected_tls_ca_sha256,
    )


def _anchor(value, inputs):
    fields = {
        "repository_id",
        "request_id",
        "source_repository_id",
        "target_repository_id",
        "target_branch",
        "state",
        "draft",
        "author_id",
        "target_base_commit_sha",
        "review_base_commit_sha",
        "review_head_commit_sha",
        "merged_commit_sha",
        "merge_status",
        "detailed_merge_status",
        "merged",
    }
    _object(value, fields)
    for name in (
        "repository_id",
        "request_id",
        "source_repository_id",
        "target_repository_id",
        "author_id",
    ):
        provider_id(value[name])
    if (
        any(
            value[name] != inputs.policy["repository_id"]
            for name in ("repository_id", "source_repository_id", "target_repository_id")
        )
        or value["target_branch"] != inputs.policy["target_branch"]
    ):
        _fail("scope_mismatch")
    for name in ("target_base_commit_sha", "review_base_commit_sha", "review_head_commit_sha"):
        _commit(value[name])
    if value["merged_commit_sha"] is not None:
        _commit(value["merged_commit_sha"])
    _boolean(value["draft"])
    _boolean(value["merged"])
    for name in ("state", "merge_status", "detailed_merge_status"):
        if value[name] is not None:
            _id(value[name])
    if inputs.policy["provider"] == "gitlab" and (
        value["state"] != "opened"
        or value["detailed_merge_status"] in {"checking", "approvals_syncing"}
    ):
        _fail("unsupported_provider_policy")
    return value


def _gitlab_policy(value, inputs):
    _object(value, {"protections", "rules", "settings"})
    protections = value["protections"]
    if type(protections) is not list or not 1 <= len(protections) <= 1000:
        _fail()
    names, identities = set(), set()
    target = None
    for row in protections:
        _object(
            row,
            {
                "id",
                "name",
                "inherited",
                "allow_force_push",
                "code_owner_approval_required",
                "push_access_levels",
                "merge_access_levels",
                "unprotect_access_levels",
            },
        )
        provider_id(row["id"])
        _id(row["name"])
        if row["id"] in identities or row["name"] in names:
            _fail()
        identities.add(row["id"])
        names.add(row["name"])
        if _boolean(row["inherited"]) or any(char in row["name"] for char in "*?[]"):
            _fail("unsupported_provider_policy")
        _boolean(row["allow_force_push"])
        _boolean(row["code_owner_approval_required"])
        for field_name in ("push_access_levels", "merge_access_levels", "unprotect_access_levels"):
            levels = row[field_name]
            if type(levels) is not list or not 1 <= len(levels) <= 1000:
                _fail()
            seen = set()
            for level in levels:
                _object(level, {"id", "access_level"})
                provider_id(level["id"])
                _integer(level["access_level"], minimum=0, maximum=60)
                if level["access_level"] not in {0, 30, 40, 60} or level["id"] in seen:
                    _fail("unsupported_provider_policy")
                seen.add(level["id"])
            levels.sort(key=lambda item: int(item["id"]))
        if row["name"] == inputs.policy["target_branch"]:
            target = row
    if (
        target is None
        or target["allow_force_push"]
        or target["code_owner_approval_required"]
        or any(row["access_level"] != 0 for row in target["push_access_levels"])
        or not any(row["access_level"] > 0 for row in target["merge_access_levels"])
    ):
        _fail("unsupported_provider_policy")
    _object(value["settings"], SETTINGS)
    for key, setting in value["settings"].items():
        _object(setting, {"value", "locked", "inherited_from"})
        _boolean(setting["value"])
        _boolean(setting["locked"])
        if setting["inherited_from"] not in (None, "group"):
            _fail("unsupported_provider_policy")
        if key in {"allow_author_approval", "allow_committer_approval"}:
            if setting["value"] != inputs.policy[key]:
                _fail("unsupported_provider_policy")
        elif (
            key
            in {
                "allow_overrides_to_approver_list_per_merge_request",
                "retain_approvals_on_push",
                "selective_code_owner_removals",
            }
            and setting["value"]
        ):
            _fail("unsupported_provider_policy")
    expected = {row["rule_id"]: row for row in inputs.policy["rules"]}
    rules = value["rules"]
    if type(rules) is not list or len(rules) != len(expected):
        _fail("unsupported_provider_policy")
    seen = set()
    for rule in rules:
        _object(
            rule,
            {
                "id",
                "rule_type",
                "users",
                "approvals_required",
                "applies_to_all_protected_branches",
                "protected_branch_ids",
            },
        )
        identity = provider_id(rule["id"])
        users = _ids(rule["users"])
        _integer(rule["approvals_required"])
        _boolean(rule["applies_to_all_protected_branches"])
        branch_ids = _ids(rule["protected_branch_ids"], empty=True)
        if (
            identity in seen
            or identity not in expected
            or rule["rule_type"] != "regular"
            or users != expected[identity]["user_ids"]
            or rule["approvals_required"] != expected[identity]["required_approvals"]
            or not rule["applies_to_all_protected_branches"]
            and target["id"] not in branch_ids
        ):
            _fail("unsupported_provider_policy")
        seen.add(identity)
        rule["users"], rule["protected_branch_ids"] = users, branch_ids
    protections.sort(key=lambda item: int(item["id"]))
    rules.sort(key=lambda item: int(item["id"]))
    return value


def _github_policy(value, inputs):
    _object(value, {"active_rules", "protection"})
    if value["active_rules"] != []:
        _fail("unsupported_provider_policy")
    row = _object(
        value["protection"],
        {
            "enforce_admins",
            "allow_force_pushes",
            "allow_deletions",
            "required_pull_request_reviews",
            "restrictions",
            "other_rules",
        },
    )
    for name in ("enforce_admins", "allow_force_pushes", "allow_deletions"):
        _boolean(row[name])
    if not row["enforce_admins"] or row["allow_force_pushes"] or row["allow_deletions"]:
        _fail("unsupported_provider_policy")
    reviews = _object(
        row["required_pull_request_reviews"],
        {
            "dismiss_stale_reviews",
            "require_code_owner_reviews",
            "required_approving_review_count",
            "require_last_push_approval",
            "bypass_pull_request_allowances",
            "dismissal_restrictions",
        },
    )
    for name in (
        "dismiss_stale_reviews",
        "require_code_owner_reviews",
        "require_last_push_approval",
    ):
        _boolean(reviews[name])
    _integer(reviews["required_approving_review_count"], maximum=6)
    if (
        not reviews["dismiss_stale_reviews"]
        or reviews["require_code_owner_reviews"]
        or reviews["required_approving_review_count"]
        != inputs.policy["rules"][0]["required_approvals"]
    ):
        _fail("unsupported_provider_policy")
    for name in ("bypass_pull_request_allowances", "dismissal_restrictions"):
        actors = _object(reviews[name], {"users", "teams", "apps"})
        for key, values in actors.items():
            actors[key] = _ids(values, empty=True)
        if name == "bypass_pull_request_allowances" and any(actors.values()):
            _fail("unsupported_provider_policy")
    if row["restrictions"] is not None:
        for key, values in _object(row["restrictions"], {"users", "teams", "apps"}).items():
            row["restrictions"][key] = _ids(values, empty=True)
    _object(
        row["other_rules"],
        {
            "required_status_checks",
            "required_linear_history",
            "required_conversation_resolution",
            "lock_branch",
            "allow_fork_syncing",
        },
    )
    for name, item in row["other_rules"].items():
        if name == "required_status_checks":
            if item is not None:
                _object(item, {"strict", "contexts", "checks"})
                _boolean(item["strict"])
                if (
                    type(item["contexts"]) is not list
                    or type(item["checks"]) is not list
                    or len(item["contexts"]) > 1000
                    or len(item["checks"]) > 1000
                ):
                    _fail()
                for context in item["contexts"]:
                    _id(context)
                for check in item["checks"]:
                    _object(check, {"context", "app_id"})
                    _id(check["context"])
                    if check["app_id"] is not None:
                        provider_id(check["app_id"])
                if len(set(item["contexts"])) != len(item["contexts"]) or len(
                    {(check["context"], check["app_id"]) for check in item["checks"]}
                ) != len(item["checks"]):
                    _fail()
                item["contexts"].sort()
                item["checks"].sort(key=lambda check: (check["context"], check["app_id"] or ""))
        else:
            _boolean(item)
    return value


def _snapshot(value, inputs):
    _object(value, {"anchor", "effective_policy", "review_state"})
    anchor = _anchor(value["anchor"], inputs)
    if inputs.policy["provider"] == "gitlab":
        policy = _gitlab_policy(value["effective_policy"], inputs)
        state = _object(
            value["review_state"],
            {"approval_rules_overwritten", "rules", "project_eligible_approvers"},
        )
        if _boolean(state["approval_rules_overwritten"]):
            _fail("unsupported_provider_policy")
        expected = {row["id"]: row for row in policy["rules"]}
        project_eligible = state["project_eligible_approvers"]
        if type(project_eligible) is not list or len(project_eligible) != len(expected):
            _fail()
        project_ids = set()
        for row in project_eligible:
            _object(row, {"id", "eligible_approvers"})
            identity = provider_id(row["id"])
            if identity in project_ids or identity not in expected:
                _fail()
            project_ids.add(identity)
            row["eligible_approvers"] = _ids(row["eligible_approvers"], empty=True)
            if (
                not set(row["eligible_approvers"]) <= set(expected[identity]["users"])
                or len(row["eligible_approvers"]) < expected[identity]["approvals_required"]
            ):
                _fail("unsupported_provider_policy")
        project_eligible.sort(key=lambda item: int(item["id"]))
        if type(state["rules"]) is not list or len(state["rules"]) != len(expected):
            _fail("unsupported_provider_policy")
        seen = set()
        for rule in state["rules"]:
            _object(
                rule,
                {
                    "id",
                    "rule_type",
                    "users",
                    "eligible_approvers",
                    "approvals_required",
                    "approved",
                    "approved_by",
                    "overridden",
                    "source_rule",
                },
            )
            identity = provider_id(rule["id"])
            if identity in seen or identity not in expected:
                _fail("unsupported_provider_policy")
            seen.add(identity)
            users = _ids(rule["users"])
            eligible = _ids(rule["eligible_approvers"], empty=True)
            approved = _ids(rule["approved_by"], empty=True)
            _integer(rule["approvals_required"])
            _boolean(rule["approved"])
            if (
                rule["rule_type"] != "regular"
                or _boolean(rule["overridden"])
                or users != expected[identity]["users"]
                or rule["approvals_required"] != expected[identity]["approvals_required"]
                or not set(eligible) <= set(users)
                or len(eligible) < rule["approvals_required"]
                or not set(approved) <= set(eligible)
            ):
                _fail("unsupported_provider_policy")
            if rule["source_rule"] is not None:
                provider_id(rule["source_rule"])
            rule["users"], rule["eligible_approvers"], rule["approved_by"] = (
                users,
                eligible,
                approved,
            )
        state["rules"].sort(key=lambda item: int(item["id"]))
    else:
        _github_policy(value["effective_policy"], inputs)
        state = value["review_state"]
        if type(state) is not list or len(state) > 1000:
            _fail()
        seen = set()
        for row in state:
            _object(row, {"id", "user_id", "state", "submitted_at", "commit_id"})
            identity = provider_id(row["id"])
            provider_id(row["user_id"])
            if (
                identity in seen
                or type(row["state"]) is not str
                or row["state"]
                not in {
                    "APPROVED",
                    "CHANGES_REQUESTED",
                    "COMMENTED",
                    "DISMISSED",
                    "PENDING",
                }
            ):
                _fail()
            seen.add(identity)
            _commit(row["commit_id"])
            if row["submitted_at"] is not None:
                _timestamp(row["submitted_at"])
            elif row["state"] != "PENDING":
                _fail()
        state.sort(key=lambda item: int(item["id"]))
    return anchor


def _timestamp(value):
    if type(value) is not str or len(value) > 40:
        _fail()
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if result.tzinfo is None or result.utcoffset().total_seconds() != 0:
            _fail()
        return result
    except (ValueError, OverflowError):
        raise ReviewError("invalid_policy") from None


@dataclass(frozen=True, slots=True, repr=False)
class ResolvedConfigurationReviewPolicy:
    policy_bytes: bytes
    review_policy_digest: str
    observation_bytes: bytes
    observation_digest: str
    input_sha256: tuple[tuple[str, str], ...]
    schema_sha256: str
    provider_profile: str
    started_at: str
    completed_at: str
    qualified_for_runtime: bool = field(default=False, init=False)


def _policy_bytes(inputs, effective_policy, provider_profile):
    return canonical_json(
        {
            "format_version": 1,
            "provider_profile": provider_profile,
            "policy": inputs.policy,
            "repository_binding_sha256": digest(canonical_json(inputs.repository)),
            "service_binding_sha256": digest(canonical_json(inputs.service)),
            "effective_policy": effective_policy,
        }
    )


def _resolve(inputs, raw_observation):
    observation = _object(
        _json(raw_observation, OBSERVATION_BYTES),
        {
            "format_version",
            "provider_profile",
            "input_sha256",
            "reader_secret_ref",
            "tls_ca_sha256",
            "started_at",
            "completed_at",
            "snapshots",
            "response_sha256",
        },
    )
    if (
        type(observation["format_version"]) is not int
        or observation["format_version"] != 1
        or observation["provider_profile"] != PROFILES[inputs.policy["provider"]]
        or observation["input_sha256"] != inputs.input_sha256
        or observation["reader_secret_ref"] != inputs.reader_secret_ref
    ):
        _fail("scope_mismatch")
    if _sha(observation["tls_ca_sha256"]) != inputs.tls_ca_sha256:
        _fail("scope_mismatch")
    start, finish = (_timestamp(observation[key]) for key in ("started_at", "completed_at"))
    if (
        not 0
        <= (finish - start).total_seconds()
        <= min(inputs.repository["max_operation_seconds"], 60)
    ):
        _fail("deadline_exceeded")
    hashes = observation["response_sha256"]
    if type(hashes) is not list or not 1 <= len(hashes) <= 128:
        _fail()
    for value in hashes:
        _sha(value)
    snapshots = observation["snapshots"]
    if type(snapshots) is not list or len(snapshots) != 2:
        _fail("incomplete_read")
    for snapshot in snapshots:
        _snapshot(snapshot, inputs)
    if snapshots[0] != snapshots[1]:
        _fail("observation_changed")
    resolved = _policy_bytes(
        inputs, snapshots[0]["effective_policy"], observation["provider_profile"]
    )
    encoded = canonical_json(observation)
    if len(resolved) > OBSERVATION_BYTES or len(encoded) > OBSERVATION_BYTES:
        _fail("input_limit_exceeded")
    return ResolvedConfigurationReviewPolicy(
        resolved,
        digest(resolved),
        encoded,
        digest(encoded),
        tuple(sorted(inputs.input_sha256.items())),
        inputs.schema_sha256,
        observation["provider_profile"],
        observation["started_at"],
        observation["completed_at"],
    )


def resolve_configuration_review_policy(
    *,
    raw_policy: bytes,
    raw_repository_binding: bytes,
    raw_service_binding: bytes,
    raw_reader_secret_ref: bytes,
    raw_expected_review_scope: bytes,
    expected_repository_binding_id: str,
    expected_environment_id: str,
    expected_deployment_id: str,
    raw_observation: bytes,
    expected_tls_ca_sha256: str,
) -> ResolvedConfigurationReviewPolicy:
    """Validate supplied private observations; perform no retrieval or authorization."""
    inputs = _inputs(
        raw_policy=raw_policy,
        raw_repository_binding=raw_repository_binding,
        raw_service_binding=raw_service_binding,
        raw_reader_secret_ref=raw_reader_secret_ref,
        raw_expected_review_scope=raw_expected_review_scope,
        expected_repository_binding_id=expected_repository_binding_id,
        expected_environment_id=expected_environment_id,
        expected_deployment_id=expected_deployment_id,
        expected_tls_ca_sha256=expected_tls_ca_sha256,
    )
    return _resolve(inputs, raw_observation)


@dataclass(frozen=True, slots=True, repr=False)
class DirectGitConfigurationIntent:
    intent_bytes: bytes
    candidate_digest: str
    review: ResolvedConfigurationReviewPolicy
    source: CompiledConfigurationSource
    source_files: tuple[tuple[str, bytes], ...]
    manifest_bytes: bytes
    qualified_for_runtime: bool = field(default=False, init=False)


def _intent_bytes(
    inputs,
    source,
    application_directory,
    request_id,
    target_base,
    review_base,
    review_head,
    review_policy_digest,
):
    intent = {
        key: inputs.policy[key]
        for key in (
            "provider",
            "repository_binding_id",
            "service_binding_id",
            "repository_id",
            "environment_id",
            "target_branch",
            "review_scope",
        )
    }
    intent.update(
        {
            "format_version": 1,
            "source": "direct_git",
            "deployment_id": inputs.deployment_id,
            "application_directory": application_directory,
            "review_request_id": request_id,
            "target_base_commit_sha": target_base,
            "review_base_commit_sha": review_base,
            "review_head_commit_sha": review_head,
            "release_manifest_digest": source.release_manifest_digest,
            "configuration_digest": source.payload_sha256,
            "review_policy_digest": review_policy_digest,
        }
    )
    content = canonical_json(intent)
    if len(content) > 16 * 1024:
        _fail("input_limit_exceeded")
    return content


def compile_direct_git_intent(
    *,
    files: tuple[tuple[str, bytes], ...],
    raw_manifest: bytes,
    application_directory: str,
    raw_policy: bytes,
    raw_repository_binding: bytes,
    raw_service_binding: bytes,
    raw_reader_secret_ref: bytes,
    raw_expected_review_scope: bytes,
    expected_repository_binding_id: str,
    expected_environment_id: str,
    expected_deployment_id: str,
    raw_observation: bytes,
    expected_tls_ca_sha256: str,
) -> DirectGitConfigurationIntent:
    """Compile original sources and bind intent; supplied observations authenticate nothing."""
    inputs = _inputs(
        raw_policy=raw_policy,
        raw_repository_binding=raw_repository_binding,
        raw_service_binding=raw_service_binding,
        raw_reader_secret_ref=raw_reader_secret_ref,
        raw_expected_review_scope=raw_expected_review_scope,
        expected_repository_binding_id=expected_repository_binding_id,
        expected_environment_id=expected_environment_id,
        expected_deployment_id=expected_deployment_id,
        expected_tls_ca_sha256=expected_tls_ca_sha256,
    )
    _id(application_directory)
    if application_directory not in inputs.repository["allowed_config_paths"] or any(
        part in {"", ".", ".."} for part in application_directory.split("/")
    ):
        _fail("scope_mismatch")
    review = _resolve(inputs, raw_observation)
    try:
        source = compile_configuration_source(
            files=files,
            raw_manifest=raw_manifest,
            expected_repository_binding_id=expected_repository_binding_id,
            expected_environment_id=expected_environment_id,
            expected_deployment_id=expected_deployment_id,
        )
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise ReviewError("invalid_source") from None
    if source.schema_sha256 != inputs.schema_sha256:
        _fail("observation_changed")
    anchor = _json(review.observation_bytes, OBSERVATION_BYTES)["snapshots"][0]["anchor"]
    content = _intent_bytes(
        inputs,
        source,
        application_directory,
        anchor["request_id"],
        anchor["target_base_commit_sha"],
        anchor["review_base_commit_sha"],
        anchor["review_head_commit_sha"],
        review.review_policy_digest,
    )
    return DirectGitConfigurationIntent(
        content, digest(content), review, source, files, raw_manifest
    )
