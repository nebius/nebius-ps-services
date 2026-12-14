"""Declared historical bytes prove pure correspondence, never retained authority."""

import copy
import dataclasses
import hashlib
import json
import pickle
from types import SimpleNamespace

import pytest
from tests.unit.test_configuration_change_storage import declared_arguments, metadata_for
from tests.unit.test_configuration_native_resources import (
    artifact_revision,
    declaration,
    repository_revision,
    revision,
)
from tests.unit.test_configuration_review import inputs as review_inputs

from ai_support.configuration_review_evidence import PROFILE
from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control.configuration_evidence_migration import (
    BLOB_LIMITS,
    INPUT_LIMITS,
    RETAINED_LIMIT,
)
from ai_support.native_profiles import change_review_binding as owner
from ai_support.native_profiles import change_storage as storage
from ai_support.native_profiles.change_migration import MAX_BYTES, METADATA_BYTES, REVISE
from ai_support.native_profiles.review_evidence import RetainedProjectConfigurationEvidence

BASE, HEAD, MERGE = (value * 40 for value in "abc")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def retained(metadata, blobs):
    return RetainedProjectConfigurationEvidence(canonical_json(metadata), tuple(blobs.items()))


def seal(metadata, blobs):
    """Rebind declared hashes so negative tests reach the semantic comparison."""
    metadata["byte_sha256"] = {name: sha(raw) for name, raw in blobs.items()}
    metadata["semantic_request"]["original_inputs"] = {
        name: {"sha256": sha(blobs[name]), "size": len(blobs[name])} for name in INPUT_LIMITS
    }
    metadata["request_sha256"] = sha(canonical_json(metadata["semantic_request"]))
    metadata["receipt"]["request_sha256"] = metadata["request_sha256"]
    metadata["receipt"]["review_evidence"] = copy.deepcopy(metadata["review_evidence"])
    metadata["verification"]["review_observation_sha256"] = sha(blobs["merged_review"])
    metadata["verification"]["assembled_profile_sha256"] = sha(blobs["assembled_profile"])
    return retained(metadata, blobs)


