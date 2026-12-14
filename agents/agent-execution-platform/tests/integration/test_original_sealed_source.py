"""Original enrollment/seal/drain/freeze followed by strictly read-only joins.

Custodian inputs are explicit prerequisites. Faults are declared negative trials;
no fixture pre-satisfies a product seal, publication, freeze or verification step.
Run --assert=plain; snapshots stay in memory and return checks precede fallback.
"""

import asyncio
import copy
import json
import time
from contextlib import asynccontextmanager, suppress
from pathlib import Path

import psycopg
import pytest
from psycopg.types.json import Jsonb
from tests.fixtures.installation_target import protected
from tests.integration.test_original_journal_observation import snapshot
from tests.integration.test_original_journal_prefix import exact
from tests.integration.test_original_local_operators import (
    arguments,
    confirm_native,
    manifest,
    prepare_native,
    provision,
)
from tests.integration.test_original_migration_journal import child_returns as child_returns
from tests.integration.test_original_migration_journal import (
    current_package_resources as current_package_resources,
)
from tests.integration.test_original_migration_journal import invoke as migrate
from tests.integration.test_original_migration_journal import objects as objects
from tests.integration.test_original_migration_journal import package_resources as package_resources
from tests.integration.test_original_migration_journal import trial as trial
from tests.integration.test_original_migration_journal import verifier as verifier
from tests.integration.test_original_migration_journal import verify_frozen_head
from tests.integration.test_original_mutation_seal import invoke as seal_original
from tests.integration.test_original_mutation_seal import runtime_custody
from tests.integration.test_original_runtime_journal import assert_quiet
from tests.integration.test_original_runtime_journal import invoke as publish

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import runtime_journal as operation
from ai_support.local_operators.__main__ import main
from ai_support.local_operators.inputs import LocalOperatorError
from ai_support.local_operators.installation import lock_platform
from ai_support.local_operators.journal import digest
from ai_support.local_operators.runtime_journal_io import RuntimeJournalChildOwner

pytestmark = pytest.mark.local_network


def frozen_cut(trial, child_returns, *, enrollment=True, partial=False):
    root = provision(trial)
    if enrollment:
        enrolled = prepare_native(trial, root)
        confirm_native(trial, root, enrolled)
    runtime_custody(trial, root)
    sealed = seal_original(trial, root, child_returns)["seal"]
    source = trial.database.observe(
        "SELECT sequence,event_sha256 FROM aep.local_audit ORDER BY sequence"
    )
    assert len(source) == sealed["sequence"]
    assert (source[-1][1] if source else "0" * 64) == sealed["head_sha256"]
    receipts = []
    selected = source[:1] if partial else source
    for sequence, event_hash in selected:
        result = publish(trial, root, child_returns)
        assert result.state == "verified" and result.local_quiescent
        receipt = strict_json(result.receipt)
        assert receipt["sequence"] == sequence and receipt["event_sha256"] == event_hash
        entry = exact(trial, receipt["entry"])
        assert entry["sequence"] == sequence and entry["event_sha256"] == event_hash
        assert entry["previous_entry"] == (receipts[-1]["entry"] if receipts else None)
        assert entry["event_sha256"] == digest(
            canonical_json([entry["previous_sha256"], entry["record"]])
        )
        receipts.append(receipt)
    prior = (
        receipts[-1]["observed_head"] if receipts else migrate(trial, root, child_returns).record()
    )
    result = migrate(
        trial, root, child_returns, "freeze_published", prior, "sealed-source-verification"
    )
    observed = result.observed_head.record()
    verify_frozen_head(trial, observed)
    assert observed["head"]["sequence"] == len(selected)
    rows = trial.database.observe(
        "SELECT sequence,external_acknowledgment FROM aep.local_outbox ORDER BY sequence"
    )
    assert rows == [(n, "verified" if n <= len(selected) else "pending") for n, _ in source]
    # Custodian retirement outside the verification trial; no fallback login.
    (root / "database-password").unlink()
    return root, sealed, observed, receipts


def verify(trial, root, child_returns):
    values, start = arguments(trial, root), child_returns.mark()

    async def run():
        owner = None
        try:
            try:
                async with operation.original_journal_observation(**values) as service:
                    owner = service._owner
                    result = await service.verify_sealed_source(max_entries=4096, max_bytes=65536)
                    with pytest.raises(LocalOperatorError):
                        await owner.call("reserve", predecessor={})
                    with pytest.raises(LocalOperatorError):
                        await owner.put("unused", b"unused", create=True)
                    with pytest.raises(LocalOperatorError):
                        await service.verify_sealed_source(max_entries=4096, max_bytes=65536)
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


