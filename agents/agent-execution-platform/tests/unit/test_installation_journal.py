"""Declared unit faults at journal authority, dispatch and cleanup boundaries."""

import asyncio
import copy
import dataclasses
import json
import threading
from datetime import UTC, datetime, timedelta
from time import monotonic
from types import SimpleNamespace

import httpx
import pytest
from tests.fixtures.lifecycle_identity import protected
from tests.unit.test_installation_issuer import issuance as issuance
from tests.unit.test_installation_originals import original as original
from tests.unit.test_installation_originals import preflight as preflight
from tests.unit.test_installation_witness import witness_owner as witness_owner
from tests.unit.test_installation_witness import world as world
from tests.unit.test_local_journal import inputs as inputs

from ai_support.configuration_artifacts import _profile_projection
from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import installation_journal as owner
from ai_support.deployment_control import installation_journal_authority as authority_owner
from ai_support.deployment_control import installation_journal_custody as custody_owner
from ai_support.deployment_control.installation_intent import ReservationObservation
from ai_support.deployment_control.installation_intent_state import IntentError
from ai_support.deployment_control.installation_originals import _source_digests
from ai_support.deployment_control.installation_target import InstallationTargetObservation
from ai_support.deployment_control.kubernetes_ownership import ObservedObject
from ai_support.local_operators.inputs import LocalOperatorError
from ai_support.local_operators.journal import InstallationLocator, digest, pin_name
from ai_support.local_operators.journal_storage import JournalStorage, StorageObservation


def test_sdk_effect_expiry_cannot_outlive_observed_target(tmp_path):
    session = object.__new__(owner._Initialization)
    session.cancel, session.stop = threading.Event(), threading.Event()
    session.end = monotonic() + 300
    session.target = SimpleNamespace(expires_at=datetime.now(UTC) + timedelta(seconds=1))
    assert session.expires() <= session.target.expires_at


class MemoryStore:
    """Declared unit model: immutable versions and atomic IfMatch/create-only writes."""

    def __init__(self):
        self.versions, self.latest, self.writes = {}, {}, []
        self.lock = threading.Lock()
        self.drop_phase = self.stale = self.fail_version = None
        self.before_put = None

    def get(self, key, expires, *, version_id=None):
        with self.lock:
            vid = version_id or self.stale or self.latest.get(key)
            if vid is None or vid == self.fail_version or (key, vid) not in self.versions:
                return StorageObservation("unknown", True)
            raw = self.versions[key, vid]
            return StorageObservation("verified", True, raw, vid, '"' + vid + '"')

    def put(self, key, raw, expires, *, etag=None, create=False):
        if self.before_put:
            self.before_put(key, raw)
        with self.lock:
            prior = self.latest.get(key)
            if (create and prior is not None) or (not create and etag != '"' + str(prior) + '"'):
                return StorageObservation("conflict", True)
            vid = str(len(self.writes) + 1)
            self.versions[key, vid] = raw
            self.latest[key] = vid
            self.writes.append((key, strict_json(raw)))
            if strict_json(raw).get("phase") == self.drop_phase:
                return StorageObservation("unknown", True)
            return StorageObservation("verified", True, None, vid, '"' + vid + '"')


