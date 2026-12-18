"""Fixed original application inventory. No enrollment, current policy or runtime grant."""

from __future__ import annotations

import base64
import re
from dataclasses import dataclass
from types import MethodType

from psycopg.rows import tuple_row

from ai_support.contracts import canonical_json, strict_json

from .budget_allocation_authority import (
    _AllocationAuthority,
    _closed,
    _decode,
    _nat,
    _original_owner,
    _require,
    _sha,
    _text,
    _utc6,
)
from .configuration_inputs import digest

_MIB = 1024**2
_LIMIT = 64 * _MIB
_ROWS = 4096
_DIMENSIONS = ("tokens", "tool_calls", "cost_microunits")
_UNSUPPORTED = frozenset(
    (
        "domain_budget_claim",
        "foreign_configuration_scope",
        "physical_allocation_claim",
        "tenant_policy_claim",
        "unlinked_verification_history",
    )
)
_PG_TYPES = {
    "bigint": "int8",
    "boolean": "bool",
    "text[]": "_text",
    "text": "text",
    "jsonb": "jsonb",
    "bytea": "bytea",
    "timestamptz": "timestamptz",
}


@dataclass(frozen=True, slots=True)
class _Column:
    name: str
    sql_type: str
    nullable: bool


@dataclass(frozen=True, slots=True)
class _Table:
    name: str
    primary_key: tuple[str, ...]
    columns: tuple[_Column, ...]
    global_visibility: str


