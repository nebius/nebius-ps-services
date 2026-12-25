import json
import subprocess
import sys
from types import SimpleNamespace as NS

import pytest
from nebius.api.nebius.common.v1 import ResourceMetadata
from nebius.api.nebius.vpc import v1 as vpc
from tests.sdk_boundary import cloud_client

from nebius_vpngw.deploy.ordinary_route_ownership import RouteJournal, labels, owned, read_ownership
from nebius_vpngw.deploy.ordinary_route_plan import request_record
from nebius_vpngw.deploy.replacement_cloud import Cloud
from nebius_vpngw.handoff_bootstrap import streamed_source
from nebius_vpngw.nebius import observations
from nebius_vpngw.nebius.mutations import clone_nebius_sdk_message, message_digest
from nebius_vpngw.nebius.observations import ObservedRoute
from nebius_vpngw.nebius.prepared import PreparedRequest, message


def _seen(route: vpc.Route) -> ObservedRoute:
    """The route observation discovery lists for this generated read."""
    return observations.route(route, retain_source=True)


@pytest.fixture
def route_case(tmp_path, monkeypatch):
    journal = RouteJournal("project", "gateway", root=tmp_path / "routes")
    request = PreparedRequest(
        vpc.CreateRouteRequest(
            metadata=ResourceMetadata(
                name="vpngw-route",
                parent_id="table",
                labels=labels("project", "gateway", "table", "192.168.0.0/24", 0),
            ),
            spec=vpc.RouteSpec(
                destination=vpc.DestinationMatch(cidr="192.168.0.0/24"),
                next_hop=vpc.NextHop(allocation=vpc.AllocationNextHop(id="allocation")),
            ),
        )
    )
    route = vpc.Route(
        metadata=ResourceMetadata(
            id="route",
            parent_id="table",
            name="vpngw-route",
            resource_version=1,
            labels=dict(request.facts.labels),
        ),
        spec=clone_nebius_sdk_message(message(request).spec),
    )
    state = NS(keys=[], route=route, lose_receipt=False, effects=0, operation=None)

    def create(current, **kwargs):
        assert message_digest(current) == request.sha256
        key = dict(kwargs["metadata"])["x-idempotency-key"]
        state.keys.append(key)
        if state.operation is None:
            state.effects += 1
            state.operation = NS(
                id="operation",
                resource_id="route",
                done=lambda: True,
                successful=lambda: True,
                sync_wait=lambda **kwargs: None,
            )

        def wait():
            if state.lose_receipt:
                state.lose_receipt = False
                raise TimeoutError("response lost after creation")
            return state.operation

        return NS(wait=wait)

    monkeypatch.setattr(vpc, "RouteServiceClient", lambda _sdk: NS(create=create))
    plan = {
        "project": "project",
        "gateway": "gateway",
        "policy": {},
        "infrastructure": {},
        "allocations": {},
        "active_tables": ["table"],
        "observed": {},
        "ownership": {},
        "conversions": {},
        "released": [],
        "options": {"force_copy": False},
        "requests": {"create": request_record(request)},
    }
    return journal, request, plan, state, create


def test_names_labels_and_matching_destinations_never_adopt_external_routes(route_case):
    journal, _request, _plan, state, _create = route_case
    assert not owned(_seen(state.route), {}, project="project", gateway="gateway")
    assert read_ownership("project", "gateway", root=journal.root) == {}
    assert not journal.root.exists()


def test_unsubmitted_retirement_requires_lock_and_exact_snapshot(route_case):
    journal, _request, plan, _state, _create = route_case
    with journal:
        journal.begin(plan, approval="a" * 64)
    expected = journal.snapshot()
    before = journal.path.read_bytes()
    with pytest.raises(RuntimeError, match="exactly unsubmitted"):
        journal.retire_unsubmitted(expected)
    with journal, pytest.raises(RuntimeError, match="exactly unsubmitted"):
        journal.retire_unsubmitted({**expected, "revision": expected["revision"] + 1})
    assert journal.path.read_bytes() == before


@pytest.mark.parametrize("progress", ["intent", "settled", "verified"])
def test_unsubmitted_retirement_never_discards_effect_provenance(route_case, progress):
    journal, request, plan, state, create = route_case
    with journal:
        journal.begin(plan, approval="a" * 64)
        if progress == "verified":
            journal.state["transaction"]["verified"].append("create")
            journal.save()
        else:
            cloud = Cloud(cloud_client(), journal)
            if progress == "intent":
                cloud.admit_request = lambda request: (_ for _ in ()).throw(
                    RuntimeError("admission changed")
                )
                with pytest.raises(RuntimeError, match="admission changed"):
                    cloud.mutate("create", request)
                assert state.effects == 0
            else:
                cloud.mutate("create", request)
    expected = journal.snapshot()
    before = journal.path.read_bytes()
    with journal, pytest.raises(RuntimeError, match="exactly unsubmitted"):
        journal.retire_unsubmitted(expected)
    assert journal.path.read_bytes() == before


