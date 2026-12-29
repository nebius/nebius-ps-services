"""Repair retirement settles an attachment receipt only as its owner would.

An accepted Security Group attachment update is reopened by the repair
retirement path before the predecessor journal is archived. The attachment
owner's own receipt validation decides it first, from local evidence only: the
key binds the planned member and its request scope, and the recorded request
updates that member's Compute in the journal's project from the member's own
private data, with exactly the approved NICs and groups. Contradictory evidence
is refused before any provider lookup; the journal is neither archived nor
retired. A valid request whose operation reports another resource still fails.
"""

from __future__ import annotations

import json
import traceback
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any
from unittest.mock import Mock

import pytest
from test_attachment_retry import rejected  # noqa: F401
from test_security_group_apply import cloud, journal_for  # noqa: F401
from tests.sdk_boundary import cloud_client

from nebius_vpngw.deploy import attachment_retry, repair_retirement, vm_ha_lifecycle
from nebius_vpngw.deploy import security_group_apply as apply
from nebius_vpngw.deploy.replacement_cloud import ReceiptTypeError
from nebius_vpngw.nebius.identities import OperationResourceIdentityError

CHANGES = [
    "missing-id",
    "foreign-id",
    "foreign-group",
    "missing-groups",
    "foreign-subnet",
    "wrong-parent",
    "foreign-source",
    "retype",
    "member-key",
    "second-id",
    "list-id",
    "dict-id",
    "malformed-version",
    "infinite-version",
    "negative-infinite-version",
]
SOURCES = {
    "journal": "recovery.json",
    "candidate": ".recovery.json.vpngw-recovery/candidate",
}


def _accepted_update(tmp_path: Path, state: Any, manager: Any) -> dict:
    """The owner's journal after one attachment update was accepted but unsettled."""
    plan = apply.inspect_plan(manager, ("gateway-a-0",), ("sg-b",))
    journal = journal_for(tmp_path, plan)
    state.timeout = True
    try:
        with pytest.raises(TimeoutError):
            apply.update_member(manager, journal, "gateway-a-0")
    finally:
        journal.__exit__()
    state.timeout = False
    value = json.loads(journal.path.read_text())
    (record,) = value["transaction"]["operations"].values()
    assert record["status"] == "accepted"
    return value


def _change(value: dict, change: str | None) -> None:
    operations = value["transaction"]["operations"]
    ((key, record),) = operations.items()
    request = record["request_metadata"]
    nic = request["spec"]["network_interfaces"][0]
    if change == "missing-id":
        del request["metadata"]["id"]
    elif change == "foreign-id":
        request["metadata"]["id"] = "other"
    elif change == "foreign-group":
        nic["security_groups"] = [{"id": "foreign"}]
    elif change == "missing-groups":
        del nic["security_groups"]
    elif change == "foreign-subnet":
        nic["subnet_id"] = "subnet-other"
    elif change == "wrong-parent":
        request["metadata"]["parent_id"] = "another-project"
    elif change == "foreign-source":
        record["user_data_source"] = "other"
    elif change == "retype":
        record["request_type"] = "DeleteDiskRequest"
    elif change == "member-key":
        # Another scope's key for the same label: the member's request scope binds it.
        operations["0" * 64] = operations.pop(key)
    elif change == "second-id":
        # A second, competing target beside the update's own metadata ID.
        request["id"] = "other"
    elif change == "list-id":
        request["metadata"]["id"] = ["compute-a"]
    elif change == "dict-id":
        request["metadata"]["id"] = {"id": "compute-a"}
    elif change == "malformed-version":
        request["metadata"]["resource_version"] = "recorded-version-text"
    elif change == "infinite-version":
        request["metadata"]["resource_version"] = float("inf")
    elif change == "negative-infinite-version":
        request["metadata"]["resource_version"] = float("-inf")


def _owner(home: Path) -> Any:
    return NS(
        context={},
        admission=NS(path=home / "config", intent={"project": "project-a", "gateway": "gateway-a"}),
        cloud=NS(services=cloud_client()),
        directory=home / "repair",
        save=lambda: None,
    )


def _publish(home: Path, value: dict, source: str) -> Path:
    root = home / ".local/state/nebius-vpngw/security-groups/project-a/gateway-a"
    path = root / SOURCES[source]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))
    path.chmod(0o600)
    return path


def _isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = (tmp_path / "home").resolve()
    home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.setattr(vm_ha_lifecycle, "VMHALifecycleStore", lambda _: NS(path=home / "life"))
    return home


def _retired(home: Path, source: str) -> bool:
    name = "security-groups-" + source + ".json"
    return (home / "repair" / "retired" / name).exists()


