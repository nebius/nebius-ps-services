"""Complete private intent comparisons over declared bytes, never authentication."""

import copy
import hashlib
import json
from pathlib import Path

import pytest
from tests.unit.test_configuration_references import mcp_documents, reseal

from ai_support import configuration_artifacts
from ai_support.configuration_native_resources import MAX_BYTES
from ai_support.contracts import canonical_json
from ai_support.native_profiles.change_intent import _change_selection, _check_change_context

ROOT = Path(__file__).resolve().parents[2]
CAPABILITY_KINDS = {"mcp", "telemetry", "github", "jira", "confluence", "slack", "site"}


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def declared_documents():
    """Coherent declaration references, with no signature or core-role qualification.

    Use real selected template/model/policy identities rather than filling the
    required role array with an unrelated schema example. The catalog digest
    remains the base's declared value; this fixture does not compile that catalog.
    """
    profile, registry, manifest = mcp_documents(auth_mode="none")
    spec = profile["spec"]
    templates = json.loads((ROOT / "docs/contracts/agent-templates.json").read_text())["templates"]
    role_ids = ["managed-agent", "judge"]
    assert set(role_ids) <= {row.get("role_id") for row in templates}
    model = next(row for row in spec["model_profiles"] if row["profile_id"] == "main-agent")
    model["role_ids"] = role_ids
    fixtures = json.loads((ROOT / "docs/contracts/fixtures/domain.json").read_text())["fixtures"]
    policy = next(row["value"] for row in fixtures if row["name"] == "PolicyProfile-valid")
    policy.update(policy_id="private-native-review", allowed_role_ids=role_ids)
    policy["digest"] = sha(canonical_json({k: v for k, v in policy.items() if k != "digest"}))
    registry["policies"] = [policy]
    registry["roles"] = [
        {
            "role_id": identity,
            "catalog_digest": spec["role_catalog_digest"],
            "model_profile_id": model["profile_id"],
            "tool_profile_ids": [],
            "resource_scope_ids": [],
            "policy_profile_id": policy["policy_id"],
            "max_context_tokens": model["max_context_tokens"],
            "max_output_tokens": model["max_output_tokens"],
            "max_tool_calls": 1,
            "max_duration_seconds": min(model["deadline_seconds"], policy["max_task_seconds"]),
            "max_cost_microunits": 0,
            "workspace": "read-only",
        }
        for identity in role_ids
    ]
    second = copy.deepcopy(spec["integration_profiles"][0])
    second["profile_id"] = "sample-integration-secondary"
    spec["integration_profiles"].append(second)
    excluded = copy.deepcopy(spec["services"][-1])
    excluded.update(
        binding_id="private-gitlab",
        kind="gitlab",
        endpoint="https://gitlab.example.invalid",
        secret_refs=[],
    )
    spec["services"].append(excluded)
    reseal(profile, registry, manifest["artifacts"][-1])
    spec.pop("configuration_digest")
    spec.pop("release_manifest_digest")
    return profile, registry, manifest


def inputs_for(profile, registry, manifest):
    repository = profile["spec"]["configuration_repositories"][0]
    scope = ("native-review-tenant", "native-review-project", repository["environment_id"])
    raw_payload, raw_registry, raw_manifest = map(canonical_json, (profile, registry, manifest))
    desired = {
        "repository_binding_id": repository["binding_id"],
        "environment_id": scope[2],
        "commit_sha": "a" * 40,
        "configuration_digest": sha(raw_payload),
        "generation": 1,
        "review_evidence_id": "declared-review",
    }
    selection = {
        "integration_profiles": profile["spec"]["integration_profiles"],
        "role_bindings": registry["roles"],
        "service_bindings": [
            row for row in profile["spec"]["services"] if row["kind"] in CAPABILITY_KINDS
        ],
        "native_resource_revisions": [],
    }
    intent = {
        "repository_binding_id": desired["repository_binding_id"],
        "environment_id": scope[2],
        "base_commit_sha": desired["commit_sha"],
        "release_manifest_digest": sha(raw_manifest),
        "application_project_id": scope[1],
        "selection": selection,
    }
    return {
        "raw_intent": canonical_json(intent),
        "raw_payload": raw_payload,
        "raw_manifest": raw_manifest,
        "raw_registry": raw_registry,
        "desired_revision": desired,
        "release_manifest_digest": sha(raw_manifest),
        "scope": scope,
        "schema": configuration_artifacts._schemas()[0],
    }


