"""Fixed Pod-local CSR and certificate installation; no enrollment or network."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import signal
import stat
import sys
import time
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from cryptography.x509.verification import Criticality, ExtensionPolicy, PolicyBuilder, Store

from ai_support.contracts import canonical_json

from . import current_worker_credential_contract as wire
from .current_worker_purposes import PURPOSES
from .inputs import Leaf, leaf

_DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_READ = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW
_FILES = {
    "prepared": {"key.pem", "csr.pem", "request.json", "response.json"},
    "installed": {"chain.pem", "request.json", "response.json"},
}


class CredentialCommandError(ValueError):
    """Static failure, never sensitive input or underlying exception text."""


def _require(value: object) -> None:
    if not value:
        raise CredentialCommandError("Worker credential command rejected")


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _file_identity(info: os.stat_result) -> tuple[int, ...]:
    return (
        info.st_dev,
        info.st_ino,
        info.st_mode,
        info.st_uid,
        info.st_gid,
        info.st_nlink,
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
    )


def _spki(key: object) -> str:
    if not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(key.curve, ec.SECP256R1):
        raise CredentialCommandError("Worker credential public key rejected")
    return _sha(
        key.public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        )
    )


def _prepare_request(request: wire.CredentialRequest) -> wire.CredentialRequest:
    value = json.loads(wire.encode_request(request))
    value.update(operation="prepare")
    value.pop("csr_sha256", None)
    value.pop("certificate_chain_pem", None)
    return wire.parse_request(canonical_json(value))


class _Command:
    """Filesystem owner. Only the fixed CLI constructs this in product execution."""

    def __init__(
        self,
        directory: Path,
        issuer_file: Path,
        pod_uid: str,
        uid: int,
        gid: int,
        trust_uid: int = 0,
    ) -> None:
        self.directory, self.issuer_file, self.pod_uid = directory, issuer_file, pod_uid
        self.uid, self.gid, self.trust_uid = uid, gid, trust_uid
        self.started = time.monotonic()
        self.total = 0
        self.sibling_total = 0
        self.chain_not_before: datetime | None = None
        self.chain_expires_at: datetime | None = None
        self.other_spkis: set[str] = set()
        self.other_fingerprints: set[str] = set()
        self.other_registrations: set[str] = set()

    def _current(self, request: wire.CredentialRequest) -> datetime:
        _require(wire.certificate_chain_digest(self._trust()) == request.issuer_trust_digest)
        now = datetime.now(UTC)
        _require(time.monotonic() - self.started < wire.LOCAL_SECONDS)
        _require(request.pod_uid == self.pod_uid)
        _require(now < request.expires_at <= now + timedelta(hours=24))
        _require(self.chain_not_before is None or self.chain_not_before <= now)
        _require(self.chain_expires_at is None or now < self.chain_expires_at)
        return now

    def _metadata(self, info: os.stat_result, *, directory: bool = False) -> None:
        _require(stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode))
        _require(info.st_uid == self.uid and info.st_gid == self.gid)
        _require(stat.S_IMODE(info.st_mode) == (0o700 if directory else 0o600))
        if not directory:
            _require(info.st_nlink == 1)

    def _read(self, fd: int, name: str, limit: int) -> bytes:
        handle = os.open(name, _READ, dir_fd=fd)
        try:
            before = os.fstat(handle)
            self._metadata(before)
            _require(0 < before.st_size <= limit)
            raw = os.read(handle, limit + 1)
            after = os.fstat(handle)
            current = os.stat(name, dir_fd=fd, follow_symlinks=False)
            _require(
                _file_identity(before) == _file_identity(after) == _file_identity(current)
                and len(raw) == before.st_size
            )
            return raw
        finally:
            os.close(handle)

    def _trust(self) -> bytes:
        fd = os.open(self.issuer_file, _READ)
        try:
            before = os.fstat(fd)
            _require(stat.S_ISREG(before.st_mode) and before.st_uid == self.trust_uid)
            _require(before.st_nlink == 1 and not before.st_mode & 0o022)
            _require(0 < before.st_size <= wire.MAX_CHAIN_BYTES)
            raw = os.read(fd, wire.MAX_CHAIN_BYTES + 1)
            _require(
                _file_identity(before)
                == _file_identity(os.fstat(fd))
                == _file_identity(self.issuer_file.lstat())
            )
            _require(len(raw) == before.st_size)
            return raw
        finally:
            os.close(fd)

    def _open_directory(self, parent: int, name: str) -> int:
        fd = os.open(name, _DIRECTORY, dir_fd=parent)
        try:
            self._metadata(os.fstat(fd), directory=True)
        except BaseException:
            os.close(fd)
            raise
        return fd

    def _audit(self, fd: int) -> None:
        names = set(os.listdir(fd))
        _require(names <= {".lock", "prepared", "installed"})
        _require("installed" not in names or "prepared" in names)
        self.total = 0
        for name in names - {".lock"}:
            directory = self._open_directory(fd, name)
            try:
                _require(set(os.listdir(directory)) == _FILES[name])
                for filename in _FILES[name]:
                    self.total += len(self._read(directory, filename, wire.MAX_CUSTODY_BYTES))
            finally:
                os.close(directory)
        _require(self.total <= wire.MAX_CUSTODY_BYTES)

    def _publish(
        self, fd: int, name: str, files: dict[str, bytes], request: wire.CredentialRequest
    ) -> None:
        _require(set(files) == _FILES[name])
        _require(self.total + sum(len(raw) for raw in files.values()) <= wire.MAX_CUSTODY_BYTES)
        # The shared lock encloses sibling audit, selected audit and publication.
        # Charge the proposed serialized staging bytes before creating any stage.
        _require(
            self.sibling_total + self.total + sum(len(raw) for raw in files.values())
            <= wire.MAX_SHARED_CUSTODY_BYTES
        )
        stage = "." + name
        os.mkdir(stage, 0o700, dir_fd=fd)
        directory = self._open_directory(fd, stage)
        try:
            for filename, raw in files.items():
                handle = os.open(
                    filename,
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                    0o600,
                    dir_fd=directory,
                )
                try:
                    self._metadata(os.fstat(handle))
                    view = memoryview(raw)
                    while view:
                        written = os.write(handle, view)
                        _require(written > 0)
                        view = view[written:]
                    os.fsync(handle)
                finally:
                    os.close(handle)
            os.fsync(directory)
            self._current(request)
            bound = self.directory.lstat()
            self._metadata(bound, directory=True)
            _require((bound.st_dev, bound.st_ino) == (os.fstat(fd).st_dev, os.fstat(fd).st_ino))
            _require(name not in os.listdir(fd))
            os.rename(stage, name, src_dir_fd=fd, dst_dir_fd=fd)
            os.fsync(fd)
        finally:
            # A partial result remains protected and blocks silent replacement.
            os.close(directory)

    def _prepared(
        self, fd: int, request: wire.CredentialRequest
    ) -> tuple[ec.EllipticCurvePrivateKey, x509.CertificateSigningRequest, bytes]:
        directory = self._open_directory(fd, "prepared")
        try:
            expected = _prepare_request(request)
            stored = wire.parse_request(
                self._read(directory, "request.json", wire.MAX_REQUEST_BYTES)
            )
            _require(stored == expected)
            key = serialization.load_pem_private_key(
                self._read(directory, "key.pem", 4096), password=None
            )
            if not isinstance(key, ec.EllipticCurvePrivateKey) or not isinstance(
                key.curve, ec.SECP256R1
            ):
                raise CredentialCommandError("Worker credential key rejected")
            csr = x509.load_pem_x509_csr(self._read(directory, "csr.pem", wire.MAX_CSR_BYTES))
            _require(csr.is_signature_valid and _spki(csr.public_key()) == _spki(key.public_key()))
            raw = self._read(directory, "response.json", wire.MAX_RESPONSE_BYTES)
            response = wire.parse_response(raw, expected).as_dict()
            _require(response["csr_sha256"] == _sha(csr.public_bytes(serialization.Encoding.DER)))
            _require(response["spki_sha256"] == _spki(key.public_key()))
            return key, csr, raw
        finally:
            os.close(directory)

    def _verify_chain(
        self, request: wire.CredentialRequest, csr: x509.CertificateSigningRequest
    ) -> Leaf:
        if request.certificate_chain_pem is None:
            raise CredentialCommandError("Worker credential chain rejected")
        certificates = wire._certificates(request.certificate_chain_pem)
        roots = wire._certificates(self._trust())
        now = self._current(request)
        for certificate in [*certificates, *roots]:
            _require(certificate.not_valid_before_utc <= now < certificate.not_valid_after_utc)
            for extension in certificate.extensions:
                _require(
                    not extension.critical
                    or isinstance(
                        extension.value,
                        (
                            x509.BasicConstraints,
                            x509.KeyUsage,
                            x509.ExtendedKeyUsage,
                            x509.SubjectAlternativeName,
                            x509.NameConstraints,
                        ),
                    )
                )
        for certificate in roots:
            _require(certificate.extensions.get_extension_for_class(x509.BasicConstraints).value.ca)
            _require(
                certificate.extensions.get_extension_for_class(x509.KeyUsage).value.key_cert_sign
            )
        parsed = leaf(certificates[0].public_bytes(serialization.Encoding.PEM), pem=True)
        _require(parsed.fingerprint not in self.other_fingerprints)
        _require(now < request.expires_at <= parsed.not_after)
        _require(_spki(certificates[0].public_key()) == _spki(csr.public_key()))
        ca_policy = (
            ExtensionPolicy.permit_all()
            .require_present(x509.BasicConstraints, Criticality.AGNOSTIC, None)
            .require_present(x509.KeyUsage, Criticality.AGNOSTIC, None)
        )
        ee_policy = ca_policy.require_present(x509.ExtendedKeyUsage, Criticality.AGNOSTIC, None)
        verifier = (
            PolicyBuilder()
            .store(Store(roots))
            .time(now)
            .max_chain_depth(6)
            .extension_policies(ca_policy=ca_policy, ee_policy=ee_policy)
            .build_client_verifier()
        )
        verified = verifier.verify(certificates[0], certificates[1:]).chain
        supplied = [
            certificate.public_bytes(serialization.Encoding.DER) for certificate in certificates
        ]
        verified_der = [
            certificate.public_bytes(serialization.Encoding.DER) for certificate in verified
        ]
        _require(supplied in (verified_der, verified_der[:-1]))
        self.chain_not_before = max(
            certificate.not_valid_before_utc for certificate in [*certificates, *roots]
        )
        self.chain_expires_at = min(
            certificate.not_valid_after_utc for certificate in [*certificates, *roots]
        )
        return parsed

    def _execute(self, fd: int, request: wire.CredentialRequest) -> bytes:
        self._current(request)
        self._audit(fd)
        _require(self.sibling_total + self.total <= wire.MAX_SHARED_CUSTODY_BYTES)
        prepare = _prepare_request(request)
        if "prepared" not in os.listdir(fd):
            _require(request.operation == "prepare")
            key = ec.generate_private_key(ec.SECP256R1())
            _require(_spki(key.public_key()) not in self.other_spkis)
            csr = (
                x509.CertificateSigningRequestBuilder()
                .subject_name(
                    x509.Name(
                        [
                            x509.NameAttribute(NameOID.COMMON_NAME, "aep-case-worker"),
                        ]
                    )
                )
                .sign(key, hashes.SHA256())
            )
            csr_pem = csr.public_bytes(serialization.Encoding.PEM)
            response = json.loads(wire.encode_request(prepare))
            response.pop("issuer_trust_digest")
            response.update(
                request_digest=prepare.request_digest,
                csr_pem=csr_pem.decode("ascii"),
                csr_sha256=_sha(csr.public_bytes(serialization.Encoding.DER)),
                spki_sha256=_spki(key.public_key()),
            )
            raw = wire.encode_response(response, prepare)
            self._publish(
                fd,
                "prepared",
                {
                    "key.pem": key.private_bytes(
                        serialization.Encoding.PEM,
                        serialization.PrivateFormat.PKCS8,
                        serialization.NoEncryption(),
                    ),
                    "csr.pem": csr_pem,
                    "request.json": wire.encode_request(prepare),
                    "response.json": raw,
                },
                request,
            )
            return raw
        key, csr, prepared = self._prepared(fd, request)
        _require(_spki(key.public_key()) not in self.other_spkis)
        if request.operation == "prepare":
            self._current(request)
            return prepared
        chain_pem = request.certificate_chain_pem
        if chain_pem is None:
            raise CredentialCommandError("Worker credential chain rejected")
        _require(request.csr_sha256 == _sha(csr.public_bytes(serialization.Encoding.DER)))
        parsed = self._verify_chain(request, csr)
        if "installed" in os.listdir(fd):
            directory = self._open_directory(fd, "installed")
            try:
                stored = wire.parse_request(
                    self._read(directory, "request.json", wire.MAX_REQUEST_BYTES)
                )
                _require(stored.request_digest == request.request_digest)
                chain = self._read(directory, "chain.pem", wire.MAX_CHAIN_BYTES)
                _require(
                    wire.certificate_chain_digest(chain) == wire.certificate_chain_digest(chain_pem)
                )
                raw = self._read(directory, "response.json", wire.MAX_RESPONSE_BYTES)
                wire.parse_response(raw, request)
                self._current(request)
                return raw
            finally:
                os.close(directory)
        response = json.loads(wire.encode_request(prepare))
        response.pop("issuer_trust_digest")
        response.update(
            operation="install",
            request_digest=request.request_digest,
            csr_sha256=request.csr_sha256,
            spki_sha256=_spki(key.public_key()),
            certificate_sha256=parsed.fingerprint,
            certificate_chain_digest=wire.certificate_chain_digest(chain_pem),
        )
        raw = wire.encode_response(response, request)
        self._publish(
            fd,
            "installed",
            {
                "chain.pem": chain_pem,
                "request.json": wire.encode_request(request),
                "response.json": raw,
            },
            request,
        )
        return raw

    def _separate(self, root: int, request: wire.CredentialRequest) -> None:
        """Bounded sibling audit under one Pod-local lock; no cross-Pod authority."""
        self.other_spkis.clear()
        self.other_fingerprints.clear()
        self.other_registrations.clear()
        self.sibling_total = 0
        for purpose in PURPOSES:
            if purpose == request.purpose:
                continue
            try:
                sibling = self._open_directory(root, purpose.directory_name)
            except FileNotFoundError:
                continue
            try:
                self._audit(sibling)
                self.sibling_total += self.total
                _require(self.sibling_total <= wire.MAX_SHARED_CUSTODY_BYTES)
                if "prepared" not in os.listdir(sibling):
                    continue
                prepared = self._open_directory(sibling, "prepared")
                try:
                    original = wire.parse_request(
                        self._read(prepared, "request.json", wire.MAX_REQUEST_BYTES)
                    )
                finally:
                    os.close(prepared)
                _require(original.operation == "prepare" and original.purpose == purpose)
                _require(original.registration_id != request.registration_id)
                _require(original.registration_id not in self.other_registrations)
                self.other_registrations.add(original.registration_id)
                key, _, _ = self._prepared(sibling, original)
                spki = _spki(key.public_key())
                _require(spki not in self.other_spkis)
                self.other_spkis.add(spki)
                if "installed" in os.listdir(sibling):
                    installed = self._open_directory(sibling, "installed")
                    try:
                        claim = wire.parse_request(
                            self._read(installed, "request.json", wire.MAX_REQUEST_BYTES)
                        )
                        _require(
                            claim.operation == "install" and _prepare_request(claim) == original
                        )
                        response = wire.parse_response(
                            self._read(installed, "response.json", wire.MAX_RESPONSE_BYTES), claim
                        ).as_dict()
                        _require(response["spki_sha256"] == _spki(key.public_key()))
                        _require(
                            wire.certificate_chain_digest(
                                self._read(installed, "chain.pem", wire.MAX_CHAIN_BYTES)
                            )
                            == response["certificate_chain_digest"]
                        )
                        fingerprint = response["certificate_sha256"]
                        _require(fingerprint not in self.other_fingerprints)
                        self.other_fingerprints.add(fingerprint)
                    finally:
                        os.close(installed)
            finally:
                os.close(sibling)

    def execute(self, request: wire.CredentialRequest) -> bytes:
        try:
            _require(wire.parse_request(wire.encode_request(request)) == request)
            _require(self.directory.name == request.purpose.directory_name)
            _require(os.geteuid() == self.uid and os.getegid() == self.gid)
            root = os.open(self.directory.parent, _DIRECTORY)
            try:
                shared = os.open(
                    ".credential-purposes.lock",
                    os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK,
                    0o600,
                    dir_fd=root,
                )
                try:
                    self._metadata(os.fstat(shared))
                    _require(os.fstat(shared).st_size == 0)
                    fcntl.flock(shared, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    self._separate(root, request)
                    with suppress(FileExistsError):
                        os.mkdir(self.directory.name, mode=0o700, dir_fd=root)
                    fd = self._open_directory(root, self.directory.name)
                    try:
                        lock = os.open(
                            ".lock",
                            os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK,
                            0o600,
                            dir_fd=fd,
                        )
                        try:
                            self._metadata(os.fstat(lock))
                            _require(os.fstat(lock).st_size == 0)
                            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                            return self._execute(fd, request)
                        finally:
                            os.close(lock)
                    finally:
                        os.close(fd)
                finally:
                    os.close(shared)
            finally:
                os.close(root)
        except Exception:
            raise CredentialCommandError("Worker credential command rejected") from None


def _timeout(*_ignored: object) -> None:
    raise CredentialCommandError("Worker credential command expired")


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1 or args[0] not in {"prepare", "install"}:
        print("Worker credential command rejected.", file=sys.stderr)
        return 1
    previous = signal.signal(signal.SIGALRM, _timeout)
    timer = signal.setitimer(signal.ITIMER_REAL, wire.LOCAL_SECONDS)
    try:
        request = wire.parse_request(sys.stdin.buffer.read(wire.MAX_REQUEST_BYTES + 1))
        _require(request.operation == args[0])
        command = _Command(
            wire.custody_directory(request.purpose),
            Path(wire.ISSUER_BUNDLE),
            os.environ.get(wire.POD_UID_ENV, ""),
            wire.WORKER_UID,
            wire.WORKER_GID,
        )
        raw = command.execute(request)
        sys.stdout.buffer.write(raw)
        sys.stdout.buffer.flush()
        return 0
    except Exception:
        print("Worker credential command rejected.", file=sys.stderr)
        return 1
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)
        signal.setitimer(signal.ITIMER_REAL, *timer)


if __name__ == "__main__":
    raise SystemExit(main())