@pytest.fixture(scope="module")
def declared_pair():
    arguments = declared_arguments()
    scope = arguments["scope"]
    native_scope = tuple(
        scope[key] for key in ("tenant_id", "application_project_id", "environment_id")
    )
    profile = strict_json(arguments["payload_bytes"])
    candidate = strict_json(arguments["intent_bytes"])
    inputs = review_inputs("github")
    policy = strict_json(inputs["raw_policy"])
    repository = strict_json(inputs["raw_repository_binding"])
    repository["environment_id"] = policy["environment_id"] = scope["environment_id"]
    review_scope = {
        "kind": "project",
        **{key: scope[key] for key in ("tenant_id", "application_project_id")},
    }
    policy["review_scope"] = review_scope
    inputs["raw_policy"] = canonical_json(policy)
    inputs["raw_repository_binding"] = canonical_json(repository)
    inputs["raw_expected_review_scope"] = canonical_json(review_scope)
    profile["spec"]["configuration_repositories"] = [repository]
    profile["spec"]["services"].append(strict_json(inputs["raw_service_binding"]))
    declarations = sorted(
        [
            declaration(*make(native_scope))
            for make in (revision, repository_revision, artifact_revision)
        ],
        key=lambda row: (row["binding"]["resource_kind"], row["binding"]["resource_id"]),
    )
    profile["spec"]["native_resource_reviews"] = declarations
    candidate["selection"]["native_resource_revisions"] = [row["binding"] for row in declarations]
    candidate["selection"]["service_bindings"].append(strict_json(inputs["raw_service_binding"]))
    candidate.update(repository_binding_id=repository["binding_id"], base_commit_sha=BASE)
    # The complete manifest comes from the same coherent declaration fixture as
    # the draft's integration/role/service context, without claiming verification.
    from tests.unit.test_configuration_change_intent import declared_documents

    manifest = declared_documents()[2]
    raw_manifest = canonical_json(manifest)
    candidate["release_manifest_digest"] = sha(raw_manifest)
    arguments.update(intent_bytes=canonical_json(candidate), payload_bytes=canonical_json(profile))
    draft = storage._result(
        metadata_for(arguments),
        arguments["intent_bytes"],
        arguments["payload_bytes"],
        arguments["schema"],
    )
    config_digest = sha(draft.payload_bytes)
    policy_digest = sha(b"declared-resolved-review-policy")
    intent = {
        "format_version": 1,
        "source": "direct_git",
        "provider": "github",
        "repository_binding_id": repository["binding_id"],
        "service_binding_id": repository["service_binding_id"],
        "repository_id": repository["repository_id"],
        "environment_id": scope["environment_id"],
        "target_branch": repository["target_branch"],
        "review_scope": review_scope,
        "deployment_id": scope["deployment_id"],
        "application_directory": "environment/production",
        "review_request_id": "3",
        "target_base_commit_sha": BASE,
        "review_base_commit_sha": BASE,
        "review_head_commit_sha": HEAD,
        "release_manifest_digest": sha(raw_manifest),
        "configuration_digest": config_digest,
        "review_policy_digest": policy_digest,
    }
    review_digest = sha(canonical_json(intent))
    verification = {
        "schema_sha256": sha(b"declared-schema-snapshot"),
        "payload_schema_sha256": sha(b"declared-payload-schema-snapshot"),
        "configuration_verifier_sha256": sha(b"declared-verifier"),
        "configuration_trust_sha256": sha(b"declared-trust"),
        "release_manifest_sha256": sha(raw_manifest),
        "review_started_at": "2026-12-10T00:00:00+00:00",
        "review_completed_at": "2026-12-10T00:00:01+00:00",
        "review_head_commit_sha": HEAD,
        "merge_commit_sha": MERGE,
        "provider_profile": PROFILE,
    }
    source = {name: verification[name] for name in ("schema_sha256", "payload_schema_sha256")}
    source.update(configuration_digest=config_digest, release_manifest_digest=sha(raw_manifest))
    snapshot = {
        "anchor": {
            "request_id": "3",
            "repository_id": repository["repository_id"],
            "target_branch": "main",
            "review_head_commit_sha": HEAD,
            "merge_commit_sha": MERGE,
        },
        "target_base_commit_sha": BASE,
        "review_base_commit_sha": BASE,
        "head_commit": {"sha": HEAD},
        "merge_commit": {"sha": MERGE, "parents": [BASE, HEAD]},
        "ancestry": {"prior_commit_sha": BASE, "merge_commit_sha": MERGE, "status": "ahead"},
        "head_source": source,
        "merge_source": source,
    }
    provenance = {
        "format_version": 1,
        "provider_profile": PROFILE,
        "schema_sha256": verification["schema_sha256"],
        "release_manifest_digest": sha(raw_manifest),
        "candidate_digest": review_digest,
        "review_policy_digest": policy_digest,
        "started_at": verification["review_started_at"],
        "completed_at": verification["review_completed_at"],
        "snapshots": [snapshot, copy.deepcopy(snapshot)],
    }
    # Opaque retained signature/key/catalog fields are bounded fixture declarations;
    # this pure test deliberately performs no signer, provider, or DB admission.
    blobs = {name: b"declared-opaque-original" for name in BLOB_LIMITS}
    blobs.update({name: raw for name, raw in inputs.items() if name in BLOB_LIMITS})
    blobs.update(
        raw_revision=canonical_json(
            {
                "repository_binding_id": repository["binding_id"],
                "environment_id": scope["environment_id"],
                "commit_sha": MERGE,
                "configuration_digest": config_digest,
                "generation": 1,
                "review_evidence_id": "review-one",
            }
        ),
        raw_payload=draft.payload_bytes,
        raw_manifest=raw_manifest,
        review_intent=canonical_json(intent),
        merged_review=canonical_json(provenance),
        assembled_profile=canonical_json(
            {
                **profile,
                "spec": {
                    **profile["spec"],
                    "configuration_digest": config_digest,
                    "release_manifest_digest": sha(raw_manifest),
                },
            }
        ),
    )
    identities = {
        **scope,
        "review_evidence_id": "review-one",
        "evidence_artifact_id": "artifact-one",
        "operation_id": "retain-one",
        "principal_id": "historical-review-manager",
    }
    evidence = {
        "review_evidence_id": identities["review_evidence_id"],
        "evidence_artifact_id": identities["evidence_artifact_id"],
        "repository_binding_id": repository["binding_id"],
        "environment_id": scope["environment_id"],
        "commit_sha": MERGE,
        "configuration_digest": config_digest,
        "candidate_digest": review_digest,
        "review_policy_digest": policy_digest,
        "verified_at": verification["review_completed_at"],
        "source": "direct_git",
        "review_status": "approved",
        "review_scope": review_scope,
    }
    metadata = {
        **identities,
        "version": 1,
        "semantic_request": {
            **identities,
            "action": "retain_project_configuration_evidence",
            "version": 1,
            "repository_binding_id": repository["binding_id"],
            "configuration_signer_identity": "fixture-signer",
            "public_trust": {},
            "review_request_id": "3",
            "application_directory": "environment/production",
            "prior_desired_commit_sha": BASE,
        },
        "verification": verification,
        "review_evidence": evidence,
        "native_declarations": declarations,
        "receipt": {
            **identities,
            "migration_role": "migration",
            "recorded_at": "2026-12-10T00:00:02+00:00",
        },
    }
    result = seal(metadata, blobs)
    return draft, result, arguments["schema"]


