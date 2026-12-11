"""Defensive content predicates on constructed records; no signature proof here."""

import copy
import dataclasses
import gzip
import json
import threading
import traceback

import pytest
from tests.unit.test_configuration_agent_catalog_sources import HostileBytes, sha
from tests.unit.test_configuration_support_role_bindings import encoded
from tests.unit.test_configuration_support_skill_archives import archive_bytes, entry
from tests.unit.test_configuration_support_skill_requirements import definition, source_skill

from ai_support import configuration_support_skill_content as owner
from ai_support.configuration_support_instruction_sources import (
    _SupportInstructionSource,
    _SupportInstructionSources,
)
from ai_support.configuration_support_skill_archives import (
    _SupportSkillArchive,
    _SupportSkillArchiveBundle,
    _SupportSkillArchiveFile,
    _SupportSkillArchives,
)
from ai_support.contracts import strict_json
from ai_support.release_manifest import VerifiedManifest

MIB = 1024 * 1024
PREFIX = r"^configuration_support_skill_content_[a-z_]+$"


def document(name="alpha", description="Reviewed instruction", *, body=b"# Body\n", blank=False):
    header = f"---\nname: {name}\ndescription: {json.dumps(description)}\n---\n".encode()
    return header + (b"\n" if blank else b"") + body


def header_at_size(name, size):
    """Independently size a valid JSON description without exceeding1024 characters."""
    prefix = f'---\nname: {name}\ndescription: "'.encode()
    suffix = b'"\n---\n'
    count, remainder = divmod(size - len(prefix) - len(suffix), 12)
    description = "\U0001f600" * count + "a" * remainder
    assert 0 < len(description) <= 1024
    header = prefix + b"\\ud83d\\ude00" * count + b"a" * remainder + suffix
    assert len(header) == size
    return header + b"# Body\n", description


def candidate(*, names=("alpha", "beta"), external=False, references=True, versions=None):
    """Build expected source/file joins directly, without calling77 or78."""
    contents = {"skills/" + name + "/SKILL.md": document(name) for name in names}
    refs = ("skills/" + names[0] + "/references/guide.md",) if names and references else ()
    if refs:
        contents[refs[0]] = b"# Reviewed reference\n"
    if external:
        refs += ("skills/other/references/general.md",)
        contents[refs[-1]] = b"# Separately authenticated reference\n"
    declarations = [
        definition(source_skill(name), raw=contents[f"skills/{name}/SKILL.md"]) for name in names
    ]
    for row in declarations:
        if versions:
            row["version"] = versions[row["skill_id"]]
    return fabricate(contents, declarations, refs)


def fabricate(contents, declarations, refs, *, roles=("role-a",), core=("managed-agent",)):
    """Consistent fabricated observations only; all expected paths are fixture-owned."""
    names = tuple(sorted(row["skill_id"] for row in declarations))
    selected = {path: raw for path, raw in contents.items() if path.split("/")[1] in names}
    compressed = archive_bytes([entry(path, raw) for path, raw in sorted(selected.items())])
    digest = sha(compressed)
    sources = tuple(
        _SupportInstructionSource(path, "blob-" + str(index), raw, sha(raw), sha(raw))
        for index, (path, raw) in enumerate(sorted(contents.items()))
    )
    by_path = {row.source_path: row for row in sources}
    skills = []
    for row in declarations:
        path = row["entrypoint"]
        paths = sorted(p for p in selected if p.startswith("skills/" + row["skill_id"] + "/"))
        row.update(
            artifact_id="bundle",
            artifact_digest=digest,
            files=[{"path": p, "sha256": sha(contents[p])} for p in paths],
        )
        skills.append(
            _SupportSkillArchive(
                row["skill_id"],
                "bundle",
                digest,
                path,
                sha(contents[path]),
                by_path[path].artifact_id,
                tuple(
                    _SupportSkillArchiveFile(p, sha(contents[p]), len(contents[p])) for p in paths
                ),
            )
        )
    raw_registry = encoded({"skills": declarations})
    raw_manifest = encoded(
        {"artifacts": [{"artifact_id": "bundle", "digest": digest, "kind": "skill_bundle"}]}
    )
    bundles = (
        (
            _SupportSkillArchiveBundle(
                "bundle",
                digest,
                names,
                len(compressed),
                len(gzip.decompress(compressed)),
                len(selected),
                0,
            ),
        )
        if names
        else ()
    )
    observation = _SupportSkillArchives(
        tuple(skills),
        bundles,
        roles if names else (),
        core,
        sha(raw_registry),
        sha(raw_manifest),
        len(compressed) + len(gzip.decompress(compressed)) + sum(map(len, selected.values()))
        if names
        else 0,
        len(selected),
    )
    return dict(
        raw_registry=raw_registry,
        manifest=VerifiedManifest(
            raw_manifest, sha(raw_manifest), "release", "signer", *(["a" * 64] * 5)
        ),
        archives=observation,
        instruction_sources=_SupportInstructionSources(
            sources, roles if names else (), names, tuple(sorted(refs))
        ),
        cancel_event=threading.Event(),
    )


