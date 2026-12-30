"""A receipt's request type is bound before any recovery effect.

Stop, Start and disk deletion of one ID have identical request bytes and
digest, so the digest alone cannot tell which request a receipt approved. A
receipt whose stored type differs from what its owner approved is refused
before any submission, operation lookup, completion or evidence rewrite: by the
currently supplied intent in ``mutate``, by an approved restoration callback,
and by the owner's label binding in standalone settlement.
"""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from test_nebius_operation_observations import sdk_operation
from test_replacement import plan
from tests.sdk_boundary import cloud_client, serve

from nebius_vpngw.deploy import replacement_routes
from nebius_vpngw.deploy.repair_cloud import CloudJournal
from nebius_vpngw.deploy.repair_cloud_retry import RepairCloud
from nebius_vpngw.deploy.replacement import Journal, digest, same_receipt_request
from nebius_vpngw.deploy.replacement_cloud import (
    REPLACEMENT_RECEIPT_RESULTS,
    REPLACEMENT_RECEIPT_TARGETS,
    REPLACEMENT_RECEIPT_TYPES,
    Cloud,
    ReceiptTypeError,
    effect_key,
    replacement_receipt_type,
    summary_target,
)
from nebius_vpngw.nebius.allocations import create_allocation_request
from nebius_vpngw.nebius.compute_requests import (
    delete_disk,
    delete_instance,
    start_instance,
    stop_instance,
)
from nebius_vpngw.nebius.mutations import Mutation
from nebius_vpngw.nebius.prepared import journal_summary


