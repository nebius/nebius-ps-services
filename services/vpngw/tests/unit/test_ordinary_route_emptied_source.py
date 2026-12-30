"""Stage 4a-i E5: a conversion source no subnet uses any more loses vpngw's routes.

Real ordinary discovery, planning and execution over the real-SDK cloud of the
infrastructure identity test, with the route-table, route and subnet writes
faked the way the VPC applies them: a created table gets every redistributed
route of the network on its own, and a subnet update moves the subnet between
the two tables' assignments.

The scenario is the stage-4a upgrade: a gateway applied before 4a with two
selected subnets (``wl-1``, ``wl-3``) sharing one custom table, so vpngw's own
routes live in that table next to a customer route, default egress and a
redistributed route. The reviewed 4a apply copies the table for each subnet,
moves both, and then retires vpngw's routes from the table nobody uses.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
from copy import deepcopy
from types import SimpleNamespace as NS
from typing import Any

import pytest
from nebius.api.nebius.common.v1 import ResourceMetadata
from nebius.api.nebius.vpc import v1 as vpc
from tests.route_fixtures import simulated_route_is_redistributed, simulated_route_status
from tests.sdk_boundary import cloud_client
from tests.unit.test_ordinary_route_infrastructure_identity import (
    PROJECT,
    _cloud,
    _install,
    _local,
    _metadata,
    _route,
    _subnet,
    _Waitable,
)
from tests.unit.test_ordinary_route_plan import world  # noqa: F401

from nebius_vpngw.apply_approval import digest
from nebius_vpngw.deploy import ordinary_route_command
from nebius_vpngw.deploy.ordinary_route_command import _observe_plan
from nebius_vpngw.deploy.ordinary_route_conversion import (
    EMPTIED_SOURCES,
    SOURCE_EMPTIED,
    retires_emptied_source,
)
from nebius_vpngw.deploy.ordinary_route_discovery import Discovery
from nebius_vpngw.deploy.ordinary_route_execute import execute
from nebius_vpngw.deploy.ordinary_route_ownership import RouteJournal
from nebius_vpngw.deploy.ordinary_route_plan import inspect, intent, request_record
from nebius_vpngw.deploy.route_manager import RouteManager
from nebius_vpngw.nebius import observations
from nebius_vpngw.nebius.errors import SubmissionUncertain
from nebius_vpngw.nebius.mutations import clone_nebius_sdk_message as clone
from nebius_vpngw.nebius.pagination import NebiusPaginationError
from nebius_vpngw.nebius.prepared import PreparedRequest

SHARED = "table-wl1"
PREFIXES = ("10.0.1.0/24", "10.0.3.0/24")
READY = vpc.RouteTableStatus.State.READY

# ``apply_approval.digest`` of what the pre-4a planner produced in two of this
# module's scenarios. Captured by running these same fakes (``_world``,
# ``_discovery``, ``_plan``) against the source of commit e0ddd8ba exported with
# ``git archive`` (its Discovery, ``_observe_plan`` and ``convert``), never by
# the current code:
# - the route intent it froze for the shared-table deployment before any
#   static route existed (``_world(applied=False)``), and
# - the plan it selected once enforced routing was enabled on the applied
#   deployment, without a redistributed route (pre-4a would have copied one).
PRE_4A_UNSTARTED_INTENT = "236f149c290c09e7203a549cc1f452ba60fe1be4b84a6ca44d14a9cca3c7e06c"
PRE_4A_ENFORCED_PLAN = "7f1e65e78459bcf0642a07d1b042601af88bbb7035f712f3f258cfc75dc6adc7"


def as_selected_by_e0ddd8ba(plan: dict) -> dict:
    """``plan`` with each private copy named as e0ddd8ba named it.

    Releases before the copy-name fix named a copy from the gateway and copy
    only (``copy_name`` now adds the source table and subnet revision). A plan
    selected and started before an upgrade resumes with the requests it
    recorded, names included, so a fixture standing for one keeps that name.
    """
    plan = deepcopy(plan)
    for label, record in plan["requests"].items():
        if record["type"] != "CreateRouteTableRequest":
            continue
        request = record["request"]
        renamed = vpc.CreateRouteTableRequest(
            metadata=ResourceMetadata(
                parent_id=request["metadata"]["parent_id"],
                name="vpngw-private-" + digest([plan["gateway"], record["copy_id"]])[:32],
                labels=request["metadata"]["labels"],
            ),
            spec=vpc.RouteTableSpec(network_id=request["spec"]["network_id"]),
        )
        scope = {
            key: value
            for key, value in record.items()
            if key not in {"type", "sha256", "protobuf", "request"}
        }
        plan["requests"][label] = request_record(PreparedRequest(renamed), **scope)
    return plan


def _subnet_named(cloud: NS, identifier: str) -> Any:
    return next(subnet for subnet in cloud.subnets if subnet.metadata.id == identifier)


def _attach(cloud: NS, identifier: str, table: str) -> None:
    """Point ``identifier`` at ``table`` and move it between table assignments."""

    subnet = _subnet_named(cloud, identifier)
    default = cloud.networks[subnet.spec.network_id].status.default_route_table_id
    previous = str(subnet.status.route_table.id or "") or default
    subnet.spec.route_table_id = table
    subnet.status.route_table = vpc.SubnetAssociatedRouteTable(id=table)
    if previous in cloud.tables:
        before = cloud.tables[previous].status.assignment
        before.subnets = [value for value in before.subnets if value != identifier]
    after = cloud.tables[table].status.assignment
    after.subnets = [*after.subnets, identifier]


def _redistributed(identifier: str, table: str, cidr: str = "10.200.0.0/16") -> vpc.Route:
    return vpc.Route(
        metadata=_metadata(identifier, table),
        spec=vpc.RouteSpec(
            destination=vpc.DestinationMatch(cidr=cidr),
            next_hop=vpc.NextHop(default_egress_gateway=True),
        ),
        status=simulated_route_status("redistributed"),
    )


def _upgrade_cloud(*, redistributed: bool = True) -> NS:
    """``wl-1`` and ``wl-3`` share the custom table ``table-wl1``, nothing else does."""

    cloud = _cloud()
    _attach(cloud, "wl-3", SHARED)
    cloud.routes[SHARED] = [
        _route("customer", SHARED, "172.16.0.0/16", allocation="alloc-peer"),
        _route("route-egress-1", SHARED, "0.0.0.0/0"),
    ]
    if redistributed:
        cloud.routes[SHARED].append(_redistributed("route-bgp", SHARED))
    return cloud


class _Platform:
    """The VPC writes vpngw issues, applied to the shared fake cloud."""

    def __init__(self, cloud: NS) -> None:
        self.cloud = cloud
        self.operations: dict[str, NS] = {}
        self.effects: list[tuple[str, str]] = []
        self.lose: str | None = None  # request type whose accepted reply is lost once
        self.fail: str | None = None  # request type whose transport fails once, unsent
        self.created = 0  # every generated identity is new, across effect resets

    def install(self, setattr_) -> None:
        _install(self.cloud, setattr_)
        tables, routes, subnets = (
            vpc.RouteTableServiceClient,
            vpc.RouteServiceClient,
            vpc.SubnetServiceClient,
        )

        def operations():
            return NS(
                get=lambda request, **_kw: _Waitable(
                    next(op for op in self.operations.values() if op.id == request.id)
                )
            )

        setattr_(
            vpc,
            "RouteTableServiceClient",
            lambda sdk: NS(**vars(tables(sdk)), create=self.mutate, operation_service=operations),
        )
        setattr_(
            vpc,
            "RouteServiceClient",
            lambda sdk: NS(
                **vars(routes(sdk)),
                create=self.mutate,
                delete=self.mutate,
                operation_service=operations,
            ),
        )
        setattr_(
            vpc,
            "SubnetServiceClient",
            lambda sdk: NS(**vars(subnets(sdk)), update=self.mutate, operation_service=operations),
        )

    def mutate(self, request: Any, **kwargs: Any) -> NS:
        key = dict(kwargs["metadata"])["x-idempotency-key"]
        kind = type(request).__name__
        if key not in self.operations:
            if self.fail == kind:
                self.fail = None
                raise ConnectionError("transport failed before the request was sent")
            identifier = self._apply(kind, request)
            self.effects.append((kind, identifier))
            self.operations[key] = NS(
                id="op-" + str(self.created),
                resource_id=identifier,
                done=lambda: True,
                successful=lambda: True,
                sync_wait=lambda **_kw: None,
            )
        operation = self.operations[key]

        def wait() -> NS:
            if self.lose == kind:
                self.lose = None
                raise TimeoutError("accepted reply lost")
            return operation

        return NS(wait=wait)

    def _apply(self, kind: str, request: Any) -> str:
        cloud = self.cloud
        self.created += 1
        number = str(self.created)
        if kind == "CreateRouteTableRequest":
            identifier = "table-copy-" + number
            cloud.tables[identifier] = vpc.RouteTable(
                metadata=ResourceMetadata(
                    id=identifier,
                    parent_id=request.metadata.parent_id,
                    name=request.metadata.name,
                    labels=dict(request.metadata.labels),
                    resource_version=1,
                ),
                spec=clone(request.spec),
                status=vpc.RouteTableStatus(
                    state=READY, default=False, assignment=vpc.RouteTableAssignment(subnets=[])
                ),
            )
            platform = {
                route.spec.destination.cidr: route
                for table_routes in cloud.routes.values()
                for route in table_routes
                if simulated_route_is_redistributed(route)
            }
            cloud.routes[identifier] = []
            for index, (_cidr, route) in enumerate(sorted(platform.items())):
                added = clone(route)
                added.metadata = _metadata(identifier + "-bgp-" + str(index), identifier)
                cloud.routes[identifier].append(added)
            return identifier
        if kind == "CreateRouteRequest":
            parent = request.metadata.parent_id
            assert not any(
                route.spec.destination.cidr == request.spec.destination.cidr
                for route in cloud.routes.get(parent, [])
            )
            identifier = "route-created-" + number
            cloud.routes.setdefault(parent, []).append(
                vpc.Route(
                    metadata=ResourceMetadata(
                        id=identifier,
                        parent_id=parent,
                        name=request.metadata.name,
                        labels=dict(request.metadata.labels),
                        resource_version=1,
                    ),
                    spec=clone(request.spec),
                )
            )
            return identifier
        if kind == "UpdateSubnetRequest":
            identifier = request.metadata.id
            subnet = _subnet_named(cloud, identifier)
            assert request.metadata.resource_version == subnet.metadata.resource_version
            _attach(cloud, identifier, request.spec.route_table_id)
            subnet.spec = clone(request.spec)
            subnet.metadata.resource_version += 1
            return identifier
        if kind == "DeleteRouteRequest":
            for table, table_routes in cloud.routes.items():
                cloud.routes[table] = [r for r in table_routes if r.metadata.id != request.id]
            return request.id
        raise AssertionError(kind)

    def kinds(self) -> list[str]:
        return [kind for kind, _ in self.effects]


def _world(root, setattr_, *, redistributed: bool = True, applied: bool = True) -> NS:
    """The pre-4a deployment; ``applied``: vpngw's static routes are in the shared table."""

    cloud = _upgrade_cloud(redistributed=redistributed)
    platform = _Platform(cloud)
    platform.install(setattr_)
    setattr_(ordinary_route_command, "RouteManager", lambda project, **_kw: RouteManager(project))
    setattr_(Discovery, "routing_admission", lambda self: {"gateway-0": "a" * 64})
    journal = RouteJournal(PROJECT, "gateway", root=root / "routes")
    owned: list[str] = []
    if applied:
        # Before 4a a table only selected subnets share is used in place.
        _reconcile(_discovery(cloud, journal, isolate_tables=False), "1" * 64)
        owned = sorted(journal.inventory())
        assert len(owned) == 2
        assert {journal.inventory()[i]["snapshot"]["parent_id"] for i in owned} == {SHARED}
        platform.effects.clear()
    return NS(cloud=cloud, platform=platform, journal=journal, owned=owned)


