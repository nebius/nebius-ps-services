"""Dedicated inert service logins; fixed function grants remain a separate owner."""

from __future__ import annotations

import hashlib
import json
import re

import psycopg
import rfc8785
from psycopg import sql
from psycopg.conninfo import make_conninfo

from aep_deployment.domain_storage import acquire_provisioning_lock, validate_bindings

PREFIXES = ("case_jira_producer", "effect_control", "case_initial_writer", "case_command_control")
MAX_INTEGER = 2**53 - 1
FIELDS = {
    "schema_version",
    "deployment_id",
    "environment_id",
    "database_name",
    "domain_binding_sha256",
    *(
        prefix + suffix
        for prefix in PREFIXES
        for suffix in ("_role", "_secret_ref", "_database_access", "_pool_limit")
    ),
}


def _text(value):
    if (
        type(value) is not str
        or not 1 <= len(value) <= 512
        or "\x00" in value
        or any(0xD800 <= ord(c) <= 0xDFFF for c in value)
    ):
        raise ValueError("Bounded plain binding identity required")
    return value


def _integer(value):
    if type(value) is not int or not 1 <= value <= MAX_INTEGER:
        raise ValueError("Positive exact safe integer required")
    return value


def _domains(bindings):
    return validate_bindings(bindings)


def _shape(binding, bindings, *, deployment_id):
    if type(binding) is not dict or set(binding) != FIELDS:
        raise ValueError("Closed application service binding required")
    domains = _domains(bindings)
    if type(binding["schema_version"]) is not int or binding["schema_version"] != 1:
        raise ValueError("Exact service binding schema version required")
    if (
        _text(binding["deployment_id"]) != _text(deployment_id)
        or _text(binding["database_name"]) != "application_db"
    ):
        raise ValueError("Service binding deployment or domain differs")
    _text(binding["environment_id"])
    digest = _text(binding["domain_binding_sha256"])
    if (
        re.fullmatch(r"[a-f0-9]{64}", digest) is None
        or digest != hashlib.sha256(rfc8785.dumps(domains["application"])).hexdigest()
    ):
        raise ValueError("Exact original application binding digest required")
    roles = [
        row[kind + "_role"]
        for row in domains.values()
        for kind in ("owner", "runtime", "migration")
    ]
    references = [
        row[kind + "_secret_ref"] for row in domains.values() for kind in ("runtime", "migration")
    ]
    for prefix in PREFIXES:
        role = _text(binding[prefix + "_role"])
        if re.fullmatch(r"[a-z][a-z0-9_]{0,62}", role) is None:
            raise ValueError("Safe service SQL identity required")
        roles.append(role)
        references.append(_text(binding[prefix + "_secret_ref"]))
        access = binding[prefix + "_database_access"]
        if (
            type(access) is not list
            or len(access) != 1
            or type(access[0]) is not str
            or access[0] != "application_db"
        ):
            raise ValueError("Service database access must be application-only")
        _integer(binding[prefix + "_pool_limit"])
    if len(set(roles)) != 13 or len(set(references)) != 10:
        raise ValueError("Service and original domain identities and references must differ")
    return json.loads(rfc8785.dumps(binding))


def validate_binding(binding, bindings, *, deployment_id, environment_id):
    """Match both explicit enclosing-context identities; never infer environment."""
    result = _shape(binding, bindings, deployment_id=deployment_id)
    if result["environment_id"] != _text(environment_id):
        raise ValueError("Service binding environment differs")
    return result


def validate_profile_binding(profile):
    """Pure structural/capacity check; no authenticated environment or SQL grant."""
    spec = profile["spec"]
    result = _shape(
        spec["application_service_database_binding"],
        spec["domain_databases"],
        deployment_id=profile["metadata"]["name"],
    )
    capacity = spec["capacity"]
    pools = sum(_integer(row["pool_limit"]) for row in spec["domain_databases"].values()) + sum(
        result[prefix + "_pool_limit"] for prefix in PREFIXES
    )
    if pools + _integer(capacity["reserved_critical_connections"]) > _integer(
        capacity["application_pool_limit"]
    ):
        raise ValueError("Domain and service pools exceed the shared cluster connection budget")
    return result


def _authenticate(admin_url, database, role, credential):
    url = make_conninfo(
        admin_url, dbname=database, user=role, password=credential, connect_timeout=5
    )
    try:
        with psycopg.connect(url) as connection:
            if connection.execute("SELECT current_user,current_database()").fetchone() != (
                role,
                database,
            ):
                raise ValueError("Connected identity differs from the declared service")
    except psycopg.Error:
        raise ValueError(
            "Existing credential does not authenticate; no replacement performed"
        ) from None


