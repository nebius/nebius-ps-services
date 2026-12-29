"""Portable replacement receipts bind their member, request and resource.

A recovery bundle can be imported on another machine and resumed from any
step. Every receipt there is matched with independent local evidence before any
submission, operation lookup or completion: the approved plan, its members and
their prepare results, the receipt's label, member-specific key, recorded
request and digest. A provider response naming another resource is only
observed, never settled.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from test_cloud_receipt_identity import Provider, _receipts, _uncertain_receipt
from test_replacement import plan
from tests.sdk_boundary import cloud_client

from nebius_vpngw.deploy import replacement_routes
from nebius_vpngw.deploy.replacement import STEPS, Journal, digest
from nebius_vpngw.deploy.replacement_cloud import Cloud, ReceiptTypeError, effect_key
from nebius_vpngw.deploy.replacement_ordinary import OrdinaryReplacement
from nebius_vpngw.nebius.compute_requests import stop_instance
from nebius_vpngw.nebius.identities import OperationResourceIdentityError


@pytest.fixture(autouse=True)
def verified_candidate(monkeypatch):
    """Only the source stop receipt is transported in these tests."""
    monkeypatch.setattr(replacement_routes, "candidate_primary", lambda *_: "candidate")


def _two_members() -> Any:
    desired = plan()
    peer = replace(
        desired.members[0],
        logical_name="gateway-test-1",
        compute_id="compute-peer",
        physical_name="gateway-test-1",
        disk_id="disk-peer",
        candidate_name="gateway-test-peer-next",
        candidate_disk_name="gateway-test-peer-next-boot",
    )
    return replace(desired, members=(*desired.members, peer))


def _stopping(root: Path, monkeypatch: pytest.MonkeyPatch, mode: str, *, member: int) -> Any:
    """Member zero's stop, interrupted as ``mode``; the transaction is at ``member``."""
    desired = _two_members()
    provider = Provider(monkeypatch, mode=mode)
    with Journal(desired.project_id, desired.gateway_name, root=root) as journal:
        journal.start(desired, digest(desired.mapping()))
        transaction = journal.state["transaction"]
        transaction.update(step=STEPS.index("stop-old"), pending="stop-old")
        journal.save()
        try:
            Cloud(cloud_client(), journal, member_index=0).mutate(
                "stop-old", stop_instance("compute-old")
            )
        except (TimeoutError, RuntimeError):
            pass
        if member:
            transaction.update(member=member, step=0, pending=None)
            journal.save()
    return desired, provider


def _move(root: Path, desired: Any, *, to: int) -> None:
    with Journal(desired.project_id, desired.gateway_name, root=root) as journal:
        records = journal.state["transaction"]["operations"]
        (key,) = records
        records[effect_key(journal.state["transaction"]["approval"], to, "stop-old")] = records.pop(
            key
        )
        journal.save()


def _import(root: Path, desired: Any) -> Journal:
    """The bundle as another operator imports it into an empty journal."""
    fresh = Journal(desired.project_id, desired.gateway_name, root=root.parent / "imported")
    with fresh:
        fresh.import_bundle(root / "recovery.json")
    return fresh


@pytest.mark.parametrize("mode", ["lose", "delay", "complete"])
def test_a_stop_moved_to_a_later_members_key_is_refused_before_any_effect(
    tmp_path, monkeypatch, mode
):
    root = tmp_path / "journal"
    desired, provider = _stopping(root, monkeypatch, mode, member=0)
    _move(root, desired, to=1)
    imported = _import(root, desired)
    provider.mode = "complete"
    provider.calls.clear()
    before = _receipts(imported.root, desired)
    with imported:
        with pytest.raises(ReceiptTypeError, match="not yet replaced"):
            OrdinaryReplacement.settle(SimpleNamespace(services=cloud_client()), imported)
        with pytest.raises(ReceiptTypeError, match="not yet replaced"):
            Cloud(cloud_client(), imported, member_index=1).completed("stop-old")
        # The original member's retry finds the moved receipt first: no second stop.
        with pytest.raises(ReceiptTypeError, match="not yet replaced"):
            Cloud(cloud_client(), imported).mutate("stop-old", stop_instance("compute-old"))
    assert provider.calls == []
    assert _receipts(imported.root, desired) == before


