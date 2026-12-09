"""Real independently signed bundles compose through actual76 before archive inspection."""

import base64
import builtins
import copy
import dataclasses
import gzip
import inspect
import io
import os
import tarfile
import threading

import pytest
from tests.unit import test_configuration_assembly as assembly_fixtures
from tests.unit.test_configuration_agent_catalog_assembly import _unchecked_arguments
from tests.unit.test_configuration_agent_catalog_sources import HostileBytes, sha
from tests.unit.test_configuration_support_instruction_assembly import ROLE_SKILLS
from tests.unit.test_configuration_support_skill_archives import (
    MIB,
    PREFIX,
    HostileMap,
    archive_bytes,
    entry,
    patch_header,
    tar_bytes,
)
from tests.unit.test_configuration_support_skill_requirement_assembly import (
    reseal_originals,
    skill_candidate,
)
from tests.unit.test_configuration_support_skill_requirements import definition, source_skill

from ai_support import configuration_artifacts as facade
from ai_support.contracts import canonical_json, strict_json

inputs = assembly_fixtures.inputs
native_inputs = assembly_fixtures.native_inputs


def archive_candidate(arguments, requested=None, *, split=False, core=()):
    """Fixture-only real compressed bytes, with both originals independently re-signed."""
    selected, _ = skill_candidate(arguments, requested, core)
    registry = strict_json(arguments["raw_registry"])
    manifest = strict_json(arguments["raw_manifest"])
    template = next(
        row for row in manifest["artifacts"] if row["artifact_id"] == "skill_bundle:aep-skills"
    )
    contents, archives = {}, {}
    for index, row in enumerate(registry["skills"]):
        contents[row["entrypoint"]] = arguments["raw_support_instruction_sources_by_path"][
            row["entrypoint"]
        ]
        notes = "skills/" + row["skill_id"] + "/notes.md"
        contents[notes] = ("additional fixture content for " + row["skill_id"] + "\n").encode()
        row["files"].append({"path": notes, "sha256": sha(contents[notes])})
        row["artifact_id"] = "selected-archive-" + str(index) if split else template["artifact_id"]
    for index, identity in enumerate(sorted({row["artifact_id"] for row in registry["skills"]})):
        paths = sorted(
            {
                file["path"]
                for row in registry["skills"]
                if row["artifact_id"] == identity
                for file in row["files"]
            }
        )
        raw = archive_bytes([entry(path, contents[path]) for path in paths])
        archives[identity] = raw
        carrier = copy.deepcopy(template) if split else template
        carrier.update(artifact_id=identity, digest=sha(raw))
        if split:
            carrier["version"] = "0.0." + str(1000 + index)
            manifest["artifacts"].append(carrier)
        for evidence in carrier["evidence"]:
            evidence["subject_digest"] = carrier["digest"]
        for row in registry["skills"]:
            if row["artifact_id"] == identity:
                row["artifact_digest"] = carrier["digest"]
    arguments["raw_skill_bundle_bytes_by_artifact_id"] = archives
    reseal_originals(arguments, registry, manifest)
    return selected, contents


def resign_archive(arguments, raw, *, registry=None, artifact_id="skill_bundle:aep-skills"):
    """Malformed fixture bytes remain honestly bound by both signed declarations."""
    registry = strict_json(arguments["raw_registry"]) if registry is None else registry
    manifest = strict_json(arguments["raw_manifest"])
    carrier = next(row for row in manifest["artifacts"] if row["artifact_id"] == artifact_id)
    carrier["digest"] = sha(raw)
    for evidence in carrier["evidence"]:
        evidence["subject_digest"] = carrier["digest"]
    for row in registry["skills"]:
        if row["artifact_id"] == artifact_id:
            row["artifact_digest"] = carrier["digest"]
    arguments["raw_skill_bundle_bytes_by_artifact_id"][artifact_id] = raw
    reseal_originals(arguments, registry, manifest)


