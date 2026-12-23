"""C5 native trials at the explicit historical M70 boundary and real owners.

These tests require the root-owned numbered C5 migration to be integrated. They
never create C5 tables, patch a registry into success, or qualify synthetic Run,
controller, source, clock or reservation fixture inputs as original authority.
"""

import dataclasses
import hashlib
import importlib
import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from importlib.resources import files
from threading import Barrier, Event

import pytest
from psycopg import sql
from psycopg.errors import CheckViolation, InsufficientPrivilege
from tests.integration.backend.test_ordinary_source_forward import m69_database
from tests.unit import test_resource_control_records as records_fixture
from tests.unit import test_resource_control_store as store_fixture
from tests.unit import test_resource_coverage as coverage_fixture
from tests.unit import test_resource_recovery as recovery_fixture

from ai_support import resource_control_schema as schema
from ai_support import resource_control_store as store
from ai_support import resource_coverage as coverage
from ai_support import resource_observation_candidates as observations
from ai_support.contracts import canonical_json
from ai_support.db.migration_inventory import application_inventory
from ai_support.db.transaction import tenant_transaction
from ai_support.resource_contract import load_resource_contract_schema

pytestmark = pytest.mark.local_network


@pytest.fixture(scope="module")
def schema_bytes():
    return load_resource_contract_schema()


@pytest.fixture(scope="module")
def originals(schema_bytes):
    return records_fixture.scenario.__wrapped__(schema_bytes)


@pytest.fixture(scope="module")
def database(record_testsuite_property):
    _c5_migration_unit()
    with _predecessor_database() as result:
        _migrate_c5(result)
        record_testsuite_property("resource_control_fixture_directory", str(result.directory))
        record_testsuite_property("resource_control_database_container", result.container_id)
        for volume in result.volume_ids:
            record_testsuite_property("resource_control_database_volume", volume)
        # This is deliberately a hard prerequisite, not a skip or direct DDL path.
        assert all(
            result.observe("SELECT to_regclass(%s)", ("aep." + table,))[0][0]
            for table in schema.TABLES
        ), "ordinary C5 migration is not integrated"
        yield result


def _c5_migration_unit():
    inventory = application_inventory()
    matches = [unit for unit in inventory if unit.version == 70]
    assert len(matches) == 1, "ordinary numbered C5 migration is not integrated"
    unit = matches[0]
    assert unit.entrypoint == "ai_support.db.resource_control_migration:migrate_resource_control"
    inputs = []
    for path in unit.source_paths:
        raw = files("ai_support").joinpath(path.removeprefix("ai_support/")).read_bytes()
        inputs.append({"path": path, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()})
    checksum = hashlib.sha256(
        canonical_json({"version": 70, "entrypoint": unit.entrypoint, "inputs": inputs})
    ).hexdigest()
    assert checksum == "f122af08d44c500e81da98f7d0607b3a699397a1342508b5d29da21073de7c58"
    return unit


def _migrate_c5(database):
    """Invoke the pinned historical owner; never route through the current tip."""
    unit = _c5_migration_unit()
    module, name = unit.entrypoint.split(":")
    with database.connect() as connection:
        selected = database.bindings["application"]
        getattr(importlib.import_module(module), name)(
            connection,
            sql.Identifier(*selected["migration_ledger"].split(".")),
            selected["runtime_role"],
        )
        assert connection.execute(
            "SELECT version FROM aep.application_migrations ORDER BY version"
        ).fetchall() == [(version,) for version in range(1, 71)]


@contextmanager
def _predecessor_database():
    _c5_migration_unit()
    # Existing fixed M69 fixture verifies the full historical source closure.
    # This is declared predecessor setup, not fresh current-M71 installation.
    with m69_database() as database:
        yield database


def request(operation, scope, fence, payload, *, ident=None, evidence=None):
    value = records_fixture.request(operation, scope, fence, payload, evidence or ())
    if ident is not None:
        value = dataclasses.replace(value, request_id=ident)
    return dataclasses.replace(value, canonical_bytes=records_fixture.request_wire(value))


@pytest.fixture
def trial(database, schema_bytes, originals):
    base = originals["requests"]["registration"]
    body = json.loads(base.scope.binding_json) | {"task_id": "store-trial-" + uuid.uuid4().hex}
    raw = canonical_json(body)
    scope = dataclasses.replace(
        base.scope, binding_json=raw, binding_sha256=records_fixture.sha(raw)
    )
    payload = dict(base.payload)
    reg = payload["coverage_registration"]
    payload["coverage_registration"] = dataclasses.replace(
        reg,
        recovery=recovery_fixture.seal(reg.recovery, binding_json=raw),
    )
    return {
        "database": database,
        "schema": schema_bytes,
        "scope": scope,
        "registration_payload": payload,
        "registration_evidence": tuple(e.evidence_id for e in base.evidence),
        "fence_payload": dict(originals["requests"]["fence"].payload),
        "originals": originals,
    }


@contextmanager
def owner(trial, *, runtime=False):
    body = json.loads(trial["scope"].binding_json)
    with (
        trial["database"].connect(runtime=runtime) as connection,
        tenant_transaction(
            connection,
            tenant_id=body["tenant_id"],
            principal_id=body["principal_id"],
            application_project_id=body["application_project_id"],
        ),
    ):
        yield connection


def acquire(trial, connection, *, expected=None, ident="fence-request"):
    payload = trial["fence_payload"] | {"expected_fence": expected}
    value = request("fence", trial["scope"], expected, payload, ident=ident, evidence=("custody",))
    result = store.acquire_controller_fence(
        connection,
        request_bytes=value.canonical_bytes,
        expected_fence=expected,
        schema_bytes=trial["schema"],
        cancel_event=Event(),
    )
    return value, result


