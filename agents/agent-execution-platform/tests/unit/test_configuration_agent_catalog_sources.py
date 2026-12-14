"""Private catalog observations and hostile inputs; no authentication claim."""

import copy
import dataclasses
import errno
import hashlib
import os
import threading
import traceback
from pathlib import Path
from types import MappingProxyType

import pytest
from tests.unit.test_configuration_references import documents

from ai_support import configuration_agent_catalog_sources as catalog
from ai_support.contracts import canonical_json, strict_json

ROOT = Path(__file__).resolve().parents[2]
LIMIT = 1024 * 1024
CORE_PATHS = ("agent-templates.json", "capabilities.json")
SUPPORT_PATH = "support-agent-skills/catalog.json"
CORE_ROLES = ("decision-advisor", "judge", "managed-agent", "troubleshooter")
PREFIX = r"^configuration_agent_catalog_sources_[a-z_]+$"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def source_bytes(*, support=False):
    """Canonical bytes are explicit test inputs, never a product fallback."""
    paths = (*CORE_PATHS, SUPPORT_PATH) if support else CORE_PATHS
    return {path: (ROOT / "docs/contracts" / path).read_bytes() for path in paths}


def role_binding(role_id, digest):
    return {
        "role_id": role_id,
        "catalog_digest": digest,
        "model_profile_id": "synthetic-model",
        "tool_profile_ids": [],
        "resource_scope_ids": [],
        "policy_profile_id": "synthetic-policy",
        "max_context_tokens": 1024,
        "max_output_tokens": 128,
        "max_tool_calls": 1,
        "max_duration_seconds": 30,
        "max_cost_microunits": 0,
        "workspace": "read-only",
    }


def add_carriers(manifest, sources):
    identities = {}
    for index, (path, raw) in enumerate(sorted(sources.items()), start=1):
        family = "skill_bundle:aep-skills" if path == SUPPORT_PATH else "policy:aep-policy"
        artifact = copy.deepcopy(
            next(row for row in manifest["artifacts"] if row["catalog_id"] == family)
        )
        identity = "catalog-source-" + str(index)
        artifact.update(artifact_id=identity, version="0.0." + str(180 + index), digest=sha(raw))
        for evidence in artifact["evidence"]:
            evidence["subject_digest"] = artifact["digest"]
        manifest["artifacts"].append(artifact)
        identities[path] = identity
    return identities


def catalog_inputs(selected=("judge", "managed-agent", "compute-troubleshooter")):
    profile, registry, manifest = documents()
    sources = source_bytes(support=any(role not in CORE_ROLES for role in selected))
    registry["roles"] = [
        role_binding(role, profile["spec"]["role_catalog_digest"]) for role in selected
    ]
    add_carriers(manifest, sources)
    return {
        "profile_bytes": canonical_json(profile),
        "raw_manifest": canonical_json(manifest),
        "raw_registry": canonical_json(registry),
        "registry_artifact_id": "registry-v2",
        "sources": sources,
        "packaged_sources": dict(sources),
        "cancel_event": threading.Event(),
    }


def replace_source(arguments, path, raw):
    """Keep bytes and carrier consistent to isolate a semantic rejection."""
    old_digest = sha(arguments["sources"][path])
    manifest = strict_json(arguments["raw_manifest"])
    artifact = next(row for row in manifest["artifacts"] if row["digest"] == old_digest)
    artifact["digest"] = sha(raw)
    for evidence in artifact["evidence"]:
        evidence["subject_digest"] = sha(raw)
    arguments["raw_manifest"] = canonical_json(manifest)
    arguments["sources"][path] = raw
    arguments["packaged_sources"][path] = raw


