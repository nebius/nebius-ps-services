"""Deterministic Case accounting on detached original data.

The transaction owner must supply the *entire* physical delta between its own
guarded captures and independently retained originals. Reconstructing a plan
here performs no reads, writes, grants, dispatch or installation. Even a valid
history cannot establish current authority or a successful execution.
"""

from __future__ import annotations

from dataclasses import dataclass, fields, replace
from threading import Event

from ai_support.contracts import canonical_json
from ai_support.deployment_control import case_verification_accounting as accounting
from ai_support.deployment_control import case_verification_observer as observer
from ai_support.deployment_control import case_verification_originals as originals
from ai_support.deployment_control.case_verification_records import (
    PROFILE,
    SCOPE,
    CaseVerificationPlan,
    CaseWorkerVerificationArtifact,
)
from ai_support.deployment_control.configuration_inputs import (
    CanonicalRecord,
    PublicationLoaderInputs,
    timestamp,
)
from ai_support.deployment_control.configuration_publication import ImportedConfiguration
from ai_support.deployment_control.configuration_verification import (
    CompletionReceipt,
    _application_budget_caps,
    _budget_identity,
)

from . import case_tail_records as records
from .c10_tail_records import C10Head, C10Tail, authority_record, capacity_totals
from .c10_tail_transitions import validate_history
from .case_tail_records import CaseHead, CaseReceipt, CaseTail
from .enrollment_records import (
    CLOSE_BYTES,
    CLOSE_ROWS,
    MAX_ROWS,
    decode,
    digest,
    encode,
    natural,
    operation_id,
    require,
    sha,
    utc6,
)


@dataclass(frozen=True, slots=True, repr=False)
class CaseBase:
    """Read-only prior commitments. A detached head alone is insufficient."""

    head: bytes
    operations: tuple[bytes, ...]
    tails: tuple[bytes, ...]

    def checked(self):
        require(type(self.operations) is tuple and type(self.tails) is tuple)
        parent = C10Head(self.head)
        validate_history(
            authority=authority_record(parent.record["authority"]),
            head=self.head,
            operations=self.operations,
            tails=self.tails,
        )
        return parent


@dataclass(frozen=True, slots=True, repr=False)
class CaseCommand:
    """Exactly the original inputs of one transition. No supplied totals."""

    transition: str
    operation_id: str
    imported: ImportedConfiguration | None = None
    original: originals.Originals | None = None
    grant: CanonicalRecord | None = None
    previous_usage: tuple[int, int, int] | None = None
    claim: bytes | None = None
    observation: bytes | None = None
    report: bytes | None = None
    receipt: bytes | None = None
    manifest: bytes | None = None
    revoked_at: str | None = None

    def __post_init__(self):
        operation_id(self.operation_id)
        action = self.transition
        require(type(action) is str and action in records.TRANSITIONS)
        expected = {
            "prepare": {"imported", "original"},
            "issue": {"grant"},
            "hold": set(),
            "claim": {"claim"},
            "unknown": {"observation", "report"},
            "complete": {"observation", "report", "receipt", "manifest"},
            "reconcile": {"receipt", "manifest"},
            "revoke": {"revoked_at"},
        }[action]
        if action == "issue" and self.previous_usage is not None:
            expected.add("previous_usage")
            require(type(self.previous_usage) is tuple and len(self.previous_usage) == 3)
            for value in self.previous_usage:
                natural(value)
        require({f.name for f in fields(self)[2:] if getattr(self, f.name) is not None} == expected)
        if action == "prepare":
            require(
                type(self.imported) is ImportedConfiguration
                and type(self.original) is originals.Originals
            )
            require(
                type(self.original.plan) is CaseVerificationPlan
                and type(self.original.original) is CanonicalRecord
                and type(self.imported.loader_inputs) is PublicationLoaderInputs
                and type(self.original.template) is bytes
                and type(self.original.policy) is bytes
                and natural(self.original.fence) > 0
            )
        if action == "issue":
            require(type(self.grant) is CanonicalRecord)
        if action == "revoke":
            utc6(self.revoked_at)
        for key, limit in (
            ("claim", records.CLAIM_LIMIT),
            ("observation", records.OBSERVATION_LIMIT),
            ("report", records.REPORT_LIMIT),
            ("receipt", records.RECEIPT_LIMIT),
            ("manifest", records.MANIFEST_LIMIT),
        ):
            if key in expected:
                raw = getattr(self, key)
                require(type(raw) is bytes and 0 < len(raw) <= limit)


