"""Disposable PostgreSQL SQL mechanics; never signed installation or enrollment proof."""

import json
import os
from importlib import import_module
from pathlib import Path

import pytest
from psycopg import Error, connect, sql
from tests.fixtures.foundation import DatabaseFixture
from tests.fixtures.installation_schema_m71 import verify_application_catalog

from ai_support.db.application_migrations import migrate_application
from ai_support.db.domain_migrations import migrate_domain
from ai_support.db.migration_inventory import domain_inventory
from ai_support.db.resource_control_migration import migrate_resource_control
from ai_support.domain_budgets import enrollment_forward as forward
from ai_support.domain_budgets.enrollment_guard import _enter, _source_names
from ai_support.domain_budgets.enrollment_predecessor_schema import verify_migration_catalog

pytestmark = pytest.mark.local_network
DOMAINS = ("application_db", "knowledge_db", "memory_db")
IDENTITY = {
    "deployment_id": "fixture",
    "environment_id": "fixture",
    "recovery_generation": "fixture",
}


class OwnedDatabase(DatabaseFixture):
    def close(self):
        record = {
            "classification": "disposable_sql_mechanics",
            "owner": self.owner,
            "container": self.container_id,
            "volumes": list(self.volume_ids),
            "directory": str(self.directory) if hasattr(self, "directory") else None,
        }
        super().close()
        record["cleanup_verified"] = (
            self.container_id is None and not self.volume_ids and self.temporary is None
        )
        evidence = os.environ.get("AEP_SERVICE_STORAGE_EVIDENCE")
        if evidence:
            with Path(evidence).open("a") as stream:
                stream.write(json.dumps(record, sort_keys=True) + "\n")


@pytest.fixture(scope="module")
def database():
    with OwnedDatabase() as database:
        yield database


def binding(database, domain):
    return database.bindings[domain.removesuffix("_db")]


def runner(domain):
    return getattr(forward, "migrate_" + domain.removesuffix("_db") + "_enrollment")


def current_runner(domain):
    return migrate_resource_control if domain == "application_db" else runner(domain)


def current_catalog(connection, selected):
    verifier = (
        verify_application_catalog
        if selected["database_name"] == "application_db"
        else verify_migration_catalog
    )
    verifier(connection, selected)


def ledger(database, domain):
    return sql.Identifier(*binding(database, domain)["migration_ledger"].split("."))


def snapshot(database, domain):
    return database.observe(
        sql.SQL("SELECT version,applied_at FROM {} ORDER BY version")
        .format(ledger(database, domain))
        .as_string(),
        domain=domain,
    )


@pytest.mark.parametrize("domain", DOMAINS)
def test_ordinary_fresh_suffix_and_replay_do_not_reexecute_ddl(database, domain):
    expected = 70 if domain == "application_db" else 3
    before = snapshot(database, domain)
    assert [row[0] for row in before] == list(range(1, expected + 1))
    with database.connect(domain) as connection:
        selected = binding(database, domain)
        current_runner(domain)(connection, ledger(database, domain), selected["runtime_role"])
        (migrate_application if domain == "application_db" else migrate_domain)(
            connection, ledger(database, domain), selected
        )
        current_catalog(connection, selected)
    assert snapshot(database, domain) == before


