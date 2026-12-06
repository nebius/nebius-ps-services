"""Privileged one-head denial fencing; never publishes a qualified registration."""

from __future__ import annotations

import hashlib
import re
import time
from datetime import UTC, datetime
from pathlib import Path

import psycopg
from psycopg.pq import TransactionStatus
from psycopg.types.json import Jsonb

from ai_support.cases.authority import HEAD_KEYS
from ai_support.cases.contracts import MAX_INTEGER, _closed, _digest, _integer, _text
from ai_support.contracts import canonical_json
from ai_support.db.binding import validate_binding
from ai_support.db.transaction import tenant_transaction
from ai_support.login_freshness import load_recovery_generation

from .registry import _bounds, _deadline, _owner


class CaseRegistrationError(ValueError):
    """Fixed diagnostics without database details or private record content."""


def _require(value):
    if not value:
        raise CaseRegistrationError("Case registration invalidation refused")


def _head(row, scope, expected_revision, now):
    _require(row is not None)
    revision, record, raw, digest = row
    _closed(record, HEAD_KEYS)
    _require(type(record["schema_version"]) is int and record["schema_version"] == 1)
    _require(_integer(revision) == _integer(record["revision"]) == expected_revision)
    _require(
        tuple(
            _text(record[key])
            for key in ("tenant_id", "application_project_id", "deployment_id", "environment_id")
        )
        == scope
    )
    _text(record["recovery_generation"])
    if record["observation_id"] is None:
        _require(record["observation_digest"] is None)
    else:
        _text(record["observation_id"])
        _digest(record["observation_digest"])
    updated = _text(record["updated_at"])
    _require(
        re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|\+00:00)", updated)
        is not None
    )
    _require(datetime.fromisoformat(updated) <= now)
    canonical = canonical_json(record)
    _require(type(raw) in (bytes, memoryview) and bytes(raw) == canonical)
    _require(_digest(digest) == hashlib.sha256(canonical).hexdigest())


def invalidate_case_registration(
    connection,
    binding,
    *,
    tenant_id,
    application_project_id,
    deployment_id,
    environment_id,
    expected_revision,
    recovery_file: Path,
):
    """Clear exactly one existing head through the migration identity and CAS.

    The idle connection remains caller-owned. The existing protected recovery
    file supplies a snapshot, not proof of deployment-wide recovery completion.
    No caller record, observation, qualification or member list is accepted.
    Return only after commit. A lost response requires a head read before any
    new command; the old expected revision never replays or advances twice.
    """
    try:
        scope = tuple(
            _text(value)
            for value in (tenant_id, application_project_id, deployment_id, environment_id)
        )
        _require(_integer(expected_revision) < MAX_INTEGER)
        binding = validate_binding(binding)
        _require(binding["database_name"] == "application_db")
        _require(connection.info.transaction_status == TransactionStatus.IDLE)
        recovery = load_recovery_generation(recovery_file)
        _text(recovery.recovery_generation)
        with connection.transaction():
            started = time.monotonic()
            _bounds(connection)
            _owner(connection, binding)
            with tenant_transaction(
                connection,
                tenant_id=tenant_id,
                principal_id=binding["migration_role"],
                application_project_id=application_project_id,
            ):
                tenant = connection.execute(
                    "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR UPDATE",
                    (tenant_id,),
                ).fetchone()
                _require(tenant is not None)
                row = connection.execute(
                    "SELECT revision,record,canonical_bytes,record_digest "
                    "FROM aep.case_registration_heads WHERE tenant_id=%s "
                    "AND application_project_id=%s AND deployment_id=%s AND environment_id=%s",
                    scope,
                ).fetchone()
                now = connection.execute("SELECT clock_timestamp()").fetchone()[0]
                _head(row, scope, expected_revision, now)
                record = {
                    "schema_version": 1,
                    "tenant_id": tenant_id,
                    "application_project_id": application_project_id,
                    "deployment_id": deployment_id,
                    "environment_id": environment_id,
                    "revision": expected_revision + 1,
                    "recovery_generation": recovery.recovery_generation,
                    "observation_id": None,
                    "observation_digest": None,
                    "updated_at": now.astimezone(UTC).isoformat(),
                }
                raw = canonical_json(record)
                changed = connection.execute(
                    "UPDATE aep.case_registration_heads SET revision=%s,record=%s,"
                    "canonical_bytes=%s,record_digest=%s,observation_id=NULL,observation_digest=NULL "
                    "WHERE tenant_id=%s AND application_project_id=%s AND deployment_id=%s "
                    "AND environment_id=%s AND revision=%s",
                    (
                        record["revision"],
                        Jsonb(record),
                        raw,
                        hashlib.sha256(raw).hexdigest(),
                        *scope,
                        expected_revision,
                    ),
                )
                _require(changed.rowcount == 1)
                _deadline(started)
        return record
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError, psycopg.Error):
        raise CaseRegistrationError("Case registration invalidation refused") from None
