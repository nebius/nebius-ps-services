"""Offline store guards and pure-owner correspondence; no database acceptance."""

import dataclasses
import json
from contextlib import contextmanager
from threading import Event
from types import SimpleNamespace

import pytest
from psycopg.pq import TransactionStatus
from tests.unit import test_resource_control_records as fixtures
from tests.unit import test_resource_coverage as coverage_fixtures

from ai_support import resource_control_schema as schema
from ai_support import resource_control_store as store
from ai_support.contracts import canonical_json


@pytest.fixture(scope="module")
def schema_bytes():
    return fixtures.schema_bytes.__wrapped__()


@pytest.fixture(scope="module")
def scenario(schema_bytes):
    value = fixtures.scenario.__wrapped__(schema_bytes)
    value["owner_recovery_request"] = with_owner_custody(
        value["requests"]["recovery"], schema_bytes
    )
    return value


def complete_run(scope, cancellation_generation=0):
    binding = json.loads(scope.binding_json)
    return {
        "run_id": binding["run_id"],
        "tenant_id": binding["tenant_id"],
        "application_project_id": binding["application_project_id"],
        "case_id": binding["case_id"],
        "case_generation": binding["generation"],
        "objective_revision": binding["objective_revision"],
        "objective": "Synthetic storage correspondence trial",
        "graph_revision": 1,
        "state": "active",
        "cancellation_generation": cancellation_generation,
        "budget_ledger_id": "synthetic-ledger",
        "effective_bundle_digest": "a" * 64,
        "projection_version": 1,
        "created_at": "2026-01-01T00:00:00Z",
        "updated_at": "2026-01-01T00:00:00Z",
        "result_artifact_id": None,
        "agent_definition_id": "synthetic-agent",
        "agent_revision": 1,
        "execution_snapshot_id": "synthetic-snapshot",
        "events_cursor": "opaque_run_cursor_0001",
        "cleanup_pending": False,
        "wait_reason": None,
        "authorization": None,
        "steering": None,
        "control_revision": 0,
    }


def with_owner_custody(value, schema_bytes, *, prior=None):
    """Independent synthetic originals; this fixture creates no current authority."""
    payload = dict(value.payload)
    authority_raw, containment_raw, clock_raw = (
        b"synthetic authority original",
        b"synthetic containment original",
        b"synthetic clock original",
    )
    evidence = payload["recovery_evidence"]
    evidence = dataclasses.replace(
        evidence,
        authority=dataclasses.replace(
            evidence.authority,
            receipt_id="authority-original",
            receipt_sha256=fixtures.sha(authority_raw),
        ),
        containment=dataclasses.replace(
            evidence.containment,
            receipt_id="containment-original",
            receipt_sha256=fixtures.sha(containment_raw),
        ),
        owner_receipt_id="owner-manifest",
    )
    snapshot = canonical_json(
        {
            "kind": "resource-reservation-snapshot-v1",
            "version": 1,
            "binding_sha256": value.scope.binding_sha256,
            "resource_generation": value.scope.resource_generation,
            "reservation_snapshot_complete": evidence.reservation_snapshot_complete,
            "reservation_records": fixtures.projection(evidence.reservation_records),
        }
    )
    now = payload["now"]
    pin = store.records.OwnerClockPin(
        evidence_sha256=fixtures.sha(clock_raw),
        observation_id="clock-original",
        observed_at=now.utc,
        observed_monotonic_ms=now.monotonic_ms,
        receive_clock_id=now.receive_clock_id,
    )
    current = dataclasses.replace(
        payload["current_fences"],
        owner_clock_pin=pin,
        containment_receipt_sha256=evidence.containment.receipt_sha256,
        reservation_snapshot_sha256=fixtures.sha(snapshot),
    )
    originals = {
        "authority": ("authority-original", authority_raw, "application/octet-stream"),
        "containment": ("containment-original", containment_raw, "application/octet-stream"),
        "clock": ("clock-original", clock_raw, "application/octet-stream"),
        "decision": ("decision-original", evidence.decision_json, "application/json"),
        "reservations": ("reservations-original", snapshot, "application/json"),
        "cancellation": (
            "run-original",
            canonical_json(complete_run(value.scope, current.cancellation_revision)),
            "application/json",
        ),
    }
    manifest = canonical_json(
        {
            "format": "aep.resource-recovery-owner-snapshot.v1",
            "scope": fixtures.projection(value.scope),
            "authority": fixtures.projection(evidence.authority),
            "containment": fixtures.projection(evidence.containment),
            "owner_clock_pin": fixtures.projection(pin),
            "originals": {
                role: {"evidence_id": ident, "sha256": fixtures.sha(raw)}
                for role, (ident, raw, _) in originals.items()
            },
        }
    )
    evidence = dataclasses.replace(evidence, owner_receipt_sha256=fixtures.sha(manifest))
    blobs = [
        store.records.EvidenceBlob(evidence_id=ident, media_type=media, content=raw)
        for ident, raw, media in originals.values()
    ]
    blobs.append(
        store.records.EvidenceBlob(
            evidence_id=evidence.owner_receipt_id, media_type="application/json", content=manifest
        )
    )
    candidate = store.recovery._evaluate_resource_recovery(
        policy=payload["compiler_policy"],
        registration=payload["registration"],
        prior=prior,
        evidence=evidence,
        now=now,
        schema_bytes=schema_bytes,
        cancel_event=Event(),
    )
    payload.update(
        current_fences=current,
        recovery_evidence=evidence,
        candidate=candidate,
        owner_evidence_ids=tuple(sorted(blob.evidence_id for blob in blobs)),
    )
    result = dataclasses.replace(
        value,
        payload=tuple(sorted(payload.items())),
        evidence=tuple(sorted(blobs, key=lambda blob: blob.evidence_id)),
    )
    return dataclasses.replace(result, canonical_bytes=fixtures.request_wire(result))


