"""Constructed archive observations are defensive controls, not authentication proof."""

import copy
import dataclasses
import gzip
import tarfile
import threading
import traceback

import pytest
from tests.unit.test_configuration_agent_catalog_sources import HostileBytes, sha
from tests.unit.test_configuration_support_role_bindings import encoded
from tests.unit.test_configuration_support_skill_artifact_references import (
    candidate as reference_candidate,
)

from ai_support import configuration_support_skill_archives as owner
from ai_support.configuration_support_skill_artifact_references import (
    _SupportSkillArtifactReference,
    _SupportSkillArtifactReferences,
)
from ai_support.contracts import strict_json

MIB = 1024 * 1024
PREFIX = r"^configuration_support_skill_archives_[a-z_]+$"


def entry(path, content=b"", *, mode=0o644, kind=tarfile.REGTYPE):
    return path, content, mode, kind


def tar_bytes(entries):
    """Use stdlib USTAR encoding, explicit payload padding and a complete terminator."""
    chunks = []
    for path, content, mode, kind in entries:
        info = tarfile.TarInfo(path)
        info.mode, info.type, info.size = mode, kind, len(content)
        info.uid = info.gid = info.mtime = 0
        chunks.extend(
            (
                info.tobuf(format=tarfile.USTAR_FORMAT, encoding="ascii"),
                content,
                bytes((-len(content)) % 512),
            )
        )
    return b"".join(chunks) + bytes(1024)


def archive_bytes(entries):
    return gzip.compress(tar_bytes(entries), mtime=0)


def patch_header(raw, offset, value, *, checksum=True):
    result = bytearray(raw)
    result[offset : offset + len(value)] = value
    if checksum:
        result[148:156] = b" " * 8
        result[148:156] = f"{sum(result[:512]):06o}\0 ".encode()
    return bytes(result)


def bind_documents(arguments, registry, manifest):
    raw_registry, raw_manifest = encoded(registry), encoded(manifest)
    arguments["raw_registry"] = raw_registry
    arguments["manifest"] = dataclasses.replace(
        arguments["manifest"], manifest_bytes=raw_manifest, manifest_sha256=sha(raw_manifest)
    )
    arguments["artifact_references"] = dataclasses.replace(
        arguments["artifact_references"],
        registry_sha256=sha(raw_registry),
        manifest_sha256=sha(raw_manifest),
    )


def replace_bundle(arguments, compressed, artifact_id="bundle"):
    """Retain internally consistent fabricated digests; this does not sign anything."""
    registry = strict_json(arguments["raw_registry"])
    manifest = strict_json(arguments["manifest"].manifest_bytes)
    digest = sha(compressed)
    arguments["raw_skill_bundle_bytes_by_artifact_id"][artifact_id] = compressed
    next(row for row in manifest["artifacts"] if row["artifact_id"] == artifact_id)["digest"] = (
        digest
    )
    for row in registry["skills"]:
        if row["artifact_id"] == artifact_id:
            row["artifact_digest"] = digest
    old = arguments["artifact_references"]
    arguments["artifact_references"] = dataclasses.replace(
        old,
        skills=tuple(
            dataclasses.replace(row, artifact_digest=digest)
            if row.artifact_id == artifact_id
            else row
            for row in old.skills
        ),
    )
    bind_documents(arguments, registry, manifest)


def candidate(*, split=False):
    """Explicit file expectations and private76 records, without invoking76 or77."""
    prior = reference_candidate()
    registry = strict_json(prior["raw_registry"])
    sources = {row.source_path: row for row in prior["instruction_sources"].sources}
    contents = {path: row.source_bytes for path, row in sources.items()}
    contents["skills/alpha/notes.md"] = b"additional declared content\n"
    registry["skills"][0]["files"].append(
        {"path": "skills/alpha/notes.md", "sha256": sha(contents["skills/alpha/notes.md"])}
    )
    archives, artifacts, observations = {}, [], []
    for row in registry["skills"]:
        row["artifact_id"] = "bundle-" + row["skill_id"] if split else "bundle"
    for identity in sorted({row["artifact_id"] for row in registry["skills"]}):
        paths = sorted(
            {
                file["path"]
                for row in registry["skills"]
                if row["artifact_id"] == identity
                for file in row["files"]
            }
        )
        compressed = archive_bytes([entry(path, contents[path]) for path in paths])
        archives[identity] = compressed
        artifacts.append(
            dict(
                artifact_id=identity,
                digest=sha(compressed),
                kind="skill_bundle",
                catalog_id="skill_bundle:aep-skills",
                origin="first_party",
                transport="https",
                digest_kind="blob",
            )
        )
    for row in registry["skills"]:
        row["artifact_digest"] = sha(archives[row["artifact_id"]])
        source = sources[row["entrypoint"]]
        observations.append(
            _SupportSkillArtifactReference(
                row["skill_id"],
                row["artifact_id"],
                row["artifact_digest"],
                row["entrypoint"],
                sha(source.source_bytes),
                source.artifact_id,
            )
        )
    arguments = dict(
        raw_registry=prior["raw_registry"],
        raw_skill_bundle_bytes_by_artifact_id=archives,
        manifest=prior["manifest"],
        artifact_references=_SupportSkillArtifactReferences(
            tuple(observations), ("role-a", "role-b"), ("managed-agent",), "a" * 64, "b" * 64
        ),
        instruction_sources=prior["instruction_sources"],
        cancel_event=threading.Event(),
    )
    bind_documents(arguments, registry, {"artifacts": artifacts})
    return arguments, contents


