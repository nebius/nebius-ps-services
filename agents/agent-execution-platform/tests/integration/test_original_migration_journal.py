"""Genuine originals, migration attachment/freeze and declared restore/wire faults.

Run --assert=plain. Protected snapshots stay in memory. Producer setup, fixture
faults, product transitions and independent postconditions are separate phases.
"""

from __future__ import annotations

import asyncio
import copy
import json
import os
import subprocess
import threading
import time
from contextlib import asynccontextmanager, suppress
from pathlib import Path

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict
from tests.fixtures.installation_database import CommitReplyProxy
from tests.fixtures.installation_target import protected
from tests.integration.test_original_journal_observation import snapshot
from tests.integration.test_original_local_operators import (
    arguments,
    assert_publication,
    confirm_native,
    manifest,
    prepare_native,
    provision,
)
from tests.integration.test_original_local_operators import (
    current_package_resources as current_package_resources,
)
from tests.integration.test_original_local_operators import objects as objects
from tests.integration.test_original_local_operators import package_resources as package_resources
from tests.integration.test_original_local_operators import trial as trial
from tests.integration.test_original_local_operators import verifier as verifier
from tests.integration.test_original_runtime_journal import invoke as publish

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import migration_journal as operation
from ai_support.deployment_control import runtime_journal
from ai_support.local_operators.__main__ import main
from ai_support.local_operators.inputs import LocalOperatorError
from ai_support.local_operators.installation import lock_platform
from ai_support.local_operators.journal import digest
from ai_support.local_operators.migration_journal_io import MigrationJournalChildOwner

pytestmark = pytest.mark.local_network


def prepared(trial, *, enrollment=False):
    root = provision(trial)
    if enrollment:
        enrolled = prepare_native(trial, root)
        confirm_native(trial, root, enrolled)
        # Custodian runtime handoff follows real enrollment, while migration
        # custody remains present for the separate migration journal consumer.
        protected(
            root / "runtime-database-custody.json",
            canonical_json(
                {
                    "format": "aep.runtime-database-custody.v1",
                    "database_authority_sha256": digest(
                        (root / "database-authority.json").read_bytes()
                    ),
                    "profile_sha256": trial.authority["profile_sha256"],
                    "runtime_secret_ref": trial.binding["runtime_secret_ref"],
                }
            ),
        )
        protected(
            root / "runtime-database-password",
            trial.database.credential_files[trial.binding["runtime_secret_ref"]].read_bytes(),
        )
    # These custodian retirements perform no journal/SQL transition.
    profile = strict_json(trial.journal.profile)["spec"]["human_access"]
    for name in ("local_binding_key_ref", "bootstrap_secret_ref"):
        trial.journal.target.secrets.pop(profile[name]["secret_name"]).unlink()
    (root / "local-key-authority.json").unlink()
    assert (root / "database-password").is_file()
    return root


def assert_quiet(owner, values):
    assert not owner.active and owner.stop.is_set() and not owner._workers
    assert owner.quiet() and not owner.sql._lock.locked()
    retained = owner.lineage.owners
    assert not retained.sql._pending and not retained.sql._lock.locked()
    assert retained.client.quiet and retained.resolver._closed
    assert retained.resolver._client.is_closed
    assert not retained.storage._children._unreaped
    assert not values["witness"]._active and values["witness"]._git is None
    assert not values["witness"]._lock.locked()
    assert not values["witness"]._storage._children._unreaped
    for task in (
        owner._sql_close,
        retained._sql_close,
        retained._storage_close,
        retained._witness_close,
    ):
        assert task.done() and not task.cancelled() and task.exception() is None
        assert task.result() is True


