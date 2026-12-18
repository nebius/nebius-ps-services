"""Controlled TLS/WSS, genuine credential command and unnumbered fixture SQL proof."""

import asyncio
import dataclasses
import json
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from psycopg.errors import CheckViolation, InsufficientPrivilege
from tests.fixtures.lifecycle_identity import Listener, protected, request
from tests.fixtures.worker_registration import ControlledWorker, evidence
from tests.fixtures.worker_registration import database as database
from tests.fixtures.worker_registration import protocol as protocol
from tests.unit.test_worker_credential_contract import csr, issue, pem

from ai_support.contracts import canonical_json
from ai_support.db.migrate import migrate
from ai_support.deployment_control import registry
from ai_support.deployment_control import worker_registration as registrar
from ai_support.deployment_control.worker_registration_current import SELECT_BINDING
from ai_support.deployment_control.worker_registration_migration import (
    verify_schema,
)

pytestmark = pytest.mark.local_network


class Reader:
    def __init__(self, protocol):
        self.protocol = protocol
        self.current = None

    def run(self, scope, _unused):
        p = self.protocol
        with p.database.connect(runtime=True) as connection, connection.transaction():
            registry._bounds(connection)
            self.current = registrar.read_current_worker(
                connection,
                scope,
                binding=p.database.bindings["application"],
                deployment_id=p.expected["deployment_id"],
                environment_id=p.expected["environment_id"],
            )
            return {"registration_id": self.current.registration_id}


def test_genuine_registrar_atomic_records_and_actual_mtls_current_reader(protocol):
    async def trial():
        async with protocol.running():
            metadata = await protocol.prepare()
            assert "csr_pem" not in metadata
            assert protocol.counts() == (0, 0, 0)
            receipt = await protocol.register()
            assert protocol.exec_operations == ["prepare", "prepare", "install"]
            assert protocol.counts() == (1, 1, 1)
            assert set(receipt) == {
                "command_id",
                "request_sha256",
                "registration_id",
                "action",
                "deployment_id",
                "environment_id",
                "expected_revision",
                "revision",
                "migration_role",
                "recorded_at",
                "enrollment_sha256",
                "certificate_sha256",
                "evidence_sha256",
            }
            before = len(protocol.exec_operations)
            assert await protocol.register() == receipt
            assert len(protocol.exec_operations) == before
        return receipt

    receipt = asyncio.run(trial())
    observed = protocol.database.observe(
        "SELECT enrollment_bytes,enrollment_sha256,evidence_bytes,evidence_sha256 "
        "FROM aep.case_worker_bindings WHERE registration_id=%s",
        (receipt["registration_id"],),
    )[0]
    assert bytes(observed[0]) == canonical_json(protocol.expected)
    assert observed[1] == receipt["enrollment_sha256"] and observed[3] == receipt["evidence_sha256"]
    proof = json.loads(bytes(observed[2]))
    assert proof["install_response"]["operation"] == "install"
    reader = Reader(protocol)
    with Listener(protocol.issuer, reader) as listener:
        with listener.client(
            (protocol.chain_file, protocol.private / "prepared/key.pem")
        ) as client:
            assert request(client)[0] == 200
        assert reader.current.enrollment_bytes == bytes(observed[0])
        with pytest.raises(dataclasses.FrozenInstanceError):
            reader.current.revision = 2
        other = protocol.issuer.issue()
        with listener.client(other[:2]) as client:
            assert request(client)[0] == 403
    assert (
        protocol.database.observe(
            SELECT_BINDING + "WHERE registration_id=%s", (receipt["registration_id"],)
        )[0][6]
        == 1
    )


def revoke(protocol):
    value = {
        name: protocol.expected[name]
        for name in ("registration_id", "deployment_id", "environment_id")
    }
    value.update(command_id=uuid.uuid4().hex, expected_revision=1)
    return registry.operate(
        protocol.database.bindings["application"],
        protocol.database.migration_urls["application_db"],
        "revoke",
        canonical_json(value),
    )


