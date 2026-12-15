"""Historical SQL mechanics on M66 plus explicitly declared future visibility.

No original signing, ordinary forward registration, current rights, enrollment
or C10 writer is qualified. Fixtures finish before each observed reader trial.
"""

import uuid

import pytest
from tests.fixtures.configuration_accounting import evidence_row, history, seed
from tests.integration.backend.test_configuration_accounting import database as database
from tests.integration.backend.test_configuration_accounting import migration, observed, snapshot

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import configuration_accounting as product
from ai_support.deployment_control.configuration_inputs import digest

pytestmark = pytest.mark.local_network


@pytest.mark.parametrize(
    "fault",
    [
        "plan-import",
        "plan-generation",
        "context-pin",
        "operation-principal",
        "operation-environment",
        "operation-context",
        "plan-record",
        "template",
        "missing-plan",
        "missing-operation",
    ],
)
def test_fixed_join_refuses_stored_tampered_or_missing_original(database, fault):
    deployment = "provenance-" + uuid.uuid4().hex
    rows = history(deployment=deployment)
    row = rows[0]
    if fault == "plan-import":
        row["plan_import_sha256"] = "f" * 64
    elif fault == "plan-generation":
        row["plan_generation"] = 2
    elif fault == "context-pin":
        row["context_sha256"] = "f" * 64
    elif fault == "operation-principal":
        value = strict_json(row["operation_context"])
        value["authority"]["principal_id"] = "foreign"
        row["operation_context"] = canonical_json(value)
        row["context_sha256"] = digest(row["operation_context"])
    elif fault == "operation-environment":
        row["operation_environment_id"] = "foreign"
    elif fault == "operation-context":
        value = strict_json(row["operation_context"])
        value["project_revision"]["settings"]["max_output_tokens"] += 1
        row["operation_context"] = canonical_json(value)
        row["context_sha256"] = digest(row["operation_context"])
    elif fault == "plan-record":
        value = strict_json(row["plan_record"])
        value["budget"]["max_tokens"] += 1
        row["plan_record"] = canonical_json(value)
        row["plan_sha256"] = digest(row["plan_record"])
    elif fault == "template":
        value = strict_json(row["template"])
        value["max_tokens"] += 1
        row["template"] = canonical_json(value)
        row["template_sha256"] = digest(row["template"])
    else:
        row["_omit_" + fault.removeprefix("missing-")] = True
    with migration(database) as connection:
        if fault == "plan-generation":
            # An additional import satisfies only the deliberate wrong-plan FK fixture.
            row["_plan_generation_fixture"] = True
        seed(connection, rows, deployment=deployment)
    with migration(database) as connection:
        before = snapshot(connection, deployment)
        with pytest.raises(ValueError):
            product._capture(connection, deployment, lambda: None)
        assert snapshot(connection, deployment) == before
        assert connection.execute("SELECT count(*) FROM pg_cursors").fetchone() == (0,)


@pytest.mark.parametrize("fault", ["absent", "predicate", "force-rls"])
def test_scoped_or_broadened_policy_is_not_original_owner_visibility(database, fault):
    deployment = "visibility-" + uuid.uuid4().hex
    with migration(database) as connection:
        seed(connection, history(deployment=deployment), deployment=deployment)
    with migration(database) as connection:
        # Rollback restores only this explicitly installed fixture policy.
        try:
            with connection.transaction():
                if fault == "absent":
                    connection.execute(
                        "DROP POLICY c10_accounting_original ON aep.project_model_operations"
                    )
                elif fault == "predicate":
                    connection.execute(
                        "ALTER POLICY c10_accounting_original ON aep.project_model_operations USING (true)"
                    )
                else:
                    connection.execute(
                        "ALTER TABLE aep.project_model_operations NO FORCE ROW LEVEL SECURITY"
                    )
                with pytest.raises(ValueError, match="visibility_unavailable"):
                    product._capture(connection, deployment, lambda: None)
                raise RuntimeError("rollback declared fixture alteration")
        except RuntimeError as error:
            assert str(error) == "rollback declared fixture alteration"
        assert product._capture(connection, deployment, lambda: None).record["ledgers"]


