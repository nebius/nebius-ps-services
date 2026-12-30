"""A replacement receipt grants only the member whose plan and results name it.

Members are replaced one at a time from one portable plan. A route receipt
belongs to the member whose primary allocation the approved route uses: only
that member's rebinding retires and recreates the route. A creation receipt
belongs to the member whose prepare result records what it created. A receipt
moved under another member's key, or a changed one, is refused from local
evidence before any route read, writer check, submission, operation lookup or
completion, and the journal keeps its history unchanged.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any
from unittest.mock import Mock

import pytest
from test_cloud_receipt_identity import Provider
from test_nebius_operation_observations import sdk_operation
from test_portable_receipt_recovery import _import, _two_members
from test_replacement_route_admission import _candidate_request
from test_replacement_routes import replacing, world  # noqa: F401
from tests.sdk_boundary import cloud_client

from nebius_vpngw.deploy import repair_retirement, replacement_trust, vm_ha_lifecycle
from nebius_vpngw.deploy import replacement_routes as routes
from nebius_vpngw.deploy.replacement import STEPS, Journal, digest
from nebius_vpngw.deploy.replacement_cloud import (
    Cloud,
    CloudOperationRejected,
    ReceiptTypeError,
    effect_key,
)
from nebius_vpngw.deploy.replacement_ordinary import OrdinaryReplacement

# --- route receipts ------------------------------------------------------------


@pytest.fixture
def routed(replacing, monkeypatch):  # noqa: F811
    """The route world with a stopped source and spies on its cloud checks."""
    state, _ledger, _cloud, approved = replacing
    stopped = Mock()
    monkeypatch.setattr(
        Cloud, "require_stopped", lambda cloud, identifier: stopped(cloud.member_index, identifier)
    )
    service = state.route_service
    service.get = Mock(wraps=service.get)
    service.operation_service = Mock(wraps=service.operation_service)
    return NS(
        state=state, service=service, approved=approved, create=service.create, stopped=stopped
    )


def _route_plan(approved: tuple[dict, ...], *, owner: int) -> Any:
    """Two members with distinct primary allocations; ``owner``'s carries the route."""
    first, second = _two_members().members
    allocations = [("allocation-0",), ("allocation-1",)]
    allocations[owner] = ("allocation",)
    first = replace(first, primary_allocations=allocations[0])
    second = replace(
        second, primary_allocations=allocations[1], public_allocations=("public-peer",)
    )
    return replace(
        _two_members(),
        project_id="project",
        gateway_name="gateway",
        members=(first, second),
        routes=approved,
    )


def _interrupt(s: Any, root: Path, *, owner: int, kind: str, status: str) -> Any:
    """``owner``'s rebinding applied ``kind`` but lost its reply, recorded as ``status``.

    ``accepted`` and ``settled`` are what a later reply for the same operation
    would have recorded. The transaction then resumes at the last member.
    """
    desired = _route_plan(s.approved, owner=owner)
    with Journal(desired.project_id, desired.gateway_name, root=root) as journal:
        journal.start(desired, digest(desired.mapping()))
        transaction = journal.state["transaction"]
        transaction.update(member=owner, step=STEPS.index("activate"), pending="activate")
        journal.save()
        if kind == "retire":
            s.state.lost = True
        else:

            def lose(request, **kwargs):
                s.state.lost = True
                return s.create(request, **kwargs)

            s.service.create = lose
        with pytest.raises(TimeoutError):
            routes.rebind(Cloud(cloud_client(), journal), s.approved, "allocation", "candidate")
        s.service.create = s.create
        records = transaction["operations"]
        (record,) = [item for item in records.values() if item["label"].startswith(kind)]
        assert record["status"] == "intent"
        if status != "intent":
            operation = list(s.state.operations.values())[-1]
            record.update(status=status, cloud_operation_id=operation.id)
            if status == "settled":
                record["resource_id"] = operation.resource_id
        transaction.update(member=1)
        journal.save()
    s.service.get.reset_mock()
    s.service.operation_service.reset_mock()
    return desired


def _rekey(root: Path, desired: Any, kind: str, *, to: int) -> str:
    with Journal(desired.project_id, desired.gateway_name, root=root) as journal:
        transaction = journal.state["transaction"]
        records = transaction["operations"]
        (key,) = [key for key, item in records.items() if item["label"].startswith(kind)]
        label = records[key]["label"]
        records[effect_key(transaction["approval"], to, label)] = records.pop(key)
        journal.save()
    return label


