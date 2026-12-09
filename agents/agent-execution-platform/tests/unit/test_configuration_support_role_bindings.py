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
from ai_support import configuration_role_dependencies as dependency_owner
from ai_support import configuration_support_role_bindings as owner
from ai_support.configuration_references import ConfigurationReferences
from ai_support.configuration_support_instruction_sources import _SupportInstructionSources
from ai_support.contracts import canonical_json, strict_json
from ai_support.release_manifest import VerifiedManifest

LIMIT = 1024 * 1024
PREFIX = r"^configuration_support_role_bindings_[a-z_]+$"


def profile(identity, *, root_only=False, consumer_class="agent_role"):
    return dict(
        profile_id=identity,
        resolution="exact-reviewed-release-definitions",
        root_only=root_only,
        consumer_class=consumer_class,
    )


def capability_metadata():
    return {
        "owner": "synthetic-team",
        "source_commit": None,
        "license": "Apache-2.0",
        "provenance_ref": "synthetic-provenance",
        "compatibility_evidence_ids": ["synthetic-compatibility"],
        "evaluation_evidence_ids": ["synthetic-evaluation"],
        "revocation_key": "synthetic-capability",
    }


def typed_tool(identity, *, name="read", kind="runtime", server_id=None):
    """Schema-shaped declarations only; routes and artifact bytes are not qualified."""
    return {
        "tool_id": identity,
        "version": "1.0.0",
        "metadata": capability_metadata(),
        "kind": kind,
        "server_id": server_id,
        "name": name,
        "input_schema_artifact_id": "unqualified-input-schema",
        "input_schema_digest": "a" * 64,
        "output_schema_artifact_id": "unqualified-output-schema",
        "output_schema_digest": "b" * 64,
        "model_metadata_artifact_id": "unqualified-model-metadata",
        "model_metadata_digest": "c" * 64,
        "effect_class": "passive_read",
        "authorization_policy_id": "unqualified-policy",
        "execution_route_id": "unqualified-runtime-route",
        "action_template_id": None,
        "limits": {"deadline_seconds": 10, "max_output_bytes": 4096, "max_concurrency": 2},
    }


def typed_profile(identity, tool_ids):
    return {
        "profile_id": identity,
        "version": "1.0.0",
        "metadata": capability_metadata(),
        "tool_ids": list(tool_ids),
    }


def typed_inventory(profile_ids):
    """Explicit fixture enrichment, before resealing; never a production fallback."""
    tools, profiles = [], []
    for index, identity in enumerate(dict.fromkeys(profile_ids)):
        tool_id = "fixture-tool-" + str(index)
        tools.append(typed_tool(tool_id, name="fixture_tool_" + str(index)))
        profiles.append(typed_profile(identity, (tool_id,)))
    return {"tools": tools, "tool_profiles": profiles}


def add_tool_artifact_declarations(manifest):
    """Schema-shaped release declarations, deliberately without payload qualification."""
    for identity, kind, digest, version in (
        ("unqualified-input-schema", "schema", "a" * 64, "0.0.181"),
        ("unqualified-output-schema", "schema", "b" * 64, "0.0.182"),
        ("unqualified-model-metadata", "policy", "c" * 64, "0.0.183"),
    ):
        assert not any(row["artifact_id"] == identity for row in manifest["artifacts"])
        row = copy.deepcopy(next(row for row in manifest["artifacts"] if row["kind"] == kind))
        row.update(artifact_id=identity, digest=digest, version=version)
        for evidence in row["evidence"]:
            evidence["subject_digest"] = digest
        manifest["artifacts"].append(row)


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
    model = copy.deepcopy(payload["spec"]["model_profiles"][0])
    model.update(profile_id="synthetic-model", role_ids=list(requested))
    payload["spec"]["model_profiles"] = [model]
    registry["roles"] = []
    for identity, selected in [*requested.items(), *((identity, ()) for identity in core_ids)]:
        row = role_binding(identity, "a" * 64)
        row["tool_profile_ids"] = list(selected)
        registry["roles"].append(row)
    registry.update(
        typed_inventory(identity for selected in requested.values() for identity in selected)
    )
    reseal(payload, registry, manifest["artifacts"][-1])
    add_tool_artifact_declarations(manifest)
    raw = canonical_json(registry)
    references = ConfigurationReferences(
        profile_sha256=sha(canonical_json(payload)),
        manifest_sha256=sha(canonical_json(manifest)),
        schema_sha256="a" * 64,
        registry_sha256=sha(raw),
        registry_content_sha256=registry["digest"],
        registry_artifact_id="registry-v2",
        # Constructed private observations only; native tests authenticate their mapping.
        model_references=(("synthetic-model", "synthetic-wire"),),
        model_service_references=(("synthetic-model", model["binding_id"]),),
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
                "workspace": "isolated-write",
            },
            {"role_id": "role-b", "tool_profiles": ["other", "read"], "workspace": "read-only"},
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
        profile_bytes=canonical_json(payload),
        manifest=VerifiedManifest(
            canonical_json(manifest),
            sha(canonical_json(manifest)),
            "release",
            "signer",
            *(["a" * 64] * 5),
        ),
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
    monkeypatch.setattr(
        dependency_owner, "strict_json", lambda *_: pytest.fail("unjoined registry parsed")
    )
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
    original = dependency_owner.strict_json

    def parse(raw, **kwargs):
        result = original(raw, **kwargs)
        if "tool_profiles" in result:
            arguments["cancel_event"].set()
        return result

    monkeypatch.setattr(dependency_owner, "strict_json", parse)
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        owner._check_support_role_bindings(**arguments)


def install_typed_inventory(arguments, *, tools, profiles):
    """Construct a consistent private snapshot; this helper authenticates nothing."""
    registry = strict_json(arguments["raw_registry"])
    registry.update(tools=tools, tool_profiles=profiles)
    replace_registry(arguments, registry)


def test_typed_edges_remain_per_profile_and_role_with_only_role_local_unions():
    arguments = candidate({"role-a": ("root", "read"), "role-b": ("read", "other")})
    tools = [typed_tool(identity, name=identity) for identity in ("a", "b", "c")]
    profiles = [
        typed_profile("root", ("b",)),
        typed_profile("read", ("b", "a")),
        typed_profile("other", ("c", "b")),
        typed_profile("unused", ("missing",)),
    ]
    install_typed_inventory(arguments, tools=tools, profiles=profiles)
    before = copy.deepcopy(
        {key: value for key, value in arguments.items() if key != "cancel_event"}
    )
    result = owner._check_support_role_bindings(**arguments)
    expected = {
        "role-a": ((("read", ("a", "b")), ("root", ("b",))), ("a", "b")),
        "role-b": ((("other", ("b", "c")), ("read", ("a", "b"))), ("a", "b", "c")),
    }
    for binding in result.bindings:
        edges, union = expected[binding.role_id]
        assert (
            tuple((row.profile_id, row.tool_ids) for row in binding.resolved_tool_profiles) == edges
        )
        assert binding.resolved_tool_ids == union
        for value in (binding, *binding.resolved_tool_profiles):
            assert value.qualified_for_runtime is False and not hasattr(value, "__dict__")
            assert "role-a" not in repr(value)
            with pytest.raises(dataclasses.FrozenInstanceError):
                value.qualified_for_runtime = True
            # Supported CPython3.12/3.13 use different init=False refusal classes.
            with pytest.raises((TypeError, ValueError), match="init=False"):
                dataclasses.replace(value, qualified_for_runtime=True)
    assert result.bindings[0].root_only_tool_profile_ids == ("root",)
    assert result.bindings[1].root_only_tool_profile_ids == ()
    assert before == {key: value for key, value in arguments.items() if key != "cancel_event"}


def test_resolved_fields_are_required_without_legacy_constructor_defaults():
    with pytest.raises(TypeError, match="resolved_tool_profiles"):
        owner._SupportRoleBinding("role", (), (), ())
    with pytest.raises(TypeError, match="qualified_for_runtime"):
        dependency_owner._ToolProfileBinding("read", ("tool",), qualified_for_runtime=True)


@pytest.mark.parametrize("core", [(), ("managed-agent",)], ids=["empty", "core"])
def test_core_only_skips_typed_inventory_and_the_shared_predicate(core, monkeypatch):
    arguments = candidate({}, core)
    registry = strict_json(arguments["raw_registry"])
    registry.update(tool_profiles=None, tools="unchecked")
    replace_registry(arguments, registry)
    monkeypatch.setattr(
        dependency_owner, "_tool_definition_identities", lambda _: pytest.fail("core indexed tools")
    )
    result = owner._check_support_role_bindings(**arguments)
    assert result.bindings == () and result.unchecked_core_role_ids == core


def test_empty_selected_subset_indexes_global_identities_but_does_not_resolve_unused_edges():
    arguments = candidate({"role-a": ()})
    install_typed_inventory(arguments, tools=[], profiles=[typed_profile("unused", ("missing",))])
    result = owner._check_support_role_bindings(**arguments)
    assert result.bindings[0].resolved_tool_profiles == result.bindings[0].resolved_tool_ids == ()
    registry = strict_json(arguments["raw_registry"])
    duplicate = copy.deepcopy(registry["tool_profiles"][0])
    duplicate["version"] = "different"
    registry["tool_profiles"].append(duplicate)
    replace_registry(arguments, registry)
    with pytest.raises(ValueError, match=PREFIX):
        owner._check_support_role_bindings(**arguments)


