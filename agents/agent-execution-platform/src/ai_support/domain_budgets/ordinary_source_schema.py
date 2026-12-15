"""Complete fixed M69 application catalog with the selected unnumbered v3 delta."""

import hashlib

from psycopg import sql
from psycopg.pq import TransactionStatus

from ai_support.contracts import canonical_json
from ai_support.db import installation_schema as installation

from .c10_tail_migration import _checked_binding
from .enrollment_records import require

EXPECTED_CATALOG_SHA256 = "19fe9e39214ed2ab8a8eec85b94631f8ef9b4e12ccdcd4184099b4cef70a65b7"
INSTALLED_CATALOG_SHA256 = "71c0ad8a233dce395871b1ae57776bce5d79b0d956b8dbd6f9d2db8acc2db291"


def _runtime_trigger_arguments(rows, runtime):
    """Normalize only the twelve source-declared, bound runtime arguments."""
    functions = {
        ("local_attempts", "runtime_guard"): "local_auth_guard",
        ("local_buckets", "runtime_guard"): "local_auth_guard",
        ("local_challenges", "runtime_guard"): "local_auth_guard",
        ("local_enrollments", "runtime_guard"): "local_auth_guard",
        ("local_sessions", "runtime_guard"): "local_auth_guard",
        ("local_audit", "journal_order"): "local_auth_journal_guard",
        ("local_denials", "journal_order"): "local_auth_journal_guard",
        ("local_outbox", "journal_order"): "local_auth_journal_guard",
        ("local_platforms", "journal_order"): "local_auth_journal_guard",
        ("local_journal_operations", "journal_publication"): "local_journal_guard",
        ("local_journal_pins", "journal_publication"): "local_journal_guard",
        ("local_outbox", "journal_publication"): "local_journal_guard",
    }
    expected = (runtime.encode("utf-8") + b"\0").hex()
    result = []
    for row in rows:
        function = functions.get(tuple(row[:2]))
        if function is None:
            result.append(row)
            continue
        if (
            tuple(row[6:9]) != ("aep", function, "")
            or type(row[9]) is not int
            or row[9] != 1
            or row[10] != expected
        ):
            raise ValueError("source_catalog_trigger_role")
        result.append((*row[:10], b"$runtime\0".hex(), *row[11:]))
    return result


