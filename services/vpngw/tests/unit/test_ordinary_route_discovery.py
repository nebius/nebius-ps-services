from types import SimpleNamespace as NS

import pytest
from nebius.api.nebius.common.v1 import ResourceMetadata
from nebius.api.nebius.vpc import v1 as vpc

from nebius_vpngw.deploy.ordinary_route_discovery import Discovery
from nebius_vpngw.deploy.ordinary_route_ownership import RouteJournal
from nebius_vpngw.deploy.route_manager import RouteManager
from nebius_vpngw.nebius.errors import NetworkResolutionError
from nebius_vpngw.nebius_pagination import NebiusPaginationError


@pytest.fixture
def scope(tmp_path, monkeypatch):
    def metadata(identifier, name=None):
        return ResourceMetadata(
            id=identifier, parent_id="project", name=name or identifier, resource_version=1
        )

    def subnet(identifier, cidr, table):
        return NS(
            metadata=metadata(identifier),
            spec=vpc.SubnetSpec(network_id="network", route_table_id=table),
            status=NS(state=NS(name="READY"), route_table=NS(id=table), ipv4_private_cidrs=[cidr]),
        )

    gateway = subnet("gateway-subnet", "10.0.0.0/24", "gateway-table")
    workload = subnet("workload-subnet", "10.0.1.0/24", "workload-table")
    network = NS(
        metadata=metadata("network"),
        spec=vpc.NetworkSpec(),
        status=NS(state=NS(name="READY"), default_route_table_id="default-table"),
    )
    table = NS(
        metadata=metadata("workload-table"),
        spec=vpc.RouteTableSpec(network_id="network"),
        status=NS(
            state=NS(name="READY"), default=False, assignment=NS(subnets=["workload-subnet"])
        ),
    )
    compute = NS(
        metadata=metadata("compute"),
        spec=NS(network_interfaces=[NS(name="eth0", subnet_id="gateway-subnet")]),
        status=NS(
            state=NS(name="RUNNING"),
            network_interfaces=[
                NS(name="eth0", ip_address=NS(allocation_id="allocation", address="10.0.0.2/24"))
            ],
        ),
    )
    allocation = NS(
        metadata=metadata("allocation"),
        status=NS(
            state=NS(name="ASSIGNED"),
            assignment=NS(
                network_interface=NS(instance_id="compute", name="eth0"), load_balancer=None
            ),
            details=NS(subnet_id="gateway-subnet", allocated_cidr="10.0.0.2/32"),
        ),
    )
    state = NS(
        subnets=[gateway, workload],
        network=network,
        table=table,
        compute=compute,
        allocation=allocation,
        calls=[],
    )

    def read(value, **kwargs):
        assert 0 < kwargs["timeout"] <= 30
        state.calls.append("read")
        return NS(wait=lambda: value)

    monkeypatch.setattr(
        vpc,
        "NetworkServiceClient",
        lambda sdk: NS(get=lambda request, **kwargs: read(state.network, **kwargs)),
    )
    monkeypatch.setattr(
        vpc,
        "SubnetServiceClient",
        lambda sdk: NS(
            list=lambda request, **kwargs: read(
                NS(items=state.subnets, next_page_token=""), **kwargs
            )
        ),
    )
    monkeypatch.setattr(
        vpc,
        "RouteTableServiceClient",
        lambda sdk: NS(get=lambda request, **kwargs: read(state.table, **kwargs)),
    )
    monkeypatch.setattr(
        vpc,
        "RouteServiceClient",
        lambda sdk: NS(
            list=lambda request, **kwargs: read(NS(items=[], next_page_token=""), **kwargs)
        ),
    )
    monkeypatch.setattr(
        vpc,
        "AllocationServiceClient",
        lambda sdk: NS(get=lambda request, **kwargs: read(state.allocation, **kwargs)),
    )
    manager = NS(
        project_id="project",
        _get_client=lambda: object(),
        inspect_ordinary_targets=lambda names: {name: ("compute", "transport") for name in names},
        get_ha_instance=lambda identifier: state.compute,
    )
    deployment = NS(iter_instance_configs=lambda: iter([NS(hostname="gateway", instance_index=0)]))
    local = {
        "gateway_group": {"network_id": "network", "subnet": {"name": "gateway-subnet"}},
        "gateway": {"local_prefixes": ["10.0.1.0/24"]},
        "defaults": {"routing": {"mode": "static"}},
        "connections": [
            {
                "name": "remote",
                "remote_prefixes": ["192.168.1.0/24"],
                "tunnels": [{"gateway_instance_index": 0}],
            }
        ],
    }
    journal = RouteJournal("project", "gateway", root=tmp_path / "routes")
    return state, Discovery(manager, deployment, local, journal, RouteManager("project"))


