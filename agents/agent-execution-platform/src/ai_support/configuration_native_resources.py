"""Exact native review declarations and unsigned candidates, never runtime grants."""

from __future__ import annotations

import copy
import hashlib
from dataclasses import dataclass, field

from jsonschema import Draft202012Validator, FormatChecker, ValidationError, validators

from ai_support.contracts import ContractRegistry, canonical_json, strict_json

MAX_REVIEWS = 100
MAX_BYTES = 1024 * 1024
MAX_INTEGER = 2**53 - 1
_SCOPE = ("tenant_id", "application_project_id", "environment_id")
_IDENTITY = (*_SCOPE, "resource_kind", "resource_id")
_Validator = validators.extend(
    Draft202012Validator,
    type_checker=Draft202012Validator.TYPE_CHECKER.redefine(
        "integer", lambda checker, value: type(value) is int
    ),
)


@dataclass(frozen=True, slots=True, repr=False)
class NativeReviewDeclaration:
    """Declared bytes; this record does not authenticate their source or review."""

    declaration_bytes: bytes
    tenant_id: str
    application_project_id: str
    environment_id: str
    resource_kind: str
    resource_id: str
    revision: int
    configuration_digest: str
    qualified_for_runtime: bool = field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False)
class NativeReviewCandidate:
    """Only selected_declarations were compiled for the explicit scope."""

    scope: tuple[str, str, str]
    payload_bytes: bytes
    selected_declarations: tuple[NativeReviewDeclaration, ...]
    qualified_for_runtime: bool = field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False)
class _NativeProfileRevision:
    """Private owner observation; constructing one supplies no database authority."""

    tenant_id: str
    application_project_id: str
    environment_id: str
    profile_id: str
    revision: int
    configuration_bytes: bytes
    configuration_digest: str
    connection_id: str | None
    record_bytes: bytes


@dataclass(frozen=True, slots=True, repr=False)
class _RepositoryRevision:
    """Exact stored draft observation; its environment is server-owned scope."""

    tenant_id: str
    application_project_id: str
    environment_id: str
    repository_id: str
    revision: int
    configuration_bytes: bytes
    configuration_digest: str
    connection_id: str
    provider_api_connection_id: str | None
    record_bytes: bytes


@dataclass(frozen=True, slots=True, repr=False)
class _ArtifactDestinationRevision:
    """Exact stored destination observation; declared intent grants no publication."""

    tenant_id: str
    application_project_id: str
    environment_id: str
    destination_id: str
    revision: int
    configuration_bytes: bytes
    configuration_digest: str
    connection_id: str
    record_bytes: bytes


def _revision_identity(revision):
    if type(revision) is _NativeProfileRevision:
        return "native_integration_profile", revision.profile_id
    if type(revision) is _RepositoryRevision:
        return "repository_binding", revision.repository_id
    if type(revision) is _ArtifactDestinationRevision:
        return "artifact_destination", revision.destination_id
    raise ValueError("native_review_observation")


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _json(raw):
    if type(raw) is not bytes or not 0 < len(raw) <= MAX_BYTES:
        raise ValueError("native_review_bytes")
    value = strict_json(raw)
    if canonical_json(value) != raw:
        raise ValueError("native_review_canonical")
    return value


def _scalars(value):
    pending = [value]
    while pending:
        item = pending.pop()
        if type(item) is str:
            if not item or len(item) > 512 or "\x00" in item:
                raise ValueError("native_review_scalar")
            item.encode("utf-8", errors="strict")
        elif type(item) is int:
            if not 0 <= item <= MAX_INTEGER:
                raise ValueError("native_review_scalar")
        elif type(item) is dict:
            pending.extend(item.keys())
            pending.extend(item.values())
        elif type(item) is list:
            pending.extend(item)
        elif item is not None and type(item) is not bool:
            raise ValueError("native_review_scalar")


def _validate(name, value, schema):
    try:
        _Validator({**schema, "$ref": "#/$defs/" + name}, format_checker=FormatChecker()).validate(
            value
        )
    except (ValidationError, KeyError, TypeError, RecursionError):
        raise ValueError("native_review_schema") from None


