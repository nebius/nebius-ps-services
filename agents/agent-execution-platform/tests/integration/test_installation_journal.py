"""Actual journal production from synthetic originals over TLS, Git and MinIO.

Run with --assert=plain: protected custody material must never enter assertion
introspection. SQL setup is a separately declared existing platform prerequisite;
the initializer itself must create no SQL anchor, enrollment or admission state.
"""

from __future__ import annotations

import asyncio
import base64
import copy
import json
import secrets
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from tests.fixtures.component_journal import ComponentMigrationJournal
from tests.fixtures.component_operators import ComponentEnrollment, ComponentOperators
from tests.fixtures.installation_issuer import digest
from tests.fixtures.installation_journal import initializer_process, journal_fixture
from tests.fixtures.installation_target import protected, wait_event
from tests.fixtures.installation_witness import Reply
from tests.integration.backend.test_credential_connections import ObservedDatabase, observe_owned
from tests.integration.test_installation_originals import package_resources as package_resources
from tests.integration.test_installation_originals import verifier as verifier
from tests.integration.test_workspace_custody_s3 import objects as objects
from tests.unit.test_installation_preview import (
    current_package_resources as current_package_resources,
)

from ai_support.contracts import canonical_json
from ai_support.deployment_control import installation_journal
from ai_support.deployment_control.installation_journal import (
    InstallationJournalCleanupPending,
    InstallationJournalError,
    initialize_installation_journal,
)
from ai_support.local_operators.custody import LocalCustody
from ai_support.local_operators.journal import InstallationLocator
from ai_support.login_credentials import KubernetesCredentialResolver

pytestmark = pytest.mark.local_network


@pytest.fixture
def trial(tmp_path, monkeypatch, record_property, request):
    tools = request.getfixturevalue("verifier")
    request.getfixturevalue("package_resources")
    storage = request.getfixturevalue("objects")
    record_property(
        "installation_journal_product_origin", str(Path(installation_journal.__file__).resolve())
    )
    with journal_fixture(tmp_path, storage, monkeypatch, record_property, tools) as value:
        yield value


async def execute(arguments):
    try:
        async with asyncio.timeout(120):
            return await initialize_installation_journal(**arguments)
    finally:
        # This is independent fixture cleanup, not proof of product cleanup.
        assert arguments["witness"].close(), "Exact supplied witness owner remains"


def run(trial, root, **changes):
    return asyncio.run(execute(trial.arguments(root, **changes)))


def refused(trial, root, **changes):
    with pytest.raises(InstallationJournalError, match="^installation_journal_unresolved$"):
        run(trial, root, **changes)
    assert not (root / "journal-installation.json").exists()


def journal_puts(trial):
    return [
        r for r, _ in trial.witness_peer.events if r.method == "PUT" and r.key == trial.journal_key
    ]


def test_actual_product_creates_pin_genesis_locator_then_exact_replay(trial):
    root = trial.provision()
    originals = {path.name: path.read_bytes() for path in root.iterdir()}
    trial.no_journal_effects(root)
    first = run(trial, root)
    rows = trial.observed_journal(root, first)
    assert run(trial, root) == first
    assert trial.observed_journal(root, first) == rows
    assert all((root / name).read_bytes() == raw for name, raw in originals.items())


def test_independent_host_competition_has_one_pin_and_one_genesis_send(trial):
    roots = [trial.provision("host-one"), trial.provision("host-two")]
    arguments = [trial.arguments(root) for root in roots]

    async def compete():
        return await asyncio.gather(
            *(execute(value) for value in arguments), return_exceptions=True
        )

    results = asyncio.run(compete())
    assert any(type(result) is InstallationLocator for result in results)
    assert all(
        type(result) in {InstallationLocator, InstallationJournalError} for result in results
    )
    for root in roots:
        trial.observed_journal(root, run(trial, root))
    assert len(trial.pin_posts()) == len(trial.head_puts()) == 1


