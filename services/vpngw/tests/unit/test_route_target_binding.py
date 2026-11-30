"""Cloud route authority follows the proven effective subnet attachment."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from nebius_vpngw.deploy.route_manager import NebiusSDKRouteBackend
from nebius_vpngw.schema import VMHARouteTarget


@pytest.fixture
def binding(monkeypatch):
    from nebius.api.nebius.vpc import v1

    target = VMHARouteTarget(
        project_id="project-a",
        network_id="network-a",
        workload_subnet_id="subnet-a",
        route_table_id="table-a",
    )
    subnet = SimpleNamespace(
        metadata=SimpleNamespace(id="subnet-a", parent_id="project-a"),
        spec=SimpleNamespace(network_id="network-a", route_table_id="table-a"),
        status=SimpleNamespace(route_table=SimpleNamespace(id="table-a", default=False)),
    )
    table = SimpleNamespace(
        metadata=SimpleNamespace(id="table-a", parent_id="project-a"),
        spec=SimpleNamespace(network_id="network-a"),
        status=SimpleNamespace(assignment=SimpleNamespace(subnets=["subnet-a"])),
    )
    network = SimpleNamespace(
        metadata=SimpleNamespace(id="network-a", parent_id="project-a"),
        status=SimpleNamespace(default_route_table_id="table-a"),
    )
    clients = {}
    for name, value in (("Subnet", subnet), ("RouteTable", table), ("Network", network)):
        client = Mock()
        client.get.return_value.wait.return_value = value
        monkeypatch.setattr(v1, name + "ServiceClient", Mock(return_value=client))
        clients[name] = client
    return SimpleNamespace(
        target=target,
        subnet=subnet,
        table=table,
        network=network,
        clients=clients,
        backend=NebiusSDKRouteBackend(object()),
    )


def inherited(binding):
    binding.subnet.spec.route_table_id = ""
    binding.subnet.status.route_table.default = True


@pytest.mark.parametrize("default", [False, True])
def test_exact_effective_attachment_is_authorized(binding, default):
    if default:
        inherited(binding)
    binding.backend.verify_target(binding.target)
    assert binding.clients["Network"].get.call_count == int(default)
    for client in binding.clients.values():
        for call in client.get.call_args_list:
            assert call.kwargs["retries"] == 1
            assert 0 < call.kwargs["timeout"] <= 10


@pytest.mark.parametrize("foreign_target", [False, True])
def test_route_target_gateway_error_retries_only_failed_read_and_revalidates_identity(
    binding, monkeypatch, foreign_target
):
    from grpc import StatusCode
    from nebius.aio.service_error import RequestError, RequestStatusExtended

    from nebius_vpngw.deploy import route_manager, vm_ha_cloud

    now = [0.0]
    error = RequestError(
        RequestStatusExtended(
            code=StatusCode.UNKNOWN,
            message="Received http2 header with status: 520",
            details=[],
            service_errors=[],
            request_id="",
            trace_id="",
        )
    )
    table = binding.clients["RouteTable"]
    table.get.return_value.wait.side_effect = [error, binding.table]
    if foreign_target:
        binding.table.metadata.id = "foreign-table"
    monkeypatch.setattr(
        route_manager,
        "vm_ha_observation_budget",
        lambda: vm_ha_cloud.vm_ha_observation_budget(seconds=1, clock=lambda: now[0]),
    )
    monkeypatch.setattr(
        route_manager,
        "read_vm_ha_cloud",
        lambda read: vm_ha_cloud.read_vm_ha_cloud(
            read,
            clock=lambda: now[0],
            sleep=lambda delay: now.__setitem__(0, now[0] + delay),
            jitter=lambda: 0.0,
        ),
    )
    if foreign_target:
        with pytest.raises(RuntimeError, match="route target membership"):
            binding.backend.verify_target(binding.target)
    else:
        binding.backend.verify_target(binding.target)
    assert binding.clients["Subnet"].get.call_count == 1
    assert binding.clients["Network"].get.call_count == 0
    assert table.get.call_count == 2
    assert all(call.args[0].id == "table-a" for call in table.get.call_args_list)
    assert all(call.kwargs["retries"] == 1 for call in table.get.call_args_list)
    assert (
        table.get.call_args_list[1].kwargs["timeout"]
        < table.get.call_args_list[0].kwargs["timeout"]
    )


@pytest.mark.parametrize("default", [False, True])
@pytest.mark.parametrize(
    "field",
    [
        "subnet.metadata.id",
        "subnet.metadata.parent_id",
        "subnet.spec.network_id",
        "subnet.status.route_table.id",
        "table.metadata.id",
        "table.metadata.parent_id",
        "table.spec.network_id",
    ],
)
def test_changed_parent_or_effective_attachment_is_rejected(binding, default, field):
    if default:
        inherited(binding)
    obj = binding
    parts = field.split(".")
    for part in parts[:-1]:
        obj = getattr(obj, part)
    setattr(obj, parts[-1], "foreign")
    with pytest.raises(RuntimeError, match="route target membership"):
        binding.backend.verify_target(binding.target)


def test_explicit_spec_change_cannot_hide_behind_old_effective_status(binding):
    binding.subnet.spec.route_table_id = "replacement-table"
    with pytest.raises(RuntimeError, match="route target membership"):
        binding.backend.verify_target(binding.target)


@pytest.mark.parametrize(
    "field",
    [
        "subnet.status.route_table.default",
        "network.metadata.id",
        "network.metadata.parent_id",
        "network.status.default_route_table_id",
    ],
)
def test_default_attachment_requires_exact_network_authority(binding, field):
    inherited(binding)
    obj = binding
    parts = field.split(".")
    for part in parts[:-1]:
        obj = getattr(obj, part)
    setattr(obj, parts[-1], False if parts[-1] == "default" else "foreign")
    with pytest.raises(RuntimeError, match="route target membership"):
        binding.backend.verify_target(binding.target)


def test_unknown_network_read_cannot_authorize_default_attachment(binding, monkeypatch):
    from nebius_vpngw.deploy import route_manager, vm_ha_cloud

    now, sleeps = [0.0], []

    def sleep(delay):
        sleeps.append(delay)
        now[0] += delay

    # Exercise the complete production retry budget without wall-clock waiting.
    monkeypatch.setattr(
        route_manager,
        "vm_ha_observation_budget",
        lambda: vm_ha_cloud.vm_ha_observation_budget(clock=lambda: now[0]),
    )
    monkeypatch.setattr(
        route_manager,
        "read_vm_ha_cloud",
        lambda read: vm_ha_cloud.read_vm_ha_cloud(
            read, clock=lambda: now[0], sleep=sleep, jitter=lambda: 1.0
        ),
    )
    inherited(binding)
    network = binding.clients["Network"]
    network.get.side_effect = TimeoutError("network read unavailable")
    with pytest.raises(TimeoutError, match="cloud read deadline exceeded"):
        binding.backend.verify_target(binding.target)
    assert binding.clients["Subnet"].get.call_count == 1
    assert binding.clients["RouteTable"].get.call_count == 1
    assert network.get.call_count == len(sleeps) > 1
    assert all(call.args[0].id == "network-a" for call in network.get.call_args_list)
    assert all(call.kwargs["retries"] == 1 for call in network.get.call_args_list)
    assert all(0 < delay <= 1 for delay in sleeps)
    assert now[0] == pytest.approx(vm_ha_cloud.VM_HA_REQUEST_TIMEOUT_SECONDS - 0.2)
    allowances = [call.kwargs["timeout"] for call in network.get.call_args_list]
    assert allowances[-1] < allowances[0]


@pytest.mark.parametrize("default", [False, True])
def test_missing_effective_status_is_not_attachment_evidence(binding, default):
    if default:
        inherited(binding)
    binding.subnet.status = None
    with pytest.raises(RuntimeError, match="route target membership"):
        binding.backend.verify_target(binding.target)


@pytest.mark.parametrize("consumers", [[], ["subnet-a", "foreign-subnet"], ["foreign-subnet"]])
def test_inherited_table_cannot_extend_route_effects_to_unbound_subnets(binding, consumers):
    inherited(binding)
    binding.table.status.assignment.subnets = consumers
    with pytest.raises(RuntimeError, match="route target membership"):
        binding.backend.verify_target(binding.target)


# --- Stage 3: verify_target reads through the nebius package --------------------
#
# verify_target reads the subnet, route table and network with the package
# getters under a read_vm_ha_cloud runner. These pin what its callers see: one
# bare RuntimeError for every mismatch, the runner's own exception for a failed
# read, and TimeoutError for an expired budget.

MEMBERSHIP_CHANGED = "VM-HA route target membership changed"


def _status_error(code):
    from nebius.aio.service_error import RequestError, RequestStatusExtended

    return RequestError(RequestStatusExtended(code, "message", [], "request", "trace", []))


def _assert_membership_changed(binding) -> None:
    with pytest.raises(RuntimeError) as raised:
        binding.backend.verify_target(binding.target)
    assert type(raised.value) is RuntimeError
    assert str(raised.value) == MEMBERSHIP_CHANGED
    assert raised.value.__cause__ is None
    assert raised.value.__context__ is None


def _owner(binding, field):
    obj = binding
    for part in field.split(".")[:-1]:
        obj = getattr(obj, part)
    return obj, field.split(".")[-1]


def _set(binding, field, value) -> None:
    obj, name = _owner(binding, field)
    setattr(obj, name, value)


@pytest.mark.parametrize("default", [False, True])
@pytest.mark.parametrize(
    "field",
    [
        "subnet.metadata.id",
        "subnet.metadata.parent_id",
        "subnet.spec.network_id",
        "subnet.status.route_table.id",
        "table.metadata.id",
        "table.metadata.parent_id",
        "table.spec.network_id",
    ],
)
def test_every_target_mismatch_is_the_same_bare_membership_error(binding, default, field):
    if default:
        inherited(binding)
    _set(binding, field, "foreign")

    _assert_membership_changed(binding)

    # Both reads still happen before any comparison; the network is never read.
    assert binding.clients["Subnet"].get.call_count == 1
    assert binding.clients["RouteTable"].get.call_count == 1
    assert binding.clients["Network"].get.call_count == 0


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("subnet.status.route_table.default", False),
        ("table.status.assignment.subnets", ["subnet-a", "foreign-subnet"]),
        ("network.metadata.id", "foreign"),
        ("network.metadata.id", ""),
        ("network.metadata.parent_id", "foreign"),
        ("network.status.default_route_table_id", "foreign"),
    ],
)
def test_every_inherited_attachment_mismatch_is_the_same_bare_membership_error(
    binding, field, value
):
    inherited(binding)
    _set(binding, field, value)

    _assert_membership_changed(binding)


@pytest.mark.parametrize("default", [False, True])
@pytest.mark.parametrize(
    "field",
    [
        "subnet.metadata.id",
        "subnet.metadata.parent_id",
        "subnet.spec.network_id",
        "table.metadata.id",
    ],
)
@pytest.mark.parametrize("malformed", ["empty", "padded"])
def test_a_missing_or_padded_identity_is_a_membership_error(binding, default, field, malformed):
    # Deliberate stage-3 change, malformed responses only. These four values
    # used to be compared through VMHARouteTarget(...): empty failed its
    # validation (a pydantic ValueError) and whitespace-padded was stripped
    # and accepted. The exact package getters and Scope compare them as
    # returned, so both are now the usual membership error.
    if default:
        inherited(binding)
    obj, name = _owner(binding, field)
    setattr(obj, name, "" if malformed == "empty" else f" {getattr(obj, name)} ")

    _assert_membership_changed(binding)


def test_a_failed_table_read_still_surfaces_after_a_subnet_identity_mismatch(binding):
    from grpc import StatusCode

    binding.subnet.metadata.id = "foreign"
    error = _status_error(StatusCode.NOT_FOUND)
    binding.clients["RouteTable"].get.return_value.wait.side_effect = error

    with pytest.raises(type(error)) as raised:
        binding.backend.verify_target(binding.target)

    assert raised.value is error


@pytest.mark.parametrize("service", ["Subnet", "RouteTable", "Network"])
@pytest.mark.parametrize("code_name", ["NOT_FOUND", "PERMISSION_DENIED"])
def test_a_non_transient_read_failure_reaches_the_caller_unwrapped(binding, service, code_name):
    from grpc import StatusCode

    from nebius_vpngw.nebius.errors import NebiusReadUnavailable

    inherited(binding)  # so that the network is read too
    error = _status_error(getattr(StatusCode, code_name))
    binding.clients[service].get.return_value.wait.side_effect = error

    with pytest.raises(type(error)) as raised:
        binding.backend.verify_target(binding.target)

    assert raised.value is error
    assert raised.value.__cause__ is None
    assert not isinstance(raised.value, (RuntimeError, NebiusReadUnavailable))
    assert binding.clients[service].get.call_count == 1


@pytest.mark.parametrize("service", ["Subnet", "RouteTable", "Network"])
def test_a_non_sdk_read_failure_reaches_the_caller_unchanged(binding, service):
    inherited(binding)
    error = ValueError("unexpected reply")
    binding.clients[service].get.return_value.wait.side_effect = error

    with pytest.raises(ValueError) as raised:
        binding.backend.verify_target(binding.target)

    assert raised.value is error


def test_an_expired_caller_budget_raises_timeout_before_any_read(binding):
    from nebius_vpngw.deploy import vm_ha_cloud

    now = [0.0]
    with (
        pytest.raises(TimeoutError, match="VM-HA observation deadline exceeded"),
        vm_ha_cloud.vm_ha_observation_budget(seconds=1, clock=lambda: now[0]),
    ):
        now[0] = 2.0
        binding.backend.verify_target(binding.target)

    assert all(client.get.call_count == 0 for client in binding.clients.values())


def test_a_budget_spent_by_the_subnet_read_stops_the_table_read(binding, monkeypatch):
    from nebius_vpngw.deploy import route_manager, vm_ha_cloud

    now = [0.0]

    def slow_subnet():
        now[0] += 0.9
        return binding.subnet

    binding.clients["Subnet"].get.return_value.wait.side_effect = slow_subnet
    monkeypatch.setattr(
        route_manager,
        "vm_ha_observation_budget",
        lambda: vm_ha_cloud.vm_ha_observation_budget(seconds=1, clock=lambda: now[0]),
    )
    monkeypatch.setattr(
        route_manager,
        "read_vm_ha_cloud",
        lambda read: vm_ha_cloud.read_vm_ha_cloud(
            read,
            clock=lambda: now[0],
            sleep=lambda delay: now.__setitem__(0, now[0] + delay),
            jitter=lambda: 0.0,
        ),
    )

    with pytest.raises(TimeoutError) as raised:
        binding.backend.verify_target(binding.target)

    assert type(raised.value) is TimeoutError
    assert str(raised.value) == "VM-HA cloud read deadline exceeded"
    assert binding.clients["Subnet"].get.call_count == 1
    assert binding.clients["RouteTable"].get.call_count == 0