@dataclass(frozen=True, slots=True, repr=False)
class CaseStep:
    command: CaseCommand
    source_before_sha256: str
    source_after_sha256: str
    changes: tuple

    def __post_init__(self):
        require(type(self.command) is CaseCommand and type(self.changes) is tuple)
        sha(self.source_before_sha256)
        sha(self.source_after_sha256)
        require(bool(self.changes) == (self.source_before_sha256 != self.source_after_sha256))
        if self.changes:
            records.witnesses(self.changes)


@dataclass(frozen=True, slots=True, repr=False)
class CasePlan:
    expected_head_sha256: str | None
    head: bytes
    appended_tails: tuple[bytes, ...]
    receipts: tuple[bytes, ...]
    replay: bool


@dataclass(frozen=True, slots=True, repr=False)
class _Position:
    original: originals.Originals
    grant: CanonicalRecord | None = None
    state: dict | None = None
    observation: bytes | None = None
    report: bytes | None = None
    tail: CaseTail | None = None
    latest_at: str | None = None


def _blob(raw, name="record"):
    return {name: raw, name + "_sha256": digest(raw)}


def _prepare(base, command):
    original, imported = command.original, command.imported
    plan = original.plan.record
    record = original.original.record
    selector = plan["selector"]
    require(selector["operation_id"] == command.operation_id)
    scope = base["authority"]["identity"]
    require(all(scope[k] == selector[k] for k in SCOPE[:2]))
    require(scope["recovery_generation"] == plan["recovery_generation"])
    require(digest(imported.canonical_bytes) == plan["import_sha256"])
    require(originals.derive(imported, selector, record["issuer"], record["data"]) == original)
    policy = decode(original.policy, 1024**2)
    authority = base["authority"]
    require(policy["window_id"] == authority["window_id"])
    require(
        utc6(authority["window_start"])
        < timestamp(plan["budget"]["deadline"])
        <= utc6(authority["window_end"]),
        "case_budget_window",
    )
    require(
        policy["deployment_id"] == selector["deployment_id"]
        and policy["tenant_id"] == selector["tenant_id"]
    )
    require(
        _budget_identity(policy, selector["environment_id"]) == plan["budget"]["root_ledger_id"]
    )
    key = {k: selector[k] for k in (*SCOPE[:2], "operation_id")}
    rows = (
        records.physical_change(
            records.ORIGINALS, None, {**key, **_blob(original.original.canonical_bytes)}
        ),
        records.physical_change(
            records.PLAN,
            None,
            {
                **key,
                **_blob(original.plan.canonical_bytes),
                "template_bytes": original.template,
                "template_sha256": digest(original.template),
                "context_sha256": original.context_sha256,
                "import_sha256": plan["import_sha256"],
                "generation": plan["desired_generation"],
            },
        ),
    )
    return _Position(original), rows


def _budget(command, original):
    record = command.grant
    value = record.record
    grant = value["grant"]
    limits = _application_budget_caps(decode(original.policy, 1024**2))
    budget = grant["budget"]
    old = command.previous_usage
    debit = budget["max_tokens"], budget["max_tool_calls"], budget["max_cost_microunits"]
    new = tuple(a + b for a, b in zip(old or (0, 0, 0), debit, strict=True))
    require(all(a <= b for a, b in zip(new, limits, strict=True)), "domain_enrollment_capacity")

    def project(amounts):
        return {
            "deployment_id": grant["deployment_id"],
            "root_ledger_id": budget["root_ledger_id"],
            "policy_sha256": value["policy_sha256"],
            **dict(zip(("max_tokens", "max_calls", "max_cost"), limits, strict=True)),
            **dict(zip(("tokens", "calls", "cost"), amounts, strict=True)),
        }

    return records.physical_change(
        records.BUDGET, None if old is None else project(old), project(new)
    )


def _grant_row(position):
    record, state = position.grant, position.state
    value = record.record
    grant = value["grant"]
    return {
        **{k: grant[k] for k in (*SCOPE[:2], "verification_id")},
        **_blob(record.canonical_bytes),
        "operation_id": value["operation_id"],
        "request_sha256": value["plan_sha256"],
        "generation": grant["desired_generation"],
        "root_ledger_id": grant["budget"]["root_ledger_id"],
        "reservation_id": grant["budget"]["reservation_id"],
        "reservation_revision": state["revision"],
        "reservation_request_sha256": state["request_sha256"],
        "reservation_operation_id": state["operation_id"],
        **{
            k: state[k]
            for k in (
                "state",
                "attempt_id",
                "claim_receipt",
                "settled_cost_microunits",
                "revoked_at",
            )
        },
    }


