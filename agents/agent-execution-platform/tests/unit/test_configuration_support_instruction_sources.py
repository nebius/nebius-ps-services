"""Selected instruction content controls; private seams do not authenticate inputs."""

import copy
import dataclasses
import errno
import os
import threading
import traceback
from pathlib import Path
from types import MappingProxyType

import pytest
from tests.unit.test_configuration_agent_catalog_sources import HostileBytes, HostileMap, sha
from tests.unit.test_configuration_references import documents

from ai_support import configuration_agent_catalog_sources as catalogs
from ai_support import configuration_support_instruction_sources as owner
from ai_support.contracts import canonical_json, strict_json

LIMIT = 1024 * 1024
PREFIX = r"^configuration_support_instruction_sources_[a-z_]+$"
REFERENCE = "skills/reference-only/references/detail.md"
EXPECTED_SKILLS = ("alpha", "beta", "gamma", "shared")
EXPECTED_PATHS = tuple(
    sorted([*("skills/" + name + "/SKILL.md" for name in EXPECTED_SKILLS), REFERENCE])
)


class HostilePath(str):
    def __str__(self):
        pytest.fail("caller path conversion was invoked")

    def __len__(self):
        pytest.fail("caller path hook was invoked")


def skill(identity, dependencies=()):
    return {
        "skill_id": identity,
        "entrypoint": "skills/" + identity + "/SKILL.md",
        "depends_on_skill_ids": list(dependencies),
        "content_kind": "instruction_only",
    }


def declarations():
    return (
        {
            "skills": [
                skill("alpha", ("beta", "gamma")),
                skill("beta", ("shared",)),
                skill("gamma", ("shared",)),
                skill("shared"),
                skill("reference-only"),
                skill("optional", ("unavailable-optional",)),
            ]
        },
        {
            "roles": [
                {
                    "role_id": "role-a",
                    "required_skills": ["alpha", "alpha"],
                    "optional_skills": ["optional"],
                    "required_references": [REFERENCE, REFERENCE],
                },
                {
                    "role_id": "role-b",
                    "required_skills": ["gamma"],
                    "optional_skills": [],
                    "required_references": [REFERENCE],
                },
            ]
        },
    )


def catalog_observations(capabilities=None, support=None, selected=("role-b", "role-a")):
    """Construct private component inputs, never public authentication evidence."""
    defaults = declarations()
    capabilities = defaults[0] if capabilities is None else capabilities
    support = defaults[1] if support is None else support
    rows = []
    contents = [
        (
            "agent-templates.json",
            {"templates": [{"subsystem": "core", "role_id": "managed-agent"}]},
        ),
        ("capabilities.json", capabilities),
    ]
    if selected:
        contents.append(("support-agent-skills/catalog.json", support))
    for index, (path, value) in enumerate(contents):
        raw = canonical_json(value)
        rows.append(
            catalogs._AgentCatalogSource(path, "catalog-" + str(index), raw, sha(raw), sha(raw))
        )
    return catalogs._AgentCatalogSources(tuple(rows), (), tuple(selected), "a" * 64)


def select(observations=None):
    return owner._select_support_instruction_sources(
        catalog_sources=observations or catalog_observations(), cancel_event=threading.Event()
    )


def instruction_bytes(paths=EXPECTED_PATHS):
    return {path: ("# Synthetic instruction: " + path + "\n").encode() for path in paths}


def add_instruction_carriers(manifest, sources):
    template = next(
        row for row in manifest["artifacts"] if row["catalog_id"] == "skill_bundle:aep-skills"
    )
    identities = {}
    for index, (path, raw) in enumerate(sorted(sources.items()), 1):
        artifact = copy.deepcopy(template)
        artifact.update(
            artifact_id="instruction-" + str(index),
            version="0.0." + str(210 + index),
            digest=sha(raw),
        )
        for evidence in artifact["evidence"]:
            evidence["subject_digest"] = artifact["digest"]
        manifest["artifacts"].append(artifact)
        identities[path] = artifact["artifact_id"]
    return identities


