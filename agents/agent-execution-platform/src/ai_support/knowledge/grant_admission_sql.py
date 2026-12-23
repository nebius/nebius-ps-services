"""Unregistered Application catalog contribution. No ledger, connection or commit owner.

The runtime can insert admissions under the current tenant and inspect its own
admissions. The other record families have no runtime writer. Their projections
remain unusable until the access and issuer owners are independently installed.
"""

import re

from psycopg import Connection, sql
from psycopg.pq import TransactionStatus

from ai_support.contracts import canonical_json
from ai_support.db.human_leases_migration import event_expression
from ai_support.knowledge.corpus_grant_records import SCOPE_FIELDS
from ai_support.knowledge.grant_admission_records import (
    digest,
    parse_admission,
    parse_decision,
    parse_delivery,
    parse_tail_page,
)

_ADMISSIONS = "knowledge_grant_admissions"
_DECISIONS = "knowledge_grant_decisions"
_DELIVERY = "knowledge_grant_authorization_delivery"
_PAGES = "knowledge_grant_tail_pages"
_ACCOUNT = "knowledge_grant_accounting"
_FAMILIES = {
    _ADMISSIONS: "admissions",
    _DECISIONS: "decisions",
    _DELIVERY: "deliveries",
    _PAGES: "pages",
}
_WIRE = {"wire_bytes": "bytea", "wire_sha256": "text"}
_PARENT = {"tenant_id": "text", "admission_id": "text", "admission_sha256": "text"}
_COLUMNS = {
    _ADMISSIONS: dict.fromkeys(
        (
            "tenant_id",
            "application_project_id",
            "source_profile_id",
            "corpus_id",
            "operation_id",
            "admission_id",
            "purpose",
            "actor_user_id",
            "human_lease_id",
            "command_sha256",
            "target_apply_admission_id",
            "target_apply_admission_sha256",
        ),
        "text",
    )
    | _WIRE,
    _DECISIONS: {**_PARENT, "decision_id": "text", **_WIRE},
    _DELIVERY: {
        "tenant_id": "text",
        "event_id": "text",
        "tenant_authorization_revision": "bigint",
        **_WIRE,
    },
    _PAGES: {**_PARENT, "receiver_boot_id": "text", "request_nonce": "text", **_WIRE},
    _ACCOUNT: {
        "tenant_id": "text",
        **dict.fromkeys(_FAMILIES.values(), "bigint"),
        "charged_bytes": "bigint",
    },
}
_NULLABLE = {"target_apply_admission_id", "target_apply_admission_sha256"}
_ADMISSION_FK = "FOREIGN KEY (tenant_id, admission_id, admission_sha256) REFERENCES aep.knowledge_grant_admissions(tenant_id, admission_id, wire_sha256)"
_CONSTRAINTS = {
    _ADMISSIONS: {
        "kg_admission_id": "PRIMARY KEY (admission_id)",
        "kg_admission_original": "UNIQUE (tenant_id, admission_id, wire_sha256)",
        "kg_admission_project": "FOREIGN KEY (tenant_id, application_project_id) REFERENCES aep.access_projects(tenant_id, application_project_id)",
        "kg_admission_human": "FOREIGN KEY (tenant_id, human_lease_id) REFERENCES aep.human_identity_leases(tenant_id, lease_id)",
        "kg_admission_target": "FOREIGN KEY (tenant_id, target_apply_admission_id, target_apply_admission_sha256) REFERENCES aep.knowledge_grant_admissions(tenant_id, admission_id, wire_sha256)",
    },
    _DECISIONS: {
        "kg_decision_id": "PRIMARY KEY (decision_id)",
        "kg_decision_once": "UNIQUE (admission_id)",
        "kg_decision_parent": _ADMISSION_FK,
    },
    _DELIVERY: {
        "kg_delivery_revision": "PRIMARY KEY (tenant_id, tenant_authorization_revision)",
        "kg_delivery_event": "UNIQUE (tenant_id, event_id)",
        "kg_delivery_tenant": "FOREIGN KEY (tenant_id) REFERENCES aep.tenants(tenant_id)",
    },
    _PAGES: {
        "kg_page_request": "PRIMARY KEY (admission_id, receiver_boot_id, request_nonce)",
        "kg_page_parent": _ADMISSION_FK,
    },
    _ACCOUNT: {
        "kg_accounting_tenant": "PRIMARY KEY (tenant_id)",
        "kg_accounting_parent": "FOREIGN KEY (tenant_id) REFERENCES aep.tenants(tenant_id)",
    },
}
# Bound the btree key even for four 512-character multibyte identifiers.
# The digest covers a canonical array. Reads additionally match all four scalars.
_SCOPE_INDEX = (
    "CREATE UNIQUE INDEX kg_apply_operation ON aep.knowledge_grant_admissions "
    "USING btree (scope_digest, operation_id) WHERE (purpose = 'apply'::text)"
)
_COLUMNS[_ADMISSIONS]["scope_digest"] = "text"
_POLICY = "(tenant_id = NULLIF(current_setting('aep.tenant_id'::text, true), ''::text))"
_ERROR = "RAISE EXCEPTION 'Knowledge grant invariant' USING ERRCODE='23514';"

# Closed records have ASCII keys and exact nonnegative integer numbers.
# Rebuilding from jsonb and comparing to the *original* bytes detects duplicate
# keys, alternate encodings, whitespace and wrong key order as well as bad UTF-8.
_CANONICAL = """DECLARE result text; BEGIN
 IF $2>16 THEN RAISE EXCEPTION 'Invalid grant depth'; END IF;
 CASE jsonb_typeof($1)
 WHEN 'object' THEN
  SELECT '{'||coalesce(string_agg(to_jsonb(key)::text||':'||
      aep.knowledge_grant_canonical(value,$2+1),',' ORDER BY key COLLATE "C"),'')||'}'
    INTO result FROM jsonb_each($1);
 WHEN 'array' THEN
  SELECT '['||coalesce(string_agg(aep.knowledge_grant_canonical(value,$2+1),',' ORDER BY ord),'')||']'
    INTO result FROM jsonb_array_elements($1) WITH ORDINALITY AS elements(value,ord);
 WHEN 'number' THEN
  IF $1::text !~ '^(0|[1-9][0-9]{0,15})$' OR $1::text::numeric>9007199254740991
    THEN RAISE EXCEPTION 'Invalid grant number'; END IF;
  result:=$1::text;
 ELSE result:=$1::text;
 END CASE;
 RETURN result;
END"""


def _sha(expression):
    return f"encode(sha256(convert_to(aep.knowledge_grant_canonical({expression},0),'UTF8')),'hex')"


