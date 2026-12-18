"""M62: immutable login originals, bounded publication and original denial floors."""

import re

from psycopg import sql
from psycopg.pq import TransactionStatus

MAX_REVISION = 9007199254740991
TABLES = (
    "human_lease_budgets",
    "human_lease_revocation_floors",
    "human_identity_leases",
    "human_lease_audit",
    "human_lease_outbox",
)
SECURITY_DEFINERS = (
    "human_lease_insert_guard",
    "human_lease_publish_event",
    "advance_human_lease_floor",
)
_SCOPE = "tenant_id=nullif(current_setting('aep.tenant_id',true),'')"
_TIME_FORMAT = 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'
_EVENT_KEYS = "ARRAY['event_id','tenant_id','actor_id','operation','outcome','resource_id','revision','occurred_at','changed_permissions']"
_META_KEYS = "ARRAY['scope','group_id','affected_user_id','authority_scope','previous_tenant_authorization_revision','tenant_authorization_revision','previous_principal_authorization_revision','principal_authorization_revision']"


def _text(name):
    return f"char_length({name}) BETWEEN 1 AND 512"


def _instant(name):
    return f"isfinite({name}) AND {name}>='0001-01-01 00:00:00+00'::timestamptz AND {name}<'10000-01-01 00:00:00+00'::timestamptz"


_ORIGINAL = (
    ("tenant_id", "text", _text("tenant_id")),
    ("lease_id", "text", "lease_id ~ '^[0-9a-f]{32}$'"),
    ("user_id", "text", _text("user_id")),
    ("source_session_hash", "text", "source_session_hash ~ '^[0-9a-f]{64}$'"),
    ("source_transaction_hash", "text", "source_transaction_hash ~ '^[0-9a-f]{64}$'"),
    ("source_purpose", "text", "source_purpose IN ('login','sensitive_reauthentication')"),
    ("principal_binding_sha256", "text", "principal_binding_sha256 ~ '^[0-9a-f]{64}$'"),
    ("identity_provider_id", "text", _text("identity_provider_id")),
    ("provider_revision", "bigint", f"provider_revision BETWEEN 0 AND {MAX_REVISION}"),
    ("authorization_revision", "bigint", f"authorization_revision BETWEEN 0 AND {MAX_REVISION}"),
    ("recovery_generation", "text", _text("recovery_generation")),
    ("validated_at", "timestamp with time zone", _instant("validated_at")),
    ("expires_at", "timestamp with time zone", _instant("expires_at")),
    (
        "original_id_token_expires_at",
        "timestamp with time zone",
        _instant("original_id_token_expires_at"),
    ),
    ("wire_bytes", "bytea", "octet_length(wire_bytes) BETWEEN 1 AND 32768"),
    ("wire_sha256", "text", "wire_sha256 ~ '^[0-9a-f]{64}$'"),
)
TABLE_COLUMNS = {
    "human_lease_budgets": (
        ("tenant_id", "text", True),
        ("original_count", "bigint", True),
        ("charged_bytes", "bigint", True),
    ),
    "human_lease_revocation_floors": (
        ("tenant_id", "text", True),
        ("user_id", "text", True),
        ("minimum_authorization_revision", "bigint", True),
        ("source_event_id", "text", False),
        ("tenant_authorization_revision", "bigint", True),
    ),
    "human_identity_leases": tuple((n, t, True) for n, t, _ in _ORIGINAL),
    "human_lease_audit": (
        ("tenant_id", "text", True),
        ("lease_id", "text", True),
        ("record", "jsonb", True),
    ),
    "human_lease_outbox": (
        ("tenant_id", "text", True),
        ("lease_id", "text", True),
        ("record", "jsonb", True),
    ),
}


def original_json(prefix=""):
    def field(name):
        return prefix + name

    fields = [
        "tenant_id",
        "user_id",
        "lease_id",
        "identity_provider_id",
        "provider_revision",
        "authorization_revision",
        "recovery_generation",
    ]
    args = [f"'{name}',{field(name)}" for name in fields]
    args += [
        f"'{name}',to_char({field(name)} AT TIME ZONE 'UTC','{_TIME_FORMAT}')"
        for name in ("validated_at", "expires_at")
    ]
    return "jsonb_build_object(" + ",".join(args) + ")"


def event_expression(prefix="NEW."):
    return (
        f"jsonb_build_object('schema_version',1,'tenant_id',{prefix}tenant_id,'event_id',{prefix}lease_id,"
        f"'operation','human_identity_lease_issued','lease_id',{prefix}lease_id,'user_id',{prefix}user_id,"
        f"'lease_sha256',{prefix}wire_sha256,'occurred_at',to_char({prefix}validated_at AT TIME ZONE 'UTC','{_TIME_FORMAT}'),"
        f"'source_transaction_hash',{prefix}source_transaction_hash,'recovery_generation',{prefix}recovery_generation)"
    )


