"""Real M71/Domain/transaction mechanics, with explicit synthetic originals/TLS.

Rows are provisioned before M67 source guards in fresh schema setup. No catalog,
SQL authorization, Domain resolver or guard is replaced. Synthetic Python
original authentication and peer provenance do not qualify genuine Q startup.
"""

import asyncio
import hashlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import copy_context
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace
from unittest.mock import patch

import psycopg
import pytest
from fastapi import HTTPException
from tests.fixtures import installation_schema_m71 as installation_schema
from tests.fixtures.configuration_accounting import _insert, history
from tests.fixtures.current_source_registration import mechanics_owner, projection
from tests.integration.backend.test_domain_enrollment_forward import OwnedDatabase
from tests.integration.backend.test_resource_control_migration import historical_m69

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.deployment_control import c10_source_guard as guard
from ai_support.deployment_control import controller_authority as product
from ai_support.deployment_control.domain_enrollment import _DomainEnrollmentOwner
from ai_support.deployment_control.inputs import MODEL_PROBE_RELAY_ROLE, Leaf
from ai_support.deployment_control.transport import _PROVENANCE, _Peer
from ai_support.domain import CurrentAuthorityError, Domain

pytestmark = pytest.mark.local_network


def seed(connection):
    connection.execute("SET CONSTRAINTS ALL DEFERRED")
    row = history()[0]
    record, context = strict_json(row["operation_record"]), strict_json(row["operation_context"])
    tenant, project = record["tenant_id"], record["application_project_id"]
    product._scope(connection, (tenant, project, record["operation_id"]))
    now = datetime.now(UTC)
    expiry = now + timedelta(hours=1)
    _insert(
        connection,
        "tenants",
        dict(tenant_id=tenant, slug=tenant, display_name="Fixture", authorization_revision=1),
    )
    _insert(
        connection,
        "access_projects",
        dict(
            tenant_id=tenant,
            application_project_id=project,
            record=dict(authorization_revision=1, status="provisioning"),
        ),
    )
    _insert(
        connection,
        "identity_providers",
        dict(
            tenant_id=tenant,
            identity_provider_id="provider",
            state="active",
            revision=1,
            connection=dict(
                tenant_id=tenant,
                identity_provider_id="provider",
                revision=1,
                issuer="https://issuer.example.invalid",
            ),
            profile={},
            credential_location=None,
        ),
    )
    _insert(
        connection,
        "principals",
        dict(
            tenant_id=tenant,
            principal_id="principal",
            identity_provider_id="provider",
            issuer="https://issuer.example.invalid",
            subject="fixture",
            email="fixture@example.invalid",
            display_name="Fixture",
            access_state="active",
            authorization_revision=1,
        ),
    )
    _insert(
        connection,
        "sessions",
        dict(
            tenant_id=tenant,
            session_hash="a" * 64,
            principal_id="principal",
            identity_provider_id="provider",
            provider_revision=1,
            expires_at=expiry,
            validated_at=now,
            authentication_metadata=dict(
                authorization_revision=1,
                recovery_generation="recovery",
                sensitive_authentication_proof=None,
            ),
        ),
    )
    _insert(
        connection,
        "session_activity",
        dict(tenant_id=tenant, session_hash="a" * 64, idle_expires_at=expiry),
    )
    _insert(
        connection,
        "groups",
        dict(
            tenant_id=tenant,
            group_id="group",
            name="Fixture",
            application_project_id=project,
            revision=1,
        ),
    )
    _insert(
        connection,
        "group_memberships",
        dict(tenant_id=tenant, group_id="group", user_id="principal", revision=1),
    )
    _insert(
        connection,
        "role_assignments",
        dict(
            tenant_id=tenant,
            assignment_id="assignment",
            group_id="group",
            role_id="model-administrator",
            application_project_id=project,
            revision=1,
        ),
    )
    source = context["connection_revision"]
    _insert(connection, "model_connection_revisions", source)
    _insert(
        connection,
        "model_connections",
        dict(
            tenant_id=tenant,
            application_project_id=project,
            connection_id="connection",
            revision=1,
            state="draft",
            blocking_codes=[],
            page_key=hashlib.sha256(b"connection").digest(),
        ),
    )
    candidate = context["project_revision"]
    _insert(
        connection,
        "project_model_revisions",
        {
            name: candidate[name]
            for name in (
                "tenant_id",
                "application_project_id",
                "configuration_id",
                "revision",
                "settings",
                "candidate_digest",
                "source_pins",
                "requires_credentials_manage",
                "connection_id",
                "connection_revision",
            )
        },
    )
    _insert(
        connection,
        "project_model_configurations",
        dict(
            tenant_id=tenant,
            application_project_id=project,
            configuration_id=record["configuration_id"],
            revision=1,
            environment_id="environment",
            state="draft",
            blocking_codes=[],
            page_key=hashlib.sha256(record["configuration_id"].encode()).digest(),
        ),
    )
    _insert(
        connection,
        "project_model_operations",
        dict(
            **{
                key: record[key]
                for key in (
                    "tenant_id",
                    "application_project_id",
                    "configuration_id",
                    "revision",
                    "operation_id",
                    "candidate_digest",
                    "kind",
                    "state",
                )
            },
            principal_id="principal",
            session_hash="a" * 64,
            environment_id="environment",
            context_bytes=canonical_json(context),
            record=record,
        ),
    )
    _insert(
        connection,
        "local_platforms",
        dict(
            deployment_id="deployment",
            environment_id="environment",
            recovery_generation="recovery",
            head_sha256="0" * 64,
        ),
    )
    leaf = Leaf("b" * 64, now - timedelta(minutes=1), now + timedelta(hours=2))
    _insert(
        connection,
        "lifecycle_registrations",
        dict(
            registration_id="relay",
            certificate_sha256=leaf.fingerprint,
            deployment_id="deployment",
            environment_id="environment",
            service_role=MODEL_PROBE_RELAY_ROLE,
            instance_id="relay",
            revision=1,
            certificate_not_before=leaf.not_before,
            certificate_not_after=leaf.not_after,
            registered_at=now,
            expires_at=expiry,
        ),
    )
    connection.execute("SET CONSTRAINTS ALL IMMEDIATE")
    return SimpleNamespace(
        selector=canonical_json(
            {name: record[name] for name in ("tenant_id", "application_project_id", "operation_id")}
        ),
        record=record,
        context=canonical_json(context),
        peer=_Peer(leaf, _PROVENANCE),
        tenant=tenant,
        project=project,
    )