@pytest.fixture
def upgrade(tmp_path, monkeypatch):
    return _world(tmp_path, monkeypatch.setattr)


def _discovery(
    cloud: NS,
    journal: Any,
    *,
    isolate_tables: bool,
    prefixes: tuple[str, ...] = PREFIXES,
    enforced: bool = False,
) -> Discovery:
    manager = NS(
        project_id=PROJECT,
        auth_token=None,
        _get_client=cloud_client,
        inspect_ordinary_targets=lambda names: {n: ("compute-1", "transport") for n in names},
        get_ha_instance=lambda _identifier: cloud.compute,
    )
    deployment = NS(
        vm_ha=None,
        gateway_group=NS(name="gateway"),
        iter_instance_configs=lambda: iter([NS(hostname="gateway-0", instance_index=0)]),
    )
    return Discovery(
        manager,
        deployment,
        _local(prefixes, enforced=enforced),
        journal,
        RouteManager(PROJECT),
        isolate_tables=isolate_tables,
    )


def _plan(discovery: Discovery) -> dict:
    plan, unknown = _observe_plan(discovery, discovery.observe(), defer_bgp=False)
    assert not unknown
    return plan


def _reconcile(discovery: Discovery, approval: str) -> dict:
    plan = _plan(discovery)
    execute(cloud_client(), discovery.journal, plan, approval=approval, observe=discovery.observe)
    return plan


def _prepare(discovery: Discovery, *, prefixes: tuple[str, ...] = PREFIXES, enforced=False):
    local = _local(prefixes, enforced=enforced)
    local.update(
        {key: discovery.local[key] for key in ("tenant_id", "region_id") if key in discovery.local}
    )
    if "additional_workload_project_ids" in discovery.local["gateway_group"]:
        local["gateway_group"]["additional_workload_project_ids"] = discovery.local[
            "gateway_group"
        ]["additional_workload_project_ids"]
    return ordinary_route_command.prepare(
        discovery.manager,
        discovery.deployment,
        local,
        ssh_policy=None,
        runtime_changes=False,
        journal=discovery.journal,
    )


def _table(cloud: NS, table: str) -> dict[str, str]:
    """Destination -> route id of every route in ``table``."""
    return {str(r.spec.destination.cidr): str(r.metadata.id) for r in cloud.routes[table]}


def _digests(cloud: NS, table: str) -> dict[str, bytes]:
    return {
        str(r.metadata.id): r.__pb2_message__.SerializeToString(deterministic=True)
        for r in cloud.routes[table]
    }


