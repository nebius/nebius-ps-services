"""M63: immutable authored defaults with complete members and contiguous heads."""

import re

from psycopg import sql
from psycopg.pq import TransactionStatus

MAX_REVISION = 9007199254740991
TABLES = (
    "project_agent_default_revisions",
    "project_agent_default_members",
    "project_agent_default_heads",
)
PURPOSE_SQL = (
    "ARRAY['general','code','investigation','decision','troubleshooting',"
    "'judging','review','verification']"
)
SCOPE = (
    "tenant_id=nullif(current_setting('aep.tenant_id',true),'') AND "
    "application_project_id=nullif(current_setting('aep.project_id',true),'')"
)
COMMON = "tenant_id text NOT NULL, application_project_id text NOT NULL, "
REVISION = f"revision bigint NOT NULL CHECK (revision BETWEEN 1 AND {MAX_REVISION}), "
PROJECT_FK = (
    "FOREIGN KEY (tenant_id,application_project_id) REFERENCES "
    "aep.access_projects(tenant_id,application_project_id)"
)
REVISION_FK = (
    "FOREIGN KEY (tenant_id,application_project_id,revision) REFERENCES "
    "aep.project_agent_default_revisions(tenant_id,application_project_id,revision)"
)
DEFINITIONS = {
    TABLES[0]: COMMON + REVISION + "previous_revision bigint, record_bytes bytea NOT NULL "
    "CHECK (octet_length(record_bytes) BETWEEN 1 AND 69632), "
    "record_sha256 text NOT NULL CHECK (record_sha256 ~ '^[a-f0-9]{64}$' AND "
    "record_sha256=encode(sha256(record_bytes),'hex')), "
    "request_digest text NOT NULL CHECK (request_digest ~ '^[a-f0-9]{64}$'), "
    "author_principal_id text NOT NULL CHECK (length(author_principal_id) BETWEEN 1 AND 512), "
    "author_session_hash text NOT NULL CHECK (author_session_hash ~ '^[a-f0-9]{64}$'), "
    + ", ".join(
        f"{name} bigint NOT NULL CHECK ({name} BETWEEN 0 AND {MAX_REVISION})"
        for name in (
            "tenant_authorization_revision",
            "project_authorization_revision",
            "principal_authorization_revision",
            "provider_revision",
        )
    )
    + ", identity_provider_id text NOT NULL CHECK (length(identity_provider_id) BETWEEN 1 AND 512), "
    "recovery_generation text NOT NULL CHECK (length(recovery_generation) BETWEEN 1 AND 512), "
    "created_at timestamptz NOT NULL DEFAULT clock_timestamp(), "
    "PRIMARY KEY (tenant_id,application_project_id,revision), "
    "CHECK ((revision=1 AND previous_revision IS NULL) OR "
    "(revision>1 AND previous_revision IS NOT NULL AND previous_revision=revision-1)), "
    "FOREIGN KEY (tenant_id,application_project_id,previous_revision) REFERENCES "
    "aep.project_agent_default_revisions(tenant_id,application_project_id,revision), " + PROJECT_FK,
    TABLES[1]: COMMON + REVISION + f"purpose text NOT NULL CHECK (purpose=ANY({PURPOSE_SQL})), "
    "selection jsonb, configuration_id text, configuration_revision bigint, candidate_digest text, "
    "PRIMARY KEY (tenant_id,application_project_id,revision,purpose), "
    "CHECK ((selection IS NULL AND configuration_id IS NULL AND configuration_revision IS NULL "
    "AND candidate_digest IS NULL) OR (selection IS NOT NULL AND jsonb_typeof(selection)='object' "
    "AND configuration_id IS NOT NULL AND configuration_revision IS NOT NULL "
    "AND candidate_digest IS NOT NULL AND selection->>'configuration_id' IS NOT DISTINCT FROM configuration_id)), "
    "FOREIGN KEY (tenant_id,application_project_id,configuration_id,configuration_revision,"
    "candidate_digest) REFERENCES aep.project_model_revisions "
    "(tenant_id,application_project_id,configuration_id,revision,candidate_digest), "
    + REVISION_FK
    + ", "
    + PROJECT_FK,
    TABLES[2]: COMMON
    + REVISION
    + "PRIMARY KEY (tenant_id,application_project_id), "
    + REVISION_FK
    + ", "
    + PROJECT_FK,
}

