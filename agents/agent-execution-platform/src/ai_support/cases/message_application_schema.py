"""Unnumbered, fixed message-writer catalog contribution and exact verifier.

Only protected migration custody may install this closure. Service declarations
are checked against the three actual domain bindings; no runtime API accepts one.
The numeric migration inventory and ordinary installation remain separate owners.
"""

from __future__ import annotations

from psycopg import sql
from psycopg.pq import TransactionStatus

from ai_support.cases import message_application_authority_sql as authority
from ai_support.cases import message_application_sql as writer
from ai_support.contracts import canonical_json
from ai_support.db.application_service_binding import PREFIXES, validate_binding

FUNCTIONS = (
    ("case_message_stored", "value jsonb,raw bytea,digest text", "jsonb", False),
    ("case_message_canonical", "kind text,value jsonb", "bytea", False),
    ("case_message_worker_bytes", "kind text,value jsonb", "bytea", False),
    ("case_message_payload_bytes", "value jsonb", "bytea", False),
    ("case_message_initial_payload_bytes", "value jsonb", "bytea", False),
    ("case_message_authority_bytes", "kind text,value jsonb", "bytea", False),
    (
        "case_message_authority_stored",
        "kind text,value jsonb,raw bytea,digest text",
        "jsonb",
        False,
    ),
    ("case_message_observation_bytes", "value jsonb,registry_original bytea", "bytea", False),
    (
        "case_message_source_identity",
        "command jsonb,payload jsonb,registration jsonb,observation jsonb,recovery text",
        "text",
        False,
    ),
    (
        "case_message_source",
        "command jsonb,payload jsonb,registration jsonb,observation jsonb,recovery text",
        "jsonb",
        False,
    ),
    (
        "case_message_human",
        "command jsonb,payload jsonb,initial_command jsonb,initial_payload jsonb,registration jsonb,observation jsonb,recovery text",
        "jsonb",
        False,
    ),
    (
        "case_message_write",
        "command jsonb,payload jsonb,previous_projection jsonb,initial_command_id text,decision text,recovery text,outcome text,reason text,transition bigint,previous_sequence bigint,previous_transition bigint,previous_version bigint,previous_event bigint,committed timestamptz",
        "bytea",
        False,
    ),
    (
        "commit_case_message",
        "case_id text,request_bytes bytea,peer_certificate_sha256 text,peer_not_before timestamptz,peer_not_after timestamptz",
        "bytea",
        True,
    ),
)
TABLES = (
    "case_application_heads",
    "case_transitions",
    "case_projections",
    "case_events",
    "command_receipts",
    "case_messages",
)


def _require(value):
    if not value:
        raise ValueError("Case message schema unavailable")


def _signature(name, arguments):
    return "aep." + name + "(" + ",".join(arg.split()[1] for arg in arguments.split(",")) + ")"


def _bodies(connection, domain, service):
    bindings = {
        "LOGIN": service["case_command_control_role"],
        "OWNER": domain["owner_role"],
        "DEPLOYMENT": service["deployment_id"],
        "ENVIRONMENT": service["environment_id"],
        "SERVICE_BINDING": canonical_json(service).decode(),
        "DOMAIN_BINDING": canonical_json(domain).decode(),
        "PLATFORM_LOCK": canonical_json(
            ["aep.local", service["deployment_id"], service["environment_id"]]
        ).decode(),
        "LIFECYCLE_LOCK": canonical_json(
            ["aep.lifecycle", service["deployment_id"], service["environment_id"]]
        ).decode(),
    }
    main = writer.COMMIT_BODY
    for name, value in bindings.items():
        main = main.replace("@" + name + "@", sql.Literal(value).as_string(connection))
    main = main.replace("@WORKER_CHECKS@", authority.worker_record_checks())
    return (
        authority.STORED_BODY,
        writer.CANONICAL_BODY,
        authority.worker_bytes_body(),
        authority.payload_bytes_body(),
        authority.payload_bytes_body("initial_payload"),
        authority.payload_bytes_body("authority"),
        authority.AUTHORITY_STORED_BODY,
        authority.payload_bytes_body("observation"),
        authority.SOURCE_IDENTITY_BODY,
        authority.SOURCE_BODY,
        authority.human_body(),
        writer.WRITE_BODY,
        main,
    )


def _authority(connection, bindings, service, deployment_id, environment_id):
    _require(connection.info.transaction_status is TransactionStatus.INTRANS)
    service = validate_binding(
        service, bindings, deployment_id=deployment_id, environment_id=environment_id
    )
    domain = bindings["application"]
    observed = connection.execute(
        "SELECT session_user,current_user,current_database(),pg_get_userbyid(datdba) "
        "FROM pg_catalog.pg_database WHERE datname=current_database()"
    ).fetchone()
    _require(
        observed
        == (
            domain["migration_role"],
            domain["owner_role"],
            "application_db",
            domain["owner_role"],
        )
    )
    for role, login in (
        (domain["owner_role"], False),
        (service["case_command_control_role"], True),
    ):
        _require(
            connection.execute(
                "SELECT rolcanlogin,rolsuper,rolbypassrls,rolcreatedb,rolcreaterole,rolinherit,rolreplication "
                "FROM pg_catalog.pg_roles WHERE rolname=%s",
                (role,),
            ).fetchone()
            == (login, False, False, False, False, False, False)
        )
    _require(
        connection.execute(
            "SELECT count(*) FROM pg_catalog.pg_auth_members "
            "WHERE member=pg_catalog.to_regrole(%s)",
            (service["case_command_control_role"],),
        ).fetchone()
        == (0,)
    )
    connection.execute("SET LOCAL search_path=pg_catalog")
    return domain, service


