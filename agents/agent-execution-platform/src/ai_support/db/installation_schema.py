"""Fresh-only authenticated application schema and fixed version-twelve predicates.

The private lifecycle owns dispatch. These transaction-local functions never
adopt, repair, upgrade or authorize an existing schema.
"""

import re

from psycopg import sql
from psycopg.pq import TransactionStatus
from psycopg.types.json import Jsonb

from ai_support.artifact_destinations.schema import (
    verify_schema as verify_artifact_destination_schema,
)
from ai_support.db import human_leases_migration as human_leases
from ai_support.db.allocation_inventory_migration import (
    verify_policies as verify_allocation_policies,
)
from ai_support.db.application_migrations import migrate_application
from ai_support.db.mutation_seal import create_seal, verify_seal
from ai_support.domain_budgets.schema import verify_schema as verify_budget_schema
from ai_support.native_profiles.change_schema import (
    verify_schema as verify_configuration_change_schema,
)
from ai_support.repositories.schema import verify_schema as verify_repository_schema

CHECKSUMS = "application_migration_checksums"
PROVENANCE = "application_schema_origin"

# Fixed postconditions v12: M1-M62 source-owned RLS relations, including the
# M7 replacement and the task-permission helper callers. Non-application
# domain_records and deployment-authority tables are deliberately excluded.
RLS_TABLES = (
    "access_audit",
    "access_denials",
    "access_membership_revisions",
    "access_outbox",
    "access_projects",
    "agent_definition_heads",
    "agent_definitions",
    "agent_tool_setup",
    "approvals",
    "artifact_destination_heads",
    "artifact_destination_revisions",
    "budget_allocations",
    "budget_envelopes",
    "budget_intents",
    "budget_operations",
    "budget_projects",
    "budget_requests",
    "case_application_heads",
    "case_audience_projections",
    "case_cancellations",
    "case_events",
    "case_fences",
    "case_intakes",
    "case_messages",
    "case_projections",
    "case_registration_heads",
    "case_registration_observations",
    "case_source_bindings",
    "case_source_grants",
    "case_transitions",
    "cases",
    "cloud_workspaces",
    "command_handoffs",
    "command_inputs",
    "command_receipts",
    "commands",
    "connection_disconnections",
    "credential_connections",
    "custom_access_roles",
    "extension_installation_heads",
    "extension_installation_references",
    "extension_installation_revisions",
    "extension_qualification_claims",
    "extension_qualification_observations",
    "extension_quarantine_pool",
    "extension_scope_heads",
    "extension_upload_attempts",
    "extension_uploads",
    "extension_validation_claims",
    "extension_validation_observations",
    "federation_activations",
    "federation_audit",
    "federation_credentials",
    "federation_disablements",
    "federation_outbox",
    "federation_revisions",
    "federation_tests",
    "group_memberships",
    "groups",
    "human_identity_leases",
    "human_lease_audit",
    "human_lease_budgets",
    "human_lease_outbox",
    "human_lease_revocation_floors",
    "idempotency_requests",
    "identity_providers",
    "integration_identities",
    "model_catalog_checks",
    "model_catalog_claims",
    "model_connection_revisions",
    "model_connections",
    "model_credential_audit",
    "model_credential_outbox",
    "model_credentials",
    "native_profile_disablements",
    "native_profile_heads",
    "native_profile_revisions",
    "oidc_transactions",
    "principals",
    "project_configuration_change_heads",
    "project_configuration_change_revisions",
    "project_configuration_evidence",
    "project_model_configurations",
    "project_model_connection_disablements",
    "project_model_disablement_audit",
    "project_model_disablement_outbox",
    "project_model_operations",
    "project_model_qualifications",
    "project_model_revisions",
    "project_provisioning_receipts",
    "repository_heads",
    "repository_revisions",
    "resource_journal",
    "resource_outbox",
    "resource_pools",
    "resource_project_allocations",
    "resource_release_evidence",
    "resource_reservations",
    "resource_tenant_allocations",
    "resource_vectors",
    "role_assignments",
    "session_activity",
    "sessions",
    "task_graph_contexts",
    "task_graph_revisions",
    "task_permission_authorities",
    "task_permission_heads",
    "task_permission_records",
    "tenant_access_audit",
    "tenant_access_denials",
    "tenant_access_membership_revisions",
    "tenant_access_outbox",
    "tenant_budget_policies",
    "tenants",
    "workflow_bindings",
    "workspace_capability_selections",
    "workspace_memberships",
    "workspace_revision_files",
    "workspace_revisions",
    "workspace_specification_acceptances",
    "workspace_specification_assessments",
    "workspace_specifications",
    "workspace_suspensions",
    "workspace_upload_attempts",
    "workspace_upload_capacity",
    "workspace_upload_quota",
    "workspace_uploads",
)


def _require(condition):
    if not condition:
        raise ValueError("installation_schema_unresolved")


def lock_schema(connection):
    connection.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended('aep.foundation.migration', 0))"
    )


def require_absent(connection):
    _require(
        connection.execute("SELECT 1 FROM pg_namespace WHERE nspname='aep'").fetchone() is None
    )


def _columns(connection, table):
    return connection.execute(
        "SELECT a.attname,t.typname,a.attnotnull FROM pg_attribute a "
        "JOIN pg_class c ON c.oid=a.attrelid JOIN pg_namespace n ON n.oid=c.relnamespace "
        "JOIN pg_type t ON t.oid=a.atttypid WHERE n.nspname='aep' AND c.relname=%s "
        "AND a.attnum>0 AND NOT a.attisdropped ORDER BY a.attnum",
        (table,),
    ).fetchall()