def check(arguments):
    return owner._check_support_skill_archives(**arguments)


@pytest.mark.parametrize("split", [False, True], ids=["shared-bundle", "multiple-bundles"])
def test_complete_selected_files_are_hashed_once_per_bundle_and_remain_unqualified(split):
    arguments, contents = candidate(split=split)
    before = copy.deepcopy(
        {key: value for key, value in arguments.items() if key != "cancel_event"}
    )
    result = check(arguments)
    assert tuple(row.skill_id for row in result.skills) == ("alpha", "beta", "common")
    assert result.selected_support_role_ids == ("role-a", "role-b")
    assert result.unchecked_core_role_ids == ("managed-agent",)
    assert tuple(row.artifact_id for row in result.bundles) == tuple(
        sorted(arguments["raw_skill_bundle_bytes_by_artifact_id"])
    )
    expected_budget = sum(
        len(raw) + len(gzip.decompress(raw))
        for raw in arguments["raw_skill_bundle_bytes_by_artifact_id"].values()
    ) + sum(map(len, contents.values()))
    assert result.budgeted_bytes == expected_budget
    assert result.inspected_members == len(contents)
    all_values = [result, *result.skills, *result.bundles]
    for skill in result.skills:
        expected = tuple(
            sorted(path for path in contents if path.startswith("skills/" + skill.skill_id + "/"))
        )
        assert tuple(file.path for file in skill.files) == expected
        assert skill.entrypoint == "skills/" + skill.skill_id + "/SKILL.md"
        assert skill.entrypoint_sha256 == sha(contents[skill.entrypoint])
        assert skill.instruction_artifact_id == "instruction-" + skill.skill_id
        assert skill.instruction_artifact_id != skill.artifact_id
        for file in skill.files:
            assert file.sha256 == sha(contents[file.path]) and file.size_bytes == len(
                contents[file.path]
            )
        all_values.extend(skill.files)
    for bundle in result.bundles:
        raw = arguments["raw_skill_bundle_bytes_by_artifact_id"][bundle.artifact_id]
        assert bundle.artifact_digest == sha(raw)
        assert bundle.compressed_bytes == len(raw) and bundle.expanded_bytes == len(
            gzip.decompress(raw)
        )
        expected_skills = tuple(
            row.skill_id for row in result.skills if row.artifact_id == bundle.artifact_id
        )
        assert bundle.selected_skill_ids == expected_skills
        assert bundle.regular_file_count == sum(
            len(row.files) for row in result.skills if row.artifact_id == bundle.artifact_id
        )
        assert bundle.directory_count == 0
    for value in all_values:
        assert value.qualified_for_runtime is False and not hasattr(value, "__dict__")
        assert "skills/alpha" not in repr(value)
        with pytest.raises(dataclasses.FrozenInstanceError):
            value.qualified_for_runtime = True
        # Supported CPython3.12/3.13 differ in the init=False refusal class.
        with pytest.raises((TypeError, ValueError), match="init=False"):
            dataclasses.replace(value, qualified_for_runtime=True)
    assert before == {key: value for key, value in arguments.items() if key != "cancel_event"}


@pytest.mark.parametrize("core", [(), ("managed-agent",)], ids=["empty", "core-only"])
def test_empty_selection_has_no_archive_work_and_requires_empty_map(core, monkeypatch):
    arguments, _ = candidate()
    arguments["artifact_references"] = dataclasses.replace(
        arguments["artifact_references"],
        skills=(),
        selected_support_role_ids=(),
        unchecked_core_role_ids=core,
    )
    arguments["instruction_sources"] = dataclasses.replace(
        arguments["instruction_sources"],
        sources=(),
        selected_support_role_ids=(),
        required_skill_ids=(),
    )
    arguments["raw_skill_bundle_bytes_by_artifact_id"] = {}
    bind_documents(arguments, {}, {})
    monkeypatch.setattr(
        owner,
        "tar_members",
        lambda *args, **kwargs: pytest.fail("empty selection inspected an archive"),
    )
    result = check(arguments)
    assert result.skills == result.bundles == result.selected_support_role_ids == ()
    assert result.unchecked_core_role_ids == core
    assert result.budgeted_bytes == result.inspected_members == 0
    arguments["raw_skill_bundle_bytes_by_artifact_id"] = {"unused": b"x"}
    with pytest.raises(ValueError, match=PREFIX):
        check(arguments)


class HostileMap(dict):
    def items(self):
        raise AssertionError("map subclass must not be iterated")


@pytest.mark.parametrize(
    "case",
    [
        "registry-empty",
        "registry-mutable",
        "registry-hostile",
        "registry-large",
        "map-subclass",
        "map-list",
        "value-mutable",
        "value-hostile",
        "value-empty",
        "value-large",
        "id-empty",
        "id-nul",
        "id-surrogate",
        "id-large",
        "map-count",
        "total-bytes",
    ],
)
def test_snapshot_rejects_nonconcrete_unbounded_inputs_without_conversion(case):
    registry, mapping = b"{}", {"bundle": b"x"}
    if case.startswith("registry-"):
        registry = {
            "registry-empty": b"",
            "registry-mutable": bytearray(b"{}"),
            "registry-hostile": HostileBytes(b"{}"),
            "registry-large": b"x" * (MIB + 1),
        }[case]
    elif case == "map-subclass":
        mapping = HostileMap(mapping)
    elif case == "map-list":
        mapping = []
    elif case.startswith("value-"):
        mapping["bundle"] = {
            "value-mutable": bytearray(b"x"),
            "value-hostile": HostileBytes(b"x"),
            "value-empty": b"",
            "value-large": b"x" * (4 * MIB + 1),
        }[case]
    elif case.startswith("id-"):
        identity = {
            "id-empty": "",
            "id-nul": "a\x00b",
            "id-surrogate": "\ud800",
            "id-large": "é" * 513,
        }[case]
        mapping = {identity: b"x"}
    elif case == "map-count":
        mapping = {"bundle-" + str(i): b"x" for i in range(65)}
    else:
        mapping = {"a": b"x" * (4 * MIB), "b": b"x" * (4 * MIB), "c": b"x"}
    with pytest.raises(ValueError, match=PREFIX):
        owner._snapshot_support_skill_archives(registry, mapping, threading.Event())


