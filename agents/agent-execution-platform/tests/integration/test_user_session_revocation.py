"""Tenant session revocation through real HTTPS, with independent SQL checks."""

import json
import os
import signal
import socket
import subprocess
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Barrier

import httpx
import pytest
from tests.integration import test_tenant_group_membership as membership
from tests.integration.backend.test_credential_connections import observe_owned

pytestmark = pytest.mark.local_network
database = membership.database
world = membership.world


def principal(world, user):
    return world.database.observe(
        "SELECT access_state,authorization_revision FROM aep.principals "
        "WHERE tenant_id=%s AND principal_id=%s",
        (world.protocol.tenant, user),
    )[0]


def revoke(world, user, revision, *, headers=None):
    return world.client.post(
        f"/v1/tenants/{world.protocol.tenant}/access/users/{user}/revoke-sessions",
        json={"expected_revision": revision},
        headers=world.headers(project=False) if headers is None else headers,
    )


def current_user(world, client):
    response = client.get("/v1/session")
    assert response.status_code == 200
    return response.json()["principal_id"]


def login_same(world, client, user):
    subject = world.database.observe(
        "SELECT subject FROM aep.principals WHERE tenant_id=%s AND principal_id=%s",
        (world.protocol.tenant, user),
    )[0][0]
    response, _ = world.protocol.login(browser=client, claims={"sub": subject})
    assert response.status_code == 303
    assert current_user(world, client) == user


def result(response):
    assert response.status_code == 200
    value = response.json()
    membership.fixture.checks.source_validate("AccessMutationReceipt", value)
    return value


def snapshot(world):
    value = membership.snapshot(world)
    value["sessions"] = world.database.observe(
        "SELECT principal_id,revoked,authentication_metadata FROM aep.sessions "
        "WHERE tenant_id=%s ORDER BY session_hash",
        (world.protocol.tenant,),
    )
    return value


@contextmanager
def second_owner(world, cookies):
    """Pre-trial second HTTPS process, same protected settings and database."""
    protocol = world.protocol
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        origin = f"https://127.0.0.1:{listener.getsockname()[1]}"
        config = json.loads((protocol.directory / "server.json").read_text())
        config["listener_fd"] = listener.fileno()
        config["settings"]["public_origin"] = origin
        path = protocol.directory / "session-revocation-second-owner.json"
        primary = protocol.directory / "product-module-origins.json"
        original = primary.read_bytes()
        membership.fixture.foundation.protected_file(path, json.dumps(config).encode())
        command, environment = membership.fixture.foundation.protocol_process(path)
        process = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            pass_fds=(listener.fileno(),),
            start_new_session=True,
            env=environment,
        )
    try:
        observe_owned("api-started", pid=process.pid, directory=str(protocol.directory))
        with httpx.Client(
            base_url=origin, verify=protocol.context, trust_env=False, cookies=cookies, timeout=5
        ) as client:
            deadline = time.monotonic() + 10
            while True:
                assert process.poll() is None
                try:
                    response = client.get("/v1/session")
                    assert response.status_code == 200
                    break
                except httpx.TransportError:
                    assert time.monotonic() < deadline
                    time.sleep(0.02)
            observed = protocol.directory / (path.name + ".observations") / primary.name
            first = json.loads(original)
            second = json.loads(observed.read_bytes())
            assert primary.read_bytes() == original
            assert first["mode"] == second["mode"]
            assert first["modules"]["ai_support.api"] == second["modules"]["ai_support.api"]
            yield client
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGTERM)
        assert process.wait(timeout=10) in (0, -signal.SIGTERM)
        observe_owned(
            "api-absent",
            pid=process.pid,
            directory=str(protocol.directory),
            directory_cleanup="database-owner",
        )


def test_revocation_observed_by_two_api_owners_and_clears_proof_field(world):
    client, user = world.login_pending()
    # Deliberate unqualified proof-field fixture, not a successful MFA claim.
    with world.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        db.execute(
            "UPDATE aep.sessions SET authentication_metadata=jsonb_set(authentication_metadata,"
            "'{sensitive_authentication_proof}','{\"fixture_unqualified\":true}'::jsonb) "
            "WHERE tenant_id=%s AND principal_id=%s",
            (world.protocol.tenant, user),
        )
    with second_owner(world, client.cookies) as other:
        assert current_user(world, other) == user
        response = revoke(world, user, principal(world, user)[1])
        result(response)
        first_denied, second_denied = client.get("/v1/session"), other.get("/v1/session")
        assert first_denied.status_code == second_denied.status_code == 401
    rows = world.database.observe(
        "SELECT revoked,authentication_metadata->'sensitive_authentication_proof' "
        "FROM aep.sessions WHERE tenant_id=%s AND principal_id=%s",
        (world.protocol.tenant, user),
    )
    assert rows and all(row == (True, None) for row in rows)


@pytest.mark.parametrize("self_revoke", [False, True])
def test_retry_after_fresh_login_preserves_new_session(world, self_revoke):
    client, user = (world.client, world.protocol.person) if self_revoke else world.login_pending()
    revision, headers = principal(world, user)[1], world.headers(project=False)
    response = revoke(world, user, revision, headers=headers)
    first = result(response)
    denied = client.get("/v1/session")
    assert denied.status_code == 401
    if self_revoke:
        stale = revoke(world, user, revision, headers=headers)
        assert stale.status_code == 401
    login_same(world, client, user)
    if self_revoke:
        key = next(value for name, value in headers.items() if name.lower() == "idempotency-key")
        headers = world.headers(key=key, project=False)
    before = snapshot(world)
    retried = revoke(world, user, revision, headers=headers)
    assert result(retried) == first
    assert snapshot(world) == before and current_user(world, client) == user
    changed = revoke(world, user, revision + 1, headers=headers)
    assert changed.status_code == 409
    assert snapshot(world) == before


