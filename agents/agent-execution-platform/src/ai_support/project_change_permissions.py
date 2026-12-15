"""Compare two authenticated project projections under current administrative authority.

The caller owns signed ceilings, stored project ownership, current session
resolution and the authorization lock. Neither a global deployment document
nor a client-supplied change category is a trusted project projection.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from ai_support.configuration_native_resources import _scope
from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.domain import CurrentProjectAuthority
from ai_support.login_freshness import CurrentSession, _utc
from ai_support.native_profiles.change_intent import _intent, _unique

_SCHEMA = ContractRegistry().schema
_KEYS = {
    "role_bindings": "role_id",
    "integration_profiles": "profile_id",
    "service_bindings": "binding_id",
}
_INTEGRATIONS = "project.integrations.manage"
_CREDENTIALS = "project.credentials.manage"


@dataclass(frozen=True, slots=True, repr=False)
class ChangePins:
    """Supplied by the owner of the exact predecessor and reviewed candidate."""

    scope: tuple[str, str, str]
    predecessor_sha256: str
    candidate_sha256: str
    actor_id: str
    tenant_revision: int
    project_revision: int
    principal_revision: int
    recovery_generation: str


def _authority(pins: ChangePins, current: CurrentProjectAuthority, now: datetime) -> None:
    if (
        type(pins) is not ChangePins
        or type(pins.scope) is not tuple
        or len(pins.scope) != 3
        or type(current) is not CurrentProjectAuthority
        or type(current.current_session) is not CurrentSession
    ):
        raise ValueError
    tenant, project, _ = _scope(*pins.scope)
    session = current.current_session
    session.__post_init__()
    if (
        current.access_state != "active"
        or session.tenant_id != tenant
        or current.application_project_id != project
        or type(current.visible_projects) is not frozenset
        or project not in current.visible_projects
        or type(current.project_permissions) is not frozenset
        or any(type(name) is not str for name in current.project_permissions)
        or type(pins.actor_id) is not str
        or session.principal_id != pins.actor_id
        or type(pins.recovery_generation) is not str
        or session.recovery_generation != pins.recovery_generation
        or not _utc(current.identity_validated_at) <= _utc(now) < _utc(session.expires_at)
    ):
        raise ValueError
    for actual, expected in (
        (current.tenant_authorization_revision, pins.tenant_revision),
        (current.project_authorization_revision, pins.project_revision),
        (session.authorization_revision, pins.principal_revision),
    ):
        if type(actual) is not int or type(expected) is not int or actual < 0 or actual != expected:
            raise ValueError


def _selection(raw: bytes, digest: str, scope: tuple[str, str, str]) -> dict[str, Any]:
    if (
        type(raw) is not bytes
        or type(digest) is not str
        or hashlib.sha256(raw).hexdigest() != digest
    ):
        raise ValueError
    intent, _ = _intent(raw, scope=scope, schema=_SCHEMA)
    selection = intent["selection"]
    for family, key in _KEYS.items():
        _unique(selection[family], key)
    profiles = selection["integration_profiles"]
    _unique(profiles, "connection_id")
    services = {service["binding_id"] for service in selection["service_bindings"]}
    if any(profile["binding_id"] not in services for profile in profiles):
        # A partial projection cannot establish which destinations carry authority.
        raise ValueError
    return intent


def _credentials(before: dict[str, Any], after: dict[str, Any]) -> bool:
    """Check additions, edits and removals by identity, including indirect destinations."""
    protected = set()
    for selection in (before, after):
        for service in selection["service_bindings"]:
            if service["secret_refs"] or service.get("workload_identity_binding_id"):
                protected.add(service["binding_id"])
        for profile in selection["integration_profiles"]:
            if profile["auth_profile"] != "none" or profile["identity_binding"] is not None:
                protected.add(profile["binding_id"])

    for family in ("integration_profiles", "service_bindings"):
        identity = _KEYS[family]
        old = {row[identity]: row for row in before[family]}
        new = {row[identity]: row for row in after[family]}
        for key in old.keys() | new.keys():
            if key not in old or key not in new:
                present = old[key] if key in old else new[key]
                if present["binding_id"] in protected:
                    return True
                continue
            a, b = old[key], new[key]
            if a == b:
                continue
            changed = a.keys() ^ b.keys()
            changed.update(field for field in a.keys() & b.keys() if a[field] != b[field])
            if family == "integration_profiles":
                if changed & {
                    "connection_id",
                    "authentication_profile_id",
                    "auth_profile",
                    "identity_binding",
                    "native_connection_request_sha256",
                }:
                    return True
                # A timeout or concurrency edit does not rebind a destination.
                changed -= {"deadline_seconds", "max_concurrency", "max_entitlement_age_seconds"}
            else:
                changed.discard("residency")
            if changed and {a["binding_id"], b["binding_id"]} & protected:
                return True
    return False


def check_project_change(
    *,
    predecessor: bytes,
    candidate: bytes,
    pins: ChangePins,
    current: CurrentProjectAuthority,
    now: datetime,
) -> frozenset[str]:
    """Return required project grants only for a permitted, scoped selection change."""
    try:
        _authority(pins, current, now)
        original = _selection(predecessor, pins.predecessor_sha256, pins.scope)
        target = _selection(candidate, pins.candidate_sha256, pins.scope)
        before, after = original.pop("selection"), target.pop("selection")
        # Native resource declarations belong to their existing revision owner.
        if original != target or before.get("native_resource_revisions") != after.get(
            "native_resource_revisions"
        ):
            raise ValueError
        required = set()
        for family in _KEYS:
            if canonical_json(before[family]) != canonical_json(after[family]):
                required.add(
                    "project.agents.manage" if family == "role_bindings" else _INTEGRATIONS
                )
        if _INTEGRATIONS in required and _credentials(before, after):
            required.add(_CREDENTIALS)
        if not required or not required <= current.project_permissions:
            raise ValueError
        return frozenset(required)
    except (KeyError, ValueError, TypeError, OverflowError, RecursionError):
        raise ValueError("Project change denied") from None
