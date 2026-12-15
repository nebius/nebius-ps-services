"""Offline receiver controls. Synthetic records cannot authenticate a peer or write a grant."""

import asyncio
import json
import pickle
from copy import copy, deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from ai_support.contracts import canonical_json
from ai_support.knowledge import grant_receiver as receiver
from ai_support.knowledge.corpus_grant_records import CorpusGrantError
from ai_support.knowledge.grant_admission_records import (
    PROJECT_REVISION,
    RECOVERY,
    TENANT_REVISION,
    digest,
)

START = datetime(2026, 1, 1, tzinfo=UTC)


class _Samples:
    elapsed = 0
    wall = START

    def __init__(self, records):
        self.admission = records["AdmissionOriginal"]
        self.decision = records["DecisionOriginal"]
        self.delivery = records["AuthorizationDelivery"]
        self.page = records["TailPage"]

    def advance(self, ms):
        self.elapsed += ms * 1_000_000
        self.wall += timedelta(milliseconds=ms)

    def start(self):
        return receiver._GrantAttempt(
            canonical_json(self.admission), canonical_json(self.admission["command"])
        )

    def decide(self, attempt, event=None, *, lifetime=2000):
        selectors = attempt.decision_request()
        decision = deepcopy(self.decision)
        decision.update(
            receiver_boot_id=selectors.receiver_boot_id,
            decision_nonce=selectors.decision_nonce,
            command_sha256=self.admission["command_sha256"],
            admission_sha256=digest(canonical_json(self.admission)),
            expires_at=(START + timedelta(milliseconds=lifetime)).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        )
        revision = self.admission[TENANT_REVISION] if event is None else event[TENANT_REVISION]
        decision["required_tail_cursor"].update(
            tenant_revision=revision,
            event_sha256=None if event is None else digest(canonical_json(event)),
        )
        decision["author_reference"].update(
            admission_sha256=decision["admission_sha256"],
            tenant_authorization_revision=revision,
            expires_at=decision["expires_at"],
        )
        return decision

    def watch(self):
        attempt = self.start()
        attempt.accept_decision(canonical_json(self.decide(attempt)))
        return attempt

    def event(self, revision=1, **updates):
        return {
            **self.delivery,
            "event_id": f"{revision:032x}",
            TENANT_REVISION: revision,
            "previous_tenant_authorization_revision": revision - 1,
            **updates,
        }

    def respond(self, attempt, *events, head=None, project_revision=0):
        request = attempt.tail_request()
        page = deepcopy(self.page)
        page.update(
            receiver_boot_id=request.receiver_boot_id,
            request_nonce=request.request_nonce,
            admission_sha256=request.admission_sha256,
            entries=list(events),
        )
        page["start_cursor"].update(
            tenant_revision=request.after_revision, event_sha256=request.after_event_digest
        )
        page["end_cursor"] = dict(page["start_cursor"])
        if events:
            page["end_cursor"].update(
                tenant_revision=events[-1][TENANT_REVISION],
                event_sha256=digest(canonical_json(events[-1])),
            )
        last = page["end_cursor"]["tenant_revision"]
        page["observed_tenant_revision"] = last if head is None else head
        page["complete"] = page["observed_tenant_revision"] == last
        page["admission_observation"].update(
            observation_id=request.request_nonce,
            tenant_authorization_revision=page["observed_tenant_revision"],
            project_authorization_revision=project_revision,
            original_human_sha256=self.admission["human_lease_sha256"],
        )
        return page


@pytest.fixture
def sample(monkeypatch):
    root = Path(__file__).resolve().parents[2]
    fixtures = json.loads((root / "docs/contracts/fixtures/domain.json").read_bytes())["fixtures"]
    s = _Samples(
        {
            r["definition"].removeprefix("CorpusGrant"): r["value"]
            for r in reversed(fixtures)
            if r["expected_valid"] and r["definition"].startswith("CorpusGrant")
        }
    )
    monkeypatch.setattr(receiver, "monotonic_ns", lambda: s.elapsed)
    monkeypatch.setattr(receiver, "_utc_now", lambda: s.wall)
    return s


