"""Protected originals and genuine external observations for the local registrar."""

from __future__ import annotations

import hashlib
import os
import stat
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives.serialization import Encoding

from ai_support.login_credentials import KubernetesRuntime
from ai_support.login_freshness import load_recovery_generation

from . import current_worker_credential_contract as credential
from . import current_worker_registration_records as records
from .current_worker_inputs import parse_worker_inputs
from .inputs import leaf, protected_read
from .kubernetes_ownership import observe_kubernetes_ownership
from .kubernetes_worker_enrollment import install_worker_certificate, prepare_worker_csr
from .ownership_inputs import parse_ownership_inputs


def _require(value):
    if not value:
        raise ValueError("Worker registration inputs rejected")


def utc(value):
    return value.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _record(observation, fields):
    values = asdict(observation)
    return {
        name: utc(value) if isinstance(value, datetime) else value
        for name, value in values.items()
        if name in fields
    }


@dataclass(frozen=True, repr=False)
class Originals:
    """Private snapshot; every external producer rereads the same protected paths."""

    worker_file: Path
    installer_file: Path
    trust_file: Path
    chain_file: Path
    recovery_file: Path
    worker_raw: bytes
    installer_raw: bytes
    trust: bytes
    chain: bytes
    recovery: str

    @classmethod
    def read(cls, worker_file, installer_file, trust_file, chain_file, recovery_file):
        paths = tuple(
            Path(p) for p in (worker_file, installer_file, trust_file, chain_file, recovery_file)
        )
        _require(all(p.is_absolute() for p in paths))
        worker, installer, trust, chain = (
            protected_read(p, maximum)
            for p, maximum in zip(
                paths[:4],
                (8192, 8192, credential.MAX_CHAIN_BYTES, credential.MAX_CHAIN_BYTES),
                strict=True,
            )
        )
        recovery = load_recovery_generation(paths[4]).recovery_generation
        selected, owner = parse_worker_inputs(worker), parse_ownership_inputs(installer)
        # Only initial-create/message enroll; the other preparation profiles do not.
        records.parse_enrollment(credential.encode_enrollment(selected))
        _require(selected.recovery_generation == recovery)
        for name in ("deployment_id", "environment_id", "cluster_binding"):
            _require(getattr(selected, name) == getattr(owner, name))
        _require(selected.namespace == owner.workload_namespace)
        _require("sha256:" + selected.release_manifest_digest == owner.release_manifest_digest)
        credential.certificate_chain_digest(trust)
        credential.certificate_chain_digest(chain)
        return cls(*paths, worker, installer, trust, chain, recovery)

    @property
    def enrollment(self):
        return credential.encode_enrollment(parse_worker_inputs(self.worker_raw))

    @property
    def certificate(self):
        first = x509.load_pem_x509_certificates(self.chain)[0]
        return leaf(first.public_bytes(Encoding.DER))

    @property
    def intent(self):
        return records.registration_intent_digest(
            self.enrollment,
            issuer_trust_digest=credential.certificate_chain_digest(self.trust),
            certificate_sha256=self.certificate.fingerprint,
            certificate_chain_digest=credential.certificate_chain_digest(self.chain),
            installer_inputs_sha256=hashlib.sha256(self.installer_raw).hexdigest(),
            recovery_generation=self.recovery,
        )

    def recheck(self):
        _require(
            self
            == type(self).read(
                self.worker_file,
                self.installer_file,
                self.trust_file,
                self.chain_file,
                self.recovery_file,
            )
        )


@dataclass(frozen=True, repr=False)
class Observed:
    evidence: bytes
    deadline: datetime
    monotonic_deadline: float

    def check(self, now):
        if now >= self.deadline or time.monotonic() >= self.monotonic_deadline:
            raise ValueError("Worker registration observation expired")


async def observe(originals, worker_runtime, installer_runtime):
    """No caller evidence. Invoke the fixed credential and ownership producers."""
    records.parse_enrollment(originals.enrollment)
    _require(
        type(worker_runtime) is KubernetesRuntime and type(installer_runtime) is KubernetesRuntime
    )
    _require(worker_runtime.api_origin == installer_runtime.api_origin)
    _require(
        protected_read(worker_runtime.ca_file, 262144)
        == protected_read(installer_runtime.ca_file, 262144)
    )
    prepared = await prepare_worker_csr(worker_runtime, originals.worker_file, originals.trust_file)
    originals.recheck()
    install_started = time.monotonic()
    installed = await install_worker_certificate(
        worker_runtime,
        originals.worker_file,
        originals.trust_file,
        prepared.response.as_dict()["csr_sha256"],
        originals.chain,
    )
    worker_finished = min(time.monotonic(), install_started + installed.after.elapsed_seconds)
    owner_started = time.monotonic()
    owner = await observe_kubernetes_ownership(installer_runtime, originals.installer_file)
    owner_finished = min(time.monotonic(), owner_started + owner.elapsed_seconds)
    originals.recheck()
    response = installed.response.as_dict()
    _require(response["spki_sha256"] == prepared.response.as_dict()["spki_sha256"])
    value = {
        "schema_version": 1,
        "enrollment_sha256": hashlib.sha256(originals.enrollment).hexdigest(),
        "issuer_trust_digest": credential.certificate_chain_digest(originals.trust),
        **{
            name: response[name]
            for name in (
                "csr_sha256",
                "spki_sha256",
                "certificate_sha256",
                "certificate_chain_digest",
            )
        },
        "install_response": response,
        # Each ceremony independently observes before/after exec. These two real,
        # sequential completed observations additionally bracket prepare/install.
        "worker_before": _record(prepared.after, records.WORKER_FIELDS),
        "worker_after": _record(installed.after, records.WORKER_FIELDS),
        "installer_observation": _record(owner, records.INSTALLER_FIELDS),
        "installer_inputs_sha256": hashlib.sha256(originals.installer_raw).hexdigest(),
        "recovery_generation": originals.recovery,
    }
    evidence = records.encode_evidence(value, enrollment=originals.enrollment)
    records.validate_original_installer_inputs(
        evidence, enrollment=originals.enrollment, installer_inputs=originals.installer_raw
    )
    _require(
        records.registration_request_digest(originals.enrollment, evidence) == originals.intent
    )
    return Observed(
        evidence,
        min(
            installed.after.expires_at,
            owner.expires_at,
            installed.after.completed_at + timedelta(seconds=10),
            owner.completed_at + timedelta(seconds=10),
            owner.latest_renew_time + timedelta(seconds=owner.lease_duration_seconds),
        ),
        min(
            worker_finished + 10,
            owner_finished + 10,
            owner_finished + owner.lease_remaining_seconds,
        ),
    )


async def prepare(runtime, worker_inputs_file, issuer_trust_file, csr_output):
    """Prepare through the actual credential owner; publish one exclusive public CSR."""
    output = Path(csr_output)
    _require(output.is_absolute())
    parent = output.parent.lstat()
    _require(
        stat.S_ISDIR(parent.st_mode)
        and parent.st_uid == os.geteuid()
        and not stat.S_IMODE(parent.st_mode) & 0o077
    )
    result = await prepare_worker_csr(runtime, worker_inputs_file, issuer_trust_file)
    response = result.response.as_dict()
    raw = response.pop("csr_pem").encode("ascii")
    fd = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    return response
