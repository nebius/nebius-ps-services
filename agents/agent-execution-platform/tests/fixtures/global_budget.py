"""Explicit synthetic private ceiling content; never a current allocation."""

from tests.unit.test_foundation_contract import DIMENSIONS


def global_budget_policy(tenant):
    return {
        "authority_id": "fixture-global-authority",
        "deployment_id": tenant["deployment_id"],
        "window_id": tenant["window_id"],
        "revision": 1,
        "global_limits": dict.fromkeys(DIMENSIONS, 1000),
    }
