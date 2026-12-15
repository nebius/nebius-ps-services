"""Three-domain migration mechanics, with declared predecessor/failure fixtures."""

import importlib

import pytest
from psycopg import Error, sql
from tests.fixtures.foundation import DatabaseFixture

from ai_support.db import application_migrations
from ai_support.db.migration_inventory import application_inventory
from ai_support.domain_budgets.migration import COLUMNS
from ai_support.domain_budgets.schema import verify_schema
from ai_support.domain_budgets.transitions import FUNCTIONS, PRIMITIVES

pytestmark = pytest.mark.local_network
DOMAINS = ("application_db", "knowledge_db", "memory_db")


def ledger(database, domain):
    return sql.Identifier(
        *database.bindings[domain.removesuffix("_db")]["migration_ledger"].split(".")
    )


def rows(database, domain):
    return database.observe(
        sql.SQL("SELECT version,applied_at FROM {} ORDER BY version")
        .format(ledger(database, domain))
        .as_string(),
        domain=domain,
    )


def catalog(database, domain):
    return (
        database.observe(
            "SELECT c.relname,c.oid FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='aep' AND c.relname=ANY(%s) ORDER BY c.relname",
            (list(COLUMNS),),
            domain=domain,
        ),
        database.observe(
            "SELECT p.proname,p.oid,pg_get_functiondef(p.oid) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='aep' AND p.proname=ANY(%s) ORDER BY p.proname",
            (list(PRIMITIVES | FUNCTIONS),),
            domain=domain,
        ),
    )


def test_each_domain_atomic_rollback_replay_and_empty_privileges(monkeypatch, record_property):
    module = importlib.import_module("ai_support.domain_budgets.migration")
    driver = importlib.import_module("ai_support.db.migrate")
    originals = {
        domain: getattr(module, "migrate_" + domain.removesuffix("_db") + "_budgets")
        for domain in DOMAINS
    }
    inventory = application_inventory()
    with monkeypatch.context() as patch:
        # Explicit M56 predecessor. Later inventory units are not this historical trial.
        patch.setattr(
            application_migrations,
            "application_inventory",
            lambda: tuple(unit for unit in inventory if unit.version <= 56),
        )
        patch.setattr(driver, "migrate_knowledge_budgets", lambda *args: None)
        patch.setattr(driver, "migrate_memory_budgets", lambda *args: None)
        with DatabaseFixture() as database:
            patch.undo()
            record_property("domain_budget_migration_fixture_directory", str(database.directory))
            record_property("domain_budget_migration_database_container", database.container_id)
            for volume in database.volume_ids:
                record_property("domain_budget_migration_database_volume", volume)
            for domain in DOMAINS:
                previous = rows(database, domain)
                assert previous[-1][0] == (56 if domain == "application_db" else 1)
                assert catalog(database, domain) == ([], [])
                target = 57 if domain == "application_db" else 2
                binding = database.bindings[domain.removesuffix("_db")]

                class FailAtFinalLedger:
                    def __init__(self, connection, final_version):
                        self.connection = connection
                        self.final_version = final_version

                    def execute(self, statement, parameters=None):
                        text = (
                            statement.as_string(self.connection)
                            if isinstance(statement, sql.Composable)
                            else statement
                        )
                        if (
                            text.startswith("INSERT INTO ")
                            and "(version) VALUES (%s)" in text
                            and parameters == (self.final_version,)
                        ):
                            raise RuntimeError("declared final ledger failure")
                        return self.connection.execute(statement, parameters)

                with (
                    pytest.raises(RuntimeError, match="declared final ledger failure"),
                    database.connect(domain) as connection,
                ):
                    originals[domain](
                        FailAtFinalLedger(connection, target),
                        ledger(database, domain),
                        binding["runtime_role"],
                    )
                assert rows(database, domain) == previous
                assert catalog(database, domain) == ([], [])
                with database.connect(domain) as connection:
                    originals[domain](connection, ledger(database, domain), binding["runtime_role"])
                    verify_schema(
                        connection,
                        binding["owner_role"],
                        binding["runtime_role"],
                        allocation_migration_role=None,
                    )
                installed_rows, installed_catalog = (
                    rows(database, domain),
                    catalog(database, domain),
                )
                assert installed_rows[-1][0] == target
                for table in COLUMNS:
                    assert database.observe(
                        sql.SQL("SELECT count(*) FROM aep.{}")
                        .format(sql.Identifier(table))
                        .as_string(),
                        domain=domain,
                    ) == [(0,)]
                    with pytest.raises(Error), database.connect(domain, runtime=True) as connection:
                        connection.execute(sql.SQL("TRUNCATE aep.{}").format(sql.Identifier(table)))
                with database.connect(domain) as connection:
                    originals[domain](connection, ledger(database, domain), binding["runtime_role"])
                assert rows(database, domain) == installed_rows
                assert catalog(database, domain) == installed_catalog
            before = {
                domain: (rows(database, domain), catalog(database, domain)) for domain in DOMAINS
            }
            # Replay the declared M57 cohort, not current application acceptance.
            with monkeypatch.context() as historical:
                historical.setattr(
                    application_migrations,
                    "application_inventory",
                    lambda: tuple(unit for unit in inventory if unit.version <= 57),
                )
                driver.migrate(database.migration_urls, database.bindings)
            assert {
                domain: (rows(database, domain), catalog(database, domain)) for domain in DOMAINS
            } == before
