"""Create-only owner preparation; root separately owns numbered registration."""

import re

from psycopg import sql

from ai_support.task_context.inputs import require
from ai_support.task_context.schema import (
    CONSTRAINTS,
    DDL,
    INTEGER_FIELDS,
    JSON_FIELDS,
    TABLE_BYTES,
    TABLE_FIELDS,
    TABLES,
)
from ai_support.task_context.store import owner_transaction
from ai_support.task_context.transitions import FUNCTIONS, signatures, statements

POLICY = "aep.task_context_scope(tenant_id, application_project_id, principal_id)"


def trigger_profile(table):
    result = {
        "task_context_no_truncate": (34, "task_context_immutable", False, False),
    }
    if table == "task_context_heads":
        result["task_context_head"] = (23, "task_context_head_guard", False, False)
        result["task_context_no_delete"] = (11, "task_context_immutable", False, False)
    else:
        result["task_context_insert"] = (7, "task_context_row_guard", False, False)
        result["task_context_no_change"] = (27, "task_context_immutable", False, False)
    if table in ("task_context_input_receipts", "task_working_state_admissions"):
        result["task_context_complete"] = (5, "task_context_complete", True, True)
    return result


def _revoke(connection, kind, name):
    target = sql.Identifier("aep", name) if kind == "TABLE" else sql.SQL("aep." + name)
    connection.execute(sql.SQL("REVOKE ALL ON " + kind + " {} FROM PUBLIC").format(target))
    catalog, column = ("pg_class", "relacl") if kind == "TABLE" else ("pg_proc", "proacl")
    cast = "regclass" if kind == "TABLE" else "regprocedure"
    roles = connection.execute(
        "SELECT DISTINCT r.rolname FROM pg_catalog."
        + catalog
        + " o CROSS JOIN LATERAL aclexplode(o."
        + column
        + ") a JOIN pg_catalog.pg_roles r ON r.oid=a.grantee WHERE o.oid=%s::"
        + cast
        + " AND r.rolname<>current_user",
        ("aep." + name,),
    ).fetchall()
    for (role,) in roles:
        connection.execute(
            sql.SQL("REVOKE ALL ON " + kind + " {} FROM {}").format(target, sql.Identifier(role))
        )


def install_foundation_schema(connection):
    owner_transaction(connection)
    for table in TABLES:
        require(
            connection.execute("SELECT to_regclass(%s)", ("aep." + table,)).fetchone() == (None,),
            "authority_unavailable",
        )
    require(
        connection.execute(
            "SELECT count(*) FROM pg_catalog.pg_proc WHERE pronamespace='aep'::regnamespace AND proname LIKE 'task_context_%%'"
        ).fetchone()
        == (0,),
        "authority_unavailable",
    )
    with connection.transaction():
        connection.execute(DDL)
        for statement in statements():
            connection.execute(statement)
        for table in TABLES:
            target = sql.Identifier("aep", table)
            connection.execute(sql.SQL("ALTER TABLE {} ENABLE ROW LEVEL SECURITY").format(target))
            connection.execute(sql.SQL("ALTER TABLE {} FORCE ROW LEVEL SECURITY").format(target))
            connection.execute(
                sql.SQL(
                    "CREATE POLICY task_context_scope ON {} USING ("
                    + POLICY
                    + ") WITH CHECK ("
                    + POLICY
                    + ")"
                ).format(target)
            )
            for name, (kind, function, deferred, _) in trigger_profile(table).items():
                if deferred:
                    statement = (
                        "CREATE CONSTRAINT TRIGGER "
                        + name
                        + " AFTER INSERT ON {} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION aep."
                        + function
                        + "()"
                    )
                else:
                    event = {
                        34: "TRUNCATE",
                        23: "INSERT OR UPDATE",
                        11: "DELETE",
                        7: "INSERT",
                        27: "UPDATE OR DELETE",
                    }[kind]
                    level = "STATEMENT" if kind == 34 else "ROW"
                    statement = (
                        "CREATE TRIGGER "
                        + name
                        + " BEFORE "
                        + event
                        + " ON {} FOR EACH "
                        + level
                        + " EXECUTE FUNCTION aep."
                        + function
                        + "()"
                    )
                connection.execute(sql.SQL(statement).format(target))
            _revoke(connection, "TABLE", table)
        for signature in signatures():
            _revoke(connection, "FUNCTION", signature)
        verify_foundation_schema(connection)


