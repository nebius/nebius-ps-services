"""Fresh-only Knowledge/Memory M1/M2/M3 custody, separate from database originals."""

from psycopg import sql
from psycopg.pq import TransactionStatus
from psycopg.types.json import Jsonb

from ai_support.contracts import canonical_json
from ai_support.db.domain_installation_originals import GUARD_BODY, TABLE
from ai_support.db.domain_migrations import migrate_domain
from ai_support.db.installation_schema import require_absent
from ai_support.deployment_control.installation_domain_profiles import domain_profile
from ai_support.domain_budgets.transitions import FUNCTIONS, PRIMITIVES
from ai_support.local_operators.journal import digest

CHECKSUMS = "domain_migration_checksums"
PROVENANCE = "domain_schema_origin"
IMMUTABLE_BODY = "BEGIN RAISE EXCEPTION 'Immutable domain custody'; END;\n"
_DOMAINS = ("knowledge_db", "memory_db")
COLUMNS = {
    "domain_records": [
        ("tenant_id", "text", None),
        ("application_project_id", "text", None),
        ("record_id", "text", None),
        ("record", "jsonb", None),
    ],
    CHECKSUMS: [("version", "int4", None), ("checksum", "text", None)],
    PROVENANCE: [
        ("singleton", "bool", None),
        ("domain", "text", None),
        ("database_origin_sha256", "text", None),
        ("origin", "jsonb", None),
        ("origin_bytes", "bytea", None),
        ("origin_sha256", "text", None),
    ],
    TABLE: [
        ("singleton", "bool", None),
        ("domain", "text", None),
        ("deployment_id", "text", None),
        ("environment_id", "text", None),
        ("recovery_generation", "text", None),
        ("origin", "jsonb", None),
        ("origin_bytes", "bytea", None),
        ("origin_sha256", "text", None),
        ("pin_record", "jsonb", None),
        ("pin_record_bytes", "bytea", None),
        ("pin_record_sha256", "text", None),
    ],
}


def _require(value):
    if not value:
        raise ValueError("domain_installation_schema_unresolved")


def _profile(binding, projection):
    profile = domain_profile(binding["database_name"])
    _require(profile.domain in _DOMAINS)
    origin = projection["origin"]
    _require(
        origin["format"] == profile.format("schema-origin") and origin["domain"] == profile.domain
    )
    _require(
        type(origin["target_version"]) is int and origin["target_version"] == profile.target_version
    )
    _require(
        type(origin["postconditions_version"]) is int
        and origin["postconditions_version"] == profile.postconditions_version
    )
    _require(type(projection["units"]) is list and len(projection["units"]) == 3)
    for number, row in enumerate(projection["units"], 1):
        _require(type(row["version"]) is int and row["version"] == number)
    return profile


def _definitions(ledger):
    result = {
        ledger: {"domain_migration_ledger_pk": "PRIMARY KEY (version)"},
        "domain_records": {
            "domain_records_pkey": "PRIMARY KEY (tenant_id, application_project_id, record_id)"
        },
        CHECKSUMS: {
            "domain_checksum_pk": "PRIMARY KEY (version)",
            "domain_checksum_version": "CHECK (((version >= 1) AND (version <= 3)))",
            "domain_checksum_digest": "CHECK ((checksum ~ '^[a-f0-9]{64}$'::text))",
        },
        PROVENANCE: {
            "domain_schema_pk": "PRIMARY KEY (singleton)",
            "domain_schema_singleton": "CHECK (singleton)",
            "domain_schema_domain": "CHECK ((domain = current_database()))",
            "domain_schema_database": "UNIQUE (domain, database_origin_sha256)",
            "domain_schema_database_digest": "CHECK ((database_origin_sha256 ~ '^[a-f0-9]{64}$'::text))",
        },
        TABLE: {
            "domain_original_pk": "PRIMARY KEY (singleton)",
            "domain_original_singleton": "CHECK (singleton)",
            "domain_original_domain": "CHECK ((domain = current_database()))",
            "domain_original_schema": "FOREIGN KEY (domain, origin_sha256) REFERENCES aep.domain_schema_origin(domain, database_origin_sha256)",
        },
    }
    for name in ("deployment_id", "environment_id", "recovery_generation"):
        result[TABLE]["domain_original_" + name] = (
            f"CHECK (((length({name}) >= 1) AND (length({name}) <= 512)))"
        )
    for table, prefix, name, limit in (
        (PROVENANCE, "domain_schema", "origin", 32768),
        (TABLE, "domain_original", "origin", 32768),
        (TABLE, "domain_original", "pin_record", 16384),
    ):
        result[table][prefix + "_" + name + "_bytes"] = (
            f"CHECK (((octet_length({name}_bytes) >= 1) AND (octet_length({name}_bytes) <= {limit})))"
        )
        result[table][prefix + "_" + name + "_digest"] = (
            f"CHECK (({name}_sha256 = encode(sha256({name}_bytes), 'hex'::text)))"
        )
        result[table][prefix + "_" + name + "_json"] = (
            f"CHECK (((jsonb_typeof({name}) = 'object'::text) AND ({name} = (convert_from({name}_bytes, 'UTF8'::name))::jsonb)))"
        )
    return result


