"""Signed MCP declarations and real reservation/import/retention workflows.

No verifier, desired head, evidence row or connection result is manufactured.
Controlled peers and signers are fixtures, not provider/runtime qualification.
"""

from __future__ import annotations

import copy
import pickle
import threading
import uuid
from dataclasses import replace
from types import SimpleNamespace

import psycopg
from tests.fixtures.configuration_change_drafts import unchanged
from tests.fixtures.configuration_change_reviews import assert_only_tables
from tests.fixtures.configuration_import import original_inputs
from tests.integration.backend import test_credential_connections as credentials
from tests.integration.backend import test_native_review_compilation as historical
from tests.integration.test_current_native_review import import_desired
from tests.unit.test_configuration_references import mcp_documents

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control.configuration_inputs import digest
from ai_support.deployment_control.coordination import _STABLE
from ai_support.native_profiles.review_evidence import (
    read_project_configuration_evidence,
    retain_project_configuration_evidence,
)


def reserve(protocol, original, *, anonymous=False):
    """The actual HTTP command creates immutable reservation and identity pins."""
    registry = strict_json(original.raw_registry)
    server = registry["mcp_servers"][0]
    mode = "none" if anonymous else "service_api_key"
    auth = next(row for row in registry["authentication_profiles"] if row["auth_profile"] == mode)
    value = credentials.configuration(
        protocol,
        environment_id=original.expected_environment_id,
        target={"kind": "mcp", "definition_id": server["server_id"]},
        integration_profile_id="connection-review-profile",
        identity_id=None if anonymous else protocol.identity["identity_id"],
        authentication_profile_id=auth["profile_id"],
        auth_profile=mode,
        destination_binding_id=auth["allowed_destination_binding_ids"][0],
    )
    response = credentials.create(protocol, value)
    assert response.status_code == 201
    record = response.json()
    assert record["state"] == "reserved" and record["authorization_generation"] == 1
    row = protocol.database.observe(
        "SELECT request_bytes,request_sha256,identity_id,identity_generation,identity_intent_digest "
        "FROM aep.credential_connections WHERE tenant_id=%s AND application_project_id=%s AND connection_id=%s",
        (protocol.tenant, protocol.project, record["connection_id"]),
    )[0]
    assert bytes(row[0]) == canonical_json(value) and bytes(row[1]).hex() == digest(bytes(row[0]))
    pins = (
        None
        if anonymous
        else {key: protocol.identity[key] for key in ("identity_id", "generation", "intent_digest")}
    )
    assert row[2:] == ((None, None, None) if anonymous else tuple(pins.values()))
    template = mcp_documents(auth_mode=mode)[0]["spec"]["integration_profiles"][0]
    tool = registry["tools"][0]
    template.update(
        profile_id=record["integration_profile_id"],
        connection_id=record["connection_id"],
        binding_id=record["destination_binding_id"],
        authentication_profile_id=record["authentication_profile_id"],
        identity_binding=pins,
        mcp_server_id=server["server_id"],
        transport=server["transport"],
        protocol_revision=server["protocol_revision"],
        tool_definition_ids=[tool["tool_id"]],
        allowed_read_tools=[tool["name"]],
        writer_route_id=None,
    )
    return SimpleNamespace(record=record, request=value, profile=template)


def request_arguments(protocol, reservation):
    domain, request, _ = historical.invocation(protocol, pool=protocol.review_pool)
    return {
        "domain": domain,
        "request": request,
        "tenant_id": protocol.tenant,
        "application_project_id": protocol.project,
        "connection_id": reservation.record["connection_id"],
    }


def select_import(s, original, review):
    """Prepare freshly signed import inputs; only import_configuration advances SQL."""
    stable = {key: s.peer.intent[key] for key in _STABLE}
    previous = strict_json(s.peer.original.assembly_inputs["raw_revision"])
    s.peer.original = original_inputs(s.trial, original=original, review_inputs=review)
    s.peer.expected_prior_generation = previous["generation"]
    s.peer.operation_id = "desired-import-" + uuid.uuid4().hex
    profile = strict_json(original.raw_payload)
    profile["spec"]["configuration_digest"] = digest(original.raw_payload)
    profile["spec"]["release_manifest_digest"] = digest(original.raw_manifest)
    s.peer.intent = {
        **s.peer.intent,
        "operation_id": s.peer.operation_id,
        "attempt_id": "attempt-" + uuid.uuid4().hex,
        "configuration_manifest_sha256": digest(original.raw_revision),
        "configuration_sha256": digest(original.raw_payload),
        "profile_sha256": digest(canonical_json(profile)),
    }

    assert all(s.peer.intent[key] == value for key, value in stable.items())