def _resume(entry: str, journal: Journal, s: Any, label: str) -> None:
    client = cloud_client()
    if entry == "rebind":
        routes.rebind(Cloud(client, journal), s.approved, "allocation", "candidate")
    elif entry == "settle":
        OrdinaryReplacement.settle(NS(services=client), journal)
    elif entry == "trust":
        replacement_trust.resolve(NS(_get_client=cloud_client), journal, None)
    else:
        Cloud(client, journal, member_index=0).completed(label)


def _untouched(s: Any, journal: Journal, before: bytes, effects: list) -> None:
    assert s.service.get.call_count == 0 and s.service.operation_service.call_count == 0
    assert s.state.effects == effects and journal.path.read_bytes() == before


@pytest.mark.parametrize("entry", ["rebind", "settle", "trust", "completed"])
@pytest.mark.parametrize("status", ["intent", "accepted", "settled"])
@pytest.mark.parametrize("kind", ["retire", "replace"])
def test_a_route_receipt_moved_to_another_members_key_is_refused_before_any_route_read(
    routed, tmp_path, monkeypatch, kind, status, entry
):
    s = routed
    root = tmp_path / "replacement"
    desired = _interrupt(s, root, owner=1, kind=kind, status=status)
    label = _rekey(root, desired, kind, to=0)
    effects = list(s.state.effects)
    discovery = Mock(side_effect=AssertionError("SSH discovery read"))
    monkeypatch.setattr(Cloud, "get_instance", discovery)
    with _import(root, desired) as journal:
        before = journal.path.read_bytes()
        with pytest.raises(ReceiptTypeError, match="another member's route"):
            _resume(entry, journal, s, label)
        _untouched(s, journal, before, effects)
    assert discovery.call_count == 0


@pytest.mark.parametrize("entry", ["rebind", "settle"])
def test_a_changed_route_deletion_is_refused_before_its_drift_read(routed, tmp_path, entry):
    s = routed
    root = tmp_path / "replacement"
    desired = _interrupt(s, root, owner=1, kind="retire", status="intent")
    with Journal(desired.project_id, desired.gateway_name, root=root) as journal:
        (record,) = journal.state["transaction"]["operations"].values()
        record["request_sha256"] = "0" * 64
        journal.save()
    effects = list(s.state.effects)
    with _import(root, desired) as journal:
        before = journal.path.read_bytes()
        with pytest.raises(ReceiptTypeError, match="digest"):
            _resume(entry, journal, s, "")
        _untouched(s, journal, before, effects)


@pytest.mark.parametrize("kind", ["retire", "replace"])
def test_an_unchanged_route_receipt_replays_once_with_its_original_key(routed, tmp_path, kind):
    s = routed
    root = tmp_path / "replacement"
    desired = _interrupt(s, root, owner=1, kind=kind, status="intent")
    submitted = len(s.state.effects)
    with _import(root, desired) as journal:
        OrdinaryReplacement.settle(NS(services=cloud_client()), journal)
        # The replay reused the original key: the provider recorded no new effect.
        assert len(s.state.effects) == submitted
        routes.rebind(Cloud(cloud_client(), journal), s.approved, "allocation", "candidate")
        statuses = {item["status"] for item in journal.state["transaction"]["operations"].values()}
    keys = [key for _, key in s.state.effects]
    assert len(keys) == len(set(keys)) and statuses == {"settled"}
    (route,) = s.state.routes.values()
    assert route.spec.next_hop.allocation.id == "candidate"


@pytest.mark.parametrize("status", ["intent", "accepted", "settled"])
def test_an_earlier_members_route_receipt_still_settles_under_its_own_key(
    routed, tmp_path, monkeypatch, status
):
    """Member zero's route, via its own allocation, while member one is current."""
    s = routed
    root = tmp_path / "replacement"
    desired = _interrupt(s, root, owner=0, kind="retire", status=status)
    submitted = len(s.state.effects)
    s.stopped.reset_mock()
    primary = Mock(return_value="candidate")
    monkeypatch.setattr(
        routes, "candidate_primary", lambda cloud, member: primary(cloud.member_index, member)
    )
    with _import(root, desired) as journal:
        OrdinaryReplacement.settle(NS(services=cloud_client()), journal)
        cloud = Cloud(cloud_client(), journal, member_index=0)
        assert cloud.completed("retire-route-" + s.approved[0]["id"]) == s.approved[0]["id"]
        assert (
            Cloud(cloud_client(), journal).completed("retire-route-" + s.approved[0]["id"]) is None
        )
    assert len(s.state.effects) == submitted
    if status == "intent":
        s.stopped.assert_called_once_with(0, desired.members[0].compute_id)
        primary.assert_called_once_with(0, desired.mapping()["members"][0])
    else:
        s.stopped.assert_not_called()
        primary.assert_not_called()


