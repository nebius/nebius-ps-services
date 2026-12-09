"""MCP schema bytes bound to both independently signed original trust chains."""

import base64
import builtins
import copy
import dataclasses
import inspect
import io
import os
import threading

import pytest
from tests.unit import test_configuration_references as fixtures
from tests.unit.test_configuration_assembly import inputs, native_inputs, reference_candidate
from tests.unit.test_configuration_mcp_schemas import PREFIX, sha

from ai_support import configuration_artifacts as facade
from ai_support import configuration_schema_content as content_owner
from ai_support.contracts import canonical_json, strict_json

assert inputs and native_inputs


def schema_candidate(arguments, monkeypatch, *, case="hosted", raw=None, shared=False):
    """Construct source declarations, compile and re-sign; never replace the root schema."""
    mode = "managed" if case in {"managed", "executable_alias"} else "hosted"
    if case == "empty":
        candidate = fixtures.documents()
    elif case in {"rest", "smtp"}:
        candidate = fixtures.native_reference_documents(case)
        candidate[0]["spec"]["integration_profiles"] = [
            row for row in candidate[0]["spec"]["integration_profiles"] if row["transport"] == case
        ]
    else:
        candidate = fixtures.mcp_documents(
            mode, "none" if case == "anonymous" else "service_api_key"
        )
    profile, registry, fixture_manifest = candidate
    manifest = strict_json(arguments["raw_manifest"])
    template = next(
        row for row in manifest["artifacts"] if row["artifact_id"] == "schema:aep-schema"
    )
    artifacts, declarations = {}, {}
    selected = [
        row
        for row in profile["spec"]["integration_profiles"]
        if row["transport"] not in {"rest", "smtp"}
    ]
    if case == "single_tool":
        selected[0]["tool_definition_ids"] = selected[0]["tool_definition_ids"][:1]
    elif case == "shared_membership":
        other = copy.deepcopy(selected[0])
        other["profile_id"] = "another-integration"
        profile["spec"]["integration_profiles"].append(other)
    selected_tools = {identity for row in selected for identity in row["tool_definition_ids"]}
    owners = [(row, ("configuration_schema",)) for row in registry["mcp_servers"] if selected]
    owners += [
        (row, ("input_schema", "output_schema"))
        for row in registry["tools"]
        if row["tool_id"] in selected_tools
    ]
    for row, fields in owners:
        for field in fields:
            identity = "mcp-shared-schema" if shared else "mcp-" + field
            content = canonical_json({"type": "object"}) if raw is None else raw
            artifacts[identity] = content
            row[field + "_artifact_id"] = identity
            row[field + "_digest"] = sha(content)
            if identity not in declarations:
                artifact = copy.deepcopy(template)
                artifact.update(
                    artifact_id=identity,
                    version="0.0." + str(110 + len(declarations)),
                    digest=sha(content),
                )
                for evidence in artifact["evidence"]:
                    evidence["subject_digest"] = artifact["digest"]
                declarations[identity] = artifact
    if case in {"metadata_alias", "executable_alias"}:
        identity = next(iter(artifacts))
        if case == "metadata_alias":
            for tool in registry["tools"]:
                tool.update(
                    model_metadata_artifact_id=identity,
                    model_metadata_digest=sha(artifacts[identity]),
                )
        else:
            registry["mcp_servers"][0].update(
                executable_artifact_id=identity, executable_artifact_digest=sha(artifacts[identity])
            )
    if case in {"server", "authentication", "tool_server", "tool_kind"}:
        fixtures.mcp_mutation(case, *candidate)
    fixtures.reseal(profile, registry, fixture_manifest["artifacts"][-1])
    manifest["artifacts"].extend(declarations.values())
    arguments["raw_manifest"] = canonical_json(manifest)
    with monkeypatch.context() as scoped:
        scoped.setattr(fixtures, "documents", lambda: copy.deepcopy(candidate))
        reference_candidate(
            arguments, "model_binding_missing" if case == "model_binding" else "success"
        )
    arguments["raw_mcp_schema_bytes_by_artifact_id"] = artifacts
    return artifacts


