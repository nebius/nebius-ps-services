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
from tests.unit.test_configuration_support_role_bindings import (
    LIMIT,
    PREFIX,
    add_tool_artifact_declarations,
    profile,
    typed_inventory,
    typed_profile,
    typed_tool,
)

from ai_support import configuration_artifacts as facade
from ai_support import configuration_support_role_bindings as role_owner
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
        row["workspace"] = "read-only"
    registry.update(
        typed_inventory(identity for selected in requested.values() for identity in selected)
    )
    main = next(
        row for row in payload["spec"]["model_profiles"] if row["profile_id"] == "main-agent"
    )
    main["role_ids"] = sorted(set(main["role_ids"]) | set(requested))
    add_tool_artifact_declarations(manifest)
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


def reseal_typed_registry(arguments, registry):
    """Complete fixture preparation before invoking the original-input product path."""
    payload, manifest = (
        strict_json(arguments["raw_payload"]),
        strict_json(arguments["raw_manifest"]),
    )
    carrier = next(row for row in manifest["artifacts"] if row["artifact_id"] == "registry-v2")
    reseal(payload, registry, carrier)
    arguments["raw_registry"] = canonical_json(registry)
    resign(arguments, payload, manifest)


def observe_instructions_and_signatures(monkeypatch):
    """Neither wrapper provides success; it records only actual successful returns."""
    previous, verify_blob = (
        facade.verify_configuration_support_instruction_sources,
        facade._protected_key.verify_blob,
    )
    completed, verified = [], []

    def instructions(**kwargs):
        result = previous(**kwargs)
        completed.append(result)
        return result

    def verify(**kwargs):
        result = verify_blob(**kwargs)
        verified.append(sha(kwargs["raw_blob"]))
        return result

    monkeypatch.setattr(facade, "verify_configuration_support_instruction_sources", instructions)
    monkeypatch.setattr(facade._protected_key, "verify_blob", verify)
    return completed, verified


def assert_originals_completed(arguments, completed, verified):
    assert len(completed) == 1
    assert verified == [sha(arguments["raw_revision"]), sha(arguments["raw_manifest"])]
    originals = completed[0].catalogs.references.assembly
    assert (
        originals.configuration.public_key_spki_sha256
        != originals.release.manifest.public_key_spki_sha256
    )
    assert originals.configuration.revision_bytes == arguments["raw_revision"]
    assert originals.release.manifest.manifest_bytes == arguments["raw_manifest"]


def test_native_typed_profiles_preserve_shared_edges_and_role_local_unions(
    native_inputs, monkeypatch
):
    binding_candidate(
        native_inputs,
        {
            "code-fixer": ("repository-read", "agent-control"),
            "verifier": ("repository-read", "knowledge"),
        },
        ("judge",),
    )
    registry = strict_json(native_inputs["raw_registry"])
    registry["tools"] = [typed_tool(identity, name=identity) for identity in ("a", "b", "c")]
    registry["tool_profiles"] = [
        typed_profile("repository-read", ("b", "a")),
        typed_profile("agent-control", ("b",)),
        typed_profile("knowledge", ("c", "b")),
        typed_profile("unselected", ("unresolved",)),
    ]
    reseal_typed_registry(native_inputs, registry)
    before = copy.deepcopy(native_inputs)
    completed, verified = observe_instructions_and_signatures(monkeypatch)
    result = facade.verify_configuration_support_role_bindings(
        **native_inputs, cancel_event=threading.Event()
    )
    assert_originals_completed(before, completed, verified)
    assert result.instructions is completed[0]
    value = result.support_role_bindings
    assert value.registry_sha256 == sha(before["raw_registry"])
    assert value.unchecked_core_role_ids == ("judge",)
    expected = {
        "code-fixer": ((("agent-control", ("b",)), ("repository-read", ("a", "b"))), ("a", "b")),
        "verifier": ((("knowledge", ("b", "c")), ("repository-read", ("a", "b"))), ("a", "b", "c")),
    }
    for binding in value.bindings:
        edges, union = expected[binding.role_id]
        assert (
            tuple(
                (profile.profile_id, profile.tool_ids) for profile in binding.resolved_tool_profiles
            )
            == edges
        )
        assert binding.resolved_tool_ids == union
        for observation in (binding, *binding.resolved_tool_profiles):
            assert observation.qualified_for_runtime is False and not hasattr(
                observation, "__dict__"
            )
            assert "repository-read" not in repr(observation)
            with pytest.raises(dataclasses.FrozenInstanceError):
                observation.qualified_for_runtime = True
            # Supported CPython3.12/3.13 differ on init=False replacement refusal.
            with pytest.raises((TypeError, ValueError), match="init=False"):
                dataclasses.replace(observation, qualified_for_runtime=True)
    assert value.bindings[0].root_only_tool_profile_ids == ("agent-control",)
    assert native_inputs == before


@pytest.mark.parametrize(
    "case",
    [
        "missing-profile",
        "duplicate-selected-profile",
        "duplicate-unselected-profile",
        "missing-tool",
    ],
)
def test_native_new_typed_rejections_follow_actual_instruction_owner_return(
    native_inputs, monkeypatch, case
):
    binding_candidate(native_inputs, {"code-fixer": ("repository-read",)})
    registry = strict_json(native_inputs["raw_registry"])
    if case == "missing-profile":
        registry["tool_profiles"] = []
    elif case in ("duplicate-selected-profile", "duplicate-unselected-profile"):
        identity = "repository-read" if case == "duplicate-selected-profile" else "unused"
        first = typed_profile(identity, ("fixture-tool-0",))
        second = copy.deepcopy(first)
        second["version"] = "different-version"
        registry["tool_profiles"] = (
            [first, second]
            if case == "duplicate-selected-profile"
            else registry["tool_profiles"] + [first, second]
        )
    else:
        registry["tool_profiles"][0]["tool_ids"] = ["missing-tool"]
    reseal_typed_registry(native_inputs, registry)
    completed, verified = observe_instructions_and_signatures(monkeypatch)
    with pytest.raises(ValueError, match=PREFIX):
        facade.verify_configuration_support_role_bindings(
            **native_inputs, cancel_event=threading.Event()
        )
    assert_originals_completed(native_inputs, completed, verified)


@pytest.mark.parametrize("selected", [False, True], ids=["empty-subset", "known-subset"])
def test_native_unused_typed_edges_and_unselected_ceiling_profiles_require_no_resolution(
    native_inputs, monkeypatch, selected
):
    binding_candidate(native_inputs, {"code-fixer": ("repository-read",) if selected else ()})
    registry = strict_json(native_inputs["raw_registry"])
    registry["tool_profiles"].append(typed_profile("unselected", ("missing-tool",)))
    reseal_typed_registry(native_inputs, registry)
    completed, verified = observe_instructions_and_signatures(monkeypatch)
    result = facade.verify_configuration_support_role_bindings(
        **native_inputs, cancel_event=threading.Event()
    )
    assert_originals_completed(native_inputs, completed, verified)
    binding = result.support_role_bindings.bindings[0]
    assert binding.resolved_tool_ids == (("fixture-tool-0",) if selected else ())
    assert tuple(row.profile_id for row in binding.resolved_tool_profiles) == (
        ("repository-read",) if selected else ()
    )
    assert "agent-control" in binding.declared_tool_profile_ceiling_ids
    assert "agent-control" not in tuple(row.profile_id for row in binding.resolved_tool_profiles)


