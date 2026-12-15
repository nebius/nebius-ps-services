"""Selected declarations, never artifact or runtime qualification."""

import copy
import dataclasses
import hashlib
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from ai_support import configuration_artifacts as owner
from ai_support.configuration_references import (
    _check_configuration_references,
    _registry_correspondence,
)
from ai_support.contracts import canonical_json

ROOT = Path(__file__).resolve().parents[2]


def sha(value):
    return hashlib.sha256(value).hexdigest()


def reseal(profile, registry, carrier):
    registry["digest"] = sha(
        canonical_json({k: v for k, v in registry.items() if k not in {"digest", "signature_ref"}})
    )
    profile["spec"]["policy_bundle_digest"] = registry["digest"]
    carrier["digest"] = sha(canonical_json(registry))
    for evidence in carrier["evidence"]:
        evidence["subject_digest"] = carrier["digest"]


def documents():
    """Synthetic declarations; native consumers must independently sign them."""
    fixtures = json.loads((ROOT / "docs/contracts/fixtures/domain.json").read_text())["fixtures"]
    profile = next(r["value"] for r in fixtures if r["name"] == "DeploymentProfile-valid")
    # Schema examples do not claim reference closure. Supply the explicit service
    # for this positive graph; preserve the existing WIF-first and MCP-last rows.
    assert {row["binding_id"] for row in profile["spec"]["model_profiles"]} == {"synthetic-example"}
    profile["spec"]["services"].insert(
        -1,
        {
            "binding_id": "synthetic-example",
            "kind": "model",
            "endpoint": "https://model.example.invalid",
            "secret_refs": [],
            "scope_profile_id": "scope",
            "capability_profile_id": "capability",
            "residency": "region",
        },
    )
    registry = next(r["value"] for r in fixtures if r["name"] == "RegistryBundle-valid")
    manifest = json.loads(
        (ROOT / "deployment/tests/fixtures/slice008/crypto/original-manifest.json").read_bytes()
    )
    schema = next(r for r in manifest["artifacts"] if r["artifact_id"] == "schema:aep-schema")
    policy = next(r for r in manifest["artifacts"] if r["artifact_id"] == "policy:aep-policy")
    wires = {}
    for model in profile["spec"]["model_profiles"]:
        identity = "wire-" + model["protocol"]
        model["wire_contract_id"] = identity
        wires[identity] = {
            "wire_contract_id": identity,
            "protocol": model["protocol"],
            "request_schema_artifact_id": schema["artifact_id"],
            "request_schema_sha256": schema["digest"],
            "event_schema_artifact_id": schema["artifact_id"],
            "event_schema_sha256": schema["digest"],
            "schema_dialect": "json-schema-2020-12",
            "runtime_digest": "a" * 64,
            "provider_revision": model["provider_revision"],
            "supports_stable_request_id": False,
            "supports_remote_cancel": False,
            "evidence_record_id": "unqualified-synthetic-evidence",
            "execution_policy_artifact_id": policy["artifact_id"],
            "execution_policy_sha256": policy["digest"],
            "max_request_bytes": 1024,
            "max_response_events": 10,
            "max_response_bytes": 1024,
            "max_event_bytes": 1024,
            "max_argument_bytes": 512,
            "max_json_depth": 8,
        }
    registry["model_wire_contracts"] = list(wires.values())
    carrier = copy.deepcopy(policy)
    carrier.update(
        artifact_id="registry-v2", version="0.0.2", repository="https://example.invalid/registry"
    )
    manifest["artifacts"].append(carrier)
    reseal(profile, registry, carrier)
    return profile, registry, manifest


def arguments(profile, registry, manifest):
    return dict(
        profile_bytes=canonical_json(profile),
        raw_registry=canonical_json(registry),
        raw_manifest=canonical_json(manifest),
        schema_snapshot=owner._schemas(),
        expected_environment_id=profile["spec"]["configuration_repositories"][0]["environment_id"],
    )


def workload_identity_documents(case):
    """Unqualified declarations only; no adapter or evidence authority exists."""
    profile, registry, manifest = documents()
    spec = profile["spec"]
    binding = {
        "binding_id": "unresolved-identity",
        "adapter_profile": {"profile_id": "unresolved-adapter", "revision": 1, "digest": "b" * 64},
        "issuer": "https://example.invalid",
        "subject": "private-subject",
        "audience": "private-audience",
        "purpose": "read",
        "consumer_id": "private-consumer",
        "environment_id": spec["configuration_repositories"][0]["environment_id"],
        "configuration_artifact_id": "unresolved-private-configuration",
        "configuration_schema_digest": "c" * 64,
        "configuration_digest": "d" * 64,
        "revocation_validation": "offline_expiry",
        "qualification_evidence_ids": ["synthetic-not-qualification"],
    }
    spec["workload_identity_bindings"] = [] if case in {"empty", "dangling"} else [binding]
    if case == "duplicate_binding":
        spec["workload_identity_bindings"].append(copy.deepcopy(binding))
    elif case == "duplicate_service":
        spec["workload_identity_bindings"] = []
        spec["services"].append(copy.deepcopy(spec["services"][0]))
    elif case == "environment":
        binding["environment_id"] = "foreign-environment"
    if case in {"selected", "dangling", "mixed"}:
        service = spec["services"][0]
        service["workload_identity_binding_id"] = binding["binding_id"]
        service["secret_refs"] = []
        if case == "mixed":
            service["secret_refs"] = [
                {
                    "namespace_ref": "control",
                    "secret_name": "private-name",
                    "key": "private-key",
                    "consumer_id": "private-consumer",
                }
            ]
    return profile, registry, manifest


