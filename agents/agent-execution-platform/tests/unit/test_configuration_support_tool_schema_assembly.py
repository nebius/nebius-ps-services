"""Selected tool schemas through independently signed original configuration inputs."""

import base64
import builtins
import copy
import dataclasses
import inspect
import io
import os
import threading

import pytest
from tests.unit.test_configuration_assembly import inputs, native_inputs
from tests.unit.test_configuration_permission_assembly import resign
from tests.unit.test_configuration_references import reseal
from tests.unit.test_configuration_support_role_binding_assembly import binding_candidate
from tests.unit.test_configuration_support_tool_schemas import PREFIX, sha

from ai_support import configuration_artifacts as facade
from ai_support.contracts import canonical_json, strict_json

# Fixtures are intentionally exposed in this module for pytest.
assert inputs and native_inputs


def schema_candidate(
    arguments, *, requested=None, core_ids=(), raw=None, shared=False, kind="runtime"
):
    binding_candidate(arguments, requested=requested, core_ids=core_ids)
    registry = strict_json(arguments["raw_registry"])
    payload = strict_json(arguments["raw_payload"])
    manifest = strict_json(arguments["raw_manifest"])
    artifacts = {}
    for row in registry["tools"]:
        row.update(kind=kind, server_id="fixture-server" if kind == "mcp" else None)
        for field in ("input_schema", "output_schema"):
            identity = "unqualified-input-schema" if shared else row[field + "_artifact_id"]
            content = (
                raw
                if raw is not None
                else canonical_json({"type": "object", "additionalProperties": False})
            )
            row[field + "_artifact_id"] = identity
            row[field + "_digest"] = sha(content)
            artifacts[identity] = content
    for row in manifest["artifacts"]:
        if row["artifact_id"] in artifacts:
            row["digest"] = sha(artifacts[row["artifact_id"]])
            for evidence in row["evidence"]:
                evidence["subject_digest"] = row["digest"]
    carrier = next(row for row in manifest["artifacts"] if row["artifact_id"] == "registry-v2")
    reseal(payload, registry, carrier)
    arguments["raw_registry"] = canonical_json(registry)
    resign(arguments, payload, manifest)
    arguments["raw_tool_schema_bytes_by_artifact_id"] = artifacts
    return artifacts


@pytest.mark.parametrize(
    "requested,core_ids,shared,kind",
    [
        ({}, (), False, "runtime"),
        ({}, ("managed-agent",), False, "runtime"),
        ({"code-fixer": ()}, (), False, "runtime"),
        ({"code-fixer": ("repository-read",)}, (), False, "runtime"),
        ({"code-fixer": ("repository-read",)}, (), True, "mcp"),
        (
            {"code-fixer": ("repository-read",), "verifier": ("knowledge",)},
            ("judge",),
            True,
            "domain",
        ),
    ],
)
def test_native_exact_schemas_and_all_consuming_edges(
    native_inputs, requested, core_ids, shared, kind
):
    artifacts = schema_candidate(
        native_inputs, requested=requested, core_ids=core_ids, shared=shared, kind=kind
    )
    before = copy.deepcopy(native_inputs)
    result = facade.verify_configuration_support_tool_schemas(
        **native_inputs, cancel_event=threading.Event()
    )
    content = result.support_tool_schemas
    assert {x.artifact_id: x.content_bytes for x in content.artifacts} == artifacts
    assert len(content.references) == 2 * sum(len(x) for x in requested.values())
    assert result.bindings.support_role_bindings.unchecked_core_role_ids == tuple(sorted(core_ids))
    originals = result.bindings.instructions.catalogs.references.assembly
    assert (
        originals.configuration.public_key_spki_sha256
        != originals.release.manifest.public_key_spki_sha256
    )
    assert originals.configuration.revision_bytes == before["raw_revision"]
    assert originals.release.manifest.manifest_bytes == before["raw_manifest"]
    assert result.qualified_for_runtime is content.qualified_for_runtime is False
    assert native_inputs == before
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
def test_native_signed_semantic_negatives_complete_predecessor(native_inputs, monkeypatch, raw):
    schema_candidate(native_inputs, raw=raw)
    original = facade.verify_configuration_support_role_bindings
    completed = []

    def observe(**kwargs):
        result = original(**kwargs)
        completed.append(result)
        return result

    monkeypatch.setattr(facade, "verify_configuration_support_role_bindings", observe)
    with pytest.raises(ValueError, match=PREFIX):
        facade.verify_configuration_support_tool_schemas(
            **native_inputs, cancel_event=threading.Event()
        )
    assert len(completed) == 1