def _issue(current, command):
    require(current.grant is None)
    grant = command.grant
    accounting.validate_grant(grant)
    value = grant.record
    require(
        accounting.grant_for(
            current.original, value["grant"]["deployment_lock_id"], value["issued_at"]
        )
        == grant,
        "case_grant_substitution",
    )
    state = dict(
        state="issued",
        revision=1,
        request_sha256=None,
        operation_id=None,
        attempt_id=None,
        claim_receipt=None,
        settled_cost_microunits=None,
        revoked_at=None,
    )
    accounting.validate_state(grant, state)
    position = replace(current, grant=grant, state=state, latest_at=value["issued_at"])
    return position, (
        _budget(command, current.original),
        records.physical_change(records.GRANT, None, _grant_row(position)),
    )


def _evidence(position, command, claim):
    """A reconciliation keeps the immutable observation and adds only completion."""
    record, state = position.grant, position.state
    grant = record.record["grant"]
    key = {k: grant[k] for k in (*SCOPE[:2], "verification_id")}
    raw = position.observation
    report = CaseWorkerVerificationArtifact(position.report)
    observed = decode(raw, records.OBSERVATION_LIMIT)
    require(
        observer._render(position.original, record, claim, observed) == report,
        "case_observation_substitution",
    )
    if command.transition != "reconcile":
        yield records.physical_change(
            records.OBSERVATIONS,
            None,
            {
                **key,
                "attempt_id": state["attempt_id"],
                "operation_id": command.operation_id,
                **_blob(raw),
                **_blob(position.report, "report"),
            },
        )
    if command.transition != "unknown":
        receipt = CompletionReceipt(command.receipt)
        accounting._verify_receipt(record, state, receipt, report)
        require(
            accounting._manifest(record, state, raw, report) == command.manifest,
            "case_manifest_substitution",
        )
        yield records.physical_change(
            records.COMPLETION,
            None,
            {
                **key,
                "reservation_id": grant["budget"]["reservation_id"],
                **_blob(command.receipt),
                **_blob(position.report, "report"),
                **_blob(command.manifest, "artifacts"),
            },
        )


def _advance(current, command):
    action = command.transition
    old, record = current.state, current.grant
    require(old is not None and old["revoked_at"] is None, "case_transition_conflict")
    allowed = {
        "hold": "issued",
        "claim": "held",
        "unknown": "claimed",
        "complete": "claimed",
        "reconcile": "unknown",
    }
    require(action == "revoke" or allowed[action] == old["state"], "case_transition_conflict")
    state = {**old, "revision": old["revision"] + 1}
    if action == "hold":
        state.update(
            state="held",
            operation_id=command.operation_id,
            request_sha256=digest(canonical_json(record.record["fixture_manifest"])),
        )
    elif action == "claim":
        state.update(
            state="claimed",
            claim_receipt=command.claim,
            attempt_id=decode(command.claim, records.CLAIM_LIMIT)["attempt_id"],
        )
    elif action == "revoke":
        require(utc6(command.revoked_at) >= timestamp(current.latest_at), "case_revocation_stale")
        state["revoked_at"] = command.revoked_at
    elif action == "unknown":
        state["state"] = "unknown"
    else:
        state.update(state="completed", settled_cost_microunits=0)
    claim = accounting.validate_state(record, state)
    position = replace(current, state=state)
    if action == "claim":
        position = replace(position, latest_at=claim["claimed_at"])
    elif action == "unknown":
        position = replace(
            position, latest_at=CaseWorkerVerificationArtifact(command.report).record["observed_at"]
        )
    elif action in ("complete", "reconcile"):
        position = replace(
            position, latest_at=CompletionReceipt(command.receipt).record["completed_at"]
        )
    if action in ("unknown", "complete"):
        position = replace(position, observation=command.observation, report=command.report)
    rows = [records.physical_change(records.GRANT, _grant_row(current), _grant_row(position))]
    if action in ("unknown", "complete", "reconcile"):
        rows.extend(_evidence(position, command, claim))
    return position, tuple(sorted(rows, key=lambda item: item.relation))


def _project(base, current, command):
    if command.transition == "prepare":
        require(current is None, "case_transition_conflict")
        return _prepare(base, command)
    require(current is not None, "case_transition_conflict")
    if command.transition == "issue":
        position, rows = _issue(current, command)
        require(
            timestamp(position.latest_at) >= utc6(base["authority"]["window_start"]),
            "case_budget_window",
        )
        return position, rows
    return _advance(current, command)


