"""Declared exact-byte review inputs and independent observations, never approvals."""

from __future__ import annotations

import copy
import pickle
import threading
import uuid

import psycopg
from tests.fixtures.configuration_change_drafts import unchanged
from tests.fixtures.configuration_import import original_inputs

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control.configuration_inputs import digest
from ai_support.native_profiles.review_evidence import (
    read_project_configuration_evidence,
    retain_project_configuration_evidence,
)


def observation_arguments(arguments, draft, evidence_artifact_id):
    record = strict_json(draft.record_bytes, max_bytes=2 * 1024**2)
    return {
        key: arguments[key] for key in ("domain", "request", "tenant_id", "application_project_id")
    } | {
        "change_id": record["change_id"],
        "revision": record["revision"],
        "evidence_artifact_id": evidence_artifact_id,
    }


def assert_only_tables(before, after, allowed=()):
    """Compare every application row and retained original lineage in memory."""
    left, right = before["all_application_rows"], after["all_application_rows"]
    assert set(left) == set(right)
    assert all(left[name] == right[name] for name in left if name not in allowed)
    assert {key: value for key, value in before.items() if key != "all_application_rows"} == {
        key: value for key, value in after.items() if key != "all_application_rows"
    }


async def retain_review(trial, root, arguments, draft, *, target_at_prior=True):
    """Product-retain independently signed/provider-observed exact stored bytes.

    Call only inside original custody opened before this declared source advance.
    The existing installation originals, policy and inventory ref remain intact.
    """
    record = strict_json(draft.record_bytes, max_bytes=2 * 1024**2)
    candidate = strict_json(draft.intent_bytes)
    journal = trial.journal
    original, review = journal.original, journal.review_inputs
    inventory = journal.git.head()
    old_policy = copy.deepcopy(journal.review.arguments)
    before = unchanged(trial, root)
    identity = "draft-review-" + uuid.uuid4().hex
    scope = {
        "kind": "project",
        "tenant_id": record["tenant_id"],
        "application_project_id": record["application_project_id"],
    }
    staged, reviewed = journal.review.staged_source(
        journal.git,
        raw_payload=draft.payload_bytes,
        generation=strict_json(original.raw_revision)["generation"] + 1,
        prior_commit_sha=candidate["base_commit_sha"],
        review_id=identity,
        request_id="105",
        project_scope=scope,
        target_at_prior=target_at_prior,
    )
    assert staged.raw_payload == draft.payload_bytes
    assert journal.original is original and journal.review_inputs is review
    assert journal.git.head() == inventory and journal.review.arguments == old_policy
    assert unchanged(trial, root) == before
    inputs = original_inputs(trial, original=staged, review_inputs=reviewed)
    binding = trial.database.bindings["application"]
    assert binding == trial.binding == arguments["domain"].pool.binding
    evidence_id = identity + "-artifact"
    request = {
        key: arguments[key] for key in ("domain", "request", "tenant_id", "application_project_id")
    } | {
        "environment_id": original.expected_environment_id,
        "evidence_artifact_id": evidence_id,
    }
    calls = len(journal.review.calls)
    with psycopg.connect(
        trial.database.migration_urls["application_db"], autocommit=True
    ) as connection:
        assert connection.execute("SELECT current_database(),current_user").fetchone() == (
            binding["database_name"],
            binding["migration_role"],
        )
        receipt = await retain_project_configuration_evidence(
            connection,
            binding,
            **request,
            operation_id=identity + "-retain",
            review_evidence_id=identity,
            assembly_inputs=inputs.assembly_inputs,
            review_inputs=inputs.review_inputs,
            cancel_event=threading.Event(),
        )
        retained = read_project_configuration_evidence(
            connection,
            binding,
            **request,
            deployment_id=original.expected_deployment_id,
            cancel_event=threading.Event(),
        )
    assert receipt == retained.receipt
    assert len(journal.review.calls) > calls and not journal.review.errors
    assert all(row["authenticated"] for row in journal.review.calls[calls:])
    blobs = dict(retained.original_bytes)
    assert blobs["raw_payload"] == draft.payload_bytes
    assert blobs["raw_manifest"] == original.raw_manifest
    intent = strict_json(blobs["review_intent"])
    assert intent["review_base_commit_sha"] == candidate["base_commit_sha"]
    assert (intent["target_base_commit_sha"] == candidate["base_commit_sha"]) is target_at_prior
    assert_only_tables(before, unchanged(trial, root), {"project_configuration_evidence"})
    return retained


