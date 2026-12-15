"""Canonical empty policy DDL used by M64; schema creation grants no approval."""

from psycopg import sql

from ai_support.agents.duty_policy import load_duty_policy
from ai_support.contracts import canonical_json


def _original_canonical_sql():
    """SQL for this closed original only; no arbitrary JSON traversal or floats.

    All field names are fixed ASCII. SQL constraints admit only strings and
    exact safe integers at the leaves, whose PostgreSQL JSON scalar spelling
    matches the existing Python canonicalizer. Object delimiters and key order
    are fixed here instead of using PostgreSQL's spaced JSONB object rendering.
    """
    nested = {
        "receipt": (
            "publication_id",
            "tenant_id",
            "application_project_id",
            "policy_id",
            "policy_revision",
            "policy_sha256",
            "head_revision",
            "state_at_commit",
            "publisher_principal_id",
            "recorded_at",
        ),
        "server_contract_identity": (
            "release_id",
            "api_schema_digest",
            "runtime_event_schema_digest",
            "ui_contract_digest",
            "mandatory_duty_policy_sha256",
        ),
        "session_original": (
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
        ),
    }
    integer_minimums = {
        ("schema_version",): 1,
        ("tenant_authorization_revision",): 0,
        ("project_authorization_revision",): 0,
        ("receipt", "policy_revision"): 1,
        ("receipt", "head_revision"): 1,
        ("session_original", "provider_revision"): 0,
        ("session_original", "authorization_revision"): 0,
    }

    def scalar(path):
        value = sql.SQL("(record #> {}::text[])").format(sql.Literal(list(path)))
        if path in integer_minimums:
            pattern = "^(0|[1-9][0-9]*)$" if integer_minimums[path] == 0 else "^[1-9][0-9]*$"
            return sql.SQL(
                "(CASE WHEN jsonb_typeof({value})='number' THEN CASE "
                "WHEN {value}::text ~ {pattern} "
                "AND ({value}::text)::numeric<=9007199254740991 "
                "THEN {value}::text END END)"
            ).format(value=value, pattern=sql.Literal(pattern))
        return sql.SQL("(CASE WHEN jsonb_typeof({value})='string' THEN {value}::text END)").format(
            value=value
        )

    def closed_object(members):
        fragments = [sql.Literal("{")]
        for index, key in enumerate(sorted(members)):
            fragments.extend(
                (
                    sql.Literal(("," if index else "") + canonical_json(key).decode() + ":"),
                    members[key],
                )
            )
        fragments.append(sql.Literal("}"))
        return sql.SQL("({})").format(sql.SQL(" || ").join(fragments))

    members = {
        name: scalar((name,))
        for name in (
            "schema_version",
            "policy_raw_sha256",
            "catalog_raw_sha256",
            "catalog_canonical_sha256",
            "recovery_generation",
            "tenant_authorization_revision",
            "project_authorization_revision",
        )
    }
    members.update(
        {
            name: closed_object({key: scalar((name, key)) for key in keys})
            for name, keys in nested.items()
        }
    )
    return closed_object(members)


