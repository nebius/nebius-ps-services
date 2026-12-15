"""Unnumbered PostgreSQL storage mechanics, never genuine enrollment authority.

Original authentication is an explicit fixture seam. SQL roles, lease identity,
locks, physical capture, catalogs, history, CAS and savepoints remain real.
Some tail/capacity controls additionally name synthetic original-source seams.
"""

from contextlib import contextmanager
from dataclasses import replace
from types import SimpleNamespace

import psycopg
import pytest
from psycopg import sql
from tests.fixtures.configuration_accounting import history, seed
from tests.fixtures.domain_enrollment import authority, command
from tests.integration.backend.test_c10_source_footprint import mechanics_owner
from tests.integration.backend.test_domain_enrollment_forward import (
    OwnedDatabase,
    prepare_predecessor,
)
from tests.integration.backend.test_ordinary_source_forward import exact_m69, m69_database
from tests.unit.test_c10_tail_records import binding, identity
from tests.unit.test_c10_tail_transitions import History

from ai_support.deployment_control import c10_source_delta as delta
from ai_support.deployment_control import c10_source_guard as guard
from ai_support.deployment_control.c10_source_footprint import _capture_current
from ai_support.deployment_control.configuration_inputs import PUBLICATION_PROFILE
from ai_support.domain_budgets import c10_tail_storage as storage
from ai_support.domain_budgets import ordinary_source_migration as migration
from ai_support.domain_budgets import ordinary_source_schema as schema
from ai_support.domain_budgets.c10_tail_records import C10Head, C10Tail
from ai_support.domain_budgets.c10_tail_transitions import plan_enroll
from ai_support.domain_budgets.enrollment_records import MAX_BYTES, MAX_ROWS, encode

pytestmark = pytest.mark.local_network


@pytest.fixture(scope="module")
def database():
    with prepared_database() as result:
        yield result


@contextmanager
def prepared_database():
    with m69_database() as database:
        with database.connect() as connection:
            migration.apply_ordinary_source_forward(connection, database.bindings["application"])
        yield database


@contextmanager
def current(database, monkeypatch, *, commit=False):
    with psycopg.connect(database.migration_urls["application_db"]) as connection:
        try:
            connection.execute("SELECT 1")
            owner = mechanics_owner(monkeypatch, database, connection)
            lease = guard._enter_current(owner)
            purpose = SimpleNamespace(_owner=owner, record=authority(), recheck=owner._local)
            monkeypatch.setattr(storage, "_load", lambda _: purpose)
            yield connection, owner, lease
        finally:
            if not commit and not connection.closed:
                connection.rollback()


def persist(owner, lease, plan):
    """Test caller uses the real mandatory participant, including both savepoints."""
    before = getattr(owner, "_synthetic_grants", None)
    try:
        with delta._source_change_current(owner, lease) as change:
            if before is not None:
                projected = dict(before)
                for raw in plan.appended_tails:
                    tail = C10Tail(raw).record
                    if tail["kind"] == "c10":
                        request = tail["body"]["request"]
                        projected[storage.grant_key(request["identity"])] = (
                            request["identity"],
                            request["after"],
                            request["qualification_binding"],
                        )
                owner._synthetic_grants = projected
            return storage._persist_current(owner, lease, plan, change)
    except BaseException:
        if before is not None:
            owner._synthetic_grants = before
        raise


def empty_plan(owner, lease):
    captured = _capture_current(owner, lease)
    return plan_enroll(
        authority=authority(),
        command=command(authority()),
        bindings=(),
        source_footprint=dict(
            sha256=captured.source_sha256,
            rows=sum(n for _, n in captured.row_counts),
            bytes=captured.source_bytes,
        ),
    )


