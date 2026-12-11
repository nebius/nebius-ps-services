"""Defensive component controls; constructed observations prove no authentication."""

import copy
import dataclasses
import threading
import traceback

import pytest
from tests.unit.test_configuration_agent_catalog_sources import HostileBytes, sha
from tests.unit.test_configuration_support_role_bindings import encoded
from tests.unit.test_configuration_support_skill_requirements import (
    candidate as requirement_candidate,
)
from tests.unit.test_configuration_support_skill_requirements import definition, source_skill

from ai_support import configuration_support_skill_artifact_references as owner
from ai_support.configuration_support_instruction_sources import _SupportInstructionSource
from ai_support.configuration_support_skill_requirements import (
    _SupportRoleSkillRequirements,
    _SupportSkillRequirements,
)
from ai_support.contracts import strict_json
from ai_support.release_manifest import VerifiedManifest

LIMIT = 1024 * 1024
PREFIX = r"^configuration_support_skill_artifact_references_[a-z_]+$"


def replace_registry(arguments, registry):
    raw = encoded(registry)
    arguments["raw_registry"] = raw
    arguments["references"] = dataclasses.replace(arguments["references"], registry_sha256=sha(raw))
    arguments["skill_requirements"] = dataclasses.replace(
        arguments["skill_requirements"], registry_sha256=sha(raw)
    )


def replace_manifest(arguments, manifest):
    raw = encoded(manifest)
    arguments["manifest"] = dataclasses.replace(
        arguments["manifest"], manifest_bytes=raw, manifest_sha256=sha(raw)
    )
    arguments["references"] = dataclasses.replace(arguments["references"], manifest_sha256=sha(raw))


def candidate():
    """Explicit expected closures, not a call to the checker being tested."""
    prior = requirement_candidate()
    manifest = {
        "artifacts": [
            {
                "artifact_id": row.artifact_id,
                "kind": "skill_bundle",
                "digest": sha(row.source_bytes),
            }
            for row in prior["instruction_sources"].sources
        ]
    }
    raw = encoded(manifest)
    verified = VerifiedManifest(raw, sha(raw), "release", "signer", *(["a" * 64] * 5))
    return dict(
        raw_registry=prior["raw_registry"],
        manifest=verified,
        references=dataclasses.replace(prior["references"], manifest_sha256=sha(raw)),
        instruction_sources=prior["instruction_sources"],
        skill_requirements=_SupportSkillRequirements(
            (
                _SupportRoleSkillRequirements("role-b", ("beta",), ("common", "beta"), (), ()),
                _SupportRoleSkillRequirements("role-a", ("alpha",), ("common", "alpha"), (), ()),
            ),
            ("managed-agent",),
            sha(prior["raw_registry"]),
        ),
        cancel_event=threading.Event(),
    )


def check(arguments):
    return owner._check_support_skill_artifact_references(**arguments)


def replace_source(arguments, index=0, **changes):
    sources = arguments["instruction_sources"]
    rows = list(sources.sources)
    rows[index] = dataclasses.replace(rows[index], **changes)
    arguments["instruction_sources"] = dataclasses.replace(sources, sources=tuple(rows))


