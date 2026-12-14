"""Current repository correspondence through genuine original custody.

Execute with --assert=plain and the declared ordinary migration wheel. HTTP
drafts, compiler, evidence retention and desired import are product workflows;
signing, provider advancement, SQL faults and lock barriers are fixture setup.
"""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from psycopg.errors import LockNotAvailable
from starlette.exceptions import HTTPException
from tests.fixtures.configuration_change_drafts import unchanged
from tests.fixtures.configuration_change_reviews import assert_only_tables
from tests.fixtures.configuration_import import ImportPeer
from tests.fixtures.current_repository_review import (
    assert_observation,
    compile_review,
    import_review,
    protocol_view,
    request_arguments,
    reserve_repository,
    stage_review,
)
from tests.integration.backend import test_credential_connections as credentials
from tests.integration.backend import test_native_profile_disablement as disablement
from tests.integration.backend import test_native_profiles as profiles
from tests.integration.backend import test_repository_bindings as repositories
from tests.integration.backend.test_connection_disconnection import disconnect
from tests.integration.test_configuration_database import admin, opened, provision
from tests.integration.test_configuration_database import connections as connections_fixture
from tests.integration.test_configuration_database import (
    current_package_resources as current_package_resources,
)
from tests.integration.test_configuration_database import objects as objects
from tests.integration.test_configuration_database import package_resources as package_resources
from tests.integration.test_configuration_database import verifier as verifier
from tests.integration.test_current_connection_review import refresh_arrivals, wait_owned_lock
from tests.integration.test_current_native_connection_review import (
    assert_http_effects,
    declared_role_removal,
)
from tests.integration.test_current_native_connection_review import trial as trial
from tests.integration.test_current_native_review import (
    import_desired,
    observe_cancellation,
    review_protocol,
    wait_blocked,
)

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control.configuration_database import ConfigurationDatabaseError
from ai_support.domain import COOKIE
from ai_support.security import digest as session_digest

pytestmark = pytest.mark.local_network
connections = connections_fixture


@pytest.fixture
def scenario(trial, monkeypatch, request):
    peer = ImportPeer(trial, monkeypatch)
    root = provision(trial)
    options = getattr(request, "param", {})
    original = trial.journal.original
    with review_protocol(
        trial.database,
        environment_id=original.expected_environment_id,
        reverse_repository_ids=options.get("reverse_ids", False),
    ) as protocol:
        resources = reserve_repository(
            protocol,
            original,
            provider=options.get("provider", True),
            reverse_ids=options.get("reverse_ids", False),
        )
        yield SimpleNamespace(
            trial=trial,
            peer=peer,
            root=root,
            protocol=protocol,
            resources=resources,
            arguments=request_arguments(protocol, resources),
        )


async def initial_import(s, connections):
    async with opened(s.trial, s.root, connections) as (owner, values):
        result = await import_desired(s.trial, s.peer, owner, values)
        assert result.record["desired_revision"]["generation"] == 1
        s.compiled = await compile_review(s, owner)


async def prepare(s, owner, values):
    # The observing original is already open before controlled source advancement.
    await stage_review(s)
    await import_review(s, owner, values)


async def refused(s, owner, *, arguments=None, status=None):
    before = unchanged(s.trial, s.root)
    calls = len(s.trial.journal.review.calls)
    with pytest.raises(ConfigurationDatabaseError if status is None else HTTPException) as denied:
        await owner.observe_current_repository_review(**{**s.arguments, **(arguments or {})})
    if status is not None:
        assert denied.value.status_code == status
    else:
        assert type(denied.value) is ConfigurationDatabaseError
    assert unchanged(s.trial, s.root) == before
    assert len(s.trial.journal.review.calls) == calls


@pytest.mark.parametrize("scenario", [{"provider": False}, {"provider": True}], indirect=True)
def test_current_repository_correspondence_is_private_and_inert(scenario, connections):
    s = scenario

    async def run():
        await initial_import(s, connections)
        async with opened(s.trial, s.root, connections) as (owner, values):
            await prepare(s, owner, values)
            before = unchanged(s.trial, s.root)
            calls = len(s.trial.journal.review.calls)
            result = await owner.observe_current_repository_review(**s.arguments)
            assert_observation(s, result)
            assert unchanged(s.trial, s.root) == before
            assert len(s.trial.journal.review.calls) == calls
            assert s.resources.repository["state"] == "draft"
            assert s.resources.repository["configuration_review_evidence_ref"] is None
            for role in ("transport", "provider"):
                reservation = getattr(s.resources, role)
                if reservation is None:
                    assert result.document[role] is None
                    continue
                assert reservation.record["approved_configuration_digest"] is None
                assert reservation.record["credential_ref"] is None
                assert reservation.native_profile["state"] == "draft"
                assert reservation.native_profile["configuration_review_evidence_ref"] is None
                assert reservation.native_profile["qualification_evidence_ref"] is None

    asyncio.run(run())