def check_inputs():
    observations = catalog_observations()
    selection = select(observations)
    sources = instruction_bytes()
    _, _, manifest = documents()
    for index, observation in enumerate(observations.sources):
        family = (
            "skill_bundle:aep-skills"
            if observation.source_path == "support-agent-skills/catalog.json"
            else "policy:aep-policy"
        )
        artifact = copy.deepcopy(
            next(row for row in manifest["artifacts"] if row["catalog_id"] == family)
        )
        artifact.update(
            artifact_id=observation.artifact_id,
            version="0.0." + str(190 + index),
            digest=observation.source_sha256,
        )
        for evidence in artifact["evidence"]:
            evidence["subject_digest"] = artifact["digest"]
        manifest["artifacts"].append(artifact)
    add_instruction_carriers(manifest, sources)
    return dict(
        raw_manifest=canonical_json(manifest),
        registry_artifact_id="registry-v2",
        catalog_sources=observations,
        selection=selection,
        sources=sources,
        packaged_sources=dict(sources),
        cancel_event=threading.Event(),
    )


def write_resources(data, sources):
    for path, raw in sources.items():
        target = data / "support-agent-skills" / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)


def test_mandatory_diamond_deduplicates_without_selecting_optional_or_reference_entrypoints():
    result = select()
    assert result.selected_support_role_ids == ("role-a", "role-b")
    assert result.required_skill_ids == EXPECTED_SKILLS
    assert result.required_reference_paths == (REFERENCE,)
    assert result.required_source_paths == EXPECTED_PATHS
    assert "skills/reference-only/SKILL.md" not in result.required_source_paths
    assert "skills/optional/SKILL.md" not in result.required_source_paths
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.required_skill_ids = ()


def test_optional_dependency_becomes_mandatory_only_when_reachable():
    capabilities, support = declarations()
    optional = next(row for row in capabilities["skills"] if row["skill_id"] == "optional")
    optional["depends_on_skill_ids"] = []
    capabilities["skills"][0]["depends_on_skill_ids"].append("optional")
    result = select(catalog_observations(capabilities, support))
    assert result.required_skill_ids == ("alpha", "beta", "gamma", "optional", "shared")


@pytest.mark.parametrize(
    "case",
    [
        "missing_skills",
        "skills_type",
        "skill_duplicate",
        "role_duplicate",
        "duplicate_entrypoint",
        "unknown_root",
        "unknown_dependency",
        "cycle",
        "missing_references",
        "reference_owner",
        "executable",
        "missing_entrypoint",
        "wrong_entrypoint_owner",
        "role_missing",
    ],
)
def test_structured_declarations_fail_closed(case):
    capabilities, support = declarations()
    if case == "missing_skills":
        del capabilities["skills"]
    elif case == "skills_type":
        capabilities["skills"] = {}
    elif case == "skill_duplicate":
        capabilities["skills"].append(copy.deepcopy(capabilities["skills"][0]))
    elif case == "role_duplicate":
        support["roles"].append(copy.deepcopy(support["roles"][0]))
    elif case == "duplicate_entrypoint":
        capabilities["skills"][1]["entrypoint"] = capabilities["skills"][0]["entrypoint"]
    elif case == "unknown_root":
        support["roles"][0]["required_skills"] = ["unknown-private-skill"]
    elif case == "unknown_dependency":
        capabilities["skills"][0]["depends_on_skill_ids"] = ["unknown-private-skill"]
    elif case == "cycle":
        capabilities["skills"][3]["depends_on_skill_ids"] = ["alpha"]
    elif case == "missing_references":
        del support["roles"][0]["required_references"]
    elif case == "reference_owner":
        support["roles"][0]["required_references"] = ["skills/undeclared/references/private.md"]
    elif case == "executable":
        capabilities["skills"][-1]["content_kind"] = "executable"
    elif case == "missing_entrypoint":
        del capabilities["skills"][0]["entrypoint"]
    elif case == "wrong_entrypoint_owner":
        capabilities["skills"][0]["entrypoint"] = "skills/beta/elsewhere.md"
    else:
        support["roles"].pop(0)
    with pytest.raises(ValueError, match=PREFIX) as raised:
        select(catalog_observations(capabilities, support))
    assert "unknown-private-skill" not in "".join(traceback.format_exception(raised.value))