@pytest.fixture(scope="module")
def database():
    selected = projection()
    original = installation_schema.migrate_application
    material = []

    def setup(connection, ledger, binding):
        historical_m69(connection, ledger, binding, maximum=66)
        material.append(seed(connection))
        original(connection, ledger, binding)

    with OwnedDatabase(migrate_schemas=False) as database:
        with (
            patch.object(installation_schema, "migrate_application", setup),
            database.connect() as connection,
        ):
            installation_schema.lock_schema(connection)
            installation_schema.create_schema(
                connection, database.bindings["application"], selected
            )
        yield database, selected, material[0]


@contextmanager
def original_fixture(monkeypatch, database):
    database, selected, material = database
    with psycopg.connect(database.migration_urls["application_db"], autocommit=True) as connection:
        fake = mechanics_owner(monkeypatch, database, connection, selected)
        owner = object.__new__(_DomainEnrollmentOwner)
        owner.__dict__.update(fake.__dict__)
        owner._local = lambda **_: fake._local()
        owner._current_source_connection = owner._current_source_prephase = (
            owner._model_qualification_phase
        ) = None
        owner._active, owner._busy, owner._workers = True, False, set()
        owner._lineage.owners = SimpleNamespace(retain=lambda _: None)
        monkeypatch.setattr(product, "_original_owner", lambda current: current._local())
        monkeypatch.setattr(product, "validate_payload", lambda value: value)
        monkeypatch.setattr(product, "_pair", lambda *_: "present")
        domain = Domain(
            None,
            ContractRegistry(),
            b"fixture",
            None,
            SimpleNamespace(recovery_generation="recovery"),
        )
        yield (
            owner,
            dict(
                domain=domain,
                selector_bytes=material.selector,
                peer=material.peer,
                expected_context_bytes=material.context,
            ),
        )
        assert not owner._workers and not owner._busy
        assert owner._model_qualification_phase is None and id(owner) not in product._PHASES
        assert connection.info.transaction_status == psycopg.pq.TransactionStatus.IDLE