def synthetic_history(monkeypatch, owner, lease, *, capacity=False):
    captured = _capture_current(owner, lease)
    source = dict(
        sha256=captured.source_sha256,
        rows=sum(n for _, n in captured.row_counts),
        bytes=captured.source_bytes,
    )
    ident = identity()
    ident["profile"] = PUBLICATION_PROFILE
    h = History([binding(ident)], source)
    if capacity:
        rows = storage._capacity(h.plan.head)
        source = dict(
            sha256=captured.source_sha256,
            rows=MAX_ROWS - rows[2] - rows[4],
            bytes=MAX_BYTES - rows[3] - rows[5],
        )
        h = History([binding(ident)], source)
        synthetic = replace(
            captured,
            row_counts=(("explicit-capacity-fixture", source["rows"]),),
            source_bytes=source["bytes"],
        )
        monkeypatch.setattr(storage, "_capture_current", lambda *_: synthetic)
        monkeypatch.setattr(delta, "_capture_current", lambda *_: synthetic)
    h._fixture_ident = ident
    owner._synthetic_grants = {
        key: (
            C10Tail(raw).record["body"]["request"]["identity"],
            C10Tail(raw).record["body"]["request"]["after"],
            None,
        )
        for key, raw in h.latest.items()
    }
    monkeypatch.setattr(storage, "_grants", lambda actual, *_: actual._synthetic_grants)
    return h


def transition(h, action):
    from ai_support.domain_budgets.c10_tail_transitions import plan_c10_transition

    request = h.request(action, h._fixture_ident)
    request["source_after_sha256"] = h.head["source_sha256"]
    if h._fixture_ident["profile"] == PUBLICATION_PROFILE:
        request["growth"].update(qualification_rows=0, qualification_bytes=0)
    plan = plan_c10_transition(
        authority=h.authority,
        head=h.plan.head,
        tail_anchor=h.tails[-1],
        request=request,
        previous_grant_tail=h.latest[storage.grant_key(h._fixture_ident)],
        operations=h.operations,
        tails=h.tails,
    )
    h.plan = plan
    h.tails.extend(plan.appended_tails)
    h.latest[storage.grant_key(h._fixture_ident)] = h.tails[-1]
    h.validate()
    return plan


def test_actual_catalog_enroll_readback_and_lost_reply_within_transaction(database, monkeypatch):
    before = database.observe("SELECT version FROM aep.application_migrations ORDER BY version")
    with current(database, monkeypatch) as (connection, owner, lease):
        initial = empty_plan(owner, lease)
        assert storage._read_current(owner, lease) == storage._StoredC10(None, (), ())
        assert persist(owner, lease, initial) == initial.receipt
        original = storage._read_current(owner, lease)
        assert original == storage._StoredC10(
            initial.head, (initial.operation_or_none,), initial.appended_tails
        )
        assert persist(owner, lease, initial) == initial.receipt
        assert storage._read_current(owner, lease) == original
        assert connection.execute(
            "SELECT count(*) FROM aep.domain_enrollment_operations"
        ).fetchone() == (1,)
        schema.verify_ordinary_source_forward(connection, database.bindings["application"])
    assert (
        database.observe("SELECT version FROM aep.application_migrations ORDER BY version")
        == before
    )
    assert database.observe("SELECT count(*) FROM aep.domain_enrollment_head") == [(0,)]


def test_full_capacity_close_and_postclose_revocation_with_explicit_source_fixture(monkeypatch):
    with prepared_database() as database:
        with current(database, monkeypatch, commit=True) as (_, owner, lease):
            h = synthetic_history(monkeypatch, owner, lease, capacity=True)
            persist(owner, lease, h.plan)
            assert sum(storage._capacity(h.plan.head)[::2]) == MAX_ROWS
            assert sum(storage._capacity(h.plan.head)[1::2]) == MAX_BYTES
        closed = None
        for action in ("hold", "claim", "unknown", "close", "revoke"):
            with current(database, monkeypatch, commit=True) as (_, owner, lease):
                owner._synthetic_grants = {
                    key: (
                        C10Tail(raw).record["body"]["request"]["identity"],
                        C10Tail(raw).record["body"]["request"]["after"],
                        None,
                    )
                    for key, raw in h.latest.items()
                }
                if action == "close":
                    closed = h.close()
                    persist(owner, lease, closed)
                else:
                    persist(owner, lease, transition(h, action))
        with current(database, monkeypatch) as (connection, owner, lease):
            owner._synthetic_grants = {
                key: (
                    C10Tail(raw).record["body"]["request"]["identity"],
                    C10Tail(raw).record["body"]["request"]["after"],
                    None,
                )
                for key, raw in h.latest.items()
            }
            assert persist(owner, lease, closed) == closed.receipt
            result = storage._read_current(owner, lease)
            assert len(result.operations) == 2 and len(result.tails) == 7
            assert C10Head(result.head).record["state"] == "closed"
            assert connection.execute(
                "SELECT count(*) FROM aep.domain_enrollment_operations"
            ).fetchone() == (2,)


