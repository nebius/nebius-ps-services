"""Closed journal publication requests, replies and exact reservation joins."""

import copy
from dataclasses import asdict

import pytest
from tests.unit.test_local_journal import binding_for, entry_for, genesis_for, pin_for
from tests.unit.test_local_journal import inputs as inputs

from ai_support.contracts import canonical_json
from ai_support.local_operators.inputs import LocalOperatorError
from ai_support.local_operators.journal import InstallationLocator, ObjectVersion, digest
from ai_support.local_operators.journal_transactions import JournalTransactions, validate_action


@pytest.fixture
def records(inputs):
    _, scope, _ = inputs
    binding = binding_for(inputs)
    pin = pin_for(scope, binding)

    def observed(head, version):
        raw = canonical_json(head)
        return {
            "head": head,
            "object_version": asdict(
                ObjectVersion(binding.head_key(scope), version, digest(raw), len(raw))
            ),
            "etag": '"' + version + '"',
        }

    previous = observed(genesis_for(scope, binding), "genesis")
    entry = entry_for(scope)
    raw = canonical_json(entry)
    request = dict(
        entry=entry, entry_sha256=digest(raw), entry_bytes=len(raw), predecessor=previous
    )
    reference = asdict(
        ObjectVersion(binding.entry_key(scope, 1), "entry-one", digest(raw), len(raw))
    )
    head = {
        **previous["head"],
        "sequence": 1,
        "revision": 2,
        "event_sha256": entry["event_sha256"],
        "entry": reference,
    }
    receipt = dict(
        scope=entry["scope"],
        sequence=1,
        event_sha256=entry["event_sha256"],
        entry=reference,
        observed_head=observed(head, "head-one"),
    )
    owner = JournalTransactions(scope, binding, InstallationLocator(b"{}"))
    owner.receipt("publish-1", request, receipt, pin)
    return owner, pin, request, receipt


@pytest.mark.parametrize(
    "action,data",
    [
        ("freeze", {}),
        ("initialize", {}),
        ("pin", {"pool": "arbitrary"}),
        ("reserve", {}),
        ("settle", {"receipt": {}}),
        ("reserve", {"predecessor": {}, "connection": "arbitrary"}),
    ],
)
def test_closed_runtime_actions_reject_installer_or_caller_connection(action, data):
    with pytest.raises(LocalOperatorError):
        validate_action(action, data)


@pytest.mark.parametrize(
    "fault",
    [
        "operation",
        "scope",
        "sequence",
        "boolean-sequence",
        "event",
        "entry-hash",
        "entry-bytes",
        "head-version",
        "head-entry",
        "head-digest",
        "predecessor-hash",
        "predecessor-entry",
        "request-bytes",
        "extra-receipt",
        "extra-request",
    ],
)
def test_receipt_cannot_complete_another_entry_predecessor_or_scope(records, fault):
    owner, pin, request, receipt = records
    request, receipt = copy.deepcopy(request), copy.deepcopy(receipt)
    operation = "publish-1"
    if fault == "operation":
        operation = "publish-2"
    elif fault == "scope":
        receipt["scope"]["environment_id"] = "other"
    elif fault == "sequence":
        receipt["sequence"] = 2
    elif fault == "boolean-sequence":
        receipt["sequence"] = True
    elif fault == "event":
        receipt["event_sha256"] = "f" * 64
    elif fault == "entry-hash":
        receipt["entry"]["sha256"] = "f" * 64
    elif fault == "entry-bytes":
        receipt["entry"]["bytes"] += 1
    elif fault == "head-version":
        receipt["observed_head"]["object_version"]["version_id"] = "genesis"
    elif fault == "head-entry":
        receipt["observed_head"]["head"]["entry"]["version_id"] = "other"
    elif fault == "head-digest":
        receipt["observed_head"]["object_version"]["sha256"] = "f" * 64
    elif fault == "predecessor-hash":
        request["predecessor"]["object_version"]["sha256"] = "f" * 64
    elif fault == "predecessor-entry":
        request["entry"]["previous_entry"] = receipt["entry"]
    elif fault == "request-bytes":
        request["entry_bytes"] = True
    elif fault == "extra-receipt":
        receipt["retry"] = True
    else:
        request["retry"] = True
    with pytest.raises(LocalOperatorError):
        owner.receipt(operation, request, receipt, pin)


def test_settlement_requires_exact_stored_request_before_any_update(records, monkeypatch):
    owner, pin, request, receipt = records
    stored = {
        "kind": "publish",
        "request": request,
        "request_sha256": digest(canonical_json(request)),
        "state": "pending",
        "receipt": None,
    }
    monkeypatch.setattr(owner, "pin", lambda *_: {"pin": pin})
    statements = []

    class Connection:
        def execute(self, statement, parameters):
            statements.append(statement)
            assert statement.startswith("SELECT")
            return self

        def fetchone(self):
            return stored

    changed = copy.deepcopy(request)
    changed["predecessor"]["etag"] = '"another-predecessor"'
    with pytest.raises(LocalOperatorError):
        owner.settle(Connection(), "publish-1", receipt, request=changed, publish_only=True)
    assert len(statements) == 1
