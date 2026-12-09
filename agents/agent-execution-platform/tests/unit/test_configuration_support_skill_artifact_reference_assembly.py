"""Original independent signatures compose into partial references, never membership."""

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
from tests.unit.test_configuration_support_instruction_assembly import (
    ROLE_SKILLS,
    expected_sources,
    replace_authenticated_catalog,
)
from tests.unit.test_configuration_support_instruction_sources import write_resources
from tests.unit.test_configuration_support_skill_artifact_references import LIMIT, PREFIX
from tests.unit.test_configuration_support_skill_requirement_assembly import (
    reseal_originals,
    skill_candidate,
)
from tests.unit.test_configuration_support_skill_requirements import definition, source_skill

from ai_support import configuration_artifacts as facade
from ai_support.contracts import canonical_json, strict_json

inputs = assembly_fixtures.inputs
native_inputs = assembly_fixtures.native_inputs


def observe_originals(monkeypatch):
    """Wrap actual owners, preserving cryptographic work and exact return values."""
    completed, verified = [], []
    original = facade.verify_configuration_support_skill_requirements
    original_verify = facade._protected_key.verify_blob

    def requirements(**kwargs):
        result = original(**kwargs)
        completed.append(result)
        return result

    def verify(**kwargs):
        result = original_verify(**kwargs)
        verified.append(sha(kwargs["raw_blob"]))
        return result

    monkeypatch.setattr(facade, "verify_configuration_support_skill_requirements", requirements)
    monkeypatch.setattr(facade._protected_key, "verify_blob", verify)
    return completed, verified


def distinct_bundle(registry, manifest):
    artifact = next(
        row for row in manifest["artifacts"] if row["artifact_id"] == "skill_bundle:aep-skills"
    )
    for row in registry["skills"]:
        row.update(artifact_id=artifact["artifact_id"], artifact_digest=artifact["digest"])


@pytest.mark.parametrize(
    "separate", [False, True], ids=["entrypoint-carrier", "distinct-bundle-carrier"]
)
@pytest.mark.parametrize(
    "selected",
    [(), ("code-fixer",), ("code-fixer", "verifier")],
    ids=["core-only", "one-role", "shared-roles"],
)
def test_native_exact_references_keep_bundle_and_instruction_carriers_independent(
    native_inputs, monkeypatch, separate, selected
):
    profiles = {
        "code-fixer": ("repository-read", "task-context"),
        "verifier": ("knowledge", "task-context"),
    }
    requested = {role: profiles[role] for role in selected}
    skill_candidate(native_inputs, requested, ("managed-agent",))
    registry, manifest = (
        strict_json(native_inputs["raw_registry"]),
        strict_json(native_inputs["raw_manifest"]),
    )
    if separate:
        distinct_bundle(registry, manifest)
        reseal_originals(native_inputs, registry, manifest)
    before = copy.deepcopy(native_inputs)
    completed, verified = observe_originals(monkeypatch)
    result = facade.verify_configuration_support_skill_artifact_references(
        **native_inputs, cancel_event=threading.Event()
    )
    assert len(completed) == 1 and result.requirements is completed[0]
    assert verified == [sha(before["raw_revision"]), sha(before["raw_manifest"])]
    originals = result.requirements.bindings.instructions.catalogs.references.assembly
    assert (
        originals.configuration.public_key_spki_sha256
        != originals.release.manifest.public_key_spki_sha256
    )
    assert originals.configuration.revision_bytes == before["raw_revision"]
    assert originals.release.manifest.manifest_bytes == before["raw_manifest"]
    observations = result.support_skill_artifact_references
    expected = tuple(sorted(set().union(*(ROLE_SKILLS[role] for role in selected))))
    assert tuple(row.skill_id for row in observations.skills) == expected
    assert observations.selected_support_role_ids == tuple(sorted(selected))
    assert observations.unchecked_core_role_ids == ("managed-agent",)
    assert observations.registry_sha256 == sha(before["raw_registry"])
    assert observations.manifest_sha256 == sha(before["raw_manifest"])
    by_id = {row["skill_id"]: row for row in registry["skills"]}
    for row in observations.skills:
        path = "skills/" + row.skill_id + "/SKILL.md"
        raw = before["raw_support_instruction_sources_by_path"][path]
        carrier = next(
            item
            for item in manifest["artifacts"]
            if item["catalog_id"] == "skill_bundle:aep-skills" and item["digest"] == sha(raw)
        )
        assert row.entrypoint == path and row.entrypoint_sha256 == sha(raw)
        assert row.artifact_id == by_id[row.skill_id]["artifact_id"]
        assert row.artifact_digest == by_id[row.skill_id]["artifact_digest"]
        assert row.instruction_artifact_id == carrier["artifact_id"]
        assert (row.artifact_id != row.instruction_artifact_id) is separate
    for value in (result, observations, *observations.skills):
        assert value.qualified_for_runtime is False
        assert not hasattr(value, "__dict__")
        assert "support-code-fix" not in repr(value)
        with pytest.raises(dataclasses.FrozenInstanceError):
            value.qualified_for_runtime = True
        # Supported CPython 3.12/3.13 differ in the init=False error class.
        with pytest.raises((TypeError, ValueError), match="init=False"):
            dataclasses.replace(value, qualified_for_runtime=True)
        assert all(
            not hasattr(value, field)
            for field in (
                "archive_verified",
                "files_verified",
                "artifact_membership_verified",
                "tool_grants",
            )
        )
    assert native_inputs == before
    if not selected:
        assert not (facade.DATA / "support-agent-skills").exists()