@pytest.mark.parametrize(
    "case",
    [
        "missing-profile",
        "duplicate-selected-profile",
        "duplicate-unselected-profile",
        "missing-tool",
        "duplicate-tool",
        "same-null-name",
        "same-mcp-name",
    ],
)
def test_typed_resolution_rejects_ambiguity_and_missing_selected_edges(case):
    arguments = candidate({"role-a": ("read",)})
    tools = [typed_tool("first", name="first")]
    profiles = [typed_profile("read", ("first",))]
    if case == "missing-profile":
        profiles = []
    elif case in ("duplicate-selected-profile", "duplicate-unselected-profile"):
        identity = "read" if case == "duplicate-selected-profile" else "unused"
        first = typed_profile(identity, ("first",))
        duplicate = copy.deepcopy(first)
        duplicate["version"] = "2"
        profiles = [first, duplicate] if identity == "read" else profiles + [first, duplicate]
    elif case == "missing-tool":
        profiles[0]["tool_ids"] = ["missing"]
    elif case == "duplicate-tool":
        duplicate = copy.deepcopy(tools[0])
        duplicate.update(name="distinct", version="2")
        tools.append(duplicate)
    elif case == "same-null-name":
        tools.append(typed_tool("second", name="first", kind="domain"))
    else:
        tools = [
            typed_tool(identity, name="read", kind="mcp", server_id="server")
            for identity in ("first", "second")
        ]
    install_typed_inventory(arguments, tools=tools, profiles=profiles)
    with pytest.raises(ValueError, match=PREFIX):
        owner._check_support_role_bindings(**arguments)


def test_distinct_mcp_namespaces_can_share_a_local_name_without_server_availability_claim():
    arguments = candidate({"role-a": ("read",)})
    tools = [
        typed_tool(identity, name="read", kind="mcp", server_id=server)
        for identity, server in (("a", "server-a"), ("b", "server-b"))
    ]
    install_typed_inventory(arguments, tools=tools, profiles=[typed_profile("read", ("b", "a"))])
    binding = owner._check_support_role_bindings(**arguments).bindings[0]
    assert binding.resolved_tool_ids == ("a", "b") and binding.qualified_for_runtime is False


@pytest.mark.parametrize(
    "field,value",
    [
        ("tool_id", ""),
        ("tool_id", None),
        ("tool_id", "nul\x00id"),
        ("tool_id", "x" * 513),
        ("tool_id", "\ud800"),
        ("kind", "other"),
        ("kind", 1),
        ("server_id", "not-null"),
        ("name", ""),
        ("name", None),
        ("name", "*"),
        ("name", "read?"),
        ("name", "read name"),
        ("name", "é"),
        ("name", "x" * 129),
    ],
    ids=[
        "empty-id",
        "null-id",
        "nul-id",
        "513-id",
        "surrogate-id",
        "unknown-kind",
        "numeric-kind",
        "runtime-server",
        "empty-name",
        "null-name",
        "wildcard",
        "question",
        "space",
        "unicode",
        "129-name",
    ],
)
def test_consumed_tool_fields_are_checked_before_shared_predicate(field, value, monkeypatch):
    arguments = candidate({"role-a": ("read",)})
    tool = typed_tool("first")
    tool[field] = value
    install_typed_inventory(arguments, tools=[tool], profiles=[typed_profile("read", ("first",))])
    monkeypatch.setattr(
        dependency_owner,
        "_tool_definition_identities",
        lambda _: pytest.fail("malformed tool reached shared predicate"),
    )
    with pytest.raises(ValueError, match=PREFIX):
        owner._check_support_role_bindings(**arguments)


@pytest.mark.parametrize(
    "server",
    [None, "", 1, "nul\x00server", "x" * 513, "\ud800"],
    ids=["null", "empty", "number", "nul", "513", "surrogate"],
)
def test_mcp_server_identity_is_required_before_shared_predicate(server, monkeypatch):
    arguments = candidate({"role-a": ("read",)})
    tool = typed_tool("first", kind="mcp", server_id=server)
    install_typed_inventory(arguments, tools=[tool], profiles=[typed_profile("read", ("first",))])
    monkeypatch.setattr(
        dependency_owner,
        "_tool_definition_identities",
        lambda _: pytest.fail("bad server reached predicate"),
    )
    with pytest.raises(ValueError, match=PREFIX):
        owner._check_support_role_bindings(**arguments)


@pytest.mark.parametrize("length", [1, 512])
def test_tool_and_server_identity_limits_preserve_unicode_without_normalization(length):
    arguments = candidate({"role-a": ("read",)})
    identity = "é" * length
    tool = typed_tool(identity, name="a" * 128, kind="mcp", server_id=identity)
    install_typed_inventory(arguments, tools=[tool], profiles=[typed_profile("read", (identity,))])
    assert owner._check_support_role_bindings(**arguments).bindings[0].resolved_tool_ids == (
        identity,
    )
    registry = strict_json(arguments["raw_registry"])
    registry["tool_profiles"][0]["tool_ids"] = ["e\u0301" * length]
    replace_registry(arguments, registry)
    with pytest.raises(ValueError, match=PREFIX):
        owner._check_support_role_bindings(**arguments)


@pytest.mark.parametrize(
    "case",
    [
        "profiles-object",
        "profiles-null",
        "profile-row",
        "profile-missing-id",
        "profile-id-nul",
        "tools-object",
        "tools-null",
        "tool-row",
        "tool-missing-name",
        "selected-tool-list-object",
        "selected-tool-list-null",
        "duplicate-edge",
        "edge-nul",
    ],
)
def test_typed_shapes_and_selected_edges_are_closed(case):
    arguments = candidate({"role-a": ("read",)})
    registry = strict_json(arguments["raw_registry"])
    if case == "profiles-object":
        registry["tool_profiles"] = {}
    elif case == "profiles-null":
        registry["tool_profiles"] = None
    elif case == "profile-row":
        registry["tool_profiles"].append([])
    elif case == "profile-missing-id":
        del registry["tool_profiles"][0]["profile_id"]
    elif case == "profile-id-nul":
        registry["tool_profiles"][0]["profile_id"] = "bad\x00id"
    elif case == "tools-object":
        registry["tools"] = {}
    elif case == "tools-null":
        registry["tools"] = None
    elif case == "tool-row":
        registry["tools"].append([])
    elif case == "tool-missing-name":
        del registry["tools"][0]["name"]
    else:
        registry["tool_profiles"][0]["tool_ids"] = {
            "selected-tool-list-object": {},
            "selected-tool-list-null": None,
            "duplicate-edge": ["fixture-tool-0", "fixture-tool-0"],
            "edge-nul": ["bad\x00id"],
        }[case]
    replace_registry(arguments, registry)
    with pytest.raises(ValueError, match=PREFIX):
        owner._check_support_role_bindings(**arguments)


@pytest.mark.parametrize("field", ["tools", "tool_profiles"])
@pytest.mark.parametrize("count,valid", [(0, True), (500, True), (501, False)])
def test_real_global_typed_inventory_bounds_even_for_empty_selected_subset(field, count, valid):
    arguments = candidate({"role-a": ()})
    registry = strict_json(arguments["raw_registry"])
    registry[field] = (
        [typed_tool("tool-" + str(i), name="tool_" + str(i)) for i in range(count)]
        if field == "tools"
        else [typed_profile("unused-" + str(i), ("unresolved",)) for i in range(count)]
    )
    replace_registry(arguments, registry)
    assert len(arguments["raw_registry"]) <= LIMIT
    if valid:
        assert owner._check_support_role_bindings(**arguments).bindings[0].resolved_tool_ids == ()
    else:
        with pytest.raises(ValueError, match=PREFIX):
            owner._check_support_role_bindings(**arguments)


@pytest.mark.parametrize("count,valid", [(0, False), (1, True), (100, True), (101, False)])
def test_selected_profile_edges_use_exact_real_100_bound(count, valid):
    arguments = candidate({"role-a": ("read",)})
    identities = tuple("tool-" + str(i) for i in range(count))
    install_typed_inventory(
        arguments,
        tools=[
            typed_tool(identity, name="name_" + str(i)) for i, identity in enumerate(identities)
        ],
        profiles=[typed_profile("read", identities)],
    )
    if valid:
        binding = owner._check_support_role_bindings(**arguments).bindings[0]
        assert binding.resolved_tool_ids == tuple(sorted(identities))
        assert binding.resolved_tool_profiles[0].tool_ids == tuple(sorted(identities))
    else:
        with pytest.raises(ValueError, match=PREFIX):
            owner._check_support_role_bindings(**arguments)


def test_all_old_role_checks_finish_before_new_typed_indexing(monkeypatch):
    arguments = candidate({"role-a": ("read",), "role-b": ("unknown",)})
    monkeypatch.setattr(
        dependency_owner,
        "_tool_definition_identities",
        lambda _: pytest.fail("typed checks preceded later role failure"),
    )
    with pytest.raises(ValueError, match="^configuration_support_role_bindings_subset$"):
        owner._check_support_role_bindings(**arguments)


@pytest.mark.parametrize("phase", ["identity-index", "after-shared", "edge-resolution"])
def test_cancellation_during_typed_work_preserves_the_cancellation_exception(monkeypatch, phase):
    arguments = candidate({"role-a": ("read",)})
    event = arguments["cancel_event"]
    original_shared, original_identity = (
        dependency_owner._tool_definition_identities,
        owner._checks.identity,
    )
    called, triggered = [], []

    def shared(definitions):
        result = original_shared(definitions)
        called.append(definitions)
        if phase == "after-shared":
            event.set()
        return result

    def identity(value):
        result = original_identity(value)
        if value == "fixture-tool-0" and (
            (phase == "identity-index" and not called) or (phase == "edge-resolution" and called)
        ):
            triggered.append(value)
            event.set()
        return result

    monkeypatch.setattr(dependency_owner, "_tool_definition_identities", shared)
    monkeypatch.setattr(owner._checks, "identity", identity)
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        owner._check_support_role_bindings(**arguments)
    assert len(called) == (0 if phase == "identity-index" else 1)
    assert phase == "after-shared" or triggered


def test_shared_identity_predicate_runs_once_and_parser_failures_do_not_leak_values(monkeypatch):
    arguments = candidate()
    original = dependency_owner._tool_definition_identities
    calls = []

    def shared(definitions):
        calls.append(definitions)
        return original(definitions)

    monkeypatch.setattr(dependency_owner, "_tool_definition_identities", shared)
    owner._check_support_role_bindings(**arguments)
    assert len(calls) == 1

    def failing(definitions):
        raise ValueError("synthetic-untrusted-tool-marker")

    monkeypatch.setattr(dependency_owner, "_tool_definition_identities", failing)
    with pytest.raises(ValueError, match=PREFIX) as caught:
        owner._check_support_role_bindings(**arguments)
    assert "synthetic-untrusted-tool-marker" not in "".join(
        traceback.format_exception(caught.value)
    )


