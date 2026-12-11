"""Original signed registry enrichment and per-role mandatory skill requirements."""

import base64
import builtins
import copy
import dataclasses
import inspect
import io
import os
import threading

import pytest
from tests.unit import test_configuration_assembly as assembly_fixtures
from tests.unit.test_configuration_agent_catalog_assembly import _unchecked_arguments
from tests.unit.test_configuration_agent_catalog_sources import HostileBytes, sha
from tests.unit.test_configuration_permission_assembly import resign
from tests.unit.test_configuration_references import reseal
from tests.unit.test_configuration_support_instruction_assembly import (
    ROLE_SKILLS,
    replace_authenticated_catalog,
)
from tests.unit.test_configuration_support_role_binding_assembly import binding_candidate
from tests.unit.test_configuration_support_skill_requirements import (
    LIMIT,
    PREFIX,
    definition,
    source_skill,
)

from ai_support import configuration_artifacts as facade
from ai_support.contracts import canonical_json, strict_json

inputs = assembly_fixtures.inputs
native_inputs = assembly_fixtures.native_inputs
REQUIREMENTS = {
    "support-code-fix": ("repository-read",),
    "support-verification": ("knowledge",),
    "support-context-management": ("task-context",),
}


def reseal_originals(arguments, registry, manifest):
    payload = strict_json(arguments["raw_payload"])
    carrier = next(row for row in manifest["artifacts"] if row["artifact_id"] == "registry-v2")
    reseal(payload, registry, carrier)
    arguments["raw_registry"] = canonical_json(registry)
    resign(arguments, payload, manifest)


def skill_candidate(arguments, requested=None, core_ids=(), *, empty_requirements=False):
    requested = (
        {
            "code-fixer": ("repository-read", "task-context"),
            "verifier": ("knowledge", "task-context"),
        }
        if requested is None
        else requested
    )
    _, catalog_ids = binding_candidate(arguments, requested, core_ids)
    capabilities = strict_json(arguments["raw_agent_catalog_sources_by_path"]["capabilities.json"])
    by_id = {row["skill_id"]: row for row in capabilities["skills"]}
    registry = strict_json(arguments["raw_registry"])
    manifest = strict_json(arguments["raw_manifest"])
    # Canonical fixture roles have these explicit roots and no additional dependencies.
    required = set().union(*(ROLE_SKILLS[role] for role in requested))
    registry["skills"] = []
    for identity in sorted(required):
        source = by_id[identity]
        raw = arguments["raw_support_instruction_sources_by_path"][source["entrypoint"]]
        carrier = next(
            row
            for row in manifest["artifacts"]
            if row["catalog_id"] == "skill_bundle:aep-skills" and row["digest"] == sha(raw)
        )
        requirements = () if empty_requirements else REQUIREMENTS.get(identity, ())
        registry["skills"].append(
            definition(source, requirements, artifact_id=carrier["artifact_id"], raw=raw)
        )
    reseal_originals(arguments, registry, manifest)
    return requested, catalog_ids


@pytest.mark.parametrize(
    "requested,core,empty",
    [
        ({}, (), False),
        ({}, ("managed-agent",), False),
        ({"code-fixer": ()}, (), True),
        ({"code-fixer": ("repository-read", "task-context")}, (), False),
        (
            {
                "code-fixer": ("repository-read", "task-context"),
                "verifier": ("knowledge", "task-context"),
            },
            ("judge",),
            False,
        ),
    ],
    ids=["empty", "core-only", "empty-requirements", "one-role", "independent-roles"],
)
def test_native_typed_definitions_are_checked_per_role_without_runtime_authority(
    native_inputs, requested, core, empty
):
    skill_candidate(native_inputs, requested, core, empty_requirements=empty)
    before = copy.deepcopy(native_inputs)
    result = facade.verify_configuration_support_skill_requirements(
        **native_inputs, cancel_event=threading.Event()
    )
    original = result.bindings.instructions.catalogs.references
    assert (
        original.assembly.configuration.public_key_spki_sha256
        != original.assembly.release.manifest.public_key_spki_sha256
    )
    assert original.assembly.configuration.revision_bytes == before["raw_revision"]
    assert original.assembly.release.manifest.manifest_bytes == before["raw_manifest"]
    observations = result.support_skill_requirements
    assert tuple(row.role_id for row in observations.roles) == tuple(sorted(requested))
    for row in observations.roles:
        assert (
            row.mandatory_skill_ids
            == row.required_skill_ids
            == tuple(sorted(ROLE_SKILLS[row.role_id]))
        )
        expected = (
            set()
            if empty
            else set().union(
                *(REQUIREMENTS.get(identity, ()) for identity in ROLE_SKILLS[row.role_id])
            )
        )
        assert row.required_tool_profile_ids == tuple(sorted(expected))
        assert row.selected_tool_profile_ids == tuple(sorted(requested[row.role_id]))
    assert observations.unchecked_core_role_ids == tuple(sorted(core))
    assert observations.registry_sha256 == sha(before["raw_registry"])
    assert result.qualified_for_runtime is observations.qualified_for_runtime is False
    assert result.bindings.qualified_for_runtime is False
    assert "code-fixer" not in repr(result)
    assert all(
        not hasattr(result, field)
        for field in (
            "artifact_verified",
            "files_verified",
            "archive_verified",
            "dependency_closure_verified",
            "tool_grants",
            "compiled_catalog_digest",
        )
    )
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.bindings = None
    # CPython3.12/3.13 reject init=False replacement with different exception classes.
    with pytest.raises((TypeError, ValueError), match="init=False"):
        dataclasses.replace(result, qualified_for_runtime=True)
    assert native_inputs == before
    if not requested:
        assert not (facade.DATA / "support-agent-skills").exists()