def test_discovery_binds_workload_tables_exact_compute_and_primary_allocation_without_writes(scope):
    state, discovery = scope
    result = discovery.observe()
    assert result["active_tables"] == ("workload-table",)
    assert result["allocations"] == {0: "allocation"}
    assert result["conversions"] == []
    assert result["policy"].select({}) == {"192.168.1.0/24": 0}
    assert result["infrastructure"]["gateways"]["0"]["compute_id"] == "compute"
    assert result["policy"].excluded("10.0.0.0/24")
    assert not discovery.journal.root.exists()
    assert state.calls


@pytest.mark.parametrize("failure", [None, "old-package", "config", "ha", "malformed"])
def test_workstation_admission_uses_installed_verifier_and_exact_configuration(
    scope, monkeypatch, failure
):
    import contextlib
    import io
    import shlex

    from nebius_vpngw import routing_semantics
    from nebius_vpngw.deploy import ordinary_handoff

    _state, discovery = scope
    instance = NS(hostname="gateway", instance_index=0, config_yaml="gateway: {}\n")
    discovery.deployment.iter_instance_configs = lambda: iter((instance,))
    monkeypatch.setattr(
        routing_semantics,
        "_configuration",
        lambda: (
            b"changed" if failure == "config" else instance.config_yaml.encode(),
            {"vm_ha": {}} if failure == "ha" else {},
        ),
    )
    calls = []

    def require():
        calls.append("verify")
        return "malformed" if failure == "malformed" else "a" * 64

    monkeypatch.setattr(routing_semantics, "require", require)
    if failure == "old-package":
        monkeypatch.delattr(routing_semantics, "require")

    def execute(command, *, timeout):
        assert timeout == 30
        output = io.StringIO()
        code = 0
        with contextlib.redirect_stdout(output):
            try:
                exec(shlex.split(command)[-1], {})
            except (AttributeError, RuntimeError):
                code = 1
        stdout = io.BytesIO(output.getvalue().encode())
        stdout.channel = NS(recv_exit_status=lambda: code)
        return None, stdout, None

    monkeypatch.setattr(
        ordinary_handoff,
        "_connection",
        lambda *args: contextlib.nullcontext(NS(exec_command=execute)),
    )
    if failure:
        with pytest.raises(RuntimeError, match="admission"):
            discovery.routing_admission()
    else:
        assert discovery.routing_admission() == {"gateway": "a" * 64}
    assert calls == (["verify"] if failure in (None, "malformed") else [])


@pytest.mark.parametrize("change", ["default", "shared"])
def test_default_or_shared_tables_require_reviewed_private_copy(scope, change):
    state, discovery = scope
    if change == "default":
        state.table.status.default = True
    else:
        state.subnets[0].status.route_table.id = "workload-table"
        state.table.status.assignment.subnets.append("gateway-subnet")
    result = discovery.observe()
    assert [item["subnet_id"] for item in result["conversions"]] == ["workload-subnet"]
    assert not discovery.journal.root.exists()


@pytest.mark.parametrize(
    "change",
    [
        "foreign-project",
        "foreign-network",
        "assignment",
        "allocation-owner",
        "allocation-address",
        "compute-state",
        "network-state",
        "subnet-state",
    ],
)
def test_ambiguous_authority_fails_closed_before_route_selection(scope, change):
    state, discovery = scope
    if change == "foreign-project":
        state.table.metadata.parent_id = "foreign"
    elif change == "foreign-network":
        state.table.spec.network_id = "foreign"
    elif change == "assignment":
        state.table.status.assignment.subnets = []
    elif change == "allocation-owner":
        state.allocation.status.assignment.network_interface.instance_id = "other"
    elif change == "allocation-address":
        state.allocation.status.details.allocated_cidr = "10.0.0.3/32"
    elif change == "compute-state":
        state.compute.status.state.name = "STOPPED"
    elif change == "network-state":
        state.network.status.state.name = "CREATING"
    else:
        state.subnets[1].status.state.name = "CREATING"
    with pytest.raises(RuntimeError):
        discovery.observe()
    assert not discovery.journal.root.exists()