def test_shared_identity_failure_cannot_hide_concurrent_cancellation(monkeypatch):
    arguments = candidate({"role-a": ("read",)})
    first = typed_tool("duplicate", name="first")
    second = typed_tool("duplicate", name="second")
    install_typed_inventory(
        arguments, tools=[first, second], profiles=[typed_profile("read", ("duplicate",))]
    )
    original = dependency_owner._tool_definition_identities
    observed = []

    def cancel_when_shared_fails(definitions):
        try:
            return original(definitions)
        except ValueError:
            observed.append(True)
            arguments["cancel_event"].set()
            raise

    monkeypatch.setattr(dependency_owner, "_tool_definition_identities", cancel_when_shared_fails)
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        owner._check_support_role_bindings(**arguments)
    assert observed == [True]


def set_workspaces(arguments, selected, ceilings):
    """Private fixture data only; retain exact registry and catalog snapshot joins."""
    registry = strict_json(arguments["raw_registry"])
    for row in registry["roles"]:
        if row["role_id"] in selected:
            row["workspace"] = selected[row["role_id"]]
    replace_registry(arguments, registry)
    support = catalog_content(arguments, "support-agent-skills/catalog.json")
    for row in support["roles"]:
        if row["role_id"] in ceilings:
            row["workspace"] = ceilings[row["role_id"]]
    replace_catalog(arguments, "support-agent-skills/catalog.json", support)


@pytest.mark.parametrize("profiles", [(), ("read",)], ids=["empty-tools", "selected-tools"])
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
def test_workspace_truth_table_runs_after_typed_checks_even_for_empty_subset(
    monkeypatch, profiles, ceiling, selected, accepted
):
    arguments = candidate({"role-a": profiles})
    set_workspaces(arguments, {"role-a": selected}, {"role-a": ceiling})
    original_tools, original_profile = owner._checks.typed_tools, owner._checks.resolve_profile
    tools, edges = [], []

    def inspect_tools(value, cancel_event):
        result = original_tools(value, cancel_event)
        tools.append(result)
        return result

    def inspect_profile(profile_id, profiles, tools, cancel_event):
        result = original_profile(profile_id, profiles, tools, cancel_event)
        edges.append(result)
        return result

    monkeypatch.setattr(owner._checks, "typed_tools", inspect_tools)
    monkeypatch.setattr(owner._checks, "resolve_profile", inspect_profile)
    if accepted:
        binding = owner._check_support_role_bindings(**arguments).bindings[0]
        assert binding.selected_workspace == selected
        assert binding.declared_workspace_ceiling == ceiling
        assert binding.selected_tool_profile_ids == profiles
        assert binding.qualified_for_runtime is False
    else:
        with pytest.raises(
            ValueError, match="^configuration_support_role_bindings_workspace_expansion$"
        ):
            owner._check_support_role_bindings(**arguments)
    assert len(tools) == 1
    assert tuple(row.profile_id for row in edges) == profiles


@pytest.mark.parametrize(
    "expanded_role",
    [None, "role-a", "role-b"],
    ids=["valid-mixed", "first-expanded", "second-expanded"],
)
def test_workspace_ceilings_are_role_local_and_cannot_be_borrowed(expanded_role):
    arguments = candidate({"role-b": ("other",), "role-a": ("read",)})
    ceilings = {"role-a": "isolated-write", "role-b": "read-only"}
    selected = {"role-a": "isolated-write", "role-b": "read-only"}
    if expanded_role:
        other = "role-b" if expanded_role == "role-a" else "role-a"
        ceilings.update({expanded_role: "read-only", other: "isolated-write"})
        selected.update({expanded_role: "isolated-write", other: "isolated-write"})
    set_workspaces(arguments, selected, ceilings)
    if expanded_role:
        with pytest.raises(
            ValueError, match="^configuration_support_role_bindings_workspace_expansion$"
        ):
            owner._check_support_role_bindings(**arguments)
    else:
        result = owner._check_support_role_bindings(**arguments)
        assert tuple(
            (row.role_id, row.selected_workspace, row.declared_workspace_ceiling)
            for row in result.bindings
        ) == (("role-a", "isolated-write", "isolated-write"), ("role-b", "read-only", "read-only"))


@pytest.mark.parametrize("side", ["selected", "ceiling"])
@pytest.mark.parametrize(
    "value",
    [
        None,
        False,
        0,
        [],
        {},
        "",
        "readonly",
        "READ-ONLY",
        "read-only ",
        " isolated-write",
        "read-only\n",
        "write",
    ],
    ids=[
        "null",
        "bool",
        "integer",
        "list",
        "object",
        "empty",
        "alias",
        "case",
        "trailing-space",
        "leading-space",
        "newline",
        "unknown",
    ],
)
def test_workspace_values_reject_without_coercion_or_normalization(side, value):
    arguments = candidate({"role-a": ()})
    set_workspaces(
        arguments,
        {"role-a": value if side == "selected" else "read-only"},
        {"role-a": value if side == "ceiling" else "isolated-write"},
    )
    with pytest.raises(ValueError, match="^configuration_support_role_bindings_workspace$"):
        owner._check_support_role_bindings(**arguments)


@pytest.mark.parametrize("side", ["selected", "ceiling"])
def test_missing_selected_workspace_has_no_implicit_default(side):
    arguments = candidate({"role-a": ()})
    if side == "selected":
        registry = strict_json(arguments["raw_registry"])
        del next(row for row in registry["roles"] if row["role_id"] == "role-a")["workspace"]
        replace_registry(arguments, registry)
    else:
        support = catalog_content(arguments, "support-agent-skills/catalog.json")
        del support["roles"][0]["workspace"]
        replace_catalog(arguments, "support-agent-skills/catalog.json", support)
    with pytest.raises(ValueError, match="^configuration_support_role_bindings_workspace$"):
        owner._check_support_role_bindings(**arguments)


class HostileWorkspace(str):
    def __str__(self):
        raise AssertionError("workspace converted to string")

    def __eq__(self, other):
        raise AssertionError("nonconcrete workspace compared")

    def __hash__(self):
        raise AssertionError("nonconcrete workspace hashed")


@pytest.mark.parametrize("side", ["selected", "ceiling"])
@pytest.mark.parametrize(
    "value", [HostileWorkspace("read-only"), b"read-only"], ids=["hostile-subclass", "bytes"]
)
def test_nonconcrete_workspace_from_constructed_parser_seam_never_runs_conversion_hooks(
    monkeypatch, side, value
):
    """Parser substitution is defensive evidence only, never authenticated JSON."""
    arguments = candidate({"role-a": ()})
    raw = (
        arguments["raw_registry"]
        if side == "selected"
        else next(
            row.source_bytes
            for row in arguments["catalog_sources"].sources
            if row.source_path == "support-agent-skills/catalog.json"
        )
    )
    original = dependency_owner.strict_json

    def parse(data):
        result = original(data)
        if data == raw:
            next(row for row in result["roles"] if row["role_id"] == "role-a")["workspace"] = value
        return result

    monkeypatch.setattr(dependency_owner, "strict_json", parse)
    with pytest.raises(ValueError, match="^configuration_support_role_bindings_workspace$"):
        owner._check_support_role_bindings(**arguments)


@pytest.mark.parametrize("core", [(), ("managed-agent",)], ids=["empty", "core"])
def test_empty_core_selections_do_not_read_workspace_or_support_fields(monkeypatch, core):
    arguments = candidate({}, core)
    registry = strict_json(arguments["raw_registry"])
    for row in registry["roles"]:
        row["workspace"] = {"not": "a support declaration"}
    replace_registry(arguments, registry)
    monkeypatch.setattr(
        owner._checks, "workspace", lambda _: pytest.fail("core workspace inspected")
    )
    result = owner._check_support_role_bindings(**arguments)
    assert result.bindings == () and result.unchecked_core_role_ids == core


def test_mixed_core_and_unselected_support_workspace_fields_remain_unchecked():
    arguments = candidate({"role-a": ("read",)})
    registry = strict_json(arguments["raw_registry"])
    next(row for row in registry["roles"] if row["role_id"] == "managed-agent")["workspace"] = None
    replace_registry(arguments, registry)
    support = catalog_content(arguments, "support-agent-skills/catalog.json")
    next(row for row in support["roles"] if row["role_id"] == "unused")["workspace"] = ["invalid"]
    replace_catalog(arguments, "support-agent-skills/catalog.json", support)
    result = owner._check_support_role_bindings(**arguments)
    assert result.unchecked_core_role_ids == ("managed-agent",)
    assert tuple(row.role_id for row in result.bindings) == ("role-a",)
    assert result.bindings[0].selected_workspace == "read-only"


@pytest.mark.parametrize(
    "case,reason",
    [
        ("partition", "selection"),
        ("logical-ceiling", "ceiling"),
        ("missing-profile-later-role", "unknown_typed_profile"),
        ("missing-tool-later-role", "unknown_tool"),
        ("duplicate-tool-name", "tool_identity"),
    ],
)
def test_all_predecessor_checks_win_over_workspace_failure(monkeypatch, case, reason):
    arguments = candidate({"role-a": ("read",), "role-b": ("other",)})
    set_workspaces(arguments, {"role-a": "isolated-write"}, {"role-a": "read-only"})
    if case == "partition":
        arguments["instruction_sources"] = dataclasses.replace(
            arguments["instruction_sources"], selected_support_role_ids=()
        )
    elif case == "logical-ceiling":
        support = catalog_content(arguments, "support-agent-skills/catalog.json")
        support["roles"][0]["tool_profiles"].append("unresolved")
        replace_catalog(arguments, "support-agent-skills/catalog.json", support)
    else:
        registry = strict_json(arguments["raw_registry"])
        if case == "missing-profile-later-role":
            registry["tool_profiles"] = [
                row for row in registry["tool_profiles"] if row["profile_id"] != "other"
            ]
        elif case == "missing-tool-later-role":
            next(row for row in registry["tool_profiles"] if row["profile_id"] == "other")[
                "tool_ids"
            ] = ["missing"]
        else:
            registry["tools"][1]["name"] = registry["tools"][0]["name"]
        replace_registry(arguments, registry)
    monkeypatch.setattr(
        owner._checks,
        "workspace",
        lambda _: pytest.fail("workspace ran before preceding rejection"),
    )
    with pytest.raises(ValueError, match="^configuration_support_role_bindings_" + reason + "$"):
        owner._check_support_role_bindings(**arguments)


