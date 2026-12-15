"""Pinned local protected-key blob verification; no trust-policy ownership."""

from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import platform
import re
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
_DIGEST_PHASE_SECONDS = 120
_SIGNATURE_BYTES = 1024 * 1024
_SIGNATURE_TOTAL_BYTES = 16 * _SIGNATURE_BYTES
_SIGNATURE_COUNT = 256
_BARE_SHA256 = re.compile(r"[a-f0-9]{64}\Z")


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


def _operation_check(cancel_event: threading.Event, deadline_monotonic: float | None) -> None:
    check_cancelled(cancel_event)
    if deadline_monotonic is not None and time.monotonic() >= deadline_monotonic:
        raise RuntimeError("artifact_signature_deadline")


def _snapshot_tool(
    source: Path,
    destination: Path,
    *,
    cancel_event: threading.Event,
    deadline_monotonic: float | None = None,
) -> str:
    _operation_check(cancel_event, deadline_monotonic)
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
                _operation_check(cancel_event, deadline_monotonic)
                chunk = stream.read(65536)
                if not chunk:
                    break
                _operation_check(cancel_event, deadline_monotonic)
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
    _operation_check(cancel_event, deadline_monotonic)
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
    _run_process(root, root, argv, cancel_event=cancel_event)


def _run_process(
    root: Path,
    cwd: Path,
    argv: list[str],
    *,
    cancel_event: threading.Event,
    deadline_monotonic: float | None = None,
) -> None:
    """One custody implementation for exact sequential children and their groups."""
    try:
        _operation_check(cancel_event, deadline_monotonic)
        # The original raw-byte verifier retains its post-record 30-second cap.
        # Digest cases instead charge launch/preparation to the shared allowance.
        launched = time.monotonic() if deadline_monotonic is not None else None
        if deadline_monotonic is not None and launched >= deadline_monotonic:
            raise RuntimeError("artifact_signature_deadline")
        process = subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            cwd=cwd,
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
            if cwd != root:
                record["cwd"] = str(cwd)
            descriptor = os.open(cwd / "owner.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "w") as output:
                json.dump(record, output, sort_keys=True)
            deadline = (
                time.monotonic() + _TOOL_SECONDS
                if deadline_monotonic is None
                else min(deadline_monotonic, launched + _TOOL_SECONDS)
            )
            while True:
                _operation_check(cancel_event, deadline_monotonic)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(argv[0], _TOOL_SECONDS)
                try:
                    code = process.wait(timeout=min(0.1, remaining))
                    break
                except subprocess.TimeoutExpired:
                    continue
            _operation_check(cancel_event, deadline_monotonic)
            if deadline_monotonic is not None and time.monotonic() >= deadline:
                raise subprocess.TimeoutExpired(argv[0], _TOOL_SECONDS)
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
    _operation_check(cancel_event, deadline_monotonic)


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


def _digest_key(value: bytes) -> tuple[bytes, str]:
    try:
        pem, digest = public_key(value)
        key = serialization.load_pem_public_key(pem)
    except (ValueError, TypeError, UnsupportedAlgorithm):
        raise ValueError("artifact_signature_trust_key") from None
    if not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(key.curve, ec.SECP256R1):
        raise ValueError("artifact_signature_key_profile")
    return pem, digest


def _write_digest_file(
    path: Path, content: bytes, *, deadline_monotonic: float, cancel_event: threading.Event
) -> None:
    _operation_check(cancel_event, deadline_monotonic)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "wb") as output:
        for offset in range(0, len(content), 65536):
            _operation_check(cancel_event, deadline_monotonic)
            output.write(content[offset : offset + 65536])
        output.flush()
        os.fchmod(output.fileno(), 0o400)
    _operation_check(cancel_event, deadline_monotonic)


def _digest_name_absent(case: Path, digest: str) -> None:
    try:
        (case / ("sha256:" + digest)).lstat()
    except FileNotFoundError:
        return
    raise ValueError("artifact_signature_bundle_file")