class Provider:
    """Counts every submission, operation lookup and service binding."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, *, mode: str) -> None:
        self.calls: list[Any] = []
        # "lose": the acknowledgement is lost; "delay": accepted, wait times
        # out; "complete": accepted and completed.
        self.mode = mode
        # The resource each accepted operation reports.
        self.resource = "compute-old"
        self.monkeypatch = monkeypatch
        serve(monkeypatch, self.submit, operation_get=self.poll)
        served = Mutation.service
        provider = self

        def bound(mutation: Mutation, sdk: Any) -> Any:
            provider.calls.append(("service", mutation.service_name))
            return served(mutation, sdk)

        monkeypatch.setattr(Mutation, "service", bound)

    def submit(self, raw: Any, **options: Any) -> Any:
        self.calls.append(("submit", type(raw).__name__, dict(options["metadata"])))
        if self.mode == "lose":
            raise TimeoutError("simulated lost acknowledgement")
        if self.mode == "complete":
            done = sdk_operation(resource_id=self.resource, status_code=0)
            done.sync_wait = lambda **_options: None
            return SimpleNamespace(wait=lambda: done)
        result = sdk_operation(resource_id=self.resource)

        def delayed(**_options: Any) -> None:
            raise TimeoutError("simulated delay after acceptance")

        result.sync_wait = delayed
        return SimpleNamespace(wait=lambda: result)

    def poll(self, raw: Any, **_options: Any) -> Any:
        self.calls.append(("poll", raw.id))
        result = sdk_operation(resource_id=self.resource, status_code=0)
        result.sync_wait = lambda **_options: None
        return SimpleNamespace(wait=lambda: result)


def _uncertain_receipt(
    root: Path, monkeypatch: pytest.MonkeyPatch, *, accepted: bool, label: str = "stop-old"
) -> tuple[Any, Provider]:
    desired = plan()
    # Model a verified candidate, isolating the source stop receipt under test.
    monkeypatch.setattr(replacement_routes, "candidate_primary", lambda *_: "candidate")
    provider = Provider(monkeypatch, mode="delay" if accepted else "lose")
    with (
        Journal(desired.project_id, desired.gateway_name, root=root) as journal,
        cloud_client() as client,
    ):
        journal.start(desired, digest(desired.mapping()))
        with pytest.raises((TimeoutError, RuntimeError)):
            Cloud(client, journal).mutate(label, stop_instance("compute-old"))
        (record,) = Cloud(client, journal).records.values()
        assert record["status"] == ("accepted" if accepted else "intent")
        assert record["request_type"] == "StopInstanceRequest"
    provider.mode = "complete"
    return desired, provider


def _retype(root: Path, desired: Any, request_type: str) -> str:
    with Journal(desired.project_id, desired.gateway_name, root=root) as journal:
        (record,) = journal.state["transaction"]["operations"].values()
        record["request_type"] = request_type
        journal.save()
        return journal.bundle.read_text()


def _receipts(root: Path, desired: Any) -> str:
    with Journal(desired.project_id, desired.gateway_name, root=root) as journal:
        return json.dumps(journal.state["transaction"]["operations"], sort_keys=True)


@pytest.mark.parametrize("accepted", [False, True], ids=["intent", "accepted"])
@pytest.mark.parametrize("entry", ["mutate", "settle"])
@pytest.mark.parametrize("retyped", ["StartInstanceRequest", "DeleteDiskRequest"])
def test_a_retyped_receipt_is_refused_before_any_provider_call(
    tmp_path, monkeypatch, accepted, entry, retyped
):
    assert stop_instance("x").sha256 == start_instance("x").sha256 == delete_disk("x").sha256
    root = tmp_path / "state"
    desired, provider = _uncertain_receipt(root, monkeypatch, accepted=accepted)
    _retype(root, desired, retyped)
    before = _receipts(root, desired)
    provider.calls.clear()
    with (
        Journal(desired.project_id, desired.gateway_name, root=root) as journal,
        cloud_client() as client,
    ):
        cloud = Cloud(client, journal)
        with pytest.raises(RuntimeError, match="request type"):
            if entry == "mutate":
                cloud.mutate("stop-old", stop_instance("compute-old"))
            else:
                cloud.settle()
    assert provider.calls == []
    assert _receipts(root, desired) == before


@pytest.mark.parametrize("accepted", [False, True], ids=["intent", "accepted"])
@pytest.mark.parametrize("entry", ["mutate", "settle"])
def test_an_unchanged_receipt_still_recovers_with_its_original_key(
    tmp_path, monkeypatch, accepted, entry
):
    root = tmp_path / "state"
    desired, provider = _uncertain_receipt(root, monkeypatch, accepted=accepted)
    submitted = [call for call in provider.calls if call[0] == "submit"]
    provider.calls.clear()
    with (
        Journal(desired.project_id, desired.gateway_name, root=root) as journal,
        cloud_client() as client,
    ):
        cloud = Cloud(client, journal)
        if entry == "mutate":
            assert cloud.mutate("stop-old", stop_instance("compute-old")) == "compute-old"
        else:
            cloud.settle()
        (record,) = cloud.records.values()
        assert record["status"] == "settled" and record["resource_id"] == "compute-old"
    replays = [call for call in provider.calls if call[0] == "submit"]
    if accepted:
        assert replays == [] and ("poll", "operation-1") in provider.calls
    else:
        # The uncertain intent replays the exact request under its original key.
        assert replays == submitted
    services = {call[1] for call in provider.calls if call[0] == "service"}
    assert services == {".nebius.compute.v1.InstanceService"}


@pytest.mark.parametrize("accepted", [False, True], ids=["intent", "accepted"])
def test_mutate_compares_the_supplied_intent_before_settling_its_receipt(
    tmp_path, monkeypatch, accepted
):
    """A same-bytes request of another type is not the receipt's approved intent."""
    root = tmp_path / "state"
    desired, provider = _uncertain_receipt(root, monkeypatch, accepted=accepted)
    before = _receipts(root, desired)
    provider.calls.clear()
    with (
        Journal(desired.project_id, desired.gateway_name, root=root) as journal,
        cloud_client() as client,
        pytest.raises(RuntimeError, match="request type"),
    ):
        Cloud(client, journal).mutate("stop-old", start_instance("compute-old"))
    assert provider.calls == []
    assert _receipts(root, desired) == before


@pytest.mark.parametrize("accepted", [False, True], ids=["intent", "accepted"])
def test_a_restoration_callback_must_rebuild_the_receipt_type(tmp_path, monkeypatch, accepted):
    root = tmp_path / "state"
    desired, provider = _uncertain_receipt(root, monkeypatch, accepted=accepted)
    _retype(root, desired, "StartInstanceRequest")
    before = _receipts(root, desired)
    provider.calls.clear()
    with (
        Journal(desired.project_id, desired.gateway_name, root=root) as journal,
        cloud_client() as client,
    ):
        cloud = Cloud(client, journal, restore_request=lambda _record: stop_instance("compute-old"))
        with pytest.raises(RuntimeError, match="request type"):
            cloud.settle()
    assert provider.calls == []
    assert _receipts(root, desired) == before