@pytest.mark.parametrize("expired", [False, True])
def test_historical_retry_survives_revocation_or_expiry_without_network(protocol, expired):
    async def trial():
        if expired:
            protocol.expected["expires_at"] = (datetime.now(UTC) + timedelta(seconds=4)).strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            )
            protocol.worker_file.write_bytes(canonical_json(protocol.expected))
        async with protocol.running():
            await protocol.prepare()
            receipt = await protocol.register()
        if expired:
            until = datetime.fromisoformat(protocol.expected["expires_at"].replace("Z", "+00:00"))
            await asyncio.sleep(max(0, (until - datetime.now(UTC)).total_seconds()) + 0.05)
        else:
            assert revoke(protocol)["revision"] == 2
        count = len(protocol.exec_operations)
        assert await protocol.register() == receipt  # Listener has already closed.
        assert len(protocol.exec_operations) == count

    asyncio.run(trial())
    with (
        Listener(protocol.issuer, Reader(protocol)) as listener,
        listener.client((protocol.chain_file, protocol.private / "prepared/key.pem")) as client,
    ):
        assert request(client)[0] == 403


def test_exact_concurrent_retry_has_one_tuple_and_one_historical_receipt(protocol):
    async def trial():
        async with protocol.running():
            await protocol.prepare()
            results = await asyncio.gather(protocol.register(), protocol.register())
            assert results[0] == results[1]
            assert protocol.counts() == (1, 1, 1)

    asyncio.run(trial())


@pytest.mark.parametrize("cross_scope", [False, True])
def test_changed_intent_command_race_has_one_winner_across_scopes(protocol, cross_scope):
    child = protocol.directory / "competitor"
    child.mkdir(mode=0o700)
    overrides = {"command_id": protocol.expected["command_id"]}
    if cross_scope:
        overrides["environment_id"] = "another-environment"
    competitor = ControlledWorker(child, protocol.database, overrides)

    async def trial():
        async with protocol.running(), competitor.running():
            await asyncio.gather(protocol.prepare(), competitor.prepare())
            results = await asyncio.gather(
                protocol.register(), competitor.register(), return_exceptions=True
            )
            assert sum(type(result) is dict for result in results) == 1
            failures = [result for result in results if isinstance(result, Exception)]
            assert len(failures) == 1 and isinstance(failures[0], ValueError)
            assert "identity conflict" in str(failures[0])
            assert sorted((protocol.counts(), competitor.counts())) == [(0, 0, 0), (1, 1, 1)]

    asyncio.run(trial())


@pytest.mark.parametrize("revoked", [False, True])
def test_shared_fingerprint_uniqueness_includes_other_roles_and_revoked_rows(protocol, revoked):
    async def trial():
        async with protocol.running():
            await protocol.prepare()
            value = {
                "command_id": uuid.uuid4().hex,
                "registration_id": uuid.uuid4().hex,
                "expected_revision": 0,
                "deployment_id": protocol.expected["deployment_id"],
                "environment_id": protocol.expected["environment_id"],
                "service_role": "model-gateway",
                "instance_id": "fixture-other-role",
                "expires_at": protocol.expected["expires_at"],
            }
            registry.operate(
                protocol.database.bindings["application"],
                protocol.database.migration_urls["application_db"],
                "register",
                canonical_json(value),
                pem(protocol.certificate),
            )
            if revoked:
                original = {
                    name: value[name]
                    for name in ("registration_id", "deployment_id", "environment_id")
                }
                original.update(command_id=uuid.uuid4().hex, expected_revision=1)
                registry.operate(
                    protocol.database.bindings["application"],
                    protocol.database.migration_urls["application_db"],
                    "revoke",
                    canonical_json(original),
                )
            with pytest.raises(ValueError, match="transaction unresolved"):
                await protocol.register()
            assert protocol.counts() == (0, 0, 0)

    asyncio.run(trial())


@pytest.mark.parametrize("fault", ["replacement", "mount", "key", "chain", "unknown", "recovery"])
def test_original_custody_or_unknown_exec_refuses_without_sql_tuple(protocol, fault):
    async def trial():
        async with protocol.running():
            await protocol.prepare()
            if fault in {"replacement", "unknown"}:
                protocol.behavior = fault
            elif fault == "mount":
                protocol.objects["pod"]["spec"]["volumes"][0] = {
                    "name": "aep-worker-identity",
                    "hostPath": {"path": "/tmp"},
                }
            elif fault == "key":
                (protocol.private / "prepared/key.pem").write_bytes(b"changed key")
            elif fault == "chain":
                _, different = csr()
                certificate = issue(different, (protocol.issuer.key, protocol.issuer.certificate))
                protocol.chain_file.write_bytes(
                    pem(certificate) + protocol.issuer.path.read_bytes()
                )
            else:
                protocol.after_install = lambda: protocol.recovery_file.write_bytes(
                    canonical_json({"recovery_generation": "changed"})
                )
            with pytest.raises(ValueError) as failure:
                await protocol.register()
            if fault == "unknown":
                assert failure.value.outcome_unknown is True
                assert (protocol.private / "installed/chain.pem").exists()
            assert protocol.counts() == (0, 0, 0)

    asyncio.run(trial())


