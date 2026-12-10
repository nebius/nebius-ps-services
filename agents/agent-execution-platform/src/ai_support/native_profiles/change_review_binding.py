"""Pure historical content correspondence; never draft approval or runtime authority."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from types import SimpleNamespace

from ai_support import configuration_review as review
from ai_support.configuration_native_resources import (
    _check_native_resource_reviews,
    _payload,
    _select_native_revisions,
    _validate,
)
from ai_support.configuration_review_evidence import PROFILE
from ai_support.contracts import canonical_json
from ai_support.deployment_control.configuration_evidence_migration import (
    BLOB_LIMITS,
    INPUT_LIMITS,
    RETAINED_LIMIT,
)

from . import change_storage as storage
from .change_migration import MAX_BYTES, METADATA_BYTES, SCOPE
from .review_evidence import _IDENTITIES, RetainedProjectConfigurationEvidence


class ConfigurationChangeReviewBindingError(ValueError):
    """Fixed diagnostic without original content or retained database details."""


def _require(value):
    if not value:
        raise ConfigurationChangeReviewBindingError("configuration_change_review_binding")


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _same(*values):
    encoded = [canonical_json(value) for value in values]
    _require(all(value == encoded[0] for value in encoded[1:]))


def _json(raw, limit):
    return storage._json(raw, limit)


@dataclass(frozen=True, slots=True, repr=False)
class _ConfigurationChangeReviewObservation:
    metadata_bytes: bytes

    @property
    def document(self):
        return _json(self.metadata_bytes, METADATA_BYTES)

    @property
    def qualified_for_runtime(self):
        return False

    def __repr__(self):
        return "<ConfigurationChangeReviewObservation redacted>"

    def __reduce__(self):
        raise TypeError("Private configuration review observations cannot be serialized")

    def __reduce_ex__(self, protocol):
        return self.__reduce__()

    def __getstate__(self):
        return self.__reduce__()


def _retained_documents(retained, schema):
    """Validate detached retained bytes without the reader's schema IO or authority."""
    _require(type(retained) is RetainedProjectConfigurationEvidence)
    metadata = _json(retained.metadata_bytes, RETAINED_LIMIT)
    _require(
        type(retained.original_bytes) is tuple and len(retained.original_bytes) == len(BLOB_LIMITS)
    )
    blobs = {}
    for pair in retained.original_bytes:
        _require(type(pair) is tuple and len(pair) == 2)
        name, raw = pair
        _require(type(name) is str and name in BLOB_LIMITS and name not in blobs)
        _require(type(raw) is bytes and 0 < len(raw) <= BLOB_LIMITS[name])
        blobs[name] = raw
    _require(len(retained.metadata_bytes) + sum(map(len, blobs.values())) <= RETAINED_LIMIT)
    _require(
        type(metadata) is dict
        and set(metadata)
        == {
            *_IDENTITIES,
            "version",
            "request_sha256",
            "semantic_request",
            "byte_sha256",
            "verification",
            "review_evidence",
            "receipt",
            "native_declarations",
        }
    )
    _require(type(metadata["version"]) is int and metadata["version"] == 1)
    for name in _IDENTITIES:
        storage._text(metadata[name])
    _same(metadata["byte_sha256"], {name: _sha(raw) for name, raw in blobs.items()})
    semantic = metadata["semantic_request"]
    _require(
        type(semantic) is dict
        and set(semantic)
        == {
            *_IDENTITIES,
            "action",
            "version",
            "repository_binding_id",
            "configuration_signer_identity",
            "public_trust",
            "original_inputs",
            "review_request_id",
            "application_directory",
            "prior_desired_commit_sha",
        }
    )
    _require(type(semantic["version"]) is int and semantic["version"] == 1)
    _require(semantic["action"] == "retain_project_configuration_evidence")
    _require(_sha(canonical_json(semantic)) == storage._hex(metadata["request_sha256"]))
    for name in _IDENTITIES:
        _same(semantic[name], metadata[name])
    _same(
        semantic["original_inputs"],
        {name: {"sha256": _sha(blobs[name]), "size": len(blobs[name])} for name in INPUT_LIMITS},
    )
    evidence, receipt = metadata["review_evidence"], metadata["receipt"]
    _validate("ConfigurationReviewEvidence", evidence, schema)
    _require(evidence["source"] == "direct_git" and evidence["review_status"] == "approved")
    _require(
        type(receipt) is dict
        and set(receipt)
        == {*_IDENTITIES, "request_sha256", "migration_role", "recorded_at", "review_evidence"}
    )
    for name in (*_IDENTITIES, "request_sha256"):
        _same(receipt[name], metadata[name])
    _same(receipt["review_evidence"], evidence)
    storage._text(receipt["migration_role"])
    review._timestamp(receipt["recorded_at"])
    for name in ("review_evidence_id", "evidence_artifact_id", "environment_id"):
        _same(evidence[name], metadata[name])
    _same(evidence["repository_binding_id"], semantic["repository_binding_id"])
    scope = {name: metadata[name] for name in SCOPE}
    expected_scope = {"kind": "project", **{name: scope[name] for name in SCOPE[:2]}}
    _same(
        evidence["review_scope"],
        _json(blobs["raw_expected_review_scope"], INPUT_LIMITS["raw_expected_review_scope"]),
        expected_scope,
    )
    profile = _payload(blobs["raw_payload"], schema)
    declarations = _check_native_resource_reviews(
        profile, schema=schema, expected_environment_id=scope["environment_id"]
    )
    native = [
        row
        for row in profile["spec"].get("native_resource_reviews", [])
        if all(
            row["binding"][name] == scope[name]
            for name in ("tenant_id", "application_project_id", "environment_id")
        )
    ]
    _same(metadata["native_declarations"], native)
    _require(len(declarations) >= len(native))
    return metadata, blobs, profile


