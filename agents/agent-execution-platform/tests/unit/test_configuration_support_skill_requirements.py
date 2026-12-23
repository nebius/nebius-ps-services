"""Typed dependency/tool declarations; private fixtures confer no authentication."""

import copy
import dataclasses
import threading
import traceback

import pytest
from tests.unit.test_configuration_agent_catalog_sources import HostileBytes, sha
from tests.unit.test_configuration_support_role_bindings import candidate as role_candidate
from tests.unit.test_configuration_support_role_bindings import (
    catalog_content,
    encoded,
    replace_catalog,
)

from ai_support import configuration_support_skill_requirements as owner
from ai_support.configuration_role_dependencies import _ToolProfileBinding
from ai_support.configuration_support_instruction_sources import (
    _SupportInstructionSource,
    _SupportInstructionSources,
)
from ai_support.configuration_support_role_bindings import _SupportRoleBinding, _SupportRoleBindings
from ai_support.contracts import strict_json

LIMIT = 1024 * 1024
PREFIX = r"^configuration_support_skill_requirements_[a-z_]+$"


def source_skill(identity, dependencies=()):
    return dict(
        skill_id=identity,
        entrypoint="skills/" + identity + "/SKILL.md",
        content_kind="instruction_only",
        depends_on_skill_ids=list(dependencies),
    )


def definition(source, requirements=(), *, artifact_id=None, raw=None):
    """Explicit schema-shaped declaration; no unsigned example path inference."""
    identity, path = source["skill_id"], source["entrypoint"]
    raw = ("# Fixture " + identity + "\n").encode() if raw is None else raw
    return {
        "skill_id": identity,
        "version": "9.7.2",
        "metadata": {
            "owner": "synthetic-team",
            "source_commit": None,
            "license": "Apache-2.0",
            "provenance_ref": "synthetic-upload",
            "compatibility_evidence_ids": ["synthetic-compatibility"],
            "evaluation_evidence_ids": ["synthetic-evaluation"],
            "revocation_key": "synthetic-revocation",
        },
        "artifact_id": artifact_id or "instruction-" + identity,
        "artifact_digest": sha(raw),
        "entrypoint": path,
        "files": [{"path": path, "sha256": sha(raw)}],
        "depends_on_skill_ids": list(source["depends_on_skill_ids"]),
        "required_tool_profile_ids": list(requirements),
        "allow_implicit_invocation": False,
        "content_kind": "instruction_only",
    }


def replace_registry(arguments, registry):
    raw = encoded(registry)
    arguments["raw_registry"] = raw
    arguments["references"] = dataclasses.replace(arguments["references"], registry_sha256=sha(raw))
    arguments["role_bindings"] = dataclasses.replace(
        arguments["role_bindings"], registry_sha256=sha(raw)
    )


def install_graph(arguments, rows, roots, required_ids, requirements=None):
    """Expected required IDs are explicit fixture input, not product traversal output."""
    requirements = {} if requirements is None else requirements
    content = catalog_content(arguments, "capabilities.json")
    content["skills"] = rows
    replace_catalog(arguments, "capabilities.json", content)
    ceilings = {
        row.role_id: row.declared_tool_profile_ceiling_ids
        for row in arguments["role_bindings"].bindings
    }
    support = {
        "roles": [
            {
                "role_id": role,
                "required_skills": list(skills),
                "optional_skills": ["optional"],
                "required_references": [],
                "tool_profiles": list(ceilings[role]),
            }
            for role, skills in roots.items()
        ]
    }
    replace_catalog(arguments, "support-agent-skills/catalog.json", support)
    by_id = {row["skill_id"]: row for row in rows}
    registry = strict_json(arguments["raw_registry"])
    registry["skills"] = [
        definition(by_id[identity], requirements.get(identity, ())) for identity in required_ids
    ]
    replace_registry(arguments, registry)
    sources = []
    for identity in sorted(required_ids):
        raw = ("# Fixture " + identity + "\n").encode()
        sources.append(
            _SupportInstructionSource(
                by_id[identity]["entrypoint"], "instruction-" + identity, raw, sha(raw), sha(raw)
            )
        )
    selected = arguments["catalog_sources"].selected_support_role_ids
    arguments["instruction_sources"] = _SupportInstructionSources(
        tuple(sources), selected, tuple(sorted(required_ids)), ()
    )


