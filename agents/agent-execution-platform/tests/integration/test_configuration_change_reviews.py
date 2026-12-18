"""Genuine original-owned correspondence; run with --assert=plain.

Product installation/import/draft/retention perform their own transitions.
Signers, controlled Git/TLS peers and negative faults are declared fixtures.
No hosted-provider, approval-lifecycle or runtime qualification is claimed.
"""

import asyncio
import uuid
from types import SimpleNamespace

import pytest
from starlette.exceptions import HTTPException
from tests.fixtures.configuration_change_drafts import (
    arguments_for,
    assert_only_draft_effects,
    read_arguments,
    revision_arguments,
    unchanged,
)
from tests.fixtures.configuration_change_reviews import (
    assert_correspondence,
    assert_only_tables,
    desired_successor,
    observation_arguments,
    retain_review,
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
from ai_support.domain import COOKIE
from ai_support.security import digest as session_digest

pytestmark = pytest.mark.local_network
connections = connections_fixture


@pytest.fixture
def trial(monkeypatch, request):
    declared_role_context(monkeypatch)
    return request.getfixturevalue("base_trial")


@pytest.fixture
def scenario(trial, monkeypatch):
    peer = ImportPeer(trial, monkeypatch)
    root = provision(trial)
    environment = trial.journal.original.expected_environment_id
    with review_protocol(trial.database, environment_id=environment) as protocol:
        arguments, bindings, _ = arguments_for(protocol, environment, peer.original)
        yield SimpleNamespace(
            trial=trial,
            peer=peer,
            root=root,
            protocol=protocol,
            arguments=arguments,
            bindings=bindings,
        )


async def first_draft(scenario, connections):
    s = scenario
    async with opened(s.trial, s.root, connections) as (owner, values):
        await import_desired(s.trial, s.peer, owner, values)
    async with opened(s.trial, s.root, connections) as (owner, _):
        return await owner.create_configuration_change_draft(**s.arguments)


async def revise(scenario, connections, draft, raw_intent, retry_key):
    s = scenario
    record = strict_json(draft.record_bytes, max_bytes=2 * 1024**2)
    async with opened(s.trial, s.root, connections) as (owner, _):
        return await owner.revise_configuration_change_draft(
            **revision_arguments(s.arguments, record, raw_intent, retry_key=retry_key)
        )


def test_exact_historical_and_identical_content_do_not_approve_draft_identity(
    scenario, connections
):
    s = scenario

    async def run():
        first = await first_draft(s, connections)
        same = await revise(
            s, connections, first, first.intent_bytes, "correspondence-same-revision-01"
        )
        async with opened(s.trial, s.root, connections) as (owner, _):
            other = await owner.create_configuration_change_draft(
                **{**s.arguments, "retry_key": "correspondence-other-draft-01"}
            )
        changed = await revise(
            s,
            connections,
            same,
            intent(s.peer.original, project_id=s.protocol.project, bindings=[]),
            "correspondence-changed-revision-01",
        )
        assert first.payload_bytes == same.payload_bytes == other.payload_bytes
        assert changed.payload_bytes != first.payload_bytes
        assert {
            row["binding"]["resource_kind"]
            for row in strict_json(first.payload_bytes)["spec"]["native_resource_reviews"]
        } == {"native_integration_profile", "repository_binding", "artifact_destination"}
        async with opened(s.trial, s.root, connections) as (owner, _):
            before_reads = unchanged(s.trial, s.root)
            read_calls = len(s.trial.journal.review.calls)
            for draft in (first, same, other):
                draft_record = strict_json(draft.record_bytes, max_bytes=2 * 1024**2)
                historical = await owner.read_configuration_change_draft(
                    **read_arguments(
                        s.arguments,
                        draft_record["change_id"],
                        revision=draft_record["revision"],
                    )
                )
                assert historical == draft
                record = strict_json(historical.record_bytes, max_bytes=2 * 1024**2)
                assert record["status"] == "draft" and record["review_request_ref"] is None
            assert unchanged(s.trial, s.root) == before_reads
            assert len(s.trial.journal.review.calls) == read_calls
        async with opened(s.trial, s.root, connections) as (owner, _):
            retained = await retain_review(s.trial, s.root, s.arguments, first)
            evidence_id = retained.receipt["evidence_artifact_id"]
            before = unchanged(s.trial, s.root)
            calls = len(s.trial.journal.review.calls)
            identities = []
            for draft in (first, same, other):
                observed = await owner.observe_configuration_change_review(
                    **observation_arguments(s.arguments, draft, evidence_id)
                )
                document = assert_correspondence(observed, draft, retained)
                identities.append((document["change_id"], document["revision"]))
            assert len(set(identities)) == 3
            with pytest.raises(ConfigurationDatabaseError):
                await owner.observe_configuration_change_review(
                    **observation_arguments(s.arguments, changed, evidence_id)
                )
            assert len(s.trial.journal.review.calls) == calls
            assert unchanged(s.trial, s.root) == before

    asyncio.run(run())


def test_correspondence_survives_genuine_successor_desired_import(scenario, connections):
    s = scenario

    async def run():
        draft = await first_draft(s, connections)
        async with opened(s.trial, s.root, connections) as (owner, values):
            retained = await retain_review(s.trial, s.root, s.arguments, draft)
            arguments = observation_arguments(
                s.arguments, draft, retained.receipt["evidence_artifact_id"]
            )
            first = await owner.observe_configuration_change_review(**arguments)
            assert_correspondence(first, draft, retained)
            before_source = unchanged(s.trial, s.root)
            desired_successor(s.trial, s.peer)
            assert unchanged(s.trial, s.root) == before_source
            successor = await import_desired(s.trial, s.peer, owner, values)
            assert successor.record["desired_revision"]["generation"] == 2
            desired = desired_state(s.trial)
            assert desired["heads"][0][:3] == (2, 2, None)
            assert len(desired["imports"]) == 2
            settled = unchanged(s.trial, s.root)
            assert (
                settled["all_application_rows"]["project_configuration_evidence"]
                == before_source["all_application_rows"]["project_configuration_evidence"]
            )
            calls = len(s.trial.journal.review.calls)
            historical = await owner.observe_configuration_change_review(**arguments)
            assert historical.metadata_bytes == first.metadata_bytes
            assert_correspondence(historical, draft, retained)
            assert unchanged(s.trial, s.root) == settled
            assert len(s.trial.journal.review.calls) == calls

    asyncio.run(run())


@pytest.mark.parametrize("mismatch", ["content", "target-base"])
def test_genuine_retained_review_can_be_outside_exact_correspondence(
    scenario, connections, mismatch
):
    s = scenario

    async def run():
        first = await first_draft(s, connections)
        selected = first
        if mismatch == "content":
            selected = await revise(
                s,
                connections,
                first,
                intent(s.peer.original, project_id=s.protocol.project, bindings=[]),
                "correspondence-negative-content-01",
            )
        async with opened(s.trial, s.root, connections) as (owner, _):
            retained = await retain_review(
                s.trial,
                s.root,
                s.arguments,
                selected,
                target_at_prior=mismatch != "target-base",
            )
            assert retained.review_evidence["review_status"] == "approved"
            before = unchanged(s.trial, s.root)
            calls = len(s.trial.journal.review.calls)
            with pytest.raises(ConfigurationDatabaseError):
                await owner.observe_configuration_change_review(
                    **observation_arguments(
                        s.arguments, first, retained.receipt["evidence_artifact_id"]
                    )
                )
            assert unchanged(s.trial, s.root) == before
            assert len(s.trial.journal.review.calls) == calls

    asyncio.run(run())


@pytest.mark.parametrize("role", ["integration-administrator", "credential-administrator"])
def test_correspondence_requires_both_current_grants(scenario, connections, role):
    s = scenario

    async def run():
        draft = await first_draft(s, connections)
        async with opened(s.trial, s.root, connections) as (owner, _):
            retained = await retain_review(s.trial, s.root, s.arguments, draft)
            arguments = observation_arguments(
                s.arguments, draft, retained.receipt["evidence_artifact_id"]
            )
            before = unchanged(s.trial, s.root)
            observed = await owner.observe_configuration_change_review(**arguments)
            assert_correspondence(observed, draft, retained)
            assert unchanged(s.trial, s.root) == before
            credentials.revoke(s.protocol, role)
            try:
                before = unchanged(s.trial, s.root)
                calls = len(s.trial.journal.review.calls)
                with pytest.raises(HTTPException) as denied:
                    await owner.observe_configuration_change_review(**arguments)
                assert denied.value.status_code == 403
                assert unchanged(s.trial, s.root) == before
                assert len(s.trial.journal.review.calls) == calls
            finally:
                credentials.grant(s.protocol, role)

    asyncio.run(run())


@pytest.mark.parametrize(
    "missing",
    ["change", "revision", "evidence", "tenant", "project"],
)
def test_missing_and_foreign_exact_records_do_not_disclose_history(scenario, connections, missing):
    s = scenario

    async def run():
        draft = await first_draft(s, connections)
        async with opened(s.trial, s.root, connections) as (owner, _):
            retained = await retain_review(s.trial, s.root, s.arguments, draft)
            arguments = observation_arguments(
                s.arguments, draft, retained.receipt["evidence_artifact_id"]
            )
            before = unchanged(s.trial, s.root)
            calls = len(s.trial.journal.review.calls)
            changes = {
                "change": {"change_id": str(uuid.uuid4())},
                "revision": {"revision": 999},
                "evidence": {"evidence_artifact_id": "missing-project-review"},
                "tenant": {"tenant_id": "foreign-tenant"},
                "project": {"application_project_id": "foreign-project"},
            }[missing]
            with pytest.raises(HTTPException) as denied:
                await owner.observe_configuration_change_review(**(arguments | changes))
            assert denied.value.status_code == 404
            assert unchanged(s.trial, s.root) == before
            assert len(s.trial.journal.review.calls) == calls

    asyncio.run(run())


@pytest.mark.parametrize("concurrent_operation", ["read-read", "read-revise"])
def test_concurrent_exact_reads_and_head_advance_preserve_historical_content(
    scenario, connections, concurrent_operation
):
    s = scenario

    async def run():
        draft = await first_draft(s, connections)
        async with (
            opened(s.trial, s.root, connections) as (left, _),
            opened(s.trial, s.root, connections) as (right, _),
        ):
            retained = await retain_review(s.trial, s.root, s.arguments, draft)
            arguments = observation_arguments(
                s.arguments, draft, retained.receipt["evidence_artifact_id"]
            )
            before = unchanged(s.trial, s.root)
            calls = len(s.trial.journal.review.calls)
            if concurrent_operation == "read-read":
                first, second = await asyncio.gather(
                    left.observe_configuration_change_review(**arguments),
                    right.observe_configuration_change_review(**arguments),
                )
                assert first.metadata_bytes == second.metadata_bytes
                assert_correspondence(first, draft, retained)
                assert unchanged(s.trial, s.root) == before
            else:
                record = strict_json(draft.record_bytes, max_bytes=2 * 1024**2)
                observed, revised = await asyncio.gather(
                    left.observe_configuration_change_review(**arguments),
                    right.revise_configuration_change_draft(
                        **revision_arguments(
                            s.arguments,
                            record,
                            intent(s.peer.original, project_id=s.protocol.project, bindings=[]),
                            retry_key="correspondence-concurrent-revise-01",
                        )
                    ),
                )
                assert_correspondence(observed, draft, retained)
                assert strict_json(revised.record_bytes, max_bytes=2 * 1024**2)["revision"] == 2
                assert_only_draft_effects(before, unchanged(s.trial, s.root))
                settled = unchanged(s.trial, s.root)
                assert_correspondence(
                    await left.observe_configuration_change_review(**arguments), draft, retained
                )
                assert unchanged(s.trial, s.root) == settled
            assert len(s.trial.journal.review.calls) == calls

    asyncio.run(run())


@pytest.mark.parametrize("fault", ["revoke", "expiry", "event-cancel", "task-cancel"])
def test_evidence_read_wait_rechecks_authority_and_joins_cancellation(
    scenario, connections, monkeypatch, fault
):
    s = scenario

    async def run():
        draft = await first_draft(s, connections)
        before = None
        completed_inner_assertions = False

        async def exercise():
            nonlocal before, completed_inner_assertions
            async with opened(s.trial, s.root, connections) as (owner, values):
                retained = await retain_review(s.trial, s.root, s.arguments, draft)
                arguments = observation_arguments(
                    s.arguments, draft, retained.receipt["evidence_artifact_id"]
                )
                before = unchanged(s.trial, s.root)
                calls = len(s.trial.journal.review.calls)
                with admin(s.trial) as blocker, monkeypatch.context() as fault_schedule:
                    # Block the actual evidence SELECT, not a current-head lookup.
                    blocker.execute(
                        "LOCK TABLE aep.project_configuration_evidence IN ACCESS EXCLUSIVE MODE"
                    )
                    expires = None
                    if fault == "expiry":
                        actual_refresh = owner._refresh

                        async def refresh_then_schedule_expiry():
                            nonlocal expires
                            # Fixture scheduling for this exact owner/request only:
                            # preserve the real refresh, then shorten the session
                            # before unchanged admission takes its FOR SHARE lock.
                            # Clock, product checks and SQL/custody deadlines
                            # stay unchanged.
                            await actual_refresh()
                            assert expires is None
                            assert owner._busy and owner._workers == {asyncio.current_task()}
                            session_hash = session_digest(arguments["request"].cookies[COOKIE])
                            with s.protocol.database.connect() as db:
                                credentials.scoped(db, s.protocol)
                                expires = db.execute(
                                    "UPDATE aep.sessions SET expires_at=clock_timestamp()+interval '1 second' "
                                    "WHERE tenant_id=%s AND session_hash=%s RETURNING expires_at",
                                    (s.protocol.tenant, session_hash),
                                ).fetchone()[0]
                                db.execute(
                                    "UPDATE aep.session_activity SET idle_expires_at=%s "
                                    "WHERE tenant_id=%s AND session_hash=%s",
                                    (expires, s.protocol.tenant, session_hash),
                                )
                            # Record exactly the declared fixture changes; every
                            # resulting row must remain unchanged by the product.
                            before["all_application_rows"]["sessions"] = s.trial.database.observe(
                                "SELECT row_to_json(t)::text FROM aep.sessions t "
                                "ORDER BY row_to_json(t)::text"
                            )
                            before["all_application_rows"]["session_activity"] = (
                                s.trial.database.observe(
                                    "SELECT row_to_json(t)::text FROM aep.session_activity t "
                                    "ORDER BY row_to_json(t)::text"
                                )
                            )

                        assert not owner._workers
                        fault_schedule.setattr(owner, "_refresh", refresh_then_schedule_expiry)
                    task = asyncio.create_task(
                        owner.observe_configuration_change_review(**arguments)
                    )
                    try:
                        await wait_blocked(
                            s.trial,
                            task,
                            owner._opened_connection.info.backend_pid,
                            blocker,
                            "%project_configuration_evidence%",
                        )
                        if fault == "revoke":
                            # Raw fixture DELETE, not supported product revocation:
                            # this does not acquire the tenant/session write guards.
                            credentials.revoke(s.protocol, "credential-administrator")
                            before["all_application_rows"]["role_assignments"] = (
                                s.trial.database.observe(
                                    "SELECT row_to_json(t)::text FROM aep.role_assignments t "
                                    "ORDER BY row_to_json(t)::text"
                                )
                            )
                        elif fault == "expiry":
                            assert expires is not None
                            # Real database time elapses during the evidence wait;
                            # this is scheduled shortened-session fault evidence,
                            # not unmodified natural full-session lifetime proof.
                            remaining = s.trial.database.observe(
                                "SELECT greatest(0,extract(epoch FROM (%s::timestamptz-clock_timestamp())))",
                                (expires,),
                            )[0][0]
                            await asyncio.sleep(float(remaining) + 0.05)
                        else:
                            worker = await observe_cancellation(
                                owner, values, task, task_cancel=fault == "task-cancel"
                            )
                            # Keep the lock until the product joins its SQL worker;
                            # fixture unlock must not pre-satisfy product cleanup.
                            expected = (
                                asyncio.CancelledError
                                if fault == "task-cancel"
                                else ConfigurationDatabaseError
                            )
                            with pytest.raises(expected):
                                await asyncio.wait_for(asyncio.shield(task), 10)
                            assert worker.done() and not owner._workers
                        blocker.rollback()
                        if fault in {"revoke", "expiry"}:
                            with pytest.raises(HTTPException) as denied:
                                await asyncio.wait_for(asyncio.shield(task), 10)
                            assert denied.value.status_code == (401 if fault == "expiry" else 403)
                    finally:
                        blocker.rollback()
                        await asyncio.gather(task, return_exceptions=True)
                assert len(s.trial.journal.review.calls) == calls
                completed_inner_assertions = True

        if fault == "event-cancel":
            # The shared event also cancels the outer borrowed custody. Its
            # terminal error remains observable after the operation is joined.
            with pytest.raises(ConfigurationDatabaseError) as error:
                await exercise()
            assert error.type is ConfigurationDatabaseError
        else:
            await exercise()
        assert completed_inner_assertions
        assert_only_tables(before, unchanged(s.trial, s.root))

    asyncio.run(run())
