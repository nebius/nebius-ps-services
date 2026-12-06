"""Pinned local protected-key blob verification; no trust-policy ownership."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import platform
import shutil
import signal
import stat
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, rsa

from ai_support.contracts import strict_json

COSIGN_VERSION = "v3.1.6"
# Official immutable release asset identities; no caller-selected executable hash.
_COSIGN_DIGESTS = {
    ("Darwin", "arm64"): "0ce6045c42e9f21427b3a8b70d54b130ca35cdd88a38358cc303fc6fec7366ba",
    ("Linux", "x86_64"): "318a99ade4156a0c4113aa983b46c0a0830fa7896a096c63121ee47b610a94c6",
}
_BUNDLE_MEDIA_TYPE = "application/vnd.dev.sigstore.bundle.v0.3+json"
_TOOL_BYTES = 160 * 1024 * 1024
_TOOL_SECONDS = 30
_CLEANUP_SECONDS = 5


def check_cancelled(cancel_event: threading.Event) -> None:
    """Check the actual operation-owned event; no callback or implicit event."""
    if type(cancel_event) is not threading.Event:
        raise TypeError("cancel_event")
    if cancel_event.is_set():
        raise RuntimeError("verification_cancelled")


def _sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def public_key(value: bytes) -> tuple[bytes, str]:
    if (
        type(value) is not bytes
        or len(value) > 16384
        or not value.strip().startswith(b"-----BEGIN PUBLIC KEY-----")
        or not value.strip().endswith(b"-----END PUBLIC KEY-----")
        or value.count(b"-----BEGIN ") != 1
    ):
        raise ValueError("trust_key")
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
        raise ValueError("trust_key") from None
    return pem, _sha256(der)


def check_bundle(bundle: bytes, manifest_digest: str, key_digest: str) -> None:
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
        raise ValueError("bundle") from None


def _snapshot_tool(source: Path, destination: Path, *, cancel_event: threading.Event) -> str:
    check_cancelled(cancel_event)
    expected = _COSIGN_DIGESTS.get((platform.system(), platform.machine()))
    if expected is None or not isinstance(source, Path) or not source.is_absolute():
        raise RuntimeError("verifier_unavailable")
    try:
        descriptor = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, "rb") as stream, destination.open("xb") as output:
            before = os.fstat(stream.fileno())
            if not stat.S_ISREG(before.st_mode) or not 0 < before.st_size <= _TOOL_BYTES:
                raise ValueError("verifier shape")
            digest = hashlib.sha256()
            count = 0
            while True:
                check_cancelled(cancel_event)
                chunk = stream.read(65536)
                if not chunk:
                    break
                check_cancelled(cancel_event)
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
        raise RuntimeError("verifier_unavailable") from None
    check_cancelled(cancel_event)
    return expected


class _CleanupPending(RuntimeError):
    """Private custody retained after bounded cleanup could not prove absence."""

    def __init__(self, process: subprocess.Popen, directory: Path):
        super().__init__("verifier_unavailable")
        # Preserve the actual handle, including when recording ownership failed.
        # These are not serialized inputs or authority for a later PID-only kill.
        self.process = process
        self.directory = directory


def _close_process(process: subprocess.Popen) -> tuple[bool, bool]:
    """Bound exact group cleanup independently of direct-child exit status."""
    deadline = time.monotonic() + _CLEANUP_SECONDS
    fault = False
    while time.monotonic() < deadline:
        absent = False
        reaped = False
        try:
            os.killpg(process.pid, 0)
        except ProcessLookupError:
            absent = True
        except BaseException:
            fault = True
        else:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                absent = True
            except BaseException:
                fault = True
        try:
            process.wait(timeout=min(0.1, max(0.001, deadline - time.monotonic())))
            reaped = True
        except subprocess.TimeoutExpired:
            pass
        except BaseException:
            fault = True
        # A successful stop request or a reaped leader is not group absence.
        try:
            os.killpg(process.pid, 0)
        except ProcessLookupError:
            absent = True
        except BaseException:
            absent = False
            fault = True
        else:
            absent = False
        if absent and reaped:
            return True, fault
        try:
            time.sleep(min(0.05, max(0.0, deadline - time.monotonic())))
        except BaseException:
            fault = True
    return False, fault


def _verify_process(root: Path, *, cancel_event: threading.Event) -> None:
    check_cancelled(cancel_event)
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
        check_cancelled(cancel_event)
        process = subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            cwd=root,
            env={"HOME": str(root), "TMPDIR": str(root), "PATH": "/usr/bin:/bin"},
            start_new_session=True,
        )
        try:
            directory = root.stat()
            record = {
                "pid": process.pid,
                "pgid": process.pid,
                "start_new_session": True,
                "started_monotonic": time.monotonic(),
                "directory": str(root),
                "directory_device": directory.st_dev,
                "directory_inode": directory.st_ino,
                "executable": str(root / "cosign"),
                "pid_only_recovery_allowed": False,
            }
            descriptor = os.open(root / "owner.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "w") as output:
                json.dump(record, output, sort_keys=True)
            deadline = time.monotonic() + _TOOL_SECONDS
            while True:
                check_cancelled(cancel_event)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(argv[0], _TOOL_SECONDS)
                try:
                    code = process.wait(timeout=min(0.1, remaining))
                    break
                except subprocess.TimeoutExpired:
                    continue
            check_cancelled(cancel_event)
        finally:
            quiescent, cleanup_fault = _close_process(process)
            if not quiescent:
                raise _CleanupPending(process, root) from None
            if cleanup_fault:
                raise RuntimeError("verifier_unavailable") from None
    except (OSError, subprocess.TimeoutExpired):
        raise RuntimeError("verifier_unavailable") from None
    if code != 0:
        raise ValueError("signature")
    check_cancelled(cancel_event)


def verify_blob(
    *,
    raw_blob: bytes,
    bundle_bytes: bytes,
    public_pem: bytes,
    key_digest: str,
    cosign_executable: Path,
    cancel_event: threading.Event,
) -> str:
    check_cancelled(cancel_event)
    check_bundle(bundle_bytes, _sha256(raw_blob), key_digest)
    check_cancelled(cancel_event)
    root = Path(tempfile.mkdtemp(prefix="aep-signed-blob-"))
    retained = False
    try:
        tool_digest = _snapshot_tool(cosign_executable, root / "cosign", cancel_event=cancel_event)
        for name, content in (
            ("manifest.json", raw_blob),
            ("bundle.json", bundle_bytes),
            ("public.pem", public_pem),
        ):
            check_cancelled(cancel_event)
            path = root / name
            path.write_bytes(content)
            path.chmod(0o400)
        _verify_process(root, cancel_event=cancel_event)
    except _CleanupPending:
        retained = True
        raise
    finally:
        if not retained:
            shutil.rmtree(root)
    check_cancelled(cancel_event)
    return tool_digest