# Source-owned inventory; no caller relation, schema discovery or runtime contract file.
_TABLES = (
    _Table(
        "aep.budget_allocations",
        ("tenant_id",),
        (
            _Column("tenant_id", "text", False),
            _Column("domain", "text", False),
            _Column("policy_digest", "text", False),
            _Column("window_id", "text", False),
            _Column("recovery_id", "text", False),
            _Column("window_start", "timestamptz", False),
            _Column("window_end", "timestamptz", False),
            _Column("fence", "bigint", False),
            _Column("closed", "boolean", False),
            _Column("fence_receipt", "jsonb", True),
            _Column("tokens_limit", "bigint", False),
            _Column("tokens_partitioned", "bigint", False),
            _Column("tool_calls_limit", "bigint", False),
            _Column("tool_calls_partitioned", "bigint", False),
            _Column("cost_microunits_limit", "bigint", False),
            _Column("cost_microunits_partitioned", "bigint", False),
        ),
        "allocation_inventory_original",
    ),
    _Table(
        "aep.budget_envelopes",
        ("tenant_id", "application_project_id", "envelope_id"),
        (
            _Column("tenant_id", "text", False),
            _Column("application_project_id", "text", False),
            _Column("envelope_id", "text", False),
            _Column("parent_id", "text", True),
            _Column("root_id", "text", False),
            _Column("owner_kind", "text", False),
            _Column("owner_id", "text", False),
            _Column("revision", "bigint", False),
            _Column("deadline", "timestamptz", False),
            _Column("path", "text[]", False),
            _Column("tokens_limit", "bigint", False),
            _Column("tokens_held", "bigint", False),
            _Column("tokens_children", "bigint", False),
            _Column("tool_calls_limit", "bigint", False),
            _Column("tool_calls_held", "bigint", False),
            _Column("tool_calls_children", "bigint", False),
            _Column("cost_microunits_limit", "bigint", False),
            _Column("cost_microunits_held", "bigint", False),
            _Column("cost_microunits_children", "bigint", False),
        ),
        "allocation_inventory_original",
    ),
    _Table(
        "aep.budget_intents",
        ("tenant_id", "application_project_id", "request_id"),
        (
            _Column("tenant_id", "text", False),
            _Column("application_project_id", "text", False),
            _Column("request_id", "text", False),
            _Column("record", "jsonb", False),
        ),
        "allocation_inventory_original",
    ),
    _Table(
        "aep.budget_operations",
        ("tenant_id", "application_project_id", "operation_id"),
        (
            _Column("tenant_id", "text", False),
            _Column("application_project_id", "text", False),
            _Column("operation_id", "text", False),
            _Column("request_id", "text", False),
        ),
        "allocation_inventory_original",
    ),
    _Table(
        "aep.budget_projects",
        ("tenant_id", "application_project_id"),
        (
            _Column("tenant_id", "text", False),
            _Column("application_project_id", "text", False),
            _Column("tokens_limit", "bigint", False),
            _Column("tokens_partitioned", "bigint", False),
            _Column("tool_calls_limit", "bigint", False),
            _Column("tool_calls_partitioned", "bigint", False),
            _Column("cost_microunits_limit", "bigint", False),
            _Column("cost_microunits_partitioned", "bigint", False),
        ),
        "allocation_inventory_original",
    ),
    _Table(
        "aep.budget_requests",
        ("tenant_id", "application_project_id", "request_id"),
        (
            _Column("tenant_id", "text", False),
            _Column("application_project_id", "text", False),
            _Column("request_id", "text", False),
            _Column("envelope_id", "text", False),
            _Column("semantic", "jsonb", False),
            _Column("receipt", "jsonb", False),
        ),
        "allocation_inventory_original",
    ),
    _Table(
        "aep.configuration_pending_publications",
        ("deployment_id", "environment_id", "publication_id"),
        (
            _Column("deployment_id", "text", False),
            _Column("environment_id", "text", False),
            _Column("record", "bytea", False),
            _Column("record_sha256", "text", False),
            _Column("publication_id", "text", False),
            _Column("operation_id", "text", False),
            _Column("request_sha256", "text", False),
            _Column("generation", "bigint", False),
            _Column("verification_id", "text", False),
            _Column("publisher_reference", "bytea", False),
        ),
        "existing-protected-owner",
    ),
    _Table(
        "aep.configuration_publication_activations",
        ("deployment_id", "environment_id", "generation"),
        (
            _Column("deployment_id", "text", False),
            _Column("environment_id", "text", False),
            _Column("record", "bytea", False),
            _Column("record_sha256", "text", False),
            _Column("operation_id", "text", False),
            _Column("request_sha256", "text", False),
            _Column("generation", "bigint", False),
            _Column("publication_id", "text", False),
        ),
        "existing-protected-owner",
    ),
    _Table(
        "aep.configuration_publication_heads",
        ("deployment_id", "environment_id"),
        (
            _Column("deployment_id", "text", False),
            _Column("environment_id", "text", False),
            _Column("revision", "bigint", False),
            _Column("desired_generation", "bigint", False),
            _Column("active_generation", "bigint", True),
            _Column("fence", "bigint", False),
            _Column("lease_uid", "text", False),
            _Column("holder_identity", "text", False),
            _Column("recovery_generation", "text", False),
            _Column("policy_sha256", "text", False),
        ),
        "existing-protected-owner",
    ),
    _Table(
        "aep.configuration_publication_imports",
        ("deployment_id", "environment_id", "generation"),
        (
            _Column("deployment_id", "text", False),
            _Column("environment_id", "text", False),
            _Column("record", "bytea", False),
            _Column("record_sha256", "text", False),
            _Column("generation", "bigint", False),
            _Column("operation_id", "text", False),
            _Column("request_sha256", "text", False),
            _Column("configuration_digest", "text", False),
            _Column("original_inputs", "bytea", False),
            _Column("original_inputs_sha256", "text", False),
        ),
        "existing-protected-owner",
    ),
    _Table(
        "aep.configuration_verification_budgets",
        ("deployment_id", "root_ledger_id"),
        (
            _Column("deployment_id", "text", False),
            _Column("root_ledger_id", "text", False),
            _Column("policy_sha256", "text", False),
            _Column("max_tokens", "bigint", False),
            _Column("max_calls", "bigint", False),
            _Column("max_cost", "bigint", False),
            _Column("tokens", "bigint", False),
            _Column("calls", "bigint", False),
            _Column("cost", "bigint", False),
        ),
        "existing-protected-owner",
    ),
    _Table(
        "aep.configuration_verification_completions",
        ("deployment_id", "environment_id", "verification_id"),
        (
            _Column("deployment_id", "text", False),
            _Column("environment_id", "text", False),
            _Column("record", "bytea", False),
            _Column("record_sha256", "text", False),
            _Column("verification_id", "text", False),
            _Column("reservation_id", "text", False),
            _Column("report", "bytea", False),
            _Column("report_sha256", "text", False),
            _Column("artifacts", "bytea", False),
            _Column("artifacts_sha256", "text", False),
        ),
        "existing-protected-owner",
    ),
    _Table(
        "aep.configuration_verification_grants",
        ("deployment_id", "environment_id", "verification_id"),
        (
            _Column("deployment_id", "text", False),
            _Column("environment_id", "text", False),
            _Column("record", "bytea", False),
            _Column("record_sha256", "text", False),
            _Column("verification_id", "text", False),
            _Column("operation_id", "text", False),
            _Column("request_sha256", "text", False),
            _Column("generation", "bigint", False),
            _Column("root_ledger_id", "text", False),
            _Column("reservation_id", "text", False),
            _Column("reservation_revision", "bigint", False),
            _Column("reservation_request_sha256", "text", True),
            _Column("reservation_operation_id", "text", True),
            _Column("state", "text", False),
            _Column("attempt_id", "text", True),
            _Column("claim_receipt", "bytea", True),
            _Column("settled_cost_microunits", "bigint", True),
            _Column("revoked_at", "timestamptz", True),
        ),
        "existing-protected-owner",
    ),
    _Table(
        "aep.configuration_verification_plans",
        ("deployment_id", "environment_id", "operation_id"),
        (
            _Column("deployment_id", "text", False),
            _Column("environment_id", "text", False),
            _Column("record", "bytea", False),
            _Column("record_sha256", "text", False),
            _Column("operation_id", "text", False),
            _Column("template_sha256", "text", False),
            _Column("template_bytes", "bytea", False),
            _Column("context_sha256", "text", False),
            _Column("import_sha256", "text", False),
            _Column("generation", "bigint", False),
        ),
        "existing-protected-owner",
    ),
    _Table(
        "aep.resource_journal",
        ("tenant_id", "application_project_id", "operation_id", "event"),
        (
            _Column("tenant_id", "text", False),
            _Column("application_project_id", "text", False),
            _Column("operation_id", "text", False),
            _Column("event", "text", False),
            _Column("record", "jsonb", False),
        ),
        "allocation_inventory_original",
    ),
    _Table(
        "aep.resource_outbox",
        ("tenant_id", "application_project_id", "operation_id", "event"),
        (
            _Column("tenant_id", "text", False),
            _Column("application_project_id", "text", False),
            _Column("operation_id", "text", False),
            _Column("event", "text", False),
            _Column("record", "jsonb", False),
        ),
        "allocation_inventory_original",
    ),
    _Table(
        "aep.resource_pools",
        ("pool_id",),
        (
            _Column("pool_id", "text", False),
            _Column("capacity_kind", "text", False),
            _Column("platform_uid", "text", False),
            _Column("resource_uid", "text", False),
            _Column("resource_class", "text", False),
            _Column("source_identity", "jsonb", False),
            _Column("total_limit", "bigint", False),
            _Column("normal_limit", "bigint", False),
            _Column("control_reserve", "bigint", False),
            _Column("partitioned", "bigint", False),
            _Column("charged", "bigint", False),
        ),
        "allocation_inventory_original",
    ),
    _Table(
        "aep.resource_project_allocations",
        ("pool_id", "tenant_id", "application_project_id"),
        (
            _Column("pool_id", "text", False),
            _Column("tenant_id", "text", False),
            _Column("application_project_id", "text", False),
            _Column("allocation_id", "text", False),
            _Column("policy_digest", "text", False),
            _Column("ceiling", "bigint", False),
            _Column("charged", "bigint", False),
        ),
        "allocation_inventory_original",
    ),
    _Table(
        "aep.resource_release_evidence",
        ("evidence_id",),
        (
            _Column("evidence_id", "text", False),
            _Column("tenant_id", "text", False),
            _Column("application_project_id", "text", False),
            _Column("operation_id", "text", False),
            _Column("request_digest", "text", False),
            _Column("snapshot", "jsonb", False),
            _Column("reason", "text", False),
        ),
        "allocation_inventory_original",
    ),
    _Table(
        "aep.resource_reservations",
        ("reservation_id",),
        (
            _Column("tenant_id", "text", False),
            _Column("application_project_id", "text", False),
            _Column("operation_id", "text", False),
            _Column("pool_id", "text", False),
            _Column("reservation_id", "text", False),
            _Column("allocation_parent_id", "text", True),
            _Column("parent_id", "text", True),
            _Column("record", "jsonb", False),
            _Column("reserved", "bigint", False),
            _Column("consumed", "bigint", False),
            _Column("uncertain", "bigint", False),
            _Column("allocated_children", "bigint", False),
            _Column("state", "text", False),
            _Column("release_reason", "text", True),
            _Column("release_receipt_id", "text", True),
        ),
        "allocation_inventory_original",
    ),
    _Table(
        "aep.resource_tenant_allocations",
        ("pool_id", "tenant_id"),
        (
            _Column("pool_id", "text", False),
            _Column("tenant_id", "text", False),
            _Column("ceiling", "bigint", False),
            _Column("partitioned", "bigint", False),
            _Column("charged", "bigint", False),
        ),
        "allocation_inventory_original",
    ),
    _Table(
        "aep.resource_vectors",
        ("tenant_id", "application_project_id", "operation_id"),
        (
            _Column("tenant_id", "text", False),
            _Column("application_project_id", "text", False),
            _Column("operation_id", "text", False),
            _Column("request_bytes", "bytea", False),
            _Column("request", "jsonb", False),
            _Column("request_digest", "text", False),
            _Column("release_evidence_id", "text", True),
        ),
        "allocation_inventory_original",
    ),
    _Table(
        "aep.tenant_budget_policies",
        ("tenant_id", "policy_id"),
        (
            _Column("tenant_id", "text", False),
            _Column("policy_id", "text", False),
            _Column("revision", "bigint", False),
            _Column("record", "jsonb", False),
        ),
        "allocation_inventory_original",
    ),
)
_NAMES = tuple(table.name for table in _TABLES)
_BLOB_LIMITS = {
    "aep.configuration_pending_publications.publisher_reference": 4096,
    "aep.configuration_pending_publications.record": 1048576,
    "aep.configuration_publication_activations.record": 1048576,
    "aep.configuration_publication_imports.original_inputs": 33554432,
    "aep.configuration_publication_imports.record": 1048576,
    "aep.configuration_verification_completions.artifacts": 8388608,
    "aep.configuration_verification_completions.record": 1048576,
    "aep.configuration_verification_completions.report": 2097152,
    "aep.configuration_verification_grants.claim_receipt": 1048576,
    "aep.configuration_verification_grants.record": 1048576,
    "aep.configuration_verification_plans.record": 1048576,
    "aep.configuration_verification_plans.template_bytes": 1048576,
    "aep.resource_vectors.request_bytes": 262144,
}


