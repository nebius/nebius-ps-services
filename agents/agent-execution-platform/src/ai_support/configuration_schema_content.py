"""Bounded immutable schema content; callers own authenticated reference selection."""

from __future__ import annotations

import hashlib
import threading
from dataclasses import dataclass, field

from jsonschema import SchemaError
from referencing.exceptions import Unresolvable

from ai_support import _protected_key
from ai_support.configuration_model_artifacts import _schema_object
from ai_support.contracts import canonical_json, strict_json

_BLOB_BYTES = 1024 * 1024
_TOTAL_BYTES = 16 * _BLOB_BYTES
_ARTIFACTS = 200
_NODES = 100_000


@dataclass(frozen=True, slots=True, repr=False)
class _SchemaArtifact:
    artifact_id: str
    content_bytes: bytes
    sha256: str
    qualified_for_runtime: bool = field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False)
class _SchemaContents:
    artifacts: tuple[_SchemaArtifact, ...]
    inspected_nodes: int
    qualified_for_runtime: bool = field(default=False, init=False)


def _identity(value: object, prefix: str) -> str:
    if type(value) is not str or not 0 < len(value) <= 512 or "\x00" in value:
        raise ValueError(prefix + "identity")
    try:
        value.encode("utf-8", errors="strict")
    except UnicodeError:
        raise ValueError(prefix + "identity") from None
    return value


def _snapshot_schema_bytes(
    value: object, cancel_event: threading.Event, *, prefix: str
) -> dict[str, bytes]:
    """Prefix is a private caller constant; no supplied content reaches errors."""
    _protected_key.check_cancelled(cancel_event)
    if type(value) is not dict or len(value) > _ARTIFACTS:
        raise ValueError(prefix + "bytes")
    result: dict[str, bytes] = {}
    total = 0
    try:
        for count, (identity, content) in enumerate(value.items(), 1):
            _protected_key.check_cancelled(cancel_event)
            _identity(identity, prefix)
            if (
                count > _ARTIFACTS
                or type(content) is not bytes
                or not 0 < len(content) <= _BLOB_BYTES
            ):
                raise ValueError(prefix + "bytes")
            total += len(content)
            if total > _TOTAL_BYTES:
                raise ValueError(prefix + "bytes")
            result[identity] = content
    except RuntimeError:
        _protected_key.check_cancelled(cancel_event)
        raise ValueError(prefix + "bytes") from None
    _protected_key.check_cancelled(cancel_event)
    return result


def _check_schema_contents(
    *,
    artifacts: dict[str, bytes],
    digests: dict[str, str],
    cancel_event: threading.Event,
    prefix: str,
) -> _SchemaContents:
    """Interpret only the exact digest map derived by the authenticating caller."""
    artifacts = _snapshot_schema_bytes(artifacts, cancel_event, prefix=prefix)
    if artifacts.keys() != digests.keys():
        raise ValueError(prefix + "selection")
    nodes = 0
    observations = []
    for identity in sorted(artifacts):
        _protected_key.check_cancelled(cancel_event)
        content = artifacts[identity]
        digest = hashlib.sha256(content).hexdigest()
        _protected_key.check_cancelled(cancel_event)
        if digest != digests[identity]:
            raise ValueError(prefix + "digest")
        try:
            value = strict_json(content)
            _protected_key.check_cancelled(cancel_event)
            pending = [value]
            while pending:
                _protected_key.check_cancelled(cancel_event)
                item = pending.pop()
                nodes += 1
                if nodes > _NODES:
                    raise ValueError
                if type(item) is dict:
                    pending.extend(item.values())
                elif type(item) is list:
                    pending.extend(item)
            if canonical_json(value) != content:
                raise ValueError
            _protected_key.check_cancelled(cancel_event)
            _schema_object(value)
        except (
            ValueError,
            TypeError,
            KeyError,
            RecursionError,
            UnicodeError,
            SchemaError,
            Unresolvable,
        ):
            raise ValueError(prefix + "content") from None
        _protected_key.check_cancelled(cancel_event)
        observations.append(_SchemaArtifact(identity, content, digest))
    _protected_key.check_cancelled(cancel_event)
    return _SchemaContents(tuple(observations), nodes)
