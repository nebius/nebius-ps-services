"""Original signed artifact correspondence fixtures; no publication or provider proof.

HTTP owns draft and reservation creation. The existing native compiler, signed
review retention and desired importer own every subsequent product transition.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import pickle
import threading
import time
import uuid
from dataclasses import replace
from types import SimpleNamespace

import psycopg
from psycopg.types.json import Jsonb
from tests.fixtures.configuration_change_drafts import unchanged
from tests.fixtures.configuration_change_reviews import assert_only_tables
from tests.fixtures.configuration_import import original_inputs
from tests.fixtures.current_connection_review import advance_desired as advance_desired
from tests.fixtures.current_connection_review import import_review as import_review
from tests.fixtures.current_connection_review import select_import
from tests.fixtures.current_native_connection_review import opened_pair as opened_pair
from tests.fixtures.current_native_connection_review import request_arguments as native_arguments
from tests.fixtures.current_native_connection_review import reserve as reserve_native
from tests.fixtures.current_native_connection_review import selected_binding as native_binding
from tests.integration.backend import test_artifact_destinations as destinations
from tests.integration.backend import test_credential_connections as credentials
from tests.integration.backend import test_native_profile_disablement as disablement
from tests.integration.backend import test_native_profiles as profiles
from tests.unit.test_configuration_native_resources import selection

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control.configuration_inputs import digest
from ai_support.native_profiles.review_evidence import (
    read_project_configuration_evidence,
    retain_project_configuration_evidence,
)

TARGETS = {
    "oci_image": "oci_registry",
    "oci_chart": "oci_registry",
    "helm_chart": "helm_repository",
    "release_asset": "provider_api",
}


def destination_protocol(protocol):
    """Route view carrying the genuine fixture's bound header method."""
    assert protocol.headers.__self__ is protocol
    return SimpleNamespace(
        client=protocol.client,
        base=f"/v1/tenants/{protocol.tenant}/projects/{protocol.project}/artifact-destinations",
        session=protocol.session,
        headers=protocol.headers,
    )


def create(
    protocol,
    original,
    *,
    kind="oci_image",
    anonymous=False,
    connected=True,
    visibility="private",
    conflict="unqualified",
):
    reservation = reserve_native(
        protocol, original, target_kind=TARGETS[kind], anonymous=anonymous, connected=connected
    )
    configuration = destinations.configuration(
        reservation.record,
        artifact_kind=kind,
        repository_resource_id="declared-provider-artifact-namespace",
        visibility=visibility,
        conflict_control=conflict,
    )
    assert configuration["repository_resource_id"] != reservation.record["destination_binding_id"]
    response = destinations.create(destination_protocol(protocol), configuration)
    assert response.status_code == 201
    record = response.json()
    row = protocol.database.observe(
        "SELECT configuration_bytes,configuration_digest,connection_id,record "
        "FROM aep.artifact_destination_revisions WHERE tenant_id=%s "
        "AND application_project_id=%s AND destination_id=%s AND revision=1",
        (protocol.tenant, protocol.project, record["destination_id"]),
    )[0]
    assert bytes(row[0]) == canonical_json(configuration)
    assert row[1:] == (digest(bytes(row[0])), reservation.record["connection_id"], record)
    assert record["state"] == "draft" and record["revision"] == 1
    assert all(
        record[key] is None
        for key in (
            "configuration_review_evidence_ref",
            "conflict_evidence_ref",
            "publisher_ownership_evidence_ref",
        )
    )
    arguments = native_arguments(protocol, reservation)
    del arguments["connection_id"]
    arguments.update(
        destination_id=record["destination_id"],
        raw_artifact_destination_create=canonical_json(configuration),
    )
    return SimpleNamespace(record=record, configuration=configuration), reservation, arguments


def selected_binding(s):
    record = s.destination.record
    return {
        "tenant_id": s.protocol.tenant,
        "application_project_id": s.protocol.project,
        "environment_id": record["environment_id"],
        "resource_kind": "artifact_destination",
        "resource_id": record["destination_id"],
        "revision": record["revision"],
        "configuration_digest": record["configuration_digest"],
    }