def observe76(monkeypatch):
    """Completion is recorded only after actual76 returns, never a forged success."""
    completed, verified = [], []
    original = facade.verify_configuration_support_skill_artifact_references
    original_verify = facade._protected_key.verify_blob

    def previous(**kwargs):
        result = original(**kwargs)
        completed.append(result)
        return result

    def verify(**kwargs):
        result = original_verify(**kwargs)
        verified.append(sha(kwargs["raw_blob"]))
        return result

    monkeypatch.setattr(facade, "verify_configuration_support_skill_artifact_references", previous)
    monkeypatch.setattr(facade._protected_key, "verify_blob", verify)
    return completed, verified


@pytest.mark.parametrize("split", [False, True], ids=["shared", "multiple"])
@pytest.mark.parametrize(
    "selected",
    [(), ("code-fixer",), ("code-fixer", "verifier")],
    ids=["core-only", "one-role", "shared-roles"],
)
def test_native_signed_selected_membership_and_complete_files(
    native_inputs, monkeypatch, split, selected
):
    profiles = {
        "code-fixer": ("repository-read", "task-context"),
        "verifier": ("knowledge", "task-context"),
    }
    _, contents = archive_candidate(
        native_inputs,
        {role: profiles[role] for role in selected},
        split=split,
        core=("managed-agent",),
    )
    before = copy.deepcopy(native_inputs)
    completed, verified = observe76(monkeypatch)
    result = facade.verify_configuration_support_skill_archives(
        **native_inputs, cancel_event=threading.Event()
    )
    assert len(completed) == 1 and result.references is completed[0]
    assert verified == [sha(before["raw_revision"]), sha(before["raw_manifest"])]
    originals = result.references.requirements.bindings.instructions.catalogs.references.assembly
    assert (
        originals.configuration.public_key_spki_sha256
        != originals.release.manifest.public_key_spki_sha256
    )
    assert originals.configuration.revision_bytes == before["raw_revision"]
    assert originals.release.manifest.manifest_bytes == before["raw_manifest"]
    observation = result.support_skill_archives
    expected = tuple(sorted(set().union(*(ROLE_SKILLS[role] for role in selected))))
    assert tuple(row.skill_id for row in observation.skills) == expected
    assert observation.selected_support_role_ids == tuple(sorted(selected))
    assert observation.unchecked_core_role_ids == ("managed-agent",)
    assert observation.registry_sha256 == sha(before["raw_registry"])
    assert observation.manifest_sha256 == sha(before["raw_manifest"])
    assert observation.inspected_members == len(contents)
    expected_budget = sum(
        len(raw) + len(gzip.decompress(raw))
        for raw in before["raw_skill_bundle_bytes_by_artifact_id"].values()
    ) + sum(map(len, contents.values()))
    assert observation.budgeted_bytes == expected_budget
    for row in observation.skills:
        paths = tuple(
            sorted(path for path in contents if path.startswith("skills/" + row.skill_id + "/"))
        )
        assert tuple(file.path for file in row.files) == paths
        assert row.artifact_id != row.instruction_artifact_id
        assert row.artifact_digest == sha(
            before["raw_skill_bundle_bytes_by_artifact_id"][row.artifact_id]
        )
        assert row.entrypoint_sha256 == sha(
            before["raw_support_instruction_sources_by_path"][row.entrypoint]
        )
        for file in row.files:
            assert file.sha256 == sha(contents[file.path]) and file.size_bytes == len(
                contents[file.path]
            )
    for value in (
        result,
        observation,
        *observation.skills,
        *observation.bundles,
        *(file for row in observation.skills for file in row.files),
    ):
        assert value.qualified_for_runtime is False and not hasattr(value, "__dict__")
        assert "skills/support-" not in repr(value)
        with pytest.raises(dataclasses.FrozenInstanceError):
            value.qualified_for_runtime = True
        # CPython3.12/3.13 reject init=False replacement with different classes.
        with pytest.raises((TypeError, ValueError), match="init=False"):
            dataclasses.replace(value, qualified_for_runtime=True)
    assert native_inputs == before
    if not selected:
        assert observation.bundles == ()
        assert not (facade.DATA / "support-agent-skills").exists()


