"""Closed inert installation inputs and compact structural observations."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from ai_support.contracts import canonical_json
from ai_support.domain import fail
from ai_support.extensions.package_validation import _metadata

MANIFEST_BYTES = 1024 * 1024
CARRIER_BYTES = 8 * 1024 * 1024
MAX_REVISION = 2**53 - 1
MAX_REFERENCES = 32
PROFILE = "instruction-only-v1"
SCOPE = "instruction-only-upload-structure"
SUCCESS_REASON = "instruction_only_structure"
TERMINAL = frozenset({"validated", "validation_failed", "policy_denied", "deployment_failed"})


@dataclass(frozen=True, slots=True, repr=False)
class PackageObservation:
    summary: dict | None = None
    code: str | None = None
    local_quiescent: bool = False


def revision(value, *, zero=False):
    if type(value) is not int or not (0 if zero else 1) <= value <= MAX_REVISION:
        fail(422)


def identity(value):
    if type(value) is not str or re.fullmatch(r"[A-Za-z0-9_-]{1,512}", value) is None:
        fail(422)


def manifest_input(value, scope):
    """Inspect only metadata before persistence; this is not ZIP validation."""
    revision(value["expected_scope_revision"], zero=True)
    manifest = value.get("external_manifest")
    source, access = value["source"], value["access"]
    tenant, project = scope
    if source["kind"] != "upload" or type(manifest) is not dict:
        fail(422)
    if value["kind"] not in {"skill", "plugin"}:
        fail(422)
    raw = canonical_json(manifest)
    if len(raw) > MANIFEST_BYTES:
        fail(413)
    try:
        _metadata(value)
    except ValueError:
        fail(422)
    expected_namespace = "tenant/" + tenant if project is None else "project/" + project
    if (
        manifest["source"] != source
        or manifest["namespace"] != expected_namespace
        or manifest["artifact_digest"] != source["digest"]
        or source["commit"] is not None
        or access["execution_profile_id"] != PROFILE
        or access["destination_binding_ids"]
        or access["credential_connection_ids"]
        or (value["kind"] == "skill" and len(manifest["components"]) != 1)
    ):
        fail(422)
    for component in manifest["components"]:
        if (
            "skill_id" not in component
            or component["content_kind"] != "instruction_only"
            or "execution_profile_id" in component
            or component["required_tool_profile_ids"]
            or component["artifact_id"] != source["reference"]
            or component["artifact_digest"] != source["digest"]
            or component["metadata"]["source_commit"] is not None
        ):
            fail(422)
    identifiers = [component["skill_id"] for component in manifest["components"]]
    if len(identifiers) != len(set(identifiers)):
        fail(422)
    identity(source["reference"])
    return raw, hashlib.sha256(raw).hexdigest()


def check_summary(value, manifest_digest, carrier_digest):
    if type(value) is not dict or set(value) != {
        "manifest_digest",
        "carrier_digest",
        "inventory_digest",
        "order_digest",
        "file_count",
        "skill_count",
        "scope",
        "qualified_for_runtime",
    }:
        return False
    return (
        value["manifest_digest"] == manifest_digest
        and value["carrier_digest"] == carrier_digest
        and all(
            type(value[key]) is str and re.fullmatch(r"[a-f0-9]{64}", value[key]) is not None
            for key in ("manifest_digest", "carrier_digest", "inventory_digest", "order_digest")
        )
        and all(
            type(value[key]) is int and 1 <= value[key] <= 500
            for key in ("file_count", "skill_count")
        )
        and value["scope"] == SCOPE
        and value["qualified_for_runtime"] is False
    )