def _role_state(admin, roles):
    existing = dict(
        (row[0], row[1:])
        for row in admin.execute(
            "SELECT rolname,rolcanlogin,rolsuper,rolcreatedb,rolcreaterole,rolinherit,"
            "rolreplication,rolbypassrls,rolconfig,rolconnlimit,rolvaliduntil "
            "FROM pg_roles WHERE rolname=ANY(%s)",
            (roles,),
        )
    )
    expected = (True, False, False, False, False, False, False, None, -1, None)
    if any(tuple(value) != expected for value in existing.values()):
        raise ValueError("Existing service role has unsafe attributes")
    if admin.execute(
        "SELECT EXISTS(SELECT 1 FROM pg_auth_members WHERE roleid IN "
        "(SELECT oid FROM pg_roles WHERE rolname=ANY(%s)) OR member IN "
        "(SELECT oid FROM pg_roles WHERE rolname=ANY(%s)))",
        (roles, roles),
    ).fetchone() != (False,):
        raise ValueError("Service role membership is forbidden")
    if admin.execute(
        "SELECT EXISTS(SELECT 1 FROM pg_db_role_setting WHERE setrole IN "
        "(SELECT oid FROM pg_roles WHERE rolname=ANY(%s)))",
        (roles,),
    ).fetchone() != (False,):
        raise ValueError("Service role settings are forbidden")
    return existing


def _database_rights(admin, databases, roles, *, complete):
    for database in databases:
        # PUBLIC contributes privileges even when a service role does not exist yet.
        public = admin.execute(
            "SELECT EXISTS(SELECT 1 FROM pg_database d, "
            "LATERAL aclexplode(coalesce(d.datacl,acldefault('d',d.datdba))) a "
            "WHERE d.datname=%s AND a.grantee=0)",
            (database,),
        ).fetchone()
        if public != (False,):
            raise ValueError("PUBLIC database access would broaden the service boundary")
        for role in roles:
            rights = admin.execute(
                "SELECT has_database_privilege(%s,%s,'CONNECT'),"
                "has_database_privilege(%s,%s,'CREATE,TEMP'),"
                "has_database_privilege(%s,%s,'CONNECT WITH GRANT OPTION')",
                (role, database, role, database, role, database),
            ).fetchone()
            expected_connect = database == "application_db"
            if rights[1:] != (False, False) or rights[0] != expected_connect:
                raise ValueError("Existing service database authority differs")
    if complete and len(roles) != 4:
        raise ValueError("All four service logins must exist")


def _object_rights(admin_url, database, roles):
    # Inspect all connectable databases. No service login is given a connection
    # to another database, but latent grants/ownership there are rejected too.
    url = make_conninfo(admin_url, dbname=database, connect_timeout=5)
    with psycopg.connect(url) as connection:
        connection.execute("SET TRANSACTION READ ONLY")
        unsafe = connection.execute(
            """
            WITH roles AS (SELECT oid FROM pg_roles WHERE rolname=ANY(%s)),
                 targets AS (SELECT oid FROM roles UNION SELECT 0::oid),
                 namespaces AS (
                     SELECT * FROM pg_namespace WHERE nspname<>'information_schema'
                     AND nspname !~ '^pg_'
                 )
            SELECT EXISTS(
                SELECT 1 FROM namespaces n
                WHERE n.nspowner IN (SELECT oid FROM roles)
                   OR EXISTS(SELECT 1 FROM aclexplode(coalesce(n.nspacl,acldefault('n',n.nspowner))) a
                             WHERE a.grantee IN (SELECT oid FROM roles)
                                OR (a.grantee=0 AND a.privilege_type='CREATE'))
                UNION ALL
                SELECT 1 FROM pg_class c JOIN namespaces n ON n.oid=c.relnamespace
                WHERE c.relkind IN ('r','p','v','m','f','S') AND (
                    c.relowner IN (SELECT oid FROM roles)
                    OR EXISTS(SELECT 1 FROM aclexplode(coalesce(c.relacl,
                        acldefault(CASE WHEN c.relkind='S' THEN 'S'::"char" ELSE 'r'::"char" END,c.relowner))) a
                        WHERE a.grantee IN (SELECT oid FROM targets))
                    OR EXISTS(SELECT 1 FROM pg_attribute x,LATERAL aclexplode(x.attacl) a
                        WHERE x.attrelid=c.oid AND a.grantee IN (SELECT oid FROM targets)))
                UNION ALL
                SELECT 1 FROM pg_proc p JOIN namespaces n ON n.oid=p.pronamespace
                WHERE p.proowner IN (SELECT oid FROM roles)
                   OR EXISTS(SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
                             WHERE a.grantee IN (SELECT oid FROM targets))
                UNION ALL
                SELECT 1 FROM pg_default_acl d,LATERAL aclexplode(d.defaclacl) a
                WHERE d.defaclobjtype IN ('r','S','f') AND a.grantee IN (SELECT oid FROM targets)
                UNION ALL
                SELECT 1 FROM pg_largeobject_metadata m
                WHERE m.lomowner IN (SELECT oid FROM roles)
                   OR EXISTS(SELECT 1 FROM aclexplode(m.lomacl) a WHERE a.grantee IN (SELECT oid FROM targets))
            )
            """,
            (roles,),
        ).fetchone()
        if unsafe != (False,):
            raise ValueError("Service roles must have no object ownership or grants")