@pytest.mark.parametrize(
    "case",
    [
        "missing-file",
        "extra-selected-file",
        "wrong-file-bytes",
        "entrypoint-bytes",
        "directory-for-file",
        "cross-namespace",
        "unsafe-unselected",
        "symlink",
        "pax",
        "duplicate",
        "executable-mode",
        "tar-tail",
        "gzip-second",
        "raw-digest",
        "missing-map",
        "extra-map",
        "oci-profile",
    ],
)
def test_real76_completes_before_new_archive_rejections(native_inputs, monkeypatch, case):
    _, contents = archive_candidate(native_inputs)
    registry = strict_json(native_inputs["raw_registry"])
    selected = registry["skills"][0]
    notes = "skills/" + selected["skill_id"] + "/notes.md"
    members = [entry(path, raw) for path, raw in sorted(contents.items())]
    if case == "missing-file":
        members = [row for row in members if row[0] != notes]
    elif case == "extra-selected-file":
        members.append(entry("skills/" + selected["skill_id"] + "/extra.md", b"undeclared"))
    elif case == "wrong-file-bytes":
        members = [
            entry(path, b"changed" if path == notes else raw) for path, raw in contents.items()
        ]
    elif case == "entrypoint-bytes":
        members = [
            entry(path, b"changed" if path == selected["entrypoint"] else raw)
            for path, raw in contents.items()
        ]
    elif case == "directory-for-file":
        members = [
            entry(path, b"", kind=tarfile.DIRTYPE, mode=0o755)
            if path == notes
            else entry(path, raw)
            for path, raw in contents.items()
        ]
    elif case == "cross-namespace":
        selected["files"].append({"path": "skills/another-role/other.md", "sha256": sha(b"other")})
        members.append(entry("skills/another-role/other.md", b"other"))
    elif case == "unsafe-unselected":
        members.append(entry("../private-escape", b"private-marker"))
    elif case == "symlink":
        members.append(entry("unselected/link", kind=tarfile.SYMTYPE))
    elif case == "duplicate":
        members.append(members[0])
    elif case == "executable-mode":
        members.append(entry("unselected/code", b"opaque", mode=0o755))
    raw = archive_bytes(members)
    if case == "pax":
        raw = gzip.compress(patch_header(tar_bytes(members), 156, tarfile.XHDTYPE), mtime=0)
    elif case == "tar-tail":
        raw = gzip.compress(tar_bytes(members) + b"private-tail", mtime=0)
    elif case == "gzip-second":
        raw += gzip.compress(b"", mtime=0)
    resign_archive(native_inputs, raw, registry=registry)
    if case == "raw-digest":
        native_inputs["raw_skill_bundle_bytes_by_artifact_id"]["skill_bundle:aep-skills"] += (
            b"unbound"
        )
    elif case == "missing-map":
        native_inputs["raw_skill_bundle_bytes_by_artifact_id"].clear()
    elif case == "extra-map":
        native_inputs["raw_skill_bundle_bytes_by_artifact_id"]["unused"] = b"unrequested"
    elif case == "oci-profile":
        manifest = strict_json(native_inputs["raw_manifest"])
        artifact = next(
            row for row in manifest["artifacts"] if row["artifact_id"] == "skill_bundle:aep-skills"
        )
        artifact.update(
            transport="oci",
            digest_kind="oci_manifest",
            repository="registry.example.invalid/aep-skills",
        )
        reseal_originals(native_inputs, registry, manifest)
    completed, verified = observe76(monkeypatch)
    with pytest.raises(ValueError, match=PREFIX) as raised:
        facade.verify_configuration_support_skill_archives(
            **native_inputs, cancel_event=threading.Event()
        )
    assert len(completed) == 1
    assert verified == [sha(native_inputs["raw_revision"]), sha(native_inputs["raw_manifest"])]
    assert "private-marker" not in str(raised.value) and "private-tail" not in str(raised.value)


