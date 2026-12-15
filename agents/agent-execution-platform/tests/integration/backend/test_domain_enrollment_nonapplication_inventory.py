"""Cached disposable PostgreSQL mechanics only, without original or signed success.

Setup creates data through historical fixture schemas. Trials use the actual
M3 catalog/guards and fixed source reader; no original-custody verifier is mocked
into success and no EnrollmentInventoryObservation is minted by these fixtures.
"""

import threading
import time
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest
from psycopg import Error, connect, sql
from tests.integration.backend.test_domain_enrollment_forward import (
    IDENTITY,
    OwnedDatabase,
    binding,
    ledger,
    prepare_predecessor,
    runner,
)

from ai_support.deployment_control import domain_enrollment_inventory as inventory
from ai_support.deployment_control.registry import _bounds
from ai_support.domain_budgets.enrollment_guard import _enter, _source_names
from ai_support.domain_budgets.enrollment_predecessor_schema import verify_migration_catalog

pytestmark = pytest.mark.local_network
DOMAINS = ("knowledge_db", "memory_db")


@pytest.fixture(scope="module")
def database():
    with OwnedDatabase() as value:
        yield value


@contextmanager
def guarded(database, domain):
    with database.connect(domain) as connection:
        try:
            _bounds(connection)
            _enter(connection, domain, IDENTITY)
            yield connection
        finally:
            connection.rollback()


def read_sources(connection, database, domain):
    # This is the SQL portion of the reader, not an original-owner substitute.
    verify_migration_catalog(connection, binding(database, domain))
    return inventory._read_nonapplication(connection, lambda: None)


@pytest.mark.parametrize("domain", DOMAINS)
def test_actual_empty_source_set_is_complete_and_metadata_cost_is_separate(database, domain):
    with guarded(database, domain) as connection:
        assert connection.execute("SHOW server_version").fetchone()[0].startswith("18.6")
        tables, counts, source_bytes = read_sources(connection, database, domain)
        assert tuple(counts) == _source_names(domain) == inventory._NONAPPLICATION_NAMES
        assert len(tables) == len(counts) == 7
        assert tables == [{"name": name, "rows": []} for name in counts]
        assert set(counts.values()) == {0} and source_bytes == 0
        assert len(str(tables)) > source_bytes
        for table in counts:
            assert connection.execute(
                "SELECT relrowsecurity,relforcerowsecurity FROM pg_class WHERE oid=to_regclass(%s)",
                (table,),
            ).fetchone() == (True, True)