def _review_intent(raw, *, policy, scope):
    intent = _json(raw, BLOB_LIMITS["review_intent"])
    for name in (
        "application_directory",
        "deployment_id",
        "environment_id",
        "repository_binding_id",
        "service_binding_id",
        "target_branch",
    ):
        storage._text(intent[name])
    for name in ("review_request_id", "repository_id"):
        review.provider_id(intent[name])
    for name in ("target_base_commit_sha", "review_base_commit_sha", "review_head_commit_sha"):
        review._commit(intent[name])
    for name in ("configuration_digest", "release_manifest_digest", "review_policy_digest"):
        review._sha(intent[name])
    # The existing writer defines the one normalized direct_git document shape.
    normalized = review._intent_bytes(
        SimpleNamespace(policy=policy, deployment_id=scope["deployment_id"]),
        SimpleNamespace(
            release_manifest_digest=intent["release_manifest_digest"],
            payload_sha256=intent["configuration_digest"],
        ),
        intent["application_directory"],
        intent["review_request_id"],
        intent["target_base_commit_sha"],
        intent["review_base_commit_sha"],
        intent["review_head_commit_sha"],
        intent["review_policy_digest"],
    )
    _require(normalized == raw)
    return intent


def _compare_configuration_change_review(draft, retained, *, schema):
    """Compare records selected by the original owner; authenticate nothing here."""
    try:
        _require(type(draft) is storage._StoredConfigurationChange)
        _require(type(draft.metadata) is storage._DraftMetadata)
        _json(draft.record_bytes, storage.RECORD_BYTES)
        rebuilt = storage._result(draft.metadata, draft.intent_bytes, draft.payload_bytes, schema)
        _require(rebuilt.record_bytes == draft.record_bytes)
        document = draft.metadata.document
        candidate = _json(draft.intent_bytes, MAX_BYTES)
        scope = document["scope"]
        metadata, blobs, profile = _retained_documents(retained, schema)
        _same(scope, {name: metadata[name] for name in SCOPE})
        _require(draft.payload_bytes == blobs["raw_payload"])
        _same(profile["metadata"]["name"], scope["deployment_id"])
        native = metadata["native_declarations"]
        selected = _select_native_revisions(
            canonical_json(candidate["selection"]),
            scope=tuple(
                scope[name] for name in ("tenant_id", "application_project_id", "environment_id")
            ),
            schema=schema,
        )
        _same(list(selected), [row["binding"] for row in native])
        semantic, evidence, verification = (
            metadata[name] for name in ("semantic_request", "review_evidence", "verification")
        )
        policy = review._policy(blobs["raw_policy"])
        _require(policy["provider"] == "github")
        intent = _review_intent(blobs["review_intent"], policy=policy, scope=scope)
        revision = _json(blobs["raw_revision"], INPUT_LIMITS["raw_revision"])
        _validate("DesiredConfigurationRevision", revision, schema)
        storage._integer(revision["generation"])
        manifest = _json(blobs["raw_manifest"], INPUT_LIMITS["raw_manifest"])
        _validate("ReleaseManifest", manifest, schema)
        release_digest = _sha(blobs["raw_manifest"])
        _same(
            candidate["release_manifest_digest"],
            intent["release_manifest_digest"],
            release_digest,
            verification["release_manifest_sha256"],
        )
        _same(
            document["configuration_digest"],
            revision["configuration_digest"],
            evidence["configuration_digest"],
            intent["configuration_digest"],
            _sha(blobs["raw_payload"]),
        )
        _same(
            candidate["repository_binding_id"],
            revision["repository_binding_id"],
            evidence["repository_binding_id"],
            intent["repository_binding_id"],
            semantic["repository_binding_id"],
        )
        _same(scope["environment_id"], revision["environment_id"], intent["environment_id"])
        _same(intent["review_scope"], evidence["review_scope"])
        _same(
            candidate["base_commit_sha"],
            semantic["prior_desired_commit_sha"],
            intent["target_base_commit_sha"],
            intent["review_base_commit_sha"],
        )
        _same(revision["review_evidence_id"], evidence["review_evidence_id"])
        _same(revision["commit_sha"], evidence["commit_sha"], verification["merge_commit_sha"])
        _same(intent["review_head_commit_sha"], verification["review_head_commit_sha"])
        _require(
            len(
                {
                    candidate["base_commit_sha"],
                    intent["review_head_commit_sha"],
                    revision["commit_sha"],
                }
            )
            == 3
        )
        _same(intent["review_policy_digest"], evidence["review_policy_digest"])
        _same(_sha(blobs["review_intent"]), evidence["candidate_digest"])
        for name in ("review_request_id", "application_directory"):
            _same(intent[name], semantic[name])
        repositories = profile["spec"]["configuration_repositories"]
        matches = [
            row for row in repositories if row["binding_id"] == candidate["repository_binding_id"]
        ]
        _require(len(matches) == 1)
        repository = _json(blobs["raw_repository_binding"], INPUT_LIMITS["raw_repository_binding"])
        _validate("ConfigurationRepositoryBinding", repository, schema)
        for name, field in (
            ("repository_binding_id", "binding_id"),
            ("environment_id", "environment_id"),
            ("provider", "provider"),
            ("service_binding_id", "service_binding_id"),
            ("repository_id", "repository_id"),
            ("target_branch", "target_branch"),
        ):
            _same(intent[name], repository[field], matches[0][field])
        _require(
            intent["application_directory"] in repository["allowed_config_paths"]
            and intent["application_directory"] in matches[0]["allowed_config_paths"]
        )
        _require(
            all(part not in {"", ".", ".."} for part in intent["application_directory"].split("/"))
        )
        _verification(
            blobs,
            verification,
            intent,
            evidence,
            profile,
            release_digest,
            prior_commit_sha=candidate["base_commit_sha"],
        )
        result = {
            "version": 1,
            "kind": "historical_content_correspondence",
            "scope": scope,
            "change_id": document["change_id"],
            "revision": document["revision"],
            "draft_metadata_sha256": draft.metadata.metadata_sha256,
            "draft_candidate_digest": document["candidate_digest"],
            "configuration_digest": document["configuration_digest"],
            "repository_binding_id": candidate["repository_binding_id"],
            "base_commit_sha": candidate["base_commit_sha"],
            "release_manifest_digest": release_digest,
            "evidence_artifact_id": evidence["evidence_artifact_id"],
            "review_evidence_id": evidence["review_evidence_id"],
            "review_metadata_sha256": _sha(retained.metadata_bytes),
            "review_candidate_digest": evidence["candidate_digest"],
            "review_policy_digest": evidence["review_policy_digest"],
            "review_request_id": intent["review_request_id"],
            "review_head_commit_sha": intent["review_head_commit_sha"],
            "merge_commit_sha": revision["commit_sha"],
            "draft_identity_reviewed": False,
        }
        raw = canonical_json(result)
        _json(raw, METADATA_BYTES)
        return _ConfigurationChangeReviewObservation(raw)
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
        raise ConfigurationChangeReviewBindingError("configuration_change_review_binding") from None


