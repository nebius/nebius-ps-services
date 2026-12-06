"""Protected historical retention; no import, current head, or runtime authority."""

from __future__ import annotations

import asyncio
import hashlib
import threading
import time
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.pq import TransactionStatus
from psycopg.types.json import Jsonb

from ai_support.configuration_artifacts import _bounded_policy, verify_and_assemble_configuration
from ai_support.configuration_review_evidence import read_configuration_review_evidence
from ai_support.contracts import canonical_json, strict_json

from .configuration_evidence_migration import BLOB_LIMITS, INPUT_LIMITS, RETAINED_LIMIT
from .inputs import identity
from .registry import _binding, _bounds, _clock, _deadline, _guard, _owner

_ASSEMBLY_BYTES = tuple(INPUT_LIMITS)[:9]
_SCOPE = ("expected_repository_binding_id", "expected_environment_id", "expected_deployment_id")
_PUBLIC = ("configuration_trust_policy", "release_trust_policy", "release_signature")
_ASSEMBLY = {
    *_ASSEMBLY_BYTES,
    *_SCOPE,
    *_PUBLIC,
    "configuration_signer_identity",
    "cosign_executable",
}
_REVIEW_BYTES = tuple(INPUT_LIMITS)[9:]
_REVIEW = {
    *_REVIEW_BYTES,
    *_SCOPE,
    "raw_manifest",
    "reader_credential",
    "expected_tls_ca_sha256",
    "review_request_id",
    "application_directory",
    "prior_desired_commit_sha",
}
_IDENTITIES = (
    "deployment_id",
    "environment_id",
    "review_evidence_id",
    "evidence_artifact_id",
    "operation_id",
)
_COLUMNS = (
    *_IDENTITIES,
    "request_sha256",
    "metadata",
    "metadata_bytes",
    "metadata_sha256",
    *BLOB_LIMITS,
)
_SELECT = sql.SQL("SELECT {} FROM aep.configuration_evidence ").format(
    sql.SQL(",").join(map(sql.Identifier, _COLUMNS))
)


class ConfigurationEvidenceError(ValueError):
    """Fixed error; no credentials, original documents, or database details."""


def _reject():
    raise ConfigurationEvidenceError("Configuration evidence rejected")


def _require(value):
    if not value:
        _reject()


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _text(value):
    _require(type(value) is str and 0 < len(value) <= 512 and "\x00" not in value)
    value.encode("utf-8", "strict")
    return value


def _bytes(value, limit):
    _require(type(value) is bytes and 0 < len(value) <= limit)
    return value


def _snapshot(
    operation_id, review_evidence_id, evidence_artifact_id, assembly_inputs, review_inputs
):
    _require(type(assembly_inputs) is dict and set(assembly_inputs) == _ASSEMBLY)
    _require(type(review_inputs) is dict and set(review_inputs) == _REVIEW)
    assembly, review = dict(assembly_inputs), dict(review_inputs)
    blobs = {}
    for name, limit in INPUT_LIMITS.items():
        source = assembly if name in _ASSEMBLY_BYTES else review
        blobs[name] = _bytes(source[name], limit)
    _require(
        _bytes(review["raw_manifest"], INPUT_LIMITS["raw_manifest"]) == assembly["raw_manifest"]
    )
    public = {}
    for name in _PUBLIC:
        value, raw = _bounded_policy(
            assembly[name], limit=16 * 1024 if name == "release_signature" else 1024 * 1024
        )
        assembly[name], public[name] = value, strict_json(raw)
    for name in _SCOPE:
        _text(assembly[name])
        _text(review[name])
        _require(assembly[name] == review[name])
    _require(isinstance(assembly["cosign_executable"], Path))
    _bytes(review["reader_credential"], 16 * 1024)
    _require(all(0x21 <= value <= 0x7E for value in review["reader_credential"]))
    _require(_sha(blobs["tls_ca_pem"]) == review["expected_tls_ca_sha256"])
    for name in ("review_request_id", "application_directory", "expected_tls_ca_sha256"):
        _text(review[name])
    prior = review["prior_desired_commit_sha"]
    _require(
        prior is None
        or type(prior) is str
        and len(prior) == 40
        and all(c in "0123456789abcdef" for c in prior)
    )
    selected_scope = strict_json(blobs["raw_expected_review_scope"])
    scope = {
        "deployment_id": identity(assembly["expected_deployment_id"]),
        "environment_id": identity(assembly["expected_environment_id"]),
        "review_evidence_id": identity(review_evidence_id),
        "evidence_artifact_id": identity(evidence_artifact_id),
        "operation_id": identity(operation_id),
    }
    _require(
        selected_scope
        == {"kind": "deployment", **{k: scope[k] for k in ("deployment_id", "environment_id")}}
    )
    semantic = {
        "action": "retain_configuration_evidence",
        "version": 1,
        **scope,
        "repository_binding_id": assembly["expected_repository_binding_id"],
        "configuration_signer_identity": _text(assembly["configuration_signer_identity"]),
        "public_trust": public,
        "original_inputs": {
            name: {"sha256": _sha(raw), "size": len(raw)} for name, raw in blobs.items()
        },
        "review_request_id": review["review_request_id"],
        "application_directory": review["application_directory"],
        "prior_desired_commit_sha": prior,
    }
    raw = canonical_json(semantic)
    _require(len(raw) + sum(map(len, blobs.values())) <= RETAINED_LIMIT)
    return assembly, review, blobs, semantic, _sha(raw)