def test_missing_project_rolls_back_all_three_inserts(protocol):
    protocol.expected["application_project_id"] = "missing-project"
    protocol.worker_file.write_bytes(canonical_json(protocol.expected))

    async def trial():
        async with protocol.running():
            await protocol.prepare()
            with pytest.raises(ValueError, match="transaction unresolved"):
                await protocol.register()
            assert protocol.counts() == (0, 0, 0)

    asyncio.run(trial())


def test_later_installer_observation_cannot_renew_earlier_worker_deadline(protocol):
    async def trial():
        async with protocol.running():
            await protocol.prepare()
            protocol.installer_delay = 3.4
            with pytest.raises(ValueError, match="observation expired"):
                await protocol.register()
            assert protocol.lease_reads >= 3
            assert protocol.counts() == (0, 0, 0)

    asyncio.run(trial())


@pytest.mark.parametrize("expiry", ["lease", "protected"])
@pytest.mark.parametrize("release", ["before_expiry", "after_expiry"])
def test_final_guard_wait_rechecks_independent_deadlines(protocol, expiry, release):
    """The final transaction must wait while live, then commit or refuse on release."""
    acquired, stopped = threading.Event(), threading.Event()
    failures, observations, leases = [], [], []
    timing = {}
    original_request = protocol.request

    async def scheduled_request(connection, request):
        # Schedule only fixture responses, never a captured input or product clock.
        if "/coordination" in request.path and "owner_request" not in timing:
            timing["owner_request"] = (time.monotonic(), datetime.now(UTC))
        if "/leases/" in request.path and not leases and expiry == "protected":
            delay = (timing["protected_expiry"] - datetime.now(UTC)).total_seconds() - 1.5
            assert delay > 0
            await asyncio.sleep(delay)
        response = await original_request(connection, request)
        if request.path.endswith("/lifecycle-pod"):
            timing["last_bindings"] = time.monotonic()
        if "/leases/" in request.path:
            spec = json.loads(response.body)["spec"]
            leases.append(
                (
                    datetime.fromisoformat(spec["renewTime"].replace("Z", "+00:00")),
                    spec["leaseDurationSeconds"],
                )
            )
        return response

    def hold_guard():
        try:
            with protocol.database.connect() as connection:
                registry._guard(
                    connection,
                    protocol.expected["deployment_id"],
                    protocol.expected["environment_id"],
                )
                blocker = connection.info.backend_pid
                acquired.set()
                with protocol.database.observation_session() as observe:

                    def waiting():
                        return observe(
                            "SELECT w.pid,w.waitstart,clock_timestamp() FROM pg_locks h "
                            "JOIN pg_locks w ON (w.locktype,w.database,w.classid,w.objid,"
                            "w.objsubid)=(h.locktype,h.database,h.classid,h.objid,h.objsubid) "
                            "JOIN pg_stat_activity a ON a.pid=w.pid "
                            "WHERE h.pid=%s AND h.locktype='advisory' AND h.granted "
                            "AND h.mode='ExclusiveLock' AND NOT w.granted "
                            "AND w.waitstart IS NOT NULL "
                            "AND w.mode='ExclusiveLock' AND %s=ANY(pg_blocking_pids(w.pid)) "
                            "AND a.usename=%s AND EXISTS (SELECT 1 FROM pg_locks c "
                            "WHERE c.pid=w.pid AND c.locktype='advisory' AND c.granted "
                            "AND c.database=w.database AND c.objsubid=1 "
                            "AND c.mode='ExclusiveLock' AND "
                            "((c.classid::bigint<<32)|c.objid::bigint)=hashtextextended(%s,0))",
                            (
                                blocker,
                                blocker,
                                protocol.database.bindings["application"]["migration_role"],
                                "aep.lifecycle.command:" + protocol.expected["command_id"],
                            ),
                        )

                    limit = time.monotonic() + 6
                    while not (rows := waiting()):
                        assert time.monotonic() < limit, "final registrar guard wait not observed"
                        if stopped.wait(0.01):
                            raise AssertionError("registrar returned before final guard wait")
                    assert len(rows) == 1 and rows[0][1] is not None and len(leases) >= 3
                    waiter, wait_start, live_wall = rows[0]
                    live_mono = time.monotonic()
                    lease_expiry = leases[-1][0] + timedelta(seconds=leases[-1][1])
                    deadline = lease_expiry if expiry == "lease" else timing["protected_expiry"]
                    assert deadline == min(lease_expiry, timing["protected_expiry"])
                    assert live_wall < deadline
                    # Causal fixture observations bound the *unmodified* owner's
                    # clipped monotonic deadline from below. A precedes ownership
                    # start, F follows it, and B precedes the final lease request.
                    a = timing["after_install"]
                    f, f_wall = timing["owner_request"]
                    b = timing["last_bindings"]
                    mono_floor = min(
                        b + leases[-1][1] - (f - a),
                        a + (timing["protected_expiry"] - f_wall).total_seconds(),
                        timing["register_started"] + 10,
                    )
                    assert live_mono + 0.05 < mono_floor
                    assert deadline < timing["worker_expiry"]
                    assert deadline < timing["register_wall"] + timedelta(seconds=10)
                    if release == "after_expiry":
                        # Stay below the unchanged two-second product lock timeout.
                        assert (deadline - live_wall).total_seconds() < 1.5
                        while datetime.now(UTC) < deadline + timedelta(seconds=0.03):
                            assert not stopped.wait(0.005)
                        rows = waiting()
                        assert len(rows) == 1 and rows[0][:2] == (waiter, wait_start)
                        assert rows[0][2] >= deadline
                    else:
                        assert datetime.now(UTC) < deadline and time.monotonic() < mono_floor
                    observations.append(
                        {
                            "kind": "final_guard_boundary",
                            "expiry": expiry,
                            "release": release,
                            "blocker_pid": blocker,
                            "waiter_pid": waiter,
                            "wait_started_at": wait_start.isoformat(),
                            "observed_live_at": live_wall.isoformat(),
                            "deadline": deadline.isoformat(),
                            "observed_live_monotonic": live_mono,
                            "monotonic_deadline_lower_bound": mono_floor,
                            "after_install_monotonic": a,
                            "first_owner_request_monotonic": f,
                            "first_owner_request_at": f_wall.isoformat(),
                            "last_bindings_monotonic": b,
                            "register_started_monotonic": timing["register_started"],
                            "lease_duration_seconds": leases[-1][1],
                            "protected_expiry": timing["protected_expiry"].isoformat(),
                            "observed_expired_at": (
                                rows[0][2].isoformat() if release == "after_expiry" else None
                            ),
                            "release_at": datetime.now(UTC).isoformat(),
                            "lease_reads": len(leases),
                        }
                    )
        except Exception as error:
            failures.append(type(error).__name__)

    thread = threading.Thread(target=hold_guard)

    def schedule():
        timing["after_install"] = time.monotonic()
        thread.start()
        assert acquired.wait(2)

    async def trial():
        protocol.request = scheduled_request
        async with protocol.running():
            await protocol.prepare()
            if expiry == "lease":
                protocol.lease_duration = 1
            else:
                protocol.installer["expires_at"] = (
                    datetime.now(UTC) + timedelta(seconds=5)
                ).strftime("%Y-%m-%dT%H:%M:%SZ")
                protocol.installer_file.write_bytes(canonical_json(protocol.installer))
            original = protocol.installer_file.read_bytes()
            timing["protected_expiry"] = datetime.fromisoformat(
                protocol.installer["expires_at"].replace("Z", "+00:00")
            )
            timing["worker_expiry"] = datetime.fromisoformat(
                protocol.expected["expires_at"].replace("Z", "+00:00")
            )
            protocol.after_install = schedule
            timing["register_started"], timing["register_wall"] = (
                time.monotonic(),
                datetime.now(UTC),
            )
            if release == "after_expiry":
                with pytest.raises(ValueError, match="^Worker registration observation expired$"):
                    await protocol.register()
            else:
                receipt = await protocol.register()
                assert receipt["registration_id"] == protocol.expected["registration_id"]
            assert protocol.installer_file.read_bytes() == original

    try:
        asyncio.run(trial())
    finally:
        stopped.set()
        if thread.ident is not None:
            thread.join(7)
            assert not thread.is_alive()
    assert acquired.is_set() and not failures and len(observations) == 1, failures
    counts = protocol.counts()
    assert counts == ((0, 0, 0) if release == "after_expiry" else (1, 1, 1))
    evidence({**observations[0], "rows": counts, "guard_thread_joined": True})