# Exact PostgreSQL 18 catalog forms of the source-owned definitions above.
TABLE_COLUMNS = {
    "project_agent_default_revisions": (
        ("tenant_id", "text", True),
        ("application_project_id", "text", True),
        ("revision", "bigint", True),
        ("previous_revision", "bigint", False),
        ("record_bytes", "bytea", True),
        ("record_sha256", "text", True),
        ("request_digest", "text", True),
        ("author_principal_id", "text", True),
        ("author_session_hash", "text", True),
        ("tenant_authorization_revision", "bigint", True),
        ("project_authorization_revision", "bigint", True),
        ("principal_authorization_revision", "bigint", True),
        ("provider_revision", "bigint", True),
        ("identity_provider_id", "text", True),
        ("recovery_generation", "text", True),
        ("created_at", "timestamp with time zone", True),
    ),
    "project_agent_default_members": (
        ("tenant_id", "text", True),
        ("application_project_id", "text", True),
        ("revision", "bigint", True),
        ("purpose", "text", True),
        ("selection", "jsonb", False),
        ("configuration_id", "text", False),
        ("configuration_revision", "bigint", False),
        ("candidate_digest", "text", False),
    ),
    "project_agent_default_heads": (
        ("tenant_id", "text", True),
        ("application_project_id", "text", True),
        ("revision", "bigint", True),
    ),
}
TABLE_CHECKS = {
    "project_agent_default_revisions": (
        "CHECK (((principal_authorization_revision >= 0) AND "
        "(principal_authorization_revision <= "
        "'9007199254740991'::bigint)))",
        "CHECK (((project_authorization_revision >= 0) AND "
        "(project_authorization_revision <= "
        "'9007199254740991'::bigint)))",
        "CHECK (((tenant_authorization_revision >= 0) AND "
        "(tenant_authorization_revision <= "
        "'9007199254740991'::bigint)))",
        "CHECK (((length(author_principal_id) >= 1) AND (length(author_principal_id) <= 512)))",
        "CHECK ((author_session_hash ~ '^[a-f0-9]{64}$'::text))",
        "CHECK (((record_sha256 ~ '^[a-f0-9]{64}$'::text) AND "
        "(record_sha256 = encode(sha256(record_bytes), "
        "'hex'::text))))",
        "CHECK ((((revision = 1) AND (previous_revision IS NULL)) "
        "OR ((revision > 1) AND (previous_revision IS NOT NULL) AND "
        "(previous_revision = (revision - 1)))))",
        "CHECK (((length(identity_provider_id) >= 1) AND (length(identity_provider_id) <= 512)))",
        "CHECK (((provider_revision >= 0) AND (provider_revision <= '9007199254740991'::bigint)))",
        "CHECK (((octet_length(record_bytes) >= 1) AND (octet_length(record_bytes) <= 69632)))",
        "CHECK (((length(recovery_generation) >= 1) AND (length(recovery_generation) <= 512)))",
        "CHECK ((request_digest ~ '^[a-f0-9]{64}$'::text))",
        "CHECK (((revision >= 1) AND (revision <= '9007199254740991'::bigint)))",
    ),
    "project_agent_default_members": (
        "CHECK ((((selection IS NULL) AND (configuration_id IS NULL) "
        "AND (configuration_revision IS NULL) AND (candidate_digest "
        "IS NULL)) OR ((selection IS NOT NULL) AND "
        "(jsonb_typeof(selection) = 'object'::text) AND "
        "(configuration_id IS NOT NULL) AND (configuration_revision "
        "IS NOT NULL) AND (candidate_digest IS NOT NULL) AND (NOT "
        "((selection ->> 'configuration_id'::text) IS DISTINCT FROM "
        "configuration_id)))))",
        "CHECK ((purpose = ANY (ARRAY['general'::text, 'code'::text, "
        "'investigation'::text, 'decision'::text, "
        "'troubleshooting'::text, 'judging'::text, 'review'::text, "
        "'verification'::text])))",
        "CHECK (((revision >= 1) AND (revision <= '9007199254740991'::bigint)))",
    ),
    "project_agent_default_heads": (
        "CHECK (((revision >= 1) AND (revision <= '9007199254740991'::bigint)))",
    ),
}