def _admission_guard(runtime):
    scope = _sha(
        "jsonb_build_array(NEW.tenant_id,NEW.application_project_id,NEW.source_profile_id,NEW.corpus_id)"
    )
    return f"""
 IF session_user<>'{runtime}' OR NEW.actor_user_id IS DISTINCT FROM current_setting('aep.principal_id',true)
   OR NEW.application_project_id IS DISTINCT FROM current_setting('aep.project_id',true)
   OR NEW.scope_digest<>{scope} OR NEW.admission_id !~ '^[0-9a-f]{{32}}$'
   OR NEW.operation_id !~ '^[A-Za-z0-9][A-Za-z0-9_.:-]{{0,127}}$'
   OR char_length(NEW.application_project_id) NOT BETWEEN 1 AND 512
   OR char_length(NEW.source_profile_id) NOT BETWEEN 1 AND 512
   OR char_length(NEW.corpus_id) NOT BETWEEN 1 AND 512
   OR NEW.command_sha256 !~ '^[0-9a-f]{{64}}$'
   OR (v - ARRAY['schema_version','admission_id','purpose','tenant_id','application_project_id',
        'source_profile_id','corpus_id','operation_id','actor_user_id','source_session_sha256',
        'human_lease_id','human_lease_sha256','identity_provider_id','provider_revision',
        'principal_authorization_revision','tenant_authorization_revision','project_authorization_revision',
        'application_recovery_generation','admitted_at','expires_at','idle_expires_at','human_expires_at',
        'request_expires_at','command','command_sha256','target_apply_admission_id','target_apply_admission_sha256'])
        <> '{{}}'::jsonb
 THEN {_ERROR} END IF;
 IF NEW.purpose='apply' THEN
   IF NEW.target_apply_admission_id IS NOT NULL OR NEW.target_apply_admission_sha256 IS NOT NULL
       OR jsonb_typeof(v->'command') IS DISTINCT FROM 'object'
       OR octet_length(convert_to(aep.knowledge_grant_canonical(v->'command',0),'UTF8'))>65536
       OR NEW.command_sha256 IS DISTINCT FROM {_sha("v->'command'")}
       OR (v->'command' @> jsonb_build_object('tenant_id',NEW.tenant_id,'application_project_id',
            NEW.application_project_id,'source_profile_id',NEW.source_profile_id,'corpus_id',NEW.corpus_id,
            'operation_id',NEW.operation_id,'schema_version',1)) IS NOT TRUE
     THEN {_ERROR} END IF;
   item:=v->'command';
   IF item-ARRAY['schema_version','tenant_id','application_project_id','source_profile_id','corpus_id',
        'operation_id','expected_revision','expected_revision_sha256','action',
        'importer_principal_ids','reader_principal_ids'] <> '{{}}'::jsonb
      OR jsonb_typeof(item->'expected_revision') IS DISTINCT FROM 'number'
      OR (item->>'action' IN ('replace','deny')) IS NOT TRUE
      OR (CASE WHEN item->'expected_revision'='0'::jsonb
               THEN item->'expected_revision_sha256'='null'::jsonb
               ELSE jsonb_typeof(item->'expected_revision_sha256')='string'
                AND item->>'expected_revision_sha256' ~ '^[0-9a-f]{{64}}$' END) IS NOT TRUE
   THEN {_ERROR} END IF;
   FOR k IN SELECT unnest(ARRAY['importer_principal_ids','reader_principal_ids']) LOOP
     IF jsonb_typeof(item->k) IS DISTINCT FROM 'array' OR jsonb_array_length(item->k)>64
       OR (item->>'action'='deny' AND item->k<>'[]'::jsonb)
       OR EXISTS(SELECT FROM jsonb_array_elements(item->k) WITH ORDINALITY AS m(member,ord)
         WHERE jsonb_typeof(member)<>'string' OR char_length(member #>> '{{}}') NOT BETWEEN 1 AND 512
         OR (ord>1 AND (item->k->>(ord::int-2)) COLLATE "C">=(member #>> '{{}}') COLLATE "C"))
     THEN {_ERROR} END IF;
   END LOOP;
 ELSIF NEW.purpose='observe' THEN
   IF v->'command' IS DISTINCT FROM 'null'::jsonb OR NOT EXISTS(
      SELECT FROM aep.knowledge_grant_admissions a WHERE
      (a.tenant_id,a.application_project_id,a.source_profile_id,a.corpus_id,a.operation_id,a.actor_user_id,
       a.command_sha256,a.purpose,a.admission_id,a.wire_sha256)=
      (NEW.tenant_id,NEW.application_project_id,NEW.source_profile_id,NEW.corpus_id,NEW.operation_id,
       NEW.actor_user_id,NEW.command_sha256,'apply',NEW.target_apply_admission_id,NEW.target_apply_admission_sha256))
     THEN {_ERROR} END IF;
 ELSE {_ERROR} END IF;
 FOR k IN SELECT unnest(ARRAY['admitted_at','expires_at','idle_expires_at','human_expires_at','request_expires_at']) LOOP
   IF to_char((v->>k)::timestamptz AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"') IS DISTINCT FROM v->>k
     OR v->>k IS NULL THEN {_ERROR} END IF;
 END LOOP;
 IF (v->>'expires_at')::timestamptz<>least((v->>'admitted_at')::timestamptz+interval '30 seconds',
     (v->>'idle_expires_at')::timestamptz,(v->>'human_expires_at')::timestamptz,(v->>'request_expires_at')::timestamptz)
    OR (v->>'admitted_at')::timestamptz>clock_timestamp()
    OR (v->>'expires_at')::timestamptz<=clock_timestamp()
    OR (v->>'request_expires_at')::timestamptz>(v->>'admitted_at')::timestamptz+interval '10 seconds'
 THEN {_ERROR} END IF;
 IF NOT EXISTS (
   SELECT FROM aep.human_identity_leases l JOIN aep.human_lease_audit a USING(tenant_id,lease_id)
   JOIN aep.human_lease_outbox o USING(tenant_id,lease_id)
   JOIN aep.tenants t USING(tenant_id)
   JOIN aep.sessions s ON (s.tenant_id,s.session_hash)=(l.tenant_id,l.source_session_hash)
   JOIN aep.session_activity b ON (b.tenant_id,b.session_hash)=(s.tenant_id,s.session_hash)
   JOIN aep.identity_providers i ON (i.tenant_id,i.identity_provider_id)=(l.tenant_id,l.identity_provider_id)
   JOIN aep.principals p ON (p.tenant_id,p.principal_id)=(l.tenant_id,l.user_id)
   JOIN aep.access_projects j ON (j.tenant_id,j.application_project_id)=(l.tenant_id,NEW.application_project_id)
   WHERE l.tenant_id=NEW.tenant_id AND l.lease_id=NEW.human_lease_id AND l.user_id=NEW.actor_user_id
     AND to_jsonb(l.source_session_hash)=v->'source_session_sha256' AND to_jsonb(l.wire_sha256)=v->'human_lease_sha256'
     AND l.wire_sha256=encode(sha256(l.wire_bytes),'hex') AND a.record=o.record AND a.record={event_expression("l.")}
     AND to_jsonb(l.recovery_generation)=v->'application_recovery_generation'
     AND to_jsonb(l.identity_provider_id)=v->'identity_provider_id' AND to_jsonb(l.provider_revision)=v->'provider_revision'
     AND s.principal_id=l.user_id AND s.identity_provider_id=l.identity_provider_id
     AND s.provider_revision=l.provider_revision AND s.validated_at=l.validated_at AND NOT s.revoked
     AND s.expires_at=l.expires_at AND l.expires_at=(v->>'human_expires_at')::timestamptz
     AND s.authentication_metadata->'authorization_revision'=to_jsonb(l.authorization_revision)
     AND s.authentication_metadata->>'recovery_generation'=l.recovery_generation
     AND b.idle_expires_at=(v->>'idle_expires_at')::timestamptz
     AND i.state='active' AND i.revision=l.provider_revision AND p.access_state='active'
     AND p.identity_provider_id=l.identity_provider_id AND p.issuer=i.connection->>'issuer'
     AND p.authorization_revision>=l.authorization_revision
     AND to_jsonb(p.authorization_revision)=v->'principal_authorization_revision'
     AND to_jsonb(t.authorization_revision)=v->'tenant_authorization_revision'
     AND j.record->'authorization_revision'=v->'project_authorization_revision'
     AND EXISTS (
       SELECT FROM aep.role_assignments r JOIN aep.group_memberships m USING(tenant_id,group_id)
       JOIN aep.groups g USING(tenant_id,group_id) JOIN aep.custom_access_roles c USING(tenant_id,role_id)
       WHERE r.tenant_id=l.tenant_id AND m.user_id=l.user_id AND r.application_project_id=NEW.application_project_id
       AND (g.application_project_id IS NULL OR g.application_project_id=r.application_project_id)
       AND NOT c.deleted AND c.scope='project' AND c.record->'permissions' ? 'project.knowledge.manage'))
 THEN {_ERROR} END IF;"""


