"""Finite unnumbered Case-original schema and source-derived catalog verifier.

This contribution requires existing protected migration custody. It neither
registers a migration nor changes the thirty-source accounting inventory.
"""

from __future__ import annotations

import re

from psycopg import sql
from psycopg.pq import TransactionStatus

from ai_support.cases import notification_original_records as records
from ai_support.cases import notification_original_sql as bodies
from ai_support.contracts import canonical_json

TABLE = "case_notification_originals"
COLUMNS = (
    ("tenant_id", "text"),
    ("application_project_id", "text"),
    ("case_id", "text"),
    ("generation", "bigint"),
    ("command_id", "text"),
    ("workflow_binding_id", "text"),
    ("record", "jsonb"),
    ("canonical_bytes", "bytea"),
    ("record_digest", "text"),
)
FUNCTIONS = (
    ("case_notification_flat_bytes", "value jsonb", "jsonb", "bytea", True),
    (
        "case_notification_expected",
        "tenant text,project text,identity text",
        "text,text,text",
        "jsonb",
        True,
    ),
    ("case_notification_guard", "", "", "trigger", False),
    ("case_notification_consistency", "", "", "trigger", False),
    ("case_notification_immutable", "", "", "trigger", False),
)
TRIGGERS = (
    (TABLE, "notification_insert", "BEFORE INSERT", "case_notification_guard", 7, False),
    (
        TABLE,
        "notification_immutable",
        "BEFORE UPDATE OR DELETE",
        "case_notification_immutable",
        27,
        False,
    ),
    (TABLE, "notification_truncate", "BEFORE TRUNCATE", "case_notification_immutable", 34, False),
    (TABLE, "notification_complete", "AFTER INSERT", "case_notification_consistency", 5, True),
    (
        "case_intakes",
        "notification_complete",
        "AFTER INSERT",
        "case_notification_consistency",
        5,
        True,
    ),
)
SCOPE = "tenant_id=nullif(current_setting('aep.tenant_id',true),'') AND application_project_id=nullif(current_setting('aep.project_id',true),'')"
SCOPE_EXPRESSION = "((tenant_id = NULLIF(current_setting('aep.tenant_id'::text, true), ''::text)) AND (application_project_id = NULLIF(current_setting('aep.project_id'::text, true), ''::text)))"
CONSTRAINTS = {
    **{TABLE + "_" + name + "_not_null": ("n", [name], None, None) for name, _ in COLUMNS},
    "notification_complete": ("t", [], None, None),
    "case_notification_primary": (
        "p",
        ["tenant_id", "application_project_id", "case_id", "generation"],
        None,
        None,
    ),
    "case_notification_command": (
        "u",
        ["tenant_id", "application_project_id", "command_id"],
        None,
        None,
    ),
    "case_notification_workflow": (
        "u",
        ["tenant_id", "application_project_id", "workflow_binding_id"],
        None,
        None,
    ),
    "case_notification_intake": (
        "f",
        ["tenant_id", "application_project_id", "case_id"],
        "case_intakes",
        ["tenant_id", "application_project_id", "case_id"],
    ),
}


def _require(condition):
    if not condition:
        raise ValueError("Case notification original schema unavailable")


def _authority(connection, runtime):
    _require(connection.info.transaction_status is TransactionStatus.INTRANS)
    _require(type(runtime) is str and re.fullmatch(r"[a-z][a-z0-9_]{0,62}", runtime) is not None)
    row = connection.execute(
        "SELECT session_user,current_user,current_database(),pg_get_userbyid(datdba) "
        "FROM pg_catalog.pg_database WHERE datname=current_database()"
    ).fetchone()
    _require(row is not None and row[2] == "application_db" and row[1] == row[3])
    owner = row[1]
    _require(row[0] != owner and runtime not in {row[0], owner})
    _require(
        connection.execute("SELECT pg_has_role(session_user,current_user,'SET')").fetchone()
        == (True,)
    )
    for role, login in ((owner, False), (runtime, True)):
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
            "SELECT count(*) FROM pg_catalog.pg_auth_members WHERE member=to_regrole(%s)",
            (runtime,),
        ).fetchone()
        == (0,)
    )
    return owner


