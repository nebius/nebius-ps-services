"""Canonical invocation custody DDL, called by ordinary application migration M68."""

import re

from psycopg import sql
from psycopg.pq import TransactionStatus

from ai_support.contracts import canonical_json


def _canonical_sql(*, include_digest):
    """Reconstruct this closed original only; no generic JSON interpreter."""
    positive = {("schema_version",), ("assignment_revision",)} | {
        (slot, "revision") for slot in ("root", "reviewer", "verifier")
    }
    nonnegative = {
        ("human", key)
        for key in (
            "provider_revision",
            "principal_authorization_revision",
            "tenant_authorization_revision",
            "project_authorization_revision",
        )
    }

    def scalar(path):
        value = sql.SQL("(record #> {}::text[])").format(sql.Literal(list(path)))
        if path in positive | nonnegative:
            pattern = "^(0|[1-9][0-9]*)$" if path in nonnegative else "^[1-9][0-9]*$"
            return sql.SQL(
                "(CASE WHEN jsonb_typeof({v})='number' THEN CASE WHEN {v}::text ~ {p} AND ({v}::text)::numeric<=9007199254740991 THEN {v}::text END END)"
            ).format(v=value, p=sql.Literal(pattern))
        maximum = 87384 if path == ("request_bytes", "data") else 512
        return sql.SQL(
            "(CASE WHEN jsonb_typeof({v})='string' AND length({v} #>> '{{}}') BETWEEN 1 AND {n} THEN {v}::text END)"
        ).format(v=value, n=sql.Literal(maximum))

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

    original = {
        key: scalar((key,))
        for key in (
            "schema_version",
            "kind",
            "invocation_id",
            "tenant_id",
            "application_project_id",
            "canonical_target",
            "request_sha256",
            "assignment_id",
            "assignment_revision",
            "assignment_original_sha256",
            "policy_publication_id",
            "policy_original_sha256",
            "server_contract_identity_sha256",
            "created_at",
            "expires_at",
        )
    }
    if include_digest:
        original["original_sha256"] = scalar(("original_sha256",))
    for slot in ("root", "reviewer", "verifier"):
        original[slot] = obj(
            {
                key: scalar((slot, key))
                for key in (
                    "agent_definition_id",
                    "revision",
                    "candidate_digest",
                    "author_principal_id",
                )
            }
        )
    original["request_bytes"] = obj(
        {key: scalar(("request_bytes", key)) for key in ("encoding", "sha256", "data")}
    )
    original["human"] = obj(
        {
            key: scalar(("human", key))
            for key in (
                "principal_id",
                "session_hash",
                "identity_provider_id",
                "provider_revision",
                "principal_authorization_revision",
                "tenant_authorization_revision",
                "project_authorization_revision",
                "recovery_generation",
                "original_session_expires_at",
                "identity_validated_at",
            )
        }
    )
    return obj(original)