def check(arguments):
    return owner._check_support_skill_content(**arguments)


def registry(arguments, value):
    raw = encoded(value)
    arguments["raw_registry"] = raw
    arguments["archives"] = dataclasses.replace(arguments["archives"], registry_sha256=sha(raw))


def content(arguments, path, raw):
    """Change all relevant constructed content joins together, not just one digest."""
    sources = arguments["instruction_sources"]
    values = {row.source_path: row.source_bytes for row in sources.sources}
    values[path] = raw
    fresh = fabricate(
        values,
        strict_json(arguments["raw_registry"])["skills"],
        sources.required_reference_paths,
        roles=sources.selected_support_role_ids,
        core=arguments["archives"].unchecked_core_role_ids,
    )
    arguments.update(fresh)


def source_replace(arguments, index=0, **changes):
    previous = arguments["instruction_sources"]
    rows = list(previous.sources)
    rows[index] = dataclasses.replace(rows[index], **changes)
    arguments["instruction_sources"] = dataclasses.replace(previous, sources=tuple(rows))


@pytest.mark.parametrize("external", [False, True], ids=["covered", "reference-only-owner"])
def test_exact_curated_closure_keeps_independent_carriers_and_no_runtime_authority(external):
    arguments = candidate(external=external)
    before = copy.deepcopy({k: v for k, v in arguments.items() if k != "cancel_event"})
    result = check(arguments)
    assert tuple(row.skill_id for row in result.skills) == ("alpha", "beta")
    assert result.selected_support_role_ids == ("role-a",)
    assert result.unchecked_core_role_ids == ("managed-agent",)
    assert result.unarchived_required_reference_paths == (
        ("skills/other/references/general.md",) if external else ()
    )
    assert result.profile_id == "curated-mandatory-markdown-v1"
    assert result.registry_sha256 == sha(arguments["raw_registry"])
    assert result.manifest_sha256 == sha(arguments["manifest"].manifest_bytes)
    sources = {row.source_path: row for row in arguments["instruction_sources"].sources}
    for row in result.skills:
        assert row.native_name == row.skill_id and row.description == "Reviewed instruction"
        assert row.version == "9.7.2" and row.artifact_id == "bundle"
        assert row.entrypoint == f"skills/{row.skill_id}/SKILL.md"
        assert tuple(file.path for file in row.files) == tuple(
            sorted(path for path in sources if path.startswith(f"skills/{row.skill_id}/"))
        )
        for file in row.files:
            source = sources[file.path]
            assert file.sha256 == sha(source.source_bytes) and file.size_bytes == len(
                source.source_bytes
            )
            assert file.instruction_artifact_id == source.artifact_id != row.artifact_id
    for value in (result, *result.skills, *(f for row in result.skills for f in row.files)):
        assert value.qualified_for_runtime is False and not hasattr(value, "__dict__")
        assert "alpha" not in repr(value)
        with pytest.raises(dataclasses.FrozenInstanceError):
            value.qualified_for_runtime = True
        # Supported CPython3.12/3.13 disagree on this init=False error class.
        with pytest.raises((TypeError, ValueError), match="init=False"):
            dataclasses.replace(value, qualified_for_runtime=True)
    with pytest.raises((TypeError, ValueError), match="init=False"):
        dataclasses.replace(result, profile_id="different")
    assert before == {k: v for k, v in arguments.items() if k != "cancel_event"}


