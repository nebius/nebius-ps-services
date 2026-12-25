from copy import deepcopy
from types import SimpleNamespace as NS

import pytest
from grpc import StatusCode
from nebius.aio.service_error import RequestError
from nebius.api.nebius.common import v1 as common
from nebius.api.nebius.vpc import v1 as vpc
from tests.sdk_boundary import cloud_client

from nebius_vpngw.deploy.ordinary_route_execute import execute
from nebius_vpngw.deploy.ordinary_route_ownership import RouteJournal, snapshot
from nebius_vpngw.deploy.ordinary_route_plan import inspect
from nebius_vpngw.deploy.ordinary_route_policy import Connection, Policy
from nebius_vpngw.nebius import observations
from nebius_vpngw.nebius.errors import SubmissionUncertain
from nebius_vpngw.nebius.mutations import clone_nebius_sdk_message


def listed_operations(operations, request):
    """The platform's completed operations on one resource, as ListOperations returns them."""
    rows = []
    for op in operations:
        if op.resource_id == request.resource_id:
            raw = common.Operation().__pb2_message__
            raw.id, raw.resource_id = op.id, op.resource_id
            raw.request.Pack(op.request.__pb2_message__)
            raw.status.code = 0
            rows.append(common.Operation(raw))
    return NS(wait=lambda: NS(operations=rows, next_page_token=""))


@pytest.fixture
def world(tmp_path, monkeypatch):
    state = NS(routes={}, operations={}, effects=[], lost=False, listed=[], replay_conflict=False)
    journal = RouteJournal("project", "gateway", root=tmp_path / "routes")
    policy = Policy(
        (Connection("peer", "bgp", 0, ("169.254.1.2",), ("192.168.0.0/16",), 10),), ("10.0.0.0/16",)
    )

    def mutate(request, **kwargs):
        key = dict(kwargs["metadata"])["x-idempotency-key"]
        if key in state.operations and state.replay_conflict:
            # As observed live: a same-key replay of a creation whose reply was
            # lost is answered ALREADY_EXISTS, not with the original operation.
            error = RequestError(NS(code=StatusCode.ALREADY_EXISTS))  # type: ignore[arg-type]
            return NS(wait=lambda: (_ for _ in ()).throw(error))
        if key not in state.operations:
            state.effects.append((type(request).__name__, key))
            if isinstance(request, vpc.CreateRouteRequest):
                assert not any(
                    r.spec.destination.cidr == request.spec.destination.cidr
                    for r in state.routes.values()
                )
                identifier = "route-" + str(len(state.effects))
                state.routes[identifier] = vpc.Route(
                    metadata=common.ResourceMetadata(
                        id=identifier,
                        parent_id=request.metadata.parent_id,
                        name=request.metadata.name,
                        labels=dict(request.metadata.labels),
                        resource_version=1,
                    ),
                    spec=clone_nebius_sdk_message(request.spec),
                )
            else:
                identifier = request.id
                state.routes.pop(identifier, None)
            state.operations[key] = NS(
                id="operation-" + str(len(state.effects)),
                resource_id=identifier,
                request=request,
                done=lambda: True,
                successful=lambda: True,
                sync_wait=lambda **kwargs: None,
            )

        def wait():
            if state.lost:
                state.lost = False
                raise TimeoutError("lost accepted response")
            return state.operations[key]

        return NS(wait=wait)

    def listed(request, **kwargs):
        state.listed.append(request.resource_id)
        return listed_operations(state.operations.values(), request)

    monkeypatch.setattr(
        vpc,
        "RouteServiceClient",
        lambda sdk: NS(
            create=mutate,
            delete=mutate,
            operation_service=lambda: NS(
                get=lambda request, **kwargs: NS(
                    wait=lambda: next(op for op in state.operations.values() if op.id == request.id)
                ),
                list=listed,
            ),
        ),
    )

    def observe():
        return {
            "infrastructure": {"table_ids": ["table"], "exact_hosts": "verified"},
            "allocations": {0: "allocation"},
            "routes": {
                "table": tuple(
                    observations.route(route, retain_source=True) for route in state.routes.values()
                )
            },
        }

    def plan(learned=("192.168.1.0/24",), *, intent=policy):
        observed = observe()
        return inspect(
            project="project",
            gateway="gateway",
            policy=intent,
            learned={"peer": learned} if intent.dynamic else {},
            allocations=observed["allocations"],
            active_tables=("table",),
            routes=observed["routes"],
            ownership=journal.inventory(),
            infrastructure=observed["infrastructure"],
        )

    return state, journal, policy, plan, observe