@pytest.fixture
def pair(declared_pair):
    draft, original, schema = declared_pair
    return (
        draft,
        copy.deepcopy(strict_json(original.metadata_bytes, max_bytes=RETAINED_LIMIT)),
        dict(original.original_bytes),
        schema,
    )


def compare(pair):
    draft, metadata, blobs, schema = pair
    return owner._compare_configuration_change_review(
        draft, retained(metadata, blobs), schema=schema
    )


def rejected(pair):
    with pytest.raises(
        owner.ConfigurationChangeReviewBindingError, match="^configuration_change_review_binding$"
    ):
        compare(pair)


def test_complete_correspondence_has_distinct_candidate_digests_and_no_approval(pair):
    result = compare(pair)
    document = result.document
    assert document == {
        "version": 1,
        "kind": "historical_content_correspondence",
        "scope": pair[0].metadata.document["scope"],
        "change_id": pair[0].metadata.document["change_id"],
        "revision": 1,
        "draft_metadata_sha256": pair[0].metadata.metadata_sha256,
        "draft_candidate_digest": sha(pair[0].intent_bytes),
        "configuration_digest": sha(pair[0].payload_bytes),
        "repository_binding_id": "private-config",
        "base_commit_sha": BASE,
        "release_manifest_digest": sha(pair[2]["raw_manifest"]),
        "evidence_artifact_id": "artifact-one",
        "review_evidence_id": "review-one",
        "review_metadata_sha256": sha(canonical_json(pair[1])),
        "review_candidate_digest": sha(pair[2]["review_intent"]),
        "review_policy_digest": pair[1]["review_evidence"]["review_policy_digest"],
        "review_request_id": "3",
        "review_head_commit_sha": HEAD,
        "merge_commit_sha": MERGE,
        "draft_identity_reviewed": False,
    }
    assert document["draft_candidate_digest"] != document["review_candidate_digest"]
    assert result.qualified_for_runtime is False
    assert len(result.metadata_bytes) <= METADATA_BYTES
    assert pair[0].metadata.document["status"] == "draft"
    assert pair[0].metadata.document["review_request_ref"] is None
    assert len(pair[1]["native_declarations"]) == 3


def test_identical_payload_distinct_draft_identities_and_historical_revision(pair):
    first = compare(pair)
    draft = pair[0]
    metadata = draft.metadata.document
    metadata.update(
        change_id="other-change",
        revision=4,
        prior_revision=3,
        operation=REVISE,
        desired_generation=7,
        head_revision=9,
    )
    raw = canonical_json(metadata)
    other = storage._result(
        storage._DraftMetadata(raw, sha(raw)), draft.intent_bytes, draft.payload_bytes, pair[3]
    )
    second = compare((other, *pair[1:]))
    assert second.document["change_id"] == "other-change" and second.document["revision"] == 4
    assert second.document["configuration_digest"] == first.document["configuration_digest"]
    assert (
        first.document["draft_identity_reviewed"]
        is second.document["draft_identity_reviewed"]
        is False
    )


