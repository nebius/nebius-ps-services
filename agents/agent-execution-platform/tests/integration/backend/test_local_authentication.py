"""Restricted-role authentication over the existing owned PG/HTTPS fixture.

No public route, external journal delivery or recovery opening is qualified.
Use --assert=plain to keep protected fixture values out of introspection.
"""

import asyncio
import hashlib
import secrets
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import psycopg
import pytest
from psycopg import sql
from psycopg.types.json import Jsonb
from tests.integration.backend.test_local_operators import database as database
from tests.integration.backend.test_local_operators import world as world

from ai_support.contracts import canonical_json
from ai_support.local_operators.common import ArgonNotStarted
from ai_support.local_operators.inputs import LocalOperatorError

pytestmark = pytest.mark.local_network


@pytest.mark.parametrize("change", ["expired", "advanced", "account-revised"])
def test_definite_unstarted_factor_settles_after_challenge_becomes_stale(
    world, monkeypatch, change
):
    world.enrolled()
    browser = secrets.token_urlsafe(32)
    challenge = world.run(world.auth.challenge(browser))

    async def refuse(*_args):
        with world.sql() as connection:
            if change == "account-revised":
                connection.execute(
                    "UPDATE aep.local_operators SET revision=revision+1 WHERE deployment_id=%s AND environment_id=%s",
                    world.scope.key(),
                )
            else:
                assignment = (
                    "created_at=transaction_timestamp()-interval '301 seconds',expires_at=transaction_timestamp()-interval '1 second'"
                    if change == "expired"
                    else "stage='mfa',password_at=clock_timestamp()"
                )
                connection.execute(
                    "UPDATE aep.local_challenges SET "
                    + assignment
                    + " WHERE deployment_id=%s AND environment_id=%s AND challenge_id=%s",
                    (*world.scope.key(), challenge["challenge_id"]),
                )
        raise ArgonNotStarted("Declared executor refusal")

    monkeypatch.setattr(world.auth.argon, "run", refuse)
    with pytest.raises(ArgonNotStarted):
        password(world, challenge, browser)
    assert world.rows(
        "SELECT status FROM aep.local_attempts WHERE deployment_id=%s AND environment_id=%s AND transaction_id=%s",
        (challenge["challenge_id"],),
    ) == [("failed",)]


@pytest.mark.parametrize("mismatch", ["challenge", "account", "kind"])
def test_reserved_attempt_cannot_complete_a_different_authentication(world, mismatch):
    world.enrolled()
    browser = secrets.token_urlsafe(32)
    challenge = world.run(world.auth.challenge(browser))
    data = dict(
        challenge_id=challenge["challenge_id"], browser_hmac=world.auth._hash("browser", browser)
    )
    begin = world.run(
        world.auth.call(
            "password_begin",
            **data,
            username="operator",
            account_hmac=world.auth._hash("account", "operator"),
            ip_hmac=world.auth._hash("ip", "192.0.2.22"),
        )
    )
    # Deliberate isolated-fixture corruption of the reserved attempt, never
    # producer setup or original-admission evidence.
    column = {"challenge": "transaction_id", "account": "account_key", "kind": "kind"}[mismatch]
    with world.sql() as connection:
        connection.execute(
            sql.SQL(
                "UPDATE aep.local_attempts SET {}=%s WHERE deployment_id=%s AND environment_id=%s AND attempt_id=%s"
            ).format(sql.Identifier(column)),
            (
                "recovery" if mismatch == "kind" else "different-binding",
                *world.scope.key(),
                begin["attempt_id"],
            ),
        )
    with pytest.raises(LocalOperatorError):
        world.run(
            world.auth.call("password_finish", **data, attempt_id=begin["attempt_id"], matches=True)
        )
    assert world.rows(
        "SELECT stage FROM aep.local_challenges WHERE deployment_id=%s AND environment_id=%s AND challenge_id=%s",
        (challenge["challenge_id"],),
    ) == [("password",)]
    assert world.rows(
        "SELECT status FROM aep.local_attempts WHERE deployment_id=%s AND environment_id=%s AND attempt_id=%s",
        (begin["attempt_id"],),
    ) == [("pending",)]


def password(world, challenge, browser, username="operator"):
    return world.run(
        world.auth.password(
            challenge["challenge_id"], browser, username, world.password, trusted_ip="192.0.2.22"
        )
    )


def login(world):
    _, output, _ = world.enrolled()
    challenge, browser = world.password_step()
    return world.run(
        world.auth.second_factor(challenge, browser, world.token(output), trusted_ip="192.0.2.22")
    )


