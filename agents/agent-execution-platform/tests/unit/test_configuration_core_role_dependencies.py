"""Constructed dependency observations; only native tests establish authentication."""

import copy
import dataclasses

import pytest
from tests.unit.test_configuration_support_role_bindings import (
    candidate as support_candidate,
)
from tests.unit.test_configuration_support_role_bindings import (
    replace_catalog,
    sha,
)

from ai_support import configuration_core_role_dependencies as owner
from ai_support.contracts import canonical_json, strict_json

PREFIX = r"^configuration_core_role_dependencies_[a-z_]+$"
CORE = ("managed-agent", "decision-advisor", "troubleshooter", "judge")
SUPPORT = "support-agent-skills/catalog.json"


def update(arguments, *, registry=None, manifest=None, profile=None):
    if registry is not None:
        raw = canonical_json(registry)
        arguments["raw_registry"] = raw
        arguments["references"] = dataclasses.replace(
            arguments["references"], registry_sha256=sha(raw)
        )
    if manifest is not None:
        raw = canonical_json(manifest)
        arguments["manifest"] = dataclasses.replace(
            arguments["manifest"], manifest_bytes=raw, manifest_sha256=sha(raw)
        )
        arguments["references"] = dataclasses.replace(
            arguments["references"], manifest_sha256=sha(raw)
        )
    if profile is not None:
        raw = canonical_json(profile)
        arguments["profile_bytes"] = raw
        arguments["references"] = dataclasses.replace(
            arguments["references"], profile_sha256=sha(raw)
        )


def schema_payloads(registry, manifest, *, raw=None, shared=False):
    artifacts = {}
    for tool in registry["tools"]:
        for field in ("input_schema", "output_schema"):
            identity = "unqualified-input-schema" if shared else tool[field + "_artifact_id"]
            content = canonical_json({"type": "object"}) if raw is None else raw
            tool[field + "_artifact_id"] = identity
            tool[field + "_digest"] = sha(content)
            artifacts[identity] = content
    for artifact in manifest["artifacts"]:
        if artifact["artifact_id"] in artifacts:
            artifact["digest"] = sha(artifacts[artifact["artifact_id"]])
            for evidence in artifact["evidence"]:
                evidence["subject_digest"] = artifact["digest"]
    return artifacts


def candidate(requested=None, *, support=(), raw=None, shared=False):
    requested = (
        {"managed-agent": ("root", "read"), "judge": ("read",)} if requested is None else requested
    )
    args = support_candidate(requested, core_ids=support)
    del args["instruction_sources"]
    sources = tuple(
        row for row in args["catalog_sources"].sources if row.source_path != SUPPORT or support
    )
    if support and not any(row.source_path == SUPPORT for row in sources):
        sources += tuple(
            row
            for row in support_candidate()["catalog_sources"].sources
            if row.source_path == SUPPORT
        )
    args["catalog_sources"] = dataclasses.replace(
        args["catalog_sources"],
        sources=sources,
        selected_core_role_ids=tuple(sorted(requested)),
        selected_support_role_ids=tuple(sorted(support)),
    )
    replace_catalog(
        args,
        "agent-templates.json",
        {"templates": [{"subsystem": "core", "role_id": role} for role in requested]},
    )
    registry = strict_json(args["raw_registry"])
    manifest = strict_json(args["manifest"].manifest_bytes)
    args["artifacts"] = schema_payloads(registry, manifest, raw=raw, shared=shared)
    update(args, registry=registry, manifest=manifest)
    return args