def test_native_unselected_and_opaque_content_do_not_gain_curated_or_runtime_authority(
    native_inputs,
):
    _, contents = archive_candidate(native_inputs)
    registry = strict_json(native_inputs["raw_registry"])
    first = registry["skills"][0]
    notes = "skills/" + first["skill_id"] + "/notes.md"
    contents[notes] = b"#!/bin/sh\nprintf synthetic\n"
    next(row for row in first["files"] if row["path"] == notes)["sha256"] = sha(contents[notes])
    unused = definition(source_skill("unreached"))
    unused.update(artifact_id="not-supplied-optional", artifact_digest="f" * 64)
    registry["skills"].append(unused)
    members = [entry(path, raw) for path, raw in sorted(contents.items())]
    members.extend(
        [
            entry("skills/unreached/arbitrary.bin", b"unexamined-declaration"),
            entry("README.md", b"bundle metadata"),
        ]
    )
    resign_archive(native_inputs, archive_bytes(members), registry=registry)
    result = facade.verify_configuration_support_skill_archives(
        **native_inputs, cancel_event=threading.Event()
    )
    observed = result.support_skill_archives
    assert len(observed.skills) == len(ROLE_SKILLS["code-fixer"] | ROLE_SKILLS["verifier"])
    assert observed.bundles[0].regular_file_count == len(contents) + 2
    assert observed.qualified_for_runtime is False
    assert not hasattr(observed, "curated_content_verified")
    assert not hasattr(observed, "unselected_file_declarations_verified")


def test_native_identical_compressed_bytes_under_distinct_signed_ids_are_each_inspected(
    native_inputs, monkeypatch
):
    _, contents = archive_candidate(native_inputs, split=True)
    registry, manifest = (
        strict_json(native_inputs["raw_registry"]),
        strict_json(native_inputs["raw_manifest"]),
    )
    raw = archive_bytes([entry(path, value) for path, value in sorted(contents.items())])
    identities = set(native_inputs["raw_skill_bundle_bytes_by_artifact_id"])
    for artifact in manifest["artifacts"]:
        if artifact["artifact_id"] in identities:
            artifact["digest"] = sha(raw)
            for evidence in artifact["evidence"]:
                evidence["subject_digest"] = sha(raw)
    for row in registry["skills"]:
        row["artifact_digest"] = sha(raw)
    native_inputs["raw_skill_bundle_bytes_by_artifact_id"] = {
        identity: raw for identity in identities
    }
    reseal_originals(native_inputs, registry, manifest)
    completed, verified = observe76(monkeypatch)
    result = facade.verify_configuration_support_skill_archives(
        **native_inputs, cancel_event=threading.Event()
    )
    observation = result.support_skill_archives
    assert len(observation.bundles) == len(identities)
    assert observation.inspected_members == len(identities) * len(contents)
    assert observation.budgeted_bytes == len(identities) * (
        len(raw) + len(gzip.decompress(raw)) + sum(map(len, contents.values()))
    )
    assert len(completed) == 1 and result.references is completed[0]
    assert verified == [sha(native_inputs["raw_revision"]), sha(native_inputs["raw_manifest"])]


