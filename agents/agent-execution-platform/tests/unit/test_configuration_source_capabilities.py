"""Synthetic declaration correspondence; no signatures, grants or provider proof."""

import copy
import dataclasses
import hashlib
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from tests.unit.test_configuration_references import arguments, documents, mcp_documents, reseal
from tests.unit.test_github_connection_records import scope_document

from ai_support.configuration_references import _check_configuration_references
from ai_support.configuration_source_capabilities import (
    _check_source_capability_profiles,
    compile_github_source_scope_candidate,
)
from ai_support.contracts import canonical_json
from ai_support.credential_connections.github_records import GitHubScope

ROOT = Path(__file__).resolve().parents[2]


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def graph(include=True):
    profile, registry, manifest = documents()
    scope, _ = scope_document()
    scope["environment_id"] = profile["spec"]["configuration_repositories"][0]["environment_id"]
    fixtures = json.loads((ROOT / "docs/contracts/fixtures/domain.json").read_bytes())["fixtures"]
    source = copy.deepcopy(
        next(row["value"] for row in fixtures if row["name"] == "SourceProfile-valid")
    )
    for key in (
        "tenant_id",
        "application_project_id",
        "source_profile_id",
        "connection_id",
        "acquisition_identity_binding_id",
        "entitlement_resolver_id",
    ):
        source[key] = scope[key]
    source.update(
        provider="markdown",
        include_children=False,
        allowed_corpora=[scope["corpus_id"]],
        capability_manifest_digest=sha(canonical_json(scope)),
    )
    registry["sources"] = [source]
    registry["source_capability_profiles"] = [scope] if include else []
    seal(profile, registry, manifest)
    return profile, registry, manifest, scope


def seal(profile, registry, manifest):
    reseal(
        profile,
        registry,
        next(row for row in manifest["artifacts"] if row["artifact_id"] == "registry-v2"),
    )


def check(profile, registry, manifest):
    return _check_configuration_references(**arguments(profile, registry, manifest))


def candidate(registry, scope):
    raw = canonical_json(registry)
    return compile_github_source_scope_candidate(
        raw_registry=raw, raw_scope=canonical_json(scope), expected_registry_sha256=sha(raw)
    )


@pytest.mark.parametrize("include", [False, True])
def test_exact_candidate_add_or_replace_only_member_source_digest_and_inner_digest(include):
    p, registry, manifest, scope = graph(include)
    before = copy.deepcopy((p, registry, manifest, scope))
    replacement = copy.deepcopy(scope)
    replacement["object"]["commit_sha1"] = "b" * 40
    result = candidate(registry, replacement)
    expected = copy.deepcopy(registry)
    expected["source_capability_profiles"] = [replacement]
    expected["sources"][0]["capability_manifest_digest"] = sha(canonical_json(replacement))
    seal(p, expected, manifest)
    assert result.registry_bytes == canonical_json(expected)
    assert result.before_registry_sha256 == sha(canonical_json(registry))
    assert result.after_registry_sha256 == sha(result.registry_bytes)
    assert result.before_content_sha256 == registry["digest"]
    assert result.after_content_sha256 == expected["digest"]
    assert result.scope_sha256 == expected["sources"][0]["capability_manifest_digest"]
    assert result.qualified_for_runtime is False
    assert (registry, scope) == (before[1], before[3])
    assert expected["signature_ref"] == registry["signature_ref"]
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.registry_bytes = b""
    assert (
        check(p, expected, manifest).source_capability_references[0].scope_sha256
        == result.scope_sha256
    )


def test_all_scope_observations_immutable_sorted_and_unqualified():
    p, registry, manifest, scope = graph()
    other = copy.deepcopy(scope)
    other["source_profile_id"] = "a-unused"
    source = copy.deepcopy(registry["sources"][0])
    source.update(
        source_profile_id=other["source_profile_id"],
        capability_manifest_digest=sha(canonical_json(other)),
    )
    registry["sources"].append(source)
    registry["source_capability_profiles"].append(other)
    seal(p, registry, manifest)
    before = copy.deepcopy((p, registry, manifest))
    refs = check(p, registry, manifest).source_capability_references
    assert len(refs) == 2 and refs[0].source_profile_id == "a-unused"
    assert all(not ref.qualified_for_runtime for ref in refs)
    assert (p, registry, manifest) == before


