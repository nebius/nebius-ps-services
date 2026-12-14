"""Genuine original/key authentication after declared installer-custody retirement.

Run --assert=plain. The product creates schema, enrollment, challenge, attempts,
factor consumption and sessions. Fixture mutations are explicit negative trials.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import secrets
import subprocess
import time
from contextlib import suppress
from pathlib import Path

import pytest
from tests.fixtures.installation_target import protected
from tests.integration.test_original_local_operators import (
    arguments,
    confirm_native,
    prepare_native,
    provision,
    token,
)
from tests.integration.test_original_local_operators import (
    current_package_resources as current_package_resources,
)
from tests.integration.test_original_local_operators import (
    objects as objects,
)
from tests.integration.test_original_local_operators import (
    package_resources as package_resources,
)
from tests.integration.test_original_local_operators import (
    trial as trial,
)
from tests.integration.test_original_local_operators import (
    verifier as verifier,
)

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import runtime_authentication as operation
from ai_support.local_operators.inputs import LocalOperatorError
from ai_support.local_operators.installation import lock_platform
from ai_support.local_operators.journal import digest
from ai_support.local_operators.runtime_transaction_io import RuntimeAuthenticationChildOwner

pytestmark = pytest.mark.local_network


def prepared_runtime(trial):
    root = provision(trial)
    prepared = prepare_native(trial, root)
    confirm_native(trial, root, prepared)
    # Custodian fixture handoff, after genuine producer enrollment. No SQL or
    # challenge state is populated by this fixture operation.
    protected(
        root / "runtime-database-custody.json",
        canonical_json(
            {
                "format": "aep.runtime-database-custody.v1",
                "database_authority_sha256": digest(
                    (root / "database-authority.json").read_bytes()
                ),
                "profile_sha256": trial.authority["profile_sha256"],
                "runtime_secret_ref": trial.binding["runtime_secret_ref"],
            }
        ),
    )
    protected(
        root / "runtime-database-password",
        trial.database.credential_files[trial.binding["runtime_secret_ref"]].read_bytes(),
    )
    (root / "database-password").unlink()
    bootstrap = strict_json(trial.journal.profile)["spec"]["human_access"]["bootstrap_secret_ref"]
    trial.journal.target.secrets.pop(bootstrap["secret_name"]).unlink()
    return root, prepared, bootstrap["secret_name"]


def assert_quiet(owner, values):
    assert not owner.active and owner.stop.is_set()
    assert not owner.sql._pending and not owner.sql._lock.locked()
    assert owner._sql_close.done() and owner._argon_close.done()
    assert owner.http.resolver._client.is_closed
    assert owner.key._owner.closed
    assert not owner.lineage.active
    assert not owner.lineage.owners.sql._pending and not owner.lineage.owners.sql._lock.locked()
    assert not values["witness"]._active and values["witness"]._git is None
    assert not values["witness"]._lock.locked()


@pytest.fixture
def child_returns(monkeypatch, record_property):
    observed = []
    actual = subprocess.Popen

    def launch(argv, *args, **kwargs):
        child = actual(argv, *args, **kwargs)
        if (
            isinstance(argv, list)
            and "ai_support.local_operators.runtime_transaction_child" in argv
        ):
            observed.append((child.pid, Path(kwargs["cwd"])))
        return child

    monkeypatch.setattr(subprocess, "Popen", launch)

    def check():
        for pid, directory in observed:
            with pytest.raises(ProcessLookupError):
                os.kill(pid, 0)
            assert not directory.exists()
        record_property(
            "runtime_auth_return_boundary",
            json.dumps(
                {
                    "absent_pids": [pid for pid, _ in observed],
                    "absent_attempt_directories": [str(path) for _, path in observed],
                    "before_fixture_cleanup": True,
                    "before_event_loop_shutdown": True,
                }
            ),
        )

    return check


def invoke(trial, root, action, *args, child_returns, factor_output=None, **kwargs):
    values = arguments(trial, root)

    async def execute():
        owner = None
        try:
            try:
                async with operation.original_local_authentication(**values) as service:
                    owner = service._owner
                    selected = args
                    if factor_output is not None:
                        assert action == "second_factor"
                        selected = (*args[:2], token(trial, factor_output))
                    result = await getattr(service, action)(*selected, **kwargs)
                    with pytest.raises(LocalOperatorError):
                        await service.challenge("reuse-denied")
            finally:
                if owner is not None:
                    assert_quiet(owner, values)
                assert not values["witness"]._active
                child_returns()
            return result
        finally:
            # Recovery follows the return oracle; it never makes a failed
            # product-cleanup assertion pass.
            if owner is not None:
                assert await owner.close()
            assert values["witness"].close()

    return asyncio.run(execute())


def password_step(trial, root, material, child_returns):
    browser = secrets.token_urlsafe(32)
    challenge = invoke(trial, root, "challenge", browser, child_returns=child_returns)
    result = invoke(
        trial,
        root,
        "password",
        challenge["challenge_id"],
        browser,
        "operator",
        material,
        trusted_ip="192.0.2.22",
        child_returns=child_returns,
    )
    assert result["stage"] == "mfa_required"
    return challenge["challenge_id"], browser


def test_genuine_totp_recovery_and_session_refresh_without_installer_custody(
    trial, child_returns, record_property
):
    record_property(
        "runtime_authentication_product_origin", str(Path(operation.__file__).resolve())
    )
    root, prepared, bootstrap = prepared_runtime(trial)
    _, output, material = prepared
    start = len(trial.journal.target.secret_events)
    # Confirmation consumes its TOTP counter. Wait outside admission, then
    # derive the fresh code only after the factor action has entered.
    end = time.monotonic() + 35
    while True:
        current, consumed = trial.database.observe(
            "SELECT floor(extract(epoch from clock_timestamp())/30)::bigint,last_counter FROM aep.local_enrollments WHERE state='confirmed'"
        )[0]
        if current > consumed:
            break
        assert time.monotonic() < end
        time.sleep(0.1)
    first = recovery_session = None
    try:
        challenge, browser = password_step(trial, root, material, child_returns)
        first = invoke(
            trial,
            root,
            "second_factor",
            challenge,
            browser,
            None,
            factor_output=output,
            trusted_ip="192.0.2.22",
            child_returns=child_returns,
        )
        observed = invoke(
            trial,
            root,
            "current_session",
            first.reveal(),
            sensitive=True,
            child_returns=child_returns,
        )
        assert observed["authority"] == "authenticated" and observed["revision"] == 2
        challenge, browser = password_step(trial, root, material, child_returns)
        recovery_session = invoke(
            trial,
            root,
            "second_factor",
            challenge,
            browser,
            output["recovery_codes"][0],
            recovery=True,
            trusted_ip="192.0.2.22",
            child_returns=child_returns,
        )
        assert recovery_session.authority == "recovery_only"
        assert (
            invoke(
                trial,
                root,
                "current_session",
                recovery_session.reveal(),
                child_returns=child_returns,
            )["authority"]
            == "recovery_only"
        )
        with pytest.raises(LocalOperatorError):
            invoke(
                trial,
                root,
                "current_session",
                recovery_session.reveal(),
                sensitive=True,
                child_returns=child_returns,
            )
        assert trial.database.observe(
            "SELECT authority,revoked FROM aep.local_sessions ORDER BY created_at"
        ) == [("authenticated", True), ("recovery_only", False)]
        assert trial.database.observe(
            "SELECT consumed_slots FROM aep.local_enrollments WHERE state='confirmed'"
        ) == [([0],)]
        assert trial.database.observe(
            "SELECT count(*) FROM aep.local_attempts WHERE status='pending'"
        ) == [(0,)]
        assert not (root / "database-password").exists()
        assert all(
            method == "GET" and name != bootstrap
            for method, name, _ in trial.journal.target.secret_events[start:]
        )
    finally:
        if first is not None:
            first.release()
        if recovery_session is not None:
            recovery_session.release()


@pytest.mark.parametrize("fault", ["key", "runtime-password"])
def test_custody_drift_after_reservation_never_completes_or_refunds(
    trial, child_returns, monkeypatch, fault
):
    root, prepared, _ = prepared_runtime(trial)
    browser = secrets.token_urlsafe(32)
    challenge = invoke(trial, root, "challenge", browser, child_returns=child_returns)
    actual = operation._AuthenticationOwner.call
    steps = []

    async def drift(owner, action, **data):
        result = await actual(owner, action, **data)
        steps.append(action)
        if action == "password_begin":
            if fault == "key":
                ref = strict_json(trial.journal.profile)["spec"]["human_access"][
                    "local_binding_key_ref"
                ]
                secret = trial.journal.target.secret(ref["secret_name"])
                secret["data"][ref["key"]] = base64.b64encode(secrets.token_bytes(32)).decode()
                trial.journal.target.persist_secret(ref["secret_name"], secret)
            else:
                protected(root / "runtime-database-password", b"declared-invalid-runtime-password")
        return result

    monkeypatch.setattr(operation._AuthenticationOwner, "call", drift)
    with pytest.raises((ValueError, RuntimeError)):
        invoke(
            trial,
            root,
            "password",
            challenge["challenge_id"],
            browser,
            "operator",
            prepared[2],
            trusted_ip="192.0.2.22",
            child_returns=child_returns,
        )
    assert steps == ["password_begin"]
    assert trial.database.observe(
        "SELECT status FROM aep.local_attempts WHERE kind='password'"
    ) == [("pending",)]
    assert trial.database.observe("SELECT stage FROM aep.local_challenges") == [("password",)]
    assert trial.database.observe("SELECT count(*) FROM aep.local_sessions") == [(0,)]


def test_actual_sql_predicate_rejects_schema_drift_after_parent_freshness(
    trial, child_returns, monkeypatch
):
    root, _, _ = prepared_runtime(trial)
    actual = RuntimeAuthenticationChildOwner.run
    boundaries = []

    def drift(owner, payload, action, *args):
        assert action == "challenge"
        with trial.database.connect() as connection:
            connection.execute("ALTER TABLE aep.application_schema_origin DISABLE TRIGGER USER")
            connection.execute("DELETE FROM aep.application_schema_origin")
        boundaries.append(action)
        return actual(owner, payload, action, *args)

    monkeypatch.setattr(RuntimeAuthenticationChildOwner, "run", drift)
    with pytest.raises(LocalOperatorError):
        invoke(trial, root, "challenge", "declared-schema-fault", child_returns=child_returns)
    assert boundaries == ["challenge"]
    assert trial.database.observe("SELECT count(*) FROM aep.local_challenges") == [(0,)]


def test_actual_waiting_runtime_sql_child_is_gone_before_cancellation_returns(
    trial, child_returns, monkeypatch
):
    root, _, _ = prepared_runtime(trial)
    values, before = arguments(trial, root), trial.rows()
    actual = RuntimeAuthenticationChildOwner.run

    def blocked(owner, payload, action, *args):
        assert action == "challenge"
        with trial.database.connect() as connection:
            lock_platform(connection, trial.journal.scope.key())
            return actual(owner, payload, action, *args)

    monkeypatch.setattr(RuntimeAuthenticationChildOwner, "run", blocked)

    async def scenario():
        holder = {}

        async def action():
            async with operation.original_local_authentication(**values) as service:
                holder["owner"] = service._owner
                return await service.challenge("cancelled-runtime-challenge")

        task = asyncio.create_task(action())
        try:
            end = time.monotonic() + 240
            while True:
                assert not task.done() and time.monotonic() < end
                owner = holder.get("owner")
                waiting = await asyncio.to_thread(
                    trial.database.observe,
                    "SELECT pid FROM pg_stat_activity WHERE application_name='aep-runtime-authentication' AND wait_event='advisory'",
                )
                if owner is not None and owner.sql._lock.locked() and waiting:
                    break
                await asyncio.sleep(0.05)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(asyncio.shield(task), 20)
            assert_quiet(owner, values)
            child_returns()
            assert not trial.database.observe(
                "SELECT pid FROM pg_stat_activity WHERE application_name='aep-runtime-authentication'"
            )
        finally:
            if not task.done():
                task.cancel()
                with suppress(BaseException):
                    await task
            if "owner" in holder:
                assert await holder["owner"].close()
            assert values["witness"].close()

    asyncio.run(scenario())
    assert trial.rows() == before
    assert trial.database.observe("SELECT count(*) FROM aep.local_challenges") == [(0,)]
