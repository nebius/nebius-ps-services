"""Actual versioned MinIO plus authenticated native TLS Git reservation.

Ordinary tests challenge real storage conditions and inspect exact versions.
Named fault tests declare wire/process/restore interventions before invocation;
their evidence concerns consumer anti-replay, never installation birth, recovery
authorization, cloud durability or public availability.
"""

from __future__ import annotations

import copy
import json
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest
from tests.fixtures.installation_witness import Reply
from tests.integration.test_installation_intent import call
from tests.integration.test_installation_intent import native as native
from tests.integration.test_workspace_custody_s3 import objects as objects

from ai_support.contracts import canonical_json
from ai_support.deployment_control.installation_git import InstallationGit
from ai_support.deployment_control.installation_intent import reserve_intent
from ai_support.deployment_control.installation_intent_state import IntentError, _State
from ai_support.local_operators.journal_storage import JournalStorage

pytestmark = pytest.mark.local_network


def local(root, key):
    return json.loads((root / (key + ".json")).read_bytes())


def independent_original(native, original, name):
    """Declared original fixture copy; no claim of authorized bootstrap issuance."""
    root, key, _ = native.state(name)
    record = copy.deepcopy(original)
    record["custody_directory"] = str(root)
    native.store(root, key, record)
    return root, key, record


def versions(native, key, record, candidate, phases):
    observed = native.witness_peer.versions(key)
    assert len(observed) == len(phases)
    assert {row[1]["phase"] for row in observed} == set(phases)
    for _version, document, _etag, raw in observed:
        assert raw == canonical_json(document)
        assert document == {
            "format": "aep.installation-reservation-witness.v1",
            "intent": record["intent"],
            "repository": record["repository"],
            "expected_head": record["expected_head"],
            "candidate_commit": candidate,
            "witness": record["witness"],
            "phase": document["phase"],
        }
    return observed


def reject(native, root, key):
    try:
        result = call(native, root, key)
    except IntentError:
        return
    assert result.outcome in {"conflict", "unknown"}


def lose_dispatch_response(native):
    def drop(request, _reply):
        return False if request.method == "PUT" and request.phase == "dispatched" else None

    native.witness_peer.after_response = drop


def test_real_store_first_reservation_resume_and_exact_versions(native):
    root, key, record = native.state()
    first = call(native, root, key)
    assert first.outcome == "observed" and first.candidate_commit == native.head()
    before = versions(
        native, key, record, first.candidate_commit, {"prepared", "dispatched", "observed"}
    )
    assert call(native, root, key) == first and native.pushes == 1
    assert native.witness_peer.versions(key) == before
    successful = [
        request
        for request, status in native.witness_peer.events
        if request.method == "PUT" and status == 200
    ]
    assert [request.phase for request in successful] == ["prepared", "dispatched", "observed"]
    assert successful[0].create and successful[0].if_match is None
    assert all(not request.create and request.if_match for request in successful[1:])


def test_actual_minio_rejects_wrong_signature_without_witness_or_git_push(native):
    from ai_support.deployment_control.installation_witness import InstallationWitness

    root, key, _record = native.state()
    peer = native.witness_peer
    binding = replace(peer.binding, secret_access_key=secrets.token_hex(32))
    witness = InstallationWitness(JournalStorage(binding, peer.ca, peer.location["ca_sha256"]))
    try:
        with pytest.raises(IntentError):
            reserve_intent(root, key, cancel_event=threading.Event(), witness=witness)
    finally:
        assert witness.close()
    assert peer.events and all(status == 403 for _request, status in peer.events)
    assert not peer.versions(key) and native.pushes == 0 and native.head() == native.original


def test_independent_directories_same_physical_target_make_one_actual_push(native):
    first = native.state("host-one")
    second = independent_original(native, first[2], "host-two")
    barrier = threading.Barrier(2)

    def run(inputs):
        barrier.wait(5)
        return call(native, *inputs[:2])

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(run, inputs) for inputs in (first, second)]
        results = [future.result(timeout=45) for future in futures]
    assert any(result.outcome == "observed" for result in results)
    assert {result.outcome for result in results} <= {"observed", "unknown", "conflict"}
    assert native.pushes == 1
    candidate = native.head()
    assert {result.candidate_commit for result in results} == {candidate}
    versions(native, first[1], first[2], candidate, {"prepared", "dispatched", "observed"})
    assert all(call(native, *inputs[:2]).outcome == "observed" for inputs in (first, second))
    assert native.pushes == 1


