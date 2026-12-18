"""Core dependencies through original source/catalog inputs and both native signatures."""

import base64
import builtins
import copy
import dataclasses
import inspect
import io
import os
import threading

import pytest
from tests.unit.test_configuration_agent_catalog_assembly import catalog_candidate
from tests.unit.test_configuration_assembly import inputs, native_inputs
from tests.unit.test_configuration_core_role_dependencies import CORE, PREFIX, schema_payloads, sha
from tests.unit.test_configuration_permission_assembly import resign
from tests.unit.test_configuration_references import reseal
from tests.unit.test_configuration_support_role_bindings import (
    add_tool_artifact_declarations,
    typed_inventory,
)

from ai_support import configuration_artifacts as facade
from ai_support.contracts import canonical_json, strict_json

assert inputs and native_inputs


def core_candidate(arguments, *, requested=None, support=(), raw=None, shared=False, case=None):
    requested = (
        {"managed-agent": ("repository-read", "agent-control"), "judge": ("repository-read",)}
        if requested is None
        else requested
    )
    catalog_candidate(arguments, (*requested, *support))
    profile = strict_json(arguments["raw_payload"])
    registry = strict_json(arguments["raw_registry"])
    manifest = strict_json(arguments["raw_manifest"])
    for row in registry["roles"]:
        row["tool_profile_ids"] = list(requested.get(row["role_id"], ()))
    registry.update(
        typed_inventory(identity for selected in requested.values() for identity in selected)
    )
    selected_models = {
        row["model_profile_id"] for row in registry["roles"] if row["role_id"] in requested
    }
    for row in profile["spec"]["model_profiles"]:
        if row["profile_id"] in selected_models:
            row["role_ids"] = sorted(set(row["role_ids"]) | set(requested))
    add_tool_artifact_declarations(manifest)
    artifacts = schema_payloads(registry, manifest, raw=raw, shared=shared)
    if case == "model":
        registry["roles"][0]["model_profile_id"] = "absent-model"
    elif case == "eligibility":
        for row in profile["spec"]["model_profiles"]:
            row["role_ids"] = [
                identity for identity in row["role_ids"] if identity not in requested
            ]
    elif case == "profile":
        registry["tool_profiles"] = []
    elif case == "tool":
        registry["tool_profiles"][0]["tool_ids"] = ["absent-tool"]
    elif case == "artifact":
        registry["tools"][0]["input_schema_artifact_id"] = "absent-artifact"
    elif case == "service":
        profile["spec"]["model_profiles"][0]["binding_id"] = "absent-service"
    carrier = next(row for row in manifest["artifacts"] if row["artifact_id"] == "registry-v2")
    reseal(profile, registry, carrier)
    arguments["raw_registry"] = canonical_json(registry)
    resign(arguments, profile, manifest)
    arguments["raw_core_tool_schema_bytes_by_artifact_id"] = artifacts
    return artifacts


@pytest.mark.parametrize(
    "requested,support,shared",
    [
        ({}, (), False),
        ({}, ("code-fixer",), False),
        ({"managed-agent": ()}, (), False),
        ({"managed-agent": ("repository-read",)}, (), False),
        ({role: ("repository-read", "agent-control") for role in CORE}, ("code-fixer",), True),
    ],
)
def test_native_core_dependencies_preserve_original_inputs(
    native_inputs, requested, support, shared
):
    artifacts = core_candidate(native_inputs, requested=requested, support=support, shared=shared)
    before = copy.deepcopy(native_inputs)
    result = facade.verify_configuration_core_role_dependencies(
        **native_inputs, cancel_event=threading.Event()
    )
    dependencies = result.dependencies
    assert tuple(row.role_id for row in dependencies.bindings) == tuple(sorted(requested))
    assert dependencies.unchecked_support_role_ids == tuple(sorted(support))
    assert {row.role_id for row in dependencies.model_references} == set(requested)
    assert {
        row.artifact_id: row.content_bytes for row in dependencies.schema_contents.artifacts
    } == artifacts
    assert len(dependencies.schema_references) == 2 * len(
        {tool for row in dependencies.bindings for tool in row.resolved_tool_ids}
    )
    for row in dependencies.bindings:
        assert row.root_only_tool_profile_ids == (
            ("agent-control",) if "agent-control" in requested[row.role_id] else ()
        )
        assert not hasattr(row, "declared_workspace_ceiling")
    original = result.catalogs.references.assembly
    assert (
        original.configuration.public_key_spki_sha256
        != original.release.manifest.public_key_spki_sha256
    )
    assert original.configuration.revision_bytes == before["raw_revision"]
    assert original.release.manifest.manifest_bytes == before["raw_manifest"]
    assert result.qualified_for_runtime is dependencies.qualified_for_runtime is False
    with pytest.raises((TypeError, ValueError)):
        dataclasses.replace(result, qualified_for_runtime=True)
    assert native_inputs == before