@pytest.mark.parametrize("accepted", [False, True], ids=["intent", "accepted"])
def test_a_changed_request_for_the_same_key_makes_no_provider_call(tmp_path, monkeypatch, accepted):
    """Another resource's request under an unsettled key is refused before settlement."""
    root = tmp_path / "state"
    desired, provider = _uncertain_receipt(root, monkeypatch, accepted=accepted)
    before = _receipts(root, desired)
    provider.calls.clear()
    with (
        Journal(desired.project_id, desired.gateway_name, root=root) as journal,
        cloud_client() as client,
        pytest.raises(RuntimeError, match="request changed"),
    ):
        Cloud(client, journal).mutate("stop-old", stop_instance("compute-other"))
    assert provider.calls == []
    assert _receipts(root, desired) == before


# --- settled results grant nothing to another type ---------------------------


def _settled_receipt(root: Path, monkeypatch: pytest.MonkeyPatch, label: str, request: Any) -> Any:
    desired = plan()
    monkeypatch.setattr(replacement_routes, "candidate_primary", lambda *_: "candidate")
    provider = Provider(monkeypatch, mode="complete")
    with (
        Journal(desired.project_id, desired.gateway_name, root=root) as journal,
        cloud_client() as client,
    ):
        journal.start(desired, digest(desired.mapping()))
        Cloud(client, journal).mutate(label, request)
    provider.calls.clear()
    return desired, provider


def test_completed_grants_no_success_to_a_retyped_settled_receipt(tmp_path, monkeypatch):
    root = tmp_path / "state"
    desired, provider = _settled_receipt(
        root, monkeypatch, "stop-old", stop_instance("compute-old")
    )
    with Journal(desired.project_id, desired.gateway_name, root=root) as journal:
        assert Cloud(cloud_client(), journal).completed("stop-old") == "compute-old"
    _retype(root, desired, "StartInstanceRequest")
    with Journal(desired.project_id, desired.gateway_name, root=root) as journal:
        cloud = Cloud(cloud_client(), journal)
        with pytest.raises(RuntimeError, match="receipt type differs"):
            cloud.completed("stop-old")
        with pytest.raises(RuntimeError, match="receipt type differs"):
            cloud.mutate("stop-old", stop_instance("compute-old"))
    assert provider.calls == []


def test_release_observation_grants_no_success_to_a_retyped_settled_retirement(
    tmp_path, monkeypatch
):
    root = tmp_path / "state"
    request = delete_instance("compute-old")
    desired, provider = _settled_receipt(root, monkeypatch, "retire-compute", request)
    with Journal(desired.project_id, desired.gateway_name, root=root) as journal:
        cloud = Cloud(cloud_client(), journal)
        assert cloud.observe_compute_completion("retire-compute") == "compute-old"
    _retype(root, desired, "DeleteDiskRequest")
    with Journal(desired.project_id, desired.gateway_name, root=root) as journal:
        cloud = Cloud(cloud_client(), journal)
        for observe in (
            lambda: cloud.observe_compute_completion("retire-compute"),
            lambda: cloud.observe_compute_completion("retire-compute", request=request),
        ):
            with pytest.raises(RuntimeError, match="receipt type differs"):
                observe()
    assert provider.calls == []


# --- owner label bindings ----------------------------------------------------


def _planned_route(index: int) -> dict[str, Any]:
    """The inventoried route via member ``index``'s primary allocation."""
    snapshot = {
        "id": f"route-{index}",
        "parent_id": "route-table",
        "name": f"route-name-{index}",
        "allocation_id": f"primary-{index}",
    }
    return {**snapshot, "ownership": {"snapshot": snapshot}}