def register(
    trial, connection, fence, *, expected=0, ident="registration-request", name="registration"
):
    payload = trial["registration_payload"] | {
        "expected_registration_revision": expected,
        "registration_id": name,
    }
    value = request(
        "registration",
        trial["scope"],
        fence,
        payload,
        ident=ident,
        evidence=trial["registration_evidence"],
    )
    result = store.record_registration(
        connection,
        request_bytes=value.canonical_bytes,
        expected_registration_revision=expected,
        controller_fence=fence,
        schema_bytes=trial["schema"],
        cancel_event=Event(),
    )
    return value, result


def snapshot(trial, connection, fence, registration, batches=()):
    return store.read_store_snapshot(
        connection,
        scope=trial["scope"],
        registration_revision=registration.revision,
        batch_ids=batches,
        controller_fence=fence,
        schema_bytes=trial["schema"],
        cancel_event=Event(),
    )


def ingestion(
    trial,
    connection,
    fence,
    registration,
    *,
    batch=None,
    origins=(),
    ident="ingestion-request",
    mono=100,
):
    snap = snapshot(trial, connection, fence, registration, origins)
    body = coverage_fixture.batch() if batch is None else batch
    raw = canonical_json(body)
    reg = trial["registration_payload"]["coverage_registration"]
    candidate = observations._classify_observation_batch(
        batch_json=raw,
        registration=reg.observation,
        prior=snap.replay_snapshot,
        received_at=coverage_fixture.STAMP,
        received_monotonic_ms=mono,
        schema_bytes=trial["schema"],
        cancel_event=Event(),
    )
    receipt_id = body["batch_id"] + "-receipt"
    custody = coverage.CoverageReceiveCustody(
        current=coverage.CoverageIngestionInput(
            original_batch_json=raw,
            receipt_id=receipt_id,
            first_receive=candidate.received_time_pins,
            first_ingestion_candidate=candidate if candidate.disposition == "new" else None,
        ),
        retained=tuple(
            entry
            for entry in snap.receive_custody.retained
            if json.loads(entry.original_batch_json)["batch_id"] in origins
        ),
    )
    source = trial["registration_payload"]
    classified = coverage._classify_recovery_coverage(
        batch_json=raw,
        registration=reg,
        observation_candidate=candidate,
        correlations=source["correlations"],
        qualification=source["qualification"],
        received_pins=custody,
        schema_bytes=trial["schema"],
        cancel_event=Event(),
    )
    value = request(
        "ingestion",
        trial["scope"],
        fence,
        {
            "batch_candidate": candidate,
            "batch_json": raw,
            "correlations": source["correlations"],
            "coverage_candidate": classified,
            "expected_source_heads": snap.source_heads,
            "first_received_pins": candidate.received_time_pins,
            "originating_batch_ids": origins,
            "qualification": source["qualification"],
            "receipt_id": receipt_id,
            "receive_clock_evidence_id": "clock",
            "registration_receipt": registration,
            "schema_sha256": records_fixture.sha(trial["schema"]),
            "source_peer_evidence_id": "peer",
        },
        ident=ident,
        evidence=("clock", "peer"),
    )
    params = {
        name: dict(value.payload)[name]
        for name in (
            "expected_source_heads",
            "registration_receipt",
            "batch_candidate",
            "coverage_candidate",
            "first_received_pins",
        )
    }
    return value, params


def append(trial, connection, fence, value, params, *, event=None):
    return store.append_ingestion(
        connection,
        request_bytes=value.canonical_bytes,
        **params,
        controller_fence=fence,
        schema_bytes=trial["schema"],
        cancel_event=event or Event(),
    )


def observe(trial, table):
    assert table in schema.TABLES
    if table == "resource_control_budgets":
        return trial["database"].observe(
            "SELECT charged_payload_bytes,request_count,binding_count FROM aep.resource_control_budgets "
            "WHERE tenant_id=%s AND application_project_id=%s",
            tuple(
                json.loads(trial["scope"].binding_json)[k]
                for k in ("tenant_id", "application_project_id")
            ),
        )
    return trial["database"].observe(
        "SELECT count(*) FROM aep." + table + " WHERE binding_sha256=%s AND resource_generation=%s",
        (trial["scope"].binding_sha256, trial["scope"].resource_generation),
    )[0][0]


def test_historical_m70_catalog_and_repeat_are_stable(database):
    before = database.observe(
        "SELECT version,applied_at FROM aep.application_migrations ORDER BY version"
    )
    assert [row[0] for row in before] == list(range(1, 71))
    _migrate_c5(database)
    assert (
        database.observe(
            "SELECT version,applied_at FROM aep.application_migrations ORDER BY version"
        )
        == before
    )
    with database.connect() as connection:
        schema.verify_schema(
            connection,
            database.bindings["application"]["owner_role"],
            database.bindings["application"]["runtime_role"],
        )
    runtime = database.bindings["application"]["runtime_role"]
    for table in schema.TABLES:
        assert database.observe(
            "SELECT has_table_privilege(%s,%s,'SELECT'),has_table_privilege(%s,%s,'INSERT'),"
            "has_table_privilege(%s,%s,'UPDATE'),has_table_privilege(%s,%s,'DELETE'),has_table_privilege(%s,%s,'TRUNCATE')",
            (runtime, "aep." + table) * 5,
        ) == [(False,) * 5]


