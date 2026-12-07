"""Reservation decisions with controlled Git/S3 boundaries, not native qualification."""

import copy
import fcntl
import hashlib
import json
import secrets
import threading
from dataclasses import replace
from types import SimpleNamespace

import pytest
from tests.fixtures.lifecycle_identity import Issuer, protected

from ai_support.contracts import canonical_json
from ai_support.deployment_control import installation_intent as consumer
from ai_support.deployment_control.installation_git import GitCleanupPending
from ai_support.deployment_control.installation_intent_state import IntentError, _State, target_key
from ai_support.deployment_control.installation_witness import (
    InstallationCleanupPending,
    InstallationWitness,
)
from ai_support.local_operators.journal_storage import JournalStorage, StorageObservation
from ai_support.s3_io import ObjectStoreBinding


@pytest.fixture
def witness_owner(tmp_path):
    ca = Issuer(tmp_path).path
    binding = ObjectStoreBinding(
        storage_binding_id="installation",
        endpoint_url="https://store.example.invalid",
        region="region-1",
        bucket="fixture-bucket",
        namespace="recovery",
        access_key_id=secrets.token_hex(16),
        secret_access_key=secrets.token_hex(32),
    )
    storage = JournalStorage(binding, ca.read_bytes(), hashlib.sha256(ca.read_bytes()).hexdigest())
    owner = InstallationWitness(storage)
    try:
        yield owner
    finally:
        assert owner.close()
        ca.unlink()


@pytest.fixture
def world(tmp_path, witness_owner, monkeypatch):
    root = tmp_path / "original"
    root.mkdir(mode=0o700)
    intent = {
        "installation_id": "00000000-0000-4000-8000-000000000001",
        "operation_id": "00000000-0000-4000-8000-000000000002",
        "created_at": "2026-12-06T00:00:00Z",
        "cluster_uid": "cluster",
        "deployment_id": "deployment",
        "environment_id": "environment",
        "release_namespace": "aep",
        "release_name": "platform",
        "control_namespace": "control",
        "source_revision": "1" * 40,
        "release_sha256": "2" * 64,
        "configuration_sha256": "3" * 64,
        "owner": "helm",
        "recovery_references": ["original"],
    }
    key = target_key(intent)
    storage = witness_owner._storage
    location = {
        name: getattr(storage.binding, name)
        for name in (
            "storage_binding_id",
            "endpoint_url",
            "region",
            "bucket",
            "namespace",
        )
    }
    location["ca_sha256"] = storage._ca_sha256
    value = {
        "format": "aep.installation-reservation.v3",
        "custody_directory": str(root),
        "intent": intent,
        "repository": {
            "url": "https://git.example.invalid/repo.git",
            "ref": "refs/heads/main",
            "prefix": "reservations",
        },
        "transport": {
            "git_executable": "/usr/bin/git",
            "git_exec_path": "/usr/lib/git",
            "ca_file": "/protected/ca",
            "credential_file": "/protected/credential",
            "ca_sha256": location["ca_sha256"],
        },
        "expected_head": "a" * 40,
        "candidate_commit": None,
        "phase": "bound",
        "witness": location,
    }
    path = root / (key + ".json")
    protected(path, canonical_json(value))
    protected(root / (key + ".lock"), b"")
    w = SimpleNamespace(
        root=root,
        key=key,
        path=path,
        original=copy.deepcopy(value),
        witness=witness_owner,
        cancel=threading.Event(),
        versions=[],
        events=[],
        pushes=0,
        head="a" * 40,
        candidate="b" * 40,
        fault=None,
        stale=False,
        clean=True,
        git_closed=0,
    )

    def get(_storage, object_key, _expires, *, version_id=None):
        w.events.append(("get", version_id))
        assert object_key == "recovery/installation_reservations/" + key
        if not w.versions:
            return StorageObservation("unknown", True)
        selected = (
            (w.versions[0] if w.stale else w.versions[-1])
            if version_id is None
            else next(item for item in w.versions if item.version_id == version_id)
        )
        if w.fault == "null-version":
            return StorageObservation("verified", True, selected.raw, "null", selected.etag)
        if w.fault == "different-version-bytes" and version_id is not None:
            return StorageObservation("verified", True, b"{}", selected.version_id, selected.etag)
        return selected

    def put(_storage, object_key, raw, _expires, *, etag=None, create=False):
        phase = json.loads(raw)["phase"]
        w.events.append(("put", phase))
        local = json.loads(path.read_bytes())
        assert local["phase"] == phase or phase == "observed" and local["phase"] == "dispatched"
        if create and w.versions or not create and (not w.versions or w.versions[-1].etag != etag):
            return StorageObservation("conflict", True)
        if w.fault == "reject-dispatch" and phase == "dispatched":
            return StorageObservation("conflict", True)
        item = StorageObservation(
            "verified",
            True,
            raw,
            str(len(w.versions) + 1),
            '"opaque-' + str(len(w.versions) + 1) + '"',
        )
        w.versions.append(item)
        if w.fault == "cancel-dispatch" and phase == "dispatched":
            w.cancel.set()
        if w.fault == "lost-" + phase:
            return StorageObservation("unknown", True)
        return StorageObservation("verified", True, None, item.version_id, item.etag)

    def versioning(_storage, _expires):
        w.events.append(("versioning", None))
        return StorageObservation("unknown" if w.fault == "unversioned" else "verified", True)

    class Git:
        def __init__(self, state, cancel):
            self.state, self.cancel, self.deadline = state, cancel, 0

        def __enter__(self):
            return self

        def _check(self, _deadline):
            if self.cancel.is_set():
                raise IntentError()

        def fetch(self):
            return w.head

        def candidate(self):
            return w.candidate

        def push(self, candidate):
            w.pushes += 1
            if w.fault == "crash-before-push":
                w.pushes -= 1
                raise KeyboardInterrupt()
            w.head = candidate
            if w.fault == "lost-push":
                raise IntentError()

        def observed(self, head, candidate):
            return head == candidate

        def close(self):
            w.git_closed += 1
            if not w.clean:
                raise RuntimeError("controlled cleanup boundary")

    monkeypatch.setattr(JournalStorage, "get", get)
    monkeypatch.setattr(JournalStorage, "put", put)
    monkeypatch.setattr(JournalStorage, "versioning", versioning)
    monkeypatch.setattr(JournalStorage, "close", lambda _storage: w.clean)
    monkeypatch.setattr(consumer, "InstallationGit", Git)
    return w


