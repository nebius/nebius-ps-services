"""A route creation whose reply was lost settles from the platform's record of it.

Live, the agent's bounded tick timed a creation out after the platform had
created the route. The same-key replay on the next tick was answered
ALREADY_EXISTS instead of with the original operation, the receipt became a
terminal rejection, and the agent stopped creating routes. The route's own
operation history still holds the creation, with the exact request bytes: the
executor now settles the receipt from it, before any replay, and recovers a
receipt that an earlier release already rejected.
"""

from copy import deepcopy
from types import SimpleNamespace as NS

import pytest
from nebius.api.nebius.vpc import v1 as vpc
from tests import observed
from tests.sdk_boundary import cloud_client
from tests.unit.test_ordinary_route_plan import world  # noqa: F401
from tests.unit.test_ordinary_route_runtime import bound

from nebius_vpngw import ordinary_route_binding as binding
from nebius_vpngw.agent.ordinary_route_authority import RouteAuthority
from nebius_vpngw.apply_approval import digest
from nebius_vpngw.deploy import ordinary_route_execute
from nebius_vpngw.deploy.ordinary_route_execute import _lost_creation, execute
from nebius_vpngw.deploy.replacement_cloud import CloudOperationRejected
from nebius_vpngw.nebius.errors import NebiusOperationTimeout
from nebius_vpngw.nebius.identities import CloudOperationIdError
from nebius_vpngw.nebius.prepared import PreparedRequest

APPROVAL = "a" * 64
ALREADY_EXISTS = {"kind": "request", "code": "ALREADY_EXISTS"}


def _lose_reply(state, journal, approved, observe) -> None:
    """Submit the creation, lose its reply, and make a replay conflict like the platform."""
    state.lost = True
    state.replay_conflict = True
    with pytest.raises(TimeoutError):
        execute(cloud_client(), journal, approved, approval=APPROVAL, observe=observe)
    (record,) = journal.transaction()["operations"].values()
    assert record["status"] == "intent" and record["submission_count"] == 1
    assert len(state.routes) == 1


def _reject_replay(monkeypatch, journal, approved, observe) -> None:
    """The release before this fix replayed first and kept ALREADY_EXISTS as terminal."""
    with monkeypatch.context() as patch:
        patch.setattr(ordinary_route_execute, "recover_lost_creations", lambda *args: None)
        with pytest.raises(CloudOperationRejected):
            execute(cloud_client(), journal, approved, approval=APPROVAL, observe=observe)
    (record,) = journal.transaction()["operations"].values()
    assert record["status"] == "rejected"
    assert record["failure"] == ALREADY_EXISTS
    assert record["submission_count"] == 2
    assert record["cloud_operation_id"] is None


def _assert_recovered(state, journal) -> None:
    (route_id,) = state.routes
    (operation,) = state.operations.values()
    assert len(state.effects) == 1
    transaction = journal.transaction()
    assert transaction["phase"] == "complete"
    (record,) = transaction["operations"].values()
    assert record["status"] == "settled"
    assert record["cloud_operation_id"] == operation.id
    assert record["resource_id"] == route_id
    assert "failure" not in record
    # The ledger names the route's real creation operation.
    assert journal.inventory()[route_id]["creation_operation"] == operation.id


@pytest.mark.parametrize(
    ("status", "count", "failure", "lost"),
    [
        ("intent", 0, None, False),
        ("intent", 1, None, True),
        ("intent", 3, None, True),
        ("rejected", 2, ALREADY_EXISTS, True),
        ("rejected", 1, ALREADY_EXISTS, False),
        ("rejected", 2, {"kind": "request", "code": "PERMISSION_DENIED"}, False),
        ("rejected", 2, {"kind": "operation", "code": "ALREADY_EXISTS"}, False),
        ("failed", 2, {"kind": "operation", "code": "INTERNAL"}, False),
        ("accepted", 1, None, False),
        ("settled", 1, None, False),
    ],
)
def test_only_a_submitted_creation_without_its_receipt_is_lost(status, count, failure, lost):
    record = {"request_type": "CreateRouteRequest", "status": status, "submission_count": count}
    if failure is not None:
        record["failure"] = failure
    assert _lost_creation(record) is lost
    assert not _lost_creation({**record, "request_type": "DeleteRouteRequest"})


