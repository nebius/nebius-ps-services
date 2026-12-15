"""Private physical 30-source capture; detached fingerprints grant no authority."""

import re
from dataclasses import dataclass, replace

from psycopg.rows import tuple_row

from ai_support.contracts import canonical_json, strict_json
from ai_support.domain_budgets.enrollment_records import MAX_BYTES, MAX_ROWS, natural, require, sha

from . import budget_allocation_inventory as historical
from . import case_verification_schema as case
from .configuration_evidence_migration import BLOB_LIMITS, RETAINED_LIMIT
from .configuration_inputs import digest

_Column, _Table = historical._Column, historical._Table
# Current physical columns extend the frozen inventory without changing its codec
# or historical descriptors. Nullable predecessor rows still enter this census.
_BUDGET_COLUMNS = {
    "aep.budget_allocations": (
        _Column("model_calls_limit", "bigint", True),
        _Column("model_calls_partitioned", "bigint", True),
        _Column("allocation_original", "bytea", True),
        _Column("allocation_original_sha256", "text", True),
    ),
    "aep.budget_envelopes": (
        _Column("model_calls_limit", "bigint", True),
        _Column("model_calls_held", "bigint", True),
        _Column("model_calls_children", "bigint", True),
    ),
    "aep.budget_projects": (
        _Column("model_calls_limit", "bigint", True),
        _Column("model_calls_partitioned", "bigint", True),
        _Column("partition_original", "bytea", True),
        _Column("partition_original_sha256", "text", True),
    ),
}
_BUDGET_ORIGINAL_LIMITS = {
    ("aep.budget_allocations", "allocation_original"): 8192,
    ("aep.budget_allocations", "allocation_original_sha256"): 64,
    ("aep.budget_projects", "partition_original"): 8192,
    ("aep.budget_projects", "partition_original_sha256"): 64,
}
_OPERATIONS = _Table(
    "aep.project_model_operations",
    ("tenant_id", "application_project_id", "operation_id"),
    tuple(
        _Column(name, kind, name == "send_claimed_at")
        for name, kind in (
            ("tenant_id", "text"),
            ("application_project_id", "text"),
            ("configuration_id", "text"),
            ("revision", "bigint"),
            ("operation_id", "text"),
            ("candidate_digest", "text"),
            ("principal_id", "text"),
            ("session_hash", "text"),
            ("environment_id", "text"),
            ("kind", "text"),
            ("state", "text"),
            ("context_bytes", "bytea"),
            ("record", "jsonb"),
            ("send_claimed_at", "timestamptz"),
        )
    ),
    "c10_accounting_original",
)
_EVIDENCE = _Table(
    "aep.configuration_evidence",
    ("deployment_id", "environment_id", "review_evidence_id"),
    tuple(
        _Column(name, kind, False)
        for name, kind in (
            ("deployment_id", "text"),
            ("environment_id", "text"),
            ("review_evidence_id", "text"),
            ("evidence_artifact_id", "text"),
            ("operation_id", "text"),
            ("request_sha256", "text"),
            ("metadata", "jsonb"),
            ("metadata_bytes", "bytea"),
            ("metadata_sha256", "text"),
            *((name, "bytea") for name in BLOB_LIMITS),
        )
    ),
    "existing-protected-owner",
)
_QUALIFICATION_BLOBS = {
    "qualification_bytes": 262144,
    "approval_bytes": 1048576,
    "request_bytes": 65536,
    "response_bytes": 1048576,
    "transcript_bytes": 65536,
    "observation_bytes": 65536,
}
_QUALIFICATIONS = _Table(
    "aep.project_model_qualifications",
    ("tenant_id", "application_project_id", "qualification_id"),
    tuple(
        _Column(name, kind, name == "response_bytes")
        for name, kind in (
            ("tenant_id", "text"),
            ("application_project_id", "text"),
            ("configuration_id", "text"),
            ("revision", "bigint"),
            ("operation_id", "text"),
            ("qualification_id", "text"),
            ("deployment_id", "text"),
            ("environment_id", "text"),
            ("completion_sha256", "text"),
            ("qualification_bytes", "bytea"),
            ("qualification_sha256", "text"),
            ("approval_bytes", "bytea"),
            ("request_bytes", "bytea"),
            ("response_bytes", "bytea"),
            ("transcript_bytes", "bytea"),
            ("observation_bytes", "bytea"),
            ("valid_until", "timestamptz"),
        )
    ),
    "ordinary_source_original",
)
_DISABLEMENT = tuple(
    _Table(
        "aep.project_model_disablement_" + suffix,
        ("tenant_id", "application_project_id", "operation_id"),
        tuple(
            _Column(name, kind, False)
            for name, kind in (
                ("tenant_id", "text"),
                ("application_project_id", "text"),
                ("configuration_id", "text"),
                ("revision", "bigint"),
                ("operation_id", "text"),
                ("record", "jsonb"),
            )
        ),
        "ordinary_source_original",
    )
    for suffix in ("audit", "outbox")
)
_HEADS = _Table(
    "aep.project_model_configurations",
    ("tenant_id", "application_project_id", "configuration_id"),
    tuple(
        _Column(name, kind, name in ("active_revision", "credential_generation"))
        for name, kind in (
            ("tenant_id", "text"),
            ("application_project_id", "text"),
            ("configuration_id", "text"),
            ("environment_id", "text"),
            ("revision", "bigint"),
            ("active_revision", "bigint"),
            ("credential_generation", "bigint"),
            ("state", "text"),
            ("blocking_codes", "jsonb"),
            ("page_key", "bytea"),
        )
    ),
    "ordinary_source_original",
)
_IDEMPOTENCY = _Table(
    "aep.idempotency_requests",
    ("tenant_id", "principal_id", "operation", "target", "retry_key"),
    tuple(
        _Column(name, kind, False)
        for name, kind in (
            ("tenant_id", "text"),
            ("principal_id", "text"),
            ("operation", "text"),
            ("target", "text"),
            ("retry_key", "text"),
            ("request_digest", "text"),
            ("status", "integer"),
            ("response", "jsonb"),
            ("location", "text"),
            ("expires_at", "timestamptz"),
        )
    ),
    "ordinary_source_original",
)
_ADDITIONAL = (_QUALIFICATIONS, *_DISABLEMENT, _HEADS, _IDEMPOTENCY)
_TABLES = (
    *(
        replace(table, columns=table.columns + _BUDGET_COLUMNS[table.name])
        if table.name in _BUDGET_COLUMNS
        else table
        for table in historical._TABLES
    ),
    _OPERATIONS,
    _EVIDENCE,
    *_ADDITIONAL,
)
_NAMES = tuple(table.name for table in _TABLES)