@pytest.mark.parametrize(
    "case",
    [
        "duplicate-tool-id",
        "duplicate-null-name",
        "duplicate-mcp-name",
        "duplicate-edge",
        "empty-edges",
        "101-edges",
        "501-profiles",
        "501-tools",
        "wildcard-name",
        "runtime-server",
    ],
)
def test_native_schema_and_existing_tool_identity_failures_keep_their_earlier_owner(
    native_inputs, monkeypatch, case
):
    binding_candidate(native_inputs, {"code-fixer": ("repository-read",)})
    registry = strict_json(native_inputs["raw_registry"])
    if case == "duplicate-tool-id":
        duplicate = copy.deepcopy(registry["tools"][0])
        duplicate.update(name="different_name", version="2")
        registry["tools"].append(duplicate)
    elif case == "duplicate-null-name":
        registry["tools"].append(
            typed_tool("second", name=registry["tools"][0]["name"], kind="domain")
        )
    elif case == "duplicate-mcp-name":
        registry["tools"] = [
            typed_tool(identity, name="read", kind="mcp", server_id="same-server")
            for identity in ("first", "second")
        ]
    elif case in ("duplicate-edge", "empty-edges", "101-edges"):
        registry["tool_profiles"][0]["tool_ids"] = {
            "duplicate-edge": ["fixture-tool-0", "fixture-tool-0"],
            "empty-edges": [],
            "101-edges": ["tool-" + str(i) for i in range(101)],
        }[case]
    elif case == "501-profiles":
        registry["tool_profiles"] = [
            typed_profile("profile-" + str(i), ("fixture-tool-0",)) for i in range(501)
        ]
    elif case == "501-tools":
        registry["tools"] = [
            typed_tool("tool-" + str(i), name="name_" + str(i)) for i in range(501)
        ]
    elif case == "wildcard-name":
        registry["tools"][0]["name"] = "read*"
    else:
        registry["tools"][0]["server_id"] = "not-null"
    reseal_typed_registry(native_inputs, registry)
    completed, verified = observe_instructions_and_signatures(monkeypatch)
    monkeypatch.setattr(
        facade,
        "_check_support_role_bindings",
        lambda **_: pytest.fail("earlier rejection reached79"),
    )
    with pytest.raises(ValueError) as caught:
        facade.verify_configuration_support_role_bindings(
            **native_inputs, cancel_event=threading.Event()
        )
    assert completed == []
    assert verified == [sha(native_inputs["raw_revision"]), sha(native_inputs["raw_manifest"])]
    assert not str(caught.value).startswith("configuration_support_role_bindings_")


@pytest.mark.parametrize("case", ["100-edges", "500-inventories", "distinct-mcp-servers"])
def test_native_real_resolution_bounds_and_namespaces(native_inputs, monkeypatch, case):
    binding_candidate(native_inputs, {"code-fixer": ("repository-read",)})
    registry = strict_json(native_inputs["raw_registry"])
    if case == "distinct-mcp-servers":
        registry["tools"] = [
            typed_tool(identity, name="read", kind="mcp", server_id=server)
            for identity, server in (("first", "server-a"), ("second", "server-b"))
        ]
        expected = ("first", "second")
        registry["tool_profiles"] = [typed_profile("repository-read", expected)]
    else:
        count = 100 if case == "100-edges" else 500
        registry["tools"] = [
            typed_tool("tool-" + str(i), name="name_" + str(i)) for i in range(count)
        ]
        expected = tuple(sorted("tool-" + str(i) for i in range(100 if case == "100-edges" else 1)))
        registry["tool_profiles"] = [typed_profile("repository-read", expected)]
        if case == "500-inventories":
            registry["tool_profiles"].extend(
                typed_profile("unselected-" + str(i), ("missing",)) for i in range(499)
            )
    reseal_typed_registry(native_inputs, registry)
    assert len(native_inputs["raw_registry"]) <= LIMIT
    completed, verified = observe_instructions_and_signatures(monkeypatch)
    result = facade.verify_configuration_support_role_bindings(
        **native_inputs, cancel_event=threading.Event()
    )
    assert_originals_completed(native_inputs, completed, verified)
    binding = result.support_role_bindings.bindings[0]
    assert binding.resolved_tool_ids == expected
    assert binding.resolved_tool_profiles[0].tool_ids == expected
    assert binding.qualified_for_runtime is False


def native_workspaces(arguments, catalog_ids, selected, ceilings):
    """Reseal all changed fixture inputs, including the independently carried catalog."""
    registry, manifest = (
        strict_json(arguments["raw_registry"]),
        strict_json(arguments["raw_manifest"]),
    )
    for row in registry["roles"]:
        if row["role_id"] in selected:
            row["workspace"] = selected[row["role_id"]]
    path = "support-agent-skills/catalog.json"
    support = strict_json(arguments["raw_agent_catalog_sources_by_path"][path])
    for row in support["roles"]:
        if row["role_id"] in ceilings:
            row["workspace"] = ceilings[row["role_id"]]
    replace_authenticated_catalog(arguments, manifest, catalog_ids, path, support)
    payload = strict_json(arguments["raw_payload"])
    carrier = next(row for row in manifest["artifacts"] if row["artifact_id"] == "registry-v2")
    reseal(payload, registry, carrier)
    arguments["raw_registry"] = canonical_json(registry)
    resign(arguments, payload, manifest)


def observe_workspace_predecessors(monkeypatch):
    completed, verified = observe_instructions_and_signatures(monkeypatch)
    original_tools, original_profile = (
        role_owner._checks.typed_tools,
        role_owner._checks.resolve_profile,
    )
    tools, profiles = [], []

    def typed_tools(value, cancel_event):
        result = original_tools(value, cancel_event)
        tools.append(result)
        return result

    def typed_profile(profile_id, definitions, tools, cancel_event):
        result = original_profile(profile_id, definitions, tools, cancel_event)
        profiles.append(result)
        return result

    monkeypatch.setattr(role_owner._checks, "typed_tools", typed_tools)
    monkeypatch.setattr(role_owner._checks, "resolve_profile", typed_profile)
    return completed, verified, tools, profiles