def joined(owner, arguments, body):
    # Fixture replaces only the fixed implementation body; original task/Thread
    # registration and production SQL phase remain real. This is not issuer proof.
    from ai_support.deployment_control.configuration_model_control import ModelQualificationControl

    controller = object.__new__(ModelQualificationControl)
    controller._owner, controller._domain = owner, arguments["domain"]

    async def fixed(invocation):
        with product._phase(invocation) as phase:
            assert phase.context_bytes == arguments["expected_context_bytes"]
            body(phase)
        return b"fixture-complete"

    controller._execute_fixed = fixed
    return asyncio.run(
        owner._execute_model_qualification(
            controller, arguments["peer"], arguments["selector_bytes"]
        )
    )


def test_current_phase_checks_actual_domain_same_connection_and_replay(database, monkeypatch):
    selected, _, material = database
    before = selected.observe("SELECT count(*) FROM aep.project_model_operations")
    with original_fixture(monkeypatch, database) as (owner, arguments):
        seen = []

        def use(phase):
            assert phase.connection is owner._opened_connection
            assert phase.operation["record"] == material.record
            phase.operation["context"]["authority"]["principal_id"] = "not retained"
            assert phase.operation["context"]["authority"]["principal_id"] == "principal"
            assert phase.context_bytes == material.context
            seen.append(phase)

        joined(owner, arguments, use)
        joined(owner, arguments, use)
        assert seen[0] is not seen[1]
        with pytest.raises(ValueError, match="phase_stale"):
            seen[0].check()
    assert selected.observe("SELECT count(*) FROM aep.project_model_operations") == before


@pytest.mark.parametrize(
    "boundary",
    [
        "_enter_foundation",
        "_reference",
        "_lock_human",
        "_continue_current",
        "_relay_registration",
        "_operation",
    ],
)
def test_cancellation_at_each_phase_boundary_joins_without_effect(database, monkeypatch, boundary):
    with original_fixture(monkeypatch, database) as (owner, arguments):
        original = getattr(product, boundary)

        def cancel(*args, **kwargs):
            result = original(*args, **kwargs)
            owner._cancel.set()
            return result

        monkeypatch.setattr(product, boundary, cancel)
        with pytest.raises((RuntimeError, asyncio.CancelledError, ValueError)):
            joined(owner, arguments, lambda _: pytest.fail("cancelled phase yielded"))
        assert not owner._workers


@pytest.mark.parametrize(
    "fault", ["copy", "transaction", "savepoint", "deadline", "relay", "permission", "candidate"]
)
def test_live_phase_refuses_changed_custody_or_authority(database, monkeypatch, fault):
    if fault == "savepoint":
        original = guard.lock_schema

        def checkpoint(connection):
            connection.execute("SAVEPOINT before_phase")
            original(connection)

        monkeypatch.setattr(guard, "lock_schema", checkpoint)
    checked = []

    def recheck(current):
        checked.append(True)
        current.check()

    with original_fixture(monkeypatch, database) as (owner, arguments):

        def damage(phase):
            connection = phase.connection
            if fault == "copy":
                copied = replace(phase)
                owner._model_qualification_phase = copied
                recheck(copied)
            elif fault == "transaction":
                connection.execute("ROLLBACK")
                connection.execute("BEGIN")
                recheck(phase)
            elif fault == "savepoint":
                connection.execute("ROLLBACK TO SAVEPOINT before_phase")
                recheck(phase)
            elif fault == "deadline":
                owner._end = monotonic() - 1
                recheck(phase)
            elif fault == "relay":
                connection.execute(
                    "UPDATE aep.lifecycle_registrations SET revision=2,revoked_at=clock_timestamp() WHERE registration_id='relay'"
                )
                recheck(phase)
            elif fault == "permission":
                connection.execute(
                    "UPDATE aep.role_assignments SET role_id='user' WHERE assignment_id='assignment'"
                )
                recheck(phase)
            else:
                connection.execute(
                    "UPDATE aep.model_connections SET state='revoked' WHERE connection_id='connection'"
                )
                recheck(phase)
            pytest.fail("changed authority survived")

        with pytest.raises((ValueError, psycopg.Error, AssertionError, HTTPException)):
            joined(owner, arguments, damage)
    assert checked == [True]


def enroll_fixture(owner, lease, monkeypatch):
    from tests.fixtures.domain_enrollment import authority
    from tests.integration.backend.test_c10_tail_storage import empty_plan, persist

    from ai_support.domain_budgets import c10_tail_storage as storage

    purpose = SimpleNamespace(_owner=owner, record=authority(), recheck=owner._local)
    monkeypatch.setattr(storage, "_load", lambda _: purpose)
    return persist(owner, lease, empty_plan(owner, lease))


