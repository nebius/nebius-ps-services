"""Actual SQL fencing with declared synthetic originals; not producer acceptance."""

from concurrent.futures import ThreadPoolExecutor
from time import monotonic, sleep

import psycopg
import pytest
from psycopg.rows import dict_row
from tests.integration.backend.test_installation_schema import schema as schema

from ai_support.local_operators.installation import insert_journal_pin, insert_platform
from ai_support.local_operators.mutation_seal import execute

pytestmark = pytest.mark.local_network


@pytest.fixture
def source(schema):
    database, payload = schema
    identity = payload["origin"]["identity"]
    key = identity["deployment_id"], identity["environment_id"]
    with database.connect() as connection:
        insert_platform(connection, key, identity["recovery_generation"], origin=payload["origin"])
        insert_journal_pin(connection, key, identity["recovery_generation"], payload["pin_record"])
        connection.execute(
            "INSERT INTO aep.local_operators(deployment_id,environment_id,operator_id,username,revision) VALUES(%s,%s,'operator','test',1)",
            key,
        )
        connection.execute(
            "INSERT INTO aep.local_buckets(deployment_id,environment_id,bucket_key,kind,expires_at) VALUES(%s,%s,'bucket','account',clock_timestamp()+interval '60s')",
            key,
        )
    return database, payload, key


def seal(database, payload):
    with database.connect() as connection:
        connection.row_factory = dict_row
        return execute(connection, payload, "seal")


def test_real_seal_is_read_back_in_readonly_transaction_and_irreversible(source):
    database, payload, key = source
    expected = seal(database, payload)
    with database.connect() as connection:
        connection.commit()
        connection.execute("SET TRANSACTION READ ONLY")
        connection.row_factory = dict_row
        assert execute(connection, payload, "seal-observe") == expected
    with pytest.raises(ValueError):
        seal(database, payload)
    for expression in ("NULL", "mutation_seal", "'{}'::jsonb"):
        with (
            pytest.raises(psycopg.errors.RaiseException, match="Immutable local source"),
            database.connect() as connection,
        ):
            connection.execute(
                "UPDATE aep.local_platforms SET mutation_seal="
                + expression
                + " WHERE deployment_id=%s AND environment_id=%s",
                key,
            )
    assert database.observe(
        "SELECT mutation_seal FROM aep.local_platforms WHERE deployment_id=%s AND environment_id=%s",
        key,
    ) == [(expected["seal"],)]


@pytest.mark.parametrize("runtime", [False, True])
@pytest.mark.parametrize("operation", ["insert", "update", "delete"])
def test_direct_source_mutations_refuse_after_seal(source, runtime, operation):
    database, payload, key = source
    seal(database, payload)
    statement = {
        "insert": "INSERT INTO aep.local_buckets(deployment_id,environment_id,bucket_key,kind,expires_at) VALUES(%s,%s,'new','account',clock_timestamp()+interval '60s')",
        "update": "UPDATE aep.local_buckets SET expires_at=clock_timestamp()+interval '90s' WHERE deployment_id=%s AND environment_id=%s",
        "delete": "DELETE FROM aep.local_buckets WHERE deployment_id=%s AND environment_id=%s",
    }[operation]
    with (
        pytest.raises(psycopg.errors.RaiseException, match="Sealed local source"),
        database.connect(runtime=runtime) as connection,
    ):
        connection.execute(statement, key)
    assert database.observe("SELECT count(*) FROM aep.local_buckets") == [(1,)]


def test_runtime_has_only_seal_read_and_unsealed_mutation_still_works(source):
    database, payload, key = source
    with database.connect(runtime=True) as connection:
        connection.execute(
            "UPDATE aep.local_buckets SET expires_at=clock_timestamp()+interval '90s' WHERE deployment_id=%s AND environment_id=%s",
            key,
        )
        assert connection.execute(
            "SELECT mutation_seal FROM aep.local_platforms WHERE deployment_id=%s AND environment_id=%s FOR UPDATE",
            key,
        ).fetchone() == (None,)
    with (
        pytest.raises(psycopg.errors.InsufficientPrivilege),
        database.connect(runtime=True) as connection,
    ):
        connection.execute("UPDATE aep.local_platforms SET mutation_seal='{}'::jsonb")


def test_scope_changes_and_truncate_are_always_refused(source):
    database, _payload, _key = source
    with (
        pytest.raises(psycopg.errors.RaiseException, match="Immutable local scope"),
        database.connect() as connection,
    ):
        connection.execute("UPDATE aep.local_buckets SET deployment_id='another'")
    with (
        pytest.raises(psycopg.errors.RaiseException, match="Retained local source"),
        database.connect() as connection,
    ):
        connection.execute("TRUNCATE aep.local_platforms CASCADE")


def wait_locked(database, name):
    end = monotonic() + 2
    while monotonic() < end:
        if database.observe(
            "SELECT count(*) FROM pg_stat_activity WHERE application_name=%s AND wait_event_type='Lock'",
            (name,),
        ) == [(1,)]:
            return
        sleep(0.01)
    pytest.fail("Actual competing SQL did not reach lock wait")


def test_committed_source_writer_precedes_seal(source):
    database, payload, key = source
    with ThreadPoolExecutor(max_workers=1) as pool, database.connect() as writer:
        writer.execute(
            "UPDATE aep.local_operators SET revision=2 WHERE deployment_id=%s AND environment_id=%s",
            key,
        )

        def pending():
            with database.connect() as connection:
                connection.execute("SET application_name='mutation-seal-writer-first'")
                connection.execute("SET LOCAL statement_timeout='5s'")
                connection.row_factory = dict_row
                return execute(connection, payload, "seal")

        future = pool.submit(pending)
        try:
            wait_locked(database, "mutation-seal-writer-first")
        finally:
            writer.commit()
        assert future.result(timeout=6)["state"] == "sealed"
    assert database.observe("SELECT revision FROM aep.local_operators") == [(2,)]


def test_seal_precedes_waiting_writer_and_stale_snapshot_refuses(source):
    database, payload, key = source
    with database.connect() as stale:
        stale.commit()
        stale.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        assert stale.execute("SELECT mutation_seal FROM aep.local_platforms").fetchone() == (None,)
        with ThreadPoolExecutor(max_workers=1) as pool, database.connect() as owner:
            owner.row_factory = dict_row
            assert execute(owner, payload, "seal")["state"] == "sealed"

            def pending():
                with database.connect(runtime=True) as connection:
                    connection.execute("SET application_name='mutation-seal-seal-first'")
                    connection.execute("SET LOCAL statement_timeout='5s'")
                    connection.execute(
                        "UPDATE aep.local_buckets SET expires_at=clock_timestamp()+interval '90s' WHERE deployment_id=%s AND environment_id=%s",
                        key,
                    )

            future = pool.submit(pending)
            try:
                wait_locked(database, "mutation-seal-seal-first")
            finally:
                owner.commit()
            with pytest.raises(psycopg.errors.RaiseException, match="Sealed local source"):
                future.result(timeout=6)
        with pytest.raises(psycopg.errors.SerializationFailure):
            stale.execute(
                "UPDATE aep.local_buckets SET expires_at=clock_timestamp()+interval '90s' WHERE deployment_id=%s AND environment_id=%s",
                key,
            )
        stale.rollback()
