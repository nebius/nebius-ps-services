"""Actual77 and both original signatures precede the added curated-content checks."""

import base64
import builtins
import copy
import dataclasses
import inspect
import io
import os
import tarfile
import threading

import pytest
from tests.unit import test_configuration_assembly as assembly_fixtures
from tests.unit.test_configuration_agent_catalog_assembly import _unchecked_arguments
from tests.unit.test_configuration_agent_catalog_sources import HostileBytes, sha
from tests.unit.test_configuration_support_instruction_assembly import (
    DELEGATION,
    ROLE_SKILLS,
    ROOT,
    replace_authenticated_catalog,
)
from tests.unit.test_configuration_support_instruction_sources import write_resources
from tests.unit.test_configuration_support_skill_archives import archive_bytes, entry
from tests.unit.test_configuration_support_skill_content import (
    BAD_TEXT,
    HEADER_CASES,
    MIB,
    PREFIX,
    document,
    header_at_size,
    malformed_document,
)
from tests.unit.test_configuration_support_skill_requirement_assembly import (
    reseal_originals,
    skill_candidate,
)

from ai_support import configuration_artifacts as facade
from ai_support import configuration_support_skill_archives as archive_owner
from ai_support.contracts import canonical_json, strict_json

inputs = assembly_fixtures.inputs
native_inputs = assembly_fixtures.native_inputs


def rebuild(arguments, registry, manifest, contents, *, unselected=()):
    """Fixture preparation only: bind real compressed bytes, then sign both originals."""
    archives = {}
    for identity in sorted({row["artifact_id"] for row in registry["skills"]}):
        paths = sorted(
            {
                file["path"]
                for row in registry["skills"]
                if row["artifact_id"] == identity
                for file in row["files"]
            }
        )
        raw = archive_bytes([entry(path, contents[path]) for path in paths] + list(unselected))
        archives[identity] = raw
        carrier = next(row for row in manifest["artifacts"] if row["artifact_id"] == identity)
        carrier["digest"] = sha(raw)
        for evidence in carrier["evidence"]:
            evidence["subject_digest"] = sha(raw)
        for row in registry["skills"]:
            if row["artifact_id"] == identity:
                row["artifact_digest"] = sha(raw)
    arguments["raw_skill_bundle_bytes_by_artifact_id"] = archives
    reseal_originals(arguments, registry, manifest)


def content_candidate(arguments, requested=None, *, split=False, core=()):
    """All mandatory sources inside selected namespaces, with independent blob carriers."""
    selected, catalogs = skill_candidate(arguments, requested, core)
    registry = strict_json(arguments["raw_registry"])
    manifest = strict_json(arguments["raw_manifest"])
    template = next(
        row for row in manifest["artifacts"] if row["artifact_id"] == "skill_bundle:aep-skills"
    )
    sources = arguments["raw_support_instruction_sources_by_path"]
    carriers = {
        path: next(
            row["artifact_id"]
            for row in manifest["artifacts"]
            if row["digest"] == sha(raw) and row["catalog_id"] == "skill_bundle:aep-skills"
        )
        for path, raw in sources.items()
    }
    contents = {}
    for index, row in enumerate(registry["skills"]):
        paths = sorted(
            path for path in sources if path.startswith("skills/" + row["skill_id"] + "/")
        )
        contents.update({path: sources[path] for path in paths})
        row["files"] = [{"path": path, "sha256": sha(sources[path])} for path in paths]
        identity = "content-bundle-" + str(index) if split else template["artifact_id"]
        row["artifact_id"] = identity
        if split:
            carrier = copy.deepcopy(template)
            carrier.update(artifact_id=identity, version="0.0." + str(1200 + index))
            manifest["artifacts"].append(carrier)
    rebuild(arguments, registry, manifest, contents)
    return selected, contents, catalogs, carriers


