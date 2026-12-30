from copy import deepcopy
from types import SimpleNamespace as NS
from typing import Any

import pytest
from grpc import StatusCode
from nebius.aio.service_error import RequestError
from nebius.api.nebius.common import v1 as common
from nebius.api.nebius.vpc import v1 as vpc
from tests.route_fixtures import simulated_route_is_redistributed, simulated_route_status
from tests.sdk_boundary import cloud_client
from tests.unit.test_ordinary_route_plan import listed_operations

from nebius_vpngw.deploy.ordinary_route_conversion import convert, copy_inventory, copy_name
from nebius_vpngw.deploy.ordinary_route_execute import execute
from nebius_vpngw.deploy.ordinary_route_ownership import RouteJournal
from nebius_vpngw.deploy.ordinary_route_plan import inspect, request_record
from nebius_vpngw.deploy.ordinary_route_policy import Connection, Policy
from nebius_vpngw.nebius import observations
from nebius_vpngw.nebius.errors import SubmissionUncertain
from nebius_vpngw.nebius.mutations import clone_nebius_sdk_message as clone
from nebius_vpngw.nebius.mutations import message_digest
from nebius_vpngw.nebius.observations import ObservedRoute
from nebius_vpngw.nebius.prepared import PreparedRequest


def _routes(items: Any) -> tuple[ObservedRoute, ...]:
    """The route observations ordinary discovery lists for these generated reads."""
    return tuple(observations.route(route, retain_source=True) for route in items)


def _seen(subnets):
    return {
        name: observations.subnet(subnet, retain_source=True) for name, subnet in subnets.items()
    }


@pytest.fixture
def copying(tmp_path, monkeypatch, request):
    def meta(identifier, parent="project", name=None, labels=None):
        return common.ResourceMetadata(
            id=identifier,
            parent_id=parent,
            name=name or identifier,
            labels=labels or {},
            resource_version=1,
        )

    source = vpc.RouteTable(metadata=meta("source"), spec=vpc.RouteTableSpec(network_id="network"))
    subnets = {
        name: vpc.Subnet(
            metadata=meta(name), spec=vpc.SubnetSpec(network_id="network", route_table_id="source")
        )
        for name in ("selected", "unrelated")
    }
    foreign = vpc.Route(
        metadata=meta("foreign", "source", "vpngw-customer-route", {"customer": "keep"}),
        spec=vpc.RouteSpec(
            destination=vpc.DestinationMatch(cidr="172.16.0.0/16"),
            next_hop=vpc.NextHop(allocation=vpc.AllocationNextHop(id="customer-next-hop")),
        ),
    )
    if getattr(request, "param", None) == "default-egress":
        foreign.spec.destination.cidr = "0.0.0.0/0"
        foreign.spec.next_hop = vpc.NextHop(default_egress_gateway=True)
    if getattr(request, "param", None) == "opaque":
        subnets["selected"].metadata.__pb2_message__.MergeFromString(b"\xf8\x07\x01")
        subnets["selected"].spec.__pb2_message__.MergeFromString(b"\xf8\x07\x02")
        foreign.spec.__pb2_message__.MergeFromString(b"\xf8\x07\x03")
    if getattr(request, "param", None) in {"region", "implicit-region"}:
        # ResourceMetadata.region is field 9 on the wire and unknown to SDK 0.3.101.
        subnets["selected"].metadata.__pb2_message__.MergeFromString(b"\x4a\x0bus-central1")
    if getattr(request, "param", None) == "implicit-region":
        subnets["selected"].spec.__pb2_message__.ClearField("route_table_id")
    routes = {"foreign": foreign}
    if getattr(request, "param", None) == "redistributed":
        # The VPC adds a redistributed route to every table of the network.
        routes["platform"] = vpc.Route(
            metadata=meta("platform", "source", "platform-redistributed"),
            spec=vpc.RouteSpec(
                destination=vpc.DestinationMatch(cidr="10.200.0.0/16"),
                next_hop=vpc.NextHop(default_egress_gateway=True),
            ),
            status=simulated_route_status("redistributed"),
        )
    state = NS(
        tables={"source": source},
        subnets=subnets,
        routes=routes,
        operations={},
        effects=[],
        submissions=[],
        subnet_polls=[],
        wait_on_subnet=None,
        lose=None,
        before=None,
    )
    journal = RouteJournal("project", "gateway", root=tmp_path / "routes")
    policy = Policy(
        (Connection("static", "static", 0, (), ("192.168.1.0/24",), 1),), ("10.0.0.0/16",)
    )

    def effective_table(subnet):
        return subnet.spec.route_table_id or "source"

    def subnet_read(name):
        subnet = clone(state.subnets[name])
        subnet.status.route_table.id = effective_table(subnet)
        subnet.status.route_table.default = not subnet.spec.route_table_id
        return subnet

    targets = tuple(subnets) if getattr(request, "param", None) == "pair" else ("selected",)

    def observe(*, completed=False):
        transaction = journal.transaction()
        table_ids = {effective_table(state.subnets[name]) for name in targets} | {
            item["snapshot"]["parent_id"] for item in journal.inventory().values()
        }
        if transaction and (transaction["phase"] != "complete" or completed):
            table_ids.update(transaction["intent"]["infrastructure"]["table_ids"])
            table_ids.update(
                item["resource_id"]
                for item in transaction["operations"].values()
                if item["request_type"] == "CreateRouteTableRequest" and item["status"] == "settled"
            )
        routes = {}
        for identifier in table_ids:
            rows = []
            for route in state.routes.values():
                if route.metadata.parent_id == identifier:
                    rows.append(observations.route(route, retain_source=True))
            routes[identifier] = tuple(rows)
        return {
            "infrastructure": {
                "project": "project",
                "network_id": "network",
                "table_ids": sorted(table_ids),
                "tables": {
                    identifier: {
                        "spec_sha256": message_digest(state.tables[identifier].spec),
                        "default": identifier == "source",
                        "subnets": sorted(
                            name
                            for name, subnet in state.subnets.items()
                            if effective_table(subnet) == identifier
                        ),
                    }
                    for identifier in table_ids
                },
                "targets": [
                    {
                        "subnet_id": name,
                        "table_id": effective_table(state.subnets[name]),
                        "spec_sha256": message_digest(state.subnets[name].spec),
                    }
                    for name in targets
                ],
                "gateways": {"0": {"compute_id": "compute", "allocation_id": "allocation"}},
            },
            "allocations": {0: "allocation"},
            "routes": routes,
            "table_resources": {
                identifier: observations.route_table(state.tables[identifier])
                for identifier in table_ids
            },
            "subnet_resources": {
                name: observations.subnet(subnet_read(name), retain_source=True)
                for name in state.subnets
            },
        }

    def mutate(request, **kwargs):
        key = dict(kwargs["metadata"])["x-idempotency-key"]
        kind = type(request).__name__
        state.submissions.append((kind, key))
        if (
            key not in state.operations
            and kind == "CreateRouteTableRequest"
            and any(
                table.metadata.parent_id == request.metadata.parent_id
                and table.metadata.name == request.metadata.name
                for table in state.tables.values()
            )
        ):
            # Like the platform: route table names are unique per project.
            def conflict():
                raise RequestError(NS(code=StatusCode.ALREADY_EXISTS))  # type: ignore[arg-type]

            return NS(wait=conflict)
        if key not in state.operations:
            if state.before:
                state.before(kind)
            identifier = "created-" + str(len(state.effects))
            if kind == "CreateRouteTableRequest":
                state.tables[identifier] = vpc.RouteTable(
                    metadata=meta(
                        identifier,
                        request.metadata.parent_id,
                        request.metadata.name,
                        dict(request.metadata.labels),
                    ),
                    spec=clone(request.spec),
                )
                # Like the platform: every redistributed route of the network
                # appears in the new table without any vpngw request.
                platform = {
                    route.spec.destination.cidr: route
                    for route in state.routes.values()
                    if simulated_route_is_redistributed(route)
                }
                for number, (_cidr, route) in enumerate(sorted(platform.items())):
                    added = clone(route)
                    added.metadata = meta(
                        identifier + "-platform-" + str(number), identifier, route.metadata.name
                    )
                    state.routes[added.metadata.id] = added
            elif kind == "CreateRouteRequest":
                assert not any(
                    r.metadata.parent_id == request.metadata.parent_id
                    and r.spec.destination.cidr == request.spec.destination.cidr
                    for r in state.routes.values()
                )
                state.routes[identifier] = vpc.Route(
                    metadata=meta(
                        identifier,
                        request.metadata.parent_id,
                        request.metadata.name,
                        dict(request.metadata.labels),
                    ),
                    spec=clone(request.spec),
                )
            elif kind == "UpdateSubnetRequest":
                identifier = request.metadata.id
                assert message_digest(request.metadata) == message_digest(
                    state.subnets[identifier].metadata
                )
                assert (
                    request.metadata.resource_version
                    == state.subnets[identifier].metadata.resource_version
                )
                state.subnets[identifier].spec = clone(request.spec)
                state.subnets[identifier].metadata.resource_version += 1
            elif kind == "DeleteRouteRequest":
                identifier = request.id
                del state.routes[identifier]
            else:
                raise AssertionError(kind)
            state.effects.append((kind, identifier))
            state.operations[key] = NS(
                id="op-" + str(len(state.effects)),
                resource_id=identifier,
                request=request,
                done=lambda: True,
                successful=lambda: True,
                sync_wait=lambda **kwargs: None,
            )

        def wait():
            if kind == "UpdateSubnetRequest" and state.wait_on_subnet is not None:
                state.wait_on_subnet(state.operations[key])
            if state.lose == kind:
                state.lose = None
                raise TimeoutError("accepted response lost")
            return state.operations[key]

        return NS(wait=wait)

    def operation_service():
        return NS(
            get=lambda request, **kwargs: NS(
                wait=lambda: next(op for op in state.operations.values() if op.id == request.id)
            ),
            list=lambda request, **kwargs: listed_operations(state.operations.values(), request),
        )

    def subnet_operation_service():
        def get(request, **kwargs):
            state.subnet_polls.append(request.id)
            return operation_service().get(request, **kwargs)

        return NS(get=get, list=operation_service().list)

    def get_table(request, **kwargs):
        table = clone(state.tables[request.id])
        table.status.default = request.id == "source"
        table.status.assignment = vpc.RouteTableAssignment(
            subnets=[
                key
                for key, subnet in state.subnets.items()
                if effective_table(subnet) == request.id
            ]
        )
        return NS(wait=lambda: table)

    def get_table_by_name(request, **kwargs):
        for table in state.tables.values():
            if (
                table.metadata.parent_id == request.parent_id
                and table.metadata.name == request.name
            ):
                return NS(wait=lambda table=table: clone(table))

        def missing():
            raise RequestError(NS(code=StatusCode.NOT_FOUND))  # type: ignore[arg-type]

        return NS(wait=missing)

    def get_subnet(request, **kwargs):
        return NS(wait=lambda: subnet_read(request.id))

    monkeypatch.setattr(
        vpc,
        "RouteTableServiceClient",
        lambda sdk: NS(
            create=mutate,
            get=get_table,
            get_by_name=get_table_by_name,
            operation_service=operation_service,
        ),
    )
    monkeypatch.setattr(
        vpc,
        "RouteServiceClient",
        lambda sdk: NS(
            create=mutate,
            delete=mutate,
            get=lambda request, **kwargs: NS(wait=lambda: clone(state.routes[request.id])),
            operation_service=operation_service,
        ),
    )
    monkeypatch.setattr(
        vpc,
        "SubnetServiceClient",
        lambda sdk: NS(update=mutate, get=get_subnet, operation_service=subnet_operation_service),
    )
    observation = observe()
    plan = inspect(
        project="project",
        gateway="gateway",
        policy=policy,
        learned={},
        allocations={0: "allocation"},
        active_tables=("source",),
        routes=observation["routes"],
        ownership={},
        infrastructure=observation["infrastructure"],
    )
    plan = convert(
        plan,
        {
            "source": {
                "source": "source",
                # As ordinary discovery builds it: redistributed routes are
                # never copied.
                "routes": copy_inventory(
                    tuple(
                        route
                        for route in observation["routes"]["source"]
                        if not route.redistributed
                    )
                ),
                "subnets": {
                    name: request_record(
                        PreparedRequest(
                            vpc.UpdateSubnetRequest(
                                metadata=clone(subnets[name].metadata),
                                spec=clone(subnets[name].spec),
                            )
                        )
                    )
                    for name in targets
                },
            }
        },
    )
    return state, journal, plan, observe