@pytest.mark.parametrize(
    "case",
    [
        "tenant",
        "project",
        "source",
        "environment",
        "provider",
        "children",
        "corpus",
        "connection",
        "acquisition",
        "resolver",
        "digest",
        "duplicate_scope",
        "duplicate_source",
        "missing_source",
        "unused",
        "codec_repository",
        "codec_path",
        "codec_float",
    ],
)
def test_refusal_covers_every_source_join_and_unselected_member(case):
    p, registry, manifest, scope = graph()
    source = registry["sources"][0]
    field = {
        "tenant": "tenant_id",
        "project": "application_project_id",
        "source": "source_profile_id",
        "connection": "connection_id",
        "acquisition": "acquisition_identity_binding_id",
        "resolver": "entitlement_resolver_id",
    }.get(case)
    if field:
        source[field] = "substitution"
    elif case == "environment":
        scope["environment_id"] = "elsewhere"
    elif case == "provider":
        source["provider"] = "github"
    elif case == "children":
        source["include_children"] = True
    elif case == "corpus":
        source["allowed_corpora"].append("extra")
    elif case == "digest":
        source["capability_manifest_digest"] = "f" * 64
    elif case == "duplicate_scope":
        registry["source_capability_profiles"].append(copy.deepcopy(scope))
    elif case == "duplicate_source":
        registry["sources"].append(copy.deepcopy(source))
    elif case == "missing_source":
        registry["sources"] = []
    elif case == "unused":
        registry["source_capability_profiles"].append(dict(scope, source_profile_id="unused"))
    elif case == "codec_repository":
        scope["denial_repository"]["id"] = scope["repository"]["id"]
    elif case == "codec_path":
        scope["object"]["path"] = "界" * 100 + ".md"
    elif case == "codec_float":
        scope["app_id"] = 1.5
    seal(p, registry, manifest)
    before = copy.deepcopy((p, registry, manifest))
    with pytest.raises(ValueError):
        check(p, registry, manifest)
    with pytest.raises(ValueError):
        candidate(registry, scope)
    assert (p, registry, manifest) == before


@pytest.mark.parametrize(
    "case",
    [
        "v3",
        "missing_native",
        "missing_sources",
        "extra",
        "native_type",
        "source_type",
        "source_bound",
        "wrong_expected",
        "wrong_inner",
        "not_canonical",
        "too_large",
    ],
)
def test_candidate_refuses_noncurrent_incomplete_stale_and_oversized_inputs(case):
    _, registry, _, scope = graph()
    if case == "v3":
        registry["schema_version"] = 3
    elif case.startswith("missing_"):
        del registry[
            "native_protocols" if case == "missing_native" else "source_capability_profiles"
        ]
    elif case == "extra":
        registry["authority"] = True
    elif case == "native_type":
        registry["native_protocols"] = {}
    elif case == "source_type":
        registry["source_capability_profiles"] = {}
    elif case == "source_bound":
        registry["source_capability_profiles"] = [scope] * 101
    elif case == "wrong_inner":
        registry["digest"] = "b" * 64
    raw = canonical_json(registry)
    if case == "not_canonical":
        raw += b" "
    if case == "too_large":
        raw += b" " * 1_048_576
    expected = "0" * 64 if case == "wrong_expected" else sha(raw)
    with pytest.raises(ValueError, match="^configuration_source_capabilities_refused$"):
        compile_github_source_scope_candidate(
            raw_registry=raw, raw_scope=canonical_json(scope), expected_registry_sha256=expected
        )


@pytest.mark.parametrize("field", ["native_protocols", "source_capability_profiles"])
def test_explicit_empty_arrays_mcp_and_existing_model_workload_checks_survive(field):
    p, registry, manifest = mcp_documents()
    assert registry[field] == []
    result = check(p, registry, manifest)
    assert result.source_capability_references == ()
    assert result.mcp_references and result.model_references