def external_route(destination="192.168.1.0/24", allocation="allocation"):
    return vpc.Route(
        metadata=common.ResourceMetadata(
            id="external", parent_id="table", name="vpngw-192.168.1.0-24", resource_version=3
        ),
        spec=vpc.RouteSpec(
            destination=vpc.DestinationMatch(cidr=destination),
            next_hop=vpc.NextHop(allocation=vpc.AllocationNextHop(id=allocation)),
        ),
    )


@pytest.mark.parametrize("learned", [(), ("0.0.0.0/0", "172.20.0.0/16")])
def test_enforced_routes_persist_selected_and_shared_ordinary_tracks_bgp(learned):
    policy = Policy(
        (Connection("peer", "bgp", 0, ("169.254.1.2",), ("0.0.0.0/0", "172.20.0.0/16"), 10),),
        ("10.0.0.0/16",),
        enforced=(
            {
                "connection": "peer",
                "source_subnets": ["10.0.1.0/24", "10.0.2.0/24"],
                "destinations": ["0.0.0.0/0", "172.20.0.0/16"],
            },
        ),
    )
    result = inspect(
        project="project",
        gateway="gateway",
        policy=policy,
        learned={"peer": learned},
        allocations={0: "allocation"},
        active_tables=("table-a", "table-b", "table-c"),
        routes={"table-a": (), "table-b": (), "table-c": ()},
        ownership={},
        infrastructure={
            "targets": [{"subnet_id": s, "table_id": "table-" + s} for s in ("a", "b", "c")],
            "enforced_sources": {"peer": ["a", "b"]},
        },
    )
    creates = [r["request"] for r in result["requests"].values()]
    assert {(r["metadata"]["parent_id"], r["spec"]["destination"]["cidr"]) for r in creates} == {
        (table, prefix)
        for table in ("table-a", "table-b")
        for prefix in ("0.0.0.0/0", "172.20.0.0/16")
    } | ({("table-c", "172.20.0.0/16")} if learned else set())


def test_existing_matching_legacy_route_satisfies_coverage_without_adoption(world):
    state, journal, _policy, plan, observe = world
    state.routes["external"] = external_route()
    approved = plan()
    assert not approved["requests"]
    assert next(iter(approved["coverage"].values()))["kind"] == "external"
    execute(cloud_client(), journal, approved, approval="a" * 64, observe=observe)
    assert state.effects == []
    assert not journal.root.exists()


def test_creation_second_apply_and_withdrawal_preserve_exact_owned_routes(world):
    state, journal, _policy, plan, observe = world
    approved = plan()
    execute(cloud_client(), journal, approved, approval="a" * 64, observe=observe)
    assert len(state.effects) == 1
    before = journal.path.read_bytes()
    for next_plan in (plan(), plan(()), approved):
        execute(cloud_client(), journal, next_plan, approval="a" * 64, observe=observe)
        assert journal.path.read_bytes() == before
    assert len(state.routes) == 1
    assert len(state.effects) == 1


def test_authoritative_retirement_removes_only_exact_owned_route(world):
    state, journal, _policy, plan, observe = world
    state.routes["external"] = external_route("172.16.0.0/24", "unrelated")
    execute(cloud_client(), journal, plan(), approval="a" * 64, observe=observe)
    other_before = snapshot(observations.route(state.routes["external"]))
    retired = plan(intent=Policy((), ("10.0.0.0/16",)))
    assert [request["type"] for request in retired["requests"].values()] == ["DeleteRouteRequest"]
    execute(cloud_client(), journal, retired, approval="b" * 64, observe=observe)
    assert journal.inventory() == {}
    assert list(state.routes) == ["external"]
    assert snapshot(observations.route(state.routes["external"])) == other_before


@pytest.mark.parametrize("destination", ["192.168.1.0/24", "192.168.1.0/25"])
def test_conflicting_foreign_exact_or_more_specific_routes_block_without_effects(
    world, destination
):
    state, _journal, _policy, plan, _observe = world
    state.routes["external"] = external_route(destination, "other")
    with pytest.raises(RuntimeError, match="conflict"):
        plan()
    assert not state.effects


