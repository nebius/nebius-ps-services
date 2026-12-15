"""Real dedicated PostgreSQL provisioning and independent inert-role oracles."""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import secrets
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from itertools import combinations
from pathlib import Path

import psycopg
import pytest
from aep_deployment.application_service_storage import PREFIXES, provision_application_service_roles
from psycopg import sql
from psycopg.conninfo import make_conninfo

from ai_support.contracts import canonical_json

pytestmark = pytest.mark.local_network
spec = importlib.util.spec_from_file_location(
    "aep_service_storage_fixture",
    Path(__file__).parents[1] / "fixtures/application_service_storage.py",
)
assert spec is not None and spec.loader is not None
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)


@pytest.fixture
def target():
    with fixture.ServiceDatabase() as database:
        binding = {
            "schema_version": 1,
            "deployment_id": "fixture-deployment",
            "environment_id": "fixture-environment",
            "database_name": "application_db",
            "domain_binding_sha256": hashlib.sha256(
                canonical_json(database.bindings["application"])
            ).hexdigest(),
        }
        for prefix in PREFIXES:
            binding.update(
                {
                    prefix + "_role": "aep_" + prefix,
                    prefix + "_secret_ref": prefix + "-sql",
                    prefix + "_database_access": ["application_db"],
                    prefix + "_pool_limit": 2,
                }
            )
        credentials = database.credentials(binding)
        yield database, binding, credentials


def provision(target, *, binding=None, credentials=None, environment="fixture-environment"):
    database, declared, files = target
    provision_application_service_roles(
        database.admin_url,
        database.bindings,
        declared if binding is None else binding,
        files if credentials is None else credentials,
        deployment_id="fixture-deployment",
        environment_id=environment,
    )


def admin(target, database=None):
    return psycopg.connect(
        make_conninfo(target[0].admin_url, dbname=database) if database else target[0].admin_url,
        autocommit=True,
    )


def service_url(target, prefix, database="application_db"):
    db, binding, files = target
    return make_conninfo(
        db.admin_url,
        dbname=database,
        user=binding[prefix + "_role"],
        password=files[binding[prefix + "_secret_ref"]].read_text(),
        connect_timeout=2,
    )


def old_role_custody(target):
    roles = [
        row[kind + "_role"]
        for row in target[0].bindings.values()
        for kind in ("owner", "runtime", "migration")
    ]
    with admin(target) as connection:
        # This secret-bearing witness remains in memory and is never returned in evidence.
        return connection.execute(
            "SELECT * FROM pg_authid WHERE rolname=ANY(%s) ORDER BY rolname", (roles,)
        ).fetchall()


def assert_old_custody(target, before):
    if old_role_custody(target) != before:
        pytest.fail("Original domain role or credential custody changed")


def test_fresh_and_repeated_provisioning_is_inert_and_preserves_original_credentials(target):
    db, binding, _ = target
    before = old_role_custody(target)
    original_binding = canonical_json(db.bindings)
    provision(target)
    provision(target)
    assert_old_custody(target, before)
    assert canonical_json(db.bindings) == original_binding
    roles = [binding[p + "_role"] for p in PREFIXES]
    with admin(target) as connection:
        rows = connection.execute(
            "SELECT rolname,rolcanlogin,rolsuper,rolcreatedb,rolcreaterole,rolinherit,rolreplication,rolbypassrls,rolconfig,rolconnlimit,rolvaliduntil FROM pg_roles WHERE rolname=ANY(%s) ORDER BY rolname",
            (roles,),
        ).fetchall()
        assert rows == [
            (role, True, False, False, False, False, False, False, None, -1, None)
            for role in sorted(roles)
        ]
        assert connection.execute(
            "SELECT count(*) FROM pg_auth_members WHERE roleid IN (SELECT oid FROM pg_roles WHERE rolname=ANY(%s)) OR member IN (SELECT oid FROM pg_roles WHERE rolname=ANY(%s))",
            (roles, roles),
        ).fetchone() == (0,)
        assert connection.execute(
            "SELECT count(*) FROM pg_db_role_setting WHERE setrole IN (SELECT oid FROM pg_roles WHERE rolname=ANY(%s))",
            (roles,),
        ).fetchone() == (0,)
        for role in roles:
            for database in (
                "application_db",
                "knowledge_db",
                "memory_db",
                "postgres",
                "fixture_admin",
            ):
                assert connection.execute(
                    "SELECT has_database_privilege(%s,%s,'CONNECT'),has_database_privilege(%s,%s,'CREATE,TEMP'),has_database_privilege(%s,%s,'CONNECT WITH GRANT OPTION')",
                    (role, database, role, database, role, database),
                ).fetchone() == (database == "application_db", False, False)
    for prefix in PREFIXES:
        with psycopg.connect(service_url(target, prefix), autocommit=True) as connection:
            assert connection.execute("SELECT current_user,current_database()").fetchone() == (
                binding[prefix + "_role"],
                "application_db",
            )
            for statement in (
                "CREATE TABLE public.forbidden(id int)",
                "CREATE TEMP TABLE forbidden(id int)",
                "CREATE SCHEMA forbidden",
            ):
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    connection.execute(statement)
            for other in [
                *roles,
                *(
                    row[k + "_role"]
                    for row in db.bindings.values()
                    for k in ("owner", "runtime", "migration")
                ),
            ]:
                if other != binding[prefix + "_role"]:
                    with pytest.raises(psycopg.errors.InsufficientPrivilege):
                        connection.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(other)))
        for database in ("knowledge_db", "memory_db", "postgres", "fixture_admin"):
            with pytest.raises(psycopg.OperationalError):
                psycopg.connect(service_url(target, prefix, database))
    with admin(target, "application_db") as connection:
        assert connection.execute("SELECT to_regnamespace('aep')").fetchone() == (None,)
        assert connection.execute(
            "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public'"
        ).fetchone() == (0,)


