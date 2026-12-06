"""Independent W-01-C5 / complete M-19 local runtime oracle.

The declared workflow is provisioning, scoped migration, product pool/config
construction and application of product-generated S3 policies. Administrative
observations are read-only. No oracle supplies a missing domain grant or policy.
"""

from __future__ import annotations

import copy
import importlib
import importlib.util
import json
import threading
from pathlib import Path

import pytest

pytestmark = pytest.mark.local_network
PROJECT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "aep_domain_services", PROJECT / "tests/fixtures/domain_storage.py"
)
assert spec is not None and spec.loader is not None
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)
fixture.foundation.configure_product_imports()


def test_product_entrypoints():
    product = importlib.import_module("aep_deployment.domain_storage")
    for name in (
        "provision_domain_databases",
        "render_pooler",
        "render_object_policies",
        "describe_storage",
    ):
        assert callable(getattr(product, name))
    assert callable(importlib.import_module("ai_support.db.pool").DomainPool)


@pytest.fixture(scope="module")
def database():
    with fixture.foundation.DatabaseFixture() as value:
        yield value


@pytest.fixture(scope="module")
def services(database):
    with fixture.DomainServices(database) as value:
        yield value


def read_admin(database, query, parameters=None, *, domain=None):
    import psycopg
    from psycopg.conninfo import make_conninfo

    url = database.admin_url if domain is None else make_conninfo(database.admin_url, dbname=domain)
    assert query.lstrip().upper().startswith("SELECT")
    with psycopg.connect(url) as connection:
        connection.execute("SET TRANSACTION READ ONLY")
        return connection.execute(query, parameters).fetchall()


def test_nine_identities_are_independently_scoped(database):
    rows = read_admin(
        database,
        "SELECT rolname, rolcanlogin, rolsuper, rolbypassrls, rolcreatedb, rolcreaterole, rolinherit FROM pg_roles WHERE rolname LIKE 'aep_%' AND rolname <> 'aep_fixture_observer'",
    )
    assert len(rows) == 9
    for name, login, superuser, bypass, create_db, create_role, inherit in rows:
        assert login is not name.endswith("_owner")
        assert not any((superuser, bypass, create_db, create_role, inherit))
    memberships = read_admin(
        database,
        "SELECT owner.rolname, member.rolname, m.admin_option, m.inherit_option, m.set_option FROM pg_auth_members m JOIN pg_roles owner ON owner.oid=m.roleid JOIN pg_roles member ON member.oid=m.member WHERE member.rolname LIKE 'aep_%' AND member.rolname <> 'aep_fixture_observer'",
    )
    assert sorted(memberships) == sorted(
        (b["owner_role"], b["migration_role"], False, False, True)
        for b in database.bindings.values()
    )
    ownership = read_admin(
        database,
        "SELECT datname, pg_get_userbyid(datdba) FROM pg_database WHERE datname = ANY(%s)",
        (list(database.runtime_urls),),
    )
    assert dict(ownership) == {
        b["database_name"]: b["owner_role"] for b in database.bindings.values()
    }


