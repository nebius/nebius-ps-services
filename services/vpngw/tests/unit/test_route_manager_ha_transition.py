from __future__ import annotations

import hashlib
import json
from collections import deque
from dataclasses import replace
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
from grpc import StatusCode
from nebius.aio.service_error import RequestError
from tests import observed
from tests.sdk_boundary import cloud_client

from nebius_vpngw.agent.vm_ha.models import StateValidationError
from nebius_vpngw.agent.vm_ha.runtime import RuntimeStateStore
from nebius_vpngw.agent.vm_ha.store import AtomicGenerationStore, CorruptStateError
from nebius_vpngw.deploy.route_manager import (
    NebiusSDKRouteBackend,
    RouteManagementError,
    RouteManager,
    VMHAStaticRouteAuthority,
)
from nebius_vpngw.deploy.vm_ha_cloud import AmbiguousHACloudError, vm_ha_request_kwargs
from nebius_vpngw.deploy.vm_ha_routes import (
    AcceptedRouteOperation,
    BGPRouteReadiness,
    LogicalStaticRouteManifest,
    ManagedRouteKind,
    ManagedRouteOwnership,
    ManagedRouteSnapshot,
    RouteMutation,
    RouteMutationKind,
    RouteMutationPhase,
    RouteOccupancySnapshot,
    RoutePlanningProgress,
    RouteReconciliationContext,
    RouteReplacementCompensated,
    RouteRollbackSnapshot,
    RouteTransitionState,
    VerifiedAllocationOwnership,
    VMHARouteReconciler,
    execute_route_plan,
)
from nebius_vpngw.nebius import observations
from nebius_vpngw.nebius.errors import NebiusOperationTimeout
from nebius_vpngw.nebius.observations import ObservedRoute, RouteNextHop
from nebius_vpngw.nebius.prepared import message
from nebius_vpngw.schema import VMHAMigrationRouteBinding, VMHARouteTarget


def _target(suffix: str = "a") -> VMHARouteTarget:
    return VMHARouteTarget(
        project_id="project-a",
        network_id="network-a",
        workload_subnet_id=f"subnet-{suffix}",
        route_table_id=f"route-table-{suffix}",
    )


@pytest.mark.parametrize(
    "learned,usable", [(False, False), (True, False), (False, True), (True, True)]
)
def test_enforced_only_bgp_destination_requires_learned_native_route(learned, usable):
    from nebius_vpngw.agent.vm_ha.runtime import BoundRouteRuntime, LocalDataPlaneObservation

    runtime = object.__new__(BoundRouteRuntime)
    runtime.bgp_policies = [
        {
            "connection": "peer",
            "remote_prefixes": [],
            "enforced_routing": {
                "source_subnets": ["10.0.1.0/24"],
                "destinations": ["0.0.0.0/0"],
            },
        }
    ]
    runtime.expected_import_policy_digest = "exact"
    prefixes = frozenset({"0.0.0.0/0"})
    observed = LocalDataPlaneObservation(
        True,
        True,
        frozenset(),
        frozenset({"169.254.1.2"}),
        frozenset({"169.254.1.2"}),
        prefixes if learned else frozenset(),
        prefixes if usable else frozenset(),
        "exact",
    )
    assert runtime._bgp(observed).promotion_ready is (learned and usable)


@pytest.mark.parametrize("available", [False, True])
def test_enforced_intent_is_per_subnet_and_survives_bgp_loss(available):
    destinations = frozenset({"0.0.0.0/0", "172.20.0.0/16"})
    reconciler = VMHARouteReconciler(
        cluster_id="cluster-a",
        node_id="node-b",
        takeover_hold_down_seconds=0,
        withdrawal_stability_observations=2,
        route_targets=(_target("a"), _target("b"), _target("c")),
        enforced_by_subnet={"subnet-a": destinations, "subnet-b": destinations},
    )
    bgp = _bgp(
        learned=tuple(destinations) if available else (),
        usable=tuple(destinations) if available else (),
        required=(),
    )
    plan = reconciler.plan(
        ownership=_owner(),
        static_manifest=_static_manifest(),
        bgp=bgp,
        existing_routes=(),
        state=RouteTransitionState(0),
        now=100,
    )
    assert {
        (m.route_target.workload_subnet_id, m.prefix, m.route_kind) for m in plan.mutations
    } == {
        (subnet, prefix, ManagedRouteKind.ENFORCED)
        for subnet in ("subnet-a", "subnet-b")
        for prefix in destinations
    }
    existing = tuple(
        ManagedRouteSnapshot(
            route_id=f"route-{i}",
            prefix=m.prefix,
            allocation_id=m.allocation_id,
            ownership=ManagedRouteOwnership(
                cluster_id=m.cluster_id, kind=m.route_kind, route_target=m.route_target
            ),
        )
        for i, m in enumerate(plan.mutations)
    )
    again = reconciler.plan(
        ownership=_owner(),
        static_manifest=_static_manifest(),
        bgp=_bgp(learned=(), usable=(), required=()),
        existing_routes=existing,
        state=RouteTransitionState(0),
        now=100,
    )
    assert not again.mutations


def test_vm_ha_route_backend_reads_every_page_with_bounded_policy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Request:
        def __init__(self, *, parent_id: str, page_size: int, page_token: str) -> None:
            self.parent_id = parent_id
            self.page_size = page_size
            self.page_token = page_token

    requests: list[tuple[Request, dict[str, object]]] = []

    class Client:
        def __init__(self, _sdk: object) -> None:
            pass

        def list(self, request: Request, **kwargs: object) -> SimpleNamespace:
            requests.append((request, kwargs))
            suffix = "one" if not request.page_token else "two"
            response = SimpleNamespace(
                items=[
                    # A listed route carries its table as parent, as the
                    # API returns it; nebius.vpc.list_routes_in checks it.
                    observed.route_message(id=f"route-{suffix}", parent_id=request.parent_id)
                ],
                next_page_token="next" if not request.page_token else "",
            )
            return SimpleNamespace(wait=lambda: response)

    from nebius.api.nebius.vpc import v1

    backend = NebiusSDKRouteBackend(cloud_client())
    # _raw_routes lists through nebius.vpc.list_routes_in, which builds the
    # SDK client and request itself.
    monkeypatch.setattr(v1, "RouteServiceClient", Client)
    monkeypatch.setattr(v1, "ListRoutesRequest", Request)

    routes = backend._raw_routes("route-table-a")

    assert [route.id for route in routes] == ["route-one", "route-two"]
    assert [request.page_token for request, _kwargs in requests] == ["", "next"]
    assert all(request.parent_id == "route-table-a" for request, _kwargs in requests)
    assert all(request.page_size == 1000 for request, _kwargs in requests)
    assert all(kwargs["retries"] == 1 for _request, kwargs in requests)
    assert all(0 < kwargs["timeout"] <= 10 for _request, kwargs in requests)


def _static_manifest(*prefixes: str) -> LogicalStaticRouteManifest:
    payload = json.dumps(
        [{"connection": "site-a", "remote_prefixes": list(prefixes)}],
        sort_keys=True,
        separators=(",", ":"),
    )
    return LogicalStaticRouteManifest.from_committed_json(
        payload,
        expected_digest=hashlib.sha256(payload.encode()).hexdigest(),
    )


def _bgp(
    *,
    learned: tuple[str, ...] = ("10.20.0.0/16",),
    usable: tuple[str, ...] = ("10.20.0.0/16",),
    required: tuple[str, ...] = ("10.20.0.0/16",),
    observed_policy: str = "policy-a",
) -> BGPRouteReadiness:
    return BGPRouteReadiness.normalize(
        configured_sessions=("169.254.10.2",),
        established_sessions=("169.254.10.2",),
        required_prefixes=required,
        optional_prefixes=("10.21.0.0/16",),
        learned_prefixes=learned,
        usable_xfrm_prefixes=usable,
        observed_import_policy_digest=observed_policy,
        committed_import_policy_digest="policy-a",
    )


def _owner(node_id: str = "node-b") -> VerifiedAllocationOwnership:
    return VerifiedAllocationOwnership(
        cluster_id="cluster-a",
        candidate_node_id="node-b",
        observed_owner_node_id=node_id,
        allocation_id="shared-allocation",
        ownership_epoch="7",
    )


def _context(
    *,
    operation_id: str = "boot-a:7:reconcile-routes:node-b",
    ownership_epoch: str = "7",
) -> RouteReconciliationContext:
    return RouteReconciliationContext(
        operation_id=operation_id,
        cluster_id="cluster-a",
        owner_node_id="node-b",
        allocation_id="shared-allocation",
        ownership_epoch=ownership_epoch,
        generation_id="generation-a",
        configuration_digest="a" * 64,
        static_routes_digest="b" * 64,
        bgp_policy_digest="c" * 64,
        ownership_incarnation=3,
    )


def _observations(*plans):
    queued = deque(plans)
    return lambda: queued.popleft()


def _route(
    prefix: str,
    *,
    kind: ManagedRouteKind,
    allocation_id: str = "shared-allocation",
    route_id: str | None = None,
    cluster_id: str = "cluster-a",
) -> ManagedRouteSnapshot:
    return ManagedRouteSnapshot(
        route_id=route_id or f"route-{prefix}",
        prefix=prefix,
        allocation_id=allocation_id,
        ownership=ManagedRouteOwnership(cluster_id=cluster_id, kind=kind, route_target=_target()),
    )


def _reconciler(*, hold_down: float = 30, observations: int = 2) -> VMHARouteReconciler:
    return VMHARouteReconciler(
        cluster_id="cluster-a",
        node_id="node-b",
        takeover_hold_down_seconds=hold_down,
        withdrawal_stability_observations=observations,
        route_targets=(_target(),),
    )


@pytest.mark.parametrize("boundary", ["before-mutation", "postcondition"])
def test_initial_bgp_acquisition_defers_empty_plan_without_route_authority(boundary):
    reconciler = _reconciler()
    ordinary = RouteOccupancySnapshot(
        "ordinary-route", "10.20.0.0/16", "ordinary-allocation", _target()
    )

    def plan(bgp):
        return reconciler.plan(
            ownership=_owner(),
            static_manifest=_static_manifest(),
            bgp=bgp,
            existing_routes=(ordinary,),
            state=RouteTransitionState(10),
            now=20,
        )

    initial = plan(_bgp(learned=(), usable=()))
    ready = plan(_bgp())
    effects, receipts = [], []
    observations = (ready,) if boundary == "before-mutation" else (initial, ready)
    with pytest.raises(RoutePlanningProgress):
        execute_route_plan(
            initial,
            effects.append,
            context=_context(),
            reobserve_ownership=_owner,
            reobserve_plan=_observations(*observations),
            persist_receipt=receipts.append,
            observe_receipt=lambda: None,
        )
    assert not effects and not receipts
    assert "foreign-route-conflict:route-table-a:10.20.0.0/16" in ready.blocked_reasons
    # Deferral grants no adoption authority: an unchanged foreign route still fails.
    with pytest.raises(RuntimeError, match="postcondition"):
        execute_route_plan(
            ready,
            effects.append,
            context=_context(),
            reobserve_ownership=_owner,
            reobserve_plan=lambda: ready,
            persist_receipt=receipts.append,
            observe_receipt=lambda: None,
        )
    assert not effects and not receipts