@pytest.mark.parametrize(
    ("case", "error"),
    [
        ("empty", None),
        ("duplicate_binding", "duplicate"),
        ("duplicate_service", "duplicate"),
        ("environment", "workload_identity_environment"),
        ("dangling", "workload_identity_binding"),
        ("mixed", "workload_identity_mixed_auth"),
        ("selected", "workload_identity_unresolved"),
        ("unused", "workload_identity_unresolved"),
    ],
)
def test_workload_identity_declaration_guard(case, error):
    inputs = arguments(*workload_identity_documents(case))
    before = copy.deepcopy(inputs)
    if error is None:
        result = _check_configuration_references(**inputs)
        assert result.qualified_for_runtime is False
        assert result.profile_sha256 == sha(inputs["profile_bytes"])
        assert not hasattr(result, "workload_identity_references")
    else:
        with pytest.raises(ValueError, match="^configuration_references_" + error + "$") as raised:
            _check_configuration_references(**inputs)
        assert raised.value.__cause__ is None
    assert inputs == before


@pytest.mark.parametrize("case", ["selected", "unused", "environment", "duplicate_binding"])
def test_unresolved_identity_controls_are_schema_valid(case):
    profile, _, _ = workload_identity_documents(case)
    schema = owner._schemas()[0]
    Draft202012Validator(
        {**schema, "$ref": "#/$defs/DeploymentProfile"}, format_checker=FormatChecker()
    ).validate(profile)


@pytest.fixture
def inputs():
    return arguments(*documents())


def test_exact_immutable_private_observations(inputs):
    before = copy.deepcopy(inputs)
    result = _check_configuration_references(**inputs)
    assert inputs == before
    assert result.registry_artifact_id == "registry-v2"
    assert result.registry_sha256 != result.registry_content_sha256
    for actual, content in [
        (result.registry_sha256, inputs["raw_registry"]),
        (result.profile_sha256, inputs["profile_bytes"]),
        (result.manifest_sha256, inputs["raw_manifest"]),
        (result.schema_sha256, inputs["schema_snapshot"][2]),
    ]:
        assert actual == sha(content)
    assert len(result.model_references) == 4 and len(result.artifact_references) == 6
    assert result.model_references == tuple(sorted(result.model_references))
    profile = json.loads(inputs["profile_bytes"])
    assert result.model_service_references == tuple(
        sorted((row["profile_id"], row["binding_id"]) for row in profile["spec"]["model_profiles"])
    )
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.model_service_references = ()
    assert result.artifact_references == tuple(sorted(result.artifact_references))
    assert (
        result.scope
        == "model-wire-mcp-artifact-access-workload-identity-and-native-review-declaration-guard"
        and result.qualified_for_runtime is False
    )
    assert not hasattr(result, "dependency_closure_verified")
    assert "registry-v2" not in repr(result)
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.registry_artifact_id = "changed"


def test_registry_correspondence_does_not_resolve_unrelated_model_references():
    profile, registry, manifest = documents()
    profile["spec"]["model_profiles"][0]["wire_contract_id"] = "unresolved-wire"
    before = copy.deepcopy((profile, registry, manifest))
    observed, carrier, outer, inner = _registry_correspondence(
        profile=profile,
        manifest=manifest,
        raw_registry=canonical_json(registry),
        schema=owner._schemas()[0],
    )
    assert observed == registry
    assert carrier == manifest["artifacts"][-1]
    assert outer == sha(canonical_json(registry))
    assert inner == registry["digest"] == profile["spec"]["policy_bundle_digest"]
    assert (profile, registry, manifest) == before
    with pytest.raises(ValueError, match="^configuration_references_wire$"):
        _check_configuration_references(**arguments(profile, registry, manifest))


@pytest.mark.parametrize(
    "reference", ["https://example.invalid/schema.json", "file:///unread-schema.json"]
)
def test_registry_correspondence_external_references_fail_without_io(monkeypatch, reference):
    import urllib.request

    profile, registry, manifest = documents()
    schema = owner._schemas()[0]
    schema["$defs"]["RegistryBundle"] = {"$ref": reference}
    retrievals = []

    def forbidden(*args, **kwargs):
        retrievals.append(True)
        raise AssertionError("schema retrieval attempted")

    monkeypatch.setattr(urllib.request, "urlopen", forbidden)
    try:
        with pytest.raises(ValueError, match="^configuration_references_registry$"):
            _registry_correspondence(
                profile=profile,
                manifest=manifest,
                raw_registry=canonical_json(registry),
                schema=schema,
            )
    finally:
        assert retrievals == []


@pytest.mark.parametrize(
    "binding_id", ["missing", "SYNTHETIC-EXAMPLE", " synthetic-example", "synthetic-example "]
)
def test_every_model_requires_its_exact_service(binding_id):
    profile, registry, manifest = documents()
    # The last configured model has no agent roles; it still owns its reference.
    model = profile["spec"]["model_profiles"][-1]
    model["role_ids"] = []
    model["binding_id"] = binding_id
    args = arguments(profile, registry, manifest)
    before = copy.deepcopy(args)
    with pytest.raises(ValueError, match="^configuration_references_model_binding$") as raised:
        _check_configuration_references(**args)
    assert str(raised.value) == "configuration_references_model_binding"
    assert raised.value.__cause__ is None
    assert args == before