@pytest.fixture
def child_returns(monkeypatch, record_property):
    observed, actual = [], subprocess.Popen

    def launch(argv, *args, **kwargs):
        child = actual(argv, *args, **kwargs)
        if isinstance(argv, list) and any(
            name in argv
            for name in (
                "ai_support.local_operators.runtime_journal_child",
                "ai_support.local_operators.migration_journal_child",
                "ai_support.deployment_control.installation_database_child",
                "ai_support.local_operators.journal_storage",
            )
        ):
            directory = (
                Path(kwargs["cwd"])
                if "ai_support.local_operators.journal_storage" not in argv
                else None
            )
            observed.append((child.pid, directory, bool(kwargs.get("start_new_session"))))
        return child

    monkeypatch.setattr(subprocess, "Popen", launch)

    def check(start=0, *, migration=False):
        recent = observed[start:]
        assert recent and any(path is not None for _, path, _ in recent)
        assert any(path is None for _, path, _ in recent)
        if migration:
            assert any(
                path is not None and path.name.startswith("migration-journal-sql-")
                for _, path, _ in recent
            )
        for pid, directory, group in observed:
            with pytest.raises(ProcessLookupError):
                os.kill(pid, 0)
            if group:
                with pytest.raises(ProcessLookupError):
                    os.killpg(pid, 0)
            if directory is not None:
                assert not directory.exists()
        record_property(
            "migration_journal_return_boundary",
            json.dumps(
                {
                    "absent_pids": [pid for pid, _, _ in observed],
                    "absent_process_groups": [pid for pid, _, group in observed if group],
                    "absent_attempt_directories": [
                        str(path) for _, path, _ in observed if path is not None
                    ],
                    "before_fixture_cleanup": True,
                    "before_event_loop_shutdown": True,
                }
            ),
        )

    check.mark = lambda: len(observed)
    return check


def invoke(trial, root, child_returns, action="attach_journal", *args):
    values, start = arguments(trial, root), child_returns.mark()
    factory = (
        operation.original_journal_attachment
        if action == "attach_journal"
        else operation.original_journal_freeze
    )

    async def run():
        owner = None
        try:
            try:
                async with factory(**values) as service:
                    owner = service._owner
                    result = await getattr(service, action)(*args)
                    with pytest.raises(LocalOperatorError):
                        await getattr(service, action)(*args)
            finally:
                if owner is not None:
                    assert_quiet(owner, values)
                assert not values["witness"]._active
                child_returns(start, migration=owner is not None or action == "attach_journal")
            return result
        finally:
            if owner is not None:
                assert await owner.close()
            assert values["witness"].close()

    return asyncio.run(run())


def declared_sql_fault(trial, fault):
    # Fixture administrator transaction ends and closes before product dispatch.
    with psycopg.connect(
        **{**conninfo_to_dict(trial.database.admin_url), "dbname": "application_db"}
    ) as connection:
        connection.execute("SET LOCAL session_replication_role=replica")
        if fault == "missing-pin":
            connection.execute("DELETE FROM aep.local_journal_pins")
        elif fault == "missing-anchor":
            connection.execute("DELETE FROM aep.local_platforms")
        elif fault == "foreign-anchor":
            connection.execute(
                "UPDATE aep.local_platforms SET original_installation=jsonb_set(original_installation,'{operation_id}',%s::jsonb)",
                (json.dumps("foreign"),),
            )
        else:
            assert fault == "foreign-pin"
            connection.execute(
                "UPDATE aep.local_journal_pins SET record=jsonb_set(record,'{installation,pin_uid}',%s::jsonb)",
                (json.dumps("foreign"),),
            )


def without_pin(snapshot_value):
    result = copy.deepcopy(snapshot_value)
    for key in ("rows", "all_application_rows"):
        result[key].pop("local_journal_pins")
    return result


def pin_record(trial):
    return trial.database.observe(
        "SELECT recovery_generation,record FROM aep.local_journal_pins ORDER BY recovery_generation"
    )


def cli(trial, root, action, command):
    inputs, directory = manifest(trial, root)
    document = strict_json(inputs.read_bytes())
    document["format"] = "aep.original-local-journal-migration-inputs.v1"
    protected(inputs, canonical_json(document))
    path = directory / "command.json"
    protected(path, canonical_json(command))
    return main([action, "--installation-inputs-file", str(inputs), "--command-file", str(path)])


def observe_cli_owners(monkeypatch, child_returns, factory_name):
    actual, owners = getattr(operation, factory_name), []

    @asynccontextmanager
    async def observed(**values):
        start = child_returns.mark()
        try:
            async with actual(**values) as service:
                owners.append(service._owner)
                yield service
        finally:
            assert owners
            assert_quiet(owners[-1], values)
            child_returns(start, migration=True)

    monkeypatch.setattr(operation, factory_name, observed)
    return owners