def _assert_converted_and_retired(scene: NS, before: dict[str, bytes]) -> None:
    cloud, journal = scene.cloud, scene.journal
    copies = {_subnet_named(cloud, name).spec.route_table_id for name in ("wl-1", "wl-3")}
    assert len(copies) == 2 and SHARED not in copies
    # The source table is kept; only vpngw's own routes left it.
    assert SHARED in cloud.tables
    assert list(cloud.tables[SHARED].status.assignment.subnets) == []
    assert _digests(cloud, SHARED) == {
        key: value for key, value in before.items() if key not in scene.owned
    }
    assert set(_table(cloud, SHARED)) == {"172.16.0.0/16", "0.0.0.0/0", "10.200.0.0/16"}
    # The ledger keeps no binding for the retired routes; each copy owns its own.
    ledger = journal.inventory()
    assert not set(scene.owned) & set(ledger)
    assert {record["snapshot"]["parent_id"] for record in ledger.values()} == copies
    for table in copies:
        assert set(_table(cloud, table)) == {
            "172.16.0.0/16",
            "0.0.0.0/0",
            "10.200.0.0/16",
            "192.168.1.0/24",
            "192.168.50.0/24",
        }
    transaction = journal.transaction()
    assert transaction["phase"] == "complete"
    assert transaction["plan"]["released"] == []


# --- planning ------------------------------------------------------------------


def test_an_emptied_source_plans_exact_retirements_instead_of_release(upgrade):
    plan = _plan(_discovery(upgrade.cloud, upgrade.journal, isolate_tables=True))

    assert sorted(plan["conversions"]) == ["wl-1", "wl-3"]
    assert plan["released"] == []
    retirements = {key: record for key, record in plan["requests"].items() if record.get("reason")}
    assert sorted(retirements) == ["emptied-" + identifier for identifier in upgrade.owned]
    for record in retirements.values():
        identifier = record["request"]["id"]
        assert record["type"] == "DeleteRouteRequest"
        assert record["reason"] == SOURCE_EMPTIED
        assert record["before"] == plan["observed"][identifier]
        assert record["before"]["parent_id"] == SHARED
        assert record["instance_index"] == 0 and record["covered_by"] is None
        assert "table_source" not in record
    # Unowned routes, default egress and the redistributed route are never
    # retirement candidates.
    assert {record["request"]["id"] for record in retirements.values()} == set(upgrade.owned)


def test_a_source_that_keeps_a_consumer_is_released_exactly_as_before(upgrade):
    # Only wl-1 is selected: wl-3 still uses the shared table and its routes.
    discovery = _discovery(
        upgrade.cloud, upgrade.journal, isolate_tables=True, prefixes=("10.0.1.0/24",)
    )
    plan = _plan(discovery)

    assert list(plan["conversions"]) == ["wl-1"]
    assert plan["released"] == upgrade.owned
    assert not any(record.get("reason") for record in plan["requests"].values())
    before = _digests(upgrade.cloud, SHARED)

    execute(cloud_client(), upgrade.journal, plan, approval="2" * 64, observe=discovery.observe)

    assert "DeleteRouteRequest" not in upgrade.platform.kinds()
    assert _digests(upgrade.cloud, SHARED) == before
    assert _subnet_named(upgrade.cloud, "wl-3").spec.route_table_id == SHARED
    assert not set(upgrade.owned) & set(upgrade.journal.inventory())


def test_force_copy_keeps_the_source_for_its_rollback_guidance(upgrade):
    discovery = _discovery(upgrade.cloud, upgrade.journal, isolate_tables=True)
    discovery.force_copy = True
    plan = _plan(discovery)

    assert sorted(plan["conversions"]) == ["wl-1", "wl-3"]
    assert plan["released"] == []
    assert not any(record.get("reason") for record in plan["requests"].values())


@pytest.fixture
def swapped(upgrade, monkeypatch):
    cloud, ledger = upgrade.cloud, upgrade.journal
    discovery = _discovery(cloud, ledger, isolate_tables=False)
    original = ledger.inventory()
    allocation = original[upgrade.owned[0]]["snapshot"]["allocation_id"]
    discovery.force_copy = True
    _reconcile(discovery, "2" * 64)
    discovery.force_copy = False
    service = vpc.RouteTableServiceClient

    def list_tables(request, **kwargs):
        return _Waitable(
            NS(
                items=[
                    t for t in cloud.tables.values() if t.metadata.parent_id == request.parent_id
                ],
                next_page_token="",
            )
        )

    monkeypatch.setattr(
        vpc, "RouteTableServiceClient", lambda sdk: NS(**vars(service(sdk)), list=list_tables)
    )
    return discovery, original, allocation


@pytest.mark.parametrize("action", ["reconcile", "replace"])
def test_reused_rollback_table_blocks_changes_for_unselected_subnet(upgrade, swapped, action):
    from nebius_vpngw.deploy.replacement_routes import inventory

    discovery, _, allocation = swapped
    _attach(upgrade.cloud, "wl-2", SHARED)
    with pytest.raises(RuntimeError, match="unselected subnet"):
        if action == "reconcile":
            _plan(discovery)
        else:
            inventory(
                cloud_client(), PROJECT, {allocation}, gateway="gateway", journal=upgrade.journal
            )


def test_swap_and_rollback_keep_exact_route_receipts_for_replacement(upgrade, swapped):
    from nebius_vpngw.deploy.replacement_routes import inventory

    cloud, ledger = upgrade.cloud, upgrade.journal
    discovery, original, allocation = swapped

    def check():
        approved = inventory(
            cloud_client(), PROJECT, {allocation}, gateway="gateway", journal=ledger
        )
        assert {item["id"] for item in approved} == set(ledger.inventory())
        assert len(approved) == 6
        assert all(ledger.inventory()[key] == original[key] for key in original)
        assert not _plan(discovery)["requests"]

    check()
    for subnet in ("wl-1", "wl-3"):
        _attach(cloud, subnet, SHARED)
    check()
    cloud.routes[SHARED].append(_route("foreign", SHARED, "172.18.0.0/16", allocation=allocation))
    with pytest.raises(RuntimeError, match="externally owned"):
        inventory(cloud_client(), PROJECT, {allocation}, gateway="gateway", journal=ledger)


# --- execution ------------------------------------------------------------------


def test_route_refresh_failure_after_first_write_stops_later_writes(tmp_path, monkeypatch):
    scene = _world(tmp_path, monkeypatch.setattr, applied=False)
    discovery = _discovery(scene.cloud, scene.journal, isolate_tables=False)
    plan = _plan(discovery)
    assert [record["type"] for record in plan["requests"].values()] == [
        "CreateRouteRequest",
        "CreateRouteRequest",
    ]
    client = vpc.RouteServiceClient
    refresh_tokens = []

    def interrupted_client(sdk):
        service = client(sdk)
        original_list = service.list

        def list_routes(request, **kwargs):
            if request.parent_id != SHARED or len(scene.platform.effects) != 1:
                return original_list(request, **kwargs)

            refresh_tokens.append(request.page_token)
            if request.page_token == "page-2":
                raise OSError("inventory unavailable")
            page = original_list(request, **kwargs).wait()
            return _Waitable(NS(items=page.items[:1], next_page_token="page-2"))

        service.list = list_routes
        return service

    approval = "2" * 64
    with monkeypatch.context() as patch:
        patch.setattr(vpc, "RouteServiceClient", interrupted_client)
        with pytest.raises(NebiusPaginationError, match="Ordinary route resource inventory"):
            execute(
                cloud_client(), scene.journal, plan, approval=approval, observe=discovery.observe
            )

    assert refresh_tokens == ["", "page-2"]
    assert scene.platform.kinds() == ["CreateRouteRequest"]
    transaction = scene.journal.transaction()
    assert transaction["phase"] == "pending"
    assert transaction["verified"] == []
    (operation,) = transaction["operations"].values()
    assert operation["status"] == "settled"
    assert operation["submission_count"] == 1

    execute(cloud_client(), scene.journal, plan, approval=approval, observe=discovery.observe)

    assert scene.platform.kinds() == ["CreateRouteRequest", "CreateRouteRequest"]
    assert scene.journal.transaction()["phase"] == "complete"