def test_a_lost_creation_settles_from_its_platform_record_without_replay(world):  # noqa: F811
    state, journal, _policy, plan, observe = world
    approved = plan()
    _lose_reply(state, journal, approved, observe)
    marks: list[int] = []

    def counted():
        marks.append(len(state.effects))
        return observe()

    execute(cloud_client(), journal, approved, approval=APPROVAL, observe=counted)

    _assert_recovered(state, journal)
    (record,) = journal.transaction()["operations"].values()
    assert record["submission_count"] == 1  # Never replayed.
    assert state.listed == list(state.routes)
    # One observation admits, recovers and verifies the whole resume.
    assert marks == [1]


@pytest.mark.parametrize("proof", [None, "another-key"])
@pytest.mark.parametrize("invisible", [True, False])
def test_unproven_dispatch_requires_original_route_evidence(
    world,  # noqa: F811
    monkeypatch,
    proof,
    invisible,
):
    state, journal, _policy, plan, observe = world
    approved = plan()
    _lose_reply(state, journal, approved, observe)
    with journal:
        (record,) = journal.state["transaction"]["operations"].values()
        if proof is None:
            record.pop("dispatch_key", None)
        else:
            record["dispatch_key"] = proof
        journal.save()
    before = journal.transaction()
    # Model the pre-upgrade SDK using a different key. A replay with the
    # journal key would consequently be a distinct provider submission.
    (original,) = state.operations.values()
    state.operations = {"other-wire-key": original}
    with monkeypatch.context() as patch:
        if not invisible:
            _edit_listing(patch, lambda rows: [])

        def incomplete():
            current = observe()
            if invisible:
                current["routes"]["table"] = ()
            return current

        with pytest.raises(RuntimeError, match="original submission"):
            execute(cloud_client(), journal, approved, approval=APPROVAL, observe=incomplete)
    assert journal.transaction() == before
    assert len(state.effects) == 1

    execute(cloud_client(), journal, approved, approval=APPROVAL, observe=observe)
    _assert_recovered(state, journal)


def test_an_already_exists_rejection_of_a_replayed_creation_recovers(world, monkeypatch):  # noqa: F811
    state, journal, _policy, plan, observe = world
    approved = plan()
    _lose_reply(state, journal, approved, observe)
    _reject_replay(monkeypatch, journal, approved, observe)

    execute(cloud_client(), journal, approved, approval=APPROVAL, observe=observe)

    _assert_recovered(state, journal)
    before = journal.path.read_bytes()
    execute(cloud_client(), journal, approved, approval=APPROVAL, observe=observe)
    assert journal.path.read_bytes() == before


def _edit_listing(monkeypatch, edit) -> None:
    """Change what the platform lists for a route's operations."""
    original = vpc.RouteServiceClient

    def client(sdk):
        service = original(sdk)
        operations = service.operation_service()

        def listed(request, **kwargs):
            rows = edit(list(operations.list(request, **kwargs).wait().operations))
            return NS(wait=lambda: NS(operations=rows, next_page_token=""))

        return NS(
            create=service.create,
            delete=service.delete,
            operation_service=lambda: NS(get=operations.get, list=listed),
        )

    monkeypatch.setattr(vpc, "RouteServiceClient", client)


def _other_request(rows):
    raw = rows[0].__pb2_message__
    request = vpc.CreateRouteRequest()
    raw.request.Unpack(request.__pb2_message__)
    request.metadata.name = "another-route"
    raw.request.Pack(request.__pb2_message__)
    return rows