@pytest.mark.parametrize("selected", [(), ("managed-agent",), ("judge", "compute-troubleshooter")])
def test_exact_sources_conditional_support_and_immutable_non_authority(selected):
    arguments = catalog_inputs(selected)
    before = {
        key: copy.deepcopy(value) for key, value in arguments.items() if key != "cancel_event"
    }
    result = catalog._check_agent_catalog_sources(**arguments)
    assert result.selected_core_role_ids == tuple(sorted(set(selected) & set(CORE_ROLES)))
    assert result.selected_support_role_ids == tuple(sorted(set(selected) - set(CORE_ROLES)))
    assert tuple(row.source_path for row in result.sources) == tuple(sorted(arguments["sources"]))
    assert result.declared_role_catalog_digest == "a" * 64
    assert result.declared_role_catalog_digest not in {row.source_sha256 for row in result.sources}
    assert len({row.artifact_id for row in result.sources}) == len(result.sources)
    for row in result.sources:
        assert row.source_bytes == arguments["sources"][row.source_path]
        assert row.source_sha256 == row.packaged_source_sha256 == sha(row.source_bytes)
        assert row.source_sha256 != sha(canonical_json(strict_json(row.source_bytes)))
        assert row.artifact_id != arguments["registry_artifact_id"]
        assert row.qualified_for_runtime is False
        assert row.artifact_id not in repr(row)
        assert "design-candidate" not in repr(row)
        with pytest.raises(dataclasses.FrozenInstanceError):
            row.source_bytes = b"changed"
        # Supported CPython 3.12/3.13 differ in this dataclasses error class.
        with pytest.raises((TypeError, ValueError), match="init=False"):
            dataclasses.replace(row, qualified_for_runtime=True)
    assert result.qualified_for_runtime is False
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.selected_core_role_ids = ()
    # Supported CPython 3.12/3.13 differ in this dataclasses error class.
    with pytest.raises((TypeError, ValueError), match="init=False"):
        dataclasses.replace(result, qualified_for_runtime=True)
    for name in (
        "dependency_closure_verified",
        "tool_grants",
        "active_generation",
        "catalog_verified",
    ):
        assert not hasattr(result, name)
    assert before == {key: value for key, value in arguments.items() if key != "cancel_event"}


@pytest.mark.parametrize("path", [*CORE_PATHS, SUPPORT_PATH])
@pytest.mark.parametrize(
    "field,value",
    [
        ("catalog_id", "schema:aep-schema"),
        ("kind", "schema"),
        ("origin", "third_party"),
        ("transport", "oci"),
        ("digest_kind", "oci_manifest"),
        ("digest", "b" * 64),
    ],
)
def test_each_source_requires_the_exact_release_carrier_family(path, field, value):
    arguments = catalog_inputs()
    manifest = strict_json(arguments["raw_manifest"])
    row = next(
        row for row in manifest["artifacts"] if row["digest"] == sha(arguments["sources"][path])
    )
    row[field] = value
    arguments["raw_manifest"] = canonical_json(manifest)
    with pytest.raises(ValueError, match=PREFIX):
        catalog._check_agent_catalog_sources(**arguments)


@pytest.mark.parametrize("path", [*CORE_PATHS, SUPPORT_PATH])
@pytest.mark.parametrize("case", ["missing", "ambiguous", "registry_reuse"])
def test_missing_ambiguous_and_registry_reused_carriers(path, case):
    arguments = catalog_inputs()
    manifest = strict_json(arguments["raw_manifest"])
    row = next(
        row for row in manifest["artifacts"] if row["digest"] == sha(arguments["sources"][path])
    )
    if case == "missing":
        manifest["artifacts"].remove(row)
    elif case == "ambiguous":
        duplicate = copy.deepcopy(row)
        duplicate.update(artifact_id="second-source-carrier", version="0.0.199")
        manifest["artifacts"].append(duplicate)
    else:
        arguments["registry_artifact_id"] = row["artifact_id"]
    arguments["raw_manifest"] = canonical_json(manifest)
    with pytest.raises(ValueError, match=PREFIX):
        catalog._check_agent_catalog_sources(**arguments)


def test_one_release_artifact_cannot_carry_two_source_paths():
    arguments = catalog_inputs(("managed-agent",))
    manifest = strict_json(arguments["raw_manifest"])
    capabilities_digest = sha(arguments["sources"]["capabilities.json"])
    manifest["artifacts"] = [
        row for row in manifest["artifacts"] if row["digest"] != capabilities_digest
    ]
    arguments["raw_manifest"] = canonical_json(manifest)
    raw = arguments["sources"]["agent-templates.json"]
    arguments["sources"]["capabilities.json"] = raw
    arguments["packaged_sources"]["capabilities.json"] = raw
    with pytest.raises(ValueError, match=PREFIX):
        catalog._check_agent_catalog_sources(**arguments)