def test_missing_locator_reconstructed_in_fresh_process_from_complete_originals(trial):
    root = trial.provision()
    first = run(trial, root)
    rows = trial.observed_journal(root, first)
    (root / "journal-installation.json").unlink()
    with initializer_process(trial, root) as (process, channel):
        process.join(120)
        assert not process.is_alive() and process.exitcode == 0
        assert channel.poll(1)
        outcome, raw = channel.recv()
        assert outcome == "observed" and raw == first.raw
    assert trial.observed_journal(root, InstallationLocator(raw)) == rows


def test_process_signal_after_real_dispatch_cas_grants_no_pin_send(trial):
    root = trial.provision()
    entered = threading.Event()

    def hold(request, reply):
        if (
            request.key == trial.journal_key
            and request.method == "PUT"
            and request.phase == "pin_dispatched"
        ):
            assert reply.status == 200
            entered.set()
            assert trial.witness_peer.release.wait(8)
        return reply

    trial.witness_peer.after_response = hold
    with initializer_process(trial, root) as (process, channel):
        try:
            assert entered.wait(100)
            # SIGTERM is handled by the actual child loop's cancellation owner.
            process.terminate()
            trial.witness_peer.release.set()
            process.join(15)
            assert not process.is_alive() and process.exitcode == 0
            assert channel.poll(1)
            assert channel.recv()[0] in {"cancelled", "unresolved"}
        finally:
            trial.witness_peer.release.set()
    assert {row[1]["phase"] for row in trial.journal_versions()} == {"prepared", "pin_dispatched"}
    trial.no_journal_effects(root)
    trial.witness_peer.after_response = None
    refused(trial, root)
    trial.no_journal_effects(root)


@pytest.mark.parametrize(
    "case",
    [
        "missing-authority",
        "original-digest",
        "profile-digest",
        "binding-digest",
        "deployment",
        "environment",
        "same-operation",
        "bucket-kind",
        "binding-prefix",
    ],
)
def test_conflicting_custodian_inputs_refuse_before_any_journal_effect(trial, case):
    authority = copy.deepcopy(trial.journal_authority)
    binding = copy.deepcopy(trial.binding_document)
    if case == "original-digest":
        authority["original_authority_sha256"] = "a" * 64
    elif case == "profile-digest":
        authority["profile_sha256"] = "b" * 64
    elif case == "binding-digest":
        authority["binding_sha256"] = "c" * 64
    elif case in {"deployment", "environment"}:
        authority["identity"][case + "_id"] = "different-original"
    elif case == "same-operation":
        authority["operation_id"] = trial.intent["operation_id"]
    elif case == "bucket-kind":
        binding["bucket_kind"] = "filesystem"
        authority["binding_sha256"] = digest(canonical_json(binding))
    elif case == "binding-prefix":
        binding["key_prefix"] += "_changed"
    root = trial.provision(journal_authority=authority, binding=canonical_json(binding))
    if case == "missing-authority":
        (root / "journal-authority.json").unlink()
    refused(trial, root)
    trial.no_journal_effects(root)


def test_wrong_original_credential_uid_prevents_journal_storage_dispatch(trial):
    root = trial.provision()
    ref = trial.binding_document["credential_secret_ref"]
    value = trial.target.secret(ref["secret_name"])
    value["metadata"]["uid"] = "foreign-credential-uid"
    trial.target.persist_secret(ref["secret_name"], value)
    refused(trial, root)
    trial.no_journal_effects(root)
    assert not any(
        request.key.startswith(trial.binding_document["key_prefix"] + "/")
        for request, _ in trial.witness_peer.events
    )


def test_original_binding_changes_after_capture_cannot_authorize_pin(trial):
    root = trial.provision()

    def alter(request, reply):
        if (
            request.key == trial.journal_key
            and request.method == "PUT"
            and request.phase == "prepared"
        ):
            changed = copy.deepcopy(trial.binding_document)
            changed["key_prefix"] += "_changed_after_capture"
            protected(root / "journal-binding.json", canonical_json(changed))
        return reply

    trial.witness_peer.after_response = alter
    refused(trial, root)
    trial.no_journal_effects(root)


