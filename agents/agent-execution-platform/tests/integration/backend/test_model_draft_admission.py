"""Actual immutable-row identity reconstruction, not original-owned admission.

Reuse the explicitly synthetic pre-M67 dataset without weakening any current
guard. Its current-catalog fixture prerequisite is separately repaired. Scoped runtime
reads do not qualify original-owner revision visibility, full admission or
public ingress. Never substitute a GUC or callback for missing custody.
"""

import asyncio
import base64
import json
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event
from time import monotonic
from types import SimpleNamespace
from urllib.parse import urlsplit

import psycopg
import pytest
from fastapi import HTTPException
from psycopg.pq import TransactionStatus
from starlette.requests import Request
from tests.fixtures.foundation import ProtocolFixture
from tests.fixtures.installation_database import synthetic_payload
from tests.integration.backend import test_model_draft_source as source_tests
from tests.integration.backend.test_credential_connections import observe_owned
from tests.integration.backend.test_domain_enrollment_forward import OwnedDatabase
from tests.integration.backend.test_model_draft_source import scoped_runtime
from tests.unit.test_model_draft_source import material
from tests.unit.test_project_model_configurations import settings

from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.deployment_control import model_draft_admission as admission
from ai_support.deployment_control.domain_enrollment import _DomainEnrollmentOwner
from ai_support.deployment_control.model_draft_admission import _identity
from ai_support.domain import COOKIE, Domain
from ai_support.domain_budgets.enrollment_records import EnrollmentError
from ai_support.login_freshness import load_recovery_generation
from ai_support.security import digest

pytestmark = pytest.mark.local_network
database = source_tests.database


@pytest.fixture(scope="module")
def activity_world():
    """Real migration login and product session; issuer/identity setup is a fixture."""
    with OwnedDatabase() as actual:
        protocol = ProtocolFixture(actual)
        try:
            with protocol:
                observe_owned(
                    "model-activity-protocol-created",
                    pid=protocol.server.pid,
                    port=urlsplit(protocol.origin).port,
                    directory=str(protocol.directory),
                )
                assert protocol.login()[0].status_code == 303
                session = protocol.client.get("/v1/session").json()
                config = json.loads((protocol.directory / "server.json").read_bytes())["settings"]
                domain = Domain(
                    SimpleNamespace(binding=actual.bindings["application"]),
                    ContractRegistry(config["contracts_dir"]),
                    base64.b64decode(config["session_secret"], validate=True),
                    session["contract_identity"],
                    load_recovery_generation(Path(config["recovery_generation_file"])),
                )
                yield actual, protocol, domain
        finally:
            protocol.close()
            assert protocol.server is None and protocol.client is None and protocol.custody is None


def connection_state(connection):
    return connection.execute(
        "SELECT current_user,session_user,current_setting('lock_timeout'),"
        "current_setting('statement_timeout'),current_setting('idle_in_transaction_session_timeout'),"
        "current_setting('transaction_timeout'),current_setting('search_path')"
    ).fetchone()


def activity_row(database, tenant, session_id):
    return database.observe(
        "SELECT idle_expires_at,xmin::text FROM aep.session_activity "
        "WHERE tenant_id=%s AND session_hash=%s",
        (tenant, session_id),
    )