def function_bodies(connection):
    expected = bodies.EXPECTED_BODY.replace(
        "@FIXED@",
        sql.Literal(canonical_json(records.fixed_fields()).decode()).as_string(connection),
    )
    guard = bodies.GUARD_BODY
    for name, values in (
        ("DIGESTS", records._DIGESTS),
        ("NUMBERS", records._NUMBERS),
        ("NULLABLE", records._NULLABLE),
    ):
        guard = guard.replace("@" + name + "@", sql.Literal(sorted(values)).as_string(connection))
    return (bodies.FLAT_BODY, expected, guard, bodies.CONSISTENCY_BODY, bodies.IMMUTABLE_BODY)


def install_schema(connection, runtime):
    """Create the fixed contribution once; any partial/drifted replay refuses."""
    _authority(connection, runtime)
    present = connection.execute(
        "SELECT to_regclass('aep.case_notification_originals') IS NOT NULL OR EXISTS("
        "SELECT 1 FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace "
        "WHERE n.nspname='aep' AND p.proname=ANY(%s::text[]))",
        ([row[0] for row in FUNCTIONS],),
    ).fetchone()[0]
    if present:
        verify_case_notification_original(connection, runtime)
        return
    connection.execute(
        sql.SQL(
            "CREATE TABLE aep.{} ({}, CONSTRAINT case_notification_primary PRIMARY KEY(tenant_id,application_project_id,case_id,generation), CONSTRAINT case_notification_command UNIQUE(tenant_id,application_project_id,command_id), CONSTRAINT case_notification_workflow UNIQUE(tenant_id,application_project_id,workflow_binding_id), CONSTRAINT case_notification_intake FOREIGN KEY(tenant_id,application_project_id,case_id) REFERENCES aep.case_intakes(tenant_id,application_project_id,case_id))"
        ).format(
            sql.Identifier(TABLE),
            sql.SQL(",").join(
                sql.SQL("{} {} NOT NULL").format(sql.Identifier(name), sql.SQL(kind))
                for name, kind in COLUMNS
            ),
        )
    )
    connection.execute(
        sql.SQL("ALTER TABLE aep.{} ENABLE ROW LEVEL SECURITY").format(sql.Identifier(TABLE))
    )
    connection.execute(
        sql.SQL("ALTER TABLE aep.{} FORCE ROW LEVEL SECURITY").format(sql.Identifier(TABLE))
    )
    for name, command, clause in (
        ("notification_read", "SELECT", "USING"),
        ("notification_insert", "INSERT", "WITH CHECK"),
    ):
        connection.execute(
            sql.SQL("CREATE POLICY {} ON aep.{} FOR {} TO {} {} ({})").format(
                sql.Identifier(name),
                sql.Identifier(TABLE),
                sql.SQL(command),
                sql.Identifier(runtime),
                sql.SQL(clause),
                sql.SQL(SCOPE),
            )
        )
    connection.execute(
        sql.SQL("GRANT SELECT,INSERT ON aep.{} TO {}").format(
            sql.Identifier(TABLE), sql.Identifier(runtime)
        )
    )
    for (name, arguments, signature, returns, callable_), body in zip(
        FUNCTIONS, function_bodies(connection), strict=True
    ):
        connection.execute(
            sql.SQL(
                "CREATE FUNCTION aep.{}({}) RETURNS {} LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS {}"
            ).format(sql.Identifier(name), sql.SQL(arguments), sql.SQL(returns), sql.Literal(body))
        )
        function = sql.SQL("aep.{}({})").format(sql.Identifier(name), sql.SQL(signature))
        connection.execute(sql.SQL("REVOKE ALL ON FUNCTION {} FROM PUBLIC").format(function))
        if callable_:
            connection.execute(
                sql.SQL("GRANT EXECUTE ON FUNCTION {} TO {}").format(
                    function, sql.Identifier(runtime)
                )
            )
    for table, name, event, function, _, deferred in TRIGGERS:
        connection.execute(
            sql.SQL(
                "CREATE {}TRIGGER {} {} ON aep.{} {} FOR EACH {} EXECUTE FUNCTION aep.{}()"
            ).format(
                sql.SQL("CONSTRAINT " if deferred else ""),
                sql.Identifier(name),
                sql.SQL(event),
                sql.Identifier(table),
                sql.SQL("DEFERRABLE INITIALLY DEFERRED" if deferred else ""),
                sql.SQL("STATEMENT" if "TRUNCATE" in event else "ROW"),
                sql.Identifier(function),
            )
        )
    verify_case_notification_original(connection, runtime)