def _descriptors():
    return [
        {
            "name": t.name,
            "primary_key": list(t.primary_key),
            "columns": [
                {"name": c.name, "sql_type": c.sql_type, "nullable": c.nullable} for c in t.columns
            ],
            "global_visibility": t.global_visibility,
        }
        for t in _TABLES
    ]


def _catalog(payload):
    binding = payload["binding"]
    return {
        "format": "aep.budget-allocation-inventory-catalog.v1",
        "database_name": "application_db",
        "inventory_version": "application-original-23-v1",
        "column_read_encoding": "application-original-cell-bytes-v1",
        "binding_sha256": digest(canonical_json(binding)),
        "schema_origin_sha256": digest(canonical_json(payload["schema"]["origin"])),
        "tables": _descriptors(),
        "allocation_select_policy": {
            "name": "allocation_inventory_original",
            "command": "SELECT",
            "permissive": True,
            "target_role": binding["owner_role"],
            "session_user_equals": binding["migration_role"],
            "with_check": None,
            "force_rls": True,
        },
        "limits": {
            "inventory_bytes": _LIMIT,
            "inventory_rows": _ROWS,
            "joined_grants": 1024,
            "observation_bytes": _MIB,
            "source_bytes": _LIMIT,
        },
    }


def _verify_catalog(connection, payload, check):
    """Additive checks; the original full schema/ACL verifier is still mandatory."""
    owner, migration = (payload["binding"][k] for k in ("owner_role", "migration_role"))
    for role in (owner, migration):
        _require(type(role) is str and re.fullmatch("[a-z][a-z0-9_]{0,62}", role) is not None)
    for table in _TABLES:
        check()
        expected_rls = table.global_visibility == "allocation_inventory_original"
        _require(
            connection.execute(
                "SELECT relkind,relpersistence,relrowsecurity,relforcerowsecurity,relispartition,pg_get_userbyid(relowner) "
                "FROM pg_class WHERE oid=to_regclass(%s)",
                (table.name,),
            ).fetchone()
            == ("r", "p", expected_rls, expected_rls, False, owner),
            "budget_allocation_original_unavailable",
        )
        _require(
            connection.execute(
                "SELECT a.attname,t.typname,NOT a.attnotnull FROM pg_attribute a "
                "JOIN pg_type t ON t.oid=a.atttypid WHERE a.attrelid=to_regclass(%s) "
                "AND a.attnum>0 AND NOT a.attisdropped ORDER BY a.attnum",
                (table.name,),
            ).fetchall()
            == [(c.name, _PG_TYPES[c.sql_type], c.nullable) for c in table.columns],
            "budget_allocation_original_unavailable",
        )
        _require(
            connection.execute(
                "SELECT array_agg(a.attname ORDER BY key.ordinality) FROM pg_constraint c "
                "CROSS JOIN LATERAL unnest(c.conkey) WITH ORDINALITY key(attnum,ordinality) "
                "JOIN pg_attribute a ON a.attrelid=c.conrelid AND a.attnum=key.attnum "
                "WHERE c.conrelid=to_regclass(%s) AND c.contype='p' GROUP BY c.oid",
                (table.name,),
            ).fetchall()
            == [(list(table.primary_key),)],
            "budget_allocation_original_unavailable",
        )
        policy = connection.execute(
            "SELECT p.polcmd,p.polpermissive,ARRAY(SELECT pg_get_userbyid(x) FROM unnest(p.polroles) x),"
            "pg_get_expr(p.polqual,p.polrelid,false),pg_get_expr(p.polwithcheck,p.polrelid,false) "
            "FROM pg_policy p WHERE p.polrelid=to_regclass(%s) AND p.polname='allocation_inventory_original'",
            (table.name,),
        ).fetchall()
        expected = (
            [("r", True, [owner], f"(SESSION_USER = '{migration}'::name)", None)]
            if expected_rls
            else []
        )
        _require(policy == expected, "budget_allocation_original_unavailable")
    return digest(canonical_json(_catalog(payload)))


