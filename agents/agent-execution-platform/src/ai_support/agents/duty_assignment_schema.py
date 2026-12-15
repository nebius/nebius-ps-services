"""Accepted empty assignment DDL and fixed PostgreSQL 18 catalog verification."""

import hashlib
import re

from psycopg import sql
from psycopg.pq import TransactionStatus

from ai_support.contracts import canonical_json


def _canonical_sql():
    """Reconstruct only the closed assignment original, with path-specific types."""
    integers = {
        ("schema_version",): 1,
        ("tenant_authorization_revision",): 0,
        ("project_authorization_revision",): 0,
        ("receipt", "assignment_revision"): 1,
        ("receipt", "policy_head_revision"): 1,
        ("session_original", "provider_revision"): 0,
        ("session_original", "authorization_revision"): 0,
        **{("receipt", slot, "revision"): 1 for slot in ("root", "reviewer", "verifier")},
    }

    def scalar(path):
        value = sql.SQL("(record #> {}::text[])").format(sql.Literal(list(path)))
        if path in integers:
            pattern = "^(0|[1-9][0-9]*)$" if integers[path] == 0 else "^[1-9][0-9]*$"
            return sql.SQL(
                "(CASE WHEN jsonb_typeof({v})='number' THEN CASE WHEN {v}::text ~ {p} AND ({v}::text)::numeric<=9007199254740991 THEN {v}::text END END)"
            ).format(v=value, p=sql.Literal(pattern))
        maximum = 2048 if path == ("session_original", "issuer") else 512
        return sql.SQL(
            "(CASE WHEN jsonb_typeof({v})='string' AND length({v} #>> '{{}}') BETWEEN 1 AND {maximum} THEN {v}::text END)"
        ).format(v=value, maximum=sql.Literal(maximum))

    def obj(members):
        fragments = [sql.Literal("{")]
        for index, key in enumerate(sorted(members)):
            fragments.extend(
                (
                    sql.Literal(("," if index else "") + canonical_json(key).decode() + ":"),
                    members[key],
                )
            )
        return sql.SQL("({})").format(sql.SQL(" || ").join([*fragments, sql.Literal("}")]))

    response = {
        key: scalar(("receipt", key))
        for key in (
            "assignment_id",
            "tenant_id",
            "application_project_id",
            "assignment_revision",
            "policy_publication_id",
            "policy_head_revision",
            "policy_sha256",
            "publisher_principal_id",
            "recorded_at",
            "state",
        )
    }
    for slot in ("root", "reviewer", "verifier"):
        response[slot] = obj(
            {
                key: scalar(("receipt", slot, key))
                for key in (
                    "agent_definition_id",
                    "revision",
                    "candidate_digest",
                    "author_principal_id",
                )
            }
        )
    original = {
        key: scalar((key,))
        for key in (
            "schema_version",
            "recovery_generation",
            "tenant_authorization_revision",
            "project_authorization_revision",
            "database_binding_sha256",
            "policy_original_sha256",
        )
    }
    original["receipt"] = obj(response)
    original["server_contract_identity"] = obj(
        {
            key: scalar(("server_contract_identity", key))
            for key in (
                "release_id",
                "api_schema_digest",
                "runtime_event_schema_digest",
                "ui_contract_digest",
                "mandatory_duty_policy_sha256",
            )
        }
    )
    original["session_original"] = obj(
        {
            key: scalar(("session_original", key))
            for key in (
                "tenant_id",
                "principal_id",
                "session_id",
                "provider_id",
                "provider_revision",
                "authorization_revision",
                "recovery_generation",
                "issuer",
                "subject",
                "expires_at",
            )
        }
    )
    return obj(original)