def _failed(rows):
    rows[0].__pb2_message__.status.code = 13
    return rows


def _two_creations(rows):
    second = deepcopy(rows[0])
    second.__pb2_message__.id = "operation-other"
    return [*rows, second]


def _other_resource(rows):
    rows[0].__pb2_message__.resource_id = "route-other"
    return rows


@pytest.mark.parametrize(
    "edit",
    [_other_request, _failed, _two_creations, _other_resource, lambda rows: []],
    ids=["other-request", "failed", "two-creations", "other-resource", "unlisted"],
)
def test_a_rejection_stays_terminal_without_the_exact_creation_record(
    world,  # noqa: F811
    monkeypatch,
    edit,
):
    state, journal, _policy, plan, observe = world
    approved = plan()
    _lose_reply(state, journal, approved, observe)
    _reject_replay(monkeypatch, journal, approved, observe)
    before = journal.transaction()
    _edit_listing(monkeypatch, edit)

    with pytest.raises(CloudOperationRejected):
        execute(cloud_client(), journal, approved, approval=APPROVAL, observe=observe)

    assert journal.transaction() == before
    assert len(state.effects) == 1


def test_a_rejection_stays_terminal_when_its_route_is_gone(world, monkeypatch):  # noqa: F811
    state, journal, _policy, plan, observe = world
    approved = plan()
    _lose_reply(state, journal, approved, observe)
    _reject_replay(monkeypatch, journal, approved, observe)
    before = journal.transaction()
    state.routes.clear()

    with pytest.raises(CloudOperationRejected):
        execute(cloud_client(), journal, approved, approval=APPROVAL, observe=observe)

    assert journal.transaction() == before
    assert state.listed == []


def test_a_creation_still_running_is_neither_replayed_nor_settled(world, monkeypatch):  # noqa: F811
    state, journal, _policy, plan, observe = world
    approved = plan()
    _lose_reply(state, journal, approved, observe)
    before = journal.transaction()

    def running(rows):
        rows[0].__pb2_message__.ClearField("status")
        return rows

    _edit_listing(monkeypatch, running)
    with pytest.raises(RuntimeError, match="still settling"):
        execute(cloud_client(), journal, approved, approval=APPROVAL, observe=observe)

    assert journal.transaction() == before
    assert len(state.effects) == 1


def _runtime(request, tmp_path, monkeypatch, learned):
    """The Single-VM agent over the fake platform, counting discovery passes."""
    import contextlib
    import hashlib
    import json

    from nebius_vpngw import ordinary_operations as operations
    from nebius_vpngw.agent import ordinary_cloud_routes as module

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
    marks: list[int] = []

    class Discovery:
        def __init__(self, *_args):
            pass

        def observe(self):
            marks.append(len(cloud.effects))
            return {**observe(), "policy": policy, "active_tables": ("table",)}

        def learned(self, _policy):
            return {"peer": tuple(learned)}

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
        discovery_factory=Discovery,
    )
    return cloud, runtime, owner.journal(value), marks


LEARNED = ("192.168.1.0/24", "192.168.2.0/24", "192.168.3.0/24")


def test_relearning_after_withdrawal_creates_a_new_route_once(request, tmp_path, monkeypatch):
    learned = [LEARNED[0]]
    cloud, runtime, journal, _ = _runtime(request, tmp_path, monkeypatch, learned)
    assert runtime.step()["cloud_routes"] == "verified"
    original = journal.transaction()
    learned.clear()
    for _ in range(3):
        runtime.step()
    assert not cloud.routes and not journal.inventory()

    # The same agent, boot, prefix and route table produce the same request.
    learned.append(LEARNED[0])
    assert runtime.step()["cloud_routes"] == "verified"
    restored = journal.transaction()
    ((old_key, old),) = original["operations"].items()
    ((new_key, new),) = restored["operations"].items()
    assert old["request_sha256"] == new["request_sha256"]
    assert old_key != new_key
    assert old["cloud_operation_id"] != new["cloud_operation_id"]
    assert old["resource_id"] != new["resource_id"]
    assert set(journal.inventory()) == set(cloud.routes) == {new["resource_id"]}
    assert runtime.step()["cloud_routes"] == "verified"
    assert len(cloud.effects) == 3
    runtime.close()