def test_actual_cross_domain_connect_and_role_denials(database):
    import psycopg
    from psycopg import sql
    from psycopg.conninfo import make_conninfo

    for name, binding in database.bindings.items():
        database_name = binding["database_name"]
        for urls in (database.runtime_urls, database.migration_urls):
            for other in database.bindings.values():
                if other["database_name"] != database_name:
                    with pytest.raises(psycopg.OperationalError) as rejected:
                        psycopg.connect(
                            make_conninfo(urls[database_name], dbname=other["database_name"])
                        )
                    # Denial is proved separately against PostgreSQL privileges;
                    # connection failure text is never emitted or persisted.
                    user = (
                        binding["runtime_role"]
                        if urls is database.runtime_urls
                        else binding["migration_role"]
                    )
                    assert read_admin(
                        database,
                        "SELECT has_database_privilege(%s,%s,'CONNECT')",
                        (user, other["database_name"]),
                    ) == [(False,)]
                    del rejected
                with psycopg.connect(urls[database_name], autocommit=True) as connection:
                    for target in (
                        other["owner_role"],
                        other["runtime_role"],
                        other["migration_role"],
                    ):
                        allowed = (
                            urls is database.runtime_urls and target == binding["runtime_role"]
                        ) or (
                            urls is database.migration_urls
                            and target in (binding["owner_role"], binding["migration_role"])
                        )
                        if allowed:
                            continue
                        with pytest.raises(psycopg.errors.InsufficientPrivilege):
                            connection.execute(
                                sql.SQL("SET ROLE {}").format(sql.Identifier(target))
                            )
        with psycopg.connect(database.runtime_urls[database_name], autocommit=True) as connection:
            for statement in (
                "CREATE TABLE public.forbidden(id int)",
                "CREATE TABLE aep.forbidden(id int)",
                "CREATE TEMP TABLE forbidden(id int)",
            ):
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    connection.execute(statement)
        # Cluster administrative database must not be a lateral connection path.
        assert read_admin(
            database,
            "SELECT has_database_privilege(%s,'postgres','CONNECT')",
            (binding["runtime_role"],),
        ) == [(False,)]
        assert name + "_db" == database_name


def ledger_rows(database):
    result = {}
    for domain, binding in database.bindings.items():
        rows = read_admin(
            database,
            "SELECT tablename FROM pg_tables WHERE schemaname='aep' AND tablename LIKE '%migrations'",
            domain=binding["database_name"],
        )
        assert rows == [(domain + "_migrations",)]
        result[domain] = read_admin(
            database,
            "SELECT version, applied_at FROM aep." + domain + "_migrations ORDER BY version",
            domain=binding["database_name"],
        )
        # Each domain retains its initial migration and may append later versions.
        # The caller compares complete rows to prove replay preserves timestamps.
        versions = [version for version, _ in result[domain]]
        assert versions and versions[0] == 1
        assert all(type(version) is int and version > 0 for version in versions)
        assert versions == sorted(set(versions))
        assert all(applied_at is not None for _, applied_at in result[domain])
        versions = [row[0] for row in result[domain]]
        assert versions and versions[0] == 1
        assert all(type(version) is int and version > 0 for version in versions)
        assert versions == sorted(set(versions))
        if domain == "application":
            # W-01-C7 appends permission/command storage. The complete original
            # baseline remains first, and replay below preserves every timestamp.
            assert len(versions) >= 2
        else:
            assert versions == [1]
    return result


def test_migration_replay_separate_ledgers_and_no_runtime_migration(database):
    import psycopg
    from psycopg import sql

    migrate = importlib.import_module("ai_support.db.migrate").migrate
    before = ledger_rows(database)
    migrate(database.migration_urls, database.bindings)
    assert ledger_rows(database) == before
    with pytest.raises(ValueError):
        migrate(database.runtime_urls, database.bindings)
    assert ledger_rows(database) == before
    for binding in database.bindings.values():
        with psycopg.connect(
            database.runtime_urls[binding["database_name"]], autocommit=True
        ) as connection:
            ledger = sql.Identifier(*binding["migration_ledger"].split("."))
            for query in (
                sql.SQL("SELECT * FROM {}"),
                sql.SQL("INSERT INTO {}(version) VALUES (999)"),
            ):
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    connection.execute(query.format(ledger))


