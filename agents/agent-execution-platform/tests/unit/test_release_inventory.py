"""Catalog/inventory closure oracles; unit seams never prove signature validity."""

import copy
import dataclasses
import hashlib
import importlib.util
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from ai_support import release_inventory
from ai_support.contracts import ContractRegistry, canonical_json, strict_json

ROOT = Path(__file__).resolve().parents[2]
CORPUS = ROOT / "deployment/tests/fixtures/slice008/crypto"


def digest(value):
    return hashlib.sha256(value).hexdigest()


@pytest.fixture
def inputs(tmp_path):
    raw = (CORPUS / "original-manifest.json").read_bytes()
    bundle = (CORPUS / "manifest.sigstore.json").read_bytes()
    return {
        "raw_manifest": raw,
        "detached_signature": {
            "manifest_digest": digest(raw),
            "signer_identity": "fixture-release",
            "bundle_url": "https://evidence.example.invalid/manifest.sigstore.json",
            "bundle_digest": digest(bundle),
        },
        "trust_policy": json.loads((CORPUS / "manifest.policy.json").read_bytes()),
        "public_key_pem": (CORPUS / "manifest-public.pem").read_bytes(),
        "bundle_bytes": bundle,
        "cosign_executable": tmp_path / "no-tool",
        "packaging_catalog_bytes": (ROOT / "docs/contracts/packaging.json").read_bytes(),
        "deployment_catalog_bytes": (ROOT / "docs/contracts/deployment.json").read_bytes(),
        "configuration_schema_bytes": (
            ROOT / "docs/contracts/schemas/domain.schema.json"
        ).read_bytes(),
    }


@pytest.fixture
def unit_inputs(inputs, monkeypatch):
    """Isolate declared closure while retaining the canonical manifest shape check."""

    def unit_only_manifest(**arguments):
        ContractRegistry().validate("ReleaseManifest", strict_json(arguments["raw_manifest"]))
        return SimpleNamespace(
            manifest_bytes=arguments["raw_manifest"],
            manifest_sha256=digest(arguments["raw_manifest"]),
        )

    monkeypatch.setattr(release_inventory, "verify_release_manifest", unit_only_manifest)
    return inputs


@pytest.fixture
def native_inputs(inputs):
    executable = os.environ.get("AEP_COSIGN_EXECUTABLE")
    if not executable:
        pytest.skip("Set AEP_COSIGN_EXECUTABLE for actual authenticated inventory composition")
    inputs["cosign_executable"] = Path(executable)
    return inputs


def rewrite_manifest(inputs, manifest):
    inputs["raw_manifest"] = canonical_json(manifest)
    inputs["detached_signature"]["manifest_digest"] = digest(inputs["raw_manifest"])


def rewrite_catalog(inputs, name, value):
    content = canonical_json(value)
    inputs[name + "_bytes"] = content
    manifest = strict_json(inputs["raw_manifest"])
    manifest[name + "_digest"] = digest(content)
    rewrite_manifest(inputs, manifest)


