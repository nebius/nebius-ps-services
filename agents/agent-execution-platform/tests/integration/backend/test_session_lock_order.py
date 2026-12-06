"""Current-provider draft editing versus real authentication locks."""

import json
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from tests.integration.backend.test_auth_concurrency import DeferredCallback, SensitiveBrowser
from tests.integration.backend.test_federation_drafts import database as database
from tests.integration.backend.test_federation_drafts import protocol as protocol
from tests.integration.backend.test_session_revocation import browser, waiting_pid

pytestmark = pytest.mark.local_network


@pytest.mark.parametrize("purpose", ["sensitive", "ordinary"])
@pytest.mark.parametrize("boundary", ["persist", "finalize"])
def test_current_provider_draft_and_authentication_have_no_lock_cycle(protocol, boundary, purpose):
    sensitive = purpose == "sensitive"
    path = protocol.base + "/" + protocol.provider
    current = protocol.client.get(path).json()
    value = {
        "display_name": "Current provider draft",
        "client_id": current["client_id"],
        "expected_revision": current["revision"],
        "provider_profile_id": current["provider_profile_id"],
    }
    headers = protocol.headers(protocol.session)
    scope = (
        protocol.tenant,
        protocol.person,
        "revise_federation_draft",
        path + "/draft",
        headers["Idempotency-Key"],
    )
    runtime_query = (
        "SELECT state,revision,connection,profile,credential_location FROM aep.identity_providers "
        "WHERE tenant_id=%s AND identity_provider_id=%s"
    )
    runtime = protocol.database.observe(runtime_query, (protocol.tenant, protocol.provider))
    with browser(protocol) as other, ThreadPoolExecutor(max_workers=2) as workers:
        if boundary == "persist":

            def authenticate():
                return other.get(
                    "/auth/login",
                    params={
                        "tenant": protocol.slug,
                        "connection_id": protocol.provider,
                        **({"purpose": "sensitive_reauthentication"} if sensitive else {}),
                    },
                )
        else:
            _, callback = protocol.login(
                browser=SensitiveBrowser(other) if sensitive else other,
                callback_browser=DeferredCallback(),
            )

            def authenticate():
                return other.get("/auth/callback/" + protocol.provider, params=callback)

        with protocol.database.connect() as blocker:
            blocker.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (json.dumps(scope),)
            )
            draft = workers.submit(
                protocol.client.post, path + "/draft", json=value, headers=headers
            )
            try:
                draft_pid = waiting_pid(protocol.database, blocker.info.backend_pid)
                authentication = workers.submit(authenticate)
                if sensitive:
                    auth_pid = waiting_pid(protocol.database, draft_pid, future=authentication)
                    assert auth_pid is not None, (
                        "Sensitive authentication did not wait for the session owner"
                    )
                else:
                    assert authentication.result(timeout=5).status_code == 303
                    assert not draft.done(), "Draft escaped the held admission lock"
                    assert protocol.client.get("/v1/session").status_code == 200
            finally:
                blocker.rollback()
        cycle = False
        deadline = time.monotonic() + 0.7
        while (
            sensitive
            and not draft.done()
            and not authentication.done()
            and time.monotonic() < deadline
        ):
            cycle = protocol.database.observe(
                "SELECT %s=ANY(pg_blocking_pids(%s)) AND %s=ANY(pg_blocking_pids(%s))",
                (auth_pid, draft_pid, draft_pid, auth_pid),
            )[0][0]
            if cycle:
                break
            time.sleep(0.01)
        saved, authenticated = draft.result(timeout=10), authentication.result(timeout=10)
    assert (cycle, saved.status_code, authenticated.status_code) == (False, 200, 303)
    assert protocol.database.observe(runtime_query, (protocol.tenant, protocol.provider)) == runtime
    assert protocol.database.observe(
        "SELECT candidate_revision FROM aep.identity_providers WHERE tenant_id=%s AND identity_provider_id=%s",
        (protocol.tenant, protocol.provider),
    ) == [(current["revision"] + 1,)]
    assert protocol.database.observe(
        "SELECT count(*) FROM aep.federation_revisions WHERE tenant_id=%s AND identity_provider_id=%s",
        (protocol.tenant, protocol.provider),
    ) == [(2,)]
    assert protocol.database.observe(
        "SELECT count(*) FROM aep.idempotency_requests WHERE tenant_id=%s AND operation='revise_federation_draft'",
        (protocol.tenant,),
    ) == [(1,)]
    assert protocol.database.observe(
        "SELECT count(*),count(*) FILTER (WHERE revoked) FROM aep.sessions WHERE tenant_id=%s",
        (protocol.tenant,),
    ) == [(1 + int(boundary == "finalize"), int(sensitive and boundary == "finalize"))]
