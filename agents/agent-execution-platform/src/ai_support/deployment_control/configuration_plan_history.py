"""Frozen v1 template/plan interpretation for retained accounting evidence only.

These decoders reconstruct historical facts, never current admission or grants.
The original-owned accounting reader must still authenticate every retained
template, import, operation, grant and completion join. Missing model-call
evidence remains unavailable; these v1 records supply no model-call balance.
"""

from __future__ import annotations

import base64
from urllib.parse import urlsplit

from ai_support.contracts import canonical_json, strict_json

from .configuration_inputs import closed, digest, hex_digest, identity, integer, require, timestamp

_PROFILE = "project-model-anonymous-synthetic-responses-v1"
_FIXTURE_IDS = (
    "fixture_manifest_id",
    "model_profile_id",
    "target_scope_id",
    "tenant_id",
    "target_binding_id",
    "application_project_id",
    "provider_profile_id",
    "authentication_profile_id",
)
_FIXTURE_HASHES = (
    "request_sha256",
    "expectation_sha256",
    "implementation_sha256",
    "executor_sha256",
    "authentication_profile_sha256",
    "ca_sha256",
    "wire_contract_sha256",
    "response_sha256",
)
_FIXTURE_FIELDS = (
    *_FIXTURE_IDS,
    *_FIXTURE_HASHES,
    "schema_version",
    "profile",
    "endpoint",
    "authentication_target",
)


def _template_fixture_v1(raw):
    """Retain the exact v1 synthetic-fixture envelope and endpoint restriction."""
    require(type(raw) is bytes and 0 < len(raw) <= 65536)
    value = closed(strict_json(raw, max_bytes=65536), _FIXTURE_FIELDS)
    require(canonical_json(value) == raw)
    require(type(value["schema_version"]) is int and value["schema_version"] == 1)
    require(value["profile"] == _PROFILE)
    for key in _FIXTURE_IDS:
        identity(value[key])
    for key in _FIXTURE_HASHES:
        hex_digest(value[key])
    target = closed(value["authentication_target"], ("kind", "definition_id"))
    require(target["kind"] == "model_provider")
    identity(target["definition_id"])
    endpoint = value["endpoint"]
    require(type(endpoint) is str)
    parsed = urlsplit(endpoint)
    require(parsed.port is not None and 1 <= parsed.port <= 65535)
    require(endpoint == f"https://127.0.0.1:{parsed.port}/v1/responses")
    return value


def template_v1(raw):
    """Decode the retained v1 bytes without consulting current parser policy."""
    value = closed(
        strict_json(raw, max_bytes=1024**2),
        (
            "schema_version",
            "profile",
            "fixture_manifest",
            "grant_expires_at",
            "budget_deadline",
            "max_tokens",
            "max_cost_microunits",
            "request_base64",
            "response_base64",
        ),
    )
    require(
        canonical_json(value) == raw
        and type(value["schema_version"]) is int
        and value["schema_version"] == 1
        and value["profile"] == _PROFILE
    )
    manifest = _template_fixture_v1(canonical_json(value["fixture_manifest"]))
    integer(value["max_tokens"])
    integer(value["max_cost_microunits"], 0)
    require(timestamp(value["budget_deadline"]) <= timestamp(value["grant_expires_at"]))
    material = []
    for key, expected, maximum in (
        ("request_base64", "request_sha256", 65536),
        ("response_base64", "response_sha256", 1024**2),
    ):
        require(type(value[key]) is str)
        content = base64.b64decode(value[key], validate=True)
        require(0 < len(content) <= maximum and digest(content) == manifest[expected])
        material.append(content)
    return value, tuple(material)


def plan_v1(raw):
    """Interpret only the exact historical v1 plan shape; do not add ceilings."""
    require(type(raw) is bytes and 0 < len(raw) <= 65536)
    value = closed(
        strict_json(raw, max_bytes=65536),
        (
            "schema_version",
            "profile",
            "operation_id",
            "model_profile_id",
            "target_scope_id",
            "tenant_id",
            "fixture_manifest",
            "expires_at",
            "budget",
        ),
    )
    require(
        canonical_json(value) == raw
        and type(value["schema_version"]) is int
        and value["schema_version"] == 1
    )
    require(value["profile"] == _PROFILE, "configuration_verification_profile_unavailable")
    for key in ("operation_id", "model_profile_id", "target_scope_id", "tenant_id"):
        identity(value[key])
    budget = closed(value["budget"], ("max_tokens", "max_cost_microunits", "deadline"))
    integer(budget["max_tokens"])
    integer(budget["max_cost_microunits"], 0)
    require(timestamp(budget["deadline"]) <= timestamp(value["expires_at"]))
    fixture = closed(value["fixture_manifest"], _FIXTURE_FIELDS)
    require(type(fixture["schema_version"]) is int and fixture["schema_version"] == 1)
    for key in ("profile", "model_profile_id", "target_scope_id", "tenant_id"):
        require(fixture[key] == value[key])
    for key in _FIXTURE_IDS:
        identity(fixture[key])
    for key in _FIXTURE_HASHES:
        hex_digest(fixture[key])
    target = closed(fixture["authentication_target"], ("kind", "definition_id"))
    require(target["kind"] == "model_provider")
    identity(target["definition_id"])
    require(type(fixture["endpoint"]) is str and len(fixture["endpoint"]) <= 512)
    return value


def reconstruct_plan_v1(raw_template, operation_id):
    """Reconstruct expected retained bytes; the operation identity is only data."""
    template, _material = template_v1(raw_template)
    return {
        "schema_version": 1,
        "profile": template["profile"],
        "operation_id": operation_id,
        **{
            key: template["fixture_manifest"][key]
            for key in ("model_profile_id", "target_scope_id", "tenant_id")
        },
        "fixture_manifest": template["fixture_manifest"],
        "expires_at": template["grant_expires_at"],
        "budget": {
            "max_tokens": template["max_tokens"],
            "max_cost_microunits": template["max_cost_microunits"],
            "deadline": template["budget_deadline"],
        },
    }
