"""Actual signed facade composition; no grants, import or runtime qualification."""

import copy
import dataclasses
import inspect
import io
import threading
import traceback
from pathlib import Path

import pytest
from tests.unit.test_configuration_assembly import (
    configuration,
    reference_candidate,
    runtime_resource,
    sha,
    signed,
)
from tests.unit.test_configuration_assembly import (
    inputs as inputs,
)
from tests.unit.test_configuration_assembly import (
    native_inputs as native_inputs,
)

from ai_support import configuration_artifacts as owner
from ai_support import human_access_catalog
from ai_support.contracts import DATA, canonical_json, strict_json

LIMIT = 1024 * 1024


def resign(arguments, profile, manifest):
    """Authenticate both changed original inputs with independent fresh keys."""
    configuration(arguments, profile)
    raw = canonical_json(manifest)
    pem, digest, bundle = signed(raw)
    arguments.update(
        raw_manifest=raw,
        release_public_key_pem=pem,
        release_bundle_bytes=bundle,
        release_signature={
            "manifest_digest": sha(raw),
            "signer_identity": manifest["signer_identity"],
            "bundle_digest": sha(bundle),
            "bundle_url": "https://example.invalid/local-bundle",
        },
        release_trust_policy={
            "trusted_keys": [
                {"signer_identity": manifest["signer_identity"], "public_key_digest": digest}
            ]
        },
    )


def test_actual_signed_catalog_and_exact_internal_forwarding(native_inputs, monkeypatch):
    reference_candidate(native_inputs)
    before = copy.deepcopy(native_inputs)
    original = owner._check_human_permission_catalog
    calls = []

    def observe(**kwargs):
        calls.append(kwargs)
        return original(**kwargs)

    monkeypatch.setattr(owner, "_check_human_permission_catalog", observe)
    result = owner.verify_configuration_references(**native_inputs, cancel_event=threading.Event())
    assert calls == [
        {
            "profile_bytes": result.assembly.profile_bytes,
            "raw_manifest": result.assembly.release.manifest.manifest_bytes,
            "raw_permission_catalog": before["raw_permission_catalog"],
            "packaged_permission_catalog": (DATA / "current-human-access.json").read_bytes(),
            "registry_artifact_id": result.references.registry_artifact_id,
        }
    ]
    observation = result.human_permission_catalog
    assert observation.artifact_id == "human-permissions"
    assert observation.artifact_id != result.references.registry_artifact_id
    assert observation.catalog_bytes == before["raw_permission_catalog"]
    assert (
        observation.catalog_sha256
        == observation.packaged_catalog_sha256
        == sha(before["raw_permission_catalog"])
    )
    assert observation.catalog_sha256 != sha(canonical_json(strict_json(observation.catalog_bytes)))
    assert result.qualified_for_runtime is observation.qualified_for_runtime is False
    assert not hasattr(result, "dependency_closure_verified")
    assert "human-permissions" not in repr(result)
    assert "builtin_roles" not in repr(observation)
    with pytest.raises(dataclasses.FrozenInstanceError):
        observation.catalog_bytes = b"changed"
    with pytest.raises((TypeError, ValueError), match="init=False"):
        dataclasses.replace(observation, qualified_for_runtime=True)
    assert native_inputs == before


