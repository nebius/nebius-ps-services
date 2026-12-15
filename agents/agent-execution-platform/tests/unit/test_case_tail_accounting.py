"""Detached Case accounting controls. No publication, issuer, observer process or SQL."""

from dataclasses import replace
from threading import Event

import pytest
from tests.unit.test_c10_tail_transitions import History
from tests.unit.test_case_verification_records import documents

from ai_support.contracts import canonical_json
from ai_support.deployment_control import case_verification_accounting as accounting
from ai_support.deployment_control import case_verification_originals as originals
from ai_support.deployment_control.case_verification_records import CaseVerificationPlan
from ai_support.deployment_control.configuration_inputs import CanonicalRecord, timestamp
from ai_support.deployment_control.configuration_publication import ImportedConfiguration
from ai_support.domain_budgets import case_tail_records as records
from ai_support.domain_budgets import case_tail_transitions as ledger
from ai_support.domain_budgets.c10_tail_records import C10Head, capacity_totals
from ai_support.domain_budgets.enrollment_records import (
    HEAD_BYTES,
    MAX_BYTES,
    MAX_ROWS,
    RECORD_BYTES,
    EnrollmentError,
    decode,
    digest,
    encode,
)

NOW = "2026-12-13T12:00:00.000000Z"
REVOKED = "2026-12-13T12:00:05.000000Z"


def test_case_v4_never_reinterprets_v3_metadata():
    archived = History().plan.head
    with pytest.raises(EnrollmentError):
        records.CaseHead(archived)
    assert C10Head(archived).record["schema_version"] == 3
    assert records.VERSION == 4


def test_current_producer_still_refuses_new_effects():
    with pytest.raises(ValueError, match="case_source_participant_unavailable"):
        accounting.require_participant()
    assert records.OBSERVATION_LIMIT == 8 * 1024**2
    assert records.REPORT_LIMIT == 256 * 1024
    assert records.ORIGINAL_LIMIT == 512 * 1024