def enrolled(protocol):
    async def trial():
        async with protocol.running():
            await protocol.prepare()
            return await protocol.register()

    return asyncio.run(trial())


def actual_scope(protocol):
    with Listener(protocol.issuer, Reader(protocol)) as listener:
        with listener.client(
            (protocol.chain_file, protocol.private / "prepared/key.pem")
        ) as client:
            assert request(client)[0] == 200
        return listener.seen[-1]


def current(connection, protocol, scope, **changes):
    values = dict(
        binding=protocol.database.bindings["application"],
        deployment_id=protocol.expected["deployment_id"],
        environment_id=protocol.expected["environment_id"],
    )
    values.update(changes)
    return registrar.read_current_worker(connection, scope, **values)


def test_current_read_guard_serializes_actual_revocation(protocol):
    enrolled(protocol)
    scope = actual_scope(protocol)
    with ThreadPoolExecutor(max_workers=1) as executor:
        with protocol.database.connect(runtime=True) as connection, connection.transaction():
            registry._bounds(connection)
            assert current(connection, protocol, scope).revision == 1
            future = executor.submit(revoke, protocol)
            time.sleep(0.15)
            assert not future.done()
        assert future.result(timeout=5)["revision"] == 2
    with (
        protocol.database.connect(runtime=True) as connection,
        connection.transaction(),
        pytest.raises(ValueError, match="unavailable"),
    ):
        current(connection, protocol, scope)