def test_workspace_observations_are_required_immutable_and_suppressed():
    arguments = candidate({"role-a": ()})
    binding = owner._check_support_role_bindings(**arguments).bindings[0]
    assert (
        binding.selected_workspace == "read-only"
        and binding.declared_workspace_ceiling == "isolated-write"
    )
    assert "read-only" not in repr(binding) and "isolated-write" not in repr(binding)
    for field in ("selected_workspace", "declared_workspace_ceiling"):
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(binding, field, "isolated-write")
    with pytest.raises(TypeError, match="selected_workspace"):
        owner._SupportRoleBinding("role", (), (), (), (), ())
    with pytest.raises(TypeError, match="declared_workspace_ceiling"):
        owner._SupportRoleBinding("role", (), (), (), (), (), "read-only")
    assert binding.qualified_for_runtime is False and not hasattr(binding, "__dict__")


def test_cancellation_inside_workspace_pass_prevents_publication(monkeypatch):
    arguments = candidate({"role-a": ("read",), "role-b": ("other",)})
    original = owner._checks.workspace
    checked = []

    def cancel(value):
        result = original(value)
        checked.append(result)
        arguments["cancel_event"].set()
        return result

    monkeypatch.setattr(owner._checks, "workspace", cancel)
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        owner._check_support_role_bindings(**arguments)
    assert checked


def replace_retained_manifest(arguments, value):
    """Align constructed record hashes, without signing or authenticating anything."""
    raw = value if type(value) is bytes else encoded(value)
    arguments["manifest"] = dataclasses.replace(
        arguments["manifest"], manifest_bytes=raw, manifest_sha256=sha(raw)
    )
    arguments["references"] = dataclasses.replace(arguments["references"], manifest_sha256=sha(raw))


@pytest.mark.parametrize("kind", ["mcp", "domain", "runtime"])
def test_selected_tool_artifact_declarations_preserve_field_edges_and_shared_consumers(kind):
    arguments = candidate({"role-a": ("root", "read"), "role-b": ("read", "other")})
    tool = typed_tool("shared", kind=kind, server_id="server" if kind == "mcp" else None)
    install_typed_inventory(
        arguments,
        tools=[tool],
        profiles=[typed_profile(identity, ("shared",)) for identity in ("read", "root", "other")],
    )
    before = copy.deepcopy(
        {key: value for key, value in arguments.items() if key != "cancel_event"}
    )
    result = owner._check_support_role_bindings(**arguments)
    refs = result.tool_artifact_references
    assert tuple(
        (row.tool_id, row.field, row.artifact_id, row.digest, row.kind, row.digest_kind)
        for row in refs
    ) == (
        ("shared", "input_schema", "unqualified-input-schema", "a" * 64, "schema", "blob"),
        ("shared", "model_metadata", "unqualified-model-metadata", "c" * 64, "policy", "blob"),
        ("shared", "output_schema", "unqualified-output-schema", "b" * 64, "schema", "blob"),
    )
    assert all(binding.resolved_tool_ids == ("shared",) for binding in result.bindings)
    for row in refs:
        assert row.qualified_for_runtime is False and not hasattr(row, "__dict__")
        assert "unqualified-" not in repr(row) and "shared" not in repr(row)
        with pytest.raises(dataclasses.FrozenInstanceError):
            row.artifact_id = "different"
        # Supported CPython3.12/3.13 differ in the init=False refusal class.
        with pytest.raises((TypeError, ValueError), match="init=False"):
            dataclasses.replace(row, qualified_for_runtime=True)
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.tool_artifact_references = ()
    with pytest.raises(TypeError, match="tool_artifact_references"):
        owner._SupportRoleBindings((), (), "a" * 64)
    assert before == {key: value for key, value in arguments.items() if key != "cancel_event"}


def test_distinct_fields_and_tools_sharing_one_artifact_keep_all_six_observations():
    arguments = candidate({"role-a": ("read",)})
    tools = [typed_tool(identity, name=identity) for identity in ("a", "b")]
    for tool in tools:
        for field in ("input_schema", "output_schema", "model_metadata"):
            tool[field + "_artifact_id"] = "shared-schema"
            tool[field + "_digest"] = "a" * 64
    install_typed_inventory(arguments, tools=tools, profiles=[typed_profile("read", ("b", "a"))])
    replace_retained_manifest(
        arguments,
        {
            "artifacts": [
                {
                    "artifact_id": "shared-schema",
                    "digest": "a" * 64,
                    "kind": "schema",
                    "digest_kind": "blob",
                }
            ]
        },
    )
    refs = owner._check_support_role_bindings(**arguments).tool_artifact_references
    assert tuple((row.tool_id, row.field) for row in refs) == tuple(
        (identity, field)
        for identity in ("a", "b")
        for field in ("input_schema", "model_metadata", "output_schema")
    )
    assert all(row.artifact_id == "shared-schema" for row in refs)


@pytest.mark.parametrize(
    "kind,digest_kind",
    [("policy", "blob"), ("image", "oci_manifest"), ("schema", "blob"), ("tool", "blob")],
)
def test_metadata_retains_declared_kind_without_a_blob_only_or_content_format_policy(
    kind, digest_kind
):
    arguments = candidate({"role-a": ("read",)})
    manifest = strict_json(arguments["manifest"].manifest_bytes)
    row = next(
        row for row in manifest["artifacts"] if row["artifact_id"] == "unqualified-model-metadata"
    )
    row.update(kind=kind, digest_kind=digest_kind)
    replace_retained_manifest(arguments, manifest)
    refs = owner._check_support_role_bindings(**arguments).tool_artifact_references
    metadata = next(row for row in refs if row.field == "model_metadata")
    assert (metadata.kind, metadata.digest_kind) == (kind, digest_kind)


@pytest.mark.parametrize("field", ["input_schema", "output_schema", "model_metadata"])
@pytest.mark.parametrize(
    "case", ["missing-id", "lookalike-id", "different-declared-digest", "different-manifest-digest"]
)
def test_selected_artifacts_resolve_by_exact_id_and_digest(field, case):
    arguments = candidate({"role-a": ("read",)})
    registry, manifest = (
        strict_json(arguments["raw_registry"]),
        strict_json(arguments["manifest"].manifest_bytes),
    )
    tool = registry["tools"][0]
    row = next(
        row for row in manifest["artifacts"] if row["artifact_id"] == tool[field + "_artifact_id"]
    )
    if case == "missing-id":
        tool[field + "_artifact_id"] = "missing"
    elif case == "lookalike-id":
        row["artifact_id"] = "same-digest-catalog-name-version-different-id"
    elif case == "different-declared-digest":
        tool[field + "_digest"] = "f" * 64
    else:
        row["digest"] = "f" * 64
    replace_registry(arguments, registry)
    replace_retained_manifest(arguments, manifest)
    with pytest.raises(ValueError, match=PREFIX):
        owner._check_support_role_bindings(**arguments)


@pytest.mark.parametrize("field", ["input_schema", "output_schema"])
@pytest.mark.parametrize("case", ["kind", "digest-kind"])
def test_schema_references_require_schema_blob_declarations(field, case):
    arguments = candidate({"role-a": ("read",)})
    registry, manifest = (
        strict_json(arguments["raw_registry"]),
        strict_json(arguments["manifest"].manifest_bytes),
    )
    identity = registry["tools"][0][field + "_artifact_id"]
    row = next(row for row in manifest["artifacts"] if row["artifact_id"] == identity)
    row["kind" if case == "kind" else "digest_kind"] = (
        "policy" if case == "kind" else "oci_manifest"
    )
    replace_retained_manifest(arguments, manifest)
    with pytest.raises(ValueError, match=PREFIX):
        owner._check_support_role_bindings(**arguments)


def test_constructed_matching_digest_carrier_reference_is_rejected_independently():
    """A forged reference record isolates the predicate, not a native self-hash fixed point."""
    arguments = candidate({"role-a": ("read",)})
    arguments["references"] = dataclasses.replace(
        arguments["references"], registry_artifact_id="unqualified-model-metadata"
    )
    tool = strict_json(arguments["raw_registry"])["tools"][0]
    row = next(
        row
        for row in strict_json(arguments["manifest"].manifest_bytes)["artifacts"]
        if row["artifact_id"] == tool["model_metadata_artifact_id"]
    )
    assert row["digest"] == tool["model_metadata_digest"]
    with pytest.raises(ValueError, match=PREFIX):
        owner._check_support_role_bindings(**arguments)


def test_unselected_tools_and_artifact_fields_receive_no_new_semantic_resolution():
    arguments = candidate({"role-a": ("read",)})
    registry = strict_json(arguments["raw_registry"])
    unused = typed_tool("unused", name="unused")
    unused.update(
        input_schema_artifact_id="missing",
        input_schema_digest="f" * 64,
        model_metadata_artifact_id="registry-v2",
    )
    registry["tools"].append(unused)
    replace_registry(arguments, registry)
    manifest = strict_json(arguments["manifest"].manifest_bytes)
    manifest["artifacts"].append(
        {"artifact_id": "unused-row", "digest": None, "kind": None, "digest_kind": None}
    )
    replace_retained_manifest(arguments, manifest)
    assert {
        row.tool_id
        for row in owner._check_support_role_bindings(**arguments).tool_artifact_references
    } == {"fixture-tool-0"}