@pytest.fixture
def inputs():
    return inputs_for(*declared_documents())


def check(inputs):
    return _check_change_context(**inputs)


def replace_intent(inputs, intent):
    inputs["raw_intent"] = canonical_json(intent)


def repin_payload(inputs, profile):
    inputs["raw_payload"] = canonical_json(profile)
    inputs["desired_revision"]["configuration_digest"] = sha(inputs["raw_payload"])


def repin_manifest(inputs, manifest):
    inputs["raw_manifest"] = canonical_json(manifest)
    inputs["release_manifest_digest"] = sha(inputs["raw_manifest"])
    intent = json.loads(inputs["raw_intent"])
    intent["release_manifest_digest"] = inputs["release_manifest_digest"]
    replace_intent(inputs, intent)


def test_complete_unchanged_context_is_inert_and_preserves_order(inputs):
    before = copy.deepcopy(inputs)
    assert check(inputs) is None
    expected = json.loads(inputs["raw_intent"])["selection"]
    selected = _change_selection(
        inputs["raw_intent"], scope=inputs["scope"], schema=inputs["schema"]
    )
    assert selected == canonical_json(expected)
    assert inputs == before
    assert [row["role_id"] for row in expected["role_bindings"]] == ["managed-agent", "judge"]
    assert any(row["binding_id"] == "sample-github" for row in expected["service_bindings"])
    assert {row["kind"] for row in json.loads(inputs["raw_payload"])["spec"]["services"]} >= {
        "gitlab",
        "model",
    }
    assert not any(row["kind"] in {"gitlab", "model"} for row in expected["service_bindings"])


@pytest.mark.parametrize("present", [False, True])
def test_optional_native_field_is_not_defaulted(inputs, present):
    intent = json.loads(inputs["raw_intent"])
    if not present:
        intent["selection"].pop("native_resource_revisions")
    replace_intent(inputs, intent)
    assert check(inputs) is None
    selected = _change_selection(
        inputs["raw_intent"], scope=inputs["scope"], schema=inputs["schema"]
    )
    assert ("native_resource_revisions" in json.loads(selected)) is present


@pytest.mark.parametrize(
    "field,value",
    [
        ("application_project_id", "private-other-project"),
        ("environment_id", "private-other-environment"),
        ("repository_binding_id", "private-other-repository"),
        ("base_commit_sha", "b" * 40),
        ("release_manifest_digest", "b" * 64),
    ],
)
def test_every_exact_intent_pin_is_required(inputs, field, value):
    intent = json.loads(inputs["raw_intent"])
    intent[field] = value
    replace_intent(inputs, intent)
    with pytest.raises(ValueError, match=r"^configuration_change_intent_(scope|pins)$") as error:
        check(inputs)
    assert value not in str(error.value)


@pytest.mark.parametrize("family", ["integration_profiles", "role_bindings", "service_bindings"])
@pytest.mark.parametrize("case", ["changed", "missing", "added", "reordered", "duplicate"])
def test_every_non_native_family_is_exact_complete_and_ordered(inputs, family, case):
    intent = json.loads(inputs["raw_intent"])
    rows = intent["selection"][family]
    identity, changed = {
        "integration_profiles": ("profile_id", "deadline_seconds"),
        "role_bindings": ("role_id", "max_tool_calls"),
        "service_bindings": ("binding_id", "residency"),
    }[family]
    if case == "changed":
        rows[0][changed] = "changed-region" if family == "service_bindings" else 2
    elif case == "missing":
        rows.pop()
    elif case == "reordered":
        rows.reverse()
    else:
        extra = copy.deepcopy(rows[0])
        if case == "added":
            extra[identity] += "-new"
        else:
            extra[changed] = "changed-region" if family == "service_bindings" else 2
        rows.append(extra)
    replace_intent(inputs, intent)
    with pytest.raises(ValueError, match=r"^configuration_change_intent_(context|duplicate)$"):
        check(inputs)


