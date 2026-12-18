"""Closed synthetic reservation input for pure and PostgreSQL checks."""

from ai_support.resource_reservations.inputs import allocation_id, reservation_id


def request(capacity, operation="root", amount=60, *, parents=None, task="task-1"):
    binding = {
        "tenant_id": capacity["tenant"],
        "application_project_id": capacity["project"],
        "case_id": None,
        "generation": None,
        "task_id": task,
        "objective_revision": 1,
        "execution_epoch": 1,
        "recovery_generation": "recovery-1",
        "principal_id": "fixture-principal",
        "audience_id": "audience-1",
        "project_authorization_revision": 1,
        "run_id": "run-1",
    }
    return {
        "operation_id": operation,
        "reservations": [
            {
                "pool_id": pool,
                "record": {
                    "reservation_id": reservation_id(
                        pool, capacity["tenant"], capacity["project"], operation
                    ),
                    "run_id": "run-1",
                    "task_group_id": "group-1",
                    "parent_reservation_id": parents[pool]
                    if parents
                    else allocation_id(pool, capacity["tenant"], capacity["project"]),
                    "lease_epoch": 1,
                    "resource_class": resource,
                    "reserved": amount,
                    "consumed": 0,
                    "uncertain": 0,
                    "state": "reserved",
                    "binding": binding,
                    "resource_generation": 1,
                    "profile_id": "profile-1",
                    "policy_digest": "a" * 64,
                    "creation_intent_id": operation,
                    "runtime_binding_id": "runtime-1",
                    "release_reason": None,
                    "release_receipt_id": None,
                    "resource_scope": "node",
                    "scope_binding_id": "node-1",
                },
            }
            for pool, resource in capacity["pools"]
        ],
    }