@pytest.mark.parametrize("domain", DOMAINS)
def test_foreign_tenant_project_records_are_visible_to_fixed_owner_and_refused(domain):
    with OwnedDatabase(migrate_schemas=False) as database:
        prepare_predecessor(database, domain)
        with database.connect(domain, runtime=True) as runtime:
            for tenant, project in (("tenant-a", "project-a"), ("tenant-b", "project-b")):
                runtime.execute(
                    "SELECT set_config('aep.tenant_id',%s,true),set_config('aep.project_id',%s,true)",
                    (tenant, project),
                )
                runtime.execute(
                    "INSERT INTO aep.domain_records VALUES (%s,%s,'record','{}')", (tenant, project)
                )
        with database.connect(domain) as connection:
            runner(domain)(
                connection, ledger(database, domain), binding(database, domain)["runtime_role"]
            )
        with guarded(database, domain) as connection:
            connection.execute(
                "SELECT set_config('aep.tenant_id','nonexistent',true),set_config('aep.project_id','nonexistent',true)"
            )
            assert connection.execute("SELECT count(*) FROM aep.domain_records").fetchone() == (2,)
            with pytest.raises(ValueError, match="domain_enrollment_unsupported_originals"):
                read_sources(connection, database, domain)
        with database.connect(domain, runtime=True) as runtime:
            assert runtime.execute("SELECT count(*) FROM aep.domain_records").fetchone() == (0,)
            runtime.execute(
                "SELECT set_config('aep.tenant_id','tenant-a',true),set_config('aep.project_id','project-a',true)"
            )
            assert runtime.execute("SELECT count(*) FROM aep.domain_records").fetchone() == (1,)
            runtime.execute("SELECT set_config('aep.project_id','project-b',true)")
            assert runtime.execute("SELECT count(*) FROM aep.domain_records").fetchone() == (0,)


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("fault", ["rows", "cell_bytes", "aggregate_bytes"])
def test_complete_source_bounds_refuse_before_returning_inventory(domain, fault):
    with OwnedDatabase(migrate_schemas=False) as database:
        prepare_predecessor(database, domain)
        with database.connect(domain, runtime=True) as runtime:
            runtime.execute(
                "SELECT set_config('aep.tenant_id','tenant',true),set_config('aep.project_id','project',true)"
            )
            if fault == "rows":
                runtime.execute(
                    "INSERT INTO aep.domain_records SELECT 'tenant','project',n::text,'{}' FROM generate_series(1,4097) n"
                )
            elif fault == "cell_bytes":
                runtime.execute(
                    "INSERT INTO aep.domain_records VALUES ('tenant','project','large',jsonb_build_object('text',repeat('x',1048576)))"
                )
            else:
                runtime.execute(
                    "INSERT INTO aep.domain_records SELECT 'tenant','project',n::text,jsonb_build_object('text',repeat('x',1048000)) FROM generate_series(1,65) n"
                )
        with database.connect(domain) as connection:
            runner(domain)(
                connection, ledger(database, domain), binding(database, domain)["runtime_role"]
            )
        expected = (
            "budget_allocation_limits" if fault == "cell_bytes" else "budget_allocation_input"
        )
        with guarded(database, domain) as connection, pytest.raises(ValueError, match=expected):
            read_sources(connection, database, domain)


@pytest.mark.parametrize("domain", DOMAINS)
def test_existing_budget_liability_refuses_even_for_unselected_tenant(domain):
    with OwnedDatabase(migrate_schemas=False) as database:
        prepare_predecessor(database, domain)
        with database.connect(domain) as connection:
            connection.execute("SELECT set_config('aep.tenant_id','other-tenant',true)")
            now = datetime.now(UTC)
            connection.execute(
                "INSERT INTO aep.budget_allocations (tenant_id,policy_digest,window_id,recovery_id,window_start,window_end,tokens_limit,tool_calls_limit,cost_microunits_limit) VALUES ('other-tenant',%s,'window','recovery',%s,%s,100,100,100)",
                ("a" * 64, now, now + timedelta(hours=1)),
            )
        with database.connect(domain) as connection:
            runner(domain)(
                connection, ledger(database, domain), binding(database, domain)["runtime_role"]
            )
        with guarded(database, domain) as connection:
            connection.execute("SELECT set_config('aep.tenant_id','empty-tenant',true)")
            with pytest.raises(ValueError, match="domain_enrollment_unsupported_originals"):
                read_sources(connection, database, domain)


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize(
    "statement",
    [
        "DROP POLICY allocation_inventory_original ON aep.domain_records",
        "ALTER POLICY allocation_inventory_original ON aep.domain_records TO PUBLIC",
        "ALTER POLICY allocation_inventory_original ON aep.domain_records USING (true)",
        "ALTER TABLE aep.budget_requests NO FORCE ROW LEVEL SECURITY",
        "ALTER TABLE aep.domain_records ADD COLUMN omitted text",
    ],
)
def test_catalog_drift_refuses_despite_empty_visible_sources(database, domain, statement):
    with guarded(database, domain) as connection:
        connection.execute(statement)
        with pytest.raises(ValueError):
            read_sources(connection, database, domain)
    with guarded(database, domain) as connection:
        assert read_sources(connection, database, domain)[2] == 0