@pytest.mark.parametrize("separate", [False, True], ids=["same-carrier", "separate-bundle"])
def test_reference_and_content_joins_are_independent_and_never_archive_proof(separate):
    arguments = candidate()
    registry = strict_json(arguments["raw_registry"])
    if separate:
        manifest = strict_json(arguments["manifest"].manifest_bytes)
        manifest["artifacts"].append(
            {"artifact_id": "declared-bundle", "kind": "skill_bundle", "digest": "b" * 64}
        )
        for row in registry["skills"]:
            row.update(artifact_id="declared-bundle", artifact_digest="b" * 64, version="99.0.0")
            row["files"].append({"path": "unexamined/OTHER.md", "sha256": "c" * 64})
        replace_manifest(arguments, manifest)
        replace_registry(arguments, registry)
    before = copy.deepcopy({k: v for k, v in arguments.items() if k != "cancel_event"})
    result = check(arguments)
    assert tuple(row.skill_id for row in result.skills) == ("alpha", "beta", "common")
    assert result.selected_support_role_ids == ("role-a", "role-b")
    assert result.unchecked_core_role_ids == ("managed-agent",)
    assert result.registry_sha256 == sha(arguments["raw_registry"])
    assert result.manifest_sha256 == sha(arguments["manifest"].manifest_bytes)
    for row in result.skills:
        expected = ("# Fixture " + row.skill_id + "\n").encode()
        assert row.entrypoint == "skills/" + row.skill_id + "/SKILL.md"
        assert row.entrypoint_sha256 == sha(expected)
        assert row.instruction_artifact_id == "instruction-" + row.skill_id
        assert row.artifact_id == ("declared-bundle" if separate else row.instruction_artifact_id)
        assert row.artifact_digest == ("b" * 64 if separate else sha(expected))
    for value in (result, *result.skills):
        assert value.qualified_for_runtime is False
        assert not hasattr(value, "__dict__")
        assert "alpha" not in repr(value) and "declared-bundle" not in repr(value)
        with pytest.raises(dataclasses.FrozenInstanceError):
            value.qualified_for_runtime = True
        # Supported CPython 3.12/3.13 differ in the init=False error class.
        with pytest.raises((TypeError, ValueError), match="init=False"):
            dataclasses.replace(value, qualified_for_runtime=True)
        assert all(
            not hasattr(value, field)
            for field in (
                "archive_verified",
                "files_verified",
                "artifact_membership_verified",
                "tool_grants",
            )
        )
    assert before == {k: v for k, v in arguments.items() if k != "cancel_event"}


@pytest.mark.parametrize("core", [(), ("managed-agent",)], ids=["empty", "core-only"])
def test_empty_union_requires_identity_joins_but_no_typed_or_support_content(core):
    arguments = candidate()
    arguments["skill_requirements"] = _SupportSkillRequirements((), core, sha(b"{}"))
    arguments["instruction_sources"] = dataclasses.replace(
        arguments["instruction_sources"],
        selected_support_role_ids=(),
        required_skill_ids=(),
        sources=(object(),),
    )
    replace_registry(arguments, {})
    replace_manifest(arguments, {})
    result = check(arguments)
    assert result.skills == result.selected_support_role_ids == ()
    assert result.unchecked_core_role_ids == core
    arguments["references"] = dataclasses.replace(arguments["references"], registry_sha256="f" * 64)
    with pytest.raises(ValueError, match=PREFIX):
        check(arguments)


@pytest.mark.parametrize(
    "side", ["references-registry", "requirements-registry", "manifest", "references-manifest"]
)
def test_snapshot_hash_mismatch_rejects_before_json_interpretation(side, monkeypatch):
    arguments = candidate()
    if side == "manifest":
        arguments["manifest"] = dataclasses.replace(arguments["manifest"], manifest_sha256="f" * 64)
    else:
        key = "skill_requirements" if side == "requirements-registry" else "references"
        field = "manifest_sha256" if side == "references-manifest" else "registry_sha256"
        arguments[key] = dataclasses.replace(arguments[key], **{field: "f" * 64})
    monkeypatch.setattr(
        owner, "strict_json", lambda _: pytest.fail("identity mismatch parsed JSON")
    )
    with pytest.raises(ValueError, match=PREFIX):
        check(arguments)


@pytest.mark.parametrize(
    "raw",
    [b"", b"x" * (LIMIT + 1), "{}", bytearray(b"{}"), memoryview(b"{}"), HostileBytes(b"{}")],
    ids=["empty", "oversized", "text", "bytearray", "memoryview", "hostile-bytes"],
)
def test_snapshot_requires_bounded_concrete_immutable_bytes(raw):
    with pytest.raises(ValueError, match=PREFIX):
        owner._snapshot_support_skill_artifact_registry(raw, threading.Event())