@dataclass(frozen=True, slots=True, repr=False)
class _CurrentSourceFootprint:
    """A detached result, never an admission token or a complete writer census."""

    source_sha256: str
    row_counts: tuple[tuple[str, int], ...]
    source_bytes: int
    rows: tuple[tuple[str, tuple[tuple[bytes, str, int], ...]], ...]


# These limits are used only by the separate Case reader. The v3 descriptor
# set and the digest of the 30 historical sources must never change.
_CASE_BLOBS = {
    ("aep." + case.ORIGINALS, "record"): case.ORIGINAL_LIMIT,
    ("aep." + case.OBSERVATIONS, "record"): case.OBSERVATION_LIMIT,
    ("aep." + case.OBSERVATIONS, "report"): case.REPORT_LIMIT,
}


def _limit(table, column):
    if (table.name, column.name) in _CASE_BLOBS:
        return _CASE_BLOBS[table.name, column.name]
    if (table.name, column.name) in _BUDGET_ORIGINAL_LIMITS:
        return _BUDGET_ORIGINAL_LIMITS[table.name, column.name]
    if table is _QUALIFICATIONS and column.name in _QUALIFICATION_BLOBS:
        return _QUALIFICATION_BLOBS[column.name]
    if table is _HEADS and column.name == "page_key":
        return 32
    if table is _OPERATIONS and column.name in ("context_bytes", "record"):
        return 256 * 1024
    if table is _EVIDENCE:
        if column.name in ("metadata", "metadata_bytes"):
            return RETAINED_LIMIT
        if column.sql_type == "bytea":
            return BLOB_LIMITS[column.name]
    return historical._limit(table, column)


