"""Evidence byte closure; unit seams do not establish signature authenticity."""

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

from ai_support import release_evidence, release_inventory
from ai_support.contracts import ContractRegistry, canonical_json, strict_json

ROOT = Path(__file__).resolve().parents[2]
_payload_spec = importlib.util.spec_from_file_location(
    "evidence_payload_fixtures", Path(__file__).with_name("test_release_artifacts.py")
)
payload_fixtures = importlib.util.module_from_spec(_payload_spec)
_payload_spec.loader.exec_module(payload_fixtures)
payload_inputs = payload_fixtures.inputs


def digest(value):
    return hashlib.sha256(value).hexdigest()


def rewrite(arguments, manifest):
    arguments["raw_manifest"] = canonical_json(manifest)
    arguments["detached_signature"]["manifest_digest"] = digest(arguments["raw_manifest"])


@pytest.fixture
def inputs(payload_inputs, tmp_path):
    arguments = payload_inputs
    root = tmp_path / "evidence"
    root.mkdir()
    paths = {}
    manifest = strict_json(arguments["raw_manifest"])
    for artifact in manifest["artifacts"]:
        for row in artifact["evidence"]:
            # Deliberately opaque bytes: a signed reference is not a valid report/signature.
            content = (artifact["artifact_id"] + ":opaque:" + row["kind"]).encode()
            identity = digest(content)
            (root / identity).write_bytes(content)
            paths[identity] = identity
            row["digest"] = identity
            if row["kind"] == "license":
                artifact["license_manifest_digest"] = identity
    sbom = b"opaque release-level SBOM"
    manifest["sbom_digest"] = digest(sbom)
    (root / digest(sbom)).write_bytes(sbom)
    paths[digest(sbom)] = digest(sbom)
    rewrite(arguments, manifest)
    arguments.update(evidence_root=root, evidence_paths=paths)
    return arguments


@pytest.fixture
def unit_inputs(inputs, monkeypatch):
    def unit_only_authentication(**arguments):
        ContractRegistry().validate("ReleaseManifest", strict_json(arguments["raw_manifest"]))
        return SimpleNamespace(
            manifest_bytes=arguments["raw_manifest"],
            manifest_sha256=digest(arguments["raw_manifest"]),
        )

    monkeypatch.setattr(release_inventory, "verify_release_manifest", unit_only_authentication)
    return inputs


