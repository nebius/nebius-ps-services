from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace as NS

import grpc
import pytest
from nebius.aio.service_error import RequestError, RequestStatusExtended
from nebius.api.nebius.common.v1 import ResourceMetadata
from nebius.api.nebius.compute import v1 as compute
from nebius.api.nebius.vpc import v1 as vpc
from tests import observed
from tests.observed import message_of
from tests.route_fixtures import simulated_route_status
from tests.sdk_boundary import cloud_client

from nebius_vpngw.deploy.ordinary_route_command import _observe_plan
from nebius_vpngw.deploy.ordinary_route_discovery import Discovery
from nebius_vpngw.deploy.ordinary_route_ownership import RouteJournal
from nebius_vpngw.deploy.route_manager import RouteManager
from nebius_vpngw.deploy.vm_manager import VMManager
from nebius_vpngw.nebius import observations
from nebius_vpngw.nebius import vpc as vpc_reads
from nebius_vpngw.nebius.errors import NebiusReadUnavailable, NetworkResolutionError
from nebius_vpngw.nebius.pagination import NebiusPaginationError
from nebius_vpngw.pair_readiness import checked


def _network(**fields):
    return observed.network_message(
        id="network",
        parent_id="project",
        name="network",
        default_route_table_id="default-table",
        **fields,
    )