def test_result_is_frozen_redacted_detached_and_nonserializable(pair):
    result = compare(pair)
    document = result.document
    document["scope"]["tenant_id"] = "changed"
    assert result.document["scope"]["tenant_id"] != "changed"
    assert repr(result) == "<ConfigurationChangeReviewObservation redacted>"
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.metadata_bytes = b"changed"
    for operation in (
        pickle.dumps,
        json.dumps,
        lambda value: value.__reduce__(),
        lambda value: value.__getstate__(),
    ):
        with pytest.raises(TypeError):
            operation(result)


@pytest.mark.parametrize("field", ["record_bytes", "intent_bytes", "payload_bytes"])
@pytest.mark.parametrize("fault", ["empty", "noncanonical", "oversized", "changed", "wrong_type"])
def test_draft_bytes_are_bounded_canonical_and_corresponding(pair, field, fault):
    draft = pair[0]
    raw = getattr(draft, field)
    limit = storage.RECORD_BYTES if field == "record_bytes" else MAX_BYTES
    value = {
        "empty": b"",
        "noncanonical": raw + b" ",
        "oversized": b" " * (limit + 1),
        "changed": b"{}",
        "wrong_type": bytearray(raw),
    }[fault]
    rejected((dataclasses.replace(draft, **{field: value}), *pair[1:]))


@pytest.mark.parametrize("name", list(BLOB_LIMITS))
@pytest.mark.parametrize("fault", ["digest", "empty", "oversized", "wrong_type"])
def test_all_retained_originals_are_bound_before_comparison(pair, name, fault):
    blobs = pair[2]
    blobs[name] = {
        "digest": blobs[name] + b"x",
        "empty": b"",
        "oversized": b" " * (BLOB_LIMITS[name] + 1),
        "wrong_type": bytearray(blobs[name]),
    }[fault]
    rejected(pair)


@pytest.mark.parametrize(
    "path",
    [
        ("scope", "tenant_id"),
        ("scope", "application_project_id"),
        ("scope", "deployment_id"),
        ("scope", "environment_id"),
        ("review_evidence", "review_evidence_id"),
        ("review_evidence", "evidence_artifact_id"),
        ("review_evidence", "repository_binding_id"),
        ("review_evidence", "environment_id"),
        ("review_evidence", "commit_sha"),
        ("review_evidence", "configuration_digest"),
        ("review_evidence", "candidate_digest"),
        ("review_evidence", "review_policy_digest"),
        ("verification", "release_manifest_sha256"),
        ("verification", "review_head_commit_sha"),
        ("verification", "merge_commit_sha"),
        ("verification", "schema_sha256"),
        ("semantic_request", "prior_desired_commit_sha"),
        ("semantic_request", "review_request_id"),
        ("semantic_request", "application_directory"),
    ],
)
def test_each_decisive_metadata_pin_is_independent(pair, path):
    _, metadata, blobs, _ = pair
    section, field = path
    if section == "scope":
        metadata[field] += "-foreign"
        metadata["semantic_request"][field] = metadata[field]
        metadata["receipt"][field] = metadata[field]
    else:
        old = metadata[section][field]
        metadata[section][field] = (
            "f" * len(old) if field.endswith(("sha", "sha256", "digest")) else old + "-different"
        )
    seal(metadata, blobs)
    rejected(pair)


@pytest.mark.parametrize(
    "field",
    [
        "repository_binding_id",
        "environment_id",
        "commit_sha",
        "configuration_digest",
        "review_evidence_id",
        "generation",
    ],
)
def test_signed_revision_pins_and_scalar_types_are_revalidated(pair, field):
    document = strict_json(pair[2]["raw_revision"])
    document[field] = (
        True
        if field == "generation"
        else ("f" * len(document[field]) if field.endswith(("sha", "digest")) else "other")
    )
    pair[2]["raw_revision"] = canonical_json(document)
    seal(pair[1], pair[2])
    rejected(pair)


