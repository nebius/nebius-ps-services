"""Private content provenance: real native crypto, never admission qualification."""

import base64
import copy
import dataclasses
import hashlib
import json
import os
import threading
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from tests.fixtures.configuration_network_proof import prove_configuration_network_denial

from ai_support import _protected_key
from ai_support import configuration_artifacts as owner
from ai_support.contracts import DATA, ContractRegistry, canonical_json, strict_json

ROOT = Path(__file__).resolve().parents[2]


def digest(value):
    return hashlib.sha256(value).hexdigest()


def signing_material():
    private = ec.generate_private_key(ec.SECP256R1())
    public = private.public_key()
    return (
        private,
        public.public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        ),
        digest(
            public.public_bytes(
                serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
            )
        ),
    )


def bundle(raw, key, key_digest):
    return canonical_json(
        {
            "mediaType": "application/vnd.dev.sigstore.bundle.v0.3+json",
            "verificationMaterial": {
                "publicKey": {"hint": base64.b64encode(bytes.fromhex(key_digest)).decode()}
            },
            "messageSignature": {
                "messageDigest": {
                    "algorithm": "SHA2_256",
                    "digest": base64.b64encode(hashlib.sha256(raw).digest()).decode(),
                },
                "signature": base64.b64encode(key.sign(raw, ec.ECDSA(hashes.SHA256()))).decode(),
            },
        }
    )


@pytest.fixture
def inputs(tmp_path):
    fixtures = json.loads((ROOT / "docs/contracts/fixtures/domain.json").read_text())
    profile = next(
        row["value"] for row in fixtures["fixtures"] if row["name"] == "DeploymentProfile-valid"
    )
    for field in ("configuration_digest", "release_manifest_digest"):
        del profile["spec"][field]
    payload = canonical_json(profile)
    binding = profile["spec"]["configuration_repositories"][0]
    raw_revision = canonical_json(
        {
            "repository_binding_id": binding["binding_id"],
            "environment_id": binding["environment_id"],
            "configuration_digest": digest(payload),
            "commit_sha": "a" * 40,
            "review_evidence_id": "private-unverified-review-claim",
            "generation": 7,
        }
    )
    key, public, key_digest = signing_material()
    return {
        "raw_revision": raw_revision,
        "raw_payload": payload,
        "trust_policy": {
            "repository_binding_id": binding["binding_id"],
            "environment_id": binding["environment_id"],
            "trusted_keys": [
                {"signer_identity": "private-publisher", "public_key_digest": key_digest}
            ],
        },
        "signer_identity": "private-publisher",
        "expected_repository_binding_id": binding["binding_id"],
        "expected_environment_id": binding["environment_id"],
        "expected_deployment_id": profile["metadata"]["name"],
        "public_key_pem": public,
        "bundle_bytes": bundle(raw_revision, key, key_digest),
        "cosign_executable": tmp_path / "not-installed",
    }


@pytest.fixture
def native_inputs(inputs):
    executable = os.environ.get("AEP_COSIGN_EXECUTABLE")
    if not executable:
        pytest.skip("Native proof requires the pinned local Cosign executable")
    inputs["cosign_executable"] = Path(executable)
    return inputs


def test_real_signature_returns_private_immutable_observations(native_inputs):
    before = copy.deepcopy(native_inputs)
    result = owner.verify_configuration_revision(**native_inputs, cancel_event=threading.Event())
    assert before == native_inputs
    assert result.revision_bytes == native_inputs["raw_revision"]
    assert result.payload_bytes == native_inputs["raw_payload"]
    assert result.revision_sha256 == digest(result.revision_bytes)
    assert result.payload_sha256 == digest(result.payload_bytes)
    assert result.trust_policy_sha256 == digest(canonical_json(native_inputs["trust_policy"]))
    assert result.bundle_sha256 == digest(native_inputs["bundle_bytes"])
    assert result.schema_sha256 == digest((DATA / "schemas/domain.schema.json").read_bytes())
    assert len(result.payload_schema_sha256) == len(result.verifier_sha256) == 64
    assert result.verifier_version == "v3.1.6"
    assert result.qualified_for_runtime is False
    assert result.environment_id != result.deployment_id
    assert not hasattr(result, "release_manifest_digest")
    assert not hasattr(result, "review_approved")
    for content in ["private-publisher", "sample-staging", "sample/project", "private-unverified"]:
        assert content not in repr(result)
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.payload_bytes = b"{}"
    native_inputs["trust_policy"]["trusted_keys"].clear()
    assert result.signer_identity == "private-publisher"