def create_agent_invocation_schema(connection, runtime):
    """No seeds, migration registration, grant inference or runtime activation."""
    if (
        connection.info.transaction_status != TransactionStatus.INTRANS
        or type(runtime) is not str
        or re.fullmatch(r"[a-z][a-z0-9_]{0,62}", runtime) is None
    ):
        raise ValueError("Invocation DDL requires an owner transaction and fixed runtime role")
    connection.execute(r"""
        CREATE TABLE aep.agent_invocation_originals (
            tenant_id text NOT NULL CHECK(length(tenant_id) BETWEEN 1 AND 512),
            application_project_id text NOT NULL CHECK(length(application_project_id) BETWEEN 1 AND 512),
            invocation_id text NOT NULL CHECK(length(invocation_id) BETWEEN 1 AND 512),
            canonical_target text NOT NULL CHECK(length(canonical_target) BETWEEN 1 AND 512),
            original_bytes bytea NOT NULL CHECK(octet_length(original_bytes) BETWEEN 1 AND 65536),
            original_sha256 text NOT NULL CHECK(original_sha256 ~ '^[a-f0-9]{64}$'),
            record jsonb NOT NULL CHECK(jsonb_typeof(record)='object' AND record=convert_from(original_bytes,'UTF8')::jsonb),
            request_bytes bytea NOT NULL CHECK(octet_length(request_bytes) BETWEEN 1 AND 65536),
            created_at timestamptz NOT NULL,
            expires_at timestamptz NOT NULL CHECK(created_at<expires_at AND expires_at<=created_at+interval '120 seconds'),
            assignment_id text GENERATED ALWAYS AS (record->>'assignment_id') STORED NOT NULL,
            assignment_revision bigint GENERATED ALWAYS AS ((record->>'assignment_revision')::bigint) STORED NOT NULL,
            session_hash text GENERATED ALWAYS AS (record->'human'->>'session_hash') STORED NOT NULL,
            PRIMARY KEY(tenant_id,application_project_id,invocation_id),
            UNIQUE(tenant_id,application_project_id,invocation_id,canonical_target,original_sha256),
            FOREIGN KEY(tenant_id,application_project_id,canonical_target,assignment_id,assignment_revision)
                REFERENCES aep.duty_assignment_originals(tenant_id,application_project_id,root_agent_definition_id,assignment_id,assignment_revision),
            FOREIGN KEY(tenant_id,session_hash) REFERENCES aep.sessions(tenant_id,session_hash),
            CHECK((record->>'schema_version'='1' AND record->>'kind'='agent_activation_invocation') IS TRUE),
            CHECK((record->>'tenant_id'=tenant_id AND record->>'application_project_id'=application_project_id AND record->>'invocation_id'=invocation_id AND record->>'canonical_target'=canonical_target AND record->>'original_sha256'=original_sha256) IS TRUE),
            CHECK((record->'root'->>'agent_definition_id'=canonical_target) IS TRUE),
            CHECK((record->>'created_at'=to_char(created_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"') AND record->>'expires_at'=to_char(expires_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"')) IS TRUE),
            CHECK((record->'human'->>'original_session_expires_at'=to_char((record->'human'->>'original_session_expires_at')::timestamptz AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"')) IS TRUE),
            CHECK((record->'human'->>'identity_validated_at'=to_char((record->'human'->>'identity_validated_at')::timestamptz AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"')) IS TRUE),
            CHECK((expires_at<=(record->'human'->>'original_session_expires_at')::timestamptz AND (record->'human'->>'identity_validated_at')::timestamptz<=created_at) IS TRUE),
            CHECK((record->'request_bytes'->>'encoding'='base64' AND record->'request_bytes'->>'data'=replace(encode(request_bytes,'base64'),E'\n','') AND record->'request_bytes'->>'sha256'=encode(sha256(request_bytes),'hex') AND record->>'request_sha256'=encode(sha256(request_bytes),'hex')) IS TRUE),
            CHECK((request_bytes=convert_to('{"candidate_digest":'||(record->'root'->'candidate_digest')::text||',"expected_revision":'||(record->'root'->'revision')::text||'}','UTF8')) IS TRUE),
            CHECK((record->>'assignment_original_sha256' ~ '^[a-f0-9]{64}$' AND record->>'policy_original_sha256' ~ '^[a-f0-9]{64}$' AND record->>'server_contract_identity_sha256' ~ '^[a-f0-9]{64}$' AND record->'human'->>'session_hash' ~ '^[a-f0-9]{64}$') IS TRUE)
        );
        CREATE TABLE aep.agent_invocation_heads (
            tenant_id text NOT NULL,
            application_project_id text NOT NULL,
            invocation_id text NOT NULL,
            canonical_target text NOT NULL,
            original_sha256 text NOT NULL,
            revision bigint NOT NULL CHECK(revision IN (1,2)),
            state text NOT NULL CHECK(state IN ('pending','expired','canceled')),
            cancellation_generation bigint NOT NULL CHECK(cancellation_generation IN (0,1)),
            result_version_id text CHECK(result_version_id IS NULL),
            result_version_sha256 text CHECK(result_version_sha256 IS NULL),
            updated_at timestamptz NOT NULL,
            PRIMARY KEY(tenant_id,application_project_id,invocation_id),
            FOREIGN KEY(tenant_id,application_project_id,invocation_id,canonical_target,original_sha256)
                REFERENCES aep.agent_invocation_originals(tenant_id,application_project_id,invocation_id,canonical_target,original_sha256),
            CHECK((revision=1 AND state='pending' AND cancellation_generation=0) OR
                (revision=2 AND state='expired' AND cancellation_generation=0) OR
                (revision=2 AND state='canceled' AND cancellation_generation=1))
        );
        CREATE UNIQUE INDEX agent_invocation_one_pending ON aep.agent_invocation_heads(tenant_id,application_project_id,canonical_target) WHERE state='pending';
        CREATE FUNCTION aep.agent_invocation_original_guard() RETURNS trigger LANGUAGE plpgsql
        SET search_path=pg_catalog,aep AS $body$
        DECLARE authored jsonb; selected jsonb; definition aep.agent_definitions%ROWTYPE;
                assignment aep.duty_assignment_originals%ROWTYPE; policy aep.duty_policy_originals%ROWTYPE;
                session_row aep.sessions%ROWTYPE; person aep.principals%ROWTYPE;
                current_revision bigint; current_state text;
        BEGIN
            IF TG_OP<>'INSERT' THEN RAISE EXCEPTION 'immutable invocation original' USING ERRCODE='23514'; END IF;
            PERFORM 1 FROM aep.tenants WHERE tenant_id=NEW.tenant_id FOR SHARE;
            SELECT * INTO STRICT session_row FROM aep.sessions WHERE tenant_id=NEW.tenant_id AND session_hash=NEW.record->'human'->>'session_hash' FOR SHARE;
            PERFORM 1 FROM aep.identity_providers WHERE tenant_id=NEW.tenant_id AND identity_provider_id=session_row.identity_provider_id FOR SHARE;
            SELECT * INTO STRICT person FROM aep.principals WHERE tenant_id=NEW.tenant_id AND principal_id=session_row.principal_id FOR SHARE;
            PERFORM 1 FROM aep.access_projects WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id FOR SHARE;
            IF nullif(current_setting('aep.principal_id',true),'') IS DISTINCT FROM session_row.principal_id
                OR session_row.principal_id IS DISTINCT FROM NEW.record->'human'->>'principal_id'
                OR session_row.identity_provider_id IS DISTINCT FROM NEW.record->'human'->>'identity_provider_id'
                OR session_row.provider_revision::text IS DISTINCT FROM NEW.record->'human'->>'provider_revision'
                OR session_row.expires_at IS DISTINCT FROM (NEW.record->'human'->>'original_session_expires_at')::timestamptz
                OR session_row.validated_at IS DISTINCT FROM (NEW.record->'human'->>'identity_validated_at')::timestamptz
                OR session_row.authentication_metadata->>'recovery_generation' IS DISTINCT FROM NEW.record->'human'->>'recovery_generation'
                OR person.authorization_revision::text IS DISTINCT FROM NEW.record->'human'->>'principal_authorization_revision'
                OR session_row.revoked OR person.access_state<>'active' OR NEW.expires_at<=clock_timestamp() OR NEW.created_at>clock_timestamp()
                OR (SELECT authorization_revision::text FROM aep.tenants WHERE tenant_id=NEW.tenant_id) IS DISTINCT FROM NEW.record->'human'->>'tenant_authorization_revision'
                OR (SELECT record->>'authorization_revision' FROM aep.access_projects WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id) IS DISTINCT FROM NEW.record->'human'->>'project_authorization_revision' THEN
                RAISE EXCEPTION 'invalid invocation human original' USING ERRCODE='23514';
            END IF;
            FOR selected IN SELECT value FROM jsonb_each(NEW.record) WHERE key IN ('root','reviewer','verifier') ORDER BY convert_to(value->>'agent_definition_id','UTF8') LOOP
                PERFORM 1 FROM aep.agent_definition_heads WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id AND agent_definition_id=selected->>'agent_definition_id' FOR SHARE;
                IF NOT FOUND THEN RAISE EXCEPTION 'missing authored head' USING ERRCODE='23514'; END IF;
                SELECT * INTO STRICT definition FROM aep.agent_definitions WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id AND agent_definition_id=selected->>'agent_definition_id' AND revision=(selected->>'revision')::bigint;
                SELECT revision,state INTO STRICT current_revision,current_state FROM aep.agent_definition_heads WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id AND agent_definition_id=definition.agent_definition_id;
                IF current_revision<>definition.revision OR current_state='disabled' OR definition.candidate_digest IS DISTINCT FROM selected->>'candidate_digest' OR definition.created_by IS DISTINCT FROM selected->>'author_principal_id'
                    OR definition.settings->'helpers' IS DISTINCT FROM '[]'::jsonb
                    OR definition.settings->'scorer_selection' IS DISTINCT FROM 'null'::jsonb THEN
                    RAISE EXCEPTION 'stale invocation authored pin' USING ERRCODE='23514';
                END IF;
            END LOOP;
            PERFORM 1 FROM aep.duty_policy_heads WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id AND publication_id=NEW.record->>'policy_publication_id' AND state='published' AND head_revision=1 FOR SHARE;
            IF NOT FOUND THEN RAISE EXCEPTION 'current invocation policy required' USING ERRCODE='23514'; END IF;
            SELECT * INTO STRICT policy FROM aep.duty_policy_originals WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id AND publication_id=NEW.record->>'policy_publication_id' AND head_revision=1;
            PERFORM 1 FROM aep.duty_assignment_heads WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id AND root_agent_definition_id=NEW.canonical_target AND assignment_id=NEW.record->>'assignment_id' AND assignment_revision=(NEW.record->>'assignment_revision')::bigint FOR SHARE;
            IF NOT FOUND THEN RAISE EXCEPTION 'current invocation assignment required' USING ERRCODE='23514'; END IF;
            SELECT * INTO STRICT assignment FROM aep.duty_assignment_originals WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id AND root_agent_definition_id=NEW.canonical_target AND assignment_id=NEW.record->>'assignment_id' AND assignment_revision=(NEW.record->>'assignment_revision')::bigint;
            authored := assignment.record->'receipt';
            IF assignment.original_sha256 IS DISTINCT FROM NEW.record->>'assignment_original_sha256'
                OR policy.original_sha256 IS DISTINCT FROM NEW.record->>'policy_original_sha256'
                OR assignment.record->>'policy_original_sha256' IS DISTINCT FROM policy.original_sha256
                OR authored->>'policy_publication_id' IS DISTINCT FROM policy.publication_id
                OR authored->'root' IS DISTINCT FROM NEW.record->'root' OR authored->'reviewer' IS DISTINCT FROM NEW.record->'reviewer' OR authored->'verifier' IS DISTINCT FROM NEW.record->'verifier'
                OR assignment.record->>'recovery_generation' IS DISTINCT FROM NEW.record->'human'->>'recovery_generation'
                OR NEW.expires_at<=clock_timestamp()
                OR NEW.record->>'server_contract_identity_sha256' IS DISTINCT FROM encode(sha256(convert_to(
                    '{"api_schema_digest":'||(assignment.record->'server_contract_identity'->'api_schema_digest')::text||
                    ',"mandatory_duty_policy_sha256":'||(assignment.record->'server_contract_identity'->'mandatory_duty_policy_sha256')::text||
                    ',"release_id":'||(assignment.record->'server_contract_identity'->'release_id')::text||
                    ',"runtime_event_schema_digest":'||(assignment.record->'server_contract_identity'->'runtime_event_schema_digest')::text||
                    ',"ui_contract_digest":'||(assignment.record->'server_contract_identity'->'ui_contract_digest')::text||'}','UTF8')),'hex')
                OR authored->'root'->>'author_principal_id'=authored->>'publisher_principal_id' THEN
                RAISE EXCEPTION 'invocation predecessor mismatch' USING ERRCODE='23514';
            END IF;
            RETURN NEW;
        END $body$;
        CREATE TRIGGER agent_invocation_original_immutable BEFORE INSERT OR UPDATE OR DELETE ON aep.agent_invocation_originals FOR EACH ROW EXECUTE FUNCTION aep.agent_invocation_original_guard();
        CREATE FUNCTION aep.agent_invocation_head_guard() RETURNS trigger LANGUAGE plpgsql
        SET search_path=pg_catalog,aep AS $body$
        DECLARE original aep.agent_invocation_originals%ROWTYPE;
        BEGIN
            IF TG_OP='DELETE' THEN RAISE EXCEPTION 'immutable invocation custody' USING ERRCODE='23514'; END IF;
            SELECT * INTO STRICT original FROM aep.agent_invocation_originals WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id AND invocation_id=NEW.invocation_id;
            IF TG_OP='INSERT' THEN
                IF NEW.revision<>1 OR NEW.state<>'pending' OR NEW.updated_at<>original.created_at THEN
                    RAISE EXCEPTION 'initial invocation must be pending' USING ERRCODE='23514'; END IF;
            ELSE
                IF OLD.state<>'pending' OR OLD.revision<>1 OR NEW.revision<>2 OR NEW.state NOT IN ('expired','canceled')
                    OR (NEW.tenant_id,NEW.application_project_id,NEW.invocation_id,NEW.canonical_target,NEW.original_sha256) IS DISTINCT FROM (OLD.tenant_id,OLD.application_project_id,OLD.invocation_id,OLD.canonical_target,OLD.original_sha256)
                    OR NEW.updated_at<OLD.updated_at OR NEW.updated_at>clock_timestamp() THEN
                    RAISE EXCEPTION 'immutable terminal invocation' USING ERRCODE='23514'; END IF;
                IF NEW.state='expired' AND (original.expires_at>clock_timestamp() OR NEW.updated_at<original.expires_at) THEN
                    RAISE EXCEPTION 'invocation is not due' USING ERRCODE='23514'; END IF;
                IF NEW.state='canceled' AND NOT EXISTS(SELECT 1 FROM aep.agent_definition_heads h WHERE h.tenant_id=NEW.tenant_id AND h.application_project_id=NEW.application_project_id AND h.state='disabled' AND h.agent_definition_id IN (original.record->'root'->>'agent_definition_id',original.record->'reviewer'->>'agent_definition_id',original.record->'verifier'->>'agent_definition_id')) THEN
                    RAISE EXCEPTION 'cancellation requires disabled authored definition' USING ERRCODE='23514'; END IF;
            END IF;
            RETURN NEW;
        END $body$;
        CREATE TRIGGER agent_invocation_head_terminal BEFORE INSERT OR UPDATE OR DELETE ON aep.agent_invocation_heads FOR EACH ROW EXECUTE FUNCTION aep.agent_invocation_head_guard();
        CREATE FUNCTION aep.agent_invocation_final_guard() RETURNS trigger LANGUAGE plpgsql
        SET search_path=pg_catalog,aep AS $body$
        DECLARE original aep.agent_invocation_originals%ROWTYPE; receipt jsonb;
        BEGIN
            SELECT * INTO STRICT original FROM aep.agent_invocation_originals WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id AND invocation_id=NEW.invocation_id;
            receipt := jsonb_build_object('schema_version',1,'invocation_id',original.invocation_id,'agent_definition_id',original.canonical_target,'revision',original.record->'root'->'revision','candidate_digest',original.record->'root'->'candidate_digest','state','pending','expires_at',original.record->'expires_at');
            IF NOT EXISTS(SELECT 1 FROM aep.agent_invocation_heads WHERE tenant_id=original.tenant_id AND application_project_id=original.application_project_id AND invocation_id=original.invocation_id AND original_sha256=original.original_sha256)
                OR NOT EXISTS(SELECT 1 FROM aep.idempotency_requests WHERE tenant_id=original.tenant_id AND principal_id=original.record->'human'->>'principal_id' AND operation='activate_project_agent' AND status=202 AND response=receipt) THEN
                RAISE EXCEPTION 'invocation original head and admission must commit together' USING ERRCODE='23514'; END IF;
            RETURN NULL;
        END $body$;
        CREATE CONSTRAINT TRIGGER agent_invocation_original_final_head AFTER INSERT ON aep.agent_invocation_originals DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION aep.agent_invocation_final_guard();
        CREATE CONSTRAINT TRIGGER agent_invocation_head_final_original AFTER INSERT OR UPDATE ON aep.agent_invocation_heads DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION aep.agent_invocation_final_guard();
        CREATE FUNCTION aep.agent_invocation_disabled_guard() RETURNS trigger LANGUAGE plpgsql
        SET search_path=pg_catalog,aep AS $body$
        BEGIN
            IF NEW.state='disabled' AND EXISTS(SELECT 1 FROM aep.agent_invocation_heads h JOIN aep.agent_invocation_originals o USING(tenant_id,application_project_id,invocation_id)
                WHERE h.tenant_id=NEW.tenant_id AND h.application_project_id=NEW.application_project_id AND h.state='pending'
                AND NEW.agent_definition_id IN (o.record->'root'->>'agent_definition_id',o.record->'reviewer'->>'agent_definition_id',o.record->'verifier'->>'agent_definition_id')) THEN
                RAISE EXCEPTION 'disablement must cancel pending invocations' USING ERRCODE='23514'; END IF;
            RETURN NULL;
        END $body$;
        CREATE CONSTRAINT TRIGGER agent_invocation_disabled_final AFTER UPDATE ON aep.agent_definition_heads DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION aep.agent_invocation_disabled_guard();
        REVOKE ALL ON FUNCTION aep.agent_invocation_original_guard() FROM PUBLIC;
        REVOKE ALL ON FUNCTION aep.agent_invocation_head_guard() FROM PUBLIC;
        REVOKE ALL ON FUNCTION aep.agent_invocation_final_guard() FROM PUBLIC;
        REVOKE ALL ON FUNCTION aep.agent_invocation_disabled_guard() FROM PUBLIC;
    """)
    connection.execute(
        sql.SQL(
            "ALTER TABLE aep.agent_invocation_originals ADD CONSTRAINT agent_invocation_canonical CHECK((original_bytes=convert_to({},'UTF8')) IS TRUE), ADD CONSTRAINT agent_invocation_digest CHECK((original_sha256=encode(sha256(convert_to({},'UTF8')),'hex')) IS TRUE)"
        ).format(_canonical_sql(include_digest=True), _canonical_sql(include_digest=False))
    )
    for name in ("agent_invocation_originals", "agent_invocation_heads"):
        table = sql.Identifier("aep", name)
        connection.execute(sql.SQL("REVOKE ALL ON {} FROM PUBLIC").format(table))
        connection.execute(sql.SQL("ALTER TABLE {} ENABLE ROW LEVEL SECURITY").format(table))
        connection.execute(sql.SQL("ALTER TABLE {} FORCE ROW LEVEL SECURITY").format(table))
        scope = sql.SQL(
            "tenant_id=nullif(current_setting('aep.tenant_id',true),'') AND application_project_id=nullif(current_setting('aep.project_id',true),'')"
        )
        connection.execute(
            sql.SQL("CREATE POLICY scoped ON {} USING ({}) WITH CHECK ({})").format(
                table, scope, scope
            )
        )
        connection.execute(
            sql.SQL("GRANT SELECT,INSERT ON {} TO {}").format(table, sql.Identifier(runtime))
        )
    connection.execute(
        sql.SQL(
            "GRANT UPDATE(revision,state,cancellation_generation,updated_at) ON aep.agent_invocation_heads TO {}"
        ).format(sql.Identifier(runtime))
    )
