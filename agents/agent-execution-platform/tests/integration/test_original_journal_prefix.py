"""Genuine published/frozen prefixes and declared read-only transport faults.

Run --assert=plain. Original producer transitions precede the verification trial;
protected snapshots remain in memory and cleanup is checked before fallback.
"""

from __future__ import annotations

import asyncio
import base64
import json
import secrets
import threading
import time
from contextlib import asynccontextmanager, suppress
from dataclasses import replace
from pathlib import Path

import pytest
from tests.fixtures.installation_target import protected
from tests.fixtures.installation_witness import Reply
from tests.integration.test_original_journal_observation import snapshot
from tests.integration.test_original_local_operators import arguments, manifest
from tests.integration.test_original_migration_journal import child_returns as child_returns
from tests.integration.test_original_migration_journal import (
    current_package_resources as current_package_resources,
)
from tests.integration.test_original_migration_journal import invoke as migrate
from tests.integration.test_original_migration_journal import objects as objects
from tests.integration.test_original_migration_journal import package_resources as package_resources
from tests.integration.test_original_migration_journal import prepared, verify_frozen_head
from tests.integration.test_original_migration_journal import trial as trial
from tests.integration.test_original_migration_journal import verifier as verifier
from tests.integration.test_original_runtime_journal import assert_quiet
from tests.integration.test_original_runtime_journal import invoke as publish

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import runtime_journal as operation
from ai_support.local_operators.__main__ import main
from ai_support.local_operators.inputs import LocalOperatorError
from ai_support.local_operators.journal import digest

pytestmark = pytest.mark.local_network


def exact(trial, reference):
    peer = trial.journal.witness_peer
    response = peer.observer.get_object(
        Bucket=peer.binding.bucket, Key=reference["key"], VersionId=reference["version_id"]
    )
    try:
        raw = response["Body"].read()
    finally:
        response["Body"].close()
    assert response["VersionId"] == reference["version_id"]
    assert len(raw) == reference["bytes"] and digest(raw) == reference["sha256"]
    return strict_json(raw)


def frozen(trial, child_returns, count=3):
    root = prepared(trial, enrollment=True)
    receipts = []
    for sequence in range(1, count + 1):
        result = publish(trial, root, child_returns)
        assert result.state == "verified" and result.local_quiescent
        receipt = strict_json(result.receipt)
        assert receipt["sequence"] == sequence
        entry = exact(trial, receipt["entry"])
        assert entry["sequence"] == sequence and entry["event_sha256"] == receipt["event_sha256"]
        assert entry["previous_entry"] == (receipts[-1]["entry"] if receipts else None)
        assert entry["previous_sha256"] == (receipts[-1]["event_sha256"] if receipts else "0" * 64)
        assert entry["event_sha256"] == digest(
            canonical_json([entry["previous_sha256"], entry["record"]])
        )
        receipts.append(receipt)
    prior = (
        receipts[-1]["observed_head"] if receipts else migrate(trial, root, child_returns).record()
    )
    result = migrate(trial, root, child_returns, "freeze_published", prior, "prefix-verification")
    observed = result.observed_head.record()
    verify_frozen_head(trial, observed)
    assert observed["head"]["sequence"] == count and observed["head"]["phase"] == "frozen"
    rows = trial.database.observe(
        "SELECT sequence,event_sha256,external_acknowledgment FROM aep.local_outbox ORDER BY sequence"
    )
    assert len(rows) > count
    assert rows[:count] == [(r["sequence"], r["event_sha256"], "verified") for r in receipts]
    assert all(row[2] == "pending" for row in rows[count:])
    # Custodian retirement is outside the verification trial and performs no
    # product journal/SQL transition. The runtime cannot fall back to this login.
    (root / "database-password").unlink()
    return root, observed, receipts