@pytest.mark.parametrize(
    "field", ["storage_binding_id", "endpoint_url", "region", "bucket", "namespace", "ca_sha256"]
)
def test_contradictory_location_refuses_before_any_storage_or_git_push(native, field):
    root, key, record = native.state()
    alternate = {
        "storage_binding_id": "other-binding",
        "endpoint_url": "https://127.0.0.1:1",
        "region": "other-region",
        "bucket": "other-bucket",
        "namespace": "other_namespace",
        "ca_sha256": "f" * 64,
    }
    record["witness"][field] = alternate[field]
    native.store(root, key, record)
    with pytest.raises(IntentError):
        call(native, root, key)
    assert not native.witness_peer.events and native.pushes == 0
    assert native.head() == native.original and local(root, key)["phase"] == "bound"


def test_v1_is_rejected_without_inferring_external_location(native):
    root, key, record = native.state()
    record["format"] = "aep.installation-reservation.v1"
    del record["witness"]
    native.store(root, key, record)
    with pytest.raises(IntentError):
        call(native, root, key)
    assert not native.witness_peer.events and native.pushes == 0


@pytest.mark.parametrize("contradiction", ["intent", "repository"])
def test_contradictory_original_cannot_adopt_retained_external_dispatch(native, contradiction):
    root, key, record = native.state("original")
    lose_dispatch_response(native)
    assert call(native, root, key).outcome == "unknown"
    native.witness_peer.after_response = None
    candidate = local(root, key)["candidate_commit"]
    before = versions(native, key, record, candidate, {"prepared", "dispatched"})
    other_root, other_key, other = independent_original(native, record, "contradictory")
    if contradiction == "intent":
        other["intent"]["configuration_sha256"] = "9" * 64
    else:
        other["repository"]["prefix"] = "different-inventory"
    native.store(other_root, other_key, other)
    reject(native, other_root, other_key)
    assert native.pushes == 0 and native.head() == native.original
    assert native.witness_peer.versions(key) == before


def test_stale_actual_prepared_version_loses_real_cas_without_second_push(native):
    root, key, record = native.state()
    first = call(native, root, key)
    before = versions(
        native, key, record, first.candidate_commit, {"prepared", "dispatched", "observed"}
    )
    old_version, _document, old_etag, raw = next(
        row for row in before if row[1]["phase"] == "prepared"
    )
    # Explicit restoration plus stale observation. The actual store is untouched.
    native.command(
        "--git-dir=" + str(native.repo),
        "update-ref",
        "refs/heads/main",
        native.original,
        first.candidate_commit,
    )
    restored = dict(record, phase="prepared", candidate_commit=first.candidate_commit)
    native.store(root, key, restored)
    stale = Reply(
        200,
        (
            ("Content-Length", str(len(raw))),
            ("Content-Type", "application/json"),
            ("x-amz-version-id", old_version),
            ("ETag", old_etag),
        ),
        raw,
    )

    def stale_read(request):
        if (
            request.method == "GET"
            and request.key == native.witness_peer.object_key(key)
            and request.version_id is None
        ):
            return stale
        return None

    native.witness_peer.before_request = stale_read
    assert call(native, root, key).outcome == "unknown"
    assert any(
        request.phase == "dispatched" and status == 412
        for request, status in native.witness_peer.events
    )
    assert native.witness_peer.versions(key) == before
    assert native.pushes == 1 and native.head() == native.original


def test_lost_actual_dispatch_cas_reply_retains_version_without_authorizing_push(native):
    root, key, record = native.state()
    lose_dispatch_response(native)
    first = call(native, root, key)
    assert first.outcome == "unknown" and local(root, key)["phase"] == "dispatched"
    before = versions(native, key, record, first.candidate_commit, {"prepared", "dispatched"})
    native.witness_peer.after_response = None
    assert call(native, root, key).outcome == "unknown"
    assert native.witness_peer.versions(key) == before
    assert sum(request.phase == "dispatched" for request, _ in native.witness_peer.events) == 1
    assert native.pushes == 0 and native.head() == native.original


@pytest.mark.parametrize("fault", ["crash-before-push", "persisted-marker-error"])
def test_crash_or_marker_failure_consumes_automatic_sending(native, monkeypatch, fault):
    root, key, record = native.state()

    class DeclaredCrash(BaseException):
        pass

    def crash(_git, _candidate):
        raise DeclaredCrash()

    original = _State.update

    def marker(state, phase, candidate):
        original(state, phase, candidate)
        if phase == "dispatched":
            raise IntentError()

    with monkeypatch.context() as patch:
        if fault == "crash-before-push":
            patch.setattr(InstallationGit, "push", crash)
            with pytest.raises(DeclaredCrash):
                call(native, root, key)
        else:
            patch.setattr(_State, "update", marker)
            assert call(native, root, key).outcome == "unknown"
    candidate = local(root, key)["candidate_commit"]
    assert local(root, key)["phase"] == "dispatched"
    phases = {"prepared", "dispatched"} if fault == "crash-before-push" else {"prepared"}
    before = versions(native, key, record, candidate, phases)
    assert call(native, root, key).outcome == "unknown"
    assert native.witness_peer.versions(key) == before
    assert native.pushes == 0 and native.head() == native.original


