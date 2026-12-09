"""Private bounded role observations; constructed inputs prove no authentication."""

import copy
import dataclasses
import json
import threading
import traceback

import pytest
from tests.unit.test_configuration_agent_catalog_sources import HostileBytes, role_binding, sha
from tests.unit.test_configuration_references import documents, reseal

from ai_support import configuration_agent_catalog_sources as catalogs
from ai_support import configuration_support_role_bindings as owner
from ai_support.configuration_references import ConfigurationReferences
from ai_support.configuration_support_instruction_sources import _SupportInstructionSources
from ai_support.contracts import canonical_json, strict_json

LIMIT = 1024 * 1024
PREFIX = r"^configuration_support_role_bindings_[a-z_]+$"


def profile(identity, *, root_only=False, consumer_class="agent_role"):
    return dict(
        profile_id=identity,
        resolution="exact-reviewed-release-definitions",
        root_only=root_only,
        consumer_class=consumer_class,
    )


def encoded(value):
    # Escaped surrogates are deliberate malformed identifier fixtures.
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"), sort_keys=True).encode()


def catalog_content(arguments, path):
    return strict_json(
        next(
            row.source_bytes
            for row in arguments["catalog_sources"].sources
            if row.source_path == path
        )
    )


def replace_catalog(arguments, path, content):
    raw = encoded(content)
    old = arguments["catalog_sources"]
    sources = tuple(
        dataclasses.replace(
            row, source_bytes=raw, source_sha256=sha(raw), packaged_source_sha256=sha(raw)
        )
        if row.source_path == path
        else row
        for row in old.sources
    )
    arguments["catalog_sources"] = dataclasses.replace(old, sources=sources)


def replace_registry(arguments, registry):
    raw = encoded(registry)
    arguments["raw_registry"] = raw
    arguments["references"] = dataclasses.replace(arguments["references"], registry_sha256=sha(raw))


def candidate(requested=None, core_ids=("managed-agent",)):
    requested = (
        {"role-a": ("root", "read"), "role-b": ("read",)} if requested is None else requested
    )
    payload, registry, manifest = documents()
    registry["roles"] = []
    for identity, selected in [*requested.items(), *((identity, ()) for identity in core_ids)]:
        row = role_binding(identity, "a" * 64)
        row["tool_profile_ids"] = list(selected)
        registry["roles"].append(row)
    reseal(payload, registry, manifest["artifacts"][-1])
    raw = canonical_json(registry)
    references = ConfigurationReferences(
        profile_sha256=sha(canonical_json(payload)),
        manifest_sha256=sha(canonical_json(manifest)),
        schema_sha256="a" * 64,
        registry_sha256=sha(raw),
        registry_content_sha256=registry["digest"],
        registry_artifact_id="registry-v2",
        model_references=(),
        artifact_references=(),
        mcp_references=(),
        mcp_artifact_references=(),
        mirror_references=(),
        unchecked_integration_profile_ids=(),
    )
    capabilities = {
        "tool_profiles": [
            profile("read"),
            profile("root", root_only=True),
            profile("other"),
            profile("external", consumer_class="external_contributor"),
        ],
        "skills": [{"skill_id": "dependency-skill", "requested_capabilities": ["other"]}],
    }
    support = {
        "roles": [
            {
                "role_id": "role-a",
                "tool_profiles": ["root", "read"],
                "required_skills": ["dependency-skill"],
            },
            {"role_id": "role-b", "tool_profiles": ["other", "read"]},
            {"role_id": "unused", "tool_profiles": ["unresolved-unused"]},
        ]
    }
    content = [
        (
            "agent-templates.json",
            {"templates": [{"subsystem": "core", "role_id": identity} for identity in core_ids]},
        ),
        ("capabilities.json", capabilities),
    ]
    if requested:
        content.append(("support-agent-skills/catalog.json", support))
    observations = tuple(
        catalogs._AgentCatalogSource(
            path, "catalog-" + str(index), encoded(value), sha(encoded(value)), sha(encoded(value))
        )
        for index, (path, value) in enumerate(content)
    )
    selected = tuple(sorted(requested))
    return dict(
        raw_registry=raw,
        references=references,
        catalog_sources=catalogs._AgentCatalogSources(
            observations, tuple(sorted(core_ids)), selected, "a" * 64
        ),
        instruction_sources=_SupportInstructionSources(
            (), selected, ("dependency-skill",) if selected else (), ()
        ),
        cancel_event=threading.Event(),
    )