# This is only the closed ProjectAgentDefaults record renderer. Keys are fixed
# ASCII schema names; the only floating value is temperature in [0, 2]. It is
# not a general JSON canonicalizer or a replacement for wire validation.
CANONICAL_BODY = """
DECLARE purpose text; item jsonb; settings jsonb; cache jsonb;
 result text; rendered text; cache_text text; tokens text; temperature text;
 number double precision; raw text; mantissa text; digits text;
 exponent integer; point integer; decimal_position integer;
BEGIN
 IF jsonb_typeof(value) IS DISTINCT FROM 'object'
 OR NOT value ?& ARRAY['tenant_id','application_project_id','revision','purpose_defaults']
 OR value-ARRAY['tenant_id','application_project_id','revision','purpose_defaults']!='{}'::jsonb
 OR jsonb_typeof(value->'tenant_id') IS DISTINCT FROM 'string'
 OR jsonb_typeof(value->'application_project_id') IS DISTINCT FROM 'string'
 OR jsonb_typeof(value->'revision') IS DISTINCT FROM 'number'
 OR jsonb_typeof(value->'purpose_defaults') IS DISTINCT FROM 'object'
 THEN RAISE EXCEPTION 'model_defaults_canonical' USING ERRCODE='23514'; END IF;
 IF (value->>'revision')::numeric NOT BETWEEN 1 AND 9007199254740991
 OR trunc((value->>'revision')::numeric)!=(value->>'revision')::numeric
 OR NOT (value->'purpose_defaults') ?& ARRAY['code','decision','general','investigation','judging','review','troubleshooting','verification']
 OR (value->'purpose_defaults')-ARRAY['code','decision','general','investigation','judging','review','troubleshooting','verification']!='{}'::jsonb
 THEN RAISE EXCEPTION 'model_defaults_canonical' USING ERRCODE='23514'; END IF;
 result:='{"application_project_id":'||(value->'application_project_id')::text||',"purpose_defaults":{';
 FOREACH purpose IN ARRAY ARRAY['code','decision','general','investigation','judging','review','troubleshooting','verification'] LOOP
  item:=value->'purpose_defaults'->purpose;
  IF item='null'::jsonb THEN rendered:='null'; ELSE
   IF jsonb_typeof(item) IS DISTINCT FROM 'object'
   OR NOT item ?& ARRAY['configuration_id','caching','settings','settings_capability_digest']
   OR item-ARRAY['configuration_id','caching','settings','settings_capability_digest']!='{}'::jsonb
   OR jsonb_typeof(item->'configuration_id') IS DISTINCT FROM 'string'
   OR length(item->>'configuration_id') NOT BETWEEN 1 AND 512
   OR NOT (item->'settings_capability_digest'='null'::jsonb OR
      (jsonb_typeof(item->'settings_capability_digest')='string' AND item->>'settings_capability_digest' ~ '^[a-f0-9]{64}$'))
   THEN RAISE EXCEPTION 'model_defaults_canonical' USING ERRCODE='23514'; END IF;
   cache:=item->'caching';
   IF cache='null'::jsonb THEN cache_text:='null'; ELSE
    IF jsonb_typeof(cache) IS DISTINCT FROM 'object'
    OR NOT cache ?& ARRAY['option_id','capability_digest','policy_digest']
    OR cache-ARRAY['option_id','capability_digest','policy_digest']!='{}'::jsonb
    OR jsonb_typeof(cache->'option_id') IS DISTINCT FROM 'string'
    OR length(cache->>'option_id') NOT BETWEEN 1 AND 512
    OR jsonb_typeof(cache->'capability_digest') IS DISTINCT FROM 'string'
    OR cache->>'capability_digest' !~ '^[a-f0-9]{64}$'
    OR jsonb_typeof(cache->'policy_digest') IS DISTINCT FROM 'string'
    OR cache->>'policy_digest' !~ '^[a-f0-9]{64}$'
    THEN RAISE EXCEPTION 'model_defaults_canonical' USING ERRCODE='23514'; END IF;
    cache_text:='{"capability_digest":'||(cache->'capability_digest')::text||',"option_id":'||(cache->'option_id')::text||',"policy_digest":'||(cache->'policy_digest')::text||'}';
   END IF;
   settings:=item->'settings';
   IF jsonb_typeof(settings) IS DISTINCT FROM 'object'
   OR NOT settings ?& ARRAY['max_output_tokens','reasoning_effort','temperature']
   OR settings-ARRAY['max_output_tokens','reasoning_effort','temperature']!='{}'::jsonb
   OR NOT (settings->'reasoning_effort'='null'::jsonb OR
      (jsonb_typeof(settings->'reasoning_effort')='string' AND length(settings->>'reasoning_effort') BETWEEN 1 AND 512))
   THEN RAISE EXCEPTION 'model_defaults_canonical' USING ERRCODE='23514'; END IF;
   IF settings->'max_output_tokens'='null'::jsonb THEN tokens:='null'; ELSE
    IF jsonb_typeof(settings->'max_output_tokens') IS DISTINCT FROM 'number'
    THEN RAISE EXCEPTION 'model_defaults_canonical' USING ERRCODE='23514'; END IF;
    IF (settings->>'max_output_tokens')::numeric NOT BETWEEN 1 AND 1000000
    OR trunc((settings->>'max_output_tokens')::numeric)!=(settings->>'max_output_tokens')::numeric
    THEN RAISE EXCEPTION 'model_defaults_canonical' USING ERRCODE='23514'; END IF;
    tokens:=((settings->>'max_output_tokens')::numeric::bigint)::text;
   END IF;
   IF settings->'temperature'='null'::jsonb THEN temperature:='null'; ELSE
    IF jsonb_typeof(settings->'temperature') IS DISTINCT FROM 'number'
    THEN RAISE EXCEPTION 'model_defaults_canonical' USING ERRCODE='23514'; END IF;
    IF (settings->>'temperature')::numeric NOT BETWEEN 0 AND 2
    THEN RAISE EXCEPTION 'model_defaults_canonical' USING ERRCODE='23514'; END IF;
    number:=(settings->>'temperature')::double precision;
    IF number=0 THEN temperature:='0'; ELSE
     raw:=number::text;
     exponent:=CASE WHEN strpos(raw,'e')>0 THEN split_part(raw,'e',2)::integer ELSE 0 END;
     mantissa:=split_part(raw,'e',1); point:=strpos(mantissa,'.');
     decimal_position:=(CASE WHEN point=0 THEN length(mantissa) ELSE point-1 END)+exponent;
     digits:=replace(mantissa,'.','');
     WHILE left(digits,1)='0' LOOP digits:=substr(digits,2); decimal_position:=decimal_position-1; END LOOP;
     digits:=rtrim(digits,'0');
     IF decimal_position<=-6 THEN
      temperature:=left(digits,1)||(CASE WHEN length(digits)>1 THEN '.'||substr(digits,2) ELSE '' END)||'e'||(decimal_position-1)::text;
     ELSIF decimal_position<=0 THEN temperature:='0.'||repeat('0',-decimal_position)||digits;
     ELSIF decimal_position>=length(digits) THEN temperature:=digits||repeat('0',decimal_position-length(digits));
     ELSE temperature:=left(digits,decimal_position)||'.'||substr(digits,decimal_position+1);
     END IF;
    END IF;
   END IF;
   rendered:='{"caching":'||cache_text||',"configuration_id":'||(item->'configuration_id')::text||',"settings":{"max_output_tokens":'||tokens||',"reasoning_effort":'||(settings->'reasoning_effort')::text||',"temperature":'||temperature||'},"settings_capability_digest":'||(item->'settings_capability_digest')::text||'}';
  END IF;
  result:=result||(CASE WHEN purpose='code' THEN '' ELSE ',' END)||to_jsonb(purpose)::text||':'||rendered;
 END LOOP;
 RETURN result||'},"revision":'||((value->>'revision')::numeric::bigint)::text||',"tenant_id":'||(value->'tenant_id')::text||'}';
END
"""