def _cancel(event):
    require(type(event) is Event and not event.is_set(), "case_accounting_cancelled")


class _Fold:
    """Throwaway reconstruction. Nothing survives a rejected or cancelled batch."""

    def __init__(self, base, cancel_event):
        _cancel(cancel_event)
        require(type(base) is CaseBase)
        parent = base.checked()
        self.base = parent.record
        require(self.base["state"] == "enrolled", "domain_enrollment_closed")
        rows, size = capacity_totals(self.base)
        self.fixed = dict(
            schema_version=records.VERSION,
            profile=PROFILE,
            qualified_for_runtime=False,
            base_sha256=parent.digest,
        )
        self.head = None
        self.source = self.base["source_sha256"]
        self.anchor = parent.digest
        self.positions = {}
        self.receipts = {}
        self.physical = {}
        self.ids = set()
        self.prior_operations = set()
        self.root_policies = {}
        self.bound_verifications = {}
        for raw in base.tails:
            _cancel(cancel_event)
            tail = C10Tail(raw).record
            if tail["kind"] == "enrollment":
                continue
            identity = tail["body"]["request"]["identity"]
            if "operation_id" in identity:
                self.prior_operations.add(identity["operation_id"])
            if tail["kind"] == "c10":
                self.ids.add(("verification", identity["verification_id"]))
                self.ids.add(("reservation", identity["reservation_id"]))
                root = identity["root_ledger_id"]
                policy = identity["tenant_policy_sha256"]
                require(
                    self.root_policies.setdefault(root, policy) == policy,
                    "case_budget_policy_changed",
                )
                self.bound_verifications.setdefault(root, set()).add(identity["verification_id"])
        self.cancel = cancel_event
        self.values = dict(
            base_rows=rows - CLOSE_ROWS,
            base_bytes=size - CLOSE_BYTES,
            close_rows=CLOSE_ROWS,
            close_bytes=CLOSE_BYTES,
            source_rows=0,
            source_bytes=0,
            grant_count=self.base["c10_grant_count"],
            reserves=records.empty_reserve(),
        )

    def project(self, command):
        _cancel(self.cancel)
        require(type(command) is CaseCommand)
        command.__post_init__()
        require(command.operation_id not in self.prior_operations, "case_operation_conflict")
        if command.transition == "issue":
            root = command.grant.record["grant"]["budget"]["root_ledger_id"]
            # Every retained C10 grant used one call at issuance. Hold, claim,
            # revocation and completion are not additional debits or refunds.
            minimum = len(self.bound_verifications.get(root, ()))
            if minimum:
                require(
                    command.previous_usage is not None and command.previous_usage[1] >= minimum,
                    "case_missing_prior_budget",
                )
        return _project(self.base, self.positions.get(command.operation_id), command)

    def apply(self, step):
        require(type(step) is CaseStep)
        step.__post_init__()
        cmd = step.command
        op, action = cmd.operation_id, cmd.transition
        require(self.source == step.source_before_sha256, "case_source_stale")
        require((op, action) not in self.receipts, "case_transition_conflict")
        previous = self.positions.get(op)
        position, changes = self.project(cmd)
        require(step.changes == changes, "case_physical_delta")
        _cancel(self.cancel)
        before = previous.tail.record["reserve_after"] if previous else records.empty_reserve()
        if action == "prepare":
            after = records.preparation_reserve(position.original, changes)
        elif action == "issue":
            grant = position.grant.record["grant"]
            root = grant["budget"]["root_ledger_id"]
            policy = position.grant.record["policy_sha256"]
            require(
                self.root_policies.setdefault(root, policy) == policy, "case_budget_policy_changed"
            )
            for name, key in (
                ("verification", grant["verification_id"]),
                ("reservation", grant["budget"]["reservation_id"]),
            ):
                require((name, key) not in self.ids, "case_transition_conflict")
                self.ids.add((name, key))
            self.values["grant_count"] += 1
            after = records.issue_reserve(before, position.grant)
        else:
            after = records.consume(before, changes)
        for change in changes:
            key = change.relation, change.key
            if key in self.physical:
                require(self.physical[key] == change.before, "case_source_stale")
            self.physical[key] = change.after
            rows, size = change.growth
            self.values["source_rows"] += rows
            self.values["source_bytes"] += size
        for name in records.RESERVES:
            self.values["reserves"][name] += after[name] - before[name]
        sequence = len(self.receipts) + 1
        common = {**self.fixed, "sequence": sequence}
        witnesses = records.witnesses(changes)
        # Key is operation + transition, separate from the content hash. Every
        # actual changed cell, including immutable original bytes, contributes.
        command_hash = digest(
            encode([PROFILE, op, action, position.original.plan.digest, witnesses])
        )
        tail = CaseTail.from_record(
            {
                **common,
                "operation_id": op,
                "transition": action,
                "command_sha256": command_hash,
                "predecessor_sha256": self.anchor,
                "previous_operation_sha256": previous.tail.digest if previous else None,
                "source_before_sha256": self.source,
                "source_after_sha256": step.source_after_sha256,
                "changes": witnesses,
                "reserve_before": before,
                "reserve_after": after,
            }
        )
        self.anchor = tail.digest
        self.source = step.source_after_sha256
        self.head = CaseHead.from_record(
            {
                **common,
                **self.values,
                "source_sha256": self.source,
                "tail_sha256": self.anchor,
            }
        ).canonical_bytes
        self.positions[op] = replace(position, tail=tail)
        receipt = CaseReceipt.from_tail(tail).canonical_bytes
        self.receipts[op, action] = (cmd, receipt)
        _cancel(self.cancel)
        return tail.canonical_bytes, receipt


