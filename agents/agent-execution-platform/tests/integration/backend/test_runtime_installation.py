"""Actual runtime SQL identity and rollback; original projection is synthetic setup."""

import copy
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psycopg
import pytest
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from tests.integration.backend.test_original_database import database as database
from tests.integration.backend.test_original_database import invoke, pair, prepared_payload

from ai_support.contracts import canonical_json
from ai_support.db.binding import check_identity
from ai_support.db.installation_schema import lock_schema
from ai_support.local_operators import runtime_installation
from ai_support.local_operators.journal import digest
from ai_support.local_operators.runtime_installation import verify_runtime_original

pytestmark = pytest.mark.local_network


@pytest.fixture
def original(database, tmp_path, record_property):
    payload = prepared_payload(database)
    assert invoke(database, tmp_path, "create", payload).state == "present"
    record_property(
        "runtime_original_product_origin", str(Path(runtime_installation.__file__).resolve())
    )
    return database, payload


def test_runtime_checks_originals_without_role_switch_and_preserves_row_factory(original):
    database, payload = original
    before = pair(database, payload)
    with database.connect(runtime=True) as connection:
        connection.row_factory = dict_row
        with connection.transaction():
            verify_runtime_original(connection, payload)
            assert connection.row_factory is dict_row
            assert connection.execute("SELECT session_user,current_user").fetchone() == {
                "session_user": payload["binding"]["runtime_role"],
                "current_user": payload["binding"]["runtime_role"],
            }
            assert connection.execute(
                "UPDATE aep.local_platforms SET epoch=epoch WHERE deployment_id=%s AND environment_id=%s RETURNING epoch",
                (
                    payload["origin"]["identity"]["deployment_id"],
                    payload["origin"]["identity"]["environment_id"],
                ),
            ).fetchone() == {"epoch": 0}
    assert pair(database, payload) == before


@pytest.mark.parametrize(
    "fault", ["old_version", "origin", "pin", "generation", "checksum", "schema_origin"]
)
def test_changed_projection_rolls_back_dependent_work_and_restores_row_factory(original, fault):
    database, payload = original
    changed = copy.deepcopy(payload)
    if fault == "old_version":
        changed["schema"]["origin"]["postconditions_version"] = 1
    elif fault == "origin":
        changed["origin"]["operation_id"] = "different-original"
        changed["schema"]["origin"]["database_origin_sha256"] = digest(
            canonical_json(changed["origin"])
        )
    elif fault == "pin":
        changed["pin_record"]["pin"]["profile_sha256"] = "0" * 64
    elif fault == "generation":
        changed["origin"]["identity"]["recovery_generation"] = "different-generation"
    elif fault == "checksum":
        changed["schema"]["units"][0]["checksum"] = "a" * 64
    else:
        changed["schema"]["origin"]["authority_sha256"] = "a" * 64
    assert changed != payload
    before = pair(database, payload)
    with database.connect(runtime=True) as connection:
        connection.row_factory = dict_row
        with pytest.raises(ValueError), connection.transaction():
            # Existing runtime write is rolled back when the later guard refuses.
            connection.execute("UPDATE aep.local_platforms SET epoch=epoch+1")
            verify_runtime_original(connection, changed)
        assert connection.row_factory is dict_row
    assert pair(database, payload) == before


@pytest.mark.parametrize(
    "fault",
    [
        "missing_read",
        "extra_read",
        "write",
        "table_read",
        "grant_option",
        "public_origin",
        "public_platform",
        "platform_grant_option",
        "disabled_guard",
    ],
)
def test_effective_privilege_and_catalog_drift_is_rejected(original, fault):
    database, payload = original
    runtime = sql.Identifier(payload["binding"]["runtime_role"])
    with database.connect() as connection:
        if fault == "missing_read":
            command = sql.SQL(
                "REVOKE SELECT (origin) ON aep.application_schema_origin FROM {}"
            ).format(runtime)
        elif fault == "extra_read":
            command = sql.SQL("GRANT SELECT (applied_at) ON {} TO {}").format(
                sql.Identifier("aep", payload["binding"]["migration_ledger"].split(".")[-1]),
                runtime,
            )
        elif fault == "write":
            command = sql.SQL(
                "GRANT UPDATE (origin) ON aep.application_schema_origin TO {}"
            ).format(runtime)
        elif fault == "table_read":
            command = sql.SQL("GRANT SELECT ON aep.application_schema_origin TO {}").format(runtime)
        elif fault == "grant_option":
            command = sql.SQL(
                "GRANT SELECT (origin) ON aep.application_schema_origin TO {} WITH GRANT OPTION"
            ).format(runtime)
        elif fault == "platform_grant_option":
            command = sql.SQL(
                "GRANT SELECT (original_installation) ON aep.local_platforms TO {} WITH GRANT OPTION"
            ).format(runtime)
        elif fault == "public_origin":
            command = "GRANT SELECT (origin) ON aep.application_schema_origin TO PUBLIC"
        elif fault == "public_platform":
            command = "GRANT SELECT (original_installation) ON aep.local_platforms TO PUBLIC"
        else:
            command = "ALTER TABLE aep.local_platforms DISABLE TRIGGER original_installation"
        connection.execute(command)
    before = pair(database, payload)
    with (
        database.connect(runtime=True) as connection,
        pytest.raises((ValueError, psycopg.Error)),
        connection.transaction(),
    ):
        verify_runtime_original(connection, payload)
    assert pair(database, payload) == before


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE aep.application_schema_origin SET origin=origin",
        "DELETE FROM aep.application_migration_checksums",
        "TRUNCATE aep.application_schema_origin",
        "ALTER TABLE aep.local_platforms DISABLE TRIGGER original_installation",
        "UPDATE aep.local_platforms SET original_installation=original_installation",
        "SELECT applied_at FROM aep.application_schema_migrations",
    ],
)
def test_runtime_metadata_read_grants_do_not_allow_mutation_or_unselected_reads(
    original, statement
):
    database, payload = original
    if "application_schema_migrations" in statement:
        statement = (
            "SELECT applied_at FROM aep." + payload["binding"]["migration_ledger"].split(".")[-1]
        )
    before = pair(database, payload)
    with (
        database.connect(runtime=True) as connection,
        pytest.raises(psycopg.errors.InsufficientPrivilege),
        connection.transaction(),
    ):
        connection.execute(statement)
    assert pair(database, payload) == before