@pytest.fixture
def commands(monkeypatch):
    """Only the import/worker and wire-transport boundaries are synthetic.

    Use a blocked four-call result so even the terminal path never asserts
    successful qualification, execution or authority.
    """
    from ai_support.deployment_control import case_verification_observer as observer
    from ai_support.deployment_control.configuration_inputs import PublicationLoaderInputs

    policy = {
        "deployment_id": "deployment",
        "tenant_id": "tenant",
        "policy_id": "policy",
        "window_id": "window",
        "dimensions": [
            {"dimension": k, "domain_allocations": {"application_db": 1000}}
            for k in ("tokens", "tool_calls", "cost_microunits")
        ],
    }
    imported = ImportedConfiguration(b"{}", b"{}", b"{}", (), PublicationLoaderInputs(b"{}"), ())
    declared = {}

    def synthetic_derive(value, selector, issuer, data):
        expected = declared[selector["operation_id"]]
        assert value == imported and expected.plan.record["issuer"] == issuer
        assert data == expected.original.record["data"]
        return expected

    def synthetic_trace(raw, attempt, config, start, end):
        assert raw == b"fixture" and start == end and config["observer"] == "observer"
        return {"calls": [{"response": "AQ==", "matched": False} for _ in range(4)], "joined": True}

    monkeypatch.setattr(originals, "derive", synthetic_derive)
    monkeypatch.setattr(observer, "_transcript", synthetic_trace)

    def build(op="one", previous_usage=None):
        selector, issuer, fixture, plan, _ = documents()
        selector.update(operation_id=op, expected_import_sha256=digest(b"{}"))
        plan["import_sha256"] = selector["expected_import_sha256"]
        plan["budget"].update(
            root_ledger_id=ledger._budget_identity(policy, "environment"),
            reservation_id="reservation-" + op,
        )
        projected = CaseVerificationPlan.from_record(plan)
        workload = {k: {"uid": k} for k in ("namespace", "deployment", "replica_set", "pod")}
        temporal = {"bindings": [{"workload_id": "worker", "certificate_sha256": "a" * 64}]}
        data = {
            "enrollment": {
                **workload,
                "release_manifest_digest": "b" * 64,
                "worker_build_id": "build",
            },
            "evidence": {
                "certificate_sha256": "c" * 64,
                "worker_after": {"observed_image_id": "image"},
            },
            "observer_config": {"worker": "worker", "observer": "observer"},
            "temporal_policy": temporal,
        }
        retained = CanonicalRecord(
            encode(
                {
                    "schema_version": 1,
                    "issuer": issuer,
                    "fixture": fixture,
                    "registration": {
                        "deployment_id": "deployment",
                        "environment_id": "environment",
                        "configuration_digest": "a" * 64,
                        "release_manifest_digest": "b" * 64,
                    },
                    "data": data,
                }
            )
        )
        original = originals.Originals(projected, retained, b"{}", encode(policy), 1)
        declared[op] = original
        grant = accounting.grant_for(original, "lease", NOW)
        state = dict(
            state="held",
            revision=2,
            operation_id=op,
            request_sha256=digest(encode(fixture)),
            attempt_id=None,
            claim_receipt=None,
            revoked_at=None,
            settled_cost_microunits=None,
        )
        instant = "2026-12-13T12:00:01.000000Z"
        claim = accounting.claim_for(grant, state, timestamp(instant))
        state.update(
            state="claimed", revision=3, attempt_id=claim["attempt_id"], claim_receipt=encode(claim)
        )
        startup = {
            "worker_tls": {
                "workload_id": "worker",
                "certificate_sha256": "a" * 64,
                "registration_certificate_sha256": "c" * 64,
                "connected_at": instant,
            },
            "kubernetes_binding": {
                **workload,
                "observed_image_id": "image",
                "observed_at": instant,
            },
            "installed_entrypoint": {
                "pod_uid": "pod",
                "release_manifest_digest": "b" * 64,
                "worker_build_id": "build",
                "executable_sha256": "d" * 64,
                "installed_sha256": "d" * 64,
                "temporal_policy_sha256": digest(encode(temporal)),
                "observed_at": instant,
            },
        }
        observation = dict(
            schema_version=1,
            plan_sha256=projected.digest,
            grant_sha256=grant.digest,
            claim_sha256=digest(encode(claim)),
            started_at=instant,
            observed_at=instant,
            startup=startup,
            transcript="fixture",
        )
        report = observer._render(original, grant, claim, observation)
        assert report.record["status"] == "blocked"
        raw = canonical_json(observation)
        observed = {"observation": raw, "report": report.canonical_bytes}
        manifest = accounting._manifest(grant, state, raw, report)

        def terminal(current):
            return {
                "receipt": accounting._receipt(
                    grant, current, report, timestamp(instant)
                ).canonical_bytes,
                "manifest": manifest,
            }

        return {
            k: ledger.CaseCommand(k, op, **v)
            for k, v in {
                "prepare": dict(original=original, imported=imported),
                "issue": dict(grant=grant, previous_usage=previous_usage),
                "hold": {},
                "claim": dict(claim=state["claim_receipt"]),
                "unknown": observed,
                "complete": {**observed, **terminal(state)},
                "reconcile": terminal({**state, "state": "unknown", "revision": 4}),
                "revoke": dict(revoked_at=REVOKED),
            }.items()
        }

    return build