class NoSQL:
    info = SimpleNamespace(transaction_status=TransactionStatus.IDLE)

    def execute(self, *args, **kwargs):
        raise AssertionError("A rejected input reached SQL")

    def transaction(self):
        raise AssertionError("A rejected input created a transaction")


@pytest.mark.parametrize("setup", ["current", "predecessor"])
def test_native_fixture_requires_registered_c5_before_starting_database(monkeypatch, setup):
    from tests.integration.backend import test_resource_control_store as native

    from ai_support.db.migration_inventory import application_inventory

    # Explicitly remove C5 from the real inventory. No synthetic successful
    # registry, database, or migration acceptance is supplied by this guard.
    current = application_inventory()
    predecessor = tuple(
        unit for unit in current if unit.entrypoint.split(":")[1] != "migrate_resource_control"
    )
    monkeypatch.setattr(native, "application_inventory", lambda: predecessor)

    def forbidden_database():
        raise AssertionError("Database started before migration prerequisite")

    monkeypatch.setattr(native, "m69_database", forbidden_database)
    with pytest.raises(AssertionError, match="ordinary numbered C5 migration is not integrated"):
        if setup == "current":
            next(native.database.__wrapped__(lambda *_: None))
        else:
            with native._predecessor_database():
                pytest.fail("Missing migration entered the native trial")


def arguments(operation, scenario, schema_bytes):
    request = (
        scenario["owner_recovery_request"]
        if operation == "recovery"
        else scenario["requests"][operation]
    )
    payload = dict(request.payload)
    common = {"schema_bytes": schema_bytes, "cancel_event": Event()}
    if operation == "fence":
        return store.acquire_controller_fence, common | {
            "request_bytes": request.canonical_bytes,
            "expected_fence": payload["expected_fence"],
        }
    common["controller_fence"] = request.original_controller_fence
    if operation == "registration":
        return store.record_registration, common | {
            "request_bytes": request.canonical_bytes,
            "expected_registration_revision": payload["expected_registration_revision"],
        }
    if operation == "revocation":
        return store.revoke_registration, common | {
            "request_bytes": request.canonical_bytes,
            "expected_registration_revision": payload["expected_registration_revision"],
            "expected_status_revision": payload["expected_status_revision"],
        }
    if operation == "ingestion":
        return store.append_ingestion, common | {"request_bytes": request.canonical_bytes} | {
            key: payload[key]
            for key in (
                "expected_source_heads",
                "registration_receipt",
                "batch_candidate",
                "coverage_candidate",
                "first_received_pins",
            )
        }
    return store.commit_recovery_candidate, common | {
        "request_id": request.request_id,
        "request_sha256": fixtures.sha(request.canonical_bytes),
        "expected_head": payload["expected_head"],
        "current_fences": payload["current_fences"],
        "candidate": payload["candidate"],
        "evidence_bytes": request.canonical_bytes,
    }


@pytest.mark.parametrize(
    "operation", ("fence", "registration", "revocation", "ingestion", "recovery")
)
@pytest.mark.parametrize(
    "raw", (b"{}", b'{"request_id":"x","request_id":"y"}', b"\xff", b"[]", "{}")
)
def test_bad_envelopes_never_open_sql(scenario, schema_bytes, operation, raw):
    function, params = arguments(operation, scenario, schema_bytes)
    params["evidence_bytes" if operation == "recovery" else "request_bytes"] = raw
    with pytest.raises(ValueError, match=r"^resource_control_(shape|custody)$"):
        function(NoSQL(), **params)