@pytest.mark.parametrize("copying", ["default-egress"], indirect=True)
def test_enforced_default_displaces_only_the_private_copy(copying):
    state, journal, original, observe = copying
    observed = observe()
    observed["infrastructure"]["enforced_sources"] = {"peer": ["selected"]}
    policy = Policy(
        (Connection("peer", "bgp", 0, ("169.254.1.2",), ("0.0.0.0/0",), 1),),
        ("10.0.0.0/16",),
        enforced=(
            {
                "connection": "peer",
                "source_subnets": ["10.0.1.0/24"],
                "destinations": ["0.0.0.0/0"],
            },
        ),
    )
    plan = inspect(
        project="project",
        gateway="gateway",
        policy=policy,
        learned={"peer": ()},
        allocations={0: "allocation"},
        active_tables=("source",),
        routes=observed["routes"],
        ownership={},
        infrastructure=observed["infrastructure"],
        private_copies=("selected",),
    )
    result = convert(plan, original["conversions"])
    routes = [r for r in result["requests"].values() if r["type"] == "CreateRouteRequest"]
    assert len(routes) == 1
    assert routes[0]["request"]["spec"]["next_hop"] == {"allocation": {"id": "allocation"}}
    assert routes[0]["table_source"] == "source"
    assert state.routes["foreign"].spec.next_hop.default_egress_gateway
    assert result["conversions"]["source"]["routes"]["foreign"]["request"]["spec"]["next_hop"][
        "default_egress_gateway"
    ]
    assert not any(r["type"] == "DeleteRouteRequest" for r in result["requests"].values())


@pytest.mark.parametrize("copying", ["default-egress"], indirect=True)
@pytest.mark.parametrize("drift", [False, True])
def test_displaced_egress_survives_generations_and_restores_only_with_exact_proof(copying, drift):
    from nebius_vpngw.deploy.enforced_predecessors import augment

    state, journal, original, observe = copying
    enabled = True
    policy = Policy(
        (Connection("peer", "bgp", 0, ("169.254.1.2",), ("0.0.0.0/0",), 1),),
        ("10.0.0.0/16",),
        enforced=(
            {
                "connection": "peer",
                "source_subnets": ["10.0.1.0/24"],
                "destinations": ["0.0.0.0/0"],
            },
        ),
    )

    def observation():
        result = observe()
        if enabled:
            result["infrastructure"]["enforced_sources"] = {"peer": ["selected"]}
        return result

    first = observation()
    plan = inspect(
        project="project",
        gateway="gateway",
        policy=policy,
        learned={"peer": ()},
        allocations={0: "allocation"},
        active_tables=("source",),
        routes=first["routes"],
        ownership={},
        infrastructure=first["infrastructure"],
        private_copies=("selected",),
    )
    plan = augment(convert(plan, original["conversions"]), first, {})
    execute(cloud_client(), journal, plan, approval="a" * 64, observe=observation)
    private = state.subnets["selected"].spec.route_table_id
    assert private != "source" and state.subnets["unrelated"].spec.route_table_id == "source"
    predecessors = journal.enforced_predecessors()
    assert len(predecessors) == 1 and next(iter(predecessors.values()))["table_id"] == private
    assert state.routes["foreign"].spec.next_hop.default_egress_gateway
    enabled = False
    observed = observation()
    removed = inspect(
        project="project",
        gateway="gateway",
        policy=Policy((), ("10.0.0.0/16",)),
        learned={},
        allocations={0: "allocation"},
        active_tables=(private,),
        routes=observed["routes"],
        ownership=journal.inventory(),
        infrastructure=observed["infrastructure"],
    )
    removed = augment(removed, observed, predecessors)
    if drift:
        state.routes["foreign"].metadata.name = "changed-by-customer"
        before = list(state.effects)
        with pytest.raises(RuntimeError, match="predecessor changed"):
            execute(cloud_client(), journal, removed, approval="b" * 64, observe=observation)
        assert state.effects == before and journal.enforced_predecessors() == predecessors
    else:
        execute(cloud_client(), journal, removed, approval="b" * 64, observe=observation)
        assert not journal.enforced_predecessors()
        routes = [r for r in state.routes.values() if r.metadata.parent_id == private]
        assert len(routes) == 1 and routes[0].spec.next_hop.default_egress_gateway


STATIC = Policy((Connection("static", "static", 0, (), ("192.168.1.0/24",), 1),), ("10.0.0.0/16",))
ENFORCED = Policy(
    (Connection("peer", "bgp", 0, ("169.254.1.2",), ("0.0.0.0/0",), 1),),
    ("10.0.0.0/16",),
    enforced=(
        {
            "connection": "peer",
            "source_subnets": ["10.0.1.0/24"],
            "destinations": ["0.0.0.0/0"],
        },
    ),
)


def _convert_selected(state, journal, observe, policy, approval, *, frozen=lambda plan: plan):
    """Copy the selected subnet's current table as ordinary discovery freezes it."""
    plan, observation = _selected_conversion(state, journal, observe, policy)
    execute(cloud_client(), journal, frozen(plan), approval=approval, observe=observation)
    return state.subnets["selected"].spec.route_table_id


def _selected_conversion(state, journal, observe, policy):
    """The plan, and its observation, that copies the selected subnet's table."""
    from nebius_vpngw.deploy.enforced_predecessors import augment

    enforced = policy is ENFORCED

    def observation():
        result = observe()
        if enforced:
            result["infrastructure"]["enforced_sources"] = {"peer": ["selected"]}
        return result

    observed = observation()
    source = state.subnets["selected"].spec.route_table_id
    conversions = {
        "selected": {
            "source": source,
            "routes": copy_inventory(
                tuple(r for r in observed["routes"][source] if not r.redistributed)
            ),
            "subnets": {
                "selected": request_record(
                    PreparedRequest(
                        vpc.UpdateSubnetRequest(
                            metadata=clone(state.subnets["selected"].metadata),
                            spec=clone(state.subnets["selected"].spec),
                        )
                    )
                )
            },
        }
    }
    plan = inspect(
        project="project",
        gateway="gateway",
        policy=policy,
        learned={"peer": ()} if enforced else {},
        allocations={0: "allocation"},
        active_tables=(source,),
        routes=observed["routes"],
        ownership=journal.inventory(),
        infrastructure=observed["infrastructure"],
        private_copies=("selected",),
    )
    plan = augment(convert(plan, conversions), observed, journal.enforced_predecessors())
    return plan, observation


@pytest.mark.parametrize("copying", ["default-egress"], indirect=True)
def test_enforcement_after_a_conversion_copies_the_private_copy_under_a_new_name(copying):
    """Found live: the second copy of a subnet reused its first copy's name.

    The first conversion copies the VPC default table's default egress into the
    private copy without route ownership, so enabling enforced 0.0.0.0/0 later
    copies that private copy again. Table names are unique per project and the
    first copy still exists, so the second copy needs a name of its own.
    """
    state, journal, _original, observe = copying
    first = _convert_selected(state, journal, observe, STATIC, "a" * 64)
    assert first not in {"source"} and journal.transaction()["phase"] == "complete"
    copied = [r for r in state.routes.values() if r.metadata.parent_id == first]
    assert any(r.spec.next_hop.default_egress_gateway for r in copied)

    second = _convert_selected(state, journal, observe, ENFORCED, "b" * 64)

    assert second != first
    assert state.tables[second].metadata.name != state.tables[first].metadata.name
    defaults = [
        r
        for r in state.routes.values()
        if r.metadata.parent_id == second and r.spec.destination.cidr == "0.0.0.0/0"
    ]
    assert [r.spec.next_hop.allocation.id for r in defaults] == ["allocation"]
    # The displaced egress stays untouched in the first copy as the predecessor.
    kept = [r for r in state.routes.values() if r.metadata.parent_id == first]
    assert [r.spec.next_hop.default_egress_gateway for r in kept] == [True]
    predecessors = journal.enforced_predecessors()
    assert [record["table_id"] for record in predecessors.values()] == [second]


@pytest.mark.parametrize("copying", ["default-egress"], indirect=True)
def test_a_subnet_moved_back_to_its_source_is_copied_under_a_new_name(copying):
    """A rollback restores the original table while the first copy remains."""
    state, journal, _original, observe = copying
    first = _convert_selected(state, journal, observe, STATIC, "a" * 64)
    state.subnets["selected"].spec.route_table_id = "source"
    state.subnets["selected"].metadata.resource_version += 1

    second = _convert_selected(state, journal, observe, STATIC, "b" * 64)

    assert second not in {first, "source"}
    assert state.tables[second].metadata.name != state.tables[first].metadata.name


def test_copy_name_changes_with_source_and_revision_only():
    def conversion(source, revision):
        metadata = common.ResourceMetadata(
            id="subnet", parent_id="workload-project", resource_version=revision
        )
        record = request_record(
            PreparedRequest(
                vpc.UpdateSubnetRequest(
                    metadata=metadata, spec=vpc.SubnetSpec(route_table_id=source)
                )
            )
        )
        return {"source": source, "routes": {}, "subnets": {"subnet": record}}

    name = copy_name("gateway", "subnet", conversion("default", 1))
    assert len(name) == 46 and name.startswith("vpngw-private-")
    assert int(name.removeprefix("vpngw-private-"), 16) >= 0
    assert copy_name("gateway", "subnet", conversion("default", 1)) == name
    assert (
        len(
            {
                name,
                copy_name("gateway", "subnet", conversion("vpngw-copy", 1)),
                copy_name("gateway", "subnet", conversion("default", 2)),
                copy_name("other-gateway", "subnet", conversion("default", 1)),
            }
        )
        == 4
    )
    with pytest.raises(RuntimeError, match="optimistic-concurrency revision"):
        copy_name("gateway", "subnet", conversion("default", 0))


@pytest.mark.parametrize("defer_bgp", [True, False])
def test_empty_bgp_selection_still_prepares_private_runtime_table(copying, defer_bgp):
    from nebius_vpngw.deploy.ordinary_route_command import _observe_plan

    state, journal, original, observe = copying
    policy = Policy((Connection("peer", "bgp", 0, (), (), 1),), ("10.0.0.0/16",))
    discovery = NS(
        journal=journal,
        force_copy=False,
        isolate_tables=True,
        learned=lambda policy: {"peer": ()},
    )
    observation = {
        **observe(),
        "policy": policy,
        "active_tables": ("source",),
        "conversion_requests": original["conversions"],
    }
    plan, unknown = _observe_plan(discovery, observation, defer_bgp=defer_bgp)
    assert not unknown
    assert {item["type"] for item in plan["requests"].values()} == {
        "CreateRouteTableRequest",
        "CreateRouteRequest",
        "UpdateSubnetRequest",
    }
    source = message_digest(state.routes["foreign"])
    execute(cloud_client(), journal, plan, approval="a" * 64, observe=observe)
    private_table = state.subnets["selected"].spec.route_table_id
    assert private_table != "source"
    assert state.subnets["unrelated"].spec.route_table_id == "source"
    assert message_digest(state.routes["foreign"]) == source
    assert len(state.effects) == 3


def test_complete_copy_precedes_exact_subnet_attachment_and_source_is_preserved(copying):
    state, journal, plan, observe = copying
    source = message_digest(state.routes["foreign"])
    execute(cloud_client(), journal, plan, approval="a" * 64, observe=observe)
    assert [kind for kind, _ in state.effects] == [
        "CreateRouteTableRequest",
        "CreateRouteRequest",
        "CreateRouteRequest",
        "UpdateSubnetRequest",
    ]
    assert message_digest(state.routes["foreign"]) == source
    assert state.subnets["unrelated"].spec.route_table_id == "source"
    table = state.subnets["selected"].spec.route_table_id
    assert table != "source"
    assert {
        r.spec.destination.cidr for r in state.routes.values() if r.metadata.parent_id == table
    } == {"172.16.0.0/16", "192.168.1.0/24"}
    assert len(journal.inventory()) == 1  # The copied customer route is not adopted.
    before = journal.path.read_bytes()
    execute(
        cloud_client(), journal, plan, approval="a" * 64, observe=lambda: observe(completed=True)
    )
    assert journal.path.read_bytes() == before
    assert len(state.effects) == 4


@pytest.mark.parametrize("copying", ["redistributed"], indirect=True)
def test_redistributed_routes_are_not_copied_and_do_not_confuse_copy_admission(copying):
    state, journal, plan, observe = copying
    assert set(plan["conversions"]["source"]["routes"]) == {"foreign"}
    # The source's redistributed route is still observed exactly as before.
    assert "platform" in plan["observed"]
    assert not any(
        record["type"] == "CreateRouteRequest"
        and record["request"]["spec"]["destination"]["cidr"] == "10.200.0.0/16"
        for record in plan["requests"].values()
    )

    execute(cloud_client(), journal, plan, approval="a" * 64, observe=observe)

    assert [kind for kind, _ in state.effects] == [
        "CreateRouteTableRequest",
        "CreateRouteRequest",
        "CreateRouteRequest",
        "UpdateSubnetRequest",
    ]
    table = state.subnets["selected"].spec.route_table_id
    assert table != "source"
    copy = {
        r.spec.destination.cidr: r for r in state.routes.values() if r.metadata.parent_id == table
    }
    # The platform's own route sits in the copy next to the reviewed ones.
    assert set(copy) == {"10.200.0.0/16", "172.16.0.0/16", "192.168.1.0/24"}
    assert copy["10.200.0.0/16"].metadata.id not in journal.inventory()
    assert state.routes["platform"].metadata.parent_id == "source"
    # Terminal re-verification (a lost final reply) is not confused either.
    before = journal.path.read_bytes()
    execute(
        cloud_client(), journal, plan, approval="a" * 64, observe=lambda: observe(completed=True)
    )
    assert journal.path.read_bytes() == before and len(state.effects) == 4