class Book:
    """Test-only memory of calculated deltas, never a scanner or a writer."""

    def __init__(self, rows=10, size=1000, bindings=()):
        initial = History(source=dict(sha256="a" * 64, rows=rows, bytes=size), bindings=bindings)
        self.base = initial.plan.head
        self.operations = tuple(initial.operations)
        self.tails = tuple(initial.tails)
        self.head = None
        self.history = ()
        self.cancel = Event()

    def args(self):
        return dict(
            base=ledger.CaseBase(self.base, self.operations, self.tails),
            head=self.head,
            history=self.history,
            cancel_event=self.cancel,
        )

    @property
    def value(self):
        return records.CaseHead(self.head).record

    @property
    def capacity(self):
        return records.capacity(self.value)

    def step(self, cmd, replay=False):
        before = (
            self.value["source_sha256"] if self.head else C10Head(self.base).record["source_sha256"]
        )
        rows = () if replay else ledger.project_case_changes(**self.args(), command=cmd)
        after = before if replay else digest(encode([before, records.witnesses(rows)]))
        return ledger.CaseStep(cmd, before, after, rows)

    def apply(self, cmd):
        step = self.step(cmd)
        plan = ledger.plan_case_transition(**self.args(), step=step)
        assert plan.expected_head_sha256 == (digest(self.head) if self.head else None)
        assert len(plan.appended_tails) == len(plan.receipts) == 1 and not plan.replay
        self.head = plan.head
        self.history += ((step, plan.appended_tails[0]),)
        receipt = records.CaseReceipt(plan.receipts[0]).record
        assert receipt["qualified_for_runtime"] is False
        assert receipt["tail_sha256"] == digest(plan.appended_tails[0])
        return step

    def run(self, cmds, *order):
        for key in order:
            self.apply(cmds[key])
        return self


@pytest.mark.parametrize("route", [("complete",), ("unknown", "reconcile")])
def test_exact_full_chain_receipts_and_no_unused_reserve_refund(commands, route):
    cmds = commands()
    b = Book().run(cmds, "prepare", "issue")
    prior = b.capacity
    assert b.value["reserves"]["tail_rows"] == 5
    assert b.value["reserves"]["observation_rows"] == 1
    assert b.value["reserves"]["completion_rows"] == 1
    for action in ("hold", "claim", *route, "revoke"):
        step = b.apply(cmds[action])
        assert {r.relation for r in step.changes} == records.TRANSITIONS[action]
        assert b.capacity == prior
    assert b.value["reserves"]["observation_rows"] == b.value["reserves"]["completion_rows"] == 0
    assert b.value["reserves"]["tail_rows"] == (1 if len(route) == 1 else 0)
    ledger.validate_case_history(**b.args())
    for step, tail in b.history:
        plan = ledger.plan_case_transition(**b.args(), step=b.step(step.command, replay=True))
        assert plan.replay and plan.head == b.head and not plan.appended_tails
        assert plan.receipts == (
            records.CaseReceipt.from_tail(records.CaseTail(tail)).canonical_bytes,
        )


def test_projection_lengths_include_typed_keys_digests_copied_report_and_manifest(commands):
    c = commands()
    b = Book()
    base = capacity_totals(C10Head(b.base).record)
    prepare = b.apply(c["prepare"])
    actual = {r.relation: r.after[1] for r in prepare.changes}
    plan = c["prepare"].original
    keys = len(b"deploymentenvironmentone")
    assert actual[records.ORIGINALS] == keys + len(plan.original.canonical_bytes) + 64
    assert (
        actual[records.PLAN]
        == keys + len(plan.plan.canonical_bytes) + len(plan.template) + 4 * 64 + 1
    )
    assert b.capacity == (
        base[0] + 4,
        base[1]
        + HEAD_BYTES
        + RECORD_BYTES
        + 2 * keys
        + records.ORIGINAL_LIMIT * 2
        + 64 * 5
        + 16
        + records.PLAN_LIMIT,
    )
    issue = b.apply(c["issue"])
    assert b.value["close_rows"] == 2 and b.value["close_bytes"] == 96 * 1024
    grant = c["issue"].grant.record["grant"]
    identifiers = sum(
        len(grant[k].encode()) for k in ("deployment_id", "environment_id", "verification_id")
    )
    reserve = b.value["reserves"]
    assert reserve["observation_bytes"] == identifiers + 3 + 128 + 8 * 1024**2 + 256 * 1024 + 128
    assert (
        reserve["completion_bytes"]
        == identifiers + len("reservation-one") + 9 * 1024**2 + 256 * 1024 + 192
    )
    assert reserve["grant_bytes"] == 64 + 3 + 128 + 65536 + 5 + 15 + 16 + 27
    assert reserve["tail_rows"] == 5
    assert all(row.before is None for row in issue.changes)
    b.run(c, "hold", "claim")
    step = b.apply(c["complete"])
    actual = {r.relation: r.after[1] for r in step.changes}
    cmd = step.command
    attempt = decode(c["claim"].claim)["attempt_id"]
    assert actual[records.OBSERVATIONS] == (
        identifiers + len(attempt) + 3 + len(cmd.observation) + len(cmd.report) + 128
    )
    assert actual[records.COMPLETION] == (
        identifiers
        + len("reservation-one")
        + len(cmd.receipt)
        + len(cmd.report)
        + len(cmd.manifest)
        + 192
    )