@pytest.mark.parametrize("fault", ("commit", "expired", "cancelled", "task-cancelled", "sql-error"))
def test_activity_prephase_uses_fresh_migration_login_and_ends_before_foundation(
    activity_world, monkeypatch, tmp_path, fault
):
    """Only original custody/refresh are synthetic; activity and SQL prologue are real.

    The downstream foundation sentinel denies entry. This is neither admission,
    signed-loader nor original-authority qualification. No session is seeded.
    """
    actual, protocol, domain = activity_world
    token = protocol.client.cookies.get(COOKIE)
    session_id = digest(token)
    request = Request(
        dict(
            type="http",
            method="POST",
            scheme="https",
            server=("example.invalid", 443),
            path=f"/v1/tenants/{protocol.tenant}/projects/project/model-configurations",
            query_string=b"",
            headers=[
                (b"content-type", b"application/json"),
                (b"cookie", (COOKIE + "=" + token).encode()),
            ],
        )
    )
    assert "aep.activity_recorded" not in request.scope
    assert "text/event-stream" not in request.headers.get("accept", "")
    before = activity_row(actual, protocol.tenant, session_id)
    assert len(before) == 1
    observations, retained = {}, []
    entered, release = Event(), Event()
    lineage = SimpleNamespace(
        # This structural original is explicitly synthetic; no TLS/origin authority
        # is claimed by the local SQL component test.
        payload_raw=canonical_json(
            synthetic_payload(
                SimpleNamespace(
                    bindings=actual.bindings,
                    target=dict(hostname="localhost", port=5432, ca_sha256="a" * 64),
                )
            )
        ),
        end=monotonic() + 60,
        journal=SimpleNamespace(end=monotonic() + 60),
        before_effect=lambda: None,
        owners=SimpleNamespace(retain=retained.append),
        originals=SimpleNamespace(profile=SimpleNamespace(domain="application_db")),
    )

    async def finish_borrow(*_arguments):
        observations["custody_released"] = True

    original = _DomainEnrollmentOwner(
        lineage,
        SimpleNamespace(__aexit__=finish_borrow),
        tmp_path,
        Event(),
        datetime.now(UTC) + timedelta(seconds=60),
        original_inputs=None,
        selection=None,
        review_inputs=None,
        verifier=None,
    )
    # DatabaseFixture.connect() sets a session role, so it cannot prove this defect.
    with psycopg.connect(actual.migration_urls["application_db"], autocommit=True) as connection:
        original._connection = original._opened_connection = connection
        initial = connection_state(connection)
        assert initial[:2] == (actual.bindings["application"]["migration_role"],) * 2
        assert connection.execute(
            "SELECT rolinherit FROM pg_roles WHERE rolname=current_user"
        ).fetchone() == (False,)
        with pytest.raises(psycopg.errors.InsufficientPrivilege) as refusal:
            connection.execute("SELECT tenant_id FROM aep.tenants")
        assert refusal.value.sqlstate == "42501"
        assert connection.info.transaction_status == TransactionStatus.IDLE

        async def refresh():
            original._local()

        original._refresh = refresh
        monkeypatch.setattr(admission, "_original_owner", lambda value: value._local())
        selected = admission.ModelDraftAdmission(original, domain, None, protocol.origin)
        canonical_activity = Domain.observe_browser_activity

        def activity(self, same_connection, selected_request, tenant, selected_session):
            assert same_connection is connection
            observations["during"] = connection_state(connection)
            try:
                canonical_activity(
                    self, same_connection, selected_request, tenant, selected_session
                )
            except psycopg.Error as error:
                observe_owned("model-activity-sql-refusal", sqlstate=error.sqlstate)
                raise
            observations["written"] = activity_row(actual, tenant, selected_session)
            if fault == "expired":
                original._end = monotonic() - 1
            elif fault == "cancelled":
                original._cancel.set()
            elif fault == "task-cancelled":
                entered.set()
                assert release.wait(2)
            elif fault == "sql-error":
                connection.execute("SELECT 1/0")

        @contextmanager
        def foundation_stop(call):
            assert call.connection is connection
            assert connection.info.transaction_status == TransactionStatus.IDLE
            assert connection_state(connection) == initial
            observations["foundation"] = True
            raise HTTPException(418)
            yield  # pragma: no cover -- denial cannot supply foundation authority.

        monkeypatch.setattr(Domain, "observe_browser_activity", activity)
        monkeypatch.setattr(selected, "_transaction", foundation_stop)
        expected = (
            HTTPException
            if fault == "commit"
            else asyncio.CancelledError
            if fault == "task-cancelled"
            else EnrollmentError
        )

        async def invoke():
            pending = selected.execute(
                request,
                protocol.tenant,
                "project",
                None,
                canonical_json(dict(environment_id="environment", settings=settings())),
                original._cancel,
            )
            if fault != "task-cancelled":
                return await pending
            task = asyncio.create_task(pending)
            try:
                deadline = monotonic() + 2
                while not entered.is_set():
                    assert monotonic() < deadline and not task.done()
                    await asyncio.sleep(0.005)
                task.cancel()
                await asyncio.sleep(0.05)
                assert not task.done()  # The actual SQL worker must join first.
            except BaseException:
                release.set()
                await asyncio.gather(task, return_exceptions=True)
                raise
            release.set()
            return await task

        try:
            with pytest.raises(expected) as caught:
                asyncio.run(invoke())
            if fault == "commit":
                assert caught.value.status_code == 418 and observations.get("foundation") is True
            else:
                assert "foundation" not in observations
            assert observations["during"] == (
                actual.bindings["application"]["owner_role"],
                actual.bindings["application"]["migration_role"],
                "2s",
                "5s",
                "5s",
                "10s",
                "pg_catalog",
            )
            assert observations["written"] == before  # Independent read cannot see pending write.
            assert connection.info.transaction_status == TransactionStatus.IDLE
            assert connection_state(connection) == initial
            after = activity_row(actual, protocol.tenant, session_id)
            if fault == "commit":
                assert after[0][0] >= before[0][0] and after[0][1] != before[0][1]
                assert request.scope.get("aep.activity_recorded") is True
            else:
                assert after == before
                assert not request.scope.get("aep.activity_recorded", False)
            assert not original._busy and not original._workers and selected._call is None
        finally:
            assert asyncio.run(original.close()) is True
            assert connection.closed and observations["custody_released"]
            assert (
                not original._workers
                and original._cleanup_task.done()
                and original._exit_task.done()
            )


