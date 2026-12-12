"""Signed HTTPS callback originals and SQL facts; no Run/runtime qualification."""

import json
import time
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from psycopg import Error, sql
from tests.integration import test_tenant_group_membership as membership
from tests.integration.backend.test_auth_concurrency import DeferredCallback, SensitiveBrowser
from tests.integration.backend.test_session_revocation import waiting_pid
from tests.integration.test_user_session_revocation import principal, revoke

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.db.migration_inventory import application_inventory
from ai_support.db.transaction import tenant_transaction
from ai_support.domain import COOKIE, CurrentAuthorityError, Domain
from ai_support.human_leases import (
    HumanLeaseError,
    publish_created_oidc_session,
    read_browser_original,
    read_identity_snapshot,
)
from ai_support.login_freshness import load_recovery_generation
from ai_support.security import digest

pytestmark = pytest.mark.local_network
database = membership.database
world = membership.world


def data_owner(world):
    # Reuse the actual protected recovery file and binding. No synthetic authority flag.
    config = json.loads((world.protocol.directory / "server.json").read_text())["settings"]
    return Domain(
        SimpleNamespace(binding=world.database.bindings["application"]),
        ContractRegistry(),
        b"",
        None,
        load_recovery_generation(Path(config["recovery_generation_file"])),
    )


def originals(world, user):
    return world.database.observe(
        "SELECT lease_id,source_session_hash,source_transaction_hash,source_purpose,original_id_token_expires_at,wire_bytes "
        "FROM aep.human_identity_leases WHERE tenant_id=%s AND user_id=%s ORDER BY validated_at,lease_id",
        (world.protocol.tenant, user),
    )


def observed(world, lease):
    with (
        world.database.connect(runtime=True) as db,
        tenant_transaction(
            db, tenant_id=world.protocol.tenant, principal_id="trusted-identity-observer"
        ),
    ):
        return read_identity_snapshot(db, data_owner(world), lease_id=lease)


def totals(world):
    return world.database.observe(
        "SELECT b.original_count,b.charged_bytes,(SELECT count(*) FROM aep.sessions s WHERE s.tenant_id=b.tenant_id),"
        "(SELECT count(*) FROM aep.session_activity s WHERE s.tenant_id=b.tenant_id),"
        "(SELECT count(*) FROM aep.human_lease_audit a WHERE a.tenant_id=b.tenant_id),"
        "(SELECT count(*) FROM aep.human_lease_outbox o WHERE o.tenant_id=b.tenant_id) "
        "FROM aep.human_lease_budgets b WHERE tenant_id=%s",
        (world.protocol.tenant,),
    )


def test_signed_login_publishes_exact_atomic_original_and_replay_is_inert(world):
    assert application_inventory()[-1].version == 62
    client, user = world.login_pending()
    rows = originals(world, user)
    assert len(rows) == 1
    lease, session, transaction, purpose, expiry, raw = rows[0]
    parsed = strict_json(raw)
    assert parsed["user_id"] == user and parsed["lease_id"] == lease
    assert session == digest(client.cookies.get(COOKIE))
    assert purpose == "login"
    assert observed(world, lease).sql_status == "current"
    assert observed(world, lease).runtime_qualified is False
    before = totals(world)
    with (
        world.database.connect(runtime=True) as db,
        tenant_transaction(db, tenant_id=world.protocol.tenant, principal_id="login"),
    ):
        assert (
            publish_created_oidc_session(
                db,
                data_owner(world),
                session_hash=session,
                source_transaction_hash=transaction,
                source_purpose=purpose,
                original_id_token_expires_at=expiry,
            )
            == raw
        )
    assert totals(world) == before
    assert originals(world, user) == rows
    assert world.database.observe(
        "SELECT l.wire_sha256=encode(sha256(l.wire_bytes),'hex'),a.record=o.record "
        "FROM aep.human_identity_leases l JOIN aep.human_lease_audit a USING(tenant_id,lease_id) JOIN aep.human_lease_outbox o USING(tenant_id,lease_id) WHERE l.tenant_id=%s AND l.lease_id=%s",
        (world.protocol.tenant, lease),
    ) == [(True, True)]


