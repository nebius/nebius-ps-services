"""Retained synthetic declarations: content selection never supplies authority."""

import builtins
import copy
import dataclasses
import hashlib
import io
import json
import urllib.request
from asyncio import CancelledError
from concurrent.futures import CancelledError as FutureCancelledError
from pathlib import Path

import pytest
from tests.unit.test_configuration_references import documents, reseal
from tests.unit.test_knowledge_records import documents as knowledge_documents

from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.knowledge import source_selection as owner

ROOT = Path(__file__).resolve().parents[2]
ERROR = "^knowledge_source_selection_input$"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


@pytest.fixture
def registry():
    return ContractRegistry(ROOT / "docs/contracts")


@pytest.fixture
def inputs():
    profile, declarations, manifest = documents()
    declarations["sources"] = [knowledge_documents()[0]]
    return profile, declarations, manifest


def arguments(inputs, registry):
    profile, declarations, manifest = inputs
    reseal(profile, declarations, manifest["artifacts"][-1])
    payload = copy.deepcopy(profile)
    payload["spec"].pop("configuration_digest")
    payload["spec"].pop("release_manifest_digest")
    profile["spec"]["configuration_digest"] = sha(canonical_json(payload))
    profile["spec"]["release_manifest_digest"] = sha(canonical_json(manifest))
    return {
        "profile_bytes": canonical_json(profile),
        "raw_manifest": canonical_json(manifest),
        "raw_registry": canonical_json(declarations),
        "registry": registry,
        "tenant_id": "tenant-example",
        "application_project_id": "project-example",
        "source_profile_id": "source-example",
        "corpus_id": "corpus-example",
    }


def deny_io(monkeypatch):
    calls = []

    def forbidden(*args, **kwargs):
        calls.append(True)
        raise AssertionError("selection attempted I/O or cached validation")

    monkeypatch.setattr(builtins, "open", forbidden)
    monkeypatch.setattr(io, "open", forbidden)
    monkeypatch.setattr(urllib.request, "urlopen", forbidden)
    monkeypatch.setattr(ContractRegistry, "validate", forbidden)
    return calls


@pytest.mark.parametrize("schema_root", ["docs/contracts", "src/ai_support/data"])
def test_exact_pins_detached_inert_result_without_io(inputs, monkeypatch, schema_root):
    registry = ContractRegistry(ROOT / schema_root)
    args = arguments(inputs, registry)
    source = inputs[1]["sources"][0]
    before = copy.deepcopy(inputs)
    expected_source = canonical_json(source)
    expected_schema = sha(canonical_json(registry.schema))
    with monkeypatch.context() as patch:
        calls = deny_io(patch)
        result = owner.select_markdown_source_profile(**args)
    assert calls == []
    assert inputs == before
    assert dataclasses.asdict(result) == {
        "source_profile_bytes": expected_source,
        "source_profile_sha256": sha(expected_source),
        "profile_sha256": sha(args["profile_bytes"]),
        "manifest_sha256": sha(args["raw_manifest"]),
        "registry_sha256": sha(args["raw_registry"]),
        "registry_content_sha256": inputs[1]["digest"],
        "registry_artifact_id": "registry-v2",
        "schema_content_sha256": expected_schema,
        "configuration_digest": inputs[0]["spec"]["configuration_digest"],
        **{
            key: args[key]
            for key in ("tenant_id", "application_project_id", "source_profile_id", "corpus_id")
        },
    }
    for field in dataclasses.fields(result):
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(result, field.name, None)
    assert not hasattr(result, "__dict__")
    assert "tenant-example" not in repr(result)
    source["classification"] = "changed"
    registry.schema.clear()
    assert result.source_profile_bytes == expected_source
    assert result.schema_content_sha256 == expected_schema


@pytest.mark.parametrize(
    "field", ["tenant_id", "application_project_id", "source_profile_id", "corpus_id"]
)
@pytest.mark.parametrize("value", [None, 3, "", "x" * 513, "bad\0id", "bad\ud800", "missing"])
def test_selectors_refuse_invalid_or_unmatched(inputs, registry, field, value):
    args = arguments(inputs, registry)
    args[field] = value
    with pytest.raises(ValueError, match=ERROR):
        owner.select_markdown_source_profile(**args)