@pytest.mark.parametrize("with_tools", [False, True], ids=["empty-subset", "resolved-tools"])
@pytest.mark.parametrize(
    "ceiling,selected,accepted",
    [
        ("read-only", "read-only", True),
        ("read-only", "isolated-write", False),
        ("isolated-write", "read-only", True),
        ("isolated-write", "isolated-write", True),
    ],
    ids=["read-equal", "write-expansion", "narrower-read", "write-equal"],
)
def test_native_workspace_truth_table_after_actual_originals_and_typed_resolution(
    native_inputs, monkeypatch, with_tools, ceiling, selected, accepted
):
    requested = ("repository-read",) if with_tools else ()
    _, catalog_ids = binding_candidate(native_inputs, {"code-fixer": requested})
    native_workspaces(native_inputs, catalog_ids, {"code-fixer": selected}, {"code-fixer": ceiling})
    before = copy.deepcopy(native_inputs)
    completed, verified, tools, profiles = observe_workspace_predecessors(monkeypatch)
    if accepted:
        result = facade.verify_configuration_support_role_bindings(
            **native_inputs, cancel_event=threading.Event()
        )
        binding = result.support_role_bindings.bindings[0]
        assert binding.selected_workspace == selected
        assert binding.declared_workspace_ceiling == ceiling
        assert binding.selected_tool_profile_ids == requested
        assert binding.resolved_tool_ids == (("fixture-tool-0",) if with_tools else ())
        assert binding.qualified_for_runtime is False and not hasattr(binding, "__dict__")
        assert selected not in repr(binding) and ceiling not in repr(binding)
        for field in ("selected_workspace", "declared_workspace_ceiling"):
            with pytest.raises(dataclasses.FrozenInstanceError):
                setattr(binding, field, "isolated-write")
        assert result.instructions is completed[0]
        assert result.support_role_bindings.registry_sha256 == sha(before["raw_registry"])
    else:
        with pytest.raises(
            ValueError, match="^configuration_support_role_bindings_workspace_expansion$"
        ):
            facade.verify_configuration_support_role_bindings(
                **native_inputs, cancel_event=threading.Event()
            )
    assert_originals_completed(before, completed, verified)
    assert len(tools) == 1
    assert tuple(row.profile_id for row in profiles) == requested
    assert native_inputs == before


@pytest.mark.parametrize("expanded", [False, True], ids=["mixed-valid", "cross-role-expansion"])
def test_native_workspace_authority_is_not_borrowed_from_other_role(
    native_inputs, monkeypatch, expanded
):
    _, catalog_ids = binding_candidate(
        native_inputs, {"verifier": ("knowledge",), "code-fixer": ("repository-read",)}
    )
    selected = {
        "code-fixer": "isolated-write",
        "verifier": "isolated-write" if expanded else "read-only",
    }
    ceilings = {"code-fixer": "isolated-write", "verifier": "read-only"}
    native_workspaces(native_inputs, catalog_ids, selected, ceilings)
    completed, verified, tools, profiles = observe_workspace_predecessors(monkeypatch)
    if expanded:
        with pytest.raises(
            ValueError, match="^configuration_support_role_bindings_workspace_expansion$"
        ):
            facade.verify_configuration_support_role_bindings(
                **native_inputs, cancel_event=threading.Event()
            )
    else:
        result = facade.verify_configuration_support_role_bindings(
            **native_inputs, cancel_event=threading.Event()
        )
        assert tuple(
            (row.role_id, row.selected_workspace, row.declared_workspace_ceiling)
            for row in result.support_role_bindings.bindings
        ) == (
            ("code-fixer", "isolated-write", "isolated-write"),
            ("verifier", "read-only", "read-only"),
        )
    assert_originals_completed(native_inputs, completed, verified)
    assert len(tools) == 1
    assert tuple(row.profile_id for row in profiles) == ("repository-read", "knowledge")


@pytest.mark.parametrize("case", ["missing-profile", "missing-tool"])
def test_native_later_role_tool_error_precedes_first_role_workspace_expansion(
    native_inputs, monkeypatch, case
):
    _, catalog_ids = binding_candidate(
        native_inputs, {"code-fixer": ("repository-read",), "verifier": ("knowledge",)}
    )
    native_workspaces(
        native_inputs, catalog_ids, {"code-fixer": "isolated-write"}, {"code-fixer": "read-only"}
    )
    registry = strict_json(native_inputs["raw_registry"])
    if case == "missing-profile":
        registry["tool_profiles"] = [
            row for row in registry["tool_profiles"] if row["profile_id"] != "knowledge"
        ]
        reason = "unknown_typed_profile"
    else:
        next(row for row in registry["tool_profiles"] if row["profile_id"] == "knowledge")[
            "tool_ids"
        ] = ["missing"]
        reason = "unknown_tool"
    reseal_typed_registry(native_inputs, registry)
    completed, verified, tools, profiles = observe_workspace_predecessors(monkeypatch)
    monkeypatch.setattr(
        role_owner._checks,
        "workspace",
        lambda _: pytest.fail("workspace preceded remaining typed checks"),
    )
    with pytest.raises(ValueError, match="^configuration_support_role_bindings_" + reason + "$"):
        facade.verify_configuration_support_role_bindings(
            **native_inputs, cancel_event=threading.Event()
        )
    assert_originals_completed(native_inputs, completed, verified)
    assert len(tools) == 1
    assert tuple(row.profile_id for row in profiles) == ("repository-read",)


@pytest.mark.parametrize("case", ["missing", "null", "boolean", "alias", "trailing-space"])
def test_native_invalid_registry_workspace_stays_an_original_schema_failure(
    native_inputs, monkeypatch, case
):
    binding_candidate(native_inputs, {"code-fixer": ()})
    registry = strict_json(native_inputs["raw_registry"])
    row = registry["roles"][0]
    if case == "missing":
        del row["workspace"]
    else:
        row["workspace"] = {
            "null": None,
            "boolean": True,
            "alias": "readonly",
            "trailing-space": "read-only ",
        }[case]
    reseal_typed_registry(native_inputs, registry)
    completed, verified, tools, profiles = observe_workspace_predecessors(monkeypatch)
    monkeypatch.setattr(
        facade,
        "_check_support_role_bindings",
        lambda **_: pytest.fail("schema-invalid workspace reached80"),
    )
    with pytest.raises(ValueError) as caught:
        facade.verify_configuration_support_role_bindings(
            **native_inputs, cancel_event=threading.Event()
        )
    assert completed == [] and tools == [] and profiles == []
    assert verified == [sha(native_inputs["raw_revision"]), sha(native_inputs["raw_manifest"])]
    assert not str(caught.value).startswith("configuration_support_role_bindings_")


def test_native_core_workspace_retains_only_unchecked_core_observation(native_inputs, monkeypatch):
    binding_candidate(native_inputs, {}, ("managed-agent",))
    registry = strict_json(native_inputs["raw_registry"])
    registry["roles"][0]["workspace"] = "isolated-write"
    reseal_typed_registry(native_inputs, registry)
    completed, verified, tools, profiles = observe_workspace_predecessors(monkeypatch)
    monkeypatch.setattr(
        role_owner._checks, "workspace", lambda _: pytest.fail("core workspace inspected")
    )
    result = facade.verify_configuration_support_role_bindings(
        **native_inputs, cancel_event=threading.Event()
    )
    assert_originals_completed(native_inputs, completed, verified)
    assert result.support_role_bindings.bindings == ()
    assert result.support_role_bindings.unchecked_core_role_ids == ("managed-agent",)
    assert tools == [] and profiles == []
    assert not (facade.DATA / "support-agent-skills").exists()


def test_native_workspace_cancellation_follows_real_typed_checks(native_inputs, monkeypatch):
    binding_candidate(native_inputs, {"code-fixer": ("repository-read",)})
    event = threading.Event()
    completed, verified, tools, profiles = observe_workspace_predecessors(monkeypatch)
    original = role_owner._checks.workspace
    checked = []

    def cancel(value):
        result = original(value)
        checked.append(result)
        event.set()
        return result

    monkeypatch.setattr(role_owner._checks, "workspace", cancel)
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        facade.verify_configuration_support_role_bindings(**native_inputs, cancel_event=event)
    assert_originals_completed(native_inputs, completed, verified)
    assert len(tools) == 1 and tuple(row.profile_id for row in profiles) == ("repository-read",)
    assert checked


