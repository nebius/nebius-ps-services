"""Migration 25: private platform identities, reservations and denial outbox."""

from psycopg import sql


def migrate_local_operators(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=25").format(ledger)
    ).fetchone():
        return
    if not connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=24").format(ledger)
    ).fetchone():
        raise ValueError("Native profiles migration 24 must precede local operators")
    scope = "deployment_id text NOT NULL CHECK(length(deployment_id) BETWEEN 1 AND 512), environment_id text NOT NULL CHECK(length(environment_id) BETWEEN 1 AND 512)"
    parent = ", FOREIGN KEY(deployment_id,environment_id) REFERENCES aep.local_platforms(deployment_id,environment_id)"
    connection.execute(
        "CREATE TABLE aep.local_platforms ("
        + scope
        + """,
        recovery_generation text NOT NULL CHECK(length(recovery_generation) BETWEEN 1 AND 512),
        completed_enrollment boolean NOT NULL DEFAULT false,
        epoch bigint NOT NULL DEFAULT 0 CHECK(epoch BETWEEN 0 AND 9007199254740991),
        sequence bigint NOT NULL DEFAULT 0 CHECK(sequence BETWEEN 0 AND 9007199254740991),
        head_sha256 text NOT NULL CHECK(head_sha256 ~ '^[a-f0-9]{64}$'),
        PRIMARY KEY(deployment_id,environment_id))"""
    )
    definitions = {
        "local_operators": """operator_id text NOT NULL, username text NOT NULL CHECK(length(username) BETWEEN 1 AND 512),
            revision bigint NOT NULL CHECK(revision BETWEEN 1 AND 9007199254740991),
            enabled boolean NOT NULL DEFAULT false, active_enrollment text,
            PRIMARY KEY(deployment_id,environment_id,operator_id), UNIQUE(deployment_id,environment_id,username)""",
        "local_enrollments": """enrollment_id text NOT NULL, operator_id text NOT NULL,
            kind text NOT NULL CHECK(kind IN ('initial','additional','replacement')),
            expected_revision bigint NOT NULL CHECK(expected_revision BETWEEN 1 AND 9007199254740991),
            state text NOT NULL CHECK(state IN ('prepared','unknown','custodied','confirmed','abandoned')),
            recovery_generation text NOT NULL, created_at timestamptz NOT NULL, expires_at timestamptz NOT NULL,
            bootstrap_id text, bootstrap_uid text, grant_sha256 text,
            password_phc text, recovery_verifiers jsonb, consumed_slots integer[] NOT NULL DEFAULT '{}',
            last_counter bigint NOT NULL DEFAULT -1 CHECK(last_counter>=-1),
            nonce_sha256 text, seed_hmac text, secret_name text NOT NULL, secret_uid text,
            custody_binding text NOT NULL, disclosure_claimed boolean NOT NULL DEFAULT false,
            profile_sha256 text NOT NULL CHECK(profile_sha256 ~ '^[a-f0-9]{64}$'),
            CHECK(created_at<expires_at AND expires_at<=created_at+interval '300 seconds'),
            CHECK(((bootstrap_id IS NULL AND bootstrap_uid IS NULL AND grant_sha256 IS NULL) OR
                  (bootstrap_id IS NOT NULL AND bootstrap_uid IS NOT NULL AND grant_sha256 ~ '^[a-f0-9]{64}$')) IS TRUE),
            CHECK(recovery_verifiers IS NULL OR (jsonb_typeof(recovery_verifiers)='array' AND jsonb_array_length(recovery_verifiers)=10)),
            CHECK(cardinality(consumed_slots)<=10),
            CHECK(state NOT IN ('custodied','confirmed') OR secret_uid IS NOT NULL),
            CHECK(NOT disclosure_claimed OR state IN ('custodied','confirmed','abandoned')),
            PRIMARY KEY(deployment_id,environment_id,enrollment_id),
            UNIQUE(deployment_id,environment_id,bootstrap_id), UNIQUE(deployment_id,environment_id,bootstrap_uid),
            UNIQUE(deployment_id,environment_id,grant_sha256),
            FOREIGN KEY(deployment_id,environment_id,operator_id) REFERENCES aep.local_operators(deployment_id,environment_id,operator_id)""",
        "local_challenges": """challenge_id text NOT NULL, browser_hash text NOT NULL, account_key text NOT NULL,
            operator_id text, account_revision bigint, enrollment_id text, prior_session_hash text,
            purpose text NOT NULL CHECK(purpose IN ('login','sensitive')),
            stage text NOT NULL CHECK(stage IN ('password','mfa','complete','recovery_only')),
            recovery_generation text NOT NULL, created_at timestamptz NOT NULL, expires_at timestamptz NOT NULL,
            password_at timestamptz,
            CHECK(created_at<expires_at AND expires_at<=created_at+interval '300 seconds'),
            PRIMARY KEY(deployment_id,environment_id,challenge_id)""",
        "local_buckets": """bucket_key text NOT NULL, kind text NOT NULL CHECK(kind IN ('account','ip')),
            expires_at timestamptz NOT NULL, PRIMARY KEY(deployment_id,environment_id,bucket_key)""",
        "local_attempts": """attempt_id text NOT NULL, transaction_id text NOT NULL,
            account_key text NOT NULL, ip_key text, kind text NOT NULL CHECK(kind IN ('password','mfa','recovery','confirm')),
            status text NOT NULL CHECK(status IN ('pending','failed','succeeded')),
            created_at timestamptz NOT NULL, PRIMARY KEY(deployment_id,environment_id,attempt_id)""",
        "local_sessions": """session_hash text NOT NULL, operator_id text NOT NULL, enrollment_id text NOT NULL,
            account_revision bigint NOT NULL, recovery_generation text NOT NULL,
            authority text NOT NULL CHECK(authority IN ('authenticated','recovery_only')),
            created_at timestamptz NOT NULL, expires_at timestamptz NOT NULL, idle_expires_at timestamptz NOT NULL,
            password_at timestamptz, totp_at timestamptz, sensitive_until timestamptz,
            revoked boolean NOT NULL DEFAULT false,
            CHECK(created_at<expires_at AND expires_at<=created_at+interval '3600 seconds'),
            CHECK(idle_expires_at<=expires_at),
            CHECK(authority<>'recovery_only' OR (totp_at IS NULL AND sensitive_until IS NULL)),
            PRIMARY KEY(deployment_id,environment_id,session_hash),
            FOREIGN KEY(deployment_id,environment_id,operator_id) REFERENCES aep.local_operators(deployment_id,environment_id,operator_id),
            FOREIGN KEY(deployment_id,environment_id,enrollment_id) REFERENCES aep.local_enrollments(deployment_id,environment_id,enrollment_id)""",
        "local_audit": """sequence bigint NOT NULL CHECK(sequence BETWEEN 1 AND 9007199254740991),
            previous_sha256 text NOT NULL CHECK(previous_sha256 ~ '^[a-f0-9]{64}$'),
            event_sha256 text NOT NULL CHECK(event_sha256 ~ '^[a-f0-9]{64}$'),
            record jsonb NOT NULL CHECK(jsonb_typeof(record)='object' AND octet_length(record::text)<=4096),
            PRIMARY KEY(deployment_id,environment_id,sequence),
            UNIQUE(deployment_id,environment_id,sequence,event_sha256)""",
        "local_outbox": """sequence bigint NOT NULL, event_sha256 text NOT NULL,
            external_acknowledgment text NOT NULL DEFAULT 'pending' CHECK(external_acknowledgment='pending'),
            PRIMARY KEY(deployment_id,environment_id,sequence),
            FOREIGN KEY(deployment_id,environment_id,sequence,event_sha256) REFERENCES aep.local_audit(deployment_id,environment_id,sequence,event_sha256)""",
        "local_denials": """sequence bigint NOT NULL, event_sha256 text NOT NULL,
            PRIMARY KEY(deployment_id,environment_id,sequence),
            FOREIGN KEY(deployment_id,environment_id,sequence,event_sha256) REFERENCES aep.local_audit(deployment_id,environment_id,sequence,event_sha256),
            FOREIGN KEY(deployment_id,environment_id,sequence) REFERENCES aep.local_outbox(deployment_id,environment_id,sequence)""",
    }
    for name, definition in definitions.items():
        connection.execute(
            sql.SQL("CREATE TABLE {} ({})").format(
                sql.Identifier("aep", name), sql.SQL(scope + "," + definition + parent)
            )
        )
    connection.execute("""ALTER TABLE aep.local_operators ADD FOREIGN KEY(deployment_id,environment_id,active_enrollment)
        REFERENCES aep.local_enrollments(deployment_id,environment_id,enrollment_id)""")
    connection.execute("""CREATE UNIQUE INDEX local_one_pending_enrollment ON aep.local_enrollments(deployment_id,environment_id,operator_id)
        WHERE state NOT IN ('confirmed','abandoned')""")
    connection.execute(
        """CREATE INDEX local_attempt_capacity ON aep.local_attempts(deployment_id,environment_id,status,created_at)"""
    )
    connection.execute("""CREATE FUNCTION aep.local_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'Immutable platform evidence'; END $$""")
    connection.execute("""CREATE FUNCTION aep.local_anchor_guard() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF TG_OP='DELETE' OR NEW.deployment_id<>OLD.deployment_id OR NEW.environment_id<>OLD.environment_id
             OR NEW.recovery_generation<>OLD.recovery_generation OR (OLD.completed_enrollment AND NOT NEW.completed_enrollment)
             OR NEW.epoch<OLD.epoch OR NEW.sequence<OLD.sequence THEN
            RAISE EXCEPTION 'Immutable platform anchor';
          END IF;
          RETURN NEW;
        END $$""")
    connection.execute("""CREATE TRIGGER guarded BEFORE UPDATE OR DELETE ON aep.local_platforms
        FOR EACH ROW EXECUTE FUNCTION aep.local_anchor_guard()""")
    for name in ("local_audit", "local_outbox", "local_denials"):
        connection.execute(
            sql.SQL(
                "CREATE TRIGGER immutable BEFORE UPDATE OR DELETE ON {} FOR EACH ROW EXECUTE FUNCTION aep.local_immutable()"
            ).format(sql.Identifier("aep", name))
        )
    for name in ("local_platforms", *definitions):
        table = sql.Identifier("aep", name)
        # This first private owner uses checked operator/migration authority only.
        # No public runtime role can read or mutate password verifiers or sessions.
        connection.execute(
            sql.SQL("REVOKE ALL ON {} FROM PUBLIC, {}").format(table, sql.Identifier(runtime))
        )
    for function in ("local_immutable", "local_anchor_guard"):
        connection.execute(
            sql.SQL("REVOKE ALL ON FUNCTION {}() FROM PUBLIC").format(
                sql.Identifier("aep", function)
            )
        )
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES (25)").format(ledger))