@pytest.mark.parametrize("selection", ["empty", "core", "support-empty"])
@pytest.mark.parametrize(
    "manifest", [None, object(), HostileBytes(b"not a record")], ids=["null", "object", "hostile"]
)
def test_no_selected_tools_add_no_manifest_semantics(selection, manifest):
    arguments = (
        candidate({"role-a": ()})
        if selection == "support-empty"
        else candidate({}, ("managed-agent",) if selection == "core" else ())
    )
    arguments["manifest"] = manifest
    arguments["references"] = dataclasses.replace(
        arguments["references"], manifest_sha256="not newly consumed"
    )
    result = owner._check_support_role_bindings(**arguments)
    assert result.tool_artifact_references == ()
    if selection == "support-empty":
        assert result.bindings[0].selected_workspace == "read-only"
        set_workspaces(arguments, {"role-a": "isolated-write"}, {"role-a": "read-only"})
        with pytest.raises(
            ValueError, match="^configuration_support_role_bindings_workspace_expansion$"
        ):
            owner._check_support_role_bindings(**arguments)


@pytest.mark.parametrize(
    "case",
    [
        "record-type",
        "record-hash",
        "reference-hash",
        "bytes-hash",
        "mutable-bytes",
        "hostile-bytes",
        "oversized-bytes",
    ],
)
def test_manifest_identity_and_hashes_are_checked_before_manifest_parsing(monkeypatch, case):
    arguments = candidate({"role-a": ("read",)})
    original = arguments["manifest"]
    if case == "record-type":
        arguments["manifest"] = object()
    elif case == "record-hash":
        arguments["manifest"] = dataclasses.replace(original, manifest_sha256="f" * 64)
    elif case == "reference-hash":
        arguments["references"] = dataclasses.replace(
            arguments["references"], manifest_sha256="f" * 64
        )
    else:
        raw = {
            "bytes-hash": b"different",
            "mutable-bytes": bytearray(original.manifest_bytes),
            "hostile-bytes": HostileBytes(original.manifest_bytes),
            "oversized-bytes": b"x" * (LIMIT + 1),
        }[case]
        arguments["manifest"] = dataclasses.replace(original, manifest_bytes=raw)
    parser = dependency_owner.strict_json
    blocked = [original.manifest_bytes]
    if type(arguments["manifest"]) is VerifiedManifest:
        blocked.append(arguments["manifest"].manifest_bytes)

    def parse(raw):
        if any(raw is value for value in blocked):
            pytest.fail("failed manifest join parsed its content")
        return parser(raw)

    monkeypatch.setattr(dependency_owner, "strict_json", parse)
    with pytest.raises(ValueError, match=PREFIX):
        owner._check_support_role_bindings(**arguments)


@pytest.mark.parametrize(
    "case",
    [
        "object",
        "rows-object",
        "empty",
        "row-type",
        "duplicate-id",
        "empty-id",
        "nul-id",
        "overlong-id",
    ],
)
def test_all_manifest_artifact_identities_are_bounded_and_unique(case):
    arguments = candidate({"role-a": ("read",)})
    manifest = strict_json(arguments["manifest"].manifest_bytes)
    if case == "object":
        manifest = []
    elif case == "rows-object":
        manifest["artifacts"] = {}
    elif case == "empty":
        manifest["artifacts"] = []
    elif case == "row-type":
        manifest["artifacts"].append([])
    elif case == "duplicate-id":
        manifest["artifacts"].append({"artifact_id": manifest["artifacts"][0]["artifact_id"]})
    else:
        manifest["artifacts"].append(
            {"artifact_id": {"empty-id": "", "nul-id": "bad\x00id", "overlong-id": "x" * 513}[case]}
        )
    replace_retained_manifest(arguments, manifest)
    with pytest.raises(ValueError, match=PREFIX):
        owner._check_support_role_bindings(**arguments)


@pytest.mark.parametrize("count,accepted", [(1, True), (200, True), (201, False)])
def test_real_artifact_count_limit_without_monkeypatching_constants(count, accepted):
    arguments = candidate({"role-a": ("read",)})
    registry = strict_json(arguments["raw_registry"])
    for field in ("input_schema", "output_schema", "model_metadata"):
        registry["tools"][0][field + "_artifact_id"] = "one"
        registry["tools"][0][field + "_digest"] = "a" * 64
    replace_registry(arguments, registry)
    rows = [{"artifact_id": "one", "digest": "a" * 64, "kind": "schema", "digest_kind": "blob"}]
    rows.extend({"artifact_id": "unused-" + str(i)} for i in range(count - 1))
    replace_retained_manifest(arguments, {"artifacts": rows})
    if accepted:
        assert len(owner._check_support_role_bindings(**arguments).tool_artifact_references) == 3
    else:
        with pytest.raises(ValueError, match=PREFIX):
            owner._check_support_role_bindings(**arguments)


@pytest.mark.parametrize("extra,accepted", [(0, True), (1, False)], ids=["1mib", "1mib-plus-one"])
def test_retained_manifest_exact_byte_limit_with_consistent_hash_joins(extra, accepted):
    arguments = candidate({"role-a": ("read",)})
    raw = arguments["manifest"].manifest_bytes
    replace_retained_manifest(arguments, raw + b" " * (LIMIT + extra - len(raw)))
    if accepted:
        assert len(owner._check_support_role_bindings(**arguments).tool_artifact_references) == 3
    else:
        with pytest.raises(ValueError, match=PREFIX):
            owner._check_support_role_bindings(**arguments)


@pytest.mark.parametrize(
    "field,value",
    [
        ("kind", "unknown"),
        ("kind", None),
        ("digest_kind", "sha256"),
        ("digest_kind", 1),
        ("digest", "A" * 64),
        ("digest", None),
    ],
    ids=[
        "unknown-kind",
        "null-kind",
        "unknown-digest-kind",
        "numeric-digest-kind",
        "uppercase-digest",
        "null-digest",
    ],
)
def test_selected_metadata_consumed_fields_are_concrete_schema_enums(field, value):
    arguments = candidate({"role-a": ("read",)})
    manifest = strict_json(arguments["manifest"].manifest_bytes)
    row = next(
        row for row in manifest["artifacts"] if row["artifact_id"] == "unqualified-model-metadata"
    )
    row[field] = value
    replace_retained_manifest(arguments, manifest)
    with pytest.raises(ValueError, match=PREFIX):
        owner._check_support_role_bindings(**arguments)


@pytest.mark.parametrize(
    "stage,reason",
    [("logical", "subset"), ("typed", "unknown_tool"), ("workspace", "workspace_expansion")],
)
def test_prior_rejections_take_precedence_over_invalid_manifest(monkeypatch, stage, reason):
    arguments = candidate({"role-a": ("read",)})
    arguments["manifest"] = object()
    if stage == "logical":
        registry = strict_json(arguments["raw_registry"])
        registry["roles"][0]["tool_profile_ids"] = ["other"]
        replace_registry(arguments, registry)
    elif stage == "typed":
        registry = strict_json(arguments["raw_registry"])
        registry["tool_profiles"][0]["tool_ids"] = ["missing"]
        replace_registry(arguments, registry)
    else:
        set_workspaces(arguments, {"role-a": "isolated-write"}, {"role-a": "read-only"})
    monkeypatch.setattr(
        owner._checks,
        "tool_artifacts",
        lambda *args, **kwargs: pytest.fail("artifact work preceded prior failure"),
    )
    with pytest.raises(ValueError, match="^configuration_support_role_bindings_" + reason + "$"):
        owner._check_support_role_bindings(**arguments)


def test_cancellation_during_manifest_indexing_is_preserved(monkeypatch):
    arguments = candidate({"role-a": ("read",)})
    original = owner._checks.identity
    reached = []

    def identity(value):
        result = original(value)
        if value == "unqualified-input-schema":
            reached.append(value)
            arguments["cancel_event"].set()
        return result

    monkeypatch.setattr(owner._checks, "identity", identity)
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        owner._check_support_role_bindings(**arguments)
    assert reached


@pytest.mark.parametrize("field", ["input_schema", "output_schema", "model_metadata"])
@pytest.mark.parametrize("value", [None, "A" * 64, "a" * 63], ids=["null", "uppercase", "short"])
def test_selected_declared_digests_are_concrete_lowercase64hex(field, value):
    arguments = candidate({"role-a": ("read",)})
    registry = strict_json(arguments["raw_registry"])
    registry["tools"][0][field + "_digest"] = value
    replace_registry(arguments, registry)
    with pytest.raises(ValueError, match=PREFIX):
        owner._check_support_role_bindings(**arguments)


@pytest.mark.parametrize("field", ["input_schema", "output_schema", "model_metadata"])
@pytest.mark.parametrize("value", [None, "bad\x00id", "x" * 513], ids=["null", "nul", "513"])
def test_selected_declared_artifact_ids_keep_the_exact_identity_contract(field, value):
    arguments = candidate({"role-a": ("read",)})
    registry = strict_json(arguments["raw_registry"])
    registry["tools"][0][field + "_artifact_id"] = value
    replace_registry(arguments, registry)
    with pytest.raises(ValueError, match=PREFIX):
        owner._check_support_role_bindings(**arguments)


def install_model_observations(arguments, selected, mapping):
    """Constructed observations only; no signature or wire verification occurs here."""
    registry = strict_json(arguments["raw_registry"])
    for row in registry["roles"]:
        if row["role_id"] in selected:
            row["model_profile_id"] = selected[row["role_id"]]
    replace_registry(arguments, registry)
    arguments["references"] = dataclasses.replace(arguments["references"], model_references=mapping)