@pytest.mark.parametrize(
    "operation", ("fence", "registration", "revocation", "ingestion", "recovery")
)
def test_cancellation_precedes_sql(scenario, schema_bytes, operation):
    function, params = arguments(operation, scenario, schema_bytes)
    params["cancel_event"].set()
    with pytest.raises(RuntimeError, match="^resource_control_cancelled$"):
        function(NoSQL(), **params)


@pytest.mark.parametrize(
    "operation", ("fence", "registration", "revocation", "ingestion", "recovery")
)
def test_active_outer_transaction_is_required(scenario, schema_bytes, operation):
    function, params = arguments(operation, scenario, schema_bytes)
    with pytest.raises(ValueError, match="^resource_control_transaction$"):
        function(NoSQL(), **params)


@pytest.mark.parametrize(
    "operation,field,value",
    (
        ("fence", "expected_fence", object()),
        ("registration", "expected_registration_revision", True),
        ("registration", "expected_registration_revision", 0.0),
        ("revocation", "expected_status_revision", False),
        ("ingestion", "expected_source_heads", []),
        ("ingestion", "batch_candidate", {}),
        ("ingestion", "first_received_pins", object()),
        ("recovery", "candidate", {}),
        ("recovery", "request_id", 1),
        ("recovery", "request_sha256", "0" * 64),
    ),
)
def test_native_arguments_checked_before_equality_or_sql(
    scenario, schema_bytes, operation, field, value
):
    function, params = arguments(operation, scenario, schema_bytes)
    params[field] = value
    with pytest.raises(ValueError, match="^resource_control_"):
        function(NoSQL(), **params)


@pytest.mark.parametrize(
    "ids", ([], ("z", "a"), ("a", "a"), tuple(str(i) for i in range(65)), (True,))
)
def test_snapshot_rejects_unbounded_or_noncanonical_selection(scenario, schema_bytes, ids):
    with pytest.raises(ValueError, match="^resource_control_"):
        store.read_store_snapshot(
            NoSQL(),
            scope=scenario["records"]["StoreScope"],
            registration_revision=1,
            batch_ids=ids,
            controller_fence=scenario["records"]["ControllerFence"],
            schema_bytes=schema_bytes,
            cancel_event=Event(),
        )


class Result:
    def __init__(self, row):
        self.row = row

    def fetchone(self):
        return self.row


class ScopeConnection:
    info = SimpleNamespace(transaction_status=TransactionStatus.INTRANS)

    def __init__(self, response):
        self.response = response
        self.calls = []

    def execute(self, query, parameters=()):
        self.calls.append((query, parameters))
        return Result(self.response)


@pytest.mark.parametrize(
    "index,value,diagnostic",
    (
        (0, "runtime", "owner"),
        (1, "other_owner", "owner"),
        (2, "another_db", "owner"),
        (3, True, "owner"),
        (4, True, "owner"),
        (5, "other_tenant", "scope"),
        (6, "other_project", "scope"),
        (7, "other_principal", "scope"),
    ),
)
def test_guc_scope_is_not_actual_owner(scenario, index, value, diagnostic):
    scope = scenario["records"]["StoreScope"]
    binding = json.loads(scope.binding_json)
    response = [
        "owner",
        "owner",
        "application_db",
        False,
        False,
        binding["tenant_id"],
        binding["application_project_id"],
        binding["principal_id"],
    ]
    response[index] = value
    connection = ScopeConnection(tuple(response))
    with pytest.raises(ValueError, match="^resource_control_" + diagnostic + "$"):
        store._scope(connection, scope)
    assert len(connection.calls) == 1
    assert "set_config" not in connection.calls[0][0]


def test_actual_scope_returns_full_binding_key(scenario):
    scope = scenario["records"]["StoreScope"]
    body = json.loads(scope.binding_json)
    connection = ScopeConnection(
        (
            "owner",
            "owner",
            "application_db",
            False,
            False,
            body["tenant_id"],
            body["application_project_id"],
            body["principal_id"],
        )
    )
    assert store._scope(connection, scope) == (
        body["tenant_id"],
        body["application_project_id"],
        scope.binding_sha256,
        scope.resource_generation,
    )


def test_original_nested_values_use_real_codec_roundtrip(scenario, schema_bytes):
    codec = store._Codec(schema_bytes, Event())
    values = {
        "CoverageRegistration": scenario["coverage_args"]["registration"],
        "ObservationBatchCandidate": scenario["coverage_args"]["observation_candidate"],
        "RecoveryCoverageCandidate": scenario["coverage_candidate"],
        "CoverageReceiveCustody": scenario["coverage_args"]["received_pins"],
        "RecoveryCandidate": scenario["recovery_candidate"],
        "RecoveryState": scenario["recovery_candidate"].next_state,
    }
    for name, value in values.items():
        raw = codec.original(name, value)
        assert raw == canonical_json(fixtures.projection(value))
        assert codec.original_read(name, raw) == value