def test_retained_reference_is_sql_immutable_before_phase_yield(database, monkeypatch):
    original = product._continue_current

    def replace_reference(owner, prephase):
        lease = original(owner, prephase)
        enroll_fixture(owner, lease, monkeypatch)
        # Declared privileged fault injection at the fixed boundary. This is
        # not a new runtime writer or a successful qualification trial.
        assert (
            lease.connection.execute(
                "UPDATE aep.project_model_operations SET session_hash=%s", ("c" * 64,)
            ).rowcount
            == 1
        )
        return lease

    monkeypatch.setattr(product, "_continue_current", replace_reference)
    with (
        original_fixture(monkeypatch, database) as (owner, arguments),
        pytest.raises(psycopg.errors.RaiseException, match="Immutable model operation context"),
    ):
        joined(owner, arguments, lambda _: pytest.fail("replacement reference yielded"))
    assert database[0].observe("SELECT count(*) FROM aep.domain_enrollment_head") == [(0,)]


def test_failure_after_source_mutation_rolls_back_source_head_and_tail(database, monkeypatch):
    before = database[0].observe("SELECT state,record FROM aep.project_model_operations")
    with original_fixture(monkeypatch, database) as (owner, arguments):

        def fail_after_write(phase):
            connection = phase.connection
            enroll_fixture(owner, phase._lease, monkeypatch)
            assert (
                connection.execute(
                    "UPDATE aep.project_model_operations SET state='failed',record=record||%s::jsonb",
                    ('{"state":"failed","blocking_codes":["qualification_unavailable"]}',),
                ).rowcount
                == 1
            )
            assert connection.execute(
                "SELECT count(*) FROM aep.domain_enrollment_head"
            ).fetchone() == (1,)
            assert (
                connection.execute("SELECT count(*) FROM aep.domain_enrollment_tail").fetchone()[0]
                > 0
            )
            raise RuntimeError("declared post-source failure")

        with pytest.raises(RuntimeError, match="post-source failure"):
            joined(owner, arguments, fail_after_write)
    assert database[0].observe("SELECT state,record FROM aep.project_model_operations") == before
    for table in ("head", "tail", "operations"):
        assert database[0].observe(f"SELECT count(*) FROM aep.domain_enrollment_{table}") == [(0,)]


def wait_blocked(database, pid):
    deadline = monotonic() + 1.5
    while monotonic() < deadline:
        if database.observe("SELECT cardinality(pg_blocking_pids(%s))", (pid,))[0][0]:
            return
        sleep(0.005)
    pytest.fail("declared lock barrier was not reached")


def competing_lock(connection, material, kind):
    product._scope(connection, (material.tenant, material.project, material.record["operation_id"]))
    if kind == "session":
        connection.execute(
            "SELECT session_hash FROM aep.sessions WHERE tenant_id=%s AND session_hash=%s FOR UPDATE",
            (material.tenant, "a" * 64),
        )
    elif kind == "publication":
        connection.execute(
            "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR SHARE", (material.tenant,)
        )
        connection.execute(
            "SELECT session_hash FROM aep.sessions WHERE tenant_id=%s AND session_hash=%s FOR SHARE",
            (material.tenant, "a" * 64),
        )
        connection.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
            ('["aep.lifecycle","deployment","environment"]',),
        )
    elif kind == "lifecycle":
        connection.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
            ('["aep.lifecycle","deployment","environment"]',),
        )
    else:
        # Actual source-writer relation conflict, without claiming a runtime
        # issuer or performing an unauthorized source mutation.
        connection.execute(f"LOCK TABLE {guard._NAMES[0]} IN ROW EXCLUSIVE MODE")