def _lock_sources(connection, check):
    # Source-owned identifiers only; order is independent of database collation.
    for table in _TABLES:
        check()
        connection.execute(f"LOCK TABLE {table.name} IN SHARE MODE")


def _expression(column):
    name, kind = column.name, column.sql_type
    if kind == "jsonb":
        return name + "::text"
    if kind == "text[]":
        return "array_to_json(" + name + ")::text"
    if kind == "bigint":
        return name + "::text"
    if kind == "boolean":
        return "CASE WHEN " + name + " THEN 'true' ELSE 'false' END"
    if kind == "timestamptz":
        return "to_char(" + name + " AT TIME ZONE 'UTC','YYYY-MM-DD\"T\"HH24:MI:SS.US\"Z\"')"
    return name


def _limit(table, column):
    return _BLOB_LIMITS[table.name + "." + column.name] if column.sql_type == "bytea" else _MIB


def _length(column):
    return f"CASE WHEN {column.name} IS NULL THEN 0 ELSE octet_length({_expression(column)}) END"


def _cell(column, is_null, size, value):
    _require(type(is_null) is bool)
    _nat(size, _LIMIT)
    if is_null:
        _require(column.nullable and size == 0 and value is None)
    elif column.sql_type in ("bytea", "jsonb", "text[]"):
        value = {
            "octets" if column.sql_type == "bytea" else "utf8_octets": size,
            "sha256": _sha(value),
        }
    elif column.sql_type == "text":
        _require(type(value) is str and "\x00" not in value)
        _require(len(value.encode("utf-8", "strict")) == size)
    elif column.sql_type == "bigint":
        _require(
            type(value) is str
            and len(value) <= 20
            and re.fullmatch(r"-?(0|[1-9][0-9]*)", value) is not None
            and value != "-0"
        )
        _require(-(2**63) <= int(value) <= 2**63 - 1 and len(value) == size)
    elif column.sql_type == "boolean":
        _require(type(value) is bool and size == (4 if value else 5))
    else:
        _utc6(value)
        _require(size == 27)
    return {"sql_type": column.sql_type, "is_null": is_null, "value": value}


