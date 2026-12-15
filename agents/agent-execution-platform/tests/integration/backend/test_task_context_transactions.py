"""Authored owner-database trials; original producers are labelled fixtures.

Do not execute until root admits the frozen predecessor and resource owners.
"""

import json
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from threading import Barrier, Event

import pytest
from psycopg import errors, sql
from psycopg.types.json import Jsonb
from tests.fixtures.task_context import claim, documents, proposal, seed
from tests.integration.backend.test_credential_connections import ObservedDatabase

from ai_support.contracts import canonical_json
from ai_support.db.binding import check_identity, validate_connection
from ai_support.db.transaction import tenant_transaction
from ai_support.task_context import (
    WorkingStateError,
    WorkingStateScope,
    append_working_state,
    install_foundation_schema,
    read_blocked_context,
)
from ai_support.task_context.schema import TABLES

pytestmark = pytest.mark.local_network


@pytest.fixture(scope="module")
def database(record_testsuite_property):
    with ObservedDatabase() as result:
        record_testsuite_property("context_fixture_directory", str(result.directory))
        record_testsuite_property("context_container", result.container_id)
        for volume in result.volume_ids:
            record_testsuite_property("context_volume", volume)
        binding = result.bindings["application"]
        # Authenticate the original migration login before its native role change.
        import psycopg

        url = result.migration_urls["application_db"]
        validate_connection(binding, url, "migration")
        with psycopg.connect(url) as connection:
            check_identity(connection, binding, "migration")
            connection.execute(
                sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(binding["owner_role"]))
            )
            connection.execute("SET LOCAL statement_timeout='20s'")
            connection.execute("SET LOCAL lock_timeout='10s'")
            install_foundation_schema(connection)
        yield result


@contextmanager
def transaction(context, *, runtime=False, principal=None):
    scope = context["scope"]
    with context["database"].connect(runtime=runtime) as connection:
        connection.execute("SET LOCAL statement_timeout='15s'")
        connection.execute("SET LOCAL lock_timeout='8s'")
        with tenant_transaction(
            connection,
            tenant_id=scope.tenant_id,
            principal_id=principal or scope.principal_id,
            application_project_id=scope.application_project_id,
        ):
            yield connection


@pytest.fixture
def context(database):
    identity = uuid.uuid4().hex
    docs = documents(
        scope={
            "tenant_id": identity,
            "application_project_id": identity,
            "run_id": "run-" + identity,
            "task_id": "task-" + identity,
        }
    )
    result = {"database": database, "docs": docs, "scope": WorkingStateScope(**docs.head["scope"])}
    with transaction(result) as connection:
        connection.execute(
            "INSERT INTO aep.tenants VALUES (%s,%s,'Synthetic context tenant',0)",
            (identity, identity),
        )
        connection.execute(
            "INSERT INTO aep.access_projects VALUES (%s,%s,'{}')", (identity, identity)
        )
        seed(connection, docs)
    return result


def append(context, value=None, *, key="key-a", input_id="input-a", connection=None):
    raw = canonical_json(proposal(claim()) if value is None else value)
    kwargs = dict(
        scope=context["scope"], input_receipt_id=input_id, idempotency_key=key, proposal_bytes=raw
    )
    if connection is not None:
        return append_working_state(connection, **kwargs)
    with transaction(context) as db:
        return append_working_state(db, **kwargs)


def observed(context):
    # Observe every byte and predecessor row independently; no changed-table exemptions.
    database = context["database"]
    tenant = context["scope"].tenant_id
    result = {
        table: database.observe(
            "SELECT to_jsonb(t) FROM aep."
            + table
            + " t WHERE tenant_id=%s ORDER BY to_jsonb(t)::text",
            (tenant,),
        )
        for table in TABLES
    }
    for table in ("tenants", "access_projects"):
        result[table] = database.observe(
            "SELECT to_jsonb(t) FROM aep."
            + table
            + " t WHERE tenant_id=%s ORDER BY to_jsonb(t)::text",
            (tenant,),
        )
    return result