@pytest.mark.parametrize(
    "field,value",
    [
        ("role_id", "troubleshooter"),
        ("catalog_digest", "c" * 64),
        ("model_profile_id", "memory-extraction"),
        ("tool_profile_ids", ["different-tools"]),
        ("resource_scope_ids", ["different-scope"]),
        ("policy_profile_id", "different-policy"),
        ("max_context_tokens", 2),
        ("max_output_tokens", 2),
        ("max_tool_calls", 2),
        ("max_duration_seconds", 2),
        ("max_cost_microunits", 1),
        ("workspace", "isolated-write"),
    ],
)
def test_complete_role_context_preserves_every_reference_and_ceiling(inputs, field, value):
    intent = json.loads(inputs["raw_intent"])
    intent["selection"]["role_bindings"][0][field] = value
    replace_intent(inputs, intent)
    with pytest.raises(ValueError, match="^configuration_change_intent_context$"):
        check(inputs)


@pytest.mark.parametrize("family", ["integration_profiles", "role_bindings", "service_bindings"])
def test_duplicate_retained_identities_cannot_become_exact_context(family):
    profile, registry, manifest = declared_documents()
    rows, changed = {
        "integration_profiles": (profile["spec"]["integration_profiles"], "deadline_seconds"),
        "role_bindings": (registry["roles"], "max_tool_calls"),
        "service_bindings": (profile["spec"]["services"], "residency"),
    }[family]
    duplicate = copy.deepcopy(rows[0])
    duplicate[changed] = "changed-region" if family == "service_bindings" else 2
    rows.append(duplicate)
    reseal(profile, registry, manifest["artifacts"][-1])
    with pytest.raises(ValueError, match="^configuration_change_intent_duplicate$"):
        check(inputs_for(profile, registry, manifest))


def test_empty_retained_roles_are_unrepresentable(inputs):
    profile, registry, manifest = declared_documents()
    registry["roles"] = []
    reseal(profile, registry, manifest["artifacts"][-1])
    empty = inputs_for(profile, registry, manifest)
    # Keep the request schema-valid to exercise the empty retained context itself.
    intent = json.loads(empty["raw_intent"])
    intent["selection"]["role_bindings"] = json.loads(inputs["raw_intent"])["selection"][
        "role_bindings"
    ]
    replace_intent(empty, intent)
    with pytest.raises(ValueError, match="^native_review_schema$"):
        check(empty)


@pytest.mark.parametrize("case", ["included", "excluded", "collision"])
def test_protected_excluded_service_identity_cannot_hide_duplicates(inputs, case):
    profile = json.loads(inputs["raw_payload"])
    excluded = next(row for row in profile["spec"]["services"] if row["kind"] == "gitlab")
    duplicate = copy.deepcopy(excluded)
    duplicate["endpoint"] = "https://other.example.invalid"
    if case == "included":
        duplicate["kind"] = "github"
    elif case == "collision":
        duplicate["binding_id"] = "sample-github"
    profile["spec"]["services"].append(duplicate)
    repin_payload(inputs, profile)
    with pytest.raises(ValueError, match="^configuration_change_intent_duplicate$"):
        check(inputs)


@pytest.mark.parametrize("field", ["raw_intent", "raw_payload", "raw_manifest", "raw_registry"])
@pytest.mark.parametrize("value", [b"", "{}", bytearray(b"{}"), b"x" * (MAX_BYTES + 1)])
def test_consumed_inputs_require_bounded_concrete_bytes(inputs, field, value):
    inputs[field] = value
    with pytest.raises(ValueError):
        check(inputs)


@pytest.mark.parametrize("field", ["raw_intent", "raw_payload", "raw_manifest", "raw_registry"])
def test_every_consumed_document_requires_canonical_bytes(inputs, field):
    inputs[field] += b"\n"
    with pytest.raises(ValueError):
        check(inputs)