def test_completed_historical_tables_are_read_only_for_terminal_receipt_verification(
    scope, monkeypatch
):
    _state, discovery = scope
    monkeypatch.setattr(
        discovery.journal,
        "transaction",
        lambda: {
            "phase": "complete",
            "intent": {"infrastructure": {"table_ids": ["retired-table"]}},
            "operations": {},
        },
    )
    assert discovery.observe()["active_tables"] == ("workload-table",)
    with pytest.raises(RuntimeError, match="approved project or VPC"):
        discovery.observe(completed=True)


@pytest.fixture
def implicit(scope, monkeypatch):
    """The scope fixture with no explicit network_id and by-name/list network reads."""

    import grpc
    from nebius.aio.service_error import RequestError, RequestStatusExtended

    state, discovery = scope
    del discovery.local["gateway_group"]["network_id"]
    not_found = RequestError(
        RequestStatusExtended(grpc.StatusCode.NOT_FOUND, "m", [], "request", "trace", [])
    )
    network = state.network
    network.metadata.name = "default-network"
    state.default = network
    state.networks = [network]
    state.gateway_subnet = state.subnets[0]
    state.implicit_calls = []
    state.list_error = None

    def read(label, outcome, request, **kwargs):
        assert 0 < kwargs["timeout"] <= 30
        state.implicit_calls.append((label, request, kwargs))
        if isinstance(outcome, BaseException):
            raise outcome
        return NS(wait=lambda: outcome)

    def network_client(sdk):
        return NS(
            get=lambda request, **kw: read("network.get", state.network, request, **kw),
            get_by_name=lambda request, **kw: read(
                "network.get_by_name",
                state.default if state.default is not None else not_found,
                request,
                **kw,
            ),
            list=lambda request, **kw: read(
                "network.list",
                state.list_error or NS(items=state.networks, next_page_token=""),
                request,
                **kw,
            ),
        )

    def subnet_client(sdk):
        return NS(
            get_by_name=lambda request, **kw: read(
                "subnet.get_by_name",
                state.gateway_subnet if state.gateway_subnet is not None else not_found,
                request,
                **kw,
            ),
            list=lambda request, **kw: read(
                "subnet.list", NS(items=state.subnets, next_page_token=""), request, **kw
            ),
        )

    monkeypatch.setattr(vpc, "NetworkServiceClient", network_client)
    monkeypatch.setattr(vpc, "SubnetServiceClient", subnet_client)
    return state, discovery


def test_implicit_discovery_selects_default_network_with_bounded_requests(implicit):
    state, discovery = implicit

    result = discovery.observe_infrastructure()

    assert result["infrastructure"]["network_id"] == "network"
    labels = [label for label, _request, _kwargs in state.implicit_calls]
    assert labels[:3] == ["network.get_by_name", "subnet.get_by_name", "network.get"]
    assert state.implicit_calls[0][1].name == "default-network"
    assert state.implicit_calls[1][1].name == "gateway-subnet"
    assert all(kwargs["timeout"] > 0 for _label, _request, kwargs in state.implicit_calls)


def test_implicit_discovery_rejects_multiple_networks_without_a_default(implicit):
    state, discovery = implicit
    state.default = None
    state.networks = [state.network, NS(metadata=NS(id="other", name="other", parent_id="project"))]

    with pytest.raises(RuntimeError, match="Ordinary route VPC discovery is ambiguous"):
        discovery.observe_infrastructure()

    assert [label for label, _r, _k in state.implicit_calls] == [
        "network.get_by_name",
        "network.list",
    ]


def test_implicit_discovery_rejects_no_networks(implicit):
    state, discovery = implicit
    state.default = None
    state.networks = []

    with pytest.raises(RuntimeError, match="Ordinary route VPC discovery is ambiguous"):
        discovery.observe_infrastructure()


@pytest.mark.parametrize("subnet_network_id", ["other-network", ""])
def test_implicit_discovery_rejects_a_gateway_subnet_in_another_vpc(implicit, subnet_network_id):
    state, discovery = implicit
    state.gateway_subnet = NS(
        metadata=state.subnets[0].metadata,
        spec=NS(network_id=subnet_network_id),
    )

    with pytest.raises(RuntimeError) as raised:
        discovery.observe_infrastructure()

    assert str(raised.value) == (
        "Gateway subnet is not in the discovered gateway VPC; "
        "set gateway_group.network_id explicitly"
    )
    assert "network.get" not in [label for label, _r, _k in state.implicit_calls]


