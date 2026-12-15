"""M44 upgrade rejects unknown lifecycle predecessors and rolls back all DDL."""

from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from importlib import import_module
from types import SimpleNamespace
from uuid import uuid4

import pytest
from psycopg import sql
from psycopg.types.json import Jsonb
from tests.integration.backend import test_workspace_lifecycle as lifecycle
from tests.integration.backend.test_domain_enrollment_forward import OwnedDatabase

from ai_support.cloud_workspaces.lifecycle_migration import migrate_workspace_lifecycle
from ai_support.cloud_workspaces.service import CloudWorkspaces
from ai_support.contracts import ContractRegistry
from ai_support.db.migration_inventory import domain_inventory
from ai_support.db.transaction import tenant_transaction

pytestmark = pytest.mark.local_network


@contextmanager
def historical_protocol(database):
    """Explicit historical SQL data, not a fabricated login or current HTTP workflow."""
    with lifecycle.workspace_tests.fixture.ProtocolFixture(database) as result:
        result.project = uuid4().hex
        result.session = {
            "tenant_id": result.tenant,
            "principal_id": result.person,
            "expires_at": (datetime.now(UTC) + timedelta(minutes=5)).isoformat(),
            "project_permissions": {
                "permissions": [
                    "project.workspaces.read",
                    "project.workspaces.write",
                    "project.workspaces.manage",
                ]
            },
        }
        with database.connect() as db:
            lifecycle.runtime_scope(db, result)
            db.execute(
                "INSERT INTO aep.access_projects VALUES (%s,%s,%s)",
                (
                    result.tenant,
                    result.project,
                    Jsonb(
                        {
                            "tenant_id": result.tenant,
                            "application_project_id": result.project,
                            "display_name": "Historical migration fixture",
                            "status": "provisioning",
                            "revision": 1,
                            "authorization_revision": 1,
                            "creation_receipt_id": uuid4().hex,
                            "execution_binding_id": None,
                            "blocking_codes": [],
                        }
                    ),
                ),
            )
        # Current login's first missing original owner is M62. Do not install it
        # into this historical cohort or seed a session to mask its absence.
        assert database.observe("SELECT to_regclass('aep.human_identity_leases')") == [(None,)]
        yield result


def create_historical_workspace(protocol):
    """Use the unchanged content writer as declared SQL-fixture mechanics only."""
    with (
        protocol.database.connect(runtime=True) as db,
        tenant_transaction(
            db,
            tenant_id=protocol.tenant,
            principal_id=protocol.person,
            application_project_id=protocol.project,
        ),
    ):
        return CloudWorkspaces(
            db, SimpleNamespace(registry=ContractRegistry()), protocol.session, protocol.project
        ).create({"name": "Historical retained fixture"})[1]


@pytest.fixture
def protocol(database):
    with historical_protocol(database) as result:
        yield result


def prepare_historical(database, maximum):
    """Declared historical setup through actual registered units, with M49 HTTPS prerequisite."""
    assert maximum in (43, 47, 70)
    for domain in ("application_db", "knowledge_db", "memory_db"):
        binding = database.bindings[domain.removesuffix("_db")]
        ledger = sql.Identifier(*binding["migration_ledger"].split("."))
        with database.connect(domain) as db:
            db.execute("SET LOCAL search_path=pg_catalog")
            db.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended('aep.foundation.migration',0))"
            )
            db.execute("CREATE SCHEMA aep")
            db.execute("REVOKE ALL ON SCHEMA public FROM PUBLIC")
            db.execute("REVOKE ALL ON SCHEMA aep FROM PUBLIC")
            db.execute(
                sql.SQL("GRANT USAGE ON SCHEMA aep TO {}").format(
                    sql.Identifier(binding["runtime_role"])
                )
            )
            db.execute(
                sql.SQL(
                    "CREATE TABLE {} (version integer PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
                ).format(ledger)
            )
            units = domain_inventory(domain)
            selected = [
                unit
                for unit in units
                if domain != "application_db" or unit.version <= maximum or unit.version == 49
            ]
            for unit in selected:
                module, name = unit.entrypoint.split(":")
                getattr(import_module(module), name)(db, ledger, binding["runtime_role"])


def migrate_component(database, call, wrapper=None):
    with database.connect() as db:
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended('aep.foundation.migration',0))")
        call(
            db if wrapper is None else wrapper(db),
            sql.Identifier("aep", "application_migrations"),
            database.bindings["application"]["runtime_role"],
        )


@pytest.fixture
def database():
    with OwnedDatabase(migrate_schemas=False) as result:
        prepare_historical(result, 43)
        yield result


def snapshot(database):
    return {
        "heads": database.observe(
            "SELECT row_to_json(r) FROM aep.cloud_workspaces r ORDER BY row_to_json(r)::text"
        ),
        "selection": database.observe(
            "SELECT row_to_json(r) FROM aep.workspace_capability_selections r ORDER BY row_to_json(r)::text"
        ),
        "ledger": database.observe(
            "SELECT version FROM aep.application_migrations ORDER BY version"
        ),
        "rls": database.observe(
            "SELECT relrowsecurity,relforcerowsecurity FROM pg_class WHERE oid='aep.cloud_workspaces'::regclass"
        ),
    }


@pytest.mark.parametrize("fault", [False, True])
def test_populated_upgrade_preserves_metadata_and_failed_ddl_rolls_back(
    protocol, database, monkeypatch, fault
):
    create_historical_workspace(protocol)
    before = snapshot(database)
    assert before["ledger"][-2:] == [(43,), (49,)]

    class Fault:
        def __init__(self, db):
            self.db = db

        def execute(self, statement, *args):
            text = (
                statement.as_string(self.db) if isinstance(statement, sql.Composable) else statement
            )
            if 'INSERT INTO "aep"."application_migrations"(version) VALUES(44)' in text:
                raise RuntimeError("Declared migration44 fault")
            return self.db.execute(statement, *args)

    if fault:
        with pytest.raises(RuntimeError, match="Declared migration44 fault"):
            migrate_component(database, migrate_workspace_lifecycle, Fault)
        assert snapshot(database) == before
        assert database.observe("SELECT to_regclass('aep.workspace_suspensions')") == [(None,)]
    migrate_component(database, migrate_workspace_lifecycle)
    migrate_component(database, migrate_workspace_lifecycle)
    after = snapshot(database)
    assert after["ledger"] == sorted([*before["ledger"], (44,)])
    assert {key: value for key, value in after.items() if key != "ledger"} == {
        key: value for key, value in before.items() if key != "ledger"
    }


def test_unrecognized_predecessor_fails_closed_in_other_tenant(protocol, database, monkeypatch):
    create_historical_workspace(protocol)
    with database.connect() as db:
        lifecycle.runtime_scope(db, protocol)
        db.execute("ALTER TABLE aep.cloud_workspaces DISABLE TRIGGER workspace_only_head")
        db.execute(
            "UPDATE aep.cloud_workspaces SET record=jsonb_set(record,'{state}','\"archived\"'::jsonb) WHERE tenant_id=%s",
            (protocol.tenant,),
        )
        db.execute("ALTER TABLE aep.cloud_workspaces ENABLE TRIGGER workspace_only_head")
    before = snapshot(database)
    with pytest.raises(ValueError, match="unrecognized lifecycle"):
        migrate_component(database, migrate_workspace_lifecycle)
    assert snapshot(database) == before
    assert database.observe("SELECT to_regclass('aep.workspace_suspensions')") == [(None,)]