def candidate():
    arguments = role_candidate({"role-a": ("read",), "role-b": ("other",)})
    arguments.pop("manifest")
    arguments.pop("profile_bytes")
    bindings = (
        _SupportRoleBinding(
            "role-a",
            ("read",),
            ("read", "root"),
            (),
            (_ToolProfileBinding("read", ("fixture-tool-0",)),),
            ("fixture-tool-0",),
            "read-only",
            "isolated-write",
        ),
        _SupportRoleBinding(
            "role-b",
            ("other",),
            ("other", "read"),
            (),
            (_ToolProfileBinding("other", ("fixture-tool-1",)),),
            ("fixture-tool-1",),
            "read-only",
            "read-only",
        ),
    )
    arguments["role_bindings"] = _SupportRoleBindings(
        bindings, ("managed-agent",), sha(arguments["raw_registry"]), (), ()
    )
    rows = [
        source_skill("alpha", ("common",)),
        source_skill("beta", ("common",)),
        source_skill("common"),
        source_skill("optional", ("unreached-missing",)),
    ]
    install_graph(
        arguments,
        rows,
        {"role-a": ("alpha",), "role-b": ("beta",)},
        ("alpha", "beta", "common"),
        {"alpha": ("read",), "beta": ("other",)},
    )
    return arguments


def test_independent_role_closures_share_dependencies_but_never_selections():
    arguments = candidate()
    before = {key: value for key, value in arguments.items() if key != "cancel_event"}
    result = owner._check_support_skill_requirements(**arguments)
    assert type(result.roles) is tuple
    assert tuple(row.role_id for row in result.roles) == ("role-a", "role-b")
    expected = {
        "role-a": (("alpha",), ("alpha", "common"), ("read",)),
        "role-b": (("beta",), ("beta", "common"), ("other",)),
    }
    for row in result.roles:
        roots, closure, profiles = expected[row.role_id]
        assert row.mandatory_skill_ids == roots
        assert row.required_skill_ids == closure
        assert row.required_tool_profile_ids == row.selected_tool_profile_ids == profiles
        assert row.qualified_for_runtime is False
        assert row.role_id not in repr(row)
        with pytest.raises(dataclasses.FrozenInstanceError):
            row.required_tool_profile_ids = ("expanded",)
        # Supported CPython 3.12/3.13 use different classes for init=False refusal.
        with pytest.raises((TypeError, ValueError), match="init=False"):
            dataclasses.replace(row, qualified_for_runtime=True)
    assert result.registry_sha256 == sha(arguments["raw_registry"])
    assert result.unchecked_core_role_ids == ("managed-agent",)
    assert result.qualified_for_runtime is False
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.roles = ()
    with pytest.raises((TypeError, ValueError), match="init=False"):
        dataclasses.replace(result, qualified_for_runtime=True)
    assert all(
        not hasattr(result, name)
        for name in (
            "dependency_closure_verified",
            "artifact_verified",
            "files_verified",
            "archive_verified",
            "tool_grants",
            "compiled_catalog_digest",
        )
    )
    assert before == {key: value for key, value in arguments.items() if key != "cancel_event"}