@pytest.mark.parametrize(
    "fault", ["idle", "isolation", "identity", "scope", "binding", "forged-peer"]
)
def test_current_reader_refuses_wrong_transaction_identity_or_scope(protocol, fault):
    enrolled(protocol)
    scope = actual_scope(protocol)
    if fault == "idle":
        with protocol.database.connect(runtime=True) as connection, pytest.raises(ValueError):
            current(connection, protocol, scope)
        return
    with (
        protocol.database.connect(runtime=fault != "identity") as connection,
        connection.transaction(),
    ):
        if fault == "isolation":
            connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        changes = {}
        if fault == "scope":
            changes["environment_id"] = "another"
        if fault == "binding":
            changes["binding"] = dict(
                protocol.database.bindings["application"], runtime_role="unknown_runtime"
            )
        if fault == "forged-peer":
            scope = {
                "headers": [(b"x-client-cert", b"claimed")],
                "client_certificate": protocol.certificate,
            }
        with pytest.raises(ValueError):
            current(connection, protocol, scope, **changes)


def test_unknown_exec_can_reconcile_exact_original_material(protocol):
    async def trial():
        async with protocol.running():
            await protocol.prepare()
            original_key = (protocol.private / "prepared/key.pem").read_bytes()
            protocol.behavior = "unknown"
            with pytest.raises(ValueError) as failure:
                await protocol.register()
            assert failure.value.outcome_unknown and protocol.counts() == (0, 0, 0)
            protocol.behavior = "success"
            result = await protocol.register()
            assert result["revision"] == 1 and protocol.counts() == (1, 1, 1)
            same_key = (protocol.private / "prepared/key.pem").read_bytes() == original_key
            assert same_key

    asyncio.run(trial())


