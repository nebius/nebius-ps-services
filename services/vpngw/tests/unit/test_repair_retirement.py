"""Obsolete metadata shape never substitutes for accepted-effect settlement."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_cloud_receipt_identity import _uncertain_receipt
from test_credential_enrollment import graph, managed
from tests.sdk_boundary import cloud_client

from nebius_vpngw.deploy import repair_retirement, vm_ha_lifecycle
from nebius_vpngw.deploy.replacement import Journal
from nebius_vpngw.deploy.replacement_cloud import effect_key
from nebius_vpngw.nebius.identities import CloudOperationIdError, OperationResourceIdentityError


@pytest.fixture
def owner(tmp_path, monkeypatch):
    lifecycle = tmp_path / "lifecycle.json"
    saves = []
    value = SimpleNamespace(
        context={},
        admission=SimpleNamespace(
            path=tmp_path / "config.yaml",
            intent={"project": "fixture-project", "gateway": "fixture-gateway"},
        ),
        cloud=SimpleNamespace(services=cloud_client()),
        directory=tmp_path / "repair",
        save=lambda: saves.append(True),
    )
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(
        vm_ha_lifecycle, "VMHALifecycleStore", lambda _: SimpleNamespace(path=lifecycle)
    )
    return value, lifecycle, saves


@pytest.mark.parametrize("transaction", ["broken", ["broken"], 42, True, None, {}, [], False, 0])
def test_retirement_accepts_opaque_invalid_transaction_shape(owner, transaction):
    value, lifecycle, saves = owner
    original = json.dumps({"transaction": transaction}).encode()
    lifecycle.write_bytes(original)
    lifecycle.chmod(0o600)

    repair_retirement.retire(value)

    assert value.context == {"metadata_retired": True}
    assert saves == [True]
    # Lifecycle publication owns its later replacement; retirement preserves it.
    assert lifecycle.read_bytes() == original


def test_retirement_does_not_interpret_customer_labels_as_receipts():
    update = {
        "status": "settled",
        "request_type": "UpdateInstanceRequest",
        "request_metadata": {"metadata": {"labels": {"status": "accepted"}}},
    }
    assert (
        list(repair_retirement.accepted({"transaction": {"operations": {"label": update}}})) == []
    )
    receipt = {"status": "accepted", "request_type": "StartInstanceRequest"}
    assert list(repair_retirement.accepted({"operations": {"request_metadata": receipt}})) == [
        receipt
    ]


def test_invalid_transaction_shape_does_not_hide_nested_accepted_effect(owner):
    value, lifecycle, saves = owner
    original = json.dumps(
        {
            "transaction": [
                {
                    "status": "accepted",
                    "cloud_operation_id": "fixture-operation",
                    "request_type": "UnsupportedRequest",
                }
            ]
        }
    ).encode()
    lifecycle.write_bytes(original)
    lifecycle.chmod(0o600)

    with pytest.raises(RuntimeError, match="no originating service binding"):
        repair_retirement.retire(value)

    assert value.context == {}
    assert saves == []
    assert lifecycle.read_bytes() == original


@pytest.mark.parametrize(
    "fields",
    [{}, {"cloud_operation_id": None}, {"cloud_operation_id": ""}, {"cloud_operation_id": 7}],
)
def test_retirement_rejects_accepted_receipt_without_valid_cloud_identity(owner, fields):
    value, lifecycle, saves = owner
    original = json.dumps(
        {"transaction": {"status": "accepted", "request_type": "StartInstanceRequest", **fields}}
    ).encode()
    lifecycle.write_bytes(original)
    lifecycle.chmod(0o600)

    with pytest.raises(CloudOperationIdError):
        repair_retirement.retire(value)

    assert value.context == {}
    assert saves == []
    assert lifecycle.read_bytes() == original


# --- owner receipts in retired envelopes --------------------------------------


def _replacement_envelope(tmp_path, monkeypatch, *, change=None):
    """A real replacement journal with one accepted stop, then ``change`` applied."""
    home = tmp_path.resolve()
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.setattr(
        vm_ha_lifecycle, "VMHALifecycleStore", lambda _: SimpleNamespace(path=home / "life")
    )
    root = home / ".local/state/nebius-vpngw/replacement/project-test/gateway-test"
    desired, provider = _uncertain_receipt(root, monkeypatch, accepted=True)
    with Journal(desired.project_id, desired.gateway_name, root=root) as journal:
        transaction = journal.state["transaction"]
        records = transaction["operations"]
        ((key, record),) = records.items()
        if change == "retyped":
            record["request_type"] = "DeleteDiskRequest"
        elif change == "digest":
            record["request_sha256"] = "1" * 64
        elif change == "member":
            records[effect_key(transaction["approval"], 1, "stop-old")] = records.pop(key)
        elif change == "outside":
            journal.state["bindings"]["copied"] = {**record}
        elif change == "malformed":
            transaction["operations"] = [record]
        elif change == "private":
            record.update(label="create-candidate")
            del record["request_type"], record["request_metadata"]
            records[effect_key(transaction["approval"], 0, "create-candidate")] = records.pop(key)
        if change == "malformed":
            # The owner's validator refuses it, so publish the content directly.
            journal.path.write_text(json.dumps(journal.state))
        elif change is not None:
            journal.save()
    owner = SimpleNamespace(
        context={},
        admission=SimpleNamespace(
            path=home / "config.yaml",
            intent={"project": desired.project_id, "gateway": desired.gateway_name},
        ),
        cloud=SimpleNamespace(services=cloud_client()),
        directory=home / "repair",
        save=lambda: None,
    )
    provider.calls.clear()
    return owner, provider, root / "recovery.json", home / "repair/retired"


@pytest.mark.parametrize("change", [None, "private"], ids=["stop", "private-creation"])
def test_retirement_settles_owner_receipts_on_their_originating_service(
    tmp_path, monkeypatch, change
):
    owner, provider, journal, retired = _replacement_envelope(tmp_path, monkeypatch, change=change)
    repair_retirement.retire(owner)
    assert provider.calls == [
        ("service", ".nebius.compute.v1.InstanceService"),
        ("poll", "operation-1"),
    ]
    assert owner.context == {"metadata_retired": True}
    assert not journal.exists() and (retired / "replacement-journal.json").exists()


@pytest.mark.parametrize("change", ["retyped", "digest", "member", "outside", "malformed"])
def test_retirement_refuses_contradictory_owner_receipts_before_any_lookup(
    tmp_path, monkeypatch, change
):
    owner, provider, journal, retired = _replacement_envelope(tmp_path, monkeypatch, change=change)
    original = journal.read_bytes()
    with pytest.raises(RuntimeError, match="receipt|request type|digest"):
        repair_retirement.retire(owner)
    assert provider.calls == []
    assert owner.context == {}
    assert journal.read_bytes() == original and not retired.exists()


def test_retirement_observes_a_foreign_resource_but_never_archives(tmp_path, monkeypatch):
    owner, provider, journal, retired = _replacement_envelope(tmp_path, monkeypatch)
    original = journal.read_bytes()
    provider.resource = "compute-other"
    with pytest.raises(OperationResourceIdentityError):
        repair_retirement.retire(owner)
    assert provider.calls == [
        ("service", ".nebius.compute.v1.InstanceService"),
        ("poll", "operation-1"),
    ]
    assert owner.context == {}
    assert journal.read_bytes() == original and not retired.exists()


def test_a_null_envelope_is_still_archived(owner):
    value, _lifecycle, saves = owner
    root = Path.home() / ".local/state/nebius-vpngw/replacement/fixture-project/fixture-gateway"
    root.mkdir(parents=True)
    (root / "recovery.json").write_text("null")
    (root / "recovery.json").chmod(0o600)
    repair_retirement.retire(value)
    assert value.context == {"metadata_retired": True} and saves == [True]
    assert (value.directory / "retired/replacement-journal.json").read_text() == "null"


def _enrollment_envelope(tmp_path, monkeypatch, label):
    """The real enrollment owner leaves ``label``'s creation accepted."""
    home = tmp_path.resolve()
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.setattr(
        vm_ha_lifecycle, "VMHALifecycleStore", lambda _: SimpleNamespace(path=home / "life")
    )
    state, journal, inspect, execute = graph.__wrapped__(home, monkeypatch, None)
    initial = inspect()
    with journal:
        journal.begin(initial.approval_record(), approval="a" * 64, execution_id="b" * 32)
        state.fail = (label, "accepted")
        with pytest.raises(managed.VMHAManagedCredentialError):
            execute(initial)
    path = home / ".local/state/nebius-vpngw/credential-enrollment/project-a/gateway-a"
    path.parent.mkdir(parents=True, exist_ok=True)
    journal.root.rename(path)
    owner = SimpleNamespace(
        context={},
        admission=SimpleNamespace(
            path=home / "config.yaml", intent={"project": "project-a", "gateway": "gateway-a"}
        ),
        cloud=SimpleNamespace(services=cloud_client()),
        directory=home / "repair",
        save=lambda: None,
    )
    return owner, state, path / "recovery.json"