@pytest.mark.parametrize(
    "case,reason",
    [
        ("model", "model_reference"),
        ("eligibility", "model_eligibility"),
        ("profile", "unknown_typed_profile"),
        ("tool", "unknown_tool"),
        ("artifact", "artifact"),
    ],
)
def test_signed_dependency_failures_follow_real_predecessor(
    native_inputs, monkeypatch, case, reason
):
    core_candidate(native_inputs, case=case)
    original = facade.verify_configuration_agent_catalog_sources
    completed = []

    def observe(**kwargs):
        result = original(**kwargs)
        completed.append(result)
        return result

    monkeypatch.setattr(facade, "verify_configuration_agent_catalog_sources", observe)
    with pytest.raises(ValueError, match="^configuration_core_role_dependencies_" + reason + "$"):
        facade.verify_configuration_core_role_dependencies(
            **native_inputs, cancel_event=threading.Event()
        )
    assert len(completed) == 1


@pytest.mark.parametrize(
    "raw",
    [
        b'{"type": "object"}',
        b'{"$ref":"https://example.invalid/schema"}',
        b'{"$defs":{"unused":{"$ref":"#/$defs/missing"}}}',
        b"true",
    ],
)
def test_signed_invalid_schema_content(native_inputs, raw):
    core_candidate(native_inputs, raw=raw)
    with pytest.raises(ValueError, match="^configuration_core_role_dependencies_content$"):
        facade.verify_configuration_core_role_dependencies(
            **native_inputs, cancel_event=threading.Event()
        )


@pytest.mark.parametrize("case", ["missing", "extra", "tampered"])
def test_unsigned_payload_substitution(native_inputs, case):
    artifacts = core_candidate(native_inputs)
    if case == "missing":
        artifacts.pop("unqualified-input-schema")
    elif case == "extra":
        artifacts["extra"] = b"{}"
    else:
        artifacts["unqualified-input-schema"] = b"{}"
    with pytest.raises(ValueError, match=PREFIX):
        facade.verify_configuration_core_role_dependencies(
            **native_inputs, cancel_event=threading.Event()
        )


@pytest.mark.parametrize("case", ["configuration_bundle_bytes", "release_bundle_bytes", "service"])
def test_prior_authentication_and_reference_failure_prevents_core_checks(
    native_inputs, monkeypatch, case
):
    core_candidate(native_inputs, case="service" if case == "service" else None)
    if case != "service":
        bundle = strict_json(native_inputs[case])
        bundle["messageSignature"]["signature"] = base64.b64encode(b"invalid signature").decode()
        native_inputs[case] = canonical_json(bundle)
        if case == "release_bundle_bytes":
            native_inputs["release_signature"]["bundle_digest"] = sha(native_inputs[case])

    def deny(**kwargs):
        pytest.fail("core checker ran after predecessor failure")

    monkeypatch.setattr(facade, "_check_core_role_dependencies", deny)
    with pytest.raises(ValueError):
        facade.verify_configuration_core_role_dependencies(
            **native_inputs, cancel_event=threading.Event()
        )