@pytest.mark.parametrize(
    "statement",
    [
        "SELECT nonce_sha256 FROM aep.local_enrollments",
        "SELECT bootstrap_uid FROM aep.local_enrollments",
        "SELECT completed_enrollment FROM aep.local_platforms",
        "UPDATE aep.local_operators SET enabled=true",
        "UPDATE aep.local_enrollments SET state='confirmed'",
        "DELETE FROM aep.local_sessions",
        "TRUNCATE aep.local_challenges",
        "ALTER TABLE aep.local_challenges DISABLE TRIGGER ALL",
        "UPDATE aep.local_audit SET sequence=sequence",
        "DELETE FROM aep.local_outbox",
        "DELETE FROM aep.local_denials",
    ],
)
def test_runtime_has_no_installer_or_history_escalation(world, statement):
    with (
        world.database.connect(runtime=True) as connection,
        pytest.raises(psycopg.errors.InsufficientPrivilege),
    ):
        connection.execute(statement)
    with (
        world.database.connect(runtime=True) as connection,
        pytest.raises(psycopg.errors.InsufficientPrivilege),
    ):
        connection.execute(
            sql.SQL("SET ROLE {}").format(
                sql.Identifier(world.database.bindings["application"]["owner_role"])
            )
        )


def test_unbound_challenge_binds_unknown_once_and_cannot_adopt_later_account(world):
    browser = secrets.token_urlsafe(32)
    challenge = world.run(world.auth.challenge(browser))
    assert world.rows(
        "SELECT stage,account_key,operator_id FROM aep.local_challenges WHERE deployment_id=%s AND environment_id=%s"
    ) == [("unbound", None, None)]
    with pytest.raises(LocalOperatorError):
        password(world, challenge, browser)
    bound = world.rows(
        "SELECT stage,account_key,operator_id,enrollment_id,expires_at FROM aep.local_challenges WHERE deployment_id=%s AND environment_id=%s"
    )
    assert bound[0][:3] == ("password", world.auth._hash("account", "operator"), None)
    world.enrolled()
    with pytest.raises(LocalOperatorError):
        password(world, challenge, browser)
    assert (
        world.rows(
            "SELECT stage,account_key,operator_id,enrollment_id,expires_at FROM aep.local_challenges WHERE deployment_id=%s AND environment_id=%s"
        )
        == bound
    )
    assert world.count("local_sessions") == 0


def test_known_null_enrollment_observation_cannot_be_rebound_after_confirmation(world):
    receipt, output, _ = world.prepare()
    browser = secrets.token_urlsafe(32)
    challenge = world.run(world.auth.challenge(browser))
    with pytest.raises(LocalOperatorError):
        password(world, challenge, browser)
    row = world.rows(
        "SELECT operator_id,account_revision,enrollment_id FROM aep.local_challenges WHERE deployment_id=%s AND environment_id=%s"
    )[0]
    assert row[0] is not None and row[1:] == (1, None)
    world.confirm(receipt, output)
    attempts = world.count("local_attempts")
    with pytest.raises(LocalOperatorError):
        password(world, challenge, browser)
    assert world.count("local_attempts") == attempts


def test_different_usernames_race_for_exactly_one_binding(world):
    browser = secrets.token_urlsafe(32)
    challenge = world.run(world.auth.challenge(browser))
    barrier = threading.Barrier(2)

    def attempt(name):
        barrier.wait(5)
        with pytest.raises(LocalOperatorError):
            asyncio.run(
                world.auth.password(
                    challenge["challenge_id"],
                    browser,
                    name,
                    world.password,
                    trusted_ip="192.0.2.22",
                )
            )

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = [executor.submit(attempt, name) for name in ("first", "second")]
        for result in results:
            result.result(10)
    keys = world.rows(
        "SELECT account_key FROM aep.local_challenges WHERE deployment_id=%s AND environment_id=%s"
    )
    assert keys[0][0] in {
        world.auth._hash("account", "first"),
        world.auth._hash("account", "second"),
    }
    assert world.count("local_attempts") == 1