def test_actual_attach_cli_reuses_then_repairs_only_the_original_secondary_pin(
    trial, child_returns, monkeypatch, capsys, record_property
):
    root = prepared(trial)
    record_property("migration_journal_product_origin", str(Path(operation.__file__).resolve()))
    owners = observe_cli_owners(monkeypatch, child_returns, "original_journal_attachment")
    before, expected = snapshot(trial, root), pin_record(trial)
    assert cli(trial, root, "journal-attach", {}) == 0
    printed = capsys.readouterr()
    assert not printed.err and json.loads(printed.out)["head"]["sequence"] == 0
    assert snapshot(trial, root) == before
    declared_sql_fault(trial, "missing-pin")
    damaged = snapshot(trial, root)
    assert not pin_record(trial)
    for _ in range(2):
        assert cli(trial, root, "journal-attach", {}) == 0
        printed = capsys.readouterr()
        assert not printed.err and json.loads(printed.out)["head"]["sequence"] == 0
        assert pin_record(trial) == expected
        assert without_pin(snapshot(trial, root)) == without_pin(damaged)
    assert len(owners) == 3


@pytest.mark.parametrize("fault", ["missing-anchor", "foreign-anchor", "foreign-pin"])
def test_attachment_rejects_foreign_or_missing_original_state_without_repair(
    trial, child_returns, fault
):
    root = prepared(trial)
    declared_sql_fault(trial, fault)
    before = snapshot(trial, root)
    with pytest.raises(ValueError):
        invoke(trial, root, child_returns)
    assert snapshot(trial, root) == before


def published(trial, child_returns):
    root = prepared(trial, enrollment=True)
    result = publish(trial, root, child_returns)
    assert result.state == "verified" and result.local_quiescent
    receipt = strict_json(result.receipt)
    assert_publication(trial, receipt)
    assert (root / "database-password").is_file()
    return root, receipt["observed_head"]


def freeze_pending(trial):
    rows = trial.database.observe(
        "SELECT operation_id,state FROM aep.local_journal_operations WHERE kind='freeze'"
    )
    assert len(rows) == 1 and rows[0][1] == "pending"
    return rows[0][0]


def verify_frozen_head(trial, observed):
    reference = observed["object_version"]
    peer = trial.journal.witness_peer
    for selector in ({}, {"VersionId": reference["version_id"]}):
        result = peer.observer.get_object(
            Bucket=peer.binding.bucket, Key=trial.journal.head_key, **selector
        )
        body = result["Body"]
        try:
            raw = body.read()
        finally:
            body.close()
        assert result["VersionId"] == reference["version_id"]
        assert result["ETag"] == observed["etag"]
        assert raw == canonical_json(observed["head"])
        assert digest(raw) == reference["sha256"] and len(raw) == reference["bytes"]


def verify_freeze_delta(trial, before, after, observed, operation_id):
    """Only this operation row and one current-head version/PUT may differ."""
    verify_frozen_head(trial, observed)
    for key in before.keys() - {"all_application_rows", "head", "object_versions", "puts"}:
        assert after[key] == before[key]
    rows = copy.deepcopy(after["all_application_rows"])
    selected = [
        row
        for row in rows["local_journal_operations"]
        if json.loads(row[0])["operation_id"] == operation_id
    ]
    assert len(selected) == 1
    rows["local_journal_operations"].remove(selected[0])
    assert rows == before["all_application_rows"]
    reference = observed["object_version"]
    assert [row for row in after["head"] if row[0] != reference["version_id"]] == before["head"]
    assert (
        reference["version_id"],
        observed["head"],
        observed["etag"],
        canonical_json(observed["head"]),
    ) in after["head"]
    old_versions = [
        (key, identity, etag, size) for key, identity, _, etag, size in before["object_versions"]
    ]
    after_old = [
        (key, identity, etag, size)
        for key, identity, _, etag, size in after["object_versions"]
        if identity != reference["version_id"] or key != trial.journal.head_key
    ]
    assert after_old == old_versions
    assert len(after["object_versions"]) == len(before["object_versions"]) + 1
    assert after["puts"][:-1] == before["puts"]
    assert after["puts"][-1].key == trial.journal.head_key


