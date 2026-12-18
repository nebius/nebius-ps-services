"""Real signed originals and TLS database custody; run with --assert=plain.

Product creation precedes each checkpoint. Negative fixture mutations are
explicit trials. Protected snapshots stay in memory, never assertion reports.
"""

import asyncio
import time
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict
from tests.fixtures.installation_target import protected
from tests.integration import test_original_local_operators as operator_tests
from tests.integration.backend.test_credential_connections import observe_owned
from tests.integration.test_installation_database import (
    current_package_resources as current_package_resources,
)
from tests.integration.test_installation_database import objects as objects
from tests.integration.test_installation_database import package_resources as package_resources
from tests.integration.test_installation_database import run as initialize
from tests.integration.test_installation_database import trial as trial
from tests.integration.test_installation_database import verifier as verifier
from tests.integration.test_installation_database import verify_complete
from tests.integration.test_original_journal_observation import snapshot
from tests.integration.test_original_local_operators import provision as seal_provision
from tests.integration.test_original_mutation_seal import child_returns as child_returns
from tests.integration.test_original_mutation_seal import invoke as seal
from tests.integration.test_original_mutation_seal import seal_delta

from ai_support.contracts import canonical_json, strict_json
from ai_support.db.installation_schema import lock_schema
from ai_support.deployment_control import configuration_database as product
from ai_support.local_operators.installation import lock_platform

pytestmark = pytest.mark.local_network
seal_trial = operator_tests.trial


def provision(trial):
    root = trial.provision()
    verify_complete(trial, root, initialize(trial, root))
    return root


def admin(trial):
    options = conninfo_to_dict(trial.database.admin_url)
    options["dbname"] = "application_db"
    return psycopg.connect(**options)


@pytest.fixture
def connections(monkeypatch):
    """Instrumentation observes actual owned connections without replacing them."""

    class Captured(list):
        trial = None

        def __init__(self):
            super().__init__()
            self.identities = {}

    captured = Captured()
    actual = product._ConfigurationDatabase._connect

    def connect(owner):
        try:
            return actual(owner)
        finally:
            if owner._opened_connection is not None:
                captured.append(owner)
                captured.identities[id(owner)] = backend(captured.trial, owner)

    monkeypatch.setattr(product._ConfigurationDatabase, "_connect", connect)
    return captured


def backend(trial, owner):
    connection = owner._opened_connection
    pid = connection.info.backend_pid
    rows = trial.database.observe(
        "SELECT backend_start,usename,datname FROM pg_stat_activity WHERE pid=%s", (pid,)
    )
    assert len(rows) == 1
    started, user, database = rows[0]
    assert user == trial.binding["migration_role"] and database == trial.binding["database_name"]
    tls = trial.database.observe("SELECT ssl FROM pg_stat_ssl WHERE pid=%s", (pid,))
    assert tls == [(True,)]
    observe_owned(
        "configuration-connection-created",
        container=trial.database.container_id,
        backend_pid=pid,
        backend_start=started.isoformat(),
    )
    return pid, started


def quiet(trial, owners, identities, values):
    assert not values["witness"]._active
    for owner in owners:
        assert not owner._active and owner._stop.is_set() and not owner._workers
        assert owner._opened_connection.closed
        assert owner._cleanup_task.done() and owner._cleanup_task.result() is True
        assert not owner._directory.exists()
        assert owner._lineage.owners.client.quiet
    for pid, started in identities:
        deadline = time.monotonic() + 2
        while trial.database.observe(
            "SELECT 1 FROM pg_stat_activity WHERE pid=%s AND backend_start=%s", (pid, started)
        ):
            assert time.monotonic() < deadline
            time.sleep(0.02)
        observe_owned(
            "configuration-connection-absent",
            container=trial.database.container_id,
            backend_pid=pid,
            backend_start=started.isoformat(),
            closed=True,
        )


@asynccontextmanager
async def opened(trial, root, connections):
    values = {**trial.arguments(root), "expires_at": datetime.now(UTC) + timedelta(seconds=410)}
    start = len(connections)
    connections.trial = trial
    try:
        try:
            assert values.pop("domain") == "application_db"
            async with product.original_configuration_database(**values) as owner:
                yield owner, values
        finally:
            # Check product return before fallback cleanup or event-loop shutdown.
            quiet(
                trial,
                connections[start:],
                [connections.identities[id(owner)] for owner in connections[start:]],
                values,
            )
    finally:
        for owner in connections[start:]:
            assert await owner.close()
        assert values["witness"].close()