@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "duplicate_selected",
        "duplicate_unused",
        "entrypoint",
        "unsigned_prefix",
        "content_kind",
        "dependency_disagreement",
        "ceiling_only",
        "cross_role",
        "shared_requirement_omitted",
        "external",
        "duplicate_root",
        "duplicate_source_dependency",
    ],
)
def test_correctly_resigned_semantic_failures_reach_new_boundary(native_inputs, monkeypatch, case):
    requested = (
        {"code-fixer": ("repository-read", "task-context"), "verifier": ("knowledge",)}
        if case == "shared_requirement_omitted"
        else None
    )
    _, catalog_ids = skill_candidate(native_inputs, requested)
    registry = strict_json(native_inputs["raw_registry"])
    manifest = strict_json(native_inputs["raw_manifest"])
    row = next(row for row in registry["skills"] if row["skill_id"] == "support-code-fix")
    if case == "missing":
        registry["skills"].remove(row)
    elif case in {"duplicate_selected", "duplicate_unused"}:
        extra = (
            copy.deepcopy(row)
            if case == "duplicate_selected"
            else definition(source_skill("unused"))
        )
        if case == "duplicate_unused":
            registry["skills"].append(extra)
            extra = copy.deepcopy(extra)
        extra["version"] = "different-version-same-id"
        registry["skills"].append(extra)
    elif case == "entrypoint":
        row["entrypoint"] = "skills/support-code-fix/OTHER.md"
    elif case == "unsigned_prefix":
        row["entrypoint"] = "support-code-fix/SKILL.md"
    elif case == "content_kind":
        row.update(content_kind="executable", execution_profile_id="synthetic-execution")
    elif case == "dependency_disagreement":
        row["depends_on_skill_ids"] = ["support-context-management"]
    elif case in {"ceiling_only", "cross_role", "external"}:
        row["required_tool_profile_ids"] = [
            {
                "ceiling_only": "agent-control",
                "cross_role": "knowledge",
                "external": "memory-submit",
            }[case]
        ]
    elif case == "shared_requirement_omitted":
        # The signed shared context skill still requires task-context for both roles.
        assert "task-context" not in requested["verifier"]
    elif case == "duplicate_root":
        path = "support-agent-skills/catalog.json"
        content = strict_json(native_inputs["raw_agent_catalog_sources_by_path"][path])
        role = next(role for role in content["roles"] if role["role_id"] == "code-fixer")
        role["required_skills"].append("support-code-fix")
        replace_authenticated_catalog(native_inputs, manifest, catalog_ids, path, content)
    else:
        path = "capabilities.json"
        content = strict_json(native_inputs["raw_agent_catalog_sources_by_path"][path])
        source = next(
            source for source in content["skills"] if source["skill_id"] == "support-code-fix"
        )
        source["depends_on_skill_ids"] = [
            "support-context-management",
            "support-context-management",
        ]
        row["depends_on_skill_ids"] = ["support-context-management"]
        replace_authenticated_catalog(native_inputs, manifest, catalog_ids, path, content)
    reseal_originals(native_inputs, registry, manifest)
    original = facade._protected_key.verify_blob
    verified = []

    def verify(**kwargs):
        result = original(**kwargs)
        verified.append(sha(kwargs["raw_blob"]))
        return result

    monkeypatch.setattr(facade._protected_key, "verify_blob", verify)
    before = copy.deepcopy(native_inputs)
    with pytest.raises(ValueError, match=PREFIX):
        facade.verify_configuration_support_skill_requirements(
            **native_inputs, cancel_event=threading.Event()
        )
    assert verified == [sha(before["raw_revision"]), sha(before["raw_manifest"])]
    assert native_inputs == before


