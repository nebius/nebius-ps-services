"""Plain apply adopts covered-subnet drift behind explicit approval."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest
from test_vm_ha_lifecycle import _missing_standby_state
from tests.sdk_boundary import cloud_client

from nebius_vpngw.deploy.apply_diagnostics import PreparationBlocked
from nebius_vpngw.deploy.vm_ha_lifecycle import VMHALifecycleStatus, _validate_successor
from nebius_vpngw.deploy.vm_ha_prehost import (
    ADOPTION,
    RetainedRouteScopeChanged,
    _serialized_targets,
    route_scope_transition,
    validate_retained_route_scope,
    validate_route_scope_adoption_successor,
)
from nebius_vpngw.schema import VMHARouteTarget, VMHARuntimeBinding


def target(subnet: str) -> VMHARouteTarget:
    return VMHARouteTarget(
        project_id="project-1",
        network_id="network-1",
        workload_subnet_id=subnet,
        route_table_id=f"table-{subnet}",
    )


def active_state(subnets: tuple[str, ...]):
    base = _missing_standby_state(start_replacement=False)
    targets = tuple(target(subnet) for subnet in subnets)
    return replace(
        base,
        status=VMHALifecycleStatus.ACTIVE,
        allocation_id="allocation-1",
        route_targets=_serialized_targets(targets),
        route_runtime_id=VMHARuntimeBinding.derive_route_runtime_id(
            base.cluster_id, "allocation-1", targets
        ),
    )


def observation(subnets: tuple[str, ...], routes: list[dict] | None = None) -> dict:
    return {
        "route_targets": [target(subnet).model_dump(mode="json") for subnet in subnets],
        "routes": routes if routes is not None else [],
    }


class TestRouteScopeTransition:
    def test_unchanged_scope_returns_none(self):
        state = active_state(("subnet-a",))
        assert route_scope_transition(state, observation(("subnet-a",))) is None

    def test_added_subnet_builds_an_adoption_record(self):
        state = active_state(("subnet-a",))
        record = route_scope_transition(state, observation(("subnet-a", "subnet-b")))
        assert record is not None
        assert [json.loads(item)["workload_subnet_id"] for item in record["added"]] == ["subnet-b"]
        assert record["removed"] == []
        assert record["predecessor_sha256"] == state.record_sha256
        assert record["predecessor_route_runtime_id"] == state.route_runtime_id

    def test_clean_removal_is_adoptable(self):
        state = active_state(("subnet-a", "subnet-b"))
        record = route_scope_transition(state, observation(("subnet-a",)))
        assert record is not None
        assert [json.loads(item)["workload_subnet_id"] for item in record["removed"]] == [
            "subnet-b"
        ]

    @pytest.mark.parametrize(
        "marker",
        [
            {"allocation_id": "allocation-1"},
            {"authority_labels": {"nebius-vpngw-managed": "true"}},
        ],
    )
    def test_removal_with_lingering_managed_routes_is_refused(self, marker):
        state = active_state(("subnet-a", "subnet-b"))
        lingering = observation(
            ("subnet-a",),
            routes=[{"route_table_id": "table-subnet-b", "prefix": "10.1.0.0/24", **marker}],
        )
        with pytest.raises(RetainedRouteScopeChanged, match="remain in a route table"):
            route_scope_transition(state, lingering)

    def test_removal_with_only_foreign_routes_is_adoptable(self):
        # A customer-owned route (no authority labels, next hop not the shared
        # allocation) must not block retiring the table from the managed scope.
        state = active_state(("subnet-a", "subnet-b"))
        foreign = observation(
            ("subnet-a",),
            routes=[
                {
                    "route_table_id": "table-subnet-b",
                    "prefix": "10.9.0.0/24",
                    "allocation_id": "allocation-foreign",
                    "authority_labels": {},
                }
            ],
        )
        record = route_scope_transition(state, foreign)
        assert record is not None
        assert [json.loads(item)["workload_subnet_id"] for item in record["removed"]] == [
            "subnet-b"
        ]

    def test_removal_without_route_evidence_is_refused(self):
        state = active_state(("subnet-a", "subnet-b"))
        blind = {"route_targets": observation(("subnet-a",))["route_targets"]}
        with pytest.raises(RetainedRouteScopeChanged, match="observed routes are"):
            route_scope_transition(state, blind)


class TestApplyObservation:
    """Apply rereads the reviewed retained tables, proves the removal again, drops them."""

    @staticmethod
    def apply(state, observed: dict, adoption) -> dict:
        from types import SimpleNamespace

        from nebius_vpngw import cli

        reads: list[tuple[str, ...]] = []

        def observer(_spec, _prefixes, *, retained_route_tables=()):
            reads.append(tuple(retained_route_tables))
            return observed

        result = cli._vm_ha_apply_observation(
            observer,
            SimpleNamespace(gateway_group="group", gateway={"local_prefixes": []}),
            retained_route_tables=("table-subnet-b",),
            lifecycle_state=state,
            adoption=adoption,
            fallback={},
        )
        assert reads == [("table-subnet-b",)]
        return result

    def test_clean_removal_keeps_the_review_and_drops_the_retained_rows(self):
        state = active_state(("subnet-a", "subnet-b"))
        egress = {
            "route_table_id": "table-subnet-b",
            "prefix": "0.0.0.0/0",
            "allocation_id": "",
            "authority_labels": {},
        }
        reviewed = observation(("subnet-a",), routes=[egress])
        adoption = route_scope_transition(state, reviewed)
        assert adoption is not None

        assert self.apply(state, reviewed, adoption) == observation(("subnet-a",))

    @pytest.mark.parametrize(
        "marker",
        [
            {"allocation_id": "allocation-1"},
            {"authority_labels": {"nebius-vpngw-managed": "true"}},
        ],
    )
    def test_a_managed_route_written_after_review_refuses(self, marker):
        state = active_state(("subnet-a", "subnet-b"))
        adoption = route_scope_transition(state, observation(("subnet-a",)))
        lingering = observation(
            ("subnet-a",),
            routes=[{"route_table_id": "table-subnet-b", "prefix": "10.1.0.0/24", **marker}],
        )
        with pytest.raises(RetainedRouteScopeChanged, match="remain in a route table"):
            self.apply(state, lingering, adoption)

    def test_a_different_scope_at_apply_refuses(self):
        state = active_state(("subnet-a", "subnet-b"))
        adoption = route_scope_transition(state, observation(("subnet-a",)))
        with pytest.raises(PreparationBlocked, match="approval-state-changed"):
            self.apply(state, observation(("subnet-a", "subnet-c")), adoption)

    def test_without_an_adoption_only_retained_rows_are_dropped(self):
        state = active_state(("subnet-a",))
        own = {"route_table_id": "table-subnet-a", "prefix": "10.2.0.0/24"}
        stale = {"route_table_id": "table-subnet-b", "prefix": "10.3.0.0/24"}
        observed = observation(("subnet-a",), routes=[own, stale])

        assert self.apply(state, observed, None) == observation(("subnet-a",), routes=[own])


class TestValidateRetainedRouteScope:
    def test_matching_adoption_admits_the_exact_drift(self):
        state = active_state(("subnet-a",))
        drifted = observation(("subnet-a", "subnet-b"))
        adoption = route_scope_transition(state, drifted)
        validate_retained_route_scope(state, drifted, adoption=adoption)

    def test_foreign_adoption_keeps_the_typed_refusal(self):
        state = active_state(("subnet-a",))
        drifted = observation(("subnet-a", "subnet-b"))
        adoption = route_scope_transition(state, drifted)
        other_drift = observation(("subnet-a", "subnet-c"))
        with pytest.raises(RetainedRouteScopeChanged):
            validate_retained_route_scope(state, other_drift, adoption=adoption)

    def test_without_adoption_the_refusal_stands(self):
        state = active_state(("subnet-a",))
        with pytest.raises(RetainedRouteScopeChanged):
            validate_retained_route_scope(state, observation(("subnet-a", "subnet-b")))


def adoption_successor(previous, record, *, targets):
    serialized = _serialized_targets(tuple(target(name) for name in targets))
    runtime_id = VMHARuntimeBinding.derive_route_runtime_id(
        previous.cluster_id, previous.allocation_id, tuple(target(name) for name in targets)
    )
    transaction = replace(
        previous.transaction,
        operation_id="adoption-operation",
        revision=1,
        predecessor_sha256=previous.record_sha256,
        pending_effect=None,
        completed_effects=(),
        resource_bindings=tuple(
            sorted(
                {
                    **dict(previous.transaction.resource_bindings),
                    ADOPTION: json.dumps(record, sort_keys=True, separators=(",", ":")),
                }.items()
            )
        ),
    )
    return replace(
        previous,
        status=VMHALifecycleStatus.PROVISIONING,
        route_targets=serialized,
        route_runtime_id=runtime_id,
        transaction=transaction,
    )


class TestAdoptionSuccessor:
    def test_exact_adoption_successor_is_admitted(self):
        previous = active_state(("subnet-a",))
        record = route_scope_transition(previous, observation(("subnet-a", "subnet-b")))
        successor = adoption_successor(previous, record, targets=("subnet-a", "subnet-b"))
        assert validate_route_scope_adoption_successor(previous, successor) is True
        _validate_successor(previous, successor)

    def test_identity_change_without_adoption_record_is_refused(self):
        previous = active_state(("subnet-a",))
        record = route_scope_transition(previous, observation(("subnet-a", "subnet-b")))
        successor = adoption_successor(previous, record, targets=("subnet-a", "subnet-b"))
        stripped = replace(
            successor,
            transaction=replace(
                successor.transaction,
                resource_bindings=tuple(
                    item for item in successor.transaction.resource_bindings if item[0] != ADOPTION
                ),
            ),
        )
        with pytest.raises(ValueError, match="active identity changed"):
            _validate_successor(previous, stripped)

    def test_stale_predecessor_proof_is_refused(self):
        previous = active_state(("subnet-a",))
        record = route_scope_transition(previous, observation(("subnet-a", "subnet-b")))
        stale = {**record, "predecessor_sha256": "0" * 64}
        successor = adoption_successor(previous, stale, targets=("subnet-a", "subnet-b"))
        with pytest.raises(ValueError, match="adoption successor is invalid"):
            validate_route_scope_adoption_successor(previous, successor)

    def test_target_mismatch_is_refused(self):
        previous = active_state(("subnet-a",))
        record = route_scope_transition(previous, observation(("subnet-a", "subnet-b")))
        successor = adoption_successor(previous, record, targets=("subnet-a", "subnet-c"))
        with pytest.raises(ValueError, match="adoption successor is invalid"):
            validate_route_scope_adoption_successor(previous, successor)


class TestRetainedRouteObservation:
    """The approval observation must cover retained tables outside the scope.

    Without these rows the removal guard in route_scope_transition can never
    see a lingering managed route, so a local_prefixes shrink would silently
    orphan managed routes.
    """

    def test_retained_tables_outside_scope_are_observed(self):
        from types import SimpleNamespace

        from nebius_vpngw.deploy.vm_manager import _vm_ha_retained_route_rows

        backend = SimpleNamespace(_raw_routes=lambda table: [f"route-in-{table}"])
        rows = _vm_ha_retained_route_rows(
            backend,
            lambda route, table: {"route": route, "route_table_id": table},
            retained_route_tables=("table-b", "table-a"),
            observed_tables=("table-a",),
        )
        assert rows == [{"route": "route-in-table-b", "route_table_id": "table-b"}]

    def test_deleted_retained_table_has_nothing_to_linger(self):
        from types import SimpleNamespace

        from nebius.aio.service_error import RequestError

        from nebius_vpngw.deploy.vm_manager import _vm_ha_retained_route_rows

        def raw_routes(_table):
            raise RequestError(
                SimpleNamespace(
                    code=SimpleNamespace(name="NOT_FOUND"), message="gone", service_errors=[]
                )
            )

        assert (
            _vm_ha_retained_route_rows(
                SimpleNamespace(_raw_routes=raw_routes),
                lambda *_: {},
                retained_route_tables=("table-b",),
                observed_tables=(),
            )
            == []
        )

    def test_other_observation_errors_stay_fail_closed(self):
        from types import SimpleNamespace

        from nebius_vpngw.deploy.vm_manager import _vm_ha_retained_route_rows

        def raw_routes(_table):
            raise RuntimeError("unavailable")

        with pytest.raises(RuntimeError, match="unavailable"):
            _vm_ha_retained_route_rows(
                SimpleNamespace(_raw_routes=raw_routes),
                lambda *_: {},
                retained_route_tables=("table-b",),
                observed_tables=(),
            )

    @staticmethod
    def _listing_backend(monkeypatch, pages_by_table):
        """A real NebiusSDKRouteBackend over a fake SDK route service.

        Only the SDK's route client and list request are replaced, so listing
        errors reach _vm_ha_retained_route_rows the way production delivers
        them: wrapped by collect_nebius_pages in NebiusPaginationError, with
        the SDK error as the cause.
        """
        from types import SimpleNamespace

        from nebius.api.nebius.vpc import v1

        from nebius_vpngw.deploy import route_manager

        class Request:
            def __init__(self, **kwargs):
                self.__dict__.update(kwargs)

        class Client:
            def __init__(self, _sdk):
                pass

            def list(self, request, **_kwargs):
                def wait():
                    outcome = pages_by_table[request.parent_id][request.page_token]
                    if isinstance(outcome, BaseException):
                        raise outcome
                    return outcome

                return SimpleNamespace(wait=wait)

        monkeypatch.setattr(v1, "RouteServiceClient", Client)
        monkeypatch.setattr(v1, "ListRoutesRequest", Request)
        return route_manager.NebiusSDKRouteBackend(cloud_client())

    @staticmethod
    def _page(table, *route_ids, next_page_token=""):
        from types import SimpleNamespace

        from tests import observed

        return SimpleNamespace(
            items=[observed.route_message(id=route, parent_id=table) for route in route_ids],
            next_page_token=next_page_token,
        )

    @staticmethod
    def _sdk_error(code):
        from types import SimpleNamespace

        from nebius.aio.service_error import RequestError

        return RequestError(SimpleNamespace(code=code, message=code.name, service_errors=[]))

    @pytest.mark.parametrize("missing_on", ["first-page", "later-page"])
    def test_deleted_retained_table_is_skipped_through_the_real_listing(
        self, monkeypatch, missing_on
    ):
        from grpc import StatusCode

        from nebius_vpngw.deploy.vm_manager import _vm_ha_retained_route_rows

        gone = {"": self._sdk_error(StatusCode.NOT_FOUND)}
        if missing_on == "later-page":
            gone = {
                "": self._page("table-gone", "route-stale", next_page_token="next"),
                "next": self._sdk_error(StatusCode.NOT_FOUND),
            }
        backend = self._listing_backend(
            monkeypatch,
            {"table-gone": gone, "table-kept": {"": self._page("table-kept", "route-kept")}},
        )

        rows = _vm_ha_retained_route_rows(
            backend,
            lambda route, table: {"route": route.id, "route_table_id": table},
            retained_route_tables=("table-gone", "table-kept"),
            observed_tables=(),
        )

        assert rows == [{"route": "route-kept", "route_table_id": "table-kept"}]

    @pytest.mark.parametrize(
        "failure",
        ["permission-denied", "failed-precondition", "untyped-text", "untyped-code", "malformed"],
    )
    def test_other_listing_failures_stay_fail_closed_through_the_real_listing(
        self, monkeypatch, failure
    ):
        from types import SimpleNamespace

        from grpc import StatusCode

        from nebius_vpngw.deploy.vm_manager import _vm_ha_retained_route_rows
        from nebius_vpngw.nebius.pagination import NebiusPaginationError

        class UntypedRpcError(Exception):
            """Looks like NOT_FOUND but is not the SDK's typed RequestError."""

            def code(self):
                return StatusCode.NOT_FOUND

        outcome = {
            "permission-denied": self._sdk_error(StatusCode.PERMISSION_DENIED),
            "failed-precondition": self._sdk_error(StatusCode.FAILED_PRECONDITION),
            "untyped-text": RuntimeError("NOT_FOUND: route table"),
            "untyped-code": UntypedRpcError("route table"),
            "malformed": SimpleNamespace(next_page_token=""),
        }[failure]
        backend = self._listing_backend(monkeypatch, {"table-b": {"": outcome}})

        with pytest.raises(NebiusPaginationError):
            _vm_ha_retained_route_rows(
                backend,
                lambda *_: {},
                retained_route_tables=("table-b",),
                observed_tables=(),
            )


