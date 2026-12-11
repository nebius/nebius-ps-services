"""Genuine current native correspondence; execute with --assert=plain.

HTTP drafts/reservations, the native compiler, signed source, retained evidence
and desired imports perform their own product transitions. Controlled ordering
and declared negative faults confer no provider identity or runtime approval.
"""

from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from starlette.exceptions import HTTPException
from tests.fixtures.configuration_change_drafts import unchanged
from tests.fixtures.configuration_change_reviews import assert_only_tables
from tests.fixtures.configuration_import import ImportPeer
from tests.fixtures.current_native_connection_review import (
    advance_desired,
    assert_observation,
    compile_review,
    import_review,
    opened_pair,
    request_arguments,
    reserve,
    stage_review,
)
from tests.fixtures.installation_database import (
    observed_database_children,
    original_database_fixture,
)
from tests.integration.backend import test_credential_connections as credentials
from tests.integration.backend import test_native_profile_disablement as disablement
from tests.integration.backend import test_native_profiles as profiles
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
from tests.integration.test_current_native_review import (
    import_desired,
    observe_cancellation,
    review_protocol,
    wait_blocked,
)

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import installation_database
from ai_support.deployment_control.configuration_database import ConfigurationDatabaseError
from ai_support.deployment_control.configuration_inputs import PublicationError
from ai_support.domain import COOKIE
from ai_support.security import digest as session_digest

pytestmark = pytest.mark.local_network
connections = connections_fixture


@pytest.fixture
def trial(tmp_path, monkeypatch, record_property, request):
    wheel_path = os.environ.get("AEP_TEST_MIGRATION_WHEEL")
    if not wheel_path:
        pytest.skip("Explicit ordinary application wheel required")
    wheel = Path(wheel_path).resolve(strict=True).read_bytes()
    tools = request.getfixturevalue("verifier")
    request.getfixturevalue("package_resources")
    storage = request.getfixturevalue("objects")
    record_property(
        "installation_database_product_origin", str(Path(installation_database.__file__).resolve())
    )
    with (
        observed_database_children(monkeypatch),
        original_database_fixture(
            tmp_path,
            storage,
            monkeypatch,
            record_property,
            tools,
            application_wheel=wheel,
            native_review=True,
        ) as value,
    ):
        yield value


@pytest.fixture
def scenario(trial, monkeypatch, request):
    peer = ImportPeer(trial, monkeypatch)
    root = provision(trial)
    original = trial.journal.original
    anonymous, connected, prior_null = getattr(request, "param", (False, True, False))
    with review_protocol(
        trial.database, environment_id=original.expected_environment_id
    ) as protocol:
        reservation = reserve(protocol, original, anonymous=anonymous, connected=connected)
        yield SimpleNamespace(
            trial=trial,
            peer=peer,
            root=root,
            protocol=protocol,
            reservation=reservation,
            arguments=request_arguments(protocol, reservation),
            prior_null=prior_null,
        )


async def initial_import(s, connections):
    async with opened(s.trial, s.root, connections) as (owner, values):
        result = await import_desired(s.trial, s.peer, owner, values)
        assert result.record["desired_revision"]["generation"] == 1
        s.compiled = await compile_review(s, owner)


async def prepare(s, owner, values):
    await stage_review(s, prior_null=s.prior_null)
    await import_review(s, owner, values)


@pytest.mark.parametrize(
    "scenario",
    [
        (False, True, False),
        (True, True, False),
        (False, False, False),
        (True, False, False),
        (False, False, True),
    ],
    ids=[
        "authenticated-connected",
        "anonymous-connected",
        "authenticated-null",
        "anonymous-null",
        "genuine-prior-null",
    ],
    indirect=True,
)
def test_current_native_signed_correspondence_is_private_and_inert(scenario, connections):
    s = scenario

    async def run():
        await initial_import(s, connections)
        # The observing original is open before the fixture advances provider source.
        async with opened(s.trial, s.root, connections) as (owner, values):
            await prepare(s, owner, values)
            before = unchanged(s.trial, s.root)
            calls = len(s.trial.journal.review.calls)
            result = await owner.observe_current_native_profile_review(**s.arguments)
            assert_observation(s, result)
            assert (
                result.document["reviewed_connection_id"]
                == s.reservation.configuration["connection_id"]
            )
            assert result.document["reserved_identity_binding"] == s.reservation.identity_binding
            assert unchanged(s.trial, s.root) == before
            assert len(s.trial.journal.review.calls) == calls
            assert s.reservation.record["approved_configuration_digest"] is None
            assert s.reservation.record["credential_ref"] is None
            assert s.reservation.native_profile["state"] == "draft"
            assert s.reservation.native_profile["configuration_review_evidence_ref"] is None
            assert s.reservation.native_profile["qualification_evidence_ref"] is None
            if s.prior_null:
                assert (
                    strict_json(s.retained.metadata_bytes)["semantic_request"][
                        "prior_desired_commit_sha"
                    ]
                    is None
                )

    asyncio.run(run())