@pytest.mark.parametrize("blank", [False, True], ids=["closing-lf", "blank-line"])
def test_native_header_accepts_both_body_separators_and_literal_markdown_examples(blank):
    arguments = candidate()
    body = b"# Body\n```sh\n#!/bin/sh\nrm -rf /example\n```\n---\nname: body-only\n"
    content(arguments, "skills/alpha/SKILL.md", document(body=body, blank=blank))
    assert check(arguments).skills[0].native_name == "alpha"


@pytest.mark.parametrize(
    "version",
    [" ", "\t", "01.0+opaque", "release/\u00e9", "\u00e9" * 512],
    ids=["space", "tab", "opaque", "unicode", "512-characters"],
)
def test_signed_versions_are_retained_without_normalization_or_bundle_comparison(version):
    arguments = candidate(versions={"alpha": version, "beta": "unrelated-label"})
    assert check(arguments).skills[0].version == version


@pytest.mark.parametrize("name", ["a", "a" * 64], ids=["one", "64"])
def test_exact_native_name_character_limits(name):
    assert check(candidate(names=(name,), references=False)).skills[0].native_name == name


@pytest.mark.parametrize(
    "name",
    ["a" * 65, "Alpha", "-alpha", "alpha-", "al--pha", "al_pha"],
    ids=["65", "uppercase", "leading", "trailing", "double", "underscore"],
)
def test_native_name_grammar_is_stricter_than_typed_identity(name):
    arguments = candidate(names=(name,), references=False)
    with pytest.raises(ValueError, match=PREFIX):
        check(arguments)


@pytest.mark.parametrize("size,accepted", [(8192, True), (8193, False)], ids=["8192", "8193"])
def test_header_byte_limit_counts_escaped_json_and_closing_lf(size, accepted):
    arguments = candidate()
    raw, expected = header_at_size("alpha", size)
    content(arguments, "skills/alpha/SKILL.md", raw)
    if accepted:
        assert check(arguments).skills[0].description == expected
    else:
        with pytest.raises(ValueError, match=PREFIX):
            check(arguments)


@pytest.mark.parametrize("description", ["x", "\U0001f600" * 1024], ids=["one", "1024-unicode"])
def test_description_limits_count_unicode_characters(description):
    arguments = candidate()
    # Literal UTF8 avoids the independent8192-byte escaped-header limit.
    raw = f"---\nname: alpha\ndescription: {json.dumps(description, ensure_ascii=False)}\n---\n# Body\n".encode()
    content(arguments, "skills/alpha/SKILL.md", raw)
    assert check(arguments).skills[0].description == description


HEADER_CASES = (
    "missing",
    "body-impostor",
    "crlf",
    "no-closing-lf",
    "wrong-name",
    "quoted-name",
    "field-order",
    "duplicate",
    "extra",
    "comment",
    "tag",
    "alias",
    "block",
    "unquoted",
    "trailing-json",
    "json-array",
    "empty-description",
    "blank-description",
    "long-description",
    "description-tab",
    "description-c1",
    "empty-body",
    "blank-body",
    "leading-document",
)