FUNCTIONS = {
    "project_default_immutable": """
BEGIN RAISE EXCEPTION 'model_defaults_immutable' USING ERRCODE='23514'; END
""",
    "project_default_revision_guard": f"""
DECLARE value jsonb;
BEGIN
 IF NEW.author_principal_id IS DISTINCT FROM nullif(current_setting('aep.principal_id',true),'')
 THEN RAISE EXCEPTION 'model_defaults_authority' USING ERRCODE='23514'; END IF;
 IF NOT EXISTS (
  SELECT 1 FROM aep.sessions s JOIN aep.principals p USING (tenant_id,principal_id)
  JOIN aep.tenants t USING (tenant_id)
  JOIN aep.identity_providers i ON i.tenant_id=s.tenant_id AND i.identity_provider_id=s.identity_provider_id
  JOIN aep.access_projects a ON a.tenant_id=s.tenant_id AND a.application_project_id=NEW.application_project_id
  WHERE s.tenant_id=NEW.tenant_id AND s.session_hash=NEW.author_session_hash
  AND s.principal_id=NEW.author_principal_id AND NOT s.revoked AND s.expires_at>clock_timestamp()
  AND p.access_state='active' AND p.authorization_revision=NEW.principal_authorization_revision
  AND t.authorization_revision=NEW.tenant_authorization_revision
  AND (a.record->>'authorization_revision')::bigint=NEW.project_authorization_revision
  AND i.state='active' AND i.identity_provider_id=NEW.identity_provider_id
  AND i.revision=NEW.provider_revision AND s.provider_revision=NEW.provider_revision
  AND s.authentication_metadata->>'recovery_generation'=NEW.recovery_generation
 ) THEN RAISE EXCEPTION 'model_defaults_authority' USING ERRCODE='23514'; END IF;
 value:=json(convert_from(NEW.record_bytes,'UTF8') WITH UNIQUE KEYS)::jsonb;
 IF jsonb_typeof(value) IS DISTINCT FROM 'object'
 OR value-ARRAY['tenant_id','application_project_id','revision','purpose_defaults']!='{{}}'::jsonb
 OR (SELECT count(*) FROM jsonb_object_keys(value))!=4
 THEN RAISE EXCEPTION 'model_defaults_record' USING ERRCODE='23514'; END IF;
 IF value->>'tenant_id' IS DISTINCT FROM NEW.tenant_id
 OR value->>'application_project_id' IS DISTINCT FROM NEW.application_project_id
 OR value->'revision' IS DISTINCT FROM to_jsonb(NEW.revision)
 OR jsonb_typeof(value->'purpose_defaults') IS DISTINCT FROM 'object'
 THEN RAISE EXCEPTION 'model_defaults_record' USING ERRCODE='23514'; END IF;
 IF (value->'purpose_defaults')-{PURPOSE_SQL}!='{{}}'::jsonb
 OR (SELECT count(*) FROM jsonb_object_keys(value->'purpose_defaults'))!=8
 THEN RAISE EXCEPTION 'model_defaults_purposes' USING ERRCODE='23514'; END IF;
 IF NEW.record_bytes IS DISTINCT FROM convert_to(aep.project_default_canonical_record(value),'UTF8')
 THEN RAISE EXCEPTION 'model_defaults_canonical' USING ERRCODE='23514'; END IF;
 NEW.created_at:=clock_timestamp();
 RETURN NEW;
END
""",
    "project_default_member_guard": """
BEGIN
 IF NEW.selection IS NOT NULL AND NOT EXISTS (
  SELECT 1 FROM aep.project_model_revisions r
  JOIN aep.project_model_configurations h
  USING (tenant_id,application_project_id,configuration_id,revision)
  WHERE r.tenant_id=NEW.tenant_id AND r.application_project_id=NEW.application_project_id
  AND r.configuration_id=NEW.configuration_id AND r.revision=NEW.configuration_revision
  AND r.candidate_digest=NEW.candidate_digest AND r.settings->>'purpose'=NEW.purpose AND h.state='draft'
 ) THEN RAISE EXCEPTION 'model_defaults_reference' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END
""",
    "project_default_head_guard": """
BEGIN
 IF (TG_OP='INSERT' AND NEW.revision!=1)
 OR (TG_OP='UPDATE' AND (NEW.tenant_id IS DISTINCT FROM OLD.tenant_id
 OR NEW.application_project_id IS DISTINCT FROM OLD.application_project_id
 OR NEW.revision!=OLD.revision+1))
 THEN RAISE EXCEPTION 'model_defaults_head' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END
""",
    "project_default_complete": """
DECLARE original aep.project_agent_default_revisions; selections jsonb; count_members bigint;
BEGIN
 SELECT * INTO STRICT original FROM aep.project_agent_default_revisions r
 WHERE r.tenant_id=NEW.tenant_id AND r.application_project_id=NEW.application_project_id
 AND r.revision=NEW.revision;
 SELECT count(*),jsonb_object_agg(m.purpose,m.selection) INTO count_members,selections
 FROM aep.project_agent_default_members m WHERE m.tenant_id=NEW.tenant_id
 AND m.application_project_id=NEW.application_project_id AND m.revision=NEW.revision;
 IF count_members!=8 OR selections IS DISTINCT FROM
 (convert_from(original.record_bytes,'UTF8')::jsonb)->'purpose_defaults'
 OR NOT EXISTS (SELECT 1 FROM aep.project_agent_default_heads h
 WHERE h.tenant_id=NEW.tenant_id AND h.application_project_id=NEW.application_project_id
 AND h.revision>=NEW.revision)
 OR NOT EXISTS (SELECT 1 FROM aep.idempotency_requests q
 WHERE q.tenant_id=NEW.tenant_id AND q.principal_id=original.author_principal_id
 AND q.operation='set_project_agent_defaults' AND q.request_digest=original.request_digest
 AND q.status=200 AND q.response=convert_from(original.record_bytes,'UTF8')::jsonb)
 THEN RAISE EXCEPTION 'model_defaults_incomplete' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END
""",
}


