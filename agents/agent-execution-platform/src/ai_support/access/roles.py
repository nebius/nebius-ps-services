"""Current tenant role definitions; no process-local custom authorization cache."""

from __future__ import annotations

import hashlib
import json

from ai_support.human_access_catalog import capture_current_catalog

MAX_REVISION = 9007199254740991
PERMISSIONS = {row["key"]: row for row in json.loads(capture_current_catalog())["permissions"]}


def validate_custom(registry, builtins, tenant, value):
    registry.validate("AccessRole", value)
    if (
        value["kind"] != "custom"
        or value["tenant_id"] != tenant
        or value["role_id"] in builtins
        or value["scope"] not in {"tenant", "project"}
        or type(value["revision"]) is not int
        or not 1 <= value["revision"] <= MAX_REVISION
        or not value["name"].strip()
        or "\x00" in value["name"]
        or len(value["permissions"]) > 44
        or any(
            key not in PERMISSIONS
            or not PERMISSIONS[key]["custom_assignable"]
            or PERMISSIONS[key]["scope"] != value["scope"]
            for key in value["permissions"]
        )
    ):
        raise ValueError("Invalid current custom role")
    return value


def current_roles(db, registry, builtins, tenant, identities):
    """Resolve only requested/assigned IDs inside the caller's tenant guard."""
    selected = set(identities)
    result = {key: builtins[key] for key in selected if key in builtins}
    custom = sorted(selected - builtins.keys())
    if not custom:
        return result
    for role_id, record in db.execute(
        "SELECT role_id,record FROM aep.custom_access_roles "
        "WHERE tenant_id=%s AND role_id=ANY(%s::text[]) AND NOT deleted",
        (tenant, custom),
    ).fetchall():
        value = validate_custom(registry, builtins, tenant, record)
        if value["role_id"] != role_id:
            raise ValueError("Invalid current custom role identity")
        result[role_id] = {**value, "assignable_scopes": [value["scope"]]}
    return result


def role_catalog(db, registry, builtins, tenant, page, *, scope=None):
    rows = []
    for role in builtins.values():
        if (
            role["scope"] not in {"tenant", "project"}
            or role["scope"] not in role["assignable_scopes"]
            or (scope is not None and role["scope"] != scope)
        ):
            continue
        key = hashlib.sha256(role["role_id"].encode()).digest()
        if key > page.after:
            rows.append(
                (
                    key,
                    {
                        "tenant_id": None,
                        "role_id": role["role_id"],
                        "name": role["name"],
                        "kind": "builtin",
                        "scope": role["scope"],
                        "permissions": role["permissions"],
                        "revision": 1,
                    },
                )
            )
    for key, record in db.execute(
        "SELECT page_key,record FROM aep.custom_access_roles "
        "WHERE tenant_id=%s AND NOT deleted AND page_key>%s "
        "AND (%s::text IS NULL OR scope=%s) ORDER BY page_key LIMIT %s",
        (tenant, page.after, scope, scope, page.limit + 1),
    ).fetchall():
        rows.append((key, validate_custom(registry, builtins, tenant, record)))
    return page.response(sorted(rows, key=lambda row: row[0]))