def _totals():
    # bytea_output=hex is fixed by the function owner, including at replay.
    parts = [
        f"SELECT '{family}' AS family,octet_length(convert_to(to_jsonb(r)::text,'UTF8')) AS charge "
        f"FROM aep.{table} r WHERE r.tenant_id=tenant"
        for table, family in _FAMILIES.items()
    ]
    counts = ", ".join(f"count(*) FILTER (WHERE family='{f}')" for f in _FAMILIES.values())
    return f"SELECT {counts},coalesce(sum(charge),0) FROM ({' UNION ALL '.join(parts)}) retained"


# Per tenant. The fixed accounting row itself is separate. Finite reserves
# protect denial processing from normal traffic, without promising infinite history.
_LIMITS = ((3584, 96 * 1024**2), (3840, 112 * 1024**2), (4096, 128 * 1024**2))


def _growth_guard():
    # The UPDATE itself must check the old counts, including after a lock wait.
    rows = "+".join(_FAMILIES.values())
    return (
        "("
        + " OR ".join(
            f"(tier={tier} AND {rows}+1<={limit} AND charged_bytes+charge<={size})"
            for tier, (limit, size) in enumerate(_LIMITS)
        )
        + ")"
    )


def _accounting():
    return f"""DECLARE tenant text:=nullif(current_setting('aep.tenant_id',true),'');
      a bigint; d bigint; e bigint; p bigint; b numeric; BEGIN
      IF tenant IS NULL THEN {_ERROR} END IF;
      SELECT * INTO a,d,e,p,b FROM ({_totals()}) totals;
      IF a+d+e+p>{_LIMITS[-1][0]} OR b>{_LIMITS[-1][1]} THEN RETURN false; END IF;
      IF NOT EXISTS (SELECT FROM aep.knowledge_grant_accounting WHERE tenant_id=tenant)
        THEN RETURN a+d+e+p=0 AND b=0; END IF;
      RETURN EXISTS (SELECT FROM aep.knowledge_grant_accounting WHERE tenant_id=tenant
       AND (admissions,decisions,deliveries,pages,charged_bytes)=(a,d,e,p,b)
       AND greatest(a,d,e,p,b)<=9007199254740991);
      END"""