def test_unreachable_optional_cycle_does_not_expand_the_required_closure():
    capabilities, support = declarations()
    capabilities["skills"][-1]["depends_on_skill_ids"] = ["optional"]
    assert select(catalog_observations(capabilities, support)).required_skill_ids == EXPECTED_SKILLS


@pytest.mark.parametrize(
    "raw",
    [
        b'{"private-instruction-marker":',
        b'{"skills":[],"skills":[]}',
        b'{"skills":NaN}',
        b"[]",
        b"\xff",
    ],
    ids=["syntax", "duplicate-member", "nonfinite", "wrong-root", "utf8"],
)
def test_catalog_selection_uses_strict_bounded_json_without_disclosure(raw):
    observations = catalog_observations()
    changed = tuple(
        dataclasses.replace(
            row, source_bytes=raw, source_sha256=sha(raw), packaged_source_sha256=sha(raw)
        )
        if row.source_path == "capabilities.json"
        else row
        for row in observations.sources
    )
    with pytest.raises(ValueError, match=PREFIX) as raised:
        select(dataclasses.replace(observations, sources=changed))
    assert "private-instruction-marker" not in "".join(traceback.format_exception(raised.value))


@pytest.mark.parametrize("kind", ["skills", "roles"])
@pytest.mark.parametrize("count,valid", [(256, True), (257, False)])
def test_global_catalog_identity_bounds(kind, count, valid):
    capabilities, support = declarations()
    if kind == "skills":
        capabilities["skills"] = [skill("s" + str(index)) for index in range(count)]
        support = {
            "roles": [
                {
                    "role_id": "role-a",
                    "required_skills": ["s0"],
                    "optional_skills": [],
                    "required_references": [],
                }
            ]
        }
    else:
        support["roles"] = [
            {
                "role_id": "r" + str(index),
                "required_skills": [],
                "optional_skills": [],
                "required_references": [],
            }
            for index in range(count)
        ]
    observations = catalog_observations(
        capabilities, support, selected=("r0",) if kind == "roles" else ("role-a",)
    )
    if valid:
        assert select(observations).required_skill_ids == (() if kind == "roles" else ("s0",))
    else:
        with pytest.raises(ValueError, match=PREFIX):
            select(observations)


@pytest.mark.parametrize("count,valid", [(64, True), (65, False)])
def test_required_skill_count_boundary(count, valid):
    capabilities = {"skills": [skill("s" + str(index)) for index in range(count)]}
    support = {
        "roles": [
            {
                "role_id": "role-a",
                "required_skills": [row["skill_id"] for row in capabilities["skills"]],
                "optional_skills": [],
                "required_references": [],
            }
        ]
    }
    if valid:
        assert (
            len(select(catalog_observations(capabilities, support, ("role-a",))).required_skill_ids)
            == count
        )
    else:
        with pytest.raises(ValueError, match=PREFIX):
            select(catalog_observations(capabilities, support, ("role-a",)))


@pytest.mark.parametrize("edges,valid", [(32, True), (33, False)])
def test_dependency_edge_depth_boundary_and_shared_subtree_revisit(edges, valid):
    # Alphabetical traversal reaches the shared height-two subtree at depth0 first.
    rows = [skill("a-shared", ("tail1",)), skill("tail1", ("tail2",)), skill("tail2")]
    prefix = edges - 2
    rows.extend(
        skill("z" + str(index), ("z" + str(index + 1) if index + 1 < prefix else "a-shared",))
        for index in range(prefix)
    )
    support = {
        "roles": [
            {
                "role_id": "role-a",
                "required_skills": ["a-shared", "z0"],
                "optional_skills": [],
                "required_references": [],
            }
        ]
    }
    observations = catalog_observations({"skills": rows}, support, ("role-a",))
    if valid:
        assert len(select(observations).required_skill_ids) == edges + 1
    else:
        with pytest.raises(ValueError, match=PREFIX):
            select(observations)