def test_numbered_c5_ledger_failure_rolls_back_ddl_and_retries_once(record_testsuite_property):
    unit = _c5_migration_unit()
    module_name, function_name = unit.entrypoint.split(":")
    migration_module = importlib.import_module(module_name)
    actual = getattr(migration_module, function_name)
    with _predecessor_database() as database:
        record_testsuite_property(
            "resource_control_atomic_fixture_directory", str(database.directory)
        )
        record_testsuite_property(
            "resource_control_atomic_database_container", database.container_id
        )
        for volume in database.volume_ids:
            record_testsuite_property("resource_control_atomic_database_volume", volume)
        before = database.observe(
            "SELECT version,applied_at FROM aep.application_migrations ORDER BY version"
        )
        assert unit.version not in {row[0] for row in before}
        original_capacity = database.observe("SELECT count(*) FROM aep.resource_reservations")
        fired = []

        class LedgerFault:
            def __init__(self, connection):
                self.connection = connection

            def __getattr__(self, name):
                return getattr(self.connection, name)

            def execute(self, statement, *parameters, **kwargs):
                text = (
                    statement.as_string(self.connection)
                    if isinstance(statement, sql.Composable)
                    else statement
                )
                if (
                    text.lstrip().upper().startswith("INSERT INTO")
                    and "application_migrations" in text
                ):
                    fired.append(True)
                    raise RuntimeError("declared C5 ledger insertion fault")
                return self.connection.execute(statement, *parameters, **kwargs)

        with (
            pytest.raises(RuntimeError, match="declared C5 ledger insertion fault"),
            database.connect() as connection,
        ):
            actual(
                LedgerFault(connection),
                sql.Identifier("aep", "application_migrations"),
                database.bindings["application"]["runtime_role"],
            )
        assert fired == [True]
        assert (
            database.observe(
                "SELECT version,applied_at FROM aep.application_migrations ORDER BY version"
            )
            == before
        )
        assert (
            database.observe("SELECT count(*) FROM aep.resource_reservations") == original_capacity
        )
        for table in schema.TABLES:
            assert database.observe("SELECT to_regclass(%s)", ("aep." + table,)) == [(None,)]
        _migrate_c5(database)
        installed = database.observe(
            "SELECT version,applied_at FROM aep.application_migrations ORDER BY version"
        )
        assert [row for row in installed if row[0] != unit.version] == before
        assert sum(row[0] == unit.version for row in installed) == 1
        _migrate_c5(database)
        assert (
            database.observe(
                "SELECT version,applied_at FROM aep.application_migrations ORDER BY version"
            )
            == installed
        )
        for table in schema.TABLES:
            assert database.observe("SELECT count(*) FROM aep." + table) == [(0,)]


def test_runtime_and_wrong_principal_fail_before_replay(trial):
    with owner(trial) as connection:
        value, result = acquire(trial, connection)
    with owner(trial, runtime=True) as connection:
        with pytest.raises(ValueError, match="^resource_control_owner$"):
            store.acquire_controller_fence(
                connection,
                request_bytes=value.canonical_bytes,
                expected_fence=None,
                schema_bytes=trial["schema"],
                cancel_event=Event(),
            )
        with pytest.raises(InsufficientPrivilege), connection.transaction():
            connection.execute("SELECT * FROM aep.resource_control_roots")
    with owner(trial) as connection:
        connection.execute("SELECT set_config('aep.principal_id','other',true)")
        with pytest.raises(ValueError, match="^resource_control_scope$"):
            store.acquire_controller_fence(
                connection,
                request_bytes=value.canonical_bytes,
                expected_fence=None,
                schema_bytes=trial["schema"],
                cancel_event=Event(),
            )
    assert result.epoch == 1 and observe(trial, "resource_control_requests") == 1


def test_two_connections_have_one_fence_cas_winner(trial):
    with owner(trial) as connection:
        _, initial = acquire(trial, connection)
    barrier = Barrier(2)

    def race(ident):
        with owner(trial) as connection:
            barrier.wait(timeout=20)
            try:
                return acquire(trial, connection, expected=initial, ident=ident)[1]
            except ValueError as error:
                assert str(error) == "resource_control_conflict"
                return None

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(race, ident) for ident in ("takeover-a", "takeover-b")]
        results = [future.result(timeout=30) for future in futures]
    winners = [value for value in results if value is not None]
    assert len(winners) == 1 and winners[0].epoch == 2
    assert observe(trial, "resource_control_requests") == 2
    assert trial["database"].observe(
        "SELECT fence_epoch FROM aep.resource_control_roots WHERE binding_sha256=%s",
        (trial["scope"].binding_sha256,),
    ) == [(2,)]


def test_fence_exact_replay_is_read_only_after_later_epoch(trial):
    with owner(trial) as connection:
        value, first = acquire(trial, connection)
        _, second = acquire(trial, connection, expected=first, ident="takeover")
    before = observe(trial, "resource_control_budgets")
    with owner(trial) as connection:
        replay = store.acquire_controller_fence(
            connection,
            request_bytes=value.canonical_bytes,
            expected_fence=None,
            schema_bytes=trial["schema"],
            cancel_event=Event(),
        )
    assert replay == first and second.epoch == 2
    assert observe(trial, "resource_control_budgets") == before
    assert observe(trial, "resource_control_requests") == 2