def test_actual_freeze_cli_preserves_published_prefix_and_records_exact_receipt(
    trial, child_returns, monkeypatch, capsys
):
    root, head = published(trial, child_returns)
    before = snapshot(trial, root)
    owners = observe_cli_owners(monkeypatch, child_returns, "original_journal_freeze")
    assert (
        cli(trial, root, "journal-freeze", {"expected_head": head, "freeze_id": "reviewed-prefix"})
        == 0
    )
    printed = capsys.readouterr()
    assert not printed.err
    result = json.loads(printed.out)
    expected = {
        **head["head"],
        "revision": head["head"]["revision"] + 1,
        "phase": "frozen",
        "freeze_id": "reviewed-prefix",
    }
    assert result["observed_head"]["head"] == expected
    rows = trial.database.observe(
        "SELECT state,request,receipt FROM aep.local_journal_operations WHERE kind='freeze'"
    )
    assert rows == [("verified", {"head": expected, "predecessor": head}, result)]
    after = snapshot(trial, root)
    operation_id = "freeze-" + digest(canonical_json("reviewed-prefix"))
    verify_freeze_delta(trial, before, after, result["observed_head"], operation_id)
    assert len(owners) == 1
    # Separate negative checkpoint: runtime custody cannot replace migration custody.
    (root / "database-password").unlink()
    before, mark = snapshot(trial, root), child_returns.mark()
    assert (root / "runtime-database-password").is_file()
    assert cli(trial, root, "journal-attach", {}) == 1
    printed = capsys.readouterr()
    assert not printed.out and printed.err == "Local operator command rejected.\n"
    assert child_returns.mark() == mark and snapshot(trial, root) == before


def test_freeze_requires_existing_pin_and_never_implicitly_attaches(trial, child_returns):
    root, head = published(trial, child_returns)
    declared_sql_fault(trial, "missing-pin")
    before = snapshot(trial, root)
    with pytest.raises(ValueError):
        invoke(trial, root, child_returns, "freeze_published", head, "missing-pin")
    assert snapshot(trial, root) == before and not pin_record(trial)


@pytest.mark.parametrize("phase", ["attach", "reserve", "settle"])
def test_lost_actual_commit_reply_never_dispatches_dependent_write(trial, child_returns, phase):
    with CommitReplyProxy(trial.database, operation="journal_reserve") as proxy:
        # No setup transaction is selected. Arm only after its writers quiesce.
        proxy.transaction_markers = (b"INERT_UNARMED_TRANSACTION",)
        trial.authority["target"]["port"] = proxy.port
        if phase in {"reserve", "settle"}:
            root, head = published(trial, child_returns)
            proxy.transaction_markers = (
                (b"INSERT INTO AEP.LOCAL_JOURNAL_OPERATIONS",)
                if phase == "reserve"
                else (b"UPDATE AEP.LOCAL_JOURNAL_OPERATIONS SET STATE='VERIFIED'",)
            )
        else:
            root = prepared(trial)
            expected = pin_record(trial)
            declared_sql_fault(trial, "missing-pin")
            proxy.transaction_markers = (b"INSERT INTO AEP.LOCAL_JOURNAL_PINS",)
        before = snapshot(trial, root)
        if phase in {"reserve", "settle"}:
            result = invoke(trial, root, child_returns, "freeze_published", head, "lost-" + phase)
            assert result.state == "unknown" and result.local_quiescent
            if phase == "reserve":
                freeze_pending(trial)
        else:
            with pytest.raises(ValueError):
                invoke(trial, root, child_returns)
            assert pin_record(trial) == expected
        assert proxy.committed.is_set() and proxy.dropped == proxy.matched_commits == 1
        after = snapshot(trial, root)
        if phase == "settle":
            rows = trial.database.observe(
                "SELECT operation_id,state,receipt FROM aep.local_journal_operations WHERE kind='freeze'"
            )
            assert len(rows) == 1 and rows[0][1] == "verified"
            verify_freeze_delta(trial, before, after, rows[0][2]["observed_head"], rows[0][0])
        else:
            assert (
                after["puts"] == before["puts"]
                and after["object_versions"] == before["object_versions"]
            )