@pytest.mark.parametrize(
    "path",
    [
        "/skills/alpha/SKILL.md",
        "skills/alpha/../SKILL.md",
        "skills/alpha/./SKILL.md",
        "skills//alpha/SKILL.md",
        "skills/alpha\\SKILL.md",
        "skills/alpha/%2e%2e/secret.md",
        "skills/alpha/file.py",
        "skills/alpha/secret.md/",
        "skills/álpha/SKILL.md",
        "skills/alpha/secret\x00.md",
        "skills/alpha/a b.md",
        "other/alpha/SKILL.md",
    ],
)
def test_unsafe_paths_refuse_before_capture(path):
    with pytest.raises(ValueError, match=PREFIX):
        owner._snapshot_support_instruction_inputs(
            raw_support_instruction_sources_by_path={path: b"private-marker"},
            cancel_event=threading.Event(),
        )


def test_exact_path_length_boundary():
    path = "skills/alpha/" + "x" * (256 - len("skills/alpha/.md")) + ".md"
    assert len(path) == 256
    result = owner._snapshot_support_instruction_inputs(
        raw_support_instruction_sources_by_path={path: b"x"}, cancel_event=threading.Event()
    )
    assert result == {path: b"x"}
    with pytest.raises(ValueError, match=PREFIX):
        owner._snapshot_support_instruction_inputs(
            raw_support_instruction_sources_by_path={path + ".md": b"x"},
            cancel_event=threading.Event(),
        )


@pytest.mark.parametrize(
    "key",
    [None, Path("skills/alpha/SKILL.md"), HostilePath("skills/alpha/SKILL.md")],
    ids=["none", "path-object", "hostile-string"],
)
def test_path_keys_do_not_use_custom_conversion(key):
    with pytest.raises(ValueError, match=PREFIX):
        owner._snapshot_support_instruction_inputs(
            raw_support_instruction_sources_by_path={key: b"x"},
            cancel_event=threading.Event(),
        )


@pytest.mark.parametrize(
    "value",
    [None, [], MappingProxyType({}), HostileMap()],
    ids=["none", "list", "proxy", "hostile-map"],
)
def test_only_concrete_maps_are_snapshotted(value):
    with pytest.raises(ValueError, match=PREFIX):
        owner._snapshot_support_instruction_inputs(
            raw_support_instruction_sources_by_path=value, cancel_event=threading.Event()
        )


@pytest.mark.parametrize(
    "value",
    [b"", b"x" * (LIMIT + 1), "text", bytearray(b"x"), memoryview(b"x"), HostileBytes(b"x")],
    ids=["empty", "oversized", "text", "bytearray", "memoryview", "hostile-bytes"],
)
def test_only_bounded_concrete_bytes_are_snapshotted(value):
    with pytest.raises(ValueError, match=PREFIX):
        owner._snapshot_support_instruction_inputs(
            raw_support_instruction_sources_by_path={EXPECTED_PATHS[0]: value},
            cancel_event=threading.Event(),
        )


@pytest.mark.parametrize("case", ["count64", "count65", "total8mib", "total_over"])
def test_snapshot_count_total_and_detachment(case):
    count = 65 if case == "count65" else 64 if case == "count64" else 8
    sources = {
        "skills/alpha/r" + str(index) + ".md": b"x" * (LIMIT if case.startswith("total") else 1)
        for index in range(count)
    }
    if case == "total_over":
        sources["skills/alpha/extra.md"] = b"x"
    if case in {"count65", "total_over"}:
        with pytest.raises(ValueError, match=PREFIX):
            owner._snapshot_support_instruction_inputs(
                raw_support_instruction_sources_by_path=sources, cancel_event=threading.Event()
            )
    else:
        result = owner._snapshot_support_instruction_inputs(
            raw_support_instruction_sources_by_path=sources, cancel_event=threading.Event()
        )
        assert result == sources and result is not sources
        sources.clear()
        assert len(result) == count


