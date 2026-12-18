"""Private drafts under genuine original custody; run with --assert=plain.

Identity/role setup and TLS infrastructure peers are declared fixtures. Product
installation, login, draft commands and desired imports perform their transitions.
Cancellation and response-delivery faults are named at their actual boundaries.
No hosted provider, natural 24-hour expiry or runtime qualification is claimed.
"""

import asyncio

import pytest
from starlette.exceptions import HTTPException
from tests.fixtures.configuration_change_drafts import (
    arguments_for,
    assert_only_draft_effects,
    assert_stored,
    counts,
    read_arguments,
    revision_arguments,
    shared_records,
    unchanged,
)
from tests.fixtures.configuration_import import ImportPeer
from tests.fixtures.current_configuration_intent import declared_role_context, intent
from tests.integration.backend import test_credential_connections as credentials
from tests.integration.test_configuration_database import admin, opened, provision
from tests.integration.test_configuration_database import connections as connections_fixture
from tests.integration.test_configuration_database import (
    current_package_resources as current_package_resources,
)
from tests.integration.test_configuration_database import objects as objects
from tests.integration.test_configuration_database import package_resources as package_resources
from tests.integration.test_configuration_database import trial as base_trial  # noqa: F401
from tests.integration.test_configuration_database import verifier as verifier
from tests.integration.test_configuration_import import desired_state
from tests.integration.test_current_native_review import (
    import_desired,
    observe_cancellation,
    review_protocol,
    wait_blocked,
)

from ai_support.contracts import strict_json
from ai_support.deployment_control.configuration_database import ConfigurationDatabaseError
from ai_support.deployment_control.configuration_inputs import PublicationError
from ai_support.domain import Domain

pytestmark = pytest.mark.local_network
connections = connections_fixture


@pytest.fixture
def trial(monkeypatch, request):
    declared_role_context(monkeypatch)
    return request.getfixturevalue("base_trial")


def test_atomic_draft_lifecycle_and_exact_historical_reads(trial, connections, monkeypatch):
    peer = ImportPeer(trial, monkeypatch)
    root = provision(trial)
    environment = trial.journal.original.expected_environment_id
    with review_protocol(trial.database, environment_id=environment) as protocol:
        arguments, bindings, configurations = arguments_for(protocol, environment, peer.original)

        async def run():
            # Each session retains the product's bounded original-custody lease.
            # Reopen genuinely between commands while the source is unchanged.
            async with opened(trial, root, connections) as (owner, values):
                imported = await import_desired(trial, peer, owner, values)
            before, initial_counts = unchanged(trial, root), counts(trial)
            async with opened(trial, root, connections) as (owner, _):
                first = await owner.create_configuration_change_draft(**arguments)
                record = assert_stored(
                    first, arguments, revision=1, imported_digest=imported.digest
                )
                assert record["created_at"] == record["updated_at"]
                assert counts(trial) == tuple(value + 1 for value in initial_counts)
                declarations = strict_json(first.payload_bytes)["spec"]["native_resource_reviews"]
                for row in declarations:
                    assert row["binding"] in bindings
                    assert row["configuration"] == configurations[row["binding"]["resource_kind"]]
                empty_intent = intent(peer.original, project_id=protocol.project, bindings=[])
                revision = revision_arguments(arguments, record, empty_intent)
            async with opened(trial, root, connections) as (owner, _):
                second = await owner.revise_configuration_change_draft(**revision)
                second_record = assert_stored(
                    second,
                    {**arguments, "raw_configuration_change": empty_intent},
                    revision=2,
                    imported_digest=imported.digest,
                )
                assert second_record["created_at"] == record["created_at"]
                assert second_record["change_id"] == record["change_id"]
                assert counts(trial) == tuple(
                    value + (1 if index == 0 else 2) for index, value in enumerate(initial_counts)
                )
            settled = unchanged(trial, root)
            for selected, expected in ((None, second), (1, first), (2, second)):
                async with opened(trial, root, connections) as (owner, _):
                    actual = await owner.read_configuration_change_draft(
                        **read_arguments(arguments, record["change_id"], revision=selected)
                    )
                    assert actual.record_bytes == expected.record_bytes
                    assert actual.intent_bytes == expected.intent_bytes
                    assert actual.payload_bytes == expected.payload_bytes
            async with opened(trial, root, connections) as (owner, _):
                assert (await owner.create_configuration_change_draft(**arguments)) == first
            async with opened(trial, root, connections) as (owner, _):
                assert (await owner.revise_configuration_change_draft(**revision)) == second
            assert unchanged(trial, root) == settled
            assert len(shared_records(trial)) == 2
            assert_only_draft_effects(before, settled)

        asyncio.run(run())


