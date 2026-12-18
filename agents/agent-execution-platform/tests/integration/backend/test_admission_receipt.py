"""Current receipt refusals roll back all project effects. No enrollment fixture."""

import uuid

import pytest
from tests.fixtures.grant_predecessor import advance_to_current
from tests.integration.backend.test_credential_connections import ObservedProtocol
from tests.integration.backend.test_resource_control_migration import original_database
from tests.integration.test_foundation_oracle import (
    authenticate,
    create_project,
    mutation_snapshot,
    source_validate,
)
from tests.integration.test_foundation_oracle import database as database
from tests.integration.test_foundation_oracle import protocol as protocol

pytestmark = pytest.mark.local_network


def project_effects(trial):
    observe = trial.database.observe
    return {
        **mutation_snapshot(trial),
        "revision": observe(
            "SELECT authorization_revision FROM aep.tenants WHERE tenant_id=%s", (trial.tenant,)
        ),
        **{
            name: observe(f"SELECT count(*) FROM aep.{name} WHERE tenant_id=%s", (trial.tenant,))
            for name in (
                "access_membership_revisions",
                "access_audit",
                "access_denials",
                "access_outbox",
            )
        },
    }


def check_refusal(trial, session):
    assert trial.database.observe("SELECT count(*) FROM aep.domain_enrollment_head") == [(0,)]
    before = project_effects(trial)
    key = uuid.uuid4().hex
    for _ in range(2):
        response = trial.client.post(
            f"/v1/tenants/{trial.tenant}/projects",
            json={"display_name": "Cannot persist receipt"},
            headers=trial.headers(session, key),
        )
        assert project_effects(trial) == before
        assert response.status_code == 503
        assert response.headers["content-type"] == "application/problem+json"
        assert response.headers["cache-control"] == "no-store"
        assert {"location", "idempotency-key-expires-at"}.isdisjoint(response.headers)
        problem = response.json()
        source_validate("Error", problem)
        assert set(problem) == {"status", "type", "code", "title", "correlation_id"}
        assert problem["status"] == 503 and problem["code"] == "dependency_unavailable"
        assert problem["type"] == "urn:agent-execution-platform:problem:dependency_unavailable"
        assert problem["title"] == "Dependency unavailable"


def test_unenrolled_receipt_store_refuses_without_partial_project(protocol):
    check_refusal(protocol, authenticate(protocol))


def test_retained_receipt_replays_across_upgrade_while_new_writes_fail():
    historical = original_database(maximum=66)
    try:
        with ObservedProtocol(historical) as trial:
            session = authenticate(trial)
            key = uuid.uuid4().hex
            original, receipt = create_project(trial, session, key=key)
            before = project_effects(trial)
            advance_to_current(historical, 66)
            check_refusal(trial, session)
            replay, recovered = create_project(trial, session, key=key)
            assert recovered == receipt
            assert replay.headers["location"] == original.headers["location"]
            assert (
                replay.headers["idempotency-key-expires-at"]
                == original.headers["idempotency-key-expires-at"]
            )
            assert project_effects(trial) == before
    finally:
        historical.close()