@pytest.mark.parametrize(
    "requested,support,shared",
    [
        ({}, (), False),
        ({}, ("role-a",), False),
        ({"managed-agent": ()}, (), False),
        ({"managed-agent": ("read",)}, (), False),
        ({role: ("read", "root") for role in CORE}, ("role-a",), True),
    ],
)
def test_exact_role_dependencies_and_immutable_no_authority(requested, support, shared):
    args = candidate(requested, support=support, shared=shared)
    before = copy.deepcopy({key: value for key, value in args.items() if key != "cancel_event"})
    result = owner._check_core_role_dependencies(**args)
    assert tuple(row.role_id for row in result.bindings) == tuple(sorted(requested))
    assert result.unchecked_support_role_ids == tuple(sorted(support))
    for row in result.bindings:
        assert row.selected_tool_profile_ids == tuple(sorted(requested[row.role_id]))
        assert row.root_only_tool_profile_ids == (
            ("root",) if "root" in requested[row.role_id] else ()
        )
        assert row.resolved_tool_ids == tuple(
            sorted({tool for profile in row.resolved_tool_profiles for tool in profile.tool_ids})
        )
        assert not hasattr(row, "declared_tool_profile_ceiling_ids")
        assert not hasattr(row, "selected_workspace")
    assert {row.role_id for row in result.model_references} == set(requested)
    assert {row.artifact_id: row.content_bytes for row in result.schema_contents.artifacts} == args[
        "artifacts"
    ]
    assert result.schema_contents.inspected_nodes == 2 * len(args["artifacts"])
    records = (
        result,
        result.schema_contents,
        *result.bindings,
        *result.model_references,
        *result.tool_artifact_references,
        *result.schema_contents.artifacts,
    )
    for record in records:
        assert record.qualified_for_runtime is False
        with pytest.raises((TypeError, ValueError)):
            dataclasses.replace(record, qualified_for_runtime=True)
    assert {key: value for key, value in args.items() if key != "cancel_event"} == before


@pytest.mark.parametrize(
    "case,reason",
    [
        ("unknown_profile", "unknown_profile"),
        ("external", "profile_consumer"),
        ("missing_typed", "unknown_typed_profile"),
        ("empty_profile", "profile_tools"),
        ("missing_tool", "unknown_tool"),
        ("duplicate_profile", "duplicate_typed_profile"),
        ("duplicate_tool", "tool_identity"),
        ("missing_model", "model_reference"),
        ("missing_artifact", "artifact"),
        ("schema_kind", "artifact"),
        ("metadata_carrier", "artifact"),
    ],
)
def test_dependency_failures_keep_content_free_reasons(case, reason):
    args = candidate({"managed-agent": ("read",)})
    registry = strict_json(args["raw_registry"])
    manifest = strict_json(args["manifest"].manifest_bytes)
    role, tool = registry["roles"][0], registry["tools"][0]
    if case == "unknown_profile":
        role["tool_profile_ids"] = ["missing"]
    elif case == "external":
        role["tool_profile_ids"] = ["external"]
    elif case == "missing_typed":
        registry["tool_profiles"] = []
    elif case == "empty_profile":
        registry["tool_profiles"][0]["tool_ids"] = []
    elif case == "missing_tool":
        registry["tool_profiles"][0]["tool_ids"] = ["missing"]
    elif case == "duplicate_profile":
        registry["tool_profiles"].append(copy.deepcopy(registry["tool_profiles"][0]))
    elif case == "duplicate_tool":
        registry["tools"].append(copy.deepcopy(tool))
    elif case == "missing_model":
        role["model_profile_id"] = "missing"
    elif case == "missing_artifact":
        tool["input_schema_artifact_id"] = "missing"
    elif case == "schema_kind":
        artifact = next(
            row
            for row in manifest["artifacts"]
            if row["artifact_id"] == tool["input_schema_artifact_id"]
        )
        artifact["kind"] = "policy"
    else:
        artifact = next(
            row
            for row in manifest["artifacts"]
            if row["artifact_id"] == args["references"].registry_artifact_id
        )
        tool.update(
            model_metadata_artifact_id=artifact["artifact_id"],
            model_metadata_digest=artifact["digest"],
        )
    update(args, registry=registry, manifest=manifest)
    with pytest.raises(ValueError, match="^configuration_core_role_dependencies_" + reason + "$"):
        owner._check_core_role_dependencies(**args)


