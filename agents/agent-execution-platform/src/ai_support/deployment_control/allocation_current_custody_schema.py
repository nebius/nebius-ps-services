"""Independent fixed application gate catalog; ordinary registration is separate."""

from psycopg import sql

from ai_support.domain_budgets.enrollment_records import require as _require

PREFIX = "allocation_current_"
COLUMNS = {
    "authorities": (
        ("deployment_id", "text", False),
        ("purpose", "bytea", False),
        ("purpose_sha256", "text", False),
    ),
    "heads": (
        ("deployment_id", "text", False),
        ("authority_sha256", "text", False),
        ("state", "text", False),
        ("revision", "bigint", False),
        ("record", "bytea", False),
        ("record_sha256", "text", False),
    ),
    "records": (
        ("deployment_id", "text", False),
        ("slot", "text", False),
        ("record", "bytea", False),
        ("record_sha256", "text", False),
    ),
}
KEYS = {
    "authorities": (
        ("pk", True, ("deployment_id",)),
        ("purpose_key", False, ("deployment_id", "purpose_sha256")),
    ),
    "heads": (("pk", True, ("deployment_id",)),),
    "records": (("pk", True, ("deployment_id", "slot")),),
}
FKS = {
    "authorities": (),
    "heads": (
        (
            "authority_fk",
            ("deployment_id", "authority_sha256"),
            "authorities",
            ("deployment_id", "purpose_sha256"),
        ),
    ),
    "records": (("authority_fk", ("deployment_id",), "authorities", ("deployment_id",)),),
}
PAYLOADS = {
    "authorities": (("purpose", "purpose_sha256", 32768),),
    "heads": (("record", "record_sha256", 32768),),
    "records": (("record", "record_sha256", 32768),),
}
TEXT_BODY = " SELECT length(value) BETWEEN 1 AND maximum "
RECORD_BODY = " SELECT octet_length(value) BETWEEN 1 AND maximum AND hash_ ~ '^[a-f0-9]{64}$' AND encode(sha256(value),'hex')=hash_ AND json_typeof(convert_from(value,'UTF8')::json)='object' "
GUARD_BODY = """
DECLARE expected bigint; value jsonb;
BEGIN
 IF TG_OP IN ('DELETE','TRUNCATE') OR (TG_OP='UPDATE' AND TG_TABLE_NAME<>'allocation_current_heads')
 THEN RAISE EXCEPTION 'allocation_current_immutable'; END IF;
 IF current_user<>$OWNER$ OR session_user<>$MIGRATION$
 THEN RAISE EXCEPTION 'allocation_current_owner'; END IF;
 expected:=hashtextextended('aep.budget.allocation:'||NEW.deployment_id,0);
 IF NOT EXISTS(SELECT 1 FROM pg_locks WHERE locktype='advisory' AND pid=pg_backend_pid()
   AND database=(SELECT oid FROM pg_database WHERE datname=current_database())
   AND mode='ExclusiveLock' AND granted AND objsubid=1
   AND ((classid::bigint << 32)|objid::bigint)=expected)
 THEN RAISE EXCEPTION 'allocation_current_guard_missing'; END IF;
 IF TG_TABLE_NAME='allocation_current_heads' THEN
  value:=convert_from(NEW.record,'UTF8')::jsonb;
  IF value->>'state' IS DISTINCT FROM NEW.state OR (value->>'revision')::bigint IS DISTINCT FROM NEW.revision
   OR value->>'authority_sha256' IS DISTINCT FROM NEW.authority_sha256
  THEN RAISE EXCEPTION 'allocation_current_projection'; END IF;
  IF TG_OP='INSERT' THEN
   IF NEW.state<>'reserved' OR NEW.revision<>0 THEN RAISE EXCEPTION 'allocation_current_initial'; END IF;
  ELSE
   IF NEW.deployment_id<>OLD.deployment_id OR NEW.authority_sha256<>OLD.authority_sha256
    OR NEW.revision<>OLD.revision+1 OR NOT
      ((OLD.state='reserved' AND NEW.state IN ('open','closed')) OR (OLD.state='open' AND NEW.state='closed'))
   THEN RAISE EXCEPTION 'allocation_current_transition'; END IF;
  END IF;
 ELSIF TG_TABLE_NAME='allocation_current_records' THEN
  IF NEW.slot NOT IN ('intent','reservation','activation','binding/application_db','binding/knowledge_db','binding/memory_db','denial/application_db','denial/knowledge_db','denial/memory_db','completion/application_db','completion/knowledge_db','completion/memory_db')
  THEN RAISE EXCEPTION 'allocation_current_slot'; END IF;
 END IF;
 RETURN NEW;
END;
"""
CONSISTENCY_BODY = """
DECLARE a record; h record; i jsonb; r jsonb; n integer; d text; v jsonb; denial jsonb; active boolean; denied boolean;
BEGIN
 SELECT * INTO STRICT a FROM aep.allocation_current_authorities WHERE deployment_id=NEW.deployment_id;
 SELECT * INTO STRICT h FROM aep.allocation_current_heads WHERE deployment_id=NEW.deployment_id;
 SELECT convert_from(record,'UTF8')::jsonb INTO STRICT i FROM aep.allocation_current_records WHERE deployment_id=NEW.deployment_id AND slot='intent';
 IF i->>'authority_sha256' IS DISTINCT FROM a.purpose_sha256 OR i->>'reservation_operation_id' IS DISTINCT FROM (convert_from(a.purpose,'UTF8')::jsonb)->>'reservation_operation_id'
 OR i->'metadata_bytes'<>'1048576'::jsonb OR i->'metadata_slots'<>'16'::jsonb OR i->'slot_bytes'<>'65536'::jsonb
 THEN RAISE EXCEPTION 'allocation_current_reservation'; END IF;
 SELECT count(*) INTO n FROM aep.allocation_current_records WHERE deployment_id=NEW.deployment_id;
 IF n>12 THEN RAISE EXCEPTION 'allocation_current_capacity'; END IF;
 SELECT convert_from(record,'UTF8')::jsonb INTO r FROM aep.allocation_current_records WHERE deployment_id=NEW.deployment_id AND slot='reservation';
 FOR d IN SELECT unnest(ARRAY['application_db','knowledge_db','memory_db']) LOOP
  SELECT convert_from(record,'UTF8')::jsonb INTO v FROM aep.allocation_current_records WHERE deployment_id=NEW.deployment_id AND slot='binding/'||d;
  IF r IS NOT NULL AND (v IS NULL OR r->'bindings'->>d IS DISTINCT FROM (SELECT record_sha256 FROM aep.allocation_current_records WHERE deployment_id=NEW.deployment_id AND slot='binding/'||d))
  THEN RAISE EXCEPTION 'allocation_current_binding'; END IF;
  SELECT convert_from(record,'UTF8')::jsonb INTO denial FROM aep.allocation_current_records WHERE deployment_id=NEW.deployment_id AND slot='denial/'||d;
  IF denial IS NOT NULL AND (r IS NULL OR denial->>'reservation_sha256' IS DISTINCT FROM (SELECT record_sha256 FROM aep.allocation_current_records WHERE deployment_id=NEW.deployment_id AND slot='reservation'))
  THEN RAISE EXCEPTION 'allocation_current_denial'; END IF;
  IF EXISTS(SELECT 1 FROM aep.allocation_current_records WHERE deployment_id=NEW.deployment_id AND slot='completion/'||d) AND denial IS NULL
  THEN RAISE EXCEPTION 'allocation_current_completion'; END IF;
 END LOOP;
 SELECT EXISTS(SELECT 1 FROM aep.allocation_current_records WHERE deployment_id=NEW.deployment_id AND slot='activation'),
 EXISTS(SELECT 1 FROM aep.allocation_current_records WHERE deployment_id=NEW.deployment_id AND slot LIKE 'denial/%') INTO active,denied;
 IF (active AND r IS NULL) OR h.state<>(CASE WHEN denied THEN 'closed' WHEN active THEN 'open' ELSE 'reserved' END)
 OR h.revision<>(active::integer+denied::integer)
 THEN RAISE EXCEPTION 'allocation_current_correspondence'; END IF;
 RETURN NULL;
END;
"""
FUNCTIONS = {
    "current_custody_text": (
        "value text, maximum integer",
        "text,integer",
        "boolean",
        "sql",
        "i",
        TEXT_BODY,
    ),
    "current_custody_record": (
        "value bytea, hash_ text, maximum integer",
        "bytea,text,integer",
        "boolean",
        "sql",
        "i",
        RECORD_BODY,
    ),
    "current_custody_guard": ("", "", "trigger", "plpgsql", "v", GUARD_BODY),
    "current_custody_consistency": ("", "", "trigger", "plpgsql", "v", CONSISTENCY_BODY),
}