@pytest.mark.parametrize(
    "models,mapping",
    [
        (("shared", "shared"), (("shared", "wire-a"),)),
        (
            ("model-a", "model-b"),
            (
                ("model-b", "shared-wire"),
                ("unused", "uninspected-wire"),
                ("model-a", "shared-wire"),
            ),
        ),
        (("model-a", "model-b"), (("model-b", "wire-b"), ("model-a", "wire-a"))),
    ],
    ids=["shared-model", "shared-wire-unsorted", "distinct-wires"],
)
@pytest.mark.parametrize("with_tools", [False, True], ids=["empty-tools", "selected-tools"])
def test_model_observations_preserve_sorted_role_consumers_and_exact_mapping(
    models, mapping, with_tools
):
    arguments = candidate(
        {"role-b": ("other",) if with_tools else (), "role-a": ("read",) if with_tools else ()}
    )
    install_model_observations(
        arguments, dict(zip(("role-a", "role-b"), models, strict=True)), mapping
    )
    install_eligible_model_profiles(arguments, dict(zip(("role-a", "role-b"), models, strict=True)))
    before = copy.deepcopy(
        {key: value for key, value in arguments.items() if key != "cancel_event"}
    )
    result = owner._check_support_role_bindings(**arguments)
    expected = tuple(
        (role, model, dict(mapping)[model])
        for role, model in zip(("role-a", "role-b"), models, strict=True)
    )
    assert (
        tuple(
            (row.role_id, row.model_profile_id, row.wire_contract_id)
            for row in result.model_references
        )
        == expected
    )
    assert type(result.model_references) is tuple and len(result.model_references) == 2
    assert arguments["references"].model_references is mapping
    assert before == {key: value for key, value in arguments.items() if key != "cancel_event"}
    for row in result.model_references:
        assert row.qualified_for_runtime is False and not hasattr(row, "__dict__")
        assert (
            row.role_id not in repr(row)
            and row.model_profile_id not in repr(row)
            and row.wire_contract_id not in repr(row)
        )
        for field in ("role_id", "model_profile_id", "wire_contract_id"):
            with pytest.raises(dataclasses.FrozenInstanceError):
                setattr(row, field, "changed")
        with pytest.raises((TypeError, ValueError), match="init=False"):
            dataclasses.replace(row, qualified_for_runtime=True)
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.model_references = ()
    with pytest.raises(TypeError, match="model_references"):
        owner._SupportRoleBindings((), (), "a" * 64, ())
    with pytest.raises(TypeError, match="wire_contract_id"):
        dependency_owner._RoleModelReference("role", "model")
    install_model_observations(
        arguments, {"role-a": "replacement"}, (("replacement", "different"),)
    )
    assert (
        tuple(
            (row.role_id, row.model_profile_id, row.wire_contract_id)
            for row in result.model_references
        )
        == expected
    )


@pytest.mark.parametrize(
    "case", ["empty-map", "different-id-same-wire", "case-different", "wire-id-is-not-profile"]
)
@pytest.mark.parametrize("with_tools", [False, True], ids=["empty-tools", "selected-tools"])
def test_missing_selected_model_is_not_resolved_by_alias_or_wire_identity(case, with_tools):
    arguments = candidate({"role-a": ("read",) if with_tools else ()})
    selected, mapping = "synthetic-model", (("synthetic-model", "synthetic-wire"),)
    if case == "empty-map":
        mapping = ()
    elif case == "different-id-same-wire":
        mapping = (("other-profile", "synthetic-wire"),)
    elif case == "case-different":
        selected = "Synthetic-model"
    else:
        selected = "synthetic-wire"
    install_model_observations(arguments, {"role-a": selected}, mapping)
    with pytest.raises(ValueError, match="^configuration_support_role_bindings_model_reference$"):
        owner._check_support_role_bindings(**arguments)


class HostileModelTuple(tuple):
    def __len__(self):
        raise AssertionError("nonconcrete model tuple length consumed")

    def __iter__(self):
        raise AssertionError("nonconcrete model tuple iterated")


class HostileModelText(str):
    def __len__(self):
        raise AssertionError("nonconcrete identity length consumed")

    def encode(self, *args, **kwargs):
        raise AssertionError("nonconcrete identity encoded")


@pytest.mark.parametrize(
    "mapping",
    [
        None,
        {},
        [],
        HostileModelTuple((("synthetic-model", "wire"),)),
        (["synthetic-model", "wire"],),
        ((),),
        (("synthetic-model",),),
        (("synthetic-model", "wire", "extra"),),
        (HostileModelTuple(("synthetic-model", "wire")),),
        (("synthetic-model", "wire"), ("synthetic-model", "wire")),
        (("synthetic-model", "wire"), ("synthetic-model", "other-wire")),
        (("synthetic-model", "wire"), ("unused", "a"), ("unused", "b")),
    ],
    ids=[
        "null",
        "object",
        "list",
        "tuple-subclass",
        "row-list",
        "row-empty",
        "row-short",
        "row-long",
        "row-subclass",
        "duplicate-same",
        "duplicate-different",
        "duplicate-unused",
    ],
)
def test_complete_model_mapping_shape_and_profile_uniqueness_are_checked(mapping):
    arguments = candidate({"role-a": ()})
    # A malformed complete mapping wins even when the selected role is also missing.
    install_model_observations(arguments, {"role-a": "absent"}, mapping)
    with pytest.raises(
        ValueError, match="^configuration_support_role_bindings_model_references$"
    ) as raised:
        owner._check_support_role_bindings(**arguments)
    assert "synthetic-model" not in str(raised.value)


@pytest.mark.parametrize("position", [0, 1], ids=["profile", "wire"])
@pytest.mark.parametrize(
    "value",
    [None, 7, "", "bad\x00identity", "\ud800", "x" * 513, HostileModelText("private-model")],
    ids=["null", "integer", "empty", "nul", "surrogate", "513", "string-subclass"],
)
def test_mapping_identity_failures_use_mapping_error_even_on_unused_rows(position, value):
    arguments = candidate({"role-a": ()})
    row = ["unused-profile", "unused-wire"]
    row[position] = value
    mapping = (("synthetic-model", "synthetic-wire"), tuple(row))
    install_model_observations(arguments, {}, mapping)
    with pytest.raises(ValueError, match="^configuration_support_role_bindings_model_references$"):
        owner._check_support_role_bindings(**arguments)


@pytest.mark.parametrize("count,accepted", [(30, True), (31, False)])
def test_model_mapping_uses_actual_thirty_row_bound(count, accepted):
    arguments = candidate({"role-a": ()})
    mapping = (("synthetic-model", "synthetic-wire"),) + tuple(
        (f"unused-{i}", "shared-wire") for i in range(count - 1)
    )
    install_model_observations(arguments, {}, mapping)
    assert len(mapping) == count
    if accepted:
        assert len(owner._check_support_role_bindings(**arguments).model_references) == 1
    else:
        with pytest.raises(
            ValueError, match="^configuration_support_role_bindings_model_references$"
        ):
            owner._check_support_role_bindings(**arguments)


def test_profile_and_wire_identity_limits_count_unicode_characters_not_utf8_bytes():
    arguments = candidate({"role-a": ()})
    profile_id, wire_id = "é" * 512, "界" * 512
    assert len(profile_id) == len(wire_id) == 512 and len(wire_id.encode()) > 512
    install_model_observations(arguments, {"role-a": profile_id}, ((profile_id, wire_id),))
    install_eligible_model_profiles(arguments, {"role-a": profile_id})
    row = owner._check_support_role_bindings(**arguments).model_references[0]
    assert (row.model_profile_id, row.wire_contract_id) == (profile_id, wire_id)


@pytest.mark.parametrize(
    "value",
    [None, 1, [], "", "bad\x00model", "x" * 513],
    ids=["null", "integer", "list", "empty", "nul", "513"],
)
def test_selected_role_model_identity_retains_the_existing_identity_error(value):
    arguments = candidate({"role-a": ()})
    install_model_observations(arguments, {"role-a": value}, (("synthetic-model", "wire"),))
    with pytest.raises(ValueError, match="^configuration_support_role_bindings_identity$"):
        owner._check_support_role_bindings(**arguments)


@pytest.mark.parametrize(
    "value", ["\ud800", HostileModelText("synthetic-model")], ids=["surrogate", "string-subclass"]
)
def test_constructed_role_records_cannot_bypass_exact_identity_validation(value):
    """Defensive stage inputs only: JSON cannot preserve a hostile string subclass."""
    with pytest.raises(ValueError, match="^configuration_support_role_bindings_identity$"):
        owner._checks.role_model_references(
            ("role",),
            {"role": {"model_profile_id": value}},
            (("synthetic-model", "wire"),),
            threading.Event(),
        )


def test_complete_mapping_validation_precedes_selected_role_identity_validation():
    arguments = candidate({"role-a": ()})
    install_model_observations(arguments, {"role-a": None}, [])
    with pytest.raises(ValueError, match="^configuration_support_role_bindings_model_references$"):
        owner._check_support_role_bindings(**arguments)


@pytest.mark.parametrize("core", [(), ("managed-agent",)], ids=["empty", "core-only"])
@pytest.mark.parametrize("mapping", [None, HostileModelTuple(())], ids=["null", "hostile-tuple"])
def test_empty_and_core_only_paths_ignore_mapping_and_role_model_semantics(
    core, mapping, monkeypatch
):
    arguments = candidate({}, core)
    install_model_observations(arguments, dict.fromkeys(core), mapping)
    monkeypatch.setattr(
        owner._checks,
        "role_model_references",
        lambda *a, **k: pytest.fail("empty/core path inspected models"),
    )
    result = owner._check_support_role_bindings(**arguments)
    assert result.model_references == () and result.unchecked_core_role_ids == core


def test_selected_support_does_not_add_core_or_unselected_catalog_role_model_checks():
    arguments = candidate({"role-a": ()})
    install_model_observations(
        arguments,
        {"managed-agent": None},
        (("synthetic-model", "synthetic-wire"), ("unselected-model", "wire-not-in-registry")),
    )
    support = catalog_content(arguments, "support-agent-skills/catalog.json")
    next(row for row in support["roles"] if row["role_id"] == "unused")["model_profile_id"] = None
    replace_catalog(arguments, "support-agent-skills/catalog.json", support)
    result = owner._check_support_role_bindings(**arguments)
    assert tuple(row.role_id for row in result.model_references) == ("role-a",)
    assert result.unchecked_core_role_ids == ("managed-agent",)