TABLE_CONSTRAINTS = {
    "human_lease_budgets": (
        ("human_lease_budgets_pkey", "PRIMARY KEY (tenant_id)"),
        ("human_lease_budget_tenant", "FOREIGN KEY (tenant_id) REFERENCES aep.tenants(tenant_id)"),
        (
            "human_lease_budget_shape",
            "CHECK ((char_length(tenant_id) BETWEEN 1 AND 512 AND original_count BETWEEN 0 AND 4096 AND charged_bytes BETWEEN 0 AND 67108864 AND ((original_count=0 AND charged_bytes=0) OR (original_count>0 AND charged_bytes>0))) IS TRUE)",
        ),
    ),
    "human_lease_revocation_floors": (
        ("human_lease_revocation_floors_pkey", "PRIMARY KEY (tenant_id,user_id)"),
        (
            "human_lease_floor_person",
            "FOREIGN KEY (tenant_id,user_id) REFERENCES aep.principals(tenant_id,principal_id)",
        ),
        (
            "human_lease_floor_denial",
            "FOREIGN KEY (tenant_id,source_event_id) REFERENCES aep.tenant_access_denials(tenant_id,event_id)",
        ),
        (
            "human_lease_floor_shape",
            f"CHECK ((char_length(tenant_id) BETWEEN 1 AND 512 AND char_length(user_id) BETWEEN 1 AND 512 AND minimum_authorization_revision BETWEEN 0 AND {MAX_REVISION} AND tenant_authorization_revision BETWEEN 0 AND {MAX_REVISION} AND ((minimum_authorization_revision=0 AND source_event_id IS NULL AND tenant_authorization_revision=0) OR (minimum_authorization_revision>0 AND char_length(source_event_id) BETWEEN 1 AND 512 AND tenant_authorization_revision>0))) IS TRUE)",
        ),
    ),
    "human_identity_leases": (
        ("human_identity_leases_pkey", "PRIMARY KEY (tenant_id,lease_id)"),
        ("human_lease_source_session_key", "UNIQUE (tenant_id,source_session_hash)"),
        ("human_lease_source_transaction_key", "UNIQUE (tenant_id,source_transaction_hash)"),
        ("human_lease_tenant_parent", "FOREIGN KEY (tenant_id) REFERENCES aep.tenants(tenant_id)"),
        (
            "human_lease_person_parent",
            "FOREIGN KEY (tenant_id,user_id) REFERENCES aep.principals(tenant_id,principal_id)",
        ),
        (
            "human_lease_provider_parent",
            "FOREIGN KEY (tenant_id,identity_provider_id) REFERENCES aep.identity_providers(tenant_id,identity_provider_id)",
        ),
        (
            "human_lease_session_parent",
            "FOREIGN KEY (tenant_id,source_session_hash) REFERENCES aep.sessions(tenant_id,session_hash)",
        ),
        (
            "human_lease_floor_parent",
            "FOREIGN KEY (tenant_id,user_id) REFERENCES aep.human_lease_revocation_floors(tenant_id,user_id)",
        ),
        (
            "human_lease_budget_parent",
            "FOREIGN KEY (tenant_id) REFERENCES aep.human_lease_budgets(tenant_id)",
        ),
    )
    + tuple(("human_lease_" + n + "_check", f"CHECK (({c}) IS TRUE)") for n, _, c in _ORIGINAL)
    + (
        (
            "human_lease_time_shape",
            "CHECK ((validated_at<expires_at AND expires_at<=original_id_token_expires_at AND expires_at-validated_at<=interval '3600 seconds' AND date_trunc('second',original_id_token_expires_at)=original_id_token_expires_at) IS TRUE)",
        ),
        (
            "human_lease_wire_digest",
            "CHECK ((wire_sha256=encode(sha256(wire_bytes),'hex')) IS TRUE)",
        ),
        (
            "human_lease_wire_shape",
            f"CHECK ((convert_from(wire_bytes,'UTF8')::jsonb={original_json()}) IS TRUE)",
        ),
    ),
}
for _table, _parent in (
    ("human_lease_audit", "human_identity_leases"),
    ("human_lease_outbox", "human_lease_audit"),
):
    TABLE_CONSTRAINTS[_table] = (
        (_table + "_pkey", "PRIMARY KEY (tenant_id,lease_id)"),
        (
            _table + "_parent",
            f"FOREIGN KEY (tenant_id,lease_id) REFERENCES aep.{_parent}(tenant_id,lease_id)",
        ),
        (
            _table + "_shape",
            "CHECK ((char_length(tenant_id) BETWEEN 1 AND 512 AND lease_id ~ '^[0-9a-f]{32}$' AND jsonb_typeof(record)='object') IS TRUE)",
        ),
    )
