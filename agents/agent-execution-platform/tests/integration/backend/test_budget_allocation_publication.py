"""Disposable five-store mechanics; synthetic metadata never proves authority.

The fixture writes synthetic rows directly under the selected guard. It does not
replace a production verifier or exercise genuine publication/Domain effects.
"""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Event
from time import monotonic

import psycopg
import pytest
from psycopg import sql
from tests.integration.backend.test_domain_enrollment_forward import OwnedDatabase, binding
from tests.unit.test_budget_allocation_publication import bind, publish, registered, revoke

from ai_support.deployment_control import budget_allocation_records as records
from ai_support.deployment_control.budget_allocation_current import _read_snapshot
from ai_support.deployment_control.budget_allocation_migration import migrate_budget_allocation
from ai_support.deployment_control.budget_allocation_schema import COLUMNS, PREFIX, verify_schema
from ai_support.deployment_control.configuration_inputs import digest

pytestmark = pytest.mark.local_network


@pytest.fixture(scope="module")
def database():
    with OwnedDatabase(migrate_schemas=False) as actual:
        with actual.connect() as connection:
            connection.execute("CREATE SCHEMA aep")
            connection.execute("REVOKE ALL ON SCHEMA aep FROM PUBLIC")
            migrate_budget_allocation(connection, binding(actual, "application_db"))
        yield actual


def lock(connection):
    connection.execute("SET LOCAL lock_timeout='2s'")
    connection.execute("SET LOCAL statement_timeout='5s'")
    connection.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended('aep.budget.allocation:deployment',0))"
    )


@contextmanager
def world(database):
    with database.connect() as connection:
        try:
            lock(connection)
            yield connection, binding(database, "application_db")
        finally:
            connection.rollback()


def insert(connection, kind, row):
    names = [name for name, _type, _null in COLUMNS[kind]]
    assert set(row) == set(names)
    connection.execute(
        sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
            sql.Identifier("aep", PREFIX + kind),
            sql.SQL(",").join(map(sql.Identifier, names)),
            sql.SQL(",").join(sql.Placeholder() for _ in names),
        ),
        tuple(row[name] for name in names),
    )


def retained_rows(snapshot):
    registration = records.registration(snapshot.registration)
    result = dict(
        authorities=[
            dict(
                deployment_id=registration["deployment_id"],
                purpose=snapshot.purpose,
                purpose_sha256=digest(snapshot.purpose),
                registration=snapshot.registration,
                registration_sha256=digest(snapshot.registration),
                registration_operation_id=registration["registration_operation_id"],
                registration_request_sha256=registration["request_sha256"],
            )
        ],
        heads=[],
        publications=[],
        operations=[],
        verifications=[],
    )
    for kind, raws, parser in (
        ("heads", (snapshot.head,), records.head),
        ("publications", snapshot.publications, records.publication),
        ("verifications", snapshot.verifications, records.verification),
    ):
        for raw in raws:
            value = parser(raw)
            result[kind].append(
                {
                    name: raw
                    if name == "record"
                    else digest(raw)
                    if name == "record_sha256"
                    else value[name]
                    for name, _type, _null in COLUMNS[kind]
                }
            )
    for command, receipt in snapshot.operations:
        c, r = records.command(command), records.receipt(receipt)
        result["operations"].append(
            dict(
                deployment_id=r["deployment_id"],
                operation_id=c["operation_id"],
                action=c["action"],
                command=command,
                request_sha256=digest(command),
                receipt=receipt,
                receipt_sha256=digest(receipt),
            )
        )
    return result


def seed(connection, snapshot, *, omit=None, transform=None):
    for kind, rows in retained_rows(snapshot).items():
        if kind == omit:
            continue
        for row in rows:
            if transform is not None:
                row = transform(kind, row)
            insert(connection, kind, row)


def test_fixed_catalog_migration_replay_and_original_byte_readback(database):
    with world(database) as (connection, selected):
        migrate_budget_allocation(connection, selected)
        assert _read_snapshot(connection, selected, "deployment") is None
        # Head starts at registration; guarded updates advance publications.
        initial = registered().snapshot
        seed(connection, initial)
        connection.execute("SET CONSTRAINTS ALL IMMEDIATE")
        actual = _read_snapshot(connection, selected, "deployment")
        assert actual == initial