@pytest.mark.parametrize("core_ids", [(), ("managed-agent",)])
def test_general_or_empty_selection_needs_no_support_catalog_or_resource(
    tmp_path, monkeypatch, core_ids
):
    observations = dataclasses.replace(
        catalog_observations(selected=()), selected_core_role_ids=core_ids
    )
    selection = select(observations)
    assert all(
        getattr(selection, field) == ()
        for field in (
            "selected_support_role_ids",
            "required_skill_ids",
            "required_reference_paths",
            "required_source_paths",
        )
    )
    monkeypatch.setattr(
        owner,
        "_read_support_instruction_resource",
        lambda **_: pytest.fail("unselected support read"),
    )
    assert (
        owner._capture_support_instruction_resources(
            data=tmp_path, selection=selection, sources={}, cancel_event=threading.Event()
        )
        == {}
    )
    with pytest.raises(ValueError, match=PREFIX):
        owner._capture_support_instruction_resources(
            data=tmp_path,
            selection=selection,
            sources={EXPECTED_PATHS[0]: b"x"},
            cancel_event=threading.Event(),
        )


@pytest.mark.parametrize("case", ["missing", "extra"])
def test_exact_required_map_is_checked_before_any_open(tmp_path, monkeypatch, case):
    sources = instruction_bytes()
    if case == "missing":
        sources.pop(REFERENCE)
    else:
        sources["skills/optional/SKILL.md"] = b"unselected"
    monkeypatch.setattr(
        owner,
        "_read_support_instruction_resource",
        lambda **_: pytest.fail("mismatched map reached resources"),
    )
    with pytest.raises(ValueError, match=PREFIX):
        owner._capture_support_instruction_resources(
            data=tmp_path, selection=select(), sources=sources, cancel_event=threading.Event()
        )


def test_capture_reads_each_required_path_once_without_markdown_discovery(tmp_path, monkeypatch):
    sources = instruction_bytes()
    sources[EXPECTED_PATHS[0]] += (
        b"\n[ignored](../../not-selected.md)\n---\nrequires: private-hook.py\n"
    )
    write_resources(tmp_path, sources)
    original = owner._read_support_instruction_resource
    calls = []

    def read(**kwargs):
        calls.append(kwargs["source_path"])
        return original(**kwargs)

    monkeypatch.setattr(owner, "_read_support_instruction_resource", read)
    result = owner._capture_support_instruction_resources(
        data=tmp_path, selection=select(), sources=sources, cancel_event=threading.Event()
    )
    assert result == sources
    assert calls == list(EXPECTED_PATHS)


@pytest.mark.parametrize("count,valid", [(8, True), (9, False)])
def test_actual_resource_per_file_and_total_byte_boundaries(tmp_path, count, valid):
    paths = tuple("skills/alpha/r" + str(index) + ".md" for index in range(count))
    selection = owner._SupportInstructionSelection(("role-a",), (), paths, paths)
    supplied = {path: b"small supplied content" for path in paths}
    write_resources(tmp_path, {path: b"x" * LIMIT for path in paths})
    if valid:
        result = owner._capture_support_instruction_resources(
            data=tmp_path, selection=selection, sources=supplied, cancel_event=threading.Event()
        )
        assert len(result) == 8 and all(len(raw) == LIMIT for raw in result.values())
    else:
        with pytest.raises(ValueError, match=PREFIX):
            owner._capture_support_instruction_resources(
                data=tmp_path, selection=selection, sources=supplied, cancel_event=threading.Event()
            )


