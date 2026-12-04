"""Exact-byte manifest authentication with a pinned, local protected-key verifier.

No artifact downloads, evidence qualification, desired-state import or activation.
Trust policy and public key provenance belong to the independent caller boundary.
"""

from __future__ import annotations

import base64
import hashlib
import os
import platform
import signal
import stat
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, rsa

from ai_support.contracts import ContractRegistry, canonical_json, strict_json

COSIGN_VERSION = "v3.1.6"
# Official immutable release asset identities; no caller-selected executable hash.
_COSIGN_DIGESTS = {
    ("Darwin", "arm64"): "0ce6045c42e9f21427b3a8b70d54b130ca35cdd88a38358cc303fc6fec7366ba",
    ("Linux", "x86_64"): "318a99ade4156a0c4113aa983b46c0a0830fa7896a096c63121ee47b610a94c6",
}
_BUNDLE_MEDIA_TYPE = "application/vnd.dev.sigstore.bundle.v0.3+json"
_TOOL_BYTES = 160 * 1024 * 1024
_TOOL_SECONDS = 30


@dataclass(frozen=True, slots=True)
class VerifiedManifest:
    """Immutable observations, not a deserializable grant or activation token."""

    manifest_bytes: bytes
    manifest_sha256: str
    release_id: str
    signer_identity: str
    public_key_spki_sha256: str
    trust_policy_sha256: str
    detached_signature_sha256: str
    bundle_sha256: str
    verifier_sha256: str
    verifier_version: str = COSIGN_VERSION
    qualified_for_runtime: bool = False


def _sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _public_key(value: bytes) -> tuple[bytes, str]:
    if (
        type(value) is not bytes
        or len(value) > 16384
        or not value.strip().startswith(b"-----BEGIN PUBLIC KEY-----")
        or not value.strip().endswith(b"-----END PUBLIC KEY-----")
        or value.count(b"-----BEGIN ") != 1
    ):
        raise ValueError("release_trust_key")
    try:
        key = serialization.load_pem_public_key(value)
        if not isinstance(
            key, (ec.EllipticCurvePublicKey, rsa.RSAPublicKey, ed25519.Ed25519PublicKey)
        ):
            raise ValueError("unsupported key")
        if isinstance(key, rsa.RSAPublicKey) and key.key_size < 2048:
            raise ValueError("undersized key")
        der = key.public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        pem = key.public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
    except (ValueError, TypeError, UnsupportedAlgorithm):
        raise ValueError("release_trust_key") from None
    return pem, _sha256(der)


def _check_bundle(bundle: bytes, manifest_digest: str, key_digest: str) -> None:
    try:
        value = strict_json(bundle)
        if set(value) != {"mediaType", "verificationMaterial", "messageSignature"}:
            raise ValueError("bundle shape")
        material = value["verificationMaterial"]
        message = value["messageSignature"]
        digest = message["messageDigest"]
        if (
            value["mediaType"] != _BUNDLE_MEDIA_TYPE
            or set(material) != {"publicKey"}
            or set(material["publicKey"]) != {"hint"}
            or set(message) != {"messageDigest", "signature"}
            or set(digest) != {"algorithm", "digest"}
            or digest["algorithm"] != "SHA2_256"
            or base64.b64decode(digest["digest"], validate=True).hex() != manifest_digest
            or base64.b64decode(material["publicKey"]["hint"], validate=True).hex() != key_digest
            or not base64.b64decode(message["signature"], validate=True)
        ):
            raise ValueError("bundle bindings")
    except (ValueError, TypeError, KeyError, RecursionError):
        raise ValueError("release_bundle") from None


def _snapshot_tool(source: Path, destination: Path) -> str:
    expected = _COSIGN_DIGESTS.get((platform.system(), platform.machine()))
    if expected is None or not isinstance(source, Path) or not source.is_absolute():
        raise RuntimeError("release_verifier_unavailable")
    try:
        descriptor = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, "rb") as stream, destination.open("xb") as output:
            before = os.fstat(stream.fileno())
            if not stat.S_ISREG(before.st_mode) or not 0 < before.st_size <= _TOOL_BYTES:
                raise ValueError("verifier shape")
            digest = hashlib.sha256()
            count = 0
            while chunk := stream.read(65536):
                count += len(chunk)
                if count > _TOOL_BYTES:
                    raise ValueError("verifier size")
                output.write(chunk)
                digest.update(chunk)
            after = os.fstat(stream.fileno())
            if (
                count != before.st_size
                or (before.st_size, before.st_mtime_ns, before.st_ctime_ns)
                != (after.st_size, after.st_mtime_ns, after.st_ctime_ns)
                or digest.hexdigest() != expected
            ):
                raise ValueError("verifier identity")
        destination.chmod(0o500)
    except (OSError, ValueError):
        raise RuntimeError("release_verifier_unavailable") from None
    return expected


