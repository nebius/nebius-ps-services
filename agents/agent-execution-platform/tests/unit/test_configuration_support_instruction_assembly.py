"""Original signed inputs compose into content observations, never admission."""

import base64
import copy
import dataclasses
import inspect
import threading
import traceback
from pathlib import Path

import pytest
from tests.unit import test_configuration_assembly as assembly_fixtures
from tests.unit.test_configuration_agent_catalog_assembly import (
    _unchecked_arguments,
    catalog_candidate,
)
from tests.unit.test_configuration_agent_catalog_sources import (
    CORE_ROLES,
    HostileBytes,
    HostileMap,
    sha,
)
from tests.unit.test_configuration_permission_assembly import resign
from tests.unit.test_configuration_support_instruction_sources import (
    PREFIX,
    add_instruction_carriers,
    write_resources,
)

from ai_support import configuration_artifacts as facade
from ai_support import configuration_support_instruction_sources as owner
from ai_support.contracts import canonical_json, strict_json

inputs = assembly_fixtures.inputs
native_inputs = assembly_fixtures.native_inputs
ROOT = Path(__file__).resolve().parents[2]
DELEGATION = "skills/support-orchestration/references/delegation.md"
ROLE_SKILLS = {
    "code-fixer": {"support-code-fix", "support-context-management", "support-orchestration"},
    "verifier": {"support-context-management", "support-evidence-query", "support-verification"},
}


def expected_sources(selected):
    """Explicit independent expected subset for the two canonical test roles."""
    skills = set().union(*(ROLE_SKILLS[role] for role in selected if role not in CORE_ROLES))
    references = {DELEGATION} if "code-fixer" in selected else set()
    paths = {"skills/" + identity + "/SKILL.md" for identity in skills} | references
    sources = {
        path: (ROOT / "docs/contracts/support-agent-skills" / path).read_bytes()
        for path in sorted(paths)
    }
    return tuple(sorted(skills)), tuple(sorted(references)), sources


def instruction_candidate(arguments, selected=("code-fixer", "verifier")):
    """Explicit pytest-owned packaged files with genuine independent signatures."""
    catalog_identities = catalog_candidate(arguments, selected)
    skills, references, sources = expected_sources(selected)
    manifest = strict_json(arguments["raw_manifest"])
    identities = add_instruction_carriers(manifest, sources)
    arguments["raw_support_instruction_sources_by_path"] = sources
    write_resources(facade.DATA, sources)
    resign(arguments, strict_json(arguments["raw_payload"]), manifest)
    return skills, references, identities, catalog_identities


def replace_authenticated_catalog(arguments, manifest, identities, path, content):
    raw = canonical_json(content)
    arguments["raw_agent_catalog_sources_by_path"][path] = raw
    (facade.DATA / path).write_bytes(raw)
    artifact = next(row for row in manifest["artifacts"] if row["artifact_id"] == identities[path])
    artifact["digest"] = sha(raw)
    for evidence in artifact["evidence"]:
        evidence["subject_digest"] = artifact["digest"]


@pytest.mark.parametrize(
    "selected",
    [(), ("managed-agent",), ("code-fixer",), ("code-fixer", "verifier")],
    ids=["empty", "general-core", "code-fixer", "shared-support"],
)
def test_native_original_signatures_bind_exact_required_individual_sources(native_inputs, selected):
    skills, references, identities, catalog_identities = instruction_candidate(
        native_inputs, selected
    )
    before = copy.deepcopy(native_inputs)
    result = facade.verify_configuration_support_instruction_sources(
        **native_inputs, cancel_event=threading.Event()
    )
    original = result.catalogs.references
    assert (
        original.assembly.configuration.public_key_spki_sha256
        != original.assembly.release.manifest.public_key_spki_sha256
    )
    assert original.assembly.configuration.revision_bytes == before["raw_revision"]
    assert original.assembly.release.manifest.manifest_bytes == before["raw_manifest"]
    observation = result.support_instruction_sources
    assert observation.required_skill_ids == skills
    assert observation.required_reference_paths == references
    assert observation.selected_support_role_ids == tuple(sorted(set(selected) - set(CORE_ROLES)))
    assert tuple(row.source_path for row in observation.sources) == tuple(sorted(identities))
    for row in observation.sources:
        assert row.artifact_id == identities[row.source_path]
        assert row.artifact_id not in {
            *catalog_identities.values(),
            original.references.registry_artifact_id,
        }
        assert (
            row.source_bytes == before["raw_support_instruction_sources_by_path"][row.source_path]
        )
        assert row.source_sha256 == row.packaged_source_sha256 == sha(row.source_bytes)
    assert result.qualified_for_runtime is observation.qualified_for_runtime is False
    assert result.catalogs.qualified_for_runtime is False
    assert all(
        not hasattr(result, name)
        for name in (
            "dependency_closure_verified",
            "tool_grants",
            "active_generation",
            "compiled_catalog_digest",
        )
    )
    assert "instruction-" not in repr(result)
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.catalogs = None
    # CPython 3.12/3.13 reject init=False replacement using different classes.
    with pytest.raises((TypeError, ValueError), match="init=False"):
        dataclasses.replace(result, qualified_for_runtime=True)
    assert native_inputs == before
    if not observation.selected_support_role_ids:
        assert not identities and not (facade.DATA / "support-agent-skills").exists()