def create_duty_assignment_schema(connection, runtime):
    """Create once in the caller's owner transaction, without seeds or ledger edits."""
    if connection.info.transaction_status != TransactionStatus.INTRANS:
        raise ValueError("Assignment DDL requires an enclosing transaction")
    connection.execute("""
        CREATE TABLE aep.duty_assignment_originals (
            tenant_id text NOT NULL CHECK(length(tenant_id) BETWEEN 1 AND 512),
            application_project_id text NOT NULL CHECK(length(application_project_id) BETWEEN 1 AND 512),
            root_agent_definition_id text NOT NULL CHECK(length(root_agent_definition_id) BETWEEN 1 AND 512),
            assignment_id text NOT NULL CHECK(length(assignment_id) BETWEEN 1 AND 512),
            assignment_revision bigint NOT NULL CHECK(assignment_revision BETWEEN 1 AND 9007199254740991),
            original_bytes bytea NOT NULL CHECK(octet_length(original_bytes) BETWEEN 1 AND 65536),
            original_sha256 text NOT NULL CHECK(original_sha256=encode(sha256(original_bytes),'hex')),
            record jsonb NOT NULL CHECK(jsonb_typeof(record)='object' AND record=convert_from(original_bytes,'UTF8')::jsonb),
            root_revision bigint GENERATED ALWAYS AS ((record->'receipt'->'root'->>'revision')::bigint) STORED NOT NULL,
            reviewer_id text GENERATED ALWAYS AS (record->'receipt'->'reviewer'->>'agent_definition_id') STORED NOT NULL,
            reviewer_revision bigint GENERATED ALWAYS AS ((record->'receipt'->'reviewer'->>'revision')::bigint) STORED NOT NULL,
            verifier_id text GENERATED ALWAYS AS (record->'receipt'->'verifier'->>'agent_definition_id') STORED NOT NULL,
            verifier_revision bigint GENERATED ALWAYS AS ((record->'receipt'->'verifier'->>'revision')::bigint) STORED NOT NULL,
            publisher_principal_id text GENERATED ALWAYS AS (record->'receipt'->>'publisher_principal_id') STORED NOT NULL,
            session_hash text GENERATED ALWAYS AS (record->'session_original'->>'session_id') STORED NOT NULL,
            policy_publication_id text GENERATED ALWAYS AS (record->'receipt'->>'policy_publication_id') STORED NOT NULL,
            policy_head_revision bigint GENERATED ALWAYS AS ((record->'receipt'->>'policy_head_revision')::bigint) STORED NOT NULL CHECK(policy_head_revision=1),
            PRIMARY KEY(tenant_id,application_project_id,root_agent_definition_id,assignment_revision),
            UNIQUE(tenant_id,application_project_id,assignment_id),
            UNIQUE(tenant_id,application_project_id,root_agent_definition_id,assignment_id,assignment_revision),
            FOREIGN KEY(tenant_id,application_project_id,root_agent_definition_id,root_revision) REFERENCES aep.agent_definitions(tenant_id,application_project_id,agent_definition_id,revision),
            FOREIGN KEY(tenant_id,application_project_id,reviewer_id,reviewer_revision) REFERENCES aep.agent_definitions(tenant_id,application_project_id,agent_definition_id,revision),
            FOREIGN KEY(tenant_id,application_project_id,verifier_id,verifier_revision) REFERENCES aep.agent_definitions(tenant_id,application_project_id,agent_definition_id,revision),
            FOREIGN KEY(tenant_id,application_project_id,policy_publication_id,policy_head_revision) REFERENCES aep.duty_policy_originals(tenant_id,application_project_id,publication_id,head_revision),
            FOREIGN KEY(tenant_id,publisher_principal_id) REFERENCES aep.principals(tenant_id,principal_id),
            FOREIGN KEY(tenant_id,session_hash) REFERENCES aep.sessions(tenant_id,session_hash),
            CHECK(root_agent_definition_id<>reviewer_id AND root_agent_definition_id<>verifier_id AND reviewer_id<>verifier_id),
            CHECK((record->>'schema_version'='1') IS TRUE),
            CHECK((record->'receipt'->>'state'='assigned_intent') IS TRUE),
            CHECK(((record->'receipt'->>'recorded_at')::timestamptz IS NOT NULL)),
            CHECK((record->'receipt'->>'tenant_id'=tenant_id AND record->'receipt'->>'application_project_id'=application_project_id) IS TRUE),
            CHECK((record->'receipt'->'root'->>'agent_definition_id'=root_agent_definition_id) IS TRUE),
            CHECK((record->'receipt'->>'assignment_id'=assignment_id AND record->'receipt'->>'assignment_revision'=assignment_revision::text) IS TRUE),
            CHECK((record->'receipt'->>'policy_sha256' ~ '^[a-f0-9]{64}$' AND record->>'policy_original_sha256' ~ '^[a-f0-9]{64}$' AND record->>'database_binding_sha256' ~ '^[a-f0-9]{64}$') IS TRUE),
            CHECK((record->'receipt'->'root'->>'candidate_digest' ~ '^[a-f0-9]{64}$' AND record->'receipt'->'reviewer'->>'candidate_digest' ~ '^[a-f0-9]{64}$' AND record->'receipt'->'verifier'->>'candidate_digest' ~ '^[a-f0-9]{64}$') IS TRUE),
            CHECK((record->'receipt'->'root'->>'author_principal_id'<>publisher_principal_id AND record->'receipt'->'root'->>'author_principal_id'<>record->'receipt'->'reviewer'->>'author_principal_id' AND record->'receipt'->'root'->>'author_principal_id'<>record->'receipt'->'verifier'->>'author_principal_id') IS TRUE),
            CHECK((record->'session_original'->>'tenant_id'=tenant_id AND record->'session_original'->>'principal_id'=publisher_principal_id AND record->'session_original'->>'recovery_generation'=record->>'recovery_generation') IS TRUE)
        );
        CREATE TABLE aep.duty_assignment_heads (
            tenant_id text NOT NULL,
            application_project_id text NOT NULL,
            root_agent_definition_id text NOT NULL,
            assignment_id text NOT NULL,
            assignment_revision bigint NOT NULL CHECK(assignment_revision BETWEEN 1 AND 9007199254740991),
            PRIMARY KEY(tenant_id,application_project_id,root_agent_definition_id),
            FOREIGN KEY(tenant_id,application_project_id,root_agent_definition_id,assignment_id,assignment_revision)
                REFERENCES aep.duty_assignment_originals(tenant_id,application_project_id,root_agent_definition_id,assignment_id,assignment_revision)
        );
        CREATE FUNCTION aep.duty_assignment_original_guard() RETURNS trigger LANGUAGE plpgsql
        SET search_path=pg_catalog,aep AS $body$
        DECLARE selected jsonb; slot text; definition aep.agent_definitions%ROWTYPE;
                policy aep.duty_policy_originals%ROWTYPE; session_row aep.sessions%ROWTYPE;
                principal aep.principals%ROWTYPE;
                current_revision bigint; current_state text;
        BEGIN
            IF TG_OP<>'INSERT' THEN
                RAISE EXCEPTION 'immutable duty assignment original' USING ERRCODE='23514';
            END IF;
            -- The producer already holds these exact compatible locks. Direct SQL
            -- uses the same complete-set order before the policy/assignment guard.
            FOR selected IN SELECT value FROM jsonb_each(NEW.record->'receipt')
                WHERE key IN ('root','reviewer','verifier') ORDER BY convert_to(value->>'agent_definition_id','UTF8')
            LOOP
                PERFORM 1 FROM aep.agent_definition_heads WHERE tenant_id=NEW.tenant_id
                    AND application_project_id=NEW.application_project_id AND agent_definition_id=selected->>'agent_definition_id' FOR SHARE;
                IF NOT FOUND THEN RAISE EXCEPTION 'missing agent head' USING ERRCODE='23514'; END IF;
            END LOOP;
            FOREACH slot IN ARRAY ARRAY['root','reviewer','verifier'] LOOP
                selected := NEW.record->'receipt'->slot;
                SELECT * INTO STRICT definition FROM aep.agent_definitions WHERE tenant_id=NEW.tenant_id
                    AND application_project_id=NEW.application_project_id AND agent_definition_id=selected->>'agent_definition_id'
                    AND revision=(selected->>'revision')::bigint;
                SELECT revision,state INTO STRICT current_revision,current_state FROM aep.agent_definition_heads
                    WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id
                    AND agent_definition_id=definition.agent_definition_id;
                IF current_revision<>definition.revision OR current_state='disabled'
                    OR definition.candidate_digest IS DISTINCT FROM selected->>'candidate_digest'
                    OR definition.created_by IS DISTINCT FROM selected->>'author_principal_id'
                    OR NOT EXISTS(SELECT 1 FROM aep.principals WHERE tenant_id=NEW.tenant_id AND principal_id=definition.created_by AND access_state='active') THEN
                    RAISE EXCEPTION 'invalid selected agent original' USING ERRCODE='23514';
                END IF;
            END LOOP;
            PERFORM 1 FROM aep.duty_policy_heads WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id
                AND publication_id=NEW.record->'receipt'->>'policy_publication_id' AND head_revision=1 AND state='published' FOR SHARE;
            IF NOT FOUND THEN RAISE EXCEPTION 'current duty policy required' USING ERRCODE='23514'; END IF;
            SELECT * INTO STRICT policy FROM aep.duty_policy_originals WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id
                AND publication_id=NEW.record->'receipt'->>'policy_publication_id' AND head_revision=1;
            SELECT * INTO STRICT session_row FROM aep.sessions WHERE tenant_id=NEW.tenant_id AND session_hash=NEW.record->'session_original'->>'session_id';
            SELECT * INTO STRICT principal FROM aep.principals WHERE tenant_id=NEW.tenant_id AND principal_id=session_row.principal_id;
            IF policy.original_sha256 IS DISTINCT FROM NEW.record->>'policy_original_sha256'
                OR policy.policy_sha256 IS DISTINCT FROM NEW.record->'receipt'->>'policy_sha256'
                OR policy.record->'server_contract_identity' IS DISTINCT FROM NEW.record->'server_contract_identity'
                OR policy.record->>'recovery_generation' IS DISTINCT FROM NEW.record->>'recovery_generation'
                OR session_row.principal_id IS DISTINCT FROM NEW.record->'receipt'->>'publisher_principal_id'
                OR session_row.identity_provider_id IS DISTINCT FROM NEW.record->'session_original'->>'provider_id'
                OR session_row.provider_revision IS DISTINCT FROM (NEW.record->'session_original'->>'provider_revision')::bigint
                OR session_row.expires_at IS DISTINCT FROM (NEW.record->'session_original'->>'expires_at')::timestamptz
                OR session_row.revoked OR session_row.expires_at<=clock_timestamp()
                OR session_row.authentication_metadata->>'recovery_generation' IS DISTINCT FROM NEW.record->>'recovery_generation'
                OR principal.issuer IS DISTINCT FROM NEW.record->'session_original'->>'issuer'
                OR principal.subject IS DISTINCT FROM NEW.record->'session_original'->>'subject'
                OR principal.identity_provider_id IS DISTINCT FROM session_row.identity_provider_id
                OR principal.access_state<>'active'
                OR principal.authorization_revision::text IS DISTINCT FROM NEW.record->'session_original'->>'authorization_revision'
                OR (SELECT authorization_revision::text FROM aep.tenants WHERE tenant_id=NEW.tenant_id) IS DISTINCT FROM NEW.record->>'tenant_authorization_revision'
                OR (SELECT record->>'authorization_revision' FROM aep.access_projects WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id) IS DISTINCT FROM NEW.record->>'project_authorization_revision'
                OR nullif(current_setting('aep.principal_id',true),'') IS DISTINCT FROM session_row.principal_id THEN
                RAISE EXCEPTION 'invalid assignment provenance' USING ERRCODE='23514';
            END IF;
            SELECT assignment_revision INTO current_revision FROM aep.duty_assignment_heads
                WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id
                    AND root_agent_definition_id=NEW.root_agent_definition_id FOR UPDATE;
            IF NEW.assignment_revision<>coalesce(current_revision,0)+1 THEN
                RAISE EXCEPTION 'stale assignment revision' USING ERRCODE='23514';
            END IF;
            RETURN NEW;
        END $body$;
        CREATE TRIGGER duty_assignment_original_immutable BEFORE INSERT OR UPDATE OR DELETE ON aep.duty_assignment_originals
            FOR EACH ROW EXECUTE FUNCTION aep.duty_assignment_original_guard();
        CREATE FUNCTION aep.duty_assignment_head_guard() RETURNS trigger LANGUAGE plpgsql
        SET search_path=pg_catalog,aep AS $body$
        BEGIN
            IF TG_OP='DELETE' OR (TG_OP='INSERT' AND NEW.assignment_revision<>1) THEN
                RAISE EXCEPTION 'invalid assignment head' USING ERRCODE='23514';
            END IF;
            IF TG_OP='UPDATE' AND (NEW.assignment_revision<>OLD.assignment_revision+1
                OR (NEW.tenant_id,NEW.application_project_id,NEW.root_agent_definition_id)
                    IS DISTINCT FROM (OLD.tenant_id,OLD.application_project_id,OLD.root_agent_definition_id)) THEN
                RAISE EXCEPTION 'nonmonotonic assignment head' USING ERRCODE='23514';
            END IF;
            RETURN NEW;
        END $body$;
        CREATE TRIGGER duty_assignment_head_monotonic BEFORE INSERT OR UPDATE OR DELETE ON aep.duty_assignment_heads
            FOR EACH ROW EXECUTE FUNCTION aep.duty_assignment_head_guard();
        CREATE FUNCTION aep.duty_assignment_final_guard() RETURNS trigger LANGUAGE plpgsql
        SET search_path=pg_catalog,aep AS $body$
        BEGIN
            IF NOT EXISTS(SELECT 1 FROM aep.duty_assignment_heads h JOIN aep.duty_assignment_originals o
                USING(tenant_id,application_project_id,root_agent_definition_id,assignment_id,assignment_revision)
                WHERE h.tenant_id=NEW.tenant_id AND h.application_project_id=NEW.application_project_id
                    AND h.root_agent_definition_id=NEW.root_agent_definition_id
                    AND h.assignment_revision=(SELECT max(assignment_revision) FROM aep.duty_assignment_originals
                        WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id
                            AND root_agent_definition_id=NEW.root_agent_definition_id)) THEN
                RAISE EXCEPTION 'assignment original and final head differ' USING ERRCODE='23514';
            END IF;
            RETURN NULL;
        END $body$;
        CREATE CONSTRAINT TRIGGER duty_assignment_original_final_head AFTER INSERT ON aep.duty_assignment_originals
            DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION aep.duty_assignment_final_guard();
        CREATE CONSTRAINT TRIGGER duty_assignment_head_final_original AFTER INSERT OR UPDATE ON aep.duty_assignment_heads
            DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION aep.duty_assignment_final_guard();
        REVOKE ALL ON FUNCTION aep.duty_assignment_original_guard() FROM PUBLIC;
        REVOKE ALL ON FUNCTION aep.duty_assignment_head_guard() FROM PUBLIC;
        REVOKE ALL ON FUNCTION aep.duty_assignment_final_guard() FROM PUBLIC;
    """)
    connection.execute(
        sql.SQL(
            "ALTER TABLE aep.duty_assignment_originals ADD CONSTRAINT duty_assignment_original_canonical CHECK ((original_bytes=convert_to({},'UTF8')) IS TRUE)"
        ).format(_canonical_sql())
    )
    for name in ("duty_assignment_originals", "duty_assignment_heads"):
        table = sql.Identifier("aep", name)
        connection.execute(sql.SQL("REVOKE ALL ON {} FROM PUBLIC").format(table))
        connection.execute(sql.SQL("ALTER TABLE {} ENABLE ROW LEVEL SECURITY").format(table))
        connection.execute(sql.SQL("ALTER TABLE {} FORCE ROW LEVEL SECURITY").format(table))
        predicate = sql.SQL(
            "tenant_id=nullif(current_setting('aep.tenant_id',true),'') AND application_project_id=nullif(current_setting('aep.project_id',true),'')"
        )
        connection.execute(
            sql.SQL("CREATE POLICY scoped ON {} USING ({}) WITH CHECK ({})").format(
                table, predicate, predicate
            )
        )
        connection.execute(
            sql.SQL("GRANT SELECT,INSERT ON {} TO {}").format(table, sql.Identifier(runtime))
        )
    connection.execute(
        sql.SQL(
            "GRANT UPDATE(assignment_id,assignment_revision) ON aep.duty_assignment_heads TO {}"
        ).format(sql.Identifier(runtime))
    )