def _normal(value):
    return re.sub(r"\s+", "", value).replace('"', "").replace("aep.", "").lower()


def _declared_constraints(table):
    """Derive names, kinds and columns only from the fixed DDL constants."""
    result = {}
    for index, definition in enumerate(CONSTRAINTS[table]):
        kind = {"PRIMARY": "p", "UNIQUE": "u", "FOREIGN": "f"}[definition.split()[0]]
        columns = definition.split("(", 1)[1].split(")", 1)[0].split(",")
        target = re.search(r"REFERENCES aep\.([a-z_]+)\(", definition)
        result[table + "_c" + str(index)] = {
            "kind": kind,
            "definition": _normal(definition),
            "columns": [TABLE_FIELDS[table].index(name.strip()) + 1 for name in columns],
            "deferred": "DEFERRABLE" in definition,
            "initially": "INITIALLY DEFERRED" in definition,
            "target": target.group(1) if target else None,
        }
    return result


def _verify_constraints(connection, table):
    declared = _declared_constraints(table)
    not_null = {table + "_" + name + "_not_null": name for name in TABLE_FIELDS[table]}
    require(all(len(name.encode("ascii")) <= 63 for name in not_null), "authority_unavailable")
    trigger_constraints = {
        name for name, (_, _, deferred, _) in trigger_profile(table).items() if deferred
    }
    rows = connection.execute(
        "SELECT oid,conname,contype,pg_get_constraintdef(oid,false),convalidated,conenforced,"
        "condeferrable,condeferred,conkey,conindid,confrelid,contypid,conparentid,"
        "conislocal,coninhcount,connoinherit,conperiod,connamespace='aep'::regnamespace "
        "FROM pg_constraint WHERE conrelid=%s::regclass ORDER BY conname",
        ("aep." + table,),
    ).fetchall()
    require(
        len(rows) == len(declared) + len(not_null) + len(trigger_constraints)
        and {row[1] for row in rows} == set(declared) | set(not_null) | trigger_constraints,
        "authority_unavailable",
    )
    trigger_oids = {}
    for (
        oid,
        name,
        kind,
        definition,
        validated,
        enforced,
        deferred,
        initially,
        columns,
        index_oid,
        foreign_oid,
        domain_oid,
        parent_oid,
        local,
        inherited_count,
        no_inherit,
        period,
        namespace,
    ) in rows:
        require(
            validated is True
            and enforced is True
            and namespace is True
            and domain_oid == 0
            and parent_oid == 0
            and local is True
            and inherited_count == 0
            and period is False,
            "authority_unavailable",
        )
        if name in declared:
            expected = declared[name]
            require(
                kind == expected["kind"]
                and _normal(definition) == expected["definition"]
                and columns == expected["columns"]
                and deferred is expected["deferred"]
                and initially is expected["initially"]
                and index_oid != 0
                and (foreign_oid != 0 if kind == "f" else foreign_oid == 0),
                "authority_unavailable",
            )
        elif name in not_null:
            column = not_null[name]
            require(
                kind == "n"
                and _normal(definition) == _normal("NOT NULL " + column)
                and columns == [TABLE_FIELDS[table].index(column) + 1]
                and deferred is False
                and initially is False
                and no_inherit is False
                and index_oid == 0
                and foreign_oid == 0,
                "authority_unavailable",
            )
        else:
            require(
                kind == "t"
                and columns is None
                and deferred is True
                and initially is True
                and no_inherit is True
                and index_oid == 0
                and foreign_oid == 0,
                "authority_unavailable",
            )
            trigger_oids[name] = oid
    _verify_constraint_indexes(connection, table, declared)
    for name, expected in declared.items():
        if expected["kind"] == "f":
            _verify_foreign_key_triggers(connection, table, name, expected)
    # Every internal trigger on an owned relation must be one of the exact
    # source foreign keys checked here (including the referenced-side pair).
    expected_internal = sum(
        2 * ((source == table) + (item["target"] == table))
        for source in TABLES
        for item in _declared_constraints(source).values()
        if item["kind"] == "f"
    )
    require(
        connection.execute(
            "SELECT count(*) FROM pg_trigger WHERE tgrelid=%s::regclass AND tgisinternal",
            ("aep." + table,),
        ).fetchone()
        == (expected_internal,),
        "authority_unavailable",
    )
    return trigger_oids


