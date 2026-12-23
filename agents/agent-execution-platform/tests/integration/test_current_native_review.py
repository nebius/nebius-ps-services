"""Current-base review on actual original custody and product-created draft history.

Run --assert=plain. Identity/role setup and controlled infrastructure peers are
declared fixtures. Product login, projects, drafts, original installation and
desired import perform their own transitions. Protected snapshots stay in memory.
"""

from __future__ import annotations

import asyncio
import time
from contextlib import contextmanager

import pytest
from starlette.exceptions import HTTPException
from tests.fixtures.configuration_import import ImportPeer
from tests.integration.backend import test_artifact_destinations as destinations
from tests.integration.backend import test_credential_connections as credentials
from tests.integration.backend import test_native_profiles as profiles
from tests.integration.backend import test_native_review_compilation as historical
from tests.integration.backend import test_repository_bindings as repositories
from tests.integration.backend.test_bounded_review_admission import settings as pool_settings
from tests.integration.test_configuration_database import admin, opened, provision
from tests.integration.test_configuration_database import connections as connections
from tests.integration.test_configuration_database import (
    current_package_resources as current_package_resources,
)
from tests.integration.test_configuration_database import objects as objects
from tests.integration.test_configuration_database import package_resources as package_resources
from tests.integration.test_configuration_database import trial as trial
from tests.integration.test_configuration_database import verifier as verifier
from tests.integration.test_configuration_import import desired_state
from tests.integration.test_original_journal_observation import snapshot
from tests.unit.test_configuration_native_resources import selection

from ai_support.contracts import strict_json
from ai_support.deployment_control.configuration_database import ConfigurationDatabaseError
from ai_support.deployment_control.configuration_inputs import PublicationError, digest
from ai_support.deployment_control.coordination import coordination
from ai_support.domain import COOKIE
from ai_support.local_operators.installation import lock_platform
from ai_support.security import digest as session_digest

pytestmark = pytest.mark.local_network


@contextmanager
def review_protocol(database, *, environment_id, reverse_repository_ids=False):
    with (
        credentials.prepared_connection_protocol(
            database, environment_id=environment_id, reverse_repository_ids=reverse_repository_ids
        ) as protocol,
        historical.runtime_pool(protocol) as pool,
    ):
        protocol.review_pool = pool
        yield protocol


def draft_history(protocol, environment):
    protocol.connection_base = protocol.base
    project = f"/v1/tenants/{protocol.tenant}/projects/{protocol.project}"
    protocol.base = project + "/native-integration-profiles"
    value = profiles.configuration(environment_id=environment)
    response = profiles.create(protocol, value)
    assert response.status_code == 201
    native = response.json()
    assert profiles.revise(protocol, native, {**value, "deadline_seconds": 30}).status_code == 200
    records = [("native_integration_profile", "profile_id", native, value)]
    for collection, module, kind, key in (
        ("repositories", repositories, "repository_binding", "repository_id"),
        ("artifact-destinations", destinations, "artifact_destination", "destination_id"),
    ):
        protocol.base = project + "/" + collection
        connection = module.reserve(protocol, environment_id=environment)
        value = module.configuration(connection)
        response = module.create(protocol, value)
        assert response.status_code == 201
        record = response.json()
        successor = (
            {**value, "allowed_refs": ["refs/heads/review"]}
            if module is repositories
            else {**value, "visibility": "public"}
        )
        assert module.revise(protocol, record, successor).status_code == 200
        assert module.disconnect(protocol, connection).status_code == 202
        records.append((kind, key, record, value))
    bindings = [
        {
            "tenant_id": protocol.tenant,
            "application_project_id": protocol.project,
            "environment_id": environment,
            "resource_kind": kind,
            "resource_id": record[key],
            "revision": record["revision"],
            "configuration_digest": record["configuration_digest"],
        }
        for kind, key, record, value in records
    ]
    domain, request, _ = historical.invocation(protocol, pool=protocol.review_pool)
    arguments = dict(
        domain=domain,
        request=request,
        tenant_id=protocol.tenant,
        application_project_id=protocol.project,
        expected_desired_generation=1,
        raw_capability_selection=selection(bindings),
    )
    return arguments, bindings, {kind: value for kind, key, record, value in records}


async def import_desired(trial, peer, owner, values):
    path = peer.intent_file(values["private_directory"])
    async with coordination(trial.journal.target.runtime, path) as coordinator:
        acquired = await coordinator.acquire()
        assert acquired.state == "prepared"
        result = await owner.import_configuration(**peer.arguments(coordinator))
        await coordinator.release()
        return result


def unchanged(trial, root, protocol):
    return snapshot(trial, root), historical.snapshot(protocol), desired_state(trial)


