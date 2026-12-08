"""Genuine original observation and unapplied derivation, with return-boundary checks.

The fixture performs product enrollment, sealing, draining and freezing first.
Declared worker blocking/custody drift are negative trials, never success proof.
Run --assert=plain; source rows and credential-bearing snapshots stay in memory.
"""

import asyncio
import json
import threading
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from time import monotonic

import pytest
from tests.fixtures.installation_target import protected
from tests.integration.test_original_journal_observation import snapshot
from tests.integration.test_original_local_operators import arguments, manifest
from tests.integration.test_original_runtime_journal import assert_quiet
from tests.integration.test_original_sealed_source import child_returns as child_returns
from tests.integration.test_original_sealed_source import (
    current_package_resources as current_package_resources,
)
from tests.integration.test_original_sealed_source import frozen_cut
from tests.integration.test_original_sealed_source import objects as objects
from tests.integration.test_original_sealed_source import package_resources as package_resources
from tests.integration.test_original_sealed_source import trial as trial
from tests.integration.test_original_sealed_source import verifier as verifier

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import runtime_journal as operation
from ai_support.local_operators import runtime_journal as facade
from ai_support.local_operators.__main__ import main
from ai_support.local_operators.inputs import LocalOperatorError
from ai_support.local_operators.journal import digest, full_scope

pytestmark = pytest.mark.local_network


@pytest.mark.parametrize("enrollment", [False, True])
def test_actual_cli_derives_exact_original_restrictions_without_applying_them(
    trial, child_returns, monkeypatch, capsys, record_property, enrollment
):
    root, sealed, observed, receipts = frozen_cut(trial, child_returns, enrollment=enrollment)
    record_property("observed_denials_product_origin", str(Path(facade.__file__).resolve()))
    actual, owners, pins = operation.original_journal_observation, [], []

    @asynccontextmanager
    async def checked(**values):
        start = child_returns.mark()
        try:
            async with actual(**values) as service:
                owners.append(service._owner)
                pins.append(digest(service._owner.lineage.originals.journal.pin))
                yield service
                with pytest.raises(LocalOperatorError):
                    await service._owner.call("reserve", predecessor={})
                with pytest.raises(LocalOperatorError):
                    await service._owner.put("unused", b"unused", create=True)
                with pytest.raises(LocalOperatorError):
                    await service.derive_sealed_denials(max_entries=4096, max_bytes=65536)
        finally:
            assert owners
            assert_quiet(owners[-1], values)
            child_returns(start)

    monkeypatch.setattr(operation, "original_journal_observation", checked)
    expected = {"bootstrap_associations": [], "enrollments": [], "operators": []}
    if enrollment:
        rows = trial.database.observe(
            "SELECT e.enrollment_id,e.operator_id,e.bootstrap_id,e.bootstrap_uid,e.last_counter,o.revision "
            "FROM aep.local_enrollments e JOIN aep.local_operators o USING(deployment_id,environment_id,operator_id)"
        )
        assert len(rows) == 1
        enrollment_id, operator_id, bootstrap_id, bootstrap_uid, counter, revision = rows[0]
        assert revision == 2 and counter >= 0
        expected = {
            "bootstrap_associations": [
                {
                    "bootstrap_id": bootstrap_id,
                    "secret_uid": bootstrap_uid,
                    "operator_id": operator_id,
                    "enrollment_id": enrollment_id,
                }
            ],
            "enrollments": [
                {
                    "enrollment_id": enrollment_id,
                    "operator_id": operator_id,
                    "disclosed": True,
                    "abandoned": False,
                    "revoked_predecessor": False,
                    "committed_revision": 2,
                    "totp_counter_floor": counter,
                    "consumed_recovery_slots": [],
                }
            ],
            "operators": [
                {
                    "operator_id": operator_id,
                    "revision_floor": 2,
                    "latest_committed_enrollment": enrollment_id,
                    "disable_revision_floor": None,
                }
            ],
        }
    inputs, directory = manifest(trial, root)
    document = strict_json(inputs.read_bytes())
    document["format"] = "aep.original-local-journal-observation-inputs.v1"
    protected(inputs, canonical_json(document))
    size = sum(receipt["entry"]["bytes"] for receipt in receipts)
    limits = {"max_entries": sealed["sequence"], "max_bytes": max(1, size)}
    command = directory / "command.json"
    protected(command, canonical_json(limits))
    before = snapshot(trial, root)
    assert (
        main(
            [
                "journal-derive-denials",
                "--installation-inputs-file",
                str(inputs),
                "--command-file",
                str(command),
            ]
        )
        == 0
    )
    captured = capsys.readouterr()
    assert not captured.err
    result = json.loads(captured.out)
    assert result == {
        "format": "aep.local-journal-observed-denials.v1",
        "sealed_source": {
            "format": "aep.local-journal-sealed-source.v1",
            "mutation_seal": sealed,
            "observed_head": observed,
            "genesis_head": strict_json((root / "journal-installation.json").read_bytes())[
                "genesis_head"
            ],
            "verified_entries": len(receipts),
            "verified_entry_bytes": size,
            "limits": limits,
            "sealed_source_matches_prefix": True,
            "source_history_complete": False,
            "recovery_authorized": False,
        },
        "denial_projection": {
            "format": "aep.local-journal-denials.v1",
            "scope": full_scope(trial.journal.scope),
            "initialization_pin_sha256": pins[0],
            "frozen_head": observed["object_version"],
            "sequence": sealed["sequence"],
            "event_sha256": sealed["head_sha256"],
            "verified_entry_bytes": size,
            "limits": limits,
            **expected,
            "source_history_complete": False,
            "recovery_authorized": False,
        },
        "applied": False,
        "source_history_complete": False,
        "recovery_authorized": False,
    }
    assert snapshot(trial, root) == before and len(owners) == 1


