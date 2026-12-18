"""Transaction-local protected draft storage; never admission or commit authority."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from types import MappingProxyType

import psycopg
from psycopg import sql
from psycopg.pq import TransactionStatus
from psycopg.types.json import Jsonb

from ai_support.configuration_native_resources import (
    _check_native_resource_reviews,
    _payload,
    _validate,
)
from ai_support.contracts import canonical_json, strict_json
from ai_support.domain import fail

from .change_intent import _change_selection
from .change_migration import (
    COLUMNS,
    CREATE,
    HEAD,
    HISTORY,
    IDENTITY,
    MAX_BYTES,
    MAX_REVISION,
    METADATA_BYTES,
    REVISE,
    SCOPE,
)

RECORD_BYTES = 2 * MAX_BYTES
_FIELDS = {
    "version",
    "scope",
    "change_id",
    "revision",
    "prior_revision",
    "operation",
    "principal_id",
    "request_sha256",
    "retry_key_sha256",
    "desired_generation",
    "head_revision",
    "import_receipt_sha256",
    "base_configuration_digest",
    "candidate_digest",
    "configuration_digest",
    "created_at",
    "updated_at",
    "status",
    "review_request_ref",
}
_DIGESTS = (
    "request_sha256",
    "retry_key_sha256",
    "import_receipt_sha256",
    "base_configuration_digest",
    "candidate_digest",
    "configuration_digest",
)
_COLUMNS = tuple(row[0] for row in COLUMNS[HISTORY])
_META_COLUMNS = tuple(name for name in _COLUMNS if name not in {"intent_bytes", "payload_bytes"})
_WHERE = " WHERE " + " AND ".join(name + "=%s" for name in IDENTITY)


class ConfigurationChangeStorageError(ValueError):
    """Fixed diagnostic without protected bytes or SQL details."""


def _require(condition):
    if not condition:
        raise ConfigurationChangeStorageError("configuration_change_storage")


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _text(value):
    _require(type(value) is str and 0 < len(value) <= 512 and "\x00" not in value)
    try:
        value.encode("utf-8", errors="strict")
    except UnicodeError:
        raise ConfigurationChangeStorageError("configuration_change_storage") from None
    return value


def _scope(value):
    _require(isinstance(value, Mapping) and set(value) == set(SCOPE))
    return {name: _text(value[name]) for name in SCOPE}


def _integer(value):
    _require(type(value) is int and 1 <= value <= MAX_REVISION)
    return value


def _timestamp(value):
    _require(
        type(value) is str
        and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{6}Z", value) is not None
    )
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ConfigurationChangeStorageError("configuration_change_storage") from None
    return value


def _hex(value):
    _require(type(value) is str and re.fullmatch(r"[a-f0-9]{64}", value) is not None)
    return value


def _json(raw, limit):
    _require(type(raw) is bytes and 0 < len(raw) <= limit)
    try:
        value = strict_json(raw, max_bytes=limit)
        _require(canonical_json(value) == raw)
    except (ValueError, TypeError, UnicodeError):
        raise ConfigurationChangeStorageError("configuration_change_storage") from None
    return value


def _transaction(connection):
    _require(connection.info.transaction_status == TransactionStatus.INTRANS)


@dataclass(frozen=True, slots=True, repr=False)
class _DraftHead:
    scope: Mapping[str, str]
    change_id: str
    revision: int
    created_at: str

    def __post_init__(self):
        object.__setattr__(self, "scope", MappingProxyType(_scope(self.scope)))
        _text(self.change_id)
        _integer(self.revision)
        _timestamp(self.created_at)

    def __repr__(self):
        return "<ConfigurationChangeHead redacted>"

    def __reduce_ex__(self, protocol):
        raise TypeError("Private configuration changes cannot be serialized")


@dataclass(frozen=True, slots=True, repr=False)
class _DraftMetadata:
    metadata_bytes: bytes
    metadata_sha256: str

    @property
    def document(self):
        result = _json(self.metadata_bytes, METADATA_BYTES)
        _require(_sha(self.metadata_bytes) == _hex(self.metadata_sha256))
        return _metadata(result)

    def __repr__(self):
        return "<ConfigurationChangeMetadata redacted>"

    def __reduce_ex__(self, protocol):
        raise TypeError("Private configuration changes cannot be serialized")


@dataclass(frozen=True, slots=True, repr=False)
class _StoredConfigurationChange:
    record_bytes: bytes
    intent_bytes: bytes
    payload_bytes: bytes
    metadata: _DraftMetadata
    qualified_for_runtime: bool = field(default=False, init=False)

    def __repr__(self):
        return "<StoredConfigurationChange redacted>"

    def __reduce_ex__(self, protocol):
        raise TypeError("Private configuration changes cannot be serialized")


def _metadata(document):
    _require(type(document) is dict and set(document) == _FIELDS)
    _require(type(document["version"]) is int and document["version"] == 1)
    _scope(document["scope"])
    _text(document["change_id"])
    _text(document["principal_id"])
    revision = _integer(document["revision"])
    for name in ("desired_generation", "head_revision"):
        _integer(document[name])
    for name in _DIGESTS:
        _hex(document[name])
    for name in ("created_at", "updated_at"):
        _timestamp(document[name])
    _require(document["status"] == "draft" and document["review_request_ref"] is None)
    if revision == 1:
        _require(document["operation"] == CREATE and document["prior_revision"] is None)
        _require(document["created_at"] == document["updated_at"])
    else:
        _require(document["operation"] == REVISE)
        _require(_integer(document["prior_revision"]) == revision - 1)
    return document


def _parameters(scope, change_id):
    scope = _scope(scope)
    return (*[scope[name] for name in SCOPE], _text(change_id))


def _head(connection, *, scope, change_id, lock):
    _transaction(connection)
    parameters = _parameters(scope, change_id)
    row = connection.execute(
        "SELECT revision,created_at FROM aep." + HEAD + _WHERE + (" FOR UPDATE" if lock else ""),
        parameters,
    ).fetchone()
    return None if row is None else _DraftHead(scope, change_id, row[0], row[1])


def _lock_head(connection, *, scope, change_id):
    return _head(connection, scope=scope, change_id=change_id, lock=True)


def _read_head(connection, *, scope, change_id):
    return _head(connection, scope=scope, change_id=change_id, lock=False)


def _read_row(connection, *, scope, change_id, revision, columns):
    _transaction(connection)
    parameters = (*_parameters(scope, change_id), _integer(revision))
    row = connection.execute(
        sql.SQL("SELECT {} FROM aep.{}" + _WHERE + " AND revision=%s").format(
            sql.SQL(",").join(map(sql.Identifier, columns)), sql.Identifier(HISTORY)
        ),
        parameters,
    ).fetchone()
    return None if row is None else dict(zip(columns, row, strict=True))


def _retained_metadata(data):
    result = _DraftMetadata(bytes(data["metadata_bytes"]), data["metadata_sha256"])
    document = result.document
    expected = {
        name: data[name]
        for name in _FIELDS - {"version", "scope", "prior_revision", "status", "review_request_ref"}
    }
    expected.update(
        version=1,
        scope={name: data[name] for name in SCOPE},
        prior_revision=None if data["revision"] == 1 else data["revision"] - 1,
        status="draft",
        review_request_ref=None,
    )
    _require(
        canonical_json(document) == canonical_json(expected) == canonical_json(data["metadata"])
    )
    return result


def _read_metadata(connection, *, scope, change_id, revision):
    data = _read_row(
        connection, scope=scope, change_id=change_id, revision=revision, columns=_META_COLUMNS
    )
    return None if data is None else _retained_metadata(data)


def _result(metadata, intent_bytes, payload_bytes, schema):
    document = metadata.document
    scope = document["scope"]
    intent = _json(intent_bytes, MAX_BYTES)
    _json(payload_bytes, MAX_BYTES)
    _require(_sha(intent_bytes) == document["candidate_digest"])
    _require(_sha(payload_bytes) == document["configuration_digest"])
    try:
        _change_selection(
            intent_bytes,
            scope=tuple(
                scope[name] for name in ("tenant_id", "application_project_id", "environment_id")
            ),
            schema=schema,
        )
        profile = _payload(payload_bytes, schema)
        _check_native_resource_reviews(
            profile, schema=schema, expected_environment_id=scope["environment_id"]
        )
        _require(profile["metadata"]["name"] == scope["deployment_id"])
        record = {
            name: document[name]
            for name in (
                "change_id",
                "revision",
                "candidate_digest",
                "configuration_digest",
                "created_at",
                "updated_at",
                "status",
                "review_request_ref",
            )
        }
        record.update(
            tenant_id=scope["tenant_id"],
            application_project_id=scope["application_project_id"],
            candidate=intent,
        )
        _validate("ConfigurationChange", record, schema)
        raw = canonical_json(record)
        _json(raw, RECORD_BYTES)
    except (ValueError, TypeError, KeyError):
        raise ConfigurationChangeStorageError("configuration_change_storage") from None
    return _StoredConfigurationChange(raw, intent_bytes, payload_bytes, metadata)


def _hydrate_revision(connection, *, scope, change_id, revision, expected_metadata_sha256, schema):
    _hex(expected_metadata_sha256)
    data = _read_row(
        connection, scope=scope, change_id=change_id, revision=revision, columns=_COLUMNS
    )
    if data is None:
        fail(404)
    metadata = _retained_metadata(data)
    _require(metadata.metadata_sha256 == expected_metadata_sha256)
    return _result(metadata, bytes(data["intent_bytes"]), bytes(data["payload_bytes"]), schema)


def _store_revision(
    connection,
    *,
    scope,
    change_id,
    expected_revision,
    principal_id,
    operation,
    request_sha256,
    retry_key_sha256,
    desired_generation,
    head_revision,
    import_receipt_sha256,
    base_configuration_digest,
    intent_bytes,
    payload_bytes,
    created_at,
    updated_at,
    schema,
):
    _transaction(connection)
    scope = _scope(scope)
    _parameters(scope, change_id)
    revision = 1 if expected_revision is None else _integer(expected_revision) + 1
    _integer(revision)
    _require(type(intent_bytes) is bytes and 0 < len(intent_bytes) <= MAX_BYTES)
    _require(type(payload_bytes) is bytes and 0 < len(payload_bytes) <= MAX_BYTES)
    document = dict(
        version=1,
        scope=scope,
        change_id=change_id,
        revision=revision,
        prior_revision=expected_revision,
        principal_id=principal_id,
        operation=operation,
        request_sha256=request_sha256,
        retry_key_sha256=retry_key_sha256,
        desired_generation=desired_generation,
        head_revision=head_revision,
        import_receipt_sha256=import_receipt_sha256,
        base_configuration_digest=base_configuration_digest,
        candidate_digest=_sha(intent_bytes),
        configuration_digest=_sha(payload_bytes),
        created_at=created_at,
        updated_at=updated_at,
        status="draft",
        review_request_ref=None,
    )
    raw = canonical_json(_metadata(document))
    metadata = _DraftMetadata(raw, _sha(raw))
    result = _result(metadata, intent_bytes, payload_bytes, schema)
    previous = _read_head(connection, scope=scope, change_id=change_id)
    if expected_revision is None:
        if previous is not None:
            fail(409)
    elif previous is None or previous.revision != expected_revision:
        fail(409)
    else:
        _require(previous.created_at == created_at)
    data = {
        **scope,
        **{
            name: document[name]
            for name in document
            if name not in {"scope", "version", "prior_revision", "status", "review_request_ref"}
        },
        "metadata": Jsonb(document),
        "metadata_bytes": raw,
        "metadata_sha256": metadata.metadata_sha256,
        "intent_bytes": intent_bytes,
        "payload_bytes": payload_bytes,
    }
    try:
        connection.execute(
            sql.SQL("INSERT INTO aep.{} ({}) VALUES ({})").format(
                sql.Identifier(HISTORY),
                sql.SQL(",").join(map(sql.Identifier, _COLUMNS)),
                sql.SQL(",").join(sql.Placeholder() for _ in _COLUMNS),
            ),
            tuple(data[name] for name in _COLUMNS),
        )
        if previous is None:
            columns = (*IDENTITY, "revision", "created_at")
            connection.execute(
                sql.SQL("INSERT INTO aep.{} ({}) VALUES ({})").format(
                    sql.Identifier(HEAD),
                    sql.SQL(",").join(map(sql.Identifier, columns)),
                    sql.SQL(",").join(sql.Placeholder() for _ in columns),
                ),
                (*_parameters(scope, change_id), revision, created_at),
            )
        else:
            changed = connection.execute(
                "UPDATE aep." + HEAD + " SET revision=%s" + _WHERE + " AND revision=%s",
                (revision, *_parameters(scope, change_id), expected_revision),
            )
            if changed.rowcount != 1:
                fail(409)
    except psycopg.errors.UniqueViolation:
        fail(409)
    except psycopg.Error:
        raise ConfigurationChangeStorageError("configuration_change_storage") from None
    return result