@pytest.mark.parametrize("source", SOURCES)
@pytest.mark.parametrize("change", CHANGES)
def test_retirement_refuses_contradictory_attachment_evidence_before_any_lookup(
    cloud,  # noqa: F811
    tmp_path,
    monkeypatch,
    change,
    source,
):
    state, manager = cloud
    value = _accepted_update(tmp_path, state, manager)
    _change(value, change)
    with pytest.raises(ValueError):
        apply.AttachmentJournal("project-a", "gateway-a").validate(value)
    home = _isolated_home(tmp_path, monkeypatch)
    path = _publish(home, value, source)
    before = path.read_bytes()
    (operation,) = state.operations.values()
    # Even a provider reply naming the tampered resource grants nothing.
    operation.resource_id = "other" if change == "foreign-id" else "compute-a"
    operation.sync_wait = Mock(wraps=operation.sync_wait)
    owner = _owner(home)
    lookup = Mock(wraps=owner.cloud.services.operations.ref)
    monkeypatch.setattr(owner.cloud.services.operations, "ref", lookup)
    with pytest.raises(ReceiptTypeError):
        repair_retirement.retire(owner)
    assert lookup.call_count == 0 and operation.sync_wait.call_count == 0
    assert path.read_bytes() == before and not _retired(home, source)
    assert owner.context == {}


@pytest.mark.parametrize("source", SOURCES)
def test_a_valid_attachment_receipt_still_settles_and_archives(
    cloud,  # noqa: F811
    tmp_path,
    monkeypatch,
    source,
):
    state, manager = cloud
    value = _accepted_update(tmp_path, state, manager)
    apply.AttachmentJournal("project-a", "gateway-a").validate(value)
    home = _isolated_home(tmp_path, monkeypatch)
    _publish(home, value, source)
    (operation,) = state.operations.values()
    operation.sync_wait = Mock(wraps=operation.sync_wait)
    owner = _owner(home)
    lookup = Mock(wraps=owner.cloud.services.operations.ref)
    monkeypatch.setattr(owner.cloud.services.operations, "ref", lookup)
    repair_retirement.retire(owner)
    assert lookup.call_count == 1 and operation.sync_wait.call_count == 1
    assert owner.context == {"metadata_retired": True} and _retired(home, source)


def test_a_valid_attachment_receipt_on_another_resource_is_never_archived(
    cloud,  # noqa: F811
    tmp_path,
    monkeypatch,
):
    state, manager = cloud
    value = _accepted_update(tmp_path, state, manager)
    home = _isolated_home(tmp_path, monkeypatch)
    path = _publish(home, value, "journal")
    before = path.read_bytes()
    (operation,) = state.operations.values()
    operation.resource_id = "other"
    owner = _owner(home)
    with pytest.raises(OperationResourceIdentityError):
        repair_retirement.retire(owner)
    assert path.read_bytes() == before and not _retired(home, "journal")
    assert owner.context == {}


def test_a_reviewed_successor_receipt_retires_only_under_its_successor_scope(
    rejected,  # noqa: F811
    tmp_path,
    monkeypatch,
):
    state, manager, parent, child, command, instances = rejected
    proposal = attachment_retry.plan(manager, parent, child.pending())
    state.timeout = True
    with pytest.raises(TimeoutError):
        command.execute(
            manager, object(), {}, instances, child, verify_ha=lambda: None, request_retry=proposal
        )
    state.timeout = False
    value = json.loads(child.path.read_text())
    transaction = value["transaction"]
    ((key, record),) = transaction["operations"].items()
    assert record["status"] == "accepted" and "gateway-a-0" in transaction["request_successors"]
    assert key != transaction["operation_id"]
    home = _isolated_home(tmp_path, monkeypatch)
    # The original scope's key for this successor's receipt binds nothing.
    moved = json.loads(json.dumps(value))
    original = attachment_retry.effect_key(
        transaction["approval"], 0, record["label"], transaction["operation_id"]
    )
    moved["transaction"]["operations"] = {original: record}
    path = _publish(home, moved, "journal")
    before = path.read_bytes()
    owner = _owner(home)
    with pytest.raises(ReceiptTypeError):
        repair_retirement.retire(owner)
    assert path.read_bytes() == before and owner.context == {}
    _publish(home, value, "journal")
    repair_retirement.retire(owner)
    assert owner.context == {"metadata_retired": True} and _retired(home, "journal")


def test_the_owner_and_retirement_share_one_receipt_validation(
    cloud,  # noqa: F811
    tmp_path,
):
    """The owner's journal check and its receipt binding call the same function."""
    state, manager = cloud
    value = _accepted_update(tmp_path, state, manager)
    ((key, record),) = value["transaction"]["operations"].items()
    assert attachment_retry.receipt_type(value, key, record) == "UpdateInstanceRequest"
    calls = []
    original = attachment_retry.validate_operation

    def spy(*args):
        calls.append(args[1])
        return original(*args)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(attachment_retry, "validate_operation", spy)
        apply.AttachmentJournal("project-a", "gateway-a").validate(value)
        attachment_retry.receipt_type(value, key, record)
    assert calls == [key, key]