def test_optional_becomes_mandatory_when_reached_and_dependency_order_is_irrelevant():
    arguments = candidate()
    rows = [
        source_skill("alpha", ("optional", "common")),
        source_skill("beta", ("common",)),
        source_skill("common"),
        source_skill("optional"),
    ]
    install_graph(
        arguments,
        rows,
        {"role-a": ("alpha",), "role-b": ("beta",)},
        ("alpha", "beta", "common", "optional"),
    )
    registry = strict_json(arguments["raw_registry"])
    registry["skills"][0]["depends_on_skill_ids"].reverse()
    replace_registry(arguments, registry)
    result = owner._check_support_skill_requirements(**arguments)
    assert result.roles[0].required_skill_ids == ("alpha", "common", "optional")
    assert result.roles[1].required_skill_ids == ("beta", "common")
    assert all(row.required_tool_profile_ids == () for row in result.roles)


@pytest.mark.parametrize("required", ["root", "other", "external", "unknown-private-profile"])
def test_ceiling_other_role_or_dependency_cannot_grant_a_profile(required):
    arguments = candidate()
    registry = strict_json(arguments["raw_registry"])
    registry["skills"][0]["required_tool_profile_ids"] = [required]
    replace_registry(arguments, registry)
    with pytest.raises(ValueError, match=PREFIX) as raised:
        owner._check_support_skill_requirements(**arguments)
    assert "unknown-private-profile" not in "".join(traceback.format_exception(raised.value))


@pytest.mark.parametrize("second_role_has_profile", [False, True])
def test_shared_dependency_requirement_is_checked_for_each_role(second_role_has_profile):
    arguments = candidate()
    registry = strict_json(arguments["raw_registry"])
    next(row for row in registry["skills"] if row["skill_id"] == "common")[
        "required_tool_profile_ids"
    ] = ["read"]
    if second_role_has_profile:
        bindings = arguments["role_bindings"]
        arguments["role_bindings"] = dataclasses.replace(
            bindings,
            bindings=(
                bindings.bindings[0],
                dataclasses.replace(
                    bindings.bindings[1], selected_tool_profile_ids=("other", "read")
                ),
            ),
        )
        next(row for row in registry["roles"] if row["role_id"] == "role-b")["tool_profile_ids"] = [
            "other",
            "read",
        ]
    replace_registry(arguments, registry)
    if second_role_has_profile:
        result = owner._check_support_skill_requirements(**arguments)
        assert result.roles[1].required_tool_profile_ids == ("other", "read")
    else:
        with pytest.raises(ValueError, match=PREFIX):
            owner._check_support_skill_requirements(**arguments)


@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "duplicate_selected",
        "duplicate_unselected",
        "missing_dependencies",
        "dependency_mismatch",
        "duplicate_dependencies",
        "entrypoint",
        "prefix_alias",
        "unsafe_alias",
        "executable",
        "duplicate_requirements",
        "requirements_type",
    ],
)
def test_typed_definition_identity_and_structured_source_joins(case):
    arguments = candidate()
    registry = strict_json(arguments["raw_registry"])
    row = registry["skills"][0]
    if case == "missing":
        registry["skills"].pop(0)
    elif case in {"duplicate_selected", "duplicate_unselected"}:
        duplicate = (
            copy.deepcopy(row)
            if case == "duplicate_selected"
            else definition(source_skill("unused"))
        )
        if case == "duplicate_unselected":
            registry["skills"].append(duplicate)
            duplicate = copy.deepcopy(duplicate)
        duplicate["version"] = "different-signed-version"
        registry["skills"].append(duplicate)
    elif case == "missing_dependencies":
        del row["depends_on_skill_ids"]
    elif case == "dependency_mismatch":
        row["depends_on_skill_ids"] = []
    elif case == "duplicate_dependencies":
        row["depends_on_skill_ids"] = ["common", "common"]
    elif case == "entrypoint":
        row["entrypoint"] = "skills/alpha/OTHER.md"
    elif case == "prefix_alias":
        row["entrypoint"] = "alpha/SKILL.md"
    elif case == "unsafe_alias":
        row["entrypoint"] = "skills/alpha/../alpha/SKILL.md"
    elif case == "executable":
        row.update(content_kind="executable", execution_profile_id="unused-execution")
    elif case == "duplicate_requirements":
        row["required_tool_profile_ids"] = ["read", "read"]
    else:
        row["required_tool_profile_ids"] = "read"
    replace_registry(arguments, registry)
    with pytest.raises(ValueError, match=PREFIX):
        owner._check_support_skill_requirements(**arguments)


