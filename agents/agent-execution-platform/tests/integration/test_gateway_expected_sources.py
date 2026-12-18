"""Actual protected-key Cosign composition with independent ephemeral test keys."""

import base64
import json
import os
import tempfile
import threading
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from tests.fixtures.migration_wheel import DIST
from tests.fixtures.retained_release_catalogs import catalog_bytes
from tests.unit.test_gateway_expected_sources import make_wheel, rewrite_archive, sha

from ai_support.contracts import canonical_json
from ai_support.model_gateway.expected_code import compile_expected_codes
from ai_support.model_gateway.expected_sources import PLAN_MEMBER, capture_expected_sources

CORPUS = Path(__file__).resolve().parents[2] / "deployment/tests/fixtures/slice008/crypto"


def b64(value):
    return base64.b64encode(value).decode("ascii")


@pytest.fixture
def signed_originals(tmp_path, monkeypatch):
    executable = os.environ.get("AEP_COSIGN_EXECUTABLE")
    if not executable:
        pytest.skip("Set AEP_COSIGN_EXECUTABLE for actual protected-key source capture")
    created = []
    create_directory = tempfile.mkdtemp

    def owned_directory(*args, **kwargs):
        assert kwargs.get("prefix") == "aep-signed-blob-"
        path = Path(create_directory(*args, **{**kwargs, "dir": tmp_path}))
        created.append(path)
        return str(path)

    # Only fixture location changes; the real verifier creates, owns and removes
    # its custody tree. Postflight observes absence independently of its return.
    monkeypatch.setattr(tempfile, "mkdtemp", owned_directory)

    def sign(wheel_bytes):
        manifest = json.loads((CORPUS / "original-manifest.json").read_bytes())
        artifact = next(
            row for row in manifest["artifacts"] if row["artifact_id"] == "wheel:aep-python"
        )
        artifact["digest"] = sha(wheel_bytes)
        for evidence in artifact["evidence"]:
            evidence["subject_digest"] = artifact["digest"]
        raw_manifest = canonical_json(manifest)
        # The private key never leaves memory or enters retained fixture artifacts.
        key = ec.generate_private_key(ec.SECP256R1())
        public = key.public_key()
        public_pem = public.public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        public_der = public.public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        bundle = canonical_json(
            {
                "mediaType": "application/vnd.dev.sigstore.bundle.v0.3+json",
                "verificationMaterial": {
                    "publicKey": {"hint": b64(bytes.fromhex(sha(public_der)))}
                },
                "messageSignature": {
                    "messageDigest": {
                        "algorithm": "SHA2_256",
                        "digest": b64(bytes.fromhex(sha(raw_manifest))),
                    },
                    "signature": b64(key.sign(raw_manifest, ec.ECDSA(hashes.SHA256()))),
                },
            }
        )
        return {
            "raw_manifest": raw_manifest,
            "wheel_bytes": wheel_bytes,
            "detached_signature": {
                "manifest_digest": sha(raw_manifest),
                "signer_identity": "fixture-release",
                "bundle_url": "https://evidence.example.invalid/ephemeral-test.sigstore.json",
                "bundle_digest": sha(bundle),
            },
            "trust_policy": {
                "trusted_keys": [
                    {"signer_identity": "fixture-release", "public_key_digest": sha(public_der)}
                ]
            },
            "public_key_pem": public_pem,
            "bundle_bytes": bundle,
            "cosign_executable": Path(executable),
            **catalog_bytes(),
            "configuration_schema_bytes": (CORPUS / "configuration-schema.json").read_bytes(),
            "cancel_event": threading.Event(),
        }

    yield sign
    assert created
    assert all(not path.exists() for path in created)


def test_real_cosign_authentication_captures_and_compiles_original_wheel(signed_originals):
    arguments = signed_originals(make_wheel())
    captured = capture_expected_sources(**arguments)
    assert captured.manifest_sha256 == sha(arguments["raw_manifest"])
    assert captured.application_wheel_sha256 == sha(arguments["wheel_bytes"])
    assert captured.modules[0].source_bytes == b"def target():\n    return 7\n"
    assert captured.modules[0].source_sha256 == sha(captured.modules[0].source_bytes)
    assert captured.plan_sha256 == sha(captured.plan_bytes)
    assert captured.runtime_lock_sha256 == sha(b"version = 1\n")
    result = compile_expected_codes(captured, cancel_event=threading.Event())
    assert len(result.code_records) == 2
    assert result.qualified_for_runtime is result.authority_granted is False


@pytest.mark.parametrize(
    "member",
    [
        PLAN_MEMBER,
        "ai_support/data/agent-runtime.uv.lock",
        "ai_support/selected.py",
        DIST + "/RECORD",
    ],
)
def test_signed_wheel_rejects_each_altered_member(signed_originals, member):
    raw = make_wheel()
    arguments = signed_originals(raw)
    arguments["wheel_bytes"] = rewrite_archive(raw, member, b"altered\n")
    with pytest.raises(ValueError, match="^gateway_expected_sources_input$"):
        capture_expected_sources(**arguments)


def test_actual_signature_success_does_not_bypass_bad_record(signed_originals):
    broken = rewrite_archive(make_wheel(), "ai_support/selected.py", b"changed = 1\n")
    with pytest.raises(ValueError, match="^gateway_expected_sources_input$"):
        capture_expected_sources(**signed_originals(broken))


def test_invalid_real_signature_is_rejected_with_all_digest_bindings_updated(signed_originals):
    arguments = signed_originals(make_wheel())
    bundle = json.loads(arguments["bundle_bytes"])
    signature = bytearray(base64.b64decode(bundle["messageSignature"]["signature"]))
    signature[-1] ^= 1
    bundle["messageSignature"]["signature"] = b64(signature)
    arguments["bundle_bytes"] = canonical_json(bundle)
    arguments["detached_signature"]["bundle_digest"] = sha(arguments["bundle_bytes"])
    with pytest.raises(ValueError, match="^release_"):
        capture_expected_sources(**arguments)