@pytest.mark.parametrize("tools", [(), ("read",)])
def test_model_eligibility_is_required_with_or_without_tools(tools):
    args = candidate({"managed-agent": tools})
    profile = strict_json(args["profile_bytes"])
    profile["spec"]["model_profiles"][0]["role_ids"] = ["judge"]
    update(args, profile=profile)
    with pytest.raises(
        ValueError, match="^configuration_core_role_dependencies_model_eligibility$"
    ):
        owner._check_core_role_dependencies(**args)


@pytest.mark.parametrize(
    "case", ["registry_digest", "profile_digest", "manifest_digest", "selection"]
)
def test_substituted_observations_fail(case):
    args = candidate()
    if case == "registry_digest":
        args["raw_registry"] += b" "
    elif case == "profile_digest":
        args["profile_bytes"] += b" "
    elif case == "manifest_digest":
        args["manifest"] = dataclasses.replace(args["manifest"], manifest_sha256="f" * 64)
    else:
        args["catalog_sources"] = dataclasses.replace(
            args["catalog_sources"], selected_core_role_ids=("foreign",)
        )
    with pytest.raises(ValueError, match=PREFIX):
        owner._check_core_role_dependencies(**args)


@pytest.mark.parametrize("change", ["missing", "extra", "tampered", "alias", "metadata"])
def test_exact_schema_selection_and_signed_digest(change):
    args = candidate()
    if change == "missing":
        args["artifacts"].pop("unqualified-input-schema")
    elif change == "tampered":
        args["artifacts"]["unqualified-input-schema"] = b"{}"
    elif change == "alias":
        args["artifacts"]["alias"] = args["artifacts"].pop("unqualified-input-schema")
    else:
        args["artifacts"]["unqualified-model-metadata" if change == "metadata" else "extra"] = b"{}"
    with pytest.raises(ValueError, match=PREFIX):
        owner._check_core_role_dependencies(**args)


@pytest.mark.parametrize(
    "raw",
    [
        b'{"type": "object"}',
        b"true",
        b'{"type":"invalid"}',
        b'{"$ref":"https://example.invalid/schema"}',
        b'{"$defs":{"unused":{"$ref":"#/$defs/missing"}}}',
        b'{"$defs":{"a":{"$ref":"#/$defs/a"}}}',
    ],
)
def test_same_closed_offline_schema_profile(raw):
    args = candidate(raw=raw)
    with pytest.raises(ValueError, match="^configuration_core_role_dependencies_content$"):
        owner._check_core_role_dependencies(**args)


def test_support_dependencies_are_explicitly_unchecked():
    args = candidate({"managed-agent": ()}, support=("role-a",))
    registry = strict_json(args["raw_registry"])
    support = next(row for row in registry["roles"] if row["role_id"] == "role-a")
    support.update(tool_profile_ids=["not-present"], model_profile_id="missing")
    update(args, registry=registry)
    result = owner._check_core_role_dependencies(**args)
    assert result.unchecked_support_role_ids == ("role-a",)
    assert result.bindings[0].resolved_tool_ids == ()


@pytest.mark.parametrize("stage", ["before", "profile", "model", "schema"])
def test_cancellation_is_not_rewritten(monkeypatch, stage):
    args = candidate()
    if stage == "before":
        args["cancel_event"].set()
    else:
        name = {
            "profile": "resolve_profile",
            "model": "role_model_references",
            "schema": "tool_schema_references",
        }[stage]
        original = getattr(owner._checks, name)

        def cancel(*values, **kwargs):
            result = original(*values, **kwargs)
            args["cancel_event"].set()
            return result

        monkeypatch.setattr(owner._checks, name, cancel)
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        owner._check_core_role_dependencies(**args)
