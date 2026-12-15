"""Actual M71 rows and bounded joins, with explicit pre-M67 synthetic setup.

Scoped runtime reads prove data correspondence only. Genuine migration-owner
admission is deliberately refused: immutable model revisions lack its SELECT
policy. No GUC supplies original custody, no source31 is added, and no API or
enrollment is fabricated. The catalog and all production SQL guards are real.
"""

import hashlib
import json
import os
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from psycopg import Error
from tests.fixtures import installation_schema_m71 as installation_schema
from tests.fixtures.configuration_accounting import _insert
from tests.fixtures.current_source_registration import projection
from tests.integration.backend.test_domain_enrollment_forward import OwnedDatabase
from tests.integration.backend.test_resource_control_migration import historical_m69
from tests.unit.test_model_draft_source import material

from ai_support.contracts import canonical_json
from ai_support.deployment_control import model_draft_originals as originals
from ai_support.domain_budgets.enrollment_records import EnrollmentError, digest, encode

pytestmark = pytest.mark.local_network


def seed(connection):
    """Declared inert rows precede source guards, through the real schema owner."""
    connection.execute("SET CONSTRAINTS ALL DEFERRED")
    connection.execute(
        "SELECT set_config('aep.tenant_id','tenant',true),set_config('aep.project_id','project',true)"
    )
    _insert(
        connection,
        "tenants",
        dict(tenant_id="tenant", slug="tenant", display_name="Fixture", authorization_revision=1),
    )
    _insert(
        connection,
        "access_projects",
        dict(
            tenant_id="tenant",
            application_project_id="project",
            record=dict(authorization_revision=1, status="provisioning"),
        ),
    )
    _insert(
        connection,
        "identity_providers",
        dict(
            tenant_id="tenant",
            identity_provider_id="provider",
            state="active",
            revision=1,
            connection=dict(
                tenant_id="tenant",
                identity_provider_id="provider",
                revision=1,
                issuer="https://issuer.example.invalid",
            ),
            profile={},
            credential_location=None,
        ),
    )
    _insert(
        connection,
        "principals",
        dict(
            tenant_id="tenant",
            principal_id="principal",
            identity_provider_id="provider",
            issuer="https://issuer.example.invalid",
            subject="fixture",
            email="fixture@example.invalid",
            display_name="Fixture",
            access_state="active",
            authorization_revision=1,
        ),
    )
    _insert(
        connection,
        "model_connection_revisions",
        dict(
            tenant_id="tenant",
            application_project_id="project",
            connection_id="connection",
            revision=1,
            settings={},
            candidate_digest="a" * 64,
            credential_connection_id="fixture-custody",
        ),
    )
    for action in ("create", "revise"):
        ident, row, predecessor, receipt = material(action, action)
        if predecessor:
            _insert(connection, "project_model_revisions", predecessor)
        _insert(connection, "project_model_revisions", row)
        _insert(
            connection,
            "project_model_configurations",
            dict(
                tenant_id="tenant",
                application_project_id="project",
                configuration_id=action,
                environment_id="environment",
                revision=row["revision"],
                state="draft",
                blocking_codes=["configuration_not_checked"],
                page_key=hashlib.sha256(action.encode()).digest(),
            ),
        )
        _insert(
            connection,
            "idempotency_requests",
            dict(
                **ident["idempotency_scope"],
                request_digest=receipt[0],
                status=receipt[1],
                response=receipt[2],
                location=receipt[3],
                expires_at=datetime.now(UTC) + timedelta(hours=24),
            ),
        )
    connection.execute(
        "SELECT set_config('aep.tenant_id','',true),set_config('aep.project_id','',true)"
    )
    connection.execute("SET CONSTRAINTS ALL IMMEDIATE")


@pytest.fixture(scope="module")
def database():
    selected = projection()
    original = installation_schema.migrate_application

    def setup(connection, ledger, binding):
        historical_m69(connection, ledger, binding, maximum=66)
        seed(connection)
        try:
            original(connection, ledger, binding)
        except ValueError:
            # Diagnostic observation only; preserve the original refusal and
            # never substitute observed metadata for the fixed expected catalog.
            from ai_support.db.current_source_registration_schema import _catalog

            path = os.environ.get("AEP_SERVICE_STORAGE_EVIDENCE")
            if path:
                Path(path).with_suffix(".refused-catalog.json").write_bytes(
                    canonical_json(_catalog(connection, binding))
                )
            raise

    with OwnedDatabase(migrate_schemas=False) as database:
        with (
            patch.object(installation_schema, "migrate_application", setup),
            database.connect() as connection,
        ):
            installation_schema.lock_schema(connection)
            installation_schema.create_schema(
                connection, database.bindings["application"], selected
            )
            installation_schema.verify_schema(
                connection, database.bindings["application"], selected
            )
        yield database, selected