@pytest.fixture
def journal(issuance, inputs, monkeypatch):
    w = issuance
    profile, _, binding = copy.deepcopy(inputs)
    profile["metadata"]["name"] = "deployment"
    profile["spec"]["namespace_bindings"]["control"] = "control"
    profile["spec"]["configuration_repositories"][0]["environment_id"] = "environment"
    for field in ("configuration_digest", "release_manifest_digest"):
        del profile["spec"][field]
    original = dataclasses.replace(w.kwargs["original_inputs"], raw_payload=canonical_json(profile))
    w.kwargs["original_inputs"] = original
    w.authority["intent"]["configuration_sha256"] = digest(original.raw_payload)
    w.authority["input_sha256"] = [
        list(row)
        for row in _source_digests(
            original, w.kwargs["selection"], w.kwargs["review_inputs"], w.kwargs["verifier"]
        )
    ]
    protected(w.root / "original-authority.json", canonical_json(w.authority))
    binding["ca_file"] = str(w.kwargs["runtime"].ca_file)
    binding["ca_sha256"] = w.authority["target"]["ca_sha256"]
    raw_binding = canonical_json(binding)
    protected(w.root / "journal-binding.json", raw_binding)
    assembled = canonical_json(
        _profile_projection(
            original.raw_payload, digest(original.raw_payload), digest(original.raw_manifest)
        )
    )
    w.journal_authority = {
        "format": "aep.installation-journal-authority.v1",
        "original_authority_sha256": digest(canonical_json(w.authority)),
        "identity": {
            "deployment_id": "deployment",
            "environment_id": "environment",
            "recovery_generation": "original-generation",
        },
        "initialization_id": "journal-original",
        "operation_id": "journal-operation",
        "profile_sha256": digest(assembled),
        "binding_sha256": digest(raw_binding),
    }
    protected(w.root / "journal-authority.json", canonical_json(w.journal_authority))
    w.originals, _, _ = authority_owner._load(
        w.root,
        w.kwargs["runtime"],
        w.kwargs["witness"],
        original,
        w.kwargs["selection"],
        w.kwargs["review_inputs"],
        w.kwargs["verifier"],
    )
    w.store = MemoryStore()
    monkeypatch.setattr(
        JournalStorage, "versioning", lambda *_: StorageObservation("verified", True)
    )
    monkeypatch.setattr(
        JournalStorage, "get", lambda _, *args, **kwargs: w.store.get(*args, **kwargs)
    )
    monkeypatch.setattr(
        JournalStorage, "put", lambda _, *args, **kwargs: w.store.put(*args, **kwargs)
    )
    w.namespace_calls = w.posts = 0
    w.pin_body = None
    w.pin_uid = "original-pin-uid"
    w.target_fault = w.post_fault = None

    async def issue(**kwargs):
        w.calls.append("issuer")
        return ReservationObservation("observed", w.authority["intent"]["operation_id"], "b" * 40)

    async def target(runtime, expected_file):
        w.namespace_calls += 1
        expected = strict_json(expected_file.read_bytes())
        if w.target_fault:
            w.target_fault(w.namespace_calls)
        now = datetime.now(UTC)
        return InstallationTargetObservation(
            "deployment",
            "environment",
            runtime.api_origin,
            expected["ca_sha256"],
            digest(expected_file.read_bytes()),
            *(
                ObservedObject(**expected[name], resource_version="opaque")
                for name in ("cluster_namespace", "control_namespace")
            ),
            now,
            now,
            0.0,
            datetime.fromisoformat(expected["expires_at"]),
        )

    def reply(request):
        import base64

        if request.method == "POST":
            w.posts += 1
            document = json.loads(request.content)
            if w.pin_body is not None:
                return httpx.Response(409)
            w.pin_body = document["data"]
            if w.post_fault:
                w.post_fault(w)
        elif request.url.path.endswith("/journal-reader"):
            document = {
                "data": {
                    "credentials": base64.b64encode(
                        canonical_json(
                            {
                                "access_key_id": "unit-access",
                                "secret_access_key": "unit-secret",
                                "session_token": None,
                            }
                        )
                    ).decode()
                }
            }
            return httpx.Response(
                200,
                json={
                    "apiVersion": "v1",
                    "kind": "Secret",
                    "type": "Opaque",
                    "immutable": True,
                    "metadata": {
                        "name": "journal-reader",
                        "namespace": "control",
                        "uid": "credentials-uid",
                    },
                    **document,
                },
            )
        elif w.pin_body is None:
            return httpx.Response(404)
        return httpx.Response(
            201 if request.method == "POST" else 200,
            json={
                "apiVersion": "v1",
                "kind": "Secret",
                "type": "Opaque",
                "immutable": True,
                "metadata": {
                    "name": pin_name(w.originals.scope),
                    "namespace": "control",
                    "uid": w.pin_uid,
                },
                "data": w.pin_body,
            },
        )

    client_type = httpx.AsyncClient
    w.clients = []

    def client(**kwargs):
        instance = client_type(**kwargs, transport=httpx.MockTransport(reply))
        w.clients.append(instance)
        return instance

    monkeypatch.setattr(owner, "issue_installation_intent", issue)
    monkeypatch.setattr(owner, "observe_installation_target", target)
    monkeypatch.setattr(custody_owner.httpx, "AsyncClient", client)
    return w


def run(w):
    return asyncio.run(owner.initialize_installation_journal(**w.kwargs))


