"""Disposable PG18 SQL mechanics, not signed original custody or writer admission.

Fixture rows are populated at the declared M66 checkpoint before ordinary M69
setup. Only original authentication/schema projection is substituted in trials;
the real current catalog, roles, transactions, locks, scans and refusals run.
"""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from threading import Event
from time import monotonic
from types import SimpleNamespace

import psycopg
import pytest
from psycopg import sql
from tests.fixtures.configuration_accounting import (
    _insert,
    _seed_operation,
    evidence_row,
    history,
    seed,
)
from tests.integration.backend.test_domain_enrollment_forward import (
    OwnedDatabase,
    prepare_predecessor,
)
from tests.integration.backend.test_ordinary_source_forward import exact_m69

from ai_support.contracts import canonical_json
from ai_support.deployment_control import c10_source_footprint as footprint
from ai_support.deployment_control import c10_source_guard as guard
from ai_support.deployment_control.configuration_inputs import digest
from ai_support.domain_budgets import ordinary_source_migration, ordinary_source_schema
from ai_support.domain_budgets.enrollment_guard import HELD_SQL

pytestmark = pytest.mark.local_network


@pytest.fixture(scope="module")
def database():
    with OwnedDatabase(migrate_schemas=False) as database:
        prepare_predecessor(database, "application_db")
        with database.connect() as connection:
            linked = history(("issued", "issued"), deployment="linked")
            evidence_row(linked[0])
            seed(connection, linked, deployment="linked")
            unlinked = history(deployment="unlinked")[0]
            unlinked["_omit_plan"] = True
            _seed_operation(connection, unlinked)
            metadata = {
                "deployment_id": "unlinked",
                "environment_id": "unlinked",
                "review_evidence_id": "unlinked",
                "evidence_artifact_id": "unlinked",
                "operation_id": "unlinked",
                "request_sha256": "a" * 64,
            }
            raw = canonical_json(metadata)
            _insert(
                connection,
                "configuration_evidence",
                {
                    **metadata,
                    "metadata": metadata,
                    "metadata_bytes": raw,
                    "metadata_sha256": digest(raw),
                    **dict.fromkeys(footprint.BLOB_LIMITS, b"{}"),
                },
            )
        # Setup completes before the read trials; no guards are disabled.
        with database.connect() as connection:
            exact_m69(
                connection,
                sql.Identifier("aep", "application_migrations"),
                database.bindings["application"],
            )
        with database.connect() as connection:
            ordinary_source_migration.apply_ordinary_source_forward(
                connection, database.bindings["application"]
            )
        yield database


def mechanics_owner(monkeypatch, database, connection):
    """Declared synthetic original boundary; all SQL/catalog mechanics stay real."""
    payload = {
        "binding": database.bindings["application"],
        "schema": {},
        "origin": {
            "identity": {
                "deployment_id": "deployment",
                "environment_id": "environment",
                "recovery_generation": "recovery",
            }
        },
    }
    owner = SimpleNamespace(
        _opened_connection=connection,
        _current_source_connection=connection,
        _current_source_lease=None,
        _cancel=Event(),
        _stop=Event(),
        _end=monotonic() + 60,
        _expires=datetime.now(UTC) + timedelta(seconds=60),
        _lineage=SimpleNamespace(
            payload_raw=canonical_json(payload),
            originals=SimpleNamespace(profile=SimpleNamespace(domain="application_db")),
        ),
    )

    def local():
        if owner._cancel.is_set() or owner._stop.is_set():
            raise RuntimeError("cancelled fixture")
        assert monotonic() < owner._end and datetime.now(UTC) < owner._expires

    owner._local = local
    monkeypatch.setattr(guard, "_original_owner", lambda current: current._local())
    monkeypatch.setattr(guard, "validate_payload", lambda value: value)
    monkeypatch.setattr(
        guard,
        "verify_schema",
        lambda conn, binding, _: ordinary_source_schema.verify_ordinary_source_forward(
            conn, binding
        ),
    )
    from ai_support.domain_budgets import c10_tail_storage

    monkeypatch.setattr(
        c10_tail_storage,
        "verify_current_schema",
        lambda conn, selected, _: ordinary_source_schema.verify_ordinary_source_forward(
            conn, selected
        ),
    )
    return owner


