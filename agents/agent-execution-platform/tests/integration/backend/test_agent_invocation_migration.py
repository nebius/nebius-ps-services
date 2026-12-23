"""Ordinary M68 on isolated PostgreSQL 18: historical setup is explicit fixture work."""

import hashlib
import importlib

import psycopg
import pytest
from psycopg import sql
from tests.fixtures.duty_assignments import post, protocol
from tests.fixtures.duty_policy import DutyDatabase
from tests.fixtures.installation_schema_m71 import (
    create_schema,
    synthetic_projection,
    verify_schema,
)

from ai_support.agents import invocation_migration
from ai_support.agents.invocation_predecessor_schema import verify_migration_catalog
from ai_support.db.migrate import migrate
from ai_support.db.migration_inventory import application_inventory

pytestmark = pytest.mark.local_network
LEDGER = sql.Identifier("aep", "application_migrations")


def ledger(resource):
    return resource.observe(
        "SELECT version,applied_at FROM aep.application_migrations ORDER BY version"
    )


def retained(resource):
    """Compare digests in memory; protected human originals never enter diagnostics."""
    names = (
        "agent_definitions",
        "agent_definition_heads",
        "duty_policy_originals",
        "duty_policy_heads",
        "duty_assignment_originals",
        "duty_assignment_heads",
        "principals",
        "sessions",
        "domain_enrollment_head",
        "domain_enrollment_operations",
    )
    return {
        name: hashlib.sha256(
            repr(
                resource.observe("SELECT row_to_json(r)::text FROM aep." + name + " r ORDER BY 1")
            ).encode()
        ).hexdigest()
        for name in names
    }


@pytest.fixture(scope="module")
def fresh():
    owner = DutyDatabase()

    # Historical M68 catalog/replay remains its actual original cohort.
    def historical(connection, table, binding):
        for unit in application_inventory()[:68]:
            module, name = unit.entrypoint.split(":")
            getattr(importlib.import_module(module), name)(
                connection, table, binding["runtime_role"]
            )
        verify_migration_catalog(connection, binding)

    try:
        with pytest.MonkeyPatch.context() as setup:
            setup.setattr(
                importlib.import_module("ai_support.db.migrate"), "migrate_application", historical
            )
            owner.__enter__()
        yield owner
    finally:
        owner.close()
    assert owner.container_id is None and not owner.volume_ids and owner.temporary is None


def test_fresh_ordinary_delivery_and_nonapp_versions_are_exact(fresh):
    assert [row[0] for row in ledger(fresh)] == list(range(1, 69))
    assert fresh.observe(
        "SELECT (SELECT count(*) FROM aep.agent_invocation_originals),"
        "(SELECT count(*) FROM aep.agent_invocation_heads)"
    ) == [(0, 0)]
    for domain in ("knowledge_db", "memory_db"):
        name = domain.removesuffix("_db")
        assert fresh.observe(
            "SELECT version FROM aep." + name + "_migrations ORDER BY version", domain=domain
        ) == [(1,), (2,), (3,)]
    with fresh.connect() as connection:
        verify_migration_catalog(connection, fresh.bindings["application"])
    fresh.observe_custody("ordinary-fresh-M68", application_version=68, nonapp_versions=[3, 3])