@pytest.mark.parametrize("domain", ["knowledge_db", "memory_db"])
@pytest.mark.parametrize("entrypoint", ["catalog", "dispatcher"])
def test_nonapp_replay_rejects_noninheriting_runtime_membership(database, domain, entrypoint):
    selected = binding(database, domain)
    before = snapshot(database, domain)
    membership = sql.SQL("{} TO {}").format(
        sql.Identifier(selected["owner_role"]), sql.Identifier(selected["runtime_role"])
    )
    with connect(database.admin_url, autocommit=True) as admin:
        try:
            admin.execute(sql.SQL("GRANT {} WITH INHERIT FALSE").format(membership))
            admin.execute(sql.SQL("GRANT {} WITH SET TRUE").format(membership))
            assert admin.execute(
                "SELECT inherit_option,set_option FROM pg_auth_members "
                "WHERE roleid=to_regrole(%s) AND member=to_regrole(%s)",
                (selected["owner_role"], selected["runtime_role"]),
            ).fetchall() == [(False, True)]
            with database.connect(domain, runtime=True) as runtime:
                runtime.execute(
                    sql.SQL("SET ROLE {}").format(sql.Identifier(selected["owner_role"]))
                )
                assert runtime.execute("SELECT current_user").fetchone() == (
                    selected["owner_role"],
                )
            with database.connect(domain) as connection, pytest.raises(ValueError):
                if entrypoint == "catalog":
                    current_catalog(connection, selected)
                else:
                    migrate_domain(connection, ledger(database, domain), selected)
        finally:
            admin.execute(
                sql.SQL("REVOKE {} FROM {}").format(
                    sql.Identifier(selected["owner_role"]),
                    sql.Identifier(selected["runtime_role"]),
                )
            )
    assert snapshot(database, domain) == before
    with database.connect(domain) as connection:
        current_catalog(connection, selected)


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize(
    "statement",
    [
        "ALTER TABLE aep.domain_enrollment_head NO FORCE ROW LEVEL SECURITY",
        "ALTER TABLE aep.domain_enrollment_head ALTER COLUMN record DROP NOT NULL",
        "ALTER TABLE aep.domain_enrollment_tail DROP CONSTRAINT domain_enrollment_tail_pk",
        "DROP TRIGGER enrollment_guard ON aep.budget_requests",
        "ALTER FUNCTION aep.enrollment_assert_guard() SECURITY DEFINER",
        "ALTER FUNCTION aep.budget_lock(text,text,text) SET search_path TO public",
        "DROP POLICY allocation_inventory_original ON aep.budget_requests",
    ],
)
def test_complete_catalog_refuses_tampering_on_replay(database, domain, statement):
    before = snapshot(database, domain)
    with database.connect(domain) as connection:
        try:
            connection.execute(statement)
            with pytest.raises(ValueError):
                current_runner(domain)(
                    connection, ledger(database, domain), binding(database, domain)["runtime_role"]
                )
        finally:
            connection.rollback()
    assert snapshot(database, domain) == before
    with database.connect(domain) as connection:
        current_catalog(connection, binding(database, domain))


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize(
    "fault",
    ["wrong_domain", "same_runtime", "wrong_current_role", "missing_prefix", "unknown_suffix"],
)
def test_entrypoint_refuses_identity_or_ledger_mismatch_without_ddl(database, domain, fault):
    before = snapshot(database, domain)
    with database.connect(domain) as connection:
        selected = binding(database, domain)
        call, runtime = current_runner(domain), selected["runtime_role"]
        if fault == "wrong_domain":
            call = current_runner("knowledge_db" if domain != "knowledge_db" else "memory_db")
        elif fault == "same_runtime":
            runtime = selected["owner_role"]
        elif fault == "wrong_current_role":
            connection.execute("RESET ROLE")
        elif fault == "missing_prefix":
            connection.execute(
                sql.SQL("DELETE FROM {} WHERE version=1").format(ledger(database, domain))
            )
        else:
            connection.execute(
                sql.SQL("INSERT INTO {}(version) VALUES (999)").format(ledger(database, domain))
            )
        try:
            with pytest.raises(ValueError):
                call(connection, ledger(database, domain), runtime)
        finally:
            connection.rollback()
    assert snapshot(database, domain) == before


def prepare_predecessor(database, domain):
    """Declared setup through exact historical units, outside the suffix trial."""
    selected = binding(database, domain)
    with database.connect(domain) as connection:
        connection.execute("CREATE SCHEMA aep")
        connection.execute("REVOKE ALL ON SCHEMA aep FROM PUBLIC")
        connection.execute(
            sql.SQL("GRANT USAGE ON SCHEMA aep TO {}").format(
                sql.Identifier(selected["runtime_role"])
            )
        )
        connection.execute(
            sql.SQL(
                "CREATE TABLE {} (version integer PRIMARY KEY,applied_at timestamptz NOT NULL DEFAULT now())"
            ).format(ledger(database, domain))
        )
        # Fixed historical predecessors: application M66 and nonapplication M2.
        # Selecting latest-minus-one would silently advance this old trial.
        predecessor = 66 if domain == "application_db" else 2
        units = domain_inventory(domain)[:predecessor]
        assert [unit.version for unit in units] == list(range(1, predecessor + 1))
        for unit in units:
            module, name = unit.entrypoint.split(":")
            getattr(import_module(module), name)(
                connection, ledger(database, domain), selected["runtime_role"]
            )