def desired_successor(trial, peer):
    """Declare a descendant deployment review after the retained project review.

    This changes fixture inputs only. The caller must use the existing product
    import workflow against this same peer, namespace and coordination scope.
    """
    previous = strict_json(peer.original.assembly_inputs["raw_revision"])
    payload = strict_json(peer.original.assembly_inputs["raw_payload"])
    payload["spec"]["retention"]["case_days"] += 1
    journal = trial.journal
    inventory = journal.git.head()
    original, review = journal.original, journal.review_inputs
    previous_routes = {
        key: copy.deepcopy(value)
        for key, value in journal.review.data.items()
        if "/pulls/105" in key or "/git/blobs/" in key or "/git/commits/" in key
    }
    identity = "correspondence-successor-" + uuid.uuid4().hex
    staged, reviewed = journal.review.staged_source(
        journal.git,
        raw_payload=canonical_json(payload),
        generation=previous["generation"] + 1,
        prior_commit_sha=previous["commit_sha"],
        review_id=identity,
        request_id="106",
    )
    assert journal.original is original and journal.review_inputs is review
    assert journal.git.head() == inventory
    assert all(journal.review.data[key] == value for key, value in previous_routes.items())
    peer.original = original_inputs(trial, original=staged, review_inputs=reviewed)
    profile = strict_json(staged.raw_payload)
    profile["spec"]["configuration_digest"] = digest(staged.raw_payload)
    profile["spec"]["release_manifest_digest"] = digest(staged.raw_manifest)
    peer.expected_prior_generation = previous["generation"]
    peer.operation_id = identity + "-import"
    prior_intent = peer.intent
    peer.intent = {
        **prior_intent,
        "operation_id": peer.operation_id,
        "attempt_id": "attempt-" + uuid.uuid4().hex,
        "configuration_manifest_sha256": digest(staged.raw_revision),
        "configuration_sha256": digest(staged.raw_payload),
        "profile_sha256": digest(canonical_json(profile)),
    }
    changed = {
        "operation_id",
        "attempt_id",
        "configuration_manifest_sha256",
        "configuration_sha256",
        "profile_sha256",
    }
    assert all(
        peer.intent[key] == value for key, value in prior_intent.items() if key not in changed
    )
    return peer


def assert_correspondence(result, draft, retained):
    record = strict_json(draft.record_bytes, max_bytes=2 * 1024**2)
    candidate = strict_json(draft.intent_bytes)
    metadata = strict_json(retained.metadata_bytes, max_bytes=8 * 1024**2)
    evidence = retained.review_evidence
    review_intent = strict_json(dict(retained.original_bytes)["review_intent"])
    scope = {
        key: metadata[key]
        for key in ("tenant_id", "application_project_id", "deployment_id", "environment_id")
    }
    expected = {
        "version": 1,
        "kind": "historical_content_correspondence",
        "scope": scope,
        "change_id": record["change_id"],
        "revision": record["revision"],
        "draft_metadata_sha256": draft.metadata.metadata_sha256,
        "draft_candidate_digest": record["candidate_digest"],
        "configuration_digest": record["configuration_digest"],
        "repository_binding_id": candidate["repository_binding_id"],
        "base_commit_sha": candidate["base_commit_sha"],
        "release_manifest_digest": candidate["release_manifest_digest"],
        "evidence_artifact_id": evidence["evidence_artifact_id"],
        "review_evidence_id": evidence["review_evidence_id"],
        "review_metadata_sha256": digest(retained.metadata_bytes),
        "review_candidate_digest": evidence["candidate_digest"],
        "review_policy_digest": evidence["review_policy_digest"],
        "review_request_id": review_intent["review_request_id"],
        "review_head_commit_sha": metadata["verification"]["review_head_commit_sha"],
        "merge_commit_sha": metadata["verification"]["merge_commit_sha"],
        "draft_identity_reviewed": False,
    }
    assert result.document == expected
    assert result.metadata_bytes == canonical_json(expected) and len(result.metadata_bytes) <= 16384
    assert result.qualified_for_runtime is False
    assert expected["draft_candidate_digest"] != expected["review_candidate_digest"]
    assert (
        len(
            {
                expected["base_commit_sha"],
                expected["review_head_commit_sha"],
                expected["merge_commit_sha"],
            }
        )
        == 3
    )
    assert "redacted" in repr(result).lower()
    assert record["change_id"] not in repr(result)
    for raw in (draft.payload_bytes, draft.intent_bytes):
        assert raw not in result.metadata_bytes
    changed = result.document
    changed["scope"]["tenant_id"] = "changed"
    assert result.document == expected
    try:
        pickle.dumps(result)
    except TypeError:
        pass
    else:
        raise AssertionError("Protected correspondence was serializable")
    return expected