def _require(value):
    if not value:
        raise ValueError("model_defaults_schema")


def verify_schema(connection, runtime):
    """Check protected relations and the exact installed invariant owners."""
    _require(type(runtime) is str and re.fullmatch(r"[a-z][a-z0-9_]{0,62}", runtime))
    canonical = connection.execute(
        "SELECT p.prosrc,p.prosecdef,p.proconfig,l.lanname,p.proowner=current_user::regrole,"
        "p.prorettype::regtype::text,p.provolatile,p.prokind,p.proleakproof,p.proisstrict "
        "FROM pg_proc p JOIN pg_language l ON l.oid=p.prolang "
        "WHERE p.oid=to_regprocedure('aep.project_default_canonical_record(jsonb)')",
    ).fetchone()
    _require(
        canonical
        == (
            CANONICAL_BODY.strip(),
            False,
            ["search_path=pg_catalog", "extra_float_digits=3"],
            "plpgsql",
            True,
            "text",
            "i",
            "f",
            False,
            True,
        )
    )
    _require(
        connection.execute(
            "SELECT pg_get_userbyid(x.grantee),x.privilege_type,x.is_grantable "
            "FROM pg_proc p CROSS JOIN LATERAL aclexplode(p.proacl) x "
            "WHERE p.oid=to_regprocedure('aep.project_default_canonical_record(jsonb)') AND x.grantee<>p.proowner ORDER BY 1,2",
        ).fetchall()
        == [(runtime, "EXECUTE", False)]
    )
    for name in TABLES:
        row = connection.execute(
            "SELECT c.relrowsecurity,c.relforcerowsecurity,c.relkind,c.relowner=current_user::regrole FROM pg_class c "
            "WHERE c.oid=to_regclass(%s)",
            ("aep." + name,),
        ).fetchone()
        _require(row == (True, True, "r", True))
        columns = connection.execute(
            "SELECT a.attname,format_type(a.atttypid,a.atttypmod),a.attnotnull,"
            "a.attidentity,a.attgenerated,pg_get_expr(d.adbin,d.adrelid),"
            "a.attcollation=CASE WHEN a.atttypid IN ('text'::regtype) THEN 'default'::regcollation ELSE 0 END "
            "FROM pg_attribute a LEFT JOIN pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum "
            "WHERE a.attrelid=to_regclass(%s) AND a.attnum>0 ORDER BY a.attnum",
            ("aep." + name,),
        ).fetchall()
        _require(
            columns
            == [
                (*column, "", "", "clock_timestamp()" if column[0] == "created_at" else None, True)
                for column in TABLE_COLUMNS[name]
            ]
        )
        checks = connection.execute(
            "SELECT pg_get_constraintdef(oid),convalidated,conenforced,connoinherit,"
            "condeferrable,condeferred,conislocal,coninhcount FROM pg_constraint "
            "WHERE conrelid=to_regclass(%s) AND contype IN ('c','n') ORDER BY 1",
            ("aep." + name,),
        ).fetchall()
        definitions = [
            *TABLE_CHECKS[name],
            *("NOT NULL " + column[0] for column in TABLE_COLUMNS[name] if column[2]),
        ]
        _require(
            sorted(checks)
            == sorted(
                (definition, True, True, False, False, False, True, 0) for definition in definitions
            )
        )
        _require(
            connection.execute(
                "SELECT count(*) FROM pg_constraint WHERE conrelid=to_regclass(%s) "
                "AND (NOT convalidated OR NOT conenforced OR NOT conislocal OR coninhcount<>0)",
                ("aep." + name,),
            ).fetchone()
            == (0,)
        )
        policies = connection.execute(
            "SELECT polname,polcmd,polpermissive,polroles,pg_get_expr(polqual,polrelid),"
            "pg_get_expr(polwithcheck,polrelid) FROM pg_policy WHERE polrelid=to_regclass(%s)",
            ("aep." + name,),
        ).fetchall()
        _require(len(policies) == 1)
        policy = policies[0]
        _require(policy[:4] == ("scoped", "*", True, [0]))
        scope = (
            "((tenant_id = NULLIF(current_setting('aep.tenant_id'::text, true), ''::text)) AND "
            "(application_project_id = NULLIF(current_setting('aep.project_id'::text, true), ''::text)))"
        )
        _require(policy[4] == policy[5] == scope)
        grants = connection.execute(
            "SELECT pg_get_userbyid(x.grantee),x.privilege_type,x.is_grantable "
            "FROM pg_class c CROSS JOIN LATERAL aclexplode(c.relacl) x "
            "WHERE c.oid=to_regclass(%s) AND x.grantee<>c.relowner ORDER BY 1,2",
            ("aep." + name,),
        ).fetchall()
        _require(grants == [(runtime, "INSERT", False), (runtime, "SELECT", False)])
        column_grants = connection.execute(
            "SELECT a.attname,pg_get_userbyid(x.grantee),x.privilege_type,x.is_grantable "
            "FROM pg_attribute a CROSS JOIN LATERAL aclexplode(a.attacl) x "
            "WHERE a.attrelid=to_regclass(%s) ORDER BY 1,2,3",
            ("aep." + name,),
        ).fetchall()
        _require(
            column_grants == ([("revision", runtime, "UPDATE", False)] if name == TABLES[2] else [])
        )
        key_columns = ["tenant_id", "application_project_id"]
        revision_columns = [*key_columns, "revision"]
        primary = revision_columns + (["purpose"] if name == TABLES[1] else [])
        if name == TABLES[2]:
            primary = key_columns
        keys = connection.execute(
            "SELECT c.contype,ARRAY(SELECT a.attname::text FROM unnest(c.conkey) WITH ORDINALITY k(n,i) "
            "JOIN pg_attribute a ON a.attrelid=c.conrelid AND a.attnum=k.n ORDER BY k.i),"
            "c.confrelid::regclass::text,ARRAY(SELECT a.attname::text FROM unnest(c.confkey) "
            "WITH ORDINALITY k(n,i) JOIN pg_attribute a ON a.attrelid=c.confrelid AND a.attnum=k.n ORDER BY k.i),"
            "c.condeferrable,c.condeferred,c.convalidated,c.confupdtype,c.confdeltype,c.confmatchtype "
            "FROM pg_constraint c WHERE c.conrelid=to_regclass(%s) AND c.contype IN ('p','u','f')",
            ("aep." + name,),
        ).fetchall()
        expected_keys = [("p", primary, "-", [], False, False, True, " ", " ", " ")]

        def foreign(columns, target, target_columns):
            return (
                "f",
                columns,
                "aep." + target,
                target_columns,
                False,
                False,
                True,
                "a",
                "a",
                "s",
            )

        expected_keys.append(foreign(key_columns, "access_projects", key_columns))
        if name == TABLES[0]:
            expected_keys.append(
                foreign([*key_columns, "previous_revision"], TABLES[0], revision_columns)
            )
        else:
            expected_keys.append(foreign(revision_columns, TABLES[0], revision_columns))
        if name == TABLES[1]:
            expected_keys.append(
                foreign(
                    [
                        *key_columns,
                        "configuration_id",
                        "configuration_revision",
                        "candidate_digest",
                    ],
                    "project_model_revisions",
                    [*key_columns, "configuration_id", "revision", "candidate_digest"],
                )
            )
        _require(sorted(keys) == sorted(expected_keys))
    for name, body in FUNCTIONS.items():
        row = connection.execute(
            "SELECT p.prosrc,p.prosecdef,p.proconfig,l.lanname,p.proowner=current_user::regrole,"
            "p.prorettype::regtype::text,p.provolatile,p.prokind,p.proleakproof FROM pg_proc p "
            "JOIN pg_language l ON l.oid=p.prolang WHERE p.oid=to_regprocedure(%s)",
            ("aep." + name + "()",),
        ).fetchone()
        _require(
            row
            == (
                body.strip(),
                False,
                ["search_path=pg_catalog"],
                "plpgsql",
                True,
                "trigger",
                "v",
                "f",
                False,
            )
        )
        _require(
            connection.execute(
                "SELECT count(*) FROM pg_proc p CROSS JOIN LATERAL aclexplode(p.proacl) x "
                "WHERE p.oid=to_regprocedure(%s) AND x.grantee<>p.proowner",
                ("aep." + name + "()",),
            ).fetchone()
            == (0,)
        )
    triggers = connection.execute(
        "SELECT c.relname,t.tgname,t.tgtype,t.tgdeferrable,t.tginitdeferred,t.tgenabled,"
        "t.tgfoid::regprocedure::text,t.tgnargs,t.tgqual IS NULL "
        "FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid "
        "WHERE c.relnamespace='aep'::regnamespace AND c.relname=ANY(%s) "
        "AND NOT t.tgisinternal ORDER BY 1,2",
        (list(TABLES),),
    ).fetchall()
    expected = []
    for name in TABLES:
        expected.extend(
            [
                (name, "project_default_complete", 21 if name == TABLES[2] else 5, True, True, "O"),
                (name, "project_default_guard", 23 if name == TABLES[2] else 7, False, False, "O"),
                (
                    name,
                    "project_default_immutable",
                    10 if name == TABLES[2] else 26,
                    False,
                    False,
                    "O",
                ),
                (name, "project_default_no_truncate", 34, False, False, "O"),
            ]
        )
    guards = dict(zip(TABLES, ("revision", "member", "head"), strict=True))
    bound_expected = []
    for item in expected:
        function = item[1]
        if function == "project_default_guard":
            function = "project_default_" + guards[item[0]] + "_guard"
        elif function == "project_default_no_truncate":
            function = "project_default_immutable"
        bound_expected.append((*item, "aep." + function + "()", 0, True))
    _require(triggers == sorted(bound_expected))
    foreign_triggers = connection.execute(
        "SELECT count(t.oid),bool_and(t.tgenabled='O') FROM pg_constraint c "
        "LEFT JOIN pg_trigger t ON t.tgconstraint=c.oid WHERE c.contype='f' "
        "AND c.conrelid=ANY(%s::regclass[]) GROUP BY c.oid",
        (["aep." + name for name in TABLES],),
    ).fetchall()
    _require(len(foreign_triggers) == 7 and all(row == (4, True) for row in foreign_triggers))