def test_an_unreviewed_static_route_in_the_copy_still_fails_closed(copying):
    state, journal, plan, observe = copying

    def inject(kind):
        if kind == "CreateRouteRequest" and "intruder" not in state.routes:
            table = next(identifier for identifier in state.tables if identifier != "source")
            state.routes["intruder"] = vpc.Route(
                metadata=common.ResourceMetadata(
                    id="intruder", parent_id=table, name="intruder", resource_version=1
                ),
                spec=vpc.RouteSpec(
                    destination=vpc.DestinationMatch(cidr="10.201.0.0/16"),
                    next_hop=vpc.NextHop(default_egress_gateway=True),
                ),
                status=simulated_route_status("static"),
            )

    state.before = inject
    with pytest.raises(RuntimeError, match="Route state changed outside the approved operations"):
        execute(cloud_client(), journal, plan, approval="a" * 64, observe=observe)
    assert state.subnets["selected"].spec.route_table_id == "source"


def test_review_names_only_selected_subnet_and_preserved_copy(copying):
    from nebius_vpngw.deploy.ordinary_route_command import PreparedRoutes
    from nebius_vpngw.deploy.ordinary_route_plan import intent

    state, journal, plan, _observe = copying
    prepared = PreparedRoutes(None, intent(plan), plan, True, None, None, False)
    text = "\n".join(prepared.review_lines())
    assert "Static destinations 192.168.1.0/24" in text
    assert "copy route table source to a new private table; preserve unrelated routes" in text
    assert "reassign only subnets selected" in text
    assert text.splitlines()[-1].endswith("reassign only subnets selected")
    assert state.effects == []
    assert not journal.root.exists()


@pytest.mark.parametrize("copying", ["default-egress"], indirect=True)
def test_default_egress_is_copied_exactly_without_route_ownership(copying):
    state, journal, plan, observe = copying
    original = message_digest(state.routes["foreign"])
    execute(cloud_client(), journal, plan, approval="a" * 64, observe=observe)
    table = state.subnets["selected"].spec.route_table_id
    assert table != "source"
    copied = next(
        route
        for route in state.routes.values()
        if route.metadata.parent_id == table and route.spec.destination.cidr == "0.0.0.0/0"
    )
    assert copied.spec.next_hop.default_egress_gateway
    assert copied.spec.next_hop.allocation is None
    assert message_digest(copied.spec) == message_digest(state.routes["foreign"].spec)
    assert message_digest(state.routes["foreign"]) == original
    assert state.subnets["unrelated"].spec.route_table_id == "source"
    assert copied.metadata.id not in journal.inventory()
    before = journal.path.read_bytes()
    effects = deepcopy(state.effects)
    execute(
        cloud_client(), journal, plan, approval="a" * 64, observe=lambda: observe(completed=True)
    )
    assert state.effects == effects and journal.path.read_bytes() == before


@pytest.mark.parametrize(
    "hop", [None, vpc.NextHop(), vpc.NextHop(allocation=vpc.AllocationNextHop())]
)
def test_incomplete_next_hop_cannot_be_copied_or_prove_coverage(hop):
    from nebius_vpngw.deploy.ordinary_route_ownership import allocation_id, snapshot

    route = vpc.Route(
        metadata=common.ResourceMetadata(id="route-a", parent_id="table-a", resource_version=1),
        spec=vpc.RouteSpec(destination=vpc.DestinationMatch(cidr="192.0.2.0/24"), next_hop=hop),
    )
    for observe in (snapshot, allocation_id):
        with pytest.raises(RuntimeError, match="next hop"):
            observe(observations.route(route))


@pytest.mark.parametrize(
    "point", ["CreateRouteTableRequest", "CreateRouteRequest", "UpdateSubnetRequest"]
)
def test_lost_response_resumes_exact_copy_without_duplicate_or_early_attachment(copying, point):
    state, journal, plan, observe = copying
    state.lose = point
    with pytest.raises(TimeoutError):
        execute(cloud_client(), journal, plan, approval="a" * 64, observe=observe)
    before = deepcopy(state.effects)
    execute(cloud_client(), journal, plan, approval="a" * 64, observe=observe)
    assert state.effects[: len(before)] == before
    assert len(state.effects) == 4
    assert journal.transaction()["phase"] == "complete"


@pytest.mark.parametrize("copying", ["opaque"], indirect=True)
@pytest.mark.parametrize("point", ["CreateRouteRequest", "UpdateSubnetRequest"])
def test_copy_preserves_opaque_fields_and_original_cas_after_lost_reply(copying, point):
    state, journal, plan, observe = copying
    original = clone(state.subnets["selected"])
    state.lose = point
    with pytest.raises(TimeoutError):
        execute(cloud_client(), journal, plan, approval="a" * 64, observe=observe)
    effects = deepcopy(state.effects)
    execute(cloud_client(), journal, plan, approval="a" * 64, observe=observe)
    assert state.effects[: len(effects)] == effects
    assert len(state.effects) == 4
    actual = state.subnets["selected"]
    original.spec.route_table_id = actual.spec.route_table_id
    original.metadata.resource_version += 1
    assert message_digest(actual) == message_digest(original)
    copied = next(
        route
        for route in state.routes.values()
        if route.metadata.parent_id == actual.spec.route_table_id
        and route.spec.destination.cidr == "172.16.0.0/16"
    )
    assert message_digest(copied.spec) == message_digest(state.routes["foreign"].spec)
    before = journal.path.read_bytes()
    execute(
        cloud_client(), journal, plan, approval="a" * 64, observe=lambda: observe(completed=True)
    )
    assert journal.path.read_bytes() == before


def test_request_record_preserves_full_approved_protobuf():
    from nebius_vpngw.deploy.ordinary_route_conversion import resolve

    request = vpc.UpdateSubnetRequest(
        metadata=common.ResourceMetadata(id="subnet", parent_id="project", resource_version=7),
        spec=vpc.SubnetSpec(network_id="network", route_table_id="table"),
    )
    request.metadata.__pb2_message__.MergeFromString(b"\xf8\x07\x01")
    request.spec.__pb2_message__.MergeFromString(b"\xf8\x07\x02")
    assert resolve(request_record(PreparedRequest(request)), {}, {}).sha256 == message_digest(
        request
    )


@pytest.mark.parametrize("change", ["protobuf", "projection", "hash", "type"])
def test_request_record_rejects_changed_approval_representation(change):
    from nebius_vpngw.deploy.ordinary_route_conversion import resolve

    record = request_record(PreparedRequest(vpc.DeleteRouteRequest(id="approved")))
    if change == "protobuf":
        record["protobuf"] = "not base64!"
    elif change == "projection":
        record["request"]["id"] = "unapproved"
    elif change == "hash":
        record["sha256"] = "0" * 64
    else:
        record["type"] = "CreateInstanceRequest"
    with pytest.raises(RuntimeError, match="Approved route request"):
        resolve(record, {}, {})


@pytest.mark.parametrize(
    "change", ["source-route", "subnet-revision", "copy-route", "new-table-label"]
)
def test_concurrent_change_blocks_attachment_preserving_unrelated_state(copying, change):
    state, journal, plan, observe = copying
    state.lose = "CreateRouteRequest"
    with pytest.raises(TimeoutError):
        execute(cloud_client(), journal, plan, approval="a" * 64, observe=observe)
    if change == "source-route":
        state.routes["foreign"].spec.next_hop.allocation.id = "changed"
    elif change == "subnet-revision":
        state.subnets["selected"].metadata.resource_version += 1
    elif change == "copy-route":
        next(
            r for key, r in state.routes.items() if key != "foreign"
        ).spec.next_hop.allocation.id = "changed"
    else:
        next(t for key, t in state.tables.items() if key != "source").metadata.labels = {
            "foreign": "changed"
        }
    with pytest.raises(RuntimeError):
        execute(cloud_client(), journal, plan, approval="a" * 64, observe=observe)
    assert state.subnets["selected"].spec.route_table_id == "source"
    assert state.subnets["unrelated"].spec.route_table_id == "source"


def test_composed_owner_resumes_conversion_then_reapply_is_mutation_free(copying, monkeypatch):
    from nebius_vpngw.deploy import ordinary_route_command as command

    state, journal, plan, read = copying
    policy = Policy(
        (Connection("static", "static", 0, (), ("192.168.1.0/24",), 1),), ("10.0.0.0/16",)
    )
    manager = NS(project_id="project", auth_token=None, _get_client=cloud_client)

    def observe(**_kwargs):
        result = read(**_kwargs)
        target = state.subnets["selected"].spec.route_table_id
        return {
            **result,
            "policy": policy,
            "active_tables": (target,),
            "conversions": [],
            "conversion_requests": plan["conversions"] if target == "source" else {},
        }

    discovery = NS(
        journal=journal,
        manager=manager,
        observe=observe,
        learned=lambda policy: {},
        force_copy=False,
        isolate_tables=True,
        routing_admission=lambda: {"gateway": "a" * 64},
    )
    monkeypatch.setattr(command, "Discovery", lambda *args, **kwargs: discovery)
    deployment = NS(vm_ha=None, gateway_group=NS(name="gateway"))

    def prepare():
        return command.prepare(
            manager, deployment, {}, ssh_policy=None, runtime_changes=False, journal=journal
        )

    prepared = prepare()
    assert prepared.required
    prepared.begin("a" * 64)
    state.lose = "UpdateSubnetRequest"
    with pytest.raises(TimeoutError):
        prepared.finish("a" * 64)
    resumed = prepare()
    assert resumed.intent == prepared.intent
    resumed.finish("a" * 64)
    before = journal.path.read_bytes()
    unchanged = prepare()
    assert not unchanged.required
    assert unchanged.verifies_completed()
    unchanged.finish("b" * 64)
    assert journal.path.read_bytes() == before
    assert len(state.effects) == 4
    policy = Policy(
        (Connection("static", "static", 0, (), ("192.168.1.0/24", "192.168.2.0/24"), 2),),
        ("10.0.0.0/16",),
    )
    second = prepare()
    assert second.required
    assert second.intent["infrastructure"]["table_ids"] == [
        state.subnets["selected"].spec.route_table_id
    ]
    second.begin("c" * 64)
    second.finish("c" * 64)
    assert len(state.effects) == 5
    assert len(journal.inventory()) == 2


def test_default_table_copy_failure_preserves_subnet_attachment(copying):
    state, journal, plan, observe = copying

    def reject(kind):
        if kind == "CreateRouteRequest":
            raise RuntimeError("copy denied")

    state.before = reject
    with pytest.raises(SubmissionUncertain):
        execute(cloud_client(), journal, plan, approval="a" * 64, observe=observe)
    assert state.subnets["selected"].spec.route_table_id == "source"
    assert state.subnets["unrelated"].spec.route_table_id == "source"
    assert len(state.routes) == 1
    assert journal.transaction()["phase"] == "pending"


def test_each_selected_subnet_receives_its_own_complete_private_copy(copying):
    state, journal, original, read = copying
    state.subnets["selected-two"] = clone(state.subnets["selected"])
    state.subnets["selected-two"].metadata.id = "selected-two"
    state.subnets["selected-two"].metadata.name = "selected-two"

    def observe():
        result = read()
        subnet = state.subnets["selected-two"]
        result["infrastructure"]["targets"].append(
            {
                "subnet_id": "selected-two",
                "table_id": subnet.spec.route_table_id,
                "spec_sha256": message_digest(subnet.spec),
            }
        )
        return result

    base = inspect(
        project="project",
        gateway="gateway",
        policy=Policy(
            (Connection("static", "static", 0, (), ("192.168.1.0/24",), 1),), ("10.0.0.0/16",)
        ),
        learned={},
        allocations={0: "allocation"},
        active_tables=("source",),
        routes=observe()["routes"],
        ownership={},
        infrastructure=observe()["infrastructure"],
    )
    first = deepcopy(original["conversions"]["source"])
    second = deepcopy(first)
    second["subnets"] = {
        "selected-two": request_record(
            PreparedRequest(
                vpc.UpdateSubnetRequest(
                    metadata=clone(state.subnets["selected-two"].metadata),
                    spec=clone(state.subnets["selected-two"].spec),
                )
            )
        )
    }
    plan = convert(base, {"first-copy": first, "second-copy": second})
    execute(cloud_client(), journal, plan, approval="a" * 64, observe=observe)
    selected = {state.subnets[name].spec.route_table_id for name in ("selected", "selected-two")}
    assert len(selected) == 2
    assert "source" not in selected
    assert len(state.effects) == 8
    for table in selected:
        assert {
            r.spec.destination.cidr for r in state.routes.values() if r.metadata.parent_id == table
        } == {"172.16.0.0/16", "192.168.1.0/24"}
    assert state.subnets["unrelated"].spec.route_table_id == "source"