def test_native_workspace_uses_retained_registry_and_catalog_after_original_owner_return(
    native_inputs, monkeypatch
):
    _, catalog_ids = binding_candidate(native_inputs, {"code-fixer": ("repository-read",)})
    native_workspaces(
        native_inputs, catalog_ids, {"code-fixer": "read-only"}, {"code-fixer": "isolated-write"}
    )
    before = copy.deepcopy(native_inputs)
    completed, verified, tools, profiles = observe_workspace_predecessors(monkeypatch)
    original = facade.verify_configuration_support_instruction_sources

    def instructions(**kwargs):
        result = original(**kwargs)
        native_inputs["raw_registry"] = b"replacement after captured registry"
        path = "support-agent-skills/catalog.json"
        native_inputs["raw_agent_catalog_sources_by_path"][path] = (
            b"replacement after captured catalog"
        )
        (facade.DATA / path).write_bytes(b"replacement fixture bytes after73")
        return result

    monkeypatch.setattr(facade, "verify_configuration_support_instruction_sources", instructions)
    result = facade.verify_configuration_support_role_bindings(
        **native_inputs, cancel_event=threading.Event()
    )
    assert_originals_completed(before, completed, verified)
    binding = result.support_role_bindings.bindings[0]
    assert binding.selected_workspace == "read-only"
    assert binding.declared_workspace_ceiling == "isolated-write"
    assert result.support_role_bindings.registry_sha256 == sha(before["raw_registry"])
    assert len(tools) == 1 and tuple(row.profile_id for row in profiles) == ("repository-read",)


def reseal_artifact_fixture(arguments, registry, manifest):
    payload = strict_json(arguments["raw_payload"])
    carrier = next(row for row in manifest["artifacts"] if row["artifact_id"] == "registry-v2")
    reseal(payload, registry, carrier)
    arguments["raw_registry"] = canonical_json(registry)
    resign(arguments, payload, manifest)


def observe_artifact_predecessors(monkeypatch):
    completed, verified, tools, profiles = observe_workspace_predecessors(monkeypatch)
    original = role_owner._checks.workspace
    workspaces = []

    def workspace(value):
        result = original(value)
        workspaces.append(result)
        return result

    monkeypatch.setattr(role_owner._checks, "workspace", workspace)
    return completed, verified, tools, profiles, workspaces


def assert_artifact_predecessors(arguments, completed, verified, tools, profiles, workspaces):
    assert_originals_completed(arguments, completed, verified)
    assert len(tools) == 1
    assert tuple(row.profile_id for row in profiles) == ("repository-read",)
    assert workspaces == ["read-only", "isolated-write"]


@pytest.mark.parametrize("kind", ["mcp", "domain", "runtime"])
@pytest.mark.parametrize("metadata", ["policy-blob", "image-oci"])
def test_native_support_tool_artifacts_outside_integrations_keep_declaration_only_scope(
    native_inputs, monkeypatch, kind, metadata
):
    binding_candidate(native_inputs, {"code-fixer": ("repository-read",)})
    registry, manifest = (
        strict_json(native_inputs["raw_registry"]),
        strict_json(native_inputs["raw_manifest"]),
    )
    tool = registry["tools"][0]
    tool.update(kind=kind, server_id="unqualified-server" if kind == "mcp" else None)
    if metadata == "image-oci":
        artifact = next(row for row in manifest["artifacts"] if row["kind"] == "image")
        tool.update(
            model_metadata_artifact_id=artifact["artifact_id"],
            model_metadata_digest=artifact["digest"],
        )
    reseal_artifact_fixture(native_inputs, registry, manifest)
    integrations = strict_json(native_inputs["raw_payload"])["spec"]["integration_profiles"]
    assert all(tool["tool_id"] not in row.get("tool_definition_ids", ()) for row in integrations)
    before = copy.deepcopy(native_inputs)
    observed = observe_artifact_predecessors(monkeypatch)
    result = facade.verify_configuration_support_role_bindings(
        **native_inputs, cancel_event=threading.Event()
    )
    assert_artifact_predecessors(before, *observed)
    refs = result.support_role_bindings.tool_artifact_references
    assert tuple((row.tool_id, row.field) for row in refs) == tuple(
        (tool["tool_id"], field) for field in ("input_schema", "model_metadata", "output_schema")
    )
    artifacts = {row["artifact_id"]: row for row in manifest["artifacts"]}
    for row in refs:
        assert row.artifact_id == tool[row.field + "_artifact_id"]
        assert row.digest == tool[row.field + "_digest"] == artifacts[row.artifact_id]["digest"]
        assert (row.kind, row.digest_kind) == (
            artifacts[row.artifact_id]["kind"],
            artifacts[row.artifact_id]["digest_kind"],
        )
        assert row.qualified_for_runtime is False and not hasattr(row, "__dict__")
        assert row.artifact_id not in repr(row)
        with pytest.raises(dataclasses.FrozenInstanceError):
            row.digest = "f" * 64
        with pytest.raises((TypeError, ValueError), match="init=False"):
            dataclasses.replace(row, qualified_for_runtime=True)
    assert native_inputs == before


def test_native_shared_tool_and_artifact_preserve_three_field_rows_once(native_inputs, monkeypatch):
    binding_candidate(
        native_inputs,
        {"code-fixer": ("repository-read", "agent-control"), "verifier": ("repository-read",)},
    )
    registry, manifest = (
        strict_json(native_inputs["raw_registry"]),
        strict_json(native_inputs["raw_manifest"]),
    )
    tool = registry["tools"][0]
    registry["tools"] = [tool]
    for selected_profile in registry["tool_profiles"]:
        selected_profile["tool_ids"] = [tool["tool_id"]]
    for field in ("output_schema", "model_metadata"):
        tool[field + "_artifact_id"] = tool["input_schema_artifact_id"]
        tool[field + "_digest"] = tool["input_schema_digest"]
    reseal_artifact_fixture(native_inputs, registry, manifest)
    completed, verified, tools, profiles, workspaces = observe_artifact_predecessors(monkeypatch)
    result = facade.verify_configuration_support_role_bindings(
        **native_inputs, cancel_event=threading.Event()
    )
    assert_originals_completed(native_inputs, completed, verified)
    assert len(tools) == 1 and len(profiles) == 2 and len(workspaces) == 4
    assert all(
        row.resolved_tool_ids == (tool["tool_id"],) for row in result.support_role_bindings.bindings
    )
    refs = result.support_role_bindings.tool_artifact_references
    assert tuple(row.field for row in refs) == ("input_schema", "model_metadata", "output_schema")
    assert all(row.artifact_id == tool["input_schema_artifact_id"] for row in refs)


@pytest.mark.parametrize("field", ["input_schema", "output_schema", "model_metadata"])
@pytest.mark.parametrize("case", ["missing-id", "lookalike-id", "digest-mismatch"])
def test_native_selected_artifact_join_failures_follow_real_predecessors(
    native_inputs, monkeypatch, field, case
):
    binding_candidate(native_inputs, {"code-fixer": ("repository-read",)})
    registry, manifest = (
        strict_json(native_inputs["raw_registry"]),
        strict_json(native_inputs["raw_manifest"]),
    )
    tool = registry["tools"][0]
    if case == "missing-id":
        tool[field + "_artifact_id"] = "missing-artifact"
    elif case == "lookalike-id":
        row = next(
            row
            for row in manifest["artifacts"]
            if row["artifact_id"] == tool[field + "_artifact_id"]
        )
        row["artifact_id"] = "same-content-and-coordinates-different-id"
    else:
        tool[field + "_digest"] = "f" * 64
    reseal_artifact_fixture(native_inputs, registry, manifest)
    observed = observe_artifact_predecessors(monkeypatch)
    with pytest.raises(ValueError, match=PREFIX):
        facade.verify_configuration_support_role_bindings(
            **native_inputs, cancel_event=threading.Event()
        )
    assert_artifact_predecessors(native_inputs, *observed)