@pytest.mark.parametrize(
    "case", ["unknown", "missing", "float_integer", "bool_integer", "nonfinite", "duplicate_key"]
)
def test_intent_closed_schema_and_json_scalar_types(inputs, case):
    intent = json.loads(inputs["raw_intent"])
    if case == "unknown":
        intent["private-unexpected"] = True
    elif case == "missing":
        intent.pop("selection")
    elif case in {"float_integer", "bool_integer"}:
        intent["selection"]["role_bindings"][0]["max_tool_calls"] = (
            1.0 if case == "float_integer" else True
        )
        if case == "float_integer":
            # Canonical serialization itself would normalize 1.0 to 1; exercise
            # the actual noncanonical wire input rather than normalizing it here.
            inputs["raw_intent"] = json.dumps(
                intent, sort_keys=True, separators=(",", ":")
            ).encode()
    elif case == "nonfinite":
        inputs["raw_intent"] = b'{"private-marker":NaN}'
    else:
        inputs["raw_intent"] = (
            b'{"application_project_id":"private-marker",' + inputs["raw_intent"][1:]
        )
    if case not in {"nonfinite", "duplicate_key", "float_integer"}:
        replace_intent(inputs, intent)
    with pytest.raises(ValueError) as error:
        check(inputs)
    assert "private-marker" not in str(error.value)


@pytest.mark.parametrize("case", ["foreign_scope", "duplicate_identity"])
def test_native_selection_keeps_existing_exact_scope_and_identity_checks(inputs, case):
    intent = json.loads(inputs["raw_intent"])
    tenant, project, environment = inputs["scope"]
    binding = {
        "tenant_id": tenant,
        "application_project_id": project,
        "environment_id": environment,
        "resource_kind": "repository_binding",
        "resource_id": "declared-repository",
        "revision": 1,
        "configuration_digest": "a" * 64,
    }
    if case == "foreign_scope":
        binding["tenant_id"] = "foreign-tenant"
        rows = [binding]
    else:
        rows = [binding, {**binding, "revision": 2}]
    intent["selection"]["native_resource_revisions"] = rows
    replace_intent(inputs, intent)
    with pytest.raises(ValueError, match=r"^native_review_(scope|duplicate)$"):
        _change_selection(inputs["raw_intent"], scope=inputs["scope"], schema=inputs["schema"])


@pytest.mark.parametrize("field", ["raw_manifest", "raw_payload"])
def test_changed_retained_bytes_cannot_keep_old_authenticated_digest(inputs, field):
    value = json.loads(inputs[field])
    if field == "raw_manifest":
        value["release_id"] += "-changed"
    else:
        value["metadata"]["name"] += "-changed"
    inputs[field] = canonical_json(value)
    with pytest.raises(ValueError, match="^configuration_change_intent_digest$"):
        check(inputs)


@pytest.mark.parametrize(
    "case", ["unlinked_registry", "inner", "profile_inner", "carrier", "duplicate_carrier"]
)
def test_hash_consistent_substitutions_still_require_all_registry_joins(inputs, case):
    profile = json.loads(inputs["raw_payload"])
    registry = json.loads(inputs["raw_registry"])
    manifest = json.loads(inputs["raw_manifest"])
    carrier = manifest["artifacts"][-1]
    if case == "unlinked_registry":
        registry["signature_ref"] = "changed-signature-reference"
        inputs["raw_registry"] = canonical_json(registry)
    elif case == "inner":
        registry["digest"] = "b" * 64
        inputs["raw_registry"] = canonical_json(registry)
        carrier["digest"] = sha(inputs["raw_registry"])
    elif case == "profile_inner":
        profile["spec"]["policy_bundle_digest"] = "b" * 64
        repin_payload(inputs, profile)
    elif case == "carrier":
        carrier["catalog_id"] = "schema:aep-schema"
    else:
        manifest["artifacts"].append({**carrier, "artifact_id": "second-registry"})
    repin_manifest(inputs, manifest)
    with pytest.raises(ValueError, match=r"^configuration_references_(carrier|digest)$"):
        check(inputs)


@pytest.mark.parametrize("case", ["missing", "environment", "duplicate"])
def test_requested_repository_must_resolve_uniquely_in_the_retained_base(inputs, case):
    profile = json.loads(inputs["raw_payload"])
    rows = profile["spec"]["configuration_repositories"]
    if case == "missing":
        rows[0]["binding_id"] = "another-repository"
    elif case == "environment":
        rows[0]["environment_id"] = "another-environment"
    else:
        rows.append({**rows[0], "target_branch": "different-branch"})
    repin_payload(inputs, profile)
    with pytest.raises(ValueError, match=r"^configuration_change_intent_(pins|duplicate)$"):
        check(inputs)