def test_missing_external_prepare_is_not_recreated_by_local_prepared_resume(native):
    root, key, _record = native.state()

    def drop_before_create(request):
        return False if request.method == "PUT" and request.phase == "prepared" else None

    native.witness_peer.before_request = drop_before_create
    reject(native, root, key)
    assert local(root, key)["phase"] == "prepared"
    native.witness_peer.before_request = None
    reject(native, root, key)
    assert not native.witness_peer.versions(key)
    assert not any(request.method == "PUT" for request, _ in native.witness_peer.events)
    assert native.pushes == 0


def test_restore_local_bound_and_git_predecessor_cannot_resend(native):
    root, key, original = native.state()
    first = call(native, root, key)
    before = versions(
        native, key, original, first.candidate_commit, {"prepared", "dispatched", "observed"}
    )
    # Declared rollback injection restores both previously valid local state and
    # Git head while deliberately retaining independently owned witness custody.
    native.store(root, key, original)
    native.command(
        "--git-dir=" + str(native.repo),
        "update-ref",
        "refs/heads/main",
        native.original,
        first.candidate_commit,
    )
    reject(native, root, key)
    assert native.pushes == 1 and native.head() == native.original
    assert native.witness_peer.versions(key) == before


def test_delayed_original_cas_winner_keeps_send_while_other_host_cannot_take_over(native):
    root, key, record = native.state("winner")
    other = independent_original(native, record, "later-host")
    committed = threading.Event()

    def delay(request, reply):
        if request.method == "PUT" and request.phase == "dispatched" and reply.status == 200:
            committed.set()
            assert native.witness_peer.release.wait(15)
        return None

    native.witness_peer.after_response = delay
    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(call, native, root, key)
        try:
            assert committed.wait(15)
            later = executor.submit(call, native, *other[:2])
            assert later.result(timeout=15).outcome == "unknown"
            assert not first.done() and native.pushes == 0 and native.head() == native.original
        finally:
            native.witness_peer.release.set()
        result = first.result(timeout=30)
    assert result.outcome == "observed" and result.candidate_commit == native.head()
    versions(native, key, record, result.candidate_commit, {"prepared", "dispatched", "observed"})
    assert call(native, *other[:2]).outcome == "observed" and native.pushes == 1


def test_lost_actual_git_reply_reads_back_exact_original_and_marks_observed(native):
    root, key, record = native.state()
    native.lose_response = True
    first = call(native, root, key)
    assert first.outcome == "observed" and native.after_update.is_set()
    assert first.candidate_commit == native.head() and native.pushes == 1
    before = versions(
        native, key, record, first.candidate_commit, {"prepared", "dispatched", "observed"}
    )
    assert call(native, root, key) == first
    assert native.witness_peer.versions(key) == before and native.pushes == 1


@pytest.mark.parametrize("phase", ["dispatched", "observed"])
def test_contradictory_external_version_after_dispatch_stays_unknown(native, phase):
    root, key, record = native.state()
    if phase == "dispatched":
        lose_dispatch_response(native)
    original = call(native, root, key)
    native.witness_peer.after_response = None
    assert local(root, key)["phase"] == phase
    assert original.outcome == ("unknown" if phase == "dispatched" else "observed")
    before = native.witness_peer.versions(key)
    current = next(row for row in before if row[1]["phase"] == phase)
    contradictory = copy.deepcopy(current[1])
    contradictory["intent"]["configuration_sha256"] = "e" * 64
    peer = native.witness_peer
    # Declared administrative corruption of independent custody, after the real
    # product transition. This is an input fault, never product recovery proof.
    written = peer.observer.put_object(
        Bucket=peer.binding.bucket,
        Key=peer.object_key(key),
        Body=canonical_json(contradictory),
        ContentType="application/json",
        IfMatch=current[2],
    )
    assert written["VersionId"] and written["VersionId"] != "null"
    changed = peer.versions(key)
    assert len(changed) == len(before) + 1
    assert any(row[0] == written["VersionId"] and row[1] == contradictory for row in changed)
    pushes = native.pushes
    result = call(native, root, key)
    assert result.outcome == "unknown" and result.candidate_commit == original.candidate_commit
    assert native.pushes == pushes and peer.versions(key) == changed
    assert local(root, key)["intent"] == record["intent"]