def _scope(tenant_id, application_project_id, environment_id):
    values = tenant_id, application_project_id, environment_id
    if any(type(value) is not str for value in values):
        raise ValueError("native_review_scope")
    _scalars(list(values))
    return values


def _binding(value, schema, *, scope=None):
    _validate("NativeResourceReviewBinding", value, schema)
    _scalars(value)
    if value["resource_kind"] not in {
        "native_integration_profile",
        "repository_binding",
        "artifact_destination",
    }:
        raise ValueError("native_review_kind_unavailable")
    if type(value["revision"]) is not int or not 1 <= value["revision"] <= MAX_INTEGER:
        raise ValueError("native_review_revision")
    if scope is not None and tuple(value[key] for key in _SCOPE) != scope:
        raise ValueError("native_review_scope")
    return tuple(value[key] for key in _IDENTITY)


def _select_native_revisions(raw_selection, *, scope, schema):
    selection = _json(raw_selection)
    _validate("CapabilitySelection", selection, schema)
    rows = selection.get("native_resource_revisions", [])
    if type(rows) is not list or len(rows) > MAX_REVIEWS:
        raise ValueError("native_review_count")
    keyed = {}
    for row in rows:
        key = _binding(row, schema, scope=scope)
        if key in keyed:
            raise ValueError("native_review_duplicate")
        keyed[key] = row
    return tuple(keyed[key] for key in sorted(keyed))


def _payload(raw_payload, schema):
    profile = _json(raw_payload)
    payload_schema = copy.deepcopy(schema["$defs"]["DeploymentProfile"])
    required = payload_schema["properties"]["spec"]["required"]
    for name in ("configuration_digest", "release_manifest_digest"):
        required.remove(name)
    try:
        _Validator(
            {**payload_schema, "$defs": schema["$defs"]}, format_checker=FormatChecker()
        ).validate(profile)
    except (ValidationError, KeyError, TypeError, RecursionError):
        raise ValueError("native_review_payload") from None
    return profile


def _check_native_resource_reviews(profile, *, schema, expected_environment_id=None):
    """Pure declaration semantics using the calling owner's schema snapshot."""
    try:
        spec = profile["spec"]
        if "native_resource_reviews" not in spec:
            return ()
        rows = spec["native_resource_reviews"]
        if type(rows) is not list or len(rows) > MAX_REVIEWS:
            raise ValueError("native_review_count")
        if len(canonical_json(profile)) > MAX_BYTES:
            raise ValueError("native_review_bytes")
        keys, result = [], []
        for row in rows:
            _validate("NativeResourceReviewDeclaration", row, schema)
            binding, configuration = row["binding"], row["configuration"]
            keys.append(_binding(binding, schema))
            _scalars(configuration)
            if (
                binding["resource_kind"] == "native_integration_profile"
                and configuration["environment_id"] != binding["environment_id"]
                or expected_environment_id is not None
                and binding["environment_id"] != expected_environment_id
            ):
                raise ValueError("native_review_environment")
            if _sha(canonical_json(configuration)) != binding["configuration_digest"]:
                raise ValueError("native_review_digest")
            result.append(NativeReviewDeclaration(canonical_json(row), **binding))
        if keys != sorted(keys) or len(set(keys)) != len(keys):
            raise ValueError("native_review_order")
        return tuple(result)
    except (KeyError, TypeError, UnicodeError, RecursionError):
        raise ValueError("native_review_schema") from None


def parse_native_resource_reviews(*, raw_payload: bytes) -> tuple[NativeReviewDeclaration, ...]:
    """Parse a complete canonical payload; no signature or current-ownership proof."""
    schema = ContractRegistry().schema
    return _check_native_resource_reviews(_payload(raw_payload, schema), schema=schema)