@pytest.mark.parametrize("mode", ["lose", "delay", "complete"])
def test_with_both_members_started_a_moved_stop_names_another_members_compute(
    tmp_path, monkeypatch, mode
):
    root = tmp_path / "journal"
    desired, provider = _stopping(root, monkeypatch, mode, member=1)
    _move(root, desired, to=1)
    imported = _import(root, desired)
    provider.mode = "complete"
    provider.calls.clear()
    before = _receipts(imported.root, desired)
    with imported:
        with pytest.raises(ReceiptTypeError, match="another member's resource"):
            OrdinaryReplacement.settle(SimpleNamespace(services=cloud_client()), imported)
        current = Cloud(cloud_client(), imported, member_index=1)
        with pytest.raises(ReceiptTypeError, match="another member's resource"):
            current.completed("stop-old")
        # Member one's own stop differs from the moved bytes before any binding.
        with pytest.raises(RuntimeError, match="request changed"):
            current.mutate("stop-old", stop_instance("compute-peer"))
        with pytest.raises(ReceiptTypeError, match="another member's resource"):
            Cloud(cloud_client(), imported, member_index=0).mutate(
                "stop-old", stop_instance("compute-old")
            )
    assert provider.calls == []
    assert _receipts(imported.root, desired) == before


@pytest.mark.parametrize("mode", ["lose", "delay", "complete"])
def test_an_earlier_members_receipt_still_settles_under_its_own_key(tmp_path, monkeypatch, mode):
    """Both members started; member zero's unchanged stop recovers exactly once."""
    root = tmp_path / "journal"
    desired, provider = _stopping(root, monkeypatch, mode, member=1)
    submitted = [call for call in provider.calls if call[0] == "submit"]
    imported = _import(root, desired)
    provider.mode = "complete"
    provider.calls.clear()
    with imported:
        OrdinaryReplacement.settle(SimpleNamespace(services=cloud_client()), imported)
        assert Cloud(cloud_client(), imported, member_index=0).completed("stop-old") == (
            "compute-old"
        )
        # Member one has no receipt yet: its own stop is a new effect.
        assert Cloud(cloud_client(), imported, member_index=1).completed("stop-old") is None
    replays = [call for call in provider.calls if call[0] == "submit"]
    if mode == "lose":
        assert replays == submitted
    elif mode == "delay":
        assert replays == [] and provider.calls.count(("poll", "operation-1")) == 1
    else:
        assert provider.calls == []


# --- one member's accepted stop: local contradictions and provider ones -------


@pytest.mark.parametrize("change", ["digest", "metadata"])
def test_a_changed_accepted_stop_is_refused_before_any_lookup(tmp_path, monkeypatch, change):
    root = tmp_path / "state"
    desired, provider = _uncertain_receipt(root, monkeypatch, accepted=True)
    with Journal(desired.project_id, desired.gateway_name, root=root) as journal:
        (record,) = journal.state["transaction"]["operations"].values()
        if change == "digest":
            record["request_sha256"] = "1" * 64
        else:
            record["request_metadata"]["id"] = "compute-other"
        journal.save()
    before = _receipts(root, desired)
    provider.calls.clear()
    with Journal(desired.project_id, desired.gateway_name, root=root) as journal:
        cloud = Cloud(cloud_client(), journal)
        for entry in (cloud.settle, lambda: cloud.completed("stop-old")):
            with pytest.raises(ReceiptTypeError):
                entry()
    assert provider.calls == []
    assert _receipts(root, desired) == before


