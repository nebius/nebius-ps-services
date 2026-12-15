"""Actual HTTPS/SQL policy transitions against explicitly prepared empty fixture DDL."""

import json
import pickle
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta
from threading import Event

import pytest
from fastapi import HTTPException
from psycopg import sql
from psycopg.errors import CheckViolation, InsufficientPrivilege
from psycopg.types.json import Jsonb
from tests.fixtures.duty_policy import DutyDatabase, authority, body, effects, post
from tests.fixtures.duty_policy import protocol as protocol_fixture

from ai_support.agents import duty_policy_records
from ai_support.agents.duty_policy import DutyPolicyError, load_duty_policy, parse_policy, sha
from ai_support.agents.duty_policy_records import read_current_duty_policy
from ai_support.agents.duty_policy_schema import _original_canonical_sql
from ai_support.contracts import canonical_json, strict_json
from ai_support.db.transaction import tenant_transaction
from ai_support.login_freshness import PinnedRecoveryGeneration

pytestmark = pytest.mark.local_network


@pytest.fixture(scope="module")
def database():
    owner = DutyDatabase()
    with owner:
        yield owner
    assert owner.container_id is None and not owner.volume_ids and owner.temporary is None


@pytest.fixture
def protocol(database):
    with protocol_fixture(database) as trial:
        yield trial


def test_absent_get_never_initializes_policy_or_activity(protocol):
    before = effects(protocol)
    activity = protocol.database.observe(
        "SELECT * FROM aep.session_activity WHERE tenant_id=%s", (protocol.tenant,)
    )
    assert protocol.client.get(protocol.base).status_code == 404
    assert effects(protocol) == before
    assert (
        protocol.database.observe(
            "SELECT * FROM aep.session_activity WHERE tenant_id=%s", (protocol.tenant,)
        )
        == activity
    )


def test_publication_withdrawal_and_historical_replay_are_distinct(protocol):
    headers = protocol.headers(protocol.session)
    published = post(protocol, headers=headers)
    assert published.status_code == 200
    original = published.json()
    assert original["state_at_commit"] == "published" and original["head_revision"] == 1
    expires = published.headers["idempotency-key-expires-at"]
    assert (
        abs(
            (
                datetime.fromisoformat(expires)
                - datetime.fromisoformat(original["recorded_at"])
                - timedelta(hours=24)
            ).total_seconds()
        )
        < 2
    )
    with authority(protocol) as current:
        facts = read_current_duty_policy(current)
        assert strict_json(facts.original_bytes) == original
        assert facts.recheck().original_bytes == facts.original_bytes
        with pytest.raises(TypeError):
            pickle.dumps(facts)
    with pytest.raises(DutyPolicyError):
        facts.recheck()
    withdrawn = post(protocol, body("withdraw"))
    assert withdrawn.status_code == 200
    assert withdrawn.json()["publication_id"] == original["publication_id"]
    assert (
        withdrawn.json()["state_at_commit"] == "withdrawn"
        and withdrawn.json()["head_revision"] == 2
    )
    before = effects(protocol)
    replay = post(protocol, headers=headers)
    assert replay.status_code == 200 and replay.json() == original
    assert replay.headers["idempotency-key-expires-at"] == expires
    current = protocol.client.get(protocol.base)
    assert current.status_code == 200
    assert current.json()["original"] == original and current.json()["current_state"] == "withdrawn"
    assert effects(protocol) == before
    assert post(protocol).status_code == 409 and post(protocol, body("withdraw")).status_code == 409
    with authority(protocol) as current:
        with pytest.raises(HTTPException) as rejected:
            read_current_duty_policy(current)
        assert rejected.value.status_code == 409
    assert effects(protocol)[-2:] == (0, 0)


@pytest.mark.parametrize("revision", [True, False, 0.0, 1.0, -1, 2, 2**53, "0"])
def test_exact_wire_revision_is_checked_before_digest_replay(protocol, revision):
    headers = protocol.headers(protocol.session)
    assert post(protocol, headers=headers).status_code == 200
    before = effects(protocol)
    response = post(protocol, {**body(), "expected_head_revision": revision}, headers=headers)
    status = response.status_code
    assert status == (400 if revision == 2**53 else 422)
    assert effects(protocol) == before