def _expression(column):
    return (
        column.name + "::text" if column.sql_type == "integer" else historical._expression(column)
    )


def _length(column):
    return f"CASE WHEN {column.name} IS NULL THEN 0 ELSE octet_length({_expression(column)}) END"


def _cell(column, is_null, size, value):
    if column.sql_type != "integer":
        return historical._cell(column, is_null, size, value)
    require(type(is_null) is bool and not is_null)
    require(type(value) is str and re.fullmatch(r"-?(0|[1-9][0-9]*)", value) is not None)
    require(value != "-0" and len(value) == size and -(2**31) <= int(value) < 2**31)
    return {"sql_type": "integer", "is_null": False, "value": value}


# The complete catalog and transaction identity were verified by the owner.
# FORCE RLS is intentional. Only the fixed migration login's permissive policy
# makes a scoped table wholly visible, and a restrictive policy could narrow it.
_VISIBLE_SQL = """(
    c.relkind='r' AND c.relowner=current_user::regrole::oid AND
    (NOT c.relrowsecurity OR (
        c.relforcerowsecurity AND pg_catalog.row_security_active(c.oid)
        AND EXISTS (
            SELECT FROM pg_catalog.pg_policy p WHERE p.polrelid=c.oid
            AND p.polpermissive AND p.polcmd IN ('r','*')
            AND p.polroles=ARRAY[c.relowner]
            AND pg_catalog.pg_get_expr(p.polqual,p.polrelid,false)
                = '(SESSION_USER = ' || pg_catalog.quote_literal(session_user) || '::name)'
        )
        AND NOT EXISTS (
            SELECT FROM pg_catalog.pg_policy p WHERE p.polrelid=c.oid
            AND NOT p.polpermissive AND p.polcmd IN ('r','*')
        )
    ))
)"""


def _empty_budget(connection, table):
    """Prove absence under the verified catalog before projecting financial fields."""
    require(table.name in _BUDGET_COLUMNS)
    result = connection.execute(
        f"SELECT {_VISIBLE_SQL}, NOT EXISTS (SELECT FROM {table.name}) "
        "FROM pg_catalog.pg_class c WHERE c.oid=pg_catalog.to_regclass(%s)",
        (table.name,),
    ).fetchone()
    require(result is not None, "c10_source_incomplete")
    visible, empty = result
    require(visible is True and type(empty) is bool, "c10_source_incomplete")
    return empty


def _aggregate(connection, table):
    # Empty relations have no typed cells, including before the forward budget
    # migration. Never fall back after a failed projection of a populated table.
    if table.name in _BUDGET_COLUMNS and _empty_budget(connection, table):
        return 0, 0, True
    lengths = [_length(column) for column in table.columns]
    bounds = [
        f"({length})<={_limit(table, column)}"
        for column, length in zip(table.columns, lengths, strict=True)
    ]
    if table is _EVIDENCE:
        # M31's envelope includes the retained metadata bytes and all 18 blobs.
        # The physical census additionally charges metadata's SQL JSONB text.
        envelope = "+".join(
            f"octet_length({name})::bigint" for name in ("metadata_bytes", *BLOB_LIMITS)
        )
        bounds.append(f"({envelope})<={RETAINED_LIMIT}")
    if table is _QUALIFICATIONS:
        bounds.append(
            "("
            + "+".join(f"coalesce(octet_length({name}),0)::bigint" for name in _QUALIFICATION_BLOBS)
            + ")<=2097152"
        )
    size = "+".join(f"({length})::bigint" for length in lengths)
    return connection.execute(
        f"SELECT count(*),coalesce(sum({size}),0)::bigint,"
        f"coalesce(bool_and({' AND '.join(bounds)}),true) FROM {table.name}"
    ).fetchone()


