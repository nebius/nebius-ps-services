"""Stage 4a-i E6, E7 and E8 over the real planner, journal and executor.

The scenario is the stage-4a upgrade of ``test_ordinary_route_emptied_source``:
two selected subnets (``wl-1``, ``wl-3``) share the custom table ``table-wl1``.
The reviewed apply creates a private table for each, moves both and retires
vpngw's routes from the emptied source. Here the quota is read before approval
(a plan the quota cannot hold is refused before any effect, dry-run included),
and a permission or quota the cloud rejects while executing becomes a typed
cause that leaves the journal resumable.
"""

from __future__ import annotations

from contextlib import ExitStack
from copy import deepcopy
from types import SimpleNamespace as NS
from typing import Any

import grpc
import pytest
from nebius.api.nebius.vpc import v1 as vpc
from tests.sdk_boundary import cloud_client, serve
from tests.unit.test_nebius_quotas import (
    REGION,
    ROUTES,
    TABLES,
    TENANT,
    FakeQuotas,
    status_error,
)
from tests.unit.test_ordinary_route_emptied_source import (
    PRE_4A_ENFORCED_PLAN,
    PREFIXES,
    SHARED,
    _assert_converted_and_retired,
    _digests,
    _discovery,
    _plan,
    _Platform,
    _prepare,
    _subnet_named,
    _world,
    as_selected_by_e0ddd8ba,
)
from tests.unit.test_ordinary_route_infrastructure_identity import PROJECT
from tests.unit.test_ordinary_route_infrastructure_identity import _local as _base_local
from tests.unit.test_ordinary_route_plan import world  # noqa: F401

from nebius_vpngw import cli
from nebius_vpngw.apply_approval import digest
from nebius_vpngw.deploy import ordinary_apply, ordinary_route_command, ordinary_route_publication
from nebius_vpngw.deploy.apply_command import CommandJournal
from nebius_vpngw.deploy.apply_diagnostics import first_failure
from nebius_vpngw.deploy.ordinary_route_conversion import SOURCE_EMPTIED
from nebius_vpngw.deploy.ordinary_route_execute import execute
from nebius_vpngw.deploy.recovery import Invocation, RouteConversionBlocked, advice
from nebius_vpngw.deploy.replacement_cloud import Cloud, CloudOperationRejected
from nebius_vpngw.nebius.errors import SubmissionUncertain
from nebius_vpngw.nebius.prepared import PreparedRequest

APPROVAL = "2" * 64


@pytest.fixture(autouse=True)
def opted_in_projects(workload_iam):
    parents, _calls = workload_iam
    parents.update({PROJECT: (TENANT, REGION), "project-b": (TENANT, REGION)})


def _local(prefixes):
    config = _base_local(prefixes)
    config.update(tenant_id=TENANT, region_id=REGION)
    config["gateway_group"]["additional_workload_project_ids"] = ["project-b"]
    return config


class _Rejecting(_Platform):
    """The platform, refusing chosen request types until the test 'fixes' it."""

    def __init__(self, cloud: NS) -> None:
        super().__init__(cloud)
        self.reject: dict[str, grpc.StatusCode] = {}
        self.attempts: list[str] = []

    def mutate(self, request: Any, **kwargs: Any) -> NS:
        kind = type(request).__name__
        self.attempts.append(kind)
        if kind in self.reject:
            raise status_error(self.reject[kind])
        return super().mutate(request, **kwargs)


@pytest.fixture
def scene(tmp_path, monkeypatch):
    """The pre-4a deployment with a quota fake, on a platform that can reject."""

    return _scene(tmp_path, monkeypatch)


def _scene(tmp_path, monkeypatch, **options: Any) -> NS:
    quota = FakeQuotas()
    quota.install(monkeypatch.setattr)
    quota.set(TENANT, TABLES, limit=60, usage=17)
    quota.set(TENANT, ROUTES, limit=500, usage=40)
    scene = _world(tmp_path, monkeypatch.setattr, **options)
    # Re-install the platform's writes on one that can reject, over the same cloud.
    platform = _Rejecting(scene.cloud)
    platform.created = scene.platform.created
    platform.install(monkeypatch.setattr)
    scene.platform = platform
    scene.quota = quota
    scene.tmp = tmp_path
    scene.patch = monkeypatch
    return scene


