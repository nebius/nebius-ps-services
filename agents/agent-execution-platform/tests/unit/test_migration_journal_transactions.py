"""Exact original anchor, all-pin checks and freeze-only protocol models."""

import copy
from contextlib import contextmanager

import pytest
from tests.unit.test_installation_database_io import payload as payload
from tests.unit.test_runtime_journal_transactions import inputs as inputs
from tests.unit.test_runtime_journal_transactions import records as records

from ai_support.local_operators import migration_journal_child as child
from ai_support.local_operators import migration_journal_transactions as transactions
from ai_support.local_operators.inputs import LocalOperatorError


@pytest.mark.parametrize(
    "state",
    [
        "absent",
        "present",
        "missing-anchor",
        "foreign-origin",
        "foreign-generation",
        "foreign-pin",
        "duplicate-pin",
    ],
)
def test_secondary_pin_absence_never_weakens_original_anchor(payload, monkeypatch, state):
    origin = copy.deepcopy(payload["origin"])
    generation = origin["identity"]["recovery_generation"]
    anchor = {"original_installation": origin, "recovery_generation": generation}
    pins = [{"recovery_generation": generation, "record": copy.deepcopy(payload["pin_record"])}]
    if state == "absent":
        pins = []
    elif state == "missing-anchor":
        anchor, pins = None, []
    elif state == "foreign-origin":
        anchor["original_installation"]["operation_id"] = "foreign"
    elif state == "foreign-generation":
        pins[0]["recovery_generation"] = "foreign"
    elif state == "foreign-pin":
        pins[0]["record"]["installation"]["pin_uid"] = "foreign"
    elif state == "duplicate-pin":
        pins.append(copy.deepcopy(pins[0]))
    statements = []

    class Connection:
        def execute(self, statement, parameters):
            statements.append(statement)
            assert parameters == ("deployment", "environment")
            return self

        def fetchall(self):
            return pins

    monkeypatch.setattr(transactions, "read_platform", lambda *_: anchor)
    if state in {"absent", "present"}:
        assert transactions.original_pin_state(Connection(), payload) == state
    else:
        with pytest.raises(LocalOperatorError):
            transactions.original_pin_state(Connection(), payload)
    assert all(statement.startswith("SELECT") for statement in statements)


@pytest.mark.parametrize(
    "action,data",
    [
        ("observe", {}),
        ("publish", {}),
        ("create", {}),
        ("attach", {"pin": {}}),
        ("reserve", {"predecessor": {}}),
        ("settle", {"receipt": {}}),
    ],
)
def test_closed_actions_cannot_import_runtime_or_installation_effects(action, data):
    with pytest.raises(LocalOperatorError):
        transactions.validate_action(action, data)


def test_migration_reserve_cannot_accept_a_publication_request(records, monkeypatch):
    owner, pin, request, _ = records
    payload = {"pin_record": {"pin": pin}}
    monkeypatch.setattr(transactions, "original_pin_state", lambda *_: "present")
    monkeypatch.setattr(transactions.JournalTransactions, "from_payload", lambda _: owner)
    monkeypatch.setattr(owner, "pin", lambda *_: payload["pin_record"])
    with pytest.raises(LocalOperatorError):
        transactions.execute(None, payload, "reserve", {"request": request})


@pytest.mark.parametrize(
    "action", ["attachment-admit", "pin", "attach", "reserve", "settle", "seal", "seal-observe"]
)
def test_fixed_child_guards_identity_schema_and_platform_in_same_transaction(
    payload, monkeypatch, action
):
    events = []

    class Connection:
        @contextmanager
        def transaction(self):
            events.append("begin")
            yield
            events.append("commit")

        def execute(self, statement):
            events.append(statement)

    for name in ("_bounds", "_owner", "lock_schema", "verify_schema", "lock_platform"):
        monkeypatch.setattr(child, name, lambda *_, name=name: events.append(name))

    def effect(*_):
        events.append("effect")
        return {}

    monkeypatch.setattr(child, "execute_transaction", effect)
    data = (
        {}
        if action in {"attachment-admit", "pin", "attach", "seal", "seal-observe"}
        else {"request": {}}
    )
    if action == "settle":
        data.update(operation_id="freeze-inert", receipt={})
    from time import monotonic

    assert child.transaction(Connection(), payload, action, data, monotonic() + 5) == {}
    expected = ["begin"]
    if action in {"attachment-admit", "pin", "seal-observe"}:
        expected.append("SET TRANSACTION READ ONLY")
    assert events == expected + [
        "_bounds",
        "_owner",
        "lock_schema",
        "verify_schema",
        "lock_platform",
        "effect",
        "commit",
    ]
