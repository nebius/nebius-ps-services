"""Exact VPC reads, collection loaders, VPC observation and the gateway-network resolver.

Fakes only, no network.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Callable, Mapping
from types import SimpleNamespace
from typing import Any

import grpc
import pytest
from google.protobuf.json_format import MessageToDict
from nebius.aio.service_error import RequestError, RequestStatusExtended
from nebius.api.nebius.vpc import v1 as vpc_v1
from nebius.api.nebius.vpc.v1 import route_pb2
from tests import observed

from nebius_vpngw.nebius import observations, vpc
from nebius_vpngw.nebius.errors import (
    FailureKind,
    NebiusIdentityError,
    NebiusReadUnavailable,
    NetworkResolutionError,
    failure_kind,
    nebius_request_error_code,
)
from nebius_vpngw.nebius.observations import ObservedSubnet
from nebius_vpngw.nebius.pagination import NebiusPaginationError
from nebius_vpngw.nebius.policy import WORKSTATION_READ, ReadPolicy

PROJECT = "project-test"
SDK = object()
BOUNDED_KWARGS = {"timeout": 7}
BOUNDED = ReadPolicy(request_kwargs=lambda: dict(BOUNDED_KWARGS))

_REQUEST_FIELDS = {
    "GetNetworkRequest": ("id",),
    "GetNetworkByNameRequest": ("parent_id", "name"),
    "ListNetworksRequest": ("parent_id", "page_size", "page_token"),
    "GetSubnetByNameRequest": ("parent_id", "name"),
    "GetPoolRequest": ("id",),
    "GetSubnetRequest": ("id",),
    "GetRouteTableRequest": ("id",),
    "GetRouteRequest": ("id",),
    "ListSubnetsByNetworkRequest": ("network_id", "page_size", "page_token"),
    "ListRoutesRequest": ("parent_id", "page_size", "page_token"),
}


def _status_error(code: grpc.StatusCode) -> RequestError:
    return RequestError(RequestStatusExtended(code, "message", [], "request", "trace", []))


NOT_FOUND = _status_error(grpc.StatusCode.NOT_FOUND)
UNAVAILABLE = _status_error(grpc.StatusCode.UNAVAILABLE)
PERMISSION_DENIED = _status_error(grpc.StatusCode.PERMISSION_DENIED)


def net(identifier: str, name: str | None, parent: str = PROJECT) -> Any:
    """A generated Network read; an absent name is the empty string."""
    return observed.network_message(id=identifier, name=name or "", parent_id=parent)


def subnet(identifier: str, name: str, network_id: str, parent: str = PROJECT) -> Any:
    return observed.subnet_message(
        id=identifier, name=name, parent_id=parent, network_id=network_id
    )


def page(*items: object, token: str = "") -> SimpleNamespace:
    return SimpleNamespace(items=list(items), next_page_token=token)


class _Waitable:
    def __init__(self, outcome: object) -> None:
        self.outcome = outcome

    def wait(self) -> object:
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return self.outcome


class FakeService:
    """One SDK service client; replies are consumed per method, in order."""

    def __init__(self, label: str, calls: list[tuple[str, str, object, dict[str, Any]]]) -> None:
        self.label = label
        self.calls = calls
        self.replies: dict[str, list[object]] = {}

    def script(self, method: str, *replies: object) -> None:
        self.replies[method] = list(replies)

    def _call(self, method: str, request: object, kwargs: dict[str, Any]) -> _Waitable:
        self.calls.append((self.label, method, request, kwargs))
        queue = self.replies.get(method)
        if not queue:
            raise AssertionError(f"unexpected {self.label}.{method} call")
        return _Waitable(queue.pop(0))

    def get(self, request: object, **kwargs: Any) -> _Waitable:
        return self._call("get", request, kwargs)

    def get_by_name(self, request: object, **kwargs: Any) -> _Waitable:
        return self._call("get_by_name", request, kwargs)

    def list(self, request: object, **kwargs: Any) -> _Waitable:
        return self._call("list", request, kwargs)

    def list_by_network(self, request: object, **kwargs: Any) -> _Waitable:
        return self._call("list_by_network", request, kwargs)


class Lab:
    """VPC service fakes sharing one ordered call log."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, object, dict[str, Any]]] = []
        self.network = FakeService("network", self.calls)
        self.subnet = FakeService("subnet", self.calls)
        self.pool = FakeService("pool", self.calls)
        self.table = FakeService("table", self.calls)
        self.route = FakeService("route", self.calls)
        self.sdks: list[object] = []

    def sequence(self) -> list[tuple[str, str, str, dict[str, Any]]]:
        """(service, method, request type, request fields) per call, in order."""

        described = []
        for service, method, request, _kwargs in self.calls:
            type_name = type(request).__name__
            fields = {name: getattr(request, name) for name in _REQUEST_FIELDS[type_name]}
            described.append((service, method, type_name, fields))
        return described

    def call_kwargs(self) -> list[dict[str, Any]]:
        return [kwargs for _service, _method, _request, kwargs in self.calls]


@pytest.fixture
def lab(monkeypatch: pytest.MonkeyPatch) -> Lab:
    fake = Lab()

    def network_client(sdk: object) -> FakeService:
        fake.sdks.append(sdk)
        return fake.network

    def subnet_client(sdk: object) -> FakeService:
        fake.sdks.append(sdk)
        return fake.subnet

    def client_for(service: FakeService) -> Callable[[object], FakeService]:
        def client(sdk: object) -> FakeService:
            fake.sdks.append(sdk)
            return service

        return client

    monkeypatch.setattr(vpc_v1, "NetworkServiceClient", network_client)
    monkeypatch.setattr(vpc_v1, "SubnetServiceClient", subnet_client)
    monkeypatch.setattr(vpc_v1, "PoolServiceClient", client_for(fake.pool))
    monkeypatch.setattr(vpc_v1, "RouteTableServiceClient", client_for(fake.table))
    monkeypatch.setattr(vpc_v1, "RouteServiceClient", client_for(fake.route))
    return fake


# --- exact single-object reads -------------------------------------------------


def test_get_network_returns_the_exact_object_without_request_kwargs(lab: Lab) -> None:
    found = net("network-secret-1", "custom", PROJECT)
    lab.network.script("get", found)

    assert vpc.get_network(SDK, network_id="network-secret-1") == observations.network(found)

    assert lab.sdks == [SDK]
    assert lab.sequence() == [("network", "get", "GetNetworkRequest", {"id": "network-secret-1"})]
    assert lab.call_kwargs() == [{}]


def test_workstation_read_policy_supplies_no_request_kwargs() -> None:
    assert WORKSTATION_READ.request_kwargs() == {}


def test_read_policy_kwargs_are_forwarded_to_every_read_kind(lab: Lab) -> None:
    lab.network.script("get", net("n1", "x"))
    lab.network.script("get_by_name", net("n1", "default-network"))
    lab.network.script("list", page(net("n1", "x")))
    lab.subnet.script("get_by_name", subnet("s1", "gw", "n1"))

    vpc.get_network(SDK, network_id="n1", policy=BOUNDED)
    vpc.get_network_by_name(SDK, project_id=PROJECT, name="default-network", policy=BOUNDED)
    vpc.list_networks(SDK, project_id=PROJECT, policy=BOUNDED)
    vpc.get_subnet_by_name(SDK, project_id=PROJECT, name="gw", policy=BOUNDED)

    assert lab.call_kwargs() == [BOUNDED_KWARGS] * 4


def test_get_network_by_name_found(lab: Lab) -> None:
    found = net("network-1", "default-network")
    lab.network.script("get_by_name", found)

    assert vpc.get_network_by_name(
        SDK, project_id=PROJECT, name="default-network"
    ) == observations.network(found)

    assert lab.sequence() == [
        (
            "network",
            "get_by_name",
            "GetNetworkByNameRequest",
            {"parent_id": PROJECT, "name": "default-network"},
        )
    ]
    assert lab.call_kwargs() == [{}]


def test_get_subnet_by_name_found(lab: Lab) -> None:
    found = subnet("subnet-1", "gateway", "network-1")
    lab.subnet.script("get_by_name", found)

    assert vpc.get_subnet_by_name(SDK, project_id=PROJECT, name="gateway") == observations.subnet(
        found
    )
    assert lab.sequence() == [
        (
            "subnet",
            "get_by_name",
            "GetSubnetByNameRequest",
            {"parent_id": PROJECT, "name": "gateway"},
        )
    ]


def test_typed_not_found_by_name_means_absent(lab: Lab) -> None:
    lab.network.script("get_by_name", NOT_FOUND)
    lab.subnet.script("get_by_name", NOT_FOUND)

    assert vpc.get_network_by_name(SDK, project_id=PROJECT, name="default-network") is None
    assert vpc.get_subnet_by_name(SDK, project_id=PROJECT, name="gateway") is None