def test_native_snapshots_forward_exactly_once_and_add_no_io_or_extraction(
    native_inputs, monkeypatch
):
    archive_candidate(native_inputs)
    before = copy.deepcopy(native_inputs)
    event = threading.Event()
    original_snapshot = facade._snapshot_support_skill_archives
    original_previous = facade.verify_configuration_support_skill_artifact_references
    original_check = facade._check_support_skill_archives
    original_verify = facade._protected_key.verify_blob
    snapshots, forwarded, retained, checks, verified = [], [], [], [], []

    def snapshot(raw_registry, raw_skill_bundle_bytes_by_artifact_id, cancel_event):
        assert cancel_event is event
        result = original_snapshot(
            raw_registry, raw_skill_bundle_bytes_by_artifact_id, cancel_event
        )
        snapshots.append(result)
        assert result[0] is raw_registry
        assert result[1] is not raw_skill_bundle_bytes_by_artifact_id
        return result

    def deny(*args, **kwargs):
        pytest.fail("added archive phase attempted I/O or extraction")

    def previous(**kwargs):
        assert len(snapshots) == 1 and kwargs["raw_registry"] is snapshots[0][0]
        assert (
            kwargs["cancel_event"] is event
            and "raw_skill_bundle_bytes_by_artifact_id" not in kwargs
        )
        forwarded.append(copy.deepcopy({k: v for k, v in kwargs.items() if k != "cancel_event"}))
        result = original_previous(**kwargs)
        retained.append(result)
        for path in native_inputs["raw_support_instruction_sources_by_path"]:
            (facade.DATA / "support-agent-skills" / path).write_bytes(b"replacement after76")
        native_inputs["raw_registry"] = b"replacement registry"
        native_inputs["raw_manifest"] = b"replacement manifest"
        native_inputs["raw_skill_bundle_bytes_by_artifact_id"].clear()
        native_inputs["raw_support_instruction_sources_by_path"].clear()
        native_inputs["raw_agent_catalog_sources_by_path"].clear()
        closed.setattr(builtins, "open", deny)
        closed.setattr(io, "open", deny)
        closed.setattr(os, "open", deny)
        closed.setattr(facade, "_schemas", deny)
        closed.setattr(tarfile.TarFile, "extract", deny)
        closed.setattr(tarfile.TarFile, "extractall", deny)
        return result

    def check(**kwargs):
        prior = retained[0]
        assert kwargs["raw_registry"] is snapshots[0][0]
        assert kwargs["raw_skill_bundle_bytes_by_artifact_id"] is snapshots[0][1]
        assert kwargs["artifact_references"] is prior.support_skill_artifact_references
        assert (
            kwargs["manifest"]
            is prior.requirements.bindings.instructions.catalogs.references.assembly.release.manifest
        )
        assert (
            kwargs["instruction_sources"]
            is prior.requirements.bindings.instructions.support_instruction_sources
        )
        checks.append(kwargs)
        return original_check(**kwargs)

    def verify(**kwargs):
        result = original_verify(**kwargs)
        verified.append(sha(kwargs["raw_blob"]))
        return result

    monkeypatch.setattr(facade, "_snapshot_support_skill_archives", snapshot)
    monkeypatch.setattr(facade, "verify_configuration_support_skill_artifact_references", previous)
    monkeypatch.setattr(facade, "_check_support_skill_archives", check)
    monkeypatch.setattr(facade._protected_key, "verify_blob", verify)
    with monkeypatch.context() as closed:
        result = facade.verify_configuration_support_skill_archives(
            **native_inputs, cancel_event=event
        )
    assert len(snapshots) == len(forwarded) == len(retained) == len(checks) == 1
    assert forwarded == [
        {k: v for k, v in before.items() if k != "raw_skill_bundle_bytes_by_artifact_id"}
    ]
    assert result.references is retained[0]
    assert result.support_skill_archives.registry_sha256 == sha(before["raw_registry"])
    assert result.support_skill_archives.manifest_sha256 == sha(before["raw_manifest"])
    assert verified == [sha(before["raw_revision"]), sha(before["raw_manifest"])]


@pytest.mark.parametrize("side", ["configuration", "release"])
def test_original_signature_corruption_cannot_reach_archive_parser(
    native_inputs, monkeypatch, side
):
    archive_candidate(native_inputs)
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
        "_check_support_skill_archives",
        lambda **_: pytest.fail("unverified original reached77"),
    )
    completed, _ = observe76(monkeypatch)
    with pytest.raises((ValueError, RuntimeError)):
        facade.verify_configuration_support_skill_archives(
            **native_inputs, cancel_event=threading.Event()
        )
    assert completed == []