def test_all_physical_rows_and_unlinked_rows_count_once(database, monkeypatch):
    before = database.observe("SELECT count(*) FROM aep.project_model_operations")
    with (
        psycopg.connect(database.migration_urls["application_db"], autocommit=True) as connection,
        connection.transaction(),
    ):
        owner = mechanics_owner(monkeypatch, database, connection)
        lease = guard._enter_current(owner)
        first = footprint._capture_current(owner, lease)
        second = footprint._capture_current(owner, lease)
        assert first == second
        counts = dict(first.row_counts)
        assert counts["aep.project_model_operations"] == 3
        assert counts["aep.configuration_evidence"] == 2
        assert counts["aep.configuration_verification_grants"] == 2
        # Independent octet oracle is server-side for JSONB and arrays. It uses
        # explicit type rules rather than reading the capture's accounting.
        expected = 0
        for table in footprint._TABLES:
            fields = []
            for column in table.columns:
                name, kind = column.name, column.sql_type
                if kind == "bytea":
                    term = f"octet_length({name})"
                elif kind == "timestamptz":
                    term = f"octet_length(to_char({name} AT TIME ZONE 'UTC','YYYY-MM-DD\"T\"HH24:MI:SS.US\"Z\"'))"
                elif kind == "text[]":
                    term = f"octet_length(array_to_json({name})::text)"
                else:
                    term = f"octet_length({name}::text)"
                fields.append(f"coalesce({term},0)::bigint")
            expected += connection.execute(
                f"SELECT coalesce(sum({'+'.join(fields)}),0) FROM {table.name}"
            ).fetchone()[0]
        assert first.source_bytes == expected
        # Both grants reach the same M31 row; joined reachability is not charged.
        assert connection.execute(
            "SELECT count(*) FROM aep.configuration_verification_grants g JOIN aep.configuration_evidence e USING(deployment_id,environment_id)"
        ).fetchone() == (2,)
        assert connection.execute("SELECT count(*) FROM pg_cursors").fetchone() == (0,)
    assert database.observe("SELECT count(*) FROM aep.project_model_operations") == before


@pytest.mark.parametrize("relation", (*footprint._NAMES, *guard._LATER))
def test_preheld_source_or_later_lock_refuses_before_schema_advisory(
    database, monkeypatch, relation
):
    with (
        psycopg.connect(database.migration_urls["application_db"], autocommit=True) as connection,
        connection.transaction(),
    ):
        connection.execute(
            sql.SQL("SET LOCAL ROLE {}").format(
                sql.Identifier(database.bindings["application"]["owner_role"])
            )
        )
        connection.execute(f"LOCK TABLE {relation} IN ACCESS SHARE MODE")
        owner = mechanics_owner(monkeypatch, database, connection)
        with pytest.raises(ValueError, match="guard_order"):
            guard._enter_current(owner)
        assert connection.execute(HELD_SQL, ("aep.foundation.migration",)).fetchone() == (False,)


def test_savepoint_rollback_loses_lease_and_assert_never_reacquires(database, monkeypatch):
    with (
        psycopg.connect(database.migration_urls["application_db"], autocommit=True) as connection,
        connection.transaction(),
    ):
        owner = mechanics_owner(monkeypatch, database, connection)
        schema_lock = guard.lock_schema

        def checkpoint(conn):
            # Explicit failure-injection boundary: rollback must retain the
            # already selected role while losing all later admission locks.
            conn.execute("SAVEPOINT before_sources")
            schema_lock(conn)

        monkeypatch.setattr(guard, "lock_schema", checkpoint)
        lease = guard._enter_current(owner)
        guard._assert_current(owner, lease)
        connection.execute("ROLLBACK TO SAVEPOINT before_sources")
        assert connection.execute(guard._IDENTITY_SQL).fetchone() == lease.identity
        with pytest.raises(ValueError, match="guard_missing"):
            guard._assert_current(owner, lease)
        assert connection.execute(
            "SELECT count(*) FROM pg_locks WHERE pid=pg_backend_pid() AND mode='ShareLock' AND locktype='relation'"
        ).fetchone() == (0,)
        assert connection.execute(HELD_SQL, (guard.LOCK_NAME,)).fetchone() == (False,)


def test_later_savepoint_rollback_preserves_earlier_lease(database, monkeypatch):
    with (
        psycopg.connect(database.migration_urls["application_db"], autocommit=True) as connection,
        connection.transaction(),
    ):
        owner = mechanics_owner(monkeypatch, database, connection)
        lease = guard._enter_current(owner)
        connection.execute("SAVEPOINT after_sources")
        connection.execute("SELECT 1")
        connection.execute("ROLLBACK TO SAVEPOINT after_sources")
        guard._assert_current(owner, lease)


def test_lease_is_stale_in_later_transaction_and_foreign_connection(database, monkeypatch):
    with psycopg.connect(database.migration_urls["application_db"], autocommit=True) as connection:
        with connection.transaction():
            owner = mechanics_owner(monkeypatch, database, connection)
            lease = guard._enter_current(owner)
        with connection.transaction(), pytest.raises(ValueError):
            guard._assert_current(owner, lease)
        with (
            psycopg.connect(database.migration_urls["application_db"], autocommit=True) as foreign,
            foreign.transaction(),
        ):
            owner._opened_connection = owner._current_source_connection = foreign
            with pytest.raises(ValueError, match="stale"):
                guard._assert_current(owner, lease)