@pytest.mark.parametrize("case", ["shared", "distinct", "empty", "reordered"])
def test_model_service_observations_cover_exact_inventory(case, monkeypatch):
    profile, registry, manifest = documents()
    models, services = profile["spec"]["model_profiles"], profile["spec"]["services"]
    if case == "distinct":
        original = next(row for row in services if row["binding_id"] == "synthetic-example")
        # This boundary does not impose an unselected protocol-to-kind mapping.
        for index, model in enumerate(models):
            row = copy.deepcopy(original)
            row.update(
                binding_id=f"model-service-{index}", kind="embedding" if index % 2 else "extraction"
            )
            model["binding_id"] = row["binding_id"]
            services.append(row)
    elif case == "empty":
        models.clear()
    elif case == "reordered":
        models.reverse()
        services.reverse()
    args = arguments(profile, registry, manifest)
    before = copy.deepcopy(args)
    monkeypatch.setattr(Path, "read_bytes", lambda *_: pytest.fail("unexpected resource read"))
    monkeypatch.setattr(Path, "read_text", lambda *_: pytest.fail("unexpected resource read"))
    result = _check_configuration_references(**args)
    assert result.model_service_references == tuple(
        sorted((row["profile_id"], row["binding_id"]) for row in models)
    )
    assert result.model_references == tuple(
        sorted((row["profile_id"], row["wire_contract_id"]) for row in models)
    )
    assert result.qualified_for_runtime is False and args == before


@pytest.mark.parametrize("prior", ["wire", "artifact", "integration", "duplicate_service"])
def test_model_service_join_preserves_prior_reference_failures(prior):
    profile, registry, manifest = mcp_documents() if prior == "integration" else documents()
    profile["spec"]["model_profiles"][-1]["binding_id"] = "missing-model-service"
    expected = prior
    if prior == "wire":
        profile["spec"]["model_profiles"][0]["wire_contract_id"] = "missing-wire"
    elif prior == "artifact":
        registry["model_wire_contracts"][0]["request_schema_artifact_id"] = "missing-schema"
    elif prior == "integration":
        integration = profile["spec"]["integration_profiles"][0]
        integration["binding_id"] = "missing-integration-service"
        expected = (
            "integration_binding" if integration["transport"] in {"rest", "smtp"} else "mcp_binding"
        )
    else:
        profile["spec"]["services"].append(copy.deepcopy(profile["spec"]["services"][0]))
        expected = "duplicate"
    reseal(profile, registry, manifest["artifacts"][-1])
    with pytest.raises(ValueError, match="^configuration_references_" + expected + "$"):
        _check_configuration_references(**arguments(profile, registry, manifest))


@pytest.mark.parametrize("field", ["profile_bytes", "raw_registry", "raw_manifest"])
@pytest.mark.parametrize("value", [b"", bytearray(b"{}"), "{}", b"x" * 1048577])
def test_bounded_concrete_bytes(inputs, field, value):
    inputs[field] = value
    with pytest.raises(ValueError, match="^configuration_references_bytes$"):
        _check_configuration_references(**inputs)


@pytest.mark.parametrize(
    "case",
    ["spaces", "bom", "duplicate", "utf8", "array", "unknown", "version", "deep", "nonfinite"],
)
def test_registry_grammar_and_schema(inputs, case):
    raw = inputs["raw_registry"]
    if case == "spaces":
        raw += b"\n"
    elif case == "bom":
        raw = b"\xef\xbb\xbf" + raw
    elif case == "duplicate":
        raw = b'{"digest":"private-marker",' + raw[1:]
    elif case == "utf8":
        raw = b"\xff"
    elif case == "array":
        raw = b"[]"
    elif case == "deep":
        raw = b"[" * 40 + b"0" + b"]" * 40
    elif case == "nonfinite":
        raw = b'{"private-marker":NaN}'
    else:
        row = json.loads(raw)
        row["private-marker" if case == "unknown" else "schema_version"] = 99
        raw = canonical_json(row)
    inputs["raw_registry"] = raw
    with pytest.raises(ValueError, match="^configuration_references_registry$") as error:
        _check_configuration_references(**inputs)
    assert error.value.__cause__ is None


@pytest.mark.parametrize(
    "case", ["missing", "catalog", "digest", "kind", "origin", "oci", "duplicate"]
)
def test_exact_unique_carrier(inputs, case):
    manifest = json.loads(inputs["raw_manifest"])
    carrier = manifest["artifacts"][-1]
    if case == "missing":
        manifest["artifacts"].pop()
    elif case == "duplicate":
        other = copy.deepcopy(carrier)
        other["artifact_id"] = "another-registry"
        manifest["artifacts"].append(other)
    elif case == "oci":
        carrier.update(transport="oci", digest_kind="oci_manifest")
    else:
        carrier[{"catalog": "catalog_id"}.get(case, case)] = "wrong"
    inputs["raw_manifest"] = canonical_json(manifest)
    with pytest.raises(ValueError, match="^configuration_references_carrier$"):
        _check_configuration_references(**inputs)