@pytest.mark.parametrize("same_key", [False, True])
def test_concurrent_revocation_commits_once(world, same_key):
    _, user = world.login_pending()
    revision = principal(world, user)[1]
    headers = [world.headers(project=False) for _ in range(2)]
    if same_key:
        headers[1] = headers[0]
    barrier = Barrier(2)

    def act(header):
        barrier.wait(timeout=5)
        return revoke(world, user, revision, headers=header)

    with ThreadPoolExecutor(max_workers=2) as executor:
        responses = list(executor.map(act, headers))
    assert sorted(r.status_code for r in responses) == ([200, 200] if same_key else [200, 409])
    if same_key:
        assert responses[0].json() == responses[1].json()
    assert principal(world, user)[1] == revision + 1


@pytest.mark.parametrize("value", [1.0, True, -1, 9007199254740991])
def test_invalid_revision_does_not_admit(world, value):
    _, user = world.login_pending()
    before = snapshot(world)
    response = revoke(world, user, value)
    assert response.status_code == 422
    assert snapshot(world) == before


def test_unknown_or_foreign_user_and_stale_revision_do_not_mutate(world):
    _, user = world.login_pending()
    before = snapshot(world)
    response = revoke(world, user, principal(world, user)[1] + 1)
    assert response.status_code == 409
    missing = revoke(world, uuid.uuid4().hex, 0)
    assert missing.status_code == 404
    assert snapshot(world) == before


def test_denial_write_failure_rolls_back_sessions_revisions_and_receipt(world):
    _, user = world.login_pending()
    with world.database.connect() as db:
        db.execute(
            "CREATE FUNCTION aep.user_session_fault() RETURNS trigger LANGUAGE plpgsql AS "
            "'BEGIN RAISE EXCEPTION ''declared denial fault''; END'"
        )
        db.execute(
            "CREATE TRIGGER user_session_fault BEFORE INSERT ON aep.tenant_access_denials "
            "FOR EACH ROW EXECUTE FUNCTION aep.user_session_fault()"
        )
    try:
        before = snapshot(world)
        response = revoke(world, user, principal(world, user)[1])
        assert response.status_code in {500, 503}
        assert snapshot(world) == before
    finally:
        with world.database.connect() as db:
            db.execute("DROP TRIGGER user_session_fault ON aep.tenant_access_denials")
            db.execute("DROP FUNCTION aep.user_session_fault()")


def test_current_permission_is_required_for_fresh_commands_and_replay(world):
    other, admin = world.login_pending()
    membership.seed_group(world, users=[admin], roles=[("tenant-administrator", None)])
    _, user = world.login_pending()
    revision, headers = principal(world, user)[1], world.headers(project=False)
    first = revoke(world, user, revision, headers=headers)
    result(first)
    removed = membership.command(
        world, world.tenant_admin_group, world.protocol.person, False, 1, client=other
    )
    assert removed.status_code == 200
    before = snapshot(world)
    retried = revoke(world, user, revision, headers=headers)
    fresh = revoke(world, user, principal(world, user)[1])
    assert retried.status_code == fresh.status_code == 403
    assert snapshot(world) == before


def test_foreign_tenant_user_cannot_be_selected(world):
    with membership.fixture.World(world.database) as foreign:
        before = snapshot(world)
        target_before = principal(foreign, foreign.protocol.person)
        response = revoke(world, foreign.protocol.person, target_before[1])
        assert response.status_code == 404
        assert snapshot(world) == before
        assert principal(foreign, foreign.protocol.person) == target_before


@pytest.mark.parametrize(
    "header", ["origin", "x-csrf-token", "idempotency-key", "x-aep-contract-identity"]
)
def test_revocation_requires_normal_mutation_prerequisites(world, header):
    _, user = world.login_pending()
    headers = {
        key: value for key, value in world.headers(project=False).items() if key.lower() != header
    }
    before = snapshot(world)
    response = revoke(world, user, principal(world, user)[1], headers=headers)
    assert response.status_code in {400, 403, 422}
    assert snapshot(world) == before


def test_admin_revokes_existing_session_without_changing_access(world):
    client, user = world.login_pending()
    before = principal(world, user)
    grants = world.authorization_snapshot()
    response = revoke(world, user, before[1])
    assert response.status_code == 200
    result = response.json()
    membership.fixture.checks.source_validate("AccessMutationReceipt", result)
    assert result["resource_id"] == user and result["revision"] == before[1] + 1
    assert principal(world, user) == (before[0], before[1] + 1)
    assert world.authorization_snapshot() == grants
    rows = world.database.observe(
        "SELECT revoked,authentication_metadata->'sensitive_authentication_proof' "
        "FROM aep.sessions WHERE tenant_id=%s AND principal_id=%s",
        (world.protocol.tenant, user),
    )
    assert rows and all(row == (True, None) for row in rows)
    denied = client.get("/v1/session")
    assert denied.status_code == 401
    assert world.client.get("/v1/session").status_code == 200
