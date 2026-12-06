"""Catalog/inventory closure oracles; unit seams never prove signature validity."""

import copy
import dataclasses
import hashlib
import importlib.util
import json
import os
import threading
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
        # The immutable signed release binds its original packaging catalog and
        # schema, not today's source.
        "packaging_catalog_bytes": (CORPUS / "packaging-catalog.json").read_bytes(),
        "deployment_catalog_bytes": (ROOT / "docs/contracts/deployment.json").read_bytes(),
        "configuration_schema_bytes": (CORPUS / "configuration-schema.json").read_bytes(),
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


def test_retained_schema_bytes_match_original_signed_declaration(inputs):
    expected = "90717f791e68442596ef11a245863093806ceb292d82f04acbfbd1870a99d7b0"
    manifest = strict_json(inputs["raw_manifest"])
    schema = next(row for row in manifest["artifacts"] if row["artifact_id"] == "schema:aep-schema")
    assert digest(inputs["configuration_schema_bytes"]) == expected
    assert manifest["configuration_schema_digest"] == schema["digest"] == expected
    assert all(row["subject_digest"] == expected for row in schema["evidence"])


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
    result = release_inventory.verify_release_inventory(
        **unit_inputs, cancel_event=threading.Event()
    )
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
        release_inventory.verify_release_inventory(**unit_inputs, cancel_event=threading.Event())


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
        release_inventory.verify_release_inventory(**unit_inputs, cancel_event=threading.Event())


def test_required_build_families_are_reachable_transitively(unit_inputs):
    manifest = strict_json(unit_inputs["raw_manifest"])
    artifacts = {row["artifact_id"]: row for row in manifest["artifacts"]}
    artifacts["image:aep-backend"]["dependencies"] = ["wheel:aep-python"]
    artifacts["wheel:aep-python"]["dependencies"] = ["schema:aep-schema", "codec:aep-payload-codec"]
    rewrite_manifest(unit_inputs, manifest)
    release_inventory.verify_release_inventory(**unit_inputs, cancel_event=threading.Event())
    artifacts["wheel:aep-python"]["dependencies"].remove("codec:aep-payload-codec")
    rewrite_manifest(unit_inputs, manifest)
    with pytest.raises(ValueError, match="inventory_build_closure"):
        release_inventory.verify_release_inventory(**unit_inputs, cancel_event=threading.Event())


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
    release_inventory.verify_release_inventory(**unit_inputs, cancel_event=threading.Event())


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
        release_inventory.verify_release_inventory(**unit_inputs, cancel_event=threading.Event())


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
        release_inventory.verify_release_inventory(**unit_inputs, cancel_event=threading.Event())


def test_authentication_cannot_be_injected_or_skipped(inputs):
    inputs["trust_policy"]["trusted_keys"][0]["public_key_digest"] = "0" * 64
    with pytest.raises(ValueError, match="release_trust_policy"):
        release_inventory.verify_release_inventory(**inputs, cancel_event=threading.Event())
    with pytest.raises(TypeError):
        release_inventory.verify_release_inventory(
            verified_manifest=True, **inputs, cancel_event=threading.Event()
        )


def test_native_signature_and_exact_catalogs_compose_without_artifact_claims(native_inputs):
    result = release_inventory.verify_release_inventory(
        **native_inputs, cancel_event=threading.Event()
    )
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
        release_inventory.verify_release_inventory(**native_inputs, cancel_event=threading.Event())


def test_original_signed_inventory_rejects_substituted_current_schema(native_inputs):
    current = (ROOT / "docs/contracts/schemas/domain.schema.json").read_bytes()
    assert digest(current) != digest(native_inputs["configuration_schema_bytes"])
    native_inputs["configuration_schema_bytes"] = current
    with pytest.raises(ValueError, match="inventory_catalog_digest"):
        release_inventory.verify_release_inventory(**native_inputs, cancel_event=threading.Event())