@pytest.mark.parametrize("case", ["inner", "profile", "profile_outer", "inner_outer"])
def test_distinct_digest_roles(inputs, case):
    profile, registry, manifest = (
        json.loads(inputs[k]) for k in ("profile_bytes", "raw_registry", "raw_manifest")
    )
    if case.startswith("profile"):
        profile["spec"]["policy_bundle_digest"] = (
            sha(inputs["raw_registry"]) if case == "profile_outer" else "b" * 64
        )
    else:
        registry["digest"] = sha(inputs["raw_registry"]) if case == "inner_outer" else "b" * 64
        manifest["artifacts"][-1]["digest"] = sha(canonical_json(registry))
    with pytest.raises(ValueError, match="^configuration_references_digest$"):
        _check_configuration_references(**arguments(profile, registry, manifest))


@pytest.mark.parametrize(
    "case",
    [
        "model_duplicate",
        "wire_duplicate",
        "unselected_duplicate",
        "wire_missing",
        "protocol",
        "revision",
        "unselected_missing_artifacts",
        "shared_wire",
    ],
)
def test_selected_wire_boundaries(case):
    profile, registry, manifest = documents()
    wires = registry["model_wire_contracts"]
    if case == "model_duplicate":
        profile["spec"]["model_profiles"].append(
            copy.deepcopy(profile["spec"]["model_profiles"][0])
        )
    elif case == "wire_duplicate":
        row = copy.deepcopy(wires[0])
        row["runtime_digest"] = "b" * 64
        wires.append(row)
    elif case.startswith("unselected"):
        row = copy.deepcopy(wires[0])
        row["wire_contract_id"] = "unselected"
        row["request_schema_artifact_id"] = "not-present"
        wires.append(row)
        if case == "unselected_duplicate":
            row = copy.deepcopy(row)
            row["runtime_digest"] = "b" * 64
            wires.append(row)
    elif case == "wire_missing":
        profile["spec"]["model_profiles"][0]["wire_contract_id"] = "missing"
    elif case == "protocol":
        profile["spec"]["model_profiles"][0]["protocol"] = "messages"
    elif case == "revision":
        profile["spec"]["model_profiles"][0]["provider_revision"] = "other"
    reseal(profile, registry, manifest["artifacts"][-1])
    args = arguments(profile, registry, manifest)
    if case in {"unselected_missing_artifacts", "shared_wire"}:
        assert len(_check_configuration_references(**args).artifact_references) == 6
    else:
        code = "duplicate" if "duplicate" in case else "wire"
        with pytest.raises(ValueError, match="^configuration_references_" + code + "$"):
            _check_configuration_references(**args)


@pytest.mark.parametrize("field", ["request_schema", "event_schema", "execution_policy"])
@pytest.mark.parametrize("case", ["missing", "same_digest_other_id", "digest", "kind", "oci"])
def test_artifact_identity_and_digest(field, case):
    profile, registry, manifest = documents()
    wire = registry["model_wire_contracts"][0]
    artifact = next(
        row for row in manifest["artifacts"] if row["artifact_id"] == wire[field + "_artifact_id"]
    )
    if case == "missing":
        manifest["artifacts"].remove(artifact)
    elif case == "same_digest_other_id":
        artifact["artifact_id"] = "lookalike"
    elif case == "digest":
        wire[field + "_sha256"] = "c" * 64
    elif case == "kind":
        artifact["kind"] = "tool"
    elif case == "oci":
        artifact["digest_kind"] = "oci_manifest"
    reseal(profile, registry, manifest["artifacts"][-1])
    with pytest.raises(ValueError, match="^configuration_references_artifact$"):
        _check_configuration_references(**arguments(profile, registry, manifest))


def test_policy_cannot_be_registry_carrier():
    profile, registry, manifest = documents()
    registry["model_wire_contracts"][0]["execution_policy_artifact_id"] = "registry-v2"
    reseal(profile, registry, manifest["artifacts"][-1])
    with pytest.raises(ValueError, match="^configuration_references_artifact$"):
        _check_configuration_references(**arguments(profile, registry, manifest))


def mcp_documents(mode="hosted", auth_mode="service_api_key"):
    profile, registry, manifest = documents()
    fixtures = json.loads((ROOT / "docs/contracts/fixtures/domain.json").read_text())["fixtures"]
    server = next(r["value"] for r in fixtures if r["name"] == "capability-MCPServerDefinition")
    tool = next(r["value"] for r in fixtures if r["name"] == "capability-ToolDefinition")
    integration = next(r["value"] for r in fixtures if r["name"] == "IntegrationProfile-valid")
    schema = next(r for r in manifest["artifacts"] if r["artifact_id"] == "schema:aep-schema")
    metadata = next(r for r in manifest["artifacts"] if r["artifact_id"] == "policy:aep-policy")
    binding = profile["spec"]["services"][-1]
    server.update(
        auth_profiles=["none", "service_api_key"],
        configuration_schema_artifact_id=schema["artifact_id"],
        configuration_schema_digest=schema["digest"],
    )
    if mode == "managed":
        executable = next(r for r in manifest["artifacts"] if r["kind"] == "image")
        server.update(
            deployment="managed_stdio",
            transport="stdio",
            executable_artifact_id=executable["artifact_id"],
            executable_artifact_digest=executable["digest"],
        )
        del server["hosted_qualification_id"]
    for field in ["input_schema", "output_schema"]:
        tool[field + "_artifact_id"] = schema["artifact_id"]
        tool[field + "_digest"] = schema["digest"]
    tool.update(
        model_metadata_artifact_id=metadata["artifact_id"], model_metadata_digest=metadata["digest"]
    )
    active = copy.deepcopy(tool)
    active.update(
        tool_id="sample-server#active",
        name="active",
        effect_class="active_read",
        action_template_id="unqualified-action",
    )
    auth = dict(
        profile_id="sample-auth",
        target={"kind": "mcp", "definition_id": server["server_id"]},
        auth_profile=auth_mode,
        credential_scheme="none" if auth_mode == "none" else "bearer_api_key",
        identity_verifier_id=None if auth_mode == "none" else "unqualified-verifier",
        issuer_binding_id=None,
        client_registration="none",
        allowed_destination_binding_ids=[binding["binding_id"]],
        allowed_resource_ids=[],
        scope_ceiling=[],
        refresh_policy="none",
        qualification_evidence_ref="unqualified-auth-evidence",
    )
    integration.update(
        profile_id="sample-integration",
        binding_id=binding["binding_id"],
        transport=server["transport"],
        protocol_revision=server["protocol_revision"],
        mcp_server_id=server["server_id"],
        auth_profile=auth_mode,
        authentication_profile_id=auth["profile_id"],
        tool_definition_ids=[tool["tool_id"], active["tool_id"]],
        allowed_read_tools=[tool["name"]],
    )
    if auth_mode == "none":
        integration["identity_binding"] = None
    profile["spec"]["integration_profiles"] = [integration]
    registry.update(mcp_servers=[server], tools=[tool, active], authentication_profiles=[auth])
    reseal(profile, registry, manifest["artifacts"][-1])
    return profile, registry, manifest