def test_populated_m67_suffix_and_both_rollback_boundaries(monkeypatch):
    resource = DutyDatabase()

    def historical(connection, table, binding):
        # Genuine historical entrypoints, not fabricated ledger rows or origins.
        for unit in application_inventory()[:67]:
            module, name = unit.entrypoint.split(":")
            getattr(importlib.import_module(module), name)(
                connection, table, binding["runtime_role"]
            )
        assert connection.execute(
            sql.SQL("SELECT version FROM {} ORDER BY version").format(table)
        ).fetchall() == [(n,) for n in range(1, 68)]

    try:
        with monkeypatch.context() as setup:
            setup.setattr(
                importlib.import_module("ai_support.db.migrate"), "migrate_application", historical
            )
            resource.__enter__()
        with protocol(resource) as trial:
            response = post(trial)
            assert response.status_code == 200
            assert resource.observe("SELECT count(*) FROM aep.duty_assignment_originals") == [(1,)]
            before, originals = ledger(resource), retained(resource)
            binding = resource.bindings["application"]
            actual_catalog = invocation_migration.verify_migration_catalog

            def reject(connection, observed):
                actual_catalog(connection, observed)
                raise ValueError("declared late catalog refusal")

            with monkeypatch.context() as fault:
                fault.setattr(invocation_migration, "verify_migration_catalog", reject)
                with resource.connect() as connection:
                    with pytest.raises(ValueError, match="declared late catalog refusal"):
                        invocation_migration.migrate_agent_invocations(
                            connection, LEDGER, binding["runtime_role"]
                        )
                    # Catching the Python refusal then committing cannot retain DDL.
                    assert connection.execute(
                        "SELECT to_regclass('aep.agent_invocation_heads')"
                    ).fetchone() == (None,)
            assert ledger(resource) == before and retained(resource) == originals
            with (
                pytest.raises(RuntimeError, match="declared caller rollback"),
                resource.connect() as connection,
            ):
                invocation_migration.migrate_agent_invocations(
                    connection, LEDGER, binding["runtime_role"]
                )
                assert connection.execute(
                    "SELECT max(version) FROM aep.application_migrations"
                ).fetchone() == (68,)
                raise RuntimeError("declared caller rollback")
            assert ledger(resource) == before and retained(resource) == originals
            assert resource.observe(
                "SELECT to_regclass('aep.agent_invocation_originals'),to_regclass('aep.agent_invocation_heads')"
            ) == [(None, None)]
            resource.observe_custody(
                "populated-M67-rollback",
                catalog_failure=True,
                caller_failure=True,
                originals_preserved=True,
            )
            calls = []
            original_import = importlib.import_module

            def record(module):
                calls.append(module)
                return original_import(module)

            with monkeypatch.context() as dispatch:
                dispatch.setattr("ai_support.db.application_migrations.import_module", record)
                migrate(resource.migration_urls, resource.bindings)
            assert calls == [
                "ai_support.agents.invocation_migration",
                "ai_support.deployment_control.c10_accounting_migration",
                "ai_support.db.resource_control_migration",
            ]
            assert ledger(resource)[:67] == before and ledger(resource)[67][0] == 68
            assert retained(resource) == originals
            assert resource.observe(
                "SELECT (SELECT count(*) FROM aep.agent_invocation_originals),(SELECT count(*) FROM aep.agent_invocation_heads)"
            ) == [(0, 0)]
            resource.observe_custody(
                "populated-M67-to-current-M70",
                originals_preserved=True,
                invocation_rows=0,
                missing_suffix_only=True,
            )
    finally:
        resource.close()
        assert (
            resource.container_id is None and not resource.volume_ids and resource.temporary is None
        )


def test_replay_verifies_without_old_or_new_ddl(fresh, monkeypatch):
    before = ledger(fresh)
    monkeypatch.setattr(
        "ai_support.db.application_migrations.import_module",
        lambda *_: pytest.fail("replayed old unit"),
    )
    monkeypatch.setattr(
        invocation_migration,
        "create_agent_invocation_schema",
        lambda *_: pytest.fail("replayed invocation DDL"),
    )
    binding = fresh.bindings["application"]
    with fresh.connect() as connection:
        connection.execute("SET TRANSACTION READ ONLY")
        verify_migration_catalog(connection, binding)
    with fresh.connect() as connection:
        invocation_migration.migrate_agent_invocations(connection, LEDGER, binding["runtime_role"])
    assert ledger(fresh) == before