@pytest.mark.parametrize("field", ["input_schema", "output_schema"])
@pytest.mark.parametrize("case", ["policy-kind", "schema-oci-digest-kind"])
def test_native_schema_field_restrictions_are_new_semantic_rejections(
    native_inputs, monkeypatch, field, case
):
    binding_candidate(native_inputs, {"code-fixer": ("repository-read",)})
    registry, manifest = (
        strict_json(native_inputs["raw_registry"]),
        strict_json(native_inputs["raw_manifest"]),
    )
    tool = registry["tools"][0]
    if case == "policy-kind":
        policy = next(
            row
            for row in manifest["artifacts"]
            if row["artifact_id"] == "unqualified-model-metadata"
        )
        tool[field + "_artifact_id"], tool[field + "_digest"] = (
            policy["artifact_id"],
            policy["digest"],
        )
    else:
        row = next(
            row
            for row in manifest["artifacts"]
            if row["artifact_id"] == tool[field + "_artifact_id"]
        )
        row.update(
            transport="oci",
            repository="fixtures.example.invalid/artifacts/selected-schema",
            digest_kind="oci_manifest",
        )
    reseal_artifact_fixture(native_inputs, registry, manifest)
    observed = observe_artifact_predecessors(monkeypatch)
    with pytest.raises(ValueError, match=PREFIX):
        facade.verify_configuration_support_role_bindings(
            **native_inputs, cancel_event=threading.Event()
        )
    assert_artifact_predecessors(native_inputs, *observed)


def test_native_registry_carrier_self_reference_is_compound_rejection_evidence(
    native_inputs, monkeypatch
):
    """No digest fixed point is fabricated; the isolated carrier guard is tested privately."""
    binding_candidate(native_inputs, {"code-fixer": ("repository-read",)})
    registry, manifest = (
        strict_json(native_inputs["raw_registry"]),
        strict_json(native_inputs["raw_manifest"]),
    )
    carrier = next(row for row in manifest["artifacts"] if row["artifact_id"] == "registry-v2")
    registry["tools"][0].update(
        model_metadata_artifact_id="registry-v2", model_metadata_digest=carrier["digest"]
    )
    reseal_artifact_fixture(native_inputs, registry, manifest)
    observed = observe_artifact_predecessors(monkeypatch)
    with pytest.raises(ValueError, match=PREFIX):
        facade.verify_configuration_support_role_bindings(
            **native_inputs, cancel_event=threading.Event()
        )
    assert_artifact_predecessors(native_inputs, *observed)


def test_native_unselected_tool_missing_artifacts_are_not_newly_resolved(
    native_inputs, monkeypatch
):
    binding_candidate(native_inputs, {"code-fixer": ("repository-read",)})
    registry = strict_json(native_inputs["raw_registry"])
    unused = typed_tool("unused", name="unused")
    for field in ("input_schema", "output_schema", "model_metadata"):
        unused[field + "_artifact_id"] = "missing-unused-" + field
    registry["tools"].append(unused)
    reseal_typed_registry(native_inputs, registry)
    observed = observe_artifact_predecessors(monkeypatch)
    result = facade.verify_configuration_support_role_bindings(
        **native_inputs, cancel_event=threading.Event()
    )
    assert_artifact_predecessors(native_inputs, *observed)
    assert {row.tool_id for row in result.support_role_bindings.tool_artifact_references} == {
        "fixture-tool-0"
    }


@pytest.mark.parametrize("selection", ["empty", "core", "support-empty"])
def test_native_empty_tool_union_returns_no_additional_artifact_observations(
    native_inputs, monkeypatch, selection
):
    binding_candidate(
        native_inputs,
        {"code-fixer": ()} if selection == "support-empty" else {},
        ("managed-agent",) if selection == "core" else (),
    )
    completed, verified = observe_instructions_and_signatures(monkeypatch)
    result = facade.verify_configuration_support_role_bindings(
        **native_inputs, cancel_event=threading.Event()
    )
    assert_originals_completed(native_inputs, completed, verified)
    assert result.support_role_bindings.tool_artifact_references == ()
    if selection == "support-empty":
        assert result.support_role_bindings.bindings[0].selected_workspace == "read-only"


def test_native_workspace_failure_precedes_missing_tool_artifact(native_inputs, monkeypatch):
    _, ids = binding_candidate(native_inputs, {"code-fixer": ("repository-read",)})
    native_workspaces(
        native_inputs, ids, {"code-fixer": "isolated-write"}, {"code-fixer": "read-only"}
    )
    registry = strict_json(native_inputs["raw_registry"])
    registry["tools"][0]["input_schema_artifact_id"] = "missing"
    reseal_typed_registry(native_inputs, registry)
    observed = observe_artifact_predecessors(monkeypatch)
    monkeypatch.setattr(
        role_owner._checks,
        "tool_artifacts",
        lambda *a, **k: pytest.fail("artifact join preceded workspace failure"),
    )
    with pytest.raises(
        ValueError, match="^configuration_support_role_bindings_workspace_expansion$"
    ):
        facade.verify_configuration_support_role_bindings(
            **native_inputs, cancel_event=threading.Event()
        )
    completed, verified, tools, profiles, workspaces = observed
    assert_originals_completed(native_inputs, completed, verified)
    assert len(tools) == 1 and len(profiles) == 1 and workspaces == ["isolated-write", "read-only"]


def test_native_retains_exact_verified_manifest_without_new_io_or_caller_reread(
    native_inputs, monkeypatch
):
    binding_candidate(native_inputs, {"code-fixer": ("repository-read",)})
    before = copy.deepcopy(native_inputs)
    observed = observe_artifact_predecessors(monkeypatch)
    original_previous = facade.verify_configuration_support_instruction_sources
    original_artifacts = role_owner._checks.tool_artifacts
    retained, joined = [], []

    def deny(*args, **kwargs):
        pytest.fail("tool artifact phase attempted I/O or schema reload")

    def previous(**kwargs):
        result = original_previous(**kwargs)
        retained.append(result)
        native_inputs["raw_manifest"] = b"caller replaced manifest after original owner"
        for module, name in ((builtins, "open"), (io, "open"), (os, "open"), (facade, "_schemas")):
            closed.setattr(module, name, deny)
        return result

    def artifacts(tool_ids, tools, manifest, references, cancel_event):
        assert manifest is retained[0].catalogs.references.assembly.release.manifest
        assert references is retained[0].catalogs.references.references
        joined.append(manifest)
        return original_artifacts(tool_ids, tools, manifest, references, cancel_event)

    monkeypatch.setattr(facade, "verify_configuration_support_instruction_sources", previous)
    monkeypatch.setattr(role_owner._checks, "tool_artifacts", artifacts)
    with monkeypatch.context() as closed:
        result = facade.verify_configuration_support_role_bindings(
            **native_inputs, cancel_event=threading.Event()
        )
    assert_artifact_predecessors(before, *observed)
    assert len(retained) == len(joined) == 1
    assert len(result.support_role_bindings.tool_artifact_references) == 3