def _two_member_transaction() -> dict[str, Any]:
    """Both members started: member one is current, member zero's results exist."""
    members = [
        {
            "logical_name": f"gateway-{index}",
            "candidate_name": f"candidate-{index}",
            "desired_security_groups": [{"subnet_id": f"subnet-{index}"}],
            "compute_id": f"compute-{index}",
            "disk_id": f"disk-{index}",
            "primary_allocations": [f"primary-{index}"],
        }
        for index in (0, 1)
    ]
    results = {
        f"{index}:prepare": {
            "compute_id": f"candidate-{index}",
            "disk_id": f"candidate-disk-{index}",
            "temporary_allocation_id": f"allocation-{index}",
        }
        for index in (0, 1)
    }
    return {
        "approval": "a" * 64,
        "member": 1,
        "results": results,
        "plan": {
            "operation_id": "c" * 32,
            "project_id": "project",
            "vm_ha": False,
            "members": members,
            "routes": [_planned_route(0), _planned_route(1)],
        },
    }


def _member_receipt(transaction: dict[str, Any], index: int, label: str) -> dict[str, Any]:
    """The receipt member ``index``'s real request records for ``label``."""
    member = transaction["plan"]["members"][index]
    prepared = transaction["results"][f"{index}:prepare"]
    record: dict[str, Any] = {"label": label, "status": "accepted"}
    if label in REPLACEMENT_RECEIPT_TARGETS:
        source, field = REPLACEMENT_RECEIPT_TARGETS[label]
        target = (member if source == "member" else prepared)[field]
        if REPLACEMENT_RECEIPT_TYPES[label] == "UpdateInstanceRequest":
            record["request_metadata"] = {"metadata": {"id": target}}
        else:
            record["request_metadata"] = {"id": target}
    elif label.startswith("retire-route-"):
        record["request_metadata"] = {"id": label.removeprefix("retire-route-")}
    elif label.startswith("replace-route-"):
        route = _planned_route(index)
        created = {"parent_id": route["parent_id"], "name": route["name"]}
        record["request_metadata"] = {"metadata": created}
    elif label == "create-candidate-primary":
        request = create_allocation_request(
            "project",
            f"candidate-{index}-primary",
            f"subnet-{index}",
            public=False,
            labels={
                "nebius-vpngw-member": member["logical_name"],
                "nebius-vpngw-replacement": transaction["plan"]["operation_id"],
                "nebius-vpngw-resource-role": "candidate-primary",
            },
        )
        record.update(journal_summary(request).record_fields(), request_sha256=request.sha256)
    elif label != "create-candidate":
        labels = {
            "nebius-vpngw-member": member["logical_name"],
            "nebius-vpngw-replacement": transaction["plan"]["operation_id"],
        }
        record["request_metadata"] = {"metadata": {"labels": labels}}
    return record


def test_the_replacement_binding_covers_its_labels_for_every_started_member():
    transaction = _two_member_transaction()
    for member in (0, 1):
        labels = {
            **REPLACEMENT_RECEIPT_TYPES,
            f"retire-route-route-{member}": "DeleteRouteRequest",
            f"replace-route-route-{member}": "CreateRouteRequest",
        }
        for label, kind in labels.items():
            key = effect_key("a" * 64, member, label)
            record = _member_receipt(transaction, member, label)
            assert replacement_receipt_type(transaction, key, record) == kind
    stop = {"label": "stop-old", "status": "accepted", "request_metadata": {"id": "compute-0"}}
    for label, key in (
        ("stop", effect_key("a" * 64, 0, "stop")),
        ("retire-route-", effect_key("a" * 64, 0, "retire-route-")),
        ("stop-old", effect_key("a" * 64, 2, "stop-old")),
        ("stop-old", effect_key("a" * 64, 0, "retire-compute")),
        ("stop-old", effect_key("a" * 64, 0, "stop-old", "scope")),
    ):
        with pytest.raises(ReceiptTypeError):
            replacement_receipt_type(transaction, key, {**stop, "label": label})


@pytest.mark.parametrize(
    "label",
    [
        *REPLACEMENT_RECEIPT_TARGETS,
        "create-candidate-boot",
        "create-management-allocation",
        "create-candidate-primary",
    ],
)
def test_a_receipt_moved_to_another_started_member_binds_nothing(label):
    """Member zero's evidence under member one's key names member zero's resources."""
    transaction = _two_member_transaction()
    record = _member_receipt(transaction, 0, label)
    moved = effect_key("a" * 64, 1, label)
    with pytest.raises(ReceiptTypeError, match="member"):
        replacement_receipt_type(transaction, moved, record)