def test_destroyed_lifecycle_table_journal_is_history_not_authority(monkeypatch):
    from types import SimpleNamespace

    from nebius_vpngw.deploy import ha_enforced_inventory as inventory
    from nebius_vpngw.deploy.vm_ha_lifecycle import VMHALifecycleStatus

    saved = {
        "bindings": {"desired": {"vpcsubnet-old": ["10.1.0.0/24"]}},
        "transaction": {"phase": "complete", "plan": {}},
    }
    monkeypatch.setattr(
        inventory, "TableJournal", lambda *_a, **_k: SimpleNamespace(snapshot=lambda: saved)
    )
    import nebius_vpngw.deploy.ordinary_route_ownership as ordinary

    monkeypatch.setattr(
        ordinary, "RouteJournal", lambda *_a, **_k: SimpleNamespace(snapshot=lambda: None)
    )
    manifests = SimpleNamespace(static_routes_json="[]", bgp_policy_json="[]")
    spec = SimpleNamespace(
        name="gw",
        additional_workload_project_ids=(),
        vm_ha=SimpleNamespace(
            cluster_id="cluster",
            generation=SimpleNamespace(logical_manifests=manifests),
        ),
    )
    monkeypatch.setattr("nebius_vpngw.nebius.vpc.list_subnets_on", lambda *_a, **_k: ())
    import nebius_vpngw.deploy.vm_ha_routes as vm_ha_routes

    monkeypatch.setattr(
        vm_ha_routes,
        "LogicalStaticRouteManifest",
        SimpleNamespace(from_generation=lambda _g: SimpleNamespace(prefixes=frozenset())),
    )
    manager = SimpleNamespace(
        project_id="project-test",
        _vm_ha_journal=SimpleNamespace(
            state=SimpleNamespace(status=VMHALifecycleStatus.DESTROYED, transaction=None)
        ),
        _resolve_gateway_network=lambda *_a, **_k: (None, "network", "network"),
        _gateway_subnet_settings=lambda _spec: {"name": "gateway-subnet"},
    )
    # The destroyed gate must ignore the saved journal entirely. Plain VM-HA
    # still observes its tables (REQ-048), but the old enforced history
    # neither audits, nor demands its retained subnet, nor resumes.
    assert inventory.observe(
        manager, cloud_client(), spec, ["10.0.0.0/8"], allocation="vpcallocation-retained"
    ) == {"targets": (), "plan": None, "audit": None, "sources": {}}


def test_nebius_route_next_hop_admits_only_allocation_variants():
    # Provider invariant the managed-route markers rely on: a VPC route's next
    # hop is an allocation (or the default egress gateway), never a raw IP
    # address, so a route steering at the shared IP must carry the allocation
    # id. If an SDK upgrade adds a NextHop variant, revisit the managed-route
    # markers in route_scope_transition before adopting it.
    import re as _re

    from nebius.api.nebius.vpc.v1 import NextHop

    variants = {
        match.group(1)
        for name in vars(NextHop)
        if (match := _re.fullmatch(r"__OneOfClass_next_hop_(\w+?)__", name)) and match.group(1)
    }
    assert variants == {"allocation", "default_egress_gateway"}