def test_capacity_refusal_commits_original_binding_without_factor(world, monkeypatch):
    key = world.auth._hash("account", "operator")
    with world.owner._transaction() as (connection, _):
        for _ in range(5):
            world.owner._reserve(connection, uuid.uuid4().hex, key, "password", "fixture-ip")

    async def forbidden(*_args):
        pytest.fail("Capacity refusal started factor work")

    monkeypatch.setattr(world.auth.argon, "run", forbidden)
    browser = secrets.token_urlsafe(32)
    challenge = world.run(world.auth.challenge(browser))
    with pytest.raises(LocalOperatorError):
        password(world, challenge, browser)
    assert world.rows(
        "SELECT stage,account_key,operator_id FROM aep.local_challenges WHERE deployment_id=%s AND environment_id=%s"
    ) == [("password", key, None)]
    with pytest.raises(LocalOperatorError):
        password(world, challenge, browser, "different")
    assert world.count("local_attempts") == 5


def test_lost_password_acknowledgment_does_not_repeat_transition(world):
    world.enrolled()
    browser = secrets.token_urlsafe(32)
    challenge = world.run(world.auth.challenge(browser))
    password(world, challenge, browser)  # The caller discards the acknowledged body.
    before = world.count("local_attempts"), world.count("local_audit")
    with pytest.raises(LocalOperatorError):
        password(world, challenge, browser)
    assert (world.count("local_attempts"), world.count("local_audit")) == before


@pytest.mark.parametrize("wrong", ["other-known", "unknown"])
def test_sensitive_wrong_name_is_bound_without_factor_and_cannot_be_corrected(
    world, monkeypatch, wrong
):
    material = login(world)
    if wrong == "other-known":
        world.enrolled(username=wrong)
    browser = secrets.token_urlsafe(32)
    challenge = world.run(
        world.auth.challenge(browser, purpose="sensitive", prior_session=material.reveal())
    )

    async def forbidden(*_args):
        pytest.fail("Mismatched sensitive account started factor work")

    monkeypatch.setattr(world.auth.argon, "run", forbidden)
    before = world.count("local_attempts")
    try:
        with pytest.raises(LocalOperatorError):
            password(world, challenge, browser, wrong)
        assert world.rows(
            "SELECT account_key,stage FROM aep.local_challenges WHERE deployment_id=%s AND environment_id=%s AND challenge_id=%s",
            (challenge["challenge_id"],),
        ) == [(world.auth._hash("account", wrong), "password")]
        with pytest.raises(LocalOperatorError):
            password(world, challenge, browser)
        assert world.count("local_attempts") == before
    finally:
        material.release()


def test_restricted_challenge_attempt_and_bucket_transitions(world):
    browser = secrets.token_urlsafe(32)
    challenge = world.run(world.auth.challenge(browser))
    with pytest.raises(LocalOperatorError):
        password(world, challenge, browser, "unknown")
    commands = [
        (
            "UPDATE aep.local_challenges SET account_key=%s WHERE deployment_id=%s AND environment_id=%s",
            ("f" * 64, *world.scope.key()),
        ),
        (
            "UPDATE aep.local_challenges SET stage='mfa',password_at=NULL WHERE deployment_id=%s AND environment_id=%s",
            world.scope.key(),
        ),
        (
            "UPDATE aep.local_attempts SET status='pending' WHERE deployment_id=%s AND environment_id=%s",
            world.scope.key(),
        ),
        (
            "DELETE FROM aep.local_buckets WHERE deployment_id=%s AND environment_id=%s",
            world.scope.key(),
        ),
    ]
    for statement, parameters in commands:
        with (
            world.database.connect(runtime=True) as connection,
            pytest.raises(psycopg.errors.RaiseException),
        ):
            connection.execute(statement, parameters)
    with world.sql() as connection:
        connection.execute(
            "UPDATE aep.local_buckets SET expires_at=clock_timestamp()-interval '1 second' WHERE deployment_id=%s AND environment_id=%s",
            world.scope.key(),
        )
    with world.database.connect(runtime=True) as connection:
        assert (
            connection.execute(
                "DELETE FROM aep.local_buckets WHERE deployment_id=%s AND environment_id=%s",
                world.scope.key(),
            ).rowcount
            == 2
        )


