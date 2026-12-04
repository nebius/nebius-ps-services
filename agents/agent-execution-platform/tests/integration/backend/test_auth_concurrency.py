"""Real HTTPS authentication must not monopolize the event loop on DB waits.

The controlled issuer supplies signed tokens. Fixture locks only delay existing
rows; the API owns transaction creation, consumption and session establishment.
"""

import importlib.util
import time
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path

import httpx
import pytest

pytestmark = pytest.mark.local_network
SOURCE = Path(__file__).resolve().parents[2] / "fixtures/foundation.py"
spec = importlib.util.spec_from_file_location("auth_concurrency_fixture", SOURCE)
assert spec is not None and spec.loader is not None
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)


@pytest.fixture(scope="module")
def database():
    with fixture.DatabaseFixture() as value:
        yield value


class DeferredCallback:
    """Prepare issuer input without invoking the callback before its trial."""

    def get(self, _path, *, params):
        return None


class SensitiveBrowser:
    def __init__(self, client):
        self.client = client

    def get(self, path, *, params):
        assert path == "/auth/login"
        return self.client.get(path, params={**params, "purpose": "sensitive_reauthentication"})


@pytest.mark.parametrize(
    "stage",
    ["login_persist", "callback_consume", "callback_finalize", "callback_sensitive_finalize"],
)
def test_auth_lock_wait_keeps_independent_http_responsive(database, stage):
    with fixture.ProtocolFixture(database) as protocol:
        sensitive = stage == "callback_sensitive_finalize"
        predecessor = None
        if sensitive:
            assert protocol.login()[0].status_code == 303
            predecessor = database.observe(
                "SELECT session_hash FROM aep.sessions WHERE tenant_id=%s", (protocol.tenant,)
            )[0][0]
        callback = None
        if stage != "login_persist":
            _, callback = protocol.login(
                browser=SensitiveBrowser(protocol.client) if sensitive else protocol.client,
                callback_browser=DeferredCallback(),
            )
            assert database.observe(
                "SELECT count(*) FROM aep.oidc_transactions WHERE tenant_id=%s",
                (protocol.tenant,),
            ) == [(1,)]
        assert database.observe(
            "SELECT count(*) FROM aep.sessions WHERE tenant_id=%s", (protocol.tenant,)
        ) == [(int(sensitive),)]
        with (
            httpx.Client(
                base_url=protocol.origin,
                verify=protocol.context,
                follow_redirects=False,
                trust_env=False,
                timeout=10,
            ) as anonymous,
            ThreadPoolExecutor(max_workers=2) as executor,
        ):
            with database.connect(runtime=True) as blocker:
                blocker.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
                table = (
                    "sessions"
                    if sensitive
                    else "oidc_transactions"
                    if stage == "callback_consume"
                    else "tenants"
                )
                assert (
                    len(
                        blocker.execute(
                            "SELECT tenant_id FROM aep." + table + " WHERE tenant_id=%s FOR UPDATE",
                            (protocol.tenant,),
                        ).fetchall()
                    )
                    == 1
                )
                if stage == "login_persist":
                    pending = executor.submit(
                        protocol.client.get,
                        "/auth/login",
                        params={"tenant": protocol.slug, "connection_id": protocol.provider},
                    )
                else:
                    pending = executor.submit(
                        protocol.client.get,
                        "/auth/callback/" + protocol.provider,
                        params=callback,
                    )
                try:
                    deadline = time.monotonic() + 5
                    while not database.observe(
                        "SELECT count(*) FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid))",
                        (blocker.info.backend_pid,),
                    )[0][0]:
                        assert time.monotonic() < deadline, "Authentication did not reach lock"
                        time.sleep(0.01)
                    assert database.observe(
                        "SELECT count(*) FROM aep.sessions WHERE tenant_id=%s", (protocol.tenant,)
                    ) == [(int(sensitive),)]
                    probe = executor.submit(anonymous.get, "/v1/session")
                    completed, _ = wait([probe], timeout=2)
                    assert not pending.done(), "Authentication escaped the held fixture lock"
                finally:
                    blocker.rollback()
            response = pending.result(timeout=5)
            assert response.status_code == 303
            assert probe.result(timeout=5).status_code == 401
        assert completed, "Independent HTTP request stalled behind authentication lock wait"
        if stage == "login_persist":
            assert database.observe(
                "SELECT count(*) FROM aep.oidc_transactions WHERE tenant_id=%s",
                (protocol.tenant,),
            ) == [(1,)]
            assert database.observe(
                "SELECT count(*) FROM aep.sessions WHERE tenant_id=%s", (protocol.tenant,)
            ) == [(0,)]
        else:
            assert protocol.client.get("/v1/session").status_code == 200
            assert database.observe(
                "SELECT count(*) FROM aep.oidc_transactions WHERE tenant_id=%s",
                (protocol.tenant,),
            ) == [(0,)]
            assert database.observe(
                "SELECT count(*) FROM aep.sessions WHERE tenant_id=%s AND NOT revoked",
                (protocol.tenant,),
            ) == [(1,)]
            if sensitive:
                rows = database.observe(
                    "SELECT session_hash,revoked,"
                    "authentication_metadata->'sensitive_authentication_proof' "
                    "FROM aep.sessions WHERE tenant_id=%s ORDER BY revoked DESC",
                    (protocol.tenant,),
                )
                assert len(rows) == 2 and rows[0] == (predecessor, True, None)
                successor, revoked, proof = rows[1]
                assert successor != predecessor and revoked is False
                assert proof["session_id"] == successor
                assert proof["principal_id"] == protocol.person
                assert proof["purpose"] == "sensitive_reauthentication"
            assert (
                protocol.client.get(
                    "/auth/callback/" + protocol.provider, params=callback
                ).status_code
                == 400
            )
