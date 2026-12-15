"""Private source-free audience publication; no production invocation authority."""

from __future__ import annotations

import hashlib
import json
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC
from pathlib import Path

import psycopg
from jsonschema import ValidationError
from psycopg.pq import TransactionStatus
from psycopg.types.json import Jsonb

from ai_support.access.principals import resolve_permissions
from ai_support.access.roles import current_roles
from ai_support.cases.contracts import MAX_INTEGER, _integer, _text
from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.db.binding import validate_binding
from ai_support.db.transaction import tenant_transaction
from ai_support.deployment_control.registry import _bounds, _deadline, _owner
from ai_support.human_access_catalog import capture_current_catalog
from ai_support.login_freshness import _file_identity, load_recovery_generation


class AudiencePublicationError(ValueError):
    """Closed refusal; never include private identity or database diagnostics."""


def _require(value):
    if not value:
        raise AudiencePublicationError("Case audience publication refused")


@dataclass(frozen=True, slots=True)
class _Snapshot:
    pins: bytes
    members: bytes
    tenant_revision: int
    group_revision: int
    recovery_generation: str


def _case_reader_roles(roles, project):
    return sorted(
        identity
        for identity in roles
        if "case.read"
        in resolve_permissions(roles, [(identity, project)], active=True)[1].get(project, set())
    )


@contextmanager
def _transaction(connection, binding, scope, *, exclusive):
    # A caller transaction would keep the first phase's lock alive through a
    # savepoint, defeating the required release between capture and publication.
    _require(connection.info.transaction_status == TransactionStatus.IDLE)
    with connection.transaction():
        started = time.monotonic()
        _bounds(connection)
        _owner(connection, binding)
        with tenant_transaction(
            connection,
            tenant_id=scope[0],
            principal_id=binding["migration_role"],
            application_project_id=scope[1],
        ):
            lock = " FOR UPDATE" if exclusive else " FOR SHARE"
            tenant = connection.execute(
                "SELECT authorization_revision FROM aep.tenants WHERE tenant_id=%s" + lock,
                (scope[0],),
            ).fetchone()
            _require(tenant is not None)
            yield connection, _integer(tenant[0], 0)
            _deadline(started)


def _recovery(path):
    before = _file_identity(path.lstat())
    value = load_recovery_generation(path)
    after = _file_identity(path.lstat())
    _require(before == after)
    return value, before


def _snapshot(db, scope, tenant_revision, recovery, roles, registry):
    tenant, project, group = scope
    row = db.execute(
        "SELECT record FROM aep.access_projects WHERE tenant_id=%s AND application_project_id=%s",
        (tenant, project),
    ).fetchone()
    _require(row is not None)
    project_record = row[0]
    registry.validate("AccessProject", project_record)
    _require(project_record["status"] != "suspended")
    _require((project_record["tenant_id"], project_record["application_project_id"]) == scope[:2])
    _integer(project_record["revision"], 0)
    _integer(project_record["authorization_revision"], 0)
    row = db.execute(
        "SELECT revision FROM aep.groups WHERE tenant_id=%s AND application_project_id=%s AND group_id=%s",
        scope,
    ).fetchone()
    _require(row is not None)
    group_revision = _integer(row[0])
    assigned = db.execute(
        "SELECT DISTINCT role_id FROM aep.role_assignments "
        "WHERE tenant_id=%s AND application_project_id=%s",
        (tenant, project),
    ).fetchall()
    # Each phase resolves its own definitions under its own tenant guard.
    current = current_roles(db, registry, roles, tenant, [role for (role,) in assigned])
    readers = _case_reader_roles(current, project)
    rows = db.execute(
        "SELECT m.user_id,m.revision,t.revision,p.authorization_revision,p.access_state,"
        "p.identity_provider_id,i.state,i.revision,p.issuer,i.connection->>'issuer',EXISTS("
        "SELECT 1 FROM aep.group_memberships gm JOIN aep.groups g USING(tenant_id,group_id) "
        "JOIN aep.role_assignments a USING(tenant_id,group_id) "
        "WHERE gm.tenant_id=m.tenant_id AND gm.user_id=m.user_id "
        "AND a.application_project_id=%s AND a.role_id=ANY(%s::text[]) "
        "AND (g.application_project_id IS NULL OR g.application_project_id=a.application_project_id)) "
        "FROM aep.group_memberships m "
        "LEFT JOIN aep.access_membership_revisions t ON t.tenant_id=m.tenant_id "
        "AND t.application_project_id=%s AND t.group_id=m.group_id AND t.user_id=m.user_id "
        "LEFT JOIN aep.principals p ON p.tenant_id=m.tenant_id AND p.principal_id=m.user_id "
        "LEFT JOIN aep.identity_providers i ON i.tenant_id=p.tenant_id "
        "AND i.identity_provider_id=p.identity_provider_id "
        'WHERE m.tenant_id=%s AND m.group_id=%s ORDER BY m.user_id COLLATE "C" LIMIT 101',
        (project, readers, project, tenant, group),
    ).fetchall()
    _require(1 <= len(rows) <= 100)
    members = []
    for (
        user,
        membership,
        retained,
        principal,
        state,
        provider,
        provider_state,
        provider_revision,
        issuer,
        provider_issuer,
        eligible,
    ) in rows:
        _text(user)
        _text(provider)
        _integer(membership)
        _integer(retained)
        _integer(principal, 0)
        _integer(provider_revision)
        _require(membership == retained and state == "active" and provider_state == "active")
        _require(isinstance(issuer, str) and issuer and issuer == provider_issuer)
        _require(eligible is True)
        members.append(
            {
                "principal_id": user,
                "membership_revision": membership,
                "principal_authorization_revision": principal,
            }
        )
    members.sort(key=lambda member: member["principal_id"])
    _require(len({member["principal_id"] for member in members}) == len(members))
    pins = canonical_json(
        {
            "scope": scope,
            "tenant_revision": tenant_revision,
            "project": project_record,
            "group_revision": group_revision,
            "members": sorted(rows),
            "reader_roles": readers,
            "recovery_generation": recovery,
        }
    )
    return _Snapshot(pins, canonical_json(members), tenant_revision, group_revision, recovery)