def _verify_digest_process(
    root: Path,
    case: Path,
    digest: str,
    *,
    deadline_monotonic: float,
    cancel_event: threading.Event,
) -> None:
    _operation_check(cancel_event, deadline_monotonic)
    _digest_name_absent(case, digest)
    pending = False
    try:
        _run_process(
            root,
            case,
            [
                str(root / "cosign"),
                "verify-blob",
                "--key",
                str(root / "public.pem"),
                "--bundle",
                str(case / "bundle.json"),
                "--insecure-ignore-tlog=true",
                "sha256:" + digest,
            ],
            deadline_monotonic=deadline_monotonic,
            cancel_event=cancel_event,
        )
    except _CleanupPending:
        pending = True
        raise
    finally:
        if not pending:
            try:
                _digest_name_absent(case, digest)
            except (ValueError, OSError):
                # Preserve cancellation even when the final absence check also
                # fails; the child is already proved quiescent at this boundary.
                check_cancelled(cancel_event)
                raise
    _operation_check(cancel_event, deadline_monotonic)


def verify_digests(
    *,
    signatures: tuple[tuple[str, bytes], ...],
    public_key_pem: bytes,
    cosign_executable: Path,
    deadline_monotonic: float,
    cancel_event: threading.Event,
) -> str:
    """Verify a bounded P-256 batch over authenticated SHA-256 subjects, never locators."""
    check_cancelled(cancel_event)
    if type(deadline_monotonic) is not float or not math.isfinite(deadline_monotonic):
        raise ValueError("artifact_signature_input")
    remaining = deadline_monotonic - time.monotonic()
    if remaining <= 0:
        raise RuntimeError("artifact_signature_deadline")
    if remaining > _DIGEST_PHASE_SECONDS:
        raise ValueError("artifact_signature_input")
    if type(signatures) is not tuple or not signatures:
        raise ValueError("artifact_signature_input")
    if len(signatures) > _SIGNATURE_COUNT:
        raise ValueError("artifact_signature_limits")
    pem, key_digest = _digest_key(public_key_pem)
    _operation_check(cancel_event, deadline_monotonic)
    total = 0
    for pair in signatures:
        _operation_check(cancel_event, deadline_monotonic)
        if type(pair) is not tuple or len(pair) != 2:
            raise ValueError("artifact_signature_input")
        digest, bundle = pair
        if (
            type(digest) is not str
            or _BARE_SHA256.fullmatch(digest) is None
            or type(bundle) is not bytes
            or not bundle
        ):
            raise ValueError("artifact_signature_input")
        total += len(bundle)
        if len(bundle) > _SIGNATURE_BYTES or total > _SIGNATURE_TOTAL_BYTES:
            raise ValueError("artifact_signature_limits")
        try:
            check_bundle(bundle, digest, key_digest)
        except ValueError:
            raise ValueError("artifact_signature_bundle") from None
        _operation_check(cancel_event, deadline_monotonic)
    root = None
    retained = False
    try:
        _operation_check(cancel_event, deadline_monotonic)
        root = Path(tempfile.mkdtemp(prefix="aep-signed-digests-"))
        tool_digest = _snapshot_tool(
            cosign_executable,
            root / "cosign",
            cancel_event=cancel_event,
            deadline_monotonic=deadline_monotonic,
        )
        _operation_check(cancel_event, deadline_monotonic)
        _write_digest_file(
            root / "public.pem",
            pem,
            deadline_monotonic=deadline_monotonic,
            cancel_event=cancel_event,
        )
        for index, (digest, bundle) in enumerate(signatures):
            _operation_check(cancel_event, deadline_monotonic)
            case = root / f"case-{index:04d}"
            case.mkdir(mode=0o700)
            _write_digest_file(
                case / "bundle.json",
                bundle,
                deadline_monotonic=deadline_monotonic,
                cancel_event=cancel_event,
            )
            _verify_digest_process(
                root, case, digest, deadline_monotonic=deadline_monotonic, cancel_event=cancel_event
            )
    except _CleanupPending:
        retained = True
        raise
    except ValueError as error:
        if str(error) == "artifact_signature_bundle_file":
            raise
        raise ValueError("artifact_signature_invalid") from None
    except RuntimeError as error:
        if str(error) in {"verification_cancelled", "artifact_signature_deadline"}:
            raise
        raise RuntimeError("artifact_signature_verifier_unavailable") from None
    except OSError:
        raise RuntimeError("artifact_signature_verifier_unavailable") from None
    finally:
        if root is not None and not retained:
            try:
                shutil.rmtree(root)
            except OSError:
                raise RuntimeError("artifact_signature_verifier_unavailable") from None
    _operation_check(cancel_event, deadline_monotonic)
    return tool_digest