def test_actual_result_worker_cancellation_joins_before_return(trial, child_returns, monkeypatch):
    root, _, _, _ = frozen_cut(trial, child_returns, enrollment=False)
    values, before, start = arguments(trial, root), snapshot(trial, root), child_returns.mark()
    actual = facade._observed_denials
    entered, release, finished = threading.Event(), threading.Event(), threading.Event()
    caller_thread = threading.get_ident()

    def blocked(*args):
        assert threading.get_ident() != caller_thread
        entered.set()
        try:
            assert release.wait(10)
            return actual(*args)
        finally:
            finished.set()

    monkeypatch.setattr(facade, "_observed_denials", blocked)

    async def run():
        holder = {}

        async def action():
            async with operation.original_journal_observation(**values) as service:
                holder["owner"] = service._owner
                return await service.derive_sealed_denials(max_entries=0, max_bytes=1)

        task = asyncio.create_task(action())
        try:
            deadline = monotonic() + 240
            while not entered.is_set():
                assert not task.done() and monotonic() < deadline
                await asyncio.sleep(0.025)
            task.cancel()
            await asyncio.sleep(0.1)
            assert not task.done() and not finished.is_set() and holder["owner"]._workers
            release.set()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(asyncio.shield(task), 20)
            assert finished.is_set()
            assert_quiet(holder["owner"], values)
            child_returns(start)
        finally:
            release.set()
            if not task.done():
                task.cancel()
            with suppress(asyncio.CancelledError, ValueError):
                await task
            if "owner" in holder:
                assert await holder["owner"].close()
            assert values["witness"].close()

    asyncio.run(run())
    assert snapshot(trial, root) == before


def test_actual_custody_drift_after_result_construction_withholds_it(
    trial, child_returns, monkeypatch
):
    root, _, _, _ = frozen_cut(trial, child_returns, enrollment=False)
    values, before, start = arguments(trial, root), snapshot(trial, root), child_returns.mark()
    actual, built = facade._observed_denials, []

    def drift(*args):
        raw = actual(*args)
        built.append(True)
        trial.journal.target.objects[
            "/api/v1/namespaces/" + trial.journal.target.runtime.namespace
        ]["metadata"]["uid"] = "declared-post-derivation-custody-drift"
        return raw

    monkeypatch.setattr(facade, "_observed_denials", drift)

    async def run():
        owner = None
        try:
            try:
                with pytest.raises(ValueError):
                    async with operation.original_journal_observation(**values) as service:
                        owner = service._owner
                        await service.derive_sealed_denials(max_entries=0, max_bytes=1)
            finally:
                assert owner is not None
                assert_quiet(owner, values)
                child_returns(start)
        finally:
            if owner is not None:
                assert await owner.close()
            assert values["witness"].close()

    asyncio.run(run())
    assert built == [True] and snapshot(trial, root) == before