def test_fresh_native_inventory_binds_current_canonical_schema(native_inputs):
    """Fresh signing setup; current schema bytes bind without qualification claims."""
    import platform
    import secrets
    import subprocess
    import tempfile

    from cryptography.hazmat.primitives import serialization

    current = (ROOT / "docs/contracts/schemas/domain.schema.json").read_bytes()
    current_digest = digest(current)
    assert current_digest != digest(native_inputs["configuration_schema_bytes"])
    manifest = strict_json(native_inputs["raw_manifest"])
    manifest.update(
        release_id="fixture-current-schema",
        signer_identity="fixture-current-schema",
        configuration_schema_digest=current_digest,
    )
    schema = next(row for row in manifest["artifacts"] if row["artifact_id"] == "schema:aep-schema")
    schema["digest"] = current_digest
    for row in schema["evidence"]:
        row["subject_digest"] = current_digest
    native_inputs["raw_manifest"] = canonical_json(manifest)
    native_inputs["configuration_schema_bytes"] = current

    executable = native_inputs["cosign_executable"]
    expected = {
        ("Darwin", "arm64"): "0ce6045c42e9f21427b3a8b70d54b130ca35cdd88a38358cc303fc6fec7366ba",
        ("Linux", "x86_64"): "318a99ade4156a0c4113aa983b46c0a0830fa7896a096c63121ee47b610a94c6",
    }.get((platform.system(), platform.machine()))
    tool_bytes = executable.read_bytes()
    assert digest(tool_bytes) == expected
    with tempfile.TemporaryDirectory(prefix="aep-inventory-signing-") as directory:
        root = Path(directory)
        tool = root / "cosign"
        tool.write_bytes(tool_bytes)
        tool.chmod(0o500)
        environment = {
            "HOME": str(root),
            "TMPDIR": str(root),
            "PATH": "/usr/bin:/bin",
            "COSIGN_PASSWORD": secrets.token_urlsafe(32),
        }

        def sign(*command):
            result = subprocess.run(
                [str(tool), *command],
                cwd=root,
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=30,
                check=False,
            )
            if result.returncode:
                raise RuntimeError("Native inventory signing fixture setup failed")

        try:
            sign("generate-key-pair", "--output-key-prefix", str(root / "signer"))
            assert (root / "signer.key").stat().st_mode & 0o077 == 0
            source = root / "manifest.json"
            source.write_bytes(native_inputs["raw_manifest"])
            source.chmod(0o600)
            config = root / "signing-config.json"
            config.write_text(
                json.dumps(
                    {
                        "mediaType": "application/vnd.dev.sigstore.signingconfig.v0.2+json",
                        "rekorTlogConfig": {},
                        "tsaConfig": {},
                    }
                )
            )
            config.chmod(0o600)
            sign(
                "sign-blob",
                "--key",
                str(root / "signer.key"),
                "--signing-config",
                str(config),
                "--bundle",
                str(root / "bundle.json"),
                "--yes",
                str(source),
            )
            public_pem = (root / "signer.pub").read_bytes()
            public_der = serialization.load_pem_public_key(public_pem).public_bytes(
                serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
            )
            bundle = (root / "bundle.json").read_bytes()
        finally:
            environment.clear()
    assert not root.exists()
    signer = manifest["signer_identity"]
    native_inputs.update(
        public_key_pem=public_pem,
        bundle_bytes=bundle,
        trust_policy={
            "trusted_keys": [{"signer_identity": signer, "public_key_digest": digest(public_der)}]
        },
        detached_signature={
            "manifest_digest": digest(native_inputs["raw_manifest"]),
            "bundle_digest": digest(bundle),
            "signer_identity": signer,
            "bundle_url": "https://example.invalid/current-schema-bundle",
        },
    )
    result = release_inventory.verify_release_inventory(
        **native_inputs, cancel_event=threading.Event()
    )
    assert result.manifest.manifest_bytes == native_inputs["raw_manifest"]
    assert result.manifest.manifest_sha256 == digest(native_inputs["raw_manifest"])
    assert result.configuration_schema_sha256 == current_digest
    assert len(result.artifact_ids) == 55 and len(result.selected_workload_ids) == 36
    assert (
        result.artifact_payloads_verified
        is result.evidence_verified
        is result.qualified_for_runtime
        is False
    )
    native_inputs["configuration_schema_bytes"] += b"\n"
    with pytest.raises(ValueError, match="inventory_catalog_digest"):
        release_inventory.verify_release_inventory(**native_inputs, cancel_event=threading.Event())