@pytest.mark.parametrize(
    "field",
    [
        "format_version",
        "source",
        "provider",
        "repository_binding_id",
        "service_binding_id",
        "repository_id",
        "environment_id",
        "target_branch",
        "review_scope",
        "deployment_id",
        "application_directory",
        "review_request_id",
        "target_base_commit_sha",
        "review_base_commit_sha",
        "review_head_commit_sha",
        "release_manifest_digest",
        "configuration_digest",
        "review_policy_digest",
        "extra",
    ],
)
def test_normalized_review_intent_is_closed_and_pin_exact(pair, field):
    intent = strict_json(pair[2]["review_intent"])
    intent[field] = (
        True
        if field == "format_version"
        else ("f" * 40 if field.endswith("commit_sha") else "changed")
    )
    pair[2]["review_intent"] = canonical_json(intent)
    pair[1]["review_evidence"]["candidate_digest"] = sha(pair[2]["review_intent"])
    seal(pair[1], pair[2])
    rejected(pair)


@pytest.mark.parametrize(
    "fault",
    [
        "extra",
        "missing",
        "boolean_version",
        "noncanonical",
        "oversized",
        "duplicate_original",
        "missing_original",
        "wrong_object",
    ],
)
def test_retained_closed_types_shape_and_limits(pair, fault):
    draft, metadata, blobs, schema = pair
    if fault == "extra":
        metadata["approved"] = True
    if fault == "missing":
        del metadata["receipt"]
    if fault == "boolean_version":
        metadata["version"] = True
    original = retained(metadata, blobs)
    if fault == "noncanonical":
        original = dataclasses.replace(original, metadata_bytes=original.metadata_bytes + b" ")
    if fault == "oversized":
        original = dataclasses.replace(original, metadata_bytes=b" " * (RETAINED_LIMIT + 1))
    if fault == "duplicate_original":
        original = dataclasses.replace(
            original, original_bytes=(*original.original_bytes[:-1], original.original_bytes[0])
        )
    if fault == "missing_original":
        original = dataclasses.replace(original, original_bytes=original.original_bytes[:-1])
    if fault == "wrong_object":
        original = SimpleNamespace(
            metadata_bytes=original.metadata_bytes, original_bytes=original.original_bytes
        )
    with pytest.raises(owner.ConfigurationChangeReviewBindingError):
        owner._compare_configuration_change_review(draft, original, schema=schema)


@pytest.mark.parametrize(
    "fault",
    [
        "rejected",
        "unverified",
        "publication",
        "foreign_scope",
        "declaration_order",
        "declaration_missing",
        "declaration_extra",
        "declaration_content",
    ],
)
def test_approval_status_scope_and_full_ordered_declarations(pair, fault):
    metadata = pair[1]
    if fault in {"rejected", "unverified"}:
        metadata["review_evidence"]["review_status"] = fault
    if fault == "publication":
        metadata["review_evidence"]["source"] = "application_publication"
    if fault == "foreign_scope":
        metadata["review_evidence"]["review_scope"]["application_project_id"] = "foreign"
    if fault == "declaration_order":
        metadata["native_declarations"].reverse()
    if fault == "declaration_missing":
        metadata["native_declarations"].pop()
    if fault == "declaration_extra":
        metadata["native_declarations"].append(copy.deepcopy(metadata["native_declarations"][0]))
    if fault == "declaration_content":
        metadata["native_declarations"][0]["binding"]["revision"] = 2
    seal(metadata, pair[2])
    rejected(pair)


@pytest.mark.parametrize(
    "name",
    [
        "raw_manifest",
        "raw_payload",
        "review_intent",
        "raw_revision",
        "merged_review",
        "assembled_profile",
    ],
)
def test_canonical_json_is_required_even_with_consistent_raw_hashes(pair, name):
    pair[2][name] += b" "
    seal(pair[1], pair[2])
    rejected(pair)


