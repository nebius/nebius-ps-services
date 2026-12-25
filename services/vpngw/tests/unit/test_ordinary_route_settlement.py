from copy import deepcopy
from types import SimpleNamespace as NS

import pytest
from tests.sdk_boundary import cloud_client
from tests.unit import test_ordinary_route_conversion as conversion_tests
from tests.unit import test_ordinary_route_plan as route_tests
from tests.unit.test_ordinary_route_emptied_source import as_selected_by_e0ddd8ba

from nebius_vpngw.apply_approval import digest
from nebius_vpngw.deploy import ordinary_replan
from nebius_vpngw.deploy.apply_command import CommandJournal, ReplanReady
from nebius_vpngw.deploy.apply_plan import CommandPlan, Effect
from nebius_vpngw.deploy.ordinary_route_execute import execute
from nebius_vpngw.deploy.ordinary_route_plan import intent
from nebius_vpngw.deploy.replacement_cloud import CloudOperationRejected

world = route_tests.world


@pytest.fixture
def interrupted(world, tmp_path, monkeypatch):
    state, routes, _, route_plan, observe = world
    monkeypatch.setenv("HOME", str(tmp_path))
    command = CommandJournal("project", "gateway", root=tmp_path / "command")
    approved = route_plan(("192.168.1.0/24", "192.168.2.0/24"))
    frozen = intent(approved)
    effect = Effect("routes", "ordinary-routes", "apply", ("node",), digest(frozen), "a" * 64, True)
    plan = CommandPlan("project", "gateway", "b" * 64, "c" * 64, (effect,))
    with command:
        command.begin(plan, intents={"routes": frozen})
        command.started("routes")
    holder = digest([command.project, command.gateway, command.pending()["execution_id"]])
    authority = {
        "authority": {"writer": "workstation", "holder": holder, "binding": None},
        "journal": None,
    }
    from nebius_vpngw.deploy.ordinary_replan import transferred_snapshot

    def supersede(previous, next_holder, observed):
        assert previous == holder
        authority["authority"].update(
            holder=next_holder,
            receipt={
                "holder": next_holder,
                "request": digest(["supersede", previous, next_holder, digest(observed)]),
            },
        )
        return deepcopy(authority)

    handoff = NS(inspect=lambda: deepcopy(authority), supersede_reservation=supersede)
    monkeypatch.setattr(ordinary_replan, "Handoff", lambda *_: handoff)
    monkeypatch.setattr(ordinary_replan, "RouteJournal", lambda *_: routes)
    inputs = dict(
        ssh=object(),
        instances=(NS(hostname="node"),),
        local={"generation": 2},
        targets={"node": ("compute", "transport")},
        artifact="d" * 64,
        route_factory=lambda _: (cloud_client(), observe),
    )

    def start(boundary):
        save = routes.save
        fired = False

        def interrupted_save():
            nonlocal fired
            save()
            records = list(routes.state["transaction"]["operations"].values())
            if records and records[0]["status"] == boundary and not fired:
                fired = True
                raise OSError("injected route interruption")

        monkeypatch.setattr(routes, "save", interrupted_save)
        state.lost = boundary == "lost-response"
        with pytest.raises((OSError, TimeoutError), match="injected|acknowledgement timed out"):
            execute(cloud_client(), routes, approved, approval=plan.approval, observe=observe)
        monkeypatch.setattr(routes, "save", save)
        return ordinary_replan.inspect(command, **inputs)

    return NS(
        state=state,
        routes=routes,
        command=command,
        inputs=inputs,
        start=start,
        authority=authority,
        expected_transfer=transferred_snapshot,
        plan=route_plan,
    )


