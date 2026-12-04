"""Compatibility bindings; record declarations never stand in for actual gates."""

import copy
import dataclasses
import hashlib
import importlib.util
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from ai_support import release_compatibility, release_inventory
from ai_support.contracts import ContractRegistry, canonical_json, strict_json

ROOT = Path(__file__).resolve().parents[2]


def module_at(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_fixtures = module_at(
    "compatibility_evidence_fixtures", Path(__file__).with_name("test_release_evidence.py")
)
payload_inputs = _fixtures.payload_inputs
evidence_inputs = _fixtures.inputs
_oracle = module_at(
    "compatibility_static_oracle",
    ROOT / "tools/design-validation/src/aep_design_validation/predicates/packaging_validation.py",
)


def digest(value):
    return hashlib.sha256(value).hexdigest()


def rewrite_manifest(arguments, manifest):
    arguments["raw_manifest"] = canonical_json(manifest)
    arguments["detached_signature"]["manifest_digest"] = digest(arguments["raw_manifest"])


def rewrite_record(arguments, record):
    arguments["raw_record"] = _oracle.compatibility_bytes(record)
    manifest = strict_json(arguments["raw_manifest"])
    manifest["compatibility_record"]["digest"] = digest(arguments["raw_record"])
    rewrite_manifest(arguments, manifest)


@pytest.fixture
def inputs(evidence_inputs):
    arguments = evidence_inputs
    manifest = strict_json(arguments["raw_manifest"])
    qualification_url = "https://example.invalid/qualification"
    manifest["upgrade_edges"] = [
        {
            "from_release_manifest_digest": "0" * 64,
            "from_data_version": 1,
            "to_data_version": 1,
            "ordered_unit_ids": ["fixture"],
            "migration_checksums": [],
            "retained_build_policy": "coexist",
            "compatible_build_manifest_digests": [],
            "rollback_policy": "binary_only",
            "qualification_ref": qualification_url,
        }
    ]
    subject = _oracle.compatibility_subject(manifest)
    subject_digest = digest(_oracle.compatibility_bytes(subject))
    qualification = ("opaque qualification for " + subject_digest).encode()
    qualification_digest = digest(qualification)
    (arguments["evidence_root"] / qualification_digest).write_bytes(qualification)
    arguments["evidence_paths"][qualification_digest] = qualification_digest
    acceptance = {"schema_version": 1, "tests": [{"id": "fixture-01"}, {"id": "fixture-02"}]}
    compatibility = {
        "schema_version": 1,
        "gates": [
            {"id": "Q-one", "acceptance_ids": ["fixture-01"]},
            {"id": "Q-two", "acceptance_ids": ["fixture-02"]},
        ],
    }
    arguments.update(
        acceptance_catalog_bytes=canonical_json(acceptance),
        compatibility_catalog_bytes=canonical_json(compatibility),
    )
    record = {
        "schema_version": 1,
        "record_id": "fixture-record",
        "scope": "public_artifact_compatibility",
        "subject": subject,
        "acceptance_catalog_digest": digest(arguments["acceptance_catalog_bytes"]),
        "compatibility_catalog_digest": digest(arguments["compatibility_catalog_bytes"]),
        "checks": [
            {
                "gate_id": "Q-one",
                "acceptance_ids": ["fixture-01"],
                "result": "artifact_pass",
                "applicability_basis": "Synthetic declaration only",
                "evidence_refs": [
                    {
                        "kind": "qualification",
                        "issuer": "release",
                        "url": qualification_url,
                        "digest": qualification_digest,
                        "subject_digest": subject_digest,
                    }
                ],
            },
            {
                "gate_id": "Q-two",
                "acceptance_ids": ["fixture-02"],
                "result": "deployment_required",
                "applicability_basis": "Target-dependent work remains",
                "evidence_refs": [],
            },
        ],
    }
    manifest["compatibility_record"] = {
        "record_id": record["record_id"],
        "url": "https://example.invalid/record",
        "digest": "0" * 64,
        "subject_digest": subject_digest,
    }
    rewrite_manifest(arguments, manifest)
    rewrite_record(arguments, record)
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
    catalog = strict_json(arguments["compatibility_catalog_bytes"])
    # This oracle's legacy booleans are synthetic observations only, never runtime inputs.
    return _oracle.compatibility_errors(
        strict_json(arguments["raw_manifest"]),
        strict_json(arguments["raw_record"]),
        {"compatibility_record_available": True, "compatibility_evidence_verified": True},
        {row["id"]: row for row in catalog["gates"]},
        {
            key + "_digest": digest(arguments[key + "_bytes"])
            for key in ("acceptance_catalog", "compatibility_catalog")
        },
    )


def test_exact_record_binds_declared_results_without_qualifying_them(unit_inputs):
    before = copy.deepcopy(unit_inputs)
    result = release_compatibility.verify_release_compatibility(**unit_inputs)
    assert unit_inputs == before
    assert static_errors(unit_inputs) == []
    assert result.record_sha256 == digest(unit_inputs["raw_record"])
    assert result.acceptance_catalog_sha256 == digest(unit_inputs["acceptance_catalog_bytes"])
    assert result.compatibility_catalog_sha256 == digest(unit_inputs["compatibility_catalog_bytes"])
    assert result.declared_results == (("Q-one", "artifact_pass"), ("Q-two", "deployment_required"))
    assert (
        result.evidence_authenticity_verified
        is result.compatibility_qualified
        is result.predecessor_manifests_verified
        is result.qualified_for_runtime
        is False
    )
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.declared_results = ()


@pytest.mark.parametrize(
    "name", ["raw_record", "acceptance_catalog_bytes", "compatibility_catalog_bytes"]
)
@pytest.mark.parametrize("mutation", ["missing", "substitution", "wrong_type", "oversize"])
def test_exact_supplied_bytes_are_required(unit_inputs, name, mutation):
    if mutation == "missing":
        unit_inputs[name] = b""
    elif mutation == "substitution":
        unit_inputs[name] += b"\n"
    elif mutation == "wrong_type":
        unit_inputs[name] = {}
    else:
        unit_inputs[name] = b" " * (1024**2 + 1)
    with pytest.raises(ValueError, match="compatibility_"):
        release_compatibility.verify_release_compatibility(**unit_inputs)


@pytest.mark.parametrize(
    "case,code",
    [
        ("identity", "PKG_COMPATIBILITY_ID"),
        ("subject", "PKG_COMPATIBILITY_SUBJECT"),
        ("duplicate_gate", "PKG_COMPATIBILITY_DUPLICATE_GATE"),
        ("missing_gate", "PKG_COMPATIBILITY_GATE_COVERAGE"),
        ("unknown_gate", "PKG_COMPATIBILITY_GATE_COVERAGE"),
        ("acceptance", "PKG_COMPATIBILITY_ACCEPTANCE_COVERAGE"),
        ("evidence_subject", "PKG_COMPATIBILITY_EVIDENCE_SUBJECT"),
        ("upgrade_ref", "PKG_UPGRADE_EVIDENCE_UNRESOLVED"),
    ],
)
def test_shared_binding_rules_agree_with_static_predicate(unit_inputs, case, code):
    record = strict_json(unit_inputs["raw_record"])
    if case == "identity":
        record["record_id"] = "wrong-record"
    elif case == "subject":
        record["subject"]["artifacts"][0]["source_commit"] = "f" * 40
    elif case == "duplicate_gate":
        record["checks"].append(copy.deepcopy(record["checks"][0]))
    elif case == "missing_gate":
        record["checks"].pop()
    elif case == "unknown_gate":
        record["checks"][0]["gate_id"] = "unknown"
    elif case == "acceptance":
        record["checks"][0]["acceptance_ids"] = ["fixture-02"]
    elif case == "evidence_subject":
        record["checks"][0]["evidence_refs"][0]["subject_digest"] = "0" * 64
    else:
        manifest = strict_json(unit_inputs["raw_manifest"])
        manifest["upgrade_edges"][0]["qualification_ref"] = "unresolved"
        rewrite_manifest(unit_inputs, manifest)
    rewrite_record(unit_inputs, record)
    assert code in static_errors(unit_inputs)
    with pytest.raises(ValueError, match="compatibility_"):
        release_compatibility.verify_release_compatibility(**unit_inputs)


@pytest.mark.parametrize(
    "case", ["source", "predecessor", "rollback", "data_version", "dependency_order"]
)
def test_stale_composition_or_upgrade_policy_invalidates_subject(unit_inputs, case):
    manifest = strict_json(unit_inputs["raw_manifest"])
    if case == "source":
        manifest["artifacts"][0]["source_commit"] = "f" * 40
    elif case == "predecessor":
        manifest["upgrade_edges"][0]["from_release_manifest_digest"] = "1" * 64
    elif case == "rollback":
        manifest["upgrade_edges"][0]["rollback_policy"] = "forward_only"
    elif case == "data_version":
        manifest.update(minimum_supported_data_version=2, maximum_supported_data_version=2)
    else:
        manifest["upgrade_edges"][0]["ordered_unit_ids"].append("another-unit")
    rewrite_manifest(unit_inputs, manifest)
    with pytest.raises(ValueError, match="compatibility_subject"):
        release_compatibility.verify_release_compatibility(**unit_inputs)


def test_location_only_mirror_preserves_subject_but_not_other_verification(unit_inputs):
    manifest = strict_json(unit_inputs["raw_manifest"])
    manifest["artifacts"][1]["repository"] = "https://mirror.example.invalid/wheel.whl"
    rewrite_manifest(unit_inputs, manifest)
    release_compatibility.verify_release_compatibility(**unit_inputs)
    del unit_inputs["payload_paths"][manifest["artifacts"][1]["digest"]]
    with pytest.raises(ValueError, match="payload_missing"):
        release_compatibility.verify_release_compatibility(**unit_inputs)


@pytest.mark.parametrize(
    "case", ["pretty", "ascii_escape", "float_subject", "duplicate_keys", "bad_result"]
)
def test_canonical_record_encoding_and_shapes(unit_inputs, case):
    record = strict_json(unit_inputs["raw_record"])
    record["checks"][0]["applicability_basis"] = "Unicode \u00e9"
    rewrite_record(unit_inputs, record)
    if case == "pretty":
        unit_inputs["raw_record"] = json.dumps(record, indent=2, ensure_ascii=False).encode()
    elif case == "ascii_escape":
        unit_inputs["raw_record"] = json.dumps(
            record, sort_keys=True, separators=(",", ":")
        ).encode()
    elif case == "float_subject":
        record["subject"]["minimum_supported_data_version"] = 1.0
        rewrite_record(unit_inputs, record)
    elif case == "duplicate_keys":
        unit_inputs["raw_record"] = unit_inputs["raw_record"].replace(
            b'{"acceptance_catalog_digest":', b'{"schema_version":1,"acceptance_catalog_digest":', 1
        )
    else:
        record["checks"][0]["result"] = "passed"
        rewrite_record(unit_inputs, record)
    manifest = strict_json(unit_inputs["raw_manifest"])
    manifest["compatibility_record"]["digest"] = digest(unit_inputs["raw_record"])
    rewrite_manifest(unit_inputs, manifest)
    with pytest.raises(ValueError):
        release_compatibility.verify_release_compatibility(**unit_inputs)


@pytest.mark.parametrize(
    "case", ["missing", "substituted", "ambiguous_url", "excluded_without_evidence"]
)
def test_qualification_references_require_bytes_but_never_prove_claims(unit_inputs, case):
    record = strict_json(unit_inputs["raw_record"])
    row = record["checks"][0]["evidence_refs"][0]
    if case == "missing":
        del unit_inputs["evidence_paths"][row["digest"]]
    elif case == "substituted":
        (unit_inputs["evidence_root"] / row["digest"]).write_bytes(b"wrong")
    elif case == "ambiguous_url":
        other = copy.deepcopy(row)
        other["digest"] = "0" * 64
        record["checks"][0]["evidence_refs"].append(other)
        rewrite_record(unit_inputs, record)
    else:
        record["checks"][0].update(result="not_applicable", evidence_refs=[])
        rewrite_record(unit_inputs, record)
    with pytest.raises(ValueError):
        release_compatibility.verify_release_compatibility(**unit_inputs)


def test_exclusion_declarations_remain_unqualified(unit_inputs):
    record = strict_json(unit_inputs["raw_record"])
    record["checks"][0]["result"] = "not_applicable"
    rewrite_record(unit_inputs, record)
    result = release_compatibility.verify_release_compatibility(**unit_inputs)
    assert result.declared_results[0] == ("Q-one", "not_applicable")
    assert result.compatibility_qualified is False


@pytest.mark.parametrize(
    "case", ["duplicate_acceptance", "duplicate_gate", "unknown_acceptance", "malformed"]
)
def test_catalog_projections_are_bounded_unique_and_closed(unit_inputs, case):
    acceptance = strict_json(unit_inputs["acceptance_catalog_bytes"])
    compatibility = strict_json(unit_inputs["compatibility_catalog_bytes"])
    if case == "duplicate_acceptance":
        acceptance["tests"].append(copy.deepcopy(acceptance["tests"][0]))
    elif case == "duplicate_gate":
        compatibility["gates"].append(copy.deepcopy(compatibility["gates"][0]))
    elif case == "unknown_acceptance":
        compatibility["gates"][0]["acceptance_ids"] = ["unknown"]
    else:
        compatibility["gates"] = {}
    unit_inputs.update(
        acceptance_catalog_bytes=canonical_json(acceptance),
        compatibility_catalog_bytes=canonical_json(compatibility),
    )
    record = strict_json(unit_inputs["raw_record"])
    for name in ("acceptance_catalog", "compatibility_catalog"):
        record[name + "_digest"] = digest(unit_inputs[name + "_bytes"])
    rewrite_record(unit_inputs, record)
    with pytest.raises(ValueError, match="compatibility_catalog_"):
        release_compatibility.verify_release_compatibility(**unit_inputs)


def test_authentication_cannot_be_replaced_with_pass_booleans(inputs):
    with pytest.raises(ValueError, match="release_schema"):
        release_compatibility.verify_release_compatibility(**inputs)
    with pytest.raises(TypeError):
        release_compatibility.verify_release_compatibility(
            compatibility_evidence_verified=True, **inputs
        )


def test_native_authenticated_record_and_qualification_byte_binding(inputs):
    """Actual signature composition; synthetic qualification declarations remain false."""
    import platform
    import secrets
    import subprocess
    import tempfile

    from cryptography.hazmat.primitives import serialization

    executable = os.environ.get("AEP_COSIGN_EXECUTABLE")
    if not executable:
        pytest.skip("Set AEP_COSIGN_EXECUTABLE for native compatibility composition")
    expected = {
        ("Darwin", "arm64"): "0ce6045c42e9f21427b3a8b70d54b130ca35cdd88a38358cc303fc6fec7366ba",
        ("Linux", "x86_64"): "318a99ade4156a0c4113aa983b46c0a0830fa7896a096c63121ee47b610a94c6",
    }.get((platform.system(), platform.machine()))
    tool_bytes = Path(executable).read_bytes()
    assert digest(tool_bytes) == expected
    with tempfile.TemporaryDirectory(prefix="aep-compatibility-signing-") as directory:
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
    result = release_compatibility.verify_release_compatibility(**inputs)
    assert (
        result.compatibility_qualified
        is result.predecessor_manifests_verified
        is result.qualified_for_runtime
        is False
    )
    (inputs["evidence_root"] / result.qualification_evidence_digests[0]).write_bytes(
        b"substituted qualification bytes"
    )
    with pytest.raises(ValueError, match="payload_digest"):
        release_compatibility.verify_release_compatibility(**inputs)