def malformed_document(case, name="alpha"):
    raw = document(name)
    if case == "missing":
        return b"# Plain Markdown\n"
    if case == "body-impostor":
        return b"# Prefix\n" + raw
    if case == "crlf":
        return raw.replace(b"\n", b"\r\n")
    if case == "no-closing-lf":
        return raw.replace(b"\n---\n#", b"\n---#")
    if case == "wrong-name":
        return raw.replace(f"name: {name}".encode(), b"name: different")
    if case == "quoted-name":
        return raw.replace(f"name: {name}".encode(), f'name: "{name}"'.encode())
    if case == "field-order":
        lines = raw.splitlines(keepends=True)
        lines[1], lines[2] = lines[2], lines[1]
        return b"".join(lines)
    if case in ("duplicate", "extra", "comment"):
        extra = {
            "duplicate": f"name: {name}\n".encode(),
            "extra": b"version: 1\n",
            "comment": b"# header comment\n",
        }[case]
        return raw.replace(b"\n---\n#", b"\n" + extra + b"---\n#")
    values = {
        "tag": '!!str "hello"',
        "alias": "*description",
        "block": "|\n  hello",
        "unquoted": "hello",
        "trailing-json": '"hello" true',
        "json-array": '["hello"]',
    }
    if case in values:
        return raw.replace(b'"Reviewed instruction"', values[case].encode())
    descriptions = {
        "empty-description": "",
        "blank-description": " ",
        "long-description": "a" * 1025,
        "description-tab": "hello\tworld",
        "description-c1": "hello\u0085world",
    }
    if case in descriptions:
        return document(name, descriptions[case])
    if case in ("empty-body", "blank-body"):
        return document(name, body=b"" if case == "empty-body" else b" \t\r\n")
    assert case == "leading-document"
    return b"---\n" + raw


@pytest.mark.parametrize("case", HEADER_CASES)
def test_canonical_header_rejects_general_yaml_and_metadata_lookalikes(case):
    arguments = candidate()
    content(arguments, "skills/alpha/SKILL.md", malformed_document(case))
    with pytest.raises(ValueError, match=PREFIX):
        check(arguments)


BAD_TEXT = (
    b"",
    b"\xff",
    b"\xef\xbb\xbf# body",
    b"#! /bin/sh\n",
    b"# body\x00",
    b"# body\x01",
    b"# body\x7f",
    "# body\u0085".encode(),
)


@pytest.mark.parametrize(
    "raw", BAD_TEXT, ids=["empty", "utf8", "bom", "shebang", "nul", "c0", "del", "c1"]
)
def test_every_selected_reference_receives_content_checks(raw):
    arguments = candidate()
    content(arguments, "skills/alpha/references/guide.md", raw)
    with pytest.raises(ValueError, match=PREFIX):
        check(arguments)


def test_reference_only_owner_is_rehashed_but_gets_no_curated_or_archive_claim():
    arguments = candidate(external=True)
    path = "skills/other/references/general.md"
    content(arguments, path, b"#!/bin/sh\nnot executed\n")
    result = check(arguments)
    assert result.unarchived_required_reference_paths == (path,)
    assert all(file.path != path for row in result.skills for file in row.files)
    index = next(
        i
        for i, row in enumerate(arguments["instruction_sources"].sources)
        if row.source_path == path
    )
    source_replace(arguments, index, source_bytes=b"different retained bytes")
    with pytest.raises(ValueError, match=PREFIX):
        check(arguments)


