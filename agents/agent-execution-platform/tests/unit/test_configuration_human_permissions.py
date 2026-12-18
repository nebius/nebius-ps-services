"""Pure vocabulary joins; synthetic declarations do not authenticate a release."""

import copy
import dataclasses
import hashlib
import json
import traceback
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker
from tests.unit.test_configuration_references import documents

from ai_support.configuration_artifacts import _schemas
from ai_support.configuration_human_permissions import _check_human_permission_catalog
from ai_support.contracts import DATA, canonical_json

LIMIT = 1024 * 1024
BYTE_FIELDS = (
    "profile_bytes",
    "raw_manifest",
    "raw_permission_catalog",
    "packaged_permission_catalog",
)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


@pytest.fixture(scope="module")
def candidate():
    profile, _, manifest = documents()
    catalog = (DATA / "current-human-access.json").read_bytes()
    profile["spec"]["human_access"]["permission_catalog_digest"] = sha(catalog)
    artifact = copy.deepcopy(manifest["artifacts"][-1])
    artifact.update(artifact_id="private-human-vocabulary", digest=sha(catalog))
    for evidence in artifact["evidence"]:
        evidence["subject_digest"] = artifact["digest"]
    manifest["artifacts"].append(artifact)
    return {
        "profile_bytes": canonical_json(profile),
        "raw_manifest": canonical_json(manifest),
        "raw_permission_catalog": catalog,
        "packaged_permission_catalog": catalog,
        "registry_artifact_id": "registry-v2",
    }


@pytest.fixture
def inputs(candidate):
    return candidate.copy()


def changed_catalog(inputs, raw):
    """Synthetic owner snapshots for bounds tests, never installed-state proof."""
    profile = json.loads(inputs["profile_bytes"])
    manifest = json.loads(inputs["raw_manifest"])
    profile["spec"]["human_access"]["permission_catalog_digest"] = sha(raw)
    manifest["artifacts"][-1]["digest"] = sha(raw)
    inputs.update(
        profile_bytes=canonical_json(profile),
        raw_manifest=canonical_json(manifest),
        raw_permission_catalog=raw,
        packaged_permission_catalog=raw,
    )


def test_current_packaged_catalog_and_schema_valid_declarations(inputs):
    schema = _schemas()[0]
    for definition, raw in (
        ("DeploymentProfile", inputs["profile_bytes"]),
        ("ReleaseManifest", inputs["raw_manifest"]),
    ):
        Draft202012Validator(
            {**schema, "$ref": "#/$defs/" + definition}, format_checker=FormatChecker()
        ).validate(json.loads(raw))
    before = inputs.copy()
    catalog_path = DATA / "current-human-access.json"
    packaged_before = catalog_path.read_bytes()
    result = _check_human_permission_catalog(**inputs)
    assert result.artifact_id == "private-human-vocabulary"
    assert result.catalog_bytes == packaged_before
    assert result.catalog_sha256 == result.packaged_catalog_sha256 == sha(packaged_before)
    assert inputs == before
    assert catalog_path.read_bytes() == packaged_before
    source_catalog = Path(__file__).resolve().parents[2] / "docs/contracts/human-access.json"
    assert source_catalog.read_bytes() == packaged_before


def test_result_is_private_frozen_and_cannot_claim_runtime(inputs):
    result = _check_human_permission_catalog(**inputs)
    assert result.qualified_for_runtime is False
    assert not hasattr(result, "dependency_closure_verified")
    assert not hasattr(result, "__dict__")
    assert result.artifact_id not in repr(result)
    assert "builtin_roles" not in repr(result)
    assert result.catalog_sha256 not in repr(result)
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.catalog_bytes = b"changed"
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.qualified_for_runtime = True
    with pytest.raises((ValueError, TypeError), match="init=False"):
        dataclasses.replace(result, qualified_for_runtime=True)


class HookBytes(bytes):
    def __len__(self):
        pytest.fail("custom input hook called")


@pytest.mark.parametrize("field", BYTE_FIELDS)
@pytest.mark.parametrize(
    "value",
    [b"", b"x" * (LIMIT + 1), "{}", bytearray(b"{}"), memoryview(b"{}"), HookBytes(b"{}")],
    ids=["empty", "oversized", "text", "mutable", "view", "subclass"],
)
def test_concrete_bounded_snapshots_before_parse(inputs, field, value):
    inputs[field] = value
    with pytest.raises(ValueError, match="^configuration_human_permissions_bytes$"):
        _check_human_permission_catalog(**inputs)


@pytest.mark.parametrize("field", BYTE_FIELDS)
def test_exact_one_mib_limit_is_inclusive(inputs, field):
    raw = inputs[field]
    padded = raw + b" " * (LIMIT - len(raw))
    if "catalog" in field:
        changed_catalog(inputs, padded)
    else:
        inputs[field] = padded
    result = _check_human_permission_catalog(**inputs)
    assert result.catalog_bytes == inputs["raw_permission_catalog"]


@pytest.mark.parametrize("field", BYTE_FIELDS)
@pytest.mark.parametrize(
    "raw",
    [
        b'{"private-sentinel":',
        b'{"a":1,"a":2}',
        b'{"a":NaN}',
        b'{"a":9007199254740992}',
        b'{"a":"\xff"}',
        b'{"a":"\\ud800"}',
        b"\xef\xbb\xbf{}",
        b"[]",
        b"null",
        b'{"a":' * 34 + b"0" + b"}" * 34,
    ],
    ids=[
        "malformed",
        "duplicate",
        "nonfinite",
        "unsafe-int",
        "utf8",
        "surrogate",
        "bom",
        "array",
        "null",
        "deep",
    ],
)
def test_strict_object_inputs_have_sanitized_errors(inputs, field, raw):
    inputs[field] = raw
    with pytest.raises(ValueError, match="^configuration_human_permissions_json$") as raised:
        _check_human_permission_catalog(**inputs)
    assert raised.value.__cause__ is None
    rendered = "".join(traceback.format_exception(raised.value))
    assert "private-sentinel" not in rendered


