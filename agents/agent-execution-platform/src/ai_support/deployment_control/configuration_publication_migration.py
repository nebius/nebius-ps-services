"""Migration 34: protected C10 originals, finite verification and atomic heads.

Four durable families: imported publications/current head; budgets/grants;
independent completions; pending/final publication receipts. No runtime grants.
"""

from psycopg import sql

SCOPE = "deployment_id text NOT NULL, environment_id text NOT NULL, "
KEY = "deployment_id,environment_id"
RECORD = (
    "record bytea NOT NULL CHECK(octet_length(record) BETWEEN 1 AND 1048576), "
    "record_sha256 text NOT NULL CHECK(record_sha256=encode(sha256(record),'hex')), "
)


def migrate_configuration_publication(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=34").format(ledger)
    ).fetchone():
        return
    for prerequisite in (15, 25, 31):
        if (
            connection.execute(
                sql.SQL("SELECT version FROM {} WHERE version=%s").format(ledger), (prerequisite,)
            ).fetchone()
            is None
        ):
            raise ValueError("Configuration publication prerequisites unavailable")
    definitions = {
        "configuration_publication_heads": SCOPE
        + """
            revision bigint NOT NULL CHECK(revision BETWEEN 1 AND 9007199254740991),
            desired_generation bigint NOT NULL CHECK(desired_generation>0),
            active_generation bigint CHECK(active_generation>0),
            fence bigint NOT NULL CHECK(fence BETWEEN 1 AND 9007199254740991),
            lease_uid text NOT NULL, holder_identity text NOT NULL,
            recovery_generation text NOT NULL, policy_sha256 text NOT NULL,
            PRIMARY KEY(deployment_id,environment_id)""",
        "configuration_publication_imports": SCOPE
        + RECORD
        + """
            generation bigint NOT NULL CHECK(generation>0),
            operation_id text NOT NULL UNIQUE, request_sha256 text NOT NULL,
            configuration_digest text NOT NULL CHECK(configuration_digest ~ '^[a-f0-9]{64}$'),
            original_inputs bytea NOT NULL CHECK(octet_length(original_inputs) BETWEEN 1 AND 33554432),
            original_inputs_sha256 text NOT NULL CHECK(original_inputs_sha256=encode(sha256(original_inputs),'hex')),
            PRIMARY KEY(deployment_id,environment_id,generation),
            UNIQUE(deployment_id,environment_id,configuration_digest)""",
        "configuration_verification_budgets": "deployment_id text NOT NULL, "
        + """
            root_ledger_id text NOT NULL UNIQUE, policy_sha256 text NOT NULL,
            max_tokens bigint NOT NULL CHECK(max_tokens>=0), max_calls bigint NOT NULL CHECK(max_calls>=0),
            max_cost bigint NOT NULL CHECK(max_cost>=0),
            tokens bigint NOT NULL DEFAULT 0 CHECK(tokens>=0 AND tokens<=max_tokens),
            calls bigint NOT NULL DEFAULT 0 CHECK(calls>=0 AND calls<=max_calls),
            cost bigint NOT NULL DEFAULT 0 CHECK(cost>=0 AND cost<=max_cost),
            PRIMARY KEY(deployment_id,root_ledger_id)""",
        "configuration_verification_plans": SCOPE
        + RECORD
        + """
            operation_id text NOT NULL UNIQUE, template_sha256 text NOT NULL,
            template_bytes bytea NOT NULL CHECK(octet_length(template_bytes) BETWEEN 1 AND 1048576),
            CHECK(template_sha256=encode(sha256(template_bytes),'hex')),
            context_sha256 text NOT NULL, import_sha256 text NOT NULL,
            generation bigint NOT NULL CHECK(generation>0),
            PRIMARY KEY(deployment_id,environment_id,operation_id),
            FOREIGN KEY(deployment_id,environment_id,generation)
              REFERENCES aep.configuration_publication_imports(deployment_id,environment_id,generation)""",
        "configuration_verification_grants": SCOPE
        + RECORD
        + """
            verification_id text NOT NULL UNIQUE, operation_id text NOT NULL UNIQUE,
            request_sha256 text NOT NULL, generation bigint NOT NULL,
            root_ledger_id text NOT NULL, reservation_id text NOT NULL UNIQUE,
            reservation_revision bigint NOT NULL DEFAULT 1 CHECK(reservation_revision BETWEEN 1 AND 9007199254740991),
            reservation_request_sha256 text, reservation_operation_id text UNIQUE,
            state text NOT NULL CHECK(state IN ('issued','held','claimed','unknown','completed')),
            attempt_id text UNIQUE, claim_receipt bytea,
            settled_cost_microunits bigint CHECK(settled_cost_microunits>=0),
            revoked_at timestamptz,
            PRIMARY KEY(deployment_id,environment_id,verification_id),
            FOREIGN KEY(deployment_id,environment_id,generation)
              REFERENCES aep.configuration_publication_imports(deployment_id,environment_id,generation),
            FOREIGN KEY(deployment_id,root_ledger_id)
              REFERENCES aep.configuration_verification_budgets(deployment_id,root_ledger_id),
            CHECK((state='issued')=(reservation_request_sha256 IS NULL)),
            CHECK((state IN ('issued','held'))=(attempt_id IS NULL)),
            CHECK((attempt_id IS NULL)=(claim_receipt IS NULL))""",
        "configuration_verification_completions": SCOPE
        + RECORD
        + """
            verification_id text NOT NULL, reservation_id text NOT NULL UNIQUE,
            report bytea NOT NULL CHECK(octet_length(report) BETWEEN 1 AND 2097152),
            report_sha256 text NOT NULL CHECK(report_sha256=encode(sha256(report),'hex')),
            artifacts bytea NOT NULL CHECK(octet_length(artifacts) BETWEEN 1 AND 8388608),
            artifacts_sha256 text NOT NULL CHECK(artifacts_sha256=encode(sha256(artifacts),'hex')),
            PRIMARY KEY(deployment_id,environment_id,verification_id),
            FOREIGN KEY(deployment_id,environment_id,verification_id)
              REFERENCES aep.configuration_verification_grants(deployment_id,environment_id,verification_id)""",
        "configuration_pending_publications": SCOPE
        + RECORD
        + """
            publication_id text NOT NULL UNIQUE, operation_id text NOT NULL UNIQUE,
            request_sha256 text NOT NULL, generation bigint NOT NULL,
            verification_id text NOT NULL,
            publisher_reference bytea NOT NULL CHECK(octet_length(publisher_reference) BETWEEN 1 AND 4096),
            PRIMARY KEY(deployment_id,environment_id,publication_id),
            FOREIGN KEY(deployment_id,environment_id,generation)
              REFERENCES aep.configuration_publication_imports(deployment_id,environment_id,generation),
            FOREIGN KEY(deployment_id,environment_id,verification_id)
              REFERENCES aep.configuration_verification_grants(deployment_id,environment_id,verification_id)""",
        "configuration_publication_activations": SCOPE
        + RECORD
        + """
            operation_id text NOT NULL UNIQUE, request_sha256 text NOT NULL,
            generation bigint NOT NULL, publication_id text NOT NULL,
            PRIMARY KEY(deployment_id,environment_id,generation),
            FOREIGN KEY(deployment_id,environment_id,publication_id)
              REFERENCES aep.configuration_pending_publications(deployment_id,environment_id,publication_id)""",
    }
    for name, definition in definitions.items():
        table = sql.Identifier("aep", name)
        connection.execute(sql.SQL("CREATE TABLE {} ({})").format(table, sql.SQL(definition)))
        connection.execute(
            sql.SQL("REVOKE ALL ON {} FROM PUBLIC, {}").format(table, sql.Identifier(runtime))
        )
    for column in ("desired_generation", "active_generation"):
        connection.execute(
            sql.SQL(
                "ALTER TABLE aep.configuration_publication_heads ADD FOREIGN KEY(deployment_id,environment_id,{}) REFERENCES aep.configuration_publication_imports(deployment_id,environment_id,generation)"
            ).format(sql.Identifier(column))
        )
    connection.execute("""
        CREATE FUNCTION aep.configuration_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'Immutable configuration producer record'; END $$;
        REVOKE ALL ON FUNCTION aep.configuration_immutable() FROM PUBLIC;
        CREATE FUNCTION aep.configuration_grant_update() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF TG_OP='DELETE' OR NEW.deployment_id<>OLD.deployment_id OR NEW.environment_id<>OLD.environment_id
             OR NEW.record<>OLD.record OR NEW.record_sha256<>OLD.record_sha256
             OR NEW.verification_id<>OLD.verification_id OR NEW.operation_id<>OLD.operation_id
             OR NEW.request_sha256<>OLD.request_sha256 OR NEW.generation<>OLD.generation
             OR NEW.root_ledger_id<>OLD.root_ledger_id OR NEW.reservation_id<>OLD.reservation_id
             OR NEW.reservation_revision<>OLD.reservation_revision+1
             OR (OLD.revoked_at IS NOT NULL AND NEW.revoked_at IS DISTINCT FROM OLD.revoked_at)
             OR (OLD.reservation_request_sha256 IS NOT NULL AND
                 (NEW.reservation_request_sha256 IS DISTINCT FROM OLD.reservation_request_sha256 OR
                  NEW.reservation_operation_id IS DISTINCT FROM OLD.reservation_operation_id))
             OR (OLD.attempt_id IS NOT NULL AND (NEW.attempt_id IS DISTINCT FROM OLD.attempt_id OR NEW.claim_receipt IS DISTINCT FROM OLD.claim_receipt))
             OR (OLD.settled_cost_microunits IS NOT NULL AND NEW.settled_cost_microunits IS DISTINCT FROM OLD.settled_cost_microunits)
             OR ((NEW.state='completed')<>(NEW.settled_cost_microunits IS NOT NULL))
             OR NOT (NEW.state=OLD.state OR (OLD.state='issued' AND NEW.state='held')
                  OR (OLD.state='held' AND NEW.state='claimed') OR (OLD.state='claimed' AND NEW.state IN ('unknown','completed'))
                  OR (OLD.state='unknown' AND NEW.state='completed'))
          THEN RAISE EXCEPTION 'Configuration grant transition rejected'; END IF;
          RETURN NEW;
        END $$;
        REVOKE ALL ON FUNCTION aep.configuration_grant_update() FROM PUBLIC;
        CREATE TRIGGER immutable BEFORE UPDATE OR DELETE ON aep.configuration_verification_grants
          FOR EACH ROW EXECUTE FUNCTION aep.configuration_grant_update();
    """)
    connection.execute("""
        ALTER TABLE aep.configuration_verification_grants ADD CHECK
          ((state='completed')=(settled_cost_microunits IS NOT NULL));
        CREATE FUNCTION aep.configuration_head_update() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF TG_OP='DELETE' OR NEW.deployment_id<>OLD.deployment_id OR NEW.environment_id<>OLD.environment_id
             OR NEW.revision<>OLD.revision+1 OR NEW.recovery_generation<>OLD.recovery_generation
             OR NOT (
               (NEW.desired_generation=OLD.desired_generation+1 AND NEW.fence=OLD.fence+1
                AND NEW.active_generation IS NOT DISTINCT FROM OLD.active_generation)
               OR
               (NEW.desired_generation=OLD.desired_generation AND NEW.fence=OLD.fence
                AND NEW.policy_sha256=OLD.policy_sha256 AND NEW.lease_uid=OLD.lease_uid
                AND NEW.holder_identity=OLD.holder_identity
                AND NEW.active_generation=OLD.desired_generation
                AND NEW.active_generation IS DISTINCT FROM OLD.active_generation)
             )
          THEN RAISE EXCEPTION 'Configuration head transition rejected'; END IF;
          RETURN NEW;
        END $$;
        REVOKE ALL ON FUNCTION aep.configuration_head_update() FROM PUBLIC;
        CREATE TRIGGER guarded BEFORE UPDATE OR DELETE ON aep.configuration_publication_heads
          FOR EACH ROW EXECUTE FUNCTION aep.configuration_head_update();
        CREATE FUNCTION aep.configuration_budget_update() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF TG_OP='DELETE' OR NEW.deployment_id<>OLD.deployment_id
             OR NEW.root_ledger_id<>OLD.root_ledger_id OR NEW.policy_sha256<>OLD.policy_sha256
             OR NEW.max_tokens<>OLD.max_tokens OR NEW.max_calls<>OLD.max_calls OR NEW.max_cost<>OLD.max_cost
             OR NEW.tokens<OLD.tokens OR NEW.calls<OLD.calls OR NEW.cost<OLD.cost
          THEN RAISE EXCEPTION 'Configuration budget transition rejected'; END IF;
          RETURN NEW;
        END $$;
        REVOKE ALL ON FUNCTION aep.configuration_budget_update() FROM PUBLIC;
        CREATE TRIGGER guarded BEFORE UPDATE OR DELETE ON aep.configuration_verification_budgets
          FOR EACH ROW EXECUTE FUNCTION aep.configuration_budget_update();
    """)
    for name in (
        "configuration_publication_imports",
        "configuration_verification_plans",
        "configuration_verification_completions",
        "configuration_pending_publications",
        "configuration_publication_activations",
    ):
        connection.execute(
            sql.SQL(
                "CREATE TRIGGER immutable BEFORE UPDATE OR DELETE ON {} FOR EACH ROW EXECUTE FUNCTION aep.configuration_immutable()"
            ).format(sql.Identifier("aep", name))
        )
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES (34)").format(ledger))
