"""Plain VM-HA converts every non-isolated workload table through the HA table plan.

REQ-048 / D4, stage 4a-ii: each managed workload subnet uses its own route
table, not the VPC default and used by no other subnet. Plain VM-HA (no
enforced routing) reuses the enforced HA table plan with empty ``desired``.
Redistributed routes are the platform's and the live owner's BGP-kind routes
churn until both writers stop; neither may block the plan. Fakes only: real
SDK messages and scripted service clients.
"""

from __future__ import annotations

import json
from types import SimpleNamespace as NS
from typing import Any, cast

import grpc
import pytest
from nebius.aio.service_error import RequestError, RequestStatusExtended
from nebius.api.nebius.common import v1 as common
from nebius.api.nebius.vpc import v1 as vpc
from tests.route_fixtures import (
    simulated_route_is_redistributed,
    simulated_route_status,
    simulated_subnet_status,
)
from tests.sdk_boundary import cloud_client
from tests.unit.test_nebius_quotas import REGION, ROUTES, TABLES, TENANT, FakeQuotas

from nebius_vpngw.apply_approval import digest
from nebius_vpngw.deploy import ha_enforced_inventory as inventory
from nebius_vpngw.deploy import ordinary_route_ownership, vm_ha_routes
from nebius_vpngw.deploy.ha_enforced_resume import admit
from nebius_vpngw.deploy.ha_enforced_tables import TableJournal, Transition, freeze
from nebius_vpngw.deploy.ordinary_route_ownership import snapshot
from nebius_vpngw.deploy.recovery import RouteConversionBlocked
from nebius_vpngw.deploy.route_manager import NebiusSDKRouteBackend
from nebius_vpngw.deploy.vm_ha_lifecycle import normalize_vm_ha_observation
from nebius_vpngw.deploy.vm_ha_routes import ManagedRouteKind
from nebius_vpngw.nebius import observations
from nebius_vpngw.nebius.errors import SubmissionUncertain
from nebius_vpngw.nebius.mutations import clone_nebius_sdk_message as clone
from nebius_vpngw.nebius.mutations import message_digest
from nebius_vpngw.schema import VMHARouteTarget

PROJECT, FOREIGN, NETWORK = "project", "project-other", "network"
DEFAULT, CLUSTER, ALLOCATION, GATEWAY = "default-table", "cluster", "allocation", "gateway"
INVENTORY_CROSSED = "HA table inventory crossed exact project and network authority"
REVISION = "/shared_allocation/resource_revision"


def _status(code: grpc.StatusCode) -> RequestError:
    return RequestError(RequestStatusExtended(code, "message", [], "request", "trace", []))


def _meta(identifier, parent=PROJECT, name=None, labels=None):
    return common.ResourceMetadata(
        id=identifier,
        parent_id=parent,
        name=name or identifier,
        labels=labels or {},
        resource_version=1,
    )


class World:
    """One VPC: route tables, subnets and routes, with the platform's behavior."""

    def __init__(self) -> None:
        self.tables: dict[str, Any] = {}
        self.subnets: dict[str, Any] = {}
        self.routes: dict[str, Any] = {}
        self.operations: dict[str, Any] = {}
        self.effects: list[tuple[str, str]] = []
        # The platform adds the network's redistributed routes to a new table
        # on its own; ``lagging`` models it not having done so yet.
        self.lagging = False
        # Called with the route id before a delete takes effect; may delete
        # the route itself and raise, to model a lost or failed response.
        self.on_delete: Any = None
        # Request type -> an error (or ``request -> error | None``) the cloud
        # raises before the request has any effect, as a permission or quota
        # check does.
        self.refuse: dict[str, Any] = {}
        # Every route id that ever referenced the shared allocation.
        self.referencing: set[str] = set()
        self.table(DEFAULT)
        self.subnet("gw", "10.0.0.0/24", table="gw-table", name="vpngw-subnet")

    def table(self, identifier, parent=PROJECT):
        self.tables[identifier] = vpc.RouteTable(
            metadata=_meta(identifier, parent), spec=vpc.RouteTableSpec(network_id=NETWORK)
        )
        for number, route in enumerate(self.platform()):
            self.redistributed(f"{identifier}-platform-{number}", identifier, route)

    def subnet(self, identifier, cidr, *, table="", parent=PROJECT, name=None):
        if table and table not in self.tables:
            self.table(table, parent)
        self.subnets[identifier] = vpc.Subnet(
            metadata=_meta(identifier, parent, name),
            spec=vpc.SubnetSpec(
                network_id=NETWORK,
                route_table_id=table,
                ipv4_private_pools=vpc.IPv4PrivateSubnetPools(
                    pools=[vpc.SubnetPool(cidrs=[vpc.SubnetCidr(cidr=cidr)])]
                ),
            ),
            status=simulated_subnet_status(cidr),
        )

    def effective(self, identifier) -> str:
        return self.subnets[identifier].spec.route_table_id or DEFAULT

    def subnet_view(self, identifier):
        subnet = clone(self.subnets[identifier])
        subnet.status.route_table = vpc.SubnetAssociatedRouteTable(
            id=self.effective(identifier), default=not subnet.spec.route_table_id
        )
        return subnet

    def table_view(self, identifier):
        table = clone(self.tables[identifier])
        table.status.default = identifier == DEFAULT
        table.status.assignment = vpc.RouteTableAssignment(
            subnets=[s for s in self.subnets if self.effective(s) == identifier]
        )
        return table

    def static(self, identifier, table, cidr, *, hop="customer-next-hop", labels=None):
        self.routes[identifier] = vpc.Route(
            metadata=_meta(identifier, table, labels=labels or {"customer": "keep"}),
            spec=vpc.RouteSpec(
                destination=vpc.DestinationMatch(cidr=cidr),
                next_hop=vpc.NextHop(allocation=vpc.AllocationNextHop(id=hop)),
            ),
        )

    def owned(self, identifier, subnet, cidr, kind=ManagedRouteKind.BGP, *, allocation=ALLOCATION):
        table = self.effective(subnet)
        labels = NebiusSDKRouteBackend._authority_labels(
            cluster_id=CLUSTER,
            allocation_id=allocation,
            route_target=self.target(subnet),
            route_kind=kind,
        )
        self.static(identifier, table, cidr, hop=allocation, labels=labels)

    def redistributed(self, identifier, table, cidr):
        self.routes[identifier] = vpc.Route(
            metadata=_meta(identifier, table, "platform-redistributed"),
            spec=vpc.RouteSpec(
                destination=vpc.DestinationMatch(cidr=cidr),
                next_hop=vpc.NextHop(default_egress_gateway=True),
            ),
            status=simulated_route_status("redistributed"),
        )

    def platform(self) -> list[str]:
        return sorted(
            {
                r.spec.destination.cidr
                for r in self.routes.values()
                if simulated_route_is_redistributed(r)
            }
        )

    def populate(self, tables) -> None:
        """The platform catches up: every table holds every redistributed route."""
        for table in tables:
            present = {
                r.spec.destination.cidr
                for r in self.routes.values()
                if r.metadata.parent_id == table and simulated_route_is_redistributed(r)
            }
            for number, cidr in enumerate(self.platform()):
                if cidr not in present:
                    self.redistributed(f"{table}-late-{number}", table, cidr)

    def target(self, subnet) -> VMHARouteTarget:
        return VMHARouteTarget(
            project_id=PROJECT,
            network_id=NETWORK,
            workload_subnet_id=subnet,
            route_table_id=self.effective(subnet),
        )

    def in_table(self, table) -> list[Any]:
        return [r for r in self.routes.values() if r.metadata.parent_id == table]

    def allocation_revision(self) -> str:
        """Nebius advances the shared allocation's revision on every create and
        delete of a route that references it: one plus each seen, plus each gone."""
        current = {
            i
            for i, r in self.routes.items()
            if getattr(r.spec.next_hop.allocation, "id", None) == ALLOCATION
        }
        self.referencing |= current
        return str(1 + len(self.referencing) + len(self.referencing - current))


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> World:
    w = World()

    def reply(value):
        return NS(wait=lambda: value)

    def mutate(request, **kwargs):
        key = dict(kwargs["metadata"])["x-idempotency-key"]
        kind = type(request).__name__
        refusal = w.refuse.get(kind)
        error = refusal(request) if callable(refusal) else refusal
        if error is not None:
            raise error
        if key not in w.operations:
            identifier = "created-" + str(len(w.effects))
            if kind == "CreateRouteTableRequest":
                # Route table names are unique per project.
                if any(
                    t.metadata.parent_id == request.metadata.parent_id
                    and t.metadata.name == request.metadata.name
                    for t in w.tables.values()
                ):
                    raise _status(grpc.StatusCode.ALREADY_EXISTS)
                w.tables[identifier] = vpc.RouteTable(
                    metadata=_meta(identifier, request.metadata.parent_id, request.metadata.name),
                    spec=clone(request.spec),
                )
                if not w.lagging:
                    w.populate((identifier,))
            elif kind == "CreateRouteRequest":
                assert not any(
                    r.spec.destination.cidr == request.spec.destination.cidr
                    for r in w.in_table(request.metadata.parent_id)
                )
                w.routes[identifier] = vpc.Route(
                    metadata=_meta(
                        identifier,
                        request.metadata.parent_id,
                        request.metadata.name,
                        dict(request.metadata.labels),
                    ),
                    spec=clone(request.spec),
                )
            elif kind == "UpdateSubnetRequest":
                identifier = request.metadata.id
                stored = w.subnets[identifier]
                assert request.metadata.resource_version == stored.metadata.resource_version
                stored.spec = clone(request.spec)
                stored.metadata.resource_version += 1
            elif kind == "DeleteRouteRequest":
                identifier = request.id
                if w.on_delete is not None:
                    w.on_delete(identifier)
                if identifier not in w.routes:
                    raise _status(grpc.StatusCode.NOT_FOUND)
                del w.routes[identifier]
            else:
                raise AssertionError(kind)
            w.effects.append((kind, identifier))
            w.operations[key] = NS(
                id="op-" + str(len(w.effects)),
                resource_id=identifier,
                done=lambda: True,
                successful=lambda: True,
                sync_wait=lambda **_kwargs: None,
            )
        return reply(w.operations[key])

    def operation_service():
        return NS(
            get=lambda request, **_kw: reply(
                next(op for op in w.operations.values() if op.id == request.id)
            )
        )

    def pages(items):
        return reply(NS(items=items, next_page_token=""))

    def get_table(request, **_kw):
        if request.id not in w.tables:
            raise _status(grpc.StatusCode.NOT_FOUND)
        return reply(w.table_view(request.id))

    def get_route(request, **_kw):
        if request.id not in w.routes:
            raise _status(grpc.StatusCode.NOT_FOUND)
        return reply(clone(w.routes[request.id]))

    monkeypatch.setattr(
        vpc,
        "SubnetServiceClient",
        lambda _sdk: NS(
            get=lambda request, **_kw: reply(w.subnet_view(request.id)),
            list_by_network=lambda request, **_kw: pages(
                [w.subnet_view(s) for s in w.subnets if request.network_id == NETWORK]
            ),
            update=mutate,
            operation_service=operation_service,
        ),
    )
    monkeypatch.setattr(
        vpc,
        "RouteTableServiceClient",
        lambda _sdk: NS(
            get=get_table,
            create=mutate,
            operation_service=operation_service,
        ),
    )
    monkeypatch.setattr(
        vpc,
        "RouteServiceClient",
        lambda _sdk: NS(
            list=lambda request, **_kw: pages([clone(r) for r in w.in_table(request.parent_id)]),
            get=get_route,
            create=mutate,
            delete=mutate,
            operation_service=operation_service,
        ),
    )
    monkeypatch.setattr(
        vpc,
        "NetworkServiceClient",
        lambda _sdk: NS(
            get=lambda request, **_kw: reply(
                vpc.Network(
                    metadata=_meta(request.id),
                    status=vpc.NetworkStatus(default_route_table_id=DEFAULT),
                )
            )
        ),
    )
    return w


