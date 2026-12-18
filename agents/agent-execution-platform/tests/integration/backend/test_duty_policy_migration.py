"""Ordinary M64 upgrade, exact policy catalogs and current SQL installation."""

import psycopg
import pytest
from psycopg import sql
from tests.fixtures.duty_policy import DutyDatabase, body, post, protocol
from tests.unit.test_model_defaults import update

from ai_support.agents import duty_policy_migration as migration
from ai_support.agents.duty_policy_catalog import verify_schema
from ai_support.db.migrate import migrate

pytestmark = pytest.mark.local_network
LEDGER = sql.Identifier("aep", "application_migrations")


@pytest.fixture(scope="module")
def database():
    with DutyDatabase() as result:
        yield result


def ledger(database):
    return database.observe(
        "SELECT version,applied_at FROM aep.application_migrations ORDER BY version"
    )


def test_current_ordinary_m64_is_empty_and_replay_preserves_every_ledger_row(database):
    before = ledger(database)
    assert [row[0] for row in before] == list(range(1, 65))
    assert database.observe("SELECT count(*) FROM aep.duty_policy_originals") == [(0,)]
    assert database.observe("SELECT count(*) FROM aep.duty_policy_heads") == [(0,)]
    migrate(database.migration_urls, database.bindings)
    assert ledger(database) == before
    with database.connect() as connection:
        verify_schema(connection, database.bindings["application"]["runtime_role"])


def test_populated_real_m63_upgrade_rolls_back_then_preserves_defaults_and_allows_policy(
    monkeypatch,
):
    with DutyDatabase(migrate_schemas=False) as database:
        # Explicit predecessor fixture preparation executes the actual M1-M63
        # owners. The M64 owner is restored before every trial operation below.
        with monkeypatch.context() as predecessor:
            predecessor.setattr(migration, "migrate_duty_policy", lambda *_: None)
            migrate(database.migration_urls, database.bindings)
        before = ledger(database)
        assert [row[0] for row in before] == list(range(1, 64))
        assert database.observe("SELECT to_regclass('aep.duty_policy_originals')") == [(None,)]
        with protocol(database) as trial:
            # Authorization fixture setup precedes the genuine defaults request.
            with database.connect() as connection:
                connection.execute("SELECT set_config('aep.tenant_id',%s,true)", (trial.tenant,))
                connection.execute(
                    "INSERT INTO aep.role_assignments VALUES (%s,'m64-defaults',%s,'model-administrator',%s,1)",
                    (trial.tenant, trial.group, trial.project),
                )
            trial.session = trial.client.get(
                "/v1/session", params={"application_project_id": trial.project}
            ).json()
            route = f"/v1/tenants/{trial.tenant}/projects/{trial.project}/agent-defaults"
            response = trial.client.post(route, json=update(), headers=trial.headers(trial.session))
            assert response.status_code == 200, response.status_code
            originals = database.observe(
                "SELECT record_bytes,record_sha256 FROM aep.project_agent_default_revisions "
                "ORDER BY tenant_id,application_project_id,revision"
            )
            assert len(originals) == 1
            with monkeypatch.context() as failure:

                def reject_catalog(*_):
                    raise ValueError("declared M64 postcondition failure")

                failure.setattr(migration, "verify_schema", reject_catalog)
                with pytest.raises(ValueError, match="declared M64 postcondition failure"):
                    migrate(database.migration_urls, database.bindings)
            assert ledger(database) == before
            assert database.observe("SELECT to_regclass('aep.duty_policy_originals')") == [(None,)]
            assert database.observe(
                "SELECT to_regprocedure('aep.duty_policy_original_guard()')"
            ) == [(None,)]
            migrate(database.migration_urls, database.bindings)
            after = ledger(database)
            assert after[:63] == before and after[63][0] == 64 and len(after) == 64
            assert database.observe("SELECT count(*) FROM aep.duty_policy_originals") == [(0,)]
            assert database.observe("SELECT count(*) FROM aep.duty_policy_heads") == [(0,)]
            assert (
                database.observe(
                    "SELECT record_bytes,record_sha256 FROM aep.project_agent_default_revisions "
                    "ORDER BY tenant_id,application_project_id,revision"
                )
                == originals
            )
            assert trial.client.get(route).json() == response.json()
            assert post(trial).status_code == 200
            assert post(trial, body("withdraw")).status_code == 200
            assert trial.client.get(trial.base).json()["current_state"] == "withdrawn"
            migrate(database.migration_urls, database.bindings)
            assert ledger(database) == after
            assert database.observe("SELECT count(*) FROM aep.duty_policy_originals") == [(2,)]