@pytest.mark.parametrize(
    "case",
    [
        "registry-limit",
        "single-compressed-limit",
        "aggregate-compressed-limit",
        "map-count-limit",
        "unicode-id-limit",
    ],
)
def test_snapshot_exact_bounds_detach_map_and_preserve_immutable_values(case):
    raw, mapping = b"{}", {"bundle": b"x"}
    if case == "registry-limit":
        raw = b"x" * MIB
    elif case == "single-compressed-limit":
        mapping["bundle"] = b"x" * (4 * MIB)
    elif case == "aggregate-compressed-limit":
        mapping = {"a": b"x" * (4 * MIB), "b": b"y" * (4 * MIB)}
    elif case == "map-count-limit":
        mapping = {"bundle-" + str(i): b"x" for i in range(64)}
    else:
        mapping = {"é" * 512: b"x"}
    before = dict(mapping)
    registry, captured = owner._snapshot_support_skill_archives(raw, mapping, threading.Event())
    assert registry is raw and type(captured) is dict and captured is not mapping
    assert all(captured[key] is value for key, value in before.items())
    mapping.clear()
    assert captured == before


@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "extra",
        "raw-digest",
        "typed-digest",
        "retained-digest",
        "registry-join",
        "manifest-join",
        "retained-manifest-join",
        "role-set",
        "skill-set",
        "duplicate-skill",
        "duplicate-source",
        "source-carrier",
        "source-bytes",
    ],
)
def test_defensive_retained_and_caller_identity_inconsistencies(case):
    arguments, _ = candidate()
    refs = arguments["artifact_references"]
    if case in {"missing", "extra", "raw-digest"}:
        mapping = arguments["raw_skill_bundle_bytes_by_artifact_id"]
        if case == "missing":
            mapping.clear()
        elif case == "extra":
            mapping["unused"] = b"unrequested"
        else:
            mapping["bundle"] += b"unbound"
    elif case in {"typed-digest", "retained-digest"}:
        if case == "typed-digest":
            registry = strict_json(arguments["raw_registry"])
            registry["skills"][0]["artifact_digest"] = "f" * 64
            bind_documents(arguments, registry, strict_json(arguments["manifest"].manifest_bytes))
        else:
            arguments["artifact_references"] = dataclasses.replace(
                refs,
                skills=(
                    dataclasses.replace(refs.skills[0], artifact_digest="f" * 64),
                    *refs.skills[1:],
                ),
            )
    elif case == "registry-join":
        arguments["raw_registry"] += b" "
    elif case == "manifest-join":
        arguments["manifest"] = dataclasses.replace(arguments["manifest"], manifest_sha256="f" * 64)
    elif case == "retained-manifest-join":
        arguments["artifact_references"] = dataclasses.replace(refs, manifest_sha256="f" * 64)
    elif case == "role-set":
        arguments["artifact_references"] = dataclasses.replace(
            refs, selected_support_role_ids=("role-a",)
        )
    elif case == "skill-set":
        arguments["artifact_references"] = dataclasses.replace(refs, skills=refs.skills[1:])
    elif case == "duplicate-skill":
        arguments["artifact_references"] = dataclasses.replace(
            refs, skills=(*refs.skills, refs.skills[0])
        )
    else:
        old = arguments["instruction_sources"]
        if case == "duplicate-source":
            rows = (*old.sources, old.sources[0])
        else:
            changes = (
                {"artifact_id": "substituted-carrier"}
                if case == "source-carrier"
                else {"source_bytes": b"substituted-content"}
            )
            rows = (dataclasses.replace(old.sources[0], **changes), *old.sources[1:])
        arguments["instruction_sources"] = dataclasses.replace(old, sources=rows)
    with pytest.raises(ValueError, match=PREFIX):
        check(arguments)


@pytest.mark.parametrize(
    "field,value",
    [
        ("kind", "schema"),
        ("catalog_id", "skill_bundle:other"),
        ("origin", "upstream_vendor"),
        ("transport", "oci"),
        ("digest_kind", "oci_manifest"),
    ],
)
def test_selected_artifact_profile_is_exact(field, value):
    arguments, _ = candidate()
    manifest = strict_json(arguments["manifest"].manifest_bytes)
    manifest["artifacts"][0][field] = value
    bind_documents(arguments, strict_json(arguments["raw_registry"]), manifest)
    with pytest.raises(ValueError, match=PREFIX):
        check(arguments)