def test_new_ingestion_preserves_first_candidate_for_actual_c3(scenario):
    args = scenario["coverage_args"]
    candidate = args["observation_candidate"]
    snapshot = scenario["records"]["StoreSnapshot"]
    payload = {
        "batch_json": args["batch_json"],
        "receipt_id": args["received_pins"].current.receipt_id,
    }
    custody = store._receive_custody(snapshot, payload, candidate)
    classified = store.coverage._classify_recovery_coverage(**(args | {"received_pins": custody}))
    assert classified.intervals == scenario["coverage_candidate"].intervals
    assert classified.intervals


def test_c3_uses_direct_origins_after_complete_snapshot_closure(scenario, schema_bytes):
    args = scenario["coverage_args"]
    first = args["received_pins"].current
    prior_first = coverage_fixtures.retained(first)
    second_body = coverage_fixtures.batch(
        coverage_fixtures.observation(),
        coverage_fixtures.observation("obs-2", 2),
        batch_id="second",
        metric_proofs=[coverage_fixtures.proof(), coverage_fixtures.proof("obs-2")],
    )
    second_raw = canonical_json(second_body)
    second_candidate = store.observations._classify_observation_batch(
        batch_json=second_raw,
        registration=args["registration"].observation,
        prior=prior_first,
        received_at=coverage_fixtures.STAMP,
        received_monotonic_ms=110,
        schema_bytes=schema_bytes,
        cancel_event=Event(),
    )
    second = store.coverage.CoverageIngestionInput(
        original_batch_json=second_raw,
        receipt_id="second-receipt",
        first_receive=second_candidate.received_time_pins,
        first_ingestion_candidate=second_candidate,
    )
    prior_second = coverage_fixtures.retained(second)
    complete_prior = store.observations.ObservationReplaySnapshot(
        batches=prior_first.batches + prior_second.batches,
        sequence_heads=prior_second.sequence_heads,
        retained_sequences=prior_first.retained_sequences + prior_second.retained_sequences,
    )
    third = coverage_fixtures.batch(
        coverage_fixtures.observation("obs-2", 2),
        coverage_fixtures.observation("obs-3", 3),
        batch_id="third",
        metric_proofs=[coverage_fixtures.proof("obs-2"), coverage_fixtures.proof("obs-3")],
    )
    raw = canonical_json(third)
    candidate = store.observations._classify_observation_batch(
        batch_json=raw,
        registration=args["registration"].observation,
        prior=complete_prior,
        received_at=coverage_fixtures.STAMP,
        received_monotonic_ms=120,
        schema_bytes=schema_bytes,
        cancel_event=Event(),
    )
    snapshot = SimpleNamespace(
        receive_custody=store.coverage.CoverageReceiveCustody(
            current=None, retained=(first, second)
        )
    )
    custody = store._receive_custody(
        snapshot, {"batch_json": raw, "receipt_id": "third-receipt"}, candidate
    )
    actual = store.coverage._classify_recovery_coverage(
        **(
            args
            | {
                "batch_json": raw,
                "observation_candidate": candidate,
                "received_pins": custody,
            }
        )
    )
    assert len(actual.intervals) == 2
    assert custody.retained == (second,)
    assert snapshot.receive_custody.retained == (first, second)
    assert (
        next(
            row for row in actual.intervals if row.ingestion_receipt_id == "second-receipt"
        ).first_received_monotonic_ms
        == 110
    )


def test_schema_drift_is_refused_without_ddl():
    class Connection:
        def execute(self, query, parameters=()):
            assert query.startswith("SELECT")
            if "SELECT c.relname" in query:
                return SimpleNamespace(
                    fetchall=lambda: [(table,) for table in sorted(schema.TABLES)]
                )
            return Result(("r", "p", True, False, False, "owner"))

    with pytest.raises(ValueError, match="^resource_control_storage$"):
        schema.verify_schema(Connection(), "owner", "runtime")


@pytest.mark.parametrize(
    "message",
    ("resource_recovery_clock", "resource_coverage_identity", "observation_batch_identity_reuse"),
)
def test_known_owner_failures_are_fixed_store_diagnostics(message):
    def failure():
        raise ValueError(message)

    with pytest.raises(ValueError, match="^resource_control_candidate$"):
        store._owner(failure)


def test_unrelated_owner_faults_are_not_fabricated_as_authority():
    def failure():
        raise ValueError("declared unrelated test fault")

    with pytest.raises(ValueError, match="^declared unrelated test fault$"):
        store._owner(failure)