@pytest.mark.parametrize("table", ["project_model_operations", "configuration_evidence"])
@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO {table} SELECT * FROM {table} WHERE false",
        "UPDATE {table} SET operation_id=operation_id WHERE false",
        "DELETE FROM {table} WHERE false",
        "TRUNCATE {table} CASCADE",
    ],
)
def test_source_guard_refuses_without_retained_enrollment_head(
    database, monkeypatch, table, statement
):
    with (
        psycopg.connect(database.migration_urls["application_db"], autocommit=True) as connection,
        connection.transaction(),
    ):
        owner = mechanics_owner(monkeypatch, database, connection)
        guard._enter_current(owner)
        with pytest.raises(psycopg.Error):
            connection.execute(statement.format(table="aep." + table))


def test_cancelled_owner_refuses_capture_before_fetch(database, monkeypatch):
    with (
        psycopg.connect(database.migration_urls["application_db"], autocommit=True) as connection,
        connection.transaction(),
    ):
        owner = mechanics_owner(monkeypatch, database, connection)
        lease = guard._enter_current(owner)
        owner._cancel.set()
        with pytest.raises(RuntimeError, match="cancelled"):
            footprint._capture_current(owner, lease)


def operation_shape(connection, monkeypatch):
    """Temporary raw scanner fixture, outside the 30-source custody trial."""
    connection.execute("CREATE TEMP TABLE footprint_operations (LIKE aep.project_model_operations)")
    table = replace(footprint._OPERATIONS, name="pg_temp.footprint_operations")
    monkeypatch.setattr(footprint, "_OPERATIONS", table)
    return table


def test_actual_stream_at_4096_and_4097th_rejection(database, monkeypatch):
    with database.connect() as connection:
        table = operation_shape(connection, monkeypatch)
        insert = "INSERT INTO pg_temp.footprint_operations SELECT 't','p','c',1,'operation-'||i,repeat('a',64),'principal','session','e','probe','accepted',decode('00','hex'),'{}'::jsonb,NULL FROM generate_series(%s::integer,%s::integer) i"
        connection.execute(insert, (1, 4096))
        count, size, valid = footprint._aggregate(connection, table)
        assert (count, valid) == (4096, True)
        assert len(footprint._scan(connection, table, count, size, lambda: None)["rows"]) == 4096
        connection.execute(insert, (4097, 4097))
        assert footprint._aggregate(connection, table)[0] == 4097
        with pytest.raises(ValueError, match="source_limits"):
            footprint._scan(connection, table, count, size, lambda: None)
        assert connection.execute("SELECT count(*) FROM pg_cursors").fetchone() == (0,)


@pytest.mark.parametrize("field", ["context_bytes", "record"])
def test_operation_sql_aggregate_exact_limit_and_plus_one(database, monkeypatch, field):
    with database.connect() as connection:
        table = operation_shape(connection, monkeypatch)
        connection.execute(
            "INSERT INTO pg_temp.footprint_operations SELECT 't','p','c',1,'o',repeat('a',64),'principal','session','e','probe','accepted',decode('00','hex'),'{}'::jsonb,NULL"
        )
        expression = (
            "convert_to(repeat('x',%s),'UTF8')"
            if field == "context_bytes"
            else "jsonb_build_object('x',repeat('x',%s-9))"
        )
        for size, expected in ((256 * 1024, True), (256 * 1024 + 1, False)):
            connection.execute(
                f"UPDATE pg_temp.footprint_operations SET {field}={expression}", (size,)
            )
            assert footprint._aggregate(connection, table)[2] is expected


def test_m31_sql_metadata_above_old_limit_and_exact_envelope(database, monkeypatch):
    with database.connect() as connection:
        connection.execute("CREATE TEMP TABLE footprint_evidence (LIKE aep.configuration_evidence)")
        table = replace(footprint._EVIDENCE, name="pg_temp.footprint_evidence")
        monkeypatch.setattr(footprint, "_EVIDENCE", table)
        metadata_size = footprint.RETAINED_LIMIT - len(footprint.BLOB_LIMITS)
        connection.execute(
            "INSERT INTO pg_temp.footprint_evidence SELECT 'd','e','r','a','o',repeat('a',64),jsonb_build_object('x',repeat('x',1048576)),convert_to(repeat('x',%s),'UTF8'),repeat('a',64),"
            + ",".join("decode('00','hex')" for _ in footprint.BLOB_LIMITS),
            (metadata_size,),
        )
        count, size, valid = footprint._aggregate(connection, table)
        assert count == 1 and valid is True
        assert size > footprint.RETAINED_LIMIT + 1048576
        assert len(footprint._scan(connection, table, count, size, lambda: None)["rows"]) == 1
        connection.execute(
            "UPDATE pg_temp.footprint_evidence SET metadata_bytes=metadata_bytes||decode('00','hex')"
        )
        assert footprint._aggregate(connection, table)[2] is False