@pytest.mark.parametrize("mode", [0o500, 0o600])
def test_swap_requires_usable_rollback_directory_before_command_begin(tmp_path, monkeypatch, mode):
    from unittest.mock import MagicMock, Mock

    from nebius_vpngw.deploy import (
        apply_command,
        ordinary_command,
        ordinary_route_command,
        ordinary_route_publication,
        ssh_push,
        vm_ha_lifecycle,
        vm_manager,
    )

    journal = MagicMock()
    journal.pending.return_value = None
    command = Mock()
    prepared = Mock(pending=None, cross_project=(), preview={"requests": {}})
    monkeypatch.setattr(vm_ha_lifecycle, "VMHAApplyLock", MagicMock())
    monkeypatch.setattr(apply_command, "CommandJournal", Mock(return_value=journal))
    monkeypatch.setattr(vm_manager, "VMManager", Mock())
    monkeypatch.setattr(ssh_push, "SSHPush", Mock())
    monkeypatch.setattr(ordinary_route_publication, "inspect", Mock(return_value=None))
    monkeypatch.setattr(ordinary_route_command, "prepare", Mock(return_value=prepared))
    monkeypatch.setattr(ordinary_command, "inspect", Mock(return_value=command))
    command.begin.side_effect = lambda: pytest.fail("began swap with unusable rollback directory")
    directory = tmp_path / "rollback"
    directory.mkdir(mode=mode)
    try:
        with pytest.raises(ValueError, match="Rollback directory"):
            ordinary_route_command.run(
                NS(project_id="project", auth_token=None, _ssh_policy=None),
                NS(gateway_group=NS(name="gateway"), vm_ha=None, iter_instance_configs=tuple),
                {},
                summarize=False,
                force_copy=True,
                rollback_dir=directory,
            )
    finally:
        directory.chmod(0o700)
    command.begin.assert_not_called()
    prepared.finish.assert_not_called()


@pytest.fixture
def rollback_swap(copying):
    state, journal, plan, observe = copying
    plan["options"]["force_copy"] = True
    return state, journal, plan, observe


def test_rollback_file_binds_post_cutover_revision_and_preserves_original_spec(
    rollback_swap, tmp_path
):
    import json
    import stat

    from nebius_vpngw.deploy.ordinary_route_command import PreparedRoutes, _write_rollbacks
    from nebius_vpngw.deploy.ordinary_route_plan import intent

    state, journal, plan, read = rollback_swap
    execute(cloud_client(), journal, plan, approval="a" * 64, observe=read)
    prepared = PreparedRoutes(
        NS(journal=journal, observe=read),
        intent(plan),
        plan,
        True,
        None,
        journal.transaction(),
        False,
    )
    directory = tmp_path / "rollback"
    _write_rollbacks(prepared, directory)
    (path,) = directory.glob("*.json")
    payload = json.loads(path.read_text())
    assert payload["metadata"]["resource_version"] == str(
        state.subnets["selected"].metadata.resource_version
    )
    assert payload["spec"]["route_table_id"] == "source"
    assert payload["spec"]["network_id"] == "network"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    _write_rollbacks(prepared, directory)
    assert len(list(directory.glob("*.json"))) == 1
    state.subnets["selected"].spec.network_id = "concurrently-changed"
    with pytest.raises(RuntimeError, match="Subnet changed"):
        _write_rollbacks(prepared, directory)
    assert len(list(directory.glob("*.json"))) == 1


@pytest.mark.parametrize(
    ("copying", "legacy"),
    [
        ("region", False),
        ("opaque", False),
        ("implicit-region", False),
        (None, False),
        ("region", True),
    ],
    indirect=["copying"],
)
def test_rollback_json_restores_exact_attachment_through_typed_client(
    rollback_swap, tmp_path, capsys, monkeypatch, legacy
):
    import json
    import shlex
    import stat

    from typer.testing import CliRunner

    from nebius_vpngw.cli import app
    from nebius_vpngw.deploy import ordinary_route_rollback as rollback
    from nebius_vpngw.deploy.ordinary_route_command import PreparedRoutes, _write_rollbacks
    from nebius_vpngw.deploy.ordinary_route_plan import intent

    state, journal, plan, read = rollback_swap
    original = clone(state.subnets["selected"])
    state.lose = "CreateRouteRequest"
    with pytest.raises(TimeoutError):
        execute(cloud_client(), journal, plan, approval="a" * 64, observe=read)
    execute(cloud_client(), journal, plan, approval="a" * 64, observe=read)
    assert len(state.effects) == 4
    prepared = PreparedRoutes(
        NS(journal=journal, observe=read),
        intent(plan),
        plan,
        True,
        None,
        journal.transaction(),
        False,
    )
    directory = tmp_path / "rollback files"
    _write_rollbacks(prepared, directory)
    (path,) = directory.iterdir()
    assert path.suffix == ".json"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    artifact = json.loads(path.read_text())
    fields = artifact.get("request", artifact)
    assert fields["metadata"]["resource_version"] == str(
        state.subnets["selected"].metadata.resource_version
    )
    assert fields["spec"].get("route_table_id", "") == original.spec.route_table_id
    command = [
        "nebius-vpngw",
        "add-routes-local",
        "--rollback-file",
        str(path),
        "--project-id",
        "project",
        "--gateway",
        "gateway",
    ]
    assert shlex.join(command) in capsys.readouterr().out
    _write_rollbacks(prepared, directory)
    assert list(directory.iterdir()) == [path]
    monkeypatch.setattr(rollback, "RouteJournal", lambda *_args: journal)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "runtime"))
    monkeypatch.setattr(rollback, "NebiusClient", NS(open=lambda _profile: cloud_client()))

    if legacy:
        assert artifact["schema"] == rollback.SCHEMA
        path.write_text(json.dumps(fields))
        artifact = fields
    fields["spec"]["route_table_id"] = "unapproved"
    before = path.read_text()
    path.write_text(json.dumps(artifact))
    with pytest.raises(RuntimeError, match="does not match"):
        rollback.restore(path, project="project", gateway="gateway")
    assert len(state.effects) == 4
    path.write_text(before)

    result = CliRunner().invoke(app, command[1:])
    assert result.exit_code == 0, result.output
    assert "Restored and verified" in result.output
    assert state.effects[-1] == ("UpdateSubnetRequest", "selected")
    original.metadata.resource_version += 2
    assert message_digest(original.metadata) == message_digest(state.subnets["selected"].metadata)
    assert message_digest(original.spec) == message_digest(state.subnets["selected"].spec)
    with pytest.raises(RuntimeError, match="revision changed"):
        rollback.restore(path, project="project", gateway="gateway")
    assert len(state.effects) == 5
    assert journal.transaction()["phase"] == "complete"


@pytest.fixture
def completed_rollback(rollback_swap, tmp_path, monkeypatch):
    from nebius_vpngw.deploy import ordinary_route_rollback as rollback

    state, journal, plan, observe = rollback_swap
    execute(cloud_client(), journal, plan, approval="a" * 64, observe=observe)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "runtime"))
    monkeypatch.setattr(
        rollback,
        "RouteJournal",
        lambda project, gateway: RouteJournal(project, gateway, root=journal.root),
    )
    monkeypatch.setattr(rollback, "NebiusClient", NS(open=lambda _profile: cloud_client()))
    return state, journal


@pytest.mark.parametrize("path_kind", ["relative", "absolute"])
def test_export_completed_swap_only_writes_private_guidance(
    completed_rollback, tmp_path, monkeypatch, path_kind
):
    import stat
    from pathlib import Path

    from nebius_vpngw.deploy.ordinary_route_rollback import export_rollbacks

    state, journal = completed_rollback
    monkeypatch.chdir(tmp_path)
    output = Path("rollback files")
    if path_kind == "absolute":
        output = output.absolute()
    before = {path: path.read_bytes() for path in journal.root.rglob("*") if path.is_file()}
    submissions = list(state.submissions)
    paths = export_rollbacks(output, project="project", gateway="gateway")
    assert len(paths) == 1 and paths[0].parent == output.absolute()
    assert stat.S_IMODE(paths[0].stat().st_mode) == 0o600
    assert export_rollbacks(output, project="project", gateway="gateway") == paths
    assert not (tmp_path / "runtime").exists()
    assert not (tmp_path / ".local").exists()
    assert not (journal.root / "rollback").exists()
    assert {path: path.read_bytes() for path in journal.root.rglob("*") if path.is_file()} == before
    assert state.submissions == submissions


@pytest.mark.parametrize("copying", ["pair"], indirect=True)
def test_export_after_partial_restore_recreates_only_remaining_guidance(
    completed_rollback, tmp_path, capsys
):
    from nebius_vpngw.deploy import ordinary_route_rollback as rollback

    state, journal = completed_rollback
    scope = {"project": "project", "gateway": "gateway"}
    output = tmp_path / "guidance"
    first, second = rollback.export_rollbacks(output, **scope)
    rollback.restore(first, **scope)
    remaining = second.read_bytes()
    first.unlink()
    second.unlink()
    before = list(state.submissions)
    assert rollback.export_rollbacks(output, **scope) == (second,)
    assert "Skipping subnet" in capsys.readouterr().out
    assert not first.exists()
    assert second.read_bytes() == remaining
    assert state.submissions == before
    assert journal.transaction()["phase"] == "complete"


@pytest.mark.parametrize("link_kind", ["destination", "ancestor", "artifact"])
def test_rollback_export_refuses_symlinks(completed_rollback, tmp_path, link_kind):
    from nebius_vpngw.deploy.ordinary_route_rollback import export_rollbacks

    output = tmp_path / "rollback"
    target = tmp_path / "target"
    target.mkdir(mode=0o700)
    target_file = target / "unrelated.json"
    target_file.write_text("{}")
    if link_kind == "artifact":
        (path,) = export_rollbacks(output, project="project", gateway="gateway")
        path.unlink()
        path.symlink_to(target_file)
        message = "symbolic links"
    else:
        output.symlink_to(target, target_is_directory=True)
        if link_kind == "ancestor":
            output /= "nested"
        message = "Rollback directory"
    with pytest.raises(ValueError, match=message):
        export_rollbacks(output, project="project", gateway="gateway")
    assert list(target.iterdir()) == [target_file]
    assert target_file.read_text() == "{}"