@pytest.mark.parametrize("label", ["stop-old", "create-candidate", "attach-public"])
def test_a_settled_receipt_must_settle_on_its_members_resource(label):
    transaction = _two_member_transaction()
    record = {**_member_receipt(transaction, 1, label), "status": "settled"}
    key = effect_key("a" * 64, 1, label)
    expected = "compute-1" if label == "stop-old" else "candidate-1"
    assert replacement_receipt_type(transaction, key, {**record, "resource_id": expected})
    with pytest.raises(ReceiptTypeError):
        replacement_receipt_type(transaction, key, {**record, "resource_id": "compute-0"})


def test_a_receipt_of_a_member_not_yet_started_binds_nothing():
    transaction = {**_two_member_transaction(), "member": 0}
    record = _member_receipt(transaction, 1, "stop-old")
    with pytest.raises(ReceiptTypeError, match="not yet replaced"):
        replacement_receipt_type(transaction, effect_key("a" * 64, 1, "stop-old"), record)


def test_a_route_receipt_names_an_approved_route():
    transaction = _two_member_transaction()
    created = {"parent_id": "route-table", "name": "route-name-0"}
    for label, metadata in (
        ("retire-route-route-0", {"id": "route-8"}),
        ("replace-route-route-0", {}),
        ("replace-route-route-0", {"metadata": {**created, "parent_id": "other-table"}}),
        ("replace-route-route-0", {"metadata": {**created, "name": "route-name-1"}}),
    ):
        record = {"label": label, "status": "intent", "request_metadata": metadata}
        with pytest.raises(ReceiptTypeError, match="another route"):
            replacement_receipt_type(transaction, effect_key("a" * 64, 0, label), record)
    settled = {**_member_receipt(transaction, 0, "retire-route-route-0"), "status": "settled"}
    with pytest.raises(ReceiptTypeError, match="another route"):
        replacement_receipt_type(
            transaction,
            effect_key("a" * 64, 0, "retire-route-route-0"),
            {**settled, "resource_id": "route-1"},
        )


@pytest.mark.parametrize("kind", ["retire", "replace"])
@pytest.mark.parametrize("status", ["intent", "accepted", "settled"])
def test_a_route_receipt_binds_only_the_member_owning_its_allocation(kind, status):
    """A route via member one's allocation grants member zero's key nothing."""
    transaction = _two_member_transaction()
    label = f"{kind}-route-route-1"
    record = {**_member_receipt(transaction, 1, label), "status": status}
    if status == "settled":
        record["resource_id"] = "route-1" if kind == "retire" else "route-new"
    assert replacement_receipt_type(transaction, effect_key("a" * 64, 1, label), record)
    with pytest.raises(ReceiptTypeError, match="another member's route"):
        replacement_receipt_type(transaction, effect_key("a" * 64, 0, label), record)


@pytest.mark.parametrize(
    "change",
    ["unplanned", "duplicate", "no-member", "both-members", "snapshot-id", "snapshot-allocation"],
)
def test_a_route_receipt_needs_one_approved_route_of_one_member(change):
    transaction = _two_member_transaction()
    plan = transaction["plan"]
    route = plan["routes"][0]
    label = "retire-route-route-0"
    if change == "unplanned":
        plan["routes"] = [plan["routes"][1]]
    elif change == "duplicate":
        plan["routes"].append(deepcopy(route))
    elif change == "no-member":
        route["allocation_id"] = route["ownership"]["snapshot"]["allocation_id"] = "elsewhere"
    elif change == "both-members":
        plan["members"][1]["primary_allocations"].append("primary-0")
    elif change == "snapshot-id":
        route["ownership"] = {"snapshot": {**route["ownership"]["snapshot"], "id": "route-1"}}
    else:
        route["ownership"] = {"snapshot": {**route["ownership"]["snapshot"], "allocation_id": "x"}}
    record = _member_receipt(transaction, 0, label)
    with pytest.raises(ReceiptTypeError, match="route"):
        replacement_receipt_type(transaction, effect_key("a" * 64, 0, label), record)