def _manager(scene: NS) -> NS:
    return NS(
        project_id=PROJECT,
        auth_token=None,
        tenant_id=TENANT,
        region=REGION,
        region_id=REGION,
        _get_client=cloud_client,
        inspect_ordinary_targets=lambda names: {n: ("compute-1", "transport") for n in names},
        get_ha_instance=lambda _identifier: scene.cloud.compute,
    )


def _routes(scene: NS, *, check_quota: bool = True, journal: Any = None) -> Any:
    discovery = _discovery(scene.cloud, journal or scene.journal, isolate_tables=True)
    discovery.manager.tenant_id = TENANT
    discovery.manager.region = REGION
    return ordinary_route_command.prepare(
        discovery.manager,
        discovery.deployment,
        _local(PREFIXES),
        ssh_policy=None,
        runtime_changes=False,
        journal=discovery.journal,
        check_quota=check_quota,
    )


def _needed(scene: NS) -> tuple[int, int]:
    plan = _plan(_discovery(scene.cloud, scene.journal, isolate_tables=True))
    kinds = [record["type"] for record in plan["requests"].values()]
    return kinds.count("CreateRouteTableRequest"), kinds.count("CreateRouteRequest")


# --- E8: the review ----------------------------------------------------------------


def test_the_review_summarises_each_emptied_source_and_shows_the_quota(scene):
    tables, routes = _needed(scene)
    assert tables == 2 and routes > 0

    lines = _routes(scene).review_lines()

    # The per-subnet copy lines are kept as they were.
    copies = [line for line in lines if line.startswith("copy route table table-wl1 to a new")]
    assert len(copies) == 2
    assert all("preserve unrelated routes; reassign only subnets wl-" in line for line in copies)
    # One line per emptied source replaces the per-route generic lines.
    assert [line for line in lines if "retire" in line] == [
        "retire 2 vpngw-owned routes from route table table-wl1, "
        "which no subnet uses after the move"
    ]
    assert not [line for line in lines if line.startswith("retire owned route")]
    assert lines[-2:] == (
        f"route tables: +{tables} (tenant quota vpc.routetable.count in us-central1: "
        "17 of 60 used)",
        f"routes: +{routes} (tenant quota vpc.route.count in us-central1: 40 of 500 used)",
    )


def test_other_retire_lines_are_unchanged(scene):
    prepared = _routes(scene, check_quota=False)
    preview = deepcopy(prepared.preview)
    preview["requests"]["withdrawn"] = {
        "type": "DeleteRouteRequest",
        "reason": "bgp-withdrawn",
        "before": {"id": "route-9", "destination": "192.168.9.0/24", "parent_id": "table-x"},
    }
    prepared.preview = preview

    lines = prepared.review_lines()

    assert "retire owned route route-9 (192.168.9.0/24) from table table-x: bgp-withdrawn" in lines
    assert "retire 2 vpngw-owned routes from route table table-wl1" in "\n".join(lines)
    assert not any(SOURCE_EMPTIED in line for line in lines)


def test_one_route_in_an_emptied_source_reads_in_the_singular(scene):
    prepared = _routes(scene, check_quota=False)
    emptied = [key for key, record in prepared.preview["requests"].items() if record.get("reason")]
    prepared.preview = deepcopy(prepared.preview)
    for key in emptied[1:]:
        del prepared.preview["requests"][key]

    assert (
        "retire 1 vpngw-owned route from route table table-wl1, which no subnet uses after the move"
        in prepared.review_lines()
    )


def test_an_unreadable_quota_is_said_in_the_review_and_not_refused(scene):
    scene.quota.fail(TENANT, TABLES, grpc.StatusCode.PERMISSION_DENIED)
    scene.quota.fail(TENANT, ROUTES, grpc.StatusCode.NOT_FOUND)

    prepared = _routes(scene)

    lines = prepared.review_lines()
    assert lines[-2].endswith("(quota not readable)") and lines[-2].startswith("route tables: +2")
    assert lines[-1].endswith("(quota not readable)") and lines[-1].startswith("routes: +")
    prepared.require_quota()  # Never a refusal.


