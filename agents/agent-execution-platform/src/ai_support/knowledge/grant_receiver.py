"""Inert Knowledge receiver for one pending corpus-grant operation.

Only verifies correspondence between canonical records in a single task. A
matching peer tuple does not authenticate a transport. No routing, watcher,
durable consumption, receipt issuance, commit or authorization is exposed.
"""

from asyncio import current_task
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from os import getpid
from secrets import token_bytes, token_hex
from time import monotonic_ns
from typing import NamedTuple

from ai_support.contracts import canonical_json, strict_json
from ai_support.knowledge import grant_admission_records as records
from ai_support.knowledge.corpus_grant_records import _fail
from ai_support.knowledge.grant_admission_records import PROJECT_REVISION, TENANT_REVISION, digest

_BOOT_SEED = token_bytes(32)
_INTERVAL_NS = 100_000_000
_WINDOW_NS = 2_000_000_000
_MAX_READS = 20
_ACTIVE = {"deciding", "watching", "caught_up"}


def _utc_now():
    return datetime.now(UTC)


def _task():
    try:
        task = current_task()
    except RuntimeError:
        task = None
    if task is None or task.cancelling():
        _fail("sequence_conflict")
    return task


def _require(condition):
    if not condition:
        _fail("provenance_mismatch")


def _peer(record):
    return (
        record["receiver_registration_id"],
        record["receiver_registration_revision"],
        record["receiver_certificate_sha256"],
    )


class _DecisionRequest(NamedTuple):
    admission_id: str
    admission_sha256: str
    decision_nonce: str
    receiver_boot_id: str

    def __repr__(self):
        return "<DecisionRequest redacted>"


class _TailRequest(NamedTuple):
    admission_id: str
    admission_sha256: str
    after_revision: int
    after_event_digest: str | None
    receiver_boot_id: str
    request_nonce: str

    def __repr__(self):
        return "<TailRequest redacted>"


class _SuspensionOriginals(NamedTuple):
    """Additional journal bytes, in retained-denial order. No content permission."""

    audit: bytes
    metadata: bytes
    outbox: bytes
    denial: bytes
    receipt: bytes

    def __repr__(self):
        return "<SuspensionOriginals redacted>"


def _original(raw, name):
    value = strict_json(raw, max_bytes=16384, max_nodes=256)
    _require(canonical_json(value) == raw)
    return records._registry().validate(name, value)


def _check_suspension(row, proof):
    # Match the exact access.journal project projection and the successful
    # project_lifecycle.suspend_project result. Only the producer can prove
    # unique existence in its protected journal and receipt store.
    audit = _original(proof.audit, "AccessAuditEvent")
    receipt = _original(proof.receipt, "ProjectProvisioningReceipt")
    project = row["application_project_id"]
    revision = receipt["expected_authorization_revision"]
    _require(
        row["event_id"] == audit["event_id"]
        and row["tenant_id"] == audit["tenant_id"] == receipt["tenant_id"]
        and project == audit["resource_id"] == receipt["application_project_id"]
        and audit["operation"] == "change_project_lifecycle"
        and audit["outcome"] == "succeeded"
        and audit["changed_permissions"] == []
        and audit["actor_id"] == receipt["requester_id"]
        and type(audit["revision"]) is type(receipt["expected_project_revision"]) is int
        and type(revision) is int
        and audit["revision"] == receipt["expected_project_revision"] > 0
        and datetime.fromisoformat(audit["occurred_at"])
        <= datetime.fromisoformat(row["recorded_at"])
        and revision > 0
        and row["suspension_receipt_id"] == receipt["receipt_id"]
        and receipt["operation"] == "suspend"
        and receipt["state"] == "suspended"
        and receipt["blocking_codes"] == receipt["bootstrap_assignment_ids"] == []
    )
    metadata = {
        "application_project_id": project,
        "previous_authorization_revision": revision - 1,
        "authorization_revision": revision,
        "previous_tenant_authorization_revision": row["previous_tenant_authorization_revision"],
        TENANT_REVISION: row[TENANT_REVISION],
        "affected_user_ids": [],
    }
    _require(proof.metadata == canonical_json(metadata))
    _require(proof.denial == proof.outbox == canonical_json(audit | metadata))
    _require(
        digest(proof.audit) == row["audit_sha256"]
        and digest(proof.metadata) == row["metadata_sha256"]
        and digest(proof.outbox) == row["outbox_sha256"] == row["denial_sha256"]
        and digest(proof.receipt) == row["suspension_receipt_sha256"]
    )
    return revision