@pytest.mark.parametrize("fault", ("head", "operation", "tail"))
def test_foreign_insert_triggers_refuse_before_effects(database, monkeypatch, fault):
    with current(database, monkeypatch) as (connection, owner, lease):
        plan = empty_plan(owner, lease)
        table = {
            "head": "domain_enrollment_head",
            "operation": "domain_enrollment_operations",
            "tail": "domain_enrollment_tail",
        }[fault]
        connection.execute(
            "CREATE FUNCTION pg_temp.refuse_tail() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'declared write failure'; END $$"
        )
        connection.execute(
            f"CREATE TRIGGER z_fixture_refusal BEFORE INSERT ON aep.{table} FOR EACH ROW EXECUTE FUNCTION pg_temp.refuse_tail()"
        )
        with pytest.raises(ValueError):
            persist(owner, lease, plan)
        assert connection.execute("SELECT count(*) FROM aep.domain_enrollment_head").fetchone() == (
            0,
        )


@pytest.mark.parametrize("fault", ("head", "operation", "tail", "readback", "cancel"))
def test_partial_writes_roll_back_when_caller_catches(database, monkeypatch, fault):
    with current(database, monkeypatch) as (connection, owner, lease):
        plan = empty_plan(owner, lease)
        real_read = storage._read
        if fault in ("head", "operation", "tail", "cancel"):
            table = {
                "head": "domain_enrollment_head",
                "operation": "domain_enrollment_operations",
                "tail": "domain_enrollment_tail",
                "cancel": "domain_enrollment_tail",
            }[fault]
            execute = psycopg.Connection.execute
            reached = []

            def fail_after_write(conn, query, *args, **kwargs):
                result = execute(conn, query, *args, **kwargs)
                if (
                    conn is connection
                    and type(query) is str
                    and query.startswith("INSERT INTO aep." + table + " ")
                ):
                    reached.append(True)
                    if fault == "cancel":
                        owner._cancel.set()
                    else:
                        raise RuntimeError("declared write failure")
                return result

            with monkeypatch.context() as injected:
                injected.setattr(psycopg.Connection, "execute", fail_after_write)
                with pytest.raises(RuntimeError):
                    persist(owner, lease, plan)
            assert reached == [True]
            owner._cancel.clear()
        else:
            calls = []

            def fail_read(*args):
                result = real_read(*args)
                calls.append(result)
                if len(calls) == 3:
                    raise RuntimeError("declared readback failure")
                return result

            with monkeypatch.context() as injected:
                injected.setattr(storage, "_read", fail_read)
                with pytest.raises(RuntimeError, match="declared readback"):
                    persist(owner, lease, plan)
            owner._cancel.clear()
        assert real_read(owner, lease, storage._load(owner)).head is None
        assert connection.execute("SELECT count(*) FROM aep.domain_enrollment_tail").fetchone() == (
            0,
        )
        persist(owner, lease, plan)