def replay(w):
    path = w.kwargs["private_directory"].parent / (
        "replay-" + str(len(list(w.kwargs["private_directory"].parent.iterdir())))
    )
    path.mkdir(mode=0o700)
    w.kwargs["private_directory"] = path
    return run(w)


def witness_rows(w):
    return [value for key, value in w.store.writes if "/journal_initializations/" in key]


def test_original_flow_publishes_exact_locator_then_complete_replay_never_resends(journal):
    w = journal
    locator = run(w)
    assert type(locator) is InstallationLocator
    assert [r["phase"] for r in witness_rows(w)] == [
        "prepared",
        "pin_dispatched",
        "pin_observed",
        "genesis_dispatched",
        "complete",
    ]
    assert w.posts == 1
    assert locator.raw == (w.root / authority_owner.LOCATOR).read_bytes()
    assert witness_rows(w)[-1]["installation"] == locator.values()
    assert replay(w).raw == locator.raw
    (w.root / authority_owner.LOCATOR).unlink()  # Declared local-artifact-loss fault.
    assert replay(w).raw == locator.raw
    assert w.posts == 1 and len(w.store.writes) == 6
    assert all(client.is_closed for client in w.clients)


@pytest.mark.parametrize("phase", ["pin_dispatched", "genesis_dispatched"])
def test_lost_dispatch_cas_response_is_consumed_without_effect_or_restored_permission(
    journal, phase
):
    w = journal
    w.store.drop_phase = phase
    with pytest.raises(owner.InstallationJournalError):
        run(w)
    assert w.posts == (0 if phase == "pin_dispatched" else 1)
    writes = len(w.store.writes)
    with pytest.raises(owner.InstallationJournalError):
        replay(w)
    assert len(w.store.writes) == writes
    assert not (w.root / authority_owner.LOCATOR).exists()


def test_lost_post_reply_never_adopts_same_name_matching_secret(journal):
    w = journal
    w.post_fault = lambda _: (_ for _ in ()).throw(httpx.ReadError("private-response"))
    with pytest.raises(owner.InstallationJournalError, match="^installation_journal_unresolved$"):
        run(w)
    assert w.posts == 1 and w.pin_body is not None
    w.post_fault = None
    with pytest.raises(owner.InstallationJournalError):
        replay(w)
    assert w.posts == 1 and witness_rows(w)[-1]["phase"] == "pin_dispatched"


def test_lost_genesis_reply_never_adopts_latest_matching_version(journal):
    w = journal
    w.store.drop_phase = "publishing"
    with pytest.raises(owner.InstallationJournalError):
        run(w)
    assert any(value.get("format") == "aep.local-journal-head.v1" for _, value in w.store.writes)
    writes = len(w.store.writes)
    with pytest.raises(owner.InstallationJournalError):
        replay(w)
    assert len(w.store.writes) == writes and witness_rows(w)[-1]["phase"] == "genesis_dispatched"


def test_exact_pin_post_body_required_before_pin_observed(journal):
    w = journal
    w.post_fault = lambda world: world.pin_body.update({"initialization.json": "e30="})
    with pytest.raises(owner.InstallationJournalError):
        run(w)
    assert [r["phase"] for r in witness_rows(w)] == ["prepared", "pin_dispatched"]


def test_namespace_failure_after_pin_prevents_genesis_and_locator(journal):
    w = journal

    def changed(count):
        if count == 2:
            raise ValueError("replaced namespace")

    w.target_fault = changed
    with pytest.raises(owner.InstallationJournalError):
        run(w)
    assert w.posts == 1 and len(w.store.writes) == 2


@pytest.mark.parametrize(
    "field",
    [
        "original_authority_sha256",
        "profile_sha256",
        "binding_sha256",
        "operation_id",
        "identity",
        "extra",
    ],
)
def test_authority_substitution_fails_before_issuer_or_remote_io(journal, field):
    w = journal
    value = dict(w.journal_authority)
    value[field] = (
        {**value[field], "environment_id": "other"}
        if field == "identity"
        else (w.authority["intent"]["operation_id"] if field == "operation_id" else "f" * 64)
    )
    protected(w.root / "journal-authority.json", canonical_json(value))
    with pytest.raises(owner.InstallationJournalError):
        run(w)
    assert not w.calls and not w.store.writes and w.posts == 0