@pytest.mark.parametrize(
    "statement",
    (
        "ALTER TABLE aep.budget_allocation_heads NO FORCE ROW LEVEL SECURITY",
        "ALTER TABLE aep.budget_allocation_heads DISABLE ROW LEVEL SECURITY",
        "ALTER TABLE aep.budget_allocation_heads ADD COLUMN extra integer",
        "ALTER TABLE aep.budget_allocation_heads ALTER COLUMN state DROP NOT NULL",
        "ALTER TABLE aep.budget_allocation_heads ALTER COLUMN state SET DEFAULT 'open'",
        'ALTER TABLE aep.budget_allocation_heads ALTER COLUMN state TYPE text COLLATE "C"',
        "ALTER TABLE aep.budget_allocation_heads DROP CONSTRAINT budget_allocation_heads_authority_fk",
        "ALTER TABLE aep.budget_allocation_heads DROP CONSTRAINT budget_allocation_heads_fence_maximum",
        "ALTER TABLE aep.budget_allocation_heads DISABLE TRIGGER allocation_guard",
        "DROP TRIGGER allocation_truncate ON aep.budget_allocation_heads",
        "DROP POLICY allocation_publisher ON aep.budget_allocation_heads",
        "CREATE POLICY extra ON aep.budget_allocation_heads USING(true)",
        "CREATE INDEX extra ON aep.budget_allocation_heads(state)",
        "GRANT SELECT ON aep.budget_allocation_heads TO PUBLIC",
        "GRANT SELECT(state) ON aep.budget_allocation_heads TO PUBLIC",
        "ALTER FUNCTION aep.allocation_meta_guard() SECURITY DEFINER",
        "ALTER FUNCTION aep.allocation_meta_guard() SET search_path=public",
        "GRANT EXECUTE ON FUNCTION aep.allocation_meta_guard() TO PUBLIC",
        "CREATE FUNCTION aep.allocation_meta_guard(integer) RETURNS integer LANGUAGE SQL AS 'SELECT 1'",
    ),
)
def test_independent_catalog_refuses_each_tamper(database, statement):
    with world(database) as (connection, selected):
        connection.execute(statement)
        with pytest.raises(ValueError, match="catalog"):
            verify_schema(connection, selected)


@pytest.mark.parametrize("kind", tuple(COLUMNS))
@pytest.mark.parametrize("event", ("INSERT", "UPDATE"))
def test_all_stores_refuse_rewrite_rules_that_suppress_protected_writes(database, kind, event):
    """Actual rule suppression; synthetic rows do not establish authority."""
    with world(database) as (connection, selected):
        current = registered().snapshot
        seed(connection, current)
        for operation in (publish, bind):
            after = operation(current).snapshot
            advance(connection, current, after)
            current = after
        connection.execute("SET CONSTRAINTS ALL IMMEDIATE")
        verify_schema(connection, selected)
        target = sql.Identifier("aep", PREFIX + kind)
        names = [name for name, _type, _null in COLUMNS[kind]]
        select = sql.SQL("SELECT {} FROM {} ORDER BY 1,2").format(
            sql.SQL(",").join(map(sql.Identifier, names)), target
        )
        before = connection.execute(select).fetchall()
        assert before
        connection.execute(
            sql.SQL("CREATE RULE allocation_skip AS ON {} TO {} DO INSTEAD NOTHING").format(
                sql.SQL(event), target
            )
        )
        if event == "INSERT":
            # Without the rule this duplicates an existing protected identity.
            suppressed = connection.execute(
                sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
                    target,
                    sql.SQL(",").join(map(sql.Identifier, names)),
                    sql.SQL(",").join(sql.Placeholder() for _ in names),
                ),
                before[0],
            )
        else:
            # Without the rule immutable/head-transition guards reject this.
            suppressed = connection.execute(
                sql.SQL("UPDATE {} SET deployment_id=deployment_id").format(target)
            )
        assert suppressed.rowcount == 0
        assert connection.execute(select).fetchall() == before
        with pytest.raises(ValueError, match="budget_allocation_catalog"):
            verify_schema(connection, selected)
        with pytest.raises(ValueError, match="budget_allocation_catalog"):
            _read_snapshot(connection, selected, "deployment")
        with pytest.raises(ValueError, match="budget_allocation_catalog"):
            migrate_budget_allocation(connection, selected)