def test_explicit_network_discovery_does_not_resolve_the_network(scope, monkeypatch):
    state, discovery = scope
    monkeypatch.setattr(
        "nebius_vpngw.deploy.ordinary_route_discovery.resolve_gateway_network",
        lambda *_a, **_k: pytest.fail("explicit network_id must skip the resolver"),
    )

    assert discovery.observe_infrastructure()["infrastructure"]["network_id"] == "network"


def test_implicit_discovery_list_failure_keeps_the_ordinary_route_context(implicit):
    state, discovery = implicit
    state.default = None
    state.list_error = RuntimeError("boom")

    with pytest.raises(NebiusPaginationError) as raised:
        discovery.observe_infrastructure()

    assert str(raised.value) == "Ordinary route resource inventory is unavailable"


_ORDINARY_FAILURES = [
    ("no-networks", None, "Ordinary route VPC discovery is ambiguous"),
    ("ambiguous", None, "Ordinary route VPC discovery is ambiguous"),
    (
        "gateway-subnet-inexact",
        None,
        "Gateway subnet discovery returned foreign identity",
    ),
    ("gateway-subnet-unavailable", None, "Gateway subnet discovery is unavailable"),
    (
        "gateway-subnet-elsewhere",
        None,
        "Gateway subnet is not in the discovered gateway VPC; "
        "set gateway_group.network_id explicitly",
    ),
    ("default-unavailable", "default-network", "Ordinary route VPC discovery is unavailable"),
    ("default-inexact", "default-network", "Ordinary route network identity changed"),
    ("missing-id", "default-network", "Ordinary route network identity changed"),
    ("missing-id", "only-network", "Ordinary route network identity changed"),
    ("foreign-project", "default-network", "Ordinary route network identity changed"),
    ("foreign-project", "only-network", "Ordinary route network identity changed"),
]


@pytest.mark.parametrize(
    ("reason", "source", "message"),
    _ORDINARY_FAILURES,
    ids=[f"{reason}-{source}" for reason, source, _message in _ORDINARY_FAILURES],
)
def test_implicit_discovery_maps_each_network_resolution_failure_to_its_message(
    implicit, monkeypatch, reason, source, message
):
    _state, discovery = implicit
    error = NetworkResolutionError(reason, source=source)

    def fail(*_args, **_kwargs):
        raise error

    monkeypatch.setattr(
        "nebius_vpngw.deploy.ordinary_route_discovery.resolve_gateway_network", fail
    )

    with pytest.raises(RuntimeError) as raised:
        discovery.observe_infrastructure()

    assert type(raised.value) is RuntimeError
    assert str(raised.value) == message
    assert raised.value.__cause__ is error


@pytest.mark.parametrize(
    "error",
    [
        NetworkResolutionError("explicit-unreadable"),
        NebiusPaginationError("Network inventory is unavailable"),
    ],
    ids=["unmapped-reason", "pagination"],
)
def test_implicit_discovery_does_not_remap_unexpected_resolver_failures(
    implicit, monkeypatch, error
):
    _state, discovery = implicit

    def fail(*_args, **_kwargs):
        raise error

    monkeypatch.setattr(
        "nebius_vpngw.deploy.ordinary_route_discovery.resolve_gateway_network", fail
    )

    with pytest.raises(type(error)) as raised:
        discovery.observe_infrastructure()

    assert raised.value is error


def test_implicit_discovery_asks_the_resolver_with_the_bounded_policy_and_its_list_context(
    implicit, monkeypatch
):
    from nebius_vpngw.deploy import ordinary_route_discovery as module
    from nebius_vpngw.deploy.vm_ha_cloud import vm_ha_request_kwargs

    _state, discovery = implicit
    seen = []
    real = module.resolve_gateway_network

    def spy(sdk, **kwargs):
        seen.append(kwargs)
        return real(sdk, **kwargs)

    monkeypatch.setattr(module, "resolve_gateway_network", spy)

    discovery.observe_infrastructure()

    (kwargs,) = seen
    assert kwargs["project_id"] == "project"
    assert kwargs["network_id"] is None
    assert kwargs["gateway_subnet_name"] == "gateway-subnet"
    assert kwargs["list_context"] == "Ordinary route resource"
    assert kwargs["policy"].request_kwargs is vm_ha_request_kwargs