def _storage_guard(runtime):
    charges = ", ".join(
        f"{family}={family}+CASE WHEN TG_TABLE_NAME='{table}' THEN 1 ELSE 0 END"
        for table, family in _FAMILIES.items()
    )
    return f"""DECLARE v jsonb; k text; item jsonb; parent jsonb;
 charge bigint; tier integer:=0; BEGIN
 IF TG_TABLE_SCHEMA<>'aep' OR TG_OP<>'INSERT'
   OR NEW.tenant_id IS DISTINCT FROM nullif(current_setting('aep.tenant_id',true),'')
   OR octet_length(NEW.wire_bytes) NOT BETWEEN 1 AND (CASE
       WHEN TG_TABLE_NAME IN ('{_ADMISSIONS}','{_PAGES}') THEN 131072 ELSE 16384 END)
   OR encode(sha256(NEW.wire_bytes),'hex')<>NEW.wire_sha256
 THEN {_ERROR} END IF;
 v:=convert_from(NEW.wire_bytes,'UTF8')::jsonb;
 IF jsonb_typeof(v)<>'object' OR v->'schema_version' IS DISTINCT FROM '1'::jsonb
   OR convert_to(aep.knowledge_grant_canonical(v,0),'UTF8')<>NEW.wire_bytes
   OR (v @> (to_jsonb(NEW)-ARRAY['wire_bytes','wire_sha256','scope_digest']-
       CASE WHEN TG_TABLE_NAME IN ('{_DECISIONS}','{_PAGES}') THEN ARRAY['tenant_id'] ELSE ARRAY[]::text[] END)) IS NOT TRUE
 THEN {_ERROR} END IF;
 IF TG_TABLE_NAME='{_ADMISSIONS}' THEN
   {_admission_guard(runtime)}
   IF NEW.purpose='apply' AND v->'command'->>'action'='deny' THEN tier:=1; END IF;
 ELSIF TG_TABLE_NAME='{_DELIVERY}' THEN
   tier:=CASE WHEN (v->>'denial_sha256') ~ '^[0-9a-f]{{64}}$' THEN 2 ELSE 1 END;
   IF NEW.tenant_authorization_revision<1 OR v->'previous_tenant_authorization_revision'
        IS DISTINCT FROM to_jsonb(NEW.tenant_authorization_revision-1)
   THEN {_ERROR} END IF;
 ELSE
   SELECT convert_from(a.wire_bytes,'UTF8')::jsonb INTO STRICT parent
   FROM aep.knowledge_grant_admissions a
   WHERE (a.tenant_id,a.admission_id,a.wire_sha256)=(NEW.tenant_id,NEW.admission_id,NEW.admission_sha256);
   IF parent->'application_recovery_generation' IS DISTINCT FROM v->'application_recovery_generation'
     THEN {_ERROR} END IF;
   IF parent->>'purpose'='apply' AND parent->'command'->>'action'='deny' THEN tier:=1; END IF;
   IF TG_TABLE_NAME='{_DECISIONS}' THEN
     IF v->>'outcome' IN ('denied','unavailable') THEN tier:=1; END IF;
     IF parent->'purpose' IS DISTINCT FROM v->'purpose'
       OR parent->'command_sha256' IS DISTINCT FROM v->'command_sha256' THEN {_ERROR} END IF;
   ELSIF TG_TABLE_NAME='{_PAGES}' THEN
     IF parent->>'purpose'<>'apply' OR jsonb_typeof(v->'entries') IS DISTINCT FROM 'array'
       OR jsonb_array_length(v->'entries')>32 OR jsonb_typeof(v->'admission_observation') IS DISTINCT FROM 'object'
       OR octet_length(convert_to(aep.knowledge_grant_canonical(v->'admission_observation',0),'UTF8'))>16384
       OR v->'admission_observation'->'original_human_sha256' IS DISTINCT FROM parent->'human_lease_sha256'
     THEN {_ERROR} END IF;
     FOR item IN SELECT value FROM jsonb_array_elements(v->'entries') LOOP
       IF octet_length(convert_to(aep.knowledge_grant_canonical(item,0),'UTF8'))>16384
         OR NOT EXISTS(SELECT FROM aep.knowledge_grant_authorization_delivery d WHERE
           d.tenant_id=NEW.tenant_id AND d.event_id=item->>'event_id'
           AND d.wire_bytes=convert_to(aep.knowledge_grant_canonical(item,0),'UTF8'))
       THEN {_ERROR} END IF;
     END LOOP;
   ELSE {_ERROR} END IF;
 END IF;
 INSERT INTO aep.knowledge_grant_accounting VALUES(NEW.tenant_id,0,0,0,0,0)
     ON CONFLICT (tenant_id) DO NOTHING;
 charge:=octet_length(convert_to(to_jsonb(NEW)::text,'UTF8'));
 UPDATE aep.knowledge_grant_accounting SET {charges}, charged_bytes=charged_bytes+charge
 WHERE tenant_id=NEW.tenant_id AND {_growth_guard()};
 IF NOT FOUND OR aep.knowledge_grant_totals() IS NOT TRUE THEN {_ERROR} END IF;
 IF TG_TABLE_NAME='{_PAGES}' THEN
   IF (SELECT count(*) FROM aep.knowledge_grant_tail_pages WHERE admission_id=NEW.admission_id)>20
   THEN {_ERROR} END IF;
 END IF;
 RETURN NEW;
END"""


# Signature maps to result type, security definer, runtime execution and source.
# The only callable check yields one boolean under the session's tenant guard.
def _functions(runtime):
    return {
        "knowledge_grant_canonical(jsonb, integer)": ("text", False, False, _CANONICAL),
        "knowledge_grant_totals()": ("boolean", True, True, _accounting()),
        "knowledge_grant_retain()": ("trigger", True, False, _storage_guard(runtime)),
        "knowledge_grant_immutable()": ("trigger", False, False, f"BEGIN {_ERROR} END"),
        "knowledge_grant_account_guard()": (
            "trigger",
            False,
            False,
            f"""BEGIN
             IF pg_trigger_depth()<>2 OR TG_OP='DELETE' OR
                (TG_OP='UPDATE' AND NEW.tenant_id IS DISTINCT FROM OLD.tenant_id)
             THEN {_ERROR} END IF;
             RETURN NEW;
            END""",
        ),
        "knowledge_grant_expiry()": (
            "trigger",
            False,
            False,
            f"""BEGIN
              IF (convert_from(NEW.wire_bytes,'UTF8')::jsonb->>'expires_at')::timestamptz<=clock_timestamp()
              THEN {_ERROR} END IF;
              RETURN NEW;
            END""",
        ),
    }


_TRIGGERS = [
    *(
        (table, "immutable", "BEFORE UPDATE OR DELETE", 27, "knowledge_grant_immutable", False)
        for table in _FAMILIES
    ),
    *((table, "retain", "AFTER INSERT", 5, "knowledge_grant_retain", False) for table in _FAMILIES),
    (
        _ACCOUNT,
        "guard_account",
        "BEFORE INSERT OR UPDATE OR DELETE",
        31,
        "knowledge_grant_account_guard",
        False,
    ),
    (_ADMISSIONS, "check_kg_expiry", "AFTER INSERT", 5, "knowledge_grant_expiry", True),
]


def _require(value):
    if not value:
        raise ValueError("knowledge_grant_schema")


def _identity(connection, runtime, *, binding=None):
    _require(
        type(connection) is Connection
        and connection.info.transaction_status == TransactionStatus.INTRANS
    )
    _require(type(runtime) is str and re.fullmatch("[a-z][a-z0-9_]{0,62}", runtime))
    current, login, owner = connection.execute(
        "SELECT current_user,session_user,pg_get_userbyid(datdba) FROM pg_database "
        "WHERE datname=current_database() AND datname='application_db'"
    ).fetchone() or (None, None, None)
    _require(owner is not None and owner != runtime)
    roles = {owner: False, runtime: True}
    if binding is None:
        _require(current == owner and login not in roles)
        roles[login] = True
    else:
        _require(current == login == runtime and binding["owner_role"] == owner)
    _require(
        connection.execute(
            "SELECT rolname,rolcanlogin,rolsuper,rolbypassrls,rolcreatedb,rolcreaterole,rolinherit,rolreplication "
            "FROM pg_roles WHERE rolname=ANY(%s) ORDER BY rolname",
            (list(roles),),
        ).fetchall()
        == sorted(
            (name, can_login, False, False, False, False, False, False)
            for name, can_login in roles.items()
        )
    )
    _require(
        connection.execute(
            "SELECT pg_get_userbyid(nspowner),has_schema_privilege(%s,oid,'USAGE'),"
            "has_schema_privilege(%s,oid,'CREATE'), NOT EXISTS(SELECT FROM pg_auth_members "
            "WHERE member=to_regrole(%s)) FROM pg_namespace WHERE nspname='aep' "
            "AND EXISTS(SELECT FROM pg_class c CROSS JOIN LATERAL aclexplode(c.relacl) acl "
            "WHERE c.oid=to_regclass('aep.human_identity_leases') AND acl.grantee=to_regrole(%s) "
            "AND acl.privilege_type='INSERT' AND NOT acl.is_grantable AND acl.grantor=c.relowner)",
            (runtime, runtime, runtime, runtime),
        ).fetchone()
        == (owner, True, False, True)
    )
    return owner