def test_inner_failure_preserves_prior_outer_work_and_rolls_back_charge(trial, monkeypatch):
    original = store._Store.charge

    def fault(self, **kwargs):
        original(self, **kwargs)
        raise RuntimeError("declared participant fault")

    with owner(trial) as connection:
        connection.execute("CREATE TEMP TABLE resource_control_trial_marker(value integer)")
        connection.execute("INSERT INTO resource_control_trial_marker VALUES (7)")
        monkeypatch.setattr(store._Store, "charge", fault)
        with pytest.raises(RuntimeError, match="declared participant fault"):
            acquire(trial, connection)
        assert connection.execute("SELECT value FROM resource_control_trial_marker").fetchall() == [
            (7,)
        ]
        monkeypatch.setattr(store._Store, "charge", original)
    assert observe(trial, "resource_control_roots") == 0
    assert observe(trial, "resource_control_requests") == 0


def test_outer_rollback_removes_provisional_fence_and_registration(trial):
    class Abort(Exception):
        pass

    with pytest.raises(Abort), owner(trial) as connection:
        _, fence = acquire(trial, connection)
        register(trial, connection, fence)
        raise Abort
    for table in schema.TABLES[1:]:
        assert observe(trial, table) == 0


def test_revocation_blocks_old_issuance_but_exact_revocation_is_historical(trial):
    with owner(trial) as connection:
        _, fence = acquire(trial, connection)
        registration_request, registration = register(trial, connection, fence)
        value = request(
            "revocation",
            trial["scope"],
            fence,
            {
                "expected_registration_revision": 1,
                "expected_status_revision": 1,
                "registration_id": registration.registration_id,
                "revocation_evidence_id": "revocation",
            },
            evidence=("revocation",),
        )
        receipt = store.revoke_registration(
            connection,
            request_bytes=value.canonical_bytes,
            expected_registration_revision=1,
            expected_status_revision=1,
            controller_fence=fence,
            schema_bytes=trial["schema"],
            cancel_event=Event(),
        )
    before = observe(trial, "resource_control_budgets")
    with owner(trial) as connection:
        with pytest.raises(ValueError, match="^resource_control_registration$"):
            store.record_registration(
                connection,
                request_bytes=registration_request.canonical_bytes,
                expected_registration_revision=0,
                controller_fence=fence,
                schema_bytes=trial["schema"],
                cancel_event=Event(),
            )
        assert (
            store.revoke_registration(
                connection,
                request_bytes=value.canonical_bytes,
                expected_registration_revision=1,
                expected_status_revision=1,
                controller_fence=fence,
                schema_bytes=trial["schema"],
                cancel_event=Event(),
            )
            == receipt
        )
    assert observe(trial, "resource_control_budgets") == before
    assert observe(trial, "resource_control_registration_status") == 2


def test_ingestion_actual_reducers_replay_and_physical_copy_accounting(trial, monkeypatch):
    with owner(trial) as connection:
        _, fence = acquire(trial, connection)
        _, registration = register(trial, connection, fence)
        value, params = ingestion(trial, connection, fence, registration)
        calls = []
        original_batch = observations._classify_observation_batch
        original_coverage = coverage._classify_recovery_coverage

        def real_batch(**args):
            calls.append("observation")
            return original_batch(**args)

        def real_coverage(**args):
            calls.append("coverage")
            return original_coverage(**args)

        monkeypatch.setattr(observations, "_classify_observation_batch", real_batch)
        monkeypatch.setattr(coverage, "_classify_recovery_coverage", real_coverage)
        receipt = append(trial, connection, fence, value, params)
        assert calls == ["observation", "coverage"]
        assert receipt.source_heads[0].revision == 1
    before = observe(trial, "resource_control_budgets")
    with owner(trial) as connection:
        assert append(trial, connection, fence, value, params) == receipt
        alias = dataclasses.replace(value, request_id="same-batch-other-request")
        alias = dataclasses.replace(alias, canonical_bytes=records_fixture.request_wire(alias))
        assert append(trial, connection, fence, alias, params) == receipt
        snap = snapshot(trial, connection, fence, registration, ("batch",))
        assert snap.receive_custody.retained[0].first_receive == receipt.first_received_pins
        assert (
            snap.receive_custody.retained[0].original_batch_json
            == dict(value.payload)["batch_json"]
        )
    assert observe(trial, "resource_control_budgets") == before
    assert (
        observe(trial, "resource_control_ingestions")
        == observe(trial, "resource_control_sequences")
        == 1
    )
    total = 0
    for table, columns in schema.COLUMNS.items():
        parts = [
            "coalesce(octet_length(" + name + "),0)"
            for name, kind, _, _ in columns
            if kind == "bytea"
        ]
        if parts:
            total += trial["database"].observe(
                "SELECT coalesce(sum(" + "+".join(parts) + "),0) FROM aep." + table
            )[0][0]
    # Every test uses the same synthetic tenant/project; the independent count
    # deliberately includes all retained roots in that project's budget.
    assert before[0][0] == total