def test_both_subnets_move_then_the_emptied_source_loses_only_vpngw_routes(upgrade):
    discovery = _discovery(upgrade.cloud, upgrade.journal, isolate_tables=True)
    before = _digests(upgrade.cloud, SHARED)

    _reconcile(discovery, "2" * 64)

    kinds = upgrade.platform.kinds()
    assert kinds.count("DeleteRouteRequest") == 2
    # Every retirement runs after both attachments.
    assert kinds[-2:] == ["DeleteRouteRequest", "DeleteRouteRequest"]
    assert kinds.count("UpdateSubnetRequest") == 2
    assert max(i for i, kind in enumerate(kinds) if kind == "UpdateSubnetRequest") < kinds.index(
        "DeleteRouteRequest"
    )
    assert (
        sorted(
            identifier
            for kind, identifier in upgrade.platform.effects
            if kind == "DeleteRouteRequest"
        )
        == upgrade.owned
    )
    _assert_converted_and_retired(upgrade, before)

    # Reapply: every subnet now has its own table; nothing to change.
    effects = list(upgrade.platform.effects)
    state = upgrade.journal.path.read_bytes()
    again = _reconcile(discovery, "3" * 64)
    assert again["conversions"] == {} and again["requests"] == {} and again["absent"] == []
    assert SHARED not in again["infrastructure"]["table_ids"]
    assert upgrade.platform.effects == effects
    assert upgrade.journal.path.read_bytes() == state
    unchanged = _prepare(discovery)
    assert not unchanged.required
    # A lost terminal reply still verifies against the post-retirement source.
    assert unchanged.verifies_completed()
    assert upgrade.platform.effects == effects


@pytest.mark.parametrize("point", ["lost-reply", "unsent", "before-retire"])
def test_an_interrupted_retirement_resumes_and_settles(upgrade, point):
    discovery = _discovery(upgrade.cloud, upgrade.journal, isolate_tables=True)
    before = _digests(upgrade.cloud, SHARED)
    plan = _plan(discovery)
    observe = discovery.observe
    if point == "lost-reply":
        # The first deletion happened; its accepted reply was lost.
        upgrade.platform.lose = "DeleteRouteRequest"
        error: type[Exception] = TimeoutError
    elif point == "unsent":
        # The first deletion's transport failed before it reached the VPC.
        upgrade.platform.fail = "DeleteRouteRequest"
        error = SubmissionUncertain
    else:
        # Interrupted after both attachments, before any retirement.
        error = OSError

        def observe() -> dict:
            if upgrade.platform.kinds().count("UpdateSubnetRequest") == 2 and not hasattr(
                observe, "done"
            ):
                observe.done = True  # type: ignore[attr-defined]
                raise OSError("interrupted between attachment and retirement")
            return discovery.observe()

    with pytest.raises(error):
        execute(cloud_client(), upgrade.journal, plan, approval="2" * 64, observe=observe)
    transaction = upgrade.journal.transaction()
    assert transaction["phase"] == "pending"
    deletes = [
        op
        for op in transaction["operations"].values()
        if op["request_type"] == "DeleteRouteRequest"
    ]
    assert len(deletes) == (0 if point == "before-retire" else 1)
    assert all(op["status"] == "intent" for op in deletes)

    # The next apply resumes the frozen plan through the composed owner.
    prepared = _prepare(discovery)
    assert prepared.pending is not None and prepared.preview == plan
    prepared.finish("2" * 64)

    deleted = [
        identifier for kind, identifier in upgrade.platform.effects if kind == "DeleteRouteRequest"
    ]
    assert sorted(deleted) == upgrade.owned  # Exactly once each, never replayed twice.
    _assert_converted_and_retired(upgrade, before)
    assert all(
        op["status"] == "settled" for op in upgrade.journal.transaction()["operations"].values()
    )


@pytest.mark.parametrize("consumer", ["gateway-project", "other-project"])
def test_a_new_consumer_of_the_source_blocks_every_retirement(upgrade, consumer):
    discovery = _discovery(upgrade.cloud, upgrade.journal, isolate_tables=True)
    plan = _plan(discovery)
    cloud = upgrade.cloud
    if consumer == "other-project":
        cloud.subnets.append(
            _subnet("foreign-1", "10.0.7.0/24", "foreign", table="table-gw", project="project-b")
        )
        cloud.tables["table-gw"].status.assignment.subnets = ["gw-subnet", "foreign-1"]
    joining = "wl-2" if consumer == "gateway-project" else "foreign-1"
    joined = []

    def observe() -> dict:
        # The moment both attachments have settled, another subnet takes the
        # emptied table.
        if upgrade.platform.kinds().count("UpdateSubnetRequest") == 2 and not joined:
            _attach(cloud, joining, SHARED)
            joined.append(joining)
        return discovery.observe()

    # REQ-048: a subnet of another project is a consumer like any other, so
    # either way the source table's observed consumers changed.
    message = "Approved route infrastructure or gateway authority changed"
    with pytest.raises(RuntimeError, match=message):
        execute(cloud_client(), upgrade.journal, plan, approval="2" * 64, observe=observe)

    assert joined == [joining]
    assert "DeleteRouteRequest" not in upgrade.platform.kinds()
    assert set(upgrade.owned) <= set(_table(cloud, SHARED).values())
    assert set(upgrade.owned) <= set(upgrade.journal.inventory())
    transaction = upgrade.journal.transaction()
    assert transaction["phase"] == "pending"
    assert not any(
        op["request_type"] == "DeleteRouteRequest" for op in transaction["operations"].values()
    )
    # Fail closed is not terminal: once the table is empty again, the reviewed
    # plan resumes and retires.
    _attach(cloud, joining, "table-gw" if consumer == "other-project" else "table-default")
    execute(cloud_client(), upgrade.journal, plan, approval="2" * 64, observe=discovery.observe)
    assert (
        sorted(
            identifier
            for kind, identifier in upgrade.platform.effects
            if kind == "DeleteRouteRequest"
        )
        == upgrade.owned
    )