@pytest.mark.parametrize(("label", "field"), REPLACEMENT_RECEIPT_RESULTS.items())
def test_a_creation_never_settles_on_another_members_prepared_resource(label, field):
    """Member one has no prepare result yet; member zero's records its creation."""
    transaction = _two_member_transaction()
    record = {**_member_receipt(transaction, 1, label), "status": "settled"}
    del transaction["results"]["1:prepare"]
    key = effect_key("a" * 64, 1, label)
    assert replacement_receipt_type(transaction, key, {**record, "resource_id": "new-resource"})
    taken = transaction["results"]["0:prepare"][field]
    with pytest.raises(ReceiptTypeError, match="another member's resource"):
        replacement_receipt_type(transaction, key, {**record, "resource_id": taken})
    planned = transaction["plan"]["members"][0]["compute_id"]
    with pytest.raises(ReceiptTypeError, match="another member's resource"):
        replacement_receipt_type(transaction, key, {**record, "resource_id": planned})


@pytest.mark.parametrize(
    "summary",
    [
        {"id": "compute-1", "metadata": {"id": "compute-1"}},
        {"id": "compute-1", "metadata": {"id": "compute-0"}},
        {"id": ["compute-1"]},
        {"id": {"id": "compute-1"}},
        {"metadata": {"id": ["compute-1"]}},
        {"metadata": "compute-1"},
    ],
    ids=["both-equal", "both-differ", "list", "dict", "nested-list", "nested-text"],
)
def test_a_request_summary_naming_no_single_text_target_is_refused_with_a_typed_error(summary):
    """One target, as text, or none: never a choice between two, nor a list to search."""
    transaction = _two_member_transaction()
    record = {"label": "stop-old", "status": "accepted", "request_metadata": summary}
    with pytest.raises(ReceiptTypeError, match="Cloud receipt request"):
        summary_target(record)
    with pytest.raises(ReceiptTypeError, match="Cloud receipt request"):
        replacement_receipt_type(transaction, effect_key("a" * 64, 1, "stop-old"), record)


@pytest.mark.parametrize("reported", [["compute-1"], {"id": "compute-1"}, 1])
def test_a_settled_receipt_naming_a_malformed_resource_is_refused_with_a_typed_error(reported):
    transaction = _two_member_transaction()
    record = {**_member_receipt(transaction, 1, "stop-old"), "status": "settled"}
    key = effect_key("a" * 64, 1, "stop-old")
    assert replacement_receipt_type(transaction, key, {**record, "resource_id": "compute-1"})
    with pytest.raises(ReceiptTypeError, match="malformed resource"):
        replacement_receipt_type(transaction, key, {**record, "resource_id": reported})


@pytest.mark.parametrize("entry", ["settle", "require"])
def test_a_journal_receipt_naming_a_list_is_refused_before_any_provider_call(
    tmp_path, monkeypatch, entry
):
    root = tmp_path / "state"
    desired, provider = _uncertain_receipt(root, monkeypatch, accepted=True)
    with Journal(desired.project_id, desired.gateway_name, root=root) as journal:
        (record,) = journal.state["transaction"]["operations"].values()
        record["request_metadata"]["id"] = [record["request_metadata"]["id"]]
        journal.save()
    before = _receipts(root, desired)
    provider.calls.clear()
    with (
        Journal(desired.project_id, desired.gateway_name, root=root) as journal,
        cloud_client() as client,
    ):
        cloud = Cloud(client, journal)
        with pytest.raises(ReceiptTypeError, match="malformed resource"):
            if entry == "settle":
                cloud.settle()
            else:
                cloud.require_receipts()
    assert provider.calls == []
    assert _receipts(root, desired) == before


def _repair_journal(tmp_path: Path) -> Any:
    return CloudJournal(
        tmp_path / "repair",
        operation="a" * 32,
        intent={"project": "project-fixture", "targets": [{"compute": "compute-retained"}]},
    )