def test_nothing_is_read_unless_asked_and_a_no_op_plan_reads_nothing(scene):
    _routes(scene, check_quota=False)
    assert scene.quota.requests == []

    # Converted and retired: nothing left to create, no quota read, no lines.
    execute(
        cloud_client(),
        scene.journal,
        _plan(_discovery(scene.cloud, scene.journal, isolate_tables=True)),
        approval=APPROVAL,
        observe=_discovery(scene.cloud, scene.journal, isolate_tables=True).observe,
    )
    scene.quota.requests.clear()
    prepared = _routes(scene)
    assert not prepared.required and prepared.quota is None
    assert scene.quota.requests == []


# --- E6: the refusal ---------------------------------------------------------------


def _apply(scene: NS, *, dry_run: bool, supplied: str | None = None) -> Any:
    """The real ``_prepare_ordinary_apply`` over the scene; returns its result."""

    patch = scene.patch
    approvals: list[str] = []
    item = NS(
        noop=True,
        effects=[],
        digest="1" * 64,
        observation={"runtime_pending": None},
        manifest={"wheel_sha256": "a" * 64},
        close=lambda: None,
    )
    patch.setattr(ordinary_apply, "inspect_plan", lambda *args, **kwargs: item)
    patch.setattr(ordinary_route_publication, "inspect", lambda *args, **kwargs: None)
    patch.setattr(ordinary_route_command, "RouteJournal", lambda *args, **kwargs: scene.journal)
    patch.setattr(
        cli, "_approve_disruption", lambda digest, **kwargs: approvals.append(digest) or False
    )
    scene.approvals = approvals
    deployment = _discovery(scene.cloud, scene.journal, isolate_tables=True).deployment
    with ExitStack() as lifetimes:
        token = cli._VM_MANAGER_LIFETIMES.set(lifetimes)
        try:
            return cli._prepare_ordinary_apply(
                _manager(scene),
                NS(_ssh_policy=None),
                (NS(hostname="gateway-0", instance_index=0),),
                _local(PREFIXES),
                supplied=supplied,
                dry_run=dry_run,
                recreate=False,
                command_journal=CommandJournal(PROJECT, "gateway", root=scene.tmp / "command"),
                artifact_sha256="a" * 64,
                deployment=deployment,
            )
        finally:
            cli._VM_MANAGER_LIFETIMES.reset(token)


@pytest.mark.parametrize("dry_run", [False, True])
@pytest.mark.parametrize("exceeded", ["route-table-quota", "route-quota"])
def test_a_plan_the_quota_cannot_hold_is_refused_before_approval_and_any_effect(
    scene, capsys, dry_run, exceeded
):
    if exceeded == "route-table-quota":
        scene.quota.set(TENANT, TABLES, limit=18, usage=17)
    else:
        scene.quota.set(TENANT, ROUTES, limit=42, usage=40)
    journal_before = scene.journal.path.read_bytes()
    cloud_before = _digests(scene.cloud, SHARED)

    with pytest.raises(RouteConversionBlocked) as refused:
        _apply(scene, dry_run=dry_run)

    assert first_failure(refused.value).predicate == exceeded
    assert first_failure(refused.value).phase == "planning"
    # Before the approval prompt and before any cloud effect or journal write.
    assert scene.approvals == []
    assert scene.platform.effects == [] and scene.platform.attempts == []
    assert scene.journal.path.read_bytes() == journal_before
    assert _digests(scene.cloud, SHARED) == cloud_before
    # The refusal shows the same review, quota lines included, to a dry-run.
    output = " ".join(capsys.readouterr().out.split())
    assert "copy route table table-wl1 to a new private table" in output
    assert "route tables: +2 (tenant quota vpc.routetable.count in us-central1:" in output
    assert "Disruption plan digest" not in output


def test_the_refusal_names_its_corrective_actions(scene):
    scene.quota.set(TENANT, TABLES, limit=18, usage=17)
    with pytest.raises(RouteConversionBlocked) as refused:
        _apply(scene, dry_run=True)

    recovery = advice(Invocation("apply"), refused.value)

    assert recovery.reason_code == "route-table-quota"
    assert "vpc.routetable.count" in recovery.reason
    for action in ("Raise", "pre-create one isolated route table", "narrow gateway.local_prefixes"):
        assert action in recovery.next_action