@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "extra-selected",
        "file-hash",
        "entrypoint-bytes",
        "directory-for-file",
        "cross-namespace",
        "prefix-collision",
    ],
)
def test_selected_namespace_is_complete_exact_and_bound_to_each_file(case):
    arguments, contents = candidate()
    registry = strict_json(arguments["raw_registry"])
    members = [entry(path, raw) for path, raw in sorted(contents.items())]
    if case == "missing":
        members = [row for row in members if row[0] != "skills/alpha/notes.md"]
    elif case == "extra-selected":
        members.append(entry("skills/alpha/extra.md", b"undeclared"))
    elif case == "file-hash":
        members = [
            entry(path, b"changed" if path.endswith("notes.md") else raw)
            for path, raw in contents.items()
        ]
    elif case == "entrypoint-bytes":
        members = [
            entry(path, b"changed" if path == "skills/alpha/SKILL.md" else raw)
            for path, raw in contents.items()
        ]
    elif case == "directory-for-file":
        members = [
            entry(path, b"", kind=tarfile.DIRTYPE, mode=0o755)
            if path.endswith("notes.md")
            else entry(path, raw)
            for path, raw in contents.items()
        ]
    else:
        row = registry["skills"][0]
        row["files"].append(
            {
                "path": "skills/beta/other.md"
                if case == "cross-namespace"
                else "skills/alpha-other/extra.md",
                "sha256": sha(b"other"),
            }
        )
        members.append(entry(row["files"][-1]["path"], b"other"))
        bind_documents(arguments, registry, strict_json(arguments["manifest"].manifest_bytes))
    replace_bundle(arguments, archive_bytes(members))
    with pytest.raises(ValueError, match=PREFIX):
        check(arguments)


def test_unselected_members_and_opaque_content_are_structural_not_content_admission():
    arguments, contents = candidate()
    contents["skills/alpha/notes.md"] = b"#!/bin/sh\nprintf synthetic\n"
    registry = strict_json(arguments["raw_registry"])
    next(file for file in registry["skills"][0]["files"] if file["path"].endswith("notes.md"))[
        "sha256"
    ] = sha(contents["skills/alpha/notes.md"])
    bind_documents(arguments, registry, strict_json(arguments["manifest"].manifest_bytes))
    extra = b"opaque unselected member bytes"
    members = [entry(path, raw) for path, raw in sorted(contents.items())]
    members.extend(
        [
            entry("skills/alpha-other/data.bin", extra),
            entry("LICENSE", b"fixture"),
            entry("skills/alpha/", kind=tarfile.DIRTYPE, mode=0o755),
        ]
    )
    replace_bundle(arguments, archive_bytes(members))
    result = check(arguments)
    assert len(result.skills[0].files) == 2
    assert result.bundles[0].regular_file_count == len(contents) + 2
    assert result.bundles[0].directory_count == 1
    assert result.qualified_for_runtime is False
    assert not hasattr(result, "curated_content_verified")


@pytest.mark.parametrize(
    "case",
    [
        "raw-tar",
        "suffix",
        "zero-suffix",
        "second-stream",
        "truncated",
        "crc",
        "truncated-header",
        "bad-magic",
    ],
)
def test_complete_single_gzip_framing_is_required(case):
    arguments, _ = candidate()
    compressed = arguments["raw_skill_bundle_bytes_by_artifact_id"]["bundle"]
    mutations = {
        "raw-tar": gzip.decompress(compressed),
        "suffix": compressed + b"private-tail",
        "zero-suffix": compressed + b"\0",
        "second-stream": compressed + gzip.compress(b"", mtime=0),
        "truncated": compressed[:-1],
        "crc": compressed[:-8] + bytes(8),
        "truncated-header": compressed[:8],
        "bad-magic": b"xx" + compressed[2:],
    }
    replace_bundle(arguments, mutations[case])
    with pytest.raises(ValueError, match=PREFIX) as raised:
        check(arguments)
    assert "private-tail" not in "".join(traceback.format_exception(raised.value))


@pytest.mark.parametrize(
    "case",
    [
        "tail",
        "second-tar",
        "invalid-header",
        "missing-terminator",
        "single-zero",
        "partial-zero",
        "unaligned-zero",
        "nonzero-padding",
        "truncated-member",
    ],
)
def test_full_tar_tail_and_payload_padding_cannot_be_ignored(case):
    arguments, contents = candidate()
    raw = gzip.decompress(arguments["raw_skill_bundle_bytes_by_artifact_id"]["bundle"])
    if case == "tail":
        raw += b"private-tail"
    elif case == "second-tar":
        raw += raw
    elif case == "invalid-header":
        raw = raw[:-1024] + b"!" * 512 + bytes(1024)
    elif case == "missing-terminator":
        raw = raw[:-1024]
    elif case == "single-zero":
        raw = raw[:-512]
    elif case == "partial-zero":
        raw = raw[:-1]
    elif case == "unaligned-zero":
        raw += b"\0"
    elif case == "nonzero-padding":
        offset = 512 + len(contents["skills/alpha/SKILL.md"])
        raw = raw[:offset] + b"!" + raw[offset + 1 :]
    else:
        raw = raw[:520]
    replace_bundle(arguments, gzip.compress(raw, mtime=0))
    with pytest.raises(ValueError, match=PREFIX):
        check(arguments)