@pytest.mark.parametrize(
    "stage,reason",
    [
        ("selection", "selection"),
        ("logical", "subset"),
        ("typed", "unknown_tool"),
        ("workspace", "workspace_expansion"),
        ("artifact", "artifact"),
    ],
)
@pytest.mark.parametrize("mapping", [(), []], ids=["missing-model", "malformed-map"])
def test_all_preceding_failures_win_over_model_closure(monkeypatch, stage, reason, mapping):
    arguments = candidate({"role-a": ("read",), "role-b": ("other",)})
    arguments["references"] = dataclasses.replace(arguments["references"], model_references=mapping)
    if stage == "selection":
        arguments["instruction_sources"] = dataclasses.replace(
            arguments["instruction_sources"], selected_support_role_ids=()
        )
    elif stage == "workspace":
        set_workspaces(arguments, {"role-b": "isolated-write"}, {"role-b": "read-only"})
    else:
        registry = strict_json(arguments["raw_registry"])
        if stage == "logical":
            registry["roles"][0]["tool_profile_ids"] = ["other"]
        elif stage == "typed":
            registry["tool_profiles"][-1]["tool_ids"] = ["missing"]
        else:
            registry["tools"][-1]["input_schema_artifact_id"] = "missing"
        replace_registry(arguments, registry)
    monkeypatch.setattr(
        owner._checks,
        "role_model_references",
        lambda *a, **k: pytest.fail("models ran before prior rejection"),
    )
    with pytest.raises(ValueError, match="^configuration_support_role_bindings_" + reason + "$"):
        owner._check_support_role_bindings(**arguments)


@pytest.mark.parametrize(
    "target", ["synthetic-model", "synthetic-wire"], ids=["mapping-profile", "mapping-wire"]
)
def test_cancellation_inside_mapping_identity_work_is_not_translated_to_mapping_error(
    monkeypatch, target
):
    arguments = candidate({"role-a": ()})
    original = owner._checks.identity
    checked = []

    def identity(value):
        result = original(value)
        if value == target:
            checked.append(value)
            arguments["cancel_event"].set()
            owner._protected_key.check_cancelled(arguments["cancel_event"])
        return result

    monkeypatch.setattr(owner._checks, "identity", identity)
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        owner._check_support_role_bindings(**arguments)
    assert checked == [target]


def test_cancellation_between_selected_model_roles_stops_before_the_second(monkeypatch):
    arguments = candidate({"role-a": (), "role-b": ()})
    original = dependency_owner._RoleModelReference
    observed = []

    def observe(*args, **kwargs):
        result = original(*args, **kwargs)
        observed.append(result)
        arguments["cancel_event"].set()
        return result

    monkeypatch.setattr(dependency_owner, "_RoleModelReference", observe)
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        owner._check_support_role_bindings(**arguments)
    assert tuple(row.role_id for row in observed) == ("role-a",)


def replace_profile_observation(arguments, value):
    """Rebind constructed bytes only; native cases independently sign original profiles."""
    raw = value if type(value) is bytes else encoded(value)
    arguments["profile_bytes"] = raw
    arguments["references"] = dataclasses.replace(arguments["references"], profile_sha256=sha(raw))


def install_eligible_model_profiles(arguments, selected):
    """Explicit positive fixture declarations, never inferred production eligibility."""
    rows = [
        {
            "profile_id": identity,
            "role_ids": sorted(role for role, model in selected.items() if model == identity),
        }
        for identity in sorted(set(selected.values()))
    ]
    replace_profile_observation(arguments, {"spec": {"model_profiles": rows}})


@pytest.mark.parametrize(
    "roles",
    [[], ["Role-a"], ["role-a "], ["prefix/role-a"], ["*"], ["role-b"]],
    ids=["empty", "case", "whitespace", "prefix", "wildcard", "other-role"],
)
@pytest.mark.parametrize("with_tools", [False, True], ids=["empty-tools", "selected-tools"])
def test_exact_role_membership_is_required_even_after_model_existence(
    roles, with_tools, monkeypatch
):
    arguments = candidate({"role-a": ("read",) if with_tools else ()})
    replace_profile_observation(
        arguments,
        {"spec": {"model_profiles": [{"profile_id": "synthetic-model", "role_ids": roles}]}},
    )
    original, joined = owner._checks.role_model_references, []

    def observe(*args, **kwargs):
        result = original(*args, **kwargs)
        joined.append(result)
        return result

    monkeypatch.setattr(owner._checks, "role_model_references", observe)
    with pytest.raises(ValueError, match="^configuration_support_role_bindings_model_eligibility$"):
        owner._check_support_role_bindings(**arguments)
    assert len(joined) == 1 and joined[0][0].model_profile_id == "synthetic-model"


@pytest.mark.parametrize("count,accepted", [(1, True), (30, True), (31, False)])
def test_duplicate_role_entries_are_preserved_and_count_toward_raw_limit(count, accepted):
    arguments = candidate({"role-a": ()})
    value = {
        "spec": {
            "model_profiles": [{"profile_id": "synthetic-model", "role_ids": ["role-a"] * count}]
        }
    }
    replace_profile_observation(arguments, value)
    before = arguments["profile_bytes"]
    if accepted:
        assert (
            owner._check_support_role_bindings(**arguments).model_references[0].role_id == "role-a"
        )
        assert (
            strict_json(arguments["profile_bytes"])["spec"]["model_profiles"][0]["role_ids"]
            == ["role-a"] * count
        )
    else:
        with pytest.raises(
            ValueError, match="^configuration_support_role_bindings_model_profiles$"
        ):
            owner._check_support_role_bindings(**arguments)
    assert arguments["profile_bytes"] is before


def test_each_shared_model_consumer_needs_its_own_eligibility():
    arguments = candidate({"role-a": (), "role-b": ()})
    install_eligible_model_profiles(arguments, {"role-a": "synthetic-model"})
    with pytest.raises(ValueError, match="^configuration_support_role_bindings_model_eligibility$"):
        owner._check_support_role_bindings(**arguments)
    install_eligible_model_profiles(
        arguments, {"role-a": "synthetic-model", "role-b": "synthetic-model"}
    )
    result = owner._check_support_role_bindings(**arguments)
    assert tuple(row.role_id for row in result.model_references) == ("role-a", "role-b")
    assert result.qualified_for_runtime is False


@pytest.mark.parametrize(
    "raw",
    [None, "{}", bytearray(b"{}"), memoryview(b"{}"), HostileBytes(b"{}"), b"", b"x" * (LIMIT + 1)],
    ids=["null", "text", "mutable", "view", "subclass", "empty", "oversized"],
)
def test_retained_profile_requires_concrete_bounded_bytes_before_parsing(raw, monkeypatch):
    arguments = candidate({"role-a": ()})
    arguments["profile_bytes"] = raw
    original = dependency_owner.strict_json

    def parse(value, *args, **kwargs):
        if value is raw:
            pytest.fail("invalid profile bytes reached parsing")
        return original(value, *args, **kwargs)

    monkeypatch.setattr(dependency_owner, "strict_json", parse)
    with pytest.raises(ValueError, match="^configuration_support_role_bindings_profile_bytes$"):
        owner._check_support_role_bindings(**arguments)


@pytest.mark.parametrize(
    "digest", [None, "f" * 64, HostileModelText("a" * 64)], ids=["null", "mismatch", "nonconcrete"]
)
def test_profile_digest_join_precedes_any_profile_parsing(digest, monkeypatch):
    arguments = candidate({"role-a": ()})
    arguments["references"] = dataclasses.replace(arguments["references"], profile_sha256=digest)
    original = dependency_owner.strict_json

    def parse(value, *args, **kwargs):
        if value is arguments["profile_bytes"]:
            pytest.fail("unbound profile parsed")
        return original(value, *args, **kwargs)

    monkeypatch.setattr(dependency_owner, "strict_json", parse)
    with pytest.raises(ValueError, match="^configuration_support_role_bindings_profile_digest$"):
        owner._check_support_role_bindings(**arguments)


def test_profile_byte_replacement_with_the_old_digest_is_rejected():
    arguments = candidate({"role-a": ()})
    arguments["profile_bytes"] += b" "
    with pytest.raises(ValueError, match="^configuration_support_role_bindings_profile_digest$"):
        owner._check_support_role_bindings(**arguments)


@pytest.mark.parametrize("extra,accepted", [(0, True), (1, False)], ids=["1mib", "1mib-plus-one"])
def test_actual_profile_byte_limit_with_matching_digest(extra, accepted):
    arguments = candidate({"role-a": ()})
    raw = arguments["profile_bytes"]
    replace_profile_observation(arguments, raw + b" " * (LIMIT + extra - len(raw)))
    if accepted:
        assert len(owner._check_support_role_bindings(**arguments).model_references) == 1
    else:
        with pytest.raises(ValueError, match="^configuration_support_role_bindings_profile_bytes$"):
            owner._check_support_role_bindings(**arguments)


@pytest.mark.parametrize(
    "value",
    [
        b"{",
        b'{"spec":{},"spec":{}}',
        b"NaN",
        b"\xff",
        [],
        {},
        {"spec": []},
        {"spec": {}},
        {"spec": {"model_profiles": {}}},
        {"spec": {"model_profiles": [None]}},
    ],
    ids=[
        "malformed",
        "duplicate-json-key",
        "nonfinite",
        "nonutf8",
        "root-list",
        "missing-spec",
        "spec-list",
        "missing-models",
        "models-object",
        "row-null",
    ],
)
def test_bound_profile_json_and_container_failures_are_static(value):
    arguments = candidate({"role-a": ()})
    replace_profile_observation(arguments, value)
    with pytest.raises(ValueError, match="^configuration_support_role_bindings_model_profiles$"):
        owner._check_support_role_bindings(**arguments)


@pytest.mark.parametrize(
    "identity",
    [None, "", "x\x00y", "\ud800", "x" * 513],
    ids=["null", "empty", "nul", "surrogate", "513"],
)
def test_even_unused_profile_row_identities_are_validated(identity):
    arguments = candidate({"role-a": ()})
    rows = [{"profile_id": "synthetic-model", "role_ids": ["role-a"]}, {"profile_id": identity}]
    replace_profile_observation(arguments, {"spec": {"model_profiles": rows}})
    with pytest.raises(ValueError, match="^configuration_support_role_bindings_model_profiles$"):
        owner._check_support_role_bindings(**arguments)


