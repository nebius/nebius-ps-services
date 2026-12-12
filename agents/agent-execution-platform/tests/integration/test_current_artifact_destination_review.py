"""Genuine current artifact correspondence; execute with --assert=plain.

HTTP artifact/native drafts and reservations, the native compiler, signed source and evidence
and desired imports perform their own product transitions. Controlled ordering
and declared negative faults confer no provider identity or runtime approval.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from starlette.exceptions import HTTPException
from tests.fixtures.configuration_change_drafts import unchanged
from tests.fixtures.configuration_change_reviews import assert_only_tables
from tests.fixtures.configuration_import import ImportPeer
from tests.fixtures.current_artifact_destination_review import (
    advance_desired,
    assert_head_revision,
    assert_observation,
    compile_review,
    create,
    custom_role,
    destination_protocol,
    import_review,
    mutate_current,
    opened_pair,
    stage_review,
    wait_current_writer,
)
from tests.integration.backend import test_credential_connections as credentials
from tests.integration.backend.test_connection_disconnection import disconnect
from tests.integration.test_configuration_database import admin, opened, provision
from tests.integration.test_configuration_database import connections as connections_fixture
from tests.integration.test_configuration_database import (
    current_package_resources as current_package_resources,
)
from tests.integration.test_configuration_database import objects as objects
from tests.integration.test_configuration_database import package_resources as package_resources
from tests.integration.test_configuration_database import verifier as verifier
from tests.integration.test_current_connection_review import (
    refresh_arrivals,
    wait_disconnect_lock,
    wait_owned_lock,
)
from tests.integration.test_current_native_connection_review import (
    assert_http_effects,
    connection_protocol,
    declared_role_removal,
)
from tests.integration.test_current_native_connection_review import trial as trial_fixture
from tests.integration.test_current_native_review import (
    import_desired,
    observe_cancellation,
    review_protocol,
    wait_blocked,
)

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control.configuration_database import ConfigurationDatabaseError
from ai_support.deployment_control.configuration_inputs import PublicationError
from ai_support.domain import COOKIE
from ai_support.security import digest as session_digest

pytestmark = pytest.mark.local_network
connections = connections_fixture
trial = trial_fixture


@pytest.fixture
def scenario(trial, monkeypatch, request):
    peer = ImportPeer(trial, monkeypatch)
    root = provision(trial)
    original = trial.journal.original
    options = getattr(request, "param", {})
    with review_protocol(
        trial.database, environment_id=original.expected_environment_id
    ) as protocol:
        destination, reservation, arguments = create(protocol, original, **options)
        yield SimpleNamespace(
            trial=trial,
            peer=peer,
            root=root,
            protocol=protocol,
            reservation=reservation,
            destination=destination,
            arguments=arguments,
        )


async def initial_import(s, connections):
    async with opened(s.trial, s.root, connections) as (owner, values):
        result = await import_desired(s.trial, s.peer, owner, values)
        assert result.record["desired_revision"]["generation"] == 1
        s.compiled = await compile_review(s, owner)


async def prepare(s, owner, values):
    await stage_review(s)
    await import_review(s, owner, values)


@pytest.mark.parametrize(
    "scenario",
    [
        {"kind": "oci_image", "visibility": "private", "conflict": "unqualified"},
        {"kind": "oci_chart", "visibility": "public", "conflict": "server_immutable"},
        {"kind": "helm_chart", "visibility": "private", "conflict": "conditional_create"},
        {"kind": "release_asset", "visibility": "public", "conflict": "unqualified"},
        {"kind": "oci_image", "anonymous": True},
        {"kind": "helm_chart", "connected": False},
    ],
    ids=[
        "image-private",
        "chart-public",
        "helm-conditional",
        "release-public",
        "anonymous",
        "native-null",
    ],
    indirect=True,
)
def test_current_artifact_signed_correspondence_is_private_and_inert(scenario, connections):
    s = scenario

    async def run():
        await initial_import(s, connections)
        # Open the genuine owner before advancing the controlled provider source.
        async with opened(s.trial, s.root, connections) as (owner, values):
            await prepare(s, owner, values)
            before = unchanged(s.trial, s.root)
            calls = len(s.trial.journal.review.calls)
            provider_custody = s.protocol.custody.observations()
            result = await owner.observe_current_artifact_destination_review(**s.arguments)
            assert_observation(s, result)
            assert unchanged(s.trial, s.root) == before
            assert len(s.trial.journal.review.calls) == calls
            assert s.protocol.custody.observations() == provider_custody
            assert s.reservation.record["approved_configuration_digest"] is None
            assert s.reservation.record["credential_ref"] is None
            assert s.reservation.native_profile["state"] == "draft"
            assert s.reservation.native_profile["configuration_review_evidence_ref"] is None
            assert s.reservation.native_profile["qualification_evidence_ref"] is None
            assert s.destination.record["state"] == "draft"
            assert all(
                s.destination.record[field] is None
                for field in (
                    "configuration_review_evidence_ref",
                    "conflict_evidence_ref",
                    "publisher_ownership_evidence_ref",
                )
            )

    asyncio.run(run())


async def rejected(
    s,
    connections,
    *,
    command=None,
    configuration=None,
    artifact=None,
    arguments=None,
    role=None,
    status=None,
    error=ConfigurationDatabaseError,
):
    await initial_import(s, connections)
    async with opened(s.trial, s.root, connections) as (owner, values):
        await prepare(s, owner, values)
        request = {**s.arguments, **(arguments or {})}
        if command is not None:
            request["raw_connection_enrollment"] = canonical_json(
                {**strict_json(request["raw_connection_enrollment"]), **command}
            )
        if configuration is not None:
            request["raw_native_profile_create"] = canonical_json(configuration)
        if artifact is not None:
            request["raw_artifact_destination_create"] = canonical_json(artifact)
        if role is not None:
            # Declared raw role-assignment fault, not a product revocation workflow.
            credentials.revoke(s.protocol, role)
        before = unchanged(s.trial, s.root)
        calls = len(s.trial.journal.review.calls)
        with pytest.raises(
            error if status is None else HTTPException,
            match="^configuration_publication_rejected$" if error is PublicationError else None,
        ) as denied:
            await owner.observe_current_artifact_destination_review(**request)
        if status is not None:
            assert denied.value.status_code == status
        elif error is PublicationError:
            assert type(denied.value) is PublicationError
        assert unchanged(s.trial, s.root) == before
        assert len(s.trial.journal.review.calls) == calls


@pytest.mark.parametrize(
    "field,value",
    [
        ("expected_generation", 2),
        ("expected_authorization_generation", 2),
        ("expected_desired_generation", 1),
        ("expected_reviewed_configuration_digest", "0" * 64),
        ("configuration_review_evidence_id", "missing-review"),
    ],
)
def test_exact_enrollment_pins_refuse_without_effects(scenario, connections, field, value):
    asyncio.run(
        rejected(
            scenario,
            connections,
            command={field: value},
            status=404 if field == "configuration_review_evidence_id" else None,
            error=PublicationError
            if field == "expected_desired_generation"
            else ConfigurationDatabaseError,
        )
    )


@pytest.mark.parametrize(
    "field",
    [
        "target",
        "environment_id",
        "authentication_profile_id",
        "destination_binding_id",
        "operations",
        "resource_allowlist",
    ],
)
def test_entire_native_create_must_match_signed_current_revision(scenario, connections, field):
    value = strict_json(canonical_json(scenario.reservation.configuration))
    if field == "target":
        value["target"] = {"kind": "provider_api", "definition_id": "different-native-target"}
    elif field == "destination_binding_id":
        value["endpoint_policy"][field] = "different-destination"
    elif field == "operations":
        value[field] = ["push_branch"]
    elif field == "resource_allowlist":
        value[field] = ["different-resource"]
    else:
        value[field] = "different-value"
    asyncio.run(rejected(scenario, connections, configuration=value))


@pytest.mark.parametrize(
    "field,value",
    [
        ("repository_resource_id", "other-provider-namespace"),
        ("artifact_kind", "oci_chart"),
        ("visibility", "public"),
        ("conflict_control", "server_immutable"),
    ],
)
def test_entire_artifact_create_must_match_signed_current_revision(
    scenario, connections, field, value
):
    asyncio.run(
        rejected(
            scenario, connections, artifact={**scenario.destination.configuration, field: value}
        )
    )


@pytest.mark.parametrize("management", [True, False], ids=["management-only", "reader-only"])
def test_private_management_and_public_read_permissions_are_independent(
    scenario, connections, management
):
    s = scenario

    async def run():
        await initial_import(s, connections)
        async with opened(s.trial, s.root, connections) as (owner, values):
            await prepare(s, owner, values)
            permissions = ["project.view"] + (
                ["project.integrations.manage", "project.credentials.manage"]
                if management
                else ["project.artifacts.read"]
            )
            custom_role(s, "artifact-management" if management else "artifact-reader", permissions)
            public = destination_protocol(s.protocol)
            # HTTP reads own ordinary browser activity; snapshot observer effects afterward.
            listing = public.client.get(public.base)
            detail = public.client.get(public.base + "/" + s.destination.record["destination_id"])
            assert listing.status_code == detail.status_code == (403 if management else 200)
            if not management:
                assert detail.json() == s.destination.record
                assert s.destination.record in listing.json()["items"]
            before = unchanged(s.trial, s.root)
            calls = len(s.trial.journal.review.calls)
            custody = s.protocol.custody.observations()
            if management:
                result = await owner.observe_current_artifact_destination_review(**s.arguments)
                assert_observation(s, result)
            else:
                with pytest.raises(HTTPException) as denied:
                    await owner.observe_current_artifact_destination_review(**s.arguments)
                assert denied.value.status_code == 403
            assert unchanged(s.trial, s.root) == before
            assert len(s.trial.journal.review.calls) == calls
            assert s.protocol.custody.observations() == custody

    asyncio.run(run())


@pytest.mark.parametrize("fault,status", [("session", 401), ("content", 403)])
def test_current_session_and_project_content_are_required(scenario, connections, fault, status):
    from psycopg.types.json import Jsonb

    s = scenario

    async def run():
        await initial_import(s, connections)
        async with opened(s.trial, s.root, connections) as (owner, values):
            await prepare(s, owner, values)
            # Explicit negative authority fixture; not the product suspension/revocation workflow.
            with s.protocol.database.connect() as db:
                credentials.scoped(db, s.protocol)
                if fault == "session":
                    session_hash = session_digest(s.arguments["request"].cookies[COOKIE])
                    assert db.execute(
                        "UPDATE aep.sessions SET revoked=true WHERE tenant_id=%s AND session_hash=%s RETURNING session_hash",
                        (s.protocol.tenant, session_hash),
                    ).fetchall() == [(session_hash,)]
                else:
                    record = db.execute(
                        "SELECT record FROM aep.access_projects WHERE tenant_id=%s AND application_project_id=%s",
                        (s.protocol.tenant, s.protocol.project),
                    ).fetchone()[0]
                    record["status"] = "suspended"
                    assert db.execute(
                        "UPDATE aep.access_projects SET record=%s WHERE tenant_id=%s AND application_project_id=%s RETURNING application_project_id",
                        (Jsonb(record), s.protocol.tenant, s.protocol.project),
                    ).fetchall() == [(s.protocol.project,)]
            before = unchanged(s.trial, s.root)
            calls = len(s.trial.journal.review.calls)
            with pytest.raises(HTTPException) as denied:
                await owner.observe_current_artifact_destination_review(**s.arguments)
            assert denied.value.status_code == status
            assert unchanged(s.trial, s.root) == before
            assert len(s.trial.journal.review.calls) == calls

    asyncio.run(run())


@pytest.mark.parametrize("role", ["integration-administrator", "credential-administrator"])
def test_both_current_grants_are_required(scenario, connections, role):
    asyncio.run(rejected(scenario, connections, role=role, status=403))


@pytest.mark.parametrize(
    "field", ["destination_id", "integration_profile_id", "application_project_id"]
)
def test_missing_scope_does_not_disclose_review(scenario, connections, field):
    asyncio.run(rejected(scenario, connections, arguments={field: "absent-resource"}, status=404))


@pytest.mark.parametrize("selection", ["destination", "profile", "reservation"])
def test_another_genuine_resource_cannot_substitute(scenario, connections, selection):
    s = scenario
    other_destination, other, _ = create(s.protocol, s.trial.journal.original, connected=False)
    if selection == "destination":
        arguments = {"destination_id": other_destination.record["destination_id"]}
    elif selection == "profile":
        arguments = {
            "integration_profile_id": other.native_profile["profile_id"],
            "raw_native_profile_create": canonical_json(other.configuration),
        }
    else:
        arguments = {
            "raw_artifact_destination_create": canonical_json(
                {**s.destination.configuration, "connection_id": other.record["connection_id"]}
            )
        }
    asyncio.run(rejected(s, connections, arguments=arguments))


@pytest.mark.parametrize("mutation", ["destination-revise", "revise", "disable"])
@pytest.mark.parametrize("writer_first", [True, False], ids=["writer-first", "observe-first"])
def test_destination_native_heads_and_disablement_are_serialized(
    scenario, connections, monkeypatch, mutation, writer_first
):
    s = scenario

    async def refused(owner):
        with pytest.raises(
            ConfigurationDatabaseError if mutation != "disable" else HTTPException
        ) as error:
            await owner.observe_current_artifact_destination_review(**s.arguments)
        if mutation == "disable":
            assert error.value.status_code == 409

    async def run():
        await initial_import(s, connections)
        async with opened(s.trial, s.root, connections) as (owner, values):
            await prepare(s, owner, values)
            before = unchanged(s.trial, s.root)
            calls = len(s.trial.journal.review.calls)
            with (
                admin(s.trial) as blocker,
                refresh_arrivals(monkeypatch, (owner,), (1,)) as arrivals,
            ):
                destination_writer = mutation == "destination-revise"
                blocker.execute(
                    "SELECT revision FROM aep.artifact_destination_heads WHERE destination_id=%s FOR UPDATE"
                    if destination_writer
                    else "SELECT revision FROM aep.native_profile_heads WHERE profile_id=%s FOR UPDATE",
                    (
                        s.destination.record["destination_id"]
                        if destination_writer
                        else s.reservation.native_profile["profile_id"],
                    ),
                )
                tasks = {
                    False: asyncio.create_task(
                        owner.observe_current_artifact_destination_review(**s.arguments)
                    )
                }
                try:
                    await asyncio.wait_for(arrivals.arrived[0].wait(), 30)
                    head_blocker_pid = blocker.info.backend_pid
                    for writing in (writer_first, not writer_first):
                        if writing:
                            tasks[True] = asyncio.create_task(
                                asyncio.to_thread(mutate_current, s, mutation)
                            )
                            # Queued writers are immediate blockers for later readers.
                            head_blocker_pid = await wait_current_writer(s, tasks[True], mutation)
                        else:
                            arrivals.release[0].set()
                            await wait_owned_lock(
                                s,
                                tasks[False],
                                owner._opened_connection.info.backend_pid,
                                query="%artifact_destination_heads%FOR SHARE"
                                if destination_writer
                                else "%native_profile_heads%FOR SHARE",
                                blocker_pid=head_blocker_pid,
                            )
                    blocker.rollback()
                    results = await asyncio.gather(*tasks.values(), return_exceptions=True)
                finally:
                    arrivals.release[0].set()
                    blocker.rollback()
                    await asyncio.gather(*tasks.values(), return_exceptions=True)
            by_writer = dict(zip(tasks, results, strict=True))
            response, observed = by_writer[True], by_writer[False]
            assert response.status_code == (202 if mutation == "disable" else 200)
            if writer_first:
                if mutation != "disable":
                    assert type(observed) is ConfigurationDatabaseError
                else:
                    assert isinstance(observed, HTTPException) and observed.status_code == 409
            else:
                assert_observation(s, observed)
                # A successful earlier observation is not approval of the new head.
                await refused(owner)
            after = unchanged(s.trial, s.root)
            added = {"idempotency_requests", "access_audit", "access_outbox"}
            added.add(
                {
                    "destination-revise": "artifact_destination_revisions",
                    "revise": "native_profile_revisions",
                    "disable": "native_profile_disablements",
                }[mutation]
            )
            assert_http_effects(
                before,
                after,
                added=added,
                updated=(
                    {"artifact_destination_heads"}
                    if destination_writer
                    else {"native_profile_heads"}
                    if mutation == "revise"
                    else ()
                ),
            )
            if mutation != "disable":
                previous = (
                    s.destination.record if destination_writer else s.reservation.native_profile
                )
                assert response.json()["revision"] == previous["revision"] + 1
                assert_head_revision(
                    before,
                    after,
                    table="artifact_destination_heads"
                    if destination_writer
                    else "native_profile_heads",
                    record=previous,
                )
            else:
                assert (
                    response.json()["expected_revision"] == s.reservation.native_profile["revision"]
                )
            # Signed historical evidence and immutable prior revision remain intact.
            assert (
                before["all_application_rows"]["project_configuration_evidence"]
                == after["all_application_rows"]["project_configuration_evidence"]
            )
            for table in ("native_profile_revisions", "artifact_destination_revisions"):
                assert all(
                    row in after["all_application_rows"][table]
                    for row in before["all_application_rows"][table]
                )
            assert len(s.trial.journal.review.calls) == calls

    asyncio.run(run())


def test_final_admission_rechecks_after_original_transaction(scenario, connections, monkeypatch):
    from ai_support.artifact_destinations import current_review

    s = scenario

    async def run():
        await initial_import(s, connections)
        async with opened(s.trial, s.root, connections) as (owner, values):
            await prepare(s, owner, values)
            before = unchanged(s.trial, s.root)
            calls = len(s.trial.journal.review.calls)
            actual_capture = current_review._Admission.capture
            captures = 0

            def capture_with_declared_revocation(*args, **kwargs):
                nonlocal captures
                assert args[:4] == (
                    s.arguments["domain"],
                    s.arguments["request"],
                    s.protocol.tenant,
                    s.protocol.project,
                )
                assert kwargs == {"_bounded": True}
                captures += 1
                assert captures <= 2
                if captures == 2:
                    assert owner._opened_connection.info.transaction_status.name == "IDLE"
                    # Controlled raw fixture fault at the final-admission boundary;
                    # both real capture calls and their outcomes stay unchanged.
                    declared_role_removal(s, before, "credential-administrator")
                return actual_capture(*args, **kwargs)

            with monkeypatch.context() as schedule:
                schedule.setattr(
                    current_review._Admission,
                    "capture",
                    staticmethod(capture_with_declared_revocation),
                )
                with pytest.raises(HTTPException) as denied:
                    await owner.observe_current_artifact_destination_review(**s.arguments)
            assert denied.value.status_code == 403
            assert captures == 2
            assert unchanged(s.trial, s.root) == before
            assert len(s.trial.journal.review.calls) == calls

    asyncio.run(run())


def test_genuine_successor_desired_import_invalidates_old_command(scenario, connections):
    s = scenario

    async def run():
        await initial_import(s, connections)
        async with opened(s.trial, s.root, connections) as (owner, values):
            await prepare(s, owner, values)
            before_source = unchanged(s.trial, s.root)
            successor = advance_desired(s)
            assert unchanged(s.trial, s.root) == before_source
            result = await import_desired(s.trial, s.peer, owner, values)
            assert result.record["desired_revision"] == strict_json(successor.raw_revision)
            assert_only_tables(
                before_source,
                unchanged(s.trial, s.root),
                {"configuration_publication_heads", "configuration_publication_imports"},
            )
            before = unchanged(s.trial, s.root)
            calls = len(s.trial.journal.review.calls)
            with pytest.raises(PublicationError, match="^configuration_publication_rejected$"):
                await owner.observe_current_artifact_destination_review(**s.arguments)
            assert unchanged(s.trial, s.root) == before
            assert len(s.trial.journal.review.calls) == calls

    asyncio.run(run())


@pytest.mark.parametrize("import_first", [True, False], ids=["import-first", "observe-first"])
def test_desired_import_and_observation_have_serialized_base_outcomes(
    scenario, connections, monkeypatch, import_first
):
    s = scenario

    async def run():
        await initial_import(s, connections)
        async with opened_pair(s.trial, s.root, connections) as (
            (observer, _),
            (importer, values),
        ):
            await stage_review(s)
            before = unchanged(s.trial, s.root)
            with (
                admin(s.trial) as blocker,
                refresh_arrivals(monkeypatch, (observer, importer), (1, 2)) as arrivals,
            ):
                blocker.execute("SELECT 1 FROM aep.configuration_publication_heads FOR UPDATE")
                tasks = {
                    False: asyncio.create_task(
                        observer.observe_current_artifact_destination_review(**s.arguments)
                    ),
                    True: asyncio.create_task(import_desired(s.trial, s.peer, importer, values)),
                }
                try:
                    await asyncio.wait_for(
                        asyncio.gather(*(event.wait() for event in arrivals.arrived)), 30
                    )
                    calls = len(s.trial.journal.review.calls)
                    first_owner = importer if import_first else observer
                    for index, importing in enumerate((import_first, not import_first)):
                        owner = importer if importing else observer
                        arrivals.release[int(importing)].set()
                        # The original transaction takes its exclusive schema
                        # lock before the head lock. The second owner must wait
                        # on that first owner, not on the unreachable head row.
                        await wait_owned_lock(
                            s,
                            tasks[importing],
                            owner._opened_connection.info.backend_pid,
                            query=(
                                "%configuration_publication_heads%"
                                if index == 0
                                else "%pg_advisory_xact_lock%"
                            ),
                            blocker_pid=(
                                blocker.info.backend_pid
                                if index == 0
                                else first_owner._opened_connection.info.backend_pid
                            ),
                        )
                    blocker.rollback()
                    results = await asyncio.gather(*tasks.values(), return_exceptions=True)
                finally:
                    for gate in arrivals.release:
                        gate.set()
                    blocker.rollback()
                    await asyncio.gather(*tasks.values(), return_exceptions=True)
            result_by_kind = dict(zip(tasks, results, strict=True))
            imported, observed = result_by_kind[True], result_by_kind[False]
            if isinstance(imported, BaseException):
                raise imported
            s.imported = imported
            assert imported.record["desired_revision"] == strict_json(s.staged.raw_revision)
            if import_first:
                assert_observation(s, observed)
            else:
                assert type(observed) is PublicationError
                assert str(observed) == "configuration_publication_rejected"
            assert len(s.trial.journal.review.calls) == calls
            assert_only_tables(
                before,
                unchanged(s.trial, s.root),
                {"configuration_publication_heads", "configuration_publication_imports"},
            )

    asyncio.run(run())


@pytest.mark.parametrize(
    "disconnect_first", [True, False], ids=["disconnect-first", "observe-first"]
)
def test_disconnect_fence_is_read_after_reservation_lock(
    scenario, connections, monkeypatch, disconnect_first
):
    s = scenario

    async def run():
        await initial_import(s, connections)
        async with opened(s.trial, s.root, connections) as (owner, values):
            await prepare(s, owner, values)
            before = unchanged(s.trial, s.root)
            calls = len(s.trial.journal.review.calls)
            with (
                admin(s.trial) as blocker,
                refresh_arrivals(monkeypatch, (owner,), (1,)) as arrivals,
            ):
                blocker.execute(
                    "SELECT 1 FROM aep.credential_connections WHERE connection_id=%s FOR UPDATE",
                    (s.reservation.record["connection_id"],),
                )
                tasks = {
                    False: asyncio.create_task(
                        owner.observe_current_artifact_destination_review(**s.arguments)
                    )
                }
                try:
                    await asyncio.wait_for(arrivals.arrived[0].wait(), 30)
                    reservation_blocker_pid = blocker.info.backend_pid
                    for disconnecting in (disconnect_first, not disconnect_first):
                        if disconnecting:
                            tasks[True] = asyncio.create_task(
                                asyncio.to_thread(
                                    disconnect, connection_protocol(s), s.reservation.record
                                )
                            )
                            # A disconnect queued first becomes the observer's
                            # immediate blocker while it waits on the fixture.
                            reservation_blocker_pid = await wait_disconnect_lock(s, tasks[True])
                        else:
                            arrivals.release[0].set()
                            await wait_owned_lock(
                                s,
                                tasks[False],
                                owner._opened_connection.info.backend_pid,
                                query="%credential_connections%",
                                blocker_pid=reservation_blocker_pid,
                            )
                    blocker.rollback()
                    results = await asyncio.gather(*tasks.values(), return_exceptions=True)
                finally:
                    arrivals.release[0].set()
                    blocker.rollback()
                    await asyncio.gather(*tasks.values(), return_exceptions=True)
            result_by_kind = dict(zip(tasks, results, strict=True))
            response, observed = result_by_kind[True], result_by_kind[False]
            assert response.status_code == 202
            if disconnect_first:
                assert isinstance(observed, HTTPException) and observed.status_code == 409
            else:
                assert_observation(s, observed)
            after = unchanged(s.trial, s.root)
            changed = {
                "connection_disconnections",
                "idempotency_requests",
                "access_audit",
                "access_outbox",
            }
            assert_http_effects(before, after, added=changed)
            assert len(s.trial.journal.review.calls) == calls

    asyncio.run(run())


@pytest.mark.parametrize(
    "fault", ["revoke-integration", "revoke-credential", "expiry", "event-cancel", "task-cancel"]
)
def test_evidence_wait_rechecks_authority_and_joins_cancellation(
    scenario, connections, monkeypatch, fault
):
    s = scenario

    async def run():
        await initial_import(s, connections)
        before = None
        completed_inner_assertions = False

        async def exercise():
            nonlocal before, completed_inner_assertions
            async with opened(s.trial, s.root, connections) as (owner, values):
                await prepare(s, owner, values)
                arguments = s.arguments
                before = unchanged(s.trial, s.root)
                calls = len(s.trial.journal.review.calls)
                with admin(s.trial) as blocker, monkeypatch.context() as fault_schedule:
                    # Block the actual evidence SELECT, not a current-head lookup.
                    blocker.execute(
                        "LOCK TABLE aep.project_configuration_evidence IN ACCESS EXCLUSIVE MODE"
                    )
                    expires = None
                    if fault == "expiry":
                        actual_refresh = owner._refresh

                        async def refresh_then_schedule_expiry():
                            nonlocal expires
                            # Fixture scheduling for this exact owner/request only:
                            # preserve the real refresh, then shorten the session
                            # before unchanged admission takes its FOR SHARE lock.
                            # Clock, product checks and SQL/custody deadlines
                            # stay unchanged.
                            await actual_refresh()
                            assert expires is None
                            assert owner._busy and owner._workers == {asyncio.current_task()}
                            session_hash = session_digest(arguments["request"].cookies[COOKIE])
                            with s.protocol.database.connect() as db:
                                credentials.scoped(db, s.protocol)
                                expires = db.execute(
                                    "UPDATE aep.sessions SET expires_at=clock_timestamp()+interval '1 second' "
                                    "WHERE tenant_id=%s AND session_hash=%s RETURNING expires_at",
                                    (s.protocol.tenant, session_hash),
                                ).fetchone()[0]
                                db.execute(
                                    "UPDATE aep.session_activity SET idle_expires_at=%s "
                                    "WHERE tenant_id=%s AND session_hash=%s",
                                    (expires, s.protocol.tenant, session_hash),
                                )
                            # Record exactly the declared fixture changes; every
                            # resulting row must remain unchanged by the product.
                            before["all_application_rows"]["sessions"] = s.trial.database.observe(
                                "SELECT row_to_json(t)::text FROM aep.sessions t "
                                "ORDER BY row_to_json(t)::text"
                            )
                            before["all_application_rows"]["session_activity"] = (
                                s.trial.database.observe(
                                    "SELECT row_to_json(t)::text FROM aep.session_activity t "
                                    "ORDER BY row_to_json(t)::text"
                                )
                            )

                        assert not owner._workers
                        fault_schedule.setattr(owner, "_refresh", refresh_then_schedule_expiry)
                    task = asyncio.create_task(
                        owner.observe_current_artifact_destination_review(**arguments)
                    )
                    try:
                        await wait_blocked(
                            s.trial,
                            task,
                            owner._opened_connection.info.backend_pid,
                            blocker,
                            "%project_configuration_evidence%",
                        )
                        if fault.startswith("revoke-"):
                            # Raw fixture DELETE, not supported product revocation:
                            # this does not acquire the tenant/session write guards.
                            declared_role_removal(
                                s,
                                before,
                                "integration-administrator"
                                if fault == "revoke-integration"
                                else "credential-administrator",
                            )
                        elif fault == "expiry":
                            assert expires is not None
                            # Real database time elapses during the evidence wait;
                            # this is scheduled shortened-session fault evidence,
                            # not unmodified natural full-session lifetime proof.
                            remaining = s.trial.database.observe(
                                "SELECT greatest(0,extract(epoch FROM (%s::timestamptz-clock_timestamp())))",
                                (expires,),
                            )[0][0]
                            await asyncio.sleep(float(remaining) + 0.05)
                        else:
                            worker = await observe_cancellation(
                                owner, values, task, task_cancel=fault == "task-cancel"
                            )
                            # Keep the lock until the product joins its SQL worker;
                            # fixture unlock must not pre-satisfy product cleanup.
                            expected = (
                                asyncio.CancelledError
                                if fault == "task-cancel"
                                else ConfigurationDatabaseError
                            )
                            with pytest.raises(expected):
                                await asyncio.wait_for(asyncio.shield(task), 10)
                            assert worker.done() and not owner._workers
                        blocker.rollback()
                        if fault.startswith("revoke-") or fault == "expiry":
                            with pytest.raises(HTTPException) as denied:
                                await asyncio.wait_for(asyncio.shield(task), 10)
                            assert denied.value.status_code == (401 if fault == "expiry" else 403)
                    finally:
                        blocker.rollback()
                        await asyncio.gather(task, return_exceptions=True)
                assert len(s.trial.journal.review.calls) == calls
                completed_inner_assertions = True

        if fault == "event-cancel":
            # The shared event also cancels the outer borrowed custody. Its
            # terminal error remains observable after the operation is joined.
            with pytest.raises(ConfigurationDatabaseError) as error:
                await exercise()
            assert error.type is ConfigurationDatabaseError
        else:
            await exercise()
        assert completed_inner_assertions
        assert_only_tables(before, unchanged(s.trial, s.root))

    asyncio.run(run())


def test_repeatable_read_connection_fault_refuses_before_data_comparison(
    scenario, connections, monkeypatch
):
    from ai_support.artifact_destinations import current_review

    s = scenario
    actual_compare = current_review._compare_current_artifact_destination_review
    compared = []

    def observe_comparison(**arguments):
        compared.append(True)
        return actual_compare(**arguments)

    async def run():
        await initial_import(s, connections)
        async with opened(s.trial, s.root, connections) as (owner, values):
            await prepare(s, owner, values)
            before = unchanged(s.trial, s.root)
            calls = len(s.trial.journal.review.calls)
            connection = owner._opened_connection
            assert connection.execute("SHOW default_transaction_isolation").fetchone() == (
                "read committed",
            )
            actual_refresh = owner._refresh
            scheduled = 0

            async def refresh_then_schedule_isolation():
                nonlocal scheduled
                await actual_refresh()
                assert scheduled == 0 and connection.info.transaction_status.name == "IDLE"
                # Declared setting fault on this owned observer connection only.
                # Real refresh and every subsequent product check remain intact.
                connection.execute(
                    "SET SESSION CHARACTERISTICS AS TRANSACTION ISOLATION LEVEL REPEATABLE READ"
                )
                scheduled += 1

            try:
                with monkeypatch.context() as schedule:
                    schedule.setattr(owner, "_refresh", refresh_then_schedule_isolation)
                    schedule.setattr(
                        current_review,
                        "_compare_current_artifact_destination_review",
                        observe_comparison,
                    )
                    with pytest.raises(
                        PublicationError, match="^configuration_publication_rejected$"
                    ):
                        await owner.observe_current_artifact_destination_review(**s.arguments)
                assert scheduled == 1 and compared == []
            finally:
                if not connection.closed:
                    assert connection.info.transaction_status.name == "IDLE"
                    connection.execute(
                        "SET SESSION CHARACTERISTICS AS TRANSACTION ISOLATION LEVEL READ COMMITTED"
                    )
            assert unchanged(s.trial, s.root) == before
            assert len(s.trial.journal.review.calls) == calls

    asyncio.run(run())


@pytest.mark.parametrize("boundary", ["before-call", "final-admission"])
def test_expired_original_custody_cannot_return_correspondence(
    scenario, connections, monkeypatch, boundary
):
    from ai_support.artifact_destinations import current_review

    s = scenario

    async def run():
        await initial_import(s, connections)
        async with opened(s.trial, s.root, connections) as (owner, values):
            await prepare(s, owner, values)
            before = unchanged(s.trial, s.root)
            calls = len(s.trial.journal.review.calls)
            actual_capture = current_review._Admission.capture
            captures = 0

            def shorten_custody():
                # Declared shortened-lifetime fault on this concrete owner only.
                # Preserve the real monotonic clock and every product custody check.
                owner._expires = min(owner._expires, datetime.now(UTC) - timedelta(microseconds=1))

            def capture_then_expire(*args, **kwargs):
                nonlocal captures
                result = actual_capture(*args, **kwargs)
                captures += 1
                assert captures <= 2
                if captures == 2:
                    assert owner._opened_connection.info.transaction_status.name == "IDLE"
                    shorten_custody()
                return result

            with monkeypatch.context() as schedule:
                if boundary == "before-call":
                    shorten_custody()
                else:
                    schedule.setattr(
                        current_review._Admission, "capture", staticmethod(capture_then_expire)
                    )
                with pytest.raises(ConfigurationDatabaseError):
                    await owner.observe_current_artifact_destination_review(**s.arguments)
            assert captures == (0 if boundary == "before-call" else 2)
            assert not owner._workers
            assert unchanged(s.trial, s.root) == before
            assert len(s.trial.journal.review.calls) == calls

    asyncio.run(run())
