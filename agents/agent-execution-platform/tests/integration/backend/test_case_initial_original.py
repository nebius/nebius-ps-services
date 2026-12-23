"""Real PostgreSQL reader checks over explicitly fixture-written journal tuples.

No genuine Case producer, worker authentication, current C10 or effect is proven.
Run with --assert=plain; the existing fixture owns protected credentials/cleanup.
"""

import copy
import hashlib
import json
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from threading import Event

import pytest
from psycopg import sql
from psycopg.types.json import Jsonb
from tests.fixtures.foundation import DatabaseFixture
from tests.unit.test_case_initial_original import END, NOW, original_rows

from ai_support.cases.initial_original import InitialOriginalError, read_initial_create_original
from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.db.transaction import tenant_transaction

pytestmark = pytest.mark.local_network
TABLES = (
    "cases",
    "case_intakes",
    "commands",
    "command_inputs",
    "command_receipts",
    "workflow_bindings",
    "case_application_heads",
    "case_transitions",
    "case_projections",
    "case_events",
    "case_messages",
    "case_fences",
)


class ObservedDatabase(DatabaseFixture):
    def record_resources(self, phase):
        path = os.environ.get("AEP_INITIAL_ORIGINAL_EVIDENCE")
        if path and hasattr(self, "directory"):
            with Path(path).open("a") as stream:
                stream.write(
                    json.dumps(
                        {
                            "phase": phase,
                            "owner": self.owner,
                            "container_id": self.container_id,
                            "volume_ids": self.volume_ids,
                            "directory": str(self.directory),
                        }
                    )
                    + "\n"
                )

    def __enter__(self):
        super().__enter__()
        self.record_resources("allocated")
        return self

    def close(self):
        self.record_resources("closing")
        super().close()
        self.record_resources("absent")


@pytest.fixture(scope="module")
def database():
    with ObservedDatabase() as result:
        yield result


@pytest.fixture(scope="module")
def registry():
    return ContractRegistry()


def digest(value):
    return hashlib.sha256(canonical_json(value)).hexdigest()


def candidate():
    suffix = uuid.uuid4().hex

    def replace(value):
        if isinstance(value, dict):
            return {key: replace(item) for key, item in value.items()}
        if isinstance(value, list):
            return [replace(item) for item in value]
        if isinstance(value, str) and value.endswith("-original"):
            return value + "-" + suffix
        return value

    rows = replace(original_rows())
    for index in (0, 3, 8, 10, 12, 14):
        rows[index + 1] = canonical_json(rows[index]["record"])
        if index != 3:
            rows[index]["record_digest"] = hashlib.sha256(rows[index + 1]).hexdigest()
    rows[2]["record"]["payload_digest"] = digest(rows[3]["record"])
    rows[8]["decision_digest"] = digest(
        {
            "schema_version": 1,
            "operation": "commit_initial_create",
            **{
                key: rows[0][key]
                for key in (
                    "tenant_id",
                    "application_project_id",
                    "case_id",
                    "command_id",
                    "workflow_binding_id",
                )
            },
            "generation": 1,
            "input_digest": rows[2]["record"]["payload_digest"],
            "transition_sequence": 1,
        }
    )
    return rows


@contextmanager
def connection(database, rows, *, runtime=False, readonly=False):
    with database.connect(runtime=runtime) as db:
        if readonly:
            db.execute("SET TRANSACTION READ ONLY")
        with tenant_transaction(
            db,
            tenant_id=rows[0]["tenant_id"],
            principal_id="fixture-original-reader",
            application_project_id=rows[0]["application_project_id"],
        ):
            yield db


def insert(db, table, row):
    db.execute(
        sql.SQL("INSERT INTO aep.{} ({}) VALUES ({})").format(
            sql.Identifier(table),
            sql.SQL(",").join(map(sql.Identifier, row)),
            sql.SQL(",").join(sql.Placeholder() for _ in row),
        ),
        tuple(Jsonb(value) if isinstance(value, dict) else value for value in row.values()),
    )


def with_raw(row, raw):
    return {**row, "canonical_bytes": raw}