@pytest.mark.parametrize(
    "kind",
    [
        tarfile.SYMTYPE,
        tarfile.LNKTYPE,
        tarfile.CHRTYPE,
        tarfile.BLKTYPE,
        tarfile.FIFOTYPE,
        tarfile.GNUTYPE_SPARSE,
        tarfile.CONTTYPE,
        tarfile.XHDTYPE,
        tarfile.XGLTYPE,
        tarfile.GNUTYPE_LONGNAME,
        tarfile.GNUTYPE_LONGLINK,
        b"9",
    ],
    ids=[
        "symlink",
        "hardlink",
        "char",
        "block",
        "fifo",
        "sparse",
        "contiguous",
        "pax",
        "global-pax",
        "gnu-name",
        "gnu-link",
        "unknown",
    ],
)
def test_forbidden_physical_header_types_reject_before_logical_parser(kind, monkeypatch):
    arguments, _ = candidate()
    raw = gzip.decompress(arguments["raw_skill_bundle_bytes_by_artifact_id"]["bundle"])
    replace_bundle(arguments, gzip.compress(patch_header(raw, 156, kind), mtime=0))
    monkeypatch.setattr(
        owner,
        "tar_members",
        lambda *args, **kwargs: pytest.fail("forbidden physical type reached logical parser"),
    )
    with pytest.raises(ValueError, match=PREFIX):
        check(arguments)


@pytest.mark.parametrize(
    "field,offset,width",
    [
        ("mode", 100, 8),
        ("uid", 108, 8),
        ("gid", 116, 8),
        ("size", 124, 12),
        ("mtime", 136, 12),
        ("major", 329, 8),
        ("minor", 337, 8),
    ],
)
@pytest.mark.parametrize("encoding", ["base256", "signed", "non-octal"])
def test_physical_numeric_fields_use_conventional_octal(
    field, offset, width, encoding, monkeypatch
):
    arguments, _ = candidate()
    raw = gzip.decompress(arguments["raw_skill_bundle_bytes_by_artifact_id"]["bundle"])
    value = {
        "base256": b"\x80" + bytes(width - 1),
        "signed": b"-" + b"0" * (width - 2) + b"\0",
        "non-octal": b"9" + b"0" * (width - 2) + b"\0",
    }[encoding]
    replace_bundle(arguments, gzip.compress(patch_header(raw, offset, value), mtime=0))
    monkeypatch.setattr(
        owner,
        "tar_members",
        lambda *args, **kwargs: pytest.fail("invalid number reached logical parser"),
    )
    with pytest.raises(ValueError, match=PREFIX):
        check(arguments)


@pytest.mark.parametrize(
    "case",
    [
        "checksum",
        "magic",
        "gnu-magic",
        "version",
        "name-nul-tail",
        "nonascii-name",
        "prefix-nul-tail",
        "empty-name",
        "directory-data",
        "oversized-member",
    ],
)
def test_header_integrity_and_extent_preflight_precede_logical_content_reads(case, monkeypatch):
    arguments, _ = candidate()
    raw = gzip.decompress(arguments["raw_skill_bundle_bytes_by_artifact_id"]["bundle"])
    if case == "checksum":
        raw = patch_header(raw, 148, b"000000\0 ", checksum=False)
    elif case == "magic":
        raw = patch_header(raw, 257, b"ustax\0")
    elif case == "gnu-magic":
        raw = patch_header(raw, 257, b"ustar ")
    elif case == "version":
        raw = patch_header(raw, 263, b"01")
    elif case == "name-nul-tail":
        raw = patch_header(raw, 0, b"safe\0hidden".ljust(100, b"\0"))
    elif case == "nonascii-name":
        raw = patch_header(raw, 0, b"\xff" + bytes(99))
    elif case == "prefix-nul-tail":
        raw = patch_header(raw, 345, b"skills\0hidden".ljust(155, b"\0"))
    elif case == "empty-name":
        raw = patch_header(raw, 0, bytes(100))
    elif case == "directory-data":
        raw = patch_header(raw, 156, tarfile.DIRTYPE)
    else:
        raw = patch_header(raw, 124, ("%011o\0" % (MIB + 1)).encode())
    replace_bundle(arguments, gzip.compress(raw, mtime=0))
    monkeypatch.setattr(
        owner,
        "tar_members",
        lambda *args, **kwargs: pytest.fail("invalid header reached logical parser"),
    )
    with pytest.raises(ValueError, match=PREFIX):
        check(arguments)


@pytest.mark.parametrize(
    "path",
    [
        "/absolute",
        "../escape",
        "skills/alpha/../escape",
        "skills//empty",
        "skills/./dot",
        "skills/a\\b",
        "skills/a:b",
        "skills/a%2fb",
        "skills/a\x01b",
        "skills/alpha/trailing/",
        "skills/alpha/../../outside",
    ],
    ids=[
        "absolute",
        "parent",
        "internal-parent",
        "empty-component",
        "dot",
        "backslash",
        "colon",
        "percent",
        "control",
        "regular-slash",
        "escape",
    ],
)
def test_unsafe_regular_member_paths_reject_even_outside_selected_namespaces(path):
    arguments, contents = candidate()
    replace_bundle(
        arguments,
        archive_bytes(
            [
                *[entry(name, raw) for name, raw in contents.items()],
                entry(path, b"private-path-marker"),
            ]
        ),
    )
    with pytest.raises(ValueError, match=PREFIX) as raised:
        check(arguments)
    assert "private-path-marker" not in str(raised.value)


@pytest.mark.parametrize(
    "prefix", [b"/skills", b"skills/", b"skills//x", b"skills/../x", b"skills/./x", b"skills\xff"]
)
def test_raw_ustar_prefix_must_be_canonical_ascii(prefix):
    arguments, _ = candidate()
    raw = gzip.decompress(arguments["raw_skill_bundle_bytes_by_artifact_id"]["bundle"])
    raw = patch_header(raw, 345, prefix.ljust(155, b"\0"))
    replace_bundle(arguments, gzip.compress(raw, mtime=0))
    with pytest.raises(ValueError, match=PREFIX):
        check(arguments)