async def wait_blocked(trial, task, pid, blocker, query="%"):
    deadline = time.monotonic() + 30
    while not trial.database.observe(
        "SELECT 1 FROM pg_stat_activity WHERE pid=%s AND wait_event_type='Lock' "
        "AND %s=ANY(pg_blocking_pids(pid)) AND query LIKE %s",
        (pid, blocker.info.backend_pid, query),
    ):
        if task.done():
            await task
            pytest.fail("Operation returned before the declared contention point")
        assert time.monotonic() < deadline
        await asyncio.sleep(0.01)


async def observe_cancellation(owner, values, task, *, task_cancel=False):
    workers = tuple(owner._workers)
    assert len(workers) == 1 and not workers[0].done()
    if task_cancel:
        task.cancel()
    else:
        values["cancel_event"].set()
    deadline = time.monotonic() + 1
    while not owner._stop.is_set():
        assert not task.done() and time.monotonic() < deadline
        await asyncio.sleep(0.001)
    assert not workers[0].done() and workers[0] in owner._workers
    assert not owner._opened_connection.closed
    return workers[0]


def test_current_original_base_and_exact_mixed_history_are_inert(trial, connections, monkeypatch):
    peer = ImportPeer(trial, monkeypatch)
    root = provision(trial)
    original = trial.journal.original
    environment = original.expected_environment_id
    with review_protocol(trial.database, environment_id=environment) as protocol:
        arguments, bindings, expected = draft_history(protocol, environment)

        async def run():
            async with opened(trial, root, connections) as (owner, values):
                imported = await import_desired(trial, peer, owner, values)
                before = unchanged(trial, root, protocol)
                result = await owner.compile_current_native_review(**arguments)
                assert unchanged(trial, root, protocol) == before
                empty = await owner.compile_current_native_review(
                    **{**arguments, "raw_capability_selection": selection([])}
                )
                assert unchanged(trial, root, protocol) == before
                return imported, result, empty

        imported, result, empty = asyncio.run(run())
        assert result.deployment_id == original.expected_deployment_id
        assert result.scope == (protocol.tenant, protocol.project, environment)
        assert (result.desired_generation, result.head_revision) == (1, 1)
        assert result.import_receipt_sha256 == imported.digest
        assert result.base_configuration_digest == digest(original.raw_payload)
        assert result.base_commit_sha == strict_json(original.raw_revision)["commit_sha"]
        assert result.qualified_for_runtime is result.candidate.qualified_for_runtime is False
        compiled = strict_json(result.candidate.payload_bytes)
        declarations = compiled["spec"].pop("native_resource_reviews")
        base = strict_json(original.raw_payload)
        preserved = base["spec"].pop("native_resource_reviews", [])
        assert compiled == base
        own = [row for row in declarations if row["binding"] in bindings]
        assert len(own) == 3
        assert all(row in declarations for row in preserved)
        for row in own:
            assert row["configuration"] == expected[row["binding"]["resource_kind"]]
        assert empty.candidate.selected_declarations == ()
        empty_payload = strict_json(empty.candidate.payload_bytes)
        if not preserved:
            assert "native_resource_reviews" not in empty_payload["spec"]
        assert empty_payload["spec"].pop("native_resource_reviews", []) == preserved
        assert empty_payload == base


def test_absent_stale_scope_history_and_current_grants_refuse_without_effects(
    trial, connections, monkeypatch
):
    peer = ImportPeer(trial, monkeypatch)
    root = provision(trial)
    environment = trial.journal.original.expected_environment_id
    with review_protocol(trial.database, environment_id=environment) as protocol:
        arguments, bindings, _ = draft_history(protocol, environment)

        async def refuse(arguments, exception=PublicationError, status=None):
            before = unchanged(trial, root, protocol)
            with pytest.raises(exception) as error:
                async with opened(trial, root, connections) as (owner, _):
                    await owner.compile_current_native_review(**arguments)
            if status is not None:
                assert error.value.status_code == status
            elif exception is PublicationError:
                assert str(error.value) == "configuration_publication_rejected"
            assert unchanged(trial, root, protocol) == before

        async def run():
            await refuse(arguments)  # No desired import exists yet.
            async with opened(trial, root, connections) as (owner, values):
                await import_desired(trial, peer, owner, values)
            await refuse({**arguments, "expected_desired_generation": 2})
            domain = arguments["domain"]
            actual = domain.pool.binding
            domain.pool.binding = {**actual, "database_name": "foreign"}
            try:
                await refuse(arguments)
            finally:
                domain.pool.binding = actual
            for field, value, exception, status in (
                ("environment_id", "foreign", ConfigurationDatabaseError, None),
                ("application_project_id", "foreign", ConfigurationDatabaseError, None),
                ("revision", 999, HTTPException, 404),
                ("configuration_digest", "f" * 64, ConfigurationDatabaseError, None),
            ):
                changed = [{**bindings[0], field: value}]
                await refuse(
                    {**arguments, "raw_capability_selection": selection(changed)},
                    exception,
                    status,
                )
            for role in ("integration-administrator", "credential-administrator"):
                credentials.revoke(protocol, role)  # Declared refusal-trial setup.
                try:
                    for selected in (bindings, []):
                        await refuse(
                            {**arguments, "raw_capability_selection": selection(selected)},
                            HTTPException,
                            403,
                        )
                finally:
                    credentials.grant(protocol, role)

        asyncio.run(run())