@pytest.mark.parametrize("phase", ["pin_dispatched", "genesis_dispatched"])
def test_lost_dispatch_cas_reply_never_grants_effect_or_retry(trial, phase):
    root = trial.provision()
    dropped = []

    def drop(request, reply):
        if request.method == "PUT" and request.key == trial.journal_key and request.phase == phase:
            assert reply.status == 200
            dropped.append(request)
            return False
        return reply

    trial.witness_peer.after_response = drop
    refused(trial, root)
    assert len(dropped) == 1
    assert phase in {row[1]["phase"] for row in trial.journal_versions()}
    assert len(trial.pin_posts()) == int(phase == "genesis_dispatched")
    assert not trial.head_puts()
    counts = len(journal_puts(trial)), len(trial.pin_posts()), len(trial.head_puts())
    trial.witness_peer.after_response = None
    refused(trial, root)
    assert counts == (len(journal_puts(trial)), len(trial.pin_posts()), len(trial.head_puts()))


@pytest.mark.parametrize("effect", ["pin", "genesis"])
def test_lost_effect_reply_retains_no_original_identity_and_never_adopts_or_resends(trial, effect):
    root = trial.provision()
    if effect == "pin":
        trial.target.after_secret = lambda method, _name, status, _value: (
            False if method == "POST" and status == 201 else None
        )
    else:
        trial.witness_peer.after_response = lambda request, reply: (
            False if request.method == "PUT" and request.key == trial.head_key else reply
        )
    refused(trial, root)
    assert len(trial.pin_posts()) == 1
    assert len(trial.head_versions()) == int(effect == "genesis")
    assert len(trial.head_puts()) == int(effect == "genesis")
    # Independent evidence of actual effects never feeds an identity to product.
    assert trial.target.secret(trial.pin_name)["metadata"]["uid"]
    phases = {row[1]["phase"]: row[1] for row in trial.journal_versions()}
    if effect == "pin":
        assert phases["pin_dispatched"]["pin_uid"] is None
    else:
        assert phases["genesis_dispatched"]["genesis_head"] is None
    counts = len(journal_puts(trial)), len(trial.pin_posts()), len(trial.head_puts())
    trial.target.after_secret = trial.witness_peer.after_response = None
    refused(trial, root)
    assert counts == (len(journal_puts(trial)), len(trial.pin_posts()), len(trial.head_puts()))


def test_lost_complete_reply_replays_only_durable_original_identities(trial):
    root = trial.provision()
    trial.witness_peer.after_response = lambda request, reply: (
        False
        if request.key == trial.journal_key
        and request.method == "PUT"
        and request.phase == "complete"
        else reply
    )
    refused(trial, root)
    complete = next(row[1] for row in trial.journal_versions() if row[1]["phase"] == "complete")
    assert complete["pin_uid"] and complete["genesis_head"]["version_id"]
    trial.witness_peer.after_response = None
    trial.observed_journal(root, run(trial, root))


@pytest.mark.parametrize("case", ["body", "uid", "namespace", "recovery"])
def test_nonoriginal_post_reply_withholds_genesis_and_locator(trial, case):
    root = trial.provision()

    def change(method, _name, status, value):
        if method != "POST" or status != 201:
            return None
        if case == "uid":
            value["metadata"]["uid"] = "different-reply-uid"
        elif case == "namespace":
            value["metadata"]["namespace"] = "foreign-namespace"
        else:
            pin = json.loads(base64.b64decode(value["data"]["initialization.json"]))
            if case == "body":
                pin["initialization_id"] = "different-original"
            else:
                pin["identity"]["recovery_generation"] = "different-generation"
            value["data"]["initialization.json"] = base64.b64encode(canonical_json(pin)).decode()
        return status, value

    trial.target.after_secret = change
    refused(trial, root)
    assert len(trial.pin_posts()) == 1 and not trial.head_puts()
    trial.target.after_secret = None
    refused(trial, root)
    assert len(trial.pin_posts()) == 1 and not trial.head_puts()


