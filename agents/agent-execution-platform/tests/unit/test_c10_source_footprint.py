"""Physical codec and bounds controls; synthetic rows grant no original custody."""

from types import SimpleNamespace

import pytest

from ai_support.deployment_control import budget_allocation_inventory as historical
from ai_support.deployment_control import c10_source_footprint as product
from ai_support.deployment_control import c10_source_guard as guard
from ai_support.deployment_control.configuration_evidence_migration import (
    BLOB_LIMITS,
    RETAINED_LIMIT,
)

# Independent forward contract: omissions cannot disappear from parametrization.
FORWARD_COLUMNS = {
    "aep.budget_allocations": (
        ("model_calls_limit", "bigint", True),
        ("model_calls_partitioned", "bigint", True),
        ("allocation_original", "bytea", True),
        ("allocation_original_sha256", "text", True),
    ),
    "aep.budget_envelopes": (
        ("model_calls_limit", "bigint", True),
        ("model_calls_held", "bigint", True),
        ("model_calls_children", "bigint", True),
    ),
    "aep.budget_projects": (
        ("model_calls_limit", "bigint", True),
        ("model_calls_partitioned", "bigint", True),
        ("partition_original", "bytea", True),
        ("partition_original_sha256", "text", True),
    ),
}
FORWARD_FIELDS = [
    (name, field, kind) for name, columns in FORWARD_COLUMNS.items() for field, kind, _ in columns
]


def forward_field(name, field):
    table = next(table for table in product._TABLES if table.name == name)
    index = next(i for i, column in enumerate(table.columns) if column.name == field)
    return table, index


def cells(table):
    values = []
    for column in table.columns:
        kind = column.sql_type
        if column.nullable:
            values.extend((True, 0, None))
        elif kind in ("jsonb", "bytea", "text[]"):
            values.extend((False, 2, "a" * 64))
        elif kind in ("bigint", "integer"):
            values.extend((False, 1, "1"))
        elif kind == "boolean":
            values.extend((False, 4, True))
        elif kind == "timestamptz":
            values.extend((False, 27, "2026-01-01T00:00:00.000000Z"))
        else:
            values.extend((False, 1, "a"))
    return values


def test_original_23_projection_and_public_contract_are_unchanged():
    assert len(historical._TABLES) == 23
    for old, current in zip(historical._TABLES, product._TABLES[:23], strict=True):
        assert current.name == old.name
        assert current.primary_key == old.primary_key
        assert current.global_visibility == old.global_visibility
        assert current.columns[: len(old.columns)] == old.columns
        assert [
            (column.name, column.sql_type, column.nullable)
            for column in current.columns[len(old.columns) :]
        ] == list(FORWARD_COLUMNS.get(old.name, ()))
        assert not {column.name for column in old.columns} & {
            field for field, _, _ in FORWARD_COLUMNS.get(old.name, ())
        }
        if old.name not in FORWARD_COLUMNS:
            assert current is old
    assert product._TABLES[23:] == (
        product._OPERATIONS,
        product._EVIDENCE,
        *product._ADDITIONAL,
    )
    assert tuple(table.name for table in product._TABLES) == product._NAMES
    assert len(product._TABLES) == len(set(product._NAMES)) == 30
    assert [c.name for c in product._EVIDENCE.columns][9:] == list(BLOB_LIMITS)
    assert (
        historical._catalog(
            {
                "binding": {"owner_role": "owner", "migration_role": "migration"},
                "schema": {"origin": {}},
            }
        )["inventory_version"]
        == "application-original-23-v1"
    )


@pytest.mark.parametrize("name,field,kind", FORWARD_FIELDS)
def test_forward_fields_preserve_null_and_fingerprint_each_physical_value(name, field, kind):
    table, index = forward_field(name, field)
    values = cells(table)
    null, null_size = product._row(table, tuple(values))
    if kind == "bigint":
        first, second = (False, 1, "0"), (False, 1, "1")
    elif kind == "bytea":
        # This is the SQL hash projection of two different same-length byte strings.
        first = (False, 137, product.digest(b"a" * 137))
        second = (False, 137, product.digest(b"b" * 137))
    else:
        # Physical capture bounds text but does not authenticate a digest record.
        first, second = (False, 64, "x" * 64), (False, 64, "y" * 64)
    values[3 * index : 3 * index + 3] = first
    before, size = product._row(table, tuple(values))
    values[3 * index : 3 * index + 3] = second
    after, after_size = product._row(table, tuple(values))
    assert len({row["row_sha256"] for row in (null, before, after)}) == 3
    assert before["key"] == after["key"] == null["key"]
    assert size == after_size == null_size + first[1]


