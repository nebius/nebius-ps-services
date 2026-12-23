"""Repository input contracts; these checks grant no execution or source rights."""

import json
import subprocess
from copy import deepcopy
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from ai_support.contracts import ContractRegistry

PROJECT = Path(__file__).resolve().parents[2]
EXAMPLES = json.loads((PROJECT / "tests/fixtures/repository_workspaces.json").read_bytes())
SCHEMA_PATHS = (
    "docs/contracts/schemas/domain.schema.json",
    "src/ai_support/data/schemas/domain.schema.json",
    "deployment/src/aep_deployment/data/domain.schema.json",
)


@pytest.fixture(scope="module")
def registry():
    return ContractRegistry()


def example(name, **changes):
    return {**deepcopy(EXAMPLES[name]), **changes}


def test_mirrors_and_generated_definitions_agree():
    schemas = [json.loads((PROJECT / path).read_bytes()) for path in SCHEMA_PATHS]
    assert schemas[0] == schemas[1] == schemas[2]
    generated = json.loads(
        (PROJECT / "frontend/src/lib/generated/runtime.schema.json").read_bytes()
    )
    names = {
        "RunCreate",
        "RunRepositorySelection",
        "RepositorySourceRef",
        "RepositoryTargetRef",
        "RepositoryResolveRequest",
        "RepositoryResolveResponse",
        "RepositoryManifestEntry",
        "RepositoryManifest",
        "RepositoryCheckout",
        "TaskAssignment",
        "RepositoryTaskResult",
        "RepositoryIntegration",
    }
    for name in names:
        Draft202012Validator.check_schema({**schemas[0], "$ref": "#/$defs/" + name})
        assert generated["$defs"][name] == schemas[0]["$defs"][name]


@pytest.mark.parametrize("count", [None, 1, 16])
def test_omission_and_bounded_unique_selections(registry, count):
    value = example("run")
    if count is not None:
        value["repositories"] = [
            example("selection", repository_id=f"repo-{i}") for i in range(count)
        ]
    before = deepcopy(value)
    assert registry.validate("RunCreate", value) is value
    assert value == before
    assert ("repositories" in value) == (count is not None)


@pytest.mark.parametrize(
    "selections",
    [
        [],
        None,
        [EXAMPLES["selection"]] * 2,
        [example("selection"), example("selection", base_ref="refs/tags/v1")],
        [example("selection", repository_id=f"repo-{i}") for i in range(17)],
    ],
)
def test_invalid_collection(registry, selections):
    with pytest.raises(ValueError):
        registry.validate("RunCreate", example("run", repositories=selections))


@pytest.mark.parametrize("revision", [0, -1, True, "1", 1.5, 9007199254740992])
def test_invalid_revision(registry, revision):
    with pytest.raises(ValueError):
        registry.validate(
            "RunRepositorySelection", example("selection", repository_revision=revision)
        )


@pytest.mark.parametrize(
    "ref",
    [
        "HEAD",
        "main",
        "refs/remotes/origin/main",
        "refs/heads/",
        "refs/heads/a..b",
        "refs/heads/.a",
        "refs/heads/a/.b",
        "refs/heads/a.lock/b",
        "refs/heads/a.lock",
        "refs/heads/a//b",
        "refs/heads/a/",
        "refs/heads/a.",
        "refs/heads/a@{b",
        "refs/heads/a b",
        "refs/heads/a~1",
        "refs/heads/a^",
        "refs/heads/a:b",
        "refs/heads/a?b",
        "refs/heads/a*b",
        "refs/heads/a[b",
        "refs/heads/a\\b",
        "refs/heads/a\n",
        "refs/heads/a\x7f",
        "refs/heads/" + "a" * 512,
    ],
)
def test_nonliteral_or_invalid_ref(registry, ref):
    with pytest.raises(ValueError):
        registry.validate("RunRepositorySelection", example("selection", base_ref=ref))


@pytest.mark.parametrize(
    "ref",
    [
        "refs/heads/main",
        "refs/tags/v1.2",
        "refs/heads/team/a-b_1",
        "refs/heads/a@b",
        "refs/heads/é",
        "refs/heads/-leading",
        "refs/heads/a\u2028b",
        "refs/heads/a\u2029b",
    ],
)
def test_qualified_git_ref_spelling(registry, ref):
    subprocess.run(["git", "check-ref-format", ref], check=True, capture_output=True)
    registry.validate("RunRepositorySelection", example("selection", base_ref=ref))


