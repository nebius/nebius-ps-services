"""Frozen M67/M3 catalog predicates and originals, separate from mutable dispatch.

These source-owned predicates are part of the registered migration closure.
Future catalog successors require new forward modules; do not mutate this file.
"""

import hashlib
import re

from psycopg import sql
from psycopg.pq import TransactionStatus

from ai_support.agents.duty_assignment_schema import verify_schema as verify_duty_assignment_schema
from ai_support.agents.duty_policy_catalog import verify_schema as verify_duty_policy_schema
from ai_support.artifact_destinations.schema import (
    verify_schema as verify_artifact_destination_schema,
)
from ai_support.contracts import canonical_json
from ai_support.db import human_leases_migration as human_leases
from ai_support.db.allocation_inventory_migration import (
    verify_policies as verify_allocation_policies,
)
from ai_support.deployment_control.worker_registration_migration import (
    verify_schema as verify_case_worker_schema,
)
from ai_support.domain_budgets import schema as budgets
from ai_support.domain_budgets.migration import COLUMNS as domain_BUDGET_COLUMNS
from ai_support.domain_budgets.transitions import PRIMITIVES as domain_PRIMITIVES
from ai_support.model_defaults_migration import verify_schema as verify_model_default_schema
from ai_support.native_profiles.change_schema import (
    verify_schema as verify_configuration_change_schema,
)
from ai_support.repositories.schema import verify_schema as verify_repository_schema

from . import enrollment_migration as forward


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


domain_TABLE = "domain_installation_originals"

app_CHECKSUMS = "application_migration_checksums"


app_PROVENANCE = "application_schema_origin"