def test_actual_original_connection_repeated_observation_is_unchanged(trial, connections):
    root = provision(trial)
    before = snapshot(trial, root)

    async def run():
        async with opened(trial, root, connections) as (owner, _):
            origin = strict_json(owner._lineage.payload_raw)["schema"]["origin"]
            assert origin["target_version"] == 72 and origin["postconditions_version"] == 22
            first, second = await owner.observe(), await owner.observe()
            assert first == second
            assert (
                first.state == "present" and first.operation_id == trial.authority["operation_id"]
            )
            assert first.implementation == "binary" and 180000 <= first.libpq_version < 190000
        with pytest.raises(product.ConfigurationDatabaseError):
            await owner.observe()

    asyncio.run(run())
    assert len(connections) == 1 and snapshot(trial, root) == before


def test_fresh_custody_is_never_initialized(trial, connections):
    root = trial.provision()
    before = snapshot(trial, root)

    async def run():
        with pytest.raises(ValueError):
            async with opened(trial, root, connections):
                pytest.fail("Uninitialized origin exposed a connection owner")

    asyncio.run(run())
    assert not connections and snapshot(trial, root) == before and trial.schema_absent()


@pytest.mark.parametrize("fault", ["locator", "foreign-locator", "authority", "pin", "schema"])
def test_missing_or_changed_originals_are_not_repaired(trial, connections, fault):
    root = provision(trial)
    # Fault setup only; this deliberately invalid state is never positive proof.
    if fault == "locator":
        (root / "journal-installation.json").unlink()
    elif fault == "foreign-locator":
        path = root / "journal-installation.json"
        value = strict_json(path.read_bytes())
        value["pin_uid"] = "foreign-installation-pin"
        protected(path, canonical_json(value))
    elif fault == "authority":
        path = root / "database-authority.json"
        value = strict_json(path.read_bytes())
        value["operation_id"] = "foreign-original-operation"
        protected(path, canonical_json(value))
    else:
        with admin(trial) as connection:
            connection.execute("SET session_replication_role=replica")
            if fault == "pin":
                connection.execute("DELETE FROM aep.local_journal_pins")
            else:
                connection.execute("DELETE FROM aep.application_schema_origin")
    before = snapshot(trial, root)

    async def run():
        with pytest.raises(ValueError):
            async with opened(trial, root, connections):
                pytest.fail("Altered origin exposed a connection owner")

    asyncio.run(run())
    assert snapshot(trial, root) == before


def test_genuinely_sealed_original_is_rejected(seal_trial, child_returns, connections):
    root = seal_provision(seal_trial)
    before = snapshot(seal_trial, root)
    result = seal(seal_trial, root, child_returns)
    after = snapshot(seal_trial, root)
    seal_delta(before, after, result["seal"])

    async def run():
        with pytest.raises(product.ConfigurationDatabaseError):
            async with opened(seal_trial, root, connections):
                pytest.fail("Sealed original exposed a mutable connection owner")

    asyncio.run(run())
    assert connections and snapshot(seal_trial, root) == after


def test_actual_migration_identity_loss_refuses_existing_connection(trial, connections):
    root = provision(trial)
    before = snapshot(trial, root)
    owner_role = sql.Identifier(trial.binding["owner_role"])
    login = sql.Identifier(trial.binding["migration_role"])

    async def run():
        with pytest.raises(product.ConfigurationDatabaseError):
            async with opened(trial, root, connections) as (owner, _):
                with admin(trial) as fixture:
                    fixture.execute(sql.SQL("REVOKE {} FROM {}").format(owner_role, login))
                await owner.observe()

    try:
        asyncio.run(run())
        assert snapshot(trial, root) == before
    finally:
        # Recovery after the refusal and return oracles; no observation retrial.
        with admin(trial) as fixture:
            fixture.execute(sql.SQL("GRANT {} TO {} WITH INHERIT FALSE").format(owner_role, login))


@pytest.mark.parametrize("guard", ["schema", "platform"])
def test_cancellation_after_actual_lock_wait_joins_connection(trial, connections, guard):
    root = provision(trial)
    before = snapshot(trial, root)

    async def run():
        with pytest.raises((product.ConfigurationDatabaseError, asyncio.CancelledError)):
            async with opened(trial, root, connections) as (owner, values):
                # Independent blocker is explicit contention fixture setup.
                with admin(trial) as blocker:
                    if guard == "schema":
                        lock_schema(blocker)
                    else:
                        lock_platform(blocker, trial.journal.scope.key())
                    action = asyncio.create_task(owner.observe())
                    try:
                        deadline = time.monotonic() + 15
                        while not trial.database.observe(
                            "SELECT 1 FROM pg_stat_activity WHERE pid=%s AND wait_event_type='Lock'",
                            (owner._opened_connection.info.backend_pid,),
                        ):
                            assert not action.done() and time.monotonic() < deadline
                            await asyncio.sleep(0.02)
                        values["cancel_event"].set()
                        # Do not release the fixture lock to pre-satisfy product cleanup.
                        await action
                        pytest.fail("Cancelled SQL observation returned success")
                    finally:
                        await asyncio.gather(action, return_exceptions=True)

    asyncio.run(run())
    assert snapshot(trial, root) == before