@pytest.mark.parametrize("action", ["unknown", "complete", "reconcile"])
def test_at_both_limits_reserved_terminal_work_and_revoke_still_fit(commands, action):
    c = commands()
    used = Book().run(c, "prepare", "issue").capacity
    rows = 10 + MAX_ROWS - used[0]
    size = 1000 + MAX_BYTES - used[1]
    b = Book(rows, size).run(c, "prepare", "issue", "hold", "claim")
    assert b.capacity == (MAX_ROWS, MAX_BYTES)
    if action == "reconcile":
        b.apply(c["unknown"])
    b.apply(c[action])
    b.apply(c["revoke"])
    assert b.capacity == (MAX_ROWS, MAX_BYTES)
    if action == "unknown":
        assert b.value["reserves"]["completion_rows"] == 1
        assert b.value["reserves"]["completion_bytes"] > 8 * 1024**2
    for r, n in ((rows + 1, size), (rows, size + 1)):
        denied = Book(r, n).run(c, "prepare")
        with pytest.raises(EnrollmentError, match="capacity"):
            denied.apply(c["issue"])


@pytest.mark.parametrize("state", ["issue", "hold", "claim", "unknown", "complete"])
def test_revocation_does_not_refund_or_resurrect(commands, state):
    c = commands()
    b = Book().run(c, "prepare", "issue")
    original = b.capacity
    if state != "issue":
        for name in (
            ["hold", "claim", "complete"] if state == "complete" else ["hold", "claim", "unknown"]
        ):
            b.apply(c[name])
            if name == state:
                break
    old = b.value["reserves"]
    b.apply(c["revoke"])
    assert original == b.capacity
    assert b.value["reserves"]["completion_rows"] == old["completion_rows"]
    assert b.value["reserves"]["observation_rows"] == old["observation_rows"]
    for key in ("hold", "claim", "unknown", "complete", "reconcile", "revoke"):
        with pytest.raises(EnrollmentError):
            b.step(c[key])


@pytest.mark.parametrize(
    "fault",
    [
        "foreign",
        "missing",
        "duplicate",
        "key",
        "unrelated",
        "deleted",
        "swapped",
        "size",
        "before",
        "hash",
    ],
)
def test_completion_rejects_non_exact_physical_evidence(commands, fault):
    c = commands()
    b = Book().run(c, "prepare", "issue", "hold", "claim")
    step = b.step(c["complete"])
    rows = list(step.changes)
    row = rows[0]
    assert row.relation == records.OBSERVATIONS
    if fault == "missing":
        rows.pop(0)
    elif fault == "duplicate":
        rows[-1] = rows[0]
    elif fault == "foreign":
        rows[0] = replace(row, relation="project_model_qualifications")
    elif fault == "key":
        rows[0] = replace(row, key=rows[-1].key)
    elif fault == "unrelated":
        rows[0] = b.history[0][0].changes[0]
    elif fault == "deleted":
        rows[0] = replace(row, after=None)
    elif fault == "swapped":
        rows.reverse()
    elif fault == "size":
        rows[0] = replace(row, after=(row.after[0], row.after[1] - 1))
    elif fault == "before":
        rows[0] = replace(row, before=row.after)
    else:
        rows[0] = replace(row, after=("0" * 64, row.after[1]))
    with pytest.raises(EnrollmentError):
        ledger.plan_case_transition(**b.args(), step=replace(step, changes=tuple(rows)))


