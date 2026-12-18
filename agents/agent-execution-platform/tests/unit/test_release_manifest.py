"""Manifest authentication; native proof requires the actual pinned local binary."""

import base64
import copy
import dataclasses
import hashlib
import json
import os
import signal
import threading
from pathlib import Path

import pytest

from ai_support import _protected_key
from ai_support.contracts import canonical_json
from ai_support.release_manifest import verify_release_manifest

CORPUS = Path(__file__).resolve().parents[2] / "deployment/tests/fixtures/slice008/crypto"


def digest(value):
    return hashlib.sha256(value).hexdigest()


@pytest.fixture
def inputs(tmp_path):
    manifest = (CORPUS / "original-manifest.json").read_bytes()
    bundle = (CORPUS / "manifest.sigstore.json").read_bytes()
    return {
        "raw_manifest": manifest,
        "bundle_bytes": bundle,
        "public_key_pem": (CORPUS / "manifest-public.pem").read_bytes(),
        "trust_policy": json.loads((CORPUS / "manifest.policy.json").read_text()),
        "detached_signature": {
            "manifest_digest": digest(manifest),
            "signer_identity": "fixture-release",
            "bundle_url": "https://evidence.example.invalid/manifest.sigstore.json",
            "bundle_digest": digest(bundle),
        },
        "cosign_executable": tmp_path / "not-installed",
    }


@pytest.fixture
def native_inputs(inputs):
    executable = os.environ.get("AEP_COSIGN_EXECUTABLE")
    if not executable:
        pytest.skip("Set AEP_COSIGN_EXECUTABLE to the exact pinned local binary for native proof")
    inputs["cosign_executable"] = Path(executable)
    return inputs


def test_real_signature_binds_original_bytes_and_evidence(native_inputs):
    before = copy.deepcopy(native_inputs)
    result = verify_release_manifest(**native_inputs, cancel_event=threading.Event())
    assert native_inputs == before
    assert result.manifest_bytes == native_inputs["raw_manifest"]
    assert result.manifest_sha256 == digest(native_inputs["raw_manifest"])
    assert result.bundle_sha256 == digest(native_inputs["bundle_bytes"])
    assert result.detached_signature_sha256 == digest(
        canonical_json(native_inputs["detached_signature"])
    )
    assert result.trust_policy_sha256 == digest(canonical_json(native_inputs["trust_policy"]))
    assert result.signer_identity == "fixture-release"
    assert (
        result.public_key_spki_sha256
        == native_inputs["trust_policy"]["trusted_keys"][0]["public_key_digest"]
    )
    assert result.verifier_version == "v3.1.6"
    assert len(result.verifier_sha256) == 64
    assert result.qualified_for_runtime is False
    assert not hasattr(result, "verified_artifacts")
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.manifest_sha256 = "0" * 64
    native_inputs["trust_policy"]["trusted_keys"][0]["signer_identity"] = "changed"
    assert result.signer_identity == "fixture-release"


@pytest.mark.parametrize("mutation", ["whitespace", "reserialized", "field"])
def test_changed_original_bytes_never_reuse_signature(inputs, mutation):
    original = inputs["raw_manifest"]
    if mutation == "whitespace":
        inputs["raw_manifest"] += b"\n"
    elif mutation == "reserialized":
        inputs["raw_manifest"] = json.dumps(json.loads(original), indent=2).encode()
    else:
        value = json.loads(inputs["raw_manifest"])
        value["release_id"] = "substituted"
        inputs["raw_manifest"] = canonical_json(value)
    assert inputs["raw_manifest"] != original
    with pytest.raises(ValueError, match="release_binding"):
        verify_release_manifest(**inputs, cancel_event=threading.Event())
    inputs["detached_signature"]["manifest_digest"] = digest(inputs["raw_manifest"])
    with pytest.raises(ValueError, match="release_bundle"):
        verify_release_manifest(**inputs, cancel_event=threading.Event())


@pytest.mark.parametrize("case", ["duplicate", "invalid_utf8", "shape", "nonfinite", "too_large"])
def test_malformed_manifest_rejects_before_native_execution(inputs, case):
    if case == "duplicate":
        inputs["raw_manifest"] = inputs["raw_manifest"].replace(
            b"{", b'{"release_id":"duplicate",', 1
        )
    elif case == "invalid_utf8":
        inputs["raw_manifest"] = b"\xff"
    elif case == "shape":
        inputs["raw_manifest"] = b"{}"
    elif case == "nonfinite":
        inputs["raw_manifest"] = b'{"schema_version":NaN}'
    else:
        inputs["raw_manifest"] = b" " * (1024 * 1024 + 1)
    with pytest.raises(ValueError, match="release_schema"):
        verify_release_manifest(**inputs, cancel_event=threading.Event())