def test_native_typed_archive_fields_and_individual_version_are_not_certified(native_inputs):
    skill_candidate(native_inputs)
    registry = strict_json(native_inputs["raw_registry"])
    registry["skills"][0].update(
        version="27.9.3",
        artifact_digest="f" * 64,
        files=[{"path": "unproved/OTHER.md", "sha256": "e" * 64}],
    )
    reseal_originals(native_inputs, registry, strict_json(native_inputs["raw_manifest"]))
    result = facade.verify_configuration_support_skill_requirements(
        **native_inputs, cancel_event=threading.Event()
    )
    assert len(result.support_skill_requirements.roles) == 2
    assert result.qualified_for_runtime is False
    assert not hasattr(result, "archive_verified") and not hasattr(result, "files_verified")


@pytest.mark.parametrize("field", ["depends_on_skill_ids", "required_tool_profile_ids"])
@pytest.mark.parametrize("count", [100, 101])
def test_native_original_schema_bounds_remain_authoritative_for_unreached_definitions(
    native_inputs, monkeypatch, field, count
):
    skill_candidate(native_inputs)
    registry = strict_json(native_inputs["raw_registry"])
    extra = definition(source_skill("unused-bounded"))
    extra[field] = ["unused-requirement-" + str(index) for index in range(count)]
    registry["skills"].append(extra)
    reseal_originals(native_inputs, registry, strict_json(native_inputs["raw_manifest"]))
    original = facade._protected_key.verify_blob
    verified = []

    def verify(**kwargs):
        result = original(**kwargs)
        verified.append(sha(kwargs["raw_blob"]))
        return result

    monkeypatch.setattr(facade._protected_key, "verify_blob", verify)
    if count == 100:
        result = facade.verify_configuration_support_skill_requirements(
            **native_inputs, cancel_event=threading.Event()
        )
        assert all(
            "unused-bounded" not in row.required_skill_ids
            for row in result.support_skill_requirements.roles
        )
    else:
        with pytest.raises(ValueError, match="^configuration_references_registry$"):
            facade.verify_configuration_support_skill_requirements(
                **native_inputs, cancel_event=threading.Event()
            )
    assert verified == [sha(native_inputs["raw_revision"]), sha(native_inputs["raw_manifest"])]


def test_native_registry_capture_forward_once_and_retained_inputs_need_no_new_io(
    native_inputs, monkeypatch
):
    skill_candidate(native_inputs)
    before = copy.deepcopy(native_inputs)
    event = threading.Event()
    original_snapshot = facade._snapshot_support_skill_registry
    original_bindings = facade.verify_configuration_support_role_bindings
    original_check = facade._check_support_skill_requirements
    original_verify = facade._protected_key.verify_blob
    snapshots, forwarded, retained, checks, verified = [], [], [], [], []

    def snapshot(raw_registry, cancel_event):
        assert cancel_event is event
        result = original_snapshot(raw_registry, cancel_event)
        snapshots.append(result)
        return result

    def deny(*args, **kwargs):
        pytest.fail("new skill-requirement phase attempted resource/schema I/O")

    def bindings(**kwargs):
        assert len(snapshots) == 1 and kwargs["raw_registry"] is snapshots[0]
        forwarded.append(
            copy.deepcopy({key: value for key, value in kwargs.items() if key != "cancel_event"})
        )
        result = original_bindings(**kwargs)
        retained.append(result)
        for path in native_inputs["raw_agent_catalog_sources_by_path"]:
            (facade.DATA / path).write_bytes(b"replaced after authenticated snapshot")
        for path in native_inputs["raw_support_instruction_sources_by_path"]:
            (facade.DATA / "support-agent-skills" / path).write_bytes(
                b"replaced after authenticated snapshot"
            )
        native_inputs["raw_registry"] = b"caller changed its argument container"
        native_inputs["raw_agent_catalog_sources_by_path"].clear()
        native_inputs["raw_support_instruction_sources_by_path"].clear()
        closed.setattr(builtins, "open", deny)
        closed.setattr(io, "open", deny)
        closed.setattr(os, "open", deny)
        closed.setattr(facade, "_schemas", deny)
        return result

    def check(**kwargs):
        assert kwargs["raw_registry"] is snapshots[0]
        assert kwargs["references"] is retained[0].instructions.catalogs.references.references
        assert kwargs["catalog_sources"] is retained[0].instructions.catalogs.catalog_sources
        assert kwargs["instruction_sources"] is retained[0].instructions.support_instruction_sources
        assert kwargs["role_bindings"] is retained[0].support_role_bindings
        checks.append(kwargs)
        return original_check(**kwargs)

    def verify(**kwargs):
        result = original_verify(**kwargs)
        verified.append(sha(kwargs["raw_blob"]))
        return result

    monkeypatch.setattr(facade, "_snapshot_support_skill_registry", snapshot)
    monkeypatch.setattr(facade, "verify_configuration_support_role_bindings", bindings)
    monkeypatch.setattr(facade, "_check_support_skill_requirements", check)
    monkeypatch.setattr(facade._protected_key, "verify_blob", verify)
    with monkeypatch.context() as closed:
        result = facade.verify_configuration_support_skill_requirements(
            **native_inputs, cancel_event=event
        )
    assert len(snapshots) == len(forwarded) == len(retained) == len(checks) == 1
    assert forwarded == [before]
    assert result.bindings is retained[0]
    assert result.support_skill_requirements.registry_sha256 == sha(before["raw_registry"])
    assert verified == [sha(before["raw_revision"]), sha(before["raw_manifest"])]