def _roles(binding):
    import re

    result = tuple(binding[key + "_role"] for key in ("owner", "migration", "runtime"))
    _require(
        len(set(result)) == 3
        and all(type(x) is str and re.fullmatch(r"[a-z][a-z0-9_]{0,62}", x) for x in result),
        "allocation_current_catalog",
    )
    return result


def _body(name, binding):
    owner, migration, _ = _roles(binding)
    return (
        FUNCTIONS[name][-1]
        .replace("$OWNER$", "'" + owner + "'")
        .replace("$MIGRATION$", "'" + migration + "'")
    )


def _identities(connection, binding):
    owner, migration, runtime = _roles(binding)
    _require(binding["database_name"] == "application_db", "allocation_current_catalog")
    _require(
        connection.execute("SELECT current_database(),current_user,session_user").fetchone()
        == ("application_db", owner, migration),
        "allocation_current_catalog",
    )
    _require(
        connection.execute(
            "SELECT rolname,rolcanlogin,rolsuper,rolbypassrls,rolcreatedb,rolcreaterole,rolinherit,rolreplication FROM pg_roles WHERE rolname=ANY(%s) ORDER BY rolname",
            ([owner, migration, runtime],),
        ).fetchall()
        == sorted(
            (role, role != owner, False, False, False, False, False, False)
            for role in (owner, migration, runtime)
        ),
        "allocation_current_catalog",
    )
    _require(
        connection.execute(
            "SELECT pg_get_userbyid(roleid),pg_get_userbyid(member),admin_option,inherit_option,set_option FROM pg_auth_members WHERE roleid=ANY(SELECT oid FROM pg_roles WHERE rolname=ANY(%s)) OR member=ANY(SELECT oid FROM pg_roles WHERE rolname=ANY(%s)) ORDER BY 1,2",
            ([owner, migration, runtime], [owner, migration, runtime]),
        ).fetchall()
        == [(owner, migration, False, False, True)],
        "allocation_current_catalog",
    )
    _require(
        connection.execute(
            "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname=current_database()"
        ).fetchone()
        == (owner,),
        "allocation_current_catalog",
    )
    _require(
        connection.execute(
            "SELECT pg_get_userbyid(nspowner) FROM pg_namespace WHERE nspname='aep'"
        ).fetchone()
        == (owner,),
        "allocation_current_catalog",
    )


