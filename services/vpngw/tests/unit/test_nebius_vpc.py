"""Exact VPC reads and the single gateway-network resolver (fakes only, no network)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import grpc
import pytest
from nebius.aio.service_error import RequestError, RequestStatusExtended
from nebius.api.nebius.vpc import v1 as vpc_v1

from nebius_vpngw.nebius import vpc
from nebius_vpngw.nebius.errors import (
    NebiusIdentityError,
    NebiusReadUnavailable,
    NetworkResolutionError,
)
from nebius_vpngw.nebius.policy import WORKSTATION_READ, ReadPolicy
from nebius_vpngw.nebius_pagination import NebiusPaginationError

PROJECT = "project-test"
SDK = object()
BOUNDED_KWARGS = {"timeout": 7}
BOUNDED = ReadPolicy(request_kwargs=lambda: dict(BOUNDED_KWARGS))

_REQUEST_FIELDS = {
    "GetNetworkRequest": ("id",),
    "GetNetworkByNameRequest": ("parent_id", "name"),
    "ListNetworksRequest": ("parent_id", "page_size", "page_token"),
    "GetSubnetByNameRequest": ("parent_id", "name"),
}


def _status_error(code: grpc.StatusCode) -> RequestError:
    return RequestError(RequestStatusExtended(code, "message", [], "request", "trace", []))


NOT_FOUND = _status_error(grpc.StatusCode.NOT_FOUND)
UNAVAILABLE = _status_error(grpc.StatusCode.UNAVAILABLE)
PERMISSION_DENIED = _status_error(grpc.StatusCode.PERMISSION_DENIED)


def net(identifier: str, name: str, parent: str = PROJECT) -> SimpleNamespace:
    return SimpleNamespace(metadata=SimpleNamespace(id=identifier, name=name, parent_id=parent))


def subnet(identifier: str, name: str, network_id: str, parent: str = PROJECT) -> SimpleNamespace:
    return SimpleNamespace(
        metadata=SimpleNamespace(id=identifier, name=name, parent_id=parent),
        spec=SimpleNamespace(network_id=network_id),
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


class Lab:
    """Network and subnet fakes sharing one ordered call log."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, object, dict[str, Any]]] = []
        self.network = FakeService("network", self.calls)
        self.subnet = FakeService("subnet", self.calls)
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

    monkeypatch.setattr(vpc_v1, "NetworkServiceClient", network_client)
    monkeypatch.setattr(vpc_v1, "SubnetServiceClient", subnet_client)
    return fake


# --- exact single-object reads -------------------------------------------------


def test_get_network_returns_the_exact_object_without_request_kwargs(lab: Lab) -> None:
    found = net("network-secret-1", "custom", PROJECT)
    lab.network.script("get", found)

    assert vpc.get_network(SDK, network_id="network-secret-1") is found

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

    assert vpc.get_network_by_name(SDK, project_id=PROJECT, name="default-network") is found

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

    assert vpc.get_subnet_by_name(SDK, project_id=PROJECT, name="gateway") is found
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
    assert raised.value.__cause__ is NOT_FOUND
    assert str(raised.value) == "Network could not be read"
    assert "network-secret-1" not in str(raised.value)


@pytest.mark.parametrize(
    "error",
    [PERMISSION_DENIED, UNAVAILABLE, RuntimeError("NOT_FOUND"), OSError("socket closed")],
    ids=["typed-permission-denied", "typed-unavailable", "untyped-not-found-text", "untyped-os"],
)
def test_other_read_failures_are_unavailable_and_chained(lab: Lab, error: BaseException) -> None:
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
    assert str(subnet_by_name.value) == "Subnet could not be read"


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


def test_list_policy_kwargs_are_recomputed_for_every_page(lab: Lab) -> None:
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

    vpc.list_in_project(
        service,
        vpc_v1.ListNetworksRequest,
        project_id=PROJECT,
        context="Network",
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
            SimpleNamespace(metadata=SimpleNamespace(id="n1", parent_id=PROJECT)),
            net("n2", None),  # type: ignore[arg-type]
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