@pytest.mark.parametrize(
    "changes",
    [
        {"target_ref": "refs/heads/main"},
        {"expected_target_commit": "c" * 40},
        {"mode": "propose_changes"},
        {
            "mode": "propose_changes",
            "target_ref": "refs/tags/v1",
            "expected_target_commit": "c" * 40,
        },
        {"mode": "propose_changes", "target_ref": "refs/heads/main"},
        {"expected_base_commit": "A" * 40},
        {"expected_base_commit": "b" * 39},
        {"expected_base_commit": "g" * 40},
        {"credential": "forged"},
        {"mode": "write"},
    ],
)
def test_selection_mode_objects_and_closed_shape(registry, changes):
    with pytest.raises(ValueError):
        registry.validate("RunRepositorySelection", example("selection", **changes))


@pytest.mark.parametrize("object_format,width", [("sha1", 40), ("sha256", 64)])
def test_object_format_binds_all_observed_and_expected_ids(registry, object_format, width):
    selection = example(
        "selection",
        expected_base_commit="b" * width,
        mode="propose_changes",
        target_ref="refs/heads/main",
        expected_target_commit="d" * width,
    )
    entry = example(
        "entry",
        selection=selection,
        object_format=object_format,
        base_commit="b" * width,
        base_tree="c" * width,
        target_commit="d" * width,
    )
    registry.validate("RepositoryManifestEntry", entry)
    registry.validate("RepositoryManifest", example("manifest", entries=[entry]))
    other_width = 64 if width == 40 else 40
    for field in ("base_commit", "base_tree", "target_commit"):
        with pytest.raises(ValueError):
            registry.validate("RepositoryManifestEntry", {**entry, field: "a" * other_width})
    for field in ("expected_base_commit", "expected_target_commit"):
        with pytest.raises(ValueError):
            registry.validate(
                "RepositoryManifestEntry",
                {**entry, "selection": {**selection, field: "a" * other_width}},
            )


def test_manifest_duplicate_ids_and_moved_ref_rejected(registry):
    first = example("entry")
    second = example("entry", selection=example("selection", base_ref="refs/tags/v1"))
    with pytest.raises(ValueError, match="Duplicate"):
        registry.validate("RepositoryManifest", example("manifest", entries=[first, second]))
    with pytest.raises(ValueError, match="expectation"):
        registry.validate("RepositoryManifestEntry", example("entry", base_commit="d" * 40))


@pytest.mark.parametrize("field", list(EXAMPLES["checkout"]))
def test_checkout_requires_complete_attempt_binding(registry, field):
    value = example("checkout")
    del value[field]
    with pytest.raises(ValueError):
        registry.validate("RepositoryCheckout", value)


@pytest.mark.parametrize(
    "definition,key", [("RepositoryManifest", "manifest"), ("RepositoryCheckout", "checkout")]
)
@pytest.mark.parametrize("field", ["path", "token", "private_log", "credentials"])
def test_internal_contracts_do_not_expose_paths_or_secrets(registry, definition, key, field):
    value = example(key)
    registry.validate(definition, value)
    with pytest.raises(ValueError):
        registry.validate(definition, {**value, field: "forged"})


def test_result_and_integration_require_joins(registry):
    schema = registry.schema["$defs"]
    assert "checkout_id" in schema["RepositoryTaskResult"]["required"]
    assert "repository_manifest_id" in schema["RepositoryIntegration"]["required"]
    fixtures = json.loads((PROJECT / "docs/contracts/fixtures/distributed.json").read_bytes())
    for case in fixtures["schemas"]:
        if case["definition"] == "RepositoryTaskResult" and case["valid"]:
            registry.validate(case["definition"], case["value"])
            value = deepcopy(case["value"])
            del value["checkout_id"]
            with pytest.raises(ValueError):
                registry.validate(case["definition"], value)


def test_resolve_is_read_only_scoped_observation():
    document = json.loads((PROJECT / "docs/contracts/openapi.json").read_bytes())
    path = "/v1/tenants/{tenant_id}/projects/{application_project_id}/repositories/{repository_id}/resolve"
    operation = document["paths"][path]["post"]
    assert operation["x-read-only"] is True
    assert operation["x-access-permissions"] == ["project.repositories.read"]
    names = {p["name"] for p in operation["parameters"]}
    assert {
        "tenant_id",
        "application_project_id",
        "repository_id",
        "X-CSRF-Token",
        "X-AEP-Contract-Identity",
    } <= names
    assert "Idempotency-Key" not in names
    assert "200" in operation["responses"]
    assert not {"201", "202"} & operation["responses"].keys()
    access = (PROJECT / "docs/contracts/human-access.json").read_bytes()
    assert (PROJECT / "src/ai_support/data/current-human-access.json").read_bytes() == access
    mapping = next(
        row
        for row in json.loads(access)["api_operations"]
        if row["operation_id"] == "resolve_repository"
    )
    assert mapping["path"] == path and mapping["method"] == "post"
    assert mapping["permissions"] == operation["x-access-permissions"]