@pytest.mark.parametrize("dry_run", [False, True])
def test_an_unreadable_quota_reaches_approval_and_shows_in_the_dry_run(scene, capsys, dry_run):
    scene.quota.fail(TENANT, TABLES, grpc.StatusCode.PERMISSION_DENIED)
    scene.quota.fail(TENANT, ROUTES, grpc.StatusCode.PERMISSION_DENIED)

    _plans, _targets, approved, command = _apply(scene, dry_run=dry_run)

    assert approved is False  # The approval prompt ran (and declined here).
    assert len(scene.approvals) == 1 and scene.approvals[0] == command.approval
    output = " ".join(capsys.readouterr().out.split())
    assert "route tables: +2 (quota not readable)" in output
    assert scene.platform.effects == []


def test_a_plan_that_fits_reaches_approval_with_the_quota_lines(scene, capsys):
    _plans, _targets, _approved, command = _apply(scene, dry_run=False)

    assert scene.approvals == [command.approval]
    output = " ".join(capsys.readouterr().out.split())
    assert "retire 2 vpngw-owned routes from route table table-wl1" in output
    assert "route tables: +2 (tenant quota vpc.routetable.count in us-central1: 17 of 60 used)" in (
        output
    )
    assert scene.platform.effects == []


def test_the_agent_never_reads_quota():
    from pathlib import Path

    import nebius_vpngw

    agent = Path(nebius_vpngw.__file__).parent / "agent"
    offenders = [
        path.name
        for path in agent.rglob("*.py")
        if any(
            word in path.read_text(encoding="utf-8")
            for word in ("nebius.quotas", "ordinary_route_quota", "ordinary_route_command")
        )
    ]
    assert offenders == []


# --- E7: typed failures while executing ---------------------------------------------


def _first_attempt(scene: NS) -> tuple[Any, dict]:
    discovery = _discovery(scene.cloud, scene.journal, isolate_tables=True)
    return discovery, _plan(discovery)


def _assert_forwarding_unchanged(scene: NS, before: dict[str, bytes]) -> None:
    # Every workload subnet still uses the table it used; the source is whole.
    assert _subnet_named(scene.cloud, "wl-1").spec.route_table_id == SHARED
    assert _subnet_named(scene.cloud, "wl-3").spec.route_table_id == SHARED
    assert _digests(scene.cloud, SHARED) == before
    assert list(scene.cloud.tables[SHARED].status.assignment.subnets) == ["wl-1", "wl-3"]
    assert set(scene.owned) <= set(scene.journal.inventory())


def _assert_resumable(scene: NS, label_kind: str) -> None:
    """No receipt was recorded for the rejected effect, and nothing is stuck."""
    transaction = scene.journal.transaction()
    assert transaction["phase"] == "pending" and transaction["plan"] is not None
    operations = transaction["operations"].values()
    assert {op["status"] for op in operations} <= {"settled"}
    assert label_kind not in [op["request_type"] for op in operations if op["status"] != "settled"]


def test_a_subnet_attach_denied_is_typed_keeps_the_copies_and_resumes_after_the_fix(scene):
    discovery, plan = _first_attempt(scene)
    before = _digests(scene.cloud, SHARED)
    scene.platform.reject["UpdateSubnetRequest"] = grpc.StatusCode.PERMISSION_DENIED

    with pytest.raises(RouteConversionBlocked) as denied:
        execute(cloud_client(), scene.journal, plan, approval=APPROVAL, observe=discovery.observe)

    failure = first_failure(denied.value)
    assert (failure.phase, failure.predicate) == (
        "ordinary-route-execute",
        "subnet-update-permission",
    )
    assert denied.value.__cause__ is None and denied.value.__suppress_context__
    # Both private copies exist, with their routes, and are journaled but unused.
    kinds = scene.platform.kinds()
    assert kinds.count("CreateRouteTableRequest") == 2 and "UpdateSubnetRequest" not in kinds
    copies = [table for table in scene.cloud.tables if table.startswith("table-copy-")]
    assert len(copies) == 2
    assert all(not scene.cloud.tables[t].status.assignment.subnets for t in copies)
    _assert_forwarding_unchanged(scene, before)
    assert "DeleteRouteRequest" not in kinds  # Nothing retired.
    _assert_resumable(scene, "UpdateSubnetRequest")
    assert not any(
        op["request_type"] == "UpdateSubnetRequest"
        for op in scene.journal.transaction()["operations"].values()
    )
    created = scene.platform.effects.copy()

    # Still denied: the next apply resumes, fails the same typed way, and adds nothing.
    prepared = _prepare(discovery)
    assert prepared.pending is not None and prepared.preview == plan
    with pytest.raises(RouteConversionBlocked):
        prepared.finish(APPROVAL)
    assert scene.platform.effects == created

    # The operator fixes the permission; the next apply resumes the same journal.
    scene.platform.reject.clear()
    prepared = _prepare(discovery)
    assert prepared.pending is not None and prepared.preview == plan
    prepared.finish(APPROVAL)

    # No table or route is created twice; the plan completes exactly.
    resumed = scene.platform.effects[len(created) :]
    assert {kind for kind, _ in resumed} == {"UpdateSubnetRequest", "DeleteRouteRequest"}
    assert scene.platform.kinds().count("CreateRouteTableRequest") == 2
    _assert_converted_and_retired(scene, before)
    assert all(
        op["status"] == "settled" for op in scene.journal.transaction()["operations"].values()
    )