@pytest.mark.parametrize("changed", ["policy", "owner", "targets", "desired", "mutation"])
def test_initial_bgp_progress_does_not_relax_other_route_failures(changed):
    reconciler = _reconciler()
    initial = reconciler.plan(
        ownership=_owner(),
        static_manifest=_static_manifest(),
        bgp=_bgp(learned=(), usable=()),
        existing_routes=(),
        state=RouteTransitionState(10),
        now=20,
    )
    ready = reconciler.plan(
        ownership=_owner(),
        static_manifest=_static_manifest(),
        bgp=_bgp(),
        existing_routes=(),
        state=RouteTransitionState(10),
        now=20,
    )
    if changed == "policy":
        initial = replace(initial, blocked_reasons=("bgp-import-policy-mismatch",))
    elif changed == "owner":
        ready = replace(ready, ownership=_owner(node_id="node-a"))
    elif changed == "targets":
        ready = replace(ready, route_targets=(_target("b"),))
    elif changed == "desired":
        initial = replace(initial, desired_prefixes=frozenset({"10.21.0.0/16"}))
    else:
        initial = replace(initial, mutations=ready.mutations)
    effects, receipts = [], []
    with pytest.raises(RuntimeError, match="plan changed") as caught:
        execute_route_plan(
            initial,
            effects.append,
            context=_context(),
            reobserve_ownership=_owner,
            reobserve_plan=lambda: ready,
            persist_receipt=receipts.append,
            observe_receipt=lambda: None,
        )
    assert not isinstance(caught.value, RoutePlanningProgress)
    assert not effects and not receipts


@pytest.mark.parametrize("ownership_lost", [False, True])
def test_route_progress_dispatch_preserves_pending_effect_without_receipt(
    tmp_path, monkeypatch, ownership_lost
):
    from nebius_vpngw.agent.main import VMHAEffectAdapter
    from nebius_vpngw.agent.vm_ha.models import DigestSet
    from nebius_vpngw.agent.vm_ha.runtime import BoundRouteRuntime
    from nebius_vpngw.agent.vm_ha_controller import ActionKind, ControllerAction

    owner = _owner()
    runtime = object.__new__(BoundRouteRuntime)
    runtime.admission = None
    runtime.binding = SimpleNamespace(cluster_id="cluster-a")
    runtime.backend = SimpleNamespace()
    runtime.store = RuntimeStateStore(tmp_path / "routes")
    runtime.clock = lambda: 20
    runtime._ownership = lambda **_: owner
    runtime._plan = lambda *_args, **_kwargs: None

    def progressing(*_args, **_kwargs):
        nonlocal owner
        if ownership_lost:
            owner = _owner(node_id="node-a")
        raise RoutePlanningProgress("initial BGP acquisition advanced")

    monkeypatch.setattr(NebiusSDKRouteBackend, "execute_verified_plan", progressing)
    context = _context()
    action = ControllerAction(
        ActionKind.RECONCILE_ROUTES,
        context.operation_id,
        "boot-a",
        context.owner_node_id,
        context.allocation_id,
        context.ownership_epoch,
        context.generation_id,
        DigestSet(
            context.configuration_digest, context.static_routes_digest, context.bgp_policy_digest
        ),
        ownership_incarnation=context.ownership_incarnation,
    )
    events, failures = [], []
    handlers = {kind: lambda _: pytest.fail("unexpected effect") for kind in ActionKind}
    handlers[ActionKind.RECONCILE_ROUTES] = runtime.reconcile
    receipt = tmp_path / "effect-receipt.json"
    adapter = VMHAEffectAdapter(
        handlers, receipt_path=receipt, event_sink=events.append, effect_failed=failures.append
    )
    if ownership_lost:
        with pytest.raises(RuntimeError, match="exact quiescent authority"):
            adapter.apply(action)
        assert failures == [action]
        assert events[-1]["event"] == "failed"
    else:
        adapter.apply(action)
        assert not failures
        assert events[-1]["event"] == "deferred"
    assert not receipt.exists()
    assert runtime.store.load_route_reconciliation_receipt() is None
    assert runtime.store.load_pending_mutation() is None


def test_sdk_reproves_every_approval_bound_migration_route_field(monkeypatch) -> None:
    target = _target()
    route = observed.route_message(
        id="route-old",
        parent_id="",
        name="vpngw-10.20.0.0-16",
        resource_version=7,
        destination="10.20.0.0/16",
        allocation_id="primary-allocation",
        state=None,
    )
    binding = VMHAMigrationRouteBinding(
        route_id="route-old",
        name="vpngw-10.20.0.0-16",
        prefix="10.20.0.0/16",
        allocation_id="primary-allocation",
        resource_revision="7",
        route_target=target,
    )
    backend = NebiusSDKRouteBackend(cloud_client())
    verify_target = MagicMock()
    monkeypatch.setattr(backend, "verify_target", verify_target)
    monkeypatch.setattr(backend, "_raw_routes", lambda _route_table_id, **_kw: _raw(route))

    assert backend.verify_migration_route(binding) is True
    verify_target.assert_called_once_with(target)

    route.metadata.resource_version = 8
    assert backend.verify_migration_route(binding) is False


def _sdk_route_with_labels(labels: dict[str, str]) -> Any:
    """A generated Route read; tests edit it in place between listings."""
    return observed.route_message(
        id="route-shared",
        name="vpngw-ha-managed",
        labels=labels,
        parent_id="route-table-a",
        resource_version=7,
        destination="10.20.0.0/16",
        allocation_id="shared-allocation",
        state=None,
    )


def _raw(*routes: Any) -> tuple[ObservedRoute, ...]:
    """What ``_raw_routes`` returns for these generated reads, observed now."""
    return tuple(observations.route(route, retain_source=True) for route in routes)


def test_sdk_cloud_authority_labels_are_a_shared_two_node_ledger(monkeypatch) -> None:
    target = _target()
    backend = NebiusSDKRouteBackend(cloud_client())
    backend.bind_route_authority(
        cluster_id="cluster-a",
        allocation_id="shared-allocation",
        route_targets=(target,),
    )
    labels = backend._authority_labels(
        cluster_id="cluster-a",
        allocation_id="shared-allocation",
        route_target=target,
        route_kind=ManagedRouteKind.STATIC,
    )
    monkeypatch.setattr(
        backend, "_raw_routes", lambda _route_table_id, **_kw: _raw(_sdk_route_with_labels(labels))
    )

    observed = backend.list_routes(target, {})

    assert observed == (
        ManagedRouteSnapshot(
            route_id="route-shared",
            prefix="10.20.0.0/16",
            allocation_id="shared-allocation",
            ownership=ManagedRouteOwnership(
                cluster_id="cluster-a",
                kind=ManagedRouteKind.STATIC,
                route_target=target,
            ),
            rollback=RouteRollbackSnapshot(
                route_id="route-shared",
                resource_version="7",
                name="vpngw-ha-managed",
                labels=tuple(sorted(labels.items())),
                description="",
                prefix="10.20.0.0/16",
                allocation_id="shared-allocation",
                route_target=target,
            ),
        ),
    )


def _static_cloud_authority(target: VMHARouteTarget) -> VMHAStaticRouteAuthority:
    return VMHAStaticRouteAuthority(
        lifecycle_record_sha256="d" * 64,
        cluster_id="cluster-a",
        owner_hostname="gateway-0",
        owner_node_id="node-0",
        allocation_id="shared-allocation",
        generation_id="a" * 64,
        route_runtime_id="route-runtime-a",
        digests=(
            ("bgp_policy", "c" * 64),
            ("configuration", "a" * 64),
            ("static_routes", "b" * 64),
        ),
        ownership_epochs_by_hostname=(("gateway-0", "11"), ("gateway-1", "12")),
        route_targets=(target,),
    )


def test_static_cloud_postcondition_preserves_unequal_foreign_overlap(monkeypatch) -> None:
    target = _target()
    authority = _static_cloud_authority(target)
    labels = NebiusSDKRouteBackend._authority_labels(
        cluster_id=authority.cluster_id,
        allocation_id=authority.allocation_id,
        route_target=target,
        route_kind=ManagedRouteKind.STATIC,
    )
    managed = _sdk_route_with_labels(labels)
    managed.spec.destination.cidr = "10.10.0.0/24"
    foreign_more_specific = _sdk_route_with_labels({})
    foreign_more_specific.metadata.id = "foreign-more-specific"
    foreign_more_specific.metadata.name = "customer-host-route"
    foreign_more_specific.spec.destination.cidr = "10.10.0.2/32"
    foreign_more_specific.spec.next_hop.allocation.id = "foreign-allocation"
    monkeypatch.setattr(
        NebiusSDKRouteBackend,
        "verify_target",
        lambda _self, _target: None,
    )
    monkeypatch.setattr(
        NebiusSDKRouteBackend,
        "_raw_routes",
        lambda _self, _route_table_id, **_kw: _raw(managed, foreign_more_specific),
    )

    assert RouteManager._vm_ha_static_cloud_postcondition(
        authority,
        frozenset({"10.10.0.0/24"}),
        object(),
    )


def test_static_cloud_postcondition_accepts_preserved_customer_labels(monkeypatch) -> None:
    target = _target()
    authority = _static_cloud_authority(target)
    authority_labels = NebiusSDKRouteBackend._authority_labels(
        cluster_id=authority.cluster_id,
        allocation_id=authority.allocation_id,
        route_target=target,
        route_kind=ManagedRouteKind.STATIC,
    )
    managed = _sdk_route_with_labels({"owner": "customer", **authority_labels})
    managed.spec.destination.cidr = "10.10.0.0/24"
    monkeypatch.setattr(
        NebiusSDKRouteBackend,
        "verify_target",
        lambda _self, _target: None,
    )
    monkeypatch.setattr(
        NebiusSDKRouteBackend,
        "_raw_routes",
        lambda _self, _route_table_id, **_kw: _raw(managed),
    )

    assert RouteManager._vm_ha_static_cloud_postcondition(
        authority,
        frozenset({"10.10.0.0/24"}),
        object(),
    )


def test_static_cloud_postcondition_rejects_partial_authority_with_customer_labels(
    monkeypatch,
) -> None:
    target = _target()
    authority = _static_cloud_authority(target)
    partial = _sdk_route_with_labels(
        {
            "owner": "customer",
            NebiusSDKRouteBackend._AUTHORITY_MANAGED_LABEL: "vm-ha-v1",
        }
    )
    partial.spec.destination.cidr = "10.10.0.0/24"
    monkeypatch.setattr(
        NebiusSDKRouteBackend,
        "verify_target",
        lambda _self, _target: None,
    )
    monkeypatch.setattr(
        NebiusSDKRouteBackend,
        "_raw_routes",
        lambda _self, _route_table_id, **_kw: _raw(partial),
    )

    with pytest.raises(RouteManagementError, match="authority labels are malformed or partial"):
        RouteManager._vm_ha_static_cloud_postcondition(
            authority,
            frozenset({"10.10.0.0/24"}),
            object(),
        )