def checks(kind):
    result = {}
    for name, typ, _nullable in COLUMNS[kind]:
        if typ == "text":
            result[name + "_text"] = f"aep.current_custody_text({name}, 512)"
    for field, hashed, limit in PAYLOADS[kind]:
        result[field + "_payload"] = f"aep.current_custody_record({field}, {hashed}, {limit})"
    return result


def create_schema(connection, binding):
    """Only the unnumbered migration owner calls this fixed declaration."""
    owner, migration, runtime = _roles(binding)
    for name, (
        arguments,
        _types,
        result,
        language,
        volatility,
        _body_template,
    ) in FUNCTIONS.items():
        connection.execute(
            sql.SQL(
                "CREATE FUNCTION aep.{}("
                + arguments
                + ") RETURNS "
                + result
                + " LANGUAGE "
                + language
                + " "
                + ("IMMUTABLE" if volatility == "i" else "VOLATILE")
                + " SECURITY INVOKER SET search_path=pg_catalog AS {} "
            ).format(sql.Identifier(name), sql.Literal(_body(name, binding)))
        )
        connection.execute(
            sql.SQL("REVOKE ALL ON FUNCTION aep.{}(" + _types + ") FROM PUBLIC, {}").format(
                sql.Identifier(name), sql.Identifier(runtime)
            )
        )
    for kind, columns in COLUMNS.items():
        definitions = [
            name + " " + typ + ("" if nullable else " NOT NULL") for name, typ, nullable in columns
        ]
        definitions += [
            "CONSTRAINT "
            + PREFIX
            + kind
            + "_"
            + label
            + (" PRIMARY KEY" if primary else " UNIQUE")
            + " ("
            + ", ".join(names)
            + ")"
            for label, primary, names in KEYS[kind]
        ]
        definitions += [
            "CONSTRAINT " + PREFIX + kind + "_" + name + " CHECK (" + expression + ")"
            for name, expression in checks(kind).items()
        ]
        connection.execute(
            "CREATE TABLE aep." + PREFIX + kind + " (" + ", ".join(definitions) + ")"
        )
    for kind in COLUMNS:
        target = sql.Identifier("aep", PREFIX + kind)
        for label, local, foreign, remote in FKS[kind]:
            connection.execute(
                "ALTER TABLE aep."
                + PREFIX
                + kind
                + " ADD CONSTRAINT "
                + PREFIX
                + kind
                + "_"
                + label
                + " FOREIGN KEY ("
                + ",".join(local)
                + ") REFERENCES aep."
                + PREFIX
                + foreign
                + "("
                + ",".join(remote)
                + ") DEFERRABLE INITIALLY DEFERRED"
            )
        connection.execute(sql.SQL("ALTER TABLE {} ENABLE ROW LEVEL SECURITY").format(target))
        connection.execute(sql.SQL("ALTER TABLE {} FORCE ROW LEVEL SECURITY").format(target))
        connection.execute(
            sql.SQL(
                "CREATE POLICY custody_owner ON {} FOR ALL TO {} USING (SESSION_USER = {}::name) WITH CHECK (SESSION_USER = {}::name)"
            ).format(target, sql.Identifier(owner), sql.Literal(migration), sql.Literal(migration))
        )
        connection.execute(
            sql.SQL("REVOKE ALL ON {} FROM PUBLIC, {}").format(target, sql.Identifier(runtime))
        )
        connection.execute(
            sql.SQL(
                "CREATE TRIGGER custody_guard BEFORE INSERT OR UPDATE OR DELETE ON {} FOR EACH ROW EXECUTE FUNCTION aep.current_custody_guard()"
            ).format(target)
        )
        connection.execute(
            sql.SQL(
                "CREATE TRIGGER custody_truncate BEFORE TRUNCATE ON {} FOR EACH STATEMENT EXECUTE FUNCTION aep.current_custody_guard()"
            ).format(target)
        )
        connection.execute(
            sql.SQL(
                "CREATE CONSTRAINT TRIGGER custody_consistency AFTER INSERT OR UPDATE OR DELETE ON {} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION aep.current_custody_consistency()"
            ).format(target)
        )


