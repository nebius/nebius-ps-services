"""Capture mechanics and historical consistency; no database or spending proof."""

import copy
from contextlib import contextmanager
from dataclasses import FrozenInstanceError

import pytest
from psycopg.rows import dict_row
from tests.fixtures.configuration_accounting import history

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import configuration_accounting as product
from ai_support.deployment_control.configuration_inputs import digest


class Connection:
    def __init__(self, rows):
        self.rows, self.closed, self.parameters, self.fetched = rows, False, None, 0

    @contextmanager
    def cursor(self, *, name, row_factory):
        assert name == "c10_accounting_observation" and row_factory is dict_row
        try:
            yield self
        finally:
            self.closed = True

    def execute(self, statement, parameters):
        if statement.startswith("SELECT record,record_sha256,original_inputs"):
            r = next(
                row
                for row in self.rows
                if row["environment"] == parameters[1] and row["generation"] == parameters[2]
            )
            self.imported = (
                r["import_record"],
                r["import_sha256"],
                r["original"],
                r["original_sha256"],
            )
            return self
        assert statement is product._SQL
        assert self.itersize == 1
        self.parameters = parameters

    def fetchone(self):
        return self.imported

    def __iter__(self):
        for row in self.rows:
            self.fetched += 1
            yield row


def capture(rows):
    connection = Connection(rows)
    result = product._capture(connection, "deployment", lambda: None)
    assert connection.closed and connection.parameters == ("deployment", 1025)
    return result


def test_all_states_and_environments_keep_the_original_full_maxima():
    states = ("issued", "held", "claimed", "unknown", "completed")
    rows = history(states, environments=["environment-" + str(i) for i in range(5)], revoked=True)
    before = copy.deepcopy(rows)
    observation = capture(rows)
    assert rows == before and not observation.qualified_for_runtime
    value = observation.record
    assert value["coverage"] == "retained_c10_maxima_only"
    assert value["complete_allocation_accounting"] is False
    (ledger,) = value["ledgers"]
    assert ledger["charged_maxima"] == {"tokens": 50, "tool_calls": 5, "cost_microunits": 10}
    assert ledger["caps"] == {"tokens": 1000000, "tool_calls": 200000, "cost_microunits": 300000}
    assert [grant["state"] for grant in ledger["grants"]] == list(states)
    assert all(grant["revoked_at"] for grant in ledger["grants"])
    completed = ledger["grants"][-1]
    assert completed["maximum_charge"] == {"tokens": 10, "tool_calls": 1, "cost_microunits": 2}
    assert completed["completion"]["measured_usage"] == {
        "total_input_tokens": 3,
        "output_tokens": 2,
        "billed_cost_microunits": 0,
    }
    assert "policy" not in repr(observation) and "environment" not in repr(observation)
    assert "raw_tenant_budget_policy" not in observation.canonical_bytes.decode()
    assert "declared_synthetic_history" not in observation.canonical_bytes.decode()
    assert "provider_receipt_ref" not in observation.canonical_bytes.decode()
    value["ledgers"].clear()
    assert observation.record["ledgers"]
    with pytest.raises(FrozenInstanceError):
        observation.canonical_bytes = b"{}"
    assert capture(list(reversed(rows))).canonical_bytes == observation.canonical_bytes


def test_empty_history_is_explicitly_incomplete():
    value = capture([]).record
    assert value["ledgers"] == []
    assert value["complete_allocation_accounting"] is value["qualified_for_runtime"] is False


@pytest.mark.parametrize(
    "field,value",
    [
        ("bounded", False),
        ("grant_present", False),
        ("import_present", False),
        ("environment", "other"),
        ("root", "other"),
        ("policy_sha256", "f" * 64),
        ("grant_sha256", "f" * 64),
        ("import_sha256", "f" * 64),
        ("original_sha256", "f" * 64),
        ("configuration_digest", "f" * 64),
        ("operation_id", "other"),
        ("request_sha256", "f" * 64),
        ("generation", 2),
        ("generation", True),
        ("reservation_id", "other"),
        ("verification_id", "other"),
        ("max_calls", 1000000),
        ("max_tokens", True),
        ("max_cost", 2**53),
        ("tokens", 9),
        ("calls", 0),
        ("cost", 1),
        ("source_bytes", -1),
        ("source_bytes", True),
        ("reservation_operation_id", "unexpected"),
        ("attempt_id", "unexpected"),
        ("completion_present", True),
        ("settled_cost", 0),
        ("environment", "x" * 513),
        ("root", "bad\x00identity"),
    ],
)
def test_inconsistent_or_unbounded_history_refuses_and_closes(field, value):
    rows = history()
    rows[0][field] = value
    connection = Connection(rows)
    with pytest.raises(ValueError):
        product._capture(connection, "deployment", lambda: None)
    assert connection.closed


