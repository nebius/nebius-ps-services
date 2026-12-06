"""Migration 27: inert Case admission and read-only predecessor authority."""

from psycopg import sql

from ai_support.cases.authority import AUDIENCE_KEYS, GRANT_KEYS, HEAD_KEYS, OBSERVATION_KEYS
from ai_support.task_permissions.migration import create_table

SCOPE = "tenant_id text NOT NULL, application_project_id text NOT NULL, "
SCOPE_FK = (
    "FOREIGN KEY (tenant_id,application_project_id) REFERENCES "
    "aep.access_projects(tenant_id,application_project_id)"
)
RECORD = (
    "record jsonb NOT NULL CHECK(jsonb_typeof(record)='object'), "
    "canonical_bytes bytea NOT NULL CHECK(octet_length(canonical_bytes) BETWEEN 1 AND 2097152), "
    "record_digest text NOT NULL CHECK(record_digest ~ '^[a-f0-9]{64}$'), "
    "CHECK(convert_from(canonical_bytes,'UTF8')::jsonb=record), "
    "CHECK(encode(sha256(canonical_bytes),'hex')=record_digest)"
)


def closed_check(connection, table, keys):
    names = sql.SQL("ARRAY[{}]::text[]").format(
        sql.SQL(",").join(sql.Literal(k) for k in sorted(keys))
    )
    connection.execute(
        sql.SQL(
            "ALTER TABLE aep.{} ADD CHECK(record ?& {} AND record - {}='{{}}'::jsonb "
            "AND record->'schema_version'='1'::jsonb)"
        ).format(sql.Identifier(table), names, names)
    )