def provision_application_service_roles(
    admin_url, bindings, service_binding, credential_files, *, deployment_id, environment_id
):
    """Provision only inert logins on already provisioned dedicated domains.

    All ten protected credential files are required to establish separation
    from actual existing domain credentials. Nothing replaces a password or
    repairs an unsafe role, ACL, setting or membership.
    """
    from aep_deployment.foundation import _credential

    domains = validate_bindings(bindings)
    services = validate_binding(
        service_binding, domains, deployment_id=deployment_id, environment_id=environment_id
    )
    required = {
        row[kind + "_secret_ref"] for row in domains.values() for kind in ("runtime", "migration")
    } | {services[prefix + "_secret_ref"] for prefix in PREFIXES}
    if type(credential_files) is not dict or set(credential_files) != required:
        raise ValueError("Exactly the ten declared protected credentials required")
    credentials = {reference: _credential(credential_files[reference]) for reference in required}
    try:
        if (
            any(not value or "\x00" in value for value in credentials.values())
            or len(set(credentials.values())) != 10
        ):
            raise ValueError("Ten distinct nonempty credentials required")
        roles = [services[prefix + "_role"] for prefix in PREFIXES]
        with psycopg.connect(admin_url, autocommit=True) as admin:
            acquire_provisioning_lock(admin)
            current = admin.execute(
                "SELECT current_user,current_database(),rolsuper FROM pg_roles WHERE rolname=current_user"
            ).fetchone()
            old_roles = [
                row[kind + "_role"]
                for row in domains.values()
                for kind in ("owner", "runtime", "migration")
            ]
            if current is None or not current[2] or current[0] in roles + old_roles:
                raise ValueError("Dedicated cluster administration required")
            databases = {
                row[0]: (row[1], row[2])
                for row in admin.execute(
                    "SELECT datname,pg_get_userbyid(datdba),datallowconn FROM pg_database"
                )
            }
            declared = {row["database_name"] for row in domains.values()}
            if set(databases) - declared - {current[1], "postgres", "template0", "template1"}:
                raise ValueError("Dedicated cluster contains foreign databases")
            for row in domains.values():
                if databases.get(row["database_name"]) != (row["owner_role"], True):
                    raise ValueError("Existing original domain database required")
                for kind in ("runtime", "migration"):
                    _authenticate(
                        admin_url,
                        row["database_name"],
                        row[kind + "_role"],
                        credentials[row[kind + "_secret_ref"]],
                    )
            existing = _role_state(admin, roles)
            _database_rights(admin, databases, list(existing), complete=False)
            for database, (_, connectable) in databases.items():
                if connectable:
                    _object_rights(admin_url, database, roles)
            for prefix in PREFIXES:
                if services[prefix + "_role"] in existing:
                    _authenticate(
                        admin_url,
                        "application_db",
                        services[prefix + "_role"],
                        credentials[services[prefix + "_secret_ref"]],
                    )
            budget = int(admin.execute("SHOW max_connections").fetchone()[0])
            reserve = int(admin.execute("SHOW superuser_reserved_connections").fetchone()[0]) + int(
                admin.execute("SHOW reserved_connections").fetchone()[0]
            )
            pools = sum(row["pool_limit"] for row in domains.values()) + sum(
                services[prefix + "_pool_limit"] for prefix in PREFIXES
            )
            if pools + len(domains) + reserve >= budget:
                raise ValueError("Domain and service pools leave no cluster maintenance headroom")
            with admin.transaction():
                for prefix in PREFIXES:
                    role = services[prefix + "_role"]
                    if role not in existing:
                        admin.execute(
                            sql.SQL(
                                "CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS PASSWORD {}"
                            ).format(
                                sql.Identifier(role),
                                sql.Literal(credentials[services[prefix + "_secret_ref"]]),
                            )
                        )
                        admin.execute(
                            sql.SQL("GRANT CONNECT ON DATABASE application_db TO {}").format(
                                sql.Identifier(role)
                            )
                        )
                _role_state(admin, roles)
                _database_rights(admin, databases, roles, complete=True)
            for prefix in PREFIXES:
                _authenticate(
                    admin_url,
                    "application_db",
                    services[prefix + "_role"],
                    credentials[services[prefix + "_secret_ref"]],
                )
    finally:
        credentials.clear()