@pytest.mark.parametrize(
    "field",
    ["connection_id", "provider_api_connection_id", "repository_resource_id", "allowed_refs"],
)
def test_each_repository_configuration_field_is_exact(scenario, connections, field):
    s = scenario

    async def run():
        await initial_import(s, connections)
        async with opened(s.trial, s.root, connections) as (owner, values):
            await prepare(s, owner, values)
            changes = {
                "connection_id": s.resources.provider.record["connection_id"],
                "provider_api_connection_id": s.resources.transport.record["connection_id"],
                "repository_resource_id": "different-declared-repository",
                "allowed_refs": ["refs/heads/different-review"],
            }
            await refused(
                s,
                owner,
                arguments={
                    "raw_repository_binding_create": canonical_json(
                        {**s.resources.configuration, field: changes[field]}
                    )
                },
            )

    asyncio.run(run())


@pytest.mark.parametrize("scenario", [{"provider": False}], indirect=True)
def test_absent_provider_rejects_an_invented_provider_group(scenario, connections):
    s = scenario

    async def run():
        await initial_import(s, connections)
        async with opened(s.trial, s.root, connections) as (owner, values):
            await prepare(s, owner, values)
            await refused(
                s,
                owner,
                arguments={
                    "provider_integration_profile_id": s.arguments[
                        "transport_integration_profile_id"
                    ],
                    "raw_provider_native_profile_create": s.arguments[
                        "raw_transport_native_profile_create"
                    ],
                    "raw_provider_connection_enrollment": s.arguments[
                        "raw_transport_connection_enrollment"
                    ],
                },
            )

    asyncio.run(run())


@pytest.mark.parametrize(
    "fault",
    [
        "provider_integration_profile_id",
        "raw_provider_native_profile_create",
        "raw_provider_connection_enrollment",
        "role",
        "scope",
        "expected_desired_generation",
        "configuration_review_evidence_id",
        "expected_reviewed_configuration_digest",
    ],
)
def test_provider_group_role_scope_and_review_must_match(scenario, connections, fault):
    s = scenario

    async def run():
        await initial_import(s, connections)
        async with opened(s.trial, s.root, connections) as (owner, values):
            await prepare(s, owner, values)
            if fault in (
                "provider_integration_profile_id",
                "raw_provider_native_profile_create",
                "raw_provider_connection_enrollment",
            ):
                arguments = {fault: None}
            elif fault == "role":
                # A real git profile cannot substitute for the provider role.
                arguments = {
                    "provider_integration_profile_id": s.arguments[
                        "transport_integration_profile_id"
                    ],
                    "raw_provider_native_profile_create": s.arguments[
                        "raw_transport_native_profile_create"
                    ],
                }
            elif fault == "scope":
                arguments = {
                    "raw_provider_native_profile_create": canonical_json(
                        {
                            **s.resources.provider.configuration,
                            "environment_id": "foreign-environment",
                        }
                    )
                }
            else:
                command = strict_json(s.arguments["raw_provider_connection_enrollment"])
                changes = {
                    "expected_desired_generation": command["expected_desired_generation"] + 1,
                    "configuration_review_evidence_id": "different-project-review",
                    "expected_reviewed_configuration_digest": "0" * 64,
                }
                arguments = {
                    "raw_provider_connection_enrollment": canonical_json(
                        {**command, fault: changes[fault]}
                    )
                }
            await refused(s, owner, arguments=arguments)

    asyncio.run(run())


@pytest.mark.parametrize(
    "key", ["repository_id", "transport_integration_profile_id", "provider_integration_profile_id"]
)
def test_missing_scoped_repository_or_native_profile_is_undisclosed(scenario, connections, key):
    s = scenario

    async def run():
        await initial_import(s, connections)
        async with opened(s.trial, s.root, connections) as (owner, values):
            await prepare(s, owner, values)
            await refused(s, owner, arguments={key: "absent-resource"}, status=404)

    asyncio.run(run())