@pytest.mark.parametrize(
    "case,shared,edges,members",
    [
        ("hosted", False, 5, 5),
        ("managed", False, 5, 5),
        ("anonymous", False, 5, 5),
        ("hosted", True, 5, 5),
        ("single_tool", False, 3, 4),
        ("empty", False, 0, 0),
        ("rest", False, 0, 0),
        ("smtp", False, 0, 0),
        ("shared_membership", True, 5, 10),
        ("metadata_alias", True, 5, 5),
        ("executable_alias", True, 5, 5),
    ],
)
def test_native_exact_content_and_consuming_edges(
    native_inputs, monkeypatch, case, shared, edges, members
):
    artifacts = schema_candidate(native_inputs, monkeypatch, case=case, shared=shared)
    before = copy.deepcopy(native_inputs)
    result = facade.verify_configuration_mcp_schemas(
        **native_inputs, cancel_event=threading.Event()
    )
    content = result.mcp_schemas
    assert {row.artifact_id: row.content_bytes for row in content.artifacts} == artifacts
    assert len(content.references) == edges
    assert len(content.integration_references) == members
    assert content.inspected_nodes == 2 * len(artifacts)
    assert {row.field for row in content.references} <= {
        "configuration_schema",
        "input_schema",
        "output_schema",
    }
    originals = result.references.assembly
    assert (
        originals.configuration.public_key_spki_sha256
        != originals.release.manifest.public_key_spki_sha256
    )
    assert originals.configuration.revision_bytes == before["raw_revision"]
    assert originals.release.manifest.manifest_bytes == before["raw_manifest"]
    assert native_inputs == before
    assert result.qualified_for_runtime is content.qualified_for_runtime is False
    with pytest.raises((TypeError, ValueError)):
        dataclasses.replace(result, qualified_for_runtime=True)


@pytest.mark.parametrize(
    "raw",
    [
        b'{"type": "object"}',
        b'{"$ref":"https://example.invalid/schema"}',
        b'{"$defs":{"unused":{"$ref":"#/$defs/missing"}}}',
        b'{"$defs":{"a":{"$ref":"#/$defs/b"},"b":{"$ref":"#/$defs/a"}}}',
        b'{"type":"nonsense"}',
        b"true",
        b'{"type":"object","type":"object"}',
    ],
)
def test_native_signed_invalid_content_completes_original_verifier(native_inputs, monkeypatch, raw):
    schema_candidate(native_inputs, monkeypatch, raw=raw)
    original = facade.verify_configuration_references
    completed = []

    def observe(**kwargs):
        result = original(**kwargs)
        completed.append(result)
        return result

    monkeypatch.setattr(facade, "verify_configuration_references", observe)
    with pytest.raises(ValueError, match=PREFIX):
        facade.verify_configuration_mcp_schemas(**native_inputs, cancel_event=threading.Event())
    assert len(completed) == 1


@pytest.mark.parametrize("change", ["missing", "extra", "tampered", "alias", "metadata"])
def test_payload_cannot_replace_authenticated_selection(native_inputs, monkeypatch, change):
    artifacts = schema_candidate(native_inputs, monkeypatch)
    if change == "missing":
        artifacts.pop("mcp-input_schema")
    elif change == "tampered":
        artifacts["mcp-input_schema"] = b"{}"
    elif change == "alias":
        artifacts["alias"] = artifacts.pop("mcp-input_schema")
    else:
        artifacts["policy:aep-policy" if change == "metadata" else "extra"] = b"{}"
    with pytest.raises(ValueError, match=PREFIX):
        facade.verify_configuration_mcp_schemas(**native_inputs, cancel_event=threading.Event())


@pytest.mark.parametrize(
    "case", ["server", "authentication", "tool_server", "tool_kind", "model_binding"]
)
def test_prior_reference_failure_prevents_schema_stage(native_inputs, monkeypatch, case):
    schema_candidate(native_inputs, monkeypatch, case=case)

    def deny(**kwargs):
        pytest.fail("new checker ran after invalid authenticated references")

    monkeypatch.setattr(facade, "_check_mcp_schemas", deny)
    with pytest.raises(ValueError, match="^configuration_references_"):
        facade.verify_configuration_mcp_schemas(**native_inputs, cancel_event=threading.Event())