INDEX_DEFINITIONS = {
    "human_lease_user_originals": "CREATE INDEX human_lease_user_originals ON aep.human_identity_leases (tenant_id,user_id,lease_id)",
    "human_lease_revoke_source": "CREATE INDEX human_lease_revoke_source ON aep.tenant_access_denials (tenant_id,user_id,((record->>'principal_authorization_revision')::bigint) DESC,event_id) WHERE group_id IS NULL AND user_id IS NOT NULL AND record->>'operation'='revoke_access_user_sessions'",
}
TRIGGERS = (
    (
        "human_identity_leases",
        "human_lease_original_insert_guard",
        "BEFORE INSERT",
        "human_lease_insert_guard",
        7,
    ),
    (
        "human_identity_leases",
        "human_lease_original_publish_event",
        "AFTER INSERT",
        "human_lease_publish_event",
        5,
    ),
    (
        "human_identity_leases",
        "human_lease_original_immutable",
        "BEFORE UPDATE OR DELETE",
        "human_lease_immutable",
        27,
    ),
    (
        "human_lease_audit",
        "human_lease_audit_insert_guard",
        "BEFORE INSERT",
        "human_lease_event_guard",
        7,
    ),
    (
        "human_lease_outbox",
        "human_lease_outbox_insert_guard",
        "BEFORE INSERT",
        "human_lease_event_guard",
        7,
    ),
    (
        "human_lease_audit",
        "human_lease_audit_immutable",
        "BEFORE UPDATE OR DELETE",
        "human_lease_immutable",
        27,
    ),
    (
        "human_lease_outbox",
        "human_lease_outbox_immutable",
        "BEFORE UPDATE OR DELETE",
        "human_lease_immutable",
        27,
    ),
    (
        "human_lease_revocation_floors",
        "human_lease_floor_guard",
        "BEFORE INSERT OR UPDATE OR DELETE",
        "human_lease_floor_guard",
        31,
    ),
    (
        "human_lease_budgets",
        "human_lease_budget_guard",
        "BEFORE INSERT OR UPDATE OR DELETE",
        "human_lease_budget_guard",
        31,
    ),
)


def _number(expression):
    return f"CASE WHEN jsonb_typeof({expression})='number' AND ({expression})::text ~ '^[0-9]{{1,16}}$' THEN ({expression})::text::bigint END"


def denial_select():
    """Closed original M37 join, including null-sensitive shape and arithmetic."""
    p = _number("d.record->'principal_authorization_revision'")
    t = _number("d.record->'tenant_authorization_revision'")
    before_p = _number("d.record->'previous_principal_authorization_revision'")
    before_t = _number("d.record->'previous_tenant_authorization_revision'")
    return f"""SELECT d.event_id,{p} AS principal_revision,{t} AS tenant_revision,
      (d.group_id IS NULL AND d.user_id IS NOT NULL AND a.group_id IS NULL AND o.group_id IS NULL
       AND a.user_id=d.user_id AND o.user_id=d.user_id AND d.record=o.record AND d.record=a.record||a.metadata
       AND a.record ?& {_EVENT_KEYS} AND a.record-{_EVENT_KEYS}='{{}}'::jsonb
       AND a.metadata ?& {_META_KEYS} AND a.metadata-{_META_KEYS}='{{}}'::jsonb
       AND d.record->'tenant_id'=to_jsonb(d.tenant_id) AND d.record->'event_id'=to_jsonb(d.event_id)
       AND d.record->>'operation'='revoke_access_user_sessions' AND d.record->>'authority_scope'='tenant_user_sessions'
       AND d.record->'resource_id'=to_jsonb(d.user_id) AND d.record->'affected_user_id'=to_jsonb(d.user_id)
       AND d.record->>'outcome'='succeeded' AND d.record->'changed_permissions'='[]'::jsonb
       AND d.record->'scope'='{{"kind":"tenant"}}'::jsonb AND d.record->'group_id'='null'::jsonb
       AND jsonb_typeof(d.record->'actor_id')='string' AND char_length(d.record->>'actor_id') BETWEEN 1 AND 512
       AND jsonb_typeof(d.record->'occurred_at')='string' AND char_length(d.record->>'occurred_at')>0
       AND d.record->'revision'=d.record->'principal_authorization_revision'
       AND {p} BETWEEN 1 AND {MAX_REVISION} AND {t} BETWEEN 1 AND {MAX_REVISION}
       AND {before_p} BETWEEN 0 AND {MAX_REVISION - 1} AND {before_t} BETWEEN 0 AND {MAX_REVISION - 1}
       AND ({before_p})+1=({p}) AND ({before_t})+1=({t})) IS TRUE AS valid
      FROM aep.tenant_access_denials d
      LEFT JOIN aep.tenant_access_outbox o ON (o.tenant_id,o.event_id)=(d.tenant_id,d.event_id)
      LEFT JOIN aep.tenant_access_audit a ON (a.tenant_id,a.event_id)=(d.tenant_id,d.event_id)"""


def _fail(constraint):
    return (
        f"RAISE EXCEPTION 'Human lease invariant' USING ERRCODE='23514',CONSTRAINT='{constraint}';"
    )


def _role(runtime):
    if type(runtime) is not str or re.fullmatch(r"[a-z][a-z0-9_]{0,62}", runtime) is None:
        raise ValueError("human_lease_schema")
    return runtime


