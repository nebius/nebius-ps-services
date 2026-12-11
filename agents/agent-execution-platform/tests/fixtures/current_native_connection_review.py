"""Compiler-produced native declarations and original review/import workflows.

No verifier, desired head, evidence row or connection result is manufactured.
Controlled peers and signers are fixtures, not provider/runtime qualification.
"""

from __future__ import annotations

import asyncio
import copy
import pickle
import threading
import uuid
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

import psycopg
from tests.fixtures.configuration_change_drafts import unchanged
from tests.fixtures.configuration_change_reviews import assert_only_tables
from tests.fixtures.configuration_import import original_inputs
from tests.fixtures.current_connection_review import advance_desired as advance_desired
from tests.fixtures.current_connection_review import import_review as import_review
from tests.fixtures.current_connection_review import select_import
from tests.integration.backend import test_credential_connections as credentials
from tests.integration.backend import test_native_profiles as profiles
from tests.integration.backend import test_native_review_compilation as historical
from tests.integration.test_configuration_database import quiet
from tests.unit.test_configuration_native_resources import selection

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import configuration_database as product
from ai_support.deployment_control.configuration_inputs import digest
from ai_support.native_profiles.review_evidence import (
    read_project_configuration_evidence,
    retain_project_configuration_evidence,
)


def reserve(
    protocol, original, *, anonymous=False, connected=True, target_kind="git", transport="https"
):
    """Create native draft/reservation/revision through the real authenticated HTTP routes."""
    assert target_kind in {"git", "provider_api", "oci_registry", "helm_repository"}
    assert transport in {"https", "ssh"}
    assert transport != "ssh" or (target_kind == "git" and not anonymous)
    project = f"/v1/tenants/{protocol.tenant}/projects/{protocol.project}"
    protocol.connection_base = f"/v1/tenants/{protocol.tenant}/agent-administration/connections"
    protocol.base = project + "/native-integration-profiles"
    registry = strict_json(original.raw_registry)
    mode = "none" if anonymous else ("ssh_key" if transport == "ssh" else "service_api_key")
    auth = next(
        row
        for row in registry["authentication_profiles"]
        if row["profile_id"] == "native-review-" + target_kind + "-" + mode
    )
    value = profiles.configuration(
        environment_id=original.expected_environment_id,
        target=copy.deepcopy(auth["target"]),
        transport=transport,
        authentication_profile_id=auth["profile_id"],
    )
    value["endpoint_policy"].update(
        destination_binding_id=auth["allowed_destination_binding_ids"][0],
        approved_origin_ids=["declared-native-origin"],
        authentication_origin_ids=[] if anonymous else ["declared-native-origin"],
        trust_bundle_ref="declared-native-trust",
        ssh_host_key_fingerprints=["declared-unqualified-host-key"] if transport == "ssh" else [],
    )
    value["resource_allowlist"] = ["declared-native-resource"]
    value["operations"] = ["fetch"] if target_kind == "git" else ["read_artifact"]
    response = profiles.create(protocol, value)
    assert response.status_code == 201
    native = response.json()
    request = credentials.configuration(
        protocol,
        environment_id=original.expected_environment_id,
        target=copy.deepcopy(value["target"]),
        integration_profile_id=native["profile_id"],
        identity_id=None if anonymous else protocol.identity["identity_id"],
        authentication_profile_id=auth["profile_id"],
        auth_profile=mode,
        destination_binding_id=value["endpoint_policy"]["destination_binding_id"],
    )
    response = protocol.client.post(
        protocol.connection_base, json=request, headers=protocol.headers(protocol.session)
    )
    assert response.status_code == 201
    record = response.json()
    assert record["state"] == "reserved" and record["authorization_generation"] == 1
    row = protocol.database.observe(
        "SELECT request_bytes,request_sha256,identity_id,identity_generation,identity_intent_digest "
        "FROM aep.credential_connections WHERE tenant_id=%s AND application_project_id=%s AND connection_id=%s",
        (protocol.tenant, protocol.project, record["connection_id"]),
    )[0]
    assert bytes(row[0]) == canonical_json(request) and bytes(row[1]).hex() == digest(bytes(row[0]))
    pins = (
        None
        if anonymous
        else {key: protocol.identity[key] for key in ("identity_id", "generation", "intent_digest")}
    )
    assert row[2:] == ((None, None, None) if anonymous else tuple(pins.values()))
    if connected:
        value = {**value, "connection_id": record["connection_id"]}
        response = profiles.revise(protocol, native, value)
        assert response.status_code == 200
        native = response.json()
    assert native["configuration_digest"] == digest(canonical_json(value))
    history = profiles.history(protocol, native["profile_id"])
    assert [row[0] for row in history] == ([1, 2] if connected else [1])
    assert bytes(history[-1][1]) == canonical_json(value)
    assert history[-1][2:] == (native["configuration_digest"], native)
    return SimpleNamespace(
        record=record,
        request=request,
        native_profile=native,
        configuration=value,
        identity_binding=pins,
    )