def test_a_denied_attach_shows_its_corrective_action(scene):
    discovery, plan = _first_attempt(scene)
    scene.platform.reject["UpdateSubnetRequest"] = grpc.StatusCode.PERMISSION_DENIED
    with pytest.raises(RouteConversionBlocked) as denied:
        execute(cloud_client(), scene.journal, plan, approval=APPROVAL, observe=discovery.observe)

    recovery = advice(Invocation("apply"), denied.value)

    # Not misread as a provider authentication failure.
    assert recovery.reason_code == "subnet-update-permission"
    assert "update the workload subnets" in recovery.next_action
    assert "resumes from them" in recovery.next_action


def test_a_second_attach_denied_leaves_the_first_move_exact_and_resumes(scene):
    discovery, plan = _first_attempt(scene)
    before = _digests(scene.cloud, SHARED)
    allowed = []
    original = scene.platform.mutate

    def deny_second(request: Any, **kwargs: Any) -> NS:
        if type(request).__name__ == "UpdateSubnetRequest":
            if allowed:
                raise status_error(grpc.StatusCode.PERMISSION_DENIED)
            allowed.append(request.metadata.id)
        return original(request, **kwargs)

    scene.platform.mutate = deny_second  # type: ignore[method-assign]
    scene.platform.install(scene.patch.setattr)

    with pytest.raises(RouteConversionBlocked):
        execute(cloud_client(), scene.journal, plan, approval=APPROVAL, observe=discovery.observe)

    # One subnet moved onto an identical copy; the other did not. The source
    # keeps its consumer, so nothing was retired.
    assert len(allowed) == 1
    moved = _subnet_named(scene.cloud, allowed[0]).spec.route_table_id
    assert moved.startswith("table-copy-")
    assert "DeleteRouteRequest" not in scene.platform.kinds()
    assert _digests(scene.cloud, SHARED) == before

    scene.platform.mutate = original  # type: ignore[method-assign]
    scene.platform.install(scene.patch.setattr)
    _prepare(discovery).finish(APPROVAL)
    _assert_converted_and_retired(scene, before)