@pytest.mark.parametrize("prefix", PREFIXES)
def test_wrong_existing_service_password_is_not_replaced(target, prefix):
    provision(target)
    before = old_role_custody(target)
    _, binding, files = target
    bad = target[0].directory / (prefix + "-wrong.credential")
    fixture.foundation.protected_file(bad, secrets.token_urlsafe(40).encode())
    wrong = {**files, binding[prefix + "_secret_ref"]: bad}
    with pytest.raises(ValueError, match="no replacement"):
        provision(target, credentials=wrong)
    with psycopg.connect(service_url(target, prefix)) as connection:
        assert connection.execute("SELECT 1").fetchone() == (1,)
    assert_old_custody(target, before)


@pytest.mark.parametrize("duplicate", ["other_service", "old_domain"])
def test_actual_duplicate_credentials_rejected_before_role_creation(target, duplicate):
    db, binding, files = target
    other = (
        binding["effect_control_secret_ref"]
        if duplicate == "other_service"
        else db.bindings["memory"]["migration_secret_ref"]
    )
    wrong = {**files, binding["case_jira_producer_secret_ref"]: files[other]}
    with pytest.raises(ValueError, match="Ten distinct"):
        provision(target, credentials=wrong)
    with admin(target) as connection:
        assert connection.execute(
            "SELECT count(*) FROM pg_roles WHERE rolname=ANY(%s)",
            ([binding[p + "_role"] for p in PREFIXES],),
        ).fetchone() == (0,)


@pytest.mark.parametrize(
    "attribute",
    [
        "SUPERUSER",
        "CREATEDB",
        "CREATEROLE",
        "INHERIT",
        "REPLICATION",
        "BYPASSRLS",
        "NOLOGIN",
        "CONNECTION LIMIT 3",
        "VALID UNTIL '2099-01-01'",
    ],
)
@pytest.mark.parametrize("prefix", PREFIXES)
def test_unsafe_existing_role_is_rejected_without_repair(target, attribute, prefix):
    provision(target)
    role = target[1][prefix + "_role"]
    with admin(target) as connection:
        connection.execute(sql.SQL("ALTER ROLE {} " + attribute).format(sql.Identifier(role)))
        before = connection.execute(
            "SELECT rolcanlogin,rolsuper,rolcreatedb,rolcreaterole,rolinherit,rolreplication,rolbypassrls,rolconnlimit,rolvaliduntil FROM pg_roles WHERE rolname=%s",
            (role,),
        ).fetchone()
    with pytest.raises(ValueError, match="attributes"):
        provision(target)
    with admin(target) as connection:
        assert (
            connection.execute(
                "SELECT rolcanlogin,rolsuper,rolcreatedb,rolcreaterole,rolinherit,rolreplication,rolbypassrls,rolconnlimit,rolvaliduntil FROM pg_roles WHERE rolname=%s",
                (role,),
            ).fetchone()
            == before
        )