def replace_instruction(arguments, contents, carriers, path, raw):
    """Update explicit disposable package, blob carrier, typed files and archive before call."""
    registry, manifest = (
        strict_json(arguments["raw_registry"]),
        strict_json(arguments["raw_manifest"]),
    )
    arguments["raw_support_instruction_sources_by_path"][path] = raw
    write_resources(facade.DATA, {path: raw})
    carrier = next(row for row in manifest["artifacts"] if row["artifact_id"] == carriers[path])
    carrier["digest"] = sha(raw)
    for evidence in carrier["evidence"]:
        evidence["subject_digest"] = sha(raw)
    if path in contents:
        contents[path] = raw
    for skill in registry["skills"]:
        for file in skill["files"]:
            if file["path"] == path:
                file["sha256"] = sha(raw)
    rebuild(arguments, registry, manifest, contents)


def add_required_reference(arguments, contents, catalogs, carriers, path, raw, *, archived):
    registry, manifest = (
        strict_json(arguments["raw_registry"]),
        strict_json(arguments["raw_manifest"]),
    )
    support = strict_json(
        arguments["raw_agent_catalog_sources_by_path"]["support-agent-skills/catalog.json"]
    )
    next(row for row in support["roles"] if row["role_id"] == "code-fixer")[
        "required_references"
    ].append(path)
    replace_authenticated_catalog(
        arguments, manifest, catalogs, "support-agent-skills/catalog.json", support
    )
    carrier = copy.deepcopy(
        next(row for row in manifest["artifacts"] if row["artifact_id"] in carriers.values())
    )
    carrier.update(artifact_id="additional-reference-blob", version="0.0.1900", digest=sha(raw))
    for evidence in carrier["evidence"]:
        evidence["subject_digest"] = sha(raw)
    manifest["artifacts"].append(carrier)
    carriers[path] = carrier["artifact_id"]
    arguments["raw_support_instruction_sources_by_path"][path] = raw
    write_resources(facade.DATA, {path: raw})
    if archived:
        contents[path] = raw
        next(row for row in registry["skills"] if row["skill_id"] == path.split("/")[1])[
            "files"
        ].append({"path": path, "sha256": sha(raw)})
    rebuild(arguments, registry, manifest, contents)


def observe77(monkeypatch):
    """Record completed real product work; neither wrapper supplies a result."""
    completed, verified = [], []
    original, verify_blob = (
        facade.verify_configuration_support_skill_archives,
        facade._protected_key.verify_blob,
    )

    def previous(**kwargs):
        result = original(**kwargs)
        completed.append(result)
        return result

    def verify(**kwargs):
        result = verify_blob(**kwargs)
        verified.append(sha(kwargs["raw_blob"]))
        return result

    monkeypatch.setattr(facade, "verify_configuration_support_skill_archives", previous)
    monkeypatch.setattr(facade._protected_key, "verify_blob", verify)
    return completed, verified


def assert_authentication(arguments, completed, verified):
    assert len(completed) == 1
    assert verified == [sha(arguments["raw_revision"]), sha(arguments["raw_manifest"])]
    original = completed[
        0
    ].references.requirements.bindings.instructions.catalogs.references.assembly
    assert (
        original.configuration.public_key_spki_sha256
        != original.release.manifest.public_key_spki_sha256
    )
    assert original.configuration.revision_bytes == arguments["raw_revision"]
    assert original.release.manifest.manifest_bytes == arguments["raw_manifest"]