@pytest.mark.parametrize(
    "closure,total,receipts,roots,accepted",
    (
        (False, 112 * 1024 * 1024, 3840, 256, True),
        (False, 112 * 1024 * 1024 + 1, 3840, 256, False),
        (False, 1, 3841, 1, False),
        (True, 128 * 1024 * 1024, 4096, 256, True),
        (True, 128 * 1024 * 1024 + 1, 4096, 256, False),
        (True, 1, 4097, 1, False),
        (True, 1, 1, 257, False),
    ),
)
def test_budget_boundary_uses_sum_of_all_retained_copies(
    schema_bytes, closure, total, receipts, roots, accepted
):
    class Connection:
        def __init__(self):
            self.queries = []
            self.update = None

        def execute(self, query, parameters):
            if type(query) is str:
                self.update = parameters
                return Result(None)
            text = query.as_string()
            self.queries.append(text)
            table = next(name for name in schema.TABLES if '"' + name + '"' in text)
            count = (
                receipts
                if table == "resource_control_requests"
                else roots
                if table == "resource_control_roots"
                else 0
            )
            # Distinct physical copies from two tables must both be charged.
            amount = (
                total // 2
                if table == "resource_control_requests"
                else total - total // 2
                if table == "resource_control_outbox"
                else 0
            )
            return Result((count, amount))

    connection = Connection()
    value = object.__new__(store._Store)
    value.connection, value.key, value.codec = (
        connection,
        ("tenant", "project", "a" * 64, 1),
        store._Codec(schema_bytes, Event()),
    )
    if accepted:
        value.charge(closure=closure)
        assert connection.update == (total, receipts, roots, "tenant", "project")
    else:
        with pytest.raises(ValueError, match="^resource_control_bounds$"):
            value.charge(closure=closure)
        assert connection.update is None
    assert len(connection.queries) == 10
    for query in connection.queries:
        table = next(name for name in schema.TABLES if '"' + name + '"' in query)
        for name, kind, _, _ in schema.COLUMNS[table]:
            if kind == "bytea":
                assert 'octet_length("' + name + '")' in query


def test_stop_never_moves_later_or_changes_clock(scenario, schema_bytes):
    codec = store._Codec(schema_bytes, Event())
    stop = store.recovery.RecoveryStop(
        deadline_monotonic_ms=500,
        deadline_utc="2026-01-01T00:00:01Z",
        origin_decision_id="decision",
        origin_revision=1,
        receive_clock_id="clock",
        translation_receipt_id=None,
        translation_receipt_sha256=None,
    )
    base = scenario["recovery_candidate"]
    candidate = dataclasses.replace(
        base, preserved_stop=stop, next_state=dataclasses.replace(base.next_state, stop=stop)
    )
    raw = codec.original("RecoveryStop", stop)
    assert store._preserved_stop(codec, raw, candidate, "clock") == raw
    for changed in (
        dataclasses.replace(stop, deadline_monotonic_ms=501),
        dataclasses.replace(stop, receive_clock_id="another"),
        dataclasses.replace(stop, deadline_monotonic_ms=None),
    ):
        altered = dataclasses.replace(
            candidate,
            preserved_stop=changed,
            next_state=dataclasses.replace(candidate.next_state, stop=changed),
        )
        with pytest.raises(ValueError, match="^resource_control_clock$"):
            store._preserved_stop(codec, raw, altered, "clock")


def repack(value, *, payload=None, blobs=None):
    result = dataclasses.replace(
        value,
        payload=value.payload if payload is None else tuple(sorted(payload.items())),
        evidence=value.evidence
        if blobs is None
        else tuple(sorted(blobs, key=lambda blob: blob.evidence_id)),
    )
    return dataclasses.replace(result, canonical_bytes=fixtures.request_wire(result))


def edit_manifest(value, mutation, *, original_role=None, original_bytes=None):
    payload = dict(value.payload)
    evidence = payload["recovery_evidence"]
    blobs = {blob.evidence_id: blob for blob in value.evidence}
    manifest = json.loads(blobs[evidence.owner_receipt_id].content)
    if original_role is not None:
        ident = manifest["originals"][original_role]["evidence_id"]
        blobs[ident] = dataclasses.replace(blobs[ident], content=original_bytes)
        manifest["originals"][original_role]["sha256"] = fixtures.sha(original_bytes)
    mutation(manifest)
    raw = canonical_json(manifest)
    blobs[evidence.owner_receipt_id] = dataclasses.replace(
        blobs[evidence.owner_receipt_id], content=raw
    )
    payload["recovery_evidence"] = dataclasses.replace(
        evidence, owner_receipt_sha256=fixtures.sha(raw)
    )
    return repack(value, payload=payload, blobs=blobs.values())


def check_custody(value, schema_bytes):
    codec = store._Codec(schema_bytes, Event())
    decoded = codec.request(value.canonical_bytes, "recovery")
    store._recovery_owner_custody(decoded, dict(decoded.payload), codec)