def test_replacement_facts_capture_previous_enrollment_and_recovery_consumption(world):
    first, _, _ = world.enrolled()
    receipt, output, _ = world.prepare(
        operator_id=first["operator_id"], expected_revision=first["revision"]
    )
    world.confirm(receipt, output)
    records = [
        row[0]
        for row in world.rows(
            "SELECT record FROM aep.local_audit WHERE deployment_id=%s AND environment_id=%s AND record->>'operation'='enrollment.confirm' ORDER BY sequence"
        )
    ]
    assert records[-1]["replay_facts"][0]["predecessor_enrollment_id"] == first["enrollment_id"]
    assert records[-1]["replay_facts"][0]["account_revision"] == 3
    challenge, browser = world.password_step()
    material = world.run(
        world.auth.second_factor(
            challenge, browser, output["recovery_codes"][0], trusted_ip="192.0.2.22", recovery=True
        )
    )
    material.release()
    records = [
        row[0]
        for row in world.rows(
            "SELECT record FROM aep.local_audit WHERE deployment_id=%s AND environment_id=%s AND record->>'operation' IN ('session.recovery','factor.result') ORDER BY sequence"
        )
    ]
    assert records[-2]["replay_facts"] == [
        {
            "kind": "recovery_slot_consumed",
            "operator_id": first["operator_id"],
            "enrollment_id": receipt["enrollment_id"],
            "slot": 0,
        }
    ]
    assert records[-1]["replay_facts"] == []


@pytest.mark.parametrize(
    "mutation",
    [
        "last_counter=last_counter-1",
        "consumed_slots=ARRAY[1,1]",
        "consumed_slots=ARRAY[10]",
        "consumed_slots=ARRAY[1,2]",
        "consumed_slots=ARRAY[1],last_counter=last_counter+1",
    ],
)
def test_restricted_counter_and_slot_guards(world, mutation):
    world.enrolled()
    with (
        world.database.connect(runtime=True) as connection,
        pytest.raises(psycopg.errors.RaiseException),
    ):
        connection.execute(
            sql.SQL(
                "UPDATE aep.local_enrollments SET {} WHERE deployment_id=%s AND environment_id=%s"
            ).format(sql.SQL(mutation)),
            world.scope.key(),
        )


@pytest.mark.parametrize(
    "mutation", ["revoked=false", "idle_expires_at=clock_timestamp()+interval '1 hour'"]
)
def test_revoked_session_cannot_be_revived_or_extended(world, mutation):
    material = login(world)
    try:
        with world.database.connect(runtime=True) as connection:
            connection.execute(
                "UPDATE aep.local_sessions SET revoked=true WHERE deployment_id=%s AND environment_id=%s",
                world.scope.key(),
            )
        with (
            world.database.connect(runtime=True) as connection,
            pytest.raises(psycopg.errors.RaiseException),
        ):
            connection.execute(
                sql.SQL(
                    "UPDATE aep.local_sessions SET {} WHERE deployment_id=%s AND environment_id=%s"
                ).format(sql.SQL(mutation)),
                world.scope.key(),
            )
    finally:
        material.release()


def test_runtime_event_actor_facts_and_head_are_exact(world):
    material = login(world)
    material.release()
    rows = world.rows(
        "SELECT previous_sha256,event_sha256,record FROM aep.local_audit WHERE deployment_id=%s AND environment_id=%s ORDER BY sequence"
    )
    runtime = world.database.bindings["application"]["runtime_role"]
    for previous, digest, record in rows:
        assert hashlib.sha256(canonical_json([previous, record])).hexdigest() == digest
        assert (
            record["replay_facts_version"] == 1
            and record["recovery_generation"] == world.scope.recovery_generation
        )
        if record["operation"].startswith("session."):
            assert record["actor"] == runtime
            assert [f["kind"] for f in record["replay_facts"]] == ["totp_consumed"]
        if record["operation"] == "factor.result":
            assert record["replay_facts"] == []
    confirm = next(record for _, _, record in rows if record["operation"] == "enrollment.confirm")
    assert confirm["replay_facts"][0]["predecessor_enrollment_id"] is None
    assert [f["kind"] for f in confirm["replay_facts"]] == ["enrollment_committed", "totp_consumed"]
    assert world.rows(
        "SELECT sequence,head_sha256 FROM aep.local_platforms WHERE deployment_id=%s AND environment_id=%s"
    ) == [(len(rows), rows[-1][1])]