def verify(trial, root, child_returns, *, max_entries=3, max_bytes=65536):
    values, start = arguments(trial, root), child_returns.mark()

    async def run():
        owner = None
        try:
            try:
                async with operation.original_journal_observation(**values) as service:
                    owner = service._owner
                    result = await service.verify_frozen_prefix(
                        max_entries=max_entries, max_bytes=max_bytes
                    )
                    with pytest.raises(LocalOperatorError):
                        await service.verify_frozen_prefix(
                            max_entries=max_entries, max_bytes=max_bytes
                        )
            finally:
                if owner is not None:
                    assert_quiet(owner, values)
                child_returns(start)
            return strict_json(result)
        finally:
            if owner is not None:
                assert await owner.close()
            assert values["witness"].close()

    return asyncio.run(run())


@pytest.mark.parametrize("count", [0, 3])
def test_actual_cli_verifies_frozen_prefix_without_claiming_pending_source_tail(
    trial, child_returns, monkeypatch, capsys, record_property, count
):
    root, observed, receipts = frozen(trial, child_returns, count)
    record_property("journal_prefix_product_origin", str(Path(operation.__file__).resolve()))
    actual, owners = operation.original_journal_observation, []

    @asynccontextmanager
    async def checked(**values):
        start = child_returns.mark()
        try:
            async with actual(**values) as service:
                owners.append(service._owner)
                yield service
        finally:
            assert owners
            assert_quiet(owners[-1], values)
            child_returns(start)

    monkeypatch.setattr(operation, "original_journal_observation", checked)
    input_file, directory = manifest(trial, root)
    inputs = strict_json(input_file.read_bytes())
    inputs["format"] = "aep.original-local-journal-observation-inputs.v1"
    protected(input_file, canonical_json(inputs))
    size = sum(receipt["entry"]["bytes"] for receipt in receipts)
    command = {"max_entries": count, "max_bytes": max(1, size)}
    command_file = directory / "command.json"
    protected(command_file, canonical_json(command))
    before = snapshot(trial, root)
    assert (
        main(
            [
                "journal-verify-prefix",
                "--installation-inputs-file",
                str(input_file),
                "--command-file",
                str(command_file),
            ]
        )
        == 0
    )
    printed = capsys.readouterr()
    assert not printed.err
    result = json.loads(printed.out)
    assert result == {
        "format": "aep.local-journal-frozen-prefix.v1",
        "observed_head": observed,
        "genesis_head": strict_json((root / "journal-installation.json").read_bytes())[
            "genesis_head"
        ],
        "verified_entries": count,
        "verified_entry_bytes": size,
        "limits": command,
        "source_history_complete": False,
        "recovery_authorized": False,
    }
    assert snapshot(trial, root) == before
    assert len(owners) == 1


@pytest.mark.parametrize("fault", ["missing", "corrupt"])
def test_older_exact_version_fault_withholds_complete_prefix(trial, child_returns, fault):
    root, observed, receipts = frozen(trial, child_returns)
    first, peer, hits = receipts[0]["entry"], trial.journal.witness_peer, []
    before = snapshot(trial, root)

    def change(request, reply):
        if request.method == "GET" and request.key == first["key"]:
            assert request.version_id == first["version_id"] and reply.status == 200
            hits.append(request)
            if fault == "missing":
                return Reply(404, (("Content-Length", "0"),), b"")
            return replace(reply, raw=b"x" + reply.raw[1:])
        return None

    peer.after_response = change
    try:
        with pytest.raises(ValueError):
            verify(trial, root, child_returns)
    finally:
        peer.after_response = None
    assert len(hits) == 1
    verify_frozen_head(trial, observed)
    assert snapshot(trial, root) == before