def _revision_declaration(binding, revision, schema):
    kind, identity = _revision_identity(revision)
    expected = {
        "tenant_id": revision.tenant_id,
        "application_project_id": revision.application_project_id,
        "environment_id": revision.environment_id,
        "resource_kind": kind,
        "resource_id": identity,
        "revision": revision.revision,
        "configuration_digest": revision.configuration_digest,
    }
    _binding(expected, schema)
    if binding != expected:
        raise ValueError("native_review_observation")
    configuration = _json(revision.configuration_bytes)
    _validate(
        {
            "native_integration_profile": "NativeIntegrationProfileCreate",
            "repository_binding": "RepositoryBindingCreate",
            "artifact_destination": "ArtifactDestinationCreate",
        }[kind],
        configuration,
        schema,
    )
    _scalars(configuration)
    if (
        _sha(revision.configuration_bytes) != revision.configuration_digest
        or configuration["connection_id"] != revision.connection_id
    ):
        raise ValueError("native_review_observation")
    expected_record = {
        **configuration,
        "tenant_id": revision.tenant_id,
        "application_project_id": revision.application_project_id,
        "revision": revision.revision,
        "configuration_digest": revision.configuration_digest,
        "state": "draft",
        "configuration_review_evidence_ref": None,
    }
    if type(revision) is _NativeProfileRevision:
        if configuration["environment_id"] != revision.environment_id:
            raise ValueError("native_review_observation")
        expected_record.update(profile_id=identity, qualification_evidence_ref=None)
    elif type(revision) is _RepositoryRevision:
        if configuration["provider_api_connection_id"] != revision.provider_api_connection_id:
            raise ValueError("native_review_observation")
        expected_record.update(repository_id=identity, environment_id=revision.environment_id)
    else:
        expected_record.update(
            destination_id=identity,
            environment_id=revision.environment_id,
            conflict_evidence_ref=None,
            publisher_ownership_evidence_ref=None,
        )
    if _json(revision.record_bytes) != expected_record:
        raise ValueError("native_review_record")
    return {"binding": binding, "configuration": configuration}


def _compile_native_resource_reviews(
    *, raw_payload, raw_selection, scope, revisions, schema
) -> NativeReviewCandidate:
    """Pure compilation over exact private observations; not an admission boundary."""
    scope = _scope(*scope)
    requested = _select_native_revisions(raw_selection, scope=scope, schema=schema)
    if type(revisions) is not tuple or len(revisions) != len(requested):
        raise ValueError("native_review_observation")
    if any(
        type(row) not in {_NativeProfileRevision, _RepositoryRevision, _ArtifactDestinationRevision}
        for row in revisions
    ):
        raise ValueError("native_review_observation")
    if (
        any(type(row.configuration_bytes) is not bytes for row in revisions)
        or sum(len(row.configuration_bytes) for row in revisions) > MAX_BYTES
    ):
        raise ValueError("native_review_bytes")
    keyed = {}
    for row in revisions:
        key = (
            row.tenant_id,
            row.application_project_id,
            row.environment_id,
            *_revision_identity(row),
        )
        if key in keyed:
            raise ValueError("native_review_duplicate")
        keyed[key] = row
    profile = _payload(raw_payload, schema)
    _check_native_resource_reviews(profile, schema=schema, expected_environment_id=scope[2])
    selected = []
    for binding in requested:
        key = tuple(binding[name] for name in _IDENTITY)
        if key not in keyed:
            raise ValueError("native_review_observation")
        selected.append(_revision_declaration(binding, keyed[key], schema))
    retained = [
        row
        for row in profile["spec"].get("native_resource_reviews", [])
        if tuple(row["binding"][name] for name in _SCOPE) != scope
    ]
    rows = sorted(
        [*retained, *selected],
        key=lambda row: tuple(row["binding"][name] for name in _IDENTITY),
    )
    if rows:
        profile["spec"]["native_resource_reviews"] = rows
    else:
        profile["spec"].pop("native_resource_reviews", None)
    raw = canonical_json(profile)
    # Individually bounded inputs can exceed node/depth bounds when composed.
    # Validate the exact final bytes before any candidate becomes observable.
    profile = _json(raw)
    declarations = _check_native_resource_reviews(
        profile, schema=schema, expected_environment_id=scope[2]
    )
    return NativeReviewCandidate(
        scope,
        raw,
        tuple(
            row
            for row in declarations
            if (row.tenant_id, row.application_project_id, row.environment_id) == scope
        ),
    )