def test_namespace_replaced_after_secret_creation_withholds_genesis(trial):
    root = trial.provision()

    def replace_namespace(method, _name, status, _value):
        if method == "POST" and status == 201:
            path = "/api/v1/namespaces/" + trial.scope.namespace
            trial.target.objects[path]["metadata"]["uid"] = "33333333-3333-4333-8333-333333333333"

    trial.target.after_secret = replace_namespace
    refused(trial, root)
    assert len(trial.pin_posts()) == 1 and not trial.head_puts()


def test_exact_genesis_version_unavailable_never_adopts_matching_latest(trial):
    root = trial.provision()

    def hide_exact(request):
        if request.method == "GET" and request.key == trial.head_key and request.version_id:
            return Reply(404, (("Content-Length", "0"),), b"")

    trial.witness_peer.before_request = hide_exact
    refused(trial, root)
    assert len(trial.head_versions()) == len(trial.head_puts()) == 1
    trial.witness_peer.before_request = None
    refused(trial, root)
    assert len(trial.head_puts()) == 1


def test_stale_prepared_read_cannot_reopen_completed_dispatch(trial):
    root = trial.provision()
    first = run(trial, root)
    rows = trial.observed_journal(root, first)
    version, _document, etag, raw = next(row for row in rows if row[1]["phase"] == "prepared")

    def stale(request):
        if (
            request.method == "GET"
            and request.key == trial.journal_key
            and request.version_id is None
        ):
            return Reply(
                200,
                (("Content-Length", str(len(raw))), ("ETag", etag), ("x-amz-version-id", version)),
                raw,
            )

    trial.witness_peer.before_request = stale
    (root / "journal-installation.json").unlink()
    refused(trial, root)
    assert len(trial.pin_posts()) == len(trial.head_puts()) == 1
    assert trial.journal_versions() == rows
    assert any(
        request.key == trial.journal_key and request.method == "PUT" and status == 412
        for request, status in trial.witness_peer.events
    )


@pytest.mark.parametrize("case", ["partial", "foreign"])
def test_partial_or_conflicting_local_locator_is_never_overwritten(trial, case):
    root = trial.provision()
    result = run(trial, root)
    rows = trial.observed_journal(root, result)
    raw = b"{" if case == "partial" else canonical_json({**result.values(), "pin_uid": "foreign"})
    path = root / "journal-installation.json"
    protected(path, raw)
    with pytest.raises(InstallationJournalError, match="^installation_journal_unresolved$"):
        run(trial, root)
    assert path.read_bytes() == raw
    assert trial.journal_versions() == rows
    assert len(trial.pin_posts()) == len(trial.head_puts()) == 1


def test_cancel_before_start_has_no_remote_or_local_journal_effect(trial):
    root = trial.provision()
    event = threading.Event()
    event.set()
    refused(trial, root, cancel_event=event)
    trial.no_journal_effects(root)


def test_repeated_task_cancellation_after_real_post_joins_then_never_resends(trial):
    root = trial.provision()
    entered = threading.Event()

    def hold(method, _name, status, _value):
        if method == "POST" and status == 201:
            entered.set()
            assert trial.target.release.wait(8)

    trial.target.after_secret = hold
    arguments = trial.arguments(root)

    async def cancel():
        task = asyncio.create_task(execute(arguments))
        try:
            await wait_event(entered, seconds=100)
            task.cancel()
            await asyncio.sleep(0)
            task.cancel()
            trial.target.release.set()
            with pytest.raises(asyncio.CancelledError):
                await task
        finally:
            trial.target.release.set()
            if not task.done():
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task

    asyncio.run(cancel())
    assert len(trial.pin_posts()) == 1 and not trial.head_puts()
    assert not (root / "journal-installation.json").exists()
    trial.target.after_secret = None
    refused(trial, root)
    assert len(trial.pin_posts()) == 1 and not trial.head_puts()