def _guard(connection, table, trigger, function, event_mask, owner):
    row = connection.execute(
        "SELECT t.tgenabled,t.tgtype,p.proname,pg_get_userbyid(p.proowner),p.prosecdef,"
        "p.proconfig,t.tgqual,t.tgnargs,t.tgattr::text FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid "
        "JOIN pg_namespace n ON n.oid=c.relnamespace JOIN pg_proc p ON p.oid=t.tgfoid "
        "WHERE n.nspname='aep' AND c.relname=%s AND t.tgname=%s AND NOT t.tgisinternal "
        "AND p.pronamespace=n.oid AND p.oid=to_regprocedure(%s)",
        (table, trigger, "aep." + function + "()"),
    ).fetchone()
    _require(row is not None and row[0] in {"O", "A"} and row[1:3] == (event_mask, function))
    _require(row[3] == owner)
    _require(row[4] is False and row[5] == ["search_path=pg_catalog"])
    _require(row[6:] == (None, 0, ""))


def _runtime_metadata_reads(connection, runtime, table, columns):
    """Exact named reads: table privileges and grant options are independent."""
    _require(
        connection.execute(
            "SELECT has_table_privilege(%s,%s,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,MAINTAIN')",
            (runtime, "aep." + table),
        ).fetchone()
        == (False,)
    )
    observed = connection.execute(
        "SELECT a.attname,has_column_privilege(%s,c.oid,a.attnum,'SELECT'),"
        "has_column_privilege(%s,c.oid,a.attnum,'SELECT WITH GRANT OPTION'),"
        "has_column_privilege(%s,c.oid,a.attnum,'INSERT,UPDATE,REFERENCES') "
        "FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid "
        "JOIN pg_namespace n ON n.oid=c.relnamespace "
        "WHERE n.nspname='aep' AND c.relname=%s AND a.attnum>0 "
        "AND NOT a.attisdropped ORDER BY a.attnum",
        (runtime, runtime, runtime, table),
    ).fetchall()
    _require(
        observed
        == [(name, name in columns, False, False) for name, *_ in _columns(connection, table)]
    )


def _public_excluded(connection, table):
    _require(
        connection.execute(
            "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace, "
            "LATERAL aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) a "
            "WHERE n.nspname='aep' AND c.relname=%s AND a.grantee=0",
            (table,),
        ).fetchone()
        == (0,)
    )
    _require(
        connection.execute(
            "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
            "JOIN pg_attribute col ON col.attrelid=c.oid, LATERAL aclexplode(col.attacl) a "
            "WHERE n.nspname='aep' AND c.relname=%s AND col.attnum>0 "
            "AND NOT col.attisdropped AND a.grantee=0",
            (table,),
        ).fetchone()
        == (0,)
    )


def _qualification_policy(connection, table):
    """The sole M55 policy, including PostgreSQL's non-pretty scope expression."""
    predicate = (
        "((tenant_id = NULLIF(current_setting('aep.tenant_id'::text, true), ''::text)) "
        "AND (NOT (application_project_id IS DISTINCT FROM "
        "NULLIF(current_setting('aep.project_id'::text, true), ''::text))))"
    )
    _require(
        connection.execute(
            "SELECT p.polname,p.polcmd,p.polpermissive,p.polroles,"
            "pg_catalog.pg_get_expr(p.polqual,p.polrelid,false),"
            "pg_catalog.pg_get_expr(p.polwithcheck,p.polrelid,false) "
            "FROM pg_catalog.pg_policy p WHERE p.polrelid=pg_catalog.to_regclass(%s) "
            "ORDER BY p.polname",
            ("aep." + table,),
        ).fetchall()
        == [("owned", "*", True, [0], predicate, predicate)]
    )