def test_typed_not_found_by_id_is_unavailable_not_absent(lab: Lab) -> None:
    lab.network.script("get", NOT_FOUND)

    with pytest.raises(NebiusReadUnavailable) as raised:
        vpc.get_network(SDK, network_id="network-secret-1")

    assert raised.value.kind == "Network"
    assert raised.value.code == "NOT_FOUND"
    assert raised.value.__cause__ is NOT_FOUND
    assert str(raised.value) == "Network could not be read (NOT_FOUND)"
    assert "network-secret-1" not in str(raised.value)


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (PERMISSION_DENIED, "PERMISSION_DENIED"),
        (UNAVAILABLE, "UNAVAILABLE"),
        (RuntimeError("NOT_FOUND"), None),
        (OSError("socket closed"), None),
    ],
    ids=["typed-permission-denied", "typed-unavailable", "untyped-not-found-text", "untyped-os"],
)
def test_other_read_failures_are_unavailable_and_chained(
    lab: Lab, error: BaseException, code: str | None
) -> None:
    lab.network.script("get", error)
    lab.network.script("get_by_name", error)
    lab.subnet.script("get_by_name", error)

    with pytest.raises(NebiusReadUnavailable) as by_id:
        vpc.get_network(SDK, network_id="network-secret-1")
    with pytest.raises(NebiusReadUnavailable) as network_by_name:
        vpc.get_network_by_name(SDK, project_id=PROJECT, name="default-network")
    with pytest.raises(NebiusReadUnavailable) as subnet_by_name:
        vpc.get_subnet_by_name(SDK, project_id=PROJECT, name="gateway")

    assert by_id.value.__cause__ is error
    assert network_by_name.value.__cause__ is error
    assert subnet_by_name.value.__cause__ is error
    assert subnet_by_name.value.kind == "Subnet"
    for raised in (by_id.value, network_by_name.value, subnet_by_name.value):
        assert raised.code == code
    suffix = f" ({code})" if code else ""
    assert str(subnet_by_name.value) == f"Subnet could not be read{suffix}"


@pytest.mark.parametrize(
    ("returned", "field"),
    [(net("network-other", "x"), "id"), (net("", "x"), "id-missing"), (None, "id-missing")],
    ids=["different-id", "empty-id", "no-object"],
)
def test_id_read_with_a_different_or_missing_id_is_inexact(
    lab: Lab, returned: object, field: str
) -> None:
    lab.network.script("get", returned)

    with pytest.raises(NebiusIdentityError) as raised:
        vpc.get_network(SDK, network_id="network-secret-1")

    assert raised.value.kind == "Network"
    assert raised.value.field == field
    assert str(raised.value) == "Network lookup returned an inexact identity"
    assert "network-secret-1" not in str(raised.value)
    assert "network-other" not in str(raised.value)


@pytest.mark.parametrize(
    ("returned", "field"),
    [
        (net("", "wanted", PROJECT), "id-missing"),
        (net("network-1", "other-name", PROJECT), "name"),
        (net("network-1", "wanted", "project-other"), "parent"),
        (net("network-1", "wanted", ""), "parent"),
        (net("", "other-name", "project-other"), "id-missing"),
        (net("network-1", "other-name", "project-other"), "name"),
    ],
    ids=["no-id", "other-name", "other-parent", "no-parent", "no-id-wins", "name-before-parent"],
)
def test_name_read_with_inexact_id_name_or_parent_is_an_identity_error(
    lab: Lab, returned: object, field: str
) -> None:
    lab.network.script("get_by_name", returned)

    with pytest.raises(NebiusIdentityError) as raised:
        vpc.get_network_by_name(SDK, project_id=PROJECT, name="wanted")

    assert raised.value.field == field
    assert str(raised.value) == "Network lookup returned an inexact identity"
    for secret in ("network-1", "other-name", "project-other", PROJECT, "wanted"):
        assert secret not in str(raised.value)


def test_subnet_name_read_with_another_parent_is_an_identity_error(lab: Lab) -> None:
    lab.subnet.script("get_by_name", subnet("s1", "gateway", "n1", parent="project-other"))

    with pytest.raises(NebiusIdentityError) as raised:
        vpc.get_subnet_by_name(SDK, project_id=PROJECT, name="gateway")

    assert raised.value.kind == "Subnet"
    assert raised.value.field == "parent"


def test_list_networks_collects_every_page_in_order(lab: Lab) -> None:
    lab.network.script(
        "list",
        page(net("network-a", "a"), token="next"),
        page(net("network-b", "b")),
    )

    networks = vpc.list_networks(SDK, project_id=PROJECT, policy=BOUNDED)

    assert [vpc.nebius_resource_id(item) for item in networks] == ["network-a", "network-b"]
    assert lab.sequence() == [
        (
            "network",
            "list",
            "ListNetworksRequest",
            {"parent_id": PROJECT, "page_size": 1000, "page_token": token},
        )
        for token in ("", "next")
    ]
    assert lab.call_kwargs() == [BOUNDED_KWARGS, BOUNDED_KWARGS]


def test_list_networks_pagination_failure_propagates_without_partial_result(lab: Lab) -> None:
    lab.network.script("list", page(net("network-a", "a"), token="next"), RuntimeError("boom"))

    with pytest.raises(NebiusPaginationError, match="Network inventory is unavailable"):
        vpc.list_networks(SDK, project_id=PROJECT)