def _relation(connection, table, columns, constraints, owner, runtime, *, domain_records=False):
    relation = "aep." + table
    _require(
        connection.execute(
            "SELECT relkind,relpersistence,relrowsecurity,relforcerowsecurity,relispartition,pg_get_userbyid(relowner),reloptions "
            "FROM pg_class WHERE oid=to_regclass(%s)",
            (relation,),
        ).fetchone()
        == ("r", "p", domain_records, domain_records, False, owner, None)
    )
    _require(
        connection.execute(
            "SELECT a.attname,t.typname,a.attnotnull,pg_get_expr(d.adbin,d.adrelid,false),a.attidentity,a.attgenerated "
            "FROM pg_attribute a JOIN pg_type t ON t.oid=a.atttypid LEFT JOIN pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum "
            "WHERE a.attrelid=to_regclass(%s) AND a.attnum>0 AND NOT a.attisdropped ORDER BY a.attnum",
            (relation,),
        ).fetchall()
        == [(name, kind, True, default, "", "") for name, kind, default in columns]
    )
    _require(
        connection.execute(
            "SELECT conname,pg_get_constraintdef(oid,false),convalidated,conenforced,condeferrable,condeferred "
            "FROM pg_constraint WHERE conrelid=to_regclass(%s) AND contype<>'n' ORDER BY conname",
            (relation,),
        ).fetchall()
        == [
            (name, definition, True, True, False, False)
            for name, definition in sorted(constraints.items())
        ]
    )
    _require(
        connection.execute(
            "SELECT count(*) FROM pg_constraint WHERE conrelid=to_regclass(%s) AND "
            "(NOT convalidated OR NOT conenforced OR condeferrable OR condeferred OR conparentid<>0 OR coninhcount<>0)",
            (relation,),
        ).fetchone()
        == (0,)
    )
    unique = sorted(
        name
        for name, definition in constraints.items()
        if definition.startswith(("PRIMARY KEY", "UNIQUE"))
    )
    _require(
        connection.execute(
            "SELECT c.conname,i.indisunique,i.indisvalid,i.indisready,i.indislive,i.indimmediate,i.indpred IS NULL,i.indexprs IS NULL "
            "FROM pg_constraint c JOIN pg_index i ON i.indexrelid=c.conindid WHERE c.conrelid=to_regclass(%s) AND c.contype IN ('p','u') ORDER BY c.conname",
            (relation,),
        ).fetchall()
        == [(name, True, True, True, True, True, True, True) for name in unique]
    )
    _require(
        connection.execute(
            "SELECT count(*) FROM pg_index WHERE indrelid=to_regclass(%s)", (relation,)
        ).fetchone()
        == (len(unique),)
    )
    _require(
        connection.execute(
            "SELECT pg_get_userbyid(a.grantee),a.privilege_type,a.is_grantable FROM pg_class c, "
            "LATERAL aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) a WHERE c.oid=to_regclass(%s) AND a.grantee<>c.relowner ORDER BY 1,2",
            (relation,),
        ).fetchall()
        == (
            [(runtime, privilege, False) for privilege in ("DELETE", "INSERT", "SELECT", "UPDATE")]
            if domain_records
            else []
        )
    )
    _require(
        connection.execute(
            "SELECT count(*) FROM pg_attribute a WHERE a.attrelid=to_regclass(%s) AND a.attacl IS NOT NULL",
            (relation,),
        ).fetchone()
        == (0,)
    )
    predicate = "((tenant_id = NULLIF(current_setting('aep.tenant_id'::text, true), ''::text)) AND (application_project_id = NULLIF(current_setting('aep.project_id'::text, true), ''::text)))"
    _require(
        connection.execute(
            "SELECT polname,polcmd,polpermissive,polroles,pg_get_expr(polqual,polrelid,false),pg_get_expr(polwithcheck,polrelid,false) "
            "FROM pg_policy WHERE polrelid=to_regclass(%s) ORDER BY polname",
            (relation,),
        ).fetchall()
        == ([("scoped", "*", True, [0], predicate, predicate)] if domain_records else [])
    )
    _require(
        connection.execute(
            "SELECT count(*) FROM pg_rewrite WHERE ev_class=to_regclass(%s)", (relation,)
        ).fetchone()
        == (0,)
    )