@pytest.mark.parametrize("split", [False, True], ids=["shared-bundle", "separate-bundles"])
@pytest.mark.parametrize(
    "selected",
    [(), ("code-fixer",), ("code-fixer", "verifier")],
    ids=["core", "one-role", "shared-skills"],
)
def test_native_complete_mandatory_content_is_bound_without_runtime_authority(
    native_inputs, monkeypatch, split, selected
):
    profiles = {
        "code-fixer": ("repository-read", "task-context"),
        "verifier": ("knowledge", "task-context"),
    }
    _, contents, _, carriers = content_candidate(
        native_inputs,
        {role: profiles[role] for role in selected},
        split=split,
        core=("managed-agent",),
    )
    before = copy.deepcopy(native_inputs)
    completed, verified = observe77(monkeypatch)
    result = facade.verify_configuration_support_skill_content(
        **native_inputs, cancel_event=threading.Event()
    )
    assert_authentication(before, completed, verified)
    assert result.archives is completed[0]
    value = result.support_skill_content
    expected = tuple(sorted(set().union(*(ROLE_SKILLS[role] for role in selected))))
    assert tuple(row.skill_id for row in value.skills) == expected
    assert value.selected_support_role_ids == tuple(sorted(selected))
    assert value.unchecked_core_role_ids == ("managed-agent",)
    assert value.unarchived_required_reference_paths == ()
    assert value.registry_sha256 == sha(before["raw_registry"])
    assert value.manifest_sha256 == sha(before["raw_manifest"])
    assert value.profile_id == "curated-mandatory-markdown-v1"
    assert {file.path for row in value.skills for file in row.files} == set(contents)
    if selected:
        assert DELEGATION in contents
    for row in value.skills:
        assert row.native_name == row.skill_id and row.version == "9.7.2"
        assert row.description.strip() and row.entrypoint == "skills/" + row.skill_id + "/SKILL.md"
        for file in row.files:
            assert file.sha256 == sha(contents[file.path]) and file.size_bytes == len(
                contents[file.path]
            )
            assert file.instruction_artifact_id == carriers[file.path] != row.artifact_id
    for observed in (
        result,
        value,
        *value.skills,
        *(file for row in value.skills for file in row.files),
    ):
        assert observed.qualified_for_runtime is False and not hasattr(observed, "__dict__")
        assert "support-code-fix" not in repr(observed)
        with pytest.raises(dataclasses.FrozenInstanceError):
            observed.qualified_for_runtime = True
        # Supported CPython3.12/3.13 differ in init=False refusal class.
        with pytest.raises((TypeError, ValueError), match="init=False"):
            dataclasses.replace(observed, qualified_for_runtime=True)
    assert native_inputs == before
    if not selected:
        assert not (facade.DATA / "support-agent-skills").exists()


@pytest.mark.parametrize("case", HEADER_CASES)
def test_native77_completes_before_canonical_header_rejection(native_inputs, monkeypatch, case):
    _, contents, _, carriers = content_candidate(native_inputs)
    path = "skills/support-code-fix/SKILL.md"
    replace_instruction(
        native_inputs, contents, carriers, path, malformed_document(case, "support-code-fix")
    )
    completed, verified = observe77(monkeypatch)
    with pytest.raises(ValueError, match=PREFIX):
        facade.verify_configuration_support_skill_content(
            **native_inputs, cancel_event=threading.Event()
        )
    assert_authentication(native_inputs, completed, verified)


@pytest.mark.parametrize(
    "raw", BAD_TEXT[1:], ids=["utf8", "bom", "shebang", "nul", "c0", "del", "c1"]
)
def test_native77_completes_before_selected_reference_text_rejection(
    native_inputs, monkeypatch, raw
):
    _, contents, _, carriers = content_candidate(native_inputs)
    replace_instruction(native_inputs, contents, carriers, DELEGATION, raw)
    completed, verified = observe77(monkeypatch)
    with pytest.raises(ValueError, match=PREFIX):
        facade.verify_configuration_support_skill_content(
            **native_inputs, cancel_event=threading.Event()
        )
    assert_authentication(native_inputs, completed, verified)


@pytest.mark.parametrize(
    "case", ["extra-reviewed-looking", "extra-shebang", "missing-reference", "unsupported-category"]
)
def test_native77_completes_before_exact_reviewed_closure_rejection(
    native_inputs, monkeypatch, case
):
    _, contents, catalogs, carriers = content_candidate(native_inputs)
    if case == "unsupported-category":
        add_required_reference(
            native_inputs,
            contents,
            catalogs,
            carriers,
            "skills/support-code-fix/assets/example.md",
            b"# Reviewed bytes\n",
            archived=True,
        )
    else:
        registry, manifest = (
            strict_json(native_inputs["raw_registry"]),
            strict_json(native_inputs["raw_manifest"]),
        )
        if case == "missing-reference":
            selected = next(
                row for row in registry["skills"] if row["skill_id"] == "support-orchestration"
            )
            selected["files"] = [row for row in selected["files"] if row["path"] != DELEGATION]
            del contents[DELEGATION]
        else:
            selected = registry["skills"][0]
            path = "skills/" + selected["skill_id"] + "/references/extra.md"
            contents[path] = (
                b"#!/bin/sh\nopaque\n" if case == "extra-shebang" else b"# Unretained prose\n"
            )
            selected["files"].append({"path": path, "sha256": sha(contents[path])})
        rebuild(native_inputs, registry, manifest, contents)
    completed, verified = observe77(monkeypatch)
    with pytest.raises(ValueError, match=PREFIX):
        facade.verify_configuration_support_skill_content(
            **native_inputs, cancel_event=threading.Event()
        )
    assert_authentication(native_inputs, completed, verified)