def mcp_mutation(case, profile, registry, manifest):
    integration = profile["spec"]["integration_profiles"][0]
    server, tool, auth = (
        registry["mcp_servers"][0],
        registry["tools"][0],
        registry["authentication_profiles"][0],
    )
    if case == "binding":
        integration["binding_id"] = "absent"
    elif case == "server":
        integration["mcp_server_id"] = "absent"
    elif case == "transport":
        integration["transport"] = "stdio" if server["transport"] != "stdio" else "streamable_http"
    elif case == "protocol":
        integration["protocol_revision"] = "different"
    elif case == "server_mode":
        server["auth_profiles"] = ["none"]
    elif case == "authentication":
        integration["authentication_profile_id"] = "absent"
    elif case == "auth_mode":
        auth["auth_profile"] = "service_oauth"
    elif case == "target_kind":
        auth["target"]["kind"] = "provider_api"
    elif case == "target_id":
        auth["target"]["definition_id"] = "other-server"
    elif case == "destination":
        auth["allowed_destination_binding_ids"] = ["other-binding"]
    elif case == "tool":
        integration["tool_definition_ids"] = ["absent"]
    elif case == "tool_server":
        tool["server_id"] = "other-server"
    elif case == "tool_kind":
        tool.update(kind="domain", server_id=None)
    elif case == "missing_read":
        integration["allowed_read_tools"] = []
    elif case == "extra_read":
        integration["allowed_read_tools"].append("not-selected")
    elif case == "duplicate_read":
        integration["allowed_read_tools"].append(tool["name"])
    elif case == "active_read":
        integration["allowed_read_tools"].append("active")
    elif case == "server_schema":
        server["configuration_schema_artifact_id"] = "absent"
    elif case == "input_schema":
        tool["input_schema_digest"] = "b" * 64
    elif case == "output_schema":
        tool["output_schema_artifact_id"] = "policy:aep-policy"
    elif case == "metadata":
        tool["model_metadata_artifact_id"] = "absent"
    elif case == "metadata_digest":
        tool["model_metadata_digest"] = "b" * 64
    elif case == "metadata_carrier":
        tool["model_metadata_artifact_id"] = manifest["artifacts"][-1]["artifact_id"]
    elif case == "executable":
        server["executable_artifact_id"] = "absent"
    elif case == "executable_digest":
        server["executable_artifact_digest"] = "b" * 64
    elif case == "executable_carrier":
        server["executable_artifact_id"] = manifest["artifacts"][-1]["artifact_id"]
    else:
        raise AssertionError(case)
    reseal(profile, registry, manifest["artifacts"][-1])


@pytest.mark.parametrize(
    "case",
    [
        "binding",
        "server",
        "transport",
        "protocol",
        "server_mode",
        "authentication",
        "auth_mode",
        "target_kind",
        "target_id",
        "destination",
        "tool",
        "tool_server",
        "tool_kind",
        "missing_read",
        "extra_read",
        "duplicate_read",
        "active_read",
        "server_schema",
        "input_schema",
        "output_schema",
        "metadata",
        "metadata_digest",
        "metadata_carrier",
        "executable",
        "executable_digest",
        "executable_carrier",
    ],
)
def test_mcp_invalid_declarations_reject(case):
    profile, registry, manifest = mcp_documents(
        "managed" if case.startswith("executable") else "hosted"
    )
    mcp_mutation(case, profile, registry, manifest)
    with pytest.raises(ValueError, match="^configuration_references_mcp_"):
        _check_configuration_references(**arguments(profile, registry, manifest))