@pytest.mark.parametrize("kind", ["publication", "session", "lifecycle", "source"])
@pytest.mark.parametrize("first", ["competitor", "qualification"])
def test_both_arrival_orders_and_blocked_human_holds_no_later_locks(
    database, monkeypatch, kind, first
):
    selected, _, material = database
    release = Event()
    entered = Event()
    with (
        original_fixture(monkeypatch, database) as (owner, arguments),
        selected.connect() as competitor,
        ThreadPoolExecutor(max_workers=2) as executor,
    ):
        competitor_pid = competitor.info.backend_pid
        owner_pid = owner._opened_connection.info.backend_pid

        def body(phase):
            entered.set()
            if first == "qualification":
                assert release.wait(1.5)
            phase.check()

        try:
            if first == "competitor":
                competing_lock(competitor, material, kind)
                future = executor.submit(joined, owner, arguments, body)
                wait_blocked(selected, owner_pid)
                assert not entered.is_set()
                if kind == "session":
                    rows = selected.observe(
                        "SELECT mode,locktype FROM pg_locks WHERE pid=%s AND granted AND "
                        "((locktype='relation' AND mode='ShareLock') OR "
                        "(locktype='advisory' AND objsubid=1 AND ((classid::bigint<<32)|objid::bigint) "
                        "IN (hashtextextended(%s,0),hashtextextended(%s,0))))",
                        (
                            owner_pid,
                            '["aep.lifecycle","deployment","environment"]',
                            guard.LOCK_NAME,
                        ),
                    )
                    assert rows == []
                competitor.rollback()
                future.result(timeout=5)
            else:
                future = executor.submit(joined, owner, arguments, body)
                assert entered.wait(3)
                blocked = executor.submit(competing_lock, competitor, material, kind)
                wait_blocked(selected, competitor_pid)
                release.set()
                future.result(timeout=5)
                blocked.result(timeout=5)
                competitor.rollback()
        finally:
            release.set()
            competitor.rollback()
    assert entered.is_set()


def test_unrelated_busy_owner_caller_and_copied_context_have_no_independent_authority(
    database, monkeypatch
):
    ready, release = Event(), Event()
    retained = []
    with (
        original_fixture(monkeypatch, database) as (owner, arguments),
        ThreadPoolExecutor(max_workers=1) as executor,
    ):

        async def operation():
            retained.append(copy_context())
            ready.set()
            await asyncio.to_thread(release.wait, 3)

        future = executor.submit(lambda: asyncio.run(owner._run(operation)))
        try:
            assert ready.wait(2)
            assert owner._busy and len(owner._workers) == 1

            async def copied_task():
                with pytest.raises(ValueError, match="joined_execution_required"):
                    product._joined(owner)

            retained[0].run(asyncio.run, copied_task())
            with (
                pytest.raises(ValueError, match="joined_execution_required"),
                owner.model_qualification_transaction(**arguments),
            ):
                pytest.fail("unrelated busy-owner caller admitted")
        finally:
            release.set()
            future.result(timeout=5)
        with pytest.raises(ValueError, match="joined_execution_required"):
            retained[0].run(product._joined, owner)


def test_copied_execution_context_cannot_move_a_live_phase_to_another_thread(database, monkeypatch):
    with original_fixture(monkeypatch, database) as (owner, arguments):

        def use(phase):
            context = copy_context()
            with (
                ThreadPoolExecutor(max_workers=1) as executor,
                pytest.raises(ValueError, match="phase_stale"),
            ):
                executor.submit(context.run, phase.check).result(timeout=2)
            phase.check()

        joined(owner, arguments, use)


def test_phase_opens_no_connection_or_external_refresh(database, monkeypatch):
    with original_fixture(monkeypatch, database) as (owner, arguments):

        def forbidden(*_, **__):
            pytest.fail("external work while original SQL is held")

        monkeypatch.setattr(psycopg, "connect", forbidden)
        owner._refresh = forbidden
        joined(owner, arguments, lambda phase: phase.check())