@pytest.mark.parametrize(
    "case",
    [
        "extra-file",
        "missing-reference",
        "unsupported-category",
        "undeclared-reference",
        "missing-source",
        "duplicate-source",
        "duplicate-reference",
    ],
)
def test_exact_source_closure_cannot_be_satisfied_by_suffixes_or_partial_coverage(case):
    arguments = candidate()
    prior = arguments["instruction_sources"]
    archive = arguments["archives"]
    first = archive.skills[0]
    declaration = strict_json(arguments["raw_registry"])
    if case == "extra-file":
        path, raw = "skills/alpha/references/extra.md", b"# Not retained\n"
        file = _SupportSkillArchiveFile(path, sha(raw), len(raw))
        first = dataclasses.replace(first, files=first.files + (file,))
        declaration["skills"][0]["files"].append({"path": path, "sha256": sha(raw)})
    elif case == "missing-reference":
        first = dataclasses.replace(
            first, files=tuple(f for f in first.files if not f.path.endswith("guide.md"))
        )
        declaration["skills"][0]["files"] = [
            f for f in declaration["skills"][0]["files"] if not f["path"].endswith("guide.md")
        ]
    elif case == "unsupported-category":
        values = {
            row.source_path.replace("references/guide.md", "assets/guide.md"): row.source_bytes
            for row in prior.sources
        }
        arguments = fabricate(values, declaration["skills"], ("skills/alpha/assets/guide.md",))
    elif case == "undeclared-reference":
        arguments["instruction_sources"] = dataclasses.replace(prior, required_reference_paths=())
    elif case == "missing-source":
        arguments["instruction_sources"] = dataclasses.replace(prior, sources=prior.sources[1:])
    elif case == "duplicate-source":
        arguments["instruction_sources"] = dataclasses.replace(
            prior, sources=prior.sources + prior.sources[:1]
        )
    elif case == "duplicate-reference":
        arguments["instruction_sources"] = dataclasses.replace(
            prior, required_reference_paths=prior.required_reference_paths * 2
        )
    if case in ("extra-file", "missing-reference"):
        arguments["archives"] = dataclasses.replace(archive, skills=(first,) + archive.skills[1:])
        registry(arguments, declaration)
    with pytest.raises(ValueError, match=PREFIX):
        check(arguments)


@pytest.mark.parametrize(
    "case", ["registry", "manifest-bytes", "manifest-digest", "archive-manifest"]
)
def test_both_snapshot_hash_joins_precede_json_interpretation(case, monkeypatch):
    arguments = candidate()
    if case == "registry":
        arguments["raw_registry"] += b" "
    elif case == "manifest-bytes":
        arguments["manifest"] = dataclasses.replace(arguments["manifest"], manifest_bytes=b"{}")
    elif case == "manifest-digest":
        arguments["manifest"] = dataclasses.replace(arguments["manifest"], manifest_sha256="f" * 64)
    else:
        arguments["archives"] = dataclasses.replace(arguments["archives"], manifest_sha256="f" * 64)
    monkeypatch.setattr(
        owner, "strict_json", lambda _: pytest.fail("mismatched snapshots parsed JSON")
    )
    with pytest.raises(ValueError, match=PREFIX):
        check(arguments)


@pytest.mark.parametrize(
    "case",
    [
        "source-hash",
        "packaged-hash",
        "retained-bytes",
        "source-carrier",
        "archive-hash",
        "archive-size",
        "bool-size",
        "negative-size",
        "oversize",
        "entrypoint-hash",
        "entrypoint-carrier",
    ],
)
def test_retained_source_and_archive_observations_must_agree(case):
    arguments = candidate()
    source = arguments["instruction_sources"].sources[0]
    old = arguments["archives"]
    first = old.skills[0]
    if case == "source-hash":
        source_replace(arguments, source_sha256="f" * 64)
    elif case == "packaged-hash":
        source_replace(arguments, packaged_source_sha256="f" * 64)
    elif case == "retained-bytes":
        source_replace(arguments, source_bytes=source.source_bytes + b"changed")
    elif case == "source-carrier":
        source_replace(arguments, artifact_id="different")
    elif case in ("entrypoint-hash", "entrypoint-carrier"):
        first = dataclasses.replace(
            first,
            **(
                {"entrypoint_sha256": "f" * 64}
                if case == "entrypoint-hash"
                else {"instruction_artifact_id": "different"}
            ),
        )
    else:
        changes = {
            "archive-hash": {"sha256": "f" * 64},
            "archive-size": {"size_bytes": 1},
            "bool-size": {"size_bytes": True},
            "negative-size": {"size_bytes": -1},
            "oversize": {"size_bytes": MIB + 1},
        }[case]
        first = dataclasses.replace(
            first, files=(dataclasses.replace(first.files[0], **changes),) + first.files[1:]
        )
    arguments["archives"] = dataclasses.replace(old, skills=(first,) + old.skills[1:])
    with pytest.raises(ValueError, match=PREFIX):
        check(arguments)