def test_concurrent_initial_import_and_compile_have_only_safe_base_outcomes(
    trial, connections, monkeypatch
):
    """Concurrent calls, not a deterministic SQL ordering or successor-import proof."""
    peer = ImportPeer(trial, monkeypatch)
    root = provision(trial)
    original = trial.journal.original
    environment = original.expected_environment_id
    with review_protocol(trial.database, environment_id=environment) as protocol:
        arguments, _, _ = draft_history(protocol, environment)

        async def run():
            before = snapshot(trial, root)
            project_before = historical.snapshot(protocol)
            async with (
                opened(trial, root, connections) as (compiler, _),
                opened(trial, root, connections) as (importer, values),
            ):
                path = peer.intent_file(values["private_directory"])
                async with coordination(trial.journal.target.runtime, path) as coordinator:
                    await coordinator.acquire()
                    importing = asyncio.create_task(
                        importer.import_configuration(**peer.arguments(coordinator))
                    )
                    compiling = asyncio.create_task(
                        compiler.compile_current_native_review(**arguments)
                    )
                    imported, result = await asyncio.gather(
                        importing, compiling, return_exceptions=True
                    )
                    await coordinator.release()
                    if isinstance(imported, BaseException):
                        raise imported
                    if isinstance(result, BaseException):
                        assert type(result) is PublicationError
                        assert str(result) == "configuration_publication_rejected"
                    else:
                        assert result.import_receipt_sha256 == imported.digest
                        assert result.desired_generation == result.head_revision == 1
                        assert result.base_configuration_digest == digest(original.raw_payload)
            # A refusal consumes its owner. A fresh original owner must
            # read the actual committed import, regardless of the race winner.
            async with opened(trial, root, connections) as (reader, _):
                result = await reader.compile_current_native_review(**arguments)
                assert result.import_receipt_sha256 == imported.digest
                assert result.desired_generation == result.head_revision == 1
                assert result.base_configuration_digest == digest(original.raw_payload)
                assert result.base_commit_sha == strict_json(original.raw_revision)["commit_sha"]
            assert historical.snapshot(protocol) == project_before
            after = snapshot(trial, root)
            for table in ("configuration_publication_imports", "configuration_publication_heads"):
                assert before["all_application_rows"].pop(table) == []
                assert len(after["all_application_rows"].pop(table)) == 1
            assert after == before

        asyncio.run(run())