@pytest.mark.parametrize("mode", ["hosted", "managed"])
@pytest.mark.parametrize("auth_mode", ["none", "service_api_key"])
@pytest.mark.parametrize("metadata_form", ["policy_blob", "image_manifest"])
def test_mcp_positive_observations_are_exact_private_and_unqualified(
    mode, auth_mode, metadata_form
):
    profile, registry, manifest = mcp_documents(mode, auth_mode)
    if metadata_form == "image_manifest":
        artifact = next(r for r in manifest["artifacts"] if r["kind"] == "image")
        registry["tools"][0].update(
            model_metadata_artifact_id=artifact["artifact_id"],
            model_metadata_digest=artifact["digest"],
        )
        reseal(profile, registry, manifest["artifacts"][-1])
    args = arguments(profile, registry, manifest)
    before = copy.deepcopy(args)
    result = _check_configuration_references(**args)
    assert args == before
    assert result.mcp_references == tuple(
        sorted(
            [
                ("sample-integration", "binding", profile["spec"]["services"][-1]["binding_id"]),
                ("sample-integration", "server", "sample-server"),
                ("sample-integration", "authentication", "sample-auth"),
                ("sample-integration", "tool", "sample-server#read"),
                ("sample-integration", "tool", "sample-server#active"),
            ]
        )
    )
    assert result.mcp_artifact_references == tuple(sorted(result.mcp_artifact_references))
    assert len(result.mcp_artifact_references) == (8 if mode == "managed" else 7)
    records = {row["artifact_id"]: row for row in manifest["artifacts"]}
    for _, _, _, identity, digest, kind, digest_kind in result.mcp_artifact_references:
        row = records[identity]
        assert (digest, kind, digest_kind) == (row["digest"], row["kind"], row["digest_kind"])
    assert result.unchecked_integration_profile_ids == ()
    assert result.qualified_for_runtime is False
    assert not hasattr(result, "credential_verified") and not hasattr(
        result, "dependency_closure_verified"
    )
    assert "sample-integration" not in repr(result)
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.mcp_references = ()


@pytest.mark.parametrize(
    "kind", ["integration", "binding", "server", "authentication", "tool_id", "tool_name"]
)
@pytest.mark.parametrize("unselected", [False, True])
def test_duplicate_mcp_identities_include_unselected_records(kind, unselected):
    profile, registry, manifest = mcp_documents()
    if kind == "integration":
        rows, field, extra = (
            profile["spec"]["integration_profiles"],
            "profile_id",
            "deadline_seconds",
        )
    elif kind == "binding":
        rows, field, extra = profile["spec"]["services"], "binding_id", "residency"
    elif kind == "server":
        rows, field, extra = registry["mcp_servers"], "server_id", "version"
    elif kind == "authentication":
        rows, field, extra = (
            registry["authentication_profiles"],
            "profile_id",
            "qualification_evidence_ref",
        )
    else:
        rows, field, extra = registry["tools"], "tool_id", "version"
    row = copy.deepcopy(rows[0])
    if unselected:
        row[field] = "unused"
        if kind == "integration":
            row.update(transport="rest", mcp_server_id=None, native_connection_request_sha256="a" * 64)
        if kind.startswith("tool"):
            row.update(server_id="unused-server", name="unused-name")
        rows.append(row)
    duplicate = copy.deepcopy(row)
    duplicate[extra] = 2 if extra == "deadline_seconds" else "different"
    if kind == "tool_name":
        duplicate["tool_id"] = "different-tool"
    rows.append(duplicate)
    reseal(profile, registry, manifest["artifacts"][-1])
    with pytest.raises(ValueError, match="^configuration_references_duplicate$"):
        _check_configuration_references(**arguments(profile, registry, manifest))


def test_equal_names_in_distinct_server_namespaces_are_valid():
    profile, registry, manifest = mcp_documents()
    second = copy.deepcopy(registry["tools"][0])
    second.update(tool_id="other-server#read", server_id="other-server")
    registry["tools"].append(second)
    reseal(profile, registry, manifest["artifacts"][-1])
    result = _check_configuration_references(**arguments(profile, registry, manifest))
    assert all(row[2] != second["tool_id"] for row in result.mcp_references)


@pytest.mark.parametrize("case", ["target_kind", "target_id", "destination"])
def test_anonymous_profile_still_checks_target_and_destination(case):
    profile, registry, manifest = mcp_documents(auth_mode="none")
    mcp_mutation(case, profile, registry, manifest)
    with pytest.raises(ValueError, match="^configuration_references_mcp_authentication$"):
        _check_configuration_references(**arguments(profile, registry, manifest))


@pytest.mark.parametrize("field", ["credential_scheme", "identity_verifier_id", "scope_ceiling"])
def test_anonymous_authentication_schema_is_preserved(field):
    profile, registry, manifest = mcp_documents(auth_mode="none")
    registry["authentication_profiles"][0][field] = (
        ["forbidden"] if field == "scope_ceiling" else "bearer_api_key"
    )
    reseal(profile, registry, manifest["artifacts"][-1])
    with pytest.raises(ValueError, match="^configuration_references_registry$"):
        _check_configuration_references(**arguments(profile, registry, manifest))


def add_native_profiles(profile):
    for transport in ["rest", "smtp"]:
        native = copy.deepcopy(profile["spec"]["integration_profiles"][0])
        native.update(
            profile_id="unchecked-" + transport,
            native_connection_request_sha256="a" * 64,
            transport=transport,
            mcp_server_id=None,
            tool_definition_ids=["unknown-native-tool"],
            allowed_read_tools=[],
        )
        profile["spec"]["integration_profiles"].append(native)