def test_static_cloud_postcondition_blocks_exact_foreign_prefix(monkeypatch) -> None:
    target = _target()
    authority = _static_cloud_authority(target)
    foreign = _sdk_route_with_labels({})
    foreign.metadata.name = "customer-route"
    foreign.spec.destination.cidr = "10.10.0.0/24"
    foreign.spec.next_hop.allocation.id = "foreign-allocation"
    monkeypatch.setattr(
        NebiusSDKRouteBackend,
        "verify_target",
        lambda _self, _target: None,
    )
    monkeypatch.setattr(
        NebiusSDKRouteBackend,
        "_raw_routes",
        lambda _self, _route_table_id, **_kw: _raw(foreign),
    )

    with pytest.raises(RouteManagementError, match="foreign route already occupies"):
        RouteManager._vm_ha_static_cloud_postcondition(
            authority,
            frozenset({"10.10.0.0/24"}),
            object(),
        )


def test_static_cloud_postcondition_blocks_extra_current_cluster_route(monkeypatch) -> None:
    target = _target()
    authority = _static_cloud_authority(target)
    labels = NebiusSDKRouteBackend._authority_labels(
        cluster_id=authority.cluster_id,
        allocation_id=authority.allocation_id,
        route_target=target,
        route_kind=ManagedRouteKind.STATIC,
    )
    expected = _sdk_route_with_labels(labels)
    expected.spec.destination.cidr = "10.10.0.0/24"
    extra = _sdk_route_with_labels(labels)
    extra.metadata.id = "managed-extra"
    extra.metadata.name = "vpngw-managed-extra"
    extra.spec.destination.cidr = "10.20.0.0/24"
    monkeypatch.setattr(
        NebiusSDKRouteBackend,
        "verify_target",
        lambda _self, _target: None,
    )
    monkeypatch.setattr(
        NebiusSDKRouteBackend,
        "_raw_routes",
        lambda _self, _route_table_id, **_kw: _raw(expected, extra),
    )

    with pytest.raises(RouteManagementError, match="extra current-cluster static route"):
        RouteManager._vm_ha_static_cloud_postcondition(
            authority,
            frozenset({"10.10.0.0/24"}),
            object(),
        )


def test_sdk_cloud_authority_supersedes_only_the_exact_migration_revision(
    monkeypatch,
) -> None:
    target = _target()
    backend = NebiusSDKRouteBackend(cloud_client())
    backend.bind_route_authority(
        cluster_id="cluster-a",
        allocation_id="shared-allocation",
        route_targets=(target,),
    )
    ownership = ManagedRouteOwnership(
        cluster_id="cluster-a",
        kind=ManagedRouteKind.STATIC,
        route_target=target,
    )
    labels = backend._authority_labels(
        cluster_id="cluster-a",
        allocation_id="shared-allocation",
        route_target=target,
        route_kind=ManagedRouteKind.STATIC,
    )
    route = _sdk_route_with_labels(labels)
    route.metadata.name = "vpngw-10.20.0.0-16"
    binding = VMHAMigrationRouteBinding(
        route_id="route-shared",
        name="vpngw-10.20.0.0-16",
        prefix="10.20.0.0/16",
        allocation_id="shared-allocation",
        resource_revision="6",
        route_target=target,
    )
    monkeypatch.setattr(backend, "verify_target", MagicMock())
    monkeypatch.setattr(backend, "_raw_routes", lambda _route_table_id, **_kw: _raw(route))

    assert backend.verify_migration_successor(binding, ownership) is True

    route.metadata.labels = {backend._AUTHORITY_MANAGED_LABEL: "vm-ha-v1"}
    assert backend.verify_migration_successor(binding, ownership) is False


def test_sdk_foreign_or_partial_cloud_authority_labels_remain_read_only(monkeypatch) -> None:
    target = _target()
    backend = NebiusSDKRouteBackend(cloud_client())
    backend.bind_route_authority(
        cluster_id="cluster-a",
        allocation_id="shared-allocation",
        route_targets=(target,),
    )
    route = _sdk_route_with_labels(
        {
            backend._AUTHORITY_MANAGED_LABEL: "vm-ha-v1",
            backend._AUTHORITY_CLUSTER_LABEL: "foreign",
        }
    )
    monkeypatch.setattr(backend, "_raw_routes", lambda _route_table_id, **_kw: _raw(route))

    observed = backend.list_routes(target, {})

    assert observed == (
        RouteOccupancySnapshot(
            route_id="route-shared",
            prefix="10.20.0.0/16",
            next_hop="allocation:shared-allocation",
            route_target=target,
        ),
    )


@pytest.mark.parametrize("foreign", [False, True])
def test_authority_labels_reconcile_after_lost_update_reply(monkeypatch, foreign):
    target = _target()
    route = _sdk_route_with_labels({"owner": "customer"})
    writes = []

    def submit(request, **kwargs):
        writes.append(request.sha256)
        route.metadata.labels = dict(request.facts.labels)
        route.metadata.resource_version += 1
        raise TimeoutError("response lost after update")

    def fresh_backend():
        services = SimpleNamespace(operations=SimpleNamespace(submit=submit))
        backend = NebiusSDKRouteBackend(services)
        backend.bind_route_authority(
            cluster_id="cluster-a", allocation_id="shared-allocation", route_targets=(target,)
        )
        monkeypatch.setattr(backend, "verify_target", MagicMock())
        monkeypatch.setattr(backend, "_raw_routes", lambda *a, **kw: _raw(route))
        return backend

    ledger = {
        "route-shared": ManagedRouteOwnership(
            cluster_id="cluster-a", kind=ManagedRouteKind.STATIC, route_target=target
        )
    }
    with pytest.raises(RuntimeError, match="label update request failed") as failure:
        fresh_backend().synchronize_authority_labels(ledger)
    assert isinstance(failure.value.__cause__, TimeoutError)
    assert route.metadata.labels["owner"] == "customer"
    if foreign:
        route.spec.next_hop.allocation.id = "foreign"
        with pytest.raises(RuntimeError, match="shared allocation"):
            fresh_backend().synchronize_authority_labels(ledger)
    else:
        fresh_backend().synchronize_authority_labels(ledger)
    assert len(writes) == 1


def test_sdk_owner_publishes_legacy_local_ledger_without_overwriting_conflicts(
    monkeypatch,
) -> None:
    target = _target()
    backend = NebiusSDKRouteBackend(cloud_client())
    backend.bind_route_authority(
        cluster_id="cluster-a",
        allocation_id="shared-allocation",
        route_targets=(target,),
    )
    route = _sdk_route_with_labels({"owner": "customer"})
    monkeypatch.setattr(backend, "verify_target", MagicMock())
    monkeypatch.setattr(backend, "_raw_routes", lambda _route_table_id, **_kw: _raw(route))
    publish = MagicMock()
    monkeypatch.setattr(backend, "_write_authority_labels", publish)
    ledger = {
        "route-shared": ManagedRouteOwnership(
            cluster_id="cluster-a",
            kind=ManagedRouteKind.STATIC,
            route_target=target,
        )
    }

    backend.synchronize_authority_labels(ledger)

    expected = backend._authority_labels(
        cluster_id="cluster-a",
        allocation_id="shared-allocation",
        route_target=target,
        route_kind=ManagedRouteKind.STATIC,
    )
    publish.assert_called_once_with(_raw(route)[0], target, {"owner": "customer", **expected})

    route.metadata.labels = {backend._AUTHORITY_MANAGED_LABEL: "foreign"}
    with pytest.raises(RuntimeError, match="conflicting cloud authority labels"):
        backend.synchronize_authority_labels(ledger)


def test_sdk_defers_labels_only_for_an_exact_approval_bound_migration_predecessor(
    monkeypatch,
) -> None:
    target = _target()
    backend = NebiusSDKRouteBackend(cloud_client())
    backend.bind_route_authority(
        cluster_id="cluster-a",
        allocation_id="shared-allocation",
        route_targets=(target,),
    )
    binding = VMHAMigrationRouteBinding(
        route_id="route-shared",
        name="vpngw-10.20.0.0-16",
        prefix="10.20.0.0/16",
        allocation_id="ordinary-allocation",
        resource_revision="7",
        route_target=target,
    )
    backend.bind_migration_routes((binding,))
    route = _sdk_route_with_labels({})
    route.metadata.name = binding.name
    route.spec.next_hop.allocation.id = binding.allocation_id
    monkeypatch.setattr(backend, "verify_target", MagicMock())
    monkeypatch.setattr(backend, "_raw_routes", lambda _route_table_id, **_kw: _raw(route))
    publish = MagicMock()
    monkeypatch.setattr(backend, "_write_authority_labels", publish)
    ledger = {
        binding.route_id: ManagedRouteOwnership(
            cluster_id="cluster-a",
            kind=ManagedRouteKind.BGP,
            route_target=target,
        )
    }

    backend.synchronize_authority_labels(ledger)

    publish.assert_not_called()
    route.metadata.resource_version = 8
    with pytest.raises(RuntimeError, match="no longer uses the shared allocation"):
        backend.synchronize_authority_labels(ledger)


def _ordinary_migration_backend(monkeypatch):
    from nebius_vpngw.deploy.ordinary_route_ownership import labels

    target = _target()
    backend = NebiusSDKRouteBackend(cloud_client())
    backend.bind_route_authority(
        cluster_id="cluster-a", allocation_id="shared-allocation", route_targets=(target,)
    )
    binding = VMHAMigrationRouteBinding(
        route_id="route-shared",
        name="vpngw-" + "a" * 32,
        prefix="10.20.0.0/16",
        allocation_id="ordinary-allocation",
        resource_revision="7",
        route_target=target,
    )
    backend.bind_migration_routes((binding,))
    route = _sdk_route_with_labels(
        labels("project-a", "gateway-a", target.route_table_id, binding.prefix, 0)
    )
    route.metadata.name = binding.name
    route.spec.next_hop.allocation.id = binding.allocation_id
    monkeypatch.setattr(backend, "verify_target", MagicMock())
    monkeypatch.setattr(backend, "_raw_routes", lambda _table, **_kw: _raw(route))
    owner = ManagedRouteOwnership(
        cluster_id="cluster-a", kind=ManagedRouteKind.BGP, route_target=target
    )
    return backend, binding, route, owner