def test_complete_manifest_original_run_and_independent_snapshot(scenario, schema_bytes):
    value = scenario["owner_recovery_request"]
    check_custody(value, schema_bytes)
    payload = dict(value.payload)
    blobs = {blob.evidence_id: blob for blob in value.evidence}
    snapshot = blobs["reservations-original"].content
    assert fixtures.sha(snapshot) == payload["current_fences"].reservation_snapshot_sha256
    assert json.loads(snapshot)["reservation_records"] == fixtures.projection(
        payload["recovery_evidence"].reservation_records
    )
    assert json.loads(blobs["run-original"].content)["cancellation_generation"] == 0


@pytest.mark.parametrize(
    "change", ("hash", "missing_role", "extra_role", "own_hash", "self_reference", "wrong_scope")
)
def test_manifest_closed_roles_hashes_and_nonrecursive_shape(scenario, schema_bytes, change):
    def mutation(body):
        if change == "hash":
            body["originals"]["authority"]["sha256"] = "0" * 64
        elif change == "missing_role":
            del body["originals"]["clock"]
        elif change == "extra_role":
            body["originals"]["extra"] = body["originals"]["clock"]
        elif change == "own_hash":
            body["owner_receipt_sha256"] = "a" * 64
        elif change == "self_reference":
            body["originals"]["clock"]["evidence_id"] = "owner-manifest"
        else:
            body["scope"]["resource_generation"] += 1

    altered = edit_manifest(scenario["owner_recovery_request"], mutation)
    with pytest.raises(ValueError, match="^resource_control_custody$"):
        check_custody(altered, schema_bytes)


@pytest.mark.parametrize("change", ("missing", "extra", "duplicate"))
def test_owner_evidence_id_set_is_exact(scenario, schema_bytes, change):
    value = scenario["owner_recovery_request"]
    payload = dict(value.payload)
    blobs = list(value.evidence)
    ids = list(payload["owner_evidence_ids"])
    if change == "missing":
        ids.pop()
    elif change == "extra":
        ids.append("extra")
        blobs.append(
            store.records.EvidenceBlob(
                evidence_id="extra", media_type="application/octet-stream", content=b"extra"
            )
        )
    else:
        ids.append(ids[0])
    payload["owner_evidence_ids"] = tuple(sorted(ids))
    with pytest.raises(ValueError, match="^resource_control_(identity|custody)$"):
        check_custody(repack(value, payload=payload, blobs=blobs), schema_bytes)


@pytest.mark.parametrize(
    "change",
    (
        "tenant",
        "project",
        "run",
        "case",
        "objective",
        "cancellation",
        "case_receipt",
        "invalid_time",
    ),
)
def test_complete_run_original_cannot_be_substituted_or_guessed_zero(
    scenario, schema_bytes, change
):
    value = scenario["owner_recovery_request"]
    run = json.loads(
        next(blob.content for blob in value.evidence if blob.evidence_id == "run-original")
    )
    if change == "tenant":
        run["tenant_id"] = "other"
    elif change == "project":
        run["application_project_id"] = "other"
    elif change == "run":
        run["run_id"] = "other"
    elif change == "case":
        run.update(case_id="other", case_generation=1)
    elif change == "objective":
        run["objective_revision"] += 1
    elif change == "cancellation":
        run["cancellation_generation"] = 1
    elif change == "invalid_time":
        run["created_at"] = "not-a-timestamp"
    else:
        run = {"case_id": "case", "cancellation_generation": 0}
    altered = edit_manifest(
        value, lambda body: None, original_role="cancellation", original_bytes=canonical_json(run)
    )
    with pytest.raises(ValueError, match="^resource_control_(custody|identity)$"):
        check_custody(altered, schema_bytes)


def test_clock_pin_must_equal_original_now_even_with_matching_manifest(scenario, schema_bytes):
    value = scenario["owner_recovery_request"]
    payload = dict(value.payload)
    pin = dataclasses.replace(
        payload["current_fences"].owner_clock_pin,
        observed_monotonic_ms=payload["now"].monotonic_ms + 1,
    )
    payload["current_fences"] = dataclasses.replace(payload["current_fences"], owner_clock_pin=pin)
    value = repack(value, payload=payload)
    value = edit_manifest(
        value, lambda manifest: manifest.update(owner_clock_pin=fixtures.projection(pin))
    )
    with pytest.raises(ValueError, match="^resource_control_clock$"):
        check_custody(value, schema_bytes)


