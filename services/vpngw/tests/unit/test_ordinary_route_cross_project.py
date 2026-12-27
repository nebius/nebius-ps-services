"""Stage 4b: ordinary routes for workload subnets of other projects (REQ-048).

A workload subnet must be attached to the gateway's VPC and belong to its
tenant. These tests drive the composed route command on the fake
cloud of ``test_ordinary_route_emptied_source``: a pending intent resumes with
exactly the subnets of other projects it names, the next apply selects and
converts them (the attachment is the only write in their project), and
nothing changes until every gateway supports them (the version-skew gate).
"""

from __future__ import annotations

import pytest
from tests.unit.test_ordinary_route_emptied_source import (
    PREFIXES,
    _discovery,
    _plan,
    _world,
)
from tests.unit.test_ordinary_route_emptied_source import (
    _prepare as _prepare_routes,
)
from tests.unit.test_ordinary_route_infrastructure_identity import _subnet

from nebius_vpngw.deploy.ordinary_route_discovery import Discovery, bound_subnets
from nebius_vpngw.deploy.ordinary_route_plan import intent
from nebius_vpngw.deploy.recovery import CrossProjectAgentRequired

FOREIGN_PROJECT = "project-b"
CROSS_PREFIXES = (*PREFIXES, "10.0.7.0/25")


def _prepare(discovery, **kwargs):
    discovery.local.update(tenant_id="tenant-a", region_id="eu-north1")
    discovery.local["gateway_group"]["additional_workload_project_ids"] = [FOREIGN_PROJECT]
    return _prepare_routes(discovery, **kwargs)


def _scene(tmp_path, monkeypatch, *, capable=True):
    """The shared-table deployment plus another project's subnet on the VPC default table."""

    scene = _world(tmp_path, monkeypatch.setattr, applied=False)
    scene.cloud.subnets.append(
        _subnet("foreign-1", "10.0.7.0/24", "foreign-workload", project=FOREIGN_PROJECT)
    )
    scene.cloud.tables["table-default"].status.assignment.subnets.append("foreign-1")
    scene.gates = []

    def gate(self, subnet_ids):
        scene.gates.append(tuple(subnet_ids))
        if not capable:
            raise CrossProjectAgentRequired("Gateway gateway-0 does not support it")

    monkeypatch.setattr(Discovery, "require_cross_project_agents", gate)
    return scene


def _foreign_updates(scene) -> list[str]:
    return [
        identifier
        for kind, identifier in scene.platform.effects
        if kind == "UpdateSubnetRequest" and identifier == "foreign-1"
    ]


@pytest.mark.parametrize(
    ("parent", "message"),
    [
        ("tenant-b", "different tenant"),
        (PermissionError(), "Cannot verify tenant"),
        ("", "no parent tenant"),
    ],
    ids=["another-tenant", "iam-denied", "missing-tenant"],
)
def test_cli_rejects_unverified_workload_before_route_effects(
    tmp_path, monkeypatch, workload_iam, parent, message
):
    scene = _scene(tmp_path, monkeypatch)
    parents, calls = workload_iam
    parents.update({"project-a": "tenant-a", FOREIGN_PROJECT: parent})
    discovery = _discovery(scene.cloud, scene.journal, isolate_tables=True, prefixes=CROSS_PREFIXES)

    with pytest.raises((RuntimeError, ValueError), match=message):
        _prepare(discovery, prefixes=CROSS_PREFIXES)

    assert calls == ["project-a", FOREIGN_PROJECT]
    assert scene.platform.effects == []
    assert scene.journal.transaction() is None