async def stage_review(s):
    """One signed successor, two genuine scope-specific review observations.

    Every original owner must already be open. Provider source advances once;
    original installation inputs, inventory ref and policies remain retained.
    """
    journal = s.trial.journal
    before = unchanged(s.trial, s.root)
    installed, installed_review = journal.original, journal.review_inputs
    inventory = journal.git.head()
    policy_before = copy.deepcopy(journal.review.arguments)
    previous = strict_json(installed.raw_revision)
    payload = strict_json(installed.raw_payload)
    assert payload["spec"]["integration_profiles"] == []
    payload["spec"]["integration_profiles"] = [copy.deepcopy(s.reservation.profile)]
    review_id = "connection-review-" + uuid.uuid4().hex
    staged, deployment_review = journal.review.staged_source(
        journal.git,
        raw_payload=canonical_json(payload),
        generation=previous["generation"] + 1,
        prior_commit_sha=previous["commit_sha"],
        review_id=review_id,
        request_id="106",
    )
    scope = {
        "kind": "project",
        "tenant_id": s.protocol.tenant,
        "application_project_id": s.protocol.project,
    }
    policy = strict_json(deployment_review.raw_policy)
    policy["review_scope"] = scope
    project_review = replace(
        deployment_review,
        raw_policy=canonical_json(policy),
        raw_expected_review_scope=canonical_json(scope),
    )
    assert deployment_review.raw_policy != project_review.raw_policy
    assert journal.original is installed and journal.review_inputs is installed_review
    assert journal.git.head() == inventory and journal.review.arguments == policy_before
    assert unchanged(s.trial, s.root) == before
    project_inputs = original_inputs(s.trial, original=staged, review_inputs=project_review)
    binding = s.trial.database.bindings["application"]
    assert binding == s.trial.binding == s.arguments["domain"].pool.binding
    evidence_id = review_id + "-project-artifact"
    request = {
        key: s.arguments[key]
        for key in ("domain", "request", "tenant_id", "application_project_id")
    }
    request.update(environment_id=staged.expected_environment_id, evidence_artifact_id=evidence_id)
    calls = len(journal.review.calls)
    with psycopg.connect(
        s.trial.database.migration_urls["application_db"], autocommit=True
    ) as connection:
        assert connection.execute("SELECT current_database(),current_user").fetchone() == (
            binding["database_name"],
            binding["migration_role"],
        )
        receipt = await retain_project_configuration_evidence(
            connection,
            binding,
            **request,
            operation_id=review_id + "-retain",
            review_evidence_id=review_id,
            assembly_inputs=project_inputs.assembly_inputs,
            review_inputs=project_inputs.review_inputs,
            cancel_event=threading.Event(),
        )
        retained = read_project_configuration_evidence(
            connection,
            binding,
            **request,
            deployment_id=staged.expected_deployment_id,
            cancel_event=threading.Event(),
        )
    assert receipt == retained.receipt
    assert len(journal.review.calls) > calls and not journal.review.errors
    assert all(row["authenticated"] for row in journal.review.calls[calls:])
    blobs = dict(retained.original_bytes)
    for field in ("raw_revision", "raw_payload", "raw_manifest"):
        assert blobs[field] == getattr(staged, field)
    assert_only_tables(before, unchanged(s.trial, s.root), {"project_configuration_evidence"})
    select_import(s, staged, deployment_review)
    s.staged, s.retained = staged, retained
    s.arguments["raw_connection_enrollment"] = canonical_json(
        {
            "expected_generation": 1,
            "expected_authorization_generation": 1,
            "expected_desired_generation": previous["generation"] + 1,
            "configuration_review_evidence_id": review_id,
            "expected_reviewed_configuration_digest": digest(staged.raw_payload),
        }
    )


async def import_review(s, owner, values):
    before = unchanged(s.trial, s.root)
    imported = await import_desired(s.trial, s.peer, owner, values)
    assert imported.record["desired_revision"] == strict_json(s.staged.raw_revision)
    assert_only_tables(
        before,
        unchanged(s.trial, s.root),
        {"configuration_publication_heads", "configuration_publication_imports"},
    )
    s.imported = imported
    return imported


def advance_desired(s):
    """Declare N+1 for the real importer; no project evidence is replaced."""
    previous = strict_json(s.staged.raw_revision)
    payload = strict_json(s.staged.raw_payload)
    payload["spec"]["retention"]["case_days"] += 1
    staged, reviewed = s.trial.journal.review.staged_source(
        s.trial.journal.git,
        raw_payload=canonical_json(payload),
        generation=previous["generation"] + 1,
        prior_commit_sha=previous["commit_sha"],
        review_id="connection-successor-" + uuid.uuid4().hex,
        request_id="107",
    )
    select_import(s, staged, reviewed)
    return staged


def assert_observation(s, result):
    record, original = s.reservation.record, s.staged
    revision = strict_json(original.raw_revision)
    expected = {
        "version": 1,
        "kind": "current_mcp_connection_review_correspondence",
        "scope": {
            "tenant_id": s.protocol.tenant,
            "application_project_id": s.protocol.project,
            "deployment_id": original.expected_deployment_id,
            "environment_id": original.expected_environment_id,
        },
        "connection_id": record["connection_id"],
        "generation": 1,
        "authorization_generation": 1,
        "desired_generation": revision["generation"],
        "head_revision": revision["generation"],
        "import_receipt_sha256": s.imported.digest,
        "configuration_digest": digest(original.raw_payload),
        "repository_binding_id": revision["repository_binding_id"],
        "commit_sha": revision["commit_sha"],
        "release_manifest_digest": digest(original.raw_manifest),
        "review_evidence_id": revision["review_evidence_id"],
        "evidence_artifact_id": s.retained.receipt["evidence_artifact_id"],
        "review_metadata_sha256": digest(s.retained.metadata_bytes),
        "integration_profile_id": record["integration_profile_id"],
        "mcp_server_id": record["target"]["definition_id"],
        "authentication_profile_id": record["authentication_profile_id"],
        "destination_binding_id": record["destination_binding_id"],
        "identity_binding": s.reservation.profile["identity_binding"],
        "qualified_for_runtime": False,
    }
    assert result.document == expected and result.metadata_bytes == canonical_json(expected)
    assert len(result.metadata_bytes) <= 16384 and result.qualified_for_runtime is False
    assert "redacted" in repr(result).lower()
    document = result.document
    document["scope"]["tenant_id"] = "changed"
    assert result.document == expected
    try:
        pickle.dumps(result)
    except TypeError:
        pass
    else:
        raise AssertionError("Private connection review was serializable")
    for value in (
        s.protocol.identity["provider_subject"],
        s.protocol.identity["approval_evidence_ref"],
        "https://mcp.example.invalid",
    ):
        assert value.encode() not in result.metadata_bytes