def _deliver(attempt, page, *suspensions):
    return attempt.accept_page(
        canonical_json(page), tuple(map(canonical_json, page["entries"])), suspensions=suspensions
    )


def test_start_cursor_complete_cut_replay_and_unknown_commit(sample):
    async def run():
        sample.admission[TENANT_REVISION] = 17
        a = sample.start()
        assert a.qualified_for_runtime is False
        req = a.decision_request()
        assert req == a.decision_request()
        assert req.admission_id == sample.admission["admission_id"]
        assert req.admission_sha256 == digest(canonical_json(sample.admission))
        last = sample.event(19)
        wire = canonical_json(sample.decide(a, last))
        for _ in range(2):
            assert a.accept_decision(wire, cursor_delivery_bytes=canonical_json(last)) is None
        page = sample.respond(a, sample.event(18), head=19)
        assert page["start_cursor"]["tenant_revision"] == 17
        assert _deliver(a, page) is None
        assert a.phase == "watching"
        sample.advance(100)
        next_page = sample.respond(a, last, sample.event(20))
        assert next_page["start_cursor"] == page["end_cursor"]
        _deliver(a, next_page)
        assert a.phase == "caught_up"
        for replay in [page, next_page]:
            assert _deliver(a, replay) is None
        a.accept_decision(wire, cursor_delivery_bytes=canonical_json(last))
        assert a.mark_submission_unknown() is None
        assert a.phase == "observation_required"
        a.cancel()
        for operation in (a.tail_request, a.decision_request, a.mark_submission_unknown):
            with pytest.raises(CorpusGrantError):
                operation()
        assert a.phase == "observation_required"

    asyncio.run(run())


@pytest.mark.parametrize(
    "bad", ["command", "noncanonical", "purpose", "admission", "future", "expired"]
)
def test_admission_exact_original_only(sample, bad):
    async def run():
        command = canonical_json(sample.admission["command"])
        if bad == "command":
            command = canonical_json({**sample.admission["command"], "corpus_id": "other"})
        if bad == "noncanonical":
            command += b" "
        if bad == "purpose":
            sample.admission["purpose"] = "observe"
        if bad == "future":
            sample.wall -= timedelta(seconds=1)
        if bad == "expired":
            sample.advance(2000)
        with pytest.raises(CorpusGrantError):
            receiver._GrantAttempt(
                canonical_json(sample.admission) + (b" " if bad == "admission" else b""), command
            )

    asyncio.run(run())


def test_no_transfer_restore_or_caller_provided_authority(sample):
    with pytest.raises(CorpusGrantError):
        sample.start()

    async def run():
        a = sample.start()
        for copy_attempt in (copy, deepcopy, pickle.dumps, receiver._GrantAttempt.__getstate__):
            with pytest.raises(TypeError):
                copy_attempt(a)
        with pytest.raises(CorpusGrantError):
            a.__init__(
                canonical_json(sample.admission), canonical_json(sample.admission["command"])
            )
        with pytest.raises(TypeError):
            receiver._GrantAttempt(
                canonical_json(sample.admission),
                canonical_json(sample.admission["command"]),
                approved=True,
            )
        with pytest.raises(TypeError):
            a.decision_request(boot_id="supplied")
        with pytest.raises(TypeError):
            a.tail_request(now=0)
        with pytest.raises(TypeError):
            a.mark_submission_unknown(lambda: None)
        assert sample.admission["actor_user_id"] not in repr(a)
        request = a.decision_request()
        assert request.decision_nonce not in repr(request)
        with pytest.raises((TypeError, AttributeError)):
            request.decision_nonce = "0" * 32

        async def other_task():
            with pytest.raises(CorpusGrantError):
                a.decision_request()

        await asyncio.create_task(other_task())
        assert a.phase == "fenced"

    asyncio.run(run())


def test_new_instance_and_restart_have_no_replay_authority(sample, monkeypatch):
    async def run():
        a = sample.start()
        b = sample.start()
        one, two = a.decision_request(), b.decision_request()
        assert one.receiver_boot_id == two.receiver_boot_id
        assert one.decision_nonce != two.decision_nonce
        old = canonical_json(sample.decide(a))
        with pytest.raises(CorpusGrantError):
            b.accept_decision(old)
        pid = receiver.getpid()
        monkeypatch.setattr(receiver, "getpid", lambda: pid + 1)
        c = sample.start()
        assert c.decision_request().receiver_boot_id != one.receiver_boot_id
        for attempt in (a, b, c):
            with pytest.raises(CorpusGrantError):
                attempt.accept_decision(old)
            assert attempt.phase == "fenced"

    asyncio.run(run())