def _indexes():
    indexes = {}
    for table, items in _CONSTRAINTS.items():
        for name, clause in items.items():
            if clause.startswith(("PRIMARY", "UNIQUE")):
                keys = clause[clause.index("(") :]
                indexes[name] = (
                    table,
                    f"CREATE UNIQUE INDEX {name} ON aep.{table} USING btree {keys}",
                    clause.startswith("PRIMARY"),
                )
    indexes["kg_apply_operation"] = (_ADMISSIONS, _SCOPE_INDEX, False)
    return indexes


def _predecessors(db, owner):
    _require(
        db.execute(
            """SELECT count(*) FROM pg_class WHERE relnamespace='aep'::regnamespace AND relkind='r'
           AND relrowsecurity AND relforcerowsecurity AND pg_get_userbyid(relowner)=%s
           AND relname=ANY(%s)""",
            (owner, list(_PREDECESSORS)),
        ).fetchone()
        == (len(_PREDECESSORS),)
    )


def _catalog(db, owner, runtime):
    """Read actual definitions and privileges. Names and migration stamps alone never suffice."""
    _predecessors(db, owner)
    tables = list(_COLUMNS)
    _require(
        db.execute(
            """SELECT c.relname, c.relkind, c.relpersistence, pg_get_userbyid(c.relowner),
            c.relrowsecurity,c.relforcerowsecurity,c.relispartition,c.reloptions,
            EXISTS(SELECT FROM pg_rewrite WHERE ev_class=c.oid) OR EXISTS(
             SELECT privilege_type FROM aclexplode(acldefault('r',c.relowner)) WHERE grantee=c.relowner
             EXCEPT SELECT privilege_type FROM aclexplode(coalesce(c.relacl,acldefault('r',c.relowner)))
               WHERE grantee=c.relowner AND grantor=c.relowner),
            EXISTS(SELECT FROM pg_inherits WHERE inhrelid=c.oid OR inhparent=c.oid)
           FROM pg_class c WHERE c.relnamespace='aep'::regnamespace
           AND c.relname=ANY(%s) ORDER BY 1""",
            (tables,),
        ).fetchall()
        == sorted(
            (table, "r", "p", owner, True, True, False, None, False, False) for table in tables
        )
    )
    _require(
        db.execute(
            """SELECT c.relname,a.attnum,a.attname,format_type(a.atttypid,a.atttypmod),a.attnotnull,
            a.attidentity,a.attgenerated,a.atthasdef,a.attisdropped,a.attacl,
            a.attcollation=CASE WHEN a.atttypid='text'::regtype THEN 'default'::regcollation ELSE 0 END
           FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid
           WHERE c.relnamespace='aep'::regnamespace AND c.relname=ANY(%s)
           AND a.attnum>0 ORDER BY 1,2""",
            (tables,),
        ).fetchall()
        == sorted(
            (table, n, key, kind, key not in _NULLABLE, "", "", False, False, None, True)
            for table, columns in _COLUMNS.items()
            for n, (key, kind) in enumerate(columns.items(), 1)
        )
    )
    expected = [
        (table, key, clause, True, True, False, False)
        for table, items in _CONSTRAINTS.items()
        for key, clause in items.items()
    ]
    expected.append(
        (
            _ADMISSIONS,
            "check_kg_expiry",
            "TRIGGER DEFERRABLE INITIALLY DEFERRED",
            True,
            True,
            True,
            True,
        )
    )
    _require(
        db.execute(
            """SELECT c.relname,k.conname,pg_get_constraintdef(k.oid,false),
            k.convalidated,k.conenforced,k.condeferrable,k.condeferred
           FROM pg_constraint k JOIN pg_class c ON c.oid=k.conrelid
           WHERE c.relnamespace='aep'::regnamespace AND c.relname=ANY(%s)
           AND k.contype<>'n' ORDER BY 1,2""",
            (tables,),
        ).fetchall()
        == sorted(expected)
    )
    _require(
        db.execute(
            """SELECT x.relname,c.relname,pg_get_indexdef(i.indexrelid),i.indisprimary,
              i.indisunique,i.indisvalid,i.indisready,i.indislive,i.indimmediate,
              pg_get_userbyid(x.relowner),x.reloptions
           FROM pg_index i JOIN pg_class c ON c.oid=i.indrelid JOIN pg_class x ON x.oid=i.indexrelid
           WHERE c.relnamespace='aep'::regnamespace AND c.relname=ANY(%s) ORDER BY 1""",
            (tables,),
        ).fetchall()
        == sorted(
            (key, table, definition, primary, True, True, True, True, True, owner, None)
            for key, (table, definition, primary) in _indexes().items()
        )
    )
    _require(
        db.execute(
            """SELECT c.relname,p.polname,p.polcmd,p.polpermissive,p.polroles,
            pg_get_expr(p.polqual,p.polrelid),pg_get_expr(p.polwithcheck,p.polrelid)
           FROM pg_policy p JOIN pg_class c ON c.oid=p.polrelid
           WHERE c.relnamespace='aep'::regnamespace AND c.relname=ANY(%s) ORDER BY 1""",
            (tables,),
        ).fetchall()
        == sorted((table, "tenant_scope", "*", True, [0], _POLICY, _POLICY) for table in tables)
    )
    _require(
        db.execute(
            """SELECT c.relname,pg_get_userbyid(x.grantee),x.privilege_type,x.is_grantable,
            x.grantor=c.relowner FROM pg_class c CROSS JOIN LATERAL
            aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) x
           WHERE c.relnamespace='aep'::regnamespace AND c.relname=ANY(%s)
             AND x.grantee<>c.relowner ORDER BY 1,2,3""",
            (tables,),
        ).fetchall()
        == [(_ADMISSIONS, runtime, action, False, True) for action in ("INSERT", "SELECT")]
    )
    functions = _functions(runtime)
    names = [sig.split("(")[0] for sig in functions]
    _require(
        db.execute(
            """SELECT p.proname||'('||oidvectortypes(p.proargtypes)||')',p.prorettype::regtype::text,
             p.prosecdef,p.prosrc,p.proconfig,p.provolatile,p.proisstrict,p.proleakproof,p.proparallel,
             p.proretset,p.pronargdefaults,p.prokind,l.lanname,pg_get_userbyid(p.proowner),
             EXISTS(SELECT FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) acl
                WHERE acl.grantee=p.proowner AND acl.grantor=p.proowner AND acl.privilege_type='EXECUTE')
           FROM pg_proc p JOIN pg_language l ON l.oid=p.prolang
           WHERE p.pronamespace='aep'::regnamespace AND p.proname=ANY(%s)
           ORDER BY 1""",
            (names,),
        ).fetchall()
        == sorted(
            (
                sig,
                result,
                definer,
                body,
                ["search_path=pg_catalog", "bytea_output=hex"],
                "v",
                False,
                False,
                "u",
                False,
                0,
                "f",
                "plpgsql",
                owner,
                True,
            )
            for sig, (result, definer, _, body) in functions.items()
        )
    )
    _require(
        db.execute(
            """SELECT p.proname||'('||oidvectortypes(p.proargtypes)||')',
             pg_get_userbyid(x.grantee),x.privilege_type,x.is_grantable,x.grantor=p.proowner
           FROM pg_proc p CROSS JOIN LATERAL aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) x
           WHERE p.pronamespace='aep'::regnamespace AND p.proname=ANY(%s)
            AND x.grantee<>p.proowner ORDER BY 1""",
            (names,),
        ).fetchall()
        == [("knowledge_grant_totals()", runtime, "EXECUTE", False, True)]
    )
    _require(
        db.execute(
            """SELECT c.relname,t.tgname,t.tgtype,n.nspname,p.proname,t.tgdeferrable,t.tginitdeferred,
              t.tgenabled,t.tgnargs,t.tgqual IS NULL,t.tgattr::text,t.tgoldtable,t.tgnewtable
           FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_proc p ON p.oid=t.tgfoid
           JOIN pg_namespace n ON n.oid=p.pronamespace
           WHERE NOT t.tgisinternal AND ((c.relnamespace='aep'::regnamespace AND c.relname=ANY(%s))
             OR (n.nspname='aep' AND p.proname=ANY(%s))) ORDER BY 1,2""",
            (tables, names),
        ).fetchall()
        == sorted(
            (table, name, kind, "aep", function, deferred, deferred, "O", 0, True, "", None, None)
            for table, name, _, kind, function, deferred in _TRIGGERS
        )
    )
    _require(
        db.execute(
            """SELECT 1 FROM pg_trigger t JOIN pg_constraint k ON t.tgconstraint=k.oid
           WHERE k.conrelid=ANY(%s::regclass[]) AND t.tgisinternal AND t.tgenabled<>'O' LIMIT 1""",
            (["aep." + table for table in tables],),
        ).fetchone()
        is None
    )