def _verify_constraint_indexes(connection, table, declared):
    actual = connection.execute(
        "SELECT c.conname,i.indrelid=c.conrelid,i.indisunique,i.indisprimary,"
        "i.indisvalid,i.indisready,i.indislive,i.indimmediate,i.indisexclusion,"
        "i.indnullsnotdistinct,i.indexprs IS NULL,i.indpred IS NULL,"
        "i.indnkeyatts=cardinality(c.conkey),i.indnatts=cardinality(c.conkey),"
        "ARRAY(SELECT key FROM unnest(i.indkey::smallint[]) key)=c.conkey,"
        "ix.relowner=tab.relowner,ix.relnamespace=tab.relnamespace,ix.relkind,am.amname "
        "FROM pg_constraint c JOIN pg_index i ON i.indexrelid=c.conindid "
        "JOIN pg_class ix ON ix.oid=i.indexrelid JOIN pg_class tab ON tab.oid=c.conrelid "
        "JOIN pg_am am ON am.oid=ix.relam "
        "WHERE c.conrelid=%s::regclass AND c.contype IN ('p','u') ORDER BY c.conname",
        ("aep." + table,),
    ).fetchall()
    expected = [
        (
            name,
            True,
            True,
            item["kind"] == "p",
            True,
            True,
            True,
            not item["deferred"],
            False,
            False,
            True,
            True,
            True,
            True,
            True,
            True,
            True,
            "i",
            "btree",
        )
        for name, item in sorted(declared.items())
        if item["kind"] in ("p", "u")
    ]
    require(actual == expected, "authority_unavailable")


def _verify_foreign_key_triggers(connection, table, name, expected):
    rows = connection.execute(
        "SELECT t.tgrelid=c.conrelid,"
        "t.tgconstrrelid=CASE WHEN t.tgrelid=c.conrelid THEN c.confrelid ELSE c.conrelid END,"
        "n.nspname,p.proname,t.tgtype,t.tgisinternal,t.tgenabled,t.tgdeferrable,t.tginitdeferred,"
        "t.tgqual IS NULL,t.tgnargs,octet_length(t.tgargs),t.tgattr::text,"
        "t.tgrelid IN (c.conrelid,c.confrelid),t.tgconstrindid=c.conindid,t.tgparentid=0,"
        "c.confrelid=%s::regclass,i.indrelid=c.confrelid,"
        "i.indisunique,i.indisvalid,i.indisready,i.indislive,i.indimmediate "
        "FROM pg_constraint c JOIN pg_trigger t ON t.tgconstraint=c.oid "
        "JOIN pg_proc p ON p.oid=t.tgfoid JOIN pg_namespace n ON n.oid=p.pronamespace "
        "JOIN pg_index i ON i.indexrelid=c.conindid "
        "WHERE c.conrelid=%s::regclass AND c.conname=%s ORDER BY p.proname",
        ("aep." + expected["target"], "aep." + table, name),
    ).fetchall()
    require(
        rows
        == [
            (
                child,
                True,
                "pg_catalog",
                function,
                mask,
                True,
                "O",
                expected["deferred"],
                expected["initially"],
                True,
                0,
                0,
                "",
                True,
                True,
                True,
                True,
                True,
                True,
                True,
                True,
                True,
                True,
            )
            for child, function, mask in (
                (True, "RI_FKey_check_ins", 5),
                (True, "RI_FKey_check_upd", 17),
                (False, "RI_FKey_noaction_del", 9),
                (False, "RI_FKey_noaction_upd", 17),
            )
        ],
        "authority_unavailable",
    )