def raw_additional_shape(connection, original, monkeypatch):
    """Raw PostgreSQL scanner mechanics, explicitly outside source custody."""
    from psycopg.types.json import Jsonb

    connection.execute(
        sql.SQL("CREATE TEMP TABLE source_shape (LIKE {})").format(
            sql.Identifier(*original.name.split("."))
        )
    )
    table = replace(original, name="pg_temp.source_shape")
    for name in ("_QUALIFICATIONS", "_HEADS"):
        if getattr(footprint, name) is original:
            monkeypatch.setattr(footprint, name, table)
    values = []
    for column in table.columns:
        value = {
            "text": "x" * (32 if column.name == "page_key" else 3),
            "integer": 202,
            "bigint": 1,
            "bytea": b"x" * 32 if column.name == "page_key" else b"{}",
            "jsonb": Jsonb({"x": "original"}),
            "timestamptz": datetime(2020, 1, 1, tzinfo=UTC),
        }[column.sql_type]
        values.append(value)
    connection.execute(
        sql.SQL("INSERT INTO pg_temp.source_shape ({}) VALUES ({})").format(
            sql.SQL(",").join(sql.Identifier(c.name) for c in table.columns),
            sql.SQL(",").join(sql.Placeholder() for _ in values),
        ),
        values,
    )
    return table


@pytest.mark.parametrize("original", footprint._ADDITIONAL, ids=lambda table: table.name)
def test_five_actual_postgres_shapes_count_expired_rows_and_positive_growth(
    database, original, monkeypatch
):
    from types import SimpleNamespace

    from ai_support.deployment_control.c10_source_delta import _physical_changes

    with database.connect() as connection:
        table = raw_additional_shape(connection, original, monkeypatch)

        def capture():
            count, size, valid = footprint._aggregate(connection, table)
            assert count == 1 and valid
            observed = footprint._scan(connection, table, count, size, lambda: None)
            rows = tuple(
                (canonical_json(row["key"]), row["row_sha256"], row["bytes"])
                for row in observed["rows"]
            )
            return SimpleNamespace(
                rows=((original.name, rows),), source_sha256=digest(canonical_json(observed))
            )

        before = capture()
        field = next(
            c.name
            for c in table.columns
            if c.sql_type == "text" and c.name not in table.primary_key
        )
        statement = sql.SQL("UPDATE pg_temp.source_shape SET {}=%s").format(sql.Identifier(field))
        connection.execute(statement, ("z" * 100,))
        grown = capture()
        changes = _physical_changes(before, grown)
        assert len(changes) == 1 and changes[0].growth == (0, 97)
        connection.execute(statement, ("z",))
        shrunk = capture()
        changes = _physical_changes(grown, shrunk)
        assert len(changes) == 1 and changes[0].growth == (0, 0)
        assert shrunk.rows != grown.rows
        assert connection.execute("SELECT count(*) FROM pg_cursors").fetchone() == (0,)


def test_actual_qualification_sql_limits_and_two_mib_envelope(database, monkeypatch):
    with database.connect() as connection:
        table = raw_additional_shape(connection, footprint._QUALIFICATIONS, monkeypatch)
        for field, limit in footprint._QUALIFICATION_BLOBS.items():
            update = sql.SQL(
                "UPDATE pg_temp.source_shape SET {}=convert_to(repeat('x',%s),'UTF8')"
            ).format(sql.Identifier(field))
            connection.execute(update, (limit,))
            assert footprint._aggregate(connection, table)[2] is True
            connection.execute(update, (limit + 1,))
            assert footprint._aggregate(connection, table)[2] is False
            connection.execute(update, (2,))
        connection.execute(
            "UPDATE pg_temp.source_shape SET approval_bytes=convert_to(repeat('x',1048576),'UTF8'),response_bytes=convert_to(repeat('x',1048568),'UTF8')"
        )
        assert footprint._aggregate(connection, table)[2] is True
        connection.execute(
            "UPDATE pg_temp.source_shape SET response_bytes=response_bytes||decode('00','hex')"
        )
        assert footprint._aggregate(connection, table)[2] is False
        connection.execute("UPDATE pg_temp.source_shape SET response_bytes=NULL")
        count, size, valid = footprint._aggregate(connection, table)
        assert valid and count == 1
        assert len(footprint._scan(connection, table, count, size, lambda: None)["rows"]) == 1
