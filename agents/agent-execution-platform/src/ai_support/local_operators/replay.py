"""Pure, bounded denial derivation; no observation or recovery authority."""

from dataclasses import asdict, dataclass, field

from ai_support.contracts import canonical_json, strict_json

from .inputs import LocalOperatorError, RuntimeScope, require, text
from .journal import (
    ZERO,
    JournalBinding,
    ObjectVersion,
    digest,
    full_scope,
    sha,
    validate_entry,
    validate_head,
    validate_pin,
)


@dataclass(frozen=True, slots=True)
class DenialProjection:
    """Immutable derived bytes, never authenticated observation or applied state."""

    raw: bytes

    def values(self):
        # Entry limits bound derivation. Repeated identifiers can make this
        # derived representation larger than the input-entry byte budget.
        return strict_json(self.raw, max_bytes=len(self.raw))


@dataclass(slots=True)
class _Enrollment:
    operator_id: str
    disclosed: bool = False
    abandoned: bool = False
    revoked_predecessor: bool = False
    committed_revision: int | None = None
    totp_counter_floor: int | None = None
    consumed_recovery_slots: set[int] = field(default_factory=set)

    def pending(self):
        require(not self.abandoned and not self.revoked_predecessor)
        require(self.committed_revision is None)

    def usable(self):
        require(not self.abandoned and not self.revoked_predecessor)


@dataclass(slots=True)
class _Operator:
    revision_floor: int = 0
    latest_committed_enrollment: str | None = None
    disable_revision_floor: int | None = None
    current_known: bool = False
    current: str | None = None
    disabled: bool = False

    def advance(self, revision):
        require(revision > self.revision_floor)
        self.revision_floor = revision


class _Reducer:
    def __init__(self):
        self.enrollments = {}
        self.operators = {}
        self.bootstraps, self.secret_uids, self.bootstrap_enrollments = {}, set(), set()

    def enrollment(self, enrollment_id, operator_id):
        row = self.enrollments.setdefault(enrollment_id, _Enrollment(operator_id))
        require(row.operator_id == operator_id)
        return row

    def consume(self, subject, operator, enrollment_id):
        subject.usable()
        require(not operator.disabled)
        require(not operator.current_known or operator.current == enrollment_id)

    def apply(self, fact):
        kind, operator_id, enrollment_id = (
            fact["kind"],
            fact["operator_id"],
            fact["enrollment_id"],
        )
        operator = self.operators.setdefault(operator_id, _Operator())
        subject = self.enrollment(enrollment_id, operator_id) if enrollment_id is not None else None
        if kind == "bootstrap_consumed":
            subject.pending()
            bootstrap, uid = fact["bootstrap_id"], fact["secret_uid"]
            require(bootstrap not in self.bootstraps and uid not in self.secret_uids)
            require(enrollment_id not in self.bootstrap_enrollments)
            self.bootstraps[bootstrap] = dict(
                bootstrap_id=bootstrap,
                secret_uid=uid,
                operator_id=operator_id,
                enrollment_id=enrollment_id,
            )
            self.secret_uids.add(uid)
            self.bootstrap_enrollments.add(enrollment_id)
        elif kind == "disclosure_claimed":
            subject.pending()
            require(not subject.disclosed)
            subject.disclosed = True
        elif kind == "enrollment_abandoned":
            subject.pending()
            subject.abandoned = True
        elif kind == "enrollment_committed":
            subject.pending()
            predecessor = fact["predecessor_enrollment_id"]
            require(predecessor != enrollment_id)
            require(not operator.current_known or operator.current == predecessor)
            if predecessor is not None:
                old = self.enrollment(predecessor, operator_id)
                old.usable()
                old.revoked_predecessor = True
            operator.advance(fact["account_revision"])
            subject.committed_revision = fact["account_revision"]
            operator.latest_committed_enrollment = enrollment_id
            operator.current_known, operator.current, operator.disabled = True, enrollment_id, False
        elif kind == "operator_disabled":
            require(not operator.disabled)
            require(not operator.current_known or operator.current == enrollment_id)
            if subject is not None:
                subject.usable()
            operator.advance(fact["account_revision"])
            operator.disable_revision_floor = fact["account_revision"]
            operator.current_known, operator.current, operator.disabled = True, enrollment_id, True
        elif kind == "totp_consumed":
            self.consume(subject, operator, enrollment_id)
            counter = fact["counter"]
            require(subject.totp_counter_floor is None or counter > subject.totp_counter_floor)
            subject.totp_counter_floor = counter
        else:
            require(kind == "recovery_slot_consumed")
            self.consume(subject, operator, enrollment_id)
            require(fact["slot"] not in subject.consumed_recovery_slots)
            subject.consumed_recovery_slots.add(fact["slot"])

    def projection(self):
        return {
            "bootstrap_associations": [self.bootstraps[k] for k in sorted(self.bootstraps)],
            "enrollments": [
                {
                    **asdict(row),
                    "enrollment_id": key,
                    "consumed_recovery_slots": sorted(row.consumed_recovery_slots),
                }
                for key, row in sorted(self.enrollments.items())
            ],
            "operators": [
                {
                    "operator_id": key,
                    "revision_floor": row.revision_floor,
                    "latest_committed_enrollment": row.latest_committed_enrollment,
                    "disable_revision_floor": row.disable_revision_floor,
                }
                for key, row in sorted(self.operators.items())
            ],
        }


