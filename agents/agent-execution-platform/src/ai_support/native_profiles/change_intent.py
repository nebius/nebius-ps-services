"""Pure unchanged-context native intent checks; no authentication or write grant."""

from __future__ import annotations

import hashlib

from ai_support.configuration_native_resources import (
    _json,
    _payload,
    _scope,
    _select_native_revisions,
    _validate,
)
from ai_support.configuration_references import _registry_correspondence
from ai_support.contracts import canonical_json


def _intent(raw_intent, *, scope, schema):
    scope = _scope(*scope)
    intent = _json(raw_intent)
    _validate("ConfigurationChangeCreate", intent, schema)
    if intent["application_project_id"] != scope[1] or intent["environment_id"] != scope[2]:
        raise ValueError("configuration_change_intent_scope")
    selection = canonical_json(intent["selection"])
    _select_native_revisions(selection, scope=scope, schema=schema)
    return intent, selection


def _change_selection(raw_intent, *, scope, schema) -> bytes:
    """Return the exact canonical selection without normalizing array order or defaults."""
    return _intent(raw_intent, scope=scope, schema=schema)[1]


def _unique(rows, field):
    identities = [row[field] for row in rows]
    if len(identities) != len(set(identities)):
        raise ValueError("configuration_change_intent_duplicate")


def _check_change_context(
    raw_intent,
    *,
    raw_payload,
    raw_manifest,
    raw_registry,
    desired_revision,
    release_manifest_digest,
    scope,
    schema,
) -> None:
    """Check supplied immutable context against originals authenticated by the caller.

    Full global records remain private. Equality is neither a project ownership
    projection nor a disclosure permission. Only native revision intent may vary.
    """
    intent, _ = _intent(raw_intent, scope=scope, schema=schema)
    _validate("DesiredConfigurationRevision", desired_revision, schema)
    if (
        intent["repository_binding_id"] != desired_revision["repository_binding_id"]
        or intent["environment_id"] != desired_revision["environment_id"]
        or intent["base_commit_sha"] != desired_revision["commit_sha"]
        or intent["release_manifest_digest"] != release_manifest_digest
    ):
        raise ValueError("configuration_change_intent_pins")

    profile = _payload(raw_payload, schema)
    manifest = _json(raw_manifest)
    _validate("ReleaseManifest", manifest, schema)
    if (
        hashlib.sha256(raw_manifest).hexdigest() != release_manifest_digest
        or hashlib.sha256(raw_payload).hexdigest() != desired_revision["configuration_digest"]
    ):
        raise ValueError("configuration_change_intent_digest")
    registry, _, _, _ = _registry_correspondence(
        profile=profile, manifest=manifest, raw_registry=raw_registry, schema=schema
    )

    spec = profile["spec"]
    repositories = spec["configuration_repositories"]
    _unique(repositories, "binding_id")
    if not any(
        row["binding_id"] == intent["repository_binding_id"]
        and row["environment_id"] == intent["environment_id"]
        for row in repositories
    ):
        raise ValueError("configuration_change_intent_pins")
    allowed = schema["$defs"]["CapabilityServiceBinding"]["allOf"][1]["properties"]["kind"]["enum"]
    # Check the complete service list before filtering: an excluded service may
    # not hide a collision with an included identity or another protected service.
    _unique(spec["services"], "binding_id")
    expected = {
        "integration_profiles": spec["integration_profiles"],
        "role_bindings": registry["roles"],
        "service_bindings": [row for row in spec["services"] if row["kind"] in allowed],
    }
    _validate("CapabilitySelection", expected, schema)
    for family, identity in (
        ("integration_profiles", "profile_id"),
        ("role_bindings", "role_id"),
        ("service_bindings", "binding_id"),
    ):
        supplied = intent["selection"][family]
        _unique(supplied, identity)
        _unique(expected[family], identity)
        # Canonical bytes retain JSON scalar types and the order of every array.
        if canonical_json(supplied) != canonical_json(expected[family]):
            raise ValueError("configuration_change_intent_context")