@pytest.mark.parametrize(
    "fault", ["integration-administrator", "credential-administrator", "expiry", "cancel"]
)
def test_actual_head_wait_rechecks_authority_and_joins_cancellation(
    trial, connections, monkeypatch, fault
):
    peer = ImportPeer(trial, monkeypatch)
    root = provision(trial)
    original = trial.journal.original
    environment = original.expected_environment_id
    with review_protocol(trial.database, environment_id=environment) as protocol:
        arguments, _, _ = draft_history(protocol, environment)

        async def run():
            async with opened(trial, root, connections) as (owner, values):
                await import_desired(trial, peer, owner, values)
                before = historical.snapshot(protocol), desired_state(trial)
                with admin(trial) as blocker, admin(trial) as platform:
                    blocker.execute(
                        "SELECT revision FROM aep.configuration_publication_heads "
                        "WHERE deployment_id=%s AND environment_id=%s FOR UPDATE",
                        (original.expected_deployment_id, environment),
                    )
                    if fault == "expiry":
                        lock_platform(platform, (original.expected_deployment_id, environment))
                    task = asyncio.create_task(owner.compile_current_native_review(**arguments))
                    try:
                        if fault == "expiry":
                            # Actual admission and schema verification finish first.
                            # Only this exact session is shortened as a declared fault.
                            await wait_blocked(
                                trial, task, owner._opened_connection.info.backend_pid, platform
                            )
                            session_hash = session_digest(arguments["request"].cookies[COOKIE])
                            with protocol.database.connect() as db:
                                credentials.scoped(db, protocol)
                                expires = db.execute(
                                    "UPDATE aep.sessions SET expires_at=clock_timestamp()+interval '1.4 seconds' "
                                    "WHERE tenant_id=%s AND session_hash=%s RETURNING expires_at",
                                    (protocol.tenant, session_hash),
                                ).fetchone()[0]
                                db.execute(
                                    "UPDATE aep.session_activity SET idle_expires_at=%s "
                                    "WHERE tenant_id=%s AND session_hash=%s",
                                    (expires, protocol.tenant, session_hash),
                                )
                            before = historical.snapshot(protocol), desired_state(trial)
                            platform.rollback()
                        await wait_blocked(
                            trial,
                            task,
                            owner._opened_connection.info.backend_pid,
                            blocker,
                            "%configuration_publication_heads%",
                        )
                        if fault.endswith("administrator"):
                            credentials.revoke(protocol, fault)  # Declared concurrent revocation.
                        elif fault == "expiry":
                            remaining = trial.database.observe(
                                "SELECT greatest(0,extract(epoch FROM (%s::timestamptz-clock_timestamp())))",
                                (expires,),
                            )[0][0]
                            assert 0 < remaining < 1.4
                            await asyncio.sleep(float(remaining) + 0.05)
                        else:
                            worker = await observe_cancellation(
                                owner, values, task, task_cancel=True
                            )
                            assert trial.database.observe(
                                "SELECT 1 FROM pg_stat_activity WHERE pid=%s "
                                "AND wait_event_type='Lock' AND %s=ANY(pg_blocking_pids(pid))",
                                (
                                    owner._opened_connection.info.backend_pid,
                                    blocker.info.backend_pid,
                                ),
                            ) == [(1,)]
                        if fault == "cancel":
                            # Keep the head blocked until the product joins its
                            # SQL worker; fixture unlock must not perform cleanup.
                            with pytest.raises(asyncio.CancelledError):
                                await asyncio.wait_for(asyncio.shield(task), 10)
                            assert worker.done() and not owner._workers
                        else:
                            blocker.rollback()
                            with pytest.raises(HTTPException) as error:
                                await asyncio.wait_for(asyncio.shield(task), 10)
                            assert error.value.status_code == (401 if fault == "expiry" else 403)
                    finally:
                        await asyncio.gather(task, return_exceptions=True)
                    assert (historical.snapshot(protocol), desired_state(trial)) == before

        asyncio.run(run())


@pytest.mark.parametrize("fault", ["timeout", "event-cancel", "task-cancel"])
def test_runtime_admission_lock_is_bounded_and_cancellation_joins(
    trial, connections, monkeypatch, fault
):
    ImportPeer(trial, monkeypatch)
    root = provision(trial)
    environment = trial.journal.original.expected_environment_id
    with review_protocol(trial.database, environment_id=environment) as protocol:
        arguments, _, _ = draft_history(protocol, environment)
        with protocol.review_pool.connection() as connection:
            before_settings = pool_settings(connection)

        async def run():
            before = unchanged(trial, root, protocol)
            verified_before_unlock = False

            async def exercise():
                nonlocal verified_before_unlock
                async with opened(trial, root, connections) as (owner, values):
                    with protocol.database.connect() as blocker:
                        credentials.scoped(blocker, protocol)
                        locked = blocker.execute(
                            "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR UPDATE",
                            (protocol.tenant,),
                        ).fetchall()
                        assert locked == [(protocol.tenant,)]
                        task = asyncio.create_task(owner.compile_current_native_review(**arguments))
                        try:
                            await wait_blocked(
                                trial, task, before_settings[0], blocker, "%aep.tenants%FOR SHARE%"
                            )
                            if fault.endswith("cancel"):
                                worker = await observe_cancellation(
                                    owner, values, task, task_cancel=fault == "task-cancel"
                                )
                                assert trial.database.observe(
                                    "SELECT 1 FROM pg_stat_activity WHERE pid=%s "
                                    "AND wait_event_type='Lock' AND %s=ANY(pg_blocking_pids(pid))",
                                    (before_settings[0], blocker.info.backend_pid),
                                ) == [(1,)]
                            else:
                                (worker,) = tuple(owner._workers)
                            expected = (
                                asyncio.CancelledError
                                if fault == "task-cancel"
                                else ConfigurationDatabaseError
                            )
                            with pytest.raises(expected):
                                await asyncio.wait_for(asyncio.shield(task), 5)
                            assert worker.done() and not owner._workers
                            # Keep the actual tenant blocker held through cleanup and
                            # a fresh transaction on the identical pooled backend.
                            with protocol.review_pool.connection() as connection:
                                assert pool_settings(connection) == before_settings
                            verified_before_unlock = True
                        finally:
                            blocker.rollback()
                            await asyncio.gather(task, return_exceptions=True)

            if fault == "event-cancel":
                # The shared event also cancels the outer borrowed custody. Its
                # terminal error remains observable after the operation is joined.
                with pytest.raises(ConfigurationDatabaseError) as error:
                    await exercise()
                assert error.type is ConfigurationDatabaseError
            else:
                await exercise()
            assert verified_before_unlock
            assert unchanged(trial, root, protocol) == before

        asyncio.run(run())
