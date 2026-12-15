"""Complete, source-declared composed catalog; no observed database is an oracle."""

import hashlib

from psycopg import sql

from ai_support.contracts import canonical_json
from ai_support.db import current_source_registration_schema as catalog
from ai_support.db.application_service_binding import PREFIXES
from ai_support.db.mutation_seal import verify_seal
from ai_support.deployment_control.worker_seal_purpose_migration import verify_case_worker_seal
from ai_support.domain_budgets.enrollment_forward import _binding

from . import command_loader_schema as loader
from . import initial_application_schema as initial
from . import message_application_schema as message
from . import terminal_census_sql as census

# Qualified only by the separately declared source-assembly reference trial.
PREDECESSOR_SHA256 = "3b04e6e6845c47bf7c6db66352ab4a0ea2b1b35eb027bd94b2f55ef124e0504e"
SUCCESSOR_SHA256 = "df5ee2b92417032eea14fee69702159349fd6861e226643c76c3c953b6201478"
EXPECTED_RELATIONS = (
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
    "application_migrations",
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
    "case_worker_bindings",
    "cases",
    "cloud_workspaces",
    "command_handoffs",
    "command_inputs",
    "command_receipts",
    "commands",
    "configuration_evidence",
    "configuration_pending_publications",
    "configuration_publication_activations",
    "configuration_publication_heads",
    "configuration_publication_imports",
    "configuration_verification_budgets",
    "configuration_verification_completions",
    "configuration_verification_grants",
    "configuration_verification_plans",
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
    "lifecycle_operator_receipts",
    "lifecycle_registrations",
    "local_attempts",
    "local_audit",
    "local_buckets",
    "local_challenges",
    "local_denials",
    "local_enrollments",
    "local_journal_operations",
    "local_journal_pins",
    "local_operators",
    "local_outbox",
    "local_platforms",
    "local_sessions",
    "model_catalog_checks",
    "model_catalog_claims",
    "model_connection_revisions",
    "model_connections",
    "model_credential_audit",
    "model_credential_outbox",
    "model_credentials",
    "model_gateway_acknowledgements",
    "model_gateway_boot_history",
    "model_gateway_boots",
    "model_gateway_command_receipts",
    "model_gateway_designations",
    "model_gateway_generations",
    "model_gateway_load_heads",
    "model_gateway_loads",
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
    "resource_control_budgets",
    "resource_control_ingestions",
    "resource_control_outbox",
    "resource_control_recovery_history",
    "resource_control_registration_status",
    "resource_control_registrations",
    "resource_control_requests",
    "resource_control_roots",
    "resource_control_sequences",
    "resource_control_sources",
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


def _require(value):
    if not value:
        raise ValueError("Case terminal census catalog unavailable")


def _values(domain, service, login="case_command_control"):
    return {
        "LOGIN": service[login + "_role"],
        "OWNER": domain["owner_role"],
        "DEPLOYMENT": service["deployment_id"],
        "ENVIRONMENT": service["environment_id"],
        "SERVICE_BINDING": canonical_json(service).decode(),
        "DOMAIN_BINDING": canonical_json(domain).decode(),
        "PLATFORM_LOCK": canonical_json(
            ["aep.local", service["deployment_id"], service["environment_id"]]
        ).decode(),
        "LIFECYCLE_LOCK": canonical_json(
            ["aep.lifecycle", service["deployment_id"], service["environment_id"]]
        ).decode(),
    }


def _substitute(connection, template, values):
    for name, value in values.items():
        template = template.replace("@" + name + "@", sql.Literal(value).as_string(connection))
    return template


def policy_expression(connection, domain, service):
    return _substitute(connection, census.POLICY_EXPRESSION, _values(domain, service))


def policy_definition(connection, domain, service):
    login, owner = (
        sql.Literal(value).as_string(connection)
        for value in (
            service["case_command_control_role"],
            domain["owner_role"],
        )
    )
    return (
        f"((SESSION_USER = {login}::name) AND (CURRENT_USER = {owner}::name) AND "
        "(tenant_id = NULLIF(current_setting('aep.tenant_id'::text, true), ''::text)) AND "
        "(application_project_id = NULLIF(current_setting('aep.project_id'::text, true), ''::text)))"
    )


def function_body(connection, domain, service):
    values = _values(domain, service) | {
        "CENSUS_RELATIONS": ["aep." + name for name in census.TABLES],
        "GRAPH_RELATIONS": ["aep." + name for name in census.GRAPH_TABLES],
        "CATALOG_RELATIONS": list(EXPECTED_RELATIONS),
        "CENSUS_POLICY": policy_definition(connection, domain, service),
    }
    body = _substitute(connection, census.body(), values)
    return body.replace("@WORKER_CHECKS@", census.worker_record_checks())


def _declared_functions(connection, domain, service, successor):
    for module, role in (
        (initial, "case_initial_writer"),
        (message, "case_command_control"),
        (loader, "case_command_control"),
    ):
        for definition, body in zip(
            module.FUNCTIONS, module._bodies(connection, domain, service), strict=True
        ):
            yield definition, body, role
    if successor:
        yield (
            ("assert_case_terminal_census", census.ARGUMENTS, "void", False),
            function_body(connection, domain, service),
            "case_command_control",
        )


def _normalized_body(connection, body, domain, service, login):
    # Only exact authenticated installation substitutions are normalized. The
    # complete observed body must match the source declaration before this call.
    substitutions = _values(domain, service, login) | {
        "CENSUS_POLICY": policy_definition(connection, domain, service),
    }
    ordered = sorted(
        substitutions.items(),
        key=lambda item: len(sql.Literal(item[1]).as_string(connection)),
        reverse=True,
    )
    for name, value in ordered:
        body = body.replace(sql.Literal(value).as_string(connection), "'@" + name + "@'")
    return hashlib.sha256(body.encode()).hexdigest()


def observe_catalog(connection, bindings, service, *, deployment_id, environment_id, successor):
    """Read all catalog objects; source comparisons precede bound-role normalization."""
    domain, service = loader._authority(
        connection, bindings, service, deployment_id, environment_id
    )
    checked = _binding(
        connection,
        sql.Identifier("aep", "application_migrations"),
        domain["runtime_role"],
        "application_db",
    )
    _require(all(domain[name] == value for name, value in checked.items()))
    for prefix in PREFIXES:
        _require(
            connection.execute(
                "SELECT rolcanlogin,rolsuper,rolbypassrls,rolcreatedb,rolcreaterole,rolinherit,rolreplication "
                "FROM pg_roles WHERE rolname=%s",
                (service[prefix + "_role"],),
            ).fetchone()
            == (True, False, False, False, False, False, False)
        )
        _require(
            connection.execute(
                "SELECT count(*) FROM pg_auth_members WHERE member=to_regrole(%s)",
                (service[prefix + "_role"],),
            ).fetchone()
            == (0,)
        )
    verify_case_worker_seal(connection, domain["runtime_role"])
    verify_seal(connection, domain["owner_role"], domain["runtime_role"])
    initial.verify_schema(
        connection, bindings, service, deployment_id=deployment_id, environment_id=environment_id
    )
    loader.verify_schema(
        connection, bindings, service, deployment_id=deployment_id, environment_id=environment_id
    )
    _require(
        connection.execute(
            "SELECT version FROM aep.application_migrations ORDER BY version"
        ).fetchall()
        == [(n,) for n in range(1, 72)]
    )
    result = catalog._catalog(connection, domain)
    functions = {(row[0], row[1]): row for row in result["functions"]}
    roles = {service[prefix + "_role"]: "$service:" + prefix for prefix in PREFIXES}
    for (name, arguments, returns, definer), body, login in _declared_functions(
        connection, domain, service, successor
    ):
        signature = loader._signature(name, arguments)
        observed = connection.execute(
            "SELECT prosrc FROM pg_proc WHERE oid=to_regprocedure(%s)", (signature,)
        ).fetchone()
        _require(observed == (body,))
        types = ", ".join(
            arg.split()[1].replace("timestamptz", "timestamp with time zone")
            for arg in arguments.split(",")
        )
        names = [arg.split()[0] for arg in arguments.split(",")]
        row = functions.get((name, types))
        _require(row is not None)
        expected_tail = (
            definer,
            ["search_path=pg_catalog, pg_temp"],
            "plpgsql",
            True,
            returns,
            "v",
            "f",
            False,
            False,
            False,
            "u",
            True,
            True,
            0,
            names,
            None,
            None,
            True,
        )
        _require(tuple(row[3:]) == expected_tail)
        functions[(name, types)] = (
            *row[:2],
            _normalized_body(connection, body, domain, service, login),
            *row[3:],
        )
        grants = [r for r in result["function_grants"] if tuple(r[:2]) == (name, types)]
        expected_grants = [(name, types, "$owner", "EXECUTE", False)]
        if definer:
            expected_grants.append((name, types, service[login + "_role"], "EXECUTE", False))
        _require(grants == sorted(expected_grants))
    result["functions"] = sorted(functions.values())
    result["function_grants"] = sorted(
        (*row[:2], roles.get(row[2], row[2]), *row[3:]) for row in result["function_grants"]
    )
    result["schema_grants"] = sorted(
        (roles.get(row[0], row[0]), *row[1:]) for row in result["schema_grants"]
    )
    for table in result["tables"].values():
        table["grants"] = sorted((roles.get(row[0], row[0]), *row[1:]) for row in table["grants"])
        table["column_grants"] = sorted(
            (row[0], roles.get(row[1], row[1]), *row[2:]) for row in table["column_grants"]
        )
    if successor:
        for name in census.GRAPH_TABLES:
            policies = result["tables"]["aep." + name]["policies"]
            selected = [row for row in policies if row[0] == census.POLICY]
            _require(
                selected
                == [
                    (
                        census.POLICY,
                        "r",
                        True,
                        ["$owner"],
                        policy_definition(connection, domain, service),
                        None,
                    )
                ]
            )
            result["tables"]["aep." + name]["policies"] = [
                (*row[:4], "@authenticated-command-owner-project@", None)
                if row[0] == census.POLICY
                else row
                for row in policies
            ]
    return result


def fingerprint(value):
    return hashlib.sha256(canonical_json(value)).hexdigest()


def verify_case_terminal_census(connection, bindings, service, *, deployment_id, environment_id):
    value = observe_catalog(
        connection,
        bindings,
        service,
        deployment_id=deployment_id,
        environment_id=environment_id,
        successor=True,
    )
    _require(fingerprint(value) == SUCCESSOR_SHA256)


def verify_predecessor(connection, bindings, service, *, deployment_id, environment_id):
    value = observe_catalog(
        connection,
        bindings,
        service,
        deployment_id=deployment_id,
        environment_id=environment_id,
        successor=False,
    )
    _require(fingerprint(value) == PREDECESSOR_SHA256)


def declaration_statements(connection, domain, service):
    """Only the exact source delta; no ordinary registration or row mutation."""
    yield sql.SQL(
        "CREATE FUNCTION aep.assert_case_terminal_census({}) RETURNS void LANGUAGE plpgsql "
        "SECURITY INVOKER VOLATILE SET search_path=pg_catalog,pg_temp AS {}"
    ).format(sql.SQL(census.ARGUMENTS), sql.Literal(function_body(connection, domain, service)))
    yield sql.SQL("REVOKE ALL ON FUNCTION {} FROM PUBLIC").format(sql.SQL(census.SIGNATURE))
    for name in census.GRAPH_TABLES:
        yield sql.SQL(
            "CREATE POLICY {} ON aep.{} AS PERMISSIVE FOR SELECT TO {} USING ({})"
        ).format(
            sql.Identifier(census.POLICY),
            sql.Identifier(name),
            sql.Identifier(domain["owner_role"]),
            sql.SQL(policy_expression(connection, domain, service)),
        )