def _runtime_catalog(db, binding):
    runtime = binding["runtime_role"]
    owner = _identity(db, runtime, binding=binding)
    _catalog(db, owner, runtime)
    _require(db.execute("SELECT aep.knowledge_grant_totals()").fetchone() == (True,))


def verify_knowledge_grant_admission_schema(connection, runtime_role) -> None:
    """Require a complete owner catalog and verify originals in the visible tenant scope."""
    owner = _identity(connection, runtime_role)
    _catalog(connection, owner, runtime_role)
    if (
        connection.execute("SELECT nullif(current_setting('aep.tenant_id',true),'')").fetchone()[0]
        is not None
    ):
        _require(connection.execute("SELECT aep.knowledge_grant_totals()").fetchone() == (True,))
        _visible_originals(connection)


def _projection(raw, checksum, columns, value):
    _require(
        digest(raw) == checksum and all(k in value and value[k] == v for k, v in columns.items())
    )


def _journal_originals(db, tenant, event):
    rows = db.execute(
        """SELECT 'project',a.application_project_id,a.record,a.metadata,o.record,d.record
           FROM aep.access_audit a LEFT JOIN aep.access_outbox o USING(tenant_id,application_project_id,event_id)
           LEFT JOIN aep.access_denials d USING(tenant_id,application_project_id,event_id)
           WHERE a.tenant_id=%s AND a.event_id=%s
           UNION ALL
           SELECT CASE WHEN o.event_id IS NOT NULL
            AND (a.group_id,a.user_id) IS NOT DISTINCT FROM (o.group_id,o.user_id)
            AND (d.event_id IS NULL OR (a.group_id,a.user_id) IS NOT DISTINCT FROM (d.group_id,d.user_id))
            AND (a.group_id,a.user_id) IS NOT DISTINCT FROM
              (a.metadata->>'group_id',a.metadata->>'affected_user_id')
            THEN 'tenant' END,
            a.metadata->'assignment_scope'->>'application_project_id',a.record,a.metadata,o.record,d.record
           FROM aep.tenant_access_audit a LEFT JOIN aep.tenant_access_outbox o USING(tenant_id,event_id)
           LEFT JOIN aep.tenant_access_denials d USING(tenant_id,event_id)
           WHERE a.tenant_id=%s AND a.event_id=%s
           UNION ALL
           SELECT 'federation',NULL,a.record,
             jsonb_build_object('previous_tenant_authorization_revision',d.authorization_before,
                                'tenant_authorization_revision',d.authorization_after),
             o.record,jsonb_build_object(
               'tenant_id',d.tenant_id,'event_id',d.event_id,'revision',d.revision,
               'identity_provider_id',d.identity_provider_id,'principal_id',d.principal_id,
               'previous_candidate_revision',d.previous_candidate_revision,
               'previous_digest',d.previous_digest,'disabled_digest',d.disabled_digest,
               'authorization_before',d.authorization_before,'authorization_after',d.authorization_after)
           FROM aep.federation_disablements d
           LEFT JOIN aep.federation_audit a USING(tenant_id,event_id,identity_provider_id,revision)
           LEFT JOIN aep.federation_outbox o USING(tenant_id,event_id,identity_provider_id,revision)
           WHERE d.tenant_id=%s AND d.event_id=%s
           LIMIT 2""",
        (tenant, event, tenant, event, tenant, event),
    ).fetchall()
    # An incomplete original still counts toward a collision. Never filter it
    # out of the union and accidentally accept a different journal's event.
    _require(len(rows) == 1 and rows[0][0] in ("project", "tenant", "federation"))
    return rows[0]