def test_a_table_create_over_quota_is_typed_journaled_and_resumes_after_the_fix(scene):
    discovery, plan = _first_attempt(scene)
    before = _digests(scene.cloud, SHARED)
    # The first table is created; the second is refused.
    refused = []
    original = scene.platform.mutate

    def refuse_second_table(request: Any, **kwargs: Any) -> NS:
        if type(request).__name__ == "CreateRouteTableRequest":
            if len([k for k, _ in scene.platform.effects if k == "CreateRouteTableRequest"]) == 1:
                refused.append(request.metadata.name)
                raise status_error(grpc.StatusCode.RESOURCE_EXHAUSTED)
        return original(request, **kwargs)

    scene.platform.mutate = refuse_second_table  # type: ignore[method-assign]
    scene.platform.install(scene.patch.setattr)

    with pytest.raises(RouteConversionBlocked) as exceeded:
        execute(cloud_client(), scene.journal, plan, approval=APPROVAL, observe=discovery.observe)

    failure = first_failure(exceeded.value)
    assert (failure.phase, failure.predicate) == ("ordinary-route-execute", "route-table-quota")
    assert len(refused) == 1
    assert scene.platform.kinds() == ["CreateRouteTableRequest"]
    _assert_forwarding_unchanged(scene, before)
    # The rejected create is not a receipt, and certainly not a settled one.
    transaction = scene.journal.transaction()
    assert transaction["phase"] == "pending"
    assert [op["request_type"] for op in transaction["operations"].values()] == [
        "CreateRouteTableRequest"
    ]
    assert [op["status"] for op in transaction["operations"].values()] == ["settled"]
    assert transaction["verified"] and len(transaction["verified"]) == 1

    recovery = advice(Invocation("apply"), exceeded.value)
    assert recovery.reason_code == "route-table-quota"
    assert "Raise the tenant's route table quota" in recovery.next_action

    # Resume while the review (not the executor) sees the remaining need only.
    scene.platform.mutate = original  # type: ignore[method-assign]
    scene.platform.install(scene.patch.setattr)
    prepared = _routes(scene)
    assert prepared.pending is not None
    assert [(item.noun, item.needed) for item in prepared.quota.items][0] == ("route tables", 1)
    prepared.require_quota()
    prepared.finish(APPROVAL)

    assert scene.platform.kinds().count("CreateRouteTableRequest") == 2
    _assert_converted_and_retired(scene, before)


@pytest.mark.parametrize("holder", ["stray", "observed", "unreadable"])
def test_a_copy_name_another_table_holds_is_typed_unless_the_plan_observed_it(
    scene, monkeypatch, holder
):
    """ALREADY_EXISTS on a copy's first submission is `route-table-name-taken`.

    Nothing was created, so the receipt is dropped and the rerun resumes once the
    table holding the name is removed or renamed. A name held by a table the plan
    observed (a plan frozen before per-conversion copy names, refused for the
    subnet's own earlier copy) keeps its terminal receipt for the apply replan,
    as does a holder that cannot be read.
    """
    from nebius_vpngw.deploy import ordinary_route_settlement

    def held(_sdk, transaction):
        [record] = transaction["operations"].values()
        assert record["failure"]["code"] == "ALREADY_EXISTS"
        if holder == "unreadable":
            raise RuntimeError("route table name read failed")
        return holder == "observed"

    monkeypatch.setattr(ordinary_route_settlement, "name_held_before", held)
    discovery, plan = _first_attempt(scene)
    before = _digests(scene.cloud, SHARED)
    refused: list[str] = []
    original = scene.platform.mutate

    def refuse_second_table(request: Any, **kwargs: Any) -> NS:
        if type(request).__name__ == "CreateRouteTableRequest":
            if len([k for k, _ in scene.platform.effects if k == "CreateRouteTableRequest"]) == 1:
                refused.append(request.metadata.name)
                raise status_error(grpc.StatusCode.ALREADY_EXISTS)
        return original(request, **kwargs)

    scene.platform.mutate = refuse_second_table  # type: ignore[method-assign]
    scene.platform.install(scene.patch.setattr)

    if holder != "stray":
        with pytest.raises(CloudOperationRejected) as kept:
            execute(
                cloud_client(), scene.journal, plan, approval=APPROVAL, observe=discovery.observe
            )
        assert not isinstance(kept.value, RouteConversionBlocked)
        statuses = [op["status"] for op in scene.journal.transaction()["operations"].values()]
        assert sorted(statuses) == ["rejected", "settled"]
        _assert_forwarding_unchanged(scene, before)
        return

    with pytest.raises(RouteConversionBlocked) as taken:
        execute(cloud_client(), scene.journal, plan, approval=APPROVAL, observe=discovery.observe)

    failure = first_failure(taken.value)
    assert (failure.phase, failure.predicate) == (
        "ordinary-route-execute",
        "route-table-name-taken",
    )
    assert f"Route table name: {refused[0]}." in str(taken.value)
    _assert_forwarding_unchanged(scene, before)
    _assert_resumable(scene, "CreateRouteTableRequest")
    recovery = advice(Invocation("apply"), taken.value)
    assert recovery.reason_code == "route-table-name-taken"
    assert "If no subnet uses it" in recovery.next_action

    # The holder is removed: the rerun resumes the same plan and completes.
    scene.platform.mutate = original  # type: ignore[method-assign]
    scene.platform.install(scene.patch.setattr)
    _prepare(discovery).finish(APPROVAL)
    assert scene.platform.kinds().count("CreateRouteTableRequest") == 2
    _assert_converted_and_retired(scene, before)