@pytest.mark.parametrize("field", ["observation", "report", "manifest", "receipt"])
def test_terminal_documents_are_rederived_and_compared(commands, field):
    c = commands()
    b = Book().run(c, "prepare", "issue", "hold", "claim")
    cmd = c["complete"]
    raw = decode(getattr(cmd, field))
    if field == "observation":
        raw["claim_sha256"] = "f" * 64
    elif field == "report":
        raw["observations"]["temporal_policy"]["sha256"] = "a" * 64
    elif field == "receipt":
        raw["terminal_revision"] = 5
        raw["receipt_sha256"] = digest(
            encode({k: v for k, v in raw.items() if k != "receipt_sha256"})
        )
    else:
        raw["observation_sha256"] = "b" * 64
    with pytest.raises(ValueError):
        b.step(replace(cmd, **{field: encode(raw)}))


def test_missing_usage_survives_unknown_and_cannot_reconcile_as_zero(commands):
    c = commands()
    b = Book().run(c, "prepare", "issue", "hold", "claim")
    cmd = c["unknown"]
    observed = {**decode(cmd.observation), "startup": None, "transcript": None}
    report = ledger.observer._render(
        c["prepare"].original,
        c["issue"].grant,
        decode(c["claim"].claim),
        observed,
    )
    assert set(report.record["accounting"].values()) == {None}
    b.apply(replace(cmd, observation=encode(observed), report=report.canonical_bytes))
    assert b.value["reserves"]["completion_rows"] == 1
    with pytest.raises(ValueError):
        b.step(c["reconcile"])
    with pytest.raises(EnrollmentError):
        b.step(c["claim"])
    with pytest.raises(EnrollmentError):
        b.step(c["complete"])


@pytest.mark.parametrize("action", ["hold", "claim", "revoke", "unknown", "complete", "reconcile"])
def test_out_of_order_and_stale_history_refused(commands, action):
    c = commands()
    b = Book().run(c, "prepare")
    with pytest.raises(EnrollmentError):
        b.step(c[action])
    b.apply(c["issue"])
    b.apply(c["hold"])
    stale = replace(b.step(c["claim"]), source_before_sha256="0" * 64)
    with pytest.raises(EnrollmentError, match="stale"):
        ledger.plan_case_transition(**b.args(), step=stale)
    with pytest.raises(EnrollmentError):
        ledger.validate_case_history(**{**b.args(), "history": b.history[::-1]})


@pytest.mark.parametrize("kind", ["head", "tail", "receipt"])
@pytest.mark.parametrize(
    "field,value",
    [
        ("schema_version", 3),
        ("schema_version", True),
        ("qualified_for_runtime", True),
        ("sequence", False),
        ("base_sha256", "bad"),
        ("extra", None),
        ("profile", "model-publication-component-v1"),
    ],
)
def test_versioned_case_metadata_is_closed_and_canonical(commands, kind, field, value):
    b = Book().run(commands(), "prepare")
    tail = records.CaseTail(b.history[0][1])
    record = {
        "head": records.CaseHead(b.head),
        "tail": tail,
        "receipt": records.CaseReceipt.from_tail(tail),
    }[kind]
    with pytest.raises(EnrollmentError):
        type(record).from_record({**record.record, field: value})
    with pytest.raises(EnrollmentError):
        type(record)(record.canonical_bytes + b" ")