def _row(table, values):
    _require(type(values) is tuple and len(values) == len(table.columns) * 3)
    cells, content, scalar = {}, 0, {}
    for index, column in enumerate(table.columns):
        is_null, size, value = values[index * 3 : index * 3 + 3]
        _nat(size, _limit(table, column))
        cell = _cell(column, is_null, size, value)
        if column.sql_type == "bigint" and not is_null:
            # These fixed relations contain counters, generations and financial
            # amounts. The raw signed64 fingerprint codec is not amount admission.
            _nat(int(cell["value"]))
        cells[column.name], scalar[column.name] = cell, cell["value"]
        content += size
    key = [cells[name] for name in table.primary_key]
    _require(all(not cell["is_null"] for cell in key))
    preimage = {
        "format": "aep.budget-allocation-inventory-row.v1",
        "table": table.name,
        "key": key,
        "cells": [digest(canonical_json(cells[c.name])) for c in table.columns],
    }
    return {"key": key, "row_sha256": digest(canonical_json(preimage))}, content, scalar


def _scan(connection, table, *, remaining_rows, remaining_bytes, check):
    lengths = [_length(c) for c in table.columns]
    bounded = " AND ".join(
        f"({length})<={_limit(table, c)}" for c, length in zip(table.columns, lengths, strict=True)
    )
    size = "+".join(f"({length})::bigint" for length in lengths)
    count, total, valid = connection.execute(
        f"SELECT count(*),coalesce(sum({size}),0)::bigint,coalesce(bool_and({bounded}),true) FROM {table.name}"
    ).fetchone()
    _nat(count, remaining_rows)
    _nat(total, remaining_bytes)
    _require(valid is True, "budget_allocation_limits")
    fields = []
    for column, length in zip(table.columns, lengths, strict=True):
        expression = _expression(column)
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
    rows, metadata, actual_bytes = [], [], 0
    with connection.cursor(name="allocation_inventory_rows", row_factory=tuple_row) as cursor:
        cursor.itersize = 1
        cursor.execute(f"SELECT {','.join(fields)} FROM {table.name} LIMIT %s", (_ROWS + 1,))
        for values in cursor:
            check()
            _require(len(rows) < count, "budget_allocation_limits")
            row, length, scalar = _row(table, values)
            actual_bytes += length
            _require(actual_bytes <= total, "budget_allocation_limits")
            rows.append(row)
            metadata.append(scalar)
    _require(len(rows) == count and actual_bytes == total, "budget_allocation_incomplete")
    rows.sort(key=lambda row: canonical_json(row["key"]))
    keys = [canonical_json(row["key"]) for row in rows]
    _require(
        all(a < b for a, b in zip(keys, keys[1:], strict=False)), "budget_allocation_incomplete"
    )
    return {"name": table.name, "rows": rows}, total, metadata


def _vector(value):
    for amount in _closed(value, _DIMENSIONS).values():
        _nat(amount)