def test_native_cancellation_after_artifact_join_prevents_result_publication(
    native_inputs, monkeypatch
):
    binding_candidate(native_inputs, {"code-fixer": ("repository-read",)})
    event = threading.Event()
    observed = observe_artifact_predecessors(monkeypatch)
    original, joined = role_owner._checks.tool_artifacts, []

    def cancel(*args, **kwargs):
        result = original(*args, **kwargs)
        joined.append(result)
        event.set()
        return result

    monkeypatch.setattr(role_owner._checks, "tool_artifacts", cancel)
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        facade.verify_configuration_support_role_bindings(**native_inputs, cancel_event=event)
    assert_artifact_predecessors(native_inputs, *observed)
    assert len(joined) == 1 and len(joined[0]) == 3


def test_native_schema_invalid_tool_digest_never_reaches_new_artifact_join(
    native_inputs, monkeypatch
):
    binding_candidate(native_inputs, {"code-fixer": ("repository-read",)})
    registry = strict_json(native_inputs["raw_registry"])
    registry["tools"][0]["input_schema_digest"] = "A" * 64
    reseal_typed_registry(native_inputs, registry)
    completed, verified = observe_instructions_and_signatures(monkeypatch)
    monkeypatch.setattr(
        role_owner._checks,
        "tool_artifacts",
        lambda *a, **k: pytest.fail("invalid schema reached artifact join"),
    )
    with pytest.raises(ValueError) as caught:
        facade.verify_configuration_support_role_bindings(
            **native_inputs, cancel_event=threading.Event()
        )
    assert completed == []
    assert verified == [sha(native_inputs["raw_revision"]), sha(native_inputs["raw_manifest"])]
    assert not str(caught.value).startswith("configuration_support_role_bindings_")


def native_role_models(arguments, selected):
    registry = strict_json(arguments["raw_registry"])
    for row in registry["roles"]:
        if row["role_id"] in selected:
            row["model_profile_id"] = selected[row["role_id"]]
    reseal_typed_registry(arguments, registry)


def observe_model_predecessors(monkeypatch):
    """Retain actual signature/instruction/tool/workspace/artifact results only."""
    observed = observe_artifact_predecessors(monkeypatch)
    original = role_owner._checks.tool_artifacts
    artifacts = []

    def join(*args, **kwargs):
        result = original(*args, **kwargs)
        artifacts.append(result)
        return result

    monkeypatch.setattr(role_owner._checks, "tool_artifacts", join)
    return observed, artifacts


@pytest.mark.parametrize("case", ["shared-model", "shared-wire", "distinct-wires"])
@pytest.mark.parametrize("with_tools", [False, True], ids=["empty-tools", "selected-tools"])
def test_native_role_model_closure_retains_independent_authentication_and_consumers(
    native_inputs, monkeypatch, case, with_tools
):
    binding_candidate(
        native_inputs,
        {
            "verifier": ("knowledge",) if with_tools else (),
            "code-fixer": ("repository-read",) if with_tools else (),
        },
    )
    other = {
        "shared-model": "main-agent",
        "shared-wire": "memory-extraction",
        "distinct-wires": "knowledge-embedding",
    }[case]
    selected = {"code-fixer": "main-agent", "verifier": other}
    native_role_models(native_inputs, selected)
    before = copy.deepcopy(native_inputs)
    observed, artifacts = observe_model_predecessors(monkeypatch)
    original_models, joined = role_owner._checks.role_model_references, []

    def models(*args, **kwargs):
        result = original_models(*args, **kwargs)
        joined.append(result)
        return result

    monkeypatch.setattr(role_owner._checks, "role_model_references", models)
    if case == "shared-model":
        result = facade.verify_configuration_support_role_bindings(
            **native_inputs, cancel_event=threading.Event()
        )
    else:
        # 83 proved these references exist. Their retained role lists grant no eligibility.
        with pytest.raises(
            ValueError, match="^configuration_support_role_bindings_model_eligibility$"
        ):
            facade.verify_configuration_support_role_bindings(
                **native_inputs, cancel_event=threading.Event()
            )
    completed, verified, tools, profiles, workspaces = observed
    assert_originals_completed(before, completed, verified)
    assert len(tools) == 1 and len(profiles) == (2 if with_tools else 0) and len(workspaces) == 4
    assert len(artifacts) == 1 and len(artifacts[0]) == (6 if with_tools else 0)
    mapping = dict(completed[0].catalogs.references.references.model_references)
    expected = tuple((role, model, mapping[model]) for role, model in sorted(selected.items()))
    assert len(joined) == 1
    rows = joined[0]
    assert (
        tuple((row.role_id, row.model_profile_id, row.wire_contract_id) for row in rows) == expected
    )
    assert (rows[0].wire_contract_id == rows[1].wire_contract_id) is (case != "distinct-wires")
    assert len(rows) == 2 and all(row.qualified_for_runtime is False for row in rows)
    if case == "shared-model":
        assert result.support_role_bindings.model_references is rows
        assert (
            result.qualified_for_runtime
            is result.support_role_bindings.qualified_for_runtime
            is False
        )
    assert all(
        not hasattr(row, "__dict__") and row.model_profile_id not in repr(row) for row in rows
    )
    with pytest.raises(dataclasses.FrozenInstanceError):
        rows[0].wire_contract_id = "changed"
    with pytest.raises((TypeError, ValueError), match="init=False"):
        dataclasses.replace(rows[0], qualified_for_runtime=True)
    assert native_inputs == before


@pytest.mark.parametrize("model", ["missing-model", "MAIN-AGENT", "wire-responses"])
@pytest.mark.parametrize("with_tools", [False, True], ids=["empty-tools", "selected-tools"])
def test_native_missing_role_model_fails_after_every_actual_predecessor(
    native_inputs, monkeypatch, model, with_tools
):
    binding_candidate(native_inputs, {"code-fixer": ("repository-read",) if with_tools else ()})
    native_role_models(native_inputs, {"code-fixer": model})
    before = copy.deepcopy(native_inputs)
    observed, artifacts = observe_model_predecessors(monkeypatch)
    with pytest.raises(ValueError, match="^configuration_support_role_bindings_model_reference$"):
        facade.verify_configuration_support_role_bindings(
            **native_inputs, cancel_event=threading.Event()
        )
    completed, verified, tools, profiles, workspaces = observed
    assert_originals_completed(before, completed, verified)
    assert len(tools) == 1 and len(profiles) == (1 if with_tools else 0)
    assert workspaces == ["read-only", "isolated-write"]
    assert len(artifacts) == 1 and len(artifacts[0]) == (3 if with_tools else 0)
    assert model not in dict(completed[0].catalogs.references.references.model_references)
    assert native_inputs == before