def test_a_consumer_joining_during_the_routing_admission_blocks_the_deletion(upgrade):
    discovery = _discovery(upgrade.cloud, upgrade.journal, isolate_tables=True)
    plan = _plan(discovery)
    joined = []

    def admit_request(request: Any) -> None:
        # The workstation's routing admission (an SSH probe) runs between the
        # last loop admission and the request itself.
        if request.request_type == "DeleteRouteRequest" and not joined:
            _attach(upgrade.cloud, "wl-2", SHARED)
            joined.append(request.resource_id)

    with pytest.raises(RuntimeError, match="infrastructure or gateway authority changed"):
        execute(
            cloud_client(),
            upgrade.journal,
            plan,
            approval="2" * 64,
            observe=discovery.observe,
            admit_request=admit_request,
        )

    assert len(joined) == 1
    assert "DeleteRouteRequest" not in upgrade.platform.kinds()
    assert set(upgrade.owned) <= set(_table(upgrade.cloud, SHARED).values())
    assert set(upgrade.owned) <= set(upgrade.journal.inventory())
    # The unsent deletion stays an exact intent; while the consumer remains,
    # resuming fails closed before replaying it.
    (pending,) = [
        op
        for op in upgrade.journal.transaction()["operations"].values()
        if op["request_type"] == "DeleteRouteRequest"
    ]
    assert pending["status"] == "intent"
    with pytest.raises(RuntimeError, match="infrastructure or gateway authority changed"):
        execute(cloud_client(), upgrade.journal, plan, approval="2" * 64, observe=discovery.observe)
    assert "DeleteRouteRequest" not in upgrade.platform.kinds()
    _attach(upgrade.cloud, "wl-2", "table-default")
    execute(cloud_client(), upgrade.journal, plan, approval="2" * 64, observe=discovery.observe)
    deleted = [i for kind, i in upgrade.platform.effects if kind == "DeleteRouteRequest"]
    assert sorted(deleted) == upgrade.owned


def test_retirement_admission_requires_every_attachment_and_exact_ownership(upgrade):
    from nebius_vpngw.deploy.ordinary_route_execute import _admit_emptied_retirement

    discovery = _discovery(upgrade.cloud, upgrade.journal, isolate_tables=True)
    plan = _plan(discovery)
    label = "emptied-" + upgrade.owned[0]
    wanted = plan["requests"][label]
    route = next(r for r in upgrade.cloud.routes[SHARED] if r.metadata.id == upgrade.owned[0])
    journal = upgrade.journal
    journal.state = journal.snapshot()
    # No attachment has settled: the source still has both consumers.
    with pytest.raises(RuntimeError, match="source with no consumer"):
        _admit_emptied_retirement(journal, plan, {}, wanted, observations.route(route))
    # Once both attachments settled, the exact owned route is admitted ...
    operations = {
        key: {
            "label": key,
            "status": "settled",
            "request_type": record["type"],
            "resource_id": "table-copy-" + key
            if record["type"] == "CreateRouteTableRequest"
            else record["request"]["metadata"]["id"],
        }
        for key, record in plan["requests"].items()
        if record["type"] in {"CreateRouteTableRequest", "UpdateSubnetRequest"}
    }
    seen = observations.route(route, retain_source=True)
    _admit_emptied_retirement(journal, plan, operations, wanted, seen)
    # ... only while the plan lists its source as emptied (stage 4a's marker) ...
    unlisted = deepcopy(plan)
    del unlisted["options"][EMPTIED_SOURCES]
    with pytest.raises(RuntimeError, match="source with no consumer"):
        _admit_emptied_retirement(journal, unlisted, operations, wanted, seen)
    # ... but a route vpngw no longer owns, or one the platform added, never is.
    for change in ("unbound", "redistributed"):
        changed = clone(route)
        if change == "unbound":
            journal.state["bindings"].pop(upgrade.owned[0])
        else:
            changed.status = simulated_route_status("redistributed")
            journal.state = journal.snapshot()
        with pytest.raises(RuntimeError, match="exact ledger ownership"):
            _admit_emptied_retirement(
                journal, plan, operations, wanted, observations.route(changed, retain_source=True)
            )


def test_an_attach_waits_until_the_copy_holds_the_sources_redistributed_routes(upgrade):
    """The platform may populate a new copy's redistributed routes after creating it.

    Each attachment is held back until the copy holds every redistributed
    route of its source (destination and next hop): a typed refusal before
    the submission, nothing moved and nothing terminal. The next apply resumes
    once the platform has caught up.
    """
    from nebius_vpngw.deploy.apply_diagnostics import first_failure
    from nebius_vpngw.deploy.recovery import RouteConversionBlocked

    original = upgrade.platform._apply

    def lagging(kind: str, request: Any) -> str:
        identifier = original(kind, request)
        if kind == "CreateRouteTableRequest":
            upgrade.cloud.routes[identifier] = []  # Not populated yet.
        return identifier

    upgrade.platform._apply = lagging
    discovery = _discovery(upgrade.cloud, upgrade.journal, isolate_tables=True)
    plan = _plan(discovery)
    before = _digests(upgrade.cloud, SHARED)

    def first() -> None:
        execute(cloud_client(), upgrade.journal, plan, approval="2" * 64, observe=discovery.observe)

    # The apply that creates the copies, then a rerun while the copies still lag.
    for attempt in (first, lambda: _prepare(discovery).finish("2" * 64)):
        with pytest.raises(RouteConversionBlocked) as held:
            attempt()
        failure = first_failure(held.value)
        assert (failure.phase, failure.predicate) == (
            "ordinary-route-execute",
            "private-copy-incomplete",
        )
        kinds = upgrade.platform.kinds()
        assert "UpdateSubnetRequest" not in kinds and "DeleteRouteRequest" not in kinds
        assert kinds.count("CreateRouteTableRequest") == 2
        for name in ("wl-1", "wl-3"):
            assert _subnet_named(upgrade.cloud, name).spec.route_table_id == SHARED
        assert _digests(upgrade.cloud, SHARED) == before
        transaction = upgrade.journal.transaction()
        assert transaction["phase"] == "pending" and transaction["plan"] == plan
        assert {op["status"] for op in transaction["operations"].values()} <= {
            "settled",
            "intent",
        }

    # The platform catches up; the next apply attaches and completes.
    for table in (t for t in upgrade.cloud.tables if t.startswith("table-copy-")):
        upgrade.cloud.routes[table].append(_redistributed(table + "-bgp-0", table))
    _prepare(discovery).finish("2" * 64)

    _assert_converted_and_retired(upgrade, before)


def test_a_redistributed_route_with_another_next_hop_does_not_satisfy_the_attach(upgrade):
    from nebius_vpngw.deploy.ordinary_route_execute import _require_copy_populated
    from nebius_vpngw.deploy.recovery import RouteConversionBlocked

    discovery = _discovery(upgrade.cloud, upgrade.journal, isolate_tables=True)
    plan = _plan(discovery)
    record = plan["requests"]["attach-wl-1"]
    request = PreparedRequest(
        vpc.UpdateSubnetRequest(
            metadata=ResourceMetadata(id="wl-1"), spec=vpc.SubnetSpec(route_table_id="copy")
        )
    )
    observation = discovery.observe()
    source = plan["requests"][
        next(k for k, r in plan["requests"].items() if r.get("copy_id") == record["table_source"])
    ]["source"]
    assert source == SHARED
    other = _redistributed("copy-bgp", "copy")
    other.spec.next_hop = vpc.NextHop(allocation=vpc.AllocationNextHop(id="alloc-x"))
    for routes, held in (([], True), ([other], True), ([_redistributed("c", "copy")], False)):
        seen = tuple(observations.route(route, retain_source=True) for route in routes)
        current = {**observation, "routes": {**observation["routes"], "copy": seen}}
        if held:
            with pytest.raises(RouteConversionBlocked):
                _require_copy_populated(plan, request, lambda current=current: current)
        else:
            _require_copy_populated(plan, request, lambda current=current: current)
    # A subnet update that no conversion planned (and its observation) is never gated.
    unrelated = PreparedRequest(vpc.UpdateSubnetRequest(metadata=ResourceMetadata(id="gw-subnet")))
    _require_copy_populated(plan, unrelated, lambda: pytest.fail("no observation"))


