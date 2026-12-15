"""Unregistered create-only preparation and tamper controls; no ledger claim."""

import psycopg
import pytest
from psycopg import errors, sql
from tests.integration.backend.test_credential_connections import ObservedDatabase

from ai_support.task_context import (
    WorkingStateError,
    install_foundation_schema,
    verify_foundation_schema,
)
from ai_support.task_context.schema import TABLES
from ai_support.task_context.transitions import FUNCTIONS, signatures

pytestmark = pytest.mark.local_network


@pytest.fixture
def original_database(record_testsuite_property):
    with ObservedDatabase() as database:
        record_testsuite_property("context_migration_directory", str(database.directory))
        record_testsuite_property("context_migration_container", database.container_id)
        for volume in database.volume_ids:
            record_testsuite_property("context_migration_volume", volume)
        yield database


def retained(database):
    return {
        "ledger": database.observe(
            "SELECT to_jsonb(t) FROM aep.application_migrations t ORDER BY version"
        ),
        "roles": database.observe(
            "SELECT rolname,rolsuper,rolbypassrls,rolcreatedb,rolcreaterole,rolinherit,rolreplication,rolcanlogin FROM pg_roles ORDER BY rolname"
        ),
        "memberships": database.observe(
            "SELECT roleid,member,grantor,admin_option,inherit_option,set_option FROM pg_auth_members ORDER BY roleid,member"
        ),
        "functions": database.observe(
            "SELECT oid::regprocedure::text,prosrc,proacl,prosecdef,proconfig FROM pg_proc WHERE pronamespace='aep'::regnamespace AND proname NOT LIKE 'task_context_%%' ORDER BY oid::regprocedure::text"
        ),
        "tables": database.observe(
            "SELECT relname,relacl,relowner,relrowsecurity,relforcerowsecurity FROM pg_class WHERE relnamespace='aep'::regnamespace AND relname NOT LIKE 'task_context_%%' AND relname NOT LIKE 'task_working_%%' ORDER BY relname"
        ),
    }


def test_empty_owner_only_install_preserves_every_existing_catalog_boundary(original_database):
    database = original_database
    before = retained(database)
    with database.connect() as connection:
        connection.execute("SET LOCAL statement_timeout='20s'")
        install_foundation_schema(connection)
        verify_foundation_schema(connection)
    assert retained(database) == before
    for table in TABLES:
        assert database.observe("SELECT count(*) FROM aep." + table) == [(0,)]
    with (
        database.connect() as connection,
        pytest.raises(WorkingStateError, match="authority_unavailable"),
    ):
        install_foundation_schema(connection)
    assert retained(database) == before
    runtime = database.bindings["application"]["runtime_role"]
    for table in TABLES:
        assert database.observe(
            "SELECT has_table_privilege(%s,%s,'SELECT'),has_table_privilege(%s,%s,'INSERT'),has_table_privilege(%s,%s,'UPDATE'),has_table_privilege(%s,%s,'DELETE'),has_table_privilege(%s,%s,'TRUNCATE')",
            (runtime, "aep." + table) * 5,
        ) == [(False,) * 5]
    for signature in signatures():
        assert database.observe(
            "SELECT has_function_privilege(%s,%s,'EXECUTE')", (runtime, "aep." + signature)
        ) == [(False,)]
    with database.connect(runtime=True) as connection:
        connection.execute(
            "SELECT set_config('aep.tenant_id','copied',true),set_config('aep.project_id','copied',true),set_config('aep.principal_id','copied',true)"
        )
        for table in TABLES:
            with pytest.raises(errors.InsufficientPrivilege), connection.transaction():
                connection.execute("SELECT * FROM aep." + table)
        with pytest.raises(errors.InsufficientPrivilege), connection.transaction():
            connection.execute(
                sql.SQL("SET LOCAL ROLE {}").format(
                    sql.Identifier(database.bindings["application"]["owner_role"])
                )
            )


def test_create_only_install_outer_rollback_and_retry(original_database):
    database = original_database
    before = retained(database)
    with (
        pytest.raises(RuntimeError, match="declared outer rollback"),
        database.connect() as connection,
    ):
        install_foundation_schema(connection)
        raise RuntimeError("declared outer rollback")
    assert retained(database) == before
    assert database.observe(
        "SELECT count(*) FROM pg_class WHERE relnamespace='aep'::regnamespace AND relname=ANY(%s)",
        (list(TABLES),),
    ) == [(0,)]
    with database.connect() as connection:
        install_foundation_schema(connection)
    assert retained(database) == before