def snapshot(database):
    return tuple(
        database.observe(
            "SELECT to_jsonb(r)::text FROM aep." + name + " r ORDER BY to_jsonb(r)::text"
        )
        for name in (
            "project_model_revisions",
            "project_model_configurations",
            "idempotency_requests",
            "domain_enrollment_head",
            "domain_enrollment_tail",
        )
    )


@pytest.mark.parametrize("action", ("create", "revise"))
def test_actual_scoped_originals_reconstruct_identity_without_any_write(database, action):
    actual, _ = database
    identity, row, _, receipt = material(action, action)
    value = dict(
        settings=row["settings"],
        **({"environment_id": "environment"} if action == "create" else {"expected_revision": 1}),
    )
    before = snapshot(actual)
    with scoped_runtime(actual) as connection:
        observed = _identity(
            connection,
            identity,
            identity["idempotency_scope"],
            identity["request_sha256"],
            value,
            receipt[2],
            None if action == "create" else action,
        )
        assert observed == identity
    assert snapshot(actual) == before


@pytest.mark.parametrize("fault", ("foreign-project", "changed-request", "orphan-receipt"))
def test_actual_row_join_refuses_foreign_or_unretained_request_without_writes(database, fault):
    actual, _ = database
    identity, row, _, receipt = material("revise", "revise")
    scope = dict(identity["idempotency_scope"])
    request_sha = identity["request_sha256"]
    if fault == "changed-request":
        request_sha = "0" * 64
    elif fault == "orphan-receipt":
        scope["retry_key"] = "other_model_draft_retry"
    before = snapshot(actual)
    with (
        scoped_runtime(
            actual, "foreign" if fault == "foreign-project" else "project"
        ) as connection,
        pytest.raises(EnrollmentError),
    ):
        _identity(
            connection,
            identity,
            scope,
            request_sha,
            dict(expected_revision=1, settings=row["settings"]),
            receipt[2],
            "revise",
        )
    assert snapshot(actual) == before