@pytest.mark.parametrize("boundary", ["intent", "accepted", "settled", "lost-response"])
def test_reconcile_original_request_then_review_retirement_without_old_suffix(
    interrupted, boundary
):
    world = interrupted
    proposal = world.start(boundary)
    original = world.routes.path.read_bytes()
    parent = world.command.path.read_bytes()
    assert proposal.pending_routes is not None
    refreshed = ordinary_replan.inspect(world.command, **world.inputs)
    assert world.routes.path.read_bytes() == original
    assert world.command.path.read_bytes() == parent
    assert not proposal.pending_routes.path.exists()
    assert not (world.routes.root / "history").exists()
    with pytest.raises(ReplanReady):
        proposal.retire(refreshed)
    assert len(world.state.effects) == 1
    assert len(world.state.routes) == 1
    assert world.command.path.read_bytes() == parent
    assert world.routes.transaction()["phase"] == "pending"
    assert len(world.routes.transaction()["verified"]) == 1
    assert original in [p.read_bytes() for p in (world.routes.root / "history").glob("*.json")]
    settled = ordinary_replan.inspect(world.command, **world.inputs)
    assert settled.pending_routes is None
    assert settled.approval != proposal.approval
    settled.retire(ordinary_replan.inspect(world.command, **world.inputs))
    assert world.command.pending() is None
    assert world.routes.transaction() is None
    assert len(world.routes.inventory()) == 1
    successor = world.plan(("192.168.1.0/24", "192.168.3.0/24"))
    assert len(successor["requests"]) == 1
    assert all(
        value["request"]["spec"]["destination"]["cidr"] == "192.168.3.0/24"
        for value in successor["requests"].values()
    )


def test_lost_settlement_receipt_resumes_same_request_without_new_approval(
    interrupted, monkeypatch
):
    world = interrupted
    proposal = world.start("lost-response")
    save = world.routes.save
    fired = False

    def lost_reply():
        nonlocal fired
        save()
        if world.routes.transaction()["verified"] and not fired:
            fired = True
            raise OSError("lost settlement receipt")

    monkeypatch.setattr(world.routes, "save", lost_reply)
    with pytest.raises(OSError, match="lost settlement"):
        proposal.retire(ordinary_replan.inspect(world.command, **world.inputs))
    monkeypatch.setattr(world.routes, "save", save)
    resumed = ordinary_replan.inspect(world.command, **world.inputs)
    assert resumed.resumed
    assert resumed.approval == proposal.approval
    with pytest.raises(ReplanReady):
        resumed.retire(ordinary_replan.inspect(world.command, **world.inputs))
    assert len(world.state.effects) == 1
    assert len(world.routes.transaction()["operations"]) == 1


@pytest.mark.parametrize(
    "owner", ["credentials", "routes", "attachments", "ssh", "provisioning", "replacement"]
)
def test_route_settlement_excludes_every_local_owner(interrupted, owner):
    world = interrupted
    proposal = world.start("lost-response")
    held = proposal.owners[owner]
    competitor = type(held)(held.project, held.gateway, root=held.root)
    before = world.routes.path.read_bytes()
    with competitor, pytest.raises(RuntimeError, match="still running"):
        proposal.retire(ordinary_replan.inspect(world.command, **world.inputs))
    assert world.routes.path.read_bytes() == before
    assert not proposal.pending_routes.path.exists()


def test_route_settlement_requires_runtime_reservation_and_exact_cloud_readback(interrupted):
    world = interrupted
    proposal = world.start("accepted")
    before = world.routes.path.read_bytes()
    world.authority["authority"]["writer"] = "runtime"
    with pytest.raises(RuntimeError, match="durable-intent-changed"):
        ordinary_replan.inspect(world.command, **world.inputs)
    world.authority["authority"]["writer"] = "workstation"
    route = next(iter(world.state.routes.values()))
    route.spec.destination.cidr = "198.51.100.0/24"
    with pytest.raises(RuntimeError, match="outside|readback"):
        proposal.retire(ordinary_replan.inspect(world.command, **world.inputs))
    assert world.routes.path.read_bytes() == before
    assert not proposal.pending_routes.path.exists()


@pytest.mark.parametrize("dry_run", [False, True])
def test_cli_route_settlement_dry_run_and_decline_are_read_only(interrupted, monkeypatch, dry_run):
    import click

    from nebius_vpngw import cli
    from nebius_vpngw.deploy.ordinary_route_discovery import Discovery

    world = interrupted
    proposal = world.start("lost-response")
    before = world.routes.path.read_bytes()
    manager = NS(
        inspect_ordinary_targets=lambda _: world.inputs["targets"],
        project_id="project",
        auth_token=None,
        _get_client=cloud_client,
    )
    monkeypatch.setattr(Discovery, "observe", lambda _: proposal.pending_routes.observe())
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(cli.typer, "confirm", lambda *_a, **_kw: False)
    with pytest.raises(click.exceptions.Exit) as stopped:
        cli._prepare_ordinary_apply(
            manager,
            NS(_ssh_policy=None),
            world.inputs["instances"],
            world.inputs["local"],
            supplied=None,
            dry_run=dry_run,
            recreate=False,
            command_journal=world.command,
            artifact_sha256=world.inputs["artifact"],
            deployment=NS(),
        )
    assert stopped.value.exit_code == 0
    assert world.routes.path.read_bytes() == before
    assert not proposal.pending_routes.path.exists()
    assert len(world.state.effects) == 1