def _plan(
    world: World,
    selected: tuple[str, ...],
    *,
    desired: dict | None = None,
    previous: dict | None = None,
    defaults: bool = True,
) -> dict | None:
    targets = tuple(world.target(s) for s in sorted(selected))
    subnets = {
        s: observations.subnet(world.subnet_view(s), retain_source=True) for s in world.subnets
    }
    routes = {}
    for t in world.tables:
        observed_routes = []
        for r in world.in_table(t):
            observed_routes.append(observations.route(r, retain_source=True))
        routes[t] = tuple(observed_routes)
    return freeze(
        project=PROJECT,
        gateway=GATEWAY,
        cluster=CLUSTER,
        allocation=ALLOCATION,
        targets=targets,
        subnets=subnets,
        routes=routes,
        consumers={t: {s for s in world.subnets if world.effective(s) == t} for t in world.tables},
        desired=desired or {},
        previous=previous or {},
        default_tables=frozenset({DEFAULT}) if defaults else frozenset(),
    )


def _owner(world: World, tmp_path, plan: dict) -> Transition:
    return Transition(
        cloud_client(),
        TableJournal(PROJECT, GATEWAY, root=tmp_path / "tables"),
        plan,
        allocation=ALLOCATION,
    )


def _convert(owner: Transition) -> dict:
    owner.prepare(admit=lambda: None)
    owner.cutover(quiescent=lambda: None)
    return owner.commit()


def _labels(plan: dict, kind: str) -> list[str]:
    return sorted(k for k, row in plan["requests"].items() if row["type"] == kind)


# --- freeze: which plain targets convert -----------------------------------------------


def test_plain_subnets_sharing_a_custom_table_each_get_their_own_copy(world, tmp_path):
    world.subnet("a", "10.0.1.0/24", table="shared")
    world.subnet("b", "10.0.2.0/24", table="shared")
    world.static("customer", "shared", "172.16.0.0/16")

    plan = _plan(world, ("a", "b"))

    assert plan is not None and plan["desired"] == {} and plan["predecessors"] == {}
    assert sorted(plan["sources"]) == ["a", "b"]
    assert {s["table"] for s in plan["sources"].values()} == {"shared"}
    assert _labels(plan, "CreateRouteTableRequest") == ["table-a", "table-b"]
    assert _labels(plan, "UpdateSubnetRequest") == ["attach-a", "attach-b"]
    assert len(_labels(plan, "CreateRouteRequest")) == 2  # one copy of the route each
    bound = _convert(_owner(world, tmp_path, plan))
    tables = {t["workload_subnet_id"]: t["route_table_id"] for t in bound["targets"]}
    assert len(set(tables.values())) == 2 and "shared" not in tables.values()
    for subnet, table in tables.items():
        assert world.effective(subnet) == table
        [copy] = [r for r in world.in_table(table) if not simulated_route_is_redistributed(r)]
        assert message_digest(copy.spec) == message_digest(world.routes["customer"].spec)
        assert dict(copy.metadata.labels) == {"customer": "keep"}
    assert world.routes["customer"].metadata.parent_id == "shared"  # source untouched
    assert _plan(world, ("a", "b")) is None  # now isolated


def test_a_subnet_added_to_a_table_holding_its_siblings_managed_routes_converts(world, tmp_path):
    # ``a`` was the only target on ``shared``; ``b`` is newly selected on it.
    world.subnet("a", "10.0.1.0/24", table="shared")
    world.subnet("b", "10.0.2.0/24", table="shared")
    world.owned("bgp-a", "a", "192.168.1.0/24")
    world.owned("static-a", "a", "192.168.9.0/24", ManagedRouteKind.STATIC)
    plan = _plan(world, ("a", "b"))
    assert plan is not None and sorted(plan["sources"]) == ["a", "b"]
    owner = _owner(world, tmp_path, plan)
    owner.prepare(admit=lambda: None)

    # The live owner's BGP churn on the shared source blocks neither subnet.
    del world.routes["bgp-a"]
    world.owned("bgp-a-new", "a", "192.168.2.0/24")
    owner.cutover(quiescent=lambda: None)
    bound = owner.commit()

    for target in (VMHARouteTarget.model_validate(t) for t in bound["targets"]):
        copied = {
            r.spec.destination.cidr: dict(r.metadata.labels)
            for r in world.in_table(target.route_table_id)
            if not simulated_route_is_redistributed(r)
        }
        # Each private table holds the shared managed routes, relabelled for
        # its own target.
        assert sorted(copied) == ["192.168.1.0/24", "192.168.9.0/24"]
        for cidr, kind in (
            ("192.168.1.0/24", ManagedRouteKind.BGP),
            ("192.168.9.0/24", ManagedRouteKind.STATIC),
        ):
            assert copied[cidr] == NebiusSDKRouteBackend._authority_labels(
                cluster_id=CLUSTER,
                allocation_id=ALLOCATION,
                route_target=target,
                route_kind=kind,
            )


def test_another_clusters_managed_route_on_a_shared_table_still_refuses(world):
    world.subnet("a", "10.0.1.0/24", table="shared")
    world.subnet("b", "10.0.2.0/24", table="shared")
    world.static(
        "foreign",
        "shared",
        "192.168.1.0/24",
        hop=ALLOCATION,
        labels=_authority_for("shared", "a", cluster="cluster-other"),
    )

    with pytest.raises(RuntimeError, match="foreign or unverifiable managed authority"):
        _plan(world, ("a", "b"))


def test_inherited_default_table_with_one_consumer_is_converted(world, tmp_path):
    world.subnet("a", "10.0.1.0/24")  # inherits the VPC default
    world.static("customer", DEFAULT, "172.16.0.0/16")
    assert list(world.table_view(DEFAULT).status.assignment.subnets) == ["a"]

    # The old rule treated a single consumer as isolated, the default included.
    assert _plan(world, ("a",), defaults=False) is None
    plan = _plan(world, ("a",))

    assert plan is not None and list(plan["sources"]) == ["a"]
    assert plan["sources"]["a"]["table"] == DEFAULT
    _convert(_owner(world, tmp_path, plan))
    assert world.subnets["a"].spec.route_table_id not in {"", DEFAULT}
    assert world.in_table(DEFAULT) == [world.routes["customer"]]


def test_a_subnet_moved_back_to_its_source_table_is_copied_under_a_new_name(world, tmp_path):
    """vpngw never deletes a copy, and route table names are unique per project.

    A subnet moved back to the table it was copied from (for example by
    Terraform reverting ``route_table_id``) converts again with the same source
    and enforced intent, so its new copy must not reuse the first copy's name.
    The subnet's exact revision is part of the name: every attachment updates
    the subnet, so each conversion differs, while the dry run, the approved
    apply and any replay of one plan share one name.
    """
    world.subnet("a", "10.0.1.0/24")  # inherits the VPC default
    world.static("customer", DEFAULT, "172.16.0.0/16")
    first = _plan(world, ("a",))
    assert first is not None
    _convert(_owner(world, tmp_path / "first", first))
    copy = world.effective("a")
    assert copy != DEFAULT

    world.subnets["a"].spec.route_table_id = ""
    world.subnets["a"].metadata.resource_version += 1
    second = _plan(world, ("a",))
    assert second is not None and second["sources"]["a"]["table"] == DEFAULT
    assert _plan(world, ("a",)) == second  # stable for the same observation

    names = [p["requests"]["table-a"]["request"]["metadata"]["name"] for p in (first, second)]
    assert names[0] != names[1] and all(n.startswith("vpngw-ha-private-") for n in names)
    _convert(_owner(world, tmp_path / "second", second))
    assert world.effective("a") not in {DEFAULT, copy}
    assert world.tables[world.effective("a")].metadata.name == names[1]


def test_explicit_table_also_used_by_an_unselected_subnet_is_converted(world, tmp_path):
    world.subnet("a", "10.0.1.0/24", table="custom")
    world.subnet("other", "10.9.0.0/24", table="custom")

    plan = _plan(world, ("a",))

    assert plan is not None and list(plan["sources"]) == ["a"]
    assert plan["sources"]["a"]["consumers"] == ["a", "other"]
    _convert(_owner(world, tmp_path, plan))
    assert world.effective("a") != "custom" and world.effective("other") == "custom"


def test_an_isolated_custom_table_is_used_in_place(world):
    world.subnet("a", "10.0.1.0/24", table="custom")
    world.static("customer", "custom", "172.16.0.0/16")

    assert _plan(world, ("a",)) is None


def test_enforced_plans_are_unchanged_apart_from_the_default_table_rule(world):
    world.subnet("a", "10.0.1.0/24", table="custom")
    world.subnet("b", "10.0.2.0/24")  # the only consumer of the VPC default
    world.owned("enforced-a", "a", "198.18.0.0/24", ManagedRouteKind.ENFORCED)
    world.owned("enforced-b", "b", "198.18.0.0/24", ManagedRouteKind.ENFORCED)
    wanted = {"a": ["198.18.0.0/24"], "b": ["198.18.0.0/24"]}

    # A changed declaration converts every target it names, as before.
    with_rule = _plan(world, ("a", "b"), desired=wanted)
    without_rule = _plan(world, ("a", "b"), desired=wanted, defaults=False)
    assert with_rule == without_rule and sorted(with_rule["sources"]) == ["a", "b"]
    # An unchanged declaration keeps an isolated custom table, but no longer
    # treats the VPC default with one consumer as isolated.
    history = {"desired": wanted, "predecessors": {}}
    assert _plan(world, ("a", "b"), desired=wanted, previous=history, defaults=False) is None
    converted = _plan(world, ("a", "b"), desired=wanted, previous=history)
    assert converted is not None and list(converted["sources"]) == ["b"]
    assert converted["desired"] == wanted


# --- redistributed routes -------------------------------------------------------------


def test_redistributed_routes_are_not_copied_and_attach_waits_for_the_copy(world, tmp_path):
    world.subnet("a", "10.0.1.0/24", table="custom")
    world.subnet("other", "10.9.0.0/24", table="custom")
    world.static("customer", "custom", "172.16.0.0/16")
    world.redistributed("platform", "custom", "10.200.0.0/16")
    world.lagging = True

    plan = _plan(world, ("a",))

    assert plan is not None and list(plan["sources"]["a"]["routes"]) == ["customer"]
    assert len(_labels(plan, "CreateRouteRequest")) == 1
    owner = _owner(world, tmp_path, plan)
    owner.prepare(admit=lambda: None)
    # The platform redistributes a new destination while the copy is unattached.
    world.redistributed("platform-2", "custom", "10.201.0.0/16")
    with pytest.raises(RouteConversionBlocked) as blocked:
        owner.cutover(quiescent=lambda: None)
    assert blocked.value.first.predicate == "private-copy-incomplete"
    assert all(kind != "UpdateSubnetRequest" for kind, _ in world.effects)
    assert world.effective("a") == "custom"
    world.populate(t.route_table_id for t in owner.targets())
    owner.cutover(quiescent=lambda: None)
    owner.commit()
    copy = world.in_table(world.effective("a"))
    assert sorted(r.spec.destination.cidr for r in copy if simulated_route_is_redistributed(r)) == [
        "10.200.0.0/16",
        "10.201.0.0/16",
    ]
    assert [message_digest(r.spec) for r in copy if not simulated_route_is_redistributed(r)] == [
        message_digest(world.routes["customer"].spec)
    ]


# --- the live owner's BGP routes, and every other source route ------------------------


def test_owner_bgp_churn_in_the_source_is_accepted(world, tmp_path, monkeypatch):
    world.subnet("a", "10.0.1.0/24", table="custom")
    world.subnet("other", "10.9.0.0/24", table="custom")
    world.owned("bgp-old", "a", "192.168.1.0/24")
    world.owned("static", "a", "192.168.9.0/24", ManagedRouteKind.STATIC)
    world.static("customer", "custom", "172.16.0.0/16")
    plan = _plan(world, ("a",))
    assert plan is not None
    owner = _owner(world, tmp_path, plan)
    # The real lifecycle admission, before each preparation effect.
    verify, _lifecycle_journal = _admission(world, tmp_path, monkeypatch, plan, owner)
    owner.prepare(admit=verify)

    # The live owner withdraws one advertised prefix and learns another, which
    # also advances the shared allocation's revision. The next apply's entry
    # admission accepts it; the cutover's source verification ignores it.
    _churn(world, "bgp-old", "bgp-new", "192.168.2.0/24")
    owner.prepare(admit=verify)
    owner.cutover(quiescent=lambda: None)
    bound = owner.commit()

    [target] = [VMHARouteTarget.model_validate(t) for t in bound["targets"]]
    copied = {
        r.spec.destination.cidr: dict(r.metadata.labels)
        for r in world.in_table(target.route_table_id)
        if not simulated_route_is_redistributed(r)
    }
    # The approval-time BGP route is copied, relabelled for the private target;
    # the agent withdraws it and adds the new one there after the rebind.
    assert copied["192.168.1.0/24"] == NebiusSDKRouteBackend._authority_labels(
        cluster_id=CLUSTER,
        allocation_id=ALLOCATION,
        route_target=target,
        route_kind=ManagedRouteKind.BGP,
    )
    assert "192.168.2.0/24" not in copied
    assert sorted(copied) == ["172.16.0.0/16", "192.168.1.0/24", "192.168.9.0/24"]