def function_bodies(runtime):
    runtime = _role(runtime)
    guard = f"IF session_user<>'{runtime}' OR nullif(current_setting('aep.principal_id',true),'') IS NULL THEN {_fail('human_lease_source_guard')} END IF;"
    scoped_new = (
        guard
        + f" IF NEW.tenant_id IS DISTINCT FROM nullif(current_setting('aep.tenant_id',true),'') THEN {_fail('human_lease_source_guard')} END IF;"
    )
    source = denial_select()
    floor_check = f"""
      seen:=0;
      FOR denial IN {source} WHERE d.tenant_id=NEW.tenant_id AND d.user_id=NEW.user_id AND d.group_id IS NULL
        AND d.record->>'operation'='revoke_access_user_sessions' ORDER BY ((d.record->>'principal_authorization_revision')::bigint) DESC,d.event_id LIMIT 2 LOOP
        IF NOT denial.valid OR (seen=1 AND first_revision=denial.principal_revision) THEN {_fail("human_lease_floor_consistency")} END IF;
        IF seen=0 THEN first_revision:=denial.principal_revision; first_event:=denial.event_id; first_tenant:=denial.tenant_revision; END IF;
        seen:=seen+1;
      END LOOP;
      IF NEW.minimum_authorization_revision IS DISTINCT FROM first_revision OR NEW.source_event_id IS DISTINCT FROM first_event
         OR NEW.tenant_authorization_revision IS DISTINCT FROM first_tenant THEN {_fail("human_lease_floor_consistency")} END IF;
    """
    return {
        "human_lease_immutable()": f"BEGIN {_fail('human_lease_immutable_guard')} END",
        "human_lease_budget_guard()": f"""BEGIN
          IF TG_OP='DELETE' THEN {_fail("human_lease_budget_consistency")} END IF;
          IF TG_OP='INSERT' THEN
            IF NEW.original_count IS DISTINCT FROM 0 OR NEW.charged_bytes IS DISTINCT FROM 0 THEN {_fail("human_lease_budget_consistency")} END IF;
          ELSE
            IF NEW.tenant_id IS DISTINCT FROM OLD.tenant_id OR NEW.original_count IS DISTINCT FROM OLD.original_count+1
               OR NEW.charged_bytes<=OLD.charged_bytes OR NEW.charged_bytes>67108864 OR NEW.original_count>4096
            THEN {_fail("human_lease_budget_consistency")} END IF;
          END IF; RETURN NEW; END""",
        "human_lease_floor_guard()": f"""DECLARE denial record; seen integer; first_revision bigint:=0; first_tenant bigint:=0; first_event text:=NULL; current_revision bigint;
          BEGIN IF TG_OP='DELETE' THEN {_fail("human_lease_floor_consistency")} END IF;
          SELECT authorization_revision INTO current_revision FROM aep.principals WHERE tenant_id=NEW.tenant_id AND principal_id=NEW.user_id;
          IF NOT FOUND OR NEW.minimum_authorization_revision>current_revision THEN {_fail("human_lease_floor_consistency")} END IF;
          {floor_check}
          IF TG_OP='UPDATE' AND (NEW.tenant_id IS DISTINCT FROM OLD.tenant_id OR NEW.user_id IS DISTINCT FROM OLD.user_id
             OR NEW.minimum_authorization_revision<OLD.minimum_authorization_revision OR NEW.tenant_authorization_revision<OLD.tenant_authorization_revision
             OR (NEW.minimum_authorization_revision=OLD.minimum_authorization_revision AND (NEW.source_event_id IS DISTINCT FROM OLD.source_event_id OR NEW.tenant_authorization_revision IS DISTINCT FROM OLD.tenant_authorization_revision)))
          THEN {_fail("human_lease_floor_consistency")} END IF;
          RETURN NEW; END""",
        "human_lease_event_guard()": f"""DECLARE expected jsonb; BEGIN
          IF TG_TABLE_NAME='human_lease_audit' THEN
            SELECT {event_expression("l.")} INTO expected FROM aep.human_identity_leases l WHERE l.tenant_id=NEW.tenant_id AND l.lease_id=NEW.lease_id;
          ELSIF TG_TABLE_NAME='human_lease_outbox' THEN
            SELECT record INTO expected FROM aep.human_lease_audit WHERE tenant_id=NEW.tenant_id AND lease_id=NEW.lease_id;
          ELSE {_fail("human_lease_event_consistency")} END IF;
          IF NOT FOUND OR NEW.record IS DISTINCT FROM expected THEN {_fail("human_lease_event_consistency")} END IF;
          RETURN NEW; END""",
        "human_lease_publish_event()": f"""DECLARE event jsonb; BEGIN {scoped_new}
          event:={event_expression()};
          IF octet_length(convert_to(event::text,'UTF8'))>32768 THEN {_fail("human_lease_capacity")} END IF;
          INSERT INTO aep.human_lease_audit(tenant_id,lease_id,record) VALUES(NEW.tenant_id,NEW.lease_id,event);
          INSERT INTO aep.human_lease_outbox(tenant_id,lease_id,record) VALUES(NEW.tenant_id,NEW.lease_id,event);
          RETURN NEW; END""",
        "human_lease_insert_guard()": f"""DECLARE s record; p record; provider record; b record; f record; denial record; seen integer:=0;
          first_revision bigint:=0; first_tenant bigint:=0; first_event text:=NULL; binding_text text; charge bigint; used bigint;
          BEGIN {scoped_new}
          PERFORM 1 FROM aep.tenants WHERE tenant_id=NEW.tenant_id FOR SHARE;
          IF NOT FOUND THEN {_fail("human_lease_source_guard")} END IF;
          SELECT * INTO s FROM aep.sessions WHERE tenant_id=NEW.tenant_id AND session_hash=NEW.source_session_hash FOR SHARE;
          IF NOT FOUND THEN {_fail("human_lease_source_guard")} END IF;
          SELECT * INTO provider FROM aep.identity_providers WHERE tenant_id=NEW.tenant_id AND identity_provider_id=NEW.identity_provider_id FOR SHARE;
          IF NOT FOUND THEN {_fail("human_lease_source_guard")} END IF;
          SELECT * INTO p FROM aep.principals WHERE tenant_id=NEW.tenant_id AND principal_id=NEW.user_id FOR SHARE;
          IF NOT FOUND THEN {_fail("human_lease_source_guard")} END IF;
          IF (s.principal_id,s.identity_provider_id,s.provider_revision,s.validated_at,s.expires_at,s.revoked)
             IS DISTINCT FROM (NEW.user_id,NEW.identity_provider_id,NEW.provider_revision,NEW.validated_at,NEW.expires_at,false)
             OR provider.state IS DISTINCT FROM 'active' OR provider.revision IS DISTINCT FROM NEW.provider_revision
             OR p.issuer IS DISTINCT FROM provider.connection->>'issuer' OR p.identity_provider_id IS DISTINCT FROM NEW.identity_provider_id OR (p.access_state IN ('active','awaiting_assignment')) IS NOT TRUE
             OR p.authorization_revision IS DISTINCT FROM NEW.authorization_revision
             OR s.authentication_metadata->'authorization_revision' IS DISTINCT FROM to_jsonb(NEW.authorization_revision)
             OR s.authentication_metadata->'recovery_generation' IS DISTINCT FROM to_jsonb(NEW.recovery_generation)
             OR (s.authentication_metadata ?& ARRAY['authorization_revision','recovery_generation','sensitive_authentication_proof']) IS NOT TRUE
             OR s.authentication_metadata-ARRAY['authorization_revision','recovery_generation','sensitive_authentication_proof'] IS DISTINCT FROM '{{}}'::jsonb
             OR (octet_length(p.issuer) BETWEEN 1 AND 32768 AND octet_length(p.subject) BETWEEN 1 AND 32768) IS NOT TRUE
          THEN {_fail("human_lease_source_guard")} END IF;
          binding_text:=jsonb_build_array(p.tenant_id,p.identity_provider_id,p.issuer,p.subject)::text;
          IF octet_length(binding_text)>262144 OR NEW.principal_binding_sha256 IS DISTINCT FROM encode(sha256(convert_to(binding_text,'UTF8')),'hex')
          THEN {_fail("human_lease_source_guard")} END IF;
          IF clock_timestamp()>=NEW.expires_at THEN {_fail("human_lease_original_fresh")} END IF;
          SELECT * INTO b FROM aep.human_lease_budgets WHERE tenant_id=NEW.tenant_id FOR UPDATE;
          IF NOT FOUND THEN
            IF (EXISTS(SELECT 1 FROM aep.human_identity_leases WHERE tenant_id=NEW.tenant_id) OR EXISTS(SELECT 1 FROM aep.human_lease_audit WHERE tenant_id=NEW.tenant_id) OR EXISTS(SELECT 1 FROM aep.human_lease_outbox WHERE tenant_id=NEW.tenant_id)) AND NOT EXISTS(SELECT 1 FROM aep.human_lease_budgets WHERE tenant_id=NEW.tenant_id)
            THEN {_fail("human_lease_budget_consistency")} END IF;
            INSERT INTO aep.human_lease_budgets VALUES(NEW.tenant_id,0,0) ON CONFLICT(tenant_id) DO NOTHING;
            SELECT * INTO b FROM aep.human_lease_budgets WHERE tenant_id=NEW.tenant_id FOR UPDATE;
          END IF;
          SELECT * INTO f FROM aep.human_lease_revocation_floors WHERE tenant_id=NEW.tenant_id AND user_id=NEW.user_id FOR UPDATE;
          IF NOT FOUND THEN
            IF EXISTS(SELECT 1 FROM aep.human_identity_leases WHERE tenant_id=NEW.tenant_id AND user_id=NEW.user_id)
            THEN {_fail("human_lease_floor_consistency")} END IF;
            FOR denial IN {source} WHERE d.tenant_id=NEW.tenant_id AND d.user_id=NEW.user_id AND d.group_id IS NULL
              AND d.record->>'operation'='revoke_access_user_sessions' ORDER BY ((d.record->>'principal_authorization_revision')::bigint) DESC,d.event_id LIMIT 2 LOOP
              IF NOT denial.valid OR (seen=1 AND first_revision=denial.principal_revision) THEN {_fail("human_lease_floor_consistency")} END IF;
              IF seen=0 THEN first_revision:=denial.principal_revision; first_event:=denial.event_id; first_tenant:=denial.tenant_revision; END IF;
              seen:=seen+1;
            END LOOP;
            INSERT INTO aep.human_lease_revocation_floors VALUES(NEW.tenant_id,NEW.user_id,first_revision,first_event,first_tenant);
          END IF;
          SELECT count(*) INTO used FROM aep.human_identity_leases WHERE tenant_id=NEW.tenant_id AND user_id=NEW.user_id;
          charge:=octet_length(NEW.wire_bytes)+2*octet_length(convert_to(({event_expression()})::text,'UTF8'));
          IF used>=512 OR b.original_count>=4096 OR b.charged_bytes+charge>67108864 OR octet_length(convert_to(({event_expression()})::text,'UTF8'))>32768
          THEN {_fail("human_lease_capacity")} END IF;
          UPDATE aep.human_lease_budgets SET original_count=original_count+1,charged_bytes=charged_bytes+charge WHERE tenant_id=NEW.tenant_id;
          IF clock_timestamp()>=NEW.expires_at THEN {_fail("human_lease_original_fresh")} END IF;
          RETURN NEW; END""",
        "advance_human_lease_floor(text,text)": f"""DECLARE t bigint; p bigint; f record; denial record; seen integer:=0; event text;
          BEGIN {guard}
          IF $1 IS DISTINCT FROM nullif(current_setting('aep.tenant_id',true),'') OR char_length($1) NOT BETWEEN 1 AND 512 OR char_length($2) NOT BETWEEN 1 AND 512
          THEN {_fail("human_lease_source_guard")} END IF;
          SELECT authorization_revision INTO t FROM aep.tenants WHERE tenant_id=$1 FOR UPDATE;
          IF NOT FOUND THEN {_fail("human_lease_source_guard")} END IF;
          SELECT authorization_revision INTO p FROM aep.principals WHERE tenant_id=$1 AND principal_id=$2 FOR UPDATE;
          IF NOT FOUND THEN {_fail("human_lease_source_guard")} END IF;
          FOR denial IN {source} WHERE d.tenant_id=$1 AND d.user_id=$2 AND d.group_id IS NULL AND d.record->>'operation'='revoke_access_user_sessions'
             AND ((d.record->>'principal_authorization_revision')::bigint)=p AND d.record->'tenant_authorization_revision'=to_jsonb(t) LIMIT 2 LOOP
            IF NOT denial.valid THEN {_fail("human_lease_floor_consistency")} END IF;
            seen:=seen+1; event:=denial.event_id;
          END LOOP;
          IF seen<>1 THEN {_fail("human_lease_floor_consistency")} END IF;
          SELECT * INTO f FROM aep.human_lease_revocation_floors WHERE tenant_id=$1 AND user_id=$2 FOR UPDATE;
          IF NOT FOUND THEN
            IF EXISTS(SELECT 1 FROM aep.human_identity_leases WHERE tenant_id=$1 AND user_id=$2) THEN {_fail("human_lease_floor_consistency")} END IF;
            RETURN;
          END IF;
          IF p<f.minimum_authorization_revision OR t<f.tenant_authorization_revision OR (p=f.minimum_authorization_revision AND (event IS DISTINCT FROM f.source_event_id OR t IS DISTINCT FROM f.tenant_authorization_revision))
          THEN {_fail("human_lease_floor_consistency")} END IF;
          IF p=f.minimum_authorization_revision THEN RETURN; END IF;
          UPDATE aep.human_lease_revocation_floors SET minimum_authorization_revision=p,source_event_id=event,tenant_authorization_revision=t WHERE tenant_id=$1 AND user_id=$2;
          RETURN; END""",
    }