def steer(context, **updates):
    with transaction(context) as connection:
        row = connection.execute(
            "SELECT payload FROM aep.task_context_heads WHERE tenant_id=%s AND application_project_id=%s AND run_id=%s AND task_id=%s FOR UPDATE",
            tuple(
                context["scope"].__getattribute__(key)
                for key in ("tenant_id", "application_project_id", "run_id", "task_id")
            ),
        ).fetchone()[0]
        row.update(updates)
        row["context_revision"] += 1
        connection.execute(
            "UPDATE aep.task_context_heads SET payload=%s WHERE tenant_id=%s",
            (Jsonb(row), context["scope"].tenant_id),
        )


def test_atomic_append_original_replay_and_permanently_blocked_snapshot(context):
    before = observed(context)
    first = append(context, proposal(claim(refs=("source-a",))))
    after = observed(context)
    assert (
        before["tenants"] == after["tenants"]
        and before["access_projects"] == after["access_projects"]
    )
    assert (
        len(after["task_working_state_admissions"])
        == len(after["task_working_claim_versions"])
        == len(after["task_context_refresh_intents"])
        == 1
    )
    head = after["task_context_heads"][0][0]["payload"]
    assert head["context_revision"] == head["accepted_admissions"] == 1
    assert head["progress_sequence"] == 0 and head["input_sealed_revision"] == 0
    with transaction(context) as connection:
        result = append_working_state(
            connection,
            scope=context["scope"],
            input_receipt_id="unused-now",
            idempotency_key="key-a",
            proposal_bytes=json.dumps(proposal(claim(refs=("source-a",))), indent=4).encode(),
        )
        snapshot = json.loads(read_blocked_context(connection, scope=context["scope"]))
    assert result == first and observed(context) == after
    assert snapshot == {
        "outcome": "blocked_required_state",
        "brief": None,
        "manifest": None,
        "reason_code": "context_compiler_unavailable",
        "resource_view": None,
    }
    steer(context, input_manifest_id="next-input", input_sealed_revision=1)
    steered = observed(context)
    assert append(context, proposal(claim(refs=("source-a",))), input_id="missing") == first
    assert observed(context) == steered
    with pytest.raises(WorkingStateError, match="idempotency_conflict"):
        append(context, proposal(claim("changed")))
    assert observed(context) == steered


def test_same_input_receipt_remains_usable_after_context_revision(context):
    append(context, proposal())
    append(context, proposal(claim(), revision=1), key="second")
    state = observed(context)
    assert len(state["task_working_state_admissions"]) == 2
    assert state["task_context_heads"][0][0]["payload"]["input_sealed_revision"] == 0


@pytest.mark.parametrize(
    "table",
    [
        "task_working_state_admissions",
        "task_working_claim_versions",
        "task_context_refresh_intents",
        "task_context_heads",
    ],
)
def test_write_faults_roll_back_every_scoped_row(context, table):
    before = observed(context)
    suffix = uuid.uuid4().hex
    with transaction(context) as connection:
        connection.execute(
            sql.SQL(
                "CREATE FUNCTION aep.{}() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'declared context write failure'; END $$"
            ).format(sql.Identifier("fault_" + suffix))
        )
        event = "UPDATE" if table == "task_context_heads" else "INSERT"
        connection.execute(
            sql.SQL(
                "CREATE TRIGGER zz_context_fault BEFORE "
                + event
                + " ON aep.{} FOR EACH ROW EXECUTE FUNCTION aep.{}()"
            ).format(sql.Identifier(table), sql.Identifier("fault_" + suffix))
        )
    try:
        with pytest.raises(errors.RaiseException):
            append(context)
        assert observed(context) == before
    finally:
        with transaction(context) as connection:
            connection.execute(
                sql.SQL("DROP TRIGGER zz_context_fault ON aep.{}").format(sql.Identifier(table))
            )
            connection.execute(
                sql.SQL("DROP FUNCTION aep.{}()").format(sql.Identifier("fault_" + suffix))
            )


def test_outer_rollback_and_savepoint_failure_leave_original_outer_transaction(context):
    before = observed(context)
    with pytest.raises(RuntimeError, match="outer rollback"), transaction(context) as connection:
        append(context, connection=connection)
        raise RuntimeError("outer rollback")
    assert observed(context) == before
    with transaction(context) as connection:
        with pytest.raises(WorkingStateError, match="revision_conflict"):
            append(context, proposal(revision=99), connection=connection)
        assert connection.execute("SELECT 1").fetchone() == (1,)
        append(context, connection=connection)
    assert len(observed(context)["task_working_state_admissions"]) == 1