def migrate_cases(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=27").format(ledger)
    ).fetchone():
        return
    if not connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=26").format(ledger)
    ).fetchone():
        raise ValueError("Local authentication migration 26 must precede Case intake")
    connection.execute("""
        CREATE FUNCTION aep.case_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'Immutable Case admission'; END $$;
        REVOKE ALL ON FUNCTION aep.case_immutable() FROM PUBLIC;
        CREATE FUNCTION aep.case_authority_guard() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Retain Case authority fence'; END IF;
          PERFORM tenant_id FROM aep.tenants WHERE tenant_id=NEW.tenant_id FOR UPDATE;
          IF TG_OP='UPDATE' AND (
            NEW.tenant_id<>OLD.tenant_id OR NEW.application_project_id<>OLD.application_project_id
            OR NEW.revision<>OLD.revision+1
            OR (to_jsonb(NEW)-ARRAY['record','canonical_bytes','record_digest','revision','observation_id','observation_digest']) IS DISTINCT FROM
               (to_jsonb(OLD)-ARRAY['record','canonical_bytes','record_digest','revision','observation_id','observation_digest'])) THEN
            RAISE EXCEPTION 'Invalid Case authority replacement';
          END IF;
          RETURN NEW;
        END $$;
        REVOKE ALL ON FUNCTION aep.case_authority_guard() FROM PUBLIC;
    """)
    tables = {
        "case_registration_observations": (
            "observation_id text NOT NULL, registration_id text NOT NULL, revision bigint NOT NULL CHECK(revision>0), "
            "PRIMARY KEY(tenant_id,application_project_id,observation_id), "
            "UNIQUE(tenant_id,application_project_id,registration_id,revision), "
            "UNIQUE(tenant_id,application_project_id,observation_id,record_digest), "
            "CHECK(record->>'observation_id' IS NOT DISTINCT FROM observation_id), "
            "CHECK(record->'registration'->>'registration_id' IS NOT DISTINCT FROM registration_id), "
            "CHECK(record->'registration'->'revision' IS NOT DISTINCT FROM to_jsonb(revision)), "
            "CHECK(record->'registration'->>'tenant_id' IS NOT DISTINCT FROM tenant_id AND "
            "record->'registration'->>'application_project_id' IS NOT DISTINCT FROM application_project_id)",
            OBSERVATION_KEYS,
            True,
        ),
        "case_registration_heads": (
            "deployment_id text NOT NULL, environment_id text NOT NULL, revision bigint NOT NULL CHECK(revision>0), "
            "observation_id text, observation_digest text, "
            "PRIMARY KEY(tenant_id,application_project_id,deployment_id,environment_id), "
            "CHECK((observation_id IS NULL)=(observation_digest IS NULL)), "
            "FOREIGN KEY(tenant_id,application_project_id,observation_id,observation_digest) REFERENCES "
            "aep.case_registration_observations(tenant_id,application_project_id,observation_id,record_digest), "
            "CHECK(record->>'deployment_id' IS NOT DISTINCT FROM deployment_id AND record->>'environment_id' IS NOT DISTINCT FROM environment_id), "
            "CHECK((record->>'observation_id') IS NOT DISTINCT FROM observation_id AND "
            "(record->>'observation_digest') IS NOT DISTINCT FROM observation_digest)",
            HEAD_KEYS,
            False,
        ),
        "case_source_bindings": (
            "source_binding_id text NOT NULL, revision bigint NOT NULL CHECK(revision>0), "
            "PRIMARY KEY(tenant_id,application_project_id,source_binding_id), "
            "CHECK(record->>'source_binding_id' IS NOT DISTINCT FROM source_binding_id)",
            set(
                [
                    "schema_version",
                    "source_binding_id",
                    "tenant_id",
                    "application_project_id",
                    "revision",
                    "source_profile_id",
                    "source_profile_digest",
                    "source_reference",
                    "output_audience_id",
                    "authorization_epoch",
                    "recovery_generation",
                    "revoked_at",
                ]
            ),
            False,
        ),
        "case_audience_projections": (
            "output_audience_id text NOT NULL, revision bigint NOT NULL CHECK(revision>0), "
            "PRIMARY KEY(tenant_id,application_project_id,output_audience_id), "
            "FOREIGN KEY(tenant_id,application_project_id,output_audience_id) "
            "REFERENCES aep.groups(tenant_id,application_project_id,group_id), "
            "CHECK(record->>'output_audience_id' IS NOT DISTINCT FROM output_audience_id), "
            "CHECK(jsonb_typeof(record->'members')='array' AND jsonb_array_length(record->'members') BETWEEN 1 AND 100)",
            AUDIENCE_KEYS,
            False,
        ),
        "case_source_grants": (
            "source_binding_id text NOT NULL, subject_kind text NOT NULL CHECK(subject_kind IN ('principal','audience')), "
            "subject_id text NOT NULL, revision bigint NOT NULL CHECK(revision>0), "
            "PRIMARY KEY(tenant_id,application_project_id,source_binding_id,subject_kind,subject_id), "
            "FOREIGN KEY(tenant_id,application_project_id,source_binding_id) "
            "REFERENCES aep.case_source_bindings(tenant_id,application_project_id,source_binding_id), "
            "CHECK(record->>'source_binding_id' IS NOT DISTINCT FROM source_binding_id AND record->'subject'->>'kind' IS NOT DISTINCT FROM subject_kind), "
            "CHECK(CASE WHEN subject_kind='principal' THEN record->'subject'->>'principal_id' "
            "ELSE record->'subject'->>'output_audience_id' END IS NOT DISTINCT FROM subject_id)",
            GRANT_KEYS,
            False,
        ),
    }
    for name, (definition, keys, immutable) in tables.items():
        common = (
            ""
            if name == "case_registration_observations"
            else (
                ", CHECK(record->>'tenant_id' IS NOT DISTINCT FROM tenant_id AND record->>'application_project_id' IS NOT DISTINCT FROM application_project_id "
                "AND record->'revision' IS NOT DISTINCT FROM to_jsonb(revision))"
            )
        )
        create_table(
            connection,
            name,
            SCOPE + RECORD + ", " + definition + ", " + SCOPE_FK + common,
            "SELECT",
            runtime,
        )
        closed_check(connection, name, keys)
        connection.execute(
            sql.SQL(
                "CREATE TRIGGER guard BEFORE {} ON aep.{} FOR EACH ROW EXECUTE FUNCTION aep.{}()"
            ).format(
                sql.SQL("UPDATE OR DELETE" if immutable else "INSERT OR UPDATE OR DELETE"),
                sql.Identifier(name),
                sql.Identifier("case_immutable" if immutable else "case_authority_guard"),
            )
        )
    for name, key, extra in (
        ("cases", "case_id", ""),
        (
            "case_messages",
            "message_id",
            ", case_id text NOT NULL, UNIQUE(tenant_id,application_project_id,case_id), "
            "FOREIGN KEY(tenant_id,application_project_id,case_id) REFERENCES aep.cases(tenant_id,application_project_id,case_id)",
        ),
        (
            "case_intakes",
            "case_id",
            ", command_id text NOT NULL, workflow_binding_id text NOT NULL, "
            "UNIQUE(tenant_id,application_project_id,command_id), UNIQUE(tenant_id,application_project_id,workflow_binding_id), "
            "FOREIGN KEY(tenant_id,application_project_id,case_id) REFERENCES aep.cases(tenant_id,application_project_id,case_id), "
            "FOREIGN KEY(tenant_id,application_project_id,command_id) REFERENCES aep.commands(tenant_id,application_project_id,command_id), "
            "FOREIGN KEY(tenant_id,application_project_id,workflow_binding_id) REFERENCES aep.workflow_bindings(tenant_id,application_project_id,workflow_binding_id)",
        ),
    ):
        create_table(
            connection,
            name,
            SCOPE
            + key
            + " text NOT NULL, "
            + RECORD
            + ", "
            + f"PRIMARY KEY(tenant_id,application_project_id,{key}), UNIQUE(tenant_id,{key}), "
            + SCOPE_FK
            + extra,
            "SELECT, INSERT",
            runtime,
        )
        connection.execute(
            sql.SQL("ALTER TABLE aep.{} ADD CHECK(record->>{} IS NOT DISTINCT FROM {})").format(
                sql.Identifier(name), sql.Literal(key), sql.Identifier(key)
            )
        )
        if name == "cases":
            connection.execute(
                "ALTER TABLE aep.cases ADD CHECK(record->>'application_project_id' IS NOT DISTINCT FROM application_project_id)"
            )
        if name == "case_messages":
            connection.execute(
                "ALTER TABLE aep.case_messages ADD CHECK(record->>'case_id' IS NOT DISTINCT FROM case_id)"
            )
        if name == "case_intakes":
            connection.execute(
                "ALTER TABLE aep.case_intakes ADD CHECK(record->>'command_id' IS NOT DISTINCT FROM command_id "
                "AND record->>'workflow_binding_id' IS NOT DISTINCT FROM workflow_binding_id)"
            )
        connection.execute(
            sql.SQL(
                "CREATE TRIGGER immutable BEFORE UPDATE OR DELETE ON aep.{} "
                "FOR EACH ROW EXECUTE FUNCTION aep.case_immutable()"
            ).format(sql.Identifier(name))
        )
    # Keep the original approval checks, unique key and foreign keys. NULL is
    # permitted only by the new explicit create branch, never for approvals.
    connection.execute("""
        ALTER TABLE aep.command_inputs ALTER COLUMN approval_id DROP NOT NULL,
          ALTER COLUMN expected_version DROP NOT NULL,
          ADD COLUMN input_kind text NOT NULL DEFAULT 'approval',
          ADD COLUMN canonical_bytes bytea,
          ADD CONSTRAINT closed_case_input CHECK((
            (input_kind='approval' AND approval_id IS NOT NULL AND expected_version IS NOT NULL) OR
            (input_kind='case_create' AND approval_id IS NULL AND expected_version IS NULL
             AND canonical_bytes IS NOT NULL AND octet_length(canonical_bytes) BETWEEN 1 AND 2097152
             AND convert_from(canonical_bytes,'UTF8')::jsonb=record
             AND record->>'source_operation'='create_case' AND record->'request' ? 'message'
             AND record->>'actor_principal_id' IS NOT NULL)) IS TRUE);
        CREATE FUNCTION aep.case_command_input_guard() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE command jsonb;
        BEGIN
          IF NEW.input_kind='case_create' THEN
            SELECT record INTO command FROM aep.commands WHERE tenant_id=NEW.tenant_id
              AND application_project_id=NEW.application_project_id AND command_id=NEW.command_id;
            IF command->>'kind' IS DISTINCT FROM 'create'
               OR command->>'payload_ref' IS DISTINCT FROM NEW.command_id
               OR command->>'principal_id' IS DISTINCT FROM NEW.record->>'actor_principal_id'
               OR command->>'case_id' IS DISTINCT FROM NEW.record->>'case_id'
               OR NEW.record->'request'->>'application_project_id' IS DISTINCT FROM NEW.application_project_id
               OR command->'run_id' IS DISTINCT FROM 'null'::jsonb
               OR command->'generation' IS DISTINCT FROM '1'::jsonb
               OR command->'sequence' IS DISTINCT FROM '1'::jsonb THEN
              RAISE EXCEPTION 'Invalid Case command input';
            END IF;
            IF command->>'payload_digest' IS DISTINCT FROM encode(sha256(NEW.canonical_bytes),'hex') THEN
              RAISE EXCEPTION 'Invalid Case command digest';
            END IF;
          END IF;
          RETURN NEW;
        END $$;
        REVOKE ALL ON FUNCTION aep.case_command_input_guard() FROM PUBLIC;
        CREATE TRIGGER case_input BEFORE INSERT ON aep.command_inputs FOR EACH ROW
          EXECUTE FUNCTION aep.case_command_input_guard();
    """)
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES(27)").format(ledger))