@pytest.mark.parametrize(
    "change",
    ["unowned-spec", "unowned-added", "unowned-removed", "static-kind", "bgp-other-target"],
)
def test_any_other_source_change_is_still_refused(world, tmp_path, change):
    world.subnet("a", "10.0.1.0/24", table="custom")
    world.subnet("b", "10.0.2.0/24", table="b-table")
    world.subnet("other", "10.9.0.0/24", table="custom")
    world.owned("static", "a", "192.168.9.0/24", ManagedRouteKind.STATIC)
    world.static("customer", "custom", "172.16.0.0/16")
    plan = _plan(world, ("a", "b"))
    assert plan is not None and list(plan["sources"]) == ["a"]
    owner = _owner(world, tmp_path, plan)
    owner.prepare(admit=lambda: None)

    if change == "unowned-spec":
        world.routes["customer"].spec.next_hop.allocation.id = "elsewhere"
    elif change == "unowned-added":
        world.static("added", "custom", "172.17.0.0/16")
    elif change == "unowned-removed":
        del world.routes["customer"]
    elif change == "static-kind":
        world.owned("static-2", "a", "192.168.8.0/24", ManagedRouteKind.STATIC)
    else:
        # Owned BGP-kind authority for another target is not this owner's churn.
        labels = NebiusSDKRouteBackend._authority_labels(
            cluster_id=CLUSTER,
            allocation_id=ALLOCATION,
            route_target=world.target("b"),
            route_kind=ManagedRouteKind.BGP,
        )
        world.static("foreign-bgp", "custom", "192.168.3.0/24", hop=ALLOCATION, labels=labels)
    with pytest.raises(RuntimeError, match="source table changed"):
        owner.cutover(quiescent=lambda: None)
    assert all(kind != "UpdateSubnetRequest" for kind, _ in world.effects)


# --- typed, resumable quota and permission rejections (as in 4a-i) --------------------


def _two_subnets(world: World) -> dict:
    """``a`` alone on the VPC default, ``b`` sharing a custom table with ``other``."""
    world.subnet("a", "10.0.1.0/24")
    world.subnet("b", "10.0.2.0/24", table="shared")
    world.subnet("other", "10.9.0.0/24", table="shared")
    world.owned("bgp-a", "a", "192.168.1.0/24")
    world.static("customer", "shared", "172.16.0.0/16")
    plan = _plan(world, ("a", "b"))
    assert plan is not None and sorted(plan["sources"]) == ["a", "b"]
    return plan


def _operations(owner: Transition) -> list[dict]:
    return list(owner.journal.snapshot()["transaction"]["operations"].values())


@pytest.mark.parametrize("denied", ["a", "b"])
def test_a_denied_attach_is_typed_and_a_rerun_after_the_grant_completes(world, tmp_path, denied):
    from nebius_vpngw.deploy.apply_diagnostics import first_failure

    plan = _two_subnets(world)
    lifecycle = _lifecycle(plan, _observation(world, plan))
    owner = _owner(world, tmp_path, plan)
    owner.prepare(admit=lambda: None)
    world.refuse["UpdateSubnetRequest"] = lambda request: (
        _status(grpc.StatusCode.PERMISSION_DENIED) if request.metadata.id == denied else None
    )

    # Inside the stopped-pair window the cloud denies one subnet attachment.
    with pytest.raises(RouteConversionBlocked) as blocked:
        owner.cutover(quiescent=lambda: None)

    failure = first_failure(blocked.value)
    assert failure is not None
    assert (failure.phase, failure.predicate) == (
        "ordinary-route-execute",
        "subnet-update-permission",
    )
    # The denied attachment left no receipt, rejected or otherwise: every
    # effect journaled is settled, an attachment before it included, and the
    # plan is still prepared. The denied subnet still uses its source.
    tx = owner.journal.snapshot()["transaction"]
    assert tx["phase"] == "prepared"
    assert all(op["status"] == "settled" for op in tx["operations"].values())
    assert sorted(
        op["label"]
        for op in tx["operations"].values()
        if op["request_type"] == "UpdateSubnetRequest"
    ) == ([] if denied == "a" else ["attach-a"])
    assert world.effective(denied) == plan["sources"][denied]["table"]
    # The resuming activation's admission accepts the journal as it is.
    assert admit(lifecycle, _observation(world, plan), saved=owner.journal.snapshot())
    # Still denied: the same typed cause again, never a terminal rejection.
    with pytest.raises(RouteConversionBlocked):
        owner.cutover(quiescent=lambda: None)

    # The permission is granted. The rerun's activation entry readmits the
    # prepared copies, and its cutover inside the stopped-pair window attaches.
    world.refuse.clear()
    owner.prepare(admit=lambda: None)
    owner.cutover(quiescent=lambda: None)
    bound = owner.commit()
    for target in bound["targets"]:
        assert world.effective(target["workload_subnet_id"]) == target["route_table_id"]
    assert {t["route_table_id"] for t in bound["targets"]}.isdisjoint({DEFAULT, "shared"})


@pytest.mark.parametrize(
    ("kind", "cause", "settled"),
    [
        # The second table is refused; the first stays created and unused.
        ("CreateRouteTableRequest", "route-table-quota", 1),
        # Both tables exist; the first route copy is refused.
        ("CreateRouteRequest", "route-quota", 0),
    ],
)
def test_a_quota_rejected_creation_in_preparation_is_typed_and_resumes(
    world, tmp_path, kind, cause, settled
):
    from nebius_vpngw.deploy.apply_diagnostics import first_failure

    plan = _two_subnets(world)
    owner = _owner(world, tmp_path, plan)
    world.refuse[kind] = lambda _request: (
        _status(grpc.StatusCode.RESOURCE_EXHAUSTED)
        if sum(k == kind for k, _ in world.effects) >= settled
        else None
    )

    with pytest.raises(RouteConversionBlocked) as blocked:
        owner.prepare(admit=lambda: None)

    failure = first_failure(blocked.value)
    assert failure is not None and (failure.phase, failure.predicate) == (
        "ordinary-route-execute",
        cause,
    )
    assert owner.journal.snapshot()["transaction"]["phase"] == "preparing"
    operations = _operations(owner)
    assert all(op["status"] == "settled" for op in operations)
    assert sum(op["request_type"] == kind for op in operations) == settled
    assert all(k != "UpdateSubnetRequest" for k, _ in world.effects)

    # The quota is raised: the next apply resumes the same plan and completes.
    world.refuse.clear()
    bound = _convert(owner)
    assert sum(k == "CreateRouteTableRequest" for k, _ in world.effects) == 2
    for target in bound["targets"]:
        assert world.effective(target["workload_subnet_id"]) == target["route_table_id"]


def test_a_copy_name_held_by_a_stray_table_is_typed_and_resumes_once_it_is_gone(world, tmp_path):
    """A leftover table holding a copy's name blocks with a typed, resumable cause.

    For example an earlier apply interrupted on another workstation, or after
    its local state was removed, created the copy and never attached it.
    """
    from nebius_vpngw.deploy.apply_diagnostics import first_failure

    plan = _two_subnets(world)
    name = plan["requests"]["table-b"]["request"]["metadata"]["name"]
    world.tables["stray"] = vpc.RouteTable(
        metadata=_meta("stray", PROJECT, name), spec=vpc.RouteTableSpec()
    )
    owner = _owner(world, tmp_path, plan)

    with pytest.raises(RouteConversionBlocked) as blocked:
        owner.prepare(admit=lambda: None)

    failure = first_failure(blocked.value)
    assert failure is not None and (failure.phase, failure.predicate) == (
        "ordinary-route-execute",
        "route-table-name-taken",
    )
    assert f"Route table name: {name}." in str(blocked.value)
    assert owner.journal.snapshot()["transaction"]["phase"] == "preparing"
    assert all(op["status"] == "settled" for op in _operations(owner))
    assert all(k != "UpdateSubnetRequest" for k, _ in world.effects)

    # The operator deletes the unused leftover: the next apply resumes and completes.
    del world.tables["stray"]
    bound = _convert(owner)
    for target in bound["targets"]:
        assert world.effective(target["workload_subnet_id"]) == target["route_table_id"]
    assert world.tables[world.effective("b")].metadata.name == name


@pytest.mark.parametrize("case", ["replayed-attach", "table-permission"])
def test_any_other_rejection_stays_terminal(world, tmp_path, case):
    from nebius_vpngw.deploy.replacement_cloud import CloudOperationRejected

    plan = _two_subnets(world)
    owner = _owner(world, tmp_path, plan)
    if case == "table-permission":
        # PERMISSION_DENIED is typed only for a subnet attachment.
        world.refuse["CreateRouteTableRequest"] = _status(grpc.StatusCode.PERMISSION_DENIED)
        with pytest.raises(CloudOperationRejected) as rejected:
            owner.prepare(admit=lambda: None)

        def rerun():
            owner.prepare(admit=lambda: None)

    else:
        owner.prepare(admit=lambda: None)
        # The first submission's outcome is unknown, so a replay the cloud
        # denies cannot prove the original had no effect.
        world.refuse["UpdateSubnetRequest"] = ConnectionError("response lost")
        with pytest.raises(SubmissionUncertain):
            owner.cutover(quiescent=lambda: None)
        world.refuse["UpdateSubnetRequest"] = _status(grpc.StatusCode.PERMISSION_DENIED)
        with pytest.raises(CloudOperationRejected) as rejected:
            owner.cutover(quiescent=lambda: None)

        def rerun():
            owner.cutover(quiescent=lambda: None)

    assert not isinstance(rejected.value, RouteConversionBlocked)
    assert [op["status"] for op in _operations(owner)].count("rejected") == 1
    world.refuse.clear()
    with pytest.raises(RuntimeError, match="rejected; retain its original authority"):
        rerun()


# --- partial-table resume -------------------------------------------------------------