def _project_evidence(connection, owner, runtime):
    """Exact M56 protected history, including constraints and truncate protection."""
    from ai_support.deployment_control.configuration_evidence_migration import (
        BLOB_LIMITS,
        RETAINED_LIMIT,
    )
    from ai_support.native_profiles.review_evidence_migration import (
        FUNCTION_BODY,
        IDENTITIES,
        TABLE,
    )

    _require(
        _columns(connection, TABLE)
        == [
            *((name, "text", True) for name in IDENTITIES),
            ("request_sha256", "text", True),
            ("metadata", "jsonb", True),
            ("metadata_bytes", "bytea", True),
            ("metadata_sha256", "text", True),
            *((name, "bytea", True) for name in BLOB_LIMITS),
        ]
    )
    _require(
        connection.execute(
            "SELECT c.relkind,c.relpersistence,c.relrowsecurity,c.relforcerowsecurity,"
            "c.relispartition,pg_get_userbyid(c.relowner) FROM pg_class c "
            "WHERE c.oid='aep.project_configuration_evidence'::regclass"
        ).fetchone()
        == ("r", "p", True, True, False, owner)
    )
    _require(
        connection.execute(
            "SELECT count(*) FROM pg_attribute WHERE attrelid='aep.project_configuration_evidence'::regclass "
            "AND attnum>0 AND NOT attisdropped AND (atthasdef OR attidentity<>'' OR attgenerated<>'')"
        ).fetchone()
        == (0,)
    )
    _public_excluded(connection, TABLE)
    _runtime_metadata_reads(connection, runtime, TABLE, set())
    _require(
        connection.execute(
            "SELECT count(*) FROM pg_class c, LATERAL aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) a "
            "WHERE c.oid='aep.project_configuration_evidence'::regclass AND a.grantee<>c.relowner"
        ).fetchone()
        == (0,)
    )
    _require(
        connection.execute(
            "SELECT count(*) FROM pg_attribute col JOIN pg_class c ON c.oid=col.attrelid, "
            "LATERAL aclexplode(col.attacl) a WHERE c.oid='aep.project_configuration_evidence'::regclass "
            "AND col.attnum>0 AND NOT col.attisdropped AND a.grantee<>c.relowner"
        ).fetchone()
        == (0,)
    )
    predicate = (
        "((tenant_id = NULLIF(current_setting('aep.tenant_id'::text, true), ''::text)) "
        "AND (application_project_id = NULLIF(current_setting('aep.project_id'::text, true), ''::text)))"
    )
    _require(
        connection.execute(
            "SELECT polname,polcmd,polpermissive,polroles,pg_get_expr(polqual,polrelid,false),"
            "pg_get_expr(polwithcheck,polrelid,false) FROM pg_policy "
            "WHERE polrelid='aep.project_configuration_evidence'::regclass ORDER BY polname"
        ).fetchall()
        == [("scoped", "*", True, [0], predicate, predicate)]
    )
    expected = {
        "project_evidence_pk": "PRIMARY KEY (tenant_id, application_project_id, environment_id, review_evidence_id)",
        "project_evidence_artifact": "UNIQUE (tenant_id, application_project_id, environment_id, evidence_artifact_id)",
        "project_evidence_operation": "UNIQUE (operation_id)",
        "project_evidence_project": "FOREIGN KEY (tenant_id, application_project_id) REFERENCES aep.access_projects(tenant_id, application_project_id)",
        "project_evidence_request_digest": "CHECK ((request_sha256 ~ '^[a-f0-9]{64}$'::text))",
        "project_evidence_metadata_digest": "CHECK ((metadata_sha256 = encode(sha256(metadata_bytes), 'hex'::text)))",
        "project_evidence_metadata": "CHECK (((jsonb_typeof(metadata) = 'object'::text) AND (metadata = (convert_from(metadata_bytes, 'UTF8'::name))::jsonb) AND (NOT ((metadata -> 'version'::text) IS DISTINCT FROM '1'::jsonb))))",
        "project_evidence_metadata_size": f"CHECK (((octet_length(metadata_bytes) >= 1) AND (octet_length(metadata_bytes) <= {RETAINED_LIMIT})))",
        "project_evidence_request_identity": "CHECK ((NOT ((metadata ->> 'request_sha256'::text) IS DISTINCT FROM request_sha256)))",
    }
    for name in IDENTITIES:
        expected["project_evidence_" + name + "_size"] = (
            f"CHECK (((length({name}) >= 1) AND (length({name}) <= 128)))"
        )
        expected["project_evidence_" + name + "_identity"] = (
            f"CHECK ((NOT ((metadata ->> '{name}'::text) IS DISTINCT FROM {name})))"
        )
    for name, limit in BLOB_LIMITS.items():
        expected["project_evidence_" + name + "_size"] = (
            f"CHECK (((octet_length({name}) >= 1) AND (octet_length({name}) <= {limit})))"
        )
        expected["project_evidence_" + name + "_digest"] = (
            f"CHECK ((NOT ((metadata #>> '{{byte_sha256,{name}}}'::text[]) IS DISTINCT FROM encode(sha256({name}), 'hex'::text))))"
        )
    total = "octet_length(metadata_bytes)"
    for name in BLOB_LIMITS:
        total = f"({total} + octet_length({name}))"
    expected["project_evidence_total"] = f"CHECK (({total} <= {RETAINED_LIMIT}))"
    actual = connection.execute(
        "SELECT conname,pg_get_constraintdef(oid,false),convalidated,conenforced,condeferrable,condeferred "
        "FROM pg_constraint WHERE conrelid='aep.project_configuration_evidence'::regclass "
        "AND contype<>'n' ORDER BY conname"
    ).fetchall()
    _require(
        actual
        == [(name, value, True, True, False, False) for name, value in sorted(expected.items())]
    )
    # A validated/enforced constraint can still have disabled internal triggers.
    # Inspect both referencing and referenced relations through the exact FK OID.
    _require(
        connection.execute(
            "SELECT t.tgrelid=c.conrelid,t.tgconstrrelid=CASE WHEN t.tgrelid=c.conrelid "
            "THEN c.confrelid ELSE c.conrelid END,n.nspname,p.proname,t.tgtype,"
            "t.tgisinternal,t.tgenabled IN ('O','A'),t.tgdeferrable,t.tginitdeferred,"
            "t.tgqual IS NULL,t.tgnargs,t.tgattr::text,t.tgrelid IN (c.conrelid,c.confrelid) "
            "FROM pg_constraint c JOIN pg_trigger t ON t.tgconstraint=c.oid "
            "JOIN pg_proc p ON p.oid=t.tgfoid JOIN pg_namespace n ON n.oid=p.pronamespace "
            "WHERE c.conrelid='aep.project_configuration_evidence'::regclass "
            "AND c.conname='project_evidence_project' ORDER BY p.proname"
        ).fetchall()
        == [
            (child, True, "pg_catalog", function, mask, True, True, False, False, True, 0, "", True)
            for child, function, mask in (
                (True, "RI_FKey_check_ins", 5),
                (True, "RI_FKey_check_upd", 17),
                (False, "RI_FKey_noaction_del", 9),
                (False, "RI_FKey_noaction_upd", 17),
            )
        ]
    )
    _require(
        connection.execute(
            "SELECT c.conname,i.indisunique,i.indisvalid,i.indisready,i.indislive,i.indimmediate "
            "FROM pg_constraint c JOIN pg_index i ON i.indexrelid=c.conindid "
            "WHERE c.conrelid='aep.project_configuration_evidence'::regclass AND c.contype IN ('p','u') "
            "ORDER BY c.conname"
        ).fetchall()
        == [
            (name, True, True, True, True, True)
            for name in (
                "project_evidence_artifact",
                "project_evidence_operation",
                "project_evidence_pk",
            )
        ]
    )
    _require(
        connection.execute(
            "SELECT p.prosrc,p.prosecdef,p.proconfig,p.provolatile,p.prorettype::regtype::text,"
            "l.lanname,pg_get_userbyid(p.proowner),NOT EXISTS(SELECT 1 FROM "
            "aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a WHERE a.grantee<>p.proowner) "
            "FROM pg_proc p JOIN pg_language l ON l.oid=p.prolang "
            "WHERE p.oid='aep.guard_project_configuration_evidence()'::regprocedure"
        ).fetchone()
        == (
            FUNCTION_BODY,
            False,
            ["search_path=pg_catalog"],
            "v",
            "trigger",
            "plpgsql",
            owner,
            True,
        )
    )
    _require(
        connection.execute(
            "SELECT tgname,tgdeferrable,tginitdeferred FROM pg_trigger "
            "WHERE tgrelid='aep.project_configuration_evidence'::regclass AND NOT tgisinternal ORDER BY tgname"
        ).fetchall()
        == [("immutable", False, False), ("immutable_truncate", False, False)]
    )
    _guard(connection, TABLE, "immutable", "guard_project_configuration_evidence", 27, owner)
    _guard(
        connection, TABLE, "immutable_truncate", "guard_project_configuration_evidence", 34, owner
    )