@pytest.mark.parametrize(
    "case",
    [
        "duplicate-file",
        "duplicate-directory",
        "directory-alias",
        "file-parent",
        "file-directory",
        "directory-double-slash",
    ],
)
def test_duplicates_and_file_directory_collisions_reject(case):
    arguments, contents = candidate()
    members = [entry(path, raw) for path, raw in contents.items()]
    directory = entry("other/", kind=tarfile.DIRTYPE, mode=0o755)
    if case == "duplicate-file":
        members.append(members[0])
    elif case == "duplicate-directory":
        members.extend([directory, directory])
    elif case == "directory-alias":
        members.extend([directory, entry("other", kind=tarfile.DIRTYPE, mode=0o755)])
    elif case == "file-parent":
        members.extend([entry("other", b"file"), entry("other/child", b"child")])
    elif case == "file-directory":
        members.extend([directory, entry("other", b"file")])
    else:
        members.append(entry("other//", kind=tarfile.DIRTYPE, mode=0o755))
    replace_bundle(arguments, archive_bytes(members))
    with pytest.raises(ValueError, match=PREFIX):
        check(arguments)


@pytest.mark.parametrize("mode", [0o100, 0o010, 0o001, 0o4000, 0o2000, 0o1000, 0o10000])
def test_unselected_regular_members_cannot_hide_executable_or_special_modes(mode):
    arguments, contents = candidate()
    members = [
        entry("unselected/opaque", b"opaque", mode=mode),
        *[entry(path, raw) for path, raw in contents.items()],
    ]
    # TarInfo masks mode bits outside 0o7777; retain the adversarial physical field.
    encoded_mode = f"{mode:07o}\0".encode()
    raw = patch_header(tar_bytes(members), 100, encoded_mode)
    assert raw[100:108] == encoded_mode
    assert int(raw[100:108].rstrip(b"\0 "), 8) == mode
    replace_bundle(arguments, gzip.compress(raw, mtime=0))
    with pytest.raises(ValueError, match=PREFIX):
        check(arguments)


@pytest.mark.parametrize(
    "mode,valid", [(0o755, True), (0o777, True), (0o1755, False), (0o4755, False)]
)
def test_directories_allow_traversal_but_not_special_modes(mode, valid):
    arguments, contents = candidate()
    members = [entry(path, raw) for path, raw in contents.items()]
    members.append(entry("unselected/", kind=tarfile.DIRTYPE, mode=mode))
    replace_bundle(arguments, archive_bytes(members))
    if valid:
        assert check(arguments).bundles[0].directory_count == 1
    else:
        with pytest.raises(ValueError, match=PREFIX):
            check(arguments)


@pytest.mark.parametrize("depth,valid", [(8, True), (9, False)])
def test_effective_pathname_depth_uses_every_component(depth, valid):
    arguments, contents = candidate()
    path = "/".join(["unselected", *["d" + str(i) for i in range(depth - 2)], "file"])
    replace_bundle(
        arguments,
        archive_bytes([*[entry(name, raw) for name, raw in contents.items()], entry(path, b"x")]),
    )
    if valid:
        assert check(arguments).inspected_members == len(contents) + 1
    else:
        with pytest.raises(ValueError, match=PREFIX):
            check(arguments)


@pytest.mark.parametrize("size,valid", [(MIB, True), (MIB + 1, False)])
def test_regular_member_size_real_boundary_includes_unselected_files(size, valid):
    arguments, contents = candidate()
    replace_bundle(
        arguments,
        archive_bytes(
            [
                *[entry(path, raw) for path, raw in contents.items()],
                entry("unselected/large", b"x" * size),
            ]
        ),
    )
    if valid:
        assert check(arguments).bundles[0].regular_file_count == len(contents) + 1
    else:
        with pytest.raises(ValueError, match=PREFIX):
            check(arguments)


@pytest.mark.parametrize("count,valid", [(4096, True), (4097, False)])
@pytest.mark.parametrize("split", [False, True], ids=["one-bundle", "shared-budget"])
def test_real_member_count_budget_is_shared_and_not_double_charged(count, valid, split):
    arguments, contents = candidate(split=split)
    identities = sorted(arguments["raw_skill_bundle_bytes_by_artifact_id"])
    extra = count - len(contents)
    for index, identity in enumerate(identities):
        registry = strict_json(arguments["raw_registry"])
        paths = {
            file["path"]
            for row in registry["skills"]
            if row["artifact_id"] == identity
            for file in row["files"]
        }
        members = [entry(path, contents[path]) for path in sorted(paths)]
        members.extend(
            entry("unselected/f" + str(i), b"") for i in range(index, extra, len(identities))
        )
        replace_bundle(arguments, archive_bytes(members), identity)
    if valid:
        assert check(arguments).inspected_members == count
    else:
        with pytest.raises(ValueError, match=PREFIX):
            check(arguments)