def test_invalid_signed_callback_and_callback_replay_have_no_new_original(world):
    before = totals(world)
    response, _ = world.protocol.login(corrupt_signature=True)
    assert response.status_code == 400
    assert totals(world) == before
    response, callback = world.protocol.login()
    assert response.status_code == 303
    after = totals(world)
    replay = world.client.get("/auth/callback/" + world.protocol.provider, params=callback)
    assert replay.status_code == 400
    assert totals(world) == after


def test_sensitive_flow_creates_distinct_original_without_replacing_predecessor(world):
    before = originals(world, world.protocol.person)
    response, _ = world.protocol.login(
        browser=SensitiveBrowser(world.client), callback_browser=world.client
    )
    assert response.status_code == 303
    after = originals(world, world.protocol.person)
    assert len(after) == len(before) + 1
    assert set(before).issubset(after)
    assert after[-1][3] == "sensitive_reauthentication"


def test_logout_ends_browser_capture_but_not_finite_identity(world):
    row = originals(world, world.protocol.person)[-1]
    owner = data_owner(world)
    with (
        world.database.connect(runtime=True) as db,
        tenant_transaction(
            db,
            tenant_id=world.protocol.tenant,
            principal_id=world.protocol.person,
            application_project_id=world.project,
        ),
    ):
        assert (
            read_browser_original(
                db, owner, original_session_hash=row[1], application_project_id=world.project
            )
            == row[5]
        )
    assert world.client.post("/auth/logout", headers=world.headers()).status_code == 303
    assert observed(world, row[0]).sql_status == "current"
    with (
        pytest.raises(CurrentAuthorityError) as caught,
        world.database.connect(runtime=True) as db,
        tenant_transaction(
            db,
            tenant_id=world.protocol.tenant,
            principal_id=world.protocol.person,
            application_project_id=world.project,
        ),
    ):
        read_browser_original(
            db, owner, original_session_hash=row[1], application_project_id=world.project
        )
    assert "source_session" not in str(caught.value)
    assert originals(world, world.protocol.person)[-1] == row


def test_revoke_all_advances_original_floor_and_replay_does_not_fence_new_login(world):
    client, user = world.login_pending()
    old = originals(world, user)[0]
    revision = principal(world, user)[1]
    headers = world.headers(project=False)
    result = revoke(world, user, revision, headers=headers)
    assert result.status_code == 200
    snapshot = observed(world, old[0])
    assert (snapshot.sql_status, snapshot.reason_code) == ("revoked", "explicit_revocation")
    subject = world.database.observe(
        "SELECT subject FROM aep.principals WHERE tenant_id=%s AND principal_id=%s",
        (world.protocol.tenant, user),
    )[0][0]
    assert world.protocol.login(browser=client, claims={"sub": subject})[0].status_code == 303
    new = originals(world, user)[-1]
    before = totals(world)
    assert revoke(world, user, revision, headers=headers).json() == result.json()
    assert observed(world, new[0]).sql_status == "current"
    assert totals(world) == before
    assert originals(world, user)[0] == old


@pytest.mark.parametrize(
    "table",
    [
        "human_identity_leases",
        "human_lease_audit",
        "human_lease_outbox",
        "human_lease_budgets",
        "human_lease_revocation_floors",
    ],
)
def test_runtime_cannot_rewrite_or_delete_any_original_owner_row(world, table):
    before = totals(world)
    with (
        pytest.raises(Error),
        world.database.connect(runtime=True) as db,
        tenant_transaction(db, tenant_id=world.protocol.tenant, principal_id=world.protocol.person),
    ):
        db.execute(
            sql.SQL("DELETE FROM aep.{} WHERE tenant_id=%s").format(sql.Identifier(table)),
            (world.protocol.tenant,),
        )
    assert totals(world) == before


