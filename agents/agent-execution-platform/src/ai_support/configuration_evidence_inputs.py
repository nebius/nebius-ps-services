"""Closed original-input capture shared by distinct historical evidence owners.

This module grants no scope, verification, persistence or replay authority.
"""

from pathlib import Path

from ai_support.configuration_artifacts import _bounded_policy
from ai_support.contracts import strict_json
from ai_support.deployment_control.configuration_evidence_migration import INPUT_LIMITS

ASSEMBLY_BYTES = tuple(INPUT_LIMITS)[:9]
REVIEW_BYTES = tuple(INPUT_LIMITS)[9:]
_SCOPE = ("expected_repository_binding_id", "expected_environment_id", "expected_deployment_id")
_PUBLIC = ("configuration_trust_policy", "release_trust_policy", "release_signature")
_ASSEMBLY = {
    *ASSEMBLY_BYTES,
    *_SCOPE,
    *_PUBLIC,
    "configuration_signer_identity",
    "cosign_executable",
}
_REVIEW = {
    *REVIEW_BYTES,
    *_SCOPE,
    "raw_manifest",
    "reader_credential",
    "expected_tls_ca_sha256",
    "review_request_id",
    "application_directory",
    "prior_desired_commit_sha",
}


def _require(value):
    if not value:
        raise ValueError("Configuration evidence inputs rejected")


def _text(value):
    _require(type(value) is str and 0 < len(value) <= 512 and "\x00" not in value)
    value.encode("utf-8", "strict")
    return value


def _bytes(value, limit):
    _require(type(value) is bytes and 0 < len(value) <= limit)
    return value


def capture_originals(assembly_inputs, review_inputs):
    """Detach policies and bound original bytes; the caller owns scope validation."""
    import hashlib

    _require(type(assembly_inputs) is dict and set(assembly_inputs) == _ASSEMBLY)
    _require(type(review_inputs) is dict and set(review_inputs) == _REVIEW)
    assembly, review = dict(assembly_inputs), dict(review_inputs)
    blobs = {}
    for name, limit in INPUT_LIMITS.items():
        source = assembly if name in ASSEMBLY_BYTES else review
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
    _text(assembly["configuration_signer_identity"])
    _require(isinstance(assembly["cosign_executable"], Path))
    _bytes(review["reader_credential"], 16 * 1024)
    _require(all(0x21 <= value <= 0x7E for value in review["reader_credential"]))
    _require(hashlib.sha256(blobs["tls_ca_pem"]).hexdigest() == review["expected_tls_ca_sha256"])
    for name in ("review_request_id", "application_directory", "expected_tls_ca_sha256"):
        _text(review[name])
    prior = review["prior_desired_commit_sha"]
    _require(
        prior is None
        or type(prior) is str
        and len(prior) == 40
        and all(c in "0123456789abcdef" for c in prior)
    )
    return assembly, review, blobs, public