def _verification(
    blobs, verification, intent, evidence, profile, release_digest, *, prior_commit_sha
):
    _require(
        type(verification) is dict
        and set(verification)
        == {
            "schema_sha256",
            "payload_schema_sha256",
            "assembled_profile_sha256",
            "configuration_verifier_sha256",
            "configuration_trust_sha256",
            "release_manifest_sha256",
            "review_started_at",
            "review_completed_at",
            "review_head_commit_sha",
            "merge_commit_sha",
            "review_observation_sha256",
            "provider_profile",
        }
    )
    for name, value in verification.items():
        if name.endswith("sha256"):
            storage._hex(value)
    _same(verification["assembled_profile_sha256"], _sha(blobs["assembled_profile"]))
    _same(verification["review_observation_sha256"], _sha(blobs["merged_review"]))
    assembled = _json(blobs["assembled_profile"], BLOB_LIMITS["assembled_profile"])
    expected = {
        **profile,
        "spec": {
            **profile["spec"],
            "configuration_digest": evidence["configuration_digest"],
            "release_manifest_digest": release_digest,
        },
    }
    _same(assembled, expected)
    provenance = _json(blobs["merged_review"], BLOB_LIMITS["merged_review"])
    _require(type(provenance["format_version"]) is int and provenance["format_version"] == 1)
    for name in ("candidate_digest", "review_policy_digest"):
        _same(provenance[name], evidence[name])
    _same(provenance["release_manifest_digest"], release_digest)
    _same(provenance["schema_sha256"], verification["schema_sha256"])
    _same(provenance["provider_profile"], verification["provider_profile"], PROFILE)
    _same(provenance["started_at"], verification["review_started_at"])
    _same(provenance["completed_at"], verification["review_completed_at"], evidence["verified_at"])
    _require(
        review._timestamp(provenance["started_at"]) <= review._timestamp(provenance["completed_at"])
    )
    snapshots = provenance["snapshots"]
    _require(type(snapshots) is list and len(snapshots) == 2)
    _same(*snapshots)
    observed = snapshots[0]
    for name in ("target_base_commit_sha", "review_base_commit_sha"):
        _same(observed[name], intent[name])
    for name, field in (
        ("review_request_id", "request_id"),
        ("repository_id", "repository_id"),
        ("target_branch", "target_branch"),
        ("review_head_commit_sha", "review_head_commit_sha"),
    ):
        _same(observed["anchor"][field], intent[name])
    merge, head = verification["merge_commit_sha"], intent["review_head_commit_sha"]
    _same(observed["anchor"]["merge_commit_sha"], observed["merge_commit"]["sha"], merge)
    _same(observed["head_commit"]["sha"], head)
    _same(observed["merge_commit"]["parents"], [intent["target_base_commit_sha"], head])
    if prior_commit_sha is None:
        _require(observed["ancestry"] is None)
    else:
        review._commit(prior_commit_sha)
        _same(observed["ancestry"]["prior_commit_sha"], prior_commit_sha)
        _same(observed["ancestry"]["merge_commit_sha"], merge)
        _require(observed["ancestry"]["status"] in {"identical", "ahead"})
    for name in ("head_source", "merge_source"):
        _same(observed[name]["configuration_digest"], evidence["configuration_digest"])
        _same(observed[name]["release_manifest_digest"], release_digest)
        for key in ("schema_sha256", "payload_schema_sha256"):
            _same(observed[name][key], verification[key])