FAULTS = (
    "owner",
    "rls",
    "force_rls",
    "policy_extra",
    "policy_scope",
    "policy_roles",
    "runtime_delete",
    "runtime_update",
    "runtime_column",
    "public_grant",
    "column_extra",
    "column_nullable",
    "column_default",
    "canonical_missing",
    "canonical_weakened",
    "canonical_unvalidated",
    "foreign_missing",
    "primary_missing",
    "index_extra",
    "function_body",
    "function_owner",
    "function_config",
    "function_definer",
    "function_grant",
    "function_extra",
    "trigger_disabled",
    "trigger_replica",
    "trigger_missing",
    "trigger_crosswired",
    "trigger_conditional",
    "trigger_not_deferred",
    "trigger_extra",
    "foreign_child_disabled",
    "foreign_parent_disabled",
    "foreign_child_replica",
    "foreign_parent_replica",
)


def damage(connection, fault, runtime):
    table = "aep.duty_policy_originals"
    if fault == "owner":
        connection.execute(
            sql.SQL("ALTER TABLE {} OWNER TO {}").format(sql.SQL(table), sql.Identifier(runtime))
        )
    elif fault in {"rls", "force_rls"}:
        connection.execute(
            sql.SQL(
                "ALTER TABLE {} "
                + (
                    "DISABLE ROW LEVEL SECURITY"
                    if fault == "rls"
                    else "NO FORCE ROW LEVEL SECURITY"
                )
            ).format(sql.SQL(table))
        )
    elif fault == "policy_extra":
        connection.execute("CREATE POLICY extra ON aep.duty_policy_originals USING(true)")
    elif fault == "policy_scope":
        connection.execute("ALTER POLICY scoped ON aep.duty_policy_originals USING(true)")
    elif fault == "policy_roles":
        connection.execute(
            sql.SQL("ALTER POLICY scoped ON aep.duty_policy_originals TO {}").format(
                sql.Identifier(runtime)
            )
        )
    elif fault.startswith("runtime_") or fault == "public_grant":
        permission = {
            "runtime_delete": "DELETE",
            "runtime_update": "UPDATE",
            "runtime_column": "UPDATE(record)",
            "public_grant": "SELECT",
        }[fault]
        role = sql.SQL("PUBLIC") if fault == "public_grant" else sql.Identifier(runtime)
        connection.execute(
            sql.SQL("GRANT " + permission + " ON aep.duty_policy_originals TO {}").format(role)
        )
    elif fault == "column_extra":
        connection.execute("ALTER TABLE aep.duty_policy_originals ADD COLUMN extra text")
    elif fault == "column_nullable":
        connection.execute(
            "ALTER TABLE aep.duty_policy_originals ALTER COLUMN recorded_at DROP NOT NULL"
        )
    elif fault == "column_default":
        connection.execute(
            "ALTER TABLE aep.duty_policy_originals ALTER COLUMN publication_revision SET DEFAULT 2"
        )
    elif fault.startswith("canonical_"):
        definition = connection.execute(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid='aep.duty_policy_originals'::regclass AND conname='duty_policy_original_canonical'"
        ).fetchone()[0]
        connection.execute(
            "ALTER TABLE aep.duty_policy_originals DROP CONSTRAINT duty_policy_original_canonical"
        )
        if fault != "canonical_missing":
            definition = (
                "CHECK(true)" if fault == "canonical_weakened" else definition + " NOT VALID"
            )
            connection.execute(
                sql.SQL(
                    "ALTER TABLE aep.duty_policy_originals ADD CONSTRAINT duty_policy_original_canonical "
                    + definition
                )
            )
    elif fault in {"foreign_missing", "primary_missing"}:
        kind = "f" if fault == "foreign_missing" else "p"
        constraint = connection.execute(
            "SELECT conname FROM pg_constraint WHERE conrelid='aep.duty_policy_originals'::regclass AND contype=%s ORDER BY conname LIMIT 1",
            (kind,),
        ).fetchone()[0]
        connection.execute(
            sql.SQL("ALTER TABLE aep.duty_policy_originals DROP CONSTRAINT {} CASCADE").format(
                sql.Identifier(constraint)
            )
        )
    elif fault == "index_extra":
        connection.execute(
            "CREATE INDEX duty_policy_extra ON aep.duty_policy_originals(recorded_at)"
        )
    elif fault == "function_body":
        connection.execute(
            "CREATE OR REPLACE FUNCTION aep.duty_policy_head_guard() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,aep AS $$ BEGIN RETURN NEW; END $$"
        )
    elif fault == "function_owner":
        connection.execute(
            sql.SQL("ALTER FUNCTION aep.duty_policy_head_guard() OWNER TO {}").format(
                sql.Identifier(runtime)
            )
        )
    elif fault == "function_config":
        connection.execute("ALTER FUNCTION aep.duty_policy_head_guard() SET search_path=public")
    elif fault == "function_definer":
        connection.execute("ALTER FUNCTION aep.duty_policy_head_guard() SECURITY DEFINER")
    elif fault == "function_grant":
        connection.execute("GRANT EXECUTE ON FUNCTION aep.duty_policy_head_guard() TO PUBLIC")
    elif fault == "function_extra":
        connection.execute(
            "CREATE FUNCTION aep.duty_policy_extra() RETURNS int LANGUAGE sql AS 'SELECT 1'"
        )
    elif fault in {"trigger_disabled", "trigger_replica"}:
        mode = "DISABLE" if fault == "trigger_disabled" else "ENABLE REPLICA"
        connection.execute(
            sql.SQL(
                "ALTER TABLE aep.duty_policy_heads " + mode + " TRIGGER duty_policy_head_monotonic"
            )
        )
    elif fault in {"trigger_missing", "trigger_crosswired", "trigger_conditional"}:
        connection.execute("DROP TRIGGER duty_policy_head_monotonic ON aep.duty_policy_heads")
        if fault != "trigger_missing":
            function = (
                "duty_policy_original_guard"
                if fault == "trigger_crosswired"
                else "duty_policy_head_guard"
            )
            when = " WHEN(false)" if fault == "trigger_conditional" else ""
            connection.execute(
                sql.SQL(
                    "CREATE TRIGGER duty_policy_head_monotonic BEFORE INSERT OR UPDATE OR DELETE ON aep.duty_policy_heads FOR EACH ROW"
                    + when
                    + " EXECUTE FUNCTION aep."
                    + function
                    + "()"
                )
            )
    elif fault == "trigger_not_deferred":
        connection.execute(
            "DROP TRIGGER duty_policy_original_final_head ON aep.duty_policy_originals"
        )
        connection.execute(
            "CREATE TRIGGER duty_policy_original_final_head AFTER INSERT ON aep.duty_policy_originals FOR EACH ROW EXECUTE FUNCTION aep.duty_policy_final_head_guard()"
        )
    elif fault == "trigger_extra":
        connection.execute(
            "CREATE TRIGGER extra AFTER INSERT ON aep.duty_policy_heads FOR EACH ROW EXECUTE FUNCTION aep.duty_policy_final_head_guard()"
        )
    else:
        parent = "parent" in fault
        row = connection.execute(
            "SELECT r.relname,t.tgname FROM pg_constraint c JOIN pg_trigger t ON t.tgconstraint=c.oid JOIN pg_class r ON r.oid=t.tgrelid WHERE c.conrelid='aep.duty_policy_originals'::regclass AND c.confrelid='aep.access_projects'::regclass AND t.tgrelid="
            + ("c.confrelid" if parent else "c.conrelid")
            + " ORDER BY t.tgname LIMIT 1"
        ).fetchone()
        mode = "DISABLE" if fault.endswith("disabled") else "ENABLE REPLICA"
        connection.execute(
            sql.SQL("ALTER TABLE {} " + mode + " TRIGGER {}").format(
                sql.Identifier("aep", row[0]), sql.Identifier(row[1])
            )
        )


@pytest.mark.parametrize("fault", FAULTS)
def test_exact_catalog_and_migration_replay_refuse_authority_drift(database, fault):
    binding = database.bindings["application"]
    # Each injected fault rolls back. The schema owner verifies before/after;
    # fixture superuser access is limited to these declared catalog mutations.
    with psycopg.connect(database.admin_url, dbname=binding["database_name"]) as connection:
        connection.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(binding["owner_role"])))
        verify_schema(connection, binding["runtime_role"])
        with connection.transaction(force_rollback=True):
            connection.execute("RESET ROLE")
            damage(connection, fault, binding["runtime_role"])
            connection.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(binding["owner_role"])))
            with pytest.raises(ValueError, match="^duty_policy_schema$"):
                verify_schema(connection, binding["runtime_role"])
            with pytest.raises(ValueError, match="^duty_policy_schema$"):
                migration.migrate_duty_policy(connection, LEDGER, binding["runtime_role"])
        verify_schema(connection, binding["runtime_role"])
