"""Typed service groups: pagination, request routing and operation identity at the SDK edge."""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from google.protobuf.json_format import MessageToDict
from nebius.api.nebius.compute import v1 as compute
from nebius.api.nebius.vpc import v1 as vpc
from tests import observed
from tests.sdk_boundary import cloud_client

from nebius_vpngw.nebius.client import NebiusClientClosedError
from nebius_vpngw.nebius.identities import OperationIdentityError
from nebius_vpngw.nebius.mutations import MutationBindingError
from nebius_vpngw.nebius.operations import wait_bounded, wait_workstation
from nebius_vpngw.nebius.pagination import EvidencePage, NebiusPaginationError
from nebius_vpngw.nebius.policy import ReadPolicy
from nebius_vpngw.nebius.prepared import PreparedRequest
from nebius_vpngw.nebius.services import CloudServices


class _Instances:
    def __init__(self, pages: list[SimpleNamespace]) -> None:
        self.pages, self.tokens = list(pages), []

    def list(self, request, **_options):
        self.tokens.append(request.page_token)
        return self.pages.pop(0)


def _page(*names: str, token: str = "") -> SimpleNamespace:
    items = [observed.instance_message(id=name, parent_id="p", name=name) for name in names]
    return SimpleNamespace(items=items, next_page_token=token)


def test_operational_lists_consume_every_page(monkeypatch):
    endpoint = _Instances([_page("a", token="t1"), _page("b", token="t2"), _page("c")])
    monkeypatch.setattr(compute, "InstanceServiceClient", lambda sdk: endpoint)
    result = cloud_client().compute.list_instances(project_id="p", page_size=2)
    assert [item.id for item in result] == ["a", "b", "c"]
    assert endpoint.tokens == ["", "t1", "t2"]


def test_operational_list_fails_closed_on_a_repeated_continuation(monkeypatch):
    endpoint = _Instances([_page("a", token="same"), _page("b", token="same")])
    monkeypatch.setattr(compute, "InstanceServiceClient", lambda sdk: endpoint)
    with pytest.raises(NebiusPaginationError):
        cloud_client().compute.list_instances(project_id="p", page_size=2)


@pytest.mark.parametrize(("token", "truncated"), [("more", True), ("", False)])
def test_evidence_page_keeps_one_page_and_its_continuation(token, truncated):
    from nebius.api.nebius.vpc.v1 import ListRoutesResponse, Route

    response = ListRoutesResponse(items=[Route()], next_page_token=token)
    page = EvidencePage.of(response)
    assert json.loads(page.document) == MessageToDict(
        response.__pb2_message__, preserving_proto_field_name=True
    )
    assert page.next_page_token == token
    assert page.truncated is truncated


@pytest.mark.parametrize("token", [None, 7, b"x"])
def test_evidence_page_rejects_an_invalid_continuation_marker(token):
    with pytest.raises(NebiusPaginationError, match="continuation is invalid"):
        EvidencePage.of(SimpleNamespace(next_page_token=token))


def test_route_evidence_page_reads_exactly_one_page(monkeypatch):
    calls = []

    def route_list(request, **_options):
        calls.append(request.page_token)
        return vpc.ListRoutesResponse(items=[], next_page_token="more")

    monkeypatch.setattr(vpc, "RouteServiceClient", lambda sdk: SimpleNamespace(list=route_list))
    page = cloud_client().vpc.route_evidence_page(route_table_id="table-1", policy=ReadPolicy())
    assert calls == [""]
    assert page.truncated


def test_submit_rejects_a_request_without_a_registered_service():
    services = cloud_client()
    for unprepared in (SimpleNamespace(), compute.StopInstanceRequest(id="vm-1")):
        with pytest.raises(TypeError, match="adapter-prepared request"):
            services.operations.submit(unprepared)  # type: ignore[arg-type]
    with pytest.raises(MutationBindingError, match="No registered mutation"):
        PreparedRequest(SimpleNamespace())
    with pytest.raises(MutationBindingError):
        services.operations.ref("NoSuchRequest", "operation-1")


def test_submit_sends_the_request_on_its_own_service_with_the_idempotency_key(monkeypatch):
    sent = []
    accepted = SimpleNamespace(
        id="operation-1", resource_id="vm-1", done=lambda: True, successful=lambda: True
    )
    service = Mock()
    service.stop.side_effect = lambda request, **options: (
        sent.append((request.id, options)) or (SimpleNamespace(wait=lambda: accepted))
    )
    monkeypatch.setattr(compute, "InstanceServiceClient", lambda sdk: service)
    request = PreparedRequest(compute.StopInstanceRequest(id="vm-1"))
    result = cloud_client().operations.submit(request, idempotency_key="key-1")
    assert result.id == "operation-1"
    assert sent[0][0] == "vm-1"
    assert ("x-idempotency-key", "key-1") in sent[0][1]["metadata"]


@pytest.mark.parametrize("returned", ["foreign-operation", None])
def test_reopened_operation_must_carry_the_requested_identity(monkeypatch, returned):
    service = Mock()
    service.operation_service.return_value.get.return_value = SimpleNamespace(
        wait=lambda: SimpleNamespace(id=returned)
    )
    monkeypatch.setattr(compute, "InstanceServiceClient", lambda sdk: service)
    reference = cloud_client().operations.ref("StopInstanceRequest", "operation-1")
    with pytest.raises((OperationIdentityError, ValueError)):
        reference.poll_once(ReadPolicy())


def test_services_share_one_transport_until_owner_closes(monkeypatch):
    sdk, seen = Mock(), []
    endpoint = _Instances([_page("a")])
    monkeypatch.setattr(
        compute, "InstanceServiceClient", lambda handle: seen.append(handle) or endpoint
    )
    with cloud_client(sdk) as client:
        services: CloudServices = client
        services.compute.list_instances(project_id="p", page_size=1)
        sdk.sync_close.assert_not_called()
    assert seen == [sdk]
    sdk.sync_close.assert_called_once_with()


def test_retained_services_and_operations_refuse_dispatch_after_close(monkeypatch):
    service = Mock()
    endpoint = service.operation_service.return_value
    operation = Mock(id="operation-1")
    service.stop.return_value.wait.return_value = operation
    endpoint.get.return_value.wait.return_value = operation
    monkeypatch.setattr(compute, "InstanceServiceClient", lambda sdk: service)
    request = PreparedRequest(compute.StopInstanceRequest(id="vm-1"))
    with cloud_client() as client:
        vpc, iam, operations = client.vpc, client.iam, client.operations
        accepted = operations.submit(request)
        reference = operations.ref("StopInstanceRequest", accepted.id)
        polled = reference.poll_once(ReadPolicy())
        inventory = operations.for_resource("StopInstanceRequest")

    for call in (
        lambda: client.operations,
        lambda: client.iam,
        lambda: iam.find_group("p", "group"),
        vpc.has_allocation_service,
        lambda: operations.submit(request),
        lambda: operations.ref("StopInstanceRequest", accepted.id),
        lambda: operations.for_resource("StopInstanceRequest"),
        lambda: reference.poll_once(ReadPolicy()),
        lambda: inventory.poll(accepted.id, ReadPolicy(), resource_id="vm-1"),
        lambda: inventory.list_for_resource("vm-1", page_size=1, context="VM", request_kwargs=dict),
        lambda: wait_bounded(accepted),
        lambda: wait_workstation(polled),
    ):
        with pytest.raises(NebiusClientClosedError):
            call()
    service.stop.assert_called_once()
    endpoint.get.assert_called_once()
    endpoint.list.assert_not_called()
    operation.sync_wait.assert_not_called()