def _disablement_delivery(tenant, event, original):
    """A disablement is the denial witness. Never copy a session or runtime record."""
    from datetime import UTC, datetime

    from .grant_admission_records import _registry

    family, project, audit, metadata, outbox, denial = original
    _require(family == "federation" and project is None)
    _require(
        type(denial) is dict
        and set(denial)
        == {
            "tenant_id",
            "event_id",
            "identity_provider_id",
            "revision",
            "previous_candidate_revision",
            "principal_id",
            "previous_digest",
            "disabled_digest",
            "authorization_before",
            "authorization_after",
        }
    )
    _registry().validate("AccessAuditEvent", audit)
    _require(
        audit["tenant_id"] == tenant == denial["tenant_id"]
        and audit["event_id"] == event == denial["event_id"]
        and audit["actor_id"] == denial["principal_id"]
        and audit["resource_id"] == denial["identity_provider_id"]
        and audit["operation"] == "disable_federation"
        and audit["outcome"] == "succeeded"
        and audit.get("changed_permissions") == []
        and canonical_json(audit) == canonical_json(outbox)
    )
    _require(
        type(audit.get("revision")) is int
        and all(
            type(denial[key]) is int and 0 <= denial[key] <= 2**53 - 1
            for key in (
                "revision",
                "previous_candidate_revision",
                "authorization_before",
                "authorization_after",
            )
        )
    )
    _require(
        all(
            type(denial[key]) is str and re.fullmatch("[a-f0-9]{64}", denial[key])
            for key in ("previous_digest", "disabled_digest")
        )
    )
    _require(audit["revision"] == denial["revision"] == denial["previous_candidate_revision"] + 1)
    expected = dict(
        previous_tenant_authorization_revision=denial["authorization_before"],
        tenant_authorization_revision=denial["authorization_after"],
    )
    _require(canonical_json(metadata) == canonical_json(expected))
    instant = datetime.fromisoformat(audit["occurred_at"])
    _require(instant.tzinfo is not None)
    raw = canonical_json(
        dict(
            schema_version=1,
            family="tenant",
            event_id=event,
            tenant_id=tenant,
            application_project_id=None,
            affected_user_id=None,
            effect="fence_tenant",
            **expected,
            audit_sha256=digest(canonical_json(audit)),
            metadata_sha256=digest(canonical_json(metadata)),
            outbox_sha256=digest(canonical_json(outbox)),
            denial_sha256=digest(canonical_json(denial)),
            suspension_receipt_id=None,
            suspension_receipt_sha256=None,
            recorded_at=instant.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        )
    )
    parse_delivery(raw)
    return raw


def _delivery_original(db, value):
    """Verify retained hashes only. The successor owns effect classification and deferred publication."""
    tenant, event = value["tenant_id"], value["event_id"]
    original = _journal_originals(db, tenant, event)
    family, project, audit, metadata, outbox, denial = original
    if family == "federation":
        expected = _disablement_delivery(tenant, event, original)
        _require(canonical_json(value) == expected)
        return
    _require(
        family == value["family"]
        and project == value["application_project_id"]
        and type(audit) is dict
        and type(metadata) is dict
        and audit.keys().isdisjoint(metadata)
        and audit.get("event_id") == event
        and audit.get("tenant_id") == tenant
        and audit.get("outcome") == "succeeded"
        and (family != "project" or metadata.get("application_project_id") == project)
        and canonical_json(audit | metadata) == canonical_json(outbox)
        and (denial is None or canonical_json(denial) == canonical_json(outbox))
    )
    for key in ("tenant_authorization_revision", "previous_tenant_authorization_revision"):
        _require(type(metadata.get(key)) is int and metadata[key] == value[key])
    for key, row in (
        ("audit", audit),
        ("metadata", metadata),
        ("outbox", outbox),
        ("denial", denial),
    ):
        _require(
            value[key + "_sha256"] == (digest(canonical_json(row)) if row is not None else None)
        )
    if value["affected_user_id"] is not None:
        affected = metadata.get("affected_user_ids", [metadata.get("affected_user_id")])
        _require(type(affected) is list and value["affected_user_id"] in affected)
    # The audited producer determines when evidence is mandatory. An absent
    # projection cannot turn a suspension into a benign, denial-free delivery.
    lifecycle = family == "project" and audit.get("operation") == "change_project_lifecycle"
    if lifecycle:
        _require(denial is not None)
    suspension = lifecycle and value["effect"] == "retain"
    _require((value["suspension_receipt_id"] is not None) == suspension)
    _require((value["suspension_receipt_sha256"] is not None) == suspension)
    if suspension:
        _require(
            audit.get("operation") == "change_project_lifecycle"
            and audit.get("resource_id") == project
            and audit.get("changed_permissions") == []
            and type(audit.get("revision")) is int
            and type(metadata.get("authorization_revision")) is int
            and type(audit.get("actor_id")) is str
        )
        matches = db.execute(
            """SELECT receipt_id,record FROM aep.project_provisioning_receipts
               WHERE tenant_id=%s AND application_project_id=%s AND record->>'requester_id'=%s
                 AND record->>'operation'='suspend' AND record->>'state'='suspended'
                 AND record->'expected_project_revision'=to_jsonb(%s::bigint)
                 AND record->'expected_authorization_revision'=to_jsonb(%s::bigint) LIMIT 2""",
            (
                tenant,
                project,
                audit["actor_id"],
                audit["revision"],
                metadata["authorization_revision"],
            ),
        ).fetchall()
        _require(len(matches) == 1)
        key, receipt = matches[0]
        _require(
            type(receipt) is dict
            and receipt.get("tenant_id") == tenant
            and receipt.get("application_project_id") == project
            and key == receipt.get("receipt_id") == value["suspension_receipt_id"]
            and digest(canonical_json(receipt)) == value["suspension_receipt_sha256"]
        )