def test_exact_forwarding_snapshot_retention_and_no_new_io(native_inputs, monkeypatch):
    artifacts = core_candidate(native_inputs)
    before = copy.deepcopy(native_inputs)
    event = threading.Event()
    original = facade.verify_configuration_agent_catalog_sources
    original_verify = facade._protected_key.verify_blob
    forwarded, retained, signatures = [], [], []

    def verify(**kwargs):
        result = original_verify(**kwargs)
        signatures.append(sha(kwargs["raw_blob"]))
        return result

    def deny(*args, **kwargs):
        pytest.fail("core dependency stage performed I/O")

    def predecessor(**kwargs):
        assert kwargs["cancel_event"] is event
        forwarded.append(copy.deepcopy({k: v for k, v in kwargs.items() if k != "cancel_event"}))
        result = original(**kwargs)
        retained.append(result)
        artifacts.clear()
        native_inputs["raw_registry"] = b"caller replacement"
        closed.setattr(builtins, "open", deny)
        closed.setattr(io, "open", deny)
        closed.setattr(os, "open", deny)
        closed.setattr(facade, "_schemas", deny)
        return result

    monkeypatch.setattr(facade, "verify_configuration_agent_catalog_sources", predecessor)
    monkeypatch.setattr(facade._protected_key, "verify_blob", verify)
    with monkeypatch.context() as closed:
        result = facade.verify_configuration_core_role_dependencies(
            **native_inputs, cancel_event=event
        )
    assert result.catalogs is retained[0]
    assert forwarded == [
        {k: v for k, v in before.items() if k != "raw_core_tool_schema_bytes_by_artifact_id"}
    ]
    assert signatures == [sha(before["raw_revision"]), sha(before["raw_manifest"])]
    assert {
        row.artifact_id: row.content_bytes for row in result.dependencies.schema_contents.artifacts
    } == before["raw_core_tool_schema_bytes_by_artifact_id"]


def test_explicit_required_public_surface():
    previous = inspect.signature(facade.verify_configuration_agent_catalog_sources).parameters
    current = inspect.signature(facade.verify_configuration_core_role_dependencies).parameters
    assert set(current) == set(previous) | {"raw_core_tool_schema_bytes_by_artifact_id"}
    assert all(
        p.kind is inspect.Parameter.KEYWORD_ONLY and p.default is inspect.Parameter.empty
        for p in current.values()
    )


@pytest.mark.parametrize("case", ["map", "registry", "cancelled"])
def test_invalid_capture_does_not_reach_original_verifier(inputs, monkeypatch, case):
    core_candidate(inputs)
    event = threading.Event()
    if case == "map":
        inputs["raw_core_tool_schema_bytes_by_artifact_id"] = []
    elif case == "registry":
        inputs["raw_registry"] = bytearray(b"{}")
    else:
        event.set()

    def deny(**kwargs):
        pytest.fail("invalid capture reached original verifier")

    monkeypatch.setattr(facade, "verify_configuration_agent_catalog_sources", deny)
    with pytest.raises(RuntimeError if case == "cancelled" else ValueError):
        facade.verify_configuration_core_role_dependencies(**inputs, cancel_event=event)


@pytest.mark.parametrize("stage", ["predecessor", "publication"])
def test_native_cancellation_between_composition_stages(native_inputs, monkeypatch, stage):
    core_candidate(native_inputs)
    event = threading.Event()
    name = (
        "verify_configuration_agent_catalog_sources"
        if stage == "predecessor"
        else "_check_core_role_dependencies"
    )
    original = getattr(facade, name)
    completed = []

    def cancel(**kwargs):
        result = original(**kwargs)
        completed.append(result)
        event.set()
        return result

    monkeypatch.setattr(facade, name, cancel)
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        facade.verify_configuration_core_role_dependencies(**native_inputs, cancel_event=event)
    assert len(completed) == 1
