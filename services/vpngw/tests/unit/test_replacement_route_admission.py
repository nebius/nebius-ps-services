"""Replacement route effects replay only through their owner's admission.

A route deletion has no compare-and-swap, so an interrupted one is replayed
only after the route owner rechecks the approved route and, with runtime
routes, that both route writers are excluded. Earlier recovery steps, such as
SSH trust resolution on resume, settle Compute receipts and leave route
receipts to that owner. Compute creation receipts record no request type, so
the owner classifies receipts by its own label binding.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import pytest
from test_cloud_receipt_identity import Provider
from test_nebius_route_observations import _route
from test_replacement import plan
from tests.sdk_boundary import cloud_client
from tests.unit.test_ordinary_credential_recovery import recovery  # noqa: F401
from tests.unit.test_replacement_runtime_routes import transfer  # noqa: F401

from nebius_vpngw.deploy import replacement_routes, replacement_trust
from nebius_vpngw.deploy import replacement_runtime_routes as runtime
from nebius_vpngw.deploy.ordinary_route_plan import request_record
from nebius_vpngw.deploy.replacement import STEPS, Journal, digest
from nebius_vpngw.deploy.replacement_cloud import Cloud
from nebius_vpngw.deploy.replacement_ordinary import OrdinaryReplacement
from nebius_vpngw.nebius import compute_requests, observations
from nebius_vpngw.nebius.errors import NebiusOperationTimeout
from nebius_vpngw.nebius.network_requests import copy_route, delete_route


def _submits(provider: Provider) -> list[Any]:
    return [call for call in provider.calls if call[0] == "submit"]


def _approved_route(allocation: str, monkeypatch: pytest.MonkeyPatch) -> tuple[Any, dict]:
    """An inventoried route via ``allocation``, its member's primary allocation."""
    route = observations.route(_route(allocation_id=allocation), retain_source=True)
    snapshot = replacement_routes.snapshot(route)
    item = {
        **snapshot,
        "revision": route.resource_version,
        "ownership": {"snapshot": snapshot},
        "create": request_record(
            copy_route(route), table_scope={"network": "network", "consumers": []}
        ),
    }
    monkeypatch.setattr(replacement_routes, "_get", lambda *_: route)
    monkeypatch.setattr(
        replacement_routes, "_table_scope", lambda *_: {"network": "network", "consumers": []}
    )
    monkeypatch.setattr(replacement_routes, "candidate_primary", lambda *_: "candidate")
    monkeypatch.setattr(Cloud, "require_stopped", lambda *_: None)
    monkeypatch.setattr(
        replacement_routes,
        "RouteJournal",
        lambda *_: SimpleNamespace(inventory=lambda: {route.id: item["ownership"]}),
    )
    return route, item