@pytest.mark.parametrize(
    "kind,status",
    [
        ("duplicate", 400),
        ("oversize", 413),
        ("extra", 422),
        ("query", 400),
        ("digest", 409),
        ("contract", 409),
        ("csrf", 403),
        ("origin", 403),
    ],
)
def test_closed_transport_refusals_leave_no_originals(protocol, kind, status):
    before = effects(protocol)
    headers = protocol.headers(protocol.session)
    value = body()
    if kind in {"contract", "csrf", "origin"}:
        headers[
            {"contract": "X-AEP-Contract-Identity", "csrf": "X-CSRF-Token", "origin": "Origin"}[
                kind
            ]
        ] = "0" * 64 if kind == "contract" else "invalid"
    if kind == "extra":
        value["policy"] = {}
    if kind == "digest":
        value["expected_policy_sha256"] = "0" * 64
    if kind in {"duplicate", "oversize"}:
        raw = json.dumps(value).encode()
        raw = raw[:-1] + b',"action":"publish"}' if kind == "duplicate" else raw + b" " * 16384
        response = protocol.client.post(
            protocol.base, content=raw, headers={**headers, "Content-Type": "application/json"}
        )
    else:
        response = protocol.client.post(
            protocol.base + ("?limit=1" if kind == "query" else ""), json=value, headers=headers
        )
    assert response.status_code == status
    assert effects(protocol) == before


@pytest.mark.parametrize("assignment", ["duty-publisher", "duty-reader"])
def test_both_permissions_remain_required_before_historical_replay(protocol, assignment):
    headers = protocol.headers(protocol.session)
    assert post(protocol, headers=headers).status_code == 200
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute(
            "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND assignment_id=%s",
            (protocol.tenant, assignment),
        )
    before = effects(protocol)
    assert post(protocol, headers=headers).status_code == 403
    assert protocol.client.get(protocol.base).status_code == (
        200 if assignment == "duty-publisher" else 403
    )
    assert effects(protocol) == before


def test_changed_body_and_expired_receipt_never_renew(protocol):
    headers = protocol.headers(protocol.session)
    assert post(protocol, headers=headers).status_code == 200
    assert post(protocol, body("withdraw"), headers=headers).status_code == 409
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute(
            "UPDATE aep.idempotency_requests SET expires_at=clock_timestamp()-interval '1 second' WHERE tenant_id=%s AND retry_key=%s",
            (protocol.tenant, headers["Idempotency-Key"]),
        )
    before = effects(protocol)
    assert post(protocol, headers=headers).status_code == 410
    assert effects(protocol) == before


def test_concurrent_publication_has_one_winner(protocol):
    with ThreadPoolExecutor(max_workers=2) as workers:
        results = [
            future.result(timeout=15)
            for future in [workers.submit(post, protocol), workers.submit(post, protocol)]
        ]
    assert sorted(response.status_code for response in results) == [200, 409]
    assert effects(protocol)[:2] == (1, 1)


def test_reader_lock_blocks_withdrawal_until_enclosing_transaction_ends(protocol):
    assert post(protocol).status_code == 200
    with ThreadPoolExecutor(max_workers=1) as workers:
        with authority(protocol) as current:
            original = read_current_duty_policy(current).original_bytes
            future = workers.submit(post, protocol, body("withdraw"))
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                blocked = protocol.database.observe(
                    "SELECT count(*) FROM pg_stat_activity WHERE datname='application_db' AND wait_event_type='Lock'"
                )[0][0]
                if blocked:
                    break
                time.sleep(0.02)
            assert blocked and not future.done()
            assert read_current_duty_policy(current).original_bytes == original
        assert future.result(timeout=15).status_code == 200


def test_reader_rollback_and_no_caller_currentness_dto(protocol):
    assert post(protocol).status_code == 200
    before = effects(protocol)
    with pytest.raises(RuntimeError, match="rollback"), authority(protocol) as current:
        assert read_current_duty_policy(current).original_bytes
        raise RuntimeError("rollback")
    for supplied in ({"current_state": "published"}, protocol.session, object()):
        with pytest.raises(DutyPolicyError):
            read_current_duty_policy(supplied)
    assert effects(protocol) == before