@pytest.mark.parametrize("core", [(), ("managed-agent",)], ids=["empty", "core-only"])
def test_native_empty_and_core_models_remain_outside_new_claim(native_inputs, monkeypatch, core):
    binding_candidate(native_inputs, {}, core)
    native_role_models(native_inputs, dict.fromkeys(core, "unresolved-core-model"))
    completed, verified = observe_instructions_and_signatures(monkeypatch)
    monkeypatch.setattr(
        role_owner._checks,
        "role_model_references",
        lambda *a, **k: pytest.fail("core models inspected"),
    )
    result = facade.verify_configuration_support_role_bindings(
        **native_inputs, cancel_event=threading.Event()
    )
    assert_originals_completed(native_inputs, completed, verified)
    assert result.support_role_bindings.model_references == ()
    assert result.support_role_bindings.unchecked_core_role_ids == core


def test_native_artifact_rejection_precedes_missing_role_model(native_inputs, monkeypatch):
    binding_candidate(native_inputs, {"code-fixer": ("repository-read",)})
    registry = strict_json(native_inputs["raw_registry"])
    registry["roles"][0]["model_profile_id"] = "missing-model"
    registry["tools"][0]["input_schema_artifact_id"] = "missing-artifact"
    reseal_typed_registry(native_inputs, registry)
    observed, artifacts = observe_model_predecessors(monkeypatch)
    monkeypatch.setattr(
        role_owner._checks,
        "role_model_references",
        lambda *a, **k: pytest.fail("model closure preceded artifact failure"),
    )
    with pytest.raises(ValueError, match="^configuration_support_role_bindings_artifact$"):
        facade.verify_configuration_support_role_bindings(
            **native_inputs, cancel_event=threading.Event()
        )
    assert_artifact_predecessors(native_inputs, *observed)
    assert artifacts == []


@pytest.mark.parametrize(
    "case", ["missing-wire", "different-provider-revision", "invalid-role-schema"]
)
def test_native_original_model_or_role_failures_do_not_claim_new_join_coverage(
    native_inputs, monkeypatch, case
):
    binding_candidate(native_inputs, {"code-fixer": ()})
    payload = strict_json(native_inputs["raw_payload"])
    registry = strict_json(native_inputs["raw_registry"])
    manifest = strict_json(native_inputs["raw_manifest"])
    if case == "missing-wire":
        payload["spec"]["model_profiles"][0]["wire_contract_id"] = "missing-wire"
        resign(native_inputs, payload, manifest)
    elif case == "different-provider-revision":
        wire_id = payload["spec"]["model_profiles"][0]["wire_contract_id"]
        next(row for row in registry["model_wire_contracts"] if row["wire_contract_id"] == wire_id)[
            "provider_revision"
        ] = "different-provider"
        reseal_typed_registry(native_inputs, registry)
    else:
        registry["roles"][0]["model_profile_id"] = None
        reseal_typed_registry(native_inputs, registry)
    completed, verified = observe_instructions_and_signatures(monkeypatch)
    monkeypatch.setattr(
        role_owner._checks,
        "role_model_references",
        lambda *a, **k: pytest.fail("unverified model mapping reached new stage"),
    )
    with pytest.raises(ValueError) as raised:
        facade.verify_configuration_support_role_bindings(
            **native_inputs, cancel_event=threading.Event()
        )
    assert completed == []
    assert verified == [sha(native_inputs["raw_revision"]), sha(native_inputs["raw_manifest"])]
    assert not str(raised.value).startswith("configuration_support_role_bindings_")


def test_native_model_join_uses_exact_retained_mapping_after_caller_replacement_without_io(
    native_inputs, monkeypatch
):
    binding_candidate(native_inputs, {"code-fixer": ("repository-read",)})
    before = copy.deepcopy(native_inputs)
    observed, artifacts = observe_model_predecessors(monkeypatch)
    original_previous = facade.verify_configuration_support_instruction_sources
    original_join = role_owner._checks.role_model_references
    retained, joined = [], []

    def deny(*args, **kwargs):
        pytest.fail("model closure performed an additional resource or schema read")

    def previous(**kwargs):
        result = original_previous(**kwargs)
        retained.append(result)
        native_inputs["raw_registry"] = b"replaced caller registry"
        native_inputs["raw_payload"] = b"replaced caller profile"
        for module, name in ((builtins, "open"), (io, "open"), (os, "open"), (facade, "_schemas")):
            closed.setattr(module, name, deny)
        return result

    def join(support, roles, mapping, cancel_event):
        assert mapping is retained[0].catalogs.references.references.model_references
        assert len(artifacts) == 1
        result = original_join(support, roles, mapping, cancel_event)
        joined.append(result)
        return result

    monkeypatch.setattr(facade, "verify_configuration_support_instruction_sources", previous)
    monkeypatch.setattr(role_owner._checks, "role_model_references", join)
    with monkeypatch.context() as closed:
        result = facade.verify_configuration_support_role_bindings(
            **native_inputs, cancel_event=threading.Event()
        )
    assert_artifact_predecessors(before, *observed)
    assert len(retained) == len(joined) == 1
    assert result.support_role_bindings.model_references is joined[0]
    row = joined[0][0]
    assert (row.role_id, row.model_profile_id, row.wire_contract_id) == (
        "code-fixer",
        "main-agent",
        "wire-responses",
    )
    assert result.support_role_bindings.registry_sha256 == sha(before["raw_registry"])


def test_native_cancellation_after_real_model_join_prevents_result_publication(
    native_inputs, monkeypatch
):
    binding_candidate(native_inputs, {"code-fixer": ()})
    event = threading.Event()
    observed, artifacts = observe_model_predecessors(monkeypatch)
    original = role_owner._checks.role_model_references
    joined = []

    def cancel(*args, **kwargs):
        result = original(*args, **kwargs)
        joined.append(result)
        event.set()
        return result

    monkeypatch.setattr(role_owner._checks, "role_model_references", cancel)
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        facade.verify_configuration_support_role_bindings(**native_inputs, cancel_event=event)
    completed, verified, tools, profiles, workspaces = observed
    assert_originals_completed(native_inputs, completed, verified)
    assert len(tools) == 1 and profiles == [] and workspaces == ["read-only", "isolated-write"]
    assert artifacts == [()] and len(joined) == 1 and len(joined[0]) == 1


def native_model_eligibilities(arguments, declarations):
    """Change only explicit fixture declarations, then independently sign both originals."""
    payload = strict_json(arguments["raw_payload"])
    for row in payload["spec"]["model_profiles"]:
        if row["profile_id"] in declarations:
            row["role_ids"] = list(declarations[row["profile_id"]])
    resign(arguments, payload, strict_json(arguments["raw_manifest"]))


def observe_eligibility_predecessors(monkeypatch):
    observed, artifacts = observe_model_predecessors(monkeypatch)
    original, models = role_owner._checks.role_model_references, []

    def join(*args, **kwargs):
        result = original(*args, **kwargs)
        models.append(result)
        return result

    monkeypatch.setattr(role_owner._checks, "role_model_references", join)
    return observed, artifacts, models