@pytest.mark.usefixtures("workload_iam")
def test_a_pending_pre_4b_intent_resumes_then_the_next_apply_converts_the_other_project(
    tmp_path, monkeypatch
):
    scene = _scene(tmp_path, monkeypatch)
    # A stage-4a CLI froze this intent: it never selected another project's subnet.
    legacy = _discovery(scene.cloud, scene.journal, isolate_tables=True, prefixes=CROSS_PREFIXES)
    frozen = intent(_plan(legacy))
    assert "foreign-1" not in bound_subnets(frozen["infrastructure"])
    with scene.journal:
        scene.journal.begin_intent(frozen, approval="1" * 64)

    prepared = _prepare(legacy, prefixes=CROSS_PREFIXES)

    assert prepared.intent == frozen and prepared.pending is not None
    assert prepared.discovery.admitted_foreign == bound_subnets(frozen["infrastructure"])
    assert prepared.cross_project == ("foreign-1",)
    prepared.finish("1" * 64)
    # Gated before any effect, and again on the post-activation observation.
    assert scene.gates and set(scene.gates) == {("foreign-1",)}
    assert _foreign_updates(scene) == []
    assert scene.journal.transaction()["phase"] == "complete"

    # The operator's next apply selects the subnet of the other project and
    # copies the VPC default table for it.
    following = _prepare(legacy, prefixes=CROSS_PREFIXES)
    assert following.pending is None and following.discovery.admitted_foreign is None
    assert "foreign-1" in following.intent["conversions"]
    following.begin("2" * 64)
    following.finish("2" * 64)

    assert _foreign_updates(scene) == ["foreign-1"]
    foreign = next(item for item in scene.cloud.subnets if item.metadata.id == "foreign-1")
    assert foreign.metadata.parent_id == FOREIGN_PROJECT
    assert foreign.spec.route_table_id not in {"", "table-default"}
    assert scene.journal.transaction()["phase"] == "complete"


def test_resumed_plan_rechecks_iam_before_using_its_frozen_cross_project_target(
    tmp_path, monkeypatch, workload_iam
):
    scene = _scene(tmp_path, monkeypatch)
    discovery = _discovery(scene.cloud, scene.journal, isolate_tables=True, prefixes=CROSS_PREFIXES)
    prepared = _prepare(discovery, prefixes=CROSS_PREFIXES)
    prepared.begin("2" * 64)
    parents, calls = workload_iam
    parents[FOREIGN_PROJECT] = PermissionError()
    calls.clear()
    before = scene.journal.snapshot()

    with pytest.raises(RuntimeError, match="Cannot verify tenant"):
        _prepare(discovery, prefixes=CROSS_PREFIXES)

    assert calls == ["project-a", FOREIGN_PROJECT]
    assert scene.journal.snapshot() == before
    assert scene.platform.effects == []


@pytest.mark.usefixtures("workload_iam")
def test_route_effects_wait_for_every_gateway_to_support_other_projects(tmp_path, monkeypatch):
    scene = _scene(tmp_path, monkeypatch, capable=False)
    prepared = _prepare(
        _discovery(scene.cloud, scene.journal, isolate_tables=True, prefixes=CROSS_PREFIXES),
        prefixes=CROSS_PREFIXES,
    )
    assert "foreign-1" in prepared.intent["conversions"]
    prepared.begin("2" * 64)

    with pytest.raises(CrossProjectAgentRequired):
        prepared.finish("2" * 64)

    assert scene.gates == [("foreign-1",)]
    assert scene.platform.effects == []
    transaction = scene.journal.transaction()
    assert transaction["phase"] == "pending" and transaction["operations"] == {}


def test_a_single_project_vpc_never_contacts_a_gateway_for_the_gate(tmp_path, monkeypatch):
    scene = _world(tmp_path, monkeypatch.setattr, applied=False)
    probes = []
    monkeypatch.setattr(
        Discovery, "require_cross_project_agents", lambda self, ids: probes.append(ids)
    )
    prepared = _prepare_routes(_discovery(scene.cloud, scene.journal, isolate_tables=False))
    assert prepared.cross_project == ()
    prepared.begin("2" * 64)

    prepared.finish("2" * 64)

    assert probes == []
    assert scene.platform.effects