@pytest.mark.parametrize(
    "field,value",
    [
        ("artifact_id", "different"),
        ("artifact_digest", "f" * 64),
        ("entrypoint", "skills/alpha/OTHER.md"),
        ("content_kind", "executable"),
        ("version", ""),
        ("version", "x" * 513),
        ("version", "nul\x00version"),
        ("version", "\ud800"),
        ("version", 1),
    ],
    ids=[
        "artifact",
        "digest",
        "entrypoint",
        "kind",
        "empty-version",
        "513-version",
        "nul-version",
        "surrogate-version",
        "nonstring-version",
    ],
)
def test_typed_declaration_cannot_diverge_from_retained_archive(field, value):
    arguments = candidate()
    document_value = strict_json(arguments["raw_registry"])
    document_value["skills"][0][field] = value
    registry(arguments, document_value)
    with pytest.raises(ValueError, match=PREFIX):
        check(arguments)


@pytest.mark.parametrize(
    "raw",
    [b"", b"x" * (MIB + 1), "{}", bytearray(b"{}"), memoryview(b"{}"), HostileBytes(b"{}")],
    ids=["empty", "oversize", "text", "mutable", "view", "hostile"],
)
def test_snapshot_rejects_nonconcrete_and_unbounded_bytes_before_any_composition(raw):
    with pytest.raises(ValueError, match=PREFIX):
        owner._snapshot_support_skill_content(raw, threading.Event())


def test_snapshot_preserves_exact_immutable_limit_without_parsing():
    raw = b"x" * MIB
    assert owner._snapshot_support_skill_content(raw, threading.Event()) is raw


@pytest.mark.parametrize("count,accepted", [(500, True), (501, False)], ids=["500", "501"])
def test_typed_inventory_limit_includes_unreached_rows_without_inspecting_their_content(
    count, accepted
):
    arguments = candidate(names=("alpha",), references=False)
    value = strict_json(arguments["raw_registry"])
    # Only identity indexing is relevant for these constructed unreached rows.
    value["skills"].extend({"skill_id": "unreached-" + str(i)} for i in range(count - 1))
    registry(arguments, value)
    if accepted:
        assert tuple(row.skill_id for row in check(arguments).skills) == ("alpha",)
    else:
        with pytest.raises(ValueError, match=PREFIX):
            check(arguments)


def test_duplicate_typed_identity_is_not_hidden_by_unreached_rows():
    arguments = candidate()
    value = strict_json(arguments["raw_registry"])
    value["skills"].extend([{"skill_id": "unreached"}, {"skill_id": "unreached"}])
    registry(arguments, value)
    with pytest.raises(ValueError, match=PREFIX):
        check(arguments)


@pytest.mark.parametrize("count,accepted", [(64, True), (65, False)], ids=["64", "65"])
def test_selected_skills_and_sources_use_real_64_limits(count, accepted):
    arguments = candidate(names=tuple("skill-" + str(i) for i in range(count)), references=False)
    if accepted:
        assert len(check(arguments).skills) == count
    else:
        with pytest.raises(ValueError, match=PREFIX):
            check(arguments)


@pytest.mark.parametrize("count,accepted", [(30, True), (31, False)], ids=["30", "31"])
def test_role_limit_is_checked_with_matching_projections(count, accepted):
    arguments = candidate()
    roles = tuple("role-" + str(i) for i in range(count))
    arguments["archives"] = dataclasses.replace(
        arguments["archives"], selected_support_role_ids=roles, unchecked_core_role_ids=()
    )
    arguments["instruction_sources"] = dataclasses.replace(
        arguments["instruction_sources"], selected_support_role_ids=roles
    )
    if accepted:
        assert check(arguments).selected_support_role_ids == tuple(sorted(roles))
    else:
        with pytest.raises(ValueError, match=PREFIX):
            check(arguments)