def test_task_cancellation_is_irreversible(sample):
    async def run():
        a = sample.watch()
        _deliver(a, sample.respond(a))
        asyncio.current_task().cancel()
        with pytest.raises(CorpusGrantError):
            a.mark_submission_unknown()
        assert a.phase == "fenced"
        with pytest.raises(asyncio.CancelledError):
            await asyncio.sleep(0)
        asyncio.current_task().uncancel()
        with pytest.raises(CorpusGrantError):
            a.mark_submission_unknown()

    asyncio.run(run())


@pytest.mark.parametrize("before", ["decision", "request", "pending", "complete"])
def test_cancel_or_outage_never_restarts(sample, before):
    async def run():
        a = sample.start() if before == "decision" else sample.watch()
        if before in ("pending", "complete"):
            page = sample.respond(a)
            if before == "complete":
                _deliver(a, page)
        a.cancel()
        assert a.phase == "cancelled"
        for operation in (a.decision_request, a.tail_request, a.mark_submission_unknown):
            with pytest.raises(CorpusGrantError):
                operation()
        if before in ("pending", "complete"):
            with pytest.raises(CorpusGrantError):
                _deliver(a, page)

    asyncio.run(run())


@pytest.mark.parametrize(
    "fault",
    [
        "decision_nonce",
        "receiver_boot_id",
        "command_sha256",
        "admission_id",
        "admission_sha256",
        RECOVERY,
        "purpose",
        "actor",
        "denied",
        "unavailable",
        "future",
        "unsolicited",
        "cursor",
        "denial_cursor",
    ],
)
def test_bad_decision_latches_before_watch(sample, fault):
    async def run():
        a = sample.start()
        event = (
            sample.event(1, effect="fence_project", denial_sha256="a" * 64)
            if fault in ("cursor", "denial_cursor")
            else None
        )
        value = sample.decide(a, event)
        if fault == "unsolicited":
            a = sample.start()
        elif fault in ("denied", "unavailable"):
            value.update(
                outcome=fault,
                reason="session_revoked" if fault == "denied" else "missing_original",
                author_reference=None,
                source_binding=None,
                required_tail_cursor=None,
                expires_at=value["created_at"],
            )
        elif fault == "future":
            value["created_at"] = value["author_reference"]["authorized_at"] = (
                "2026-01-01T00:00:01.000000Z"
            )
        elif fault == "actor":
            value["author_reference"]["actor_user_id"] = "other"
        elif event is None:
            value[fault] = "f" * len(value[fault])
        with pytest.raises(CorpusGrantError):
            a.accept_decision(
                canonical_json(value),
                cursor_delivery_bytes=canonical_json(event) if fault == "denial_cursor" else None,
            )
        assert a.phase == "fenced"
        with pytest.raises(CorpusGrantError):
            a.tail_request()

    asyncio.run(run())


@pytest.mark.parametrize("fault", ["decision", "cursor", "source", "peer"])
def test_exact_decision_binding_survives_retries(sample, fault):
    async def run():
        a = sample.start()
        value = sample.decide(a)
        a.accept_decision(canonical_json(value))
        if fault == "decision":
            value["decision_id"] = "0" * 32
        if fault == "source":
            value["source_binding"]["publication_id"] = "other"
        if fault == "peer":
            value["receiver_registration_revision"] += 1
        with pytest.raises(CorpusGrantError):
            a.accept_decision(
                canonical_json(value),
                cursor_delivery_bytes=canonical_json(sample.event()) if fault == "cursor" else None,
            )
        assert a.phase == "fenced"

    asyncio.run(run())


