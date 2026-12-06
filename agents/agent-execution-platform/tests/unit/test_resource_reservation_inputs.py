"""Pure physical identity and canonical request checks; no admission proof."""

import pytest

from ai_support.resource_reservations.inputs import physical_pool_id


def test_physical_identity_has_no_deployment_policy_or_window_alias():
    first = physical_pool_id("node", "platform", "node-uid", "memory_bytes")
    assert first == physical_pool_id("node", "platform", "node-uid", "memory_bytes")
    assert len(first) == 64
    assert first != physical_pool_id("node", "platform", "other", "memory_bytes")


@pytest.mark.parametrize(
    ("kind", "resource"),
    [("node", "cost_microunits"), ("node", "persistent_bytes"), ("volume", "cpu_millicores")],
)
def test_unqualified_capacity_joins_are_rejected(kind, resource):
    with pytest.raises(ValueError):
        physical_pool_id(kind, "platform", "resource", resource)