@pytest.mark.parametrize(
    "interruption", ["before_effect", "lost_ack", "wait", "drift", "lost_ack_drift"]
)
def test_pending_rollback_recovers_through_exact_typed_operation(
    completed_rollback, tmp_path, interruption
):
    from nebius_vpngw.deploy import ordinary_route_rollback as rollback

    state, journal = completed_rollback
    scope = {"project": "project", "gateway": "gateway"}
    (path,) = rollback.export_rollbacks(tmp_path / "rollback", **scope)
    initial_effects = len(state.effects)
    initial_submissions = len(state.submissions)
    wait_calls = []

    if interruption == "before_effect":

        def interrupt_before_effect(kind):
            assert kind == "UpdateSubnetRequest"
            durable = rollback.RollbackJournal(journal).snapshot()["transaction"]
            assert durable["operation_id"] is None
            assert state.submissions[-1] == (kind, durable["key"])
            raise KeyboardInterrupt

        state.before = interrupt_before_effect
        with pytest.raises(KeyboardInterrupt):
            rollback.restore(path, **scope)
        state.before = None
        assert len(state.effects) == initial_effects
    elif interruption in {"lost_ack", "lost_ack_drift"}:
        state.lose = "UpdateSubnetRequest"
        with pytest.raises(TimeoutError, match="acknowledgement"):
            rollback.restore(path, **scope)
    else:

        def made_pending(operation):
            def interrupted():
                durable = rollback.RollbackJournal(journal).snapshot()["transaction"]
                assert durable["operation_id"] == operation.id
                wait_calls.append(operation.id)
                raise KeyboardInterrupt

            operation.done = lambda: False
            operation.sync_wait = interrupted

        state.wait_on_subnet = made_pending
        with pytest.raises(KeyboardInterrupt):
            rollback.restore(path, **scope)
        state.wait_on_subnet = None

    pending = rollback.RollbackJournal(journal).snapshot()["transaction"]
    assert pending["restored_revision"] is None
    if interruption in {"before_effect", "lost_ack", "lost_ack_drift"}:
        assert pending["operation_id"] is None
    else:
        assert wait_calls == [pending["operation_id"]]
    assert state.submissions[initial_submissions:] == [("UpdateSubnetRequest", pending["key"])]
    with pytest.raises(RuntimeError, match="Resume the pending"):
        rollback.require_no_pending_rollback(**scope)
    with pytest.raises(RuntimeError, match="Resume the pending"):
        rollback.export_rollbacks(tmp_path / "secondary", **scope)

    if interruption in {"drift", "lost_ack_drift"}:
        # Extra revision with the same restored spec is still unrelated drift.
        state.subnets["selected"].metadata.resource_version += 1
        if interruption == "drift":
            # An advanced revision alone cannot retire an accepted operation.
            with pytest.raises(KeyboardInterrupt):
                rollback.restore(path, **scope)
            assert rollback.RollbackJournal(journal).snapshot()["transaction"] == pending
            with pytest.raises(RuntimeError, match="Resume the pending"):
                rollback.require_no_pending_rollback(**scope)
        state.operations[pending["key"]].done = lambda: True
        with pytest.raises(RuntimeError, match="Subnet changed during"):
            rollback.restore(path, **scope)
        entry = rollback.RollbackJournal(journal).snapshot()["transaction"]
        if interruption == "drift":
            assert state.subnet_polls[-1:] == [pending["operation_id"]]
            assert entry == {**pending, "failure": "superseded"}
            rollback.require_no_pending_rollback(**scope)
            with pytest.raises(RuntimeError, match="revision changed"):
                rollback.restore(path, **scope)
        else:
            assert entry == pending
            with pytest.raises(RuntimeError, match="Resume the pending"):
                rollback.require_no_pending_rollback(**scope)
        assert len(state.submissions) == initial_submissions + 1
        assert len(state.effects) == initial_effects + 1
        return

    # The next command opens the journals and typed client from scratch.
    if interruption != "before_effect":
        state.operations[pending["key"]].done = lambda: True
    assert rollback.restore(path, **scope) == "selected"
    assert len(state.effects) == initial_effects + 1
    record = rollback.RollbackJournal(journal).snapshot()["transaction"]
    assert record["restored_revision"] == state.subnets["selected"].metadata.resource_version
    if interruption in {"before_effect", "lost_ack"}:
        assert (
            state.submissions[initial_submissions:] == [("UpdateSubnetRequest", pending["key"])] * 2
        )
    else:
        assert state.submissions[initial_submissions:] == [("UpdateSubnetRequest", pending["key"])]
        assert state.subnet_polls[-1:] == [pending["operation_id"]]
    rollback.require_no_pending_rollback(**scope)


def test_export_refuses_same_attachment_at_an_unrelated_revision(completed_rollback, tmp_path):
    from nebius_vpngw.deploy.ordinary_route_rollback import export_rollbacks

    state, _ = completed_rollback
    state.subnets["selected"].metadata.resource_version += 1
    directory = tmp_path / "rollback"
    with pytest.raises(RuntimeError, match="Subnet changed"):
        export_rollbacks(directory, project="project", gateway="gateway")
    assert not list(directory.glob("*.json"))


@pytest.mark.parametrize("copying", ["default-egress"], indirect=True)
@pytest.mark.parametrize(
    "lost", [None, "CreateRouteTableRequest", "CreateRouteRequest", "UpdateSubnetRequest"]
)
def test_ha_enforced_private_tables_receipts_restore_and_resume(
    copying, tmp_path, monkeypatch, lost
):
    from nebius_vpngw.deploy.ha_enforced_tables import TableJournal, Transition, freeze
    from nebius_vpngw.deploy.route_manager import NebiusSDKRouteBackend
    from nebius_vpngw.schema import VMHARouteTarget

    state, _, _, _ = copying
    monkeypatch.setattr(
        NebiusSDKRouteBackend,
        "_raw_routes",
        lambda self, table, **_kw: _routes(
            r for r in state.routes.values() if r.metadata.parent_id == table
        ),
    )
    state.subnets["selected-two"] = clone(state.subnets["selected"])
    state.subnets["selected-two"].metadata.id = "selected-two"
    state.subnets["selected-two"].metadata.name = "selected-two"
    journal = TableJournal("project", "gateway", root=tmp_path / "ha-tables")

    def plan(desired, previous):
        targets = tuple(
            VMHARouteTarget(
                project_id="project",
                network_id="network",
                workload_subnet_id=s,
                route_table_id=state.subnets[s].spec.route_table_id,
            )
            for s in ("selected", "selected-two")
        )
        routes = {}
        for t in state.tables:
            rows = []
            for r in state.routes.values():
                if r.metadata.parent_id == t:
                    rows.append(r)
            routes[t] = _routes(rows)
        return freeze(
            project="project",
            gateway="gateway",
            cluster="cluster",
            allocation="allocation",
            targets=targets,
            subnets=_seen(state.subnets),
            routes=routes,
            consumers={
                t: {s for s, obj in state.subnets.items() if obj.spec.route_table_id == t}
                for t in state.tables
            },
            desired=desired,
            previous=previous,
        )

    wanted = {
        "selected": ["0.0.0.0/0", "198.18.0.0/24"],
        "selected-two": ["0.0.0.0/0", "198.18.0.0/24"],
    }
    frozen = plan(wanted, {})
    import json

    from nebius_vpngw.deploy.ha_enforced_inventory import private_table_creations

    def pending_creations():
        return private_table_creations(
            {
                "enforced_table_plan": json.dumps(frozen),
                "route_targets": [
                    {
                        **target,
                        "route_table_id": state.subnets[
                            target["workload_subnet_id"]
                        ].spec.route_table_id,
                    }
                    for target in frozen["targets"]
                ],
            }
        )

    assert private_table_creations({}) == 0
    assert pending_creations() == 2
    owner = Transition(cloud_client(), journal, frozen, allocation="allocation")
    resume_state = _ha_table_resume_state(owner, state)
    state.lose = lost
    if lost in {"CreateRouteTableRequest", "CreateRouteRequest"}:
        with pytest.raises(TimeoutError):
            owner.prepare(admit=lambda: None)
    targets = owner.prepare(admit=lambda: None)
    if lost is None:
        _assert_prepared_ha_host_resume(owner, state, resume_state)
    assert state.subnets["selected"].spec.route_table_id == "source"
    assert state.subnets["selected-two"].spec.route_table_id == "source"
    assert len({t.route_table_id for t in targets}) == 2
    with pytest.raises(RuntimeError, match="writers"):
        owner.cutover(quiescent=lambda: (_ for _ in ()).throw(RuntimeError("writers running")))
    assert all(kind != "UpdateSubnetRequest" for kind, _ in state.effects)
    if lost == "UpdateSubnetRequest":
        with pytest.raises(TimeoutError):
            owner.cutover(quiescent=lambda: None)
        _assert_ha_partial_table_admission(owner, state, resume_state)
        before = deepcopy(state.effects)
        owner.prepare(admit=lambda: None)
        assert state.effects == before  # Preparation cannot replay a subnet CAS.
        assert any(
            op["status"] == "intent"
            for op in journal.snapshot()["transaction"]["operations"].values()
        )
    owner.cutover(quiescent=lambda: None)
    _assert_ha_partial_table_admission(owner, state, resume_state)
    if lost is None:
        rebound = _assert_ha_table_lifecycle_rebind(owner)
        _assert_cutover_routes_do_not_change_migration_payload(owner, state, rebound)
    bound = owner.commit()
    assert pending_creations() == 0  # A settled audit is not another creation plan.
    effects = deepcopy(state.effects)
    owner.prepare(admit=lambda: None)
    owner.cutover(quiescent=lambda: None)
    owner.commit()
    assert state.effects == effects
    with pytest.raises(ValueError, match="journal authority"):
        Transition(
            cloud_client(),
            TableJournal("project", "other-gateway", root=tmp_path / "wrong"),
            frozen,
            allocation="allocation",
        )
    assert state.subnets["unrelated"].spec.route_table_id == "source"
    assert state.routes["foreign"].spec.next_hop.default_egress_gateway
    assert plan(wanted, bound) is None
    disabled = plan({}, bound)
    owner = Transition(cloud_client(), journal, disabled, allocation="allocation")
    owner.prepare(admit=lambda: None)
    owner.cutover(quiescent=lambda: None)
    bound = owner.commit()
    assert not bound["desired"] and not bound["predecessors"]
    for subnet in ("selected", "selected-two"):
        table = state.subnets[subnet].spec.route_table_id
        rows = [r for r in state.routes.values() if r.metadata.parent_id == table]
        assert len(rows) == 1 and rows[0].spec.next_hop.default_egress_gateway
        assert rows[0].metadata.name == state.routes["foreign"].metadata.name
        assert dict(rows[0].metadata.labels) == dict(state.routes["foreign"].metadata.labels)


@pytest.mark.parametrize("copying", ["default-egress"], indirect=True)
def test_ha_enforced_removal_rejects_foreign_replacement(copying):
    from nebius_vpngw.deploy.ha_enforced_tables import freeze
    from nebius_vpngw.schema import VMHARouteTarget

    state, _, _, _ = copying
    target = VMHARouteTarget(
        project_id="project",
        network_id="network",
        workload_subnet_id="selected",
        route_table_id="source",
    )
    with pytest.raises(RuntimeError, match="lost its exact managed authority"):
        freeze(
            project="project",
            gateway="gateway",
            cluster="cluster",
            allocation="allocation",
            targets=(target,),
            subnets=_seen(state.subnets),
            routes={"source": _routes(state.routes.values())},
            consumers={"source": {"selected"}},
            desired={},
            previous={
                "desired": {"selected": ["0.0.0.0/0"]},
                "predecessors": {"selected": {"0.0.0.0/0": None}},
            },
        )


def _assert_ha_table_lifecycle_rebind(owner):
    import hashlib
    import json
    from dataclasses import replace

    from nebius_vpngw import apply_lock
    from nebius_vpngw.deploy.ha_enforced_rebind import PLAN_KEY, successor
    from nebius_vpngw.deploy.vm_ha_lifecycle import (
        VMHALifecycleMember,
        VMHALifecycleState,
        _validate_successor,
    )

    locks = {
        f"node-{i}": {
            "schema": "nebius-vpngw/vm-ha-apply-lock-v2",
            "apply_locked": True,
            "cluster_id": "cluster",
            "node_id": f"node-{i}",
            "generation_id": "d" * 64,
            "operation_id": "e" * 64,
        }
        for i in range(2)
    }
    observation = {
        "members": [],
        "routes": [],
        "route_targets": owner.plan["targets"],
        "shared_allocation": {"allocation_id": "allocation", "present": True},
        "project_id": "project",
    }
    before = VMHALifecycleState.start_provisioning(
        project_id="project",
        gateway_name="gateway",
        cluster_id="cluster",
        allocation_name="gateway-cluster-shared-private-ip",
        members=tuple(
            VMHALifecycleMember(
                i, f"gateway-{i}", f"node-{i}", role, f"compute-{i}", "eth0", f"192.0.2.{i + 1}"
            )
            for i, role in enumerate(("active", "passive"))
        ),
        operation_id="table-transition",
        approval_kind="migration",
        approval_digest="a" * 64,
        desired_state_digest="b" * 64,
        current_state_digest="c" * 64,
        initial_resource_bindings={
            PLAN_KEY: json.dumps(owner.plan),
            "shared-allocation-id": "allocation",
            **{
                f"enforced-route-lock:{node}": hashlib.sha256(apply_lock.encode(lock)).hexdigest()
                for node, lock in locks.items()
            },
        },
        current_observation=observation,
    )
    proof = {
        "plan": owner.plan,
        "operations": deepcopy(owner.journal.state["transaction"]["operations"]),
        "operation": before.transaction.operation_id,
        "barrier": {
            "kind": "stopped-pair",
            "nodes": {
                m.node_id: {
                    "compute_id": m.compute_id,
                    "operation": before.transaction.operation_id,
                    "boot_id": f"boot-{m.node_id}",
                    "lock": locks[m.node_id],
                }
                for m in before.members
            },
        },
    }
    observation["route_targets"] = [t.model_dump(mode="json") for t in owner.targets()]
    empty = replace(before, members=tuple(replace(m, compute_id="") for m in before.members))
    unprovisioned = {**proof, "barrier": {"kind": "unprovisioned"}}
    with pytest.raises(ValueError, match="barrier"):
        successor(empty, proof=unprovisioned, observation=observation)
    for field in ("compute_id", "lock", "boot_id"):
        invalid = deepcopy(proof)
        invalid["barrier"]["nodes"]["node-0"][field] = "" if field != "lock" else {}
        with pytest.raises(ValueError, match="stopped-member"):
            successor(before, proof=invalid, observation=observation)
    for field in ("cluster_id", "node_id", "generation_id", "operation_id"):
        invalid = deepcopy(proof)
        invalid["barrier"]["nodes"]["node-0"]["lock"][field] = "foreign"
        with pytest.raises(ValueError, match="stopped-member"):
            successor(before, proof=invalid, observation=observation)
    after = successor(before, proof=proof, observation=observation)
    _validate_successor(before, after)
    assert after.members == before.members and after.allocation_id == "allocation"
    with pytest.raises(ValueError, match="expanded"):
        _validate_successor(before, replace(after, route_runtime_id="foreign"))
    incomplete = deepcopy(proof)
    next(iter(incomplete["operations"].values()))["status"] = "accepted"
    with pytest.raises(ValueError, match="unsettled|receipt"):
        successor(before, proof=incomplete, observation=observation)
    return after