def verify_schema(connection, binding):
    """Exact catalog properties from declarations, never a learned target hash."""
    owner, migration, _runtime = _roles(binding)
    _identities(connection, binding)
    _require(
        connection.execute("SELECT current_database(),current_user,session_user").fetchone()
        == ("application_db", owner, migration),
        "allocation_current_catalog",
    )
    for kind, columns in COLUMNS.items():
        target = "aep." + PREFIX + kind

        def query(statement, args=(target,)):
            return connection.execute(statement, args).fetchall()

        _require(
            query(
                "SELECT relkind,relpersistence,relrowsecurity,relforcerowsecurity,relispartition,pg_get_userbyid(relowner),reloptions FROM pg_class WHERE oid=to_regclass(%s)"
            )
            == [("r", "p", True, True, False, owner, None)],
            "allocation_current_catalog",
        )
        _require(
            query("SELECT count(*) FROM pg_rewrite WHERE ev_class=to_regclass(%s)") == [(0,)],
            "allocation_current_catalog",
        )
        _require(
            query(
                "SELECT attname,format_type(atttypid,atttypmod),NOT attnotnull,attidentity,attgenerated,attisdropped FROM pg_attribute WHERE attrelid=to_regclass(%s) AND attnum>0 ORDER BY attnum"
            )
            == [(n, t, z, "", "", False) for n, t, z in columns],
            "allocation_current_catalog",
        )
        _require(
            query(
                "SELECT attndims,attislocal,attinhcount,attcollation=CASE WHEN atttypid='text'::regtype THEN 'pg_catalog.default'::regcollation::oid ELSE 0 END FROM pg_attribute WHERE attrelid=to_regclass(%s) AND attnum>0 ORDER BY attnum"
            )
            == [(0, True, 0, True)] * len(columns),
            "allocation_current_catalog",
        )
        _require(
            query("SELECT count(*) FROM pg_attrdef WHERE adrelid=to_regclass(%s)") == [(0,)],
            "allocation_current_catalog",
        )
        _require(
            query(
                "SELECT count(*) FROM pg_inherits WHERE inhrelid=to_regclass(%s) OR inhparent=to_regclass(%s)",
                (target, target),
            )
            == [(0,)],
            "allocation_current_catalog",
        )
        _require(
            query(
                "SELECT polname,polcmd,polpermissive,ARRAY(SELECT pg_get_userbyid(x) FROM unnest(polroles) x),pg_get_expr(polqual,polrelid),pg_get_expr(polwithcheck,polrelid) FROM pg_policy WHERE polrelid=to_regclass(%s) ORDER BY polname"
            )
            == [
                (
                    "custody_owner",
                    "*",
                    True,
                    [owner],
                    "(SESSION_USER = '" + migration + "'::name)",
                    "(SESSION_USER = '" + migration + "'::name)",
                )
            ],
            "allocation_current_catalog",
        )
        _require(
            query(
                "SELECT count(*) FROM pg_class c CROSS JOIN LATERAL aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) a WHERE c.oid=to_regclass(%s) AND (a.grantee<>c.relowner OR a.grantor<>c.relowner)"
            )
            == [(0,)],
            "allocation_current_catalog",
        )
        _require(
            query(
                "SELECT count(*) FROM pg_attribute a CROSS JOIN LATERAL aclexplode(a.attacl) x WHERE a.attrelid=to_regclass(%s)"
            )
            == [(0,)],
            "allocation_current_catalog",
        )
        expected = []
        for label, primary, names in KEYS[kind]:
            expected.append(
                (
                    PREFIX + kind + "_" + label,
                    "p" if primary else "u",
                    list(names),
                    None,
                    None,
                    False,
                    False,
                )
            )
        for label, local, foreign, remote in FKS[kind]:
            expected.append(
                (
                    PREFIX + kind + "_" + label,
                    "f",
                    list(local),
                    PREFIX + foreign,
                    list(remote),
                    True,
                    True,
                )
            )
        actual = query(
            "SELECT c.conname,c.contype,ARRAY(SELECT a.attname FROM unnest(c.conkey) WITH ORDINALITY x(n,o) JOIN pg_attribute a ON a.attrelid=c.conrelid AND a.attnum=x.n ORDER BY x.o),CASE WHEN c.contype='f' THEN (SELECT relname FROM pg_class WHERE oid=c.confrelid) END,CASE WHEN c.contype='f' THEN ARRAY(SELECT a.attname FROM unnest(c.confkey) WITH ORDINALITY x(n,o) JOIN pg_attribute a ON a.attrelid=c.confrelid AND a.attnum=x.n ORDER BY x.o) END,c.condeferrable,c.condeferred FROM pg_constraint c WHERE c.conrelid=to_regclass(%s) AND c.contype IN ('p','u','f') ORDER BY c.conname"
        )
        _require(actual == sorted(expected), "allocation_current_catalog")
        _require(
            query(
                "SELECT count(*) FROM pg_constraint WHERE conrelid=to_regclass(%s) AND (NOT convalidated OR NOT conenforced OR NOT conislocal OR coninhcount<>0 OR (contype='f' AND (confmatchtype<>'s' OR confupdtype<>'a' OR confdeltype<>'a')))"
            )
            == [(0,)],
            "allocation_current_catalog",
        )
        _require(
            query(
                "SELECT count(*) FROM pg_constraint c JOIN pg_class f ON f.oid=c.confrelid WHERE c.conrelid=to_regclass(%s) AND c.contype='f' AND f.relnamespace<>'aep'::regnamespace"
            )
            == [(0,)],
            "allocation_current_catalog",
        )
        expected_checks = [
            (
                PREFIX + kind + "_" + name,
                "CHECK ("
                + (expression if expression.startswith("aep.") else "(" + expression + ")")
                + ")",
            )
            for name, expression in checks(kind).items()
        ]
        _require(
            query(
                "SELECT conname,pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid=to_regclass(%s) AND contype='c' ORDER BY conname"
            )
            == sorted(expected_checks),
            "allocation_current_catalog",
        )
        _require(
            query(
                "SELECT count(*) FROM pg_constraint WHERE conrelid=to_regclass(%s) AND contype NOT IN ('p','u','f','c','n','t')"
            )
            == [(0,)],
            "allocation_current_catalog",
        )
        indexes = query(
            "SELECT c.conname,i.indisprimary,i.indisunique,i.indisvalid,i.indisready,i.indislive,i.indimmediate,i.indexprs IS NULL,i.indpred IS NULL,r.reloptions,r.relowner=t.relowner FROM pg_index i JOIN pg_constraint c ON c.conindid=i.indexrelid AND c.conrelid=i.indrelid JOIN pg_class r ON r.oid=i.indexrelid JOIN pg_class t ON t.oid=i.indrelid WHERE i.indrelid=to_regclass(%s) AND c.contype IN ('p','u') ORDER BY c.conname"
        )
        _require(
            indexes
            == sorted(
                (
                    PREFIX + kind + "_" + name,
                    primary,
                    True,
                    True,
                    True,
                    True,
                    True,
                    True,
                    True,
                    None,
                    True,
                )
                for name, primary, _ in KEYS[kind]
            ),
            "allocation_current_catalog",
        )
        _require(
            query("SELECT count(*) FROM pg_index WHERE indrelid=to_regclass(%s)")
            == [(len(KEYS[kind]),)],
            "allocation_current_catalog",
        )
        _require(
            query(
                "SELECT count(*) FROM pg_index i JOIN pg_class r ON r.oid=i.indexrelid JOIN pg_am m ON m.oid=r.relam JOIN pg_constraint c ON c.conindid=i.indexrelid AND c.contype IN ('p','u') WHERE i.indrelid=to_regclass(%s) AND (m.amname<>'btree' OR i.indnkeyatts<>cardinality(c.conkey) OR i.indnatts<>cardinality(c.conkey) OR i.indnullsnotdistinct OR ARRAY(SELECT unnest(i.indkey))<>c.conkey OR EXISTS(SELECT 1 FROM unnest(i.indoption) x WHERE x<>0) OR EXISTS(SELECT 1 FROM unnest(i.indclass,i.indcollation,c.conkey) x(op,coll,n) JOIN pg_opclass o ON o.oid=x.op JOIN pg_attribute a ON a.attrelid=i.indrelid AND a.attnum=x.n WHERE o.opcnamespace<>'pg_catalog'::regnamespace OR o.opcname<>CASE a.atttypid WHEN 'text'::regtype THEN 'text_ops' ELSE 'int8_ops' END OR x.coll<>a.attcollation))"
            )
            == [(0,)],
            "allocation_current_catalog",
        )
        _require(
            query(
                "SELECT tgname,tgtype,tgenabled,tgdeferrable,tginitdeferred,tgqual IS NULL,tgnargs,encode(tgargs,'hex'),tgfoid=to_regprocedure(CASE WHEN tgname='custody_consistency' THEN 'aep.current_custody_consistency()' ELSE 'aep.current_custody_guard()' END) FROM pg_trigger WHERE tgrelid=to_regclass(%s) AND NOT tgisinternal ORDER BY tgname"
            )
            == [
                ("custody_consistency", 29, "O", True, True, True, 0, "", True),
                ("custody_guard", 31, "O", False, False, True, 0, "", True),
                ("custody_truncate", 34, "O", False, False, True, 0, "", True),
            ],
            "allocation_current_catalog",
        )
        _require(
            query(
                "SELECT count(*) FROM pg_trigger t JOIN pg_constraint c ON c.oid=t.tgconstraint WHERE c.conrelid=to_regclass(%s) AND c.contype='f' AND (t.tgenabled<>'O' OR NOT t.tgisinternal OR NOT t.tgdeferrable OR NOT t.tginitdeferred)"
            )
            == [(0,)],
            "allocation_current_catalog",
        )
        _require(
            query(
                "SELECT c.conname, count(*),array_agg(p.proname::text ORDER BY p.proname) FROM pg_trigger t JOIN pg_constraint c ON c.oid=t.tgconstraint JOIN pg_proc p ON p.oid=t.tgfoid WHERE c.conrelid=to_regclass(%s) AND c.contype='f' GROUP BY c.conname ORDER BY c.conname"
            )
            == sorted(
                (
                    PREFIX + kind + "_" + label,
                    4,
                    [
                        "RI_FKey_check_ins",
                        "RI_FKey_check_upd",
                        "RI_FKey_noaction_del",
                        "RI_FKey_noaction_upd",
                    ],
                )
                for label, *_ in FKS[kind]
            ),
            "allocation_current_catalog",
        )
    _require(
        connection.execute(
            "SELECT proname::text,count(*) FROM pg_proc WHERE pronamespace='aep'::regnamespace AND proname=ANY(%s) GROUP BY proname ORDER BY proname",
            (list(FUNCTIONS),),
        ).fetchall()
        == sorted((name, 1) for name in FUNCTIONS),
        "allocation_current_catalog",
    )
    for name, (_arguments, types, result, language, volatility, _template) in FUNCTIONS.items():
        target = "aep." + name + "(" + types + ")"
        actual = connection.execute(
            "SELECT prosrc,prosecdef,proconfig,l.lanname,pg_get_userbyid(proowner),prorettype::regtype::text,provolatile,proisstrict,proretset,proleakproof,prokind,pronargdefaults FROM pg_proc p JOIN pg_language l ON l.oid=p.prolang WHERE p.oid=to_regprocedure(%s)",
            (target,),
        ).fetchone()
        _require(
            actual
            == (
                _body(name, binding),
                False,
                ["search_path=pg_catalog"],
                language,
                owner,
                result,
                volatility,
                False,
                False,
                False,
                "f",
                0,
            ),
            "allocation_current_catalog",
        )
        _require(
            connection.execute(
                "SELECT count(*) FROM pg_proc p CROSS JOIN LATERAL aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a WHERE p.oid=to_regprocedure(%s) AND (a.grantee<>p.proowner OR a.grantor<>p.proowner)",
                (target,),
            ).fetchone()
            == (0,),
            "allocation_current_catalog",
        )