@pytest.fixture
def scope(tmp_path, monkeypatch):
    def metadata(identifier, name=None):
        return ResourceMetadata(
            id=identifier, parent_id="project", name=name or identifier, resource_version=1
        )

    def subnet(identifier, cidr, table):
        return observed.subnet_message(
            id=identifier,
            parent_id="project",
            name=identifier,
            network_id="network",
            route_table_id=table,
            attached_route_table_id=table,
            status_cidrs=(cidr,),
        )

    gateway = subnet("gateway-subnet", "10.0.0.0/24", "gateway-table")
    workload = subnet("workload-subnet", "10.0.1.0/24", "workload-table")
    network = _network()
    table = observed.route_table_message(
        id="workload-table",
        parent_id="project",
        name="workload-table",
        network_id="network",
        subnet_ids=("workload-subnet",),
    )
    compute = observed.instance_message(
        id="compute",
        parent_id="project",
        name="compute",
        interfaces=(
            observed.nic(
                subnet_id="gateway-subnet", allocation_id="allocation", address="10.0.0.2/24"
            ),
        ),
    )
    allocation = observed.allocation_message(
        id="allocation",
        parent_id="project",
        name="allocation",
        family="ipv4_private",
        subnet_id="gateway-subnet",
        state="ASSIGNED",
        owner=("compute", "eth0"),
        details_subnet_id="gateway-subnet",
        allocated_cidr="10.0.0.2/32",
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
            list_by_network=lambda request, **kwargs: read(
                NS(
                    items=[s for s in state.subnets if s.spec.network_id == request.network_id],
                    next_page_token="",
                ),
                **kwargs,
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
        _get_client=cloud_client,
        inspect_ordinary_targets=lambda names: {name: ("compute", "transport") for name in names},
        get_ha_instance=lambda identifier: observations.instance(state.compute),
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


@pytest.mark.parametrize("second_page", [True, False], ids=["complete", "first-page-only"])
def test_mutating_route_discovery_reads_every_route_page(scope, monkeypatch, second_page):
    _state, discovery = scope
    desired_prefix = "192.168.1.0/24"
    requests = []

    def list_page(request, **kwargs):
        requests.append(request)
        if not request.page_token:
            identifier, destination = "route-1", "172.16.1.0/24"
            next_hop = vpc.NextHop(default_egress_gateway=True)
            next_token = "page-2" if second_page else ""
        else:
            assert request.page_token == "page-2"
            identifier, destination = "route-2", desired_prefix
            next_hop = vpc.NextHop(allocation=vpc.AllocationNextHop(id="allocation"))
            next_token = ""
        route = vpc.Route(
            metadata=ResourceMetadata(
                id=identifier, name=identifier, parent_id="workload-table", resource_version=1
            ),
            spec=vpc.RouteSpec(
                destination=vpc.DestinationMatch(cidr=destination),
                next_hop=next_hop,
            ),
        )
        return NS(wait=lambda: NS(items=[route], next_page_token=next_token))

    monkeypatch.setattr(vpc, "RouteServiceClient", lambda sdk: NS(list=list_page))

    plan, unknown = _observe_plan(discovery, discovery.observe(), defer_bgp=False)

    assert not unknown
    page_tokens = ["", "page-2"] if second_page else [""]
    assert [(request.parent_id, request.page_size, request.page_token) for request in requests] == [
        ("workload-table", 1000, token) for token in page_tokens
    ]
    creates = [
        record["request"]
        for record in plan["requests"].values()
        if record["type"] == "CreateRouteRequest"
    ]
    if second_page:
        assert not creates
        assert list(plan["coverage"].values()) == [
            {
                "table": "workload-table",
                "destination": desired_prefix,
                "allocation": "allocation",
                "kind": "external",
                "route": "route-2",
            }
        ]
    else:
        (create,) = creates
        assert create["metadata"]["parent_id"] == "workload-table"
        assert create["spec"]["destination"]["cidr"] == desired_prefix
        assert create["spec"]["next_hop"]["allocation"]["id"] == "allocation"


def test_route_next_hops_use_exact_configured_instance_lookups(scope, monkeypatch):
    state, discovery = scope
    manager = VMManager(project_id="project", region="region")
    monkeypatch.setattr(manager, "_get_client", cloud_client)
    discovery.manager = manager

    instances = tuple(NS(hostname=f"gateway-{index}", instance_index=index) for index in range(2))
    discovery.deployment.iter_instance_configs = lambda: iter(instances)
    instances_by_name = {}
    instances_by_id = {}
    allocations = {}
    for index, instance in enumerate(instances):
        vm = observed.instance_message(
            id=f"compute-{index}",
            parent_id="project",
            name=instance.hostname,
            interfaces=(
                observed.nic(
                    subnet_id="gateway-subnet",
                    allocation_id=f"allocation-{index}",
                    address=f"10.0.0.{index + 2}/24",
                    public_address=f"192.0.2.{index + 1}/32",
                ),
            ),
        )
        allocation = deepcopy(state.allocation)
        allocation.metadata.id = f"allocation-{index}"
        allocation.status.assignment.network_interface.instance_id = vm.metadata.id
        allocation.status.details.allocated_cidr = f"10.0.0.{index + 2}/32"
        instances_by_name[instance.hostname] = vm
        instances_by_id[vm.metadata.id] = vm
        allocations[allocation.metadata.id] = allocation

    name_requests = []
    id_requests = []

    def get_by_name(request):
        name_requests.append((request.parent_id, request.name))
        return NS(wait=lambda: instances_by_name[request.name])

    def get_instance(request, **kwargs):
        id_requests.append(request.id)
        return NS(wait=lambda: instances_by_id[request.id])

    def get_allocation(request, **kwargs):
        return NS(wait=lambda: allocations[request.id])

    monkeypatch.setattr(
        compute,
        "InstanceServiceClient",
        lambda sdk: NS(get_by_name=get_by_name, get=get_instance),
    )
    monkeypatch.setattr(vpc, "AllocationServiceClient", lambda sdk: NS(get=get_allocation))

    observation = discovery.observe()

    assert observation["allocations"] == {0: "allocation-0", 1: "allocation-1"}
    assert name_requests == [("project", "gateway-0"), ("project", "gateway-1")]
    assert id_requests == ["compute-0", "compute-1"]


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
        # A settled attachment: requested and attached table agree.
        state.subnets[0].spec.route_table_id = "workload-table"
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
        state.compute.status.state = compute.InstanceStatus.InstanceState.STOPPED
    elif change == "network-state":
        state.network.status.state = "CREATING"
    else:
        state.subnets[1].status.state = "CREATING"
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
            list_by_network=lambda request, **kw: read(
                "subnet.list_by_network",
                NS(
                    items=[s for s in state.subnets if s.spec.network_id == request.network_id],
                    next_page_token="",
                ),
                request,
                **kw,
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
    state.networks = [
        state.network,
        observed.network_message(id="other", name="other", parent_id="project"),
    ]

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
    state.gateway_subnet = observed.subnet_message(
        id="gateway-subnet",
        parent_id="project",
        name="gateway-subnet",
        network_id=subnet_network_id,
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
        "nebius_vpngw.nebius.vpc.resolve_gateway_network",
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

    monkeypatch.setattr("nebius_vpngw.nebius.vpc.resolve_gateway_network", fail)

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

    monkeypatch.setattr("nebius_vpngw.nebius.vpc.resolve_gateway_network", fail)

    with pytest.raises(type(error)) as raised:
        discovery.observe_infrastructure()

    assert raised.value is error


def test_implicit_discovery_asks_the_resolver_with_the_bounded_policy_and_its_list_context(
    implicit, monkeypatch
):
    from nebius_vpngw.deploy.vm_ha_cloud import vm_ha_request_kwargs

    _state, discovery = implicit
    seen = []
    real = vpc_reads.resolve_gateway_network

    def spy(sdk, **kwargs):
        seen.append(kwargs)
        return real(sdk, **kwargs)

    monkeypatch.setattr(vpc_reads, "resolve_gateway_network", spy)

    discovery.observe_infrastructure()

    (kwargs,) = seen
    assert kwargs["project_id"] == "project"
    assert kwargs["network_id"] is None
    assert kwargs["gateway_subnet_name"] == "gateway-subnet"
    assert kwargs["list_context"] == "Ordinary route resource"
    assert kwargs["policy"].request_kwargs is vm_ha_request_kwargs


def _foreign_subnet(table, *, requested=None):
    """A subnet of another project on the same VPC (the API lists it by network)."""

    return observed.subnet_message(
        id="foreign-subnet",
        parent_id="foreign",
        name="foreign",
        network_id="network",
        route_table_id=table if requested is None else requested,
        attached_route_table_id=table,
        status_cidrs=("10.0.9.0/24",),
    )


def test_a_subnet_of_another_project_on_a_shared_table_is_one_of_its_consumers(scope):
    """REQ-048: a table's expected consumers are every subnet on the VPC that uses it."""

    state, discovery = scope
    state.subnets.append(_foreign_subnet("workload-table"))
    state.table.status.assignment.subnets.append("foreign-subnet")

    result = discovery.observe()

    assert result["infrastructure"]["tables"]["workload-table"]["subnets"] == [
        "foreign-subnet",
        "workload-subnet",
    ]
    # Shared with a subnet it does not select: the runtime owner's rule converts.
    assert [item["subnet_id"] for item in result["conversions"]] == ["workload-subnet"]
    assert result["cross_project_subnets"] == ("foreign-subnet",)
    assert not discovery.journal.root.exists()


def test_a_shared_table_whose_assignment_omits_a_consumer_still_fails_closed(scope):
    state, discovery = scope
    state.subnets.append(_foreign_subnet("workload-table"))

    with pytest.raises(RuntimeError, match="^Route table assignment evidence is incomplete$"):
        discovery.observe()


@pytest.mark.parametrize(
    ("table", "requested"),
    [("foreign-table", None), ("foreign-table", "moving-table"), ("", "pending-table")],
    ids=["own-table", "disagreeing", "pending"],
)
def test_unadmitted_subnets_of_other_projects_never_change_the_infrastructure(
    scope, table, requested
):
    """A caller that admits none (the default) observes exactly as before stage 4b."""

    state, discovery = scope
    before = discovery.observe()
    state.subnets.append(_foreign_subnet(table, requested=requested))

    after = discovery.observe()

    assert after["infrastructure"] == before["infrastructure"]
    assert after["policy"].mapping() == before["policy"].mapping()
    assert list(after["subnet_resources"]) == ["gateway-subnet", "workload-subnet"]
    assert before["cross_project_subnets"] == ()
    assert after["cross_project_subnets"] == ("foreign-subnet",)


@pytest.mark.parametrize(
    ("index", "requested", "attached", "default"),
    [
        (1, "other-table", "workload-table", "default-table"),
        (1, "workload-table", "", "default-table"),
        (0, "workload-table", "gateway-table", "default-table"),
        (0, "other-table", "workload-table", "default-table"),
        (0, "workload-table", "", "default-table"),
        (0, "other-table", "", "workload-table"),
    ],
    ids=[
        "selected-disagreeing",
        "selected-pending",
        "unselected-disagreeing-requested-table-observed",
        "unselected-disagreeing-attached-table-observed",
        "unselected-pending-requested-table-observed",
        "unselected-pending-default-table-observed",
    ],
)
def test_an_unsettled_route_table_attachment_fails_closed(
    scope, index, requested, attached, default
):
    """D-b: an unsettled attachment that can involve an observed table is not evidence.

    A selected workload subnet always fails closed. An unselected gateway-project
    subnet does when the table it asks for, the table it is attached to, or (with
    nothing attached) the VPC default is one vpngw observes this tick; the
    observed table here is ``workload-table``.
    """

    state, discovery = scope
    state.network.status.default_route_table_id = default
    state.subnets[index].spec.route_table_id = requested
    state.subnets[index].status.route_table.id = attached

    with pytest.raises(RuntimeError) as raised:
        discovery.observe()

    assert type(raised.value) is RuntimeError
    assert str(raised.value) == "Route table assignment evidence is incomplete"
    assert raised.value.__context__ is None
    assert not discovery.journal.root.exists()


@pytest.mark.parametrize(
    ("requested", "attached"),
    [
        ("other-table", "gateway-table"),
        ("other-table", ""),
        ("", "gateway-table"),
    ],
    ids=["moving-between-unobserved-tables", "pending-onto-unobserved-table", "pending-detachment"],
)
def test_an_unsettled_attachment_between_unobserved_tables_does_not_fail_the_tick(
    scope, requested, attached
):
    """A subnet that cannot involve an observed table is no evidence about one (as at HEAD).

    The gateway subnet is unselected; ``gateway-table``, ``other-table`` and the
    VPC default (``default-table``) are all unobserved. HEAD computed
    ``status.route_table.id or default`` for it and compared that with each
    observed table, so the answer is unchanged. A pending DETACHMENT (spec
    cleared, status still the old explicit table) was always accepted.
    """

    state, discovery = scope
    before = discovery.observe()
    state.subnets[0].spec.route_table_id = requested
    state.subnets[0].status.route_table.id = attached

    after = discovery.observe()

    assert after["infrastructure"] == before["infrastructure"]
    assert after["active_tables"] == before["active_tables"] == ("workload-table",)


def test_a_subnet_with_no_route_table_and_no_vpc_default_keeps_its_outcomes(scope):
    state, discovery = scope
    state.network.status.default_route_table_id = ""
    state.subnets[0].spec.route_table_id = ""
    state.subnets[0].status.route_table.id = ""

    # An unselected subnet without any table is in no table's consumers.
    assert discovery.observe()["active_tables"] == ("workload-table",)

    state.subnets[1].spec.route_table_id = ""
    state.subnets[1].status.route_table.id = ""
    with pytest.raises(RuntimeError) as raised:
        discovery.observe()
    assert str(raised.value) == "Workload subnet has no exact current route table"


@pytest.mark.parametrize(
    "client", ["NetworkServiceClient", "PoolServiceClient", "RouteTableServiceClient"]
)
def test_failed_single_read_is_not_retried_by_pair_readiness(scope, monkeypatch, client):
    """A failed exact read must bypass the readiness retry loop."""
    state, discovery = scope
    error = RequestError(
        RequestStatusExtended(grpc.StatusCode.UNAVAILABLE, "m", [], "request", "trace", [])
    )
    if client == "PoolServiceClient":
        # Give the network one private pool so the pool read is reached.
        state.network = _network(pool_ids=("pool",))

    def unavailable(request, **kwargs):
        raise error

    monkeypatch.setattr(vpc, client, lambda sdk: NS(get=unavailable))

    with pytest.raises(NebiusReadUnavailable) as raised:
        checked("pair-cloud", "cloud-observation-unavailable", discovery.observe)

    assert raised.value.__cause__ is error


@pytest.mark.parametrize(
    ("client", "message"),
    [
        ("NetworkServiceClient", "Ordinary route network identity changed"),
        ("RouteTableServiceClient", "Route table inventory crossed approved project or VPC"),
    ],
)
def test_a_read_returning_another_object_keeps_its_message(scope, monkeypatch, client, message):
    state, discovery = scope
    other = (
        observed.network_message(id="other", parent_id="project")
        if client == "NetworkServiceClient"
        else observed.route_table_message(id="other", parent_id="project")
    )
    monkeypatch.setattr(
        vpc, client, lambda sdk: NS(get=lambda request, **kwargs: NS(wait=lambda: other))
    )

    with pytest.raises(RuntimeError) as raised:
        discovery.observe()

    assert type(raised.value) is RuntimeError
    assert str(raised.value) == message
    assert raised.value.__context__ is None


@pytest.mark.parametrize("listing", ["subnet-on-another-network", "route-of-another-table"])
def test_a_malformed_listing_is_an_unavailable_inventory(scope, monkeypatch, listing):
    from nebius_vpngw.nebius.errors import NebiusIdentityError

    state, discovery = scope
    stray = (
        observed.subnet_message(id="stray", parent_id="other-table", network_id="other-network")
        if listing == "subnet-on-another-network"
        else observed.route_message(id="stray", parent_id="other-table")
    )
    page = NS(wait=lambda: NS(items=[stray], next_page_token=""))
    if listing == "subnet-on-another-network":
        monkeypatch.setattr(
            vpc, "SubnetServiceClient", lambda sdk: NS(list_by_network=lambda r, **kw: page)
        )
    else:
        monkeypatch.setattr(vpc, "RouteServiceClient", lambda sdk: NS(list=lambda r, **kw: page))

    with pytest.raises(NebiusPaginationError) as raised:
        discovery.observe()

    assert str(raised.value) == "Ordinary route resource inventory is unavailable"
    assert isinstance(raised.value.__cause__, NebiusIdentityError)


# --- Stage 4a-i: one route table per managed subnet (E2, E3, E4) ------------------
#
# These use the real-SDK cloud of the infrastructure identity test: subnets
# wl-1 (table-wl1, with a peer route and default egress), wl-2 (inherits the
# VPC default table-default), wl-3 (table-wl3), gateway gw-subnet (table-gw).


def _stage4a(monkeypatch, change=None):
    from tests.unit.test_ordinary_route_infrastructure_identity import _cloud, _install

    cloud = _cloud()
    if change is not None:
        change(cloud)
    _install(cloud, monkeypatch.setattr)
    return cloud


def _stage4a_discovery(
    cloud, prefixes, *, isolate_tables, journal=None, admitted_foreign=frozenset()
):
    from tests.unit.test_ordinary_route_infrastructure_identity import (
        PROJECT,
        _Journal,
        _local,
    )

    manager = NS(
        project_id=PROJECT,
        _get_client=cloud_client,
        inspect_ordinary_targets=lambda names: {n: ("compute-1", "transport") for n in names},
        get_ha_instance=lambda _identifier: cloud.compute,
    )
    deployment = NS(
        gateway_group=NS(name="gateway"),
        iter_instance_configs=lambda: iter([NS(hostname="gateway-0", instance_index=0)]),
    )
    local = _local(prefixes)
    if admitted_foreign is None:
        local.update(tenant_id="tenant-a", region_id="eu-north1")
        local["gateway_group"]["additional_workload_project_ids"] = ["project-b"]
    return Discovery(
        manager,
        deployment,
        local,
        journal or _Journal(),
        RouteManager(PROJECT),
        isolate_tables=isolate_tables,
        admitted_foreign=admitted_foreign,
    )


def _share_wl1_with_wl3(cloud):
    shared = next(subnet for subnet in cloud.subnets if subnet.metadata.id == "wl-3")
    shared.spec.route_table_id = "table-wl1"
    shared.status.route_table = vpc.SubnetAssociatedRouteTable(id="table-wl1")
    cloud.tables["table-wl1"].status.assignment.subnets = ["wl-1", "wl-3"]


def _redistributed(identifier, table, cidr):
    from tests.unit.test_ordinary_route_infrastructure_identity import _metadata

    return vpc.Route(
        metadata=_metadata(identifier, table),
        spec=vpc.RouteSpec(
            destination=vpc.DestinationMatch(cidr=cidr),
            next_hop=vpc.NextHop(default_egress_gateway=True),
        ),
        status=simulated_route_status("redistributed"),
    )


def test_selected_subnets_sharing_a_custom_table_each_get_a_copy_on_the_workstation(monkeypatch):
    cloud = _stage4a(monkeypatch, _share_wl1_with_wl3)
    prefixes = ("10.0.1.0/24", "10.0.3.0/24")

    workstation = _stage4a_discovery(cloud, prefixes, isolate_tables=True).observe()
    runtime_rule = _stage4a_discovery(cloud, prefixes, isolate_tables=False).observe()

    assert [item["subnet_id"] for item in workstation["conversions"]] == ["wl-1", "wl-3"]
    assert {key: value["source"] for key, value in workstation["conversion_requests"].items()} == {
        "wl-1": "table-wl1",
        "wl-3": "table-wl1",
    }
    for conversion in workstation["conversion_requests"].values():
        assert set(conversion["routes"]) == {"route-1", "route-egress-1"}
    # Before stage 4a a custom table shared only by selected subnets was used
    # as is; the runtime owner keeps that rule.
    assert runtime_rule["conversions"] == [] and runtime_rule["conversion_requests"] == {}
    # The rule never changes the persisted infrastructure.
    assert workstation["infrastructure"] == runtime_rule["infrastructure"]


def test_agent_runtime_discovery_keeps_reconciling_a_pre_4a_shared_table(monkeypatch):
    from nebius.api.nebius.compute import v1 as compute
    from tests.unit.test_ordinary_route_infrastructure_identity import PROJECT, _Journal, _local

    from nebius_vpngw.agent.ordinary_cloud_routes import RuntimeDiscovery

    cloud = _stage4a(monkeypatch, _share_wl1_with_wl3)
    prefixes = ("10.0.1.0/24", "10.0.3.0/24")
    bound = _stage4a_discovery(cloud, prefixes, isolate_tables=False).observe()
    value = {
        "project": PROJECT,
        "node": "gateway-0",
        "gateway_subnet_name": "vpngw-subnet",
        "infrastructure": bound["infrastructure"],
        "policy": bound["policy"].mapping(),
    }
    monkeypatch.setattr(
        compute,
        "InstanceServiceClient",
        lambda _sdk: NS(get=lambda _request, **_kwargs: NS(wait=lambda: message_of(cloud.compute))),
    )
    discovery = RuntimeDiscovery(cloud_client(), value, _local(prefixes), _Journal())

    assert discovery.isolate_tables is False
    for _tick in range(2):
        observed = discovery.observe()  # Never "infrastructure or policy changed".
        assert observed["conversions"] == [] and observed["conversion_requests"] == {}
        assert observed["infrastructure"] == value["infrastructure"]


def test_an_already_isolated_custom_table_is_used_in_place(monkeypatch):
    # table-wl1 and table-wl3 are custom tables with one consumer each,
    # whatever they are called (e.g. precreated by Terraform).
    cloud = _stage4a(monkeypatch)

    result = _stage4a_discovery(
        cloud, ("10.0.1.0/24", "10.0.3.0/24"), isolate_tables=True
    ).observe()

    assert result["active_tables"] == ("table-wl1", "table-wl3")
    assert result["conversions"] == [] and result["conversion_requests"] == {}


def test_a_table_shared_with_an_unselected_subnet_converts_only_the_selected_one(monkeypatch):
    cloud = _stage4a(monkeypatch, _share_wl1_with_wl3)

    result = _stage4a_discovery(cloud, ("10.0.1.0/24",), isolate_tables=True).observe()

    assert [item["subnet_id"] for item in result["conversions"]] == ["wl-1"]
    assert list(result["conversion_requests"]) == ["wl-1"]


def _covered_default_table(cloud):
    from tests.unit.test_ordinary_route_infrastructure_identity import _route

    # Both static destinations already route to this gateway: no route delta.
    cloud.routes["table-default"] += [
        _route("covered-1", "table-default", "192.168.1.0/24", allocation="alloc-gw"),
        _route("covered-50", "table-default", "192.168.50.0/24", allocation="alloc-gw"),
    ]


@pytest.mark.usefixtures("workload_iam")
def test_static_policy_on_the_inherited_default_table_without_route_deltas_converts(monkeypatch):
    from nebius_vpngw.deploy import ordinary_route_command
    from nebius_vpngw.deploy.ordinary_route_conversion import table_label

    cloud = _stage4a(monkeypatch, _covered_default_table)
    discovery = _stage4a_discovery(
        cloud, ("10.0.2.0/24",), isolate_tables=True, admitted_foreign=None
    )
    plan, unknown = ordinary_route_command._observe_plan(
        discovery, discovery.observe(), defer_bgp=False
    )

    assert not unknown
    assert list(plan["conversions"]) == ["wl-2"]
    kinds = sorted(record["type"] for record in plan["requests"].values())
    assert kinds == [
        "CreateRouteRequest",
        "CreateRouteRequest",
        "CreateRouteRequest",
        "CreateRouteTableRequest",
        "UpdateSubnetRequest",
    ]
    # Every request is the private copy: no route delta on the source table.
    assert all(
        record.get("table_source") == "wl-2" or key == table_label("wl-2")
        for key, record in plan["requests"].items()
    )

    # ``prepare`` (the reviewed apply) therefore requires the route command.
    cloud_manager = discovery.manager
    cloud_manager.auth_token = None
    discovery.deployment.vm_ha = None
    monkeypatch.setattr(
        ordinary_route_command,
        "RouteManager",
        lambda project, **_kwargs: RouteManager(project),
    )
    prepared = ordinary_route_command.prepare(
        cloud_manager,
        discovery.deployment,
        discovery.local,
        ssh_policy=None,
        runtime_changes=False,
        journal=discovery.journal,
    )
    assert prepared.required
    assert prepared.discovery.isolate_tables is True
    assert list(prepared.intent["conversions"]) == ["wl-2"]
    assert any(
        line.startswith("copy route table table-default to a new private table")
        for line in prepared.review_lines()
    )


def test_a_redistributed_route_is_never_part_of_the_copy_inventory(monkeypatch):
    def change(cloud):
        _share_wl1_with_wl3(cloud)
        cloud.routes["table-wl1"].append(_redistributed("route-bgp", "table-wl1", "10.200.0.0/16"))

    cloud = _stage4a(monkeypatch, change)

    result = _stage4a_discovery(
        cloud, ("10.0.1.0/24", "10.0.3.0/24"), isolate_tables=True
    ).observe()

    # Still observed as table content (route observation is unchanged) ...
    assert "route-bgp" in {route.id for route in result["routes"]["table-wl1"]}
    # ... but never copied: the platform adds it to the new table on its own.
    for conversion in result["conversion_requests"].values():
        assert set(conversion["routes"]) == {"route-1", "route-egress-1"}


# --- Stage 4b: workload subnets of other projects (REQ-048) ---------------------------


FOREIGN_PROJECT = "project-b"


def _foreign_workload(
    cloud, *, table="", name="foreign-workload", cidr="10.0.7.0/24", identifier="foreign-1"
):
    """A subnet of another project attached to the gateway's VPC."""
    from tests.unit.test_ordinary_route_infrastructure_identity import _subnet

    cloud.subnets.append(_subnet(identifier, cidr, name, table=table, project=FOREIGN_PROJECT))
    cloud.tables[table or "table-default"].status.assignment.subnets.append(identifier)


def _targets(observation):
    return {
        item["subnet_id"]: item["table_id"] for item in observation["infrastructure"]["targets"]
    }


@pytest.mark.usefixtures("workload_iam")
def test_an_admitted_subnet_of_another_project_is_selected_and_converted(monkeypatch):
    cloud = _stage4a(monkeypatch, _foreign_workload)
    prefixes = ("10.0.1.0/24", "10.0.7.0/25")

    result = _stage4a_discovery(
        cloud, prefixes, isolate_tables=True, admitted_foreign=None
    ).observe()

    assert _targets(result) == {"wl-1": "table-wl1", "foreign-1": "table-default"}
    # The VPC default table is never a managed subnet's table: a private copy.
    assert [item["subnet_id"] for item in result["conversions"]] == ["foreign-1"]
    record = result["conversion_requests"]["foreign-1"]["subnets"]["foreign-1"]
    # The attachment updates the subnet in its own project.
    assert record["type"] == "UpdateSubnetRequest"
    assert record["request"]["metadata"]["parent_id"] == FOREIGN_PROJECT
    assert result["subnet_resources"]["foreign-1"].parent_id == FOREIGN_PROJECT
    # A selected subnet's own CIDR is excluded like a gateway-project subnet's.
    assert "10.0.7.0/24" in result["policy"].excluded_prefixes
    assert result["cross_project_subnets"] == ("foreign-1",)


@pytest.mark.usefixtures("workload_iam")
def test_the_runtime_owner_selects_only_subnets_of_other_projects_its_binding_names(
    monkeypatch,
):
    from nebius_vpngw.deploy.ordinary_route_discovery import bound_subnets

    cloud = _stage4a(monkeypatch, _foreign_workload)
    prefixes = ("10.0.1.0/24", "10.0.7.0/25")
    # What a stage-4b workstation publishes: the runtime owner's rule.
    published = _stage4a_discovery(
        cloud, prefixes, isolate_tables=False, admitted_foreign=None
    ).observe()

    bound = _stage4a_discovery(
        cloud,
        prefixes,
        isolate_tables=False,
        admitted_foreign=bound_subnets(published["infrastructure"]),
    ).observe()
    before_4b = _stage4a_discovery(cloud, prefixes, isolate_tables=False).observe()

    assert bound_subnets(published["infrastructure"]) == {"wl-1", "foreign-1"}
    assert bound["infrastructure"] == published["infrastructure"]
    assert bound["policy"].mapping() == published["policy"].mapping()
    # A binding published before stage 4b names none: nothing of another
    # project is selected, so it keeps matching.
    assert _targets(before_4b) == {"wl-1": "table-wl1"}
    assert "10.0.7.0/24" not in before_4b["policy"].excluded_prefixes


@pytest.mark.parametrize("published", ["before-4b", "stage-4b"])
def test_agent_runtime_discovery_reproduces_its_binding_on_a_shared_vpc(
    monkeypatch, published, workload_iam
):
    """The agent admits only what its binding names, so either binding keeps reconciling."""
    from nebius.api.nebius.compute import v1 as compute
    from tests.unit.test_ordinary_route_infrastructure_identity import PROJECT, _Journal, _local

    from nebius_vpngw.agent.ordinary_cloud_routes import RuntimeDiscovery

    def change(cloud):
        # Another project's subnet on its own gateway-project table.
        cloud.tables["table-foreign"] = _table_for([])
        _foreign_workload(cloud, table="table-foreign")

    cloud = _stage4a(monkeypatch, change)
    prefixes = ("10.0.1.0/24", "10.0.7.0/25")
    parents, calls = workload_iam
    parents.update({PROJECT: "tenant-a", FOREIGN_PROJECT: "tenant-a"})
    bound = _stage4a_discovery(
        cloud,
        prefixes,
        isolate_tables=False,
        admitted_foreign=None if published == "stage-4b" else frozenset(),
    ).observe()
    value = {
        "project": PROJECT,
        "node": "gateway-0",
        "gateway_subnet_name": "vpngw-subnet",
        "infrastructure": bound["infrastructure"],
        "policy": bound["policy"].mapping(),
    }
    monkeypatch.setattr(
        compute,
        "InstanceServiceClient",
        lambda _sdk: NS(get=lambda _request, **_kwargs: NS(wait=lambda: message_of(cloud.compute))),
    )
    discovery = RuntimeDiscovery(cloud_client(), value, _local(prefixes), _Journal())

    parents.clear()
    calls.clear()
    observed = discovery.observe()
    assert calls == []

    assert observed["infrastructure"] == value["infrastructure"]
    expected = {"wl-1": "table-wl1"}
    if published == "stage-4b":
        expected["foreign-1"] = "table-foreign"
    assert _targets(observed) == expected


def _table_for(assigned):
    from tests.unit.test_ordinary_route_infrastructure_identity import _table

    return _table("table-foreign", assigned)


@pytest.mark.usefixtures("workload_iam")
def test_a_selected_subnet_on_a_route_table_of_another_project_is_refused(monkeypatch):
    from tests.unit.test_ordinary_route_infrastructure_identity import _table

    from nebius_vpngw.deploy.apply_diagnostics import Failure, first_failure
    from nebius_vpngw.deploy.recovery import CAUSES, ForeignRouteTable

    def change(cloud):
        cloud.tables["table-foreign"] = _table("table-foreign", [])
        cloud.tables["table-foreign"].metadata.parent_id = FOREIGN_PROJECT
        _foreign_workload(cloud, table="table-foreign")

    cloud = _stage4a(monkeypatch, change)
    prefixes = ("10.0.1.0/24", "10.0.7.0/25")

    with pytest.raises(ForeignRouteTable) as raised:
        _stage4a_discovery(cloud, prefixes, isolate_tables=True, admitted_foreign=None).observe()

    assert first_failure(raised.value) == Failure("planning", "foreign-route-table")
    assert "foreign-route-table" in CAUSES
    # Unselected, the table is never read: an unadmitted subnet changes nothing.
    assert _targets(_stage4a_discovery(cloud, prefixes, isolate_tables=True).observe()) == {
        "wl-1": "table-wl1"
    }


@pytest.mark.usefixtures("workload_iam")
def test_a_subnet_of_another_project_named_like_the_gateway_subnet_is_a_workload(monkeypatch):
    cloud = _stage4a(monkeypatch, lambda cloud: _foreign_workload(cloud, name="vpngw-subnet"))
    # Both CIDRs are covered; only the gateway project's gateway subnet is skipped.
    prefixes = ("10.0.0.0/24", "10.0.7.0/25")

    result = _stage4a_discovery(
        cloud, prefixes, isolate_tables=True, admitted_foreign=None
    ).observe()

    assert _targets(result) == {"foreign-1": "table-default"}


@pytest.mark.usefixtures("workload_iam")
def test_the_gateway_nic_on_a_subnet_of_another_project_is_refused(monkeypatch):
    cloud = _stage4a(monkeypatch, _foreign_workload)
    cloud.compute = replace(
        cloud.compute, interfaces=(replace(cloud.compute.interfaces[0], subnet_id="foreign-1"),)
    )
    prefixes = ("10.0.1.0/24", "10.0.7.0/25")

    with pytest.raises(RuntimeError, match="^Ordinary route gateway NIC crossed the selected VPC$"):
        _stage4a_discovery(cloud, prefixes, isolate_tables=True, admitted_foreign=None).observe()


@pytest.mark.usefixtures("workload_iam")
def test_only_admitted_subnets_carve_an_inheriting_candidate(monkeypatch):
    """A binding reproduces whatever subnets of other projects are attached later.

    wl-4 inherits the network pools; its status CIDR overlaps the configured
    prefix only inside another project's explicit subnet. The workstation
    admits that subnet, which carves wl-4 out; the runtime owner of the
    resulting binding admits it too. A binding frozen before stage 4b admits
    none, so wl-4 stays selected exactly as it was then.
    """
    cloud = _stage4a(monkeypatch, lambda cloud: _foreign_workload(cloud, cidr="10.0.4.0/25"))
    prefixes = ("10.0.4.0/25",)

    workstation = _stage4a_discovery(
        cloud, prefixes, isolate_tables=False, admitted_foreign=None
    ).observe()
    runtime = _stage4a_discovery(
        cloud, prefixes, isolate_tables=False, admitted_foreign=frozenset({"foreign-1"})
    ).observe()
    before_4b = _stage4a_discovery(cloud, prefixes, isolate_tables=False).observe()

    assert _targets(workstation) == {"foreign-1": "table-default"}
    assert runtime["infrastructure"] == workstation["infrastructure"]
    assert set(_targets(before_4b)) == {"wl-4"}


@pytest.mark.usefixtures("workload_iam")
def test_a_later_subnet_of_another_project_never_carves_a_bound_candidate(monkeypatch):
    """An unadmitted explicit subnet inside an inheriting candidate changes nothing."""
    from nebius_vpngw.deploy.ordinary_route_discovery import bound_subnets

    prefixes = ("10.0.4.0/25",)
    bound = _stage4a_discovery(
        _stage4a(monkeypatch), prefixes, isolate_tables=False, admitted_foreign=None
    ).observe()
    assert set(_targets(bound)) == {"wl-4"}

    cloud = _stage4a(monkeypatch, lambda cloud: _foreign_workload(cloud, cidr="10.0.4.0/25"))
    runtime = _stage4a_discovery(
        cloud,
        prefixes,
        isolate_tables=False,
        admitted_foreign=bound_subnets(bound["infrastructure"]),
    ).observe()

    assert runtime["infrastructure"] == bound["infrastructure"]


def _capability_probe(monkeypatch, *, output=b"", code=0, features=None):
    """Fake the SSH capability probe; return the commands it ran."""
    import contextlib
    import io
    import json

    from nebius_vpngw.deploy import ordinary_handoff

    if features is not None:
        output = json.dumps(
            {"features": features, "schema": "nebius-vpngw.agent-capabilities.v1"}
        ).encode()
    commands = []

    def execute(command, *, timeout):
        assert timeout == 30
        commands.append(command)
        stdout = io.BytesIO(output)
        stdout.channel = NS(recv_exit_status=lambda: code)
        return None, stdout, None

    monkeypatch.setattr(
        ordinary_handoff,
        "_connection",
        lambda *args: contextlib.nullcontext(NS(exec_command=execute)),
    )
    return commands


def test_the_cross_project_gate_contacts_no_gateway_without_subnets_of_other_projects(
    monkeypatch,
):
    cloud = _stage4a(monkeypatch)
    discovery = _stage4a_discovery(cloud, ("10.0.1.0/24",), isolate_tables=True)
    commands = _capability_probe(monkeypatch, code=1)

    discovery.require_cross_project_agents(())

    assert commands == []


def test_the_cross_project_gate_admits_capable_gateways_once_per_command(monkeypatch):
    from nebius_vpngw.nebius.vpc import CROSS_PROJECT_WORKLOAD_SUBNETS_CAPABILITY

    cloud = _stage4a(monkeypatch)
    discovery = _stage4a_discovery(cloud, ("10.0.1.0/24",), isolate_tables=True)
    commands = _capability_probe(
        monkeypatch, features=["ordinary-apply-v1", CROSS_PROJECT_WORKLOAD_SUBNETS_CAPABILITY]
    )

    discovery.require_cross_project_agents(("foreign-1",))
    discovery.require_cross_project_agents(("foreign-1",))

    assert commands == [
        "sudo -n /usr/bin/python3 -B -m nebius_vpngw.agent.main --agent-capabilities"
    ]


@pytest.mark.parametrize(
    ("probe"),
    [
        {"features": ["ordinary-apply-v1"]},
        {"output": b"usage: nebius-vpngw-agent", "code": 2},
        {"output": b"not json"},
        {"output": b'{"features": "cross-project-workload-subnets-v1"}'},
    ],
    ids=["capability-missing", "exit-status", "malformed", "wrong-schema"],
)
def test_the_cross_project_gate_refuses_an_older_gateway_before_any_effect(monkeypatch, probe):
    from nebius_vpngw.deploy.apply_diagnostics import Failure, first_failure
    from nebius_vpngw.deploy.recovery import CAUSES, CrossProjectAgentRequired

    cloud = _stage4a(monkeypatch)
    discovery = _stage4a_discovery(cloud, ("10.0.1.0/24",), isolate_tables=True)
    _capability_probe(monkeypatch, **probe)

    with pytest.raises(CrossProjectAgentRequired) as raised:
        discovery.require_cross_project_agents(("foreign-1",))

    assert first_failure(raised.value) == Failure(
        "ordinary-route-execute", "cross-project-agent-required"
    )
    assert "cross-project-agent-required" in CAUSES
    assert not discovery.journal.transaction()


def test_the_agent_advertises_the_cross_project_capability(monkeypatch, capsys):
    import json
    import sys

    from nebius_vpngw.agent import main as agent_main
    from nebius_vpngw.nebius.vpc import CROSS_PROJECT_WORKLOAD_SUBNETS_CAPABILITY

    monkeypatch.setattr(sys, "argv", ["nebius-vpngw-agent", "--agent-capabilities"])
    agent_main.main()

    assert (
        CROSS_PROJECT_WORKLOAD_SUBNETS_CAPABILITY in json.loads(capsys.readouterr().out)["features"]
    )


def test_cross_project_agent_is_not_necessarily_detached_route_capable(monkeypatch):
    from nebius_vpngw.deploy.recovery import DetachedRouteAgentRequired
    from nebius_vpngw.nebius.vpc import (
        CROSS_PROJECT_WORKLOAD_SUBNETS_CAPABILITY,
        DETACHED_ROUTE_RECEIPTS_CAPABILITY,
    )

    discovery = _stage4a_discovery(_stage4a(monkeypatch), ("10.0.1.0/24",), isolate_tables=True)
    _capability_probe(monkeypatch, features=[CROSS_PROJECT_WORKLOAD_SUBNETS_CAPABILITY])
    discovery.require_cross_project_agents(("foreign",))
    with pytest.raises(DetachedRouteAgentRequired, match="upgrade"):
        discovery.require_detached_agent()
    commands = _capability_probe(monkeypatch, features=[DETACHED_ROUTE_RECEIPTS_CAPABILITY])
    discovery.require_detached_agent()
    discovery.require_detached_agent()
    assert len(commands) == 1