def verify_case_notification_original(connection, runtime):
    """Check every owned column, constraint/index, trigger, function, policy and ACL."""
    owner = _authority(connection, runtime)
    _require(
        connection.execute(
            "SELECT relkind,relpersistence,relrowsecurity,relforcerowsecurity,pg_get_userbyid(relowner),relispartition FROM pg_catalog.pg_class WHERE oid=to_regclass('aep.case_notification_originals')"
        ).fetchone()
        == ("r", "p", True, True, owner, False)
    )
    _require(
        connection.execute(
            "SELECT count(*) FROM pg_catalog.pg_inherits WHERE inhrelid='aep.case_notification_originals'::regclass OR inhparent='aep.case_notification_originals'::regclass"
        ).fetchone()
        == (0,)
    )
    columns = connection.execute(
        "SELECT attname,format_type(atttypid,atttypmod),attnotnull,attidentity,attgenerated,atthasdef,attacl FROM pg_catalog.pg_attribute WHERE attrelid='aep.case_notification_originals'::regclass AND attnum>0 AND NOT attisdropped ORDER BY attnum"
    ).fetchall()
    _require(columns == [(name, kind, True, "", "", False, None) for name, kind in COLUMNS])
    constraints = connection.execute(
        "SELECT c.conname,c.contype,ARRAY(SELECT a.attname::text FROM unnest(c.conkey) WITH ORDINALITY k(n,p) JOIN pg_catalog.pg_attribute a ON a.attrelid=c.conrelid AND a.attnum=k.n ORDER BY k.p),r.relname,CASE WHEN c.contype='f' THEN ARRAY(SELECT a.attname::text FROM unnest(c.confkey) WITH ORDINALITY k(n,p) JOIN pg_catalog.pg_attribute a ON a.attrelid=c.confrelid AND a.attnum=k.n ORDER BY k.p) END,c.condeferrable,c.condeferred,c.convalidated,c.conenforced,c.confupdtype,c.confdeltype,c.confmatchtype FROM pg_catalog.pg_constraint c LEFT JOIN pg_catalog.pg_class r ON r.oid=c.confrelid WHERE c.conrelid='aep.case_notification_originals'::regclass ORDER BY c.conname"
    ).fetchall()
    _require(
        connection.execute(
            "SELECT count(*) FROM pg_catalog.pg_constraint WHERE conrelid='aep.case_notification_originals'::regclass AND contype='f' AND confrelid<>'aep.case_intakes'::regclass"
        ).fetchone()
        == (0,)
    )
    _require(
        constraints
        == [
            (
                name,
                *values,
                values[0] == "t",
                values[0] == "t",
                True,
                True,
                *("aas" if values[0] == "f" else (" ", " ", " ")),
            )
            for name, values in sorted(CONSTRAINTS.items())
        ]
    )
    indexes = connection.execute(
        "SELECT c.relname,i.indisvalid,i.indisready,i.indisunique,i.indisprimary,i.indpred IS NULL,i.indexprs IS NULL,am.amname,pg_get_indexdef(i.indexrelid) FROM pg_catalog.pg_index i JOIN pg_catalog.pg_class c ON c.oid=i.indexrelid JOIN pg_catalog.pg_am am ON am.oid=c.relam WHERE i.indrelid='aep.case_notification_originals'::regclass ORDER BY c.relname"
    ).fetchall()
    _require(
        indexes
        == [
            (
                name,
                True,
                True,
                True,
                kind == "p",
                True,
                True,
                "btree",
                "CREATE UNIQUE INDEX "
                + name
                + " ON aep.case_notification_originals USING btree ("
                + ", ".join(keys)
                + ")",
            )
            for name, (kind, keys, _, _) in sorted(CONSTRAINTS.items())
            if kind in {"p", "u"}
        ]
    )
    policies = connection.execute(
        "SELECT polname,polcmd,polpermissive,ARRAY(SELECT pg_get_userbyid(r) FROM unnest(polroles) r),pg_get_expr(polqual,polrelid),pg_get_expr(polwithcheck,polrelid) FROM pg_catalog.pg_policy WHERE polrelid='aep.case_notification_originals'::regclass ORDER BY polname"
    ).fetchall()
    _require(
        policies
        == [
            ("notification_insert", "a", True, [runtime], None, SCOPE_EXPRESSION),
            ("notification_read", "r", True, [runtime], SCOPE_EXPRESSION, None),
        ]
    )
    grants = connection.execute(
        "SELECT CASE WHEN x.grantee=0 THEN 'PUBLIC' ELSE pg_get_userbyid(x.grantee) END,x.privilege_type,x.is_grantable FROM pg_catalog.pg_class c,LATERAL aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) x WHERE c.oid='aep.case_notification_originals'::regclass AND x.grantee<>c.relowner ORDER BY 1,2"
    ).fetchall()
    _require(grants == [(runtime, "INSERT", False), (runtime, "SELECT", False)])
    names = [row[0] for row in FUNCTIONS]
    _require(
        connection.execute(
            "SELECT count(*) FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='aep' AND p.proname=ANY(%s::text[])",
            (names,),
        ).fetchone()
        == (len(FUNCTIONS),)
    )
    for (name, declarations, arguments, returns, callable_), body in zip(
        FUNCTIONS, function_bodies(connection), strict=True
    ):
        signature = "aep." + name + "(" + arguments + ")"
        _require(
            connection.execute(
                "SELECT p.prosrc,p.prosecdef,p.proconfig,pg_get_userbyid(p.proowner),l.lanname,p.prokind,p.provolatile,p.proparallel,p.proleakproof,p.proisstrict,p.proretset,format_type(p.prorettype,NULL),p.proargnames,p.pronargdefaults,p.proargmodes FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_language l ON l.oid=p.prolang WHERE p.oid=to_regprocedure(%s)",
                (signature,),
            ).fetchone()
            == (
                body,
                False,
                ["search_path=pg_catalog, pg_temp"],
                owner,
                "plpgsql",
                "f",
                "v",
                "u",
                False,
                False,
                False,
                returns,
                [argument.split()[0] for argument in declarations.split(",")]
                if declarations
                else None,
                0,
                None,
            )
        )
        grants = connection.execute(
            "SELECT CASE WHEN x.grantee=0 THEN 'PUBLIC' ELSE pg_get_userbyid(x.grantee) END,x.privilege_type,x.is_grantable FROM pg_catalog.pg_proc p,LATERAL aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) x WHERE p.oid=to_regprocedure(%s) AND x.grantee<>p.proowner ORDER BY 1,2",
            (signature,),
        ).fetchall()
        _require(grants == ([(runtime, "EXECUTE", False)] if callable_ else []))
    observed = connection.execute(
        "SELECT c.relname,t.tgname,p.proname,pn.nspname,t.tgtype,t.tgenabled,t.tgdeferrable,t.tginitdeferred,t.tgnargs,t.tgargs,t.tgqual IS NULL,t.tgattr::text,t.tgoldtable,t.tgnewtable,t.tgparentid FROM pg_catalog.pg_trigger t JOIN pg_catalog.pg_class c ON c.oid=t.tgrelid JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace JOIN pg_catalog.pg_proc p ON p.oid=t.tgfoid JOIN pg_catalog.pg_namespace pn ON pn.oid=p.pronamespace WHERE n.nspname='aep' AND NOT t.tgisinternal AND (c.relname='case_notification_originals' OR (c.relname='case_intakes' AND t.tgname='notification_complete')) ORDER BY c.relname,t.tgname"
    ).fetchall()
    _require(
        observed
        == sorted(
            (
                table,
                name,
                function,
                "aep",
                kind,
                "O",
                deferred,
                deferred,
                0,
                b"",
                True,
                "",
                None,
                None,
                0,
            )
            for table, name, _, function, kind, deferred in TRIGGERS
        )
    )