def test_the_repair_binding_covers_dynamic_and_retry_labels(tmp_path):
    journal = _repair_journal(tmp_path)

    def bound(label: str) -> str | None:
        key = effect_key(journal.intent, 0, label, journal.operation)
        return journal.receipt_request_type(key, {"label": label})

    assert bound("repair-stop-gw-0-1") == "StopInstanceRequest"
    assert bound("repair-stop-gw-0-1-repair-retry-2") == "StopInstanceRequest"
    assert bound("repair-start-gw-0-2") == "StartInstanceRequest"
    assert bound("repair-quarantined-start-gw-0-1") == "StartInstanceRequest"
    assert bound("repair-owner-detach-gw-1-eth0") == "UpdateInstanceRequest"
    assert bound("quarantine-group-gw-0-0") == "CreateSecurityGroupRequest"
    assert bound("quarantine-rule-gw-0-0-3") == "CreateSecurityRuleRequest"
    assert bound("quarantine-delete-rule-gw-0-0-3") == "DeleteSecurityRuleRequest"
    assert bound("quarantine-delete-group-gw-0-0") == "DeleteSecurityGroupRequest"
    # A cleanup label names only an ID: its own settled creation decides the kind.
    created = journal.state["transaction"]["operations"]
    for label, kind, identifier in (
        ("quarantine-group-gw-0-0", "CreateSecurityGroupRequest", "group-1"),
        ("quarantine-rule-gw-0-0-0", "CreateSecurityRuleRequest", "rule-1"),
    ):
        created[effect_key(journal.intent, 0, label, journal.operation)] = {
            "label": label,
            "request_type": kind,
            "status": "settled",
            "resource_id": identifier,
        }
    assert bound("destroy-quarantine-group-1") == "DeleteSecurityGroupRequest"
    assert bound("destroy-quarantine-rule-1") == "DeleteSecurityRuleRequest"
    assert bound("destroy-quarantine-rule-1-repair-retry-1") == "DeleteSecurityRuleRequest"
    for label in ("destroy-quarantine-unknown", "stop", "repair-stop-"):
        with pytest.raises(ReceiptTypeError):
            bound(label)
    with pytest.raises(ReceiptTypeError, match="key"):
        journal.receipt_request_type(
            effect_key(journal.intent, 1, "repair-stop-gw-0-1", journal.operation),
            {"label": "repair-stop-gw-0-1"},
        )


@pytest.mark.parametrize("entry", ["mutate", "settle"])
def test_a_retyped_repair_receipt_is_refused_before_any_provider_call(tmp_path, monkeypatch, entry):
    provider = Provider(monkeypatch, mode="lose")
    journal = _repair_journal(tmp_path)
    cloud = RepairCloud(cloud_client(), journal, member_index=0, operation_scope=journal.operation)
    request = stop_instance("compute-retained")
    with pytest.raises(TimeoutError):
        cloud.mutate("repair-stop-gw-0-1", request)
    (record,) = journal.state["transaction"]["operations"].values()
    assert record["status"] == "intent"
    record["request_type"] = "StartInstanceRequest"
    before = json.dumps(journal.state, sort_keys=True)
    provider.calls.clear()
    provider.mode = "complete"
    reopened = RepairCloud(
        cloud_client(), journal, member_index=0, operation_scope=journal.operation
    )
    with pytest.raises(RuntimeError, match="receipt type differs"):
        if entry == "mutate":
            reopened.mutate("repair-stop-gw-0-1", request)
        else:
            reopened.settle()
    assert provider.calls == []
    assert json.dumps(journal.state, sort_keys=True) == before


@pytest.mark.parametrize(
    ("before", "after", "allowed"),
    [
        ({"submission_count": 0}, {"dispatch_key": "key"}, True),
        ({"submission_count": 0}, {"dispatch_key": "other"}, False),
        ({"submission_count": 0}, {"dispatch_key": "key", "submission_count": 0}, False),
        ({"submission_count": 1}, {"dispatch_key": "key"}, False),
        ({}, {"dispatch_key": "key"}, False),
        ({"dispatch_key": "key"}, {}, False),
        ({"dispatch_key": "key"}, {"dispatch_key": "key"}, True),
        ({"dispatch_key": "key"}, {"dispatch_key": "other"}, False),
        ({"submission_count": 0}, {"dispatch_key": "key", "request_sha256": "changed"}, False),
    ],
)
def test_only_first_dispatch_can_add_key_evidence(before, after, allowed):
    original = {"status": "intent", "request_sha256": "original", **before}
    advanced = {"status": "accepted", "request_sha256": "original", "submission_count": 1, **after}
    assert same_receipt_request("key", original, advanced) is allowed