def _visible_originals(db):
    # FORCE RLS remains in effect. Never relax tenant isolation to check history.
    for raw, checksum, columns, target, human, session, user, scope in db.execute(
        """SELECT a.wire_bytes,a.wire_sha256,to_jsonb(a)-ARRAY['wire_bytes','wire_sha256','scope_digest'],
            t.wire_bytes,encode(sha256(l.wire_bytes),'hex'),l.source_session_hash,l.user_id,a.scope_digest
           FROM aep.knowledge_grant_admissions a
           LEFT JOIN aep.knowledge_grant_admissions t ON
            (t.tenant_id,t.admission_id,t.wire_sha256)=(a.tenant_id,a.target_apply_admission_id,a.target_apply_admission_sha256)
           LEFT JOIN aep.human_identity_leases l ON (l.tenant_id,l.lease_id)=(a.tenant_id,a.human_lease_id)
             AND l.wire_sha256=encode(sha256(l.wire_bytes),'hex')"""
    ):
        value = parse_admission(raw, target_apply_bytes=target)
        _projection(raw, checksum, columns, value)
        _require(
            human == value["human_lease_sha256"]
            and session == value["source_session_sha256"]
            and user == value["actor_user_id"]
            and scope == digest(canonical_json([value[k] for k in SCOPE_FIELDS]))
        )
    for raw, checksum, columns in db.execute(
        """SELECT d.wire_bytes,d.wire_sha256,to_jsonb(d)-ARRAY['wire_bytes','wire_sha256']
           FROM aep.knowledge_grant_authorization_delivery d"""
    ):
        delivery = parse_delivery(raw)
        _projection(raw, checksum, columns, delivery)
        _delivery_original(db, delivery)
    for raw, checksum, columns, parent, target, event in db.execute(
        """SELECT d.wire_bytes,d.wire_sha256,to_jsonb(d)-ARRAY['wire_bytes','wire_sha256','tenant_id'],
              a.wire_bytes,t.wire_bytes,e.wire_bytes
           FROM aep.knowledge_grant_decisions d LEFT JOIN aep.knowledge_grant_admissions a ON
              (a.tenant_id,a.admission_id,a.wire_sha256)=(d.tenant_id,d.admission_id,d.admission_sha256)
           LEFT JOIN aep.knowledge_grant_admissions t ON
              (t.tenant_id,t.admission_id)=(a.tenant_id,a.target_apply_admission_id)
           LEFT JOIN aep.knowledge_grant_authorization_delivery e ON e.tenant_id=d.tenant_id
             AND e.wire_sha256=convert_from(d.wire_bytes,'UTF8')::jsonb->'required_tail_cursor'->>'event_sha256'"""
    ):
        value = parse_decision(raw, parent, target_apply_bytes=target, cursor_delivery_bytes=event)
        _projection(raw, checksum, columns, value)
    for raw, checksum, columns, parent, start, entries, count in db.execute(
        """SELECT p.wire_bytes,p.wire_sha256,to_jsonb(p)-ARRAY['wire_bytes','wire_sha256','tenant_id'],
              a.wire_bytes,e.wire_bytes, ARRAY(
               SELECT d.wire_bytes FROM jsonb_array_elements(convert_from(p.wire_bytes,'UTF8')::jsonb->'entries')
                 WITH ORDINALITY AS items(item,ord)
               LEFT JOIN aep.knowledge_grant_authorization_delivery d
                 ON d.tenant_id=p.tenant_id AND d.event_id=item->>'event_id' ORDER BY ord),
              count(*) OVER(PARTITION BY p.admission_id)
           FROM aep.knowledge_grant_tail_pages p LEFT JOIN aep.knowledge_grant_admissions a ON
              (a.tenant_id,a.admission_id,a.wire_sha256)=(p.tenant_id,p.admission_id,p.admission_sha256)
           LEFT JOIN aep.knowledge_grant_authorization_delivery e ON e.tenant_id=p.tenant_id
              AND e.wire_sha256=convert_from(p.wire_bytes,'UTF8')::jsonb->'start_cursor'->>'event_sha256'"""
    ):
        _require(count <= 20)
        value = parse_tail_page(
            raw, parent, start_delivery_bytes=start, delivery_bytes=tuple(entries)
        )
        _projection(raw, checksum, columns, value)


def migrate_knowledge_grant_admission(connection, runtime_role) -> None:
    """Participate only in a checked owner transaction. Never upgrade or repair partial state."""
    owner = _identity(connection, runtime_role)
    functions = _functions(runtime_role)
    occupied = connection.execute(
        """SELECT EXISTS(SELECT FROM pg_class WHERE relnamespace='aep'::regnamespace AND relname=ANY(%s))
             OR EXISTS(SELECT FROM pg_proc WHERE pronamespace='aep'::regnamespace AND proname=ANY(%s))""",
        ([*_COLUMNS, *_indexes()], [sig.split("(")[0] for sig in functions]),
    ).fetchone()
    if occupied != (False,):
        verify_knowledge_grant_admission_schema(connection, runtime_role)
        return
    _predecessors(connection, owner)
    for table, columns in _COLUMNS.items():
        clauses = [
            sql.SQL("{} {}{}").format(
                sql.Identifier(key), sql.SQL(kind), sql.SQL("" if key in _NULLABLE else " NOT NULL")
            )
            for key, kind in columns.items()
        ]
        clauses.extend(
            sql.SQL("CONSTRAINT {} {}").format(sql.Identifier(key), sql.SQL(definition))
            for key, definition in _CONSTRAINTS[table].items()
        )
        relation = sql.Identifier("aep", table)
        connection.execute(
            sql.SQL("CREATE TABLE {} ({})").format(relation, sql.SQL(", ").join(clauses))
        )
        for action in ("ENABLE", "FORCE"):
            connection.execute(
                sql.SQL("ALTER TABLE {} {} ROW LEVEL SECURITY").format(relation, sql.SQL(action))
            )
        connection.execute(
            sql.SQL("CREATE POLICY tenant_scope ON {} USING {} WITH CHECK {}").format(
                relation, sql.SQL(_POLICY), sql.SQL(_POLICY)
            )
        )
        connection.execute(sql.SQL("REVOKE ALL ON {} FROM PUBLIC").format(relation))
    connection.execute(_SCOPE_INDEX)
    role = sql.Identifier(runtime_role)
    connection.execute(
        sql.SQL("GRANT SELECT,INSERT ON aep.knowledge_grant_admissions TO {}").format(role)
    )
    for signature, (result, definer, execute, body) in functions.items():
        function = sql.SQL("aep." + signature)
        connection.execute(
            sql.SQL(
                "CREATE FUNCTION {} RETURNS {} LANGUAGE plpgsql SECURITY {} SET search_path=pg_catalog "
                "SET bytea_output=hex AS {}"
            ).format(
                function,
                sql.SQL(result),
                sql.SQL("DEFINER" if definer else "INVOKER"),
                sql.Literal(body),
            )
        )
        connection.execute(sql.SQL("REVOKE ALL ON FUNCTION {} FROM PUBLIC").format(function))
        if execute:
            connection.execute(sql.SQL("GRANT EXECUTE ON FUNCTION {} TO {}").format(function, role))
    for table, name, event, _, function, deferred in _TRIGGERS:
        connection.execute(
            sql.SQL("CREATE {}TRIGGER {} {} ON {} {}FOR EACH ROW EXECUTE FUNCTION {}()").format(
                sql.SQL("CONSTRAINT " if deferred else ""),
                sql.Identifier(name),
                sql.SQL(event),
                sql.Identifier("aep", table),
                sql.SQL("DEFERRABLE INITIALLY DEFERRED " if deferred else ""),
                sql.Identifier("aep", function),
            )
        )
    verify_knowledge_grant_admission_schema(connection, runtime_role)


_PREDECESSORS = (
    "tenants",
    "access_projects",
    "human_identity_leases",
    "human_lease_audit",
    "human_lease_outbox",
    "sessions",
    "session_activity",
    "principals",
    "identity_providers",
    "role_assignments",
    "group_memberships",
    "groups",
    "custom_access_roles",
    "access_audit",
    "access_outbox",
    "access_denials",
    "tenant_access_audit",
    "tenant_access_outbox",
    "tenant_access_denials",
    "access_membership_revisions",
    "tenant_access_membership_revisions",
    "federation_disablements",
    "federation_audit",
    "federation_outbox",
    "project_provisioning_receipts",
)