def test_migration_login_and_missing_transaction_are_rejected(original):
    database, payload = original
    with database.connect() as connection, pytest.raises(ValueError):
        verify_runtime_original(connection, payload)
    with database.connect(runtime=True) as connection:
        assert connection.info.transaction_status == psycopg.pq.TransactionStatus.IDLE
        with pytest.raises(ValueError):
            verify_runtime_original(connection, payload)


def test_privileged_login_cannot_masquerade_through_set_role(original):
    database, payload = original
    with psycopg.connect(
        database.admin_url, dbname=payload["binding"]["database_name"]
    ) as connection:
        connection.execute(
            sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(payload["binding"]["runtime_role"]))
        )
        # Existing current_user-only check passes; new guard must reject session_user.
        check_identity(connection, payload["binding"], "runtime")
        with pytest.raises(ValueError):
            verify_runtime_original(connection, payload)


def test_runtime_role_membership_is_not_an_alternate_privilege_path(original):
    database, payload = original
    with psycopg.connect(database.admin_url) as connection:
        connection.execute(
            sql.SQL("GRANT pg_read_all_stats TO {}").format(
                sql.Identifier(payload["binding"]["runtime_role"])
            )
        )
    with database.connect(runtime=True) as connection:
        check_identity(connection, payload["binding"], "runtime")
        with pytest.raises(ValueError):
            verify_runtime_original(connection, payload)


@pytest.mark.parametrize("fault", ["origin", "pin", "generation", "absent_pin"])
def test_stored_original_drift_is_rejected_without_repair(original, fault):
    database, payload = original
    # Declared disposable negative fixture drift, before the guarded operation.
    with psycopg.connect(
        database.admin_url, dbname=payload["binding"]["database_name"]
    ) as connection:
        connection.execute("SET LOCAL session_replication_role=replica")
        if fault == "origin":
            origin = copy.deepcopy(payload["origin"])
            origin["operation_id"] = "foreign-original"
            connection.execute(
                "UPDATE aep.local_platforms SET original_installation=%s", (Jsonb(origin),)
            )
        elif fault == "pin":
            pin = copy.deepcopy(payload["pin_record"])
            pin["installation"]["pin_uid"] = "foreign-pin"
            connection.execute("UPDATE aep.local_journal_pins SET record=%s", (Jsonb(pin),))
        elif fault == "generation":
            connection.execute(
                "UPDATE aep.local_platforms SET recovery_generation='foreign-generation'"
            )
        else:
            connection.execute("DELETE FROM aep.local_journal_pins")
    before = pair(database, payload)
    with (
        database.connect(runtime=True) as connection,
        pytest.raises(ValueError),
        connection.transaction(),
    ):
        verify_runtime_original(connection, payload)
    assert pair(database, payload) == before


def test_runtime_waits_for_foundation_before_platform_and_times_out(original):
    database, payload = original
    ready = threading.Event()
    identity = []

    def blocked():
        with database.connect(runtime=True) as connection, connection.transaction():
            identity.append(connection.info.backend_pid)
            ready.set()
            verify_runtime_original(connection, payload)

    with database.connect() as blocker:
        lock_schema(blocker)
        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(blocked)
            assert ready.wait(5)
            end = time.monotonic() + 1.5
            while time.monotonic() < end:
                rows = database.observe(
                    "SELECT l.granted,(l.classid,l.objid,l.objsubid)=(b.classid,b.objid,b.objsubid) "
                    "FROM pg_locks l CROSS JOIN pg_locks b WHERE l.pid=%s AND b.pid=%s "
                    "AND l.locktype='advisory' AND b.locktype='advisory'",
                    (identity[0], blocker.info.backend_pid),
                )
                if rows:
                    break
                time.sleep(0.01)
            assert rows == [(False, True)]
            with pytest.raises(psycopg.errors.LockNotAvailable):
                future.result(timeout=5)