@pytest.mark.parametrize("change", ["missing", "extra", "counter", "installer", "head"])
def test_restricted_audit_rejects_malformed_facts_and_unbound_head(world, change):
    material = login(world)
    material.release()
    previous = world.rows(
        "SELECT sequence,head_sha256 FROM aep.local_platforms WHERE deployment_id=%s AND environment_id=%s"
    )[0]
    record = world.rows(
        "SELECT record FROM aep.local_audit WHERE deployment_id=%s AND environment_id=%s AND record->>'operation'='session.login'"
    )[0][0]
    record["sequence"] = previous[0] + 1
    if change == "missing":
        record.pop("replay_facts")
    if change == "extra":
        record["replay_facts"][0]["unexpected"] = False
    if change == "counter":
        record["replay_facts"][0]["counter"] += 1
    if change == "installer":
        record["operation"] = "enrollment.confirm"
    with (
        world.database.connect(runtime=True) as connection,
        pytest.raises(psycopg.errors.RaiseException),
    ):
        if change == "head":
            connection.execute(
                "UPDATE aep.local_platforms SET sequence=sequence+1,head_sha256=%s WHERE deployment_id=%s AND environment_id=%s",
                ("f" * 64, *world.scope.key()),
            )
        else:
            connection.execute(
                "INSERT INTO aep.local_audit VALUES(%s,%s,%s,%s,%s,%s)",
                (*world.scope.key(), previous[0] + 1, previous[1], "e" * 64, Jsonb(record)),
            )
    assert world.rows(
        "SELECT sequence,head_sha256 FROM aep.local_platforms WHERE deployment_id=%s AND environment_id=%s"
    ) == [previous]


def test_database_record_size_failure_rolls_back_epoch_and_journal(world):
    material = login(world)
    material.release()
    before = world.rows(
        "SELECT epoch,sequence,head_sha256 FROM aep.local_platforms WHERE deployment_id=%s AND environment_id=%s"
    )[0]
    record = world.rows(
        "SELECT record FROM aep.local_audit WHERE deployment_id=%s AND environment_id=%s AND record->>'operation'='session.login'"
    )[0][0]
    record.update(sequence=before[1] + 1, epoch=before[0] + 1)
    # Valid timestamp whitespace preserves the semantic guard; only the existing
    # PostgreSQL byte CHECK rejects this oversized, otherwise matching event.
    record["occurred_at"] += " " * 5000
    counts = world.count("local_audit"), world.count("local_outbox")
    with (
        world.database.connect(runtime=True) as connection,
        pytest.raises(psycopg.errors.CheckViolation),
    ):
        connection.execute(
            "UPDATE aep.local_platforms SET epoch=epoch+1 WHERE deployment_id=%s AND environment_id=%s",
            world.scope.key(),
        )
        connection.execute(
            "INSERT INTO aep.local_audit VALUES(%s,%s,%s,%s,%s,%s)",
            (*world.scope.key(), before[1] + 1, before[2], "f" * 64, Jsonb(record)),
        )
    assert world.rows(
        "SELECT epoch,sequence,head_sha256 FROM aep.local_platforms WHERE deployment_id=%s AND environment_id=%s"
    ) == [before]
    assert (world.count("local_audit"), world.count("local_outbox")) == counts


@pytest.mark.parametrize("mutation", ["terminal", "future"])
def test_runtime_cannot_insert_terminal_or_future_challenge(world, mutation):
    browser = secrets.token_urlsafe(32)
    world.run(world.auth.challenge(browser))
    row = world.rows(
        "SELECT to_jsonb(c) FROM aep.local_challenges c WHERE deployment_id=%s AND environment_id=%s"
    )[0][0]
    row["challenge_id"] = uuid.uuid4().hex
    if mutation == "terminal":
        row["stage"] = "complete"
    else:
        now = world.database.observe("SELECT clock_timestamp()")[0][0]
        row.update(
            created_at=(now + timedelta(seconds=1)).isoformat(),
            expires_at=(now + timedelta(seconds=200)).isoformat(),
        )
    with (
        world.database.connect(runtime=True) as connection,
        pytest.raises(psycopg.errors.RaiseException),
    ):
        connection.execute(
            "INSERT INTO aep.local_challenges SELECT * FROM jsonb_populate_record(NULL::aep.local_challenges,%s)",
            (Jsonb(row),),
        )


def test_consumed_recovery_slot_cannot_be_removed(world):
    _, output, _ = world.enrolled()
    challenge, browser = world.password_step()
    material = world.run(
        world.auth.second_factor(
            challenge, browser, output["recovery_codes"][0], trusted_ip="192.0.2.22", recovery=True
        )
    )
    material.release()
    with (
        world.database.connect(runtime=True) as connection,
        pytest.raises(psycopg.errors.RaiseException),
    ):
        connection.execute(
            "UPDATE aep.local_enrollments SET consumed_slots='{}' WHERE deployment_id=%s AND environment_id=%s",
            world.scope.key(),
        )
    assert world.rows(
        "SELECT consumed_slots FROM aep.local_enrollments WHERE deployment_id=%s AND environment_id=%s"
    ) == [([0],)]