@pytest.mark.parametrize("field", ["raw_revision", "raw_payload"])
@pytest.mark.parametrize("case", ["whitespace", "pretty", "duplicate", "nonfinite", "utf8", "deep"])
def test_raw_json_must_be_strict_bounded_and_canonical(inputs, field, case):
    if case == "whitespace":
        inputs[field] += b"\n"
    elif case == "pretty":
        inputs[field] = json.dumps(json.loads(inputs[field]), indent=2).encode()
    elif case == "duplicate":
        inputs[field] = b'{"duplicate":1,"duplicate":2}'
    elif case == "nonfinite":
        inputs[field] = b'{"secret":NaN}'
    elif case == "utf8":
        inputs[field] = b"\xff"
    else:
        inputs[field] = b"[" * 34 + b"0" + b"]" * 34
    with pytest.raises(ValueError, match="^configuration_schema$"):
        owner.verify_configuration_revision(**inputs, cancel_event=threading.Event())


@pytest.mark.parametrize(
    "field,limit",
    [
        ("raw_revision", 16384),
        ("public_key_pem", 16384),
        ("raw_payload", 1048576),
        ("bundle_bytes", 1048576),
    ],
)
@pytest.mark.parametrize("case", ["large", "mutable", "empty"])
def test_all_byte_bounds_precede_parsing_and_copy(inputs, monkeypatch, field, limit, case):
    inputs[field] = (
        b"x" * (limit + 1) if case == "large" else (bytearray(b"x") if case == "mutable" else b"")
    )
    monkeypatch.setattr(owner, "strict_json", lambda _: pytest.fail("parsing started"))
    monkeypatch.setattr(owner, "_bounded_policy", lambda _: pytest.fail("copy started"))
    with pytest.raises(ValueError, match="^configuration_bytes$"):
        owner.verify_configuration_revision(**inputs, cancel_event=threading.Event())


@pytest.mark.parametrize(
    "case", ["large_string", "large_nodes", "depth", "cycle", "custom", "large_encoding"]
)
def test_policy_snapshot_is_bounded_before_schema_and_native_work(inputs, monkeypatch, case):
    if case == "large_string":
        policy = {"secret": "x" * 1048577}
    elif case == "large_nodes":
        policy = {"secret": [None] * 100001}
    elif case == "depth":
        policy = {}
        for _ in range(34):
            policy = {"secret": policy}
    elif case == "cycle":
        policy = {}
        policy["secret"] = policy
    elif case == "large_encoding":
        policy = {"secret": "\0" * 180000}
    else:

        class Custom(dict):
            def items(self):
                pytest.fail("custom code invoked")

        policy = Custom()
    inputs["trust_policy"] = policy
    monkeypatch.setattr(owner, "_schemas", lambda: pytest.fail("schema started"))
    with pytest.raises(ValueError, match="^configuration_policy$"):
        owner.verify_configuration_revision(**inputs, cancel_event=threading.Event())


def test_policy_is_detached_before_validation(native_inputs, monkeypatch):
    original = owner._schemas
    expected = digest(canonical_json(native_inputs["trust_policy"]))

    def mutate_caller():
        native_inputs["trust_policy"]["trusted_keys"].clear()
        return original()

    monkeypatch.setattr(owner, "_schemas", mutate_caller)
    assert (
        owner.verify_configuration_revision(
            **native_inputs, cancel_event=threading.Event()
        ).trust_policy_sha256
        == expected
    )


