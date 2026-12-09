"""Exact source-owned M59 artifact destination catalogs; never a live learned baseline."""

from ai_support.artifact_destinations.migration import COLUMNS, CONSTRAINTS, FUNCTIONS, TRIGGERS


def _require(value):
    if not value:
        raise ValueError("artifact_destination_schema_unresolved")


def verify_schema(connection, owner, runtime):
    """Inspect exact source-owned definitions, never learn them from live state."""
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
        predicate = "((tenant_id = NULLIF(current_setting('aep.tenant_id'::text, true), ''::text)) AND (application_project_id = NULLIF(current_setting('aep.project_id'::text, true), ''::text)))"
        _require(
            connection.execute(
                "SELECT polname,polcmd,polpermissive,polroles,pg_get_expr(polqual,polrelid,false),pg_get_expr(polwithcheck,polrelid,false) "
                "FROM pg_policy WHERE polrelid=to_regclass(%s) ORDER BY polname",
                (relation,),
            ).fetchall()
            == [("scoped", "*", True, [0], predicate, predicate)]
        )
        _require(
            connection.execute(
                "SELECT pg_get_userbyid(a.grantee),a.privilege_type,a.is_grantable FROM pg_class c, "
                "LATERAL aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) a "
                "WHERE c.oid=to_regclass(%s) AND a.grantee<>c.relowner ORDER BY 1,2",
                (relation,),
            ).fetchall()
            == [(runtime, "INSERT", False), (runtime, "SELECT", False)]
        )
        _require(
            connection.execute(
                "SELECT col.attname,pg_get_userbyid(a.grantee),a.privilege_type,a.is_grantable "
                "FROM pg_attribute col JOIN pg_class c ON c.oid=col.attrelid, "
                "LATERAL aclexplode(col.attacl) a WHERE c.oid=to_regclass(%s) AND a.grantee<>c.relowner ORDER BY 1,2,3",
                (relation,),
            ).fetchall()
            == (
                [("revision", runtime, "UPDATE", False)]
                if table == "artifact_destination_heads"
                else []
            )
        )
        _require(
            connection.execute(
                "SELECT conname,pg_get_constraintdef(oid,false),convalidated,conenforced,condeferrable,condeferred "
                "FROM pg_constraint WHERE conrelid=to_regclass(%s) AND contype NOT IN ('n','t') ORDER BY conname",
                (relation,),
            ).fetchall()
            == [
                (name, definition, True, True, False, False)
                for name, definition in sorted(CONSTRAINTS[table].items())
            ]
        )
        _require(
            connection.execute(
                "SELECT c.conname,c.convalidated,c.conenforced,c.condeferrable,c.condeferred,"
                "t.tgname,t.tgrelid=c.conrelid,t.tgdeferrable,t.tginitdeferred "
                "FROM pg_constraint c LEFT JOIN pg_trigger t ON t.tgconstraint=c.oid "
                "WHERE c.conrelid=to_regclass(%s) AND c.contype='t' ORDER BY c.conname,t.tgname",
                (relation,),
            ).fetchall()
            == (
                [
                    (
                        "artifact_destination_revision_committed",
                        True,
                        True,
                        True,
                        True,
                        "artifact_destination_revision_committed",
                        True,
                        True,
                        True,
                    )
                ]
                if table == "artifact_destination_revisions"
                else []
            )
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
            == (len(unique) + (table == "artifact_destination_heads"),)
        )
        if table == "artifact_destination_heads":
            _require(
                connection.execute(
                    "SELECT pg_get_indexdef(i.indexrelid),i.indisunique,i.indisvalid,i.indisready,i.indislive,i.indimmediate "
                    "FROM pg_index i WHERE i.indexrelid='aep.artifact_destination_page'::regclass"
                ).fetchone()
                == (
                    "CREATE INDEX artifact_destination_page ON aep.artifact_destination_heads USING btree (tenant_id, application_project_id, page_key)",
                    False,
                    True,
                    True,
                    True,
                    True,
                )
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
        expected = sorted(TRIGGERS[table])
        _require(
            connection.execute(
                "SELECT t.tgname,p.proname,t.tgtype,t.tgenabled IN ('O','A'),t.tgdeferrable,t.tginitdeferred,"
                "t.tgqual IS NULL,t.tgnargs,t.tgattr::text,n.nspname,t.tgfoid=to_regprocedure('aep.'||p.proname||'()') "
                "FROM pg_trigger t JOIN pg_proc p ON p.oid=t.tgfoid JOIN pg_namespace n ON n.oid=p.pronamespace "
                "WHERE t.tgrelid=to_regclass(%s) AND NOT t.tgisinternal ORDER BY t.tgname",
                (relation,),
            ).fetchall()
            == [
                (name, function, mask, True, deferred, initial, True, 0, "", "aep", True)
                for name, function, mask, deferred, initial in expected
            ]
        )
        _require(
            connection.execute(
                "SELECT count(*) FROM pg_rewrite WHERE ev_class=to_regclass(%s)", (relation,)
            ).fetchone()
            == (0,)
        )
    for name, body in FUNCTIONS.items():
        signature = "aep." + name + "()"
        _require(
            connection.execute(
                "SELECT p.prosrc,p.prosecdef,p.proconfig,p.provolatile,p.prorettype::regtype::text,l.lanname,"
                "pg_get_userbyid(p.proowner),p.proargnames,p.proisstrict,p.proretset,p.proleakproof,p.proparallel,p.pronargdefaults "
                "FROM pg_proc p JOIN pg_language l ON l.oid=p.prolang WHERE p.oid=to_regprocedure(%s)",
                (signature,),
            ).fetchone()
            == (
                body,
                False,
                ["search_path=pg_catalog, pg_temp"],
                "v",
                "trigger",
                "plpgsql",
                owner,
                None,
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
            == []
        )
        _require(
            connection.execute(
                "SELECT has_function_privilege(%s,%s,'EXECUTE')", (runtime, signature)
            ).fetchone()
            == (False,)
        )