def test_existing_model_reserve_and_head_remain_untouched(commands):
    from tests.unit.test_c10_tail_records import binding

    b = Book(bindings=[binding()])
    archived = C10Head(b.base)
    prior = capacity_totals(archived.record)
    assert archived.record["reserves"]["c10_qualification_rows"] == 1
    b.run(commands("case-grant"), "prepare", "issue")
    assert b.value["base_rows"] + 2 == prior[0]
    assert b.value["base_bytes"] + 96 * 1024 == prior[1]
    assert b.base == archived.canonical_bytes
    with pytest.raises(EnrollmentError):
        C10Head(b.head)


def test_changed_replay_cancellation_and_snapshot_substitution(commands):
    c = commands()
    b = Book().run(c, "prepare", "issue", "hold", "claim")
    replay = replace(c["claim"], claim=encode({**decode(c["claim"].claim), "attempt_id": "other"}))
    with pytest.raises(EnrollmentError, match="conflict"):
        ledger.plan_case_transition(**b.args(), step=b.step(replay, replay=True))
    altered = {**b.value, "source_bytes": b.value["source_bytes"] - 1}
    with pytest.raises(EnrollmentError, match="stale"):
        ledger.validate_case_history(**{**b.args(), "head": encode(altered)})
    step, raw = b.history[-1]
    row = decode(raw)
    row["reserve_after"]["tail_rows"] -= 1
    with pytest.raises(EnrollmentError, match="changed"):
        ledger.validate_case_history(
            **{**b.args(), "history": (*b.history[:-1], (step, encode(row)))}
        )
    changed = b.step(c["unknown"])
    b.cancel.set()
    with pytest.raises(EnrollmentError, match="cancelled"):
        ledger.plan_case_transition(**b.args(), step=changed)


def test_atomic_renewal_preserves_previous_uncertainty_and_replays_without_growth(commands):
    old = commands()
    new = commands("two", previous_usage=(1, 1, 0))
    new["issue"] = replace(
        new["issue"], grant=accounting.grant_for(new["prepare"].original, "lease", REVOKED)
    )
    b = Book().run(old, "prepare", "issue", "hold", "claim", "unknown")
    args = b.args()
    prior_head = b.head
    revoke = b.apply(old["revoke"])
    prepare = b.apply(new["prepare"])
    issue = b.apply(new["issue"])
    batch = ledger.plan_case_renewal(**args, revoke=revoke, prepare=prepare, issue=issue)
    assert len(batch.appended_tails) == 3 and batch.head == b.head
    assert b.value["reserves"]["completion_rows"] == 2
    assert batch.expected_head_sha256 == digest(prior_head)
    replay = ledger.plan_case_renewal(
        **b.args(),
        revoke=b.step(old["revoke"], True),
        prepare=b.step(new["prepare"], True),
        issue=b.step(new["issue"], True),
    )
    assert replay.replay and replay.receipts == batch.receipts and not replay.appended_tails
    with pytest.raises(EnrollmentError):
        ledger.plan_case_renewal(
            **args, revoke=revoke, prepare=prepare, issue=b.step(new["issue"], True)
        )
    with pytest.raises(EnrollmentError):
        ledger.plan_case_renewal(
            **args,
            revoke=revoke,
            prepare=prepare,
            issue=replace(issue, command=replace(new["issue"], previous_usage=None)),
        )


def test_incomplete_prior_history_cannot_hide_a_model_commitment(commands):
    from tests.unit.test_c10_tail_records import binding

    b = Book(bindings=[binding()])
    forged = C10Head(b.base).record
    forged["reserves"]["c10_qualification_bytes"] = 0
    b.base = encode(forged, HEAD_BYTES)
    with pytest.raises(EnrollmentError):
        b.apply(commands()["prepare"])


def test_disjoint_profile_operation_identity_is_mandatory(commands):
    from tests.unit.test_c10_tail_records import binding, identity

    b = Book(bindings=[binding(identity("old"))])
    with pytest.raises(EnrollmentError):
        b.apply(commands("operation-old")["prepare"])