@pytest.mark.parametrize(
    "case",
    ["unknown_signer", "revoked_key", "wrong_key", "wrong_signer", "malformed_key", "extra_key"],
)
def test_independent_trust_cannot_come_from_artifact_metadata(inputs, case):
    if case == "unknown_signer":
        inputs["trust_policy"]["trusted_keys"][0]["signer_identity"] = "another-signer"
    elif case == "revoked_key":
        inputs["trust_policy"]["trusted_keys"][0]["public_key_digest"] = "0" * 64
    elif case == "wrong_key":
        inputs["public_key_pem"] = (CORPUS / "public-b.pem").read_bytes()
    elif case == "wrong_signer":
        inputs["detached_signature"]["signer_identity"] = "another-signer"
    elif case == "malformed_key":
        inputs["public_key_pem"] = (CORPUS / "malformed-public.pem").read_bytes()
    else:
        inputs["public_key_pem"] += inputs["public_key_pem"]
    with pytest.raises(ValueError):
        verify_release_manifest(**inputs, cancel_event=threading.Event())


@pytest.mark.parametrize(
    "case", ["digest", "duplicate", "malformed", "services", "boolean_verification"]
)
def test_detached_bundle_and_metadata_are_not_verification_authority(inputs, case):
    if case == "digest":
        inputs["bundle_bytes"] += b"\n"
    elif case == "duplicate":
        inputs["bundle_bytes"] = inputs["bundle_bytes"].replace(
            b"{", b'{"mediaType":"substitution",', 1
        )
    elif case == "malformed":
        inputs["bundle_bytes"] = b"{}"
    elif case == "services":
        value = json.loads(inputs["bundle_bytes"])
        value["verificationMaterial"]["tlogEntries"] = []
        inputs["bundle_bytes"] = canonical_json(value)
    else:
        inputs["detached_signature"]["verified"] = True
    if case in {"duplicate", "malformed", "services"}:
        inputs["detached_signature"]["bundle_digest"] = digest(inputs["bundle_bytes"])
    with pytest.raises(ValueError):
        verify_release_manifest(**inputs, cancel_event=threading.Event())


def test_substituted_signature_with_rebound_digests_fails_actual_crypto(native_inputs):
    value = json.loads(native_inputs["bundle_bytes"])
    signature = bytearray(base64.b64decode(value["messageSignature"]["signature"]))
    signature[-1] ^= 1
    value["messageSignature"]["signature"] = base64.b64encode(signature).decode()
    native_inputs["bundle_bytes"] = canonical_json(value)
    native_inputs["detached_signature"]["bundle_digest"] = digest(native_inputs["bundle_bytes"])
    with pytest.raises(ValueError, match="^release_signature$"):
        verify_release_manifest(**native_inputs, cancel_event=threading.Event())


def test_wrong_key_even_when_trusted_fails_actual_crypto(native_inputs):
    native_inputs["public_key_pem"] = (CORPUS / "public-b.pem").read_bytes()
    native_inputs["trust_policy"] = json.loads((CORPUS / "trusted-b.policy.json").read_text())
    key_digest = native_inputs["trust_policy"]["trusted_keys"][0]["public_key_digest"]
    value = json.loads(native_inputs["bundle_bytes"])
    value["verificationMaterial"]["publicKey"]["hint"] = base64.b64encode(
        bytes.fromhex(key_digest)
    ).decode()
    native_inputs["bundle_bytes"] = canonical_json(value)
    native_inputs["detached_signature"]["bundle_digest"] = digest(native_inputs["bundle_bytes"])
    with pytest.raises(ValueError, match="^release_signature$"):
        verify_release_manifest(**native_inputs, cancel_event=threading.Event())


def test_unavailable_verifier_is_operational_failure(inputs):
    with pytest.raises(RuntimeError, match="release_verifier_unavailable"):
        verify_release_manifest(**inputs, cancel_event=threading.Event())


def test_substituted_executable_is_never_executed(inputs, tmp_path):
    marker = tmp_path / "executed"
    candidate = tmp_path / "fake-cosign"
    candidate.write_text(f"#!/bin/sh\ntouch '{marker}'\nexit 0\n")
    candidate.chmod(0o700)
    inputs["cosign_executable"] = candidate
    with pytest.raises(RuntimeError, match="release_verifier_unavailable"):
        verify_release_manifest(**inputs, cancel_event=threading.Event())
    assert not marker.exists()