@pytest.mark.parametrize(
    "case",
    [
        "missing-artifact",
        "wrong-digest",
        "wrong-kind",
        "missing-entrypoint",
        "entrypoint-hash",
        "prefix-alias",
        "duplicate-entrypoint",
        "duplicate-other",
    ],
)
def test_resigned_semantic_rejections_reach76_after_actual75_and_both_signatures(
    native_inputs, monkeypatch, case
):
    skill_candidate(native_inputs)
    registry, manifest = (
        strict_json(native_inputs["raw_registry"]),
        strict_json(native_inputs["raw_manifest"]),
    )
    row = registry["skills"][0]
    file = row["files"][0]
    if case == "missing-artifact":
        row["artifact_id"] = "missing-private-artifact"
    elif case == "wrong-digest":
        row["artifact_digest"] = "f" * 64
    elif case == "wrong-kind":
        schema = next(
            item for item in manifest["artifacts"] if item["artifact_id"] == "schema:aep-schema"
        )
        row.update(artifact_id=schema["artifact_id"], artifact_digest=schema["digest"])
    elif case == "missing-entrypoint":
        row["files"] = [{"path": "unexamined/OTHER.md", "sha256": "e" * 64}]
    elif case == "entrypoint-hash":
        file["sha256"] = "f" * 64
    elif case == "prefix-alias":
        file["path"] = row["entrypoint"].removeprefix("skills/")
    elif case == "duplicate-entrypoint":
        row["files"].append({**file, "sha256": "f" * 64})
    else:
        row["files"].extend(
            [{"path": "unexamined/OTHER.md", "sha256": digest * 64} for digest in ("e", "f")]
        )
    reseal_originals(native_inputs, registry, manifest)
    completed, verified = observe_originals(monkeypatch)
    with pytest.raises(ValueError, match=PREFIX) as raised:
        facade.verify_configuration_support_skill_artifact_references(
            **native_inputs, cancel_event=threading.Event()
        )
    assert len(completed) == 1
    assert verified == [sha(native_inputs["raw_revision"]), sha(native_inputs["raw_manifest"])]
    assert "missing-private-artifact" not in str(raised.value)