@pytest.mark.parametrize(
    "field,value",
    [
        ("completion_present", False),
        ("completion_reservation_id", "other"),
        ("completion_sha256", "f" * 64),
        ("report_sha256", "f" * 64),
        ("artifacts_actual_sha256", "f" * 64),
        ("settled_cost", 1),
        ("reservation_revision", 3),
        ("attempt_id", None),
        ("claim", None),
        ("reservation_request_sha256", "e" * 64),
        ("reservation_operation_id", "other"),
    ],
)
def test_completed_charge_requires_consistent_receipt_and_usage(field, value):
    rows = history(("completed",))
    rows[0][field] = value
    with pytest.raises(ValueError):
        capture(rows)


@pytest.mark.parametrize(
    "field,value",
    [
        ("policy_sha256", "f" * 64),
        ("import_sha256", "f" * 64),
        ("plan_sha256", "f" * 64),
        ("operation_id", "other"),
        ("fence", True),
    ],
)
def test_rehashed_record_cannot_change_its_stored_join(field, value):
    rows = history()
    record = strict_json(rows[0]["grant_record"])
    record[field] = value
    rows[0]["grant_record"] = canonical_json(record)
    rows[0]["grant_sha256"] = digest(rows[0]["grant_record"])
    with pytest.raises(ValueError):
        capture(rows)


def test_duplicate_rows_cannot_double_count_a_charge():
    (row,) = history()
    row.update(tokens=20, calls=2, cost=4)
    with pytest.raises(ValueError):
        capture([row, copy.deepcopy(row)])


def test_bounded_lookahead_and_repeated_bytes_never_return_partial_results():
    rows = history(("issued",) * 1025)
    connection = Connection(rows)
    with pytest.raises(ValueError):
        product._capture(connection, "deployment", lambda: None)
    assert connection.closed and connection.fetched == 1025
    rows = history(("issued", "issued", "issued"))
    for row in rows:
        row["source_bytes"] = 32 * 1024**2
    connection = Connection(rows)
    with pytest.raises(ValueError):
        product._capture(connection, "deployment", lambda: None)
    assert connection.closed and connection.fetched == 3


def test_cancellation_and_final_check_close_the_cursor_without_result():
    for failure_at in (1, 2):
        calls = 0
        connection = Connection(history())

        def check(failure_at=failure_at):
            nonlocal calls
            calls += 1
            if calls == failure_at:
                raise InterruptedError("declared cancellation")

        with pytest.raises(InterruptedError):
            product._capture(connection, "deployment", check)
        assert connection.closed


def test_detached_output_limit_refuses_after_all_bounded_rows_are_consumed():
    rows = history(("completed",) * 1024, environments=["e" * 128] * 1024)
    assert sum(row["source_bytes"] for row in rows) < product._MAX_SOURCE_BYTES
    connection = Connection(rows)
    with pytest.raises(ValueError):
        product._capture(connection, "deployment", lambda: None)
    assert connection.closed and connection.fetched == 1024


@pytest.mark.parametrize("state", ["issued", "held", "claimed", "unknown", "completed"])
@pytest.mark.parametrize("revoked", [False, True])
def test_lifecycle_history_requires_each_transition_revision(state, revoked):
    rows = history((state,), revoked=revoked)
    rows[0]["reservation_revision"] -= 1
    with pytest.raises(ValueError):
        capture(rows)


def test_revocation_requires_a_revision_after_the_recorded_completion():
    rows = history(("completed",), revoked=True)
    receipt = strict_json(rows[0]["completion_record"])
    receipt["terminal_revision"] = rows[0]["reservation_revision"]
    receipt["receipt_sha256"] = digest(
        canonical_json({key: value for key, value in receipt.items() if key != "receipt_sha256"})
    )
    rows[0]["completion_record"] = canonical_json(receipt)
    rows[0]["completion_sha256"] = digest(rows[0]["completion_record"])
    with pytest.raises(ValueError):
        capture(rows)