@pytest.mark.parametrize("omitted", ("operations", "authorities"))
def test_deferred_entity_receipt_correspondence_cannot_commit_partial_state(database, omitted):
    with world(database) as (connection, _selected):
        seed(connection, registered().snapshot, omit=omitted)
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            connection.execute("SET CONSTRAINTS ALL IMMEDIATE")
    assert database.observe("SELECT count(*) FROM aep.budget_allocation_heads") == [(0,)]


@pytest.mark.parametrize(
    "statement",
    (
        "DELETE FROM aep.budget_allocation_authorities",
        "UPDATE aep.budget_allocation_operations SET action=action",
        "TRUNCATE aep.budget_allocation_heads",
        "UPDATE aep.budget_allocation_heads SET revision=3",
    ),
)
def test_immutable_and_head_transition_guards_refuse(database, statement):
    with world(database) as (connection, _selected):
        seed(connection, registered().snapshot)
        with pytest.raises(psycopg.Error):
            connection.execute(statement)


def test_insert_without_exact_guard_refuses(database):
    with database.connect() as connection:
        try:
            with pytest.raises(psycopg.Error, match="guard"):
                seed(connection, registered().snapshot)
        finally:
            connection.rollback()


def test_runtime_and_foreign_role_cannot_read_or_write(database):
    with database.connect(runtime=True) as connection:
        for statement in (
            "SELECT * FROM aep.budget_allocation_heads",
            "DELETE FROM aep.budget_allocation_operations",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                connection.execute(statement)
            connection.rollback()
    with world(database) as (connection, selected):
        connection.execute("RESET ROLE")
        with pytest.raises(ValueError, match="catalog"):
            verify_schema(connection, selected)


@pytest.mark.parametrize(
    "kind,field,hashed",
    (
        ("authorities", "purpose", "purpose_sha256"),
        ("authorities", "registration", "registration_sha256"),
        ("heads", "record", "record_sha256"),
        ("operations", "receipt", "receipt_sha256"),
    ),
)
def test_sql_valid_json_and_hash_are_insufficient_without_canonical_bytes(
    database, kind, field, hashed
):
    def changed(table, row):
        if table == kind:
            row[field] = b" " + row[field]
            row[hashed] = digest(row[field])
            # FK correspondence remains deferred so the reader must
            # independently reject the noncanonical original itself.
        return row

    with world(database) as (connection, selected):
        seed(connection, registered().snapshot, transform=changed)
        with pytest.raises(ValueError):
            _read_snapshot(connection, selected, "deployment")


def test_reader_refuses_hash_correct_nonmatching_typed_projection(database):
    def changed(table, row):
        return row | dict(action="revoke") if table == "operations" else row

    with world(database) as (connection, selected):
        seed(connection, registered().snapshot, transform=changed)
        with pytest.raises(ValueError):
            _read_snapshot(connection, selected, "deployment")


def advance(connection, before, after):
    old_rows, new_rows = retained_rows(before), retained_rows(after)
    for kind in ("publications", "operations", "verifications"):
        for row in new_rows[kind][len(old_rows[kind]) :]:
            insert(connection, kind, row)
    if before.head != after.head:
        row = new_rows["heads"][0]
        names = [name for name in row if name != "deployment_id"]
        connection.execute(
            sql.SQL("UPDATE aep.budget_allocation_heads SET {} WHERE deployment_id=%s").format(
                sql.SQL(",").join(sql.SQL("{}=%s").format(sql.Identifier(name)) for name in names)
            ),
            tuple(row[name] for name in names) + (row["deployment_id"],),
        )


def test_actual_atomic_publication_binding_revoke_and_historical_readback(database):
    with world(database) as (connection, selected):
        snapshot = registered().snapshot
        seed(connection, snapshot)
        for plan in (publish, bind, revoke):
            after = plan(snapshot).snapshot
            advance(connection, snapshot, after)
            connection.execute("SET CONSTRAINTS ALL IMMEDIATE")
            actual = _read_snapshot(connection, selected, "deployment")
            assert actual.head == after.head and set(actual.operations) == set(after.operations)
            snapshot = after
            connection.execute("SET CONSTRAINTS ALL DEFERRED")
    assert database.observe("SELECT count(*) FROM aep.budget_allocation_operations") == [(0,)]


@pytest.mark.parametrize("first", ("publish", "revoke"))
def test_both_guard_arrival_orders_recheck_post_wait_terminal_state(first):
    """Actual SQL wait/read/commit mechanics; no genuine authority is supplied."""
    with OwnedDatabase(migrate_schemas=False) as actual:
        selected = binding(actual, "application_db")
        with actual.connect() as setup:
            setup.execute("CREATE SCHEMA aep")
            setup.execute("REVOKE ALL ON SCHEMA aep FROM PUBLIC")
            migrate_budget_allocation(setup, selected)
            lock(setup)
            seed(setup, registered().snapshot)
        ready = Event()
        peer_pid = []

        def peer():
            with actual.connect() as connection:
                peer_pid.append(connection.execute("SELECT pg_backend_pid()").fetchone()[0])
                ready.set()
                lock(connection)
                current = _read_snapshot(connection, selected, "deployment")
                if first == "revoke":
                    with pytest.raises(ValueError, match="revoked"):
                        publish(current)
                    return current
                after = revoke(current).snapshot
                advance(connection, current, after)
                return after

        with actual.connect() as connection:
            lock(connection)
            initial = _read_snapshot(connection, selected, "deployment")
            after = (publish if first == "publish" else revoke)(initial).snapshot
            with ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(peer)
                assert ready.wait(2)
                deadline = monotonic() + 1.5
                while True:
                    blocked = connection.execute(
                        "SELECT pg_backend_pid()=ANY(pg_blocking_pids(%s))", (peer_pid[0],)
                    ).fetchone()[0]
                    if blocked:
                        break
                    assert monotonic() < deadline
                    Event().wait(0.01)
                advance(connection, initial, after)
                connection.commit()
                final = future.result(timeout=6)
        with actual.connect() as observed:
            lock(observed)
            retained = _read_snapshot(observed, selected, "deployment")
            assert retained.head == final.head
            assert records.head(retained.head)["state"] == "revoked"
            assert len(retained.operations) == (3 if first == "publish" else 2)
            # Simulate a caller that discarded the committed return value:
            # exact original command recovers its original bytes, no new write.
            from ai_support.deployment_control.budget_allocation_publication import plan_transition

            for command, receipt in retained.operations:
                replay = plan_transition(retained, command, None, "2039-01-01T00:00:00.000000Z")
                assert replay.replay and replay.receipt == receipt


def test_reader_requires_already_held_guard_without_acquiring_it(database):
    with database.connect() as connection:
        with pytest.raises(ValueError, match="guard_unavailable"):
            _read_snapshot(connection, binding(database, "application_db"), "deployment")
        assert connection.execute(
            "SELECT count(*) FROM pg_locks WHERE pid=pg_backend_pid() AND locktype='advisory'"
        ).fetchone() == (0,)


def test_reader_refuses_over_capacity_rows_before_parsing_retained_records(database):
    with world(database) as (connection, selected):
        seed(connection, registered().snapshot)
        # Explicit corrupt synthetic metadata: distinct projection IDs retain
        # the old payload. Capacity must refuse before parsing those mismatches.
        connection.execute(
            "INSERT INTO aep.budget_allocation_operations "
            "SELECT deployment_id,'overflow-'||n,action,command,request_sha256,receipt,receipt_sha256 "
            "FROM aep.budget_allocation_operations CROSS JOIN generate_series(1,1024) n"
        )
        assert connection.execute(
            "SELECT count(*) FROM aep.budget_allocation_operations"
        ).fetchone() == (1025,)
        with pytest.raises(ValueError, match="budget_allocation_capacity"):
            _read_snapshot(connection, selected, "deployment")


def test_different_role_membership_is_rejected_before_schema_use(database):
    selected = binding(database, "application_db")
    with psycopg.connect(database.admin_url, autocommit=True) as admin:
        try:
            admin.execute(
                sql.SQL("GRANT {} TO {} WITH ADMIN FALSE, INHERIT FALSE, SET TRUE").format(
                    sql.Identifier(selected["owner_role"]), sql.Identifier(selected["runtime_role"])
                )
            )
            with world(database) as (connection, _), pytest.raises(ValueError, match="catalog"):
                verify_schema(connection, selected)
        finally:
            admin.execute(
                sql.SQL("REVOKE {} FROM {}").format(
                    sql.Identifier(selected["owner_role"]), sql.Identifier(selected["runtime_role"])
                )
            )
