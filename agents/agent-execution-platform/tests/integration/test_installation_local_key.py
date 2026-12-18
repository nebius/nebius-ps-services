"""Actual original producer and TLS key reads. Run with --assert=plain."""

from __future__ import annotations

import asyncio
import base64
import copy
import hashlib
import hmac
import json
import pickle
import secrets
import threading
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import monotonic

import pytest
from tests.fixtures.installation_target import protected, wait_event
from tests.integration.test_installation_issuer import run as issue
from tests.integration.test_installation_journal import (
    current_package_resources as current_package_resources,
)
from tests.integration.test_installation_journal import objects as objects
from tests.integration.test_installation_journal import package_resources as package_resources
from tests.integration.test_installation_journal import trial as trial
from tests.integration.test_installation_journal import verifier as verifier

from ai_support.contracts import canonical_json
from ai_support.deployment_control import installation_local_key as owner
from ai_support.deployment_control.installation_local_key_custody import LocalKeyOwners

pytestmark = pytest.mark.local_network


def provision(trial):
    root = trial.provision()
    raw = secrets.token_bytes(32)
    ref = json.loads(trial.profile)["spec"]["human_access"]["local_binding_key_ref"]
    uid = trial.target.store_secret(ref["secret_name"], ref["key"], raw)
    binding = {
        "format": "aep.original-local-key-authority.v1",
        "original_authority_sha256": hashlib.sha256(
            (root / "original-authority.json").read_bytes()
        ).hexdigest(),
        "profile_sha256": hashlib.sha256(trial.profile).hexdigest(),
        "secret_ref": ref,
        "secret_uid": uid,
    }
    protected(root / "local-key-authority.json", canonical_json(binding))
    # The product alone creates original reservation state and dispatch evidence.
    result = issue(trial, root)
    trial.observed(root, result)
    return root, raw, ref


def snapshot(trial, root):
    return {
        "protected": {p.name: (p.read_bytes(), p.stat().st_mode) for p in root.iterdir()},
        "secrets": {name: path.read_bytes() for name, path in trial.target.secrets.items()},
        "head": trial.git.head(),
        "pushes": trial.git.pushes,
        "reservation": trial.witness_peer.versions(trial.key),
        "journal": trial.journal_versions(),
        "journal_head": trial.head_versions(),
        "posts": copy.deepcopy(trial.pin_posts()),
        "puts": [r for r, _ in trial.witness_peer.events if r.method == "PUT"],
    }


def arguments(trial, root, record_property):
    record_property("original_local_key_product_origin", str(Path(owner.__file__).resolve()))
    return {**trial.arguments(root), "expires_at": datetime.now(UTC) + timedelta(seconds=120)}


def run(arguments, operation):
    async def execute():
        try:
            async with asyncio.timeout(150):
                async with owner.borrow_original_local_key(**arguments) as key:
                    return await operation(key)
        finally:
            # Recovery follows product assertions, never proves cleanup at return.
            assert arguments["witness"].close()

    return asyncio.run(execute())


async def bind_once(key):
    key.bind("nonce", "test-value")


def test_genuine_original_key_read_refresh_domain_and_cleanup(trial, record_property):
    root, raw, _ = provision(trial)
    before = snapshot(trial, root)
    args = arguments(trial, root, record_property)

    async def execute():
        key = None
        try:
            async with asyncio.timeout(150):
                async with owner.borrow_original_local_key(**args) as key:
                    expected = hmac.new(
                        raw,
                        canonical_json(["aep.local.v1", *key.scope, "nonce", "test-value"]),
                        hashlib.sha256,
                    ).hexdigest()
                    assert key.bind("nonce", "test-value") == expected
                    assert repr(key) == "<OriginalLocalKey redacted>"
                    with pytest.raises(TypeError):
                        pickle.dumps(key)
                    end = key._owner.end
                    await key.refresh()
                    assert key._owner.end == end
                    assert key.bind("nonce", "test-value") == expected
                # This oracle precedes fixture close and asyncio.run shutdown.
                session = key._owner
                assert key._raw is None and session.closed
                assert session.owners.resolver._closed
                assert session.owners.resolver._client.is_closed
                task = session.owners.client.task
                assert task.done() and not task.cancelled() and task.exception() is None
                assert not session.lock.locked()
                assert not args["witness"]._active and not args["witness"]._lock.locked()
                with pytest.raises(owner.OriginalLocalKeyError):
                    key.bind("nonce", "test-value")
                assert snapshot(trial, root) == before
        finally:
            if key is not None:
                assert await key._owner.owners.close()
            assert args["witness"].close()

    asyncio.run(execute())


