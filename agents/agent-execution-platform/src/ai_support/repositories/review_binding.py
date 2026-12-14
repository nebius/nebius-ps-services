"""Pure repository/native correspondence over one selected import; never source access."""

from __future__ import annotations

from dataclasses import dataclass

from ai_support.configuration_native_resources import (
    MAX_BYTES,
    _check_native_resource_reviews,
    _payload,
    _RepositoryRevision,
    _revision_declaration,
    _scalars,
)
from ai_support.contracts import canonical_json
from ai_support.credential_connections import review_binding as connection_review
from ai_support.native_profiles import change_storage as storage
from ai_support.native_profiles import connection_review_binding as native_review

METADATA_BYTES = 32 * 1024
_ERROR = "repository_review_binding"
_ROLE_INPUT_FIELDS = {
    "integration_profile_id",
    "raw_native_profile_create",
    "raw_enrollment",
    "connection_id",
    "current_native_revision",
    "raw_reservation_request",
    "reservation_request_sha256",
    "raw_reservation_record",
    "identity_pins",
    "raw_identity_record",
}
_COMMON_FIELDS = {
    "scope",
    "desired_generation",
    "head_revision",
    "import_receipt_sha256",
    "configuration_digest",
    "repository_binding_id",
    "commit_sha",
    "release_manifest_digest",
    "review_evidence_id",
    "evidence_artifact_id",
    "review_metadata_sha256",
}
_ROLE_FIELDS = {
    "connection_id",
    "generation",
    "authorization_generation",
    "integration_profile_id",
    "native_profile_revision",
    "native_configuration_digest",
    "target",
    "authentication_profile_id",
    "destination_binding_id",
    "reviewed_connection_id",
    "reserved_identity_binding",
}
_RESULT_FIELDS = _COMMON_FIELDS | {
    "version",
    "kind",
    "repository_id",
    "repository_revision",
    "repository_configuration_digest",
    "transport",
    "provider",
    "qualified_for_runtime",
}


class RepositoryReviewBindingError(ValueError):
    """Fixed diagnostic without repository, identity, endpoint or protected review bytes."""


def _require(value):
    if not value:
        raise RepositoryReviewBindingError(_ERROR)


def _repository_review_commands(
    *,
    raw_repository_binding_create,
    raw_transport_native_profile_create,
    raw_transport_enrollment,
    raw_provider_native_profile_create=None,
    raw_provider_enrollment=None,
    schema,
):
    """Parse the complete repository and role commands, without admission or I/O."""
    try:
        configuration = connection_review._document(
            raw_repository_binding_create, "RepositoryBindingCreate", schema
        )
        _scalars(configuration)
        transport, transport_profile = native_review._native_profile_review_command(
            raw_transport_enrollment, raw_transport_native_profile_create, schema=schema
        )
        _require(transport_profile["target"]["kind"] == "git")
        present = configuration["provider_api_connection_id"] is not None
        _require((raw_provider_native_profile_create is not None) == present)
        _require((raw_provider_enrollment is not None) == present)
        provider = None
        if present:
            provider, provider_profile = native_review._native_profile_review_command(
                raw_provider_enrollment, raw_provider_native_profile_create, schema=schema
            )
            _require(provider_profile["target"]["kind"] == "provider_api")
            for name in (
                "expected_desired_generation",
                "configuration_review_evidence_id",
                "expected_reviewed_configuration_digest",
            ):
                connection_review._same(transport[name], provider[name])
        return configuration, transport, provider
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
        raise RepositoryReviewBindingError(_ERROR) from None


def _role_metadata(value, kind):
    _require(type(value) is dict and set(value) == _ROLE_FIELDS)
    for name in (
        "connection_id",
        "integration_profile_id",
        "authentication_profile_id",
        "destination_binding_id",
    ):
        storage._text(value[name])
    for name in ("generation", "authorization_generation", "native_profile_revision"):
        storage._integer(value[name])
    storage._hex(value["native_configuration_digest"])
    target = value["target"]
    _require(type(target) is dict and set(target) == {"kind", "definition_id"})
    _require(target["kind"] == kind)
    storage._text(target["definition_id"])
    if value["reviewed_connection_id"] is not None:
        storage._text(value["reviewed_connection_id"])
    identity = value["reserved_identity_binding"]
    if identity is not None:
        _require(
            type(identity) is dict
            and set(identity) == {"identity_id", "generation", "intent_digest"}
        )
        storage._text(identity["identity_id"])
        storage._integer(identity["generation"])
        storage._hex(identity["intent_digest"])