def test_cold_restart_reuses_the_pending_create_key(request, tmp_path, monkeypatch):
    from nebius_vpngw.agent.ordinary_cloud_routes import OrdinaryCloudRoutes

    cloud, runtime, journal, _ = _runtime(request, tmp_path, monkeypatch, LEARNED[:1])
    client = vpc.RouteServiceClient
    keys = []

    def service(sdk):
        routes = client(sdk)
        create = routes.create

        def submit(request, **options):
            keys.append(dict(options["metadata"])["x-idempotency-key"])
            if len(keys) == 1:
                raise TimeoutError("disconnected before dispatch")
            return create(request, **options)

        routes.create = submit
        return routes

    monkeypatch.setattr(vpc, "RouteServiceClient", service)
    with pytest.raises(NebiusOperationTimeout):
        runtime.step()
    pending = journal.transaction()
    assert list(pending["operations"]) == keys and not cloud.effects
    runtime.close()

    restarted = OrdinaryCloudRoutes(
        config_path=runtime.config_path,
        binding_path=runtime.binding_path,
        root=runtime.root,
        client_factory=runtime.client_factory,
        discovery_factory=runtime.discovery_factory,
    )
    assert restarted.step()["cloud_routes"] == "verified"
    assert keys == [keys[0], keys[0]]
    assert journal.transaction()["approval"] == pending["approval"]
    assert len(cloud.effects) == 1
    restarted.close()


def test_an_agent_tick_spends_one_discovery_pass_per_route_change(request, tmp_path, monkeypatch):
    cloud, runtime, journal, marks = _runtime(request, tmp_path, monkeypatch, LEARNED)

    assert runtime.step()["cloud_routes"] == "verified"

    # The tick's own observation and the executor's resume admission, then one
    # admission after each creation, which also admits the next creation.
    assert marks == [0, 0, 1, 2, 3]
    assert len(cloud.routes) == len(LEARNED) == len(journal.inventory())
    runtime.close()


def test_an_observation_admits_a_request_only_if_none_was_sent_since(
    request, tmp_path, monkeypatch
):
    from nebius_vpngw.agent import ordinary_cloud_routes as module

    _cloud, runtime, _journal, marks = _runtime(request, tmp_path, monkeypatch, LEARNED)
    create = PreparedRequest(vpc.CreateRouteRequest())

    def executor(_sdk, journal, plan, *, approval, observe, admit_request):
        with journal:
            journal.begin(plan, approval=approval)
            observe()
            admit_request(create)  # Uses that observation.
            observe()  # Made after the admission, before the request is sent.
            operations = journal.state["transaction"]["operations"]
            operations["sent"] = {"submission_count": 1}
            admit_request(create)  # A request was sent since: observes again.
            admit_request(create)  # Each observation admits one request at most.
            del operations["sent"]
        raise LookupError("stop after the admissions")

    monkeypatch.setattr(module, "execute", executor)
    with pytest.raises(LookupError):
        runtime.step()

    # The tick's own pass, the executor's two, then one for each of the last
    # two admissions.
    assert len(marks) == 5
    runtime.close()


