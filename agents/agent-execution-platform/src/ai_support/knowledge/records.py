"""Inert Markdown records: canonical bytes and joins, never current authority."""

from __future__ import annotations

import base64
import binascii
import hashlib
import re
from dataclasses import dataclass, field, fields
from datetime import datetime, timedelta

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry
from referencing.exceptions import Unresolvable

from ai_support.contracts import ContractRegistry, canonical_json, strict_json

_MAX_INTEGER = 9007199254740991
_RECORD_BYTES = 2 * 1024 * 1024
_SNAPSHOT_BYTES = 64 * 1024
_PAYLOAD_BYTES = 1024 * 1024
_METADATA_BYTES = 16 * 1024
_HASH = re.compile(r"[a-f0-9]{64}\Z")
_UTC = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{6}Z\Z")


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class KnowledgeEvidenceReference:
    """Detached spelling of the unchanged ExternalEvidenceReference contract."""

    issuer_id: str
    domain: str
    tenant_id: str
    application_project_id: str
    object_id: str
    revision_id: str
    content_digest: str
    authorization_dependency_id: str
    authorization_epoch: int
    recorded_from_seq: int
    recovery_generation: str


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class KnowledgeSourceRecord:
    schema_version: int = field(default=1, init=False)
    kind: str = field(default="markdown-source", init=False)
    tenant_id: str
    application_project_id: str
    corpus_id: str
    owner_principal_id: str
    adapter_profile_id: str = field(default="markdown-approved-import-v1", init=False)
    source_profile_bytes: bytes
    source_profile_reference: KnowledgeEvidenceReference
    connection_bytes: bytes
    connection_reference: KnowledgeEvidenceReference
    integration_identity_bytes: bytes
    integration_identity_reference: KnowledgeEvidenceReference


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class KnowledgeAclRecord:
    schema_version: int = field(default=1, init=False)
    kind: str = field(default="markdown-object-acl", init=False)
    tenant_id: str
    application_project_id: str
    source_record_sha256: str
    corpus_id: str
    object_id: str
    owner_principal_id: str
    acl_revision: int
    allow_principal_ids: tuple[str, ...]
    checked_at: str
    owner_reaffirmed_at: str
    expires_at: str
    scope_denial_epoch: int
    object_denial_epoch: int
    recovery_generation: int


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class KnowledgeCaptureRecord:
    schema_version: int = field(default=1, init=False)
    kind: str = field(default="markdown-capture", init=False)
    tenant_id: str
    application_project_id: str
    source_record_sha256: str
    corpus_id: str
    object_id: str
    revision: int
    capture_generation: int
    acl_record_sha256: str
    object_type: str = field(default="markdown_document", init=False)
    parent_object_id: None = field(default=None, init=False)
    canonical_url: None = field(default=None, init=False)
    source_created_at: str | None
    source_modified_at: str | None
    captured_at: str
    metadata_bytes: bytes
    payload_bytes: bytes


_TYPES = (KnowledgeSourceRecord, KnowledgeAclRecord, KnowledgeCaptureRecord)
_KINDS = ("markdown-source", "markdown-object-acl", "markdown-capture")
_LAYOUTS = {cls: tuple(fields(cls)) for cls in (*_TYPES, KnowledgeEvidenceReference)}
_BLOBS = {
    "source_profile_bytes": _SNAPSHOT_BYTES,
    "connection_bytes": _SNAPSHOT_BYTES,
    "integration_identity_bytes": _SNAPSHOT_BYTES,
    "metadata_bytes": _METADATA_BYTES,
    "payload_bytes": _PAYLOAD_BYTES,
}
_REFERENCES = (
    "source_profile_reference",
    "connection_reference",
    "integration_identity_reference",
)
_COUNTERS = {
    "schema_version": 1,
    "acl_revision": 1,
    "scope_denial_epoch": 0,
    "object_denial_epoch": 0,
    "recovery_generation": 1,
    "revision": 1,
    "capture_generation": 1,
}


