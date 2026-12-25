from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest
from grpc import StatusCode
from nebius.aio.service_error import RequestError
from nebius.api.nebius.vpc import v1 as vpc
from tests import observed

from nebius_vpngw.nebius.allocations import find_allocation, get_allocation, list_allocations
from nebius_vpngw.nebius.errors import NebiusIdentityError, NebiusReadUnavailable
from nebius_vpngw.nebius.pagination import NebiusPaginationError
from nebius_vpngw.nebius.policy import WORKSTATION_EXACT_READ, ReadPolicy
from nebius_vpngw.nebius.reads import metadata_text
from nebius_vpngw.nebius.security_groups import (
    get_security_group,
    get_security_rule,
    list_security_groups,
    list_security_groups_on,
    list_security_rules,
)


def resource(identifier, *, name="gateway", parent="project"):
    """A generated message carrying only the identity these reads verify."""
    return observed.allocation_message(id=identifier, name=name, parent_id=parent, family=None)


def test_allocation_name_is_exact_and_only_typed_not_found_means_absence():
    service = NS(get_by_name=Mock(return_value=resource("allocation")))
    result = find_allocation(
        service, project_id="project", name="gateway", policy=WORKSTATION_EXACT_READ
    )
    assert result.id == "allocation"
    request = service.get_by_name.call_args.args[0]
    assert isinstance(request, vpc.GetAllocationByNameRequest)
    assert (request.parent_id, request.name) == ("project", "gateway")

    service.get_by_name.return_value = resource("allocation", parent="other-project")
    with pytest.raises(NebiusIdentityError) as wrong_scope:
        find_allocation(service, project_id="project", name="gateway")
    assert wrong_scope.value.field == "parent"

    service.get_by_name.side_effect = RequestError(NS(code=StatusCode.NOT_FOUND))
    assert find_allocation(service, project_id="project", name="gateway") is None

    untyped_failure = RuntimeError("NOT_FOUND")
    service.get_by_name.side_effect = untyped_failure
    with pytest.raises(RuntimeError) as failed:
        find_allocation(
            service, project_id="project", name="gateway", policy=WORKSTATION_EXACT_READ
        )
    assert failed.value.__cause__ is untyped_failure


@pytest.mark.parametrize(
    ("read", "key", "request_type"),
    [
        (get_allocation, "allocation_id", vpc.GetAllocationRequest),
        (get_security_group, "group_id", vpc.GetSecurityGroupRequest),
        (get_security_rule, "rule_id", vpc.GetSecurityRuleRequest),
    ],
)
def test_exact_vpc_resource_reads_verify_the_id_and_preserve_raw_failure(read, key, request_type):
    service = NS(get=Mock(return_value=resource("foreign-id")))
    identity = {key: "requested-id"}
    with pytest.raises(NebiusIdentityError) as wrong_id:
        read(service, **identity)
    assert wrong_id.value.field == "id"
    request = service.get.call_args.args[0]
    assert isinstance(request, request_type)
    assert request.id == "requested-id"

    unavailable = RequestError(NS(code=StatusCode.PERMISSION_DENIED))
    service.get.side_effect = unavailable
    with pytest.raises(NebiusReadUnavailable) as denied:
        read(service, policy=WORKSTATION_EXACT_READ, **identity)
    assert denied.value.__cause__ is unavailable


@pytest.mark.parametrize(
    ("read", "method", "request_type", "scope", "page_size", "message"),
    [
        (
            list_allocations,
            "list",
            vpc.ListAllocationsRequest,
            {"project_id": "project", "context": "Test allocations"},
            1000,
            resource,
        ),
        (
            list_security_groups,
            "list",
            vpc.ListSecurityGroupsRequest,
            {"project_id": "project", "context": "Test security groups", "page_size": 500},
            500,
            lambda identifier: observed.security_group_message(id=identifier),
        ),
        (
            list_security_groups_on,
            "list_by_network",
            vpc.ListSecurityGroupsByNetworkRequest,
            {"network_id": "network"},
            100,
            lambda identifier: observed.security_group_message(id=identifier),
        ),
        (
            list_security_rules,
            "list",
            vpc.ListSecurityRulesRequest,
            {"group_id": "group", "context": "Test security rules", "page_size": 500},
            500,
            lambda identifier: observed.security_rule_message(id=identifier),
        ),
    ],
)
def test_operational_vpc_reads_use_fresh_options_on_every_page_and_fail_closed(
    read, method, request_type, scope, page_size, message
):
    unavailable = PermissionError("inventory unavailable")
    first = NS(items=[message("first")], next_page_token="next")
    second = NS(items=[message("second")], next_page_token="")
    request_list = Mock(side_effect=[NS(wait=lambda: first), NS(wait=lambda: second)])
    service = NS(**{method: request_list})
    options = Mock(side_effect=[{"timeout": 2}, {"timeout": 1}])
    policy = ReadPolicy(request_kwargs=options)

    assert [metadata_text(row, "id") for row in read(service, policy=policy, **scope)] == [
        "first",
        "second",
    ]
    requests = request_list.call_args_list
    assert all(isinstance(call.args[0], request_type) for call in requests)
    assert [call.args[0].page_token for call in requests] == ["", "next"]
    assert [call.args[0].page_size for call in requests] == [page_size, page_size]
    if "network_id" in scope:
        assert [call.args[0].network_id for call in requests] == ["network", "network"]
    else:
        parent = scope.get("project_id", scope.get("group_id"))
        assert [call.args[0].parent_id for call in requests] == [parent, parent]
    assert [call.kwargs for call in requests] == [{"timeout": 2}, {"timeout": 1}]

    options.side_effect = [{"timeout": 2}, {"timeout": 1}]
    request_list.side_effect = [first, NS(wait=Mock(side_effect=unavailable))]
    with pytest.raises(NebiusPaginationError) as failed:
        read(service, policy=policy, **scope)
    assert failed.value.__cause__ is unavailable