def test_native_profiles_are_explicitly_unchecked_without_reference_inference():
    profile, registry, manifest = mcp_documents()
    add_native_profiles(profile)
    result = _check_configuration_references(**arguments(profile, registry, manifest))
    assert result.unchecked_integration_profile_ids == ("unchecked-rest", "unchecked-smtp")
    assert {r[0] for r in result.mcp_references} == {"sample-integration"}


def native_reference_documents(transport, auth_mode="service_api_key", case="valid"):
    profile, registry, manifest = mcp_documents(auth_mode=auth_mode)
    add_native_profiles(profile)
    profile["spec"]["integration_profiles"] = [
        row
        for row in profile["spec"]["integration_profiles"]
        if row["profile_id"] in {"sample-integration", "unchecked-" + transport}
    ]
    native = profile["spec"]["integration_profiles"][-1]
    auth = copy.deepcopy(registry["authentication_profiles"][0])
    auth.update(
        profile_id="native-auth",
        target={"kind": "provider_api", "definition_id": "unqualified-native-target"},
    )
    registry["authentication_profiles"].append(auth)
    native["authentication_profile_id"] = auth["profile_id"]
    if case == "binding":
        native["binding_id"] = "missing-native-binding"
        auth["allowed_destination_binding_ids"] = [native["binding_id"]]
    elif case == "authentication":
        native["authentication_profile_id"] = "missing-native-auth"
    elif case == "mode":
        other_mode = "service_api_key" if auth_mode == "none" else "none"
        auth.update(
            auth_profile=other_mode,
            credential_scheme="none" if other_mode == "none" else "bearer_api_key",
            identity_verifier_id=None if other_mode == "none" else "unqualified-verifier",
        )
    elif case == "destination":
        auth["allowed_destination_binding_ids"] = ["another-binding"]
    else:
        assert case == "valid"
    reseal(profile, registry, manifest["artifacts"][-1])
    return profile, registry, manifest


@pytest.mark.parametrize("transport", ["rest", "smtp"])
@pytest.mark.parametrize("auth_mode", ["none", "service_api_key"])
@pytest.mark.parametrize("case", ["binding", "authentication", "mode", "destination"])
def test_native_common_reference_integrity(transport, auth_mode, case):
    candidate = native_reference_documents(transport, auth_mode, case)
    schema = owner._schemas()[0]
    for document, definition in zip(
        candidate, ["DeploymentProfile", "RegistryBundle"], strict=False
    ):
        Draft202012Validator(
            {**schema, "$ref": "#/$defs/" + definition}, format_checker=FormatChecker()
        ).validate(document)
    before = copy.deepcopy(candidate)
    reason = "binding" if case == "binding" else "authentication"
    with pytest.raises(ValueError, match="^configuration_references_integration_" + reason + "$"):
        _check_configuration_references(**arguments(*candidate))
    assert candidate == before


@pytest.mark.parametrize("transport", ["rest", "smtp"])
@pytest.mark.parametrize("auth_mode", ["none", "service_api_key"])
def test_native_common_references_do_not_qualify_target_or_tools(transport, auth_mode):
    candidate = native_reference_documents(transport, auth_mode)
    before = copy.deepcopy(candidate)
    baseline = _check_configuration_references(**arguments(*mcp_documents(auth_mode=auth_mode)))
    result = _check_configuration_references(**arguments(*candidate))
    assert result.unchecked_integration_profile_ids == ("unchecked-" + transport,)
    assert result.mcp_references == baseline.mcp_references
    assert result.mcp_artifact_references == baseline.mcp_artifact_references
    assert result.qualified_for_runtime is False
    assert candidate == before


@pytest.mark.parametrize(
    "source,field",
    [("server", "configuration_schema"), ("tool", "input_schema"), ("tool", "output_schema")],
)
@pytest.mark.parametrize("case", ["missing_id", "same_digest_other_id", "kind", "oci", "digest"])
def test_mcp_schema_artifacts_resolve_exact_schema_blobs(source, field, case):
    profile, registry, manifest = mcp_documents()
    definition = registry["mcp_servers" if source == "server" else "tools"][0]
    original = next(
        r for r in manifest["artifacts"] if r["artifact_id"] == definition[field + "_artifact_id"]
    )
    separate = copy.deepcopy(original)
    separate["artifact_id"] = "dedicated-mcp-schema"
    manifest["artifacts"].insert(-1, separate)
    definition[field + "_artifact_id"] = separate["artifact_id"]
    if case == "missing_id":
        manifest["artifacts"].remove(separate)
    elif case == "same_digest_other_id":
        separate["artifact_id"] = "not-the-selected-id"
    elif case == "kind":
        separate["kind"] = "policy"
    elif case == "oci":
        separate.update(
            transport="oci", digest_kind="oci_manifest", repository="example.invalid/schemas/mcp"
        )
    elif case == "digest":
        definition[field + "_digest"] = "b" * 64
    reseal(profile, registry, manifest["artifacts"][-1])
    with pytest.raises(ValueError, match="^configuration_references_mcp_artifact$"):
        _check_configuration_references(**arguments(profile, registry, manifest))