@pytest.mark.parametrize("domain", ["knowledge_db", "memory_db"])
def test_nonapp_populated_prefix_visibility_scopes_and_guard_refusal(domain):
    with OwnedDatabase(migrate_schemas=False) as database:
        prepare_predecessor(database, domain)
        selected = binding(database, domain)
        with database.connect(domain, runtime=True) as connection:
            for tenant, project in (("tenant-a", "project-a"), ("tenant-b", "project-b")):
                connection.execute(
                    "SELECT set_config('aep.tenant_id',%s,true),set_config('aep.project_id',%s,true)",
                    (tenant, project),
                )
                connection.execute(
                    "INSERT INTO aep.domain_records VALUES (%s,%s,'record','{}')", (tenant, project)
                )
        before = snapshot(database, domain)
        with database.connect(domain) as connection:
            assert connection.execute("SELECT count(*) FROM aep.domain_records").fetchone() == (0,)
            runner(domain)(connection, ledger(database, domain), selected["runtime_role"])
            assert connection.execute("SELECT count(*) FROM aep.domain_records").fetchone() == (2,)
        assert snapshot(database, domain)[:-1] == before
        with database.connect(domain, runtime=True) as connection:
            assert connection.execute("SELECT count(*) FROM aep.domain_records").fetchone() == (0,)
            connection.execute(
                "SELECT set_config('aep.tenant_id','tenant-a',true),set_config('aep.project_id','project-a',true)"
            )
            assert connection.execute("SELECT count(*) FROM aep.domain_records").fetchone() == (1,)
            with pytest.raises(Error, match="domain_enrollment_guard_missing"):
                connection.execute("UPDATE aep.domain_records SET record='{}'")
        with database.connect(domain) as connection:
            _enter(connection, domain, IDENTITY)
            rows = connection.execute(
                "SELECT c.oid::regclass::text FROM pg_locks l JOIN pg_class c ON c.oid=l.relation WHERE l.pid=pg_backend_pid() AND l.mode='ShareLock' AND l.granted"
            ).fetchall()
            assert set(_source_names(domain)) <= {row[0] for row in rows}
            with pytest.raises(Error, match="domain_enrollment_source_owner_unavailable"):
                connection.execute("UPDATE aep.domain_records SET record='{}'")


@pytest.mark.parametrize("domain", DOMAINS)
def test_current_installation_projection_sql_mechanics(domain):
    """Synthetic projection tests catalog/custody SQL only, never original authority."""
    from tests.fixtures import installation_schema_m71 as installation_schema
    from tests.fixtures.installation_schema_m71 import synthetic_projection

    from ai_support.db import domain_installation_schema

    with OwnedDatabase(migrate_schemas=False) as database:
        selected = binding(database, domain)
        projection = synthetic_projection({} if domain == "application_db" else {"domain": domain})
        module = installation_schema if domain == "application_db" else domain_installation_schema
        with database.connect(domain) as connection:
            module.create_schema(connection, selected, projection)
        with database.connect(domain) as connection:
            module.verify_schema(connection, selected, projection)