@pytest.mark.parametrize("case", ["formatted", "modified", "captured", "subsection"])
def test_exact_raw_vocabulary_identity(inputs, case):
    parsed = json.loads(inputs["raw_permission_catalog"])
    if case == "formatted":
        replacement = canonical_json(parsed)
        assert json.loads(replacement) == parsed
        assert replacement != inputs["raw_permission_catalog"]
        inputs["raw_permission_catalog"] = replacement
    elif case == "modified":
        parsed["permissions"][0]["description"] = "changed permission"
        inputs["raw_permission_catalog"] = canonical_json(parsed)
    elif case == "captured":
        inputs["packaged_permission_catalog"] += b"\n"
    else:
        profile = json.loads(inputs["profile_bytes"])
        profile["spec"]["human_access"]["permission_catalog_digest"] = sha(
            canonical_json(parsed["permissions"])
        )
        inputs["profile_bytes"] = canonical_json(profile)
    error = "digest" if case == "subsection" else "snapshot"
    with pytest.raises(ValueError, match="^configuration_human_permissions_" + error + "$"):
        _check_human_permission_catalog(**inputs)


@pytest.mark.parametrize("digest", ["a" * 64, "A" * 64, "a" * 64 + "\n", None, 1])
def test_required_profile_raw_digest(inputs, digest):
    profile = json.loads(inputs["profile_bytes"])
    profile["spec"]["human_access"]["permission_catalog_digest"] = digest
    inputs["profile_bytes"] = canonical_json(profile)
    error = "digest" if digest == "a" * 64 else "profile"
    with pytest.raises(ValueError, match="^configuration_human_permissions_" + error + "$"):
        _check_human_permission_catalog(**inputs)


@pytest.mark.parametrize("case", ["spec", "human_access", "permission_catalog_digest"])
def test_missing_profile_joins_fail_closed(inputs, case):
    profile = json.loads(inputs["profile_bytes"])
    if case == "spec":
        profile.pop("spec")
    elif case == "human_access":
        profile["spec"].pop("human_access")
    else:
        profile["spec"]["human_access"].pop("permission_catalog_digest")
    inputs["profile_bytes"] = canonical_json(profile)
    with pytest.raises(ValueError, match="^configuration_human_permissions_profile$"):
        _check_human_permission_catalog(**inputs)


@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "ambiguous",
        "duplicate-id",
        "catalog_id",
        "digest",
        "kind",
        "origin",
        "transport",
        "digest_kind",
        "empty-id",
        "missing-field",
        "registry",
        "foreign-registry",
        "rows-type",
        "row-type",
        "rows-limit",
    ],
)
def test_exact_unique_policy_artifact_and_registry_separation(inputs, case):
    manifest = json.loads(inputs["raw_manifest"])
    rows = manifest["artifacts"]
    selected = rows[-1]
    if case == "missing":
        rows.pop()
    elif case == "ambiguous":
        rows.append({**selected, "artifact_id": "other-human-vocabulary"})
    elif case == "duplicate-id":
        rows.append({**selected, "digest": "b" * 64})
    elif case == "empty-id":
        selected["artifact_id"] = ""
    elif case == "missing-field":
        selected.pop("origin")
    elif case == "registry":
        inputs["registry_artifact_id"] = selected["artifact_id"]
    elif case == "foreign-registry":
        inputs["registry_artifact_id"] = "not-in-this-release"
    elif case == "rows-type":
        manifest["artifacts"] = {}
    elif case == "row-type":
        rows.append(None)
    elif case == "rows-limit":
        rows.extend({**rows[0], "artifact_id": "other-" + str(i)} for i in range(201))
    else:
        selected[case] = {
            "catalog_id": "policy:agent-roles",
            "digest": "b" * 64,
            "kind": "schema",
            "origin": "upstream_vendor",
            "transport": "oci",
            "digest_kind": "oci_manifest",
        }[case]
    inputs["raw_manifest"] = canonical_json(manifest)
    with pytest.raises(ValueError, match="^configuration_human_permissions_artifact$"):
        _check_human_permission_catalog(**inputs)


@pytest.mark.parametrize("value", [None, [], 1, "", "x" * 513])
def test_registry_carrier_is_bounded_concrete_identity(inputs, value):
    inputs["registry_artifact_id"] = value
    with pytest.raises(ValueError, match="^configuration_human_permissions_carrier$"):
        _check_human_permission_catalog(**inputs)


def test_selection_preserves_actual_id_and_ignores_unrelated_policy(inputs):
    manifest = json.loads(inputs["raw_manifest"])
    manifest["artifacts"][-1]["artifact_id"] = "permission catalog / exact opaque ID"
    manifest["artifacts"].append(
        {**manifest["artifacts"][-1], "artifact_id": "unrelated", "digest": "a" * 64}
    )
    inputs["raw_manifest"] = canonical_json(manifest)
    result = _check_human_permission_catalog(**inputs)
    assert result.artifact_id == "permission catalog / exact opaque ID"


def test_private_check_has_no_file_access_and_preserves_inputs(inputs, monkeypatch):
    before = inputs.copy()

    def denied(*_args, **_kwargs):
        pytest.fail("private helper attempted file I/O")

    monkeypatch.setattr(Path, "open", denied)
    monkeypatch.setattr(Path, "read_bytes", denied)
    result = _check_human_permission_catalog(**inputs)
    assert inputs == before
    assert result.catalog_bytes is inputs["raw_permission_catalog"]