@pytest.mark.parametrize("location", ["expected", "policy", "revision", "payload"])
@pytest.mark.parametrize("field", ["repository_binding_id", "environment_id"])
def test_repository_and_environment_must_match_every_owner(inputs, location, field):
    if location == "expected":
        inputs["expected_" + field] = "foreign-scope"
    elif location == "policy":
        inputs["trust_policy"][field] = "foreign-scope"
    else:
        name = "raw_" + location
        value = strict_json(inputs[name])
        if location == "payload":
            target = value["spec"]["configuration_repositories"][0]
            target["binding_id" if field == "repository_binding_id" else field] = "foreign-scope"
        else:
            value[field] = "foreign-scope"
        inputs[name] = canonical_json(value)
    with pytest.raises(ValueError, match="^configuration_scope$"):
        owner.verify_configuration_revision(**inputs, cancel_event=threading.Event())


@pytest.mark.parametrize(
    "case", ["wrong_deployment", "environment_as_deployment", "duplicate_binding"]
)
def test_deployment_is_independent_and_binding_ids_are_unique(inputs, case):
    if case == "duplicate_binding":
        value = strict_json(inputs["raw_payload"])
        row = copy.deepcopy(value["spec"]["configuration_repositories"][0])
        row["environment_id"] = "different-environment"
        value["spec"]["configuration_repositories"].append(row)
        inputs["raw_payload"] = canonical_json(value)
    else:
        inputs["expected_deployment_id"] = (
            inputs["expected_environment_id"] if case == "environment_as_deployment" else "foreign"
        )
    with pytest.raises(ValueError, match="^configuration_scope$"):
        owner.verify_configuration_revision(**inputs, cancel_event=threading.Event())


@pytest.mark.parametrize(
    "case", ["configuration_digest", "release_manifest_digest", "missing", "unknown", "constraint"]
)
def test_derived_payload_schema_preserves_canonical_constraints(inputs, case):
    value = strict_json(inputs["raw_payload"])
    if case in {"configuration_digest", "release_manifest_digest"}:
        value["spec"][case] = "0" * 64
    elif case == "missing":
        del value["spec"]["public_origin"]
    elif case == "unknown":
        value["spec"]["credential_plaintext"] = "private-secret-canary"
    else:
        value["spec"]["public_origin"] = "http://example.invalid"
    inputs["raw_payload"] = canonical_json(value)
    with pytest.raises(ValueError, match="^configuration_schema$"):
        owner.verify_configuration_revision(**inputs, cancel_event=threading.Event())
    # Deriving private validation never weakens the installed public contract.
    with pytest.raises(ValueError):
        ContractRegistry().validate("DeploymentProfile", strict_json(inputs["raw_payload"]))


def test_payload_hash_must_equal_signed_claim(inputs):
    value = strict_json(inputs["raw_payload"])
    value["metadata"]["owner"] = "changed-private-owner"
    inputs["raw_payload"] = canonical_json(value)
    with pytest.raises(ValueError, match="^configuration_binding$"):
        owner.verify_configuration_revision(**inputs, cancel_event=threading.Event())


@pytest.mark.parametrize(
    "case", ["untrusted", "wrong_selector", "alias", "unrelated_alias", "duplicate"]
)
def test_independent_policy_controls_unambiguous_key_attribution(inputs, case):
    rows = inputs["trust_policy"]["trusted_keys"]
    if case == "untrusted":
        rows[0]["public_key_digest"] = "0" * 64
    elif case == "wrong_selector":
        inputs["signer_identity"] = "unknown-signer"
    elif case == "alias":
        rows.append({**rows[0], "signer_identity": "another-identity"})
    elif case == "unrelated_alias":
        rows.extend(
            [
                {"signer_identity": name, "public_key_digest": "0" * 64}
                for name in ("first", "second")
            ]
        )
    else:
        rows.append(copy.deepcopy(rows[0]))
    with pytest.raises(ValueError, match="^configuration_(trust_policy|schema)$"):
        owner.verify_configuration_revision(**inputs, cancel_event=threading.Event())