@pytest.mark.parametrize("path", [*CORE_PATHS, SUPPORT_PATH])
def test_equivalent_json_does_not_replace_exact_packaged_bytes(path):
    arguments = catalog_inputs()
    original = arguments["packaged_sources"][path]
    replacement = canonical_json(strict_json(original))
    assert replacement != original
    replace_source(arguments, path, replacement)
    arguments["packaged_sources"][path] = original
    with pytest.raises(ValueError, match=PREFIX):
        catalog._check_agent_catalog_sources(**arguments)


@pytest.mark.parametrize(
    "case",
    ["core_duplicate", "support_duplicate", "collision", "registry_duplicate", "declaration"],
)
def test_consistent_source_carriers_do_not_hide_role_conflicts(case):
    arguments = catalog_inputs()
    if case == "core_duplicate":
        content = strict_json(arguments["sources"][CORE_PATHS[0]])
        content["templates"].append(copy.deepcopy(content["templates"][0]))
        replace_source(arguments, CORE_PATHS[0], canonical_json(content))
    elif case in {"support_duplicate", "collision"}:
        content = strict_json(arguments["sources"][SUPPORT_PATH])
        extra = copy.deepcopy(content["roles"][0])
        if case == "collision":
            extra["role_id"] = "managed-agent"
        content["roles"].append(extra)
        replace_source(arguments, SUPPORT_PATH, canonical_json(content))
    else:
        registry = strict_json(arguments["raw_registry"])
        if case == "registry_duplicate":
            registry["roles"].append(copy.deepcopy(registry["roles"][0]))
        else:
            registry["roles"][0]["catalog_digest"] = "b" * 64
        arguments["raw_registry"] = canonical_json(registry)
    with pytest.raises(ValueError, match=PREFIX):
        catalog._check_agent_catalog_sources(**arguments)


@pytest.mark.parametrize("role", ["unknown-private-role", "general", "coding", "support-agent"])
def test_unknown_profile_or_template_names_are_not_role_identities(role):
    with pytest.raises(ValueError, match=PREFIX):
        catalog._check_agent_catalog_sources(**catalog_inputs((role,)))


def test_role_identity_comes_from_core_row_not_its_template_name():
    arguments = catalog_inputs(("managed-agent",))
    content = strict_json(arguments["sources"][CORE_PATHS[0]])
    content["templates"][0]["template_id"] = "not-the-role-id"
    replace_source(arguments, CORE_PATHS[0], canonical_json(content))
    assert catalog._check_agent_catalog_sources(**arguments).selected_core_role_ids == (
        "managed-agent",
    )


@pytest.mark.parametrize(
    "raw",
    [
        b'{"private-secret-marker":',
        b'{"templates":[],"templates":[]}',
        b"\xff",
        b"[]",
        b'{"x":NaN}',
        b"[" * 80 + b"0" + b"]" * 80,
    ],
)
def test_strict_json_rejection_never_discloses_input(raw):
    arguments = catalog_inputs(("managed-agent",))
    replace_source(arguments, CORE_PATHS[0], raw)
    with pytest.raises(ValueError, match=PREFIX) as raised:
        catalog._check_agent_catalog_sources(**arguments)
    assert "private-secret-marker" not in "".join(traceback.format_exception(raised.value))


class HostileBytes(bytes):
    def __len__(self):
        pytest.fail("caller bytes hook was invoked")


class HostileMap(dict):
    def items(self):
        pytest.fail("caller mapping hook was invoked")

    def __iter__(self):
        pytest.fail("caller mapping hook was invoked")


@pytest.mark.parametrize("value", [None, [], (), MappingProxyType({}), HostileMap()])
def test_snapshot_requires_a_concrete_dictionary_without_conversion(value):
    with pytest.raises(ValueError, match=PREFIX):
        catalog._snapshot_agent_catalog_inputs(
            raw_agent_catalog_sources_by_path=value,
            raw_registry=b"{}",
            cancel_event=threading.Event(),
        )