@pytest.mark.parametrize(
    "field,value",
    [
        ("version", "not-the-bundle-version"),
        ("artifact_id", "not-an-admitted-archive"),
        ("artifact_digest", "f" * 64),
        ("files", [{"path": "unproved/OTHER.md", "sha256": "e" * 64}]),
    ],
    ids=["version", "artifact-id", "artifact-digest", "file-list"],
)
def test_typed_artifact_files_and_version_are_not_claimed_by_this_boundary(field, value):
    arguments = candidate()
    registry = strict_json(arguments["raw_registry"])
    registry["skills"][0][field] = value
    replace_registry(arguments, registry)
    result = owner._check_support_skill_requirements(**arguments)
    assert result.roles[0].required_skill_ids == ("alpha", "common")
    assert result.qualified_for_runtime is False
    assert not hasattr(result, "artifact_verified") and not hasattr(result, "files_verified")


@pytest.mark.parametrize(
    "case",
    [
        "root_duplicate",
        "unknown_root",
        "unknown_dependency",
        "source_dependency_duplicate",
        "cycle",
        "source_id_duplicate",
        "source_entrypoint_duplicate",
        "role_duplicate",
        "missing_entrypoint_observation",
        "aggregate_missing",
        "aggregate_extra",
    ],
)
def test_per_role_source_closure_and_retained_aggregate_must_agree(case):
    arguments = candidate()
    capabilities = catalog_content(arguments, "capabilities.json")
    support = catalog_content(arguments, "support-agent-skills/catalog.json")
    if case == "root_duplicate":
        support["roles"][0]["required_skills"] = ["alpha", "alpha"]
    elif case == "unknown_root":
        support["roles"][0]["required_skills"] = ["unknown-root"]
    elif case == "unknown_dependency":
        capabilities["skills"][0]["depends_on_skill_ids"] = ["unknown-dependency"]
    elif case == "source_dependency_duplicate":
        capabilities["skills"][0]["depends_on_skill_ids"] = ["common", "common"]
    elif case == "cycle":
        capabilities["skills"][2]["depends_on_skill_ids"] = ["alpha"]
    elif case == "source_id_duplicate":
        capabilities["skills"].append(copy.deepcopy(capabilities["skills"][0]))
    elif case == "source_entrypoint_duplicate":
        capabilities["skills"][1]["entrypoint"] = capabilities["skills"][0]["entrypoint"]
    elif case == "role_duplicate":
        support["roles"].append(copy.deepcopy(support["roles"][0]))
    elif case == "missing_entrypoint_observation":
        original = arguments["instruction_sources"]
        arguments["instruction_sources"] = dataclasses.replace(
            original, sources=original.sources[1:]
        )
    else:
        original = arguments["instruction_sources"]
        required = (
            original.required_skill_ids[:-1]
            if case == "aggregate_missing"
            else (*original.required_skill_ids, "unreached-extra")
        )
        arguments["instruction_sources"] = dataclasses.replace(
            original, required_skill_ids=required
        )
    replace_catalog(arguments, "capabilities.json", capabilities)
    replace_catalog(arguments, "support-agent-skills/catalog.json", support)
    with pytest.raises(ValueError, match=PREFIX):
        owner._check_support_skill_requirements(**arguments)