def artifact_access_documents(case="credential"):
    profile, registry, manifest = documents()
    secret = {
        "namespace_ref": "integrations",
        "secret_name": "synthetic-pull-reference",
        "key": "token",
        "consumer_id": "synthetic-acquisition-consumer",
    }
    access = {
        "mirrors": [
            {
                "artifact_id": "registry-v2",
                "repository": "replacement-location-is-not-interpreted",
                "pull_credential_id": "pull-a",
            }
        ],
        "pull_credentials": [{"id": "pull-a", "secret_ref": secret}],
    }
    profile["spec"]["artifact_access"] = access
    if case == "absent":
        del profile["spec"]["artifact_access"]
    elif case == "empty":
        access["mirrors"] = []
    elif case == "anonymous":
        del access["mirrors"][0]["pull_credential_id"]
    elif case == "duplicate_mirror":
        access["mirrors"].append({**access["mirrors"][0], "repository": "other-location"})
    elif case in {"duplicate_selected_credential", "duplicate_unused_credential"}:
        credential = copy.deepcopy(access["pull_credentials"][0])
        if case == "duplicate_unused_credential":
            credential["id"] = "unused"
            access["pull_credentials"].append(copy.deepcopy(credential))
        credential["secret_ref"]["consumer_id"] = "other-consumer"
        access["pull_credentials"].append(credential)
    elif case in {"missing_artifact", "catalog_id", "digest"}:
        selected = manifest["artifacts"][-1]
        if case == "catalog_id":
            # A real catalog family can differ from every exact artifact identity.
            selected = next(row for row in manifest["artifacts"] if row["kind"] == "image")
            for row in manifest["artifacts"]:
                if row["catalog_id"] == selected["catalog_id"]:
                    row["artifact_id"] = "exact-mirror-" + row["artifact_id"]
        access["mirrors"][0]["artifact_id"] = {
            "missing_artifact": "missing-exact-artifact",
            "catalog_id": selected["catalog_id"],
            "digest": selected["digest"],
        }[case]
    elif case == "missing_credential":
        access["mirrors"][0]["pull_credential_id"] = "missing-exact-credential"
    return profile, registry, manifest


@pytest.mark.parametrize("case", ["absent", "empty", "anonymous", "credential"])
def test_artifact_access_exact_private_observations(case):
    profile, registry, manifest = artifact_access_documents(case)
    supplied = arguments(profile, registry, manifest)
    before = copy.deepcopy(supplied)
    result = _check_configuration_references(**supplied)
    expected = ()
    if case not in {"absent", "empty"}:
        artifact = manifest["artifacts"][-1]
        credential = profile["spec"]["artifact_access"]["pull_credentials"][0]
        expected = (
            (
                artifact["artifact_id"],
                artifact["digest"],
                artifact["kind"],
                artifact["digest_kind"],
                credential["id"] if case == "credential" else None,
                sha(canonical_json(credential["secret_ref"])) if case == "credential" else None,
            ),
        )
    assert result.mirror_references == expected
    assert supplied == before
    assert result.model_references and result.artifact_references
    assert result.qualified_for_runtime is False
    assert not hasattr(result, "dependency_closure_verified")
    assert "synthetic-pull-reference" not in repr(result)
    assert "replacement-location" not in repr(result)
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.mirror_references = ()


@pytest.mark.parametrize(
    "case",
    [
        "duplicate_mirror",
        "duplicate_selected_credential",
        "duplicate_unused_credential",
        "missing_artifact",
        "catalog_id",
        "digest",
        "missing_credential",
    ],
)
def test_artifact_access_invalid_joins_reject(case):
    with pytest.raises(ValueError, match="^configuration_references_(duplicate|artifact_access)$"):
        _check_configuration_references(**arguments(*artifact_access_documents(case)))


def test_artifact_access_order_and_full_reference_identity():
    profile, registry, manifest = artifact_access_documents()
    access = profile["spec"]["artifact_access"]
    access["mirrors"].append({"artifact_id": "schema:aep-schema", "repository": "other"})
    access["pull_credentials"].append(
        {
            "id": "unused",
            "secret_ref": {**access["pull_credentials"][0]["secret_ref"], "key": "unused"},
        }
    )
    first = _check_configuration_references(**arguments(profile, registry, manifest))
    access["mirrors"].reverse()
    access["pull_credentials"].reverse()
    second = _check_configuration_references(**arguments(profile, registry, manifest))
    assert first.mirror_references == second.mirror_references
    assert first.mirror_references == tuple(sorted(first.mirror_references))
    assert first.profile_sha256 != second.profile_sha256
    selected = next(row for row in access["pull_credentials"] if row["id"] == "pull-a")
    for field in ("namespace_ref", "secret_name", "key", "consumer_id"):
        changed = copy.deepcopy(profile)
        row = next(
            r for r in changed["spec"]["artifact_access"]["pull_credentials"] if r["id"] == "pull-a"
        )
        row["secret_ref"][field] = selected["secret_ref"][field] + "-changed"
        result = _check_configuration_references(**arguments(changed, registry, manifest))
        assert result.mirror_references[0][:-1] == first.mirror_references[0][:-1]
        assert result.mirror_references[0][-1] != first.mirror_references[0][-1]


def test_artifact_access_retains_signed_oci_digest_semantics():
    profile, registry, manifest = artifact_access_documents("anonymous")
    artifact = next(row for row in manifest["artifacts"] if row["digest_kind"] == "oci_manifest")
    profile["spec"]["artifact_access"]["mirrors"][0]["artifact_id"] = artifact["artifact_id"]
    result = _check_configuration_references(**arguments(profile, registry, manifest))
    assert result.mirror_references == (
        (
            artifact["artifact_id"],
            artifact["digest"],
            artifact["kind"],
            "oci_manifest",
            None,
            None,
        ),
    )