@pytest.mark.parametrize("path", [".md", "readme.md", "docs/界.md", "a" * 252 + ".md"])
def test_existing_codec_path_edges_are_schema_valid(path):
    scope, _ = scope_document()
    scope["object"]["path"] = path
    GitHubScope(canonical_json(scope))
    schema = json.loads((ROOT / "docs/contracts/schemas/domain.schema.json").read_bytes())
    Draft202012Validator({**schema, "$ref": "#/$defs/GitHubScope"}).validate(scope)


def test_checker_uses_captured_schema_and_never_fetches_external_references(monkeypatch):
    p, registry, manifest, _ = graph()
    args = arguments(p, registry, manifest)
    schema = args["schema_snapshot"][0]
    schema["$defs"]["GitHubScope"] = {"$ref": "https://example.invalid/unavailable"}
    import urllib.request

    def forbidden(*args, **kwargs):
        pytest.fail("unexpected schema retrieval")

    monkeypatch.setattr(urllib.request, "urlopen", forbidden)
    with pytest.raises(ValueError):
        _check_source_capability_profiles(
            profile=p,
            registry=registry,
            schema=schema,
            expected_environment_id=args["expected_environment_id"],
        )


def test_permissions_are_explicit_and_built_in_roles_unchanged():
    first = (ROOT / "docs/contracts/human-access.json").read_bytes()
    assert first == (ROOT / "src/ai_support/data/current-human-access.json").read_bytes()
    value = json.loads(first)
    selected = {"project.knowledge.manage", "project.knowledge.import", "project.knowledge.read"}
    assert {
        row["key"]
        for row in value["permissions"]
        if row["key"] in selected and row["scope"] == "project" and row["custom_assignable"] is True
    } == selected
    for key, section in value.items():
        if key != "permissions":
            assert not any(permission in json.dumps(section) for permission in selected)


def test_candidate_does_not_publish_sign_spawn_or_connect(monkeypatch):
    import socket
    import subprocess

    _, registry, _, scope = graph()
    before = canonical_json(registry), canonical_json(scope)

    def forbidden(*args, **kwargs):
        pytest.fail("candidate attempted an external effect")

    for name in ("write_bytes", "write_text", "mkdir", "unlink", "rename", "replace"):
        monkeypatch.setattr(Path, name, forbidden)
    monkeypatch.setattr(socket, "socket", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    result = candidate(registry, scope)
    assert result.registry_bytes == before[0]
    assert (canonical_json(registry), canonical_json(scope)) == before


@pytest.mark.parametrize(
    "case",
    [
        "extra",
        "missing",
        "unsafe_integer",
        "negative",
        "bool",
        "payload_bound",
        "path_depth",
        "path_segment_bytes",
        "denial_name",
        "noncanonical",
    ],
)
def test_existing_scope_codec_is_the_final_closed_record_oracle(case):
    _, registry, _, scope = graph()
    scope = copy.deepcopy(scope)
    if case == "extra":
        scope["authority"] = True
    elif case == "missing":
        del scope["denial_evidence_ref"]
    elif case in {"unsafe_integer", "negative", "bool"}:
        scope["app_id"] = {"unsafe_integer": 2**53, "negative": -1, "bool": True}[case]
    elif case == "payload_bound":
        scope["object"]["maximum_bytes"] = 1_048_577
    elif case == "path_depth":
        scope["object"]["path"] = "a/" * 16 + "file.md"
    elif case == "path_segment_bytes":
        scope["object"]["path"] = "界" * 100 + ".md"
    elif case == "denial_name":
        scope["denial_repository"].update(
            owner_login=scope["repository"]["owner_login"], name=scope["repository"]["name"]
        )
    # The ordinary encoder correctly refuses this integer before transport;
    # supply raw JSON to exercise the candidate's own byte boundary as well.
    raw = (
        json.dumps(scope, sort_keys=True, separators=(",", ":")).encode()
        if case == "unsafe_integer"
        else canonical_json(scope)
    )
    if case == "noncanonical":
        raw += b" "
    with pytest.raises(ValueError, match="^configuration_source_capabilities_refused$"):
        compile_github_source_scope_candidate(
            raw_registry=canonical_json(registry),
            raw_scope=raw,
            expected_registry_sha256=sha(canonical_json(registry)),
        )