def test_sdk_admits_exact_ordinary_migration_with_its_original_labels(monkeypatch) -> None:
    backend, binding, route, owner = _ordinary_migration_backend(monkeypatch)
    ledger = {binding.route_id: owner}
    original_labels = dict(route.metadata.labels)

    # Removing ordinary ownership labels hid this bug in historical fixtures.
    route.metadata.labels = {}
    unlabelled = backend.list_routes(binding.route_target, ledger)
    route.metadata.labels = original_labels
    assert backend.verify_migration_route(binding)
    labelled = backend.list_routes(binding.route_target, ledger)
    assert tuple(replace(row, rollback=None) for row in labelled) == tuple(
        replace(row, rollback=None) for row in unlabelled
    )
    assert labelled[0].rollback is not None
    assert dict(labelled[0].rollback.labels) == original_labels
    assert tuple(replace(row, rollback=None) for row in labelled) == (
        ManagedRouteSnapshot(binding.route_id, binding.prefix, binding.allocation_id, owner),
    )
    assert route.metadata.labels == original_labels
    assert isinstance(backend.list_routes(binding.route_target, {})[0], RouteOccupancySnapshot)


@pytest.mark.parametrize(
    "changed",
    [
        "id",
        "name",
        "prefix",
        "allocation",
        "revision",
        "target",
        "parent",
        "cluster",
        "unbound",
        "foreign-label",
        "ha-label",
    ],
)
def test_sdk_ordinary_migration_rejects_changed_or_foreign_authority(monkeypatch, changed) -> None:
    backend, binding, route, owner = _ordinary_migration_backend(monkeypatch)
    if changed == "id":
        backend.bind_migration_routes((binding.model_copy(update={"route_id": "another-route"}),))
    elif changed == "name":
        route.metadata.name = "foreign-name"
    elif changed == "prefix":
        route.spec.destination.cidr = "10.21.0.0/16"
    elif changed == "allocation":
        route.spec.next_hop.allocation.id = "foreign-allocation"
    elif changed == "revision":
        route.metadata.resource_version = 8
    elif changed == "target":
        owner = replace(owner, route_target=_target("foreign"))
    elif changed == "parent":
        route.metadata.parent_id = "foreign-table"
    elif changed == "cluster":
        owner = replace(owner, cluster_id="foreign-cluster")
    elif changed == "unbound":
        backend.bind_migration_routes(())
    elif changed == "foreign-label":
        route.metadata.labels[backend._AUTHORITY_MANAGED_LABEL] = "foreign"
    elif changed == "ha-label":
        route.metadata.labels[backend._AUTHORITY_CLUSTER_LABEL] = "foreign"
    with pytest.raises(RuntimeError, match="cloud route authority conflicts"):
        backend.list_routes(binding.route_target, {binding.route_id: owner})


def test_sdk_identifies_only_stably_absent_ledger_routes(monkeypatch) -> None:
    target = _target()
    backend = NebiusSDKRouteBackend(cloud_client())
    backend.bind_route_authority(
        cluster_id="cluster-a",
        allocation_id="shared-allocation",
        route_targets=(target,),
    )
    route = _sdk_route_with_labels({})
    route.metadata.id = "route-present"
    verify_target = MagicMock()
    monkeypatch.setattr(backend, "verify_target", verify_target)
    listings = iter(((route,), (route,)))
    monkeypatch.setattr(
        backend, "_raw_routes", lambda _route_table_id, **_kw: _raw(*next(listings))
    )
    ownership = ManagedRouteOwnership(
        cluster_id="cluster-a",
        kind=ManagedRouteKind.STATIC,
        route_target=target,
    )

    absent = backend.stably_absent_ledger_route_ids(
        {
            "route-present": ownership,
            "route-obsolete": ownership,
        }
    )

    assert absent == frozenset({"route-obsolete"})
    assert verify_target.call_args_list == [((target,),), ((target,),)]


def test_sdk_refuses_to_retire_ledger_routes_across_an_unstable_reread(
    monkeypatch,
) -> None:
    target = _target()
    backend = NebiusSDKRouteBackend(cloud_client())
    backend.bind_route_authority(
        cluster_id="cluster-a",
        allocation_id="shared-allocation",
        route_targets=(target,),
    )
    route = _sdk_route_with_labels({})
    route.metadata.id = "route-reappeared"
    monkeypatch.setattr(backend, "verify_target", MagicMock())
    listings = iter(((), (route,)))
    monkeypatch.setattr(
        backend, "_raw_routes", lambda _route_table_id, **_kw: _raw(*next(listings))
    )
    ownership = ManagedRouteOwnership(
        cluster_id="cluster-a",
        kind=ManagedRouteKind.STATIC,
        route_target=target,
    )

    with pytest.raises(RuntimeError, match="changed during stable reread"):
        backend.stably_absent_ledger_route_ids({"route-obsolete": ownership})


def test_sdk_authority_label_update_preserves_the_complete_route_spec() -> None:
    prepared = NebiusSDKRouteBackend._authority_label_update_request(
        route_id="route-shared",
        parent_id="route-table-a",
        name="vpngw-ha-managed",
        resource_version=7,
        labels={"owner": "customer", "nebius-vpngw-managed": "vm-ha-v1"},
        description="customer description",
        prefix="10.20.0.0/16",
        allocation_id="shared-allocation",
    )
    request = message(prepared)

    assert prepared.request_type == "UpdateRouteRequest"
    assert request.metadata.id == "route-shared"
    assert request.metadata.parent_id == "route-table-a"
    assert request.metadata.name == "vpngw-ha-managed"
    assert request.metadata.resource_version == 7
    assert dict(request.metadata.labels) == {
        "owner": "customer",
        "nebius-vpngw-managed": "vm-ha-v1",
    }
    assert request.spec.description == "customer description"
    assert request.spec.destination.cidr == "10.20.0.0/16"
    assert request.spec.next_hop.allocation.id == "shared-allocation"


def test_sdk_authority_label_update_rejects_an_incomplete_route_spec() -> None:
    with pytest.raises(RuntimeError, match="lacks the exact route spec"):
        NebiusSDKRouteBackend._authority_label_update_request(
            route_id="route-shared",
            parent_id="route-table-a",
            name="vpngw-ha-managed",
            resource_version=7,
            labels={},
            description="",
            prefix="",
            allocation_id="shared-allocation",
        )


def test_sdk_route_replace_restores_original_route_when_new_create_fails(monkeypatch) -> None:
    original = observed.route_message(
        id="route-old",
        parent_id="route-table-a",
        name="customer-route",
        labels={"owner": "customer"},
        resource_version=11,
        description="customer description",
        destination="10.20.0.0/16",
        allocation_id="old-allocation",
        state=None,
    )

    class Operation:
        id = "delete-operation"
        resource_id = ""

        def sync_wait(self, **_kwargs) -> None:
            return None

        def done(self) -> bool:
            return True

        def successful(self) -> bool:
            return True

    class FailedOperation:
        id = "create-operation"
        resource_id = ""

        def sync_wait(self, **_kwargs) -> None:
            return None

        def done(self) -> bool:
            return True

        def successful(self) -> bool:
            return False

    class Pending:
        def __init__(self, operation) -> None:
            self.operation = operation

        def wait(self):
            return self.operation

    class Client:
        def delete(self, request, **_kwargs) -> Pending:
            assert request.id == "route-old"
            return Pending(Operation())

        def create(self, request, **_kwargs) -> Pending:
            return Pending(FailedOperation())

    backend = NebiusSDKRouteBackend(cloud_client())
    listings = deque(((original,), (original,), ()))
    monkeypatch.setattr(
        backend, "_raw_routes", lambda _route_table_id, **_kw: _raw(*listings.popleft())
    )
    monkeypatch.setattr("nebius.api.nebius.vpc.v1.RouteServiceClient", lambda _sdk: Client())

    monkeypatch.setattr(backend, "_observe_desired_route", lambda _mutation: None)
    restored: list[tuple[RouteRollbackSnapshot, RouteMutation]] = []

    def restore(
        rollback: RouteRollbackSnapshot,
        *,
        mutation: RouteMutation,
    ) -> str:
        restored.append((rollback, mutation))
        return "route-restored"

    monkeypatch.setattr(
        backend,
        "_restore_raw_route",
        restore,
    )
    mutation = RouteMutation(
        kind=RouteMutationKind.REPLACE,
        prefix="10.20.0.0/16",
        route_kind=ManagedRouteKind.STATIC,
        allocation_id="shared-allocation",
        cluster_id="cluster-a",
        route_target=_target(),
        route_id="route-old",
    )

    with pytest.raises(RouteReplacementCompensated):
        backend.apply_mutation(mutation)

    assert len(restored) == 1
    rollback, compensated_mutation = restored[0]
    assert rollback == RouteRollbackSnapshot(
        route_id="route-old",
        resource_version="11",
        name="customer-route",
        labels=(("owner", "customer"),),
        description="customer description",
        prefix="10.20.0.0/16",
        allocation_id="old-allocation",
        route_target=_target(),
    )
    assert compensated_mutation.rollback == rollback


def test_sdk_route_create_timeout_accepts_one_authoritative_desired_outcome(
    monkeypatch,
) -> None:
    backend = NebiusSDKRouteBackend(cloud_client())
    mutation = RouteMutation(
        kind=RouteMutationKind.CREATE,
        prefix="10.20.0.0/16",
        route_kind=ManagedRouteKind.STATIC,
        allocation_id="shared-allocation",
        cluster_id="cluster-a",
        route_target=_target(),
    )

    class TimedOutOperation:
        def sync_wait(self, **_kwargs) -> None:
            raise TimeoutError("accepted but timed out")

    monkeypatch.setattr(
        backend,
        "_create_operation",
        lambda _mutation: (TimedOutOperation(), None),
    )
    monkeypatch.setattr(
        backend,
        "_observe_desired_route",
        lambda _mutation: "route-created",
    )

    assert backend.apply_mutation(mutation) == "route-created"


def test_sdk_route_timeout_rejects_foreign_same_signature_outcome(monkeypatch) -> None:
    backend = NebiusSDKRouteBackend(cloud_client())
    mutation = RouteMutation(
        kind=RouteMutationKind.CREATE,
        prefix="10.20.0.0/16",
        route_kind=ManagedRouteKind.STATIC,
        allocation_id="shared-allocation",
        cluster_id="cluster-a",
        route_target=_target(),
    )
    foreign = observed.route_message(
        id="route-foreign",
        parent_id="route-table-a",
        name="customer-managed-route",
        destination=mutation.prefix,
        allocation_id=mutation.allocation_id,
        state=None,
    )
    monkeypatch.setattr(backend, "_raw_routes", lambda _route_table_id, **_kw: _raw(foreign))

    with pytest.raises(RuntimeError, match="conflicting outcome"):
        backend.recover_created_route(mutation)


def test_sdk_route_deleted_recovery_is_observation_only(monkeypatch) -> None:
    backend = NebiusSDKRouteBackend(cloud_client())
    mutation = RouteMutation(
        kind=RouteMutationKind.DELETE,
        prefix="10.20.0.0/16",
        route_kind=ManagedRouteKind.STATIC,
        allocation_id="shared-allocation",
        cluster_id="cluster-a",
        route_target=_target(),
        route_id="route-old",
    )
    original = observed.route_message(id="route-old", parent_id="route-table-a", state=None)
    delete = MagicMock()
    monkeypatch.setattr(backend, "_delete_exact_route", delete)
    monkeypatch.setattr(backend, "_raw_routes", lambda _route_table_id, **_kw: _raw(original))

    assert backend.recover_deleted_route(mutation) is False
    delete.assert_not_called()

    monkeypatch.setattr(backend, "_raw_routes", lambda _route_table_id: ())
    assert backend.recover_deleted_route(mutation) is True
    delete.assert_not_called()


