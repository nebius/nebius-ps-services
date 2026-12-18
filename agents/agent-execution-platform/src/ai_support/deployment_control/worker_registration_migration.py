"""Unnumbered forward body. The numbered predecessor/ledger owner is separate.

The PostgreSQL 18 catalog fingerprints cover exact deparsed CHECK expressions,
NOT NULL enforcement, columns, indexes, triggers, function bodies and ACLs. They
are qualified against the repository's current shared registry and the reviewed
schema fragments, not learned from a database being admitted.
"""

import hashlib
import re

from psycopg import sql
from psycopg.pq import TransactionStatus

from ai_support.contracts import canonical_json

from . import worker_registration_schema as schema

SHARED_CATALOG_SHA256 = "9565320dc2b4d8c6cc38302fb7cd8700177abd77d575f7a707cd2b40d34de1c0"
WORKER_CATALOG_SHA256 = "160a2249fd3fe50e1d91f597e9c00d92f38fa67385dba4298d0602ada88e4aab"
_SHARED = ("lifecycle_registrations", "lifecycle_operator_receipts")
_FUNCTIONS = ("guard_lifecycle_registration", "guard_lifecycle_receipt")


def _require(value):
    if not value:
        raise ValueError("Case-worker registry schema rejected")


def _catalog(connection, runtime, *, worker):
    """Read-only, portable catalog description; no OIDs or fixture role names."""
    tables = (*_SHARED, schema.TABLE) if worker else _SHARED
    functions = (
        (*_FUNCTIONS, *(name for name, _ in schema.FUNCTION_BODIES)) if worker else _FUNCTIONS
    )
    result = {}
    for name in tables:
        target = "aep." + name
        relation = {}
        relation["table"] = connection.execute(
            "SELECT relkind,relpersistence,relrowsecurity,relforcerowsecurity,"
            "relowner=current_user::regrole,relispartition,reloptions,"
            "(SELECT count(*) FROM pg_policy WHERE polrelid=c.oid),"
            "(SELECT count(*) FROM pg_inherits WHERE inhrelid=c.oid OR inhparent=c.oid) "
            "FROM pg_class c WHERE oid=to_regclass(%s)",
            (target,),
        ).fetchone()
        relation["columns"] = connection.execute(
            "SELECT a.attname,format_type(a.atttypid,a.atttypmod),a.attnotnull,"
            "a.attidentity,a.attgenerated,a.attisdropped,pg_get_expr(d.adbin,d.adrelid),"
            "a.attcollation=CASE WHEN a.atttypid='text'::regtype THEN 'default'::regcollation ELSE 0 END "
            "FROM pg_attribute a LEFT JOIN pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum "
            "WHERE a.attrelid=to_regclass(%s) AND a.attnum>0 ORDER BY a.attnum",
            (target,),
        ).fetchall()
        relation["constraints"] = connection.execute(
            "SELECT conname,contype,pg_get_constraintdef(oid),convalidated,conenforced,"
            "connoinherit,condeferrable,condeferred,conislocal,coninhcount "
            "FROM pg_constraint WHERE conrelid=to_regclass(%s) ORDER BY conname",
            (target,),
        ).fetchall()
        relation["indexes"] = connection.execute(
            "SELECT pg_get_indexdef(i.indexrelid),i.indisunique,i.indisprimary,i.indisvalid,"
            "i.indisready,i.indislive,i.indimmediate,c.relowner=current_user::regrole,c.reloptions "
            "FROM pg_index i JOIN pg_class c ON c.oid=i.indexrelid "
            "WHERE i.indrelid=to_regclass(%s) ORDER BY c.relname",
            (target,),
        ).fetchall()
        relation["triggers"] = connection.execute(
            "SELECT pg_get_triggerdef(oid),tgenabled,tgtype,tgdeferrable,tginitdeferred,"
            "tgnargs,encode(tgargs,'hex'),tgqual IS NULL "
            "FROM pg_trigger WHERE tgrelid=to_regclass(%s) AND NOT tgisinternal ORDER BY tgname",
            (target,),
        ).fetchall()
        relation["foreign_triggers"] = connection.execute(
            "SELECT c.conname,count(t.oid),bool_and(t.tgenabled='O') "
            "FROM pg_constraint c LEFT JOIN pg_trigger t ON t.tgconstraint=c.oid "
            "WHERE c.conrelid=to_regclass(%s) AND c.contype='f' GROUP BY c.conname ORDER BY c.conname",
            (target,),
        ).fetchall()
        relation["acl"] = connection.execute(
            "SELECT CASE WHEN x.grantee=c.relowner THEN 'owner' WHEN x.grantee=%s::regrole "
            "THEN 'runtime' ELSE 'unexpected' END,x.privilege_type,x.is_grantable,"
            "x.grantor=c.relowner FROM pg_class c CROSS JOIN LATERAL "
            "aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) x "
            "WHERE c.oid=to_regclass(%s) ORDER BY 1,2",
            (runtime, target),
        ).fetchall()
        relation["column_acl"] = connection.execute(
            "SELECT count(*) FROM pg_attribute a CROSS JOIN LATERAL aclexplode(a.attacl) x "
            "WHERE a.attrelid=to_regclass(%s)",
            (target,),
        ).fetchone()
        result[target] = relation
    for name in functions:
        target = "aep." + name + "()"
        result[target] = {
            "definition": connection.execute(
                "SELECT p.prosrc,p.probin,p.prosecdef,p.proconfig,l.lanname,"
                "p.proowner=current_user::regrole,p.prorettype::regtype::text,"
                "p.provolatile,p.proparallel,p.prokind,p.proleakproof,p.proisstrict,p.proretset,"
                "p.pronargs,p.pronargdefaults,p.procost,p.prorows "
                "FROM pg_proc p JOIN pg_language l ON l.oid=p.prolang "
                "WHERE p.oid=to_regprocedure(%s)",
                (target,),
            ).fetchone(),
            "acl": connection.execute(
                "SELECT x.grantee=p.proowner,x.privilege_type,x.is_grantable,x.grantor=p.proowner "
                "FROM pg_proc p CROSS JOIN LATERAL "
                "aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) x "
                "WHERE p.oid=to_regprocedure(%s) ORDER BY 1,2",
                (target,),
            ).fetchall(),
        }
    # psycopg tuples are converted explicitly; canonical_json accepts JSON values.
    import json

    return json.loads(json.dumps(result))