@pytest.mark.parametrize(
    "field",
    [
        "identity",
        "target",
        "pin_sha256",
        "pin_uid",
        "genesis_head",
        "installation",
        "journal_authority_sha256",
    ],
)
def test_complete_witness_cross_field_substitution_refuses_publication(journal, field):
    w = journal
    run(w)
    (w.root / authority_owner.LOCATOR).unlink()
    key, value = next(
        (key, value)
        for key, value in reversed(w.store.writes)
        if "/journal_initializations/" in key
    )
    changed = copy.deepcopy(value)
    if field == "pin_uid":
        changed[field] = "replacement"
    elif field == "genesis_head":
        changed[field]["version_id"] = "replacement-version"
    elif field in ("identity", "target", "installation"):
        changed[field]["extra"] = True
    else:
        changed[field] = "a" * 64
    w.store.versions[key, w.store.latest[key]] = canonical_json(
        changed
    )  # Declared corruption fault.
    with pytest.raises(owner.InstallationJournalError):
        replay(w)
    assert not (w.root / authority_owner.LOCATOR).exists() and w.posts == 1


def test_replaced_pin_uid_after_complete_never_adopted(journal):
    w = journal
    run(w)
    (w.root / authority_owner.LOCATOR).unlink()
    w.pin_uid = "replacement"
    with pytest.raises(owner.InstallationJournalError):
        replay(w)
    assert not (w.root / authority_owner.LOCATOR).exists() and w.posts == 1


def test_missing_original_genesis_version_refuses_latest_matching_body(journal):
    w = journal
    locator = run(w)
    (w.root / authority_owner.LOCATOR).unlink()
    w.store.fail_version = locator.values()["genesis_head"]["version_id"]
    with pytest.raises(owner.InstallationJournalError):
        replay(w)
    assert not (w.root / authority_owner.LOCATOR).exists()


def test_partial_existing_locator_is_never_overwritten_or_used_to_initialize(journal):
    w = journal
    path = protected(w.root / authority_owner.LOCATOR, b'{"format":')
    with pytest.raises(owner.InstallationJournalError):
        run(w)
    assert path.read_bytes() == b'{"format":' and not w.calls and w.posts == 0


def test_stale_prepared_etag_cannot_grant_second_dispatch(journal):
    w = journal
    session = owner._Initialization(
        w.originals,
        w.kwargs["runtime"],
        w.kwargs["witness"],
        w.kwargs["private_directory"],
        w.kwargs["cancel_event"],
        monotonic() + 60,
    )
    session.target = SimpleNamespace(expires_at=datetime.now(UTC) + timedelta(seconds=55))
    record = session.record
    first = record.prepare()
    assert record.transition(first, "pin_dispatched").phase == "pin_dispatched"
    w.store.stale = first.version_id
    stale = record.read()
    assert stale == first
    with pytest.raises(IntentError):
        record.transition(stale, "pin_dispatched")
    assert [row["phase"] for row in witness_rows(w)] == ["prepared", "pin_dispatched"]


def test_two_atomic_cas_contenders_have_only_one_fresh_dispatch_permit(journal):
    w = journal
    session = owner._Initialization(
        w.originals,
        w.kwargs["runtime"],
        w.kwargs["witness"],
        w.kwargs["private_directory"],
        w.kwargs["cancel_event"],
        monotonic() + 60,
    )
    session.target = SimpleNamespace(expires_at=datetime.now(UTC) + timedelta(seconds=55))
    prepared = session.record.prepare()
    barrier = threading.Barrier(2)
    results = []

    def contender():
        barrier.wait(timeout=2)
        try:
            results.append(session.record.transition(prepared, "pin_dispatched"))
        except IntentError:
            results.append(None)

    threads = [threading.Thread(target=contender) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5)
        assert not thread.is_alive()
    assert len(results) == 2
    assert results.count(None) == 1
    assert sum(result is not None for result in results) == 1
    assert len(w.store.writes) == 2