@pytest.mark.parametrize(
    "fault",
    [
        "missing_binding",
        "binding_uid",
        "binding_ref",
        "profile_digest",
        "namespace_uid",
        "missing_secret",
        "secret_uid",
        "mutable",
        "deleting",
        "extra_key",
        "short",
        "oversize",
    ],
)
def test_original_key_conflicts_are_rejected_without_mutation(trial, record_property, fault):
    root, _, ref = provision(trial)
    path = root / "local-key-authority.json"
    if fault == "missing_binding":
        path.unlink()
    elif fault.startswith("binding_") or fault == "profile_digest":
        value = json.loads(path.read_bytes())
        if fault == "binding_uid":
            value["secret_uid"] = str(uuid.uuid4())
        if fault == "binding_ref":
            value["secret_ref"]["secret_name"] = "other"
        if fault == "profile_digest":
            value["profile_sha256"] = "0" * 64
        protected(path, canonical_json(value))
    elif fault == "namespace_uid":
        target = "/api/v1/namespaces/" + trial.target.runtime.namespace
        trial.target.objects[target]["metadata"]["uid"] = str(uuid.uuid4())
    elif fault == "missing_secret":
        trial.target.secrets.pop(ref["secret_name"]).unlink()
    else:
        value = trial.target.secret(ref["secret_name"])
        if fault == "secret_uid":
            value["metadata"]["uid"] = str(uuid.uuid4())
        if fault == "mutable":
            value["immutable"] = False
        if fault == "deleting":
            value["metadata"]["deletionTimestamp"] = "2026-12-07T00:00:00Z"
        if fault == "extra_key":
            value["data"]["extra"] = "AA=="
        if fault in ("short", "oversize"):
            value["data"][ref["key"]] = base64.b64encode(
                secrets.token_bytes(31 if fault == "short" else 16385)
            ).decode()
        trial.target.persist_secret(ref["secret_name"], value)
    before = snapshot(trial, root)
    with pytest.raises(owner.OriginalLocalKeyError):
        run(arguments(trial, root, record_property), bind_once)
    assert snapshot(trial, root) == before


def test_refresh_cannot_publish_usable_key_before_exact_secret_check(trial, record_property):
    root, _, ref = provision(trial)
    entered, release = threading.Event(), threading.Event()

    async def scenario(key):
        def hold(method, name, status, value):
            if method == "GET" and name == ref["secret_name"]:
                entered.set()
                assert release.wait(5)
                value["metadata"]["uid"] = str(uuid.uuid4())
                return status, value
            return None

        trial.target.after_secret = hold
        pending = asyncio.create_task(key.refresh())
        try:
            await wait_event(entered, seconds=15)
            with pytest.raises(owner.OriginalLocalKeyError):
                key.bind("nonce", "test-value")
            release.set()
            with pytest.raises(owner.OriginalLocalKeyError):
                await pending
            assert key._raw is None
        finally:
            release.set()
            await asyncio.gather(pending, return_exceptions=True)

    run(arguments(trial, root, record_property), scenario)


def test_refresh_rejects_same_uid_changed_key_without_new_binding(trial, record_property):
    root, _, ref = provision(trial)

    async def scenario(key):
        value = trial.target.secret(ref["secret_name"])
        value["data"][ref["key"]] = base64.b64encode(secrets.token_bytes(32)).decode()
        # Deliberately impossible immutable-object server fault: compare actual
        # bytes too, without treating this fixture mutation as product behavior.
        trial.target.persist_secret(ref["secret_name"], value)
        before = snapshot(trial, root)
        with pytest.raises(owner.OriginalLocalKeyError):
            await key.refresh()
        assert key._raw is None
        assert snapshot(trial, root) == before

    run(arguments(trial, root, record_property), scenario)


def test_exit_preserves_an_independently_acquired_witness_owner(trial, record_property):
    root, _, _ = provision(trial)
    args = arguments(trial, root, record_property)

    async def execute():
        witness = args["witness"]
        try:
            async with asyncio.timeout(150):
                async with owner.borrow_original_local_key(**args) as key:
                    key.bind("nonce", "test-value")
                    # A distinct caller now acquires the actual released witness.
                    witness._acquire()
                assert witness._active and witness._lock.locked()
        finally:
            assert witness.close()

    asyncio.run(execute())


