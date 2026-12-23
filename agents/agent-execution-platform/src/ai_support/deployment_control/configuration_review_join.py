"""Pure signed-revision/repository-observation comparison; no persistence authority."""

import hashlib

from ai_support.configuration_review import OBSERVATION_BYTES
from ai_support.contracts import canonical_json, strict_json


def _require(value):
    if not value:
        raise ValueError("Configuration review correspondence rejected")


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def join_configuration_review(
    assembly, observed, *, raw_revision, raw_manifest, raw_expected_review_scope, expected
):
    """Compare actual owner observations; callers cannot substitute this for verification."""
    _require(
        type(expected) is dict
        and set(expected)
        == {
            "review_evidence_id",
            "repository_binding_id",
            "deployment_id",
            "environment_id",
            "application_directory",
            "review_request_id",
        }
    )
    revision = strict_json(raw_revision)
    intent = strict_json(observed.intent_bytes)
    provenance = strict_json(observed.evidence_bytes, max_bytes=OBSERVATION_BYTES)
    _require(canonical_json(intent) == observed.intent_bytes)
    _require(_sha(observed.intent_bytes) == observed.candidate_digest)
    _require(_sha(observed.evidence_bytes) == observed.evidence_digest)
    _require(revision["review_evidence_id"] == expected["review_evidence_id"])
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
        == _sha(raw_manifest)
    )
    _require(assembly.schema_sha256 == observed.schema_sha256 == provenance["schema_sha256"])
    for name in (
        "repository_binding_id",
        "deployment_id",
        "environment_id",
        "application_directory",
        "review_request_id",
    ):
        _require(intent[name] == expected[name])
    _require(intent["source"] == "direct_git")
    _require(intent["review_scope"] == strict_json(raw_expected_review_scope))
    _require(
        intent["review_policy_digest"]
        == observed.review_policy_digest
        == provenance["review_policy_digest"]
    )
    _require(provenance["candidate_digest"] == observed.candidate_digest)
    _require(intent["review_head_commit_sha"] == observed.review_head_commit_sha)
    return intent