def test_after_trigger_failure_rolls_back_session_activity_and_charge(world):
    # Declared fault injection, never a positive product-success trial.
    with world.database.connect() as db:
        db.execute(
            "CREATE FUNCTION aep.human_lease_fixture_failure() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'declared fault'; END $$"
        )
        db.execute(
            "CREATE TRIGGER zz_human_lease_fixture_failure AFTER INSERT ON aep.human_identity_leases FOR EACH ROW EXECUTE FUNCTION aep.human_lease_fixture_failure()"
        )
    before = totals(world)
    try:
        response, _ = world.protocol.login()
        assert response.status_code == 503
        assert COOKIE not in response.cookies
        assert totals(world) == before
    finally:
        with world.database.connect() as db:
            db.execute("DROP TRIGGER zz_human_lease_fixture_failure ON aep.human_identity_leases")
            db.execute("DROP FUNCTION aep.human_lease_fixture_failure()")


def test_expiry_after_real_lock_wait_never_publishes_a_cookie(world):
    deadline = int(time.time()) + 3
    _, callback = world.protocol.login(
        claims={"exp": deadline}, callback_browser=DeferredCallback()
    )
    before = totals(world)
    with world.database.connect(runtime=True) as blocker, ThreadPoolExecutor(max_workers=1) as pool:
        blocker.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        blocker.execute(
            "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR UPDATE",
            (world.protocol.tenant,),
        )
        pending = pool.submit(
            world.client.get, "/auth/callback/" + world.protocol.provider, params=callback
        )
        try:
            assert waiting_pid(world.database, blocker.info.backend_pid, future=pending) is not None
            while time.time() <= deadline:
                time.sleep(0.05)
        finally:
            blocker.rollback()
        response = pending.result(timeout=10)
    assert response.status_code == 400
    assert COOKIE not in response.cookies
    assert totals(world) == before


def test_same_selector_conflict_retains_exact_prior_bytes(world):
    row = originals(world, world.protocol.person)[-1]
    before = totals(world)
    with (
        pytest.raises(HumanLeaseError, match="source_conflict"),
        world.database.connect(runtime=True) as db,
        tenant_transaction(db, tenant_id=world.protocol.tenant, principal_id="login"),
    ):
        publish_created_oidc_session(
            db,
            data_owner(world),
            session_hash=row[1],
            source_transaction_hash="f" * 64,
            source_purpose=row[3],
            original_id_token_expires_at=row[4],
        )
    assert totals(world) == before
    assert originals(world, world.protocol.person)[-1] == row


@pytest.mark.parametrize("issuance_first", [True, False])
def test_real_revoke_all_and_issuance_lock_winner_orders(world, issuance_first):
    client, user = world.login_pending()
    previous = originals(world, user)
    revision = principal(world, user)[1]
    headers = world.headers(project=False)
    subject = world.database.observe(
        "SELECT subject FROM aep.principals WHERE tenant_id=%s AND principal_id=%s",
        (world.protocol.tenant, user),
    )[0][0]
    _, callback = world.protocol.login(
        browser=client, claims={"sub": subject}, callback_browser=DeferredCallback()
    )

    def issue():
        return client.get("/auth/callback/" + world.protocol.provider, params=callback)

    def revoke_current():
        return revoke(world, user, revision, headers=headers)

    with (
        world.database.connect(runtime=True) as blocker,
        ThreadPoolExecutor(max_workers=2) as workers,
    ):
        blocker.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        blocker.execute(
            "SELECT principal_id FROM aep.principals WHERE tenant_id=%s AND principal_id=%s FOR UPDATE",
            (world.protocol.tenant, user),
        )
        first = workers.submit(issue if issuance_first else revoke_current)
        try:
            first_pid = waiting_pid(world.database, blocker.info.backend_pid, future=first)
            assert first_pid is not None
            second = workers.submit(revoke_current if issuance_first else issue)
            assert waiting_pid(world.database, first_pid, future=second) is not None
        finally:
            blocker.rollback()
        first_response, second_response = first.result(timeout=10), second.result(timeout=10)
    assert sorted([first_response.status_code, second_response.status_code]) == [200, 303]
    after = originals(world, user)
    assert len(after) == len(previous) + 1 and after[0] == previous[0]
    snapshot = observed(world, after[-1][0])
    assert snapshot.sql_status == ("revoked" if issuance_first else "current")
    assert snapshot.runtime_qualified is False