def reserve(world):
    return consumer.reserve_intent(
        world.root, world.key, cancel_event=world.cancel, witness=world.witness
    )


def restore(world, value=None):
    protected(world.path, canonical_json(world.original if value is None else value))


def test_one_dispatch_and_exact_replay(world):
    assert reserve(world).outcome == "observed"
    assert reserve(world).outcome == "observed"
    assert world.pushes == 1
    assert [json.loads(v.raw)["phase"] for v in world.versions] == [
        "prepared",
        "dispatched",
        "observed",
    ]
    external = json.loads(world.versions[0].raw)
    assert set(external) == {
        "format",
        "intent",
        "repository",
        "expected_head",
        "candidate_commit",
        "witness",
        "phase",
    }
    assert "custody_directory" not in external and "transport" not in external
    assert str(world.root).encode() not in world.versions[0].raw
    assert all(("get", v.version_id) in world.events for v in world.versions)


@pytest.mark.parametrize("phase", ["prepared", "dispatched"])
def test_persisted_marker_crash_never_recreates_or_sends(world, monkeypatch, phase):
    original = _State.update

    def crash(state, next_phase, candidate):
        original(state, next_phase, candidate)
        if next_phase == phase:
            raise KeyboardInterrupt()

    monkeypatch.setattr(_State, "update", crash)
    with pytest.raises(KeyboardInterrupt):
        reserve(world)
    monkeypatch.setattr(_State, "update", original)
    before = len([event for event in world.events if event[0] == "put"])
    assert reserve(world).outcome == "unknown"
    assert len([event for event in world.events if event[0] == "put"]) == before
    assert world.pushes == 0


@pytest.mark.parametrize(
    "fault", ["lost-dispatched", "reject-dispatch", "cancel-dispatch", "crash-before-push"]
)
def test_consumed_dispatch_does_not_become_reusable_authority(world, fault):
    world.fault = fault
    if fault == "crash-before-push":
        with pytest.raises(KeyboardInterrupt):
            reserve(world)
    else:
        assert reserve(world).outcome == "unknown"
    world.fault = None
    world.cancel.clear()
    assert reserve(world).outcome == "unknown"
    assert world.pushes == 0


@pytest.mark.parametrize("fault", ["lost-prepared", "lost-observed", "lost-push"])
def test_reconcilable_lost_replies_do_not_resend(world, fault):
    world.fault = fault
    assert reserve(world).outcome == "observed"
    assert reserve(world).outcome == "observed"
    assert world.pushes == 1


@pytest.mark.parametrize("remote_head", ["a", "b"])
def test_restored_local_bound_cannot_replay_consumed_witness(world, remote_head):
    assert reserve(world).outcome == "observed"
    restore(world)
    world.head = remote_head * 40
    assert reserve(world).outcome == ("observed" if remote_head == "b" else "unknown")
    assert world.pushes == 1


def test_stale_prepared_read_cannot_bypass_atomic_dispatch_cas(world):
    assert reserve(world).outcome == "observed"
    restore(world)
    world.head = "a" * 40
    world.stale = True
    assert reserve(world).outcome == "unknown"
    assert world.pushes == 1 and len(world.versions) == 3


def test_contradictory_existing_command_is_conflict(world):
    assert reserve(world).outcome == "observed"
    changed = copy.deepcopy(world.original)
    changed["intent"]["operation_id"] = "00000000-0000-4000-8000-000000000003"
    restore(world, changed)
    assert reserve(world).outcome == "conflict"
    assert world.pushes == 1