def _require(value):
    if not value:
        raise ValueError("human_lease_schema")


def _predecessors(connection):
    names = (
        "tenants",
        "principals",
        "identity_providers",
        "sessions",
        "tenant_access_audit",
        "tenant_access_outbox",
        "tenant_access_denials",
    )
    found = connection.execute(
        "SELECT relname,pg_get_userbyid(relowner)=current_user,relrowsecurity,relforcerowsecurity FROM pg_class WHERE relnamespace='aep'::regnamespace AND relname=ANY(%s)",
        (list(names),),
    ).fetchall()
    _require({row[0]: row[1:] for row in found} == {name: (True, True, True) for name in names})


def _history_preflight(connection):
    journals = ("tenant_access_audit", "tenant_access_outbox", "tenant_access_denials")
    for table in journals:
        connection.execute(
            sql.SQL("LOCK TABLE aep.{} IN ACCESS EXCLUSIVE MODE").format(sql.Identifier(table))
        )
    _predecessors(connection)
    for table in journals:
        connection.execute(
            sql.SQL("ALTER TABLE aep.{} NO FORCE ROW LEVEL SECURITY").format(sql.Identifier(table))
        )
    # Deliberately no exception handler: a failure aborts the complete caller transaction.
    _require(
        connection.execute(
            "SELECT 1 FROM aep.tenant_access_outbox o LEFT JOIN aep.tenant_access_audit a USING(tenant_id,event_id) WHERE a.event_id IS NULL OR (o.group_id,o.user_id,o.record) IS DISTINCT FROM (a.group_id,a.user_id,a.record||a.metadata) "
            "UNION ALL SELECT 1 FROM aep.tenant_access_denials d LEFT JOIN aep.tenant_access_outbox o USING(tenant_id,event_id) WHERE o.event_id IS NULL OR (d.group_id,d.user_id,d.record) IS DISTINCT FROM (o.group_id,o.user_id,o.record) LIMIT 1"
        ).fetchone()
        is None
    )
    _require(
        connection.execute(
            "SELECT 1 FROM aep.tenant_access_audit a LEFT JOIN aep.tenant_access_outbox o USING(tenant_id,event_id) "
            "LEFT JOIN aep.tenant_access_denials d USING(tenant_id,event_id) "
            "WHERE o.event_id IS NULL OR (a.group_id IS NULL AND a.record->>'operation'='revoke_access_user_sessions' "
            "AND d.event_id IS NULL) LIMIT 1"
        ).fetchone()
        is None
    )
    _require(
        connection.execute(
            "SELECT 1 FROM ("
            + denial_select()
            + " WHERE d.group_id IS NULL AND d.user_id IS NOT NULL) q WHERE NOT valid LIMIT 1"
        ).fetchone()
        is None
    )
    _require(
        connection.execute(
            "SELECT 1 FROM aep.tenant_access_denials WHERE group_id IS NULL AND user_id IS NOT NULL AND record->>'operation'='revoke_access_user_sessions' GROUP BY tenant_id,user_id,record->'principal_authorization_revision' HAVING count(*)>1 LIMIT 1"
        ).fetchone()
        is None
    )
    for table in journals:
        connection.execute(
            sql.SQL("ALTER TABLE aep.{} FORCE ROW LEVEL SECURITY").format(sql.Identifier(table))
        )
    _predecessors(connection)