def test_native_optional_and_nonentrypoint_content_version_and_membership_remain_unqualified(
    native_inputs,
):
    skill_candidate(native_inputs)
    registry, manifest = (
        strict_json(native_inputs["raw_registry"]),
        strict_json(native_inputs["raw_manifest"]),
    )
    distinct_bundle(registry, manifest)
    for row in registry["skills"]:
        row["version"] = "27.9.3"
        row["files"].append({"path": "not-fetched/OTHER.md", "sha256": "e" * 64})
    unused = definition(source_skill("optional-unreached"))
    unused.update(
        artifact_id="unresolved-optional",
        artifact_digest="f" * 64,
        files=[{"path": "unproved/OTHER.md", "sha256": "e" * 64}],
    )
    registry["skills"].append(unused)
    reseal_originals(native_inputs, registry, manifest)
    result = facade.verify_configuration_support_skill_artifact_references(
        **native_inputs, cancel_event=threading.Event()
    )
    rows = result.support_skill_artifact_references.skills
    assert tuple(row.skill_id for row in rows) == tuple(
        sorted(ROLE_SKILLS["code-fixer"] | ROLE_SKILLS["verifier"])
    )
    assert all(
        row.artifact_id == "skill_bundle:aep-skills"
        and row.artifact_id != row.instruction_artifact_id
        for row in rows
    )
    assert result.qualified_for_runtime is False
    assert not hasattr(result, "artifact_membership_verified")


@pytest.mark.parametrize("invalid", [False, True], ids=["reached-valid", "reached-bad-reference"])
def test_native_newly_reached_dependency_must_join_its_own_artifact_and_entrypoint(
    native_inputs, monkeypatch, invalid
):
    _, catalogs = skill_candidate(
        native_inputs, {"code-fixer": ("repository-read", "task-context")}
    )
    registry, manifest = (
        strict_json(native_inputs["raw_registry"]),
        strict_json(native_inputs["raw_manifest"]),
    )
    capabilities = strict_json(
        native_inputs["raw_agent_catalog_sources_by_path"]["capabilities.json"]
    )
    by_id = {row["skill_id"]: row for row in capabilities["skills"]}
    dependency = by_id["support-verification"]
    by_id["support-code-fix"]["depends_on_skill_ids"] = ["support-verification"]
    replace_authenticated_catalog(
        native_inputs, manifest, catalogs, "capabilities.json", capabilities
    )
    next(row for row in registry["skills"] if row["skill_id"] == "support-code-fix")[
        "depends_on_skill_ids"
    ] = ["support-verification"]
    raw = expected_sources(("verifier",))[2][dependency["entrypoint"]]
    native_inputs["raw_support_instruction_sources_by_path"][dependency["entrypoint"]] = raw
    write_resources(facade.DATA, native_inputs["raw_support_instruction_sources_by_path"])
    carrier = copy.deepcopy(
        next(
            row for row in manifest["artifacts"] if row["artifact_id"] == "skill_bundle:aep-skills"
        )
    )
    carrier.update(artifact_id="newly-reached-instruction", version="0.0.777", digest=sha(raw))
    for evidence in carrier["evidence"]:
        evidence["subject_digest"] = carrier["digest"]
    manifest["artifacts"].append(carrier)
    row = definition(dependency, artifact_id=carrier["artifact_id"], raw=raw)
    if invalid:
        row["artifact_id"] = "missing-reached-artifact"
    registry["skills"].append(row)
    reseal_originals(native_inputs, registry, manifest)
    completed, verified = observe_originals(monkeypatch)
    if invalid:
        with pytest.raises(ValueError, match=PREFIX):
            facade.verify_configuration_support_skill_artifact_references(
                **native_inputs, cancel_event=threading.Event()
            )
    else:
        result = facade.verify_configuration_support_skill_artifact_references(
            **native_inputs, cancel_event=threading.Event()
        )
        assert tuple(
            row.skill_id for row in result.support_skill_artifact_references.skills
        ) == tuple(sorted(ROLE_SKILLS["code-fixer"] | {"support-verification"}))
        assert result.requirements.support_skill_requirements.roles[
            0
        ].selected_tool_profile_ids == ("repository-read", "task-context")
    assert len(completed) == 1
    assert verified == [sha(native_inputs["raw_revision"]), sha(native_inputs["raw_manifest"])]