@pytest.mark.parametrize("phase", ["dispatched", "observed"])
def test_contradictory_witness_after_dispatch_remains_unknown(world, phase):
    assert reserve(world).outcome == "observed"
    local = json.loads(world.path.read_bytes())
    local["phase"] = phase
    restore(world, local)
    remote = json.loads(world.versions[-1].raw)
    remote["repository"]["ref"] = "refs/heads/contradictory"
    world.versions[-1] = replace(world.versions[-1], raw=canonical_json(remote))
    previous_writes = [event for event in world.events if event[0] == "put"]

    assert reserve(world).outcome == "unknown"
    assert world.pushes == 1
    assert [event for event in world.events if event[0] == "put"] == previous_writes


@pytest.mark.parametrize(
    "field", ["storage_binding_id", "endpoint_url", "region", "bucket", "namespace", "ca_sha256"]
)
def test_actual_location_mismatch_refuses_before_any_io(world, field):
    changed = copy.deepcopy(world.original)
    changed["witness"][field] = "0" * 64 if field == "ca_sha256" else "other"
    restore(world, changed)
    with pytest.raises(IntentError):
        reserve(world)
    assert not world.events and world.git_closed == 0


@pytest.mark.parametrize("case", ["v1", "extra", "missing"])
def test_closed_local_v2_contract(world, case):
    changed = copy.deepcopy(world.original)
    if case == "v1":
        changed["format"] = "aep.installation-reservation.v1"
    elif case == "extra":
        changed["witness"]["authority"] = True
    else:
        del changed["witness"]["bucket"]
    restore(world, changed)
    with pytest.raises(IntentError):
        reserve(world)
    assert not world.events


@pytest.mark.parametrize("fault", ["null-version", "different-version-bytes"])
def test_unverified_exact_version_cannot_authorize_dispatch(world, fault):
    world.fault = "reject-dispatch"
    assert reserve(world).outcome == "unknown"
    restore(world)
    world.fault = fault
    with pytest.raises(IntentError):
        reserve(world)
    assert world.pushes == 0


def test_unversioned_store_refuses_without_creating_external_record(world):
    world.fault = "unversioned"
    with pytest.raises(IntentError):
        reserve(world)
    assert world.versions == [] and world.pushes == 0


def test_cleanup_pending_retains_both_owners_and_only_retries_cleanup(world):
    world.clean = False
    with pytest.raises(InstallationCleanupPending) as error:
        reserve(world)
    assert error.value.owner is world.witness and world.witness._git is not None
    assert world.witness.close() is False
    before = world.events.copy()
    world.clean = True
    assert world.witness.close() is True and world.witness._git is None
    assert world.events == before


def test_exact_concrete_witness_and_storage_required(world):
    with pytest.raises(IntentError):
        InstallationWitness(object())

    class Substitute(InstallationWitness):
        pass

    substitute = Substitute(world.witness._storage)
    with pytest.raises(IntentError):
        consumer.reserve_intent(
            world.root, world.key, cancel_event=world.cancel, witness=substitute
        )
    assert not world.events


def test_git_cleanup_completes_before_releasing_original_local_lock(world, monkeypatch):
    original = consumer.InstallationGit.close
    locked = []

    def close(git):
        with (world.root / (world.key + ".lock")).open("rb") as stream:
            try:
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                locked.append(True)
            else:
                locked.append(False)
        original(git)

    monkeypatch.setattr(consumer.InstallationGit, "close", close)
    assert reserve(world).outcome == "observed"
    assert locked == [True]


@pytest.mark.parametrize("failure", ["git-pending", "interrupt"])
def test_git_cleanup_failure_still_closes_storage_and_retains_owner(world, monkeypatch, failure):
    clean = False
    closes = []

    def close(git):
        if not clean:
            raise GitCleanupPending(git) if failure == "git-pending" else KeyboardInterrupt()

    def close_storage(_storage):
        closes.append(True)
        return True

    monkeypatch.setattr(consumer.InstallationGit, "close", close)
    monkeypatch.setattr(JournalStorage, "close", close_storage)
    with pytest.raises(InstallationCleanupPending) as error:
        reserve(world)
    assert error.value.owner is world.witness and closes == [True]
    assert world.witness._git is not None
    clean = True
    assert error.value.owner.close() is True
    assert world.witness._git is None and closes == [True, True]


def test_actual_ca_drift_is_rejected_before_io(world):
    world.witness._storage._ca += b"\n"
    with pytest.raises(IntentError, match="^installation_intent_unavailable$"):
        reserve(world)
    assert not world.events


def test_storage_subclass_is_not_accepted_as_the_concrete_owner(world):
    class Substitute(JournalStorage):
        pass

    substitute = object.__new__(Substitute)
    with pytest.raises(IntentError):
        InstallationWitness(substitute)


def test_cancellation_before_io_has_no_external_effect(world):
    world.cancel.set()
    with pytest.raises(IntentError):
        reserve(world)
    assert not world.events and world.pushes == 0


def test_owner_cannot_be_used_by_two_invocations(world):
    world.witness._acquire()
    try:
        with pytest.raises(IntentError):
            reserve(world)
        assert world.witness._active and not world.events
    finally:
        assert world.witness.close()