@contextmanager
def _transaction(connection, binding):
    _require(connection.info.transaction_status == TransactionStatus.IDLE)
    with connection.transaction():
        started = time.monotonic()
        _bounds(connection)
        _owner(connection, binding)
        yield started
        _deadline(started)


@dataclass(frozen=True, slots=True, repr=False)
class RetainedConfigurationEvidence:
    """Detached historical bytes. This object grants no current authority."""

    metadata_bytes: bytes
    original_bytes: tuple[tuple[str, bytes], ...]

    @property
    def review_evidence(self):
        return strict_json(self.metadata_bytes, max_bytes=RETAINED_LIMIT)["review_evidence"]

    @property
    def receipt(self):
        return strict_json(self.metadata_bytes, max_bytes=RETAINED_LIMIT)["receipt"]


def _retained(row):
    data = dict(zip(_COLUMNS, row, strict=True))
    raw = bytes(data["metadata_bytes"])
    _require(0 < len(raw) <= RETAINED_LIMIT)
    metadata = strict_json(raw, max_bytes=RETAINED_LIMIT)
    _require(canonical_json(metadata) == raw and metadata == data["metadata"])
    _require(_sha(raw) == data["metadata_sha256"])
    _require(
        set(metadata)
        == {
            *_IDENTITIES,
            "version",
            "request_sha256",
            "semantic_request",
            "byte_sha256",
            "verification",
            "review_evidence",
            "receipt",
        }
    )
    _require(metadata["version"] == 1 and type(metadata["version"]) is int)
    for name in (*_IDENTITIES, "request_sha256"):
        _require(metadata[name] == data[name])
    _require(_sha(canonical_json(metadata["semantic_request"])) == data["request_sha256"])
    for name in _IDENTITIES:
        _require(metadata["semantic_request"][name] == data[name])
    blobs = {name: bytes(data[name]) for name in BLOB_LIMITS}
    _require(set(metadata["byte_sha256"]) == set(blobs))
    for name, value in blobs.items():
        _bytes(value, BLOB_LIMITS[name])
        _require(_sha(value) == metadata["byte_sha256"][name])
    _require(len(raw) + sum(map(len, blobs.values())) <= RETAINED_LIMIT)
    for name in INPUT_LIMITS:
        _require(
            metadata["semantic_request"]["original_inputs"][name]
            == {"sha256": _sha(blobs[name]), "size": len(blobs[name])}
        )
    evidence, receipt = metadata["review_evidence"], metadata["receipt"]
    _require(evidence["review_evidence_id"] == data["review_evidence_id"])
    _require(evidence["evidence_artifact_id"] == data["evidence_artifact_id"])
    _require(
        evidence["review_scope"]
        == {
            "kind": "deployment",
            "deployment_id": data["deployment_id"],
            "environment_id": data["environment_id"],
        }
    )
    _require(receipt["request_sha256"] == data["request_sha256"])
    for name in ("deployment_id", "environment_id"):
        _require(receipt[name] == data[name])
    _require(
        receipt["operation_id"] == data["operation_id"] and receipt["review_evidence"] == evidence
    )
    return RetainedConfigurationEvidence(raw, tuple(blobs.items()))


def _prior(connection, scope, request_sha256):
    row = connection.execute(
        _SELECT + sql.SQL("WHERE operation_id=%s"), (scope["operation_id"],)
    ).fetchone()
    if row is not None:
        retained = _retained(row)
        metadata = strict_json(retained.metadata_bytes, max_bytes=RETAINED_LIMIT)
        _require(all(metadata[name] == scope[name] for name in _IDENTITIES))
        _require(metadata["request_sha256"] == request_sha256)
        return retained
    conflict = connection.execute(
        "SELECT 1 FROM aep.configuration_evidence WHERE deployment_id=%s AND environment_id=%s "
        "AND (review_evidence_id=%s OR evidence_artifact_id=%s)",
        tuple(
            scope[name]
            for name in (
                "deployment_id",
                "environment_id",
                "review_evidence_id",
                "evidence_artifact_id",
            )
        ),
    ).fetchone()
    _require(conflict is None)
    return None