def test_lifetime_uses_original_start_and_cannot_renew(sample):
    async def run():
        a = sample.start()
        selectors = a.decision_request()
        sample.elapsed = 50_000_000
        assert selectors == a.decision_request()
        wire = canonical_json(sample.decide(a, lifetime=150))
        a.accept_decision(wire)
        _deliver(a, sample.respond(a))
        sample.elapsed = 149_999_999
        a.accept_decision(wire)
        assert a.phase == "caught_up"
        sample.elapsed += 1
        with pytest.raises(CorpusGrantError):
            a.mark_submission_unknown()
        assert a.phase == "expired"
        sample.elapsed = 0
        with pytest.raises(CorpusGrantError):
            a.accept_decision(wire)
        assert a.phase == "expired"

    asyncio.run(run())


@pytest.mark.parametrize("which", ["monotonic", "wall", "deadline", "reply"])
def test_time_changes_during_validation_close_the_attempt(sample, monkeypatch, which):
    async def run():
        a = sample.watch()
        sample.advance(30)
        page = sample.respond(a)
        parser = receiver.records.parse_tail_page

        def delayed(*args, **kwargs):
            result = parser(*args, **kwargs)
            if which == "monotonic":
                sample.elapsed -= 1
            if which == "wall":
                sample.wall -= timedelta(microseconds=1)
            if which == "deadline":
                sample.elapsed = 2_000_000_000
            if which == "reply":
                sample.wall = START + timedelta(seconds=2)
            return result

        monkeypatch.setattr(receiver.records, "parse_tail_page", delayed)
        with pytest.raises(CorpusGrantError):
            _deliver(a, page)
        assert a.phase == ("expired" if which in ("deadline", "reply") else "fenced")
        with pytest.raises(CorpusGrantError):
            a.mark_submission_unknown()

    asyncio.run(run())


def test_immediate_then_hundred_milliseconds_twenty_reads(sample):
    async def run():
        a = sample.watch()
        seen = set()
        for _ in range(20):
            page = sample.respond(a)
            assert page["request_nonce"] not in seen
            seen.add(page["request_nonce"])
            _deliver(a, page)
            _deliver(a, page)
            sample.advance(99)
            assert a.tail_request() is None
            assert a.phase == "caught_up"
            sample.advance(1)
        assert len(seen) == 20
        with pytest.raises(CorpusGrantError):
            a.tail_request()
        assert a.phase == "expired"

    asyncio.run(run())


@pytest.mark.parametrize("when", ["deciding", "pending", "due", "incomplete"])
def test_no_commit_from_partial_or_stale_watch(sample, when):
    async def run():
        a = sample.start() if when == "deciding" else sample.watch()
        if when == "pending":
            a.tail_request()
        elif when == "due":
            _deliver(a, sample.respond(a))
            sample.advance(100)
        elif when == "incomplete":
            _deliver(a, sample.respond(a, sample.event(), head=2))
        with pytest.raises(CorpusGrantError):
            a.mark_submission_unknown()
        assert a.phase == "fenced"

    asyncio.run(run())


def test_one_outstanding_request_and_nonce_reuse(sample, monkeypatch):
    async def run():
        a = sample.watch()
        a.tail_request()
        with pytest.raises(CorpusGrantError):
            a.tail_request()
        b = sample.watch()
        page = sample.respond(b)
        _deliver(b, page)
        sample.advance(100)
        monkeypatch.setattr(receiver, "token_hex", lambda _: page["request_nonce"])
        with pytest.raises(CorpusGrantError):
            b.tail_request()
        assert b.phase == "fenced"

    asyncio.run(run())


