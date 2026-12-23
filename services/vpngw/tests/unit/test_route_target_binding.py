"""Cloud route authority follows the gateway-owned table's subnet assignment.

REQ-048: ``verify_target`` reads only the route table (and, for the VPC default
table, the network). The workload subnet is never read, whatever its project:
the gateway's identity cannot read a subnet of another project.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from tests import observed
from tests.sdk_boundary import cloud_client

from nebius_vpngw.deploy.route_manager import NebiusSDKRouteBackend
from nebius_vpngw.nebius.errors import NebiusReadUnavailable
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
    table = observed.route_table_message(
        id="table-a",
        parent_id="project-a",
        name="",
        network_id="network-a",
        subnet_ids=("subnet-a",),
    )
    network = observed.network_message(
        id="network-a", parent_id="project-a", name="", default_route_table_id="table-a"
    )
    clients = {}
    for name, value in (("Subnet", subnet), ("RouteTable", table), ("Network", network)):
        client = Mock()
        client.get.return_value.wait.return_value = value
        monkeypatch.setattr(v1, name + "ServiceClient", Mock(return_value=client))
        clients[name] = client
    # The gateway identity cannot read a subnet of another project; no subnet
    # read may happen at all.
    clients["Subnet"].get.side_effect = AssertionError("verify_target read a subnet")
    return SimpleNamespace(
        target=target,
        subnet=subnet,
        table=table,
        network=network,
        clients=clients,
        backend=NebiusSDKRouteBackend(cloud_client()),
    )


def inherited(binding):
    """The subnet inherits the VPC default table, which it alone uses."""
    binding.subnet.spec.route_table_id = ""
    binding.subnet.status.route_table.default = True
    binding.table.status.default = True


@pytest.mark.parametrize("default", [False, True])
def test_the_listed_subnet_is_authorized_from_its_table_alone(binding, default):
    if default:
        inherited(binding)
    binding.backend.verify_target(binding.target)
    assert binding.clients["Subnet"].get.call_count == 0
    assert binding.clients["RouteTable"].get.call_count == 1
    assert binding.clients["Network"].get.call_count == int(default)
    for client in binding.clients.values():
        for call in client.get.call_args_list:
            assert call.kwargs["retries"] == 1
            assert 0 < call.kwargs["timeout"] <= 10


@pytest.mark.parametrize("default", [False, True])
def test_a_subnet_of_another_project_is_authorized_like_any_other(binding, default):
    """The target's project is the gateway's: it owns the table, not the subnet."""
    if default:
        inherited(binding)
    binding.subnet.metadata.parent_id = "project-b"
    binding.backend.verify_target(binding.target)
    binding.backend.verify_target(binding.target)
    assert binding.clients["RouteTable"].get.call_count == 2
    assert binding.clients["Network"].get.call_count == 2 * int(default)
    assert binding.clients["Subnet"].get.call_count == 0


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
    assert binding.clients["Subnet"].get.call_count == 0
    assert binding.clients["Network"].get.call_count == 0
    assert table.get.call_count == 2
    assert all(call.args[0].id == "table-a" for call in table.get.call_args_list)
    assert all(call.kwargs["retries"] == 1 for call in table.get.call_args_list)
    assert (
        table.get.call_args_list[1].kwargs["timeout"]
        < table.get.call_args_list[0].kwargs["timeout"]
    )


@pytest.mark.parametrize("default", [False, True])
@pytest.mark.parametrize("consumers", [[], ["foreign-subnet"]])
def test_a_table_that_no_longer_lists_the_subnet_is_rejected(binding, default, consumers):
    """The subnet moved to another table (explicitly or by losing its own)."""
    if default:
        inherited(binding)
    binding.table.status.assignment.subnets = consumers
    with pytest.raises(RuntimeError, match="route target membership"):
        binding.backend.verify_target(binding.target)


def test_private_table_acquiring_an_unbound_consumer_stops_runtime_writes(binding, workload_iam):
    binding.backend.verify_target(binding.target)
    binding.table.status.assignment.subnets.append("unverified-subnet")
    with pytest.raises(RuntimeError, match="route target membership"):
        binding.backend.verify_target(binding.target)
    _, iam_calls = workload_iam
    assert iam_calls == []
    assert binding.clients["Subnet"].get.call_count == 0


@pytest.mark.parametrize("consumers", [["subnet-a", "foreign-subnet"], ["foreign-subnet"]])
@pytest.mark.parametrize("explicit", [False, True], ids=["inherited", "explicit"])
def test_the_default_table_cannot_extend_route_effects_to_unbound_subnets(
    binding, consumers, explicit
):
    inherited(binding)
    if explicit:
        # A subnet explicitly attached to the VPC default table gets the same
        # rule: the table's kind decides, not how the subnet reached it.
        binding.subnet.spec.route_table_id = "table-a"
    binding.table.status.assignment.subnets = consumers
    with pytest.raises(RuntimeError, match="route target membership"):
        binding.backend.verify_target(binding.target)


def test_a_generated_reply_without_the_table_kind_reads_as_a_private_table(binding):
    """``status.default`` has no presence: an unset kind is the private ``False``.

    A generated read cannot omit the kind, so no reply reaches the stricter
    default-table rule without the platform reporting it.
    """
    binding.table.status.default = None
    assert binding.table.__pb2_message__.status.default is False
    binding.backend.verify_target(binding.target)
    assert binding.clients["Network"].get.call_count == 0

    binding.table.status.assignment.subnets = ["subnet-a", "foreign-subnet"]
    with pytest.raises(RuntimeError, match="route target membership"):
        binding.backend.verify_target(binding.target)


@pytest.mark.parametrize(
    "field",
    [
        "network.metadata.id",
        "network.metadata.parent_id",
        "network.status.default_route_table_id",
    ],
)
def test_default_attachment_requires_exact_network_authority(binding, field):
    inherited(binding)
    _set(binding, field, "foreign")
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
    assert binding.clients["Subnet"].get.call_count == 0
    assert binding.clients["RouteTable"].get.call_count == 1
    assert network.get.call_count == len(sleeps) > 1
    assert all(call.args[0].id == "network-a" for call in network.get.call_args_list)
    assert all(call.kwargs["retries"] == 1 for call in network.get.call_args_list)
    assert all(0 < delay <= 1 for delay in sleeps)
    assert now[0] == pytest.approx(vm_ha_cloud.VM_HA_REQUEST_TIMEOUT_SECONDS - 0.2)
    allowances = [call.kwargs["timeout"] for call in network.get.call_args_list]
    assert allowances[-1] < allowances[0]


@pytest.mark.parametrize("default", [False, True])
def test_missing_table_status_is_not_attachment_evidence(binding, default):
    if default:
        inherited(binding)
    binding.table.status = None
    with pytest.raises(RuntimeError, match="route target membership"):
        binding.backend.verify_target(binding.target)


# --- verify_target reads through the nebius package ---------------------------
#
# verify_target reads the route table and network with the package getters
# under a read_vm_ha_cloud runner. These pin what its callers see: one bare
# RuntimeError for every mismatch, the runner's own exception for a failed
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
    ["table.metadata.id", "table.metadata.parent_id", "table.spec.network_id"],
)
def test_every_target_mismatch_is_the_same_bare_membership_error(binding, default, field):
    if default:
        inherited(binding)
    _set(binding, field, "foreign")

    _assert_membership_changed(binding)

    # The table decides before the network is read.
    assert binding.clients["RouteTable"].get.call_count == 1
    assert binding.clients["Network"].get.call_count == 0


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("table.status.assignment.subnets", ["subnet-a", "foreign-subnet"]),
        ("network.metadata.id", "foreign"),
        ("network.metadata.id", ""),
        ("network.metadata.parent_id", "foreign"),
        ("network.status.default_route_table_id", "foreign"),
    ],
)
def test_every_default_table_mismatch_is_the_same_bare_membership_error(binding, field, value):
    inherited(binding)
    _set(binding, field, value)

    _assert_membership_changed(binding)


@pytest.mark.parametrize("default", [False, True])
@pytest.mark.parametrize("field", ["table.metadata.id", "table.spec.network_id"])
@pytest.mark.parametrize("malformed", ["empty", "padded"])
def test_a_missing_or_padded_identity_is_a_membership_error(binding, default, field, malformed):
    # The exact package getters and Scope compare identities as returned.
    if default:
        inherited(binding)
    obj, name = _owner(binding, field)
    setattr(obj, name, "" if malformed == "empty" else f" {getattr(obj, name)} ")

    _assert_membership_changed(binding)


@pytest.mark.parametrize("default", [False, True])
@pytest.mark.parametrize("listed", ["", " subnet-a ", "SUBNET-A"])
def test_only_the_exact_subnet_id_is_assignment_evidence(binding, default, listed):
    if default:
        inherited(binding)
    binding.table.status.assignment.subnets = [listed]

    _assert_membership_changed(binding)


@pytest.mark.parametrize("service", ["RouteTable", "Network"])
@pytest.mark.parametrize("code_name", ["NOT_FOUND", "PERMISSION_DENIED"])
def test_non_transient_read_preserves_original_cause_without_retry(binding, service, code_name):
    from grpc import StatusCode

    inherited(binding)  # so that the network is read too
    error = _status_error(getattr(StatusCode, code_name))
    binding.clients[service].get.return_value.wait.side_effect = error

    with pytest.raises(NebiusReadUnavailable) as raised:
        binding.backend.verify_target(binding.target)

    assert raised.value.__cause__ is error
    assert raised.value.code == code_name
    assert binding.clients[service].get.call_count == 1


@pytest.mark.parametrize("service", ["RouteTable", "Network"])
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


def test_a_budget_spent_by_the_table_read_stops_the_network_read(binding, monkeypatch):
    from nebius_vpngw.deploy import route_manager, vm_ha_cloud

    now = [0.0]
    inherited(binding)

    def slow_table():
        now[0] += 0.9
        return binding.table

    binding.clients["RouteTable"].get.return_value.wait.side_effect = slow_table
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
    assert binding.clients["RouteTable"].get.call_count == 1
    assert binding.clients["Network"].get.call_count == 0