@pytest.mark.parametrize(
    "boundary",
    ["intent", "accepted", "settled", "ownership", "verified", "complete", "lost-response"],
)
def test_every_creation_boundary_resumes_same_operation_and_records_exact_ownership(
    world, monkeypatch, boundary
):
    state, journal, _policy, plan, observe = world
    approved = plan()
    save = journal.save
    fired = False

    def interrupted_save():
        nonlocal fired
        save()
        transaction = journal.state["transaction"]
        operations = list(transaction["operations"].values())
        reached = bool(
            boundary in {"intent", "accepted", "settled"}
            and operations
            and operations[0]["status"] == boundary
            or boundary == "ownership"
            and journal.state["bindings"]
            or boundary == "verified"
            and transaction["verified"]
            or boundary == "complete"
            and transaction["phase"] == "complete"
        )
        if reached and not fired:
            fired = True
            raise RuntimeError("injected boundary")

    monkeypatch.setattr(journal, "save", interrupted_save)
    state.lost = boundary == "lost-response"
    with pytest.raises((RuntimeError, TimeoutError), match="injected|acknowledgement timed out"):
        execute(cloud_client(), journal, approved, approval="a" * 64, observe=observe)
    execute(cloud_client(), journal, approved, approval="a" * 64, observe=observe)
    assert len(state.effects) == 1
    assert set(journal.inventory()) == set(state.routes)
    before = journal.path.read_bytes()
    execute(cloud_client(), journal, approved, approval="a" * 64, observe=observe)
    assert journal.path.read_bytes() == before


def test_infrastructure_drift_after_approval_blocks_before_cloud_mutation(world):
    state, journal, _policy, plan, observe = world
    approved = plan()

    def changed():
        value = observe()
        value["infrastructure"]["exact_hosts"] = "different"
        return value

    with pytest.raises(RuntimeError, match="infrastructure"):
        execute(cloud_client(), journal, approved, approval="a" * 64, observe=changed)
    assert not state.effects


def test_rejected_creation_plan_expansion_never_borrows_pending_approval(world):
    _state, journal, _policy, plan, observe = world
    approved = plan()
    with journal:
        journal.begin(approved, approval="a" * 64)
    expanded = deepcopy(approved)
    expanded["policy"] = {"different": "intent"}
    with pytest.raises(RuntimeError, match="original approved"):
        execute(cloud_client(), journal, expanded, approval="a" * 64, observe=observe)


@pytest.mark.parametrize("failure", [False, True])
def test_summary_is_verified_before_working_specifics_are_retired(world, monkeypatch, failure):
    from dataclasses import replace

    state, journal, _policy, plan, observe = world
    specifics = Policy(
        (Connection("static", "static", 0, (), ("192.168.1.0/25", "192.168.1.128/25"), 2),),
        ("10.0.0.0/8",),
    )
    execute(cloud_client(), journal, plan(intent=specifics), approval="a" * 64, observe=observe)
    approved = plan(intent=replace(specifics, summarize=True))
    before = deepcopy(state.routes)
    if failure:
        service = vpc.RouteServiceClient(object())

        def reject(request, **kwargs):
            raise RuntimeError("summary quota exhausted")

        monkeypatch.setattr(
            vpc, "RouteServiceClient", lambda sdk: NS(create=reject, delete=service.delete)
        )
        with pytest.raises(SubmissionUncertain):
            execute(cloud_client(), journal, approved, approval="b" * 64, observe=observe)
        assert {
            key: snapshot(observations.route(route)) for key, route in state.routes.items()
        } == {key: snapshot(observations.route(route)) for key, route in before.items()}
        assert len(state.effects) == 2
    else:
        execute(cloud_client(), journal, approved, approval="b" * 64, observe=observe)
        assert [kind for kind, _ in state.effects] == [
            "CreateRouteRequest",
            "CreateRouteRequest",
            "CreateRouteRequest",
            "DeleteRouteRequest",
            "DeleteRouteRequest",
        ]
        assert {route.spec.destination.cidr for route in state.routes.values()} == {
            "192.168.1.0/24"
        }
        assert len(journal.inventory()) == 1


def test_runtime_withdrawal_needs_three_complete_samples_and_preserves_foreign(world):
    from nebius_vpngw.deploy.ordinary_route_policy import AbsenceObservations

    state, journal, policy, plan, observe = world
    execute(cloud_client(), journal, plan(), approval="a" * 64, observe=observe)
    state.routes["external"] = external_route("172.16.0.0/24", "unrelated")
    foreign = snapshot(observations.route(state.routes["external"]))
    evidence = AbsenceObservations()
    learned = {"peer": ()}
    for count in range(1, 4):
        absence = evidence.observe("boot/config", policy, learned, frozenset({"192.168.1.0/24"}))
        observed = observe()
        selected = inspect(
            project="project",
            gateway="gateway",
            policy=policy,
            learned=learned,
            allocations=observed["allocations"],
            active_tables=("table",),
            routes=observed["routes"],
            ownership=journal.inventory(),
            infrastructure=observed["infrastructure"],
            absence=absence,
        )
        assert bool(selected["requests"]) is (count == 3)
    assert {item["reason"] for item in selected["requests"].values()} == {"bgp-withdrawn"}
    execute(cloud_client(), journal, selected, approval="b" * 64, observe=observe)
    assert (
        list(state.routes) == ["external"]
        and snapshot(observations.route(state.routes["external"])) == foreign
    )
    assert journal.inventory() == {}


