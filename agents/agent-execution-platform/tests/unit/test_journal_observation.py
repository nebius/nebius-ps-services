"""Observation purpose, exact closed records and removed credential selectors."""

import asyncio
import copy
from dataclasses import asdict
from types import SimpleNamespace

import pytest
from tests.unit.test_runtime_journal_transactions import inputs as inputs
from tests.unit.test_runtime_journal_transactions import records as records

from ai_support.contracts import canonical_json
from ai_support.deployment_control.runtime_journal import _JournalOwner
from ai_support.local_operators.__main__ import main
from ai_support.local_operators.inputs import LocalOperatorError
from ai_support.local_operators.journal import LocalJournal, ObjectVersion, digest
from ai_support.local_operators.journal_transactions import JournalTransactions, validate_result
from ai_support.local_operators.runtime_journal import LocalJournalObserver, LocalJournalPublisher


def test_observer_requires_exact_live_owner_and_disjoint_purpose():
    for value in (None, object(), SimpleNamespace(local=lambda: None, purpose="observation")):
        with pytest.raises(LocalOperatorError):
            LocalJournalObserver(value)
    for purpose, rejected in (
        ("observation", LocalJournalPublisher),
        ("publication", LocalJournalObserver),
    ):
        owner = _JournalOwner.__new__(_JournalOwner)
        owner._purpose = purpose
        owner.local = lambda: None
        with pytest.raises(LocalOperatorError):
            rejected(owner)
        with pytest.raises(AttributeError):
            owner.purpose = "other"
    assert not hasattr(LocalJournal, "reconcile_publication")
    assert not hasattr(LocalJournal, "read_verified_entry")


@pytest.mark.parametrize("action", ["reserve", "settle", "put"])
def test_observer_rejects_publication_effects_before_refresh_or_io(action):
    owner = _JournalOwner.__new__(_JournalOwner)
    owner._purpose, owner._action_started = "observation", True

    async def forbidden():
        raise AssertionError("Observation dispatched publication work")

    owner.fresh = forbidden

    async def run():
        with pytest.raises(LocalOperatorError):
            if action == "put":
                await owner.put("entry", b"untrusted", create=True)
            elif action == "reserve":
                await owner.call(action, predecessor={})
            else:
                await owner.call(action, operation_id="publish-1", request={}, receipt={})

    asyncio.run(run())


@pytest.mark.parametrize("action", ["journal-read", "journal-reconcile"])
@pytest.mark.parametrize(
    "flag",
    [
        "database",
        "binding",
        "profile",
        "recovery-generation",
        "kubernetes-runtime",
        "journal-binding",
        "journal-installation",
    ],
)
def test_observation_cli_refuses_old_selectors_before_loading(action, flag, monkeypatch):
    from ai_support.local_operators import original_inputs

    def forbidden(*_):
        raise AssertionError("Loaded inputs after accepting a removed selector")

    monkeypatch.setattr(original_inputs, "load_journal_observation_inputs", forbidden)
    with pytest.raises(SystemExit) as error:
        main(
            [
                action,
                "--installation-inputs-file",
                "/unused",
                "--command-file",
                "/unused",
                "--" + flag + "-file",
                "/unused",
            ]
        )
    assert error.value.code == 2


def operation(request, receipt=None):
    return {
        "kind": "publish",
        "request": request,
        "request_sha256": digest(canonical_json(request)),
        "state": "pending" if receipt is None else "verified",
        "receipt": receipt,
    }


@pytest.mark.parametrize(
    "fault",
    [
        "request-hash",
        "operation",
        "state",
        "pending-receipt",
        "verified-no-receipt",
        "kind",
        "extra",
        "receipt-operation",
    ],
)
def test_observed_operation_rejects_unjoined_or_malformed_records(records, fault):
    owner, pin, request, receipt = records
    row = operation(copy.deepcopy(request))
    operation_id = "publish-1"
    if fault == "request-hash":
        row["request_sha256"] = "f" * 64
    elif fault == "operation":
        operation_id = "publish-2"
    elif fault == "state":
        row["state"] = "settled"
    elif fault == "pending-receipt":
        row["receipt"] = receipt
    elif fault == "verified-no-receipt":
        row["state"] = "verified"
    elif fault == "kind":
        row["kind"] = "recovery"
    elif fault == "extra":
        row["retry"] = True
    else:
        row["state"], row["receipt"] = "verified", copy.deepcopy(receipt)
        row["receipt"]["sequence"] = 2
    with pytest.raises(LocalOperatorError):
        owner.operation(operation_id, row, pin)


def test_observe_reply_is_bound_to_requested_operation(records, monkeypatch):
    owner, pin, request, receipt = records
    monkeypatch.setattr(JournalTransactions, "from_payload", lambda _: owner)
    payload = {"pin_record": {"pin": pin}}
    result = {"operation_id": "publish-1", **operation(request, receipt)}
    assert validate_result(payload, "observe", {"operation_id": "publish-1"}, result) == result
    with pytest.raises(LocalOperatorError):
        validate_result(payload, "observe", {"operation_id": "publish-2"}, result)
    with pytest.raises(LocalOperatorError):
        validate_result(payload, "observe", {"operation_id": "publish-1"}, {**result, "sql": "x"})


def test_observe_requires_authoritative_source_and_never_uses_row_lock(records):
    owner, pin, request, _ = records
    row = operation(request)
    statements = []

    class Connection:
        def execute(self, statement, parameters):
            assert statement.startswith("SELECT") and "FOR UPDATE" not in statement
            statements.append((statement, parameters))
            return self

        def fetchone(self):
            if len(statements) == 1:
                return row
            source = {
                key: request["entry"][key]
                for key in ("sequence", "previous_sha256", "event_sha256", "record")
            }
            source["event_sha256"] = "f" * 64
            return source

    with pytest.raises(LocalOperatorError):
        owner.observe(Connection(), "publish-1", pin)
    assert len(statements) == 2
    assert statements[0][1] == (*owner.scope.key(), owner.scope.recovery_generation, "publish-1")


@pytest.mark.parametrize("fault", [None, "operation", "head", "revision", "version", "extra"])
def test_freeze_observation_validates_request_and_receipt(records, fault):
    owner, pin, _, publication = records
    previous = publication["observed_head"]
    target = {**previous["head"], "revision": 3, "phase": "frozen", "freeze_id": "freeze-one"}
    request = {"head": target, "predecessor": previous}
    raw = canonical_json(target)
    receipt = {
        "scope": target["scope"],
        "freeze_id": target["freeze_id"],
        "observed_head": {
            "head": target,
            "object_version": asdict(
                ObjectVersion(owner.binding.head_key(owner.scope), "frozen", digest(raw), len(raw))
            ),
            "etag": '"frozen"',
        },
    }
    operation_id = "freeze-" + digest(canonical_json("freeze-one"))
    if fault == "operation":
        operation_id = "freeze-" + "f" * 64
    elif fault == "head":
        receipt["freeze_id"] = "other"
    elif fault == "revision":
        request["head"]["revision"] = 4
    elif fault == "version":
        receipt["observed_head"]["object_version"]["version_id"] = previous["object_version"][
            "version_id"
        ]
    elif fault == "extra":
        request["retry"] = True
    if fault is None:
        owner.freeze_receipt(operation_id, request, receipt, pin)
    else:
        with pytest.raises(LocalOperatorError):
            owner.freeze_receipt(operation_id, request, receipt, pin)