@pytest.mark.parametrize("change", ("completeness", "record_bytes"))
def test_reservation_snapshot_preserves_complete_original_bytes(scenario, schema_bytes, change):
    value = scenario["owner_recovery_request"]
    payload = dict(value.payload)
    evidence = payload["recovery_evidence"]
    if change == "completeness":
        evidence = dataclasses.replace(evidence, reservation_snapshot_complete=False)
    else:
        body = json.loads(evidence.reservation_records[0])
        body["reserved"] += 1
        evidence = dataclasses.replace(evidence, reservation_records=(canonical_json(body),))
    payload["recovery_evidence"] = evidence
    with pytest.raises(ValueError, match="^resource_control_custody$"):
        check_custody(repack(value, payload=payload), schema_bytes)


def test_reservation_snapshot_preserves_tuple_order(schema_bytes, scenario):
    value = scenario["requests"]["recovery"]
    payload = dict(value.payload)
    evidence = payload["recovery_evidence"]
    second = json.loads(evidence.reservation_records[0]) | {"reservation_id": "another-reservation"}
    decision = json.loads(evidence.decision_json)
    decision["reservation_ids"].append(second["reservation_id"])
    payload["recovery_evidence"] = dataclasses.replace(
        evidence,
        reservation_records=evidence.reservation_records + (canonical_json(second),),
        decision_json=canonical_json(decision),
    )
    value = with_owner_custody(repack(value, payload=payload), schema_bytes)
    check_custody(value, schema_bytes)
    payload = dict(value.payload)
    evidence = payload["recovery_evidence"]
    payload["recovery_evidence"] = dataclasses.replace(
        evidence, reservation_records=evidence.reservation_records[::-1]
    )
    with pytest.raises(ValueError, match="^resource_control_custody$"):
        check_custody(repack(value, payload=payload), schema_bytes)


@pytest.mark.parametrize("state", ("warning", "normal"))
def test_native_recovery_fixture_prepares_real_owners_without_sql(
    schema_bytes, scenario, monkeypatch, state
):
    from tests.integration.backend import test_resource_control_store as native

    trial = native.recovery_trial(native.trial.__wrapped__(None, schema_bytes, scenario))
    source = trial["registration_payload"]
    reg = source["coverage_registration"].recovery
    fence = dataclasses.replace(
        scenario["records"]["ControllerFence"],
        binding_sha256=trial["scope"].binding_sha256,
        receive_clock_id=reg.receive_clock_id,
    )
    registration_request = native.request(
        "registration", trial["scope"], fence, source, evidence=trial["registration_evidence"]
    )
    with pytest.raises(ValueError, match="^resource_control_transaction$"):
        store.record_registration(
            NoSQL(),
            request_bytes=registration_request.canonical_bytes,
            expected_registration_revision=0,
            controller_fence=fence,
            schema_bytes=schema_bytes,
            cancel_event=Event(),
        )
    receipt = dataclasses.replace(
        scenario["records"]["RegistrationReceipt"],
        binding_sha256=trial["scope"].binding_sha256,
        controller_fence=fence,
        receive_clock_id=reg.receive_clock_id,
        source_assignments=source["source_assignments"],
        policy_sha256=reg.policy_sha256,
        profile_sha256=reg.profile_sha256,
        registration_sha256=reg.registration_sha256,
        platform_profile_digest=reg.platform_profile_digest,
        qualification_receipt_ids=(reg.qualification_receipt_id,),
    )
    pairs = sorted(
        {(row.source_id, row.source_incarnation) for row in source["source_assignments"]}
    )
    heads = tuple(
        store.SourceHeadRevision(
            source_id=ident, source_incarnation=incarnation, revision=0, last_sequence=0
        )
        for ident, incarnation in pairs
    )
    snap = dataclasses.replace(
        scenario["records"]["StoreSnapshot"],
        scope=trial["scope"],
        controller_fence=fence,
        registration_receipt=receipt,
        source_heads=heads,
    )
    monkeypatch.setattr(native, "snapshot", lambda *args, **kwargs: snap)
    value = native.recovery_proposal(trial, NoSQL(), fence, receipt, state=state)
    assert (dict(value.payload)["candidate"].next_state is None) == (state == "normal")
    check_custody(value, schema_bytes)
    with pytest.raises(ValueError, match="^resource_control_transaction$"):
        native.commit_recovery(trial, NoSQL(), fence, value)


def test_recovery_historical_replay_checks_original_registration_revocation(
    scenario, schema_bytes, monkeypatch
):
    """Offline branch control; this does not claim a native transaction outcome."""

    class HistoricalStore:
        def lock(self):
            return {"registration_revision": 2, "registration_status": "active"}

        def fence(self, root, supplied):
            pass

        def active(self, root):
            return scenario["records"]["RegistrationReceipt"], {}

        def heads(self):
            return ()

        def rows(self, table, tail, parameters):
            assert table == "resource_control_registration_status" and parameters == (1,)
            return [{"status": "revoked"}]

        def replay(self, *args):
            return scenario["records"]["DurableRecoveryReceipt"]

    @contextmanager
    def participant(*args):
        yield HistoricalStore()

    monkeypatch.setattr(store, "_participant", participant)
    function, params = arguments("recovery", scenario, schema_bytes)
    with pytest.raises(ValueError, match="^resource_control_registration$"):
        function(NoSQL(), **params)