def publish_case_audience(
    connection,
    binding,
    *,
    tenant_id,
    application_project_id,
    output_audience_id,
    expected_revision,
    recovery_file: Path,
):
    """Derive and CAS one complete audience through existing migration authority.

    The supplied idle connection remains caller-owned. No runtime role, member
    list, entitlement decision or expected record can substitute for derivation.
    A returned detached record follows the publication commit. A lost response
    does not authorize a blind retry with another expected revision.
    """
    try:
        scope = tuple(
            _text(value) for value in (tenant_id, application_project_id, output_audience_id)
        )
        if expected_revision is not None:
            _integer(expected_revision)
            _require(expected_revision < MAX_INTEGER)
        binding = validate_binding(binding)
        _require(binding["database_name"] == "application_db")
        _require(isinstance(recovery_file, Path) and recovery_file.is_absolute())
        recovery = _recovery(recovery_file)
        registry = ContractRegistry()
        roles = {
            row["role_id"]: row for row in json.loads(capture_current_catalog())["builtin_roles"]
        }
        with _transaction(connection, binding, scope, exclusive=False) as (db, tenant_revision):
            captured = _snapshot(
                db, scope, tenant_revision, recovery[0].recovery_generation, roles, registry
            )
        # File checks stay outside SQL guards. This binds the supplied protected
        # input, not live recovery coordination during a later database wait.
        _require(_recovery(recovery_file) == recovery)
        with _transaction(connection, binding, scope, exclusive=True) as (db, tenant_revision):
            current = _snapshot(
                db, scope, tenant_revision, recovery[0].recovery_generation, roles, registry
            )
            _require(current == captured)
            existing = db.execute(
                "SELECT revision,record,canonical_bytes,record_digest FROM aep.case_audience_projections "
                "WHERE tenant_id=%s AND application_project_id=%s AND output_audience_id=%s",
                scope,
            ).fetchone()
            _require((existing[0] if existing else None) == expected_revision)
            if existing:
                raw = canonical_json(existing[1])
                _require(
                    raw == bytes(existing[2]) and hashlib.sha256(raw).hexdigest() == existing[3]
                )
                _require(existing[1]["revision"] == expected_revision)
            revision = 1 if expected_revision is None else expected_revision + 1
            now = db.execute("SELECT clock_timestamp()").fetchone()[0]
            record = {
                "schema_version": 1,
                "tenant_id": tenant_id,
                "application_project_id": application_project_id,
                "output_audience_id": output_audience_id,
                "revision": revision,
                "group_revision": current.group_revision,
                "tenant_authorization_revision": current.tenant_revision,
                "recovery_generation": current.recovery_generation,
                "members": json.loads(current.members),
                "observed_at": now.astimezone(UTC).isoformat(),
            }
            raw = canonical_json(record)
            digest = hashlib.sha256(raw).hexdigest()
            if existing is None:
                db.execute(
                    "INSERT INTO aep.case_audience_projections "
                    "(tenant_id,application_project_id,output_audience_id,revision,record,canonical_bytes,record_digest) "
                    "VALUES(%s,%s,%s,%s,%s,%s,%s)",
                    (*scope, revision, Jsonb(record), raw, digest),
                )
            else:
                changed = db.execute(
                    "UPDATE aep.case_audience_projections SET revision=%s,record=%s,canonical_bytes=%s,record_digest=%s "
                    "WHERE tenant_id=%s AND application_project_id=%s AND output_audience_id=%s AND revision=%s",
                    (revision, Jsonb(record), raw, digest, *scope, expected_revision),
                )
                _require(changed.rowcount == 1)
        return record
    except (
        ValueError,
        TypeError,
        KeyError,
        OverflowError,
        OSError,
        ValidationError,
        psycopg.Error,
    ):
        raise AudiencePublicationError("Case audience publication refused") from None
