"""Product-created repository/native declarations and original review custody.

Signing, controlled provider advancement and deterministic setup identifiers are
declared fixtures. Observation confers no enrollment or runtime qualification.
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
from tests.fixtures.current_connection_review import import_review as import_review
from tests.fixtures.current_connection_review import select_import
from tests.fixtures.current_native_connection_review import reserve
from tests.integration.backend import test_native_review_compilation as historical
from tests.integration.backend import test_repository_bindings as repositories
from tests.unit.test_configuration_native_resources import selection

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control.configuration_inputs import digest
from ai_support.native_profiles.review_evidence import (
    read_project_configuration_evidence,
    retain_project_configuration_evidence,
)


def protocol_view(protocol, collection):
    """Keep HTTP route selection separate from the shared authenticated session."""
    return SimpleNamespace(
        **{
            **vars(protocol),
            # Instance fields do not include the inherited authenticated helper.
            "headers": protocol.headers,
            "base": (
                f"/v1/tenants/{protocol.tenant}/projects/{protocol.project}/{collection}"
                if collection != "connections"
                else protocol.connection_base
            ),
        }
    )


def reserve_repository(protocol, original, *, provider=False, reverse_ids=False):
    """Use real authenticated create/revise/reserve routes for every declaration."""
    assert not reverse_ids or provider
    roles = {}
    for role, kind in (("transport", "git"), ("provider", "provider_api")):
        if role == "provider" and not provider:
            continue
        # The fixture's HTTP child owns any declared deterministic allocation.
        roles[role] = reserve(protocol, original, target_kind=kind)
    transport, optional = roles["transport"], roles.get("provider")
    value = repositories.configuration(
        transport.record,
        provider_api_connection_id=optional.record["connection_id"] if optional else None,
    )
    response = repositories.create(protocol_view(protocol, "repositories"), value)
    assert response.status_code == 201
    repository = response.json()
    assert repository["configuration_digest"] == digest(canonical_json(value))
    if optional:
        assert (
            transport.record["target"]["definition_id"]
            != optional.record["target"]["definition_id"]
        )
    if reverse_ids:
        for key, member in (("profile_id", "native_profile"), ("connection_id", "record")):
            assert getattr(transport, member)[key] > getattr(optional, member)[key]
    return SimpleNamespace(
        repository=repository,
        configuration=value,
        transport=transport,
        provider=optional,
    )


def request_arguments(protocol, resources):
    domain, request, _ = historical.invocation(protocol, pool=protocol.review_pool)
    result = {
        "domain": domain,
        "request": request,
        "tenant_id": protocol.tenant,
        "application_project_id": protocol.project,
        "repository_id": resources.repository["repository_id"],
        "raw_repository_binding_create": canonical_json(resources.configuration),
    }
    for role in ("transport", "provider"):
        reservation = getattr(resources, role)
        result[role + "_integration_profile_id"] = (
            reservation.native_profile["profile_id"] if reservation else None
        )
        result["raw_" + role + "_native_profile_create"] = (
            canonical_json(reservation.configuration) if reservation else None
        )
        result["raw_" + role + "_connection_enrollment"] = None
    return result


def declarations(s):
    resources = s.resources
    selected = [
        ("repository_binding", "repository_id", resources.repository, resources.configuration)
    ]
    for role in ("transport", "provider"):
        reservation = getattr(resources, role)
        if reservation:
            selected.append(
                (
                    "native_integration_profile",
                    "profile_id",
                    reservation.native_profile,
                    reservation.configuration,
                )
            )
    return [
        {
            "binding": {
                "tenant_id": s.protocol.tenant,
                "application_project_id": s.protocol.project,
                "environment_id": record["environment_id"],
                "resource_kind": kind,
                "resource_id": record[key],
                "revision": record["revision"],
                "configuration_digest": record["configuration_digest"],
            },
            "configuration": value,
        }
        for kind, key, record, value in selected
    ]


def assert_compiled(s, compiled, previous):
    assert compiled.desired_generation == previous["generation"]
    assert compiled.base_commit_sha == previous["commit_sha"]
    assert compiled.qualified_for_runtime is compiled.candidate.qualified_for_runtime is False
    actual = [
        strict_json(row.declaration_bytes) for row in compiled.candidate.selected_declarations
    ]
    expected = declarations(s)
    assert len(actual) == len(expected) == (3 if s.resources.provider else 2)
    assert sorted(actual, key=canonical_json) == sorted(expected, key=canonical_json)


async def compile_review(s, owner):
    before = unchanged(s.trial, s.root)
    previous = strict_json(s.peer.original.assembly_inputs["raw_revision"])
    compiled = await owner.compile_current_native_review(
        **{
            key: s.arguments[key]
            for key in ("domain", "request", "tenant_id", "application_project_id")
        },
        expected_desired_generation=previous["generation"],
        raw_capability_selection=selection([row["binding"] for row in declarations(s)]),
    )
    assert unchanged(s.trial, s.root) == before
    assert_compiled(s, compiled, previous)
    return compiled


async def stage_review(s, *, prior_null=False):
    """One signed successor, two genuine scope-specific review observations.

    Every observing/importing owner must already be open. Consume the retained
    compiler result; provider source advances only here. Original installation
    inputs, inventory ref and policies remain retained.
    """
    journal = s.trial.journal
    before = unchanged(s.trial, s.root)
    installed, installed_review = journal.original, journal.review_inputs
    inventory = journal.git.head()
    policy_before = copy.deepcopy(journal.review.arguments)
    previous = strict_json(s.peer.original.assembly_inputs["raw_revision"])
    compiled = s.compiled
    assert_compiled(s, compiled, previous)
    review_id = "repository-review-" + uuid.uuid4().hex
    staged, deployment_review = journal.review.staged_source(
        journal.git,
        raw_payload=compiled.candidate.payload_bytes,
        generation=previous["generation"] + 1,
        prior_commit_sha=previous["commit_sha"],
        review_id=review_id,
        request_id="108",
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
        # Semantic project-review ancestry is independent of the real Git parent
        # and of the deployment importer's actual previous desired commit.
        prior_desired_commit_sha=None if prior_null else previous["commit_sha"],
    )
    assert staged.raw_payload == compiled.candidate.payload_bytes
    assert deployment_review.raw_policy != project_review.raw_policy
    assert deployment_review.prior_desired_commit_sha == previous["commit_sha"]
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
    metadata = strict_json(retained.metadata_bytes)
    semantic = metadata["semantic_request"]
    assert semantic["prior_desired_commit_sha"] == project_review.prior_desired_commit_sha
    snapshots = strict_json(blobs["merged_review"], max_bytes=8 * 1024**2)["snapshots"]
    assert len(snapshots) == 2 and snapshots[0] == snapshots[1]
    if prior_null:
        assert all(snapshot["ancestry"] is None for snapshot in snapshots)
    else:
        assert all(
            snapshot["ancestry"]["prior_commit_sha"] == previous["commit_sha"]
            for snapshot in snapshots
        )
    # Null semantic ancestry does not erase independently produced Git parents.
    assert all(
        snapshot["review_base_commit_sha"] == previous["commit_sha"]
        and len(snapshot["merge_commit"]["parents"]) == 2
        for snapshot in snapshots
    )
    assert_only_tables(before, unchanged(s.trial, s.root), {"project_configuration_evidence"})
    select_import(s, staged, deployment_review)
    s.staged, s.retained, s.compiled = staged, retained, compiled
    enrollment = canonical_json(
        {
            "expected_generation": 1,
            "expected_authorization_generation": 1,
            "expected_desired_generation": previous["generation"] + 1,
            "configuration_review_evidence_id": review_id,
            "expected_reviewed_configuration_digest": digest(staged.raw_payload),
        }
    )

    s.arguments["raw_transport_connection_enrollment"] = enrollment
    s.arguments["raw_provider_connection_enrollment"] = enrollment if s.resources.provider else None


def role_metadata(reservation):
    if reservation is None:
        return None
    record, native = reservation.record, reservation.native_profile
    return {
        "connection_id": record["connection_id"],
        "generation": 1,
        "authorization_generation": 1,
        "integration_profile_id": native["profile_id"],
        "native_profile_revision": native["revision"],
        "native_configuration_digest": native["configuration_digest"],
        "target": record["target"],
        "authentication_profile_id": record["authentication_profile_id"],
        "destination_binding_id": record["destination_binding_id"],
        "reviewed_connection_id": reservation.configuration["connection_id"],
        "reserved_identity_binding": reservation.identity_binding,
    }


def assert_observation(s, result):
    original = s.staged
    revision = strict_json(original.raw_revision)
    repository = s.resources.repository
    expected = {
        "version": 1,
        "kind": "current_repository_review_correspondence",
        "repository_id": repository["repository_id"],
        "repository_revision": repository["revision"],
        "repository_configuration_digest": repository["configuration_digest"],
        "scope": {
            "tenant_id": s.protocol.tenant,
            "application_project_id": s.protocol.project,
            "deployment_id": original.expected_deployment_id,
            "environment_id": original.expected_environment_id,
        },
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
        "transport": role_metadata(s.resources.transport),
        "provider": role_metadata(s.resources.provider),
        "qualified_for_runtime": False,
    }
    assert result.document == expected and result.metadata_bytes == canonical_json(expected)
    assert len(result.metadata_bytes) <= 32768 and result.qualified_for_runtime is False
    assert "redacted" in repr(result).lower()
    document = result.document
    document["scope"]["tenant_id"] = "changed"
    document["transport"]["target"]["definition_id"] = "changed"
    if document["provider"]:
        document["provider"]["reserved_identity_binding"]["generation"] = 999
    assert result.document == expected
    try:
        pickle.dumps(result)
    except TypeError:
        pass
    else:
        raise AssertionError("Private repository review was serializable")
    for value in (
        s.protocol.identity["provider_subject"],
        s.protocol.identity["approval_evidence_ref"],
        s.resources.configuration["repository_resource_id"],
        *s.resources.configuration["allowed_refs"],
        "https://native-",
    ):
        assert value.encode() not in result.metadata_bytes