def test_rollback_then_commit_and_lost_reply_across_fresh_real_transactions(monkeypatch):
    with prepared_database() as isolated:
        with current(isolated, monkeypatch, commit=True) as (_, owner, lease):
            plan = empty_plan(owner, lease)
            read = storage._read
            calls = []

            def failed(*args):
                result = read(*args)
                calls.append(result)
                if len(calls) == 3:
                    raise RuntimeError("declared final failure")
                return result

            with monkeypatch.context() as injected:
                injected.setattr(storage, "_read", failed)
                with pytest.raises(RuntimeError, match="declared final"):
                    persist(owner, lease, plan)
        assert isolated.observe("SELECT count(*) FROM aep.domain_enrollment_head") == [(0,)]
        with current(isolated, monkeypatch, commit=True) as (_, owner, lease):
            assert persist(owner, lease, plan) == plan.receipt
        assert isolated.observe("SELECT record FROM aep.domain_enrollment_head") == [(plan.head,)]
        with current(isolated, monkeypatch) as (_, owner, lease):
            assert persist(owner, lease, plan) == plan.receipt
        assert isolated.observe("SELECT count(*) FROM aep.domain_enrollment_tail") == [(1,)]


def actual_binding(identity, snapshot, qualification):
    from ai_support.domain_budgets.c10_tail_records import completion_reserve, qualification_reserve
    from ai_support.domain_budgets.enrollment_records import remaining_c10_tails

    rows, size = completion_reserve(identity, snapshot)
    qrows, qbytes, operation = qualification_reserve(identity, snapshot, qualification)
    reserve = dict(
        tail_rows=remaining_c10_tails(snapshot["state"], snapshot["revoked_at"] is not None),
        completion_rows=rows,
        completion_bytes=size,
        source_growth_rows=8,
        source_growth_bytes=4096,
        qualification_rows=qrows,
        qualification_bytes=qbytes,
        operation_growth_bytes=operation,
    )
    return dict(
        identity=identity, snapshot=snapshot, qualification_binding=qualification, reserve=reserve
    )


def retained_history(states):
    """Explicit current timestamp fixture on retained historical claim originals."""
    from ai_support.contracts import canonical_json, strict_json

    rows = history(states)
    for row in rows:
        if row["state"] in ("claimed", "unknown", "completed"):
            row["operation_send_claimed_at"] = strict_json(row["claim"])["claimed_at"]
            record = strict_json(row["operation_record"])
            record["state"] = "running"
            row["operation_record"] = canonical_json(record)
            row["operation_state"] = "running"
    return rows


def test_actual_retained_c10_originals_and_complete_binding_set(monkeypatch):
    # Historical setup at M66 is explicit. No new grant or source writer is issued.
    states = ("issued", "held", "claimed", "unknown")
    with OwnedDatabase(migrate_schemas=False) as populated:
        prepare_predecessor(populated, "application_db")
        with populated.connect() as connection:
            seed(connection, retained_history(states))
        with populated.connect() as connection:
            exact_m69(
                connection,
                sql.Identifier("aep", "application_migrations"),
                populated.bindings["application"],
            )
            migration.apply_ordinary_source_forward(connection, populated.bindings["application"])
        with current(populated, monkeypatch) as (_, owner, lease):
            originals = storage._grants(owner, lease, storage._load(owner))
            assert sorted(snapshot["state"] for _, snapshot, _ in originals.values()) == sorted(
                states
            )
            captured = _capture_current(owner, lease)
            plans = dict(
                authority=authority(),
                command=command(authority()),
                source_footprint=dict(
                    sha256=captured.source_sha256,
                    rows=sum(n for _, n in captured.row_counts),
                    bytes=captured.source_bytes,
                ),
            )
            incomplete = plan_enroll(**plans, bindings=())
            with pytest.raises(ValueError, match="c10_tail_originals"):
                persist(owner, lease, incomplete)
            actual = plan_enroll(
                **plans, bindings=[actual_binding(i, s, q) for i, s, q in originals.values()]
            )
            assert persist(owner, lease, actual) == actual.receipt
            assert len(storage._read_current(owner, lease).tails) == 5