def test_the_agent_recovers_a_creation_its_earlier_release_left_rejected(
    request, tmp_path, monkeypatch
):
    cloud, runtime, journal, marks = _runtime(request, tmp_path, monkeypatch, LEARNED)
    cloud.lost = True
    cloud.replay_conflict = True
    with pytest.raises(TimeoutError):
        runtime.step()
    with monkeypatch.context() as patch:
        # The release before this fix: the replay is rejected, and every later
        # tick stopped at "Unsettled route operation blocks a new effect".
        patch.setattr(ordinary_route_execute, "recover_lost_creations", lambda *args: None)
        with pytest.raises(CloudOperationRejected):
            runtime.step()
    (rejected,) = journal.transaction()["operations"].values()
    assert rejected["status"] == "rejected" and rejected["failure"] == ALREADY_EXISTS
    del marks[:]

    assert runtime.step()["cloud_routes"] == "verified"

    assert len(cloud.effects) == len(cloud.routes) == len(LEARNED)
    inventory = journal.inventory()
    created = {operation.resource_id: operation.id for operation in cloud.operations.values()}
    assert {key: item["creation_operation"] for key, item in inventory.items()} == created
    # Recovery lists the one route's operations and replays nothing; the
    # remaining creations cost one discovery pass each.
    assert len(cloud.listed) == 1
    assert marks == [1, 1, 2, 3]
    runtime.close()


def test_discovery_reads_the_gateway_compute_once_per_pass(monkeypatch):
    from nebius.api.nebius.compute import v1 as compute

    from nebius_vpngw.agent.ordinary_cloud_routes import _BoundManager

    reads: list[str] = []

    def get(request, **kwargs):
        reads.append(request.id)
        return NS(wait=lambda: observed.instance_message(id=request.id, name="gateway-0"))

    monkeypatch.setattr(compute, "InstanceServiceClient", lambda sdk: NS(get=get))
    manager = _BoundManager(cloud_client(), bound())

    assert manager.inspect_ordinary_targets(["gateway-0"]) == {"gateway-0": ("compute", "")}
    assert manager.get_ha_instance("compute").id == "compute"
    assert reads == ["compute"]
    # The inspected read is used once; any other read is fresh.
    manager.get_ha_instance("compute")
    assert reads == ["compute", "compute"]
    manager.inspect_ordinary_targets(["gateway-0"])
    manager.get_ha_instance("other")
    assert reads == ["compute", "compute", "compute", "other"]


def test_a_runtime_route_change_in_progress_refuses_workstation_planning_typed():
    from nebius_vpngw.deploy.apply_diagnostics import Failure, first_failure
    from nebius_vpngw.deploy.ordinary_route_command import prepare
    from nebius_vpngw.deploy.recovery import CAUSES, RuntimeRoutesPending

    class Untouched:
        project_id = "project"

        def __getattr__(self, name):
            raise AssertionError("planning read " + name)

    journal = NS(
        transaction=lambda: {
            "phase": "pending",
            "intent": {"options": {"runtime_binding": "a" * 64, "routing_admission": "b" * 64}},
        }
    )
    with pytest.raises(RuntimeRoutesPending) as raised:
        prepare(
            Untouched(),
            NS(vm_ha=None, gateway_group=NS(name="gateway")),
            {},
            ssh_policy=None,
            runtime_changes=False,
            journal=journal,  # type: ignore[arg-type]
        )

    assert first_failure(raised.value) == Failure("planning", "runtime-routes-pending")
    assert "runtime-routes-pending" in CAUSES


def test_lost_route_creation_refuses_a_malformed_listed_operation_id(world, monkeypatch) -> None:  # noqa: F811
    state, journal, _, plan, observe = world
    approved = plan()
    _lose_reply(state, journal, approved, observe)

    def bad_id(rows):
        rows[0].__pb2_message__.id = "operation\nmalformed"
        return rows

    _edit_listing(monkeypatch, bad_id)
    with pytest.raises(CloudOperationIdError):
        execute(cloud_client(), journal, approved, approval=APPROVAL, observe=observe)

    (record,) = journal.transaction()["operations"].values()
    assert record["status"] != "settled"
    assert "operation\nmalformed" not in str(journal.inventory())
