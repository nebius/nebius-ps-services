"""Unexecuted DDL export checks; PostgreSQL behavior needs numbered native integration."""

import ast
from pathlib import Path

from psycopg import sql

from ai_support.deployment_control import worker_registration_schema as schema


def test_schema_preserves_shared_identity_and_exact_scoped_binding_foreign_keys():
    constraints = dict(schema.TABLE_CONSTRAINTS)
    assert constraints["case_worker_bindings_pkey"] == "PRIMARY KEY (registration_id)"
    assert (
        constraints["case_worker_binding_registration"]
        == "FOREIGN KEY (registration_id) REFERENCES aep.lifecycle_registrations(registration_id) DEFERRABLE INITIALLY DEFERRED"
    )
    assert (
        constraints["case_worker_binding_project"]
        == "FOREIGN KEY (tenant_id,application_project_id) REFERENCES aep.access_projects(tenant_id,application_project_id)"
    )
    assert schema.REGISTRY_ROLE_CONSTRAINT == (
        "lifecycle_registrations_service_role_check",
        "CHECK (service_role IN ('lifecycle-jobs','model-gateway','model-probe-relay','asa-case-worker'))",
    )
    assert schema.INDEXES == (("case_worker_bindings_pkey", ("registration_id",), True),)
    assert [name for name, _ in schema.TABLE_COLUMNS] == [
        "registration_id",
        "tenant_id",
        "application_project_id",
        "enrollment_record",
        "enrollment_bytes",
        "enrollment_sha256",
        "evidence_record",
        "evidence_bytes",
        "evidence_sha256",
    ]
    assert "certificate_sha256 text" not in schema.CREATE_TABLE


def test_canonical_custody_requires_bounded_original_bytes_and_nonnull_predicates():
    constraints = dict(schema.TABLE_CONSTRAINTS)
    byte_checks = constraints["case_worker_binding_bytes"]
    for clause in (
        "octet_length(enrollment_bytes) BETWEEN 1 AND 8192",
        "octet_length(evidence_bytes) BETWEEN 1 AND 32768",
        "enrollment_sha256=encode(sha256(enrollment_bytes),'hex')",
        "evidence_sha256=encode(sha256(evidence_bytes),'hex')",
        "convert_from(enrollment_bytes,'UTF8')::jsonb=enrollment_record",
        "convert_from(evidence_bytes,'UTF8')::jsonb=evidence_record",
    ):
        assert clause in byte_checks
    for name, definition in schema.TABLE_CONSTRAINTS:
        if definition.startswith("CHECK"):
            assert definition.endswith(" IS TRUE)"), name
    assert "?& ARRAY[" in constraints["case_worker_binding_evidence"]
    assert "'elapsed_seconds'" not in constraints["case_worker_binding_evidence"]


def test_both_deferred_sides_enforce_original_role_scope_pod_expiry_and_certificate():
    deferred = [text for text in schema.TRIGGERS if "CONSTRAINT TRIGGER" in text]
    assert len(deferred) == 2
    assert all("DEFERRABLE INITIALLY DEFERRED FOR EACH ROW" in text for text in deferred)
    assert any("ON aep.case_worker_bindings" in text for text in deferred)
    assert any("ON aep.lifecycle_registrations" in text for text in deferred)
    for field in (
        "deployment_id",
        "environment_id",
        "instance_id",
        "expires_at",
        "certificate_sha256",
    ):
        assert "registration." + field in schema.CONSISTENCY_BODY
    assert "ELSIF binding.registration_id IS NOT NULL" in schema.CONSISTENCY_BODY
    # Revocation preserves the original binding: no current-only revision-one predicate.
    assert "registration.revision=1" not in schema.CONSISTENCY_BODY
    assert "FOR KEY SHARE" in schema.CONSISTENCY_BODY


def test_immutable_bindings_and_narrow_nondefiner_privileges():
    assert any("BEFORE UPDATE OR DELETE" in text for text in schema.TRIGGERS)
    assert any("BEFORE TRUNCATE" in text for text in schema.TRIGGERS)
    assert "RAISE EXCEPTION" in schema.IMMUTABILITY_BODY
    assert all("SECURITY INVOKER SET search_path=pg_catalog" in text for text in schema.FUNCTIONS)
    assert (
        schema.RUNTIME_GRANT.format(sql.Identifier("checked_runtime")).as_string()
        == 'GRANT SELECT ON aep.case_worker_bindings TO "checked_runtime"'
    )
    assert len(schema.PUBLIC_REVOKES) == 3 and all(
        "FROM PUBLIC" in text for text in schema.PUBLIC_REVOKES
    )
    assert "ROW LEVEL SECURITY" not in schema.CREATE_TABLE


def test_export_module_has_no_runtime_executor_or_numbered_migration():
    tree = ast.parse(Path(schema.__file__).read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            assert node.func.attr not in {
                "execute",
                "executemany",
                "connect",
                "transaction",
                "commit",
                "rollback",
            }
    assert not any(name.startswith("migrate") for name in vars(schema))


def test_sql_retained_installer_namespaces_cannot_share_a_name_with_different_uids():
    # Export control only: the numbered native migration must exercise rejection.
    observation = "(evidence_record->'installer_observation')"
    association = (
        f"({observation}->'coordination_namespace'->>'name'<>"
        f"{observation}->'workload_namespace'->>'name' OR "
        f"{observation}->'coordination_namespace'->>'uid'="
        f"{observation}->'workload_namespace'->>'uid')"
    )
    assert association in dict(schema.TABLE_CONSTRAINTS)["case_worker_binding_evidence"]