@pytest.mark.parametrize(
    "statement",
    [
        "ALTER TABLE aep.agent_invocation_originals ALTER COLUMN original_bytes DROP NOT NULL",
        "ALTER TABLE aep.agent_invocation_heads ALTER COLUMN revision TYPE integer",
        "ALTER TABLE aep.agent_invocation_heads ADD COLUMN unexpected text",
        "ALTER TABLE aep.agent_invocation_originals DROP CONSTRAINT agent_invocation_canonical",
        "ALTER TABLE aep.agent_invocation_originals DROP CONSTRAINT agent_invocation_digest, ADD CONSTRAINT agent_invocation_digest CHECK(true)",
        "ALTER TABLE aep.agent_invocation_heads DROP CONSTRAINT agent_invocation_heads_pkey",
        "CREATE INDEX unexpected_invocation ON aep.agent_invocation_originals(invocation_id)",
        "DROP INDEX aep.agent_invocation_one_pending",
        "ALTER TABLE aep.agent_invocation_originals DISABLE TRIGGER agent_invocation_original_immutable",
        "ALTER TABLE aep.agent_invocation_heads ENABLE REPLICA TRIGGER agent_invocation_head_terminal",
        "ALTER TABLE aep.agent_invocation_originals DISABLE TRIGGER agent_invocation_original_final_head",
        "DROP TRIGGER agent_invocation_head_final_original ON aep.agent_invocation_heads",
        "ALTER TABLE aep.agent_definition_heads DISABLE TRIGGER agent_invocation_disabled_final",
        "ALTER TABLE aep.agent_invocation_originals DISABLE ROW LEVEL SECURITY",
        "ALTER TABLE aep.agent_invocation_heads NO FORCE ROW LEVEL SECURITY",
        "ALTER POLICY scoped ON aep.agent_invocation_heads USING(true)",
        "CREATE POLICY extra ON aep.agent_invocation_originals USING(true)",
        "ALTER FUNCTION aep.agent_invocation_original_guard() SECURITY DEFINER",
        "ALTER FUNCTION aep.agent_invocation_head_guard() SET search_path=public",
        "ALTER FUNCTION aep.agent_invocation_final_guard() PARALLEL SAFE",
        "CREATE OR REPLACE FUNCTION aep.agent_invocation_final_guard() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,aep AS $$BEGIN RETURN NEW; END$$",
        "GRANT EXECUTE ON FUNCTION aep.agent_invocation_original_guard() TO PUBLIC",
        "GRANT SELECT ON aep.agent_invocation_heads TO PUBLIC",
        "GRANT UPDATE(original_bytes) ON aep.agent_invocation_originals TO PUBLIC",
        "CREATE TABLE aep.agent_invocation_extra(id integer)",
        "CREATE FUNCTION aep.agent_invocation_extra() RETURNS integer LANGUAGE sql AS $$SELECT 1$$",
        "DROP TABLE aep.agent_invocation_heads",
        "ALTER TABLE aep.duty_policy_heads DISABLE ROW LEVEL SECURITY",
        "ALTER TABLE aep.domain_enrollment_head NO FORCE ROW LEVEL SECURITY",
    ],
)
def test_complete_catalog_refuses_actual_drift_without_repair(fresh, statement):
    before = ledger(fresh)
    with fresh.connect() as connection:
        try:
            connection.execute(statement)
            with pytest.raises((ValueError, psycopg.errors.UndefinedTable)):
                invocation_migration.migrate_agent_invocations(
                    connection, LEDGER, fresh.bindings["application"]["runtime_role"]
                )
        finally:
            connection.rollback()
    assert ledger(fresh) == before
    with fresh.connect() as connection:
        verify_migration_catalog(connection, fresh.bindings["application"])


@pytest.mark.parametrize(
    "fault", ["missing", "ahead", "duplicate_prefix", "wrong_domain", "runtime", "ledger"]
)
def test_wrong_prefix_domain_role_or_ledger_refuses_before_ddl(fresh, monkeypatch, fault):
    before = ledger(fresh)
    monkeypatch.setattr(
        invocation_migration,
        "create_agent_invocation_schema",
        lambda *_: pytest.fail("invalid authority reached DDL"),
    )
    selected_domain = "knowledge_db" if fault == "wrong_domain" else "application_db"
    with fresh.connect(selected_domain, runtime=fault == "runtime") as connection:
        try:
            if fault == "missing":
                connection.execute("DELETE FROM aep.application_migrations WHERE version=32")
            elif fault == "ahead":
                connection.execute("INSERT INTO aep.application_migrations(version) VALUES(69)")
            elif fault == "duplicate_prefix":
                connection.execute(
                    "ALTER TABLE aep.application_migrations DROP CONSTRAINT application_migrations_pkey"
                )
                connection.execute("INSERT INTO aep.application_migrations(version) VALUES(68)")
            selected_ledger = (
                sql.Identifier("aep", "duty_policy_heads") if fault == "ledger" else LEDGER
            )
            with pytest.raises((ValueError, psycopg.Error)):
                invocation_migration.migrate_agent_invocations(
                    connection, selected_ledger, fresh.bindings["application"]["runtime_role"]
                )
        finally:
            connection.rollback()
    assert ledger(fresh) == before