@pytest.mark.parametrize("capable", [True, False], ids=["capable", "older-gateway"])
def test_add_routes_local_gates_before_the_command_reserves_the_runtime_writer(
    monkeypatch, capable
):
    """``add-routes-local`` upgrades no gateway, so it gates before any reservation.

    ``OrdinaryCommand.begin`` enrolls credentials and, for an existing runtime
    owner, reserves its writer; an older gateway must refuse before that.
    """
    from types import SimpleNamespace as NS

    from nebius_vpngw.deploy import (
        apply_command,
        ordinary_command,
        ordinary_route_publication,
        ssh_push,
        vm_ha_lifecycle,
        vm_manager,
    )
    from nebius_vpngw.deploy import ordinary_route_command as module

    events = []

    class Journal:
        def __init__(self, project, gateway):
            pass

        def pending(self):
            return None

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def started(self, key):
            events.append("started")

        def verified(self, key, receipt):
            pass

        def complete(self):
            events.append("complete")

    def gate(subnet_ids):
        events.append(("gate", tuple(subnet_ids)))
        if not capable:
            raise CrossProjectAgentRequired("Gateway gateway-0 does not support it")

    prepared = NS(
        require_quota=lambda: None,
        require_detached_support=lambda: None,
        pending=None,
        required=True,
        cross_project=("foreign-1",),
        discovery=NS(require_cross_project_agents=gate),
        finish=lambda approval: events.append("finish") or {},
        connectivity_unknown=False,
    )
    command = NS(
        approval="a" * 64,
        plan=NS(effects=("routes",)),
        begin=lambda: events.append("begin"),
    )
    monkeypatch.setattr(vm_ha_lifecycle, "VMHAApplyLock", lambda **kw: Journal(None, None))
    monkeypatch.setattr(apply_command, "CommandJournal", Journal)
    monkeypatch.setattr(
        vm_manager,
        "VMManager",
        lambda *a, **kw: NS(inspect_ordinary_targets=lambda names: {}, close=lambda: None),
    )
    monkeypatch.setattr(ssh_push, "SSHPush", lambda **kw: None)
    monkeypatch.setattr(ordinary_route_publication, "inspect", lambda *a, **kw: None)
    monkeypatch.setattr(module, "prepare", lambda *a, **kw: prepared)
    monkeypatch.setattr(ordinary_command, "inspect", lambda *a, **kw: command)
    routes = NS(project_id="project", auth_token=None, _ssh_policy=None)
    deployment = NS(gateway_group=NS(name="gateway"), vm_ha=None, iter_instance_configs=lambda: ())

    def run():
        module.run(
            routes,
            deployment,
            {},
            summarize=False,
            force_copy=False,
            rollback_dir=None,
        )

    if capable:
        run()
        assert events == [("gate", ("foreign-1",)), "begin", "started", "finish", "complete"]
    else:
        with pytest.raises(CrossProjectAgentRequired):
            run()
        assert events == [("gate", ("foreign-1",))]


def test_pair_readiness_admits_what_the_deployed_routes_admit():
    """REQ-048: a deployment routed before stage 4b is checked as it was routed."""
    from types import SimpleNamespace as NS

    from nebius_vpngw.pair_readiness import _admitted_foreign

    def infrastructure(*subnets):
        return {"targets": [{"subnet_id": subnet} for subnet in subnets]}

    authority = {"binding": {"infrastructure": infrastructure("wl-1", "foreign-1")}}
    unused = NS(transaction=lambda: pytest.fail("the runtime binding decides"))
    assert _admitted_foreign(authority, unused) == {"wl-1", "foreign-1"}
    routed = NS(transaction=lambda: {"intent": {"infrastructure": infrastructure("wl-1")}})
    assert _admitted_foreign(None, routed) == {"wl-1"}
    assert _admitted_foreign(None, NS(transaction=lambda: None)) is None