@pytest.mark.parametrize(
    "tamper",
    [
        "body",
        "acl",
        "rls",
        "column",
        "trigger",
        "trigger_timing",
        "policy",
        "constraint",
        "default",
        "index",
        "function_flag",
        "foreign_key_not_enforced",
        "not_null_renamed",
        "unknown_constraint_trigger",
    ],
)
def test_fixed_source_catalog_verifier_rejects_tampering(original_database, tamper):
    database = original_database
    with database.connect() as connection:
        install_foundation_schema(connection)
    with pytest.raises(RuntimeError, match="rollback tamper"), database.connect() as connection:
        if tamper == "body":
            connection.execute(
                "CREATE OR REPLACE FUNCTION aep.task_context_owner() RETURNS void LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS $$ BEGIN RETURN; END $$"
            )
        elif tamper == "acl":
            connection.execute("GRANT SELECT ON aep.task_context_heads TO PUBLIC")
        elif tamper == "rls":
            connection.execute("ALTER TABLE aep.task_context_heads NO FORCE ROW LEVEL SECURITY")
        elif tamper == "column":
            connection.execute("ALTER TABLE aep.task_context_heads ADD COLUMN unexpected text")
        elif tamper == "trigger":
            connection.execute(
                "ALTER TABLE aep.task_context_heads DISABLE TRIGGER task_context_head"
            )
        elif tamper == "trigger_timing":
            connection.execute(
                "DROP TRIGGER task_context_no_change ON aep.task_context_input_receipts"
            )
            connection.execute(
                "CREATE TRIGGER task_context_no_change AFTER UPDATE OR DELETE "
                "ON aep.task_context_input_receipts FOR EACH ROW "
                "EXECUTE FUNCTION aep.task_context_immutable()"
            )
        elif tamper == "policy":
            connection.execute(
                "ALTER POLICY task_context_scope ON aep.task_context_heads USING (true)"
            )
        elif tamper == "default":
            connection.execute(
                "ALTER TABLE aep.task_context_heads ALTER COLUMN principal_id SET DEFAULT 'forged'"
            )
        elif tamper == "index":
            connection.execute(
                "CREATE INDEX unexpected_context_index ON aep.task_context_heads (principal_id)"
            )
        elif tamper == "function_flag":
            connection.execute("ALTER FUNCTION aep.task_context_owner() IMMUTABLE")
        elif tamper == "foreign_key_not_enforced":
            connection.execute(
                "ALTER TABLE aep.task_context_heads ALTER CONSTRAINT task_context_heads_c2 NOT ENFORCED"
            )
        elif tamper == "not_null_renamed":
            connection.execute(
                "ALTER TABLE aep.task_context_heads RENAME CONSTRAINT "
                "task_context_heads_payload_not_null TO unexpected_not_null"
            )
        elif tamper == "unknown_constraint_trigger":
            connection.execute(
                "CREATE CONSTRAINT TRIGGER unexpected_context_complete AFTER INSERT "
                "ON aep.task_context_input_receipts DEFERRABLE INITIALLY DEFERRED "
                "FOR EACH ROW EXECUTE FUNCTION aep.task_context_complete()"
            )
        else:
            connection.execute(
                "ALTER TABLE aep.task_context_heads DROP CONSTRAINT task_context_heads_c2"
            )
        with pytest.raises(WorkingStateError, match="authority_unavailable"):
            verify_foundation_schema(connection)
        raise RuntimeError("rollback tamper")
    with database.connect() as connection:
        verify_foundation_schema(connection)
    assert database.observe(
        "SELECT count(*) FROM pg_proc WHERE pronamespace='aep'::regnamespace AND proname LIKE 'task_context_%%'"
    ) == [(len(FUNCTIONS),)]


class _CatalogFaultRollback(Exception):
    """End exactly one declared, disposable fixture-admin fault transaction."""