def request_arguments(protocol, reservation):
    domain, request, _ = historical.invocation(protocol, pool=protocol.review_pool)
    return {
        "domain": domain,
        "request": request,
        "tenant_id": protocol.tenant,
        "application_project_id": protocol.project,
        "integration_profile_id": reservation.native_profile["profile_id"],
        "connection_id": reservation.record["connection_id"],
        "raw_native_profile_create": canonical_json(reservation.configuration),
    }


def selected_binding(s):
    native = s.reservation.native_profile
    return {
        "tenant_id": s.protocol.tenant,
        "application_project_id": s.protocol.project,
        "environment_id": native["environment_id"],
        "resource_kind": "native_integration_profile",
        "resource_id": native["profile_id"],
        "revision": native["revision"],
        "configuration_digest": native["configuration_digest"],
    }


def assert_compiled(s, compiled, previous):
    assert compiled.desired_generation == previous["generation"]
    assert compiled.base_commit_sha == previous["commit_sha"]
    assert compiled.qualified_for_runtime is compiled.candidate.qualified_for_runtime is False
    assert len(compiled.candidate.selected_declarations) == 1
    declaration = strict_json(compiled.candidate.selected_declarations[0].declaration_bytes)
    assert declaration == {
        "binding": selected_binding(s),
        "configuration": s.reservation.configuration,
    }


async def compile_review(s, owner):
    """Retain a detached candidate during the initial import owner's lifetime."""
    before = unchanged(s.trial, s.root)
    previous = strict_json(s.peer.original.assembly_inputs["raw_revision"])
    compile_arguments = {
        key: s.arguments[key]
        for key in ("domain", "request", "tenant_id", "application_project_id")
    }
    compiled = await owner.compile_current_native_review(
        **compile_arguments,
        expected_desired_generation=previous["generation"],
        raw_capability_selection=selection([selected_binding(s)]),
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
    review_id = "native-connection-review-" + uuid.uuid4().hex
    staged, deployment_review = journal.review.staged_source(
        journal.git,
        raw_payload=compiled.candidate.payload_bytes,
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
        "kind": "current_native_profile_review_correspondence",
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
        "native_profile_revision": s.reservation.native_profile["revision"],
        "native_configuration_digest": s.reservation.native_profile["configuration_digest"],
        "target": record["target"],
        "authentication_profile_id": record["authentication_profile_id"],
        "destination_binding_id": record["destination_binding_id"],
        "reviewed_connection_id": s.reservation.configuration["connection_id"],
        "reserved_identity_binding": s.reservation.identity_binding,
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
        raise AssertionError("Private native connection review was serializable")
    for value in (
        s.protocol.identity["provider_subject"],
        s.protocol.identity["approval_evidence_ref"],
        "https://native-",
    ):
        assert value.encode() not in result.metadata_bytes


@asynccontextmanager
async def opened_pair(trial, root, connections):
    """Open both original owners before staging; check cleanup after both exit."""
    values = []
    start = len(connections)
    connections.trial = trial

    async def close_owner(owner):
        assert await owner.close()

    def close_witness(witness):
        assert witness.close()

    gate = asyncio.Lock()
    ready = asyncio.Event()
    entered = set()
    original_custody = product._borrow_original_custody

    @asynccontextmanager
    async def paired_custody(**arguments):
        # Original custody retains its real exclusive lock and existing deadline.
        # Delay only owner construction until both genuine admissions have returned.
        async with AsyncExitStack() as custody:
            async with gate:
                directory = arguments["private_directory"]
                assert directory in {value["private_directory"] for value in values}
                assert directory not in entered
                lineage = await custody.enter_async_context(original_custody(**arguments))
                entered.add(directory)
                if len(entered) == 2:
                    ready.set()
            await ready.wait()
            yield lineage

    try:
        for _ in range(2):
            values.append(
                {**trial.arguments(root), "expires_at": datetime.now(UTC) + timedelta(seconds=410)}
            )
        try:
            with patch.object(product, "_borrow_original_custody", paired_custody):
                async with AsyncExitStack() as stack:
                    async with asyncio.TaskGroup() as group:
                        entries = [
                            group.create_task(
                                stack.enter_async_context(
                                    product.original_configuration_database(**value)
                                )
                            )
                            for value in values
                        ]
                    yield tuple(
                        (entry.result(), value)
                        for entry, value in zip(entries, values, strict=True)
                    )
        finally:
            # Product exits must complete before fallback cleanup can affect proof.
            owners = connections[start:]
            identities = [connections.identities[id(owner)] for owner in owners]
            for value in values:
                quiet(trial, owners, identities, value)
    finally:
        # An assertion from one fallback must not skip another owned resource.
        async with AsyncExitStack() as cleanup:
            for value in values:
                cleanup.callback(close_witness, value["witness"])
            for owner in connections[start:]:
                cleanup.push_async_callback(close_owner, owner)