def _exact(reference, raw, key):
    require(type(reference) is ObjectVersion and type(raw) is bytes)
    parsed = ObjectVersion.parse(asdict(reference), key)
    require(len(raw) == parsed.bytes and digest(raw) == parsed.sha256)
    return parsed


def derive_denials(
    scope, binding, *, pin, head, head_version, entries_descending, max_entries, max_bytes
):
    """Derive restrictions from supplied bytes, without authenticating their origin.

    The caller owns observation and provenance. No credentials, I/O, state
    application, successor authority or account enablement occur here.
    """
    try:
        require(type(max_entries) is int and 0 <= max_entries <= 4096)
        require(type(max_bytes) is int and 1 <= max_bytes <= 16 * 1024 * 1024)
        require(type(scope) is RuntimeScope and type(binding) is JournalBinding)
        for value in (
            scope.deployment_id,
            scope.environment_id,
            scope.recovery_generation,
            scope.namespace,
        ):
            text(value)
        sha(scope.profile_sha256)
        pinned = validate_pin(pin, scope, binding)
        _exact(head_version, head, binding.head_key(scope))
        cut = validate_head(head, scope, binding, pinned)
        require(cut["phase"] == "frozen" and cut["sequence"] <= max_entries)
        records, entry_bytes = [], 0
        reference, expected_hash = cut["entry"], cut["event_sha256"]
        entries = iter(entries_descending)
        for sequence in range(cut["sequence"], 0, -1):
            expected = ObjectVersion.parse(reference, binding.entry_key(scope, sequence))
            require(entry_bytes + expected.bytes <= max_bytes)
            pair = next(entries)
            require(type(pair) is tuple and len(pair) == 2)
            exact, raw = pair
            require(_exact(exact, raw, expected.key) == expected)
            entry = validate_entry(raw, scope, binding, sequence)
            require(entry["event_sha256"] == expected_hash)
            records.append(entry["record"])
            entry_bytes += len(raw)
            reference, expected_hash = entry["previous_entry"], entry["previous_sha256"]
        require(reference is None and expected_hash == ZERO)
        exhausted = object()
        require(next(entries, exhausted) is exhausted)
        reducer = _Reducer()
        for record in reversed(records):
            for fact in record["replay_facts"]:
                reducer.apply(fact)
        return DenialProjection(
            canonical_json(
                {
                    "format": "aep.local-journal-denials.v1",
                    "scope": full_scope(scope),
                    "initialization_pin_sha256": digest(pin),
                    "frozen_head": asdict(head_version),
                    "sequence": cut["sequence"],
                    "event_sha256": cut["event_sha256"],
                    "verified_entry_bytes": entry_bytes,
                    "limits": {"max_entries": max_entries, "max_bytes": max_bytes},
                    **reducer.projection(),
                    "source_history_complete": False,
                    "recovery_authorized": False,
                }
            )
        )
    except (ValueError, TypeError, KeyError, StopIteration, OverflowError, RecursionError):
        raise LocalOperatorError("Journal denial derivation rejected") from None