def _verify(connection, runtime, *, worker):
    _require(type(runtime) is str and re.fullmatch(r"[a-z][a-z0-9_]{0,62}", runtime))
    _require(connection.info.transaction_status == TransactionStatus.INTRANS)
    _require(connection.execute("SHOW search_path").fetchone() == ("pg_catalog",))
    fingerprint = hashlib.sha256(
        canonical_json(_catalog(connection, runtime, worker=worker))
    ).hexdigest()
    _require(fingerprint == (WORKER_CATALOG_SHA256 if worker else SHARED_CATALOG_SHA256))


def verify_schema(connection, runtime):
    """Fail closed on exact protected catalog drift, without DDL or a ledger write."""
    _verify(connection, runtime, worker=True)


def migrate_case_worker_registration(connection, runtime):
    """Caller owns transaction, checked owner, exact predecessor and ledger entry."""
    _require(connection.info.transaction_status == TransactionStatus.INTRANS)
    if connection.execute("SELECT to_regclass('aep.case_worker_bindings')").fetchone()[0]:
        verify_schema(connection, runtime)
        return
    _verify(connection, runtime, worker=False)
    connection.execute(
        sql.SQL("ALTER TABLE aep.lifecycle_registrations DROP CONSTRAINT {}").format(
            sql.Identifier(schema.REGISTRY_ROLE_CONSTRAINT[0])
        )
    )
    connection.execute(
        sql.SQL("ALTER TABLE aep.lifecycle_registrations ADD CONSTRAINT {} ").format(
            sql.Identifier(schema.REGISTRY_ROLE_CONSTRAINT[0])
        )
        + sql.SQL(schema.REGISTRY_ROLE_CONSTRAINT[1])
    )
    connection.execute(schema.CREATE_TABLE)
    for statement in (*schema.FUNCTIONS, *schema.TRIGGERS, *schema.PUBLIC_REVOKES):
        connection.execute(statement)
    connection.execute(schema.RUNTIME_GRANT.format(sql.Identifier(runtime)))
    verify_schema(connection, runtime)