def _require(condition):
    if not condition:
        raise ValueError("knowledge_record_input")


def _text(value):
    _require(type(value) is str and 0 < len(value) <= 512 and "\0" not in value)
    value.encode("utf-8", errors="strict")


def _integer(value, minimum=0):
    _require(type(value) is int and minimum <= value <= _MAX_INTEGER)


def _digest(value):
    _require(type(value) is str and _HASH.fullmatch(value) is not None)


def _utc(value):
    _require(type(value) is str and _UTC.fullmatch(value) is not None)
    return datetime.fromisoformat(value)


def _quoted_size(value):
    result = 2
    for char in value:
        point = ord(char)
        if char in ('"', "\\", "\b", "\t", "\n", "\f", "\r"):
            result += 2
        elif point < 32:
            result += 6
        else:
            result += 1 if point < 128 else 2 if point < 2048 else 3 if point < 65536 else 4
    return result


def _json_shape(value, depth=0, budget=None):
    """Exact types and occurrence accounting before canonical serialization."""
    if budget is None:
        budget = [0, 0]
    budget[0] += 1
    _require(depth <= 32 and budget[0] <= 100000)
    if type(value) is dict:
        budget[1] += 2 + max(0, len(value) - 1)
        for key, member in value.items():
            _text(key)
            budget[1] += _quoted_size(key) + 1
            _json_shape(member, depth + 1, budget)
    elif type(value) is list:
        budget[1] += 2 + max(0, len(value) - 1)
        for member in value:
            _json_shape(member, depth + 1, budget)
    elif type(value) is str:
        _require("\0" not in value)
        value.encode("utf-8", errors="strict")
        budget[1] += _quoted_size(value)
    elif type(value) is int:
        _require(-_MAX_INTEGER <= value <= _MAX_INTEGER)
        budget[1] += len(str(value))
    elif value is None or type(value) is bool:
        budget[1] += 4 if value is None or value is True else 5
    else:
        _require(False)
    _require(budget[1] <= _RECORD_BYTES)
    return budget[1]


def _parse(raw, limit):
    _require(type(raw) is bytes and 0 < len(raw) <= limit)
    # Reject excessive actual JSON nesting before the JSON decoder allocates it.
    depth = 0
    quoted = escaped = False
    for byte in raw:
        if quoted:
            if escaped:
                escaped = False
            elif byte == 92:
                escaped = True
            elif byte == 34:
                quoted = False
        elif byte == 34:
            quoted = True
        elif byte in (91, 123):
            depth += 1
            _require(depth <= 33)
        elif byte in (93, 125):
            depth -= 1
    value = strict_json(raw, max_bytes=limit, max_nodes=100000)
    _json_shape(value)
    _require(canonical_json(value) == raw)
    return value


def _blob(raw, limit):
    _require(type(raw) is bytes and 0 < len(raw) <= limit)
    return {
        "encoding": "base64",
        "sha256": hashlib.sha256(raw).hexdigest(),
        "data": base64.b64encode(raw).decode("ascii"),
    }