@pytest.mark.parametrize(
    "case", ["empty-files-schema", "entrypoint-declaration76", "missing-artifact76"]
)
def test_earlier_schema_and76_rejections_keep_their_owner(native_inputs, monkeypatch, case):
    archive_candidate(native_inputs)
    registry, manifest = (
        strict_json(native_inputs["raw_registry"]),
        strict_json(native_inputs["raw_manifest"]),
    )
    if case == "empty-files-schema":
        registry["skills"][0]["files"] = []
    elif case == "entrypoint-declaration76":
        registry["skills"][0]["files"][0]["sha256"] = "f" * 64
    else:
        registry["skills"][0]["artifact_id"] = "missing-artifact"
    reseal_originals(native_inputs, registry, manifest)
    monkeypatch.setattr(
        facade,
        "_check_support_skill_archives",
        lambda **_: pytest.fail("earlier failure reached77"),
    )
    completed, _ = observe76(monkeypatch)
    with pytest.raises(ValueError) as raised:
        facade.verify_configuration_support_skill_archives(
            **native_inputs, cancel_event=threading.Event()
        )
    assert completed == []
    assert not str(raised.value).startswith("configuration_support_skill_archives_")


@pytest.mark.parametrize("phase", ["after76", "before-return"])
def test_native_cancellation_brackets_added_archive_work(native_inputs, monkeypatch, phase):
    archive_candidate(native_inputs)
    event = threading.Event()
    name = (
        "verify_configuration_support_skill_artifact_references"
        if phase == "after76"
        else "_check_support_skill_archives"
    )
    original = getattr(facade, name)

    def stop(**kwargs):
        result = original(**kwargs)
        event.set()
        return result

    monkeypatch.setattr(facade, name, stop)
    if phase == "after76":
        monkeypatch.setattr(
            facade,
            "_check_support_skill_archives",
            lambda **_: pytest.fail("cancelled76 reached77"),
        )
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        facade.verify_configuration_support_skill_archives(**native_inputs, cancel_event=event)


@pytest.mark.parametrize(
    "case",
    ["registry-mutable", "registry-hostile", "archive-hostile", "map-hostile", "archive-oversized"],
)
def test_snapshot_failure_happens_before76(inputs, monkeypatch, case):
    arguments = _unchecked_arguments(inputs, {})
    arguments.update(
        raw_support_instruction_sources_by_path={}, raw_skill_bundle_bytes_by_artifact_id={}
    )
    if case == "registry-mutable":
        arguments["raw_registry"] = bytearray(b"{}")
    elif case == "registry-hostile":
        arguments["raw_registry"] = HostileBytes(b"{}")
    elif case == "map-hostile":
        arguments["raw_skill_bundle_bytes_by_artifact_id"] = HostileMap()
    else:
        arguments["raw_skill_bundle_bytes_by_artifact_id"] = {
            "bundle": HostileBytes(b"x") if case == "archive-hostile" else b"x" * (4 * MIB + 1)
        }
    monkeypatch.setattr(
        facade,
        "verify_configuration_support_skill_artifact_references",
        lambda **_: pytest.fail("invalid snapshot reached76"),
    )
    with pytest.raises(ValueError, match=PREFIX):
        facade.verify_configuration_support_skill_archives(
            **arguments, cancel_event=threading.Event()
        )


@pytest.mark.parametrize(
    "field",
    [
        "references",
        "manifest",
        "artifact_references",
        "instruction_sources",
        "limits",
        "artifact_root",
        "preverified",
        "qualified_for_runtime",
    ],
)
def test_public_boundary_adds_only_archive_map_and_no_bypass_or_limit_controls(inputs, field):
    actual = inspect.signature(facade.verify_configuration_support_skill_archives)
    previous = inspect.signature(facade.verify_configuration_support_skill_artifact_references)
    assert {
        key: value
        for key, value in actual.parameters.items()
        if key != "raw_skill_bundle_bytes_by_artifact_id"
    } == previous.parameters
    assert len(actual.parameters) == 27
    assert actual.parameters["raw_global_budget_policy"].default is inspect.Parameter.empty
    assert all(value.kind is inspect.Parameter.KEYWORD_ONLY for value in actual.parameters.values())
    arguments = _unchecked_arguments(inputs, {})
    arguments.update(
        raw_support_instruction_sources_by_path={}, raw_skill_bundle_bytes_by_artifact_id={}
    )
    with pytest.raises(TypeError, match="unexpected keyword"):
        facade.verify_configuration_support_skill_archives(
            **arguments, **{field: object()}, cancel_event=threading.Event()
        )