@dataclass(frozen=True, slots=True, repr=False)
class BudgetAllocationInventory:
    """Immutable detached diagnostic; it cannot certify other database owners."""

    canonical_bytes: bytes

    def __post_init__(self):
        value = _closed(
            _decode(self.canonical_bytes),
            (
                "schema_version",
                "coverage",
                "deployment_id",
                "environment_id",
                "recovery_generation",
                "database_origin_sha256",
                "binding_sha256",
                "schema_origin_sha256",
                "catalog_sha256",
                "observed_at",
                "source_sha256",
                "row_counts",
                "source_bytes",
                "inventory_bytes",
                "closure_reserved_bytes",
                "closure_reserved_rows",
                "verification_maxima",
                "unsupported_owners",
                "complete_allocation_accounting",
                "qualified_for_runtime",
            ),
        )
        _require(
            type(value["schema_version"]) is int
            and value["schema_version"] == 1
            and value["coverage"] == "application_only"
            and value["complete_allocation_accounting"] is False
            and value["qualified_for_runtime"] is False
        )
        for name in ("deployment_id", "environment_id", "recovery_generation"):
            _text(value[name])
        for name in (
            "database_origin_sha256",
            "binding_sha256",
            "schema_origin_sha256",
            "catalog_sha256",
            "source_sha256",
        ):
            _sha(value[name])
        _utc6(value["observed_at"])
        counts = _closed(value["row_counts"], _NAMES)
        _require(sum(_nat(count, _ROWS) for count in counts.values()) <= _ROWS)
        for name in ("source_bytes", "inventory_bytes"):
            _nat(value[name], _LIMIT)
        _nat(value["closure_reserved_bytes"])
        _nat(value["closure_reserved_rows"], 1024)
        owners = value["unsupported_owners"]
        _require(type(owners) is list and len(owners) <= 5)
        _require(
            all(type(item) is str and item in _UNSUPPORTED for item in owners)
            and owners == sorted(set(owners))
        )
        maxima = value["verification_maxima"]
        _require(type(maxima) is list and len(maxima) <= 1024)
        previous, grants, unfinished = None, 0, 0
        for ledger in maxima:
            _closed(
                ledger,
                (
                    "root_ledger_id",
                    "tenant_id",
                    "policy_id",
                    "policy_revision",
                    "policy_sha256",
                    "window_id",
                    "caps",
                    "charged_maxima",
                    "grant_count",
                    "unfinished_grant_count",
                ),
            )
            for name in ("root_ledger_id", "tenant_id", "policy_id", "window_id"):
                _text(ledger[name])
            _nat(ledger["policy_revision"], minimum=1)
            _sha(ledger["policy_sha256"])
            _vector(ledger["caps"])
            _vector(ledger["charged_maxima"])
            _require(all(ledger["charged_maxima"][d] <= ledger["caps"][d] for d in _DIMENSIONS))
            grants += _nat(ledger["grant_count"], 1024, 1)
            unfinished += _nat(ledger["unfinished_grant_count"], ledger["grant_count"])
            key = canonical_json([ledger["root_ledger_id"]])
            _require(previous is None or previous < key)
            previous = key
        _require(grants <= 1024 and unfinished == value["closure_reserved_rows"])

    @property
    def record(self):
        return _decode(self.canonical_bytes)

    @property
    def digest(self):
        return digest(self.canonical_bytes)

    @property
    def qualified_for_runtime(self):
        return False

    @property
    def complete_allocation_accounting(self):
        return False


def _reserves(row):
    """Diagnostic future content growth, after original _row validates history."""
    if row["state"] == "completed":
        return (
            (0, 27 + max(0, 16 - len(str(row["reservation_revision"]))))
            if row["revoked_at"] is None
            else (0, 0)
        )
    grant = strict_json(row["grant_record"])["grant"]
    missing = _MIB if row["claim"] is None else 0
    missing += 64 if row["reservation_request_sha256"] is None else 0
    missing += (
        len(row["operation_id"].encode("utf-8")) if row["reservation_operation_id"] is None else 0
    )
    missing += 128 if row["attempt_id"] is None else 0
    missing += max(0, 9 - len(row["state"].encode("utf-8")))
    reservation_bytes = len(grant["budget"]["reservation_id"].encode("utf-8"))
    source = missing + 3 * _MIB + reservation_bytes + 3 * 64
    inventory = missing + max(0, 16 - len(str(row["reservation_revision"])))
    inventory += 16 if row["settled_cost"] is None else max(0, 16 - len(str(row["settled_cost"])))
    inventory += 27 if row["revoked_at"] is None else 0
    inventory += sum(
        len(grant[name].encode("utf-8"))
        for name in ("deployment_id", "environment_id", "verification_id")
    )
    inventory += reservation_bytes + 11 * _MIB + 3 * 64
    return source, inventory


def _accounting_details(connection, deployment, check):
    from psycopg.rows import dict_row

    from . import configuration_accounting as original

    # Keep the full original join, hash, provenance, maxima and output-envelope validation.
    observation, additional = original._capture_details(connection, deployment, check)
    observed = observation.record
    source, reserve_source, reserve_inventory = 0, 0, 0
    seen = set()
    with connection.cursor(name="allocation_original_accounting", row_factory=dict_row) as cursor:
        cursor.itersize = 1
        cursor.execute(original._SQL, (deployment, 1025))
        for index, row in enumerate(cursor):
            check()
            _require(index < 1024 and row["bounded"] is True, "budget_allocation_limits")
            source += _nat(row["source_bytes"], _LIMIT)
            _require(source <= _LIMIT, "budget_allocation_limits")
            original._row(row, deployment)
            key = (row["environment"], row["verification_id"])
            _require(key not in seen, "budget_allocation_incomplete")
            seen.add(key)
            a, b = _reserves(row)
            reserve_source += a
            reserve_inventory += b
    maxima = []
    for ledger in observed["ledgers"]:
        grants = ledger["grants"]
        maxima.append(
            {
                **{k: v for k, v in ledger.items() if k != "grants"},
                "grant_count": len(grants),
                "unfinished_grant_count": sum(g["state"] != "completed" for g in grants),
            }
        )
    maxima.sort(key=lambda item: canonical_json([item["root_ledger_id"]]))
    _require(
        len(seen) == sum(item["grant_count"] for item in maxima), "budget_allocation_incomplete"
    )
    return source, max(reserve_source, reserve_inventory), maxima, seen, additional


def _accounting(connection, deployment, check):
    # Existing enrollment reader consumes the same validated accounting path.
    # Its retained-source inventory extension remains a forward-registration owner.
    source, reserve, maxima, seen, _additional = _accounting_details(connection, deployment, check)
    return source, reserve, maxima, seen