# --- plans and intents frozen before 4a ----------------------------------------


def test_a_frozen_pre_4a_plan_releases_and_resumes_exactly_as_frozen(tmp_path, monkeypatch):
    scene = _world(tmp_path, monkeypatch.setattr, redistributed=False)
    # Enforced routing with both subnets on one table converted them before 4a
    # too; pre-4a released vpngw's routes in the emptied source.
    discovery = _discovery(scene.cloud, scene.journal, isolate_tables=True, enforced=True)
    current = _plan(discovery)
    assert sorted(current["conversions"]) == ["wl-1", "wl-3"]
    assert current["released"] == []
    assert current["options"] == {"force_copy": False, EMPTIED_SOURCES: [SHARED]}
    # The earlier rule selects exactly as e0ddd8ba did: release, no marker.
    frozen = as_selected_by_e0ddd8ba(
        _plan(_discovery(scene.cloud, scene.journal, isolate_tables=False, enforced=True))
    )
    assert digest(frozen) == PRE_4A_ENFORCED_PLAN  # Exactly the plan e0ddd8ba selected.
    assert frozen["released"] == scene.owned
    assert not any(retires_emptied_source(record) for record in frozen["requests"].values())
    before = _digests(scene.cloud, SHARED)

    # Selected and started before the upgrade; the first attachment's reply
    # was lost.
    scene.platform.lose = "UpdateSubnetRequest"
    with pytest.raises(TimeoutError):
        execute(cloud_client(), scene.journal, frozen, approval="2" * 64, observe=discovery.observe)
    # The upgraded apply resumes the frozen plan through the composed owner.
    prepared = _prepare(discovery, enforced=True)
    assert prepared.pending["plan"] == frozen and prepared.preview == frozen
    prepared.finish("2" * 64)

    transaction = scene.journal.transaction()
    assert transaction["phase"] == "complete" and transaction["plan"] == frozen
    assert set(transaction["verified"]) == set(frozen["requests"])
    assert "DeleteRouteRequest" not in scene.platform.kinds()
    # Released exactly as frozen: the routes stay, without ledger authority.
    assert _digests(scene.cloud, SHARED) == before
    assert not set(scene.owned) & set(scene.journal.inventory())


def _freeze_unstarted(scene: NS, approval: str) -> dict:
    """A pre-4a route intent, frozen by an interrupted command before selection."""

    legacy = _discovery(scene.cloud, scene.journal, isolate_tables=False)
    frozen = intent(_plan(legacy))
    with scene.journal:
        scene.journal.begin_intent(frozen, approval=approval)
    return frozen


def test_an_unstarted_pre_4a_intent_resumes_under_its_rule_then_opt_in_converts(
    tmp_path, monkeypatch, workload_iam
):
    scene = _world(tmp_path, monkeypatch.setattr, applied=False)
    frozen = _freeze_unstarted(scene, "1" * 64)
    assert digest(frozen) == PRE_4A_UNSTARTED_INTENT  # Exactly what e0ddd8ba froze.
    assert frozen["conversions"] == {}
    workstation = _discovery(scene.cloud, scene.journal, isolate_tables=True)
    # Today's rule alone copies the shared table: not the frozen intent.
    assert sorted(intent(_plan(workstation))["conversions"]) == ["wl-1", "wl-3"]

    prepared = _prepare(workstation)
    assert prepared.intent == frozen and prepared.pending is not None and prepared.required
    assert prepared.discovery.isolate_tables is False
    assert prepared.preview["conversions"] == {}
    prepared.finish("1" * 64)

    assert scene.platform.kinds() == ["CreateRouteRequest", "CreateRouteRequest"]
    assert scene.journal.transaction()["phase"] == "complete"
    owned = sorted(scene.journal.inventory())
    assert {scene.journal.inventory()[i]["snapshot"]["parent_id"] for i in owned} == {SHARED}

    # Only explicit opt-in makes the next apply require private copies.
    unchanged = _prepare(workstation)
    assert not unchanged.required and unchanged.intent["conversions"] == {}
    workstation.local.update(tenant_id="tenant-a", region_id="eu-north1")
    workstation.local["gateway_group"]["additional_workload_project_ids"] = ["project-b"]
    following = _prepare(workstation)
    assert following.pending is None and following.required
    assert following.discovery.isolate_tables is True
    assert sorted(following.intent["conversions"]) == ["wl-1", "wl-3"]
    following.begin("2" * 64)
    following.finish("2" * 64)
    scene.owned = owned
    deleted = [i for kind, i in scene.platform.effects if kind == "DeleteRouteRequest"]
    assert sorted(deleted) == owned
    assert not set(owned) & set(scene.journal.inventory())
    assert scene.journal.transaction()["phase"] == "complete"


def test_post_activation_selection_of_a_pre_4a_intent_keeps_its_rule(tmp_path, monkeypatch):
    scene = _world(tmp_path, monkeypatch.setattr, applied=False)
    frozen = _freeze_unstarted(scene, "1" * 64)
    workstation = _discovery(scene.cloud, scene.journal, isolate_tables=True)
    prepared = ordinary_route_command.PreparedRoutes(
        workstation, frozen, _plan(workstation), True, scene.journal.transaction(), None, False
    )

    prepared.finish("1" * 64)

    assert prepared.discovery.isolate_tables is False
    transaction = scene.journal.transaction()
    assert transaction["phase"] == "complete" and transaction["plan"]["conversions"] == {}
    assert scene.platform.kinds() == ["CreateRouteRequest", "CreateRouteRequest"]


@pytest.mark.parametrize("stage", ["prepare", "finish"])
def test_an_unstarted_intent_neither_rule_reproduces_still_fails_closed(
    tmp_path, monkeypatch, stage
):
    scene = _world(tmp_path, monkeypatch.setattr, applied=False)
    frozen = _freeze_unstarted(scene, "1" * 64)
    workstation = _discovery(scene.cloud, scene.journal, isolate_tables=True)

    def drift() -> None:
        scene.cloud.routes[SHARED].append(
            _route("customer-2", SHARED, "172.17.0.0/16", allocation="alloc-peer")
        )

    if stage == "prepare":
        drift()
        with pytest.raises(RuntimeError, match="^Unstarted ordinary route predecessor changed$"):
            _prepare(workstation)
    else:
        prepared = _prepare(workstation)
        drift()
        with pytest.raises(
            RuntimeError, match="^Route scope changed before post-activation selection$"
        ):
            prepared.finish("1" * 64)
        # A post-4a intent selected with today's rule has no earlier rule to try.
        newer = ordinary_route_command.PreparedRoutes(
            workstation, frozen, {}, True, scene.journal.transaction(), None, False
        )
        with pytest.raises(
            RuntimeError, match="^Route scope changed before post-activation selection$"
        ):
            newer.finish("1" * 64)
    assert scene.platform.effects == []
    transaction = scene.journal.transaction()
    assert transaction["intent"] == frozen and transaction["plan"] is None