def test_snapshot_accepts_exact_limit_without_copy_or_interpretation():
    raw = b"x" * LIMIT
    assert owner._snapshot_support_skill_artifact_registry(raw, threading.Event()) is raw


@pytest.mark.parametrize(
    "raw",
    [b"", b"x" * (LIMIT + 1), "{}", bytearray(b"{}"), HostileBytes(b"{}")],
    ids=["empty", "oversized", "text", "mutable", "hostile"],
)
def test_retained_manifest_requires_concrete_bounded_bytes(raw):
    arguments = candidate()
    arguments["manifest"] = dataclasses.replace(arguments["manifest"], manifest_bytes=raw)
    with pytest.raises(ValueError, match=PREFIX):
        check(arguments)


@pytest.mark.parametrize("side", ["registry", "manifest"])
@pytest.mark.parametrize(
    "raw",
    [b'{"private-marker":0,"private-marker":1}', b"{", b"[]"],
    ids=["duplicate", "malformed", "nonobject"],
)
def test_strict_json_rejections_do_not_echo_supplied_content(side, raw):
    arguments = candidate()
    if side == "registry":
        arguments["raw_registry"] = raw
        for key in ("references", "skill_requirements"):
            arguments[key] = dataclasses.replace(arguments[key], registry_sha256=sha(raw))
    else:
        arguments["manifest"] = dataclasses.replace(
            arguments["manifest"], manifest_bytes=raw, manifest_sha256=sha(raw)
        )
        arguments["references"] = dataclasses.replace(
            arguments["references"], manifest_sha256=sha(raw)
        )
    with pytest.raises(ValueError, match=PREFIX) as raised:
        check(arguments)
    assert "private-marker" not in "".join(traceback.format_exception(raised.value))


@pytest.mark.parametrize(
    "case",
    [
        "role-missing",
        "role-extra",
        "role-duplicate",
        "skill-missing",
        "skill-extra",
        "skill-duplicate",
        "role-required-duplicate",
    ],
)
def test_retained_role_and_skill_sets_must_be_exact(case):
    arguments = candidate()
    instructions = arguments["instruction_sources"]
    if case.startswith("role-") and case != "role-required-duplicate":
        selected = {
            "role-missing": ("role-a",),
            "role-extra": ("role-a", "role-b", "role-c"),
            "role-duplicate": ("role-a", "role-b", "role-b"),
        }[case]
        arguments["instruction_sources"] = dataclasses.replace(
            instructions, selected_support_role_ids=selected
        )
    elif case == "role-required-duplicate":
        requirements = arguments["skill_requirements"]
        row = dataclasses.replace(
            requirements.roles[0], required_skill_ids=("beta", "common", "common")
        )
        arguments["skill_requirements"] = dataclasses.replace(
            requirements, roles=(row, requirements.roles[1])
        )
    else:
        required = {
            "skill-missing": ("alpha", "beta"),
            "skill-extra": ("alpha", "beta", "common", "unused"),
            "skill-duplicate": ("alpha", "beta", "common", "common"),
        }[case]
        arguments["instruction_sources"] = dataclasses.replace(
            instructions, required_skill_ids=required
        )
    with pytest.raises(ValueError, match=PREFIX):
        check(arguments)