@pytest.mark.parametrize(
    "value",
    [b"", b"x" * (LIMIT + 1), "{}", bytearray(b"{}"), memoryview(b"{}"), HostileBytes(b"{}")],
    ids=["empty", "oversized", "text", "bytearray", "memoryview", "hostile-bytes"],
)
@pytest.mark.parametrize("field", ["source", "registry"])
def test_snapshot_rejects_mutable_nonconcrete_and_unbounded_bytes(value, field):
    sources = source_bytes()
    registry = b"{}"
    if field == "source":
        sources[CORE_PATHS[0]] = value
    else:
        registry = value
    with pytest.raises(ValueError, match=PREFIX):
        catalog._snapshot_agent_catalog_inputs(
            raw_agent_catalog_sources_by_path=sources,
            raw_registry=registry,
            cancel_event=threading.Event(),
        )


@pytest.mark.parametrize(
    "key",
    [
        "./capabilities.json",
        "../capabilities.json",
        "/capabilities.json",
        "capabilities.json/",
        "extra.json",
        1,
    ],
)
def test_snapshot_rejects_aliases_extras_and_nonstring_keys(key):
    sources = source_bytes()
    sources[key] = b"{}"
    with pytest.raises(ValueError, match=PREFIX):
        catalog._snapshot_agent_catalog_inputs(
            raw_agent_catalog_sources_by_path=sources,
            raw_registry=b"{}",
            cancel_event=threading.Event(),
        )


def test_snapshot_detaches_map_and_accepts_exact_per_source_and_total_limits():
    sources = {path: b"{}" + b" " * (LIMIT - 2) for path in (*CORE_PATHS, SUPPORT_PATH)}
    registry = b"{}" + b" " * (LIMIT - 2)
    result, original_registry = catalog._snapshot_agent_catalog_inputs(
        raw_agent_catalog_sources_by_path=sources,
        raw_registry=registry,
        cancel_event=threading.Event(),
    )
    assert result == sources and result is not sources
    assert sum(map(len, result.values())) == 3 * LIMIT
    assert original_registry == registry
    sources.clear()
    assert len(result) == 3


def write_resources(root, sources):
    for path, raw in sources.items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)


@pytest.mark.parametrize("selected", [(), ("managed-agent",), ("decision-advisor", "judge")])
def test_core_or_empty_capture_never_opens_even_an_unsafe_support_resource(
    tmp_path, monkeypatch, selected
):
    arguments = catalog_inputs(selected)
    write_resources(tmp_path, arguments["sources"])
    (tmp_path / "support-agent-skills").symlink_to(
        tmp_path / "nonexistent-private-target", target_is_directory=True
    )
    original = catalog._read_agent_catalog_resource
    reads = []

    def read(**kwargs):
        reads.append(kwargs["source_path"])
        assert kwargs["source_path"] != SUPPORT_PATH
        return original(**kwargs)

    monkeypatch.setattr(catalog, "_read_agent_catalog_resource", read)
    result = catalog._capture_agent_catalog_resources(
        data=tmp_path,
        sources=arguments["sources"],
        raw_registry=arguments["raw_registry"],
        cancel_event=arguments["cancel_event"],
    )
    assert result == arguments["sources"]
    assert sorted(reads) == sorted(CORE_PATHS)


@pytest.mark.parametrize("case", ["missing_core", "extra_support", "missing_support"])
def test_captured_source_set_matches_only_the_detached_selected_roles(tmp_path, monkeypatch, case):
    selected = ("compute-troubleshooter",) if case == "missing_support" else ("managed-agent",)
    arguments = catalog_inputs(selected)
    write_resources(tmp_path, source_bytes(support=True))
    if case == "missing_core":
        del arguments["sources"][CORE_PATHS[0]]
    elif case == "extra_support":
        arguments["sources"][SUPPORT_PATH] = source_bytes(support=True)[SUPPORT_PATH]
    else:
        del arguments["sources"][SUPPORT_PATH]
    original = catalog._read_agent_catalog_resource
    reads = []

    def read(**kwargs):
        reads.append(kwargs["source_path"])
        return original(**kwargs)

    monkeypatch.setattr(catalog, "_read_agent_catalog_resource", read)
    with pytest.raises(ValueError, match=PREFIX):
        catalog._capture_agent_catalog_resources(
            data=tmp_path,
            sources=arguments["sources"],
            raw_registry=arguments["raw_registry"],
            cancel_event=arguments["cancel_event"],
        )
    assert SUPPORT_PATH not in reads