def test_failed_actual_http_cleanup_retains_uncertainty_and_withholds_locator(trial, monkeypatch):
    import httpx

    root = trial.provision()
    original_send, original_exit = httpx.AsyncClient.send, httpx.AsyncClient.__aexit__
    selected, cleanup_calls = [], []

    async def observe_send(client, request, *args, **kwargs):
        if request.method == "POST" and request.url.path.endswith("/secrets"):
            assert not selected
            selected.append(client)
        return await original_send(client, request, *args, **kwargs)

    async def fail_after_real_close(client, *args):
        await original_exit(client, *args)
        if selected and client is selected[0]:
            cleanup_calls.append(client)
            # Explicit failure injection after the actual transport has closed.
            # Test teardown cleanliness does not turn this into product recovery.
            raise RuntimeError("declared_cleanup_fault")

    monkeypatch.setattr(httpx.AsyncClient, "send", observe_send)
    monkeypatch.setattr(httpx.AsyncClient, "__aexit__", fail_after_real_close)

    async def observe():
        with pytest.raises(InstallationJournalCleanupPending) as caught:
            await execute(trial.arguments(root))
        owner = caught.value.owner
        assert owner.resolver._client is selected[0]
        assert await owner.close() is False
        assert await owner.close() is False

    asyncio.run(observe())
    assert len(selected) == len(cleanup_calls) == 1 and selected[0].is_closed
    assert not (root / "journal-installation.json").exists()


def sql_snapshot(database, scope):
    tables = (
        "local_platforms",
        "local_journal_pins",
        "local_enrollments",
        "local_operators",
        "local_audit",
        "local_outbox",
    )
    return {
        table: database.observe(
            f"SELECT row_to_json(t)::text FROM aep.{table} t WHERE deployment_id=%s AND environment_id=%s ORDER BY row_to_json(t)::text",
            scope.key(),
        )
        for table in tables
    }


def test_unchanged_sql_attachment_consumes_only_product_created_originals(trial, record_property):
    root = trial.provision()
    with ObservedDatabase() as database, asyncio.Runner() as runner:
        observe_owned(
            "journal-database-created",
            container=database.container_id,
            volumes=database.volume_ids,
            directory=str(database.directory),
        )
        resolver = KubernetesCredentialResolver(trial.target.runtime)
        custody = LocalCustody(resolver)
        # The selected initializer does not own this existing SQL platform anchor.
        # No bootstrap bundle or enrollment is created, read or confirmed.
        enrollment = ComponentEnrollment(
            trial.scope, "unused-bootstrap", "bundle", "local-operator"
        )
        owner = ComponentOperators(
            enrollment,
            database.bindings["application"],
            database.migration_urls["application_db"],
            custody,
            secrets.token_bytes(32),
        )
        journal = None
        try:
            owner.initialize()
            before = sql_snapshot(database, trial.scope)
            assert len(before["local_platforms"]) == 1
            assert all(not rows for name, rows in before.items() if name != "local_platforms")
            record_property(
                "journal_sql_prerequisite",
                "explicit component fixture anchor before initializer trial",
            )
            result = runner.run(execute(trial.arguments(root)))
            trial.observed_journal(root, result)
            assert sql_snapshot(database, trial.scope) == before
            journal = ComponentMigrationJournal(
                trial.scope,
                trial.profile,
                trial.binding_raw,
                root / "journal-installation.json",
                custody,
                migration_binding=database.bindings["application"],
                migration_url=database.migration_urls["application_db"],
            )
            count = len(trial.witness_peer.events)
            observed = runner.run(journal.attach_journal(datetime.now(UTC) + timedelta(seconds=55)))
            assert observed.values() == trial.planned_genesis
            after = sql_snapshot(database, trial.scope)
            assert all(
                after[name] == rows for name, rows in before.items() if name != "local_journal_pins"
            )
            assert len(after["local_journal_pins"]) == 1
            record = json.loads(after["local_journal_pins"][0][0])["record"]
            assert record == {"pin": trial.planned_pin, "installation": result.values()}
            assert all(request.method == "GET" for request, _ in trial.witness_peer.events[count:])
            again = runner.run(journal.attach_journal(datetime.now(UTC) + timedelta(seconds=55)))
            assert again.record() == observed.record()
            assert sql_snapshot(database, trial.scope) == after
        finally:
            if journal is not None:
                assert journal.close(), "Attachment SDK cleanup remains unresolved"
            owner.close()
            runner.run(resolver.close())