@pytest.mark.parametrize("boundary", ["lock_wait", "before_commit"])
def test_session_expiry_uses_advancing_database_time_without_activity_refresh(
    database, monkeypatch, boundary
):
    selected, _, material = database
    with selected.connect() as setup:
        product._scope(setup, (material.tenant, material.project, material.record["operation_id"]))
        original = setup.execute(
            "SELECT expires_at,idle_expires_at FROM aep.sessions JOIN aep.session_activity USING(tenant_id,session_hash)"
        ).fetchone()
        deadline = setup.execute("SELECT clock_timestamp()+interval '2 seconds'").fetchone()[0]
        setup.execute("UPDATE aep.sessions SET expires_at=%s", (deadline,))
        setup.execute("UPDATE aep.session_activity SET idle_expires_at=%s", (deadline,))
    reached = []
    try:
        with original_fixture(monkeypatch, database) as (owner, arguments):
            if boundary == "lock_wait":
                with selected.connect() as blocker, ThreadPoolExecutor(max_workers=1) as executor:
                    competing_lock(blocker, material, "session")
                    future = executor.submit(
                        joined, owner, arguments, lambda _: pytest.fail("expired authority yielded")
                    )
                    try:
                        wait_blocked(selected, owner._opened_connection.info.backend_pid)
                        # Fixture observation cannot extend the retained deadlines.
                        remaining = max(0, (deadline - datetime.now(UTC)).total_seconds())
                        sleep(remaining + 0.02)
                    finally:
                        blocker.rollback()
                    with pytest.raises(CurrentAuthorityError):
                        future.result(timeout=5)
            else:

                def expire(phase):
                    connection = phase.connection
                    reached.append(True)
                    remaining = connection.execute(
                        "SELECT greatest(0,extract(epoch FROM %s::timestamptz-clock_timestamp()))",
                        (deadline,),
                    ).fetchone()[0]
                    connection.execute("SELECT pg_sleep(%s)", (float(remaining) + 0.02,))

                with pytest.raises(CurrentAuthorityError):
                    joined(owner, arguments, expire)

                assert reached == [True]
        assert selected.observe("SELECT idle_expires_at FROM aep.session_activity") == [(deadline,)]
    finally:
        with selected.connect() as setup:
            product._scope(
                setup, (material.tenant, material.project, material.record["operation_id"])
            )
            setup.execute("UPDATE aep.sessions SET expires_at=%s", (original[0],))
            setup.execute("UPDATE aep.session_activity SET idle_expires_at=%s", (original[1],))


def test_certificate_expiry_before_commit_refuses(database, monkeypatch):
    selected, _, material = database
    now = datetime.now(UTC)
    leaf = Leaf("e" * 64, now - timedelta(minutes=1), now + timedelta(seconds=2))
    with selected.connect() as setup:
        _insert(
            setup,
            "lifecycle_registrations",
            dict(
                registration_id="expiring-relay",
                certificate_sha256=leaf.fingerprint,
                deployment_id="deployment",
                environment_id="environment",
                service_role=MODEL_PROBE_RELAY_ROLE,
                instance_id="expiring",
                revision=1,
                certificate_not_before=leaf.not_before,
                certificate_not_after=leaf.not_after,
                registered_at=now,
                expires_at=leaf.not_after,
            ),
        )
    reached = []
    with original_fixture(monkeypatch, database) as (owner, arguments):
        arguments["peer"] = _Peer(leaf, _PROVENANCE)

        def expire(phase):
            connection = phase.connection
            reached.append(True)
            remaining = connection.execute(
                "SELECT greatest(0,extract(epoch FROM %s::timestamptz-clock_timestamp()))",
                (leaf.not_after,),
            ).fetchone()[0]
            connection.execute("SELECT pg_sleep(%s)", (float(remaining) + 0.02,))

        with pytest.raises(ValueError, match="relay_unavailable"):
            joined(owner, arguments, expire)
        assert reached == [True]


def test_repeated_cancellation_while_sql_blocked_joins_before_original_connection_release(
    database, monkeypatch
):
    from ai_support.deployment_control.configuration_model_control import ModelQualificationControl

    selected, _, material = database
    reached = []
    with (
        original_fixture(monkeypatch, database) as (owner, arguments),
        selected.connect() as competitor,
    ):
        competing_lock(competitor, material, "session")
        controller = object.__new__(ModelQualificationControl)
        controller._owner, controller._domain = owner, arguments["domain"]

        async def fixed(invocation):
            with product._phase(invocation):
                reached.append("SQL phase yielded")
            return b"complete"

        controller._execute_fixed = fixed

        async def run():
            task = asyncio.create_task(
                owner._execute_model_qualification(
                    controller, arguments["peer"], arguments["selector_bytes"]
                )
            )
            await asyncio.to_thread(
                wait_blocked, selected, owner._opened_connection.info.backend_pid
            )
            invocation = owner._qualification_invocation
            assert invocation.thread.is_alive()
            for _ in range(3):
                task.cancel()
                await asyncio.sleep(0.025)
                assert not task.done()
                assert not owner._opened_connection.closed
                assert owner._qualification_invocation is invocation
            competitor.rollback()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert invocation.joined and not invocation.thread.is_alive()
            assert (
                owner._opened_connection.info.transaction_status
                == psycopg.pq.TransactionStatus.IDLE
            )

        try:
            asyncio.run(run())
        finally:
            competitor.rollback()
    assert reached == []
