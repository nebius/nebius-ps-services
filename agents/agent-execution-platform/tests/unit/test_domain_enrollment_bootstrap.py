"""Known-empty source checks, independent of original authentication fixtures."""

from dataclasses import replace
from types import SimpleNamespace

import pytest
from tests.fixtures.domain_enrollment import authority
from tests.unit.test_c10_source_footprint import cells

from ai_support.contracts import canonical_json
from ai_support.deployment_control import c10_source_footprint as footprint
from ai_support.deployment_control import domain_enrollment_bootstrap as bootstrap
from ai_support.domain_budgets.c10_tail_storage import _StoredC10
from ai_support.domain_budgets.enrollment_records import EnrollmentError, digest


def scan():
    tables = [{"name": name, "rows": []} for name in footprint._NAMES]
    return footprint._CurrentSourceFootprint(
        digest(canonical_json({"format": "aep.current-source-30.v1", "tables": tables})),
        tuple((name, 0) for name in footprint._NAMES),
        0,
        tuple((name, ()) for name in footprint._NAMES),
    )


@pytest.fixture
def originals(monkeypatch):
    checks = []
    owner = SimpleNamespace(
        _lineage=SimpleNamespace(
            originals=SimpleNamespace(profile=SimpleNamespace(domain="application_db"))
        )
    )
    bound = SimpleNamespace(
        _owner=owner, record=authority(), recheck=lambda: checks.append("authority")
    )
    owner._inventory_policy = SimpleNamespace(recheck=lambda *_: checks.append("policy"))
    conn = SimpleNamespace(execute=lambda *_: SimpleNamespace(fetchone=lambda: (33, True)))
    change = SimpleNamespace(
        connection=conn, before=scan(), authority=bound, stored=_StoredC10(None, (), ())
    )
    monkeypatch.setattr(bootstrap, "_assert_change", lambda *_: checks.append("lease"))
    return owner, bound, change, checks


def test_only_complete_empty_scan_can_skip_the_import(originals):
    owner, bound, change, checks = originals
    assert bootstrap._empty_application(owner, object(), bound, change)
    assert checks[0] == checks[-1] == "lease"
    assert "policy" in checks and "authority" in checks


@pytest.mark.parametrize(
    "fault",
    [
        "head",
        "operation",
        "tail",
        "rows",
        "bytes",
        "digest",
        "omitted",
        "bool",
        "authority",
        "owner",
        "domain",
    ],
)
def test_partial_scope_or_corrupt_evidence_refuses(originals, fault):
    owner, bound, change, _ = originals
    before = change.before
    if fault == "head":
        change.stored = replace(change.stored, head=b"unexpected")
    elif fault == "operation":
        change.stored = replace(change.stored, operations=(b"unexpected",))
    elif fault == "tail":
        change.stored = replace(change.stored, tails=(b"unexpected",))
    elif fault == "rows":
        change.before = replace(before, row_counts=())
    elif fault == "bytes":
        change.before = replace(before, source_bytes=1)
    elif fault == "digest":
        change.before = replace(before, source_sha256="0" * 64)
    elif fault == "omitted":
        change.before = replace(before, rows=before.rows[:-1])
    elif fault == "bool":
        change.before = replace(before, row_counts=tuple((k, False) for k, _ in before.row_counts))
    elif fault == "authority":
        change.authority = SimpleNamespace(
            _owner=owner, record=authority("knowledge_db"), recheck=lambda: None
        )
    elif fault == "owner":
        bound._owner = object()
    else:
        owner._lineage.originals.profile.domain = "memory_db"
    with pytest.raises(EnrollmentError):
        bootstrap._empty_application(owner, object(), bound, change)


@pytest.mark.parametrize("observed", [None, (32, True), (33, False), (33, None)])
def test_missing_or_filtered_relation_and_nonempty_metadata_refuse(originals, observed):
    owner, bound, change, _ = originals
    change.connection.execute = lambda *_: SimpleNamespace(fetchone=lambda: observed)
    with pytest.raises(EnrollmentError):
        bootstrap._empty_application(owner, object(), bound, change)


def test_populated_source_requires_original_import_authentication(originals):
    owner, bound, change, _ = originals
    table = footprint._IDEMPOTENCY
    row, size = footprint._row(table, tuple(cells(table)))
    before = change.before
    tables = [
        {"name": name, "rows": [row] if name == table.name else []} for name in footprint._NAMES
    ]
    change.before = replace(
        before,
        source_sha256=digest(
            canonical_json({"format": "aep.current-source-30.v1", "tables": tables})
        ),
        rows=before.rows[:-1]
        + ((table.name, ((canonical_json(row["key"]), row["row_sha256"], size),)),),
        row_counts=before.row_counts[:-1] + ((table.name, 1),),
        source_bytes=size,
    )
    assert not bootstrap._empty_application(owner, object(), bound, change)


def test_no_detached_change_can_authorize_bootstrap():
    with pytest.raises(EnrollmentError):
        bootstrap._empty_application(object(), object(), object(), scan())


@pytest.mark.parametrize(
    "visible,empty", [(True, True), (True, False), (False, True), (None, True)]
)
def test_empty_budget_requires_unfiltered_physical_absence(visible, empty):
    table = next(t for t in footprint._TABLES if t.name in footprint._BUDGET_COLUMNS)
    connection = SimpleNamespace(
        execute=lambda *_: SimpleNamespace(fetchone=lambda: (visible, empty))
    )
    if visible is True:
        assert footprint._empty_budget(connection, table) is empty
    else:
        with pytest.raises(EnrollmentError):
            footprint._empty_budget(connection, table)