def verify_schema(connection, runtime, *, check_rows=True):
    """Inspect source-owned closure; row checks cover the caller's visible scope."""
    _role(runtime)
    owner = connection.execute("SELECT current_user").fetchone()[0]
    for table in TABLES:
        relation = "aep." + table
        _require(
            connection.execute(
                "SELECT relkind,relpersistence,relrowsecurity,relforcerowsecurity,relispartition,pg_get_userbyid(relowner) FROM pg_class WHERE oid=to_regclass(%s)",
                (relation,),
            ).fetchone()
            == ("r", "p", True, True, False, owner)
        )
        _require(
            connection.execute(
                "SELECT attname,format_type(atttypid,atttypmod),attnotnull FROM pg_attribute WHERE attrelid=to_regclass(%s) AND attnum>0 AND NOT attisdropped ORDER BY attnum",
                (relation,),
            ).fetchall()
            == list(TABLE_COLUMNS[table])
        )
        _require(
            connection.execute(
                "SELECT conname,convalidated,conenforced,condeferrable,condeferred FROM pg_constraint WHERE conrelid=to_regclass(%s) AND contype<>'n' ORDER BY conname",
                (relation,),
            ).fetchall()
            == sorted((name, True, True, False, False) for name, _ in TABLE_CONSTRAINTS[table])
        )
        policies = connection.execute(
            "SELECT polname,polcmd,polpermissive,polroles,pg_get_expr(polqual,polrelid,false),pg_get_expr(polwithcheck,polrelid,false) FROM pg_policy WHERE polrelid=to_regclass(%s)",
            (relation,),
        ).fetchall()
        predicate = "(tenant_id = NULLIF(current_setting('aep.tenant_id'::text, true), ''::text))"
        _require(policies == [("tenant_scope", "*", True, [0], predicate, predicate)])
        grants = connection.execute(
            "SELECT pg_get_userbyid(x.grantee),x.privilege_type,x.is_grantable FROM pg_class c CROSS JOIN LATERAL aclexplode(c.relacl) x WHERE c.oid=to_regclass(%s) AND x.grantee<>c.relowner ORDER BY 1,2",
            (relation,),
        ).fetchall()
        _require(
            grants
            == (
                [(runtime, "INSERT", False), (runtime, "SELECT", False)]
                if table == "human_identity_leases"
                else [(runtime, "SELECT", False)]
            )
        )
    for signature, body in function_bodies(runtime).items():
        name = signature.split("(")[0]
        _require(
            connection.execute(
                "SELECT p.prosrc,p.prosecdef,p.proconfig,p.provolatile,p.proisstrict,p.proleakproof,l.lanname,pg_get_userbyid(p.proowner),p.prorettype::regtype::text FROM pg_proc p JOIN pg_language l ON l.oid=p.prolang WHERE p.oid=to_regprocedure(%s)",
                ("aep." + signature,),
            ).fetchone()
            == (
                body,
                name in SECURITY_DEFINERS,
                ["search_path=pg_catalog"],
                "v",
                False,
                False,
                "plpgsql",
                owner,
                "void" if name == "advance_human_lease_floor" else "trigger",
            )
        )
        grants = connection.execute(
            "SELECT pg_get_userbyid(x.grantee),x.privilege_type,x.is_grantable FROM pg_proc p CROSS JOIN LATERAL aclexplode(p.proacl) x WHERE p.oid=to_regprocedure(%s) AND x.grantee<>p.proowner",
            ("aep." + signature,),
        ).fetchall()
        _require(
            grants == ([(runtime, "EXECUTE", False)] if name == "advance_human_lease_floor" else [])
        )
    attached = connection.execute(
        "SELECT c.relname,t.tgname,t.tgtype,p.proname,t.tgenabled,t.tgnargs,t.tgqual IS NULL FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_proc p ON p.oid=t.tgfoid WHERE c.relnamespace='aep'::regnamespace AND c.relname=ANY(%s) AND NOT t.tgisinternal ORDER BY 1,2",
        (list(TABLES),),
    ).fetchall()
    _require(
        attached
        == sorted(
            (table, name, kind, function, "O", 0, True)
            for table, name, _, function, kind in TRIGGERS
        )
    )
    if check_rows:
        _require(
            connection.execute(
                "SELECT 1 FROM aep.human_identity_leases l LEFT JOIN aep.human_lease_audit a USING(tenant_id,lease_id) LEFT JOIN aep.human_lease_outbox o USING(tenant_id,lease_id) WHERE a.record IS DISTINCT FROM "
                + event_expression("l.")
                + " OR o.record IS DISTINCT FROM a.record LIMIT 1"
            ).fetchone()
            is None
        )
        _require(
            connection.execute(
                "SELECT 1 FROM aep.human_lease_budgets b LEFT JOIN (SELECT l.tenant_id,count(*) AS n,sum(octet_length(l.wire_bytes)+2*octet_length(convert_to(("
                + event_expression("l.")
                + ")::text,'UTF8'))) AS charge FROM aep.human_identity_leases l GROUP BY l.tenant_id) q USING(tenant_id) WHERE (b.original_count,b.charged_bytes) IS DISTINCT FROM (coalesce(q.n,0),coalesce(q.charge,0)) LIMIT 1"
            ).fetchone()
            is None
        )