@pytest.mark.parametrize(
    "case,expected",
    [
        ("missing", "configuration_human_permissions_artifact"),
        ("ambiguous", "configuration_human_permissions_artifact"),
        ("wrong_digest", "configuration_human_permissions_artifact"),
        ("wrong_kind", "inventory_artifact_identity"),
        ("profile_digest", "configuration_human_permissions_digest"),
        ("permissions", "configuration_human_permissions_snapshot"),
        ("reformatted", "configuration_human_permissions_snapshot"),
        ("malformed", "configuration_human_permissions_json"),
    ],
)
def test_independently_resigned_catalog_refusals(native_inputs, monkeypatch, case, expected):
    reference_candidate(native_inputs)
    profile = strict_json(native_inputs["raw_payload"])
    manifest = strict_json(native_inputs["raw_manifest"])
    artifact = next(
        row for row in manifest["artifacts"] if row["artifact_id"] == "human-permissions"
    )
    if case == "missing":
        manifest["artifacts"].remove(artifact)
    elif case == "ambiguous":
        duplicate = copy.deepcopy(artifact)
        duplicate.update(artifact_id="second-human-permissions", version="0.0.95")
        manifest["artifacts"].append(duplicate)
    elif case == "wrong_digest":
        artifact["digest"] = "b" * 64
    elif case == "wrong_kind":
        artifact["kind"] = "schema"
    elif case == "profile_digest":
        profile["spec"]["human_access"]["permission_catalog_digest"] = "b" * 64
    else:
        content = strict_json(native_inputs["raw_permission_catalog"])
        if case == "permissions":
            content["permissions"][0]["custom_assignable"] = True
        raw = canonical_json(content) if case != "malformed" else b'{"private-sentinel":'
        native_inputs["raw_permission_catalog"] = raw
        profile["spec"]["human_access"]["permission_catalog_digest"] = sha(raw)
        artifact["digest"] = sha(raw)
    for evidence in artifact["evidence"]:
        evidence["subject_digest"] = artifact["digest"]
    resign(native_inputs, profile, manifest)
    original = owner._protected_key.verify_blob
    verified = []

    def verify(**kwargs):
        result = original(**kwargs)
        verified.append(sha(kwargs["raw_blob"]))
        return result

    monkeypatch.setattr(owner._protected_key, "verify_blob", verify)
    before = copy.deepcopy(native_inputs)
    with pytest.raises(ValueError, match="^" + expected + "$") as failure:
        owner.verify_configuration_references(**native_inputs, cancel_event=threading.Event())
    assert verified == [sha(before["raw_revision"]), sha(before["raw_manifest"])]
    assert "private-sentinel" not in "".join(traceback.format_exception(failure.value))
    assert native_inputs == before


def test_packaged_capture_precedes_both_verifiers_and_survives_replacement(
    native_inputs, monkeypatch, tmp_path
):
    reference_candidate(native_inputs)
    catalog = tmp_path / "current-human-access.json"
    catalog.write_bytes(native_inputs["raw_permission_catalog"])
    (tmp_path / "schemas").mkdir()
    (tmp_path / "schemas/domain.schema.json").write_bytes(
        (DATA / "schemas/domain.schema.json").read_bytes()
    )
    runtime_resource(tmp_path)
    monkeypatch.setattr(owner, "DATA", tmp_path)
    monkeypatch.setattr(human_access_catalog, "DATA", tmp_path)
    original_open = Path.open
    reads = []

    class CatalogStream(io.BytesIO):
        def read(self, size=-1):
            reads.append(size)
            return super().read(size)

    def opened(path, *args, **kwargs):
        if path == catalog and args == ("rb",):
            with original_open(path, "rb") as stream:
                return CatalogStream(stream.read())
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", opened)
    original_verify = owner._protected_key.verify_blob
    verified = []

    def verify(**kwargs):
        assert reads == [LIMIT + 1]
        catalog.write_bytes(b"changed after capture")
        verified.append(sha(kwargs["raw_blob"]))
        return original_verify(**kwargs)

    monkeypatch.setattr(owner._protected_key, "verify_blob", verify)
    result = owner.verify_configuration_references(**native_inputs, cancel_event=threading.Event())
    assert reads == [LIMIT + 1]
    assert verified == [sha(native_inputs["raw_revision"]), sha(native_inputs["raw_manifest"])]
    assert result.human_permission_catalog.catalog_bytes == native_inputs["raw_permission_catalog"]
    with original_open(catalog, "rb") as stream:
        assert stream.read() == b"changed after capture"


class HookBytes(bytes):
    def __len__(self):
        pytest.fail("caller byte hook reached")


def test_exact_one_mib_catalog_passes_both_signature_paths(native_inputs, monkeypatch, tmp_path):
    reference_candidate(native_inputs)
    raw = native_inputs["raw_permission_catalog"]
    raw += b" " * (LIMIT - len(raw))
    native_inputs["raw_permission_catalog"] = raw
    profile = strict_json(native_inputs["raw_payload"])
    profile["spec"]["human_access"]["permission_catalog_digest"] = sha(raw)
    manifest = strict_json(native_inputs["raw_manifest"])
    artifact = next(
        row for row in manifest["artifacts"] if row["artifact_id"] == "human-permissions"
    )
    artifact["digest"] = sha(raw)
    for evidence in artifact["evidence"]:
        evidence["subject_digest"] = sha(raw)
    resign(native_inputs, profile, manifest)
    (tmp_path / "current-human-access.json").write_bytes(raw)
    (tmp_path / "schemas").mkdir()
    (tmp_path / "schemas/domain.schema.json").write_bytes(
        (DATA / "schemas/domain.schema.json").read_bytes()
    )
    runtime_resource(tmp_path)
    monkeypatch.setattr(owner, "DATA", tmp_path)
    monkeypatch.setattr(human_access_catalog, "DATA", tmp_path)
    result = owner.verify_configuration_references(**native_inputs, cancel_event=threading.Event())
    assert result.human_permission_catalog.catalog_bytes == raw
    assert len(result.human_permission_catalog.catalog_bytes) == LIMIT
    assert result.human_permission_catalog.catalog_sha256 == sha(raw)