@pytest.mark.parametrize(
    "fault",
    [
        "request_nonce",
        "receiver_boot_id",
        "receiver_registration_id",
        "receiver_certificate_sha256",
        "peer_revision",
        "admission_id",
        "admission_sha256",
        RECOVERY,
        "observation_recovery",
        "source",
        "denied",
        "unavailable",
        "principal",
        "missing",
        "future",
        "gap",
        "empty",
        "foreign",
        "stale",
        "proof",
        "unrequested",
        "changed",
        "truncated",
        "oversized",
        "event_time",
    ],
)
def test_page_authority_and_delivery_proofs_fail_closed(sample, fault):
    async def run():
        a = sample.watch()
        event = sample.event()
        if fault == "foreign":
            event["tenant_id"] = "other"
        if fault == "gap":
            event = sample.event(2)
        if fault == "event_time":
            event["recorded_at"] = "2026-01-01T00:00:00.000001Z"
        page = sample.respond(a, head=1) if fault == "empty" else sample.respond(a, event)
        obs = page["admission_observation"]
        if fault == "peer_revision":
            page["receiver_registration_revision"] += 1
        elif fault == "observation_recovery":
            obs[RECOVERY] = "other"
        elif fault == "source":
            obs["original_human_sha256"] = "a" * 64
        elif fault in ("denied", "unavailable"):
            obs.update(
                outcome=fault, reason="session_revoked" if fault == "denied" else "missing_original"
            )
        elif fault == "principal":
            obs["principal_projection_sha256"] = None
        elif fault == "missing":
            del obs["provider_projection_sha256"]
        elif fault == "future":
            page["observed_at"] = obs["observed_at"] = "2026-01-01T00:00:01.000000Z"
        elif fault == "stale":
            page["complete"] = False
        elif fault == "unrequested":
            a = sample.watch()
        elif fault == "changed":
            _deliver(a, page)
            obs["session_projection_sha256"] = "f" * 64
        elif fault in page:
            page[fault] = "f" * len(page[fault])
        wire = canonical_json(page)
        evidence = tuple(map(canonical_json, page["entries"]))
        if fault == "proof":
            evidence = (canonical_json(sample.event(1, metadata_sha256="f" * 64)),)
        if fault == "truncated":
            evidence = ()
        if fault == "oversized":
            wire += b" " * 131072
        with pytest.raises(CorpusGrantError):
            a.accept_page(wire, evidence)
        assert a.phase == "fenced"
        with pytest.raises(CorpusGrantError):
            a.mark_submission_unknown()

    asyncio.run(run())


@pytest.mark.parametrize(
    "fault",
    [
        "head",
        "project",
        "time",
        "observation",
        "event_id",
        "old_nonce",
        "old_page",
        "start",
        "checkpoint",
    ],
)
def test_cross_page_history_cannot_be_replaced(sample, fault):
    async def run():
        a = sample.start()
        last = sample.event(3)
        if fault == "checkpoint":
            a.accept_decision(
                canonical_json(sample.decide(a, last)), cursor_delivery_bytes=canonical_json(last)
            )
            last["outbox_sha256"] = "f" * 64
        else:
            a.accept_decision(canonical_json(sample.decide(a)))
        sample.advance(5)
        first = sample.respond(a, sample.event(1), sample.event(2), head=4, project_revision=1)
        first["admission_observation"]["observed_at"] = first["observed_at"] = (
            "2026-01-01T00:00:00.004000Z"
        )
        _deliver(a, first)
        sample.advance(100)
        if fault == "event_id":
            last["event_id"] = first["entries"][0]["event_id"]
        page = sample.respond(
            a,
            last,
            head=3 if fault == "head" else 4,
            project_revision=0 if fault == "project" else 1,
        )
        if fault != "time":
            page["admission_observation"]["observed_at"] = page["observed_at"] = (
                "2026-01-01T00:00:00.104000Z"
            )
        if fault == "observation":
            page["admission_observation"]["observation_id"] = first["admission_observation"][
                "observation_id"
            ]
        if fault == "old_nonce":
            page["request_nonce"] = first["request_nonce"]
        if fault == "old_page":
            page = deepcopy(first)
            page["admission_observation"]["activity_projection_sha256"] = "d" * 64
        if fault == "start":
            page["start_cursor"] = first["start_cursor"]
        _deliver(a, first)
        with pytest.raises(CorpusGrantError):
            _deliver(a, page)
        assert a.phase == "fenced"

    asyncio.run(run())