@pytest.mark.parametrize(
    "fault", ("stale", "nonlatest", "duplicate", "foreign", "receipt", "growth")
)
def test_stored_cas_membership_and_capacity_refusals_preserve_head(database, monkeypatch, fault):
    with current(database, monkeypatch) as (_, owner, lease):
        h = synthetic_history(monkeypatch, owner, lease)
        persist(owner, lease, h.plan)
        old = storage._read_current(owner, lease)
        if fault == "growth":
            request = h.request("hold", h._fixture_ident)
            request["source_after_sha256"] = h.head["source_sha256"]
            request["growth"]["additional_bytes"] = 1
            plan = h.transition("hold", request=request)
        else:
            plan = transition(h, "hold")
        if fault == "stale":
            plan = replace(plan, expected_head_sha256="0" * 64)
        elif fault == "receipt":
            plan = replace(plan, receipt=h.operations[0])
        else:
            raw = C10Tail(plan.appended_tails[0]).record
            if fault == "nonlatest":
                raw["body"]["previous_grant_tail_sha256"] = "0" * 64
            elif fault == "duplicate":
                raw["body"]["request"]["transition"] = "bind"
            elif fault == "foreign":
                raw["body"]["request"]["identity"] = identity("foreign")
            if fault != "growth":
                plan = replace(plan, appended_tails=(encode(raw),))
        with pytest.raises(ValueError, match="growth_originals" if fault == "growth" else None):
            persist(owner, lease, plan)
        assert storage._read_current(owner, lease) == old


@pytest.mark.parametrize(
    "fault", ("head_float", "head_whitespace", "tail_whitespace", "missing_tail")
)
def test_read_refuses_corrupt_retained_bytes_after_declared_fixture_setup(
    database, monkeypatch, fault
):
    with current(database, monkeypatch) as (connection, owner, lease):
        plan = empty_plan(owner, lease)
        persist(owner, lease, plan)
        table = "domain_enrollment_head" if fault.startswith("head") else "domain_enrollment_tail"
        # Corrupt-state setup only; restore exact catalog before the reader trial.
        connection.execute(f"ALTER TABLE aep.{table} DISABLE TRIGGER immutable")
        if fault == "missing_tail":
            connection.execute("DELETE FROM aep.domain_enrollment_tail")
        elif fault == "head_float":
            raw = plan.head.replace(b'"revision":1,', b'"revision":1.0,')
            assert raw != plan.head
            connection.execute("UPDATE aep.domain_enrollment_head SET record=%s", (raw,))
        else:
            connection.execute(f"UPDATE aep.{table} SET record=record||%s", (b" ",))
        connection.execute(f"ALTER TABLE aep.{table} ENABLE TRIGGER immutable")
        schema.verify_ordinary_source_forward(connection, database.bindings["application"])
        with pytest.raises(ValueError):
            storage._read_current(owner, lease)


@pytest.mark.parametrize("fault", ("duplicate_transition", "duplicate_revision", "foreign_latest"))
def test_actual_sql_tail_guard_rejects_nonlatest_and_duplicate_originals(
    database, monkeypatch, fault
):
    with current(database, monkeypatch) as (connection, owner, lease):
        h = synthetic_history(monkeypatch, owner, lease)
        persist(owner, lease, h.plan)
        persist(owner, lease, transition(h, "hold"))
        old = storage._read_current(owner, lease)
        tail = C10Tail(h.tails[-1]).record
        tail["sequence"] += 1
        tail["predecessor_sha256"] = h.head["tail_sha256"]
        request = tail["body"]["request"]
        if fault != "duplicate_transition":
            request["transition"] = "claim"
        if fault == "foreign_latest":
            request["after"]["reservation_revision"] += 1
            request["identity"]["operation_id"] = "foreign"
        with (
            pytest.raises(psycopg.Error, match="c10_tail_(duplicate|latest)"),
            connection.transaction(),
        ):
            connection.execute(
                "INSERT INTO aep.domain_enrollment_tail (sequence,record) VALUES (%s,%s)",
                (tail["sequence"], encode(tail)),
            )
        assert storage._read_current(owner, lease) == old