def mutation_details(s, role, mutation):
    if role == "repository":
        value = dict(s.resources.configuration)
        if mutation == "revise":
            value["allowed_refs"] = ["refs/heads/successor"]
        return SimpleNamespace(
            table="repository_heads",
            key="repository_id",
            identity=s.resources.repository["repository_id"],
            call=lambda: repositories.revise(
                protocol_view(s.protocol, "repositories"), s.resources.repository, value
            ),
            added="repository_revisions",
            updated={"repository_heads"},
            status=200,
            refusal=None,
        )
    reservation = getattr(s.resources, role)
    if mutation == "disconnect":
        return SimpleNamespace(
            table="credential_connections",
            key="connection_id",
            identity=reservation.record["connection_id"],
            call=lambda: disconnect(protocol_view(s.protocol, "connections"), reservation.record),
            added="connection_disconnections",
            updated=set(),
            status=202,
            refusal=409,
        )
    protocol = protocol_view(s.protocol, "native-integration-profiles")

    def call():
        if mutation == "disable":
            return disablement.disable(protocol, reservation.native_profile)
        return profiles.revise(
            protocol,
            reservation.native_profile,
            {
                **reservation.configuration,
                "deadline_seconds": reservation.configuration["deadline_seconds"] + 1,
            },
        )

    return SimpleNamespace(
        table="native_profile_heads",
        key="profile_id",
        identity=reservation.native_profile["profile_id"],
        call=call,
        added="native_profile_disablements"
        if mutation == "disable"
        else "native_profile_revisions",
        updated=set() if mutation == "disable" else {"native_profile_heads"},
        status=202 if mutation == "disable" else 200,
        refusal=409 if mutation == "disable" else None,
    )


async def wait_writer(s, task, table):
    deadline = time.monotonic() + 5
    while True:
        rows = s.trial.database.observe(
            "SELECT pid FROM pg_stat_activity WHERE datname=current_database() AND state='active' "
            "AND wait_event_type='Lock' AND cardinality(pg_blocking_pids(pid))>0 AND query LIKE %s",
            (f"%FROM aep.{table}%FOR UPDATE",),
        )
        if rows:
            assert len(rows) == 1
            return rows[0][0]
        if task.done():
            await task
            pytest.fail("Product writer returned before the declared row wait")
        assert time.monotonic() < deadline
        await asyncio.sleep(0.01)


def assert_exact_head_change(s, change, response, before, after):
    """Only the selected HTTP revision may advance an existing scoped head."""
    for table in change.updated:
        expected = [strict_json(row[0].encode()) for row in before["all_application_rows"][table]]
        actual = [strict_json(row[0].encode()) for row in after["all_application_rows"][table]]
        selected = [
            row
            for row in expected
            if row["tenant_id"] == s.protocol.tenant
            and row["application_project_id"] == s.protocol.project
            and row[change.key] == change.identity
        ]
        assert len(selected) == 1
        record = response.json()
        assert record[change.key] == change.identity
        assert record["environment_id"] == selected[0]["environment_id"]
        assert record["revision"] == selected[0]["revision"] + 1
        selected[0]["revision"] = record["revision"]
        assert sorted(actual, key=canonical_json) == sorted(expected, key=canonical_json)