def _row(table, values):
    require(type(values) is tuple and len(values) == len(table.columns) * 3)
    cells, total, sizes = {}, 0, {}
    for index, column in enumerate(table.columns):
        is_null, size, value = values[3 * index : 3 * index + 3]
        natural(size, _limit(table, column))
        cells[column.name] = _cell(column, is_null, size, value)
        sizes[column.name] = size
        total += size
    if table is _EVIDENCE:
        natural(sum(sizes[name] for name in ("metadata_bytes", *BLOB_LIMITS)), RETAINED_LIMIT)
    if table is _QUALIFICATIONS:
        natural(sum(sizes[name] for name in _QUALIFICATION_BLOBS), 2097152)
    if table.name in ("aep." + case.ORIGINALS, "aep." + case.OBSERVATIONS):
        from ai_support.domain_budgets.enrollment_records import operation_id

        for name, cell in cells.items():
            if cell["sql_type"] == "bytea":
                require(
                    sizes[name] > 0 and cell["value"]["sha256"] == cells[name + "_sha256"]["value"]
                )
            elif not name.endswith("_sha256"):
                operation_id(cell["value"])
    key = [cells[name] for name in table.primary_key]
    require(all(not cell["is_null"] for cell in key))
    return {
        "key": key,
        "bytes": total,
        "row_sha256": digest(
            canonical_json(
                {
                    "format": "aep.current-source-row.v1",
                    "table": table.name,
                    "key": key,
                    "cells": [digest(canonical_json(cells[c.name])) for c in table.columns],
                }
            )
        ),
    }, total


def _scan(connection, table, count, total, check):
    if table.name in _BUDGET_COLUMNS and count == 0:
        require(total == 0 and _empty_budget(connection, table), "c10_source_incomplete")
        return {"name": table.name, "rows": []}
    fields: list[str] = []
    for column in table.columns:
        expression, length = _expression(column), _length(column)
        if column.sql_type in ("bytea", "jsonb", "text[]"):
            raw = expression if column.sql_type == "bytea" else f"convert_to({expression},'UTF8')"
            expression = f"encode(sha256({raw}),'hex')"
        elif column.sql_type == "boolean":
            expression = column.name
        fields.extend(
            (
                f"{column.name} IS NULL",
                length,
                f"CASE WHEN ({length})<={_limit(table, column)} THEN {expression} END",
            )
        )
    rows: list[dict] = []
    actual_bytes = 0
    with connection.cursor(name="current_source_rows", row_factory=tuple_row) as cursor:
        cursor.itersize = 1
        cursor.execute(f"SELECT {','.join(fields)} FROM {table.name} LIMIT %s", (MAX_ROWS + 1,))
        for values in cursor:
            check()
            require(len(rows) < count, "c10_source_limits")
            row, length = _row(table, values)
            actual_bytes += length
            require(actual_bytes <= total, "c10_source_limits")
            rows.append(row)
    require(len(rows) == count and actual_bytes == total, "c10_source_incomplete")
    rows.sort(key=lambda row: canonical_json(row["key"]))
    keys = [canonical_json(row["key"]) for row in rows]
    require(all(a < b for a, b in zip(keys, keys[1:], strict=False)), "c10_source_incomplete")
    return {"name": table.name, "rows": rows}


def _empty_sources(connection):
    """Observe every fixed relation in a single statement under the source locks."""
    require(len(_NAMES) == 30)
    empty = " AND ".join(f"NOT EXISTS (SELECT FROM {name})" for name in _NAMES)
    result = connection.execute(
        f"SELECT count(DISTINCT c.oid) FILTER (WHERE {_VISIBLE_SQL}), {empty} "
        "FROM pg_catalog.pg_class c WHERE c.oid=ANY("
        "SELECT pg_catalog.to_regclass(name)::oid FROM pg_catalog.unnest(%s::text[]) name)",
        (list(_NAMES),),
    ).fetchone()
    require(
        result is not None and result[0] == len(_NAMES) and type(result[1]) is bool,
        "c10_source_incomplete",
    )
    return result[1]


