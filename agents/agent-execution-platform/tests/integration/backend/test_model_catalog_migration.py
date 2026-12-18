"""M52 upgrades preserve an original staged credential; late failure rolls back."""

import importlib

import pytest
from psycopg.errors import RaiseException
from tests.fixtures.lifecycle_identity import remove_lifecycle_material as remove_lifecycle_material
from tests.integration.backend.test_credential_connections import ObservedDatabase
from tests.integration.backend.test_model_catalog_admission import check
from tests.integration.backend.test_model_catalog_admission import trial as trial
from tests.integration.backend.test_model_connection_drafts import protocol as protocol
from tests.integration.migration_support import migration_module

pytestmark = pytest.mark.local_network
owner = importlib.import_module("ai_support.db.migrate")


@pytest.fixture
def database(monkeypatch, record_testsuite_property):
    # M53 stays excluded while the inner context restores the M52 under test.
    monkeypatch.setattr(
        migration_module("migrate_original_database"), "migrate_original_database", lambda *_: None
    )
    with monkeypatch.context() as patch:
        patch.setattr(
            migration_module("migrate_model_catalog_checks"),
            "migrate_model_catalog_checks",
            lambda *_: None,
        )
        result = ObservedDatabase().__enter__()
    record_testsuite_property("catalog_database_container", result.container_id)
    record_testsuite_property("catalog_fixture_directory", str(result.directory))
    for volume in result.volume_ids:
        record_testsuite_property("catalog_database_volume", volume)
    try:
        yield result
    finally:
        result.close()


@pytest.mark.parametrize("fault", [False, True])
def test_m52_original_staging_upgrade_and_retry(trial, fault):
    database = trial.protocol.database
    assert database.observe("SELECT max(version) FROM aep.application_migrations") == [(51,)]
    before = database.observe("SELECT to_jsonb(c) FROM aep.model_credentials c")
    assert len(before) == 1 and before[0][0]["status"] == "staged"
    if fault:
        with database.connect() as db:
            db.execute(
                "CREATE FUNCTION aep.reject_catalog_version() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF NEW.version=52 THEN RAISE EXCEPTION 'declared migration failure'; END IF; RETURN NEW; END $$"
            )
            db.execute(
                "CREATE TRIGGER reject_catalog_version BEFORE INSERT ON aep.application_migrations FOR EACH ROW EXECUTE FUNCTION aep.reject_catalog_version()"
            )
        try:
            with pytest.raises(RaiseException):
                owner.migrate(database.migration_urls, database.bindings)
            assert database.observe("SELECT max(version) FROM aep.application_migrations") == [
                (51,)
            ]
            assert database.observe(
                "SELECT to_regclass('aep.model_catalog_checks'),to_regclass('aep.model_catalog_claims'),to_regprocedure('aep.guard_model_catalog_check()')"
            ) == [(None, None, None)]
            assert database.observe("SELECT to_jsonb(c) FROM aep.model_credentials c") == before
        finally:
            with database.connect() as db:
                db.execute("DROP TRIGGER reject_catalog_version ON aep.application_migrations")
                db.execute("DROP FUNCTION aep.reject_catalog_version()")
    owner.migrate(database.migration_urls, database.bindings)
    assert database.observe("SELECT max(version) FROM aep.application_migrations") == [(52,)]
    assert database.observe("SELECT to_jsonb(c) FROM aep.model_credentials c") == before
    for table in ("model_catalog_checks", "model_catalog_claims"):
        assert database.observe(f"SELECT count(*) FROM aep.{table}") == [(0,)]
        assert database.observe(
            "SELECT relrowsecurity,relforcerowsecurity FROM pg_class WHERE oid=%s::regclass",
            ("aep." + table,),
        ) == [(True, True)]
    runtime = database.bindings["application"]["runtime_role"]
    functions = database.observe(
        "SELECT proconfig,has_function_privilege(%s,oid,'EXECUTE') FROM pg_proc WHERE pronamespace='aep'::regnamespace AND proname IN ('guard_model_catalog_check','guard_model_catalog_claim')",
        (runtime,),
    )
    assert functions == [(["search_path=pg_catalog, pg_temp"], False)] * 2
    owner.migrate(database.migration_urls, database.bindings)
    assert database.observe("SELECT count(*) FROM aep.application_migrations WHERE version=52") == [
        (1,)
    ]
    assert check(trial).status_code == 202
    assert database.observe("SELECT to_jsonb(c) FROM aep.model_credentials c") == before
    assert len(trial.transport.calls) == 1