@pytest.mark.parametrize("resumed", [False, True])
def test_settlement_refuses_changed_approval_record_after_preview(
    interrupted, monkeypatch, resumed
):
    import json

    from nebius_vpngw.deploy import ordinary_route_settlement
    from nebius_vpngw.deploy.recovery import ReplanRejected

    world = interrupted
    proposal = world.start("lost-response")
    if resumed:

        def interrupted_settlement(*_a, **_kw):
            raise OSError("injected before settlement")

        with monkeypatch.context() as patch:
            patch.setattr(ordinary_route_settlement, "settle_submitted", interrupted_settlement)
            with pytest.raises(OSError, match="injected"):
                proposal.retire(ordinary_replan.inspect(world.command, **world.inputs))
        proposal = ordinary_replan.inspect(world.command, **world.inputs)
        assert proposal.resumed
    fresh = ordinary_replan.inspect(world.command, **world.inputs)
    path = proposal.pending_routes.path
    path.parent.mkdir(mode=0o700, exist_ok=True)
    competing = json.dumps(
        {
            "schema": "nebius-vpngw.route-settlement.v1",
            "proof": {"another": "approval"},
            "original": proposal.pending_routes.original,
            "phase": "settling",
        },
        sort_keys=True,
    )
    path.write_text(competing)
    path.chmod(0o600)
    before = world.routes.path.read_bytes(), world.command.path.read_bytes()
    with pytest.raises(ReplanRejected, match="changed"):
        proposal.retire(fresh)
    assert path.read_text() == competing
    assert before == (world.routes.path.read_bytes(), world.command.path.read_bytes())
    assert len(world.state.effects) == 1


def test_settlement_completion_does_not_overwrite_a_changed_approval(interrupted, monkeypatch):
    from nebius_vpngw.deploy import ordinary_route_settlement

    world = interrupted
    proposal = world.start("accepted")
    path = proposal.pending_routes.path
    settle = ordinary_route_settlement.settle_submitted

    def change_after_settlement(*args, **kwargs):
        settle(*args, **kwargs)
        path.write_text('{"competing": "record"}')

    monkeypatch.setattr(ordinary_route_settlement, "settle_submitted", change_after_settlement)
    with pytest.raises((ValueError, RuntimeError), match="changed"):
        proposal.retire(ordinary_replan.inspect(world.command, **world.inputs))
    assert path.read_text() == '{"competing": "record"}'
    assert world.command.pending() is not None
    assert world.routes.transaction()["phase"] == "pending"
    assert len(world.state.effects) == 1


def test_settlement_recovers_a_lost_creation_the_platform_will_not_replay(interrupted):
    world = interrupted
    # As observed live, a same-key replay after the lost reply would be
    # answered ALREADY_EXISTS: settlement must settle it from the platform's
    # creation record instead.
    world.state.replay_conflict = True
    proposal = world.start("lost-response")
    with pytest.raises(ReplanReady):
        proposal.retire(ordinary_replan.inspect(world.command, **world.inputs))
    assert len(world.state.effects) == 1
    (record,) = world.routes.transaction()["operations"].values()
    (operation,) = world.state.operations.values()
    assert record["status"] == "settled"
    assert record["submission_count"] == 1
    assert record["cloud_operation_id"] == operation.id


copying = conversion_tests.copying