def create_duty_policy_schema(connection, runtime):
    """Apply once under the application schema owner in an enclosing transaction.

    The supported fixture and ordinary migration 64 share this body.
    It creates empty structures only and never commits or seeds policy approval.
    """
    connection.execute("""
        CREATE TABLE aep.duty_policy_originals (
            tenant_id text NOT NULL CHECK (length(tenant_id) BETWEEN 1 AND 512),
            application_project_id text NOT NULL CHECK (length(application_project_id) BETWEEN 1 AND 512),
            policy_id text NOT NULL CHECK (policy_id='mandatory-duty-assignment-v1'),
            publication_id text NOT NULL CHECK (length(publication_id) BETWEEN 1 AND 512),
            head_revision bigint NOT NULL CHECK (head_revision IN (1,2)),
            publication_revision bigint NOT NULL DEFAULT 1 CHECK (publication_revision=1),
            state text NOT NULL CHECK ((head_revision=1 AND state='published') OR (head_revision=2 AND state='withdrawn')),
            publisher_principal_id text NOT NULL CHECK (length(publisher_principal_id) BETWEEN 1 AND 512),
            session_hash text NOT NULL CHECK (session_hash ~ '^[a-f0-9]{64}$'),
            policy_bytes bytea NOT NULL CHECK (octet_length(policy_bytes) BETWEEN 1 AND 16384),
            policy_sha256 text NOT NULL CHECK (policy_sha256=encode(sha256(policy_bytes),'hex')),
            original_bytes bytea NOT NULL CHECK (octet_length(original_bytes) BETWEEN 1 AND 65536),
            original_sha256 text NOT NULL CHECK (original_sha256=encode(sha256(original_bytes),'hex')),
            record jsonb NOT NULL CHECK (jsonb_typeof(record)='object' AND record=convert_from(original_bytes,'UTF8')::jsonb),
            recorded_at timestamptz NOT NULL,
            PRIMARY KEY(tenant_id,application_project_id,publication_id,head_revision),
            UNIQUE(tenant_id,application_project_id,policy_id,head_revision),
            UNIQUE(tenant_id,application_project_id,policy_id,publication_id,head_revision,state),
            FOREIGN KEY(tenant_id,application_project_id) REFERENCES aep.access_projects(tenant_id,application_project_id),
            FOREIGN KEY(tenant_id,publisher_principal_id) REFERENCES aep.principals(tenant_id,principal_id),
            FOREIGN KEY(tenant_id,session_hash) REFERENCES aep.sessions(tenant_id,session_hash),
            FOREIGN KEY(tenant_id,application_project_id,publication_id,publication_revision)
                REFERENCES aep.duty_policy_originals(tenant_id,application_project_id,publication_id,head_revision),
            CHECK (record->>'schema_version'='1' AND jsonb_typeof(record->'schema_version')='number'),
            CHECK (record->'receipt'->>'tenant_id'=tenant_id AND record->'receipt'->>'application_project_id'=application_project_id),
            CHECK (record->'receipt'->>'publication_id'=publication_id AND record->'receipt'->>'policy_id'=policy_id),
            CHECK (record->'receipt'->>'policy_revision'='1' AND record->'receipt'->>'policy_sha256'=policy_sha256),
            CHECK (record->'receipt'->>'head_revision'=head_revision::text AND record->'receipt'->>'state_at_commit'=state),
            CHECK (record->'receipt'->>'publisher_principal_id'=publisher_principal_id),
            CHECK ((record->'receipt'->>'recorded_at')::timestamptz=recorded_at),
            CHECK (record->'session_original'->>'session_id'=session_hash AND record->'session_original'->>'principal_id'=publisher_principal_id),
            CHECK (record->'session_original'->>'tenant_id'=tenant_id),
            CHECK (record->>'policy_raw_sha256' ~ '^[a-f0-9]{64}$' AND record->>'catalog_raw_sha256' ~ '^[a-f0-9]{64}$' AND record->>'catalog_canonical_sha256' ~ '^[a-f0-9]{64}$'),
            CHECK (record->'server_contract_identity'->>'mandatory_duty_policy_sha256'=policy_sha256),
            CHECK (record->'session_original'->>'recovery_generation'=record->>'recovery_generation')
        );
        CREATE TABLE aep.duty_policy_heads (
            tenant_id text NOT NULL,
            application_project_id text NOT NULL,
            policy_id text NOT NULL CHECK (policy_id='mandatory-duty-assignment-v1'),
            publication_id text NOT NULL,
            head_revision bigint NOT NULL CHECK (head_revision IN (1,2)),
            state text NOT NULL CHECK ((head_revision=1 AND state='published') OR (head_revision=2 AND state='withdrawn')),
            PRIMARY KEY(tenant_id,application_project_id,policy_id),
            FOREIGN KEY(tenant_id,application_project_id,policy_id,publication_id,head_revision,state)
                REFERENCES aep.duty_policy_originals(tenant_id,application_project_id,policy_id,publication_id,head_revision,state)
        );
        CREATE FUNCTION aep.duty_policy_original_guard() RETURNS trigger LANGUAGE plpgsql
        SET search_path=pg_catalog,aep AS $body$
        DECLARE original aep.duty_policy_originals%ROWTYPE;
        BEGIN
            IF TG_OP<>'INSERT' THEN
                RAISE EXCEPTION 'immutable duty policy original' USING ERRCODE='23514';
            END IF;
            IF NEW.record ?& ARRAY['schema_version','receipt','policy_raw_sha256','catalog_raw_sha256',
                'catalog_canonical_sha256','server_contract_identity','session_original','recovery_generation',
                'tenant_authorization_revision','project_authorization_revision'] IS NOT TRUE
                OR (SELECT count(*) FROM jsonb_object_keys(NEW.record))<>10 THEN
                RAISE EXCEPTION 'invalid duty policy original' USING ERRCODE='23514';
            END IF;
            IF jsonb_typeof(NEW.record->'receipt') IS DISTINCT FROM 'object'
                OR NEW.record->'receipt' ?& ARRAY['publication_id','tenant_id','application_project_id','policy_id',
                'policy_revision','policy_sha256','head_revision','state_at_commit','publisher_principal_id','recorded_at'] IS NOT TRUE
                OR (SELECT count(*) FROM jsonb_object_keys(NEW.record->'receipt'))<>10
                OR EXISTS(SELECT 1 FROM jsonb_each(NEW.record->'receipt') p
                    WHERE jsonb_typeof(p.value) IS DISTINCT FROM CASE WHEN p.key IN ('policy_revision','head_revision') THEN 'number' ELSE 'string' END)
                OR NEW.record->'server_contract_identity' ?& ARRAY['release_id','api_schema_digest','runtime_event_schema_digest','ui_contract_digest','mandatory_duty_policy_sha256'] IS NOT TRUE
                OR (SELECT count(*) FROM jsonb_object_keys(NEW.record->'server_contract_identity'))<>5
                OR EXISTS(SELECT 1 FROM jsonb_each(NEW.record->'server_contract_identity') p WHERE jsonb_typeof(p.value)<>'string')
                OR NEW.record->'session_original' ?& ARRAY['tenant_id','principal_id','session_id','provider_id','provider_revision','authorization_revision','recovery_generation','issuer','subject','expires_at'] IS NOT TRUE
                OR (SELECT count(*) FROM jsonb_object_keys(NEW.record->'session_original'))<>10
                OR EXISTS(SELECT 1 FROM jsonb_each(NEW.record->'session_original') p
                    WHERE jsonb_typeof(p.value) IS DISTINCT FROM CASE WHEN p.key IN ('provider_revision','authorization_revision') THEN 'number' ELSE 'string' END)
                OR (NEW.record->>'policy_raw_sha256' ~ '^[a-f0-9]{64}$') IS NOT TRUE
                OR (NEW.record->>'catalog_raw_sha256' ~ '^[a-f0-9]{64}$') IS NOT TRUE
                OR (NEW.record->>'catalog_canonical_sha256' ~ '^[a-f0-9]{64}$') IS NOT TRUE
                OR jsonb_typeof(NEW.record->'recovery_generation') IS DISTINCT FROM 'string'
                OR length(NEW.record->>'recovery_generation') NOT BETWEEN 1 AND 512
                OR (NEW.record->>'tenant_authorization_revision' ~ '^(0|[1-9][0-9]*)$') IS NOT TRUE
                OR (NEW.record->>'project_authorization_revision' ~ '^(0|[1-9][0-9]*)$') IS NOT TRUE
                OR (NEW.record->>'tenant_authorization_revision')::numeric>9007199254740991
                OR (NEW.record->>'project_authorization_revision')::numeric>9007199254740991 THEN
                RAISE EXCEPTION 'invalid duty policy fields' USING ERRCODE='23514';
            END IF;
            IF NEW.head_revision=2 THEN
                SELECT * INTO STRICT original FROM aep.duty_policy_originals
                    WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id
                    AND publication_id=NEW.publication_id AND head_revision=1;
                IF NEW.policy_bytes<>original.policy_bytes OR NEW.policy_sha256<>original.policy_sha256
                    OR NEW.record->>'policy_raw_sha256'<>original.record->>'policy_raw_sha256'
                    OR NEW.record->>'catalog_raw_sha256'<>original.record->>'catalog_raw_sha256'
                    OR NEW.record->>'catalog_canonical_sha256'<>original.record->>'catalog_canonical_sha256'
                    OR NEW.record->'server_contract_identity'<>original.record->'server_contract_identity'
                    OR NEW.record->>'recovery_generation'<>original.record->>'recovery_generation' THEN
                    RAISE EXCEPTION 'duty policy correspondence changed' USING ERRCODE='23514';
                END IF;
                PERFORM 1 FROM aep.duty_policy_heads WHERE tenant_id=NEW.tenant_id
                    AND application_project_id=NEW.application_project_id AND policy_id=NEW.policy_id
                    AND publication_id=NEW.publication_id AND head_revision=1 AND state='published' FOR UPDATE;
                IF NOT FOUND THEN
                    RAISE EXCEPTION 'duty policy withdrawal requires publication' USING ERRCODE='23514';
                END IF;
            END IF;
            RETURN NEW;
        END $body$;
        CREATE TRIGGER duty_policy_original_immutable BEFORE INSERT OR UPDATE OR DELETE ON aep.duty_policy_originals
            FOR EACH ROW EXECUTE FUNCTION aep.duty_policy_original_guard();
        CREATE FUNCTION aep.duty_policy_head_guard() RETURNS trigger LANGUAGE plpgsql
        SET search_path=pg_catalog,aep AS $body$
        BEGIN
            IF TG_OP='DELETE' OR (TG_OP='INSERT' AND NEW.head_revision<>1) THEN
                RAISE EXCEPTION 'invalid duty policy head' USING ERRCODE='23514';
            END IF;
            IF TG_OP='UPDATE' AND (OLD.head_revision<>1 OR NEW.head_revision<>2
                OR (NEW.tenant_id,NEW.application_project_id,NEW.policy_id,NEW.publication_id)
                   IS DISTINCT FROM (OLD.tenant_id,OLD.application_project_id,OLD.policy_id,OLD.publication_id)) THEN
                RAISE EXCEPTION 'terminal duty policy head' USING ERRCODE='23514';
            END IF;
            RETURN NEW;
        END $body$;
        CREATE TRIGGER duty_policy_head_monotonic BEFORE INSERT OR UPDATE OR DELETE ON aep.duty_policy_heads
            FOR EACH ROW EXECUTE FUNCTION aep.duty_policy_head_guard();
        CREATE FUNCTION aep.duty_policy_final_head_guard() RETURNS trigger LANGUAGE plpgsql
        SET search_path=pg_catalog,aep AS $body$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM aep.duty_policy_heads h
                JOIN aep.duty_policy_originals o
                    ON (h.tenant_id,h.application_project_id,h.policy_id,h.publication_id,h.head_revision,h.state)
                     = (o.tenant_id,o.application_project_id,o.policy_id,o.publication_id,o.head_revision,o.state)
                WHERE h.tenant_id=NEW.tenant_id AND h.application_project_id=NEW.application_project_id
                    AND h.policy_id=NEW.policy_id AND h.publication_id=NEW.publication_id
                    AND h.head_revision=(SELECT max(latest.head_revision) FROM aep.duty_policy_originals latest
                        WHERE latest.tenant_id=NEW.tenant_id AND latest.application_project_id=NEW.application_project_id
                            AND latest.policy_id=NEW.policy_id)
            ) THEN
                RAISE EXCEPTION 'duty policy original and final head differ' USING ERRCODE='23514';
            END IF;
            RETURN NULL;
        END $body$;
        CREATE CONSTRAINT TRIGGER duty_policy_original_final_head AFTER INSERT ON aep.duty_policy_originals
            DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION aep.duty_policy_final_head_guard();
        CREATE CONSTRAINT TRIGGER duty_policy_head_final_original AFTER INSERT OR UPDATE ON aep.duty_policy_heads
            DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION aep.duty_policy_final_head_guard();
        REVOKE ALL ON FUNCTION aep.duty_policy_original_guard() FROM PUBLIC;
        REVOKE ALL ON FUNCTION aep.duty_policy_head_guard() FROM PUBLIC;
        REVOKE ALL ON FUNCTION aep.duty_policy_final_head_guard() FROM PUBLIC;
    """)
    connection.execute(
        sql.SQL(
            "ALTER TABLE aep.duty_policy_originals ADD CONSTRAINT duty_policy_original_canonical "
            "CHECK ((original_bytes=convert_to({},'UTF8')) IS TRUE)"
        ).format(_original_canonical_sql())
    )
    connection.execute(
        sql.SQL(
            "ALTER TABLE aep.duty_policy_originals ADD CONSTRAINT duty_policy_definition_pin CHECK (policy_sha256={})"
        ).format(sql.Literal(load_duty_policy().canonical_sha256))
    )
    for name in ("duty_policy_originals", "duty_policy_heads"):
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
        sql.SQL("GRANT UPDATE(head_revision,state) ON aep.duty_policy_heads TO {}").format(
            sql.Identifier(runtime)
        )
    )