def verify_foundation_schema(connection):
    """Compare actual catalog state to source constants, never to prior DB state."""
    owner_transaction(connection)
    for table in TABLES:
        row = connection.execute(
            "SELECT c.relowner=(SELECT oid FROM pg_roles WHERE rolname=current_user),c.relrowsecurity,c.relforcerowsecurity,c.relkind,c.relpersistence,c.relispartition,c.relreplident,c.reloptions IS NULL,EXISTS (SELECT 1 FROM pg_rewrite WHERE ev_class=c.oid),EXISTS (SELECT 1 FROM pg_inherits WHERE inhrelid=c.oid OR inhparent=c.oid),EXISTS (SELECT 1 FROM pg_index i WHERE i.indrelid=c.oid AND NOT EXISTS (SELECT 1 FROM pg_constraint k WHERE k.conindid=i.indexrelid AND k.contype IN ('p','u'))),EXISTS (SELECT 1 FROM aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) a WHERE a.grantee<>c.relowner) FROM pg_class c WHERE c.oid=to_regclass(%s)",
            ("aep." + table,),
        ).fetchone()
        require(
            row == (True, True, True, "r", "p", False, "d", True, False, False, False, False),
            "authority_unavailable",
        )
        columns = connection.execute(
            "SELECT attname,format_type(atttypid,atttypmod),attnotnull,atthasdef,attidentity,attgenerated,attisdropped,attacl IS NULL,attcollation=(SELECT typcollation FROM pg_type WHERE oid=atttypid) FROM pg_attribute WHERE attrelid=%s::regclass AND attnum>0 ORDER BY attnum",
            ("aep." + table,),
        ).fetchall()
        expected = [
            (
                name,
                "bytea"
                if name in TABLE_BYTES[table]
                else "jsonb"
                if name in JSON_FIELDS
                else "bigint"
                if name in INTEGER_FIELDS
                else "text",
                True,
                False,
                "",
                "",
                False,
                True,
                True,
            )
            for name in TABLE_FIELDS[table]
        ]
        require(columns == expected, "authority_unavailable")
        policies = connection.execute(
            "SELECT polname,polpermissive,polroles,polcmd,pg_get_expr(polqual,polrelid),pg_get_expr(polwithcheck,polrelid) FROM pg_policy WHERE polrelid=%s::regclass",
            ("aep." + table,),
        ).fetchall()
        require(
            len(policies) == 1
            and policies[0][:4] == ("task_context_scope", True, [0], "*")
            and all(_normal(value) == _normal(POLICY) for value in policies[0][4:]),
            "authority_unavailable",
        )
        trigger_oids = _verify_constraints(connection, table)
        triggers = connection.execute(
            "SELECT t.tgname,t.tgtype,p.proname,t.tgdeferrable,t.tginitdeferred,t.tgenabled,p.pronamespace='aep'::regnamespace,t.tgnargs=0,octet_length(t.tgargs)=0,t.tgqual IS NULL,t.tgattr::text='',t.tgconstraint,t.tgconstrrelid=0,t.tgconstrindid=0,t.tgparentid=0 FROM pg_trigger t JOIN pg_proc p ON p.oid=t.tgfoid WHERE t.tgrelid=%s::regclass AND NOT t.tgisinternal",
            ("aep." + table,),
        ).fetchall()
        require(
            {
                name: (kind, function, deferred, initially)
                for name, kind, function, deferred, initially, enabled, *checks in triggers
                if enabled == "O"
                and checks[:5] == [True] * 5
                and checks[5] == trigger_oids.get(name, 0)
                and checks[6:] == [True] * 3
            }
            == trigger_profile(table)
            and len(triggers) == len(trigger_profile(table)),
            "authority_unavailable",
        )
    functions = connection.execute(
        "SELECT count(*) FROM pg_proc WHERE pronamespace='aep'::regnamespace AND proname LIKE 'task_context_%%'"
    ).fetchone()
    require(functions == (len(FUNCTIONS),), "authority_unavailable")
    for name, signature in zip(FUNCTIONS, signatures(), strict=True):
        _, result_type, body = FUNCTIONS[name]
        row = connection.execute(
            "SELECT prosrc,prosecdef,proconfig,proowner=(SELECT oid FROM pg_roles WHERE rolname=current_user),EXISTS (SELECT 1 FROM aclexplode(coalesce(proacl,acldefault('f',proowner))) a WHERE a.grantee<>proowner),prorettype::regtype::text,proretset,proisstrict,provolatile,proparallel,proleakproof,prokind,proargdefaults IS NULL,(SELECT lanname FROM pg_language WHERE oid=prolang) FROM pg_proc WHERE oid=to_regprocedure(%s)",
            ("aep." + signature,),
        ).fetchone()
        require(
            row is not None
            and row[0].strip() == body
            and row[1:]
            == (
                False,
                ["search_path=pg_catalog, pg_temp"],
                True,
                False,
                result_type,
                False,
                False,
                "v",
                "u",
                False,
                "f",
                True,
                "plpgsql",
            ),
            "authority_unavailable",
        )