@pytest.mark.parametrize("edges,valid", [(32, True), (33, False)])
def test_longest_shared_dependency_path_is_bounded_per_role(edges, valid):
    arguments = candidate()
    rows = [
        source_skill("a-shared", ("tail1",)),
        source_skill("tail1", ("tail2",)),
        source_skill("tail2"),
    ]
    prefix = edges - 2
    rows.extend(
        source_skill(
            "z" + str(index), ("z" + str(index + 1) if index + 1 < prefix else "a-shared",)
        )
        for index in range(prefix)
    )
    install_graph(
        arguments,
        rows,
        {"role-a": ("a-shared",), "role-b": ("a-shared", "z0")},
        tuple(row["skill_id"] for row in rows),
    )
    if valid:
        result = owner._check_support_skill_requirements(**arguments)
        assert len(result.roles[0].required_skill_ids) == 3
        assert len(result.roles[1].required_skill_ids) == 33
    else:
        with pytest.raises(ValueError, match=PREFIX):
            owner._check_support_skill_requirements(**arguments)


@pytest.mark.parametrize("count,valid", [(64, True), (65, False)])
def test_aggregate_skill_union_bound_even_with_smaller_individual_roles(count, valid):
    arguments = candidate()
    rows = [source_skill("s" + str(index)) for index in range(count)]
    identities = tuple(row["skill_id"] for row in rows)
    install_graph(
        arguments, rows, {"role-a": identities[:32], "role-b": identities[32:]}, identities
    )
    if valid:
        result = owner._check_support_skill_requirements(**arguments)
        assert [len(row.required_skill_ids) for row in result.roles] == [32, 32]
    else:
        with pytest.raises(ValueError, match=PREFIX):
            owner._check_support_skill_requirements(**arguments)


@pytest.mark.parametrize("count,valid", [(500, True), (501, False)])
def test_typed_definition_index_bound_includes_unselected_rows(count, valid):
    arguments = candidate()
    registry = strict_json(arguments["raw_registry"])
    registry["skills"].extend(
        definition(source_skill("unused-" + str(index)))
        for index in range(count - len(registry["skills"]))
    )
    replace_registry(arguments, registry)
    assert len(arguments["raw_registry"]) <= LIMIT
    if valid:
        assert len(owner._check_support_skill_requirements(**arguments).roles) == 2
    else:
        with pytest.raises(ValueError, match=PREFIX):
            owner._check_support_skill_requirements(**arguments)


@pytest.mark.parametrize("kind", ["skills", "roles"])
@pytest.mark.parametrize("count,valid", [(256, True), (257, False)])
def test_retained_source_catalog_inventory_bounds(kind, count, valid):
    arguments = candidate()
    path = "capabilities.json" if kind == "skills" else "support-agent-skills/catalog.json"
    content = catalog_content(arguments, path)
    for index in range(count - len(content[kind])):
        identity = "unused-" + str(index)
        content[kind].append(
            source_skill(identity)
            if kind == "skills"
            else {
                "role_id": identity,
                "required_skills": [],
                "optional_skills": [],
                "required_references": [],
                "tool_profiles": [],
            }
        )
    replace_catalog(arguments, path, content)
    if valid:
        assert len(owner._check_support_skill_requirements(**arguments).roles) == 2
    else:
        with pytest.raises(ValueError, match=PREFIX):
            owner._check_support_skill_requirements(**arguments)


@pytest.mark.parametrize(
    "identity",
    ["", None, 5, "bad\x00id", "\ud800", "x" * 513],
    ids=["empty", "null", "number", "nul", "surrogate", "too-long"],
)
def test_all_typed_skill_identities_are_bounded_even_when_unselected(identity):
    arguments = candidate()
    registry = strict_json(arguments["raw_registry"])
    extra = definition(source_skill("unused"))
    extra["skill_id"] = identity
    registry["skills"].append(extra)
    replace_registry(arguments, registry)
    with pytest.raises(ValueError, match=PREFIX):
        owner._check_support_skill_requirements(**arguments)


def test_unselected_typed_identity_accepts_512_unicode_characters_without_version_inference():
    arguments = candidate()
    registry = strict_json(arguments["raw_registry"])
    extra = definition(source_skill("unused"))
    extra.update(skill_id="é" * 512, version="independent-signed-version")
    registry["skills"].append(extra)
    replace_registry(arguments, registry)
    assert len(owner._check_support_skill_requirements(**arguments).roles) == 2