def _verify_process(root: Path) -> None:
    # Fixed local paths and key-only bundle verification do not resolve services,
    # TUF roots, certificates, transparency logs or untrusted artifact locators.
    argv = [
        str(root / "cosign"),
        "verify-blob",
        "--key",
        str(root / "public.pem"),
        "--bundle",
        str(root / "bundle.json"),
        "--insecure-ignore-tlog=true",
        str(root / "manifest.json"),
    ]
    try:
        with subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            cwd=root,
            env={"HOME": str(root), "TMPDIR": str(root), "PATH": "/usr/bin:/bin"},
            start_new_session=True,
        ) as process:
            try:
                code = process.wait(timeout=_TOOL_SECONDS)
            finally:
                if process.poll() is None:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
    except (OSError, subprocess.TimeoutExpired):
        raise RuntimeError("release_verifier_unavailable") from None
    if code != 0:
        raise ValueError("release_signature")


def verify_release_manifest(
    *,
    raw_manifest: bytes,
    detached_signature,
    trust_policy,
    public_key_pem: bytes,
    bundle_bytes: bytes,
    cosign_executable: Path,
) -> VerifiedManifest:
    """Authenticate these exact manifest bytes against independently supplied trust.

    The bundle locator is metadata only; its bytes must be supplied locally and
    match the detached digest. This does not verify referenced artifacts/evidence.
    Consumers must call this verifier, never accept caller-constructed records.
    """
    if (
        type(raw_manifest) is not bytes
        or type(bundle_bytes) is not bytes
        or len(bundle_bytes) > 1024 * 1024
    ):
        raise ValueError("release_bytes")
    registry = ContractRegistry()
    try:
        manifest = strict_json(raw_manifest)
        registry.validate("ReleaseManifest", manifest)
        registry.validate("ReleaseSignature", detached_signature)
        registry.validate("ReleaseTrustPolicy", trust_policy)
        signature = strict_json(canonical_json(detached_signature))
        policy = strict_json(canonical_json(trust_policy))
    except (ValueError, TypeError, RecursionError):
        raise ValueError("release_schema") from None
    artifact_ids = [row["artifact_id"] for row in manifest["artifacts"]]
    if (
        len(artifact_ids) != len(set(artifact_ids))
        or manifest["minimum_supported_data_version"] > manifest["maximum_supported_data_version"]
    ):
        raise ValueError("release_schema")
    manifest_digest = _sha256(raw_manifest)
    bundle_digest = _sha256(bundle_bytes)
    if (
        signature["manifest_digest"] != manifest_digest
        or signature["bundle_digest"] != bundle_digest
        or signature["signer_identity"] != manifest["signer_identity"]
    ):
        raise ValueError("release_binding")
    public_pem, key_digest = _public_key(public_key_pem)
    if not any(
        row["signer_identity"] == signature["signer_identity"]
        and row["public_key_digest"] == key_digest
        for row in policy["trusted_keys"]
    ):
        raise ValueError("release_trust_policy")
    _check_bundle(bundle_bytes, manifest_digest, key_digest)
    with tempfile.TemporaryDirectory(prefix="aep-manifest-") as directory:
        root = Path(directory)
        tool_digest = _snapshot_tool(cosign_executable, root / "cosign")
        for name, content in (
            ("manifest.json", raw_manifest),
            ("bundle.json", bundle_bytes),
            ("public.pem", public_pem),
        ):
            path = root / name
            path.write_bytes(content)
            path.chmod(0o400)
        _verify_process(root)
    return VerifiedManifest(
        manifest_bytes=raw_manifest,
        manifest_sha256=manifest_digest,
        release_id=manifest["release_id"],
        signer_identity=signature["signer_identity"],
        public_key_spki_sha256=key_digest,
        trust_policy_sha256=_sha256(canonical_json(policy)),
        detached_signature_sha256=_sha256(canonical_json(signature)),
        bundle_sha256=bundle_digest,
        verifier_sha256=tool_digest,
    )