def test_ingestion_alias_refuses_revoked_original_after_renewal_without_changes(trial):
    with owner(trial) as connection:
        _, fence = acquire(trial, connection)
        _, registration = register(trial, connection, fence)
        value, params = ingestion(trial, connection, fence, registration)
        original_receipt = append(trial, connection, fence, value, params)
        revocation = request(
            "revocation",
            trial["scope"],
            fence,
            {
                "expected_registration_revision": 1,
                "expected_status_revision": 1,
                "registration_id": registration.registration_id,
                "revocation_evidence_id": "revocation",
            },
            evidence=("revocation",),
        )
        store.revoke_registration(
            connection,
            request_bytes=revocation.canonical_bytes,
            expected_registration_revision=1,
            expected_status_revision=1,
            controller_fence=fence,
            schema_bytes=trial["schema"],
            cancel_event=Event(),
        )
        _, renewed = register(
            trial,
            connection,
            fence,
            expected=1,
            ident="renewed-registration-request",
            name="renewed-registration",
        )
    assert original_receipt.registration_revision == 1 and renewed.revision == 2
    alias = store_fixture.repack(
        dataclasses.replace(value, request_id="same-batch-after-renewal"),
        payload=dict(value.payload) | {"registration_receipt": renewed},
    )
    binding = json.loads(trial["scope"].binding_json)

    def retained_rows():
        result = {}
        for table in schema.TABLES:
            condition = "tenant_id=%s AND application_project_id=%s"
            keys = (binding["tenant_id"], binding["application_project_id"])
            if table != "resource_control_budgets":
                condition += " AND binding_sha256=%s AND resource_generation=%s"
                keys += (trial["scope"].binding_sha256, trial["scope"].resource_generation)
            result[table] = trial["database"].observe(
                "SELECT to_jsonb(t)::text FROM aep."
                + table
                + " t WHERE "
                + condition
                + " ORDER BY 1",
                keys,
            )
        return result

    before = retained_rows()
    try:
        with (
            owner(trial) as connection,
            pytest.raises(ValueError, match="^resource_control_registration$"),
        ):
            append(trial, connection, fence, alias, params | {"registration_receipt": renewed})
    finally:
        # Includes every original byte copy, ledger row, source/root head and
        # project quota. Refusal must not publish an alias or alter history.
        assert retained_rows() == before


def test_mixed_ingestion_keeps_original_observation_clock_and_full_snapshot(trial):
    with owner(trial) as connection:
        _, fence = acquire(trial, connection)
        _, registration = register(trial, connection, fence)
        value, params = ingestion(trial, connection, fence, registration)
        first = append(trial, connection, fence, value, params)
        mixed = coverage_fixture.batch(
            coverage_fixture.observation(),
            coverage_fixture.observation("obs-2", 2),
            batch_id="mixed",
            metric_proofs=[coverage_fixture.proof(), coverage_fixture.proof("obs-2")],
        )
        second_request, second_params = ingestion(
            trial,
            connection,
            fence,
            registration,
            batch=mixed,
            origins=("batch",),
            ident="mixed-request",
            mono=110,
        )
        second = append(trial, connection, fence, second_request, second_params)
        snap = snapshot(trial, connection, fence, registration, ("mixed",))
        assert tuple(b.batch_id for b in snap.replay_snapshot.batches) == ("batch", "mixed")
        first_entry, second_entry = snap.receive_custody.retained
        assert first_entry.first_receive == first.first_received_pins
        assert second_entry.first_receive == second.first_received_pins
        old = second_entry.first_ingestion_candidate.replay_receipts[0]
        assert old.first_received_monotonic_ms == first.first_received_pins.received_monotonic_ms
        assert old.receipt_id == "batch-receipt"
        assert snap.source_heads[0].last_sequence == 2 and snap.source_heads[0].revision == 2
    assert observe(trial, "resource_control_sequences") == 2
    assert observe(trial, "resource_control_ingestions") == 2


def test_changed_proof_only_reuse_and_immutable_history_refuse(trial):
    with owner(trial) as connection:
        _, fence = acquire(trial, connection)
        _, registration = register(trial, connection, fence)
        value, params = ingestion(trial, connection, fence, registration)
        append(trial, connection, fence, value, params)
        payload = dict(value.payload)
        body = json.loads(payload["batch_json"])
        body["metric_coverage"][0]["evidence_sha256"] = "b" * 64
        altered, altered_params = ingestion(
            trial, connection, fence, registration, batch=body, origins=(), ident="proof-reuse"
        )
        with pytest.raises(ValueError, match="^resource_control_conflict$"):
            append(trial, connection, fence, altered, altered_params)
        with pytest.raises(CheckViolation), connection.transaction():
            connection.execute(
                "UPDATE aep.resource_control_ingestions SET batch_sha256=batch_sha256 WHERE binding_sha256=%s",
                (trial["scope"].binding_sha256,),
            )
    assert observe(trial, "resource_control_ingestions") == 1


def test_unknown_ingestion_creates_no_receipt_or_source_advance(trial):
    with owner(trial) as connection:
        _, fence = acquire(trial, connection)
        _, registration = register(trial, connection, fence)
        body = coverage_fixture.batch(coverage_fixture.observation(completeness="partial"))
        value, params = ingestion(trial, connection, fence, registration, batch=body)
        assert params["batch_candidate"].disposition == "unknown"
        with pytest.raises(ValueError, match="^resource_control_candidate$"):
            append(trial, connection, fence, value, params)
        snap = snapshot(trial, connection, fence, registration)
        assert snap.source_heads[0].revision == snap.source_heads[0].last_sequence == 0
    assert observe(trial, "resource_control_ingestions") == 0
    assert observe(trial, "resource_control_sequences") == 0
    assert observe(trial, "resource_control_requests") == 2


def test_two_connections_source_cas_publish_one_ingestion(trial):
    with owner(trial) as connection:
        _, fence = acquire(trial, connection)
        _, registration = register(trial, connection, fence)
        proposals = []
        for name in ("left", "right"):
            body = coverage_fixture.batch(
                coverage_fixture.observation(name, 1),
                batch_id=name,
                metric_proofs=[coverage_fixture.proof(name)],
            )
            proposals.append(
                ingestion(trial, connection, fence, registration, batch=body, ident=name)
            )
    barrier = Barrier(2)

    def race(proposal):
        with owner(trial) as connection:
            barrier.wait(timeout=20)
            try:
                return append(trial, connection, fence, *proposal)
            except ValueError as error:
                assert str(error) == "resource_control_conflict"
                return None

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(race, proposal) for proposal in proposals]
        results = [future.result(timeout=30) for future in futures]
    assert sum(result is not None for result in results) == 1
    assert observe(trial, "resource_control_ingestions") == 1
    assert observe(trial, "resource_control_sequences") == 1
    assert observe(trial, "resource_control_requests") == 3