def _assert_cutover_routes_do_not_change_migration_payload(owner, cloud, lifecycle):
    import json
    from dataclasses import replace

    from nebius_vpngw.deploy.vm_ha_lifecycle import normalize_vm_ha_observation
    from nebius_vpngw.deploy.vm_manager import VMManager

    observation = _ha_table_observation(owner, cloud)
    observation["members"] = [{"instance_name": "gateway-0", "primary_allocation_id": "primary"}]
    target = owner.targets()[0]
    retained = {
        "allocation_id": "allocation",
        "name": next(
            iter(
                VMManager._vm_ha_managed_route_names(
                    cluster_id="cluster",
                    route_target=target,
                    prefix="203.0.113.0/24",
                    allocation_id="allocation",
                )
            )
        ),
        "prefix": "203.0.113.0/24",
        "revision": "1",
        "route_id": "existing-migration",
        "route_table_id": target.route_table_id,
    }
    observation["routes"].append(retained)
    manager = VMManager(project_id="project", region="eu-north1")
    manager._vm_ha_journal = NS(
        state=replace(
            lifecycle,
            transaction=replace(
                lifecycle.transaction, observation=normalize_vm_ha_observation(observation)
            ),
        )
    )
    spec = NS(name="gateway", vm_ha=NS(active_instance_index=0, cluster_id="cluster"))
    result = manager._vm_ha_migration_route_bindings(spec, owner.targets(), "allocation")
    # Fresh staging had no migration authority for the routes this operation
    # subsequently created. Resume must not add them to the installed payload.
    assert [route.route_id for route in result] == ["existing-migration"]
    original = manager._vm_ha_journal.state.transaction
    for field in ("allocation_id", "route_table_id", "name", "prefix"):
        changed = deepcopy(observation)
        changed["routes"][0][field] = "changed"
        manager._vm_ha_journal.state = replace(
            lifecycle,
            transaction=replace(original, observation=normalize_vm_ha_observation(changed)),
        )
        with pytest.raises(RuntimeError, match="created route changed"):
            manager._vm_ha_migration_route_bindings(spec, owner.targets(), "allocation")

    from nebius_vpngw.deploy.ha_enforced_rebind import PROOF_KEY

    bindings = dict(original.resource_bindings)
    proof = json.loads(bindings[PROOF_KEY])
    proof["operation"] = "another-operation"
    bindings[PROOF_KEY] = json.dumps(proof)
    manager._vm_ha_journal.state = replace(
        lifecycle, transaction=replace(original, resource_bindings=tuple(sorted(bindings.items())))
    )
    assert len(manager._vm_ha_migration_route_bindings(spec, owner.targets(), "allocation")) == 5


def _ha_table_observation(owner, cloud):
    import json

    from nebius_vpngw.apply_approval import digest
    from nebius_vpngw.deploy.ordinary_route_ownership import snapshot
    from nebius_vpngw.deploy.route_manager import NebiusSDKRouteBackend

    targets = [
        {**t, "route_table_id": cloud.subnets[t["workload_subnet_id"]].spec.route_table_id}
        for t in owner.plan["targets"]
    ]
    routes = []
    for target in targets:
        for r in cloud.routes.values():
            if r.metadata.parent_id != target["route_table_id"]:
                continue
            s = snapshot(observations.route(r))
            routes.append(
                {
                    "route_id": s["id"],
                    "route_table_id": s["parent_id"],
                    "name": s["name"],
                    "prefix": s["destination"],
                    "allocation_id": s["allocation_id"],
                    "revision": str(r.metadata.resource_version),
                    "authority_labels": {
                        k: v
                        for k, v in s["labels"].items()
                        if k in NebiusSDKRouteBackend._AUTHORITY_LABEL_KEYS
                    },
                    "snapshot_sha256": digest(s),
                }
            )
    return {
        "members": [],
        "project_id": "project",
        "routes": routes,
        "route_targets": targets,
        "shared_allocation": {"allocation_id": "allocation", "present": True},
        "enforced_table_plan": json.dumps(owner.plan, sort_keys=True, separators=(",", ":")),
    }


def _ha_table_resume_state(owner, cloud):
    import json

    from nebius_vpngw.deploy.ha_enforced_rebind import PLAN_KEY
    from nebius_vpngw.deploy.vm_ha_lifecycle import VMHALifecycleMember, VMHALifecycleState

    return VMHALifecycleState.start_provisioning(
        project_id="project",
        gateway_name="gateway",
        cluster_id="cluster",
        allocation_name="gateway-cluster-shared-private-ip",
        members=tuple(
            VMHALifecycleMember(i, f"gateway-{i}", f"node-{i}", role, "", "", "")
            for i, role in enumerate(("active", "passive"))
        ),
        operation_id="table-transition",
        approval_kind="migration",
        approval_digest="a" * 64,
        desired_state_digest="b" * 64,
        current_state_digest="c" * 64,
        initial_resource_bindings={
            PLAN_KEY: json.dumps(owner.plan),
            "shared-allocation-id": "allocation",
        },
        current_observation=_ha_table_observation(owner, cloud),
    )


def _assert_ha_partial_table_admission(owner, cloud, lifecycle):
    from nebius_vpngw.deploy.ha_enforced_resume import admit

    saved = owner.journal.snapshot()
    current = _ha_table_observation(owner, cloud)
    assert admit(lifecycle, current, saved=saved)
    drift = deepcopy(current)
    drift["routes"][0]["snapshot_sha256"] = "foreign"
    with pytest.raises(ValueError, match="creation receipts"):
        admit(lifecycle, drift, saved=saved)
    drift = deepcopy(current)
    drift["shared_allocation"]["allocation_id"] = "foreign"
    with pytest.raises(ValueError, match="unrelated cloud drift"):
        admit(lifecycle, drift, saved=saved)
    missing = deepcopy(saved)
    del missing["transaction"]["operations"][
        next(
            k
            for k, op in missing["transaction"]["operations"].items()
            if op["request_type"] == "CreateRouteRequest"
        )
    ]
    with pytest.raises(ValueError, match="preparation receipts"):
        admit(lifecycle, current, saved=missing)


