"""Disposable SQL mechanics. Synthetic originals never qualify current authority."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Event

import psycopg
import pytest
from tests.integration.backend.test_domain_enrollment_forward import OwnedDatabase, binding
from tests.unit.test_allocation_current_custody import (
    authority,
    bound,
    command,
    completed,
    denied,
    opened,
)

from ai_support.deployment_control import allocation_current_custody_records as r
from ai_support.deployment_control.allocation_current_custody_migration import (
    migrate_allocation_current_custody,
)
from ai_support.deployment_control.allocation_current_custody_schema import verify_schema
from ai_support.deployment_control.allocation_current_custody_store import (
    lock_gate,
    persist,
    read_snapshot,
    reconcile_denial,
)
from ai_support.domain_budgets.enrollment_records import EnrollmentError

pytestmark = pytest.mark.local_network


@pytest.fixture(scope="module")
def database():
    with OwnedDatabase(migrate_schemas=False) as actual:
        with actual.connect() as connection:
            connection.execute("CREATE SCHEMA aep")
            connection.execute("REVOKE ALL ON SCHEMA aep FROM PUBLIC")
            migrate_allocation_current_custody(connection, binding(actual, "application_db"))
        yield actual


def lock(connection, deployment="deployment"):
    connection.execute("SET LOCAL lock_timeout='2s'")
    connection.execute("SET LOCAL statement_timeout='5s'")
    connection.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
        ("aep.budget.allocation:" + deployment,),
    )
    lock_gate(connection, deployment)


@contextmanager
def world(database):
    with database.connect() as connection:
        try:
            lock(connection)
            yield connection, binding(database, "application_db")
        finally:
            connection.rollback()


def store(connection, selected, target):
    initial = r.reserve(target.authority)
    persist(connection, selected, None, initial)
    # Replay chronological predecessor order, not alphabetic storage order.
    current = initial
    entries = dict(target.entries)
    slots = [
        *("binding/" + d for d in r.DOMAINS),
        "reservation",
        "activation",
        *("denial/" + d for d in r.DOMAINS),
        *("completion/" + d for d in r.DOMAINS),
    ]
    for slot in slots:
        if slot in entries:
            nxt = r.append(current, slot, entries[slot])
            persist(connection, selected, current, nxt)
            current = nxt
    assert current == target
    return target


def test_fresh_migration_exact_replay_and_original_readback(database):
    with world(database) as (connection, selected):
        migrate_allocation_current_custody(connection, selected)
        snapshot = store(connection, selected, opened())
        assert read_snapshot(connection, selected, "deployment") == snapshot
        connection.execute("SET CONSTRAINTS ALL IMMEDIATE")
        assert persist(connection, selected, snapshot, snapshot) == snapshot


@pytest.mark.parametrize("active", [False, True])
@pytest.mark.parametrize("domain", r.DOMAINS)
def test_terminal_denial_completion_and_reconciliation(database, active, domain):
    with world(database) as (connection, selected):
        before = store(connection, selected, opened() if active else bound())
        assert reconcile_denial(connection, selected, "deployment", domain, command(domain)) is None
        after = denied(before, domain)
        persist(connection, selected, before, after)
        raw = dict(after.entries)["denial/" + domain]
        assert reconcile_denial(connection, selected, "deployment", domain, command(domain)) == raw
        with pytest.raises(EnrollmentError, match="allocation_current_conflict"):
            reconcile_denial(
                connection, selected, "deployment", domain, command(domain, revision=2)
            )
        complete = completed(after, domain)
        persist(connection, selected, after, complete)
        assert (
            dict(read_snapshot(connection, selected, "deployment").entries)["denial/" + domain]
            == raw
        )
        connection.execute("SET CONSTRAINTS ALL IMMEDIATE")


@pytest.mark.parametrize(
    "statement",
    [
        "ALTER TABLE aep.allocation_current_heads DISABLE ROW LEVEL SECURITY",
        "ALTER TABLE aep.allocation_current_heads NO FORCE ROW LEVEL SECURITY",
        "ALTER TABLE aep.allocation_current_records DISABLE TRIGGER custody_guard",
        "ALTER TABLE aep.allocation_current_records DISABLE TRIGGER custody_consistency",
        "ALTER TABLE aep.allocation_current_records ALTER COLUMN record DROP NOT NULL",
        "ALTER TABLE aep.allocation_current_records DROP CONSTRAINT allocation_current_records_record_payload",
        "CREATE INDEX extra ON aep.allocation_current_heads(state)",
        "CREATE RULE suppress AS ON INSERT TO aep.allocation_current_records DO INSTEAD NOTHING",
        "ALTER FUNCTION aep.current_custody_guard() SECURITY DEFINER",
        "ALTER FUNCTION aep.current_custody_guard() SET search_path=public",
        "GRANT SELECT ON aep.allocation_current_heads TO PUBLIC",
    ],
)
def test_independent_catalog_refuses_exact_drift(database, statement):
    with world(database) as (connection, selected):
        connection.execute(statement)
        with pytest.raises(EnrollmentError, match="allocation_current_catalog"):
            verify_schema(connection, selected)


@pytest.mark.parametrize(
    "statement",
    [
        "DELETE FROM aep.allocation_current_authorities",
        "TRUNCATE aep.allocation_current_records",
        "UPDATE aep.allocation_current_records SET record=record WHERE slot='intent'",
        "UPDATE aep.allocation_current_heads SET state='open',revision=revision+1",
    ],
)
def test_immutable_and_invalid_transition_refused(database, statement):
    with world(database) as (connection, selected):
        store(connection, selected, bound())
        with pytest.raises(psycopg.Error):
            connection.execute(statement)


def test_missing_guard_cannot_be_repaired_by_late_reader(database):
    with database.connect() as connection, pytest.raises(ValueError):
        read_snapshot(connection, binding(database, "application_db"), "deployment")


@pytest.mark.parametrize("field", ["enrollment_id", "authority_sha256"])
def test_absent_denial_does_not_validate_a_foreign_command(database, field):
    with world(database) as (connection, selected):
        store(connection, selected, bound())
        value = r.EnrollmentCommand(command()).record
        value[field] = "b" * 64 if field.endswith("sha256") else "foreign"
        with pytest.raises(EnrollmentError, match="allocation_current_scope"):
            reconcile_denial(connection, selected, "deployment", "application_db", r.encode(value))


def test_partial_bootstrap_and_rollback(database):
    with world(database) as (connection, selected):
        state = r.reserve(authority())
        persist(connection, selected, None, state)
        connection.execute("SET CONSTRAINTS ALL IMMEDIATE")
        assert read_snapshot(connection, selected, "deployment") == state
    with world(database) as (connection, selected):
        assert read_snapshot(connection, selected, "deployment") is None


def test_incomplete_raw_insert_cannot_commit(database):
    with world(database) as (connection, selected):
        raw = authority()
        connection.execute(
            "INSERT INTO aep.allocation_current_authorities VALUES (%s,%s,%s)",
            ("deployment", raw, r.digest(raw)),
        )
        with pytest.raises(psycopg.Error):
            connection.execute("SET CONSTRAINTS ALL IMMEDIATE")


def test_runtime_has_no_read_or_write(database):
    with database.connect() as connection:
        role = binding(database, "application_db")["runtime_role"]
        assert connection.execute(
            "SELECT has_table_privilege(%s,'aep.allocation_current_records','SELECT'),has_table_privilege(%s,'aep.allocation_current_records','INSERT')",
            (role, role),
        ).fetchone() == (False, False)


@pytest.mark.parametrize("first", ["publication", "denial"])
@pytest.mark.parametrize("domain", r.DOMAINS)
def test_both_serialization_arrival_orders(database, first, domain):
    # Two actual connections. A publication surrogate performs no product effect;
    # it asserts gate state on its own guarded transaction, never remote locks.
    deployment = first + "-" + domain
    raw = r.authority(authority())
    raw["identity"]["deployment_id"] = deployment
    state = r.reserve(r.encode(raw, r.LIMIT))
    # Rebuild digest associations for this independent synthetic deployment.
    for d in r.DOMAINS:
        ack = r.make(
            "binding",
            r.digest(state.authority),
            domain=d,
            intent_sha256=r.digest(state.intent),
            domain_original_sha256=r.digest(r.encode(raw["domains"][d])),
            local_binding_sha256="3" * 64,
        )
        state = r.append(state, "binding/" + d, ack)
    state = r.append(
        state,
        "reservation",
        r.make(
            "reservation",
            r.digest(state.authority),
            intent_sha256=r.digest(state.intent),
            bindings={d: r.digest(dict(state.entries)["binding/" + d]) for d in r.DOMAINS},
        ),
    )
    state = opened(state)
    selected = binding(database, "application_db")
    with database.connect() as c:
        lock(c, deployment)
        store(c, selected, state)
    entered, release, waiting = Event(), Event(), Event()
    observations = []

    def operation(action, lead):
        with database.connect() as c:
            if not lead:
                assert entered.wait(5)
                waiting.set()
            lock(c, deployment)
            current = read_snapshot(c, selected, deployment)
            observations.append((action, r.record(current.head, "head")["state"]))
            if lead:
                entered.set()
                assert release.wait(5)
            if action == "denial":
                persist(c, selected, current, denied(current, domain))

    with ThreadPoolExecutor(max_workers=2) as executor:
        a = executor.submit(operation, first, True)
        b = executor.submit(operation, "denial" if first == "publication" else "publication", False)
        try:
            assert waiting.wait(5)
        finally:
            release.set()
        a.result(timeout=10)
        b.result(timeout=10)
    assert observations == [
        (first, "open"),
        (
            "denial" if first == "publication" else "publication",
            "open" if first == "publication" else "closed",
        ),
    ]