@pytest.mark.parametrize("same_key", [False, True])
def test_two_connections_one_original_revision(context, same_key):
    barrier = Barrier(2, timeout=5)

    def contender(index):
        barrier.wait()
        try:
            return append(
                context,
                proposal() if same_key else proposal(claim("c" + str(index))),
                key="same" if same_key else str(index),
            )
        except WorkingStateError as error:
            return error.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(contender, i) for i in range(2)]
        outcomes = [future.result(timeout=12) for future in futures]
    state = observed(context)
    assert (
        len(state["task_working_state_admissions"])
        == len(state["task_context_refresh_intents"])
        == 1
    )
    if same_key:
        assert outcomes[0] == outcomes[1]
    else:
        assert outcomes.count("revision_conflict") == 1


@pytest.mark.parametrize("kind", ["negative_finding", "contradiction", "next_work"])
def test_mandatory_state_cannot_be_superseded(context, kind):
    append(context, proposal(claim("protected", kind=kind)))
    before = observed(context)
    with pytest.raises(WorkingStateError, match="protected_claim_unresolved"):
        append(context, proposal(revision=1, supersedes=("protected",)), key="next")
    assert observed(context) == before


def test_wrong_scope_closed_and_runtime_fail_before_replay_disclosure(context):
    append(context)
    before = observed(context)
    with (
        transaction(context, principal="unrelated") as connection,
        pytest.raises(WorkingStateError, match="authority_unavailable"),
    ):
        append(context, connection=connection)
    with (
        transaction(context, runtime=True) as connection,
        pytest.raises(WorkingStateError, match="authority_unavailable"),
    ):
        append(context, connection=connection)
    assert observed(context) == before
    steer(context, closed=True)
    closed = observed(context)
    with pytest.raises(WorkingStateError, match="authority_unavailable"):
        append(context)
    assert observed(context) == closed


def test_deadline_expires_during_actual_head_lock_wait(database):
    identity = uuid.uuid4().hex
    deadline = (datetime.now(UTC) + timedelta(seconds=3)).isoformat()
    docs = documents(
        scope={
            "tenant_id": identity,
            "application_project_id": identity,
            "run_id": identity,
            "task_id": identity,
        },
        deadline=deadline,
    )
    context = {"database": database, "docs": docs, "scope": WorkingStateScope(**docs.head["scope"])}
    with transaction(context) as connection:
        connection.execute(
            "INSERT INTO aep.tenants VALUES (%s,%s,'Synthetic deadline owner',0)",
            (identity, identity),
        )
        connection.execute(
            "INSERT INTO aep.access_projects VALUES (%s,%s,'{}')", (identity, identity)
        )
        seed(connection, docs)
    before = observed(context)
    started = Event()
    blocked_pid = []

    def blocked_append():
        with transaction(context) as connection:
            blocked_pid.append(connection.info.backend_pid)
            started.set()
            with pytest.raises(WorkingStateError, match="authority_unavailable"):
                append(context, connection=connection)

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction(context) as holder:
            holder.execute(
                "SELECT 1 FROM aep.task_context_heads WHERE tenant_id=%s FOR UPDATE", (identity,)
            )
            future = pool.submit(blocked_append)
            assert started.wait(2)
            until = time.monotonic() + 5
            waiting = (False,)
            while time.monotonic() < until:
                waiting = holder.execute(
                    "SELECT %s=ANY(pg_blocking_pids(%s))", (holder.info.backend_pid, blocked_pid[0])
                ).fetchone()
                if waiting[0]:
                    break
                time.sleep(0.02)
            assert waiting == (True,)
            remaining = datetime.fromisoformat(deadline) - datetime.now(UTC)
            time.sleep(max(0, remaining.total_seconds()) + 0.05)
        # Release the real lock before joining the blocked connection.
        future.result(timeout=8)
    assert observed(context) == before