@pytest.mark.parametrize(
    "fault",
    ["manifest", "payload", "head", "merge", "base", "policy", "candidate", "snapshot_order"],
)
def test_hash_consistent_substitutions_do_not_establish_correspondence(pair, fault):
    metadata, blobs = pair[1:3]
    if fault in {"manifest", "payload"}:
        name = "raw_manifest" if fault == "manifest" else "raw_payload"
        value = strict_json(blobs[name])
        if fault == "manifest":
            value["release_id"] += "-changed"
        else:
            value["metadata"]["name"] += "-changed"
        blobs[name] = canonical_json(value)
    else:
        value = strict_json(blobs["merged_review"])
        if fault in {"head", "merge"}:
            value["snapshots"][0]["anchor"][
                "review_head_commit_sha" if fault == "head" else "merge_commit_sha"
            ] = "f" * 40
        if fault == "base":
            value["snapshots"][0]["target_base_commit_sha"] = "f" * 40
        if fault in {"policy", "candidate"}:
            value["review_policy_digest" if fault == "policy" else "candidate_digest"] = "f" * 64
        if fault == "snapshot_order":
            value["snapshots"].pop()
        blobs["merged_review"] = canonical_json(value)
    seal(metadata, blobs)
    rejected(pair)


def test_no_io_or_authentication_occurs_during_comparison(pair, monkeypatch):
    import builtins

    def forbidden(*args, **kwargs):
        raise AssertionError("pure comparison attempted IO")

    monkeypatch.setattr(builtins, "open", forbidden)
    from pathlib import Path

    monkeypatch.setattr(Path, "open", forbidden)
    assert compare(pair).qualified_for_runtime is False


def test_internally_consistent_review_from_another_base_is_outside_strict_subset(pair):
    metadata, blobs = pair[1:3]
    foreign = "d" * 40
    intent = strict_json(blobs["review_intent"])
    intent.update(target_base_commit_sha=foreign, review_base_commit_sha=foreign)
    blobs["review_intent"] = canonical_json(intent)
    metadata["semantic_request"]["prior_desired_commit_sha"] = foreign
    metadata["review_evidence"]["candidate_digest"] = sha(blobs["review_intent"])
    provenance = strict_json(blobs["merged_review"])
    provenance["candidate_digest"] = sha(blobs["review_intent"])
    for snapshot in provenance["snapshots"]:
        snapshot.update(target_base_commit_sha=foreign, review_base_commit_sha=foreign)
        snapshot["merge_commit"]["parents"][0] = foreign
        snapshot["ancestry"]["prior_commit_sha"] = foreign
    blobs["merged_review"] = canonical_json(provenance)
    seal(metadata, blobs)
    rejected(pair)


def test_hash_consistent_draft_selection_cannot_substitute_native_revision(pair):
    draft = pair[0]
    intent = strict_json(draft.intent_bytes)
    intent["selection"]["native_resource_revisions"][0]["revision"] += 1
    raw = canonical_json(intent)
    metadata = draft.metadata.document
    metadata["candidate_digest"] = sha(raw)
    encoded = canonical_json(metadata)
    substituted = storage._result(
        storage._DraftMetadata(encoded, sha(encoded)), raw, draft.payload_bytes, pair[3]
    )
    rejected((substituted, *pair[1:]))


def test_all_input_bytes_remain_unchanged(pair):
    draft, metadata, blobs, schema = pair
    before = (
        canonical_json(metadata),
        tuple(blobs.items()),
        draft.record_bytes,
        draft.metadata.metadata_bytes,
    )
    compare(pair)
    assert before == (
        canonical_json(metadata),
        tuple(blobs.items()),
        draft.record_bytes,
        draft.metadata.metadata_bytes,
    )