@pytest.mark.parametrize("change", ["missing", "extra", "tampered", "wrong-id", "metadata"])
def test_native_unsigned_payload_cannot_replace_signed_reference(native_inputs, change):
    artifacts = schema_candidate(native_inputs)
    if change == "missing":
        artifacts.pop("unqualified-input-schema")
    elif change == "tampered":
        artifacts["unqualified-input-schema"] = b"{}"
    elif change == "wrong-id":
        artifacts["alias"] = artifacts.pop("unqualified-input-schema")
    else:
        artifacts["unqualified-model-metadata" if change == "metadata" else "extra"] = b"{}"
    with pytest.raises(ValueError, match=PREFIX):
        facade.verify_configuration_support_tool_schemas(
            **native_inputs, cancel_event=threading.Event()
        )


@pytest.mark.parametrize("field", ["configuration_bundle_bytes", "release_bundle_bytes"])
def test_each_original_signature_failure_prevents_new_checker(native_inputs, monkeypatch, field):
    schema_candidate(native_inputs)
    bundle = strict_json(native_inputs[field])
    bundle["messageSignature"]["signature"] = base64.b64encode(b"invalid signature").decode()
    native_inputs[field] = canonical_json(bundle)
    if field == "release_bundle_bytes":
        native_inputs["release_signature"]["bundle_digest"] = sha(native_inputs[field])

    def deny(**kwargs):
        pytest.fail("schema checker ran after invalid original signature")

    monkeypatch.setattr(facade, "_check_support_tool_schemas", deny)
    with pytest.raises(ValueError):
        facade.verify_configuration_support_tool_schemas(
            **native_inputs, cancel_event=threading.Event()
        )


def test_capture_forwarding_original_signatures_and_no_new_io(native_inputs, monkeypatch):
    artifacts = schema_candidate(native_inputs)
    before = copy.deepcopy(native_inputs)
    event = threading.Event()
    previous = facade.verify_configuration_support_role_bindings
    original_verify = facade._protected_key.verify_blob
    forwarded, retained, verified = [], [], []

    def verify(**kwargs):
        result = original_verify(**kwargs)
        verified.append(sha(kwargs["raw_blob"]))
        return result

    def deny(*args, **kwargs):
        pytest.fail("new schema-content stage performed I/O")

    def predecessor(**kwargs):
        assert kwargs["cancel_event"] is event
        forwarded.append(copy.deepcopy({k: v for k, v in kwargs.items() if k != "cancel_event"}))
        result = previous(**kwargs)
        retained.append(result)
        artifacts.clear()
        closed.setattr(builtins, "open", deny)
        closed.setattr(io, "open", deny)
        closed.setattr(os, "open", deny)
        closed.setattr(facade, "_schemas", deny)
        return result

    monkeypatch.setattr(facade, "verify_configuration_support_role_bindings", predecessor)
    monkeypatch.setattr(facade._protected_key, "verify_blob", verify)
    with monkeypatch.context() as closed:
        result = facade.verify_configuration_support_tool_schemas(
            **native_inputs, cancel_event=event
        )
    expected = {k: v for k, v in before.items() if k != "raw_tool_schema_bytes_by_artifact_id"}
    assert forwarded == [expected]
    assert verified == [sha(before["raw_revision"]), sha(before["raw_manifest"])]
    assert result.bindings is retained[0]
    assert {
        x.artifact_id: x.content_bytes for x in result.support_tool_schemas.artifacts
    } == before["raw_tool_schema_bytes_by_artifact_id"]


def test_required_explicit_public_surface():
    previous = inspect.signature(facade.verify_configuration_support_role_bindings).parameters
    current = inspect.signature(facade.verify_configuration_support_tool_schemas).parameters
    assert set(current) == set(previous) | {"raw_tool_schema_bytes_by_artifact_id"}
    assert all(
        p.kind is inspect.Parameter.KEYWORD_ONLY and p.default is inspect.Parameter.empty
        for p in current.values()
    )


def test_snapshot_invalidity_precedes_original_verifier(inputs, monkeypatch):
    schema_candidate(inputs)
    inputs["raw_tool_schema_bytes_by_artifact_id"] = []

    def deny(**kwargs):
        pytest.fail("invalid map reached signature path")

    monkeypatch.setattr(facade, "verify_configuration_support_role_bindings", deny)
    with pytest.raises(ValueError, match=PREFIX):
        facade.verify_configuration_support_tool_schemas(**inputs, cancel_event=threading.Event())


@pytest.mark.parametrize("stage", ["predecessor", "publication"])
def test_native_cancellation_between_composition_stages(native_inputs, monkeypatch, stage):
    schema_candidate(native_inputs)
    event = threading.Event()
    name = (
        "verify_configuration_support_role_bindings"
        if stage == "predecessor"
        else "_check_support_tool_schemas"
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
        facade.verify_configuration_support_tool_schemas(**native_inputs, cancel_event=event)
    assert len(completed) == 1