@pytest.mark.parametrize("value", [None, {}, [None]], ids=["null", "object", "nonobject-row"])
def test_typed_index_requires_concrete_json_array_and_object_rows(value):
    arguments = candidate()
    registry = strict_json(arguments["raw_registry"])
    registry["skills"] = value
    replace_registry(arguments, registry)
    with pytest.raises(ValueError, match=PREFIX):
        owner._check_support_skill_requirements(**arguments)


@pytest.mark.parametrize("join", ["references", "role_bindings"])
def test_both_registry_sha_joins_precede_any_typed_content_inspection(monkeypatch, join):
    arguments = candidate()
    arguments[join] = dataclasses.replace(arguments[join], registry_sha256="f" * 64)
    monkeypatch.setattr(owner, "strict_json", lambda *_: pytest.fail("unjoined registry parsed"))
    with pytest.raises(ValueError, match=PREFIX):
        owner._check_support_skill_requirements(**arguments)


@pytest.mark.parametrize("part", ["catalog", "instructions", "bindings", "core"])
def test_retained_role_partitions_must_agree(part):
    arguments = candidate()
    if part == "catalog":
        arguments["catalog_sources"] = dataclasses.replace(
            arguments["catalog_sources"], selected_support_role_ids=("role-a",)
        )
    elif part == "instructions":
        arguments["instruction_sources"] = dataclasses.replace(
            arguments["instruction_sources"], selected_support_role_ids=("role-a",)
        )
    elif part == "bindings":
        arguments["role_bindings"] = dataclasses.replace(
            arguments["role_bindings"], bindings=arguments["role_bindings"].bindings[:1]
        )
    else:
        arguments["role_bindings"] = dataclasses.replace(
            arguments["role_bindings"], unchecked_core_role_ids=()
        )
    with pytest.raises(ValueError, match=PREFIX):
        owner._check_support_skill_requirements(**arguments)


@pytest.mark.parametrize("core", [(), ("managed-agent",)])
def test_empty_core_only_requires_no_support_catalog_or_typed_skills(core):
    arguments = role_candidate({}, core)
    arguments.pop("manifest")
    arguments.pop("profile_bytes")
    arguments["role_bindings"] = _SupportRoleBindings(
        (), tuple(core), sha(arguments["raw_registry"]), (), ()
    )
    result = owner._check_support_skill_requirements(**arguments)
    assert result.roles == () and result.unchecked_core_role_ids == tuple(core)
    assert result.qualified_for_runtime is False


@pytest.mark.parametrize(
    "raw",
    [b"", b"x" * (LIMIT + 1), "{}", bytearray(b"{}"), memoryview(b"{}"), HostileBytes(b"{}")],
    ids=["empty", "oversized", "text", "bytearray", "memoryview", "hostile-bytes"],
)
def test_registry_snapshot_never_converts_mutable_or_custom_values(raw):
    with pytest.raises(ValueError, match=PREFIX):
        owner._snapshot_support_skill_registry(raw, threading.Event())


def test_snapshot_accepts_exact_one_mib_and_retains_the_same_bytes():
    raw = b"{}" + b" " * (LIMIT - 2)
    assert owner._snapshot_support_skill_registry(raw, threading.Event()) is raw


@pytest.mark.parametrize("stage", ["snapshot", "checker", "traversal"])
def test_cancellation_remains_cancellation(monkeypatch, stage):
    arguments = candidate()
    event = arguments["cancel_event"]
    if stage == "traversal":
        original = owner.strict_json

        def parse(raw, **kwargs):
            result = original(raw, **kwargs)
            if (
                result.get("skills")
                and "tool_profiles" in result
                and "metadata" not in result["skills"][0]
            ):
                event.set()
            return result

        monkeypatch.setattr(owner, "strict_json", parse)
    else:
        event.set()
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        if stage == "snapshot":
            owner._snapshot_support_skill_registry(arguments["raw_registry"], event)
        else:
            owner._check_support_skill_requirements(**arguments)