def test_cancellation_after_inserts_rolls_back_participant(trial, monkeypatch):
    event = Event()
    with owner(trial) as connection:
        _, fence = acquire(trial, connection)
        _, registration = register(trial, connection, fence)
        value, params = ingestion(trial, connection, fence, registration)
        original = store._Store.charge

        def cancel_after_charge(self, **kwargs):
            original(self, **kwargs)
            event.set()

        monkeypatch.setattr(store._Store, "charge", cancel_after_charge)
        with pytest.raises(RuntimeError, match="^resource_control_cancelled$"):
            append(trial, connection, fence, value, params, event=event)
        assert snapshot(trial, connection, fence, registration).source_heads[0].revision == 0
    assert observe(trial, "resource_control_ingestions") == 0
    assert observe(trial, "resource_control_requests") == 2


def test_snapshot_refuses_sequence_closure_overflow(trial):
    with owner(trial) as connection:
        _, fence = acquire(trial, connection)
        _, registration = register(trial, connection, fence)
        batches = []
        for group in range(5):
            identifiers = [
                f"observation-{sequence}" for sequence in range(group * 64 + 1, group * 64 + 65)
            ]
            body = coverage_fixture.batch(
                *(
                    coverage_fixture.observation(ident, group * 64 + index + 1)
                    for index, ident in enumerate(identifiers)
                ),
                batch_id=f"batch-{group}",
                metric_proofs=[coverage_fixture.proof(ident) for ident in identifiers],
            )
            value, params = ingestion(
                trial, connection, fence, registration, batch=body, ident=f"ingestion-{group}"
            )
            append(trial, connection, fence, value, params)
            batches.append(body["batch_id"])
        exact = snapshot(trial, connection, fence, registration, tuple(batches[:4]))
        assert len(exact.replay_snapshot.retained_sequences) == 256
        with pytest.raises(ValueError, match="^resource_control_bounds$"):
            snapshot(trial, connection, fence, registration, tuple(batches))
    assert observe(trial, "resource_control_sequences") == 320


def recovery_trial(trial):
    """Declare a full original C1/C3/C4 synthetic family, without an issuer claim."""
    result = dict(trial)
    case = recovery_fixture.make_case(trial["schema"])
    recovery_registration = recovery_fixture.seal(
        case["registration"],
        binding_json=trial["scope"].binding_json,
        qualification_receipt_sha256=records_fixture.sha(records_fixture.EVIDENCE),
    )
    declaration = json.loads(case["policy"].platform_qualification_json)
    expanded = coverage_fixture.registration(
        declaration,
        keys=recovery_registration.metric_keys,
        conditions=recovery_registration.condition_keys,
    )
    reg = dataclasses.replace(
        expanded,
        recovery=recovery_registration,
        observation=dataclasses.replace(
            expanded.observation, receive_clock_id=recovery_registration.receive_clock_id
        ),
    )
    methods = tuple(
        coverage.CoverageMethodReceipt(
            method_id=method["method_id"],
            receipt_id=method["method_id"] + "-receipt",
            receipt_sha256=records_fixture.sha(records_fixture.EVIDENCE),
        )
        for method in sorted(declaration["bound_methods"], key=lambda item: item["method_id"])
    )
    qualification = coverage.CoverageQualification(
        declaration_json=case["policy"].platform_qualification_json,
        qualification_receipt_id=recovery_registration.qualification_receipt_id,
        qualification_receipt_sha256=recovery_registration.qualification_receipt_sha256,
        method_receipts=methods,
    )
    pairs = sorted(
        {
            (source.source_id, source.source_incarnation)
            for source in reg.observation.registered_sources
        }
    )
    correlations = tuple(
        coverage_fixture.correlation(
            source_id=ident,
            source_incarnation=incarnation,
            correlation_id="correlation-" + ident,
            receive_clock_id=recovery_registration.receive_clock_id,
            evidence_sha256=records_fixture.sha(records_fixture.EVIDENCE),
        )
        for ident, incarnation in pairs
    )
    assignments = []
    for source in sorted(
        reg.observation.registered_sources,
        key=lambda row: (row.source_id, row.source_incarnation, row.scope, row.scope_uid),
    ):
        key = (source.source_id, source.source_incarnation, source.scope, source.scope_uid)

        def belongs(item, *, source_key=key):
            return (
                item.source_id,
                item.source_incarnation,
                item.scope,
                item.scope_uid,
            ) == source_key

        assignments.append(
            store.records.SourceAssignment(
                source_id=source.source_id,
                source_incarnation=source.source_incarnation,
                source_kind=source.source_kind,
                scope=source.scope,
                scope_uid=source.scope_uid,
                allowed_metric_keys=tuple(
                    item for item in recovery_registration.metric_keys if belongs(item)
                ),
                allowed_condition_keys=tuple(
                    item for item in recovery_registration.condition_keys if belongs(item)
                ),
                authenticated_subject_sha256=records_fixture.sha(records_fixture.EVIDENCE),
                clock_correlation_id="correlation-" + source.source_id,
            )
        )
    payload = dict(trial["registration_payload"])
    payload.update(
        coverage_registration=reg,
        qualification=qualification,
        correlations=correlations,
        source_assignments=tuple(assignments),
        clock_evidence_ids=tuple(sorted(row.correlation_id for row in correlations)),
        qualification_evidence_ids=tuple(
            sorted({qualification.qualification_receipt_id, *(row.receipt_id for row in methods)})
        ),
        accepted_pin=dataclasses.replace(
            payload["accepted_pin"], receive_clock_id=recovery_registration.receive_clock_id
        ),
    )
    result["registration_payload"] = payload
    result["registration_evidence"] = tuple(
        sorted(
            {
                *payload["clock_evidence_ids"],
                *payload["qualification_evidence_ids"],
                "assembly",
                "peer",
                "topology",
            }
        )
    )
    result["fence_payload"] = trial["fence_payload"] | {
        "receive_clock_id": recovery_registration.receive_clock_id
    }
    binding = json.loads(trial["scope"].binding_json)
    decision = json.loads(case["evidence"].decision_json) | {"binding": binding}
    reservations = tuple(
        canonical_json(json.loads(raw) | {"binding": binding})
        for raw in case["evidence"].reservation_records
    )
    evidence = dataclasses.replace(
        case["evidence"],
        decision_json=canonical_json(decision),
        authority=dataclasses.replace(
            case["evidence"].authority, binding_sha256=trial["scope"].binding_sha256
        ),
        intervals=(),
        condition_intervals=(),
        reservation_records=reservations,
    )
    result["recovery_case"] = case | {"registration": recovery_registration, "evidence": evidence}
    return result