def test_sdk_route_duplicate_timeout_outcome_blocks_without_compensation(
    monkeypatch,
) -> None:
    backend = NebiusSDKRouteBackend(cloud_client())
    mutation = RouteMutation(
        kind=RouteMutationKind.CREATE,
        prefix="10.20.0.0/16",
        route_kind=ManagedRouteKind.STATIC,
        allocation_id="shared-allocation",
        cluster_id="cluster-a",
        route_target=_target(),
    )

    class TimedOutOperation:
        def sync_wait(self, **_kwargs) -> None:
            raise TimeoutError("accepted but timed out")

    monkeypatch.setattr(
        backend,
        "_create_operation",
        lambda _mutation: (TimedOutOperation(), None),
    )
    monkeypatch.setattr(
        backend,
        "_observe_desired_route",
        lambda _mutation: (_ for _ in ()).throw(RuntimeError("duplicate desired outcomes")),
    )
    restore = MagicMock()
    monkeypatch.setattr(backend, "_restore_raw_route", restore)

    with pytest.raises(RuntimeError, match="duplicate desired outcomes"):
        backend.apply_mutation(mutation)
    restore.assert_not_called()


def test_sdk_route_idempotency_keys_are_stable_and_domain_separated() -> None:
    backend = NebiusSDKRouteBackend(cloud_client())
    backend.set_reconciliation_operation_id("controller-operation")

    first = backend._action_operation_id("create", "mutation-a")
    replay = backend._action_operation_id("create", "mutation-a")
    compensation = backend._action_operation_id("restore", "mutation-a")

    assert first == replay
    assert first != compensation
    backend.set_reconciliation_operation_id("next-controller-operation")
    assert backend._action_operation_id("create", "mutation-a") != first


def test_sdk_route_resumes_accepted_create_without_resubmit(
    tmp_path,
    monkeypatch,
) -> None:
    store = RuntimeStateStore(tmp_path / "state")
    backend = NebiusSDKRouteBackend(cloud_client())
    context = _context(operation_id="route-op")
    mutation = RouteMutation(
        kind=RouteMutationKind.CREATE,
        prefix="10.20.0.0/16",
        route_kind=ManagedRouteKind.STATIC,
        allocation_id="shared-allocation",
        cluster_id="cluster-a",
        route_target=_target(),
    )
    backend.set_reconciliation_operation_id(context.operation_id)
    store.save_pending_mutation(mutation, context)
    initial = store.load_pending_mutation()
    assert initial is not None
    accepted = AcceptedRouteOperation(
        action_operation_id=backend._action_operation_id("create", mutation.operation_id),
        action="create",
        cloud_operation_id="cloud-operation-a",
    )
    store.checkpoint_pending_mutation(
        initial,
        phase=RouteMutationPhase.CREATE_ACCEPTED,
        rollback=None,
        accepted_operation=accepted,
    )
    backend.set_mutation_checkpoint(store)

    class Operation:
        id = accepted.cloud_operation_id

        def sync_wait(self, **_kwargs) -> None:
            return None

        def done(self) -> bool:
            return True

        def successful(self) -> bool:
            return True

    class Client:
        def create(self, *_args, **_kwargs):
            raise AssertionError("an accepted route operation must not be resubmitted")

        def operation_service(self):
            return SimpleNamespace(get=lambda *_a, **_k: SimpleNamespace(wait=lambda: Operation()))

    monkeypatch.setattr("nebius.api.nebius.vpc.v1.RouteServiceClient", lambda _sdk: Client())
    observations = iter((None, "route-created"))
    monkeypatch.setattr(
        backend,
        "_observe_desired_route",
        lambda _mutation: next(observations),
    )

    assert backend.apply_mutation(mutation) == "route-created"
    pending = store.load_pending_mutation()
    assert pending is not None
    assert pending.phase is RouteMutationPhase.DESIRED_PRESENT
    assert pending.accepted_operation is None


@pytest.mark.parametrize("receipt", ["keyed", "unproven-intent", "unproven-accepted"])
def test_sdk_route_replays_same_idempotent_create_when_lookup_is_unsupported(
    tmp_path,
    monkeypatch,
    receipt,
) -> None:
    store = RuntimeStateStore(tmp_path / "state")
    backend = NebiusSDKRouteBackend(cloud_client())
    context = _context(operation_id="route-op")
    mutation = RouteMutation(
        kind=RouteMutationKind.CREATE,
        prefix="10.20.0.0/16",
        route_kind=ManagedRouteKind.STATIC,
        allocation_id="shared-allocation",
        cluster_id="cluster-a",
        route_target=_target(),
    )
    backend.set_reconciliation_operation_id(context.operation_id)
    store.save_pending_mutation(mutation, context)
    initial = store.load_pending_mutation()
    assert initial is not None
    accepted = AcceptedRouteOperation(
        action_operation_id=backend._action_operation_id("create", mutation.operation_id),
        action="create",
        cloud_operation_id="cloud-operation-a",
    )
    store.checkpoint_pending_mutation(
        initial,
        phase=RouteMutationPhase.CREATE_ACCEPTED,
        rollback=None,
        accepted_operation=accepted,
    )
    backend.set_mutation_checkpoint(store)

    class Operation:
        id = accepted.cloud_operation_id

        def sync_wait(self, **_kwargs) -> None:
            return None

        def done(self) -> bool:
            return True

        def successful(self) -> bool:
            return True

    def unsupported_lookup(*_args, **_kwargs):
        raise RequestError(SimpleNamespace(code=StatusCode.UNIMPLEMENTED))  # type: ignore[arg-type]

    create = MagicMock(return_value=SimpleNamespace(wait=lambda: Operation()))
    client = SimpleNamespace(
        create=create, operation_service=lambda: SimpleNamespace(get=unsupported_lookup)
    )
    monkeypatch.setattr("nebius.api.nebius.vpc.v1.RouteServiceClient", lambda _sdk: client)
    observations = iter((None, "route-created"))
    monkeypatch.setattr(
        backend,
        "_observe_desired_route",
        lambda _mutation: next(observations),
    )

    if receipt != "keyed":
        prior = json.loads(store.pending_path.read_text())
        prior.pop("dispatch_scope", None)
        if receipt == "unproven-intent":
            prior.update(phase=RouteMutationPhase.INTENT.value, accepted_operation=None)
        store.pending_path.write_text(json.dumps(prior))
        with pytest.raises(RuntimeError, match="dispatch"):
            backend.apply_mutation(mutation)
        create.assert_not_called()
        assert json.loads(store.pending_path.read_text()) == prior
        return
    assert backend.apply_mutation(mutation) == "route-created"
    create.assert_called_once()
    assert create.call_args.kwargs["metadata"] == (
        ("x-idempotency-key", accepted.action_operation_id),
    )


def test_sdk_route_retains_accepted_create_when_wait_and_observation_are_ambiguous(
    tmp_path,
    monkeypatch,
) -> None:
    store = RuntimeStateStore(tmp_path / "state")
    backend = NebiusSDKRouteBackend(cloud_client())
    context = _context(operation_id="route-op")
    mutation = RouteMutation(
        kind=RouteMutationKind.CREATE,
        prefix="10.20.0.0/16",
        route_kind=ManagedRouteKind.STATIC,
        allocation_id="shared-allocation",
        cluster_id="cluster-a",
        route_target=_target(),
    )
    backend.set_reconciliation_operation_id(context.operation_id)
    store.save_pending_mutation(mutation, context)
    initial = store.load_pending_mutation()
    assert initial is not None
    accepted = AcceptedRouteOperation(
        action_operation_id=backend._action_operation_id("create", mutation.operation_id),
        action="create",
        cloud_operation_id="cloud-operation-a",
    )
    retained = store.checkpoint_pending_mutation(
        initial,
        phase=RouteMutationPhase.CREATE_ACCEPTED,
        rollback=None,
        accepted_operation=accepted,
    )
    backend.set_mutation_checkpoint(store)

    interruption = TimeoutError("poll interrupted")

    class Operation:
        id = accepted.cloud_operation_id

        def sync_wait(self, **_kwargs) -> None:
            raise interruption

        def done(self) -> bool:
            return False

    client = SimpleNamespace(
        operation_service=lambda: SimpleNamespace(
            get=lambda *_a, **_k: SimpleNamespace(wait=Operation)
        )
    )
    monkeypatch.setattr("nebius.api.nebius.vpc.v1.RouteServiceClient", lambda _sdk: client)
    monkeypatch.setattr(backend, "_observe_desired_route", lambda _mutation: None)

    with pytest.raises(NebiusOperationTimeout) as caught:
        backend.apply_mutation(mutation)

    assert isinstance(caught.value, TimeoutError)
    assert caught.value.__cause__ is interruption
    assert caught.value.operation_id == accepted.cloud_operation_id
    assert caught.value.service == ".nebius.vpc.v1.RouteService"
    assert "poll interrupted" not in str(caught.value)
    assert store.load_pending_mutation() == retained


def test_sdk_route_rejects_mismatched_accepted_operation(tmp_path, monkeypatch) -> None:
    store = RuntimeStateStore(tmp_path / "state")
    backend = NebiusSDKRouteBackend(cloud_client())
    context = _context(operation_id="route-op")
    mutation = RouteMutation(
        kind=RouteMutationKind.CREATE,
        prefix="10.20.0.0/16",
        route_kind=ManagedRouteKind.STATIC,
        allocation_id="shared-allocation",
        cluster_id="cluster-a",
        route_target=_target(),
    )
    backend.set_reconciliation_operation_id(context.operation_id)
    store.save_pending_mutation(mutation, context)
    initial = store.load_pending_mutation()
    assert initial is not None
    store.checkpoint_pending_mutation(
        initial,
        phase=RouteMutationPhase.CREATE_ACCEPTED,
        rollback=None,
        accepted_operation=AcceptedRouteOperation(
            action_operation_id="different-action-operation",
            action="create",
            cloud_operation_id="cloud-operation-a",
        ),
    )
    backend.set_mutation_checkpoint(store)
    monkeypatch.setattr("nebius.api.nebius.vpc.v1.RouteServiceClient", lambda _sdk: object())
    monkeypatch.setattr(backend, "_observe_desired_route", lambda _mutation: None)

    with pytest.raises(RuntimeError, match="different accepted"):
        backend.apply_mutation(mutation)