def _join(assembly, observed, semantic, blobs):
    revision = strict_json(blobs["raw_revision"])
    intent = strict_json(observed.intent_bytes)
    provenance = strict_json(observed.evidence_bytes, max_bytes=BLOB_LIMITS["merged_review"])
    _require(canonical_json(intent) == observed.intent_bytes)
    _require(_sha(observed.intent_bytes) == observed.candidate_digest)
    _require(_sha(observed.evidence_bytes) == observed.evidence_digest)
    _require(revision["review_evidence_id"] == semantic["review_evidence_id"])
    _require(revision["commit_sha"] == observed.merge_commit_sha)
    _require(
        assembly.configuration.payload_sha256
        == intent["configuration_digest"]
        == revision["configuration_digest"]
    )
    _require(
        assembly.release.manifest.manifest_sha256
        == observed.release_manifest_digest
        == intent["release_manifest_digest"]
        == _sha(blobs["raw_manifest"])
    )
    _require(assembly.schema_sha256 == observed.schema_sha256 == provenance["schema_sha256"])
    for name in (
        "repository_binding_id",
        "deployment_id",
        "environment_id",
        "application_directory",
        "review_request_id",
    ):
        _require(intent[name] == semantic[name])
    _require(intent["source"] == "direct_git")
    _require(intent["review_scope"] == strict_json(blobs["raw_expected_review_scope"]))
    _require(
        intent["review_policy_digest"]
        == observed.review_policy_digest
        == provenance["review_policy_digest"]
    )
    _require(provenance["candidate_digest"] == observed.candidate_digest)
    _require(intent["review_head_commit_sha"] == observed.review_head_commit_sha)
    evidence = {
        "review_evidence_id": semantic["review_evidence_id"],
        "repository_binding_id": semantic["repository_binding_id"],
        "environment_id": semantic["environment_id"],
        "commit_sha": observed.merge_commit_sha,
        "configuration_digest": assembly.configuration.payload_sha256,
        "candidate_digest": _sha(observed.intent_bytes),
        "review_policy_digest": observed.review_policy_digest,
        "evidence_artifact_id": semantic["evidence_artifact_id"],
        "verified_at": observed.completed_at,
        "source": "direct_git",
        "review_status": "approved",
        "review_scope": intent["review_scope"],
    }
    retained = {
        **blobs,
        "assembled_profile": assembly.profile_bytes,
        "merged_review": observed.evidence_bytes,
        "review_intent": observed.intent_bytes,
    }
    for name, value in retained.items():
        _bytes(value, BLOB_LIMITS[name])
    verification = {
        "schema_sha256": assembly.schema_sha256,
        "payload_schema_sha256": assembly.configuration.payload_schema_sha256,
        "assembled_profile_sha256": assembly.profile_sha256,
        "configuration_verifier_sha256": assembly.configuration.verifier_sha256,
        "configuration_trust_sha256": assembly.configuration.trust_policy_sha256,
        "release_manifest_sha256": observed.release_manifest_digest,
        "review_started_at": observed.started_at,
        "review_completed_at": observed.completed_at,
        "review_head_commit_sha": observed.review_head_commit_sha,
        "merge_commit_sha": observed.merge_commit_sha,
        "review_observation_sha256": observed.evidence_digest,
        "provider_profile": observed.provider_profile,
    }
    return retained, evidence, verification


def _cancelled(cancel_event):
    if type(cancel_event) is not threading.Event:
        raise TypeError("cancel_event")
    if cancel_event.is_set():
        raise asyncio.CancelledError


async def _assemble_originals(assembly_args, *, cancel_event):
    """Own the fixed assembly verifier through cancellation and thread completion."""
    _cancelled(cancel_event)
    pending = asyncio.to_thread(
        verify_and_assemble_configuration, **assembly_args, cancel_event=cancel_event
    )
    try:
        task = asyncio.create_task(pending)
    except BaseException:
        pending.close()
        cancel_event.set()
        raise
    try:
        while not task.done():
            _cancelled(cancel_event)
            await asyncio.wait((task,), timeout=0.05)
        _cancelled(cancel_event)
        return task.result()
    except asyncio.CancelledError:
        cancel_event.set()
        raise
    finally:
        if not task.done():
            cancel_event.set()
            while not task.done():
                try:
                    await asyncio.shield(task)
                except asyncio.CancelledError:
                    cancel_event.set()
                except Exception:
                    break
            with suppress(BaseException):
                task.result()
        elif cancel_event.is_set():
            with suppress(BaseException):
                task.result()