def test_lost_commit_reply_reconciles_exact_receipt_without_reexecuting(protocol, monkeypatch):
    connect = psycopg.connect
    transactions = 0

    class LostReply:
        def __init__(self, connection):
            self.connection = connection

        def __getattr__(self, name):
            return getattr(self.connection, name)

        def __enter__(self):
            self.connection.__enter__()
            return self

        def __exit__(self, *args):
            return self.connection.__exit__(*args)

        def transaction(self):
            nonlocal transactions
            transactions += 1
            ordinal = transactions
            transaction = self.connection.transaction()

            class Transaction:
                def __enter__(self):
                    return transaction.__enter__()

                def __exit__(self, *args):
                    result = transaction.__exit__(*args)
                    if ordinal == 2 and args[0] is None:
                        raise psycopg.OperationalError("simulated lost commit reply")
                    return result

            return Transaction()

    def fault(*args, **kwargs):
        result = connect(*args, **kwargs)
        return LostReply(result) if kwargs.get("autocommit") is True else result

    async def trial():
        async with protocol.running():
            await protocol.prepare()
            with monkeypatch.context() as patch:
                patch.setattr(psycopg, "connect", fault)
                with pytest.raises(ValueError, match="reconcile exact intent"):
                    await protocol.register()
            assert protocol.counts() == (1, 1, 1)
            calls = len(protocol.exec_operations)
            result = await protocol.register()
            assert result["revision"] == 1 and len(protocol.exec_operations) == calls

    asyncio.run(trial())


@pytest.mark.parametrize(
    "statement",
    [
        "ALTER TABLE aep.case_worker_bindings DROP CONSTRAINT case_worker_binding_bytes",
        "ALTER TABLE aep.case_worker_bindings ALTER COLUMN evidence_record DROP NOT NULL",
        "ALTER TABLE aep.case_worker_bindings ENABLE ROW LEVEL SECURITY",
        "ALTER TABLE aep.case_worker_bindings DISABLE TRIGGER immutable",
        "ALTER TABLE aep.lifecycle_registrations DISABLE TRIGGER lifecycle_worker_binding_consistent",
        "ALTER TABLE aep.case_worker_bindings ALTER CONSTRAINT case_worker_binding_registration NOT DEFERRABLE",
        "ALTER TABLE aep.lifecycle_registrations DROP CONSTRAINT lifecycle_registrations_certificate_sha256_key",
        "ALTER TABLE aep.lifecycle_registrations DROP CONSTRAINT lifecycle_registrations_check2",
        "GRANT SELECT ON aep.case_worker_bindings TO PUBLIC",
        "GRANT SELECT(enrollment_bytes) ON aep.case_worker_bindings TO PUBLIC",
        "ALTER FUNCTION aep.require_case_worker_binding() SECURITY DEFINER",
        "ALTER FUNCTION aep.guard_case_worker_binding() SET search_path=public",
        "ALTER FUNCTION aep.guard_lifecycle_registration() COST 101",
        "CREATE INDEX fixture_extra_binding ON aep.case_worker_bindings(tenant_id)",
    ],
)
def test_exact_catalog_drift_refuses_and_rollback_restores_admission(database, statement):
    with database.connect() as connection:
        connection.execute("SET LOCAL search_path=pg_catalog")
        verify_schema(connection, database.bindings["application"]["runtime_role"])
        connection.execute(statement)
        with pytest.raises(ValueError, match="schema rejected"):
            verify_schema(connection, database.bindings["application"]["runtime_role"])
        connection.rollback()
    with database.connect() as connection:
        connection.execute("SET LOCAL search_path=pg_catalog")
        verify_schema(connection, database.bindings["application"]["runtime_role"])


def test_replay_preserves_populated_registry_binding_receipt_and_ledger(protocol):
    receipt = enrolled(protocol)
    before = protocol.database.observe(
        SELECT_BINDING + "WHERE registration_id=%s", (receipt["registration_id"],)
    )
    migrate(protocol.database.migration_urls, protocol.database.bindings)
    assert (
        protocol.database.observe(
            SELECT_BINDING + "WHERE registration_id=%s", (receipt["registration_id"],)
        )
        == before
    )
    assert protocol.database.observe("SELECT max(version) FROM aep.application_migrations") == [
        (66,)
    ]


@pytest.mark.parametrize("operation", ["UPDATE", "DELETE", "TRUNCATE", "runtime-insert"])
def test_binding_is_immutable_and_runtime_is_select_only(protocol, operation):
    enrolled(protocol)
    failure = InsufficientPrivilege if operation == "runtime-insert" else CheckViolation
    with (
        pytest.raises(failure),
        protocol.database.connect(runtime=operation == "runtime-insert") as connection,
    ):
        if operation == "UPDATE":
            connection.execute(
                "UPDATE aep.case_worker_bindings SET tenant_id=tenant_id WHERE registration_id=%s",
                (protocol.expected["registration_id"],),
            )
        elif operation == "DELETE":
            connection.execute(
                "DELETE FROM aep.case_worker_bindings WHERE registration_id=%s",
                (protocol.expected["registration_id"],),
            )
        elif operation == "TRUNCATE":
            connection.execute("TRUNCATE aep.case_worker_bindings")
        else:
            connection.execute(
                "INSERT INTO aep.case_worker_bindings SELECT * FROM aep.case_worker_bindings WHERE false"
            )
    assert protocol.counts() == (1, 1, 1)