def test_an_unstarted_pre_4a_enforced_intent_releases_as_it_was_reviewed(tmp_path, monkeypatch):
    """Both rules copy the shared table here; only the current one retires.

    The pre-4a intent was reviewed with a release of vpngw's routes in the
    emptied source. It resumes under its own rule and selects that release,
    never retirements it was not reviewed with.
    """
    scene = _world(tmp_path, monkeypatch.setattr, redistributed=False)
    legacy = _discovery(scene.cloud, scene.journal, isolate_tables=False, enforced=True)
    frozen = intent(_plan(legacy))
    assert sorted(frozen["conversions"]) == ["wl-1", "wl-3"]
    assert frozen["options"] == {"force_copy": False}
    with scene.journal:
        scene.journal.begin_intent(frozen, approval="1" * 64)
    workstation = _discovery(scene.cloud, scene.journal, isolate_tables=True, enforced=True)
    # The current rule plans the same copies, but with retirements it marks.
    assert intent(_plan(workstation))["options"] == {
        "force_copy": False,
        EMPTIED_SOURCES: [SHARED],
    }

    prepared = _prepare(workstation, enforced=True)
    assert prepared.intent == frozen and prepared.pending is not None
    assert prepared.discovery.isolate_tables is False
    prepared.finish("1" * 64)

    transaction = scene.journal.transaction()
    assert transaction["phase"] == "complete"
    plan = transaction["plan"]
    assert not any(retires_emptied_source(r) for r in plan["requests"].values())
    assert plan["released"] == scene.owned
    assert "DeleteRouteRequest" not in scene.platform.kinds()
    assert not set(scene.owned) & set(scene.journal.inventory())


def test_the_earlier_rule_does_not_require_a_conversion_for_its_copy_alone(upgrade):
    """HEAD's required gate: route deltas, dynamic, enforced or forced copies only."""
    # Applied: vpngw's static routes exist, so neither rule has a route delta.
    current = _discovery(upgrade.cloud, upgrade.journal, isolate_tables=True)
    earlier = _discovery(upgrade.cloud, upgrade.journal, isolate_tables=False)
    observation = current.observe()
    assert sorted(observation["conversion_requests"]) == ["wl-1", "wl-3"]

    selected, _ = _observe_plan(current, deepcopy(observation), defer_bgp=False)
    assert any(r["type"] == "CreateRouteTableRequest" for r in selected["requests"].values())
    # The same pending copy under the earlier rule is recorded, never executed.
    legacy, _ = _observe_plan(earlier, deepcopy(observation), defer_bgp=False)
    assert sorted(legacy["conversions"]) == ["wl-1", "wl-3"]
    assert legacy["requests"] == {} and legacy["released"] == []
    assert legacy["options"] == {"force_copy": False}


def _provisioning_routes(scene: NS, monkeypatch, frozen: dict) -> Any:
    """``ProvisioningCommand.bind_routes`` over the scene, its route intent ``frozen``."""
    from nebius_vpngw.deploy import provisioning_command
    from nebius_vpngw.deploy.apply_plan import Progress

    monkeypatch.setattr(
        provisioning_command.provisioning_routes, "bind", lambda *_args: deepcopy(frozen)
    )
    monkeypatch.setattr(
        provisioning_command,
        "prepare_routes",
        lambda manager, deployment, local, **kwargs: ordinary_route_command.prepare(
            manager, deployment, local, journal=scene.journal, **kwargs
        ),
    )
    discovery = _discovery(scene.cloud, scene.journal, isolate_tables=True)
    command = provisioning_command.ProvisioningCommand(
        NS(state={"transaction": {"progress": {"routes": Progress.PLANNED.value}}}),
        NS(approval="1" * 64),
        False,
        {"routes": "frozen-by-provisioning"},
        discovery.manager,
        discovery.deployment,
        _local(PREFIXES),
        None,
    )
    command.resources = lambda: None  # type: ignore[method-assign]
    return command


def test_provisioned_routes_frozen_before_4a_bind_under_their_rule(tmp_path, monkeypatch):
    """Provisioning freezes its route intent before any route transaction exists.

    ``bind_routes`` compares it with a fresh preparation under the current
    rule; an intent frozen before 4a binds under the earlier rule, and only
    when that reproduces it exactly.
    """
    scene = _world(tmp_path, monkeypatch.setattr, applied=False)
    frozen = intent(_plan(_discovery(scene.cloud, scene.journal, isolate_tables=False)))
    assert digest(frozen) == PRE_4A_UNSTARTED_INTENT
    assert frozen["conversions"] == {}
    command = _provisioning_routes(scene, monkeypatch, frozen)

    command.bind_routes(None)

    assert command.routes.intent == frozen
    assert command.routes.discovery.isolate_tables is False
    assert scene.journal.transaction()["intent"] == frozen
    command.routes.finish("1" * 64)
    assert scene.platform.kinds() == ["CreateRouteRequest", "CreateRouteRequest"]
    assert scene.journal.transaction()["phase"] == "complete"


def test_provisioned_routes_neither_rule_reproduces_still_fail_closed(tmp_path, monkeypatch):
    scene = _world(tmp_path, monkeypatch.setattr, applied=False)
    frozen = intent(_plan(_discovery(scene.cloud, scene.journal, isolate_tables=False)))
    command = _provisioning_routes(scene, monkeypatch, frozen)
    scene.cloud.routes[SHARED].append(
        _route("customer-2", SHARED, "172.17.0.0/16", allocation="alloc-peer")
    )

    with pytest.raises(
        RuntimeError, match="^Provisioned route scope changed from the original approved intent$"
    ):
        command.bind_routes(None)
    assert scene.platform.effects == [] and scene.journal.transaction() is None


def test_an_older_release_refuses_a_plan_with_retirements_before_any_effect(upgrade):
    """e0ddd8ba compares a pending plan's frozen options with exactly its own.

    It never knew emptied-source retirements and would submit them before the
    attachments (as ordinary deletes, priority 3), so every plan carrying one
    also carries the ``EMPTIED_SOURCES`` option, which that comparison refuses
    before any effect (``Pending ordinary routes have changed desired policy``,
    or, still unselected, ``... desired or infrastructure scope``).
    """
    plan = _plan(_discovery(upgrade.cloud, upgrade.journal, isolate_tables=True))
    assert any(retires_emptied_source(r) for r in plan["requests"].values())
    assert intent(plan)["options"] != {"force_copy": False}  # What e0ddd8ba requires.
    # Every other plan keeps exactly the options e0ddd8ba froze.
    for discovery in (
        _discovery(upgrade.cloud, upgrade.journal, isolate_tables=True, prefixes=("10.0.1.0/24",)),
        _discovery(upgrade.cloud, upgrade.journal, isolate_tables=False),
    ):
        assert intent(_plan(discovery))["options"] == {"force_copy": False}


# --- other owners never complete or execute a retirement ------------------------


