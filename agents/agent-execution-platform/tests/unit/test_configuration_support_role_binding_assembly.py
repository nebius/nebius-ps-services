"""Role ceilings composed through genuine independently signed original inputs."""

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
    instruction_candidate,
    replace_authenticated_catalog,
)
from tests.unit.test_configuration_support_role_bindings import LIMIT, PREFIX, profile

from ai_support import configuration_artifacts as facade
from ai_support.contracts import canonical_json, strict_json

inputs = assembly_fixtures.inputs
native_inputs = assembly_fixtures.native_inputs
CEILINGS = {
    "code-fixer": (
        "agent-control",
        "evidence-artifacts",
        "repository-read",
        "sandbox-files",
        "sandbox-tests",
        "task-context",
    ),
    "verifier": (
        "diagnostics",
        "evidence-artifacts",
        "knowledge",
        "memory-read",
        "repository-read",
        "task-context",
        "telemetry",
    ),
}


def binding_candidate(arguments, requested=None, core_ids=()):
    """Change the registry, reseal its exact carrier and independently re-sign both originals."""
    requested = (
        {"code-fixer": ("repository-read", "agent-control"), "verifier": ("knowledge",)}
        if requested is None
        else requested
    )
    _, _, _, catalog_ids = instruction_candidate(arguments, (*requested, *core_ids))
    registry = strict_json(arguments["raw_registry"])
    payload = strict_json(arguments["raw_payload"])
    manifest = strict_json(arguments["raw_manifest"])
    for row in registry["roles"]:
        row["tool_profile_ids"] = list(requested.get(row["role_id"], ("unchecked-core-profile",)))
    carrier = next(row for row in manifest["artifacts"] if row["artifact_id"] == "registry-v2")
    reseal(payload, registry, carrier)
    arguments["raw_registry"] = canonical_json(registry)
    resign(arguments, payload, manifest)
    return requested, catalog_ids


@pytest.mark.parametrize(
    "requested,core_ids",
    [
        ({}, ()),
        ({}, ("managed-agent",)),
        ({"code-fixer": ()}, ()),
        ({"code-fixer": ("repository-read",)}, ()),
        (
            {"code-fixer": ("agent-control",), "verifier": ("knowledge", "repository-read")},
            ("judge",),
        ),
    ],
    ids=["empty", "unchecked-core", "empty-subset", "known-subset", "multiple-roles"],
)
def test_native_known_subsets_preserve_originals_and_observe_only_role_ceilings(
    native_inputs, requested, core_ids
):
    binding_candidate(native_inputs, requested, core_ids)
    before = copy.deepcopy(native_inputs)
    result = facade.verify_configuration_support_role_bindings(
        **native_inputs, cancel_event=threading.Event()
    )
    original = result.instructions.catalogs.references
    assert (
        original.assembly.configuration.public_key_spki_sha256
        != original.assembly.release.manifest.public_key_spki_sha256
    )
    assert original.assembly.configuration.revision_bytes == before["raw_revision"]
    assert original.assembly.release.manifest.manifest_bytes == before["raw_manifest"]
    observations = result.support_role_bindings
    assert observations.registry_sha256 == sha(before["raw_registry"])
    assert observations.unchecked_core_role_ids == tuple(sorted(core_ids))
    assert tuple(row.role_id for row in observations.bindings) == tuple(sorted(requested))
    for row in observations.bindings:
        assert row.selected_tool_profile_ids == tuple(sorted(requested[row.role_id]))
        assert row.declared_tool_profile_ceiling_ids == CEILINGS[row.role_id]
        assert row.root_only_tool_profile_ids == (
            ("agent-control",) if "agent-control" in requested[row.role_id] else ()
        )
    assert result.qualified_for_runtime is observations.qualified_for_runtime is False
    assert result.instructions.qualified_for_runtime is False
    assert "code-fixer" not in repr(result)
    assert all(
        not hasattr(result, field)
        for field in (
            "dependency_closure_verified",
            "tool_grants",
            "task_root",
            "compiled_catalog_digest",
            "active_generation",
        )
    )
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.instructions = None
    # Both supported CPython versions reject init=False, using different classes.
    with pytest.raises((TypeError, ValueError), match="init=False"):
        dataclasses.replace(result, qualified_for_runtime=True)
    assert native_inputs == before
    if not requested:
        assert not (facade.DATA / "support-agent-skills").exists()


