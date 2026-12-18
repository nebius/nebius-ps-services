"""Exact five-function catalog and preservation checks; never repairs metadata."""

from psycopg.pq import TransactionStatus

from ai_support.db.binding import validate_binding
from ai_support.db.resource_control_predecessor_schema import verify_migration_catalog
from ai_support.model_configurations.consumer_access_sql import functions


def require(condition):
    if not condition:
        raise ValueError("Model consumer catalog unavailable")


def owner(connection, binding):
    checked = validate_binding(binding)
    require(connection.info.transaction_status == TransactionStatus.INTRANS)
    require(
        connection.execute("SELECT current_user,session_user,current_database()").fetchone()
        == (checked["owner_role"], checked["migration_role"], checked["database_name"])
        and checked["database_name"] == "application_db"
        and connection.execute("SHOW search_path").fetchone() == ("pg_catalog",)
    )
    for kind in ("owner", "migration", "runtime"):
        require(
            connection.execute(
                "SELECT rolcanlogin,rolsuper,rolbypassrls,rolcreatedb,rolcreaterole,rolinherit,rolreplication FROM pg_roles WHERE rolname=%s",
                (checked[kind + "_role"],),
            ).fetchone()
            == (kind != "owner", False, False, False, False, False, False)
        )
    require(
        connection.execute(
            "SELECT count(*) FROM pg_auth_members WHERE member=%s::regrole",
            (checked["runtime_role"],),
        ).fetchone()
        == (0,)
    )
    return checked


def protected_state(connection):
    """Compare existing relations, policies, column grants and memberships."""
    return (
        connection.execute(
            "SELECT c.relname,c.relkind,c.relowner,c.relrowsecurity,c.relforcerowsecurity,c.relacl::text FROM pg_class c WHERE c.relnamespace='aep'::regnamespace ORDER BY 1"
        ).fetchall(),
        connection.execute(
            "SELECT c.relname,a.attnum,a.attacl::text FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid WHERE c.relnamespace='aep'::regnamespace ORDER BY 1,2"
        ).fetchall(),
        connection.execute(
            "SELECT c.relname,p.polname,p.polcmd,p.polpermissive,p.polroles,pg_get_expr(p.polqual,p.polrelid),pg_get_expr(p.polwithcheck,p.polrelid) FROM pg_policy p JOIN pg_class c ON c.oid=p.polrelid WHERE c.relnamespace='aep'::regnamespace ORDER BY 1,2"
        ).fetchall(),
        connection.execute(
            "SELECT roleid,member,grantor,admin_option,inherit_option,set_option FROM pg_auth_members ORDER BY 1,2,3"
        ).fetchall(),
        connection.execute(
            "SELECT c.relname,t.tgname,pg_get_triggerdef(t.oid) FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid WHERE c.relnamespace='aep'::regnamespace ORDER BY 1,2"
        ).fetchall(),
    )


def prefixed_objects(connection):
    return connection.execute(
        "SELECT 'relation',relname FROM pg_class WHERE relnamespace='aep'::regnamespace AND starts_with(relname,'model_consumer_') "
        "UNION ALL SELECT 'type',typname FROM pg_type WHERE typnamespace='aep'::regnamespace AND starts_with(typname,'model_consumer_') "
        "UNION ALL SELECT 'policy',polname FROM pg_policy WHERE starts_with(polname,'model_consumer_') "
        "UNION ALL SELECT 'trigger',tgname FROM pg_trigger WHERE starts_with(tgname,'model_consumer_')"
    ).fetchall()


def verify_schema(connection, binding):
    binding = owner(connection, binding)
    verify_migration_catalog(connection, binding)
    require(not prefixed_objects(connection))
    observed = connection.execute(
        "SELECT p.proname,oidvectortypes(p.proargtypes),p.prosrc,p.prosecdef,p.proconfig,l.lanname,"
        "p.proowner=current_user::regrole,p.prorettype::regtype::text,p.provolatile,p.prokind,"
        "p.proleakproof,p.proisstrict,p.proretset,p.proparallel,p.prosupport=0,p.provariadic=0,"
        "p.pronargdefaults,p.proargnames,p.proargmodes,p.proallargtypes,p.probin,p.prosqlbody IS NULL,p.procost,p.prorows "
        "FROM pg_proc p JOIN pg_language l ON l.oid=p.prolang WHERE p.pronamespace='aep'::regnamespace "
        "AND starts_with(p.proname,'model_consumer_') ORDER BY 1,2"
    ).fetchall()
    selected = functions(binding)
    expected = sorted(
        (
            f.name,
            ", ".join(t for _, t in f.arguments),
            f.body,
            f.definer,
            ["search_path=pg_catalog, pg_temp"],
            "plpgsql",
            True,
            f.result,
            f.volatility,
            "f",
            False,
            f.strict,
            False,
            f.parallel,
            True,
            True,
            0,
            [name for name, _ in f.arguments],
            None,
            None,
            None,
            True,
            100.0,
            0.0,
        )
        for f in selected
    )
    require(observed == expected)
    grants = connection.execute(
        "SELECT p.proname,pg_get_userbyid(a.grantee),a.privilege_type,a.is_grantable "
        "FROM pg_proc p CROSS JOIN LATERAL aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a "
        "WHERE p.pronamespace='aep'::regnamespace AND starts_with(p.proname,'model_consumer_') ORDER BY 1,2,3"
    ).fetchall()
    expected_grants = [(f.name, binding["owner_role"], "EXECUTE", False) for f in selected]
    expected_grants.extend(
        (f.name, binding["runtime_role"], "EXECUTE", False) for f in selected if f.definer
    )
    require(grants == sorted(expected_grants))
    for f in selected:
        signature = "aep." + f.name + "(" + ",".join(t for _, t in f.arguments) + ")"
        require(
            connection.execute(
                "SELECT has_function_privilege(%s,%s,'EXECUTE')",
                (binding["runtime_role"], signature),
            ).fetchone()
            == (f.definer,)
        )