@pytest.mark.parametrize(
    "effect,project,user,denied",
    [
        ("fence_tenant", None, None, True),
        ("fence_project", "project-shape", None, True),
        ("fence_principal", "project-shape", "actor-shape", True),
        ("fence_principal", None, "actor-shape", True),
        ("fence_project", "different", None, False),
        ("fence_principal", "different", "actor-shape", False),
        ("fence_principal", "project-shape", "other", False),
        ("fence_principal", None, "other", False),
    ],
)
def test_applicable_denial_wins_over_later_benign_change(sample, effect, project, user, denied):
    async def run():
        a = sample.watch()
        _deliver(a, sample.respond(a))
        sample.advance(100)
        event = sample.event(
            effect=effect,
            application_project_id=project,
            affected_user_id=user,
            family="tenant" if project is None else "project",
            denial_sha256="c" * 64,
        )
        page = sample.respond(a, event, sample.event(2))
        if denied:
            with pytest.raises(CorpusGrantError):
                _deliver(a, page)
            with pytest.raises(CorpusGrantError):
                _deliver(a, sample.respond(a, sample.event()))
            with pytest.raises(CorpusGrantError):
                a.mark_submission_unknown()
            assert a.phase == "fenced"
        else:
            _deliver(a, page)
            assert a.phase == "caught_up"

    asyncio.run(run())


def _suspension(sample, fault=None, *, sequence=1):
    event = sample.event(sequence)
    audit = dict(
        tenant_id=event["tenant_id"],
        event_id=event["event_id"],
        actor_id="manager",
        operation="change_project_lifecycle",
        outcome="succeeded",
        resource_id=event["application_project_id"],
        revision=3,
        occurred_at=START.isoformat(),
        changed_permissions=[],
    )
    metadata = dict(
        application_project_id=event["application_project_id"],
        previous_authorization_revision=4,
        authorization_revision=5,
        affected_user_ids=[],
        tenant_authorization_revision=sequence,
        previous_tenant_authorization_revision=sequence - 1,
    )
    receipt = dict(
        tenant_id=event["tenant_id"],
        application_project_id=event["application_project_id"],
        receipt_id="suspension",
        request_digest="7" * 64,
        requester_id="manager",
        expected_project_revision=3,
        expected_authorization_revision=5,
        state="suspended",
        bootstrap_assignment_ids=[],
        blocking_codes=[],
        operation="suspend",
    )
    if fault == "action":
        audit["operation"] = "remove"
    if fault == "outcome":
        audit["outcome"] = "failed"
    if fault == "permission":
        audit["changed_permissions"] = ["project.knowledge.manage"]
    if fault == "audit":
        audit["event_id"] = "9" * 32
    if fault == "metadata":
        metadata["previous_authorization_revision"] = 2
    if fault == "affected":
        metadata["affected_user_ids"] = ["actor-shape"]
    if fault == "tenant":
        receipt["tenant_id"] = "other"
    if fault == "project":
        receipt["application_project_id"] = "other"
    if fault == "actor":
        receipt["requester_id"] = "other"
    if fault == "receipt_id":
        receipt["receipt_id"] = "different"
    if fault == "failed":
        receipt["state"] = "failed"
    if fault == "operation":
        receipt["operation"] = "create"
    if fault == "blocked":
        receipt["blocking_codes"] = ["revision_conflict"]
    if fault == "assignments":
        receipt["bootstrap_assignment_ids"] = ["assignment"]
    if fault == "revision":
        receipt["expected_project_revision"] += 1
    if fault == "authorization":
        receipt["expected_authorization_revision"] += 1
    outbox = canonical_json(audit | metadata)
    proof = receiver._SuspensionOriginals(
        canonical_json(audit),
        canonical_json(metadata),
        outbox if fault != "outbox" else b"{}",
        outbox if fault != "denial" else b"{}",
        canonical_json(receipt) + (b" " if fault == "canonical" else b""),
    )
    event.update(
        audit_sha256=digest(proof.audit),
        metadata_sha256=digest(proof.metadata),
        outbox_sha256=digest(proof.outbox),
        denial_sha256=digest(proof.denial),
        suspension_receipt_id="suspension",
        suspension_receipt_sha256=digest(proof.receipt),
    )
    if fault and fault.endswith("_sha256"):
        event[fault] = "f" * 64
    return event, proof


def test_exact_suspension_retains_only_metadata_eligibility(sample):
    async def run():
        a = sample.watch()
        event, proof = _suspension(sample)
        page = sample.respond(a, event, project_revision=5)
        for _ in range(2):
            assert _deliver(a, page, proof) is None
        assert a.phase == "caught_up"
        assert event["denial_sha256"] == digest(proof.denial)
        with pytest.raises(CorpusGrantError):
            _deliver(a, page)
        assert a.phase == "fenced"

    asyncio.run(run())