def _interrupted_deletion(root: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """An approved deletion whose acknowledgement was lost during activation."""
    route, item = _approved_route(plan().members[0].primary_allocations[0], monkeypatch)
    desired = replace(plan(), routes=(item,))
    provider = Provider(monkeypatch, mode="lose")
    with Journal(desired.project_id, desired.gateway_name, root=root) as journal:
        journal.start(desired, digest(desired.mapping()))
        journal.state["transaction"].update(step=STEPS.index("activate"), pending="activate")
        journal.save()
        with pytest.raises(NebiusOperationTimeout):
            Cloud(cloud_client(), journal).mutate(
                "retire-route-" + route.id, delete_route(route.id)
            )
        (record,) = journal.state["transaction"]["operations"].values()
        assert record["status"] == "intent"
    return SimpleNamespace(
        desired=desired, provider=provider, route=route, first=_submits(provider)
    )


@pytest.mark.parametrize("drift", [True, False], ids=["drifted", "unchanged"])
def test_trust_resolution_leaves_route_replay_to_its_owner(tmp_path, monkeypatch, drift):
    root = tmp_path / "journal"
    s = _interrupted_deletion(root, monkeypatch)
    s.provider.calls.clear()
    s.provider.mode, s.provider.resource = "complete", s.route.id
    current = replace(s.route, resource_version=s.route.resource_version + 1) if drift else s.route
    get = Mock(return_value=current)
    monkeypatch.setattr(replacement_routes, "_get", get)
    discovery = Mock(side_effect=RuntimeError("first SSH discovery read"))
    with Journal(s.desired.project_id, s.desired.gateway_name, root=root) as journal:
        with monkeypatch.context() as patch:
            patch.setattr(Cloud, "get_instance", discovery)
            with pytest.raises(RuntimeError, match="first SSH discovery read"):
                replacement_trust.resolve(SimpleNamespace(_get_client=cloud_client), journal, None)
        # Trust resolution reached SSH discovery without any route effect or check.
        assert discovery.call_count == 1 and get.call_count == 0 and s.provider.calls == []
        owner = SimpleNamespace(services=cloud_client())
        if drift:
            with pytest.raises(RuntimeError, match="route changed before replacement deletion"):
                OrdinaryReplacement.settle(owner, journal)
            assert s.provider.calls == []
            (record,) = journal.state["transaction"]["operations"].values()
            assert record["status"] == "intent"
        else:
            OrdinaryReplacement.settle(owner, journal)
            # The approved recovery replays once, with the original key.
            assert _submits(s.provider) == s.first
            (record,) = journal.state["transaction"]["operations"].values()
            assert record["status"] == "settled" and record["resource_id"] == s.route.id
    assert get.call_count == (1 if drift else 2)


def test_indirect_settlement_never_replays_an_unadmitted_route_effect(tmp_path, monkeypatch):
    root = tmp_path / "journal"
    s = _interrupted_deletion(root, monkeypatch)
    s.provider.calls.clear()
    s.provider.mode = "complete"
    get = Mock(side_effect=AssertionError("route read outside its owner"))
    monkeypatch.setattr(replacement_routes, "_get", get)
    with Journal(s.desired.project_id, s.desired.gateway_name, root=root) as journal:
        cloud = Cloud(cloud_client(), journal)
        cloud.settle()
        assert cloud.completed("retire-compute") is None
        with pytest.raises(RuntimeError, match="unresolved"):
            cloud.mutate("stop-old", compute_requests.stop_instance("compute-old"))
        (record,) = journal.state["transaction"]["operations"].values()
        assert record["status"] == "intent"
    assert s.provider.calls == [] and get.call_count == 0


# --- runtime route replacement with private Compute creation -------------------


def _candidate_request(journal: Journal, member: Any, cloud: Cloud) -> Any:
    interface = compute_requests.NetworkInterfaceIntent(
        "eth0", "subnet-a", "management-a", None, ("sg-customer",)
    )
    return compute_requests.instance(
        project=journal.project,
        name=member.candidate_name,
        platform="cpu-d3",
        preset="2vcpu-8gb",
        disk_id="disk-new",
        interfaces=[interface],
        cloud_init="#cloud-config\nprivate-bootstrap-text\n",
        labels=cloud.labels(member.logical_name, "candidate"),
    )


@pytest.mark.parametrize("mode", ["lose", "delay", "complete"])
def test_runtime_route_settlement_accepts_private_creation_receipts(transfer, monkeypatch, mode):  # noqa: F811
    s = transfer
    provider = Provider(monkeypatch, mode=mode)
    provider.resource = "compute-new"
    with s.journal as journal:
        cloud = Cloud(s.owner.services, journal)
        try:
            cloud.mutate("create-candidate", _candidate_request(journal, s.member, cloud))
        except (TimeoutError, RuntimeError):
            pass
        (record,) = cloud.records.values()
        status = record["status"]
    assert status == {"lose": "intent", "delay": "accepted", "complete": "settled"}[mode]
    assert "request_type" not in record and "request_metadata" not in record
    provider.mode = "complete"
    provider.calls.clear()
    with s.journal as journal:
        OrdinaryReplacement.settle(s.owner, journal)
        (record,) = journal.state["transaction"]["operations"].values()
    text = s.journal.path.read_text()
    assert "private-bootstrap-text" not in text
    if mode == "lose":
        # Creation is never resubmitted from private data; its owner retries it.
        assert provider.calls == [] and record["status"] == "intent"
    elif mode == "delay":
        assert provider.calls == [
            ("service", ".nebius.compute.v1.InstanceService"),
            ("poll", "operation-1"),
        ]
        assert record["status"] == "settled" and record["resource_id"] == "compute-new"
    else:
        assert provider.calls == []


def _runtime_routes(s: Any, root: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """The transfer fixture's runtime plan with one approved route to rebind."""
    route, item = _approved_route(s.member.primary_allocations[0], monkeypatch)
    desired = replace(s.desired, routes=(item,))
    journal = Journal(desired.project_id, desired.gateway_name, root=root)
    with journal:
        journal.start(desired, digest(desired.mapping()))
    return route, desired, journal


def _order_receipts(journal: Journal, first: str) -> None:
    """Visit the named receipt first, whatever order the journal kept."""
    operations = journal.state["transaction"]["operations"]
    ordered = sorted(operations.items(), key=lambda item: item[1]["label"] != first)
    operations.clear()
    operations.update(ordered)
    assert next(iter(operations.values()))["label"] == first


@pytest.mark.parametrize("visit", ["create-candidate", "retire-route-"], ids=["creation", "route"])
@pytest.mark.parametrize("writers", [False, True], ids=["writer-unproven", "writers-excluded"])
def test_mixed_runtime_history_replays_routes_only_after_writer_exclusion(
    transfer,  # noqa: F811
    tmp_path,
    monkeypatch,
    writers,
    visit,
):
    s = transfer
    route, desired, journal = _runtime_routes(s, tmp_path / "runtime-routes", monkeypatch)
    provider = Provider(monkeypatch, mode="complete")
    provider.resource = "compute-new"
    monkeypatch.setattr(Cloud, "get_instance", lambda self, identifier, **_: object())
    with journal:
        cloud = Cloud(s.owner.services, journal)
        cloud.mutate("create-candidate", _candidate_request(journal, s.member, cloud))
        if writers:
            runtime.reserve_source(s.owner, journal)
            runtime.prepare_candidate(s.owner, journal, s.target)
        journal.state["transaction"].update(step=STEPS.index("activate"), pending="activate")
        journal.save()
        provider.mode = "lose"
        with pytest.raises(NebiusOperationTimeout):
            cloud.mutate("retire-route-" + route.id, delete_route(route.id))
    first = _submits(provider)[-1:]
    provider.calls.clear()
    provider.mode, provider.resource = "complete", route.id
    monkeypatch.setattr(replacement_routes, "_get", Mock(return_value=route))
    with journal:
        _order_receipts(journal, visit if visit == "create-candidate" else visit + route.id)
        if not writers:
            with pytest.raises(RuntimeError, match="writer handoff checkpoints"):
                OrdinaryReplacement.settle(s.owner, journal)
            assert provider.calls == []
        else:
            OrdinaryReplacement.settle(s.owner, journal)
            assert _submits(provider) == first
        statuses = sorted(
            item["status"] for item in journal.state["transaction"]["operations"].values()
        )
    assert statuses == (["settled", "settled"] if writers else ["intent", "settled"])