@pytest.mark.parametrize("overflow", [False, True], ids=["exact16MiB", "plus-one"])
def test_real_accounting_budget_counts_compressed_expanded_and_contents(overflow):
    arguments, contents = candidate()
    raw = tar_bytes([entry(path, value) for path, value in sorted(contents.items())])
    target = 16 * MIB
    payload_bytes = sum(map(len, contents.values()))
    expanded_size = ((target - payload_bytes - 65536) // 512) * 512
    raw += bytes(expanded_size - len(raw))
    compressed = gzip.compress(raw, mtime=0)
    extra = target - (len(compressed) + len(raw) + payload_bytes) + overflow
    assert 2 <= extra <= 65537
    # Legal FEXTRA changes compressed length without changing the TAR or CRC.
    compressed = (
        compressed[:3]
        + bytes([compressed[3] | 4])
        + compressed[4:10]
        + (extra - 2).to_bytes(2, "little")
        + bytes(extra - 2)
        + compressed[10:]
    )
    assert len(compressed) + len(raw) + payload_bytes == target + overflow
    replace_bundle(arguments, compressed)
    if overflow:
        with pytest.raises(ValueError, match=PREFIX):
            check(arguments)
    else:
        assert check(arguments).budgeted_bytes == target


@pytest.mark.parametrize("with_prefix", [False, True], ids=["name100", "prefix155-name100"])
def test_ustar_prefix_and_nul_regular_type_have_positive_controls(with_prefix):
    arguments, contents = candidate()
    prefix = "unselected/" + "p" * 144
    assert len(prefix) == 155
    path = prefix + "/" + "n" * 100 if with_prefix else "n" * 100
    members = [entry(name, raw, kind=tarfile.AREGTYPE) for name, raw in contents.items()]
    members.append(entry(path, b"long-name"))
    replace_bundle(arguments, archive_bytes(members))
    assert check(arguments).inspected_members == len(contents) + 1


def test_identical_bytes_under_distinct_artifact_ids_are_not_digest_deduplicated():
    arguments, contents = candidate()
    raw = arguments["raw_skill_bundle_bytes_by_artifact_id"]["bundle"]
    registry = strict_json(arguments["raw_registry"])
    manifest = strict_json(arguments["manifest"].manifest_bytes)
    manifest["artifacts"].append({**manifest["artifacts"][0], "artifact_id": "second-bundle"})
    for row in registry["skills"][1:]:
        row["artifact_id"] = "second-bundle"
    refs = arguments["artifact_references"]
    arguments["artifact_references"] = dataclasses.replace(
        refs,
        skills=(
            refs.skills[0],
            *(dataclasses.replace(row, artifact_id="second-bundle") for row in refs.skills[1:]),
        ),
    )
    arguments["raw_skill_bundle_bytes_by_artifact_id"]["second-bundle"] = raw
    bind_documents(arguments, registry, manifest)
    result = check(arguments)
    assert tuple(row.artifact_id for row in result.bundles) == ("bundle", "second-bundle")
    assert result.inspected_members == 2 * len(contents)
    assert result.budgeted_bytes == 2 * (
        len(raw) + len(gzip.decompress(raw)) + sum(map(len, contents.values()))
    )


@pytest.mark.parametrize("change", ["name", "type", "size", "missing", "extra"])
def test_defensive_logical_projection_must_match_physical_sequence(change, monkeypatch):
    """Fault injection at the parser seam is not malformed-input or native proof."""
    arguments, _ = candidate()
    original = owner.tar_members

    def mismatch(*args, **kwargs):
        rows = list(original(*args, **kwargs))
        header, name, content, location = rows[0]
        header = copy.copy(header)
        if change == "name":
            name = "substituted/name"
        elif change == "type":
            header.type = tarfile.DIRTYPE
        elif change == "size":
            header.size += 1
        elif change == "missing":
            yield from rows[1:]
            return
        elif change == "extra":
            yield from rows
            yield rows[0]
            return
        yield header, name, content, location
        yield from rows[1:]

    monkeypatch.setattr(owner, "tar_members", mismatch)
    with pytest.raises(ValueError, match=PREFIX):
        check(arguments)


@pytest.mark.parametrize("kind,limit", [("files", 500), ("typed-skills", 500), ("artifacts", 200)])
@pytest.mark.parametrize("overflow", [False, True])
def test_declaration_inventory_real_count_boundaries(kind, limit, overflow):
    arguments, contents = candidate()
    registry, manifest = (
        strict_json(arguments["raw_registry"]),
        strict_json(arguments["manifest"].manifest_bytes),
    )
    count = limit + overflow
    if kind == "files":
        row = registry["skills"][0]
        for i in range(count - len(row["files"])):
            path = "skills/alpha/extra/" + str(i) + ".md"
            contents[path] = b"declared"
            row["files"].append({"path": path, "sha256": sha(contents[path])})
    elif kind == "typed-skills":
        registry["skills"].extend(
            {"skill_id": "unselected-" + str(i)} for i in range(count - len(registry["skills"]))
        )
    else:
        manifest["artifacts"].extend(
            {"artifact_id": "unselected-" + str(i)}
            for i in range(count - len(manifest["artifacts"]))
        )
    bind_documents(arguments, registry, manifest)
    if kind == "files":
        replace_bundle(
            arguments, archive_bytes([entry(path, raw) for path, raw in sorted(contents.items())])
        )
    if overflow:
        with pytest.raises(ValueError, match=PREFIX):
            check(arguments)
    else:
        assert len(check(arguments).skills) == 3


@pytest.mark.parametrize("count,valid", [(30, True), (31, False)])
def test_selected_role_real_count_boundary(count, valid):
    arguments, _ = candidate()
    roles = tuple("role-" + str(i) for i in range(count))
    arguments["artifact_references"] = dataclasses.replace(
        arguments["artifact_references"],
        selected_support_role_ids=roles,
        unchecked_core_role_ids=(),
    )
    arguments["instruction_sources"] = dataclasses.replace(
        arguments["instruction_sources"], selected_support_role_ids=roles
    )
    if valid:
        assert len(check(arguments).selected_support_role_ids) == count
    else:
        with pytest.raises(ValueError, match=PREFIX):
            check(arguments)


@pytest.mark.parametrize("count,valid", [(64, True), (65, False)])
def test_retained_instruction_source_real_count_boundary(count, valid):
    arguments, _ = candidate()
    old = arguments["instruction_sources"]
    extra = tuple(
        dataclasses.replace(
            old.sources[0],
            source_path="skills/alpha/references/" + str(i) + ".md",
            artifact_id="unused-instruction-" + str(i),
        )
        for i in range(count - len(old.sources))
    )
    arguments["instruction_sources"] = dataclasses.replace(old, sources=(*old.sources, *extra))
    if valid:
        assert len(check(arguments).skills) == 3
    else:
        with pytest.raises(ValueError, match=PREFIX):
            check(arguments)


@pytest.mark.parametrize("overflow", [False, True])
def test_retained_instruction_aggregate_real_byte_boundary(overflow):
    arguments, _ = candidate()
    old = arguments["instruction_sources"]
    already = sum(len(row.source_bytes) for row in old.sources)
    sizes = [MIB] * 7 + [MIB - already + overflow]
    extra = []
    for i, size in enumerate(sizes):
        raw = b"x" * size
        extra.append(
            dataclasses.replace(
                old.sources[0],
                source_path="skills/alpha/references/" + str(i) + ".md",
                artifact_id="unused-instruction-" + str(i),
                source_bytes=raw,
                source_sha256=sha(raw),
                packaged_source_sha256=sha(raw),
            )
        )
    arguments["instruction_sources"] = dataclasses.replace(old, sources=(*old.sources, *extra))
    if overflow:
        with pytest.raises(ValueError, match=PREFIX):
            check(arguments)
    else:
        assert len(check(arguments).skills) == 3


@pytest.mark.parametrize("count,valid", [(64, True), (65, False)])
def test_selected_skill_real_count_boundary(count, valid):
    arguments, contents = candidate()
    registry = strict_json(arguments["raw_registry"])
    old = arguments["instruction_sources"]
    refs = arguments["artifact_references"]
    sources, references = list(old.sources), list(refs.skills)
    for i in range(count - len(references)):
        identity, raw = "extra-" + str(i), b"synthetic instruction\n"
        path, carrier = "skills/" + identity + "/SKILL.md", "instruction-" + identity
        row = copy.deepcopy(registry["skills"][-1])
        row.update(skill_id=identity, entrypoint=path, files=[{"path": path, "sha256": sha(raw)}])
        registry["skills"].append(row)
        sources.append(
            dataclasses.replace(
                old.sources[0],
                source_path=path,
                artifact_id=carrier,
                source_bytes=raw,
                source_sha256=sha(raw),
                packaged_source_sha256=sha(raw),
            )
        )
        references.append(
            dataclasses.replace(
                refs.skills[0],
                skill_id=identity,
                entrypoint=path,
                entrypoint_sha256=sha(raw),
                instruction_artifact_id=carrier,
            )
        )
        contents[path] = raw
    arguments["artifact_references"] = dataclasses.replace(refs, skills=tuple(references))
    arguments["instruction_sources"] = dataclasses.replace(
        old, sources=tuple(sources), required_skill_ids=tuple(row.skill_id for row in references)
    )
    bind_documents(arguments, registry, strict_json(arguments["manifest"].manifest_bytes))
    replace_bundle(
        arguments, archive_bytes([entry(path, raw) for path, raw in sorted(contents.items())])
    )
    if valid:
        assert len(check(arguments).skills) == count
    else:
        with pytest.raises(ValueError, match=PREFIX):
            check(arguments)


@pytest.mark.parametrize("side", ["registry", "manifest"])
@pytest.mark.parametrize("overflow", [False, True])
def test_retained_json_byte_bounds_use_the_real_one_mib_constant(side, overflow):
    arguments, _ = candidate()
    raw = arguments["raw_registry"] if side == "registry" else arguments["manifest"].manifest_bytes
    raw += b" " * (MIB + overflow - len(raw))
    if side == "registry":
        arguments["raw_registry"] = raw
        arguments["artifact_references"] = dataclasses.replace(
            arguments["artifact_references"], registry_sha256=sha(raw)
        )
    else:
        arguments["manifest"] = dataclasses.replace(
            arguments["manifest"], manifest_bytes=raw, manifest_sha256=sha(raw)
        )
        arguments["artifact_references"] = dataclasses.replace(
            arguments["artifact_references"], manifest_sha256=sha(raw)
        )
    if overflow:
        with pytest.raises(ValueError, match=PREFIX):
            check(arguments)
    else:
        assert len(check(arguments).skills) == 3


@pytest.mark.parametrize("phase", ["snapshot", "before-check", "logical-traversal"])
def test_cancellation_never_returns_partial_archive_observations(phase, monkeypatch):
    arguments, _ = candidate()
    event = arguments["cancel_event"]
    if phase == "logical-traversal":
        original = owner.tar_members

        def cancel(*args, **kwargs):
            for value in original(*args, **kwargs):
                event.set()
                yield value

        monkeypatch.setattr(owner, "tar_members", cancel)
    else:
        event.set()
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        if phase == "snapshot":
            owner._snapshot_support_skill_archives(
                arguments["raw_registry"], arguments["raw_skill_bundle_bytes_by_artifact_id"], event
            )
        else:
            check(arguments)