def test_a_route_create_over_quota_is_typed_as_route_quota_and_resumes(scene):
    discovery, plan = _first_attempt(scene)
    before = _digests(scene.cloud, SHARED)
    original = scene.platform.mutate
    seen = []

    def refuse_a_route(request: Any, **kwargs: Any) -> NS:
        if type(request).__name__ == "CreateRouteRequest" and not seen:
            seen.append(request.metadata.name)
            raise status_error(grpc.StatusCode.RESOURCE_EXHAUSTED)
        return original(request, **kwargs)

    scene.platform.mutate = refuse_a_route  # type: ignore[method-assign]
    scene.platform.install(scene.patch.setattr)

    with pytest.raises(RouteConversionBlocked) as exceeded:
        execute(cloud_client(), scene.journal, plan, approval=APPROVAL, observe=discovery.observe)

    assert first_failure(exceeded.value).predicate == "route-quota"
    assert scene.platform.kinds().count("CreateRouteTableRequest") == 2
    assert "CreateRouteRequest" not in scene.platform.kinds()
    _assert_forwarding_unchanged(scene, before)
    _assert_resumable(scene, "CreateRouteRequest")

    prepared = _routes(scene)
    assert [item.noun for item in prepared.quota.items] == ["routes"]
    prepared.finish(APPROVAL)

    assert scene.platform.kinds().count("CreateRouteTableRequest") == 2
    _assert_converted_and_retired(scene, before)


def test_an_uncertain_failure_is_still_replayed_not_typed(scene):
    # A rejection is typed only when the cloud proved it refused the effect.
    discovery, plan = _first_attempt(scene)
    before = _digests(scene.cloud, SHARED)
    scene.platform.lose = "UpdateSubnetRequest"

    with pytest.raises(TimeoutError):
        execute(cloud_client(), scene.journal, plan, approval=APPROVAL, observe=discovery.observe)

    _prepare(discovery).finish(APPROVAL)
    _assert_converted_and_retired(scene, before)


@pytest.mark.parametrize("selected", ["4a", "pre-4a"])
def test_a_replayed_create_refused_for_quota_stays_uncertain_and_resumes(
    tmp_path, monkeypatch, selected
):
    """RESOURCE_EXHAUSTED is a typed rejection only for a request's first submission.

    The first table creation's transport fails before it is sent, so the
    cloud may or may not have it: a later replay refused for quota cannot
    prove the original had no effect, and stays uncertain (``intent``) as on
    every other path. The apply after the quota is raised completes. The same
    holds for a conversion plan e0ddd8ba selected and started before the
    upgrade, resumed by this release.
    """
    scene = _scene(tmp_path, monkeypatch, redistributed=selected == "4a")
    if selected == "4a":
        discovery = _discovery(scene.cloud, scene.journal, isolate_tables=True)
        plan = _plan(discovery)
    else:
        # The earlier rule selects exactly what e0ddd8ba selected.
        plan = as_selected_by_e0ddd8ba(
            _plan(_discovery(scene.cloud, scene.journal, isolate_tables=False, enforced=True))
        )
        assert digest(plan) == PRE_4A_ENFORCED_PLAN
        discovery = _discovery(scene.cloud, scene.journal, isolate_tables=True, enforced=True)
    before = _digests(scene.cloud, SHARED)
    scene.platform.fail = "CreateRouteTableRequest"

    with pytest.raises(SubmissionUncertain):
        execute(cloud_client(), scene.journal, plan, approval=APPROVAL, observe=discovery.observe)
    (record,) = scene.journal.transaction()["operations"].values()
    assert record["status"] == "intent" and record["submission_count"] == 1

    # The next apply replays the creation; the cloud refuses it for quota.
    scene.platform.reject["CreateRouteTableRequest"] = grpc.StatusCode.RESOURCE_EXHAUSTED
    for _attempt in range(2):
        prepared = _prepare(discovery, enforced=selected == "pre-4a")
        assert prepared.pending is not None and prepared.preview == plan
        with pytest.raises(SubmissionUncertain) as refused:
            prepared.finish(APPROVAL)
        assert refused.value.code == "RESOURCE_EXHAUSTED"
        assert not isinstance(refused.value, (CloudOperationRejected, RouteConversionBlocked))
        (record,) = scene.journal.transaction()["operations"].values()
        assert record["status"] == "intent" and "failure" not in record
    _assert_forwarding_unchanged(scene, before)

    # The quota is raised: the next apply replays the same key and completes.
    scene.platform.reject.clear()
    _prepare(discovery, enforced=selected == "pre-4a").finish(APPROVAL)

    transaction = scene.journal.transaction()
    assert transaction["phase"] == "complete" and transaction["plan"] == plan
    assert scene.platform.kinds().count("CreateRouteTableRequest") == 2
    if selected == "4a":
        _assert_converted_and_retired(scene, before)
    else:
        # Released exactly as frozen: no retirement.
        assert "DeleteRouteRequest" not in scene.platform.kinds()
        assert _digests(scene.cloud, SHARED) == before