@pytest.mark.parametrize(
    ("receipt_changes", "original_status", "error"),
    (
        ({}, "revoked", "registration"),
        ({}, "active", None),
        ({"registration_id": "renewed-registration"}, "active", "custody"),
        ({"registration_revision": 2}, "active", "custody"),
        ({"registration_sha256": "f" * 64}, "active", "custody"),
    ),
    ids=("revoked-original", "active-original", "changed-id", "changed-revision", "changed-digest"),
)
def test_ingestion_alias_checks_revoked_original_after_renewal(
    scenario, schema_bytes, monkeypatch, receipt_changes, original_status, error
):
    """Actual decoding/replay branch over retained R1/R2 rows; no SQL acceptance."""
    original = scenario["requests"]["ingestion"]
    payload = dict(original.payload)
    codec = store._Codec(schema_bytes, Event())
    first_registration = payload["registration_receipt"]
    renewed = dataclasses.replace(
        first_registration, revision=2, registration_id="renewed-registration"
    )
    custody = store.coverage.CoverageReceiveCustody(
        current=store.coverage.CoverageIngestionInput(
            original_batch_json=payload["batch_json"],
            receipt_id=payload["receipt_id"],
            first_receive=payload["first_received_pins"],
            first_ingestion_candidate=payload["batch_candidate"],
        ),
        retained=(),
    )
    custody_bytes = codec.original("CoverageReceiveCustody", custody)
    receipt = dataclasses.replace(
        scenario["records"]["DurableIngestionReceipt"],
        custody_sha256=fixtures.sha(custody_bytes),
        request_sha256=fixtures.sha(original.canonical_bytes),
    )
    receipt = dataclasses.replace(receipt, **receipt_changes)
    retained = {
        "batch_id": json.loads(payload["batch_json"])["batch_id"],
        "batch_bytes": payload["batch_json"],
        "batch_sha256": fixtures.sha(payload["batch_json"]),
        "candidate_bytes": codec.original("ObservationBatchCandidate", payload["batch_candidate"]),
        "coverage_bytes": codec.original(
            "RecoveryCoverageCandidate", payload["coverage_candidate"]
        ),
        "custody_bytes": custody_bytes,
        "receipt_bytes": codec.encode(receipt),
        "receipt_id": payload["receipt_id"],
        "request_id": original.request_id,
    }
    statuses = {1: [{"status": original_status}], 2: [{"status": "active"}]}
    registrations = {
        row.revision: {"receipt_bytes": codec.encode(row)} for row in (first_registration, renewed)
    }
    root = {"registration_revision": 2, "registration_status": "active"}
    heads = receipt.source_heads
    quota = {"request_count": 4, "binding_count": 1, "charged_payload_bytes": 12345}

    class HistoricalStore:
        def lock(self):
            return root

        def fence(self, locked, supplied):
            assert locked is root and supplied == original.original_controller_fence

        def active(self, locked):
            assert locked is root
            return renewed, {}

        def heads(self):
            return heads

        def replay(self, request, expected, kind):
            assert request.request_id != original.request_id
            return None

        def request_row(self, ident, operation):
            assert ident == original.request_id and operation == "ingestion"
            return original

        def one(self, table, tail, parameters):
            if table == "resource_control_registrations":
                return registrations[parameters[0]]
            assert table == "resource_control_ingestions" and parameters == (retained["batch_id"],)
            return retained

        def rows(self, table, tail, parameters):
            assert table == "resource_control_registration_status"
            return statuses[parameters[0]]

    historical = HistoricalStore()
    historical.codec = codec

    @contextmanager
    def participant(*args):
        yield historical

    monkeypatch.setattr(store, "_participant", participant)
    alias = repack(
        dataclasses.replace(original, request_id="new-request-after-renewal"),
        payload=payload | {"registration_receipt": renewed},
    )
    before = (
        repr(root),
        repr(heads),
        repr(quota),
        repr(statuses),
        repr(registrations),
        repr(retained),
    )
    function, params = arguments("ingestion", scenario, schema_bytes)
    params.update(request_bytes=alias.canonical_bytes, registration_receipt=renewed)
    try:
        if error is None:
            assert function(NoSQL(), **params) == receipt
        else:
            with pytest.raises(ValueError, match="^resource_control_" + error + "$"):
                function(NoSQL(), **params)
    finally:
        assert before == (
            repr(root),
            repr(heads),
            repr(quota),
            repr(statuses),
            repr(registrations),
            repr(retained),
        )