def _functions_and_triggers(connection, owner, ledger):
    for name, body in (
        ("domain_custody_immutable", IMMUTABLE_BODY),
        ("domain_original_guard", GUARD_BODY),
    ):
        _require(
            connection.execute(
                "SELECT p.prosrc,p.prosecdef,p.proconfig,p.provolatile,p.prorettype::regtype::text,l.lanname,pg_get_userbyid(p.proowner),"
                "p.proargnames,p.proisstrict,p.proretset,p.proleakproof,p.proparallel,p.pronargdefaults,p.prokind "
                "FROM pg_proc p JOIN pg_language l ON l.oid=p.prolang WHERE p.oid=to_regprocedure(%s)",
                ("aep." + name + "()",),
            ).fetchone()
            == (
                body,
                False,
                ["search_path=pg_catalog"],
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
                "f",
            )
        )
        _require(
            connection.execute(
                "SELECT count(*) FROM pg_proc p,LATERAL aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a "
                "WHERE p.oid=to_regprocedure(%s) AND a.grantee<>p.proowner",
                ("aep." + name + "()",),
            ).fetchone()
            == (0,)
        )
    expected = []
    for table in (ledger, CHECKSUMS, PROVENANCE):
        expected.append((table, "immutable", "domain_custody_immutable", 62))
    expected += [
        (TABLE, "immutable", "domain_original_guard", 31),
        (TABLE, "immutable_truncate", "domain_custody_immutable", 34),
    ]
    _require(
        connection.execute(
            "SELECT c.relname,t.tgname,p.proname,t.tgtype FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid "
            "JOIN pg_proc p ON p.oid=t.tgfoid WHERE c.relnamespace='aep'::regnamespace AND NOT t.tgisinternal "
            "AND c.relname=ANY(%s) ORDER BY 1,2",
            ([ledger, CHECKSUMS, PROVENANCE, TABLE, "domain_records"],),
        ).fetchall()
        == sorted(expected)
    )
    _require(
        connection.execute(
            "SELECT count(*) FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_proc p ON p.oid=t.tgfoid "
            "WHERE c.relnamespace='aep'::regnamespace AND (t.tgenabled NOT IN ('O','A') OR t.tgqual IS NOT NULL OR t.tgnargs<>0 "
            "OR t.tgattr::text<>'' OR t.tgargs<>''::bytea OR t.tgparentid<>0 OR t.tgdeferrable OR t.tginitdeferred "
            "OR t.tgoldtable IS NOT NULL OR t.tgnewtable IS NOT NULL OR (NOT t.tgisinternal AND p.pronamespace<>c.relnamespace))"
        ).fetchone()
        == (0,)
    )
    _require(
        connection.execute(
            "SELECT t.tgrelid=c.conrelid,t.tgconstrrelid=CASE WHEN t.tgrelid=c.conrelid THEN c.confrelid ELSE c.conrelid END,"
            "n.nspname,p.proname,t.tgtype,t.tgisinternal,t.tgenabled IN ('O','A') FROM pg_constraint c JOIN pg_trigger t ON t.tgconstraint=c.oid "
            "JOIN pg_proc p ON p.oid=t.tgfoid JOIN pg_namespace n ON n.oid=p.pronamespace WHERE c.conrelid='aep.domain_installation_originals'::regclass "
            "AND c.conname='domain_original_schema' ORDER BY p.proname"
        ).fetchall()
        == [
            (child, True, "pg_catalog", function, mask, True, True)
            for child, function, mask in (
                (True, "RI_FKey_check_ins", 5),
                (True, "RI_FKey_check_upd", 17),
                (False, "RI_FKey_noaction_del", 9),
                (False, "RI_FKey_noaction_upd", 17),
            )
        ]
    )
    signatures = {
        name
        + "("
        + ",".join(part.strip().split()[1] for part in definition[0].split(",") if part)
        + ")"
        for name, definition in (PRIMITIVES | FUNCTIONS).items()
    }
    signatures |= {"domain_custody_immutable()", "domain_original_guard()"}
    expected_functions = {
        connection.execute("SELECT to_regprocedure(%s)::oid", ("aep." + signature,)).fetchone()[0]
        for signature in signatures
    }
    _require(None not in expected_functions)
    _require(
        {
            row[0]
            for row in connection.execute(
                "SELECT oid FROM pg_proc WHERE pronamespace='aep'::regnamespace"
            ).fetchall()
        }
        == expected_functions
    )