@pytest.fixture
def refused_copy(copying, tmp_path, monkeypatch):
    """lz-ord as found live, before the copy-name fix.

    The subnet already used its private copy, which holds the copied default
    egress, so enabling enforced 0.0.0.0/0 copied that copy again. The second
    copy's table had the first copy's name, so the cloud refused its creation
    (ALREADY_EXISTS) on the first submission and the apply stopped there.
    """
    state, routes, _original, observe = copying
    monkeypatch.setenv("HOME", str(tmp_path))
    first = conversion_tests._convert_selected(
        state, routes, observe, conversion_tests.STATIC, "a" * 64, frozen=as_selected_by_e0ddd8ba
    )
    approved, observation = conversion_tests._selected_conversion(
        state, routes, observe, conversion_tests.ENFORCED
    )
    approved = as_selected_by_e0ddd8ba(approved)
    frozen = intent(approved)
    command = CommandJournal("project", "gateway", root=tmp_path / "command")
    effect = Effect("routes", "ordinary-routes", "apply", ("node",), digest(frozen), "a" * 64, True)
    plan = CommandPlan("project", "gateway", "b" * 64, "c" * 64, (effect,))
    with command:
        command.begin(plan, intents={"routes": frozen})
        command.started("routes")
    effects = len(state.effects)
    with pytest.raises(CloudOperationRejected):
        execute(cloud_client(), routes, approved, approval=plan.approval, observe=observation)
    (record,) = routes.transaction()["operations"].values()
    assert record["failure"] == {"kind": "request", "code": "ALREADY_EXISTS"}
    assert record["submission_count"] == 1 and len(state.effects) == effects
    holder = digest([command.project, command.gateway, command.pending()["execution_id"]])
    authority = {
        "authority": {"writer": "workstation", "holder": holder, "binding": None},
        "journal": None,
    }

    def supersede(previous, next_holder, observed):
        assert previous == holder
        authority["authority"].update(
            holder=next_holder,
            receipt={
                "holder": next_holder,
                "request": digest(["supersede", previous, next_holder, digest(observed)]),
            },
        )
        return deepcopy(authority)

    handoff = NS(inspect=lambda: deepcopy(authority), supersede_reservation=supersede)
    monkeypatch.setattr(ordinary_replan, "Handoff", lambda *_: handoff)
    monkeypatch.setattr(ordinary_replan, "RouteJournal", lambda *_: routes)
    inputs = dict(
        ssh=object(),
        instances=(NS(hostname="node"),),
        local={"generation": 2},
        targets={"node": ("compute", "transport")},
        artifact="d" * 64,
        route_factory=lambda _: (cloud_client(), observation),
    )
    return NS(
        state=state,
        routes=routes,
        command=command,
        inputs=inputs,
        first=first,
        observe=observe,
        effects=effects,
    )


@pytest.mark.parametrize("copying", ["default-egress"], indirect=True)
def test_a_copy_refused_for_its_name_is_archived_and_the_successor_converts(refused_copy):
    world = refused_copy
    original = world.routes.path.read_bytes()
    parent = world.command.path.read_bytes()
    proposal = ordinary_replan.inspect(world.command, **world.inputs)
    assert proposal.refused_routes and proposal.pending_routes is None
    assert proposal.mapping()["action"] == "archive-settled-ordinary-predecessor"
    # Review reads the cloud and changes nothing.
    assert world.routes.path.read_bytes() == original
    assert world.command.path.read_bytes() == parent
    proposal.retire(ordinary_replan.inspect(world.command, **world.inputs))
    assert world.command.pending() is None
    assert world.routes.transaction() is None
    # The refusal is archived, never discarded, and nothing was submitted.
    assert original in [p.read_bytes() for p in (world.routes.root / "history").glob("*.json")]
    assert len(world.state.effects) == world.effects
    second = conversion_tests._convert_selected(
        world.state, world.routes, world.observe, conversion_tests.ENFORCED, "e" * 64
    )
    assert second not in {world.first, "source"}
    assert world.state.tables[second].metadata.name != world.state.tables[world.first].metadata.name
    assert world.routes.transaction()["phase"] == "complete"


@pytest.mark.parametrize("copying", ["default-egress"], indirect=True)
def test_an_interrupted_refused_copy_retirement_resumes_its_approval(refused_copy, monkeypatch):
    world = refused_copy
    proposal = ordinary_replan.inspect(world.command, **world.inputs)
    retire = world.command.retire_settled
    with monkeypatch.context() as patch:

        def interrupted(*_a, **_kw):
            raise OSError("injected before parent retirement")

        patch.setattr(world.command, "retire_settled", interrupted)
        with pytest.raises(OSError, match="injected"):
            proposal.retire(ordinary_replan.inspect(world.command, **world.inputs))
    assert world.command.retire_settled == retire
    assert world.routes.transaction() is None
    resumed = ordinary_replan.inspect(world.command, **world.inputs)
    assert resumed.resumed and resumed.refused_routes
    assert resumed.approval == proposal.approval
    resumed.retire(ordinary_replan.inspect(world.command, **world.inputs))
    assert world.command.pending() is None
    assert len(world.state.effects) == world.effects