def admit(db, rows):
    """Fixture admin setup; no product admission or original authority claim."""
    scope = {key: rows[0][key] for key in ("tenant_id", "application_project_id")}
    db.execute(
        "INSERT INTO aep.tenants VALUES (%s,%s,'Synthetic original reader',0)",
        (scope["tenant_id"], scope["tenant_id"]),
    )
    db.execute("INSERT INTO aep.access_projects VALUES (%s,%s,'{}')", tuple(scope.values()))
    insert(
        db,
        "case_fences",
        {
            **scope,
            "case_id": rows[0]["case_id"],
            "record": {
                "case_id": rows[0]["case_id"],
                "generation": 1,
                "admission_open": True,
                "recovery_generation": "historical-recovery",
                "generation_deadline": END,
                "cancel_requested": False,
                "cancellation_generation": 0,
                "effect_admission_generation": 0,
            },
        },
    )
    insert(db, "workflow_bindings", rows[6])
    insert(db, "cases", with_raw(rows[14], rows[15]))
    insert(db, "commands", rows[2])
    insert(db, "command_inputs", with_raw(rows[3], rows[4]))
    pending = copy.deepcopy(rows[5])
    pending["record"].update(status="received", projection_version=0)
    insert(db, "command_receipts", pending)
    message = {
        "message_id": "seed-" + rows[0]["case_id"],
        "case_id": rows[0]["case_id"],
        "principal_id": rows[2]["record"]["principal_id"],
        "message": rows[3]["record"]["request"]["message"],
        "created_at": NOW,
    }
    insert(
        db,
        "case_messages",
        {
            **scope,
            "case_id": rows[0]["case_id"],
            "message_id": message["message_id"],
            "record": message,
            "canonical_bytes": canonical_json(message),
            "record_digest": digest(message),
        },
    )
    insert(db, "case_intakes", with_raw(rows[0], rows[1]))


def finalize(db, rows, *, omit=()):
    for table, index in (
        ("case_application_heads", 7),
        ("case_transitions", 8),
        ("case_projections", 10),
        ("case_events", 12),
    ):
        if table not in omit:
            insert(db, table, rows[index] if index == 7 else with_raw(rows[index], rows[index + 1]))
    db.execute(
        "UPDATE aep.command_receipts SET record=%s WHERE tenant_id=%s AND application_project_id=%s AND command_id=%s",
        (
            Jsonb(rows[5]["record"]),
            rows[0]["tenant_id"],
            rows[0]["application_project_id"],
            rows[0]["command_id"],
        ),
    )


def prepare(database, rows, *, applied=True):
    with connection(database, rows) as db:
        admit(db, rows)
        if applied:
            finalize(db, rows)


def read(db, registry, rows, **changes):
    scope = {key: rows[0][key] for key in ("tenant_id", "application_project_id", "case_id")}
    return read_initial_create_original(db, registry, **(scope | changes))


def snapshot(database, rows):
    return {
        table: digest(
            [
                item[0]
                for item in database.observe(
                    sql.SQL(
                        "SELECT to_jsonb(t) FROM aep.{} t WHERE tenant_id=%s ORDER BY to_jsonb(t)::text"
                    )
                    .format(sql.Identifier(table))
                    .as_string(),
                    (rows[0]["tenant_id"],),
                )
            ]
        )
        for table in TABLES
    }


def test_actual_readonly_snapshot_no_business_writes_and_expired_original(database, registry):
    rows = candidate()
    prepare(database, rows)
    before = snapshot(database, rows)
    with connection(database, rows, runtime=True, readonly=True) as db:
        result = read(db, registry, rows)
        assert db.execute("SELECT clock_timestamp() > %s::timestamptz", (END,)).fetchone() == (
            True,
        )
        assert result.input.canonical_bytes == rows[4]
        assert result.transition.canonical_bytes == rows[9]
        assert result.projection.canonical_bytes == rows[11]
        assert result.event.canonical_bytes == rows[13]
    assert snapshot(database, rows) == before