def _human_constraint_definitions():
    """Fixed PostgreSQL catalog spellings of the source-owned M62 predicates.

    These are expectations, never definitions learned from the inspected schema.
    Non-CHECK clauses retain their source names, column order and parent targets.
    """

    def conjunction(*parts):
        return "(" + " AND ".join(parts) + ")"

    def bounded(name, low, high):
        return (f"({name} >= {low})", f"({name} <= {high})")

    def truth(expression):
        return f"CHECK (({expression} IS TRUE))"

    maximum = "'9007199254740991'::bigint"
    expressions = {
        "human_lease_budget_shape": conjunction(
            conjunction(*bounded("char_length(tenant_id)", 1, 512)),
            conjunction(*bounded("original_count", 0, 4096)),
            conjunction(*bounded("charged_bytes", 0, 67108864)),
            "(((original_count = 0) AND (charged_bytes = 0)) OR ((original_count > 0) AND (charged_bytes > 0)))",
        ),
        "human_lease_floor_shape": conjunction(
            conjunction(*bounded("char_length(tenant_id)", 1, 512)),
            conjunction(*bounded("char_length(user_id)", 1, 512)),
            conjunction(*bounded("minimum_authorization_revision", 0, maximum)),
            conjunction(*bounded("tenant_authorization_revision", 0, maximum)),
            "(((minimum_authorization_revision = 0) AND (source_event_id IS NULL) AND (tenant_authorization_revision = 0)) OR ((minimum_authorization_revision > 0) AND ((char_length(source_event_id) >= 1) AND (char_length(source_event_id) <= 512)) AND (tenant_authorization_revision > 0)))",
        ),
        "human_lease_time_shape": conjunction(
            "(validated_at < expires_at)",
            "(expires_at <= original_id_token_expires_at)",
            "((expires_at - validated_at) <= '01:00:00'::interval)",
            "(date_trunc('second'::text, original_id_token_expires_at) = original_id_token_expires_at)",
        ),
        "human_lease_wire_digest": "(wire_sha256 = encode(sha256(wire_bytes), 'hex'::text))",
        "human_lease_wire_shape": "((convert_from(wire_bytes, 'UTF8'::name))::jsonb = jsonb_build_object('tenant_id', tenant_id, 'user_id', user_id, 'lease_id', lease_id, 'identity_provider_id', identity_provider_id, 'provider_revision', provider_revision, 'authorization_revision', authorization_revision, 'recovery_generation', recovery_generation, 'validated_at', to_char((validated_at AT TIME ZONE 'UTC'::text), 'YYYY-MM-DD\"T\"HH24:MI:SS.US\"Z\"'::text), 'expires_at', to_char((expires_at AT TIME ZONE 'UTC'::text), 'YYYY-MM-DD\"T\"HH24:MI:SS.US\"Z\"'::text)))",
    }
    for name in ("tenant_id", "user_id", "identity_provider_id", "recovery_generation"):
        expressions[f"human_lease_{name}_check"] = conjunction(
            *bounded(f"char_length({name})", 1, 512)
        )
    for name, width in (
        ("lease_id", 32),
        ("source_session_hash", 64),
        ("source_transaction_hash", 64),
        ("principal_binding_sha256", 64),
        ("wire_sha256", 64),
    ):
        expressions[f"human_lease_{name}_check"] = f"({name} ~ '^[0-9a-f]{{{width}}}$'::text)"
    expressions["human_lease_source_purpose_check"] = (
        "(source_purpose = ANY (ARRAY['login'::text, 'sensitive_reauthentication'::text]))"
    )
    for name in ("provider_revision", "authorization_revision"):
        expressions[f"human_lease_{name}_check"] = conjunction(*bounded(name, 0, maximum))
    for name in ("validated_at", "expires_at", "original_id_token_expires_at"):
        expressions[f"human_lease_{name}_check"] = conjunction(
            f"isfinite({name})",
            f"({name} >= '0001-01-01 00:00:00+00'::timestamp with time zone)",
            f"({name} < '10000-01-01 00:00:00+00'::timestamp with time zone)",
        )
    expressions["human_lease_wire_bytes_check"] = conjunction(
        *bounded("octet_length(wire_bytes)", 1, 32768)
    )
    for table in ("human_lease_audit", "human_lease_outbox"):
        expressions[table + "_shape"] = conjunction(
            conjunction(*bounded("char_length(tenant_id)", 1, 512)),
            "(lease_id ~ '^[0-9a-f]{32}$'::text)",
            "(jsonb_typeof(record) = 'object'::text)",
        )
    checks = {
        name
        for definitions in human_leases.TABLE_CONSTRAINTS.values()
        for name, definition in definitions
        if definition.startswith("CHECK ")
    }
    _require(checks == set(expressions))
    return {
        table: {
            name: truth(expressions[name])
            if name in expressions
            else re.sub(r",\s*", ", ", definition)
            for name, definition in definitions
        }
        for table, definitions in human_leases.TABLE_CONSTRAINTS.items()
    }