@pytest.mark.parametrize(
    "case",
    [
        "missing-skill",
        "duplicate-skill",
        "missing-artifact",
        "duplicate-artifact",
        "wrong-kind",
        "wrong-digest",
    ],
)
def test_selected_identity_and_signed_artifact_resolution(case):
    arguments = candidate()
    registry, manifest = (
        strict_json(arguments["raw_registry"]),
        strict_json(arguments["manifest"].manifest_bytes),
    )
    if case == "missing-skill":
        registry["skills"].pop(0)
    elif case == "duplicate-skill":
        registry["skills"].append(copy.deepcopy(registry["skills"][0]))
    elif case == "missing-artifact":
        registry["skills"][0]["artifact_id"] = "private-missing-artifact"
    elif case == "duplicate-artifact":
        manifest["artifacts"].append(copy.deepcopy(manifest["artifacts"][0]))
    elif case == "wrong-kind":
        manifest["artifacts"][0]["kind"] = "schema"
    else:
        registry["skills"][0]["artifact_digest"] = "e" * 64
    replace_registry(arguments, registry)
    replace_manifest(arguments, manifest)
    with pytest.raises(ValueError, match=PREFIX) as raised:
        check(arguments)
    assert "private-missing-artifact" not in str(raised.value)


@pytest.mark.parametrize(
    "case",
    [
        "absent",
        "hash",
        "duplicate-entrypoint",
        "duplicate-other",
        "extra-key",
        "missing-key",
        "nonobject",
        "empty",
        "not-list",
    ],
)
def test_selected_file_declarations_are_closed_unique_and_have_exact_entrypoint(case):
    arguments = candidate()
    registry = strict_json(arguments["raw_registry"])
    row = registry["skills"][0]
    file = row["files"][0]
    other = {"path": "unverified/OTHER.md", "sha256": "c" * 64}
    if case == "absent":
        row["files"] = [other]
    elif case == "hash":
        file["sha256"] = "f" * 64
    elif case == "duplicate-entrypoint":
        row["files"].append({**file, "sha256": "f" * 64})
    elif case == "duplicate-other":
        row["files"].extend([other, {**other, "sha256": "d" * 64}])
    elif case == "extra-key":
        file["authority"] = "unexpected"
    elif case == "missing-key":
        del file["sha256"]
    elif case == "nonobject":
        row["files"] = ["a"]
    elif case == "empty":
        row["files"] = []
    else:
        row["files"] = {}
    replace_registry(arguments, registry)
    with pytest.raises(ValueError, match=PREFIX):
        check(arguments)


@pytest.mark.parametrize(
    "path",
    [
        "",
        "/absolute.md",
        "../up.md",
        "a/./b.md",
        "a//b.md",
        "a/",
        "a\\b.md",
        "a%2fb.md",
        "é.md",
        "a\x00.md",
        "a" * 513,
    ],
    ids=[
        "empty",
        "absolute",
        "parent",
        "dot",
        "empty-component",
        "trailing",
        "backslash",
        "percent",
        "unicode",
        "nul",
        "over-limit",
    ],
)
def test_unverified_other_file_paths_still_obey_closed_path_grammar(path):
    arguments = candidate()
    registry = strict_json(arguments["raw_registry"])
    registry["skills"][0]["files"].append({"path": path, "sha256": "a" * 64})
    replace_registry(arguments, registry)
    with pytest.raises(ValueError, match=PREFIX):
        check(arguments)


@pytest.mark.parametrize(
    "digest",
    ["F" * 64, "0" * 63, "g" * 64, "", None],
    ids=["upper", "short", "nonhex", "empty", "null"],
)
def test_other_file_hashes_remain_bounded_lowercase_sha256(digest):
    arguments = candidate()
    registry = strict_json(arguments["raw_registry"])
    registry["skills"][0]["files"].append({"path": "other.md", "sha256": digest})
    replace_registry(arguments, registry)
    with pytest.raises(ValueError, match=PREFIX):
        check(arguments)