@pytest.mark.parametrize("key", ["tenant_id", "application_project_id", "case_id"])
def test_foreign_scope_refuses(database, registry, key):
    rows = candidate()
    prepare(database, rows)
    with (
        connection(database, rows, runtime=True, readonly=True) as db,
        pytest.raises(InitialOriginalError),
    ):
        read(db, registry, rows, **{key: "foreign"})


@pytest.mark.parametrize(
    "fault", ["pending", "rejected", "expired", "decision", "noncanonical_projection"]
)
def test_storage_valid_but_reader_ineligible_originals(database, registry, fault):
    rows = candidate()
    if fault in ("rejected", "expired"):
        rows[5]["record"].update(status=fault, projection_version=0, reason_code="fixture-negative")
        rows[8].update(
            projection_version=0, event_sequence=0, record=copy.deepcopy(rows[5]["record"])
        )
        rows[9] = canonical_json(rows[8]["record"])
        rows[8]["record_digest"] = digest(rows[8]["record"])
        rows[7].update(projection_version=0, event_sequence=0)
        with connection(database, rows) as db:
            admit(db, rows)
            finalize(db, rows, omit=("case_projections", "case_events"))
    else:
        if fault == "decision":
            rows[8]["decision_digest"] = "f" * 64
        if fault == "noncanonical_projection":
            rows[11] = b" " + rows[11]
            rows[10]["record_digest"] = hashlib.sha256(rows[11]).hexdigest()
        prepare(database, rows, applied=fault != "pending")
    before = snapshot(database, rows)
    with (
        connection(database, rows, runtime=True, readonly=True) as db,
        pytest.raises(InitialOriginalError),
    ):
        read(db, registry, rows)
    assert snapshot(database, rows) == before


def append_message(db, rows):
    """A second synthetic committed tuple exercises genuine M33 constraints."""
    command = {
        **rows[2]["record"],
        "command_id": rows[0]["command_id"] + "-message",
        "sequence": 2,
        "kind": "message",
    }
    payload = copy.deepcopy(rows[3]["record"])
    payload.update(
        source_operation="messages_case",
        request={
            "generation": 1,
            "expected_objective_revision": 1,
            "message": "Later fixture message",
        },
    )
    command.update(payload_ref=command["command_id"], payload_digest=digest(payload))
    scope = {key: rows[0][key] for key in ("tenant_id", "application_project_id")}
    db.execute(
        "UPDATE aep.workflow_bindings SET record=jsonb_set(record,'{next_sequence}','3') WHERE tenant_id=%s AND workflow_binding_id=%s",
        (scope["tenant_id"], command["workflow_binding_id"]),
    )
    insert(
        db,
        "commands",
        {
            **scope,
            "command_id": command["command_id"],
            "workflow_binding_id": command["workflow_binding_id"],
            "sequence": 2,
            "record": command,
        },
    )
    insert(
        db,
        "command_inputs",
        {
            **scope,
            "command_id": command["command_id"],
            "input_kind": "case_message",
            "approval_id": None,
            "expected_version": None,
            "record": payload,
            "canonical_bytes": canonical_json(payload),
        },
    )
    receipt = {
        **rows[5]["record"],
        "command_id": command["command_id"],
        "sequence": 2,
        "projection_version": 2,
    }
    insert(
        db, "command_receipts", {**scope, "command_id": command["command_id"], "record": receipt}
    )
    decision = {
        "schema_version": 1,
        "operation": "commit_case_message",
        **scope,
        "case_id": command["case_id"],
        "generation": 1,
        "workflow_binding_id": command["workflow_binding_id"],
        "command_id": command["command_id"],
        "input_digest": command["payload_digest"],
        "transition_sequence": 2,
        "expected_objective_revision": 1,
    }
    transition = {
        **rows[8],
        "command_id": command["command_id"],
        "transition_sequence": 2,
        "command_sequence": 2,
        "projection_version": 2,
        "event_sequence": 2,
        "decision_digest": digest(decision),
        "record": receipt,
        "record_digest": digest(receipt),
    }
    insert(db, "case_transitions", with_raw(transition, canonical_json(receipt)))
    projection = {**rows[10]["record"], "projection_version": 2}
    insert(
        db,
        "case_projections",
        with_raw(
            {
                **rows[10],
                "command_id": command["command_id"],
                "transition_sequence": 2,
                "projection_version": 2,
                "record": projection,
                "record_digest": digest(projection),
            },
            canonical_json(projection),
        ),
    )
    event = {
        **rows[12]["record"],
        "event_id": rows[12]["event_id"] + "-message",
        "sequence": 2,
        "projection_version": 2,
        "event_type": "conversation_changed",
        "causation_id": command["command_id"],
    }
    insert(
        db,
        "case_events",
        with_raw(
            {
                **rows[12],
                "command_id": command["command_id"],
                "transition_sequence": 2,
                "projection_version": 2,
                "event_sequence": 2,
                "event_id": event["event_id"],
                "record": event,
                "record_digest": digest(event),
            },
            canonical_json(event),
        ),
    )
    message = {
        "message_id": "later-" + rows[0]["case_id"],
        "case_id": rows[0]["case_id"],
        "principal_id": command["principal_id"],
        "message": payload["request"]["message"],
        "created_at": NOW,
    }
    insert(
        db,
        "case_messages",
        {
            **scope,
            "message_id": message["message_id"],
            "case_id": message["case_id"],
            "generation": 1,
            "command_id": command["command_id"],
            "workflow_binding_id": command["workflow_binding_id"],
            "transition_sequence": 2,
            "conversation_sequence": 2,
            "record": message,
            "record_digest": digest(message),
            "canonical_bytes": canonical_json(message),
        },
    )
    db.execute(
        "UPDATE aep.case_application_heads SET last_applied_sequence=2,last_transition_sequence=2,projection_version=2,event_sequence=2 WHERE tenant_id=%s AND case_id=%s",
        (scope["tenant_id"], rows[0]["case_id"]),
    )