@pytest.mark.parametrize(
    "role,mutation",
    [
        ("repository", "revise"),
        ("repository", "identical-revision"),
        ("transport", "revise"),
        ("provider", "revise"),
        ("transport", "disable"),
        ("provider", "disable"),
        ("transport", "disconnect"),
        ("provider", "disconnect"),
    ],
)
@pytest.mark.parametrize("writer_first", [True, False], ids=["writer-first", "observe-first"])
def test_repository_and_each_role_serialize_current_heads_and_fences(
    scenario, connections, monkeypatch, role, mutation, writer_first
):
    s = scenario
    change = mutation_details(s, role, mutation)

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
                # Table/key are fixed test-matrix constants; identities remain bound values.
                blocker.execute(
                    f"SELECT 1 FROM aep.{change.table} WHERE {change.key}=%s FOR UPDATE",
                    (change.identity,),
                )
                tasks = {
                    False: asyncio.create_task(
                        owner.observe_current_repository_review(**s.arguments)
                    )
                }
                try:
                    await asyncio.wait_for(arrivals.arrived[0].wait(), 30)
                    blocking_pid = blocker.info.backend_pid
                    for writing in (writer_first, not writer_first):
                        if writing:
                            tasks[True] = asyncio.create_task(asyncio.to_thread(change.call))
                            blocking_pid = await wait_writer(s, tasks[True], change.table)
                        else:
                            arrivals.release[0].set()
                            await wait_owned_lock(
                                s,
                                tasks[False],
                                owner._opened_connection.info.backend_pid,
                                query=f"%{change.table}%FOR SHARE",
                                blocker_pid=blocking_pid,
                            )
                    blocker.rollback()
                    results = await asyncio.gather(*tasks.values(), return_exceptions=True)
                finally:
                    arrivals.release[0].set()
                    blocker.rollback()
                    await asyncio.gather(*tasks.values(), return_exceptions=True)
            by_writer = dict(zip(tasks, results, strict=True))
            response, observed = by_writer[True], by_writer[False]
            assert response.status_code == change.status
            if writer_first:
                if change.refusal:
                    assert (
                        isinstance(observed, HTTPException)
                        and observed.status_code == change.refusal
                    )
                else:
                    assert type(observed) is ConfigurationDatabaseError
            else:
                assert_observation(s, observed)
                # A released observation grants no continuing current-head authority.
                await refused(s, owner, status=change.refusal)
            after = unchanged(s.trial, s.root)
            assert_http_effects(
                before,
                after,
                added={"idempotency_requests", "access_audit", "access_outbox", change.added},
                updated=change.updated,
            )
            assert_exact_head_change(s, change, response, before, after)
            assert (
                before["all_application_rows"]["project_configuration_evidence"]
                == after["all_application_rows"]["project_configuration_evidence"]
            )
            for table in (
                "repository_revisions",
                "native_profile_revisions",
                "credential_connections",
            ):
                assert all(
                    row in after["all_application_rows"][table]
                    for row in before["all_application_rows"][table]
                )
            if role == "repository":
                assert response.json()["revision"] == s.resources.repository["revision"] + 1
                if mutation == "identical-revision":
                    assert (
                        response.json()["configuration_digest"]
                        == s.resources.repository["configuration_digest"]
                    )
            assert len(s.trial.journal.review.calls) == calls

    asyncio.run(run())


@pytest.mark.parametrize("scenario", [{"provider": True, "reverse_ids": True}], indirect=True)
def test_reverse_role_ids_lock_all_native_heads_then_reservations_in_sorted_order(
    scenario, connections
):
    s = scenario
    lower, higher = s.resources.provider, s.resources.transport

    def probe(table, key, identity, *, held=False):
        with admin(s.trial) as connection:
            if held:
                with pytest.raises(LockNotAvailable):
                    connection.execute(
                        f"SELECT 1 FROM aep.{table} WHERE {key}=%s FOR UPDATE NOWAIT", (identity,)
                    )
            else:
                assert connection.execute(
                    f"SELECT 1 FROM aep.{table} WHERE {key}=%s FOR UPDATE NOWAIT", (identity,)
                ).fetchone() == (1,)
            connection.rollback()

    async def run():
        await initial_import(s, connections)
        async with opened(s.trial, s.root, connections) as (owner, values):
            await prepare(s, owner, values)
            before = unchanged(s.trial, s.root)
            calls = len(s.trial.journal.review.calls)
            with admin(s.trial) as native_blocker, admin(s.trial) as connection_blocker:
                native_blocker.execute(
                    "SELECT 1 FROM aep.native_profile_heads WHERE profile_id=%s FOR UPDATE",
                    (lower.native_profile["profile_id"],),
                )
                connection_blocker.execute(
                    "SELECT 1 FROM aep.credential_connections WHERE connection_id=%s FOR UPDATE",
                    (lower.record["connection_id"],),
                )
                task = asyncio.create_task(owner.observe_current_repository_review(**s.arguments))
                try:
                    await wait_blocked(
                        s.trial,
                        task,
                        owner._opened_connection.info.backend_pid,
                        native_blocker,
                        "%native_profile_heads%FOR SHARE",
                    )
                    # Declared lock probes run only while the observer is blocked
                    # on the lower identity. They cannot advance its workflow.
                    probe("native_profile_heads", "profile_id", higher.native_profile["profile_id"])
                    native_blocker.rollback()
                    await wait_blocked(
                        s.trial,
                        task,
                        owner._opened_connection.info.backend_pid,
                        connection_blocker,
                        "%credential_connections%FOR SHARE",
                    )
                    for reservation in (lower, higher):
                        probe(
                            "native_profile_heads",
                            "profile_id",
                            reservation.native_profile["profile_id"],
                            held=True,
                        )
                    probe("credential_connections", "connection_id", higher.record["connection_id"])
                    connection_blocker.rollback()
                    result = await task
                finally:
                    native_blocker.rollback()
                    connection_blocker.rollback()
                    await asyncio.gather(task, return_exceptions=True)
            assert_observation(s, result)
            assert unchanged(s.trial, s.root) == before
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
                    task = asyncio.create_task(owner.observe_current_repository_review(**arguments))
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