def test_explicit_rotation_keys_for_one_identity_are_supported(native_inputs):
    native_inputs["trust_policy"]["trusted_keys"].append(
        {
            "signer_identity": native_inputs["signer_identity"],
            "public_key_digest": "0" * 64,
        }
    )
    assert (
        owner.verify_configuration_revision(
            **native_inputs, cancel_event=threading.Event()
        ).qualified_for_runtime
        is False
    )


@pytest.mark.parametrize("case", ["revision", "signature", "trusted_wrong_key", "bundle_services"])
def test_tampering_fails_real_native_crypto_or_closed_bundle(native_inputs, case):
    value = strict_json(native_inputs["bundle_bytes"])
    if case == "revision":
        revision = strict_json(native_inputs["raw_revision"])
        revision["generation"] += 1
        native_inputs["raw_revision"] = canonical_json(revision)
        value["messageSignature"]["messageDigest"]["digest"] = base64.b64encode(
            hashlib.sha256(native_inputs["raw_revision"]).digest()
        ).decode()
    elif case == "signature":
        signature = bytearray(base64.b64decode(value["messageSignature"]["signature"]))
        signature[-1] ^= 1
        value["messageSignature"]["signature"] = base64.b64encode(signature).decode()
    elif case == "trusted_wrong_key":
        _, public, key_digest = signing_material()
        native_inputs["public_key_pem"] = public
        native_inputs["trust_policy"]["trusted_keys"][0]["public_key_digest"] = key_digest
        value["verificationMaterial"]["publicKey"]["hint"] = base64.b64encode(
            bytes.fromhex(key_digest)
        ).decode()
    else:
        value["verificationMaterial"]["tlogEntries"] = []
    native_inputs["bundle_bytes"] = canonical_json(value)
    with pytest.raises(ValueError, match="^configuration_(signature|bundle)$"):
        owner.verify_configuration_revision(**native_inputs, cancel_event=threading.Event())


def test_substituted_verifier_is_never_executed(inputs, tmp_path):
    marker = tmp_path / "executed"
    tool = tmp_path / "substitute"
    tool.write_text(f"#!/bin/sh\ntouch '{marker}'\n")
    tool.chmod(0o700)
    inputs["cosign_executable"] = tool
    with pytest.raises(RuntimeError, match="^configuration_verifier_unavailable$"):
        owner.verify_configuration_revision(**inputs, cancel_event=threading.Event())
    assert not marker.exists()


def test_native_network_denial_is_measured(native_inputs, tmp_path):
    before = copy.deepcopy(native_inputs)
    result = prove_configuration_network_denial(native_inputs, tmp_path)
    assert result["denied_errno"] in (1, 13)
    assert result["revision_sha256"] == digest(native_inputs["raw_revision"])
    assert result["payload_sha256"] == digest(native_inputs["raw_payload"])
    assert result["verifier_sha256"] == digest(native_inputs["cosign_executable"].read_bytes())
    assert result["qualified_for_runtime"] is False
    assert before == native_inputs
    assert not (tmp_path / "network-proof-input.json").exists()


def test_native_process_uses_only_fixed_local_inputs(native_inputs, monkeypatch):
    original = _protected_key.subprocess.Popen
    observations = []

    def inspect(argv, **kwargs):
        root = kwargs["cwd"]
        assert argv == [
            str(root / "cosign"),
            "verify-blob",
            "--key",
            str(root / "public.pem"),
            "--bundle",
            str(root / "bundle.json"),
            "--insecure-ignore-tlog=true",
            str(root / "manifest.json"),
        ]
        assert kwargs["env"] == {"HOME": str(root), "TMPDIR": str(root), "PATH": "/usr/bin:/bin"}
        assert (root / "manifest.json").read_bytes() == native_inputs["raw_revision"]
        assert all(path.stat().st_mode & 0o077 == 0 for path in root.iterdir())
        observations.append(root)
        return original(argv, **kwargs)

    monkeypatch.setattr(_protected_key.subprocess, "Popen", inspect)
    owner.verify_configuration_revision(**native_inputs, cancel_event=threading.Event())
    assert len(observations) == 1 and not observations[0].exists()