def test_preflight_rejects_unsafe_bindings_and_replay_does_not_replace_credentials(database):
    product = importlib.import_module("aep_deployment.domain_storage")
    before = read_admin(
        database, "SELECT rolname, rolcanlogin, rolconfig FROM pg_roles ORDER BY rolname"
    )
    invalid = []
    for key, value in (
        ("owner_role", "bad; role"),
        ("runtime_role", database.bindings["memory"]["runtime_role"]),
        ("object_namespace", "application-artifacts/*"),
        ("pool_limit", 0),
        ("database_name", "postgres"),
    ):
        bindings = copy.deepcopy(database.bindings)
        bindings["application"][key] = value
        invalid.append(bindings)
    for bindings in invalid:
        with pytest.raises(ValueError):
            product.provision_domain_databases(
                database.admin_url, bindings, database.credential_files
            )
        assert (
            read_admin(
                database, "SELECT rolname, rolcanlogin, rolconfig FROM pg_roles ORDER BY rolname"
            )
            == before
        )
    product.provision_domain_databases(
        database.admin_url, database.bindings, database.credential_files
    )
    assert (
        read_admin(
            database, "SELECT rolname, rolcanlogin, rolconfig FROM pg_roles ORDER BY rolname"
        )
        == before
    )
    wrong = database.directory / "wrong-replay-secret"
    fixture.protected_file(wrong, b"deliberately-wrong-replay-credential")
    files = dict(database.credential_files)
    files[database.bindings["application"]["runtime_secret_ref"]] = wrong
    with pytest.raises(ValueError):
        product.provision_domain_databases(database.admin_url, database.bindings, files)
    # Old credential remains usable; provisioning did not silently reset it.
    with database.connect(runtime=True) as connection:
        assert connection.execute("SELECT current_user").fetchone() == (
            database.bindings["application"]["runtime_role"],
        )


def test_separate_bounded_transaction_pools_and_identity_reset(database, services):
    import psycopg
    from psycopg.conninfo import make_conninfo
    from psycopg_pool import PoolTimeout

    pool_type = importlib.import_module("ai_support.db.pool").DomainPool
    pools = {}
    try:
        for domain, binding in database.bindings.items():
            config = services.configurations[domain]
            assert "pool_mode = transaction" in config
            assert "auth_user" not in config and "* =" not in config
            pools[domain] = pool_type(binding, services.pooled_urls[domain])
            pools[domain].open()
        for domain, pool in pools.items():
            binding = database.bindings[domain]
            with (
                pool.connection() as first,
                pool.connection() as second,
                first.transaction(),
                second.transaction(),
            ):
                assert first.execute("SELECT current_user, current_database()").fetchone() == (
                    binding["runtime_role"],
                    binding["database_name"],
                )
                second.execute("SELECT 1")
                with pytest.raises(PoolTimeout), pool.connection(timeout=0.1):
                    pytest.fail("Pool exceeded its configured bound")
                assert (
                    read_admin(
                        database,
                        "SELECT count(*) FROM pg_stat_activity WHERE usename=%s AND datname=%s",
                        (binding["runtime_role"], binding["database_name"]),
                    )[0][0]
                    <= binding["pool_limit"]
                )
            with (
                pool.connection() as connection,
                pytest.raises(RuntimeError, match="rollback sentinel"),
                connection.transaction(),
            ):
                connection.execute(
                    "SELECT set_config('aep.tenant_id','tenant-one',true), set_config('aep.project_id','project-one',true)"
                )
                raise RuntimeError("rollback sentinel")
            with pool.connection() as connection:
                assert connection.execute(
                    "SELECT nullif(current_setting('aep.tenant_id',true),''), nullif(current_setting('aep.project_id',true),'')"
                ).fetchone() == (None, None)
            if domain != "application":
                with pool.connection() as connection, connection.transaction():
                    connection.execute(
                        "SELECT set_config('aep.tenant_id','tenant-one',true), set_config('aep.project_id','project-one',true)"
                    )
                    connection.execute(
                        "INSERT INTO aep.domain_records VALUES ('tenant-one','project-one','probe','{}')"
                    )
                    assert connection.execute(
                        "SELECT record_id FROM aep.domain_records"
                    ).fetchall() == [("probe",)]
                    connection.execute("SELECT set_config('aep.tenant_id','tenant-two',true)")
                    assert (
                        connection.execute("SELECT record_id FROM aep.domain_records").fetchall()
                        == []
                    )
            for other, other_binding in database.bindings.items():
                if other == domain:
                    continue
                with pytest.raises(psycopg.OperationalError):
                    psycopg.connect(
                        make_conninfo(
                            services.pooled_urls[domain], dbname=other_binding["database_name"]
                        )
                    )
        # A runtime pool cannot accept a migration identity or a different DB.
        for url in (
            database.migration_urls["application_db"],
            database.runtime_urls["knowledge_db"],
        ):
            with pytest.raises(ValueError):
                wrong = pool_type(database.bindings["application"], url)
                try:
                    wrong.open()
                finally:
                    wrong.close()
    finally:
        for pool in pools.values():
            pool.close()