def _import_purpose(imported, loader, purpose):
    """Join immutable original producer records, never a caller's policy digest."""
    from ai_support.configuration_artifacts import _schemas
    from ai_support.configuration_budget_artifacts import (
        _check_global_budget_policy,
        _check_tenant_budget_policy,
    )

    from .configuration_inputs import LOADER_BYTES, LOADER_PUBLIC

    source = strict_json(loader.transport_bytes, max_bytes=32 * _MIB)
    _require(
        canonical_json(source) == loader.transport_bytes, "budget_allocation_original_unavailable"
    )
    _closed(source, ("bytes", "public", "artifacts"))
    _closed(source["bytes"], LOADER_BYTES)
    _closed(source["public"], LOADER_PUBLIC)
    content = {}
    for name, encoded in source["bytes"].items():
        _require(type(encoded) is str and 0 < len(encoded) <= 4 * ((_MIB + 2) // 3))
        raw = base64.b64decode(encoded, validate=True)
        _require(0 < len(raw) <= _MIB and base64.b64encode(raw).decode("ascii") == encoded)
        content[name] = raw
    value, public = imported.record, source["public"]
    desired, evidence = value["desired_revision"], value["review_evidence"]
    deployment, environment = value["deployment_id"], value["environment_id"]
    _require(
        deployment == purpose["identity"]["deployment_id"] == public["expected_deployment_id"]
        and environment
        == public["expected_environment_id"]
        == desired["environment_id"]
        == evidence["environment_id"]
        and evidence["repository_binding_id"]
        == desired["repository_binding_id"]
        == public["expected_repository_binding_id"]
        and evidence["configuration_digest"] == desired["configuration_digest"]
        and evidence["commit_sha"] == desired["commit_sha"]
        and evidence["review_evidence_id"] == desired["review_evidence_id"]
        and evidence["source"] == "direct_git"
        and evidence["review_status"] == "approved",
        "budget_allocation_original_unavailable",
    )
    if environment == purpose["identity"]["environment_id"]:
        _require(
            value["recovery_generation"] == purpose["identity"]["recovery_generation"],
            "budget_allocation_recovery",
        )
    profile = strict_json(content["raw_payload"])
    profile["spec"]["configuration_digest"] = desired["configuration_digest"]
    profile["spec"]["release_manifest_digest"] = value["release_manifest_digest"]
    profile_raw = canonical_json(profile)
    _require(
        digest(profile_raw) == value["profile_sha256"], "budget_allocation_original_unavailable"
    )
    schema = _schemas()
    tenant = _check_tenant_budget_policy(
        profile_bytes=profile_raw,
        raw_manifest=content["raw_manifest"],
        raw_tenant_budget_policy=content["raw_tenant_budget_policy"],
        schema_snapshot=schema,
        expected_deployment_id=deployment,
    )
    global_policy = _check_global_budget_policy(
        profile_bytes=profile_raw,
        raw_manifest=content["raw_manifest"],
        raw_global_budget_policy=content["raw_global_budget_policy"],
        tenant_budget_policy=tenant,
        schema_snapshot=schema,
        expected_deployment_id=deployment,
    )
    global_value = strict_json(global_policy.policy_bytes)
    _require(
        tenant.policy_sha256 == value["policy_sha256"]
        and global_policy.policy_sha256 == purpose["global_policy_sha256"]
        and global_value["authority_id"] == purpose["authority_id"]
        and global_value["window_id"] == purpose["window_id"],
        "budget_allocation_scope",
    )
    return canonical_json(
        [
            environment,
            _text(evidence["repository_binding_id"], nul=True),
            _sha(evidence["review_policy_digest"]),
        ]
    )


def _join_imports(connection, metadata, purpose, check):
    from .configuration_publication import _import

    seen, selected_environment = set(), False
    expected = {
        canonical_json(
            [s["source_environment_id"], s["repository_binding_id"], s["review_policy_digest"]]
        )
        for s in purpose["review_sources"]
    }
    for row in metadata:
        check()
        if row["deployment_id"] != purpose["identity"]["deployment_id"]:
            continue
        _nat(int(row["generation"]), minimum=1)
        imported, loader = _import(
            connection, row["deployment_id"], row["environment_id"], int(row["generation"])
        )
        _require(
            imported.digest == row["record_sha256"]
            and digest(loader.transport_bytes) == row["original_inputs_sha256"],
            "budget_allocation_original_unavailable",
        )
        _require(
            imported.record["deployment_id"] == row["deployment_id"]
            and imported.record["environment_id"]
            == imported.record["desired_revision"]["environment_id"]
            == row["environment_id"]
            and imported.record["desired_revision"]["generation"] == int(row["generation"]),
            "budget_allocation_original_unavailable",
        )
        seen.add(_import_purpose(imported, loader, purpose))
        selected_environment |= row["environment_id"] == purpose["identity"]["environment_id"]
    _require(expected <= seen and selected_environment, "budget_allocation_original_unavailable")


def _classification(metadata, deployment, grants):
    owners = set()
    if any(metadata[name] for name in _NAMES if name.startswith("aep.budget_")):
        owners.add("domain_budget_claim")
    if metadata["aep.tenant_budget_policies"]:
        owners.add("tenant_policy_claim")
    for name, rows in metadata.items():
        if name.startswith("aep.configuration_") and any(
            r["deployment_id"] != deployment for r in rows
        ):
            owners.add("foreign_configuration_scope")
        if name.startswith("aep.resource_") and name != "aep.resource_pools" and rows:
            owners.add("physical_allocation_claim")
    for pool in metadata["aep.resource_pools"]:
        for name in ("total_limit", "normal_limit", "control_reserve", "partitioned", "charged"):
            _nat(int(pool[name]))
        _require(
            int(pool["normal_limit"]) + int(pool["control_reserve"]) <= int(pool["total_limit"])
            and int(pool["partitioned"]) <= int(pool["normal_limit"])
            and int(pool["charged"]) <= int(pool["partitioned"]),
            "budget_allocation_incomplete",
        )
        if int(pool["partitioned"]) or int(pool["charged"]):
            owners.add("physical_allocation_claim")
    selected = {
        (r["environment_id"], r["verification_id"])
        for r in metadata["aep.configuration_verification_grants"]
        if r["deployment_id"] == deployment
    }
    completed = {
        (r["environment_id"], r["verification_id"])
        for r in metadata["aep.configuration_verification_completions"]
        if r["deployment_id"] == deployment
    }
    _require(selected == grants and completed <= grants, "budget_allocation_incomplete")
    if grants:
        owners.add("unlinked_verification_history")
    return sorted(owners)


def _capture(connection, *, original, authority, check):
    """Fixed operation inside original custody, after the owner takes all source locks."""
    from .configuration_database import _ConfigurationDatabase
    from .installation_database_io import validate_payload

    _original_owner(original)
    _require(
        type(authority) is _AllocationAuthority
        and authority._owner is original
        and connection is original._opened_connection
        and connection is original._allocation_inventory_connection
        and type(check) is MethodType
        and check.__self__ is original
        and check.__func__ is _ConfigurationDatabase._local,
        "budget_allocation_owner_unavailable",
    )
    authority.recheck()
    payload = validate_payload(strict_json(original._lineage.payload_raw))
    catalog_sha256 = _verify_catalog(connection, payload, check)
    identity = payload["origin"]["identity"]
    now = connection.execute(
        "SELECT to_char(clock_timestamp() AT TIME ZONE 'UTC','YYYY-MM-DD\"T\"HH24:MI:SS.US\"Z\"')"
    ).fetchone()[0]
    _utc6(now)
    tables, counts, metadata, total = [], {}, {}, 0
    for table in _TABLES:
        check()
        rows, content, details = _scan(
            connection,
            table,
            remaining_rows=_ROWS - sum(counts.values()),
            remaining_bytes=_LIMIT - total,
            check=check,
        )
        tables.append(rows)
        counts[table.name], metadata[table.name] = len(rows["rows"]), details
        total += content
    _join_imports(
        connection, metadata["aep.configuration_publication_imports"], authority.value, check
    )
    source_bytes, reserve, maxima, grants, additional = _accounting_details(
        connection, identity["deployment_id"], check
    )
    # Existing tables already include imports, plans and grants. Only the newly
    # joined immutable operation/evidence sources add physical inventory cost.
    total += sum(size for size, _fingerprint in additional.values())
    _require(
        total <= _LIMIT and sum(counts.values()) + len(additional) <= _ROWS,
        "budget_allocation_limits",
    )
    if additional:
        from .configuration_accounting_provenance import _assert_inventory_locks

        _assert_inventory_locks(connection)
        tables.append(
            {
                "name": "retained_c10_provenance",
                "rows": [
                    {"key": key, "bytes": size, "sha256": fingerprint}
                    for key, (size, fingerprint) in sorted(additional.items())
                ],
            }
        )
    owners = _classification(metadata, identity["deployment_id"], grants)
    values = {
        "coverage": "application_only",
        "database_origin_sha256": digest(canonical_json(payload["origin"])),
        "binding_sha256": digest(canonical_json(payload["binding"])),
        "schema_origin_sha256": digest(canonical_json(payload["schema"]["origin"])),
        "catalog_sha256": catalog_sha256,
        "source_bytes": source_bytes,
        "inventory_bytes": total,
        "closure_reserved_bytes": reserve,
        "closure_reserved_rows": sum(m["unfinished_grant_count"] for m in maxima),
        "row_counts": counts,
        "verification_maxima": maxima,
        "unsupported_owners": owners,
        "complete_allocation_accounting": False,
        "qualified_for_runtime": False,
    }
    result = BudgetAllocationInventory(
        canonical_json(
            {
                "schema_version": 1,
                **identity,
                **values,
                "source_sha256": _source_hash(identity, tables, values),
                "observed_at": now,
            }
        )
    )
    authority.recheck()
    check()
    return result


def _source_hash(identity, tables, values):
    return digest(
        canonical_json(
            {
                "format": "aep.budget-allocation-inventory-source.v1",
                "identity": identity,
                "tables": tables,
                **values,
            }
        )
    )