@pytest.mark.parametrize("fault", ["cancel", "wall", "monotonic", "authority"])
def test_final_custody_gate_runs_after_actual_cleanup(trial, record_property, monkeypatch, fault):
    root, _, _ = provision(trial)
    args = arguments(trial, root, record_property)
    actual = LocalKeyOwners.close
    sessions = []

    async def close(self):
        result = await actual(self)
        if self.client is not None:
            if fault == "cancel":
                args["cancel_event"].set()
            if fault == "wall":
                sessions[0].expires = datetime.now(UTC) - timedelta(seconds=1)
            if fault == "monotonic":
                sessions[0].end = monotonic() - 1
            if fault == "authority":
                protected(root / "local-key-authority.json", b"{}")
        return result

    monkeypatch.setattr(LocalKeyOwners, "close", close)

    async def action(key):
        sessions.append(key._owner)
        key.bind("nonce", "test-value")

    with pytest.raises(owner.OriginalLocalKeyError):
        run(args, action)
    assert sessions and sessions[0].key._raw is None


def test_uncertain_http_cleanup_retains_the_actual_owner(trial, record_property, monkeypatch):
    root, _, _ = provision(trial)
    args = arguments(trial, root, record_property)
    actual = LocalKeyOwners.close

    async def unconfirmed(self):
        assert await actual(self)
        return False

    monkeypatch.setattr(LocalKeyOwners, "close", unconfirmed)
    with pytest.raises(owner.OriginalLocalKeyCleanupPending) as pending:
        run(args, bind_once)
    held = pending.value.owner
    assert type(held) is LocalKeyOwners and held.client is not None
    assert held.client.task.done() and held.resolver._client.is_closed
    assert asyncio.run(actual(held))


def test_expired_key_exit_preserves_consumer_cleanup_owner(trial, record_property):
    from ai_support.deployment_control.installation_database_custody import (
        InstallationDatabaseCleanupPending,
    )

    root, _, _ = provision(trial)
    args = arguments(trial, root, record_property)
    consumer_owner, sessions = object(), []
    original_error = InstallationDatabaseCleanupPending(consumer_owner)

    async def action(key):
        sessions.append(key._owner)
        # Declared local deadline cutoff after actual authenticated admission.
        # The consumer error is already a denial, not a successful observation.
        key._owner.end = monotonic() - 1
        raise original_error

    with pytest.raises(InstallationDatabaseCleanupPending) as pending:
        run(args, action)
    assert pending.value is original_error and pending.value.owner is consumer_owner
    assert sessions[0].closed and sessions[0].key._raw is None
    assert sessions[0].owners.resolver._client.is_closed


def test_cancel_during_actual_secret_read_joins_client_before_return(
    trial, record_property, monkeypatch
):
    root, _, ref = provision(trial)
    args = arguments(trial, root, record_property)
    entered, release = threading.Event(), threading.Event()
    sessions = []
    actual = owner._KeySession.__init__

    def initialize(self, *values, **keywords):
        actual(self, *values, **keywords)
        sessions.append(self)

    def hold(method, name, status, value):
        if method == "GET" and name == ref["secret_name"]:
            entered.set()
            assert release.wait(5)
            return False
        return None

    monkeypatch.setattr(owner._KeySession, "__init__", initialize)
    trial.target.after_secret = hold

    async def execute():
        async def borrow():
            async with owner.borrow_original_local_key(**args):
                raise AssertionError("Cancelled key read unexpectedly yielded material")

        pending = asyncio.create_task(borrow())
        try:
            await wait_event(entered, seconds=90)
            pending.cancel()
            with pytest.raises(asyncio.CancelledError):
                await pending
            assert len(sessions) == 1
            session = sessions[0]
            assert session.closed and session.key is None
            assert session.owners.resolver._client.is_closed
            task = session.owners.client.task
            assert task.done() and not task.cancelled() and task.exception() is None
        finally:
            release.set()
            await asyncio.gather(pending, return_exceptions=True)
            if sessions:
                assert await sessions[0].owners.close()
            assert args["witness"].close()

    asyncio.run(execute())