def test_native_reference_only_owner_is_retained_explicitly_without_archive_membership(
    native_inputs, monkeypatch
):
    _, contents, catalogs, carriers = content_candidate(native_inputs)
    path = "skills/support-general-troubleshooting/references/general.md"
    raw = (ROOT / "docs/contracts/support-agent-skills" / path).read_bytes()
    add_required_reference(native_inputs, contents, catalogs, carriers, path, raw, archived=False)
    completed, verified = observe77(monkeypatch)
    result = facade.verify_configuration_support_skill_content(
        **native_inputs, cancel_event=threading.Event()
    )
    assert_authentication(native_inputs, completed, verified)
    assert result.support_skill_content.unarchived_required_reference_paths == (path,)
    assert all(
        row.skill_id != "support-general-troubleshooting"
        for row in result.support_skill_content.skills
    )
    assert all(
        file.path != path for row in result.support_skill_content.skills for file in row.files
    )
    retained = (
        result.archives.references.requirements.bindings.instructions.support_instruction_sources
    )
    source = next(row for row in retained.sources if row.source_path == path)
    assert source.source_bytes == raw and source.artifact_id == carriers[path]


@pytest.mark.parametrize(
    "case",
    [
        "closing-lf",
        "blank-line",
        "code-example",
        "header8192",
        "opaque-version",
        "whitespace-version",
        "unicode-version512",
        "unselected-content",
    ],
)
def test_native_positive_profile_edges_preserve_exact_evidence(native_inputs, monkeypatch, case):
    _, contents, _, carriers = content_candidate(native_inputs)
    path, identity = "skills/support-code-fix/SKILL.md", "support-code-fix"
    expected_description = None
    if case in ("closing-lf", "blank-line", "code-example", "header8192"):
        if case == "header8192":
            raw, expected_description = header_at_size(identity, 8192)
        else:
            body = (
                b"# Body\n```sh\n#!/bin/sh\ncommand --example\n```\n"
                if case == "code-example"
                else b"# Body\n"
            )
            raw = document(identity, body=body, blank=case == "blank-line")
        replace_instruction(native_inputs, contents, carriers, path, raw)
    else:
        registry, manifest = (
            strict_json(native_inputs["raw_registry"]),
            strict_json(native_inputs["raw_manifest"]),
        )
        if case == "unselected-content":
            rebuild(
                native_inputs,
                registry,
                manifest,
                contents,
                unselected=(entry("skills/not-selected/opaque.bin", b"\xff\x00#!/bin/sh\n"),),
            )
        else:
            version = {
                "opaque-version": "release/09+opaque",
                "whitespace-version": " ",
                "unicode-version512": "\u00e9" * 512,
            }[case]
            next(row for row in registry["skills"] if row["skill_id"] == identity)["version"] = (
                version
            )
            reseal_originals(native_inputs, registry, manifest)
    completed, verified = observe77(monkeypatch)
    result = facade.verify_configuration_support_skill_content(
        **native_inputs, cancel_event=threading.Event()
    )
    assert_authentication(native_inputs, completed, verified)
    selected = next(row for row in result.support_skill_content.skills if row.skill_id == identity)
    if expected_description is not None:
        assert selected.description == expected_description
    if "version" in case:
        assert selected.version == version
    assert {file.path for row in result.support_skill_content.skills for file in row.files} == set(
        contents
    )
    assert result.support_skill_content.qualified_for_runtime is False