def test_immutable_rows_and_exact_actual_byte_accounting(context):
    append(context)
    state = observed(context)
    head = state["task_context_heads"][0][0]

    def raw(value):
        return bytes.fromhex(value[2:])

    expected = (
        len(raw(head["original_launch_bytes"]))
        + len(raw(head["original_bounds_bytes"]))
        + 2 * len(raw(head["original_metadata_bytes"]))
    )
    for table in TABLES[1:]:
        for (row,) in state[table]:
            metadata = json.loads(raw(row["metadata_bytes"]))
            original = {
                k: v
                for k, v in row.items()
                if k not in ("counted_bytes",) and not (isinstance(v, str) and v.startswith("\\x"))
            }
            assert metadata == original
            amount = sum(
                len(raw(v)) for v in row.values() if isinstance(v, str) and v.startswith("\\x")
            ) + len(raw(row["metadata_bytes"]))
            assert row["counted_bytes"] == amount
            expected += amount
        with pytest.raises(errors.CheckViolation), transaction(context) as connection:
            connection.execute(
                "DELETE FROM aep." + table + " WHERE tenant_id=%s",
                (context["scope"].tenant_id,),
            )
        assert observed(context) == state
    assert head["payload"]["retained_metadata_bytes"] == expected


@pytest.mark.parametrize(
    "mutation",
    [
        "version",
        "snapshot",
        "snapshot-hash",
        "extra",
        "missing-row",
        "extra-row",
        "order",
        "relation",
        "metadata-hash",
        "scope",
        "identity",
        "claimed-charge",
    ],
)
def test_sql_preparation_projection_forgery_is_atomic(context, monkeypatch, mutation):
    from tests.fixtures.task_context import b64, sha, un64

    import ai_support.task_context.store as owner

    original = owner.prepare_admission
    before = observed(context)

    def forged(**arguments):
        receipt, envelope, rows = original(**arguments)
        value = json.loads(envelope)
        if mutation == "version":
            value["schema_version"] = True
        elif mutation == "snapshot":
            head = json.loads(un64(value["p1_snapshot_bytes"]))
            head["authorization_epoch"] += 1
            raw = canonical_json(head)
            value["p1_snapshot_bytes"] = b64(raw)
            value["p1_snapshot_sha256"] = sha(raw)
        elif mutation == "snapshot-hash":
            value["p1_snapshot_sha256"] = "a" * 64
        elif mutation == "extra":
            value["trusted"] = True
        elif mutation == "missing-row":
            value["row_metadata"].pop()
        elif mutation == "extra-row":
            value["row_metadata"].append(dict(value["row_metadata"][0]))
        elif mutation == "order":
            value["row_metadata"] = list(reversed(value["row_metadata"]))
        elif mutation == "relation":
            value["row_metadata"][0]["relation"] = "tenants"
        elif mutation == "metadata-hash":
            value["row_metadata"][0]["metadata_sha256"] = "a" * 64
        else:
            entry = value["row_metadata"][0]
            metadata = json.loads(un64(entry["metadata_bytes"]))
            if mutation == "scope":
                metadata["tenant_id"] = "foreign"
            elif mutation == "identity":
                metadata["receipt_id"] = "forged"
            else:
                metadata["counted_bytes"] = 0
            raw = canonical_json(metadata)
            entry["metadata_bytes"] = b64(raw)
            entry["metadata_sha256"] = sha(raw)
        return receipt, canonical_json(value), rows

    monkeypatch.setattr(owner, "prepare_admission", forged)
    with pytest.raises(WorkingStateError):
        append(context)
    assert observed(context) == before


def test_sql_preparation_encoded_ceiling_is_checked_before_decoding(context, monkeypatch):
    import ai_support.task_context.store as owner

    original = owner.prepare_admission
    before = observed(context)

    def oversized(**arguments):
        receipt, _, rows = original(**arguments)
        return receipt, b" " * (16 * 1024 * 1024 + 1), rows

    monkeypatch.setattr(owner, "prepare_admission", oversized)
    with pytest.raises(WorkingStateError, match="bounded_profile_exceeded"):
        append(context)
    assert observed(context) == before