@pytest.mark.parametrize("enrollment", [False, True])
def test_actual_cli_matches_empty_or_complete_sealed_source_without_mutation(
    trial, child_returns, monkeypatch, capsys, record_property, enrollment
):
    root, sealed, observed, receipts = frozen_cut(trial, child_returns, enrollment=enrollment)
    record_property("sealed_source_product_origin", str(Path(operation.__file__).resolve()))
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
    inputs, directory = manifest(trial, root)
    document = strict_json(inputs.read_bytes())
    document["format"] = "aep.original-local-journal-observation-inputs.v1"
    protected(inputs, canonical_json(document))
    size = sum(receipt["entry"]["bytes"] for receipt in receipts)
    command = {"max_entries": sealed["sequence"], "max_bytes": max(1, size)}
    command_file = directory / "command.json"
    protected(command_file, canonical_json(command))
    before = snapshot(trial, root)
    assert (
        main(
            [
                "journal-verify-sealed-source",
                "--installation-inputs-file",
                str(inputs),
                "--command-file",
                str(command_file),
            ]
        )
        == 0
    )
    output = capsys.readouterr()
    assert not output.err
    result = json.loads(output.out)
    assert result == {
        "format": "aep.local-journal-sealed-source.v1",
        "mutation_seal": sealed,
        "observed_head": observed,
        "genesis_head": strict_json((root / "journal-installation.json").read_bytes())[
            "genesis_head"
        ],
        "verified_entries": len(receipts),
        "verified_entry_bytes": size,
        "limits": command,
        "sealed_source_matches_prefix": True,
        "source_history_complete": False,
        "recovery_authorized": False,
    }
    assert snapshot(trial, root) == before and len(owners) == 1


def test_actual_partial_drain_and_old_frozen_head_cannot_match_sealed_cut(trial, child_returns):
    root, sealed, observed, _ = frozen_cut(trial, child_returns, partial=True)
    assert sealed["sequence"] > observed["head"]["sequence"]
    before = snapshot(trial, root)
    with pytest.raises(ValueError):
        verify(trial, root, child_returns)
    assert snapshot(trial, root) == before


@pytest.mark.parametrize("fault", ["pending", "same-bytes-other-version"])
def test_actual_source_join_refuses_incomplete_or_other_version_receipt(
    trial, child_returns, fault
):
    root, _, _, receipts = frozen_cut(trial, child_returns)
    with psycopg.connect(
        trial.database.admin_url, dbname=trial.binding["database_name"]
    ) as connection:
        # Declared negative fixture corruption after product transitions, before
        # verification. This does not qualify privileged restoration resistance.
        connection.execute("SET LOCAL session_replication_role=replica")
        if fault == "pending":
            connection.execute(
                "UPDATE aep.local_journal_operations SET state='pending',receipt=NULL WHERE operation_id='publish-1'"
            )
        else:
            changed = copy.deepcopy(receipts[0])
            changed["entry"]["version_id"] = "same-bytes-other-version"
            changed["observed_head"]["head"]["entry"] = copy.deepcopy(changed["entry"])
            raw = canonical_json(changed["observed_head"]["head"])
            changed["observed_head"]["object_version"].update(sha256=digest(raw), bytes=len(raw))
            connection.execute(
                "UPDATE aep.local_journal_operations SET receipt=%s WHERE operation_id='publish-1'",
                (Jsonb(changed),),
            )
    before = snapshot(trial, root)
    with pytest.raises(ValueError):
        verify(trial, root, child_returns)
    assert snapshot(trial, root) == before


def test_original_drift_after_oldest_get_withholds_sealed_source_result(trial, child_returns):
    root, _, _, receipts = frozen_cut(trial, child_returns)
    first, changed = receipts[0]["entry"], []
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
            trial.journal.target.objects[
                "/api/v1/namespaces/" + trial.journal.target.runtime.namespace
            ]["metadata"]["uid"] = "declared-sealed-source-drift"
        return None

    trial.journal.witness_peer.after_response = drift
    try:
        with pytest.raises(ValueError):
            verify(trial, root, child_returns)
    finally:
        trial.journal.witness_peer.after_response = None
    assert changed == [True] and snapshot(trial, root) == before


def test_actual_sealed_source_sql_wait_cancellation_reaps_before_return(
    trial, child_returns, monkeypatch
):
    root, _, _, _ = frozen_cut(trial, child_returns, enrollment=False)
    values, before, start = arguments(trial, root), snapshot(trial, root), child_returns.mark()
    actual = RuntimeJournalChildOwner.run

    def blocked(owner, payload, action, *args):
        if action != "sealed-source":
            return actual(owner, payload, action, *args)
        with trial.database.connect() as connection:
            lock_platform(connection, trial.journal.scope.key())
            return actual(owner, payload, action, *args)

    monkeypatch.setattr(RuntimeJournalChildOwner, "run", blocked)

    async def run():
        holder = {}

        async def action():
            async with operation.original_journal_observation(**values) as service:
                holder["owner"] = service._owner
                return await service.verify_sealed_source(max_entries=4096, max_bytes=65536)

        task = asyncio.create_task(action())
        try:
            end = time.monotonic() + 240
            while True:
                assert not task.done() and time.monotonic() < end
                waiting = await asyncio.to_thread(
                    trial.database.observe,
                    "SELECT pid FROM pg_stat_activity WHERE application_name='aep-runtime-journal' AND wait_event='advisory'",
                )
                if waiting and "owner" in holder:
                    break
                await asyncio.sleep(0.05)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(asyncio.shield(task), 20)
            assert_quiet(holder["owner"], values)
            child_returns(start)
            assert not trial.database.observe(
                "SELECT pid FROM pg_stat_activity WHERE application_name='aep-runtime-journal'"
            )
        finally:
            if not task.done():
                task.cancel()
                with suppress(BaseException):
                    await task
            if "owner" in holder:
                assert await holder["owner"].close()
            assert values["witness"].close()

    asyncio.run(run())
    assert snapshot(trial, root) == before
