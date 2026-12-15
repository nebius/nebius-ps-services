"""Current PostgreSQL prerequisite and refusal evidence, not genuine admission.

The publication constraint component is deliberately unregistered. Tests retain
the exact ordinary M71 catalog and exercise original/runtime refusal without
fixture DDL, fabricated enrollment, synthetic issuer or catalog substitutions.
Positive atomic admission needs the separately selected catalog registration
and genuine Human/original qualification; this packet cannot confer either.
"""

import psycopg
import pytest
from tests.integration.backend.test_domain_enrollment_forward import OwnedDatabase

from ai_support.db.installation_schema import verify_application_catalog
from ai_support.db.workspace_archive_registration_schema import verify_predecessor_catalog
from ai_support.deployment_control.publication_profile_migration import PREDECESSOR

pytestmark = pytest.mark.local_network


@pytest.fixture(scope="module")
def database():
    with OwnedDatabase() as resource:
        yield resource


def snapshot(database):
    return database.observe(
        "SELECT (SELECT count(*) FROM aep.project_model_operations),"
        "(SELECT count(*) FROM aep.idempotency_requests),"
        "(SELECT count(*) FROM aep.configuration_verification_plans),"
        "(SELECT count(*) FROM aep.domain_enrollment_tail),"
        "(SELECT count(*) FROM aep.domain_enrollment_head),"
        "(SELECT max(version) FROM aep.application_migrations)"
    )


def test_current_m71_activation_constraint_is_an_explicit_unregistered_prerequisite(database):
    before = snapshot(database)
    with database.connect() as connection:
        connection.execute("SET LOCAL search_path=pg_catalog")
        # The ordinary dispatcher stops at M71. The installed verifier requires
        # the separate M72 ledger and cannot qualify this fixture.
        binding = database.bindings["application"]
        verify_predecessor_catalog(connection, binding)
        with pytest.raises(ValueError, match="^workspace_archive_registration$"):
            verify_application_catalog(connection, binding)
        row = connection.execute(
            "SELECT pg_get_constraintdef(oid,true) FROM pg_constraint "
            "WHERE conrelid='aep.project_model_operations'::regclass "
            "AND conname='project_model_operations_kind_check'"
        ).fetchone()
        assert row == (PREDECESSOR,)
        assert "activate" not in row[0]
    assert before == snapshot(database)
    assert before[0][-2:] == (0, 71)


@pytest.mark.parametrize("runtime", (False, True))
def test_unenrolled_original_and_runtime_cannot_write_even_an_empty_activate_source(
    database, runtime
):
    before = snapshot(database)
    assert before[0][-2:] == (0, 71)
    refusal = psycopg.errors.InsufficientPrivilege if runtime else psycopg.errors.NoDataFound
    for table in (
        "project_model_operations",
        "idempotency_requests",
        "configuration_verification_plans",
    ):
        with (
            database.connect(runtime=runtime) as connection,
            pytest.raises(refusal),
            connection.transaction(),
        ):
            # Empty-row SQL still reaches the actual statement guard. It
            # cannot stand in for original-owned source participation.
            connection.execute(f"INSERT INTO aep.{table} SELECT * FROM aep.{table} WHERE false")
    assert snapshot(database) == before