@pytest.mark.parametrize(
    "requested",
    [{"role-a": ()}, {"role-a": ("read",)}, {"role-a": ("root", "read"), "role-b": ("other",)}],
    ids=["empty-subset", "one-profile", "multiple-roles"],
)
def test_known_subsets_are_sorted_observations_with_only_selected_root_constraints(requested):
    arguments = candidate(requested)
    result = owner._check_support_role_bindings(**arguments)
    assert type(result.bindings) is tuple
    assert result.registry_sha256 == sha(arguments["raw_registry"])
    assert result.unchecked_core_role_ids == ("managed-agent",)
    assert tuple(row.role_id for row in result.bindings) == tuple(sorted(requested))
    for row in result.bindings:
        assert row.selected_tool_profile_ids == tuple(sorted(requested[row.role_id]))
        assert row.declared_tool_profile_ceiling_ids == (
            ("read", "root") if row.role_id == "role-a" else ("other", "read")
        )
        assert row.root_only_tool_profile_ids == (
            ("root",) if "root" in requested[row.role_id] else ()
        )
        assert row.qualified_for_runtime is False
        assert row.role_id not in repr(row)
        with pytest.raises(dataclasses.FrozenInstanceError):
            row.selected_tool_profile_ids = ("other",)
        # CPython 3.12/3.13 use different classes for this same init=False refusal.
        with pytest.raises((TypeError, ValueError), match="init=False"):
            dataclasses.replace(row, qualified_for_runtime=True)
    assert result.qualified_for_runtime is False
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.bindings = ()
    with pytest.raises((TypeError, ValueError), match="init=False"):
        dataclasses.replace(result, qualified_for_runtime=True)
    assert all(
        not hasattr(result, field)
        for field in (
            "dependency_closure_verified",
            "tool_grants",
            "task_root",
            "active_generation",
            "compiled_catalog_digest",
        )
    )


@pytest.mark.parametrize("core_ids", [(), ("managed-agent", "judge")])
def test_empty_and_core_only_leave_core_ceilings_explicitly_unchecked(core_ids):
    arguments = candidate({}, core_ids)
    replace_catalog(
        arguments, "capabilities.json", {"tool_profiles": "not needed for unchecked core"}
    )
    registry = strict_json(arguments["raw_registry"])
    for row in registry["roles"]:
        row["tool_profile_ids"] = ["unknown-core-profile"]
    replace_registry(arguments, registry)
    result = owner._check_support_role_bindings(**arguments)
    assert result.bindings == ()
    assert result.unchecked_core_role_ids == tuple(sorted(core_ids))
    assert result.qualified_for_runtime is False


@pytest.mark.parametrize(
    "selected",
    [["read", "read"], ["unknown-private-profile"], ["other"], ["external"]],
    ids=["duplicate", "unknown", "other-role", "external-contributor"],
)
def test_selection_cannot_expand_the_role_ceiling_or_infer_dependency_grants(selected):
    arguments = candidate({"role-a": selected})
    with pytest.raises(ValueError, match=PREFIX) as raised:
        owner._check_support_role_bindings(**arguments)
    assert "unknown-private-profile" not in "".join(traceback.format_exception(raised.value))


@pytest.mark.parametrize(
    "ceiling",
    [None, "read", ["read", "read"], ["unresolved"], ["external"]],
    ids=["null", "text", "duplicate", "unresolved", "external-even-unrequested"],
)
def test_selected_role_entire_declared_ceiling_must_resolve(ceiling):
    arguments = candidate({"role-a": ()})
    support = catalog_content(arguments, "support-agent-skills/catalog.json")
    support["roles"][0]["tool_profiles"] = ceiling
    replace_catalog(arguments, "support-agent-skills/catalog.json", support)
    with pytest.raises(ValueError, match=PREFIX):
        owner._check_support_role_bindings(**arguments)


@pytest.mark.parametrize(
    "ceiling",
    [None, "bad-list", ["read", "read"], ["unresolved"]],
    ids=["null", "text", "duplicate", "unresolved"],
)
def test_unselected_role_ceilings_are_not_claimed_or_required(ceiling):
    arguments = candidate({"role-a": ("read",)})
    support = catalog_content(arguments, "support-agent-skills/catalog.json")
    support["roles"][-1]["tool_profiles"] = ceiling
    replace_catalog(arguments, "support-agent-skills/catalog.json", support)
    assert owner._check_support_role_bindings(**arguments).bindings[
        0
    ].selected_tool_profile_ids == ("read",)