def _catalog_fault(connection, fault):
    # These are intentional catalog-corruption fixtures, not product workflows.
    # SQL DDL cannot express an invalid/live=false unique index or a detached
    # internal FK trigger. The administrator mutation is always rolled back.
    if fault == "not_null_unvalidated":
        connection.execute(
            "UPDATE pg_catalog.pg_constraint SET convalidated=false "
            "WHERE conrelid='aep.task_context_heads'::regclass "
            "AND conname='task_context_heads_payload_not_null'"
        )
    elif fault in ("extra_n", "extra_t"):
        connection.execute(
            "ALTER TABLE aep.task_context_heads ADD CONSTRAINT unexpected_catalog_record CHECK(true)"
        )
        if fault == "extra_n":
            connection.execute(
                "UPDATE pg_catalog.pg_constraint SET contype='n',conbin=NULL,"
                "conkey=ARRAY[(SELECT attnum FROM pg_attribute "
                "WHERE attrelid='aep.task_context_heads'::regclass AND attname='payload')]::smallint[] "
                "WHERE conrelid='aep.task_context_heads'::regclass AND conname='unexpected_catalog_record'"
            )
        else:
            connection.execute(
                "UPDATE pg_catalog.pg_constraint SET contype='t',conbin=NULL,conkey=NULL,"
                "condeferrable=true,condeferred=true,connoinherit=true "
                "WHERE conrelid='aep.task_context_heads'::regclass AND conname='unexpected_catalog_record'"
            )
    elif fault in ("completion_unvalidated", "completion_unenforced"):
        column = "convalidated" if fault == "completion_unvalidated" else "conenforced"
        connection.execute(
            sql.SQL(
                "UPDATE pg_catalog.pg_constraint SET {}=false WHERE "
                "conrelid='aep.task_context_input_receipts'::regclass "
                "AND conname='task_context_complete'"
            ).format(sql.Identifier(column))
        )
    elif fault == "completion_detached":
        connection.execute(
            "UPDATE pg_catalog.pg_trigger SET tgconstraint=0 "
            "WHERE tgrelid='aep.task_context_input_receipts'::regclass "
            "AND tgname='task_context_complete'"
        )
    elif fault.startswith("index_"):
        _, constraint, column = fault.split(":")
        assert constraint in ("task_context_heads_c0", "task_context_heads_c1")
        assert column in ("indisvalid", "indisready", "indislive")
        connection.execute(
            sql.SQL(
                "UPDATE pg_catalog.pg_index SET {}=false WHERE indexrelid=("
                "SELECT conindid FROM pg_constraint WHERE conrelid='aep.task_context_heads'::regclass "
                "AND conname=%s)"
            ).format(sql.Identifier(column)),
            (constraint,),
        )
    else:
        name = "RI_FKey_check_ins"
        if fault.startswith("fk_mode:"):
            _, mode, name = fault.split(":")
            assert mode in ("DISABLE", "ENABLE REPLICA")
            relation, trigger = connection.execute(
                "SELECT r.relname,t.tgname FROM pg_trigger t JOIN pg_constraint c ON c.oid=t.tgconstraint "
                "JOIN pg_class r ON r.oid=t.tgrelid JOIN pg_proc p ON p.oid=t.tgfoid "
                "WHERE c.conrelid='aep.task_context_input_members'::regclass "
                "AND c.conname='task_context_input_members_c1' AND p.proname=%s",
                (name,),
            ).fetchone()
            assert relation in ("task_context_input_members", "task_context_input_receipts")
            connection.execute(
                sql.SQL("ALTER TABLE {} {} TRIGGER {}").format(
                    sql.Identifier("aep", relation), sql.SQL(mode), sql.Identifier(trigger)
                )
            )
            return
        assignments = {
            "fk_wrong_relation": "tgconstrrelid=tgrelid",
            "fk_wrong_index": "tgconstrindid=0",
            "fk_wrong_function": "tgfoid=(SELECT oid FROM pg_proc WHERE pronamespace='pg_catalog'::regnamespace AND proname='RI_FKey_check_upd')",
            "fk_wrong_constraint": "tgconstraint=(SELECT oid FROM pg_constraint WHERE conrelid='aep.task_context_heads'::regclass AND conname='task_context_heads_c2')",
            "fk_wrong_deferral": "tgdeferrable=false,tginitdeferred=false",
        }
        assert fault in assignments
        connection.execute(
            "UPDATE pg_catalog.pg_trigger SET " + assignments[fault] + " WHERE oid=("
            "SELECT t.oid FROM pg_trigger t JOIN pg_constraint c ON c.oid=t.tgconstraint "
            "JOIN pg_proc p ON p.oid=t.tgfoid "
            "WHERE c.conrelid='aep.task_context_input_members'::regclass "
            "AND c.conname='task_context_input_members_c1' AND p.proname=%s)",
            (name,),
        )


def test_exact_catalog_health_rejects_each_rolled_back_fixture_fault(original_database):
    database = original_database
    with database.connect() as connection:
        install_foundation_schema(connection)
    before = retained(database)
    faults = [
        "not_null_unvalidated",
        "extra_n",
        "extra_t",
        "completion_unvalidated",
        "completion_unenforced",
        "completion_detached",
        *(
            "index_fault:" + name + ":" + field
            for name in ("task_context_heads_c0", "task_context_heads_c1")
            for field in ("indisvalid", "indisready", "indislive")
        ),
        *(
            "fk_mode:" + mode + ":" + function
            for mode in ("DISABLE", "ENABLE REPLICA")
            for function in (
                "RI_FKey_check_ins",
                "RI_FKey_check_upd",
                "RI_FKey_noaction_del",
                "RI_FKey_noaction_upd",
            )
        ),
        "fk_wrong_relation",
        "fk_wrong_index",
        "fk_wrong_function",
        "fk_wrong_constraint",
        "fk_wrong_deferral",
    ]
    binding = database.bindings["application"]
    for fault in faults:
        with (
            pytest.raises(_CatalogFaultRollback),
            psycopg.connect(database.admin_url, dbname=binding["database_name"]) as connection,
        ):
            connection.execute("SET LOCAL statement_timeout='20s'")
            _catalog_fault(connection, fault)
            # Verification itself runs as the same selected owner as the product;
            # only the explicitly declared setup mutation uses fixture admin.
            connection.execute(
                sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(binding["owner_role"]))
            )
            try:
                verify_foundation_schema(connection)
            except WorkingStateError as error:
                assert error.code == "authority_unavailable", fault
            else:
                pytest.fail("Accepted catalog fault: " + fault)
            raise _CatalogFaultRollback(fault)
        with database.connect() as connection:
            verify_foundation_schema(connection)
        assert retained(database) == before, fault