@pytest.mark.parametrize(
    "statement",
    (
        "ALTER TABLE aep.domain_enrollment_tail NO FORCE ROW LEVEL SECURITY",
        "ALTER TABLE aep.domain_enrollment_head DROP CONSTRAINT domain_enrollment_head_bytes",
        "ALTER TABLE aep.domain_enrollment_operations DISABLE TRIGGER ordinary_source_insert",
        "ALTER FUNCTION aep.ordinary_source_head_guard() SECURITY DEFINER",
        "ALTER FUNCTION aep.ordinary_source_record_guard() SET search_path=public",
        "CREATE OR REPLACE FUNCTION aep.ordinary_source_record_guard() RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS $$ BEGIN RETURN NEW; END $$",
    ),
)
def test_fixed_catalog_rejects_tampering_without_repair(database, monkeypatch, statement):
    with current(database, monkeypatch) as (connection, _, __):
        connection.execute(statement)
        with pytest.raises(ValueError):
            schema.verify_ordinary_source_forward(connection, database.bindings["application"])


def test_runtime_privileges_and_ordinary_source_refusal_remain_closed(database, monkeypatch):
    with current(database, monkeypatch) as (connection, owner, lease):
        runtime = database.bindings["application"]["runtime_role"]
        for relation in (
            "domain_enrollment_head",
            "domain_enrollment_operations",
            "domain_enrollment_tail",
        ):
            assert connection.execute(
                "SELECT has_table_privilege(%s,%s,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,MAINTAIN')",
                (runtime, "aep." + relation),
            ).fetchone() == (False,)
        for name in ("ordinary_source_head_guard", "ordinary_source_record_guard"):
            assert connection.execute(
                "SELECT has_function_privilege(%s,%s,'EXECUTE')", (runtime, "aep." + name + "()")
            ).fetchone() == (False,)
        with (
            pytest.raises(psycopg.Error),
            connection.transaction(),
        ):
            connection.execute(
                "UPDATE aep.project_model_operations SET operation_id=operation_id WHERE false"
            )
        guard._assert_current(owner, lease)


@pytest.fixture(scope="module")
def populated():
    with populated_database() as result:
        yield result


@contextmanager
def populated_database():
    """Declared old source rows precede M69; all trial writes use real v3 guards."""
    with OwnedDatabase(migrate_schemas=False) as result:
        prepare_predecessor(result, "application_db")
        originals = history(("issued",))
        with result.connect() as connection:
            seed(connection, originals)
        with result.connect() as connection:
            exact_m69(
                connection,
                sql.Identifier("aep", "application_migrations"),
                result.bindings["application"],
            )
            migration.apply_ordinary_source_forward(connection, result.bindings["application"])
        yield result, originals[0]


def enroll_originals(owner, lease):
    captured = _capture_current(owner, lease)
    actual = storage._grants(owner, lease, storage._load(owner))
    plan = plan_enroll(
        authority=authority(),
        command=command(authority()),
        bindings=[actual_binding(i, s, q) for i, s, q in actual.values()],
        source_footprint=dict(
            sha256=captured.source_sha256,
            rows=sum(n for _, n in captured.row_counts),
            bytes=captured.source_bytes,
        ),
    )
    persist(owner, lease, plan)
    return plan