async def rejected(
    s,
    connections,
    *,
    command=None,
    configuration=None,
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
        if role is not None:
            # Declared raw role-assignment fault, not a product revocation workflow.
            credentials.revoke(s.protocol, role)
        before = unchanged(s.trial, s.root)
        calls = len(s.trial.journal.review.calls)
        with pytest.raises(
            error if status is None else HTTPException,
            match="^configuration_publication_rejected$" if error is PublicationError else None,
        ) as denied:
            await owner.observe_current_native_profile_review(**request)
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


@pytest.mark.parametrize("role", ["integration-administrator", "credential-administrator"])
def test_both_current_grants_are_required(scenario, connections, role):
    asyncio.run(rejected(scenario, connections, role=role, status=403))


@pytest.mark.parametrize(
    "field", ["connection_id", "integration_profile_id", "application_project_id"]
)
def test_missing_scope_does_not_disclose_review(scenario, connections, field):
    asyncio.run(rejected(scenario, connections, arguments={field: "absent-resource"}, status=404))


@pytest.mark.parametrize("selection", ["profile", "reservation"])
def test_another_genuine_native_resource_cannot_substitute(scenario, connections, selection):
    s = scenario
    other = reserve(s.protocol, s.trial.journal.original, connected=False)
    if selection == "profile":
        arguments = {
            "integration_profile_id": other.native_profile["profile_id"],
            "raw_native_profile_create": canonical_json(other.configuration),
        }
    else:
        arguments = {"connection_id": other.record["connection_id"]}
    asyncio.run(rejected(s, connections, arguments=arguments))


def assert_http_effects(before, after, *, added, updated=()):
    """Bound HTTP command effects, including only ordinary browser idle renewal."""
    assert_only_tables(before, after, set(added) | set(updated) | {"session_activity"})
    for table in added:
        assert (
            len(after["all_application_rows"][table])
            == len(before["all_application_rows"][table]) + 1
        )
    for table in updated:
        assert len(after["all_application_rows"][table]) == len(
            before["all_application_rows"][table]
        )
        assert after["all_application_rows"][table] != before["all_application_rows"][table]
    left = [
        strict_json(row[0].encode()) for row in before["all_application_rows"]["session_activity"]
    ]
    right = [
        strict_json(row[0].encode()) for row in after["all_application_rows"]["session_activity"]
    ]
    assert len(left) == len(right)
    for old, new in zip(left, right, strict=True):
        assert new.pop("idle_expires_at") >= old.pop("idle_expires_at")
        assert new == old


def connection_protocol(s):
    return SimpleNamespace(
        client=s.protocol.client,
        base=s.protocol.connection_base,
        session=s.protocol.session,
        headers=s.protocol.headers,
    )


def mutate_native(s, mutation):
    if mutation == "revise":
        configuration = {
            **s.reservation.configuration,
            "deadline_seconds": s.reservation.configuration["deadline_seconds"] + 1,
        }
        return profiles.revise(s.protocol, s.reservation.native_profile, configuration)
    return disablement.disable(s.protocol, s.reservation.native_profile)


async def wait_native_writer(s, task):
    deadline = time.monotonic() + 5
    while True:
        rows = s.trial.database.observe(
            "SELECT pid FROM pg_stat_activity WHERE datname=current_database() AND state='active' "
            "AND wait_event_type='Lock' AND cardinality(pg_blocking_pids(pid))>0 "
            "AND query LIKE %s",
            ("%FROM aep.native_profile_heads%FOR UPDATE",),
        )
        if rows:
            assert len(rows) == 1
            return rows[0][0]
        if task.done():
            await task
            pytest.fail("Native writer returned before its declared head wait")
        assert time.monotonic() < deadline
        await asyncio.sleep(0.01)


@pytest.mark.parametrize("mutation", ["revise", "disable"])
@pytest.mark.parametrize("writer_first", [True, False], ids=["writer-first", "observe-first"])
def test_current_native_head_and_disablement_are_serialized(
    scenario, connections, monkeypatch, mutation, writer_first
):
    s = scenario

    async def refused(owner):
        with pytest.raises(
            ConfigurationDatabaseError if mutation == "revise" else HTTPException
        ) as error:
            await owner.observe_current_native_profile_review(**s.arguments)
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
                blocker.execute(
                    "SELECT revision FROM aep.native_profile_heads WHERE profile_id=%s FOR UPDATE",
                    (s.reservation.native_profile["profile_id"],),
                )
                tasks = {
                    False: asyncio.create_task(
                        owner.observe_current_native_profile_review(**s.arguments)
                    )
                }
                try:
                    await asyncio.wait_for(arrivals.arrived[0].wait(), 30)
                    head_blocker_pid = blocker.info.backend_pid
                    for writing in (writer_first, not writer_first):
                        if writing:
                            tasks[True] = asyncio.create_task(
                                asyncio.to_thread(mutate_native, s, mutation)
                            )
                            # Queued writers are immediate blockers for later readers.
                            head_blocker_pid = await wait_native_writer(s, tasks[True])
                        else:
                            arrivals.release[0].set()
                            await wait_owned_lock(
                                s,
                                tasks[False],
                                owner._opened_connection.info.backend_pid,
                                query="%native_profile_heads%FOR SHARE",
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
            assert response.status_code == (200 if mutation == "revise" else 202)
            if writer_first:
                if mutation == "revise":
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
                "native_profile_revisions"
                if mutation == "revise"
                else "native_profile_disablements"
            )
            assert_http_effects(
                before,
                after,
                added=added,
                updated={"native_profile_heads"} if mutation == "revise" else (),
            )
            if mutation == "revise":
                assert response.json()["revision"] == s.reservation.native_profile["revision"] + 1
            else:
                assert (
                    response.json()["expected_revision"] == s.reservation.native_profile["revision"]
                )
            # Signed historical evidence and immutable prior revision remain intact.
            assert (
                before["all_application_rows"]["project_configuration_evidence"]
                == after["all_application_rows"]["project_configuration_evidence"]
            )
            assert all(
                row in after["all_application_rows"]["native_profile_revisions"]
                for row in before["all_application_rows"]["native_profile_revisions"]
            )
            assert len(s.trial.journal.review.calls) == calls

    asyncio.run(run())


def declared_role_removal(s, before, role):
    """Verify the exact negative-fixture DELETE independently of product effects."""
    old = before["all_application_rows"]["role_assignments"]
    expected = []
    removed = []
    for row in old:
        value = strict_json(row[0].encode())
        if (
            value["tenant_id"] == s.protocol.tenant
            and value["application_project_id"] == s.protocol.project
            and value["role_id"] == role
        ):
            removed.append(row)
        else:
            expected.append(row)
    assert len(removed) == 1
    credentials.revoke(s.protocol, role)
    actual = s.trial.database.observe(
        "SELECT row_to_json(t)::text FROM aep.role_assignments t ORDER BY row_to_json(t)::text"
    )
    assert actual == expected
    before["all_application_rows"]["role_assignments"] = expected


def test_final_admission_rechecks_after_original_transaction(scenario, connections, monkeypatch):
    from ai_support.native_profiles import current_connection_review

    s = scenario

    async def run():
        await initial_import(s, connections)
        async with opened(s.trial, s.root, connections) as (owner, values):
            await prepare(s, owner, values)
            before = unchanged(s.trial, s.root)
            calls = len(s.trial.journal.review.calls)
            actual_capture = current_connection_review._Admission.capture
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
                    current_connection_review._Admission,
                    "capture",
                    staticmethod(capture_with_declared_revocation),
                )
                with pytest.raises(HTTPException) as denied:
                    await owner.observe_current_native_profile_review(**s.arguments)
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
                await owner.observe_current_native_profile_review(**s.arguments)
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
                        observer.observe_current_native_profile_review(**s.arguments)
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
                        owner.observe_current_native_profile_review(**s.arguments)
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
            assert_only_tables(before, after, changed | {"session_activity"})
            for table in changed:
                assert (
                    len(after["all_application_rows"][table])
                    == len(before["all_application_rows"][table]) + 1
                )
            # The concurrent HTTP command owns ordinary browser idle renewal.
            left = [
                strict_json(row[0].encode())
                for row in before["all_application_rows"]["session_activity"]
            ]
            right = [
                strict_json(row[0].encode())
                for row in after["all_application_rows"]["session_activity"]
            ]
            assert len(left) == len(right)
            for old, new in zip(left, right, strict=True):
                assert new.pop("idle_expires_at") >= old.pop("idle_expires_at")
                assert new == old
            assert len(s.trial.journal.review.calls) == calls

    asyncio.run(run())


@pytest.mark.parametrize("fault", ["revoke", "expiry", "event-cancel", "task-cancel"])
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
                        owner.observe_current_native_profile_review(**arguments)
                    )
                    try:
                        await wait_blocked(
                            s.trial,
                            task,
                            owner._opened_connection.info.backend_pid,
                            blocker,
                            "%project_configuration_evidence%",
                        )
                        if fault == "revoke":
                            # Raw fixture DELETE, not supported product revocation:
                            # this does not acquire the tenant/session write guards.
                            declared_role_removal(s, before, "credential-administrator")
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
                        if fault in {"revoke", "expiry"}:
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
    from ai_support.native_profiles import current_connection_review as current_review

    s = scenario
    actual_compare = current_review._compare_current_native_profile_review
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
                        current_review, "_compare_current_native_profile_review", observe_comparison
                    )
                    with pytest.raises(
                        PublicationError, match="^configuration_publication_rejected$"
                    ):
                        await owner.observe_current_native_profile_review(**s.arguments)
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