def test_successful_creation_and_exact_readback_are_both_required(route_case):
    journal, request, plan, state, create = route_case
    with journal:
        journal.begin(plan, approval="a" * 64)
        cloud = Cloud(cloud_client(), journal)
        with pytest.raises(RuntimeError, match="receipt"):
            journal.created(cloud, "create", _seen(state.route), index=0)
        cloud.mutate("create", request)
        foreign = clone_nebius_sdk_message(state.route)
        foreign.spec.description = "changed independently"
        with pytest.raises(RuntimeError, match="request"):
            journal.created(cloud, "create", _seen(foreign), index=0)
        assert journal.state["bindings"] == {}
        journal.created(cloud, "create", _seen(state.route), index=0)
        before = journal.path.read_bytes()
        journal.created(cloud, "create", _seen(state.route), index=0)
        assert journal.path.read_bytes() == before
    assert owned(_seen(state.route), journal.inventory(), project="project", gateway="gateway")
    assert state.effects == 1
    assert journal.path.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("settled", [False, True])
@pytest.mark.parametrize("corrupt", [False, True])
def test_streamed_admission_validates_saved_route_plan_without_installed_package(
    route_case, settled, corrupt
):
    journal, request, plan, state, create = route_case
    with journal:
        journal.begin(plan, approval="a" * 64)
        if settled:
            cloud = Cloud(cloud_client(), journal)
            cloud.mutate("create", request)
            journal.created(cloud, "create", _seen(state.route), index=0)
    value = journal.snapshot()
    if corrupt:
        if settled:
            operation = next(iter(value["transaction"]["operations"].values()))
            operation["request_sha256"] = "0" * 64
        else:
            value["transaction"]["intent"]["gateway"] = "another-gateway"
    source = (
        streamed_source()
        + f"""
import json
from nebius_vpngw.deploy.ordinary_route_ownership import RouteJournal
value = json.loads({json.dumps(value)!r})
try:
    RouteJournal('project', 'gateway').validate(value)
except ValueError:
    assert {corrupt!r}, 'valid route evidence was rejected'
else:
    assert not {corrupt!r}, 'changed route authority was accepted'
print('validated')
"""
    )
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-"],
        input=source,
        text=True,
        capture_output=True,
        timeout=15,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "validated"


@pytest.mark.parametrize("point", ["accepted-response", "before-ledger"])
def test_interruption_settles_original_create_before_recording_ownership(route_case, point):
    journal, request, plan, state, create = route_case
    with journal:
        journal.begin(plan, approval="a" * 64)
        state.lose_receipt = point == "accepted-response"
        cloud = Cloud(cloud_client(), journal)
        if state.lose_receipt:
            with pytest.raises(TimeoutError):
                cloud.mutate("create", request)
        else:
            cloud.mutate("create", request)
    assert journal.inventory() == {}
    with journal:
        journal.begin(plan, approval="a" * 64)
        cloud = Cloud(cloud_client(), journal)
        cloud.settle()
        journal.created(cloud, "create", _seen(state.route), index=0)
    assert state.effects == 1
    assert len(set(state.keys)) == 1
    assert owned(_seen(state.route), journal.inventory(), project="project", gateway="gateway")


@pytest.mark.parametrize("change", ["id", "table", "labels", "target", "name"])
def test_changed_route_cannot_reuse_ledger_authority(route_case, change):
    journal, request, plan, state, create = route_case
    with journal:
        journal.begin(plan, approval="a" * 64)
        cloud = Cloud(cloud_client(), journal)
        cloud.mutate("create", request)
        journal.created(cloud, "create", _seen(state.route), index=0)
    other = clone_nebius_sdk_message(state.route)
    if change == "id":
        other.metadata.id = "other"
        assert not owned(_seen(other), journal.inventory(), project="project", gateway="gateway")
        return
    if change == "table":
        other.metadata.parent_id = "another-table"
    elif change == "labels":
        other.metadata.labels = {}
    elif change == "target":
        other.spec.next_hop.allocation.id = "another-target"
    else:
        other.metadata.name = "renamed"
    with pytest.raises(RuntimeError, match="authority"):
        owned(_seen(other), journal.inventory(), project="project", gateway="gateway")


def test_dry_noop_creates_no_route_journal(route_case):
    journal, _request, _plan, _state, _create = route_case
    assert journal.snapshot() is None
    assert not journal.root.exists()


def test_complete_transaction_requires_each_exact_settled_operation_receipt(route_case):
    from copy import deepcopy

    journal, _request, plan, _state, _create = route_case
    with journal:
        journal.begin(plan, approval="a" * 64)
    forged = deepcopy(journal.snapshot())
    forged["transaction"]["phase"] = "complete"
    forged["transaction"]["verified"] = list(plan["requests"])
    assert forged["transaction"]["operations"] == {}
    with pytest.raises(ValueError, match="invalid"):
        journal.validate(forged)
