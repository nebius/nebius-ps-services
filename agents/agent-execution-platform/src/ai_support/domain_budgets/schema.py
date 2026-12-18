"""Fixed domain-budget catalogs; only application has authenticated provenance."""

from ai_support.db.allocation_inventory_migration import _role, expected_policies
from ai_support.domain_budgets.migration import COLUMNS, CONSTRAINTS
from ai_support.domain_budgets.transitions import FUNCTIONS, PRIMITIVES


def _require(value):
    if not value:
        raise ValueError("domain_budget_schema_unresolved")


def verify_schema(connection, owner, runtime, *, allocation_migration_role):
    """Inspect exact source-owned definitions, never learn them from live state."""
    owner_oid = None
    if allocation_migration_role is not None:
        _role(allocation_migration_role)
        _role(owner)
        _require(allocation_migration_role not in (owner, runtime))
        row = connection.execute("SELECT oid FROM pg_roles WHERE rolname=%s", (owner,)).fetchone()
        _require(type(row) is tuple and len(row) == 1 and type(row[0]) is int and row[0] > 0)
        owner_oid = row[0]
    for table, columns in COLUMNS.items():
        relation = "aep." + table
        _require(
            connection.execute(
                "SELECT relkind,relpersistence,relrowsecurity,relforcerowsecurity,relispartition,pg_get_userbyid(relowner) "
                "FROM pg_class WHERE oid=to_regclass(%s)",
                (relation,),
            ).fetchone()
            == ("r", "p", True, True, False, owner)
        )
        _require(
            connection.execute(
                "SELECT a.attname,t.typname,a.attnotnull,pg_get_expr(d.adbin,d.adrelid,false),a.attidentity,a.attgenerated "
                "FROM pg_attribute a JOIN pg_type t ON t.oid=a.atttypid "
                "LEFT JOIN pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum "
                "WHERE a.attrelid=to_regclass(%s) AND a.attnum>0 AND NOT a.attisdropped ORDER BY a.attnum",
                (relation,),
            ).fetchall()
            == [
                (
                    name,
                    {"bigint": "int8", "boolean": "bool", "text[]": "_text"}.get(kind, kind),
                    not nullable,
                    default,
                    "",
                    "",
                )
                for name, kind, nullable, default in columns
            ]
        )
        _require(
            connection.execute(
                "SELECT polname,polcmd,polpermissive,polroles,pg_get_expr(polqual,polrelid,false),pg_get_expr(polwithcheck,polrelid,false) "
                "FROM pg_policy WHERE polrelid=to_regclass(%s) ORDER BY polname",
                (relation,),
            ).fetchall()
            == expected_policies(
                table, owner_oid, allocation_migration_role=allocation_migration_role
            )
        )
        _require(
            connection.execute(
                "SELECT pg_get_userbyid(a.grantee),a.privilege_type,a.is_grantable FROM pg_class c, "
                "LATERAL aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) a "
                "WHERE c.oid=to_regclass(%s) AND a.grantee<>c.relowner ORDER BY 1,2",
                (relation,),
            ).fetchall()
            == [(runtime, "SELECT", False)]
        )
        _require(
            connection.execute(
                "SELECT count(*) FROM pg_attribute col JOIN pg_class c ON c.oid=col.attrelid, "
                "LATERAL aclexplode(col.attacl) a WHERE c.oid=to_regclass(%s) AND a.grantee<>c.relowner",
                (relation,),
            ).fetchone()
            == (0,)
        )
        _require(
            connection.execute(
                "SELECT conname,pg_get_constraintdef(oid,false),convalidated,conenforced,condeferrable,condeferred "
                "FROM pg_constraint WHERE conrelid=to_regclass(%s) AND contype<>'n' ORDER BY conname",
                (relation,),
            ).fetchall()
            == [
                (name, definition, True, True, False, False)
                for name, definition in sorted(CONSTRAINTS[table].items())
            ]
        )
        _require(
            connection.execute(
                "SELECT count(*) FROM pg_constraint WHERE conrelid=to_regclass(%s) AND contype='n' "
                "AND (NOT convalidated OR NOT conenforced OR condeferrable OR condeferred)",
                (relation,),
            ).fetchone()
            == (0,)
        )
        unique = sorted(
            name
            for name, definition in CONSTRAINTS[table].items()
            if definition.startswith(("PRIMARY KEY", "UNIQUE"))
        )
        _require(
            connection.execute(
                "SELECT c.conname,i.indisunique,i.indisvalid,i.indisready,i.indislive,i.indimmediate "
                "FROM pg_constraint c JOIN pg_index i ON i.indexrelid=c.conindid "
                "WHERE c.conrelid=to_regclass(%s) AND c.contype IN ('p','u') ORDER BY c.conname",
                (relation,),
            ).fetchall()
            == [(name, True, True, True, True, True) for name in unique]
        )
        _require(
            connection.execute(
                "SELECT count(*) FROM pg_index WHERE indrelid=to_regclass(%s)", (relation,)
            ).fetchone()
            == (len(unique),)
        )
        for name, definition in CONSTRAINTS[table].items():
            if not definition.startswith("FOREIGN KEY"):
                continue
            _require(
                connection.execute(
                    "SELECT t.tgrelid=c.conrelid,t.tgconstrrelid=CASE WHEN t.tgrelid=c.conrelid THEN c.confrelid ELSE c.conrelid END,"
                    "n.nspname,p.proname,t.tgtype,t.tgisinternal,t.tgenabled IN ('O','A'),t.tgdeferrable,t.tginitdeferred,"
                    "t.tgqual IS NULL,t.tgnargs,t.tgattr::text,t.tgrelid IN (c.conrelid,c.confrelid) "
                    "FROM pg_constraint c JOIN pg_trigger t ON t.tgconstraint=c.oid JOIN pg_proc p ON p.oid=t.tgfoid "
                    "JOIN pg_namespace n ON n.oid=p.pronamespace WHERE c.conrelid=to_regclass(%s) AND c.conname=%s ORDER BY p.proname",
                    (relation, name),
                ).fetchall()
                == [
                    (
                        child or f"REFERENCES aep.{table}(" in definition,
                        True,
                        "pg_catalog",
                        function,
                        mask,
                        True,
                        True,
                        False,
                        False,
                        True,
                        0,
                        "",
                        True,
                    )
                    for child, function, mask in (
                        (True, "RI_FKey_check_ins", 5),
                        (True, "RI_FKey_check_upd", 17),
                        (False, "RI_FKey_noaction_del", 9),
                        (False, "RI_FKey_noaction_upd", 17),
                    )
                ]
            )
        expected = [
            ("immutable", "budget_immutable", 27),
            ("immutable_truncate", "budget_immutable", 34),
        ]
        if table in {"budget_allocations", "budget_projects", "budget_envelopes"}:
            expected.append(("partition", "budget_partition", 7))
        _require(
            connection.execute(
                "SELECT t.tgname,p.proname,t.tgtype,t.tgenabled IN ('O','A'),t.tgdeferrable,t.tginitdeferred,"
                "t.tgqual IS NULL,t.tgnargs,t.tgattr::text,n.nspname,t.tgfoid=to_regprocedure('aep.'||p.proname||'()') "
                "FROM pg_trigger t JOIN pg_proc p ON p.oid=t.tgfoid JOIN pg_namespace n ON n.oid=p.pronamespace "
                "WHERE t.tgrelid=to_regclass(%s) AND NOT t.tgisinternal ORDER BY t.tgname",
                (relation,),
            ).fetchall()
            == [
                (name, function, mask, True, False, False, True, 0, "", "aep", True)
                for name, function, mask in expected
            ]
        )
        _require(
            connection.execute(
                "SELECT count(*) FROM pg_rewrite WHERE ev_class=to_regclass(%s)", (relation,)
            ).fetchone()
            == (0,)
        )
    for name, (arguments, result, language, volatility, definer, body) in (
        PRIMITIVES | FUNCTIONS
    ).items():
        parts = [part.strip().split() for part in arguments.split(",")] if arguments else []
        signature = "aep." + name + "(" + ",".join(part[1] for part in parts) + ")"
        _require(
            connection.execute(
                "SELECT p.prosrc,p.prosecdef,p.proconfig,p.provolatile,p.prorettype::regtype::text,l.lanname,"
                "pg_get_userbyid(p.proowner),p.proargnames,p.proisstrict,p.proretset,p.proleakproof,p.proparallel,p.pronargdefaults "
                "FROM pg_proc p JOIN pg_language l ON l.oid=p.prolang WHERE p.oid=to_regprocedure(%s)",
                (signature,),
            ).fetchone()
            == (
                body,
                definer,
                ["search_path=pg_catalog, pg_temp"],
                volatility[0].lower(),
                result,
                language,
                owner,
                [part[0] for part in parts] or None,
                False,
                False,
                False,
                "u",
                0,
            )
        )
        _require(
            connection.execute(
                "SELECT pg_get_userbyid(a.grantee),a.privilege_type,a.is_grantable FROM pg_proc p, "
                "LATERAL aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a "
                "WHERE p.oid=to_regprocedure(%s) AND a.grantee<>p.proowner ORDER BY 1,2",
                (signature,),
            ).fetchall()
            == ([(runtime, "EXECUTE", False)] if name == "budget_reserve" else [])
        )
        _require(
            connection.execute(
                "SELECT has_function_privilege(%s,%s,'EXECUTE')", (runtime, signature)
            ).fetchone()
            == (name == "budget_reserve",)
        )