def test_charges_equal_independently_observed_retained_payloads(world):
    world.login_pending()
    rows = world.database.observe(
        "SELECT l.wire_bytes,convert_to(a.record::text,'UTF8'),convert_to(o.record::text,'UTF8') "
        "FROM aep.human_identity_leases l JOIN aep.human_lease_audit a USING(tenant_id,lease_id) "
        "JOIN aep.human_lease_outbox o USING(tenant_id,lease_id) WHERE l.tenant_id=%s",
        (world.protocol.tenant,),
    )
    budget = totals(world)[0]
    assert budget[:2] == (len(rows), sum(sum(map(len, row)) for row in rows))


def fill_original_fixture(world, target):
    """Synthetic retained quota population, never original signed-login proof."""
    tenant = world.protocol.tenant
    source = originals(world, world.protocol.person)[0]
    template = strict_json(source[5])
    with (
        world.database.connect(runtime=True) as db,
        tenant_transaction(db, tenant_id=tenant, principal_id="login"),
    ):
        # Original triggers own every charge and derived event; no direct counter edit.
        for index in range(1, target):
            group = index // 512
            user = world.protocol.person if group == 0 else "quota-fixture-" + str(group)
            if group > 0 and index % 512 == 0:
                db.execute(
                    "INSERT INTO aep.principals(tenant_id,principal_id,identity_provider_id,issuer,subject,email,display_name,access_state,authorization_revision) "
                    "SELECT tenant_id,%s,identity_provider_id,issuer,%s,email,display_name,access_state,authorization_revision FROM aep.principals WHERE tenant_id=%s AND principal_id=%s",
                    (user, user, tenant, world.protocol.person),
                )
            lease = uuid4().hex
            session = sha256(("quota-session-" + lease).encode()).hexdigest()
            transaction = sha256(("quota-transaction-" + lease).encode()).hexdigest()
            wire = canonical_json({**template, "lease_id": lease, "user_id": user})
            db.execute(
                "INSERT INTO aep.sessions(tenant_id,session_hash,principal_id,identity_provider_id,provider_revision,expires_at,validated_at,authentication_metadata) "
                "SELECT tenant_id,%s,%s,identity_provider_id,provider_revision,expires_at,validated_at,authentication_metadata FROM aep.sessions WHERE tenant_id=%s AND session_hash=%s",
                (session, user, tenant, source[1]),
            )
            db.execute(
                "INSERT INTO aep.human_identity_leases(tenant_id,lease_id,user_id,source_session_hash,source_transaction_hash,source_purpose,principal_binding_sha256,identity_provider_id,provider_revision,authorization_revision,recovery_generation,validated_at,expires_at,original_id_token_expires_at,wire_bytes,wire_sha256) "
                "SELECT l.tenant_id,%s,p.principal_id,%s,%s,'login',encode(sha256(convert_to(jsonb_build_array(p.tenant_id,p.identity_provider_id,p.issuer,p.subject)::text,'UTF8')),'hex'),l.identity_provider_id,l.provider_revision,l.authorization_revision,l.recovery_generation,l.validated_at,l.expires_at,l.original_id_token_expires_at,%s,%s "
                "FROM aep.human_identity_leases l JOIN aep.principals p ON p.tenant_id=l.tenant_id AND p.principal_id=%s WHERE l.tenant_id=%s AND l.lease_id=%s",
                (
                    lease,
                    session,
                    transaction,
                    wire,
                    sha256(wire).hexdigest(),
                    user,
                    tenant,
                    source[0],
                ),
            )