def test_late_index_insertion_and_direct_scope_corruption_are_rejected(context):
    before = observed(context)
    with pytest.raises(errors.CheckViolation), transaction(context) as connection:
        connection.execute(
            "INSERT INTO aep.task_context_input_members SELECT * FROM aep.task_context_input_members WHERE tenant_id=%s LIMIT 1",
            (context["scope"].tenant_id,),
        )
    assert observed(context) == before
    with pytest.raises(errors.CheckViolation), transaction(context) as connection:
        connection.execute(
            "UPDATE aep.task_context_heads SET payload=jsonb_set(payload,'{scope,principal_id}','\"foreign\"'::jsonb) WHERE tenant_id=%s",
            (context["scope"].tenant_id,),
        )
    assert observed(context) == before


@pytest.mark.parametrize("first", ["append", "owner"])
@pytest.mark.parametrize("change", ["closed", "input", "steering"])
def test_both_lock_orders_against_fixture_owner_change(context, monkeypatch, first, change):
    import ai_support.task_context.store as owner

    locked = Event()
    release = Event()
    started = {name: Event() for name in ("append", "owner")}
    pids = {}
    original = owner.prepare_admission
    updates = (
        {"closed": True}
        if change == "closed"
        else {"input_manifest_id": "next-input", "input_sealed_revision": 1}
        if change == "input"
        else {"authorization_epoch": 1}
    )

    def pause(**arguments):
        locked.set()
        assert release.wait(10)
        return original(**arguments)

    def trial():
        try:
            with transaction(context) as connection:
                pids["append"] = connection.info.backend_pid
                started["append"].set()
                return append(context, connection=connection)
        except WorkingStateError as error:
            return error.code

    def owner_change():
        with transaction(context) as connection:
            pids["owner"] = connection.info.backend_pid
            started["owner"].set()
            row = connection.execute(
                "SELECT payload FROM aep.task_context_heads WHERE tenant_id=%s FOR UPDATE",
                (context["scope"].tenant_id,),
            ).fetchone()[0]
            row.update(updates)
            row["context_revision"] += 1
            connection.execute(
                "UPDATE aep.task_context_heads SET payload=%s WHERE tenant_id=%s",
                (Jsonb(row), context["scope"].tenant_id),
            )
            if first == "owner":
                locked.set()
                assert release.wait(10)

    contender = "owner" if first == "append" else "append"
    if first == "append":
        monkeypatch.setattr(owner, "prepare_admission", pause)
    operations = {"append": trial, "owner": owner_change}
    with ThreadPoolExecutor(max_workers=2) as pool:
        first_job = pool.submit(operations[first])
        try:
            assert locked.wait(5)
            second_job = pool.submit(operations[contender])
            assert started[first].wait(2) and started[contender].wait(2)
            assert pids[first] != pids[contender]
            # A third, read-only observer confirms the actual contender is
            # waiting on this exact holder before either winning order releases.
            with transaction(context) as observer:
                until = time.monotonic() + 3
                waiting = (False,)
                while time.monotonic() < until:
                    waiting = observer.execute(
                        "SELECT %s=ANY(pg_blocking_pids(%s))",
                        (pids[first], pids[contender]),
                    ).fetchone()
                    if waiting == (True,):
                        break
                    time.sleep(0.02)
                assert waiting == (True,)
        finally:
            # Always unblock the holder, including observer/assertion failures;
            # both connection contexts and the executor join before test return.
            release.set()
        results = {first: first_job.result(timeout=12), contender: second_job.result(timeout=12)}
        if first == "append":
            assert results["append"].revision == 1
        else:
            assert results["append"] == (
                "authority_unavailable" if change == "closed" else "revision_conflict"
            )
    state = observed(context)
    assert len(state["task_working_state_admissions"]) == (1 if first == "append" else 0)
    assert state["task_context_heads"][0][0]["payload"]["progress_sequence"] == 0


def _fixture_insert(connection, table, row):
    # Fixed test-owned table selection, explicit setup; never a product entry point.
    names = list(row)
    values = [Jsonb(row[name]) if type(row[name]) in (dict, list) else row[name] for name in names]
    connection.execute(
        sql.SQL("INSERT INTO aep.{} ({}) VALUES ({})").format(
            sql.Identifier(table),
            sql.SQL(",").join(map(sql.Identifier, names)),
            sql.SQL(",").join(sql.Placeholder() for _ in names),
        ),
        values,
    )