@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "empty",
        "oversized",
        "executable",
        "leaf_link",
        "parent_link",
        "directory",
        "fifo",
    ],
)
def test_required_resource_refuses_unsafe_files(tmp_path, case):
    path = EXPECTED_PATHS[0]
    write_resources(tmp_path, {path: b"safe"})
    target = tmp_path / "support-agent-skills" / path
    if case == "empty":
        target.write_bytes(b"")
    elif case == "oversized":
        target.write_bytes(b"x" * (LIMIT + 1))
    elif case == "executable":
        target.chmod(0o700)
    elif case == "parent_link":
        moved = target.parent.with_name("moved-alpha")
        target.parent.rename(moved)
        target.parent.symlink_to(moved, target_is_directory=True)
    else:
        target.unlink()
        if case == "leaf_link":
            elsewhere = tmp_path / "private-resource-marker"
            elsewhere.write_bytes(b"safe")
            target.symlink_to(elsewhere)
        elif case == "directory":
            target.mkdir()
        elif case == "fifo":
            os.mkfifo(target)
    with pytest.raises(ValueError, match=PREFIX) as raised:
        owner._read_support_instruction_resource(
            data=tmp_path, source_path=path, cancel_event=threading.Event()
        )
    assert "private-resource-marker" not in "".join(traceback.format_exception(raised.value))


@pytest.mark.parametrize("fault", ["leaf_replacement", "ancestor_replacement", "cancel"])
def test_read_identity_or_cancellation_failure_closes_all_descriptors(tmp_path, monkeypatch, fault):
    path = EXPECTED_PATHS[0]
    write_resources(tmp_path, {path: b"safe"})
    target = tmp_path / "support-agent-skills" / path
    expected = target.stat()
    event = threading.Event()
    original_read, original_open = os.read, os.open
    descriptors, applied = [], []

    def opening(*args, **kwargs):
        descriptor = original_open(*args, **kwargs)
        descriptors.append(descriptor)
        return descriptor

    def reading(descriptor, size):
        chunk = original_read(descriptor, size)
        actual = os.fstat(descriptor)
        if not applied and (actual.st_dev, actual.st_ino) == (expected.st_dev, expected.st_ino):
            applied.append(fault)
            if fault == "cancel":
                event.set()
            else:
                if fault == "leaf_replacement":
                    target.rename(target.with_name("old.md"))
                else:
                    target.parent.rename(target.parent.with_name("old-alpha"))
                    target.parent.mkdir()
                target.write_bytes(b"safe")
        return chunk

    monkeypatch.setattr(owner.os, "open", opening)
    monkeypatch.setattr(owner.os, "read", reading)
    exception, match = (
        (RuntimeError, "^verification_cancelled$") if fault == "cancel" else (ValueError, PREFIX)
    )
    with pytest.raises(exception, match=match):
        owner._read_support_instruction_resource(
            data=tmp_path, source_path=path, cancel_event=event
        )
    assert applied and descriptors
    for descriptor in descriptors:
        with pytest.raises(OSError) as raised:
            os.fstat(descriptor)
        assert raised.value.errno == errno.EBADF


def test_exact_individual_blob_observations_are_immutable_and_never_authority():
    arguments = check_inputs()
    result = owner._check_support_instruction_sources(**arguments)
    assert result.selected_support_role_ids == ("role-a", "role-b")
    assert result.required_skill_ids == EXPECTED_SKILLS
    assert result.required_reference_paths == (REFERENCE,)
    assert tuple(row.source_path for row in result.sources) == EXPECTED_PATHS
    for row in result.sources:
        assert row.source_bytes == arguments["sources"][row.source_path]
        assert row.source_sha256 == row.packaged_source_sha256 == sha(row.source_bytes)
        assert row.qualified_for_runtime is False
        assert "Synthetic" not in repr(row) and row.artifact_id not in repr(row)
        with pytest.raises(dataclasses.FrozenInstanceError):
            row.source_bytes = b"changed"
        # CPython 3.12 and 3.13 use different classes for this same rejection.
        with pytest.raises((TypeError, ValueError), match="init=False"):
            dataclasses.replace(row, qualified_for_runtime=True)
    assert result.qualified_for_runtime is False
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.sources = ()
    with pytest.raises((TypeError, ValueError), match="init=False"):
        dataclasses.replace(result, qualified_for_runtime=True)
    assert all(
        not hasattr(result, name)
        for name in (
            "dependency_closure_verified",
            "tool_grants",
            "active_generation",
            "compiled_catalog_digest",
        )
    )