@pytest.mark.parametrize(
    "case", ["missing", "empty", "oversized", "leaf_symlink", "parent_symlink", "directory", "fifo"]
)
def test_fixed_resource_reads_fail_closed_on_missing_or_unsafe_files(tmp_path, case):
    root = tmp_path / "package"
    root.mkdir()
    target = root / SUPPORT_PATH
    target.parent.mkdir()
    if case == "empty":
        target.write_bytes(b"")
    elif case == "oversized":
        target.write_bytes(b"x" * (LIMIT + 1))
    elif case == "leaf_symlink":
        other = tmp_path / "private-path-sentinel"
        other.write_bytes(b"{}")
        target.symlink_to(other)
    elif case == "parent_symlink":
        target.parent.rmdir()
        other = tmp_path / "elsewhere"
        other.mkdir()
        (other / "catalog.json").write_bytes(b"{}")
        target.parent.symlink_to(other, target_is_directory=True)
    elif case == "directory":
        target.mkdir()
    elif case == "fifo":
        os.mkfifo(target)
    with pytest.raises(ValueError, match=PREFIX) as raised:
        catalog._read_agent_catalog_resource(
            data=root, source_path=SUPPORT_PATH, cancel_event=threading.Event()
        )
    assert "private-path-sentinel" not in "".join(traceback.format_exception(raised.value))


@pytest.mark.parametrize("replacement", ["leaf", "parent"])
def test_resource_replacement_during_read_refuses_and_closes_descriptors(
    tmp_path, monkeypatch, replacement
):
    root = tmp_path / "package"
    write_resources(root, source_bytes(support=True))
    target = root / SUPPORT_PATH
    raw = target.read_bytes()
    original_identity = target.stat()
    original_read, original_open = os.read, os.open
    descriptors = []
    replaced = False

    def open_resource(*args, **kwargs):
        descriptor = original_open(*args, **kwargs)
        descriptors.append(descriptor)
        return descriptor

    def read_resource(descriptor, size):
        nonlocal replaced
        chunk = original_read(descriptor, size)
        observed = os.fstat(descriptor)
        if not replaced and (observed.st_dev, observed.st_ino) == (
            original_identity.st_dev,
            original_identity.st_ino,
        ):
            if replacement == "leaf":
                target.rename(target.with_name("captured-catalog.json"))
            else:
                target.parent.rename(root / "captured-support")
                target.parent.mkdir()
            target.write_bytes(raw)
            replaced = True
        return chunk

    monkeypatch.setattr(catalog.os, "open", open_resource)
    monkeypatch.setattr(catalog.os, "read", read_resource)
    with pytest.raises(ValueError, match=PREFIX):
        catalog._read_agent_catalog_resource(
            data=root, source_path=SUPPORT_PATH, cancel_event=threading.Event()
        )
    assert replaced and descriptors
    for descriptor in descriptors:
        with pytest.raises(OSError) as raised:
            os.fstat(descriptor)
        assert raised.value.errno == errno.EBADF


@pytest.mark.parametrize("boundary", ["snapshot", "capture", "checker", "resource"])
def test_cancellation_is_not_reclassified_as_a_catalog_error(tmp_path, boundary):
    arguments = catalog_inputs()
    event = arguments["cancel_event"]
    event.set()
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        if boundary == "snapshot":
            catalog._snapshot_agent_catalog_inputs(
                raw_agent_catalog_sources_by_path=arguments["sources"],
                raw_registry=arguments["raw_registry"],
                cancel_event=event,
            )
        elif boundary == "capture":
            catalog._capture_agent_catalog_resources(
                data=tmp_path,
                sources=arguments["sources"],
                raw_registry=arguments["raw_registry"],
                cancel_event=event,
            )
        elif boundary == "resource":
            catalog._read_agent_catalog_resource(
                data=tmp_path, source_path=CORE_PATHS[0], cancel_event=event
            )
        else:
            catalog._check_agent_catalog_sources(**arguments)