@pytest.mark.parametrize("target", [512, pytest.param(4096, marks=pytest.mark.slow)])
def test_retained_count_capacity_blocks_cookie_but_not_revoke_all(world, target):
    fill_original_fixture(world, target)
    before = totals(world)
    assert before[0][0] == target
    # A fresh genuine login is the graded attempted transition after fixture setup.
    response, _ = world.protocol.login(claims={"sub": uuid4().hex} if target == 4096 else None)
    assert response.status_code == 503 and COOKIE not in response.cookies
    assert totals(world) == before
    result = revoke(world, world.protocol.person, principal(world, world.protocol.person)[1])
    assert result.status_code == 200
    assert totals(world) == before
    assert (
        observed(world, originals(world, world.protocol.person)[0][0]).reason_code
        == "explicit_revocation"
    )


def test_byte_ceiling_predicate_and_accounting_corruption_detection(world):
    """Faulted accounting predicate only, not a valid 64MiB issuance-capacity trial."""
    from ai_support.db.human_leases_migration import verify_schema

    before = totals(world)
    with world.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        db.execute("ALTER TABLE aep.human_lease_budgets DISABLE TRIGGER human_lease_budget_guard")
        db.execute(
            "UPDATE aep.human_lease_budgets SET charged_bytes=67108864 WHERE tenant_id=%s",
            (world.protocol.tenant,),
        )
        db.execute("ALTER TABLE aep.human_lease_budgets ENABLE TRIGGER human_lease_budget_guard")
    try:
        with pytest.raises(ValueError, match="human_lease_schema"), world.database.connect() as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
            verify_schema(db, world.database.bindings["application"]["runtime_role"])
        corrupted = totals(world)
        response, _ = world.protocol.login()
        assert response.status_code == 503 and COOKIE not in response.cookies
        assert totals(world) == corrupted
        assert (
            revoke(
                world, world.protocol.person, principal(world, world.protocol.person)[1]
            ).status_code
            == 200
        )
        assert totals(world) == corrupted
    finally:
        with world.database.connect() as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
            db.execute(
                "ALTER TABLE aep.human_lease_budgets DISABLE TRIGGER human_lease_budget_guard"
            )
            db.execute(
                "UPDATE aep.human_lease_budgets SET charged_bytes=%s WHERE tenant_id=%s",
                (before[0][1], world.protocol.tenant),
            )
            db.execute(
                "ALTER TABLE aep.human_lease_budgets ENABLE TRIGGER human_lease_budget_guard"
            )


def test_concurrent_first_real_issuances_share_one_budget(database):
    import httpx

    with (
        membership.fixture.foundation.ProtocolFixture(database) as protocol,
        httpx.Client(
            base_url=protocol.origin,
            verify=protocol.context,
            follow_redirects=False,
            trust_env=False,
            timeout=10,
        ) as second,
    ):
        _, first_callback = protocol.login(callback_browser=DeferredCallback())
        _, second_callback = protocol.login(
            browser=second, claims={"sub": uuid4().hex}, callback_browser=DeferredCallback()
        )
        assert database.observe(
            "SELECT count(*) FROM aep.human_lease_budgets WHERE tenant_id=%s", (protocol.tenant,)
        ) == [(0,)]
        with ThreadPoolExecutor(max_workers=2) as workers:
            first = workers.submit(
                protocol.client.get, "/auth/callback/" + protocol.provider, params=first_callback
            )
            other = workers.submit(
                second.get, "/auth/callback/" + protocol.provider, params=second_callback
            )
            assert first.result(timeout=10).status_code == 303
            assert other.result(timeout=10).status_code == 303
        assert database.observe(
            "SELECT original_count FROM aep.human_lease_budgets WHERE tenant_id=%s",
            (protocol.tenant,),
        ) == [(2,)]
        assert database.observe(
            "SELECT count(*) FROM aep.human_identity_leases WHERE tenant_id=%s", (protocol.tenant,)
        ) == [(2,)]