def verify_schema(connection, binding, projection):
    """Verify exact current origin, full migration catalog and installation custody."""
    _profile(binding, projection)
    _require(connection.info.transaction_status == TransactionStatus.INTRANS)
    _require(
        connection.execute("SELECT current_database(),current_user,session_user").fetchone()
        == (binding["database_name"], binding["owner_role"], binding["migration_role"])
    )
    connection.execute("SET LOCAL search_path=pg_catalog")
    from ai_support.domain_budgets.enrollment_schema import (
        verify_schema as verify_enrollment_schema,
    )

    verify_enrollment_schema(connection, binding, projection)


def create_schema(connection, binding, projection):
    """Run unchanged M1/M2 then M3 once, then metadata; the database original stays absent."""
    profile = _profile(binding, projection)
    _require(connection.info.transaction_status == TransactionStatus.INTRANS)
    require_absent(connection)
    runtime = sql.Identifier(binding["runtime_role"])
    ledger_name = binding["migration_ledger"].split(".")[-1]
    ledger = sql.Identifier("aep", ledger_name)
    connection.execute("CREATE SCHEMA aep")
    connection.execute("REVOKE ALL ON SCHEMA public FROM PUBLIC")
    connection.execute("REVOKE ALL ON SCHEMA aep FROM PUBLIC")
    connection.execute(sql.SQL("GRANT USAGE ON SCHEMA aep TO {}").format(runtime))
    connection.execute(
        sql.SQL(
            "CREATE TABLE {} (version integer CONSTRAINT domain_migration_ledger_pk PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
        ).format(ledger)
    )
    migrate_domain(connection, ledger, binding)
    for table in (CHECKSUMS, PROVENANCE, TABLE):
        fields = COLUMNS[table]
        kinds = {"bool": "boolean", "int4": "integer"}
        columns = [
            sql.SQL("{} {} NOT NULL").format(sql.Identifier(name), sql.SQL(kinds.get(kind, kind)))
            for name, kind, _ in fields
        ]
        constraints = [
            sql.SQL("CONSTRAINT {} {}").format(sql.Identifier(name), sql.SQL(definition))
            for name, definition in _definitions(ledger_name)[table].items()
        ]
        connection.execute(
            sql.SQL("CREATE TABLE {} ({})").format(
                sql.Identifier("aep", table), sql.SQL(",").join(columns + constraints)
            )
        )
    for row in projection["units"]:
        connection.execute(
            "INSERT INTO aep.domain_migration_checksums VALUES (%s,%s)",
            (row["version"], row["checksum"]),
        )
    origin = projection["origin"]
    raw = canonical_json(origin)
    connection.execute(
        "INSERT INTO aep.domain_schema_origin VALUES (true,%s,%s,%s,%s,%s)",
        (profile.domain, origin["database_origin_sha256"], Jsonb(origin), raw, digest(raw)),
    )
    for name, body in (
        ("domain_custody_immutable", IMMUTABLE_BODY),
        ("domain_original_guard", GUARD_BODY),
    ):
        connection.execute(
            sql.SQL(
                "CREATE FUNCTION aep.{}() RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS {}"
            ).format(sql.Identifier(name), sql.Literal(body))
        )
        connection.execute(
            sql.SQL("REVOKE ALL ON FUNCTION aep.{}() FROM PUBLIC").format(sql.Identifier(name))
        )
    for table in (ledger_name, CHECKSUMS, PROVENANCE, TABLE):
        connection.execute(
            sql.SQL("REVOKE ALL ON {} FROM PUBLIC, {}").format(
                sql.Identifier("aep", table), runtime
            )
        )
        if table == TABLE:
            connection.execute(
                "CREATE TRIGGER immutable BEFORE INSERT OR UPDATE OR DELETE ON aep.domain_installation_originals FOR EACH ROW EXECUTE FUNCTION aep.domain_original_guard()"
            )
            connection.execute(
                "CREATE TRIGGER immutable_truncate BEFORE TRUNCATE ON aep.domain_installation_originals FOR EACH STATEMENT EXECUTE FUNCTION aep.domain_custody_immutable()"
            )
        else:
            connection.execute(
                sql.SQL(
                    "CREATE TRIGGER immutable BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE ON {} FOR EACH STATEMENT EXECUTE FUNCTION aep.domain_custody_immutable()"
                ).format(sql.Identifier("aep", table))
            )
    verify_schema(connection, binding, projection)