@pytest.mark.parametrize("case", ["header8193", "nul-version"])
def test_native_new_limits_reject_only_after77(native_inputs, monkeypatch, case):
    _, contents, _, carriers = content_candidate(native_inputs)
    if case == "header8193":
        raw, _ = header_at_size("support-code-fix", 8193)
        replace_instruction(
            native_inputs, contents, carriers, "skills/support-code-fix/SKILL.md", raw
        )
    else:
        registry, manifest = (
            strict_json(native_inputs["raw_registry"]),
            strict_json(native_inputs["raw_manifest"]),
        )
        registry["skills"][0]["version"] = "label\x00suffix"
        reseal_originals(native_inputs, registry, manifest)
    completed, verified = observe77(monkeypatch)
    with pytest.raises(ValueError, match=PREFIX):
        facade.verify_configuration_support_skill_content(
            **native_inputs, cancel_event=threading.Event()
        )
    assert_authentication(native_inputs, completed, verified)


def test_native_captured77_result_is_stable_under_caller_and_package_replacement_without_added_io(
    native_inputs, monkeypatch
):
    content_candidate(native_inputs)
    before, event = copy.deepcopy(native_inputs), threading.Event()
    completed, verified = observe77(monkeypatch)
    original_snapshot = facade._snapshot_support_skill_content
    original_previous = facade.verify_configuration_support_skill_archives
    original_check = facade._check_support_skill_content
    snapshots, forwarded, retained, checked = [], [], [], []

    def snapshot(raw_registry, cancel_event):
        assert cancel_event is event
        value = original_snapshot(raw_registry, cancel_event)
        snapshots.append(value)
        return value

    def deny(*args, **kwargs):
        pytest.fail("content phase attempted new I/O or archive parsing")

    def previous(**kwargs):
        assert len(snapshots) == 1 and kwargs["raw_registry"] is snapshots[0]
        assert kwargs["cancel_event"] is event
        forwarded.append(copy.deepcopy({k: v for k, v in kwargs.items() if k != "cancel_event"}))
        result = original_previous(**kwargs)
        retained.append(result)
        for path in native_inputs["raw_support_instruction_sources_by_path"]:
            (facade.DATA / "support-agent-skills" / path).write_bytes(b"replacement after77")
        native_inputs["raw_registry"] = b"replacement registry"
        native_inputs["raw_manifest"] = b"replacement manifest"
        for key in (
            "raw_support_instruction_sources_by_path",
            "raw_agent_catalog_sources_by_path",
            "raw_skill_bundle_bytes_by_artifact_id",
        ):
            native_inputs[key].clear()
        for module, name in (
            (builtins, "open"),
            (io, "open"),
            (os, "open"),
            (archive_owner, "_inspect_archive"),
            (tarfile, "open"),
            (facade, "_schemas"),
        ):
            closed.setattr(module, name, deny)
        return result

    def inspect_content(**kwargs):
        prior = retained[0]
        instructions = prior.references.requirements.bindings.instructions
        assert kwargs["archives"] is prior.support_skill_archives
        assert kwargs["instruction_sources"] is instructions.support_instruction_sources
        assert kwargs["manifest"] is instructions.catalogs.references.assembly.release.manifest
        assert kwargs["raw_registry"] is snapshots[0] and kwargs["cancel_event"] is event
        checked.append(kwargs)
        return original_check(**kwargs)

    monkeypatch.setattr(facade, "_snapshot_support_skill_content", snapshot)
    monkeypatch.setattr(facade, "verify_configuration_support_skill_archives", previous)
    monkeypatch.setattr(facade, "_check_support_skill_content", inspect_content)
    with monkeypatch.context() as closed:
        result = facade.verify_configuration_support_skill_content(
            **native_inputs, cancel_event=event
        )
    assert len(snapshots) == len(forwarded) == len(retained) == len(checked) == 1
    assert forwarded == [before] and result.archives is retained[0]
    assert_authentication(before, completed, verified)
    assert result.support_skill_content.registry_sha256 == sha(before["raw_registry"])
    assert result.support_skill_content.manifest_sha256 == sha(before["raw_manifest"])


@pytest.mark.parametrize("phase", ["after77", "before-return"])
def test_native_cancellation_brackets_content_without_publishing_success(
    native_inputs, monkeypatch, phase
):
    content_candidate(native_inputs)
    event = threading.Event()
    completed, verified = observe77(monkeypatch)
    name = (
        "verify_configuration_support_skill_archives"
        if phase == "after77"
        else "_check_support_skill_content"
    )
    original = getattr(facade, name)
    stopped = []

    def stop(**kwargs):
        result = original(**kwargs)
        stopped.append(result)
        event.set()
        return result

    monkeypatch.setattr(facade, name, stop)
    if phase == "after77":
        monkeypatch.setattr(
            facade, "_check_support_skill_content", lambda **_: pytest.fail("cancelled77 reached78")
        )
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        facade.verify_configuration_support_skill_content(**native_inputs, cancel_event=event)
    assert len(stopped) == 1
    assert_authentication(native_inputs, completed, verified)


