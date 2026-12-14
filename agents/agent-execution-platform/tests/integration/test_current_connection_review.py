"""Genuine current MCP correspondence; run --assert=plain.

Product reservation/import/retention perform their own transitions. Controlled
peers, signers and declared negative faults are not runtime qualification.
"""

from __future__ import annotations

import asyncio
import os
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from psycopg.types.json import Jsonb
from starlette.exceptions import HTTPException
from tests.fixtures.configuration_change_drafts import unchanged
from tests.fixtures.configuration_change_reviews import assert_only_tables
from tests.fixtures.configuration_import import ImportPeer
from tests.fixtures.current_connection_review import (
    advance_desired,
    assert_observation,
    import_review,
    request_arguments,
    reserve,
    stage_review,
)
from tests.fixtures.installation_database import (
    observed_database_children,
    original_database_fixture,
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
            mcp_review=True,
        ) as value,
    ):
        yield value


@pytest.fixture
def scenario(trial, monkeypatch, request):
    peer = ImportPeer(trial, monkeypatch)
    root = provision(trial)
    original = trial.journal.original
    mode = getattr(request, "param", "authenticated")
    with review_protocol(
        trial.database, environment_id=original.expected_environment_id
    ) as protocol:
        if mode == "oversized-identity":
            # Explicit negative storage fault, never product identity-creation proof.
            record = {
                **protocol.identity,
                "identity_id": "oversized-" + uuid.uuid4().hex,
                "fixture_oversized_field": "x" * (1024**2 + 1),
            }
            with protocol.database.connect() as db:
                credentials.scoped(db, protocol)
                db.execute(
                    "INSERT INTO aep.integration_identities VALUES (%s,%s,%s,%s,%s,sha256(convert_to(%s,'UTF8')))",
                    (
                        protocol.tenant,
                        protocol.project,
                        record["identity_id"],
                        original.expected_environment_id,
                        Jsonb(record),
                        record["identity_id"],
                    ),
                )
            protocol.identity = record
        reservation = reserve(protocol, original, anonymous=mode == "anonymous")
        yield SimpleNamespace(
            trial=trial,
            peer=peer,
            root=root,
            protocol=protocol,
            reservation=reservation,
            arguments=request_arguments(protocol, reservation),
        )


async def initial_import(s, connections):
    async with opened(s.trial, s.root, connections) as (owner, values):
        result = await import_desired(s.trial, s.peer, owner, values)
        assert result.record["desired_revision"]["generation"] == 1


async def prepare(s, owner, values):
    await stage_review(s)
    await import_review(s, owner, values)


@pytest.mark.parametrize("scenario", ["authenticated", "anonymous"], indirect=True)
def test_current_exact_signed_mcp_correspondence_is_private_and_inert(scenario, connections):
    s = scenario

    async def run():
        await initial_import(s, connections)
        async with opened(s.trial, s.root, connections) as (owner, values):
            await prepare(s, owner, values)
            before = unchanged(s.trial, s.root)
            calls = len(s.trial.journal.review.calls)
            result = await owner.observe_current_connection_review(**s.arguments)
            assert_observation(s, result)
            assert unchanged(s.trial, s.root) == before
            assert len(s.trial.journal.review.calls) == calls
            assert s.reservation.record["approved_configuration_digest"] is None
            assert s.reservation.record["credential_ref"] is None

    asyncio.run(run())


async def rejected(
    s,
    connections,
    *,
    command=None,
    arguments=None,
    role=None,
    status=None,
    error=ConfigurationDatabaseError,
):
    """One fresh scenario, one refusal, complete state and provider-call comparison."""
    await initial_import(s, connections)
    async with opened(s.trial, s.root, connections) as (owner, values):
        await prepare(s, owner, values)
        request = {**s.arguments, **(arguments or {})}
        if command is not None:
            request["raw_connection_enrollment"] = canonical_json(
                {
                    **strict_json(request["raw_connection_enrollment"]),
                    **command,
                }
            )
        if role is not None:
            # Explicit raw role-assignment fault, not supported product revocation.
            credentials.revoke(s.protocol, role)
        before = unchanged(s.trial, s.root)
        calls = len(s.trial.journal.review.calls)
        assert status is None or error is ConfigurationDatabaseError
        with pytest.raises(
            error if status is None else HTTPException,
            match="^configuration_publication_rejected$" if error is PublicationError else None,
        ) as denied:
            await owner.observe_current_connection_review(**request)
        if error is PublicationError:
            assert type(denied.value) is PublicationError
        if status is not None:
            assert denied.value.status_code == status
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


@pytest.mark.parametrize("role", ["integration-administrator", "credential-administrator"])
def test_both_current_grants_are_required(scenario, connections, role):
    asyncio.run(rejected(scenario, connections, role=role, status=403))


@pytest.mark.parametrize("field", ["connection_id", "application_project_id"])
def test_missing_scope_does_not_disclose_review(scenario, connections, field):
    asyncio.run(rejected(scenario, connections, arguments={field: "absent-resource"}, status=404))