def test_current_package_catalog_recovery_and_cancellation_checks(protocol, monkeypatch):
    assert post(protocol).status_code == 200
    with authority(protocol) as current:
        monkeypatch.setattr(duty_policy_records, "catalog_identity", lambda: ("0" * 64, "0" * 64))
        with pytest.raises(DutyPolicyError):
            read_current_duty_policy(current)
    monkeypatch.undo()
    with authority(protocol) as current:
        changed = parse_policy(load_duty_policy().raw + b" ")
        monkeypatch.setattr(duty_policy_records, "load_duty_policy", lambda: changed)
        with pytest.raises(DutyPolicyError):
            read_current_duty_policy(current)
    monkeypatch.undo()
    with authority(protocol) as current:
        current.domain.identity = {**current.domain.identity, "release_id": "changed"}
        with pytest.raises(DutyPolicyError):
            read_current_duty_policy(current)
    with authority(protocol) as current:
        current.domain.recovery = PinnedRecoveryGeneration("changed")
        with pytest.raises(HTTPException) as rejected:
            read_current_duty_policy(current)
        assert rejected.value.status_code == 401
    canceled = Event()
    with authority(protocol, cancel_event=canceled) as current:
        canceled.set()
        with pytest.raises(RuntimeError, match="verification_cancelled"):
            read_current_duty_policy(current)


def test_force_rls_original_immutability_and_terminal_sql_head(protocol):
    assert post(protocol).status_code == 200
    records = protocol.database.observe(
        "SELECT original_bytes,original_sha256 FROM aep.duty_policy_originals WHERE tenant_id=%s",
        (protocol.tenant,),
    )
    assert sha(bytes(records[0][0])) == records[0][1]
    with (
        protocol.database.connect(runtime=True) as db,
        tenant_transaction(
            db,
            tenant_id=protocol.other_tenant,
            principal_id="foreign",
            application_project_id=protocol.project,
        ),
    ):
        assert db.execute("SELECT count(*) FROM aep.duty_policy_originals").fetchone() == (0,)
    for statement in (
        "UPDATE aep.duty_policy_originals SET original_sha256=repeat('0',64)",
        "DELETE FROM aep.duty_policy_originals",
        "DELETE FROM aep.duty_policy_heads",
    ):
        with (
            pytest.raises(InsufficientPrivilege),
            protocol.database.connect(runtime=True) as db,
            tenant_transaction(
                db,
                tenant_id=protocol.tenant,
                principal_id=protocol.person,
                application_project_id=protocol.project,
            ),
        ):
            db.execute(statement)
    assert post(protocol, body("withdraw")).status_code == 200
    with (
        pytest.raises(CheckViolation),
        protocol.database.connect(runtime=True) as db,
        tenant_transaction(
            db,
            tenant_id=protocol.tenant,
            principal_id=protocol.person,
            application_project_id=protocol.project,
        ),
    ):
        db.execute("UPDATE aep.duty_policy_heads SET head_revision=1,state='published'")
    assert protocol.database.observe(
        "SELECT relrowsecurity,relforcerowsecurity FROM pg_class WHERE relname IN ('duty_policy_heads','duty_policy_originals') ORDER BY relname"
    ) == [(True, True), (True, True)]


def test_authority_revocation_committed_during_initial_wait_denies_publication(protocol):
    before = effects(protocol)
    with ThreadPoolExecutor(max_workers=1) as workers:
        with protocol.database.connect() as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
            db.execute(
                "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR UPDATE",
                (protocol.tenant,),
            )
            db.execute(
                "UPDATE aep.sessions SET revoked=true WHERE tenant_id=%s", (protocol.tenant,)
            )
            future = workers.submit(post, protocol)
            deadline = time.monotonic() + 5
            blocked = False
            while time.monotonic() < deadline:
                blocked = protocol.database.observe(
                    "SELECT count(*) FROM pg_stat_activity WHERE datname='application_db' AND wait_event_type='Lock'"
                )[0][0]
                if blocked:
                    break
                time.sleep(0.02)
            assert blocked and not future.done()
        assert future.result(timeout=15).status_code == 401
    assert effects(protocol) == before


def test_failed_enclosing_publication_rolls_back_original_head_and_receipt(protocol):
    before = effects(protocol)
    with pytest.raises(RuntimeError, match="rollback"), authority(protocol) as current:
        result = duty_policy_records.publish_or_withdraw(current, body())
        assert result["head_revision"] == 1
        raise RuntimeError("rollback")
    assert effects(protocol) == before
    assert post(protocol).status_code == 200