@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "ambiguous",
        "digest",
        "family",
        "kind",
        "origin",
        "transport",
        "digest_kind",
        "registry_reuse",
        "catalog_reuse",
        "source_substitution",
        "package_substitution",
    ],
)
def test_each_instruction_requires_exact_bytes_and_its_own_signed_blob_carrier(case):
    arguments = check_inputs()
    manifest = strict_json(arguments["raw_manifest"])
    path = EXPECTED_PATHS[0]
    row = next(
        row for row in manifest["artifacts"] if row["digest"] == sha(arguments["sources"][path])
    )
    if case == "missing":
        manifest["artifacts"].remove(row)
    elif case == "ambiguous":
        extra = copy.deepcopy(row)
        extra["artifact_id"] = "another-individual-blob"
        manifest["artifacts"].append(extra)
    elif case == "registry_reuse":
        arguments["registry_artifact_id"] = row["artifact_id"]
    elif case == "catalog_reuse":
        old = arguments["catalog_sources"]
        changed = dataclasses.replace(old.sources[0], artifact_id=row["artifact_id"])
        arguments["catalog_sources"] = dataclasses.replace(old, sources=(changed, *old.sources[1:]))
    elif case in {"source_substitution", "package_substitution"}:
        arguments["sources" if case == "source_substitution" else "packaged_sources"][path] += b"\n"
        if case == "source_substitution":
            row["digest"] = sha(arguments["sources"][path])
    else:
        field, value = {
            "digest": ("digest", "b" * 64),
            "family": ("catalog_id", "policy:aep-policy"),
            "kind": ("kind", "policy"),
            "origin": ("origin", "third_party"),
            "transport": ("transport", "oci"),
            "digest_kind": ("digest_kind", "oci_manifest"),
        }[case]
        row[field] = value
    arguments["raw_manifest"] = canonical_json(manifest)
    with pytest.raises(ValueError, match=PREFIX):
        owner._check_support_instruction_sources(**arguments)


def test_one_blob_cannot_be_reused_for_two_instruction_paths():
    arguments = check_inputs()
    first, second = EXPECTED_PATHS[:2]
    manifest = strict_json(arguments["raw_manifest"])
    old = sha(arguments["sources"][second])
    manifest["artifacts"] = [row for row in manifest["artifacts"] if row["digest"] != old]
    arguments["raw_manifest"] = canonical_json(manifest)
    arguments["sources"][second] = arguments["sources"][first]
    arguments["packaged_sources"][second] = arguments["sources"][first]
    with pytest.raises(ValueError, match=PREFIX):
        owner._check_support_instruction_sources(**arguments)


@pytest.mark.parametrize("boundary", ["snapshot", "selection", "capture", "check"])
def test_precancelled_work_stays_cancellation(tmp_path, boundary):
    arguments = check_inputs()
    event = arguments["cancel_event"]
    event.set()
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        if boundary == "snapshot":
            owner._snapshot_support_instruction_inputs(
                raw_support_instruction_sources_by_path=arguments["sources"], cancel_event=event
            )
        elif boundary == "selection":
            owner._select_support_instruction_sources(
                catalog_sources=arguments["catalog_sources"], cancel_event=event
            )
        elif boundary == "capture":
            owner._capture_support_instruction_resources(
                data=tmp_path,
                selection=arguments["selection"],
                sources=arguments["sources"],
                cancel_event=event,
            )
        else:
            owner._check_support_instruction_sources(**arguments)
