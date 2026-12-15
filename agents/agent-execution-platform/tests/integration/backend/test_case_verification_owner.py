"""Opt-in native storage controls. Never run the observer or issue real grants.

These fixtures install the two inert DDL fragments in a rollback-only transaction
on top of existing synthetic storage rows. They prove no migration registration.
"""

from contextlib import contextmanager

import pytest
from psycopg import sql
from psycopg.errors import (
    CheckViolation,
    ForeignKeyViolation,
    NoDataFound,
    RaiseException,
    UniqueViolation,
)
from tests.fixtures.grant_predecessor import advance_to_current
from tests.integration.backend import test_configuration_publication_storage as storage
from tests.integration.backend.test_configuration_publication_storage import (
    claimed,
    insert,
    migration,
    recorded,
)
from tests.integration.backend.test_resource_control_migration import original_database

from ai_support.deployment_control.case_verification_migration import case_verification_statements
from ai_support.deployment_control.case_verification_schema import (
    OBSERVATION_LIMIT,
    OBSERVATIONS,
    ORIGINAL_LIMIT,
    ORIGINALS,
    REPORT_LIMIT,
)
from ai_support.deployment_control.configuration_inputs import digest

pytestmark = pytest.mark.local_network
scenario = storage.scenario


@pytest.fixture
def database():
    # Only the synthetic relational prerequisites use the registered M66 prefix.
    # Migration and all Case assertions run on a fresh disposable database.
    db = original_database(maximum=66)
    try:
        yield db
    finally:
        db.close()
        assert db.container_id is None and not db.volume_ids and db.temporary is None


@contextmanager
def component(database, scenario):
    with migration(database, scenario) as setup:
        claimed(setup, scenario)
    advance_to_current(database, 66)
    with migration(database, scenario) as conn, conn.transaction(force_rollback=True):
        # Prove that the current writer guard continues to reject unowned writes.
        with pytest.raises(NoDataFound), conn.transaction():
            conn.execute("UPDATE aep.configuration_verification_grants SET state=state WHERE false")
        runtime = database.bindings["application"]["runtime_role"]
        for statement in case_verification_statements(runtime):
            conn.execute(statement)
        scope = dict(
            deployment_id=scenario.deployment,
            environment_id=scenario.environment,
            operation_id=scenario.operation,
        )
        original = recorded("case-original", **scope)
        observation = recorded(
            "case-observation",
            **scope,
            verification_id=scenario.verification,
            attempt_id="attempt-" + scenario.verification,
            report=b"{}",
            report_sha256=digest(b"{}"),
        )
        yield conn, runtime, original, observation


def test_storage_is_private_immutable_and_scoped(database, scenario):
    with component(database, scenario) as (conn, runtime, original, observation):
        with pytest.raises(ForeignKeyViolation), conn.transaction():
            insert(conn, OBSERVATIONS, observation)
        for table, row in ((ORIGINALS, original), (OBSERVATIONS, observation)):
            assert conn.execute(
                "SELECT has_table_privilege(%s,%s,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE')",
                (runtime, "aep." + table),
            ).fetchone() == (False,)
            insert(conn, table, row)
            with pytest.raises(UniqueViolation), conn.transaction():
                insert(conn, table, row)
            if table == OBSERVATIONS:
                # A distinct attempt avoids both the primary key and the
                # single-column attempt constraint. The grant still has one claim.
                other = dict(row, attempt_id="other-" + scenario.verification)
                with pytest.raises(UniqueViolation), conn.transaction():
                    insert(conn, table, other)
                assert conn.execute(
                    sql.SQL("SELECT verification_id,attempt_id FROM {}").format(
                        sql.Identifier("aep", OBSERVATIONS)
                    )
                ).fetchall() == [(scenario.verification, observation["attempt_id"])]
            for statement in (
                "UPDATE {} SET record=record",
                "DELETE FROM {}",
                "TRUNCATE {} CASCADE",
            ):
                with pytest.raises(RaiseException), conn.transaction():
                    conn.execute(sql.SQL(statement).format(sql.Identifier("aep", table)))
            assert conn.execute(
                sql.SQL("SELECT record,record_sha256 FROM {}").format(sql.Identifier("aep", table))
            ).fetchall() == [(row["record"], row["record_sha256"])]
    assert database.observe(
        "SELECT to_regclass('aep.configuration_case_verification_originals'),to_regclass('aep.configuration_case_verification_observations')"
    ) == [(None, None)]


@pytest.mark.parametrize(
    ("table", "column", "limit"),
    [
        (ORIGINALS, "record", ORIGINAL_LIMIT),
        (OBSERVATIONS, "record", OBSERVATION_LIMIT),
        (OBSERVATIONS, "report", REPORT_LIMIT),
    ],
)
def test_storage_exact_limits_and_digest(database, scenario, table, column, limit):
    with component(database, scenario) as (conn, _, original, observation):
        if table == OBSERVATIONS:
            insert(conn, ORIGINALS, original)
        row = original if table == ORIGINALS else observation
        for raw, claimed_digest in (
            (b"", digest(b"")),
            (b"x" * (limit + 1), digest(b"x" * (limit + 1))),
            (b"x", "0" * 64),
        ):
            with pytest.raises(CheckViolation), conn.transaction():
                insert(conn, table, {**row, column: raw, column + "_sha256": claimed_digest})
        raw = b"x" * limit
        insert(conn, table, {**row, column: raw, column + "_sha256": digest(raw)})