def test_native_capture_forward_once_uses_retained_manifest_and_sources_without_new_io(
    native_inputs, monkeypatch
):
    skill_candidate(native_inputs)
    before = copy.deepcopy(native_inputs)
    event = threading.Event()
    original_snapshot = facade._snapshot_support_skill_artifact_registry
    original_prior = facade.verify_configuration_support_skill_requirements
    original_check = facade._check_support_skill_artifact_references
    original_verify = facade._protected_key.verify_blob
    snapshots, forwarded, retained, checks, verified = [], [], [], [], []

    def snapshot(raw_registry, cancel_event):
        assert cancel_event is event
        result = original_snapshot(raw_registry, cancel_event)
        snapshots.append(result)
        return result

    def deny(*args, **kwargs):
        pytest.fail("new artifact-reference phase attempted resource/schema I/O")

    def prior(**kwargs):
        assert len(snapshots) == 1 and kwargs["raw_registry"] is snapshots[0]
        forwarded.append(copy.deepcopy({k: v for k, v in kwargs.items() if k != "cancel_event"}))
        assert kwargs["cancel_event"] is event
        result = original_prior(**kwargs)
        retained.append(result)
        for path in native_inputs["raw_agent_catalog_sources_by_path"]:
            (facade.DATA / path).write_bytes(b"replaced after authentication")
        for path in native_inputs["raw_support_instruction_sources_by_path"]:
            (facade.DATA / "support-agent-skills" / path).write_bytes(
                b"replaced after authentication"
            )
        native_inputs["raw_manifest"] = b"caller replacement manifest"
        native_inputs["raw_registry"] = b"caller replacement registry"
        native_inputs["raw_agent_catalog_sources_by_path"].clear()
        native_inputs["raw_support_instruction_sources_by_path"].clear()
        closed.setattr(builtins, "open", deny)
        closed.setattr(io, "open", deny)
        closed.setattr(os, "open", deny)
        closed.setattr(facade, "_schemas", deny)
        return result

    def check(**kwargs):
        refs = retained[0].bindings.instructions.catalogs.references
        assert kwargs["raw_registry"] is snapshots[0]
        assert kwargs["manifest"] is refs.assembly.release.manifest
        assert kwargs["references"] is refs.references
        assert (
            kwargs["instruction_sources"]
            is retained[0].bindings.instructions.support_instruction_sources
        )
        assert kwargs["skill_requirements"] is retained[0].support_skill_requirements
        assert kwargs["cancel_event"] is event
        checks.append(kwargs)
        return original_check(**kwargs)

    def verify(**kwargs):
        result = original_verify(**kwargs)
        verified.append(sha(kwargs["raw_blob"]))
        return result

    monkeypatch.setattr(facade, "_snapshot_support_skill_artifact_registry", snapshot)
    monkeypatch.setattr(facade, "verify_configuration_support_skill_requirements", prior)
    monkeypatch.setattr(facade, "_check_support_skill_artifact_references", check)
    monkeypatch.setattr(facade._protected_key, "verify_blob", verify)
    with monkeypatch.context() as closed:
        result = facade.verify_configuration_support_skill_artifact_references(
            **native_inputs, cancel_event=event
        )
    assert len(snapshots) == len(forwarded) == len(retained) == len(checks) == 1
    assert forwarded == [before]
    assert result.requirements is retained[0]
    assert result.support_skill_artifact_references.registry_sha256 == sha(before["raw_registry"])
    assert result.support_skill_artifact_references.manifest_sha256 == sha(before["raw_manifest"])
    assert verified == [sha(before["raw_revision"]), sha(before["raw_manifest"])]


@pytest.mark.parametrize("side", ["configuration", "release"])
def test_neither_original_signature_can_be_bypassed_by_artifact_references(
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
        "_check_support_skill_artifact_references",
        lambda **_: pytest.fail("unverified original reached76"),
    )
    completed, _ = observe_originals(monkeypatch)
    with pytest.raises((ValueError, RuntimeError)):
        facade.verify_configuration_support_skill_artifact_references(
            **native_inputs, cancel_event=threading.Event()
        )
    assert completed == []