@pytest.mark.parametrize(
    "case",
    [
        "missing_field",
        "extra_field",
        "resolution",
        "root_integer",
        "root_text",
        "consumer",
        "duplicate_id",
        "nonobject",
        "nonlist",
    ],
)
def test_all_inventory_rows_have_closed_shapes_even_when_unselected(case):
    arguments = candidate({"role-a": ("read",)})
    content = catalog_content(arguments, "capabilities.json")
    row = content["tool_profiles"][-1]
    if case == "missing_field":
        del row["resolution"]
    elif case == "extra_field":
        row["extra"] = True
    elif case == "resolution":
        row["resolution"] = "infer-from-skill"
    elif case == "root_integer":
        row["root_only"] = 1
    elif case == "root_text":
        row["root_only"] = "false"
    elif case == "consumer":
        row["consumer_class"] = "anyone"
    elif case == "duplicate_id":
        row["profile_id"] = "read"
    elif case == "nonobject":
        content["tool_profiles"][-1] = []
    else:
        content["tool_profiles"] = {}
    replace_catalog(arguments, "capabilities.json", content)
    with pytest.raises(ValueError, match=PREFIX):
        owner._check_support_role_bindings(**arguments)


@pytest.mark.parametrize(
    "identity",
    ["", None, 7, "bad\x00id", "\ud800", "x" * 513],
    ids=["empty", "null", "number", "nul", "surrogate", "too-long"],
)
@pytest.mark.parametrize("position", ["inventory", "ceiling", "selection"])
def test_profile_identity_constraints_are_exact_and_content_free(identity, position):
    arguments = candidate({"role-a": ()})
    if position == "inventory":
        content = catalog_content(arguments, "capabilities.json")
        content["tool_profiles"][-1]["profile_id"] = identity
        replace_catalog(arguments, "capabilities.json", content)
    elif position == "ceiling":
        content = catalog_content(arguments, "support-agent-skills/catalog.json")
        content["roles"][0]["tool_profiles"] = [identity]
        replace_catalog(arguments, "support-agent-skills/catalog.json", content)
    else:
        registry = strict_json(arguments["raw_registry"])
        registry["roles"][0]["tool_profile_ids"] = [identity]
        replace_registry(arguments, registry)
    with pytest.raises(ValueError, match=PREFIX):
        owner._check_support_role_bindings(**arguments)


@pytest.mark.parametrize("length", [1, 512])
def test_identity_limit_counts_unicode_characters_without_normalization(length):
    identity = "é" * length
    arguments = candidate({"role-a": (identity,)})
    replace_catalog(arguments, "capabilities.json", {"tool_profiles": [profile(identity)]})
    support = catalog_content(arguments, "support-agent-skills/catalog.json")
    support["roles"][0]["tool_profiles"] = [identity]
    replace_catalog(arguments, "support-agent-skills/catalog.json", support)
    assert owner._check_support_role_bindings(**arguments).bindings[
        0
    ].selected_tool_profile_ids == (identity,)
    registry = strict_json(arguments["raw_registry"])
    registry["roles"][0]["tool_profile_ids"] = ["e\u0301" * length]
    replace_registry(arguments, registry)
    with pytest.raises(ValueError, match=PREFIX):
        owner._check_support_role_bindings(**arguments)


@pytest.mark.parametrize("count,valid", [(0, False), (1, True), (100, True), (101, False)])
def test_inventory_count_boundaries_with_empty_selected_ceiling(count, valid):
    arguments = candidate({"role-a": ()})
    replace_catalog(
        arguments,
        "capabilities.json",
        {"tool_profiles": [profile("p" + str(index)) for index in range(count)]},
    )
    support = catalog_content(arguments, "support-agent-skills/catalog.json")
    support["roles"][0]["tool_profiles"] = []
    replace_catalog(arguments, "support-agent-skills/catalog.json", support)
    if valid:
        assert (
            owner._check_support_role_bindings(**arguments)
            .bindings[0]
            .declared_tool_profile_ceiling_ids
            == ()
        )
    else:
        with pytest.raises(ValueError, match=PREFIX):
            owner._check_support_role_bindings(**arguments)