def test_new_operation_bytes_are_rejected_before_transport(database):
    deployment = "bounds-" + uuid.uuid4().hex
    rows = history(deployment=deployment)
    value = strict_json(rows[0]["operation_record"])
    value["blocking_codes"] = ["x" * (256 * 1024)]
    rows[0]["operation_record"] = canonical_json(value)
    with migration(database) as connection:
        seed(connection, rows, deployment=deployment)
    events = []
    with migration(database) as connection:
        observed(connection, events)
        with pytest.raises(ValueError):
            product._capture(connection, deployment, lambda: None)
    assert events == [{"rows": 1, "bounded": False, "payload_absent": True}]


def test_original_visibility_does_not_grant_runtime_history(database):
    import psycopg

    deployment = "runtime-" + uuid.uuid4().hex
    rows = history(deployment=deployment)
    with migration(database) as connection:
        seed(connection, rows, deployment=deployment)
    with psycopg.connect(database.runtime_urls["application_db"]) as connection:
        assert connection.execute(
            "SELECT count(*) FROM aep.project_model_operations"
        ).fetchone() == (0,)
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            product._capture(connection, deployment, lambda: None)


def test_retained_history_after_expiry_is_observational_and_charged(database):
    deployment = "expired-" + uuid.uuid4().hex
    rows = history(("completed",), deployment=deployment, revoked=True)
    value = strict_json(rows[0]["operation_record"])
    value.update(state="failed", blocking_codes=["historical_failure"])
    rows[0].update(operation_record=canonical_json(value), operation_state="failed")
    with migration(database) as connection:
        seed(connection, rows, deployment=deployment)
    with migration(database) as connection:
        before = snapshot(connection, deployment)
        result = product._capture(connection, deployment, lambda: None)
        assert snapshot(connection, deployment) == before
    assert result.record["ledgers"][0]["charged_maxima"]["tokens"] == 10
    assert result.qualified_for_runtime is False


def test_actual_optional_m31_row_is_joined_without_inventing_one_for_inline_history(database):
    deployment = "m31-" + uuid.uuid4().hex
    rows = [evidence_row(history(deployment=deployment)[0])]
    with migration(database) as connection:
        seed(connection, rows, deployment=deployment)
    with migration(database) as connection:
        before = snapshot(connection, deployment)
        result, additional = product._capture_details(connection, deployment, lambda: None)
        assert result.record["ledgers"] and len(additional) == 2
        assert snapshot(connection, deployment) == before


def test_inventory_asserts_both_extra_source_locks_without_acquiring_them(database):
    from ai_support.deployment_control.configuration_accounting_provenance import (
        _assert_inventory_locks,
    )

    with migration(database) as connection:
        with pytest.raises(ValueError, match="source_locks_unavailable"):
            _assert_inventory_locks(connection)
        connection.execute("LOCK TABLE aep.project_model_operations IN SHARE MODE")
        with pytest.raises(ValueError, match="source_locks_unavailable"):
            _assert_inventory_locks(connection)
        connection.execute("LOCK TABLE aep.configuration_evidence IN SHARE MODE")
        _assert_inventory_locks(connection)


def test_retained_send_timestamp_uses_bounded_utc_source_bytes(database):
    deployment = "send-time-" + uuid.uuid4().hex
    rows = history(("claimed",), deployment=deployment)
    record = strict_json(rows[0]["operation_record"])
    record["state"] = "running"
    rows[0].update(
        operation_record=canonical_json(record),
        operation_state="running",
        operation_send_claimed_at="2026-12-04T00:00:01.000000Z",
    )
    with migration(database) as connection:
        seed(connection, rows, deployment=deployment)
    with migration(database) as connection:
        result, additional = product._capture_details(connection, deployment, lambda: None)
        assert result.record["ledgers"][0]["grants"][0]["state"] == "claimed"
        assert len(additional) == 1


@pytest.mark.parametrize("field", ["verification_id", "reservation_id"])
def test_database_duplicate_grant_or_reservation_is_rejected(database, field):
    from psycopg.errors import UniqueViolation

    deployment = "duplicate-" + uuid.uuid4().hex
    rows = history(("issued", "issued"), deployment=deployment)
    rows[1][field] = rows[0][field]
    with pytest.raises(UniqueViolation), migration(database) as connection:
        seed(connection, rows, deployment=deployment)