@pytest.mark.parametrize("case", ["empty-files-schema", "typed-entrypoint75", "missing-source73"])
def test_upstream_rejections_are_not_mislabelled_as76_evidence(native_inputs, monkeypatch, case):
    skill_candidate(native_inputs)
    registry, manifest = (
        strict_json(native_inputs["raw_registry"]),
        strict_json(native_inputs["raw_manifest"]),
    )
    if case == "empty-files-schema":
        registry["skills"][0]["files"] = []
    elif case == "typed-entrypoint75":
        registry["skills"][0]["entrypoint"] = "skills/support-code-fix/OTHER.md"
    else:
        native_inputs["raw_support_instruction_sources_by_path"].pop(
            registry["skills"][0]["entrypoint"]
        )
    reseal_originals(native_inputs, registry, manifest)
    monkeypatch.setattr(
        facade,
        "_check_support_skill_artifact_references",
        lambda **_: pytest.fail("earlier rejection reached76"),
    )
    completed, _ = observe_originals(monkeypatch)
    with pytest.raises(ValueError) as raised:
        facade.verify_configuration_support_skill_artifact_references(
            **native_inputs, cancel_event=threading.Event()
        )
    assert not str(raised.value).startswith("configuration_support_skill_artifact_references_")
    assert completed == []


@pytest.mark.parametrize(
    "raw",
    [b"", b"x" * (LIMIT + 1), "{}", bytearray(b"{}"), memoryview(b"{}"), HostileBytes(b"{}")],
    ids=["empty", "oversized", "text", "bytearray", "memoryview", "hostile-bytes"],
)
def test_registry_snapshot_refuses_before_original_composition(inputs, monkeypatch, raw):
    arguments = _unchecked_arguments(inputs, {})
    arguments.update(raw_registry=raw, raw_support_instruction_sources_by_path={})
    monkeypatch.setattr(
        facade,
        "verify_configuration_support_skill_requirements",
        lambda **_: pytest.fail("invalid snapshot reached75"),
    )
    with pytest.raises(ValueError, match=PREFIX):
        facade.verify_configuration_support_skill_artifact_references(
            **arguments, cancel_event=threading.Event()
        )


@pytest.mark.parametrize("phase", ["after-composition", "before-return"])
def test_native_cancellation_brackets_added_reference_phase(native_inputs, monkeypatch, phase):
    skill_candidate(native_inputs)
    event = threading.Event()
    name = (
        "verify_configuration_support_skill_requirements"
        if phase == "after-composition"
        else "_check_support_skill_artifact_references"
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
            "_check_support_skill_artifact_references",
            lambda **_: pytest.fail("cancelled75 result reached76"),
        )
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        facade.verify_configuration_support_skill_artifact_references(
            **native_inputs, cancel_event=event
        )


@pytest.mark.parametrize(
    "field",
    [
        "requirements",
        "manifest",
        "references",
        "instruction_sources",
        "skill_requirements",
        "data",
        "preverified",
        "qualified_for_runtime",
    ],
)
def test_public_boundary_has_same_arguments_and_no_observation_injection(inputs, field):
    actual = inspect.signature(facade.verify_configuration_support_skill_artifact_references)
    original = inspect.signature(facade.verify_configuration_support_skill_requirements)
    assert actual.parameters == original.parameters and len(actual.parameters) == 26
    assert actual.parameters["raw_global_budget_policy"].default is inspect.Parameter.empty
    assert all(value.kind is inspect.Parameter.KEYWORD_ONLY for value in actual.parameters.values())
    arguments = _unchecked_arguments(inputs, {})
    arguments["raw_support_instruction_sources_by_path"] = {}
    with pytest.raises(TypeError, match="unexpected keyword"):
        facade.verify_configuration_support_skill_artifact_references(
            **arguments, **{field: object()}, cancel_event=threading.Event()
        )