def test_another_genuine_reservation_cannot_substitute_for_signed_connection(scenario, connections):
    s = scenario
    response = credentials.create(s.protocol, s.reservation.request)
    assert response.status_code == 201
    other = response.json()
    assert other["connection_id"] != s.reservation.record["connection_id"]
    asyncio.run(rejected(s, connections, arguments={"connection_id": other["connection_id"]}))


@pytest.mark.parametrize("scenario", ["oversized-identity"], indirect=True)
def test_oversized_identity_storage_fault_refuses_before_comparison(
    scenario, connections, monkeypatch
):
    from ai_support.credential_connections import current_review

    actual = current_review._compare_current_connection_review
    compared = []

    def observe_comparison(**arguments):
        compared.append(True)
        return actual(**arguments)

    with monkeypatch.context() as observing:
        observing.setattr(current_review, "_compare_current_connection_review", observe_comparison)
        asyncio.run(rejected(scenario, connections, error=PublicationError))
    assert compared == []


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
                await owner.observe_current_connection_review(**s.arguments)
            assert unchanged(s.trial, s.root) == before
            assert len(s.trial.journal.review.calls) == calls

    asyncio.run(run())


@contextmanager
def refresh_arrivals(monkeypatch, owners, refresh_counts):
    """Controlled ordering after real refresh, never deadline-performance proof.

    Every original refresh call returns unchanged. Only the final pre-SQL arrival
    is scheduled; admissions, locks and all custody/SQL deadlines stay intact.
    """
    arrived = [asyncio.Event() for _ in owners]
    release = [asyncio.Event() for _ in owners]
    counts = [0 for _ in owners]
    with monkeypatch.context() as scheduling:
        assert len(owners) == len(refresh_counts)
        for index, owner in enumerate(owners):
            actual = owner._refresh

            def wrapper(actual=actual, index=index):
                async def refresh_then_arrive():
                    assert counts[index] < refresh_counts[index]
                    result = await actual()
                    counts[index] += 1
                    if counts[index] == refresh_counts[index]:
                        arrived[index].set()
                        await release[index].wait()
                    return result

                return refresh_then_arrive

            scheduling.setattr(owner, "_refresh", wrapper())
        try:
            yield SimpleNamespace(arrived=arrived, release=release)
            assert counts == list(refresh_counts)
        finally:
            for gate in release:
                gate.set()


async def wait_owned_lock(s, task, pid, *, query, blocker_pid):
    deadline = time.monotonic() + 30
    while not s.trial.database.observe(
        "SELECT 1 FROM pg_stat_activity WHERE pid=%s AND wait_event_type='Lock' "
        "AND %s=ANY(pg_blocking_pids(pid)) AND query LIKE %s",
        (pid, blocker_pid, query),
    ):
        if task.done():
            await task
            pytest.fail("Owned operation returned before its declared SQL wait")
        assert time.monotonic() < deadline
        await asyncio.sleep(0.01)


@pytest.mark.parametrize("import_first", [True, False], ids=["import-first", "observe-first"])
def test_desired_import_and_observation_have_serialized_base_outcomes(
    scenario, connections, monkeypatch, import_first
):
    s = scenario

    async def run():
        await initial_import(s, connections)
        async with (
            opened(s.trial, s.root, connections) as (observer, _),
            opened(s.trial, s.root, connections) as (importer, values),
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
                        observer.observe_current_connection_review(**s.arguments)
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


async def wait_disconnect_lock(s, task):
    deadline = time.monotonic() + 5
    while True:
        rows = s.trial.database.observe(
            "SELECT pid FROM pg_stat_activity WHERE datname=current_database() AND state='active' "
            "AND wait_event_type='Lock' AND cardinality(pg_blocking_pids(pid))>0 "
            "AND query LIKE %s",
            ("SELECT record FROM aep.credential_connections%FOR UPDATE",),
        )
        if rows:
            assert len(rows) == 1
            return rows[0][0]
        if task.done():
            await task
            pytest.fail("Disconnect returned before the reservation wait")
        assert time.monotonic() < deadline
        await asyncio.sleep(0.01)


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
                        owner.observe_current_connection_review(**s.arguments)
                    )
                }
                try:
                    await asyncio.wait_for(arrivals.arrived[0].wait(), 30)
                    reservation_blocker_pid = blocker.info.backend_pid
                    for disconnecting in (disconnect_first, not disconnect_first):
                        if disconnecting:
                            tasks[True] = asyncio.create_task(
                                asyncio.to_thread(disconnect, s.protocol, s.reservation.record)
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
                    task = asyncio.create_task(owner.observe_current_connection_review(**arguments))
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
                            credentials.revoke(s.protocol, "credential-administrator")
                            before["all_application_rows"]["role_assignments"] = (
                                s.trial.database.observe(
                                    "SELECT row_to_json(t)::text FROM aep.role_assignments t "
                                    "ORDER BY row_to_json(t)::text"
                                )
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
    from ai_support.credential_connections import current_review

    s = scenario
    actual_compare = current_review._compare_current_connection_review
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
                        current_review, "_compare_current_connection_review", observe_comparison
                    )
                    with pytest.raises(
                        PublicationError, match="^configuration_publication_rejected$"
                    ):
                        await owner.observe_current_connection_review(**s.arguments)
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