@pytest.mark.parametrize("selected", [False, True], ids=["unused-duplicate", "selected-duplicate"])
def test_duplicate_profile_ids_reject_even_identical_rows(selected):
    arguments = candidate({"role-a": ()})
    row = {"profile_id": "synthetic-model", "role_ids": ["role-a"]}
    duplicate = row if selected else {"profile_id": "unused", "role_ids": []}
    rows = (
        [row, copy.deepcopy(duplicate)] if selected else [row, duplicate, copy.deepcopy(duplicate)]
    )
    replace_profile_observation(arguments, {"spec": {"model_profiles": rows}})
    with pytest.raises(ValueError, match="^configuration_support_role_bindings_model_profiles$"):
        owner._check_support_role_bindings(**arguments)


@pytest.mark.parametrize("count,reason", [(0, "model_profile"), (30, None), (31, "model_profiles")])
def test_model_profile_index_uses_actual_thirty_row_bound(count, reason):
    arguments = candidate({"role-a": ()})
    rows = [{"profile_id": "synthetic-model", "role_ids": ["role-a"]}] if count else []
    rows.extend({"profile_id": f"unused-{index}"} for index in range(count - 1))
    replace_profile_observation(arguments, {"spec": {"model_profiles": rows}})
    if reason is None:
        assert (
            owner._check_support_role_bindings(**arguments).model_references[0].role_id == "role-a"
        )
    else:
        with pytest.raises(
            ValueError, match="^configuration_support_role_bindings_" + reason + "$"
        ):
            owner._check_support_role_bindings(**arguments)


@pytest.mark.parametrize(
    "roles",
    [None, {}, "role-a", [None], [""], ["x\x00y"], ["x" * 513]],
    ids=["null", "object", "text", "null-id", "empty-id", "nul-id", "513-id"],
)
def test_only_selected_role_lists_are_validated(roles):
    arguments = candidate({"role-a": ()})
    rows = [
        {"profile_id": "synthetic-model", "role_ids": ["role-a", "unknown-unselected-role"]},
        {"profile_id": "unused", "role_ids": roles},
    ]
    replace_profile_observation(arguments, {"spec": {"model_profiles": rows}})
    assert len(owner._check_support_role_bindings(**arguments).model_references) == 1
    rows[0]["role_ids"] = roles
    replace_profile_observation(arguments, {"spec": {"model_profiles": rows}})
    with pytest.raises(ValueError, match="^configuration_support_role_bindings_model_profiles$"):
        owner._check_support_role_bindings(**arguments)


class HostileEligibilityList(list):
    def __len__(self):
        raise AssertionError("nonconcrete eligibility list measured")

    def __iter__(self):
        raise AssertionError("nonconcrete eligibility list iterated")


@pytest.mark.parametrize(
    "roles", [("role-a",), HostileEligibilityList(["role-a"])], ids=["tuple", "list-subclass"]
)
def test_defensive_parser_observations_cannot_supply_nonconcrete_role_lists(monkeypatch, roles):
    """A parser seam isolates concrete-container defenses, not a native JSON scenario."""
    arguments = candidate({"role-a": ()})
    original = dependency_owner.strict_json

    def parse(raw, *args, **kwargs):
        value = original(raw, *args, **kwargs)
        if raw is arguments["profile_bytes"]:
            value["spec"]["model_profiles"][0]["role_ids"] = roles
        return value

    monkeypatch.setattr(dependency_owner, "strict_json", parse)
    with pytest.raises(ValueError, match="^configuration_support_role_bindings_model_profiles$"):
        owner._check_support_role_bindings(**arguments)


@pytest.mark.parametrize(
    "case",
    ["missing-before-malformed-list", "all-lists-before-membership", "duplicate-before-missing"],
)
def test_complete_index_resolution_and_list_validation_precede_membership(case):
    arguments = candidate({"role-a": (), "role-b": ()})
    install_model_observations(
        arguments, {"role-a": "a", "role-b": "z"}, (("a", "wire"), ("z", "wire"))
    )
    if case == "missing-before-malformed-list":
        rows, reason = [{"profile_id": "a", "role_ids": None}], "model_profile"
    elif case == "all-lists-before-membership":
        rows, reason = (
            [{"profile_id": "a", "role_ids": []}, {"profile_id": "z", "role_ids": None}],
            "model_profiles",
        )
    else:
        rows, reason = [{"profile_id": "unused"}, {"profile_id": "unused"}], "model_profiles"
    replace_profile_observation(arguments, {"spec": {"model_profiles": rows}})
    with pytest.raises(ValueError, match="^configuration_support_role_bindings_" + reason + "$"):
        owner._check_support_role_bindings(**arguments)


@pytest.mark.parametrize("core", [(), ("managed-agent",)], ids=["empty", "core"])
@pytest.mark.parametrize("raw", [None, HostileBytes(b"not-profile")], ids=["null", "hostile-bytes"])
def test_empty_and_core_selections_ignore_new_profile_input(core, raw, monkeypatch):
    arguments = candidate({}, core)
    arguments["profile_bytes"] = raw
    monkeypatch.setattr(
        owner._checks,
        "check_role_model_eligibility",
        lambda *a, **k: pytest.fail("core eligibility inspected"),
    )
    assert owner._check_support_role_bindings(**arguments).model_references == ()


@pytest.mark.parametrize(
    "stage,reason",
    [
        ("mapping", "model_references"),
        ("model-identity", "identity"),
        ("missing-model", "model_reference"),
        ("artifact", "artifact"),
        ("workspace", "workspace_expansion"),
    ],
)
def test_every_last_predecessor_stage_retains_priority_over_invalid_profile(
    stage, reason, monkeypatch
):
    arguments = candidate({"role-a": ("read",)})
    arguments["profile_bytes"] = None
    if stage == "mapping":
        arguments["references"] = dataclasses.replace(arguments["references"], model_references=[])
    elif stage == "workspace":
        set_workspaces(arguments, {"role-a": "isolated-write"}, {"role-a": "read-only"})
    else:
        registry = strict_json(arguments["raw_registry"])
        if stage == "artifact":
            registry["tools"][0]["input_schema_artifact_id"] = "missing"
        else:
            registry["roles"][0]["model_profile_id"] = (
                None if stage == "model-identity" else "missing"
            )
        replace_registry(arguments, registry)
    monkeypatch.setattr(
        owner._checks,
        "check_role_model_eligibility",
        lambda *a, **k: pytest.fail("eligibility preceded83 failure"),
    )
    with pytest.raises(ValueError, match="^configuration_support_role_bindings_" + reason + "$"):
        owner._check_support_role_bindings(**arguments)


@pytest.mark.parametrize("phase", ["hash", "parse"])
def test_cancellation_after_profile_hash_or_parse_prevents_publication(phase, monkeypatch):
    arguments = candidate({"role-a": ()})
    original = dependency_owner.hashlib.sha256 if phase == "hash" else dependency_owner.strict_json
    reached = []

    def observe(raw, *args, **kwargs):
        result = original(raw, *args, **kwargs)
        if raw is arguments["profile_bytes"]:
            reached.append(phase)
            arguments["cancel_event"].set()
        return result

    monkeypatch.setattr(
        dependency_owner.hashlib if phase == "hash" else dependency_owner,
        "sha256" if phase == "hash" else "strict_json",
        observe,
    )
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        owner._check_support_role_bindings(**arguments)
    assert reached == [phase]


@pytest.mark.parametrize(
    "target", ["synthetic-model", "role-a"], ids=["profile-index", "selected-role-list"]
)
def test_cancellation_in_eligibility_identity_work_is_not_translated(target, monkeypatch):
    arguments = candidate({"role-a": ()})
    original_stage, original_identity = (
        owner._checks.check_role_model_eligibility,
        owner._checks.identity,
    )
    entered, reached = [], []

    def stage(*args, **kwargs):
        entered.append(True)
        return original_stage(*args, **kwargs)

    def identity(value):
        result = original_identity(value)
        if entered and value == target:
            reached.append(value)
            arguments["cancel_event"].set()
            owner._protected_key.check_cancelled(arguments["cancel_event"])
        return result

    monkeypatch.setattr(owner._checks, "check_role_model_eligibility", stage)
    monkeypatch.setattr(owner._checks, "identity", identity)
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        owner._check_support_role_bindings(**arguments)
    assert reached == [target]


@pytest.mark.parametrize("shared", [False, True], ids=["sorted-models", "shared-model-once"])
def test_selected_role_list_validation_uses_sorted_unique_model_ids(shared, monkeypatch):
    arguments = candidate({"role-a": (), "role-b": ()})
    install_model_observations(
        arguments, {"role-a": "z", "role-b": "z" if shared else "a"}, (("z", "wire"), ("a", "wire"))
    )
    rows = [
        {"profile_id": "z", "role_ids": ["list-z", "role-a", "role-b"]},
        {"profile_id": "unused", "role_ids": ["list-unused"]},
        {"profile_id": "a", "role_ids": ["list-a", "role-b"]},
    ]
    replace_profile_observation(arguments, {"spec": {"model_profiles": rows}})
    original, seen = owner._checks.identity, []

    def identity(value):
        result = original(value)
        if value in {"list-a", "list-z", "list-unused"}:
            seen.append(value)
        return result

    monkeypatch.setattr(owner._checks, "identity", identity)
    result = owner._check_support_role_bindings(**arguments)
    assert seen == (["list-z"] if shared else ["list-a", "list-z"])
    assert tuple(row.role_id for row in result.model_references) == ("role-a", "role-b")


def test_private_profile_bytes_argument_is_required_even_for_empty_selection():
    arguments = candidate({}, ())
    del arguments["profile_bytes"]
    with pytest.raises(TypeError, match="profile_bytes"):
        owner._check_support_role_bindings(**arguments)