def _human_leases(connection, owner, runtime):
    """Complete M62 catalog checks; relational observations stay tenant-visible."""
    human_leases.verify_schema(connection, runtime)
    definitions = _human_constraint_definitions()
    for table in human_leases.TABLES:
        relation = "aep." + table
        _require(
            connection.execute(
                "SELECT count(*) FROM pg_attribute WHERE attrelid=to_regclass(%s) AND attnum>0 "
                "AND NOT attisdropped AND (atthasdef OR attidentity<>'' OR attgenerated<>'' OR attinhcount<>0)",
                (relation,),
            ).fetchone()
            == (0,)
        )
        _require(
            connection.execute(
                "SELECT count(*) FROM pg_attribute col JOIN pg_class c ON c.oid=col.attrelid, "
                "LATERAL aclexplode(col.attacl) a WHERE c.oid=to_regclass(%s) AND a.grantee<>c.relowner",
                (relation,),
            ).fetchone()
            == (0,)
        )
        _require(
            connection.execute(
                "SELECT count(*) FROM pg_constraint WHERE conrelid=to_regclass(%s) AND contype='n' "
                "AND (NOT convalidated OR NOT conenforced OR condeferrable OR condeferred)",
                (relation,),
            ).fetchone()
            == (0,)
        )
        _require(
            connection.execute(
                "SELECT conname,pg_get_constraintdef(oid,false),convalidated,conenforced,condeferrable,condeferred "
                "FROM pg_constraint WHERE conrelid=to_regclass(%s) AND contype<>'n' ORDER BY conname",
                (relation,),
            ).fetchall()
            == [
                (name, definition, True, True, False, False)
                for name, definition in sorted(definitions[table].items())
            ]
        )
        unique = sorted(
            name
            for name, definition in definitions[table].items()
            if definition.startswith(("PRIMARY KEY", "UNIQUE"))
        )
        _require(
            connection.execute(
                "SELECT c.conname,i.indisunique,i.indisvalid,i.indisready,i.indislive,i.indimmediate,"
                "i.indpred IS NULL,i.indexprs IS NULL,i.indnullsnotdistinct FROM pg_constraint c "
                "JOIN pg_index i ON i.indexrelid=c.conindid WHERE c.conrelid=to_regclass(%s) "
                "AND c.contype IN ('p','u') ORDER BY c.conname",
                (relation,),
            ).fetchall()
            == [(name, True, True, True, True, True, True, True, False) for name in unique]
        )
        _require(
            connection.execute(
                "SELECT count(*) FROM pg_index WHERE indrelid=to_regclass(%s)", (relation,)
            ).fetchone()
            == (len(unique) + (table == "human_identity_leases"),)
        )
        for name, definition in definitions[table].items():
            if not definition.startswith("FOREIGN KEY"):
                continue
            _require(
                connection.execute(
                    "SELECT t.tgrelid=c.conrelid,t.tgconstrrelid=CASE WHEN t.tgrelid=c.conrelid THEN c.confrelid ELSE c.conrelid END,"
                    "n.nspname,p.proname,t.tgtype,t.tgisinternal,t.tgenabled IN ('O','A'),t.tgdeferrable,t.tginitdeferred,"
                    "t.tgqual IS NULL,t.tgnargs,t.tgattr::text,t.tgrelid IN (c.conrelid,c.confrelid) "
                    "FROM pg_constraint c JOIN pg_trigger t ON t.tgconstraint=c.oid JOIN pg_proc p ON p.oid=t.tgfoid "
                    "JOIN pg_namespace n ON n.oid=p.pronamespace WHERE c.conrelid=to_regclass(%s) AND c.conname=%s ORDER BY p.proname",
                    (relation, name),
                ).fetchall()
                == [
                    (
                        child,
                        True,
                        "pg_catalog",
                        function,
                        mask,
                        True,
                        True,
                        False,
                        False,
                        True,
                        0,
                        "",
                        True,
                    )
                    for child, function, mask in (
                        (True, "RI_FKey_check_ins", 5),
                        (True, "RI_FKey_check_upd", 17),
                        (False, "RI_FKey_noaction_del", 9),
                        (False, "RI_FKey_noaction_upd", 17),
                    )
                ]
            )
        _require(
            connection.execute(
                "SELECT t.tgname,t.tgfoid=to_regprocedure('aep.'||p.proname||'()'),n.nspname,t.tgattr::text,"
                "t.tgdeferrable,t.tginitdeferred,t.tgoldtable,t.tgnewtable FROM pg_trigger t "
                "JOIN pg_proc p ON p.oid=t.tgfoid JOIN pg_namespace n ON n.oid=p.pronamespace "
                "WHERE t.tgrelid=to_regclass(%s) AND NOT t.tgisinternal ORDER BY t.tgname",
                (relation,),
            ).fetchall()
            == sorted(
                (name, True, "aep", "", False, False, None, None)
                for target, name, *_ in human_leases.TRIGGERS
                if target == table
            )
        )
        _require(
            connection.execute(
                "SELECT count(*) FROM pg_rewrite WHERE ev_class=to_regclass(%s)", (relation,)
            ).fetchone()
            == (0,)
        )
    for signature in human_leases.function_bodies(runtime):
        _require(
            connection.execute(
                "SELECT p.proretset,p.proparallel,p.pronargdefaults,p.proargnames,p.prokind,"
                "pg_get_userbyid(p.proowner) FROM pg_proc p WHERE p.oid=to_regprocedure(%s)",
                ("aep." + signature,),
            ).fetchone()
            == (False, "u", 0, None, "f", owner)
        )
        _require(
            connection.execute(
                "SELECT pg_get_userbyid(a.grantee),a.privilege_type,a.is_grantable FROM pg_proc p, "
                "LATERAL aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a "
                "WHERE p.oid=to_regprocedure(%s) AND a.grantee<>p.proowner ORDER BY 1,2",
                ("aep." + signature,),
            ).fetchall()
            == (
                [(runtime, "EXECUTE", False)]
                if signature == "advance_human_lease_floor(text,text)"
                else []
            )
        )
    expected_indexes = {
        "human_lease_user_originals": "CREATE INDEX human_lease_user_originals ON aep.human_identity_leases USING btree (tenant_id, user_id, lease_id)",
        "human_lease_revoke_source": "CREATE INDEX human_lease_revoke_source ON aep.tenant_access_denials USING btree (tenant_id, user_id, (((record ->> 'principal_authorization_revision'::text))::bigint) DESC, event_id) WHERE ((group_id IS NULL) AND (user_id IS NOT NULL) AND ((record ->> 'operation'::text) = 'revoke_access_user_sessions'::text))",
    }
    _require(set(expected_indexes) == set(human_leases.INDEX_DEFINITIONS))
    for name, definition in expected_indexes.items():
        _require(
            connection.execute(
                "SELECT pg_get_indexdef(i.indexrelid,0,false),i.indisunique,i.indisvalid,i.indisready,"
                "i.indislive,i.indimmediate,pg_get_userbyid(c.relowner),c.relpersistence,c.relkind,"
                "c.reloptions,i.indnkeyatts,i.indnatts FROM pg_index i JOIN pg_class c ON c.oid=i.indexrelid "
                "WHERE i.indexrelid=to_regclass(%s)",
                ("aep." + name,),
            ).fetchone()
            == (
                definition,
                False,
                True,
                True,
                True,
                True,
                owner,
                "p",
                "i",
                None,
                3 if name == "human_lease_user_originals" else 4,
                3 if name == "human_lease_user_originals" else 4,
            )
        )


