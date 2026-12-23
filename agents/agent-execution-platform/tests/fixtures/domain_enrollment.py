"""Explicit synthetic enrollment data, never original custody or current authority."""

from ai_support.contracts import canonical_json
from ai_support.deployment_control.domain_enrollment_authority import EnrollmentAuthorityRecord
from ai_support.domain_budgets.enrollment_records import EnrollmentCommand


def authority(domain="application_db"):
    return EnrollmentAuthorityRecord(
        canonical_json(
            {
                "format": "aep.installation-domain-enrollment-authority.v1",
                "purpose": "configuration-verification-allocation-v1",
                "domain": domain,
                "enrollment_id": "synthetic-enrollment",
                "authority_id": "synthetic-authority",
                "identity": {
                    "deployment_id": "deployment",
                    "environment_id": "environment",
                    "recovery_generation": "recovery",
                },
                "installation_operation_id": "00000000-0000-0000-0000-000000000001",
                "original_authority_sha256": "a" * 64,
                "database_origin_sha256": "b" * 64,
                "schema_origin_sha256": "c" * 64,
                "journal_pin_sha256": "d" * 64,
                "binding_sha256": "e" * 64,
                "global_policy_sha256": "f" * 64,
                "window_id": "window",
                "window_start": "2026-01-01T00:00:00.000000Z",
                "window_end": "2027-01-01T00:00:00.000000Z",
            }
        )
    )


def command(purpose, action="enroll", **changes):
    return EnrollmentCommand(
        canonical_json(
            {
                "schema_version": 1,
                "action": action,
                "operation_id": action + "-operation",
                "enrollment_id": purpose.record["enrollment_id"],
                "expected_revision": 0 if action == "enroll" else 1,
                "expected_fence": 0 if action == "enroll" else 1,
                "authority_sha256": purpose.digest,
                **changes,
            }
        )
    )


def synthetic_transition(connection, purpose, request, *, initial_capacity=None):
    """Declared SQL-mechanics fixture; supplied costs are not authentic inventory."""
    from ai_support.deployment_control.registry import _bounds
    from ai_support.domain_budgets.enrollment import _persist, _read
    from ai_support.domain_budgets.enrollment_guard import _enter
    from ai_support.domain_budgets.enrollment_records import Capacity
    from ai_support.domain_budgets.enrollment_transitions import plan_transition

    _bounds(connection)
    _enter(connection, purpose.record["domain"], purpose.record["identity"])
    head, history, stored = _read(connection)
    plan = plan_transition(
        authority=purpose,
        command=request,
        capacity=stored if stored is not None else (initial_capacity or Capacity(0, 0)),
        inventory_sha256="a" * 64 if head is None else None,
        head=head,
        history=history,
    )
    _persist(connection, plan)
    return plan