@pytest.mark.parametrize("outer_cancel", [False, True])
def test_nested_target_cleanup_owner_survives_outer_failure_and_cancellation(
    journal, monkeypatch, outer_cancel
):
    from ai_support.deployment_control.installation_target import InstallationTargetCleanupPending

    class TargetOwner:
        quiet = False

        async def close(self):
            return self.quiet

    class OuterOwner:
        calls = 0
        quiet = False

        async def close(self):
            self.calls += 1
            if self.calls == 1:
                if outer_cancel:
                    self.quiet = True
                    raise asyncio.CancelledError
                return False
            return True

    target, outer = TargetOwner(), OuterOwner()

    async def fail(session):
        session.owners.client = outer
        raise InstallationTargetCleanupPending(target)

    monkeypatch.setattr(owner._Initialization, "run", fail)

    async def exercise():
        try:
            await owner.initialize_installation_journal(**journal.kwargs)
        except custody_owner.InstallationJournalCleanupPending as error:
            assert not await error.owner.close(), "lost nested target cleanup owner"
            target.quiet = True
            assert await error.owner.close()
        else:
            pytest.fail("cleanup owner not retained")

    asyncio.run(exercise())


@pytest.mark.parametrize("phase", ["pin_dispatched", "genesis_dispatched"])
@pytest.mark.parametrize("cutoff", ["cancel", "expiry", "deadline"])
def test_cutoff_after_fresh_cas_prevents_actual_effect_dispatch(
    journal, monkeypatch, phase, cutoff
):
    w = journal
    original_transition = owner._Initialization.transition

    def transition(session, current, next_phase, **kwargs):
        result = original_transition(session, current, next_phase, **kwargs)
        if next_phase == phase:
            if cutoff == "cancel":
                session.cancel.set()
            elif cutoff == "expiry":
                session.target = dataclasses.replace(
                    session.target, expires_at=datetime.now(UTC) - timedelta(seconds=1)
                )
            else:
                session.end = monotonic() - 1
        return result

    monkeypatch.setattr(owner._Initialization, "transition", transition)
    with pytest.raises(owner.InstallationJournalError):
        run(w)
    assert w.posts == (0 if phase == "pin_dispatched" else 1)
    assert not any(
        value.get("format") == "aep.local-journal-head.v1" for _, value in w.store.writes
    )
    assert witness_rows(w)[-1]["phase"] == phase
    assert not (w.root / authority_owner.LOCATOR).exists()


def test_post_request_hook_rechecks_cancellation_after_token_read(journal, monkeypatch):
    from ai_support.local_operators import custody

    w = journal
    read = custody._service_account_token

    def token(path):
        result = read(path)
        if witness_rows(w) and witness_rows(w)[-1]["phase"] == "pin_dispatched":
            w.kwargs["cancel_event"].set()
        return result

    monkeypatch.setattr(custody, "_service_account_token", token)
    with pytest.raises(owner.InstallationJournalError):
        run(w)
    assert w.posts == 0 and witness_rows(w)[-1]["phase"] == "pin_dispatched"


@pytest.mark.parametrize("phase", ["pin_dispatched", "genesis_dispatched"])
def test_original_file_change_after_cas_withholds_actual_dispatch(journal, monkeypatch, phase):
    w = journal
    transition = owner._Initialization.transition

    def changed(session, current, next_phase, **kwargs):
        result = transition(session, current, next_phase, **kwargs)
        if next_phase == phase:
            protected(w.root / "journal-authority.json", b"{}")
        return result

    monkeypatch.setattr(owner._Initialization, "transition", changed)
    with pytest.raises(owner.InstallationJournalError):
        run(w)
    assert w.posts == (0 if phase == "pin_dispatched" else 1)
    assert not any(
        value.get("format") == "aep.local-journal-head.v1" for _, value in w.store.writes
    )


def test_cancellation_after_acknowledged_post_is_unresolved_not_adopted(journal):
    w = journal
    w.post_fault = lambda _: w.kwargs["cancel_event"].set()
    with pytest.raises(owner.InstallationJournalError):
        run(w)
    assert w.posts == 1 and witness_rows(w)[-1]["phase"] == "pin_dispatched"
    w.kwargs["cancel_event"] = threading.Event()
    w.post_fault = None
    with pytest.raises(owner.InstallationJournalError):
        replay(w)
    assert w.posts == 1