@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "duplicate",
        "bytes",
        "claimed-hash",
        "packaged-hash",
        "empty-bytes",
        "oversized-bytes",
        "hostile-bytes",
        "bad-carrier-id",
    ],
)
def test_retained_source_inconsistencies_are_defensive_not_signature_evidence(case):
    arguments = candidate()
    sources = arguments["instruction_sources"]
    if case in {"missing", "duplicate"}:
        rows = sources.sources[1:] if case == "missing" else (*sources.sources, sources.sources[0])
        arguments["instruction_sources"] = dataclasses.replace(sources, sources=rows)
    else:
        changes = {
            "bytes": {"source_bytes": b"replacement"},
            "claimed-hash": {"source_sha256": "f" * 64},
            "packaged-hash": {"packaged_source_sha256": "f" * 64},
            "empty-bytes": {"source_bytes": b""},
            "oversized-bytes": {"source_bytes": b"x" * (LIMIT + 1)},
            "hostile-bytes": {"source_bytes": HostileBytes(b"x")},
            "bad-carrier-id": {"artifact_id": "bad\x00identity"},
        }[case]
        replace_source(arguments, **changes)
    with pytest.raises(ValueError, match=PREFIX):
        check(arguments)


class HostileTuple(tuple):
    def __iter__(self):
        raise AssertionError("must reject tuple subclass before iteration")


class HostileObservation:
    def __getattribute__(self, name):
        raise AssertionError("must reject an unrecognized record before attribute access")


@pytest.mark.parametrize(
    "field", ["manifest", "references", "instruction_sources", "skill_requirements"]
)
def test_unrecognized_observation_records_are_not_interpreted(field):
    arguments = candidate()
    arguments[field] = HostileObservation()
    with pytest.raises(ValueError, match=PREFIX):
        check(arguments)


@pytest.mark.parametrize("field", ["roles", "required", "sources", "selected"])
def test_observation_tuple_subclasses_are_not_iterated(field):
    arguments = candidate()
    if field == "roles":
        old = arguments["skill_requirements"]
        arguments["skill_requirements"] = dataclasses.replace(old, roles=HostileTuple(old.roles))
    else:
        old = arguments["instruction_sources"]
        name = {
            "required": "required_skill_ids",
            "sources": "sources",
            "selected": "selected_support_role_ids",
        }[field]
        arguments["instruction_sources"] = dataclasses.replace(
            old, **{name: HostileTuple(getattr(old, name))}
        )
    with pytest.raises(ValueError, match=PREFIX):
        check(arguments)


@pytest.mark.parametrize(
    "identity,valid",
    [
        ("é" * 512, True),
        ("é" * 513, False),
        ("\ud800", False),
        ("private\x00id", False),
        ("", False),
    ],
    ids=["unicode-limit", "unicode-over", "surrogate", "nul", "empty"],
)
def test_artifact_ids_are_character_bounded_utf8_not_ascii_byte_bounded(identity, valid):
    arguments = candidate()
    registry, manifest = (
        strict_json(arguments["raw_registry"]),
        strict_json(arguments["manifest"].manifest_bytes),
    )
    registry["skills"][0]["artifact_id"] = identity
    manifest["artifacts"][0]["artifact_id"] = identity
    replace_registry(arguments, registry)
    replace_manifest(arguments, manifest)
    if valid:
        assert check(arguments).skills[0].artifact_id == identity
    else:
        with pytest.raises(ValueError, match=PREFIX):
            check(arguments)


@pytest.mark.parametrize("kind,limit", [("skills", 500), ("artifacts", 200), ("files", 500)])
@pytest.mark.parametrize("overflow", [False, True])
def test_exact_inventory_and_file_count_boundaries(kind, limit, overflow):
    arguments = candidate()
    registry, manifest = (
        strict_json(arguments["raw_registry"]),
        strict_json(arguments["manifest"].manifest_bytes),
    )
    count = limit + overflow
    if kind == "skills":
        registry["skills"].extend(
            definition(source_skill("unused-" + str(i))) for i in range(count - 3)
        )
    elif kind == "artifacts":
        manifest["artifacts"].extend(
            {"artifact_id": "unused-" + str(i), "kind": "skill_bundle", "digest": "a" * 64}
            for i in range(count - 3)
        )
    else:
        registry["skills"][0]["files"].extend(
            {"path": "unused/" + str(i) + ".md", "sha256": "a" * 64} for i in range(count - 1)
        )
    replace_registry(arguments, registry)
    replace_manifest(arguments, manifest)
    if overflow:
        with pytest.raises(ValueError, match=PREFIX):
            check(arguments)
    else:
        assert len(check(arguments).skills) == 3