def static_release_errors(manifest, packaging):
    """Independent existing design predicate; never imported by product runtime."""
    path = (
        ROOT
        / "tools/design-validation/src/aep_design_validation/predicates/packaging_validation.py"
    )
    spec = importlib.util.spec_from_file_location("inventory_static_oracle", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.release_errors(manifest, packaging)


def test_current_declared_inventory_is_detached_and_explicitly_unqualified(unit_inputs):
    before = copy.deepcopy(unit_inputs)
    result = release_inventory.verify_release_inventory(**unit_inputs)
    assert unit_inputs == before
    manifest = strict_json(unit_inputs["raw_manifest"])
    assert (
        static_release_errors(manifest, strict_json(unit_inputs["packaging_catalog_bytes"])) == []
    )
    assert result.artifact_ids == tuple(sorted(row["artifact_id"] for row in manifest["artifacts"]))
    assert result.selected_workload_ids == tuple(sorted(manifest["selected_workload_ids"]))
    assert result.packaging_catalog_sha256 == digest(unit_inputs["packaging_catalog_bytes"])
    assert result.deployment_catalog_sha256 == digest(unit_inputs["deployment_catalog_bytes"])
    assert result.configuration_schema_sha256 == digest(unit_inputs["configuration_schema_bytes"])
    assert len(unit_inputs["configuration_schema_bytes"]) > 1024 * 1024
    assert result.scope == "catalog-and-declared-inventory"
    assert (
        result.artifact_payloads_verified
        is result.evidence_verified
        is result.qualified_for_runtime
        is False
    )
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.artifact_ids = ()


@pytest.mark.parametrize(
    "name", ["packaging_catalog", "deployment_catalog", "configuration_schema"]
)
@pytest.mark.parametrize("mutation", ["missing", "substituted", "wrong_type", "oversize"])
def test_catalog_bytes_must_match_signed_digest(unit_inputs, name, mutation):
    key = name + "_bytes"
    if mutation == "missing":
        unit_inputs[key] = b""
    elif mutation == "substituted":
        unit_inputs[key] += b"\n"
    elif mutation == "wrong_type":
        unit_inputs[key] = {}
    else:
        unit_inputs[key] = b" " * (2 * 1024 * 1024 + 1)
    with pytest.raises(ValueError, match="inventory_catalog_(bytes|digest)"):
        release_inventory.verify_release_inventory(**unit_inputs)


@pytest.mark.parametrize(
    ("case", "oracle_code"),
    [
        ("baseline_omission", "PKG_BASELINE_INCOMPLETE"),
        ("unknown_workload", "PKG_UNKNOWN_WORKLOAD"),
        ("missing_artifact", "PKG_RELEASE_INCOMPLETE"),
        ("missing_dependency", "PKG_DEPENDENCY_MISSING"),
        ("cycle", "PKG_DEPENDENCY_CYCLE"),
        ("wrong_identity", "PKG_FAMILY_MISMATCH"),
        ("moving_version", "PKG_MOVING_VERSION"),
        ("http_archive_digest", "PKG_ARCHIVE_DIGEST"),
    ],
)
def test_shared_closure_rejections_agree_with_design_predicate(unit_inputs, case, oracle_code):
    manifest = strict_json(unit_inputs["raw_manifest"])
    packaging = strict_json(unit_inputs["packaging_catalog_bytes"])
    artifacts = {row["artifact_id"]: row for row in manifest["artifacts"]}
    backend = artifacts["image:aep-backend"]
    if case == "baseline_omission":
        manifest["selected_workload_ids"].remove("foundation")
    elif case == "unknown_workload":
        manifest["selected_workload_ids"].append("not-in-catalog")
    elif case == "missing_artifact":
        manifest["artifacts"] = [
            row for row in manifest["artifacts"] if row["artifact_id"] != "chart:aep-foundation"
        ]
    elif case == "missing_dependency":
        backend["dependencies"].append("not-in-inventory")
    elif case == "cycle":
        artifacts["wheel:aep-python"]["dependencies"] = ["image:aep-backend"]
    elif case == "wrong_identity":
        backend["origin"] = "upstream_vendor"
    elif case == "moving_version":
        backend["version"] = "latest"
    else:
        chart = artifacts["chart:aep-foundation"]
        chart.update(
            transport="https", digest_kind="blob", repository="https://example.invalid/chart.tgz"
        )
        assert chart["archive_digest"] != chart["digest"]
    assert oracle_code in static_release_errors(manifest, packaging)
    rewrite_manifest(unit_inputs, manifest)
    with pytest.raises(ValueError, match="inventory_"):
        release_inventory.verify_release_inventory(**unit_inputs)


def test_required_build_families_are_reachable_transitively(unit_inputs):
    manifest = strict_json(unit_inputs["raw_manifest"])
    artifacts = {row["artifact_id"]: row for row in manifest["artifacts"]}
    artifacts["image:aep-backend"]["dependencies"] = ["wheel:aep-python"]
    artifacts["wheel:aep-python"]["dependencies"] = ["schema:aep-schema", "codec:aep-payload-codec"]
    rewrite_manifest(unit_inputs, manifest)
    release_inventory.verify_release_inventory(**unit_inputs)
    artifacts["wheel:aep-python"]["dependencies"].remove("codec:aep-payload-codec")
    rewrite_manifest(unit_inputs, manifest)
    with pytest.raises(ValueError, match="inventory_build_closure"):
        release_inventory.verify_release_inventory(**unit_inputs)


def test_required_family_rows_combine_as_in_existing_deployment_predicate(unit_inputs):
    deployment = strict_json(unit_inputs["deployment_catalog_bytes"])
    original = deployment["required_artifact_dependencies"].pop(0)
    assert len(original["requires"]) > 1
    deployment["required_artifact_dependencies"].extend(
        [
            {"catalog_id": original["catalog_id"], "requires": original["requires"][:1]},
            {"catalog_id": original["catalog_id"], "requires": original["requires"][1:]},
        ]
    )
    rewrite_catalog(unit_inputs, "deployment_catalog", deployment)
    release_inventory.verify_release_inventory(**unit_inputs)


@pytest.mark.parametrize(
    "case", ["duplicate_family", "unknown_build_family", "unit_coverage", "malformed_workloads"]
)
def test_catalog_projections_have_bounded_unique_resolvable_identities(unit_inputs, case):
    packaging = strict_json(unit_inputs["packaging_catalog_bytes"])
    deployment = strict_json(unit_inputs["deployment_catalog_bytes"])
    if case == "duplicate_family":
        packaging["artifacts"].append(copy.deepcopy(packaging["artifacts"][0]))
    elif case == "unknown_build_family":
        deployment["required_artifact_dependencies"][0]["requires"].append("unknown-family")
    elif case == "unit_coverage":
        deployment["units"][0]["workload_ids"] = []
    else:
        packaging["workloads"] = {}
    rewrite_catalog(unit_inputs, "packaging_catalog", packaging)
    rewrite_catalog(unit_inputs, "deployment_catalog", deployment)
    with pytest.raises(ValueError, match="inventory_catalog_"):
        release_inventory.verify_release_inventory(**unit_inputs)


@pytest.mark.parametrize("case", ["image_blob", "oci_blob", "missing_archive", "nonchart_archive"])
def test_digest_kind_semantics_still_use_canonical_manifest_schema(unit_inputs, case):
    manifest = strict_json(unit_inputs["raw_manifest"])
    artifacts = {row["artifact_id"]: row for row in manifest["artifacts"]}
    if case == "image_blob":
        artifacts["image:aep-backend"].update(
            transport="https", digest_kind="blob", repository="https://example.invalid/image"
        )
    elif case == "oci_blob":
        artifacts["chart:aep-foundation"]["digest_kind"] = "blob"
    elif case == "missing_archive":
        del artifacts["chart:aep-foundation"]["archive_digest"]
    else:
        artifacts["image:aep-backend"]["archive_digest"] = "a" * 64
    rewrite_manifest(unit_inputs, manifest)
    with pytest.raises(ValueError, match="Contract rejected"):
        release_inventory.verify_release_inventory(**unit_inputs)


def test_authentication_cannot_be_injected_or_skipped(inputs):
    inputs["trust_policy"]["trusted_keys"][0]["public_key_digest"] = "0" * 64
    with pytest.raises(ValueError, match="release_trust_policy"):
        release_inventory.verify_release_inventory(**inputs)
    with pytest.raises(TypeError):
        release_inventory.verify_release_inventory(verified_manifest=True, **inputs)


def test_native_signature_and_exact_catalogs_compose_without_artifact_claims(native_inputs):
    result = release_inventory.verify_release_inventory(**native_inputs)
    assert result.manifest.manifest_sha256 == digest(native_inputs["raw_manifest"])
    assert len(result.artifact_ids) == 55
    assert len(result.selected_workload_ids) == 36
    assert (
        result.artifact_payloads_verified
        is result.evidence_verified
        is result.qualified_for_runtime
        is False
    )
    native_inputs["packaging_catalog_bytes"] += b"\n"
    with pytest.raises(ValueError, match="inventory_catalog_digest"):
        release_inventory.verify_release_inventory(**native_inputs)