@pytest.mark.parametrize("head,merge", [(BASE, MERGE), (HEAD, BASE), (HEAD, HEAD)])
def test_coherently_aliased_base_head_or_merge_identity_is_rejected(pair, head, merge):
    metadata, blobs = pair[1:3]
    intent = strict_json(blobs["review_intent"])
    intent["review_head_commit_sha"] = head
    blobs["review_intent"] = canonical_json(intent)
    candidate_digest = sha(blobs["review_intent"])
    revision_document = strict_json(blobs["raw_revision"])
    revision_document["commit_sha"] = merge
    blobs["raw_revision"] = canonical_json(revision_document)
    metadata["review_evidence"].update(commit_sha=merge, candidate_digest=candidate_digest)
    metadata["verification"].update(review_head_commit_sha=head, merge_commit_sha=merge)
    provenance = strict_json(blobs["merged_review"])
    provenance["candidate_digest"] = candidate_digest
    for snapshot in provenance["snapshots"]:
        snapshot["anchor"].update(review_head_commit_sha=head, merge_commit_sha=merge)
        snapshot["head_commit"]["sha"] = head
        snapshot["merge_commit"].update(sha=merge, parents=[BASE, head])
        snapshot["ancestry"]["merge_commit_sha"] = merge
    blobs["merged_review"] = canonical_json(provenance)
    seal(metadata, blobs)
    rejected(pair)


def test_irrelevant_repository_metadata_and_extra_allowed_paths_do_not_restrict_match(pair):
    repository = strict_json(pair[2]["raw_repository_binding"])
    repository["allowed_config_paths"].append("additional/permitted-path")
    repository["review_policy_id"] = "another-historical-policy-label"
    repository["max_operation_seconds"] += 1
    pair[2]["raw_repository_binding"] = canonical_json(repository)
    seal(pair[1], pair[2])
    assert compare(pair).document["repository_binding_id"] == repository["binding_id"]


def replace_payload(pair, profile):
    """Keep all content hashes coherent while varying only selected repository context."""
    draft, metadata, blobs, schema = pair
    payload = canonical_json(profile)
    configuration_digest = sha(payload)
    draft_document = draft.metadata.document
    draft_document["configuration_digest"] = configuration_digest
    encoded = canonical_json(draft_document)
    draft = storage._result(
        storage._DraftMetadata(encoded, sha(encoded)), draft.intent_bytes, payload, schema
    )
    blobs["raw_payload"] = payload
    metadata["review_evidence"]["configuration_digest"] = configuration_digest
    revision_document = strict_json(blobs["raw_revision"])
    revision_document["configuration_digest"] = configuration_digest
    blobs["raw_revision"] = canonical_json(revision_document)
    intent = strict_json(blobs["review_intent"])
    intent["configuration_digest"] = configuration_digest
    blobs["review_intent"] = canonical_json(intent)
    candidate_digest = sha(blobs["review_intent"])
    metadata["review_evidence"]["candidate_digest"] = candidate_digest
    provenance = strict_json(blobs["merged_review"])
    provenance["candidate_digest"] = candidate_digest
    for snapshot in provenance["snapshots"]:
        for name in ("head_source", "merge_source"):
            snapshot[name]["configuration_digest"] = configuration_digest
    blobs["merged_review"] = canonical_json(provenance)
    blobs["assembled_profile"] = canonical_json(
        {
            **profile,
            "spec": {
                **profile["spec"],
                "configuration_digest": configuration_digest,
                "release_manifest_digest": sha(blobs["raw_manifest"]),
            },
        }
    )
    seal(metadata, blobs)
    return draft, metadata, blobs, schema


@pytest.mark.parametrize(
    "field,value",
    [
        ("binding_id", "foreign-binding"),
        ("environment_id", "foreign-environment"),
        ("provider", "gitlab"),
        ("service_binding_id", "foreign-service"),
        ("repository_id", "99"),
        ("target_branch", "other-branch"),
        ("allowed_config_paths", ["other/path"]),
    ],
)
def test_selected_payload_repository_context_cannot_be_substituted(pair, field, value):
    profile = strict_json(pair[0].payload_bytes)
    profile["spec"]["configuration_repositories"][0][field] = value
    rejected(replace_payload(pair, profile))


def test_reviewed_path_must_also_be_allowed_by_retained_repository(pair):
    repository = strict_json(pair[2]["raw_repository_binding"])
    repository["allowed_config_paths"] = ["other/path"]
    pair[2]["raw_repository_binding"] = canonical_json(repository)
    seal(pair[1], pair[2])
    rejected(pair)
