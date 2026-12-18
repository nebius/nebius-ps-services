"""Bounded retained Markdown declarations, without authentication or authority.

Custody owners must reacquire authenticated configuration and source-access
originals independently. These content observations cannot authorize acquisition.
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass

from jsonschema import Draft202012Validator, FormatChecker, ValidationError
from jsonschema.exceptions import UnknownType
from referencing import Registry
from referencing.exceptions import Unresolvable

from ai_support.configuration_references import _registry_correspondence
from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.knowledge.records import _SNAPSHOT_BYTES, _quoted_size, _text

_DOCUMENT_BYTES = 1024 * 1024
_SCHEMA_BYTES = 4 * 1024 * 1024
_ERROR = "knowledge_source_selection_input"


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class MarkdownSourceSelection:
    """Inert immutable pins, not active configuration or verified source access."""

    source_profile_bytes: bytes
    source_profile_sha256: str
    profile_sha256: str
    manifest_sha256: str
    registry_sha256: str
    registry_content_sha256: str
    registry_artifact_id: str
    schema_content_sha256: str
    configuration_digest: str
    tenant_id: str
    application_project_id: str
    source_profile_id: str
    corpus_id: str


def _require(condition):
    if not condition:
        raise ValueError(_ERROR)


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _schema_snapshot(registry):
    """Detach exact JSON types with occurrence/byte bounds before serialization.

    No deepcopy hooks or custom containers run. Repeated aliases count in full;
    cycles hit the depth bound. The size charge is exact except for a conservative
    bound on finite floating-point numbers.
    """
    _require(type(registry) is ContractRegistry)
    budget = [0, 0]

    def charge(size):
        budget[1] += size
        _require(budget[1] <= _SCHEMA_BYTES)

    def string(value):
        _require(type(value) is str and len(value) <= _SCHEMA_BYTES - budget[1])
        _require("\0" not in value)
        value.encode("utf-8", errors="strict")
        charge(_quoted_size(value))
        return value

    def visit(value, depth=0):
        budget[0] += 1
        _require(depth <= 32 and budget[0] <= 100000)
        if type(value) is dict:
            _require(len(value) <= 100000 - budget[0])
            charge(2 + max(0, len(value) - 1))
            result = {}
            for key, member in value.items():
                key = string(key)
                charge(1)
                result[key] = visit(member, depth + 1)
            return result
        if type(value) is list:
            _require(len(value) <= 100000 - budget[0])
            charge(2 + max(0, len(value) - 1))
            return [visit(member, depth + 1) for member in value]
        if type(value) is str:
            return string(value)
        if type(value) is int:
            _require(-(2**53 - 1) <= value <= 2**53 - 1)
            charge(len(str(value)))
        elif type(value) is float:
            _require(math.isfinite(value))
            charge(32)
        elif value is None or type(value) is bool:
            charge(4 if value is None or value is True else 5)
        else:
            _require(False)
        return value

    _require(type(registry.schema) is dict)
    snapshot = visit(registry.schema)
    # check_schema's meta-schema validation, with an explicit offline registry
    # (the classmethod does not accept one). Construction alone assumes validity.
    Draft202012Validator(
        Draft202012Validator.META_SCHEMA,
        format_checker=Draft202012Validator.FORMAT_CHECKER,
        registry=Registry(),
    ).validate(snapshot)
    return snapshot, _digest(canonical_json(snapshot))


def _validate(schema, definition, value):
    Draft202012Validator(
        {**schema, "$ref": "#/$defs/" + definition},
        format_checker=FormatChecker(),
        registry=Registry(),
    ).validate(value)


def _document(raw):
    # Deployment profiles include finite fractional values; the inert-record
    # parser's integer-only wire shape is intentionally narrower than this one.
    value = strict_json(raw, max_bytes=_DOCUMENT_BYTES)
    _require(canonical_json(value) == raw)
    return value


def select_markdown_source_profile(
    *,
    profile_bytes: bytes,
    raw_manifest: bytes,
    raw_registry: bytes,
    registry: ContractRegistry,
    tenant_id: str,
    application_project_id: str,
    source_profile_id: str,
    corpus_id: str,
) -> MarkdownSourceSelection:
    """Select one canonical retained declaration, without any I/O or grants."""
    try:
        for identifier in (tenant_id, application_project_id, source_profile_id, corpus_id):
            _text(identifier)
        for raw in (profile_bytes, raw_manifest, raw_registry):
            _require(type(raw) is bytes and 0 < len(raw) <= _DOCUMENT_BYTES)
        schema, schema_hash = _schema_snapshot(registry)
        profile = _document(profile_bytes)
        manifest = _document(raw_manifest)
        _validate(schema, "DeploymentProfile", profile)
        _validate(schema, "ReleaseManifest", manifest)
        payload = {**profile, "spec": dict(profile["spec"])}
        configuration_digest = payload["spec"].pop("configuration_digest")
        manifest_digest = payload["spec"].pop("release_manifest_digest")
        _require(configuration_digest == _digest(canonical_json(payload)))
        _require(manifest_digest == _digest(raw_manifest))
        declarations, carrier, registry_digest, inner = _registry_correspondence(
            profile=profile,
            manifest=manifest,
            raw_registry=raw_registry,
            schema=schema,
        )
        _text(carrier["artifact_id"])
        matches = [
            source
            for source in declarations["sources"]
            if source["source_profile_id"] == source_profile_id
        ]
        _require(len(matches) == 1)
        source = matches[0]
        source_bytes = canonical_json(source)
        _require(len(source_bytes) <= _SNAPSHOT_BYTES)
        _validate(schema, "SourceProfile", source)
        _require(source["tenant_id"] == tenant_id)
        _require(source["application_project_id"] == application_project_id)
        _require(source["provider"] == "markdown" and source["include_children"] is False)
        corpora = source["allowed_corpora"]
        _require(1 <= len(corpora) <= 16 and len(set(corpora)) == len(corpora))
        for allowed in corpora:
            _text(allowed)
        _require(corpus_id in corpora)
        return MarkdownSourceSelection(
            source_profile_bytes=source_bytes,
            source_profile_sha256=_digest(source_bytes),
            profile_sha256=_digest(profile_bytes),
            manifest_sha256=_digest(raw_manifest),
            registry_sha256=registry_digest,
            registry_content_sha256=inner,
            registry_artifact_id=carrier["artifact_id"],
            schema_content_sha256=schema_hash,
            configuration_digest=configuration_digest,
            tenant_id=tenant_id,
            application_project_id=application_project_id,
            source_profile_id=source_profile_id,
            corpus_id=corpus_id,
        )
    except (
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        RecursionError,
        ValidationError,
        UnknownType,
        Unresolvable,
    ):
        raise ValueError(_ERROR) from None