def test_exact_replay_survives_genuine_successor_desired_import(trial, connections, monkeypatch):
    peer = ImportPeer(trial, monkeypatch)
    root = provision(trial)
    environment = trial.journal.original.expected_environment_id
    with review_protocol(trial.database, environment_id=environment) as protocol:
        arguments, _, _ = arguments_for(protocol, environment, peer.original)

        async def run():
            async with opened(trial, root, connections) as (owner, values):
                initial = await import_desired(trial, peer, owner, values)
            async with opened(trial, root, connections) as (owner, _):
                first = await owner.create_configuration_change_draft(**arguments)
                record = strict_json(first.record_bytes, max_bytes=2 * 1024**2)
            # Custody is genuinely opened before source advances. No provider
            # snapshots are reset to make a later original reopen appear valid.
            async with opened(trial, root, connections) as (owner, values):
                retained_original = trial.journal.original
                retained_review = trial.journal.review_inputs
                inventory_head = trial.journal.git.head()
                before_source = unchanged(trial, root)
                peer.successor(trial)
                assert trial.journal.original is retained_original
                assert trial.journal.review_inputs is retained_review
                assert trial.journal.git.head() == inventory_head
                assert unchanged(trial, root) == before_source
                successor = await import_desired(trial, peer, owner, values)
                assert (
                    successor.record["desired_revision"]["configuration_digest"]
                    != (initial.record["desired_revision"]["configuration_digest"])
                )
                assert successor.record["desired_revision"]["generation"] == 2
                assert desired_state(trial)["heads"][0][:3] == (2, 2, None)
                assert len(desired_state(trial)["imports"]) == 2
                settled = unchanged(trial, root)
                replay = await owner.create_configuration_change_draft(**arguments)
                historical = await owner.read_configuration_change_draft(
                    **read_arguments(arguments, record["change_id"], revision=1)
                )
                assert replay == historical == first
                assert unchanged(trial, root) == settled
                # Same old intent under a new key is new work and must not use
                # historical replay to bypass its current desired-generation fence.
                with pytest.raises(PublicationError):
                    await owner.create_configuration_change_draft(
                        **{**arguments, "retry_key": "stale-base-new-key-01"}
                    )
                assert unchanged(trial, root) == settled

        asyncio.run(run())


def test_concurrent_identical_create_and_revision_cas(trial, connections, monkeypatch):
    peer = ImportPeer(trial, monkeypatch)
    root = provision(trial)
    environment = trial.journal.original.expected_environment_id
    with review_protocol(trial.database, environment_id=environment) as protocol:
        arguments, _, _ = arguments_for(protocol, environment, peer.original)

        async def run():
            async with opened(trial, root, connections) as (owner, values):
                await import_desired(trial, peer, owner, values)
            before = counts(trial)
            # Keep setup outside the concurrent owners' bounded custody windows.
            # Each pair still executes its commands concurrently against real SQL.
            async with (
                opened(trial, root, connections) as (left, _),
                opened(trial, root, connections) as (right, _),
            ):
                first, replay = await asyncio.gather(
                    left.create_configuration_change_draft(**arguments),
                    right.create_configuration_change_draft(**arguments),
                )
                assert first == replay
                assert counts(trial) == tuple(value + 1 for value in before)
                record = strict_json(first.record_bytes, max_bytes=2 * 1024**2)
                revised = revision_arguments(arguments, record, first.intent_bytes)
            async with (
                opened(trial, root, connections) as (left, _),
                opened(trial, root, connections) as (right, _),
            ):
                results = await asyncio.gather(
                    left.revise_configuration_change_draft(**revised),
                    right.revise_configuration_change_draft(
                        **{**revised, "retry_key": "configuration-draft-revise-02"}
                    ),
                    return_exceptions=True,
                )
                refused = [row for row in results if isinstance(row, BaseException)]
                accepted = [row for row in results if not isinstance(row, BaseException)]
                assert len(refused) == len(accepted) == 1
                assert isinstance(refused[0], HTTPException) and refused[0].status_code == 409
                assert strict_json(accepted[0].record_bytes, max_bytes=2 * 1024**2)["revision"] == 2
                assert counts(trial) == tuple(
                    value + (1 if index == 0 else 2) for index, value in enumerate(before)
                )
                assert len(shared_records(trial)) == 2

        asyncio.run(run())


def test_current_grants_apply_to_exact_replay_and_historical_read(trial, connections, monkeypatch):
    peer = ImportPeer(trial, monkeypatch)
    root = provision(trial)
    environment = trial.journal.original.expected_environment_id
    with review_protocol(trial.database, environment_id=environment) as protocol:
        arguments, _, _ = arguments_for(protocol, environment, peer.original)

        async def run():
            async with opened(trial, root, connections) as (owner, values):
                await import_desired(trial, peer, owner, values)
                first = await owner.create_configuration_change_draft(**arguments)
            record = strict_json(first.record_bytes, max_bytes=2 * 1024**2)
            for role, replay in (
                ("integration-administrator", True),
                ("credential-administrator", False),
            ):
                credentials.revoke(protocol, role)
                try:
                    before = unchanged(trial, root)
                    with pytest.raises(HTTPException) as error:
                        async with opened(trial, root, connections) as (owner, _):
                            if replay:
                                await owner.create_configuration_change_draft(**arguments)
                            else:
                                await owner.read_configuration_change_draft(
                                    **read_arguments(arguments, record["change_id"], revision=1)
                                )
                    assert error.value.status_code == 403
                    assert unchanged(trial, root) == before
                finally:
                    credentials.grant(protocol, role)

        asyncio.run(run())