def test_lost_head_reply_is_observed_without_resend_or_settlement(trial, child_returns):
    root, head = published(trial, child_returns)
    journal, dropped = trial.journal, []

    def lose(request, reply):
        if request.method == "PUT" and request.key == journal.head_key and reply.status == 200:
            dropped.append(True)
            return False
        return None

    journal.witness_peer.after_response = lose
    try:
        result = invoke(trial, root, child_returns, "freeze_published", head, "lost-head")
    finally:
        journal.witness_peer.after_response = None
    assert dropped == [True] and result.state == "unknown"
    operation_id = freeze_pending(trial)
    before = snapshot(trial, root)
    values, start = arguments(trial, root), child_returns.mark()

    async def observe():
        owner = None
        try:
            try:
                async with runtime_journal.original_journal_observation(**values) as service:
                    owner = service._owner
                    observed = await service.reconcile_publication(operation_id)
            finally:
                assert owner is not None
                assert_quiet(owner, values)
                child_returns(start)
            return observed
        finally:
            if owner is not None:
                assert await owner.close()
            assert values["witness"].close()

    observed = asyncio.run(observe())
    assert observed.state == "verified" and observed.local_quiescent
    assert strict_json(observed.receipt)["freeze_id"] == "lost-head"
    assert freeze_pending(trial) == operation_id and snapshot(trial, root) == before


def test_post_reservation_original_drift_prevents_freeze_write(trial, child_returns, monkeypatch):
    root, head = published(trial, child_returns)
    actual, changed = operation._MigrationJournalOwner.call, []

    async def drift(owner, action, **data):
        result = await actual(owner, action, **data)
        if action == "reserve":
            protected(root / "database-password", b"declared-changed-migration-password")
            changed.append(True)
        return result

    monkeypatch.setattr(operation._MigrationJournalOwner, "call", drift)
    before = snapshot(trial, root)
    try:
        result = invoke(trial, root, child_returns, "freeze_published", head, "changed-custody")
        assert result.state == "unknown"
    except ValueError:
        pass
    assert changed == [True]
    freeze_pending(trial)
    after = snapshot(trial, root)
    assert after["puts"] == before["puts"] and after["object_versions"] == before["object_versions"]


def test_actual_attachment_sql_wait_cancellation_reaps_before_return(
    trial, child_returns, monkeypatch
):
    root = prepared(trial)
    values, before = arguments(trial, root), snapshot(trial, root)
    start = child_returns.mark()
    actual = MigrationJournalChildOwner.run

    def blocked(owner, payload, action, *args):
        if action != "attach":
            return actual(owner, payload, action, *args)
        with trial.database.connect() as connection:
            lock_platform(connection, trial.journal.scope.key())
            return actual(owner, payload, action, *args)

    monkeypatch.setattr(MigrationJournalChildOwner, "run", blocked)

    async def run():
        holder = {}

        async def action():
            async with operation.original_journal_attachment(**values) as service:
                holder["owner"] = service._owner
                return await service.attach_journal()

        task = asyncio.create_task(action())
        try:
            end = time.monotonic() + 240
            while True:
                assert not task.done() and time.monotonic() < end
                waiting = await asyncio.to_thread(
                    trial.database.observe,
                    "SELECT pid FROM pg_stat_activity WHERE application_name='aep-migration-journal' AND wait_event='advisory'",
                )
                if waiting and "owner" in holder:
                    break
                await asyncio.sleep(0.05)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(asyncio.shield(task), 20)
            assert_quiet(holder["owner"], values)
            child_returns(start, migration=True)
            assert not trial.database.observe(
                "SELECT pid FROM pg_stat_activity WHERE application_name='aep-migration-journal'"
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


def test_actual_freeze_sdk_cancellation_joins_worker_before_return(trial, child_returns):
    root, head = published(trial, child_returns)
    journal, values = trial.journal, arguments(trial, root)
    entered, release = threading.Event(), threading.Event()
    before = snapshot(trial, root)
    start = child_returns.mark()

    def hold(request, reply):
        if request.method == "PUT" and request.key == journal.head_key and reply.status == 200:
            entered.set()
            assert release.wait(10)
        return None

    journal.witness_peer.after_response = hold

    async def run():
        holder = {}

        async def action():
            async with operation.original_journal_freeze(**values) as service:
                holder["owner"] = service._owner
                return await service.freeze_published(head, "cancel-freeze")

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
            child_returns(start, migration=True)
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
        release.set()
        journal.witness_peer.after_response = None
    freeze_pending(trial)
    after = snapshot(trial, root)
    assert len(after["object_versions"]) == len(before["object_versions"]) + 1
    frozen = [row[1] for row in after["head"] if row[1]["phase"] == "frozen"]
    assert len(frozen) == 1 and frozen[0]["freeze_id"] == "cancel-freeze"
