"""Typed service groups: pagination, request routing and operation identity at the SDK edge."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from nebius.api.nebius.compute import v1 as compute
from nebius.api.nebius.vpc import v1 as vpc

from nebius_vpngw.nebius.identities import OperationIdentityError
from nebius_vpngw.nebius.mutations import MutationBindingError
from nebius_vpngw.nebius.pagination import EvidencePage, NebiusPaginationError
from nebius_vpngw.nebius.policy import ReadPolicy
from nebius_vpngw.nebius.services import CloudServices


class _Instances:
    def __init__(self, pages: list[SimpleNamespace]) -> None:
        self.pages, self.tokens = list(pages), []

    def list(self, request, **_options):
        self.tokens.append(request.page_token)
        return self.pages.pop(0)


def _page(*names: str, token: str = "") -> SimpleNamespace:
    items = [SimpleNamespace(metadata=SimpleNamespace(id=name, name=name)) for name in names]
    return SimpleNamespace(items=items, next_page_token=token)


def test_operational_lists_consume_every_page(monkeypatch):
    endpoint = _Instances([_page("a", token="t1"), _page("b", token="t2"), _page("c")])
    monkeypatch.setattr(compute, "InstanceServiceClient", lambda sdk: endpoint)
    result = CloudServices.over(object()).compute.list_instances(project_id="p", page_size=2)
    assert [item.metadata.id for item in result] == ["a", "b", "c"]
    assert endpoint.tokens == ["", "t1", "t2"]


def test_operational_list_fails_closed_on_a_repeated_continuation(monkeypatch):
    endpoint = _Instances([_page("a", token="same"), _page("b", token="same")])
    monkeypatch.setattr(compute, "InstanceServiceClient", lambda sdk: endpoint)
    with pytest.raises(NebiusPaginationError):
        CloudServices.over(object()).compute.list_instances(project_id="p", page_size=2)


@pytest.mark.parametrize(("token", "truncated"), [("more", True), ("", False)])
def test_evidence_page_keeps_one_page_and_its_continuation(token, truncated):
    response = SimpleNamespace(next_page_token=token)
    page = EvidencePage.of(response)
    assert page.response is response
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
        return SimpleNamespace(items=[], next_page_token="more")

    monkeypatch.setattr(vpc, "RouteServiceClient", lambda sdk: SimpleNamespace(list=route_list))
    page = CloudServices.over(object()).vpc.route_evidence_page(
        route_table_id="table-1", policy=ReadPolicy()
    )
    assert calls == [""]
    assert page.truncated


def test_submit_rejects_a_request_without_a_registered_service():
    services = CloudServices.over(object())
    with pytest.raises(MutationBindingError, match="No registered mutation"):
        services.operations.submit(SimpleNamespace())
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
    request = compute.StopInstanceRequest(id="vm-1")
    result = CloudServices.over(object()).operations.submit(request, idempotency_key="key-1")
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
    reference = CloudServices.over(object()).operations.ref("StopInstanceRequest", "operation-1")
    with pytest.raises((OperationIdentityError, ValueError)):
        reference.poll_once(ReadPolicy())


def test_borrowed_view_reads_through_the_borrowed_sdk_and_never_closes_it(monkeypatch):
    sdk, seen = Mock(), []
    endpoint = _Instances([_page("a")])
    monkeypatch.setattr(
        compute, "InstanceServiceClient", lambda handle: seen.append(handle) or endpoint
    )
    CloudServices.over(sdk).compute.list_instances(project_id="p", page_size=1)
    assert seen == [sdk]
    sdk.close.assert_not_called()