def test_sdk_route_legacy_replace_fails_closed_when_both_outcomes_are_absent(
    monkeypatch,
) -> None:
    backend = NebiusSDKRouteBackend(cloud_client())
    mutation = RouteMutation(
        kind=RouteMutationKind.REPLACE,
        prefix="10.20.0.0/16",
        route_kind=ManagedRouteKind.STATIC,
        allocation_id="shared-allocation",
        cluster_id="cluster-a",
        route_target=_target(),
        route_id="route-old",
    )
    monkeypatch.setattr(backend, "_raw_routes", lambda _route_table_id: ())
    monkeypatch.setattr(backend, "_observe_desired_route", lambda _mutation: None)

    with pytest.raises(RuntimeError, match="lost both original and desired"):
        backend.apply_mutation(mutation)


def test_sdk_route_restart_advances_accepted_delete_from_observed_absence(
    tmp_path,
    monkeypatch,
) -> None:
    store = RuntimeStateStore(tmp_path / "state")
    backend = NebiusSDKRouteBackend(cloud_client())
    context = _context(operation_id="route-op")
    rollback = RouteRollbackSnapshot(
        route_id="route-old",
        resource_version="11",
        name="customer-route",
        labels=(),
        description="",
        prefix="10.20.0.0/16",
        allocation_id="old-allocation",
        route_target=_target(),
    )
    mutation = RouteMutation(
        kind=RouteMutationKind.REPLACE,
        prefix="10.20.0.0/16",
        route_kind=ManagedRouteKind.STATIC,
        allocation_id="shared-allocation",
        cluster_id="cluster-a",
        route_target=_target(),
        route_id="route-old",
        rollback=rollback,
    )
    backend.set_reconciliation_operation_id(context.operation_id)
    store.save_pending_mutation(mutation, context)
    initial = store.load_pending_mutation()
    assert initial is not None
    store.checkpoint_pending_mutation(
        initial,
        phase=RouteMutationPhase.DELETE_ACCEPTED,
        rollback=rollback,
        accepted_operation=AcceptedRouteOperation(
            backend._action_operation_id("delete", mutation.operation_id),
            "delete",
            "cloud-delete-operation",
        ),
    )
    backend.set_mutation_checkpoint(store)

    class Operation:
        id = "cloud-create-operation"

        def sync_wait(self, **_kwargs) -> None:
            return None

        def done(self) -> bool:
            return True

        def successful(self) -> bool:
            return True

    def forbidden_lookup(*_args, **_kwargs):
        raise AssertionError("observed delete completion must not be polled again")

    client = SimpleNamespace(
        create=lambda *_a, **_k: SimpleNamespace(wait=Operation),
        operation_service=lambda: SimpleNamespace(get=forbidden_lookup),
    )
    monkeypatch.setattr("nebius.api.nebius.vpc.v1.RouteServiceClient", lambda _sdk: client)
    monkeypatch.setattr(backend, "_raw_routes", lambda _route_table_id: ())
    observations = iter((None, "route-created"))
    monkeypatch.setattr(
        backend,
        "_observe_desired_route",
        lambda _mutation: next(observations),
    )

    assert backend.apply_mutation(mutation) == "route-created"
    pending = store.load_pending_mutation()
    assert pending is not None
    assert pending.phase is RouteMutationPhase.DESIRED_PRESENT
    assert pending.accepted_operation is None


def test_sdk_route_restart_resumes_accepted_restore_without_creating_desired_route(
    tmp_path,
    monkeypatch,
) -> None:
    store = RuntimeStateStore(tmp_path / "state")
    backend = NebiusSDKRouteBackend(cloud_client())
    context = _context(operation_id="route-op")
    rollback = RouteRollbackSnapshot(
        route_id="route-old",
        resource_version="11",
        name="customer-route",
        labels=(("owner", "customer"),),
        description="customer description",
        prefix="10.20.0.0/16",
        allocation_id="old-allocation",
        route_target=_target(),
    )
    mutation = RouteMutation(
        kind=RouteMutationKind.REPLACE,
        prefix="10.20.0.0/16",
        route_kind=ManagedRouteKind.STATIC,
        allocation_id="shared-allocation",
        cluster_id="cluster-a",
        route_target=_target(),
        route_id="route-old",
        rollback=rollback,
    )
    backend.set_reconciliation_operation_id(context.operation_id)
    store.save_pending_mutation(mutation, context)
    initial = store.load_pending_mutation()
    assert initial is not None
    store.checkpoint_pending_mutation(
        initial,
        phase=RouteMutationPhase.RESTORE_ACCEPTED,
        rollback=rollback,
        accepted_operation=AcceptedRouteOperation(
            backend._action_operation_id("restore", mutation.operation_id),
            "restore",
            "cloud-restore-operation",
        ),
    )
    backend.set_mutation_checkpoint(store)

    class Operation:
        id = "cloud-restore-operation"

        def sync_wait(self, **_kwargs) -> None:
            return None

        def done(self) -> bool:
            return True

        def successful(self) -> bool:
            return True

    class Client:
        def create(self, *_args, **_kwargs):
            raise AssertionError("an accepted rollback must not be resubmitted")

        def operation_service(self):
            return SimpleNamespace(get=lambda *_a, **_k: SimpleNamespace(wait=Operation))

    monkeypatch.setattr("nebius.api.nebius.vpc.v1.RouteServiceClient", lambda _sdk: Client())
    monkeypatch.setattr(backend, "_observe_rollback_route", lambda _rollback: "restored-route")

    with pytest.raises(RouteReplacementCompensated):
        backend.apply_mutation(mutation)

    pending = store.load_pending_mutation()
    assert pending is not None
    assert pending.phase is RouteMutationPhase.RESTORED
    assert pending.accepted_operation is None


def test_sdk_route_rollback_observation_requires_exact_metadata(monkeypatch) -> None:
    backend = NebiusSDKRouteBackend(cloud_client())
    rollback = RouteRollbackSnapshot(
        route_id="route-old",
        resource_version="11",
        name="customer-route",
        labels=(("owner", "customer"),),
        description="customer description",
        prefix="10.20.0.0/16",
        allocation_id="old-allocation",
        route_target=_target(),
    )
    changed = observed.route_message(
        id="restored-route",
        parent_id="route-table-a",
        name=rollback.name,
        labels={"owner": "different"},
        description=rollback.description,
        destination=rollback.prefix,
        allocation_id=rollback.allocation_id,
        state=None,
    )
    monkeypatch.setattr(backend, "_raw_routes", lambda _route_table_id, **_kw: _raw(changed))

    with pytest.raises(RuntimeError, match="conflicting outcome"):
        backend._observe_rollback_route(rollback)


def test_sdk_route_create_uses_canonical_bounded_request_kwargs(monkeypatch) -> None:
    backend = NebiusSDKRouteBackend(cloud_client())
    backend.set_reconciliation_operation_id("route-op")
    mutation = RouteMutation(
        kind=RouteMutationKind.CREATE,
        prefix="10.20.0.0/16",
        route_kind=ManagedRouteKind.STATIC,
        allocation_id="shared-allocation",
        cluster_id="cluster-a",
        route_target=_target(),
    )
    observed: dict[str, object] = {}

    class Request:
        def wait(self):
            return SimpleNamespace(id="cloud-operation-a")

    class Client:
        def create(self, request, **kwargs):
            observed["request"] = request
            observed["kwargs"] = kwargs
            return Request()

    monkeypatch.setattr("nebius.api.nebius.vpc.v1.RouteServiceClient", lambda _sdk: Client())

    operation, accepted = backend._create_operation(mutation)

    action_id = backend._action_operation_id("create", mutation.operation_id)
    assert operation.id == "cloud-operation-a"
    assert accepted is None
    assert observed["kwargs"] == vm_ha_request_kwargs(action_id)


def test_committed_static_manifest_rejects_digest_mismatch() -> None:
    with pytest.raises(ValueError, match="digest mismatch"):
        LogicalStaticRouteManifest.from_committed_json("[]", expected_digest="wrong")


def test_non_owner_never_plans_route_mutations() -> None:
    state = RouteTransitionState(takeover_started_at=10)
    plan = _reconciler().plan(
        ownership=_owner(node_id="node-a"),
        static_manifest=_static_manifest("10.10.0.0/16"),
        bgp=_bgp(),
        existing_routes=(),
        state=state,
        now=20,
    )

    assert not plan.authorized
    assert plan.mutations == ()
    assert plan.next_state is state


@pytest.mark.parametrize("ownership_epoch", ["", "0", "-1", "local-hash"])
def test_route_ownership_rejects_non_compute_epoch(ownership_epoch: str) -> None:
    with pytest.raises(ValueError, match="Compute resource revision"):
        replace(_owner(), ownership_epoch=ownership_epoch)


def test_non_owner_cannot_execute_even_a_forged_authorized_plan(tmp_path) -> None:
    plan = _reconciler().plan(
        ownership=_owner(node_id="node-a"),
        static_manifest=_static_manifest("10.10.0.0/16"),
        bgp=_bgp(required=(), learned=(), usable=()),
        existing_routes=(),
        state=RouteTransitionState(takeover_started_at=0),
        now=10,
    )
    calls: list[str] = []
    result = execute_route_plan(
        plan,
        lambda mutation: calls.append(mutation.operation_id),
        context=_context(),
        reobserve_ownership=_owner,
        reobserve_plan=lambda: plan,
        persist_receipt=AtomicGenerationStore(tmp_path / "ha").save_route_reconciliation_receipt,
        observe_receipt=lambda: None,
    )
    assert result.committed_state is None
    assert calls == []


def test_ambiguous_owner_observation_fails_before_route_mutation(tmp_path) -> None:
    plan = _reconciler().plan(
        ownership=_owner(),
        static_manifest=_static_manifest("10.10.0.0/16"),
        bgp=_bgp(required=(), learned=(), usable=()),
        existing_routes=(),
        state=RouteTransitionState(takeover_started_at=0),
        now=10,
    )
    calls: list[str] = []

    def ambiguous_owner() -> VerifiedAllocationOwnership:
        raise AmbiguousHACloudError("ambiguous owner")

    with pytest.raises(AmbiguousHACloudError, match="ambiguous owner"):
        RouteManager.execute_vm_ha_route_plan(
            plan,
            context=_context(),
            apply_mutation=lambda mutation: calls.append(mutation.operation_id),
            reobserve_ownership=ambiguous_owner,
            reobserve_plan=lambda: plan,
            receipt_store=AtomicGenerationStore(tmp_path / "ha"),
        )

    assert calls == []


def test_owner_reconciles_static_and_local_frr_routes_to_shared_allocation() -> None:
    plan = _reconciler().plan(
        ownership=_owner(),
        static_manifest=_static_manifest("10.10.0.0/16"),
        bgp=_bgp(),
        existing_routes=(),
        state=RouteTransitionState(takeover_started_at=10),
        now=20,
    )

    assert {(item.kind, item.prefix, item.route_kind) for item in plan.mutations} == {
        (RouteMutationKind.CREATE, "10.10.0.0/16", ManagedRouteKind.STATIC),
        (RouteMutationKind.CREATE, "10.20.0.0/16", ManagedRouteKind.BGP),
    }
    assert {item.allocation_id for item in plan.mutations} == {"shared-allocation"}