@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "duplicate",
        "foreign-duplicate",
        "foreign-tenant",
        "foreign-project",
        "provider",
        "children",
        "empty-corpora",
        "duplicate-corpora",
        "excess-corpora",
        "missing-corpus",
        "malformed",
    ],
)
def test_source_selection_refusals(inputs, registry, case):
    source = inputs[1]["sources"][0]
    if case == "missing":
        inputs[1]["sources"] = []
    elif case in {"duplicate", "foreign-duplicate"}:
        other = copy.deepcopy(source)
        if case == "foreign-duplicate":
            other["tenant_id"] = "foreign"
        inputs[1]["sources"].append(other)
    elif case in {"foreign-tenant", "foreign-project"}:
        source["tenant_id" if case == "foreign-tenant" else "application_project_id"] = "foreign"
    elif case == "provider":
        source["provider"] = "github"
    elif case == "children":
        source["include_children"] = True
    elif case == "empty-corpora":
        source["allowed_corpora"] = []
    elif case == "duplicate-corpora":
        source["allowed_corpora"] *= 2
    elif case == "excess-corpora":
        source["allowed_corpora"] += [f"extra-{i}" for i in range(16)]
    elif case == "missing-corpus":
        source["allowed_corpora"] = ["other"]
    else:
        del source["connection_id"]
    with pytest.raises(ValueError, match=ERROR):
        owner.select_markdown_source_profile(**arguments(inputs, registry))


def test_sixteen_corpora_and_unrelated_source_are_allowed(inputs, registry):
    source = inputs[1]["sources"][0]
    source["allowed_corpora"] += [f"extra-{i}" for i in range(15)]
    other = {**source, "source_profile_id": "another", "tenant_id": "foreign", "provider": "jira"}
    inputs[1]["sources"].append(other)
    result = owner.select_markdown_source_profile(**arguments(inputs, registry))
    assert json.loads(result.source_profile_bytes) == source


@pytest.mark.parametrize("field", ["profile_bytes", "raw_manifest", "raw_registry"])
@pytest.mark.parametrize(
    "case",
    [
        "empty",
        "oversize",
        "wrong-type",
        "noncanonical",
        "duplicate-key",
        "malformed",
        "wrong-schema",
        "nonfinite",
        "deep",
    ],
)
def test_document_refusals(inputs, registry, field, case):
    args = arguments(inputs, registry)
    replacements = {
        "empty": b"",
        "oversize": b" " * (1024 * 1024 + 1),
        "wrong-type": bytearray(args[field]),
        "noncanonical": b" " + args[field],
        "duplicate-key": b'{"x":1,"x":2}',
        "malformed": b"{",
        "wrong-schema": b"{}",
        "nonfinite": b'{"x":NaN}',
        "deep": b"[" * 100 + b"0" + b"]" * 100,
    }
    args[field] = replacements[case]
    with pytest.raises(ValueError, match=ERROR):
        owner.select_markdown_source_profile(**args)


@pytest.mark.parametrize(
    "pin",
    [
        "configuration",
        "manifest",
        "carrier",
        "inner",
        "policy",
        "duplicate-carrier",
        "carrier-kind",
    ],
)
def test_pin_and_carrier_refusals(inputs, registry, pin):
    args = arguments(inputs, registry)
    profile, declarations, manifest = inputs
    if pin == "configuration":
        profile["spec"]["configuration_digest"] = "0" * 64
    elif pin == "manifest":
        profile["spec"]["release_manifest_digest"] = "0" * 64
    elif pin in {"carrier", "inner", "policy"}:
        if pin == "carrier":
            manifest["artifacts"][-1]["digest"] = "0" * 64
        elif pin == "inner":
            declarations["digest"] = "0" * 64
            manifest["artifacts"][-1]["digest"] = sha(canonical_json(declarations))
        else:
            profile["spec"]["policy_bundle_digest"] = "0" * 64
    elif pin == "duplicate-carrier":
        manifest["artifacts"].append(copy.deepcopy(manifest["artifacts"][-1]))
        manifest["artifacts"][-1]["artifact_id"] = "another-carrier"
    else:
        manifest["artifacts"][-1]["kind"] = "schema"
    if pin not in {"configuration", "manifest"}:
        payload = copy.deepcopy(profile)
        payload["spec"].pop("configuration_digest")
        payload["spec"].pop("release_manifest_digest")
        profile["spec"]["configuration_digest"] = sha(canonical_json(payload))
        profile["spec"]["release_manifest_digest"] = sha(canonical_json(manifest))
    args.update(
        profile_bytes=canonical_json(profile),
        raw_manifest=canonical_json(manifest),
        raw_registry=canonical_json(declarations),
    )
    with pytest.raises(ValueError, match=ERROR):
        owner.select_markdown_source_profile(**args)