def test_native_exact_registry_capture_forward_once_and_retained_sources_without_new_io(
    native_inputs, monkeypatch
):
    binding_candidate(native_inputs)
    before = copy.deepcopy(native_inputs)
    event = threading.Event()
    original_snapshot = facade._snapshot_support_role_registry
    original_instructions = facade.verify_configuration_support_instruction_sources
    original_check = facade._check_support_role_bindings
    original_verify = facade._protected_key.verify_blob
    snapshots, forwarded, retained, checked, verified = [], [], [], [], []

    def snapshot(raw_registry, cancel_event):
        assert cancel_event is event
        result = original_snapshot(raw_registry, cancel_event)
        snapshots.append(result)
        return result

    def deny(*args, **kwargs):
        pytest.fail("new role-binding phase attempted a resource or schema read")

    def instructions(**kwargs):
        assert len(snapshots) == 1
        assert kwargs["raw_registry"] is snapshots[0]
        forwarded.append(
            copy.deepcopy({key: value for key, value in kwargs.items() if key != "cancel_event"})
        )
        assert kwargs["cancel_event"] is event
        result = original_instructions(**kwargs)
        retained.append(result)
        # Only fixture paths change after their authenticating owner returned.
        for path in native_inputs["raw_agent_catalog_sources_by_path"]:
            (facade.DATA / path).write_bytes(b"replaced after authenticated capture")
        for path in native_inputs["raw_support_instruction_sources_by_path"]:
            (facade.DATA / "support-agent-skills" / path).write_bytes(
                b"replaced after authenticated capture"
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
        checked.append(kwargs)
        assert kwargs["raw_registry"] is snapshots[0]
        assert kwargs["references"] is retained[0].catalogs.references.references
        assert kwargs["catalog_sources"] is retained[0].catalogs.catalog_sources
        assert kwargs["instruction_sources"] is retained[0].support_instruction_sources
        return original_check(**kwargs)

    def verify(**kwargs):
        result = original_verify(**kwargs)
        verified.append(sha(kwargs["raw_blob"]))
        return result

    monkeypatch.setattr(facade, "_snapshot_support_role_registry", snapshot)
    monkeypatch.setattr(facade, "verify_configuration_support_instruction_sources", instructions)
    monkeypatch.setattr(facade, "_check_support_role_bindings", check)
    monkeypatch.setattr(facade._protected_key, "verify_blob", verify)
    with monkeypatch.context() as closed:
        result = facade.verify_configuration_support_role_bindings(
            **native_inputs, cancel_event=event
        )
    assert len(snapshots) == len(forwarded) == len(retained) == len(checked) == 1
    assert forwarded == [before]
    assert verified == [sha(before["raw_revision"]), sha(before["raw_manifest"])]
    assert result.instructions is retained[0]
    assert result.support_role_bindings.registry_sha256 == sha(before["raw_registry"])


@pytest.mark.parametrize(
    "case",
    [
        "duplicate_selection",
        "unknown_selection",
        "other_role",
        "external_ceiling",
        "unknown_ceiling",
        "duplicate_ceiling",
        "missing_ceiling",
        "inventory_root_type",
        "inventory_extra_field",
        "inventory_resolution",
        "ceiling21",
        "inventory101",
    ],
)
def test_correctly_resigned_negatives_reach_role_checker_after_real_signatures(
    native_inputs, monkeypatch, case
):
    requested = {"code-fixer": ()}
    if case == "duplicate_selection":
        requested["code-fixer"] = ("repository-read", "repository-read")
    elif case == "unknown_selection":
        requested["code-fixer"] = ("unknown-private-profile",)
    elif case == "other_role":
        requested["code-fixer"] = ("knowledge",)
    _, catalog_ids = binding_candidate(native_inputs, requested)
    manifest = strict_json(native_inputs["raw_manifest"])
    if case in {
        "external_ceiling",
        "unknown_ceiling",
        "duplicate_ceiling",
        "missing_ceiling",
        "ceiling21",
    }:
        path = "support-agent-skills/catalog.json"
        content = strict_json(native_inputs["raw_agent_catalog_sources_by_path"][path])
        row = next(row for row in content["roles"] if row["role_id"] == "code-fixer")
        if case == "missing_ceiling":
            del row["tool_profiles"]
        elif case == "ceiling21":
            row["tool_profiles"] = ["profile-" + str(index) for index in range(21)]
            capabilities = strict_json(
                native_inputs["raw_agent_catalog_sources_by_path"]["capabilities.json"]
            )
            capabilities["tool_profiles"].extend(
                profile(identity) for identity in row["tool_profiles"]
            )
            replace_authenticated_catalog(
                native_inputs, manifest, catalog_ids, "capabilities.json", capabilities
            )
        else:
            row["tool_profiles"].append(
                {
                    "external_ceiling": "memory-submit",
                    "unknown_ceiling": "unknown-private-profile",
                    "duplicate_ceiling": "repository-read",
                }[case]
            )
        replace_authenticated_catalog(native_inputs, manifest, catalog_ids, path, content)
    elif case.startswith("inventory"):
        path = "capabilities.json"
        content = strict_json(native_inputs["raw_agent_catalog_sources_by_path"][path])
        row = next(row for row in content["tool_profiles"] if row["profile_id"] == "memory-submit")
        if case == "inventory_root_type":
            row["root_only"] = 1
        elif case == "inventory_extra_field":
            row["inferred_grants"] = []
        elif case == "inventory_resolution":
            row["resolution"] = "from-required-skills"
        else:
            count = 101 - len(content["tool_profiles"])
            content["tool_profiles"].extend(
                profile("extra-" + str(index)) for index in range(count)
            )
        replace_authenticated_catalog(native_inputs, manifest, catalog_ids, path, content)
    resign(native_inputs, strict_json(native_inputs["raw_payload"]), manifest)
    original = facade._protected_key.verify_blob
    verified = []

    def verify(**kwargs):
        result = original(**kwargs)
        verified.append(sha(kwargs["raw_blob"]))
        return result

    monkeypatch.setattr(facade._protected_key, "verify_blob", verify)
    before = copy.deepcopy(native_inputs)
    with pytest.raises(ValueError, match=PREFIX):
        facade.verify_configuration_support_role_bindings(
            **native_inputs, cancel_event=threading.Event()
        )
    assert verified == [sha(before["raw_revision"]), sha(before["raw_manifest"])]
    assert native_inputs == before


def test_native_unselected_role_ceiling_remains_outside_claim(native_inputs):
    _, catalog_ids = binding_candidate(native_inputs, {"code-fixer": ("repository-read",)})
    manifest = strict_json(native_inputs["raw_manifest"])
    path = "support-agent-skills/catalog.json"
    content = strict_json(native_inputs["raw_agent_catalog_sources_by_path"][path])
    next(row for row in content["roles"] if row["role_id"] == "code-reviewer")["tool_profiles"] = (
        None
    )
    replace_authenticated_catalog(native_inputs, manifest, catalog_ids, path, content)
    resign(native_inputs, strict_json(native_inputs["raw_payload"]), manifest)
    result = facade.verify_configuration_support_role_bindings(
        **native_inputs, cancel_event=threading.Event()
    )
    assert tuple(row.role_id for row in result.support_role_bindings.bindings) == ("code-fixer",)


@pytest.mark.parametrize("count", [30, 31])
def test_native_requested_profile_schema_limit_remains_owned_by_original_verifier(
    native_inputs, monkeypatch, count
):
    binding_candidate(
        native_inputs, {"code-fixer": tuple("unknown-" + str(index) for index in range(count))}
    )
    original = facade._protected_key.verify_blob
    verified = []

    def verify(**kwargs):
        result = original(**kwargs)
        verified.append(sha(kwargs["raw_blob"]))
        return result

    monkeypatch.setattr(facade._protected_key, "verify_blob", verify)
    # At30, original schema admission succeeds and the narrower ceiling rejects.
    # At31, the original RegistryBundle limit rejects before the new checker.
    expected = PREFIX if count == 30 else "^configuration_references_registry$"
    with pytest.raises(ValueError, match=expected):
        facade.verify_configuration_support_role_bindings(
            **native_inputs, cancel_event=threading.Event()
        )
    assert verified == [sha(native_inputs["raw_revision"]), sha(native_inputs["raw_manifest"])]


@pytest.mark.parametrize("side", ["configuration", "release"])
def test_role_observations_cannot_bypass_original_signature_checks(
    native_inputs, monkeypatch, side
):
    binding_candidate(native_inputs)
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
        "_check_support_role_bindings",
        lambda **_: pytest.fail("unverified originals reached role checker"),
    )
    original = facade._protected_key.verify_blob
    attempted = []

    def verify(**kwargs):
        attempted.append(sha(kwargs["raw_blob"]))
        return original(**kwargs)

    monkeypatch.setattr(facade._protected_key, "verify_blob", verify)
    with pytest.raises((ValueError, RuntimeError)):
        facade.verify_configuration_support_role_bindings(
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
def test_registry_capture_rejection_precedes_composition(inputs, monkeypatch, raw):
    arguments = _unchecked_arguments(inputs, {})
    arguments.update(raw_registry=raw, raw_support_instruction_sources_by_path={})
    monkeypatch.setattr(
        facade,
        "verify_configuration_support_instruction_sources",
        lambda **_: pytest.fail("invalid registry reached original composition"),
    )
    with pytest.raises(ValueError, match=PREFIX):
        facade.verify_configuration_support_role_bindings(
            **arguments, cancel_event=threading.Event()
        )


@pytest.mark.parametrize("phase", ["after-composition", "before-return"])
def test_native_cancellation_brackets_the_new_phase(native_inputs, monkeypatch, phase):
    binding_candidate(native_inputs)
    event = threading.Event()
    target = (
        "verify_configuration_support_instruction_sources"
        if phase == "after-composition"
        else "_check_support_role_bindings"
    )
    original = getattr(facade, target)

    def stop(**kwargs):
        result = original(**kwargs)
        assert kwargs["cancel_event"] is event
        event.set()
        return result

    monkeypatch.setattr(facade, target, stop)
    if phase == "after-composition":
        monkeypatch.setattr(
            facade,
            "_check_support_role_bindings",
            lambda **_: pytest.fail("cancelled composition reached checker"),
        )
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        facade.verify_configuration_support_role_bindings(**native_inputs, cancel_event=event)


@pytest.mark.parametrize(
    "field",
    [
        "instructions",
        "references",
        "catalog_sources",
        "instruction_sources",
        "selected_role_ids",
        "tool_profile_ceiling",
        "data",
        "preverified",
        "qualified_for_runtime",
    ],
)
def test_public_boundary_has_exact_original_signature_and_no_override(inputs, field):
    actual = inspect.signature(facade.verify_configuration_support_role_bindings)
    original = inspect.signature(facade.verify_configuration_support_instruction_sources)
    assert actual.parameters == original.parameters
    assert all(value.kind is inspect.Parameter.KEYWORD_ONLY for value in actual.parameters.values())
    arguments = _unchecked_arguments(inputs, {})
    arguments["raw_support_instruction_sources_by_path"] = {}
    with pytest.raises(TypeError, match="unexpected keyword"):
        facade.verify_configuration_support_role_bindings(
            **arguments, **{field: object()}, cancel_event=threading.Event()
        )