def insert_declared_source(connection, original, number="one"):
    from datetime import UTC, datetime

    from tests.fixtures.configuration_accounting import _insert

    from ai_support.contracts import canonical_json, strict_json
    from ai_support.domain_budgets.enrollment_records import digest

    record = strict_json(original["operation_record"])
    record["operation_id"] = "source-" + number
    tenant, project, configuration = (
        record[k] for k in ("tenant_id", "application_project_id", "configuration_id")
    )
    command_ = dict(
        expected_revision=record["revision"], candidate_digest=record["candidate_digest"]
    )
    scope = dict(
        tenant_id=tenant,
        principal_id=original["operation_principal_id"],
        operation="probe_project_model_configuration",
        target=f"/v1/tenants/{tenant}/projects/{project}/model-configurations/{configuration}/probe",
        retry_key="retry-" + number,
    )
    operation = {
        name: original["operation_" + name]
        for name in (
            "tenant_id",
            "application_project_id",
            "configuration_id",
            "revision",
            "candidate_digest",
            "principal_id",
            "session_hash",
            "environment_id",
            "kind",
            "state",
        )
    }
    _insert(
        connection,
        "project_model_operations",
        operation
        | dict(
            operation_id=record["operation_id"],
            context_bytes=original["operation_context"],
            record=record,
            send_claimed_at=None,
        ),
    )
    _insert(
        connection,
        "idempotency_requests",
        scope
        | dict(
            request_digest=digest(
                canonical_json(
                    dict(operation=scope["operation"], target=scope["target"], body=command_)
                )
            ),
            status=202,
            response=record,
            location=f"/v1/tenants/{tenant}/projects/{project}/model-configurations/operations/{record['operation_id']}",
            expires_at=datetime(2020, 1, 1, tzinfo=UTC),
        ),
    )
    return dict(
        deployment_id="deployment",
        environment_id=original["environment"],
        tenant_id=tenant,
        application_project_id=project,
        configuration_id=configuration,
        configuration_revision=record["revision"],
        operation_id=record["operation_id"],
        operation_kind="probe",
        candidate_digest=record["candidate_digest"],
        context_sha256=digest(original["operation_context"]),
        command=command_,
        idempotency_scope=scope,
        idempotency_scope_sha256=digest(canonical_json(scope)),
    )


def source_plan(owner, lease, change, identity, *, previous=None, plan=None, refused=False):
    from ai_support.domain_budgets.source_tail_transitions import plan_source_transition

    captured = _capture_current(owner, lease)
    changes = delta._source_witnesses(delta._physical_changes(change.before, captured))
    before = previous.record["body"]["request"]["after"] if previous else None
    request = dict(
        identity=identity,
        transition="refuse" if refused else "plan" if plan else "admit",
        before=before,
        after=dict(
            revision=before["revision"] + 1 if before else 1,
            phase="refused" if refused else "planned" if plan else "admitted",
            plan_sha256=before["plan_sha256"]
            if refused
            else plan["record_sha256"]
            if plan
            else None,
        ),
        operation_state="failed" if refused else "accepted",
        blocking_codes=["qualification_unavailable"] if refused else [],
        plan=plan,
        source_before_sha256=change.before.source_sha256,
        source_after_sha256=captured.source_sha256,
        changes=changes,
    )
    stored = change.stored
    return plan_source_transition(
        authority=authority(),
        head=stored.head,
        tail_anchor=stored.tails[-1],
        request=request,
        previous_source_tail=previous.canonical_bytes if previous else None,
        operations=stored.operations,
        tails=stored.tails,
    )


@pytest.mark.parametrize("fault", ["missing", "cancel", "after_persist", "foreign", "six"])
def test_real_source_and_metadata_rollback_is_one_owned_savepoint(populated, monkeypatch, fault):
    database, original = populated
    with current(database, monkeypatch) as (connection, owner, lease):
        initial = enroll_originals(owner, lease)
        before = _capture_current(owner, lease)
        with (
            pytest.raises((ValueError, RuntimeError)),
            delta._source_change_current(owner, lease) as change,
        ):
            ident = insert_declared_source(connection, original)
            if fault == "six":
                insert_declared_source(connection, original, "two")
                insert_declared_source(connection, original, "three")
            if fault == "cancel":
                owner._cancel.set()
            if fault == "missing":
                pass  # Leaving the actual savepoint without persistence must refuse.
            else:
                plan = source_plan(owner, lease, change, ident)
                if fault == "foreign":
                    ident["operation_id"] = "foreign"
                    plan = source_plan(owner, lease, change, ident)
                storage._persist_current(owner, lease, plan, change)
                if fault == "after_persist":
                    raise RuntimeError("declared failure after source and metadata writes")
        owner._cancel.clear()
        assert _capture_current(owner, lease) == before
        assert storage._read_current(owner, lease).head == initial.head