@pytest.mark.parametrize(
    "definition", ["DeploymentProfile", "ReleaseManifest", "RegistryBundle", "SourceProfile"]
)
@pytest.mark.parametrize(
    "reference", ["https://example.invalid/schema.json", "file:///unread-schema.json"]
)
def test_all_validators_refuse_external_references_without_io(
    inputs, registry, monkeypatch, definition, reference
):
    args = arguments(inputs, registry)
    registry.schema["$defs"][definition] = {"$ref": reference}
    # Reach the selected-source validator independently of RegistryBundle's items.
    if definition == "SourceProfile":
        registry.schema["$defs"]["RegistryBundle"]["properties"]["sources"]["items"] = {
            "type": "object"
        }
    with monkeypatch.context() as patch:
        calls = deny_io(patch)
        with pytest.raises(ValueError, match=ERROR):
            owner.select_markdown_source_profile(**args)
    assert calls == []


def test_all_validators_use_one_detached_schema_snapshot(inputs, registry, monkeypatch):
    args = arguments(inputs, registry)
    expected_schema = sha(canonical_json(registry.schema))
    real_validate = owner._validate
    seen = []

    def validate(snapshot, name, value):
        seen.append(snapshot)
        registry.schema.clear()
        return real_validate(snapshot, name, value)

    real_correspondence = owner._registry_correspondence

    def correspondence(**kwargs):
        seen.append(kwargs["schema"])
        return real_correspondence(**kwargs)

    monkeypatch.setattr(owner, "_validate", validate)
    monkeypatch.setattr(owner, "_registry_correspondence", correspondence)
    result = owner.select_markdown_source_profile(**args)
    assert len(seen) == 4 and all(schema is seen[0] for schema in seen)
    assert seen[0] is not registry.schema
    assert result.schema_content_sha256 == expected_schema


def test_changed_inputs_and_schema_change_corresponding_pins(inputs, registry):
    before = owner.select_markdown_source_profile(**arguments(inputs, registry))
    inputs[1]["sources"][0]["classification"] = "changed"
    after = owner.select_markdown_source_profile(**arguments(inputs, registry))
    for field in (
        "source_profile_bytes",
        "source_profile_sha256",
        "profile_sha256",
        "manifest_sha256",
        "registry_sha256",
        "registry_content_sha256",
        "configuration_digest",
    ):
        assert getattr(after, field) != getattr(before, field)
    assert after.schema_content_sha256 == before.schema_content_sha256
    registry.schema["description"] = "new schema observation"
    changed_schema = owner.select_markdown_source_profile(**arguments(inputs, registry))
    assert changed_schema.schema_content_sha256 != after.schema_content_sha256
    assert changed_schema.source_profile_bytes == after.source_profile_bytes


@pytest.mark.parametrize(
    "case",
    [
        "registry-subclass",
        "schema-subclass",
        "object",
        "oversize",
        "alias-expansion",
        "cycle",
        "deep",
        "too-many-nodes",
        "nonfinite",
        "surrogate",
    ],
)
def test_schema_preflight_refuses_before_serialization_or_validation(
    inputs, registry, monkeypatch, case
):
    args = arguments(inputs, registry)

    class EvilDict(dict):
        def items(self):
            raise AssertionError("custom schema hook")

    class RegistrySubclass(ContractRegistry):
        pass

    if case == "registry-subclass":
        args["registry"] = object.__new__(RegistrySubclass)
    elif case == "schema-subclass":
        registry.schema = EvilDict()
    elif case == "object":
        registry.schema = {"bad": object()}
    elif case == "oversize":
        registry.schema = {"large": "a" * (4 * 1024 * 1024)}
    elif case == "alias-expansion":
        shared = {"large": "a" * (1024 * 1024)}
        registry.schema = {"repeat": [shared] * 5}
    elif case == "cycle":
        registry.schema = {}
        registry.schema["cycle"] = registry.schema
    elif case == "deep":
        registry.schema = {}
        for _ in range(34):
            registry.schema = {"nested": registry.schema}
    elif case == "too-many-nodes":
        registry.schema = {"many": [None] * 100000}
    elif case == "nonfinite":
        registry.schema = {"bad": float("inf")}
    else:
        registry.schema = {"bad": "\ud800"}

    def forbidden(*args, **kwargs):
        raise AssertionError("unbounded schema reached serialization or validation")

    monkeypatch.setattr(owner, "canonical_json", forbidden)
    monkeypatch.setattr(owner, "_validate", forbidden)
    monkeypatch.setattr(owner.Draft202012Validator, "validate", forbidden)
    with pytest.raises(ValueError, match=ERROR):
        owner.select_markdown_source_profile(**args)