@pytest.mark.parametrize(
    "fault",
    [
        "missing",
        "duplicate",
        "malformed",
        "canonical",
        "audit",
        "action",
        "outcome",
        "permission",
        "metadata",
        "affected",
        "outbox",
        "denial",
        "tenant",
        "project",
        "actor",
        "receipt_id",
        "failed",
        "operation",
        "blocked",
        "assignments",
        "revision",
        "authorization",
        "audit_sha256",
        "metadata_sha256",
        "outbox_sha256",
        "denial_sha256",
        "suspension_receipt_sha256",
        "older_observation",
    ],
)
def test_suspension_needs_matching_successful_originals_even_after_rehash(sample, fault):
    async def run():
        a = sample.watch()
        event, proof = _suspension(sample, fault)
        evidence = {"missing": (), "duplicate": (proof, proof), "malformed": (b"{}",)}.get(
            fault, (proof,)
        )
        page = sample.respond(a, event, project_revision=4 if fault == "older_observation" else 5)
        with pytest.raises(CorpusGrantError):
            _deliver(a, page, *evidence)
        assert a.phase == "fenced"

    asyncio.run(run())


def test_no_replay_equality_dispatch_or_unbounded_inputs(sample):
    class Impostor(bytes):
        def __eq__(self, other):
            raise AssertionError("unexpected dispatch")

    async def run():
        for bad in (Impostor(), bytearray(), None):
            a = sample.watch()
            page = sample.respond(a, sample.event())
            _deliver(a, page)
            with pytest.raises(CorpusGrantError):
                a.accept_page(canonical_json(page), (bad,))
            assert a.phase == "fenced"
        a = sample.watch()
        with pytest.raises(CorpusGrantError):
            _deliver(a, sample.respond(a, *(sample.event(i + 1) for i in range(33))))
        assert a.phase == "fenced"

    asyncio.run(run())


@pytest.mark.parametrize("which", ["delayed_start", "outstanding", "missed_interval"])
def test_missed_watch_slot_is_terminal(sample, which):
    async def run():
        a = sample.watch()
        if which == "delayed_start":
            sample.advance(100)
        else:
            page = sample.respond(a)
            if which == "outstanding":
                sample.advance(100)
                with pytest.raises(CorpusGrantError):
                    _deliver(a, page)
            else:
                _deliver(a, page)
                sample.advance(200)
        with pytest.raises(CorpusGrantError):
            a.tail_request()
        assert a.phase == "fenced"

    asyncio.run(run())


@pytest.mark.parametrize("what", ["cancel", "interrupt"])
def test_stop_during_parse_does_not_reopen(sample, monkeypatch, what):
    async def run():
        a = sample.watch()
        page = sample.respond(a)
        parser = receiver.records.parse_tail_page

        def stop(*args, **kwargs):
            if what == "interrupt":
                raise asyncio.CancelledError()
            a.cancel()
            return parser(*args, **kwargs)

        monkeypatch.setattr(receiver.records, "parse_tail_page", stop)
        with pytest.raises(asyncio.CancelledError if what == "interrupt" else CorpusGrantError):
            _deliver(a, page)
        assert a.phase in ("fenced", "cancelled")
        with pytest.raises(CorpusGrantError):
            a.mark_submission_unknown()

    asyncio.run(run())


def test_suspension_at_decision_cut_must_match_author_revision(sample):
    async def run():
        event, proof = _suspension(sample)
        assert sample.admission["application_project_id"] not in repr(proof)
        for revision in (4, 5, 6):
            a = sample.start()
            value = sample.decide(a, event)
            value["author_reference"][PROJECT_REVISION] = revision
            a.accept_decision(canonical_json(value), cursor_delivery_bytes=canonical_json(event))
            page = sample.respond(a, event, project_revision=max(5, revision))
            if revision != 5:
                with pytest.raises(CorpusGrantError):
                    _deliver(a, page, proof)
                assert a.phase == "fenced"
            else:
                _deliver(a, page, proof)
                assert a.phase == "caught_up"

    asyncio.run(run())