def _retirement_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source: Path) -> Any:
    home = (tmp_path / "home").resolve()
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.setattr(vm_ha_lifecycle, "VMHALifecycleStore", lambda _: NS(path=home / "life"))
    path = home / ".local/state/nebius-vpngw/replacement/project/gateway/recovery.json"
    path.parent.mkdir(parents=True)
    path.write_bytes(source.read_bytes())
    path.chmod(0o600)
    owner = NS(
        context={},
        admission=NS(path=home / "config", intent={"project": "project", "gateway": "gateway"}),
        cloud=NS(services=cloud_client()),
        directory=home / "repair",
        save=lambda: None,
    )
    return owner, path


@pytest.mark.parametrize("moved", [True, False], ids=["moved", "unchanged"])
def test_retirement_reopens_an_accepted_route_receipt_only_under_its_members_key(
    routed, tmp_path, monkeypatch, moved
):
    s = routed
    root = tmp_path / "replacement"
    desired = _interrupt(s, root, owner=1, kind="retire", status="accepted")
    if moved:
        _rekey(root, desired, "retire", to=0)
    owner, path = _retirement_home(tmp_path, monkeypatch, root / "recovery.json")
    before = path.read_bytes()
    retired = owner.directory / "retired" / "replacement-journal.json"
    if moved:
        with pytest.raises(ReceiptTypeError, match="another member's route"):
            repair_retirement.retire(owner)
        assert s.service.operation_service.call_count == 0
        assert path.read_bytes() == before and not retired.exists() and owner.context == {}
    else:
        repair_retirement.retire(owner)
        assert s.service.operation_service.call_count == 1
        assert retired.exists() and owner.context == {"metadata_retired": True}


# --- private Compute creation receipts -----------------------------------------


def _created(root: Path, monkeypatch: pytest.MonkeyPatch, *, member: int, mode: str) -> Any:
    """Member ``member``'s candidate creation, with member zero's prepare result recorded."""
    desired = _two_members()
    provider = Provider(monkeypatch, mode=mode)
    provider.resource = "compute-new" if member == 0 else "compute-peer-new"
    with Journal(desired.project_id, desired.gateway_name, root=root) as journal:
        journal.start(desired, digest(desired.mapping()))
        transaction = journal.state["transaction"]
        prepared = {
            "compute_id": "compute-new",
            "disk_id": "disk-new",
            "temporary_allocation_id": "management-a",
        }
        if member == 1:
            transaction["results"]["0:prepare"] = prepared
        transaction.update(member=member)
        journal.save()
        cloud = Cloud(cloud_client(), journal)
        try:
            cloud.mutate(
                "create-candidate", _candidate_request(journal, desired.members[member], cloud)
            )
        except (TimeoutError, RuntimeError):
            pass
        (record,) = cloud.records.values()
        assert "request_type" not in record and "request_metadata" not in record
        if member == 0:
            transaction["results"]["0:prepare"] = prepared
            transaction.update(member=1, step=0, pending="prepare")
        journal.save()
        assert "private-bootstrap-text" not in journal.path.read_text()
    provider.calls.clear()
    return desired, provider


@pytest.mark.parametrize("entry", ["settle", "completed", "observe"])
def test_a_settled_creation_moved_to_another_member_grants_nothing(tmp_path, monkeypatch, entry):
    root = tmp_path / "replacement"
    desired, provider = _created(root, monkeypatch, member=0, mode="complete")
    with Journal(desired.project_id, desired.gateway_name, root=root) as journal:
        transaction = journal.state["transaction"]
        records = transaction["operations"]
        (key,) = records
        records[effect_key(transaction["approval"], 1, "create-candidate")] = records.pop(key)
        journal.save()
    with _import(root, desired) as journal:
        before = journal.path.read_bytes()
        cloud = Cloud(cloud_client(), journal)
        with pytest.raises(ReceiptTypeError, match="another member's resource"):
            if entry == "settle":
                cloud.settle()
            elif entry == "completed":
                cloud.completed("create-candidate")
            else:
                cloud.observe_compute_completion("create-candidate")
        assert provider.calls == [] and journal.path.read_bytes() == before


def test_an_earlier_members_settled_creation_still_completes_under_its_own_key(
    tmp_path, monkeypatch
):
    root = tmp_path / "replacement"
    desired, provider = _created(root, monkeypatch, member=0, mode="complete")
    with _import(root, desired) as journal:
        Cloud(cloud_client(), journal).settle()
        earlier = Cloud(cloud_client(), journal, member_index=0)
        assert earlier.completed("create-candidate") == "compute-new"
        assert earlier.observe_compute_completion("create-candidate") == "compute-new"
        assert Cloud(cloud_client(), journal).completed("create-candidate") is None
    assert provider.calls == []