def test_noninheriting_runtime_membership_is_rejected(fresh):
    binding = fresh.bindings["application"]
    membership = sql.SQL("{} TO {}").format(
        sql.Identifier(binding["owner_role"]), sql.Identifier(binding["runtime_role"])
    )
    with psycopg.connect(fresh.admin_url, autocommit=True) as admin:
        try:
            admin.execute(sql.SQL("GRANT {} WITH INHERIT FALSE").format(membership))
            admin.execute(sql.SQL("GRANT {} WITH SET TRUE").format(membership))
            with fresh.connect(runtime=True) as runtime:
                runtime.execute(
                    sql.SQL("SET ROLE {}").format(sql.Identifier(binding["owner_role"]))
                )
                assert runtime.execute("SELECT current_user").fetchone() == (binding["owner_role"],)
            with fresh.connect() as connection, pytest.raises(ValueError):
                invocation_migration.migrate_agent_invocations(
                    connection, LEDGER, binding["runtime_role"]
                )
            with fresh.connect() as connection, pytest.raises(ValueError):
                verify_migration_catalog(connection, binding)
        finally:
            admin.execute(
                sql.SQL("REVOKE {} FROM {}").format(
                    sql.Identifier(binding["owner_role"]), sql.Identifier(binding["runtime_role"])
                )
            )
    with fresh.connect() as connection:
        verify_migration_catalog(connection, binding)


@pytest.mark.parametrize(
    "statement",
    [
        "GRANT SELECT ON aep.agent_invocation_heads TO {} WITH GRANT OPTION",
        "GRANT UPDATE(original_bytes) ON aep.agent_invocation_originals TO {}",
        "GRANT REFERENCES ON aep.agent_invocation_heads TO {}",
        "GRANT EXECUTE ON FUNCTION aep.agent_invocation_final_guard() TO {}",
    ],
)
def test_runtime_privilege_additions_are_rejected(fresh, statement):
    binding = fresh.bindings["application"]
    with fresh.connect() as connection:
        try:
            connection.execute(sql.SQL(statement).format(sql.Identifier(binding["runtime_role"])))
            with pytest.raises(ValueError, match="agent_invocation_schema"):
                verify_migration_catalog(connection, binding)
        finally:
            connection.rollback()


@pytest.mark.parametrize(
    "target", ["TABLE aep.agent_invocation_heads", "FUNCTION aep.agent_invocation_final_guard()"]
)
def test_invocation_object_owner_must_remain_exact(fresh, target):
    from ai_support.agents.invocation_catalog import verify_schema as verify_invocation

    binding = fresh.bindings["application"]
    # Disposable administrator setup, followed by the actual owner's catalog
    # observation. It supplies no current-session or product authority.
    with psycopg.connect(fresh.admin_url, dbname="application_db") as connection:
        try:
            connection.execute(
                sql.SQL("ALTER " + target + " OWNER TO {}").format(
                    sql.Identifier(binding["migration_role"])
                )
            )
            connection.execute(
                sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(binding["owner_role"]))
            )
            connection.execute("SET LOCAL search_path=pg_catalog")
            with pytest.raises(ValueError, match="agent_invocation_schema"):
                verify_invocation(connection, binding["runtime_role"])
        finally:
            connection.rollback()


def test_fresh_only_installation_bounds_and_catalog_are_70_20():
    # Synthetic origin checks SQL mechanics only; no signed install is claimed.
    with DutyDatabase(migrate_schemas=False) as resource:
        binding, projection = resource.bindings["application"], synthetic_projection({})
        assert (
            projection["origin"]["target_version"],
            projection["origin"]["postconditions_version"],
        ) == (70, 20)
        with resource.connect() as connection:
            create_schema(connection, binding, projection)
            verify_schema(connection, binding, projection)
            assert connection.execute(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid='aep.application_migration_checksums'::regclass AND conname='application_migration_checksums_version_check'"
            ).fetchall() == [("CHECK (((version >= 1) AND (version <= 70)))",)]
            connection.execute("ALTER TABLE aep.agent_invocation_heads NO FORCE ROW LEVEL SECURITY")
            with pytest.raises(ValueError, match="agent_invocation_schema"):
                verify_schema(connection, binding, projection)
            connection.rollback()