def test_object_namespaces_are_enforced_by_real_s3_policy(database, services):
    for domain, binding in database.bindings.items():
        target = domain + "/" + fixture.BUCKET + "/" + binding["object_namespace"] + "/probe"
        services.mc("cp", "/fixture/payload", target)
        assert services.mc("cat", target).stdout == "independent-domain-object\n"
        services.mc("ls", target.rsplit("/", 1)[0] + "/")
    for domain, binding in database.bindings.items():
        for other in database.bindings.values():
            if other is binding:
                continue
            target = domain + "/" + fixture.BUCKET + "/" + other["object_namespace"] + "/probe"
            services.assert_object_denied("cat", target)
            services.assert_object_denied("cp", "/fixture/payload", target)
            services.assert_object_denied("rm", target)
            services.assert_object_denied("ls", target.rsplit("/", 1)[0] + "/")
        services.assert_object_denied("ls", domain + "/" + fixture.BUCKET)
    # Owner writes still work after denied operations, ruling out server failure.
    for domain, binding in database.bindings.items():
        services.mc(
            "cat", domain + "/" + fixture.BUCKET + "/" + binding["object_namespace"] + "/probe"
        )


def test_shared_physical_limits_are_observed_and_not_independent_recovery(database):
    product = importlib.import_module("aep_deployment.domain_storage")
    diagnosis = product.describe_storage(database.bindings, database.runtime_urls)
    assert diagnosis["recovery"] == {
        "unit": "postgresql_cluster",
        "wal_shared": True,
        "pitr_shared": True,
        "io_shared": True,
        "independent_domain_pitr": False,
    }
    identities = {
        read_admin(
            database, "SELECT system_identifier FROM pg_control_system()", domain=b["database_name"]
        )[0][0]
        for b in database.bindings.values()
    }
    assert len(identities) == 1
    for name, binding in database.bindings.items():
        observed = dict(
            read_admin(
                database,
                "SELECT name, setting FROM pg_settings WHERE name IN ('max_connections','shared_buffers','statement_timeout')",
                domain=binding["database_name"],
            )
        )
        assert diagnosis["domains"][name]["settings"] == observed
        assert diagnosis["domains"][name]["database_name"] == binding["database_name"]
        assert diagnosis["domains"][name]["pool_limit"] == binding["pool_limit"]
        assert diagnosis["domains"][name]["cluster_binding_id"] == binding["cluster_binding_id"]
    serialized = json.dumps(diagnosis)
    for path in database.credential_files.values():
        assert path.read_text() not in serialized
    assert "password" not in serialized.lower()


def test_application_rejects_custody_of_other_domain_credentials(database, tmp_path):
    import certifi

    from ai_support.api import create_app

    settings = {
        "deployment_id": "domain-custody",
        "public_origin": "https://example.invalid",
        "contracts_dir": str(PROJECT / "docs/contracts"),
        "database_binding": database.bindings["application"],
        "database_urls": dict(database.runtime_urls),
        "session_secret": bytes(range(32)),
        **fixture.foundation.login_runtime_settings(
            tmp_path / "login-runtime",
            ca_file=Path(certifi.where()),
            api_origin="https://127.0.0.1:9",
        ),
    }
    with pytest.raises(ValueError):
        create_app(settings, cancel_event=threading.Event())
