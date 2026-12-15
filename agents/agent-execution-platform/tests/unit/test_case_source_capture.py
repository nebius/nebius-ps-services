"""Read-only SQL capture with independently encoded physical rows."""

from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from ai_support.deployment_control import case_source_delta as capture
from ai_support.deployment_control import case_verification
from ai_support.deployment_control import case_verification_schema as schema
from ai_support.deployment_control.case_verification_migration import case_verification_statements
from ai_support.domain_budgets import case_tail_records as records
from ai_support.domain_budgets.enrollment_guard import HELD_SQL
from ai_support.domain_budgets.enrollment_records import MAX_BYTES, MAX_ROWS, digest

NAMES = tuple(t.name for t in capture._TABLES)


def original(index=0):
    record = b"synthetic" + str(index).encode()
    return dict(
        deployment_id="deployment",
        environment_id="env",
        record=record,
        record_sha256=digest(record),
        operation_id="op" + str(index),
    )


def observation():
    row = original()
    row.update(
        verification_id="verification",
        attempt_id="attempt",
        report=b"report",
        report_sha256=digest(b"report"),
    )
    return row


class Reader:
    def __init__(self):
        self.data = {key: [] for key in NAMES}
        self.fault = None
        self.scans = 0
        self.counts = 0
        self.checks = 0
        self.cursors = 0
        self.guards = 0

    def execute(self, query, args=()):
        if self.cursors:
            return self.select(query, args)
        assert query.strip().startswith("SELECT")
        if query == HELD_SQL:
            return SimpleNamespace(fetchone=lambda: (self.fault != "advisory",))
        if "pg_locks" in query:
            self.guards += 1
            assert "ShareLock" in query and "pg_backend_pid" in query and "granted" in query
            assert list(NAMES) in args
            count = 31 if self.fault == "lock" or (self.guards > 1 and self.fault == "lost") else 32
            return SimpleNamespace(fetchone=lambda: (count,))
        if "pg_catalog.row_security_active" in query:
            # Budget emptiness is probed twice under the same locks, once
            # during aggregation and again in scan order before accepting it.
            collecting = self.counts < len(NAMES)
            table = NAMES[self.counts if collecting else self.scans]
            assert args == (table,) and table.startswith("aep.budget_")
            assert f"NOT EXISTS (SELECT FROM {table})" in query
            assert "pg_catalog.pg_policy" in query and not self.data[table]
            if collecting:
                self.counts += 1
            else:
                self.scans += 1
            return SimpleNamespace(fetchone=lambda: (True, True))
        table = NAMES[self.counts]
        assert query.endswith(" FROM " + table)
        assert not self.cursors
        self.counts += 1
        if table == NAMES[-2]:
            assert str(schema.ORIGINAL_LIMIT) in query
        if table == NAMES[-1]:
            assert str(schema.OBSERVATION_LIMIT) in query and str(schema.REPORT_LIMIT) in query
        rows = self.data[table]
        size = sum(len(v) for row in rows for v in row.values())
        count = len(rows)
        valid = True
        if table == NAMES[-1]:
            if self.fault == "size":
                size = MAX_BYTES
            if self.fault == "count":
                count = MAX_ROWS
            if self.fault == "invalid":
                valid = False
            if self.fault == "drift":
                size += 1
        return SimpleNamespace(fetchone=lambda: (count, size, valid))

    @contextmanager
    def cursor(self, **kwargs):
        assert self.counts == 32
        self.cursors += 1
        try:
            yield self
        finally:
            self.cursors -= 1

    def __iter__(self):
        for row in self.data[self.name]:
            fields = []
            for col in capture._TABLES[self.scans - 1].columns:
                value = row[col.name]
                fields.extend((False, len(value), digest(value) if type(value) is bytes else value))
            yield tuple(fields)

    def select(self, query, args):
        assert query.startswith("SELECT ") and args == (MAX_ROWS + 1,)
        self.name = NAMES[self.scans]
        assert " FROM " + self.name + " LIMIT " in query
        self.scans += 1


@pytest.fixture
def phase(monkeypatch):
    reader = Reader()
    value = SimpleNamespace(connection=reader)

    def check(active):
        assert active is value
        reader.checks += 1
        if reader.fault == "cancel" and reader.scans == 31:
            raise ValueError("cancel")

    monkeypatch.setattr(case_verification, "_check_phase", check)
    return value


def test_unregistered_phase_refused_before_inspection():
    with pytest.raises(ValueError, match="case_verification_phase_required"):
        capture._capture_case(object(), initial=True)


def test_empty_upgrade_then_two_immutable_relations(phase):
    empty = tuple((key, ()) for key in NAMES)
    assert capture._capture_case(phase, initial=True) == capture._observe(empty, initial=True)
    assert phase.connection.scans == 32 and phase.connection.cursors == 0
    phase.connection = Reader()
    expected = list(empty)
    for index, row in [(-2, original()), (-1, observation())]:
        name = NAMES[index]
        phase.connection.data[name] = [row]
        expected[index] = (name, (records.physical_row(name[4:], row),))
    assert capture._capture_case(phase, initial=False) == capture._observe(
        tuple(expected), initial=False
    )
    assert phase.connection.cursors == 0


@pytest.mark.parametrize(
    "fault",
    [
        "advisory",
        "lock",
        "lost",
        "size",
        "count",
        "invalid",
        "cancel",
        "drift",
        "bootstrap",
        "digest",
        "duplicate",
        "identifier",
        "empty",
    ],
)
def test_fail_closed(phase, fault):
    db = phase.connection
    db.fault = fault
    row = original()
    db.data[NAMES[-2]] = [row]
    if fault == "digest":
        row["record_sha256"] = "b" * 64
    if fault == "duplicate":
        db.data[NAMES[-2]].append(row)
    if fault == "identifier":
        row["operation_id"] = ""
    if fault == "empty":
        row.update(record=b"", record_sha256=digest(b""))
    with pytest.raises(ValueError):
        capture._capture_case(phase, initial=fault == "bootstrap")
    assert db.cursors == 0
    if fault in ("advisory", "lock", "size", "count", "invalid", "bootstrap"):
        assert db.scans == 0


def test_producer_order_keys_and_lock_surface():
    ddl = [s.as_string() for s in case_verification_statements("runtime")]
    assert NAMES[-2:] == ("aep." + schema.ORIGINALS, "aep." + schema.OBSERVATIONS)
    assert len(ddl) == 8 and len(NAMES) == len(set(NAMES)) == 32
    for i, table in enumerate(records.CASE_TABLES):
        create, revoke, immutable, truncate = ddl[i * 4 : i * 4 + 4]
        assert create.startswith('CREATE TABLE "aep"."' + table.name[4:] + '"')
        assert "PRIMARY KEY(" + ",".join(table.primary_key) + ")" in create
        assert 'FROM PUBLIC, "runtime"' in revoke
        assert "BEFORE UPDATE OR DELETE" in immutable and "BEFORE TRUNCATE" in truncate
    assert "REFERENCES aep.configuration_verification_plans(" in ddl[0]
    assert "REFERENCES aep.configuration_case_verification_originals(" in ddl[4]
    assert "REFERENCES aep.configuration_verification_grants(" in ddl[4]