def _observation(world: World, plan: dict) -> dict:
    targets = [
        {**t, "route_table_id": world.effective(t["workload_subnet_id"])} for t in plan["targets"]
    ]
    rows = []
    for target in targets:
        for route in world.in_table(target["route_table_id"]):
            s = snapshot(observations.route(route))
            rows.append(
                {
                    "route_id": s["id"],
                    "route_table_id": s["parent_id"],
                    "name": s["name"],
                    "prefix": s["destination"],
                    "allocation_id": s["allocation_id"],
                    "revision": str(route.metadata.resource_version),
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
        "project_id": PROJECT,
        "routes": rows,
        "route_targets": targets,
        "shared_allocation": {
            "allocation_id": ALLOCATION,
            "present": True,
            "resource_revision": world.allocation_revision(),
        },
        "enforced_table_plan": json.dumps(plan, sort_keys=True, separators=(",", ":")),
    }


def _lifecycle(plan: dict, observation: dict):
    from nebius_vpngw.deploy.ha_enforced_rebind import PLAN_KEY
    from nebius_vpngw.deploy.vm_ha_lifecycle import VMHALifecycleMember, VMHALifecycleState

    return VMHALifecycleState.start_provisioning(
        project_id=PROJECT,
        gateway_name=GATEWAY,
        cluster_id=CLUSTER,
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
        initial_resource_bindings={PLAN_KEY: json.dumps(plan), "shared-allocation-id": ALLOCATION},
        current_observation=observation,
    )


def test_resume_ignores_owner_bgp_and_platform_routes_but_not_other_drift(world, tmp_path):
    world.subnet("a", "10.0.1.0/24", table="custom")
    world.subnet("other", "10.9.0.0/24", table="custom")
    world.owned("bgp-old", "a", "192.168.1.0/24")
    world.static("customer", "custom", "172.16.0.0/16")
    world.redistributed("platform", "custom", "10.200.0.0/16")
    plan = _plan(world, ("a",))
    assert plan is not None
    lifecycle = _lifecycle(plan, _observation(world, plan))
    owner = _owner(world, tmp_path, plan)
    owner.prepare(admit=lambda: None)

    # Prepared, unattached: the source still serves the subnet.
    del world.routes["bgp-old"]
    world.owned("bgp-new", "a", "192.168.2.0/24")
    del world.routes["platform"]
    world.redistributed("platform-again", "custom", "10.200.0.0/16")
    churned = _observation(world, plan)
    # The owner's BGP churn advanced the shared allocation's revision too.
    approved = lifecycle.transaction.observation
    assert dict(approved)[REVISION] != json.dumps(churned["shared_allocation"]["resource_revision"])
    assert admit(lifecycle, churned, saved=owner.journal.snapshot())
    # Any other allocation change, or a revision that went back, is still drift.
    for field, value in (("owner", {"compute_id": "foreign"}), ("resource_revision", "1")):
        drift = json.loads(json.dumps(churned))
        drift["shared_allocation"][field] = value
        with pytest.raises(ValueError, match="unrelated cloud drift"):
            admit(lifecycle, drift, saved=owner.journal.snapshot())
    world.routes["customer"].spec.next_hop.allocation.id = "elsewhere"
    with pytest.raises(ValueError, match="creation receipts"):
        admit(lifecycle, _observation(world, plan), saved=owner.journal.snapshot())
    world.routes["customer"].spec.next_hop.allocation.id = "customer-next-hop"

    # Attached: the copy holds its receipts plus the platform's routes.
    owner.cutover(quiescent=lambda: None)
    current = _observation(world, plan)
    assert any(r["name"] == "platform-redistributed" for r in current["routes"])
    assert admit(lifecycle, current, saved=owner.journal.snapshot())
    world.static("intruder", world.effective("a"), "172.31.0.0/16")
    with pytest.raises(ValueError, match="creation receipts"):
        admit(lifecycle, _observation(world, plan), saved=owner.journal.snapshot())


def test_a_user_route_where_a_platform_route_was_is_not_taken_for_the_platform(world, tmp_path):
    world.subnet("a", "10.0.1.0/24", table="custom")
    world.subnet("other", "10.9.0.0/24", table="custom")
    world.redistributed("platform", "custom", "10.200.0.0/16")
    plan = _plan(world, ("a",))
    assert plan is not None
    lifecycle = _lifecycle(plan, _observation(world, plan))
    owner = _owner(world, tmp_path, plan)
    owner.prepare(admit=lambda: None)

    # The platform route goes; a user adds an unlabelled route with the same
    # destination and a non-allocation next hop, under its own name.
    del world.routes["platform"]
    world.routes["user"] = vpc.Route(
        metadata=_meta("user", "custom", "user-route"),
        spec=vpc.RouteSpec(
            destination=vpc.DestinationMatch(cidr="10.200.0.0/16"),
            next_hop=vpc.NextHop(default_egress_gateway=True),
        ),
    )
    with pytest.raises(ValueError, match="creation receipts"):
        admit(lifecycle, _observation(world, plan), saved=owner.journal.snapshot())
    # The platform's own route coming back under a new id is still recognized.
    del world.routes["user"]
    world.redistributed("platform-again", "custom", "10.200.0.0/16")
    assert admit(lifecycle, _observation(world, plan), saved=owner.journal.snapshot())


# --- the owner's BGP churn at the lifecycle admission before each effect ---------------


def _admission(world: World, tmp_path, monkeypatch, plan: dict, owner: Transition, drift=None):
    """The real prepare admission: ``VMManager._verify_vm_ha_transaction_preconditions``.

    Every lifecycle successor is validated as the journal does. ``drift`` maps
    shared allocation fields to values the observation reports instead.
    """
    from nebius_vpngw.deploy import ha_enforced_preparation, ha_enforced_resume
    from nebius_vpngw.deploy.vm_ha_lifecycle import _validate_successor
    from nebius_vpngw.deploy.vm_manager import VMManager

    root = owner.journal.root
    for module in (ha_enforced_preparation, ha_enforced_resume):
        # Another handle on the owner's journal, as each reader opens its own.
        monkeypatch.setattr(
            module, "TableJournal", lambda *_a, **_k: TableJournal(PROJECT, GATEWAY, root=root)
        )

    def observe(*_args):
        value = _observation(world, plan)
        value["shared_allocation"].update(drift or {})
        return value

    lifecycle = NS(state=_lifecycle(plan, observe()), successors=[])

    def transition(after):
        _validate_successor(lifecycle.state, after)
        lifecycle.successors.append(after)
        lifecycle.state = after

    lifecycle.transition = transition
    manager = VMManager(project_id=PROJECT, region="eu-north1")
    manager._vm_ha_journal = lifecycle
    monkeypatch.setattr(manager, "_get_client", lambda: cloud_client())
    monkeypatch.setattr(manager, "observe_vm_ha_migration_state", observe)
    monkeypatch.setattr(manager, "_stable_vm_ha_effect_observation", observe)
    return lambda: manager._verify_vm_ha_transaction_preconditions(NS(), []), lifecycle


def _churn(world: World, old: str, new: str, cidr: str) -> None:
    """The live owner withdraws one advertised prefix and learns another."""
    del world.routes[old]
    world.owned(new, "a", cidr)


@pytest.mark.parametrize("phase", ["preparing", "prepared"])
def test_owner_bgp_churn_is_admitted_before_mutation_and_on_a_rerun(
    world, tmp_path, monkeypatch, phase
):
    world.subnet("a", "10.0.1.0/24", table="custom")
    world.subnet("other", "10.9.0.0/24", table="custom")
    world.owned("bgp-old", "a", "192.168.1.0/24")
    world.static("customer", "custom", "172.16.0.0/16")
    world.redistributed("platform", "custom", "10.200.0.0/16")
    plan = _plan(world, ("a",))
    assert plan is not None
    owner = _owner(world, tmp_path, plan)
    verify, lifecycle = _admission(world, tmp_path, monkeypatch, plan, owner)
    if phase == "preparing":
        # Preparation stops part-way (a quota rejection: tables, no routes).
        world.refuse["CreateRouteRequest"] = _status(grpc.StatusCode.RESOURCE_EXHAUSTED)
        with pytest.raises(RouteConversionBlocked):
            owner.prepare(admit=verify)
        world.refuse.clear()
    else:
        owner.prepare(admit=verify)
    assert owner.journal.snapshot()["transaction"]["phase"] == phase
    admitted = len(lifecycle.successors)

    # While traffic flows the owner's BGP routes change in the source, which
    # advances the shared allocation's revision: the rerun's admission records
    # the successor observation instead of refusing.
    _churn(world, "bgp-old", "bgp-new", "192.168.2.0/24")
    owner.prepare(admit=verify)
    assert len(lifecycle.successors) > admitted
    assert lifecycle.state.transaction.observation == normalize_vm_ha_observation(
        _observation(world, plan)
    )
    # A later rerun compares against that successor: unchanged, it records
    # nothing; more churn is admitted the same way.
    recorded = len(lifecycle.successors)
    owner.prepare(admit=verify)
    assert len(lifecycle.successors) == recorded
    _churn(world, "bgp-new", "bgp-newer", "192.168.3.0/24")
    owner.prepare(admit=verify)
    assert len(lifecycle.successors) == recorded + 1
    assert owner.journal.snapshot()["transaction"]["phase"] == "prepared"

    owner.cutover(quiescent=lambda: None)
    [target] = [VMHARouteTarget.model_validate(t) for t in owner.commit()["targets"]]
    assert world.effective("a") == target.route_table_id


def test_an_uncertain_attach_with_platform_churn_resumes_through_the_cutover_admission(
    world, tmp_path, monkeypatch
):
    world.subnet("a", "10.0.1.0/24", table="custom")
    world.subnet("other", "10.9.0.0/24", table="custom")
    world.static("customer", "custom", "172.16.0.0/16")
    world.redistributed("platform", "custom", "10.200.0.0/16")
    plan = _plan(world, ("a",))
    assert plan is not None
    owner = _owner(world, tmp_path, plan)
    verify, lifecycle = _admission(world, tmp_path, monkeypatch, plan, owner)
    owner.prepare(admit=verify)

    # Inside the stopped-pair window the attachment's response is lost: its
    # record stays uncertain and the subnet has not moved.
    real = vpc.SubnetServiceClient

    def lossy(sdk):
        client = real(sdk)

        def update(_request, **_kwargs):
            raise TimeoutError("response lost")

        return NS(
            get=client.get,
            list_by_network=client.list_by_network,
            update=update,
            operation_service=client.operation_service,
        )

    monkeypatch.setattr(vpc, "SubnetServiceClient", lossy)
    with pytest.raises(TimeoutError):
        owner.cutover(quiescent=lambda: None)
    monkeypatch.setattr(vpc, "SubnetServiceClient", real)
    operations = owner.journal.snapshot()["transaction"]["operations"].values()
    assert any(op["request_type"] == "UpdateSubnetRequest" for op in operations)
    assert world.effective("a") == "custom"

    # The platform re-creates its redistributed route under a new id. The
    # rerun's admission resumes through the cutover's own admission rather
    # than a preparation successor, which refuses any attachment record.
    del world.routes["platform"]
    world.redistributed("platform-again", "custom", "10.200.0.0/16")
    recorded = len(lifecycle.successors)
    owner.prepare(admit=verify)
    assert len(lifecycle.successors) == recorded
    owner.cutover(quiescent=lambda: None)
    [target] = [VMHARouteTarget.model_validate(t) for t in owner.commit()["targets"]]
    assert world.effective("a") == target.route_table_id


@pytest.mark.parametrize("phase", ["preparing", "prepared"])
@pytest.mark.parametrize("drift", ["owner", "revision-back", "customer-route"])
def test_other_drift_with_owner_bgp_churn_still_refuses(world, tmp_path, monkeypatch, phase, drift):
    world.subnet("a", "10.0.1.0/24", table="custom")
    world.subnet("other", "10.9.0.0/24", table="custom")
    world.owned("bgp-old", "a", "192.168.1.0/24")
    world.static("customer", "custom", "172.16.0.0/16")
    plan = _plan(world, ("a",))
    assert plan is not None
    owner = _owner(world, tmp_path, plan)
    extra: dict[str, Any] = {}
    verify, lifecycle = _admission(world, tmp_path, monkeypatch, plan, owner, extra)
    if phase == "preparing":
        world.refuse["CreateRouteRequest"] = _status(grpc.StatusCode.RESOURCE_EXHAUSTED)
        with pytest.raises(RouteConversionBlocked):
            owner.prepare(admit=verify)
        world.refuse.clear()
    else:
        owner.prepare(admit=verify)
    before, effects = lifecycle.state, list(world.effects)

    _churn(world, "bgp-old", "bgp-new", "192.168.2.0/24")
    if drift == "owner":
        extra["owner"] = {"compute_id": "foreign", "network_interface_name": "eth0"}
    elif drift == "revision-back":
        extra["resource_revision"] = "1"
    else:
        world.routes["customer"].spec.next_hop.allocation.id = "elsewhere"
    with pytest.raises((RuntimeError, ValueError), match="changed before mutation|drift|differ"):
        owner.prepare(admit=verify)
    assert lifecycle.state == before and world.effects == effects


# --- the owner's BGP churn between review and apply -----------------------------------


def _bgp_scene(world: World) -> None:
    world.subnet("a", "10.0.1.0/24", table="custom")
    world.subnet("other", "10.9.0.0/24", table="custom")
    world.owned("bgp", "a", "192.168.1.0/24")
    world.owned("static", "a", "192.168.9.0/24", ManagedRouteKind.STATIC)
    world.static("customer", "custom", "172.16.0.0/16")


def _reviewed(world: World) -> tuple[dict, dict]:
    """The plan and the observation an apply (or its dry run) freezes now."""
    plan = _plan(world, ("a",))
    assert plan is not None
    return plan, _observation(world, plan)


def _approval(monkeypatch, observation: dict, kind: str = "migration") -> str:
    """The apply's VM-HA approval digest (``cli._vm_ha_migration_plan_digest``)."""
    from nebius_vpngw import cli

    monkeypatch.setattr(cli, "_vm_ha_desired_approval_state", lambda _plan: {"desired": "same"})
    state = (
        observation
        if kind == "migration"
        else {"current_observation": observation, "recovery_mode": "unchanged-prehost-reapply"}
    )
    return cli._vm_ha_migration_plan_digest(
        cast(Any, NS(vm_ha=NS(cluster_id=CLUSTER))), state, approval_kind=kind
    )


@pytest.mark.parametrize("kind", ["migration", "recovery"])
def test_owner_bgp_churn_between_review_and_apply_keeps_the_approval(world, monkeypatch, kind):
    _bgp_scene(world)
    reviewed_plan, reviewed = _reviewed(world)
    approval = _approval(monkeypatch, reviewed, kind)

    # As in the lab: the advertised prefix is withdrawn and relearned, so its
    # route comes back under a new id, and another prefix is learned. Each
    # create and delete advances the shared allocation's revision.
    del world.routes["bgp"]
    world.owned("bgp-relearned", "a", "192.168.1.0/24")
    world.owned("bgp-new", "a", "192.168.2.0/24")
    plan, current = _reviewed(world)

    # The apply still freezes, and would execute, what it observes now ...
    assert plan != reviewed_plan
    assert current["routes"] != reviewed["routes"]
    assert current["shared_allocation"] != reviewed["shared_allocation"]
    # ... but its approval binds neither the owner's BGP routes nor the
    # revision they advance, so the reviewed digest still applies.
    assert _approval(monkeypatch, current, kind) == approval


def test_retained_table_rows_do_not_bind_the_approval(world, monkeypatch):
    """Review reads retained tables only for the removal check; apply drops them."""
    from nebius_vpngw.deploy.vm_ha_approval_view import without_retained_rows

    _bgp_scene(world)
    _, applied = _reviewed(world)
    reviewed = json.loads(json.dumps(applied))
    egress = {**reviewed["routes"][0], "allocation_id": "", "authority_labels": {}}
    reviewed["routes"].append(
        {**egress, "route_id": "egress", "route_table_id": "retained", "prefix": "0.0.0.0/0"}
    )

    assert without_retained_rows(reviewed) == applied
    assert _approval(monkeypatch, reviewed) == _approval(monkeypatch, applied)


@pytest.mark.parametrize(
    "change", ["customer-spec", "customer-added", "owner-static", "allocation-owner"]
)
def test_any_other_change_between_review_and_apply_still_stales_the_approval(
    world, monkeypatch, change
):
    _bgp_scene(world)
    _, reviewed = _reviewed(world)
    approval = _approval(monkeypatch, reviewed)

    if change == "customer-spec":
        world.routes["customer"].spec.next_hop.allocation.id = "elsewhere"
    elif change == "customer-added":
        world.static("added", "custom", "172.17.0.0/16")
    elif change == "owner-static":
        world.owned("static-2", "a", "192.168.8.0/24", ManagedRouteKind.STATIC)
    _, current = _reviewed(world)
    if change == "allocation-owner":
        current["shared_allocation"]["owner"] = {"compute_id": "foreign"}
    assert _approval(monkeypatch, current) != approval


def test_the_plan_view_drops_only_the_owners_bgp_snapshots_and_copies(world):
    from nebius_vpngw.deploy.ha_enforced_tables import plan_without_owner_bgp

    _bgp_scene(world)
    plan, _ = _reviewed(world)
    frozen = json.loads(json.dumps(plan))
    view = plan_without_owner_bgp(plan)

    assert plan == frozen  # the executed plan keeps them
    assert sorted(view["sources"]["a"]["routes"]) == ["customer", "static"]
    assert set(plan["requests"]) - set(view["requests"]) == {"copy-" + digest(["a", "bgp"])[:32]}
    assert {
        row["request"]["spec"]["destination"]["cidr"]
        for label, row in view["requests"].items()
        if label.startswith("copy-")
    } == {"172.16.0.0/16", "192.168.9.0/24"}


def test_the_observation_view_drops_only_the_live_owners_bgp_rows(world):
    from nebius_vpngw.deploy.vm_ha_approval_view import approval_view

    _bgp_scene(world)
    _, observation = _reviewed(world)
    [bgp] = [row for row in observation["routes"] if row["prefix"] == "192.168.1.0/24"]

    def labels(cluster=CLUSTER, kind=ManagedRouteKind.BGP):
        return NebiusSDKRouteBackend._authority_labels(
            cluster_id=cluster,
            allocation_id=ALLOCATION,
            route_target=world.target("a"),
            route_kind=kind,
        )

    kept = {
        "other-cluster": {**bgp, "route_id": "other-cluster", "authority_labels": labels("other")},
        "other-hop": {**bgp, "route_id": "other-hop", "allocation_id": "elsewhere"},
        "static-kind": {
            **bgp,
            "route_id": "static-kind",
            "authority_labels": labels(kind=ManagedRouteKind.STATIC),
        },
    }
    # A retained table's rows are removal evidence, never approved state.
    retained = {**bgp, "route_id": "retained", "route_table_id": "retained", "allocation_id": ""}
    observation["routes"] += [*kept.values(), retained]
    view = approval_view(observation, cluster_id=CLUSTER)

    assert [row["route_id"] for row in view["routes"] if row["prefix"] == "192.168.1.0/24"] == [
        "other-cluster",
        "other-hop",
        "static-kind",
    ]
    assert "resource_revision" not in view["shared_allocation"]
    assert "resource_revision" in observation["shared_allocation"]
    assert bgp in observation["routes"]  # the input is not changed
    # Without the shared allocation there is no live owner to leave out.
    observation["shared_allocation"]["present"] = False
    assert bgp in approval_view(observation, cluster_id=CLUSTER)["routes"]


# --- inventory -----------------------------------------------------------------------


def _spec(enforced: bool = False):
    rows = (
        [
            {
                "connection": "remote",
                "enforced_routing": {
                    "source_subnets": ["10.0.1.0/24"],
                    "destinations": ["10.9.0.0/16"],
                },
            }
        ]
        if enforced
        else []
    )
    manifests = NS(static_routes_json=json.dumps(rows), bgp_policy_json="[]")
    return NS(
        name=GATEWAY,
        region="eu-north1",
        additional_workload_project_ids=(FOREIGN,),
        network_id=NETWORK,
        vm_ha=NS(
            cluster_id=CLUSTER,
            members=[NS(instance_index=0), NS(instance_index=1)],
            generation=NS(logical_manifests=manifests),
        ),
    )


def _gateway_network(_client, _spec, **_kwargs):
    return None, NETWORK, "network"


@pytest.fixture
def journals(monkeypatch):
    monkeypatch.setattr(inventory, "TableJournal", lambda *_a, **_k: NS(snapshot=lambda: None))
    monkeypatch.setattr(
        ordinary_route_ownership, "RouteJournal", lambda *_a, **_k: NS(snapshot=lambda: None)
    )
    monkeypatch.setattr(
        vm_ha_routes,
        "LogicalStaticRouteManifest",
        NS(from_generation=lambda _g: NS(prefixes=frozenset())),
    )


def _observe(prefixes=("10.0.1.0/24", "10.0.2.0/24"), *, enforced=False):
    manager = NS(
        project_id=PROJECT,
        _vm_ha_journal=None,
        _resolve_gateway_network=_gateway_network,
        _gateway_subnet_settings=lambda _spec: {"name": "vpngw-subnet"},
    )
    return inventory.observe(
        manager, cloud_client(), _spec(enforced), list(prefixes), allocation=ALLOCATION
    )


@pytest.mark.parametrize("enforced", [False, True], ids=["plain", "enforced"])
def test_an_unselected_subnet_of_another_project_changes_no_inventory(world, journals, enforced):
    """REQ-048 stage 4b: another project's subnet on the VPC is no refusal."""
    world.subnet("a", "10.0.1.0/24", table="a-table")
    world.subnet("b", "10.0.2.0/24", table="b-table")
    world.subnet("foreign", "10.5.0.0/24", table="foreign-table", parent=FOREIGN)

    observed = _observe(enforced=enforced)

    assert [t.workload_subnet_id for t in observed["targets"]] == ["a", "b"]
    assert observed["sources"] == ({"remote": ("a",)} if enforced else {})
    if not enforced:
        assert observed["plan"] is None and observed["audit"] is None


def test_inventory_counts_another_projects_consumer_of_a_target_table(world, journals):
    world.subnet("a", "10.0.1.0/24", table="a-table")
    world.subnet("b", "10.0.2.0/24", table="b-table")
    world.subnet("foreign", "10.5.0.0/24", table="a-table", parent=FOREIGN)

    observed = _observe()

    assert observed is not None and list(observed["plan"]["sources"]) == ["a"]
    assert observed["plan"]["sources"]["a"]["consumers"] == ["a", "foreign"]
    assert [t.workload_subnet_id for t in observed["targets"]] == ["a", "b"]
    assert observed["audit"] == observed["plan"]

    from nebius_vpngw.deploy.ha_enforced_inventory import private_table_creations

    leaf = {
        "enforced_table_plan": json.dumps(observed["plan"]),
        "route_targets": [t.model_dump(mode="json") for t in observed["targets"]],
    }
    # A pending creation keeps apply off automatic and rolling admission.
    assert private_table_creations(leaf) == 1


def test_inventory_marks_the_vpc_default_table_and_plans_it(world, journals):
    world.subnet("a", "10.0.1.0/24")
    world.subnet("b", "10.0.2.0/24", table="b-table")

    observed = _observe()

    assert observed is not None and list(observed["plan"]["sources"]) == ["a"]
    assert observed["plan"]["sources"]["a"]["table"] == DEFAULT


@pytest.mark.parametrize("enforced", [False, True], ids=["plain", "enforced"])
@pytest.mark.usefixtures("workload_iam")
def test_a_selected_subnet_of_another_project_converts_onto_a_gateway_project_copy(
    world, journals, tmp_path, enforced
):
    """REQ-048 stage 4b: the copy is the gateway project's; only the attach is not."""
    world.subnet("a", "10.0.1.0/24", table="a-table")
    world.subnet("foreign", "10.0.3.0/24", parent=FOREIGN)  # on the VPC default table
    world.static("customer", DEFAULT, "172.16.0.0/16")

    observed = _observe(("10.0.1.0/24", "10.0.3.0/24"), enforced=enforced)

    assert [
        (t.project_id, t.workload_subnet_id, t.route_table_id) for t in observed["targets"]
    ] == [
        (PROJECT, "a", "a-table"),
        (PROJECT, "foreign", DEFAULT),
    ]
    plan = observed["plan"]
    # Enforced routing also prepares a's table for its source; plain leaves it.
    assert list(plan["sources"]) == (["a", "foreign"] if enforced else ["foreign"])
    table = plan["requests"]["table-foreign"]["request"]["metadata"]
    attach = plan["requests"]["attach-foreign"]["request"]["metadata"]
    assert table["parent_id"] == PROJECT and attach["parent_id"] == FOREIGN
    # The review names the project whose subnet the attachment updates.
    assert inventory.conversion_review(_observation(world, plan))[-1] == (
        _permission_in(("a", "the gateway project"), ("foreign", f"project {FOREIGN}"))
        if enforced
        else _permission_in(("foreign", f"project {FOREIGN}"))
    )
    bound = _convert(_owner(world, tmp_path, plan))
    copy = {t["workload_subnet_id"]: t["route_table_id"] for t in bound["targets"]}["foreign"]
    assert world.effective("foreign") == copy
    assert world.tables[copy].metadata.parent_id == PROJECT
    # Each planned source moves once; the foreign subnet keeps its own project.
    assert sorted(i for kind, i in world.effects if kind == "UpdateSubnetRequest") == sorted(
        plan["sources"]
    )
    assert world.subnets["foreign"].metadata.parent_id == FOREIGN
    # The controller proves the new target from the copy's assignment alone.
    NebiusSDKRouteBackend(cloud_client()).verify_target(
        next(
            VMHARouteTarget.model_validate(t)
            for t in bound["targets"]
            if t["route_table_id"] == copy
        )
    )


def _reparent(record: dict, parent: str) -> dict:
    """The same approved request record with only its metadata parent changed."""
    from nebius_vpngw.deploy.ordinary_route_conversion import resolve
    from nebius_vpngw.deploy.ordinary_route_plan import request_record
    from nebius_vpngw.nebius.prepared import PreparedRequest, message

    request = message(resolve(record, {}, {}))
    request.metadata.parent_id = parent
    scope = {k: v for k, v in record.items() if k not in {"type", "sha256", "protobuf", "request"}}
    return request_record(PreparedRequest(request), **scope)


@pytest.mark.parametrize("enforced", [False, True], ids=["plain", "enforced"])
def test_ha_foreign_tenant_is_refused_before_table_creation(
    world, journals, workload_iam, enforced
):
    parents, calls = workload_iam
    parents.update({PROJECT: "tenant-a", FOREIGN: "tenant-b"})
    world.subnet("workload", "10.0.1.0/24", parent=FOREIGN)
    with pytest.raises(ValueError, match="different tenant"):
        _observe(("10.0.1.0/24",), enforced=enforced)
    assert calls == [PROJECT, FOREIGN]
    assert world.effects == []


@pytest.mark.usefixtures("workload_iam")
def test_an_attachment_must_name_the_subnets_own_project(world, journals, tmp_path):
    """REQ-048: ``validate_plan`` binds only the attachment's subnet id, not its parent.

    An attachment without a parent fails the plan check. One naming another
    project than the subnet's own passes it, and prepare's exact readback of
    the subnet refuses it before any effect.
    """
    from nebius_vpngw.deploy.ha_enforced_tables import validate_plan

    world.subnet("a", "10.0.1.0/24", table="a-table")
    world.subnet("foreign", "10.0.3.0/24", parent=FOREIGN)  # on the VPC default table
    plan = _observe(("10.0.1.0/24", "10.0.3.0/24"))["plan"]
    approved = plan["requests"]["attach-foreign"]
    validate_plan(plan)

    plan["requests"]["attach-foreign"] = _reparent(approved, "")
    with pytest.raises(ValueError, match="exact source-subnet authority"):
        validate_plan(plan)

    plan["requests"]["attach-foreign"] = _reparent(approved, PROJECT)
    validate_plan(plan)
    with pytest.raises(RuntimeError, match="changed outside its approved CAS"):
        _owner(world, tmp_path, plan).prepare(admit=lambda: None)
    assert world.effects == []
    assert world.effective("foreign") == DEFAULT


@pytest.mark.parametrize("enforced", [False, True], ids=["plain", "enforced"])
@pytest.mark.usefixtures("workload_iam")
def test_a_selected_subnet_on_another_projects_route_table_is_refused(world, journals, enforced):
    from nebius_vpngw.deploy.apply_diagnostics import Failure, first_failure
    from nebius_vpngw.deploy.recovery import ForeignRouteTable

    world.subnet("a", "10.0.1.0/24", table="a-table")
    world.subnet("foreign", "10.0.3.0/24", table="foreign-table", parent=FOREIGN)

    with pytest.raises(ForeignRouteTable) as raised:
        _observe(("10.0.1.0/24", "10.0.3.0/24"), enforced=enforced)
    assert first_failure(raised.value) == Failure("planning", "foreign-route-table")
    assert world.effects == []


@pytest.mark.usefixtures("workload_iam")
def test_an_enforced_source_may_be_a_selected_subnet_of_another_project(world, journals):
    world.subnet("a", "10.0.1.0/24", table="a-table")
    world.subnet("foreign", "10.0.3.0/24", table="f-table", parent=FOREIGN)
    world.table("f-table")  # the gateway project's table, used by the foreign subnet only
    spec = _spec(enforced=True)
    rows = json.loads(spec.vm_ha.generation.logical_manifests.static_routes_json)
    rows[0]["enforced_routing"]["source_subnets"] = ["10.0.3.0/24"]
    spec.vm_ha.generation.logical_manifests.static_routes_json = json.dumps(rows)
    manager = NS(
        project_id=PROJECT,
        _vm_ha_journal=None,
        _resolve_gateway_network=_gateway_network,
        _gateway_subnet_settings=lambda _spec: {"name": "vpngw-subnet"},
    )

    observed = inventory.observe(
        manager, cloud_client(), spec, ["10.0.1.0/24", "10.0.3.0/24"], allocation=ALLOCATION
    )

    assert observed["sources"] == {"remote": ("foreign",)}
    assert observed["plan"]["desired"] == {"foreign": ["10.9.0.0/16"]}


def test_isolated_plain_observation_is_unchanged(world, journals, monkeypatch):
    from nebius_vpngw.deploy.vm_manager import VMManager

    world.subnet("a", "10.0.1.0/24", table="a-table")
    world.subnet("b", "10.0.2.0/24", table="b-table")
    world.subnet("foreign", "10.5.0.0/24", table="foreign-table", parent=FOREIGN)
    world.static("customer", "a-table", "172.16.0.0/16")
    world.owned("bgp", "b", "192.168.1.0/24")
    manager = VMManager(project_id=PROJECT, region="eu-north1")
    for name, value in {
        "_get_client": cloud_client,
        "_discover_vm_ha_members": lambda _client, _spec: {},
        "_find_ha_allocation_by_name": lambda _api, _name: None,
        "_optional_cloud": lambda _client: None,
        "_resolve_gateway_network": _gateway_network,
        "_gateway_subnet_settings": lambda _spec: {"name": "vpngw-subnet"},
    }.items():
        monkeypatch.setattr(manager, name, value)
    prefixes = ["10.0.1.0/24", "10.0.2.0/24"]

    current = manager.observe_vm_ha_migration_state(_spec(), prefixes)
    with monkeypatch.context() as before:
        # The previous release returned no inventory for plain VM-HA.
        before.setattr(inventory, "observe", lambda *_a, **_k: None)
        previous = manager.observe_vm_ha_migration_state(_spec(), prefixes)

    assert current == previous
    assert "enforced_table_plan" not in current
    assert [t["route_table_id"] for t in current["route_targets"]] == ["a-table", "b-table"]
    assert sorted(r["route_id"] for r in current["routes"]) == ["bgp", "customer"]


# --- retiring vpngw's routes from an emptied source (after ACTIVE) --------------------


def _authority_for(
    table, subnet, kind=ManagedRouteKind.BGP, *, cluster=CLUSTER, allocation=ALLOCATION
):
    """VM-HA authority labels for ``subnet``'s target on ``table`` (its old table)."""
    return NebiusSDKRouteBackend._authority_labels(
        cluster_id=cluster,
        allocation_id=allocation,
        route_target=VMHARouteTarget(
            project_id=PROJECT,
            network_id=NETWORK,
            workload_subnet_id=subnet,
            route_table_id=table,
        ),
        route_kind=kind,
    )


def _retire(owner: Transition, bound: dict, **overrides):
    from nebius_vpngw.deploy.ha_enforced_tables import retire_emptied_sources

    return retire_emptied_sources(
        owner.services,
        owner.journal.snapshot(),
        cluster=overrides.get("cluster", CLUSTER),
        allocation=overrides.get("allocation", ALLOCATION),
        bound_tables={t["route_table_id"] for t in bound["targets"]},
    )


def _deletes(world: World) -> list[str]:
    return [identifier for kind, identifier in world.effects if kind == "DeleteRouteRequest"]


def _emptied_default(world: World, *, desired=None, previous=None):
    """Subnet ``a`` alone on the VPC default, converted and committed."""
    world.subnet("a", "10.0.1.0/24")
    world.owned("bgp", "a", "192.168.1.0/24")
    world.owned("static", "a", "192.168.9.0/24", ManagedRouteKind.STATIC)
    world.static("customer", DEFAULT, "172.16.0.0/16")
    world.redistributed("platform", DEFAULT, "10.200.0.0/16")
    plan = _plan(world, ("a",), desired=desired, previous=previous)
    assert plan is not None and plan["sources"]["a"]["table"] == DEFAULT
    return plan


def test_emptied_source_retires_recorded_and_later_owner_routes_only(world, tmp_path):
    plan = _emptied_default(world)
    owner = _owner(world, tmp_path, plan)
    owner.prepare(admit=lambda: None)
    # The live owner learns a prefix after approval: commit never records it.
    world.owned("bgp-late", "a", "192.168.2.0/24")
    owner.cutover(quiescent=lambda: None)
    bound = owner.commit()
    assert sorted(bound["retired_routes"]) == ["bgp", "static"]
    # After the commit, routes that match neither rule appear in the old table.
    old = {"table": DEFAULT, "subnet": "a"}
    world.static(
        "other-cluster",
        DEFAULT,
        "192.168.3.0/24",
        hop=ALLOCATION,
        labels=_authority_for(**old, cluster="cluster-2"),
    )
    world.static(
        "other-allocation",
        DEFAULT,
        "192.168.4.0/24",
        hop="allocation-2",
        labels=_authority_for(**old, allocation="allocation-2"),
    )
    world.static(
        "other-hop",
        DEFAULT,
        "192.168.5.0/24",
        hop="customer-next-hop",
        labels=_authority_for(**old),
    )
    copy = world.effective("a")
    world.static(
        "new-target",
        DEFAULT,
        "192.168.6.0/24",
        hop=ALLOCATION,
        labels=_authority_for(copy, "a"),
    )
    journal = owner.journal.path.read_bytes()

    assert _retire(owner, bound) == ("bgp", "bgp-late", "static")

    assert sorted(_deletes(world)) == ["bgp", "bgp-late", "static"]
    assert sorted(r.metadata.name for r in world.in_table(DEFAULT)) == [
        "customer",
        "new-target",
        "other-allocation",
        "other-cluster",
        "other-hop",
        "platform-redistributed",
    ]
    assert DEFAULT in world.tables  # the table itself is kept
    assert world.effective("a") == copy and len(world.in_table(copy)) > 0
    # No journal write: the format and the records for destroy stay as they were.
    assert owner.journal.path.read_bytes() == journal
    # A rerun repeats the reads and finds nothing left to retire.
    assert _retire(owner, bound) == ()
    assert len(_deletes(world)) == 3


def test_a_source_that_keeps_a_consumer_is_only_released(world, tmp_path):
    world.subnet("a", "10.0.1.0/24", table="custom")
    world.subnet("other", "10.9.0.0/24", table="custom")
    world.owned("bgp", "a", "192.168.1.0/24")
    world.static("customer", "custom", "172.16.0.0/16")
    plan = _plan(world, ("a",))
    assert plan is not None
    owner = _owner(world, tmp_path, plan)
    bound = _convert(owner)
    assert list(bound["retired_routes"]) == ["bgp"]

    assert _retire(owner, bound) == ()
    assert _deletes(world) == []
    assert "bgp" in world.routes and world.effective("other") == "custom"
    assert owner.journal.snapshot()["bindings"]["retired_routes"] == bound["retired_routes"]


def test_a_recorded_route_changed_since_its_snapshot_is_kept(world, tmp_path):
    plan = _emptied_default(world)
    owner = _owner(world, tmp_path, plan)
    bound = _convert(owner)
    # Still the old target's authority labels and next hop, but no longer the
    # exact route commit recorded: the record governs, so it stays.
    world.routes["static"].metadata.name = "renamed"

    assert _retire(owner, bound) == ("bgp",)
    assert "static" in world.routes and "bgp" not in world.routes


def test_only_this_lifecycle_and_a_complete_transaction_identify_work(world, tmp_path):
    plan = _emptied_default(world)
    owner = _owner(world, tmp_path, plan)
    owner.prepare(admit=lambda: None)
    owner.cutover(quiescent=lambda: None)
    # Attached but not committed: nothing is retired yet.
    assert _retire(owner, {"targets": []}) == ()
    bound = owner.commit()
    assert _retire(owner, bound, cluster="cluster-2") == ()
    assert _retire(owner, bound, allocation="allocation-2") == ()
    # A current lifecycle target is never a retirement source.
    from nebius_vpngw.deploy.ha_enforced_tables import retire_emptied_sources

    assert (
        retire_emptied_sources(
            owner.services,
            owner.journal.snapshot(),
            cluster=CLUSTER,
            allocation=ALLOCATION,
            bound_tables={DEFAULT},
        )
        == ()
    )
    assert _deletes(world) == []


def test_an_uncertain_delete_is_settled_by_not_found(world, tmp_path):
    plan = _emptied_default(world)
    owner = _owner(world, tmp_path, plan)
    bound = _convert(owner)

    def lost_response(identifier):
        # The delete takes effect, then its response is lost.
        del world.routes[identifier]
        raise _status(grpc.StatusCode.UNAVAILABLE)

    world.on_delete = lost_response
    assert _retire(owner, bound) == ("bgp", "static")
    assert "bgp" not in world.routes and "static" not in world.routes


def test_a_delete_not_proved_by_not_found_fails_and_a_rerun_finishes(world, tmp_path):
    plan = _emptied_default(world)
    owner = _owner(world, tmp_path, plan)
    bound = _convert(owner)

    def refused(identifier):
        if identifier == "static":
            raise _status(grpc.StatusCode.PERMISSION_DENIED)

    world.on_delete = refused
    with pytest.raises(RuntimeError, match="did not remove the route"):
        _retire(owner, bound)
    assert "bgp" not in world.routes and "static" in world.routes

    world.on_delete = None
    assert _retire(owner, bound) == ("static",)
    assert "static" not in world.routes


def test_an_interrupted_retirement_is_retried_by_the_next_apply(world, tmp_path, monkeypatch):
    from nebius_vpngw.deploy import ha_enforced_activation
    from nebius_vpngw.deploy.vm_ha_lifecycle import VMHALifecycleStatus

    plan = _emptied_default(world)
    owner = _owner(world, tmp_path, plan)
    bound = _convert(owner)
    monkeypatch.setattr(ha_enforced_activation, "TableJournal", lambda *_a: owner.journal)
    state = NS(
        status=VMHALifecycleStatus.ACTIVE,
        project_id=PROJECT,
        gateway_name=GATEWAY,
        cluster_id=CLUSTER,
        allocation_id=ALLOCATION,
        route_targets=tuple(json.dumps(t) for t in bound["targets"]),
    )
    manager = NS(_get_client=cloud_client)

    def interrupted(identifier):
        if identifier == "static":
            raise KeyboardInterrupt

    world.on_delete = interrupted
    with pytest.raises(KeyboardInterrupt):
        ha_enforced_activation.retire_after_active(manager, state)
    assert _deletes(world) == ["bgp"] and "static" in world.routes

    # The next apply reaches ACTIVE again and repeats the same observation.
    world.on_delete = None
    assert ha_enforced_activation.retire_after_active(manager, state) == ("static",)
    assert ha_enforced_activation.retire_after_active(manager, state) == ()
    # Not ACTIVE yet, or no manager: nothing is read or retired.
    activating = NS(**{**vars(state), "status": VMHALifecycleStatus.ACTIVATING})
    assert ha_enforced_activation.retire_after_active(manager, activating) == ()
    assert ha_enforced_activation.retire_after_active(None, state) == ()


def test_a_retirement_failure_is_the_typed_resumable_cause(world, tmp_path, monkeypatch):
    from nebius_vpngw.deploy import ha_enforced_activation
    from nebius_vpngw.deploy.recovery import CAUSES
    from nebius_vpngw.deploy.vm_ha_lifecycle import VMHALifecycleStatus

    plan = _emptied_default(world)
    owner = _owner(world, tmp_path, plan)
    bound = _convert(owner)
    monkeypatch.setattr(ha_enforced_activation, "TableJournal", lambda *_a: owner.journal)

    def denied(_identifier):
        raise _status(grpc.StatusCode.PERMISSION_DENIED)

    world.on_delete = denied
    state = NS(
        status=VMHALifecycleStatus.ACTIVE,
        project_id=PROJECT,
        gateway_name=GATEWAY,
        cluster_id=CLUSTER,
        allocation_id=ALLOCATION,
        route_targets=tuple(json.dumps(t) for t in bound["targets"]),
    )

    with pytest.raises(RouteConversionBlocked) as blocked:
        ha_enforced_activation.retire_after_active(NS(_get_client=cloud_client), state)

    assert blocked.value.first.predicate == "source-retirement-incomplete"
    assert blocked.value.first.phase == "ordinary-route-execute"
    reason, action, prerequisite = CAUSES["source-retirement-incomplete"]
    assert "Forwarding is unchanged" in action and prerequisite
    # An unchanged apply short-circuits: only an activating apply retries it.
    assert "rerun apply" not in action
    assert "apply with nothing to change does not retry" in action
    assert "next apply that activates the gateway" in action
    assert "newer conversion completes" in action and "destroy removes" in action
    # The committed conversion is untouched.
    assert owner.journal.snapshot()["transaction"]["phase"] == "complete"
    assert world.effective("a") == bound["targets"][0]["route_table_id"]


def test_enforced_plans_retire_from_an_emptied_source_the_same_way(world, tmp_path):
    world.subnet("a", "10.0.1.0/24")
    world.owned("enforced", "a", "198.18.0.0/24", ManagedRouteKind.ENFORCED)
    world.owned("bgp", "a", "192.168.1.0/24")
    world.static("customer", DEFAULT, "172.16.0.0/16")
    wanted = {"a": ["198.18.0.0/24"]}
    history = {"desired": wanted, "predecessors": {}}
    plan = _plan(world, ("a",), desired=wanted, previous=history)
    assert plan is not None and plan["desired"] == wanted
    owner = _owner(world, tmp_path, plan)
    owner.prepare(admit=lambda: None)
    world.owned("bgp-late", "a", "192.168.2.0/24")
    owner.cutover(quiescent=lambda: None)
    bound = owner.commit()
    assert sorted(bound["retired_routes"]) == ["bgp", "enforced"]

    assert _retire(owner, bound) == ("bgp", "bgp-late", "enforced")
    assert [r.metadata.name for r in world.in_table(DEFAULT)] == ["customer"]
    copied = {
        r.spec.destination.cidr
        for r in world.in_table(world.effective("a"))
        if not simulated_route_is_redistributed(r)
    }
    assert copied == {"172.16.0.0/16", "192.168.1.0/24", "198.18.0.0/24"}


def test_destroy_ownership_tolerates_an_already_retired_route(world, tmp_path, monkeypatch):
    from nebius_vpngw.deploy import ha_enforced_tables
    from nebius_vpngw.deploy.destroy import NebiusDestroyBackend

    plan = _emptied_default(world)
    owner = _owner(world, tmp_path, plan)
    bound = _convert(owner)
    remaining = observations.route(world.routes["static"])

    def denied(identifier):
        if identifier == "static":
            raise _status(grpc.StatusCode.PERMISSION_DENIED)

    world.on_delete = denied
    with pytest.raises(RuntimeError):
        _retire(owner, bound)
    monkeypatch.setattr(ha_enforced_tables, "TableJournal", lambda *_a: owner.journal)
    backend = NebiusDestroyBackend.__new__(NebiusDestroyBackend)
    backend.lifecycle_state = NS(project_id=PROJECT, gateway_name=GATEWAY)
    # Destroy still owns the record that is left; the retired one simply is
    # no longer in its inventory, and the record of it is never consulted.
    assert "bgp" not in world.routes and "bgp" in bound["retired_routes"]
    assert backend._ha_route_is_owned(remaining, DEFAULT, ALLOCATION)


# --- refusing an unpopulated copy before any writer is fenced -------------------------


def test_the_pre_window_check_refuses_without_effects_and_a_rerun_resumes(world, tmp_path):
    from nebius_vpngw.deploy.ha_enforced_activation import BoundTransition

    world.subnet("a", "10.0.1.0/24", table="custom")
    world.subnet("other", "10.9.0.0/24", table="custom")
    world.static("customer", "custom", "172.16.0.0/16")
    world.redistributed("platform", "custom", "10.200.0.0/16")
    world.lagging = True
    plan = _plan(world, ("a",))
    assert plan is not None
    owner = _owner(world, tmp_path, plan)
    owner.prepare(admit=lambda: None)
    bound = BoundTransition(owner, None, None, None)  # type: ignore[arg-type]
    effects, journal = list(world.effects), owner.journal.path.read_bytes()

    with pytest.raises(RouteConversionBlocked) as blocked:
        bound.require_copies_populated()

    assert blocked.value.first.predicate == "private-copy-incomplete"
    assert world.effects == effects and owner.journal.path.read_bytes() == journal
    assert world.effective("a") == "custom"
    world.populate(t.route_table_id for t in owner.targets())
    bound.require_copies_populated()
    owner.cutover(quiescent=lambda: None)
    owner.commit()
    # Settled attachments are not re-checked.
    bound.require_copies_populated()


def test_the_cutover_checks_the_copies_before_installing_the_binding_barrier(world, tmp_path):
    from nebius_vpngw.deploy.ha_enforced_activation import BoundTransition

    world.subnet("a", "10.0.1.0/24", table="custom")
    world.subnet("other", "10.9.0.0/24", table="custom")
    world.redistributed("platform", "custom", "10.200.0.0/16")
    world.lagging = True
    plan = _plan(world, ("a",))
    assert plan is not None
    owner = _owner(world, tmp_path, plan)
    owner.prepare(admit=lambda: None)
    barriers: list[bool] = []

    class Handoff:
        def enforcement_barrier(self, *, install, **_kw):
            barriers.append(install)
            return {}

    nodes = ("node-0", "node-1")
    locked = [
        (NS(hostname=f"gateway-{i}", vm_ha_node=NS(node_id=node)), None, None, None)
        for i, node in enumerate(nodes)
    ]
    lifecycle = NS(
        state=NS(
            transaction=NS(operation_id="operation"),
            members=[NS(node_id=node, compute_id="compute-" + node) for node in nodes],
        )
    )
    bound = BoundTransition(owner, None, lifecycle, NS(nodes=[NS(node_id=n) for n in nodes]))  # type: ignore[arg-type]

    with pytest.raises(RouteConversionBlocked) as blocked:
        bound.cutover(
            ssh=None,
            locked=locked,
            local={},
            operation="operation",
            handoffs={f"gateway-{i}": Handoff() for i in range(2)},
        )

    assert blocked.value.first.predicate == "private-copy-incomplete"
    # Neither fenced guest had the new binding installed, and nothing attached.
    assert barriers == []
    assert all(kind != "UpdateSubnetRequest" for kind, _ in world.effects)


class _Reached(Exception):
    """The activation got past the pre-window check to its next effect."""


def _activation(monkeypatch, tmp_path, *, retained: bool, populated: bool):
    """Drive ``cli._activate_bound_vm_ha`` up to its first lock or writer stop."""
    from nebius_vpngw import cli
    from nebius_vpngw.deploy import ha_enforced_activation, rolling_upgrade, vm_ha_apply_owner

    calls: list[tuple[str, str]] = []
    state = NS(
        status=None,
        transaction=NS(
            operation_id="operation",
            approval_kind="apply",
            resource_bindings=(),
            completed_effects=[],
            pending_effect=None,
            replacement_host_recovery=None,
        ),
    )

    def begin(effect, **_kw):
        calls.append(("begin", effect))
        if effect.startswith(("prepare-heartbeat-", "install-apply-lock-")):
            raise _Reached(effect)

    def complete(effect, **_kw):
        calls.append(("complete", effect))
        state.transaction.completed_effects.append(effect)

    def check():
        calls.append(("check", "copies"))
        if not populated:
            raise RouteConversionBlocked("private-copy-incomplete", executing=True)

    def ssh_call(name):
        def call(*_a, **_kw):
            calls.append(("ssh", name))
            if name == "stage_vm_ha_config":
                return NS(
                    node_id=_a[1].vm_ha_node.node_id,
                    generation_id="g" * 64,
                    configuration_digest="c",
                    static_routes_digest="s",
                    bgp_policy_digest="b",
                )
            raise _Reached(name)

        return call

    binding = NS(cluster_id=CLUSTER, nodes=())
    transition = NS(
        binding=binding,
        require_copies_populated=check,
        cutover=lambda **_kw: calls.append(("cutover", "")),
    )
    monkeypatch.setattr(ha_enforced_activation, "prepare", lambda *_a: transition)
    monkeypatch.setattr(cli, "_vm_ha_bound_owner_node_id", lambda *_a: "node-0")
    instances = [NS(hostname=f"gateway-{i}", vm_ha_node=NS(node_id=f"node-{i}")) for i in (1, 0)]
    monkeypatch.setattr(cli, "_vm_ha_apply_order_for_owner", lambda *_a: instances)
    monkeypatch.setattr(cli, "_vm_ha_activation_blockers", lambda: ())
    monkeypatch.setattr(cli, "_vm_ha_apply_operation_id", lambda _b: "operation")
    monkeypatch.setattr(rolling_upgrade, "authority", lambda _s: None)
    monkeypatch.setattr(vm_ha_apply_owner, "require_unchanged", lambda *_a, **_k: None)
    ssh = NS(
        **{
            name: ssh_call(name)
            for name in (
                "stage_vm_ha_config",
                "install_vm_ha_apply_lock",
                "stop_vm_ha_mutation_services",
                "verify_vm_ha_apply_inhibition_quiescent",
            )
        }
    )
    manager = NS(observe_vm_ha_migration_state=lambda *_a: {"owner": "node-0"})
    hosts = {i.hostname: "192.0.2.1" for i in instances}
    try:
        cli._activate_bound_vm_ha(
            _config_target=lambda _i: "192.0.2.1",
            apply_report=NS(artifact=NS(sha256="a" * 64, dependency_plans=())),
            command_journal=None,
            enrollment_hosts=frozenset() if retained else frozenset({"gateway-1"}),
            finish_attachments=lambda: None,
            ha_command=None,
            ha_intent=None,
            lifecycle_journal=NS(state=state, begin=begin, complete=complete),
            lifecycle_state=state,
            lifecycle_targets=hosts,
            local_cfg={},
            local_config_file=tmp_path / "config.yaml",
            management_key_path=None,
            ordinary_handoffs={},
            plan=NS(gateway_group=object(), gateway={}),
            planned_instances=instances,
            prepare_vm_ha_peer_rotation=False,
            recreate_gw=False,
            result_report=None,
            ssh=ssh,
            ssh_client_auth=None,
            ssh_policy=None,
            standby_replacement_inhibition=None,
            upgrade_recovery=None,
            vm_ha_credential_plan=NS(source_path=tmp_path / "credentials.json"),
            vm_ha_existing_members=hosts,
            vm_ha_migration_active_name=None,
            vm_ha_missing_standby_replacement=None,
            vm_ha_progress_sink=None,
            vm_ha_runtime_binding=binding,
            vm_spec={},
            vm_manager=manager,
        )
    except (RouteConversionBlocked, _Reached) as error:
        return calls, error
    raise AssertionError("activation passed every fencing step")


@pytest.mark.parametrize("retained", [True, False], ids=["coordinated", "fresh-pair"])
def test_activation_refuses_an_unpopulated_copy_before_any_lock_or_stop(
    monkeypatch, tmp_path, retained
):
    calls, error = _activation(monkeypatch, tmp_path, retained=retained, populated=False)

    assert isinstance(error, RouteConversionBlocked)
    assert error.first.predicate == "private-copy-incomplete"
    # Only staging ran: no journal intent, lock, writer stop or cutover.
    assert [c for c in calls if c[0] != "ssh"] == [
        ("begin", "stage-node-1"),
        ("complete", "stage-node-1"),
        ("begin", "stage-node-0"),
        ("complete", "stage-node-0"),
        ("check", "copies"),
    ]
    assert {name for kind, name in calls if kind == "ssh"} == {"stage_vm_ha_config"}

    # A rerun once the platform has populated the copy goes on to fence.
    calls, reached = _activation(monkeypatch, tmp_path, retained=retained, populated=True)
    assert isinstance(reached, _Reached)
    assert calls[-2:] == [
        ("check", "copies"),
        ("begin", "prepare-heartbeat-upgrade" if retained else "prepare-heartbeat-initial"),
    ]


# --- reviewing a conversion: dry-run and approval lines, quota (stage 4a-ii) -----------


def _mixed(world: World) -> dict:
    """One selected subnet on the VPC default and two sharing a custom table."""
    world.subnet("a", "10.0.1.0/24")  # inherits the VPC default
    world.subnet("b", "10.0.2.0/24", table="shared")
    world.subnet("c", "10.0.3.0/24", table="shared")
    world.subnet("other", "10.9.0.0/24", table="shared")  # not selected
    world.owned("bgp-a", "a", "192.168.1.0/24")
    world.static("customer", "shared", "172.16.0.0/16")
    plan = _plan(world, ("a", "b", "c"))
    assert plan is not None
    return plan


def _permission(*subnets: str) -> str:
    """The review line naming the subnet update permission the attachments need."""
    noun = "subnet" if len(subnets) == 1 else "subnets"
    return (
        f"the conversion needs permission to update {len(subnets)} {noun} "
        f"({', '.join(subnets)}) in the gateway project; grant it before apply, since a "
        "denied update (subnet-update-permission) leaves the gateway pair stopped until "
        "apply is rerun"
    )


def _permission_in(*groups: tuple[str, str]) -> str:
    """The permission review line when an attached subnet is another project's."""
    noun = "subnet" if len(groups) == 1 else "subnets"
    where = "; ".join(f"{subnet} in {project}" for subnet, project in groups)
    return (
        f"the conversion needs permission to update {len(groups)} {noun} "
        f"({where}); grant it before apply, since a "
        "denied update (subnet-update-permission) leaves the gateway pair stopped until "
        "apply is rerun"
    )


MIXED_REVIEW = (
    "subnet a: route table default-table is not isolated (the VPC default); "
    "create a private copy with 1 route copied",
    "subnet b: route table shared is not isolated (shared with 2 other subnets); "
    "create a private copy with 1 route copied",
    "subnet c: route table shared is not isolated (shared with 2 other subnets); "
    "create a private copy with 1 route copied",
    "retire 1 vpngw-owned route from route table default-table after activation; "
    "no subnet uses it after the move",
    "route table shared keeps 1 other subnet; vpngw routes there are left in place",
    _permission("a", "b", "c"),
)


def test_review_names_each_conversion_and_what_happens_to_each_source(world):
    plan = _mixed(world)

    assert inventory.conversion_review(_observation(world, plan)) == MIXED_REVIEW


def test_review_retires_from_a_custom_source_only_its_selected_subnets_used(world):
    world.subnet("a", "10.0.1.0/24", table="shared")
    world.subnet("b", "10.0.2.0/24", table="shared")
    world.static("customer", "shared", "172.16.0.0/16")
    world.static("other-customer", "shared", "172.17.0.0/16")
    plan = _plan(world, ("a", "b"))
    assert plan is not None

    assert inventory.conversion_review(_observation(world, plan)) == (
        "subnet a: route table shared is not isolated (shared with 1 other subnet); "
        "create a private copy with 2 routes copied",
        "subnet b: route table shared is not isolated (shared with 1 other subnet); "
        "create a private copy with 2 routes copied",
        "retire 0 vpngw-owned routes from route table shared after activation; "
        "no subnet uses it after the move",
        _permission("a", "b"),
    )


def test_review_of_an_enforced_change_on_an_isolated_table(world):
    world.subnet("a", "10.0.1.0/24", table="custom")
    world.static("customer", "custom", "172.16.0.0/16")
    plan = _plan(world, ("a",), desired={"a": ["198.18.0.0/24"]})
    assert plan is not None

    assert inventory.conversion_review(_observation(world, plan)) == (
        "subnet a: route table custom changes under the enforced routing plan; "
        "create a private copy with 1 route copied and 1 enforced route added",
        "retire 0 vpngw-owned routes from route table custom after activation; "
        "no subnet uses it after the move",
        _permission("a"),
    )


def test_an_isolated_or_completed_deployment_shows_no_conversion(world, tmp_path):
    world.subnet("a", "10.0.1.0/24", table="a-table")
    assert _plan(world, ("a",)) is None
    isolated = {"route_targets": [world.target("a").model_dump(mode="json")]}
    assert inventory.conversion_review(isolated) == ()
    assert inventory.pending_table_plan(isolated) is None

    world.subnet("b", "10.0.2.0/24")
    plan = _plan(world, ("a", "b"))
    assert plan is not None
    _convert(_owner(world, tmp_path, plan))
    # The completed plan is audit only: every target now names its copy.
    completed = _observation(world, plan)
    assert inventory.conversion_review(completed) == ()
    assert inventory.pending_table_plan(completed) is None
    assert inventory.private_table_creations(completed) == 0


def _review(monkeypatch, world: World, plan: dict, journal: Any = None):
    from nebius_vpngw import cli
    from nebius_vpngw.deploy import ha_enforced_tables

    monkeypatch.setattr(
        ha_enforced_tables,
        "TableJournal",
        lambda *_a, **_k: journal or NS(snapshot=lambda: None),
    )
    manager = NS(project_id=PROJECT, tenant_id=TENANT, region=REGION, _get_client=cloud_client)
    return cli._vm_ha_table_conversion_review(
        manager, {}, _observation(world, plan), project=PROJECT, gateway=GATEWAY
    )


@pytest.fixture
def quota(monkeypatch):
    fake = FakeQuotas()
    fake.install(monkeypatch.setattr)
    return fake


def test_review_adds_quota_lines_for_the_tables_and_routes_needed(world, monkeypatch, quota):
    quota.set(TENANT, TABLES, limit=60, usage=17)
    quota.set(TENANT, ROUTES, limit=500, usage=40)
    plan = _mixed(world)

    lines = _review(monkeypatch, world, plan)

    assert lines == (
        *MIXED_REVIEW,
        "route tables: +3 (tenant quota vpc.routetable.count in us-central1: 17 of 60 used)",
        "routes: +3 (tenant quota vpc.route.count in us-central1: 40 of 500 used)",
    )


def test_review_names_an_explicitly_attached_vpc_default_as_the_default(world, monkeypatch, quota):
    quota.set(TENANT, TABLES, limit=60, usage=17)
    quota.set(TENANT, ROUTES, limit=500, usage=40)
    world.subnet("a", "10.0.1.0/24", table="custom")
    world.subnet("b", "10.0.2.0/24", table=DEFAULT)  # names the VPC default itself
    world.owned("enforced-a", "a", "198.18.0.0/24", ManagedRouteKind.ENFORCED)
    world.owned("enforced-b", "b", "198.18.0.0/24", ManagedRouteKind.ENFORCED)
    wanted = {"a": ["198.18.0.0/24"], "b": ["198.18.0.0/24"]}
    # Unchanged enforced intent: ``b`` converts only because its table is the
    # VPC default, which it has to itself.
    plan = _plan(world, ("a", "b"), desired=wanted, previous={"desired": wanted})
    assert plan is not None and list(plan["sources"]) == ["b"]
    assert plan["sources"]["b"]["consumers"] == ["b"]
    reason = "subnet b: route table default-table is not isolated (the VPC default); "

    lines = _review(monkeypatch, world, plan)

    assert lines[0].startswith(reason)
    assert not any("changes under the enforced routing plan" in line for line in lines)
    assert inventory.source_defaults(cloud_client(), plan) == {DEFAULT}
    observation = _observation(world, plan)
    assert inventory.conversion_review(observation, default_tables={DEFAULT})[0].startswith(reason)
    # Another table, read as no default, keeps the enforced-plan wording.
    assert (
        "changes under the enforced routing plan"
        in (inventory.conversion_review(observation, default_tables=set())[0])
    )


@pytest.mark.parametrize(
    ("exceeded", "limits"),
    [("route-table-quota", {TABLES: 19, ROUTES: 500}), ("route-quota", {TABLES: 60, ROUTES: 42})],
)
def test_a_conversion_the_quota_cannot_hold_is_refused_before_any_effect(
    world, monkeypatch, quota, capsys, exceeded, limits
):
    from nebius_vpngw.deploy.apply_diagnostics import first_failure

    quota.set(TENANT, TABLES, limit=limits[TABLES], usage=17)
    quota.set(TENANT, ROUTES, limit=limits[ROUTES], usage=40)
    plan = _mixed(world)

    with pytest.raises(RouteConversionBlocked) as refused:
        _review(monkeypatch, world, plan)

    assert first_failure(refused.value).predicate == exceeded
    assert first_failure(refused.value).phase == "planning"
    assert world.effects == []
    # The refusal still shows the review, quota included, to a dry-run.
    output = " ".join(capsys.readouterr().out.split())
    assert "subnet a: route table default-table is not isolated (the VPC default)" in output
    assert "route tables: +3" in output


def test_an_unreadable_quota_never_refuses_and_the_review_says_so(world, monkeypatch, quota):
    quota.fail(TENANT, TABLES, grpc.StatusCode.PERMISSION_DENIED)  # ROUTES: NOT_FOUND
    plan = _mixed(world)

    lines = _review(monkeypatch, world, plan)

    assert lines[-2:] == (
        "route tables: +3 (quota not readable)",
        "routes: +3 (quota not readable)",
    )


def test_a_resumed_conversion_does_not_count_what_it_already_created(
    world, monkeypatch, quota, tmp_path
):
    quota.set(TENANT, TABLES, limit=20, usage=20)  # full: the copies already exist
    quota.set(TENANT, ROUTES, limit=43, usage=43)
    plan = _mixed(world)
    owner = _owner(world, tmp_path, plan)
    owner.prepare(admit=lambda: None)

    lines = _review(monkeypatch, world, plan, owner.journal)

    # Still pending (no subnet moved), but nothing is left to create.
    assert lines == MIXED_REVIEW