def verify_schema(connection, binding, projection):
    """Exact records plus targeted catalogs; caller holds foundation lock."""
    owner, runtime = binding["owner_role"], binding["runtime_role"]
    origin = projection["origin"]
    _require(type(origin["target_version"]) is int and origin["target_version"] == 62)
    _require(
        type(origin["postconditions_version"]) is int and origin["postconditions_version"] == 12
    )
    _require(
        type(projection["units"]) is list
        and len(projection["units"]) == 62
        and all(type(unit["version"]) is int for unit in projection["units"])
        and [unit["version"] for unit in projection["units"]] == list(range(1, 63))
    )
    _human_leases(connection, owner, runtime)
    _project_evidence(connection, owner, runtime)
    verify_budget_schema(
        connection, owner, runtime, allocation_migration_role=binding["migration_role"]
    )
    verify_allocation_policies(connection, owner, binding["migration_role"])
    verify_repository_schema(connection, owner, runtime)
    verify_artifact_destination_schema(connection, owner, runtime)
    verify_configuration_change_schema(connection, owner, runtime)
    _require(
        connection.execute(
            "SELECT count(*) FROM pg_auth_members WHERE member=to_regrole(%s)", (runtime,)
        ).fetchone()
        == (0,)
    )
    _require(
        connection.execute(
            "SELECT pg_get_userbyid(nspowner) FROM pg_namespace WHERE nspname='aep'"
        ).fetchone()
        == (owner,)
    )
    _require(
        connection.execute(
            "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
            "WHERE n.nspname='aep' AND pg_get_userbyid(c.relowner)<>%s",
            (owner,),
        ).fetchone()
        == (0,)
    )
    _require(
        connection.execute(
            "SELECT count(*) FROM pg_namespace n, LATERAL aclexplode("
            "coalesce(n.nspacl,acldefault('n',n.nspowner))) a "
            "WHERE n.nspname='aep' AND a.grantee=0"
        ).fetchone()
        == (0,)
    )
    _require(
        connection.execute(
            "SELECT has_schema_privilege(%s,'aep','USAGE'),has_schema_privilege(%s,'aep','CREATE')",
            (runtime, runtime),
        ).fetchone()
        == (True, False)
    )
    _require(
        connection.execute(
            "SELECT c.relname,c.relrowsecurity,c.relforcerowsecurity,"
            "EXISTS(SELECT 1 FROM pg_policy p WHERE p.polrelid=c.oid) "
            "FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
            "WHERE n.nspname='aep' AND c.relname=ANY(%s) ORDER BY c.relname",
            (list(RLS_TABLES),),
        ).fetchall()
        == [(name, True, True, True) for name in RLS_TABLES]
    )
    _require(
        connection.execute(
            "SELECT has_column_privilege(%s,'aep.extension_uploads','referenced','UPDATE'), "
            "has_column_privilege(%s,'aep.extension_uploads','receipt','UPDATE')",
            (runtime, runtime),
        ).fetchone()
        == (False, True)
    )
    from ai_support.extensions.installation_migration import FUNCTION_SQL as installation_functions
    from ai_support.extensions.installation_migration import TABLES as installation_tables
    from ai_support.extensions.qualification_migration import (
        FUNCTION_SQL as qualification_functions,
    )
    from ai_support.extensions.qualification_migration import TABLES as qualification_tables

    for name, statement in (installation_functions | qualification_functions).items():
        body = statement.split("AS $$", 1)[1].rsplit("$$", 1)[0]
        _require(
            connection.execute(
                "SELECT p.prosrc,p.prosecdef,p.proconfig,p.provolatile,"
                "p.prorettype::regtype::text,l.lanname,pg_get_userbyid(p.proowner),"
                "NOT EXISTS(SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a "
                "WHERE a.grantee<>p.proowner) FROM pg_proc p JOIN pg_language l ON l.oid=p.prolang "
                "WHERE p.oid=%s::regprocedure",
                ("aep." + name + "()",),
            ).fetchone()
            == (
                body,
                name == "extension_reference_derive",
                ["search_path=pg_catalog"],
                "v",
                "trigger",
                "plpgsql",
                owner,
                True,
            )
        )

    for name in (*installation_tables, *qualification_tables):
        _require(
            connection.execute(
                "SELECT has_table_privilege(%s,%s,'SELECT'),has_table_privilege(%s,%s,'INSERT'),"
                "has_table_privilege(%s,%s,'DELETE'),has_table_privilege(%s,%s,'UPDATE')",
                (runtime, "aep." + name) * 4,
            ).fetchone()
            == (True, True, False, False)
        )
    for name in qualification_tables:
        _qualification_policy(connection, name)
        _require(
            connection.execute(
                "SELECT has_table_privilege(%s,%s,'TRUNCATE'),has_table_privilege(%s,%s,'REFERENCES'),"
                "has_table_privilege(%s,%s,'TRIGGER'),has_table_privilege(%s,%s,'MAINTAIN'),"
                "has_table_privilege(%s,%s,'SELECT WITH GRANT OPTION'),"
                "has_table_privilege(%s,%s,'INSERT WITH GRANT OPTION')",
                (runtime, "aep." + name) * 6,
            ).fetchone()
            == (False, False, False, False, False, False)
        )
        _require(
            connection.execute(
                "SELECT coalesce(array_agg(a.attname ORDER BY a.attname) FILTER "
                "(WHERE has_column_privilege(%s,%s,a.attname,'UPDATE')),ARRAY[]::name[]),"
                "bool_or(has_column_privilege(%s,%s,a.attname,'UPDATE WITH GRANT OPTION') OR "
                "has_column_privilege(%s,%s,a.attname,'SELECT WITH GRANT OPTION') OR "
                "has_column_privilege(%s,%s,a.attname,'INSERT WITH GRANT OPTION') OR "
                "has_column_privilege(%s,%s,a.attname,'REFERENCES')) "
                "FROM pg_attribute a WHERE a.attrelid=%s::regclass AND a.attnum>0 "
                "AND NOT a.attisdropped",
                (runtime, "aep." + name) * 5 + ("aep." + name,),
            ).fetchone()
            == (["worker"] if name == "extension_qualification_claims" else [], False)
        )
        _require(
            connection.execute(
                "SELECT t.tgenabled,t.tgfoid='aep.extension_qualification_guard()'::regprocedure,"
                "t.tgtype,t.tgqual IS NULL,t.tgattr::text='' FROM pg_trigger t "
                "WHERE t.tgrelid=%s::regclass AND t.tgname='qualification_guard' AND NOT t.tgisinternal",
                ("aep." + name,),
            ).fetchone()
            == ("O", True, 23, True, True)
        )
    for name in (*qualification_tables, "extension_upload_attempts"):
        _require(
            connection.execute(
                "SELECT t.tgenabled,t.tgdeferrable,t.tginitdeferred,"
                "t.tgfoid='aep.extension_qualification_consistency()'::regprocedure,"
                "t.tgtype,t.tgqual IS NULL,t.tgattr::text='' FROM pg_trigger t "
                "WHERE t.tgrelid=%s::regclass AND t.tgname='qualification_consistency'",
                ("aep." + name,),
            ).fetchone()
            == ("O", True, True, True, 21, True, True)
        )
    for name in installation_tables:
        _require(
            connection.execute(
                "SELECT t.tgenabled,t.tgfoid='aep.extension_installation_guard()'::regprocedure,"
                "t.tgtype,t.tgqual IS NULL,t.tgattr::text='' FROM pg_trigger t "
                "WHERE t.tgrelid=%s::regclass AND t.tgname='installation_guard' AND NOT t.tgisinternal",
                ("aep." + name,),
            ).fetchone()
            == ("O", True, 23, True, True)
        )
        if name != "extension_scope_heads":
            _require(
                connection.execute(
                    "SELECT t.tgenabled,t.tgdeferrable,t.tginitdeferred,"
                    "t.tgfoid='aep.extension_installation_consistency()'::regprocedure,"
                    "t.tgtype,t.tgqual IS NULL,t.tgattr::text='' FROM pg_trigger t "
                    "WHERE t.tgrelid=%s::regclass AND t.tgname='installation_consistency'",
                    ("aep." + name,),
                ).fetchone()
                == ("O", True, True, True, 21, True, True)
            )
    _require(
        connection.execute(
            "SELECT t.tgenabled,t.tgfoid='aep.extension_reference_derive()'::regprocedure,"
            "t.tgtype,t.tgqual IS NULL,t.tgattr::text='' FROM pg_trigger t "
            "WHERE t.tgrelid='aep.extension_installation_references'::regclass AND t.tgname='reference_derive'"
        ).fetchone()
        == ("O", True, 21, True, True)
    )
    for name in ("extension_uploads", "extension_installation_references"):
        _require(
            connection.execute(
                "SELECT t.tgenabled,t.tgdeferrable,t.tginitdeferred,"
                "t.tgfoid='aep.extension_reference_consistency()'::regprocedure,"
                "t.tgtype,t.tgqual IS NULL,t.tgattr::text='' FROM pg_trigger t "
                "WHERE t.tgrelid=%s::regclass AND t.tgname='reference_consistency'",
                ("aep." + name,),
            ).fetchone()
            == ("O", True, True, True, 21, True, True)
        )
    ledger_name = binding["migration_ledger"].split(".")[-1]
    for name in (ledger_name, CHECKSUMS, PROVENANCE, "local_platforms", "local_journal_pins"):
        _require(
            connection.execute(
                "SELECT c.relkind,c.relpersistence FROM pg_class c JOIN pg_namespace n "
                "ON n.oid=c.relnamespace WHERE n.nspname='aep' AND c.relname=%s",
                (name,),
            ).fetchone()
            == ("r", "p")
        )
    _require(
        _columns(connection, ledger_name)
        == [
            ("version", "int4", True),
            ("applied_at", "timestamptz", True),
        ]
    )
    _require(
        _columns(connection, CHECKSUMS)
        == [
            ("version", "int4", True),
            ("checksum", "text", True),
        ]
    )
    _require(
        connection.execute(
            "SELECT pg_get_constraintdef(oid,false),convalidated,conenforced FROM pg_constraint "
            "WHERE conrelid='aep.application_migration_checksums'::regclass "
            "AND conname='application_migration_checksums_version_check'"
        ).fetchall()
        == [("CHECK (((version >= 1) AND (version <= 62)))", True, True)]
    )
    _require(
        _columns(connection, PROVENANCE)
        == [
            ("singleton", "bool", True),
            ("origin", "jsonb", True),
        ]
    )
    _require(
        _columns(connection, "local_platforms")
        == [
            ("deployment_id", "text", True),
            ("environment_id", "text", True),
            ("recovery_generation", "text", True),
            ("completed_enrollment", "bool", True),
            ("epoch", "int8", True),
            ("sequence", "int8", True),
            ("head_sha256", "text", True),
            ("original_installation", "jsonb", False),
            ("mutation_seal", "jsonb", False),
        ]
    )
    _require(
        _columns(connection, "local_journal_pins")
        == [
            ("deployment_id", "text", True),
            ("environment_id", "text", True),
            ("recovery_generation", "text", True),
            ("record", "jsonb", True),
        ]
    )
    for name, columns in (
        (ledger_name, {"version"}),
        (CHECKSUMS, {"version", "checksum"}),
        (PROVENANCE, {"singleton", "origin"}),
    ):
        _runtime_metadata_reads(connection, runtime, name, columns)
        _public_excluded(connection, name)
    _require(
        connection.execute(
            "SELECT has_table_privilege(%s,'aep.local_platforms','SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,MAINTAIN'),"
            "has_column_privilege(%s,'aep.local_platforms','original_installation','SELECT'),"
            "has_column_privilege(%s,'aep.local_platforms','original_installation','SELECT WITH GRANT OPTION'),"
            "has_column_privilege(%s,'aep.local_platforms','original_installation','INSERT,UPDATE,REFERENCES')",
            (runtime, runtime, runtime, runtime),
        ).fetchone()
        == (False, True, False, False)
    )
    _public_excluded(connection, "local_platforms")
    ledger = sql.Identifier("aep", ledger_name)
    _require(
        connection.execute(
            sql.SQL("SELECT version FROM {} ORDER BY version").format(ledger)
        ).fetchall()
        == [(unit["version"],) for unit in projection["units"]]
    )
    _require(
        connection.execute(
            "SELECT version,checksum FROM aep.application_migration_checksums ORDER BY version"
        ).fetchall()
        == [(unit["version"], unit["checksum"]) for unit in projection["units"]]
    )
    _require(
        connection.execute("SELECT singleton,origin FROM aep.application_schema_origin").fetchall()
        == [(True, projection["origin"])]
    )
    # tgtype bits: ROW=1, BEFORE=2, INSERT=4, DELETE=8, UPDATE=16, TRUNCATE=32.
    _guard(
        connection, "local_platforms", "original_installation", "local_original_guard", 31, owner
    )
    _guard(
        connection, "local_journal_pins", "original_installation", "local_original_guard", 7, owner
    )
    for name in (CHECKSUMS, PROVENANCE):
        _guard(connection, name, "immutable_schema_origin", "immutable_schema_origin", 62, owner)
    verify_seal(connection, owner, runtime)