def test_later_committed_message_preserves_original(database, registry):
    rows = candidate()
    prepare(database, rows)
    with connection(database, rows, runtime=True, readonly=True) as db:
        original = read(db, registry, rows)
    with connection(database, rows) as db:
        append_message(db, rows)
    with connection(database, rows, runtime=True, readonly=True) as db:
        assert read(db, registry, rows) == original
        assert db.execute(
            "SELECT projection_version,event_sequence FROM aep.case_application_heads WHERE case_id=%s",
            (rows[0]["case_id"],),
        ).fetchone() == (2, 2)


def test_concurrent_uncommitted_application_then_complete_snapshot(database, registry):
    rows = candidate()
    prepare(database, rows, applied=False)
    ready, release = Event(), Event()

    def writer():
        with connection(database, rows) as db:
            finalize(db, rows)
            ready.set()
            assert release.wait(10)

    with ThreadPoolExecutor(max_workers=1) as workers:
        future = workers.submit(writer)
        try:
            assert ready.wait(10)
            with (
                connection(database, rows, runtime=True, readonly=True) as db,
                pytest.raises(InitialOriginalError),
            ):
                read(db, registry, rows)
        finally:
            release.set()
        future.result(timeout=10)
    with connection(database, rows, runtime=True, readonly=True) as db:
        assert read(db, registry, rows).transition.canonical_bytes == rows[9]


def test_single_select_result_survives_concurrent_commit_before_fetch(database, registry):
    rows = candidate()
    prepare(database, rows)
    with connection(database, rows, runtime=True, readonly=True) as db:
        original = read(db, registry, rows)

        class CommitBetweenExecuteAndFetch:
            calls = 0

            def execute(self, statement, parameters):
                self.calls += 1
                cursor = db.execute(statement, parameters)
                with connection(database, rows) as writer:
                    append_message(writer, rows)
                return cursor

        reader = CommitBetweenExecuteAndFetch()
        assert read(reader, registry, rows) == original
        assert reader.calls == 1


def test_partial_uncommitted_tuple_is_refused_and_rolled_back(database, registry):
    rows = candidate()
    prepare(database, rows, applied=False)
    before = snapshot(database, rows)
    with connection(database, rows) as db, db.transaction(force_rollback=True):
        finalize(db, rows, omit=("case_events",))
        with pytest.raises(InitialOriginalError):
            read(db, registry, rows)
    assert snapshot(database, rows) == before
