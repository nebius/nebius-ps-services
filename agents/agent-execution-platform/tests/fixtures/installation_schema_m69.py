"""Fresh-only authenticated application schema and fixed version-nineteen predicates.

The private lifecycle owns dispatch. These transaction-local functions never
adopt, repair, upgrade or authorize an existing schema.
"""

import re

from psycopg import sql
from psycopg.pq import TransactionStatus
from psycopg.types.json import Jsonb

from ai_support.db import human_leases_migration as human_leases
from ai_support.db.application_migrations import migrate_application
from ai_support.db.mutation_seal import create_seal, verify_seal

CHECKSUMS = "application_migration_checksums"
PROVENANCE = "application_schema_origin"

# Fixed postconditions v19: M1-M69 source-owned RLS relations, including the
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
    "agent_invocation_heads",
    "agent_invocation_originals",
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
    "domain_enrollment_head",
    "domain_enrollment_operations",
    "domain_enrollment_tail",
    "duty_assignment_heads",
    "duty_assignment_originals",
    "duty_policy_heads",
    "duty_policy_originals",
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
    "project_agent_default_heads",
    "project_agent_default_members",
    "project_agent_default_revisions",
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


def _application_authority(connection, binding):
    _require(connection.info.transaction_status == TransactionStatus.INTRANS)
    _require(binding["database_name"] == "application_db")
    _require(
        connection.execute("SELECT current_user,session_user,current_database()").fetchone()
        == (binding["owner_role"], binding["migration_role"], binding["database_name"])
    )


def verify_application_catalog(connection, binding):
    """Fixed current migration catalog, separate from original custody."""
    from ai_support.deployment_control.c10_accounting_predecessor_schema import (
        verify_migration_catalog,
    )

    verify_migration_catalog(connection, binding)