@pytest.mark.parametrize(
    "label", ["service-account", "group", "membership", "permit", "authorized-key"]
)
def test_retirement_settles_each_accepted_enrollment_boundary(tmp_path, monkeypatch, label):
    owner, state, journal = _enrollment_envelope(tmp_path, monkeypatch, label)
    accepted = [
        record
        for record in json.loads(journal.read_text())["transaction"]["operations"].values()
        if record["status"] == "accepted"
    ]
    assert [record["label"] for record in accepted] == [label]
    submitted = list(state.calls)
    repair_retirement.retire(owner)
    # The originating IAM service, the exact accepted operation, no submission.
    assert state.lookups == [(label, "operation-" + label, False)]
    assert state.calls == submitted
    assert owner.context == {"metadata_retired": True}
    assert (owner.directory / "retired/credential-enrollment-journal.json").exists()


def test_retirement_refuses_a_retyped_enrollment_receipt(tmp_path, monkeypatch):
    owner, state, journal = _enrollment_envelope(tmp_path, monkeypatch, "group")
    value = json.loads(journal.read_text())
    for record in value["transaction"]["operations"].values():
        if record["status"] == "accepted":
            record["request_type"] = "CreateServiceAccountRequest"
    journal.write_text(json.dumps(value))
    original = journal.read_bytes()
    with pytest.raises(RuntimeError, match="request type"):
        repair_retirement.retire(owner)
    assert state.lookups == [] and owner.context == {}
    assert journal.read_bytes() == original