def static_errors(arguments):
    path = (
        ROOT
        / "tools/design-validation/src/aep_design_validation/predicates/packaging_validation.py"
    )
    spec = importlib.util.spec_from_file_location("evidence_static_oracle", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.release_errors(
        strict_json(arguments["raw_manifest"]), strict_json(arguments["packaging_catalog_bytes"])
    )


def test_exact_reference_bytes_do_not_claim_issuer_or_qualification(unit_inputs):
    before = copy.deepcopy(unit_inputs)
    result = release_evidence.verify_release_evidence(**unit_inputs, cancel_event=threading.Event())
    assert unit_inputs == before
    assert static_errors(unit_inputs) == []
    assert result.evidence_digests == tuple(sorted(unit_inputs["evidence_paths"]))
    assert result.evidence_bytes == sum(
        path.stat().st_size for path in unit_inputs["evidence_root"].iterdir()
    )
    manifest = strict_json(unit_inputs["raw_manifest"])
    assert result.reference_count == 1 + sum(len(row["evidence"]) for row in manifest["artifacts"])
    assert result.scope == "local-evidence-reference-bytes"
    assert (
        result.evidence_authenticity_verified
        is result.qualification_verified
        is result.qualified_for_runtime
        is False
    )
    assert result.artifacts.evidence_verified is False
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.reference_count = 0


@pytest.mark.parametrize(
    "kind", ["signature", "sbom", "provenance", "license", "vulnerability", "qualification"]
)
@pytest.mark.parametrize("mutation", ["missing", "substitution"])
def test_every_evidence_kind_requires_local_exact_bytes(unit_inputs, kind, mutation):
    manifest = strict_json(unit_inputs["raw_manifest"])
    row = next(row for row in manifest["artifacts"][0]["evidence"] if row["kind"] == kind)
    identity = row["digest"]
    if mutation == "missing":
        del unit_inputs["evidence_paths"][identity]
    else:
        (unit_inputs["evidence_root"] / identity).write_bytes(b"substituted")
    with pytest.raises(ValueError, match="payload_(missing|digest)"):
        release_evidence.verify_release_evidence(**unit_inputs, cancel_event=threading.Event())


@pytest.mark.parametrize(
    "case,code",
    [
        ("subject", "PKG_EVIDENCE_SUBJECT"),
        ("kind", "PKG_EVIDENCE_MISSING"),
        ("issuer", "PKG_EVIDENCE_ISSUER"),
        ("license", "PKG_LICENSE_DIGEST"),
        ("release_issuer", "PKG_EVIDENCE_MISSING"),
    ],
)
def test_metadata_rejections_agree_with_existing_predicate(unit_inputs, case, code):
    manifest = strict_json(unit_inputs["raw_manifest"])
    artifact = manifest["artifacts"][0]
    if case == "subject":
        artifact["evidence"][0]["subject_digest"] = "0" * 64
    elif case == "kind":
        artifact["evidence"] = [
            row for row in artifact["evidence"] if row["kind"] != "qualification"
        ]
    elif case == "issuer":
        row = copy.deepcopy(artifact["evidence"][0])
        row.update(kind="upstream_signature", issuer="release")
        artifact["evidence"].append(row)
    elif case == "release_issuer":
        next(row for row in artifact["evidence"] if row["kind"] == "license")["issuer"] = "upstream"
    else:
        artifact["license_manifest_digest"] = "0" * 64
    rewrite(unit_inputs, manifest)
    assert code in static_errors(unit_inputs)
    unit_inputs["evidence_root"] = Path("/nonexistent-evidence")
    with pytest.raises(ValueError, match="evidence_"):
        release_evidence.verify_release_evidence(**unit_inputs, cancel_event=threading.Event())


def test_upstream_origin_requires_release_license_and_qualification(unit_inputs):
    manifest = strict_json(unit_inputs["raw_manifest"])
    artifact = manifest["artifacts"][1]
    artifact["origin"] = "upstream_vendor"
    artifact["evidence"] = [
        row for row in artifact["evidence"] if row["kind"] in {"license", "qualification"}
    ]
    catalog = strict_json(unit_inputs["packaging_catalog_bytes"])
    next(row for row in catalog["artifacts"] if row["id"] == artifact["catalog_id"])["origin"] = (
        "upstream_vendor"
    )
    unit_inputs["packaging_catalog_bytes"] = canonical_json(catalog)
    manifest["packaging_catalog_digest"] = digest(unit_inputs["packaging_catalog_bytes"])
    upstream = copy.deepcopy(artifact["evidence"][0])
    upstream.update(kind="upstream_signature", issuer="upstream")
    artifact["evidence"].append(upstream)
    rewrite(unit_inputs, manifest)
    result = release_evidence.verify_release_evidence(**unit_inputs, cancel_event=threading.Event())
    assert static_errors(unit_inputs) == []
    assert result.evidence_authenticity_verified is False
    assert len(result.evidence_digests) < len(unit_inputs["evidence_paths"])


@pytest.mark.parametrize("case", ["missing_sbom", "symlink", "executable", "escape", "bound"])
def test_evidence_files_use_existing_bounded_safe_reader(unit_inputs, case):
    identity = strict_json(unit_inputs["raw_manifest"])["sbom_digest"]
    path = unit_inputs["evidence_root"] / identity
    if case == "missing_sbom":
        del unit_inputs["evidence_paths"][identity]
    elif case == "executable":
        path.chmod(0o700)
    elif case == "escape":
        unit_inputs["evidence_paths"][identity] = "../outside"
    elif case == "bound":
        unit_inputs["evidence_paths"][identity] = "x" * 4097
    else:
        path.unlink()
        path.symlink_to(unit_inputs["artifact_root"])
    with pytest.raises(ValueError):
        release_evidence.verify_release_evidence(**unit_inputs, cancel_event=threading.Event())


def test_authentication_and_payload_closure_precede_evidence(inputs, unit_inputs):
    # unit_inputs explicitly replaces only manifest crypto, never payload checking.
    manifest = strict_json(unit_inputs["raw_manifest"])
    del unit_inputs["payload_paths"][manifest["artifacts"][1]["digest"]]
    unit_inputs["evidence_root"] = Path("/nonexistent-evidence")
    with pytest.raises(ValueError, match="payload_missing"):
        release_evidence.verify_release_evidence(**unit_inputs, cancel_event=threading.Event())
    with pytest.raises(TypeError):
        release_evidence.verify_release_evidence(
            verified_artifacts=True, **inputs, cancel_event=threading.Event()
        )


def test_invalid_manifest_authentication_precedes_local_paths(inputs):
    inputs.update(
        artifact_root=Path("/nonexistent-artifacts"), evidence_root=Path("/nonexistent-evidence")
    )
    with pytest.raises(ValueError, match="release_schema"):
        release_evidence.verify_release_evidence(**inputs, cancel_event=threading.Event())


def test_native_signature_payload_and_evidence_byte_composition(inputs):
    """Fresh protected signing material; actual crypto; opaque evidence stays unqualified."""
    import platform
    import secrets
    import subprocess
    import tempfile

    from cryptography.hazmat.primitives import serialization

    executable = os.environ.get("AEP_COSIGN_EXECUTABLE")
    if not executable:
        pytest.skip("Set AEP_COSIGN_EXECUTABLE for actual evidence composition")
    expected = {
        ("Darwin", "arm64"): "0ce6045c42e9f21427b3a8b70d54b130ca35cdd88a38358cc303fc6fec7366ba",
        ("Linux", "x86_64"): "318a99ade4156a0c4113aa983b46c0a0830fa7896a096c63121ee47b610a94c6",
    }.get((platform.system(), platform.machine()))
    tool_bytes = Path(executable).read_bytes()
    assert digest(tool_bytes) == expected
    with tempfile.TemporaryDirectory(prefix="aep-evidence-signing-") as directory:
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
            subprocess.run(
                [str(tool), *command],
                cwd=root,
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=30,
                check=True,
            )

        try:
            sign("generate-key-pair", "--output-key-prefix", str(root / "signer"))
            assert (root / "signer.key").stat().st_mode & 0o077 == 0
            source = root / "manifest.json"
            source.write_bytes(inputs["raw_manifest"])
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
    signer = strict_json(inputs["raw_manifest"])["signer_identity"]
    inputs.update(
        public_key_pem=public_pem,
        bundle_bytes=bundle,
        cosign_executable=Path(executable),
        trust_policy={
            "trusted_keys": [{"signer_identity": signer, "public_key_digest": digest(public_der)}]
        },
        detached_signature={
            "manifest_digest": digest(inputs["raw_manifest"]),
            "bundle_digest": digest(bundle),
            "signer_identity": signer,
            "bundle_url": "https://example.invalid/bundle",
        },
    )
    result = release_evidence.verify_release_evidence(**inputs, cancel_event=threading.Event())
    assert (
        result.evidence_authenticity_verified
        is result.qualification_verified
        is result.qualified_for_runtime
        is False
    )
    identity = result.evidence_digests[0]
    (inputs["evidence_root"] / identity).write_bytes(b"substituted after manifest signing")
    with pytest.raises(ValueError, match="payload_digest"):
        release_evidence.verify_release_evidence(**inputs, cancel_event=threading.Event())