def install_schema(connection, bindings, service, *, deployment_id, environment_id):
    """Install exactly once or verify exact existing bytes; never repair catalog drift."""
    domain, service = _authority(connection, bindings, service, deployment_id, environment_id)
    present = connection.execute(
        "SELECT count(*) FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace "
        "WHERE n.nspname='aep' AND p.proname=ANY(%s::text[])",
        ([item[0] for item in FUNCTIONS],),
    ).fetchone()[0]
    if present:
        verify_schema(
            connection,
            bindings,
            service,
            deployment_id=deployment_id,
            environment_id=environment_id,
        )
        return
    for (name, arguments, returns, definer), body in zip(
        FUNCTIONS, _bodies(connection, domain, service), strict=True
    ):
        connection.execute(
            sql.SQL(
                "CREATE FUNCTION aep.{}({}) RETURNS {} LANGUAGE plpgsql {} "
                "SET search_path=pg_catalog,pg_temp AS {}"
            ).format(
                sql.Identifier(name),
                sql.SQL(arguments),
                sql.SQL(returns),
                sql.SQL("SECURITY DEFINER" if definer else "SECURITY INVOKER"),
                sql.Literal(body),
            )
        )
        signature = sql.SQL(_signature(name, arguments))
        connection.execute(sql.SQL("REVOKE ALL ON FUNCTION {} FROM PUBLIC").format(signature))
        if definer:
            connection.execute(
                sql.SQL("GRANT EXECUTE ON FUNCTION {} TO {}").format(
                    signature, sql.Identifier(service["case_command_control_role"])
                )
            )
    connection.execute(
        sql.SQL("GRANT USAGE ON SCHEMA aep TO {}").format(
            sql.Identifier(service["case_command_control_role"])
        )
    )
    verify_schema(
        connection, bindings, service, deployment_id=deployment_id, environment_id=environment_id
    )


def verify_schema(connection, bindings, service, *, deployment_id, environment_id):
    """Check closed function inventory, exact bodies, owner, configuration and ACLs."""
    domain, service = _authority(connection, bindings, service, deployment_id, environment_id)
    names = [item[0] for item in FUNCTIONS]
    _require(
        connection.execute(
            "SELECT count(*) FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace "
            "WHERE n.nspname='aep' AND p.proname=ANY(%s::text[])",
            (names,),
        ).fetchone()
        == (len(FUNCTIONS),)
    )
    for (name, arguments, returns, definer), body in zip(
        FUNCTIONS, _bodies(connection, domain, service), strict=True
    ):
        signature = _signature(name, arguments)
        row = connection.execute(
            "SELECT p.prosrc,p.prosecdef,p.proconfig,pg_get_userbyid(p.proowner),l.lanname,"
            "p.prokind,p.provolatile,p.proparallel,p.proleakproof,p.proisstrict,p.proretset,"
            "format_type(p.prorettype,NULL) FROM pg_catalog.pg_proc p "
            "JOIN pg_catalog.pg_language l ON l.oid=p.prolang WHERE p.oid=to_regprocedure(%s)",
            (signature,),
        ).fetchone()
        _require(
            row
            == (
                body,
                definer,
                ["search_path=pg_catalog, pg_temp"],
                domain["owner_role"],
                "plpgsql",
                "f",
                "v",
                "u",
                False,
                False,
                False,
                returns,
            )
        )
        grants = connection.execute(
            "SELECT CASE WHEN x.grantee=0 THEN 'PUBLIC' ELSE pg_get_userbyid(x.grantee) END,"
            "x.privilege_type,x.is_grantable FROM pg_catalog.pg_proc p,"
            "LATERAL aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) x "
            "WHERE p.oid=to_regprocedure(%s) AND x.grantee<>p.proowner ORDER BY 1,2",
            (signature,),
        ).fetchall()
        _require(
            grants
            == ([(service["case_command_control_role"], "EXECUTE", False)] if definer else [])
        )
    for table in TABLES:
        _require(
            connection.execute(
                "SELECT relrowsecurity,relforcerowsecurity,pg_get_userbyid(relowner) "
                "FROM pg_catalog.pg_class WHERE oid=to_regclass(%s)",
                ("aep." + table,),
            ).fetchone()
            == (True, True, domain["owner_role"])
        )
        for prefix in PREFIXES:
            _require(
                connection.execute(
                    "SELECT has_table_privilege(%s,%s,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')",
                    (service[prefix + "_role"], "aep." + table),
                ).fetchone()
                == (False,)
            )