# Independently frozen from the accepted DDL before upgrade qualification.
# Role identities are normalized only to the checked owner and fixed runtime.
TABLES = ("duty_assignment_heads", "duty_assignment_originals")
EXPECTED_CATALOG_SHA256 = "26ee1cb2d70c029660387e84014d8773caeb46101d89bb5024b1997bf00836d6"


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
            "AND left(c.relname,16)='duty_assignment_' AND c.relkind IN ('r','p','v','m','f') ORDER BY 1"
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
            if row[0] == "duty_assignment_original_canonical":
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
        "WHERE p.pronamespace='aep'::regnamespace AND left(p.proname,16)='duty_assignment_' "
        "ORDER BY 1,2"
    ).fetchall()
    result["functions"] = [(*row[:2], _digest(row[2]), *row[3:]) for row in functions]
    result["function_grants"] = connection.execute(
        "SELECT p.proname,oidvectortypes(p.proargtypes),CASE WHEN x.grantee=p.proowner THEN '$owner' "
        "WHEN x.grantee=%s::regrole THEN '$runtime' ELSE pg_get_userbyid(x.grantee) END,"
        "x.privilege_type,x.is_grantable FROM pg_proc p CROSS JOIN LATERAL "
        "aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) x "
        "WHERE p.pronamespace='aep'::regnamespace AND left(p.proname,16)='duty_assignment_' ORDER BY 1,2,3,4",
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
        raise ValueError("duty_assignment_schema")
    observed = canonical_json(_catalog(connection, runtime))
    if hashlib.sha256(observed).hexdigest() != EXPECTED_CATALOG_SHA256:
        raise ValueError("duty_assignment_schema")