@pytest.mark.parametrize(
    "size,accepted", [(MIB, True), (MIB + 1, False)], ids=["1mib", "1mib-plus-one"]
)
def test_retained_selected_source_byte_limit_is_exact(size, accepted):
    arguments = candidate(names=("alpha",), references=False)
    raw = document()
    content(arguments, "skills/alpha/SKILL.md", raw + b"x" * (size - len(raw)))
    if accepted:
        assert check(arguments).skills[0].files[0].size_bytes == size
    else:
        with pytest.raises(ValueError, match=PREFIX):
            check(arguments)


@pytest.mark.parametrize("extra,accepted", [(0, True), (1, False)], ids=["8mib", "8mib-plus-one"])
def test_reference_only_sources_count_toward_aggregate_limit(extra, accepted):
    raw = document()
    values = {"skills/alpha/SKILL.md": raw}
    refs = tuple(f"skills/other/references/file-{index}.md" for index in range(8))
    for index, path in enumerate(refs):
        values[path] = b"x" * (MIB if index < 7 else MIB - len(raw) + extra)
    assert sum(map(len, values.values())) == 8 * MIB + extra
    arguments = fabricate(values, [definition(source_skill("alpha"), raw=raw)], refs)
    if accepted:
        assert check(arguments).unarchived_required_reference_paths == refs
    else:
        with pytest.raises(ValueError, match=PREFIX):
            check(arguments)


@pytest.mark.parametrize("key", ["registry", "manifest"])
@pytest.mark.parametrize("extra,accepted", [(0, True), (1, False)], ids=["1mib", "1mib-plus-one"])
def test_retained_document_limits_are_checked_even_with_matching_hashes(key, extra, accepted):
    arguments = candidate()
    raw = arguments["raw_registry"] if key == "registry" else arguments["manifest"].manifest_bytes
    raw += b" " * (MIB + extra - len(raw))
    if key == "registry":
        arguments["raw_registry"] = raw
        arguments["archives"] = dataclasses.replace(arguments["archives"], registry_sha256=sha(raw))
    else:
        arguments["manifest"] = dataclasses.replace(
            arguments["manifest"], manifest_bytes=raw, manifest_sha256=sha(raw)
        )
        arguments["archives"] = dataclasses.replace(arguments["archives"], manifest_sha256=sha(raw))
    if accepted:
        assert len(check(arguments).skills) == 2
    else:
        with pytest.raises(ValueError, match=PREFIX):
            check(arguments)


@pytest.mark.parametrize(
    "case",
    [
        "archive-object",
        "source-object",
        "manifest-object",
        "skills-list",
        "source-list",
        "file-list",
        "role-mismatch",
        "skill-mismatch",
        "duplicate-skill",
        "duplicate-role",
        "duplicate-file",
        "bundle-projection",
        "oversized-roles",
        "oversized-sources",
    ],
)
def test_private_observations_are_closed_bounded_projections(case):
    arguments = candidate()
    archives, sources = arguments["archives"], arguments["instruction_sources"]
    if case.endswith("-object"):
        arguments[
            {
                "archive-object": "archives",
                "source-object": "instruction_sources",
                "manifest-object": "manifest",
            }[case]
        ] = object()
    elif case == "skills-list":
        arguments["archives"] = dataclasses.replace(archives, skills=list(archives.skills))
    elif case == "source-list":
        arguments["instruction_sources"] = dataclasses.replace(
            sources, sources=list(sources.sources)
        )
    elif case in ("file-list", "duplicate-file"):
        first = archives.skills[0]
        files = list(first.files) if case == "file-list" else first.files + first.files[:1]
        arguments["archives"] = dataclasses.replace(
            archives, skills=(dataclasses.replace(first, files=files),) + archives.skills[1:]
        )
    elif case == "role-mismatch":
        arguments["instruction_sources"] = dataclasses.replace(
            sources, selected_support_role_ids=("other",)
        )
    elif case == "skill-mismatch":
        arguments["instruction_sources"] = dataclasses.replace(
            sources, required_skill_ids=("alpha",)
        )
    elif case == "duplicate-skill":
        arguments["archives"] = dataclasses.replace(
            archives, skills=archives.skills + archives.skills[:1]
        )
    elif case == "duplicate-role":
        arguments["archives"] = dataclasses.replace(
            archives, selected_support_role_ids=("role-a", "role-a")
        )
    elif case == "bundle-projection":
        arguments["archives"] = dataclasses.replace(
            archives,
            bundles=(dataclasses.replace(archives.bundles[0], selected_skill_ids=("alpha",)),),
        )
    elif case == "oversized-roles":
        roles = tuple("role-" + str(i) for i in range(31))
        arguments["archives"] = dataclasses.replace(archives, selected_support_role_ids=roles)
        arguments["instruction_sources"] = dataclasses.replace(
            sources, selected_support_role_ids=roles
        )
    else:
        arguments["instruction_sources"] = dataclasses.replace(
            sources, sources=sources.sources * 22
        )
    with pytest.raises(ValueError, match=PREFIX):
        check(arguments)