def migrate_model_defaults(connection, ledger, runtime):
    _require(connection.info.transaction_status == TransactionStatus.INTRANS)
    versions = connection.execute(
        sql.SQL("SELECT version FROM {} ORDER BY version").format(ledger)
    ).fetchall()
    _require(versions[:62] == [(number,) for number in range(1, 63)])
    if len(versions) >= 63:
        _require(versions[62] == (63,))
        verify_schema(connection, runtime)
        return
    _require(len(versions) == 62)
    # A new referenced key preserves prior model revisions and migration bodies.
    connection.execute(
        "ALTER TABLE aep.project_model_revisions ADD CONSTRAINT project_model_revision_default_pin "
        "UNIQUE (tenant_id,application_project_id,configuration_id,revision,candidate_digest)"
    )
    for name, definition in DEFINITIONS.items():
        table = sql.Identifier("aep", name)
        connection.execute(sql.SQL("CREATE TABLE {} ({})").format(table, sql.SQL(definition)))
        connection.execute(sql.SQL("ALTER TABLE {} ENABLE ROW LEVEL SECURITY").format(table))
        connection.execute(sql.SQL("ALTER TABLE {} FORCE ROW LEVEL SECURITY").format(table))
        connection.execute(
            sql.SQL("CREATE POLICY scoped ON {} USING ({}) WITH CHECK ({})").format(
                table, sql.SQL(SCOPE), sql.SQL(SCOPE)
            )
        )
        connection.execute(sql.SQL("REVOKE ALL ON {} FROM PUBLIC").format(table))
        connection.execute(
            sql.SQL("GRANT SELECT,INSERT ON {} TO {}").format(table, sql.Identifier(runtime))
        )
    connection.execute(
        sql.SQL("GRANT UPDATE(revision) ON aep.project_agent_default_heads TO {}").format(
            sql.Identifier(runtime)
        )
    )
    connection.execute(
        sql.SQL(
            "CREATE FUNCTION aep.project_default_canonical_record(value jsonb) RETURNS text "
            "LANGUAGE plpgsql IMMUTABLE STRICT SECURITY INVOKER SET search_path=pg_catalog "
            "SET extra_float_digits=3 AS {}"
        ).format(sql.Literal(CANONICAL_BODY.strip()))
    )
    connection.execute(
        "REVOKE ALL ON FUNCTION aep.project_default_canonical_record(jsonb) FROM PUBLIC"
    )
    connection.execute(
        sql.SQL(
            "GRANT EXECUTE ON FUNCTION aep.project_default_canonical_record(jsonb) TO {}"
        ).format(sql.Identifier(runtime))
    )
    for name, body in FUNCTIONS.items():
        connection.execute(
            sql.SQL(
                "CREATE FUNCTION aep.{}() RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS {}"
            ).format(sql.Identifier(name), sql.Literal(body.strip()))
        )
        connection.execute(
            sql.SQL("REVOKE ALL ON FUNCTION aep.{}() FROM PUBLIC").format(sql.Identifier(name))
        )
    for name, guard in zip(TABLES, ("revision", "member", "head"), strict=True):
        table = sql.Identifier("aep", name)
        update = " OR UPDATE" if name == TABLES[2] else ""
        immutable = "DELETE" if name == TABLES[2] else "UPDATE OR DELETE"
        connection.execute(
            sql.SQL(
                "CREATE TRIGGER project_default_guard BEFORE INSERT{} ON {} FOR EACH ROW EXECUTE FUNCTION aep.{}()"
            ).format(sql.SQL(update), table, sql.Identifier("project_default_" + guard + "_guard"))
        )
        connection.execute(
            sql.SQL(
                "CREATE TRIGGER project_default_immutable BEFORE {} ON {} FOR EACH STATEMENT EXECUTE FUNCTION aep.project_default_immutable()"
            ).format(sql.SQL(immutable), table)
        )
        connection.execute(
            sql.SQL(
                "CREATE TRIGGER project_default_no_truncate BEFORE TRUNCATE ON {} FOR EACH STATEMENT EXECUTE FUNCTION aep.project_default_immutable()"
            ).format(table)
        )
        connection.execute(
            sql.SQL(
                "CREATE CONSTRAINT TRIGGER project_default_complete AFTER INSERT{} ON {} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION aep.project_default_complete()"
            ).format(sql.SQL(update), table)
        )
    verify_schema(connection, runtime)
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES (63)").format(ledger))