@dataclass(frozen=True, slots=True, repr=False)
class _CurrentRepositoryReviewObservation:
    metadata_bytes: bytes

    def __post_init__(self):
        try:
            value = storage._json(self.metadata_bytes, METADATA_BYTES)
            _require(type(value) is dict and set(value) == _RESULT_FIELDS)
            _require(type(value["version"]) is int and value["version"] == 1)
            _require(value["kind"] == "current_repository_review_correspondence")
            _require(value["qualified_for_runtime"] is False)
            _scalars(value)
            _require(type(value["scope"]) is dict)
            storage._scope(value["scope"])
            for name in ("repository_revision", "desired_generation", "head_revision"):
                storage._integer(value[name])
            for name in (
                "repository_configuration_digest",
                "import_receipt_sha256",
                "configuration_digest",
                "release_manifest_digest",
                "review_metadata_sha256",
            ):
                storage._hex(value[name])
            for name in (
                "repository_id",
                "repository_binding_id",
                "commit_sha",
                "review_evidence_id",
                "evidence_artifact_id",
            ):
                storage._text(value[name])
            _role_metadata(value["transport"], "git")
            if value["provider"] is not None:
                _role_metadata(value["provider"], "provider_api")
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
            raise RepositoryReviewBindingError(_ERROR) from None

    @property
    def document(self):
        return storage._json(self.metadata_bytes, METADATA_BYTES)

    @property
    def qualified_for_runtime(self):
        return False

    def __repr__(self):
        return "<CurrentRepositoryReviewObservation redacted>"

    def __reduce__(self):
        raise TypeError("Private repository review observations cannot be serialized")

    def __reduce_ex__(self, protocol):
        return self.__reduce__()

    def __getstate__(self):
        return self.__reduce__()


def _repository_declaration(profile, current, configuration, repository_id, scope, schema):
    _require(type(current) is _RepositoryRevision)
    declarations = _check_native_resource_reviews(
        profile, schema=schema, expected_environment_id=scope["environment_id"]
    )
    selected = [
        row
        for row in declarations
        if row.resource_kind == "repository_binding"
        and row.resource_id == repository_id
        and all(
            getattr(row, name) == scope[name]
            for name in ("tenant_id", "application_project_id", "environment_id")
        )
    ]
    _require(len(selected) == 1)
    declaration = storage._json(selected[0].declaration_bytes, MAX_BYTES)
    binding = declaration["binding"]
    for name in ("tenant_id", "application_project_id", "environment_id"):
        connection_review._same(binding[name], scope[name], getattr(current, name))
    connection_review._same(repository_id, current.repository_id, binding["resource_id"])
    # The canonical revision owner checks all four configuration fields and the
    # full inert projection. Strict record parsing also rejects bool/float revisions.
    connection_review._document(current.record_bytes, "RepositoryBinding", schema)
    observed = _revision_declaration(binding, current, schema)
    connection_review._same(observed, declaration)
    connection_review._same(configuration, declaration["configuration"])
    return binding


def _compare_current_repository_review(
    *,
    repository_id,
    raw_repository_binding_create,
    current_repository_revision,
    transport,
    provider,
    raw_revision,
    raw_payload,
    raw_manifest,
    raw_registry,
    release_manifest_digest,
    retained,
    scope,
    head_revision,
    import_receipt_sha256,
    schema,
):
    """Compare both roles within the same capture, without observing transactions."""
    try:
        _require(type(scope) is dict)
        scope = storage._scope(scope)
        repository_id = storage._text(repository_id)
        _require(type(transport) is dict and set(transport) == _ROLE_INPUT_FIELDS)
        _require(provider is None or type(provider) is dict and set(provider) == _ROLE_INPUT_FIELDS)
        configuration, _, _ = _repository_review_commands(
            raw_repository_binding_create=raw_repository_binding_create,
            raw_transport_native_profile_create=transport["raw_native_profile_create"],
            raw_transport_enrollment=transport["raw_enrollment"],
            raw_provider_native_profile_create=None
            if provider is None
            else provider["raw_native_profile_create"],
            raw_provider_enrollment=None if provider is None else provider["raw_enrollment"],
            schema=schema,
        )
        binding = _repository_declaration(
            _payload(raw_payload, schema),
            current_repository_revision,
            configuration,
            repository_id,
            scope,
            schema,
        )
        common = {
            "raw_revision": raw_revision,
            "raw_payload": raw_payload,
            "raw_manifest": raw_manifest,
            "raw_registry": raw_registry,
            "release_manifest_digest": release_manifest_digest,
            "retained": retained,
            "scope": scope,
            "head_revision": head_revision,
            "import_receipt_sha256": import_receipt_sha256,
            "schema": schema,
        }
        roles = {}
        for label, bundle, connection, kind in (
            ("transport", transport, configuration["connection_id"], "git"),
            ("provider", provider, configuration["provider_api_connection_id"], "provider_api"),
        ):
            if bundle is None:
                _require(connection is None)
                roles[label] = None
                continue
            connection_review._same(connection, bundle["connection_id"])
            observed = native_review._compare_current_native_profile_review(**bundle, **common)
            _require(type(observed) is native_review._CurrentNativeProfileReviewObservation)
            document = observed.document
            _require(document["target"]["kind"] == kind)
            roles[label] = document
        transport_result = roles["transport"]
        if roles["provider"] is not None:
            connection_review._same(
                {name: transport_result[name] for name in _COMMON_FIELDS},
                {name: roles["provider"][name] for name in _COMMON_FIELDS},
            )
        result = {
            **{name: transport_result[name] for name in _COMMON_FIELDS},
            "version": 1,
            "kind": "current_repository_review_correspondence",
            "repository_id": repository_id,
            "repository_revision": binding["revision"],
            "repository_configuration_digest": binding["configuration_digest"],
            "transport": {name: transport_result[name] for name in _ROLE_FIELDS},
            "provider": None
            if roles["provider"] is None
            else {name: roles["provider"][name] for name in _ROLE_FIELDS},
            "qualified_for_runtime": False,
        }
        return _CurrentRepositoryReviewObservation(canonical_json(result))
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
        raise RepositoryReviewBindingError(_ERROR) from None