def _reopen_update(tmp_path: Path, manager: Any, value: dict) -> Path:
    """The owner's own journal, rewritten in place, then reopened for the update."""
    path = tmp_path / "sg" / "recovery.json"
    path.write_text(json.dumps(value))
    with apply.AttachmentJournal("project-a", "gateway-a", root=tmp_path / "sg") as journal:
        apply.update_member(manager, journal, "gateway-a-0")
    return path


@pytest.mark.parametrize("reply", ["compute-a", "other"])
@pytest.mark.parametrize("entry", ["journal", "candidate", "update"])
def test_a_second_request_id_is_refused_before_any_wait_whatever_the_reply(
    cloud,  # noqa: F811
    tmp_path,
    monkeypatch,
    entry,
    reply,
):
    """Either ID could match the provider; the conflict itself is refused locally."""
    state, manager = cloud
    value = _accepted_update(tmp_path, state, manager)
    _change(value, "second-id")
    (operation,) = state.operations.values()
    operation.resource_id = reply
    operation.sync_wait = Mock(wraps=operation.sync_wait)
    home = _isolated_home(tmp_path, monkeypatch)
    owner = _owner(home)
    lookup = Mock(wraps=owner.cloud.services.operations.ref)
    monkeypatch.setattr(owner.cloud.services.operations, "ref", lookup)
    if entry == "update":
        path = tmp_path / "sg" / "recovery.json"
        expected = json.dumps(value).encode()
        # The owner's cold open refuses the journal with its own error contract.
        with pytest.raises(ValueError, match="Security Group apply transaction is invalid"):
            _reopen_update(tmp_path, manager, value)
    else:
        path = _publish(home, value, entry)
        expected = path.read_bytes()
        with pytest.raises(ReceiptTypeError):
            repair_retirement.retire(owner)
        assert lookup.call_count == 0 and not _retired(home, entry)
    assert operation.sync_wait.call_count == 0 and state.effects == 1
    assert path.read_bytes() == expected and owner.context == {}
    (record,) = json.loads(path.read_text())["transaction"]["operations"].values()
    assert record["status"] == "accepted" and record["resource_id"] is None


@pytest.mark.parametrize("reply", ["compute-a", "other"])
def test_a_cold_reopened_update_settles_only_its_approved_resource(
    cloud,  # noqa: F811
    tmp_path,
    reply,
):
    state, manager = cloud
    value = _accepted_update(tmp_path, state, manager)
    (operation,) = state.operations.values()
    operation.resource_id = reply
    operation.sync_wait = Mock(wraps=operation.sync_wait)
    path = tmp_path / "sg" / "recovery.json"
    if reply == "compute-a":
        _reopen_update(tmp_path, manager, value)
        (record,) = json.loads(path.read_text())["transaction"]["operations"].values()
        assert record["status"] == "settled" and record["resource_id"] == "compute-a"
    else:
        with pytest.raises(OperationResourceIdentityError):
            _reopen_update(tmp_path, manager, value)
        assert path.read_bytes() == json.dumps(value).encode()
    assert operation.sync_wait.call_count == 1 and state.effects == 1


def test_a_malformed_resource_version_never_reaches_the_error_chain(
    cloud,  # noqa: F811
    tmp_path,
    monkeypatch,
):
    state, manager = cloud
    value = _accepted_update(tmp_path, state, manager)
    _change(value, "malformed-version")
    ((key, record),) = value["transaction"]["operations"].items()
    for refuse in (
        lambda: apply.AttachmentJournal("project-a", "gateway-a").validate(value),
        lambda: attachment_retry.receipt_type(value, key, record),
    ):
        with pytest.raises((ValueError, ReceiptTypeError)) as raised:
            refuse()
        rendered = "".join(traceback.format_exception(raised.value))
        assert "recorded-version-text" not in rendered


@pytest.mark.parametrize("version", ["7", 7], ids=["text", "number"])
def test_historical_resource_versions_remain_valid(
    cloud,  # noqa: F811
    tmp_path,
    version,
):
    state, manager = cloud
    value = _accepted_update(tmp_path, state, manager)
    ((key, record),) = value["transaction"]["operations"].items()
    record["request_metadata"]["metadata"]["resource_version"] = version
    apply.AttachmentJournal("project-a", "gateway-a").validate(value)
    assert attachment_retry.receipt_type(value, key, record) == "UpdateInstanceRequest"
