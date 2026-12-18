"""Pure source declarations and candidate bytes; never signing or current authority."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from importlib.resources import files

from jsonschema import Draft202012Validator, FormatChecker, ValidationError
from referencing import Registry
from referencing.exceptions import Unresolvable

from ai_support.contracts import canonical_json, strict_json
from ai_support.credential_connections.github_records import GitHubScope

_LIMIT = 1_048_576


@dataclass(frozen=True, slots=True, repr=False)
class SourceCapabilityReference:
    tenant_id: str
    application_project_id: str
    source_profile_id: str
    environment_id: str
    corpus_id: str
    scope_sha256: str
    source_profile_sha256: str
    qualified_for_runtime: bool = field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False)
class RegistrySourceCandidate:
    registry_bytes: bytes
    before_registry_sha256: str
    after_registry_sha256: str
    before_content_sha256: str
    after_content_sha256: str
    scope_sha256: str
    qualified_for_runtime: bool = field(default=False, init=False)


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _fail():
    raise ValueError("configuration_source_capabilities_refused") from None


def _validate(name, value, schema):
    try:
        Draft202012Validator(
            {**schema, "$ref": "#/$defs/" + name},
            format_checker=FormatChecker(),
            registry=Registry(),
        ).validate(value)
    except (ValidationError, Unresolvable, ValueError, TypeError, RecursionError):
        _fail()


def _identity(row):
    return row["tenant_id"], row["application_project_id"], row["source_profile_id"]


def _content_digest(registry):
    return _sha(
        canonical_json({k: v for k, v in registry.items() if k not in {"digest", "signature_ref"}})
    )


def _source_index(registry, schema):
    sources = {}
    for source in registry["sources"]:
        _validate("SourceProfile", source, schema)
        key = _identity(source)
        if key in sources:
            _fail()
        sources[key] = source
    return sources


def _correspondence(registry, schema, expected_environment_id):
    sources = _source_index(registry, schema)
    identities, digests, observations = set(), set(), []
    for value in registry["source_capability_profiles"]:
        _validate("GitHubScope", value, schema)
        scope = GitHubScope(canonical_json(value))
        key = _identity(value)
        if key in identities or scope.sha256 in digests:
            _fail()
        identities.add(key)
        digests.add(scope.sha256)
        source = sources.get(key)
        if (
            source is None
            or value["environment_id"] != expected_environment_id
            or source["provider"] != "markdown"
            or source["include_children"] is not False
            or source["allowed_corpora"] != [value["corpus_id"]]
            or source["capability_manifest_digest"] != scope.sha256
            or any(
                source[name] != value[name]
                for name in (
                    "connection_id",
                    "acquisition_identity_binding_id",
                    "entitlement_resolver_id",
                )
            )
        ):
            _fail()
        observations.append(
            SourceCapabilityReference(
                *key,
                value["environment_id"],
                value["corpus_id"],
                scope.sha256,
                _sha(canonical_json(source)),
            )
        )
    return tuple(
        sorted(
            observations,
            key=lambda row: (row.tenant_id, row.application_project_id, row.source_profile_id),
        )
    )


def _check_source_capability_profiles(
    *, profile, registry, schema, expected_environment_id
) -> tuple[SourceCapabilityReference, ...]:
    """Borrow one authenticated snapshot; all declarations are checked before selection."""
    try:
        if type(expected_environment_id) is not str or not expected_environment_id:
            _fail()
        if not any(
            row["environment_id"] == expected_environment_id
            for row in profile["spec"]["configuration_repositories"]
        ):
            _fail()
        _validate("RegistryBundle", registry, schema)
        return _correspondence(registry, schema, expected_environment_id)
    except (ValueError, TypeError, KeyError, UnicodeError, RecursionError):
        _fail()


def compile_github_source_scope_candidate(
    *, raw_registry: bytes, raw_scope: bytes, expected_registry_sha256: str
) -> RegistrySourceCandidate:
    """Return an inert candidate; read only the packaged canonical schema.

    No signature is produced or verified here. The expected original byte pin
    prevents a stale edit; the normal signing/import owners must publish it.
    """
    try:
        if (
            type(raw_registry) is not bytes
            or not 0 < len(raw_registry) <= _LIMIT
            or type(expected_registry_sha256) is not str
            or _sha(raw_registry) != expected_registry_sha256
        ):
            _fail()
        registry = strict_json(raw_registry)
        if canonical_json(registry) != raw_registry:
            _fail()
        schema = strict_json(
            files("ai_support").joinpath("data/schemas/domain.schema.json").read_bytes(),
            max_bytes=16 * _LIMIT,
        )
        _validate("RegistryBundle", registry, schema)
        before_content = _content_digest(registry)
        if registry["digest"] != before_content:
            _fail()
        scope = GitHubScope(raw_scope)
        value = scope.document
        _correspondence(registry, schema, value["environment_id"])
        sources = _source_index(registry, schema)
        key = _identity(value)
        source = sources.get(key)
        if source is None:
            _fail()
        source["capability_manifest_digest"] = scope.sha256
        matches = [
            i
            for i, old in enumerate(registry["source_capability_profiles"])
            if _identity(old) == key
        ]
        if matches:
            registry["source_capability_profiles"][matches[0]] = value
        else:
            registry["source_capability_profiles"].append(value)
        _validate("RegistryBundle", registry, schema)
        _correspondence(registry, schema, value["environment_id"])
        registry["digest"] = _content_digest(registry)
        candidate = canonical_json(registry)
        if len(candidate) > _LIMIT:
            _fail()
        return RegistrySourceCandidate(
            candidate,
            expected_registry_sha256,
            _sha(candidate),
            before_content,
            registry["digest"],
            scope.sha256,
        )
    except (ValueError, TypeError, KeyError, UnicodeError, RecursionError):
        _fail()