def _catalog(connection, binding):
    """Observe only metadata; never execute DDL, infer grants or repair a catalog."""
    runtime = binding["runtime_role"]
    TABLES = tuple(
        row[0]
        for row in connection.execute(
            "SELECT relname FROM pg_class WHERE relnamespace='aep'::regnamespace "
            "AND relkind IN ('r','p','v','m','f','S','c') ORDER BY relname"
        ).fetchall()
    )
    FUNCTIONS = tuple(
        row[0]
        for row in connection.execute(
            "SELECT DISTINCT proname FROM pg_proc WHERE pronamespace='aep'::regnamespace ORDER BY proname"
        ).fetchall()
    )
    names = ["aep." + name for name in TABLES]
    result = {
        "relations": connection.execute(
            "SELECT c.relname,c.relkind,c.relrowsecurity,c.relforcerowsecurity,"
            "c.relowner=current_user::regrole,c.relpersistence,c.relispartition,c.reloptions,c.reloftype=0,NOT EXISTS(SELECT FROM pg_inherits h WHERE h.inhrelid=c.oid OR h.inhparent=c.oid) "
            "FROM pg_class c WHERE c.relnamespace='aep'::regnamespace "
            "AND c.relname=ANY(%s) AND c.relkind IN ('r','p','v','m','f','S','c') ORDER BY 1",
            (list(TABLES),),
        ).fetchall(),
    }
    tables = {}
    for name in names:
        table = {
            "columns": connection.execute(
                "SELECT a.attname,format_type(a.atttypid,a.atttypmod),a.attnotnull,"
                "a.attidentity,a.attgenerated,a.attisdropped,pg_get_expr(d.adbin,d.adrelid),"
                "a.attcollation=CASE WHEN a.atttypid='text'::regtype THEN 'default'::regcollation ELSE 0 END "
                "FROM pg_attribute a LEFT JOIN pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum "
                "WHERE a.attrelid=to_regclass(%s) AND a.attnum>0 ORDER BY a.attnum",
                (name,),
            ).fetchall(),
            "rewrites": connection.execute(
                "SELECT rulename,pg_get_ruledef(oid) FROM pg_rewrite WHERE ev_class=to_regclass(%s) ORDER BY 1",
                (name,),
            ).fetchall(),
            "constraints": [],
            "policies": connection.execute(
                "SELECT polname,polcmd,polpermissive,polroles,pg_get_expr(polqual,polrelid),"
                "pg_get_expr(polwithcheck,polrelid) FROM pg_policy "
                "WHERE polrelid=to_regclass(%s) ORDER BY 1",
                (name,),
            ).fetchall(),
            "grants": connection.execute(
                "SELECT CASE WHEN x.grantee=c.relowner THEN '$owner' "
                "WHEN x.grantee=%s::regrole THEN '$runtime' ELSE pg_get_userbyid(x.grantee) END,"
                "x.privilege_type,x.is_grantable FROM pg_class c CROSS JOIN LATERAL "
                "aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) x "
                "WHERE c.oid=to_regclass(%s) ORDER BY 1,2",
                (runtime, name),
            ).fetchall(),
            "column_grants": connection.execute(
                "SELECT a.attname,CASE WHEN x.grantee=c.relowner THEN '$owner' "
                "WHEN x.grantee=%s::regrole THEN '$runtime' ELSE pg_get_userbyid(x.grantee) END,"
                "x.privilege_type,x.is_grantable FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid "
                "CROSS JOIN LATERAL aclexplode(a.attacl) x WHERE c.oid=to_regclass(%s) ORDER BY 1,2,3",
                (runtime, name),
            ).fetchall(),
            "indexes": connection.execute(
                "SELECT pg_get_indexdef(i.indexrelid),i.indisunique,i.indisprimary,i.indisexclusion,"
                "i.indimmediate,i.indisvalid,i.indisready,i.indislive,(SELECT x.relowner=current_user::regrole AND x.reloptions IS NULL FROM pg_class x WHERE x.oid=i.indexrelid) "
                "FROM pg_index i WHERE i.indrelid=to_regclass(%s) ORDER BY 1",
                (name,),
            ).fetchall(),
        }
        constraints = connection.execute(
            "SELECT conname,contype,pg_get_constraintdef(oid),convalidated,conenforced,"
            "connoinherit,condeferrable,condeferred,conislocal,coninhcount,conparentid=0,conperiod "
            "FROM pg_constraint WHERE conrelid=to_regclass(%s) ORDER BY conname",
            (name,),
        ).fetchall()
        table["constraints"] = constraints
        tables[name] = table
    result["tables"] = tables
    result["triggers"] = connection.execute(
        "SELECT c.relname,t.tgname,t.tgtype,t.tgdeferrable,t.tginitdeferred,t.tgenabled,"
        "n.nspname,p.proname,oidvectortypes(p.proargtypes),t.tgnargs,encode(t.tgargs,'hex'),"
        "t.tgqual IS NULL,t.tgattr::text,t.tgoldtable,t.tgnewtable,t.tgparentid=0,"
        "coalesce(k.contype::text,''),coalesce(k.condeferrable,false),coalesce(k.condeferred,false) "
        "FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_proc p ON p.oid=t.tgfoid "
        "JOIN pg_namespace n ON n.oid=p.pronamespace LEFT JOIN pg_constraint k ON k.oid=t.tgconstraint "
        "WHERE t.tgrelid=ANY(%s::regclass[]) AND NOT t.tgisinternal ORDER BY 1,2",
        (names,),
    ).fetchall()
    result["triggers"] = _runtime_trigger_arguments(result["triggers"], runtime)
    result["external_triggers"] = connection.execute(
        "SELECT c.relname,t.tgname,t.tgtype,t.tgdeferrable,t.tginitdeferred,t.tgenabled,"
        "n.nspname,p.proname,oidvectortypes(p.proargtypes),t.tgnargs,encode(t.tgargs,'hex'),"
        "t.tgqual IS NULL,t.tgattr::text,t.tgoldtable,t.tgnewtable,t.tgparentid=0,t.tgisinternal,"
        "coalesce(k.contype::text,''),coalesce(k.condeferrable,false),coalesce(k.condeferred,false) "
        "FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_proc p ON p.oid=t.tgfoid "
        "JOIN pg_namespace n ON n.oid=p.pronamespace LEFT JOIN pg_constraint k ON k.oid=t.tgconstraint "
        "WHERE n.nspname='aep' AND p.proname=ANY(%s) "
        "AND NOT t.tgrelid=ANY(%s::regclass[]) ORDER BY 1,2",
        (list(FUNCTIONS), names),
    ).fetchall()
    result["foreign_triggers"] = connection.execute(
        "SELECT c.conname,r.relname,t.tgtype,t.tgdeferrable,t.tginitdeferred,t.tgenabled,"
        "n.nspname,p.proname,oidvectortypes(p.proargtypes),t.tgnargs,encode(t.tgargs,'hex'),"
        "t.tgqual IS NULL,t.tgattr::text,t.tgoldtable,t.tgnewtable,t.tgparentid=0,t.tgisinternal "
        "FROM pg_constraint c JOIN pg_trigger t ON t.tgconstraint=c.oid "
        "JOIN pg_class r ON r.oid=t.tgrelid JOIN pg_proc p ON p.oid=t.tgfoid "
        "JOIN pg_namespace n ON n.oid=p.pronamespace WHERE c.contype='f' "
        "AND c.conrelid=ANY(%s::regclass[]) ORDER BY 1,2,3,8",
        (names,),
    ).fetchall()
    result["incoming_foreign_constraints"] = connection.execute(
        "SELECT c.conrelid::regclass::text,c.confrelid::regclass::text,c.conname,"
        "c.connamespace::regnamespace::text,pg_get_constraintdef(c.oid),"
        "c.convalidated,c.conenforced,c.connoinherit,c.condeferrable,c.condeferred,"
        "c.conislocal,c.coninhcount,c.conparentid=0,c.conperiod,c.conindid::regclass::text "
        "FROM pg_constraint c WHERE c.contype='f' AND c.confrelid=ANY(%s::regclass[]) "
        "ORDER BY 1,2,3",
        (names,),
    ).fetchall()
    result["incoming_foreign_triggers"] = connection.execute(
        "SELECT c.conrelid::regclass::text,c.confrelid::regclass::text,c.conname,"
        "t.tgrelid::regclass::text,t.tgtype,t.tgdeferrable,t.tginitdeferred,t.tgenabled,"
        "n.nspname,p.proname,oidvectortypes(p.proargtypes),t.tgnargs,encode(t.tgargs,'hex'),"
        "t.tgqual IS NULL,t.tgattr::text,t.tgoldtable,t.tgnewtable,t.tgparentid=0,t.tgisinternal,"
        "t.tgconstrrelid::regclass::text,t.tgconstrindid::regclass::text "
        "FROM pg_constraint c JOIN pg_trigger t ON t.tgconstraint=c.oid "
        "JOIN pg_proc p ON p.oid=t.tgfoid JOIN pg_namespace n ON n.oid=p.pronamespace "
        "WHERE c.contype='f' AND c.confrelid=ANY(%s::regclass[]) ORDER BY 1,2,3,4,5,10",
        (names,),
    ).fetchall()
    functions = connection.execute(
        "SELECT p.proname,oidvectortypes(p.proargtypes),p.prosrc,p.prosecdef,p.proconfig,l.lanname,"
        "p.proowner=current_user::regrole,p.prorettype::regtype::text,p.provolatile,p.prokind,"
        "p.proleakproof,p.proisstrict,p.proretset,p.proparallel,p.prosupport=0,p.provariadic=0,"
        "p.pronargdefaults,p.proargnames,p.proargmodes,p.probin,p.prosqlbody IS NULL "
        "FROM pg_proc p JOIN pg_language l ON l.oid=p.prolang "
        "WHERE p.pronamespace='aep'::regnamespace AND p.proname=ANY(%s) "
        "ORDER BY 1,2",
        (list(FUNCTIONS),),
    ).fetchall()

    def body_digest(value):
        for role in ("owner", "runtime", "migration"):
            value = value.replace("'" + binding[role + "_role"] + "'", "'$" + role + "'")
        return hashlib.sha256(value.encode()).hexdigest()

    result["functions"] = [(*row[:2], body_digest(row[2]), *row[3:]) for row in functions]
    result["function_grants"] = connection.execute(
        "SELECT p.proname,oidvectortypes(p.proargtypes),CASE WHEN x.grantee=p.proowner THEN '$owner' "
        "WHEN x.grantee=%s::regrole THEN '$runtime' ELSE pg_get_userbyid(x.grantee) END,"
        "x.privilege_type,x.is_grantable FROM pg_proc p CROSS JOIN LATERAL "
        "aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) x "
        "WHERE p.pronamespace='aep'::regnamespace AND p.proname=ANY(%s) ORDER BY 1,2,3,4",
        (runtime, list(FUNCTIONS)),
    ).fetchall()
    role_rows = connection.execute("SELECT oid,rolname FROM pg_roles").fetchall()
    roles = {
        oid: (
            "$owner" if name == binding["owner_role"] else "$runtime" if name == runtime else name
        )
        for oid, name in role_rows
    }
    roles[0] = "$public"
    expected = "(SESSION_USER = '" + binding["migration_role"] + "'::name)"
    for table in tables.values():
        table["policies"] = [
            (
                *row[:3],
                [roles[role] for role in row[3]],
                "$migration" if row[4] == expected else row[4],
                "$migration" if row[5] == expected else row[5],
            )
            for row in table["policies"]
        ]
    result["schema"] = connection.execute(
        "SELECT nspname,nspowner=current_user::regrole FROM pg_namespace WHERE nspname='aep'"
    ).fetchall()
    result["schema_grants"] = connection.execute(
        "SELECT CASE WHEN x.grantee=n.nspowner THEN '$owner' WHEN x.grantee=%s::regrole THEN '$runtime' "
        "ELSE pg_get_userbyid(x.grantee) END,x.privilege_type,x.is_grantable "
        "FROM pg_namespace n CROSS JOIN LATERAL aclexplode(coalesce(n.nspacl,acldefault('n',n.nspowner))) x "
        "WHERE n.nspname='aep' ORDER BY 1,2",
        (runtime,),
    ).fetchall()
    result["types"] = connection.execute(
        "SELECT t.typname,t.typtype,t.typcategory,t.typowner=current_user::regrole,t.typnotnull,"
        "t.typbasetype::regtype::text,t.typtypmod,t.typdefault,t.typelem::regtype::text,"
        "t.typinput::regproc::text,t.typoutput::regproc::text "
        "FROM pg_type t WHERE t.typnamespace='aep'::regnamespace ORDER BY t.typname"
    ).fetchall()
    result["enum_values"] = connection.execute(
        "SELECT t.typname,e.enumsortorder,e.enumlabel FROM pg_enum e JOIN pg_type t ON t.oid=e.enumtypid "
        "WHERE t.typnamespace='aep'::regnamespace ORDER BY 1,2"
    ).fetchall()
    result["sequences"] = connection.execute(
        "SELECT s.seqrelid::regclass::text,s.seqtypid::regtype::text,s.seqstart,s.seqincrement,"
        "s.seqmax,s.seqmin,s.seqcache,s.seqcycle FROM pg_sequence s JOIN pg_class c ON c.oid=s.seqrelid "
        "WHERE c.relnamespace='aep'::regnamespace ORDER BY 1"
    ).fetchall()
    result["extensions"] = connection.execute(
        "SELECT extname,extversion,extnamespace::regnamespace::text FROM pg_extension ORDER BY extname"
    ).fetchall()
    return result


