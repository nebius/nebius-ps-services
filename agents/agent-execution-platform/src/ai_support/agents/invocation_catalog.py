"""Frozen complete PostgreSQL 18 invocation catalog; independent of the target."""

import hashlib
import re

from psycopg.pq import TransactionStatus

from ai_support.contracts import canonical_json

# Independently frozen from the accepted DDL before upgrade qualification.
# Role identities are normalized only to the checked owner and fixed runtime.
TABLES = ("agent_invocation_heads", "agent_invocation_originals")
EXPECTED_CATALOG_SHA256 = "71e54ca19bbd88450897a5619a89ee440786e6b880bff461064b0111ad51a6d4"


def _digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def _catalog(connection, runtime):
    """Observe only metadata; never execute DDL, infer grants or repair a catalog."""
    names = ["aep." + name for name in TABLES]
    result = {
        "relations": connection.execute(
            "SELECT c.relname,c.relkind,c.relrowsecurity,c.relforcerowsecurity,"
            "c.relowner=current_user::regrole,c.relpersistence,c.relispartition,c.reloptions,c.reloftype=0,NOT EXISTS(SELECT FROM pg_inherits h WHERE h.inhrelid=c.oid OR h.inhparent=c.oid) "
            "FROM pg_class c WHERE c.relnamespace='aep'::regnamespace "
            "AND left(c.relname,17)='agent_invocation_' AND c.relkind IN ('r','p','v','m','f','S','c') ORDER BY 1"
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
        for row in constraints:
            if row[0] in {"agent_invocation_canonical", "agent_invocation_digest"}:
                row = (*row[:2], "sha256:" + _digest(row[2]), *row[3:])
            table["constraints"].append(row)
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
        "WHERE n.nspname='aep' AND left(p.proname,17)='agent_invocation_' "
        "AND NOT t.tgrelid=ANY(%s::regclass[]) ORDER BY 1,2",
        (names,),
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
    functions = connection.execute(
        "SELECT p.proname,oidvectortypes(p.proargtypes),p.prosrc,p.prosecdef,p.proconfig,l.lanname,"
        "p.proowner=current_user::regrole,p.prorettype::regtype::text,p.provolatile,p.prokind,"
        "p.proleakproof,p.proisstrict,p.proretset,p.proparallel,p.prosupport=0,p.provariadic=0,"
        "p.pronargdefaults,p.proargnames,p.proargmodes,p.probin,p.prosqlbody IS NULL "
        "FROM pg_proc p JOIN pg_language l ON l.oid=p.prolang "
        "WHERE p.pronamespace='aep'::regnamespace AND left(p.proname,17)='agent_invocation_' "
        "ORDER BY 1,2"
    ).fetchall()
    result["functions"] = [(*row[:2], _digest(row[2]), *row[3:]) for row in functions]
    result["function_grants"] = connection.execute(
        "SELECT p.proname,oidvectortypes(p.proargtypes),CASE WHEN x.grantee=p.proowner THEN '$owner' "
        "WHEN x.grantee=%s::regrole THEN '$runtime' ELSE pg_get_userbyid(x.grantee) END,"
        "x.privilege_type,x.is_grantable FROM pg_proc p CROSS JOIN LATERAL "
        "aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) x "
        "WHERE p.pronamespace='aep'::regnamespace AND left(p.proname,17)='agent_invocation_' ORDER BY 1,2,3,4",
        (runtime,),
    ).fetchall()
    return result


def verify_schema(connection, runtime):
    """Compare the complete fixed catalog; never infer expectations or repair it."""
    if (
        connection.info.transaction_status != TransactionStatus.INTRANS
        or type(runtime) is not str
        or re.fullmatch(r"[a-z][a-z0-9_]{0,62}", runtime) is None
        or connection.execute("SHOW search_path").fetchone() != ("pg_catalog",)
    ):
        raise ValueError("agent_invocation_schema")
    observed = canonical_json(_catalog(connection, runtime))
    if hashlib.sha256(observed).hexdigest() != EXPECTED_CATALOG_SHA256:
        raise ValueError("agent_invocation_schema")