@pytest.mark.parametrize("domain", DOMAINS)
def test_wrong_session_and_noninheriting_runtime_membership_refuse(database, domain):
    selected = binding(database, domain)
    with database.connect(domain, runtime=True) as runtime, pytest.raises(ValueError):
        verify_migration_catalog(runtime, selected)
    with connect(database.admin_url, autocommit=True) as admin:
        try:
            admin.execute(
                sql.SQL("GRANT {} TO {} WITH INHERIT FALSE, SET TRUE").format(
                    sql.Identifier(selected["owner_role"]),
                    sql.Identifier(selected["runtime_role"]),
                )
            )
            with database.connect(domain, runtime=True) as runtime:
                runtime.execute(
                    sql.SQL("SET ROLE {}").format(sql.Identifier(selected["owner_role"]))
                )
                with pytest.raises(ValueError):
                    verify_migration_catalog(runtime, selected)
            with guarded(database, domain) as connection, pytest.raises(ValueError):
                read_sources(connection, database, domain)
        finally:
            admin.execute(
                sql.SQL("REVOKE {} FROM {}").format(
                    sql.Identifier(selected["owner_role"]),
                    sql.Identifier(selected["runtime_role"]),
                )
            )


def wait_for_block(database, blocked, blocker):
    deadline = time.monotonic() + 3
    with connect(database.admin_url, autocommit=True) as observer:
        while time.monotonic() < deadline:
            if observer.execute(
                "SELECT %s=ANY(pg_blocking_pids(%s))", (blocker, blocked)
            ).fetchone() == (True,):
                return
            time.sleep(0.01)
    pytest.fail("Declared blocker was not observed")


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("kind", ["writer", "catalog"])
@pytest.mark.parametrize("first", ["reader", "other"])
def test_source_and_catalog_arrival_orders_are_serialized(database, domain, kind, first):
    """Observe lock waits independently; every owned worker is joined before exit."""
    errors, results, pids = [], [], []
    ready = threading.Event()
    with database.connect(domain) as held:
        held.execute("SET LOCAL lock_timeout='5s'")
        held_pid = held.execute("SELECT pg_backend_pid()").fetchone()[0]
        if first == "reader":
            _enter(held, domain, IDENTITY)
            assert read_sources(held, database, domain)[2] == 0
        elif kind == "writer":
            held.execute("LOCK TABLE aep.domain_records IN ROW EXCLUSIVE MODE")
        else:
            held.execute("ALTER TABLE aep.domain_records NO FORCE ROW LEVEL SECURITY")

        def worker():
            try:
                with database.connect(domain) as connection:
                    connection.execute("SET LOCAL lock_timeout='5s'")
                    pids.append(connection.execute("SELECT pg_backend_pid()").fetchone()[0])
                    ready.set()
                    if first == "reader":
                        if kind == "writer":
                            connection.execute("UPDATE aep.domain_records SET record='{}'")
                        else:
                            connection.execute(
                                "ALTER TABLE aep.domain_records NO FORCE ROW LEVEL SECURITY"
                            )
                        connection.rollback()
                    else:
                        _enter(connection, domain, IDENTITY)
                        results.append(read_sources(connection, database, domain))
            except BaseException as error:
                errors.append(error)
                ready.set()

        thread = threading.Thread(target=worker, daemon=False)
        thread.start()
        try:
            assert ready.wait(3) and pids
            wait_for_block(database, pids[0], held_pid)
            if first == "other" and kind == "catalog":
                held.commit()  # Declared fixture drift; reader must detect it after waiting.
            else:
                if first == "other" and kind == "writer":
                    with pytest.raises(Error, match="domain_enrollment_guard_missing"):
                        held.execute("UPDATE aep.domain_records SET record='{}'")
                held.rollback()
        finally:
            held.rollback()
            thread.join(6)
            assert not thread.is_alive(), "Owned SQL worker did not terminate"
            if first == "other" and kind == "catalog":
                with database.connect(domain) as repair:
                    repair.execute("ALTER TABLE aep.domain_records FORCE ROW LEVEL SECURITY")
    if kind == "writer" and first == "reader":
        assert len(errors) == 1 and isinstance(errors[0], Error)
        assert "domain_enrollment_guard_missing" in str(errors[0])
    elif kind == "catalog" and first == "other":
        assert len(errors) == 1 and isinstance(errors[0], ValueError)
    else:
        assert not errors
        if first == "other":
            assert results and results[0][2] == 0
    with guarded(database, domain) as connection:
        assert read_sources(connection, database, domain)[2] == 0