@pytest.mark.parametrize(
    "kind", ["member", "granted_to_other", "global_setting", "database_setting"]
)
@pytest.mark.parametrize("prefix", PREFIXES)
def test_membership_and_setting_denials(target, kind, prefix):
    provision(target)
    role = target[1][prefix + "_role"]
    with admin(target) as connection:
        if kind in ("member", "granted_to_other"):
            connection.execute("CREATE ROLE extra_authority NOLOGIN")
            left, right = (
                ("extra_authority", role) if kind == "member" else (role, "extra_authority")
            )
            connection.execute(
                sql.SQL("GRANT {} TO {}").format(sql.Identifier(left), sql.Identifier(right))
            )
        else:
            suffix = " IN DATABASE application_db" if kind == "database_setting" else ""
            connection.execute(
                sql.SQL("ALTER ROLE {}" + suffix + " SET application_name='unsafe-setting'").format(
                    sql.Identifier(role)
                )
            )
    with pytest.raises(ValueError, match="attributes|membership|settings"):
        provision(target)


@pytest.mark.parametrize("kind", ["lateral", "create", "temp", "grant_option", "public"])
@pytest.mark.parametrize("prefix", PREFIXES)
def test_database_acl_denials_are_not_repaired(target, kind, prefix):
    provision(target)
    role = target[1][prefix + "_role"]
    statements = {
        "lateral": "GRANT CONNECT ON DATABASE knowledge_db TO {}",
        "create": "GRANT CREATE ON DATABASE application_db TO {}",
        "temp": "GRANT TEMP ON DATABASE application_db TO {}",
        "grant_option": "GRANT CONNECT ON DATABASE application_db TO {} WITH GRANT OPTION",
        "public": "GRANT CONNECT ON DATABASE memory_db TO PUBLIC",
    }
    with admin(target) as connection:
        connection.execute(sql.SQL(statements[kind]).format(sql.Identifier(role)))
    with pytest.raises(ValueError, match="authority|PUBLIC"):
        provision(target)


def create_probe_objects(target):
    # Deliberate synthetic objects with no service or PUBLIC privileges are setup.
    with admin(target, "application_db") as connection:
        connection.execute(
            "CREATE SCHEMA service_oracle; REVOKE ALL ON SCHEMA service_oracle FROM PUBLIC; CREATE TABLE service_oracle.items(value integer); CREATE SEQUENCE service_oracle.counter; CREATE FUNCTION service_oracle.read_marker() RETURNS integer LANGUAGE sql AS 'SELECT 7'; REVOKE ALL ON FUNCTION service_oracle.read_marker() FROM PUBLIC"
        )


def test_actual_table_and_function_denials(target):
    create_probe_objects(target)
    provision(target)
    for prefix in PREFIXES:
        role = target[1][prefix + "_role"]
        with admin(target, "application_db") as connection:
            assert connection.execute(
                "SELECT has_table_privilege(%s,'service_oracle.items','SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER'),has_function_privilege(%s,'service_oracle.read_marker()','EXECUTE'),has_schema_privilege(%s,'service_oracle','USAGE,CREATE')",
                (role, role, role),
            ).fetchone() == (False, False, False)
        with psycopg.connect(service_url(target, prefix), autocommit=True) as connection:
            for statement in (
                "SELECT * FROM service_oracle.items",
                "SELECT service_oracle.read_marker()",
                "INSERT INTO service_oracle.items VALUES(1)",
            ):
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    connection.execute(statement)


@pytest.mark.parametrize(
    "kind",
    [
        "table",
        "column",
        "sequence",
        "function",
        "schema",
        "default_acl",
        "public_table",
        "public_function",
        "ownership",
    ],
)
@pytest.mark.parametrize("prefix", PREFIXES)
def test_object_acl_and_ownership_denials(target, kind, prefix):
    create_probe_objects(target)
    provision(target)
    role = target[1][prefix + "_role"]
    statements = {
        "table": "GRANT SELECT ON service_oracle.items TO {}",
        "column": "GRANT SELECT(value) ON service_oracle.items TO {}",
        "sequence": "GRANT USAGE ON service_oracle.counter TO {}",
        "function": "GRANT EXECUTE ON FUNCTION service_oracle.read_marker() TO {}",
        "schema": "GRANT USAGE ON SCHEMA service_oracle TO {}",
        "default_acl": "ALTER DEFAULT PRIVILEGES GRANT SELECT ON TABLES TO {}",
        "public_table": "GRANT SELECT ON service_oracle.items TO PUBLIC",
        "public_function": "GRANT EXECUTE ON FUNCTION service_oracle.read_marker() TO PUBLIC",
        "ownership": "ALTER TABLE service_oracle.items OWNER TO {}",
    }
    with admin(target, "application_db") as connection:
        connection.execute(sql.SQL(statements[kind]).format(sql.Identifier(role)))
    with pytest.raises(ValueError, match="object ownership or grants"):
        provision(target)


