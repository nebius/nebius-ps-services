"""Explicit domain storage provisioning on a dedicated PostgreSQL cluster.

Inputs contain secret references only. Provisioning never replaces an existing
credential or adopts a database belonging to an unexpected owner.
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import psycopg
from jsonschema import Draft202012Validator, ValidationError
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

IDENTIFIER = re.compile(r"[a-z][a-z0-9_]{0,62}\Z")
NAMESPACE = re.compile(r"[a-z0-9][a-z0-9-]*(?:/[a-z0-9][a-z0-9-]*)*\Z")
ROLE_FIELDS = ("owner_role", "runtime_role", "migration_role")


def acquire_provisioning_lock(connection):
    """Serialize all dedicated-cluster provisioning in the existing lock domain."""
    connection.execute("SELECT pg_advisory_lock(hashtextextended('aep.domain.provision',0))")


def validate_binding(binding):
    schema = json.loads((Path(__file__).parent / "data/domain.schema.json").read_text())
    try:
        Draft202012Validator({**schema, "$ref": "#/$defs/DomainDatabaseBinding"}).validate(binding)
    except ValidationError:
        raise ValueError("Invalid domain storage binding") from None
    if any(IDENTIFIER.fullmatch(binding[field]) is None for field in ROLE_FIELDS):
        raise ValueError("Unsafe SQL identity")
    if len({binding[field] for field in ROLE_FIELDS}) != 3:
        raise ValueError("Domain authority must be separate")
    ledger = binding["migration_ledger"].split(".")
    if (
        len(ledger) not in (1, 2)
        or (len(ledger) == 2 and ledger[0] != "aep")
        or IDENTIFIER.fullmatch(ledger[-1]) is None
    ):
        raise ValueError("Invalid scoped migration ledger")
    if NAMESPACE.fullmatch(binding["object_namespace"]) is None:
        raise ValueError("Unsafe object namespace")
    for kind in ("runtime", "migration"):
        if binding[kind + "_database_access"] != [binding["database_name"]]:
            raise ValueError("Cross-domain database authority")
    if binding["runtime_secret_ref"] == binding["migration_secret_ref"]:
        raise ValueError("Credentials must be separate")
    return copy.deepcopy(binding)


def validate_bindings(bindings):
    if not isinstance(bindings, dict) or set(bindings) != {"application", "knowledge", "memory"}:
        raise ValueError("Exactly three domain bindings required")
    values = {name: validate_binding(value) for name, value in bindings.items()}
    if any(row["database_name"] != name + "_db" for name, row in values.items()):
        raise ValueError("Database belongs to another domain")
    roles = [row[field] for row in values.values() for field in ROLE_FIELDS]
    refs = [
        row[kind + "_secret_ref"] for row in values.values() for kind in ("runtime", "migration")
    ]
    namespaces = [row["object_namespace"] for row in values.values()]
    if len(set(roles)) != 9 or len(set(refs)) != 6:
        raise ValueError("Cross-domain identity or secret reference")
    if len({row["migration_ledger"] for row in values.values()}) != 3:
        raise ValueError("Shared migration ledger")
    if any(
        a == b or a.startswith(b + "/")
        for i, a in enumerate(namespaces)
        for j, b in enumerate(namespaces)
        if i != j
    ):
        raise ValueError("Overlapping object namespaces")
    if len({row["cluster_binding_id"] for row in values.values()}) != 1:
        raise ValueError("This provisioner requires one explicit shared cluster")
    return values


def provision_domain_databases(admin_url, bindings, credential_files):
    # Import locally to retain an independent deployment distribution.
    from aep_deployment.foundation import _credential

    bindings = validate_bindings(bindings)
    required = {
        row[kind + "_secret_ref"] for row in bindings.values() for kind in ("runtime", "migration")
    }
    if set(credential_files) != required:
        raise ValueError("Exactly the declared protected credentials required")
    secrets = {reference: _credential(credential_files[reference]) for reference in required}
    if (
        any(not value or "\x00" in value for value in secrets.values())
        or len(set(secrets.values())) != 6
    ):
        raise ValueError("Distinct nonempty credentials required")
    roles = [row[field] for row in bindings.values() for field in ROLE_FIELDS]
    with psycopg.connect(admin_url, autocommit=True) as admin:
        acquire_provisioning_lock(admin)
        current = admin.execute(
            "SELECT current_user,current_database(),rolsuper FROM pg_roles WHERE rolname=current_user"
        ).fetchone()
        if current is None or not current[2] or current[0] in roles:
            raise ValueError("Dedicated cluster administration required")
        existing = {
            row[0]: row[1:]
            for row in admin.execute(
                "SELECT rolname,rolcanlogin,rolsuper,rolbypassrls,rolcreatedb,rolcreaterole,rolinherit,rolreplication,rolconfig FROM pg_roles WHERE rolname=ANY(%s)",
                (roles,),
            )
        }
        databases = dict(admin.execute("SELECT datname,pg_get_userbyid(datdba) FROM pg_database"))
        declared = {row["database_name"] for row in bindings.values()}
        if set(databases) - declared - {current[1], "postgres", "template0", "template1"}:
            raise ValueError("Dedicated cluster contains foreign databases")
        memberships = admin.execute(
            "SELECT r.rolname,m.rolname,a.admin_option,a.inherit_option,a.set_option FROM pg_auth_members a JOIN pg_roles r ON r.oid=a.roleid JOIN pg_roles m ON m.oid=a.member WHERE r.rolname=ANY(%s) OR m.rolname=ANY(%s)",
            (roles, roles),
        ).fetchall()
        allowed = {
            (row["owner_role"], row["migration_role"], False, False, True)
            for row in bindings.values()
        }
        if any(tuple(row) not in allowed for row in memberships):
            raise ValueError("Unexpected database role membership")
        for binding in bindings.values():
            database = binding["database_name"]
            if database in databases and databases[database] != binding["owner_role"]:
                raise ValueError("Database has a foreign owner")
            for field in ROLE_FIELDS:
                role = binding[field]
                expected = (field != "owner_role", False, False, False, False, False, False, None)
                if role in existing and tuple(existing[role]) != expected:
                    raise ValueError("Existing database role is unsafe")
                if role in existing:
                    for other_database in databases:
                        if other_database != database and admin.execute(
                            "SELECT has_database_privilege(%s,%s,'CONNECT')", (role, other_database)
                        ).fetchone() != (False,):
                            raise ValueError("Existing role can connect outside its domain")
                    if (
                        field == "runtime_role"
                        and database in databases
                        and admin.execute(
                            "SELECT has_database_privilege(%s,%s,'CREATE,TEMP')", (role, database)
                        ).fetchone()
                        != (False,)
                    ):
                        raise ValueError("Existing runtime has database creation authority")
                if role in existing and field != "owner_role":
                    if database not in databases:
                        raise ValueError("Existing login has no owned database")
                    kind = field.removesuffix("_role")
                    connection = make_conninfo(
                        admin_url,
                        user=role,
                        dbname=database,
                        password=secrets[binding[kind + "_secret_ref"]],
                        connect_timeout=5,
                    )
                    try:
                        with psycopg.connect(connection) as checked:
                            checked.execute("SELECT 1")
                    except psycopg.Error:
                        raise ValueError(
                            "Existing credential does not authenticate; no replacement performed"
                        ) from None
        budget = int(admin.execute("SHOW max_connections").fetchone()[0])
        reserve = int(admin.execute("SHOW superuser_reserved_connections").fetchone()[0])
        if sum(row["pool_limit"] for row in bindings.values()) + len(bindings) + reserve >= budget:
            raise ValueError("Domain pools leave no cluster maintenance headroom")
        for binding in bindings.values():
            for field in ROLE_FIELDS:
                role = binding[field]
                if role in existing:
                    continue
                command = sql.SQL(
                    "CREATE ROLE {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS "
                ).format(sql.Identifier(role))
                if field == "owner_role":
                    command += sql.SQL("NOLOGIN")
                else:
                    kind = field.removesuffix("_role")
                    command += sql.SQL("LOGIN PASSWORD {}").format(
                        sql.Literal(secrets[binding[kind + "_secret_ref"]])
                    )
                admin.execute(command)
            admin.execute(
                sql.SQL("GRANT {} TO {} WITH ADMIN FALSE, INHERIT FALSE, SET TRUE").format(
                    sql.Identifier(binding["owner_role"]), sql.Identifier(binding["migration_role"])
                )
            )
            database = binding["database_name"]
            if database not in databases:
                admin.execute(
                    sql.SQL("CREATE DATABASE {} OWNER {} TEMPLATE template0").format(
                        sql.Identifier(database), sql.Identifier(binding["owner_role"])
                    )
                )
        # Dedicated-cluster policy removes PUBLIC's lateral CONNECT and TEMP.
        for database in set(databases) | declared:
            admin.execute(
                sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(database))
            )
        for binding in bindings.values():
            admin.execute(
                sql.SQL("GRANT CONNECT ON DATABASE {} TO {}, {}").format(
                    sql.Identifier(binding["database_name"]),
                    sql.Identifier(binding["runtime_role"]),
                    sql.Identifier(binding["migration_role"]),
                )
            )
    secrets.clear()


def render_pooler(binding, *, upstream_host, upstream_port, auth_file):
    binding = validate_binding(binding)
    if (
        not isinstance(upstream_host, str)
        or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]*", upstream_host) is None
    ):
        raise ValueError("Unsafe pool upstream host")
    if type(upstream_port) is not int or not 1 <= upstream_port <= 65535:
        raise ValueError("Unsafe pool upstream port")
    if (
        not isinstance(auth_file, str)
        or re.fullmatch(r"/[A-Za-z0-9_./-]+", auth_file) is None
        or ".." in auth_file.split("/")
    ):
        raise ValueError("Unsafe pool credential path")
    name, role, limit = binding["database_name"], binding["runtime_role"], binding["pool_limit"]
    return f"""[databases]
{name} = host={upstream_host} port={upstream_port} dbname={name} user={role} pool_size={limit} max_db_connections={limit}
[pgbouncer]
listen_addr = 0.0.0.0
listen_port = 6432
unix_socket_dir = /tmp
auth_type = scram-sha-256
auth_file = {auth_file}
pool_mode = transaction
default_pool_size = {limit}
min_pool_size = 0
reserve_pool_size = 0
max_db_connections = {limit}
max_user_connections = {limit}
max_client_conn = {limit}
server_reset_query = DISCARD ALL
server_reset_query_always = 1
log_connections = 0
log_disconnections = 0
"""


def render_object_policies(bindings, *, bucket):
    bindings = validate_bindings(bindings)
    if (
        not isinstance(bucket, str)
        or re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]", bucket) is None
    ):
        raise ValueError("Unsafe object bucket")
    resource = "arn:aws:s3:::" + bucket
    return {
        domain: {
            "Version": "2012-10-17",
            "Statement": [
                {"Effect": "Allow", "Action": ["s3:GetBucketLocation"], "Resource": [resource]},
                {
                    "Effect": "Allow",
                    "Action": ["s3:ListBucket"],
                    "Resource": [resource],
                    "Condition": {
                        "StringLike": {
                            "s3:prefix": [
                                binding["object_namespace"] + "/",
                                binding["object_namespace"] + "/*",
                            ]
                        }
                    },
                },
                {
                    "Effect": "Allow",
                    "Action": ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"],
                    "Resource": [resource + "/" + binding["object_namespace"] + "/*"],
                },
            ],
        }
        for domain, binding in bindings.items()
    }


def describe_storage(bindings, runtime_urls):
    bindings = validate_bindings(bindings)
    if set(runtime_urls) != {row["database_name"] for row in bindings.values()}:
        raise ValueError("Exactly the declared runtime bindings required")
    domains = {}
    for name, binding in bindings.items():
        parameters = conninfo_to_dict(runtime_urls[binding["database_name"]])
        if (
            parameters.get("user") != binding["runtime_role"]
            or parameters.get("dbname") != binding["database_name"]
        ):
            raise ValueError("Unexpected diagnostic runtime identity")
        with psycopg.connect(runtime_urls[binding["database_name"]]) as connection:
            connection.execute("SET TRANSACTION READ ONLY")
            actual = connection.execute("SELECT current_user,current_database()").fetchone()
            if actual != (binding["runtime_role"], binding["database_name"]):
                raise ValueError("Unexpected connected runtime identity")
            settings = dict(
                connection.execute(
                    "SELECT name,setting FROM pg_settings WHERE name IN ('max_connections','shared_buffers','statement_timeout')"
                )
            )
        domains[name] = {
            "database_name": binding["database_name"],
            "pool_limit": binding["pool_limit"],
            "cluster_binding_id": binding["cluster_binding_id"],
            "settings": settings,
        }
    return {
        "domains": domains,
        "recovery": {
            "unit": "postgresql_cluster",
            "wal_shared": True,
            "pitr_shared": True,
            "io_shared": True,
            "independent_domain_pitr": False,
        },
    }