def test_old_revocation_cannot_predate_the_last_retained_receipt(commands):
    c = commands()
    b = Book().run(c, "prepare", "issue", "hold", "claim")
    cmd = c["complete"]
    receipt = decode(cmd.receipt)
    receipt["completed_at"] = "2026-12-13T12:00:04.000000Z"
    receipt["receipt_sha256"] = digest(
        encode({k: v for k, v in receipt.items() if k != "receipt_sha256"})
    )
    b.apply(replace(cmd, receipt=encode(receipt)))
    with pytest.raises(EnrollmentError):
        b.apply(replace(c["revoke"], revoked_at="2026-12-13T12:00:02.000000Z"))


def test_reusing_a_model_reservation_is_refused(commands):
    from tests.unit.test_c10_tail_records import binding

    b = Book(bindings=[binding()])
    with pytest.raises(EnrollmentError, match="conflict"):
        b.run(commands(), "prepare", "issue")


@pytest.mark.parametrize("wrong", [(True, 0, 0), (1, 0, -1), [1, 1, 0], (1, 1), ("1", 1, 0)])
def test_bad_prior_charges_are_never_coerced(commands, wrong):
    with pytest.raises(EnrollmentError):
        commands(previous_usage=wrong)


def test_aggregate_prior_charge_ceiling_is_checked_before_new_grant(commands):
    c = commands(previous_usage=(999, 999, 0))
    exact = Book().run(c, "prepare", "issue")
    budget = next(r for r in exact.history[-1][0].changes if r.relation == records.BUDGET)
    assert budget.before is not None and budget.growth == (0, 2)
    for previous in ((1000, 999, 0), (999, 1000, 0), (1, 1, 1001)):
        with pytest.raises(EnrollmentError, match="capacity"):
            Book().run(commands(previous_usage=previous), "prepare", "issue")


def test_history_rejects_a_retained_tail_with_changed_evidence(commands):
    c = commands()
    b = Book().run(c, "prepare", "issue", "hold", "claim", "unknown")
    item, raw = b.history[-1]
    changed = replace(item, command=replace(item.command, observation=b"{}"))
    with pytest.raises(ValueError):
        ledger.validate_case_history(**{**b.args(), "history": (*b.history[:-1], (changed, raw))})


def test_cancellation_during_projection_cannot_return_a_plan(commands, monkeypatch):
    c = commands()
    b = Book().run(c, "prepare", "issue", "hold", "claim")
    step = b.step(c["unknown"])
    current = ledger.observer._render

    def cancel(*args):
        result = current(*args)
        b.cancel.set()
        return result

    monkeypatch.setattr(ledger.observer, "_render", cancel)
    with pytest.raises(EnrollmentError, match="cancelled"):
        ledger.plan_case_transition(**b.args(), step=step)


def test_typed_plan_projection_matches_independent_scanner_codec(commands):
    from ai_support.deployment_control import c10_source_footprint as scan

    cmd = commands()["prepare"]
    original = cmd.original
    raw = original.plan.canonical_bytes
    table = next(t for t in scan._TABLES if t.name == "aep." + records.PLAN)
    values = (
        "deployment",
        "environment",
        raw,
        digest(raw),
        "one",
        digest(original.template),
        original.template,
        original.context_sha256,
        original.plan.record["import_sha256"],
        "1",
    )
    triples = []
    for value in values:
        if type(value) is bytes:
            triples.extend((False, len(value), digest(value)))
        else:
            triples.extend((False, len(value.encode()), value))
    independent, length = scan._row(table, tuple(triples))
    step = Book().step(cmd)
    plan = next(r for r in step.changes if r.relation == records.PLAN)
    assert plan.key == canonical_json(independent["key"])
    assert plan.after == (independent["row_sha256"], length)


@pytest.mark.parametrize(
    "field,limit",
    [
        ("claim", 65536),
        ("observation", 8 * 1024**2),
        ("report", 256 * 1024),
        ("receipt", 1024**2),
        ("manifest", 8 * 1024**2),
    ],
)
def test_raw_evidence_bounds_precede_decoding(commands, field, limit):
    c = commands()
    cmd = c["claim"] if field == "claim" else c["complete"]
    replace(cmd, **{field: b"x" * limit})
    for raw in (b"", b"x" * (limit + 1)):
        with pytest.raises(EnrollmentError):
            replace(cmd, **{field: raw})