def test_explicit_scope_digest_and_host_headroom_before_creation(target):
    _, binding, _ = target
    with pytest.raises(ValueError, match="environment"):
        provision(target, environment="other")
    wrong = copy.deepcopy(binding)
    wrong["domain_binding_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="digest"):
        provision(target, binding=wrong)
    with admin(target) as connection:
        budget = int(connection.execute("SHOW max_connections").fetchone()[0])
        reserved = int(
            connection.execute("SHOW superuser_reserved_connections").fetchone()[0]
        ) + int(connection.execute("SHOW reserved_connections").fetchone()[0])
    for prefix in PREFIXES:
        wrong = copy.deepcopy(binding)
        other_pools = sum(row["pool_limit"] for row in target[0].bindings.values()) + sum(
            binding[p + "_pool_limit"] for p in PREFIXES if p != prefix
        )
        wrong[prefix + "_pool_limit"] = budget - reserved - len(target[0].bindings) - other_pools
        with pytest.raises(ValueError, match="headroom"):
            provision(target, binding=wrong)
    with admin(target) as connection:
        assert connection.execute(
            "SELECT count(*) FROM pg_roles WHERE rolname=ANY(%s)",
            ([binding[p + "_role"] for p in PREFIXES],),
        ).fetchone() == (0,)


def test_existing_provisioning_lock_serializes_service_creation(target):
    from aep_deployment.domain_storage import acquire_provisioning_lock

    started = threading.Event()

    def run():
        started.set()
        provision(target)

    with ThreadPoolExecutor(max_workers=1) as executor:
        with admin(target) as lock_owner:
            acquire_provisioning_lock(lock_owner)
            future = executor.submit(run)
            assert started.wait(2)
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                row = lock_owner.execute(
                    "SELECT count(*) FROM pg_stat_activity WHERE wait_event='advisory' AND query LIKE '%aep.domain.provision%' AND pid<>pg_backend_pid()"
                ).fetchone()
                if row[0]:
                    break
                time.sleep(0.02)
            else:
                pytest.fail("Service provisioner did not wait on the original lock")
            assert not future.done()
        future.result(timeout=15)


def test_two_fresh_provisioners_converge_without_replacement(target):
    before = old_role_custody(target)
    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(provision, target) for _ in range(2)]
        for future in futures:
            future.result(timeout=20)
    assert_old_custody(target, before)
    for prefix in PREFIXES:
        with psycopg.connect(service_url(target, prefix)) as connection:
            assert connection.execute("SELECT 1").fetchone() == (1,)


def test_all_ten_actual_credentials_are_pairwise_distinct_before_creation(target):
    _, binding, files = target
    assert len(files) == 10
    for left, right in combinations(sorted(files), 2):
        wrong = {**files, left: files[right]}
        with pytest.raises(ValueError, match="Ten distinct"):
            provision(target, credentials=wrong)
    with admin(target) as connection:
        assert connection.execute(
            "SELECT count(*) FROM pg_roles WHERE rolname=ANY(%s)",
            ([binding[p + "_role"] for p in PREFIXES],),
        ).fetchone() == (0,)


@pytest.mark.parametrize("existing_count", [1, 2, 3])
def test_missing_fourth_login_preserves_existing_service_credentials(target, existing_count):
    # Known inert preexisting logins are setup; only the product adds missing ones.
    _, binding, files = target
    existing = [binding[p + "_role"] for p in PREFIXES[:existing_count]]
    with admin(target) as connection:
        for prefix in PREFIXES[:existing_count]:
            connection.execute(
                sql.SQL(
                    "CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS PASSWORD {}"
                ).format(
                    sql.Identifier(binding[prefix + "_role"]),
                    sql.Literal(files[binding[prefix + "_secret_ref"]].read_text()),
                )
            )
            connection.execute(
                sql.SQL("GRANT CONNECT ON DATABASE application_db TO {}").format(
                    sql.Identifier(binding[prefix + "_role"])
                )
            )
        before = connection.execute(
            "SELECT * FROM pg_authid WHERE rolname=ANY(%s) ORDER BY rolname", (existing,)
        ).fetchall()
    provision(target)
    with admin(target) as connection:
        after = connection.execute(
            "SELECT * FROM pg_authid WHERE rolname=ANY(%s) ORDER BY rolname", (existing,)
        ).fetchall()
        if before != after:
            pytest.fail("Existing service credential custody changed")
    for prefix in PREFIXES:
        with psycopg.connect(service_url(target, prefix)) as connection:
            assert connection.execute("SELECT current_user").fetchone() == (
                binding[prefix + "_role"],
            )