@pytest.mark.parametrize(
    "value",
    [b"", b"x" * (LIMIT + 1), "{}", bytearray(b"{}"), memoryview(b"{}"), HookBytes(b"{}")],
    ids=["empty", "oversized", "text", "mutable", "view", "subclass"],
)
def test_supplied_catalog_bound_precedes_copy_package_capture_and_crypto(
    inputs, monkeypatch, value
):
    monkeypatch.setattr(owner, "_snapshot_model_artifacts", lambda *_: pytest.fail("copied"))
    monkeypatch.setattr(owner, "_assemble_configuration", lambda **_: pytest.fail("verified"))
    with pytest.raises(ValueError, match="^configuration_human_permissions_bytes$"):
        owner.verify_configuration_references(
            raw_registry=b"{}",
            artifact_bytes_by_id={},
            workload_identity_artifact_bytes_by_id={},
            raw_permission_catalog=value,
            raw_tenant_budget_policy=b"{}",
            raw_global_budget_policy=b"{}",
            **inputs,
            cancel_event=threading.Event(),
        )


@pytest.mark.parametrize("case", ["missing", "oversized", "empty"])
def test_packaged_capture_is_bounded_and_failure_sanitized(inputs, monkeypatch, tmp_path, case):
    monkeypatch.setattr(owner, "DATA", tmp_path / "private-path-sentinel")
    monkeypatch.setattr(human_access_catalog, "DATA", owner.DATA)
    if case != "missing":
        owner.DATA.mkdir()
        (owner.DATA / "current-human-access.json").write_bytes(
            b"x" * (LIMIT + 1) if case == "oversized" else b""
        )
    monkeypatch.setattr(owner, "_assemble_configuration", lambda **_: pytest.fail("verified"))
    expected = "resource" if case == "missing" else "bytes"
    with pytest.raises(
        ValueError, match="^configuration_human_permissions_" + expected + "$"
    ) as failure:
        owner.verify_configuration_references(
            raw_registry=b"{}",
            artifact_bytes_by_id={},
            workload_identity_artifact_bytes_by_id={},
            raw_permission_catalog=b"{}",
            raw_tenant_budget_policy=b"{}",
            raw_global_budget_policy=b"{}",
            **inputs,
            cancel_event=threading.Event(),
        )
    assert "private-path-sentinel" not in "".join(traceback.format_exception(failure.value))


@pytest.mark.parametrize(
    "field",
    [
        "packaged_permission_catalog",
        "permission_catalog_path",
        "registry_artifact_id",
        "human_permission_catalog",
    ],
)
def test_no_public_snapshot_carrier_or_preverified_override(inputs, field):
    with pytest.raises(TypeError, match="unexpected keyword"):
        owner.verify_configuration_references(
            raw_registry=b"{}",
            artifact_bytes_by_id={},
            workload_identity_artifact_bytes_by_id={},
            raw_permission_catalog=b"{}",
            raw_tenant_budget_policy=b"{}",
            raw_global_budget_policy=b"{}",
            **inputs,
            **{field: object()},
            cancel_event=threading.Event(),
        )


def test_catalog_argument_is_required_without_default(inputs):
    parameter = inspect.signature(owner.verify_configuration_references).parameters[
        "raw_permission_catalog"
    ]
    assert parameter.default is inspect.Parameter.empty
    with pytest.raises(TypeError, match="raw_permission_catalog"):
        owner.verify_configuration_references(
            raw_registry=b"{}",
            artifact_bytes_by_id={},
            workload_identity_artifact_bytes_by_id={},
            raw_tenant_budget_policy=b"{}",
            raw_global_budget_policy=b"{}",
            **inputs,
            cancel_event=threading.Event(),
        )