@pytest.mark.parametrize("entry", ["settle", "observe"])
@pytest.mark.parametrize("reply", ["compute-new", "compute-peer-new"], ids=["foreign", "own"])
def test_a_creation_reply_naming_another_members_resource_is_never_settled(
    tmp_path, monkeypatch, entry, reply
):
    """Member one's creation was accepted; the provider is the first to name its result."""
    root = tmp_path / "replacement"
    desired, provider = _created(root, monkeypatch, member=1, mode="delay")
    provider.mode, provider.resource = "complete", reply
    with _import(root, desired) as journal:
        cloud = Cloud(cloud_client(), journal)
        if reply == "compute-new":
            with pytest.raises(ReceiptTypeError, match="another member's resource"):
                if entry == "settle":
                    cloud.settle()
                else:
                    cloud.observe_compute_completion("create-candidate")
        elif entry == "settle":
            cloud.settle()
        else:
            assert cloud.observe_compute_completion("create-candidate") == reply
        (record,) = json.loads(journal.path.read_text())["transaction"]["operations"].values()
    settled = entry == "settle" and reply == "compute-peer-new"
    assert record["status"] == ("settled" if settled else "accepted")
    assert record.get("resource_id") == (reply if settled else None)
    assert "request_type" not in record and "request_metadata" not in record
    assert provider.calls == [
        ("service", ".nebius.compute.v1.InstanceService"),
        ("poll", "operation-1"),
    ]


# --- private Compute creation receipts at retirement ---------------------------

CREATED_CALLS = [("service", ".nebius.compute.v1.InstanceService"), ("poll", "operation-1")]


def _retiring_created(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, member: int, source: str
) -> Any:
    """Member ``member``'s accepted private creation, left as ``source`` for retirement."""
    home = (tmp_path / "home").resolve()
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.setattr(vm_ha_lifecycle, "VMHALifecycleStore", lambda _: NS(path=home / "life"))
    desired = _two_members()
    root = home / ".local/state/nebius-vpngw/replacement" / desired.project_id
    root = root / desired.gateway_name
    desired, provider = _created(root, monkeypatch, member=member, mode="delay")
    path = root / "recovery.json"
    if source == "candidate":
        candidate = root / ".recovery.json.vpngw-recovery/candidate"
        candidate.parent.mkdir(exist_ok=True)
        path = path.rename(candidate)
    owner = NS(
        context={},
        admission=NS(
            path=home / "config",
            intent={"project": desired.project_id, "gateway": desired.gateway_name},
        ),
        cloud=NS(services=cloud_client()),
        directory=home / "repair",
        save=lambda: None,
    )
    retired = owner.directory / "retired" / f"replacement-{source}.json"
    return owner, provider, path, retired


def _kept(owner: Any, path: Path, before: bytes, retired: Path) -> None:
    assert path.read_bytes() == before and not retired.exists() and owner.context == {}


@pytest.mark.parametrize("source", ["journal", "candidate"])
@pytest.mark.parametrize("member", [0, 1])
@pytest.mark.parametrize("reply", ["compute-new", "compute-peer-new", ""])
def test_retirement_settles_a_private_creation_only_on_a_result_its_member_owns(
    tmp_path, monkeypatch, source, member, reply
):
    """Member zero's prepare recorded compute-new; member one's names nothing yet.

    A confirmed success reporting no resource is its owner's to judge, as it is
    when ``Cloud`` settles it: member zero's recorded result must be reported.
    """
    owner, provider, path, retired = _retiring_created(
        tmp_path, monkeypatch, member=member, source=source
    )
    before = path.read_bytes()
    provider.mode, provider.resource = "complete", reply
    owns = reply == ("compute-new" if member == 0 else "compute-peer-new") or (
        member == 1 and not reply
    )
    if owns:
        repair_retirement.retire(owner)
        assert retired.read_bytes() == before and not path.exists()
        assert owner.context == {"metadata_retired": True}
    else:
        with pytest.raises(ReceiptTypeError):
            repair_retirement.retire(owner)
        _kept(owner, path, before, retired)
    assert provider.calls == CREATED_CALLS


def _settled_reply(resource: str, *, code: int, readable: bool) -> Any:
    """A done reply reporting ``resource`` with status ``code``, or with no readable success."""

    def poll(self: Provider, raw: Any, **_options: Any) -> Any:
        self.calls.append(("poll", raw.id))
        result = sdk_operation(resource_id=resource, status_code=code)
        result.sync_wait = lambda **_options: None
        if not readable:
            result.successful = lambda: None
        return NS(wait=lambda: result)

    return poll