@pytest.mark.parametrize("side", ["configuration", "release"])
def test_enriched_skill_registry_cannot_bypass_either_original_signature(
    native_inputs, monkeypatch, side
):
    skill_candidate(native_inputs)
    key = side + "_bundle_bytes"
    bundle = strict_json(native_inputs[key])
    signature = bytearray(base64.b64decode(bundle["messageSignature"]["signature"]))
    signature[-1] ^= 1
    bundle["messageSignature"]["signature"] = base64.b64encode(signature).decode()
    native_inputs[key] = canonical_json(bundle)
    if side == "release":
        native_inputs["release_signature"]["bundle_digest"] = sha(native_inputs[key])
    monkeypatch.setattr(
        facade,
        "_check_support_skill_requirements",
        lambda **_: pytest.fail("unverified original reached new checker"),
    )
    original = facade._protected_key.verify_blob
    attempted = []

    def verify(**kwargs):
        attempted.append(sha(kwargs["raw_blob"]))
        return original(**kwargs)

    monkeypatch.setattr(facade._protected_key, "verify_blob", verify)
    with pytest.raises((ValueError, RuntimeError)):
        facade.verify_configuration_support_skill_requirements(
            **native_inputs, cancel_event=threading.Event()
        )
    expected = [sha(native_inputs["raw_revision"])]
    if side == "release":
        expected.append(sha(native_inputs["raw_manifest"]))
    assert attempted == expected


@pytest.mark.parametrize(
    "raw",
    [b"", b"x" * (LIMIT + 1), "{}", bytearray(b"{}"), memoryview(b"{}"), HostileBytes(b"{}")],
    ids=["empty", "oversized", "text", "bytearray", "memoryview", "hostile-bytes"],
)
def test_registry_capture_rejects_before_original_composition(inputs, monkeypatch, raw):
    arguments = _unchecked_arguments(inputs, {})
    arguments.update(raw_registry=raw, raw_support_instruction_sources_by_path={})
    monkeypatch.setattr(
        facade,
        "verify_configuration_support_role_bindings",
        lambda **_: pytest.fail("invalid registry reached74"),
    )
    with pytest.raises(ValueError, match=PREFIX):
        facade.verify_configuration_support_skill_requirements(
            **arguments, cancel_event=threading.Event()
        )


@pytest.mark.parametrize("phase", ["after-composition", "before-return"])
def test_native_cancellation_brackets_new_requirement_phase(native_inputs, monkeypatch, phase):
    skill_candidate(native_inputs)
    event = threading.Event()
    name = (
        "verify_configuration_support_role_bindings"
        if phase == "after-composition"
        else "_check_support_skill_requirements"
    )
    original = getattr(facade, name)

    def stop(**kwargs):
        result = original(**kwargs)
        assert kwargs["cancel_event"] is event
        event.set()
        return result

    monkeypatch.setattr(facade, name, stop)
    if phase == "after-composition":
        monkeypatch.setattr(
            facade,
            "_check_support_skill_requirements",
            lambda **_: pytest.fail("cancelled original result reached checker"),
        )
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        facade.verify_configuration_support_skill_requirements(**native_inputs, cancel_event=event)


@pytest.mark.parametrize(
    "field",
    [
        "bindings",
        "references",
        "catalog_sources",
        "instruction_sources",
        "role_bindings",
        "required_skill_ids",
        "selected_tool_profile_ids",
        "data",
        "preverified",
        "qualified_for_runtime",
    ],
)
def test_public_boundary_preserves_exact_original_signature_and_rejects_overrides(inputs, field):
    actual = inspect.signature(facade.verify_configuration_support_skill_requirements)
    original = inspect.signature(facade.verify_configuration_support_role_bindings)
    assert actual.parameters == original.parameters
    assert all(value.kind is inspect.Parameter.KEYWORD_ONLY for value in actual.parameters.values())
    arguments = _unchecked_arguments(inputs, {})
    arguments["raw_support_instruction_sources_by_path"] = {}
    with pytest.raises(TypeError, match="unexpected keyword"):
        facade.verify_configuration_support_skill_requirements(
            **arguments, **{field: object()}, cancel_event=threading.Event()
        )