app_RLS_TABLES = (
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


def app__require(condition):
    if not condition:
        raise ValueError("installation_schema_unresolved")


def app__columns(connection, table):
    return connection.execute(
        "SELECT a.attname,t.typname,a.attnotnull FROM pg_attribute a "
        "JOIN pg_class c ON c.oid=a.attrelid JOIN pg_namespace n ON n.oid=c.relnamespace "
        "JOIN pg_type t ON t.oid=a.atttypid WHERE n.nspname='aep' AND c.relname=%s "
        "AND a.attnum>0 AND NOT a.attisdropped ORDER BY a.attnum",
        (table,),
    ).fetchall()


def app__guard(connection, table, trigger, function, event_mask, owner):
    row = connection.execute(
        "SELECT t.tgenabled,t.tgtype,p.proname,pg_get_userbyid(p.proowner),p.prosecdef,"
        "p.proconfig,t.tgqual,t.tgnargs,t.tgattr::text FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid "
        "JOIN pg_namespace n ON n.oid=c.relnamespace JOIN pg_proc p ON p.oid=t.tgfoid "
        "WHERE n.nspname='aep' AND c.relname=%s AND t.tgname=%s AND NOT t.tgisinternal "
        "AND p.pronamespace=n.oid AND p.oid=to_regprocedure(%s)",
        (table, trigger, "aep." + function + "()"),
    ).fetchone()
    app__require(row is not None and row[0] in {"O", "A"} and row[1:3] == (event_mask, function))
    app__require(row[3] == owner)
    app__require(row[4] is False and row[5] == ["search_path=pg_catalog"])
    app__require(row[6:] == (None, 0, ""))


def app__runtime_metadata_reads(connection, runtime, table, columns):
    """Exact named reads: table privileges and grant options are independent."""
    app__require(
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
    app__require(
        observed
        == [(name, name in columns, False, False) for name, *_ in app__columns(connection, table)]
    )


def app__public_excluded(connection, table):
    app__require(
        connection.execute(
            "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace, "
            "LATERAL aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) a "
            "WHERE n.nspname='aep' AND c.relname=%s AND a.grantee=0",
            (table,),
        ).fetchone()
        == (0,)
    )
    app__require(
        connection.execute(
            "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
            "JOIN pg_attribute col ON col.attrelid=c.oid, LATERAL aclexplode(col.attacl) a "
            "WHERE n.nspname='aep' AND c.relname=%s AND col.attnum>0 "
            "AND NOT col.attisdropped AND a.grantee=0",
            (table,),
        ).fetchone()
        == (0,)
    )


def app__qualification_policy(connection, table):
    """The sole M55 policy, including PostgreSQL's non-pretty scope expression."""
    predicate = (
        "((tenant_id = NULLIF(current_setting('aep.tenant_id'::text, true), ''::text)) "
        "AND (NOT (application_project_id IS DISTINCT FROM "
        "NULLIF(current_setting('aep.project_id'::text, true), ''::text))))"
    )
    app__require(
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


def app__project_evidence(connection, owner, runtime):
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

    app__require(
        app__columns(connection, TABLE)
        == [
            *((name, "text", True) for name in IDENTITIES),
            ("request_sha256", "text", True),
            ("metadata", "jsonb", True),
            ("metadata_bytes", "bytea", True),
            ("metadata_sha256", "text", True),
            *((name, "bytea", True) for name in BLOB_LIMITS),
        ]
    )
    app__require(
        connection.execute(
            "SELECT c.relkind,c.relpersistence,c.relrowsecurity,c.relforcerowsecurity,"
            "c.relispartition,pg_get_userbyid(c.relowner) FROM pg_class c "
            "WHERE c.oid='aep.project_configuration_evidence'::regclass"
        ).fetchone()
        == ("r", "p", True, True, False, owner)
    )
    app__require(
        connection.execute(
            "SELECT count(*) FROM pg_attribute WHERE attrelid='aep.project_configuration_evidence'::regclass "
            "AND attnum>0 AND NOT attisdropped AND (atthasdef OR attidentity<>'' OR attgenerated<>'')"
        ).fetchone()
        == (0,)
    )
    app__public_excluded(connection, TABLE)
    app__runtime_metadata_reads(connection, runtime, TABLE, set())
    app__require(
        connection.execute(
            "SELECT count(*) FROM pg_class c, LATERAL aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) a "
            "WHERE c.oid='aep.project_configuration_evidence'::regclass AND a.grantee<>c.relowner"
        ).fetchone()
        == (0,)
    )
    app__require(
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
    app__require(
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
    app__require(
        actual
        == [(name, value, True, True, False, False) for name, value in sorted(expected.items())]
    )
    # A validated/enforced constraint can still have disabled internal triggers.
    # Inspect both referencing and referenced relations through the exact FK OID.
    app__require(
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
    app__require(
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
    app__require(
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
    app__require(
        connection.execute(
            "SELECT tgname,tgdeferrable,tginitdeferred FROM pg_trigger "
            "WHERE tgrelid='aep.project_configuration_evidence'::regclass AND NOT tgisinternal ORDER BY tgname"
        ).fetchall()
        == [("immutable", False, False), ("immutable_truncate", False, False)]
    )
    app__guard(connection, TABLE, "immutable", "guard_project_configuration_evidence", 27, owner)
    app__guard(
        connection, TABLE, "immutable_truncate", "guard_project_configuration_evidence", 34, owner
    )


def app__human_constraint_definitions():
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
    app__require(checks == set(expressions))
    return {
        table: {
            name: truth(expressions[name])
            if name in expressions
            else re.sub(r",\s*", ", ", definition)
            for name, definition in definitions
        }
        for table, definitions in human_leases.TABLE_CONSTRAINTS.items()
    }


def app__human_leases(connection, owner, runtime):
    """Complete M62 catalog checks; relational observations stay tenant-visible."""
    human_leases.verify_schema(connection, runtime)
    definitions = app__human_constraint_definitions()
    for table in human_leases.TABLES:
        relation = "aep." + table
        app__require(
            connection.execute(
                "SELECT count(*) FROM pg_attribute WHERE attrelid=to_regclass(%s) AND attnum>0 "
                "AND NOT attisdropped AND (atthasdef OR attidentity<>'' OR attgenerated<>'' OR attinhcount<>0)",
                (relation,),
            ).fetchone()
            == (0,)
        )
        app__require(
            connection.execute(
                "SELECT count(*) FROM pg_attribute col JOIN pg_class c ON c.oid=col.attrelid, "
                "LATERAL aclexplode(col.attacl) a WHERE c.oid=to_regclass(%s) AND a.grantee<>c.relowner",
                (relation,),
            ).fetchone()
            == (0,)
        )
        app__require(
            connection.execute(
                "SELECT count(*) FROM pg_constraint WHERE conrelid=to_regclass(%s) AND contype='n' "
                "AND (NOT convalidated OR NOT conenforced OR condeferrable OR condeferred)",
                (relation,),
            ).fetchone()
            == (0,)
        )
        app__require(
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
        app__require(
            connection.execute(
                "SELECT c.conname,i.indisunique,i.indisvalid,i.indisready,i.indislive,i.indimmediate,"
                "i.indpred IS NULL,i.indexprs IS NULL,i.indnullsnotdistinct FROM pg_constraint c "
                "JOIN pg_index i ON i.indexrelid=c.conindid WHERE c.conrelid=to_regclass(%s) "
                "AND c.contype IN ('p','u') ORDER BY c.conname",
                (relation,),
            ).fetchall()
            == [(name, True, True, True, True, True, True, True, False) for name in unique]
        )
        app__require(
            connection.execute(
                "SELECT count(*) FROM pg_index WHERE indrelid=to_regclass(%s)", (relation,)
            ).fetchone()
            == (len(unique) + (table == "human_identity_leases"),)
        )
        for name, definition in definitions[table].items():
            if not definition.startswith("FOREIGN KEY"):
                continue
            app__require(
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
        app__require(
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
        app__require(
            connection.execute(
                "SELECT count(*) FROM pg_rewrite WHERE ev_class=to_regclass(%s)", (relation,)
            ).fetchone()
            == (0,)
        )
    for signature in human_leases.function_bodies(runtime):
        app__require(
            connection.execute(
                "SELECT p.proretset,p.proparallel,p.pronargdefaults,p.proargnames,p.prokind,"
                "pg_get_userbyid(p.proowner) FROM pg_proc p WHERE p.oid=to_regprocedure(%s)",
                ("aep." + signature,),
            ).fetchone()
            == (False, "u", 0, None, "f", owner)
        )
        app__require(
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
    app__require(set(expected_indexes) == set(human_leases.INDEX_DEFINITIONS))
    for name, definition in expected_indexes.items():
        app__require(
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


def app__application_authority(connection, binding):
    app__require(connection.info.transaction_status == TransactionStatus.INTRANS)
    app__require(binding["database_name"] == "application_db")
    app__require(
        connection.execute("SELECT current_user,session_user,current_database()").fetchone()
        == (binding["owner_role"], binding["migration_role"], binding["database_name"])
    )


domain_CHECKSUMS = "domain_migration_checksums"


domain_PROVENANCE = "domain_schema_origin"


domain_IMMUTABLE_BODY = "BEGIN RAISE EXCEPTION 'Immutable domain custody'; END;\n"


domain_COLUMNS = {
    "domain_records": [
        ("tenant_id", "text", None),
        ("application_project_id", "text", None),
        ("record_id", "text", None),
        ("record", "jsonb", None),
    ],
    domain_CHECKSUMS: [("version", "int4", None), ("checksum", "text", None)],
    domain_PROVENANCE: [
        ("singleton", "bool", None),
        ("domain", "text", None),
        ("database_origin_sha256", "text", None),
        ("origin", "jsonb", None),
        ("origin_bytes", "bytea", None),
        ("origin_sha256", "text", None),
    ],
    domain_TABLE: [
        ("singleton", "bool", None),
        ("domain", "text", None),
        ("deployment_id", "text", None),
        ("environment_id", "text", None),
        ("recovery_generation", "text", None),
        ("origin", "jsonb", None),
        ("origin_bytes", "bytea", None),
        ("origin_sha256", "text", None),
        ("pin_record", "jsonb", None),
        ("pin_record_bytes", "bytea", None),
        ("pin_record_sha256", "text", None),
    ],
}


def domain__require(value):
    if not value:
        raise ValueError("domain_installation_schema_unresolved")


def domain__definitions(ledger):
    result = {
        ledger: {"domain_migration_ledger_pk": "PRIMARY KEY (version)"},
        "domain_records": {
            "domain_records_pkey": "PRIMARY KEY (tenant_id, application_project_id, record_id)"
        },
        domain_CHECKSUMS: {
            "domain_checksum_pk": "PRIMARY KEY (version)",
            "domain_checksum_version": "CHECK (((version >= 1) AND (version <= 3)))",
            "domain_checksum_digest": "CHECK ((checksum ~ '^[a-f0-9]{64}$'::text))",
        },
        domain_PROVENANCE: {
            "domain_schema_pk": "PRIMARY KEY (singleton)",
            "domain_schema_singleton": "CHECK (singleton)",
            "domain_schema_domain": "CHECK ((domain = current_database()))",
            "domain_schema_database": "UNIQUE (domain, database_origin_sha256)",
            "domain_schema_database_digest": "CHECK ((database_origin_sha256 ~ '^[a-f0-9]{64}$'::text))",
        },
        domain_TABLE: {
            "domain_original_pk": "PRIMARY KEY (singleton)",
            "domain_original_singleton": "CHECK (singleton)",
            "domain_original_domain": "CHECK ((domain = current_database()))",
            "domain_original_schema": "FOREIGN KEY (domain, origin_sha256) REFERENCES aep.domain_schema_origin(domain, database_origin_sha256)",
        },
    }
    for name in ("deployment_id", "environment_id", "recovery_generation"):
        result[domain_TABLE]["domain_original_" + name] = (
            f"CHECK (((length({name}) >= 1) AND (length({name}) <= 512)))"
        )
    for table, prefix, name, limit in (
        (domain_PROVENANCE, "domain_schema", "origin", 32768),
        (domain_TABLE, "domain_original", "origin", 32768),
        (domain_TABLE, "domain_original", "pin_record", 16384),
    ):
        result[table][prefix + "_" + name + "_bytes"] = (
            f"CHECK (((octet_length({name}_bytes) >= 1) AND (octet_length({name}_bytes) <= {limit})))"
        )
        result[table][prefix + "_" + name + "_digest"] = (
            f"CHECK (({name}_sha256 = encode(sha256({name}_bytes), 'hex'::text)))"
        )
        result[table][prefix + "_" + name + "_json"] = (
            f"CHECK (((jsonb_typeof({name}) = 'object'::text) AND ({name} = (convert_from({name}_bytes, 'UTF8'::name))::jsonb)))"
        )
    return result


def domain__relation(
    connection, table, columns, constraints, owner, runtime, *, domain_records=False, migration=None
):
    relation = "aep." + table
    domain__require(
        connection.execute(
            "SELECT relkind,relpersistence,relrowsecurity,relforcerowsecurity,relispartition,pg_get_userbyid(relowner),reloptions "
            "FROM pg_class WHERE oid=to_regclass(%s)",
            (relation,),
        ).fetchone()
        == ("r", "p", domain_records, domain_records, False, owner, None)
    )
    domain__require(
        connection.execute(
            "SELECT a.attname,t.typname,a.attnotnull,pg_get_expr(d.adbin,d.adrelid,false),a.attidentity,a.attgenerated "
            "FROM pg_attribute a JOIN pg_type t ON t.oid=a.atttypid LEFT JOIN pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum "
            "WHERE a.attrelid=to_regclass(%s) AND a.attnum>0 AND NOT a.attisdropped ORDER BY a.attnum",
            (relation,),
        ).fetchall()
        == [(name, kind, True, default, "", "") for name, kind, default in columns]
    )
    domain__require(
        connection.execute(
            "SELECT conname,pg_get_constraintdef(oid,false),convalidated,conenforced,condeferrable,condeferred "
            "FROM pg_constraint WHERE conrelid=to_regclass(%s) AND contype<>'n' ORDER BY conname",
            (relation,),
        ).fetchall()
        == [
            (name, definition, True, True, False, False)
            for name, definition in sorted(constraints.items())
        ]
    )
    domain__require(
        connection.execute(
            "SELECT count(*) FROM pg_constraint WHERE conrelid=to_regclass(%s) AND "
            "(NOT convalidated OR NOT conenforced OR condeferrable OR condeferred OR conparentid<>0 OR coninhcount<>0)",
            (relation,),
        ).fetchone()
        == (0,)
    )
    unique = sorted(
        name
        for name, definition in constraints.items()
        if definition.startswith(("PRIMARY KEY", "UNIQUE"))
    )
    domain__require(
        connection.execute(
            "SELECT c.conname,i.indisunique,i.indisvalid,i.indisready,i.indislive,i.indimmediate,i.indpred IS NULL,i.indexprs IS NULL "
            "FROM pg_constraint c JOIN pg_index i ON i.indexrelid=c.conindid WHERE c.conrelid=to_regclass(%s) AND c.contype IN ('p','u') ORDER BY c.conname",
            (relation,),
        ).fetchall()
        == [(name, True, True, True, True, True, True, True) for name in unique]
    )
    domain__require(
        connection.execute(
            "SELECT count(*) FROM pg_index WHERE indrelid=to_regclass(%s)", (relation,)
        ).fetchone()
        == (len(unique),)
    )
    domain__require(
        connection.execute(
            "SELECT pg_get_userbyid(a.grantee),a.privilege_type,a.is_grantable FROM pg_class c, "
            "LATERAL aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) a WHERE c.oid=to_regclass(%s) AND a.grantee<>c.relowner ORDER BY 1,2",
            (relation,),
        ).fetchall()
        == (
            [(runtime, privilege, False) for privilege in ("DELETE", "INSERT", "SELECT", "UPDATE")]
            if domain_records
            else []
        )
    )
    domain__require(
        connection.execute(
            "SELECT count(*) FROM pg_attribute a WHERE a.attrelid=to_regclass(%s) AND a.attacl IS NOT NULL",
            (relation,),
        ).fetchone()
        == (0,)
    )
    predicate = "((tenant_id = NULLIF(current_setting('aep.tenant_id'::text, true), ''::text)) AND (application_project_id = NULLIF(current_setting('aep.project_id'::text, true), ''::text)))"
    domain__require(
        connection.execute(
            "SELECT polname,polcmd,polpermissive,polroles,pg_get_expr(polqual,polrelid,false),pg_get_expr(polwithcheck,polrelid,false) "
            "FROM pg_policy WHERE polrelid=to_regclass(%s) ORDER BY polname",
            (relation,),
        ).fetchall()
        == (
            [
                (
                    "allocation_inventory_original",
                    "r",
                    True,
                    [
                        connection.execute(
                            "SELECT oid FROM pg_roles WHERE rolname=%s", (owner,)
                        ).fetchone()[0]
                    ],
                    f"(SESSION_USER = '{migration}'::name)",
                    None,
                ),
                ("scoped", "*", True, [0], predicate, predicate),
            ]
            if domain_records
            else []
        )
    )
    domain__require(
        connection.execute(
            "SELECT count(*) FROM pg_rewrite WHERE ev_class=to_regclass(%s)", (relation,)
        ).fetchone()
        == (0,)
    )


def _verify_budgets(connection, owner, runtime, *, allocation_migration_role):
    """Inspect exact source-owned definitions, never learn them from live state."""
    owner_oid = None
    if allocation_migration_role is not None:
        budgets._role(allocation_migration_role)
        budgets._role(owner)
        budgets._require(allocation_migration_role not in (owner, runtime))
        row = connection.execute("SELECT oid FROM pg_roles WHERE rolname=%s", (owner,)).fetchone()
        budgets._require(
            type(row) is tuple and len(row) == 1 and (type(row[0]) is int) and (row[0] > 0)
        )
        owner_oid = row[0]
    for table, columns in budgets.COLUMNS.items():
        relation = "aep." + table
        budgets._require(
            connection.execute(
                "SELECT relkind,relpersistence,relrowsecurity,relforcerowsecurity,relispartition,pg_get_userbyid(relowner) FROM pg_class WHERE oid=to_regclass(%s)",
                (relation,),
            ).fetchone()
            == ("r", "p", True, True, False, owner)
        )
        budgets._require(
            connection.execute(
                "SELECT a.attname,t.typname,a.attnotnull,pg_get_expr(d.adbin,d.adrelid,false),a.attidentity,a.attgenerated FROM pg_attribute a JOIN pg_type t ON t.oid=a.atttypid LEFT JOIN pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum WHERE a.attrelid=to_regclass(%s) AND a.attnum>0 AND NOT a.attisdropped ORDER BY a.attnum",
                (relation,),
            ).fetchall()
            == [
                (
                    name,
                    {"bigint": "int8", "boolean": "bool", "text[]": "_text"}.get(kind, kind),
                    not nullable,
                    default,
                    "",
                    "",
                )
                for name, kind, nullable, default in columns
            ]
        )
        budgets._require(
            connection.execute(
                "SELECT polname,polcmd,polpermissive,polroles,pg_get_expr(polqual,polrelid,false),pg_get_expr(polwithcheck,polrelid,false) FROM pg_policy WHERE polrelid=to_regclass(%s) ORDER BY polname",
                (relation,),
            ).fetchall()
            == budgets.expected_policies(
                table, owner_oid, allocation_migration_role=allocation_migration_role
            )
        )
        budgets._require(
            connection.execute(
                "SELECT pg_get_userbyid(a.grantee),a.privilege_type,a.is_grantable FROM pg_class c, LATERAL aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) a WHERE c.oid=to_regclass(%s) AND a.grantee<>c.relowner ORDER BY 1,2",
                (relation,),
            ).fetchall()
            == [(runtime, "SELECT", False)]
        )
        budgets._require(
            connection.execute(
                "SELECT count(*) FROM pg_attribute col JOIN pg_class c ON c.oid=col.attrelid, LATERAL aclexplode(col.attacl) a WHERE c.oid=to_regclass(%s) AND a.grantee<>c.relowner",
                (relation,),
            ).fetchone()
            == (0,)
        )
        budgets._require(
            connection.execute(
                "SELECT conname,pg_get_constraintdef(oid,false),convalidated,conenforced,condeferrable,condeferred FROM pg_constraint WHERE conrelid=to_regclass(%s) AND contype<>'n' ORDER BY conname",
                (relation,),
            ).fetchall()
            == [
                (name, definition, True, True, False, False)
                for name, definition in sorted(budgets.CONSTRAINTS[table].items())
            ]
        )
        budgets._require(
            connection.execute(
                "SELECT count(*) FROM pg_constraint WHERE conrelid=to_regclass(%s) AND contype='n' AND (NOT convalidated OR NOT conenforced OR condeferrable OR condeferred)",
                (relation,),
            ).fetchone()
            == (0,)
        )
        unique = sorted(
            (
                name
                for name, definition in budgets.CONSTRAINTS[table].items()
                if definition.startswith(("PRIMARY KEY", "UNIQUE"))
            )
        )
        budgets._require(
            connection.execute(
                "SELECT c.conname,i.indisunique,i.indisvalid,i.indisready,i.indislive,i.indimmediate FROM pg_constraint c JOIN pg_index i ON i.indexrelid=c.conindid WHERE c.conrelid=to_regclass(%s) AND c.contype IN ('p','u') ORDER BY c.conname",
                (relation,),
            ).fetchall()
            == [(name, True, True, True, True, True) for name in unique]
        )
        budgets._require(
            connection.execute(
                "SELECT count(*) FROM pg_index WHERE indrelid=to_regclass(%s)", (relation,)
            ).fetchone()
            == (len(unique),)
        )
        for name, definition in budgets.CONSTRAINTS[table].items():
            if not definition.startswith("FOREIGN KEY"):
                continue
            budgets._require(
                connection.execute(
                    "SELECT t.tgrelid=c.conrelid,t.tgconstrrelid=CASE WHEN t.tgrelid=c.conrelid THEN c.confrelid ELSE c.conrelid END,n.nspname,p.proname,t.tgtype,t.tgisinternal,t.tgenabled IN ('O','A'),t.tgdeferrable,t.tginitdeferred,t.tgqual IS NULL,t.tgnargs,t.tgattr::text,t.tgrelid IN (c.conrelid,c.confrelid) FROM pg_constraint c JOIN pg_trigger t ON t.tgconstraint=c.oid JOIN pg_proc p ON p.oid=t.tgfoid JOIN pg_namespace n ON n.oid=p.pronamespace WHERE c.conrelid=to_regclass(%s) AND c.conname=%s ORDER BY p.proname",
                    (relation, name),
                ).fetchall()
                == [
                    (
                        child or f"REFERENCES aep.{table}(" in definition,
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
        expected = [
            ("enrollment_guard", "enrollment_source_guard", 62),
            ("immutable", "budget_immutable", 27),
            ("immutable_truncate", "budget_immutable", 34),
        ]
        if table in {"budget_allocations", "budget_projects", "budget_envelopes"}:
            expected.append(("partition", "budget_partition", 7))
        budgets._require(
            connection.execute(
                "SELECT t.tgname,p.proname,t.tgtype,t.tgenabled IN ('O','A'),t.tgdeferrable,t.tginitdeferred,t.tgqual IS NULL,t.tgnargs,t.tgattr::text,n.nspname,t.tgfoid=to_regprocedure('aep.'||p.proname||'()') FROM pg_trigger t JOIN pg_proc p ON p.oid=t.tgfoid JOIN pg_namespace n ON n.oid=p.pronamespace WHERE t.tgrelid=to_regclass(%s) AND NOT t.tgisinternal ORDER BY t.tgname",
                (relation,),
            ).fetchall()
            == [
                (name, function, mask, True, False, False, True, 0, "", "aep", True)
                for name, function, mask in expected
            ]
        )
        budgets._require(
            connection.execute(
                "SELECT count(*) FROM pg_rewrite WHERE ev_class=to_regclass(%s)", (relation,)
            ).fetchone()
            == (0,)
        )
    for name, (arguments, result, language, volatility, definer, body) in (
        budgets.PRIMITIVES | forward.BUDGET_FUNCTIONS
    ).items():
        parts = [part.strip().split() for part in arguments.split(",")] if arguments else []
        signature = "aep." + name + "(" + ",".join(part[1] for part in parts) + ")"
        budgets._require(
            connection.execute(
                "SELECT p.prosrc,p.prosecdef,p.proconfig,p.provolatile,p.prorettype::regtype::text,l.lanname,pg_get_userbyid(p.proowner),p.proargnames,p.proisstrict,p.proretset,p.proleakproof,p.proparallel,p.pronargdefaults FROM pg_proc p JOIN pg_language l ON l.oid=p.prolang WHERE p.oid=to_regprocedure(%s)",
                (signature,),
            ).fetchone()
            == (
                body,
                definer,
                ["search_path=pg_catalog, pg_temp"],
                volatility[0].lower(),
                result,
                language,
                owner,
                [part[0] for part in parts] or None,
                False,
                False,
                False,
                "u",
                0,
            )
        )
        budgets._require(
            connection.execute(
                "SELECT pg_get_userbyid(a.grantee),a.privilege_type,a.is_grantable FROM pg_proc p, LATERAL aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a WHERE p.oid=to_regprocedure(%s) AND a.grantee<>p.proowner ORDER BY 1,2",
                (signature,),
            ).fetchall()
            == ([(runtime, "EXECUTE", False)] if name == "budget_reserve" else [])
        )
        budgets._require(
            connection.execute(
                "SELECT has_function_privilege(%s,%s,'EXECUTE')", (runtime, signature)
            ).fetchone()
            == (name == "budget_reserve",)
        )


def _verify_runtime_membership(connection, runtime):
    """NOINHERIT does not exclude membership that permits SET ROLE."""
    app__require(
        connection.execute(
            "SELECT count(*) FROM pg_auth_members WHERE member=to_regrole(%s)", (runtime,)
        ).fetchone()
        == (0,)
    )


def _verify_application_catalog(connection, binding):
    """Fixed current migration-owned catalog, separate from installation custody."""
    app__application_authority(connection, binding)
    owner, runtime = (binding["owner_role"], binding["runtime_role"])
    _verify_runtime_membership(connection, runtime)
    verify_model_default_schema(connection, runtime)
    verify_duty_policy_schema(connection, runtime)
    verify_duty_assignment_schema(connection, runtime)
    app__human_leases(connection, owner, runtime)
    app__project_evidence(connection, owner, runtime)
    _verify_budgets(connection, owner, runtime, allocation_migration_role=binding["migration_role"])
    verify_allocation_policies(connection, owner, binding["migration_role"])
    verify_repository_schema(connection, owner, runtime)
    verify_artifact_destination_schema(connection, owner, runtime)
    verify_configuration_change_schema(connection, owner, runtime)
    app__require(
        connection.execute(
            "SELECT pg_get_userbyid(nspowner) FROM pg_namespace WHERE nspname='aep'"
        ).fetchone()
        == (owner,)
    )
    app__require(
        connection.execute(
            "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='aep' AND pg_get_userbyid(c.relowner)<>%s",
            (owner,),
        ).fetchone()
        == (0,)
    )
    app__require(
        connection.execute(
            "SELECT count(*) FROM pg_namespace n, LATERAL aclexplode(coalesce(n.nspacl,acldefault('n',n.nspowner))) a WHERE n.nspname='aep' AND a.grantee=0"
        ).fetchone()
        == (0,)
    )
    app__require(
        connection.execute(
            "SELECT has_schema_privilege(%s,'aep','USAGE'),has_schema_privilege(%s,'aep','CREATE')",
            (runtime, runtime),
        ).fetchone()
        == (True, False)
    )
    app__require(
        connection.execute(
            "SELECT c.relname,c.relrowsecurity,c.relforcerowsecurity,EXISTS(SELECT 1 FROM pg_policy p WHERE p.polrelid=c.oid) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='aep' AND c.relname=ANY(%s) ORDER BY c.relname",
            (list(app_RLS_TABLES),),
        ).fetchall()
        == [(name, True, True, True) for name in app_RLS_TABLES]
    )
    app__require(
        connection.execute(
            "SELECT has_column_privilege(%s,'aep.extension_uploads','referenced','UPDATE'), has_column_privilege(%s,'aep.extension_uploads','receipt','UPDATE')",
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
        app__require(
            connection.execute(
                "SELECT p.prosrc,p.prosecdef,p.proconfig,p.provolatile,p.prorettype::regtype::text,l.lanname,pg_get_userbyid(p.proowner),NOT EXISTS(SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a WHERE a.grantee<>p.proowner) FROM pg_proc p JOIN pg_language l ON l.oid=p.prolang WHERE p.oid=%s::regprocedure",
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
        app__require(
            connection.execute(
                "SELECT has_table_privilege(%s,%s,'SELECT'),has_table_privilege(%s,%s,'INSERT'),has_table_privilege(%s,%s,'DELETE'),has_table_privilege(%s,%s,'UPDATE')",
                (runtime, "aep." + name) * 4,
            ).fetchone()
            == (True, True, False, False)
        )
    for name in qualification_tables:
        app__qualification_policy(connection, name)
        app__require(
            connection.execute(
                "SELECT has_table_privilege(%s,%s,'TRUNCATE'),has_table_privilege(%s,%s,'REFERENCES'),has_table_privilege(%s,%s,'TRIGGER'),has_table_privilege(%s,%s,'MAINTAIN'),has_table_privilege(%s,%s,'SELECT WITH GRANT OPTION'),has_table_privilege(%s,%s,'INSERT WITH GRANT OPTION')",
                (runtime, "aep." + name) * 6,
            ).fetchone()
            == (False, False, False, False, False, False)
        )
        app__require(
            connection.execute(
                "SELECT coalesce(array_agg(a.attname ORDER BY a.attname) FILTER (WHERE has_column_privilege(%s,%s,a.attname,'UPDATE')),ARRAY[]::name[]),bool_or(has_column_privilege(%s,%s,a.attname,'UPDATE WITH GRANT OPTION') OR has_column_privilege(%s,%s,a.attname,'SELECT WITH GRANT OPTION') OR has_column_privilege(%s,%s,a.attname,'INSERT WITH GRANT OPTION') OR has_column_privilege(%s,%s,a.attname,'REFERENCES')) FROM pg_attribute a WHERE a.attrelid=%s::regclass AND a.attnum>0 AND NOT a.attisdropped",
                (runtime, "aep." + name) * 5 + ("aep." + name,),
            ).fetchone()
            == (["worker"] if name == "extension_qualification_claims" else [], False)
        )
        app__require(
            connection.execute(
                "SELECT t.tgenabled,t.tgfoid='aep.extension_qualification_guard()'::regprocedure,t.tgtype,t.tgqual IS NULL,t.tgattr::text='' FROM pg_trigger t WHERE t.tgrelid=%s::regclass AND t.tgname='qualification_guard' AND NOT t.tgisinternal",
                ("aep." + name,),
            ).fetchone()
            == ("O", True, 23, True, True)
        )
    for name in (*qualification_tables, "extension_upload_attempts"):
        app__require(
            connection.execute(
                "SELECT t.tgenabled,t.tgdeferrable,t.tginitdeferred,t.tgfoid='aep.extension_qualification_consistency()'::regprocedure,t.tgtype,t.tgqual IS NULL,t.tgattr::text='' FROM pg_trigger t WHERE t.tgrelid=%s::regclass AND t.tgname='qualification_consistency'",
                ("aep." + name,),
            ).fetchone()
            == ("O", True, True, True, 21, True, True)
        )
    for name in installation_tables:
        app__require(
            connection.execute(
                "SELECT t.tgenabled,t.tgfoid='aep.extension_installation_guard()'::regprocedure,t.tgtype,t.tgqual IS NULL,t.tgattr::text='' FROM pg_trigger t WHERE t.tgrelid=%s::regclass AND t.tgname='installation_guard' AND NOT t.tgisinternal",
                ("aep." + name,),
            ).fetchone()
            == ("O", True, 23, True, True)
        )
        if name != "extension_scope_heads":
            app__require(
                connection.execute(
                    "SELECT t.tgenabled,t.tgdeferrable,t.tginitdeferred,t.tgfoid='aep.extension_installation_consistency()'::regprocedure,t.tgtype,t.tgqual IS NULL,t.tgattr::text='' FROM pg_trigger t WHERE t.tgrelid=%s::regclass AND t.tgname='installation_consistency'",
                    ("aep." + name,),
                ).fetchone()
                == ("O", True, True, True, 21, True, True)
            )
    app__require(
        connection.execute(
            "SELECT t.tgenabled,t.tgfoid='aep.extension_reference_derive()'::regprocedure,t.tgtype,t.tgqual IS NULL,t.tgattr::text='' FROM pg_trigger t WHERE t.tgrelid='aep.extension_installation_references'::regclass AND t.tgname='reference_derive'"
        ).fetchone()
        == ("O", True, 21, True, True)
    )
    for name in ("extension_uploads", "extension_installation_references"):
        app__require(
            connection.execute(
                "SELECT t.tgenabled,t.tgdeferrable,t.tginitdeferred,t.tgfoid='aep.extension_reference_consistency()'::regprocedure,t.tgtype,t.tgqual IS NULL,t.tgattr::text='' FROM pg_trigger t WHERE t.tgrelid=%s::regclass AND t.tgname='reference_consistency'",
                ("aep." + name,),
            ).fetchone()
            == ("O", True, True, True, 21, True, True)
        )
    verify_case_worker_schema(connection, runtime)


def _verify_application(connection, binding, projection):
    """Exact records plus targeted catalogs; caller holds foundation lock."""
    owner, runtime = (binding["owner_role"], binding["runtime_role"])
    origin = projection["origin"]
    app__require(type(origin["target_version"]) is int and origin["target_version"] == 67)
    app__require(
        type(origin["postconditions_version"]) is int and origin["postconditions_version"] == 17
    )
    app__require(
        type(projection["units"]) is list
        and len(projection["units"]) == 67
        and all(type(unit["version"]) is int for unit in projection["units"])
        and ([unit["version"] for unit in projection["units"]] == list(range(1, 68)))
    )
    app__application_authority(connection, binding)
    connection.execute("SET LOCAL search_path=pg_catalog")
    _verify_application_catalog(connection, binding)
    ledger_name = binding["migration_ledger"].split(".")[-1]
    for name in (
        ledger_name,
        app_CHECKSUMS,
        app_PROVENANCE,
        "local_platforms",
        "local_journal_pins",
    ):
        app__require(
            connection.execute(
                "SELECT c.relkind,c.relpersistence FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='aep' AND c.relname=%s",
                (name,),
            ).fetchone()
            == ("r", "p")
        )
    app__require(
        app__columns(connection, ledger_name)
        == [("version", "int4", True), ("applied_at", "timestamptz", True)]
    )
    app__require(
        app__columns(connection, app_CHECKSUMS)
        == [("version", "int4", True), ("checksum", "text", True)]
    )
    app__require(
        connection.execute(
            "SELECT pg_get_constraintdef(oid,false),convalidated,conenforced FROM pg_constraint WHERE conrelid='aep.application_migration_checksums'::regclass AND conname='application_migration_checksums_version_check'"
        ).fetchall()
        == [("CHECK (((version >= 1) AND (version <= 67)))", True, True)]
    )
    app__require(
        app__columns(connection, app_PROVENANCE)
        == [("singleton", "bool", True), ("origin", "jsonb", True)]
    )
    app__require(
        app__columns(connection, "local_platforms")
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
    app__require(
        app__columns(connection, "local_journal_pins")
        == [
            ("deployment_id", "text", True),
            ("environment_id", "text", True),
            ("recovery_generation", "text", True),
            ("record", "jsonb", True),
        ]
    )
    for name, columns in (
        (ledger_name, {"version"}),
        (app_CHECKSUMS, {"version", "checksum"}),
        (app_PROVENANCE, {"singleton", "origin"}),
    ):
        app__runtime_metadata_reads(connection, runtime, name, columns)
        app__public_excluded(connection, name)
    app__require(
        connection.execute(
            "SELECT has_table_privilege(%s,'aep.local_platforms','SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,MAINTAIN'),has_column_privilege(%s,'aep.local_platforms','original_installation','SELECT'),has_column_privilege(%s,'aep.local_platforms','original_installation','SELECT WITH GRANT OPTION'),has_column_privilege(%s,'aep.local_platforms','original_installation','INSERT,UPDATE,REFERENCES')",
            (runtime, runtime, runtime, runtime),
        ).fetchone()
        == (False, True, False, False)
    )
    app__public_excluded(connection, "local_platforms")
    ledger = sql.Identifier("aep", ledger_name)
    app__require(
        connection.execute(
            sql.SQL("SELECT version FROM {} ORDER BY version").format(ledger)
        ).fetchall()
        == [(unit["version"],) for unit in projection["units"]]
    )
    app__require(
        connection.execute(
            "SELECT version,checksum FROM aep.application_migration_checksums ORDER BY version"
        ).fetchall()
        == [(unit["version"], unit["checksum"]) for unit in projection["units"]]
    )
    app__require(
        connection.execute("SELECT singleton,origin FROM aep.application_schema_origin").fetchall()
        == [(True, projection["origin"])]
    )
    app__guard(
        connection, "local_platforms", "original_installation", "local_original_guard", 31, owner
    )
    app__guard(
        connection, "local_journal_pins", "original_installation", "local_original_guard", 7, owner
    )
    for name in (app_CHECKSUMS, app_PROVENANCE):
        app__guard(
            connection, name, "immutable_schema_origin", "immutable_schema_origin", 62, owner
        )
    seal_verify_seal(connection, owner, runtime)


def _verify_domain_functions(connection, owner, ledger):
    for name, body in (
        ("domain_custody_immutable", domain_IMMUTABLE_BODY),
        ("domain_original_guard", domain_GUARD_BODY),
    ):
        domain__require(
            connection.execute(
                "SELECT p.prosrc,p.prosecdef,p.proconfig,p.provolatile,p.prorettype::regtype::text,l.lanname,pg_get_userbyid(p.proowner),p.proargnames,p.proisstrict,p.proretset,p.proleakproof,p.proparallel,p.pronargdefaults,p.prokind FROM pg_proc p JOIN pg_language l ON l.oid=p.prolang WHERE p.oid=to_regprocedure(%s)",
                ("aep." + name + "()",),
            ).fetchone()
            == (
                body,
                False,
                ["search_path=pg_catalog"],
                "v",
                "trigger",
                "plpgsql",
                owner,
                None,
                False,
                False,
                False,
                "u",
                0,
                "f",
            )
        )
        domain__require(
            connection.execute(
                "SELECT count(*) FROM pg_proc p,LATERAL aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a WHERE p.oid=to_regprocedure(%s) AND a.grantee<>p.proowner",
                ("aep." + name + "()",),
            ).fetchone()
            == (0,)
        )
    expected = []
    for table in (ledger, domain_CHECKSUMS, domain_PROVENANCE):
        expected.append((table, "immutable", "domain_custody_immutable", 62))
    expected += [
        ("domain_records", "enrollment_guard", "enrollment_source_guard", 62),
        (domain_TABLE, "immutable", "domain_original_guard", 31),
        (domain_TABLE, "immutable_truncate", "domain_custody_immutable", 34),
    ]
    domain__require(
        connection.execute(
            "SELECT c.relname,t.tgname,p.proname,t.tgtype FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_proc p ON p.oid=t.tgfoid WHERE c.relnamespace='aep'::regnamespace AND NOT t.tgisinternal AND c.relname=ANY(%s) ORDER BY 1,2",
            ([ledger, domain_CHECKSUMS, domain_PROVENANCE, domain_TABLE, "domain_records"],),
        ).fetchall()
        == sorted(expected)
    )
    domain__require(
        connection.execute(
            "SELECT count(*) FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_proc p ON p.oid=t.tgfoid WHERE c.relnamespace='aep'::regnamespace AND (t.tgenabled NOT IN ('O','A') OR t.tgqual IS NOT NULL OR t.tgnargs<>0 OR t.tgattr::text<>'' OR t.tgargs<>''::bytea OR t.tgparentid<>0 OR t.tgdeferrable OR t.tginitdeferred OR t.tgoldtable IS NOT NULL OR t.tgnewtable IS NOT NULL OR (NOT t.tgisinternal AND p.pronamespace<>c.relnamespace))"
        ).fetchone()
        == (0,)
    )
    domain__require(
        connection.execute(
            "SELECT t.tgrelid=c.conrelid,t.tgconstrrelid=CASE WHEN t.tgrelid=c.conrelid THEN c.confrelid ELSE c.conrelid END,n.nspname,p.proname,t.tgtype,t.tgisinternal,t.tgenabled IN ('O','A') FROM pg_constraint c JOIN pg_trigger t ON t.tgconstraint=c.oid JOIN pg_proc p ON p.oid=t.tgfoid JOIN pg_namespace n ON n.oid=p.pronamespace WHERE c.conrelid='aep.domain_installation_originals'::regclass AND c.conname='domain_original_schema' ORDER BY p.proname"
        ).fetchall()
        == [
            (child, True, "pg_catalog", function, mask, True, True)
            for child, function, mask in (
                (True, "RI_FKey_check_ins", 5),
                (True, "RI_FKey_check_upd", 17),
                (False, "RI_FKey_noaction_del", 9),
                (False, "RI_FKey_noaction_upd", 17),
            )
        ]
    )
    signatures = {
        name
        + "("
        + ",".join(part.strip().split()[1] for part in definition[0].split(",") if part)
        + ")"
        for name, definition in (domain_PRIMITIVES | forward.BUDGET_FUNCTIONS).items()
    }
    signatures |= {"domain_custody_immutable()", "domain_original_guard()"}
    signatures |= {name + "()" for name in forward.FUNCTIONS}
    expected_functions = {
        connection.execute("SELECT to_regprocedure(%s)::oid", ("aep." + signature,)).fetchone()[0]
        for signature in signatures
    }
    domain__require(None not in expected_functions)
    domain__require(
        {
            row[0]
            for row in connection.execute(
                "SELECT oid FROM pg_proc WHERE pronamespace='aep'::regnamespace"
            ).fetchall()
        }
        == expected_functions
    )


def _verify_domain(connection, binding, projection):
    """Fixed catalogs and exact originals; never create or repair while observing."""
    profile = _profile(binding, projection)
    owner, runtime, migration = (
        binding[name + "_role"] for name in ("owner", "runtime", "migration")
    )
    ledger = binding["migration_ledger"].split(".")[-1]
    domain__require(
        connection.execute("SELECT current_database(),current_user,session_user").fetchone()
        == (profile, owner, migration)
    )
    for role, login in ((owner, False), (runtime, True), (migration, True)):
        domain__require(
            connection.execute(
                "SELECT rolcanlogin,rolsuper,rolbypassrls,rolcreatedb,rolcreaterole,rolinherit,rolreplication FROM pg_roles WHERE rolname=%s",
                (role,),
            ).fetchone()
            == (login, False, False, False, False, False, False)
        )
    domain__require(
        connection.execute(
            "SELECT count(*) FROM pg_auth_members WHERE member=to_regrole(%s)", (runtime,)
        ).fetchone()
        == (0,)
    )
    domain__require(
        connection.execute(
            "SELECT pg_get_userbyid(nspowner) FROM pg_namespace WHERE nspname='aep'"
        ).fetchone()
        == (owner,)
    )
    domain__require(
        connection.execute(
            "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname=current_database()"
        ).fetchone()
        == (owner,)
    )
    domain__require(
        connection.execute(
            "SELECT pg_get_userbyid(a.grantee),a.privilege_type,a.is_grantable FROM pg_namespace n,LATERAL aclexplode(coalesce(n.nspacl,acldefault('n',n.nspowner))) a WHERE n.nspname='aep' AND a.grantee<>n.nspowner ORDER BY 1,2"
        ).fetchall()
        == [(runtime, "USAGE", False)]
    )
    definitions = domain__definitions(ledger)
    columns = {
        **domain_COLUMNS,
        ledger: [("version", "int4", None), ("applied_at", "timestamptz", "now()")],
    }
    for table, fields in columns.items():
        domain__relation(
            connection,
            table,
            fields,
            definitions[table],
            owner,
            runtime,
            domain_records=table == "domain_records",
            migration=migration,
        )
    _verify_budgets(connection, owner, runtime, allocation_migration_role=migration)
    tables = set(columns) | set(domain_BUDGET_COLUMNS) | set(forward.TABLES)
    domain__require(
        set(
            row[0]
            for row in connection.execute(
                "SELECT relname FROM pg_class WHERE relnamespace='aep'::regnamespace AND relkind<>'i'"
            ).fetchall()
        )
        == tables
    )
    domain__require(
        connection.execute(
            "SELECT count(*) FROM pg_class WHERE relnamespace='aep'::regnamespace AND (pg_get_userbyid(relowner)<>%s OR relpersistence<>'p' OR relispartition)",
            (owner,),
        ).fetchone()
        == (0,)
    )
    _verify_domain_functions(connection, owner, ledger)
    domain__require(
        connection.execute(
            sql.SQL("SELECT version FROM {} ORDER BY version").format(sql.Identifier("aep", ledger))
        ).fetchall()
        == [(1,), (2,), (3,)]
    )
    domain__require(
        connection.execute(
            "SELECT version,checksum FROM aep.domain_migration_checksums ORDER BY version"
        ).fetchall()
        == [(row["version"], row["checksum"]) for row in projection["units"]]
    )
    origin = projection["origin"]
    raw = canonical_json(origin)
    domain__require(
        connection.execute(
            "SELECT singleton,domain,database_origin_sha256,origin,origin_bytes,origin_sha256 FROM aep.domain_schema_origin"
        ).fetchall()
        == [
            (
                True,
                profile,
                origin["database_origin_sha256"],
                origin,
                raw,
                digest(raw),
            )
        ]
    )


def verify_predecessor(connection, binding, projection):
    """Frozen M67/M3 originals and catalog, without historical projection."""
    if binding["database_name"] == "application_db":
        _verify_application(connection, binding, projection)
    else:
        _verify_domain(connection, binding, projection)


def _profile(binding, projection):
    domain = binding["database_name"]
    domain__require(domain in ("knowledge_db", "memory_db"))
    origin = projection["origin"]
    domain__require(
        origin["format"] == "aep." + domain.removesuffix("_db") + "-installation-schema-origin.v1"
    )
    domain__require(origin["domain"] == domain)
    domain__require(type(origin["target_version"]) is int and origin["target_version"] == 3)
    domain__require(
        type(origin["postconditions_version"]) is int and origin["postconditions_version"] == 2
    )
    domain__require(type(projection["units"]) is list and len(projection["units"]) == 3)
    domain__require(
        all(
            type(row["version"]) is int and row["version"] == n
            for n, row in enumerate(projection["units"], 1)
        )
    )
    return domain


def verify_domain_catalog(connection, binding):
    """Only migration-owned relations; installation custody is checked separately."""
    owner, runtime, migration = (
        binding[key + "_role"] for key in ("owner", "runtime", "migration")
    )
    domain__require(binding["database_name"] in ("knowledge_db", "memory_db"))
    domain__require(
        connection.execute("SELECT current_database(),current_user,session_user").fetchone()
        == (binding["database_name"], owner, migration)
    )
    domain__require(
        connection.execute(
            "SELECT pg_get_userbyid(nspowner) FROM pg_namespace WHERE nspname='aep'"
        ).fetchone()
        == (owner,)
    )
    domain__require(
        connection.execute(
            "SELECT pg_get_userbyid(a.grantee),a.privilege_type,a.is_grantable FROM pg_namespace n,LATERAL aclexplode(coalesce(n.nspacl,acldefault('n',n.nspowner))) a WHERE n.nspname='aep' AND a.grantee<>n.nspowner ORDER BY 1,2"
        ).fetchall()
        == [(runtime, "USAGE", False)]
    )
    domain__relation(
        connection,
        "domain_records",
        domain_COLUMNS["domain_records"],
        domain__definitions("unused")["domain_records"],
        owner,
        runtime,
        domain_records=True,
        migration=migration,
    )
    _verify_budgets(connection, owner, runtime, allocation_migration_role=migration)
    domain__require(
        connection.execute(
            "SELECT t.tgname,p.proname,t.tgtype FROM pg_trigger t JOIN pg_proc p ON p.oid=t.tgfoid WHERE t.tgrelid='aep.domain_records'::regclass AND NOT t.tgisinternal ORDER BY t.tgname"
        ).fetchall()
        == [("enrollment_guard", "enrollment_source_guard", 62)]
    )
    ledger = binding["migration_ledger"].split(".")[-1]
    migration_tables = {"domain_records", ledger} | set(domain_BUDGET_COLUMNS) | set(forward.TABLES)
    # These fixed custody names are owned and fully checked by installation.
    custody_tables = {domain_CHECKSUMS, domain_PROVENANCE, domain_TABLE}
    tables = {
        row[0]
        for row in connection.execute(
            "SELECT relname FROM pg_class WHERE relnamespace='aep'::regnamespace AND relkind<>'i'"
        ).fetchall()
    }
    domain__require(migration_tables <= tables <= migration_tables | custody_tables)
    domain__require(
        connection.execute(
            "SELECT count(*) FROM pg_class WHERE relnamespace='aep'::regnamespace AND (pg_get_userbyid(relowner)<>%s OR relpersistence<>'p' OR relispartition)",
            (owner,),
        ).fetchone()
        == (0,)
    )
    signatures = {
        name
        + "("
        + ",".join(part.strip().split()[1] for part in definition[0].split(",") if part)
        + ")"
        for name, definition in (domain_PRIMITIVES | forward.BUDGET_FUNCTIONS).items()
    }
    signatures |= {name + "()" for name in forward.FUNCTIONS}
    expected = {
        connection.execute("SELECT to_regprocedure(%s)::oid", ("aep." + name,)).fetchone()[0]
        for name in signatures
    }
    domain__require(None not in expected)
    actual = {
        row[0]
        for row in connection.execute(
            "SELECT oid FROM pg_proc WHERE pronamespace='aep'::regnamespace AND proname NOT IN ('domain_custody_immutable','domain_original_guard')"
        ).fetchall()
    }
    domain__require(actual == expected)


def verify_migration_catalog(connection, binding):
    """Frozen complete M67/M3 catalog predicates, before append and on replay."""
    app__require(connection.info.transaction_status == TransactionStatus.INTRANS)
    app__require(binding["database_name"] in ("application_db", "knowledge_db", "memory_db"))
    app__require(
        connection.execute("SELECT current_user,session_user,current_database()").fetchone()
        == (binding["owner_role"], binding["migration_role"], binding["database_name"])
    )
    owner, migration, runtime = (
        binding[name + "_role"] for name in ("owner", "migration", "runtime")
    )
    for role in (owner, migration, runtime):
        budgets._role(role)
    app__require(len({owner, migration, runtime}) == 3)
    app__require(
        connection.execute(
            "SELECT rolname,rolcanlogin,rolsuper,rolbypassrls,rolcreatedb,rolcreaterole,rolinherit,rolreplication FROM pg_roles WHERE rolname=ANY(%s) ORDER BY rolname",
            ([owner, migration, runtime],),
        ).fetchall()
        == sorted(
            [
                (owner, False, False, False, False, False, False, False),
                (migration, True, False, False, False, False, False, False),
                (runtime, True, False, False, False, False, False, False),
            ]
        )
    )
    app__require(
        connection.execute(
            "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname=current_database()"
        ).fetchone()
        == (owner,)
    )
    connection.execute("SET LOCAL search_path=pg_catalog")
    from .enrollment_schema import verify_forward_catalog

    if binding["database_name"] == "application_db":
        _verify_application_catalog(connection, binding)
    else:
        _verify_runtime_membership(connection, runtime)
        verify_domain_catalog(connection, binding)
    verify_forward_catalog(connection, binding)


domain_GUARD_BODY = """BEGIN
  IF TG_OP <> 'INSERT' THEN RAISE EXCEPTION 'Immutable domain original'; END IF;
  IF NEW.domain NOT IN ('knowledge_db','memory_db')
    OR NEW.domain IS DISTINCT FROM current_database()
    OR NEW.origin->>'domain' IS DISTINCT FROM NEW.domain
    OR NEW.origin->>'format' IS DISTINCT FROM
      ('aep.' || split_part(NEW.domain,'_',1) || '-installation-database-origin.v1')
    OR NEW.origin#>>'{identity,deployment_id}' IS DISTINCT FROM NEW.deployment_id
    OR NEW.origin#>>'{identity,environment_id}' IS DISTINCT FROM NEW.environment_id
    OR NEW.origin#>>'{identity,recovery_generation}' IS DISTINCT FROM NEW.recovery_generation
    OR NEW.pin_record->'installation' IS DISTINCT FROM NEW.origin->'installation'
    OR NEW.pin_record#>'{pin,identity}' IS DISTINCT FROM NEW.origin->'identity'
    OR NEW.pin_record#>>'{pin,profile_sha256}' IS DISTINCT FROM NEW.origin->>'profile_sha256'
  THEN RAISE EXCEPTION 'Invalid domain original'; END IF;
  RETURN NEW;
END;
"""


seal_SOURCE_TABLES = (
    "local_operators",
    "local_enrollments",
    "local_challenges",
    "local_buckets",
    "local_attempts",
    "local_sessions",
    "local_audit",
    "local_outbox",
    "local_denials",
)

seal_PROTECTED_TABLES = (
    "local_platforms",
    *seal_SOURCE_TABLES,
    "local_journal_pins",
    "local_journal_operations",
)

seal_GUARD_BODY = """DECLARE a record; d text; e text; expected jsonb;
BEGIN
  IF TG_TABLE_NAME='local_platforms' THEN
    IF TG_OP='INSERT' THEN
      IF NEW.mutation_seal IS NOT NULL THEN RAISE EXCEPTION 'Invalid initial seal'; END IF;
      RETURN NEW;
    END IF;
    IF TG_OP='DELETE' OR OLD.mutation_seal IS NOT NULL THEN
      RAISE EXCEPTION 'Immutable local source';
    END IF;
    IF NEW.mutation_seal IS NOT NULL THEN
      expected:=jsonb_build_object('format','aep.local-mutation-seal.v1',
        'original_installation',OLD.original_installation,
        'completed_enrollment',OLD.completed_enrollment,'epoch',OLD.epoch,
        'sequence',OLD.sequence,'head_sha256',OLD.head_sha256);
      IF OLD.original_installation IS NULL OR NEW.mutation_seal IS DISTINCT FROM expected
        OR (to_jsonb(NEW)-'mutation_seal') IS DISTINCT FROM (to_jsonb(OLD)-'mutation_seal') THEN
        RAISE EXCEPTION 'Invalid local seal';
      END IF;
    END IF;
    RETURN NEW;
  END IF;
  IF TG_OP='UPDATE' AND (NEW.deployment_id IS DISTINCT FROM OLD.deployment_id
    OR NEW.environment_id IS DISTINCT FROM OLD.environment_id) THEN
    RAISE EXCEPTION 'Immutable local scope';
  END IF;
  IF TG_OP='DELETE' THEN d:=OLD.deployment_id; e:=OLD.environment_id;
  ELSE d:=NEW.deployment_id; e:=NEW.environment_id; END IF;
  SELECT mutation_seal,recovery_generation INTO a FROM aep.local_platforms
    WHERE deployment_id=d AND environment_id=e FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'Missing local source'; END IF;
  IF TG_TABLE_NAME='local_outbox' AND TG_OP='UPDATE' THEN
    IF OLD.external_acknowledgment='pending' AND NEW.external_acknowledgment='verified'
      AND (to_jsonb(NEW)-'external_acknowledgment')=(to_jsonb(OLD)-'external_acknowledgment')
      AND EXISTS(SELECT 1 FROM aep.local_journal_operations j
        WHERE j.deployment_id=d AND j.environment_id=e AND j.recovery_generation=a.recovery_generation
        AND j.kind='publish' AND j.state='verified'
        AND j.receipt->'sequence'=to_jsonb(NEW.sequence)
        AND j.receipt->>'event_sha256'=NEW.event_sha256) THEN RETURN NEW; END IF;
    RAISE EXCEPTION 'Invalid sealed-source drain';
  END IF;
  IF a.mutation_seal IS NOT NULL THEN RAISE EXCEPTION 'Sealed local source'; END IF;
  IF TG_OP='DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END;
"""

seal_TRUNCATE_BODY = """BEGIN RAISE EXCEPTION 'Retained local source'; END;
"""

seal_JOURNAL_GUARD_SHA256 = "b8b915b36e67490e13f5111e7c3366e784dbe17ae00f6d8f331b038639485798"

seal_JOURNAL_VERSION_SHA256 = "5128b5d4450cbffa98997f5c4b633807bff4fbba33823447956ccc7b98dd3cc3"


def seal__require(condition):
    if not condition:
        raise ValueError("installation_schema_unresolved")


def seal__function(
    connection,
    signature,
    owner,
    runtime,
    body_sha256,
    language="plpgsql",
    result="trigger",
    volatility="v",
):
    row = connection.execute(
        "SELECT pg_get_userbyid(p.proowner),p.prosecdef,p.proconfig,p.prosrc,l.lanname,"
        "p.prorettype::regtype::text,p.provolatile,p.prokind,p.proleakproof "
        "FROM pg_proc p JOIN pg_language l ON l.oid=p.prolang WHERE p.oid=to_regprocedure(%s)",
        (signature,),
    ).fetchone()
    seal__require(row is not None)
    seal__require(row[:3] == (owner, False, ["search_path=pg_catalog"]))
    seal__require(hashlib.sha256(row[3].encode()).hexdigest() == body_sha256)
    seal__require(row[4:] == (language, result, volatility, "f", False))
    privileges = connection.execute(
        "SELECT pg_get_userbyid(a.grantee),a.privilege_type,a.is_grantable "
        "FROM pg_proc p,LATERAL aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a "
        "WHERE p.oid=to_regprocedure(%s) ORDER BY 1,2,3",
        (signature,),
    ).fetchall()
    seal__require(privileges == sorted([(owner, "EXECUTE", False), (runtime, "EXECUTE", False)]))


def seal__trigger(connection, table, trigger, function, event_mask, args=b""):
    row = connection.execute(
        "SELECT t.tgenabled,t.tgtype,t.tgqual,t.tgnargs,t.tgattr::text,t.tgargs,"
        "t.tgparentid,t.tgconstraint,t.tgoldtable,t.tgnewtable "
        "FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace "
        "WHERE n.nspname='aep' AND c.relname=%s AND t.tgname=%s AND NOT t.tgisinternal "
        "AND t.tgfoid=to_regprocedure(%s)",
        (table, trigger, "aep." + function + "()"),
    ).fetchone()
    seal__require(row == ("O", event_mask, None, int(bool(args)), "", args, 0, 0, None, None))


def seal_verify_seal(connection, owner, runtime):
    """Exact seal and drain predicates, readable under migration or runtime role."""
    seal__require(
        connection.execute(
            "SELECT a.attname,t.typname,a.attnotnull,pg_get_expr(d.adbin,d.adrelid),a.attgenerated,a.attidentity "
            "FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid JOIN pg_namespace n ON n.oid=c.relnamespace "
            "JOIN pg_type t ON t.oid=a.atttypid LEFT JOIN pg_attrdef d ON d.adrelid=c.oid AND d.adnum=a.attnum "
            "WHERE n.nspname='aep' AND c.relname='local_platforms' AND a.attname='mutation_seal' "
            "AND a.attnum>0 AND NOT a.attisdropped"
        ).fetchall()
        == [("mutation_seal", "jsonb", False, None, "", "")]
    )
    seal__require(
        connection.execute(
            "SELECT has_column_privilege(%s,'aep.local_platforms','mutation_seal','SELECT'),"
            "has_column_privilege(%s,'aep.local_platforms','mutation_seal','SELECT WITH GRANT OPTION'),"
            "has_column_privilege(%s,'aep.local_platforms','mutation_seal','INSERT,UPDATE,REFERENCES')",
            (runtime, runtime, runtime),
        ).fetchone()
        == (True, False, False)
    )
    for name, body in (
        ("local_mutation_guard", seal_GUARD_BODY),
        ("local_mutation_truncate", seal_TRUNCATE_BODY),
    ):
        seal__function(
            connection,
            "aep." + name + "()",
            owner,
            runtime,
            hashlib.sha256(body.encode()).hexdigest(),
        )
    seal__function(
        connection, "aep.local_journal_guard()", owner, runtime, seal_JOURNAL_GUARD_SHA256
    )
    seal__function(
        connection,
        "aep.local_journal_object_version(jsonb,text)",
        owner,
        runtime,
        seal_JOURNAL_VERSION_SHA256,
        language="sql",
        result="boolean",
        volatility="i",
    )
    for table in ("local_platforms", *seal_SOURCE_TABLES):
        seal__trigger(connection, table, "mutation_seal", "local_mutation_guard", 31)
    for table in seal_PROTECTED_TABLES:
        seal__trigger(connection, table, "mutation_seal_truncate", "local_mutation_truncate", 34)
    for table, events in (
        ("local_journal_pins", 31),
        ("local_journal_operations", 31),
        ("local_outbox", 27),
    ):
        seal__trigger(
            connection,
            table,
            "journal_publication",
            "local_journal_guard",
            events,
            runtime.encode() + b"\0",
        )