def test_cancellation_after_policy_write_rolls_back_enclosing_transaction(protocol, monkeypatch):
    before = effects(protocol)
    canceled = Event()
    original = duty_policy_records.DutyPolicyAuthority.fresh

    def cancel_after_write(current, *, write=False):
        count = current.db.execute("SELECT count(*) FROM aep.duty_policy_heads").fetchone()[0]
        if count:
            canceled.set()
        return original(current, write=write)

    with (
        pytest.raises(RuntimeError, match="verification_cancelled"),
        authority(protocol, cancel_event=canceled) as current,
    ):
        monkeypatch.setattr(duty_policy_records.DutyPolicyAuthority, "fresh", cancel_after_write)
        duty_policy_records.publish_or_withdraw(current, body())
    assert canceled.is_set()
    assert effects(protocol) == before


@contextmanager
def review210_perturbation(protocol, kind):
    """Deliberately intervene in this disposable fixture, never product authority."""
    table = "duty_policy_heads" if kind == "skip-head" else "duty_policy_originals"
    event = "UPDATE" if kind == "skip-head" else "INSERT"
    if kind == "skip-head":
        body_sql = "RETURN NULL;"
    elif kind == "rewrite-original":
        body_sql = "NEW.original_bytes=convert_to(NEW.record::text,'UTF8'); "
    elif kind == "late-float":
        body_sql = (
            "NEW.record=jsonb_set(NEW.record,'{session_original,provider_revision}','1.0'::jsonb); "
            "NEW.original_bytes=convert_to(replace(convert_from(NEW.original_bytes,'UTF8'),"
            "'\"provider_revision\":1,','\"provider_revision\":1.0,'),'UTF8'); "
        )
    else:
        raise ValueError("Unknown fixture intervention")
    if kind != "skip-head":
        body_sql += "NEW.original_sha256=encode(sha256(NEW.original_bytes),'hex'); RETURN NEW;"
    with protocol.database.connect() as db:
        db.execute(
            "CREATE FUNCTION aep.review210_intervention() RETURNS trigger LANGUAGE plpgsql "
            "SET search_path=pg_catalog,aep AS $body$ BEGIN " + body_sql + " END $body$"
        )
        db.execute(
            "CREATE TRIGGER zz_review210_intervention BEFORE "
            + event
            + " ON aep."
            + table
            + " FOR EACH ROW EXECUTE FUNCTION aep.review210_intervention()"
        )
    try:
        yield
    finally:
        with protocol.database.connect() as db:
            db.execute("DROP TRIGGER zz_review210_intervention ON aep." + table)
            db.execute("DROP FUNCTION aep.review210_intervention()")


def test_review210_skipped_head_update_cannot_commit_withdrawal(protocol):
    assert post(protocol).status_code == 200
    before = effects(protocol)
    with review210_perturbation(protocol, "skip-head"):
        response = post(protocol, body("withdraw"))
    assert response.status_code == 409, (response.status_code, effects(protocol))
    assert effects(protocol) == before
    assert protocol.client.get(protocol.base).json()["current_state"] == "published"
    assert post(protocol, body("withdraw")).status_code == 200


def test_review210_noncanonical_original_insertion_rolls_back(protocol):
    before = effects(protocol)
    with review210_perturbation(protocol, "rewrite-original"):
        response = post(protocol)
    assert response.status_code >= 400, (response.status_code, effects(protocol))
    assert effects(protocol) == before
    assert protocol.client.get(protocol.base).status_code == 404
    assert post(protocol).status_code == 200


def test_review210_late_float_rewrite_cannot_bypass_canonical_constraint(protocol):
    before = effects(protocol)
    with review210_perturbation(protocol, "late-float"):
        response = post(protocol)
    assert response.status_code >= 400, (response.status_code, effects(protocol))
    assert effects(protocol) == before
    assert post(protocol).status_code == 200


def test_review210_direct_sql_original_without_head_transition_refuses_commit(protocol):
    assert post(protocol).status_code == 200
    before = effects(protocol)
    with pytest.raises(CheckViolation), authority(protocol) as current:
        insert_review210_withdrawal(current)
        assert current.db.execute("SELECT head_revision FROM aep.duty_policy_heads").fetchone() == (
            1,
        )
    assert effects(protocol) == before


