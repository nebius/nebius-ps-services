"""Real pool/session admission bounds, rollback and pooled-setting restoration."""

import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from psycopg.errors import LockNotAvailable
from starlette.exceptions import HTTPException
from tests.integration.backend import test_credential_connections as credentials
from tests.integration.backend import test_native_review_compilation as historical

from ai_support.native_profiles.review_evidence import _Admission

pytestmark = pytest.mark.local_network
database = credentials.database
protocol = credentials.protocol


def settings(connection):
    return connection.execute(
        "SELECT pg_backend_pid(),current_setting('lock_timeout'),"
        "current_setting('statement_timeout'),"
        "current_setting('idle_in_transaction_session_timeout'),"
        "current_setting('transaction_timeout')"
    ).fetchone()


@pytest.mark.parametrize("refuse", [False, True])
def test_success_and_refusal_restore_the_actual_pooled_connection(protocol, refuse):
    with historical.runtime_pool(protocol) as pool:
        domain, request, _ = historical.invocation(protocol, pool=pool)
        with pool.connection() as connection:
            before_settings = settings(connection)
        if refuse:
            credentials.revoke(protocol, "credential-administrator")
        before = historical.snapshot(protocol)
        try:
            if refuse:
                with pytest.raises(HTTPException) as error:
                    _Admission.capture(
                        domain, request, protocol.tenant, protocol.project, _bounded=True
                    )
                assert error.value.status_code == 403
            else:
                admission = _Admission.capture(
                    domain, request, protocol.tenant, protocol.project, _bounded=True
                )
                assert admission.tenant == protocol.tenant and admission.project == protocol.project
            with pool.connection() as connection:
                assert settings(connection) == before_settings
            assert historical.snapshot(protocol) == before
        finally:
            if refuse:
                credentials.grant(protocol, "credential-administrator")


def test_tenant_lock_refuses_before_fixture_unlock_and_restores_pool_settings(protocol):
    with historical.runtime_pool(protocol) as pool:
        domain, request, _ = historical.invocation(protocol, pool=pool)
        with pool.connection() as connection:
            before_settings = settings(connection)
        before = historical.snapshot(protocol)
        with protocol.database.connect() as blocker, ThreadPoolExecutor(max_workers=1) as executor:
            credentials.scoped(blocker, protocol)
            locked = blocker.execute(
                "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR UPDATE",
                (protocol.tenant,),
            ).fetchall()
            assert locked == [(protocol.tenant,)]
            pending = executor.submit(
                _Admission.capture,
                domain,
                request,
                protocol.tenant,
                protocol.project,
                _bounded=True,
            )
            try:
                deadline = time.monotonic() + 1.5
                while historical.runtime_observe(
                    protocol,
                    "SELECT 1 FROM pg_stat_activity WHERE pid=%s AND wait_event_type='Lock' "
                    "AND %s=ANY(pg_blocking_pids(pid))",
                    (before_settings[0], blocker.info.backend_pid),
                ) != [(1,)]:
                    if pending.done():
                        pending.result()
                        pytest.fail("Admission returned before the declared tenant contention")
                    assert time.monotonic() < deadline
                    time.sleep(0.01)
                with pytest.raises(LockNotAvailable):
                    pending.result(timeout=4)
                # The fixture still holds its tenant lock here. Cleanup and the
                # next checkout must succeed without fixture intervention.
                with pool.connection() as connection:
                    assert settings(connection) == before_settings
            finally:
                blocker.rollback()
                if not pending.done():
                    pending.result(timeout=5)
        assert historical.snapshot(protocol) == before