@pytest.mark.parametrize("member", [0, 1])
@pytest.mark.parametrize("resource", ["compute-new", "compute-peer-new", ""])
def test_failed_creation_checks_ownership_before_recovery_and_retirement(
    tmp_path, monkeypatch, member, resource
):
    monkeypatch.setattr(Provider, "poll", _settled_reply(resource, code=9, readable=True))
    owner, provider, path, retired = _retiring_created(
        tmp_path, monkeypatch, member=member, source="journal"
    )
    before = path.read_bytes()
    expected = "compute-new" if member == 0 else "compute-peer-new"
    foreign = resource != "" and resource != expected
    error = ReceiptTypeError if foreign else CloudOperationRejected

    intent = owner.admission.intent
    with Journal(intent["project"], intent["gateway"], root=path.parent) as journal:
        with pytest.raises(error):
            OrdinaryReplacement.settle(owner.cloud, journal)
        (record,) = journal.state["transaction"]["operations"].values()
        assert record["status"] == ("accepted" if foreign else "failed")
    assert provider.calls == CREATED_CALLS

    provider.calls.clear()
    if foreign:
        _kept(owner, path, before, retired)
        with pytest.raises(ReceiptTypeError):
            repair_retirement.retire(owner)
        _kept(owner, path, before, retired)
        assert provider.calls == CREATED_CALLS
        return

    failed = path.read_bytes()
    (stored,) = json.loads(failed)["transaction"]["operations"].values()
    assert stored["failure"] == {"kind": "operation", "code": "FAILED_PRECONDITION"}
    repair_retirement.retire(owner)
    assert provider.calls == []
    assert retired.read_bytes() == failed and not path.exists()
    assert owner.context == {"metadata_retired": True}


@pytest.mark.parametrize("source", ["journal", "candidate"])
@pytest.mark.parametrize(
    ("member", "resource", "code", "readable", "retires"),
    [
        (0, "compute-peer-new", 9, True, False),
        (0, "compute-peer-new", 0, False, False),
        (1, "compute-new", 9, True, False),
        (1, "compute-new", 0, False, False),
        (0, "", 9, True, True),
        (1, "", 9, True, True),
    ],
    ids=[
        "foreign-failed-0",
        "foreign-unreadable-0",
        "foreign-failed-1",
        "foreign-unreadable-1",
        "terminal-failure-0",
        "terminal-failure-1",
    ],
)
def test_a_reported_creation_result_meets_its_owner_whatever_the_status(
    tmp_path, monkeypatch, source, member, resource, code, readable, retires
):
    """A resource another member owns is refused even when the reply failed or
    its success cannot be read; a terminal failure reporting none still settles."""
    monkeypatch.setattr(Provider, "poll", _settled_reply(resource, code=code, readable=readable))
    owner, provider, path, retired = _retiring_created(
        tmp_path, monkeypatch, member=member, source=source
    )
    before = path.read_bytes()
    if retires:
        repair_retirement.retire(owner)
        assert retired.read_bytes() == before and not path.exists()
        assert owner.context == {"metadata_retired": True}
    else:
        with pytest.raises(ReceiptTypeError, match="member.s (resource|result)"):
            repair_retirement.retire(owner)
        _kept(owner, path, before, retired)
    assert provider.calls == CREATED_CALLS


def test_one_contradicted_envelope_keeps_every_envelope_unretired(tmp_path, monkeypatch):
    """Member one's journal fits the reply; member zero's candidate does not."""
    owner, _first, journal, retired = _retiring_created(
        tmp_path / "journal", monkeypatch, member=1, source="journal"
    )
    other, provider, candidate, _retired = _retiring_created(
        tmp_path / "candidate", monkeypatch, member=0, source="candidate"
    )
    moved = journal.parent / ".recovery.json.vpngw-recovery/candidate"
    moved.parent.mkdir()
    candidate.rename(moved)
    monkeypatch.setattr(Path, "home", lambda: (tmp_path / "journal" / "home").resolve())
    before = journal.read_bytes(), moved.read_bytes()
    provider.mode, provider.resource = "complete", "compute-peer-new"
    with pytest.raises(ReceiptTypeError):
        repair_retirement.retire(owner)
    assert (journal.read_bytes(), moved.read_bytes()) == before
    assert not retired.parent.exists() and owner.context == {}
    assert provider.calls == CREATED_CALLS * 2