@pytest.mark.parametrize("core", [(), ("managed-agent",)], ids=["empty", "core"])
def test_empty_selection_requires_no_sources_and_retains_unchecked_core(core):
    arguments = fabricate({}, [], (), roles=(), core=core)
    result = check(arguments)
    assert (
        result.skills
        == result.selected_support_role_ids
        == result.unarchived_required_reference_paths
        == ()
    )
    assert result.unchecked_core_role_ids == core
    arguments["instruction_sources"] = dataclasses.replace(
        arguments["instruction_sources"], required_reference_paths=("skills/other/references/a.md",)
    )
    with pytest.raises(ValueError, match=PREFIX):
        check(arguments)


@pytest.mark.parametrize("point", ["snapshot", "checker", "source-loop", "return"])
def test_cancellation_is_observed_at_bounded_processing_boundaries(monkeypatch, point):
    arguments = candidate()
    event = arguments["cancel_event"]
    if point in ("snapshot", "checker"):
        event.set()
    elif point == "source-loop":
        original_hash = owner.hashlib.sha256
        target = arguments["instruction_sources"].sources[0].source_bytes

        def cancel_after_source_hash(raw):
            result = original_hash(raw)
            if raw is target:
                event.set()
            return result

        monkeypatch.setattr(owner.hashlib, "sha256", cancel_after_source_hash)
    else:
        original = owner._protected_key.check_cancelled
        counts = []

        def checkpoint(cancel_event):
            counts.append(1)
            return original(cancel_event)

        monkeypatch.setattr(owner._protected_key, "check_cancelled", checkpoint)
        check(arguments)
        total = len(counts)
        assert total > 3
        counts.clear()
        stop = total

        def cancelled(cancel_event):
            counts.append(1)
            if len(counts) == stop:
                event.set()
            return original(cancel_event)

        monkeypatch.setattr(owner._protected_key, "check_cancelled", cancelled)
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        if point == "snapshot":
            owner._snapshot_support_skill_content(arguments["raw_registry"], event)
        else:
            check(arguments)


def test_malformed_native_text_never_leaks_parser_values_or_exception_chains():
    arguments = candidate()
    marker = "synthetic-untrusted-marker"
    content(
        arguments,
        "skills/alpha/SKILL.md",
        f'---\nname: alpha\ndescription: "{marker}\n---\n# body\n'.encode(),
    )
    with pytest.raises(ValueError, match=PREFIX) as caught:
        check(arguments)
    rendered = "".join(traceback.format_exception(caught.type, caught.value, caught.tb))
    assert marker not in str(caught.value)
    assert "JSONDecodeError" not in rendered and "UnicodeDecodeError" not in rendered