def test_instruction_snapshot_precedes_original_verification_and_capture_follows_authentication(
    native_inputs, monkeypatch
):
    _, _, identities, _ = instruction_candidate(native_inputs)
    before = copy.deepcopy(native_inputs)
    event = threading.Event()
    original_snapshot = facade._snapshot_support_instruction_inputs
    original_catalogs = facade.verify_configuration_agent_catalog_sources
    original_capture = facade._capture_support_instruction_resources
    original_read = owner._read_support_instruction_resource
    original_verify = facade._protected_key.verify_blob
    snapshots, forwards, authenticated, reads, verified = [], [], [], [], []

    def snapshot(**kwargs):
        result = original_snapshot(**kwargs)
        snapshots.append(result)
        return result

    def catalogs(**kwargs):
        assert len(snapshots) == 1 and not reads
        forwards.append(
            copy.deepcopy({key: value for key, value in kwargs.items() if key != "cancel_event"})
        )
        assert kwargs["cancel_event"] is event
        result = original_catalogs(**kwargs)
        authenticated.append(result)
        # Selection must use authenticated immutable observations, not these containers.
        native_inputs["raw_support_instruction_sources_by_path"].clear()
        native_inputs["raw_agent_catalog_sources_by_path"].clear()
        return result

    def read(**kwargs):
        assert len(authenticated) == 1 and len(verified) == 2
        reads.append(kwargs["source_path"])
        return original_read(**kwargs)

    def capture(**kwargs):
        result = original_capture(**kwargs)
        for path in identities:
            (facade.DATA / "support-agent-skills" / path).write_bytes(b"replacement after capture")
        return result

    def verify(**kwargs):
        result = original_verify(**kwargs)
        verified.append(sha(kwargs["raw_blob"]))
        return result

    monkeypatch.setattr(facade, "_snapshot_support_instruction_inputs", snapshot)
    monkeypatch.setattr(facade, "verify_configuration_agent_catalog_sources", catalogs)
    monkeypatch.setattr(facade, "_capture_support_instruction_resources", capture)
    monkeypatch.setattr(owner, "_read_support_instruction_resource", read)
    monkeypatch.setattr(facade._protected_key, "verify_blob", verify)
    result = facade.verify_configuration_support_instruction_sources(
        **native_inputs, cancel_event=event
    )
    assert len(snapshots) == len(forwards) == len(authenticated) == 1
    assert forwards[0] == {
        key: value
        for key, value in before.items()
        if key != "raw_support_instruction_sources_by_path"
    }
    assert reads == sorted(identities)
    assert verified == [sha(before["raw_revision"]), sha(before["raw_manifest"])]
    assert result.catalogs is authenticated[0]
    assert {
        row.source_path: row.source_bytes for row in result.support_instruction_sources.sources
    } == before["raw_support_instruction_sources_by_path"]


@pytest.mark.parametrize(
    "case",
    [
        "missing_carrier",
        "ambiguous_carrier",
        "digest",
        "byte_substitution",
        "missing_reference",
        "extra_source",
        "unknown_dependency",
        "cycle",
        "executable_declaration",
        "missing_skill",
        "missing_reference_declaration",
    ],
)
def test_correctly_resigned_semantic_negatives_fail_after_both_real_signatures(
    native_inputs, monkeypatch, case
):
    _, _, identities, catalog_ids = instruction_candidate(native_inputs, ("code-fixer",))
    manifest = strict_json(native_inputs["raw_manifest"])
    path = DELEGATION
    artifact = next(row for row in manifest["artifacts"] if row["artifact_id"] == identities[path])
    if case == "missing_carrier":
        manifest["artifacts"].remove(artifact)
    elif case == "ambiguous_carrier":
        duplicate = copy.deepcopy(artifact)
        duplicate.update(artifact_id="ambiguous-instruction", version="0.0.299")
        manifest["artifacts"].append(duplicate)
    elif case == "digest":
        artifact["digest"] = "b" * 64
    elif case == "byte_substitution":
        native_inputs["raw_support_instruction_sources_by_path"][path] += b"\n"
        artifact["digest"] = sha(native_inputs["raw_support_instruction_sources_by_path"][path])
    elif case == "missing_reference":
        native_inputs["raw_support_instruction_sources_by_path"].pop(path)
    elif case == "extra_source":
        native_inputs["raw_support_instruction_sources_by_path"][
            "skills/support-code-review/SKILL.md"
        ] = b"unselected"
    elif case == "missing_reference_declaration":
        path = "support-agent-skills/catalog.json"
        content = strict_json(native_inputs["raw_agent_catalog_sources_by_path"][path])
        role = next(row for row in content["roles"] if row["role_id"] == "code-fixer")
        del role["required_references"]
        replace_authenticated_catalog(native_inputs, manifest, catalog_ids, path, content)
    else:
        path = "capabilities.json"
        content = strict_json(native_inputs["raw_agent_catalog_sources_by_path"][path])
        row = next(row for row in content["skills"] if row["skill_id"] == "support-code-fix")
        if case == "unknown_dependency":
            row["depends_on_skill_ids"] = ["unknown-private-skill"]
        elif case == "cycle":
            row["depends_on_skill_ids"] = ["support-code-fix"]
        elif case == "executable_declaration":
            row["content_kind"] = "executable"
        else:
            content["skills"].remove(row)
        replace_authenticated_catalog(native_inputs, manifest, catalog_ids, path, content)
    for evidence in artifact["evidence"]:
        evidence["subject_digest"] = artifact["digest"]
    resign(native_inputs, strict_json(native_inputs["raw_payload"]), manifest)
    original = facade._protected_key.verify_blob
    verified = []

    def verify(**kwargs):
        result = original(**kwargs)
        verified.append(sha(kwargs["raw_blob"]))
        return result

    monkeypatch.setattr(facade._protected_key, "verify_blob", verify)
    before = copy.deepcopy(native_inputs)
    with pytest.raises(ValueError, match=PREFIX) as raised:
        facade.verify_configuration_support_instruction_sources(
            **native_inputs, cancel_event=threading.Event()
        )
    assert verified == [sha(before["raw_revision"]), sha(before["raw_manifest"])]
    assert native_inputs == before
    assert "unknown-private-skill" not in "".join(traceback.format_exception(raised.value))