def insert_review210_withdrawal(current, *, provider_revision=None):
    raw = current.db.execute("SELECT original_bytes FROM aep.duty_policy_originals").fetchone()[0]
    value = strict_json(bytes(raw))
    now = current.db.execute("SELECT clock_timestamp()").fetchone()[0]
    value["receipt"].update(
        head_revision=2, state_at_commit="withdrawn", recorded_at=now.isoformat()
    )
    if provider_revision is not None:
        value["session_original"]["provider_revision"] = provider_revision
    # The explicit unsafe-number test must reach SQL without the Python
    # canonicalizer stopping it first. All other paths use the real canonicalizer.
    changed = (
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
        if provider_revision == 2**53
        else canonical_json(value)
    )
    inserted = current.db.execute(
        "INSERT INTO aep.duty_policy_originals(tenant_id,application_project_id,policy_id,publication_id,head_revision,state,publisher_principal_id,session_hash,policy_bytes,policy_sha256,original_bytes,original_sha256,record,recorded_at) "
        "SELECT tenant_id,application_project_id,policy_id,publication_id,2,'withdrawn',publisher_principal_id,session_hash,policy_bytes,policy_sha256,%s,%s,%s,%s FROM aep.duty_policy_originals WHERE head_revision=1",
        (changed, sha(changed), Jsonb(value), now),
    )
    assert inserted.rowcount == 1


def test_review210_direct_sql_consistent_withdrawal_commits(protocol):
    assert post(protocol).status_code == 200
    with authority(protocol) as current:
        insert_review210_withdrawal(current)
        assert (
            current.db.execute(
                "UPDATE aep.duty_policy_heads SET head_revision=2,state='withdrawn' WHERE head_revision=1"
            ).rowcount
            == 1
        )
    assert effects(protocol)[:2] == (2, 1)
    assert protocol.client.get(protocol.base).json()["current_state"] == "withdrawn"


def test_review210_multiple_transitions_check_final_head_at_commit(protocol):
    with authority(protocol) as current:
        published = duty_policy_records.publish_or_withdraw(current, body())
        withdrawn = duty_policy_records.publish_or_withdraw(current, body("withdraw"))
        assert published["publication_id"] == withdrawn["publication_id"]
    assert effects(protocol)[:2] == (2, 1)
    assert protocol.client.get(protocol.base).json()["current_state"] == "withdrawn"


@pytest.mark.parametrize("revision", ["1", "0", True, False, 1.0, 0.0, -1, 2**53])
def test_review210_original_numbers_are_exact_safe_integers(protocol, revision):
    assert post(protocol).status_code == 200
    before = effects(protocol)
    with pytest.raises(CheckViolation), authority(protocol) as current:
        insert_review210_withdrawal(current, provider_revision=revision)
    assert effects(protocol) == before


def test_review210_closed_original_sql_matches_python_canonicalizer(protocol):
    assert post(protocol).status_code == 200
    with authority(protocol) as current:
        raw = current.db.execute("SELECT original_bytes FROM aep.duty_policy_originals").fetchone()[
            0
        ]
        value = strict_json(bytes(raw))
        query = sql.SQL(
            "SELECT convert_to({},'UTF8') FROM (SELECT %s::jsonb AS record) original"
        ).format(_original_canonical_sql())
        samples = [
            "",
            'quote" slash/ backslash\\',
            "\b\f\n\r\t",
            "".join(chr(code) for code in range(1, 32)),
            "é漢字",
            "😀\U00010000\U0010ffff",
            "\u2028\u2029",
            " leading and trailing ",
            "x" * 512,
        ]
        for sample in samples:
            value["session_original"]["subject"] = sample
            value["server_contract_identity"]["release_id"] = sample
            actual = current.db.execute(query, (Jsonb(value),)).fetchone()[0]
            assert bytes(actual) == canonical_json(value)

        for revision in (0, 1, 9, 10, 2**53 - 1):
            for key in ("provider_revision", "authorization_revision"):
                value["session_original"][key] = revision
            value["tenant_authorization_revision"] = revision
            value["project_authorization_revision"] = revision
            actual = current.db.execute(query, (Jsonb(value),)).fetchone()[0]
            assert bytes(actual) == canonical_json(value)

        for path in (
            ("schema_version",),
            ("receipt", "policy_revision"),
            ("receipt", "head_revision"),
        ):
            owner = value if len(path) == 1 else value[path[0]]
            previous = owner[path[-1]]
            owner[path[-1]] = 0
            assert current.db.execute(query, (Jsonb(value),)).fetchone()[0] is None
            owner[path[-1]] = previous