def create_schema(connection, binding, projection):
    """Single fresh transaction only; no existing-schema path or internal commit."""
    _require(connection.info.transaction_status == TransactionStatus.INTRANS)
    require_absent(connection)
    runtime = sql.Identifier(binding["runtime_role"])
    ledger = sql.Identifier("aep", binding["migration_ledger"].split(".")[-1])
    connection.execute("CREATE SCHEMA aep")
    connection.execute("REVOKE ALL ON SCHEMA public FROM PUBLIC")
    connection.execute("REVOKE ALL ON SCHEMA aep FROM PUBLIC")
    connection.execute(sql.SQL("GRANT USAGE ON SCHEMA aep TO {}").format(runtime))
    connection.execute(
        sql.SQL(
            "CREATE TABLE {} (version integer PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
        ).format(ledger)
    )
    migrate_application(connection, ledger, binding["runtime_role"])
    connection.execute(
        "CREATE TABLE aep.application_migration_checksums ("
        "version integer PRIMARY KEY CHECK(version BETWEEN 1 AND 62), "
        "checksum text NOT NULL CHECK(checksum ~ '^[a-f0-9]{64}$'))"
    )
    connection.execute(
        "CREATE TABLE aep.application_schema_origin ("
        "singleton boolean PRIMARY KEY CHECK(singleton), origin jsonb NOT NULL "
        "CHECK(jsonb_typeof(origin)='object' AND octet_length(origin::text)<=16384))"
    )
    with connection.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO aep.application_migration_checksums VALUES (%s,%s)",
            [(unit["version"], unit["checksum"]) for unit in projection["units"]],
        )
    connection.execute(
        "INSERT INTO aep.application_schema_origin VALUES (true,%s)", (Jsonb(projection["origin"]),)
    )
    connection.execute("""CREATE FUNCTION aep.immutable_schema_origin() RETURNS trigger
      LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
      BEGIN RAISE EXCEPTION 'Immutable schema provenance'; END $$""")
    connection.execute("REVOKE ALL ON FUNCTION aep.immutable_schema_origin() FROM PUBLIC")
    for name in (CHECKSUMS, PROVENANCE):
        connection.execute(
            sql.SQL("REVOKE ALL ON {} FROM PUBLIC, {}").format(sql.Identifier("aep", name), runtime)
        )
        connection.execute(
            sql.SQL(
                "CREATE TRIGGER immutable_schema_origin BEFORE INSERT OR UPDATE "
                "OR DELETE OR TRUNCATE ON {} FOR EACH STATEMENT "
                "EXECUTE FUNCTION aep.immutable_schema_origin()"
            ).format(sql.Identifier("aep", name))
        )
    # Fresh-only postconditions v12; historical migration source stays immutable.
    create_seal(connection, binding["runtime_role"])
    for table, columns in (
        (ledger, ("version",)),
        (sql.Identifier("aep", CHECKSUMS), ("version", "checksum")),
        (sql.Identifier("aep", PROVENANCE), ("singleton", "origin")),
        (sql.Identifier("aep", "local_platforms"), ("original_installation",)),
    ):
        connection.execute(
            sql.SQL("GRANT SELECT ({}) ON {} TO {}").format(
                sql.SQL(",").join(map(sql.Identifier, columns)), table, runtime
            )
        )
    verify_schema(connection, binding, projection)