def verify_schema(connection, binding, projection):
    """Exact records plus targeted catalogs; caller holds foundation lock."""
    owner, runtime = binding["owner_role"], binding["runtime_role"]
    origin = projection["origin"]
    _require(type(origin["target_version"]) is int and origin["target_version"] == 69)
    _require(
        type(origin["postconditions_version"]) is int and origin["postconditions_version"] == 19
    )
    _require(
        type(projection["units"]) is list
        and len(projection["units"]) == 69
        and all(type(unit["version"]) is int for unit in projection["units"])
        and [unit["version"] for unit in projection["units"]] == list(range(1, 70))
    )
    _application_authority(connection, binding)
    # Observation uses a fresh connection too; retain the Case verifier's fixed
    # catalog resolution without changing catalog contents or replaying DDL.
    connection.execute("SET LOCAL search_path=pg_catalog")
    verify_application_catalog(connection, binding)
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
        == [("CHECK (((version >= 1) AND (version <= 69)))", True, True)]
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
    migrate_application(connection, ledger, binding)
    connection.execute(
        "CREATE TABLE aep.application_migration_checksums ("
        "version integer PRIMARY KEY CHECK(version BETWEEN 1 AND 69), "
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
    # Fresh-only postconditions v18; historical migration source stays immutable.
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


# TEST-ONLY HISTORICAL FIXTURE. The complete preceding schema owner is retained
# byte-for-byte. This source-backed synthetic projection has no authenticated
# wheel, release, installation authority or current installed dispatch claim.
# Never derive it from the latest domain profile or an observed database.
RETAINED_OWNER_BYTES = 39801
RETAINED_OWNER_SHA256 = "2dbc8dc42c2fa724317c321fcd3975806bda54c3b48323bbd451e1b3661a2023"
HISTORICAL_INVENTORY_SHA256 = "ac11452eccd1f5e31128c2cc9bc856e56b3e4911aa97109c01be825f699e88d7"
HISTORICAL_INVENTORY_CANONICAL_SHA256 = (
    "7f32acc960ce321baed3336afb9b068f54def848aa0e96f9e15133dd756c40d5"
)
HISTORICAL_SOURCES = {
    "ai_support/__init__.py": (
        40,
        "35f2d577eb7fb28108104c26e6bdeca67f982b5ef70e4ea330cb3e3a917f638c",
    ),
    "ai_support/access/assignment_migration.py": (
        10924,
        "0885a54742a10f9609bd661c4cedb7f2b15d120d1e211f05957c2ee52a50979f",
    ),
    "ai_support/access/audience_migration.py": (
        4880,
        "ae6cc3a09b985d6bf996f14153b60bc3b8f8a632c22407d4c6bcca3016292b1d",
    ),
    "ai_support/access/catalog_migration.py": (
        7966,
        "1ec437f41566ad002a34b238fe4ff95f62a3401eb103210e5717ad9dd630b6ed",
    ),
    "ai_support/access/migration.py": (
        3583,
        "ca3922c3bb80cb06570a60cbc9ab403279b30dafdf1e957672fc917da1783f95",
    ),
    "ai_support/access/role_migration.py": (
        11651,
        "05ead89781b681d4688d5a569f962dc1a83a6090f0a466aa6171491fd8b80680",
    ),
    "ai_support/access/tenant_migration.py": (
        3800,
        "a87e53f0cff716bc7d753eee4558d9c80b7fd808160aa88832dabb18099f6b2c",
    ),
    "ai_support/access/user_session_migration.py": (
        7808,
        "50e17adca982d4a4cbed86efdabc985e1fa640b31556e9302954393e18d2320a",
    ),
    "ai_support/agents/__init__.py": (
        76,
        "b5ce33ae51f0841824d7c4de001e1b9fc1f4e2eab5ad388401b12da3c560f7f0",
    ),
    "ai_support/agents/duty_assignment_forward.py": (
        1666,
        "0d3260b4c6a18573a2d3c676dfa27682d74264425caf679570e0eb5e4a712d78",
    ),
    "ai_support/agents/duty_assignment_schema.py": (
        27958,
        "e10cea0368d3938770ea525612f9f1ad75c3c615e83698dcac7fed95c2da9cad",
    ),
    "ai_support/agents/duty_policy.py": (
        4450,
        "e6302fa21d4586f942d995be8bc763e081ddffb8734be1df939c4f587f6d87a8",
    ),
    "ai_support/agents/duty_policy_catalog.py": (
        57798,
        "cf2813f7c2c2d846af614d488ee77dd058aaa86bac0e7e088c87dc5780f524a4",
    ),
    "ai_support/agents/duty_policy_migration.py": (
        1075,
        "b74a6b63240b349fd3b61c91d74603525fc9c09a93749d449871c005b4c859de",
    ),
    "ai_support/agents/duty_policy_schema.py": (
        17901,
        "779f698010b57a34a7c7a75a2a33115ebe1cf4fa8c5851f7169c1787b88968b6",
    ),
    "ai_support/agents/invocation_catalog.py": (
        8671,
        "e087b6e6df02e35615c9682aecbbc1b55263403db5c3107a2982c4dfed33f37f",
    ),
    "ai_support/agents/invocation_migration.py": (
        2197,
        "a6af21bdab50116ae6072d7f3445b90d7fa6168ae0b5207ab42c758dc7dc2b90",
    ),
    "ai_support/agents/invocation_predecessor_schema.py": (
        877,
        "e07b1f54d8d9e4098ed1f8d3b26e6c1ff13aa2c95319bfe4a12d9b7eb77ea74d",
    ),
    "ai_support/agents/invocation_schema.py": (
        24242,
        "238ec73840f184df0ae5d4a618535ade7b1ea83463ad96587b67384c4e360ebf",
    ),
    "ai_support/agents/migration.py": (
        3272,
        "bc1fa364942e271727f1ede9d322858844ca3c9523206219a911dd397de213f8",
    ),
    "ai_support/agents/tool_setup_migration.py": (
        2336,
        "16b31029c68653881e96122f90e0cd062b6c2ccfd0b431e604ab0dc316277725",
    ),
    "ai_support/artifact_destinations/__init__.py": (
        75,
        "5c0709d669420dc257d5665c5909459de8d7a26018e3458d0952b01ff56e5cba",
    ),
    "ai_support/artifact_destinations/migration.py": (
        12912,
        "65602d0188fbcd377a34c8f9210a60812ed871655e76f7c0c949a02c280157b1",
    ),
    "ai_support/artifact_destinations/schema.py": (
        11051,
        "16e05a0d420e69804faaf4ce04aefa528c73e32f673a9cf2d0ae002b21bace11",
    ),
    "ai_support/cases/application_migration.py": (
        16189,
        "235f72b33c2eea657d11a03b3701cbed2fc7faf643d4671a20a211c803954580",
    ),
    "ai_support/cases/cancellation_migration.py": (
        22568,
        "0aaba5023474a0aa5a2ba61ab67bd29cd13f00b80f21900fef205ab106eda0e0",
    ),
    "ai_support/cases/message_application_migration.py": (
        22740,
        "9574fb8aa91b986d8df508c01673ac8d16c675c635f2e1380e369ccfd2f6f02f",
    ),
    "ai_support/cases/message_migration.py": (
        8314,
        "eca4cfdcb156ae957c626c7f7bd4224fdc279ccd83d09d14be68fd2305ecb065",
    ),
    "ai_support/cases/migration.py": (
        13594,
        "6bb1dac52b0206eb7e7aee7f2859fe5371020610bfea9ae44fcb466bf19af8a4",
    ),
    "ai_support/cloud_workspaces/lifecycle_migration.py": (
        18342,
        "998d2fd07d846871a79eafdc35e4365e5f986bee82ee810443c7cb7ad761c4c9",
    ),
    "ai_support/cloud_workspaces/migration.py": (
        5014,
        "d2a336e1341e5c4c8bdbb4b50c3b2c26098aea58376bd931cb1be99daa446152",
    ),
    "ai_support/cloud_workspaces/retained_lifecycle_migration.py": (
        8087,
        "a98e5614184824128b586331eeee754b642190dff67cbb16fafec600ff30086d",
    ),
    "ai_support/cloud_workspaces/specification_migration.py": (
        3445,
        "1247df782513b311e3aa4af530cef2a99e770d5ba02881fdca3acffbfdcf100f",
    ),
    "ai_support/cloud_workspaces/specification_readiness_migration.py": (
        5103,
        "31bfcf1138f22f8fdd7e6217d6f293a754a281b75e141e75f2b7e840b8f10234",
    ),
    "ai_support/cloud_workspaces/upload_migration.py": (
        11666,
        "e73bf5f10b70e0dd5beee7e734dcb6061129ef1c26c99d786ef84844bf4b4ade",
    ),
    "ai_support/contracts.py": (
        3785,
        "cc5286856d6f1cc5f87304bc3256261828434344d91c54ac4d82805c683b6958",
    ),
    "ai_support/credential_connections/disconnection_migration.py": (
        13032,
        "904f6e614eff3e8db8f114fef4dd32240e036ffe5270382a66ba9413092a4569",
    ),
    "ai_support/credential_connections/migration.py": (
        5858,
        "d7fe7beffe94a2184b69b25955f95517085842a73ee9f4338e27d3deb2085921",
    ),
    "ai_support/db/__init__.py": (
        43,
        "47d7a8d3b0158964cfb9024ec9742f0dea8de86892ef7e5a2029bbe210ca93fc",
    ),
    "ai_support/db/allocation_inventory_migration.py": (
        5145,
        "4b46c05d9995c268b395c6c2891a36ffc9a3b9052522ee2eff092b3369f49ae6",
    ),
    "ai_support/db/foundation_migration.py": (
        7641,
        "6babb54b817666052088c882b0e3ffe79b5a13ece34d7b2652bb33bdc007eede",
    ),
    "ai_support/db/human_leases_migration.py": (
        37505,
        "e4f95f33ba9be503746c27e8044d4942f833f0b368ddee38cb5dea3b143725b8",
    ),
    "ai_support/db/login_migration.py": (
        618,
        "d44eb040df5c363eaf76fec380d2acd4cc284585e20b9d615191c37b86df722c",
    ),
    "ai_support/db/session_activity_migration.py": (
        1724,
        "d3038bdf45be3cd35dbf8c08398afc3b8b8fb2d353606a3b0a1bf1124f6d474b",
    ),
    "ai_support/deployment_control/__init__.py": (
        77,
        "28d12ccf96205997cafa4bb004b5b60a1114ff7017a8c5922f18ac22af8a9004",
    ),
    "ai_support/deployment_control/c10_accounting_catalog.py": (
        11101,
        "31d5343c25b26fe18a9764ee0e12de7ebec27118ef746df9d0bc1b00c687da08",
    ),
    "ai_support/deployment_control/c10_accounting_migration.py": (
        1685,
        "98d7063962308fd68304e9601315e9748c5a8ea5a10e23c4b10011bb4ea66cf5",
    ),
    "ai_support/deployment_control/c10_accounting_predecessor_schema.py": (
        694,
        "c4ed261378a0fb8d3d72a56d80e016a642d7b420b98143cb7eeee58be195ba93",
    ),
    "ai_support/deployment_control/c10_accounting_schema.py": (
        1097,
        "7b017c9c13b3f11a5fdf6079ad68d9c56b4810cddee59b384c6cd4c8287d3fa0",
    ),
    "ai_support/deployment_control/configuration_evidence_migration.py": (
        4196,
        "c432af9accb5bd84b763a525943179e2a408641e01cb849e599630d2b15fb13c",
    ),
    "ai_support/deployment_control/configuration_publication_migration.py": (
        13062,
        "0da6417702757130f641ab45b7e40d05d2bc6721e1c6a7f4d9d5710f9cb0ff34",
    ),
    "ai_support/deployment_control/inputs.py": (
        5269,
        "383a88359b9313bfe941d4be9e7195fb1eaa7842b4fe29991830314ba646749a",
    ),
    "ai_support/deployment_control/migration.py": (
        3956,
        "52c7730fddf0631c0989441b8004f03ad2f5f60424bda572df7ca9f82dee295c",
    ),
    "ai_support/deployment_control/ownership_inputs.py": (
        5190,
        "3dcac807d30eea8e5ed70b5e395c4b4c56b1c95ebdda5a0c655da98083df8104",
    ),
    "ai_support/deployment_control/transport.py": (
        4001,
        "fa52248e8d6efda0d13f6530c6fd1b59ae8f6ed3665f16c6ff892d926df9a974",
    ),
    "ai_support/deployment_control/worker_credential_contract.py": (
        13717,
        "cc65df57780700fb6219bda950bfa11864e0ad470cbe919ddfcdf7e6764d6583",
    ),
    "ai_support/deployment_control/worker_inputs.py": (
        5261,
        "5f355800499f95a9903c43bdf0fddf6fe0b4c47aec252f6defa824a1c84bcd29",
    ),
    "ai_support/deployment_control/worker_purposes.py": (
        1835,
        "7a9150a78c2a2437cad1d069add69dc55b623aa01e9ca277ba2df3b8ffe97551",
    ),
    "ai_support/deployment_control/worker_registration_forward.py": (
        1427,
        "83a91e27d4e543a9283616473237374c177243397c10b0a798abe3fbb3587a12",
    ),
    "ai_support/deployment_control/worker_registration_migration.py": (
        7645,
        "525e2108d1c6308f04d8af7c1fb8d4358a82a08d8e13f921a5e8dfc4a49ce0d3",
    ),
    "ai_support/deployment_control/worker_registration_records.py": (
        19803,
        "81696f947d76a7be7d73e64458d22d23d834ae1fcd3e88435670f4344866236f",
    ),
    "ai_support/deployment_control/worker_registration_schema.py": (
        16065,
        "3df07f127190cad71689daaafb7c6bfda696d6550e421dc35b12a946205d9e5e",
    ),
    "ai_support/domain_budgets/__init__.py": (
        85,
        "8c664e3205e8e27e1fd83fb3b02f6ba1e3e4b8088606995b622938ce1b3c9483",
    ),
    "ai_support/domain_budgets/enrollment_forward.py": (
        4287,
        "7bcc5eb5650fcbb52ad49730fd2e15384bae73d60a4be6032731b9389ee56c9b",
    ),
    "ai_support/domain_budgets/enrollment_guard.py": (
        4845,
        "31b0eae37e54682ae001c5e808e7a15a6f4f0a091786a29f78691e524543c35b",
    ),
    "ai_support/domain_budgets/enrollment_migration.py": (
        9828,
        "fa75f179f0893ce2564f8d30a57a63f6c42fed9871e4462f3985ab7c5e1e7ccb",
    ),
    "ai_support/domain_budgets/enrollment_predecessor_schema.py": (
        86662,
        "1211614bee7b7b604470ccb501218099a145befaa075177560f9e2b17bec2393",
    ),
    "ai_support/domain_budgets/enrollment_records.py": (
        6858,
        "11db311938a0840e298b36f1ec5fd8690d2f7c07d4186243251a5180cab81ba1",
    ),
    "ai_support/domain_budgets/enrollment_schema.py": (
        11886,
        "8bc66f07480796b5e457cfb4da3d2ec7159b04686aba3cc798846c0a81a55fab",
    ),
    "ai_support/domain_budgets/migration.py": (
        9130,
        "0f8bddd5f1fa79bfcb3daef4daebcc1bdaff67652bfc6e9dcedd36644f3f3453",
    ),
    "ai_support/domain_budgets/schema.py": (
        10010,
        "d9ac687809d9fbb75f147546383c02ae537a08fe1c465ccbe3d92241792121c8",
    ),
    "ai_support/domain_budgets/transitions.py": (
        16486,
        "0ef776b2328ab51fd1fbdbb8b269a9d42e6ebfe57d713238b01cfb3372e7a0eb",
    ),
    "ai_support/extensions/__init__.py": (
        82,
        "ed03f8c12b13eb23bda300e483542fc96af61a46e31b88d9764bf4e412bb252d",
    ),
    "ai_support/extensions/installation_migration.py": (
        19809,
        "3a5f7baf07497f5dc2bddbe59a8051cfc4aa82a1a76beca15ede79e7cebbe90a",
    ),
    "ai_support/extensions/qualification_migration.py": (
        36707,
        "b8ca78cf9185f956cd71efde9ea66b6311e70dd38fdf0e1da3ad5d9109880a35",
    ),
    "ai_support/extensions/upload_migration.py": (
        11941,
        "30b59de43a76d6c548a4ce90f722702f2ea744673bb7353114311d1d2d9f8cd3",
    ),
    "ai_support/federation_drafts/activation_migration.py": (
        2646,
        "9b2284263a85c70a30c61fe12719209fc488cad9c4566d108064967bf9bde7a6",
    ),
    "ai_support/federation_drafts/credential_migration.py": (
        3899,
        "0bda0e2dbd79bc0040212e8b44df19d7d3e343b6af266126f9cfd72c730f6eb9",
    ),
    "ai_support/federation_drafts/disablement_migration.py": (
        5234,
        "c5ce513502fd2e058b94a769dc5d406e3bae0057e0ed66a10bf17343c897f759",
    ),
    "ai_support/federation_drafts/migration.py": (
        6809,
        "d4b9775eca6c77a56feaf8a7aa8023df5fc2ad109b2c54909f0c1583744a3fd9",
    ),
    "ai_support/federation_drafts/test_migration.py": (
        4403,
        "823a752713bbe6399c5c8c2300af6e413dd486475382baf2740964e55d953bc8",
    ),
    "ai_support/integration_identities/migration.py": (
        2632,
        "7c218e493e0fe2ceff3e599cfd9575ba40522811a8dd49a1a4c9245fd38cea0e",
    ),
    "ai_support/local_operators/authentication_migration.py": (
        20738,
        "83c66e2a9185e879d3720842fba469e084a87de15a43042ec8235d7795989f66",
    ),
    "ai_support/local_operators/installation_migration.py": (
        8590,
        "e7b30de415f6e6b4d679bf74435acdd4ba501f09336deecd9a860067f00f3370",
    ),
    "ai_support/local_operators/journal_migration.py": (
        16158,
        "08c495b505e90a053e9dc38ae17fd90cd0f1a7e63a825c2a16d017b9b13cf03d",
    ),
    "ai_support/local_operators/migration.py": (
        10372,
        "049f5eb8fdb7545b19f70de8835d0c48b431e6c12c019c5551ce3c0843a14d60",
    ),
    "ai_support/model_configurations/disablement_migration.py": (
        9930,
        "eb807710471773b27ca542e27acc5c1e59d779602aeaccb8cb29e9a85b075add",
    ),
    "ai_support/model_configurations/migration.py": (
        4129,
        "79ff4ff030dec23c803f582c5ab6c89768f05996b58802b5ad0c962cac611b86",
    ),
    "ai_support/model_configurations/qualification_migration.py": (
        8052,
        "26a6e9fbc6eb193cb70b9a38971aa90e7f55356b7dbae47c8b7388f08f2bf340",
    ),
    "ai_support/model_connections/catalog_migration.py": (
        8890,
        "6573f2bf534836f590e9992a8110b1c0da253d4cc134d2abb76a411011a2959e",
    ),
    "ai_support/model_connections/credential_migration.py": (
        5592,
        "9728bb8d64bc320963ebcb95f3a35e68ce9baed8f7832a1c08a11b8278ddb052",
    ),
    "ai_support/model_connections/disablement_migration.py": (
        16698,
        "47c380cea7ed6c5b25c11f9e331cfc689e9609d8646dda54ff5c4164f86444a5",
    ),
    "ai_support/model_connections/migration.py": (
        6949,
        "376a6bca329a16b10857000f570d325e8806034af34b9da732df760366b21051",
    ),
    "ai_support/model_defaults_migration.py": (
        33876,
        "83c4b51ae56c5a2d6c56317c527e70912cf0b54afd95a3fc40a9c4732feb681e",
    ),
    "ai_support/model_gateway/migration.py": (
        10149,
        "6f3b63b19cfee0df3e2d73ac925ceb9710f2348bc5778b91e4321c700dd213bd",
    ),
    "ai_support/native_profiles/__init__.py": (
        61,
        "fcd4eb4a9e5bd5222909583592c73616813b28fb398741e222e2d14ccfd1c23b",
    ),
    "ai_support/native_profiles/change_migration.py": (
        14931,
        "00a597d3ff825f87eb9bc27454ee90ad8fa8f5e1f4e8f0da3b2e2b03244218c4",
    ),
    "ai_support/native_profiles/change_schema.py": (
        10104,
        "b29672dc8d5cb5f04e2b479a5a85bf402b9988d90a4f19d5ccd102bf0ec155a0",
    ),
    "ai_support/native_profiles/disablement_migration.py": (
        12784,
        "7c7b92ba9fcd43ef1a9c48fa0c6d62ec41e86cc490b150657f76756be65826e3",
    ),
    "ai_support/native_profiles/migration.py": (
        9022,
        "ae5133fa2570c1f588e32f8d85e1bea19f2c7d189b89982f68face980fc183bf",
    ),
    "ai_support/native_profiles/review_evidence_migration.py": (
        6295,
        "1ce34ce52f835319d5ca032d7a509e618614f5acc70b8a460f53e8e709274414",
    ),
    "ai_support/repositories/__init__.py": (
        70,
        "03f8c30b4183e3e7ecef335cd586a0b2dd235b73ec5a22ab286d7c367b19b711",
    ),
    "ai_support/repositories/migration.py": (
        13207,
        "7a9deabe1b03257e62c8e662c0df9dc0d6ad81a04bbc7e8cf82af8504b0b166a",
    ),
    "ai_support/repositories/schema.py": (
        10870,
        "f1def356ed552d06d179d5dfc0602063ea9aaf45ea0af8d5bf1ad2bdfbcb94ab",
    ),
    "ai_support/resource_reservations/migration.py": (
        10109,
        "a447592c67eb62705ede24e849792c5fb2ea7de358d00df29d04c59fb1935fbe",
    ),
    "ai_support/specialist_contracts.py": (
        16346,
        "89e80adeef2cfbee40e414b0df9c9c7d43922671b004e9254265a71bbad287c1",
    ),
    "ai_support/task_graphs/migration.py": (
        3607,
        "d931b4d3e44577d192855295aa6a1644719b2f1661a9cb6e0ee11d2b60774625",
    ),
    "ai_support/task_permissions/migration.py": (
        4901,
        "3698555cb1a78d84e00203ca2acd495e3ce81cde97a9de9c00b18b5113a9fed0",
    ),
}
HISTORICAL_UNITS = (
    (
        1,
        "ai_support.db.foundation_migration:migrate_foundation",
        ("ai_support/db/foundation_migration.py",),
        "bb948c9b19a813559df1868668cd8b7f6f6e7af4e5c5fa4c55f2e62393e97371",
    ),
    (
        2,
        "ai_support.task_permissions.migration:migrate_permissions",
        ("ai_support/task_permissions/migration.py",),
        "aca645c74e1bb42c2d220810139daa74dc73f1b4d591ff019e284379ccdceba5",
    ),
    (
        3,
        "ai_support.access.migration:migrate_access",
        ("ai_support/access/migration.py",),
        "f28d3d1626a9eb784e028f491fb91da42bb219dc808eaec9c90802d7bc035933",
    ),
    (
        4,
        "ai_support.db.foundation_migration:migrate_credential_location",
        ("ai_support/db/foundation_migration.py",),
        "f474227836ab40d61795edf41f11c7dc5e42b26b03b11ae1bc53f31123e5d647",
    ),
    (
        5,
        "ai_support.db.login_migration:migrate_login",
        ("ai_support/db/login_migration.py",),
        "bdca42cfadbe8236a969247c41f4b250cb5aa8c9495ae6920dd9b3bd20f228e7",
    ),
    (
        6,
        "ai_support.agents.migration:migrate_agents",
        ("ai_support/agents/migration.py",),
        "5945bd8575effc3e237d8714cf2fa5e8504b902a53b289a724b6403823f97493",
    ),
    (
        7,
        "ai_support.model_connections.migration:migrate_models",
        ("ai_support/model_connections/migration.py",),
        "e6a3e17c6323866b160f11adb41d151068dc359985c55a72d7c15a2a1d0beef4",
    ),
    (
        8,
        "ai_support.federation_drafts.migration:migrate_federation",
        ("ai_support/federation_drafts/migration.py",),
        "9982ff492ef414b6c99b5f780444470ba1f43ee370a923e51a621f373d377b12",
    ),
    (
        9,
        "ai_support.federation_drafts.credential_migration:migrate_federation_credentials",
        ("ai_support/federation_drafts/credential_migration.py",),
        "87255e943f5c1f09817d3d01c82ff1d65d0236f20db22f5311deb651341533a0",
    ),
    (
        10,
        "ai_support.cloud_workspaces.migration:migrate_cloud_workspaces",
        ("ai_support/cloud_workspaces/migration.py",),
        "70e44f419a0f29db379bd3a7540d640fe8eadb7897b735547f0a27f93ffb0d82",
    ),
    (
        11,
        "ai_support.model_configurations.migration:migrate_model_configurations",
        ("ai_support/model_configurations/migration.py",),
        "49f54e2df0b598694e741e6005bac4645c06c65a9c12263c828093030dc5a62b",
    ),
    (
        12,
        "ai_support.access.tenant_migration:migrate_tenant_access",
        ("ai_support/access/tenant_migration.py",),
        "e99896f2dbb4a59f3c861b50f8ba1340b863ff53b21a97f74ae61837918d6d79",
    ),
    (
        13,
        "ai_support.cloud_workspaces.upload_migration:migrate_workspace_uploads",
        ("ai_support/cloud_workspaces/upload_migration.py",),
        "7d0fddf5872c2609ef6bf98f915a5c83838a7d79115319066a05a5609106e354",
    ),
    (
        14,
        "ai_support.model_connections.credential_migration:migrate_model_credentials",
        ("ai_support/model_connections/credential_migration.py",),
        "4c68fdfdff4f2c64aaa460b2288867ca202a6c57a283c22e5b604302f1369306",
    ),
    (
        15,
        "ai_support.deployment_control.migration:migrate_deployment_identity",
        ("ai_support/deployment_control/migration.py",),
        "e655c0fac68e84e7a448e7ad4c78b212566be210523f83986a041ac9911328c3",
    ),
    (
        16,
        "ai_support.access.catalog_migration:migrate_tenant_catalog",
        ("ai_support/access/catalog_migration.py",),
        "350d011fba070e475a5be5051c3343c132c349b623cf572285d0c696a697d965",
    ),
    (
        17,
        "ai_support.cloud_workspaces.specification_migration:migrate_workspace_specifications",
        ("ai_support/cloud_workspaces/specification_migration.py",),
        "2a9bca8c634e1f12dede8a0cac937b7058fdf0f4daa35de50ade7516924f40e0",
    ),
    (
        18,
        "ai_support.integration_identities.migration:migrate_integration_identities",
        ("ai_support/integration_identities/migration.py",),
        "c6cdad875ac0bb20996593e7bd688e64ae2746a530edc28cfdff83ff8ffd4ae2",
    ),
    (
        19,
        "ai_support.access.assignment_migration:migrate_tenant_assignments",
        ("ai_support/access/assignment_migration.py",),
        "3ca7ad9c77e52ea91bba223a551c62bb7ae639dcaf2ac8d9da597bc72f36c00f",
    ),
    (
        20,
        "ai_support.federation_drafts.test_migration:migrate_federation_tests",
        ("ai_support/federation_drafts/test_migration.py",),
        "21435c0773e92dc6729fc62e5bb630a8775a8114423566a678cb31874fbb4bc0",
    ),
    (
        21,
        "ai_support.federation_drafts.activation_migration:migrate_federation_activation",
        ("ai_support/federation_drafts/activation_migration.py",),
        "aab99bb673d0deb14ae585655a497026684f4d5e03040a2f64a642c09ff29b65",
    ),
    (
        22,
        "ai_support.credential_connections.migration:migrate_connection_reservations",
        ("ai_support/credential_connections/migration.py",),
        "1720f8ce3261f6f554c0ca060d6c1fbe8dc0e67101caf45693fa5e2e14fac341",
    ),
    (
        23,
        "ai_support.cloud_workspaces.specification_readiness_migration:migrate_specification_readiness",
        ("ai_support/cloud_workspaces/specification_readiness_migration.py",),
        "9c19a0b4c7b6d3aac07dbbf869958095665b15d7ef34d982182c8e269ad5d1de",
    ),
    (
        24,
        "ai_support.native_profiles.migration:migrate_native_profiles",
        ("ai_support/native_profiles/migration.py",),
        "449e54b599aa2706005a30e7bafd4d18b61df17aa3140cb83a0f0ddfee93382c",
    ),
    (
        25,
        "ai_support.local_operators.migration:migrate_local_operators",
        ("ai_support/local_operators/migration.py",),
        "5585f6ffe22111b5560fa8edc7f49f617c1791357bdf49f7097aeaa17edc3fe2",
    ),
    (
        26,
        "ai_support.local_operators.authentication_migration:migrate_local_authentication",
        ("ai_support/local_operators/authentication_migration.py",),
        "7e8db7ca72246c4e39df6a3852fa11aec404a8802e9aa8ed9ceb33407b57b51c",
    ),
    (
        27,
        "ai_support.cases.migration:migrate_cases",
        ("ai_support/cases/migration.py",),
        "f6e81adc6ef9bac06cca94faef05adb7882fafbd88f8689a03779d0e79d5057a",
    ),
    (
        28,
        "ai_support.local_operators.journal_migration:migrate_local_journal",
        ("ai_support/local_operators/journal_migration.py",),
        "2b0f2a30d66058fd564adcf089e9eab808d9edf060e16823c01a959d27154704",
    ),
    (
        29,
        "ai_support.access.audience_migration:migrate_case_audiences",
        ("ai_support/access/audience_migration.py",),
        "28f8ae5f79305c9bcbc5d86c3a426db0598955f52d02a80b34cf54dbd25495c4",
    ),
    (
        30,
        "ai_support.cases.application_migration:migrate_case_application",
        ("ai_support/cases/application_migration.py",),
        "f0461698dd7c026a0b96b78ab715df33c04e52b4c3629005ee9ebef4348ba78c",
    ),
    (
        31,
        "ai_support.deployment_control.configuration_evidence_migration:migrate_configuration_evidence",
        ("ai_support/deployment_control/configuration_evidence_migration.py",),
        "4f82aa2d0bcba3608cad5b379e5e528e0a1c2ecb77b8913219e69e144341c25b",
    ),
    (
        32,
        "ai_support.cases.message_migration:migrate_case_messages",
        ("ai_support/cases/message_migration.py",),
        "a95dcaba9dff14f0d747b968e2805c80ef67055b01ea45e49c4501d66a2bc804",
    ),
    (
        33,
        "ai_support.cases.message_application_migration:migrate_case_message_application",
        ("ai_support/cases/message_application_migration.py",),
        "f1bac00e3b79ac3235fe6ef3adbc35488e0806461290a7ef8ca80861c48fe170",
    ),
    (
        34,
        "ai_support.deployment_control.configuration_publication_migration:migrate_configuration_publication",
        ("ai_support/deployment_control/configuration_publication_migration.py",),
        "5a0c7f2e4c809f0c3f9c19e0481d77476a5e15605ac3814b5b23d448d2c6a2d5",
    ),
    (
        35,
        "ai_support.model_configurations.qualification_migration:migrate_model_qualifications",
        ("ai_support/model_configurations/qualification_migration.py",),
        "285411c91e39f1350b57a971ff2d15d0ae19f1b45e4b6c036cd543a0b3881b18",
    ),
    (
        36,
        "ai_support.model_gateway.migration:migrate_model_gateway",
        ("ai_support/model_gateway/migration.py",),
        "df2da970f1d9c96d6464459cf5e30c8007595dafdf59601ef48dfd2ee954c09d",
    ),
    (
        37,
        "ai_support.access.user_session_migration:migrate_user_sessions",
        ("ai_support/access/user_session_migration.py",),
        "c93702d37f23db48d32f9733c127f0a8b0b913250fb07191600d973e7e928d29",
    ),
    (
        38,
        "ai_support.federation_drafts.disablement_migration:migrate_federation_disablement",
        ("ai_support/federation_drafts/disablement_migration.py",),
        "71cb5913da42440a48cc445786c5d90a13874ced4e314632648f2eb34a96e481",
    ),
    (
        39,
        "ai_support.access.role_migration:migrate_custom_roles",
        ("ai_support/access/role_migration.py",),
        "4a255dd372c915d322d5ce29b0906f2382ab8419abc3d69bf0fd33052e658df3",
    ),
    (
        40,
        "ai_support.model_configurations.disablement_migration:migrate_model_disablement",
        ("ai_support/model_configurations/disablement_migration.py",),
        "54da3b5e1c0d0e756477ee708b6382c7b4efb69469d330e764fd633aa879426b",
    ),
    (
        41,
        "ai_support.native_profiles.disablement_migration:migrate_native_profile_disablement",
        ("ai_support/native_profiles/disablement_migration.py",),
        "b8b36b47d8938e7612d6055599388e3ed94edd8265e1620833f33bb8e2eef31b",
    ),
    (
        42,
        "ai_support.credential_connections.disconnection_migration:migrate_connection_disconnection",
        ("ai_support/credential_connections/disconnection_migration.py",),
        "7dac65c160814fab53ec598bccf9693144e4bf4b6ebc99782cb8f2968998df50",
    ),
    (
        43,
        "ai_support.model_connections.disablement_migration:migrate_model_connection_disablement",
        ("ai_support/model_connections/disablement_migration.py",),
        "e10cbdedfcc2da94a7c0cd351f22b4a2dcd76cdb67cb8c468c73a4eb0b436fe0",
    ),
    (
        44,
        "ai_support.cloud_workspaces.lifecycle_migration:migrate_workspace_lifecycle",
        ("ai_support/cloud_workspaces/lifecycle_migration.py",),
        "4d95c2ff1a18929fc25157b895da487e9cdeebc1df659ffa3bb5c4a9a20c1419",
    ),
    (
        45,
        "ai_support.cases.cancellation_migration:migrate_case_cancellation",
        ("ai_support/cases/cancellation_migration.py",),
        "c458271de845a610fda35a3668bb3f60bf81c0019923890ea2469d8386aef055",
    ),
    (
        46,
        "ai_support.extensions.upload_migration:migrate_extension_uploads",
        ("ai_support/extensions/upload_migration.py",),
        "3f56f247f2b119bacb2cbddddb241ae0ffb108b5f8e55899223687ea2d5ddcc1",
    ),
    (
        47,
        "ai_support.resource_reservations.migration:migrate_resource_reservations",
        ("ai_support/resource_reservations/migration.py",),
        "4b3aceffd21123f856d9bd9f6a56ea9ecde86ae6e7ed577cb5b42fd98ccc15d3",
    ),
    (
        48,
        "ai_support.cloud_workspaces.retained_lifecycle_migration:migrate_retained_workspace_lifecycle",
        ("ai_support/cloud_workspaces/retained_lifecycle_migration.py",),
        "c339977a2a74f853fed4c71239714073f30fb4d6248634ee5f1ec5444f1ccc15",
    ),
    (
        49,
        "ai_support.db.session_activity_migration:migrate_session_activity",
        ("ai_support/db/session_activity_migration.py",),
        "9c3fcd13568d385a20536bd8e6a0f0e8c2727436b08b8e81f40bade551b3f526",
    ),
    (
        50,
        "ai_support.agents.tool_setup_migration:migrate_agent_tool_setup",
        ("ai_support/agents/tool_setup_migration.py",),
        "4f3cb509a56877614c9c0dcb01ccc71180334dbef6bf105c9e9ff2d29f6fbaf9",
    ),
    (
        51,
        "ai_support.task_graphs.migration:migrate_task_graphs",
        ("ai_support/task_graphs/migration.py",),
        "89fd1930115d7b8cf14407a51caa471002be462c7b1970c59b6159a8fb45e05a",
    ),
    (
        52,
        "ai_support.model_connections.catalog_migration:migrate_model_catalog_checks",
        ("ai_support/model_connections/catalog_migration.py",),
        "79d10f10238d5bbe9f2a921aecbeceec894b4d6a353bade2dfd730f3a49d6b45",
    ),
    (
        53,
        "ai_support.local_operators.installation_migration:migrate_original_database",
        ("ai_support/local_operators/installation_migration.py",),
        "8a12e301480f431f630895a477dc951fcaa2b6ed51662d48c87213957798e8ce",
    ),
    (
        54,
        "ai_support.extensions.installation_migration:migrate_extension_installations",
        ("ai_support/extensions/installation_migration.py",),
        "b401d1e6d80d512751027a15907ef97aea06cb91cca160b19df8d5eb98088af5",
    ),
    (
        55,
        "ai_support.extensions.qualification_migration:migrate_extension_qualification",
        ("ai_support/extensions/qualification_migration.py",),
        "5955de706e5f8a36f609ddfcfa8b5d903ef38992748056ccfc412687c89c5667",
    ),
    (
        56,
        "ai_support.native_profiles.review_evidence_migration:migrate_project_configuration_evidence",
        (
            "ai_support/deployment_control/configuration_evidence_migration.py",
            "ai_support/native_profiles/review_evidence_migration.py",
        ),
        "9a561896f88aa306e1b24eb0ef18eb74c988dfbc71e04150c40a79fc1a07adce",
    ),
    (
        57,
        "ai_support.domain_budgets.migration:migrate_application_budgets",
        ("ai_support/domain_budgets/migration.py", "ai_support/domain_budgets/transitions.py"),
        "f3f1461c1d8b7d32b45e6ae7aa31645cb2c5491a0bea5ed63e439a748f15611b",
    ),
    (
        58,
        "ai_support.repositories.migration:migrate_repository_bindings",
        ("ai_support/repositories/migration.py",),
        "6e62970a11e14284d3cec1cfb5331d5f92cf46b6e5d980a2e2d6a4b5bee6b905",
    ),
    (
        59,
        "ai_support.artifact_destinations.migration:migrate_artifact_destinations",
        ("ai_support/artifact_destinations/migration.py",),
        "afda581362e0bfbf44270164e5579c66f450c19312ff79d98f5f64085d648786",
    ),
    (
        60,
        "ai_support.native_profiles.change_migration:migrate_configuration_changes",
        ("ai_support/native_profiles/change_migration.py",),
        "43dfce9345710b63db72315d303054cef2951f79944b929e5fe41d98cbcc8928",
    ),
    (
        61,
        "ai_support.db.allocation_inventory_migration:migrate_allocation_inventory",
        ("ai_support/db/allocation_inventory_migration.py",),
        "baeb7ed3a36d2e31b4c51fefafd9e6ff6e3267fa792dfd7934bc96cf0e0f5f8a",
    ),
    (
        62,
        "ai_support.db.human_leases_migration:migrate_human_leases",
        ("ai_support/db/human_leases_migration.py",),
        "9d645cf26bc0b7c6fab1d887692c2fd80ea87e71101dcc3eb32c29e20a8b21a9",
    ),
    (
        63,
        "ai_support.model_defaults_migration:migrate_model_defaults",
        ("ai_support/model_defaults_migration.py",),
        "1b5f6d6beeaa3ba639f64e55120412d287eeff1f1d12150bbedfd1bffe732cee",
    ),
    (
        64,
        "ai_support.agents.duty_policy_migration:migrate_duty_policy",
        (
            "ai_support/__init__.py",
            "ai_support/agents/__init__.py",
            "ai_support/agents/duty_policy.py",
            "ai_support/agents/duty_policy_catalog.py",
            "ai_support/agents/duty_policy_migration.py",
            "ai_support/agents/duty_policy_schema.py",
            "ai_support/contracts.py",
            "ai_support/specialist_contracts.py",
        ),
        "a6b24d9641025a3b2d90e8ffec5bdd25e59844f0c3575468e599305037d2d8ae",
    ),
    (
        65,
        "ai_support.deployment_control.worker_registration_forward:migrate_case_worker_registration_forward",
        (
            "ai_support/__init__.py",
            "ai_support/contracts.py",
            "ai_support/deployment_control/__init__.py",
            "ai_support/deployment_control/inputs.py",
            "ai_support/deployment_control/ownership_inputs.py",
            "ai_support/deployment_control/worker_credential_contract.py",
            "ai_support/deployment_control/worker_inputs.py",
            "ai_support/deployment_control/worker_registration_forward.py",
            "ai_support/deployment_control/worker_registration_migration.py",
            "ai_support/deployment_control/worker_registration_records.py",
            "ai_support/deployment_control/worker_registration_schema.py",
        ),
        "70b9b1827265c61458338c9865884de200e91183abf96280c6ca911107098f7c",
    ),
    (
        66,
        "ai_support.agents.duty_assignment_forward:migrate_duty_assignment_forward",
        (
            "ai_support/__init__.py",
            "ai_support/agents/__init__.py",
            "ai_support/agents/duty_assignment_forward.py",
            "ai_support/agents/duty_assignment_schema.py",
            "ai_support/contracts.py",
        ),
        "629145d3573ec142de8ddf9f68a7dcde8199e76fed6e042639b606c552e456df",
    ),
    (
        67,
        "ai_support.domain_budgets.enrollment_forward:migrate_application_enrollment",
        (
            "ai_support/__init__.py",
            "ai_support/agents/__init__.py",
            "ai_support/agents/duty_assignment_schema.py",
            "ai_support/agents/duty_policy_catalog.py",
            "ai_support/artifact_destinations/__init__.py",
            "ai_support/artifact_destinations/migration.py",
            "ai_support/artifact_destinations/schema.py",
            "ai_support/contracts.py",
            "ai_support/db/__init__.py",
            "ai_support/db/allocation_inventory_migration.py",
            "ai_support/db/human_leases_migration.py",
            "ai_support/deployment_control/__init__.py",
            "ai_support/deployment_control/configuration_evidence_migration.py",
            "ai_support/deployment_control/inputs.py",
            "ai_support/deployment_control/ownership_inputs.py",
            "ai_support/deployment_control/transport.py",
            "ai_support/deployment_control/worker_credential_contract.py",
            "ai_support/deployment_control/worker_inputs.py",
            "ai_support/deployment_control/worker_purposes.py",
            "ai_support/deployment_control/worker_registration_migration.py",
            "ai_support/deployment_control/worker_registration_records.py",
            "ai_support/deployment_control/worker_registration_schema.py",
            "ai_support/domain_budgets/__init__.py",
            "ai_support/domain_budgets/enrollment_forward.py",
            "ai_support/domain_budgets/enrollment_guard.py",
            "ai_support/domain_budgets/enrollment_migration.py",
            "ai_support/domain_budgets/enrollment_predecessor_schema.py",
            "ai_support/domain_budgets/enrollment_records.py",
            "ai_support/domain_budgets/enrollment_schema.py",
            "ai_support/domain_budgets/migration.py",
            "ai_support/domain_budgets/schema.py",
            "ai_support/domain_budgets/transitions.py",
            "ai_support/extensions/__init__.py",
            "ai_support/extensions/installation_migration.py",
            "ai_support/extensions/qualification_migration.py",
            "ai_support/model_defaults_migration.py",
            "ai_support/native_profiles/__init__.py",
            "ai_support/native_profiles/change_migration.py",
            "ai_support/native_profiles/change_schema.py",
            "ai_support/native_profiles/review_evidence_migration.py",
            "ai_support/repositories/__init__.py",
            "ai_support/repositories/migration.py",
            "ai_support/repositories/schema.py",
        ),
        "2dc475afd7e280865906df074dd538f3d7e492fcaa7667fe98ca8dccaf83887e",
    ),
    (
        68,
        "ai_support.agents.invocation_migration:migrate_agent_invocations",
        (
            "ai_support/__init__.py",
            "ai_support/agents/__init__.py",
            "ai_support/agents/duty_assignment_schema.py",
            "ai_support/agents/duty_policy_catalog.py",
            "ai_support/agents/invocation_catalog.py",
            "ai_support/agents/invocation_migration.py",
            "ai_support/agents/invocation_predecessor_schema.py",
            "ai_support/agents/invocation_schema.py",
            "ai_support/artifact_destinations/__init__.py",
            "ai_support/artifact_destinations/migration.py",
            "ai_support/artifact_destinations/schema.py",
            "ai_support/contracts.py",
            "ai_support/db/__init__.py",
            "ai_support/db/allocation_inventory_migration.py",
            "ai_support/db/human_leases_migration.py",
            "ai_support/deployment_control/__init__.py",
            "ai_support/deployment_control/configuration_evidence_migration.py",
            "ai_support/deployment_control/inputs.py",
            "ai_support/deployment_control/ownership_inputs.py",
            "ai_support/deployment_control/transport.py",
            "ai_support/deployment_control/worker_credential_contract.py",
            "ai_support/deployment_control/worker_inputs.py",
            "ai_support/deployment_control/worker_purposes.py",
            "ai_support/deployment_control/worker_registration_migration.py",
            "ai_support/deployment_control/worker_registration_records.py",
            "ai_support/deployment_control/worker_registration_schema.py",
            "ai_support/domain_budgets/__init__.py",
            "ai_support/domain_budgets/enrollment_forward.py",
            "ai_support/domain_budgets/enrollment_guard.py",
            "ai_support/domain_budgets/enrollment_migration.py",
            "ai_support/domain_budgets/enrollment_predecessor_schema.py",
            "ai_support/domain_budgets/enrollment_records.py",
            "ai_support/domain_budgets/enrollment_schema.py",
            "ai_support/domain_budgets/migration.py",
            "ai_support/domain_budgets/schema.py",
            "ai_support/domain_budgets/transitions.py",
            "ai_support/extensions/__init__.py",
            "ai_support/extensions/installation_migration.py",
            "ai_support/extensions/qualification_migration.py",
            "ai_support/model_defaults_migration.py",
            "ai_support/native_profiles/__init__.py",
            "ai_support/native_profiles/change_migration.py",
            "ai_support/native_profiles/change_schema.py",
            "ai_support/native_profiles/review_evidence_migration.py",
            "ai_support/repositories/__init__.py",
            "ai_support/repositories/migration.py",
            "ai_support/repositories/schema.py",
        ),
        "1a06519b7997849219cf7b42844c6527e5bd02314916ef0780b6dbc83c290b6e",
    ),
    (
        69,
        "ai_support.deployment_control.c10_accounting_migration:migrate_c10_accounting",
        (
            "ai_support/__init__.py",
            "ai_support/agents/__init__.py",
            "ai_support/agents/duty_assignment_schema.py",
            "ai_support/agents/duty_policy_catalog.py",
            "ai_support/agents/invocation_catalog.py",
            "ai_support/agents/invocation_migration.py",
            "ai_support/agents/invocation_predecessor_schema.py",
            "ai_support/agents/invocation_schema.py",
            "ai_support/artifact_destinations/__init__.py",
            "ai_support/artifact_destinations/migration.py",
            "ai_support/artifact_destinations/schema.py",
            "ai_support/contracts.py",
            "ai_support/db/__init__.py",
            "ai_support/db/allocation_inventory_migration.py",
            "ai_support/db/human_leases_migration.py",
            "ai_support/deployment_control/__init__.py",
            "ai_support/deployment_control/c10_accounting_catalog.py",
            "ai_support/deployment_control/c10_accounting_migration.py",
            "ai_support/deployment_control/c10_accounting_predecessor_schema.py",
            "ai_support/deployment_control/c10_accounting_schema.py",
            "ai_support/deployment_control/configuration_evidence_migration.py",
            "ai_support/deployment_control/inputs.py",
            "ai_support/deployment_control/ownership_inputs.py",
            "ai_support/deployment_control/transport.py",
            "ai_support/deployment_control/worker_credential_contract.py",
            "ai_support/deployment_control/worker_inputs.py",
            "ai_support/deployment_control/worker_purposes.py",
            "ai_support/deployment_control/worker_registration_migration.py",
            "ai_support/deployment_control/worker_registration_records.py",
            "ai_support/deployment_control/worker_registration_schema.py",
            "ai_support/domain_budgets/__init__.py",
            "ai_support/domain_budgets/enrollment_forward.py",
            "ai_support/domain_budgets/enrollment_guard.py",
            "ai_support/domain_budgets/enrollment_migration.py",
            "ai_support/domain_budgets/enrollment_predecessor_schema.py",
            "ai_support/domain_budgets/enrollment_records.py",
            "ai_support/domain_budgets/enrollment_schema.py",
            "ai_support/domain_budgets/migration.py",
            "ai_support/domain_budgets/schema.py",
            "ai_support/domain_budgets/transitions.py",
            "ai_support/extensions/__init__.py",
            "ai_support/extensions/installation_migration.py",
            "ai_support/extensions/qualification_migration.py",
            "ai_support/model_defaults_migration.py",
            "ai_support/native_profiles/__init__.py",
            "ai_support/native_profiles/change_migration.py",
            "ai_support/native_profiles/change_schema.py",
            "ai_support/native_profiles/review_evidence_migration.py",
            "ai_support/repositories/__init__.py",
            "ai_support/repositories/migration.py",
            "ai_support/repositories/schema.py",
        ),
        "ab2716b19ba0f22955cadf9c7091aa3f528a2c460f9c2287e1c0b6f19dfb71a7",
    ),
)
HISTORICAL_PROJECTION_BYTES = b'{"origin":{"authority_sha256":"1111111111111111111111111111111111111111111111111111111111111111","database_origin_sha256":"44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a","format":"aep.installation-schema-origin.v1","migration_artifact_id":"schema:application-migrations","migration_manifest_sha256":"dd96d7504d53e5d38b43b318b028885335b14289ca8c7403e6a58adc5bd200a6","operation_id":"historical-m69-schema-fixture","package_files_sha256":"5555555555555555555555555555555555555555555555555555555555555555","postconditions_version":19,"release_manifest_sha256":"2222222222222222222222222222222222222222222222222222222222222222","runtime_lock_sha256":"6666666666666666666666666666666666666666666666666666666666666666","target_version":69,"wheel_artifact_id":"wheel:aep-python","wheel_sha256":"4444444444444444444444444444444444444444444444444444444444444444"},"units":[{"checksum":"bb948c9b19a813559df1868668cd8b7f6f6e7af4e5c5fa4c55f2e62393e97371","version":1},{"checksum":"aca645c74e1bb42c2d220810139daa74dc73f1b4d591ff019e284379ccdceba5","version":2},{"checksum":"f28d3d1626a9eb784e028f491fb91da42bb219dc808eaec9c90802d7bc035933","version":3},{"checksum":"f474227836ab40d61795edf41f11c7dc5e42b26b03b11ae1bc53f31123e5d647","version":4},{"checksum":"bdca42cfadbe8236a969247c41f4b250cb5aa8c9495ae6920dd9b3bd20f228e7","version":5},{"checksum":"5945bd8575effc3e237d8714cf2fa5e8504b902a53b289a724b6403823f97493","version":6},{"checksum":"e6a3e17c6323866b160f11adb41d151068dc359985c55a72d7c15a2a1d0beef4","version":7},{"checksum":"9982ff492ef414b6c99b5f780444470ba1f43ee370a923e51a621f373d377b12","version":8},{"checksum":"87255e943f5c1f09817d3d01c82ff1d65d0236f20db22f5311deb651341533a0","version":9},{"checksum":"70e44f419a0f29db379bd3a7540d640fe8eadb7897b735547f0a27f93ffb0d82","version":10},{"checksum":"49f54e2df0b598694e741e6005bac4645c06c65a9c12263c828093030dc5a62b","version":11},{"checksum":"e99896f2dbb4a59f3c861b50f8ba1340b863ff53b21a97f74ae61837918d6d79","version":12},{"checksum":"7d0fddf5872c2609ef6bf98f915a5c83838a7d79115319066a05a5609106e354","version":13},{"checksum":"4c68fdfdff4f2c64aaa460b2288867ca202a6c57a283c22e5b604302f1369306","version":14},{"checksum":"e655c0fac68e84e7a448e7ad4c78b212566be210523f83986a041ac9911328c3","version":15},{"checksum":"350d011fba070e475a5be5051c3343c132c349b623cf572285d0c696a697d965","version":16},{"checksum":"2a9bca8c634e1f12dede8a0cac937b7058fdf0f4daa35de50ade7516924f40e0","version":17},{"checksum":"c6cdad875ac0bb20996593e7bd688e64ae2746a530edc28cfdff83ff8ffd4ae2","version":18},{"checksum":"3ca7ad9c77e52ea91bba223a551c62bb7ae639dcaf2ac8d9da597bc72f36c00f","version":19},{"checksum":"21435c0773e92dc6729fc62e5bb630a8775a8114423566a678cb31874fbb4bc0","version":20},{"checksum":"aab99bb673d0deb14ae585655a497026684f4d5e03040a2f64a642c09ff29b65","version":21},{"checksum":"1720f8ce3261f6f554c0ca060d6c1fbe8dc0e67101caf45693fa5e2e14fac341","version":22},{"checksum":"9c19a0b4c7b6d3aac07dbbf869958095665b15d7ef34d982182c8e269ad5d1de","version":23},{"checksum":"449e54b599aa2706005a30e7bafd4d18b61df17aa3140cb83a0f0ddfee93382c","version":24},{"checksum":"5585f6ffe22111b5560fa8edc7f49f617c1791357bdf49f7097aeaa17edc3fe2","version":25},{"checksum":"7e8db7ca72246c4e39df6a3852fa11aec404a8802e9aa8ed9ceb33407b57b51c","version":26},{"checksum":"f6e81adc6ef9bac06cca94faef05adb7882fafbd88f8689a03779d0e79d5057a","version":27},{"checksum":"2b0f2a30d66058fd564adcf089e9eab808d9edf060e16823c01a959d27154704","version":28},{"checksum":"28f8ae5f79305c9bcbc5d86c3a426db0598955f52d02a80b34cf54dbd25495c4","version":29},{"checksum":"f0461698dd7c026a0b96b78ab715df33c04e52b4c3629005ee9ebef4348ba78c","version":30},{"checksum":"4f82aa2d0bcba3608cad5b379e5e528e0a1c2ecb77b8913219e69e144341c25b","version":31},{"checksum":"a95dcaba9dff14f0d747b968e2805c80ef67055b01ea45e49c4501d66a2bc804","version":32},{"checksum":"f1bac00e3b79ac3235fe6ef3adbc35488e0806461290a7ef8ca80861c48fe170","version":33},{"checksum":"5a0c7f2e4c809f0c3f9c19e0481d77476a5e15605ac3814b5b23d448d2c6a2d5","version":34},{"checksum":"285411c91e39f1350b57a971ff2d15d0ae19f1b45e4b6c036cd543a0b3881b18","version":35},{"checksum":"df2da970f1d9c96d6464459cf5e30c8007595dafdf59601ef48dfd2ee954c09d","version":36},{"checksum":"c93702d37f23db48d32f9733c127f0a8b0b913250fb07191600d973e7e928d29","version":37},{"checksum":"71cb5913da42440a48cc445786c5d90a13874ced4e314632648f2eb34a96e481","version":38},{"checksum":"4a255dd372c915d322d5ce29b0906f2382ab8419abc3d69bf0fd33052e658df3","version":39},{"checksum":"54da3b5e1c0d0e756477ee708b6382c7b4efb69469d330e764fd633aa879426b","version":40},{"checksum":"b8b36b47d8938e7612d6055599388e3ed94edd8265e1620833f33bb8e2eef31b","version":41},{"checksum":"7dac65c160814fab53ec598bccf9693144e4bf4b6ebc99782cb8f2968998df50","version":42},{"checksum":"e10cbdedfcc2da94a7c0cd351f22b4a2dcd76cdb67cb8c468c73a4eb0b436fe0","version":43},{"checksum":"4d95c2ff1a18929fc25157b895da487e9cdeebc1df659ffa3bb5c4a9a20c1419","version":44},{"checksum":"c458271de845a610fda35a3668bb3f60bf81c0019923890ea2469d8386aef055","version":45},{"checksum":"3f56f247f2b119bacb2cbddddb241ae0ffb108b5f8e55899223687ea2d5ddcc1","version":46},{"checksum":"4b3aceffd21123f856d9bd9f6a56ea9ecde86ae6e7ed577cb5b42fd98ccc15d3","version":47},{"checksum":"c339977a2a74f853fed4c71239714073f30fb4d6248634ee5f1ec5444f1ccc15","version":48},{"checksum":"9c3fcd13568d385a20536bd8e6a0f0e8c2727436b08b8e81f40bade551b3f526","version":49},{"checksum":"4f3cb509a56877614c9c0dcb01ccc71180334dbef6bf105c9e9ff2d29f6fbaf9","version":50},{"checksum":"89fd1930115d7b8cf14407a51caa471002be462c7b1970c59b6159a8fb45e05a","version":51},{"checksum":"79d10f10238d5bbe9f2a921aecbeceec894b4d6a353bade2dfd730f3a49d6b45","version":52},{"checksum":"8a12e301480f431f630895a477dc951fcaa2b6ed51662d48c87213957798e8ce","version":53},{"checksum":"b401d1e6d80d512751027a15907ef97aea06cb91cca160b19df8d5eb98088af5","version":54},{"checksum":"5955de706e5f8a36f609ddfcfa8b5d903ef38992748056ccfc412687c89c5667","version":55},{"checksum":"9a561896f88aa306e1b24eb0ef18eb74c988dfbc71e04150c40a79fc1a07adce","version":56},{"checksum":"f3f1461c1d8b7d32b45e6ae7aa31645cb2c5491a0bea5ed63e439a748f15611b","version":57},{"checksum":"6e62970a11e14284d3cec1cfb5331d5f92cf46b6e5d980a2e2d6a4b5bee6b905","version":58},{"checksum":"afda581362e0bfbf44270164e5579c66f450c19312ff79d98f5f64085d648786","version":59},{"checksum":"43dfce9345710b63db72315d303054cef2951f79944b929e5fe41d98cbcc8928","version":60},{"checksum":"baeb7ed3a36d2e31b4c51fefafd9e6ff6e3267fa792dfd7934bc96cf0e0f5f8a","version":61},{"checksum":"9d645cf26bc0b7c6fab1d887692c2fd80ea87e71101dcc3eb32c29e20a8b21a9","version":62},{"checksum":"1b5f6d6beeaa3ba639f64e55120412d287eeff1f1d12150bbedfd1bffe732cee","version":63},{"checksum":"a6b24d9641025a3b2d90e8ffec5bdd25e59844f0c3575468e599305037d2d8ae","version":64},{"checksum":"70b9b1827265c61458338c9865884de200e91183abf96280c6ca911107098f7c","version":65},{"checksum":"629145d3573ec142de8ddf9f68a7dcde8199e76fed6e042639b606c552e456df","version":66},{"checksum":"2dc475afd7e280865906df074dd538f3d7e492fcaa7667fe98ca8dccaf83887e","version":67},{"checksum":"1a06519b7997849219cf7b42844c6527e5bd02314916ef0780b6dbc83c290b6e","version":68},{"checksum":"ab2716b19ba0f22955cadf9c7091aa3f528a2c460f9c2287e1c0b6f19dfb71a7","version":69}]}'
HISTORICAL_PROJECTION_SHA256 = "f3344e6aee300080776328ff8ff50a89c91d17dca24bde63966bcfbdcfb4adc9"


def historical_inventory():
    """Verify all frozen entrypoints/source inputs before explicit historical DDL."""
    import hashlib
    from importlib.resources import files
    from pathlib import Path

    from ai_support.contracts import canonical_json
    from ai_support.db.migration_inventory import MigrationUnit

    if (
        hashlib.sha256(Path(__file__).read_bytes()[:RETAINED_OWNER_BYTES]).hexdigest()
        != RETAINED_OWNER_SHA256
    ):
        raise ValueError("historical_m69_owner_changed")
    inventory = {
        "format": "aep.application-migration-inventory.v1",
        "domain": "application_db",
        "target_version": 69,
        "units": [
            {"version": v, "entrypoint": entry, "source_paths": list(paths)}
            for v, entry, paths, _ in HISTORICAL_UNITS
        ],
    }
    if (
        hashlib.sha256(canonical_json(inventory)).hexdigest()
        != HISTORICAL_INVENTORY_CANONICAL_SHA256
    ):
        raise ValueError("historical_m69_inventory_changed")
    records = {}
    for path, (size, expected) in HISTORICAL_SOURCES.items():
        raw = files("ai_support").joinpath(path.removeprefix("ai_support/")).read_bytes()
        if len(raw) != size or hashlib.sha256(raw).hexdigest() != expected:
            raise ValueError("historical_m69_source_changed")
        records[path] = {"path": path, "bytes": size, "sha256": expected}
    result = []
    for version, entrypoint, paths, checksum in HISTORICAL_UNITS:
        value = {
            "version": version,
            "entrypoint": entrypoint,
            "inputs": [records[path] for path in paths],
        }
        if hashlib.sha256(canonical_json(value)).hexdigest() != checksum:
            raise ValueError("historical_m69_checksum_changed")
        result.append(MigrationUnit(version, entrypoint, paths))
    return tuple(result)


def historical_projection():
    """Fresh detached copy of the complete, independently frozen 69/19 projection."""
    import hashlib

    from ai_support.contracts import strict_json

    historical_inventory()
    if hashlib.sha256(HISTORICAL_PROJECTION_BYTES).hexdigest() != HISTORICAL_PROJECTION_SHA256:
        raise ValueError("historical_m69_projection_changed")
    result = strict_json(HISTORICAL_PROJECTION_BYTES)
    if result["units"] != [
        {"version": v, "checksum": checksum} for v, _, _, checksum in HISTORICAL_UNITS
    ]:
        raise ValueError("historical_m69_projection_changed")
    return result