def test_multi_table_desire_and_foreign_conflict_are_target_aware() -> None:
    targets = (_target("a"), _target("b"))
    reconciler = VMHARouteReconciler(
        cluster_id="cluster-a",
        node_id="node-b",
        takeover_hold_down_seconds=30,
        withdrawal_stability_observations=2,
        route_targets=targets,
    )
    arguments = dict(
        ownership=_owner(),
        static_manifest=_static_manifest("10.10.0.0/16"),
        bgp=_bgp(required=(), learned=(), usable=()),
        state=RouteTransitionState(takeover_started_at=0),
        now=100,
    )
    plan = reconciler.plan(existing_routes=(), **arguments)
    assert [(item.route_target.route_table_id, item.prefix) for item in plan.mutations] == [
        ("route-table-a", "10.10.0.0/16"),
        ("route-table-b", "10.10.0.0/16"),
    ]
    foreign = RouteOccupancySnapshot(
        route_id="foreign-b",
        prefix="10.10.0.0/16",
        next_hop="allocation:foreign",
        route_target=targets[1],
    )
    blocked = reconciler.plan(existing_routes=(foreign,), **arguments)
    assert blocked.mutations == ()
    assert blocked.blocked_reasons == ("foreign-route-conflict:route-table-b:10.10.0.0/16",)
    undeclared = replace(foreign, route_target=_target("c"))
    target_drift = reconciler.plan(existing_routes=(undeclared,), **arguments)
    assert target_drift.mutations == ()
    assert target_drift.blocked_reasons == ("undeclared-route-target:route-table-c",)


def test_takeover_preserves_existing_bgp_route_but_allows_new_local_route() -> None:
    plan = _reconciler(hold_down=60).plan(
        ownership=_owner(),
        static_manifest=_static_manifest(),
        bgp=_bgp(learned=("10.21.0.0/16",), usable=("10.21.0.0/16",), required=()),
        existing_routes=(_route("10.20.0.0/16", kind=ManagedRouteKind.BGP),),
        state=RouteTransitionState(takeover_started_at=100),
        now=120,
    )

    assert plan.held_bgp_prefixes == {"10.20.0.0/16"}
    assert [(item.kind, item.prefix) for item in plan.mutations] == [
        (RouteMutationKind.CREATE, "10.21.0.0/16")
    ]


def test_bgp_withdrawal_requires_bounded_stable_absence_observations() -> None:
    reconciler = _reconciler(hold_down=10, observations=2)
    existing = (_route("10.20.0.0/16", kind=ManagedRouteKind.BGP),)
    first = reconciler.plan(
        ownership=_owner(),
        static_manifest=_static_manifest(),
        bgp=_bgp(learned=(), usable=(), required=()),
        existing_routes=existing,
        state=RouteTransitionState(takeover_started_at=100),
        now=111,
    )

    assert first.mutations == ()
    assert first.held_bgp_prefixes == {"10.20.0.0/16"}
    assert first.next_state.absence_counts() == {"10.20.0.0/16": 1}

    second = reconciler.plan(
        ownership=_owner(),
        static_manifest=_static_manifest(),
        bgp=_bgp(learned=(), usable=(), required=()),
        existing_routes=existing,
        state=first.next_state,
        now=112,
    )

    assert [(item.kind, item.prefix) for item in second.mutations] == [
        (RouteMutationKind.DELETE, "10.20.0.0/16")
    ]


def test_route_reappearance_resets_withdrawal_stability() -> None:
    existing = (_route("10.20.0.0/16", kind=ManagedRouteKind.BGP),)
    plan = _reconciler(hold_down=0).plan(
        ownership=_owner(),
        static_manifest=_static_manifest(),
        bgp=_bgp(),
        existing_routes=existing,
        state=RouteTransitionState(
            takeover_started_at=100,
            absent_bgp_observations=(("10.20.0.0/16", 1),),
        ),
        now=110,
    )

    assert plan.mutations == ()
    assert plan.next_state.absence_counts() == {}


def test_bgp_readiness_requires_sessions_policy_prefixes_and_xfrm() -> None:
    readiness = BGPRouteReadiness.normalize(
        configured_sessions=("peer-a", "peer-b"),
        established_sessions=("peer-a",),
        required_prefixes=("10.20.0.0/16", "10.21.0.0/16"),
        optional_prefixes=("10.22.0.0/16",),
        learned_prefixes=("10.20.0.0/16", "10.22.0.0/16"),
        usable_xfrm_prefixes=("10.22.0.0/16",),
        observed_import_policy_digest="stale",
        committed_import_policy_digest="current",
    )

    assert not readiness.promotion_ready
    assert readiness.blocked_reasons == (
        "bgp-import-policy-mismatch",
        "required-bgp-prefixes-not-learned",
        "required-bgp-prefixes-lack-usable-xfrm-next-hop",
    )
    assert readiness.missing_optional_prefixes == {"10.22.0.0/16"}


def test_bgp_readiness_accepts_redundant_peer_loss_with_complete_prefix_coverage() -> None:
    readiness = BGPRouteReadiness.normalize(
        configured_sessions=("peer-a", "peer-b"),
        established_sessions=("peer-a",),
        required_prefixes=("10.20.0.0/16",),
        learned_prefixes=("10.20.0.0/16",),
        usable_xfrm_prefixes=("10.20.0.0/16",),
        observed_import_policy_digest="current",
        committed_import_policy_digest="current",
    )

    assert readiness.promotion_ready
    assert readiness.eligible_prefixes == {"10.20.0.0/16"}


def test_stale_import_policy_cannot_make_learned_route_eligible() -> None:
    readiness = _bgp(observed_policy="stale-policy")

    assert readiness.eligible_prefixes == frozenset()


def test_empty_import_policy_digests_are_not_promotion_ready() -> None:
    readiness = BGPRouteReadiness.normalize(
        configured_sessions=("peer-a",),
        established_sessions=("peer-a",),
        required_prefixes=(),
        learned_prefixes=("10.20.0.0/16",),
        usable_xfrm_prefixes=("10.20.0.0/16",),
        observed_import_policy_digest="",
        committed_import_policy_digest="",
    )

    assert not readiness.promotion_ready
    assert readiness.eligible_prefixes == frozenset()


@pytest.mark.parametrize(
    "state",
    [
        RouteTransitionState(takeover_started_at=float("nan")),
        RouteTransitionState(
            takeover_started_at=0,
            absent_bgp_observations=(("10.20.0.0/16", -1),),
        ),
    ],
)
def test_invalid_transition_state_fails_closed(state: RouteTransitionState) -> None:
    with pytest.raises(ValueError):
        _reconciler().plan(
            ownership=_owner(),
            static_manifest=_static_manifest(),
            bgp=_bgp(required=(), learned=(), usable=()),
            existing_routes=(_route("10.20.0.0/16", kind=ManagedRouteKind.BGP),),
            state=state,
            now=100,
        )


def test_non_finite_observation_time_fails_closed() -> None:
    with pytest.raises(ValueError):
        _reconciler().plan(
            ownership=_owner(),
            static_manifest=_static_manifest(),
            bgp=_bgp(required=(), learned=(), usable=()),
            existing_routes=(_route("10.20.0.0/16", kind=ManagedRouteKind.BGP),),
            state=RouteTransitionState(takeover_started_at=0),
            now=float("nan"),
        )


def test_non_finite_takeover_hold_down_is_rejected() -> None:
    with pytest.raises(ValueError):
        _reconciler(hold_down=float("nan"))


def test_duplicate_owned_route_is_deleted_after_one_exact_route_is_retained() -> None:
    exact = _route(
        "10.10.0.0/16",
        kind=ManagedRouteKind.STATIC,
        route_id="route-exact",
    )
    duplicate = _route(
        "10.10.0.0/16",
        kind=ManagedRouteKind.STATIC,
        route_id="route-duplicate",
    )
    plan = _reconciler().plan(
        ownership=_owner(),
        static_manifest=_static_manifest("10.10.0.0/16"),
        bgp=_bgp(required=(), learned=(), usable=()),
        existing_routes=(exact, duplicate),
        state=RouteTransitionState(takeover_started_at=0),
        now=100,
    )

    assert [(item.kind, item.route_id) for item in plan.mutations] == [
        (RouteMutationKind.DELETE, "route-duplicate")
    ]


def test_explicit_route_ownership_blocks_name_based_takeover_and_foreign_conflict() -> None:
    foreign = _route(
        "10.10.0.0/16",
        kind=ManagedRouteKind.STATIC,
        route_id="vpngw-name-is-not-authority",
        cluster_id="other-cluster",
    )
    plan = _reconciler().plan(
        ownership=_owner(),
        static_manifest=_static_manifest("10.10.0.0/16"),
        bgp=_bgp(required=(), learned=(), usable=()),
        existing_routes=(foreign,),
        state=RouteTransitionState(takeover_started_at=0),
        now=100,
    )

    assert plan.mutations == ()
    assert plan.blocked_reasons == ("foreign-route-conflict:route-table-a:10.10.0.0/16",)


def test_unledgered_occupied_prefix_flows_from_route_manager_to_conflict_plan() -> None:
    route_manager = RouteManager(project_id="project-test")
    foreign = observed.route(
        id="route-foreign",
        parent_id="route-table-a",
        name="unmanaged",
        destination="10.10.0.0/16",
        allocation_id="foreign-allocation",
        state=None,
    )

    snapshots = route_manager._vm_ha_route_snapshots(
        (foreign,), ownership_by_route_id={}, route_target=_target()
    )
    plan = _reconciler().plan(
        ownership=_owner(),
        static_manifest=_static_manifest("10.10.0.0/16", "10.11.0.0/16"),
        bgp=_bgp(required=(), learned=(), usable=()),
        existing_routes=snapshots,
        state=RouteTransitionState(takeover_started_at=0),
        now=100,
    )

    assert plan.mutations == ()
    assert plan.blocked_reasons == ("foreign-route-conflict:route-table-a:10.10.0.0/16",)


@pytest.mark.parametrize(
    "next_hop",
    [
        # A generated NextHop is a oneof; only the observation can hold both.
        RouteNextHop(allocation_id="foreign-allocation", default_egress_gateway=True),
        observed.route(allocation_id="").next_hop,
    ],
    ids=["ambiguous", "empty-allocation"],
)
def test_vm_ha_route_observation_rejects_ambiguous_or_missing_next_hop(
    next_hop: RouteNextHop,
) -> None:
    route = replace(
        observed.route(
            id="route-foreign",
            parent_id="route-table-a",
            name="unmanaged",
            destination="10.10.0.0/16",
            state=None,
        ),
        next_hop=next_hop,
    )

    with pytest.raises(ValueError, match="next hop"):
        RouteManager(project_id="project-test")._vm_ha_route_snapshots(
            (route,), ownership_by_route_id={}, route_target=_target()
        )