def scoped_runtime(database, project="project"):
    connection = database.connect(runtime=True)
    connection.execute(
        "SELECT set_config('aep.tenant_id','tenant',true),set_config('aep.project_id',%s,true)",
        (project,),
    )
    return connection


@pytest.mark.parametrize("action", ("create", "revise"))
def test_exact_runtime_scoped_original_data_and_repeated_read_have_no_effect(database, action):
    actual, _ = database
    ident, _, _, receipt = material(action, action)
    before = actual.observe("SELECT count(*) FROM aep.domain_enrollment_tail")
    with scoped_runtime(actual) as connection:
        assert originals._read_originals(connection, ident) == receipt[2]
        assert originals._read_originals(connection, ident) == receipt[2]
    assert actual.observe("SELECT count(*) FROM aep.domain_enrollment_tail") == before == [(0,)]


@pytest.mark.parametrize(
    "fault",
    (
        "foreign-project",
        "orphan-receipt",
        "revision-digest",
        "predecessor-digest",
        "request-digest",
        "missing-revision",
    ),
)
def test_original_row_join_refuses_incomplete_or_foreign_correspondence(database, fault):
    actual, _ = database
    ident, *_ = material("revise", "revise")
    if fault == "orphan-receipt":
        ident["idempotency_scope"]["retry_key"] = "other_retry_key_123"
        ident["idempotency_scope_sha256"] = digest(encode(ident["idempotency_scope"]))
        ident["operation_id"] = "model-draft:" + ident["idempotency_scope_sha256"]
    elif fault == "revision-digest":
        ident["revision_sha256"] = "0" * 64
    elif fault == "predecessor-digest":
        ident["predecessor_sha256"] = "0" * 64
    elif fault == "request-digest":
        ident["request_sha256"] = "0" * 64
    elif fault == "missing-revision":
        ident["configuration_revision"], ident["expected_revision"] = 3, 2
    with (
        scoped_runtime(
            actual, "foreign" if fault == "foreign-project" else "project"
        ) as connection,
        pytest.raises(EnrollmentError),
    ):
        originals._read_originals(connection, ident)


def test_current_original_role_has_no_immutable_revision_visibility(database):
    actual, selected = database
    with actual.connect() as connection:
        installation_schema.verify_schema(connection, actual.bindings["application"], selected)
        roles = connection.execute(
            "SELECT session_user,current_user,current_setting('aep.tenant_id',true),current_setting('aep.project_id',true)"
        ).fetchone()
        assert roles[:2] == (
            actual.bindings["application"]["migration_role"],
            actual.bindings["application"]["owner_role"],
        )
        assert roles[2] in (None, "") and roles[3] in (None, "")
        assert connection.execute(
            "SELECT count(*) FROM aep.project_model_revisions"
        ).fetchone() == (0,)
        assert actual.observe("SELECT count(*) FROM aep.project_model_revisions") == [(3,)]
        policies = connection.execute(
            "SELECT polname,polcmd,polroles,pg_get_expr(polqual,polrelid,false),pg_get_expr(polwithcheck,polrelid,false) FROM pg_policy WHERE polrelid='aep.project_model_revisions'::regclass ORDER BY polname"
        ).fetchall()
        assert len(policies) == 1 and policies[0][:3] == ("scoped", "*", [0])
        with pytest.raises(EnrollmentError, match="model_draft_originals"):
            originals._read_originals(connection, material("create", "create")[0])
        path = os.environ.get("AEP_SERVICE_STORAGE_EVIDENCE")
        if path:
            Path(path).with_suffix(".model-policy.json").write_text(
                json.dumps(
                    dict(
                        classification="current_original_visibility_gap",
                        roles=roles,
                        policies=policies,
                        actual_revision_rows=3,
                        visible_original_rows=0,
                        fixed_census_unchanged=True,
                        genuine_positive_qualified=False,
                    ),
                    sort_keys=True,
                    indent=2,
                )
                + "\n"
            )


def test_current_runtime_cannot_write_receipt_without_original_enrollment(database):
    actual, _ = database
    ident, _, _, receipt = material("create", "create")
    before = actual.observe("SELECT count(*) FROM aep.idempotency_requests")
    with scoped_runtime(actual) as connection:
        record = deepcopy(ident["idempotency_scope"])
        record["retry_key"] = "another_retry_key_123"
        with pytest.raises(Error, match="domain_enrollment_guard_missing"):
            _insert(
                connection,
                "idempotency_requests",
                dict(
                    **record,
                    request_digest=receipt[0],
                    status=200,
                    response=receipt[2],
                    location=receipt[3],
                    expires_at=datetime.now(UTC) + timedelta(hours=24),
                ),
            )
    assert actual.observe("SELECT count(*) FROM aep.idempotency_requests") == before
