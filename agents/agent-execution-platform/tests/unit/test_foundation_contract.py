"""Independent W-01-C1 foundation assertions, authored before implementation.

Source contracts: channels-and-public-api.md, TenantBudgetPolicy and the
locked foundation interfaces. Missing modules are the declared initial red.
"""

import copy
import hashlib
import importlib
import json
import threading
from pathlib import Path

import pytest

CONTRACTS = Path(__file__).resolve().parents[2] / "docs" / "contracts"
DIMENSIONS = (
    "tokens",
    "tool_calls",
    "model_calls",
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


@pytest.mark.parametrize("principal_type", ["tenant_user", "local_operator"])
def test_session_tenant_slug_is_required_and_matches_principal_variant(principal_type):
    registry = importlib.import_module("ai_support.contracts").ContractRegistry(CONTRACTS)
    fixtures = json.loads((CONTRACTS / "fixtures/domain.json").read_text())["fixtures"]
    value = copy.deepcopy(
        next(row["value"] for row in fixtures if row["name"] == "SessionView-valid")
    )
    value["principal_type"] = principal_type
    if principal_type == "local_operator":
        value.update(
            tenant_id=None,
            tenant_slug=None,
            tenant_display_name=None,
            authentication_method="local_password_mfa",
            access_state="platform",
            identity_provider_id=None,
            project_permissions=None,
        )
    else:
        assert value["tenant_slug"] != value["tenant_id"]
    assert registry.validate("SessionView", value) == value
    missing = copy.deepcopy(value)
    del missing["tenant_slug"]
    with pytest.raises(ValueError):
        registry.validate("SessionView", missing)
    for slug in [None, "", "Bad slug"] if principal_type == "tenant_user" else ["tenant-slug"]:
        with pytest.raises(ValueError):
            registry.validate("SessionView", {**value, "tenant_slug": slug})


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


def role_artifact_inputs(tmp_path):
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
    raw = json.dumps(release, indent=2).encode()
    return {
        "artifact_root": tmp_path,
        "relative_path": "SKILL.md",
        "raw_manifest": raw,
        "artifact_id": "fixture-skill",
        "detached_signature": {"unit_only": "supplied metadata"},
        "trust_policy": {"unit_only": "independent policy"},
        "public_key_pem": b"unit-only public key input",
        "bundle_bytes": b"unit-only bundle input",
        "cosign_executable": tmp_path / "unit-only-verifier",
    }


@pytest.mark.parametrize(
    "case",
    [
        "valid",
        "file_digest",
        "path_escape",
        "symlink",
        "executable_mode",
        "wrong_kind",
        "unknown_artifact",
        "oversize",
    ],
)
def test_role_file_consumer_controls_after_unit_only_verified_seam(tmp_path, monkeypatch, case):
    """The seam isolates local-file controls; this test is not signature proof."""
    from types import SimpleNamespace

    module = importlib.import_module("ai_support.configuration")
    arguments = role_artifact_inputs(tmp_path)
    original_raw = arguments["raw_manifest"]
    seen = []
    cancel_event = threading.Event()

    def unit_only_verified_manifest(**supplied):
        seen.append(supplied)
        return SimpleNamespace(
            manifest_bytes=supplied["raw_manifest"],
            manifest_sha256=hashlib.sha256(supplied["raw_manifest"]).hexdigest(),
        )

    monkeypatch.setattr(module, "verify_release_manifest", unit_only_verified_manifest)
    if case == "file_digest":
        (tmp_path / "SKILL.md").write_bytes(b"changed")
    elif case == "path_escape":
        arguments["relative_path"] = "../SKILL.md"
    elif case == "symlink":
        (tmp_path / "alias.md").symlink_to(tmp_path / "SKILL.md")
        arguments["relative_path"] = "alias.md"
    elif case == "executable_mode":
        (tmp_path / "SKILL.md").chmod(0o700)
    elif case == "wrong_kind":
        value = json.loads(original_raw)
        value["artifacts"][0]["kind"] = "image"
        arguments["raw_manifest"] = json.dumps(value, indent=2).encode()
    elif case == "unknown_artifact":
        arguments["artifact_id"] = "missing"
    elif case == "oversize":
        (tmp_path / "SKILL.md").write_bytes(b"x" * (4 * 1024 * 1024 + 1))
    if case == "valid":
        result = module.verify_role_artifact(**arguments, cancel_event=cancel_event)
        assert (
            result["artifact_digest"]
            == hashlib.sha256((tmp_path / "SKILL.md").read_bytes()).hexdigest()
        )
        assert result["release_id"] == json.loads(original_raw)["release_id"]
        assert result["manifest_sha256"] == hashlib.sha256(original_raw).hexdigest()
        assert result["qualified_for_runtime"] is False
    else:
        with pytest.raises(ValueError):
            module.verify_role_artifact(**arguments, cancel_event=cancel_event)
    expected = {
        key: value
        for key, value in arguments.items()
        if key not in {"artifact_root", "relative_path", "artifact_id"}
    }
    assert len(seen) == 1 and seen[0].pop("cancel_event") is cancel_event
    assert seen == [expected]
    assert seen[0]["raw_manifest"] is arguments["raw_manifest"]


@pytest.mark.parametrize(
    "case",
    ["policy_missing", "key_revoked", "bundle_missing", "descriptor_missing", "manifest_changed"],
)
def test_role_artifact_requires_canonical_trust_before_file_access(tmp_path, case):
    module = importlib.import_module("ai_support.configuration")
    arguments = role_artifact_inputs(tmp_path)
    corpus = CONTRACTS.parents[1] / "deployment/tests/fixtures/slice008/crypto"
    raw = (corpus / "original-manifest.json").read_bytes()
    bundle = (corpus / "manifest.sigstore.json").read_bytes()
    arguments.update(
        raw_manifest=raw,
        bundle_bytes=bundle,
        public_key_pem=(corpus / "manifest-public.pem").read_bytes(),
        trust_policy=json.loads((corpus / "manifest.policy.json").read_text()),
        detached_signature={
            "manifest_digest": hashlib.sha256(raw).hexdigest(),
            "bundle_digest": hashlib.sha256(bundle).hexdigest(),
            "signer_identity": "fixture-release",
            "bundle_url": "https://evidence.example.invalid/manifest.sigstore.json",
        },
        artifact_root=tmp_path / "missing-root",
    )
    if case == "policy_missing":
        del arguments["trust_policy"]
        with pytest.raises(TypeError):
            module.verify_role_artifact(**arguments, cancel_event=threading.Event())
        return
    if case == "key_revoked":
        arguments["trust_policy"]["trusted_keys"][0]["public_key_digest"] = "0" * 64
        error = "release_trust_policy"
    elif case == "bundle_missing":
        arguments["bundle_bytes"] = b""
        error = "release_binding"
    elif case == "descriptor_missing":
        arguments["detached_signature"] = {}
        error = "release_schema"
    else:
        arguments["raw_manifest"] += b"\n"
        error = "release_binding"
    with pytest.raises(ValueError, match=error):
        module.verify_role_artifact(**arguments, cancel_event=threading.Event())


def test_role_artifact_rejects_obsolete_mapping_and_raw_signature_interface(tmp_path):
    module = importlib.import_module("ai_support.configuration")
    arguments = role_artifact_inputs(tmp_path)
    arguments["release_manifest"] = json.loads(arguments.pop("raw_manifest"))
    arguments["signature"] = b"obsolete raw signature"
    with pytest.raises(TypeError):
        module.verify_role_artifact(**arguments, cancel_event=threading.Event())


def test_role_artifact_composes_real_cosign_verification(tmp_path):
    """Fresh local signing setup and actual consumer verification; no mocked trust."""
    import os
    import platform
    import secrets
    import subprocess
    import tempfile

    from cryptography.hazmat.primitives import serialization

    executable = os.environ.get("AEP_COSIGN_EXECUTABLE")
    if not executable:
        pytest.skip("Set AEP_COSIGN_EXECUTABLE for actual composed signature proof")
    expected = {
        ("Darwin", "arm64"): "0ce6045c42e9f21427b3a8b70d54b130ca35cdd88a38358cc303fc6fec7366ba",
        ("Linux", "x86_64"): "318a99ade4156a0c4113aa983b46c0a0830fa7896a096c63121ee47b610a94c6",
    }.get((platform.system(), platform.machine()))
    tool_bytes = Path(executable).read_bytes()
    assert hashlib.sha256(tool_bytes).hexdigest() == expected
    arguments = role_artifact_inputs(tmp_path)
    with tempfile.TemporaryDirectory(prefix="aep-role-signing-") as directory:
        root = Path(directory)
        tool = root / "cosign"
        tool.write_bytes(tool_bytes)
        tool.chmod(0o500)
        environment = {
            "HOME": str(root),
            "TMPDIR": str(root),
            "PATH": "/usr/bin:/bin",
            "COSIGN_PASSWORD": secrets.token_urlsafe(32),
        }

        def signing_setup(*command):
            result = subprocess.run(
                [str(tool), *command],
                cwd=root,
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=30,
                check=False,
            )
            if result.returncode:
                raise RuntimeError("Native role signing fixture setup failed")

        try:
            signing_setup("generate-key-pair", "--output-key-prefix", str(root / "signer"))
            assert (root / "signer.key").stat().st_mode & 0o077 == 0
            source = root / "manifest.json"
            source.write_bytes(arguments["raw_manifest"])
            source.chmod(0o600)
            config = root / "signing-config.json"
            config.write_text(
                json.dumps(
                    {
                        "mediaType": "application/vnd.dev.sigstore.signingconfig.v0.2+json",
                        "rekorTlogConfig": {},
                        "tsaConfig": {},
                    }
                )
            )
            config.chmod(0o600)
            signing_setup(
                "sign-blob",
                "--key",
                str(root / "signer.key"),
                "--signing-config",
                str(config),
                "--bundle",
                str(root / "bundle.json"),
                "--yes",
                str(source),
            )
            public_pem = (root / "signer.pub").read_bytes()
            public_der = serialization.load_pem_public_key(public_pem).public_bytes(
                serialization.Encoding.DER,
                serialization.PublicFormat.SubjectPublicKeyInfo,
            )
            bundle = (root / "bundle.json").read_bytes()
        finally:
            environment.clear()
    assert not root.exists()
    signer = json.loads(arguments["raw_manifest"])["signer_identity"]
    arguments.update(
        public_key_pem=public_pem,
        bundle_bytes=bundle,
        cosign_executable=Path(executable),
        trust_policy={
            "trusted_keys": [
                {
                    "signer_identity": signer,
                    "public_key_digest": hashlib.sha256(public_der).hexdigest(),
                }
            ]
        },
        detached_signature={
            "manifest_digest": hashlib.sha256(arguments["raw_manifest"]).hexdigest(),
            "bundle_digest": hashlib.sha256(bundle).hexdigest(),
            "signer_identity": signer,
            "bundle_url": "https://evidence.example.invalid/role.sigstore.json",
        },
    )
    consumer = importlib.import_module("ai_support.configuration").verify_role_artifact
    result = consumer(**arguments, cancel_event=threading.Event())
    assert (
        result["artifact_digest"]
        == hashlib.sha256((tmp_path / "SKILL.md").read_bytes()).hexdigest()
    )
    assert result["manifest_sha256"] == hashlib.sha256(arguments["raw_manifest"]).hexdigest()
    assert result["qualified_for_runtime"] is False
    (tmp_path / "SKILL.md").write_bytes(b"changed after signing")
    with pytest.raises(ValueError, match="Artifact digest differs"):
        consumer(**arguments, cancel_event=threading.Event())
    arguments["trust_policy"]["trusted_keys"][0]["public_key_digest"] = "0" * 64
    with pytest.raises(ValueError, match="release_trust_policy"):
        consumer(**arguments, cancel_event=threading.Event())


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


@pytest.mark.parametrize("second_server", ["other-server", None])
def test_tool_compiler_allows_equal_names_in_distinct_server_namespaces(second_server):
    compiler = importlib.import_module("ai_support.configuration").compile_tool_definitions
    first = {**tool_definition(), "kind": "mcp", "server_id": "first-server"}
    second = {
        **tool_definition(),
        "tool_id": "second-tool",
        "kind": "mcp" if second_server else "domain",
        "server_id": second_server,
    }
    result = compiler([first, second])
    assert result == {"tools": [first, second], "qualified_for_runtime": False}


def test_tool_compiler_rejects_duplicate_names_within_one_mcp_server():
    compiler = importlib.import_module("ai_support.configuration").compile_tool_definitions
    first = {**tool_definition(), "kind": "mcp", "server_id": "same-server"}
    with pytest.raises(ValueError):
        compiler([first, {**first, "tool_id": "second-tool"}])


def test_tool_compiler_keeps_tool_ids_unique_across_server_namespaces():
    compiler = importlib.import_module("ai_support.configuration").compile_tool_definitions
    first = {**tool_definition(), "kind": "mcp", "server_id": "first-server"}
    with pytest.raises(ValueError):
        compiler([first, {**first, "server_id": "second-server"}])