def test_unknown_or_changed_route_observations_restart_absence_window(world):
    from nebius_vpngw.deploy.ordinary_route_policy import AbsenceObservations

    _, _, policy, _, _ = world
    samples = AbsenceObservations()
    admitted = frozenset({"192.168.1.0/24"})
    for _ in range(2):
        assert not samples.observe("first", policy, {"peer": ()}, admitted).admits(
            policy, {"peer": ()}, next(iter(admitted))
        )
    with pytest.raises(RuntimeError, match="complete"):
        samples.observe("first", policy, {}, admitted)
    assert samples.observe("first", policy, {"peer": ()}, admitted).observations == 1
    assert samples.observe("second", policy, {"peer": ()}, admitted).observations == 1
    assert (
        samples.observe("second", policy, {"peer": ("192.168.2.0/24",)}, admitted).observations == 1
    )


def test_dynamic_summary_withdrawal_restores_static_coverage_before_retirement(world):
    from nebius_vpngw.deploy.ordinary_route_policy import AbsenceObservations

    state, journal, _, plan, observe = world
    policy = Policy(
        (
            Connection("peer", "bgp", 0, ("169.254.1.2",), ("192.168.1.128/25",), 10),
            Connection("static", "static", 0, (), ("192.168.1.0/25",), 1),
        ),
        ("10.0.0.0/8",),
        summarize=True,
    )
    execute(
        cloud_client(),
        journal,
        plan(intent=policy, learned=("192.168.1.128/25",)),
        approval="a" * 64,
        observe=observe,
    )
    assert {r.spec.destination.cidr for r in state.routes.values()} == {"192.168.1.0/24"}
    samples = AbsenceObservations()
    for count in range(1, 4):
        observed = observe()
        selected = inspect(
            project="project",
            gateway="gateway",
            policy=policy,
            learned={"peer": ()},
            allocations=observed["allocations"],
            active_tables=("table",),
            routes=observed["routes"],
            ownership=journal.inventory(),
            infrastructure=observed["infrastructure"],
            absence=samples.observe(
                "boot/config", policy, {"peer": ()}, frozenset({"192.168.1.0/24"})
            ),
        )
        assert any(r["type"] == "DeleteRouteRequest" for r in selected["requests"].values()) is (
            count == 3
        )
    execute(cloud_client(), journal, selected, approval="b" * 64, observe=observe)
    assert [kind for kind, _ in state.effects] == [
        "CreateRouteRequest",
        "CreateRouteRequest",
        "DeleteRouteRequest",
    ]
    assert {r.spec.destination.cidr for r in state.routes.values()} == {"192.168.1.0/25"}


@pytest.mark.parametrize("interruption", ["after-verified", "before-verified", "uncertain"])
def test_settled_route_prefix_retires_without_submitting_obsolete_remainder(
    world, monkeypatch, interruption
):
    from nebius_vpngw.apply_approval import digest
    from nebius_vpngw.deploy.apply_plan import CommandPlan, Effect
    from nebius_vpngw.deploy.ordinary_route_plan import intent

    state, journal, _policy, plan, observe = world
    approved = plan(("192.168.1.0/24", "192.168.2.0/24"))
    route_effect = Effect(
        "routes", "ordinary-routes", "apply", ("table",), digest(intent(approved)), "a" * 64, True
    )
    parent = CommandPlan("project", "gateway", "b" * 64, "c" * 64, (route_effect,))
    save = journal.save

    def interrupt():
        save()
        tx = journal.state["transaction"]
        if (
            interruption == "after-verified"
            and tx["verified"]
            or interruption == "before-verified"
            and journal.state["bindings"]
        ):
            raise OSError("injected route prefix interruption")

    monkeypatch.setattr(journal, "save", interrupt)
    state.lost = interruption == "uncertain"
    with pytest.raises((OSError, TimeoutError)):
        execute(cloud_client(), journal, approved, approval=parent.approval, observe=observe)
    monkeypatch.setattr(journal, "save", save)
    before = journal.snapshot()
    assert len(before["transaction"]["operations"]) == 1
    assert len(state.effects) == 1
    with journal:
        if interruption == "after-verified":
            journal.retire_settled(before, {"approval": parent.approval, "plan": parent.mapping()})
            assert journal.state["transaction"] is None
            assert journal.state["bindings"] == before["bindings"]
        else:
            with pytest.raises(RuntimeError, match="durable-intent-changed"):
                journal.retire_settled(
                    before, {"approval": parent.approval, "plan": parent.mapping()}
                )
            assert journal.state == before
    assert len(state.effects) == 1
    # The unsubmitted second create remains absent from both cloud and history.
    assert len(state.routes) == 1