def recovery_proposal(
    trial, connection, fence, registration, *, ident="recovery-request", state="warning"
):
    snap = snapshot(trial, connection, fence, registration)
    case = trial["recovery_case"]
    now = dataclasses.replace(
        case["now"], monotonic_ms=case["now"].monotonic_ms + snap.recovery_revision
    )
    evidence = dataclasses.replace(
        case["evidence"],
        evaluation_id=ident,
        decision_json=canonical_json(json.loads(case["evidence"].decision_json) | {"state": state}),
    )
    stop_sha = (
        None
        if snap.recovery_state is None or snap.recovery_state.stop is None
        else records_fixture.sha(
            canonical_json(records_fixture.projection(snap.recovery_state.stop))
        )
    )
    expected = store.ExpectedRecoveryHead(
        authority_revision=evidence.authority.authorization_revision,
        binding_sha256=trial["scope"].binding_sha256,
        decision_revision=json.loads(evidence.decision_json)["revision"],
        lease_epoch=evidence.authority.lease_epoch,
        lease_id=evidence.authority.lease_id,
        recovery_revision=snap.recovery_revision,
        registration_revision=registration.revision,
        resource_generation=trial["scope"].resource_generation,
        source_head_revisions=snap.source_heads,
        stop_sha256=stop_sha,
    )
    pin = dataclasses.replace(
        trial["registration_payload"]["accepted_pin"],
        observed_at=now.utc,
        observed_monotonic_ms=now.monotonic_ms,
    )
    current = store.CurrentRecoveryFences(
        authority_revision=expected.authority_revision,
        binding_sha256=expected.binding_sha256,
        cancellation_revision=0,
        containment_receipt_sha256=evidence.containment.receipt_sha256,
        decision_revision=expected.decision_revision,
        lease_epoch=expected.lease_epoch,
        lease_id=expected.lease_id,
        owner_clock_pin=pin,
        recovery_revision=expected.recovery_revision,
        registration_revision=expected.registration_revision,
        reservation_snapshot_sha256="a" * 64,
        resource_generation=expected.resource_generation,
        source_head_revisions=expected.source_head_revisions,
        stop_sha256=expected.stop_sha256,
    )
    payload = {
        "candidate": trial["originals"]["recovery_candidate"],
        "compiler_policy": case["policy"],
        "current_fences": current,
        "expected_head": expected,
        "ingestion_receipt_ids": (),
        "now": now,
        "owner_evidence_ids": (),
        "policy_json": case["policy"].policy_json,
        "prior_state_sha256": None
        if snap.recovery_state is None
        else records_fixture.sha(canonical_json(records_fixture.projection(snap.recovery_state))),
        "recovery_evidence": evidence,
        "registration": case["registration"],
        "schema_sha256": records_fixture.sha(trial["schema"]),
    }
    value = request("recovery", trial["scope"], fence, payload, ident=ident)
    return store_fixture.with_owner_custody(value, trial["schema"], prior=snap.recovery_state)


def commit_recovery(trial, connection, fence, value):
    payload = dict(value.payload)
    return store.commit_recovery_candidate(
        connection,
        request_id=value.request_id,
        request_sha256=records_fixture.sha(value.canonical_bytes),
        expected_head=payload["expected_head"],
        current_fences=payload["current_fences"],
        candidate=payload["candidate"],
        evidence_bytes=value.canonical_bytes,
        controller_fence=fence,
        schema_bytes=trial["schema"],
        cancel_event=Event(),
    )