def _capture_current(owner, lease):
    """Count every physical row once, including rows unreachable from grants.

    Logical grant validation remains the separate existing 1024-grant path.
    Its joined accounting and _additional bytes must never be added here.
    """
    from .c10_source_guard import _assert_current

    def check():
        _assert_current(owner, lease)

    check()
    if _empty_sources(owner._opened_connection):
        check()
        return _footprint([{"name": name, "rows": []} for name in _NAMES], [0] * len(_NAMES), 0)
    return _physical_census(owner._opened_connection, check)


def _capture_publisher(lease):
    """Only the registered publisher worker can scan its own guarded connection."""
    from .allocation_publisher_source import _assert_current, _verify_lease

    connection = _assert_current(lease)

    def check():
        require(_verify_lease(lease) is connection, "c10_source_owner_unavailable")

    result = _physical_census(connection, check)
    require(_assert_current(lease) is connection, "c10_source_owner_unavailable")
    return result


def _physical_census(connection, check):
    """Shared physical projection. Its return value carries no authority."""
    counts: list[int] = []
    totals: list[int] = []
    # Admit the entire physical footprint before fetching any source values.
    for table in _TABLES:
        check()
        count, total, valid = _aggregate(connection, table)
        natural(count, MAX_ROWS - sum(counts))
        natural(total, MAX_BYTES - sum(totals))
        require(valid is True, "c10_source_limits")
        counts.append(count)
        totals.append(total)
    tables = []
    for table, count, total in zip(_TABLES, counts, totals, strict=True):
        check()
        tables.append(_scan(connection, table, count, total, check))
    check()
    return _footprint(tables, counts, sum(totals))


def _footprint(tables, counts, total):
    return _CurrentSourceFootprint(
        digest(canonical_json({"format": "aep.current-source-30.v1", "tables": tables})),
        tuple(zip(_NAMES, counts, strict=True)),
        total,
        tuple(
            (
                table["name"],
                tuple(
                    (canonical_json(row["key"]), row["row_sha256"], row["bytes"])
                    for row in table["rows"]
                ),
            )
            for table in tables
        ),
    )


def _checked_projection(tables, rows):
    """Validate detached fixed scanner rows. Never acquires custody."""
    require(type(rows) is tuple and len(tables) == len(rows))
    counts = []
    total = count = 0
    encoded = []
    for table, pair in zip(tables, rows, strict=True):
        require(type(pair) is tuple and len(pair) == 2)
        relation, entries = pair
        require(table.name == relation and type(entries) is tuple)
        natural(len(entries), MAX_ROWS - count)
        count += len(entries)
        counts.append((relation, len(entries)))
        items = []
        previous = None
        columns = {col.name: col for col in table.columns}
        for row in entries:
            require(type(row) is tuple and len(row) == 3)
            key, checksum, size = row
            natural(size, MAX_BYTES - total)
            total += size
            sha(checksum)
            require(type(key) is bytes and (previous is None or previous < key))
            parsed = strict_json(key, max_bytes=MAX_BYTES)
            require(
                type(parsed) is list
                and len(parsed) == len(table.primary_key)
                and canonical_json(parsed) == key
            )
            key_bytes = 0
            for name, cell in zip(table.primary_key, parsed, strict=True):
                col = columns[name]
                require(type(cell) is dict and cell.get("is_null") is False)
                value = cell.get("value")
                require(type(value) is str)
                length = len(value.encode("utf-8"))
                require(_cell(col, False, length, value) == cell)
                key_bytes += length
            require(0 < key_bytes <= size)
            items.append(dict(key=parsed, row_sha256=checksum, bytes=size))
            previous = key
        encoded.append(dict(name=relation, rows=items))
    return tuple(counts), total, encoded


def _verify_scan(scan):
    require(type(scan) is _CurrentSourceFootprint)
    counts, total, tables = _checked_projection(_TABLES, scan.rows)
    require(type(scan.row_counts) is tuple and all(type(n) is int for _, n in scan.row_counts))
    require(
        counts == scan.row_counts and type(scan.source_bytes) is int and scan.source_bytes == total
    )
    require(
        scan.source_sha256
        == digest(canonical_json(dict(format="aep.current-source-30.v1", tables=tables)))
    )