def _applies(event, admission):
    project = event["application_project_id"]
    effect = event["effect"]
    if effect == "retain":
        return False
    if effect == "fence_project":
        return project == admission["application_project_id"]
    if effect == "fence_principal":
        return (
            project in (None, admission["application_project_id"])
            and event["affected_user_id"] == admission["actor_user_id"]
        )
    return True


def _check_inputs(raw, deliveries, suspensions):
    # Compare only bounded, concrete immutable values, including on replay.
    _require(type(raw) is bytes and len(raw) <= 131072)
    _require(type(deliveries) is tuple and len(deliveries) <= 32)
    _require(type(suspensions) is tuple and len(suspensions) <= len(deliveries))
    for item in deliveries:
        _require(type(item) is bytes and len(item) <= 16384)
    size = len(raw)
    for proof in suspensions:
        _require(type(proof) is _SuspensionOriginals and len(proof) == 5)
        for item in proof:
            _require(type(item) is bytes and len(item) <= 16384)
            size += len(item)
    _require(size <= 131072)


class _GrantAttempt:
    """Local, synchronous transitions. Only the original asyncio task can advance."""

    qualified_for_runtime = False
    __slots__ = (
        "_task",
        "_pid",
        "_phase",
        "_started",
        "_deadline",
        "_wall",
        "_now",
        "_expires",
        "_raw",
        "_admission",
        "_selectors",
        "_requested",
        "_decision",
        "_peer",
        "_cut",
        "_checkpoints",
        "_cursor",
        "_last_delivery",
        "_head",
        "_project_revision",
        "_observed",
        "_recorded",
        "_next_read",
        "_pending",
        "_pages",
        "_events",
        "_observations",
        "_receipts",
        "_suspended_at",
    )

    def __init__(self, admission_bytes: bytes, command_bytes: bytes):
        if hasattr(self, "_started"):
            _fail("sequence_conflict")
        self._task = _task()
        self._pid = getpid()
        self._started = self._now = monotonic_ns()
        self._deadline = self._started + _WINDOW_NS
        self._wall = _utc_now()
        self._raw = admission_bytes
        self._admission = admission = records.parse_admission(admission_bytes)
        _require(
            type(command_bytes) is bytes and command_bytes == canonical_json(admission["command"])
        )
        self._expires = datetime.fromisoformat(admission["expires_at"])
        self._recorded = datetime.fromisoformat(admission["admitted_at"])
        _require(self._recorded <= self._wall)
        # A fork inherits the seed but has a distinct process boot identity.
        boot = digest(_BOOT_SEED + str(self._pid).encode("ascii"))[:32]
        self._selectors = _DecisionRequest(
            admission["admission_id"], digest(admission_bytes), token_hex(16), boot
        )
        self._requested = False
        self._decision = None
        self._pending = None
        self._cursor = admission[TENANT_REVISION]
        self._last_delivery = None
        self._pages = {}
        self._events = set()
        self._observations = set()
        self._receipts = set()
        self._suspended_at = {admission["application_project_id"]: admission[PROJECT_REVISION]}
        self._phase = "deciding"
        self._alive()

    def __reduce_ex__(self, protocol):
        raise TypeError("private grant attempt")

    def __getstate__(self):
        raise TypeError("private grant attempt")

    def _alive(self):
        if self._phase not in _ACTIVE:
            _fail("sequence_conflict")
        try:
            _require(getpid() == self._pid and _task() is self._task)
            now, wall = monotonic_ns(), _utc_now()
            _require(now >= self._now and wall >= self._wall)
            if now >= self._deadline or wall >= self._expires:
                self._phase = "expired"
                _fail("sequence_conflict")
            self._now, self._wall = now, wall
            if self._phase != "deciding" and now >= self._next_read:
                # An outstanding read missed its interval, or a whole read
                # slot was skipped. A later sample cannot fill that outage.
                _require(self._pending is None and now < self._next_read + _INTERVAL_NS)
                self._phase = "watching"
        except BaseException:
            if self._phase in _ACTIVE:
                self._phase = "fenced"
            raise

    @contextmanager
    def _transition(self):
        self._alive()
        try:
            yield
            self._alive()
        except (ValueError, TypeError, RecursionError, OverflowError, KeyError):
            if self._phase in _ACTIVE:
                self._phase = "fenced"
            _fail("provenance_mismatch")
        except BaseException:
            self._phase = "fenced"
            raise

    @property
    def phase(self) -> str:
        if self._phase in _ACTIVE:
            self._alive()
        return self._phase

    def cancel(self):
        """Abort on cancellation or outage. A submitted outcome stays unknown."""
        if self._phase in _ACTIVE:
            self._phase = "cancelled"

    def decision_request(self) -> _DecisionRequest:
        with self._transition():
            _require(self._phase == "deciding")
            self._requested = True
            return self._selectors

    def accept_decision(self, raw: bytes, *, cursor_delivery_bytes: bytes | None = None):
        with self._transition():
            _require(self._requested and type(raw) is bytes)
            _require(cursor_delivery_bytes is None or type(cursor_delivery_bytes) is bytes)
            if self._decision is not None:
                _require(self._decision == (raw, cursor_delivery_bytes))
                return
            value = records.parse_decision(
                raw, self._raw, cursor_delivery_bytes=cursor_delivery_bytes
            )
            _require(value["decision_nonce"] == self._selectors.decision_nonce)
            _require(value["receiver_boot_id"] == self._selectors.receiver_boot_id)
            _require(value["outcome"] == "allowed")
            self._observed = datetime.fromisoformat(value["created_at"])
            self._expires = datetime.fromisoformat(value["expires_at"])
            _require(self._observed <= self._wall)
            duration_us = (self._expires - self._observed) // timedelta(microseconds=1)
            self._deadline = min(self._deadline, self._started + duration_us * 1000)
            if cursor_delivery_bytes is not None:
                event = records.parse_delivery(cursor_delivery_bytes)
                _require(not _applies(event, self._admission))
                _require(
                    self._recorded <= datetime.fromisoformat(event["recorded_at"]) <= self._observed
                )
            self._decision = raw, cursor_delivery_bytes
            self._peer = _peer(value)
            self._head = self._cut = value["required_tail_cursor"]["tenant_revision"]
            self._project_revision = value["author_reference"][PROJECT_REVISION]
            self._checkpoints = [(self._cut, self._project_revision)]
            _require(self._phase == "deciding")
            self._next_read = self._now
            self._phase = "watching"

    def tail_request(self) -> _TailRequest | None:
        """Issue one selector on the immediate or next 100-ms read. Never renew."""
        with self._transition():
            _require(self._decision is not None and self._pending is None)
            if self._now < self._next_read:
                return None
            _require(len(self._pages) < _MAX_READS)
            nonce = token_hex(16)
            _require(nonce not in self._pages and nonce != self._selectors.decision_nonce)
            request = _TailRequest(
                self._selectors.admission_id,
                self._selectors.admission_sha256,
                self._cursor,
                None if self._last_delivery is None else digest(self._last_delivery),
                self._selectors.receiver_boot_id,
                nonce,
            )
            self._pending = nonce
            # Late requests consume the remainder of their original slot.
            self._next_read += _INTERVAL_NS
            return request

    def accept_page(
        self,
        raw: bytes,
        delivery_bytes: tuple[bytes, ...],
        *,
        suspensions: tuple[_SuspensionOriginals, ...] = (),
    ):
        with self._transition():
            _check_inputs(raw, delivery_bytes, suspensions)
            supplied = (raw, delivery_bytes, suspensions)
            if supplied in self._pages.values():
                return
            _require(self._pending is not None)
            page = records.parse_tail_page(
                raw,
                self._raw,
                delivery_bytes=delivery_bytes,
                start_delivery_bytes=self._last_delivery,
            )
            _require(page["request_nonce"] == self._pending)
            _require(
                page["receiver_boot_id"] == self._selectors.receiver_boot_id
                and _peer(page) == self._peer
            )
            _require(page["start_cursor"]["tenant_revision"] == self._cursor)
            observation = page["admission_observation"]
            observed = datetime.fromisoformat(page["observed_at"])
            _require(self._observed <= observed <= self._wall)
            _require(page["observed_tenant_revision"] >= self._head)
            _require(observation["outcome"] == "allowed")
            _require(observation["observation_id"] not in self._observations)
            _require(observation[PROJECT_REVISION] >= self._project_revision)
            _require(page["complete"] or delivery_bytes)
            self._checkpoints.append(
                (page["observed_tenant_revision"], observation[PROJECT_REVISION])
            )
            self._check_entries(page, delivery_bytes, suspensions, observed)
            # Parsing must finish before the pending request's slot closes.
            self._alive()
            _require(self._phase == "watching")
            self._head = page["observed_tenant_revision"]
            self._observed = observed
            self._project_revision = observation[PROJECT_REVISION]
            self._observations.add(observation["observation_id"])
            self._cursor = page["end_cursor"]["tenant_revision"]
            if delivery_bytes:
                self._last_delivery = delivery_bytes[-1]
            self._pages[self._pending] = supplied
            self._pending = None
            if page["complete"]:
                _require(self._cursor >= self._cut)
                self._phase = "caught_up"

    def _check_entries(self, page, deliveries, suspensions, observed):
        proofs = iter(suspensions)
        for event, raw in zip(page["entries"], deliveries, strict=True):
            _require(event["event_id"] not in self._events)
            self._events.add(event["event_id"])
            recorded = datetime.fromisoformat(event["recorded_at"])
            _require(self._recorded <= recorded <= observed)
            self._recorded = recorded
            if event[TENANT_REVISION] == self._cut:
                _require(raw == self._decision[1])
            _require(not _applies(event, self._admission))
            if event["suspension_receipt_id"] is not None:
                proof = next(proofs, None)
                _require(proof is not None)
                project = event["application_project_id"]
                key = (project, event["suspension_receipt_id"])
                _require(key not in self._receipts)
                revision = _check_suspension(event, proof)
                _require(revision > self._suspended_at.get(project, 0))
                if project == self._admission["application_project_id"]:
                    # An incomplete page may announce a head whose event
                    # arrives later. Retain all cuts for this bounded attempt.
                    for tenant_cut, project_cut in self._checkpoints:
                        if event[TENANT_REVISION] == tenant_cut:
                            _require(revision == project_cut)
                        elif event[TENANT_REVISION] < tenant_cut:
                            _require(revision <= project_cut)
                        else:
                            _require(revision > project_cut)
                self._receipts.add(key)
                self._suspended_at[project] = revision
        _require(next(proofs, None) is None)

    def mark_submission_unknown(self):
        """One-way model of a lost commit result. No write or retry capability."""
        self._alive()
        if self._phase != "caught_up":
            self._phase = "fenced"
            _fail("sequence_conflict")
        self._phase = "observation_required"