@pytest.mark.parametrize("entrypoint", ["catalog", "installation"])
def test_application_custody_rejects_noninheriting_runtime_membership(entrypoint):
    """Synthetic original custody tests catalog rejection, not signed authority."""
    from tests.fixtures import installation_schema_m71 as installation_schema
    from tests.fixtures.installation_schema_m71 import synthetic_projection

    with OwnedDatabase(migrate_schemas=False) as database:
        selected = binding(database, "application_db")
        projection = synthetic_projection({})
        with database.connect() as connection:
            installation_schema.create_schema(connection, selected, projection)

        def observe(connection):
            if entrypoint == "catalog":
                verify_application_catalog(connection, selected)
            else:
                installation_schema.verify_schema(connection, selected, projection)

        with database.connect() as connection:
            observe(connection)
        before = snapshot(database, "application_db")
        membership = sql.SQL("{} TO {}").format(
            sql.Identifier(selected["owner_role"]), sql.Identifier(selected["runtime_role"])
        )
        with connect(database.admin_url, autocommit=True) as admin:
            try:
                admin.execute(sql.SQL("GRANT {} WITH INHERIT FALSE").format(membership))
                admin.execute(sql.SQL("GRANT {} WITH SET TRUE").format(membership))
                assert admin.execute(
                    "SELECT inherit_option,set_option FROM pg_auth_members "
                    "WHERE roleid=to_regrole(%s) AND member=to_regrole(%s)",
                    (selected["owner_role"], selected["runtime_role"]),
                ).fetchall() == [(False, True)]
                with database.connect(runtime=True) as runtime:
                    runtime.execute(
                        sql.SQL("SET ROLE {}").format(sql.Identifier(selected["owner_role"]))
                    )
                    assert runtime.execute("SELECT current_user").fetchone() == (
                        selected["owner_role"],
                    )
                with database.connect() as connection, pytest.raises(ValueError):
                    observe(connection)
            finally:
                admin.execute(
                    sql.SQL("REVOKE {} FROM {}").format(
                        sql.Identifier(selected["owner_role"]),
                        sql.Identifier(selected["runtime_role"]),
                    )
                )
        assert snapshot(database, "application_db") == before
        with database.connect() as connection:
            observe(connection)


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("failure", ["catalog_before_append", "caller_rollback_after_append"])
def test_forward_suffix_is_atomic_with_its_existing_transaction(domain, failure):
    with OwnedDatabase(migrate_schemas=False) as database:
        prepare_predecessor(database, domain)
        before = snapshot(database, domain)
        selected = binding(database, domain)
        with database.connect(domain) as connection:
            try:
                if failure == "catalog_before_append":
                    connection.execute(
                        "ALTER TABLE aep.budget_requests NO FORCE ROW LEVEL SECURITY"
                    )
                    with pytest.raises(ValueError):
                        runner(domain)(
                            connection, ledger(database, domain), selected["runtime_role"]
                        )
                    # Complete catalog validation failed before any version publication.
                    assert (
                        connection.execute(
                            sql.SQL("SELECT version,applied_at FROM {} ORDER BY version").format(
                                ledger(database, domain)
                            )
                        ).fetchall()
                        == before
                    )
                else:
                    runner(domain)(connection, ledger(database, domain), selected["runtime_role"])
                    assert connection.execute(
                        sql.SQL("SELECT count(*) FROM {}").format(ledger(database, domain))
                    ).fetchone() == (len(before) + 1,)
            finally:
                connection.rollback()
        assert snapshot(database, domain) == before
        assert database.observe(
            "SELECT to_regclass('aep.domain_enrollment_head')", domain=domain
        ) == [(None,)]
        # A new transaction starts from the same genuine historical SQL prefix.
        with database.connect(domain) as connection:
            runner(domain)(connection, ledger(database, domain), selected["runtime_role"])
        assert snapshot(database, domain)[:-1] == before


@pytest.mark.parametrize("domain", ["knowledge_db", "memory_db"])
@pytest.mark.parametrize(
    "mutation",
    [
        "DROP POLICY allocation_inventory_original ON aep.domain_records",
        "ALTER POLICY allocation_inventory_original ON aep.domain_records TO PUBLIC",
        "ALTER POLICY scoped ON aep.domain_records USING (true)",
        "ALTER TABLE aep.domain_records ALTER COLUMN record DROP NOT NULL",
        "DROP TRIGGER enrollment_guard ON aep.domain_records",
    ],
)
def test_nonapp_complete_catalog_rejects_domain_records_drift(database, domain, mutation):
    with database.connect(domain) as connection:
        try:
            connection.execute(mutation)
            with pytest.raises(ValueError):
                runner(domain)(
                    connection, ledger(database, domain), binding(database, domain)["runtime_role"]
                )
        finally:
            connection.rollback()