def test_existing_route_with_old_allocation_is_replaced_with_shared_allocation() -> None:
    plan = _reconciler().plan(
        ownership=_owner(),
        static_manifest=_static_manifest("10.10.0.0/16"),
        bgp=_bgp(required=(), learned=(), usable=()),
        existing_routes=(
            _route(
                "10.10.0.0/16",
                kind=ManagedRouteKind.STATIC,
                allocation_id="old-node-allocation",
                route_id="route-a",
            ),
        ),
        state=RouteTransitionState(takeover_started_at=0),
        now=100,
    )

    assert len(plan.mutations) == 1
    assert plan.mutations[0].kind is RouteMutationKind.REPLACE
    assert plan.mutations[0].route_id == "route-a"
    assert plan.mutations[0].allocation_id == "shared-allocation"


def test_partial_failure_does_not_commit_observation_state_and_retry_is_idempotent(
    tmp_path,
) -> None:
    plan = _reconciler().plan(
        ownership=_owner(),
        static_manifest=_static_manifest("10.10.0.0/16", "10.11.0.0/16"),
        bgp=_bgp(required=(), learned=(), usable=()),
        existing_routes=(),
        state=RouteTransitionState(takeover_started_at=0),
        now=100,
    )
    calls: list[str] = []

    def fail_second(mutation) -> None:
        calls.append(mutation.operation_id)
        if len(calls) == 2:
            raise RuntimeError("injected")

    store = AtomicGenerationStore(tmp_path / "ha")
    result = execute_route_plan(
        plan,
        fail_second,
        context=_context(),
        reobserve_ownership=_owner,
        reobserve_plan=lambda: plan,
        persist_receipt=store.save_route_reconciliation_receipt,
        observe_receipt=store.load_route_reconciliation_receipt,
    )

    assert len(result.applied) == 1
    assert result.failed == plan.mutations[1]
    assert result.remaining == plan.mutations[1:]
    assert result.committed_state is None

    installed = {
        mutation.prefix: _route(
            mutation.prefix,
            kind=mutation.route_kind,
            route_id=f"installed-{mutation.prefix}",
        )
        for mutation in result.applied
    }
    retry = _reconciler().plan(
        ownership=_owner(),
        static_manifest=_static_manifest("10.10.0.0/16", "10.11.0.0/16"),
        bgp=_bgp(required=(), learned=(), usable=()),
        existing_routes=installed.values(),
        state=RouteTransitionState(takeover_started_at=0),
        now=100,
    )

    assert [item.prefix for item in retry.mutations] == [result.failed.prefix]
    assert (
        execute_route_plan(
            retry,
            lambda mutation: None,
            context=_context(),
            reobserve_ownership=_owner,
            reobserve_plan=_observations(retry, replace(retry, mutations=())),
            persist_receipt=store.save_route_reconciliation_receipt,
            observe_receipt=store.load_route_reconciliation_receipt,
        ).committed_state
        == retry.next_state
    )


def test_ownership_epoch_change_mid_plan_stops_before_next_mutation(tmp_path) -> None:
    plan = _reconciler().plan(
        ownership=_owner(),
        static_manifest=_static_manifest("10.10.0.0/16", "10.11.0.0/16"),
        bgp=_bgp(required=(), learned=(), usable=()),
        existing_routes=(),
        state=RouteTransitionState(takeover_started_at=0),
        now=100,
    )
    owners = deque((_owner(), _owner(), replace(_owner(), ownership_epoch="8")))
    calls: list[str] = []
    store = AtomicGenerationStore(tmp_path / "ha")

    result = execute_route_plan(
        plan,
        lambda mutation: calls.append(mutation.operation_id),
        context=_context(),
        reobserve_ownership=lambda: owners.popleft(),
        reobserve_plan=lambda: plan,
        persist_receipt=store.save_route_reconciliation_receipt,
        observe_receipt=store.load_route_reconciliation_receipt,
    )

    assert result.applied == plan.mutations[:1]
    assert result.failed == plan.mutations[1]
    assert result.remaining == plan.mutations[1:]
    assert result.receipt is None
    assert len(calls) == 1


def test_route_receipt_is_exact_operation_bound_and_restart_durable(tmp_path) -> None:
    plan = _reconciler().plan(
        ownership=_owner(),
        static_manifest=_static_manifest("10.10.0.0/16"),
        bgp=_bgp(required=(), learned=(), usable=()),
        existing_routes=(),
        state=RouteTransitionState(takeover_started_at=0),
        now=100,
    )
    store = AtomicGenerationStore(tmp_path / "ha")
    calls: list[str] = []
    first = RouteManager.execute_vm_ha_route_plan(
        plan,
        context=_context(),
        apply_mutation=lambda mutation: calls.append(mutation.operation_id),
        reobserve_ownership=_owner,
        reobserve_plan=_observations(plan, replace(plan, mutations=())),
        receipt_store=store,
    )

    assert first.receipt is not None
    assert first.receipt.context.operation_id == _context().operation_id
    assert len(calls) == 1
    replay = RouteManager.execute_vm_ha_route_plan(
        plan,
        context=_context(),
        apply_mutation=lambda mutation: calls.append(mutation.operation_id),
        reobserve_ownership=_owner,
        reobserve_plan=lambda: replace(plan, mutations=()),
        receipt_store=AtomicGenerationStore(store.root),
    )
    assert replay.receipt == first.receipt
    assert len(calls) == 1

    foreign_current = replace(
        plan,
        blocked_reasons=("foreign-route-conflict:10.10.0.0/16",),
        mutations=(),
    )
    with pytest.raises(RuntimeError, match="does not satisfy"):
        RouteManager.execute_vm_ha_route_plan(
            plan,
            context=_context(),
            apply_mutation=lambda mutation: calls.append(mutation.operation_id),
            reobserve_ownership=_owner,
            reobserve_plan=lambda: foreign_current,
            receipt_store=store,
        )
    assert len(calls) == 1

    settled_plan = replace(plan, mutations=())
    changed_operation = RouteManager.execute_vm_ha_route_plan(
        settled_plan,
        context=_context(operation_id="boot-a:8:reconcile-routes:node-b"),
        apply_mutation=lambda mutation: calls.append(mutation.operation_id),
        reobserve_ownership=_owner,
        reobserve_plan=_observations(settled_plan, settled_plan),
        receipt_store=store,
    )
    assert changed_operation.receipt != first.receipt
    assert len(calls) == 1


def test_route_receipt_store_rejects_fields_outside_secret_free_contract(tmp_path) -> None:
    store = AtomicGenerationStore(tmp_path / "ha")
    context = {**_context().to_dict(), "unexpected": "not-persisted"}

    with pytest.raises(StateValidationError, match="context has an invalid shape"):
        store.save_route_reconciliation_receipt(
            {
                "schema": "nebius-vpngw/vm-ha-route-reconciliation-receipt-v1",
                "context": context,
                "plan_digest": "d" * 64,
            }
        )

    assert not store.route_receipt_path.exists()


def test_route_executor_rejects_stale_ownership_epoch_without_mutation(tmp_path) -> None:
    plan = _reconciler().plan(
        ownership=_owner(),
        static_manifest=_static_manifest("10.10.0.0/16"),
        bgp=_bgp(required=(), learned=(), usable=()),
        existing_routes=(),
        state=RouteTransitionState(takeover_started_at=0),
        now=100,
    )
    calls: list[str] = []
    result = RouteManager.execute_vm_ha_route_plan(
        plan,
        context=_context(ownership_epoch="8"),
        apply_mutation=lambda mutation: calls.append(mutation.operation_id),
        reobserve_ownership=_owner,
        reobserve_plan=lambda: plan,
        receipt_store=AtomicGenerationStore(tmp_path / "ha"),
    )
    assert result.committed_state is None
    assert result.receipt is None
    assert calls == []


def test_corrupt_route_receipt_fails_closed_before_mutation(tmp_path) -> None:
    store = AtomicGenerationStore(tmp_path / "ha")
    store.route_receipt_path.write_text("{truncated", encoding="utf-8")
    plan = _reconciler().plan(
        ownership=_owner(),
        static_manifest=_static_manifest("10.10.0.0/16"),
        bgp=_bgp(required=(), learned=(), usable=()),
        existing_routes=(),
        state=RouteTransitionState(takeover_started_at=0),
        now=100,
    )
    with pytest.raises(CorruptStateError, match="route reconciliation receipt"):
        RouteManager.execute_vm_ha_route_plan(
            plan,
            context=_context(),
            apply_mutation=lambda mutation: pytest.fail("must not mutate"),
            reobserve_ownership=_owner,
            reobserve_plan=lambda: plan,
            receipt_store=store,
        )


def test_generation_adapter_consumes_task_one_logical_manifest_shape() -> None:
    payload = '[{"connection":"site-a","remote_prefixes":["10.10.0.0/16"]}]'
    generation = SimpleNamespace(
        logical_manifests=SimpleNamespace(static_routes_json=payload),
        digests=SimpleNamespace(static_routes=hashlib.sha256(payload.encode()).hexdigest()),
    )

    manifest = LogicalStaticRouteManifest.from_generation(generation)

    assert manifest.prefixes == {"10.10.0.0/16"}


def test_shared_bgp_withdrawal_removes_only_unselected_route():
    prefix = "172.20.0.0/16"
    targets = (_target("a"), _target("b"))
    reconciler = VMHARouteReconciler(
        cluster_id="cluster-a",
        node_id="node-b",
        takeover_hold_down_seconds=0,
        withdrawal_stability_observations=2,
        route_targets=targets,
        enforced_by_subnet={"subnet-a": frozenset({prefix, "0.0.0.0/0"})},
        ordinary_shared=frozenset({prefix}),
    )
    common = dict(ownership=_owner(), static_manifest=_static_manifest(), now=100)
    initial = reconciler.plan(
        **common,
        bgp=_bgp(required=(), learned=(prefix,), usable=(prefix,)),
        existing_routes=(),
        state=RouteTransitionState(0),
    )
    assert {
        (m.route_target.workload_subnet_id, m.prefix, m.route_kind) for m in initial.mutations
    } == {
        ("subnet-a", prefix, ManagedRouteKind.ENFORCED),
        ("subnet-a", "0.0.0.0/0", ManagedRouteKind.ENFORCED),
        ("subnet-b", prefix, ManagedRouteKind.BGP),
    }
    existing = tuple(
        ManagedRouteSnapshot(
            str(i),
            m.prefix,
            m.allocation_id,
            ManagedRouteOwnership(m.cluster_id, m.route_kind, m.route_target),
        )
        for i, m in enumerate(initial.mutations)
    )
    absent = _bgp(required=(), learned=(), usable=())
    first = reconciler.plan(
        **common, bgp=absent, existing_routes=existing, state=RouteTransitionState(0)
    )
    assert not first.mutations
    second = reconciler.plan(**common, bgp=absent, existing_routes=existing, state=first.next_state)
    assert [(m.kind, m.route_target.workload_subnet_id, m.prefix) for m in second.mutations] == [
        (RouteMutationKind.DELETE, "subnet-b", prefix)
    ]