@pytest.mark.parametrize("count,valid", [(20, True), (21, False)])
def test_declared_ceiling_count_boundary(count, valid):
    identities = tuple("p" + str(index) for index in range(count))
    arguments = candidate({"role-a": identities})
    replace_catalog(
        arguments,
        "capabilities.json",
        {"tool_profiles": [profile(identity) for identity in identities]},
    )
    support = catalog_content(arguments, "support-agent-skills/catalog.json")
    support["roles"][0]["tool_profiles"] = list(identities)
    replace_catalog(arguments, "support-agent-skills/catalog.json", support)
    if valid:
        assert (
            len(
                owner._check_support_role_bindings(**arguments)
                .bindings[0]
                .selected_tool_profile_ids
            )
            == 20
        )
    else:
        with pytest.raises(ValueError, match=PREFIX):
            owner._check_support_role_bindings(**arguments)


@pytest.mark.parametrize("count,valid", [(30, True), (31, False)])
def test_registry_role_count_boundary(count, valid):
    arguments = candidate({}, tuple("core-" + str(index) for index in range(count)))
    if valid:
        assert len(owner._check_support_role_bindings(**arguments).unchecked_core_role_ids) == 30
    else:
        with pytest.raises(ValueError, match=PREFIX):
            owner._check_support_role_bindings(**arguments)


@pytest.mark.parametrize(
    "case",
    [
        "duplicate",
        "missing_role",
        "extra_role",
        "core_support_overlap",
        "instruction_partition",
        "catalog_partition",
        "malformed_roles",
    ],
)
def test_complete_registry_selection_must_equal_both_authenticated_partitions(case):
    arguments = candidate()
    registry = strict_json(arguments["raw_registry"])
    if case == "duplicate":
        registry["roles"].append(copy.deepcopy(registry["roles"][0]))
    elif case == "missing_role":
        registry["roles"].pop()
    elif case == "extra_role":
        registry["roles"].append(role_binding("unretained-role", "a" * 64))
    elif case == "malformed_roles":
        registry["roles"] = {}
    elif case == "core_support_overlap":
        arguments["catalog_sources"] = dataclasses.replace(
            arguments["catalog_sources"], selected_core_role_ids=("managed-agent", "role-a")
        )
    elif case == "catalog_partition":
        arguments["catalog_sources"] = dataclasses.replace(
            arguments["catalog_sources"], selected_support_role_ids=("role-a",)
        )
    else:
        arguments["instruction_sources"] = dataclasses.replace(
            arguments["instruction_sources"], selected_support_role_ids=("role-a",)
        )
    replace_registry(arguments, registry)
    with pytest.raises(ValueError, match=PREFIX):
        owner._check_support_role_bindings(**arguments)


def test_registry_digest_join_precedes_any_json_role_inspection(monkeypatch):
    arguments = candidate()
    arguments["raw_registry"] = b"private invalid JSON"
    monkeypatch.setattr(owner, "strict_json", lambda *_: pytest.fail("unjoined registry parsed"))
    with pytest.raises(ValueError, match=PREFIX):
        owner._check_support_role_bindings(**arguments)


@pytest.mark.parametrize(
    "raw",
    [b"", b"x" * (LIMIT + 1), "{}", bytearray(b"{}"), memoryview(b"{}"), HostileBytes(b"{}")],
    ids=["empty", "oversized", "text", "bytearray", "memoryview", "hostile-bytes"],
)
def test_registry_capture_rejects_nonconcrete_or_unbounded_bytes(raw):
    with pytest.raises(ValueError, match=PREFIX):
        owner._snapshot_support_role_registry(raw, threading.Event())


def test_registry_capture_preserves_exact_immutable_bytes_at_limit():
    raw = b"{}" + b" " * (LIMIT - 2)
    assert owner._snapshot_support_role_registry(raw, threading.Event()) is raw


@pytest.mark.parametrize("boundary", ["snapshot", "checker"])
def test_precancelled_work_is_not_a_semantic_error(boundary):
    arguments = candidate()
    event = arguments["cancel_event"]
    event.set()
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        if boundary == "snapshot":
            owner._snapshot_support_role_registry(arguments["raw_registry"], event)
        else:
            owner._check_support_role_bindings(**arguments)


def test_cancellation_during_bounded_inventory_processing(monkeypatch):
    arguments = candidate()
    original = owner.strict_json

    def parse(raw, **kwargs):
        result = original(raw, **kwargs)
        if "tool_profiles" in result:
            arguments["cancel_event"].set()
        return result

    monkeypatch.setattr(owner, "strict_json", parse)
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        owner._check_support_role_bindings(**arguments)