@pytest.mark.parametrize("side", ["configuration", "release"])
def test_original_signature_corruption_cannot_reach_content_checker(
    native_inputs, monkeypatch, side
):
    content_candidate(native_inputs)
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
        "_check_support_skill_content",
        lambda **_: pytest.fail("unverified input reached78"),
    )
    completed, _ = observe77(monkeypatch)
    with pytest.raises((ValueError, RuntimeError)):
        facade.verify_configuration_support_skill_content(
            **native_inputs, cancel_event=threading.Event()
        )
    assert completed == []


@pytest.mark.parametrize("case", ["empty-source73", "source-over1mib73", "version513-schema"])
def test_earlier_owner_limits_are_not_mislabeled_as_content_evidence(
    native_inputs, monkeypatch, case
):
    _, contents, _, carriers = content_candidate(native_inputs)
    if case == "version513-schema":
        registry, manifest = (
            strict_json(native_inputs["raw_registry"]),
            strict_json(native_inputs["raw_manifest"]),
        )
        registry["skills"][0]["version"] = "a" * 513
        reseal_originals(native_inputs, registry, manifest)
    else:
        replace_instruction(
            native_inputs,
            contents,
            carriers,
            DELEGATION,
            b"" if case == "empty-source73" else b"x" * (MIB + 1),
        )
    monkeypatch.setattr(
        facade,
        "_check_support_skill_content",
        lambda **_: pytest.fail("earlier rejection reached78"),
    )
    completed, _ = observe77(monkeypatch)
    with pytest.raises(ValueError) as caught:
        facade.verify_configuration_support_skill_content(
            **native_inputs, cancel_event=threading.Event()
        )
    assert completed == [] and not str(caught.value).startswith(
        "configuration_support_skill_content_"
    )


@pytest.mark.parametrize(
    "raw",
    [bytearray(b"{}"), HostileBytes(b"{}"), b"x" * (MIB + 1)],
    ids=["mutable", "hostile", "oversized"],
)
def test_registry_capture_rejects_before_any_previous_owner(inputs, monkeypatch, raw):
    arguments = _unchecked_arguments(inputs, {})
    arguments.update(
        raw_support_instruction_sources_by_path={},
        raw_skill_bundle_bytes_by_artifact_id={},
        raw_registry=raw,
    )
    monkeypatch.setattr(
        facade,
        "verify_configuration_support_skill_archives",
        lambda **_: pytest.fail("invalid snapshot reached77"),
    )
    with pytest.raises(ValueError, match=PREFIX):
        facade.verify_configuration_support_skill_content(
            **arguments, cancel_event=threading.Event()
        )


@pytest.mark.parametrize(
    "field",
    [
        "archives",
        "manifest",
        "instruction_sources",
        "preverified",
        "limits",
        "artifact_root",
        "qualified_for_runtime",
    ],
)
def test_public_signature_retains_original_arguments_and_has_no_authority_shortcut(inputs, field):
    actual = inspect.signature(facade.verify_configuration_support_skill_content)
    previous = inspect.signature(facade.verify_configuration_support_skill_archives)
    assert actual.parameters == previous.parameters and len(actual.parameters) == 27
    assert actual.parameters["raw_global_budget_policy"].default is inspect.Parameter.empty
    assert all(row.kind is inspect.Parameter.KEYWORD_ONLY for row in actual.parameters.values())
    arguments = _unchecked_arguments(inputs, {})
    arguments.update(
        raw_support_instruction_sources_by_path={}, raw_skill_bundle_bytes_by_artifact_id={}
    )
    with pytest.raises(TypeError, match="unexpected keyword"):
        facade.verify_configuration_support_skill_content(
            **arguments, **{field: object()}, cancel_event=threading.Event()
        )