def test_a_foreign_resource_from_the_provider_is_observed_but_never_settled(tmp_path, monkeypatch):
    root = tmp_path / "state"
    desired, provider = _uncertain_receipt(root, monkeypatch, accepted=True)
    before = _receipts(root, desired)
    provider.calls.clear()
    provider.resource = "compute-other"
    with Journal(desired.project_id, desired.gateway_name, root=root) as journal:
        cloud = Cloud(cloud_client(), journal)
        for entry in (
            cloud.settle,
            lambda: cloud.completed("stop-old"),
            lambda: cloud.mutate("stop-old", stop_instance("compute-old")),
        ):
            with pytest.raises(OperationResourceIdentityError):
                entry()
    # Only the operation lookups needed to observe the contradiction.
    assert {call[0] for call in provider.calls} == {"service", "poll"}
    assert _receipts(root, desired) == before
    provider.resource = "compute-old"
    with Journal(desired.project_id, desired.gateway_name, root=root) as journal:
        assert Cloud(cloud_client(), journal).completed("stop-old") == "compute-old"


def test_a_foreign_resource_after_the_waiter_raised_is_still_refused(tmp_path, monkeypatch):
    desired = plan()
    provider = Provider(monkeypatch, mode="delay")
    provider.resource = "compute-other"
    root = tmp_path / "state"
    with Journal(desired.project_id, desired.gateway_name, root=root) as journal:
        journal.start(desired, digest(desired.mapping()))
        with pytest.raises(OperationResourceIdentityError) as raised:
            Cloud(cloud_client(), journal).mutate("stop-old", stop_instance("compute-old"))
        assert isinstance(raised.value.__cause__, TimeoutError)
        (record,) = journal.state["transaction"]["operations"].values()
        assert record["status"] == "accepted" and record["resource_id"] is None


def test_a_settled_receipt_on_another_resource_is_never_returned(tmp_path, monkeypatch):
    desired = plan()
    Provider(monkeypatch, mode="complete")
    root = tmp_path / "state"
    with Journal(desired.project_id, desired.gateway_name, root=root) as journal:
        journal.start(desired, digest(desired.mapping()))
        Cloud(cloud_client(), journal).mutate("stop-old", stop_instance("compute-old"))
        (record,) = journal.state["transaction"]["operations"].values()
        record["resource_id"] = "compute-other"
        journal.save()
    with Journal(desired.project_id, desired.gateway_name, root=root) as journal:
        cloud = Cloud(cloud_client(), journal)
        for entry in (
            lambda: cloud.mutate("stop-old", stop_instance("compute-old")),
            lambda: cloud.completed("stop-old"),
        ):
            with pytest.raises(ReceiptTypeError, match="another"):
                entry()


def test_without_an_owner_binding_a_settled_resource_must_match_the_request(monkeypatch):
    """A restoration-callback owner gets the same resource check from the request."""
    Provider(monkeypatch, mode="complete")
    request = stop_instance("compute-old")
    record = {
        "label": "stop",
        "status": "settled",
        "request_type": request.request_type,
        "request_sha256": request.sha256,
        "request_metadata": {"id": "compute-old"},
        "cloud_operation_id": "operation-1",
        "resource_id": "compute-other",
    }
    key = effect_key("a" * 64, 0, "stop")
    journal = SimpleNamespace(
        state={"transaction": {"member": 0, "approval": "a" * 64, "operations": {key: record}}},
        save=lambda: None,
    )
    before = json.dumps(journal.state, sort_keys=True)
    cloud = Cloud(cloud_client(), journal, restore_request=lambda _record: request)
    for entry in (lambda: cloud.mutate("stop", request), lambda: cloud.completed("stop")):
        with pytest.raises(ReceiptTypeError, match="another resource"):
            entry()
    assert json.dumps(journal.state, sort_keys=True) == before
    record["resource_id"] = "compute-old"
    assert cloud.mutate("stop", request) == "compute-old"