def test_selected_snapshot_is_bounded_even_with_more_permissive_schema(inputs, registry):
    registry.schema["$defs"]["SourceProfile"]["properties"]["classification"] = {"type": "string"}
    inputs[1]["sources"][0]["classification"] = "x" * (64 * 1024)
    with pytest.raises(ValueError, match=ERROR):
        owner.select_markdown_source_profile(**arguments(inputs, registry))


def test_invalid_loaded_schema_uses_stable_error(inputs, registry):
    args = arguments(inputs, registry)
    registry.schema["$defs"]["DeploymentProfile"]["type"] = "unknown-type"
    with pytest.raises(ValueError, match=ERROR):
        owner.select_markdown_source_profile(**args)


def test_invalid_regex_schema_uses_stable_error_without_io(inputs, registry, monkeypatch):
    args = arguments(inputs, registry)
    registry.schema["$defs"]["SourceProfile"]["properties"]["classification"]["pattern"] = "["
    with monkeypatch.context() as patch:
        calls = deny_io(patch)
        with pytest.raises(ValueError, match=ERROR):
            owner.select_markdown_source_profile(**args)
    assert calls == []


def test_permissive_schema_mutable_carrier_is_refused_without_io(inputs, registry, monkeypatch):
    inputs[2]["artifacts"][-1]["artifact_id"] = ["synthetic-carrier"]
    registry.schema["$defs"]["ReleaseArtifact"]["properties"]["artifact_id"] = {}
    args = arguments(inputs, registry)
    with monkeypatch.context() as patch:
        calls = deny_io(patch)
        with pytest.raises(ValueError, match=ERROR):
            owner.select_markdown_source_profile(**args)
    assert calls == []


@pytest.mark.parametrize("value", [{"id": "carrier"}, None, True, 1, "", "x" * 513, "bad\0id"])
def test_permissive_schema_carrier_requires_bounded_plain_string(inputs, registry, value):
    inputs[2]["artifacts"][-1]["artifact_id"] = value
    registry.schema["$defs"]["ReleaseArtifact"]["properties"]["artifact_id"] = {}
    with pytest.raises(ValueError, match=ERROR):
        owner.select_markdown_source_profile(**arguments(inputs, registry))


def test_permissive_schema_carrier_accepts_bounded_string(inputs, registry):
    inputs[2]["artifacts"][-1]["artifact_id"] = "x" * 512
    registry.schema["$defs"]["ReleaseArtifact"]["properties"]["artifact_id"] = {}
    result = owner.select_markdown_source_profile(**arguments(inputs, registry))
    assert type(result.registry_artifact_id) is str
    assert result.registry_artifact_id == "x" * 512


@pytest.mark.parametrize(
    "invalid",
    [
        {"type": "string", "pattern": "["},
        {"type": "string", "maxLength": "wrong"},
        {"type": "unknown"},
    ],
)
def test_detached_schema_semantics_checked_even_for_unselected_definitions(
    inputs, registry, monkeypatch, invalid
):
    args = arguments(inputs, registry)
    registry.schema["$defs"]["Unselected"] = invalid
    with monkeypatch.context() as patch:
        calls = deny_io(patch)
        with pytest.raises(ValueError, match=ERROR):
            owner.select_markdown_source_profile(**args)
    assert calls == []


@pytest.mark.parametrize(
    "error",
    [
        CancelledError(),
        FutureCancelledError(),
        KeyboardInterrupt(),
        SystemExit(),
        OSError(),
        MemoryError(),
        RuntimeError(),
    ],
)
def test_schema_validation_preserves_cancellation_and_system_errors(
    inputs, registry, monkeypatch, error
):
    args = arguments(inputs, registry)

    def interrupted(*args, **kwargs):
        raise error

    monkeypatch.setattr(owner.Draft202012Validator, "validate", interrupted)
    with pytest.raises(type(error)) as caught:
        owner.select_markdown_source_profile(**args)
    assert caught.value is error


def test_plain_string_and_exact_bytes_subclasses_refused(inputs, registry):
    class StringSubclass(str):
        pass

    class BytesSubclass(bytes):
        pass

    for field, value in (
        ("tenant_id", StringSubclass("tenant-example")),
        ("profile_bytes", BytesSubclass(b"{}")),
    ):
        args = arguments(inputs, registry)
        args[field] = value
        with pytest.raises(ValueError, match=ERROR):
            owner.select_markdown_source_profile(**args)