@pytest.mark.parametrize(
    "name,field,kind", [case for case in FORWARD_FIELDS if case[2] != "bigint"]
)
def test_forward_original_and_digest_limits_bound_actual_octets(name, field, kind):
    table, index = forward_field(name, field)
    column = table.columns[index]
    limit = 8192 if kind == "bytea" else 64
    assert product._limit(table, column) == limit
    values = cells(table)
    _, base_size = product._row(table, tuple(values))
    value = product.digest(b"z" * limit) if kind == "bytea" else "\u00e9" * (limit // 2)
    values[3 * index : 3 * index + 3] = (False, limit, value)
    _, size = product._row(table, tuple(values))
    assert size == base_size + limit
    values[3 * index + 1] = limit + 1
    values[3 * index + 2] = product.digest(b"z" * (limit + 1)) if kind == "bytea" else value + "z"
    with pytest.raises(ValueError):
        product._row(table, tuple(values))


@pytest.mark.parametrize("name,field,kind", FORWARD_FIELDS)
@pytest.mark.parametrize("fault", [(True, 1, None), (True, 0, "0"), (1, 0, None), (False, 0, None)])
def test_forward_fields_refuse_malformed_null_cells(name, field, kind, fault):
    table, index = forward_field(name, field)
    values = cells(table)
    values[3 * index : 3 * index + 3] = fault
    with pytest.raises(ValueError):
        product._row(table, tuple(values))


@pytest.mark.parametrize(
    "name,field,kind", [case for case in FORWARD_FIELDS if case[2] == "bigint"]
)
@pytest.mark.parametrize("value", [str(-(2**63)), "-1", "0", str(2**63 - 1)])
def test_forward_amount_fingerprint_retains_signed_sql_domain(name, field, kind, value):
    table, index = forward_field(name, field)
    values = cells(table)
    values[3 * index : 3 * index + 3] = (False, len(value), value)
    product._row(table, tuple(values))


@pytest.mark.parametrize("value", [str(-(2**63) - 1), str(2**63), "-0", "01", "1e0", "1.0"])
def test_forward_amount_refuses_noncanonical_signed_sql_cells(value):
    table, index = forward_field("aep.budget_allocations", "model_calls_limit")
    values = cells(table)
    values[3 * index : 3 * index + 3] = (False, len(value), value)
    with pytest.raises(ValueError):
        product._row(table, tuple(values))


@pytest.mark.parametrize("name", FORWARD_COLUMNS)
def test_forward_aggregate_bounds_all_physical_columns_without_row_filter(name):
    table = next(table for table in product._TABLES if table.name == name)
    statements = []

    def execute(statement, params=None):
        statements.append(statement)
        if params is not None:
            assert params == (name,)
            assert "NOT EXISTS (SELECT FROM " + name + ")" in statement
            return SimpleNamespace(fetchone=lambda: (True, False))
        return SimpleNamespace(fetchone=lambda: (1, 100, True))

    assert product._aggregate(SimpleNamespace(execute=execute), table) == (1, 100, True)
    probe, statement = statements
    assert "row_security_active" in probe
    assert statement.endswith(" FROM " + name)
    assert "WHERE" not in statement and "JOIN" not in statement
    for field, kind, _ in FORWARD_COLUMNS[name]:
        expression = field + ("::text" if kind == "bigint" else "")
        length = f"CASE WHEN {field} IS NULL THEN 0 ELSE octet_length({expression}) END"
        assert f"({length})::bigint" in statement
        if kind != "bigint":
            assert f"({length})<={8192 if kind == 'bytea' else 64}" in statement


@pytest.mark.parametrize(
    "table,index",
    [(table, i) for table in product._TABLES for i in range(len(table.columns))],
    ids=[f"{table.name}.{c.name}" for table in product._TABLES for c in table.columns],
)
def test_every_projected_column_changes_the_fingerprint(table, index):
    values = cells(table)
    before, total = product._row(table, tuple(values))
    column = table.columns[index]
    if column.nullable:
        if column.sql_type == "timestamptz":
            changed = (False, 27, "2026-01-01T00:00:00.000001Z")
        elif column.sql_type in ("bigint", "integer"):
            changed = (False, 1, "2")
        elif column.sql_type == "text":
            changed = (False, 1, "b")
        else:
            changed = (False, 2, "b" * 64)
    elif column.sql_type in ("jsonb", "bytea", "text[]"):
        changed = (False, 2, "b" * 64)
    elif column.sql_type == "boolean":
        changed = (False, 5, False)
    elif column.sql_type == "timestamptz":
        changed = (False, 27, "2026-01-01T00:00:00.000001Z")
    else:
        changed = (False, 1, "2" if column.sql_type in ("bigint", "integer") else "b")
    values[3 * index : 3 * index + 3] = changed
    after, _ = product._row(table, tuple(values))
    assert before["row_sha256"] != after["row_sha256"]
    assert total == sum(cells(table)[1::3])


@pytest.mark.parametrize(
    "table,field",
    [
        (product._OPERATIONS, "context_bytes"),
        (product._OPERATIONS, "record"),
        (product._EVIDENCE, "metadata"),
        *[(product._EVIDENCE, name) for name in BLOB_LIMITS],
    ],
)
def test_exact_individual_limit_and_plus_one(table, field):
    values = cells(table)
    index = [c.name for c in table.columns].index(field)
    limit = product._limit(table, table.columns[index])
    values[3 * index + 1] = limit
    product._row(table, tuple(values))
    values[3 * index + 1] += 1
    with pytest.raises(ValueError):
        product._row(table, tuple(values))


def test_m31_envelope_charges_both_metadata_representations():
    table, values = product._EVIDENCE, cells(product._EVIDENCE)
    names = [c.name for c in table.columns]
    values[3 * names.index("metadata") + 1] = RETAINED_LIMIT
    values[3 * names.index("metadata_bytes") + 1] = RETAINED_LIMIT - 2 * len(BLOB_LIMITS)
    _, total = product._row(table, tuple(values))
    assert total == 2 * RETAINED_LIMIT + 7
    values[3 * names.index("metadata_bytes") + 1] += 1
    with pytest.raises(ValueError):
        product._row(table, tuple(values))


@pytest.mark.parametrize(
    "fault",
    [
        (4097, 0, True),
        (0, product.MAX_BYTES + 1, True),
        (1, 0, False),
        (None, 0, True),
        (1, None, True),
    ],
)
def test_invalid_aggregate_refuses_before_any_value_fetch(monkeypatch, fault):
    monkeypatch.setattr(product, "_empty_sources", lambda _: False)
    monkeypatch.setattr(guard, "_assert_current", lambda *_: None)
    monkeypatch.setattr(product, "_aggregate", lambda *_: fault)
    monkeypatch.setattr(product, "_scan", lambda *_: pytest.fail("unadmitted fetch"))
    with pytest.raises(ValueError):
        product._capture_current(SimpleNamespace(_opened_connection=object()), object())


@pytest.mark.parametrize("rows,total", [(4096, 0), (0, product.MAX_BYTES)])
def test_shared_exact_bounds_and_all_aggregates_precede_fetch(monkeypatch, rows, total):
    monkeypatch.setattr(product, "_empty_sources", lambda _: False)
    events = []
    monkeypatch.setattr(guard, "_assert_current", lambda *_: None)

    def aggregate(connection, table):
        events.append("aggregate")
        return (rows, total, True) if table is product._OPERATIONS else (0, 0, True)

    def scan(connection, table, count, size, check):
        assert events[:30] == ["aggregate"] * 30
        events.append("fetch")
        return {"name": table.name, "rows": []}

    monkeypatch.setattr(product, "_aggregate", aggregate)
    monkeypatch.setattr(product, "_scan", scan)
    result = product._capture_current(SimpleNamespace(_opened_connection=object()), object())
    assert result.source_bytes == total
    assert sum(dict(result.row_counts).values()) == rows


@pytest.mark.parametrize("fault", ["rows", "bytes"])
def test_shared_bound_cannot_reset_per_table(monkeypatch, fault):
    monkeypatch.setattr(product, "_empty_sources", lambda _: False)
    monkeypatch.setattr(guard, "_assert_current", lambda *_: None)
    monkeypatch.setattr(
        product,
        "_aggregate",
        lambda *_: (2049, 0, True) if fault == "rows" else (0, product.MAX_BYTES // 2 + 1, True),
    )
    monkeypatch.setattr(product, "_scan", lambda *_: pytest.fail("unadmitted fetch"))
    with pytest.raises(ValueError):
        product._capture_current(SimpleNamespace(_opened_connection=object()), object())


class Cursor:
    def __init__(self, rows):
        self.rows, self.closed = rows, False

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.closed = True

    def execute(self, statement, parameters):
        assert parameters == (4097,)

    def __iter__(self):
        yield from self.rows


@pytest.mark.parametrize("fault", ["4097th", "duplicate", "missing", "bytes"])
def test_stream_rejects_growth_duplicates_and_incomplete_read_and_closes(fault):
    table = product._OPERATIONS
    row = tuple(cells(table))
    rows = [row] * (4097 if fault == "4097th" else 2)
    count = 4096 if fault == "4097th" else 3 if fault == "missing" else 2
    size = sum(row[1::3]) * count - (1 if fault == "bytes" else 0)
    cursor = Cursor(rows)
    connection = SimpleNamespace(cursor=lambda **_: cursor)
    with pytest.raises(ValueError):
        product._scan(connection, table, count, size, lambda: None)
    assert cursor.closed


@pytest.mark.parametrize("response", [None, (29, True), (30, None), (30, 1)])
def test_incomplete_visibility_never_selects_an_empty_scan(response):
    connection = SimpleNamespace(execute=lambda *_: SimpleNamespace(fetchone=lambda: response))
    with pytest.raises(ValueError, match="c10_source_incomplete"):
        product._empty_sources(connection)


@pytest.mark.parametrize("lost", [False, True])
def test_empty_scan_is_complete_rechecked_and_uses_the_same_digest(monkeypatch, lost):
    checks = []

    def execute(sql, args):
        assert checks == ["lease"]
        assert args == (list(product._NAMES),)
        assert all(sql.count(f"NOT EXISTS (SELECT FROM {name})") == 1 for name in product._NAMES)
        return SimpleNamespace(fetchone=lambda: (30, True))

    def check(*_):
        checks.append("lease")
        if lost and len(checks) == 2:
            raise ValueError("lost")

    owner = SimpleNamespace(_opened_connection=SimpleNamespace(execute=execute))
    monkeypatch.setattr(guard, "_assert_current", check)
    if lost:
        with pytest.raises(ValueError, match="lost"):
            product._capture_current(owner, object())
    else:
        observed = product._capture_current(owner, object())
        product._verify_scan(observed)
        assert observed.source_bytes == 0
        assert observed.row_counts == tuple((name, 0) for name in product._NAMES)
    assert checks == ["lease", "lease"]


def test_detached_result_cannot_be_a_lease():
    with pytest.raises(ValueError):
        product._capture_current(object(), product._CurrentSourceFootprint("a" * 64, (), 0, ()))


@pytest.mark.parametrize("phase", ["entry", "aggregate", "scan", "row", "final"])
def test_custody_loss_refuses_each_capture_phase_and_joins_cursor(monkeypatch, phase):
    monkeypatch.setattr(product, "_empty_sources", lambda _: False)
    table = product._TABLES[0]
    row = tuple(cells(table))
    size = sum(row[1::3])
    cursor = Cursor([row])
    owner, lease = (
        SimpleNamespace(_opened_connection=SimpleNamespace(cursor=lambda **_: cursor)),
        object(),
    )
    checks, aggregates, scans = [], [], []
    # Entry; 30 aggregate checks; first scan; row check; remaining 29 scans; final.
    refuse_at = {"entry": 1, "aggregate": 2, "scan": 32, "row": 33, "final": 63}[phase]

    def check(actual_owner, actual_lease):
        assert actual_owner is owner and actual_lease is lease
        checks.append(None)
        if len(checks) == refuse_at:
            raise ValueError("custody_lost")

    def aggregate(connection, current):
        assert connection is owner._opened_connection
        aggregates.append(current.name)
        return (1, size, True) if current is table else (0, 0, True)

    original_scan = product._scan

    def scan(connection, current, count, total, check):
        scans.append(current.name)
        if current is table:
            return original_scan(connection, current, count, total, check)
        return {"name": current.name, "rows": []}

    monkeypatch.setattr(guard, "_assert_current", check)
    monkeypatch.setattr(product, "_aggregate", aggregate)
    monkeypatch.setattr(product, "_scan", scan)
    with pytest.raises(ValueError, match="custody_lost"):
        product._capture_current(owner, lease)
    assert len(checks) == refuse_at
    if phase in ("entry", "aggregate"):
        assert not aggregates and not scans
    elif phase == "scan":
        assert len(aggregates) == 30 and not scans
    else:
        assert cursor.closed
        assert len(scans) == (1 if phase == "row" else 30)


def test_five_additions_include_all_columns_and_original_integer_status():
    assert [table.name for table in product._ADDITIONAL] == [
        "aep.project_model_qualifications",
        "aep.project_model_disablement_audit",
        "aep.project_model_disablement_outbox",
        "aep.project_model_configurations",
        "aep.idempotency_requests",
    ]
    assert [len(table.columns) for table in product._ADDITIONAL] == [17, 6, 6, 10, 10]
    status = next(column for column in product._IDEMPOTENCY.columns if column.name == "status")
    assert status.sql_type == "integer"
    assert product._expression(status) == "status::text"
    assert "octet_length(status::text)" in product._length(status)


@pytest.mark.parametrize("value", (-(2**31), -1, 0, 1, 2**31 - 1))
def test_status_integer_fingerprint_has_exact_signed32_domain(value):
    column = next(column for column in product._IDEMPOTENCY.columns if column.name == "status")
    cell = product._cell(column, False, len(str(value)), str(value))
    assert cell == dict(sql_type="integer", is_null=False, value=str(value))


@pytest.mark.parametrize(
    "value", (str(-(2**31) - 1), str(2**31), "-0", "01", "1.0", "true", "1e0", "")
)
def test_status_integer_rejects_noncanonical_or_bigint_fallback(value):
    column = next(column for column in product._IDEMPOTENCY.columns if column.name == "status")
    with pytest.raises(ValueError):
        product._cell(column, False, len(value), value)


@pytest.mark.parametrize("name,limit", list(product._QUALIFICATION_BLOBS.items()))
def test_qualification_individual_blob_limit_is_exact(name, limit):
    table = product._QUALIFICATIONS
    values = cells(table)
    index = [c.name for c in table.columns].index(name)
    values[3 * index : 3 * index + 3] = (False, limit, "a" * 64)
    product._row(table, tuple(values))
    values[3 * index + 1] += 1
    with pytest.raises(ValueError):
        product._row(table, tuple(values))


def test_qualification_two_mib_envelope_includes_nullable_response():
    table = product._QUALIFICATIONS
    values = cells(table)
    names = [c.name for c in table.columns]
    fixed = sum(
        values[3 * names.index(name) + 1]
        for name in product._QUALIFICATION_BLOBS
        if name not in ("approval_bytes", "response_bytes")
    )
    for name, size in (("approval_bytes", 1048576), ("response_bytes", 1048576 - fixed)):
        index = names.index(name)
        values[3 * index : 3 * index + 3] = (False, size, "b" * 64)
    row, total = product._row(table, tuple(values))
    assert row["bytes"] == total and total > 2097152
    values[3 * names.index("response_bytes") + 1] += 1
    with pytest.raises(ValueError):
        product._row(table, tuple(values))


def test_detached_capture_retains_immutable_typed_key_rows_for_actual_delta(monkeypatch):
    monkeypatch.setattr(product, "_empty_sources", lambda _: False)
    monkeypatch.setattr(guard, "_assert_current", lambda *_: None)
    row, size = product._row(product._IDEMPOTENCY, tuple(cells(product._IDEMPOTENCY)))
    monkeypatch.setattr(
        product,
        "_aggregate",
        lambda _, table: (1, size, True) if table is product._IDEMPOTENCY else (0, 0, True),
    )
    monkeypatch.setattr(
        product,
        "_scan",
        lambda _, table, *args: {
            "name": table.name,
            "rows": [row] if table is product._IDEMPOTENCY else [],
        },
    )
    captured = product._capture_current(SimpleNamespace(_opened_connection=object()), object())
    assert captured.rows[-1] == (
        product._IDEMPOTENCY.name,
        ((product.canonical_json(row["key"]), row["row_sha256"], size),),
    )
    assert sum(len(rows) for _, rows in captured.rows) == 1