def assert_compiled(s, compiled, previous):
    assert compiled.desired_generation == previous["generation"]
    assert compiled.base_commit_sha == previous["commit_sha"]
    assert compiled.qualified_for_runtime is compiled.candidate.qualified_for_runtime is False
    assert [row.resource_kind for row in compiled.candidate.selected_declarations] == [
        "artifact_destination",
        "native_integration_profile",
    ]
    assert [
        strict_json(row.declaration_bytes) for row in compiled.candidate.selected_declarations
    ] == [
        {"binding": selected_binding(s), "configuration": s.destination.configuration},
        {"binding": native_binding(s), "configuration": s.reservation.configuration},
    ]


async def compile_review(s, owner):
    before = unchanged(s.trial, s.root)
    previous = strict_json(s.peer.original.assembly_inputs["raw_revision"])
    compiled = await owner.compile_current_native_review(
        **{
            key: s.arguments[key]
            for key in ("domain", "request", "tenant_id", "application_project_id")
        },
        expected_desired_generation=previous["generation"],
        raw_capability_selection=selection([selected_binding(s), native_binding(s)]),
    )
    assert unchanged(s.trial, s.root) == before
    assert_compiled(s, compiled, previous)
    return compiled


async def stage_review(s):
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
    review_id = "artifact-destination-review-" + uuid.uuid4().hex
    staged, deployment_review = journal.review.staged_source(
        journal.git,
        raw_payload=compiled.candidate.payload_bytes,
        generation=previous["generation"] + 1,
        prior_commit_sha=previous["commit_sha"],
        review_id=review_id,
        request_id="109",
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
        prior_desired_commit_sha=previous["commit_sha"],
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
    assert all(
        snapshot["ancestry"]["prior_commit_sha"] == previous["commit_sha"] for snapshot in snapshots
    )
    assert all(
        snapshot["review_base_commit_sha"] == previous["commit_sha"]
        and len(snapshot["merge_commit"]["parents"]) == 2
        for snapshot in snapshots
    )
    assert_only_tables(before, unchanged(s.trial, s.root), {"project_configuration_evidence"})
    select_import(s, staged, deployment_review)
    s.staged, s.retained, s.compiled = staged, retained, compiled
    s.arguments["raw_connection_enrollment"] = canonical_json(
        {
            "expected_generation": 1,
            "expected_authorization_generation": 1,
            "expected_desired_generation": previous["generation"] + 1,
            "configuration_review_evidence_id": review_id,
            "expected_reviewed_configuration_digest": digest(staged.raw_payload),
        }
    )


def assert_observation(s, result):
    record, original = s.reservation.record, s.staged
    revision = strict_json(original.raw_revision)
    expected = {
        "version": 1,
        "kind": "current_artifact_destination_review_correspondence",
        "scope": {
            "tenant_id": s.protocol.tenant,
            "application_project_id": s.protocol.project,
            "deployment_id": original.expected_deployment_id,
            "environment_id": original.expected_environment_id,
        },
        "destination_id": s.destination.record["destination_id"],
        "destination_revision": s.destination.record["revision"],
        "destination_configuration_digest": s.destination.record["configuration_digest"],
        "artifact_kind": s.destination.configuration["artifact_kind"],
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
        "connection": {
            "connection_id": record["connection_id"],
            "generation": 1,
            "authorization_generation": 1,
            "integration_profile_id": record["integration_profile_id"],
            "native_profile_revision": s.reservation.native_profile["revision"],
            "native_configuration_digest": s.reservation.native_profile["configuration_digest"],
            "target": record["target"],
            "authentication_profile_id": record["authentication_profile_id"],
            "destination_binding_id": record["destination_binding_id"],
            "reviewed_connection_id": s.reservation.configuration["connection_id"],
            "reserved_identity_binding": s.reservation.identity_binding,
        },
        "qualified_for_runtime": False,
    }
    assert result.document == expected and result.metadata_bytes == canonical_json(expected)
    assert len(result.metadata_bytes) <= 32768 and result.qualified_for_runtime is False
    assert "redacted" in repr(result).lower()
    document = result.document
    document["scope"]["tenant_id"] = "changed"
    document["connection"]["target"]["kind"] = "changed"
    assert result.document == expected
    try:
        pickle.dumps(result)
    except TypeError:
        pass
    else:
        raise AssertionError("Private artifact correspondence was serializable")
    for value in (
        s.protocol.identity["provider_subject"],
        s.protocol.identity["approval_evidence_ref"],
        s.destination.configuration["repository_resource_id"],
        "https://native-",
    ):
        assert value.encode() not in result.metadata_bytes
    assert "visibility" not in result.document and "conflict_control" not in result.document


def custom_role(s, name, permissions):
    """Declared authority fixture; product admission still resolves the real session."""
    role = {
        "tenant_id": s.protocol.tenant,
        "role_id": name,
        "name": "Artifact correspondence fixture",
        "kind": "custom",
        "scope": "project",
        "permissions": permissions,
        "revision": 1,
    }
    with s.protocol.database.connect() as db:
        credentials.scoped(db, s.protocol)
        db.execute(
            "INSERT INTO aep.custom_access_roles(tenant_id,role_id,scope,revision,record,page_key) "
            "VALUES (%s,%s,'project',1,%s,%s)",
            (s.protocol.tenant, name, Jsonb(role), hashlib.sha256(name.encode()).digest()),
        )
    credentials.grant(s.protocol, name)
    credentials.revoke(s.protocol, "integration-administrator")
    credentials.revoke(s.protocol, "credential-administrator")


def assert_head_revision(before, after, *, table, record):
    """Only the selected fully scoped head may advance, by exactly one revision."""
    resource_key = {
        "artifact_destination_heads": "destination_id",
        "native_profile_heads": "profile_id",
    }[table]
    identity = {
        key: record[key]
        for key in ("tenant_id", "application_project_id", "environment_id", resource_key)
    }
    expected = [strict_json(row[0].encode()) for row in before["all_application_rows"][table]]
    selected = [
        row for row in expected if all(row[key] == value for key, value in identity.items())
    ]
    assert len(selected) == 1
    assert selected[0]["revision"] == record["revision"]
    selected[0]["revision"] += 1
    actual = [strict_json(row[0].encode()) for row in after["all_application_rows"][table]]
    assert sorted(map(canonical_json, actual)) == sorted(map(canonical_json, expected))


def mutate_current(s, mutation):
    assert mutation in {"destination-revise", "revise", "disable"}
    if mutation == "destination-revise":
        return destinations.revise(
            destination_protocol(s.protocol),
            s.destination.record,
            {**s.destination.configuration, "repository_resource_id": "changed-provider-namespace"},
        )
    if mutation == "revise":
        configuration = {
            **s.reservation.configuration,
            "deadline_seconds": s.reservation.configuration["deadline_seconds"] + 1,
        }
        return profiles.revise(s.protocol, s.reservation.native_profile, configuration)
    return disablement.disable(s.protocol, s.reservation.native_profile)


async def wait_current_writer(s, task, mutation):
    deadline = time.monotonic() + 5
    while True:
        rows = s.trial.database.observe(
            "SELECT pid FROM pg_stat_activity WHERE datname=current_database() AND state='active' "
            "AND wait_event_type='Lock' AND cardinality(pg_blocking_pids(pid))>0 "
            "AND query LIKE %s",
            (
                "%FROM aep.artifact_destination_heads%FOR UPDATE"
                if mutation == "destination-revise"
                else "%FROM aep.native_profile_heads%FOR UPDATE",
            ),
        )
        if rows:
            assert len(rows) == 1
            return rows[0][0]
        if task.done():
            await task
            raise AssertionError("Resource writer returned before its declared head wait")
        assert time.monotonic() < deadline
        await asyncio.sleep(0.01)