def test_actual_http_client_failed_close_stays_uncertain_and_withholds_locator(
    journal, monkeypatch
):
    w = journal
    http = custody_owner._Owners.http
    closes = []

    def failing_http(owners, *args):
        result = http(owners, *args)
        original_exit = owners.resolver._client.__aexit__

        async def failed(*args):
            closes.append(True)
            await original_exit(*args)
            raise RuntimeError("private-cleanup-detail")

        owners.resolver._client.__aexit__ = failed
        return result

    monkeypatch.setattr(custody_owner._Owners, "http", failing_http)
    with pytest.raises(custody_owner.InstallationJournalCleanupPending) as error:
        run(w)
    assert witness_rows(w)[-1]["phase"] == "complete"
    assert not (w.root / authority_owner.LOCATOR).exists()
    assert not asyncio.run(error.value.owner.close())
    assert closes == [True] and error.value.owner.client.client is w.clients[0]
    assert str(error.value) == "installation_journal_cleanup_unconfirmed"


def test_repeated_cancellation_joins_actual_client_cleanup_without_publication(
    journal, monkeypatch
):
    w = journal
    http = custody_owner._Owners.http

    async def exercise():
        entered, release = asyncio.Event(), asyncio.Event()
        owners_seen = []

        def held_http(owners, *args):
            result = http(owners, *args)
            owners_seen.append(owners)
            original_exit = owners.resolver._client.__aexit__

            async def held(*args):
                entered.set()
                await release.wait()
                await original_exit(*args)

            owners.resolver._client.__aexit__ = held
            return result

        monkeypatch.setattr(custody_owner._Owners, "http", held_http)
        task = asyncio.create_task(owner.initialize_installation_journal(**w.kwargs))
        await asyncio.wait_for(entered.wait(), 5)
        task.cancel()
        await asyncio.sleep(0)
        task.cancel()
        await asyncio.sleep(0)
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert await owners_seen[0].close()
        assert owners_seen[0].client.task.done()

    asyncio.run(exercise())
    assert not (w.root / authority_owner.LOCATOR).exists()
    assert all(client.is_closed for client in w.clients)


def test_final_cleanup_expiry_withholds_locator(journal, monkeypatch):
    w = journal
    run_session = owner._Initialization.run

    async def expires(session):
        locator = await run_session(session)
        session.target = dataclasses.replace(
            session.target, expires_at=datetime.now(UTC) - timedelta(seconds=1)
        )
        return locator

    monkeypatch.setattr(owner._Initialization, "run", expires)
    with pytest.raises(owner.InstallationJournalError):
        run(w)
    assert (
        witness_rows(w)[-1]["phase"] == "complete"
        and not (w.root / authority_owner.LOCATOR).exists()
    )


def test_locator_publication_fsync_ambiguity_retains_exact_file_and_can_reestablish_durability(
    journal, monkeypatch
):
    import os

    w = journal
    locator = run(w)
    path = w.root / authority_owner.LOCATOR
    path.unlink()
    fsync = os.fsync
    calls = []

    def failed(fd):
        calls.append(fd)
        raise OSError("unit-fsync-fault")

    monkeypatch.setattr(authority_owner.os, "fsync", failed)
    with pytest.raises(LocalOperatorError):
        authority_owner._publish(w.originals, locator.values())
    assert path.read_bytes() == locator.raw and calls
    monkeypatch.setattr(authority_owner.os, "fsync", fsync)
    assert authority_owner._publish(w.originals, locator.values()) == locator.raw
    protected(path, b"partial")
    with pytest.raises(IntentError):
        authority_owner._publish(w.originals, locator.values())
    assert path.read_bytes() == b"partial"


def test_exclusive_locator_publication_race_never_replaces_a_conflicting_file(journal, monkeypatch):
    import os

    w = journal
    locator = run(w)
    path = w.root / authority_owner.LOCATOR
    path.unlink()
    original_open = os.open

    def raced(name, flags, *args, **kwargs):
        if name == authority_owner.LOCATOR and flags & os.O_EXCL:
            protected(path, b"conflicting-writer")
        return original_open(name, flags, *args, **kwargs)

    monkeypatch.setattr(authority_owner.os, "open", raced)
    with pytest.raises(IntentError):
        authority_owner._publish(w.originals, locator.values())
    assert path.read_bytes() == b"conflicting-writer"


def test_canonical_profile_projection_preserves_original_payload(journal):
    w = journal
    payload = w.kwargs["original_inputs"].raw_payload
    before = strict_json(payload)
    projected = _profile_projection(payload, "a" * 64, "b" * 64)
    assert projected["spec"].pop("configuration_digest") == "a" * 64
    assert projected["spec"].pop("release_manifest_digest") == "b" * 64
    assert projected == before and strict_json(payload) == before
