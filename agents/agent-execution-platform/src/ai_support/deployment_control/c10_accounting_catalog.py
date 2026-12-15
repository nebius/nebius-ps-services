"""Frozen PostgreSQL 18 C10 source catalogs; expectations precede the M69 trial."""

import hashlib
import re

from psycopg.pq import TransactionStatus

from ai_support.contracts import canonical_json

# Independently frozen from the accepted DDL before upgrade qualification.
# Role identities are normalized only to the checked owner and fixed runtime.
TABLES = ("configuration_evidence", "project_model_operations")
FUNCTIONS = ("enrollment_source_guard", "guard_configuration_evidence", "guard_model_operation")
PREDECESSOR_CATALOG_SHA256 = "90245500cf08786d96ad38557ec88dcd79ddd08b838ee6ed3ed0ca7d84e6f350"
EXPECTED_CATALOG_SHA256 = "52d0c4be2887bfddb54882879b7ec317debb3e44939601d0c1e4bb6b5ae8a30c"


def _digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def _catalog(connection, binding):
    """Observe only metadata; never execute DDL, infer grants or repair a catalog."""
    runtime = binding["runtime_role"]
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
                "SELECT rulename FROM pg_rewrite WHERE ev_class=to_regclass(%s) ORDER BY 1", (name,)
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
    result["functions"] = [(*row[:2], _digest(row[2]), *row[3:]) for row in functions]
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
                row[5],
            )
            for row in table["policies"]
        ]
    return result


def _observed_digest(connection, binding):
    runtime = binding["runtime_role"]
    if (
        connection.info.transaction_status != TransactionStatus.INTRANS
        or type(runtime) is not str
        or re.fullmatch(r"[a-z][a-z0-9_]{0,62}", runtime) is None
        or connection.execute("SHOW search_path").fetchone() != ("pg_catalog",)
    ):
        raise ValueError("c10_accounting_schema")
    observed = canonical_json(_catalog(connection, binding))
    return hashlib.sha256(observed).hexdigest()


def verify_predecessor(connection, binding):
    """Verify the independently frozen original affected M68 catalogs."""
    if _observed_digest(connection, binding) != PREDECESSOR_CATALOG_SHA256:
        raise ValueError("c10_accounting_schema")


def verify_schema(connection, binding):
    """Verify complete catalogs with only the three independently selected deltas."""
    if _observed_digest(connection, binding) != EXPECTED_CATALOG_SHA256:
        raise ValueError("c10_accounting_schema")