@pytest.mark.parametrize("count,valid", [(30, True), (31, False)])
def test_selected_role_count_boundary(count, valid):
    arguments = candidate()
    roles = tuple(
        _SupportRoleSkillRequirements(
            "role-" + str(i), ("alpha",), ("alpha", "beta", "common"), (), ()
        )
        for i in range(count)
    )
    arguments["skill_requirements"] = dataclasses.replace(
        arguments["skill_requirements"], roles=roles, unchecked_core_role_ids=()
    )
    arguments["instruction_sources"] = dataclasses.replace(
        arguments["instruction_sources"],
        selected_support_role_ids=tuple(row.role_id for row in roles),
    )
    if valid:
        assert len(check(arguments).selected_support_role_ids) == count
    else:
        with pytest.raises(ValueError, match=PREFIX):
            check(arguments)


@pytest.mark.parametrize("count,valid", [(64, True), (65, False)])
@pytest.mark.parametrize("split", [False, True], ids=["one-role", "aggregate-union"])
def test_reached_skill_and_union_count_boundaries(count, valid, split):
    arguments = candidate()
    registry, manifest = strict_json(arguments["raw_registry"]), {"artifacts": []}
    definitions, sources = [], []
    for i in range(count):
        identity = "skill-" + str(i)
        raw = (identity + "\n").encode()
        row = definition(source_skill(identity), raw=raw)
        definitions.append(row)
        sources.append(
            _SupportInstructionSource(
                row["entrypoint"], row["artifact_id"], raw, sha(raw), sha(raw)
            )
        )
        manifest["artifacts"].append(
            {"artifact_id": row["artifact_id"], "kind": "skill_bundle", "digest": sha(raw)}
        )
    required = tuple(row["skill_id"] for row in definitions)
    groups = (required[:32], required[32:]) if split else (required,)
    roles = tuple(
        _SupportRoleSkillRequirements("role-" + str(i), group, group, (), ())
        for i, group in enumerate(groups)
    )
    arguments["skill_requirements"] = dataclasses.replace(
        arguments["skill_requirements"], roles=roles
    )
    arguments["instruction_sources"] = dataclasses.replace(
        arguments["instruction_sources"],
        sources=tuple(sources),
        selected_support_role_ids=tuple(row.role_id for row in roles),
        required_skill_ids=required,
    )
    registry["skills"] = definitions
    replace_registry(arguments, registry)
    replace_manifest(arguments, manifest)
    if valid:
        assert len(check(arguments).skills) == count
    else:
        with pytest.raises(ValueError, match=PREFIX):
            check(arguments)


@pytest.mark.parametrize("count,valid", [(64, True), (65, False)])
def test_retained_source_count_includes_nonentrypoint_references(count, valid):
    arguments = candidate()
    old = arguments["instruction_sources"]
    extras = tuple(
        _SupportInstructionSource(
            "skills/alpha/references/" + str(i) + ".md",
            "reference-" + str(i),
            b"reference",
            sha(b"reference"),
            sha(b"reference"),
        )
        for i in range(count - len(old.sources))
    )
    arguments["instruction_sources"] = dataclasses.replace(old, sources=(*old.sources, *extras))
    if valid:
        assert len(check(arguments).skills) == 3
    else:
        with pytest.raises(ValueError, match=PREFIX):
            check(arguments)