@pytest.mark.parametrize("side", ["configuration", "release"])
def test_instruction_contents_cannot_bypass_either_original_signature(
    native_inputs, monkeypatch, side
):
    instruction_candidate(native_inputs)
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
        "_select_support_instruction_sources",
        lambda **_: pytest.fail("unauthenticated originals reached instruction selection"),
    )
    original = facade._protected_key.verify_blob
    attempted = []

    def verify(**kwargs):
        attempted.append(sha(kwargs["raw_blob"]))
        return original(**kwargs)

    monkeypatch.setattr(facade._protected_key, "verify_blob", verify)
    with pytest.raises((ValueError, RuntimeError)):
        facade.verify_configuration_support_instruction_sources(
            **native_inputs, cancel_event=threading.Event()
        )
    expected = [sha(native_inputs["raw_revision"])]
    if side == "release":
        expected.append(sha(native_inputs["raw_manifest"]))
    assert attempted == expected


@pytest.mark.parametrize(
    "value",
    [None, [], HostileMap(), {"skills/alpha/SKILL.md": HostileBytes(b"x")}],
    ids=["none", "list", "hostile-map", "hostile-bytes"],
)
def test_invalid_instruction_input_fails_before_original_verifier(inputs, monkeypatch, value):
    arguments = _unchecked_arguments(inputs, {})
    arguments["raw_support_instruction_sources_by_path"] = value
    monkeypatch.setattr(
        facade,
        "verify_configuration_agent_catalog_sources",
        lambda **_: pytest.fail("invalid new input reached original verifier"),
    )
    with pytest.raises(ValueError, match=PREFIX):
        facade.verify_configuration_support_instruction_sources(
            **arguments, cancel_event=threading.Event()
        )


@pytest.mark.parametrize("phase", ["capture", "return"])
def test_native_cancellation_preserves_the_same_event_after_authentication(
    native_inputs, monkeypatch, phase
):
    instruction_candidate(native_inputs)
    event = threading.Event()
    if phase == "capture":
        original = owner._read_support_instruction_resource

        def read(**kwargs):
            result = original(**kwargs)
            assert kwargs["cancel_event"] is event
            event.set()
            return result

        monkeypatch.setattr(owner, "_read_support_instruction_resource", read)
    else:
        original = facade._check_support_instruction_sources

        def check(**kwargs):
            result = original(**kwargs)
            assert kwargs["cancel_event"] is event
            event.set()
            return result

        monkeypatch.setattr(facade, "_check_support_instruction_sources", check)
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        facade.verify_configuration_support_instruction_sources(**native_inputs, cancel_event=event)


@pytest.mark.parametrize(
    "field",
    [
        "catalogs",
        "selection",
        "selected_support_role_ids",
        "required_source_paths",
        "packaged_sources",
        "data",
        "qualified_for_runtime",
        "preverified",
    ],
)
def test_public_facade_accepts_only_original_inputs_and_new_instruction_map(inputs, field):
    parameters = inspect.signature(
        facade.verify_configuration_support_instruction_sources
    ).parameters
    original = inspect.signature(facade.verify_configuration_agent_catalog_sources).parameters
    assert set(parameters) == set(original) | {"raw_support_instruction_sources_by_path"}
    assert all(value.kind is inspect.Parameter.KEYWORD_ONLY for value in parameters.values())
    arguments = _unchecked_arguments(inputs, {})
    arguments["raw_support_instruction_sources_by_path"] = {}
    with pytest.raises(TypeError, match="unexpected keyword"):
        facade.verify_configuration_support_instruction_sources(
            **arguments, **{field: object()}, cancel_event=threading.Event()
        )