def test_actual_c1_c4_recovery_is_atomic_and_historical_replay_is_inert(trial, monkeypatch):
    trial = recovery_trial(trial)
    capacity_before = trial["database"].observe(
        "SELECT pool_id,charged FROM aep.resource_pools ORDER BY pool_id"
    )
    with owner(trial) as connection:
        _, fence = acquire(trial, connection)
        _, registration = register(trial, connection, fence)
        first_request = recovery_proposal(trial, connection, fence, registration)
        calls = []
        original_compile = store.policy._compile_resource_policy
        original_evaluate = store.recovery._evaluate_resource_recovery

        def compile_original(**arguments):
            calls.append("C1")
            return original_compile(**arguments)

        def evaluate_original(**arguments):
            calls.append("C4")
            return original_evaluate(**arguments)

        monkeypatch.setattr(store.policy, "_compile_resource_policy", compile_original)
        monkeypatch.setattr(store.recovery, "_evaluate_resource_recovery", evaluate_original)
        first = commit_recovery(trial, connection, fence, first_request)
        assert calls == ["C1", "C4"]
        assert first.dispatch_allowed is False and first.release_reservations is False
        second_request = recovery_proposal(
            trial, connection, fence, registration, ident="recovery-second"
        )
        second = commit_recovery(trial, connection, fence, second_request)
        assert second.recovery_revision == 2
    before = observe(trial, "resource_control_budgets")
    with owner(trial) as connection:
        assert commit_recovery(trial, connection, fence, first_request) == first
    assert observe(trial, "resource_control_budgets") == before
    assert observe(trial, "resource_control_recovery_history") == 2
    assert observe(trial, "resource_control_outbox") == 2
    rows = trial["database"].observe(
        "SELECT evidence_bytes,receipt_bytes FROM aep.resource_control_recovery_history "
        "WHERE binding_sha256=%s ORDER BY recovery_revision",
        (trial["scope"].binding_sha256,),
    )
    assert bytes(rows[0][0]) == first_request.canonical_bytes
    assert bytes(rows[1][0]) == second_request.canonical_bytes
    assert (
        trial["database"].observe("SELECT pool_id,charged FROM aep.resource_pools ORDER BY pool_id")
        == capacity_before
    )


def test_actual_c4_null_state_publishes_no_recovery_history(trial):
    trial = recovery_trial(trial)
    with owner(trial) as connection:
        _, fence = acquire(trial, connection)
        _, registration = register(trial, connection, fence)
        value = recovery_proposal(trial, connection, fence, registration, state="normal")
        assert dict(value.payload)["candidate"].next_state is None
        with pytest.raises(ValueError, match="^resource_control_candidate$"):
            commit_recovery(trial, connection, fence, value)
    assert observe(trial, "resource_control_recovery_history") == 0
    assert observe(trial, "resource_control_outbox") == 0
    assert observe(trial, "resource_control_requests") == 2


def test_changed_observed_cancellation_cannot_use_guessed_zero(trial):
    trial = recovery_trial(trial)
    with owner(trial) as connection:
        _, fence = acquire(trial, connection)
        _, registration = register(trial, connection, fence)
        value = recovery_proposal(trial, connection, fence, registration)
        run = store_fixture.complete_run(trial["scope"], cancellation_generation=1)
        altered = store_fixture.edit_manifest(
            value,
            lambda body: None,
            original_role="cancellation",
            original_bytes=canonical_json(run),
        )
        with pytest.raises(ValueError, match="^resource_control_identity$"):
            commit_recovery(trial, connection, fence, altered)
    assert observe(trial, "resource_control_recovery_history") == 0
    assert observe(trial, "resource_control_outbox") == 0
    assert observe(trial, "resource_control_requests") == 2


def test_two_connections_recovery_cas_publish_one_history_and_outbox(trial):
    trial = recovery_trial(trial)
    with owner(trial) as connection:
        _, fence = acquire(trial, connection)
        _, registration = register(trial, connection, fence)
        proposals = [
            recovery_proposal(trial, connection, fence, registration, ident=ident)
            for ident in ("recovery-left", "recovery-right")
        ]
    barrier = Barrier(2)

    def race(value):
        with owner(trial) as connection:
            barrier.wait(timeout=20)
            try:
                return commit_recovery(trial, connection, fence, value)
            except ValueError as error:
                assert str(error) == "resource_control_conflict"
                return None

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(race, value) for value in proposals]
        results = [future.result(timeout=30) for future in futures]
    assert sum(result is not None for result in results) == 1
    assert observe(trial, "resource_control_recovery_history") == 1
    assert observe(trial, "resource_control_outbox") == 1
    assert observe(trial, "resource_control_requests") == 3


def test_recovery_replay_of_revoked_revision_stays_blocked_after_new_registration(trial):
    trial = recovery_trial(trial)
    with owner(trial) as connection:
        _, fence = acquire(trial, connection)
        _, registration = register(trial, connection, fence)
        recovery_request = recovery_proposal(trial, connection, fence, registration)
        commit_recovery(trial, connection, fence, recovery_request)
        revoke = request(
            "revocation",
            trial["scope"],
            fence,
            {
                "expected_registration_revision": 1,
                "expected_status_revision": 1,
                "registration_id": registration.registration_id,
                "revocation_evidence_id": "revoke",
            },
            evidence=("revoke",),
        )
        store.revoke_registration(
            connection,
            request_bytes=revoke.canonical_bytes,
            expected_registration_revision=1,
            expected_status_revision=1,
            controller_fence=fence,
            schema_bytes=trial["schema"],
            cancel_event=Event(),
        )
        register(
            trial, connection, fence, expected=1, ident="new-registration", name="new-registration"
        )
    before = observe(trial, "resource_control_budgets")
    with (
        owner(trial) as connection,
        pytest.raises(ValueError, match="^resource_control_registration$"),
    ):
        commit_recovery(trial, connection, fence, recovery_request)
    assert observe(trial, "resource_control_budgets") == before
    assert observe(trial, "resource_control_recovery_history") == 1
    assert observe(trial, "resource_control_outbox") == 1
