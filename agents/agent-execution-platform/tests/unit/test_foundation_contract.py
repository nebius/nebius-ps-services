"""Independent W-01-C1 foundation assertions, authored before implementation.

Source contracts: channels-and-public-api.md, TenantBudgetPolicy and the
locked foundation interfaces. Missing modules are the declared initial red.
"""

import copy
import hashlib
import importlib
import json
from pathlib import Path

import pytest

CONTRACTS = Path(__file__).resolve().parents[2] / "docs" / "contracts"
DIMENSIONS = (
    "tokens",
    "tool_calls",
    "cost_microunits",
    "execution_cpu_millicores",
    "execution_memory_bytes",
    "execution_pods",
)


def budget_policy():
    return {
        "policy_id": "fixture-budget",
        "revision": 1,
        "deployment_id": "fixture-deployment",
        "tenant_id": "fixture-tenant",
        "window_id": "fixture-window",
        "dimensions": [
            {
                "dimension": dimension,
                "tenant_limit": 100,
                "domain_allocations": {
                    "application_db": 100 if dimension.startswith("execution_") else 60,
                    "knowledge_db": 0 if dimension.startswith("execution_") else 20,
                    "memory_db": 0 if dimension.startswith("execution_") else 20,
                },
            }
            for dimension in DIMENSIONS
        ],
    }


def test_frozen_backend_entrypoints_exist():
    api = importlib.import_module("ai_support.api")
    migrations = importlib.import_module("ai_support.db.migrate")
    assert callable(api.create_app)
    assert callable(migrations.migrate)


def test_canonical_json_matches_rfc8785_number_and_property_order():
    canonical = importlib.import_module("ai_support.contracts").canonical_json
    assert canonical({"z": 1.0, "a": -0.0, "n": 1e-7}) == b'{"a":0,"n":1e-7,"z":1}'
    # RFC 8785 sorts property names by UTF-16 code units, not Unicode codepoints.
    assert canonical({"\ue000": 2, "\U0001f600": 1}) == '{"😀":1,"\ue000":2}'.encode()
    assert canonical({"a": None}) != canonical({})
    assert canonical({"a": [2, 1]}) != canonical({"a": [1, 2]})


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -float("inf"), "\ud800"])
def test_canonical_json_rejects_unsupported_values(value):
    canonical = importlib.import_module("ai_support.contracts").canonical_json
    with pytest.raises(ValueError):
        canonical({"value": value})


def test_contract_registry_enforces_source_schema_without_coercion():
    registry = importlib.import_module("ai_support.contracts").ContractRegistry(CONTRACTS)
    valid = budget_policy()
    assert registry.validate("TenantBudgetPolicy", valid) == valid
    assert registry.validate("AccessProjectCreate", {"display_name": "Fixture"}) == {
        "display_name": "Fixture"
    }
    for revision in (True, "1", -1):
        with pytest.raises(ValueError):
            registry.validate("TenantBudgetPolicy", {**valid, "revision": revision})
    for value in ({"display_name": "Fixture", "tenant_id": "injected"}, {"display_name": ""}):
        with pytest.raises(ValueError):
            registry.validate("AccessProjectCreate", value)
    with pytest.raises(ValueError):
        registry.validate("MissingDefinition", {})


def test_budget_compilation_preserves_policy_and_exact_content_binding():
    contracts = importlib.import_module("ai_support.contracts")
    compile_budget = importlib.import_module("ai_support.configuration").compile_tenant_budget
    policy = budget_policy()
    original = copy.deepcopy(policy)
    compiled = compile_budget(policy)
    assert policy == original
    assert compiled["revision"] == policy["revision"]
    assert compiled["policy_sha256"] == hashlib.sha256(contracts.canonical_json(policy)).hexdigest()
    revised = {**policy, "revision": 2}
    assert compile_budget(revised)["policy_sha256"] != compiled["policy_sha256"]