def test_native_timeout_reaps_owned_child_and_cleans_snapshot(native_inputs, monkeypatch, tmp_path):
    real_popen = _protected_key.subprocess.Popen
    owned = []

    def stopped_child(*args, **kwargs):
        process = real_popen(*args, **kwargs)
        owned.append(process.pid)
        os.kill(process.pid, signal.SIGSTOP)
        pid, status = os.waitpid(process.pid, os.WUNTRACED)
        assert pid == process.pid and os.WIFSTOPPED(status)
        return process

    monkeypatch.setattr(_protected_key.subprocess, "Popen", stopped_child)
    monkeypatch.setattr(_protected_key, "_TOOL_SECONDS", 0.1)
    monkeypatch.setattr(_protected_key.tempfile, "tempdir", str(tmp_path))
    with pytest.raises(RuntimeError, match="release_verifier_unavailable"):
        verify_release_manifest(**native_inputs, cancel_event=threading.Event())
    assert len(owned) == 1
    with pytest.raises(ChildProcessError):
        os.waitpid(owned[0], os.WNOHANG)
    assert list(tmp_path.iterdir()) == []


def test_pending_cleanup_preserves_exact_exception_owner_and_root(inputs, monkeypatch, tmp_path):
    """Exercise actual retention with inert process/cleanup boundaries, not native crypto."""
    import shutil

    event = threading.Event()
    scratch = tmp_path / "pending-fixture"
    scratch.mkdir()
    roots, pending, cleanup_calls = [], [], []
    original_verify = _protected_key.verify_blob

    class Process:
        pid = 161803

        def wait(self, timeout):
            return 0  # An exited leader does not establish group absence.

    process = Process()

    def popen(*args, **kwargs):
        roots.append(kwargs["cwd"])
        return process

    def uncertain_cleanup(owner):
        cleanup_calls.append(owner)
        return False, False

    def retain_exception(**kwargs):
        try:
            return original_verify(**kwargs)
        except _protected_key._CleanupPending as error:
            pending.append(error)
            raise

    monkeypatch.setattr(_protected_key.tempfile, "tempdir", str(scratch))
    monkeypatch.setattr(_protected_key, "_snapshot_tool", lambda *a, **k: "f" * 64)
    monkeypatch.setattr(_protected_key.subprocess, "Popen", popen)
    monkeypatch.setattr(_protected_key, "_close_process", uncertain_cleanup)
    monkeypatch.setattr(_protected_key, "verify_blob", retain_exception)
    try:
        with pytest.raises(RuntimeError) as observed:
            verify_release_manifest(**inputs, cancel_event=event)
        assert len(pending) == len(roots) == 1
        assert observed.value is pending[0]
        assert type(observed.value) is _protected_key._CleanupPending
        assert observed.value.process is process
        assert observed.value.directory is roots[0]
        assert cleanup_calls == [process] and not event.is_set()
        root = roots[0]
        assert root.is_dir() and root.stat().st_mode & 0o777 == 0o700
        retained = json.loads((root / "owner.json").read_text())
        assert retained["pid"] == retained["pgid"] == process.pid
        assert retained["directory"] == str(root)
        assert retained["directory_inode"] == root.stat().st_ino
        assert retained["directory_device"] == root.stat().st_dev
        assert retained["pid_only_recovery_allowed"] is False
        assert (root / "manifest.json").read_bytes() == inputs["raw_manifest"]
        assert (root / "bundle.json").read_bytes() == inputs["bundle_bytes"]
        assert str(observed.value) == "verifier_unavailable"
    finally:
        # Only inert fixture files exist; no process was launched. Product
        # retention is asserted above before this independent test cleanup.
        for root in roots:
            assert root.parent == scratch
            shutil.rmtree(root)
    assert list(scratch.iterdir()) == []


@pytest.mark.parametrize(
    "error,diagnostic",
    [
        (ValueError("signature"), "release_signature"),
        (RuntimeError("private verifier detail"), "release_verifier_unavailable"),
    ],
)
def test_ordinary_verifier_failures_keep_fixed_facade_diagnostics(
    inputs, monkeypatch, error, diagnostic
):
    def fail(**kwargs):
        raise error

    monkeypatch.setattr(_protected_key, "verify_blob", fail)
    with pytest.raises(type(error), match="^" + diagnostic + "$") as observed:
        verify_release_manifest(**inputs, cancel_event=threading.Event())
    assert type(observed.value) is type(error)
    assert observed.value is not error
    assert observed.value.__cause__ is None and observed.value.__suppress_context__
    assert not hasattr(observed.value, "process") and not hasattr(observed.value, "directory")