@pytest.mark.parametrize("already_published", [False, True], ids=["publication", "withdrawal"])
@pytest.mark.parametrize(
    "revisions",
    [
        (0, 1, 1, 1),
        (1, 0, 1, 1),
        (0, 0, 1, 1),
        (1, 1, 0, 1),
        (1, 1, 1, 0),
        (1, 1, 0, 0),
        (0, 0, 0, 0),
    ],
    ids=[
        "provider-zero",
        "principal-zero",
        "session-both-zero",
        "tenant-zero",
        "project-zero",
        "scope-both-zero",
        "all-zero",
    ],
)
def test_review212_authentic_zero_authority_publication_and_withdrawal(
    protocol, revisions, already_published
):
    if already_published:
        assert post(protocol).status_code == 200
    provider, principal, tenant, project = revisions
    # Explicit fixture preconditions only. A fresh real OIDC login below creates
    # the authentic retained session; no session rows or session originals are fabricated.
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        if provider == 0:
            db.execute(
                "INSERT INTO aep.federation_revisions(tenant_id,identity_provider_id,revision,record,profile) "
                "SELECT tenant_id,identity_provider_id,0,"
                "jsonb_set(jsonb_set(connection,'{revision}','0'::jsonb),'{active_revision}','0'::jsonb),profile "
                "FROM aep.identity_providers WHERE tenant_id=%s AND identity_provider_id=%s",
                (protocol.tenant, protocol.provider),
            )
        db.execute(
            "UPDATE aep.identity_providers SET revision=%s,connection=jsonb_set(jsonb_set(connection,'{revision}',to_jsonb(%s::bigint)),'{active_revision}',to_jsonb(%s::bigint)) WHERE tenant_id=%s AND identity_provider_id=%s",
            (provider, provider, provider, protocol.tenant, protocol.provider),
        )
        db.execute(
            "UPDATE aep.principals SET authorization_revision=%s WHERE tenant_id=%s AND principal_id=%s",
            (principal, protocol.tenant, protocol.person),
        )
        db.execute(
            "UPDATE aep.tenants SET authorization_revision=%s WHERE tenant_id=%s",
            (tenant, protocol.tenant),
        )
        db.execute(
            "UPDATE aep.access_projects SET record=jsonb_set(record,'{authorization_revision}',to_jsonb(%s::bigint)) WHERE tenant_id=%s AND application_project_id=%s",
            (project, protocol.tenant, protocol.project),
        )
    protocol.client.cookies.clear()
    logged_in, _ = protocol.login()
    assert logged_in.status_code == 303, logged_in.status_code
    response = protocol.client.get(
        "/v1/session", params={"application_project_id": protocol.project}
    )
    assert response.status_code == 200, response.status_code
    protocol.session = response.json()
    with authority(protocol) as current:
        live = current.context.authority
        assert (
            live.current_session.provider_revision,
            live.current_session.authorization_revision,
            live.tenant_authorization_revision,
            live.project_authorization_revision,
        ) == revisions
    response = post(protocol, body("withdraw") if already_published else body())
    assert response.status_code == 200, (response.status_code, revisions, already_published)
    if not already_published:
        with authority(protocol) as current:
            assert read_current_duty_policy(current).original_bytes
        assert post(protocol, body("withdraw")).status_code == 200
    view = protocol.client.get(protocol.base)
    assert view.status_code == 200
    assert view.json()["current_state"] == "withdrawn"
    assert effects(protocol)[:2] == (2, 1)
    latest = protocol.database.observe(
        "SELECT record FROM aep.duty_policy_originals WHERE tenant_id=%s AND head_revision=2",
        (protocol.tenant,),
    )[0][0]
    assert (
        latest["session_original"]["provider_revision"],
        latest["session_original"]["authorization_revision"],
        latest["tenant_authorization_revision"],
        latest["project_authorization_revision"],
    ) == revisions