def test_no_v3_head_only_fallback_or_completed_enrollment_admission(commands):
    b = Book()
    current = b.args()["base"]
    cmd = commands()["prepare"]
    for base in (b.base, replace(current, tails=()), replace(current, operations=())):
        with pytest.raises(EnrollmentError):
            ledger.project_case_changes(**{**b.args(), "base": base}, command=cmd)
    closed = History()
    closed.close()
    base = ledger.CaseBase(closed.plan.head, tuple(closed.operations), tuple(closed.tails))
    with pytest.raises(EnrollmentError, match="closed"):
        ledger.project_case_changes(**{**b.args(), "base": base}, command=cmd)


def test_renewal_must_not_reuse_a_grant_issued_before_revocation(commands):
    old = commands()
    new = commands("two", previous_usage=(1, 1, 0))
    b = Book().run(old, "prepare", "issue")
    args = b.args()
    revoke = b.apply(old["revoke"])
    prepare = b.apply(new["prepare"])
    issue = b.apply(new["issue"])
    with pytest.raises(EnrollmentError, match="renewal"):
        ledger.plan_case_renewal(**args, revoke=revoke, prepare=prepare, issue=issue)


def test_replacement_must_not_use_old_reserved_space_when_full(commands):
    old = commands()
    new = commands("two", previous_usage=(1, 1, 0))
    new["issue"] = replace(
        new["issue"], grant=accounting.grant_for(new["prepare"].original, "lease", REVOKED)
    )
    b = Book().run(old, "prepare", "issue")
    rows, size = b.capacity
    tight = Book(10 + MAX_ROWS - rows, 1000 + MAX_BYTES - size).run(old, "prepare", "issue")
    before = tight.head
    revoke = b.apply(old["revoke"])
    prepare = b.apply(new["prepare"])
    issue = b.apply(new["issue"])
    with pytest.raises(EnrollmentError, match="capacity"):
        ledger.plan_case_renewal(**tight.args(), revoke=revoke, prepare=prepare, issue=issue)
    assert tight.head == before
    tight.apply(old["revoke"])
    assert tight.capacity == (MAX_ROWS, MAX_BYTES)


def test_substituted_grant_cannot_pay_for_a_different_operation(commands):
    one, two = commands(), commands("two")
    b = Book().run(one, "prepare")
    with pytest.raises(EnrollmentError, match="grant_substitution"):
        b.step(replace(one["issue"], grant=two["issue"].grant))


def test_issue_rejects_prior_policy_window_even_when_the_id_matches(commands):
    c = commands()
    b = Book().run(c, "prepare")
    grant = accounting.grant_for(c["prepare"].original, "lease", "2025-12-13T00:00:00.000000Z")
    with pytest.raises(EnrollmentError, match="window"):
        b.apply(replace(c["issue"], grant=grant))


@pytest.mark.parametrize("usage", [None, (0, 0, 0), (1, 1, 0), (2, 2, 0)])
def test_prior_model_root_retains_one_call_per_distinct_grant(commands, usage):
    from tests.unit.test_c10_tail_records import binding, identity

    actions = commands("case-budget", previous_usage=usage)
    grant = actions["issue"].grant.record
    root = grant["grant"]["budget"]["root_ledger_id"]
    policy = grant["policy_sha256"]
    b = Book(
        bindings=[
            binding(dict(identity(key), root_ledger_id=root, tenant_policy_sha256=policy))
            for key in ("model-one", "model-two")
        ]
    )
    b.apply(actions["prepare"])
    if usage == (2, 2, 0):
        b.apply(actions["issue"])
    else:
        with pytest.raises(EnrollmentError):
            b.apply(actions["issue"])