def _read(base, head, history, cancel_event):
    require(type(history) is tuple and len(history) <= MAX_ROWS)
    require(head is None if not history else type(head) is bytes)
    fold = _Fold(base, cancel_event)
    for pair in history:
        require(type(pair) is tuple and len(pair) == 2 and type(pair[1]) is bytes)
        step, raw = pair
        require(fold.apply(step)[0] == raw, "case_tail_changed")
    require(head == fold.head, "case_head_stale")
    _cancel(cancel_event)
    return fold


def validate_case_history(*, base, head, history, cancel_event):
    """Replay complete (CaseStep, canonical tail bytes) pairs against the parent."""
    _read(base, head, history, cancel_event)


def project_case_changes(*, base, head, history, command, cancel_event):
    """Expected changed rows for comparison with the owner's independent scan."""
    fold = _read(base, head, history, cancel_event)
    _, changes = fold.project(command)
    _cancel(cancel_event)
    return changes


def _plan(base, head, history, steps, cancel_event):
    fold = _read(base, head, history, cancel_event)
    tails, receipts = [], []
    replay = not steps[0].changes
    for step in steps:
        _cancel(cancel_event)
        require(type(step) is CaseStep and replay == (not step.changes), "case_partial_replay")
        step.__post_init__()
        cmd = step.command
        cmd.__post_init__()
        if replay:
            require(fold.source == step.source_before_sha256, "case_source_stale")
            retained = fold.receipts.get((cmd.operation_id, cmd.transition))
            require(retained is not None and retained[0] == cmd, "case_transition_conflict")
            receipts.append(retained[1])
        else:
            raw, receipt = fold.apply(step)
            tails.append(raw)
            receipts.append(receipt)
    if len(steps) > 1:
        # Renewal is an atomic three-step batch. No old reserve funds the new
        # operation and no partial retry may splice unrelated receipts.
        first, last = (fold.positions[step.command.operation_id] for step in (steps[0], steps[-1]))
        old, new = (x.original.plan.record["selector"] for x in (first, last))
        require(
            all(old[k] == new[k] for k in (*SCOPE, "registration_digest")), "case_renewal_scope"
        )
        require(
            timestamp(last.grant.record["issued_at"]) >= utc6(first.state["revoked_at"]),
            "case_renewal_stale",
        )
        sequence = [CaseReceipt(raw).record["sequence"] for raw in receipts]
        require(sequence == list(range(sequence[0], sequence[0] + 3)), "case_partial_replay")
    _cancel(cancel_event)
    return CasePlan(
        None if head is None else digest(head), fold.head, tuple(tails), tuple(receipts), replay
    )


def plan_case_transition(*, base, head, history, step, cancel_event):
    """Exact replay uses zero physical changes and returns the original receipt."""
    require(type(step) is CaseStep)
    return _plan(base, head, history, (step,), cancel_event)


def plan_case_renewal(*, base, head, history, revoke, prepare, issue, cancel_event):
    """Plan a revoke and fresh grant atomically, retaining prior liabilities."""
    steps = revoke, prepare, issue
    require(all(type(step) is CaseStep for step in steps))
    require(tuple(s.command.transition for s in steps) == ("revoke", "prepare", "issue"))
    require(
        revoke.command.operation_id != prepare.command.operation_id == issue.command.operation_id
    )
    return _plan(base, head, history, steps, cancel_event)