def test_cancellation_after_receipt_write_rolls_back_every_effect(trial, connections, monkeypatch):
    peer = ImportPeer(trial, monkeypatch)
    root = provision(trial)
    environment = trial.journal.original.expected_environment_id
    with review_protocol(trial.database, environment_id=environment) as protocol:
        arguments, _, _ = arguments_for(protocol, environment, peer.original)

        async def run():
            async with opened(trial, root, connections) as (owner, values):
                await import_desired(trial, peer, owner, values)
            before = unchanged(trial, root)
            reached = []
            actual_admitted = Domain.admitted
            with pytest.raises(ConfigurationDatabaseError):
                async with opened(trial, root, connections) as (owner, values):

                    def cancel_after_receipt(domain, *args, **kwargs):
                        result = actual_admitted(domain, *args, **kwargs)
                        # Signal a real product cancellation after all command
                        # rows exist in its transaction and before outer COMMIT.
                        reached.append(True)
                        values["cancel_event"].set()
                        return result

                    with monkeypatch.context() as patch:
                        patch.setattr(Domain, "admitted", cancel_after_receipt)
                        await owner.create_configuration_change_draft(**arguments)
            assert reached == [True]
            assert unchanged(trial, root) == before

        asyncio.run(run())


def test_committed_response_loss_reopens_and_replays_once(trial, connections, monkeypatch):
    peer = ImportPeer(trial, monkeypatch)
    root = provision(trial)
    environment = trial.journal.original.expected_environment_id
    with review_protocol(trial.database, environment_id=environment) as protocol:
        arguments, _, _ = arguments_for(protocol, environment, peer.original)

        class ResponseLost(Exception):
            pass

        async def run():
            observed = []
            async with opened(trial, root, connections) as (owner, values):
                await import_desired(trial, peer, owner, values)
                before = counts(trial)

                async def delivery_fault():
                    result = await owner.create_configuration_change_draft(**arguments)
                    # The complete product call committed. Independent SQL reads
                    # observe all effects before declared delivery is suppressed.
                    assert counts(trial) == tuple(value + 1 for value in before)
                    assert len(shared_records(trial)) == 1
                    observed.append(result)
                    raise ResponseLost

                with pytest.raises(ResponseLost):
                    await delivery_fault()
            assert len(observed) == 1
            settled = unchanged(trial, root)
            async with opened(trial, root, connections) as (owner, _):
                replay = await owner.create_configuration_change_draft(**arguments)
                assert replay == observed[0]
            assert unchanged(trial, root) == settled

        asyncio.run(run())


@pytest.mark.parametrize("fault", ["revoke", "cancel"])
def test_head_wait_rechecks_current_authority_and_joins_cancel(
    trial, connections, monkeypatch, fault
):
    peer = ImportPeer(trial, monkeypatch)
    root = provision(trial)
    original = trial.journal.original
    environment = original.expected_environment_id
    with review_protocol(trial.database, environment_id=environment) as protocol:
        arguments, _, _ = arguments_for(protocol, environment, peer.original)

        async def run():
            async with opened(trial, root, connections) as (owner, values):
                await import_desired(trial, peer, owner, values)
                with admin(trial) as blocker:
                    blocker.execute(
                        "SELECT revision FROM aep.configuration_publication_heads "
                        "WHERE deployment_id=%s AND environment_id=%s FOR UPDATE",
                        (original.expected_deployment_id, environment),
                    )
                    task = asyncio.create_task(owner.create_configuration_change_draft(**arguments))
                    try:
                        await wait_blocked(
                            trial,
                            task,
                            owner._opened_connection.info.backend_pid,
                            blocker,
                            "%configuration_publication_heads%",
                        )
                        if fault == "revoke":
                            credentials.revoke(protocol, "credential-administrator")
                            before = unchanged(trial, root)
                            blocker.rollback()
                            with pytest.raises(HTTPException) as error:
                                await asyncio.wait_for(asyncio.shield(task), 10)
                            assert error.value.status_code == 403
                        else:
                            before = unchanged(trial, root)
                            worker = await observe_cancellation(
                                owner, values, task, task_cancel=True
                            )
                            with pytest.raises(asyncio.CancelledError):
                                await asyncio.wait_for(asyncio.shield(task), 10)
                            assert worker.done() and not owner._workers
                        assert unchanged(trial, root) == before
                    finally:
                        await asyncio.gather(task, return_exceptions=True)

        asyncio.run(run())