@pytest.mark.parametrize("size,valid", [(256, True), (257, False)])
def test_canonical_entrypoint_path_length_boundary(size, valid):
    arguments = candidate()
    registry = strict_json(arguments["raw_registry"])
    row = registry["skills"][0]
    prefix, suffix = "skills/alpha/", ".md"
    path = prefix + "a" * (size - len(prefix) - len(suffix)) + suffix
    row["entrypoint"] = row["files"][0]["path"] = path
    replace_source(arguments, source_path=path)
    replace_registry(arguments, registry)
    if valid:
        assert check(arguments).skills[0].entrypoint == path
    else:
        with pytest.raises(ValueError, match=PREFIX):
            check(arguments)


def test_nonentrypoint_file_path_exact512_characters_is_a_declaration_only():
    arguments = candidate()
    registry = strict_json(arguments["raw_registry"])
    registry["skills"][0]["files"].append({"path": "a" * 512, "sha256": "a" * 64})
    replace_registry(arguments, registry)
    assert len(check(arguments).skills) == 3


@pytest.mark.parametrize("count,valid", [(8, True), (9, False)])
def test_total_retained_instruction_bytes_boundary(count, valid):
    arguments = candidate()
    registry, manifest = strict_json(arguments["raw_registry"]), {"artifacts": []}
    rows, sources = [], []
    raw = b"x" * LIMIT
    for i in range(count):
        identity = "skill-" + str(i)
        rows.append(definition(source_skill(identity), raw=raw))
        sources.append(
            _SupportInstructionSource(
                rows[-1]["entrypoint"], rows[-1]["artifact_id"], raw, sha(raw), sha(raw)
            )
        )
        manifest["artifacts"].append(
            {"artifact_id": rows[-1]["artifact_id"], "kind": "skill_bundle", "digest": sha(raw)}
        )
    required = tuple(row["skill_id"] for row in rows)
    registry["skills"] = rows
    arguments["skill_requirements"] = dataclasses.replace(
        arguments["skill_requirements"],
        roles=(_SupportRoleSkillRequirements("role-a", required, required, (), ()),),
    )
    arguments["instruction_sources"] = dataclasses.replace(
        arguments["instruction_sources"],
        sources=tuple(sources),
        selected_support_role_ids=("role-a",),
        required_skill_ids=required,
    )
    replace_registry(arguments, registry)
    replace_manifest(arguments, manifest)
    if valid:
        assert len(check(arguments).skills) == count
    else:
        with pytest.raises(ValueError, match=PREFIX):
            check(arguments)


def test_unreached_typed_artifact_and_file_declarations_are_not_certified():
    arguments = candidate()
    registry = strict_json(arguments["raw_registry"])
    unused = definition(source_skill("unused"))
    unused.update(
        artifact_id="missing-optional",
        artifact_digest="e" * 64,
        files=[{"path": "unproved.md", "sha256": "f" * 64}],
    )
    registry["skills"].append(unused)
    replace_registry(arguments, registry)
    assert tuple(row.skill_id for row in check(arguments).skills) == ("alpha", "beta", "common")


def test_duplicate_instruction_carrier_identity_is_not_a_second_authenticated_source():
    arguments = candidate()
    replace_source(arguments, artifact_id=arguments["instruction_sources"].sources[1].artifact_id)
    with pytest.raises(ValueError, match=PREFIX):
        check(arguments)


@pytest.mark.parametrize("phase", ["snapshot", "before-check", "during-iteration"])
def test_cancellation_never_returns_partial_reference_results(phase, monkeypatch):
    arguments = candidate()
    event = arguments["cancel_event"]
    if phase != "during-iteration":
        event.set()
    else:
        original = owner._protected_key.check_cancelled
        calls = []

        def cancel(value):
            calls.append(value)
            if len(calls) == 5:
                event.set()
            return original(value)

        monkeypatch.setattr(owner._protected_key, "check_cancelled", cancel)
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        if phase == "snapshot":
            owner._snapshot_support_skill_artifact_registry(arguments["raw_registry"], event)
        else:
            check(arguments)