def test_list_policy_kwargs_are_recomputed_for_every_page(
    lab: Lab, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = [0.0]

    def remaining_timeout() -> dict[str, Any]:
        return {"timeout": 30.0 - clock[0]}

    class TickingService(FakeService):
        def list(self, request: object, **kwargs: Any) -> _Waitable:
            reply = super().list(request, **kwargs)
            clock[0] += 12.0  # each page takes 12 seconds
            return reply

    service = TickingService("network", lab.calls)
    service.script(
        "list", page(net("n1", "a"), token="t1"), page(net("n2", "b"), token="t2"), page()
    )

    monkeypatch.setattr(vpc_v1, "NetworkServiceClient", lambda _sdk: service)

    vpc.list_networks(
        SDK,
        project_id=PROJECT,
        policy=ReadPolicy(request_kwargs=remaining_timeout),
    )

    timeouts = [kwargs["timeout"] for kwargs in lab.call_kwargs()]
    assert timeouts == [30.0, 18.0, 6.0]


def test_list_networks_failure_message_uses_the_callers_list_context(lab: Lab) -> None:
    lab.network.script("list", RuntimeError("boom"))

    with pytest.raises(NebiusPaginationError) as raised:
        vpc.list_networks(SDK, project_id=PROJECT, list_context="VPC route resource")

    assert str(raised.value) == "VPC route resource inventory is unavailable"


def test_list_networks_rejects_a_malformed_page(lab: Lab) -> None:
    lab.network.script("list", SimpleNamespace(next_page_token=""))

    with pytest.raises(NebiusPaginationError, match="Network inventory is unavailable"):
        vpc.list_networks(SDK, project_id=PROJECT)


# --- resolve_gateway_network ---------------------------------------------------


def resolve(
    lab: Lab, *, network_id: str | None = None, subnet_name: str | None = None
) -> vpc.NetworkSelection:
    return vpc.resolve_gateway_network(
        SDK,
        project_id=PROJECT,
        network_id=network_id,
        gateway_subnet_name=subnet_name,
        policy=BOUNDED,
    )


def failure(
    lab: Lab, *, network_id: str | None = None, subnet_name: str | None = None
) -> NetworkResolutionError:
    with pytest.raises(NetworkResolutionError) as raised:
        resolve(lab, network_id=network_id, subnet_name=subnet_name)
    return raised.value


def test_explicit_network_is_read_by_id_and_selected(lab: Lab) -> None:
    lab.network.script("get", net("network-explicit", "custom"))

    selection = resolve(lab, network_id="network-explicit")

    assert (selection.network_id, selection.name, selection.source) == (
        "network-explicit",
        "custom",
        "explicit",
    )
    assert selection.network is not None
    assert lab.sequence() == [("network", "get", "GetNetworkRequest", {"id": "network-explicit"})]


def test_explicit_unreadable_is_chained(lab: Lab) -> None:
    lab.network.script("get", NOT_FOUND)

    error = failure(lab, network_id="network-explicit")

    assert error.reason == "explicit-unreadable"
    assert error.source == "explicit"
    assert isinstance(error.__cause__, NebiusReadUnavailable)
    assert error.__cause__.__cause__ is NOT_FOUND
    assert "network-explicit" not in str(error)


def test_explicit_inexact_is_chained(lab: Lab) -> None:
    lab.network.script("get", net("network-other", "custom"))

    error = failure(lab, network_id="network-explicit")

    assert error.reason == "explicit-inexact"
    assert error.source == "explicit"
    assert isinstance(error.__cause__, NebiusIdentityError)
    assert error.__cause__.field == "id"


@pytest.mark.parametrize("returned", [net("", "custom"), None], ids=["empty-id", "no-object"])
def test_explicit_network_returned_without_an_id_is_missing_id(lab: Lab, returned: object) -> None:
    lab.network.script("get", returned)

    error = failure(lab, network_id="network-explicit")

    assert (error.reason, error.source) == ("missing-id", "explicit")
    assert isinstance(error.__cause__, NebiusIdentityError)
    assert error.__cause__.field == "id-missing"


def test_explicit_network_never_reads_the_gateway_subnet(lab: Lab) -> None:
    lab.network.script("get", net("network-explicit", "custom"))

    resolve(lab, network_id="network-explicit", subnet_name="gateway")

    assert [call[0] for call in lab.calls] == ["network"]


def test_explicit_network_of_another_project_is_foreign(lab: Lab) -> None:
    lab.network.script("get", net("network-explicit", "custom", parent="project-other"))

    error = failure(lab, network_id="network-explicit")

    assert (error.reason, error.source) == ("foreign-project", "explicit")
    assert error.network_id == "network-explicit"


def test_default_network_is_selected_with_a_single_read_and_no_list(lab: Lab) -> None:
    lab.network.script("get_by_name", net("network-default", "default-network"))

    selection = resolve(lab)

    assert (selection.network_id, selection.name, selection.source) == (
        "network-default",
        "default-network",
        "default-network",
    )
    assert lab.sequence() == [
        (
            "network",
            "get_by_name",
            "GetNetworkByNameRequest",
            {"parent_id": PROJECT, "name": "default-network"},
        )
    ]


@pytest.mark.parametrize(
    ("returned", "reason", "field"),
    [
        (net("", "default-network"), "missing-id", "id-missing"),
        (net("network-d", "other"), "default-inexact", "name"),
        (net("network-d", "default-network", "project-other"), "foreign-project", "parent"),
    ],
    ids=["no-id", "other-name", "other-parent"],
)
def test_default_network_with_inexact_identity_fails_by_what_differed(
    lab: Lab, returned: object, reason: str, field: str
) -> None:
    lab.network.script("get_by_name", returned)

    error = failure(lab)

    assert (error.reason, error.source) == (reason, "default-network")
    assert isinstance(error.__cause__, NebiusIdentityError)
    assert error.__cause__.field == field


def test_default_network_unavailable_is_chained_to_the_sdk_error(lab: Lab) -> None:
    lab.network.script("get_by_name", UNAVAILABLE)

    error = failure(lab)

    assert (error.reason, error.source) == ("default-unavailable", "default-network")
    assert isinstance(error.__cause__, NebiusReadUnavailable)
    assert error.__cause__.__cause__ is UNAVAILABLE


def test_single_network_without_a_default_is_selected_after_listing(lab: Lab) -> None:
    lab.network.script("get_by_name", NOT_FOUND)
    lab.network.script("list", page(net("network-1", "custom-1")))

    selection = resolve(lab)

    assert (selection.network_id, selection.name, selection.source) == (
        "network-1",
        "custom-1",
        "only-network",
    )
    assert [call[:2] for call in lab.calls] == [
        ("network", "get_by_name"),
        ("network", "list"),
    ]


def test_no_default_and_no_networks_fails(lab: Lab) -> None:
    lab.network.script("get_by_name", NOT_FOUND)
    lab.network.script("list", page())

    assert failure(lab).reason == "no-networks"


def test_no_default_and_several_networks_is_ambiguous_with_sorted_names(lab: Lab) -> None:
    lab.network.script("get_by_name", NOT_FOUND)
    lab.network.script(
        "list",
        page(net("network-2", "zeta"), net("network-1", "alpha"), token="next"),
        page(net("network-3", "mid")),
    )

    error = failure(lab)

    assert error.reason == "ambiguous"
    assert error.names == ("alpha", "mid", "zeta")


def test_ambiguous_names_use_unknown_for_missing_or_non_text_names(lab: Lab) -> None:
    lab.network.script("get_by_name", NOT_FOUND)
    lab.network.script(
        "list",
        page(
            net("n1", None),
            net("n2", None),
            net("n3", "alpha"),
            net("n4", ""),
        ),
    )

    assert failure(lab).names == ("alpha", "unknown", "unknown", "unknown")


def test_only_network_without_an_id_is_missing_id(lab: Lab) -> None:
    lab.network.script("get_by_name", NOT_FOUND)
    lab.network.script("list", page(net("", "custom")))

    error = failure(lab)

    assert (error.reason, error.source) == ("missing-id", "only-network")


def test_only_network_of_another_project_is_foreign(lab: Lab) -> None:
    lab.network.script("get_by_name", NOT_FOUND)
    lab.network.script("list", page(net("network-1", "custom", parent="project-other")))

    error = failure(lab)

    assert (error.reason, error.source) == ("foreign-project", "only-network")
    assert error.network_id == "network-1"


def test_network_list_pagination_failure_is_not_wrapped(lab: Lab) -> None:
    lab.network.script("get_by_name", NOT_FOUND)
    lab.network.script("list", RuntimeError("boom"))

    with pytest.raises(NebiusPaginationError, match="Network inventory is unavailable"):
        resolve(lab)


def test_network_list_pagination_failure_uses_the_callers_list_context(lab: Lab) -> None:
    lab.network.script("get_by_name", NOT_FOUND)
    lab.network.script("list", RuntimeError("boom"))

    with pytest.raises(NebiusPaginationError) as raised:
        vpc.resolve_gateway_network(
            SDK,
            project_id=PROJECT,
            network_id=None,
            list_context="Ordinary route resource",
        )

    assert str(raised.value) == "Ordinary route resource inventory is unavailable"


@pytest.mark.parametrize("selected", ["default", "only"])
def test_absent_gateway_subnet_accepts_the_selection(lab: Lab, selected: str) -> None:
    if selected == "default":
        lab.network.script("get_by_name", net("network-d", "default-network"))
    else:
        lab.network.script("get_by_name", NOT_FOUND)
        lab.network.script("list", page(net("network-d", "custom")))
    lab.subnet.script("get_by_name", NOT_FOUND)

    selection = resolve(lab, subnet_name="gateway")

    assert selection.network_id == "network-d"
    assert lab.sequence()[-1] == (
        "subnet",
        "get_by_name",
        "GetSubnetByNameRequest",
        {"parent_id": PROJECT, "name": "gateway"},
    )


def test_gateway_subnet_in_the_selected_network_is_accepted(lab: Lab) -> None:
    lab.network.script("get_by_name", net("network-d", "default-network"))
    lab.subnet.script("get_by_name", subnet("s1", "gateway", "network-d"))

    assert resolve(lab, subnet_name="gateway").network_id == "network-d"


@pytest.mark.parametrize("network_id", ["network-x", ""], ids=["other-network", "empty-network"])
def test_gateway_subnet_elsewhere_fails_closed_and_reports_the_subnet_network(
    lab: Lab, network_id: str
) -> None:
    lab.network.script("get_by_name", net("network-d", "default-network"))
    lab.subnet.script("get_by_name", subnet("s1", "gateway", network_id))

    error = failure(lab, subnet_name="gateway")

    assert error.reason == "gateway-subnet-elsewhere"
    assert error.network_id == network_id


def test_gateway_subnet_with_inexact_identity_fails(lab: Lab) -> None:
    lab.network.script("get_by_name", net("network-d", "default-network"))
    lab.subnet.script("get_by_name", subnet("s1", "gateway", "network-d", parent="project-other"))

    error = failure(lab, subnet_name="gateway")

    assert error.reason == "gateway-subnet-inexact"
    assert isinstance(error.__cause__, NebiusIdentityError)


def test_gateway_subnet_unavailable_is_chained_to_the_sdk_error(lab: Lab) -> None:
    lab.network.script("get_by_name", net("network-d", "default-network"))
    lab.subnet.script("get_by_name", PERMISSION_DENIED)

    error = failure(lab, subnet_name="gateway")

    assert error.reason == "gateway-subnet-unavailable"
    assert isinstance(error.__cause__, NebiusReadUnavailable)
    assert error.__cause__.__cause__ is PERMISSION_DENIED


def test_gateway_subnet_is_not_read_when_the_selection_fails(lab: Lab) -> None:
    lab.network.script("get_by_name", NOT_FOUND)
    lab.network.script("list", page(net("n1", "a"), net("n2", "b")))

    assert failure(lab, subnet_name="gateway").reason == "ambiguous"
    assert [call[0] for call in lab.calls] == ["network", "network"]


def test_gateway_subnet_is_not_read_when_no_subnet_name_is_given(lab: Lab) -> None:
    lab.network.script("get_by_name", net("network-d", "default-network"))

    resolve(lab)

    assert [call[0] for call in lab.calls] == ["network"]


@pytest.mark.parametrize(
    "scenario",
    ["explicit", "default", "only-network", "ambiguous", "subnet-checked"],
)
def test_bounded_policy_kwargs_reach_every_read_including_the_subnet_read(
    lab: Lab, scenario: str
) -> None:
    kwargs: dict[str, Any] = {}
    if scenario == "explicit":
        lab.network.script("get", net("network-explicit", "custom"))
        kwargs["network_id"] = "network-explicit"
    elif scenario == "default":
        lab.network.script("get_by_name", net("network-d", "default-network"))
    elif scenario == "only-network":
        lab.network.script("get_by_name", NOT_FOUND)
        lab.network.script("list", page(net("n1", "a", PROJECT), token="t"), page())
    elif scenario == "ambiguous":
        lab.network.script("get_by_name", NOT_FOUND)
        lab.network.script("list", page(net("n1", "a"), token="t"), page(net("n2", "b")))
    else:
        lab.network.script("get_by_name", net("network-d", "default-network"))
        lab.subnet.script("get_by_name", subnet("s1", "gateway", "network-d"))
        kwargs["subnet_name"] = "gateway"

    try:
        resolve(lab, **kwargs)
    except NetworkResolutionError:
        pass

    assert lab.calls
    assert all(call_kwargs == BOUNDED_KWARGS for call_kwargs in lab.call_kwargs())
    if scenario == "subnet-checked":
        assert [call[0] for call in lab.calls] == ["network", "subnet"]


def test_default_policy_issues_reads_without_request_kwargs(lab: Lab) -> None:
    lab.network.script("get_by_name", net("network-d", "default-network"))
    lab.subnet.script("get_by_name", subnet("s1", "gateway", "network-d"))

    vpc.resolve_gateway_network(
        SDK, project_id=PROJECT, network_id=None, gateway_subnet_name="gateway"
    )

    assert lab.call_kwargs() == [{}, {}]


# --- exact SDK call sequences for the VMManager-equivalent cases ----------------


def _default_read() -> tuple[str, str, str, dict[str, Any]]:
    return (
        "network",
        "get_by_name",
        "GetNetworkByNameRequest",
        {"parent_id": PROJECT, "name": "default-network"},
    )


def _list_read(token: str) -> tuple[str, str, str, dict[str, Any]]:
    return (
        "network",
        "list",
        "ListNetworksRequest",
        {"parent_id": PROJECT, "page_size": 1000, "page_token": token},
    )


def _vm_equivalent(lab: Lab, network_id: str | None) -> vpc.NetworkSelection:
    return vpc.resolve_gateway_network(
        SDK,
        project_id=PROJECT,
        network_id=network_id,
        gateway_subnet_name=None,
        policy=WORKSTATION_READ,
    )


def test_vm_equivalent_default_network_sequence(lab: Lab) -> None:
    lab.network.script("get_by_name", net("network-d", "default-network"))

    _vm_equivalent(lab, None)

    assert lab.sequence() == [_default_read()]
    assert lab.call_kwargs() == [{}]


def test_vm_equivalent_explicit_network_sequence(lab: Lab) -> None:
    lab.network.script("get", net("network-explicit", "custom"))

    _vm_equivalent(lab, "network-explicit")

    assert lab.sequence() == [("network", "get", "GetNetworkRequest", {"id": "network-explicit"})]
    assert lab.call_kwargs() == [{}]


def test_vm_equivalent_two_page_ambiguity_sequence(lab: Lab) -> None:
    lab.network.script("get_by_name", NOT_FOUND)
    lab.network.script(
        "list",
        page(net("network-1", "custom-1"), token="next"),
        page(net("network-2", "custom-2")),
    )

    with pytest.raises(NetworkResolutionError) as raised:
        _vm_equivalent(lab, None)

    assert raised.value.reason == "ambiguous"
    assert lab.sequence() == [_default_read(), _list_read(""), _list_read("next")]
    assert lab.call_kwargs() == [{}, {}, {}]


def test_vm_equivalent_only_network_sequence(lab: Lab) -> None:
    lab.network.script("get_by_name", NOT_FOUND)
    lab.network.script("list", page(net("network-1", "custom-1")))

    assert _vm_equivalent(lab, None).source == "only-network"
    assert lab.sequence() == [_default_read(), _list_read("")]


# --- other_network_names -------------------------------------------------------


def test_other_network_names_excludes_the_selection_names_unnamed_as_unknown_and_sorts(
    lab: Lab,
) -> None:
    lab.network.script(
        "list",
        page(net("sel", "default-network"), net("n2", "zeta"), token="next"),
        page(net("n3", ""), net("n4", "alpha")),
    )

    names = vpc.other_network_names(SDK, project_id=PROJECT, selected_id="sel", policy=BOUNDED)

    assert names == ("alpha", "unknown", "zeta")
    assert lab.sequence() == [_list_read(""), _list_read("next")]
    assert lab.call_kwargs() == [BOUNDED_KWARGS] * 2


def test_other_network_names_is_empty_when_the_selection_is_the_only_network(lab: Lab) -> None:
    lab.network.script("list", page(net("sel", "default-network")))

    assert vpc.other_network_names(SDK, project_id=PROJECT, selected_id="sel") == ()


def test_other_network_names_propagates_pagination_failure(lab: Lab) -> None:
    lab.network.script("list", RuntimeError("boom"))

    with pytest.raises(NebiusPaginationError):
        vpc.other_network_names(SDK, project_id=PROJECT, selected_id="sel")


# --- ReadPolicy.issue ----------------------------------------------------------


def test_issue_without_a_runner_calls_once_with_the_request_kwargs() -> None:
    seen: list[Mapping[str, Any]] = []
    policy = ReadPolicy(request_kwargs=lambda: {"timeout": 3})

    assert policy.issue(lambda kwargs: seen.append(kwargs) or "result") == "result"
    assert seen == [{"timeout": 3}]


def test_issue_with_the_default_policy_passes_empty_kwargs_once() -> None:
    seen: list[Mapping[str, Any]] = []

    WORKSTATION_READ.issue(lambda kwargs: seen.append(kwargs))

    assert seen == [{}]


def test_issue_with_a_runner_hands_the_call_to_the_runner() -> None:
    seen: list[Mapping[str, Any]] = []

    def runner(call: Callable[[Mapping[str, Any]], Any]) -> Any:
        call({"timeout": 1})
        return call({"timeout": 2})

    policy = ReadPolicy(runner=runner)

    assert policy.issue(lambda kwargs: seen.append(kwargs) or len(seen)) == 2
    assert seen == [{"timeout": 1}, {"timeout": 2}]
    assert policy.request_kwargs() == {}


def test_a_policy_with_both_request_kwargs_and_a_runner_is_rejected() -> None:
    with pytest.raises(ValueError, match="not both"):
        ReadPolicy(request_kwargs=lambda: {"timeout": 1}, runner=lambda call: call({}))


def test_runner_policy_owns_the_retries_of_an_exact_read(lab: Lab) -> None:
    lab.subnet.script("get", UNAVAILABLE, subnet("subnet-1", "s", "n1"))

    def retry_once(call: Callable[[Mapping[str, Any]], Any]) -> Any:
        try:
            return call({"timeout": 5.0})
        except NebiusReadUnavailable:
            return call({"timeout": 4.0})

    found = vpc.get_subnet(SDK, subnet_id="subnet-1", policy=ReadPolicy(runner=retry_once))

    assert vpc.nebius_resource_id(found) == "subnet-1"
    assert lab.call_kwargs() == [{"timeout": 5.0}, {"timeout": 4.0}]


def test_runner_failure_propagates_unwrapped(lab: Lab) -> None:
    # The runner itself fails before any request can be attempted.
    failure = ConnectionError("VM-HA cloud read failed")

    def failing(call: Callable[[Mapping[str, Any]], Any]) -> Any:
        raise failure

    with pytest.raises(ConnectionError) as raised:
        vpc.get_route_table(SDK, route_table_id="table-1", policy=ReadPolicy(runner=failing))

    assert raised.value is failure
    assert raised.value.__cause__ is None
    assert not isinstance(raised.value, NebiusReadUnavailable)
    assert lab.calls == []


def test_a_runner_failure_of_a_name_read_propagates_and_not_found_is_still_none(
    lab: Lab,
) -> None:
    policy = ReadPolicy(runner=lambda call: call({}))
    lab.network.script("get_by_name", NOT_FOUND, PERMISSION_DENIED)

    assert (
        vpc.get_network_by_name(SDK, project_id=PROJECT, name="default-network", policy=policy)
        is None
    )
    with pytest.raises(NebiusReadUnavailable) as raised:
        vpc.get_network_by_name(SDK, project_id=PROJECT, name="default-network", policy=policy)

    assert raised.value.__cause__ is PERMISSION_DENIED


@pytest.mark.parametrize(
    ("returned", "field"),
    [
        (net("", "default-network"), "id-missing"),
        (net("network-other", "default-network"), "id"),
    ],
)
def test_identity_checks_still_apply_after_a_successful_runner_read(
    lab: Lab, returned: SimpleNamespace, field: str
) -> None:
    lab.network.script("get", returned)

    with pytest.raises(NebiusIdentityError) as raised:
        vpc.get_network(SDK, network_id="network-1", policy=ReadPolicy(runner=lambda c: c({})))

    assert raised.value.kind == "Network"
    assert raised.value.field == field


@pytest.mark.parametrize(
    ("returned", "field"),
    [
        (net("", "default-network"), "id-missing"),
        (net("n1", "other-name"), "name"),
        (net("n1", "default-network", "project-other"), "parent"),
    ],
)
def test_name_identity_checks_still_apply_after_a_successful_runner_read(
    lab: Lab, returned: SimpleNamespace, field: str
) -> None:
    lab.network.script("get_by_name", returned)

    with pytest.raises(NebiusIdentityError) as raised:
        vpc.get_network_by_name(
            SDK,
            project_id=PROJECT,
            name="default-network",
            policy=ReadPolicy(runner=lambda call: call({})),
        )

    assert raised.value.field == field


def test_runner_attempt_covers_the_whole_list_page_request(lab: Lab) -> None:
    """The page's wait() runs inside the runner, so a retried page is a real retry."""

    lab.subnet.script(
        "list_by_network",
        UNAVAILABLE,
        page(subnet("s1", "a", "net-1"), token="t"),
        page(subnet("s2", "b", "net-1")),
    )
    attempts: list[int] = []

    def retry_once(call: Callable[[Mapping[str, Any]], Any]) -> Any:
        attempts.append(1)
        try:
            return call({"timeout": 5.0})
        except NebiusReadUnavailable:
            return call({"timeout": 4.0})

    subnets = vpc.list_subnets_on(SDK, network_id="net-1", policy=ReadPolicy(runner=retry_once))

    assert [vpc.nebius_resource_id(item) for item in subnets] == ["s1", "s2"]
    assert len(attempts) == 2  # one runner call per page
    assert lab.call_kwargs() == [{"timeout": 5.0}, {"timeout": 4.0}, {"timeout": 5.0}]


def test_runner_policy_reaches_name_reads_and_project_lists(lab: Lab) -> None:
    lab.network.script("get_by_name", net("n1", "default-network"))
    lab.network.script("list", page(net("n1", "x")))
    runner_kwargs = {"timeout": 9.0}
    policy = ReadPolicy(runner=lambda call: call(runner_kwargs))

    vpc.get_network_by_name(SDK, project_id=PROJECT, name="default-network", policy=policy)
    vpc.list_networks(SDK, project_id=PROJECT, policy=policy)

    assert lab.call_kwargs() == [runner_kwargs, runner_kwargs]


# --- NebiusReadUnavailable.code --------------------------------------------------


def test_read_unavailable_code_comes_only_from_a_typed_request_error() -> None:
    lookalike = RuntimeError("NOT_FOUND")
    lookalike.status = SimpleNamespace(code=SimpleNamespace(name="NOT_FOUND"))  # type: ignore[attr-defined]

    assert NebiusReadUnavailable("Pool", cause=NOT_FOUND).code == "NOT_FOUND"
    assert NebiusReadUnavailable("Pool", cause=PERMISSION_DENIED).code == "PERMISSION_DENIED"
    assert NebiusReadUnavailable("Pool", cause=lookalike).code is None
    assert NebiusReadUnavailable("Pool", cause=OSError("closed")).code is None
    assert NebiusReadUnavailable("Pool").code is None
    assert str(NebiusReadUnavailable("Pool")) == "Pool could not be read"
    assert (
        str(NebiusReadUnavailable("Pool", cause=NOT_FOUND)) == "Pool could not be read (NOT_FOUND)"
    )
    assert nebius_request_error_code(None) is None
    assert nebius_request_error_code(UNAVAILABLE) == "UNAVAILABLE"


def test_read_unavailable_message_never_carries_the_requested_id(lab: Lab) -> None:
    lab.pool.script("get", NOT_FOUND)

    with pytest.raises(NebiusReadUnavailable) as raised:
        vpc.get_pool(SDK, pool_id="pool-secret-1")

    assert str(raised.value) == "Pool could not be read (NOT_FOUND)"
    assert "pool-secret-1" not in str(raised.value)


# --- exact reads by id for every VPC kind ----------------------------------------

_KINDS = {
    # provisioning kind: (fake service, request type, error kind label, getter, id argument)
    "network": ("network", "GetNetworkRequest", "Network", "get_network", "network_id"),
    "pool": ("pool", "GetPoolRequest", "Pool", "get_pool", "pool_id"),
    "subnet": ("subnet", "GetSubnetRequest", "Subnet", "get_subnet", "subnet_id"),
    "table": ("table", "GetRouteTableRequest", "Route table", "get_route_table", "route_table_id"),
    "route": ("route", "GetRouteRequest", "Route", "get_route", "route_id"),
}


_OBSERVED = {
    "network": (observed.network_message, observations.network),
    "pool": (observed.pool_message, observations.pool),
    "subnet": (observed.subnet_message, observations.subnet),
    "table": (observed.route_table_message, observations.route_table),
    "route": (observed.route_message, observations.route),
}


def _obj(identifier: str, kind: str = "table") -> Any:
    """A read of ``kind``: a generated message where the adapter observes it."""
    if kind in _OBSERVED:
        return _OBSERVED[kind][0](id=identifier, parent_id=PROJECT)
    return SimpleNamespace(metadata=SimpleNamespace(id=identifier, parent_id=PROJECT))


def _returned(kind: str, found: Any) -> Any:
    """What the getter returns for ``found``: its observation, or the read itself."""
    return _OBSERVED[kind][1](found) if kind in _OBSERVED else found


def _same(kind: str, result: Any, found: Any) -> bool:
    return result == _returned(kind, found) if kind in _OBSERVED else result is found


@pytest.mark.parametrize("kind", sorted(_KINDS))
def test_typed_getter_reads_the_exact_object_with_one_request(lab: Lab, kind: str) -> None:
    attribute, request_type, _label, getter, argument = _KINDS[kind]
    found = _obj("wanted-1", kind)
    getattr(lab, attribute).script("get", found)

    result = getattr(vpc, getter)(SDK, **{argument: "wanted-1"}, policy=BOUNDED)

    assert _same(kind, result, found)
    assert lab.sequence() == [(attribute, "get", request_type, {"id": "wanted-1"})]
    assert lab.call_kwargs() == [BOUNDED_KWARGS]
    assert lab.sdks == [SDK]


@pytest.mark.parametrize("kind", sorted(_KINDS))
def test_dispatcher_reads_each_kind_like_its_typed_getter(lab: Lab, kind: str) -> None:
    attribute, request_type, _label, _getter, _argument = _KINDS[kind]
    found = _obj("wanted-1", kind)
    getattr(lab, attribute).script("get", found)

    assert _same(kind, vpc.get_vpc_object(SDK, kind, "wanted-1", policy=BOUNDED), found)
    assert lab.sequence() == [(attribute, "get", request_type, {"id": "wanted-1"})]
    assert lab.call_kwargs() == [BOUNDED_KWARGS]


@pytest.mark.parametrize("kind", sorted(_KINDS))
def test_dispatcher_default_policy_issues_a_bare_get(lab: Lab, kind: str) -> None:
    attribute = _KINDS[kind][0]
    getattr(lab, attribute).script("get", _obj("wanted-1", kind))

    vpc.get_vpc_object(SDK, kind, "wanted-1")

    assert lab.call_kwargs() == [{}]


@pytest.mark.parametrize("kind", sorted(_KINDS))
@pytest.mark.parametrize(
    ("returned", "field"),
    [(_obj("other-1"), "id"), (_obj(""), "id-missing"), (None, "id-missing")],
    ids=["different-id", "empty-id", "no-object"],
)
def test_dispatcher_inexact_identity_fails_with_the_kind_label(
    lab: Lab, kind: str, returned: object, field: str
) -> None:
    attribute, _request_type, label, _getter, _argument = _KINDS[kind]
    getattr(lab, attribute).script("get", returned)

    with pytest.raises(NebiusIdentityError) as raised:
        vpc.get_vpc_object(SDK, kind, "wanted-1")

    assert (raised.value.kind, raised.value.field) == (label, field)
    assert "wanted-1" not in str(raised.value)
    assert "other-1" not in str(raised.value)


@pytest.mark.parametrize("kind", sorted(_KINDS))
def test_dispatcher_read_failure_is_unavailable_with_the_kind_label(lab: Lab, kind: str) -> None:
    attribute, _request_type, label, _getter, _argument = _KINDS[kind]
    getattr(lab, attribute).script("get", PERMISSION_DENIED)

    with pytest.raises(NebiusReadUnavailable) as raised:
        vpc.get_vpc_object(SDK, kind, "wanted-1")

    assert raised.value.kind == label
    assert raised.value.code == "PERMISSION_DENIED"
    assert raised.value.__cause__ is PERMISSION_DENIED
    assert str(raised.value) == f"{label} could not be read (PERMISSION_DENIED)"


def test_dispatcher_empty_id_is_never_accepted(lab: Lab) -> None:
    lab.subnet.script("get", _obj(""))

    with pytest.raises(NebiusIdentityError) as raised:
        vpc.get_vpc_object(SDK, "subnet", "")

    assert raised.value.field == "id-missing"


@pytest.mark.parametrize("kind", ["allocation", "security-group", "route-table", "Network", ""])
def test_dispatcher_rejects_an_unknown_kind_before_any_read(lab: Lab, kind: str) -> None:
    with pytest.raises(ValueError, match="Unknown VPC object kind"):
        vpc.get_vpc_object(SDK, kind, "wanted-1")

    assert lab.calls == []
    assert lab.sdks == []


def test_vpc_object_kinds_are_the_provisioning_kind_names() -> None:
    assert {"network", "pool", "subnet", "table", "route"} == vpc.VPC_OBJECT_KINDS


# --- collection loaders -----------------------------------------------------------


def routed(
    identifier: str,
    *,
    network_id: str = "net-1",
    parent: str = PROJECT,
    table: str = "",
    spec_table: str = "",
) -> Any:
    """A generated Subnet read for the SDK fakes."""
    return observed.subnet_message(
        id=identifier,
        name=identifier,
        parent_id=parent,
        network_id=network_id,
        route_table_id=spec_table,
        attached_route_table_id=table,
    )


def seen(identifier: str, **fields: Any) -> ObservedSubnet:
    """The observation the adapter returns for :func:`routed`."""
    return observations.subnet(routed(identifier, **fields))


def route(identifier: str, table: str) -> Any:
    """A generated Route read for the SDK fakes."""
    return observed.route_message(id=identifier, parent_id=table)


def _subnet_page_read(token: str, network_id: str = "net-1") -> tuple[str, str, str, dict]:
    return (
        "subnet",
        "list_by_network",
        "ListSubnetsByNetworkRequest",
        {"network_id": network_id, "page_size": 1000, "page_token": token},
    )


def _route_page_read(token: str, table: str = "table-1") -> tuple[str, str, str, dict]:
    return (
        "route",
        "list",
        "ListRoutesRequest",
        {"parent_id": table, "page_size": 1000, "page_token": token},
    )


def test_list_subnets_on_collects_every_page_from_every_project(lab: Lab) -> None:
    lab.subnet.script(
        "list_by_network",
        page(routed("s1"), routed("s2", parent="project-peer"), token="next"),
        page(routed("s3")),
    )

    subnets = vpc.list_subnets_on(SDK, network_id="net-1", policy=BOUNDED)

    assert [vpc.nebius_resource_id(item) for item in subnets] == ["s1", "s2", "s3"]
    assert isinstance(subnets, tuple)
    assert lab.sequence() == [_subnet_page_read(""), _subnet_page_read("next")]
    assert lab.call_kwargs() == [BOUNDED_KWARGS, BOUNDED_KWARGS]


@pytest.mark.parametrize("network_id", ["net-other", ""], ids=["other-network", "no-network"])
def test_list_subnets_on_rejects_a_subnet_of_another_network(lab: Lab, network_id: str) -> None:
    lab.subnet.script(
        "list_by_network",
        page(routed("s1"), token="next"),
        page(routed("s2", network_id=network_id)),
    )

    with pytest.raises(NebiusIdentityError) as raised:
        vpc.list_subnets_on(SDK, network_id="net-1")

    assert (raised.value.kind, raised.value.field) == ("Subnet", "network")
    assert "net-other" not in str(raised.value)
    assert "net-1" not in str(raised.value)


def test_list_subnets_on_pagination_failure_uses_the_list_context(lab: Lab) -> None:
    lab.subnet.script("list_by_network", page(routed("s1"), token="next"), RuntimeError("boom"))

    with pytest.raises(NebiusPaginationError) as raised:
        vpc.list_subnets_on(SDK, network_id="net-1", list_context="Provisioning inventory")

    assert str(raised.value) == "Provisioning inventory inventory is unavailable"


def test_list_subnets_on_default_context_is_subnet(lab: Lab) -> None:
    lab.subnet.script("list_by_network", SimpleNamespace(next_page_token=""))

    with pytest.raises(NebiusPaginationError, match="^Subnet inventory is unavailable$"):
        vpc.list_subnets_on(SDK, network_id="net-1")


def test_route_evidence_page_returns_only_the_first_page_with_its_token(lab: Lab) -> None:
    first = vpc_v1.ListRoutesResponse(items=[route("r1", "table-1")], next_page_token="next")
    lab.route.script("list", first, page(route("r2", "table-1")))

    result = vpc.route_evidence_page(SDK, route_table_id="table-1", policy=BOUNDED)

    assert json.loads(result.document) == MessageToDict(
        first.__pb2_message__, preserving_proto_field_name=True
    )
    assert result.next_page_token == "next"
    assert result.truncated
    assert lab.sequence() == [_route_page_read("")]
    assert lab.call_kwargs() == [BOUNDED_KWARGS]


def test_list_routes_in_collects_every_page_of_only_the_requested_table(lab: Lab) -> None:
    lab.route.script(
        "list",
        page(route("r1", "table-1"), token="next"),
        page(route("r2", "table-1")),
    )

    routes = vpc.list_routes_in(SDK, route_table_id="table-1", policy=BOUNDED)

    assert [item.id for item in routes] == ["r1", "r2"]
    assert lab.sequence() == [_route_page_read(""), _route_page_read("next")]
    assert lab.call_kwargs() == [BOUNDED_KWARGS, BOUNDED_KWARGS]


@pytest.mark.parametrize("parent", ["table-other", ""], ids=["other-table", "no-parent"])
def test_list_routes_in_rejects_a_route_of_another_table(lab: Lab, parent: str) -> None:
    lab.route.script("list", page(route("r1", "table-1"), route("r2", parent)))

    with pytest.raises(NebiusIdentityError) as raised:
        vpc.list_routes_in(SDK, route_table_id="table-1")

    assert (raised.value.kind, raised.value.field) == ("Route", "parent")
    assert "table-other" not in str(raised.value)


def test_list_routes_in_pagination_failure_uses_the_list_context(lab: Lab) -> None:
    lab.route.script("list", page(route("r1", "table-1"), token="next"), UNAVAILABLE)

    with pytest.raises(NebiusPaginationError) as raised:
        vpc.list_routes_in(SDK, route_table_id="table-1", list_context="VPC route resource")

    assert str(raised.value) == "VPC route resource inventory is unavailable"
    assert raised.value.__cause__ is UNAVAILABLE


def test_list_routes_in_default_context_is_route(lab: Lab) -> None:
    lab.route.script("list", RuntimeError("boom"))

    with pytest.raises(NebiusPaginationError, match="^Route inventory is unavailable$"):
        vpc.list_routes_in(SDK, route_table_id="table-1")


@pytest.mark.parametrize("loader", ["subnets", "routes"])
def test_loader_policy_kwargs_are_recomputed_for_every_page(lab: Lab, loader: str) -> None:
    clock = [0.0]

    def remaining_timeout() -> dict[str, Any]:
        return {"timeout": 30.0 - clock[0]}

    class TickingService(FakeService):
        def _call(self, method: str, request: object, kwargs: dict[str, Any]) -> _Waitable:
            reply = super()._call(method, request, kwargs)
            clock[0] += 12.0  # each page takes 12 seconds
            return reply

    policy = ReadPolicy(request_kwargs=remaining_timeout)
    if loader == "subnets":
        lab.subnet.__class__ = TickingService
        lab.subnet.script(
            "list_by_network",
            page(routed("s1"), token="t1"),
            page(routed("s2"), token="t2"),
            page(),
        )
        vpc.list_subnets_on(SDK, network_id="net-1", policy=policy)
    else:
        lab.route.__class__ = TickingService
        lab.route.script(
            "list",
            page(route("r1", "table-1"), token="t1"),
            page(route("r2", "table-1"), token="t2"),
            page(),
        )
        vpc.list_routes_in(SDK, route_table_id="table-1", policy=policy)

    assert [kwargs["timeout"] for kwargs in lab.call_kwargs()] == [30.0, 18.0, 6.0]


# --- Scope -------------------------------------------------------------------------


def test_workload_tenant_lookups_are_limited_to_distinct_selected_projects(workload_iam):
    _, calls = workload_iam
    own = observations.subnet(subnet("own", "work", "vpc", PROJECT))
    vpc.verify_workload_tenants(SDK, PROJECT, [own], policy=BOUNDED)
    assert calls == []

    first = observations.subnet(subnet("a", "first", "vpc", "project-other"))
    second = observations.subnet(subnet("b", "second", "vpc", "project-other"))
    vpc.verify_workload_tenants(SDK, PROJECT, [first, own, second], policy=BOUNDED)
    assert calls == [PROJECT, "project-other"]


def test_scope_owns_only_resources_of_its_project() -> None:
    scope = vpc.Scope(PROJECT)

    assert scope.owns(seen("s1"))
    assert scope.owns(observations.network(net("n1", "x")))
    assert not scope.owns(seen("s2", parent="project-peer"))
    assert not scope.owns(seen("s3", parent=""))
    assert not scope.owns(None)


def test_scope_includes_any_projects_subnet_attached_to_the_vpc() -> None:
    """REQ-048: attachment to the VPC is the workload-subnet rule, not the project."""
    scope = vpc.Scope(PROJECT)

    assert scope.includes_subnet(seen("s1"), network_id="net-1")
    assert scope.includes_subnet(seen("s2", parent="project-peer"), network_id="net-1")
    assert scope.includes_subnet(seen("s3", parent=""), network_id="net-1")
    assert not scope.includes_subnet(seen("s4", network_id="net-other"), network_id="net-1")
    assert not scope.includes_subnet(seen("s5", network_id=""), network_id="net-1")
    assert not scope.includes_subnet(seen("s1"), network_id="")
    # Ownership is unchanged: only the gateway project's subnet is owned.
    assert not scope.owns(seen("s2", parent="project-peer"))


def test_an_empty_scope_owns_nothing_not_even_parentless_resources() -> None:
    scope = vpc.Scope("")

    assert not scope.owns(seen("s1", parent=""))
    assert not scope.owns(SimpleNamespace())
    # A workload subnet does not depend on the scope's project.
    assert scope.includes_subnet(seen("s1", parent=""), network_id="net-1")


# --- VpcObservation ----------------------------------------------------------------


def _observed(*subnets: Any) -> vpc.VpcObservation:
    return vpc.VpcObservation(
        network_id="net-1",
        subnets=tuple(
            item if isinstance(item, ObservedSubnet) else observations.subnet(item)
            for item in subnets
        ),
    )


def test_observe_vpc_subnets_reads_only_the_vpc_subnet_list(lab: Lab) -> None:
    lab.subnet.script(
        "list_by_network",
        page(routed("s1", table="table-a"), routed("peer", parent="project-peer"), token="next"),
        page(routed("s2")),
    )

    observation = vpc.observe_vpc_subnets(
        SDK, network_id="net-1", policy=BOUNDED, list_context="VPC route resource"
    )

    assert observation.network_id == "net-1"
    assert [vpc.nebius_resource_id(item) for item in observation.subnets] == ["s1", "peer", "s2"]
    # No route table, route, network or pool reads: only the subnet pages.
    assert lab.sequence() == [_subnet_page_read(""), _subnet_page_read("next")]
    assert lab.call_kwargs() == [BOUNDED_KWARGS, BOUNDED_KWARGS]


def test_observe_vpc_subnets_reads_again_on_every_call(lab: Lab) -> None:
    lab.subnet.script("list_by_network", page(routed("s1")), page(routed("s1"), routed("s2")))

    first = vpc.observe_vpc_subnets(SDK, network_id="net-1")
    second = vpc.observe_vpc_subnets(SDK, network_id="net-1")

    assert first is not second
    assert len(first.subnets) == 1
    assert len(second.subnets) == 2
    assert lab.sequence() == [_subnet_page_read(""), _subnet_page_read("")]


def test_observe_vpc_subnets_propagates_loader_errors(lab: Lab) -> None:
    lab.subnet.script("list_by_network", page(routed("s1", network_id="net-other")), UNAVAILABLE)

    with pytest.raises(NebiusIdentityError):
        vpc.observe_vpc_subnets(SDK, network_id="net-1")
    with pytest.raises(NebiusPaginationError, match="^VPC route resource inventory"):
        vpc.observe_vpc_subnets(SDK, network_id="net-1", list_context="VPC route resource")


def test_observation_is_frozen() -> None:
    observation = _observed(routed("s1"))

    with pytest.raises(dataclasses.FrozenInstanceError):
        observation.subnets = ()  # type: ignore[misc]


def test_subnets_in_keeps_listed_order_and_includes_other_projects_subnets() -> None:
    observation = _observed(
        routed("s3"),
        routed("peer-1", parent="project-peer"),
        routed("s1"),
        routed("peer-2", parent="project-peer"),
        routed("s2"),
    )

    selected = observation.subnets_in(vpc.Scope(PROJECT))

    assert [vpc.nebius_resource_id(item) for item in selected] == [
        "s3",
        "peer-1",
        "s1",
        "peer-2",
        "s2",
    ]
    assert isinstance(selected, tuple)
    # The scope's project does not narrow workload subnets (REQ-048).
    assert observation.subnets_in(vpc.Scope("project-none")) == selected
    # Only subnets on the observed VPC qualify.
    assert (
        vpc.VpcObservation(network_id="", subnets=observation.subnets).subnets_in(
            vpc.Scope(PROJECT)
        )
        == ()
    )


def test_effective_route_table_is_the_attached_table_else_the_vpc_default() -> None:
    observation = _observed()

    assert (
        observation.effective_route_table_id(
            seen("s1", table="table-a"), default_route_table_id="table-default"
        )
        == "table-a"
    )
    assert (
        observation.effective_route_table_id(seen("s2"), default_route_table_id="table-default")
        == "table-default"
    )


def test_route_table_consumers_are_network_wide_including_out_of_scope_subnets() -> None:
    observation = _observed(
        seen("s1", table="table-a"),
        seen("s2"),
        seen("peer-1", parent="project-peer", table="table-a"),
        seen("peer-2", parent="project-peer"),
        seen("s3", table="table-b"),
    )

    assert observation.route_table_consumers(
        "table-a", default_route_table_id="table-default"
    ) == frozenset({"s1", "peer-1"})
    assert observation.route_table_consumers(
        "table-default", default_route_table_id="table-default"
    ) == frozenset({"s2", "peer-2"})
    assert observation.route_table_consumers(
        "table-b", default_route_table_id="table-default"
    ) == frozenset({"s3"})
    assert (
        observation.route_table_consumers("table-unused", default_route_table_id="table-default")
        == frozenset()
    )


def test_route_table_consumer_without_an_id_fails_closed() -> None:
    observation = _observed(seen("s1", table="table-a"), seen("", table="table-a"), seen(""))

    with pytest.raises(NebiusIdentityError) as raised:
        observation.route_table_consumers("table-a", default_route_table_id="table-default")

    assert (raised.value.kind, raised.value.field) == ("Subnet", "id-missing")
    # An id-less subnet that does not use the table does not matter.
    assert (
        observation.route_table_consumers("table-b", default_route_table_id="table-default")
        == frozenset()
    )


def test_observation_answers_without_any_further_reads(lab: Lab) -> None:
    lab.subnet.script(
        "list_by_network",
        page(routed("s1", table="table-a"), routed("s2"), token=""),
    )

    observation = vpc.observe_vpc_subnets(SDK, network_id="net-1")
    calls_after_observe = len(lab.calls)
    observation.subnets_in(vpc.Scope(PROJECT))
    observation.route_table_consumers("table-a", default_route_table_id="table-default")
    observation.effective_route_table_id(
        observation.subnets[1], default_route_table_id="table-default"
    )

    assert len(lab.calls) == calls_after_observe == 1


# --- R1: an unsettled route table fails closed -------------------------------------


@pytest.mark.parametrize(
    ("status_table", "spec_table", "default", "expected"),
    [
        ("table-a", "", "table-default", "table-a"),
        ("table-a", "table-a", "table-default", "table-a"),
        ("table-a", "", "", "table-a"),
        ("", "", "table-default", "table-default"),
    ],
    ids=["status-only", "status-equals-spec", "status-without-default", "default-fallback"],
)
def test_settled_route_table_attachments_resolve(
    status_table: str, spec_table: str, default: str, expected: str
) -> None:
    subnet_ = seen("s1", table=status_table, spec_table=spec_table)

    assert _observed().effective_route_table_id(subnet_, default_route_table_id=default) == expected


@pytest.mark.parametrize(
    ("status_table", "spec_table", "default"),
    [
        ("table-a", "table-b", "table-default"),
        ("", "table-b", "table-default"),
        ("", "table-b", ""),
        ("", "", ""),
    ],
    ids=[
        "status-and-spec-differ",
        "spec-not-yet-in-status",
        "spec-pending-no-default",
        "no-default",
    ],
)
def test_unsettled_route_table_attachments_fail_closed(
    status_table: str, spec_table: str, default: str
) -> None:
    subnet_ = seen("s1", table=status_table, spec_table=spec_table)

    with pytest.raises(NebiusIdentityError) as raised:
        _observed().effective_route_table_id(subnet_, default_route_table_id=default)

    assert (raised.value.kind, raised.value.field) == ("Subnet", "route-table")
    assert "s1" not in str(raised.value)


def test_a_subnet_without_status_or_spec_uses_the_default_table() -> None:
    bare = observations.subnet(observed.subnet_message(id="s1", network_id=""))

    assert (
        _observed().effective_route_table_id(bare, default_route_table_id="table-default")
        == "table-default"
    )


def test_one_unsettled_subnet_anywhere_fails_the_whole_consumer_answer() -> None:
    observation = _observed(
        seen("s1", table="table-a"),
        seen("peer-1", parent="project-peer", table="table-x", spec_table="table-y"),
    )

    # The unsettled subnet is in another project and would not use table-a: still fail closed.
    with pytest.raises(NebiusIdentityError) as raised:
        observation.route_table_consumers("table-a", default_route_table_id="table-default")

    assert (raised.value.kind, raised.value.field) == ("Subnet", "route-table")


def test_a_pending_attachment_fails_the_consumer_answer_for_any_table() -> None:
    observation = _observed(seen("s1", table="table-a"), seen("s2", spec_table="table-b"))

    for table in ("table-a", "table-b", "table-default"):
        with pytest.raises(NebiusIdentityError):
            observation.route_table_consumers(table, default_route_table_id="table-default")


def test_route_table_consumers_need_a_table_id() -> None:
    observation = _observed(seen("s1", table="table-a"))

    with pytest.raises(ValueError):
        observation.route_table_consumers("", default_route_table_id="table-default")


def test_consumers_without_a_default_work_when_every_subnet_has_a_table() -> None:
    observation = _observed(seen("s1", table="table-a"), seen("s2", table="table-b"))

    assert observation.route_table_consumers("table-a", default_route_table_id="") == frozenset(
        {"s1"}
    )
    with pytest.raises(NebiusIdentityError):
        _observed(seen("s3")).route_table_consumers("table-a", default_route_table_id="")


# --- Stage 4a: one route table per managed subnet (E1) -----------------------------


@pytest.mark.parametrize(
    ("subnet_id", "table_is_default", "consumers", "expected"),
    [
        ("s1", False, {"s1"}, True),
        ("s1", False, ["s1", "s1"], True),
        ("s1", False, frozenset({"s1"}), True),
        ("s1", False, ("s1",), True),
        ("s1", True, {"s1"}, False),
        ("s1", False, {"s1", "s2"}, False),
        ("s1", True, {"s1", "s2"}, False),
        ("s1", False, {"s2"}, False),
        ("s1", False, set(), False),
        ("", False, {""}, False),
        ("", False, set(), False),
    ],
    ids=[
        "only-consumer",
        "only-consumer-repeated",
        "only-consumer-frozenset",
        "only-consumer-tuple",
        "default-table",
        "shared",
        "default-and-shared",
        "used-by-another-only",
        "no-consumers",
        "empty-subnet-id",
        "empty-subnet-id-no-consumers",
    ],
)
def test_route_table_isolated_matrix(
    subnet_id: str, table_is_default: bool, consumers: Any, expected: bool
) -> None:
    assert (
        vpc.route_table_isolated(subnet_id, table_is_default=table_is_default, consumers=consumers)
        is expected
    )


def test_route_table_isolated_consumes_a_one_shot_iterable() -> None:
    assert vpc.route_table_isolated("s1", table_is_default=False, consumers=iter(["s1"]))


@pytest.mark.parametrize(
    ("subnets", "subnet_index", "expected"),
    [
        ((seen("s1", table="table-a"), seen("s2", table="table-b")), 0, True),
        ((seen("s1", table="table-a"), seen("s2", table="table-a")), 0, False),
        ((seen("s1", table="table-a"), seen("s2", table="table-a")), 1, False),
        ((seen("s1"), seen("s2", table="table-b")), 0, False),
        ((seen("s1", table="table-default"), seen("s2", table="table-b")), 0, False),
        # REQ-048: another project's consumer shares the table too.
        (
            (seen("s1", table="table-a"), seen("p1", parent="project-peer", table="table-a")),
            0,
            False,
        ),
    ],
    ids=[
        "exclusive-custom",
        "shared-custom",
        "shared-custom-second",
        "inherited-default",
        "attached-default",
        "foreign-project-consumer-shares",
    ],
)
def test_observation_route_table_isolated_for_derives_default_and_consumers(
    subnets: tuple[SimpleNamespace, ...], subnet_index: int, expected: bool
) -> None:
    observation = _observed(*subnets)

    assert (
        observation.route_table_isolated_for(
            subnets[subnet_index], scope=vpc.Scope(PROJECT), default_route_table_id="table-default"
        )
        is expected
    )


def test_observation_route_table_isolated_for_fails_closed_on_unsettled_or_idless_subnets() -> None:
    unsettled = _observed(seen("s1", table="table-a"), seen("s2", spec_table="table-a"))
    with pytest.raises(NebiusIdentityError) as raised:
        unsettled.route_table_isolated_for(
            unsettled.subnets[0], scope=vpc.Scope(PROJECT), default_route_table_id="table-default"
        )
    assert (raised.value.kind, raised.value.field) == ("Subnet", "route-table")

    idless = _observed(seen("s1", table="table-a"), seen("", table="table-a"))
    with pytest.raises(NebiusIdentityError) as raised:
        idless.route_table_isolated_for(
            idless.subnets[0], scope=vpc.Scope(PROJECT), default_route_table_id="table-default"
        )
    assert (raised.value.kind, raised.value.field) == ("Subnet", "id-missing")


def test_observation_route_table_isolated_for_makes_no_reads(lab: Lab) -> None:
    lab.subnet.script("list_by_network", page(routed("s1", table="table-a"), routed("s2")))
    observation = vpc.observe_vpc_subnets(SDK, network_id="net-1")
    calls = len(lab.calls)

    assert observation.route_table_isolated_for(
        observation.subnets[0], scope=vpc.Scope(PROJECT), default_route_table_id="table-default"
    )
    assert len(lab.calls) == calls == 1


@pytest.mark.parametrize(
    ("route_", "expected"),
    [
        (vpc_v1.Route(status=vpc_v1.RouteStatus()), False),
        (vpc_v1.Route(), False),
    ],
    ids=["sdk-unspecified", "sdk-default-status"],
)
def test_route_observation_reads_the_type_defensively(route_: Any, expected: bool) -> None:
    assert observations.route(route_).redistributed is expected


@pytest.mark.parametrize(
    "route_",
    [
        SimpleNamespace(status=SimpleNamespace(type=2)),
        SimpleNamespace(),
        SimpleNamespace(status=None),
    ],
    ids=["duck-typed-redistributed", "no-status", "status-none"],
)
def test_route_observation_requires_a_generated_route(route_: Any) -> None:
    with pytest.raises(TypeError, match="generated Nebius message"):
        observations.route(route_)


@pytest.mark.parametrize(
    ("type_wire", "expected"),
    [
        (b"", False),
        (b"\x18\x00", False),
        (b"\x18\x01", False),
        (b"\x18\x02", True),
        (b"\x18\x07", False),
        (b"\x1a\x01\x02", False),
        (b"\x20\x02", False),
        (b"\x18\x02\x18\x01", False),
        (b"\x18\x01\x18\x02", True),
    ],
    ids=[
        "absent",
        "unspecified",
        "static",
        "redistributed",
        "future-enum",
        "different-wire-type",
        "different-field-number",
        "static-overrides-redistributed",
        "redistributed-overrides-static",
    ],
)
def test_route_type_classifies_the_same_wire_across_sdk_versions(
    type_wire: bytes, expected: bool
) -> None:
    # Route.status is an embedded message in field 3. Keep the status present
    # even when the type is absent by including field 1, state=10.
    status_wire = b"\x08\x0a" + type_wire
    route_wire = b"\x1a" + bytes([len(status_wire)]) + status_wire
    route = vpc_v1.Route(route_pb2.Route.FromString(route_wire))

    assert observations.route(route).redistributed is expected


def test_route_type_matches_the_generated_enum_and_descriptor() -> None:
    field = route_pb2.RouteStatus.DESCRIPTOR.fields_by_name.get("type")
    if field is None:
        pytest.skip("the floor SDK does not declare the RouteStatus.type field")

    assert field.number == observations._ROUTE_STATUS_TYPE_FIELD
    assert (
        field.enum_type.values_by_name["REDISTRIBUTED"].number
        == observations._ROUTE_STATUS_REDISTRIBUTED
    )

    redistributed = vpc_v1.RouteStatus.Type.REDISTRIBUTED
    static = vpc_v1.RouteStatus.Type.STATIC
    assert observations.route(
        vpc_v1.Route(status=vpc_v1.RouteStatus(type=redistributed))
    ).redistributed
    assert not observations.route(
        vpc_v1.Route(status=vpc_v1.RouteStatus(type=static))
    ).redistributed


# --- R4: an expired caller deadline is not a read failure --------------------------


_EXPIRED = TimeoutError("observation budget expired")


def test_get_by_id_lets_an_expired_deadline_propagate_unwrapped(lab: Lab) -> None:
    lab.network.script("get", _EXPIRED)

    with pytest.raises(TimeoutError) as raised:
        vpc.get_network(SDK, network_id="network-1")

    assert raised.value is _EXPIRED
    assert not isinstance(raised.value, NebiusReadUnavailable)


def test_get_by_name_lets_an_expired_deadline_propagate_unwrapped(lab: Lab) -> None:
    lab.network.script("get_by_name", _EXPIRED)
    lab.subnet.script("get_by_name", _EXPIRED)

    with pytest.raises(TimeoutError) as network_raised:
        vpc.get_network_by_name(SDK, project_id=PROJECT, name="default-network")
    with pytest.raises(TimeoutError) as subnet_raised:
        vpc.get_subnet_by_name(SDK, project_id=PROJECT, name="gateway")

    assert network_raised.value is _EXPIRED
    assert subnet_raised.value is _EXPIRED


@pytest.mark.parametrize("kind", sorted(_KINDS))
def test_every_typed_getter_lets_an_expired_deadline_propagate(lab: Lab, kind: str) -> None:
    getattr(lab, _KINDS[kind][0]).script("get", _EXPIRED)

    with pytest.raises(TimeoutError) as raised:
        vpc.get_vpc_object(SDK, kind, "wanted-1")

    assert raised.value is _EXPIRED


def test_a_runner_that_raises_timeout_before_the_call_propagates_unwrapped(lab: Lab) -> None:
    def expired_runner(call: Callable[[Mapping[str, Any]], Any]) -> Any:
        raise _EXPIRED

    policy = ReadPolicy(runner=expired_runner)

    with pytest.raises(TimeoutError) as by_id:
        vpc.get_network(SDK, network_id="network-1", policy=policy)
    with pytest.raises(TimeoutError) as by_name:
        vpc.get_network_by_name(SDK, project_id=PROJECT, name="default-network", policy=policy)

    assert by_id.value is _EXPIRED
    assert by_name.value is _EXPIRED
    assert lab.calls == []


@pytest.mark.parametrize("kind", sorted(_KINDS))
@pytest.mark.parametrize("code", [grpc.StatusCode.NOT_FOUND, grpc.StatusCode.PERMISSION_DENIED])
def test_a_runner_read_preserves_status_and_original_cause(
    lab: Lab, kind: str, code: grpc.StatusCode
) -> None:
    error = _status_error(code)
    getattr(lab, _KINDS[kind][0]).script("get", error)

    with pytest.raises(NebiusReadUnavailable) as raised:
        vpc.get_vpc_object(SDK, kind, "wanted-1", policy=ReadPolicy(runner=lambda call: call({})))

    assert raised.value.__cause__ is error
    assert nebius_request_error_code(raised.value) == code.name


def test_an_expired_deadline_during_gateway_resolution_propagates(lab: Lab) -> None:
    lab.network.script("get_by_name", _EXPIRED)

    with pytest.raises(TimeoutError):
        resolve(lab)


def test_other_failures_that_are_not_timeouts_are_still_wrapped(lab: Lab) -> None:
    error = ConnectionError("reset")
    lab.network.script("get", error)
    lab.network.script("get_by_name", error)

    with pytest.raises(NebiusReadUnavailable) as by_id:
        vpc.get_network(SDK, network_id="network-1")
    with pytest.raises(NebiusReadUnavailable) as by_name:
        vpc.get_network_by_name(SDK, project_id=PROJECT, name="default-network")

    assert by_id.value.__cause__ is error
    assert by_name.value.__cause__ is error


def test_a_timeout_on_a_list_page_keeps_the_paginators_wrapping(lab: Lab) -> None:
    lab.network.script("list", _EXPIRED)
    lab.subnet.script("list_by_network", _EXPIRED)

    with pytest.raises(NebiusPaginationError, match="^Network inventory") as networks:
        vpc.list_networks(SDK, project_id=PROJECT)
    with pytest.raises(NebiusPaginationError, match="^Subnet inventory") as subnets:
        vpc.list_subnets_on(SDK, network_id="net-1")

    assert networks.value.__cause__ is _EXPIRED
    assert subnets.value.__cause__ is _EXPIRED


# --- R5: identity is metadata.id only -----------------------------------------------


def _top_level_id(identifier: str, *, name: str = "custom", parent: str = PROJECT) -> Any:
    """An object whose metadata has no id but whose top level ``id`` matches."""

    return SimpleNamespace(
        metadata=SimpleNamespace(id="", name=name, parent_id=parent),
        id=identifier,
    )


@pytest.mark.parametrize("kind", sorted(_KINDS))
def test_get_by_id_does_not_accept_a_top_level_id(lab: Lab, kind: str) -> None:
    getattr(lab, _KINDS[kind][0]).script("get", _top_level_id("wanted-1"))

    with pytest.raises(NebiusIdentityError) as raised:
        vpc.get_vpc_object(SDK, kind, "wanted-1")

    assert raised.value.field == "id-missing"


def test_get_by_name_does_not_accept_a_top_level_id(lab: Lab) -> None:
    lab.network.script("get_by_name", _top_level_id("network-1", name="wanted"))
    lab.subnet.script("get_by_name", _top_level_id("subnet-1", name="wanted"))

    with pytest.raises(NebiusIdentityError) as network_raised:
        vpc.get_network_by_name(SDK, project_id=PROJECT, name="wanted")
    with pytest.raises(NebiusIdentityError) as subnet_raised:
        vpc.get_subnet_by_name(SDK, project_id=PROJECT, name="wanted")

    assert network_raised.value.field == "id-missing"
    assert subnet_raised.value.field == "id-missing"


def test_explicit_selection_does_not_accept_a_top_level_id(lab: Lab) -> None:
    lab.network.script("get", _top_level_id("network-explicit"))

    error = failure(lab, network_id="network-explicit")

    assert (error.reason, error.source) == ("missing-id", "explicit")


def test_default_network_selection_does_not_accept_a_top_level_id(lab: Lab) -> None:
    lab.network.script("get_by_name", _top_level_id("network-1", name="default-network"))

    error = failure(lab)

    assert (error.reason, error.source) == ("missing-id", "default-network")


def test_only_network_selection_does_not_accept_a_network_without_its_id(lab: Lab) -> None:
    # A listed read is a generated message, which has no top-level id to confuse.
    lab.network.script("get_by_name", NOT_FOUND)
    lab.network.script("list", page(net("", "custom")))

    error = failure(lab)

    assert (error.reason, error.source) == ("missing-id", "only-network")


def test_only_typed_absence_is_authoritative() -> None:
    assert failure_kind(NOT_FOUND) is FailureKind.NOT_FOUND
    lookalike = RuntimeError("NOT_FOUND")
    lookalike.status = SimpleNamespace(code=SimpleNamespace(name="NOT_FOUND"))  # type: ignore[attr-defined]
    assert failure_kind(lookalike) is FailureKind.UNKNOWN
    assert failure_kind(OSError("NOT_FOUND")) is FailureKind.UNKNOWN