@pytest.mark.parametrize("bound", ["entries", "bytes"])
def test_traversal_stops_before_an_unadmitted_entry(trial, child_returns, bound):
    root, _, receipts = frozen(trial, child_returns)
    peer, before, gets = trial.journal.witness_peer, snapshot(trial, root), []

    def observe(request, reply):
        if request.method == "GET" and "/entries/" in request.key:
            gets.append((request.key, request.version_id))
        return None

    peer.after_response = observe
    limits = (
        {"max_entries": 2, "max_bytes": 65536}
        if bound == "entries"
        else {
            "max_entries": 3,
            "max_bytes": sum(row["entry"]["bytes"] for row in receipts) - 1,
        }
    )
    try:
        with pytest.raises(ValueError):
            verify(trial, root, child_returns, **limits)
    finally:
        peer.after_response = None
    expected = (
        []
        if bound == "entries"
        else [(row["entry"]["key"], row["entry"]["version_id"]) for row in reversed(receipts[1:])]
    )
    assert gets == expected
    assert snapshot(trial, root) == before


@pytest.mark.parametrize("fault", ["namespace", "storage-material"])
def test_original_drift_after_oldest_get_withholds_prefix(trial, child_returns, fault):
    root, _, receipts = frozen(trial, child_returns)
    journal, first, changed = trial.journal, receipts[0]["entry"], []
    before = snapshot(trial, root)

    def drift(request, reply):
        if (
            not changed
            and request.method == "GET"
            and reply.status == 200
            and request.key == first["key"]
            and request.version_id == first["version_id"]
        ):
            changed.append(True)
            if fault == "namespace":
                journal.target.objects["/api/v1/namespaces/" + journal.target.runtime.namespace][
                    "metadata"
                ]["uid"] = "declared-prefix-namespace-drift"
            else:
                ref = journal.binding.values()["credential_secret_ref"]
                path = journal.target.secrets[ref["secret_name"]]
                secret = strict_json(path.read_bytes())
                credential = strict_json(base64.b64decode(secret["data"][ref["key"]]))
                credential["secret_access_key"] = secrets.token_urlsafe(32)
                secret["data"][ref["key"]] = base64.b64encode(canonical_json(credential)).decode()
                protected(path, canonical_json(secret))
        return None

    journal.witness_peer.after_response = drift
    try:
        with pytest.raises(ValueError):
            verify(trial, root, child_returns)
    finally:
        journal.witness_peer.after_response = None
    assert changed == [True]
    assert snapshot(trial, root) == before


def test_actual_oldest_sdk_get_cancellation_joins_before_return(trial, child_returns):
    root, _, receipts = frozen(trial, child_returns)
    journal, first, values = trial.journal, receipts[0]["entry"], arguments(trial, root)
    start, before = child_returns.mark(), snapshot(trial, root)
    entered, release = threading.Event(), threading.Event()

    def hold(request, reply):
        if (
            request.method == "GET"
            and reply.status == 200
            and request.key == first["key"]
            and request.version_id == first["version_id"]
        ):
            entered.set()
            assert release.wait(10)
        return None

    journal.witness_peer.after_response = hold

    async def run():
        holder = {}

        async def action():
            async with operation.original_journal_observation(**values) as service:
                holder["owner"] = service._owner
                return await service.verify_frozen_prefix(max_entries=3, max_bytes=65536)

        task = asyncio.create_task(action())
        try:
            end = time.monotonic() + 240
            while not entered.is_set():
                assert not task.done() and time.monotonic() < end
                await asyncio.sleep(0.025)
            owner = holder["owner"]
            task.cancel()
            await asyncio.sleep(0.1)
            assert not task.done() and owner._workers and owner.stop.is_set()
            release.set()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(asyncio.shield(task), 20)
            assert_quiet(owner, values)
            child_returns(start)
        finally:
            release.set()
            if not task.done():
                task.cancel()
                with suppress(BaseException):
                    await task
            if "owner" in holder:
                assert await holder["owner"].close()
            assert values["witness"].close()

    try:
        asyncio.run(run())
    finally:
        journal.witness_peer.after_response = None
    assert entered.is_set()
    assert snapshot(trial, root) == before