@pytest.mark.parametrize("copying", ["default-egress"], indirect=True)
@pytest.mark.parametrize("holder", ["unobserved", "nobody", "replayed"])
def test_a_refused_copy_without_proof_keeps_its_infrastructure_owner(refused_copy, holder):
    from nebius_vpngw.deploy.recovery import ReplanRejected

    world = refused_copy
    (record,) = world.routes.transaction()["operations"].values()
    name = record["request_metadata"]["metadata"]["name"]
    first = world.state.tables[world.first]
    if holder == "replayed":
        # A replay cannot prove the original submission had no effect.
        with world.routes:
            (record,) = world.routes.state["transaction"]["operations"].values()
            record["submission_count"] = 2
            world.routes.save()
    else:
        first.metadata.name = "renamed-" + world.first
        if holder == "unobserved":
            # Another table the plan never observed now holds the name.
            world.state.tables["later"] = conversion_tests.vpc.RouteTable(
                metadata=conversion_tests.common.ResourceMetadata(
                    id="later", parent_id="project", name=name, resource_version=1
                ),
                spec=conversion_tests.vpc.RouteTableSpec(network_id="network"),
            )
    original = world.routes.path.read_bytes()
    parent = world.command.path.read_bytes()
    with pytest.raises(ReplanRejected, match="infrastructure owner"):
        ordinary_replan.inspect(world.command, **world.inputs)
    assert world.routes.path.read_bytes() == original
    assert world.command.path.read_bytes() == parent


def _refused_transaction(**changes):
    record = {
        "status": "rejected",
        "failure": {"kind": "request", "code": "ALREADY_EXISTS"},
        "submission_count": 1,
        "request_type": "CreateRouteTableRequest",
    }
    transaction = {"phase": "pending", "plan": {}, "operations": {"key": record}, "verified": []}
    for key, value in changes.items():
        (transaction if key in transaction else record)[key] = value
    return transaction


@pytest.mark.parametrize(
    "changes,expected",
    [
        ({}, True),
        ({"failure": {"kind": "request", "code": "PERMISSION_DENIED"}}, True),
        (
            {
                "failure": {"kind": "request", "code": "INVALID_ARGUMENT"},
                "request_type": "UpdateSubnetRequest",
            },
            True,
        ),
        ({"request_type": "CreateRouteRequest"}, False),
        ({"failure": {"kind": "request", "code": "NOT_FOUND"}}, False),
        ({"failure": {"kind": "request", "code": "ABORTED"}}, False),
        ({"failure": {"kind": "operation", "code": "INVALID_ARGUMENT"}}, False),
        ({"status": "failed"}, False),
        ({"status": "intent", "failure": None}, False),
        ({"submission_count": 2}, False),
        ({"submission_count": None}, False),
        ({"verified": ["key"]}, False),
        ({"plan": None}, False),
        ({"phase": "complete"}, False),
        ({"operations": {}}, False),
    ],
)
def test_only_first_submissions_the_cloud_refused_are_effect_free(changes, expected):
    from nebius_vpngw.deploy.ordinary_route_settlement import refused

    assert refused(_refused_transaction(**changes)) is expected


def test_a_refused_route_child_still_needs_its_parent_effect():
    from nebius_vpngw.deploy.apply_diagnostics import PreparationBlocked

    child = {**_refused_transaction(), "approval": "a", "intent": {"bound": True}}
    effect = Effect(
        "routes", "ordinary-routes", "apply", ("node",), digest(child["intent"]), "a" * 64, True
    )
    parent = {
        "approval": "a",
        "plan": CommandPlan("project", "gateway", "b" * 64, "c" * 64, (effect,)).mapping(),
    }
    ordinary_replan.require_child_settled("routes", {"transaction": child}, parent, refused=True)
    with pytest.raises(PreparationBlocked, match="durable-intent-changed"):
        ordinary_replan.require_child_settled("routes", {"transaction": child}, parent)
    for other in ({"intent": {"bound": False}}, {"verified": ["key"]}):
        with pytest.raises(PreparationBlocked, match="durable-intent-changed"):
            ordinary_replan.require_child_settled(
                "routes", {"transaction": {**child, **other}}, parent, refused=True
            )