def test_original_custody_expires_across_actual_evidence_wait(
    scenario, connections, monkeypatch, record_property
):
    """Use real frozen custody deadlines; scheduling never extends their lifetime."""
    s = scenario

    async def run():
        await initial_import(s, connections)
        before = None
        completed = False

        async def exercise():
            nonlocal before, completed
            async with opened(s.trial, s.root, connections) as (owner, values):
                await prepare(s, owner, values)
                before = unchanged(s.trial, s.root)
                calls = len(s.trial.journal.review.calls)
                with (
                    admin(s.trial) as blocker,
                    refresh_arrivals(monkeypatch, (owner,), (1,)) as arrivals,
                ):
                    blocker.execute(
                        "LOCK TABLE aep.project_configuration_evidence IN ACCESS EXCLUSIVE MODE"
                    )
                    frozen = (
                        owner._end,
                        owner._expires,
                        owner._lineage.journal.target.expires_at,
                    )

                    def remaining():
                        return min(
                            frozen[0] - time.monotonic(),
                            (frozen[1] - datetime.now(UTC)).total_seconds(),
                            (frozen[2] - datetime.now(UTC)).total_seconds(),
                        )

                    task = asyncio.create_task(
                        owner.observe_current_repository_review(**s.arguments)
                    )
                    try:
                        await asyncio.wait_for(arrivals.arrived[0].wait(), 30)
                        budgets = {
                            "owner-monotonic": frozen[0] - time.monotonic(),
                            "owner-wall": (frozen[1] - datetime.now(UTC)).total_seconds(),
                            "original-target": (frozen[2] - datetime.now(UTC)).total_seconds(),
                        }
                        record_property(
                            "earliest_original_custody_boundary", min(budgets, key=budgets.get)
                        )
                        assert remaining() > 1.25
                        # Wait before SQL rather than extending the two-second
                        # lock timeout or blocking a transaction for a minute.
                        await asyncio.sleep(remaining() - 1.25)
                        assert not task.done() and remaining() > 0
                        arrivals.release[0].set()
                        await wait_blocked(
                            s.trial,
                            task,
                            owner._opened_connection.info.backend_pid,
                            blocker,
                            "%project_configuration_evidence%",
                        )
                        assert remaining() > 0
                        await asyncio.sleep(remaining() + 0.05)
                        assert remaining() <= 0
                        assert frozen == (
                            owner._end,
                            owner._expires,
                            owner._lineage.journal.target.expires_at,
                        )
                        blocker.rollback()
                        with pytest.raises(ConfigurationDatabaseError) as denied:
                            await asyncio.wait_for(asyncio.shield(task), 10)
                        assert denied.type is ConfigurationDatabaseError
                        assert not owner._workers
                    finally:
                        arrivals.release[0].set()
                        blocker.rollback()
                        await asyncio.gather(task, return_exceptions=True)
                assert unchanged(s.trial, s.root) == before
                assert len(s.trial.journal.review.calls) == calls
                completed = True

        try:
            await exercise()
        except ConfigurationDatabaseError:
            # Outer borrowed custody may also report the same real expiration.
            # The inner refusal and cleanup checks must already have completed.
            assert completed
        assert completed
        assert_only_tables(before, unchanged(s.trial, s.root))

    asyncio.run(run())


def test_final_admission_rechecks_after_original_transaction(scenario, connections, monkeypatch):
    from ai_support.repositories import current_review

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
                    await owner.observe_current_repository_review(**s.arguments)
            assert denied.value.status_code == 403
            assert captures == 2
            assert unchanged(s.trial, s.root) == before
            assert len(s.trial.journal.review.calls) == calls

    asyncio.run(run())