def _unblob(value, limit):
    _require(type(value) is dict and set(value) == {"encoding", "sha256", "data"})
    _require(value["encoding"] == "base64" and type(value["data"]) is str)
    _digest(value["sha256"])
    data = value["data"]
    _require(0 < len(data) <= 4 * ((limit + 2) // 3))
    raw = base64.b64decode(data, validate=True)
    _require(0 < len(raw) <= limit and base64.b64encode(raw).decode("ascii") == data)
    _require(hashlib.sha256(raw).hexdigest() == value["sha256"])
    return raw


def _reference(value):
    _require(type(value) is KnowledgeEvidenceReference)
    result = {}
    for item in _LAYOUTS[KnowledgeEvidenceReference]:
        member = object.__getattribute__(value, item.name)
        if item.name == "content_digest":
            _digest(member)
        elif item.name in {"authorization_epoch", "recorded_from_seq"}:
            _integer(member, 1 if item.name == "recorded_from_seq" else 0)
        else:
            _text(member)
        result[item.name] = member
    _require(result["domain"] == "application")
    return result


def _wire(record):
    cls = type(record)
    _require(any(cls is candidate for candidate in _TYPES))
    result = {}
    blobs = []
    projected = 0
    for item in _LAYOUTS[cls]:
        name = item.name
        member = object.__getattribute__(record, name)
        if name in _BLOBS:
            _require(type(member) is bytes and 0 < len(member) <= _BLOBS[name])
            projected += 4 * ((len(member) + 2) // 3) + 110
            blobs.append((name, member))
            result[name] = None
        elif name in _REFERENCES:
            result[name] = _reference(member)
        elif name == "allow_principal_ids":
            _require(type(member) is tuple and len(member) <= 64)
            for principal in member:
                _text(principal)
            _require(tuple(sorted(set(member))) == member)
            result[name] = list(member)
        elif name in _COUNTERS:
            _integer(member, _COUNTERS[name])
            result[name] = member
        elif name.endswith("_sha256"):
            _digest(member)
            result[name] = member
        elif name in {"parent_object_id", "canonical_url"}:
            _require(member is None)
            result[name] = None
        elif name.endswith("_at"):
            if name not in {"source_created_at", "source_modified_at"} or member is not None:
                _utc(member)
            result[name] = member
        else:
            _text(member)
            result[name] = member
    # Account for every occurrence and expansion before allocating any base64.
    _require(_json_shape(result) + projected <= _RECORD_BYTES)
    for name, raw in blobs:
        result[name] = _blob(raw, _BLOBS[name])
    _require(result["schema_version"] == 1 and result["kind"] == _KINDS[_TYPES.index(cls)])
    if cls is KnowledgeSourceRecord:
        _require(result["adapter_profile_id"] == "markdown-approved-import-v1")
    elif cls is KnowledgeCaptureRecord:
        _require(result["object_type"] == "markdown_document")
    _json_shape(result)
    return result


def _schema(registry, name, value):
    _require(type(registry) is ContractRegistry)
    # Use the caller's explicitly loaded canonical schema with an offline
    # resolver. A missing/external reference must not trigger hidden I/O.
    validator = Draft202012Validator(
        {**registry.schema, "$ref": "#/$defs/" + name},
        registry=Registry(),
        format_checker=FormatChecker(),
    )
    try:
        _require(next(validator.iter_errors(value), None) is None)
    except Unresolvable:
        raise ValueError("knowledge_record_input") from None


def _source(record, registry):
    docs = []
    for raw, reference, definition, key in (
        (
            record.source_profile_bytes,
            record.source_profile_reference,
            "SourceProfile",
            "source_profile_id",
        ),
        (
            record.connection_bytes,
            record.connection_reference,
            "CredentialConnection",
            "connection_id",
        ),
        (
            record.integration_identity_bytes,
            record.integration_identity_reference,
            "IntegrationIdentity",
            "identity_id",
        ),
    ):
        value = _parse(raw, _SNAPSHOT_BYTES)
        _schema(registry, definition, value)
        _require(value["tenant_id"] == record.tenant_id)
        _require(value["application_project_id"] == record.application_project_id)
        _require(reference.tenant_id == record.tenant_id)
        _require(reference.application_project_id == record.application_project_id)
        _require(reference.object_id == value[key])
        _require(reference.content_digest == hashlib.sha256(raw).hexdigest())
        docs.append(value)
    source, connection, identity = docs
    _require(source["provider"] == "markdown" and source["include_children"] is False)
    corpora = source["allowed_corpora"]
    _require(1 <= len(corpora) <= 16 and len(set(corpora)) == len(corpora))
    _require(record.corpus_id in corpora)
    _require(connection["owner_scope"] == identity["owner_scope"] == "project")
    _require(source["connection_id"] == connection["connection_id"])
    _require(
        connection["identity_id"] is not None
        and connection["identity_id"] == identity["identity_id"]
    )
    _require(connection["environment_id"] == identity["environment_id"])
    return source


def _validate(record, registry):
    wire = _wire(record)
    _schema(registry, type(record).__name__, wire)
    if type(record) is KnowledgeSourceRecord:
        _source(record, registry)
    elif type(record) is KnowledgeAclRecord:
        checked, reaffirmed, expires = map(
            _utc, (record.checked_at, record.owner_reaffirmed_at, record.expires_at)
        )
        _require(reaffirmed <= checked < expires and expires - reaffirmed <= timedelta(hours=24))
    else:
        created, modified = record.source_created_at, record.source_modified_at
        if created is not None and modified is not None:
            _require(_utc(created) <= _utc(modified))
        payload = record.payload_bytes.decode("utf-8", errors="strict")
        _require("\0" not in payload)
        metadata = _parse(record.metadata_bytes, _METADATA_BYTES)
        _require(type(metadata) is dict and set(metadata) == {"title", "media_type"})
        _text(metadata["title"])
        _require(metadata["media_type"] == "text/markdown; charset=utf-8")
    encoded = canonical_json(wire)
    _require(len(encoded) <= _RECORD_BYTES)
    return encoded


def encode_knowledge_record(record, *, registry: ContractRegistry) -> bytes:
    """Validate a constructed record, then encode its inert declarations."""
    try:
        return _validate(record, registry)
    except (ValueError, TypeError, UnicodeError, OverflowError, RecursionError, binascii.Error):
        raise ValueError("knowledge_record_input") from None


def decode_knowledge_record(kind: str, raw: bytes, *, registry: ContractRegistry):
    """Decode one exact canonical record without acquiring current authority."""
    try:
        _require(type(kind) is str and kind in _KINDS)
        cls = _TYPES[_KINDS.index(kind)]
        wire = _parse(raw, _RECORD_BYTES)
        _schema(registry, cls.__name__, wire)
        _require(type(wire) is dict and set(wire) == {item.name for item in _LAYOUTS[cls]})
        args = {}
        for item in _LAYOUTS[cls]:
            name = item.name
            if not item.init:
                continue
            value = wire[name]
            if name in _BLOBS:
                value = _unblob(value, _BLOBS[name])
            elif name in _REFERENCES:
                value = KnowledgeEvidenceReference(**value)
            elif name == "allow_principal_ids":
                value = tuple(value)
            args[name] = value
        record = cls(**args)
        _require(_validate(record, registry) == raw)
        return record
    except (ValueError, TypeError, UnicodeError, OverflowError, RecursionError, binascii.Error):
        raise ValueError("knowledge_record_input") from None


def validate_markdown_record_set(source, acl, capture, *, registry: ContractRegistry) -> None:
    """Validate historical byte/scope joins only, without clock or permission I/O."""
    try:
        _require(type(source) is KnowledgeSourceRecord)
        _require(type(acl) is KnowledgeAclRecord)
        _require(type(capture) is KnowledgeCaptureRecord)
        source_raw, acl_raw, _ = (_validate(value, registry) for value in (source, acl, capture))
        for name in ("tenant_id", "application_project_id", "corpus_id"):
            _require(getattr(source, name) == getattr(acl, name) == getattr(capture, name))
        _require(source.owner_principal_id == acl.owner_principal_id)
        _require(acl.object_id == capture.object_id)
        source_hash = hashlib.sha256(source_raw).hexdigest()
        _require(acl.source_record_sha256 == capture.source_record_sha256 == source_hash)
        _require(capture.acl_record_sha256 == hashlib.sha256(acl_raw).hexdigest())
        profile = _source(source, registry)
        _require(
            (_utc(acl.expires_at) - _utc(acl.checked_at)).total_seconds()
            <= profile["max_acl_age_seconds"]
        )
    except (ValueError, TypeError, UnicodeError, OverflowError, RecursionError, binascii.Error):
        raise ValueError("knowledge_record_input") from None
