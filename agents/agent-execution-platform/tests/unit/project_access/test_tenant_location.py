"""Exact URL identity at the tenant response-header boundary; no DB authority."""

import pytest

from ai_support.access.tenant import TenantAccess


@pytest.mark.parametrize(
    "tenant,group,expected",
    [
        ("tenant-a", "group_b.~", "/v1/tenants/tenant-a/access/groups/group_b.~"),
        (
            "租户!'()*",
            "g?#%/ ",
            "/v1/tenants/%E7%A7%9F%E6%88%B7%21%27%28%29%2A/access/groups/g%3F%23%25%2F%20",
        ),
        ("a%20b", "group", "/v1/tenants/a%2520b/access/groups/group"),
    ],
)
def test_tenant_location_encodes_each_opaque_component(tenant, group, expected):
    access = TenantAccess(None, None, {"tenant_id": tenant})
    assert access.location(group) == expected