def test_deferred_constraint_refuses_worker_without_binding_at_commit(database):
    registration = "orphan-" + uuid.uuid4().hex
    with pytest.raises(CheckViolation), database.connect() as connection:
        connection.execute(
            "INSERT INTO aep.lifecycle_registrations VALUES(%s,%s,'fixture','fixture',"
            "'asa-case-worker','fixture',1,clock_timestamp()-interval '1 minute',"
            "clock_timestamp()+interval '1 hour',clock_timestamp(),clock_timestamp()+interval '1 minute',NULL)",
            (registration, uuid.uuid4().hex * 2),
        )
        assert connection.execute(
            "SELECT count(*) FROM aep.lifecycle_registrations WHERE registration_id=%s",
            (registration,),
        ).fetchone() == (1,)
    assert database.observe(
        "SELECT count(*) FROM aep.lifecycle_registrations WHERE registration_id=%s", (registration,)
    ) == [(0,)]


def test_protected_cli_actions_and_exclusive_csr_output(protocol, capsys):
    def runtime_file(name, runtime):
        return protected(
            protocol.directory / name,
            canonical_json(
                {
                    "api_origin": runtime.api_origin,
                    "namespace": runtime.namespace,
                    "ca_file": str(runtime.ca_file),
                    "token_file": str(runtime.token_file),
                }
            ),
        )

    async def trial():
        async with protocol.running():
            worker_runtime = runtime_file("worker-runtime.json", protocol.worker_runtime)
            installer_runtime = runtime_file("installer-runtime.json", protocol.installer_runtime)
            base = [
                "--worker-inputs",
                str(protocol.worker_file),
                "--worker-runtime",
                str(worker_runtime),
                "--issuer-trust",
                str(protocol.issuer.path),
            ]
            csr_file = protocol.directory / "command.csr"
            prepare = ["prepare", *base, "--csr-output", str(csr_file)]
            assert await asyncio.to_thread(registrar.main, prepare) == 0
            prepared = json.loads(capsys.readouterr().out)
            assert "csr_pem" not in prepared and csr_file.stat().st_mode & 0o777 == 0o600
            original = csr_file.read_bytes()
            assert await asyncio.to_thread(registrar.main, prepare) == 1
            assert csr_file.read_bytes() == original and protocol.counts() == (0, 0, 0)
            assert capsys.readouterr().out == ""
            protocol.approve(csr_file)
            binding_file = protected(
                protocol.directory / "binding.json",
                canonical_json(protocol.database.bindings["application"]),
            )
            database_file = protected(
                protocol.directory / "database",
                protocol.database.migration_urls["application_db"].encode(),
            )
            args = [
                "register",
                *base,
                "--binding",
                str(binding_file),
                "--database",
                str(database_file),
                "--installer-inputs",
                str(protocol.installer_file),
                "--installer-runtime",
                str(installer_runtime),
                "--certificate-chain",
                str(protocol.chain_file),
                "--recovery-generation",
                str(protocol.recovery_file),
            ]
            assert await asyncio.to_thread(registrar.main, args) == 0
            receipt = json.loads(capsys.readouterr().out)
            assert receipt["revision"] == 1 and protocol.counts() == (1, 1, 1)

    asyncio.run(trial())


def test_different_runtime_api_authorities_refuse_before_any_new_exec(protocol):
    async def trial():
        async with protocol.running():
            await protocol.prepare()
            protocol.installer_runtime = dataclasses.replace(
                protocol.installer_runtime, api_origin="https://different.invalid"
            )
            calls = len(protocol.exec_operations)
            with pytest.raises(ValueError, match="inputs rejected"):
                await protocol.register()
            assert len(protocol.exec_operations) == calls and protocol.counts() == (0, 0, 0)

    asyncio.run(trial())