def _assert_prepared_ha_host_resume(owner, cloud, lifecycle):
    import json
    from dataclasses import replace

    from nebius_vpngw.deploy.ha_enforced_resume import admit
    from nebius_vpngw.deploy.vm_ha_lifecycle import VMHALifecycleStatus
    from nebius_vpngw.schema import VMHARuntimeBinding

    targets = owner.targets()
    pending = replace(
        lifecycle,
        status=VMHALifecycleStatus.ACTIVATING,
        allocation_id="allocation",
        members=tuple(
            replace(
                m,
                compute_id=f"compute-{m.instance_index}",
                compute_revision="1",
                disk_id=f"disk-{m.instance_index}",
                network_interface_name="eth0",
                network_interface_subnet_id="gateway-subnet",
                primary_allocation_id=f"primary-{m.instance_index}",
                public_allocation_id=f"public-{m.instance_index}",
                public_ip=f"192.0.2.{m.instance_index + 1}",
            )
            for m in lifecycle.members
        ),
        route_targets=tuple(
            sorted(
                json.dumps(t.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
                for t in targets
            )
        ),
        route_runtime_id=VMHARuntimeBinding.derive_route_runtime_id(
            "cluster", "allocation", targets
        ),
        transaction=replace(lifecycle.transaction, pending_effect="stage-node-0"),
    )
    observation = _ha_table_observation(owner, cloud)
    assert admit(pending, observation, saved=owner.journal.snapshot())
    with pytest.raises(ValueError, match="approved lifecycle"):
        admit(
            replace(
                pending,
                transaction=replace(
                    pending.transaction, pending_effect="provision-gateway-0-compute"
                ),
            ),
            observation,
            saved=owner.journal.snapshot(),
        )


@pytest.mark.parametrize("copying", ["default-egress"], indirect=True)
@pytest.mark.parametrize("lost", [False, True])
@pytest.mark.parametrize("workload_project", ["project", "project-other"])
def test_enforced_destroy_restores_original_after_fencing_with_receipt_replay(
    copying, tmp_path, monkeypatch, lost, workload_project, workload_iam
):
    from nebius_vpngw.deploy import enforced_destroy as cleanup
    from nebius_vpngw.deploy.destroy import DestroyRoute
    from nebius_vpngw.deploy.ha_enforced_tables import TableJournal, Transition, freeze
    from nebius_vpngw.deploy.route_manager import NebiusSDKRouteBackend
    from nebius_vpngw.schema import VMHARouteTarget

    cloud, _, _, _ = copying
    # REQ-048: the enforced source subnet may belong to another project; its
    # tables (source and copy) stay in the gateway project.
    cloud.subnets["selected"].metadata.parent_id = workload_project
    monkeypatch.setattr(
        NebiusSDKRouteBackend,
        "_raw_routes",
        lambda self, table, **_kw: _routes(
            r for r in cloud.routes.values() if r.metadata.parent_id == table
        ),
    )
    journal = TableJournal("project", "gateway", root=tmp_path / "ha-tables")
    target = VMHARouteTarget(
        project_id="project",
        network_id="network",
        workload_subnet_id="selected",
        route_table_id="source",
    )
    frozen = freeze(
        project="project",
        gateway="gateway",
        cluster="cluster",
        allocation="allocation",
        targets=(target,),
        subnets=_seen(cloud.subnets),
        routes={"source": _routes(cloud.routes.values())},
        consumers={"source": {"selected", "unrelated"}},
        desired={"selected": ["0.0.0.0/0"]},
        previous={},
    )
    transition = Transition(cloud_client(), journal, frozen, allocation="allocation")
    transition.prepare(admit=lambda: None)
    transition.cutover(quiescent=lambda: None)
    transition.commit()
    backend = NS(
        project_id="project",
        spec=NS(name="gateway"),
        client=cloud_client(),
        _route_by_id=lambda r: observations.route(cloud.routes[r.route_id]),
        instance_fenced=lambda _: True,
        route_absent=lambda r: r.route_id not in cloud.routes,
    )
    routes = tuple(
        DestroyRoute(
            r.metadata.id,
            r.metadata.name,
            r.metadata.parent_id,
            "allocation",
            str(r.metadata.resource_version),
        )
        for r in cloud.routes.values()
        if r.spec.next_hop.allocation is not None and r.spec.next_hop.allocation.id == "allocation"
    )
    monkeypatch.setattr(cleanup, "owner", lambda *args: journal)
    restore = cleanup.RestoreJournal("project", "gateway", root=tmp_path / "restore")
    monkeypatch.setattr(cleanup, "RestoreJournal", lambda *args: restore)
    parents, _ = workload_iam
    if workload_project != backend.project_id:
        parents[workload_project] = "tenant-b"
        with pytest.raises(ValueError, match="different tenant"):
            cleanup.freeze(backend, routes, ha=True)
        parents[workload_project] = "tenant-a"
    declaration = cleanup.freeze(backend, routes, ha=True)
    plan = NS(
        project_id="project",
        gateway_name="gateway",
        digest="e" * 64,
        enforced_restore=declaration,
        compute=(),
        routes=routes,
    )
    with pytest.raises(RuntimeError, match="owned route removal"):
        cleanup.execute(backend, plan)
    for r in routes:
        del cloud.routes[r.route_id]
    original_table = cloud.subnets["unrelated"].spec.route_table_id
    cloud.subnets["unrelated"].spec.route_table_id = cloud.subnets["selected"].spec.route_table_id
    with pytest.raises(RuntimeError, match="consumer scope"):
        cleanup.execute(backend, plan)
    cloud.subnets["unrelated"].spec.route_table_id = original_table
    cloud.routes["foreign"].metadata.name = "drift"
    with pytest.raises(RuntimeError, match="predecessor drifted"):
        cleanup.execute(backend, plan)
    cloud.routes["foreign"].metadata.name = "vpngw-customer-route"
    if lost:
        cloud.lose = "CreateRouteRequest"
        with pytest.raises(TimeoutError):
            cleanup.execute(backend, plan)
    cleanup.execute(backend, plan)
    cleanup.verify(backend, plan)
    cleanup.retire(backend, plan)
    effects = deepcopy(cloud.effects)
    cleanup.execute(backend, plan)
    cleanup.retire(backend, plan)
    assert cloud.effects == effects
    assert journal.snapshot()["transaction"] is None
    assert journal.snapshot()["bindings"] == {"destroyed_enforcement": plan.digest}
    from nebius_vpngw.deploy import ha_to_ordinary_routes as reverse

    monkeypatch.setattr(reverse, "TableJournal", lambda *args: journal)
    assert reverse.observe("project", "gateway", None, (), {}) is None
    table = cloud.subnets["selected"].spec.route_table_id
    restored = [r for r in cloud.routes.values() if r.metadata.parent_id == table]
    assert len(restored) == 1 and restored[0].spec.next_hop.default_egress_gateway


@pytest.mark.parametrize("copying", ["default-egress"], indirect=True)
@pytest.mark.parametrize("retain", [True, False])
def test_ordinary_enforcement_converts_to_ha_with_original_egress_history(
    copying, tmp_path, monkeypatch, retain
):
    import json

    from nebius_vpngw.deploy.enforced_predecessors import augment
    from nebius_vpngw.deploy.ha_enforced_tables import TableJournal, Transition, freeze
    from nebius_vpngw.deploy.ordinary_route_migration import KEY, SCHEMA
    from nebius_vpngw.deploy.route_manager import NebiusSDKRouteBackend
    from nebius_vpngw.schema import VMHARouteTarget

    cloud, ordinary, original, read = copying
    policy = Policy(
        (Connection("peer", "static", 0, (), ("192.168.1.0/24",), 1),),
        ("10.0.0.0/16",),
        enforced=(
            {
                "connection": "peer",
                "source_subnets": ["10.0.1.0/24"],
                "destinations": ["0.0.0.0/0"],
            },
        ),
    )

    def observe():
        result = read()
        result["infrastructure"]["enforced_sources"] = {"peer": ["selected"]}
        return result

    observed = observe()
    initial = inspect(
        project="project",
        gateway="gateway",
        policy=policy,
        learned={},
        allocations={0: "allocation"},
        active_tables=("source",),
        routes=observed["routes"],
        ownership={},
        infrastructure=observed["infrastructure"],
        private_copies=("selected",),
    )
    initial = augment(convert(initial, original["conversions"]), observed, {})
    execute(cloud_client(), ordinary, initial, approval="a" * 64, observe=observe)
    captured = {KEY: json.dumps({"schema": SCHEMA, "sources": {"node": ordinary.snapshot()}})}
    monkeypatch.setattr(
        NebiusSDKRouteBackend,
        "_raw_routes",
        lambda self, table, **_kw: _routes(
            r for r in cloud.routes.values() if r.metadata.parent_id == table
        ),
    )
    journal = TableJournal("project", "gateway", root=tmp_path / "ha-tables")

    def plan(desired, previous, ordinary_state=None):
        table = cloud.subnets["selected"].spec.route_table_id
        return freeze(
            project="project",
            gateway="gateway",
            cluster="cluster",
            allocation="ha-allocation",
            targets=(
                VMHARouteTarget(
                    project_id="project",
                    network_id="network",
                    workload_subnet_id="selected",
                    route_table_id=table,
                ),
            ),
            subnets=_seen(cloud.subnets),
            routes={
                table: _routes(r for r in cloud.routes.values() if r.metadata.parent_id == table)
            },
            consumers={
                table: {s for s, obj in cloud.subnets.items() if obj.spec.route_table_id == table}
            },
            desired=desired,
            previous=previous,
            ordinary=ordinary_state,
            static_prefixes=frozenset({"192.168.1.0/24"}),
        )

    frozen = plan({"selected": ["0.0.0.0/0"]} if retain else {}, {}, ordinary.snapshot())
    effects = deepcopy(cloud.effects)
    with pytest.raises(RuntimeError, match="handoff authority"):
        Transition(cloud_client(), journal, frozen, allocation="ha-allocation")
    tampered = deepcopy(frozen)
    next(iter(tampered["ordinary_sources"].values()))["name"] = "changed"
    with pytest.raises(RuntimeError, match="creation receipts"):
        Transition(
            cloud_client(),
            journal,
            tampered,
            allocation="ha-allocation",
            ordinary_bindings=captured,
        )
    assert cloud.effects == effects
    owner = Transition(
        cloud_client(), journal, frozen, allocation="ha-allocation", ordinary_bindings=captured
    )
    old_table = cloud.subnets["selected"].spec.route_table_id
    owner.prepare(admit=lambda: None)
    assert cloud.subnets["selected"].spec.route_table_id == old_table
    owner.cutover(quiescent=lambda: None)
    bound = owner.commit()
    assert bound["retired_routes"]
    if retain:
        disabled = plan({}, bound)
        owner = Transition(cloud_client(), journal, disabled, allocation="ha-allocation")
        owner.prepare(admit=lambda: None)
        owner.cutover(quiescent=lambda: None)
        bound = owner.commit()
    assert not bound["predecessors"]
    table = cloud.subnets["selected"].spec.route_table_id
    rows = {
        r.spec.destination.cidr: r for r in cloud.routes.values() if r.metadata.parent_id == table
    }
    assert set(rows) == {"0.0.0.0/0", "192.168.1.0/24"}
    assert rows["0.0.0.0/0"].spec.next_hop.default_egress_gateway
    assert rows["192.168.1.0/24"].spec.next_hop.allocation.id == "ha-allocation"
    assert dict(rows["0.0.0.0/0"].metadata.labels) == dict(cloud.routes["foreign"].metadata.labels)


@pytest.mark.parametrize("copying", ["default-egress"], indirect=True)
@pytest.mark.parametrize("retain", [True, False])
def test_ha_to_ordinary_preserves_original_predecessor_and_exact_copy_authority(
    copying, tmp_path, monkeypatch, retain
):
    from nebius_vpngw.deploy import ha_to_ordinary_routes as reverse
    from nebius_vpngw.deploy.enforced_predecessors import augment
    from nebius_vpngw.deploy.ha_enforced_tables import TableJournal, Transition, freeze
    from nebius_vpngw.deploy.ordinary_route_command import _observe_plan
    from nebius_vpngw.deploy.route_manager import NebiusSDKRouteBackend
    from nebius_vpngw.deploy.vm_ha_routes import ManagedRouteKind
    from nebius_vpngw.schema import VMHARouteTarget

    cloud, ordinary, _, read = copying
    monkeypatch.setattr(
        NebiusSDKRouteBackend,
        "_raw_routes",
        lambda self, table, **_kw: _routes(
            r for r in cloud.routes.values() if r.metadata.parent_id == table
        ),
    )
    journal = TableJournal("project", "gateway", root=tmp_path / "ha-tables")
    monkeypatch.setattr(reverse, "TableJournal", lambda project, gateway: journal)
    target = VMHARouteTarget(
        project_id="project",
        network_id="network",
        workload_subnet_id="selected",
        route_table_id="source",
    )
    frozen = freeze(
        project="project",
        gateway="gateway",
        cluster="cluster",
        allocation="ha-allocation",
        targets=(target,),
        subnets=_seen(cloud.subnets),
        routes={"source": _routes(cloud.routes.values())},
        consumers={"source": set(cloud.subnets)},
        desired={"selected": ["0.0.0.0/0"]},
        previous={},
    )
    owner = Transition(cloud_client(), journal, frozen, allocation="ha-allocation")
    owner.prepare(admit=lambda: None)
    owner.cutover(quiescent=lambda: None)
    bound = owner.commit()
    target = VMHARouteTarget.model_validate(bound["targets"][0])
    cloud.routes["ha-static"] = vpc.Route(
        metadata=common.ResourceMetadata(
            id="ha-static",
            parent_id=target.route_table_id,
            name="ha-static",
            resource_version=1,
            labels=NebiusSDKRouteBackend._authority_labels(
                cluster_id="cluster",
                allocation_id="ha-allocation",
                route_target=target,
                route_kind=ManagedRouteKind.STATIC,
            ),
        ),
        spec=vpc.RouteSpec(
            destination=vpc.DestinationMatch(cidr="192.168.1.0/24"),
            next_hop=vpc.NextHop(allocation=vpc.AllocationNextHop(id="ha-allocation")),
        ),
    )
    connection = Connection("peer", "static", 0, (), ("192.168.1.0/24",), 1)
    policy = Policy(
        (connection,),
        ("10.0.0.0/16",),
        enforced=(
            {
                "connection": "peer",
                "source_subnets": ["10.0.1.0/24"],
                "destinations": ["0.0.0.0/0"],
            },
        )
        if retain
        else (),
    )

    def observation():
        value = read()
        if policy.enforced:
            value["infrastructure"]["enforced_sources"] = {"peer": ["selected"]}
        return value

    first = observation()
    authority = reverse.observe(
        "project",
        "gateway",
        ordinary.snapshot(),
        first["infrastructure"]["targets"],
        first["routes"],
    )
    for field in ("source_sha256", "predecessors", "targets"):
        altered = deepcopy(authority)
        altered[field] = "f" * 64 if field == "source_sha256" else {}
        with pytest.raises(RuntimeError, match="HA conversion"):
            reverse.verify(altered)
    subnet = cloud.subnets["selected"]
    conversion = {
        "selected": {
            "source": target.route_table_id,
            "routes": copy_inventory(first["routes"][target.route_table_id]),
            "subnets": {
                "selected": request_record(
                    PreparedRequest(
                        vpc.UpdateSubnetRequest(
                            metadata=clone(subnet.metadata), spec=clone(subnet.spec)
                        )
                    )
                )
            },
        }
    }
    plan, unknown = _observe_plan(
        NS(journal=ordinary, force_copy=False, isolate_tables=True),
        {
            **first,
            "policy": policy,
            "active_tables": (target.route_table_id,),
            "conversion_requests": conversion,
            "ha_conversion": authority,
        },
        defer_bgp=True,
    )
    assert not unknown and not any(
        r["type"] == "DeleteRouteRequest" for r in plan["requests"].values()
    )
    cloud.lose = "UpdateSubnetRequest"
    with pytest.raises(TimeoutError):
        execute(cloud_client(), ordinary, plan, approval="c" * 64, observe=observation)
    interrupted = observation()
    assert (
        reverse.observe(
            "project",
            "gateway",
            ordinary.snapshot(),
            interrupted["infrastructure"]["targets"],
            interrupted["routes"],
        )
        == authority
    )
    execute(cloud_client(), ordinary, plan, approval="c" * 64, observe=observation)
    after = observation()
    assert (
        reverse.observe(
            "project",
            "gateway",
            ordinary.snapshot(),
            after["infrastructure"]["targets"],
            after["routes"],
        )
        is None
    )
    current = cloud.subnets["selected"].spec.route_table_id
    assert current != target.route_table_id
    assert cloud.routes["ha-static"].spec.next_hop.allocation.id == "ha-allocation"
    if retain:
        policy = Policy((connection,), ("10.0.0.0/16",))
        after = observation()
        disabled = inspect(
            project="project",
            gateway="gateway",
            policy=policy,
            learned={},
            allocations={0: "allocation"},
            active_tables=(current,),
            routes=after["routes"],
            ownership=ordinary.inventory(),
            infrastructure=after["infrastructure"],
        )
        disabled = augment(disabled, after, ordinary.enforced_predecessors())
        execute(cloud_client(), ordinary, disabled, approval="d" * 64, observe=observation)
    rows = {
        r.spec.destination.cidr: r for r in cloud.routes.values() if r.metadata.parent_id == current
    }
    assert set(rows) == {"0.0.0.0/0", "192.168.1.0/24"}
    assert rows["0.0.0.0/0"].spec.next_hop.default_egress_gateway
    assert rows["192.168.1.0/24"].spec.next_hop.allocation.id == "allocation"
    assert not ordinary.enforced_predecessors()


@pytest.mark.parametrize("copying", ["default-egress"], indirect=True)
@pytest.mark.parametrize("lose_reply", [False, True])
def test_ha_preparation_admits_only_receipted_allocation_revision(
    copying, tmp_path, monkeypatch, lose_reply
):
    from dataclasses import replace

    from nebius_vpngw.deploy import ha_enforced_preparation as preparation
    from nebius_vpngw.deploy.ha_enforced_tables import TableJournal, Transition, freeze
    from nebius_vpngw.deploy.route_manager import NebiusSDKRouteBackend
    from nebius_vpngw.deploy.vm_ha_lifecycle import (
        _validate_successor,
        normalize_vm_ha_observation,
    )
    from nebius_vpngw.deploy.vm_manager import VMManager
    from nebius_vpngw.schema import VMHARouteTarget

    cloud, _, _, _ = copying
    monkeypatch.setattr(
        NebiusSDKRouteBackend,
        "_raw_routes",
        lambda self, table, **_kw: _routes(
            r for r in cloud.routes.values() if r.metadata.parent_id == table
        ),
    )
    journal = TableJournal("project", "gateway", root=tmp_path / "ha-tables")
    monkeypatch.setattr(
        preparation, "TableJournal", lambda *args: TableJournal(*args, root=tmp_path / "ha-tables")
    )
    target = VMHARouteTarget(
        project_id="project",
        network_id="network",
        workload_subnet_id="selected",
        route_table_id="source",
    )
    plan = freeze(
        project="project",
        gateway="gateway",
        cluster="cluster",
        allocation="allocation",
        targets=(target,),
        subnets=_seen(cloud.subnets),
        routes={"source": _routes(cloud.routes.values())},
        consumers={"source": set(cloud.subnets)},
        desired={"selected": ["198.18.0.0/24", "198.19.0.0/24"]},
        previous={},
    )
    owner = Transition(cloud_client(), journal, plan, allocation="allocation")

    def observe():
        value = _ha_table_observation(owner, cloud)
        references = sum(
            getattr(r.spec.next_hop.allocation, "id", None) == "allocation"
            for r in cloud.routes.values()
        )
        value["shared_allocation"]["resource_revision"] = str(1 + references)
        return value

    original = _ha_table_resume_state(owner, cloud)
    original = replace(
        original,
        transaction=replace(
            original.transaction, observation=normalize_vm_ha_observation(observe())
        ),
    )
    lifecycle = NS(state=original)
    transitions = []

    def transition(after):
        _validate_successor(lifecycle.state, after)
        transitions.append((lifecycle.state, after))
        lifecycle.state = after

    lifecycle.transition = transition
    manager = VMManager(project_id="project", region="eu-north1")
    manager._vm_ha_journal = lifecycle
    monkeypatch.setattr(manager, "_get_client", lambda: cloud_client())
    monkeypatch.setattr(manager, "observe_vm_ha_migration_state", lambda *args: observe())
    monkeypatch.setattr(manager, "_stable_vm_ha_effect_observation", observe)
    if lose_reply:

        def lose_first_reference(kind):
            copies = [r for r in cloud.routes.values() if r.metadata.parent_id != "source"]
            if (
                kind == "CreateRouteRequest"
                and copies
                and not any(
                    getattr(r.spec.next_hop.allocation, "id", None) == "allocation" for r in copies
                )
            ):
                cloud.lose = kind

        cloud.before = lose_first_reference
        with pytest.raises(TimeoutError, match="acknowledgement timed out"):
            owner.prepare(admit=lambda: manager._verify_vm_ha_transaction_preconditions(NS(), []))
        cloud.before = None
    owner.prepare(admit=lambda: manager._verify_vm_ha_transaction_preconditions(NS(), []))
    assert lifecycle.state.transaction.observation == normalize_vm_ha_observation(observe())
    verification_calls = []
    original_verify = owner.verify

    def verify(**kwargs):
        verification_calls.append(kwargs)
        return original_verify(**kwargs)

    monkeypatch.setattr(owner, "verify", verify)
    before_effects = list(cloud.effects)
    owner.prepare(admit=lambda: manager._verify_vm_ha_transaction_preconditions(NS(), []))
    assert cloud.effects == before_effects
    assert verification_calls == [dict(attached=False, uncertain=True), dict(attached=False)]
    assert len(transitions) == 2
    assert all(kind != "UpdateSubnetRequest" for kind, _ in cloud.effects)
    before, after = transitions[0]
    import json

    proof = json.loads(dict(after.transaction.resource_bindings)[preparation.PROOF_KEY])
    observation = observe()
    for field, value in (
        ("allocation_id", "foreign"),
        ("owner", {"compute_id": "foreign"}),
        ("resource_revision", "0"),
    ):
        drift = deepcopy(observation)
        drift["shared_allocation"][field] = value
        with pytest.raises(ValueError, match="unrelated"):
            preparation.successor(before, proof=proof, observation=drift)
    invalid = deepcopy(proof)
    invalid["references"] = {}
    with pytest.raises(ValueError, match="reference readback"):
        preparation.successor(before, proof=invalid, observation=observation)
    with pytest.raises(ValueError, match="expanded"):
        _validate_successor(before, replace(after, route_runtime_id="foreign"))
    # Even a valid journal cannot admit a foreign candidate route or consumer.
    cloud.subnets["unrelated"].spec.route_table_id = owner.targets()[0].route_table_id
    lifecycle.state = before
    with pytest.raises(RuntimeError, match="consumer"):
        preparation.reconcile(manager, observation)
    assert lifecycle.state == before


def _fault_rollback_transport(
    monkeypatch, *, update=None, get_operation=None, list_operations=None
):
    """Inject faults at the originating SubnetService SDK boundary."""
    original = vpc.SubnetServiceClient

    def service(sdk):
        subnet = original(sdk)
        if update is not None:
            submit = subnet.update
            subnet.update = lambda request, **options: update(submit, request, **options)
        if get_operation is not None or list_operations is not None:
            endpoint = subnet.operation_service()
            if get_operation is not None:
                endpoint.get = get_operation
            if list_operations is not None:
                listing = endpoint.list
                endpoint.list = lambda request, **options: list_operations(
                    listing, request, **options
                )
            subnet.operation_service = lambda: endpoint
        return subnet

    monkeypatch.setattr(vpc, "SubnetServiceClient", service)


@pytest.mark.parametrize("failure", ["rejected", "failed", "failed-after-restart"])
@pytest.mark.parametrize("drift", [False, True])
def test_proven_rollback_failure_releases_writer_without_adopting_drift(
    completed_rollback, monkeypatch, tmp_path, failure, drift
):
    import json

    from nebius_vpngw.deploy import ordinary_route_rollback as rollback
    from nebius_vpngw.nebius.errors import SubmissionRejected

    state, journal = completed_rollback
    scope = {"project": "project", "gateway": "gateway"}
    (path,) = rollback.export_rollbacks(tmp_path / "rollback", **scope)
    keys = []
    effects = len(state.effects)
    pending = failure == "failed-after-restart"

    def update(submit, request, **options):
        assert options["retries"] == 0
        key = dict(options["metadata"])["x-idempotency-key"]
        keys.append(key)
        if key != keys[0]:
            return submit(request, **options)
        if drift:
            state.subnets["selected"].metadata.resource_version += 1

        def reject():
            raise RequestError(NS(code=StatusCode.FAILED_PRECONDITION))

        def interrupt():
            raise KeyboardInterrupt

        if failure == "rejected":
            return NS(wait=reject)
        operation = NS(
            id="op-rollback-failed",
            request=request,
            resource_id="selected",
            done=lambda: not pending,
            successful=lambda: False,
            sync_wait=interrupt,
        )
        state.operations[key] = operation
        return NS(wait=lambda: operation)

    _fault_rollback_transport(monkeypatch, update=update)
    if pending:
        with pytest.raises(KeyboardInterrupt):
            rollback.restore(path, **scope)
        pending = False
        with pytest.raises(RuntimeError, match="did not succeed"):
            rollback.restore(path, **scope)
        assert state.subnet_polls[-1:] == ["op-rollback-failed"]
    elif failure == "rejected":
        with pytest.raises(SubmissionRejected):
            rollback.restore(path, **scope)
    else:
        with pytest.raises(RuntimeError, match="did not succeed"):
            rollback.restore(path, **scope)

    ledger = rollback.RollbackJournal(journal)
    failed = ledger.snapshot()
    archives = list((ledger.root / "history").glob("*.json"))
    assert len(state.effects) == effects
    expected = "rejected" if failure == "rejected" else "superseded" if drift else "failed"
    assert failed["transaction"]["failure"] == expected
    assert failed["transaction"]["restored_revision"] is None
    assert len(archives) == 1 and json.loads(archives[0].read_text()) == failed
    rollback.require_no_pending_rollback(**scope)
    if drift:
        with pytest.raises(RuntimeError, match="revision changed"):
            rollback.restore(path, **scope)
        assert len(keys) == 1
        return
    assert rollback.restore(path, **scope) == "selected"
    assert len(keys) == 2 and keys[0] != keys[1]
    assert len(state.effects) == effects + 1


def test_rollback_same_key_replay_rejection_cannot_close_legacy_uncertain_intent(
    completed_rollback, monkeypatch, tmp_path
):
    from nebius_vpngw.deploy import ordinary_route_rollback as rollback
    from nebius_vpngw.nebius.errors import SubmissionRejected

    state, journal = completed_rollback
    scope = {"project": "project", "gateway": "gateway"}
    (path,) = rollback.export_rollbacks(tmp_path / "rollback", **scope)
    keys = []
    effects = len(state.effects)

    def update(_submit, _request, **options):
        keys.append(dict(options["metadata"])["x-idempotency-key"])

        def wait():
            if len(keys) == 1:
                raise TimeoutError("no acknowledgement")
            raise RequestError(NS(code=StatusCode.FAILED_PRECONDITION))

        return NS(wait=wait)

    _fault_rollback_transport(monkeypatch, update=update)
    with pytest.raises(TimeoutError, match="acknowledgement"):
        rollback.restore(path, **scope)
    ledger = rollback.RollbackJournal(journal)
    with ledger:
        ledger.state["transaction"].pop("attempt")
        ledger.save()
    pending = ledger.snapshot()
    with pytest.raises(SubmissionRejected):
        rollback.restore(path, **scope)
    assert keys == [pending["transaction"]["key"]] * 2
    assert ledger.snapshot() == pending
    assert len(state.effects) == effects
    with pytest.raises(RuntimeError, match="Resume the pending"):
        rollback.require_no_pending_rollback(**scope)


@pytest.mark.parametrize(
    ("evidence", "message"),
    [
        ("exact", None),
        ("missing", "lacks exact terminal VPC history"),
        ("wrong_resource", "lacks exact terminal VPC history"),
        ("wrong_request", "lacks exact terminal VPC history"),
        ("pending", "lacks exact terminal VPC history"),
        ("failed", "did not succeed"),
        ("duplicate", "operation history"),
        ("no_readback", "restored attachment is unverified"),
        ("lookup_timeout", "lookup timed out"),
    ],
)
def test_rollback_unsupported_get_requires_exact_subnet_history_and_readback(
    completed_rollback, monkeypatch, tmp_path, evidence, message
):
    from nebius_vpngw.deploy import ordinary_route_rollback as rollback

    state, journal = completed_rollback
    scope = {"project": "project", "gateway": "gateway"}
    (path,) = rollback.export_rollbacks(tmp_path / "rollback", **scope)
    original_subnet = clone(state.subnets["selected"])

    def made_pending(operation):
        def interrupt():
            raise KeyboardInterrupt

        operation.done = lambda: False
        operation.sync_wait = interrupt

    state.wait_on_subnet = made_pending
    with pytest.raises(KeyboardInterrupt):
        rollback.restore(path, **scope)
    state.wait_on_subnet = None
    ledger = rollback.RollbackJournal(journal)
    pending = ledger.snapshot()
    operation_id = pending["transaction"]["operation_id"]
    submissions = list(state.submissions)
    listed = []
    looked_up = []

    def get(request, **_options):
        looked_up.append(request.id)

        def wait():
            if evidence == "lookup_timeout":
                raise TimeoutError("operation lookup interrupted")
            raise RequestError(NS(code=StatusCode.UNIMPLEMENTED))

        return NS(wait=wait)

    def list_history(listing, request, **options):
        listed.append(request.resource_id)
        response = listing(request, **options).wait()
        row = next(item for item in response.operations if item.id == operation_id)
        if evidence == "missing":
            response.operations.remove(row)
        elif evidence == "wrong_resource":
            row.__pb2_message__.resource_id = "foreign-subnet"
        elif evidence == "wrong_request":
            wrong = vpc.UpdateSubnetRequest(
                metadata=original_subnet.metadata, spec=original_subnet.spec
            )
            row.__pb2_message__.request.Pack(wrong.__pb2_message__)
        elif evidence == "pending":
            row.__pb2_message__.ClearField("status")
        elif evidence == "failed":
            row.__pb2_message__.status.code = 13
        elif evidence == "duplicate":
            response.operations.append(row)
        return NS(wait=lambda: response)

    _fault_rollback_transport(monkeypatch, get_operation=get, list_operations=list_history)
    if evidence in {"no_readback", "failed"}:
        state.subnets["selected"] = original_subnet
    if message is None:
        assert rollback.restore(path, **scope) == "selected"
        rollback.require_no_pending_rollback(**scope)
    elif evidence == "failed":
        with pytest.raises(RuntimeError, match=message):
            rollback.restore(path, **scope)
        assert ledger.snapshot()["transaction"] == {**pending["transaction"], "failure": "failed"}
        rollback.require_no_pending_rollback(**scope)
    else:
        with pytest.raises((RuntimeError, TimeoutError), match=message):
            rollback.restore(path, **scope)
        assert ledger.snapshot() == pending
        with pytest.raises(RuntimeError, match="Resume the pending"):
            rollback.require_no_pending_rollback(**scope)
    assert looked_up == [operation_id]
    assert listed == ([] if evidence == "lookup_timeout" else ["selected"])
    assert state.submissions == submissions