@pytest.mark.parametrize(
    "request_type, code",
    [
        ("UpdateSubnetRequest", grpc.StatusCode.RESOURCE_EXHAUSTED),
        ("DeleteRouteRequest", grpc.StatusCode.RESOURCE_EXHAUSTED),
        ("CreateRouteTableRequest", grpc.StatusCode.PERMISSION_DENIED),
    ],
)
def test_other_effects_and_codes_keep_their_existing_classification(scene, request_type, code):
    discovery, plan = _first_attempt(scene)
    scene.platform.reject[request_type] = code

    with pytest.raises(Exception) as raised:
        execute(cloud_client(), scene.journal, plan, approval=APPROVAL, observe=discovery.observe)

    assert not isinstance(raised.value, RouteConversionBlocked)
    operations = scene.journal.transaction()["operations"].values()
    if code is grpc.StatusCode.PERMISSION_DENIED:
        # Terminal and kept, exactly as before (review a successor).
        assert isinstance(raised.value, CloudOperationRejected)
        assert [op["status"] for op in operations if op["status"] != "settled"] == ["rejected"]
    else:
        # Uncertain, exactly as before. Retain the status and intent receipt.
        assert isinstance(raised.value, SubmissionUncertain)
        assert raised.value.code == "RESOURCE_EXHAUSTED"
        assert [op["status"] for op in operations if op["status"] != "settled"] == ["intent"]


# --- the cloud's own classification is unchanged unless an owner opts in -------------


class _Journal:
    project, gateway = "project-a", "gateway"

    def __init__(self) -> None:
        self.state: dict[str, Any] = {
            "transaction": {"approval": "a" * 64, "member": 0, "operations": {}}
        }
        self.saves = 0

    def save(self) -> None:
        self.saves += 1


@pytest.mark.parametrize("opt_in", [False, True])
def test_resource_exhausted_is_terminal_only_for_an_owner_that_opts_in(opt_in, monkeypatch):
    journal = _Journal()
    cloud = Cloud(
        cloud_client(),
        journal,
        terminal_rejections={"CreateRouteTableRequest": frozenset({"RESOURCE_EXHAUSTED"})}
        if opt_in
        else None,
    )
    request = PreparedRequest(vpc.CreateRouteTableRequest(metadata=NS_METADATA))

    def submit(_request: Any, **_kwargs: Any) -> Any:
        raise status_error(grpc.StatusCode.RESOURCE_EXHAUSTED)

    serve(monkeypatch, submit)
    if opt_in:
        with pytest.raises(CloudOperationRejected):
            cloud.mutate("create-table", request)
        (record,) = cloud.records.values()
        assert record["status"] == "rejected"
        assert record["failure"] == {"kind": "request", "code": "RESOURCE_EXHAUSTED"}
    else:
        with pytest.raises(SubmissionUncertain):
            cloud.mutate("create-table", request)
        (record,) = cloud.records.values()
        assert record["status"] == "intent"


NS_METADATA = vpc.CreateRouteTableRequest().metadata.__class__(parent_id="project-a", name="t")