def test_delivery_and_receipt_identities_are_single_use(sample):
    async def run():
        event, proof = _suspension(sample)
        a = sample.watch()
        _deliver(a, sample.respond(a, event, project_revision=5), proof)
        sample.advance(100)
        request = a.tail_request()
        assert request.request_nonce not in repr(request)
        assert request.after_event_digest == digest(canonical_json(event))
        b = sample.watch()
        second = {
            **event,
            "event_id": "9" * 32,
            TENANT_REVISION: 2,
            "previous_tenant_authorization_revision": 1,
        }
        with pytest.raises(CorpusGrantError):
            _deliver(b, sample.respond(b, event, second, project_revision=5), proof, proof)
        assert b.phase == "fenced"

    asyncio.run(run())


def test_wall_clock_owner_uses_utc():
    assert receiver._utc_now().tzinfo is UTC


def test_foreign_project_suspension_still_requires_exact_proof(sample):
    async def run():
        sample.delivery["application_project_id"] = "different"
        event, proof = _suspension(sample)
        a = sample.watch()
        _deliver(a, sample.respond(a, event), proof)
        assert a.phase == "caught_up"
        b = sample.watch()
        with pytest.raises(CorpusGrantError):
            _deliver(b, sample.respond(b, event))
        assert b.phase == "fenced"

    asyncio.run(run())


def test_supplemental_proofs_are_bounded_and_structural(sample):
    async def run():
        event, proof = _suspension(sample)
        oversized = receiver._SuspensionOriginals(*(b" " * 16384 for _ in range(5)))
        for originals in (
            (oversized, oversized),
            (proof._replace(receipt=b" " * 16385),),
            (proof._replace(receipt=b'{"unexpected":"rejected"}'),),
            (proof._replace(audit=b"\xff"),),
        ):
            a = sample.watch()
            page = sample.respond(a, event, sample.event(2), project_revision=5)
            with pytest.raises(CorpusGrantError) as caught:
                _deliver(a, page, *originals)
            assert "rejected" not in str(caught.value)
            assert a.phase == "fenced"

    asyncio.run(run())


def test_full_page_at_limit_preserves_final_evidence(sample):
    async def run():
        a = sample.watch()
        page = sample.respond(a, *(sample.event(i + 1) for i in range(32)))
        _deliver(a, page)
        sample.advance(100)
        request = a.tail_request()
        assert request.after_revision == 32
        assert request.after_event_digest == digest(canonical_json(page["entries"][-1]))
        a.cancel()
        assert a.phase == "cancelled"

    asyncio.run(run())


@pytest.mark.parametrize("incomplete", [False, True])
def test_suspension_matches_previous_authorization_checkpoint(sample, incomplete):
    async def run():
        a = sample.watch()
        event, proof = _suspension(sample, sequence=2)
        first = sample.respond(
            a, sample.event(1), head=2 if incomplete else 1, project_revision=6 if incomplete else 5
        )
        _deliver(a, first)
        sample.advance(100)
        with pytest.raises(CorpusGrantError):
            _deliver(a, sample.respond(a, event, sample.event(3), project_revision=7), proof)
        assert a.phase == "fenced"

    asyncio.run(run())


def test_delays_cannot_move_the_watch_slots(sample):
    async def run():
        a = sample.watch()
        _deliver(a, sample.respond(a))
        sample.advance(199)
        _deliver(a, sample.respond(a))
        sample.advance(199)
        with pytest.raises(CorpusGrantError):
            a.tail_request()
        assert a.phase == "fenced"

    asyncio.run(run())


def test_response_must_finish_in_its_slot(sample, monkeypatch):
    async def run():
        a = sample.watch()
        page = sample.respond(a)
        parser = receiver.records.parse_tail_page

        def slow(*args, **kwargs):
            sample.advance(2)
            return parser(*args, **kwargs)

        monkeypatch.setattr(receiver.records, "parse_tail_page", slow)
        sample.advance(99)
        with pytest.raises(CorpusGrantError):
            _deliver(a, page)
        assert a.phase == "fenced"

    asyncio.run(run())