@pytest.mark.parametrize(
    "case",
    [
        "missing_dimension",
        "duplicate_dimension",
        "overallocated",
        "boolean",
        "unbounded",
        "execution_in_knowledge",
        "unknown_domain",
        "unknown_field",
    ],
)
def test_budget_compilation_rejects_invalid_allocations(case):
    compile_budget = importlib.import_module("ai_support.configuration").compile_tenant_budget
    policy = budget_policy()
    if case == "missing_dimension":
        policy["dimensions"].pop()
    elif case == "duplicate_dimension":
        policy["dimensions"][-1] = copy.deepcopy(policy["dimensions"][0])
    elif case == "overallocated":
        policy["dimensions"][0]["domain_allocations"]["application_db"] = 101
    elif case == "boolean":
        policy["dimensions"][0]["tenant_limit"] = True
    elif case == "unbounded":
        policy["dimensions"][0]["tenant_limit"] = None
    elif case == "execution_in_knowledge":
        policy["dimensions"][-1]["domain_allocations"] = {
            "application_db": 99,
            "knowledge_db": 1,
            "memory_db": 0,
        }
    elif case == "unknown_domain":
        policy["dimensions"][0]["domain_allocations"]["other"] = 0
    else:
        policy["reset_spend"] = True
    with pytest.raises(ValueError):
        compile_budget(policy)


def test_canonical_schema_files_are_the_registry_authority():
    # This oracle reads the supplied schema independently of product output.
    schema = json.loads((CONTRACTS / "schemas" / "domain.schema.json").read_text())
    definition = schema["$defs"]["TenantBudgetPolicy"]
    assert definition["additionalProperties"] is False
    assert set(definition["required"]) == set(budget_policy())


def role_inputs():
    return (
        json.loads((CONTRACTS / "capabilities.json").read_text()),
        json.loads((CONTRACTS / "support-agent-skills/catalog.json").read_text()),
    )


def test_role_compiler_computes_required_closure_without_executable_amplification():
    compile_roles = importlib.import_module("ai_support.configuration").compile_role_catalog
    capabilities, catalog = role_inputs()
    compiled = compile_roles(capabilities, catalog)
    skills = {s["skill_id"]: s for s in capabilities["skills"]}
    result = {r["role_id"]: r for r in compiled["roles"]}
    assert set(result) == {r["role_id"] for r in catalog["roles"]}
    for role in catalog["roles"]:
        closure = set(role["required_skills"])
        while True:
            expanded = closure | {
                dependency
                for skill in closure
                for dependency in skills[skill]["depends_on_skill_ids"]
            }
            if expanded == closure:
                break
            closure = expanded
        actual = result[role["role_id"]]
        assert set(actual["required_skill_ids"]) == closure
        assert set(actual["tool_profile_ids"]) == set(role["tool_profiles"])
        assert actual["executable_skill_ids"] == []
    assert compiled["qualified_for_runtime"] is False


@pytest.mark.parametrize(
    "case",
    [
        "duplicate_skill",
        "duplicate_role",
        "duplicate_path",
        "cycle",
        "missing_required",
        "unknown_tool_profile",
        "escaping_entrypoint",
        "executable_amplification",
    ],
)
def test_role_compiler_rejects_ambiguous_or_expanding_catalogs(case):
    compile_roles = importlib.import_module("ai_support.configuration").compile_role_catalog
    capabilities, catalog = role_inputs()
    if case == "duplicate_skill":
        capabilities["skills"].append(copy.deepcopy(capabilities["skills"][0]))
    elif case == "duplicate_role":
        catalog["roles"].append(copy.deepcopy(catalog["roles"][0]))
    elif case == "duplicate_path":
        capabilities["skills"][1]["entrypoint"] = capabilities["skills"][0]["entrypoint"]
    elif case == "cycle":
        capabilities["skills"][0]["depends_on_skill_ids"] = [capabilities["skills"][0]["skill_id"]]
    elif case == "missing_required":
        catalog["roles"][0]["required_skills"].append("missing-required")
    elif case == "unknown_tool_profile":
        catalog["roles"][0]["tool_profiles"].append("unreviewed-execution")
    elif case == "escaping_entrypoint":
        capabilities["skills"][0]["entrypoint"] = "../outside/SKILL.md"
    else:
        capabilities["skills"][0]["content_kind"] = "executable"
    with pytest.raises(ValueError):
        compile_roles(capabilities, catalog)


def test_missing_optional_skill_does_not_expand_required_closure():
    compile_roles = importlib.import_module("ai_support.configuration").compile_role_catalog
    capabilities, catalog = role_inputs()
    catalog["roles"][0]["optional_skills"].append("not-installed-optional")
    result = compile_roles(capabilities, catalog)
    assert "not-installed-optional" not in result["roles"][0]["required_skill_ids"]