async def retain_configuration_evidence(
    connection,
    binding,
    *,
    operation_id,
    review_evidence_id,
    evidence_artifact_id,
    assembly_inputs,
    review_inputs,
    cancel_event: threading.Event,
):
    """Authenticate, observe outside SQL, and retain one original historical receipt.

    Both input dictionaries are closed raw-input interfaces of the existing
    verifiers. They cannot contain caller verification objects. The connection
    remains caller-owned and idle on return; SET LOCAL authority never escapes.
    """
    try:
        _cancelled(cancel_event)
        _require(connection.info.transaction_status == TransactionStatus.IDLE)
        binding = _binding(binding)
        assembly_args, review_args, blobs, semantic, request_sha256 = _snapshot(
            operation_id, review_evidence_id, evidence_artifact_id, assembly_inputs, review_inputs
        )
        scope = {name: semantic[name] for name in _IDENTITIES}
        with _transaction(connection, binding):
            prior = _prior(connection, scope, request_sha256)
        _cancelled(cancel_event)
        if prior is not None:
            return prior.receipt
        # No transaction, advisory lock, or elevated local role survives this boundary.
        _require(connection.info.transaction_status == TransactionStatus.IDLE)
        assembly = await _assemble_originals(assembly_args, cancel_event=cancel_event)
        _cancelled(cancel_event)
        observed = await read_configuration_review_evidence(**review_args)
        _cancelled(cancel_event)
        retained, evidence, verification = _join(assembly, observed, semantic, blobs)
        with _transaction(connection, binding) as started:
            connection.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                ("aep.configuration.evidence.operation:" + operation_id,),
            )
            _guard(connection, scope["deployment_id"], scope["environment_id"])
            _deadline(started)
            _cancelled(cancel_event)
            prior = _prior(connection, scope, request_sha256)
            if prior is not None:
                receipt = prior.receipt
            else:
                receipt = {
                    "operation_id": operation_id,
                    "request_sha256": request_sha256,
                    "deployment_id": scope["deployment_id"],
                    "environment_id": scope["environment_id"],
                    "migration_role": binding["migration_role"],
                    "recorded_at": _clock(connection).isoformat(),
                    "review_evidence": evidence,
                }
                metadata = {
                    **scope,
                    "version": 1,
                    "request_sha256": request_sha256,
                    "semantic_request": semantic,
                    "byte_sha256": {name: _sha(value) for name, value in retained.items()},
                    "verification": verification,
                    "review_evidence": evidence,
                    "receipt": receipt,
                }
                raw = canonical_json(metadata)
                _require(len(raw) + sum(map(len, retained.values())) <= RETAINED_LIMIT)
                values = [
                    *(scope[name] for name in _IDENTITIES),
                    request_sha256,
                    Jsonb(metadata),
                    raw,
                    _sha(raw),
                    *(retained[name] for name in BLOB_LIMITS),
                ]
                _cancelled(cancel_event)
                connection.execute(
                    sql.SQL("INSERT INTO aep.configuration_evidence ({}) VALUES ({})").format(
                        sql.SQL(",").join(map(sql.Identifier, _COLUMNS)),
                        sql.SQL(",").join(sql.Placeholder() for _ in _COLUMNS),
                    ),
                    values,
                )
            _cancelled(cancel_event)
        _cancelled(cancel_event)
        return receipt
    except asyncio.CancelledError:
        cancel_event.set()
        raise
    except (
        psycopg.Error,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        OverflowError,
        UnicodeError,
    ):
        raise ConfigurationEvidenceError("Configuration evidence rejected") from None


def read_configuration_evidence(
    connection, binding, *, deployment_id, environment_id, evidence_artifact_id
):
    """Resolve a protected C10 artifact in exact deployment scope, never tenant Artifact."""
    try:
        binding = _binding(binding)
        scope = tuple(
            identity(value) for value in (deployment_id, environment_id, evidence_artifact_id)
        )
        with _transaction(connection, binding):
            row = connection.execute(
                _SELECT
                + sql.SQL(
                    "WHERE deployment_id=%s AND environment_id=%s AND evidence_artifact_id=%s"
                ),
                scope,
            ).fetchone()
            _require(row is not None)
            result = _retained(row)
        return result
    except (
        psycopg.Error,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        OverflowError,
        UnicodeError,
    ):
        raise ConfigurationEvidenceError("Configuration evidence rejected") from None