def _verify_catalog(connection, binding, expected):
    _checked_binding(connection, binding)
    require(
        connection.info.transaction_status == TransactionStatus.INTRANS, "ordinary_source_catalog"
    )
    require(
        connection.execute("SHOW search_path").fetchone() == ("pg_catalog",),
        "ordinary_source_catalog",
    )
    installation._application_authority(connection, binding)
    require(expected is not None, "ordinary_source_catalog_unfrozen")
    require(
        hashlib.sha256(canonical_json(_catalog(connection, binding))).hexdigest() == expected,
        "ordinary_source_catalog",
    )


def verify_ordinary_source_forward(connection, binding):
    """Exact ordinary migration preparation; no installed provenance claim."""
    _verify_catalog(connection, binding, EXPECTED_CATALOG_SHA256)


def verify_current_schema(connection, binding, projection):
    """Exact records plus targeted catalogs; caller holds foundation lock."""
    owner, runtime = binding["owner_role"], binding["runtime_role"]
    origin = projection["origin"]
    installation._require(type(origin["target_version"]) is int and origin["target_version"] == 69)
    installation._require(
        type(origin["postconditions_version"]) is int and origin["postconditions_version"] == 19
    )
    installation._require(
        type(projection["units"]) is list
        and len(projection["units"]) == 69
        and all(type(unit["version"]) is int for unit in projection["units"])
        and [unit["version"] for unit in projection["units"]] == list(range(1, 70))
    )
    installation._application_authority(connection, binding)
    # Observation uses a fresh connection too; retain the Case verifier's fixed
    # catalog resolution without changing catalog contents or replaying DDL.
    connection.execute("SET LOCAL search_path=pg_catalog")
    _verify_catalog(connection, binding, INSTALLED_CATALOG_SHA256)
    ledger_name = binding["migration_ledger"].split(".")[-1]
    for name in (
        ledger_name,
        installation.CHECKSUMS,
        installation.PROVENANCE,
        "local_platforms",
        "local_journal_pins",
    ):
        installation._require(
            connection.execute(
                "SELECT c.relkind,c.relpersistence FROM pg_class c JOIN pg_namespace n "
                "ON n.oid=c.relnamespace WHERE n.nspname='aep' AND c.relname=%s",
                (name,),
            ).fetchone()
            == ("r", "p")
        )
    installation._require(
        installation._columns(connection, ledger_name)
        == [
            ("version", "int4", True),
            ("applied_at", "timestamptz", True),
        ]
    )
    installation._require(
        installation._columns(connection, installation.CHECKSUMS)
        == [
            ("version", "int4", True),
            ("checksum", "text", True),
        ]
    )
    installation._require(
        connection.execute(
            "SELECT pg_get_constraintdef(oid,false),convalidated,conenforced FROM pg_constraint "
            "WHERE conrelid='aep.application_migration_checksums'::regclass "
            "AND conname='application_migration_checksums_version_check'"
        ).fetchall()
        == [("CHECK (((version >= 1) AND (version <= 69)))", True, True)]
    )
    installation._require(
        installation._columns(connection, installation.PROVENANCE)
        == [
            ("singleton", "bool", True),
            ("origin", "jsonb", True),
        ]
    )
    installation._require(
        installation._columns(connection, "local_platforms")
        == [
            ("deployment_id", "text", True),
            ("environment_id", "text", True),
            ("recovery_generation", "text", True),
            ("completed_enrollment", "bool", True),
            ("epoch", "int8", True),
            ("sequence", "int8", True),
            ("head_sha256", "text", True),
            ("original_installation", "jsonb", False),
            ("mutation_seal", "jsonb", False),
        ]
    )
    installation._require(
        installation._columns(connection, "local_journal_pins")
        == [
            ("deployment_id", "text", True),
            ("environment_id", "text", True),
            ("recovery_generation", "text", True),
            ("record", "jsonb", True),
        ]
    )
    for name, columns in (
        (ledger_name, {"version"}),
        (installation.CHECKSUMS, {"version", "checksum"}),
        (installation.PROVENANCE, {"singleton", "origin"}),
    ):
        installation._runtime_metadata_reads(connection, runtime, name, columns)
        installation._public_excluded(connection, name)
    installation._require(
        connection.execute(
            "SELECT has_table_privilege(%s,'aep.local_platforms','SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,MAINTAIN'),"
            "has_column_privilege(%s,'aep.local_platforms','original_installation','SELECT'),"
            "has_column_privilege(%s,'aep.local_platforms','original_installation','SELECT WITH GRANT OPTION'),"
            "has_column_privilege(%s,'aep.local_platforms','original_installation','INSERT,UPDATE,REFERENCES')",
            (runtime, runtime, runtime, runtime),
        ).fetchone()
        == (False, True, False, False)
    )
    installation._public_excluded(connection, "local_platforms")
    ledger = sql.Identifier("aep", ledger_name)
    installation._require(
        connection.execute(
            sql.SQL("SELECT version FROM {} ORDER BY version").format(ledger)
        ).fetchall()
        == [(unit["version"],) for unit in projection["units"]]
    )
    installation._require(
        connection.execute(
            "SELECT version,checksum FROM aep.application_migration_checksums ORDER BY version"
        ).fetchall()
        == [(unit["version"], unit["checksum"]) for unit in projection["units"]]
    )
    installation._require(
        connection.execute("SELECT singleton,origin FROM aep.application_schema_origin").fetchall()
        == [(True, projection["origin"])]
    )
    # tgtype bits: ROW=1, BEFORE=2, INSERT=4, DELETE=8, UPDATE=16, TRUNCATE=32.
    installation._guard(
        connection, "local_platforms", "original_installation", "local_original_guard", 31, owner
    )
    installation._guard(
        connection, "local_journal_pins", "original_installation", "local_original_guard", 7, owner
    )
    for name in (installation.CHECKSUMS, installation.PROVENANCE):
        installation._guard(
            connection, name, "immutable_schema_origin", "immutable_schema_origin", 62, owner
        )
    installation.verify_seal(connection, owner, runtime)