@pytest.mark.parametrize(
    "case",
    [
        "valid",
        "file_digest",
        "manifest_tamper",
        "signature",
        "path_escape",
        "untrusted_key",
        "symlink",
        "executable_mode",
    ],
)
def test_release_artifact_binding_requires_actual_signature_and_exact_bytes(tmp_path, case):
    module = importlib.import_module("ai_support.configuration")
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa

    data = b"# Fixture instructions\n\nRead evidence; no executable authority.\n"
    (tmp_path / "SKILL.md").write_bytes(data)
    fixtures = json.loads((CONTRACTS / "fixtures/domain.json").read_text())["fixtures"]
    release = copy.deepcopy(
        next(x["value"] for x in fixtures if x["name"] == "ReleaseManifest-valid")
    )
    artifact = copy.deepcopy(release["artifacts"][0])
    artifact.update(
        artifact_id="fixture-skill",
        catalog_id="fixture-skill",
        name="fixture-skill",
        kind="skill_bundle",
        digest=hashlib.sha256(data).hexdigest(),
        transport="https",
        digest_kind="blob",
        repository="https://example.invalid/SKILL.md",
        platforms=[],
    )
    artifact.pop("archive_digest", None)
    for evidence in artifact["evidence"]:
        evidence["subject_digest"] = artifact["digest"]
    release["artifacts"] = [artifact]
    canonical = json.dumps(release, sort_keys=True, separators=(",", ":")).encode()
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    signature = key.sign(
        canonical, padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=32), hashes.SHA256()
    )
    public_key = key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    relative = "SKILL.md"
    if case == "file_digest":
        (tmp_path / relative).write_bytes(data + b"changed")
    elif case == "manifest_tamper":
        release["release_id"] += "-changed"
    elif case == "signature":
        signature = bytes([signature[0] ^ 1]) + signature[1:]
    elif case == "path_escape":
        relative = "../SKILL.md"
    elif case == "symlink":
        (tmp_path / "alias.md").symlink_to(tmp_path / relative)
        relative = "alias.md"
    elif case == "executable_mode":
        (tmp_path / relative).chmod(0o700)
    elif case == "untrusted_key":
        public_key = (
            rsa.generate_private_key(public_exponent=65537, key_size=2048)
            .public_key()
            .public_bytes(
                serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
            )
        )
    arguments = dict(
        artifact_root=tmp_path,
        relative_path=relative,
        release_manifest=release,
        artifact_id="fixture-skill",
        signature=signature,
        public_key_pem=public_key,
    )
    if case == "valid":
        result = module.verify_role_artifact(**arguments)
        assert result["artifact_digest"] == hashlib.sha256(data).hexdigest()
        assert result["release_id"] == release["release_id"]
    else:
        with pytest.raises(ValueError):
            module.verify_role_artifact(**arguments)


def tool_definition():
    return {
        "tool_id": "fixture-read",
        "version": "1",
        "kind": "domain",
        "server_id": None,
        "name": "fixture.read",
        "metadata": {
            "owner": "fixture",
            "source_commit": None,
            "license": "Apache-2.0",
            "provenance_ref": "fixture-only",
            "compatibility_evidence_ids": ["fixture-not-qualified"],
            "evaluation_evidence_ids": ["fixture-not-qualified"],
            "revocation_key": "fixture",
        },
        "input_schema_artifact_id": "input",
        "input_schema_digest": "a" * 64,
        "output_schema_artifact_id": "output",
        "output_schema_digest": "b" * 64,
        "model_metadata_artifact_id": "metadata",
        "model_metadata_digest": "c" * 64,
        "effect_class": "passive_read",
        "authorization_policy_id": "fixture-policy",
        "execution_route_id": "fixture-route",
        "action_template_id": None,
        "limits": {"deadline_seconds": 10, "max_output_bytes": 4096, "max_concurrency": 1},
    }


def test_tool_compiler_rejects_duplicate_native_names_and_ids():
    compiler = importlib.import_module("ai_support.configuration").compile_tool_definitions
    first = tool_definition()
    assert compiler([first])["qualified_for_runtime"] is False
    for second in (copy.deepcopy(first), {**first, "tool_id": "different-id"}):
        with pytest.raises(ValueError):
            compiler([first, second])
    with pytest.raises(ValueError):
        compiler([{**first, "effect_class": "effect"}])