@pytest.mark.parametrize("field", ["configuration_bundle_bytes", "release_bundle_bytes"])
def test_each_original_signature_failure_prevents_schema_stage(native_inputs, monkeypatch, field):
    schema_candidate(native_inputs, monkeypatch)
    bundle = strict_json(native_inputs[field])
    bundle["messageSignature"]["signature"] = base64.b64encode(b"invalid signature").decode()
    native_inputs[field] = canonical_json(bundle)
    if field == "release_bundle_bytes":
        native_inputs["release_signature"]["bundle_digest"] = sha(native_inputs[field])

    def deny(**kwargs):
        pytest.fail("new checker ran after invalid original signature")

    monkeypatch.setattr(facade, "_check_mcp_schemas", deny)
    with pytest.raises(ValueError):
        facade.verify_configuration_mcp_schemas(**native_inputs, cancel_event=threading.Event())


def test_original_forwarding_snapshot_and_no_new_io(native_inputs, monkeypatch):
    artifacts = schema_candidate(native_inputs, monkeypatch)
    before = copy.deepcopy(native_inputs)
    event = threading.Event()
    original = facade.verify_configuration_references
    original_verify = facade._protected_key.verify_blob
    forwarded, retained, verified = [], [], []

    def verify(**kwargs):
        result = original_verify(**kwargs)
        verified.append(sha(kwargs["raw_blob"]))
        return result

    def deny(*args, **kwargs):
        pytest.fail("new schema stage performed I/O")

    def predecessor(**kwargs):
        assert kwargs["cancel_event"] is event
        forwarded.append(copy.deepcopy({k: v for k, v in kwargs.items() if k != "cancel_event"}))
        result = original(**kwargs)
        retained.append(result)
        artifacts.clear()
        closed.setattr(builtins, "open", deny)
        closed.setattr(io, "open", deny)
        closed.setattr(os, "open", deny)
        closed.setattr(facade, "_schemas", deny)
        return result

    monkeypatch.setattr(facade, "verify_configuration_references", predecessor)
    monkeypatch.setattr(facade._protected_key, "verify_blob", verify)
    with monkeypatch.context() as closed:
        result = facade.verify_configuration_mcp_schemas(**native_inputs, cancel_event=event)
    assert forwarded == [
        {k: v for k, v in before.items() if k != "raw_mcp_schema_bytes_by_artifact_id"}
    ]
    assert verified == [sha(before["raw_revision"]), sha(before["raw_manifest"])]
    assert result.references is retained[0]
    assert {row.artifact_id: row.content_bytes for row in result.mcp_schemas.artifacts} == before[
        "raw_mcp_schema_bytes_by_artifact_id"
    ]


def test_required_explicit_surface():
    previous = inspect.signature(facade.verify_configuration_references).parameters
    current = inspect.signature(facade.verify_configuration_mcp_schemas).parameters
    assert set(current) == set(previous) | {"raw_mcp_schema_bytes_by_artifact_id"}
    assert all(
        p.kind is inspect.Parameter.KEYWORD_ONLY and p.default is inspect.Parameter.empty
        for p in current.values()
    )


@pytest.mark.parametrize("case", ["invalid_map", "cancelled"])
def test_capture_failure_precedes_original_verifier(inputs, monkeypatch, case):
    schema_candidate(inputs, monkeypatch)
    event = threading.Event()
    if case == "invalid_map":
        inputs["raw_mcp_schema_bytes_by_artifact_id"] = []
    else:
        event.set()

    def deny(**kwargs):
        pytest.fail("capture failure reached original verifier")

    monkeypatch.setattr(facade, "verify_configuration_references", deny)
    with pytest.raises(ValueError if case == "invalid_map" else RuntimeError):
        facade.verify_configuration_mcp_schemas(**inputs, cancel_event=event)


@pytest.mark.parametrize("stage", ["predecessor", "content", "publication"])
def test_native_cancellation_between_stages(native_inputs, monkeypatch, stage):
    schema_candidate(native_inputs, monkeypatch)
    event = threading.Event()
    target = content_owner if stage == "content" else facade
    name = {
        "predecessor": "verify_configuration_references",
        "content": "_schema_object",
        "publication": "_check_mcp_schemas",
    }[stage]
    original = getattr(target, name)
    completed = []

    def cancel(*args, **kwargs):
        result = original(*args, **kwargs)
        completed.append(result)
        event.set()
        return result

    monkeypatch.setattr(target, name, cancel)
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        facade.verify_configuration_mcp_schemas(**native_inputs, cancel_event=event)
    assert len(completed) == 1