def migrate_human_leases(connection, ledger: str, runtime: str) -> None:
    """Participate in the ordinary checked owner migration transaction only."""
    _role(runtime)
    _require(connection.info.transaction_status == TransactionStatus.INTRANS)
    identities = connection.execute(
        "SELECT current_user,session_user,current_database()"
    ).fetchone()
    _require(len(set(identities[:2] + (runtime,))) == 3 and identities[2] == "application_db")
    flags = connection.execute(
        "SELECT rolname,rolcanlogin,rolsuper,rolbypassrls,rolcreatedb,rolcreaterole,rolinherit,rolreplication FROM pg_roles WHERE rolname=ANY(%s) ORDER BY rolname",
        ([identities[0], identities[1], runtime],),
    ).fetchall()
    _require(
        flags
        == sorted(
            [
                (identities[0], False, False, False, False, False, False, False),
                (identities[1], True, False, False, False, False, False, False),
                (runtime, True, False, False, False, False, False, False),
            ]
        )
    )
    versions = connection.execute(
        sql.SQL("SELECT version FROM {} ORDER BY version").format(ledger)
    ).fetchall()
    _require(versions[:61] == [(n,) for n in range(1, 62)])
    if len(versions) > 61:
        _require(versions[61] == (62,))
        verify_schema(connection, runtime)
        return
    _predecessors(connection)
    _history_preflight(connection)
    for table in TABLES:
        columns = [
            sql.SQL("{} {}{}").format(
                sql.Identifier(n), sql.SQL(t), sql.SQL(" NOT NULL" if required else "")
            )
            for n, t, required in TABLE_COLUMNS[table]
        ]
        columns += [
            sql.SQL("CONSTRAINT {} {}").format(sql.Identifier(n), sql.SQL(clause))
            for n, clause in TABLE_CONSTRAINTS[table]
        ]
        connection.execute(
            sql.SQL("CREATE TABLE aep.{} ({})").format(
                sql.Identifier(table), sql.SQL(",").join(columns)
            )
        )
        connection.execute(
            sql.SQL("ALTER TABLE aep.{} ENABLE ROW LEVEL SECURITY").format(sql.Identifier(table))
        )
        connection.execute(
            sql.SQL("ALTER TABLE aep.{} FORCE ROW LEVEL SECURITY").format(sql.Identifier(table))
        )
        connection.execute(
            sql.SQL("CREATE POLICY tenant_scope ON aep.{} USING ({}) WITH CHECK ({})").format(
                sql.Identifier(table), sql.SQL(_SCOPE), sql.SQL(_SCOPE)
            )
        )
        connection.execute(
            sql.SQL("REVOKE ALL ON aep.{} FROM PUBLIC").format(sql.Identifier(table))
        )
        connection.execute(
            sql.SQL("GRANT {} ON aep.{} TO {}").format(
                sql.SQL("SELECT,INSERT" if table == "human_identity_leases" else "SELECT"),
                sql.Identifier(table),
                sql.Identifier(runtime),
            )
        )
    for statement in INDEX_DEFINITIONS.values():
        connection.execute(statement)
    for signature, body in function_bodies(runtime).items():
        name = signature.split("(")[0]
        connection.execute(
            sql.SQL(
                "CREATE FUNCTION aep.{} RETURNS {} LANGUAGE plpgsql {} SET search_path=pg_catalog AS {}"
            ).format(
                sql.SQL(signature),
                sql.SQL("void" if name == "advance_human_lease_floor" else "trigger"),
                sql.SQL("SECURITY DEFINER" if name in SECURITY_DEFINERS else "SECURITY INVOKER"),
                sql.Literal(body),
            )
        )
        connection.execute(
            sql.SQL("REVOKE ALL ON FUNCTION aep.{} FROM PUBLIC").format(sql.SQL(signature))
        )
        if name == "advance_human_lease_floor":
            connection.execute(
                sql.SQL("GRANT EXECUTE ON FUNCTION aep.{} TO {}").format(
                    sql.SQL(signature), sql.Identifier(runtime)
                )
            )
    for table, name, events, function, _ in TRIGGERS:
        connection.execute(
            sql.SQL("CREATE TRIGGER {} {} ON aep.{} FOR EACH ROW EXECUTE FUNCTION aep.{}()").format(
                sql.Identifier(name),
                sql.SQL(events),
                sql.Identifier(table),
                sql.Identifier(function),
            )
        )
    verify_schema(connection, runtime)
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES (62)").format(ledger))