def test_real_source_admission_plan_refusal_and_exact_replay(monkeypatch):
    from psycopg.types.json import Jsonb

    from ai_support.contracts import canonical_json, strict_json
    from ai_support.domain_budgets.enrollment_records import digest

    with populated_database() as (database, original):
        with current(database, monkeypatch, commit=True) as (_, owner, lease):
            enroll_originals(owner, lease)
        with (
            current(database, monkeypatch, commit=True) as (connection, owner, lease),
            delta._source_change_current(owner, lease) as change,
        ):
            ident = insert_declared_source(connection, original)
            admitted = source_plan(owner, lease, change, ident)
            assert storage._persist_current(owner, lease, admitted, change) == admitted.receipt
        admitted_tail = C10Tail(admitted.appended_tails[0])
        with (
            current(database, monkeypatch, commit=True) as (connection, owner, lease),
            delta._source_change_current(owner, lease) as change,
        ):
            source = connection.execute(
                "SELECT record,template_bytes,template_sha256,context_sha256,import_sha256,generation FROM aep.configuration_verification_plans WHERE operation_id=%s",
                (original["operation_id"],),
            ).fetchone()
            value = strict_json(bytes(source[0]))
            value["operation_id"] = ident["operation_id"]
            raw = canonical_json(value)
            connection.execute(
                "INSERT INTO aep.configuration_verification_plans (deployment_id,environment_id,operation_id,record,record_sha256,template_bytes,template_sha256,context_sha256,import_sha256,generation) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (
                    ident["deployment_id"],
                    ident["environment_id"],
                    ident["operation_id"],
                    raw,
                    digest(raw),
                    *source[1:],
                ),
            )
            plan_data = dict(
                record_sha256=digest(raw),
                template_sha256=source[2],
                context_sha256=source[3],
                import_sha256=source[4],
                generation=source[5],
            )
            planned = source_plan(
                owner, lease, change, ident, previous=admitted_tail, plan=plan_data
            )
            storage._persist_current(owner, lease, planned, change)
        with (
            current(database, monkeypatch, commit=True) as (connection, owner, lease),
            delta._source_change_current(owner, lease) as change,
        ):
            record = connection.execute(
                "SELECT record FROM aep.project_model_operations WHERE operation_id=%s",
                (ident["operation_id"],),
            ).fetchone()[0]
            record.update(state="failed", blocking_codes=["qualification_unavailable"])
            connection.execute(
                "UPDATE aep.project_model_operations SET state='failed',record=%s WHERE operation_id=%s",
                (Jsonb(record), ident["operation_id"]),
            )
            refused = source_plan(
                owner,
                lease,
                change,
                ident,
                previous=C10Tail(planned.appended_tails[0]),
                refused=True,
            )
            storage._persist_current(owner, lease, refused, change)
        for prior in (admitted, planned, refused):
            with current(database, monkeypatch) as (_, owner, lease):
                before = _capture_current(owner, lease)
                assert persist(owner, lease, prior) == prior.receipt
                assert _capture_current(owner, lease) == before
                assert (
                    C10Head(storage._read_current(owner, lease).head).record[
                        "source_operation_count"
                    ]
                    == 1
                )


def test_historical_completed_without_q_cannot_be_enrolled(monkeypatch):
    with OwnedDatabase(migrate_schemas=False) as database:
        prepare_predecessor(database, "application_db")
        with database.connect() as connection:
            seed(connection, retained_history(("completed",)))
        with database.connect() as connection:
            exact_m69(
                connection,
                sql.Identifier("aep", "application_migrations"),
                database.bindings["application"],
            )
            migration.apply_ordinary_source_forward(connection, database.bindings["application"])
        with (
            current(database, monkeypatch) as (_, owner, lease),
            pytest.raises(ValueError, match="qualification_missing"),
        ):
            storage._grants(owner, lease, storage._load(owner))