@pytest.mark.parametrize(
    "other", ["memory-extraction", "knowledge-embedding"], ids=["shared-wire", "distinct-wire"]
)
@pytest.mark.parametrize("with_tools", [False, True], ids=["empty-tools", "selected-tools"])
def test_native_multiple_models_pass_only_with_explicit_signed_role_eligibility(
    native_inputs, monkeypatch, other, with_tools
):
    binding_candidate(
        native_inputs,
        {
            "code-fixer": ("repository-read",) if with_tools else (),
            "verifier": ("knowledge",) if with_tools else (),
        },
    )
    native_role_models(native_inputs, {"code-fixer": "main-agent", "verifier": other})
    native_model_eligibilities(native_inputs, {"main-agent": ["code-fixer"], other: ["verifier"]})
    before = copy.deepcopy(native_inputs)
    observed, artifacts, models = observe_eligibility_predecessors(monkeypatch)
    result = facade.verify_configuration_support_role_bindings(
        **native_inputs, cancel_event=threading.Event()
    )
    completed, verified, tools, profiles, workspaces = observed
    assert_originals_completed(before, completed, verified)
    assert len(tools) == 1 and len(profiles) == (2 if with_tools else 0) and len(workspaces) == 4
    assert len(artifacts) == len(models) == 1 and len(artifacts[0]) == (6 if with_tools else 0)
    assert result.support_role_bindings.model_references is models[0]
    assert tuple((row.role_id, row.model_profile_id) for row in models[0]) == (
        ("code-fixer", "main-agent"),
        ("verifier", other),
    )
    assert all(row.qualified_for_runtime is False for row in models[0])
    assert (
        result.qualified_for_runtime is result.support_role_bindings.qualified_for_runtime is False
    )
    assert native_inputs == before


@pytest.mark.parametrize(
    "case", ["empty", "other-role", "case", "space", "prefix", "wildcard", "other-model"]
)
@pytest.mark.parametrize("with_tools", [False, True], ids=["empty-tools", "selected-tools"])
def test_native_ineligible_role_rejects_after_genuine_model_and_all_predecessor_returns(
    native_inputs, monkeypatch, case, with_tools
):
    binding_candidate(native_inputs, {"code-fixer": ("repository-read",) if with_tools else ()})
    roles = {
        "empty": [],
        "other-role": ["general-troubleshooter"],
        "case": ["Code-fixer"],
        "space": ["code-fixer "],
        "prefix": ["team/code-fixer"],
        "wildcard": ["*"],
        "other-model": [],
    }[case]
    declarations = {"main-agent": roles}
    if case == "other-model":
        declarations["memory-extraction"] = ["code-fixer"]
    native_model_eligibilities(native_inputs, declarations)
    before = copy.deepcopy(native_inputs)
    observed, artifacts, models = observe_eligibility_predecessors(monkeypatch)
    with pytest.raises(ValueError, match="^configuration_support_role_bindings_model_eligibility$"):
        facade.verify_configuration_support_role_bindings(
            **native_inputs, cancel_event=threading.Event()
        )
    completed, verified, tools, profiles, workspaces = observed
    assert_originals_completed(before, completed, verified)
    assert len(tools) == 1 and len(profiles) == (1 if with_tools else 0)
    assert workspaces == ["read-only", "isolated-write"]
    assert len(artifacts) == len(models) == 1 and len(artifacts[0]) == (3 if with_tools else 0)
    assert tuple(
        (row.role_id, row.model_profile_id, row.wire_contract_id) for row in models[0]
    ) == (("code-fixer", "main-agent", "wire-responses"),)
    assert native_inputs == before


def test_native_duplicate_eligibility_entries_are_retained_at_real_thirty_bound(
    native_inputs, monkeypatch
):
    binding_candidate(native_inputs, {"code-fixer": ()})
    native_model_eligibilities(native_inputs, {"main-agent": ["code-fixer"] * 30})
    observed, artifacts, models = observe_eligibility_predecessors(monkeypatch)
    result = facade.verify_configuration_support_role_bindings(
        **native_inputs, cancel_event=threading.Event()
    )
    assert_originals_completed(native_inputs, observed[0], observed[1])
    assert artifacts == [()] and len(models) == 1
    retained = strict_json(result.instructions.catalogs.references.assembly.profile_bytes)
    main = next(
        row for row in retained["spec"]["model_profiles"] if row["profile_id"] == "main-agent"
    )
    assert main["role_ids"] == ["code-fixer"] * 30
    assert result.support_role_bindings.model_references is models[0]


def test_native_profile_binding_uses_exact_retained_assembly_bytes_without_extra_io(
    native_inputs, monkeypatch
):
    binding_candidate(native_inputs, {"code-fixer": ("repository-read",)})
    before = copy.deepcopy(native_inputs)
    observed, artifacts, models = observe_eligibility_predecessors(monkeypatch)
    original_previous = facade.verify_configuration_support_instruction_sources
    original_stage = role_owner._checks.check_role_model_eligibility
    retained, qualified = [], []

    def deny(*args, **kwargs):
        pytest.fail("eligibility performed additional I/O or schema loading")

    def previous(**kwargs):
        result = original_previous(**kwargs)
        retained.append(result)
        native_inputs["raw_payload"] = b"caller replaced profile after authentication"
        native_inputs["raw_registry"] = b"caller replaced registry after authentication"
        for module, name in ((builtins, "open"), (io, "open"), (os, "open"), (facade, "_schemas")):
            closed.setattr(module, name, deny)
        return result

    def stage(profile_bytes, references, model_references, cancel_event):
        assert profile_bytes is retained[0].catalogs.references.assembly.profile_bytes
        expected_profile = strict_json(before["raw_payload"])
        expected_profile["spec"]["configuration_digest"] = sha(before["raw_payload"])
        expected_profile["spec"]["release_manifest_digest"] = sha(before["raw_manifest"])
        assert profile_bytes == canonical_json(expected_profile)
        assert references is retained[0].catalogs.references.references
        assert references.profile_sha256 == sha(profile_bytes)
        assert len(artifacts) == len(models) == 1 and model_references is models[0]
        result = original_stage(profile_bytes, references, model_references, cancel_event)
        qualified.append(result)
        return result

    monkeypatch.setattr(facade, "verify_configuration_support_instruction_sources", previous)
    monkeypatch.setattr(role_owner._checks, "check_role_model_eligibility", stage)
    with monkeypatch.context() as closed:
        result = facade.verify_configuration_support_role_bindings(
            **native_inputs, cancel_event=threading.Event()
        )
    assert_artifact_predecessors(before, *observed)
    assert len(retained) == 1 and qualified == [None]
    assert result.support_role_bindings.model_references is models[0]
    assert result.qualified_for_runtime is False


def test_native_cancellation_after_actual_eligibility_prevents_publication(
    native_inputs, monkeypatch
):
    binding_candidate(native_inputs, {"code-fixer": ()})
    event = threading.Event()
    observed, artifacts, models = observe_eligibility_predecessors(monkeypatch)
    original, completed = role_owner._checks.check_role_model_eligibility, []

    def cancel(*args, **kwargs):
        result = original(*args, **kwargs)
        completed.append(result)
        event.set()
        return result

    monkeypatch.setattr(role_owner._checks, "check_role_model_eligibility", cancel)
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        facade.verify_configuration_support_role_bindings(**native_inputs, cancel_event=event)
    assert_originals_completed(native_inputs, observed[0], observed[1])
    assert artifacts == [()] and len(models) == 1 and completed == [None]


def test_private_profile_bytes_are_not_an_additional_public_override(inputs):
    arguments = _unchecked_arguments(inputs, {})
    arguments["raw_support_instruction_sources_by_path"] = {}
    with pytest.raises(TypeError, match="profile_bytes"):
        facade.verify_configuration_support_role_bindings(
            **arguments, profile_bytes=b"{}", cancel_event=threading.Event()
        )