def _parent_and_child(reason: str) -> tuple[dict, dict]:
    from nebius_vpngw.deploy.apply_plan import CommandPlan, Effect

    frozen = {"routes": "frozen"}
    effect = Effect("routes", "ordinary-routes", "apply", ("node",), digest(frozen), "a" * 64, True)
    plan = CommandPlan("project", "gateway", "b" * 64, "c" * 64, (effect,))
    label = "emptied-route"
    child = {
        "phase": "pending",
        "approval": plan.approval,
        "intent": frozen,
        "plan": {
            "requests": {
                label: {"type": "DeleteRouteRequest", "reason": reason, "request": {"id": "x"}}
            }
        },
        "operations": {
            "key": {
                "label": label,
                "status": "settled",
                "request_type": "DeleteRouteRequest",
                "cloud_operation_id": "op",
                "resource_id": "x",
            }
        },
        "verified": [label],
    }
    return {"approval": plan.approval, "plan": plan.mapping()}, child


@pytest.mark.parametrize("reason", ["configuration-retired", SOURCE_EMPTIED])
def test_settlement_and_replan_leave_a_retirement_to_its_conversion_owner(reason):
    from nebius_vpngw.deploy import ordinary_replan, ordinary_route_settlement

    parent, child = _parent_and_child(reason)
    snapshot = {"transaction": child, "bindings": {}}
    if reason == SOURCE_EMPTIED:
        with pytest.raises(RuntimeError, match="durable-intent-changed"):
            ordinary_replan.require_child_settled("routes", snapshot, parent)
        with pytest.raises(RuntimeError, match="needs its infrastructure owner"):
            ordinary_route_settlement.require_original(parent, snapshot, deepcopy(snapshot))
    else:
        # An ordinary settled retirement is a settled prefix, as before.
        ordinary_replan.require_child_settled("routes", snapshot, parent)
        ordinary_route_settlement.require_original(parent, snapshot, deepcopy(snapshot))


def test_the_runtime_owner_never_executes_an_emptied_source_retirement(
    request, tmp_path, monkeypatch
):
    from nebius.api.nebius.vpc.v1 import DeleteRouteRequest
    from tests.unit.test_ordinary_route_runtime import bound

    from nebius_vpngw import ordinary_operations as operations
    from nebius_vpngw import ordinary_route_binding as binding
    from nebius_vpngw.agent import ordinary_cloud_routes as module
    from nebius_vpngw.agent.ordinary_route_authority import RouteAuthority

    monkeypatch.setattr("nebius_vpngw.routing_semantics.require", lambda **kwargs: "a" * 64)
    cloud, _, policy, _, observe = request.getfixturevalue("world")
    config = tmp_path / "config.yaml"
    config.write_text("gateway_group: {name: gateway, instance_index: 0}\nconnections: []\n")
    value = bound()
    value["generation"] = hashlib.sha256(config.read_bytes()).hexdigest()
    value["credentials"]["path"] = binding.credential_path(
        generation=value["generation"], node=value["node"], sha256=value["credentials"]["sha256"]
    )
    path = tmp_path / "binding.json"
    path.write_text(json.dumps(value))
    path.chmod(0o600)
    boot = tmp_path / "boot"
    boot.write_text("boot")
    monkeypatch.setattr(operations, "BOOT", boot)
    monkeypatch.setattr(operations, "mutation_lock", contextlib.nullcontext)
    monkeypatch.setattr(operations, "require_idle", lambda: None)
    monkeypatch.setattr(module, "require_quiescent", lambda cfg: None)
    monkeypatch.setattr(module.OrdinaryCloudRoutes, "_credentials", lambda *args: None)
    monkeypatch.setattr(
        module.ordinary,
        "destination_protection",
        lambda cfg: NS(verify=lambda: None, admit=lambda prefixes: None),
    )
    learned = {"peer": ("192.168.1.0/24",)}

    class RuntimeDiscovery:
        def __init__(self, *_args):
            pass

        def observe(self):
            return {**observe(), "policy": policy, "active_tables": ("table",)}

        def learned(self, _policy):
            return learned

        def encrypted(self, selected):
            pass

    root = tmp_path / "runtime"
    owner = RouteAuthority(root)
    owner.reserve("1" * 64, digest(owner.snapshot()))
    owner.release("1" * 64, value, None)
    runtime = module.OrdinaryCloudRoutes(
        config_path=config,
        binding_path=path,
        root=root,
        client_factory=lambda credentials: cloud_client(),
        discovery_factory=RuntimeDiscovery,
    )
    assert runtime.step()["cloud_routes"] == "verified"
    journal = owner.journal(value)
    (identifier,) = journal.inventory()
    # Even a selection carrying an emptied-source retirement of its own route,
    # under its exact binding, is refused before any cloud request.
    observed = observe()
    plan = inspect(
        project="project",
        gateway="gateway",
        policy=policy,
        learned=learned,
        allocations=observed["allocations"],
        active_tables=("table",),
        routes=observed["routes"],
        ownership=journal.inventory(),
        infrastructure=observed["infrastructure"],
    )
    plan["requests"]["emptied-" + identifier] = request_record(
        PreparedRequest(DeleteRouteRequest(id=identifier)),
        before=plan["observed"][identifier],
        reason=SOURCE_EMPTIED,
        instance_index=0,
        covered_by=None,
    )
    plan["options"].update(runtime_binding=digest(value), routing_admission="a" * 64)
    with journal:
        journal.begin(plan, approval="f" * 64)
    effects = list(cloud.effects)

    with pytest.raises(RuntimeError, match="exceed generated destination authority"):
        runtime.step()

    assert cloud.effects == effects
    assert identifier in cloud.routes and identifier in journal.inventory()
    assert journal.transaction()["operations"] == {}
    runtime.close()


def test_installation_gate_tracks_actual_retained_receipts(upgrade):
    from nebius_vpngw.deploy.ordinary_route_plan import retains_detached

    discovery = _discovery(upgrade.cloud, upgrade.journal, isolate_tables=True)
    assert not retains_detached(_plan(discovery))
    discovery.force_copy = True
    plan = _plan(discovery)
    assert retains_detached(plan)
    plan["released"] = list(plan["ownership"])
    assert not retains_detached(plan)


def test_installed_writer_must_handle_detached_receipts_on_resume(upgrade, swapped, monkeypatch):
    discovery, _, _ = swapped
    prepared = _prepare(discovery)
    seen = []
    monkeypatch.setattr(
        type(discovery), "require_detached_agent", lambda self: seen.append("probe")
    )
    prepared.publication = NS(runtime_enabled=True, released=lambda: False)
    prepared.require_detached_support()
    assert seen == ["probe"]
    prepared.publication.runtime_enabled = False
    prepared.require_detached_support()
    prepared.publication = NS(runtime_enabled=True, released=lambda: True)
    prepared.require_detached_support()
    assert seen == ["probe"]


@pytest.mark.parametrize("fault", ["join", "move", "missing-scope"])
def test_replacement_rechecks_consumers_even_after_approval(upgrade, swapped, fault):
    from nebius_vpngw.deploy import replacement_routes as routes

    _, _, allocation = swapped
    approved = routes.inventory(
        cloud_client(), PROJECT, {allocation}, gateway="gateway", journal=upgrade.journal
    )
    routes.verify_consumers(cloud_client(), PROJECT, approved)
    if fault == "missing-scope":
        approved[0]["create"].pop("table_scope")
    elif fault == "join":
        _attach(upgrade.cloud, "wl-2", SHARED)
    else:
        _attach(upgrade.cloud, "wl-1", SHARED)
    with pytest.raises(RuntimeError, match="consumer"):
        routes.verify_consumers(cloud_client(), PROJECT, approved)