def test_orphan_index_foreign_key_is_checked_at_completion(context):
    from tests.fixtures.task_context import indexed_members, stored_row

    key = {
        name: context["docs"].head["scope"][name]
        for name in ("tenant_id", "application_project_id", "run_id", "task_id", "principal_id")
    }
    metadata, raw = next(iter(indexed_members(context["docs"].receipt).values()))
    orphan = stored_row(
        "task_context_input_members",
        key | {"receipt_id": "no-original", **metadata, "member_bytes": raw},
    )
    before = observed(context)
    with pytest.raises(errors.ForeignKeyViolation), transaction(context) as connection:
        _fixture_insert(connection, "task_context_input_members", orphan)
        # The deliberate FK is deferred; the insert itself has not manufactured
        # an original or sealed custody, and transaction completion must fail.
        assert connection.execute("SELECT 1").fetchone() == (1,)
    assert observed(context) == before


def test_partial_sealed_original_cannot_commit_without_its_index(context):
    from copy import deepcopy

    from tests.fixtures.task_context import sha, stored_row, un64

    row = deepcopy(context["docs"].receipt)
    row["receipt_id"] = "second-original"
    raw = canonical_json(row)
    key = {
        name: row["scope"][name]
        for name in ("tenant_id", "application_project_id", "run_id", "task_id", "principal_id")
    }
    payload = {
        name: value
        for name, value in row.items()
        if name not in ("binding_bytes", "input_manifest_bytes")
    } | {"original_receipt_sha256": sha(raw)}
    receipt = stored_row(
        "task_context_input_receipts",
        key
        | {
            "receipt_id": row["receipt_id"],
            "payload": payload,
            "original_receipt_bytes": raw,
            "binding_bytes": un64(row["binding_bytes"]),
            "input_manifest_bytes": un64(row["input_manifest_bytes"]),
        },
    )
    before = observed(context)
    with pytest.raises(errors.CheckViolation), transaction(context) as connection:
        _fixture_insert(connection, "task_context_input_receipts", receipt)
    assert observed(context) == before


def test_steering_preserves_first_raw_proposal_and_no_charge_on_replay(context):
    first_raw = json.dumps(proposal(claim()), indent=3).encode()
    with transaction(context) as connection:
        result = append_working_state(
            connection,
            scope=context["scope"],
            input_receipt_id="input-a",
            idempotency_key="first-raw",
            proposal_bytes=first_raw,
        )
    steer(context, authorization_epoch=1)
    before = observed(context)
    with transaction(context) as connection:
        replay = append_working_state(
            connection,
            scope=context["scope"],
            input_receipt_id="input-a",
            idempotency_key="first-raw",
            proposal_bytes=canonical_json(proposal(claim())),
        )
    assert replay == result and observed(context) == before
    original = before["task_working_state_admissions"][0][0]["original_proposal_bytes"]
    assert bytes.fromhex(original[2:]) == first_raw


def test_direct_claim_row_cannot_replace_exact_canonical_slice_with_equivalent_json(context):
    from tests.fixtures.task_context import sha, stored_row

    append(context)
    before = observed(context)
    with (
        pytest.raises(errors.CheckViolation, match="input_binding_mismatch"),
        transaction(context) as connection,
    ):
        cursor = connection.execute(
            "SELECT * FROM aep.task_working_claim_versions WHERE tenant_id=%s LIMIT 1",
            (context["scope"].tenant_id,),
        )
        row = dict(
            zip((column.name for column in cursor.description), cursor.fetchone(), strict=True)
        )
        row["claim_bytes"] = json.dumps(json.loads(bytes(row["claim_bytes"])), indent=2).encode()
        row["payload"]["claim_sha256"] = sha(row["claim_bytes"])
        del row["metadata_bytes"]
        del row["counted_bytes"]
        forged = stored_row("task_working_claim_versions", row)
        _fixture_insert(connection, "task_working_claim_versions", forged)
    assert observed(context) == before
